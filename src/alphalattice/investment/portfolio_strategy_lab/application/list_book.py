"""A dated list held as a book of its own: what a strategy on that list has to beat.

`list_market` is a replay's market side made from a list and its raw prices alone: each day's
members, who can be traded, and what each holding earns from one open to the next, by the
installed one-session method. `hold_the_list` holds every member that can be traded in equal
shares, on the engine every strategy runs on. It decides at the close of the first session of a
month and of any session that changes the list, and enters at the next open.

A held name with no bar follows the Daily's rule (`SESSIONS_WITHOUT_A_BAR`): it is valued at its
last official close, takes its whole move, with any dividend, when it trades again, and after that
many sessions in a row leaves for cash at that close. An exit is no order, so it costs nothing,
and only a renewal buys the name back. Nothing here is stored and no price is estimated."""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from itertools import pairwise
from typing import Final, Literal, NamedTuple, cast

import numpy as np
import numpy.typing as npt
import pyarrow as pa

from alphalattice.capabilities.alpha_modeling.contracts import alpha_model_array_content_hashes
from alphalattice.capabilities.portfolio_backtesting.active_metrics import (
    TRADING_SESSIONS_PER_YEAR,
)
from alphalattice.capabilities.portfolio_backtesting.clocks import ScoredFormationClock
from alphalattice.capabilities.portfolio_backtesting.contracts import (
    PortfolioBacktestWorkspace,
    PortfolioCostPolicy,
    PortfolioDecisionProvider,
    PortfolioPerSideCostAssumption,
    PortfolioTargetDecision,
    PortfolioWalkForwardState,
    RebalanceClock,
)
from alphalattice.capabilities.portfolio_backtesting.execution import TOLERANCE, drift_holdings
from alphalattice.capabilities.portfolio_backtesting.segments import (
    run_portfolio_walk_forward_segment,
)
from alphalattice.capabilities.portfolio_backtesting.state import (
    initial_portfolio_walk_forward_state,
)
from alphalattice.foundation.causal_outcomes.execution.compile import (
    ExecutionOpenColumns,
    ExecutionOpens,
    _action_dividends,
    execution_values_for_columns,
)
from alphalattice.foundation.causal_outcomes.execution.contracts import (
    CausalExecutionSchedulePoint,
)
from alphalattice.foundation.causal_outcomes.execution.methods import (
    ExecutionDividendWindows,
    build_one_session_recipe,
)
from alphalattice.foundation.causal_outcomes.execution.readers import planned_local_qa_schedule
from alphalattice.foundation.data_layer.calls import record_price_read
from alphalattice.foundation.feature_engine.runtime.strategy_days import (
    ListOver,
    workspace_manifest,
)
from alphalattice.foundation.market_data_ops.returns.execution import (
    admitted_open_to_open_simple_returns,
)
from alphalattice.foundation.market_data_ops.sources.contracts import CorporateActionEvent
from alphalattice.foundation.market_data_ops.storage import coverage, world_reads
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.foundation.market_data_ops.storage.listing_terms import listing_terms_history
from alphalattice.foundation.market_data_ops.storage.market_moments import markets_at
from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
    SESSIONS_WITHOUT_A_BAR,
)
from alphalattice.investment.portfolio_strategy_lab.application.lot_execution import (
    LotSchedule,
    OrderSizing,
    PaperBook,
    PaperMarket,
    PaperPrices,
    PaperWalk,
)
from alphalattice.kernel.identity import identity_blake3, tagged_blake3
from alphalattice.markets import Market

type FloatArray = npt.NDArray[np.float64]
type BoolArray = npt.NDArray[np.bool_]
type Days = npt.NDArray[np.datetime64]

NO_BAR: Final = np.datetime64("NaT", "D")


class ListBookRefused(ValueError):
    """What a list lacks to be held, named before any day of it is walked."""


class ListExit(NamedTuple):
    """A name that left a book for want of a bar: on which session, at the close of which one,
    and the share of the book it was."""

    listing_id: str
    session: date
    last_close: date
    share: float


