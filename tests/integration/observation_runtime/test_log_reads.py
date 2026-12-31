"""A workspace's records, read back from the Host's history exactly or refused by name."""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts import telemetry_names as telemetry
from alphalattice.control.observation_runtime.contracts import (
    ObservationAuthority,
    ObservationDraft,
    ObservationRecord,
    ObservationRetentionClass,
    ObservationSensitivity,
)
from alphalattice.control.observation_runtime.log_reads import (
    OBSERVATION_ID,
    TYPE_OF,
    LogObservations,
)
from alphalattice.control.observation_runtime.policy import default_observation_policies
from alphalattice.control.observation_runtime.question_digest import (
    MAXIMUM_DIGEST_BYTES,
    MAXIMUM_QUESTION_INPUT_BYTES,
    ObservedRecovery,
    QuestionScope,
    ResultChecks,
    TerminalResultRef,
)
from alphalattice.control.product_host.composition.evidence_road import EVIDENCE_REVIEW
from alphalattice.control.product_host.composition.result_standing import holdout_reading
from alphalattice.control.product_host.composition.roads import RoadLedger
from alphalattice.control.product_host.composition.workspace_activity import (
    OWN,
    WorkspaceActivity,
    record_of,
    trace_record,
)
from alphalattice.control.workspace_runtime.mutation_gate import WorkspaceMutationGate
from alphalattice.foundation.data_layer import backup, history
from alphalattice.foundation.data_layer.log import envelope
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    RequestProvenance,
)
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest,
)

TEST_SOURCE = "src/alphalattice/control/observation_runtime/log_reads.py"
NOW = datetime(2026, 8, 8, 12, tzinfo=UTC)


@pytest.fixture
def kept(
    tmp_path: Path, recording_history: str
) -> Iterator[tuple[WorkspaceActivity, LogObservations]]:
    """One workspace's activity writing into this process's history, and its reads."""
    activity = WorkspaceActivity(tmp_path, recording_history, WorkspaceMutationGate(), "reads")
    opened = history.opened_log()
    assert opened is not None
    try:
        yield activity, LogObservations(opened[0], recording_history)
    finally:
        activity.close()


def _keep(
    activity: WorkspaceActivity,
    sequence: int,
    *,
    run_id: str = "run-1",
    schema_kind: str = "TaskControlTransition",
    status: str = "RUNNING",
    correlation_ids: tuple[str, ...] = ("foundation-1", "task-1"),
) -> ObservationRecord:
    draft = _draft(sequence, run_id, schema_kind, correlation_ids, {"status": status})
    disposition, record = activity._keep(draft)
    assert disposition == "APPENDED"
    return record


def _draft(
    sequence: int,
    run_id: str,
    schema_kind: str,
    correlation_ids: tuple[str, ...],
    payload: dict[str, object],
) -> ObservationDraft:
    policy = default_observation_policies().policy(schema_kind, 1)
    return ObservationDraft(
        schema_kind=schema_kind,
        schema_version=1,
        occurred_at=NOW + timedelta(seconds=sequence),
        source_kind="TASK_CONTROL",
        source_id="task-1",
        source_sequence=sequence,
        task_id="task-1",
        run_id=run_id,
        stage_id="alpha",
        correlation_ids=correlation_ids,
        authority=ObservationAuthority.TASK_CONTROL_ASSERTION,
        sensitivity=ObservationSensitivity.PUBLIC_SAFE,
        retention_class=ObservationRetentionClass.RUN_OPERATIONAL,
        inline_safe_payload=payload | {"stage_id": "alpha"},
        policy_hash=policy.policy_hash,
    )


