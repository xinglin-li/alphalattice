"""The calls of a workspace, read from a real log: its rows, its indexes and the refusal beside a
request are what is proved here; `tests/unit/data_layer/test_calls.py` proves the rest."""

from __future__ import annotations

from typing import Any, Final

import pytest

from alphalattice.capabilities.domain_contracts import telemetry_names as telemetry
from alphalattice.foundation.data_layer import calls, history
from alphalattice.foundation.data_layer.calls import Went
from alphalattice.foundation.data_layer.log import HostLog
from tests._support.history_fixtures import recording_history as recording_history
from tests.integration.data_layer.test_history_entries import goal, saved, task

TEST_SOURCE = "src/alphalattice/foundation/data_layer/calls.py"
CLI, SENT = telemetry.SPAN_CLI_CALL, telemetry.SPAN_HOST_REQUEST
OPERATION = telemetry.SPAN_PRODUCT_OPERATION
ENDS: Final[dict[int, Went]] = {0: "answered", 2: "refused"}
QUEUED: Final = 3
"""The exit code of a command whose work goes on in a Task."""
MINUTE = 60_000_000
FROM = 1_798_000_000_000_000
"""The first moment that is asked for."""


def _wrote(
    log: HostLog, minute: int, what: str, *, workspace: str = "w1", took: int = 1, **more: Any
) -> None:
    """A step of session `s1` that began at a minute and `took` some, unless it is `phase`
    "started"; what it did `under` a goal, or the `task` it queued, an operation of its own says."""
    phase, at, goal = more.pop("phase", "completed"), FROM + minute * MINUTE, more.pop("goal", None)
    under, task = more.pop("under", None), more.pop("task", None)
    attrs = {telemetry.COMMAND: "strategy judge", telemetry.OPERATION: "JUDGE"} | more
    named = {} if goal is None else {telemetry.GOAL_ID: goal}
    step: dict[str, Any] = {"actor": ("agent", "s1"), "workspace": workspace}
    step |= {"trace": f"{minute + 9:032x}", "span": f"{minute + 9:016x}"}
    log.record(what, attrs=attrs | named, phase="started", occurred_us=at, **step)
    if under or task:
        did = {
            telemetry.OPERATION: "JUDGE",
            "caller": "app",
            "subject": {telemetry.GOAL_ID: under},
            "task_id": task,
        }
        own = step | {"span": f"{minute + 9:08x}{1:08x}", "parent_span": step["span"]}
        log.record(OPERATION, attrs=did, phase="started", occurred_us=at, **own)
    if phase != "started":
        ended = at + took * MINUTE
        log.record(what, attrs=attrs, phase=phase, started_us=at, occurred_us=ended, **step)
    if code := more.get("why"):
        said = {telemetry.OPERATION: "JUDGE", "caller": "app", telemetry.FAILURE_CODE: code}
        log.record(telemetry.EVENT_REQUEST_REFUSED, attrs=said, **step)


@pytest.fixture
def log(recording_history: str) -> HostLog:
    """A Host's own log, with a workspace `w1` and another beside it."""
    opened = history.opened_log()
    assert opened is not None, recording_history
    for name in ("w1", "w2"):
        opened[0].record("workspace.created", ("workspace", name), {"name": name})
    return opened[0]


def _read(log: HostLog) -> list[tuple[Any, ...]]:
    found = calls.read(log, "w1", FROM, ENDS, QUEUED)
    return [(round((one.began_us - FROM) / MINUTE), one.went, one.code, one.goal) for one in found]


@pytest.mark.proves("data_layer.calls_are_read_once_from_an_index_of_their_own")
def test_the_calls_of_a_span_are_read_once(log: HostLog) -> None:
    """Each on the minute it began, with how it ended, those an app sent among them; one that began
    before the first moment is in the span before."""
    code, app = telemetry.EXIT_CODE, telemetry.AGENT_APP
    goal(log, "g2", "Calm")
    _wrote(log, -2, CLI, took=9, **{code: 0})
    _wrote(log, 0, CLI, **{code: 0})
    _wrote(log, 1, CLI, goal="g1", under="g2", **{code: 0})
    _wrote(log, 2, CLI, under="g2", **{code: 2, telemetry.FAILURE_CODE: "book.closed"})
    _wrote(log, 3, CLI, phase="started")
    _wrote(log, 5, SENT, **{app: "codex"})
    _wrote(log, 6, SENT, why="book.field", **{app: "codex"})
    _wrote(log, 7, SENT)  # a page's own request, or one the command line sent
    _wrote(log, 8, CLI, workspace="w2", **{code: 0})
    _wrote(log, 9, SENT, phase="started", **{app: "codex"})
    assert _read(log) == [
        (0, "answered", None, None),
        (1, "answered", None, "g1"),  # what a call names itself stands before what it touched
        (2, "refused", "book.closed", "g2"),
        (3, "unfinished", None, None),
        (5, "answered", None, None),
        (6, "refused", "book.field", None),
        (9, "unfinished", None, None),
    ]


