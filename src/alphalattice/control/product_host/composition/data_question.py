"""A question put to the data in one SELECT, what one may read, and the prices and reports of the
companies a question names."""

from __future__ import annotations

import re
import shlex
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from contextlib import closing
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from functools import cache, partial
from itertools import islice
from typing import TYPE_CHECKING, Any, Final, NamedTuple, Protocol

from alphalattice.capabilities.data import market_days
from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.data_platform.readiness import (
    daily_source_ready_at,
    latest_settled_us_session,
)
from alphalattice.control.product_host.composition.company_name_display import (
    company_names,
    name_words,
    tell_names,
    written_name,
)
from alphalattice.control.product_host.composition.company_reports import Company, bring_reports
from alphalattice.control.product_host.composition.plain_refusals import refused
from alphalattice.control.product_host.maintenance.data_update import PROFILE
from alphalattice.control.product_host.research_authoring.feature_activations import (
    activated_feature_specs,
    workspace_feature_catalog,
)
from alphalattice.control.product_host.scripts import runs
from alphalattice.control.workspace_runtime.network_access import network_access
from alphalattice.evidence.alternative_evidence.sources.admission import files_permitted
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.factor_view import Factors
from alphalattice.foundation.feature_engine.catalog.layer import FeatureCatalogLayer
from alphalattice.foundation.feature_engine.producers.reference_data import MarketReference
from alphalattice.foundation.feature_engine.storage.value_store import FeatureValueStore
from alphalattice.foundation.market_data_ops.runtime.asked_names import (
    NO_PRICES,
    NO_SUCH_COMPANY,
    AskedName,
    AskedNames,
    may_try_secondary,
)
from alphalattice.foundation.market_data_ops.runtime.filing_prices import exchange_sessions
from alphalattice.foundation.market_data_ops.sources.manifest import (
    asked_name_manifest,
    read_market_profile,
)
from alphalattice.foundation.market_data_ops.sources.providers import (
    HistoricalHydrationProvider,
    fetches_locally,
    market_provider,
)
from alphalattice.foundation.market_data_ops.storage.duckdb import (
    MarketDataRepository,
    market_store,
)
from alphalattice.foundation.market_data_ops.storage.listing_ids import asked_listing, world_listing
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    entry,
    join,
    refusal_words,
    shell,
    worded,
)
from alphalattice.interface.local_application.failure_codes import public_failure
from alphalattice.interface.local_application.message_catalog import factor_named
from alphalattice.interface.local_application.portfolio_research import (
    OperationCaller,
    PortfolioResearchOperationRequest,
)
from alphalattice.kernel.telemetry import resolved_input
from alphalattice.markets import Market, asked_market, market
from alphalattice.protocols.plugin_contract.readers import (
    MarketQuote,
    NotHeld,
    PriceWindow,
    PriceWindows,
)
from alphalattice.protocols.plugin_contract.tool import Lack, Say, told_lack

if TYPE_CHECKING:
    from pathlib import Path

    from alphalattice.control.product_host.maintenance.data_update import (
        WorkspaceDataUpdateApplication,
    )
    from alphalattice.evidence.alternative_evidence.contracts import SecIssuerRegistrySnapshot

    from .application_session import WorkspaceApplicationSession
    from .evidence_review_application import EvidenceReviewApplication
    from .goals import GoalApplication
    from .operation_route_families import WorkspaceOperationCall
    from .reported_figures_task import ReportedFigures

_OF_REPORTS: Final = re.compile(r"\b(?:figure|filing)\b", re.IGNORECASE)
"""The views that hold what companies have reported, as a statement names them."""
_LISTS: Final = "us-current-index-research"
INDEX: Final = str(market(None).reference)
"""The fund a question's figures are set beside: that of the market a name asked by its symbol alone
is of. A list's preparation brings its prices; where none has, the first question that stands beside
it does."""
BOOK: Final = "book"
STRATEGY: Final = "strategy:"
SECTOR: Final = "sector:"
_FITS: Final = 10
"""How many companies are told that fit one name."""
NO_LIST: Final = "analysis.no_list_prepared"
"""Only a prepared list answers for the name asked, and none is prepared here."""
AT_MOST: Final = 20
"""How many companies one question may send for."""
_SYMBOL: Final = re.compile(r"[A-Z][A-Z0-9]{0,5}([.-][A-Z]{1,2})?")
TOLD: Final = 20
"""How many of the companies asked about are told one by one."""
_READS_ONLY: Final = "asked_names.session_reads_only"
_BUSY: Final = timedelta(minutes=5)
"""How long a source that turned an ask away is left alone, as the lists' own download does."""
_LOOKED: Final = timedelta(minutes=1)
"""When a look among the companies held that did not end is worth another."""


