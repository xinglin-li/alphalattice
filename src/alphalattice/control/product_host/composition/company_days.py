"""What each company was to a book, day by day, up to one of its days: its share before and after
each rebalance, its rank by each score, and what its prices say beside them.

The days come from the book's own records: its replay's ledger until it was first held, then each
of its updates as it was issued, and the settled entry of a day no update was issued for. The ranks
are of the scores each day was chosen by: those its update sealed, else those its authority keeps.
A day neither holds is left out, never filled. A book's days are read once, with the prices of its
whole list (`company_prices`), and held: every company of it is then a column of the same read.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from contextvars import copy_context
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from functools import partial
from itertools import pairwise
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING, Any, Final, cast
from uuid import UUID

import numpy as np
import numpy.typing as npt

from alphalattice.capabilities.data import market_days
from alphalattice.capabilities.domain_contracts.bounded_memo import BoundedMemo
from alphalattice.capabilities.domain_contracts.waits import CEILING
from alphalattice.capabilities.portfolio_backtesting.execution import drift_holdings
from alphalattice.control.product_host.composition.company_name_display import (
    company_names,
    former_names,
    page_companies,
)
from alphalattice.control.product_host.composition.company_prices import (
    BACK,
    YEAR,
    ListPrices,
    known,
    list_prices,
)
from alphalattice.control.product_host.composition.day_facts import told_industries
from alphalattice.control.product_host.composition.local_web_query import (
    PUBLICATION_FIELD,
    TodayUnreadable,
    _optional,
    dated,
    dated_field,
    language_of,
    named,
)
from alphalattice.control.product_host.composition.portfolio_result_context import (
    DatedRisk,
    dated_risk,
    saved_sector_context,
)
from alphalattice.control.product_host.data_preparation.left_out import listed, listed_elsewhere
from alphalattice.control.product_host.strategies.strategy_sources import installed_authority
from alphalattice.control.product_host.verdicts.index_days import index_sessions
from alphalattice.control.task_control.contracts import TaskLifecycle
from alphalattice.foundation.market_data_ops.storage.duckdb import (
    MarketDataRepository,
    market_store,
)
from alphalattice.foundation.market_data_ops.storage.listing_markets import listing_market
from alphalattice.interface.local_application.company_page import (
    Company,
    Market,
    Moves,
    Risk,
    company_cards,
    company_page,
    not_priced,
)
from alphalattice.interface.local_application.person_report import (
    Language,
    left_out_words,
    moved,
)
from alphalattice.interface.local_application.review_page import company_review
from alphalattice.interface.local_application.web import LocalWebError
from alphalattice.investment.portfolio_strategy_lab.application.contracts import (
    HELD_WEIGHT_EPSILON,
)
from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
    PortfolioDecisionCheckpoint,
    PortfolioUpdatePublication,
    portfolio_update_positions,
)
from alphalattice.investment.portfolio_strategy_lab.application.file_book import (
    PortfolioFileCheckpoint,
)
from alphalattice.investment.portfolio_strategy_lab.policies.kept_scores import (
    Scores,
    book_recipe,
    kept_scores,
    ranks_on,
)
from alphalattice.kernel.execution import execution_port
from alphalattice.oversight.chief_risk_officer.decision.book_evidence import BookSelector

if TYPE_CHECKING:
    from concurrent.futures import Future

    from alphalattice.control.product_host.composition.portfolio_operations_core import (
        _PortfolioOperationsCore,
    )
    from alphalattice.control.product_host.composition.research_workspace import (
        ResearchWorkspaceManifest,
    )
    from alphalattice.investment.portfolio_strategy_lab.application.contracts import (
        PortfolioExecutionProgram,
    )
    from alphalattice.investment.portfolio_strategy_lab.policies.lifecycle_research import (
        LifecyclePortfolioAuthority,
    )
    from alphalattice.investment.portfolio_strategy_lab.policies.post_observed_authority import (
        FrozenHistoricalBookRecipe,
    )
    from alphalattice.investment.portfolio_strategy_lab.publication.portfolio_ledger import (
        PortfolioLedgerStore,
    )

SPAN: Final = 3 * YEAR
"""The sessions an opened company can be looked back on."""
CARD: Final = 20
"""The sessions of price on a row's own card."""
LAST_MOVES: Final = 5
"""How many of the last days that changed a book are told beside its rows."""

type Floats = npt.NDArray[np.float64]


@dataclass(frozen=True, slots=True)
class _Row:
    """One day of a book on the listing axis of the record it came from."""

    formed: date
    """The session the day's companies were chosen on."""
    listings: Sequence[str]
    held: Floats
    before: Floats | None
    """Each share just before the day's rebalance; None on a day compared with none."""


