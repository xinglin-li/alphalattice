"""A judged run priced once more the way its publisher ran it, one thing after another."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from itertools import pairwise

import numpy as np
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.portfolio_backtesting.metrics import evaluate_net_simple_return_path
from alphalattice.control.task_control.strategy_child import NO_ROOM
from alphalattice.control.task_control.strategy_guard import StrategyRefused
from alphalattice.foundation.data_layer.history_file_tries import Claim
from alphalattice.investment.portfolio_strategy_lab.application.list_book import (
    BookPath,
    hold_shares,
    hold_the_list,
)
from alphalattice.investment.portfolio_strategy_lab.application.lot_execution import PaperMarket
from alphalattice.investment.portfolio_strategy_lab.application.priced_again import (
    Held,
    as_told,
    at_the_close,
)
from alphalattice.markets import market
from tests.unit.portfolio_strategy_lab.application.test_list_book import Prices, _weekdays

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/application/priced_again.py"
pytestmark = pytest.mark.proves("portfolio_strategy_lab.a_claimed_figure_is_priced_apart")

DAYS = 600
SHARES = np.array([0.7, 0.2])


def ran(days: int = DAYS, seed: int = 7) -> tuple[Prices, Held]:
    """Two names, one of which pays a dividend, held at fixed shares beside the two in equal
    ones."""
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(rng.normal(0.0004, 0.012, (days, 2)), axis=0))
    opens = close * np.exp(rng.normal(0, 0.006, close.shape))
    bars = {name: list(zip(opens[:, n], close[:, n], strict=True)) for n, name in enumerate("AB")}
    prices = Prices(_weekdays(date(2021, 1, 4), days), bars, {"A": {40: 3.0}})
    market = prices.market([{"A", "B"}] * (days - 2))
    return prices, Held(market, hold_shares(market, SHARES), hold_the_list(market).held)


def test_a_fill_at_the_close_earns_from_that_close_to_the_next() -> None:
    """Worked out again from the prices alone, the dividend put back in at its day's open; what was
    held is what the judge's run held."""
    prices, held = ran()
    moved = at_the_close(held)

    bars = np.array([prices.bars[name] for name in "AB"])
    opens, closes = bars[:, :, 0].T, bars[:, :, 1].T
    more = np.ones_like(closes)
    more[40, 0] += 3.0 / opens[40, 0]
    from_close = closes[1:] * more[1:] / closes[:-1] - 1.0
    last = DAYS - 3
    expected = (held.path.executed_weights[1:last] * from_close[1:last]).sum(axis=1)
    assert moved.path.gross_simple_returns[1:last] == pytest.approx(expected, abs=1e-12)
    assert moved.path.executed_weights is held.path.executed_weights
    assert moved.path.one_way_turnovers is held.path.one_way_turnovers
    assert not np.allclose(moved.beside.gross_simple_returns, held.beside.gross_simple_returns)


def test_each_step_holds_the_ones_before_it_and_the_rest_is_not_explained() -> None:
    """From the judged figure to the publisher's own, nothing falls between two steps. The list as
    it is today is asked over the days the figure is over, and over no other."""
    _, held = ran()
    _, other = ran(300, seed=8)
    days, asked = held.market.formation_sessions, []

    def todays(sessions):
        asked.append(sessions)
        return other

    claim = Claim("a page", None, 0.8, 2.5, days[50].isoformat(), days[-20].isoformat())
    told = as_told(claim, held, bps_per_side=5, todays=todays)

    steps = told["steps"]
    names = ["judged", "its_days", "its_costs", "at_the_close", "todays_list"]
    assert [one["step"] for one in steps] == names and told["left_out"] == []
    whole = evaluate_net_simple_return_path(net_simple_returns=held.path.net_simple_returns(5))
    assert steps[0]["yearly_return"] == whole.annualized_return
    assert [one["basis_points_a_side"] for one in steps] == [5.0, 5.0, 2.5, 2.5, 2.5]
    assert {(one["first"], one["last"]) for one in steps[1:4]} == {(claim.first, claim.last)}
    # What was formed on the last two of them is held after them, and earned nothing in them.
    assert asked == [days[50:-21]]
    held_to = [one.holding_end_session.isoformat() for one in held.market.points[50:-21]]
    assert (steps[1]["sessions"], max(held_to)) == (len(held_to), claim.last)
    on_the_day = at_the_close(other).path.net_simple_returns(2)
    assert steps[-1]["sessions"] == len(on_the_day)
    between = sum(
        after["yearly_return"] - before["yearly_return"] for before, after in pairwise(steps)
    )
    assert steps[0]["yearly_return"] + between + told["not_explained"] == pytest.approx(0.8)