class QuestionHost(Protocol):
    """What a question needs of the Host: its workspace, and the names its reviews know."""

    @property
    def workspace_session(self) -> WorkspaceApplicationSession:
        """The session that holds the workspace."""
        ...

    @property
    def review(self) -> EvidenceReviewApplication | None:
        """The reviews, whose register names companies; None where none is open."""
        ...

    @property
    def goals(self) -> GoalApplication:
        """The goals, whose clock says what day it is."""
        ...

    @property
    def reported_figures(self) -> ReportedFigures:
        """The reading of the list's reports behind the person's own work."""
        ...

    @property
    def data_update(self) -> WorkspaceDataUpdateApplication | None:
        """The daily update, whose price source a fetch asks; None where the workspace has none."""
        ...


def told(operations: QuestionHost, statement: str = "") -> str | None:
    """What an answer to `statement` must say of what the Host knows and world does not yet: the
    companies' names and lists, told to world here, and how far the reading of their reports is."""
    said = [names_told(operations)]
    if _OF_REPORTS.search(statement):
        said.append(_reports_read(operations))
    return " ".join(filter(None, said)) or None


def _reports_read(operations: QuestionHost) -> str | None:
    """Why the views of the companies' reports may not hold the whole list yet; None where they do,
    or where there is no list to read."""
    if not files_permitted(operations.workspace_session.workspace, operations.goals.clock()):
        return (
            "No company's reports are read from the SEC until the person agrees to SEC filings:"
            " `filing` and `figure` hold only what was read before."
        )
    reading = operations.reported_figures.command
    task = reading.task()
    if task is not None and reading.followed(task):
        return None
    if task is None and not reading.companies():
        return None
    done = reading.stands
    came = "" if done is None else f": {done[0]:,} of {done[1]:,} companies are in"
    return (
        f"The reports of the list's companies are not all read yet{came}. Do not take an answer"
        " over the whole list as whole; one company's come at once by `data fetch`."
    )


def names_told(operations: QuestionHost) -> str | None:
    """Tell world what the workspace alone knows, where it changed: its prices' basis, its
    companies' names and its index lists. A statement reads world and nothing else. While another
    writer has world it is not waited for: what an answer must then say of these facts."""
    opened, review = history.opened_log(), operations.review
    workspace = operations.workspace_session.workspace
    if opened is None or market_store(MarketDataRepository(workspace)) is None:
        return None
    known = tell_names(workspace, opened[1], None if review is None else review.registry)
    if known is None or "waits_since" not in known:
        return None
    if (since := known["waits_since"]) is None:
        return "The companies' names and index lists are not recorded yet: ask again in a minute."
    at = datetime.fromtimestamp(since / 1e6, UTC).strftime("%Y-%m-%d %H:%M UTC")
    return (
        f"The companies' names and index lists here are of {at}; a newer change waits to"
        " be recorded. Do not take a name or a list as settled: ask again in a minute."
    )


def factors_here(
    operations: QuestionHost, *, by_us: int | None = None
) -> Callable[[], Factors | None]:
    """What a statement asked here may read of the workspace's factors, now or at a moment."""
    return partial(_factors, operations.workspace_session.workspace, by_us)


def _factors(workspace: Path, by_us: int | None) -> Factors:
    """The factors of the workspace's installed catalog, its own included, each with its line, and
    where its values of them stand."""
    catalog = workspace_feature_catalog(workspace)
    store = FeatureValueStore(
        MarketDataRepository(workspace).path, FeatureCatalogLayer.over(catalog)
    )
    lines = {
        one.factor_id: f"{factor_named(one.factor_id)} Formula: {one.formula}"
        for one in catalog.factors
    }
    own = frozenset(one.factor_id for one in activated_feature_specs(workspace))
    return Factors(store.asked(by_us=by_us), lines, own)


def read_surface(operations: QuestionHost) -> dict[str, object]:
    """What a SELECT may read here, as it stands (`history.read_surface`)."""
    try:
        found = history.read_surface(
            waits=partial(told, operations), factors=factors_here(operations)
        )
    except DataError as error:
        return refused(public_failure(error, "experience.history_unavailable"))
    return refused("experience.history_unavailable") if found is None else found


