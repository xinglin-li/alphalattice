"""A goal's time from its traces: its waterfall, the agent's inferred time, the untraced share."""

from __future__ import annotations

import json
from typing import Any

import pytest

from alphalattice.foundation.data_layer.breakdown import goal_trace, whole_calls
from tests._support.history_fixtures import native_first_use

TEST_SOURCE = "src/alphalattice/foundation/data_layer/breakdown.py"
S = 1_000_000  # microseconds in a second


def _row(
    kind: str, span: str, phase: str, start: int, end: int | None = None, **more: Any
) -> dict[str, Any]:
    """One log row: a started row at `start`, or an ended row from `start` to `end`."""
    parent, trace, actor = more.pop("parent", None), more.pop("trace", span), more.pop("actor", "a")
    ended = phase != "started"
    return {
        "type": kind,
        "phase": phase,
        "span_id": span,
        "trace_id": trace,
        "parent_span_id": parent,
        "actor_id": actor,
        "occurred_us": end if ended else start,
        "started_us": start if ended else None,
        "attrs": json.dumps(more),
    }


@pytest.mark.proves("data_layer.goal_trace_breaks_down_a_goals_time")
def test_two_agents_calls_read_apart_with_their_gaps_stages_and_untraced_share() -> None:
    """Each session's calls read apart, with the gap between two of its calls as inferred agent
    time; a call whose steps leave a planted gap is flagged, one naming no session is counted, a
    live step counts no seconds, and each stage sums its steps."""
    s1, s2 = {"gen_ai.conversation.id": "s1"}, {"gen_ai.conversation.id": "s2"}
    calls: list[tuple[Any, ...]] = [  # (span, phase, start, end, attributes); its own trace
        ("c1", "started", 0, None, s1 | {"command": "goal open"}),
        ("c1", "completed", 0, 2 * S, s1 | {"command": "goal open", "exit_code": 0}),
        ("c2", "completed", 1 * S, 3 * S, s2 | {"command": "goal show"}),
        ("c3", "completed", 7 * S, 17 * S, s1 | {"command": "run"}),
        ("c4", "completed", 20 * S, 21 * S, {"unattributed": True, "command": "network show"}),
    ]
    steps: list[tuple[Any, ...]] = [  # (type, span, phase, start, end, parent, trace, attrs)
        ("host.request", "h1", "completed", 0, 2 * S, "c1", "c1", {"operation": "GOAL_OPEN"}),
        ("product.operation", "p1", "completed", S // 2, S, "h1", "c1", {"operation": "GOAL_OPEN"}),
        ("host.request", "h2", "completed", 1 * S, 3 * S, "c2", "c2", {"operation": "GOAL_SHOW"}),
        ("host.request", "h3", "completed", 7 * S, 9 * S, "c3", "c3", {"operation": "RUN"}),
        ("worker.call", "w3", "started", 8 * S, None, "h3", "c3", {"call": "m:f"}),
        ("host.request", "h4", "completed", 20 * S, 21 * S, "c4", "c4", {"operation": "NETWORK"}),
    ]
    called = [
        _row("cli.call", span, phase, lo, hi, **attrs) for span, phase, lo, hi, attrs in calls
    ]
    stepped = [
        _row(kind, span, phase, lo, hi, parent=parent, trace=trace, **attrs)
        for kind, span, phase, lo, hi, parent, trace, attrs in steps
    ]
    trace = goal_trace(called, stepped)
    assert [(c["name"], c["conversation"]) for c in trace["calls"]] == [
        ("goal open", "s1"),
        ("goal show", "s2"),
        ("run", "s1"),
        ("network show", None),
    ]
    assert [
        (gap["gen_ai.conversation.id"], gap["seconds"], gap["inferred"]) for gap in trace["agent"]
    ] == [("s1", 5.0, True)]
    run = trace["calls"][2]
    assert (run["untraced_seconds"], run.get("untraced_flagged")) == (8.0, True)
    assert [(s["name"], s["depth"], s["ended_us"]) for s in run["steps"]] == [
        ("RUN", 1, 9 * S),
        ("m:f", 2, None),
    ]
    breakdown = trace["breakdown"]
    assert (breakdown["agent_seconds"], breakdown["call_seconds"]) == (5.0, 15.0)
    assert (breakdown["untraced_flagged_calls"], breakdown["unattributed_calls"]) == (1, 1)
    assert (breakdown["untraced_seconds"], breakdown["untraced_share"]) == (8.0, round(8 / 15, 6))
    stages = {(s["type"], s["name"]): (s["seconds"], s["steps"]) for s in breakdown["stages"]}
    assert stages[("host.request", "GOAL_OPEN")] == (2.0, 1)
    assert stages[("product.operation", "GOAL_OPEN")] == (0.5, 1)
    assert ("worker.call", "m:f") not in stages  # live: no seconds yet
    assert trace["window"] == {"started_us": 0, "ended_us": 21 * S}


@pytest.mark.proves("data_layer.native_events_split_an_agents_gap")
def test_a_conversations_native_records_split_its_gap_and_leave_the_remainder_unattributed() -> (
    None
):
    """A conversation's gap splits by its records into waits, tools and model, then the rest."""
    s1, s2 = {"gen_ai.conversation.id": "s1"}, {"gen_ai.conversation.id": "s2"}
    calls = [
        _row("cli.call", "c1", "completed", 0, 2 * S, **s1),
        _row("cli.call", "c2", "completed", 0, 1 * S, **s2),
        _row("cli.call", "c3", "completed", 7 * S, 9 * S, **s1),
        _row("cli.call", "c4", "completed", 4 * S, 5 * S, **s2),
    ]
    trace = goal_trace(calls, [], native=native_first_use("s1", 2 * S, 7 * S))
    other, split = trace["agent"]  # in the order their next calls start
    assert (split["gen_ai.conversation.id"], split["seconds"], split["inferred"]) == (
        "s1",
        5.0,
        False,
    )
    seconds = {
        kind: split[f"{kind}_seconds"] for kind in ("person", "tool", "model", "unattributed")
    }
    assert seconds == pytest.approx({"person": 0.9, "tool": 0.7, "model": 2.3, "unattributed": 1.1})
    assert split["unattributed"] is True
    assert [s["gen_ai.agent.id"] for s in split["spans"] if "gen_ai.agent.id" in s] == ["a1"]
    assert all(2 * S <= s["started_us"] < s["ended_us"] <= 7 * S for s in split["spans"])
    assert (other["inferred"], other["unattributed_seconds"]) == (True, 3.0)
    breakdown = trace["breakdown"]
    assert breakdown["agent_split"] == "NATIVE_EVENTS"
    assert (breakdown["agent_seconds"], breakdown["unattributed_seconds"]) == pytest.approx(
        (8.0, 4.1)
    )
    assert (breakdown["model_seconds"], breakdown["person_seconds"]) == pytest.approx((2.3, 0.9))
    assert goal_trace(calls, [])["breakdown"]["agent_split"] == "INFERRED_FROM_CALL_TIMES"


@pytest.mark.proves("data_layer.a_call_is_read_whole_for_the_goal_it_names")
def test_a_call_found_by_one_of_its_rows_is_whole_and_belongs_to_one_goal() -> None:
    """Its start alone names its goal: the call has its end, whichever row it was found by, and
    is in no other goal its session worked for."""
    rows = [
        _row("cli.call", "c1", "started", 0, command="strategy judge", goal_id="g1"),
        _row("cli.call", "c1", "completed", 0, 5 * S, command="strategy judge", exit_code=3),
        _row("cli.call", "c2", "started", 6 * S, command="goal list"),
        _row("cli.call", "c2", "completed", 6 * S, 7 * S, command="goal list", exit_code=0),
        _row("cli.call", "c3", "completed", 8 * S, 9 * S, command="goal show"),
    ]
    rows = [row | {"seq": at} for at, row in enumerate(rows, 1)]
    judged, listed = rows[:2], rows[2:4]
    set_ = [{"goal_id": "g2", "set_seq": 1, "closed_seq": None}]

    assert whole_calls("g1", [rows[0]], rows, []) == judged
    assert whole_calls("g2", [rows[1], rows[3]], rows, set_) == listed

    (call,) = goal_trace(whole_calls("g1", [rows[0]], rows, []), [])["calls"]
    assert (call["ended_us"], call["exit_code"]) == (5 * S, 3)


@pytest.mark.proves("data_layer.a_call_that_names_no_goal_is_of_the_one_under_way")
def test_a_call_that_names_no_goal_is_of_the_work_under_way_when_it_was_made() -> None:
    """One conversation works for three goals, the third inside the second: what it did before the
    first and between two led up to the next, and what it did after them all stays with the last
    that ended. A helper's conversation worked for the second alone."""
    goals = [
        {"goal_id": "g1", "set_seq": 20, "closed_seq": 40},
        {"goal_id": "g2", "set_seq": 60, "closed_seq": 100},
        {"goal_id": "g3", "set_seq": 70, "closed_seq": 80},
    ]

    def made(at: int, by: str, **more: str) -> dict[str, Any]:
        own = {"gen_ai.conversation.id": by} | more
        return _row("cli.call", str(at), "completed", at, at, **own) | {"seq": at}

    rows = [
        *(made(one["set_seq"] + 1, "main", goal_id=one["goal_id"]) for one in goals),
        *(made(at, "main") for at in (10, 30, 50, 65, 75, 90, 110)),
        made(62, "helper", goal_id="g2"),
        made(76, "helper"),
    ]
    found = {"g1": rows[:-2], "g2": rows, "g3": rows[:-2]}  # of those that worked for each
    assert {
        goal: sorted(row["seq"] for row in whole_calls(goal, of, rows, goals))
        for goal, of in found.items()
    } == {"g1": [10, 21, 30], "g2": [50, 61, 62, 65, 76, 90, 110], "g3": [71, 75]}


@pytest.mark.proves("data_layer.goal_trace_breaks_down_a_goals_time")
def test_a_scripts_calls_are_told_under_it_and_their_time_once() -> None:
    """The time its calls took is part of its own: neither counted again nor said to be unknown,
    and none of them is a wait of the agent's."""
    who = {"gen_ai.conversation.id": "s1"}
    ask = who | {"command": "data ask", "parent": "run"}
    calls = [
        _row("cli.call", "run", "completed", 0, 10 * S, command="script run", **who),
        _row("cli.call", "one", "completed", S, 4 * S, **ask),
        _row(
            "cli.call", "two", "completed", 6 * S, 10 * S, command="data ask", parent="run", **who
        ),
        _row("cli.call", "next", "completed", 12 * S, 13 * S, command="goal note", **who),
    ]

    trace = goal_trace(calls, [])

    assert trace["breakdown"]["call_seconds"] == 11
    assert [gap["seconds"] for gap in trace["agent"]] == [2.0]
    run, one, *_ = trace["calls"]
    assert (run["untraced_seconds"], one["parent_span_id"]) == (3.0, "run")
