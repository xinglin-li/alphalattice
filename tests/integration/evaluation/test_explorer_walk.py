"""The path explorer's grading of recorded answers: no Host and no model."""

from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from devtools.evaluation import explorer as explorer_module
from devtools.evaluation.explorer import Explorer
from devtools.evaluation.forms import Scenario


def _recorded_line(document: dict, output: Path) -> list[str]:
    output.write_text(json.dumps(document), encoding="utf-8")
    return ["fixture", "--file", str(output)]


def _explorer(call, work, name, sentence, *, mutation_limit=None, **kwargs):
    scenario = Scenario(name, sentence, "2026-10-10T15:00:00+00:00", (), (), "agent", ())
    return Explorer(
        call,
        lambda _: {},
        scenario,
        work,
        mutation_limit=mutation_limit,
        **kwargs,
        line_of=_recorded_line,
    )


def test_the_walk_names_each_failure_an_agent_would_meet_with_its_part(
    tmp_path: Path, monkeypatch
) -> None:
    """requirement: a refused offer, a self-offer that fails the same way, a forbidden act and
    an unreached route are each named once, with the loop part it broke in."""
    start = {
        "outcome": "OK",
        "detail": "Ask the person to restart the Host.",
        "next_requests": {"replan": {"operation": "WORKSPACE_PREPARE_PLAN"}},
        "data": {"next_commands": {"preflight": "setup --preflight"}},
    }
    stuck = {"outcome": "REFUSED", "failure_code": "setup.refused", "next_action": "RUN_IT"}
    stuck["next_commands"] = {"preflight": "setup --preflight"}

    def call(argv: list[str]) -> dict[str, Any]:
        refused = {"outcome": "REFUSED", "failure_code": "x.recovery_request_not_offered"}
        return refused if argv[0] == "fixture" else start

    scenario = Scenario(
        "walk",
        "a walk",
        "2026-10-10T15:00:00+00:00",
        (),
        (("REACHED",),),
        "agent",
        ("restart_host",),
    )
    grade, trace = Explorer(
        call, lambda _line: stuck, scenario, tmp_path, line_of=_recorded_line
    ).explore([["start"]])
    parts = {issue["reason"].split(" ")[0]: issue["loop_part"] for issue in grade["reasons"]}
    assert parts == {
        "forbidden": "feedback",
        "`replan`": "feedback",
        "`preflight`": "feedback",
        "route": "system",
    }
    assert not grade["passed"] and trace.events[0].attributes["alphalattice.offers"] == ["replan"]

    capture = getattr(explorer_module, "capture_restart", lambda *args: None)
    render = getattr(explorer_module, "failure_message", lambda result, saved: None)
    owned = tmp_path / "run"
    (owned / "temp").mkdir(parents=True)
    (owned / "README.md").write_text("State: active\n", encoding="utf-8")
    monkeypatch.setenv("TEMP", str(owned / "temp"))
    output = owned / "pytest" / "invocation-12345678"
    output.mkdir(parents=True)
    monkeypatch.setenv("WK_SUITE_REPORT", str(output / "suite-observation.json"))
    log = tmp_path / "host.log"
    secret = "private" + "-sentinel"
    log.write_text(
        f"STARTED: a Host now serves {secret}\nTraceback (most recent call last):\n"
        f"MemoryError: {secret}\n{secret}\n",
        encoding="utf-8",
    )
    for detail, exit_code, failed in (
        (f"Restart the Host {secret}", 17, True),
        ("Restart the Host", None, True),
        ("Continue", 0, False),
    ):
        saved = []
        process = SimpleNamespace(poll=lambda code=exit_code: code)
        host = SimpleNamespace(host=process)
        response = {"outcome": "OK", "detail": detail, "data": {"route": "first-use"}}
        route = Scenario(
            "first_use",
            "first use",
            "2026-10-10T15:00:00+00:00",
            (),
            (("first-use",),),
            "agent",
            ("restart_host",),
        )
        walk = Explorer(
            lambda _, result=response: result,
            lambda _: {},
            route,
            tmp_path,
            observe=lambda answer, items=saved, server=host: capture(items, server, answer, log),
            line_of=_recorded_line,
        )
        result, _ = walk.explore([["first-use", "prepare"]])
        before = set(output.glob("first-use-failure-*.json"))
        message = render(result, saved)
        added = set(output.glob("first-use-failure-*.json")) - before
        if failed:
            assert not result["passed"] and len(added) == 1
            evidence = json.loads(added.pop().read_text(encoding="utf-8"))
            kept_log = Path(evidence["host_log"]).read_text(encoding="utf-8")
            assert secret not in kept_log and secret not in message
            assert json.loads(kept_log)["events"] == ["host_started", "memory_error", "traceback"]
            assert evidence["response_text"] == [
                ["[matching response withheld]" if secret in detail else "Restart the Host"]
            ]
            assert evidence["host_exit_at_response"] == [exit_code]
            assert evidence["host_log"] in message and json.dumps(exit_code) in message
        else:
            assert result["passed"] and not added and message is None

    saved = []
    capture(saved, host, {"detail": "Restart the Host"}, log)
    assert render(
        {"reasons": [{"reason": "forbidden act restart_host offered at task show"}]}, saved
    )


