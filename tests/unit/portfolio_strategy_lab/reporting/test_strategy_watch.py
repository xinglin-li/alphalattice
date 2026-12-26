"""Whether a strategy at work does as its history promised, on histories made up for it."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from functools import partial

import numpy as np
import pytest

from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_watch import (
    A_YEAR,
    NEEDED,
    Promise,
    WorkedDay,
    promised,
    read_watch,
    usual,
)
from tests._support.identity_fixtures import fixture_digest

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/reporting/strategy_watch.py"
MEAN, DEVIATION = 0.0004, 0.007
MARKET = 0.0003
"""What the benchmark earns every day: only the excess moves."""
DAY = date(2026, 9, 1)


def excess(seed: int, days: int, mean: float = MEAN) -> np.ndarray:
    return np.random.default_rng(seed).normal(mean, DEVIATION, days)


def promise_of(ahead: np.ndarray, name: str = "strategy") -> Promise:
    beside = np.full(ahead.size, MARKET)
    return promised(beside + ahead, beside, identity=fixture_digest(name))


def worked(ahead: np.ndarray) -> list[WorkedDay]:
    return [
        WorkedDay((DAY + timedelta(days=at)).isoformat(), MARKET + float(one), MARKET)
        for at, one in enumerate(ahead)
    ]


HISTORY = promise_of(excess(1, 750))
watch = partial(read_watch, course=True)


@pytest.mark.proves("portfolio_strategy_lab.a_strategy_at_work_is_told_from_its_own_history")
def test_one_healthy_year_in_ten_speaks() -> None:
    """Two hundred new years like the history's own, seldom enough 6.5 points off a true tenth."""
    history = excess(2, 750)
    promise = promise_of(history)
    draw = np.random.default_rng(3)

    spoke = 0
    for _ in range(200):
        blocks = [np.arange(21) + at for at in draw.integers(0, 750, 12)]
        year = worked(history[np.concatenate(blocks) % 750][:A_YEAR])
        spoke += any(day["below"] for day in watch(promise, year)["course"])
    assert spoke / 200 == pytest.approx(0.1, abs=0.065)


@pytest.mark.proves("portfolio_strategy_lab.a_strategy_at_work_is_told_from_its_own_history")
def test_a_planted_fall_is_found_with_its_day_once_until_it_has_come_back() -> None:
    """Sixty days as usual, then one deviation less a day: the alarm speaks once, by the day the
    fall was planted, stays while the days are usual again, and falls silent when they make up
    for it."""
    days = worked(np.concatenate([excess(4, 60), excess(5, 40, MEAN - DEVIATION)]))
    back = days + worked(np.concatenate([excess(6, 10), excess(7, 60, MEAN + DEVIATION)]))

    before, found = watch(HISTORY, days[:60]), watch(HISTORY, days)
    spoke = found["alarm"]["spoke_on"]

    assert (before["state"], before["below_since"], before["alarm"]["spoke_on"]) == (
        "USUAL",
        None,
        None,
    )
    assert found["state"] == "BELOW_ITS_HISTORY"
    planted, since = days[60].day, found["below_since"]
    assert abs((date.fromisoformat(since) - date.fromisoformat(planted)).days) <= 5
    assert planted < spoke < days[90].day
    later = watch(HISTORY, back[:110])
    assert (later["below_since"], later["alarm"]["spoke_on"]) == (since, spoke)
    end = watch(HISTORY, back)
    assert (end["state"], {day["below"] for day in end["course"]}) == ("USUAL", {None, since})


@pytest.mark.proves("portfolio_strategy_lab.a_strategy_at_work_is_told_from_its_own_history")
@pytest.mark.parametrize("days", [21, 75])
def test_eight_new_strategies_in_ten_stand_in_the_usual_range_on_a_day(days: int) -> None:
    """Each history is a sample of its own, so its mean is off, and the range allows for it."""
    inside = 0
    for seed in range(600):
        whole = excess(1000 + seed, 504 + days)
        promise = replace(HISTORY, **_measured(whole[:504]))
        since = watch(promise, worked(whole[504:]))["since_work"]
        inside += since["usual"]["low"] <= since["excess"] <= since["usual"]["high"]
    assert inside / 600 == pytest.approx(0.8, abs=0.05)


