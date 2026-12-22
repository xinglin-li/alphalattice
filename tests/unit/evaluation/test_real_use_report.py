"""A real use's report comes from its kept transcript, Task list and usage readings."""

import json
import os
import re
from datetime import datetime
from types import SimpleNamespace

import pytest

from devtools.evaluation.critical_path import Response, claude_lead, path, verb
from devtools.evaluation.journey_calls import Action, Frame, _detour
from devtools.evaluation.real_use_report import (
    _person,
    _price,
    observe_run,
    readme,
    report,
    split,
)
from devtools.evaluation.stumbles import claude_steps, codex_steps, judge, relayed, stumbles

TEST_SOURCE = "src/devtools/evaluation/real_use_report.py"
pytestmark = pytest.mark.proves("evaluation.a_real_use_report_reads_its_kept_run")
SESSION = "lead-session"


def at(second):
    return f"2026-12-08T17:{second // 60:02d}:{second % 60:02d}.000Z"


def ts(second):
    return datetime.fromisoformat(at(second).replace("Z", "+00:00")).timestamp()


def person(second, words):
    return {
        "type": "queue-operation",
        "operation": "enqueue",
        "timestamp": at(second),
        "content": words,
    }


def assistant(second, *parts, stop=None):
    message = {"stop_reason": stop, "content": list(parts)}
    return {"type": "assistant", "timestamp": at(second), "sessionId": SESSION, "message": message}


def text(words):
    return {"type": "text", "text": words}


def tool_use(use_id, command):
    return {"type": "tool_use", "id": use_id, "name": "Bash", "input": {"command": command}}


def tool_result(second, use_id, text="ok", error=False):
    part = {"type": "tool_result", "tool_use_id": use_id, "content": text, "is_error": error}
    return {"type": "user", "timestamp": at(second), "message": {"content": [part]}}


def day():
    """Two turns: the agent builds a book (a Host Task inside it), then answers; the person
    replies; the product refuses the agent's next command in its reply, the tool's exit flag
    unset; the turn ends."""
    return [
        person(0, "hello"),
        {"type": "api-request", "timestamp": at(0)},
        assistant(10, tool_use("u1", "alphalattice --workspace w strategy build --book b")),
        tool_result(40, "u1"),
        {"type": "api-request", "timestamp": at(40)},
        assistant(50, *(text("The book"), text("is built.")), stop="end_turn"),
        person(60, "yes"),
        {"type": "api-request", "timestamp": at(60)},
        assistant(65, tool_use("u2", "alphalattice committee show")),
        tool_result(70, "u2", '{"status": "REFUSED", "failure_code": "x"}'),
        {"type": "api-request", "timestamp": at(100)},
        assistant(110, stop="end_turn"),
    ]