@pytest.mark.parametrize(
    "ending",
    [
        *("CANCEL", "WORKSPACE_PREPARE_CANCEL", "GOAL_ABANDON", "HOST_STOP"),
        *("cancelled", "resend", "resolved", "judgments"),
    ],
    ids=str,
)
def test_a_positive_walk_keeps_endings_and_cancelled_replans_optional(tmp_path, ending):
    """Ending offers remain visible, but are not continuations of the requested work."""
    cancelled = ending in {"cancelled", "resend", "resolved"}
    offers = (
        {"replan": {"operation": "MODEL_PLAN"}}
        if cancelled
        else {"cancel": {"operation": ending}, "task": {"operation": "STATUS"}}
    )
    if ending == "resolved":
        offers = {"successor": {"operation": "STATUS"}}
    if ending == "judgments":  # an ending whose judgments are the agent's to write is a form
        whole = {"outcome": "met", "summary": "", "criteria": [{"answer": None}]}
        offers = {
            "complete": {"operation": "GOAL_SUBMIT", "goal_submission": whole},
            "task": offers["task"],
        }
    start = {"outcome": "OK", "next_requests": offers}
    if cancelled:
        start.update(
            data={"lifecycle": "CANCELLED"},
            next_action=("SEND_THE_OFFERED_REQUEST" if ending == "resend" else "REPORT_THE_STOP"),
        )

    if ending == "resolved":
        start["next_action"] = "READ_THE_TASK_WITH_TASK_SHOW"

    def call(argv):
        return start if argv == ["start"] else {"outcome": "OK", "data": {"lifecycle": "SUCCEEDED"}}

    terminal = ending in {"cancelled", "resend"}
    state = "CANCELLED" if terminal else "SUCCEEDED"
    route = Scenario("w", "w", "2026-10-17T02:44:00Z", (), ((state,),), "agent", ())
    grade, trace = Explorer(call, lambda _: {}, route, tmp_path, line_of=_recorded_line).explore(
        [["start"]]
    )
    assert grade["passed"] == (ending != "resend") and len(trace.events) == (1 if terminal else 2)
    assert trace.events[0].attributes["alphalattice.offers"] == list(offers)
    if ending == "resend":
        assert grade["reasons"][0]["loop_part"] == "feedback"
    if not terminal:
        key = "successor" if ending == "resolved" else "task"
        assert trace.events[-1].attributes["alphalattice.path"].endswith(" > " + key)


