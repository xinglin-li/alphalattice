"""The prices of companies no list holds, fetched when one is asked about.

They stand in a market store of their own beside the lists' (`ASKED_NAMES_DATABASE_FILENAME`): the
same tables, sanitizing and audit, and the id a list would give each. No list, seal or daily update
reads that store, and nothing here writes the lists'.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from threading import Event, Lock
from time import perf_counter
from types import MappingProxyType
from typing import TYPE_CHECKING, Final

from alphalattice.capabilities.data import market_days
from alphalattice.control.workspace_runtime.database import (
    ASKED_NAMES_DATABASE_FILENAME,
    WorkspaceDatabase,
)
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.market_data_ops.sources.manifest import (
    UniverseManifest,
    asked_name_manifest,
)
from alphalattice.foundation.market_data_ops.sources.price_integrity import BAR_SESSION_NOT_TRADING
from alphalattice.foundation.market_data_ops.sources.providers import (
    HistoricalHydrationProvider,
    HydrationEvidence,
    ProviderFetchError,
    names_no_symbol,
)
from alphalattice.foundation.market_data_ops.sources.sanitization import sanitize_payload
from alphalattice.foundation.market_data_ops.storage import market_snapshots
from alphalattice.foundation.market_data_ops.storage.action_audit import ActionAuditObservation
from alphalattice.foundation.market_data_ops.storage.duckdb import (
    MarketDataRepository,
    market_store,
)
from alphalattice.foundation.market_data_ops.storage.listing_markets import quote_currencies
from alphalattice.foundation.market_data_ops.storage.world_companies import name_asked
from alphalattice.kernel.execution import execution_port
from alphalattice.markets import Market, asked_market

from .filing_prices import exchange_sessions
from .hydration import acquire_hydration
from .universe_onboarding import history_floor

if TYPE_CHECKING:
    from alphalattice.foundation.market_data_ops.sources.market_history import RecentCloses

_SECOND_SOURCE_AFTER: Final = frozenset(
    {
        "data.rate_limited",
        "data.provider_timeout",
        "data.provider_session_unstable",
        "data.provider_fetch_failed",
    }
)

AT_ONCE: Final = 4
"""How many companies are asked of the price source at one time."""
NO_PRICES: Final = "asked_names.no_prices"
"""The source has no such symbol, or no price under it."""
NO_SUCH_COMPANY: Final = "asked_names.no_such_company"
"""The candidate did not match the name offered by the source."""
NOT_ALLOWED: Final = "asked_names.network_not_allowed"
"""The network was turned off before a company's request could start."""
PRICES_UNUSABLE: Final = "asked_names.prices_unusable"
"""What the source gave of a company did not pass the lists' own sanitizing or audit."""

_turns: dict[Path, Lock] = {}
"""One fetch at a time in a workspace: another ask waits, then finds what the first brought."""
_asked: dict[tuple[history.Place, str], tuple[date, str | None]] = {}
"""The session a company was last asked of the source for, and why it brought none: until another
session closes the source has nothing new to say of it."""
_late: dict[tuple[history.Place, str], tuple[float, str]] = {}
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
    """Whether the same ask may succeed a little later: the source was busy or did not answer."""
    currency: str | None = None


