"""A lesson is recorded by itself, about anything; later works bear it out, break it or say it
again, and an opening shows it as it stands then."""

from __future__ import annotations

import json
import time
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import (
    create_data_root,
    experiences,
    history,
    lessons,
    reading,
    recall,
)
from alphalattice.foundation.data_layer.log import HostLog, uuid7

TEST_SOURCE = "src/alphalattice/foundation/data_layer/lessons.py"
AGENT = ("agent", "claude")
FIRST, AGAIN = "TPL's merger waits on a vote.", "The vote decides it."
MERGER = {
    "lesson": "TPL's merger waits on a vote.",
    "about": [{"kind": "instrument", "name": "tpl"}],
}


def _goal(log: HostLog, name: str, workspace: str = "w1", **more: object) -> None:
    """A goal that was opened and came to its end."""
    log.record("goal.set", ("goal", name), {"title": name} | more, workspace=workspace)
    ended = {"state": "done", "outcome": "ACHIEVED"}
    log.record("goal.closed", ("goal", name), ended, workspace=workspace)


def _teach(log: HostLog, goal: str, *said: object, workspace: str = "w1") -> list[str]:
    """A review of `goal` that says these lessons; their ids."""
    text = experiences.note_text("H", "M", "C", list(said))
    note = experiences.record_note(
        log,
        "goal",
        goal,
        "success",
        text,
        workspace=workspace,
        actor=AGENT,
        named=experiences.about(said),
    )
    return lessons.of_note(log, note)


def _find(log: HostLog, lesson: str, found: str, by: str, workspace: str = "w1") -> dict:
    kind, unit = by.split(":")
    return lessons.record_finding(
        log, lesson, found, (kind, unit), "Read again.", workspace=workspace, actor=AGENT
    )


@pytest.fixture
def log(tmp_path):
    """A log of workspace w1, whose goal g1 taught what the merger waits on."""
    create_data_root(tmp_path / "data")
    with HostLog.open(tmp_path / "data") as opened:
        opened.record("workspace.created", ("workspace", "w1"), {"name": "w1"})
        _goal(opened, "g1")
        yield opened


def _opening(log: HostLog, goal: str) -> tuple[list[tuple[str, str, int]], int, int]:
    shown, untested, broken = lessons.for_opening(log, goal, cutoff_us=None, limit=500)
    return [(one["text"], one["state"], one["borne_out"]) for one in shown], untested, broken


@pytest.mark.proves("data_layer.a_finding_rests_on_a_later_work_of_another_goal")
@pytest.mark.parametrize(
    ("lesson", "found", "by", "code"),
    [
        ("none", "holds", "goal:g2", "experience.lesson_unknown"),
        ("first", "proves", "goal:g2", "experience.finding_unknown"),
        ("first", "holds", "goal:g1", "experience.finding_by_its_author"),
        ("first", "holds", "goal:before", "experience.finding_not_later"),
        ("first", "holds", "goal:none", "experience.finding_work_unknown"),
        ("first", "holds", "goal:elsewhere", "experience.finding_work_unknown"),
        ("first", "holds", "lesson:none", "experience.finding_work_unknown"),
        ("first", "same", "goal:g2", "experience.finding_needs_lesson"),
        ("deleted", "holds", "goal:g2", "experience.lesson_unknown"),
        ("forgotten", "holds", "goal:g2", "experience.lesson_unknown"),
    ],
)
def test_a_finding_that_rests_on_nothing_later_is_refused(log, lesson, found, by, code):
    """An unknown lesson, a work that taught it, began before it or stands elsewhere, and a join
    without its later lesson are each refused by name and record nothing."""
    log.record("workspace.created", ("workspace", "w2"), {"name": "w2"})
    for name, workspace in (("before", "w1"), ("elsewhere", "w2")):
        _goal(log, name, workspace)
    ids = {"none": uuid7(), "first": _teach(log, "g1", MERGER)[0]}
    if lesson == "forgotten":
        (ids[lesson],) = _teach(log, "before", MERGER)
        ((note,),) = log.read("SELECT cause_seq FROM event WHERE event_id = ?", (ids[lesson],))
        log.record("record.forgotten", attrs={"seq": note}, workspace="w1")
    if lesson == "deleted":
        (ids[lesson],) = _teach(log, "elsewhere", MERGER, workspace="w2")
        gone = {"status": "deleted", "plan_hash": "p"}
        log.record("workspace.status_changed", ("workspace", "w2"), gone, workspace="w2")
    _goal(log, "g2")
    events = log.read("SELECT count(*) FROM event")

    with pytest.raises(DataError) as refused:
        _find(log, ids[lesson], found, by.replace("lesson:none", f"lesson:{uuid7()}"))

    assert refused.value.failure.code == code
    assert log.read("SELECT count(*) FROM event")[0][0] == events[0][0]