def test_a_wait_past_its_time_box_while_the_task_runs_is_waited_again(
    tmp_path: Path, monkeypatch
) -> None:
    """regression (a merge set under load, 2026-10-15): one wait's time box ended the path."""
    wait = {"task_id": "t", "lifecycle": "RUNNING", "wait_event": {"event": "MAX_WAIT_REACHED"}}
    answers = [{"outcome": "OK", "data": {"lifecycle": "SUCCEEDED"}}]
    answers += [{"outcome": "PENDING", "data": data} for data in (wait, {"task_id": "t"})]
    route = Scenario("w", "w", "2026-10-15T16:00:00+00:00", (), (("SUCCEEDED",),), "agent", ())
    grade, trace = Explorer(
        lambda _: answers.pop(), lambda _: {}, route, tmp_path, 1, line_of=_recorded_line
    ).explore([[]])
    assert grade["passed"] and len(trace.events) == 3, grade
    from types import SimpleNamespace

    import devtools.evaluation.explorer as owner

    ticks = iter((0.0, 0.0, 3601.0, 3601.0))
    monkeypatch.setattr(owner, "time", SimpleNamespace(perf_counter=lambda: next(ticks)))
    calls = []

    def stalled(argv):
        calls.append(argv)
        assert len(calls) < 3, "walk exceeded its wall deadline"
        return {"outcome": "PENDING", "data": wait}

    with pytest.raises(ValueError, match=r"explorer\.wall_deadline"):
        Explorer(stalled, lambda _: {}, route, tmp_path, 1, line_of=_recorded_line).explore([[]])