@dataclass(frozen=True, slots=True)
class _Book:
    """What a book's own records say of its days, before they stand on one axis."""

    day: date
    rows: Mapping[date, _Row]
    tickers: Mapping[str, str]
    scored: Scores
    rule: Mapping[str, int] | None
    """How many each score picks, the rank past which one leaves and in how many parts the book
    trades; None for a book weighed as a whole."""
    sectors: Mapping[str, str | None]
    """Each listing's industry on the session the last day's companies were chosen on."""
    listed: Mapping[str, str] = field(default_factory=dict)
    """The ticker of each company of its own list that is on no other list here, by its listing."""
    lived: date | None = None
    """The first day the book was held and not replayed; None where every day is the replay's."""
    chosen: Mapping[str, Any] | None = None
    """The engine's own choice of the last day (`day_facts.day_chosen`); None for a replayed day."""
    risk: DatedRisk | str | None = None
    """What the day's model says of the book, or why none does; None for a replayed day."""
    left_out: Sequence[Mapping[str, Any]] = ()
    """What was done with the companies a data fault kept from being judged for the last day, as
    its owner says it; none for a replayed day."""
    beside: Future[dict[str, Any]] | None = None
    """Those two while they are worked out on a thread of their own; None once they are here."""

    def whole(self) -> _Book:
        """The book with what was worked out beside its rows."""
        if self.beside is None:
            return self
        return replace(self, beside=None, **self.beside.result(timeout=CEILING))


