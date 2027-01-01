"""What the workspace holds of the things a tool is asked about by name: a share, the index, the
strategy at work, any other strategy, and an industry. A name is the register's (`data show`), so
it means here what it means in a statement. One read of the prices serves every name of an ask, by
the owner an opened company's page reads them from."""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING, Any, Final, Literal, NamedTuple, cast
from uuid import UUID

import numpy as np
from numpy.typing import NDArray

from alphalattice.capabilities.data import market_days
from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.own_file import OwnFile, own_file
from alphalattice.control.observation_runtime.log_reads import LogObservations
from alphalattice.control.product_host.composition.company_name_display import (
    company_names,
    listed_companies,
)
from alphalattice.control.product_host.composition.data_question import (
    BOOK,
    INDEX,
    SECTOR,
    STRATEGY,
    Brought,
    _symbol,
    asked_names,
    is_company,
    needed,
    reads_only,
)
from alphalattice.control.product_host.composition.day_facts import (
    book_cost,
    file_cost,
    listing_prices,
    settled_days,
    worth_at_opens,
)
from alphalattice.control.product_host.composition.record_operations import spoken
from alphalattice.control.product_host.composition.task_kinds import PORTFOLIO_UPDATE_TASK_KIND
from alphalattice.control.product_host.verdicts.index_days import (
    index_listing,
    judged_days,
    last_priced,
    prepared_index,
    replayed_days,
)
from alphalattice.control.task_control.authored_file import file_name
from alphalattice.control.workspace_runtime.network_access import network_access
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.calls import record_price_read
from alphalattice.foundation.data_layer.register_asked import (
    Company,
    nearest,
    quoted,
    trading_as,
)
from alphalattice.foundation.market_data_ops.publication.cross_market import (
    ClosePairs,
    close_pairs,
    rate_on,
)
from alphalattice.foundation.market_data_ops.runtime.asked_names import one_question
from alphalattice.foundation.market_data_ops.sources.h10_rates import H10_PAGE, RateKey, h10_rates
from alphalattice.foundation.market_data_ops.storage.duckdb import (
    MarketDataRepository,
    market_store,
)
from alphalattice.foundation.market_data_ops.storage.issuers import listing_issuers
from alphalattice.foundation.market_data_ops.storage.listing_markets import listing_market
from alphalattice.interface.local_application.cli_contract import refusal_words
from alphalattice.interface.local_application.company_page import sector_word
from alphalattice.interface.local_application.failure_codes import public_failure
from alphalattice.interface.local_application.message_catalog import filled
from alphalattice.interface.local_application.person_report import Language
from alphalattice.interface.local_application.portfolio_research import OperationCaller
from alphalattice.interface.local_application.strategy_page import strategy_name
from alphalattice.investment.portfolio_strategy_lab.application.advancement_task import (
    ADVANCEMENT_TASK_KIND,
)
from alphalattice.investment.portfolio_strategy_lab.application.contracts import (
    HELD_WEIGHT_EPSILON,
)
from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
    PortfolioUpdatePublication,
    portfolio_update_positions,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_scorecard import (
    on_todays_members,
)
from alphalattice.kernel.egress import sends_ending_by
from alphalattice.markets import Market, asked_market, market
from alphalattice.protocols.plugin_contract.readers import (
    AtWork,
    BookNow,
    Course,
    CurrencyMark,
    Filing,
    MarketComparison,
    MatchedShare,
    NotHeld,
    OwnDays,
    validate_until,
)

if TYPE_CHECKING:
    from alphalattice.control.product_host.composition.portfolio_operations_core import (
        _PortfolioOperationsCore,
    )
    from alphalattice.foundation.market_data_ops.publication.projection import ProjectedColumns
    from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
        PortfolioUpdatePositions,
        RunningBook,
    )

_PROFILE: Final = "us-current-index-research"
_FILINGS: Final = 3
"""How many of a company's filings are told."""
_LANGUAGES: Final[tuple[Language, ...]] = ("en", "zh")

type Floats = NDArray[np.float64]
type Days = NDArray[np.datetime64]
type BookReadback = Literal["RESEARCH_UPDATE_READBACK", "PORTFOLIO_UPDATE_READBACK"]


@dataclass(frozen=True, slots=True)
class SelectedBook:
    """The most recent eligible delivery and how this answer can use it."""

    body: Mapping[str, Any]
    in_use: bool
    readback_operation: BookReadback | None = None
    other_running: tuple[tuple[str, str], ...] = ()
    stopped_on: date | None = None
    delivery_notes: tuple[str, ...] = ()
    stands: Mapping[str, Mapping[str, Any] | NotHeld] = field(default_factory=dict)
    """With several at work, each one's own newest day or why it has none, the longest first."""


type BookDelivery = Callable[[], SelectedBook]


class _Clock(NamedTuple):
    """The prices of an ask, each read at the moment the ask is about."""

    at: Literal["CLOSE", "OPEN"]
    prices: Mapping[str, ProjectedColumns]
    spy: ProjectedColumns | None
    """The index's own; None where no price of it is here."""
    fund: str | None
    """The listing `spy` is of."""
    exchange: NDArray[np.datetime64]
    """The exchange's own sessions, from the first any of these has a price on to the last."""
    last: date
    """The lists' last session here."""
    outside: Collection[str]
    """The listings no index list here holds, whose prices may reach further."""

    def worth(self, own: ProjectedColumns) -> Floats:
        """What a dollar in a listing came to by each of its sessions."""
        return np.asarray(own.total_return if self.at == "CLOSE" else worth_at_opens(own))

    def beside(self, sessions: NDArray[np.datetime64], own: ProjectedColumns) -> Floats:
        """The same on another's sessions; NaN where it has no price."""
        return _on(sessions, own.sessions, self.worth(own))

    def index(self, sessions: NDArray[np.datetime64]) -> Floats:
        """The index on another's sessions; NaN throughout where it is not here."""
        return (
            np.full(len(sessions), np.nan) if self.spy is None else self.beside(sessions, self.spy)
        )


