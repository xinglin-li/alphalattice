"""The prices of companies no list holds, fetched when one is asked about.

They stand in a market store of their own beside the lists' (`ASKED_NAMES_DATABASE_FILENAME`): the
same tables, sanitizing and audit, and the id a list would give each. No list, seal or daily update
reads that store, and nothing here writes the lists'.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from functools import partial
from pathlib import Path
from threading import Lock
from time import monotonic, perf_counter
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final, NamedTuple

from alphalattice.capabilities.data import market_days
from alphalattice.capabilities.domain_contracts.waits import pause
from alphalattice.control.workspace_runtime.database import (
    ASKED_NAMES_DATABASE_FILENAME,
    WorkspaceDatabase,
)
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.market_data_ops.publication.projection import FeatureAdmissionBlocked
from alphalattice.foundation.market_data_ops.sources.contracts import CorporateActionEvent
from alphalattice.foundation.market_data_ops.sources.manifest import (
    ASKED_FOR,
    COMPANY,
    FUND,
    MarketProfile,
    UniverseManifest,
    asked_name_manifest,
)
from alphalattice.foundation.market_data_ops.sources.payouts import paid_in
from alphalattice.foundation.market_data_ops.sources.price_integrity import BAR_SESSION_NOT_TRADING
from alphalattice.foundation.market_data_ops.sources.providers import (
    INCOMPLETE,
    NOT_REACHED,
    REFUSED,
    HistoricalHydrationProvider,
    HydrationEvidence,
    ProviderFetchError,
    names_no_symbol,
)
from alphalattice.foundation.market_data_ops.sources.sanitization import (
    CorruptedPayload,
    bar_fault,
    bar_values,
    sanitize_payload,
)
from alphalattice.foundation.market_data_ops.storage import market_snapshots, payouts_listed_twice
from alphalattice.foundation.market_data_ops.storage.action_audit import ActionAuditObservation
from alphalattice.foundation.market_data_ops.storage.duckdb import (
    MarketDataRepository,
    market_store,
)
from alphalattice.foundation.market_data_ops.storage.listing_ids import ASKED
from alphalattice.foundation.market_data_ops.storage.listing_markets import quote_currencies
from alphalattice.foundation.market_data_ops.storage.world_companies import FUNDS, name_asked
from alphalattice.kernel.egress import sends_ending_by
from alphalattice.kernel.execution import execution_port
from alphalattice.markets import Market, asked_market

from .filing_prices import exchange_sessions
from .hydration import acquire_hydration
from .universe_onboarding import history_floor

if TYPE_CHECKING:
    from alphalattice.foundation.market_data_ops.sources.market_history import RecentCloses

AT_ONCE: Final = 4
"""How many companies are asked of the price source at one time."""
NO_PRICES: Final = "asked_names.no_prices"
"""The source has no such symbol, or no price under it."""
NO_SUCH_COMPANY: Final = "asked_names.no_such_company"
"""The candidate did not match the name offered by the source."""
NOT_ALLOWED: Final = "asked_names.network_not_allowed"
"""The network was turned off before a company's request could start."""
PRICES_UNUSABLE: Final = "asked_names.prices_unusable"
"""One check of ours refused what the source gave of a company, twice."""
CHECK_REFUSED: Final = "asked_names.check_refused"
"""A check of ours refused it once, or two checks did in turn."""
ANSWER_INCOMPLETE: Final = "asked_names.answer_incomplete"
"""The source's answer lacks something. It says nothing of the company."""
NOT_IN_TIME: Final = "asked_names.not_in_time"
"""No answer came in the time the source, or the question, had."""
SOURCE_UNREACHED: Final = "asked_names.source_unreached"
"""This computer did not reach the source, so nothing was asked of it."""
_DID_NOT_ANSWER: Final = frozenset(
    {
        "data.rate_limited",
        "data.provider_session_unstable",
        "data.provider_unavailable",
        "data.provider_fetch_failed",
    }
)
_TIMED_OUT: Final = "data.provider_timeout"
_CODE: Final = re.compile(r"[a-z_]+(?:\.[a-z_]+)+")

ASK_AGAIN_AFTER = 2.0
"""Seconds before a company whose answer could not be used is asked for once more."""
ANSWER_WITHIN = 20.0
"""Seconds a question may take over the prices it lacks, of however many companies."""
_ENDS: ContextVar[float | None] = ContextVar("the_moment_a_question_ends_by", default=None)


@contextmanager
def one_question() -> Iterator[float]:
    """The moment, on `time.monotonic`, by which every wait and send for the prices of one question
    ends. It is made once, where the question begins, and whatever the question calls has it."""
    if (ends := _ENDS.get()) is not None:
        yield ends
        return
    token = _ENDS.set(ends := monotonic() + ANSWER_WITHIN)
    try:
        yield ends
    finally:
        _ENDS.reset(token)


