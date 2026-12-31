"""A strategy's file as a book: what each part holds, day by day, worked out by hand."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from datetime import date, timedelta
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from alphalattice.capabilities.portfolio_backtesting.clocks import EveryFormationClock
from alphalattice.capabilities.portfolio_backtesting.contracts import PortfolioWalkForwardError
from alphalattice.capabilities.portfolio_backtesting.segments import (
    run_portfolio_walk_forward_segment,
)
from alphalattice.investment.portfolio_strategy_lab.application.list_book import (
    ListMarket,
    hold_the_list,
    walk_with_exits,
)
from alphalattice.investment.portfolio_strategy_lab.application.strategy_book import (
    LastBook,
    PartAnswer,
    StrategyBook,
)
from tests.unit.portfolio_strategy_lab.application.test_list_book import Prices, _weekdays

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/application/strategy_book.py"

NAMES = ("A", "B", "C")


def market(returns: list[list[float]], **lanes: Any) -> SimpleNamespace:
    """Three names over some sessions, all of them open to trade and flat in the day."""
    shape = (len(returns), len(NAMES))
    days = tuple(date(2026, 1, 1) + timedelta(days=n) for n in range(shape[0] + 1))
    return SimpleNamespace(
        formation_sessions=days[:-1],
        points=[SimpleNamespace(entry_session=day) for day in days[1:]],
        last_bar=np.full(shape, days[0], dtype="datetime64[D]"),
        ordered_listing_ids=NAMES,
        realized_simple_returns=np.array(returns, dtype=float),
        capacity_evidence_available=False,
        paper=None,
        sector_exposure_matrix=np.zeros((1, shape[1])),
        equal_weight_sector_exposure=np.zeros(1),
        **{
            "member": np.ones(shape, dtype=bool),
            "tradable": np.ones(shape, dtype=bool),
            "execution_available": np.ones(shape, dtype=bool),
            "close_moves": np.zeros(shape),
            "leaves": np.zeros(shape, dtype=bool),
            **lanes,
        },
    )


def walk(
    side: SimpleNamespace,
    wants: Callable[[int, Mapping[str, float]], Mapping[str, float]],
    *,
    parts: int = 1,
    largest_name: float = 1.0,
) -> tuple[StrategyBook, list[PartAnswer], Any]:
    """Every session of a market on the shared engine."""
    kept: list[PartAnswer] = []
    book = StrategyBook(side, parts=parts, largest_name=largest_name, ask=wants, kept=kept.append)
    path = run_portfolio_walk_forward_segment(
        workspace=side,
        decision_provider=book,
        start_index=0,
        stop_index=len(side.formation_sessions),
        entry_observer=book.filled,
    )
    return book, kept, path


@pytest.mark.proves("portfolio_strategy_lab.a_strategys_part_keeps_its_own_money")
@pytest.mark.parametrize(
    ("share", "earned"),
    [pytest.param(0.0, [0, 0], id="all-in-cash"), pytest.param(0.5, [0.05, 0.1], id="half")],
)
def test_what_a_file_does_not_hand_out_stays_cash(share: float, earned: list[float]) -> None:
    """Cash earns nothing, and the half in A earns half of what A does. A rises by a tenth in the
    first day, so by its close the half is more, and the file has it brought back."""
    side = market([[0.1, 0, 0], [0.2, 0, 0]], close_moves=np.array([[0.0, 0, 0], [0.1, 0, 0]]))
    book, kept, path = walk(side, lambda *_: {"A": share})

    np.testing.assert_allclose(path.gross_simple_returns, earned, atol=1e-15)
    held, cash = book.holdings
    np.testing.assert_allclose([held[0, 0], cash[0]], [share, 1 - share], atol=1e-15)
    assert kept[1].held == pytest.approx({"A": 0.55 / 1.05} if share else {})


@pytest.mark.proves("portfolio_strategy_lab.a_strategys_part_keeps_its_own_money")
def test_each_part_earns_what_its_own_names_do() -> None:
    """Both parts open half in A, which doubles. The second then moves to B, which doubles for it
    alone, and the first is still worth what its own A and cash are."""
    book, kept, path = walk(
        market([[1.0, 0, 0], [0, 1.0, 0], [0, 0, 0]]),
        lambda day, _: {"A": 0.5} if day == 0 else {"B": 1.0},
        parts=2,
    )

    # Each part opened with a quarter of the book in A and a quarter in cash. The book grew by
    # half when A doubled: the first part is then a third in A and a sixth in cash.
    assert path.executed_weights[1] == pytest.approx((1 / 3, 1 / 2, 0))
    # B doubles: the first part, due on the third day, is a third of the book, two thirds in A.
    assert kept[2].part == 0
    assert kept[2].held == pytest.approx({"A": 2 / 3})
    assert path.executed_weights[2] == pytest.approx((0, 1, 0))
    held, cash = book.holdings
    np.testing.assert_allclose(held[:, 1], [1 / 3, 2 / 3], atol=1e-12)
    np.testing.assert_allclose(cash, 0, atol=1e-12)


@pytest.mark.proves("portfolio_strategy_lab.a_strategys_name_is_limited_across_its_parts")
def test_one_name_in_two_parts_is_held_to_its_limit_across_the_book() -> None:
    """Both parts ask for A alone. The book holds it to 60%, the rest is cash, and once A has grown
    in the first part the second has only the room that is left."""
    _, kept, path = walk(
        market([[0.0, 0, 0], [0.5, 0, 0], [0, 0, 0]]),
        lambda *_: {"A": 1.0},
        parts=2,
        largest_name=0.6,
    )

    assert path.executed_weights[0] == pytest.approx((0.6, 0, 0))
    assert [dict(answer.cut) for answer in kept] == [{"A": 1.0}] * 3
    # The book was 0.6 in A and 0.4 in cash, and is 1.3 once A grew by half. The second part has
    # half of A, 0.45, so the first, half the book, may hold what that leaves of 60%.
    others = 0.45 / 1.3
    assert kept[2].got == pytest.approx({"A": (0.6 - others) / 0.5})
    assert path.executed_weights[2] == pytest.approx((0.6, 0, 0))


@pytest.mark.proves("portfolio_strategy_lab.a_strategy_is_shown_no_later_price")
def test_a_file_is_told_what_it_holds_at_the_close_and_never_the_night_after() -> None:
    """A rises a fifth by the close of the second day and falls back in the night. The file is
    told the close, whatever the night."""
    shown = [
        walk(
            market([[night, 0, 0], [0, 0, 0]], close_moves=np.array([[0, 0, 0], [0.2, 0, 0]])),
            lambda *_: {"A": 0.5},
        )[1][1].held
        for night in (0.0, -0.3, 0.7)
    ]

    assert shown[0] == pytest.approx({"A": 0.6 / 1.1})
    assert shown[1] == shown[2] == shown[0]


@pytest.mark.proves("portfolio_strategy_lab.a_strategys_part_keeps_its_own_money")
def test_a_name_that_could_not_be_sold_stays_with_the_part_that_was_due() -> None:
    """The second part moves from A to B on a day A cannot trade: it still holds its A, and what
    it bought of B took the cash of both parts."""
    closed = np.ones((3, 3), dtype=bool)
    closed[1, 0] = False
    book, kept, path = walk(
        market([[0, 0, 0]] * 3, execution_available=closed),
        lambda day, _: {"A": 0.8} if day == 0 else ({"B": 1.0} if day == 1 else {}),
        parts=2,
    )

    assert path.executed_weights[1] == pytest.approx((0.8, 0.2, 0))
    held, cash = book.holdings  # the first part then left all it held
    np.testing.assert_allclose(held, [[0, 0, 0], [0.4, 0.2, 0]], atol=1e-12)
    np.testing.assert_allclose(cash, [0.4, 0], atol=1e-12)
    assert (kept[1].asked, kept[1].got) == ({"B": 1.0}, pytest.approx({"A": 2 / 3, "B": 1 / 3}))
    assert kept[2].got == {}


@pytest.mark.proves("portfolio_strategy_lab.a_strategys_part_keeps_its_own_money")
@pytest.mark.parametrize(
    ("asked", "got"),
    [
        pytest.param({"B": 1.0}, {"A": 0.8, "B": 0.2}, id="cut-to-fit-beside-it"),
        pytest.param({"B": 0.1}, {"A": 0.8, "B": 0.1}, id="fits-beside-it"),
        pytest.param({"A": 0.9, "B": 0.05}, {"A": 0.8, "B": 0.15}, id="more-asked-of-it"),
        pytest.param({"A": 1.0}, {"A": 0.8}, id="only-it-asked"),
        pytest.param(
            {"A": 0.8, "B": 0.05, "C": 0.05}, {"A": 0.8, "B": 0.1}, id="one-not-held-either"
        ),
    ],
)
def test_a_part_keeps_its_own_name_without_a_bar(
    asked: dict[str, float], got: dict[str, float]
) -> None:
    """On the third day A has no bar and, in the last case, C has none too. The first part keeps
    its A, buys within its own cash, and the second part's stays as it was."""
    open_to_trade = np.ones((3, 3), dtype=bool)
    open_to_trade[2, [0, 2] if "C" in asked else [0]] = False
    _, kept, path = walk(
        market([[0, 0, 0]] * 3, tradable=open_to_trade, execution_available=open_to_trade),
        lambda day, _: asked if day == 2 else {"A": 0.8},
        parts=2,
    )

    assert kept[2].got == pytest.approx(got)
    assert path.executed_weights[2] == pytest.approx(
        (0.8, got.get("B", 0) / 2, 0)
    )  # the other part's 0.4 of A and its cash of 0.1 are its own