@pytest.mark.proves("data_layer.a_finding_rests_on_a_later_work_of_another_goal")
@pytest.mark.parametrize("ends", ["done", "dropped"])
def test_a_later_lesson_counts_from_the_end_of_the_work_that_taught_it(log, ends):
    """While the goal behind it is open a finding by its lesson waits for the goal's result, as one
    by the goal itself does; a dropped goal brings none, and a join set apart is undone."""
    (first,) = _teach(log, "g1", MERGER)
    log.record("goal.set", ("goal", "g2"), {"title": "g2"}, workspace="w1")
    (again,) = _teach(log, "g2", AGAIN)

    early = _find(log, first, "same", f"lesson:{again}")
    assert _find(log, first, "holds", "goal:g2")["waits_for"] == "result", "its note is no end"
    before = _shelf(log)
    log.record("goal.closed", ("goal", "g2"), {"state": ends}, workspace="w1")
    late = _find(log, first, "holds", f"lesson:{again}")

    counts = ends == "done"
    assert (early["state"], early["waits_for"]) == ("unverified", "result")
    assert before == [(AGAIN, "unverified", 1), (FIRST, "unverified", 1)]
    assert late["waits_for"] == (None if counts else "result")
    assert (late["state"], late["borne_out"]) == (("verified", 1) if counts else ("unverified", 0))
    assert _shelf(log) == ([(FIRST, "verified", 2)] if counts else before)
    apart = _find(log, first, "apart", f"lesson:{again}")
    assert (apart["under"], len(_shelf(log))) == (None, 2)


@pytest.mark.proves("data_layer.an_opening_relies_on_what_was_borne_out")
def test_an_opening_shows_what_was_borne_out_and_one_lesson_to_test(log):
    """Verified lessons come first, the goal's own and then the most often borne out; one unverified
    follows, and the rest and the broken are counted. Another goal's shows where it is about the
    same; a lesson about nothing the goal knows does not."""
    own, _, wrong = _teach(log, "g1", MERGER, "Mind costs.", "Buy every dip.")
    _goal(log, "g2")
    theirs, _ = _teach(log, "g2", MERGER | {"lesson": "Its water sales grow."}, "Unrelated.")
    for goal in ("g3", "g4"):
        _goal(log, goal)
        _find(log, theirs, "holds", f"goal:{goal}")
    _find(log, own, "holds", "goal:g3")
    _find(log, wrong, "fails", "goal:g3")
    _teach(log, "g3", MERGER | {"lesson": "It pays a dividend."})

    shown, left, broken = _opening(log, "g1")

    assert shown == [
        (FIRST, "verified", 1),
        ("Its water sales grow.", "verified", 2),
        ("Mind costs.", "unverified", 0),
    ]
    assert (left, broken) == (1, 1), "the dividend is about the same and waits"
    assert lessons.for_opening(log, "g1", cutoff_us=1, limit=500) == ([], 0, 0)
    ((before,),) = log.read("SELECT max(recorded_us) FROM event")
    log.clock = lambda: before + 2_000_000  # what follows is recorded two seconds later
    corrected = lessons.set_about(log, theirs, (("theme", "water"),), workspace="w1", actor=AGENT)
    assert corrected["about"] == [{"kind": "theme", "name": "water"}]
    assert "Its water sales grow." not in [text for text, _, _ in _opening(log, "g1")[0]]
    then = lessons.for_opening(log, "g1", cutoff_us=before, limit=500)
    assert [one["text"] for one in then[0]] == [one[0] for one in shown], "as it was known then"
    tpl = {"kind": "instrument", "name": "TPL"}
    assert [one["about"] for one in then[0]] == [[tpl], [tpl], []], "and about what it was then"


