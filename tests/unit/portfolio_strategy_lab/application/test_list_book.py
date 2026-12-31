"""A dated list held as a book: who is held on each day, what each day earns, and who leaves."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

import numpy as np
import pyarrow as pa
import pytest

from alphalattice.capabilities.portfolio_backtesting.clocks import ScoredFormationClock
from alphalattice.capabilities.portfolio_backtesting.contracts import PortfolioTargetDecision
from alphalattice.foundation.causal_outcomes.execution.contracts import (
    CapturedMarketBar,
    CausalExecutionSchedulePoint,
    LocalQAMarketSnapshot,
)
from alphalattice.foundation.market_data_ops.sources.contracts import CorporateActionEvent
from alphalattice.foundation.market_data_ops.storage import world_reads
from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
    PortfolioEntryBook,
    PortfolioObservedSettlement,
    settle_outcome,
)
from alphalattice.investment.portfolio_strategy_lab.application.list_book import (
    ListBookRefused,
    hold_the_list,
    list_market,
    walk_with_exits,
)
from alphalattice.investment.portfolio_strategy_lab.application.lot_execution import (
    ListingLot,
    PaperBook,
    fill_paper_book,
)
from alphalattice.investment.portfolio_strategy_lab.application.strategy_book import LastBook
from alphalattice.investment.portfolio_strategy_lab.application.strategy_judge import (
    JudgedFile,
    facts,
)
from alphalattice.markets import market

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/application/list_book.py"

HASH = "blake3:" + "0" * 64


def _weekdays(first: date, count: int) -> list[date]:
    days = (first + timedelta(days=n) for n in range(2 * count + 7))
    return [day for day in days if day.weekday() < 5][:count]


def _points(days: list[date]) -> tuple[CausalExecutionSchedulePoint, ...]:
    """Decide at each close, enter at the next open, end at the one after."""
    return tuple(
        CausalExecutionSchedulePoint(
            sequence=n + 1,
            formation_session=days[n],
            formation_close_at=datetime.combine(days[n], time(20), UTC),
            entry_session=days[n + 1],
            entry_open_at=datetime.combine(days[n + 1], time(14), UTC),
            holding_end_session=days[n + 2],
            holding_end_open_at=datetime.combine(days[n + 2], time(14), UTC),
            actual_session_span=2,
        )
        for n in range(len(days) - 2)
    )


@dataclass(frozen=True)
class Prices:
    """Each name's open and close by day, None where it has no bar, its dividends, and the bars
    nobody traded in, by name and day."""

    days: list[date]
    bars: dict[str, list[tuple[float, float] | None]]
    paid: dict[str, dict[int, float]]
    untraded: frozenset[tuple[str, int]] = frozenset()

    def tables(self) -> dict[str, pa.Table]:
        return {
            name: pa.table(
                {
                    "session_date": pa.array(
                        [d for d, bar in zip(self.days, bars, strict=True) if bar], pa.date32()
                    ),
                    "open": pa.array([bar[0] for bar in bars if bar], pa.float64()),
                    "close": pa.array([bar[1] for bar in bars if bar], pa.float64()),
                    "volume": pa.array(
                        [
                            0 if (name, n) in self.untraded else 1000
                            for n, bar in enumerate(bars)
                            if bar
                        ],
                        pa.int64(),
                    ),
                }
            )
            for name, bars in self.bars.items()
        }

    def actions(self) -> dict[str, tuple[CorporateActionEvent, ...]]:
        return {
            name: tuple(
                CorporateActionEvent(name, "p", self.days[n], "CASH_DIVIDEND", cash_amount=cash)
                for n, cash in sorted(self.paid.get(name, {}).items())
            )
            for name in self.bars
        }

    def market(self, members: list[set[str]], *, points=None, revision: str = HASH):
        return list_market(
            universe="us-current-index-research",
            points=points or _points(self.days),
            members=dict(zip(self.days, members, strict=False)),
            bars=self.tables(),
            actions=self.actions(),
            revision=revision,
        )


FLAT = (100.0, 100.0)


def _by_hand() -> tuple[Prices, list[set[str]]]:
    """Eighteen sessions, the fourteenth the first of June, at 100 but for what is said here."""
    days = _weekdays(date(2025, 5, 14), 18)
    assert days[13] == date(2025, 6, 2)
    bars = {name: [FLAT] * 18 for name in ("JOINS", "LEAVES", "PAYS", "STAYS", "STOPS", "WAITS")}
    bars["PAYS"] = [FLAT] * 3 + [(98.0, 98.0)] * 15  # two dollars paid on the fourth
    bars["WAITS"] = [FLAT] * 4 + [None, None] + [(110.0, 110.0)] * 12
    bars["STOPS"] = [FLAT] * 7 + [(100.0, 90.0)] + [None] * 7 + [(95.0, 95.0)] * 3
    always = {"PAYS", "STAYS", "STOPS", "WAITS"}
    members = [always | ({"LEAVES"} if n < 9 else {"JOINS"}) for n in range(16)]
    return Prices(days, bars, {"PAYS": {3: 2.0}}), members


def _held(book, name) -> list[float]:
    """What the book has in `name` at each entry, in percent of itself."""
    at = book.ordered_listing_ids.index(name)
    return [round(100 * row[at], 9) for row in book.held.executed_weights]


@pytest.mark.proves("portfolio_strategy_lab.a_list_is_held_as_a_book")
def test_a_small_list_is_held_as_worked_by_hand():
    """Every day of a book of a hundred dollars, each number small enough to check by head."""
    prices, members = _by_hand()
    book = hold_the_list(prices.market(members))
    assert book.renewals == tuple(prices.days[n] for n in (0, 9, 13))
    wealth = np.cumprod(1 + book.held.gross_simple_returns) * 100
    # flat through the dividend; WAITS comes back at 110; STOPS closes at 90 and stays there
    assert np.round(wealth, 9).tolist() == [100.0] * 4 + [102.0] * 2 + [100.0] * 10
    of_102 = round(2000 / 102, 9)
    assert _held(book, "LEAVES") == [20.0] * 5 + [of_102] * 2 + [20.0] * 2 + [0.0] * 7
    assert _held(book, "JOINS") == [0.0] * 9 + [20.5] * 4 + [25.0] * 3
    # two days without a bar: held at 100, then the whole move; five: out at 90, back by no bar
    assert _held(book, "WAITS")[3:6] == [20.0, 20.0, round(2200 / 102, 9)]
    assert _held(book, "STOPS")[7:] == [18.0] * 4 + [0.0] * 5
    assert np.round(book.held.one_way_turnovers, 9).tolist() == (
        [0.5] + [0.0] * 8 + [0.215] + [0.0] * 3 + [0.09] + [0.0] * 2
    )


@pytest.mark.proves("portfolio_strategy_lab.a_list_is_held_as_a_book")
@pytest.mark.parametrize(
    ("name", "days", "no_bar"),
    [
        pytest.param("STAYS", range(5, 9), None, id="four-days-between-two-renewals"),
        pytest.param("STAYS", (10,), 10, id="a-renewal-that-cannot-trim-it"),
        pytest.param("PAYS", (3,), None, id="the-day-it-pays"),
        pytest.param("WAITS", (6,), None, id="the-day-its-bars-come-back"),
        pytest.param("JOINS", (10,), 10, id="the-day-it-would-be-bought"),
    ],
)
def test_a_day_nobody_traded_a_name_is_priced_and_has_no_order(name, days, no_bar):
    """regression (12-24, ten real years of the default list): thirteen names of 471 have quoted
    days without a trade, and no strategy on that list could be judged. Such a day is worth its
    quote and pays its dividend once; what would be bought then waits, as with no bar."""
    prices, members = _by_hand()
    quoted = hold_the_list(
        Prices(prices.days, prices.bars, prices.paid, frozenset((name, n) for n in days)).market(
            members
        )
    )
    bars = {listing: list(rows) for listing, rows in prices.bars.items()}
    if no_bar is not None:
        bars[name][no_bar] = None
    known = hold_the_list(Prices(prices.days, bars, prices.paid).market(members))

    np.testing.assert_allclose(
        quoted.held.gross_simple_returns, known.held.gross_simple_returns, atol=1e-15
    )
    np.testing.assert_allclose(
        quoted.held.executed_weights, known.held.executed_weights, atol=1e-15
    )
    assert [e.listing_id for e in quoted.exits] == [e.listing_id for e in known.exits]


@pytest.mark.proves("portfolio_strategy_lab.a_list_names_each_name_that_left")
def test_a_name_that_left_is_shown_with_what_it_could_have_cost():
    """The exit names its day, its last close and its share; the book beside it, in which the
    name was worth nothing there, ends that share lower."""
    prices, members = _by_hand()
    book = hold_the_list(prices.market(members))
    ((name, day, last_close, share),) = book.exits
    assert (name, day, last_close) == ("STOPS", prices.days[12], prices.days[7])
    assert share == pytest.approx(0.18)
    assert np.prod(1 + book.held.gross_simple_returns) == pytest.approx(1.0)
    assert np.prod(1 + book.if_worthless.gross_simple_returns) == pytest.approx(0.82)
    # it trades again the morning after its fifth session without a bar: it still left at that close
    prices.bars["STOPS"][13:15] = [(95.0, 95.0)] * 2
    ((_, day, last_close, _),) = hold_the_list(prices.market(members)).exits
    assert (day, last_close) == (prices.days[12], prices.days[7])


@pytest.mark.proves("portfolio_strategy_lab.a_list_names_each_name_that_left")
def test_a_book_whose_every_name_was_worth_nothing_ends_there():
    """The one name of a list stops trading and another joins later. The list goes on from the
    name's last close; the book beside it lost everything at that entry, by name."""
    prices, _ = _by_hand()
    members = [{"STOPS"} if n < 13 else {"STAYS"} for n in range(16)]
    book = hold_the_list(prices.market(members))
    beside = book.if_worthless
    assert (book.held.lost_all, beside.lost_all) == (None, prices.days[12])
    assert np.prod(1 + book.held.gross_simple_returns) == pytest.approx(0.9)
    assert beside.gross_simple_returns[11:].tolist() == [-1.0] + [0.0] * 4
    assert not beside.executed_weights[11:].any() and not beside.one_way_turnovers[12:].any()