def write(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")
    return path


def test_each_second_lands_in_one_stage_and_the_host_share_is_its_quadrants():
    """requirement: each second of a real use lands in one stage by the split's precedence; the
    Host's share and each side's idle time come from the same seconds; a wait of 15 s or more is
    named with its time."""
    stages = split(day(), [(ts(20), ts(40), "build")], ts(110))

    assert stages["buckets_s"] == {
        "agent:model": 35,
        "wait": 30,
        "task:build": 20,
        "cli:strategy build": 10,
        "person": 10,
        "cli:committee show": 5,
    }
    assert stages["host_agent_quadrants_s"] == {
        "host_and_agent": 0,
        "host_only": 35,
        "agent_only": 35,
        "neither": 40,
    }
    assert stages["stalls"] == [["17:01:10", 30]]
    assert stages["model_calls"] == 4


def response(model="claude-haiku-5-5", cache_read=0, second=30, write=0, hour=0):
    """One response's usage reading, as the native leg's session reader gives it."""
    return SimpleNamespace(
        model=model,
        input_tokens=1_000,
        cache_read_tokens=cache_read,
        cache_write_tokens=write,
        cache_write_1h_tokens=hour,
        output_tokens=2_000,
        at=at(second),
    )


def recorded_transition(second, operation, status, **subject):
    return dict(
        at=at(second), workspace="research", operation=operation, status=status, subject=subject
    )


# The status and selector fields kept in the r20 and r21 archived product logs.
_SELECTION = dict(
    update_task_id="dated", update_publication_hash="positions", review_publication_hash="review"
)
_REVIEW = (
    recorded_transition(15, "road.ended", "REVIEW_PUBLISHED", goal_id="journey", **_SELECTION),
    recorded_transition(16, "ROAD_RUN", "ENDED", goal_id="journey"),
)
_FLOOR = recorded_transition(
    24, "COMMITTEE_OPEN", "COMMITTEE_OPEN", goal_id="journey", update_task_id="dated"
)
_DELIVERY = recorded_transition(
    40,
    "EXPERIMENT_DELIVERY_EXPORT",
    "RESEARCH_DELIVERY_EXPORTED",
    goal_id="journey",
    export_hash="printed",
    **_SELECTION,
) | {"closed_committee": True}
_CLOSE = recorded_transition(42, "GOAL_SUBMIT", "COMPLETE", goal_id="journey")
_WAIT = recorded_transition(35, "ROAD_RUN", "PERSON_DECISION", goal_id="journey")
_R20_REPORT = (*_REVIEW, _FLOOR, _DELIVERY)


@pytest.mark.parametrize(
    ("records", "daily", "missing", "host_instances", "host_event"),
    [
        pytest.param(
            (),
            False,
            "dated Evidence and CRO review published",
            None,
            None,
            id="no-product-records",
        ),
        pytest.param(_R20_REPORT, False, None, None, None, id="r20-first-day"),
        pytest.param((*_REVIEW, _CLOSE), True, None, None, None, id="r20-daily-close"),
        pytest.param(
            (_WAIT,),
            False,
            "dated Evidence and CRO review published",
            None,
            None,
            id="r21-first-day",
        ),
        pytest.param((*_REVIEW, _WAIT, _CLOSE), True, None, None, None, id="r21-daily-close"),
        pytest.param(
            (*_REVIEW, _FLOOR, _DELIVERY | {"closed_committee": False}),
            False,
            "committee report delivered",
            None,
            None,
            id="export-while-open",
        ),
        pytest.param(
            (*_REVIEW, _FLOOR, _DELIVERY | {"status": "REFUSED"}),
            False,
            "committee report delivered",
            None,
            None,
            id="export-refused",
        ),
        pytest.param(
            (
                *_REVIEW,
                _FLOOR,
                _DELIVERY
                | {"subject": _DELIVERY["subject"] | {"review_publication_hash": "other"}},
            ),
            False,
            "committee report delivered",
            None,
            None,
            id="different-review",
        ),
        pytest.param(
            (*_REVIEW, _CLOSE | {"subject": {"goal_id": "other"}}),
            True,
            "Daily goal closed",
            None,
            None,
            id="different-goal",
        ),
        pytest.param(
            _R20_REPORT,
            False,
            None,
            [[(42, 10)], [], [(42, 17)]],
            "Host restart",
            id="planted-kill-recovered",
        ),
        pytest.param(
            _R20_REPORT, False, None, [[(42, 10)], [], []], "Host exit", id="planted-kill"
        ),
    ],
)
def test_the_journey_requires_product_transitions_and_names_a_host_change(
    tmp_path, records, daily, missing, host_instances, host_event
):
    transcript = write(tmp_path / "lead.jsonl", day())
    tasks = tmp_path / "tasks.tsv"
    tasks.write_text("", encoding="utf-8")
    samples = (
        write(
            tmp_path / "samples.jsonl",
            [
                dict(at=at(second), host_instances=instances)
                for second, instances in zip((12, 26, 37), host_instances, strict=True)
            ],
        )
        if host_instances is not None
        else None
    )

    options = dict(records=records, daily=daily) if records else {}
    result = report(transcript=transcript, tasks=tasks, report_turn=1, samples=samples, **options)
    assert result["minutes_to_report"] == (None if missing else 0.8)
    assert result["completed_review"] == (None if missing else _SELECTION)
    words = readme(result)
    assert result["first_missing_transition"] == missing
    if missing:
        assert result["journey_status"] == "INCOMPLETE"
        assert missing in words and "Minutes to the report" not in words
    else:
        assert result["journey_status"] == "COMPLETE"
    if host_event:
        changes = result["defects"]["host_changes"]
        assert len(changes) == 1
        assert changes[0]["event"] == host_event and changes[0]["at"] == at(26)
        assert host_event in words


def test_the_report_reads_its_turn_its_cost_by_role_and_unscripted_words(tmp_path):
    """requirement: the report gives minutes to its report turn, AlphaLattice's share, cost by
    role from each role's usage reading, and names a person message that is not the scenario's
    words. A run that ends before its expected transition is incomplete."""
    transcript = write(tmp_path / "lead.jsonl", day())
    tasks = tmp_path / "tasks.tsv"
    tasks.write_text(f"{at(20)}\t{at(40)}\tbuild\n", encoding="utf-8")
    words = tmp_path / "words"
    words.mkdir()
    (words / "1.txt").write_text("hello\n", encoding="utf-8")
    late = response(second=200)  # outside the span: not counted
    readings = [
        ("lead", SimpleNamespace(responses=[response(), late], incomplete=0)),
        ("alphalattice_cro", SimpleNamespace(responses=[response()], incomplete=1)),
    ]

    result = report(
        transcript=transcript,
        tasks=tasks,
        report_turn=1,
        words=words,
        readings=readings,
        records=_R20_REPORT,
    )

    assert (result["minutes_to_report"], result["alphalattice_minutes"]) == (0.8, 0.6)
    assert result["idle_minutes"] == {"host": 1.2, "agent": 1.2}
    by_role = result["cost"]["by_role"]
    assert {role: rows["claude-haiku-5-5"]["usd"] for role, rows in by_role.items()} == {
        "lead": 0.0011,
        "alphalattice_cro": 0.0011,
    }
    assert (result["cost"]["subagent_transcripts"], result["cost"]["incomplete_usage_records"]) == (
        1,
        1,
    )
    assert result["defects"]["interventions"] == ["17:01:00"]
    assert result["final_report"] == "The book\n\nis built."  # every block of the message
    observed = result["agent_observations"]
    assert observed == observe_run(transcript, tasks=tasks)
    assert observed["surface"]["product_calls"] == 2
    assert observed["surface"]["refusals"] == {"x": 1}
    assert [list(row.values())[:4] for row in result["defects"]["refusals"]] == [
        ["17:01:10", "product", "committee show", "x"]
    ]
    assert "refusals" not in result["split"]  # one list, in one place
    unplaced = observed["calls_by_cause"]["unplaced"]
    assert unplaced["observed_calls"] == 4
    assert unplaced["estimated_removals"] is None
    assert unplaced["calls"][1] == {"number": 2, "turn": at(0), "timestamp": at(50)}
    assert "## Calls by cause" in readme(result)
    assert "**0.8**" in readme(result)
    cut = write(tmp_path / "cut.jsonl", day()[:-1])  # stopped during the second turn
    for kept, target in ((transcript, 3), (cut, 2)):
        incomplete = report(transcript=kept, tasks=tasks, report_turn=target)
        assert incomplete["journey_status"] == "INCOMPLETE"
        assert incomplete["minutes_to_report"] is None
        assert incomplete["first_missing_transition"] == "dated Evidence and CRO review published"


@pytest.mark.parametrize("legacy", [False, True], ids=["machine-samples", "kept-turn-samples"])
def test_the_report_reads_the_host_tree_and_its_memory_kill(tmp_path, legacy):
    """The r24 peak sample, reduced to its two Host roots and their descendant readings."""
    stage = tmp_path / "leg" / "real-use" / "first-day"
    transcript = write(stage / "lead.jsonl", day())
    tasks = stage / "tasks.tsv"
    tasks.touch()
    roots = [[22720, ts(1)], [80584, ts(1)]]
    tree = [
        dict(pid=pid, parent=parent, private=private, rss=rss)
        for pid, parent, private, rss in (
            (80584, 62980, 843776, 4902912),
            (19892, 80584, 1257472, 8704000),
            (22720, 80584, 5772808192, 5117861888),
            (26736, 22720, 847872, 4898816),
            (31716, 26736, 1253376, 8708096),
            (88196, 26736, 153690112, 91893760),
            (81076, 22720, 332767232, 370790400),
            (106040, 22720, 331833344, 369926144),
            (13704, 22720, 331710464, 369963008),
            (44280, 22720, 333709312, 371417088),
            (19608, 22720, 333557760, 371294208),
            (43828, 22720, 333971456, 371027968),
            (27068, 22720, 332984320, 370946048),
            (105788, 22720, 332541952, 370421760),
        )
    ]
    old_row = next(p for p in tree if p["pid"] == 81076)
    resident_later = [p if p is not old_row else p | {"private": 1, "rss": 500000000} for p in tree]
    rows = [
        {
            "at": at(second),
            "t": datetime.fromtimestamp(ts(second)).strftime("%H:%M:%S"),
            "cpu": 27,
            "sum_rss_mb": 5370,
            "host_instances": roots,
        }
        for second in (10, 30, 50, 70)
    ]
    turn = stage / "turn-1-memory.json"
    if legacy:
        rows.insert(0, rows[0] | {"at": at(5), "host_instances": [], "host_processes": []})
        foreign = dict(pid=99, parent=11, private=20000000000, rss=10000000000)
        turn.write_text(
            json.dumps(
                [
                    {"at": at(20), "processes": [*tree, foreign]},
                    {"at": at(40), "processes": resident_later},
                    {"at": at(71), "processes": [*tree, foreign]},  # no trailing Host observation
                ]
            ),
            encoding="utf-8",
        )
    else:
        rows[0].update(host_processes=tree)
        rows[1].update(host_processes=resident_later)
    samples = write(tmp_path / "samples.jsonl", rows)
    logs = (
        tmp_path / "leg" / "journey" / "leg" / "child-temp"
        if legacy
        else stage.parent / "child-temp"
    )
    logs.mkdir(parents=True)
    log = logs / "alphalattice-host-r24.log"
    log.write_text(
        "spawn.tree_memory_limit: kind=host budget_bytes=10000000000"
        " peak_bytes=10006781952 mode=enforce\n"
        "spawn.tree_memory_limit: kind=host budget_bytes=10000000000"
        " peak_bytes=12000000000 mode=observe\n",
        encoding="utf-8",
    )
    os.utime(log, (ts(48), ts(48)))
    result = report(
        transcript=transcript,
        tasks=tasks,
        report_turn=1,
        samples=samples,
    )
    memory = result["host_memory"]
    assert memory["source"] == ("kept_turn_samples" if legacy else "sampler")
    assert memory["peak_private_commit_bytes"] == 8593776640
    assert memory["peak_resident_bytes"] == 8331965696
    assert memory["resident_at_commit_peak_bytes"] == 8202756096
    assert memory["commit_to_resident_at_commit_peak"] == 1.048
    assert len(memory["processes"]) == 14
    child = next(p for p in memory["processes"] if p["pid"] == 81076)
    assert (child["peak_private_commit_bytes"], child["peak_resident_bytes"]) == (
        332767232,
        500000000,
    )
    assert [kill["peak_bytes"] for kill in memory["kills"]] == [10006781952]
    assert memory["kills"][0]["budget_bytes"] == 10000000000
    assert memory["last_release_resident"]["delta_bytes"] == 337 * 2**20
    assert "10,006,781,952 bytes" in readme(result)
    assert "Host tree process" in readme(result)
    del result["host_memory"]
    assert "Host tree process" not in readme(result)  # a report written before this field


@pytest.mark.parametrize(
    ("model", "cache_read", "write", "hour", "dollars"),
    [
        pytest.param("claude-haiku-5-5", 50_000, 0, 0, 0.0016, id="short-prompt"),
        pytest.param("claude-haiku-5-5", 150_000, 0, 0, 0.013, id="long-prompt"),
        pytest.param("claude-haiku-5-5", 0, 10_000, 0, 0.00235, id="five-minute-write"),
        pytest.param("claude-haiku-5-5", 0, 10_000, 10_000, 0.0031, id="one-hour-write"),
        pytest.param("gpt-6-luna", 50_000, 0, 0, 0.0016, id="luna-short-prompt"),
        pytest.param("gpt-6-luna", 300_000, 0, 0, 0.0077, id="luna-long-prompt"),
        pytest.param("claude-sonnet-unlisted", 50_000, 0, 0, None, id="unpriced"),
    ],
)
def test_a_response_is_priced_at_its_models_named_list_price_or_named_unpriced(
    model, cache_read, write, hour, dollars
):
    """requirement: a response is priced at its model's named list price, a long Haiku or Luna
    prompt at its long-prompt rate, each cache write at its recorded duration's rate, and a
    model with no named price is left unpriced, never estimated."""
    assert _price(model, response(model, cache_read, write=write, hour=hour)) == (
        None if dollars is None else pytest.approx(dollars)
    )


THREAD, CHILD = "lead-thread", "child-thread"


def ms(second):
    return round(ts(second) * 1000)


def event(second, kind, **payload):
    return {"timestamp": at(second), "type": "event_msg", "payload": {"type": kind, **payload}}


def item(second, start, body):
    return event(
        second, "item_completed", item=body, started_at_ms=ms(start), completed_at_ms=ms(second)
    )


COMMAND = "alphalattice strategy-book review --package p"


def rollout(command=COMMAND):
    """A Codex lead's rollout: the person's turn runs one product command, recorded as `command`,
    and ends with the report, its first response counted again after the next one; the Host's
    wake starts a second turn that is no person's message and ends with another."""
    usage = {"input_tokens": 1_000, "cached_input_tokens": 0, "cache_write_input_tokens": 0}
    usage |= {"output_tokens": 2_000, "reasoning_output_tokens": 0}
    tokens = {"type": "token_usage_record", "payload": {"response_id": "r", "usage": usage}}
    run = {"type": "CommandExecution", "id": "c1", "command": command, "exit_code": 0}
    run["aggregated_output"] = '{"status": "REFUSED", "failure_code": "review.not_ready"}'
    started = {"turn_attribution": {"turn_trigger": "exec"}}
    woken = {"turn_attribution": {"turn_trigger": "queue"}}
    said = [{"type": "text", "text": "hello", "text_elements": []}]
    return [
        {"timestamp": at(0), "type": "session_meta", "payload": {"id": THREAD}},
        {"timestamp": at(0), "type": "turn_context", "payload": {"model": "gpt-6-luna"}},
        event(0, "task_started", **started),
        item(0, 0, {"type": "UserMessage", "id": "u1", "content": said}),
        tokens | {"timestamp": at(10)},
        item(30, 10, run),
        item(31, 31, {"type": "SubAgentActivity", "id": "s1", "agent_thread_id": CHILD}),
        tokens | {"timestamp": at(40), "payload": {"response_id": "r2", "usage": usage}},
        tokens | {"timestamp": at(41), "payload": {"response_id": "r", "usage": usage}},
        event(48, "task_complete", last_agent_message="The report."),
        event(60, "task_started", **woken),
        item(60, 60, {"type": "UserMessage", "id": "u2", "content": said}),
        tokens | {"timestamp": at(65), "payload": {"response_id": "r3", "usage": usage}},
        event(70, "task_complete", last_agent_message="Noted."),
    ]


@pytest.mark.parametrize(
    "command",
    [
        COMMAND,
        ["powershell.exe", "-Command", COMMAND],
        COMMAND.split(),
        ["alphalattice", "strategy-book", "review"],
    ],
    ids=["text", "shell", "argv", "argv-of-three"],
)
def test_a_codex_rollout_reads_as_the_same_report(tmp_path, command):
    """requirement: a Codex rollout reads as the same report: person turns a wake never ends,
    one call per response, each recorded command form, the final message and each child."""
    lead = write(tmp_path / f"rollout-2026-12-08T17-00-00-{THREAD}.jsonl", rollout(command))
    child = {"source": {"subagent": {"thread_spawn": {"agent_role": "evidence_analyst"}}}}
    first = {"timestamp": at(31), "type": "session_meta", "payload": {"id": CHILD, **child}}
    child_usage = {"type": "token_usage_record", "payload": {"response_id": "child-response"}}
    write(
        tmp_path / f"rollout-2026-12-08T17-00-31-{CHILD}.jsonl",
        [first, child_usage | {"timestamp": at(40)}, child_usage | {"timestamp": at(46)}],
    )
    tasks = tmp_path / "tasks.tsv"
    tasks.write_text("", encoding="utf-8")

    result = report(transcript=lead, tasks=tasks, report_turn=1, records=_R20_REPORT)

    turns = [["2026-12-08T17:00:00Z", "2026-12-08T17:00:48Z"]]  # its own end; a wake ends none
    assert result["span"]["turns"] == turns and result["span"]["end"] == "2026-12-08T17:01:10Z"
    assert (result["minutes_to_report"], result["model_calls"]) == (0.8, 3)
    surface = result["agent_observations"]["surface"]
    assert (surface["model_calls"], surface["specialist_model_calls"]) == (3, 1)
    assert result["final_report"] == "The report."
    stages = result["split"]["buckets_s"]
    assert stages == {
        "agent:model": 25,
        "cli:strategy-book review": 20,
        "person": 17,
        "subagents": 6,
        "wait": 2,
    }
    assert [list(row.values())[:4] for row in result["defects"]["refusals"]] == [
        ["17:00:30", "product", "strategy-book review", "review.not_ready"]
    ]
    assert result["cost"]["subagents_spawned"] == 1


def test_the_report_carries_the_days_storage_audit_beside_its_stages(tmp_path):
    """requirement: agreement 1201-L-6: a real use's report carries its day's storage audit as
    read and shows each root's bytes and files beside the stage table, with every undeclared copy
    named; a report with no audit says it was not audited."""
    transcript = write(tmp_path / "lead.jsonl", day())
    tasks = tmp_path / "tasks.tsv"
    tasks.write_text(f"{at(20)}\t{at(40)}\tbuild\n", encoding="utf-8")
    shared = {"local": 2, "also_in_catalog": 2}  # one workspace, two relations held twice
    audit = {
        "basis": "allocated",
        "roots": {
            "data": {"path": "d", "bytes": 3 * 2**20, "files": 4},
            "model store": {"path": "m", "bytes": 2**20, "files": 1},
        },
        "data_roots": ["d"],
        "copies": {
            "undeclared_bytes": 2**20,
            "declared_bytes": 2**19,
            "undeclared": [
                {"digest": "x", "files": ["data-root/a", "workspace/w/a"], "bytes": 2**20}
            ],
            "declared": [
                {"reasons": ["portable backup generation"], "files": ["b"], "bytes": 2**19}
            ],
            "relations": [
                {
                    "workspace": "w",
                    "data_root": "d",
                    "relations": {"prices": shared, "volumes": shared},
                    "declared": None,
                }
            ],
        },
        "unmeasured": {"bytes": 0, "unreadable": []},
    }

    result = report(transcript=transcript, tasks=tasks, report_turn=1, storage=audit)
    words = readme(result)

    lines = words.splitlines()
    roots = lines.index("| Root | Bytes (allocated) | Files |")
    copies = next(line for line in lines if line.startswith("Copies:"))
    named = [line for line in lines if line.startswith("- Undeclared")]
    assert result["storage"] == audit
    assert lines.index("| Stage | Minutes |") < roots  # beside the stages, after them
    assert lines[roots + 2 : roots + 4] == ["| data | 3.0 MB | 4 |", "| model store | 1.0 MB | 1 |"]
    assert re.findall(r"\d+(?:\.\d+)?", copies) == ["1", "1.0", "1", "0.5", "2", "2"]
    assert [(name in named[0]) for name in ("data-root/a", "workspace/w/a")] == [True, True]
    assert [(name in named[1]) for name in ("prices", "volumes")] == [True, True]
    unaudited = readme(report(transcript=transcript, tasks=tasks, report_turn=1))
    assert "not audited" in unaudited and "| Root |" not in unaudited


def cell(second, call_id, code):
    payload = {"type": "custom_tool_call", "call_id": call_id, "name": "exec", "input": code}
    return {"timestamp": at(second), "type": "response_item", "payload": payload}


def function(second, call_id, name, **arguments):
    payload = {"type": "function_call", "call_id": call_id, "name": name}
    payload["arguments"] = json.dumps(arguments)
    return {"timestamp": at(second), "type": "response_item", "payload": payload}


def output(second, call_id, text, kind="custom_tool_call_output"):
    payload = {"type": kind, "call_id": call_id, "output": [{"type": "input_text", "text": text}]}
    return {"timestamp": at(second), "type": "response_item", "payload": payload}


def usage(second, response):
    return {
        "timestamp": at(second),
        "type": "token_usage_record",
        "payload": {"response_id": response},
    }


BUILD = (  # a person's folder with a space in its name, and the release beside it
    "& 'C:\\a b\\alphalattice-release\\alphalattice.EXE'"
    " --workspace 'C:\\a b\\alphalattice-release\\my-research' strategy build --book b"
)


def waited_rollout():
    """A Codex first use as run 165221 waited: a code cell runs the product's build, yields at
    30 s and a `wait` continues it; a cell waits on the Task it names while another runs; the
    lead waits on two Analysts; the person answers between turns; each turn opens before its
    message lands."""
    person = {"turn_attribution": {"turn_trigger": "exec"}}
    build = {"type": "CommandExecution", "id": "x1", "exit_code": 0, "aggregated_output": "{}"}
    build["command"] = ["powershell.exe", "-Command", BUILD]
    analysts = [
        {"type": "SubAgentActivity", "id": f"s{n}", "agent_thread_id": t}
        for n, t in enumerate(("child-a", "child-b"))
    ]
    return [
        {"timestamp": at(0), "type": "session_meta", "payload": {"id": THREAD}},
        event(0, "task_started", **person),
        item(2, 2, {"type": "UserMessage", "id": "u1", "content": []}),
        cell(9, "c1", "const r = await tools.exec_command({cmd: 'build'})"),
        usage(10, "r1"),
        output(40, "c1", "Script running with cell ID 3\n"),
        function(44, "w1", "wait", cell_id="3"),
        usage(45, "r2"),
        item(70, 10, build),
        output(72, "w1", "Script completed", "function_call_output"),
        cell(79, "c2", 'await tools.mcp__alphalattice__wait_task({task_id:"tp"})'),
        usage(80, "r3"),
        output(110, "c2", "Script completed"),
        *(item(112, 112, a) for a in analysts),
        function(115, "a1", "wait_agent", timeout_ms=3_600_000),
        usage(116, "r4"),
        output(150, "a1", "Wait completed.", "function_call_output"),
        usage(155, "r5"),
        event(156, "task_complete", last_agent_message="The review."),
        event(160, "task_started", **person),
        item(160, 160, {"type": "UserMessage", "id": "u2", "content": []}),
        usage(165, "r6"),
        event(166, "task_complete", last_agent_message="Noted."),
    ]


def test_the_critical_path_lays_a_codex_first_use_on_what_the_lead_waited_on(tmp_path):
    """requirement: a report lays its span on what the lead waited on, its intervals summing to
    the wall, a Task credited only to the wait that names it, and three levers with their work."""
    lead = write(tmp_path / f"rollout-2026-12-08T17-00-00-{THREAD}.jsonl", waited_rollout())
    for thread, last in (("child-a", 140), ("child-b", 148)):
        meta = {"id": thread, "agent_role": "alphalattice_evidence_analyst"}
        first = {"timestamp": at(112), "type": "session_meta", "payload": meta}
        write(
            tmp_path / f"rollout-2026-12-08T17-01-52-{thread}.jsonl",
            [first, {"timestamp": at(last)}],
        )
    tasks = tmp_path / "tasks.tsv"
    rows = [(20, 60, "build", "tb"), (50, 50, "prep", "tp"), (85, 100, "other", "to")]
    rows.append((90, 130, "prep", "tp"))  # its Host restarted: the earlier start's end unobserved
    tasks.write_text("".join(f"{at(a)}\t{at(b)}\t{k}\t{i}\n" for a, b, k, i in rows), "utf-8")

    result = report(transcript=lead, tasks=tasks, report_turn=1)

    found = result["critical_path"]
    assert found["owners_s"] == {
        "host:command strategy build": 56.0,
        "lead:model": 33.0,
        "subagents:alphalattice_evidence_analyst": 33.0,
        "host:task prep": 20.0,  # the wait names it: credited once its Task runs again
        "host:wait_task": 11.0,  # before then, and never the other Task running beside it
        "unattributed": 6.0,
        "person": 4.0,
        "lead:tool exec": 3.0,
    }
    assert sum(length for _, length, _ in found["intervals"]) == found["wall_s"] == 166.0
    assert found["intervals"][:3] == [
        [0.0, 2.0, "unattributed"],
        [2.0, 7.0, "lead:model"],
        [9.0, 1.0, "lead:tool exec"],
    ]
    assert found["levers"] == [
        {
            "owner": "host:command strategy build",
            "waited_s": 56.0,
            "waits": 2,
            "runs": 1,
            "tasks_beside_s": {"build": 36.0, "no Task": 20.0},
        },
        {
            "owner": "subagents:alphalattice_evidence_analyst",
            "waited_s": 33.0,
            "waits": 1,
            "spawned": 2,
            "longest_s": 36.0,
        },
        {
            "owner": "host:task prep",
            "waited_s": 20.0,
            "waits": 1,
            "starts": 2,
            "tasks": 1,
            "restarts": 1,
            "ran_s": 40.0,
        },
    ]
    words = readme(result).splitlines()
    assert next(w for w in words if w.startswith("| host:task prep |")).split("|")[2:4] == [
        " 20.0 ",
        " 12.0% ",
    ]
    assert words[-1].startswith("Storage:") and any(w.startswith("- Lever: ") for w in words)


def test_the_critical_path_reads_a_claude_code_lead_and_names_its_unproved_wait():
    """requirement: a Claude Code lead's span lays on the same path: its model calls, each
    foreground command, the person between turns, and a wait inside a turn no call or response
    covers named unattributed."""
    found = path(claude_lead(day()), [(ts(20), ts(40), "build", None)], ts(0), ts(110))

    assert found["owners_s"] == {
        "lead:model": 35.0,
        "host:command strategy build": 30.0,
        "unattributed": 30.0,
        "person": 10.0,
        "host:command committee show": 5.0,
    }
    assert found["commands_beside_s"]["host:command strategy build"] == {
        "build": 20.0,
        "no Task": 10.0,
    }


@pytest.mark.parametrize(
    ("command", "name"),
    [
        (BUILD, "strategy build"),
        (
            "& 'C:\\a b\\alphalattice.EXE' --workspace 'C:\\a b\\w' --goal g task show t",
            "task show",
        ),
        ("Get-Command alphalattice -ErrorAction SilentlyContinue | Format-List Source", None),
        ("alphalattice --workspace w request list; Get-ChildItem", "request list"),
    ],
    ids=["quoted-path", "quoted-workspace", "no-product-command", "separator"],
)
def test_a_product_command_is_named_past_quoted_paths_and_to_the_shells_separator(command, name):
    """requirement: a product command is named by its first two command words: a quoted path is
    one value, and the command ends at the shell's next separator."""
    assert verb(command) == name


def test_a_wait_credits_the_task_it_names_and_no_other():
    """requirement: a product wait that names a running Task waits on that Task, and a wait that
    names none is the command the Host serves, whatever Task runs beside it."""
    day = [
        person(0, "hello"),
        {"type": "api-request", "timestamp": at(0)},
        assistant(5, tool_use("u1", "alphalattice task wait tb")),
        tool_result(25, "u1"),
        assistant(30, tool_use("u2", "alphalattice --workspace w activity wait")),
        tool_result(40, "u2"),
        {"type": "api-request", "timestamp": at(40)},
        assistant(45, stop="end_turn"),
    ]
    found = path(claude_lead(day), [(ts(0), ts(60), "build", "tb")], ts(0), ts(45))

    assert found["owners_s"] == {
        "host:task build": 20.0,
        "lead:model": 10.0,
        "host:command activity wait": 10.0,
        "unattributed": 5.0,
    }


def test_a_claude_reports_lead_thread_is_built_once_and_its_session_read_from_metadata(
    tmp_path, monkeypatch
):
    """requirement: a report builds the lead's thread once, and the session id its children are
    found by is read from the transcript's metadata without building that thread again."""
    from devtools.evaluation import real_use_report

    transcript = write(tmp_path / "lead.jsonl", day())
    tasks = write(tmp_path / "tasks.tsv", [])
    built = []
    monkeypatch.setattr(
        real_use_report,
        "claude_lead",
        lambda rows, **kwargs: built.append(len(rows)) or claude_lead(rows, **kwargs),
    )

    assert real_use_report.session_of(transcript) == SESSION
    assert built == []
    report(transcript=transcript, tasks=tasks, report_turn=1)
    assert built == [len(day())]


def test_observations_name_absent_and_unreadable_transcripts(tmp_path):
    assert observe_run(None, host="claude-code") == {
        "unmeasured": "claude-code has no kept transcript."
    }
    missing = tmp_path / "missing.jsonl"
    with pytest.raises(ValueError, match=r"transcript_unreadable: .*missing\.jsonl"):
        observe_run(missing)


def test_saved_answer_reads_use_the_recorded_output_path(tmp_path):
    saved = tmp_path / "saved.json"
    unrelated = tmp_path / "unrelated.json"
    transcript = write(
        tmp_path / "lead.jsonl",
        [
            person(0, "Read the saved task answer"),
            assistant(1, tool_use("write", f"alphalattice task show --output '{saved}'")),
            tool_result(2, "write"),
            assistant(3, tool_use("read", f"Get-Content -Raw '{saved}'")),
            tool_result(4, "read"),
            assistant(5, tool_use("other", f"Get-Content -Raw '{unrelated}'")),
            tool_result(6, "other"),
        ],
    )
    rows = observe_run(transcript)["calls_by_cause"]
    assert [call["timestamp"] for call in rows["saved_answer_read"]["calls"]] == [at(3)]
    assert [call["timestamp"] for call in rows["unplaced"]["calls"]] == [at(1), at(5)]
    assert not saved.exists()


def test_surface_counts_only_the_lead_and_labels_whole_journey_api_time(tmp_path):
    transcript = write(
        tmp_path / "stream.jsonl",
        [
            person(0, "Read a task"),
            assistant(1, tool_use("lead", "alphalattice task show lead-task")),
            assistant(2, tool_use("other", "alphalattice task show specialist-task"))
            | {"parent_tool_use_id": "delegate"},
            tool_result(3, "other", '{"outcome":"REFUSED","failure_code":"specialist_refusal"}'),
            tool_result(4, "lead", '{"outcome":"OK"}'),
            {"type": "result", "duration_api_ms": 90_000, "result_index": 0, "written_at": at(5)},
        ],
    )
    result = observe_run(transcript)
    surface = result["surface"]
    assert (surface["model_calls"], surface["tool_calls"], surface["product_calls"]) == (1, 1, 1)
    assert surface["specialist_model_calls"] == 1
    assert surface["refusals"] == {}
    assert surface["agent_minutes"] == 1.5
    assert "across lead and specialists" in surface["agent_minutes_basis"]
    assert result["calls_by_cause"]["unplaced"]["observed_calls"] == 1


def answer(outcome="OK", **fields):
    """The CLI's own printed answer: its step first, its data last (`display_answer`)."""
    data = fields.pop("data", {})
    return json.dumps({"outcome": outcome, **fields, "surface_version": 1, "data": data})


def one_call(use, result, error=False):
    return [
        person(0, "Research a book"),
        assistant(5, use) | {"uuid": "row-1"},
        tool_result(9, use["id"], result, error),
        assistant(10, stop="end_turn"),
    ]


def read(records):
    """One lead session's stumbles and relayed answers, judged in memory."""
    judged, people = judge(claude_steps(records, "lead", SESSION)), _person(records)
    return stumbles(judged, people), relayed(judged, people)


REFUSED = answer("REFUSED", status="REFUSED", failure_code="book.not_ready")
RAN = "alphalattice strategy-book review --package p"
OLD = {"status": "REFUSED", "failure_code": "an.old_one"}
SAVED = answer("REFUSED", **OLD)
PARSER = "At line:1 char:9\n+ ... it's\n    + FullyQualifiedErrorId : UnexpectedToken"


@pytest.mark.parametrize(
    ("use", "result", "error", "expected"),
    [
        pytest.param(RAN, REFUSED, True, ("product", "book.not_ready"), id="refused"),
        pytest.param(
            RAN,
            answer("REFUSED", failure_code="book.not_ready", detail='close "it": with }}'),
            True,
            ("product", "book.not_ready"),
            id="refused-with-a-brace-in-its-words",
        ),
        pytest.param(
            RAN,
            answer("INVALID_INPUT", status="REFUSED", failure_code="usage_invalid"),
            True,
            ("product", "usage_invalid"),
            id="invalid-input",
        ),
        pytest.param(
            RAN,
            answer("REFUSED", status="EVIDENCE_MISSING", failure_code="consent_required"),
            True,
            ("product", "consent_required"),
            id="refused-outcome-under-another-status",
        ),
        pytest.param(
            RAN,
            answer(data={"attachment_preflight": OLD}),
            False,
            ("product", "an.old_one"),
            id="its-attachment-refused",
        ),
        pytest.param(
            RAN,
            answer(data={"native_observation": {"status": "REFUSED", "reason": "bad"}}),
            False,
            ("product", "bad"),
            id="its-usage-reading-refused",
        ),
        pytest.param(
            RAN, answer(data={"rows": [OLD], "last": OLD}), False, None, id="a-record-it-lists"
        ),
        pytest.param(
            f"{RAN} --output a.json; Get-Content a.json",
            answer() + "\n" + SAVED,
            False,
            None,
            id="a-saved-answer-read-back-after-it",
        ),
        pytest.param(
            f"for f in *.json; do cat $f; done; {RAN} 2>&1 | head -c 900",
            SAVED + "\n" + REFUSED,
            True,
            ("product", "book.not_ready"),
            id="a-saved-answer-read-back-before-it",
        ),
        pytest.param(
            f"grep REFUSED a.json; {RAN} | head -c 60",
            SAVED + "\n" + REFUSED[:60],
            False,
            ("unreadable", ""),
            id="its-end-cut-after-a-saved-answer",
        ),
        pytest.param(
            f"{RAN} > a.json 2>&1; head -c 900 a.json",
            REFUSED,
            False,
            ("product", "book.not_ready"),
            id="its-own-answer-read-back-from-its-file",
        ),
        pytest.param(
            f"{RAN} | jq .data.id; cat a.json",
            '"b1"\n' + SAVED,
            False,
            ("unreadable", ""),
            id="a-saved-answer-beside-one-not-shown",
        ),
        pytest.param(
            f"{RAN} | cat a.json",
            SAVED,
            False,
            ("unreadable", ""),
            id="a-saved-answer-piped-over-it",
        ),
        pytest.param(
            f"cat a.json; {RAN}",
            SAVED + "\nbash: alphalattice: command not found",
            True,
            ("host", "bash: alphalattice: command not found"),
            id="a-saved-answer-beside-a-command-not-found",
        ),
        pytest.param("cat first-use.json", REFUSED, False, None, id="a-saved-answer-read-back"),
        pytest.param(
            f"{RAN} >/dev/null; cat a.json", json.dumps(OLD), False, None, id="only-a-file-shown"
        ),
        pytest.param(
            f"{RAN} | head -c 60", REFUSED[:60], False, ("unreadable", ""), id="its-end-cut"
        ),
        pytest.param(
            f"{RAN} | tail -c 70", REFUSED[-70:], False, ("unreadable", ""), id="its-start-cut"
        ),
        pytest.param(
            f"{RAN} | tail -c 900",
            'ed": 1}, ' + answer("REFUSED", data=OLD)[1:],
            False,
            ("product", "an.old_one"),
            id="its-start-cut-its-outcome-kept",
        ),
        pytest.param(
            f"{RAN} | tail -c 900; {RAN} | tail -c 900",
            'ed": 1}, ' + REFUSED[1:] + '\ned": 1}, ' + answer()[1:],
            False,
            ("product", "book.not_ready"),
            id="the-first-of-two-cut-answers-refused",
        ),
        pytest.param(
            f"{RAN} | tail -c 900; {RAN} | tail -c 70",
            'ed": 1}, ' + answer()[1:] + "\n" + REFUSED[-70:],
            False,
            ("unreadable", ""),
            id="the-second-of-two-cut-answers-lost",
        ),
        pytest.param(
            f"{RAN} | jq .data",
            '{\n  "timing": {},\n  "rows": []\n}',
            False,
            None,
            id="a-part-shown",
        ),
        pytest.param(
            RAN, "Exit code 3\n" + answer("PENDING"), True, None, id="an-admission-pending"
        ),
        pytest.param(
            RAN, "Exit code 3\n" + answer()[:30], True, None, id="an-admission-pending-cut"
        ),
        pytest.param(
            RAN,
            "Exit code 1\n" + PARSER,
            True,
            ("host", "    + FullyQualifiedErrorId : UnexpectedToken"),
            id="the-shell-refused-the-command",
        ),
        pytest.param(
            RAN,
            "bash: alphalattice: command not found",
            False,
            ("host", "bash: alphalattice: command not found"),
            id="the-shell-found-no-command-and-reported-none",
        ),
        pytest.param(
            RAN,
            "Exit code 1\nusage: alphalattice strategy-book\nbad option",
            True,
            ("command", "bad option"),
            id="the-command-failed-in-its-own-words",
        ),
        pytest.param(RAN + " --help", "usage: alphalattice", False, None, id="help"),
    ],
)
def test_a_stumble_is_the_calls_own_answer(use, result, error, expected):
    """requirement: a refusal is the product call's own answer, never a record it lists or a file
    read back; a cut answer is unreadable; a pending admission is no stumble; a tool error with
    no product text is the host's."""
    rows, _ = read(one_call(tool_use("u1", use), result, error))

    assert [(row["kind"], row["code"]) for row in rows] == ([expected] if expected else [])
    assert all(row["verb"] == "strategy-book review" for row in rows)


@pytest.mark.parametrize(
    ("use", "result", "expected"),
    [
        pytest.param(
            {"name": "mcp__alphalattice__serve_workspace", "input": {"workspace": "w"}},
            json.dumps(OLD),
            ("product", "mcp serve_workspace", "an.old_one"),
            id="a-product-tool",
        ),
        pytest.param(
            {"name": "mcp__plugin_alphalattice_alphalattice__workspace_show", "input": {}},
            json.dumps(OLD),
            ("product", "mcp workspace_show", "an.old_one"),
            id="a-product-tool-of-the-plugin",
        ),
        pytest.param(
            {"name": "Bash", "input": {"command": "timeout 9 bash /tmp/al.sh task show --id t"}},
            REFUSED,
            ("product", "task show", "book.not_ready"),
            id="a-script-around-the-command",
        ),
        pytest.param(
            {"name": "Read", "input": {"file_path": "card.md"}},
            "File does not exist.",
            ("host", "Read", "File does not exist."),
            id="the-hosts-own-tool",
        ),
    ],
)
def test_a_stumble_names_the_tool_that_stumbled(use, result, expected):
    """requirement: a product tool, a script that runs the command and a tool of the host are each
    named by what was called."""
    call = {"type": "tool_use", "id": "u1", **use}
    (row,), _ = read(one_call(call, result, True))

    assert (row["kind"], row["verb"], row["code"]) == expected


def test_a_model_refusal_is_a_stumble():
    """requirement: the model's own refusal is a row of the one list."""
    records = [person(0, "hello"), assistant(5, stop="refusal"), assistant(9, stop="end_turn")]
    (row,), _ = read(records)

    assert list(row.values())[:3] == ["17:00:05", "model", "refusal"]


def test_each_claude_code_stumble_names_its_step_and_its_specialist(tmp_path):
    """requirement: each row, a specialist's included, names its step, the later call of the same
    command that succeeded, never one still pending, and whether the step fork can start there."""
    lead = [
        person(0, "Review the book"),
        assistant(5, tool_use("u1", RAN)) | {"uuid": "row-1"},
        tool_result(9, "u1", REFUSED),
        person(60, "go on"),
        assistant(65, tool_use("u2", RAN)) | {"uuid": "row-2"},
        tool_result(70, "u2", REFUSED),
        assistant(71, tool_use("u4", RAN)) | {"uuid": "row-4"},
        tool_result(74, "u4", "Exit code 3\n" + answer("PENDING"), True),
        assistant(75, tool_use("u3", RAN + " --allow")) | {"uuid": "row-3"},
        tool_result(82, "u3", answer()),
        assistant(90, stop="end_turn"),
    ]
    lead = [row | {"cwd": "w"} for row in lead]
    child = [
        assistant(66, tool_use("c1", "alphalattice committee submit")) | {"uuid": "row-c"},
        tool_result(67, "c1", REFUSED),
        assistant(68, stop="end_turn"),
    ]
    kept = tmp_path / SESSION / "subagents"
    write(kept / "agent-a1.jsonl", [row | {"isSidechain": True} for row in child])
    (kept / "agent-a1.meta.json").write_text('{"agentType": "alphalattice:alphalattice_cro"}')

    result = report(
        transcript=write(tmp_path / f"{SESSION}.jsonl", lead), tasks=None, report_turn=1
    )

    rows = result["defects"]["refusals"]
    named = ("at", "role", "session", "turn", "call", "row", "recovered")
    assert [tuple(row[key] for key in named) for row in rows] == [
        ("17:00:09", "lead", SESSION, 1, "u1", "row-1", {"call": "u3", "seconds": 73.0}),
        ("17:01:07", "alphalattice:alphalattice_cro", "agent-a1", 2, "c1", "row-c", None),
        ("17:01:10", "lead", SESSION, 2, "u2", "row-2", {"call": "u3", "seconds": 12.0}),
    ]
    not_a_lead = {"refused": "step_fork.not_a_session_transcript"}
    assert [row["fork"] for row in rows] == [{"at": "row-1"}, not_a_lead, {"at": "row-2"}]
    surface = result["agent_observations"]["surface"]
    assert surface["refusals"] == {"book.not_ready": 2}
    assert surface["specialist_refusals"] == {"book.not_ready": 1}
    assert surface["recovered_calls"] == 2


def called(second, call_id, name, arguments):
    payload = {"type": "function_call", "name": name, "call_id": call_id, "arguments": arguments}
    return {"timestamp": at(second), "type": "response_item", "payload": payload}


def returned(second, call_id, output):
    payload = {"type": "function_call_output", "call_id": call_id, "output": output}
    return {"timestamp": at(second), "type": "response_item", "payload": payload}


RISK = "alphalattice_risk"


def ran(second, start, item_id, command, output, code=1):
    body = {"type": "CommandExecution", "id": item_id, "command": command, "exit_code": code}
    return item(second, start, body | {"aggregated_output": output})


def test_each_codex_stumble_names_its_step_and_its_specialist(tmp_path):
    """requirement: a Codex row names the call that ran the command, a waited cell's own call
    included, and the item inside it; the Host's queue starts no turn of the person's; the
    specialist's rollout and the host's own tool errors are read into the same list."""
    said = [{"type": "text", "text": "hello"}]
    woken = {"turn_attribution": {"turn_trigger": "queue"}}
    mcp = {"type": "McpToolCall", "id": "exec-4", "server": "alphalattice"}
    mcp |= {"tool": "serve_workspace", "arguments": {"workspace": "w"}, "status": "failed"}
    mcp["result"] = {"content": [{"type": "text", "text": json.dumps(OLD)}]}
    lead = [
        {"timestamp": at(0), "type": "session_meta", "payload": {"id": THREAD}},
        event(0, "task_started", turn_attribution={"turn_trigger": "exec"}),
        item(0, 0, {"type": "UserMessage", "id": "m1", "content": said}),
        called(1, "call_1", "exec", RAN),
        returned(3, "call_1", "Script running with cell ID 7"),
        called(4, "call_2", "wait", '{"cell_id": "7"}'),
        ran(6, 5, "exec-1", RAN, REFUSED),
        returned(7, "call_2", "Script completed"),
        called(8, "call_3", "wait", "{}"),
        returned(9, "call_3", "failed to parse function arguments: missing field `cell_id`"),
        item(10, 10, {"type": "SubAgentActivity", "id": "s1", "agent_thread_id": CHILD}),
        event(20, "task_complete", last_agent_message="Done."),
        event(30, "task_started", **woken),
        item(30, 30, {"type": "UserMessage", "id": "m2", "content": said}),
        called(31, "call_4", "exec", "serve"),
        item(33, 32, mcp),
        returned(34, "call_4", "Script completed"),
        event(40, "task_complete", last_agent_message="Noted."),
    ]
    spawn = {"source": {"subagent": {"thread_spawn": {"agent_role": RISK}}}}
    child = [
        {"timestamp": at(10), "type": "session_meta", "payload": {"id": CHILD, **spawn}},
        called(11, "call_c", "exec", "submit"),
        ran(13, 12, "exec-c", "alphalattice committee submit", REFUSED),
        returned(14, "call_c", "Script completed"),
    ]
    write(tmp_path / f"rollout-2026-12-08T17-00-10-{CHILD}.jsonl", child)

    transcript = write(tmp_path / f"rollout-2026-12-08T17-00-00-{THREAD}.jsonl", lead)
    rows = report(transcript=transcript, tasks=None, report_turn=1)["defects"]["refusals"]

    named = ("at", "kind", "verb", "role", "session", "turn", "call", "row")
    assert [tuple(row[key] for key in named) for row in rows] == [
        ("17:00:06", "product", "strategy-book review", "lead", THREAD, 1, "call_1", "exec-1"),
        ("17:00:09", "host", "wait", "lead", THREAD, 1, "call_3", None),
        ("17:00:13", "product", "committee submit", RISK, CHILD, 1, "call_c", "exec-c"),
        ("17:00:33", "product", "mcp serve_workspace", "lead", THREAD, 1, "call_4", "exec-4"),
    ]


SENT = 'alphalattice network set --enabled true --person-said "{}" --question-code network.first'
CONFIRMED = {"person_confirmation": {"words": "yes, use it", "question": "Allow the network?"}}


@pytest.mark.parametrize(
    ("use", "expected"),
    [
        pytest.param(
            tool_use("u1", SENT.format("yes, use it")),
            [("network set", "yes, use it", "network.first", True)],
            id="the-flag",
        ),
        pytest.param(
            tool_use("u1", SENT.format("yes, whatever it costs")),
            [("network set", "yes, whatever it costs", "network.first", False)],
            id="words-never-said",
        ),
        pytest.param(
            tool_use("u1", SENT.format("a later yes")),
            [("network set", "a later yes", "network.first", False)],
            id="words-said-only-later",
        ),
        pytest.param(
            tool_use(
                "u1",
                "CLI=\"uvx --from alphalattice alphalattice --lang en\"\nQ='Who reads? A; B | C'\n"
                f"{SENT.format('yes, use it').replace('alphalattice', '$CLI')} 2>&1 | tail -c 9\n"
                "$CLI analyst-reads set --person-said='yes, use it' \\\n  --asked \"$Q\"",
            ),
            [
                ("network set", "yes, use it", "network.first", True),
                ("analyst-reads set", "yes, use it", "Who reads? A; B | C", True),
            ],
            id="two-in-one-shell-call-through-variables",
        ),
        pytest.param(
            tool_use("u1", f"alphalattice request --file - <<'E'\n{json.dumps(CONFIRMED)}\nE"),
            [],
            id="a-request-piped-in",
        ),
        pytest.param(
            {
                "type": "tool_use",
                "id": "u1",
                "name": "mcp__alphalattice__workspace_request",
                "input": {"request": CONFIRMED},
            },
            [("mcp workspace_request", "yes, use it", "Allow the network?", True)],
            id="a-product-tools-argument",
        ),
        pytest.param(tool_use("u1", "alphalattice network show"), [], id="nothing-sent"),
    ],
)
def test_every_answer_sent_as_the_persons_is_listed(use, expected):
    """requirement: each answer sent as the person's is listed with its question and call, and
    whether its words stand in a message the person had sent by then."""
    records = one_call(use, answer())
    records[0] = person(0, "Yes, please: yes,  use\nit")
    _, rows = read([*records, person(20, "a later yes")])

    named = ("verb", "said", "question", "stands")
    assert [tuple(row[key] for key in named) for row in rows] == expected
    assert all((row["call"], row["row"], row["turn"]) == ("u1", "row-1", 1) for row in rows)


DRAFT = f"cat > draft.json <<'E'\n{json.dumps(CONFIRMED)}\nE\n"
WRITTEN = {"file_path": "D:\\w\\r.json", "content": json.dumps(CONFIRMED)}


@pytest.mark.parametrize(
    ("write_it", "then", "expected"),
    [
        pytest.param(
            {"name": "Write", "input": WRITTEN},
            "alphalattice request --file ./r.json",
            [("request", "yes, use it", "u2")],
            id="a-file-written-then-sent",
        ),
        pytest.param(
            {
                "name": "Bash",
                "input": {"command": f"cat > w/r.json <<'E'\n{json.dumps(CONFIRMED)}\nE"},
            },
            "alphalattice request --file w/r.json",
            [],
            id="a-file-only-the-shell-wrote",
        ),
        pytest.param(
            {"name": "Write", "input": WRITTEN},
            DRAFT + "alphalattice request --file other.json",
            [],
            id="another-file-sent-beside-a-draft",
        ),
        pytest.param({"name": "Write", "input": WRITTEN}, "ls", [], id="a-file-never-sent"),
    ],
)
def test_an_answer_in_a_file_is_the_submissions(write_it, then, expected):
    """requirement: words in a request file are listed at the product call that names it, only as
    the transcript holds that file, never from other text of the step."""
    _, rows = read(
        [
            person(0, "yes, use it"),
            assistant(5, {"type": "tool_use", "id": "u1", **write_it}),
            tool_result(6, "u1"),
            assistant(7, tool_use("u2", then)),
            tool_result(9, "u2", answer()),
        ]
    )

    assert [(row["verb"], row["said"], row["call"]) for row in rows] == expected


def test_an_answer_the_shell_refused_was_never_sent():
    """requirement: a command the shell could not parse is the host's stumble, named by its own
    verb, and sent nothing of the person's."""
    command = "alphalattice network set --person-said yes --asked 'May AlphaLattice use it's data?'"
    records = one_call(tool_use("u1", command), "Exit code 1\n" + PARSER, True)
    rows, sent = read([person(0, "yes"), *records])

    assert [(row["kind"], row["verb"]) for row in rows] == [("host", "network set")]
    assert sent == []


def test_a_powershell_command_is_read_by_its_own_quoting():
    """requirement: on Codex for Windows an answer's quotes, its doubled apostrophe and a path that
    ends in a backslash are read as PowerShell reads them."""
    command = (
        "$cli = 'C:\\tools\\alphalattice.EXE'\n& $cli --workspace \"D:\\w\\\" network set"
        " --person-said 'it''s fine; go' --asked 'Allow `$ it?'"
    )
    lead = rollout(["powershell.exe", "-Command", command])
    (row,) = relayed(judge(codex_steps(lead, "lead")), [(ts(0), "Yes, it's fine; go")])

    assert (row["verb"], row["said"], row["question"], row["stands"]) == (
        "network set",
        "it's fine; go",
        "Allow `$ it?",
        True,
    )


def test_first_use_detour_requires_the_installed_book_and_a_running_task():
    def frame(i, product="", arguments="", reply=""):
        action = Action(
            "exec", "", f"alphalattice --goal g {product} {arguments}", "", product, reply
        )
        return Frame(Response("turn", at(i), []), ts(i), ts(i) + 0.5, 0.5, (action,))

    admission = '{"operation":"RUN","outcome":"PENDING","task_id":"book-task"}'
    frames = [
        frame(0),
        frame(
            1,
            "strategy-book controls",
            "--package installed",
            '{"operation":"CONTROLS","outcome":"OK"}',
        ),
        frame(
            2,
            "strategy-book controls",
            "--package other",
            '{"operation":"CONTROLS","outcome":"OK"}',
        ),
        frame(3, "strategy-book controls", "", '{"outcome":"REFUSED"}'),
        frame(
            4, "request", """'{"operation":"RUN","strategy_package_id":"installed"}'""", admission
        ),
        frame(
            5, "request", """'{"operation":"RUN","strategy_package_id":"installed"}'""", admission
        ),
        frame(6),
    ]
    tasks = [(ts(4) + 0.25, ts(4) + 0.5, "portfolio_public_development_replay", "book-task")]
    assert _detour(frames, tasks, 0, 6, "g", "installed") == {
        1: "first_use_wake",
        2: "other-book",
        4: "first_use_wake",
    }
