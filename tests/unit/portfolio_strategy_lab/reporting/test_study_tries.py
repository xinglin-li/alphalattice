"""What a research says of each study, from plain studies."""

from __future__ import annotations

from typing import Any

import pytest

from alphalattice.foundation.data_layer.history_studies import Study, StudyMeasure
from alphalattice.investment.portfolio_strategy_lab.reporting import study_tries
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_lead import bar
from alphalattice.investment.portfolio_strategy_lab.reporting.study_tries import read_studies

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/reporting/study_tries.py"
UNTOLD, LUCK, SHORT = (
    "cannot be told on this list",
    "cannot be told from luck",
    "the span is too short to tell",
)


def measured(
    t: float | None, *, counted: int = 1000, names: str = "ranked", candidate: str = ""
) -> tuple[StudyMeasure, ...]:
    dims: dict[str, Any] = {"horizon_sessions": 5, "names": names}
    dims |= {"candidate": candidate} if candidate else {}
    return (
        StudyMeasure("ic_mean", dims, None if t is None else 0.02),
        StudyMeasure("ic_t", dims, t),
        StudyMeasure("n_obs", dims | {"sessions": "counted"}, counted),
    )


def study(measures: tuple[StudyMeasure, ...] = (), **more: Any) -> Study:
    said: dict[str, Any] = {
        "trial_id": "t",
        "task_id": None,
        "question": None,
        "idea": None,
        "method": "alpha",
        "universe": "sp-500",
        "valid_from": "2021-01-04",
        "valid_to": "2025-12-19",
        "asked_us": 1,
        "state": "completed",
    }
    return Study(**said | more, measures=measures)


@pytest.mark.proves("portfolio_strategy_lab.a_study_is_a_try_with_its_own_mark")
@pytest.mark.parametrize(
    ("one", "word"),
    [
        pytest.param(study(measured(4.0)), UNTOLD, id="ahead"),
        pytest.param(study(measured(1.0)), LUCK, id="by-luck"),
        pytest.param(study(measured(-3.0)), "worse", id="the-wrong-way"),
        pytest.param(study(measured(4.0, counted=200)), SHORT, id="under-two-years"),
        pytest.param(study(measured(None)), SHORT, id="nothing-to-rank"),
        pytest.param(study(measured(4.0, names="all")), "not measured", id="another-reading"),
        pytest.param(study(), "not measured", id="no-measure"),
        pytest.param(study(state="failed"), "did not run", id="failed"),
        pytest.param(study(state="running"), None, id="running"),
        pytest.param(study(state="cancelled"), None, id="stopped-by-a-person"),
    ],
)
def test_a_study_has_the_word_its_measure_earned(one: Study, word: str | None) -> None:
    """Its t and mark stand only beside a word that rests on them. A study ranks the past days of
    today's list, so none is called better."""
    (line,) = read_studies([one])

    assert line.get("word") == word
    assert ("t" in line.get("measure", {})) is (word in {UNTOLD, LUCK, "worse"})


@pytest.mark.proves("portfolio_strategy_lab.a_study_is_a_try_with_its_own_mark")
def test_a_mark_rises_with_the_tries_of_its_own_question_alone() -> None:
    """The second try of an idea needs more than its first, whichever list it reads. An idea
    nobody stated is its method on its list, and what is not ended raises nothing. A line with no
    result measured nothing."""
    lines = read_studies(
        [
            study(measured(4.0), question="h1"),
            study(measured(4.0), question="h1", universe="nasdaq-100"),
            study(measured(4.0)),
            study(state="running"),
            study(state="failed"),
            study(measured(4.0)),
            study(measured(4.0), universe="nasdaq-100"),
        ]
    )

    marks = [line["measure"]["mark"] for line in lines if "measure" in line]
    assert marks == [bar(n, 1000) for n in (1, 2, 1, 3, 1)]
    today = [line["measure"]["mark_today"] for line in lines if "measure" in line]
    assert today == [bar(n, 1000) for n in (2, 2, 3, 3, 1)]
    assert study_tries.measured([*lines, {"state": "unreadable"}, {"word": "not measured"}]) == 5


@pytest.mark.proves("portfolio_strategy_lab.a_study_is_a_try_with_its_own_mark")
def test_each_candidate_of_a_study_is_a_try() -> None:
    """A measure that is better for one try alone is luck by the twentieth."""
    many = [one for n in range(20) for one in measured(2.2, candidate=f"c{n:02}")]

    lines = read_studies([study(tuple(many))])

    assert [line["candidate"] for line in lines] == [f"c{n:02}" for n in range(20)]
    assert (lines[0]["word"], lines[-1]["word"]) == (UNTOLD, LUCK)
    assert {line["word_today"] for line in lines} == {LUCK}