@pytest.mark.proves("portfolio_strategy_lab.a_strategys_part_keeps_its_own_money")
@pytest.mark.parametrize(
    ("asked", "largest_name", "got"),
    [
        pytest.param({"A": 0.2, "B": 0.8}, 1.0, {"A": 0.2}, id="nobody-takes-it"),
        pytest.param({"A": 0.2, "B": 0.4, "C": 0.4}, 1.0, {"A": 0.2, "C": 0.8}, id="a-member"),
        pytest.param({"A": 0.2, "C": 0.8}, 0.5, {"A": 0.2, "C": 0.5}, id="past-the-limit"),
    ],
)
def test_a_name_that_left_the_list_is_never_bought(
    asked: dict[str, float], largest_name: float, got: dict[str, float]
) -> None:
    """On the second day A has left the list and still trades, and B has no bar. What was asked
    of B, or cut from C, goes to C as far as it can take it, never to A."""
    member, open_to_trade = np.ones((2, 3), dtype=bool), np.ones((2, 3), dtype=bool)
    member[1, 0] = open_to_trade[1, 1] = False
    _, kept, _ = walk(
        market([[0, 0, 0]] * 2, member=member, tradable=open_to_trade),
        lambda day, _: asked if day else {"A": 0.2},
        largest_name=largest_name,
    )

    assert kept[1].got == pytest.approx(got)