@dataclass(frozen=True, slots=True)
class BookDays:
    """A book's last years of days up to the one asked, a row a day and a column a listing: the
    book's own, and every other of the workspace's list."""

    book: _Book
    days: tuple[date, ...]
    listings: tuple[str, ...]
    tickers: Mapping[str, str]
    held: npt.NDArray[np.float32]
    """Each share once the day was rebalanced; NaN on a day the book has no record of."""
    before: npt.NDArray[np.float32]
    """And just before it; NaN on a day compared with none too."""
    entered: tuple[date | None, ...]
    """The first day of the holding each company is in, or was in until the last day."""
    counted: npt.NDArray[np.int64]
    """How many days it has been held since."""
    replayed: npt.NDArray[np.int64]
    """How many of them are the replay's."""
    formed: tuple[date | None, ...]
    """The session each day's companies were chosen on; None where its scores are not kept."""
    ranks: Mapping[str, npt.NDArray[np.int16]]
    """Each company's rank then by each score that ranked any, the best 1; 0 where it was given
    none."""
    ranked_of: Mapping[str, int]
    """How many companies each of them ranked on the last day it ranked any."""
    prices: ListPrices
    names: dict[Language, dict[str, str]] = field(default_factory=dict)
    """Each company's name in a language a page has asked for, by its ticker."""

    def column(self, company: str) -> int | None:
        """Where a company stands, by its listing or its ticker; None for one it does not know."""
        for at, listing in enumerate(self.listings):
            if company in (listing, self.tickers[listing]):
                return at
        return None

    def known(self, at: int) -> bool:
        """Whether a price or a day of the book says anything of a company."""
        return self.prices.last(at) is not None or bool(np.nansum(self.held[:, at]) > 0)

    def shown(self) -> list[int]:
        """The companies the last day holds or let go."""
        last = np.nan_to_num(self.held[-1]) + np.nan_to_num(self.before[-1])
        return np.flatnonzero(last > HELD_WEIGHT_EPSILON).tolist()

    def sector(self, at: int) -> str:
        """A company's industry as the book's strategy classified it; empty for one without."""
        return self.book.sectors.get(self.listings[at]) or ""

    def risk(self) -> Risk | None:
        """How far the last day's book is expected to move, as `date_risk` answers it."""
        told = self.book.risk
        if isinstance(told, DatedRisk):
            as_of = told.as_of.isoformat()
            return Risk("", told.volatility, told.annualized, told.systematic, as_of, told.covered)
        return None if told is None else Risk(told)

    def moves(self) -> list[Moves]:
        """What the last days that changed the book did, the newest first."""
        found: list[Moves] = []
        for at in reversed(range(len(self.days))):
            if len(found) == LAST_MOVES or not np.isfinite(self.before[at]).all():
                break
            held, before = self.held[at] > HELD_WEIGHT_EPSILON, self.before[at]
            carried, change = before > HELD_WEIGHT_EPSILON, self.held[at] - before
            did = Counter(
                moved(
                    held=bool(held[one]),
                    carried=bool(carried[one]),
                    change=1e4 * float(change[one]),
                )
                for one in np.flatnonzero(held | carried)
            )
            if did.total() > did["kept"]:
                day, turned = self.days[at], float(np.abs(change).sum()) / 2.0
                lived = self.book.lived is not None and day >= self.book.lived
                found.append(Moves(day.isoformat(), did, turned, lived))
        return found

    def company(self, at: int, span: int) -> Company:
        """One column over the last sessions of a span, as the book's records tell it."""
        listing, book, entered = self.listings[at], self.book, self.entered[at]
        ticker, told = self.tickers[listing], book.risk
        share = told.shares.get(listing) if isinstance(told, DatedRisk) else None
        chosen = book.chosen or {}
        return Company(
            key=listing,
            ticker=ticker,
            days=[day.isoformat() for day in self.days[-span:]],
            close=[known(value) for value in self.prices.close[-span:, at]],
            opened=[known(value) for value in self.prices.opened[-span:, at]],
            weight=[known(value) for value in self.held[-span:, at]],
            before=[known(value) for value in self.before[-span:, at]],
            lived="" if book.lived is None else book.lived.isoformat(),
            entered="" if entered is None else entered.isoformat(),
            picked="" if entered is None else book.rows[entered].formed.isoformat(),
            since=known(self.prices.since[at]),
            counted=int(self.counted[at]),
            replayed=int(self.replayed[at]),
            parts=chosen.get("stands", {}).get(ticker, ()),
            risk=None if share is None else share[1],
            formed=["" if one is None else one.isoformat() for one in self.formed[-span:]],
            ranks={
                score: [rank or None for rank in rows[-span:, at].tolist()]
                for score, rows in self.ranks.items()
            },
            ranked_of=self.ranked_of,
            rule=book.rule,
            chosen=chosen["ranks"].get(ticker, {}) if chosen else None,
        )

    def market(
        self,
        at: int,
        names: Mapping[str, str],
        filed: str | None = None,
        former: str = "",
        language: Language = "en",
    ) -> Market:
        """What the prices say of one column, beside its industry and the index, and since a day a
        filing of it came in; `former` is the name it went by before."""
        of = listing_market((self.listings[at],))
        prices, last = self.prices, self.prices.last(at)
        sector = self.sector(at)
        alike = [
            place
            for place, listing in enumerate(self.listings)
            if sector and self.book.sectors.get(listing) == sector
        ]
        volatility, fall = prices.swings(at)
        tickers = [self.tickers[self.listings[other]] for other in prices.closest.get(at, ())]
        ticker = self.tickers[self.listings[at]]
        came, over, after = {}, {}, None
        for span, back in BACK.items():
            own, beside, index, over[span] = prices.came(at, alike, back)
            came[span] = own, beside, index
        if filed is not None:
            row = next((row for row, day in enumerate(self.days) if day.isoformat() >= filed), None)
            if row is not None:
                own, index, sessions, over["filed"] = prices.came_after(at, row)
                after = own, index, sessions
        return Market(
            name=names.get(ticker, ticker),
            sector=sector,
            came=came,
            volatility=volatility,
            fall=fall,
            traded=known(prices.traded[at]),
            through="" if last is None else self.days[last].isoformat(),
            closest=[names.get(one, one) for one in tickers],
            index=[known(value) for value in prices.index[-SPAN:]],
            index_own=[
                (day.isoformat(), known(value))
                for day, value in zip(prices.index_days, prices.index_close, strict=True)
                if self.days[-SPAN:][0] <= day <= self.days[-1]
            ],
            after=after,
            former=former,
            exchange="" if of.currency == "USD" else of.name["zh-CN" if language == "zh" else "en"],
            currency=of.currency or "USD",
            index_over={
                span: (self.days[rows[0]].isoformat(), self.days[rows[1]].isoformat())
                for span, rows in over.items()
                if rows is not None
            },
        )


_HELD: BoundedMemo[tuple[object, ...], BookDays] = BoundedMemo(
    capacity=3, cache_id="product_host.company_days"
)
"""The last days a person opened companies on, by their publication and the last price held."""
_READING: Final = Lock()
_UNDER_WAY: Final = frozenset(TaskLifecycle) - {
    TaskLifecycle.SUCCEEDED,
    TaskLifecycle.BLOCKED,
    TaskLifecycle.CANCELLED,
}
"""The states of an update that may still publish."""
_ANSWERS: BoundedMemo[tuple[object, ...], dict[str, Any]] = BoundedMemo(
    capacity=4, cache_id="product_host.book_answers"
)
"""The last answers of a book's own page, by all that can change one (`kept_portfolio`)."""
_ANSWERING: Final = Lock()