@pytest.mark.proves("portfolio_strategy_lab.a_list_names_each_name_that_left")
def test_a_book_that_would_have_lost_everything_is_said_to_have():
    """The one name of a list stops trading: held at its last close the book goes on, and had the
    name paid nothing it would have lost all it had."""
    days = _weekdays(date(2025, 6, 2), 42)  # its next renewal is the first of July
    bars = {"STOPS": [(100.0, 100.0)] * 5 + [None] * 37, "STAYS": [(50.0, 50.0)] * 42}
    side = Prices(days, bars, {}).market([{"STOPS"}] * 12 + [{"STAYS"}] * 28)
    listed = hold_the_list(side)
    last = LastBook(side.formation_sessions[-1], 40, ({},), (1.0,), {})
    judged = JudgedFile(
        side, listed.held, listed.if_worthless, listed.exits, listed, pa.table({}), 0, 0, 0, last
    )

    said = facts(judged, bps_per_side=0)

    assert listed.if_worthless.lost_all is not None
    for book in (said["strategy"], said["held_list"]):
        assert [left["listing_id"] for left in book["left"]] == ["STOPS"]
        assert book["yearly_return"] == pytest.approx(0.0)
        assert book["yearly_return_if_those_paid_nothing"] == -1.0


@pytest.mark.proves("portfolio_strategy_lab.a_list_is_held_as_a_book")
def test_a_market_side_is_named_by_its_ordered_days_and_its_revision():
    """The same lanes over the same dates are another market once the days are decided in another
    order, or once the store held another revision."""
    days = _weekdays(date(2025, 5, 14), 4)
    prices = Prices(days, {"STAYS": [FLAT] * 4}, {})
    late, early = (
        point.model_copy(update={"entry_session": days[2], "holding_end_session": days[3]})
        for point in reversed(_points(days))
    )
    members = [{"STAYS"}] * 2
    made = {
        prices.market(members, points=points, revision=revision).content_hash
        for points in ((early, late), (late, early))
        for revision in (HASH, "blake3:" + "1" * 64)
    }
    assert len(made) == 4