def read_sql(
    request: PortfolioResearchOperationRequest, operations: QuestionHost
) -> dict[str, object]:
    """One agent SELECT over the registered views, read only (`history.read_sql`); refused by
    name, with the reader's own words on the statement. A script is told each column's type, since
    it makes a table of the rows, where a day's text and a text like a day read the same."""
    assert request.experience_statement is not None
    try:
        found = history.read_sql(
            statement=request.experience_statement,
            waits=partial(told, operations, request.experience_statement),
            factors=factors_here(operations),
        )
    except DataError as error:  # the read's own code, or the history unavailable
        return refused_in_words(error)
    if found is None:
        return refused("experience.history_unavailable")
    statement = request.experience_statement
    resolved_input("experience_statement", statement, statement)
    if not runs.asks():
        del found["types"]
    return found


class _Found(NamedTuple):
    """The company one asked name is taken for, or why none is."""

    symbol: str | None
    code: str | None = None
    fits: tuple[dict[str, str | None], ...] = ()
    known: bool = True
    """Whether anything here has the name; a bare symbol only the source may have is taken so."""


def _symbol(asked: str) -> str:
    symbol = asked.strip().upper()
    return symbol if asked_market(symbol) else symbol.replace("-", ".")


def _settled(of: Market, now: datetime) -> date:
    """The latest session whose daily bar can stand, by the market's own clock."""
    day = market_days.session_of(of, now)
    end = market_days.session_end(of, day)
    ready_at = daily_source_ready_at(end) if of.day_ends == "exchange_close" else end
    if now < ready_at:
        return market_days.session_of(of, market_days.day_starts(of, day) - timedelta(seconds=1))
    return day


def is_company(name: str) -> bool:
    """Whether a name asked can be a company's: it is not the index, a strategy or an industry.
    Those words mean the same to every command, so none is ever looked for as a company."""
    asked = name.strip().casefold()
    return asked not in {INDEX.casefold(), BOOK} and not asked.startswith((STRATEGY, SECTOR))


def _several(fits: Iterable[tuple[str, str | None]]) -> _Found:
    """None is taken of the companies, each a symbol and a name, that fit one name."""
    told = tuple({"symbol": symbol, "name": name} for symbol, name in islice(fits, _FITS))
    return _Found(None, "asked_names.several_fit", told)


def asked_names(workspace: Path) -> AskedNames:
    """The workspace's prices that were asked for, the index's under the id a list's preparation
    gives it."""
    index = MarketReference.spy(asked_name_manifest(PROFILE, INDEX)).manifest
    return AskedNames(workspace, PROFILE, {INDEX: index})


def without_a_list(workspace: Path) -> dict[str, object]:
    """What stands in a workspace that no list was chosen for, and the two ways on: another
    question about companies by name, and the first use, which chooses a list."""
    from alphalattice.interface.local_application.goals import (  # lazy: as asked
        first_use_begins,
    )

    asked = asked_names(workspace)
    symbols: list[str] = []
    if (apart := asked.store()) is not None:
        with closing(apart.database.connect(read_only=True)) as store:
            found = store.execute("SELECT display_symbol FROM listing ORDER BY 1").fetchnumpy()
        symbols = [one for one in found["display_symbol"].tolist() if one != INDEX]
    held = asked.held(symbols[:TOLD])
    return {
        "status": "NO_LIST_CHOSEN",
        "detail": str(worded("workspace.no_list_chosen")),
        "companies": len(symbols),
        "asked_about": [
            {"symbol": one.symbol, **_span(one.first, one.last, one.sessions)}
            for one in held.values()
            if one.first is not None and one.last is not None
        ],
        "next_commands": {
            "ask": join([*entry(workspace), "analyze", "look", "<symbol>"], shell()),
            "first_use": first_use_begins(workspace.parent, workspace)["next_command"],
        },
    }


def _members(market: MarketDataRepository) -> Collection[str]:
    """The symbols of the workspace's list as its source names it, a company whose prices did not
    pass among them; those it admitted, where it was prepared from no such list."""
    record = market.readiness.load(_LISTS)
    document: Any = None if record is None else record.active_candidate_manifest_document
    if document is not None:
        return {str(one["symbol"]) for one in document["candidates"]}
    source = market.source_admission_manifest(market_profile_id=_LISTS)
    return () if source is None else {one.symbol for one in source.listings}