@pytest.mark.proves("portfolio_strategy_lab.a_strategys_part_keeps_its_own_money")
@pytest.mark.parametrize("opened", [False, True], ids=["in-one-walk", "from-its-last-book"])
@pytest.mark.parametrize("asked", [{}, {"C": 1.0}], ids=["an-empty-answer", "a-full-one"])
def test_an_empty_part_is_carried_through(asked: dict[str, float], opened: bool) -> None:
    """On the fourth day the second part cannot sell its A and buys B with the first's cash. The
    first, due next with nothing at all, is asked and stays empty, and the part after it trades as
    ever."""
    closed = np.ones((6, 3), dtype=bool)
    closed[3, 0] = False
    answers = [{}, {"A": 1.0}, {}, {"B": 1.0}, asked, {"C": 1.0}]
    side = market([[0, 0, 0]] * 6, execution_available=closed)
    last = LastBook(
        *(side.formation_sessions[3], 4, ({}, {"A": 0.5, "B": 0.5}), (0.0, 0.0)),
        dict.fromkeys("AB", "S"),
    )
    kept: list[PartAnswer] = []
    book = StrategyBook(
        side,
        parts=2,
        largest_name=1.0,
        ask=lambda day, _: answers[day + 4 * opened],
        kept=kept.append,
        opened=last if opened else None,
    )

    path, _ = walk_with_exits(
        *(side, book, EveryFormationClock()), entry_observer=book.filled, after=book.opening
    )

    assert (kept[-2].held, kept[-2].asked, kept[-2].got) == ({}, asked, {})
    np.testing.assert_allclose(path.executed_weights[-2:], [[0.5, 0.5, 0], [0, 0, 1]], atol=1e-12)
    np.testing.assert_allclose(book.holdings[0], [[0, 0, 0], [0, 0, 1]], atol=1e-12)
    np.testing.assert_allclose(book.holdings[1], [0, 0], atol=1e-12)