def read_workbench_company(
    operations: _PortfolioOperationsCore, query: Mapping[str, list[str]]
) -> dict[str, Any]:
    """One company beside a book on one of its days, for the page that opens it; with the day a
    filing of it came in (`filed`), what it came to since."""
    asked, language = dated(query, PUBLICATION_FIELD, "company", "filed"), language_of(query)
    asked[PUBLICATION_FIELD] = _optional(query, PUBLICATION_FIELD, publication_task_field="update")
    company, filed = named(query, "company"), dated_field(query, "filed")
    shown = _day_shown(operations, asked, language)
    days = _book_days(operations, asked, shown)
    if days is None:
        return {"status": "NO_BOOK", "date": asked["day"]}
    at = days.column(company)
    if at is None or not days.known(at):
        said: dict[str, Any] = not_priced(company, language)
        return said
    names = _names(operations, days, language)
    former = _former(operations, days.tickers[days.listings[at]])
    market = days.market(at, names, filed, former, language)
    page: dict[str, Any] = company_page(days.company(at, SPAN), market, language)
    return page | _reviewed(operations, shown, days.tickers[days.listings[at]], language)


def read_workbench_companies(
    operations: _PortfolioOperationsCore, query: Mapping[str, list[str]]
) -> dict[str, Any]:
    """Every company a day holds or let go, as its row and the small card of it show it, with what
    the last days that changed the book did, in one read."""
    asked, language = dated(query, PUBLICATION_FIELD), language_of(query)
    asked[PUBLICATION_FIELD] = _optional(query, PUBLICATION_FIELD, publication_task_field="update")
    days = _book_days(operations, asked, _day_shown(operations, asked, language))
    if days is None:
        return {"status": "NO_BOOK", "date": asked["day"]}
    names = _names(operations, days, language)
    kept_out = left_out_words(days.book.left_out, names, language)
    rows = [
        (days.company(at, CARD), names.get(ticker, ticker), days.sector(at))
        for at in days.shown()
        for ticker in [days.tickers[days.listings[at]]]
    ]
    day = days.book.day.isoformat()
    cards: dict[str, Any] = company_cards(day, rows, days.moves(), days.risk(), kept_out, language)
    return cards


def ready_companies(operations: _PortfolioOperationsCore, book: str) -> None:
    """Read a saved book's last day before a page asks for it, as the Host does once it has
    published one: the day's risk and the prices of its whole list are most of a first ask. The
    day is picked in the language a page last showed one in, in which it is composed already."""
    asked = {"day": None, "book": book, "update": None}
    shown = [cast(tuple[Any, ...], key)[-1] for key in operations.todays if len(key) > 2]
    _book_days(operations, asked, _day_shown(operations, asked, shown[-1] if shown else "en"))


def kept_portfolio(
    operations: _PortfolioOperationsCore,
    asked: tuple[str | None, ...],
    read: Callable[[], dict[str, Any]],
) -> dict[str, Any]:
    """The answer of a book's own page, which for one that runs forward is read again only once
    something it says can have changed.

    Its update is sealed, so what tells one state from another is what names the seals: the
    workspace's manifest, the prices as last written, History's own lines of the updates and the
    reviews, and the standing of the committee on the update shown, which moves with the clock.

    Args:
        operations: The Host's operations.
        asked: The page's own selectors.
        read: Reads and verifies the answer whole.

    Returns:
        The answer. One that shows no update is read each time, as every one is while an update
        is under way.
    """
    history = operations._research_history().listing(limit=None)
    lines = [
        line
        for line in cast(list[dict[str, Any]], history["entries"])
        if line["kind"] in {"CONTINUOUS_UPDATE", "CRO_REVIEW"}
    ]
    if any(line["status"] in _UNDER_WAY for line in lines):
        return read()
    assert operations.manifests is not None
    workspace = operations.workspace_session.workspace
    key = (
        str(workspace),
        _priced_at(MarketDataRepository(workspace).path),
        operations.manifests.current.manifest_hash,
        json.dumps([lines, history["blocked_entries"]], default=str),
        asked,
    )
    held: dict[str, Any] | None = _ANSWERS.get(key)
    if held is not None and _still_sits(operations, held):
        return held
    with _ANSWERING:  # a person who presses while the Host reads ahead waits for that read
        held = _ANSWERS.get(key)
        if held is None or not _still_sits(operations, held):
            held = read()
            if _updated_by(held) is not None:
                _ANSWERS[key] = held
    return held


def _updated_by(answer: Mapping[str, Any]) -> str | None:
    """The update a book's own page shows, by its Task."""
    task: str | None = (answer.get("forward_holdings") or {}).get("reading_task_id")
    return task


def _still_sits(operations: _PortfolioOperationsCore, answer: Mapping[str, Any]) -> bool:
    """Whether the committee of the update an answer shows stands as the answer says."""
    from . import committee  # lazy: a kept answer alone

    shown, task = answer["forward_holdings"], _updated_by(answer)
    assert task is not None  # no other is kept
    floor, stands = committee.floor_of(operations.goals.store, task), None
    if floor is not None and floor.opened["selector"] == shown.get("review_selector"):
        stands = committee.context(floor, operations.dispatcher.clock())
    return bool(stands == shown.get("committee_context"))


