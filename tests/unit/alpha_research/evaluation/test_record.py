"""Whether a trained model still ranks what follows, read from its scores and the returns."""

from dataclasses import replace
from datetime import date, timedelta

import numpy as np
import pytest

from alphalattice.investment.alpha_research.evaluation.record import (
    ScoredSessions,
    first_names,
    model_record,
    months_after,
)

TEST_SOURCE = "src/alphalattice/investment/alpha_research/evaluation/record.py"
NAMES, A_MONTH = 120, 10
NOT_CHOSEN = -1.0  # what a model that ranks only its candidates gives every other name


def _scored(follows, *, chosen=NAMES):
    """Ten sessions of each month from January, whose scores follow the next return as closely as
    `follows` says of the month; a model that chooses ranks the first `chosen` names."""
    draw = np.random.default_rng(7)
    days = [date(2026, 1 + month, 1 + day) for month in range(len(follows)) for day in range(10)]
    came, noise = draw.normal(0, 0.02, (2, len(days), NAMES))
    scores = 1 + np.repeat(follows, A_MONTH)[:, None] * came + noise
    scores[:, chosen:] = NOT_CHOSEN
    ends = [*days[2:], *(days[-1] + timedelta(days=n) for n in (1, 2))]
    return ScoredSessions(tuple(zip(days, ends, strict=True)), scores, came)


@pytest.mark.proves("alpha_research.a_model_stands_by_the_months_it_was_scored_on")
@pytest.mark.parametrize(
    ("follows", "standing"),
    [
        pytest.param([1.0] * 10, "holds", id="every-month"),
        pytest.param([1.0] * 4 + [0.0] * 6, "fading", id="not-for-six-months"),
        pytest.param([0.0] * 10, "unproven", id="never"),
        pytest.param([-1.0] * 10, "unproven", id="the-wrong-way-round"),
        pytest.param([1.0] * 3, "holds", id="nothing-to-compare-with"),
    ],
)
def test_a_model_holds_until_its_last_months_fall_by_more_than_chance(follows, standing):
    record = model_record(_scored(follows), 1, (), False)
    assert record["standing"] == standing
    assert (record["start"], record["days"]) == ("2026-01-01", 10 * len(follows))
    months = record["months"]
    assert [month["month"] for month in months] == [f"2026-{n + 1:02}" for n in range(len(follows))]
    assert np.mean([month["ic"] for month in months]) == pytest.approx(record["ic"])
    assert [month["trend"] is None for month in months] == [n < 5 for n in range(len(follows))]
    assert months[-1]["trend"] in (None, pytest.approx(record["recent"]))


@pytest.mark.proves("alpha_research.a_model_stands_by_the_months_it_was_scored_on")
def test_each_tenth_of_a_ranking_says_what_it_earned_above_all_of_it():
    """The lowest scores stand first; a tenth no name falls in, since most share one score, says
    nothing."""
    scored = _scored([1.0] * 3)
    tenths = model_record(scored, 1, (), False)["tenths"]
    earned = [one["excess"] for one in tenths]
    assert len(tenths) == 10 and sum(earned) == pytest.approx(0, abs=1e-12)
    assert earned[0] < -0.005 < 0.005 < earned[-1] and tenths[-1]["t"] > 2 > -2 > tenths[0]["t"]
    alike = scored.scores + 1
    alike[:, 12:] = 0.5
    read = model_record(replace(scored, scores=alike), 1, (), False)["tenths"]
    assert [n for n, one in enumerate(read) if one["excess"] is not None] == [4, 9]


@pytest.mark.proves("alpha_research.a_model_stands_by_the_months_it_was_scored_on")
def test_a_return_over_two_sessions_needs_both_settled_and_side_by_side():
    """A missing session in between, or a return not settled yet, leaves its session out."""
    scored = _scored([1.0])
    sessions, returns = list(scored.sessions), scored.returns.copy()
    sessions[4] = (sessions[4][0], sessions[5][0])  # it ended before the next session was formed
    returns[-1] = np.nan
    sessions[-1] = (sessions[-1][0], None)
    record = model_record(replace(scored, sessions=tuple(sessions), returns=returns), 2, (), False)
    assert (record["horizon"], record["days"], record["end"]) == (2, 7, "2026-01-08")


@pytest.mark.proves("alpha_research.a_model_stands_by_the_months_it_was_scored_on")
def test_a_model_that_chooses_is_read_over_its_candidates_and_the_choice_apart():
    scored = _scored([1.0] * 6, chosen=104)
    own = model_record(scored, 1, ("2026-01", "2026-04", "2026-07", "2026-12"), True)
    assert (own["names"], own["trained"], own["next"]) == (104, "2026-04", "2026-07")
    assert model_record(scored, 1, (), False)["offered"] is None
    assert own["offered"]["ic"] != own["ic"] and own["months"][-1]["trend_offered"] is not None


@pytest.mark.proves("alpha_research.a_model_stands_by_the_months_it_was_scored_on")
def test_each_training_is_read_by_the_months_until_the_next():
    """A longer month counts for more; one whose months end before the record begins has none."""
    months = [
        {"month": f"2026-{n:02}", "ic": ic, "days": days}
        for n, ic, days in ((4, 0.1, 10), (5, 0.4, 20), (6, 0.1, 10), (7, -0.2, 5))
    ]
    assert months_after(months, ("2026-01", "2026-04", "2026-07")) == [
        None,
        pytest.approx(0.25),
        pytest.approx(-0.2),
    ]
    assert months_after([], ()) == []


@pytest.mark.proves("alpha_research.a_model_stands_by_the_months_it_was_scored_on")
def test_the_ten_names_rated_highest_stand_beside_where_they_stood_before():
    """Of two with one score the first by name leads, and one that was not ranked before says so."""
    now = {f"n{at:02}": float(min(at, 11)) for at in range(1, 14)}
    first = first_names(now, {"n11": 1.0, "n12": 2.0})
    assert [one["name"] for one in first[:4]] == ["n11", "n12", "n13", "n10"]
    assert [(one["rank"], one["before"]) for one in first[:3]] == [(1, 2), (2, 1), (3, None)]
    assert len(first) == 10 and first_names({}, now) == []