@dataclass(frozen=True, slots=True)
class ListMarket:
    """A list's market side, one row a decision and one column a member or opening holding.

    A return is NaN where a book could not have held the name: before its first bar, and after its
    exit until it trades again. In the row it leaves in, its share is cash and earns nothing."""

    points: tuple[CausalExecutionSchedulePoint, ...]
    ordered_listing_ids: tuple[str, ...]
    member: BoolArray
    tradable: BoolArray
    """It has a bar on the decision's session that can be read."""
    execution_available: BoolArray
    """It has an official open, with a trade in it, on the entry's session."""
    realized_simple_returns: FloatArray
    leaves: BoolArray
    """At this entry, and at none before it, it has had no bar for the Daily's number of sessions:
    what a book holds of it is cash from here, and the next renewal's to use."""
    close_moves: FloatArray
    """The decision session's official close over its own open, less one; zero without a bar that
    can be read. What a book held at that open is worth at the close it decides at."""
    last_bar: Days
    """Its newest bar's session at the end of this holding; where it leaves, at this entry."""
    unread: Days
    """The first session of this holding, if any, whose bar is there and has no price."""
    content_hash: str
    """These lanes, the method and the rule that made them, as one identity."""
    over: ListOver | None = None
    """The list these are, over the sessions decided on; None on a side made for one day."""
    paper: PaperMarket | None = None
    reference: FloatArray | None = None

    @property
    def formation_sessions(self) -> tuple[date, ...]:
        """The sessions at whose closes the book decides or holds."""
        return tuple(point.formation_session for point in self.points)

    @property
    def annual_sessions(self) -> float:
        """How many sessions a figure a year is measured by: those of its exchange."""
        if self.paper is None:
            return TRADING_SESSIONS_PER_YEAR
        return float(self.paper.venue.session_count("annual_sessions"))

    @property
    def equal_weight_sector_exposure(self) -> FloatArray:
        """No sector is read here: one exposure that is zero for all."""
        return np.zeros(1)

    @property
    def sector_exposure_matrix(self) -> FloatArray:
        """No sector is read here: one exposure that is zero for all."""
        return np.zeros((1, len(self.ordered_listing_ids)))

    capacity_evidence_available = False
    """A name may be held from its first bar, before its volume has a history."""


def list_market(
    *,
    universe: str,
    points: Sequence[CausalExecutionSchedulePoint],
    members: Mapping[date, Collection[str]],
    held: Collection[str] = (),
    bars: Mapping[str, pa.Table],
    actions: Mapping[str, Sequence[CorporateActionEvent]],
    revision: str,
    venue: Market | None = None,
    lots: Mapping[str, LotSchedule] | None = None,
    capital: Decimal | None = None,
    settlement_us: int | None = None,
) -> ListMarket:
    """The market side of a list whose `members` are named for each decision of `points`.

    `held` adds opening holdings to the price axis. `members` alone defines the membership
    of each session. `bars` and `actions` are read together at the store's `revision`.
    A member the store has no bar of is in the list and never held."""
    points = tuple(points)
    names = {name for point in points for name in members[point.formation_session]}
    names.update(held)
    listings = tuple(sorted(names))
    axis = sorted(
        {d for p in points for d in (p.formation_session, p.entry_session, p.holding_end_session)}
    )
    days = np.asarray(axis, dtype="datetime64[D]")
    method = build_one_session_recipe()
    windows = ExecutionDividendWindows(recipe=method, ordered_sessions=axis, points=points)
    decided = np.asarray([p.formation_session for p in points], dtype="datetime64[D]")
    shape = (len(points), len(listings))
    column = {name: at for at, name in enumerate(listings)}
    member: BoolArray = np.zeros(shape, dtype=np.bool_)
    for row, point in enumerate(points):
        member[row, [column[name] for name in members[point.formation_session]]] = True
    tradable: BoolArray = np.zeros(shape, dtype=np.bool_)
    available: BoolArray = np.zeros(shape, dtype=np.bool_)
    leaves: BoolArray = np.zeros(shape, dtype=np.bool_)
    returns: FloatArray = np.full(shape, np.nan)
    moves: FloatArray = np.zeros(shape)
    last_bar: Days = np.full(shape, NO_BAR, dtype="datetime64[D]")
    unread: Days = np.full(shape, NO_BAR, dtype="datetime64[D]")
    for name, at in column.items():
        table = bars.get(name)
        if table is None or not table.num_rows:
            continue
        dividends = _action_dividends(tuple(actions.get(name, ())), through=axis[-1])
        opens = ExecutionOpens(table)
        tradable[:, at], moves[:, at] = _at_decision(table, opens, decided)
        available[:, at], returns[:, at], leaves[:, at], last_bar[:, at], unread[:, at] = (
            _over_windows(table, opens, dividends, windows, days)
        )
    lanes = (member, tradable, available, returns, leaves, moves, last_bar, unread)
    for lane in lanes:
        lane.setflags(write=False)
    days_held = (last_bar.view(np.int64), unread.view(np.int64))
    made_from = [
        "ListMarket",
        method.recipe_hash,
        str(SESSIONS_WITHOUT_A_BAR),
        revision,
        *(f"{p.formation_session} {p.entry_session} {p.holding_end_session}" for p in points),
        *listings,
        *alpha_model_array_content_hashes(
            (member, tradable, available, returns, leaves, moves, *days_held)
        ),
    ]
    paper = None
    if venue is not None and venue.paper_capital is not None:
        held_lots = lots or {}
        prices = {
            name: PaperPrices.of(bars[name], actions.get(name, ()), split_adjusted=True)
            for name in listings
            if name in bars and bars[name].num_rows
        }
        paper = PaperMarket(
            venue,
            listings,
            points,
            prices,
            held_lots,
            capital,
            settlement_us,
            frozen=settlement_us is not None,
        )
        made_from.extend((venue.id, str(capital or venue.paper_capital)))
        if settlement_us is not None and "half_day_settlement" in venue.rules:
            made_from.append(str(settlement_us))
        made_from.extend(f"{name} {held_lots.get(name)}" for name in listings)
    content_hash = tagged_blake3(identity_blake3("\n".join(made_from).encode("utf-8")))
    over = ListOver.of(universe, members, [point.formation_session for point in points])
    return ListMarket(points, listings, *lanes, content_hash, over, paper)


