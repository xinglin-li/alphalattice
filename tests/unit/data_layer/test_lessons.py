"""How a lesson stands by what later works found of it, and what it says it is about."""

from __future__ import annotations

import json

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import experiences, lessons

TEST_SOURCE = "src/alphalattice/foundation/data_layer/lessons.py"


def _found(lesson: str, found: str, goal: str, later: str | None = None) -> tuple[str, str]:
    said = {"found": found, "by": {"kind": "goal", "id": goal}, "goal": goal}
    return lesson, json.dumps(said | ({} if later is None else {"lesson": later}))


@pytest.mark.proves("data_layer.a_lesson_stands_by_what_later_works_found")
@pytest.mark.parametrize(
    ("findings", "stands"),
    [
        pytest.param([], ("unverified", None, 0), id="nothing-found"),
        pytest.param([("holds", "g2")], ("verified", None, 1), id="borne-out"),
        pytest.param(
            [("holds", "g2"), ("holds", "g2")], ("verified", None, 1), id="one-work-twice"
        ),
        pytest.param([("fails", "g2")], ("broken", None, 0), id="broken"),
        pytest.param([("holds", "g2"), ("fails", "g3")], ("broken", None, 1), id="broken-later"),
        pytest.param([("fails", "g2"), ("holds", "g3")], ("verified", None, 1), id="holds-again"),
        pytest.param([("same", "g2", "later")], ("verified", None, 1), id="said-again"),
        pytest.param(
            [("same", "g2", "later"), ("apart", "g2", "later")],
            ("unverified", None, 0),
            id="apart-after-all",
        ),
        pytest.param(
            [("holds", "g3"), ("same", "g2", "later"), ("apart", "g2", "later")],
            ("verified", None, 1),
            id="apart-undoes-the-join-alone",
        ),
    ],
)
def test_a_lesson_stands_by_the_findings_of_later_works(findings, stands):
    """The latest finding that it fails breaks it; else one that it holds, or was said again, bears
    it out, each work counted once; apart undoes a join and nothing else."""
    known = {"first": (1, 1), "later": (2, 2)}

    found = lessons.standings([_found("first", *one) for one in findings], known)

    assert tuple(found["first"]) == stands


@pytest.mark.proves("data_layer.a_lesson_stands_by_what_later_works_found")
def test_a_lesson_said_again_reads_under_the_first_that_said_it():
    """Three lessons that say one thing are one: what is found of the last is found of all."""
    joins = [_found("a", "same", "g2", "b"), _found("b", "same", "g3", "c")]

    known = {"a": (1, 1), "b": (2, 2), "c": (3, 3)}

    stands = lessons.standings([*joins, _found("c", "fails", "g4")], known)

    assert stands["a"] == ("broken", None, 2)
    assert stands["b"] == stands["c"] == ("broken", "a", 2)
    assert lessons.standings([*joins, _found("b", "apart", "g3", "c")], known)["c"].under is None


@pytest.mark.proves("data_layer.a_lesson_stands_by_what_later_works_found")
def test_a_lesson_that_says_what_two_earlier_ones_said_makes_the_three_one():
    """They are read once, under the first known, however late it was taken over; apart undoes the
    one join it names and leaves the other."""
    joins = [_found("a", "same", "g3", "c"), _found("b", "same", "g3", "c")]
    known = {"a": (2, 9), "b": (1, 8), "c": (3, 3)}

    stands = lessons.standings(joins, known)
    parted = lessons.standings([*joins, _found("b", "apart", "g3", "c")], known)

    assert stands == {
        "b": ("verified", None, 1),
        "a": ("verified", "b", 1),
        "c": ("verified", "b", 1),
    }
    assert parted == {
        "b": ("unverified", None, 0),
        "a": ("verified", None, 1),
        "c": ("verified", "a", 1),
    }


@pytest.mark.proves("data_layer.a_lesson_says_what_it_is_about")
def test_what_a_lesson_is_about_is_named_one_way():
    """Each thing once, its name's spaces settled and a ticker in capitals; any number, none too."""
    named = [("instrument", "tpl"), ("instrument", "TPL "), ("filing", "8-K  report")]

    about = lessons.about([{"kind": kind, "name": name} for kind, name in named])

    assert about == (("instrument", "TPL"), ("filing", "8-K report"))
    assert lessons.about([]) == ()
    assert len(lessons.about([{"kind": "theme", "name": str(n)} for n in range(40)])) == 40


@pytest.mark.proves("data_layer.a_lesson_says_what_it_is_about")
@pytest.mark.parametrize(
    "named",
    [
        "TPL",
        ["TPL"],
        [{"kind": "instrument"}],
        [{"kind": "Big Theme", "name": "x"}],
        [{"kind": "theme", "name": " "}],
        [{"kind": "theme", "name": "x" * 121}],
    ],
    ids=["a-name", "names", "no-name", "two-words", "blank", "too-long"],
)
def test_a_thing_without_a_kind_and_a_name_is_refused(named):
    """A bare name, a kind of two words, and a blank or too long a name."""
    with pytest.raises(ValueError, match=r"kind|name|about"):
        lessons.about(named)