@pytest.mark.proves("portfolio_strategy_lab.a_strategy_at_work_is_told_from_its_own_history")
def test_the_range_allows_for_the_error_of_the_historys_own_mean() -> None:
    """After as many days as its history has, that error is as large as the days' own chance."""

    days = HISTORY.sessions

    def width(promise: Promise) -> float:
        return float(np.ptp(np.log1p([*usual(promise, days).values()])))

    known = replace(HISTORY, sessions=10**12)
    assert width(HISTORY) == pytest.approx(np.sqrt(2) * width(known), rel=1e-4)


def _measured(ahead: np.ndarray) -> dict[str, object]:
    """A history's own figures without its bar, which takes a tenth of a second to draw."""
    around = np.log1p(ahead)
    mean, wide = float(around.mean()), np.concatenate((around, around[:21])) - around.mean()
    total = np.concatenate(([0.0], np.cumsum(wide)))
    runs = (total[days : days + around.size] - total[: around.size] for days in range(1, 22))
    spreads = tuple(float(np.sqrt(np.mean(np.square(run)))) for run in runs)
    return {"sessions": around.size, "mean": mean, "spreads": spreads}


@pytest.mark.proves("portfolio_strategy_lab.a_strategy_at_work_is_told_from_its_own_history")
def test_under_twenty_days_nothing_is_said_of_the_range_or_the_alarm() -> None:
    """However far it has fallen; its excess and its fall are still its own."""
    fallen = worked(np.full(NEEDED, -0.05))
    few, enough = watch(HISTORY, fallen[:-1]), watch(HISTORY, fallen)

    assert (few["state"], few["alarm"], few["below_since"]) == ("TOO_FEW_DAYS", None, None)
    assert few["since_work"]["excess"] == pytest.approx(0.95**19 - 1)
    assert few["since_work"]["usual"] is few["last_month"]["usual"] is None
    assert {day["usual"] for day in few["course"]} == {None}
    assert enough["state"] == "BELOW_ITS_HISTORY"
    assert (enough["below_since"], enough["last_month"]["days"]) == (DAY.isoformat(), NEEDED)
    nothing = watch(HISTORY, [])
    assert (nothing["state"], nothing["since_work"], nothing["course"]) == (
        "TOO_FEW_DAYS",
        None,
        [],
    )


@pytest.mark.proves("portfolio_strategy_lab.a_strategy_at_work_is_told_from_its_own_history")
def test_a_promise_is_the_strategys_own_and_the_same_each_time_it_is_worked_out() -> None:
    """Its bar is drawn by its own identity; its fall is of its value and not of its excess."""
    ahead = excess(8, 504)
    ahead[100:102] = -0.1
    promise = promise_of(ahead)

    assert promise_of(ahead) == promise
    other = promise_of(ahead, "another")
    assert other != promise and other.bar == pytest.approx(promise.bar, rel=0.02)
    assert promise.deepest_fall < (1 - 0.1 + MARKET) ** 2 - 1
    fall = watch(promise, [WorkedDay("2026-09-01", -0.1, -0.1), WorkedDay("2026-09-02", 0.05, 0)])
    assert (fall["fall"]["now"], fall["course"][0]["fall"]) == pytest.approx((0.9 * 1.05 - 1, -0.1))
    assert fall["course"][0]["excess"] == 0


@pytest.mark.proves("portfolio_strategy_lab.a_strategy_at_work_is_told_from_its_own_history")
@pytest.mark.parametrize(
    ("ahead", "why"),
    [
        pytest.param(excess(9, A_YEAR - 1), "strategy_watch.history_too_short", id="under-a-year"),
        pytest.param(np.zeros(A_YEAR), "strategy_watch.history_has_no_excess", id="its-benchmark"),
    ],
)
def test_a_history_that_promises_nothing_is_refused_by_name(ahead: np.ndarray, why: str) -> None:
    with pytest.raises(ValueError, match=f"^{why.replace('.', chr(92) + '.')}$"):
        promise_of(ahead)