def _priced(bars: ExecutionOpenColumns) -> BoolArray:
    """Where a bar has a price at its open, whether or not anybody traded in the session."""
    return np.asarray(bars.present & np.isfinite(bars.open) & (bars.open > 0.0), dtype=bool)


def _opened(bars: ExecutionOpenColumns) -> BoolArray:
    """Where the installed method admits an open."""
    return np.asarray(_priced(bars) & (bars.volume > 0), dtype=bool)


def _gone(sessions: Days, newest: npt.NDArray[np.intp], at: Days, axis: Days) -> BoolArray:
    """Where a listing whose newest bar by `at` is `newest` has had none for the Daily's number of
    sessions in a row, that one included."""
    since = axis[np.maximum(np.searchsorted(axis, at) - (SESSIONS_WITHOUT_A_BAR - 1), 0)]
    return np.asarray((newest >= 0) & (sessions[newest] < since), dtype=bool)


def _at_decision(
    table: pa.Table, opens: ExecutionOpens, sessions: Days
) -> tuple[BoolArray, FloatArray]:
    """Where a listing has a bar with an open, a close and a volume, as an order needs one, and
    that session's move from its open to its close."""
    rows = opens.row_offsets(sessions)
    bars = opens.columns(rows)
    close: FloatArray = table.column("close").to_numpy()[rows]
    readable = np.asarray(_opened(bars) & np.isfinite(close) & (close > 0), dtype=np.bool_)
    moves: FloatArray = np.zeros(rows.shape)
    moves[readable] = close[readable] / bars.open[readable] - 1.0
    return readable, moves