@pytest.mark.proves("portfolio_strategy_lab.a_strategys_part_keeps_its_own_money")
def test_a_name_that_left_is_cash_in_the_parts_that_held_it() -> None:
    """Both parts are in A alone when it leaves, on the day the second was to move to C: nothing
    could be sold, so nothing was bought. Each part then has its half in cash; the first moves its
    own to C the day after, and the second waits for its turn."""
    gone, closed = np.zeros((3, 3), dtype=bool), np.ones((3, 3), dtype=bool)
    gone[1, 0], closed[1:, 0] = True, False
    side = market(
        [[-0.5, 0, 0], [0, 0, 0], [np.nan, 0, 0.1]], leaves=gone, execution_available=closed
    )
    kept: list[PartAnswer] = []
    book = StrategyBook(
        side,
        parts=2,
        largest_name=1.0,
        ask=lambda day, _: {"A": 1.0} if day == 0 else {"C": 1.0},
        kept=kept.append,
    )

    path, exits = walk_with_exits(side, book, EveryFormationClock(), entry_observer=book.filled)

    assert [(left.listing_id, left.share) for left in exits] == [("A", 1.0)]
    assert kept[2].held == {}
    np.testing.assert_allclose(path.executed_weights[1:], [[0, 0, 0], [0, 0, 0.5]], atol=1e-15)
    np.testing.assert_allclose(book.holdings[1], [0, 0.5], atol=1e-15)


@pytest.mark.proves("portfolio_strategy_lab.a_part_told_to_stay_trades_nothing")
def test_an_answer_that_is_what_a_part_holds_leaves_it_alone() -> None:
    """A rises by the close and falls in the night. Handing back what it holds trades nothing;
    the same names in other shares would."""
    side = market([[-0.1, 0.05, 0], [0, 0, 0]], close_moves=np.array([[0.0, 0, 0], [0.2, -0.1, 0]]))

    _, _, stays = walk(side, lambda day, held: held if day else {"A": 0.3, "B": 0.5})
    _, _, moves = walk(side, lambda day, held: {"A": 0.3, "B": 0.5})

    assert stays.one_way_turnovers == pytest.approx((0.4, 0), abs=1e-15)
    assert moves.one_way_turnovers[1] > 0.01