def _day_shown(
    operations: _PortfolioOperationsCore, asked: Mapping[str, str | None], language: Language
) -> dict[str, Any]:
    """The day asked for as its own page picks and shows it; NO_BOOK where no update holds it."""
    publication = asked.get(PUBLICATION_FIELD)
    exact = {PUBLICATION_FIELD: publication} if publication else {}
    try:
        return cast(
            dict[str, Any],
            operations.today(asked["day"], language, asked["book"], asked["update"], **exact),
        )
    except TodayUnreadable as error:
        raise LocalWebError(str(error)) from error


def _selected(fields: Mapping[str, Any]) -> BookSelector:
    return BookSelector(**{**fields, "update_task_id": UUID(fields["update_task_id"])})


def published_update(
    operations: _PortfolioOperationsCore, selector: Mapping[str, Any]
) -> dict[str, Any]:
    """The update a day shows, as it was published."""
    return cast(dict[str, Any], operations._published_day(_selected(selector)).update)


def _reviewed(
    operations: _PortfolioOperationsCore,
    shown: Mapping[str, Any],
    ticker: str,
    language: Language,
) -> dict[str, Any]:
    """What the day's published review found of a company, as the review's own page reads it;
    nothing for a day without one and for a company it holds nothing of."""
    if (named := shown.get("reviewed")) is None:
        return {}
    from .workbench_review import workbench_review  # lazy: a reviewed day alone

    chosen = _selected(shown["selector"])
    review = workbench_review(operations, chosen, named["publication"], language)
    found: dict[str, Any] = company_review(review, ticker)
    return found


def _names(
    operations: _PortfolioOperationsCore, days: BookDays, language: Language
) -> dict[str, str]:
    """The name a page in this language gives each company of the list, by its ticker."""
    names: dict[str, str] | None = days.names.get(language)
    if names is None:
        rows = [{"listing_id": one, "name": ticker} for one, ticker in days.tickers.items()]
        english = _recorded(operations)
        names = days.names[language] = page_companies(rows, operations.review, english, language)
    return names


def _recorded(operations: _PortfolioOperationsCore) -> dict[str, str]:
    """Each company's recorded name, by its ticker."""
    registry = None if operations.review is None else operations.review.registry
    return company_names(operations.workspace_session.workspace, registry)


def _former(operations: _PortfolioOperationsCore, ticker: str) -> str:
    """The name a company went by before; empty for one that kept its name."""
    registry = None if operations.review is None else operations.review.registry
    return former_names(operations.workspace_session.workspace, registry).get(ticker, "")


def _priced_at(market: Path) -> tuple[tuple[int, int], ...]:
    """When the workspace's prices were last written, without opening them."""
    files = (path for path in (market, market.with_name(market.name + ".wal")) if path.is_file())
    return tuple((one.st_mtime_ns, one.st_size) for one in map(Path.stat, files))


def _book_days(
    operations: _PortfolioOperationsCore,
    asked: Mapping[str, str | None],
    shown: Mapping[str, Any],
) -> BookDays | None:
    """The book's days up to the one asked: one of its updates' where it has one there (`shown`,
    `_day_shown`), else a session of the saved book's replay, its last where none is
    named, else, where no book is, the prices alone; None for a day the book named does not hold,
    for the replay of a policy of one's own, and with no prices."""
    day, book = asked["day"], asked["book"]
    workspace = operations.workspace_session.workspace
    # a day's own close comes in after its book, and a price can be corrected
    key: tuple[object, ...] = (str(workspace), _priced_at(MarketDataRepository(workspace).path))
    read: Callable[[], _Book | None] | None = None  # none for the prices alone
    if shown["status"] != "NO_BOOK":
        selector = shown["selector"]
        key += (selector["update_publication_hash"],)
        read = partial(_updated, operations, selector)
    elif book is not None:
        key += (book, day)
        on = None if day is None else date.fromisoformat(day)
        read = partial(_replayed, operations, UUID(book), on)
    elif asked["update"] is None:
        key += (day,)
    else:
        return None
    with _READING:  # a page asks for its rows and for an opened company at once
        held: BookDays | None = _HELD.get(key)
        if held is None:
            if read is None:  # no book: the days the index has a price on
                sessions = index_sessions(workspace)
                found = _unbooked(day, sessions)
            else:
                found = read()
                sessions = () if found is None else _own_sessions(workspace, found)
            if found is not None:
                held = _HELD[key] = _days(workspace, found, sessions)
    return held


def _own_sessions(workspace: Path, book: _Book) -> tuple[date, ...]:
    """The sessions of a book's own exchange up to its day, from the first one a company of it has
    a price on, as far back as an opened company is looked back on."""
    held, market = book.rows[book.day].listings, market_store(MarketDataRepository(workspace))
    ranges = {} if market is None else market.listing_raw_ranges(held, through=book.day)
    if not ranges:
        return ()
    began = max(min(first for first, _ in ranges.values()), book.day - timedelta(days=2 * SPAN))
    return tuple(market_days.sessions(listing_market(held), began, book.day).tolist())