def _on(sessions: NDArray[np.datetime64], days: Any, values: Any) -> Floats:
    """Values a day put on other sessions; NaN on one they have none for."""
    found = np.full(len(sessions), np.nan)
    _, rows, places = np.intersect1d(sessions, days, return_indices=True)
    found[rows] = np.asarray(values)[places]
    return found


class _Names:
    """Every name the workspace can be asked about, with what stands behind it."""

    def __init__(self, operations: _PortfolioOperationsCore, *, index_alone: bool = False) -> None:
        """Read the register's companies, which every ask needs but one for the index alone."""
        self.operations, self.language = operations, spoken()
        self._told: dict[Language, dict[str, str]] = {}
        self.workspace = operations.workspace_session.workspace
        self.companies = {} if index_alone else {one.symbol: one for one in register(_asked)}
        market = None if index_alone else market_store(MarketDataRepository(self.workspace))
        source = (
            None if market is None else market.source_admission_manifest(market_profile_id=_PROFILE)
        )
        self.listings = (
            {} if source is None else {one.symbol: one.listing_id for one in source.listings}
        )
        self.symbols = {listing: symbol for symbol, listing in self.listings.items()}

    def company(self, asked: str) -> Company | None:
        """The company that holds a symbol today, or that held it before."""
        return trading_as(self.companies, asked)

    def title(self, one: Company) -> str:
        """A company's name in the language asked."""
        return self._titles(self.language).get(one.symbol) or one.name or one.symbol

    def _titles(self, language: Language) -> dict[str, str]:
        """Every company's name in a language, read once an ask."""
        if (told := self._told.get(language)) is None:
            review = self.operations.review
            english = company_names(self.workspace, None if review is None else review.registry)
            market = MarketDataRepository(self.workspace)
            told = dict(listed_companies(market, review, english, language).values())
            self._told[language] = told
        return told

    def sector(self, asked: str) -> str | None:
        """An industry by any of its words."""
        return self._sector_words().get(asked.casefold())

    def own_sector(self, asked: str) -> tuple[str, ...]:
        """The Sector a company is in, as a name to ask; none for anything else."""
        found = None if asked.casefold() == BOOK else self.company(asked)
        return () if found is None or found.sector is None else (SECTOR + found.sector,)

    def _sector_words(self) -> dict[str, str]:
        sectors = {one.sector for one in self.companies.values() if one.sector}
        return {
            word.casefold(): sector
            for sector in sectors
            for word in (sector, *(sector_word(sector, one) for one in _LANGUAGES))
        }

    def unknown(self, asked: str, strategies: Sequence[str] = ()) -> NotHeld:
        """Why a name is refused, with the nearest that stand."""
        stand = {one.casefold(): one for one in (*self.companies, INDEX, BOOK)}
        for language in _LANGUAGES:
            for symbol, title in self._titles(language).items():
                stand.setdefault(title.casefold(), symbol)
        for word, sector in self._sector_words().items():
            stand.setdefault(word, SECTOR + sector)
        for one in strategies:
            for word in _strategy_words(one):
                stand.setdefault(word, STRATEGY + one)
        plain = asked.casefold().removeprefix(SECTOR).removeprefix(STRATEGY)
        return NotHeld("analysis.name_unknown", asked=asked, nearest=nearest(plain, stand))


def register(ask: Callable[[str], Mapping[str, Any]]) -> list[Company]:
    """Every company of the register that `ask` answers from, over as many reads as its rows
    take."""
    found: list[Company] = []
    more = True
    while more:
        after = f"WHERE symbol > '{quoted(found[-1].symbol)}'" if found else ""
        read = ask(
            f"SELECT symbol, former_symbols, name, sector FROM company {after} ORDER BY symbol"
        )
        found += [Company(*row) for row in read["rows"]]
        more = read["truncated"]
    return found


def _asked(statement: str) -> Mapping[str, Any]:
    """One statement over the register's views as they stand: a look writes nothing. One that fails
    for another cause than prices that are not there keeps its own code."""
    try:
        found = history.read_sql(statement=statement)
    except DataError as error:
        if error.failure.code == "experience.no_market":  # nothing was fetched here yet
            return {"rows": [], "truncated": False}
        if error.failure.code == "experience.sql_refused":
            raise NotHeld("analysis.prices_not_held") from error
        raise
    if found is None:
        raise NotHeld("experience.history_unavailable")
    return found


def unknown_name(operations: _PortfolioOperationsCore, asked: str) -> NotHeld:
    """Why a name nothing here has is refused, with the nearest that stand."""
    return _Names(operations).unknown(asked)


def is_sector(name: str) -> bool:
    """Whether a name asked is an industry's."""
    return _is(SECTOR, name)


def of_a_list(name: str) -> bool:
    """Whether only a prepared list can answer for a name: a strategy, its book or an industry."""
    return name.upper() != INDEX and own_file(name) is None and not is_company(name)