class _Refusal(NamedTuple):
    """Why an ask brought nothing of a company."""

    code: str
    again: bool = False
    cause: str | None = None


FAULTY_AT_MOST: Final = 0.01
"""The share of a name's days that may be left out one by one; of more, the name is refused."""
_NARROW_BY: Final = 0.005
"""How far, of its price, an indicative rate's open or close may stand outside the day's range, for
the range to be widened to it. Of ten years of EURUSD and USDJPY one day in twenty did, by 0.01%
of the price in the middle and 0.42% at most: the range and the closing quote are of two moments."""


class AsRead(NamedTuple):
    """What of a name's days here is not as its source gave it, or was read from more than one
    figure of it."""

    left_out: Mapping[date, str] = MappingProxyType({})
    """The open days that have no price here, each with the name of the check it failed."""
    widened: tuple[date, ...] = ()
    """The days of an indicative rate whose range was widened to hold its own open and close."""
    per_new_share: tuple[date, ...] = ()
    """The days of a split whose payment is per new share, by the source's own adjusted close of
    that day."""

    def but_for(self, days: Collection[date]) -> AsRead:
        """What is still said once other days have a price that was read anew."""
        return AsRead(
            {one: why for one, why in self.left_out.items() if one not in days},
            tuple(one for one in self.widened if one not in days),
            tuple(one for one in self.per_new_share if one not in days),
        )


_HELD_AS: Final = {"ETF": FUND, "EQUITY": COMPANY, None: COMPANY}
"""What a name of the lists' own market is held as, by what its source says it is; one it says
nothing of is taken for a company."""

FROM_ITS_FIRST_DAY: Final[Mapping[str, date]] = MappingProxyType({"BIL": date(2007, 5, 30)})
"""A fund whose prices are read from its own first day, where others are read for ten years: what
this one of Treasury bills paid is what a person's record is set beside as cash, however old. One
held since it was read for ten years keeps the days it has, and the record's answer names them."""
_turns: dict[Path, Lock] = {}
"""One fetch at a time in a workspace: another ask waits, then finds what the first brought."""
_asked: dict[tuple[history.Place, str], tuple[date, _Refusal | None]] = {}
"""The session a company was last asked of the source for, and why it brought none: until another
session closes the source has nothing new to say of it."""
_late: dict[tuple[history.Place, str], tuple[float, _Refusal]] = {}
"""When the last ask for a company that its source did not answer ended, and why: one that waited
for that ask is told the same."""


@dataclass(frozen=True)
class AskedName:
    """What is held of one company that was asked about, or why nothing is."""

    symbol: str
    listing_id: str
    first: date | None = None
    last: date | None = None
    sessions: int = 0
    missing: int = 0
    """How many of the exchange's sessions between the two have no price."""
    fetched: bool = False
    failure_code: str | None = None
    again: bool = False
    """Whether the same ask may succeed a little later."""
    cause: str | None = None
    """What was wrong, by the name of the check of ours that refused it, or the source's code."""
    currency: str | None = None


def may_try_secondary(asked: AskedName, source: str) -> bool:
    """A transient refusal from this primary fetch permits a second US price source."""
    return (
        source == "yfinance"
        and asked.again
        and asked.failure_code
        in {*_DID_NOT_ANSWER, NOT_IN_TIME, ANSWER_INCOMPLETE, CHECK_REFUSED, SOURCE_UNREACHED}
        and asked_market(asked.symbol) is None
    )


