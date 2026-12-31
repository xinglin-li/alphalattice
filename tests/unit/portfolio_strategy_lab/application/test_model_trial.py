"""How a model's scores are read against what followed, one day at a time and over a span."""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

import numpy as np
import pytest

from alphalattice.control.task_control.model_file import read_model
from alphalattice.control.task_control.strategy_guard import StrategyRefused
from alphalattice.investment.alpha_research.evaluation.metrics import RankReading
from alphalattice.investment.alpha_research.experiments.policies import load_alpha_metric_policy
from alphalattice.investment.portfolio_strategy_lab.application.model_trial import (
    DayRead,
    facts,
    model_result,
    read_day,
)

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/application/model_trial.py"

MODEL = read_model(
    b'name = "one"\nuniverse = "sp-500"\nahead = 5\n\n\ndef scores(day):\n    return {}\n'
)


def read(scored: Any, followed: Any) -> DayRead:
    lanes = (np.asarray(lane, dtype=np.float64) for lane in (scored, followed))
    return read_day(RankReading(load_alpha_metric_policy()), *lanes)


@pytest.mark.proves("portfolio_strategy_lab.a_model_is_read_on_enough_of_its_list")
@pytest.mark.parametrize(
    ("listed", "scored", "why"),
    [
        pytest.param(500, 100, None, id="a-hundred-of-a-long-list"),
        pytest.param(500, 99, "too_few_names", id="one-fewer"),
        pytest.param(100, 80, None, id="four-fifths-of-a-short-one"),
        pytest.param(100, 79, "too_few_names", id="fewer-than-that"),
    ],
)
def test_a_day_is_read_on_a_hundred_names_or_four_fifths_of_a_shorter_list(
    listed: int, scored: int, why: str | None
) -> None:
    """A name with no score or no return is not one of them."""
    scores, followed = np.arange(float(listed)), np.arange(float(listed))
    scores[scored + 5 :], followed[:5] = np.nan, np.nan

    found = read(scores, followed)

    assert (found.names, found.left_out) == (scored, why)
    assert found.ranking == (None if why else pytest.approx(1.0))


@pytest.mark.proves("portfolio_strategy_lab.a_model_is_read_on_enough_of_its_list")
def test_a_days_first_names_are_what_a_book_would_hold() -> None:
    """Of a hundred names the first 35 earn 82 on average and the rest 32. Scores all alike have
    no order, and a list of thirty has no rest to stand above."""
    order = np.arange(100.0)

    assert read(order, order).first == pytest.approx(50)
    assert read(-order, order).ranking == pytest.approx(-1)
    assert read(np.ones(100), order).left_out == "no_order"
    assert read(order[:30], order[:30]) == DayRead(30, pytest.approx(1.0), None)


@pytest.mark.proves("portfolio_strategy_lab.a_models_days_left_out_are_counted")
def test_a_score_whose_company_was_gone_by_the_end_is_counted() -> None:
    """Two of a hundred scored names have no price at the end: the day is read without them, and
    how many they were is kept. A name that was never scored is not one of them."""
    scores, followed = np.arange(101.0), np.arange(101.0)
    followed[:2], scores[100] = np.nan, np.nan

    found = read(scores, followed)

    assert (found.names, found.unpriced) == (98, 2)
    assert days(found, found)["scores_without_a_return"] == 4


def days(*read_on: DayRead) -> dict[str, Any]:
    first = date(2024, 1, 1)
    sessions = [first + timedelta(days=place) for place in range(len(read_on))]
    return facts(MODEL, sessions, read_on, prices_through=date(2026, 1, 1))


@pytest.mark.proves("portfolio_strategy_lab.a_models_days_left_out_are_counted")
def test_a_span_is_the_mean_of_the_days_read_with_the_others_counted() -> None:
    """400 days: the last 126 read lately, each month and year its own mean, two left out."""
    left = [DayRead(3, None, None, "too_few_names"), DayRead(99, None, None, "no_order")]
    said = days(*left, *[DayRead(100, 0.1, 0.02)] * 274, *[DayRead(120, -0.1, None)] * 124)

    assert said["span"]["sessions"] == 398
    assert said["ranking"]["mean"] == pytest.approx((274 * 0.1 - 124 * 0.1) / 398)
    assert said["ranking"]["sessions_together"] == 21
    assert said["lately"] == {"sessions": 126, "mean": pytest.approx((0.2 - 12.4) / 126)}
    assert said["first_names"]["above_the_rest"] == pytest.approx(0.02)
    assert said["days_left_out"] == {"too_few_names": 1, "no_order": 1}
    assert said["names_read"] == {"fewest": 100, "middle": 100, "most": 120}
    assert said["months"][0] == {"month": "2024-01", "sessions": 29, "mean": pytest.approx(0.1)}
    assert [(year["year"], year["sessions"]) for year in said["years"]] == [(2024, 364), (2025, 34)]
    assert said["daily"]["ranking"][:3] == [None, None, 0.1]
    result = model_result(said, "blake3:a")
    assert (result.lead, result.tells) == (said["ranking"]["mean"], False)  # under two years


@pytest.mark.proves("portfolio_strategy_lab.a_models_days_left_out_are_counted")
def test_a_model_none_of_whose_days_can_be_read_did_not_run() -> None:
    """It says how many days had one score for every name and how many too few names."""
    with pytest.raises(StrategyRefused) as refused:
        days(*[DayRead(100, None, None, "no_order")] * 2, DayRead(3, None, None, "too_few_names"))

    assert re.findall(r"\d+", str(refused.value)) == ["3", "2", "1"]