def kind_of(name: str) -> Literal["BOOK", "SECTOR", "STRATEGY"]:
    """What a name that only a prepared list answers for asks for, before anything of it is read."""
    if is_sector(name):
        return "SECTOR"
    return "BOOK" if name.casefold() == BOOK else "STRATEGY"


def courses(
    operations: _PortfolioOperationsCore,
    names: Sequence[str],
    *,
    beside: bool = False,
    outside: Collection[str] = (),
    open_to: date | None = None,
    read_book: BookDelivery | None = None,
    read_file: Callable[[OwnFile], OwnDays] | None = None,
) -> tuple[Course, ...]:
    """What a dollar in each thing named came to, each on its own sessions and all on one clock.
    Beside a file that was judged, no price is read after the last holding it was judged on.

    Args:
        operations: The Host's operations: its workspace, its saved books and its register.
        names: A symbol, `SPY`, `book`, `strategy:<name>`, `sector:<name>` or a file's path.
        beside: After them also SPY, where a price of it is here, and, where the first is a
            company, its Sector.
        outside: The symbols among them that no index list here holds.
        open_to: The last day anything may be read to, where a later one stays closed.
        read_file: Reads the one course out of a person's file; without it no file is a name.

    Raises:
        NotHeld: A name nothing here has, with the nearest that stand; a share the workspace
            holds no price of, SPY among them; or `book` with no strategy at work.
    """
    named = asked = tuple(dict.fromkeys(name.strip() for name in names))
    files = {name: own for name in named if (own := own_file(name)) is not None}
    known = _Names(
        operations, index_alone=all(name.upper() == INDEX or name in files for name in named)
    )
    if beside:
        asked = tuple(dict.fromkeys((*asked, INDEX, *known.own_sector(asked[0]))))
    runs = {name for name in asked if name.casefold() == BOOK or _is(STRATEGY, name)}
    if files and runs:
        raise NotHeld("analysis.file_beside_opens", asked=next(iter(files)), beside=min(runs))
    held: dict[str, tuple[str, list[str]]] = {}
    for name in asked:
        if name not in runs and name not in files and name.upper() != INDEX:
            held[name] = _members(known, name, outside)
    # Before a price is read: one that is not here costs the others none of theirs.
    ran = {name: _run(known, name, read_book) for name in asked if name in runs}
    ran |= {name: _own(name, own, read_file) for name, own in files.items()}
    closed = [day for day in (open_to, *(one.open_to for one in ran.values())) if day is not None]
    open_to = min(closed, default=None)
    prepared = prepared_index(known.workspace)
    fund = index_listing(known.workspace) if prepared is None else prepared[1]
    wanted = (*(() if fund is None else (fund,)), *(one for _, own in held.values() for one in own))
    apart = {one for name, own in held.values() if name in outside for one in own}
    asked_for = tuple(dict.fromkeys(wanted))
    fetched = apart
    if fund is not None and prepared is None:
        fetched = {*apart, fund}  # before a list is prepared, the index is one that was asked for
    through = date.max if open_to is None else open_to
    prices = (
        listing_prices(known.workspace, asked_for, date.min, through, asked_for=fetched)
        if asked_for
        else {}
    )
    if fund is None or fund not in prices:
        fund = None
        if any(name.upper() == INDEX for name in named):
            raise NotHeld("analysis.prices_not_held", asked=INDEX)
        asked = tuple(name for name in asked if name != INDEX)
    if not prices:  # a strategy's own result stands on none
        if (name := next((one for one in asked if one not in ran), None)) is not None:
            raise NotHeld(
                "analysis.share_not_held" if ran else "analysis.prices_not_held", asked=name
            )
        return tuple(replace(ran[name], open_to=open_to) for name in asked)
    record_price_read((date.min, through))
    at: Literal["CLOSE", "OPEN"] = "OPEN" if runs else "CLOSE"
    of_lists = [own.sessions[-1] for one, own in prices.items() if one not in apart]
    lists = max(of_lists or [own.sessions[-1] for own in prices.values()]).item()
    spy = None if fund is None else prices[fund]
    clock = _Clock(at, prices, spy, fund, _exchange(prices), lists, apart)
    return tuple(
        replace(
            replace(ran[name], index=clock.index(ran[name].sessions))
            if name in ran
            else _held(known, clock, name, held.get(name)),
            open_to=open_to,
        )
        for name in asked
    )


@dataclass(frozen=True, slots=True)
class ListedCloseCourse:
    """The existing share projection, with the listing's market for its own clock."""

    symbol: str
    title: str
    market: Market
    prices: ProjectedColumns


def listed_closes(
    operations: _PortfolioOperationsCore, names: Sequence[str], *, outside: Collection[str]
) -> tuple[ListedCloseCourse, ...]:
    """Read named shares on their own markets, with no index added to the request."""
    known = _Names(operations)
    selected = [(name, _members(known, name, outside)) for name in names]
    listings = [ids[0] for _, (_, ids) in selected]
    prices = listing_prices(
        known.workspace,
        listings,
        date.min,
        date.max,
        asked_for={ids[0] for name, (_, ids) in selected if name in outside},
    )
    found = []
    for name, (symbol, (listing,)) in selected:
        if listing not in prices:
            raise NotHeld("analysis.share_not_held", asked=name)
        own_market = asked_market(symbol) or listing_market((listing,))
        found.append(
            ListedCloseCourse(
                symbol, known.title(known.companies[symbol]), own_market, prices[listing]
            )
        )
    if found:
        record_price_read((date.min, date.max))
    return tuple(found)


