"""Each finished work's number on the log, and the page of them a person and an agent read."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest

from alphalattice.foundation.data_layer import experiences
from alphalattice.foundation.data_layer import history_file_tries as tries
from alphalattice.foundation.data_layer.history_entries import (
    done,
    entries,
    idea_of,
    title_of,
    tried_for,
)
from alphalattice.foundation.data_layer.log import HostLog, uuid7
from tests.integration.data_layer.test_experiences import REQUESTED
from tests.integration.data_layer.test_history_file_research import judged
from tests.integration.data_layer.test_history_file_results import AGENT
from tests.integration.data_layer.test_history_file_results import log as log

TEST_SOURCE = "src/alphalattice/foundation/data_layer/history_entries.py"

DAY = "portfolio_public_watermark_advancement"
FIRST, SECOND = (f"00000000-0000-7000-8000-00000000000{end}" for end in "12")


def goal(log: HostLog, goal_id: str, title: str, workspace: str = "w1") -> str:
    """A goal opened under this title."""
    asks = f"Is {title} so?"
    log.record("goal.set", ("goal", goal_id), {"title": title}, text=asks, workspace=workspace)
    return goal_id


def task(log: HostLog, kind: str, **parent: str) -> str:
    """A Task of this kind, asked for in the workspace or under the parent named."""
    asked = {name: value for name, value in REQUESTED.items() if name != "goal_id"}
    named, task_id = asked | {"type": kind} | parent, uuid7()
    log.record("task.requested", ("task", task_id), named, text="{}", version=2, workspace="w1")
    return task_id


def saved(
    log: HostLog, task_id: str, record: dict[str, object], lifecycle: str = "RUNNING"
) -> None:
    """The Task's record as Task Control saves it, now that it runs or has come so far."""
    moved = {"lifecycle": lifecycle, "updated_at": REQUESTED["admitted_at"]}
    log.record("task.saved", ("task", task_id), moved, text=json.dumps(record), workspace="w1")


@pytest.fixture
def worked(log: HostLog) -> Iterator[tuple[HostLog, dict[str, str]]]:
    """A workspace that did one of each kind, and work that is no entry of its own."""
    held = {"first": goal(log, FIRST, "Calm")}
    held["tried"] = judged(log, "calm", FIRST)
    held["day"] = task(log, DAY)
    task(log, DAY, goal_id=FIRST)
    task(log, DAY, parent_task_id=held["day"])
    task(log, "research_experiment")
    held["loose"] = judged(log, "loose", None)
    held["second"] = goal(log, SECOND, "Fast")
    plan = {"plan": {"program": {"kind": "factor.screening-development"}}}
    study = task(log, "research_experiment", goal_id=SECOND)
    saved(log, study, {"input": {"payload": plan}})
    yield log, held