@pytest.mark.proves("portfolio_strategy_lab.a_list_and_the_daily_share_one_rule")
def test_a_renewal_decided_before_an_exit_was_known_leaves_its_share_alone():
    """The list changes at the close before STOPS leaves: what it was stays cash that morning, and
    the renewal after it spends it."""
    prices, _ = _by_hand()
    always = {"PAYS", "STAYS", "STOPS", "WAITS"}
    members = [always | ({"LEAVES"} if n < 11 else {"JOINS"}) for n in range(16)]
    book = hold_the_list(prices.market(members))
    assert book.exits[0].session == prices.days[12]
    invested = [round(100 * sum(row), 9) for row in book.held.executed_weights]
    assert invested[10:] == [100.0, 82.0, 82.0, 100.0, 100.0, 100.0]


@pytest.mark.proves("portfolio_strategy_lab.a_book_is_told_only_what_it_holds")
def test_a_book_is_told_its_fills_and_its_worth_at_the_close():
    """Each entry is heard as it was filled, with a name that left as cash, and a day's move runs
    from its open to its close, none without a bar."""
    prices, members = _by_hand()
    market, heard = prices.market(members), []

    def keep_the_first(*, formation_index, pretrade_weights, decision_mode, **_unread):
        target = pretrade_weights if formation_index else np.full(6, 1 / 6)
        return PortfolioTargetDecision(target, None, decision_mode, requires_risk_forecast=False)

    path, _ = walk_with_exits(
        market,
        keep_the_first,
        ScoredFormationClock((0,)),
        entry_observer=lambda *a: heard.append(a),
    )
    stops = market.ordered_listing_ids.index("STOPS")
    assert [row for row, _, _ in heard] == list(range(16))
    for row, held, cash in heard:
        np.testing.assert_array_equal(held, path.executed_weights[row])
        assert cash == pytest.approx(1 - held.sum())
    assert heard[10][1][stops] > 0 == heard[11][1][stops]
    assert np.round(market.close_moves[:, stops], 9).tolist() == [0.0] * 7 + [-0.1] + [0.0] * 8