def _unbooked(day: str | None, sessions: Sequence[date]) -> _Book | None:
    """No book: the list and its prices, up to a day or to the last there is."""
    priced = [one for one in sessions if day is None or one.isoformat() <= day]
    return _Book(priced[-1], {}, {}, {}, None, {}) if priced else None


def _replayed(operations: _PortfolioOperationsCore, book: UUID, day: date | None) -> _Book | None:
    """A saved book up to one session of its replay, or to its last; none for one a policy of
    one's own weighed, whose choices no record of ours tells."""
    application, workspace = operations.application, operations.workspace_session.workspace
    manifest = None if application is None else application.pipeline.find_for_task(book)
    if application is None or manifest is None:
        return None
    rows = _replay(application.ledger, manifest.result_hash, day or date.max)
    day = max(rows, default=None) if day is None else day
    if day is None or day not in rows:
        return None
    program = application.ledger.load_program(manifest.program_hash)
    assert operations.workspace_manifest is not None
    bound = _bound(workspace, operations.workspace_manifest, program)
    if bound is None:
        return _Book(day, rows, {}, {}, None, {})
    root, authority = bound
    sectors, tickers = _classified(workspace, root, program, rows[day].formed)
    if (recipe := book_recipe(authority, program.policy_recipe_hash)) is None:
        return None
    scored = kept_scores(root, authority, recipe, rows[day].formed, SPAN)
    rule = _rule(recipe) if authority.selected_book is None else None
    return _Book(day, rows, tickers, scored, rule, sectors)


def _updated(operations: _PortfolioOperationsCore, selector: Mapping[str, Any]) -> _Book:
    """A book up to the day one of its updates proposes, from its replay on; its risk and whom a
    fault kept out are worked out `beside`, while its days and their prices are read."""
    application, manifest = operations.application, operations.workspace_manifest
    assert application is not None and manifest is not None
    ledger, workspace = application.ledger, operations.workspace_session.workspace
    readback = published_update(operations, selector)
    value = PortfolioUpdatePublication.model_validate(readback["publication"])
    checkpoint = ledger.load_running_book(value.checkpoint_hash)
    chain = ledger.decision_history(checkpoint.history_hash)
    own = next(at for at, one in enumerate(chain) if one.content_hash == value.content_hash)
    lived, scored = _issued(ledger, chain[: own + 1])
    positions = portfolio_update_positions(value, chain[: own + 1])
    formed, first = positions.schedule.formation_session, min(lived)
    tickers: Mapping[str, str] = readback["listing_labels"]

    def told() -> dict[str, Any]:
        row = lived[positions.schedule.entry_session]
        return {
            "risk": dated_risk(
                workspace, manifest, operations.research_updates, readback, positions
            ),
            "left_out": _kept_out(operations, row, tickers),
        }

    aside = execution_port().held_threads("book-beside", workers=1)
    beside = aside.submit(copy_context().run, told)  # its request's own verified reads with it
    rows: dict[date, _Row] = {}
    sectors: Mapping[str, str | None] = {}
    others: Mapping[str, str] = {}
    task = readback["realized_performance"]["source_book_task_id"]
    saved = None if task is None else application.pipeline.find_for_task(UUID(task))
    # a strategy file's names have no score, and no study's book stands before its days
    recipe = checkpoint.recipe if isinstance(checkpoint, PortfolioDecisionCheckpoint) else None
    if saved is not None and recipe is not None:
        replayed = _replay(ledger, saved.result_hash, first)
        rows = {day: row for day, row in replayed.items() if day < first}
        program = ledger.load_program(saved.program_hash)
        if (bound := _bound(workspace, manifest, program)) is not None:
            kept = kept_scores(*bound, recipe, formed, SPAN)
            scored = {score: kept.get(score, {}) | days for score, days in scored.items()} or kept
            sectors, _ = _classified(workspace, bound[0], program, formed)
    elif isinstance(checkpoint, PortfolioFileCheckpoint):
        sectors, names = told_industries(workspace, readback, formed.isoformat())
        others = listed_elsewhere(workspace, {*names} - tickers.keys())
    return _Book(
        day=positions.schedule.entry_session,
        rows=rows | lived,
        tickers=tickers,
        scored=scored,
        rule=None if recipe is None or checkpoint.selected_book is not None else _rule(recipe),
        sectors=sectors,
        listed=others,
        lived=first,
        chosen=operations._day_chosen(readback, checkpoint) or None,
        beside=beside,
    )