def test_a_publishers_rate_takes_the_place_of_what_an_exchange_charged() -> None:
    """A book in Hong Kong is judged at its exchange's own charges, which stand whatever rate is
    asked; a publisher's figure is priced at the publisher's, however high. Both by the year of
    that exchange."""
    _, plain = ran()
    path, beside = (
        replace(one, net_native=one.net_simple_returns(15)) for one in (plain.path, plain.beside)
    )
    of = market("XHKG")
    paper = PaperMarket(of, plain.market.ordered_listing_ids, plain.market.points, {}, {}, None)
    held = Held(replace(plain.market, paper=paper), path, beside)

    told = as_told(Claim("a post", costs=62.5), held, bps_per_side=5, todays=None)
    judged, rated, _ = told["steps"]

    share = of.session_count("annual_sessions") / len(path.gross_simple_returns)
    at_its_rate = path.gross_simple_returns - path.one_way_turnovers * 2 * 62.5 / 10_000
    for step, net in ((judged, path.net_native), (rated, at_its_rate)):
        assert step["yearly_return"] == pytest.approx(np.prod(1 + net) ** share - 1)
    assert "basis_points_a_side" not in judged and rated["basis_points_a_side"] == 62.5


@pytest.mark.parametrize(
    ("first", "last", "why"),
    [
        pytest.param(None, None, "not_said", id="no-days-named"),
        pytest.param("2025-01-02", "2026-06-30", "not_judged", id="days-kept-shut"),
        pytest.param("2021-03-01", "2021-06-30", "not_judged", id="under-a-year"),
    ],
)
def test_days_that_were_not_judged_are_said_to_be_missing(
    first: str | None, last: str | None, why: str
) -> None:
    """No yearly figure is made of them; the steps after them stand on all that was judged. A
    figure whose cost nobody named is priced at none."""
    _, held = ran()
    told = as_told(Claim("a post", first=first, last=last), held, bps_per_side=5, todays=None)

    assert told["left_out"] == [{"step": "its_days", "why": why}]
    assert [one["step"] for one in told["steps"]] == ["judged", "its_costs", "at_the_close"]
    assert {one["sessions"] for one in told["steps"]} == {DAYS - 2}
    assert told["steps"][1]["basis_points_a_side"] == 0.0 and "not_explained" not in told
    assert told["steps"][1]["yearly_return"] > told["steps"][0]["yearly_return"]


def test_a_list_that_cannot_be_asked_is_left_out_and_a_full_computer_is_not() -> None:
    """What the list or the file lacks there is no fault of the judgement; what the computer lacks
    leaves the whole run to go on later."""
    _, held = ran()

    def refuses(error: Exception):
        def todays(_sessions):
            raise error

        return as_told(Claim("a post"), held, bps_per_side=5, todays=todays)

    for error in (DataError("no day", code="x.y"), StrategyRefused("strategy_run.slow", "slow")):
        assert refuses(error)["left_out"][-1] == {"step": "todays_list", "why": "not_held"}
    with pytest.raises(StrategyRefused):
        refuses(StrategyRefused(NO_ROOM, "no room"))


def test_shares_held_all_the_time_are_renewed_with_the_list_and_keep_their_cash() -> None:
    """The average of a book that never chose a day is that book, and a tenth stays in cash."""
    _, held = ran()
    path: BookPath = held.path
    renewed = [
        row
        for row, day in enumerate(held.market.formation_sessions)
        if not row or day.month != held.market.formation_sessions[row - 1].month
    ]
    assert path.executed_weights[renewed] == pytest.approx(np.tile(SHARES, (len(renewed), 1)))
    assert np.count_nonzero(path.one_way_turnovers) == len(renewed)