@pytest.mark.proves("data_layer.a_join_undone_brings_nothing_along")
def test_a_lesson_set_apart_again_is_shown_to_the_goals_it_is_near_alone(log):
    """While two are joined, a goal near either reads the first of them; once they are set apart, a
    goal near one no longer reads the other, and a brief of before still does."""
    (merger,) = _teach(log, "g1", MERGER)
    _goal(log, "g2")
    (vote,) = _teach(log, "g2", {"lesson": AGAIN, "about": [{"kind": "theme", "name": "votes"}]})
    _find(log, merger, "same", f"lesson:{vote}")
    ((joined,),) = log.read("SELECT max(recorded_us) FROM event")
    log.clock = lambda: joined + 2_000_000  # what follows is recorded two seconds later
    assert _opening(log, "g2") == ([(FIRST, "verified", 1)], 0, 0)

    _find(log, merger, "apart", f"lesson:{vote}")

    assert _opening(log, "g1") == ([(FIRST, "unverified", 0)], 0, 0)
    assert _opening(log, "g2") == ([(AGAIN, "unverified", 0)], 0, 0)
    ((then,), _, _) = lessons.for_opening(log, "g2", cutoff_us=joined, limit=500)
    assert (then["text"], then["about"]) == (FIRST, [{"kind": "instrument", "name": "TPL"}])


@pytest.mark.proves("data_layer.a_saved_notes_lessons_are_taken_over_once")
def test_the_lessons_of_saved_notes_are_taken_over_once_and_go_with_their_note(log, tmp_path):
    """A note saved as sentences alone gives each of them an event once, known since the note, and
    cites all it cited; a forgotten note and a deleted workspace's give none, and one forgotten
    later takes its lessons' words with it, never those of one that said the same."""
    log.record("workspace.created", ("workspace", "w2"), {"name": "w2"})
    many = [f"fact-{n:04}" * 4 for n in range(200)]  # more than an event's attributes hold
    notes = []
    for goal, workspace, sentences in (
        ("g1", "w1", ["Mind costs.", {"lesson": "Wait.", "facts": many}]),
        ("g2", "w1", ["Gone."]),
        ("g3", "w1", []),
        ("gone", "w2", ["Of a workspace since deleted."]),
    ):
        if goal != "g1":
            _goal(log, goal, workspace)
        said = {"hypothesis": "H", "method": "M", "conclusion": "C", "lessons": sentences}
        notes.append(
            log.record(
                "review.completed",
                ("goal", goal),
                {"verdict": "success"},
                text=json.dumps(said),
                workspace=workspace,
                actor=AGENT,
            )
        )
    log.record("lesson.recorded", ("goal", "gone"), text="Kept there too.", workspace="w2")
    log.record("record.forgotten", attrs={"seq": notes[1]}, workspace="w1")
    gone = {"status": "deleted", "plan_hash": "p"}
    log.record("workspace.status_changed", ("workspace", "w2"), gone, workspace="w2")
    _goal(log, "g4")
    ((saved,),) = log.read("SELECT max(recorded_us) FROM event")

    events = log.read("SELECT count(*) FROM event")[0][0]
    before = lessons.for_opening(log, "g1", cutoff_us=None, limit=500)
    assert log.read("SELECT count(*) FROM event")[0][0] == events, "an opening writes nothing"
    assert [(one["text"], one["lesson_id"]) for one in before[0]] == [("Wait.", None)]

    assert [lessons.take_over(log), lessons.take_over(log)] == [2, 0]

    after = lessons.for_opening(log, "g1", cutoff_us=None, limit=500)
    assert after[0][0]["lesson_id"] is not None
    assert ([one | {"lesson_id": None} for one in after[0]], *after[1:]) == before, "all the same"

    rows = log.read(
        "SELECT attrs, actor_id, cause_seq FROM event WHERE type = 'lesson.recorded'"
        " AND workspace_id = 'w1' ORDER BY seq"
    )
    assert [
        (json.loads(a)["place"], json.loads(a).get("facts"), who, cause) for a, who, cause in rows
    ] == [(0, [], "claude", notes[0]), (1, None, "claude", notes[0])]
    ((note,),) = log.read("SELECT text FROM event_text WHERE seq = ?", (notes[0],))
    assert json.loads(note)["lessons"][1]["facts"] == many, "what an event cannot hold is there"
    then = lessons.for_opening(log, "g1", cutoff_us=saved, limit=500)
    assert ([one["text"] for one in then[0]], then[1]) == (["Wait."], 1), "before the take-over too"
    log.flush()
    with closing(reading.reading_session(tmp_path / "data")) as session:
        for view in ("note_index", "goal_note"):
            read = session.execute(f"SELECT text FROM {view} ORDER BY text").fetchall()
            assert read == [("Mind costs.",), ("Wait.",)], f"{view} reads a deleted workspace"
    (first, _) = lessons.of_note(log, notes[0])
    assert _find(log, first, "holds", "goal:g4")["state"] == "verified", "it is as old as its note"
    (again,) = _teach(log, "g4", AGAIN)
    _find(log, first, "same", f"lesson:{again}")
    assert _opening(log, "g4")[0] == [("Mind costs.", "verified", 1)], "the two are shown once"
    log.record("record.forgotten", attrs={"seq": notes[0]}, workspace="w1")
    assert _opening(log, "g1") == ([], 0, 0)
    assert _opening(log, "g4")[0] == [(AGAIN, "verified", 1)], "the later has its own words"