@pytest.mark.proves("data_layer.calls_are_read_once_from_an_index_of_their_own")
def test_a_call_that_queued_a_task_went_as_the_task_did(log: HostLog) -> None:
    """Under way until the Task ends, passed where it ended well; an app's call by the Task it asked
    for itself, never by one it only looked at."""
    code, app = telemetry.EXIT_CODE, telemetry.AGENT_APP
    ways = ((CLI, None), (CLI, "SUCCEEDED"), (CLI, "CANCELLED"), (SENT, None), (SENT, "SUCCEEDED"))
    looked = task(log, "research_experiment")
    now = (log.clock() - FROM) // MINUTE  # a Task is asked for by the log's own clock
    for minute, (what, ended) in enumerate(ways):
        asked = task(log, "research_experiment")
        for moved in ("RUNNING", ended) if ended else ("RUNNING",):
            saved(log, asked, {}, moved)
        how = {code: QUEUED} if what is CLI else {app: "codex"}
        _wrote(log, now - 9 + minute, what, task=asked, took=20, **how)
    _wrote(log, now + 7, SENT, task=looked, **{app: "codex"})
    _wrote(log, now + 8, CLI, **{code: QUEUED})  # one whose Task the log does not name
    assert [went for _, went, *_ in sorted(_read(log))] == [
        "unfinished",
        "answered",
        "unanswered",
        "unfinished",
        "answered",
        "answered",
        "unfinished",
    ]


@pytest.mark.proves("data_layer.calls_are_read_once_from_an_index_of_their_own")
def test_a_session_was_under_the_goal_it_had_last_called_for(log: HostLog) -> None:
    """By what a call named itself or by what it did, through the command line or straight from its
    app, before the moment asked of and not after."""
    goal(log, "g2", "Calm")
    _wrote(log, -9, CLI, goal="g1")
    _wrote(log, -5, CLI, under="g2")
    _wrote(log, -3, CLI)
    _wrote(log, 1, CLI, goal="g1")
    at = lambda minute, *who: calls.under(log, "w1", FROM + minute * MINUTE, who)
    assert (at(0, "s1", "s2"), at(-7, "s1"), at(9, "s1")) == (
        {"s1": "g2"},
        {"s1": "g1"},
        {"s1": "g1"},
    )
    assert at(-20, "s1") == at(0) == {}

    _wrote(log, -2, SENT, goal="g1", **{telemetry.AGENT_APP: "codex"})
    assert (at(-2.5, "s1"), at(0, "s1")) == ({"s1": "g2"}, {"s1": "g1"})
    _wrote(log, -1, CLI, goal="g2")
    assert at(0, "s1") == {"s1": "g2"}

    # the last call it made stands, though one it made before that ended after it
    _wrote(log, 3, SENT, under="g1", took=9, **{telemetry.AGENT_APP: "codex"})
    _wrote(log, 5, CLI, goal="g2")
    assert (at(4, "s1"), at(20, "s1")) == ({"s1": "g1"}, {"s1": "g2"})


@pytest.mark.proves("data_layer.the_usage_of_a_works_sessions_is_read_from_the_log")
def test_a_session_counts_once_with_its_newest_reading(log: HostLog) -> None:
    """Of the goals asked for alone, by app and model, without what its helpers used."""
    for asked, session, agent, model, taken in (
        ("g1", "s1", "s1", "large", 10),
        ("g1", "s1", "s1", "large", 70),
        ("g1", "s1", "helper", "large", 500),
        ("g2", "s2", "s2", "large", 5),
        ("g2", "s2", "s2", "small", 1),
        ("g3", "s3", "s3", "large", 900),
    ):
        said = {telemetry.GEN_AI_CONVERSATION_ID: session, telemetry.GEN_AI_AGENT_ID: agent}
        said |= {telemetry.GEN_AI_USAGE_INPUT_TOKENS: taken, "gen_ai.response.model": model}
        said |= {
            telemetry.GEN_AI_USAGE_OUTPUT_TOKENS: 2,
            telemetry.EVENT_KIND: "NATIVE_AGENT_USAGE",
        }
        about = {telemetry.GOAL_ID: asked, "native_host": "codex"}
        log.record(telemetry.EVENT_AGENT_ACTIVITY, attrs=said | {"subject": about}, workspace="w1")
    assert [tuple(one) for one in calls.used(log, "w1", ["g1", "g2"])] == [
        ("codex", "large", 2, 75, 4),
        ("codex", "small", 1, 1, 2),
    ]


READS: Final = {
    calls._CALLED: ("SEARCH e USING INDEX event_call (workspace_id=? AND occurred_us>?)", 3),
    calls._SENT: ("SEARCH e USING INDEX event_app_call (workspace_id=? AND occurred_us>?)", 2),
    calls._UNDER: ("SEARCH e USING INDEX event_call (workspace_id=? AND occurred_us<?)", 3),
    calls._FOR: ("SEARCH o USING INDEX event_reflection_goal", 2),
    calls._USED: ("SEARCH e USING INDEX event_usage (workspace_id=?", 2),
}


@pytest.mark.proves("data_layer.calls_are_read_once_from_an_index_of_their_own")
@pytest.mark.parametrize("asked", READS, ids=("called", "sent", "under", "for", "used"))
def test_no_read_walks_the_log(log: HostLog, asked: str) -> None:
    """Each by an index of its own, which the log makes where it is opened."""
    index, given = READS[asked]
    steps = [row[3] for row in log.read(f"EXPLAIN QUERY PLAN {asked}", ("w1", "[]", 0)[:given])]
    assert any(step.startswith(index) for step in steps)
    assert not [
        step for step in steps if step.startswith("SCAN event") or step in {"SCAN e", "SCAN o"}
    ]