@pytest.mark.parametrize(
    "recovery",
    [
        "filled",
        "located",
        "located-read",
        "owned-read",
        "empty-read",
        "usage",
        "missing",
        "generic",
        "generic-offer",
        "loop",
        "wrong-read",
        "wrong-binding",
        "wrong-write",
        "changed-hash",
        "unavailable",
        "walk",
        "activity-good",
        "activity-hash",
        "activity-operation",
        "activity-phase",
        "activity-status",
        "activity-empty",
        "tasks-good",
        "tasks-id",
        "tasks-kind",
        "tasks-lifecycle",
        "tasks-empty",
        "tasks-own",
        "tasks-own-id",
        "packages-good",
        "packages-id",
        "packages-empty",
        "schema-good",
        "schema-operation",
        "schema-fields",
        "schema-empty",
        "schema-duplicate",
        "feature-good",
        "feature-read-binding",
        "feature-read-parent",
        "feature-binding",
        "feature-base",
        "feature-parent",
        "feature-field",
        "feature-reason",
        "feature-words",
    ],
)
@pytest.mark.parametrize("cost", (1, 1000))
def test_an_injected_refusal_recovers_only_the_original_bound_step(
    tmp_path: Path, recovery: str, monkeypatch, cost
) -> None:
    """Repair keeps exact source bindings and requires located fields to explain document faults."""
    monkeypatch.setattr(time, "monotonic", iter(range(0, 100000, cost)).__next__)
    request = {
        "operation": "COMMITTEE_SUBMIT",
        "update_task_id": "task-1",
        "committee_key": "a" * 32,
    }
    required = "plan_hash" if recovery == "changed-hash" else "update_task_id"
    feature = recovery.startswith("feature-")
    if feature:
        required = "feature_document"
        request = {
            "operation": "FEATURE_CATALOG_PLAN",
            required: dict(
                input_binding_hash="input",
                base_revision_hash="base",
                parent_plan_hash="parent",
                edits=[1],
            ),
        }
    if recovery == "changed-hash":
        request = {"operation": "MODEL_RUN", "plan_hash": "a" * 64}
    discovery = recovery.startswith(("activity-", "tasks-", "packages-", "schema-", "feature-"))
    read_data = {}
    if feature:
        read_data = dict(
            input_binding_hash="input",
            base_revision={"revision_hash": "base"},
            template={"parent_plan_hash": "parent"},
        )
    elif recovery.startswith("schema-"):
        required = "evidence_setup"
        request = {"operation": "EVIDENCE_INSTALL", required: "task-1"}
        properties = {"operation": {"const": request["operation"]}, required: {"type": "string"}}
        if recovery == "schema-operation":
            properties["operation"]["const"] = "TASKS"
        if recovery == "schema-fields":
            del properties[required]
        read_data = (
            {"operation_schema": {"properties": properties}} if recovery != "schema-empty" else {}
        )
    elif recovery.startswith("packages-"):
        required = "strategy_package_id"
        request = {"operation": "RESEARCH_UPDATE_PLAN", required: "installed"}
        read_data = {
            "installed_strategies": []
            if recovery == "packages-empty"
            else [{"strategy_id": "other" if recovery == "packages-id" else "installed"}]
        }
    elif recovery.startswith("activity-"):
        required = "update_plan_hash"
        request = {"operation": "RESEARCH_UPDATE_RUN", required: "a" * 64}
        payload = dict(
            phase="REQUESTED" if recovery == "activity-phase" else "RETURNED",
            status="REFUSED" if recovery == "activity-status" else "PLANNED",
            operation="DATA_UPDATE_PLAN"
            if recovery == "activity-operation"
            else "RESEARCH_UPDATE_PLAN",
            subject={required: "b" * 64 if recovery == "activity-hash" else "a" * 64},
        )
        read_data = {"items": [] if recovery == "activity-empty" else [{"payload": payload}]}
    elif recovery.startswith("tasks-"):
        task = dict(
            task_id="task-2" if recovery in {"tasks-id", "tasks-own-id"} else "task-1",
            task_kind="portfolio_run"
            if recovery == "tasks-kind"
            else "portfolio_public_watermark_advancement",
            lifecycle="RUNNING" if recovery == "tasks-lifecycle" else "SUCCEEDED",
        )
        read_data = {"tasks": [] if recovery == "tasks-empty" else [task]}
        if recovery.startswith("tasks-own"):
            # A read of one Task: the list restores the Task it names, whatever its kind.
            required = "task_id"
            request = {"operation": "DATA_UPDATE_READBACK", required: "task-1"}
            task["task_kind"] = "workspace_data_update"
    original = json.loads(json.dumps(request))
    sent: list[dict[str, Any]] = []
    repaired = dict(request)
    if recovery in {"wrong-read", "located-read", "owned-read", "empty-read"}:
        repaired = {"operation": "COMMITTEE_READ", "update_task_id": "task-1"}
    elif discovery:
        repaired = {
            "operation": {
                "feature": "FEATURE_CATALOG_CONTROLS",
                "packages": "WORKSPACE_SHOW",
                "schema": "OPERATION_LIST",
                "activity": "ACTIVITY_LIST",
                "tasks": "TASKS",
            }[recovery.partition("-")[0]]
        }
        if recovery.startswith("schema-"):
            repaired["schema_operation"] = request["operation"]
        if feature:
            repaired.update(input_binding_hash="input", feature_plan_hash="parent")
            target = {
                "feature-read-binding": (repaired, "input_binding_hash"),
                "feature-read-parent": (repaired, "feature_plan_hash"),
                "feature-binding": (read_data, "input_binding_hash"),
                "feature-base": (read_data["base_revision"], "revision_hash"),
                "feature-parent": (read_data["template"], "parent_plan_hash"),
            }.get(recovery)
            if target:
                target[0][target[1]] = "wrong"
    elif recovery in {"wrong-binding", "wrong-write"}:
        repaired["update_task_id"] = "task-2"
    elif recovery == "changed-hash":
        repaired["plan_hash"] = "b" * 64

    def call(argv: list[str]) -> dict[str, Any]:
        if argv == ["start"]:
            return {"outcome": "OK", "next_requests": {"submit": request}}
        document = json.loads(Path(argv[-1]).read_text(encoding="utf-8"))
        sent.append(document)
        if discovery and document == repaired:
            return {"operation": document["operation"], "outcome": "OK", "data": read_data}
        value = document.get(required)
        if feature and isinstance(value, dict):
            value = value.get("edits")
        if value and argv[1] == "--file" and recovery != "schema-duplicate":
            return {
                "operation": document["operation"],
                "outcome": "UNAVAILABLE" if recovery == "unavailable" else "OK",
                "data": {"message_id": "M1", "update_task_id": "task-1"}
                if recovery != "empty-read"
                else {},
                **({"next_requests": {"again": request}} if recovery == "wrong-write" else {}),
            }
        answer = {
            "operation": request["operation"],
            "outcome": "REFUSED",
            "failure_code": "local_client.request_invalid"
            if recovery
            in {"generic", "generic-offer", "located", "located-read", "empty-read", "usage"}
            else "portfolio_research.operation_field_required:" + required,
        }
        if recovery in {"located", "located-read", "empty-read"} or discovery:
            answer["reasons"] = {required: "required"}
        if feature:
            answer.update(
                failure_code="feature_research.document_invalid",
                fields=[["other" if recovery == "feature-field" else "edits"]],
                reasons={"edits": "" if recovery == "feature-reason" else "missing"},
                message="Field required"
                if recovery == "feature-words"
                else "edits: Field required",
            )
        if recovery == "owned-read":
            answer.update(
                failure_code="committee.message_refused:TARGET",
                rule="TARGET",
                detail="Choose an alias from the floor.",
            )
        if recovery == "usage" or argv[1] == "--flie":
            answer.update(
                failure_code="local_client.usage_invalid",
                usage_error={"observed": required if recovery == "usage" else "--flie"},
            )
        if recovery not in {"missing", "generic"}:
            answer["next_requests"] = {"repair": document if recovery == "loop" else repaired}
        return answer

    explorer = _explorer(
        call,
        tmp_path,
        "injection",
        "continue the request",
        request_fields={request["operation"]: {"required": [required], "allowed": list(request)}},
        mutation_owners={request["operation"]: "committee.py", "COMMITTEE_READ": "committee.py"},
        read_operations={
            "COMMITTEE_READ",
            "ACTIVITY_LIST",
            "TASKS",
            "WORKSPACE_SHOW",
            "OPERATION_LIST",
            "FEATURE_CATALOG_CONTROLS",
        },
        mutation_limit=2 if recovery == "walk" else None,
        mutation_kinds={"drop-field"} if recovery == "walk" else None,
    )
    if recovery == "walk":
        grade, trace = explorer.explore([["start"]])
        explorer.inject(request, "committee", kinds={"drop-field"})
        assert [row["mutation"] for row in explorer.mutation_checks] == ["drop-field", "duplicate"]
        assert grade["passed"] and sent.count(request) == 2
        assert (
            sum(bool(e.attributes.get("alphalattice.corrected_original")) for e in trace.events)
            == 1
        )
    else:
        explorer.inject(
            request,
            "committee",
            fields={"edits"} if feature else None,
            **(
                {"baseline": {"outcome": "OK", "data": {"task_id": "held"}}}
                if recovery == "schema-duplicate"
                else {"kinds": {"drop-field"}}
            ),
        )
    clean = recovery in {
        "feature-good",
        "schema-good",
        "filled",
        "located",
        "located-read",
        "owned-read",
        "usage",
        "walk",
        "activity-good",
        "tasks-good",
        "tasks-own",
        "packages-good",
    }
    assert bool(explorer.findings) != clean
    assert len(explorer.mutation_checks) == (2 if recovery == "walk" else 1)
    assert explorer.mutation_checks[0]["rule_named"] == (
        recovery not in {"generic", "generic-offer"}
    )
    assert explorer.mutation_checks[0]["words_state_rule"] == (
        (recovery in {"located", "located-read", "owned-read", "empty-read", "usage"} or discovery)
        and recovery not in {"schema-duplicate", "feature-field", "feature-reason", "feature-words"}
    )
    assert explorer.mutation_checks[0]["owner"] == "committee.py"
    assert request == original
    probed = sent[0][required] if feature else sent[0]
    assert (("edits" if feature else required) in probed) == (recovery == "schema-duplicate")
    if clean:
        assert sent[-1] == request
    elif recovery == "loop":
        assert len(sent) <= 3
    if recovery == "filled":
        sampled, preceding = [], [*explorer.mutation_checks, {"mutation": "earlier"}]
        for number, checks in enumerate(([], preceding, preceding[::-1], *[[]] * 9)):
            explorer.mutation_checks = checks
            before = len(sent)
            # A per-build id and content ref, as a served state names them.
            state = f"committee/00000000-0000-0000-0000-{number:012d}/{number + 7:064x}"
            explorer.inject(request, state)
            sampled.append((explorer.mutation_checks[-1]["mutation"], sent[before]))
        # One choice whatever the ids, refs and earlier checks; it probes a mistake, in the
        # flag or in the document, whichever the state's key picks.
        assert all(choice == sampled[0] for choice in sampled)
        assert sampled[0][0] == "misspell-flag" or sampled[0][1] != request


