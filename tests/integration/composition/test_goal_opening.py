"""What an opening is handed, put into the words of an answer."""

from __future__ import annotations

import json

import pytest

from alphalattice.control.product_host.composition.goal_opening import (
    DIRECTIONS,
    ROOM,
    Beside,
    cut,
    directing,
    fitted,
    having_room,
)
from alphalattice.foundation.data_layer.directions import Direction
from alphalattice.foundation.data_layer.earlier_works import EarlierWork, Nearest
from alphalattice.foundation.data_layer.work_words import Judged

TEST_SOURCE = "src/alphalattice/control/product_host/composition/goal_opening.py"
VERDICTS = ("failure", "inconclusive", "success")


def _near(letter: str, size: int) -> Nearest:
    """Three works whose every sentence has this many of `letter`."""
    works = tuple(
        EarlierWork(
            f"01a2ad4d-1993-7ca1-9635-8ed6d15c4b0{n}", letter * size, letter * size, came, n
        )
        for n, came in enumerate(VERDICTS)
    )
    return Nearest(works, "NOT_IN_TIME", 1234)


@pytest.mark.proves("composition.an_opening_keeps_every_work_within_its_room")
@pytest.mark.parametrize("size", [1, 40, 90, 160, 240, 4000])
@pytest.mark.parametrize("letter", ["x", '"', "低"], ids=["plain", "escaped", "chinese"])
def test_every_work_stands_and_all_it_says_is_within_the_room(letter: str, size: int) -> None:
    """Only the further lines give way, those worth most kept first; the count of what is left out
    is within the room too. What the person said as they dropped the first stands before any of
    them, cut only where no room is left; with none of theirs none is made up."""
    near, said, sentence = _near(letter, size), letter * size, letter * min(size, 500)
    word = Judged("w", near.works[0].work, "rev-1", "dropped", sentence, 1, None, None)
    first = near.works[0]._replace(dropped=word)
    silent = near.works[1]._replace(dropped=word._replace(said=None))
    near = near._replace(works=(first, silent, near.works[2]))
    lessons = [(said, "unverified")] * 3
    beside = Beside(lessons, None, [{"step": "5c4b0a-a", "text": said}] * 4)

    _, kept = having_room([], near)
    assert kept is not None
    standing = len(kept.works)
    assert standing == 3 or size > 40, "a later work gives way to the person's words alone"
    whole = fitted(kept, lessons, [beside] * standing)
    told = whole["earlier"]

    assert len(json.dumps(whole, ensure_ascii=False)) <= ROOM
    assert [one["id"] for one in told["works"]] == [one.work[-8:] for one in near.works[:standing]]
    assert [one["came_to"] for one in told["works"]] == list(VERDICTS)[:standing]
    assert [one.get("word") for one in told["works"]] == ["dropped", "dropped", None][:standing]
    assert not any("said" in one for one in told["works"][1:])
    kept_of = told["works"][0]["said"]
    assert kept_of == cut(sentence, len(kept_of)) and len(kept_of) >= min(size, 240)
    assert all(one["question"] for one in told["works"])
    lines = len(told.get("lessons", ()))
    for one in told["works"]:
        lines += len(one["taught"]) + len(one["open_steps"]) + ("conclusion" in one)
    room = ROOM - len(json.dumps(whole, ensure_ascii=False))
    assert kept_of == sentence or (lines == 0 and room < 20), "cut only where no room is left"
    lines += told.get("left_out", 0)
    assert lines == 3 + standing * (3 + 1 + 4) + kept.left, "each line stands or is counted"


@pytest.mark.proves("composition.an_opening_keeps_every_work_within_its_room")
def test_why_there_was_nothing_new_stands_in_the_place_of_a_lesson() -> None:
    """Where a work has no lesson; and an opening with nothing to hand says so."""
    told = fitted(_near("x", 9), [], [Beside(nothing_new="It was known.")] * 3)["earlier"]

    assert {one["nothing_new"] for one in told["works"]} == {"It was known."}
    assert "lessons" not in told and "left_out" not in told
    for none in (Nearest(), None):
        assert fitted(none, [], [])["earlier"]["works"] == []


def _said(words: str, count: int) -> list[Direction]:
    """This many directions of the person's in these words."""
    ids = [f"01a2ad4d-1993-7ca1-9635-8ed6d15c4c{n:02}" for n in range(count)]
    return [Direction(one, words, 1_766_600_000_000_000, None) for one in ids]


@pytest.mark.proves("composition.the_persons_directions_take_the_openings_room_first")
@pytest.mark.parametrize("size", [6, 40, 160])
@pytest.mark.parametrize("letter", ["x", '"', "低"], ids=["plain", "escaped", "chinese"])
@pytest.mark.parametrize("asked", [40, 4000], ids=["short-works", "long-works"])
def test_the_newest_directions_stand_before_any_work(letter: str, size: int, asked: int) -> None:
    """At most five; what stands beyond them, and each work that has no room, is counted."""
    near, standing = _near(letter, asked), _said(letter * size, 7)

    found, kept = having_room(standing, near)
    assert kept is not None
    beside = [Beside([(letter * asked, "unverified")])] * len(kept.works)
    told = fitted(kept, [], beside, directing(found))

    assert list(told) == ["directions", "earlier"]
    assert len(json.dumps(told, ensure_ascii=False)) <= ROOM, "the one object that is handed over"
    handed = told["directions"]["standing"]
    assert [one["said"] for one in handed] == [letter * size] * len(handed)
    assert [one["id"] for one in handed] == [one.id[-8:] for one in standing[: len(handed)]]
    assert len(handed) == DIRECTIONS or letter == '"' or size == 160
    assert len(handed) >= 2 and told["directions"]["more"] == 7 - len(handed)
    assert kept.works == near.works[: len(kept.works)]
    assert told["earlier"].get("left_out", 0) >= 3 - len(kept.works)


@pytest.mark.proves("composition.the_persons_directions_take_the_openings_room_first")
def test_a_later_direction_never_takes_an_opening_past_its_room() -> None:
    """An opening asked again is handed its own directions and works, and how many directions came
    since; the works give way to what that adds, then the last of its directions."""
    grew = 0
    for size in range(1, 260, 7):
        works, standing = _near("x", 4000), _said("x" * size, DIRECTIONS)
        first, near = having_room(standing, works)

        found, kept = having_room(first.handed, near, beyond=1 + first.more)
        assert kept is not None and near is not None
        beside = [Beside()] * len(near.works)
        told = fitted(kept, [], beside[: len(kept.works)], directing(found))
        whole = fitted(near, [], beside, directing(first._replace(more=first.more + 1)))

        assert len(json.dumps(told, ensure_ascii=False)) <= ROOM
        assert found.handed == first.handed[: len(found.handed)] and found.handed
        assert found.more == len(standing) + 1 - len(found.handed)
        assert kept.works == near.works[: len(kept.works)]
        grew += len(json.dumps(whole, ensure_ascii=False)) > ROOM
    assert grew, "some of these openings would have grown past their room"


@pytest.mark.proves("composition.the_persons_directions_take_the_openings_room_first")
def test_with_no_direction_every_work_keeps_its_place() -> None:
    """And the answer says nothing of directions."""
    near = _near('"', 4000)
    found, kept = having_room([], near)

    assert directing(found) == {} and kept == near