class AskedNames:
    """One workspace's prices of the companies no list of it holds."""

    def __init__(
        self,
        workspace: Path,
        profile_path: Path,
        named: Mapping[str, UniverseManifest] = MappingProxyType({}),
    ) -> None:
        """Bind the workspace's second market store and the profile its lists are of. `named` are
        the declarations, by symbol, of those that stand under another id than a list's own."""
        self._profile = profile_path
        self._workspace = workspace
        self._store = MarketDataRepository(
            WorkspaceDatabase(workspace, filename=ASKED_NAMES_DATABASE_FILENAME)
        )
        self.path = self._store.path
        self._place = history.place(self.path)
        self._manifests: dict[str, UniverseManifest] = {**named}

    def held(self, symbols: Iterable[str]) -> dict[str, AskedName]:
        """What is held now of these companies, by symbol; one that is not held is left out."""
        listings = {symbol: self.listing_id(symbol) for symbol in symbols}
        if not listings or (store := self.store()) is None:
            return {}
        days = store.raw_bar_sessions_by_listing(tuple(listings.values()))
        found = {symbol: days[listing] for symbol, listing in listings.items() if days[listing]}
        if not found:
            return {}
        first = min(each[0] for each in found.values())
        last = max(each[-1] for each in found.values())
        schedules: dict[str, Sequence[date]] = {}
        chosen = {symbol: asked_market(symbol) for symbol in found}
        dependent = [
            listings[symbol]
            for symbol, of in chosen.items()
            if of is not None and of.currency is None
        ]
        currencies = quote_currencies(store.database, dependent) if dependent else {}
        for of in chosen.values():
            key = "" if of is None else of.id
            if key not in schedules:
                schedules[key] = (
                    exchange_sessions(first, last)
                    if of is None
                    else market_days.sessions(of, first, last).tolist()
                )
        return {
            symbol: AskedName(
                symbol,
                listings[symbol],
                each[0],
                each[-1],
                len(each),
                sum(each[0] <= day <= each[-1] for day in schedules[of.id if of else ""])
                - len(each),
                currency=None if of is None else of.currency or currencies.get(listings[symbol]),
            )
            for symbol, each in found.items()
            for of in (chosen[symbol],)
        }

    def kinds(self, symbols: Iterable[str]) -> dict[str, str | None]:
        """Whether each of these names is a `FUND` or a `COMPANY`, by symbol; None for one that is
        neither, or was fetched before its source was asked which. One not held is left out."""
        held = self.held(symbols)
        if not held or (store := self.store()) is None:
            return {}
        market = self._manifest(next(iter(held)))
        asked = [ASKED + one.listing_id for one in held.values()]
        listed = store.listing_scope(market, listing_ids=asked)
        said = {
            one.listing_id.removeprefix(ASKED): FUND if one.mic in FUNDS else one.mic
            for one in listed
        }
        return {
            symbol: kind if (kind := said.get(one.listing_id)) in _HELD_AS.values() else None
            for symbol, one in held.items()
        }

    def as_read(self, symbols: Iterable[str]) -> dict[str, AsRead]:
        """What is said of the days of these names, of those anything is."""
        named = [one for one in symbols if asked_market(one) is not None]
        if not named or (workspace := history.kept_file_workspace(self._workspace)) is None:
            return {}
        found: dict[str, AsRead] = {}
        for one in named:
            if kept := history.read_kept_file(workspace, _as_read_file(one)):
                said = json.loads(kept)
                found[one] = AsRead(
                    {date.fromisoformat(day): why for day, why in said["left_out"].items()},
                    tuple(map(date.fromisoformat, said["widened"])),
                    tuple(map(date.fromisoformat, said["per_new_share"])),
                )
        return found

    def _keep_as_read(self, symbol: str, said: AsRead) -> None:
        """Keep what is said of a name's days, where that is other than what is kept."""
        workspace = history.kept_file_workspace(self._workspace)
        if workspace is None or said == self.as_read((symbol,)).get(symbol, AsRead()):
            return
        document = {
            "left_out": {day.isoformat(): why for day, why in said.left_out.items()},
            "widened": [day.isoformat() for day in said.widened],
            "per_new_share": [day.isoformat() for day in said.per_new_share],
        }
        history.keep_workspace_files(
            workspace, {_as_read_file(symbol): json.dumps(document, sort_keys=True).encode()}
        )

    def payouts_added(self, symbol: str, within: tuple[date, date]) -> tuple[date, ...]:
        """The earlier payouts of some days that a name's read brought and it had lacked, each told
        once: those of other days wait for an answer over them."""
        added = self._payouts_untold(symbol)
        told = tuple(day for day in added if within[0] <= day <= within[1])
        if told:
            self._keep_payouts_added(symbol, {*added} - {*told})
        return told

    def _payouts_untold(self, symbol: str) -> tuple[date, ...]:
        """The payouts added to a name that no answer has told yet, oldest first."""
        if (workspace := history.kept_file_workspace(self._workspace)) is None:
            return ()
        kept = history.read_kept_file(workspace, _payouts_file(symbol)) or b"[]"
        return tuple(map(date.fromisoformat, json.loads(kept)))

    def _keep_payouts_added(self, symbol: str, days: Collection[date]) -> None:
        """Keep the days still to be told; none of them keeps that the name was read whole."""
        if (workspace := history.kept_file_workspace(self._workspace)) is not None:
            waits = json.dumps([day.isoformat() for day in sorted(days)]).encode()
            history.keep_workspace_files(workspace, {_payouts_file(symbol): waits})

    def _may_lack_payouts(self, symbols: Iterable[str]) -> set[str]:
        """Those of these names whose whole history was never read since every payout stands."""
        if (workspace := history.kept_file_workspace(self._workspace)) is None:
            return set()
        return {
            one
            for one in symbols
            if ((of := asked_market(one)) is None or of.day_ends != "midnight")
            and history.read_kept_file(workspace, _payouts_file(one)) is None
        }

    def store(self) -> MarketDataRepository | None:
        """The store of their prices; None before the first."""
        return market_store(self._store)

    def owed(self, through: Mapping[str, date]) -> list[str]:
        """Those the source must be asked for: not held up to the last day each has a close of
        (`through`), and not asked for it."""
        return self._owed(through, self.held(through))

    def _owed(self, through: Mapping[str, date], held: Mapping[str, AskedName]) -> list[str]:
        return [
            symbol
            for symbol, last in through.items()
            if (symbol not in held or held[symbol].last != last)
            and _asked.get((self._place, symbol), (None, None))[0] != last
        ]

    def fetch(
        self,
        symbols: Sequence[str],
        provider: HistoricalHydrationProvider,
        *,
        through: date | Mapping[str, date],
        observed_at: datetime,
        names: Mapping[str, str] = MappingProxyType({}),
        whole: bool = False,
        permitted: Callable[[], bool] = lambda: True,
    ) -> dict[str, AskedName]:
        """Bring each company's prices up to `through`, the one day of all or, where their markets
        close apart, each one's own, asking the source for what is missing in the asked order, or
        for the `whole` of each again.

        Each is written with its audit in one transaction, so a fetch that stops keeps those it
        finished and nothing of another; what was written is published once, at the end. `names`
        are the companies' own, by symbol, for those that are known. Whether the source may be
        asked (`permitted`) is read before each request: once it may not, none starts. It all ends
        with the question's time (`one_question`): what has come by then is written, and the
        others are told of as not answered in time, to an ask that waited too for those the source
        was asked for.
        """
        came, turn = perf_counter(), _turns.setdefault(self.path, Lock())
        last = {one: through if isinstance(through, date) else through[one] for one in symbols}
        with one_question() as ends:
            if not turn.acquire(timeout=max(0.0, ends - monotonic())):
                owed = last if whole else self.owed(last)
                late = dict.fromkeys(owed, _Refusal(NOT_IN_TIME, True))
                held = self.held(symbols)
                return self._answered(symbols, held, held, late)
            try:
                return self._fetch(last, provider, observed_at, names, whole, permitted, came, ends)
            finally:
                turn.release()

    def _fetch(
        self,
        through: Mapping[str, date],
        provider: HistoricalHydrationProvider,
        observed_at: datetime,
        names: Mapping[str, str],
        whole: bool,
        permitted: Callable[[], bool],
        came: float,
        ends: float,
    ) -> dict[str, AskedName]:
        """`fetch` in its turn: an ask that waited since `came` is told what the last one was."""
        symbols = tuple(through)
        before = held = self.held(symbols)
        refused = {
            one: late[1]
            for one in symbols
            if (late := _late.get((self._place, one))) is not None and late[0] > came
        }
        lacks = symbols if whole else self._owed(through, held)
        owed = [one for one in lacks if one not in refused]
        if owed:
            self._tell_names(owed, {})  # the share prices' existing provider basis
            known = {} if whole else held
            refused |= self._bring(owed, known, provider, through, observed_at, permitted, ends)
            held = self.held(symbols)
            markets = {self._manifest(one).profile.market_profile_id for one in owed}
            self._tell_names(
                [
                    one
                    for one in symbols
                    if self._manifest(one).profile.market_profile_id in markets
                ],
                {one: names[one] for one in held if one in names},
            )
        return self._answered(symbols, before, held, refused)

    def enter(self, symbols: Sequence[str], names: Mapping[str, str]) -> None:
        """Enter companies that none of the prices asked for passed, so that what else is known of
        them is found by their symbol."""
        if not symbols:
            return
        with self._store.writing():
            for one in symbols:
                self._store.bootstrap(self._manifest(one))
        self._tell_names(symbols, names)

    def _tell_names(self, symbols: Iterable[str], names: Mapping[str, str]) -> None:
        """Tell world the basis of these companies' prices, by their markets, and their names."""
        profiles: dict[str, tuple[MarketProfile, dict[str, str]]] = {}
        for one in symbols:
            profile = self._manifest(one).profile
            told = profiles.setdefault(profile.market_profile_id, (profile, {}))[1]
            if one in names:
                told[self.listing_id(one)] = names[one]
        for profile, told in profiles.values():
            if profile.daily_price_basis in {"split_adjusted", "unadjusted"}:
                name_asked(profile, told)

    def _answered(
        self,
        symbols: Sequence[str],
        before: Mapping[str, AskedName],
        held: Mapping[str, AskedName],
        refused: Mapping[str, _Refusal],
    ) -> dict[str, AskedName]:
        """Each company as it is held now, and what this ask brought of it or why nothing."""
        return {
            one: replace(
                each,
                fetched=each.last is not None
                and (one not in before or each.last != before[one].last),
                failure_code=refused[one].code if one in refused else each.failure_code,
                again=one in refused and refused[one].again,
                cause=refused[one].cause if one in refused else each.cause,
            )
            for one, each in self._told(symbols, held).items()
        }

    def secondary(
        self,
        symbols: Sequence[str],
        *,
        through: date,
        admitted: Callable[[], bool],
    ) -> tuple[RecentCloses, ...]:
        """Bring secondary prices after the caller establishes the primary refusals."""
        if not symbols or any(asked_market(symbol) is not None for symbol in symbols):
            return ()
        if not admitted() or (workspace := history.kept_file_workspace(self._workspace)) is None:
            return ()
        from ..sources.market_history import recent_closes  # lazy: only after a Yahoo refusal

        with one_question() as ends, sends_ending_by(ends):
            prices = recent_closes(symbols, through=through, admitted=admitted)
        if prices:
            history.keep_workspace_files(
                workspace,
                {f"asked-names/{one.source}/{one.symbol}.json": one.kept() for one in prices},
            )
        return prices

    def told(self, symbols: Sequence[str]) -> dict[str, AskedName]:
        """Each of these companies as it is held, or with why the last ask of it brought none."""
        return self._told(symbols, self.held(symbols))

    def _told(self, symbols: Sequence[str], held: Mapping[str, AskedName]) -> dict[str, AskedName]:
        return {
            one: replace(
                held.get(one) or AskedName(one, self.listing_id(one)),
                failure_code=None if why is None else why.code,
                cause=None if why is None else why.cause,
            )
            for one in symbols
            for why in (_asked.get((self._place, one), (None, None))[1],)
        }

    def _bring(
        self,
        symbols: Sequence[str],
        held: Mapping[str, AskedName],
        provider: HistoricalHydrationProvider,
        through: Mapping[str, date],
        observed_at: datetime,
        permitted: Callable[[], bool],
        ends: float,
    ) -> dict[str, _Refusal]:
        """Ask the source for these companies, in their order and until `ends`, and write what it
        gives, a company whose answer could not be used once more. Why each that brought nothing
        did not, and whether asking again a little later may."""
        refused: dict[str, _Refusal] = {}
        first: dict[str, str] = {}
        """What was wrong with a company's first answer."""
        stopped: list[ProviderFetchError] = []
        """Why the source is asked for no other company."""
        sent: set[str] = set()
        """Those a request for which has left since they were last asked for."""
        ended: dict[str, float] = {}
        """When each company's last ask ended, as its own thread read it."""
        lacking = self._may_lack_payouts(held.keys() & {*symbols})

        def allowed() -> None:
            if not permitted():
                raise ProviderFetchError(NOT_ALLOWED, "the network is off", retryable=False)

        def time_for_more() -> bool:
            return ends - monotonic() > ASK_AGAIN_AFTER

        def timed(
            ask: Callable[[str], tuple[HydrationEvidence, date]], symbol: str
        ) -> tuple[HydrationEvidence, date]:
            try:
                return ask(symbol)
            finally:
                ended[symbol] = monotonic()

        def once_more(symbol: str) -> tuple[HydrationEvidence, date]:
            if time_for_more():
                pause(ASK_AGAIN_AFTER)
            return read(symbol)

        def read(symbol: str) -> tuple[HydrationEvidence, date]:
            listing, known = self._manifest(symbol).listings[0], held.get(symbol)
            last = through[symbol]
            floor = min(history_floor(last), FROM_ITS_FIRST_DAY.get(symbol, last))

            def ask(start: date) -> HydrationEvidence:
                if stopped:  # it has turned one away, or is not reached: the others are not sent
                    told = stopped[0]
                    raise ProviderFetchError(
                        told.code, str(told), retryable=True, answer=told.answer
                    )
                if monotonic() >= ends:
                    raise ProviderFetchError(_TIMED_OUT, "not in time", retryable=True)
                sent.discard(symbol)
                try:
                    with sends_ending_by(ends, partial(sent.add, symbol)):
                        return acquire_hydration(
                            provider,
                            listing_id=listing.listing_id,
                            provider_symbol=listing.provider_symbol,
                            start=start,
                            end=last,
                            retry_budget=1,  # asked once more below, with what the checks refuse
                            before_each=allowed,
                        )
                except ProviderFetchError as error:
                    if error.code == "data.rate_limited" or error.answer == NOT_REACHED:
                        stopped.append(error)  # before this thread takes the next company
                    raise

            if known is None or known.first is None or known.last is None:
                return ask(floor), floor
            start = known.last + timedelta(days=1)
            found = ask(start)
            # A split or a payment since puts every earlier price on another basis, and what the
            # source's library repaired it guessed from these few days. One read while the library
            # could drop a payout is read whole once.
            if found.actions or found.repaired_sessions or symbol in lacking:
                try:
                    return ask(known.first), known.first
                except ProviderFetchError as error:
                    if not names_no_symbol(error):
                        raise
                    # It has just given this company's last days: the old rows stand, and the
                    # history they need is asked for again.
                    raise ProviderFetchError(
                        error.code, symbol, retryable=True, answer=INCOMPLETE
                    ) from error
            return found, start

        threads = execution_port().held_threads("asked-names", workers=AT_ONCE)
        with self._store.database.retain(read_only=False), self._store.writing():
            waiting = {threads.submit(timed, read, symbol): symbol for symbol in symbols}
            try:
                while waiting:
                    came = threads.wait_next(waiting, timeout=max(0.0, ends - monotonic()))
                    # A write may outlast the question, and what ended meanwhile came too late.
                    in_time = [done for done in came if ended[waiting[done]] < ends]
                    if not in_time:
                        break
                    for done in in_time:
                        symbol = waiting.pop(done)
                        try:
                            evidence, start = done.result(timeout=0)
                            previous = held.get(symbol)
                            market = asked_market(symbol)
                            if (
                                previous is not None
                                and market is not None
                                and market.currency is None
                                and evidence.quote_unit != previous.currency
                            ):
                                raise CorruptedPayload("QUOTE_CURRENCY_CHANGED", symbol)
                            self._write(
                                symbol,
                                evidence,
                                start,
                                through[symbol],
                                provider.name,
                                observed_at,
                                previous,
                            )
                        except (ProviderFetchError, ValueError) as error:
                            if symbol not in first and _may_differ(error) and time_for_more():
                                first[symbol] = _cause(error)
                                sent.discard(symbol)
                                waiting[threads.submit(timed, once_more, symbol)] = symbol
                                continue
                            same = first.get(symbol) == _cause(error)
                            why = _refusal(error, symbol in held, same)
                        else:
                            why = None
                        if why is not None:
                            refused[symbol] = why
                        if why is not None and why.again:
                            if symbol in sent:  # else the next ask has its own time to ask for it
                                _late[self._place, symbol] = perf_counter(), why
                        elif why is None or why.code != NOT_ALLOWED:  # else it was not asked
                            _asked[self._place, symbol] = through[symbol], why
                for done, symbol in waiting.items():
                    # Its thread is let go: what it still sends ends now, and nothing of it is read.
                    done.cancel()
                    why = refused[symbol] = _Refusal(NOT_IN_TIME, True)
                    if symbol in sent:
                        _late[self._place, symbol] = perf_counter(), why
                waiting.clear()
            finally:
                threads.cancel_batch(waiting)
        return refused

    def _write(
        self,
        symbol: str,
        evidence: HydrationEvidence,
        start: date,
        through: date,
        provider: str,
        observed_at: datetime,
        previous: AskedName | None,
    ) -> None:
        """Keep one company's prices and actions with the audit of them and what is said of its
        days, or nothing of it."""
        manifest = self._manifest(symbol)
        listing = manifest.listings[0].listing_id
        of, found = asked_market(symbol), AsRead()
        if of is not None:
            store = self.store()
            days = store.raw_bar_sessions_by_listing((listing,))[listing] if store else ()
            before = self.as_read((symbol,)).get(symbol, AsRead())
            evidence, found = _market_prices(symbol, of, evidence, through, days, before)
            if of.currency is None:
                manifest = asked_name_manifest(
                    self._profile, symbol, quote_currency=evidence.quote_unit
                )
        elif manifest.universe_membership_basis == ASKED_FOR:
            manifest = asked_name_manifest(
                self._profile, symbol, held_as=_HELD_AS.get(evidence.instrument_type)
            )
        batch = sanitize_payload(manifest, provider, {symbol: evidence.daily_rows}, (symbol,))
        days = [bar.session_date for bar in batch.bars]
        held: tuple[CorporateActionEvent, ...] = ()
        lacked: tuple[date, ...] = ()
        if previous is not None and previous.first is not None and previous.last is not None:
            held = self._store.actions(listing)
            lacked = tuple(
                day
                for day in sorted(paid_in(evidence.actions).keys() - paid_in(held).keys())
                if previous.first < day < previous.last
            )
        if of is None and not {*days} <= {*exchange_sessions(min(days), max(days))}:
            raise ValueError(BAR_SESSION_NOT_TRADING)
        self._store.bootstrap(manifest)
        with market_snapshots.transaction(self._store.database, (listing,)) as connection:
            self._store.apply_validated_batch(
                manifest,
                batch,
                ingestion_id=f"asked:{symbol}:{through}:{observed_at.isoformat()}",
                observed_at=observed_at,
                _connection=connection,
            )
            if of is not None and of.day_ends == "midnight":
                # The share-adjustment audit does not apply to these quote-only markets.
                self._keep_as_read(symbol, found)
                return
            audited = self._store.complete_action_audit(
                manifest,
                ActionAuditObservation(
                    listing_id=listing,
                    provider=provider,
                    actions=evidence.actions,
                    adjusted_closes=evidence.adjusted_closes,
                    history_start=start,
                    history_end=through,
                    observed_at=observed_at,
                    same_day=of is not None,
                ),
                _connection=connection,
            )
            if of is not None:  # said once the audit has proved it, and gone with the prices
                self._keep_as_read(symbol, found)
        self._store.audits.seal([receipt for receipt, _counts in audited])
        if whole := previous is None or previous.first is None or start <= previous.first:
            payouts_listed_twice.keep(self._workspace, symbol, evidence.actions, held)
        if lacked or (whole and symbol in self._may_lack_payouts((symbol,))):
            self._keep_payouts_added(symbol, {*self._payouts_untold(symbol), *lacked})

    def listing_id(self, symbol: str) -> str:
        """The id of a company in a workspace, the one a list gives it too."""
        return str(self._manifest(symbol).listings[0].listing_id)

    def _manifest(self, symbol: str) -> UniverseManifest:
        """A company's one declaration, which its reads and its write share."""
        if (found := self._manifests.get(symbol)) is None:
            found = self._manifests[symbol] = asked_name_manifest(self._profile, symbol)
        return found