def _over_windows(
    table: pa.Table,
    opens: ExecutionOpens,
    dividends: Mapping[date, float],
    windows: ExecutionDividendWindows,
    axis: Days,
) -> tuple[BoolArray, FloatArray, BoolArray, Days, Days]:
    """One listing's columns over the windows: can it be entered, what it earns, does it leave,
    its newest bar, and a bar without a price.

    A window with an open traded at both ends is the installed method's. At an end whose bar has
    a price and no volume the listing is valued at that price, and no order is made in it. At an
    end with no bar it is valued at its last official close; a dividend dated while it has none
    counts once, in the window that ends at its next bar or where it leaves."""
    entry_days, end_days = windows.entry_days, windows.holding_days
    entry = opens.columns(opens.row_offsets(entry_days))
    end = opens.columns(opens.row_offsets(end_days))
    amounts = windows.read(dividends)
    amounts.require_complete()
    returns = execution_values_for_columns(entry, end, amounts.values).simple_return.copy()
    sessions: Days = table.column("session_date").to_numpy().astype("datetime64[D]")
    closes: FloatArray = table.column("close").to_numpy()
    entry_last: npt.NDArray[np.intp] = np.searchsorted(sessions, entry_days, side="right") - 1
    end_last: npt.NDArray[np.intp] = np.searchsorted(sessions, end_days, side="right") - 1
    gone = _gone(sessions, entry_last, entry_days, axis)
    leaves = gone & ~np.concatenate(([False], gone[:-1]))
    going = _gone(sessions, end_last, end_days, axis)
    can_enter, can_end = _opened(entry), _opened(end)
    priced_entry, priced_end = _priced(entry), _priced(end)
    first = np.where(entry.present, entry.open, closes[entry_last])
    last = np.where(end.present, end.open, closes[end_last])
    valued = (
        (entry_last >= 0)
        & ~gone
        & ~(can_enter & can_end)
        & (~entry.present | priced_entry)
        & (~end.present | priced_end)
        & np.isfinite(first)
        & np.isfinite(last)
        & (first > 0)
        & (last > 0)
    )
    paid = np.zeros(first.shape)
    for row in np.flatnonzero(valued & (end.present | going)):
        since = sessions[entry_last[row]]
        paid[row] = sum(
            cash
            for day, cash in sorted(dividends.items())
            if since < np.datetime64(day, "D") <= end_days[row]
        )
    returns[valued] = admitted_open_to_open_simple_returns(
        first[valued], last[valued], paid[valued]
    )
    returns[leaves] = 0.0
    at_last = np.where(leaves, entry_last, end_last)
    newest = np.where(at_last >= 0, sessions[at_last], NO_BAR)
    unread = np.where(
        entry.present & ~priced_entry,
        entry_days,
        np.where(end.present & ~priced_end, end_days, NO_BAR),
    )
    return can_enter, returns, leaves, newest, unread


def formation_points(
    first: date, through: date, *, of: Market | None = None
) -> tuple[CausalExecutionSchedulePoint, ...]:
    """The decisions from `first` on, each holding ended by `through`."""
    return tuple(
        point
        for point in planned_local_qa_schedule(first, through, of=of)
        if first <= point.formation_session and point.holding_end_session <= through
    )


def read_list_market(
    store: MarketDataRepository,
    members: Callable[[date], Collection[str]],
    *,
    held: Collection[str] = (),
    universe: str,
    first: date,
    through: date,
    venue: Market | None = None,
    known_us: int | None = None,
) -> ListMarket:
    """Read each day's list and prices for members and opening holdings from `store`.

    Decide from `first` on, with each holding ended by `through`."""
    points = formation_points(first, through, of=venue)
    named = {p.formation_session: members(p.formation_session) for p in points}
    listings = {name for day in named.values() for name in day}
    listings.update(held)
    scope = sorted(listings)
    reference = None
    if venue is not None and venue.paper_capital is not None and venue.reference:
        manifest = workspace_manifest(store, of=venue)
        reference = coverage.tickers(store, manifest).get(venue.reference)
        if reference is None:
            raise ListBookRefused(f"No reference price is held for {venue.reference}.")
    read = scope if reference is None else sorted({*listings, reference})
    snapshot = store.raw_market(read, first=first, through=through)
    # The loaded bars include the earlier sessions that initialized the holdings.
    # The store orders each table by session, so the observed bounds need no second read.
    days = [bars.column("session_date") for bars in snapshot.bars.values() if bars.num_rows]
    if days:
        record_price_read(
            (min(axis[0].as_py() for axis in days), max(axis[-1].as_py() for axis in days))
        )
    lots = None
    if venue is not None and venue.paper_capital is not None:
        if known_us is None:
            raise ValueError("No held time was supplied for the native board lots.")
        named_at = markets_at(store.path, [known_us], scope, through, through)
        symbols = {} if named_at is None else named_at[0].symbols
        by_symbol = {symbols.get(name, name): name for name in scope}
        terms = listing_terms_history(
            by_symbol, known_us, workspace=world_reads.workspace(store.path)
        )
        lots = {name: terms[symbol] for symbol, name in by_symbol.items() if symbol in terms}
    loaded = list_market(
        universe=universe,
        points=points,
        members=named,
        held=held,
        bars=snapshot.bars,
        actions=snapshot.actions,
        revision=snapshot.revision,
        venue=venue,
        lots=lots,
        settlement_us=known_us,
    )
    if reference is None:
        return loaded
    assert venue is not None and venue.reference is not None
    indexed = list_market(
        universe=venue.reference,
        points=points,
        members=dict.fromkeys(named, (reference,)),
        bars=snapshot.bars,
        actions=snapshot.actions,
        revision=snapshot.revision,
    )
    returns = indexed.realized_simple_returns[:, 0]
    if not np.isfinite(returns).all():
        raise ListBookRefused(f"The reference {venue.reference} has an unreadable holding price.")
    return replace(loaded, reference=returns)