def _kept_out(
    operations: _PortfolioOperationsCore, row: _Row, tickers: Mapping[str, str]
) -> Sequence[Mapping[str, Any]]:
    """What was done with the companies a data fault kept from being judged for a day, as the
    owner of those faults says it of what the day sold and holds."""
    held = {tickers[row.listings[at]] for at in np.flatnonzero(row.held > HELD_WEIGHT_EPSILON)}
    before = np.zeros(0) if row.before is None else row.before
    carried = {tickers[row.listings[at]] for at in np.flatnonzero(before > HELD_WEIGHT_EPSILON)}
    said: Sequence[Mapping[str, Any]] = operations.data_issues.left_out(
        row.formed, names=_recorded(operations), sold=carried - held, held=held
    )
    return said


def _replay(ledger: PortfolioLedgerStore, result: str, through: date) -> dict[date, _Row]:
    """Each day a saved book's replay held, up to one: the exchanges' next session after its
    companies were chosen, whatever prices the workspace holds of it.

    A share before a day's rebalance is the last day's, moved by what its companies returned until
    then; a ledger that kept no returns names none.
    """
    execution = ledger.load_execution(ledger.load_result(result).execution_ledger_hash)
    chosen_on = execution.formation_sessions
    reopened = chosen_on[-1] + timedelta(days=10)  # past the longest the exchanges stay closed
    shape, listings = execution.executed_weights_shape, execution.ordered_listing_ids
    sessions = market_days.sessions(listing_market(listings), chosen_on[0], reopened)
    entered: dict[date, date] = dict(pairwise(sessions.tolist()))

    def lane(category: str, digest: str) -> Floats:
        payload = ledger.load_lane(category=category, content_hash=digest)
        return np.frombuffer(payload, dtype="<f8").reshape(shape)

    held = lane("executed-weights", execution.executed_weights_hash)
    kept = execution.realized_simple_returns_hash
    returns = None if kept is None else lane("realized-returns", kept)
    rows: dict[date, _Row] = {}
    before: Floats | None = np.zeros(shape[1])
    for at, session in enumerate(chosen_on):
        if (day := entered[session]) > through:
            break
        rows[day] = _Row(session, listings, held[at], before)
        before = None
        if returns is not None:
            cash = 1.0 - float(held[at].sum())
            before, *_ = drift_holdings(weights=held[at], cash=cash, returns=returns[at])
    return rows


def _issued(
    ledger: PortfolioLedgerStore, chain: Sequence[PortfolioUpdatePublication]
) -> tuple[dict[date, _Row], Scores]:
    """Each day a book was held since it began, and the scores each update sealed.

    A day is told by the update issued for it, as its own page is; one no update was issued for,
    by the entry settled for it afterwards, on the axis of the update before. A company that entry
    was to buy and could not was held on no day.
    """
    settled: dict[date, _Row] = {}
    issued: dict[date, _Row] = {}
    scored: Scores = {}
    axis: tuple[str, ...] = ()
    for at, value in enumerate(chain):
        point = ledger.load_running_book(value.input_checkpoint_hash or value.checkpoint_hash)
        axis = axis or point.ordered_listing_ids
        for entry in (*value.events, value.active_entry):
            if entry is not None:
                before = entry.pretrade_weights
                schedule = entry.entry.schedule
                settled[schedule.entry_session] = _Row(
                    schedule.formation_session,
                    axis,
                    _shares(entry.entry.weights),
                    None if before is None else _shares(before),
                )
        axis = point.ordered_listing_ids
        positions = portfolio_update_positions(value, tuple(chain[: at + 1]))
        carried = None if positions.preceding is None else _shares(positions.preceding).copy()
        if carried is not None:
            for left in value.left_holdings:  # gone before the day's comparison began
                carried[axis.index(left.listing_id)] = left.weight
        schedule = positions.schedule
        issued[schedule.entry_session] = _Row(
            schedule.formation_session, axis, _shares(positions.weights), carried
        )
        if (proposal := value.pending_proposal) is not None and isinstance(
            point, PortfolioDecisionCheckpoint
        ):
            parts = getattr(proposal.input, "components", None) or (proposal.input,)
            for component, part in zip(point.recipe.components, parts, strict=True):
                scores = np.array([np.nan if v is None else v for v in part.scores], dtype=float)
                scores[~np.array(part.decision_eligible, dtype=bool)] = np.nan
                scored.setdefault(component.component_id, {})[part.formation_session] = (
                    part.ordered_listing_ids,
                    scores,
                )
    for day in settled.keys() & issued.keys():
        plan, done = issued[day], settled[day]
        if plan.listings == done.listings:
            stood = done.held if done.before is None else np.maximum(done.held, done.before)
            held = np.where(stood > HELD_WEIGHT_EPSILON, plan.held, 0.0)
            issued[day] = _Row(plan.formed, plan.listings, held, plan.before)
    return settled | issued, scored


def _shares(weights: Sequence[float]) -> Floats:
    return np.asarray(weights, dtype=np.float64)