def _by_us(error: ProviderFetchError | ValueError) -> bool:
    """Whether a check of ours refused what came, the source's adapter's own checks included."""
    return not isinstance(error, ProviderFetchError) or error.answer == REFUSED


def _cause(error: ProviderFetchError | ValueError) -> str:
    """The name of what was wrong with an ask: the source's adapter's code or our check's. A check
    without a name of its own is known by what it said."""
    if isinstance(error, ProviderFetchError):
        return str(error.code)
    if isinstance(error, FeatureAdmissionBlocked) or (
        isinstance(error, CorruptedPayload) and error.code != "CORRUPTED_PAYLOAD"
    ):
        return error.code if "." in error.code else f"data.sanitizer.{error.code.lower()}"
    said = str(error).removeprefix("CORRUPTED_PAYLOAD: ")
    return said if _CODE.fullmatch(said) else f"data.sanitizer.corrupted_payload ({said})"


def _may_differ(error: ProviderFetchError | ValueError) -> bool:
    """Whether another answer may be a whole one: one came that could not be used. A source that
    is late or not reached is told of at once."""
    return not isinstance(error, ProviderFetchError) or _by_us(error) or _incomplete(error)


def _incomplete(error: ProviderFetchError) -> bool:
    """Whether an answer came and could not be used, which is not its word on the symbol."""
    if error.answer is not None or error.code in {NOT_ALLOWED, NO_SUCH_COMPANY, _TIMED_OUT}:
        return bool(error.answer == INCOMPLETE)
    return error.code not in _DID_NOT_ANSWER and not error.code.startswith("egress.")