def _steps_to_a_call(log: Any, workspace: str) -> list[str]:
    """How SQLite goes through the log's events to find the call behind one row of the feed."""
    asked: list[tuple[str, tuple[Any, ...]]] = []

    def read(sql: str, args: tuple[Any, ...]) -> Any:
        asked.append((sql, args))
        return log.read(sql, args)

    seen: Any = SimpleNamespace(read=read)
    row: Any = SimpleNamespace(
        record=SimpleNamespace(observation_id="1"), trace_id="a" * 32, span_id="b" * 16
    )
    assert LogObservations(seen, workspace).calls([row]) == ({}, {})
    [(sql, args)] = asked
    steps = [step[3] for step in log.read(f"EXPLAIN QUERY PLAN {sql}", args)]
    return [step for step in steps if step.startswith(("SEARCH e", "SCAN e"))]


def _prove_holdout_question(
    kept,
    offset: int,
    operation: str,
    sql: str | None,
    bounds: tuple[str, str] | None,
    other_workspace: bool,
    expected: str,
) -> None:
    """Lap 1c's question can change the current claim without opening any study rows."""
    activity, _reads = kept
    workspace = activity.workspace_id
    asked_at = NOW + timedelta(days=offset)
    opened = history.opened_log()
    assert opened is not None
    log = opened[0]
    trace_id, cli_span, host_span = uuid4().hex, uuid4().hex[:16], uuid4().hex[:16]
    moments = {"occurred_us": int(asked_at.timestamp() * 1_000_000)}
    moments["started_us"] = moments["occurred_us"] - 100
    queried_workspace = "another-research-workspace" if other_workspace else workspace
    if sql is not None:
        log.record(
            telemetry.SPAN_CLI_CALL,
            attrs={
                telemetry.COMMAND: "data ask",
                telemetry.EXIT_CODE: 0,
                telemetry.CALL_INPUTS: json.dumps({"values": {"experience_statement": sql}}),
            },
            phase="completed",
            workspace=queried_workspace,
            trace=trace_id,
            span=cli_span,
            **moments,
        )
    host_attrs = {telemetry.OPERATION: operation}
    if bounds is not None:
        host_attrs |= {
            telemetry.PRICE_READ_TRACKED: "1",
            telemetry.PRICE_READ_FIRST: bounds[0],
            telemetry.PRICE_READ_LAST: bounds[1],
        }
    sequence = log.record(
        telemetry.SPAN_HOST_REQUEST,
        attrs=host_attrs,
        phase="completed",
        workspace=queried_workspace,
        trace=trace_id,
        span=host_span,
        parent_span=cli_span if sql is not None else None,
        **moments,
    )
    [(record_id,)] = log.read("SELECT event_id FROM event WHERE seq = ?", (sequence,))
    recorded = holdout_reading(workspace, (date(2026, 3, 1), date(2026, 3, 31)))
    assert recorded["status"] == expected
    possible = expected == "COULD_HAVE_READ"
    assert recorded.get("record_id") == (record_id if possible else None)
    words: Any = recorded["words"]
    if possible:
        assert recorded["day"] == asked_at.date().isoformat()
        assert all(record_id in line and recorded["day"] in line for line in words.values())
        assert "could have read" in words["en"]
        assert "可能读取" in words["zh-CN"]
    elif expected == "NOT_OPENED":
        assert "show no question" in words["en"]
        assert "没有记录" in words["zh-CN"]
    else:
        assert "cannot tell" in words["en"]
        assert "无法判断" in words["zh-CN"]
    if other_workspace or offset < 0:
        backup.record_data_root_restored(log, moments["started_us"])
        after = holdout_reading(workspace, (date(2026, 3, 1), date(2026, 3, 31)))
        if possible:
            assert after == recorded
        else:
            assert after["status"] == "READING_UNAVAILABLE"
            assert "record_id" not in after