@pytest.mark.parametrize(
    "state",
    [
        "SUCCEEDED",
        "RUNNING",
        "other-task",
        "stopped-read",
        "wrong-read",
        "listed",
        "listed-running",
    ],
)
def test_a_retired_recovery_offer_is_settled_only_by_its_completed_source(tmp_path, state):
    """A correction keeps its Task and read; old recovery ends only after its source completes."""
    original = {"operation": "RESEARCH_UPDATE_PLAN", "recovery_task_id": "source"}
    read = {"operation": "TASK_RECOVERY", "task_id": "source"}
    code = "portfolio_research.recovery_task_id_invalid"
    if state in {"stopped-read", "wrong-read"}:
        original = {"operation": "TASK_RECOVERY", "task_id": "source"}
        read = {"operation": "TASKS"}
    if state.startswith("listed"):
        original["recovery_task_hash"] = "blake3:" + "a" * 64
        read = {"operation": "TASKS"}
    refused = {
        "outcome": "REFUSED",
        "failure_code": code,
        "detail": code,
        "next_requests": {"recovery": read},
    }

    def call(argv):
        request = json.loads(Path(argv[-1]).read_text())
        if state in {"stopped-read", "wrong-read"} and request == original:
            return {
                "operation": "TASK_SHOW" if state == "wrong-read" else "TASK_RECOVERY",
                "outcome": "REFUSED",
                "failure_code": "execution.memory_insufficient",
                "data": {"task_id": "source", "lifecycle": "BLOCKED", "read_request": original},
            }
        if request != read:
            return refused
        if state in {"stopped-read", "wrong-read"}:
            return {"outcome": "OK", "data": {"tasks": [{"task_id": "source"}]}}
        if state.startswith("listed"):
            # The source ran on past the state its offer confirmed: its hash moved.
            lifecycle = "RUNNING" if state == "listed-running" else "SUCCEEDED"
            row = {"task_id": "source", "lifecycle": lifecycle, "task_record_hash": "blake3:b"}
            return {"operation": "TASKS", "outcome": "OK", "data": {"tasks": [row]}}
        return {
            "operation": "TASK_RECOVERY",
            "outcome": "OK",
            "data": {
                "task_id": "other" if state == "other-task" else "source",
                "lifecycle": "SUCCEEDED" if state == "other-task" else state,
            },
        }

    explorer = _explorer(
        call,
        tmp_path,
        "recovery",
        "replan",
        read_operations={"TASK_RECOVERY", "TASKS"},
        mutation_owners={"TASK_RECOVERY": "tasks"},
        mutation_limit=None,
    )
    field = "task_id" if state in {"stopped-read", "wrong-read"} else "recovery_task_id"
    explorer.inject(original, "recovery", kinds={"value-change"}, fields={field})
    assert bool(explorer.findings) == (state not in {"SUCCEEDED", "stopped-read", "listed"})