@pytest.mark.proves("portfolio_strategy_lab.a_list_is_held_at_a_strategys_costs")
def test_the_costs_are_those_of_any_strategy_and_an_exit_has_none():
    """Five basis points a side on what is bought and what is sold; the exit is no order."""
    prices, members = _by_hand()
    book = hold_the_list(prices.market(members))
    cost = book.held.gross_simple_returns - book.held.net_simple_returns(5)
    assert np.round(cost, 12).tolist() == [
        round(2 * 0.0005 * turnover, 12) for turnover in book.held.one_way_turnovers
    ]
    assert cost[11] == 0  # the entry STOPS leaves at


@pytest.mark.proves("portfolio_strategy_lab.a_list_names_what_it_lacks")
@pytest.mark.parametrize(
    ("spoil", "refusal"),
    [
        pytest.param(
            lambda bars: bars["STAYS"].__setitem__(5, (0.0, 100.0)),
            "STAYS has a bar on 2025-05-21 without a price",
            id="a-bar-that-cannot-be-read",
        ),
        pytest.param(
            lambda bars: bars["JOINS"].__setitem__(10, (0.0, 100.0)),
            "JOINS has a bar on 2025-05-28 without a price",
            id="an-order-at-an-open-that-cannot-be-read",
        ),
        pytest.param(
            lambda bars: [row.__setitem__(0, None) for row in bars.values()],
            "no member can be traded on 2025-05-14",
            id="a-first-day-with-nobody-to-hold",
        ),
    ],
)
def test_what_a_run_lacks_is_named_before_it_starts(spoil, refusal):
    """The first day and name at fault are said, and no day is walked."""
    prices, members = _by_hand()
    bars = {name: list(rows) for name, rows in prices.bars.items()}
    spoil(bars)
    with pytest.raises(ListBookRefused, match=refusal):
        hold_the_list(Prices(prices.days, bars, prices.paid).market(members))


