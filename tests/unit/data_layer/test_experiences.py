"""A note's one text form, and the one markdown body the Host renders of it."""

from __future__ import annotations

import json

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer.experiences import note_text, render
from alphalattice.foundation.data_layer.knowledge import Chunk, RetrievedHit, SearchHit
from alphalattice.foundation.data_layer.recall import ACROSS, CLEAR, UNLIKE, nearest, ordered

TEST_SOURCE = "src/alphalattice/foundation/data_layer/experiences.py"
TEXT = note_text("Momentum pays", "12-1 momentum", "It paid, thinly", ["Mind costs"])
RUN = {"gen_ai.usage.input_tokens": 1200, "gen_ai.usage.output_tokens": 300, "cost_usd": 0.25}
NOTE = {
    "subject_kind": "trial",
    "subject_id": "t1",
    "workspace_id": "w1",
    "goal_id": "g1",
    "task_id": "k1",
    "occurred_us": 1_794_700_000_000_000,
    "actor_kind": "agent",
    "actor_id": "claude",
    "attrs": json.dumps({"verdict": "success", "seconds": 42.5} | RUN),
}


@pytest.mark.proves("data_layer.a_note_says_each_part")
@pytest.mark.parametrize(
    ("hypothesis", "method", "conclusion", "lessons", "refused"),
    [
        pytest.param("Momentum pays", "12-1", "It paid", [], False, id="no-lessons"),
        pytest.param("Momentum pays", "12-1", "It paid", ["Mind costs"], False, id="a-lesson"),
        pytest.param("", "12-1", "It paid", [], True, id="no-hypothesis"),
        pytest.param("Momentum pays", "  ", "It paid", [], True, id="blank-method"),
        pytest.param("Momentum pays", "12-1", None, [], True, id="no-conclusion"),
        pytest.param(
            "Momentum pays", "12-1", "It paid", ["Mind costs", " "], True, id="blank-lesson"
        ),
        pytest.param(
            "Momentum pays", "12-1", "It paid", "Mind costs", True, id="lessons-not-a-list"
        ),
        pytest.param(
            "Momentum pays",
            "12-1",
            "It paid",
            [{"lesson": "x", "facts": ["e1"]}],
            False,
            id="cited",
        ),
        pytest.param(
            "Momentum pays", "12-1", "It paid", [{"lesson": "x", "facts": []}], True, id="no-fact"
        ),
    ],
)
def test_a_note_says_its_hypothesis_method_and_conclusion(
    hypothesis, method, conclusion, lessons, refused
):
    """A note's text holds each part it was given, a lesson as a sentence or a sentence with the
    facts it cites; one missing a part, with a blank lesson or a citation naming no fact is refused
    by name, never stored as a review that says nothing."""
    if refused:
        with pytest.raises(DataError) as error:
            note_text(hypothesis, method, conclusion, lessons)
        assert error.value.failure.code == "experience.note_incomplete"
        return
    written = json.loads(note_text(hypothesis, method, conclusion, lessons))
    assert written == {
        "hypothesis": hypothesis,
        "method": method,
        "conclusion": conclusion,
        "lessons": lessons,
    }


@pytest.mark.proves("data_layer.a_note_renders_the_same_bytes")
def test_the_same_note_renders_the_same_bytes():
    """A body is a function of its note alone: rendered twice it is the same bytes (so its BLAKE3
    name is), and a different note renders a different body."""
    written = json.loads(TEXT)
    assert render(NOTE, written) == render(dict(NOTE), json.loads(TEXT))
    other = note_text("Momentum pays", "12-1 momentum", "It did not pay", ["Mind costs"])
    assert render(NOTE, json.loads(other)) != render(NOTE, written)
    assert render(NOTE | {"actor_id": "codex"}, written) != render(NOTE, written)


@pytest.mark.proves("data_layer.an_experience_body_shows_its_run")
@pytest.mark.parametrize(
    ("lessons", "read"),
    [
        pytest.param([], ["None recorded."], id="no-lessons"),
        pytest.param(
            [{"lesson": "Costs ate it", "facts": ["a1", "e1"]}, "Mind costs"],
            [
                "- Costs ate it",
                "  - Fact: artifact a1, Does momentum pay?, 1970-01-01T00:00:00+00:00",
                "  - Fact: event e1, goal.set, 1970-01-01T00:00:01+00:00",
                "- Mind costs (uncited)",
            ],
            id="cited-and-uncited",
        ),
    ],
)
def test_a_body_shows_its_run_its_place_and_its_lessons(lessons, read):
    """A body names its scope, verdict and run (seconds, tokens and cost) beside the note, each
    measure's place in its spread (said so when there is none yet), and each lesson beside the
    facts it cites (its kind, id, type or meaning, and time) or marked uncited, or none."""
    place = [{"metric": "ic", "version": 1, "z": 1.5, "n": 9}]
    place.append({"metric": "sharpe", "version": 2, "z": None, "n": 1})
    attrs = json.loads(NOTE["attrs"]) | {"place": place}
    plain = json.loads(note_text("Momentum pays", "12-1 momentum", "It paid, thinly", lessons))
    facts = {"a1": ("artifact", "Does momentum pay?", 0), "e1": ("event", "goal.set", 1_000_000)}
    body = render(NOTE | {"goal_id": None, "attrs": json.dumps(attrs)}, plain, facts).decode()
    for line in (
        "# Experience of trial t1",
        "- Verdict: success",
        "- Goal: none",
        "- Task: k1",
        "- Reviewed by: agent claude",
        "- Run: 42.5 s, 1200 tokens in, 300 out, 0.25 USD",
        "- Place: ic v1, z 1.5 among 9 trials",
        "- Place: sharpe v2, no spread yet among 1 trials",
        "## Conclusion\n\nIt paid, thinly",
    ):
        assert line in body
    assert body.split("## Lessons\n\n")[1].splitlines() == read