def compare_markets(
    operations: _PortfolioOperationsCore,
    ask: Callable[[Sequence[str]], Mapping[str, Brought]],
    names: Sequence[str],
    *,
    since: str | None = None,
    until: str | None = None,
    whole_history: bool = False,
    caller: OperationCaller = "SERVICE_AUTOMATION",
) -> MarketComparison | None:
    """Use the paired reader only for two cash shares of different markets."""
    if len(names) != 2 or not all(is_company(name) for name in names):
        return None
    of = tuple(asked_market(_symbol(name)) or market(None) for name in names)
    if of[0].id == of[1].id or any(one.day_ends != "exchange_close" for one in of):
        return None
    held = ask(names)
    for name, one in held.items():
        if one.first is None and one.lack is not None:
            raise needed(name, one.lack, [one.lack])
    named = [str(held[name].symbol) for name in names]
    outside = {str(one.symbol) for one in held.values() if one.apart}
    first, second = listed_closes(operations, named, outside=outside)
    first_close = market_days.close_times(first.market, first.prices.sessions)
    second_close = market_days.close_times(second.market, second.prices.sessions)
    paired = close_pairs(first_close, second_close)
    if until is not None:
        last = validate_until(until, since, first.prices.sessions[-1].item())
        kept = first.prices.sessions[paired.first] <= np.datetime64(last)
        paired = ClosePairs(paired.first[kept], paired.second[kept], paired.cutoff[kept])
    try:
        start = np.datetime64(date.fromisoformat(since), "D") if since is not None else None
    except ValueError as error:
        raise NotHeld("analysis.day_invalid", asked=since) from error
    selection: slice | NDArray[np.bool_]
    if start is not None:
        first_days = first.prices.sessions[paired.first]
        if until is not None and len(first_days):
            at = max(0, int(np.searchsorted(first_days, start, side="right")) - 1)
            start = first_days[at]
        selection = first_days >= start
    else:
        selection = (
            slice(None)
            if whole_history
            else slice(-first.market.session_count("year_sessions") - 1, None)
        )
    aligned = ClosePairs(
        paired.first[selection], paired.second[selection], paired.cutoff[selection]
    )
    left, right = aligned.first, aligned.second
    if len(left) < 2:
        raise NotHeld("analysis.no_day_in_common")
    cutoffs = first_close[left]
    currencies = sorted({one.currency for one in of if one.currency and one.currency != "USD"})
    fx = asked_market(f"{currencies[0]}=X") if currencies else None
    rate_days = market_days.prior_session_days(fx, cutoffs) if fx else cutoffs[:0]
    rates = _rates(operations, ask, currencies, rate_days) if fx else {}
    rate_endpoints = (rate_days[0].item(), rate_days[-1].item()) if rates else ()
    with one_question() as ends, sends_ending_by(ends):
        checks = h10_rates(
            {(day, currency) for day in rate_endpoints for currency in rates},
            lambda: (
                not reads_only(caller)
                and network_access(
                    operations.workspace_session.workspace, now=operations.goals.clock()
                ).allowed
            ),
        )
    issuers = listing_issuers([first.prices.listing_id, second.prices.listing_id])
    told = (
        _share(
            first, left, first_close, rates, rate_days, checks, issuers.get(first.prices.listing_id)
        ),
        _share(
            second,
            right,
            second_close,
            rates,
            rate_days,
            checks,
            issuers.get(second.prices.listing_id),
        ),
    )
    new = aligned.new_observations()
    native = (first.prices.total_return[left], second.prices.total_return[right])
    correlation = _correlation(native[0][new], native[1][new])
    usd = np.full((len(left), 2), np.nan)
    for column, (share, worth) in enumerate(zip(told, native, strict=True)):
        if share.currency == "USD":
            usd[:, column] = worth
        elif share.currency in rates:
            usd[:, column] = worth * rates[share.currency]
    one, other = (share.usd_close for share in told)
    return MarketComparison(
        _utc(cutoffs[0]),
        _utc(cutoffs[-1]),
        len(left),
        told,
        correlation,
        one - other if one is not None and other is not None else None,
        first.prices.sessions[left[new]],
        usd[new],
        last_day=first.prices.sessions[left[-1]].item() if until is not None else None,
    )


def _utc(at: np.datetime64) -> datetime:
    return datetime.fromtimestamp(int(at.astype("datetime64[us]").astype("int64")) / 1_000_000, UTC)


def _rates(
    operations: _PortfolioOperationsCore,
    ask: Callable[[Sequence[str]], Mapping[str, Brought]],
    currencies: Sequence[str],
    days: Days,
) -> dict[str, Floats]:
    """Yahoo's USD crosses, with a value only where the eligible FX day has a quote."""
    if not currencies:
        return {}
    symbols = [f"{currency}=X" for currency in currencies]
    held = ask(symbols)
    own = asked_names(operations.workspace_session.workspace)
    store = own.store()
    result = {}
    if store is None:
        return result
    for currency, symbol in zip(currencies, symbols, strict=True):
        if held[symbol].currency != currency:
            continue
        bars = store.raw_close_volume_observations(
            (own.listing_id(symbol),), start=days.min().item(), through=days.max().item()
        )
        raw = bars["close"].to_numpy()
        with np.errstate(divide="ignore", invalid="ignore"):
            result[currency] = rate_on(days, bars["session_date"].to_numpy(), 1.0 / raw)
    return result