@dataclass(frozen=True, slots=True)
class BookPath:
    """What a book earned and traded at each entry, and what it then held."""

    gross_simple_returns: FloatArray
    one_way_turnovers: FloatArray
    executed_weights: FloatArray
    lost_all: date | None = None
    """The entry at which nothing was left of the book: it holds and earns nothing from there."""
    net_native: FloatArray | None = None
    paper: PaperBook | None = None
    native_charges: Decimal | None = None
    cash_left_by_lots: Decimal | None = None
    order_sizing: OrderSizing | None = None

    def net_simple_returns(self, bps_per_side: Decimal | int) -> FloatArray:
        """The returns after costs, on the convention every strategy is measured by."""
        if self.net_native is not None:
            return self.net_native
        rate = PortfolioPerSideCostAssumption.from_bps_per_side(bps_per_side).platform_cost_bps
        return np.asarray(
            PortfolioCostPolicy().net_simple_returns(
                gross_simple_returns=self.gross_simple_returns,
                one_way_turnovers=self.one_way_turnovers,
                cost_bps=rate,
            )
        )


@dataclass(frozen=True, slots=True)
class HeldList:
    """A list held in equal shares, and beside it the same book had each name that left been worth
    nothing at its exit."""

    market_hash: str
    formation_sessions: tuple[date, ...]
    ordered_listing_ids: tuple[str, ...]
    renewals: tuple[date, ...]
    held: BookPath
    if_worthless: BookPath
    exits: tuple[ListExit, ...]
    sessions_without_a_price: Mapping[str, int]
    """Each member that could not be bought on some of its days, and on how many."""


def _renewed_to(aim: Callable[[int, FloatArray], FloatArray]) -> PortfolioDecisionProvider:
    """A book that goes to what `aim` answers for a renewal's row and what it holds by then, and
    on any other day stays as it is."""

    def decide(
        *,
        formation_index: int,
        pretrade_weights: FloatArray,
        decision_mode: Literal["REBALANCE", "HOLD"],
        **_unread: FloatArray,  # what the book was worth, which no such book asks
    ) -> PortfolioTargetDecision:
        renews = decision_mode == "REBALANCE"
        target = aim(formation_index, pretrade_weights) if renews else pretrade_weights
        return PortfolioTargetDecision(target, None, decision_mode, requires_risk_forecast=False)

    return decide


def _equal_shares(market: ListMarket) -> PortfolioDecisionProvider:
    """Every member that can be traded in equal shares of what is not stuck in a name without a
    bar."""

    def aim(row: int, held: FloatArray) -> FloatArray:
        tradable = market.tradable[row]
        wanted = market.member[row] & tradable
        target = np.where(tradable, 0.0, held)
        target[wanted] = (1.0 - float(target.sum())) / np.count_nonzero(wanted)
        return target

    return _renewed_to(aim)


def hold_the_list(market: ListMarket) -> HeldList:
    """Hold every member that can be traded in equal shares, renewed at the first session of each
    month and at each change of the list.

    Raises:
        ListBookRefused: A renewal finds nobody to hold, or a name the book would hold has a bar
            that cannot be read; the first such day and name are said before any day is walked.
    """
    sessions, renewals = market.formation_sessions, _renewals(market)
    _require_inputs(market, frozenset(renewals))
    clock, shares = ScoredFormationClock(renewals), _equal_shares(market)
    held, exits = walk_with_exits(market, shares, clock)
    worthless, _ = walk_with_exits(market, shares, clock, exits_pay=0.0) if exits else (held, ())
    unpriced = np.count_nonzero(market.member & ~market.tradable, axis=0)
    return HeldList(
        market.content_hash,
        sessions,
        market.ordered_listing_ids,
        tuple(sessions[row] for row in renewals),
        held,
        worthless,
        exits,
        {
            name: int(count)
            for name, count in zip(market.ordered_listing_ids, unpriced, strict=True)
            if count
        },
    )


