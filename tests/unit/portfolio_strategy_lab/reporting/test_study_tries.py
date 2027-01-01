"""What a research says of each study, from plain studies."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import numpy as np
import pytest

from alphalattice.capabilities.validation.chance import bar, kept_together, mean_in_errors
from alphalattice.foundation.data_layer.history_studies import Study, StudyMeasure
from alphalattice.investment.portfolio_strategy_lab.reporting import study_tries
from alphalattice.investment.portfolio_strategy_lab.reporting.study_tries import (
    in_words,
    read_studies,
)

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/reporting/study_tries.py"
UNTOLD, LUCK, SHORT = (
    "cannot be told on this list",
    "cannot be told from luck",
    "the span is too short to tell",
)
NINE_YEARS = 2268
MARKS = {
    ahead: [bar(tries, NINE_YEARS, together=kept_together(ahead)) for tries in (1, 20)]
    for ahead in (21, 63)
}
"""The marks of a first and a twentieth try over nine years, by the sessions a score looks ahead."""


def measured(
    t: float | None,
    *,
    counted: int = 1000,
    names: str = "ranked",
    candidate: str = "",
    together: int | None = None,
) -> tuple[StudyMeasure, ...]:
    """What a study recorded; one that says how many sessions its error kept `together` is of
    today, and one that does not is older."""
    dims: dict[str, Any] = {"horizon_sessions": 5, "names": names}
    dims |= {"candidate": candidate} if candidate else {}
    kept = {} if together is None else {"sessions_together": together}
    least = {} if together is None else {"names_at_least": 487}
    return (
        StudyMeasure("ic_mean", dims, None if t is None else 0.02),
        StudyMeasure("ic_t", dims | kept, t),
        StudyMeasure("n_obs", dims | {"sessions": "counted"} | least, counted),
        StudyMeasure("n_obs", dims | {"sessions": "scored"}, counted + 2),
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
@pytest.mark.parametrize(
    ("t", "ic", "first", "counted", "said"),
    [
        pytest.param(4.0, 0.02, 0.001, 1000, ["untold"], id="ahead"),
        pytest.param(4.0, 0.02, -0.001, 1000, ["untold", "first_less"], id="its-first-names-less"),
        pytest.param(1.0, 0.02, 0.001, 1000, ["luck"], id="by-luck"),
        pytest.param(-1.0, -0.02, -0.001, 1000, ["no_better"], id="behind"),
        pytest.param(-4.0, -0.02, -0.001, 1000, ["worse"], id="the-wrong-way"),
        pytest.param(None, None, 0.001, 200, ["too_short"], id="nothing-to-rank"),
    ],
)
def test_a_study_says_first_whether_its_score_tells_anything(
    t: float | None, ic: float | None, first: float, counted: int, said: list[str]
) -> None:
    """In a model's scorecard's own words, each candidate by its name; one whose study kept no
    count of its days has none."""
    kept = [
        one._replace(value=ic) if one.metric == "ic_mean" else one
        for one in measured(t, counted=counted, together=21)
    ]
    kept.append(StudyMeasure("held_excess", kept[0].dims, first))
    named = [one._replace(dims=one.dims | {"candidate": "ridge"}) for one in kept]
    asked: dict[str, Mapping[str, object]] = {"first_less": {"names": 35}}

    def say(key: str, slots: Mapping[str, object]) -> str:
        assert key.startswith("report.strategy.model_")
        name = key.removeprefix("report.strategy.model_")
        assert slots == asked.get(name, {"sessions": f"{counted:,}"})
        return name

    words = " ".join(said)
    assert in_words(read_studies([study(tuple(kept))]), say) == [words]
    assert in_words(read_studies([study(tuple(named))]), say) == [f"ridge: {words}"]
    assert in_words(read_studies([study(measured(4.0)), study(state="failed")]), say) == []


@pytest.mark.proves("portfolio_strategy_lab.luck_passes_a_study_as_rarely_as_it_says")
@pytest.mark.parametrize(
    ("ahead", "together", "needed"), [(1, 21, 504), (5, 21, 504), (21, 84, 504), (63, 252, 1008)]
)
def test_a_study_stands_by_the_sessions_its_error_kept_together(
    ahead: int, together: int, needed: int
) -> None:
    """The bar and the word are asked with that number: one session short of what they need there
    is no word, and how many are missing. An older one beside it keeps its numbers and its word."""
    assert kept_together(ahead) == together
    old, new, short, none = read_studies(
        [
            study(measured(4.0, counted=needed), question="old"),
            study(measured(4.0, counted=needed, together=together), question="new"),
            study(measured(4.0, counted=needed - 1, together=together), question="short"),
            study(measured(None, counted=together, together=together), question="none"),
        ]
    )

    measure = {"metric": "ic_mean", "value": 0.02, "horizon_sessions": 5}
    mark = bar(1, needed)
    judged = {"t": 4.0, "mark": mark, "mark_today": mark}
    assert (old["word"], old["measure"]) == (UNTOLD, measure | judged)
    own = bar(1, needed, together=together)
    said = {"read": needed, "of": needed + 2, "names_at_least": 487, "together": together}
    assert new["word"] == UNTOLD and "sessions_missing" not in new
    assert new["measure"] == measure | {"t": 4.0, "mark": own, "mark_today": own, "sessions": said}
    assert (short["word"], short["sessions_missing"]) == (SHORT, 1)
    assert (none["word"], none["sessions_missing"]) == (SHORT, needed - together)
    assert not {"t", "mark"} & {*short["measure"], *none["measure"]}


@pytest.mark.proves("portfolio_strategy_lab.luck_passes_a_study_as_rarely_as_it_says")
@pytest.mark.parametrize("ahead", [21, 63])
def test_luck_passes_one_study_in_twenty_and_the_best_of_twenty_no_more_often(ahead: int) -> None:
    """Scores that say nothing, over nine years whose returns share their sessions, 50 studies of
    20 candidates: one in twenty may pass by itself, and of twenty tries the best as rarely. By the
    error and the bar a study had before, 9% and 20% did."""
    draw, together = np.random.default_rng(1226 + ahead), kept_together(ahead)
    total = np.cumsum(draw.normal(size=(1000, NINE_YEARS + ahead)), axis=1)
    days = total[:, ahead:] - total[:, :-ahead]
    t = np.array([mean_in_errors(one, together=together)[1] for one in days]).reshape(50, 20)

    first, twentieth = MARKS[ahead]
    assert 0.03 < np.mean(t > first) < 0.08
    assert np.mean(t.max(axis=1) > twentieth) < 0.12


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