def _share(
    course: ListedCloseCourse,
    positions: NDArray[np.int64],
    closes: Days,
    rates: Mapping[str, Floats],
    days: Days,
    checks: Mapping[RateKey, float],
    issuer_id: str | None,
) -> MatchedShare:
    currency = course.market.currency
    if currency is None:
        raise NotHeld(
            "analysis.market_comparison_unavailable", asked=course.symbol, market=course.market.id
        )
    worth = course.prices.total_return[positions]
    usd = np.ones(len(positions)) if currency == "USD" else rates.get(currency)
    rate = None if usd is None or not np.isfinite(usd[-1]) else float(usd[-1])
    first = None if usd is None or not np.isfinite(usd[0]) else float(usd[0])
    native = float(worth[-1] / worth[0])
    close = float(course.prices.close_split_adjusted[positions[-1]]) * course.market.quote_scale
    marks = []
    if currency != "USD" and len(days):
        for day, yahoo in zip((days[0].item(), days[-1].item()), (first, rate), strict=True):
            reference = checks.get((day, currency))
            difference = None if reference is None or yahoo is None else yahoo / reference - 1.0
            marks.append(CurrencyMark(day, yahoo, reference, difference, H10_PAGE))
    return MatchedShare(
        course.symbol,
        course.title,
        course.market.id,
        currency,
        _utc(closes[positions[-1]]),
        native - 1.0,
        None if first is None or rate is None else native * (rate / first) - 1.0,
        None if rate is None else close * rate,
        issuer_id,
        tuple(marks),
    )


def _correlation(first: Floats, second: Floats) -> float | None:
    """Correlate only successive observations in which both listings acquired a new close."""
    if len(first) < 3:
        return None
    left, right = (values[1:] / values[:-1] - 1.0 for values in (first, second))
    return float(np.corrcoef(left, right)[0, 1]) if np.ptp(left) and np.ptp(right) else None


def _exchange(prices: Mapping[str, ProjectedColumns]) -> NDArray[np.datetime64]:
    first = min(one.sessions[0] for one in prices.values())
    last = max(one.sessions[-1] for one in prices.values())
    return market_days.sessions(listing_market(prices), first.item(), last.item())


def _own(asked: str, own: OwnFile, read_file: Callable[[OwnFile], OwnDays] | None) -> Course:
    """A person's own file as a course at the exchange's closes, SPY not beside it yet. Nothing of
    it is kept."""
    if read_file is None:
        raise NotHeld("analysis.kind_not_taken", asked=asked, takes=["SHARE", "INDEX"])
    found = read_file(own)
    return Course(
        name=asked,
        kind="FILE",
        title=own.title,
        clock="CLOSE",
        sessions=found.sessions,
        worth=found.worth[:, None],
        index=np.full(len(found.sessions), np.nan),
        price=found.price,
        traded=found.traded,
        listed=False,
        own=found.read,
    )


def _is(prefix: str, name: str) -> bool:
    return name.casefold().startswith(prefix)


def _members(known: _Names, name: str, outside: Collection[str]) -> tuple[str, list[str]]:
    """A share or an industry by the name asked: the name it goes by here, and its listings."""
    if _is(SECTOR, name):
        if (sector := known.sector(name[len(SECTOR) :].strip())) is None:
            raise known.unknown(name)
        own = [one.symbol for one in known.companies.values() if one.sector == sector]
        return SECTOR + sector, [known.listings[one] for one in own if one in known.listings]
    if name in outside:
        known.companies.setdefault(name, Company(name, None, None, None))
        return name, [asked_names(known.workspace).listing_id(name)]
    if (company := known.company(name)) is None:
        raise known.unknown(name)
    if company.symbol not in known.listings:
        raise NotHeld("analysis.share_not_held", asked=name)
    return company.symbol, [known.listings[company.symbol]]


def _held(known: _Names, clock: _Clock, asked: str, found: tuple[str, list[str]] | None) -> Course:
    """A share, the index or an industry, from the prices."""
    if found is None:
        assert clock.fund is not None  # a name of it is refused where it is not here
        title = "\u6807\u666e 500 \u6307\u6570" if known.language == "zh" else "S&P 500"
        return _priced(clock, INDEX, title, clock.fund, None)
    name, listings = found
    listings = [one for one in listings if one in clock.prices]
    own = [clock.prices[one] for one in listings]
    if not own:
        raise NotHeld("analysis.share_not_held", asked=asked)
    if not name.startswith(SECTOR):
        company = known.companies[name]
        return _priced(clock, name, known.title(company), listings[0], company.sector)
    worth = np.column_stack([clock.beside(clock.exchange, one) for one in own])
    priced = np.flatnonzero(np.isfinite(worth).any(axis=1))
    if not len(priced):
        raise NotHeld("analysis.share_not_held", asked=asked)
    within = slice(int(priced[0]), int(priced[-1]) + 1)
    return Course(
        name=name,
        kind="SECTOR",
        title=sector_word(name[len(SECTOR) :], known.language),
        clock=clock.at,
        sessions=clock.exchange[within],
        worth=worth[within],
        index=clock.index(clock.exchange)[within],
        members=tuple(known.symbols[one] for one in listings),
        market=clock.last,
    )