def _bound(
    workspace: Path, manifest: ResearchWorkspaceManifest, program: PortfolioExecutionProgram
) -> tuple[Path, LifecyclePortfolioAuthority] | None:
    """The authority a saved book was chosen by, where the workspace still keeps it."""
    try:
        found: tuple[Path, LifecyclePortfolioAuthority] | None = installed_authority(
            workspace, manifest, program.alpha_evidence_manifest_hash
        )
    except (ValueError, OSError):
        return None
    return found


def _classified(
    workspace: Path, root: Path, program: PortfolioExecutionProgram, formed: date
) -> tuple[Mapping[str, str | None], Mapping[str, str]]:
    """Each listing's industry on a session, as a saved book's strategy classified it, and its
    ticker; none where the record is no longer kept."""
    try:
        sectors, tickers = saved_sector_context(workspace, root, program.sector_map_hash, formed)
    except (ValueError, OSError, KeyError):
        return {}, {}
    return sectors["by_listing"], tickers


def _rule(recipe: FrozenHistoricalBookRecipe) -> dict[str, int]:
    return {"picks": recipe.top_k, "leaves": recipe.exit_rank, "parts": recipe.tranches}


def _days(workspace: Path, book: _Book, sessions: Sequence[date]) -> BookDays:
    """The last years of a book's days on one axis: its own companies, then the list's others."""
    recorded = sorted(book.rows)
    symbols = listed(MarketDataRepository(workspace)) | dict(book.listed)
    taken = set(book.tickers.values())
    others = [listing for listing, ticker in symbols.items() if ticker not in taken]
    own = (listing for day in reversed(recorded) for listing in book.rows[day].listings)
    listings = tuple(dict.fromkeys((*own, *others)))
    columns = {listing: at for at, listing in enumerate(listings)}
    # a record's own axis stands at the same columns for as long as the list stays the same
    places: dict[int, list[int]] = {}

    def spread(day: date, side: str) -> Floats:
        if day not in book.rows or (values := getattr(book.rows[day], side)) is None:
            return np.full(len(listings), np.nan)
        axis = book.rows[day].listings
        if id(axis) not in places:
            places[id(axis)] = [columns[name] for name in axis]
        full = np.zeros(len(listings))
        full[places[id(axis)]] = values
        return full

    earlier = [day for day in sorted({*sessions, *recorded}) if day < book.day]
    days = (*earlier[-(SPAN - 1) :], book.day)
    counted, replayed, begun = _running(
        np.array([spread(day, "held") for day in recorded]).reshape(len(recorded), len(listings)),
        np.array([book.lived is None or day < book.lived for day in recorded], dtype=np.bool_),
    )
    entered = [None if at < 0 else recorded[at] for at in begun.tolist()]
    kept = set.intersection(*map(set, book.scored.values())) if book.scored else set[date]()
    chosen_on = [book.rows[day].formed if day in book.rows else None for day in days]
    formed = tuple(day if day in kept else None for day in chosen_on)

    ranks = {s: rows for s, rows in ranks_on(book.scored, columns, formed).items() if rows.any()}

    def shares(side: str) -> npt.NDArray[np.float32]:
        return np.array([spread(day, side) for day in days], dtype=np.float32)

    formed_on = chosen_on[-1] or days[-1]
    prices = list_prices(workspace, listings, days, formed_on, entered, counted > 0)
    return BookDays(
        book=book.whole(),
        days=days,
        listings=listings,
        tickers={one: book.tickers.get(one) or symbols.get(one) or one for one in listings},
        held=shares("held"),
        before=shares("before"),
        entered=tuple(entered),
        counted=counted,
        replayed=replayed,
        formed=formed,
        ranks=ranks,
        ranked_of={s: int(rows[rows.any(axis=1)][-1].max()) for s, rows in ranks.items()},
        prices=prices,
    )


def _running(
    held: Floats, replay: npt.NDArray[np.bool_]
) -> tuple[npt.NDArray[np.int64], npt.NDArray[np.int64], npt.NDArray[np.int64]]:
    """How many days each company has been held without a break to the last one, or to the one
    before for a company the last let go; how many of them were replayed; and the row the first of
    them is, -1 for a company in no such holding."""
    if not len(held):
        none = np.zeros(held.shape[1], dtype=np.int64)
        return none, none, none - 1
    every = held > HELD_WEIGHT_EPSILON
    running = every.copy()
    if len(every) > 1:
        running[-1] |= every[-2]
    running = np.logical_and.accumulate(running[::-1])[::-1] & every
    counted = running.sum(axis=0)
    begun = np.where(counted > 0, running.argmax(axis=0), -1)
    return counted, running[replay].sum(axis=0), begun


__all__ = ["read_workbench_companies", "read_workbench_company", "ready_companies"]