@pytest.mark.proves("data_layer.a_lesson_says_what_it_is_about")
def test_a_note_keeps_its_lessons_as_it_always_has():
    """What a lesson is about stands on the lesson, never in the note: its text is as before."""
    about = [{"kind": "theme", "name": "merger"}]
    said = [{"lesson": "Wait.", "about": about}, {"lesson": "See.", "facts": ["f"], "about": about}]

    note = json.loads(experiences.note_text("H", "M", "C", said))

    assert note["lessons"] == ["Wait.", {"lesson": "See.", "facts": ["f"]}]


@pytest.mark.proves("data_layer.a_lesson_says_what_it_is_about")
def test_each_lessons_things_are_read_by_its_place():
    """One that names nothing has nothing; a malformed one refuses the note by its field."""
    about = {"about": [{"kind": "theme", "name": "merger"}]}

    assert experiences.about(["Mind costs.", {"lesson": "Wait."} | about]) == [
        (),
        (("theme", "merger"),),
    ]
    with pytest.raises(experiences.NoteIncomplete) as refused:
        experiences.about([{"lesson": "Wait.", "about": "merger"}])
    assert refused.value.key == "lessons"


def _shelf(*said: tuple[str, str, int]) -> list[tuple[lessons.Standing, list[dict[str, object]]]]:
    """Lessons by name, each in a state and taught at a moment, 0 where nobody knows when."""
    return [
        (lessons.Standing(state), [{"event_id": name, "occurred_us": at, "seq": place}])
        for place, (name, state, at) in enumerate(said)
    ]


def _names(shown) -> list[object]:
    return [group[0]["event_id"] for _, group in shown]


@pytest.mark.proves("data_layer.a_shelf_of_lessons_has_one_order_and_whole_pages")
def test_lessons_stand_by_their_state_and_then_the_newest():
    """What was borne out leads, of two taught at once the later recorded, and an undated one ends
    its state; a state that is not asked for is left out."""
    shelf = _shelf(
        ("undated", "unverified", 0),
        ("old", "unverified", 5),
        ("broken", "broken", 9),
        ("new", "unverified", 7),
        ("beside", "unverified", 7),
        ("borne", "verified", 1),
    )

    assert _names(lessons._ordered(shelf, lessons.STATES[:2])) == [
        "borne",
        "beside",
        "new",
        "old",
        "undated",
    ]
    assert _names(lessons._ordered(shelf, ["broken"])) == ["broken"]


@pytest.mark.proves("data_layer.a_shelf_of_lessons_has_one_order_and_whole_pages")
@pytest.mark.parametrize(
    ("begin", "limit", "read", "last"),
    [
        pytest.param(None, 2, ["a", "b"], "b", id="the-first"),
        pytest.param("b", 2, ["c", "d"], None, id="the-last-exactly"),
        pytest.param("b", 1, ["c"], "c", id="one-between"),
        pytest.param(None, 4, ["a", "b", "c", "d"], None, id="all-in-one"),
        pytest.param("d", 2, [], None, id="after-the-last"),
    ],
)
def test_a_page_of_lessons_says_where_the_next_begins(begin, limit, read, last):
    """A page that ends the shelf, exactly or short, says that nothing follows."""
    shelf = _shelf(*((name, "unverified", 1) for name in "abcd"))

    page, end = lessons._paged(shelf, begin, limit)

    assert (_names(page), end) == (read, last)


@pytest.mark.proves("data_layer.a_shelf_of_lessons_has_one_order_and_whole_pages")
@pytest.mark.parametrize(
    "after",
    ["", "none", "9:", ":a", "-1:a", "\u0663:a"],
    ids=["empty", "a-word", "no-lesson", "no-place", "before-the-log", "another-script"],
)
def test_a_page_that_begins_at_no_place_is_refused(after):
    """A cursor is a place in the log and a lesson; anything else is refused by name."""
    with pytest.raises(DataError) as refused:
        lessons.place(after)
    assert refused.value.failure.code == "experience.lesson_cursor_invalid"


@pytest.mark.proves("data_layer.a_shelf_of_lessons_has_one_order_and_whole_pages")
def test_a_page_that_begins_at_a_lesson_not_on_the_shelf_is_refused():
    """One that has left the state asked for begins no page: the reader starts again."""
    with pytest.raises(DataError) as refused:
        lessons._paged(_shelf(("a", "unverified", 1)), "gone", 2)
    assert refused.value.failure.code == "experience.lesson_cursor_invalid"