def _priced(clock: _Clock, name: str, title: str, listing: str, sector: str | None) -> Course:
    own = clock.prices[listing]
    days, market = own.sessions, clock.exchange
    between = market[(market > days[0]) & (market < days[-1])]
    sessions = np.union1d(days, between)
    price = own.close_split_adjusted if clock.at == "CLOSE" else own.open_split_adjusted
    return Course(
        name=name,
        kind="INDEX" if name == INDEX else "SHARE",
        title=title,
        clock=clock.at,
        sessions=sessions,
        worth=clock.beside(sessions, own)[:, None],
        index=clock.index(sessions),
        price=_on(sessions, days, price),
        traded=_on(sessions, days, own.close_split_adjusted * own.volume_split_adjusted),
        sector=sector,
        listing=listing,
        market=clock.last if listing not in clock.outside else max(clock.last, days[-1].item()),
        listed=listing not in clock.outside,
    )


def _strategy_words(package: str) -> set[str]:
    return {package.casefold(), *(strategy_name(package, one).casefold() for one in _LANGUAGES)}


def _run(known: _Names, name: str, read_book: BookDelivery | None = None) -> Course:
    """A strategy's own result, after its costs: its saved book's replay or, of a file of the
    workspace, the days it was judged on, and for the one at work the days it has been held for
    real in their place. It reads no price: SPY is not beside it."""
    from .strategy_board import book_series, saved_books  # lazy: for a strategy alone

    operations, at_work = known.operations, name.casefold() == BOOK
    settled: Sequence[Mapping[str, Any]] = ()
    judged: Mapping[str, Any] | None = None
    next_requests: dict[str, dict[str, Any]] = {}
    if at_work:
        selected = _at_work(operations) if read_book is None else read_book()
        if not selected.in_use:
            raise NotHeld("analysis.nothing_at_work", asked=BOOK)
        body = selected.body
        package, performance = str(body["strategy_package_id"]), body["realized_performance"]
        running = operations._research_history().checkpoint(body["publication"]["checkpoint_hash"])
        settled = settled_days(operations, body, running) or ()
        task = performance["source_book_task_id"]
        saved = None if task is None else UUID(str(task))
        next_requests = {"current_holdings": {"operation": "ANALYZE_LOOK", "names": [BOOK]}}
        if selected.readback_operation == "RESEARCH_UPDATE_READBACK":
            next_requests["the_books_risk"] = {
                "operation": "BOOK_RISK",
                "task_id": str(body["task_id"]),
            }
    else:
        asked, books = name[len(STRATEGY) :].strip(), saved_books(operations)
        package = next((one for one in books if asked.casefold() in _strategy_words(one)), "")
        saved = books.get(package)
        if not package:
            package, judged = _judged(known, name, tuple(books))
    cost = file_cost() if saved is None else book_cost(operations, str(saved))
    replayed = () if saved is None else book_series(operations, saved)
    through = None
    if replayed or judged is not None:
        through = last_priced(known.workspace)
    tested = replayed_days(replayed, through) if judged is None else judged_days(judged, through)
    first = settled[0]["formation_session"] if settled else None
    before = [day for day in tested if first is None or day["formation_session"] < first]
    days = [*before, *settled]
    if not days:
        code = "analysis.strategy_without_a_day"
        if next_requests:
            raise NotHeld(
                code,
                asked=name,
                next_action="ASK_ABOUT_CURRENT_HOLDINGS",
                next_requests=next_requests,
            )
        raise NotHeld(code, asked=name)
    ends = [days[0]["entry_session"], *(day["holding_end_session"] for day in days)]
    sessions = np.array(ends, dtype="datetime64[D]")
    came = np.array([day["net_simple_return"] for day in days], dtype=np.float64)
    return Course(
        name=BOOK if at_work else STRATEGY + package,
        kind="BOOK" if at_work else "STRATEGY",
        title=strategy_name(package, known.language),
        clock="OPEN",
        sessions=sessions,
        worth=np.cumprod(np.r_[1.0, 1.0 + came])[:, None],
        index=np.full(len(sessions), np.nan),
        lived=date.fromisoformat(settled[0]["entry_session"]) if settled else None,
        cost=cost,
        # a saved book was run on its list as it stood when it was saved, a file as its card says
        todays_members=bool(before) and (judged is None or on_todays_members(judged)),
        judged=judged is not None,
        open_to=None if judged is None else date.fromisoformat(days[-1]["holding_end_session"]),
    )


def _judged(known: _Names, name: str, books: Sequence[str]) -> tuple[str, Mapping[str, Any]]:
    """A strategy file of the workspace as it stands now, by its name, with its scorecard.

    Raises:
        NotHeld: No strategy here has the name, the file has no verdict as it stands, or it was
            judged on another exchange's days.
    """
    from .strategy_judge_task import judged_file, strategy_files  # lazy: for a file alone

    asked = file_name(name[len(STRATEGY) :].strip())
    if asked not in (files := strategy_files(known.workspace)):
        raise known.unknown(name, (*books, *files))
    if (scorecard := judged_file(known.workspace, asked)) is None:
        raise NotHeld("analysis.strategy_not_judged", asked=name)
    if "venue" in scorecard:  # its days are another exchange's, and every course here keeps ours
        raise NotHeld("analysis.strategy_on_another_exchange", asked=name)
    return asked, scorecard