def seven_months(rows: int = 148) -> ListMarket:
    """The first rows of seven months of twelve names: one joins, one leaves, one pays and one
    stops trading. On three renewals a name has no bar: the one that joins, and two held."""
    rng = np.random.default_rng(1223)
    days = _weekdays(date(2025, 1, 6), 150)
    names = [f"N{number:02d}" for number in range(12)]
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.015, (150, 12)), axis=0))
    opens = close * np.exp(rng.normal(0, 0.008, close.shape))
    bars = {name: list(zip(opens[:, n], close[:, n], strict=True)) for n, name in enumerate(names)}
    bars["N11"][45], bars["N02"][82:85], bars["N08"][101] = None, [None] * 3, None
    bars["N05"][70:] = [None] * 80  # the fifth day without a bar comes before a new month does
    joined, left = set(names[:11]), set(names) - {"N03"}
    members = [joined if n < 45 else set(names) if n < 101 else left for n in range(148)]
    known = {name: held[: rows + 2] for name, held in bars.items()}
    paid = {"N07": {30: 1.5}} if rows + 2 > 30 else {}
    return Prices(days[: rows + 2], known, paid).market(members[:rows])


@pytest.mark.proves("portfolio_strategy_lab.the_list_as_a_file_is_the_list_held")
@pytest.mark.parametrize("exits_pay", [1.0, 0.0], ids=["last-close", "worthless"])
@pytest.mark.parametrize("asks", ["every-name-listed", "every-name-with-a-bar"])
def test_the_list_written_as_a_file_is_the_list_held(exits_pay: float, asks: str) -> None:
    """A file that renews when the list's own book does, and else leaves its part alone, is that
    book, whether or not it asks for a name nobody can trade that day."""
    side = seven_months()
    alone = hold_the_list(side)
    renewed = [side.formation_sessions.index(day) for day in alone.renewals]
    assert (side.member & ~side.tradable)[renewed].any(axis=1).sum() >= 3

    def as_a_file(index: int, held: Mapping[str, float]) -> Mapping[str, float]:
        if side.formation_sessions[index] not in alone.renewals:
            return held
        with_a_bar = side.tradable[index] | (asks == "every-name-listed")
        wanted = np.flatnonzero(side.member[index] & with_a_bar)
        return {side.ordered_listing_ids[at]: 1 / len(wanted) for at in wanted}

    book = StrategyBook(
        side,
        parts=1,
        largest_name=1.0,
        ask=as_a_file,
        kept=lambda _: None,
        exits_pay=exits_pay,
    )
    path, exits = walk_with_exits(
        side, book, EveryFormationClock(), exits_pay=exits_pay, entry_observer=book.filled
    )

    expected = alone.held if exits_pay else alone.if_worthless
    assert [left.listing_id for left in exits] == ["N05"]
    for lane in ("executed_weights", "one_way_turnovers", "gross_simple_returns"):
        np.testing.assert_allclose(getattr(path, lane), getattr(expected, lane), atol=1e-12)


def in_three_parts(side: ListMarket, last: LastBook | None = None) -> tuple[StrategyBook, Any, Any]:
    """A file of three parts, each a few names at once and left alone on two days of three, over
    a market's rows or those after a last book."""
    asked_from = 0 if last is None else side.formation_sessions.index(last.session) + 1

    def wants(index: int, held: Mapping[str, float]) -> Mapping[str, float]:
        day = side.formation_sessions[asked_from + index].toordinal()
        if held and day % 3:
            return held
        listed = np.flatnonzero(side.member[asked_from + index])
        some = [side.ordered_listing_ids[at] for at in listed[day % 4 :: 3]]
        return dict.fromkeys(some, 1 / len(some))

    book = StrategyBook(
        side, parts=3, largest_name=0.12, ask=wants, kept=lambda _: None, opened=last
    )
    path, exits = walk_with_exits(
        side, book, EveryFormationClock(), entry_observer=book.filled, after=book.opening
    )
    return book, path, exits