def _company(
    asked: str,
    listed: Collection[str],
    called: Callable[[], Mapping[str, str]],
    renamed: Callable[[], Mapping[str, _Now] | None],
) -> _Found:
    """The company a name is of: by its symbol, by one it had before, then by the names that
    companies are `called`. Two that fit are both told and neither is taken."""
    symbol = _symbol(asked)
    if symbol != INDEX and not is_company(asked):
        return _Found(None, "asked_names.not_a_company")
    if asked_market(symbol) is not None:
        return _Found(symbol, known=False)
    if symbol in listed or symbol in called():
        return _Found(symbol)
    if _SYMBOL.fullmatch(symbol):
        if (former := renamed()) is None:  # not looked up, so the source is not asked for it
            return _Found(None, "asked_names.lookup_busy")
        if now := former.get(symbol):
            return _Found(now[0][0]) if len(now) == 1 else _several(now)
    words = name_words(asked)
    fits = [(one, name, name_words(name)) for one, name in called().items()]
    exact = [one for one in fits if one[2] == words]
    close = exact or [one for one in fits if words and {*words} <= {*one[2]}]
    if len(close) == 1:
        return _Found(close[0][0])
    if close:
        return _several((one, name) for one, name, _ in close)
    if _SYMBOL.fullmatch(symbol):  # a fund's, or one newer than the file: the source knows
        return _Found(symbol, known=False)
    return _Found(None, NO_SUCH_COMPANY)


type _Now = list[tuple[str, str | None]]
"""The symbol today and the name of each company that had one symbol before."""


def _renamed(symbols: Collection[str]) -> dict[str, _Now] | None:
    """The companies that had one of these symbols before, by it, in one read; None where the look
    did not end, as when another statement has the reader."""
    asked = ", ".join(f"('{symbol}')" for symbol in symbols)
    try:
        found = history.read_sql(
            statement=f"SELECT former, symbol, name FROM (VALUES {asked}) asked(former) JOIN"
            " company ON list_contains(string_split(former_symbols, ', '), former) ORDER BY ALL"
        )
    except DataError as error:
        # with no price held yet, no company had another symbol here
        return {} if error.failure.code == "experience.no_market" else None
    now: dict[str, _Now] = {}
    for former, symbol, name in () if found is None else found["rows"]:
        now.setdefault(former, []).append((symbol, name))
    return now


class _Asked:
    """The companies one question names, what stands here of each, and which are owed: those no
    list has a price of and whose prices end before the last settled session."""

    def __init__(self, asked: Iterable[str], operations: QuestionHost) -> None:
        """Take each name for its company. Nothing is sent for."""
        self.operations, self.now = operations, operations.goals.clock()
        self.workspace = operations.workspace_session.workspace
        self.through = latest_settled_us_session(self.now)
        self.market = market_store(MarketDataRepository(self.workspace))
        self.listed = set() if self.market is None else {*_members(self.market)}
        self._names: dict[str, str] | None = None
        stands, names = self.listed | {INDEX}, tuple(dict.fromkeys(asked))
        symbols = sorted({one for one in map(_symbol, names) if _SYMBOL.fullmatch(one)})
        former = cache(partial(_renamed, symbols))  # read once, where one is nobody's today
        self.found = {name: _company(name, stands, self.names, former) for name in names}
        taken = dict.fromkeys(one.symbol for one in self.found.values() if one.symbol)
        self.apart = asked_names(self.workspace)
        self.ids = {one: self.apart.listing_id(one) for one in taken if one in stands}
        listings = [*self.ids.values()]
        found = {} if self.market is None else self.market.raw_bar_sessions_by_listing(listings)
        # From a list's first price of a company on, the list's are the ones served.
        self.days = {one: found[listing] for one, listing in self.ids.items() if found.get(listing)}
        self.owned = [one for one in taken if one not in self.days]
        self.markets: dict[str, Market] = {}
        self.cutoffs: dict[str, date] = {}
        self.groups: dict[str, list[str]] = {}
        for symbol in self.owned:
            of = asked_market(symbol)
            group = "" if of is None else of.id
            if of is not None:
                self.markets[symbol] = of
            if group not in self.cutoffs:
                self.cutoffs[group] = self.through if of is None else _settled(of, self.now)
            self.groups.setdefault(group, []).append(symbol)
        self.owed = [
            symbol
            for group, symbols in self.groups.items()
            for symbol in self.apart.owed(symbols, self.cutoffs[group])
        ]

    @property
    def registry(self) -> SecIssuerRegistrySnapshot | None:
        """The SEC's file of companies as the workspace's reviews hold it."""
        review = self.operations.review
        return None if review is None else review.registry

    def names(self) -> dict[str, str]:
        """Each company's name by its symbol, as the SEC's file and the lists call it, read only
        where a name asked is no list's symbol."""
        if self._names is None:
            registry = self.registry
            filed = () if registry is None else registry.entries
            self._names = {
                one.ticker.replace("-", "."): written_name(one.legal_name) for one in filed
            } | company_names(self.workspace, registry)
        return self._names

    def source(self) -> HistoricalHydrationProvider | None:
        """The source of the lists' own prices, where it has a company's whole history."""
        update = self.operations.data_update
        source = read_market_profile(PROFILE).provider
        found = market_provider(self.workspace, source, None if update is None else update.provider)
        return found if isinstance(found, HistoricalHydrationProvider) else None

    def reads_only(self, caller: OperationCaller) -> bool:
        """Whether who asks may send for nothing: the service's own run, or a session that only
        reads."""
        return reads_only(caller)

    def admitted(self, caller: OperationCaller) -> HistoricalHydrationProvider | str:
        """The source that may be asked now, or why none may: the service's own run or a session
        that only reads asks, the source has no such history, or the workspace's network setting,
        which is the person's permission, does not allow it."""
        if self.reads_only(caller):
            return _READS_ONLY
        if (source := self.source()) is None:
            return "asked_names.source_lacks_history"
        if not fetches_locally(source) and not network_access(self.workspace, now=self.now).allowed:
            return "asked_names.network_not_allowed"
        return source