def _refusal(
    error: ProviderFetchError | ValueError, held: bool, same: bool = False
) -> _Refusal | None:
    """Why a company brought nothing; None for a held one its source has no price of since, as in
    a halt. What the `same` check refused twice is so of the company."""
    cause = _cause(error)
    if _by_us(error):
        return _Refusal(PRICES_UNUSABLE if same else CHECK_REFUSED, not same, cause)
    assert isinstance(error, ProviderFetchError)
    if error.code in {NOT_ALLOWED, NO_SUCH_COMPANY}:
        return _Refusal(error.code)
    if names_no_symbol(error):
        return None if held else _Refusal(NO_PRICES)
    if error.answer == NOT_REACHED:
        return _Refusal(SOURCE_UNREACHED, True, cause)
    if _incomplete(error):
        return _Refusal(ANSWER_INCOMPLETE, True, cause)
    return _Refusal(NOT_IN_TIME if error.code == _TIMED_OUT else cause, True, cause)


def _payouts_file(symbol: str) -> str:
    """Kept once a name's whole history was read with every payout its source lists: the days of
    those it had lacked, until an answer tells them."""
    return f"asked-names/payouts/{symbol}.json"


def _as_read_file(symbol: str) -> str:
    return f"asked-names/as-read/{symbol}.json"