@pytest.mark.proves("data_layer.a_lesson_goes_from_its_record_to_the_opening")
def test_a_lesson_is_recorded_weighed_and_opened_by_its_commands(tmp_path, monkeypatch):
    """The record's answer names at most three earlier lessons and asks which word fits; one command
    records it, and the next brief shows the lesson as it stands then. A word from a work not ended,
    or from a session that is none of its own, changes nothing."""
    from alphalattice.control.product_host.composition import experience_read
    from alphalattice.interface.local_application.answers import (
        ExperienceAboutAnswer,
        ExperienceBriefAnswer,
        ExperienceRecordAnswer,
        ExperienceWeighAnswer,
    )

    folder = tmp_path / "ws"
    folder.mkdir()

    both = {"about": [*MERGER["about"], {"kind": "filing", "name": "8-K"}]}

    def record(goal: str, *said: dict) -> ExperienceRecordAnswer:
        history.record("goal.set", ("goal", goal), {"title": goal})
        note = {"hypothesis": "H", "method": "M", "conclusion": "C"}
        note["lessons"] = list(said)
        review = SimpleNamespace(
            review_subject=f"goal:{goal}", review_verdict="success", review_note=note
        )
        return ExperienceRecordAnswer.model_validate(experience_read.record_experience(review, "A"))

    def weigh(own: bool = True, **asked: str) -> dict:
        return experience_read.weigh_lesson(SimpleNamespace(**asked), "A", lambda _goal: own)

    def correct(lesson: str, about: list[dict]) -> ExperienceAboutAnswer:
        asked = SimpleNamespace(lesson_id=lesson, lesson_about=about)
        return ExperienceAboutAnswer.model_validate(experience_read.correct_lesson(asked, "A"))

    def brief(goal: str) -> dict:
        ask = SimpleNamespace(goal_id=goal, experience_budget=None, experience_known_at=None)
        said = ExperienceBriefAnswer.model_validate(experience_read.read_experience_brief(ask))
        return {part["part"]: part["items"] for part in said.parts}

    monkeypatch.setenv(history.DATA_ROOT_ENV, str(tmp_path / "data"))
    monkeypatch.setenv("ALPHALATTICE_MODEL_STORE", str(tmp_path / "models"))
    history.open_history("w1", "one", folder, tmp_path / "data")
    try:
        said = [MERGER | {"lesson": f"{n} was said."} for n in range(4)]
        ask = SimpleNamespace(experience_query=FIRST, experience_workspace=None)
        ask.experience_known_at = ask.experience_limit = None
        with monkeypatch.context() as patch:  # a pack that cannot be read is not reached
            patch.setattr(recall, "recall", Mock(side_effect=AssertionError("a search began")))
            untried = experience_read.recall_experience(ask)
            ask.experience_query = " "
            blank = experience_read.recall_experience(ask)
            ask.experience_query = FIRST
        first = record("g1", MERGER | both, *said)
        second = record("g2", MERGER | both | {"lesson": AGAIN}, "The sun rose.")
        one, unlike = second.lessons
        near = one["earlier"][0]
        word = {"lesson_id": near["lesson_id"], "lesson_by": f"lesson:{one['lesson_id']}"}
        wrong = correct(one["lesson_id"], [{"kind": "instrument", "name": "WES"}])
        right = correct(one["lesson_id"], both["about"])
        history.record("goal.closed", ("goal", "g2"), {"state": "done", "outcome": "ACHIEVED"})
        joined = weigh(**word, lesson_found="same", lesson_why="Both wait on it.")
        history.record("goal.set", ("goal", "g3"), {"title": "g3"})
        relied = brief("g2")
        recalled = history.recall_experiences(
            query=FIRST, workspace="w1", cutoff_us=time.time_ns() // 1_000, limit=5
        )
        fails = {"lesson_id": near["lesson_id"], "lesson_by": "goal:g3", "lesson_why": "No vote."}
        early = weigh(**fails, lesson_found="fails")
        foreign = weigh(False, **fails, lesson_found="fails")
        between = brief("g2")
        history.record("goal.closed", ("goal", "g3"), {"state": "done", "outcome": "ACHIEVED"})
        after = brief("g2")
        elsewhere = weigh(False, **fails, lesson_found="holds")
        ask.experience_known_at = "2020-01-01T00:00:00+00:00"
        before = experience_read.recall_experience(ask)
    finally:
        history.close_history()
    assert (untried["hits"], untried["vector_half"]) == ([], None), "no model is asked for"
    assert blank["failure_code"] == "experience.recall_query_invalid"
    assert before["detail"] == untried["detail"], "as known then"
    assert str(untried["detail"]).startswith("Nothing that was tried is kept here")
    assert first.detail is None and "experience weigh" in str(second.detail)
    assert (near["lesson"], near["state"]) == (FIRST, "unverified")
    assert [e["lesson"] for e in one["earlier"][1:]] == ["3 was said.", "2 was said."]
    assert unlike["earlier"] == [], "nothing is joined that is about nothing the same"
    assert (wrong.about, wrong.earlier) == ([{"kind": "instrument", "name": "WES"}], [])
    assert (right.earlier, right.detail) == (one["earlier"], second.detail), "corrected back"
    stands = ExperienceWeighAnswer.model_validate(joined)
    assert (stands.state, stands.borne_out) == ("verified", 1)
    assert [(e["text"], e["state"]) for e in relied["lessons"]] == [
        (FIRST, "verified"),
        ("The sun rose.", "unverified"),
    ]
    assert all(one["lessons"] == [] for one in relied["experiences"]), "each is shown once"
    assert (early["state"], early["counted"]) == ("verified", False) and "ended" in early["detail"]
    assert "session" in foreign["detail"] and between["lessons"] == relied["lessons"]
    assert len(after["lessons"]) == 1, "it counts once its work has ended, with nothing said again"
    assert (elsewhere["state"], elsewhere["counted"]) == ("broken", False)
    assert recalled is not None
    told = [one for hit in recalled["hits"] for one in hit["lessons"]]
    about = [{"kind": "instrument", "name": "TPL"}, {"kind": "filing", "name": "8-K"}]
    assert {"lesson": FIRST, "state": "verified", "about": about} in told, "with its subject"
    assert {"lesson": "The sun rose.", "state": "unverified", "about": []} in told