def _at_work(
    operations: _PortfolioOperationsCore, *, include_stopped: bool = False
) -> SelectedBook:
    """Choose the book once from the activation bindings and final History deliveries: of several
    strategies at work, the one that has run longest of those with a day."""
    from .company_days import published_update  # lazy: for the chosen book alone
    from .research_history import longest_running, started_at  # lazy: with the History it reads

    activations, manifest = operations.activations, operations.workspace_manifest
    if manifest is None:
        raise _no_delivery(operations)
    running = set() if activations is None else set(activations.running(manifest))
    if not running and not include_stopped:
        raise _no_delivery(operations)
    records = operations._research_history()
    bindings = {row.strategy_package_id: row for row in manifest.decision_updates or ()}
    active = longest_running(bindings.values(), running, records.checkpoint)
    listing = records.listing(limit=None)
    delivered = [
        row
        for row in cast(list[dict[str, Any]], listing["entries"])
        if row.get("final_delivery") and row.get("positions_session") and row.get("book")
    ]
    stands = {
        package: _day_of(package, book, delivered, listing, records.checkpoint)
        for package, book in active.items()
    }
    if not active:
        stands[""] = _newest_day(delivered, listing, {}, records.checkpoint)
    package, newest = next(
        ((name, day) for name, day in stands.items() if day and not isinstance(day, NotHeld)),
        ("", None),
    )
    if newest is None:
        refusals = [day for day in stands.values() if isinstance(day, NotHeld)]
        # A record that cannot be read is told before a strategy that only waits for its first.
        raise next(
            (one for one in refusals if str(one) != _WAITS),
            refusals[0] if refusals else _no_delivery(operations),
        )
    package = package or str(newest["strategy_package_id"])
    stopped = None
    if not active:
        binding = bindings.get(package)
        stopped = binding.closes_after if binding is not None else None
        if stopped is None and (opened := history.opened_log()) is not None:
            checkpoint = records.checkpoint(newest["checkpoint_hash"])
            if (since := started_at(checkpoint)) is not None:
                at = LogObservations(*opened).strategy_stop(package, since)
                stopped = None if at is None else at.occurred_at.astimezone().date()

    producer = newest.get("producer_kind")
    reader: BookReadback | None = None
    if producer == ADVANCEMENT_TASK_KIND:
        reader = "RESEARCH_UPDATE_READBACK"
    elif producer == PORTFOLIO_UPDATE_TASK_KIND:
        reader = "PORTFOLIO_UPDATE_READBACK"
    held = published_update(operations, newest["book"])
    notes = tuple(
        _earlier_book(name, day)
        for name, stood in sorted(stands.items())
        if include_stopped and isinstance(stood, NotHeld) and str(stood) == _WAITS
        if (day := _earlier_day(name, delivered)) is not None
    )
    others = tuple((name, strategy_name(name, spoken())) for name in active if name != package)
    return SelectedBook(
        held, bool(active), reader, others, stopped, notes, stands if len(active) > 1 else {}
    )


_WAITS: Final = "analysis.strategy_without_a_day"


def _day_of(
    package: str,
    book: RunningBook,
    delivered: Sequence[Mapping[str, Any]],
    listing: Mapping[str, Any],
    checkpoint: Callable[[str], RunningBook],
) -> Mapping[str, Any] | NotHeld:
    """A running strategy's newest delivered day, or why it has none to show: one's own refusal
    stands in its own place and never in another's."""
    from .research_history import started_at  # lazy: with the History it reads

    own = [
        row
        for row in delivered
        if row["strategy_package_id"] == package
        and checkpoint(row["checkpoint_hash"]).history_hash == book.history_hash
    ]
    try:
        newest = _newest_day(own, listing, {package: book.history_hash}, checkpoint)
    except NotHeld as error:
        return error
    if newest is not None:
        return newest
    return _waiting_for_delivery(
        package, started_at(book), earlier=_earlier_day(package, delivered)
    )


def _earlier_day(package: str, delivered: Sequence[Mapping[str, Any]]) -> str | None:
    """The last holdings day of any run of a strategy."""
    return max(
        (str(r["positions_session"]) for r in delivered if r["strategy_package_id"] == package),
        default=None,
    )


def _newest_day(
    rows: Sequence[Mapping[str, Any]],
    listing: Mapping[str, Any],
    lineages: Mapping[str, str],
    checkpoint: Callable[[str], RunningBook],
) -> Mapping[str, Any] | None:
    """The latest holdings day of these deliveries, the newest of that day. A record History
    cannot read that may hold as late a day is refused by its own code."""
    newest = max(rows, key=lambda r: (r["positions_session"], r["recorded_at"]), default=None)
    for lost in listing["blocked_entries"]:
        if lost.get("kind") not in {None, ADVANCEMENT_TASK_KIND, PORTFOLIO_UPDATE_TASK_KIND}:
            continue
        days = lost.get("positions_sessions")
        latest = max(days) if days else None
        if newest is not None and latest is not None and latest < newest["positions_session"]:
            continue
        package, cause = lost.get("strategy_package_id"), None
        if lineages and package:
            if package not in lineages:
                continue
            if (sealed := lost.get("checkpoint_hash")) is not None:
                try:
                    lineage = checkpoint(sealed).history_hash
                except (ValueError, OSError, KeyError) as error:
                    cause = error
                else:
                    if lineage != lineages[package]:
                        continue
        raise NotHeld(
            lost["failure_code"],
            asked=BOOK,
            **({"positions_for": latest} if latest else {}),
            **{name: lost[name] for name in ("task_id", "next_requests") if name in lost},
        ) from cause
    return newest


def _earlier_book(package: str, day: str) -> str:
    language = spoken()
    return filled(
        "workbench.tools.look_holdings_earlier_run",
        {"title": strategy_name(package, language), "day": day},
        locale="zh-CN" if language == "zh" else "en",
    )