def may_try_secondary(asked: AskedName, source: str) -> bool:
    """A transient refusal from this primary fetch permits a second US price source."""
    return (
        source == "yfinance"
        and asked.again
        and asked.failure_code in _SECOND_SOURCE_AFTER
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

    def store(self) -> MarketDataRepository | None:
        """The store of their prices; None before the first."""
        return market_store(self._store)

    def owed(self, symbols: Sequence[str], through: date) -> list[str]:
        """Those the source must be asked for: not held up to `through`, and not asked for it."""
        return self._owed(symbols, self.held(symbols), through)

    def _owed(
        self, symbols: Sequence[str], held: Mapping[str, AskedName], through: date
    ) -> list[str]:
        return [
            symbol
            for symbol in symbols
            if (symbol not in held or held[symbol].last != through)
            and _asked.get((self._place, symbol), (None, None))[0] != through
        ]

    def fetch(
        self,
        symbols: Sequence[str],
        provider: HistoricalHydrationProvider,
        *,
        through: date,
        observed_at: datetime,
        names: Mapping[str, str] = MappingProxyType({}),
        permitted: Callable[[], bool] = lambda: True,
    ) -> dict[str, AskedName]:
        """Bring each company's prices up to `through`, asking the source for what is missing.

        Each is written with its audit in one transaction, so a fetch that stops keeps those it
        finished and nothing of another; what was written is published once, at the end. `names`
        are the companies' own, by symbol, for those that are known. Whether the source may be
        asked (`permitted`) is read before each request: once it may not, none starts.
        """
        came = perf_counter()
        with _turns.setdefault(self.path, Lock()):
            before = held = self.held(symbols)
            refused = {
                one: (late[1], True)
                for one in symbols
                if (late := _late.get((self._place, one))) is not None and late[0] > came
            }
            owed = [one for one in self._owed(symbols, held, through) if one not in refused]
            if owed:
                profile = self._manifest(owed[0]).profile
                if profile.daily_price_basis in {"split_adjusted", "unadjusted"}:
                    name_asked(profile, {})  # the share prices' existing provider basis
                refused |= self._bring(owed, held, provider, through, observed_at, permitted)
                held = self.held(symbols)
                if profile.daily_price_basis in {"split_adjusted", "unadjusted"}:
                    name_asked(
                        profile, {held[one].listing_id: names[one] for one in held if one in names}
                    )
        return {
            one: replace(
                each,
                fetched=each.last is not None
                and (one not in before or each.last != before[one].last),
                failure_code=refused[one][0] if one in refused else each.failure_code,
                again=one in refused and refused[one][1],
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
                failure_code=_asked.get((self._place, one), (None, None))[1],
            )
            for one in symbols
        }

    def _bring(
        self,
        symbols: Sequence[str],
        held: Mapping[str, AskedName],
        provider: HistoricalHydrationProvider,
        through: date,
        observed_at: datetime,
        permitted: Callable[[], bool],
    ) -> dict[str, tuple[str, bool]]:
        """Ask the source for these companies and write what it gives. Why each that brought
        nothing did not, and whether asking again a little later may."""
        refused: dict[str, tuple[str, bool]] = {}
        busy, floor = Event(), history_floor(through)

        def allowed() -> None:
            if not permitted():
                raise ProviderFetchError(NOT_ALLOWED, "the network is off", retryable=False)

        def read(symbol: str) -> tuple[HydrationEvidence, date]:
            listing, known = self._manifest(symbol).listings[0], held.get(symbol)

            def ask(start: date) -> HydrationEvidence:
                if busy.is_set():  # the source has turned one away: the others are not sent
                    raise ProviderFetchError("data.rate_limited", symbol, retryable=True)
                try:
                    return acquire_hydration(
                        provider,
                        listing_id=listing.listing_id,
                        provider_symbol=listing.provider_symbol,
                        start=start,
                        end=through,
                        before_each=allowed,
                    )
                except ProviderFetchError as error:
                    if error.code == "data.rate_limited":
                        busy.set()  # here, before this thread takes the next company
                    raise

            if known is None or known.first is None or known.last is None:
                return ask(floor), floor
            start = known.last + timedelta(days=1)
            found = ask(start)
            # A split or a payment since puts every earlier price on another basis, and what the
            # source's library repaired it guessed from these few days.
            if found.actions or found.repaired_sessions:
                try:
                    return ask(known.first), known.first
                except ProviderFetchError as error:
                    if not names_no_symbol(error):
                        raise
                    # It has just given this company's last days: the old rows stand, and the
                    # history they need is asked for again, in this session too.
                    failed = "data.provider_fetch_failed"
                    raise ProviderFetchError(failed, symbol, retryable=True) from error
            return found, start

        threads = execution_port().held_threads("asked-names", workers=AT_ONCE)
        with self._store.database.retain(read_only=False), self._store.writing():
            waiting = {threads.submit(read, symbol): symbol for symbol in symbols}
            try:
                while waiting:
                    for done in threads.wait_next(waiting):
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
                                raise ValueError(f"{symbol}: the chart changed its quote currency")
                            self._write(
                                symbol, evidence, start, through, provider.name, observed_at
                            )
                        except ProviderFetchError as error:
                            if error.code == NOT_ALLOWED:  # it was not asked, so nothing is kept
                                refused[symbol] = NOT_ALLOWED, False
                                continue
                            if error.code == NO_SUCH_COMPANY:
                                refused[symbol] = NO_SUCH_COMPANY, False
                            elif names_no_symbol(error):
                                if symbol not in held:  # else it has no price since, as in a halt
                                    refused[symbol] = NO_PRICES, False
                            elif error.retryable or error.code == "data.provider_fetch_failed":
                                refused[symbol] = error.code, True
                            else:
                                refused[symbol] = PRICES_UNUSABLE, False
                        except ValueError:  # the lists' own sanitizing or audit refused them
                            refused[symbol] = PRICES_UNUSABLE, False
                        code, again = refused.get(symbol, (None, False))
                        if code is not None and again:
                            _late[self._place, symbol] = perf_counter(), code
                        else:
                            _asked[self._place, symbol] = through, code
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
    ) -> None:
        """Keep one company's prices and actions with the audit of them, or nothing of it."""
        manifest = self._manifest(symbol)
        listing = manifest.listings[0].listing_id
        of = asked_market(symbol)
        if of is not None:
            evidence = _market_prices(symbol, of, evidence, through)
            if of.currency is None:
                manifest = asked_name_manifest(
                    self._profile, symbol, quote_currency=evidence.quote_unit
                )
        batch = sanitize_payload(manifest, provider, {symbol: evidence.daily_rows}, (symbol,))
        days = [bar.session_date for bar in batch.bars]
        first, last = min(days), max(days)
        scheduled = (
            exchange_sessions(first, last)
            if of is None
            else market_days.sessions(of, first, last).tolist()
        )
        if not {*days} <= set(scheduled):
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
                return  # The share-adjustment audit does not apply to these quote-only markets.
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
                ),
                _connection=connection,
            )
        self._store.audits.seal([receipt for receipt, _counts in audited])

    def listing_id(self, symbol: str) -> str:
        """The id of a company in a workspace, the one a list gives it too."""
        return str(self._manifest(symbol).listings[0].listing_id)

    def _manifest(self, symbol: str) -> UniverseManifest:
        """A company's one declaration, which its reads and its write share."""
        if (found := self._manifests.get(symbol)) is None:
            found = self._manifests[symbol] = asked_name_manifest(self._profile, symbol)
        return found