def _drawn(seed: int, names: int, sessions: int) -> tuple[Prices, list[set[str]]]:
    """A list of drawn prices: gaps of one to seven sessions, names that end, dividends paid in
    and out of gaps, and members that come and go."""
    draw = np.random.default_rng(seed)
    days = _weekdays(date(2024, 1, 2), sessions)
    bars: dict[str, list[tuple[float, float] | None]] = {}
    paid: dict[str, dict[int, float]] = {}
    for n in range(names):
        steps = np.exp(draw.normal(0, 0.02, 2 * sessions).cumsum()) * 50
        row: list[tuple[float, float] | None] = [
            (float(steps[2 * s]), float(steps[2 * s + 1])) for s in range(sessions)
        ]
        for start in draw.integers(1, sessions, 3):
            for s in range(start, min(sessions, start + int(draw.integers(1, 8)))):
                row[s] = None
        if n % 5 == 4:
            end = int(draw.integers(sessions // 3, sessions))
            row[end:] = [None] * (sessions - end)
        name = f"N{n:03d}"
        bars[name] = row
        paid[name] = {int(s): 0.5 for s in draw.integers(1, sessions, 3)}
    current, members = set(sorted(bars)[: names * 2 // 3]), []
    for s in range(sessions - 2):
        if s % 17 == 16:
            current = set(draw.choice(sorted(bars), names * 2 // 3, replace=False).tolist())
        members.append(set(current))
    return Prices(days, bars, paid), members


def _in_dollars(prices: Prices, members: list[set[str]]) -> list[float]:
    """The same book kept in dollars from the raw prices alone, one name and one day at a time:
    its worth at each open, a day after the first."""
    cash, held, worth = 1.0, {}, []
    last: dict[str, tuple[float, int]] = {}  # a name's last close and its session
    owed: dict[str, float] = {}  # dividends per share since a name's last bar
    shares: dict[str, float] = {}
    for day in range(1, len(prices.days)):
        for name in prices.bars:
            if (bar := prices.bars[name][day - 1]) is not None:
                last[name], owed[name] = (bar[1], day - 1), 0.0
            owed[name] = owed.get(name, 0.0) + prices.paid[name].get(day, 0.0)
        held, freed = {}, 0.0  # what is freed today was not there to be spent last evening
        for name in list(shares):
            bar = prices.bars[name][day]
            price, since = (bar[0], day) if bar else last[name]
            held[name] = shares[name] * price
            if bar or day - since == 5:
                held[name] += shares[name] * owed[name]
            if not bar and day - since == 5:
                freed += held.pop(name)
                del shares[name]
            elif bar:
                shares[name] = held[name] / price
        worth.append(cash + freed + sum(held.values()))
        decided = day - 1
        if decided >= len(members):
            break
        first_of_month = prices.days[decided].month != prices.days[max(decided - 1, 0)].month
        if decided and not first_of_month and members[decided] == members[decided - 1]:
            cash += freed
            continue
        wanted = [n for n in members[decided] if prices.bars[n][decided]]
        kept = {n: v for n, v in held.items() if not prices.bars[n][decided]}
        each = (worth[-1] - freed - sum(kept.values())) / len(wanted)
        open_now = {n for n in prices.bars if prices.bars[n][day]}
        for name in [n for n in held if n in open_now and n not in kept]:
            target = each if name in wanted else 0.0
            if target < held[name]:
                cash += held[name] - target
                held[name] = target
        short = {
            n: each - held.get(n, 0.0) for n in wanted if n in open_now and each > held.get(n, 0.0)
        }
        scale = min(1.0, cash / sum(short.values())) if short else 0.0
        for name, amount in short.items():
            held[name] = held.get(name, 0.0) + amount * scale
            cash -= amount * scale
        cash += freed
        for name, value in held.items():
            if name in open_now and name not in kept:
                shares[name] = value / prices.bars[name][day][0]
                if not value:
                    del shares[name]
    return worth


@pytest.mark.proves("portfolio_strategy_lab.a_list_is_held_as_a_book")
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_the_book_is_worth_what_its_shares_are(seed):
    """Kept in weights by the engine and in dollars from the raw prices, it is the same book."""
    prices, members = _drawn(seed, names=30, sessions=130)
    book = hold_the_list(prices.market(members))
    worth = _in_dollars(prices, members)
    assert len(book.exits) > 0
    np.testing.assert_allclose(np.cumprod(1 + book.held.gross_simple_returns), worth[1:], rtol=1e-9)


@pytest.mark.proves("portfolio_strategy_lab.a_list_and_the_daily_share_one_rule")
def test_each_holdings_return_is_the_dailys_own():
    """For every name and day a book could hold, the return is what the Daily settles for a book
    of that name alone, through gaps, dividends, the fifth session and bars without a trade."""
    prices, _ = _drawn(4, names=5, sessions=30)
    axis = tuple(sorted(prices.bars))
    quiet = frozenset((name, n) for at, name in enumerate(axis[1:]) for n in range(3 + at, 30, 6))
    prices = Prices(prices.days, prices.bars, prices.paid, quiet)
    points = _points(prices.days)
    market = prices.market([set(axis)] * 28)
    through = prices.days[27]
    actions = tuple(
        a for name in axis for a in prices.actions()[name] if a.effective_date <= through
    )
    observed = LocalQAMarketSnapshot.create(
        source_hash=HASH,
        through=through,
        ordered_listing_ids=axis,
        schedule=points,
        bars=tuple(
            CapturedMarketBar(
                name, "p", day, bar[0], bar[0], bar[0], bar[1], 0 if (name, n) in quiet else 1000
            )
            for n, day in enumerate(prices.days[:28])
            for name in axis
            if (bar := prices.bars[name][n]) is not None
        ),
        actions=actions,
    )
    compared, unpriced, untraded = 0, 0, 0
    for n, point in enumerate(points[:26]):
        for at in np.flatnonzero(
            np.isfinite(market.realized_simple_returns[n]) & ~market.leaves[n]
        ):
            alone = tuple(float(i == at) for i in range(len(axis)))
            entry = PortfolioObservedSettlement.create(
                phase="ENTRY_SETTLED",
                proposal_hash=HASH,
                source_snapshot_hash=HASH,
                formation_session=point.formation_session,
                entry=PortfolioEntryBook.create(
                    schedule=point, next_position=1, weights=alone, cash=0.0, sleeves=(alone,)
                ),
                target_weights=alone,
                turnover=0.0,
                missed_executions=0,
                cost_fraction_5bps=0.0,
                cost_fraction_10bps=0.0,
            )
            settled = settle_outcome(entry, observed).gross_return
            assert market.realized_simple_returns[n, at] == pytest.approx(settled, abs=1e-14)
            compared += 1
            unpriced += not market.execution_available[n, at]
            untraded += not {(axis[at], n + 1), (axis[at], n + 2)}.isdisjoint(quiet)
    # and some of them begin where there is no bar, or meet one nobody traded in
    assert compared > 100 and unpriced > 5 and untraded > 20


@pytest.mark.proves("portfolio_strategy_lab.a_list_is_held_as_a_book")
def test_the_hong_kong_list_keeps_native_lots_cash_and_dividends():
    days = _weekdays(date(2023, 8, 28), 5)
    name = "0700.HK"
    prices = Prices(
        days,
        {name: [FLAT, FLAT, (99.5, 99.5), (50.0, 50.0), (99.5, 99.5)]},
        {name: {2: 0.5}},
        frozenset({(name, 3)}),
    )
    listed = list_market(
        universe=f"names {name}",
        points=_points(days),
        members={day: (name,) for day in days},
        bars=prices.tables(),
        actions=prices.actions(),
        revision=HASH,
        venue=market("XHKG"),
        lots={name: ListingLot(10, True)},
        capital=Decimal("2000"),
    )
    path = hold_the_list(listed).held
    assert path.paper is not None
    assert path.paper.shares == {name: 10}
    assert path.paper.cash == Decimal("1002.91")
    assert path.native_charges == Decimal("2.09")
    assert path.cash_left_by_lots == Decimal("997.91")
    np.testing.assert_allclose(path.net_simple_returns(5), [-2.09 / 2000, 0, 0])
    assert path.one_way_turnovers.tolist() == [0.25, 0.0, 0.0]
    assert path.order_sizing == "whole_board_lots"

    assert listed.paper is not None
    explicit = replace(listed, paper=replace(listed.paper, lots={name: ListingLot(1, True)}))
    absent = replace(listed, paper=replace(listed.paper, lots={}))
    workbook, fallback = hold_the_list(explicit).held, hold_the_list(absent).held
    assert workbook.order_sizing == "whole_board_lots"
    assert fallback.order_sizing == "single_shares"
    assert fallback.paper == workbook.paper
    assert fallback.native_charges == workbook.native_charges
    assert fallback.cash_left_by_lots == workbook.cash_left_by_lots
    np.testing.assert_array_equal(fallback.net_native, workbook.net_native)

    other, venue = "0005.HK", market("XHKG")
    for lots, expected in (
        ({name: ListingLot(10, True)}, "whole_board_lots"),
        ({other: ListingLot(10, True)}, "single_shares"),
    ):
        fill = fill_paper_book(
            venue,
            days[1],
            PaperBook.with_capital(venue, capital=Decimal("2000")),
            equity=Decimal("2000"),
            target={name: 0.9, other: 0.1},
            opens={name: Decimal(100), other: Decimal(5000)},
            lots=lots,
        )
        assert set(fill.book.shares) == {name}
        assert fill.sizing == expected


@pytest.mark.proves("portfolio_strategy_lab.a_list_and_the_daily_share_one_rule")
@pytest.mark.parametrize(
    ("sale_day", "later_sessions", "due_day"),
    [
        pytest.param("2024-12-20", "12-23 12-24* 12-27", "12-27", id="before-a-half-day"),
        pytest.param("2024-12-24", "12-27 12-30", "12-30", id="on-a-half-day"),
        pytest.param("2024-12-23", "12-24* 12-27 12-30", "12-30", id="before-a-holiday"),
        pytest.param("2025-01-24", "01-27 01-28* 02-03", "02-03", id="lunar-new-year"),
        pytest.param("2024-09-05", "09-09 09-10", "09-10", id="typhoon-closure"),
        pytest.param("2024-11-13", "11-14 11-15", "11-15", id="typhoon-open"),
        pytest.param("2027-02-03", "02-04 02-05*", "02-05", id="half-days-now-settle"),
    ],
)
def test_hong_kong_sale_can_only_be_spent_on_its_settlement_day(
    monkeypatch, sale_day, later_sessions, due_day
):
    year = sale_day[:4]
    sold_on, due = date.fromisoformat(sale_day), date.fromisoformat(f"{year}-{due_day}")
    rows = [
        (date.fromisoformat(f"{year}-{day.removesuffix('*')}"), day.endswith("*"))
        for day in later_sessions.split()
    ]

    class Calendar:
        def sql(self, query, *, params):
            assert "s.half_day" in query and "m.mic = ?" in query
            assert params[:2] == ("XHKG", sold_on) and params[2] >= due
            return self

        def to_arrow_table(self):
            dates, half_days = zip(*rows, strict=True)
            return pa.table({"session_date": dates, "half_day": half_days})

    @contextmanager
    def recorded():
        yield Calendar()

    monkeypatch.setattr(world_reads, "session", recorded)
    venue = market("XHKG")
    target = {"0005.HK": 1.0}
    lots = dict.fromkeys(("0700.HK", "0005.HK"), ListingLot(1, False))
    opens = {"0700.HK": Decimal(10), "0005.HK": Decimal(10)}
    start = PaperBook({"0700.HK": 100}, Decimal(0), {})
    sold = fill_paper_book(
        venue, sold_on, start, equity=Decimal(1000), target=target, opens=opens, lots=lots
    ).book
    assert sold.cash == 0 and not sold.shares
    assert list(sold.sales_due) == [due]
    proceeds = sold.sales_due[due]
    assert proceeds > 0 and sold.value({}) == proceeds
    before = fill_paper_book(
        venue, rows[0][0], sold, equity=proceeds, target=target, opens=opens, lots=lots
    ).book
    assert before == sold
    cleared = fill_paper_book(
        venue, due, before, equity=proceeds, target=target, opens=opens, lots=lots
    ).book
    assert not cleared.sales_due and cleared.shares["0005.HK"] > 0
