"""A model's file read without running it, and what its answer may be."""

from __future__ import annotations

import pytest

from alphalattice.control.task_control.authored_file import refusal_words
from alphalattice.control.task_control.model_file import MODEL, checked_scores, read_model
from alphalattice.control.task_control.strategy_guard import StrategyRefused
from alphalattice.control.task_control.strategy_learning import Learns

TEST_SOURCE = "src/alphalattice/control/task_control/model_file.py"
FILE = """raise SystemExit("this file is read, never run")
name = "Rising names"
universe = "sp-100"
ahead = 5
fit_every = 63


def fit(day):
    x, y = day.learn(sessions=504)


def scores(day):
    return {}
"""


@pytest.mark.proves("task_control.a_model_file_says_what_it_is_without_running")
def test_a_model_says_once_how_far_it_looks() -> None:
    """Its fit learns from the return over the sessions its top names, and says only how many
    past days it needs."""
    read = read_model(FILE.encode())

    assert (read.name, read.universe, read.ahead) == ("Rising names", "sp-100", 5)
    assert read.learns == Learns(63, 504, 5)


@pytest.mark.proves("task_control.a_model_file_says_what_it_is_without_running")
@pytest.mark.parametrize(
    ("said", "instead", "line", "words"),
    [
        pytest.param("ahead = 5\n", "", None, "`ahead = 21`", id="how-far-left-out"),
        pytest.param("ahead = 5", "ahead = 0", None, "from 1 to 252", id="no-session-ahead"),
        pytest.param("def scores", "def positions", None, "def scores(day)", id="a-strategys"),
        pytest.param(
            *("sessions=504", "sessions=504, ahead=21", 9),
            "`x, y = day.learn(sessions=1260)`",
            id="how-far-said-twice",
        ),
    ],
)
def test_a_model_at_fault_is_refused_with_what_to_write(
    said: str, instead: str, line: int | None, words: str
) -> None:
    """What a model's own top and its one call need is named as a model writes it, and so is the
    command that writes one that works."""
    with pytest.raises(StrategyRefused, match=r"strategy_file\.invalid") as refused:
        read_model(FILE.replace(said, instead).encode())

    assert (refused.value.line, words in refused.value.detail) == (line, True), refused.value
    assert "`model new`" in refusal_words(refused.value, "models/mine.py", MODEL)["change"]


@pytest.mark.proves("task_control.a_model_answers_a_number_for_each_name_it_scores")
@pytest.mark.parametrize(
    ("answer", "words"),
    [
        pytest.param([("Z", 1.0)], "Z is not on the list", id="not-listed"),
        pytest.param([("A", 1.0), ("A", 2.0)], "A has two scores", id="twice"),
        pytest.param([("A", "a str")], "a str, not a number", id="no-number"),
        pytest.param([("A", float("-inf"))], "not a finite number", id="endless"),
    ],
)
def test_an_answer_that_is_no_score_of_each_name_is_refused(
    answer: list[tuple[object, object]], words: str
) -> None:
    """The first name whose score is not what one may be is named."""
    with pytest.raises(StrategyRefused, match="strategy_answer_invalid") as refused:
        checked_scores(answer, ("A", "B"))

    assert words in refused.value.detail


@pytest.mark.proves("task_control.a_model_answers_a_number_for_each_name_it_scores")
def test_a_missing_number_is_no_score() -> None:
    """A table worked out from a missing value holds none for that name: the others keep theirs,
    below zero too."""
    assert checked_scores([("A", float("nan")), ("B", -3.0)], ("A", "B")) == {"B": -3.0}
