"""What stands beside a verdict's word: the lead when trading costs more, and the days since."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import numpy as np
import pytest

from alphalattice.capabilities.validation.chance import error_of
from alphalattice.investment.portfolio_strategy_lab.application.list_book import BookPath
from alphalattice.investment.portfolio_strategy_lab.application.strategy_trial import (
    COST_BPS_PER_SIDE,
    judged_days,
)
from alphalattice.investment.portfolio_strategy_lab.reporting import model_scorecard
from alphalattice.investment.portfolio_strategy_lab.reporting.beside_a_word import (
    Since,
    at_costs,
    lead_since,
    since_words,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_lead import lead

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/reporting/beside_a_word.py"
FIRST = date(2020, 1, 1)


def book(seed: int, sessions: int, *, trades: bool = True) -> BookPath:
    draw = np.random.default_rng(seed)
    traded = draw.uniform(0, 0.4, sessions) * trades
    return BookPath(draw.normal(0.0005, 0.01, sessions), traded, np.zeros((sessions, 1)))


def judged(ours: BookPath, held: BookPath) -> dict[str, Any]:
    """A scorecard of two books, a day of the calendar a session."""
    days = [FIRST + timedelta(days=at) for at in range(len(ours.one_way_turnovers))]
    return {
        "daily": judged_days(days, ours, held),
        "costs": {"basis_points_a_side": COST_BPS_PER_SIDE},
    }


@pytest.mark.proves("portfolio_strategy_lab.a_lead_is_said_at_dearer_trading")
@pytest.mark.parametrize("trades", [True, False], ids=["trades", "never-trades"])
def test_the_lead_at_two_and_three_times_the_cost_is_a_walks_at_that_cost(trades: bool) -> None:
    """The list pays more too, and a book with no trade keeps its own return."""
    ours, held = book(1, 600, trades=trades), book(2, 600)

    said = at_costs(judged(ours, held))

    assert [(one["times"], one["basis_points_a_side"]) for one in said] == [(2, 10), (3, 15)]
    for one in said:
        cost = one["basis_points_a_side"]
        walked = lead(ours.net_simple_returns(cost), held.net_simple_returns(cost))
        assert tuple(one["lead"].values()) == pytest.approx(walked, abs=1e-12)


@pytest.mark.proves("portfolio_strategy_lab.a_lead_is_said_at_dearer_trading")
def test_a_verdict_that_kept_no_trading_or_is_too_short_says_nothing_of_dearer_trading() -> None:
    old = judged(book(1, 600), book(2, 600))
    del old["daily"]["traded_more"]
    assert at_costs(old) == at_costs(judged(book(1, 503), book(2, 503))) == []


@pytest.mark.proves("portfolio_strategy_lab.a_file_says_the_days_it_could_not_be_fitted_to")
@pytest.mark.parametrize("sessions", [0, 30, 200])
def test_a_young_file_says_how_many_days_there_were_and_no_figure(sessions: int) -> None:
    """Written after its span's last day, as every file is when it is first judged."""
    since = Since(FIRST + timedelta(days=700), sessions)

    said = lead_since(judged(book(1, 600), book(2, 600)), since)

    assert said == {"written": "2021-12-01", "sessions": sessions, "judged": 0, "needed": 504}
    assert "it was judged on" not in since_words(said, None)


@pytest.mark.proves("portfolio_strategy_lab.a_file_says_the_days_it_could_not_be_fitted_to")
def test_the_days_judged_count_from_the_exchanges_day_and_the_persons_is_told() -> None:
    """At eight in Shanghai it is still the evening before in New York."""
    told = FIRST + timedelta(days=650)
    since = Since(told, 100, exchange_day=told - timedelta(days=1))

    said = lead_since(judged(book(1, 700), book(2, 700)), since)

    assert (said["written"], said["judged"]) == (told.isoformat(), 50)


@pytest.mark.proves("portfolio_strategy_lab.a_file_says_the_days_it_could_not_be_fitted_to")
@pytest.mark.parametrize(("after", "spoken"), [(504, True), (503, False)])
def test_the_lead_since_is_of_the_days_after_the_file_was_written_alone(
    after: int, spoken: bool
) -> None:
    """The day it was written on is not one of them. What the lead came to is the span's own, with
    its error, and no yearly figure."""
    ours, held = book(1, 700), book(2, 700)
    written = FIRST + timedelta(days=699 - after)

    said = lead_since(judged(ours, held), Since(written, 800))

    assert (said["judged"], said["sessions"], "lead" in said) == (after, 800, spoken)
    if spoken:
        ahead = (ours.net_simple_returns(5) - held.net_simple_returns(5))[-after:]
        error = error_of(ahead)
        assert error is not None
        assert said["lead"] == {
            "over_the_span": pytest.approx(ahead.sum()),
            "error": pytest.approx(error * after),
        }


@pytest.mark.proves("portfolio_strategy_lab.a_file_says_the_days_it_could_not_be_fitted_to")
@pytest.mark.parametrize(("together", "spoken"), [(21, True), (140, False)])
def test_a_models_days_since_are_read_by_its_ranking(together: int, spoken: bool) -> None:
    """A day that was not ranked is none of them, and a model that looks far ahead needs more."""
    ranked: list[float | None] = np.random.default_rng(3).normal(0.02, 0.1, 700).tolist()
    ranked[-1] = None
    days = [(FIRST + timedelta(days=at)).isoformat() for at in range(700)]
    scorecard = {
        "ranking": {"sessions_together": together},
        "daily": {"sessions": days, "ranking": ranked},
    }

    said = model_scorecard.stands_beside(scorecard, Since(FIRST + timedelta(days=149), 600))

    said = said["since_written"]
    assert (said["judged"], said["needed"]) == (549, 504 if spoken else 560)
    own = np.asarray(ranked[150:-1], dtype=np.float64)
    ranking = {"mean": pytest.approx(own.mean()), "error": error_of(own, together=together)}
    assert said.get("ranking") == (ranking if spoken else None)