@pytest.mark.proves("portfolio_strategy_lab.a_run_goes_on_from_its_last_book")
@pytest.mark.parametrize("cut", [1, 2, 73, 74, 75, 100])
def test_a_walk_cut_in_two_is_the_walk_left_alone(cut: int) -> None:
    """After its first day, in the days one name stops trading and leaves, and later: the second
    walk knows nothing of the first but the book it ended with, as a document keeps it."""
    side = seven_months()
    whole, path, exits = in_three_parts(side)
    symbols = {name: f"{name}.US" for name in side.ordered_listing_ids}
    until = seven_months(cut)
    first, before, gone = in_three_parts(until)

    last = LastBook.read(json.loads(json.dumps(first.last(symbols).document())))
    second, after, left = in_three_parts(side, last)

    assert (last.days, second.last(symbols).days) == (cut, 148)
    assert [one.listing_id for one in (*gone, *left)] == ["N05"]
    assert (*gone, *left)[0].session == exits[0].session
    for lane in ("one_way_turnovers", "gross_simple_returns"):
        halves = np.concatenate((getattr(before, lane), getattr(after, lane)))
        np.testing.assert_allclose(halves, getattr(path, lane), atol=1e-12)
    names = side.ordered_listing_ids  # one of them had not joined while the first walk was short
    executed = np.zeros((cut, len(names)))
    executed[:, [names.index(name) for name in until.ordered_listing_ids]] = before.executed_weights
    np.testing.assert_allclose(executed, path.executed_weights[:cut], atol=1e-12)
    np.testing.assert_allclose(after.executed_weights, path.executed_weights[cut:], atol=1e-12)
    for ended, alone in zip(second.holdings, whole.holdings, strict=True):
        np.testing.assert_allclose(ended, alone, atol=1e-12)


@pytest.mark.proves("portfolio_strategy_lab.a_run_goes_on_from_its_last_book")
@pytest.mark.parametrize("lacking", ["its-session", "a-name", "a-part", "what-a-name-paid"])
def test_a_book_its_market_does_not_hold_is_refused(lacking: str) -> None:
    """Nothing is asked of a file whose book cannot be gone on from."""
    side = market([[0, 0, 0]] * 3)
    last = LastBook(
        date(2020, 1, 1) if lacking == "its-session" else side.formation_sessions[0],
        1,
        ({"Z" if lacking == "a-name" else "A": 0.5},) * (1 if lacking == "a-part" else 2),
        (0.0,) * 2,
        {},
    )

    with pytest.raises(PortfolioWalkForwardError, match="strategy_book_walk_invalid"):
        StrategyBook(
            side,
            parts=2,
            largest_name=1.0,
            ask=lambda *_: pytest.fail("asked"),
            kept=lambda _: None,
            exits_pay=0.0 if lacking == "what-a-name-paid" else 1.0,
            opened=last,
        )


@pytest.mark.proves("portfolio_strategy_lab.a_strategys_part_keeps_its_own_money")
@pytest.mark.parametrize("fault", ["fill-unheard", "another-book", "hold"])
def test_a_walk_that_leaves_the_parts_behind_is_refused(fault: str) -> None:
    """The parts together are the engine's book, or no number is given."""
    book = StrategyBook(
        market([[0, 0, 0]] * 2),
        parts=1,
        largest_name=1.0,
        ask=lambda *_: {"A": 1.0},
        kept=lambda _: None,
    )
    held = np.zeros(3)
    if fault != "hold":
        asked = book(
            formation_index=0,
            reference_weights=held,
            pretrade_weights=held,
            decision_mode="REBALANCE",
        )
        held = asked.target_weights
    if fault == "another-book":
        book.filled(0, held, 0.0)
        held = np.array([0.0, 1.0, 0.0])

    with pytest.raises(PortfolioWalkForwardError, match="strategy_book_"):
        book(
            formation_index=int(fault != "hold"),
            reference_weights=held,
            pretrade_weights=held,
            decision_mode="HOLD" if fault == "hold" else "REBALANCE",
        )