HOUR = 3_600_000_000


def _hit(source: str, rowid: int, score: float = 0.5) -> RetrievedHit:
    chunk = Chunk(f"c{rowid}", 0, 4, "d")
    return RetrievedHit(SearchHit(source, "1", 0, chunk, score, rowid), "text")


def _order(known: dict, verdicts: dict, stale: dict | None = None) -> list[str]:
    """Each source once, as `ordered` ranks equally relevant hits (row order: a first)."""
    hits = [_hit(source, rowid) for rowid, source in enumerate(known)]
    trials = dict.fromkeys(known, ("t",))
    marks = {source: (stale or {}).get(source, ()) for source in known}
    same = dict.fromkeys(known, False)
    settled = {"likenesses": None, "across": same, "cutoff_us": 100 * HOUR, "limit": 5}
    found = ordered(hits, known, verdicts, trials, marks, **settled)
    return [one.hit.hit.source_id for one in found]


def _alike(stale: tuple[str, ...] = (), **reviews: tuple[float, bool]):
    """Reviews by likeness and whether in another language, each less alike one a day newer; those
    of `stale` cite a fact that no longer stands."""
    names = sorted(reviews, key=lambda name: -reviews[name][0])
    return ordered(
        [_hit(source, rowid) for rowid, source in enumerate(names)],
        {source: rowid * 24 * HOUR for rowid, source in enumerate(names)},
        dict.fromkeys(names, "failure"),
        dict.fromkeys(names, ("t",)),
        {name: ({"fact": "gone"},) if name in stale else () for name in names},
        likenesses={name: reviews[name][0] for name in names},
        across={name: reviews[name][1] for name in names},
        cutoff_us=100 * HOUR,
        limit=5,
    )


@pytest.mark.proves("data_layer.recall_orders_by_relevance_recency_and_importance")
def test_a_review_more_alike_stands_before_a_newer_one():
    """Age settles only between equals; one in another language is lifted by what its likeness
    lacks, and by no more."""
    found = _alike(old=(0.6, False), new=(0.59, False))
    assert [one.hit.hit.source_id for one in found] == ["old", "new"]
    found = _alike(own=(0.3, False), other=(0.3 - ACROSS / 2, True), far=(0.0, True))
    assert [one.hit.hit.source_id for one in found] == ["other", "own", "far"]


@pytest.mark.proves("data_layer.recall_says_how_alike")
@pytest.mark.parametrize(
    ("reviews", "grade"),
    [
        pytest.param({"a": (CLEAR, False), "b": (0.1, True)}, "CLEAR", id="one-is-clearly"),
        pytest.param({"a": (UNLIKE, False), "b": (0.1, False)}, "UNCLEAR", id="one-perhaps"),
        pytest.param({"a": (UNLIKE - 0.01, False)}, "UNLIKE", id="none"),
        pytest.param({}, "UNLIKE", id="no-review-at-all"),
        pytest.param(
            {"a": (0.3, False), "b": (0.9, True)}, "ACROSS_LANGUAGES", id="another-language"
        ),
    ],
)
def test_a_recall_says_how_alike_its_nearest_is(reviews, grade):
    """Clearly so by one in the question's own language alone; another language cannot be told."""
    found = _alike(**reviews)
    assert nearest(found) == grade
    assert all((one.alike == "ACROSS_LANGUAGES") == one.across for one in found)


@pytest.mark.proves("data_layer.recall_says_how_alike")
def test_a_review_that_no_longer_stands_hides_no_missing_one():
    """The answer speaks of what still stands: one clearly alike that does not, and one unlike that
    does, are none like it."""
    found = _alike(stale=("gone",), gone=(0.9, False), stands=(0.1, False))
    assert {one.alike for one in found} == {"CLEAR", "UNLIKE"} and nearest(found) == "UNLIKE"
    assert nearest(_alike(stale=("gone",), gone=(0.9, False))) == "UNLIKE"


@pytest.mark.proves("data_layer.recall_orders_by_relevance_recency_and_importance")
def test_importance_and_recency_reorder_equally_relevant_experiences():
    """At equal relevance a failure ranks above a success and the newer above the older, against
    the fused order's tie by row."""
    same = {"a": 50 * HOUR, "b": 50 * HOUR}
    assert _order(same, {"a": "success", "b": "failure"}) == ["b", "a"]
    assert _order({"a": 10 * HOUR, "b": 90 * HOUR}, dict.fromkeys("ab", "success")) == ["b", "a"]


@pytest.mark.proves("data_layer.recall_orders_by_relevance_recency_and_importance")
def test_a_stale_experience_ranks_after_every_current_one():
    """An experience with a stale mark comes after every current one, however it scores."""
    known, verdicts = {"a": 99 * HOUR, "b": 0}, {"a": "failure", "b": "inconclusive"}
    stale = {"a": ({"fact": "f", "mark": "fact_collected", "lesson": "L"},)}
    assert _order(known, verdicts, stale) == ["b", "a"]