def reads_only(caller: OperationCaller) -> bool:
    """Whether this caller may read already-held data alone."""
    provenance = REQUEST_PROVENANCE.get()
    return caller == "SERVICE_AUTOMATION" or (provenance is not None and provenance.reads_only)


def fetch_prices(
    asked: Sequence[str], operations: QuestionHost, caller: OperationCaller = "HUMAN"
) -> dict[str, object]:
    """Bring the prices of the companies `asked` that no list has a price of up to the last settled
    session, under the workspace's network setting, and what each company with a price reported to
    the SEC, under the person's yes to filings; and tell what is held of each. Whoever may only
    read brings neither."""
    here = _Asked(asked, operations)
    source = here.admitted(caller) if here.owed else None
    stopped = source if isinstance(source, str) else None
    names, wanted = here.names(), here.owed
    if source is not None and not isinstance(source, str):
        held = {
            symbol: record
            for group, symbols in here.groups.items()
            for symbol, record in here.apart.fetch(
                symbols, source, through=here.cutoffs[group], observed_at=here.now, names=names
            ).items()
        }
    else:
        held = here.apart.told(here.owned)
    # The index stands beside every question and is no company: its filings are not looked for.
    shares = [
        Company(one, world_listing(here.ids[one]), each[0])
        for one, each in here.days.items()
        if one != INDEX
    ]
    shares += [
        Company(one, asked_listing(each.listing_id), each.first)
        for one, each in held.items()
        if each.first is not None and one != INDEX and one not in here.markets
    ]
    reports: Mapping[str, dict[str, object]] = {}
    if not here.reads_only(caller) and (shares or not here.markets):
        reports = bring_reports(
            here.workspace,
            shares,
            here.registry,
            through=here.through,
            clock=operations.goals.clock,
        )
    elif shares:  # their reports would be sent for, also where no price is owed
        stopped = _READS_ONLY
        wanted = [*dict.fromkeys([*wanted, *(one.symbol for one in shares)])]

    verified = here.listed | names.keys()
    verified.update(symbol for symbol, record in held.items() if record.sessions > 0)
    if all(here.found[name].symbol in verified for name in asked):
        resolved_input("companies", list(asked), [here.found[name].symbol for name in asked])
    through = here.through
    if len(here.cutoffs) == 1 and not here.days:
        (through,) = here.cutoffs.values()

    def tell(name: str, one: _Found) -> dict[str, Any]:
        if one.symbol is None:
            assert one.code is not None
            more: dict[str, object] = {"fits": list(one.fits)} if one.fits else {}
            if one.code == "asked_names.lookup_busy":
                more["ask_again_at"] = (here.now + _LOOKED).isoformat(timespec="seconds")
            return {"asked": name, **_why(one.code), **more}
        known = {"asked": name, "symbol": one.symbol, "name": names.get(one.symbol)}
        known |= {"reports": reports[one.symbol]} if one.symbol in reports else {}
        if have := here.days.get(one.symbol):
            return {**known, "in_a_list": True, **_span(have[0], have[-1], len(have))}
        known["in_a_list"] = one.symbol in here.listed
        lacks = _why("asked_names.list_lacks") if known["in_a_list"] else {}
        waits = _why(stopped) if stopped is not None and one.symbol in here.owed else {}
        own = held[one.symbol]
        if own.first is None and own.failure_code == NO_SUCH_COMPANY:
            return {"asked": name, **_why(NO_SUCH_COMPANY)}
        market_facts: dict[str, object] = {}
        if (of := here.markets.get(one.symbol)) is not None:
            market_facts = {
                "market": of.id,
                "currency": own.currency or of.currency,
                "quote_scale": of.quote_scale,
                "price_basis": of.sources["yfinance"].prices,
                "through": str(here.cutoffs[of.id]),
            }
            if own.last is not None:
                key = "closed_at" if of.day_ends == "exchange_close" else "ended_at"
                market_facts[key] = market_days.session_end(of, own.last).isoformat()
        if (
            own.again
            and source is not None
            and not isinstance(source, str)
            and may_try_secondary(own, source.name)
        ):
            known["may_ask_secondary_prices"] = True
        return {**known, **lacks, **_held(own, here.now), **market_facts, **waits}

    # What stops the fetch is the answer's own refusal, with its question; it still tells each name.
    if stopped is None:
        answer: dict[str, object] = {"status": "PRICES_ASKED"}
    else:
        answer = {**refused(stopped), "command": fetch_command(wanted)}
    return answer | {
        "through": str(through),
        "companies": [tell(name, one) for name, one in here.found.items()],
        "note": "A company that is in no list here is kept because it was asked about: no list, "
        "strategy or daily update reads it, and its prices stand at its last day until it is "
        "fetched again.",
    }