def _market_prices(
    symbol: str, of: Market, evidence: HydrationEvidence, through: date
) -> HydrationEvidence:
    """Admit only the declared instrument and its completed, usable source prices."""
    source = of.sources["yfinance"]
    if source.instrument_type is not None and source.instrument_type != evidence.instrument_type:
        raise ProviderFetchError(NO_SUCH_COMPANY, symbol, retryable=False)
    if of.day_ends == "midnight" and evidence.quote_zone != of.zone.key:
        raise ValueError(f"{symbol}: the chart does not use the declared day boundary")
    unit = evidence.quote_unit
    if of.currency is None:
        if unit is None or re.fullmatch("[A-Z]{3}", unit) is None:
            raise ValueError(f"{symbol}: the chart does not name its quote currency")
    else:
        units = {"GBp", "GBX"} if (of.currency, of.quote_scale) == ("GBP", 0.01) else {of.currency}
        if unit not in units:
            raise ValueError(f"{symbol}: the chart does not use the declared quote unit")
    unfinished = frozenset(evidence.provisional_sessions)
    rows = tuple(
        row
        for row in evidence.daily_rows
        if (day := date.fromisoformat(str(row["session_date"]))) <= through
        and day not in unfinished
        and (not source.zero_volume_missing or row.get("volume") != 0)
    )
    if not rows:
        raise ProviderFetchError("data.empty_payload", symbol, retryable=False)
    if of.day_ends == "midnight" and evidence.actions:
        raise ValueError(f"{symbol}: the chart carries actions for a quote-only series")
    usable = {date.fromisoformat(str(row["session_date"])) for row in rows}
    return replace(
        evidence,
        daily_rows=rows,
        adjusted_closes=tuple(
            point for point in evidence.adjusted_closes if point.session_date in usable
        ),
    )