def _waiting_for_delivery(
    package: str, at: datetime | None, *, earlier: str | None = None
) -> NotHeld:
    language = spoken()
    slots = {"title": strategy_name(package, language)}
    key = "holdings_waiting"
    if at is not None:
        slots["day"] = at.astimezone().date().isoformat()
        key = "holdings_waiting_since"
    detail = filled(
        f"workbench.tools.look_{key}", slots, locale="zh-CN" if language == "zh" else "en"
    )
    if earlier is not None:
        detail += " " + _earlier_book(package, earlier)
    return NotHeld(
        "analysis.strategy_without_a_day",
        asked=BOOK,
        detail=detail,
        next_requests={
            "strategy_status": {
                "operation": "RESEARCH_UPDATE_READBACK",
                "strategy_package_id": package,
            }
        },
    )


def _no_delivery(operations: _PortfolioOperationsCore) -> NotHeld:
    from alphalattice.interface.local_application.goals import first_use_here  # lazy: recovery

    first = operations.goals.first_use()
    if first is not None:
        return NotHeld(
            "analysis.nothing_at_work",
            asked=BOOK,
            next_requests={"goal": {"operation": "GOAL_SHOW", "goal_id": str(first.goal_id)}},
        )
    if operations.goals.preparation_completed():
        return NotHeld("analysis.nothing_at_work", asked=BOOK)
    workspace = operations.workspace_session.workspace
    return NotHeld(
        "analysis.nothing_at_work",
        asked=BOOK,
        next_action="BEGIN_A_FIRST_USE",
        next_command=first_use_here(workspace)["next_command"],
    )


def book_now(
    operations: _PortfolioOperationsCore, *, read_book: BookDelivery | None = None
) -> BookNow:
    """The delivered holdings, with their day and whether the strategy is in use."""
    selected = _at_work(operations) if read_book is None else read_book()
    body = selected.body
    positions, weights = _delivered_positions(body)
    package = str(body["strategy_package_id"])
    return BookNow(
        day=positions.schedule.entry_session,
        task=str(body["task_id"]),
        weights=weights,
        strategy=strategy_name(package, spoken()),
        in_use=selected.in_use,
        position_basis=positions.basis,
        readback_operation=selected.readback_operation,
        other_running=selected.other_running,
        stopped_on=selected.stopped_on,
        has_settled=bool(body["realized_performance"]["observation_count"]),
        delivery_notes=selected.delivery_notes,
        at_work=_each_at_work(operations, selected, package, positions, len(weights)),
    )


def _delivered_positions(
    body: Mapping[str, Any],
) -> tuple[PortfolioUpdatePositions, dict[str, float]]:
    """A published update's positions, and each holding's weight by its ticker, largest first."""
    value = PortfolioUpdatePublication.model_validate(body["publication"])
    earlier = tuple(PortfolioUpdatePublication.model_validate(v) for v in body.get("history", ()))
    positions = portfolio_update_positions(value, earlier)
    labels = cast(Mapping[str, str], body["listing_labels"])
    held = sorted(zip(labels.values(), positions.weights, strict=True), key=lambda one: -one[1])
    return positions, {ticker: weight for ticker, weight in held if weight > HELD_WEIGHT_EPSILON}


def _each_at_work(
    operations: _PortfolioOperationsCore,
    selected: SelectedBook,
    told: str,
    positions: PortfolioUpdatePositions,
    count: int,
) -> tuple[AtWork, ...]:
    """With several strategies at work, each one's day and number of holdings, or what it waits
    for; the one `told` whole has its own read already."""
    from .company_days import published_update  # lazy: a second strategy's day alone

    def why(code: str) -> str:
        """What a refusal says in words, or its code where it has none."""
        return str(refusal_words(code).get("detail") or code)

    refused = {} if operations.automation is None else operations.automation.refused_days()
    rows = []
    for package, stands in selected.stands.items():
        day, holds, waits = None, None, ""
        if package == told:
            day, holds = positions.schedule.entry_session, count
        elif isinstance(stands, NotHeld):
            waits = str(stands.said.get("detail") or why(str(stands)))
        else:
            try:
                own, weights = _delivered_positions(published_update(operations, stands["book"]))
                day, holds = own.schedule.entry_session, len(weights)
            except (DataError, ValueError, OSError, KeyError) as error:
                waits = why(public_failure(error, "services.unanswered"))
        if (put_off := refused.get(package)) is not None:
            outcome = cast(Mapping[str, Any], put_off["outcome"])
            waits = str(outcome.get("detail") or why(str(outcome.get("failure_code"))))
        rows.append(AtWork(strategy_name(package, spoken()), package, day, holds, waits))
    return tuple(rows)


def last_filings(_operations: _PortfolioOperationsCore, symbol: str) -> tuple[Filing, ...]:
    """A company's last filings the workspace holds, the newest first; none where it holds none."""
    read = _asked(
        f"SELECT form, public_day, period_end, title FROM filing WHERE symbol = "
        f"'{quoted(symbol)}' ORDER BY public_day DESC, title LIMIT {_FILINGS}",
    )
    return tuple(
        Filing(form, _day(public), None if period is None else _day(period), title)
        for form, public, period, title in read["rows"]
    )


def _day(value: Any) -> date:
    return value if isinstance(value, date) else date.fromisoformat(str(value))


__all__ = [
    "book_now",
    "courses",
    "is_sector",
    "last_filings",
    "of_a_list",
    "unknown_name",
]