def fetch_command(symbols: Iterable[str]) -> str:
    """The command that brings these companies' prices."""
    return "alphalattice data fetch " + " ".join(map(shlex.quote, symbols))


class Brought(NamedTuple):
    """What a question stands on of one company it names, once the missing prices were sent for."""

    symbol: str | None
    """Its symbol today; None where no one company fits the name."""
    listed: bool = False
    """Whether an index list here holds it."""
    apart: bool = False
    """Whether it stands on prices that were asked for, since no list here has one of it."""
    first: date | None = None
    """The first day it has a price on here; None where it has none."""
    fetched_now: bool = False
    lack: Lack | None = None
    """What is missing of it, and why: its prices, or the newest of them."""
    last: date | None = None
    """The last day with a price in the asked-name store."""
    currency: str | None = None
    secondary_allowed: bool = False


def bring(
    asked: Sequence[str],
    operations: Any,
    caller: OperationCaller,
    unknown: Callable[[str], NotHeld],
) -> dict[str, Brought]:
    """Each company a question names, by the name it was asked by. The prices it lacks of those no
    list has one of are sent for by an operation of their own, as `data fetch` sends for them,
    which alone says whether they may be; a question whose companies all stand here sends nothing
    and writes nothing.

    Args:
        asked: The companies, by symbol, by a former one or by name.
        operations: The Host's operations, one of which the fetch is.
        caller: Who asks the question.
        unknown: Why a name nothing here or at the source has is refused, with the nearest.

    Raises:
        NotHeld: More than `AT_MOST` companies would have to be fetched, so none is.
    """
    here = _Asked(asked, operations)
    if len(here.owed) > AT_MOST:
        raise NotHeld("asked_names.too_many_to_fetch", has=len(here.owed), needs=AT_MOST)
    body: Mapping[str, Any] = {}
    if here.owed:
        body = operations.execute(
            PortfolioResearchOperationRequest(operation="DATA_FETCH", companies=tuple(here.owed)),
            caller=caller,
        )
    stopped = body.get("failure_code")
    came = {one["symbol"] for one in body.get("companies", ()) if one.get("fetched_now")}
    again = {
        one["symbol"]: one
        for one in body.get("companies", ())
        if "symbol" in one and one.get("ask_again_at") is not None
    }
    held = here.apart.told(here.owned)
    # One that left the lists has prices in their store, before those that were asked for.
    ids = {symbol: here.apart.listing_id(symbol) for symbol in here.owned}
    stands = None if not ids else here.market
    ranges = {} if stands is None else stands.listing_raw_ranges(tuple(ids.values()))

    def lacks(name: str, code: str, day: date | None, step: str | None = None) -> Lack:
        words = refusal_words(code)
        return Lack(
            name,
            "prices" if day is None else "newest_prices",
            "a day with a price" if day is None else f"a price on {here.through}",
            0,
            why=code,
            detail=str(words["detail"]),
            next_step=step or str(words["next_action"]),
        )

    def one_of(name: str, one: _Found) -> Brought:
        if (symbol := one.symbol) is None:
            assert one.code is not None
            if one.code == "asked_names.no_such_company":
                return Brought(None, lack=lacking(name, unknown(name)))
            if (
                one.code == "asked_names.lookup_busy"
            ):  # who it is could not be looked up now, so nothing was sent for
                again_at = (here.now + _LOOKED).isoformat(timespec="seconds")
                return Brought(None, lack=lacks(name, one.code, None, f"ask again at {again_at}"))
            fits = tuple(str(each["symbol"]) for each in one.fits)
            return Brought(None, lack=replace(lacks(name, one.code, None), nearest=fits))
        if have := here.days.get(symbol):
            return Brought(symbol, True, first=have[0])
        listed, own = symbol in here.listed, held[symbol]
        begun = (own.first, ranges.get(ids[symbol], (None, None))[0])
        first = min((day for day in begun if day is not None), default=None)
        code, step = own.failure_code, None
        if stopped is not None and symbol in here.owed:
            code, step = stopped, fetch_command(here.owed)
        elif symbol in again:
            code, step = "asked_names.source_busy", f"ask again at {again[symbol]['ask_again_at']}"
        if code is None:
            return Brought(
                symbol, listed, True, first, symbol in came, last=own.last, currency=own.currency
            )
        if first is None and code in {NO_PRICES, NO_SUCH_COMPANY} and not one.known:
            return Brought(None, lack=lacking(name, unknown(name)))
        lack = lacks(name, code, first, step)
        secondary_allowed = bool(again.get(symbol, {}).get("may_ask_secondary_prices"))
        return Brought(
            symbol,
            listed,
            True,
            first,
            symbol in came,
            lack,
            own.last,
            own.currency,
            secondary_allowed,
        )

    return {name: one_of(name, one) for name, one in here.found.items()}