@pytest.mark.proves(
    "observation_runtime.history_reads_answer_exactly_or_refuse",
    "observation_runtime.a_pages_calls_are_read_by_their_traces",
)
@pytest.mark.parametrize(
    ("offset", "operation", "sql", "bounds", "other_workspace", "expected"),
    [
        pytest.param(None, "", None, None, False, "", id="exact-reference"),
        pytest.param(
            -1,
            "DATA_ASK",
            "SELECT day FROM price",
            None,
            False,
            "COULD_HAVE_READ",
            id="before-study",
        ),
        pytest.param(
            0,
            "ANALYZE_LOOK",
            None,
            ("2026-03-01", "2026-03-31"),
            False,
            "COULD_HAVE_READ",
            id="during-study",
        ),
        pytest.param(
            1,
            "DATA_ASK",
            "SELECT day FROM price",
            None,
            False,
            "COULD_HAVE_READ",
            id="after-study",
        ),
        pytest.param(
            1,
            "DATA_ASK",
            "SELECT count(*) FROM price WHERE day BETWEEN DATE '2026-02-01' AND DATE '2026-02-28'",
            None,
            False,
            "READING_UNAVAILABLE",
            id="old-selector-ends-before-the-holdout",
        ),
        pytest.param(
            1,
            "DATA_TAKE",
            None,
            ("2026-02-01", "2026-02-28"),
            False,
            "NOT_OPENED",
            id="ends-the-day-before",
        ),
        pytest.param(
            1,
            "ANALYZE_TABLE",
            None,
            ("2026-03-01", "2026-03-31"),
            False,
            "COULD_HAVE_READ",
            id="agent-table",
        ),
        pytest.param(
            1, "DATA_TAKE", None, None, False, "READING_UNAVAILABLE", id="no-kept-selector"
        ),
        pytest.param(
            1, "DATA_ASK", "SELECT day FROM price", None, True, "NOT_OPENED", id="another-workspace"
        ),
    ],
)
def test_a_correlated_read_follows_its_run_schema_and_whole_handle(
    kept,
    offset: int | None,
    operation: str,
    sql: str | None,
    bounds: tuple[str, str] | None,
    other_workspace: bool,
    expected: str,
) -> None:
    """An exact link follows no prefix, payload, other run or schema; a record's id is the id of
    the event that keeps it, and read by it the record is the one kept, a public *_token field
    included; a credential in one, and a kind the history keeps no event for, are refused."""
    if offset is not None:
        _prove_holdout_question(kept, offset, operation, sql, bounds, other_workspace, expected)
        return
    activity, reads = kept
    opened = history.opened_log()
    assert opened is not None
    assert reads.calls(reads.observations_after(None, limit=1).items) == ({}, {})  # no event yet
    through_the_trace = "SEARCH e USING INDEX event_trace (trace_id=?)"
    assert _steps_to_a_call(*opened) == [through_the_trace] * 2  # the workspace's index is the log
    handle = 'answer-"quoted"-\\handle'
    exact = _keep(activity, 1, correlation_ids=(handle,))
    _keep(activity, 2, run_id="other-run", correlation_ids=(handle,))
    _keep(activity, 3, correlation_ids=(handle + "-later",))
    _keep(activity, 4, status=handle, correlation_ids=())
    with pytest.raises(ValueError, match=r"^observation\.payload_not_admitted$"):
        _keep(activity, 5, schema_kind="TaskCommandObserved", correlation_ids=(handle,))
    assert reads.unique_correlated_observation("run-1", "TaskControlTransition", handle) == exact
    assert reads.read(exact.observation_id) == exact
    assert OBSERVATION_ID.fullmatch(exact.observation_id)  # the log's event id, not a hash
    for selectors in (
        ("missing-run", "TaskControlTransition", handle),
        ("run-1", "TaskCommandObserved", handle),
        ("run-1", "TaskControlTransition", "answer-"),
        ("run-1", "TaskControlTransition", "missing-answer"),
    ):
        assert reads.unique_correlated_observation(*selectors) is None
    with pytest.raises(ValueError, match=r"^observation\.tampered$"):
        reads.read("0" * 64)  # no record has that id: refused as the ledger refused it
    tokens = {"case_token": "ab" * 32, "session_token": "member-session-1"}  # public, by policy
    named = _draft(6, "run-1", "TaskControlTransition", (), {"subject": tokens})
    kept_by = trace_record(
        named, NOW, {}, activity.workspace_id
    )  # the name rule reads them as keys
    assert kept_by is not None
    assert reads.read(kept_by) == record_of(named, NOW, kept_by)  # whole, through its text
    enveloped = _draft(8, "run-1", "TaskControlTransition", (), {"status": "DONE"})
    envelope = {  # as rows written before the envelope retired keep it: read past, never refused
        "kind": "ObservationEnvelope",
        "schema_kind": "TaskControlTransition",
        "schema_version": 1,
        "sensitivity": "PUBLIC_SAFE",
        "payload_hash": "a" * 64,
        "policy_hash": "b" * 64,
        "payload_ref": None,
        "availability": "AVAILABLE",
        "observation_id": "c" * 64,
        "supersedes_observation_id": None,
    }
    own = enveloped.model_dump(mode="json", include=set(OWN)) | {"observed_at": NOW.isoformat()}
    payload = dict(enveloped.inline_safe_payload or {})
    older = history.fact(
        TYPE_OF["TaskControlTransition"],
        payload | {"observation": own | envelope},
        workspace=activity.workspace_id,
    )
    assert reads.read(older) == record_of(enveloped, NOW, older)
    key = {"session_token": "sk-" + "a" * 24}  # a credential's shape, which the log refuses
    held = _draft(7, "run-1", "TaskControlTransition", (), {"subject": key})
    with pytest.raises(DataError, match="credential"):
        trace_record(held, NOW, {}, activity.workspace_id)
    legacy = history.finish(
        None,
        "product.operation",
        {
            "operation": "STRATEGY_DEACTIVATE",
            "caller": "HUMAN",
            "status": "DEACTIVATED",
            "subject": {"strategy_package_id": "legacy-package"},
        },
        failed=False,
        workspace=activity.workspace_id,
    )
    stop = reads.strategy_stop("legacy-package")
    assert stop is not None and stop.record_id == legacy and stop.reason is None
    assert reads.strategy_stop_reasons(("legacy-package",)) == {}