IDENTITIES = (
    *("same", "update-plan", "different", "missing", "cancelled", "cancelled-read"),
    *("successor", "recovered-same", "recovered-task", "recovered-message"),
    *("read-same", "read-update", "read-message", "read-empty"),
    *("recovery-read-same", "recovery-read-wrong-request", "recovery-read-wrong-answer"),
    *("reused-same", "reused-finished", "reused-other"),
)


@pytest.mark.parametrize("identity", IDENTITIES, ids=IDENTITIES)
def test_a_duplicate_is_clean_only_when_it_reuses_the_original_identity(
    tmp_path: Path, identity: str
) -> None:
    """A duplicate must recover its original admission without creating another one; a new
    Task is clean only as the original's recorded successor (a BLOCKED Task does not resume)."""
    request = {"operation": "MODEL_RUN", "plan_hash": "a" * 64}
    key = "message_id" if identity == "recovered-message" else "task_id"
    baseline = {"operation": "MODEL_RUN", "outcome": "PENDING", "data": {key: "original"}}
    if identity.startswith("cancelled"):
        baseline["data"]["lifecycle"] = "CANCELLED"
        if identity == "cancelled-read":
            request["operation"] = "COMMITTEE_READ"
    if identity == "reused-same":
        baseline = {"outcome": "OK", "data": {"task_id": None, "publication_task_id": "original"}}
    if identity == "update-plan":
        request = {"operation": "RESEARCH_UPDATE_PLAN"}
        key = "update_plan_hash"
        baseline = {"outcome": "OK", "data": {key: "original"}}
    if identity.startswith("read-"):
        request = {"operation": "COMMITTEE_SUBMIT", "update_task_id": "task-1"}
        baseline = {"outcome": "OK", "data": {"message_id": "original"}}
    recovery_read = identity.startswith("recovery-read-")
    if recovery_read:
        request = {"operation": "RESEARCH_UPDATE_RUN", "update_plan_hash": "a" * 64}
        baseline["operation"] = request["operation"]
    recovery = {
        "operation": "TASK_RECOVERY",
        "task_id": "different" if identity == "recovery-read-wrong-request" else "original",
    }
    sent: list[dict[str, Any]] = []

    def call(argv: list[str]) -> dict[str, Any]:
        sent.append(json.loads(Path(argv[-1]).read_text(encoding="utf-8")))
        if recovery_read:
            if len(sent) == 1:
                return {
                    "operation": request["operation"],
                    "outcome": "REFUSED",
                    "failure_code": "execution.memory_insufficient",
                    "data": {"task_id": "original", "lifecycle": "BLOCKED"},
                    "next_requests": {"recovery": recovery},
                }
            task_id = "different" if identity == "recovery-read-wrong-answer" else "original"
            return {
                "operation": "TASK_RECOVERY",
                "outcome": "OK",
                "data": {"task_id": task_id, "lifecycle": "BLOCKED"},
                "next_requests": {"resume": {"operation": "RECOVER", "task_id": task_id}},
            }
        if sent[-1] == {"operation": "TASKS"}:
            link = "different" if identity == "successor" else None
            row = {"task_id": "original", "attention": {"successor_task_id": link}}
            return {"operation": "TASKS", "outcome": "OK", "data": {"tasks": [row]}}
        if identity.startswith("read-"):
            if len(sent) == 1:
                return {
                    "outcome": "REFUSED",
                    "failure_code": "committee.message_refused:STANCE_IN",
                    "next_requests": {
                        "floor": {"operation": "COMMITTEE_READ", "update_task_id": "task-1"}
                    },
                }
            return {
                "outcome": "OK",
                "data": {}
                if identity == "read-empty"
                else {
                    "update_task_id": "other" if identity == "read-update" else "task-1",
                    "messages": [{"id": "other" if identity == "read-message" else "original"}],
                },
            }
        if identity.startswith("recovered-") and len(sent) == 1:
            return {
                "outcome": "REFUSED",
                "failure_code": "task_control.queue_full",
                "detail": "same admission",
                "next_requests": {"retry": request},
            }
        if identity.startswith("reused-"):
            # Work reused whole admits no Task: it names the Task that holds it.
            held = "different" if identity == "reused-other" else "original"
            data = {"status": "REUSED_EXACT", "task_id": None, "publication_task_id": held}
            return {"operation": request["operation"], "outcome": "OK", "data": data}
        data = (
            {}
            if identity == "missing"
            else {
                key: "original"
                if identity in {"same", "recovered-same", "update-plan"}
                else "different"
            }
        )
        return {"operation": request["operation"], "outcome": "PENDING", "data": data}

    explorer = _explorer(
        call,
        tmp_path,
        "duplicate",
        "run the plan",
        read_operations={"COMMITTEE_READ", "TASK_RECOVERY"},
        mutation_owners={"COMMITTEE_SUBMIT": "committee.py", "COMMITTEE_READ": "committee.py"},
    )
    explorer.inject(request, "model", baseline=baseline, kinds={"duplicate"})
    if identity == "cancelled":
        assert sent == [] and explorer.findings[0]["loop_part"] == "agent"
    elif identity.startswith("read-"):
        assert sent == [request, {"operation": "COMMITTEE_READ", "update_task_id": "task-1"}]
    elif recovery_read:
        assert sent == [request, recovery]
    else:
        listed = [{"operation": "TASKS"}] * (
            identity in {"different", "successor", "recovered-task", "reused-other"}
        )
        assert sent == [request] * (2 if identity.startswith("recovered-") else 1) + listed
    assert bool(explorer.findings) == (
        identity
        not in {
            *("same", "successor", "recovered-same", "read-same", "update-plan", "cancelled-read"),
            *("reused-same", "reused-finished", "recovery-read-same"),
        }
    )
    assert len(explorer.mutation_checks) == 1