def price_windows(
    operations: QuestionHost,
    brought: Sequence[Brought],
    *,
    caller: OperationCaller,
    since: str | None,
    say: Say,
) -> PriceWindows | None:
    """Offer only complete asked-name windows from the secondary source."""
    provenance = REQUEST_PROVENANCE.get()
    if caller == "SERVICE_AUTOMATION" or (provenance is not None and provenance.reads_only):
        return None
    symbols = tuple(dict.fromkeys(one.symbol for one in brought if one.symbol is not None))
    if INDEX in symbols or any(one.symbol is None for one in brought):
        return None
    workspace = operations.workspace_session.workspace
    clock = operations.goals.clock
    through = latest_settled_us_session(clock())

    def allowed() -> bool:
        return network_access(workspace, now=clock()).allowed

    try:
        prices = asked_names(workspace).secondary(symbols, through=through, admitted=allowed)
    except (DataError, OSError):
        return None
    if not prices or len(prices) != len(symbols):
        return None
    try:
        first = None if since is None else date.fromisoformat(since)
    except ValueError as error:
        raise NotHeld("analysis.day_invalid", asked=since) from error
    sessions = exchange_sessions(first, through) if first is not None and first < through else []
    source = prices[0].source
    windows = {one.symbol: dict(one.rows) for one in prices}
    if len(sessions) >= 2 and all(
        all(day in window for day in sessions) for window in windows.values()
    ):
        return PriceWindows(
            tuple(
                PriceWindow(symbol, source, tuple((day, window[day]) for day in sessions))
                for symbol, window in windows.items()
            )
        )
    failure = next(one.lack for one in brought if one.lack is not None)
    error = needed(failure.name, failure, (one.lack for one in brought if one.lack is not None))
    spans = {one.symbol: _span(one.rows[0][0], one.rows[-1][0], len(one.rows)) for one in prices}
    error.said["secondary_prices"] = {"source": source, "available": spans}
    note = " ".join(
        say("fallback_available", name=symbol, first=span["first_day"], last=span["last_day"])
        for symbol, span in spans.items()
    )
    error.said["secondary_prices_note"] = note
    error.said["detail"] = f"{failure.detail} {note}"
    raise error