def _fault(row: Mapping[str, Any]) -> str | None:
    """The name of what one day's own prices fail, None where they pass."""
    try:
        values = bar_values(row)
    except CorruptedPayload:
        return "price_missing"
    if (code := bar_fault(values)) != "INVALID_OHLC" or min(values[:4]) > 0:
        return None if code is None else code.lower()
    return "below_nought" if min(values[:4]) < 0 else "price_missing"


def _of_both(actions: Iterable[CorporateActionEvent]) -> tuple[date, ...]:
    """The days of both a split and a payment."""
    days: dict[str, set[date]] = {"SPLIT": set(), "CASH_DIVIDEND": set()}
    for one in actions:
        days.setdefault(one.action_kind, set()).add(one.effective_date)
    return tuple(sorted(days["SPLIT"] & days["CASH_DIVIDEND"]))


def _in_its_range(row: Mapping[str, object]) -> Mapping[str, object]:
    """An indicative rate's row, its range widened to its own open and close where they stand
    less than `_NARROW_BY` outside it."""
    try:
        opened, high, low, close, _ = bar_values(row)
    except CorruptedPayload:
        return row
    top, bottom = max(high, opened, close), min(low, opened, close)
    if (top, bottom) == (high, low) or low > high or bottom <= 0:
        return row
    near = top / high - 1 < _NARROW_BY and 1 - bottom / low < _NARROW_BY
    return {**row, "high": top, "low": bottom} if near else row