@pytest.mark.proves("data_layer.a_finished_work_is_one_entry")
def test_only_a_work_of_its_own_is_an_entry(worked: tuple[HostLog, dict[str, str]]) -> None:
    """A goal, a day under nothing and a file judged for no goal each stand once; a step of one, or
    a file a research takes up later, makes no other, found by its id or the id's end. Each result
    names every work it stands in; what was dropped, runs or is of no such kind came to nothing."""
    log, held = worked
    known = {held[name] for name in ("first", "second", "day", "loose")}
    tries.join(log, "w1", held["loose"], SECOND, actor=AGENT)
    book_day = task(log, "portfolio_decision_update")

    found = [one.subject for one in entries(log).entries]

    assert (len(found), set(found)) == (5, known | {book_day})  # a saved book's own day too
    for work in (book_day, book_day[-8:]):
        assert [one.subject for one in entries(log, work=work).entries] == [book_day]
    assert entries(log, work=held["tried"]).entries == ()  # a goal's own try

    ends = {"calm": "done", "gone": "dropped", "open": None}
    goals = {name: goal(log, uuid7(), name) for name in ends}
    for name, state in ends.items():
        if state is not None:
            log.record("goal.closed", ("goal", goals[name]), {"state": state}, workspace="w1")
    tries.join(log, "w1", held["loose"], goals["calm"], actor=AGENT)
    studies = {}
    for kind in ("factor.screening", "alpha.model", "portfolio.policy", "risk.surface"):
        studies[kind] = task(log, "research_experiment", goal_id=goals["open"])
        plan = {"input": {"payload": {"plan": {"program": {"kind": kind}}}}}
        for lifecycle in ("RUNNING", "SUCCEEDED"):
            saved(log, studies[kind], plan, lifecycle)
    for lifecycle in ("RUNNING", "SUCCEEDED"):
        saved(log, held["day"], {}, lifecycle)

    found = {(one.kind, one.own, one.work) for one in done(log, "w1")}

    assert found == {
        ("research", goals["calm"], goals["calm"]),
        ("backtest", held["tried"], FIRST),
        ("backtest", held["loose"], held["loose"]),
        ("backtest", held["loose"], SECOND),
        ("backtest", held["loose"], goals["calm"]),
        ("factor", studies["factor.screening"], goals["open"]),
        ("model", studies["alpha.model"], goals["open"]),
        ("backtest", studies["portfolio.policy"], goals["open"]),
        ("day", held["day"], held["day"]),
    }
    assert done(log, "w2") == ()
    # one try is asked by its id: its goal, or itself where it was entered for none
    assert tried_for(log, "w1", held["tried"]) == (held["first"], "calm")
    assert tried_for(log, "w1", held["loose"]) == (held["loose"], "loose")
    assert tried_for(log, "w2", held["tried"]) is None


@pytest.mark.proves("data_layer.a_page_of_entries_is_one_read")
def test_a_page_holds_what_the_log_says_of_each(worked: tuple[HostLog, dict[str, str]]) -> None:
    """The last moved stands first; a review moves its goal and brings its words, and a file shows
    what its word is worked out from. A page that is only counted is the same without the words."""
    log, held = worked
    ended = {"state": "done", "outcome": "ACHIEVED"}
    log.record("goal.closed", ("goal", FIRST), ended, text="Calm it is.", workspace="w1")
    note = experiences.note_text("Calm pays", "Two files", "It did not", ["Costs ate it"])
    experiences.record_note(log, "goal", FIRST, "failure", note, workspace="w1", actor=AGENT)
    experiences.render_pending(log, Path(log.read("PRAGMA database_list")[0][2]).parent)

    page = entries(log, workspace="w1")

    assert [one.subject for one in page.entries] == [
        held[name] for name in ("first", "second", "loose", "day")
    ]
    assert (page.total, page.files_now) == (4, 2)
    assert [one.kind for one in page.entries] == ["day", "factor", "backtest", "day"]
    assert page.counts == {"research": 0, "backtest": 1, "factor": 1, "day": 2}
    first, second, loose, day = page.entries
    assert (first.title, first.asked) == ("Calm", "Is Calm so?")
    assert first.note is not None and first.note["lessons"] == ["Costs ate it"]
    assert [(one.trial, one.sessions) for one in first.tries] == [(held["tried"], 504)]
    assert (second.note, second.tries, second.state) == (None, (), None)
    assert (loose.source, loose.title, loose.state) == ("file", "loose", "completed")
    assert [(one.lead, one.error) for one in loose.tries] == [(0.031, 0.012)]
    assert loose.ended_us is not None and loose.ended_us >= loose.opened_us
    assert (day.source, day.title, day.asked, day.state) == ("day", None, None, "requested")
    assert day.task is not None and day.task.lifecycle == "QUEUED"

    (tried,) = first.tries
    assert first.came and tried.idea and idea_of(log, FIRST, tried.trial) == tried.idea
    assert idea_of(log, SECOND, tried.trial) is None
    bare = [
        one._replace(
            title=None,
            asked=None,
            came=None,
            note=None,
            tries=tuple(each._replace(idea=None) for each in one.tries),
        )
        for one in page.entries
    ]
    assert entries(log, workspace="w1", told=False) == page._replace(entries=tuple(bare))
    assert [title_of(log, one) for one in bare] == [one.title for one in page.entries]