@pytest.mark.proves("observation_runtime.history_reads_answer_exactly_or_refuse")
@pytest.mark.parametrize(
    ("selectors", "code"),
    [
        pytest.param(("run-1", "TaskControlTransition", "task-1"), "ambiguous", id="reused"),
        pytest.param(("", "schema", "correlation"), "selector_invalid", id="no-run"),
        pytest.param(("run", "", "correlation"), "selector_invalid", id="no-schema"),
        pytest.param(("run", "schema", ""), "selector_invalid", id="no-handle"),
    ],
)
def test_a_correlated_read_refuses_two_matches_and_empty_selectors(
    kept, selectors: tuple[str, str, str], code: str
) -> None:
    """A reused handle selects neither record, and an empty selector is refused by name."""
    activity, reads = kept
    for sequence in (1, 2, 3):
        _keep(activity, sequence)
    with pytest.raises(ValueError, match=rf"^observation\.correlation_{code}$"):
        reads.unique_correlated_observation(*selectors)


def _operation(activity, request, answer=None) -> str:
    """Record the spans and returns through the live Host observer."""
    span = activity.entered(request, caller="INSTALLED_AGENT")
    assert span is not None
    if answer is not None:
        activity.returned(span, answer)
    log = history.opened_log()
    assert log is not None
    rows = log[0].read(
        "SELECT event_id FROM event WHERE workspace_id=? "
        "AND json_extract(attrs, '$.operation_ref')=? ORDER BY seq DESC LIMIT 1",
        (activity.workspace_id, span.operation_ref),
    )
    assert len(rows) == 1, activity.observer_state()
    return str(rows[0][0])