def _market_prices(
    symbol: str,
    of: Market,
    evidence: HydrationEvidence,
    through: date,
    held: Sequence[date],
    before: AsRead,
) -> tuple[HydrationEvidence, AsRead]:
    """Admit only the declared instrument and its completed, usable source prices. A row of a day
    its market was closed is no price, and one whose own prices cannot be is left out by its day,
    while few of all the name's days are: those `held` before, and what was said `before` of each
    day until a price of it stands in the store. A day with a price here is never left out: the
    old one would stand beside prices that may since be on another basis."""
    source = of.sources["yfinance"]
    if evidence.instrument_type is None and source.instrument_type is not None:
        raise CorruptedPayload("INSTRUMENT_NOT_NAMED", symbol)
    if source.instrument_type is not None and source.instrument_type != evidence.instrument_type:
        raise ProviderFetchError(NO_SUCH_COMPANY, symbol, retryable=False)
    if of.day_ends == "midnight" and evidence.quote_zone != of.zone.key:
        raise CorruptedPayload("DAY_BOUNDARY", symbol)
    unit = evidence.quote_unit
    if of.currency is None:
        if unit is None or re.fullmatch("[A-Z]{3}", unit) is None:
            raise CorruptedPayload("QUOTE_CURRENCY_NOT_NAMED", symbol)
    else:
        units = {"GBp", "GBX"} if (of.currency, of.quote_scale) == ("GBP", 0.01) else {of.currency}
        if unit not in units:
            raise CorruptedPayload("QUOTE_UNIT", symbol)
    unfinished = frozenset(evidence.provisional_sessions)
    finished = [
        row
        for row in evidence.daily_rows
        if (day := date.fromisoformat(str(row["session_date"]))) <= through
        and day not in unfinished
    ]
    rows = tuple(
        row for row in finished if not source.zero_volume_missing or row.get("volume") != 0
    )
    if not rows:  # rows came, which the source gave: it is our check that takes the last away
        raise CorruptedPayload("ZERO_VOLUME" if finished else "UNFINISHED_DAY", symbol)
    if of.day_ends == "midnight" and evidence.actions:
        raise CorruptedPayload("ACTIONS_OF_A_QUOTE", symbol)
    by_day = {date.fromisoformat(str(row["session_date"])): row for row in rows}
    if len(by_day) < len(rows):
        raise CorruptedPayload("DUPLICATE_SESSION", symbol)
    first = min((*held[:1], *by_day))
    scheduled = market_days.sessions(of, first, max(by_day)).tolist()
    # The store takes no day in among those it has: one left out there stays so, whatever comes.
    within = {day for day in before.left_out if day < max(held, default=day)}
    days = {day: by_day[day] for day in scheduled if day in by_day and day not in within}
    if not days:
        raise ValueError(BAR_SESSION_NOT_TRADING)
    widened: tuple[date, ...] = ()
    if source.prices == "indicative":
        given, days = days, {day: _in_its_range(row) for day, row in days.items()}
        widened = tuple(day for day in days if days[day] is not given[day])
    faults = {day: why for day, row in days.items() if (why := _fault(row)) is not None}
    still = before.but_for(days.keys() - faults.keys())
    left_out = {**still.left_out, **faults}
    if (
        len(left_out) > FAULTY_AT_MOST * len(scheduled)
        or len(faults) == len(days)
        or not faults.keys().isdisjoint(held)
    ):
        ((most, _),) = Counter(left_out.values()).most_common(1)
        raise CorruptedPayload(most.upper(), symbol)
    usable = {day: row for day, row in days.items() if day not in faults}
    # An action of a day that has no price here has no place among the prices.
    if any(one.effective_date in by_day.keys() - usable.keys() for one in evidence.actions):
        raise CorruptedPayload("ACTION_ON_A_DAY_LEFT_OUT", symbol)
    return replace(
        evidence,
        daily_rows=tuple(usable.values()),
        adjusted_closes=tuple(
            point for point in evidence.adjusted_closes if point.session_date in usable
        ),
    ), AsRead(
        left_out,
        (*still.widened, *(day for day in widened if day in usable)),
        (*still.per_new_share, *_of_both(evidence.actions)),
    )
