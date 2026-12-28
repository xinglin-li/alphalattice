"""How far the person's word on a finished work came, and which words the next answer takes."""

from __future__ import annotations

from typing import Any

import pytest

from alphalattice.foundation.data_layer.work_words import Judged, Untold

TEST_SOURCE = "src/alphalattice/foundation/data_layer/work_words.py"


def _word(name: str, word: Any = "adopted", told: int | None = None, redone: Any = None) -> Judged:
    """A word that stands, by its id."""
    return Judged(name, f"work of {name}", "rev-1", word, None, 1, told, redone)


@pytest.mark.proves("data_layer.a_word_goes_out_to_one_session_and_says_how_far_it_came")
@pytest.mark.parametrize(
    ("word", "untold", "told", "redone"),
    [
        ("adopted", "untold", "settled", "settled"),
        ("dropped", "untold", "settled", "settled"),
        ("redo", "untold", "told", "settled"),
    ],
)
def test_a_word_is_settled_when_told_and_one_to_redo_by_the_work_that_takes_it_up(
    word: Any, untold: str, told: str, redone: str
) -> None:
    """What the page shows of each beside the word."""
    stages = [_word("w", word, *came).stage for came in ((None, None), (2, None), (2, "later"))]
    assert stages == [untold, told, redone]


@pytest.mark.proves("data_layer.a_word_goes_out_to_one_session_and_says_how_far_it_came")
def test_three_words_go_out_at_a_time_and_no_two_answers_take_the_same() -> None:
    """The first of them first; one a session was told of goes to no other."""
    standing = [_word("e"), _word("d", told=2), _word("c"), _word("b"), _word("a")]
    untold = Untold(lambda: 0.0)
    taken = [[one.id for one in untold.take(standing)] for _ in range(3)]
    assert taken == [["e", "c", "b"], ["a"], []]


@pytest.mark.proves("data_layer.a_word_goes_out_to_one_session_and_says_how_far_it_came")
def test_a_word_whose_answer_never_arrived_goes_out_again() -> None:
    """After the time it is held for, where no session was recorded as told of it by then."""
    clock = [0.0]
    untold = Untold(lambda: clock[0])
    untold.take([_word("b"), _word("a")])
    clock[0] = Untold.HELD - 0.1
    early = untold.take([_word("b", told=2), _word("a")])
    clock[0] = Untold.HELD
    assert (early, untold.take([_word("b", told=2), _word("a")])) == ((), (_word("a"),))