def _shelf(log: HostLog, **asked: object) -> list[tuple[str, str, int]]:
    page, _ = lessons.learned(log, "w1", **asked)
    return [(row["said"], row["state"], row["same"]) for row in page.rows]


@pytest.mark.proves("data_layer.a_person_reads_what_was_learned_and_how_it_stands")
def test_every_lesson_stands_once_with_its_state_and_what_came_of_it(log):
    """Borne out first, then the newest; the broken wait behind their state, the joined are one row
    until they are set apart. An agent's own lesson, one of a work no person reads or about a
    command, is in no row and no number, and neither is what such a work found of another."""
    nothing, none = lessons.learned(log, "w1")
    assert nothing[1:] == (dict.fromkeys((*lessons.STATES, "lessons"), 0), [], [], [], None)
    assert none is None
    merger, dip = _teach(log, "g1", MERGER, "Buy every dip.")
    _goal(log, "g2", handed=["g1"])
    (again,) = _teach(log, "g2", AGAIN)
    _find(log, merger, "same", f"lesson:{again}")
    _find(log, dip, "fails", "goal:g2")
    _goal(log, "g3", handed=["g1"])
    _teach(log, "g3", "Mind costs.")
    _find(log, merger, "holds", "goal:g3")
    _goal(log, "g4")
    field = {"lesson": "Write a field as a list.", "about": [{"kind": "command", "name": "judge"}]}
    water, asks = _teach(log, "g4", "Its water sales grow.", field)
    _find(log, merger, "same", f"lesson:{asks}")
    _goal(log, "g5")
    (unread,) = _teach(log, "g5", "Its sales of water grow.")
    _find(log, water, "same", f"lesson:{unread}")

    def seen(work: str) -> bool:
        return work not in {"g3", "g5"}

    page, one = lessons.learned(log, "w1", seen=seen, opened=again)

    assert _shelf(log, seen=seen) == [
        (FIRST, "verified", 2),
        ("Its water sales grow.", "unverified", 1),
    ]
    assert _shelf(log, states=["broken"]) == [("Buy every dip.", "broken", 1)]
    assert lessons.for_a_person(log, [FIRST, field["lesson"]]) == [FIRST]
    assert page.counts == {"verified": 1, "unverified": 1, "broken": 1, "lessons": 3}
    assert (page.works, page.handed) == (["g4", "g2", "g1"], ["g2"])
    assert (one["said"], one["work"], one["same"], one["borne_out"]) == (FIRST, "g1", 2, 1)
    assert [(x["found"], x["work"], x["lesson"]) for x in one["found"]] == [("same", "g2", AGAIN)]
    assert [x["work"] for x in one["handed"]] == ["g2"]

    _find(log, merger, "apart", f"lesson:{again}")
    now = _shelf(log, seen=seen)
    assert (FIRST, "unverified", 1) in now and (AGAIN, "unverified", 1) in now
    assert lessons.learned(log, "w1", seen=seen, opened=again, until=page.until) == (page, one)


@pytest.mark.proves("data_layer.a_person_reads_what_was_learned_and_how_it_stands")
def test_a_page_of_lessons_goes_on_where_it_ended_though_new_ones_came(log):
    """The next page is of the log as the first one read it, and a lesson nobody taught is refused
    by name."""
    _teach(log, "g1", *(f"Lesson {n}." for n in range(5)))
    first, _ = lessons.learned(log, "w1", limit=2)
    _goal(log, "g2")
    _teach(log, "g2", "A newer one.")
    until, begin = lessons.place(first.after)
    second, _ = lessons.learned(log, "w1", limit=2, until=until, begin=begin)
    until, begin = lessons.place(second.after)
    last, _ = lessons.learned(log, "w1", limit=2, until=until, begin=begin)

    read = [row["said"] for page in (first, second, last) for row in page.rows]
    assert read == [f"Lesson {n}." for n in (4, 3, 2, 1, 0)]
    assert (second.counts["lessons"], last.after) == (5, None)
    with pytest.raises(DataError) as refused:
        lessons.learned(log, "w1", opened="none")
    assert refused.value.failure.code == "experience.lesson_unknown"