def market_quote(
    operations: Any,
    name: str,
    *,
    caller: OperationCaller,
    unknown: Callable[[str], NotHeld],
) -> MarketQuote | None:
    """The latest completed quote of a single asked market symbol."""
    symbol = _symbol(name)
    if (of := asked_market(symbol)) is None:
        return None
    own = bring([name], operations, caller, unknown)[name]
    if own.lack is not None:
        raise needed(name, own.lack, [own.lack])
    apart = asked_names(operations.workspace_session.workspace)
    day = own.last
    currency = own.currency or of.currency
    if day is None or currency is None or (store := apart.store()) is None:
        raise NotHeld(NO_PRICES, asked=name)
    rows = store.raw_close_volume_observations((apart.listing_id(symbol),), start=day, through=day)
    if rows.num_rows != 1:
        raise NotHeld(NO_PRICES, asked=name)
    return MarketQuote(
        symbol=symbol,
        market=of.id,
        day=day,
        through=_settled(of, operations.goals.clock()),
        ends_at=market_days.session_end(of, day),
        price=float(rows["close"][0].as_py()),
        currency=currency,
        scale=of.quote_scale,
        basis=of.sources["yfinance"].prices,
        day_ends=of.day_ends,
    )


def lacking(name: str, why: NotHeld) -> Lack:
    """What a question lacks of a thing it names, by the refusal of it, with the nearest names that
    stand."""
    code = str(why)
    words = refusal_words(code)
    detail, step = str(words["detail"]), str(words["next_action"])
    nearest = tuple(why.said.get("nearest", ()))
    return Lack(
        name,
        "prices",
        "a day with a price",
        0,
        why=code,
        detail=detail,
        next_step=step,
        nearest=nearest,
    )


def needed(name: str, lack: Lack, lacks: Iterable[Lack]) -> NotHeld:
    """The refusal of a question for want of a company, with all it lacks."""
    said: dict[str, Any] = {"asked": name, "lacks": [told_lack(one) for one in lacks]}
    if lack.nearest:
        said["nearest"] = list(lack.nearest)
    if lack.next_step is not None and lack.next_step.startswith("alphalattice "):
        said["command"] = lack.next_step
    return NotHeld(str(lack.why), **said)


def _span(first: date, last: date, days: int) -> dict[str, object]:
    return {"first_day": str(first), "last_day": str(last), "days_with_a_price": days}


def _why(code: str) -> dict[str, object]:
    return {"why": code, "detail": refusal_words(code)["detail"]}


def _held(one: AskedName, now: datetime) -> dict[str, object]:
    """What is held of a company in no list, and why the last ask of it brought nothing."""
    told: dict[str, object] = {}
    if one.first is not None and one.last is not None:
        told |= _span(one.first, one.last, one.sessions)
        told |= {"days_without_a_price": one.missing, "fetched_now": one.fetched}
    if one.failure_code is None:
        return told
    if one.again:
        told["ask_again_at"] = (now + _BUSY).isoformat(timespec="seconds")
        return told | _why("asked_names.source_busy")
    return told | _why(one.failure_code)


def refused_in_words(error: DataError) -> dict[str, Any]:
    """A statement's or a taken table's refusal, with its owner's words on what to change."""
    code = public_failure(error, "experience.history_unavailable")
    body = refused(code)
    if code.startswith("data_take.") or code in {
        "experience.sql_invalid",
        "experience.sql_unreadable",
        "experience.sql_off_the_surface",
        "experience.sql_refused",
        "experience.no_market",
        "experience.no_factor_values",
        "experience.sql_names_no_workspace",
        "experience.sql_busy",
        "experience.sql_too_long",
        "experience.sql_too_large",
    }:
        said = error.failure.message
        body["statement_error"] = said
        body["detail"] = f"{refusal_words(code)['detail'].rstrip('.')}: {said}."
    return body


def route(call: WorkspaceOperationCall[QuestionHost]) -> dict[str, object]:
    """Serve a question to the data, the prices it needs, or the list of what one may read."""
    if call.request.operation == "DATA_FETCH":
        assert call.request.companies is not None
        return fetch_prices(call.request.companies, call.operations, call.caller)
    if call.request.operation == "DATA_SHOW":
        return read_surface(call.operations)
    return read_sql(call.request, call.operations)
