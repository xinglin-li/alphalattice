"""The daily update of a strategy's file beside its replay: one book, the same shares."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date

import numpy as np
import pandas  # noqa: F401  # Arrow's conversion loads it: at collection, not in a test
import pytest

from alphalattice.capabilities.portfolio_backtesting.clocks import EveryFormationClock
from alphalattice.foundation.causal_outcomes.execution.contracts import (
    CapturedMarketBar,
    LocalQAMarketSnapshot,
)
from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
    advance_decision_state,
    line_at_close,
    make_proposal,
    settle_entry,
)
from alphalattice.investment.portfolio_strategy_lab.application.file_day import NoAnswer
from alphalattice.investment.portfolio_strategy_lab.application.file_parts import (
    open_file_parts,
    opening_book,
    stuck_at_close,
    told_at_close,
)
from alphalattice.investment.portfolio_strategy_lab.application.list_book import walk_with_exits
from alphalattice.investment.portfolio_strategy_lab.application.strategy_book import (
    LastBook,
    StrategyBook,
)
from tests._support.identity_fixtures import fixture_digest
from tests.unit.portfolio_strategy_lab.application.test_decision_updates import _at
from tests.unit.portfolio_strategy_lab.application.test_file_book import _answer, _running
from tests.unit.portfolio_strategy_lab.application.test_list_book import (
    Prices,
    _points,
    _weekdays,
)

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/application/file_parts.py"

NAMES = ("N0", "N1", "N2", "N3", "N4", "N5")
PARTS, LARGEST, ROWS = 3, 0.3, 18
MEMBERS = [{*NAMES}] * 12 + [{*NAMES} - {"N0", "N3"}] * (ROWS - 12)
"""Who is on the list each day: two names leave it."""


def _drawn() -> Prices:
    """Six names over some weeks: one pays, one has no bar for two days, one stops for good."""
    rng = np.random.default_rng(1223)
    moved, opened = (rng.normal(0, size, (24, 6))[: ROWS + 2] for size in (0.03, 0.015))
    close = 100 * np.exp(np.cumsum(moved, axis=0))
    opens = close * np.exp(opened)
    bars = {name: list(zip(opens[:, n], close[:, n], strict=True)) for n, name in enumerate(NAMES)}
    bars["N1"][9:11] = [None] * 2
    bars["N4"][12:] = [None] * (ROWS - 10)
    return Prices(_weekdays(date(2025, 5, 5), ROWS + 2), bars, {"N2": {8: 2.0, 15: 1.0}})


def _asks(day: int, held: Mapping[str, float]) -> Mapping[str, float]:
    """Other names each day, more of the first than the limit allows, and some days what it holds,
    half of that, or nothing. It asks for N1 and N4 whether or not they have a price."""
    if day % 5 == 3:
        return held
    if day % 7 == 6:
        return {name: share / 2 for name, share in held.items()}
    if day == 16:
        return {}
    return {NAMES[(day + step) % 6]: share for step, share in ((0, 0.6), (1, 0.2), (3, 0.1))}


def _seen(prices: Prices, through: int) -> LocalQAMarketSnapshot:
    """What the update has observed by a day."""
    return LocalQAMarketSnapshot.create(
        source_hash=fixture_digest("source"),
        through=prices.days[through],
        ordered_listing_ids=NAMES,
        schedule=_points(prices.days),
        bars=tuple(
            CapturedMarketBar(name, "p", day, bar[0], max(bar), min(bar), bar[1], 1000)
            for at, day in enumerate(prices.days[: through + 1])
            for name in NAMES
            if (bar := prices.bars[name][at])
        ),
        actions=tuple(
            event
            for events in prices.actions().values()
            for event in events
            if event.effective_date <= prices.days[through]
        ),
    )


@pytest.mark.proves("portfolio_strategy_lab.a_files_daily_is_its_replay")
def test_the_daily_holds_in_every_part_what_the_replay_held() -> None:
    """One run of the file over the whole span, and the same file run daily from the fourth day on:
    it is told the same at each close, and each part holds the same names and cash at each open."""
    prices = _drawn()
    market = prices.market(MEMBERS)
    told, filled = [], []

    def heard(row: int, executed: np.ndarray, cash: float) -> None:
        replay.filled(row, executed, cash)
        filled.append(replay.holdings)

    replay = StrategyBook(
        market,
        parts=PARTS,
        largest_name=LARGEST,
        ask=_asks,
        kept=lambda answer: told.append(answer.held),
    )
    _, exits = walk_with_exits(market, replay, EveryFormationClock(), entry_observer=heard)
    assert [left.listing_id for left in exits] == ["N4"]

    names, cash = filled[3]
    parts = tuple({n: float(s) for n, s in zip(NAMES, row, strict=True) if s} for row in names)
    book = opening_book(
        LastBook(prices.days[3], 4, parts, tuple(cash.tolist()), {}), NAMES, market.points[3]
    )
    running = _running(
        parts=PARTS,
        largest_name=LARGEST,
        ordered_listing_ids=NAMES,
        listing_labels=NAMES,
        initial_book=book,
    )
    update = None
    held_stuck: set[str] = set()
    for row in range(4, ROWS):
        evening = _seen(prices, row)
        line = line_at_close(
            checkpoint=running,
            previous=update,
            observed=evening,
            open_selected_book=open_file_parts,
        )
        book = line.book
        names, cash = filled[row - 1]
        np.testing.assert_allclose(book.sleeves, names, atol=1e-12, err_msg=str(row))
        np.testing.assert_allclose(book.part_cash, cash, atol=1e-12, err_msg=str(row))
        shown = told_at_close(book, evening)
        assert dict(shown) == pytest.approx(told[row], abs=1e-12)
        update = advance_decision_state(
            checkpoint=running,
            previous=update,
            prepared=_answer(
                formation_session=prices.days[row],
                part=row % PARTS,
                told=shown,
                asked=(asked := tuple(sorted(_asks(row, dict(shown)).items()))),
                stuck=(stuck := stuck_at_close(names_met := [*dict((*shown, *asked))], evening)),
                departed=tuple(sorted({*names_met} - MEMBERS[row])),
            ),
            observed=evening,
            plan_hash=fixture_digest("plan"),
            published_at=_at(prices.days[row], 21),
            open_selected_book=open_file_parts,
            line=line,
        )
        assert (update.book, update.events) == (book, line.events)
        held_stuck |= {*stuck} & dict(shown).keys()
    assert held_stuck == {"N1", "N4"}  # the due part held each one while nobody traded it


@pytest.mark.proves("portfolio_strategy_lab.a_files_daily_is_its_replay")
def test_a_part_asked_back_to_what_it_opened_with_is_traded_back() -> None:
    """Two halves drift apart by the close: told so, the file asks for halves again. That is a
    trade, though it asks for the very shares the part had at the open."""
    prices = _drawn()
    last = LastBook(prices.days[3], 4, ({"N0": 0.5, "N2": 0.5},), (0.0,), {})
    book = opening_book(last, NAMES, _points(prices.days)[3])
    axis = {"ordered_listing_ids": NAMES, "listing_labels": NAMES, "initial_book": book}
    running = _running(parts=1, largest_name=1.0, **axis)
    evening = _seen(prices, 4)
    told = told_at_close(book, evening)
    assert abs(dict(told)["N0"] - 0.5) > 0.001
    asked = (("N0", 0.5), ("N2", 0.5))
    proposal = make_proposal(
        checkpoint=running,
        book=book,
        prepared=_answer(formation_session=prices.days[4], part=0, told=told, asked=asked),
        observed=evening,
        open_selected_book=open_file_parts,
    )
    assert proposal.close_weights != pytest.approx(proposal.estimated_weights, abs=0.001)
    assert [proposal.estimated_weights[n] for n in (0, 2)] == pytest.approx([0.5, 0.5])


@pytest.mark.proves("portfolio_strategy_lab.a_file_without_an_answer_trades_nothing")
def test_a_day_without_an_answer_keeps_every_part_as_it_is() -> None:
    """The file failed: nothing is bought or sold, though one name has grown past its limit."""
    prices = _drawn()
    points = _points(prices.days)
    parts = ({"N0": 0.3}, {"N2": 0.2}, {})
    book = opening_book(LastBook(prices.days[3], 4, parts, (0.05, 0.1, 0.35), {}), NAMES, points[3])
    running = _running(
        parts=PARTS,
        largest_name=0.1,
        ordered_listing_ids=NAMES,
        listing_labels=NAMES,
        initial_book=book,
    )
    evening = _seen(prices, 4)
    proposal = make_proposal(
        checkpoint=running,
        book=book,
        prepared=_answer(
            formation_session=prices.days[4],
            part=1,
            told=told_at_close(book, evening),
            asked=None,
            no_answer=NoAnswer("strategy_check.error", "it divided by zero", 7),
        ),
        observed=evening,
        open_selected_book=open_file_parts,
    )
    settled = settle_entry(
        checkpoint=running,
        proposal=proposal,
        observed=_seen(prices, 5),
        open_selected_book=open_file_parts,
    )
    assert proposal.estimated_weight_changes == pytest.approx((0.0,) * 6, abs=1e-15)
    assert settled.turnover == pytest.approx(0.0, abs=1e-15)
    assert settled.entry.sleeves[1][2] / settled.entry.part_cash[1] > 0
    assert settled.entry.next_position == 5


@pytest.mark.proves("portfolio_strategy_lab.a_files_daily_is_its_replay")
def test_an_opening_of_another_day_or_name_is_refused() -> None:
    """The last book opens on its own day, with every name it holds."""
    points = _points(_drawn().days)
    last = LastBook(points[3].formation_session, 4, ({"N0": 0.5}, {}), (0.0, 0.5), {})
    for axis, schedule in ((NAMES, points[4]), (NAMES[1:], points[3])):
        with pytest.raises(ValueError, match=r"portfolio_update\.file_opening_invalid"):
            opening_book(last, axis, schedule)


@pytest.mark.proves("portfolio_strategy_lab.a_files_daily_is_its_replay")
def test_an_empty_part_is_told_nothing_and_stays_empty() -> None:
    """The other parts' buys took its cash: the file is asked in its turn and nothing is bought."""
    prices = _drawn()
    parts = ({"N0": 0.6}, {}, {"N2": 0.3})
    last = LastBook(prices.days[3], 4, parts, (0.05, 0.0, 0.05), {})
    book = opening_book(last, NAMES, _points(prices.days)[3])
    running = _running(
        parts=PARTS, ordered_listing_ids=NAMES, listing_labels=NAMES, initial_book=book
    )
    evening = _seen(prices, 4)
    assert told_at_close(book, evening) == ()
    day = _answer(formation_session=prices.days[4], part=1, told=(), asked=(("N1", 0.5),))
    settled = settle_entry(
        checkpoint=running,
        proposal=make_proposal(
            checkpoint=running,
            book=book,
            prepared=day,
            observed=evening,
            open_selected_book=open_file_parts,
        ),
        observed=_seen(prices, 5),
        open_selected_book=open_file_parts,
    )
    assert settled.turnover == pytest.approx(0.0, abs=1e-15)
    assert not any(settled.entry.sleeves[1]) and settled.entry.part_cash[1] == 0.0