def _renewals(market: ListMarket) -> tuple[int, ...]:
    """The rows a list is renewed on: the first session of each month, and each change of it."""
    sessions = market.formation_sessions
    return tuple(
        row
        for row, day in enumerate(sessions)
        if not row
        or (day.year, day.month) != (sessions[row - 1].year, sessions[row - 1].month)
        or bool((market.member[row] != market.member[row - 1]).any())
    )


def hold_shares(market: ListMarket, shares: FloatArray) -> BookPath:
    """Hold each name at one share of the book all the time, the rest in cash, renewed when the
    list is: what a book that never chose a day would have been. A name that cannot be traded at a
    renewal keeps what is held of it, and its share waits in cash until it can."""

    def aim(row: int, held: FloatArray) -> FloatArray:
        tradable = market.tradable[row]
        target = np.where(tradable, shares, held)
        room = 1.0 - float(target[~tradable].sum())
        if (asked := float(target[tradable].sum())) > room:
            target = np.where(tradable, target * (room / asked), target)
        return target

    path, _ = walk_with_exits(market, _renewed_to(aim), ScoredFormationClock(_renewals(market)))
    return path


def _require_inputs(market: ListMarket, renewals: Collection[int]) -> None:
    """Follow who an equal-share book holds, without what it is worth, and refuse the first day it
    could not be held on."""
    held: BoolArray = np.zeros(len(market.ordered_listing_ids), dtype=bool)
    for row, day in enumerate(market.formation_sessions):
        if row in renewals:
            tradable = market.tradable[row]
            wanted = market.member[row] & tradable
            if not wanted.any():
                raise ListBookRefused(f"no member can be traded on {day}")
            # no trade at the open leaves an order in cash; a bar without a price is refused
            entry = np.datetime64(market.points[row].entry_session, "D")
            _refuse_unread(market, row, wanted & (market.unread[row] == entry))
            held = np.where(market.execution_available[row] & tradable, wanted, held)
        _refuse_unread(market, row, held & np.isnan(market.realized_simple_returns[row]))
        held &= ~market.leaves[row]


class Filled(NamedTuple):
    """A whole book as the entry of one row left it: what a walk can go on from."""

    row: int
    weights: FloatArray
    cash: float


def _refuse_unread(market: ListMarket, row: int, lacking: BoolArray) -> None:
    """Refuse the first of the `lacking` names, with the session of its bar."""
    for at in np.flatnonzero(lacking)[:1]:
        found = market.unread[row, at]
        on = market.last_bar[row, at] if np.isnat(found) else found
        raise ListBookRefused(f"{market.ordered_listing_ids[at]} has a bar on {on} without a price")