@pytest.mark.proves("observation_runtime.history_reads_answer_exactly_or_refuse")
@pytest.mark.parametrize(
    ("kind", "outcome", "ceiling"),
    [
        pytest.param("FIRST_USE", "COMPLETE", None, id="first-use"),
        pytest.param("DAILY", "COMPLETE", None, id="daily"),
        pytest.param("REVIEW", "COMPLETE", None, id="standalone-review"),
        pytest.param("GOAL", "FAILED", None, id="failed-goal"),
        pytest.param("DAILY", "COMPLETE", "bytes", id="real-byte-ceiling"),
    ],
)
def test_a_question_digest_reads_its_anchors_and_only_its_confirmed_work(
    kept, kind, outcome, ceiling
) -> None:
    """A closed question includes the Host's own facts, with Daily's exact held Task."""
    activity, reads = kept
    workspace = activity.workspace_id
    question, other, task = (str(UUID(int=i)) for i in (1, 2, 3))
    session = "shared-session"
    goal = question if kind in ("FIRST_USE", "GOAL") else str(UUID(int=5))
    token = REQUEST_PROVENANCE.set(RequestProvenance(vendor="codex", session=session, goal_id=goal))
    log = history.opened_log()
    assert log is not None
    facts = log[0]
    roads = RoadLedger(workspace, lambda: facts)

    def task_request(operation, identity):
        return PortfolioResearchOperationRequest(operation, task_id=UUID(identity))

    def road_anchor(kind):
        return str(
            facts.read(
                "SELECT event_id FROM event WHERE workspace_id=? AND subject_id=? AND type=?",
                (workspace, question, kind),
            )[0][0]
        )

    try:
        if kind == "DAILY":
            roads.approve(
                EVIDENCE_REVIEW,
                {"update_task_id": task},
                caller="INSTALLED_AGENT",
                wake=None,
                requester={"agent_session": session, "goal_id": goal},
                road_id=question,
            )
            start = road_anchor("road.approved")
            road = roads.read(question)
            assert road is not None
            task_ids = (road.inputs["update_task_id"],)
        else:
            owner = question if kind == "REVIEW" else task
            start = _operation(activity, task_request("CANCEL", owner))
            task_ids = (owner,)

        if kind == "DAILY":
            # Same Goal and Session in an interleaved sibling review. The update is only an input.
            same_update = PortfolioResearchOperationRequest(
                "EVIDENCE_PREPARE",
                update_task_id=UUID(task),
            )
            _operation(
                activity,
                same_update,
                {
                    "status": "REFUSED",
                    "failure_code": "task_control.task_not_found",
                    "task_id": other,
                },
            )
            # Enough unscoped traffic to displace all work if LIMIT runs before scope admission.
            foreign = envelope(
                "product.operation",
                attrs={
                    "operation": "CANCEL",
                    "caller": "INSTALLED_AGENT",
                    "subject": {"goal_id": goal, "task_id": other},
                },
                workspace=workspace,
            )
            if ceiling is None:
                for ordinal in range(100, 21_100):
                    facts.append(
                        foreign
                        | {
                            "event_id": str(UUID(int=ordinal)),
                            "phase": "started",
                            "span_id": f"{ordinal:016x}",
                        }
                    )
        revise = kind == "FIRST_USE"
        recovery_request = (
            {"operation": "GOAL_REVISE", "goal_id": question}
            if revise
            else {"operation": "REPORT", "result_hash": "a" * 64}
        )
        action = "REVISE_THE_GOAL" if revise else "READ_REPORT"
        refusal = _operation(
            activity,
            task_request("CANCEL", task_ids[0]),
            {
                "status": "REFUSED",
                "task_id": task_ids[0],
                "failure_code": "task_control.task_not_found",
                "next_action": action,
                "next_requests": {"recovery": recovery_request},
            },
        )
        offer = ()
        if revise:
            revision = _operation(
                activity,
                PortfolioResearchOperationRequest(
                    "GOAL_REVISE",
                    goal_id=UUID(question),
                    goal_declaration={},
                    change_reason="Revise the closed question fixture",
                ),
            )
            offer = (ObservedRecovery(refusal, "GOAL_REVISE", ("goal", question), revision),)
        measured = _operation(
            activity,
            task_request("CANCEL", task_ids[0]),
            {"status": "DONE"},
        )
        in_flight = _operation(activity, task_request("CANCEL", task_ids[0]))
        if ceiling == "bytes":
            # Exercise the real 8 MiB bound with typed projection rows that fit the log's attrs.
            large = envelope(
                "product.operation",
                attrs={
                    "operation": "CANCEL",
                    "caller": "INSTALLED_AGENT",
                    "subject": {"task_id": task},
                    "request_fields": ["task_id"] * 360,
                },
                workspace=workspace,
            )
            for ordinal in range(3_000):
                facts.append(
                    large
                    | {
                        "event_id": str(UUID(int=ordinal + 30_000)),
                        "phase": "started",
                        "span_id": f"{ordinal + 30_000:016x}",
                    }
                )
        if kind == "DAILY":
            roads.ended(question, "ENDED", {"status": "REVIEW_PUBLISHED"})
            end = road_anchor("road.ended")
        else:
            end = _operation(
                activity,
                task_request("CANCEL", task_ids[0]),
                {"status": outcome},
            )
    finally:
        REQUEST_PROVENANCE.reset(token)

    maximum = 2**63 - 1
    scope = QuestionScope(
        kind,
        question,
        start,
        end,
        outcome,
        task_ids=task_ids,
        goal_id=goal,
        lead_session=session,
        advice_coverage_complete=True,
        recovery_offers=offer,
        result_ref=TerminalResultRef("update" if kind == "DAILY" else "review", "a" * 128),
        result=ResultChecks(
            published=outcome == "COMPLETE",
            cited=maximum,
            uncited=maximum,
            unresolved_citations=maximum,
        ),
    )
    encoded = reads.question_digest(scope)
    digest = json.loads(encoded)
    assert len(encoded) <= MAXIMUM_DIGEST_BYTES
    assert digest["question"]["result_ref"]["reference"] == "a" * 128
    assert digest["question"]["outcome"] == outcome
    assert digest["result"]["cited"] == digest["result"]["uncited"] == maximum
    if ceiling:
        assert digest["coverage"]["limited"] is True
        assert digest["coverage"]["typed_input_bytes"] >= MAXIMUM_QUESTION_INPUT_BYTES - 8192
        assert digest["coverage"]["typed_input_bytes"] <= MAXIMUM_QUESTION_INPUT_BYTES
        assert "calls" not in digest and "causes" not in digest and "repeats" not in digest
        assert digest["observed_calls"]["host"] >= 2
        return
    assert encoded == reads.question_digest(scope)
    [recovery] = digest["refusals"]["rows"]
    assert (recovery["code"], recovery["advice"], recovery["evidence"]) == (
        "task_control.task_not_found",
        "TAKEN" if revise else "UNOBSERVED",
        refusal,
    )
    assert recovery["action"] == action
    assert recovery["attempt"] == (offer[0].attempt_id if offer else None)
    assert recovery["recovery_result"] is None
    assert digest["calls"]["host"] == (2 if kind == "DAILY" else 3)
    critical = digest["critical_path"]["rows"]
    assert any(row.get("evidence") in {measured, refusal} for row in critical)
    assert sum(row["seconds"] for row in critical) == pytest.approx(digest["wall_seconds"])
    pending = [row for row in digest["stages"]["rows"] if row.get("state") == "IN_FLIGHT"]
    if revise:
        assert {row["key"]: row["evidence"] for row in pending} == {
            "host:CANCEL": in_flight,
            "host:GOAL_REVISE": revision,
        }
        pending = [row for row in pending if row["key"] == "host:CANCEL"]
    assert pending == [
        {
            "key": "host:CANCEL",
            "seconds": None,
            "state": "IN_FLIGHT",
            "count": 1,
            "evidence": in_flight,
        }
    ]
    with pytest.raises(ValueError, match=r"^observation\.question_open$"):
        reads.question_digest(replace(scope, terminal_id=None, outcome="OPEN"))
    with pytest.raises(ValueError, match=r"^observation\.question_trace_unavailable$"):
        reads.question_digest(replace(scope, opening_id=None, terminal_id=None))
    with pytest.raises(ValueError, match=r"^observation\.question_scope_invalid$"):
        reads.question_digest(replace(scope, question_id=other))
    with pytest.raises(ValueError, match=r"^observation\.question_scope_invalid$"):
        reads.question_digest(replace(scope, terminal_id=str(UUID(int=4))))