def walk_with_exits(
    market: ListMarket,
    decide: PortfolioDecisionProvider,
    clock: RebalanceClock,
    *,
    exits_pay: float = 1.0,
    entry_observer: Callable[[int, FloatArray, float], None] | None = None,
    after: Filled | None = None,
    paper_book: PaperBook | None = None,
) -> tuple[BookPath, tuple[ListExit, ...]]:
    """Walk a book over `market` on the engine, from empty at its first row or on from the entry
    `after`. What it holds of a name that leaves is cash from that entry on, at `exits_pay` of its
    last close, and free for the next decision.

    The engine carries the name through that one row, where it earns nothing, so a decision taken
    before the exit was known cannot spend it. `entry_observer` hears each entry as it is: the
    row, the weights held and the cash, that share among it. A book all of whose worth left at
    nothing has lost everything: its walk ends there (`BookPath.lost_all`).

    The walk reads no mandate, no volume and no average return, which a list's market side does
    not have."""
    first, state = 0, initial_portfolio_walk_forward_state(len(market.ordered_listing_ids))
    paper = (
        None
        if market.paper is None
        else PaperWalk(
            market.paper,
            book=paper_book,
            after=None if after is None else after.row,
            leaves={
                row: tuple(market.ordered_listing_ids[i] for i in np.flatnonzero(gone))
                for row, gone in enumerate(market.leaves)
                if gone.any()
            },
            exits_pay=exits_pay,
        )
    )
    if after is not None:
        if paper is None:
            held, cash, _ = drift_holdings(
                weights=after.weights,
                cash=after.cash,
                returns=market.realized_simple_returns[after.row],
            )
        else:
            assert market.paper is not None
            if paper_book is None:
                raise ListBookRefused("The kept book has no native shares or settlement cash.")
            day = market.points[after.row].holding_end_session
            held, cash = market.paper.weights(paper.before(day), day)
        first = after.row + 1
        state = PortfolioWalkForwardState(held, cash, after.weights, after.cash)
    leaving: npt.NDArray[np.intp] = np.flatnonzero(market.leaves.any(axis=1)) + 1
    stops = sorted({*leaving[leaving > first].tolist(), len(market.points)})
    told = (
        None
        if entry_observer is None
        else _without_exits(market, entry_observer, pays=exits_pay if paper is not None else 1.0)
    )
    gross: list[float] = []
    turnovers: list[float] = []
    weights: list[tuple[float, ...]] = []
    exits: list[ListExit] = []
    lost_all = None
    for start, stop in pairwise((first, *stops)):
        walked = run_portfolio_walk_forward_segment(
            workspace=cast(PortfolioBacktestWorkspace, market),
            decision_provider=decide,
            start_index=start,
            stop_index=stop,
            initial_state=state,
            rebalance_clock=clock,
            entry_observer=told,
            market_entry=None if paper is None else paper.entry,
        )
        gross += walked.gross_simple_returns
        turnovers += walked.one_way_turnovers
        weights += walked.executed_weights
        state = walked.final_state
        prior = state.pretrade_weights if paper is None else np.asarray(walked.executed_weights[-1])
        left = np.flatnonzero(market.leaves[stop - 1] & (prior > TOLERANCE))
        if not left.size:
            continue
        exits += [
            ListExit(
                market.ordered_listing_ids[at],
                market.points[stop - 1].entry_session,
                market.last_bar[stop - 1, at].item(),
                walked.executed_weights[-1][at],
            )
            for at in left
        ]
        weights[-1] = tuple(np.where(market.leaves[stop - 1], 0.0, weights[-1]).tolist())
        if paper is None:
            lost = float(state.pretrade_weights[left].sum()) * (1.0 - exits_pay)
            gross[-1] = (1.0 + gross[-1]) * (1.0 - lost) - 1.0
        else:
            lost = 1.0 if paper.net[-1] == -1.0 else 0.0
        if 1.0 - lost <= TOLERANCE:
            lost_all, rest = market.points[stop - 1].entry_session, len(market.points) - stop
            gross += [0.0] * rest
            turnovers += [0.0] * rest
            weights += [(0.0,) * len(market.ordered_listing_ids)] * rest
            if paper is not None:
                paper.net += [0.0] * rest
            break
        if paper is not None:
            continue
        state = PortfolioWalkForwardState(
            *_paid_out(state.pretrade_weights, state.pretrade_cash, left, exits_pay),
            *_paid_out(state.optimizer_reference, state.optimizer_reference_cash, left, exits_pay),
        )
    path = BookPath(
        np.asarray(gross),
        np.asarray(turnovers),
        np.asarray(weights),
        lost_all,
        None if paper is None else np.asarray(paper.net),
        None if paper is None else paper.book,
        None if paper is None else paper.charges,
        None if paper is None else paper.cash_left_by_lots,
        None if paper is None else paper.sizing,
    )
    return path, tuple(exits)


def _without_exits(
    market: ListMarket, observer: Callable[[int, FloatArray, float], None], *, pays: float
) -> Callable[[int, FloatArray, float], None]:
    """`observer`, told what an entry held of a name that left there as the cash it is."""

    def told(row: int, executed: FloatArray, cash: float) -> None:
        left = market.leaves[row]
        observer(row, np.where(left, 0.0, executed), cash + pays * float(executed[left].sum()))

    return told


def _paid_out(
    weights: FloatArray, cash: float, left: npt.NDArray[np.intp], pays: float
) -> tuple[FloatArray, float]:
    """A book whose names `left` became cash at `pays` of their worth, as shares of what it is
    then worth."""
    kept = weights.copy()
    share = float(kept[left].sum())
    kept[left] = 0.0
    worth = 1.0 - share * (1.0 - pays)
    kept /= worth
    kept.setflags(write=False)
    return kept, (cash + share * pays) / worth
