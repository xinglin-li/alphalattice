from __future__ import annotations

import json
import multiprocessing
import sqlite3
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from contextlib import contextmanager, nullcontext
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from threading import Event, Lock, Thread, get_ident
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from pydantic import BaseModel, ValidationError, model_validator

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.domain_contracts.project_layout import runtime_json
from alphalattice.capabilities.domain_contracts.sealing import scoped_payload_digest
from alphalattice.capabilities.domain_contracts.spans import active_ledger
from alphalattice.control.product_host.composition.application_session import (
    WorkspaceApplicationSession,
)
from alphalattice.control.product_host.composition.task_recovery import (
    build_task_recovery_view,
)
from alphalattice.control.task_control import child, contracts, queue
from alphalattice.control.task_control.contracts import (
    FAILURE_CODE_MAX_LENGTH,
    ResearchGoal,
    ResearchPlan,
    StageFailureCause,
    TaskEvidence,
    TaskInputEnvelope,
    TaskLifecycle,
    TaskRecord,
    TaskSafeProjection,
    TaskStageReceipt,
    TaskStartRefused,
    WorkItemLifecycle,
    WorkItemState,
    failure_code_from,
)
from alphalattice.control.task_control.queue import (
    FIRST_DAY_TASKS_WAITING,
    read_queue_setting,
    waiting_places,
    write_queue_setting,
)
from alphalattice.control.task_control.registry import (
    DuckDbTaskControlRegistry,
    TaskAdmission,
    TaskBoardSnapshot,
    TaskQueueFull,
    TaskQueueHeadAuthorityError,
    TaskRecordAuthorityError,
    TaskTransitionRejected,
    TaskVersionStale,
    resolve_task_control_database,
)
from alphalattice.control.task_control.runner import (
    StageDisposition,
    StageExecutionResult,
    TaskControlRunner,
    TaskHeartbeatReadout,
    task_last_seen,
)
from alphalattice.control.workspace_runtime.mutation_gate import WorkspaceMutationGate
from alphalattice.control.workspace_runtime.verified_facts import VerifiedRun
from alphalattice.foundation.data_layer import history
from alphalattice.interface.local_application.dispatcher import (
    CANCEL_REAIM_LIMIT,
    CommandAdmission,
    LocalBackgroundDispatcher,
    TaskVersionMovedError,
)
from alphalattice.kernel.resources import (
    ResourceAmounts,
    ResourceLease,
    ResourceLeftOpen,
    register_task_resource,
    task_resource_lifetime,
    use_resource_lease,
)
from tests.workspace_task_runner.task_control_support import (
    FixtureTaskAdapter as _FixtureTaskAdapter,
)
from tests.workspace_task_runner.task_control_support import (
    compatibility,
    complete_stage,
    digest,
    set_tasks_waiting,
    task_contract,
    work_item,
)


def test_registry_owns_queue_work_board_receipts_and_projection(tmp_path: Path) -> None:
    now = datetime(2026, 8, 5, 14, tzinfo=UTC)
    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
    )
    envelope, goal, plan = task_contract()
    admission = registry.admit(input_envelope=envelope, goal=goal, plan=plan, observed_at=now)
    duplicate = registry.admit(input_envelope=envelope, goal=goal, plan=plan, observed_at=now)
    assert duplicate.duplicate_active is True
    assert duplicate.record.task_id == admission.record.task_id

    worker_id = uuid4()
    with pytest.raises(TaskTransitionRejected, match="queued_task_identity_mismatch"):
        registry.start_next(
            compatibility=compatibility(plan),
            worker_instance_id=worker_id,
            observed_at=now,
            expected_task_id=uuid4(),
        )
    assert registry.task(admission.record.task_id) == admission.record
    runner = TaskControlRunner(
        registry=registry, adapters={}, runtime_path=str(tmp_path / "checkpoints.sqlite")
    )
    try:
        with pytest.raises(ValueError, match="queued_task_identity_mismatch"):
            runner.run_next(expected_task_id=uuid4())
    finally:
        runner.close()

    assert registry.task(admission.record.task_id) == admission.record
    started = registry.start_next(
        compatibility=compatibility(plan),
        worker_instance_id=worker_id,
        observed_at=now + timedelta(seconds=1),
        expected_task_id=admission.record.task_id,
    )
    assert started is not None
    task, execution = started
    assert task.lifecycle is TaskLifecycle.RUNNING
    with pytest.raises(TaskTransitionRejected, match="dependency"):
        registry.begin_work_item(
            task_id=task.task_id,
            execution_id=execution.execution_id,
            stage_id="publish_result",
            observed_at=now + timedelta(seconds=2),
        )

    task = complete_stage(
        registry,
        task_id=task.task_id,
        execution_id=execution.execution_id,
        stage_id="resolve_inputs",
        evidence_kind="input_binding",
        now=now + timedelta(seconds=3),
    )
    assert task.lifecycle is TaskLifecycle.RUNNING
    task = complete_stage(
        registry,
        task_id=task.task_id,
        execution_id=execution.execution_id,
        stage_id="publish_result",
        evidence_kind="screening_report",
        now=now + timedelta(seconds=6),
    )
    assert task.lifecycle is TaskLifecycle.SUCCEEDED
    assert all(
        item.lifecycle is WorkItemLifecycle.VERIFIED for item in registry.work_items(task.task_id)
    )
    projection = registry.safe_projection(task.task_id)
    assert projection.verified_stage_count == projection.total_stage_count == 2
    assert projection.cancel_available is False
    assert len(registry.stage_receipts(task.task_id)) == 2
    with pytest.raises(TaskTransitionRejected, match="terminal task cannot be cancelled"):
        registry.request_cancel(
            task_id=task.task_id,
            expected_task_hash=task.record_hash,
            observed_at=now + timedelta(seconds=10),
        )


def _rows(connection, table: str) -> list[tuple[object, ...]]:
    """Every row of a log table, in one order."""
    return sorted((tuple(row) for row in connection.execute(f"SELECT * FROM {table}")), key=repr)


@pytest.mark.parametrize("damaged", ("queue-head", "execution"))
def test_projection_collection_keeps_queue_head_failure_out_of_requested_task_refusal(
    tmp_path: Path, damaged: str
) -> None:
    """Rebuild a page as one read and preserve queue and Task refusal ownership."""
    now = datetime(2026, 8, 5, 14, tzinfo=UTC)
    set_tasks_waiting(tmp_path, 2, now)
    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
    )
    head_envelope, head_goal, head_plan = task_contract(salt="broken-queue-head")
    head = registry.admit(
        input_envelope=head_envelope,
        goal=head_goal,
        plan=head_plan,
        observed_at=now,
    ).record
    peer_envelope, peer_goal, peer_plan = task_contract(salt="healthy-cache-miss")
    peer = registry.admit(
        input_envelope=peer_envelope,
        goal=peer_goal,
        plan=peer_plan,
        observed_at=now + timedelta(seconds=1),
    ).record
    task_ids = [peer.task_id, head.task_id]
    with history.held().unit() as connection:
        connection.execute(
            "DELETE FROM workspace_task_projection WHERE task_id IN (?, ?)",
            [str(task_id) for task_id in task_ids],
        )
    statements: list[str] = []
    with history.held().reading() as connection:
        connection.set_trace_callback(statements.append)
        try:
            rebuilt = registry.projection_collection(task_ids)
        finally:
            connection.set_trace_callback(None)
    assert [projection.task_id for projection in rebuilt.projections] == sorted(task_ids)
    assert rebuilt.refused_task_ids == ()
    selects = [
        " ".join(sql.upper().split())
        for sql in statements
        if sql.lstrip().upper().startswith("SELECT")
    ]
    assert sum("FROM WORKSPACE_TASK_WORK_ITEM" in sql for sql in selects) == 1
    assert sum("FROM WORKSPACE_TASK_STAGE_RECEIPT" in sql for sql in selects) == 1

    if damaged == "execution":
        assert (
            registry.start_next(
                compatibility=compatibility(head_plan), worker_instance_id=uuid4(), observed_at=now
            )
            is not None
        )
        with history.held().unit() as connection:  # Plant damage beyond the normal writer.
            connection.execute("DROP TRIGGER event_text_no_update")
            connection.execute(
                "UPDATE event_text SET text = '{}' WHERE seq IN ("
                "SELECT seq FROM event WHERE type = 'execution.started' AND subject_id = ?)",
                [str(head.task_id)],
            )
            connection.execute(
                "DELETE FROM workspace_task_projection WHERE task_id IN (?, ?)",
                [str(task_id) for task_id in task_ids],
            )
        rebuilt = registry.projection_collection(task_ids)
        assert tuple(projection.task_id for projection in rebuilt.projections) == (peer.task_id,)
        assert rebuilt.refused_task_ids == (head.task_id,)
        return

    with history.held().unit() as connection:  # a damaged row, written past its events
        connection.execute(
            "UPDATE task SET record_json = '{}' WHERE task_id = ?",
            [str(head.task_id)],
        )
        connection.execute(
            "DELETE FROM workspace_task_projection WHERE task_id = ?", [str(peer.task_id)]
        )

    with pytest.raises(
        TaskQueueHeadAuthorityError, match="database_authority_unreadable"
    ) as raised:
        registry.projection_collection([peer.task_id])
    assert raised.value.task_id == str(head.task_id)


@pytest.mark.parametrize("damage", ["not-a-record", "different-canonical-id"])
def test_canonical_task_collection_keeps_peers_but_complete_authority_refuses(
    tmp_path: Path, damage: str
) -> None:
    """damaged canonical authority is named, never discarded as an absent Task."""
    now = datetime(2026, 10, 4, 6, tzinfo=UTC)
    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
    )
    write_queue_setting(tmp_path / "runtime", "4", chosen_by="HUMAN", chosen_at=now)
    records = []
    for index in range(3):
        envelope, goal, plan = task_contract(salt=f"canonical-collection-{index}")
        records.append(
            registry.admit(
                input_envelope=envelope,
                goal=goal,
                plan=plan,
                observed_at=now + timedelta(seconds=index),
            ).record
        )
    first, damaged, last = records
    # Warm the complete answer too: an external record change must invalidate it.
    assert registry.tasks() == tuple(records)
    assert registry.task(damaged.task_id) == damaged
    assert registry.task_with_work_items(damaged.task_id)[0] == damaged
    alien = TaskRecord.from_identity(
        **{**damaged.model_dump(exclude={"record_hash"}), "task_id": uuid4()}
    )
    replacement = "{}" if damage == "not-a-record" else alien.model_dump_json()
    with history.held().unit() as connection:  # a damaged row, written past its events
        connection.execute(
            "UPDATE task SET record_json = ? WHERE task_id = ?",
            [replacement, str(damaged.task_id)],
        )
        before = connection.execute(
            "SELECT task_id, record_json FROM workspace_task ORDER BY admission_sequence"
        ).fetchall()

    batch = registry.record_collection()
    assert batch.records == (first, last)
    assert batch.refused_task_ids == (str(damaged.task_id),)
    assert str(alien.task_id) not in batch.refused_task_ids
    for read in (
        registry.tasks,
        lambda: registry.task(damaged.task_id),
        lambda: registry.task_with_work_items(damaged.task_id),
        lambda: registry.read_existing_tasks(registry.database_path),
        registry.active_task,
    ):
        with pytest.raises(
            TaskRecordAuthorityError, match="database_authority_unreadable"
        ) as raised:
            read()
        assert raised.value.refused_task_ids == (str(damaged.task_id),)
    # A confirmation for the stored Task never cancels an alien canonical identity.
    with pytest.raises(TaskRecordAuthorityError, match="database_authority_unreadable") as raised:
        registry.request_cancel(
            task_id=damaged.task_id,
            expected_task_hash=damaged.record_hash,
            observed_at=now + timedelta(minutes=1),
        )
    assert raised.value.refused_task_ids == (str(damaged.task_id),)
    with history.held().reading() as connection:
        assert (
            connection.execute(
                "SELECT task_id, record_json FROM workspace_task ORDER BY admission_sequence"
            ).fetchall()
            == before
        )


@pytest.mark.parametrize(
    "damage", ["not-a-record", "different-canonical-id", "terminal-missing-hash"]
)
def test_canonical_task_damage_refuses_admission_start_and_writer_reconciliation(
    tmp_path: Path, damage: str
) -> None:
    """filtered SQL consumers keep the same stored-identity authority boundary."""
    now = datetime(2026, 10, 4, 6, tzinfo=UTC)
    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
    )
    write_queue_setting(tmp_path / "runtime", "4", chosen_by="HUMAN", chosen_at=now)
    envelope, goal, plan = task_contract(salt="damaged-queued-authority")
    damaged = registry.admit(input_envelope=envelope, goal=goal, plan=plan, observed_at=now).record
    peer_envelope, peer_goal, peer_plan = task_contract(salt="readable-queued-authority")
    peer = registry.admit(
        input_envelope=peer_envelope,
        goal=peer_goal,
        plan=peer_plan,
        observed_at=now + timedelta(seconds=1),
    ).record
    if damage == "terminal-missing-hash":
        damaged, _command = registry.request_cancel(
            task_id=damaged.task_id,
            expected_task_hash=damaged.record_hash,
            observed_at=now + timedelta(seconds=2),
        )
        assert damaged.lifecycle is TaskLifecycle.CANCELLED
        assert registry.safe_projection(damaged.task_id).task_record_hash == damaged.record_hash
    alien = TaskRecord.from_identity(
        **{**damaged.model_dump(exclude={"record_hash"}), "task_id": uuid4()}
    )
    replacement = {
        "not-a-record": "[]",
        "different-canonical-id": alien.model_dump_json(),
        "terminal-missing-hash": "{}",
    }[damage]
    tables = (
        "workspace_task",
        "workspace_task_work_item",
        "workspace_task_execution",
        "workspace_task_command",
        "workspace_task_event",
        "workspace_task_projection",
        "workspace_task_stage_receipt",
    )
    with history.held().unit() as connection:  # a damaged row, written past its events
        if damage == "terminal-missing-hash":
            # An existing current projection must not hide a missing canonical hash.
            assert tuple(
                connection.execute(
                    "SELECT task_record_hash FROM workspace_task_projection WHERE task_id = ?",
                    [str(damaged.task_id)],
                ).fetchone()
            ) == (damaged.record_hash,)
        connection.execute(
            "UPDATE task SET record_json = ? WHERE task_id = ?",
            [replacement, str(damaged.task_id)],
        )
        before = {table: _rows(connection, table) for table in tables}

    # Duplicate admission, version-confirmed start and writer reconciliation all read
    # filtered canonical rows directly. The legacy start has the same identity obligation.
    actions = (
        lambda: registry.admit(input_envelope=envelope, goal=goal, plan=plan, observed_at=now),
        lambda: registry.start_next(
            compatibility=compatibility(plan),
            worker_instance_id=uuid4(),
            observed_at=now + timedelta(seconds=2),
            expected_task_id=damaged.task_id,
            expected_task_hash=damaged.record_hash,
        ),
        lambda: registry.start_next(
            compatibility=compatibility(plan),
            worker_instance_id=uuid4(),
            observed_at=now + timedelta(seconds=2),
        ),
        lambda: registry.reconcile_after_writer_acquisition(observed_at=now + timedelta(seconds=2)),
    )
    if damage == "terminal-missing-hash":
        # Terminal rows are outside duplicate admission/start; reconciliation owns their hash.
        actions = actions[-1:]
    for action in actions:
        with pytest.raises(
            TaskRecordAuthorityError, match="database_authority_unreadable"
        ) as raised:
            action()
        assert raised.value.refused_task_ids == (str(damaged.task_id),)
        assert str(alien.task_id) not in raised.value.refused_task_ids
    assert registry.record_collection().records == (peer,)
    with history.held().reading() as connection:
        assert {table: _rows(connection, table) for table in tables} == before


def test_canonical_task_collection_does_not_turn_a_store_failure_into_empty_rows(
    tmp_path: Path, monkeypatch
) -> None:
    """row isolation does not make an unreadable whole store look empty."""
    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
    )

    def unavailable(*_args):
        raise OSError("the Task store cannot be read")

    monkeypatch.setattr("alphalattice.control.task_control.registry.held", unavailable)
    with pytest.raises(OSError, match="Task store cannot be read"):
        registry.record_collection()


def test_board_snapshot_keeps_many_references_and_a_confirmed_version_binds_at_the_start(
    tmp_path: Path,
) -> None:
    """Board snapshot keeps many references and a confirmed version binds at the start."""

    now = datetime(2026, 9, 15, 9, tzinfo=UTC)
    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
    )
    envelope, goal, plan = task_contract(salt="seventeen")
    task_id = registry.admit(
        input_envelope=envelope, goal=goal, plan=plan, observed_at=now
    ).record.task_id
    worker_id = uuid4()
    started = registry.start_next(
        compatibility=compatibility(plan),
        worker_instance_id=worker_id,
        observed_at=now,
        expected_task_id=task_id,
    )
    assert started is not None
    _task, execution = started
    item = registry.begin_work_item(
        task_id=task_id,
        execution_id=execution.execution_id,
        stage_id="resolve_inputs",
        observed_at=now + timedelta(seconds=1),
    )
    evidence = tuple(
        TaskEvidence(
            evidence_kind="input_binding",
            reference=f"playpen://task-evidence/resolve_inputs/{index:02d}",
            content_hash=digest(f"resolve_inputs-{index}"),
        )
        for index in range(17)
    )
    registry.mark_ready(
        task_id=task_id,
        execution_id=execution.execution_id,
        stage_id="resolve_inputs",
        evidence=evidence,
        observed_at=now + timedelta(seconds=2),
    )
    definition = next(v for v in plan.work_items if v.stage_id == "resolve_inputs")
    registry.verify_work_item(
        TaskStageReceipt.from_identity(
            receipt_id=uuid4(),
            task_id=task_id,
            execution_id=execution.execution_id,
            stage_id="resolve_inputs",
            work_item_definition_hash=item.definition_hash,
            verifier_id=definition.verifier_id,
            evidence=evidence,
            status="VERIFIED",
            failure_code=None,
            observed_at=now + timedelta(seconds=3),
        )
    )
    interrupted = registry.mark_recovery_required(
        task_id=task_id,
        failure_code="TASK_EXECUTION_INTERRUPTED",
        observed_at=now + timedelta(seconds=4),
    )
    version_a = interrupted.record_hash

    snapshot = registry.board(task_id)
    assert isinstance(snapshot, TaskBoardSnapshot)
    assert snapshot.task.record_hash == snapshot.projection.task_record_hash == version_a
    assert snapshot.execution is not None and snapshot.execution.task_id == task_id
    assert len(snapshot.projection.artifact_refs) == 16, "the projection's own contract"
    (verified,) = [v for v in snapshot.work_items if v.lifecycle is WorkItemLifecycle.VERIFIED]
    assert len(verified.evidence) == 17
    view = build_task_recovery_view(
        snapshot=snapshot,
        running=False,
        worker_failure=None,
        heartbeats=TaskHeartbeatReadout(signals=(), unreadable=()),
        recoverable_kinds=frozenset({"factor_research"}),
        observed_at=now + timedelta(seconds=5),
        replans={},
    )
    stage = next(s for s in view.stages if s.stage_id == "resolve_inputs")
    assert stage.evidence_count == len(stage.evidence) == 17
    assert set(view.artifact_refs) < set(stage.evidence) and len(view.artifact_refs) == 16
    assert view.verified_stage_count == 1 and view.lifecycle == "RECOVERY_REQUIRED"
    assert view.execution_binding_hash == execution.compatibility.compatibility_hash
    assert view.guardian is None and view.model_facts == "NOT_OBSERVED"
    assert view.task_record_hash == version_a
    # A projection carrying seventeen references, as another owner may publish it, builds too.
    wide = snapshot.projection.model_copy(update={"artifact_refs": tuple(stage.evidence)})
    wide = TaskSafeProjection.from_identity(
        **wide.model_dump(exclude={"projection_hash"}),
    )
    assert len(wide.artifact_refs) == 17
    widened = build_task_recovery_view(
        snapshot=TaskBoardSnapshot(
            task=snapshot.task,
            work_items=snapshot.work_items,
            execution=snapshot.execution,
            projection=wide,
        ),
        running=False,
        worker_failure=None,
        heartbeats=TaskHeartbeatReadout(signals=(), unreadable=()),
        recoverable_kinds=frozenset(),
        observed_at=now + timedelta(seconds=5),
        replans={},
    )
    assert len(widened.artifact_refs) == 17

    # The Task moves (another actor's versionless recovery starts it); a recovery confirmed
    # against A is refused at the transaction, and so is a cancel confirmed against A.
    moved, _execution = registry.restart_recovery(
        task_id=task_id,
        compatibility=compatibility(plan),
        worker_instance_id=worker_id,
        observed_at=now + timedelta(seconds=6),
    )
    assert moved.lifecycle is TaskLifecycle.RUNNING and moved.record_hash != version_a
    registry.mark_recovery_required(
        task_id=task_id,
        failure_code="TASK_EXECUTION_INTERRUPTED",
        observed_at=now + timedelta(seconds=7),
    )
    version_b = registry.task(task_id).record_hash
    with pytest.raises(TaskVersionStale, match=r"task_control.recovery_version_stale"):
        registry.restart_recovery(
            task_id=task_id,
            compatibility=compatibility(plan),
            worker_instance_id=worker_id,
            observed_at=now + timedelta(seconds=8),
            expected_task_hash=version_a,
        )
    assert registry.task(task_id).record_hash == version_b, "nothing was started"
    with pytest.raises(TaskVersionStale, match="stale task version"):
        registry.request_cancel(
            task_id=task_id, expected_task_hash=version_a, observed_at=now + timedelta(seconds=8)
        )
    assert registry.task(task_id).lifecycle is TaskLifecycle.RECOVERY_REQUIRED
    resumed, _execution = registry.restart_recovery(
        task_id=task_id,
        compatibility=compatibility(plan),
        worker_instance_id=worker_id,
        observed_at=now + timedelta(seconds=9),
        expected_task_hash=version_b,
    )
    assert resumed.lifecycle is TaskLifecycle.RUNNING
    kept = next(v for v in registry.work_items(task_id) if v.stage_id == "resolve_inputs")
    assert kept.lifecycle is WorkItemLifecycle.VERIFIED and len(kept.evidence) == 17

    # A queued Task: a start confirmed against a version it has left is refused the same way.
    envelope2, goal2, plan2 = task_contract(salt="queued-behind")
    queued = registry.admit(
        input_envelope=envelope2, goal=goal2, plan=plan2, observed_at=now + timedelta(seconds=10)
    ).record
    cancelled = registry.request_cancel(
        task_id=queued.task_id,
        expected_task_hash=queued.record_hash,
        observed_at=now + timedelta(seconds=11),
    )[0]
    assert cancelled.lifecycle is TaskLifecycle.CANCELLED
    envelope3, goal3, plan3 = task_contract(salt="queued-next")
    third = registry.admit(
        input_envelope=envelope3, goal=goal3, plan=plan3, observed_at=now + timedelta(seconds=12)
    ).record
    registry.mark_recovery_required(
        task_id=task_id,
        failure_code="TASK_EXECUTION_INTERRUPTED",
        observed_at=now + timedelta(seconds=13),
    )
    registry.request_cancel(
        task_id=task_id,
        expected_task_hash=registry.task(task_id).record_hash,
        observed_at=now + timedelta(seconds=14),
    )
    registry.apply_cancel(task_id=task_id, observed_at=now + timedelta(seconds=15))
    with pytest.raises(TaskVersionStale, match=r"task_control.start_version_stale"):
        registry.start_next(
            compatibility=compatibility(plan3),
            worker_instance_id=worker_id,
            observed_at=now + timedelta(seconds=16),
            expected_task_id=third.task_id,
            expected_task_hash="0" * 64,
        )
    assert registry.task(third.task_id).lifecycle is TaskLifecycle.QUEUED
    started_third = registry.start_next(
        compatibility=compatibility(plan3),
        worker_instance_id=worker_id,
        observed_at=now + timedelta(seconds=17),
        expected_task_id=third.task_id,
        expected_task_hash=third.record_hash,
    )
    assert started_third is not None and started_third[0].lifecycle is TaskLifecycle.RUNNING


def test_the_queue_keeps_the_operators_places_and_a_recovery_holds_no_running_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """requirement (LAWS PA2): how many Tasks wait is the operator's setting, a full queue
    is refused before a request's planning work, and a Task waiting for its recovery lets the
    queue's head run while a recovery asked for meanwhile is refused by name."""

    now = datetime(2026, 8, 5, 15, tzinfo=UTC)
    assert read_queue_setting(tmp_path / "runtime").tasks_waiting == "auto"
    # `auto` holds every Task a first day starts at once, on four processors as on sixteen.
    for processors, places in ((4, FIRST_DAY_TASKS_WAITING), (16, 4)):
        monkeypatch.setattr(queue, "inherited_posix_cpu_count", lambda count=processors: count)
        assert waiting_places(read_queue_setting(tmp_path / "runtime"))[0] == places
    with pytest.raises(ValueError, match="tasks_waiting_invalid"):
        write_queue_setting(tmp_path / "runtime", 0, chosen_by="HUMAN", chosen_at=now)
    write_queue_setting(tmp_path / "runtime", "2", chosen_by="HUMAN", chosen_at=now)
    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
    )
    contracts = [task_contract(salt=name) for name in ("a", "b", "c", "d")]
    admitted = [
        registry.admit(
            input_envelope=contracts[0][0],
            goal=contracts[0][1],
            plan=contracts[0][2],
            observed_at=now,
        ).record
    ]
    first = registry.start_next(
        compatibility=compatibility(contracts[0][2]),
        worker_instance_id=uuid4(),
        observed_at=now + timedelta(seconds=1),
    )
    assert first is not None
    for i, (envelope, goal, plan) in enumerate(contracts[1:3], start=2):
        at = now + timedelta(seconds=i)
        admitted.append(
            registry.admit(input_envelope=envelope, goal=goal, plan=plan, observed_at=at).record
        )
    with pytest.raises(TaskQueueFull, match=r"2 Tasks wait in the queue's 2 places \(set to 2\)"):
        registry.check_capacity()
    with pytest.raises(TaskQueueFull, match="tasks_waiting"):
        registry.admit(
            input_envelope=contracts[3][0],
            goal=contracts[3][1],
            plan=contracts[3][2],
            observed_at=now + timedelta(seconds=4),
        )
    assert registry.queued_task() == registry.task(admitted[1].task_id)  # the queue's head

    # The next writer keeps the cause that stopped its predecessor, and the ended tree's budget,
    # peak and holders in the Task's recovery event.
    failure_code = "spawn.tree_memory_limit"
    ended = {
        "ended_kind": "host",
        "ended_budget_bytes": 10_000_000_000,
        "ended_peak_bytes": 10_040_659_968,
        "ended_members": [
            {
                "pid": 101420,
                "name": "python.exe",
                "commit_bytes": 1_947_000_000,
                "resident_bytes": 437_000_000,
            }
        ],
    }
    (interrupted,) = registry.reconcile_after_writer_acquisition(
        observed_at=now + timedelta(seconds=5), interrupted_by=failure_code, ended_tree=ended
    )
    assert (interrupted.lifecycle, interrupted.failure_code) == (
        TaskLifecycle.RECOVERY_REQUIRED,
        failure_code,
    )
    (details,) = registry._read(
        lambda connection: connection.execute(
            "SELECT details_json FROM workspace_task_event WHERE task_id = ? AND kind = ?",
            [str(interrupted.task_id), "task.recovery_required"],
        ).fetchone()
    )
    assert json.loads(details) == {
        "failure_code": failure_code,
        "boundary": "WRITER_ACQUIRED",
        **ended,
    }
    second = registry.start_next(
        compatibility=compatibility(contracts[1][2]),
        worker_instance_id=uuid4(),
        observed_at=now + timedelta(seconds=6),
    )
    assert second is not None and second[0].task_id == admitted[1].task_id
    assert registry.active_task() == registry.task(admitted[1].task_id)
    with pytest.raises(TaskTransitionRejected, match="recovery_waits_for_the_running_task"):
        registry.restart_recovery(
            task_id=interrupted.task_id,
            compatibility=compatibility(contracts[0][2]),
            worker_instance_id=uuid4(),
            observed_at=now + timedelta(seconds=7),
        )
    registry.check_capacity()  # one Task waits in two places


def test_registry_enforces_one_active_one_queued_and_safe_cancel(tmp_path: Path) -> None:
    now = datetime(2026, 8, 5, 15, tzinfo=UTC)
    write_queue_setting(tmp_path / "runtime", 1, chosen_by="HUMAN", chosen_at=now)
    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
    )
    first = task_contract(salt="first")
    registry.admit(input_envelope=first[0], goal=first[1], plan=first[2], observed_at=now)
    started = registry.start_next(
        compatibility=compatibility(first[2]),
        worker_instance_id=uuid4(),
        observed_at=now + timedelta(seconds=1),
    )
    assert started is not None
    second = task_contract(salt="second")
    queued = registry.admit(
        input_envelope=second[0],
        goal=second[1],
        plan=second[2],
        observed_at=now + timedelta(seconds=2),
    ).record
    assert registry.pending_task_for_kind(first[0].task_kind) == started[0]
    assert registry.pending_task_for_kind("unrelated") is None
    third = task_contract(salt="third")
    with pytest.raises(TaskQueueFull, match=r"queue_full:.*wait.*finish"):
        registry.admit(
            input_envelope=third[0],
            goal=third[1],
            plan=third[2],
            observed_at=now + timedelta(seconds=3),
        )
    with pytest.raises(TaskTransitionRejected, match="stale"):
        registry.request_cancel(
            task_id=queued.task_id,
            expected_task_hash="0" * 64,
            observed_at=now + timedelta(seconds=4),
        )
    cancelled, command = registry.request_cancel(
        task_id=queued.task_id,
        expected_task_hash=queued.record_hash,
        observed_at=now + timedelta(seconds=5),
    )
    assert cancelled.lifecycle is TaskLifecycle.CANCELLED
    repeated, repeated_command = registry.request_cancel(
        task_id=queued.task_id,
        expected_task_hash=cancelled.record_hash,
        observed_at=now + timedelta(seconds=6),
    )
    assert repeated.lifecycle is TaskLifecycle.CANCELLED
    assert repeated_command.command_hash == command.command_hash
    # A request supersedes the same work owed its recovery in its own admission: a full queue
    # refuses first and leaves it owed, a Task a recovery claimed is joined, else it ends.
    owed = registry.mark_recovery_required(
        task_id=started[0].task_id,
        failure_code="TASK_WRITER_INTERRUPTED",
        observed_at=now + timedelta(seconds=7),
    )
    again = task_contract(salt="first-again")

    def replace(at: int) -> TaskAdmission:
        return registry.admit(
            input_envelope=again[0],
            goal=again[1],
            plan=again[2],
            observed_at=now + timedelta(seconds=at),
            same_work=lambda task: task.task_id == owed.task_id,
            supersede_owed=True,
        )

    waiting = registry.admit(
        input_envelope=third[0],
        goal=third[1],
        plan=third[2],
        observed_at=now + timedelta(seconds=8),
    ).record
    with pytest.raises(TaskQueueFull):
        replace(9)
    assert registry.task(owed.task_id).record_hash == owed.record_hash
    registry.request_cancel(
        task_id=waiting.task_id,
        expected_task_hash=waiting.record_hash,
        observed_at=now + timedelta(seconds=10),
    )
    claimed, _ = registry.restart_recovery(
        task_id=owed.task_id,
        compatibility=compatibility(first[2]),
        worker_instance_id=uuid4(),
        observed_at=now + timedelta(seconds=11),
    )
    joined = replace(12)
    assert joined.duplicate_active and joined.record.task_id == owed.task_id
    assert registry.task(owed.task_id).lifecycle is claimed.lifecycle is TaskLifecycle.RUNNING
    registry.mark_recovery_required(
        task_id=owed.task_id,
        failure_code="TASK_WRITER_INTERRUPTED",
        observed_at=now + timedelta(seconds=13),
    )
    admitted = replace(14)
    assert not admitted.duplicate_active and admitted.record.task_id != owed.task_id
    terminal = registry.task(owed.task_id)
    assert terminal.lifecycle is TaskLifecycle.CANCELLED
    assert terminal.latest_execution_id is not None
    with history.held().unit() as connection:
        connection.execute(
            "DELETE FROM workspace_task_projection WHERE task_id = ?", [str(terminal.task_id)]
        )
    with history.held().reading() as connection:
        statements: list[str] = []
        connection.set_trace_callback(statements.append)
        try:
            assert (
                registry.reconcile_after_writer_acquisition(observed_at=now + timedelta(seconds=15))
                == ()
            )
        finally:
            connection.set_trace_callback(None)
    reads = [sql for sql in statements if "FROM workspace_task_execution e" in sql]
    assert len(reads) == 1  # Only the terminal Task's projection needs its execution.
    assert registry.safe_projection(terminal.task_id).task_record_hash == terminal.record_hash
    # A Task a plan names as the one it replaces ends only at the version that plan read, and never
    # under a writer: a start between the two wins, and nothing is admitted beside it.
    named, begun = admitted.record, now + timedelta(seconds=15)
    registry.start_next(
        compatibility=compatibility(again[2]), worker_instance_id=uuid4(), observed_at=begun
    )
    running, count = registry.task(named.task_id), len(registry.tasks())
    for read, refused in ((named, TaskVersionStale), (running, TaskTransitionRejected)):
        with pytest.raises(refused):
            registry.admit(
                input_envelope=third[0],
                goal=third[1],
                plan=task_contract(salt="in-its-place")[2],
                observed_at=begun,
                replaces=(read,),
            )
    assert (registry.task(named.task_id), len(registry.tasks())) == (running, count)


def test_status_and_cancel_stay_responsive_without_unfencing_admission(tmp_path):
    gate = WorkspaceMutationGate()
    registry = DuckDbTaskControlRegistry(resolve_task_control_database(tmp_path), gate=gate)
    other_reader = DuckDbTaskControlRegistry(registry.database_path, gate=gate)
    first = task_contract()
    now = datetime.now(UTC)
    registry.admit(input_envelope=first[0], goal=first[1], plan=first[2], observed_at=now)
    running, _ = registry.start_next(
        compatibility=compatibility(first[2]), worker_instance_id=uuid4(), observed_at=now
    )
    before = registry.safe_projection(running.task_id)
    held, release = Event(), Event()

    def data_transaction():
        with gate.hold():
            held.set()
            assert release.wait(10)

    with ThreadPoolExecutor(max_workers=3) as pool:
        writer = pool.submit(data_transaction)
        assert held.wait(2)
        try:
            assert (
                pool.submit(other_reader.safe_projection, running.task_id).result(timeout=2)
                == before
            )
            cancelled, _ = pool.submit(
                registry.request_cancel,
                task_id=running.task_id,
                expected_task_hash=running.record_hash,
                observed_at=now,
            ).result(timeout=2)
            assert cancelled.lifecycle is TaskLifecycle.CANCEL_REQUESTED
            next_input, next_goal, next_plan = task_contract(salt="next")
            admission = pool.submit(
                registry.admit,
                input_envelope=next_input,
                goal=next_goal,
                plan=next_plan,
                observed_at=now,
            )
            with pytest.raises(FutureTimeout):
                admission.result(timeout=0.2)
        finally:
            release.set()
        writer.result(timeout=2)
        assert admission.result(timeout=2).record.lifecycle is TaskLifecycle.QUEUED
    assert (
        registry.apply_cancel(task_id=running.task_id, observed_at=now).lifecycle
        is TaskLifecycle.CANCELLED
    )


def test_a_read_only_unit_never_holds_the_instance_a_starting_writer_waits_for(tmp_path):
    """A read only unit never holds the instance a starting writer waits for."""

    gate = WorkspaceMutationGate()
    registry = DuckDbTaskControlRegistry(resolve_task_control_database(tmp_path), gate=gate)
    first = task_contract()
    now = datetime.now(UTC)
    registry.admit(input_envelope=first[0], goal=first[1], plan=first[2], observed_at=now)
    inside, go_on = Event(), Event()

    def status_read():
        with registry.retain(read_only=True):
            inside.set()
            assert go_on.wait(10)
            return registry.tasks()

    with ThreadPoolExecutor(max_workers=2) as pool:
        reader = pool.submit(status_read)
        assert inside.wait(2)
        writer = pool.submit(
            registry.start_next,
            compatibility=compatibility(first[2]),
            worker_instance_id=uuid4(),
            observed_at=now,
        )
        with pytest.raises(FutureTimeout):
            writer.result(timeout=0.3)  # it waits for the unit, as it should
        go_on.set()
        assert len(reader.result(timeout=5)) == 1
        running, _ = writer.result(timeout=5)
    assert running.lifecycle is TaskLifecycle.RUNNING


def test_registry_rejects_missing_required_evidence_and_stale_heartbeat(
    tmp_path: Path,
) -> None:
    now = datetime(2026, 8, 5, 16, tzinfo=UTC)
    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
    )
    envelope, goal, plan = task_contract()
    task = registry.admit(input_envelope=envelope, goal=goal, plan=plan, observed_at=now).record
    worker_id = uuid4()
    started = registry.start_next(
        compatibility=compatibility(plan),
        worker_instance_id=worker_id,
        observed_at=now + timedelta(seconds=1),
    )
    assert started is not None
    _, execution = started
    item = registry.begin_work_item(
        task_id=task.task_id,
        execution_id=execution.execution_id,
        stage_id="resolve_inputs",
        observed_at=now + timedelta(seconds=2),
    )
    wrong = (
        TaskEvidence(
            evidence_kind="wrong_kind",
            reference="playpen://task-evidence/wrong",
            content_hash=digest("wrong"),
        ),
    )
    registry.mark_ready(
        task_id=task.task_id,
        execution_id=execution.execution_id,
        stage_id="resolve_inputs",
        evidence=wrong,
        observed_at=now + timedelta(seconds=3),
    )
    with pytest.raises(TaskTransitionRejected, match="required evidence"):
        registry.verify_work_item(
            TaskStageReceipt.from_identity(
                receipt_id=uuid4(),
                task_id=task.task_id,
                execution_id=execution.execution_id,
                stage_id="resolve_inputs",
                work_item_definition_hash=item.definition_hash,
                verifier_id="task-control.resolve_inputs",
                evidence=wrong,
                status="VERIFIED",
                failure_code=None,
                observed_at=now + timedelta(seconds=4),
            )
        )
    with pytest.raises(TaskTransitionRejected, match="worker"):
        registry.heartbeat(
            execution_id=execution.execution_id,
            worker_instance_id=uuid4(),
            observed_at=now + timedelta(seconds=5),
        )


class _InterruptedBeforeReceiptAdapter(_FixtureTaskAdapter):
    """The process stops between a stage's stored evidence and its receipt."""

    def __init__(self, *, accepts_at_recovery: bool) -> None:
        super().__init__()
        self.accepts_at_recovery = accepts_at_recovery
        self.verifications = 0

    def verify_stage(self, *, task, execution, work_item, evidence):
        if work_item.stage_id == "resolve_inputs":
            self.verifications += 1
            if self.verifications == 1:
                raise RuntimeError("simulated process interruption")
            if self.verifications == 2 and not self.accepts_at_recovery:
                raise ValueError("fixture.evidence_moved")
        return evidence


class _CancellingTaskAdapter(_FixtureTaskAdapter):
    def __init__(self, *, registry, observed_at: datetime, ready: bool = False) -> None:
        super().__init__()
        self.registry = registry
        self.observed_at = observed_at
        self.ready = ready

    def execute_stage(self, *, task, execution, work_item):
        current = self.registry.task(task.task_id)
        self.registry.request_cancel(
            task_id=task.task_id,
            expected_task_hash=current.record_hash,
            observed_at=self.observed_at,
        )
        if self.ready:
            return super().execute_stage(task=task, execution=execution, work_item=work_item)
        return StageExecutionResult(disposition=StageDisposition.CANCELLED)


class _AuthorityFailure(ValueError):
    failure_class = "AUTHORITY_FAILURE"


class _AuthorityVerifyTaskAdapter(_FixtureTaskAdapter):
    def verify_stage(self, *, task, execution, work_item, evidence):
        del task, execution, work_item, evidence
        raise _AuthorityFailure("FIXTURE_EVIDENCE_AUTHORITY_INVALID")


def test_runner_preserves_typed_failure_class_from_verification(tmp_path: Path) -> None:
    now = datetime(2026, 8, 13, 18, tzinfo=UTC)
    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
    )
    envelope, goal, plan = task_contract(salt="typed-authority-failure")
    task = registry.admit(
        input_envelope=envelope,
        goal=goal,
        plan=plan,
        observed_at=now,
    ).record
    adapter = _AuthorityVerifyTaskAdapter()
    runner = TaskControlRunner(
        registry=registry,
        adapters={adapter.task_kind: adapter},
        runtime_path=str(tmp_path / "task-runtime.sqlite"),
        clock=lambda: now + timedelta(seconds=1),
        heartbeat_seconds=0.01,
    )
    try:
        with pytest.raises(_AuthorityFailure, match="FIXTURE_EVIDENCE_AUTHORITY_INVALID"):
            runner.run_next()
    finally:
        runner.close()

    failed = registry.task(task.task_id)
    assert failed.lifecycle is TaskLifecycle.RECOVERY_REQUIRED
    assert failed.failure_code == "AUTHORITY_FAILURE:FIXTURE_EVIDENCE_AUTHORITY_INVALID"


@pytest.mark.proves("task_control.task_success_waits_for_resources")
@pytest.mark.parametrize(
    "scenario", ["run", "recover", "alone", "overlap", "join-timeout", "cancel-during-join"]
)
def test_runner_returns_resources_before_publishing_success(
    tmp_path: Path,
    scenario: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The Task proves teardown and resolves cancellation before sealing success."""
    if scenario not in {"run", "recover"}:
        _check_fold_settlement(tmp_path, scenario, monkeypatch)
        return
    recover = scenario == "recover"
    now = datetime(2026, 8, 13, 18, tzinfo=UTC)
    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
    )
    envelope, goal, plan = task_contract(salt="leaked-resource")
    task = registry.admit(input_envelope=envelope, goal=goal, plan=plan, observed_at=now).record
    closed = []

    class LeakingAdapter(_FixtureTaskAdapter):
        interrupted = False

        def verify_stage(self, *, task, execution, work_item, evidence):
            if work_item.stage_id == "publish_result":
                if recover and not self.interrupted:
                    self.interrupted = True
                    raise RuntimeError("simulated process interruption")
                register_task_resource("connection", lambda: closed.append("connection"))
            return evidence

    adapter = LeakingAdapter()
    runner = TaskControlRunner(
        registry=registry,
        adapters={adapter.task_kind: adapter},
        runtime_path=str(tmp_path / "task-runtime.sqlite"),
        clock=lambda: now + timedelta(seconds=1),
        heartbeat_seconds=0.01,
    )
    lease = ResourceLease(task.task_id, ResourceAmounts(cpu=1, workers=1))
    try:
        if recover:
            with pytest.raises(RuntimeError, match="simulated process interruption"):
                runner.run_next()
        run = partial(runner.recover, task.task_id) if recover else runner.run_next
        with (
            pytest.raises(ResourceLeftOpen, match=r"host\.resource_left_open: connection"),
            use_resource_lease(lease),
            task_resource_lifetime(strict=True),
        ):
            run()
    finally:
        runner.close()

    failed = registry.task(task.task_id)
    assert failed.lifecycle is TaskLifecycle.RECOVERY_REQUIRED
    assert failed.failure_code == "host.resource_left_open"
    assert closed == ["connection"]
    assert [receipt.stage_id for receipt in registry.stage_receipts(task.task_id)] == [
        "resolve_inputs"
    ]


def _check_fold_settlement(tmp_path: Path, scenario: str, monkeypatch: pytest.MonkeyPatch) -> None:
    from joblib.externals import loky

    from alphalattice.capabilities.domain_contracts.bounded_memo import stage_canonical_digest
    from alphalattice.kernel.execution import pool as execution_pool

    class Workers:
        def __init__(self, **_options):
            self._flags = SimpleNamespace(shutdown=False, flag_as_shutting_down=self.stop)
            self._executor_manager_thread = self
            self._executor_manager_thread_wakeup = None
            self.running = True
            self.kill = False

        def stop(self, kill: bool) -> None:
            self.kill = kill

        def join(self, *, timeout: float) -> None:
            self.running = not join_processes(self, kill=self.kill)

        def is_alive(self) -> bool:
            return self.running

        def shutdown(self, *, wait: bool, kill_workers: bool) -> None:
            assert wait and not self.running
            self._flags.shutdown = True

    now = datetime(2026, 8, 13, 18, tzinfo=UTC)
    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
    )
    envelope, goal, plan = task_contract(salt=scenario)
    task_id = registry.admit(
        input_envelope=envelope, goal=goal, plan=plan, observed_at=now
    ).record.task_id
    port = execution_pool.ExecutionPool()
    events: list[str] = []
    disposable = scenario != "alone"
    peers: list[Workers] = []

    def open_folds() -> Workers:
        backend = port._loky_backend(name="settlement-test")
        backend.configure(2, SimpleNamespace(_id=uuid4().hex), temp_folder=str(tmp_path))
        workers = backend._workers
        backend.completed = True
        backend.terminate()
        return workers

    def join_processes(workers: Workers, *, kill: bool) -> bool:
        if workers in peers:
            return True
        events.append("abort" if kill else "join")
        if events == ["join"] and scenario == "join-timeout":
            return False
        if events == ["join"] and scenario == "cancel-during-join":
            # The person cancels from another thread while this one joins under the pool's lock.
            with ThreadPoolExecutor(1) as person:
                current = person.submit(registry.task, task_id).result(60)
                requested, _ = person.submit(
                    registry.request_cancel,
                    task_id=task_id,
                    expected_task_hash=current.record_hash,
                    observed_at=now,
                ).result(60)
            assert requested.lifecycle is TaskLifecycle.CANCEL_REQUESTED
            events.append("accepted")
        return True

    class Adapter(_FixtureTaskAdapter):
        def verify_stage(self, *, task, execution, work_item, evidence):
            if work_item.stage_id == "publish_result":
                if scenario == "alone":
                    stage_canonical_digest({"task": str(task.task_id), "stage": work_item.stage_id})
                open_folds()
            return evidence

    verify = registry.verify_work_item

    def observe_receipt(receipt):
        if receipt.stage_id == "publish_result":
            assert port._idle_loky is None, "the primary pool stays with its Task until commit"
        result = verify(receipt)
        if result.lifecycle is TaskLifecycle.SUCCEEDED:
            events.append("success")
        return result

    @contextmanager
    def scope(task):
        with (
            use_resource_lease(ResourceLease(task.task_id, ResourceAmounts(cpu=2, workers=2))),
            task_resource_lifetime(strict=True),
        ):
            yield

    monkeypatch.setattr(loky, "ProcessPoolExecutor", Workers)
    monkeypatch.setattr(registry, "verify_work_item", observe_receipt)
    adapter = Adapter()
    runner = TaskControlRunner(
        registry=registry,
        adapters={adapter.task_kind: adapter},
        task_scope=scope,
        runtime_path=str(tmp_path / "task-runtime.sqlite"),
        clock=lambda: now,
    )
    try:
        with scope(SimpleNamespace(task_id=uuid4())) if disposable else nullcontext():
            if disposable:
                peers.append(open_folds())
            expected = {
                "alone": (TaskLifecycle.SUCCEEDED, ["success"]),
                "overlap": (TaskLifecycle.SUCCEEDED, ["join", "success"]),
                "join-timeout": (TaskLifecycle.RECOVERY_REQUIRED, ["join", "abort"]),
                "cancel-during-join": (TaskLifecycle.CANCELLED, ["join", "accepted"]),
            }
            lifecycle, order = expected[scenario]
            if scenario == "join-timeout":
                with pytest.raises(
                    ResourceLeftOpen, match=r"host\.resource_left_open.*process-pool"
                ):
                    runner.run_next()
            else:
                runner.run_next()
            held = registry.task(task_id)
            assert (held.lifecycle, events) == (lifecycle, order)
            if scenario == "join-timeout":
                assert held.failure_code == "host.resource_left_open"
            assert (port._idle_loky is not None) == (scenario == "alone")
            receipts = [receipt.stage_id for receipt in registry.stage_receipts(task_id)]
            assert receipts == (
                ["publish_result", "resolve_inputs"]
                if lifecycle is TaskLifecycle.SUCCEEDED
                else ["resolve_inputs"]
            )
    finally:
        runner.close()
        port.close()


@pytest.mark.parametrize("case", ["cancelled", "ready", "child-deadline"])
def test_runner_applies_adapter_cancellation_at_internal_safe_checkpoint(
    tmp_path: Path,
    case: str,
    monkeypatch,
) -> None:
    """An accepted cancellation settles only after its workers, or names the child still live."""
    now = datetime(2026, 8, 10, 17, tzinfo=UTC)
    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
    )
    envelope, goal, plan = task_contract(salt="internal-safe-cancel")
    registry.admit(
        input_envelope=envelope,
        goal=goal,
        plan=plan,
        observed_at=now,
    )
    adapter = _CancellingTaskAdapter(
        registry=registry, observed_at=now + timedelta(seconds=1), ready=case == "ready"
    )
    if case == "child-deadline":
        from alphalattice.kernel.execution.cancel import cancel_execution

        cancel_stage = adapter.execute_stage

        def missed_child_deadline(**inputs):
            cancel_stage(**inputs)
            cancel_execution(inputs["execution"].execution_id)
            raise child.ChildStopDeadline([SimpleNamespace(worker=1)])

        monkeypatch.setattr(adapter, "execute_stage", missed_child_deadline)
    settled = False

    class Kept:  # hashable, as the executor it stands for
        def shutdown(self, **_options):
            nonlocal settled
            settled = True

    @contextmanager
    def resources(task):
        with (
            use_resource_lease(ResourceLease(task.task_id, ResourceAmounts(cpu=1, workers=1))),
            child.warm_child_workers(0, modules=()),
        ):
            child._kept_workers()[0] = Kept()
            yield

    apply_cancel = registry.apply_cancel

    def checked_apply(**options):
        assert settled, "cancellation became terminal before the kept worker joined"
        return apply_cancel(**options)

    monkeypatch.setattr(registry, "apply_cancel", checked_apply)
    runner = TaskControlRunner(
        registry=registry,
        adapters={adapter.task_kind: adapter},
        runtime_path=str(tmp_path / "task-runtime.sqlite"),
        clock=lambda: now + timedelta(seconds=2),
        heartbeat_seconds=0.01,
        task_scope=resources,
    )
    try:
        result = runner.run_next()
    finally:
        runner.close()
    if case == "child-deadline":
        assert result is not None and result.lifecycle is TaskLifecycle.RECOVERY_REQUIRED
        assert result.failure_code == "task_control.child_stop_deadline"
        (failed,) = [
            item
            for item in registry.work_items(result.task_id)
            if item.stage_id == "resolve_inputs"
        ]
        assert "worker 1" in failed.failure_cause.detail
    else:
        assert result is not None and result.lifecycle is TaskLifecycle.CANCELLED
    assert adapter.executed == (["resolve_inputs"] if case == "ready" else [])


@pytest.mark.parametrize("boundary", ["claim", "final-receipt"])
def test_a_cancel_between_the_runner_s_read_and_its_claim_is_applied_at_the_claim(
    tmp_path: Path,
    boundary: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A cancel accepted before the stage claim or final receipt wins that transition."""

    now = datetime(2026, 8, 10, 18, tzinfo=UTC)
    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
    )
    envelope, goal, plan = task_contract(salt="cancel-between-read-and-claim")
    registry.admit(input_envelope=envelope, goal=goal, plan=plan, observed_at=now)
    adapter = _FixtureTaskAdapter()
    original_begin = registry.begin_work_item
    original_verify = registry.verify_work_item

    def accept_cancel(task_id):
        current = registry.task(task_id)
        requested, _ = registry.request_cancel(
            task_id=task_id,
            expected_task_hash=current.record_hash,
            observed_at=now + timedelta(seconds=2),
        )
        assert requested.lifecycle is TaskLifecycle.CANCEL_REQUESTED

    def cancel_then_begin(**values):
        if boundary == "claim":
            accept_cancel(values["task_id"])
        return original_begin(**values)

    def cancel_then_verify(receipt):
        if boundary == "final-receipt" and receipt.stage_id == "publish_result":
            accept_cancel(receipt.task_id)
        return original_verify(receipt)

    monkeypatch.setattr(registry, "begin_work_item", cancel_then_begin)
    monkeypatch.setattr(registry, "verify_work_item", cancel_then_verify)
    runner = TaskControlRunner(
        registry=registry,
        adapters={adapter.task_kind: adapter},
        runtime_path=str(tmp_path / "task-runtime.sqlite"),
        clock=lambda: now + timedelta(seconds=2),
        heartbeat_seconds=0.01,
    )
    try:
        result = runner.run_next()
    finally:
        runner.close()
    assert result is not None and result.lifecycle is TaskLifecycle.CANCELLED
    assert result.failure_code != "TASK_EXECUTION_INTERRUPTED"
    expected = [] if boundary == "claim" else ["resolve_inputs"]
    assert [receipt.stage_id for receipt in registry.stage_receipts(result.task_id)] == expected


def _accepted_commands(task_id: UUID) -> int:
    """How many cancel commands the log holds for one Task."""
    with history.held().reading() as connection:
        (count,) = connection.execute(
            "SELECT count(*) FROM event WHERE type = 'command.accepted' AND subject_id = ?",
            [str(task_id)],
        ).fetchone()
    return int(count)


@pytest.mark.proves("task_control.a_duplicated_cancel_never_reaches_a_newer_version")
def test_a_duplicated_cancel_never_reaches_a_newer_task_version(tmp_path: Path) -> None:
    """requirement: a cancel is one command on the log, for the Task version its caller confirmed;
    sent again after the Task moved on it is refused as stale and writes nothing, and sent again
    once accepted it returns the accepted command and writes nothing."""

    now = datetime(2026, 8, 5, 15, tzinfo=UTC)
    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
    )
    envelope, goal, plan = task_contract(salt="duplicated-cancel")
    queued = registry.admit(input_envelope=envelope, goal=goal, plan=plan, observed_at=now).record
    registry.start_next(
        compatibility=compatibility(plan),
        worker_instance_id=uuid4(),
        observed_at=now + timedelta(seconds=1),
    )
    running = registry.task(queued.task_id)
    assert running.lifecycle is TaskLifecycle.RUNNING
    assert running.record_hash != queued.record_hash

    # The cancel its caller confirmed against the queued version arrives once the Task runs.
    with pytest.raises(TaskVersionStale):
        registry.request_cancel(
            task_id=queued.task_id,
            expected_task_hash=queued.record_hash,
            observed_at=now + timedelta(seconds=2),
        )
    assert registry.task(queued.task_id) == running
    assert _accepted_commands(queued.task_id) == 0

    requested, command = registry.request_cancel(
        task_id=queued.task_id,
        expected_task_hash=running.record_hash,
        observed_at=now + timedelta(seconds=3),
    )
    assert requested.lifecycle is TaskLifecycle.CANCEL_REQUESTED
    for expected, second in ((running.record_hash, 4), (queued.record_hash, 5)):
        again, same = registry.request_cancel(
            task_id=queued.task_id,
            expected_task_hash=expected,
            observed_at=now + timedelta(seconds=second),
        )
        assert (again, same) == (requested, command)
    assert _accepted_commands(queued.task_id) == 1


@pytest.mark.proves("execution.heartbeat_settlement_is_required")
def test_execution_refuses_a_heartbeat_that_outlives_its_scope(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An overdue heartbeat can neither settle normally nor renew a closed execution."""
    from alphalattice.kernel.execution import ExecutionHeartbeat, execution_port
    from alphalattice.kernel.execution import pool as execution_pool
    from alphalattice.kernel.execution.spawn import TreeNotStopped

    now = datetime(2026, 8, 5, tzinfo=UTC)
    clock = [now]
    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
    )
    runtime = tmp_path / "runtime" / "task-execution.sqlite"
    runner = TaskControlRunner(
        registry=registry, adapters={}, runtime_path=str(runtime), clock=lambda: clock[0]
    )
    envelope, goal, plan = task_contract()
    task = registry.admit(input_envelope=envelope, goal=goal, plan=plan, observed_at=now).record
    started = registry.start_next(
        compatibility=compatibility(plan),
        worker_instance_id=runner.worker_instance_id,
        observed_at=now,
    )
    assert started is not None
    _, execution = started
    entered, release, stopped = Event(), Event(), Event()
    watchers: list[Thread] = []

    class HeartbeatThread(Thread):
        def join(self, timeout: float | None = None) -> None:
            assert timeout == 2.0
            watchers.append(self)

    def renew(_sequence: int) -> None:
        # The renewal observed its scope live before pausing on the way to publication.
        still_running = not stopped.is_set()
        entered.set()
        if release.wait(timeout=5):
            runner._publish_heartbeat(execution, 2, stopped=lambda: not still_running)

    runner._publish_heartbeat(execution, 1, stopped=stopped.is_set)
    first = runner.heartbeat_signal(execution.execution_id)
    assert first is not None and first.sequence == 1
    monkeypatch.setattr(execution_pool, "Thread", HeartbeatThread)
    heartbeat = ExecutionHeartbeat(renew, 1.0, "blocked-test-heartbeat", stopped)
    refusal = None
    try:
        with execution_port().running(execution.execution_id, None, heartbeat):
            assert entered.wait(timeout=5)
            registry.mark_recovery_required(
                task_id=task.task_id, failure_code="fixture.stop", observed_at=now
            )
            clock[0] += timedelta(seconds=31)
    except TreeNotStopped as error:
        refusal = str(error)
    finally:
        release.set()
        for watcher in watchers:
            Thread.join(watcher, timeout=5)
    assert all(not watcher.is_alive() for watcher in watchers)
    assert refusal == f"spawn.tree_not_stopped: heartbeat for {execution.execution_id}"
    assert runner.heartbeat_signal(execution.execution_id) == first
    durable = registry.execution(execution.execution_id).last_heartbeat_at
    seen = task_last_seen(durable, first.observed_at, clock[0])
    assert seen is not None and seen.is_stale


def test_runner_checkpoints_stages_and_recovers_from_verified_prefix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = datetime(2026, 8, 5, 17, tzinfo=UTC)
    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
    )
    # a record past the process's own memo of small contracts, as a real research's is
    envelope, goal, plan = task_contract(study={"rows": ["x" * 64] * 600})
    task = registry.admit(input_envelope=envelope, goal=goal, plan=plan, observed_at=now).record
    adapter = _FixtureTaskAdapter()
    heartbeats = []
    with sqlite3.connect(tmp_path / "task-runtime-heartbeats.sqlite") as connection:
        connection.execute(
            """
            CREATE TABLE workspace_task_heartbeat (
                execution_id TEXT PRIMARY KEY,
                worker_instance_id TEXT NOT NULL,
                heartbeat_at TEXT NOT NULL
            )
            """
        )
    connection.close()  # SQLite's transaction context does not close its Windows file handle.
    runner = TaskControlRunner(
        registry=registry,
        adapters={adapter.task_kind: adapter},
        runtime_path=str(tmp_path / "task-runtime.sqlite"),
        clock=lambda: now,
        heartbeat_seconds=0.01,
        heartbeat_sink=heartbeats.append,
    )
    hashed = []
    monkeypatch.setattr(
        contracts, "canonical_hash", lambda value: hashed.append(value) or canonical_hash(value)
    )
    proofs, execute = [], adapter.execute_stage

    def prove() -> None:
        """The last stage seals a document that the end of its Task reads again."""
        scoped_payload_digest({"rows": [1]}, "content_hash", "", digest=counted)

    def counted(value: object) -> str:
        proofs.append(value)
        return canonical_hash(value)

    def execute_stage(**asked: Any) -> StageExecutionResult:
        if asked["work_item"].stage_id == "publish_result":
            prove()
        return execute(**asked)

    monkeypatch.setattr(adapter, "execute_stage", execute_stage)
    ledgers = []

    def ending(_ids: object) -> Callable[[], None]:
        prove()
        ledgers.append(getattr(active_ledger(), "scope", None))
        return lambda: None

    monkeypatch.setattr(registry, "ending", ending)
    try:
        completed = runner.run_next()
    finally:
        runner.close()
    large = [value for value in hashed if len(json.dumps(value)) > 32_768]
    assert large
    assert not [value for i, value in enumerate(large) if value in large[:i]], "hashed twice"
    assert len(proofs) == 1  # its end hashes nothing its last stage proved
    # What its end reads counts as its own, never toward another Task's stage open meanwhile.
    assert ledgers == [(str(task.task_id), "publish_result", "end")]
    assert completed is not None and completed.lifecycle is TaskLifecycle.SUCCEEDED
    assert adapter.executed == ["resolve_inputs", "publish_result"]
    # The work board is the one record of progress: no graph checkpoint store is written (W10).
    assert not (tmp_path / "task-runtime.sqlite").exists()
    assert registry.safe_projection(task.task_id).verified_stage_count == 2
    assert heartbeats
    assert heartbeats[-1].task_id == task.task_id
    assert heartbeats[-1].execution_id == completed.latest_execution_id
    assert runner.heartbeat_signal(completed.latest_execution_id) == heartbeats[-1]
    assert not (tmp_path / "task-runtime-heartbeats.sqlite").exists()
    assert (
        history.held().read(
            "SELECT signal_json FROM workspace_task_heartbeat WHERE execution_id = ?",
            (str(completed.latest_execution_id),),
        )[0][0]
        == heartbeats[-1].model_dump_json()
    )

    second_envelope, second_goal, second_plan = task_contract(salt="recovery")
    recovering = registry.admit(
        input_envelope=second_envelope,
        goal=second_goal,
        plan=second_plan,
        observed_at=now + timedelta(seconds=1),
    ).record
    unstable = _FixtureTaskAdapter(fail_once=True)
    interrupted_runner = TaskControlRunner(
        registry=registry,
        adapters={unstable.task_kind: unstable},
        runtime_path=str(tmp_path / "task-runtime-2.sqlite"),
        clock=lambda: now + timedelta(seconds=2),
        heartbeat_seconds=0.01,
    )
    try:
        with pytest.raises(RuntimeError, match="simulated process interruption"):
            interrupted_runner.run_next()
        assert registry.task(recovering.task_id).lifecycle is TaskLifecycle.RECOVERY_REQUIRED
        recovered = interrupted_runner.recover(recovering.task_id)
    finally:
        interrupted_runner.close()
    assert recovered.lifecycle is TaskLifecycle.SUCCEEDED
    assert unstable.executed == ["resolve_inputs", "resolve_inputs", "publish_result"]


class _RaisingAdapter(_FixtureTaskAdapter):
    """A stage that raises the fixture's error on every attempt."""

    def __init__(self, error_type: type[Exception], *arguments: object) -> None:
        super().__init__()
        self.error_type = error_type
        self.arguments = arguments

    def execute_stage(self, *, task, execution, work_item):
        del task, execution
        self.executed.append(work_item.stage_id)
        raise self.error_type(*self.arguments)


@pytest.mark.parametrize(
    "kind", ["unnamed", "arrow-allocation", "write-denied"], ids=lambda kind: kind
)
def test_a_stage_raising_on_every_attempt_is_blocked_with_its_type_not_resumed_again(
    tmp_path: Path, kind: str
) -> None:
    """A named allocation refusal blocks immediately. An unnamed raise retains its retry bound;
    a write the operating system refused blocks by its code, naming the refused path whole."""

    from pyarrow import ArrowMemoryError

    from alphalattice.control.task_control.runner import REPEATED_STAGE_RAISES

    now = datetime(2026, 8, 5, 17, tzinfo=UTC)
    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
    )
    envelope, goal, plan = task_contract(salt="raising")
    task = registry.admit(input_envelope=envelope, goal=goal, plan=plan, observed_at=now).record
    allocation_refused = kind == "arrow-allocation"
    # A refused replacement names its source and target, together past the detail's bound.
    denied = tuple(tmp_path.joinpath(*["a-long-workspace-folder"] * 8, name) for name in "ab")
    error_type, arguments = {
        "unnamed": (KeyError, ("a database error the owner does not classify",)),
        "arrow-allocation": (ArrowMemoryError, ("the allocator refused the request",)),
        "write-denied": (
            PermissionError,
            (13, "Access is denied", str(denied[0]), None, str(denied[1])),
        ),
    }[kind]
    adapter = _RaisingAdapter(error_type, *arguments)
    runner = TaskControlRunner(
        registry=registry,
        adapters={adapter.task_kind: adapter},
        runtime_path=str(tmp_path / "task-runtime.sqlite"),
        clock=lambda: now,
        heartbeat_seconds=0.01,
    )
    try:
        if allocation_refused:
            try:
                stopped = runner.run_next()
            except MemoryError as error:
                raise AssertionError("the allocation refusal escaped the Task runner") from error
        else:
            with pytest.raises(error_type):
                runner.run_next()
            for _ in range(REPEATED_STAGE_RAISES - 2):
                assert registry.task(task.task_id).lifecycle is TaskLifecycle.RECOVERY_REQUIRED
                with pytest.raises(error_type):
                    runner.recover(task.task_id)
            stopped = runner.recover(task.task_id)
    finally:
        runner.close()
    assert stopped is not None and stopped.lifecycle is TaskLifecycle.BLOCKED
    assert (
        stopped.failure_code
        == {
            "unnamed": "TASK_STAGE_RAISED:KeyError",
            "arrow-allocation": "execution.memory_allocation_refused",
            "write-denied": "workspace_runtime.write_denied",
        }[kind]
    )
    assert adapter.executed == ["resolve_inputs"] * (
        1 if allocation_refused else REPEATED_STAGE_RAISES
    )
    # What was raised rides beside the code, as an owner's cause does.
    (item,) = [
        state
        for state in registry.work_items(task.task_id)
        if state.lifecycle is WorkItemLifecycle.BLOCKED
    ]
    assert item.failure_cause is not None
    assert item.failure_cause.exception_type == error_type.__name__
    if kind == "unnamed":
        assert arguments[0] in item.failure_cause.detail
    if kind == "write-denied":
        assert item.failure_cause.paths == tuple(map(str, denied))
        assert sum(map(len, item.failure_cause.paths)) > 400
        detail = item.failure_cause.detail
        assert len(detail) == 400 and detail.endswith(str(denied[1]))
        assert detail.partition(": ")[0].endswith("_RaisingAdapter.execute_stage")
    assert item.failure_cause.step is not None
    file, _, line = item.failure_cause.step.rpartition(":")
    assert file == Path(__file__).name and line.isdecimal()


class _DeferringThenRaisingAdapter(_FixtureTaskAdapter):
    """A stage that defers on its first two attempts, then raises until its cause is fixed."""

    def __init__(self) -> None:
        super().__init__()
        self.deferrals = 2
        self.fixed = False

    def execute_stage(self, *, task, execution, work_item):
        if work_item.stage_id == "resolve_inputs" and not self.fixed:
            self.executed.append(work_item.stage_id)
            if self.deferrals:
                self.deferrals -= 1
                return StageExecutionResult(
                    disposition=StageDisposition.DEFERRED,
                    failure_code="AGENT_TEMPORARILY_UNAVAILABLE",
                )
            raise KeyError("a database error the owner does not classify")
        return super().execute_stage(task=task, execution=execution, work_item=work_item)


def test_deferrals_spend_none_of_a_stages_raises_and_a_raised_block_reopens(
    tmp_path: Path,
) -> None:
    """Control: Deferrals preserve retries and raised blocks reopen."""

    from alphalattice.control.task_control.runner import REPEATED_STAGE_RAISES

    now = datetime(2026, 8, 5, 17, tzinfo=UTC)
    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
    )
    envelope, goal, plan = task_contract(salt="deferring")
    task = registry.admit(input_envelope=envelope, goal=goal, plan=plan, observed_at=now).record
    adapter = _DeferringThenRaisingAdapter()
    runner = TaskControlRunner(
        registry=registry,
        adapters={adapter.task_kind: adapter},
        runtime_path=str(tmp_path / "task-runtime.sqlite"),
        clock=lambda: now,
        heartbeat_seconds=0.01,
    )

    def retry_deferred() -> None:
        registry.mark_recovery_required(
            task_id=task.task_id, failure_code="RETRY_DEFERRED_TASK", observed_at=now
        )

    try:
        assert runner.run_next().lifecycle is TaskLifecycle.DEFERRED
        retry_deferred()
        assert runner.recover(task.task_id).lifecycle is TaskLifecycle.DEFERRED
        retry_deferred()
        for _ in range(REPEATED_STAGE_RAISES - 1):
            with pytest.raises(KeyError):
                runner.recover(task.task_id)
            assert registry.task(task.task_id).lifecycle is TaskLifecycle.RECOVERY_REQUIRED
        blocked = runner.recover(task.task_id)
        assert (blocked.lifecycle, blocked.failure_code) == (
            TaskLifecycle.BLOCKED,
            "TASK_STAGE_RAISED:KeyError",
        )
        assert adapter.executed == ["resolve_inputs"] * (2 + REPEATED_STAGE_RAISES)
        adapter.fixed = True
        reopened = registry.mark_recovery_required(
            task_id=task.task_id,
            failure_code=str(blocked.failure_code),
            observed_at=now,
            allow_blocked=True,
            expected_task_hash=blocked.record_hash,
        )
        assert reopened.lifecycle is TaskLifecycle.RECOVERY_REQUIRED
        assert runner.recover(task.task_id).lifecycle is TaskLifecycle.SUCCEEDED
    finally:
        runner.close()


@pytest.mark.parametrize("accepts", [True, False])
def test_recovery_seals_stored_evidence_its_verifier_accepts_and_reruns_the_rest(
    tmp_path: Path, accepts: bool
) -> None:
    """regression (EV1): a stage that stored its evidence and was interrupted before its
    receipt ran again on recovery; its verifier now decides, and only evidence it refuses runs
    again."""

    now = datetime(2026, 8, 5, 19, tzinfo=UTC)
    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
    )
    envelope, goal, plan = task_contract(salt="stored")
    task = registry.admit(input_envelope=envelope, goal=goal, plan=plan, observed_at=now).record
    adapter = _InterruptedBeforeReceiptAdapter(accepts_at_recovery=accepts)
    runner = TaskControlRunner(
        registry=registry,
        adapters={adapter.task_kind: adapter},
        runtime_path=str(tmp_path / "task-runtime.sqlite"),
        clock=lambda: now,
        heartbeat_seconds=0.01,
    )
    try:
        with pytest.raises(RuntimeError, match="simulated process interruption"):
            runner.run_next()
        stored = {item.stage_id: item for item in registry.work_items(task.task_id)}
        assert stored["resolve_inputs"].lifecycle is WorkItemLifecycle.READY_FOR_VERIFICATION
        recovered = runner.recover(task.task_id)
    finally:
        runner.close()
    assert recovered.lifecycle is TaskLifecycle.SUCCEEDED
    ran_again = [] if accepts else ["resolve_inputs"]
    assert adapter.executed == ["resolve_inputs", *ran_again, "publish_result"]


def test_deferred_stage_can_recover_without_leaving_a_blocked_work_item(
    tmp_path: Path,
) -> None:
    now = datetime(2026, 8, 5, 19, tzinfo=UTC)
    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
    )
    envelope, goal, plan = task_contract()
    task = registry.admit(input_envelope=envelope, goal=goal, plan=plan, observed_at=now).record
    adapter = _FixtureTaskAdapter(defer_once=True)
    runner = TaskControlRunner(
        registry=registry,
        adapters={adapter.task_kind: adapter},
        runtime_path=str(tmp_path / "task-runtime.sqlite"),
        clock=lambda: now,
        heartbeat_seconds=0.01,
    )
    try:
        deferred = runner.run_next()
        assert deferred is not None and deferred.lifecycle is TaskLifecycle.DEFERRED
        registry.mark_recovery_required(
            task_id=task.task_id,
            failure_code="RETRY_DEFERRED_TASK",
            observed_at=now + timedelta(seconds=1),
        )
        recovered = runner.recover(task.task_id)
    finally:
        runner.close()
    assert recovered.lifecycle is TaskLifecycle.SUCCEEDED
    assert all(
        item.lifecycle is WorkItemLifecycle.VERIFIED for item in registry.work_items(task.task_id)
    )


@pytest.mark.parametrize(
    "interrupted_by",
    [
        pytest.param("fixture.interrupted", id="ordinary interruption"),
        pytest.param("spawn.tree_memory_limit", id="memory limit requires explicit recovery"),
    ],
)
def test_a_held_recovery_reads_as_queued_and_a_stopped_admission_never_as_running(
    tmp_path: Path,
    interrupted_by: str,
) -> None:
    """Control: Held recoveries read queued; stopped admissions never read running."""

    now = datetime.now(UTC)
    held, release = Event(), Event()
    with WorkspaceApplicationSession.acquire(tmp_path) as session:
        registry = session.task_control_registry

        def admitted(salt: str) -> TaskRecord:
            envelope, goal, plan = task_contract(salt=salt)
            return registry.admit(
                input_envelope=envelope, goal=goal, plan=plan, observed_at=now
            ).record

        class Stops(_FixtureTaskAdapter):
            def execute_stage(self, *, task, execution, work_item):
                del task, execution, work_item
                return StageExecutionResult(
                    disposition=StageDisposition.BLOCKED, failure_code="fixture.stopped"
                )

        stopped = admitted("stopped")
        runner = TaskControlRunner(
            registry=registry,
            adapters={Stops.task_kind: Stops()},
            runtime_path=str(tmp_path / "task-runtime.sqlite"),
            clock=lambda: now,
        )
        try:
            assert runner.run_next(expected_task_id=stopped.task_id).lifecycle is (
                TaskLifecycle.BLOCKED
            )
        finally:
            runner.close()
        recovering = registry.mark_recovery_required(
            task_id=admitted("recovering").task_id,
            failure_code=interrupted_by,
            observed_at=now,
        )

        class Found:
            command_kind = "factor_research"

            def __init__(self, task: TaskRecord, *, hold: bool) -> None:
                self.task, self.hold = task, hold

            def admit(self) -> CommandAdmission:
                found = registry.task(self.task.task_id)
                return CommandAdmission(found.task_id, found.lifecycle.value)

            def execute(self, task_id):
                del task_id
                if self.hold:
                    held.set()
                    assert release.wait(10)

        dispatcher = LocalBackgroundDispatcher(registry)
        try:
            command = Found(recovering, hold=True)
            commands = {"factor_research": command}
            if interrupted_by == "spawn.tree_memory_limit":
                assert dispatcher.resume(commands) == ()
                assert registry.task(recovering.task_id).failure_code == interrupted_by
                assert (
                    dispatcher.status(recovering.task_id).lifecycle
                    is TaskLifecycle.RECOVERY_REQUIRED
                )
                assert dispatcher.resume(commands, only_task_id=recovering.task_id) == (
                    recovering.task_id,
                )
            else:  # a stopped Task resumes only through its recovery, never a submitted command
                dispatcher.resume(commands, only_task_id=recovering.task_id)
            assert held.wait(10)
            assert dispatcher.status(recovering.task_id).lifecycle is TaskLifecycle.QUEUED
            dispatcher.submit(Found(stopped, hold=False))
            assert not dispatcher.command_running(stopped.task_id)
            assert dispatcher.status(stopped.task_id).lifecycle is TaskLifecycle.BLOCKED
            release.set()
            dispatcher.drain_for_tests()
            assert dispatcher.status(recovering.task_id).lifecycle is (
                TaskLifecycle.RECOVERY_REQUIRED
            )
        finally:
            release.set()
            dispatcher.close()


class _SessionCommand:
    """One Task admitted and run through the session, as its owner's request does."""

    command_kind = "factor_research"

    def __init__(self, session, salt, adapter, now, finished=None) -> None:
        self.session, self.salt, self.adapter, self.now = session, salt, adapter, now
        self.finished = [] if finished is None else finished

    def admit(self) -> CommandAdmission:
        envelope, goal, plan = task_contract(salt=self.salt)
        registry = self.session.task_control_registry
        task = registry.admit(
            input_envelope=envelope, goal=goal, plan=plan, observed_at=self.now
        ).record
        return CommandAdmission(task.task_id, task.lifecycle.value)

    def execute(self, task_id, *, expected_task_hash=None):
        task = self.session.task_control_registry.task(task_id)
        ended = self.session.execute_admitted(
            task, self.adapter, lambda: self.now, expected_task_hash
        )
        if ended is not None and ended.lifecycle is TaskLifecycle.SUCCEEDED:
            self.finished.append(self.salt)


@pytest.mark.parametrize("frees", ["RESUMED", "CANCELLED"])
def test_tasks_admitted_behind_a_deferral_start_once_it_frees_in_admission_order(
    tmp_path: Path, frees: str
) -> None:
    """Tasks admitted behind a deferral start once it frees in admission order."""

    now = datetime.now(UTC)
    set_tasks_waiting(tmp_path, 2, now)
    with WorkspaceApplicationSession.acquire(tmp_path) as session:
        registry = session.task_control_registry
        finished: list[str] = []

        def command(salt: str, adapter: _FixtureTaskAdapter) -> _SessionCommand:
            return _SessionCommand(session, salt, adapter, now, finished)

        deferring = command("deferred", _FixtureTaskAdapter(defer_once=True))

        def recovery_commands():
            assert registry.tasks(), "recovery commands opened without a Task to own"
            return {"factor_research": deferring}

        dispatcher = LocalBackgroundDispatcher(registry, version_moved_error=TaskTransitionRejected)
        try:
            assert dispatcher.resume(recovery_commands) == ()
            held = dispatcher.submit(deferring).task_id
            dispatcher.drain_for_tests()
            assert registry.task(held).lifecycle is TaskLifecycle.DEFERRED
            behind = {
                salt: dispatcher.submit(command(salt, _FixtureTaskAdapter())).task_id
                for salt in ("second", "third")
            }
            dispatcher.drain_for_tests()
            for task_id in behind.values():
                # Each waiting task remains queued and healthy.
                assert registry.task(task_id).lifecycle is TaskLifecycle.QUEUED
                assert dispatcher.command_running(task_id)
                assert dispatcher.failure(task_id) is None
            assert finished == []
            if frees == "RESUMED":
                registry.mark_recovery_required(
                    task_id=held, failure_code="RETRY_DUE", observed_at=now
                )
                assert dispatcher.resume(recovery_commands, only_task_id=held) == (held,)
            else:
                assert dispatcher.request_cancel(held)
                assert registry.task(held).lifecycle is TaskLifecycle.CANCELLED
            dispatcher.drain_for_tests()
            assert finished == (
                ["deferred", "second", "third"] if frees == "RESUMED" else ["second", "third"]
            )
            for task_id in behind.values():
                assert registry.task(task_id).lifecycle is TaskLifecycle.SUCCEEDED
                assert dispatcher.failure(task_id) is None
                assert not dispatcher.command_running(task_id)
        finally:
            dispatcher.close()


@pytest.mark.proves("task_control.a_start_refused_for_good_ends_its_task")
def test_a_start_refused_for_good_ends_its_task_and_the_next_one_starts(tmp_path: Path) -> None:
    """A start refused for good ends its queued Task BLOCKED, and the one behind it runs."""
    now = datetime.now(UTC)
    set_tasks_waiting(tmp_path, 2, now)
    with WorkspaceApplicationSession.acquire(tmp_path) as session:
        registry = session.task_control_registry

        class Refusing(_FixtureTaskAdapter):
            def compatibility(self, task):
                raise TaskStartRefused("research_update.binding_changed")

        dispatcher = LocalBackgroundDispatcher(registry, version_moved_error=TaskTransitionRejected)
        sent = lambda salt, adapter: dispatcher.submit(_SessionCommand(session, salt, adapter, now))
        try:
            refused, behind = (
                sent(*each).task_id
                for each in [("refused", Refusing()), ("behind", _FixtureTaskAdapter())]
            )
            dispatcher.drain_for_tests()
            task = registry.task(refused)
            ended = (task.lifecycle, task.failure_code, task.started_at, task.latest_execution_id)
            assert ended == (
                TaskLifecycle.BLOCKED,
                "research_update.binding_changed",
                None,
                None,
            ), task
            assert dispatcher.failure(refused) is None and not dispatcher.command_running(refused)
            done = registry.task(behind)
            assert done.lifecycle is TaskLifecycle.SUCCEEDED
            later = {
                "expected_task_hash": done.record_hash,
                "failure_code": "x",
                "observed_at": now,
            }
            with pytest.raises(TaskTransitionRejected, match="start_refused_task_not_queued"):
                registry.refuse_start(task_id=behind, **later)  # a Task no longer queued stays
        finally:
            dispatcher.close()


class _RefusingContract(BaseModel):
    value: str

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def refuse(self) -> _RefusingContract:
        raise ValueError("risk_research.covariance_chunk_identity_invalid")


def test_failure_code_from_names_the_refusal_inside_a_validation_report() -> None:
    with pytest.raises(ValidationError) as caught:
        _RefusingContract(value="tampered")
    report = str(caught.value)
    assert "\n" in report and len(report) > FAILURE_CODE_MAX_LENGTH
    assert failure_code_from(caught.value) == "risk_research.covariance_chunk_identity_invalid"
    assert failure_code_from(ValueError("x" * 300)) == "x" * FAILURE_CODE_MAX_LENGTH
    assert failure_code_from(RuntimeError("plain refusal")) == "plain refusal"


class _RefusingTaskAdapter(_FixtureTaskAdapter):
    """A stage that reports a refusal longer than the work-item record accepts."""

    refusal = "risk_research.covariance_chunk_identity_invalid:" + "checkpoint " * 24

    def __init__(self, refusal_phase: str) -> None:
        super().__init__()
        self.refusal_phase = refusal_phase
        self.interrupted = False

    def execute_stage(self, *, task, execution, work_item):
        if self.refusal_phase != "execute":
            return super().execute_stage(task=task, execution=execution, work_item=work_item)
        del task, execution
        self.executed.append(work_item.stage_id)
        return StageExecutionResult(StageDisposition.BLOCKED, failure_code=self.refusal)

    def verify_stage(self, *, task, execution, work_item, evidence):
        del task, execution, work_item, evidence
        if self.refusal_phase == "recovery" and not self.interrupted:
            self.interrupted = True
            raise RuntimeError("simulated process interruption")
        return StageExecutionResult(StageDisposition.BLOCKED, failure_code=self.refusal)


@pytest.mark.parametrize("refusal_phase", ["execute", "verify", "recovery"])
def test_runner_records_an_overlong_stage_refusal_as_a_block(
    tmp_path: Path, refusal_phase: str
) -> None:
    now = datetime(2026, 9, 16, 9, tzinfo=UTC)
    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
    )
    envelope, goal, plan = task_contract(salt="overlong-refusal")
    task = registry.admit(input_envelope=envelope, goal=goal, plan=plan, observed_at=now).record
    adapter = _RefusingTaskAdapter(refusal_phase)
    assert len(adapter.refusal) > FAILURE_CODE_MAX_LENGTH
    runner = TaskControlRunner(
        registry=registry,
        adapters={adapter.task_kind: adapter},
        runtime_path=str(tmp_path / "task-runtime.sqlite"),
        clock=lambda: now + timedelta(seconds=1),
        heartbeat_seconds=0.01,
    )
    try:
        if refusal_phase == "recovery":
            with pytest.raises(RuntimeError, match="simulated process interruption"):
                runner.run_next()
            result = runner.recover(task.task_id)
        else:
            result = runner.run_next()
    finally:
        runner.close()

    assert result is not None and result.lifecycle is TaskLifecycle.BLOCKED
    blocked = registry.task(task.task_id)
    assert blocked.lifecycle is TaskLifecycle.BLOCKED
    assert blocked.failure_code == adapter.refusal[:FAILURE_CODE_MAX_LENGTH]
    assert blocked.failure_code.startswith("risk_research.covariance_chunk_identity_invalid:")
    item = next(
        state for state in registry.work_items(task.task_id) if state.stage_id == "resolve_inputs"
    )
    assert item.lifecycle is WorkItemLifecycle.BLOCKED
    assert item.failure_code == blocked.failure_code
    assert adapter.executed == ["resolve_inputs"]


class _ExhaustedTaskAdapter(_FixtureTaskAdapter):
    """A stage whose owner blocks with what it saw: the machine out of memory."""

    cause = StageFailureCause.from_facts(
        {
            "exception_type": "ImportError",
            "detail": "DLL load failed while importing _multiarray_umath:\n  The paging file is "
            "too small for this operation to complete. " + "x" * 600,
            "step": "base_feature_materialization",
            "unit": "listing-a",
            "first_session": "2026-09-01",
            "last_session": "2026-09-15",
        }
    )

    def execute_stage(self, *, task, execution, work_item):
        del task, execution
        self.executed.append(work_item.stage_id)
        return StageExecutionResult(
            StageDisposition.BLOCKED,
            failure_code="feature.materialization_failed",
            failure_cause=self.cause,
        )


def test_a_blocked_stage_keeps_the_cause_its_owner_saw(tmp_path: Path) -> None:
    """A blocked stage keeps the cause its owner saw."""

    now = datetime(2026, 10, 2, 9, tzinfo=UTC)
    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
    )
    envelope, goal, plan = task_contract(salt="exhausted-stage")
    task = registry.admit(input_envelope=envelope, goal=goal, plan=plan, observed_at=now).record
    sealed_before = registry.work_items(task.task_id)[0]
    adapter = _ExhaustedTaskAdapter()
    assert adapter.cause is not None
    runner = TaskControlRunner(
        registry=registry,
        adapters={adapter.task_kind: adapter},
        runtime_path=str(tmp_path / "task-runtime.sqlite"),
        clock=lambda: now + timedelta(seconds=1),
        heartbeat_seconds=0.01,
    )
    try:
        runner.run_next()
    finally:
        runner.close()

    item = next(
        state
        for state in registry.work_items(task.task_id)
        if state.lifecycle is WorkItemLifecycle.BLOCKED
    )
    assert item.failure_code == "feature.materialization_failed"
    assert item.failure_cause == adapter.cause
    assert item.failure_cause.detail.startswith("DLL load failed while importing _multiarray")
    assert len(item.failure_cause.detail) == 400 and "\n" not in item.failure_cause.detail
    assert item.failure_cause.first_session.isoformat() == "2026-09-01"
    details = registry._read(
        lambda connection: connection.execute(
            "SELECT details_json FROM workspace_task_event WHERE task_id = ? AND kind = ?",
            [str(task.task_id), "work_item.blocked"],
        ).fetchone()
    )
    assert json.loads(details[0])["failure_cause"] == adapter.cause.model_dump(mode="json")
    view = build_task_recovery_view(
        snapshot=registry.board(task.task_id),
        running=False,
        worker_failure=None,
        heartbeats=TaskHeartbeatReadout(signals=(), unreadable=()),
        recoverable_kinds=(),
        observed_at=now + timedelta(seconds=2),
        replans={},
    )
    assert view.stop is not None and view.stop.cause == adapter.cause

    # A state stored before causes existed has no such field, and its hash never covered one.
    stored = sealed_before.model_dump(mode="json")
    del stored["failure_cause"]
    sealed = stored.pop("state_hash")
    assert canonical_hash(stored) == sealed
    assert WorkItemState.model_validate({**stored, "state_hash": sealed}) == sealed_before
    # Facts without an exception type name no cause, and never stop the block being recorded.
    assert StageFailureCause.from_facts({"detail": "no type"}) is None
    assert StageFailureCause.from_facts({"exception_type": "E", "first_session": "x"}) is None


def test_blocked_task_recovery_requires_explicit_matching_failure(tmp_path: Path) -> None:
    now = datetime(2026, 8, 12, 5, tzinfo=UTC)
    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
    )
    envelope, goal, plan = task_contract()
    registry.admit(input_envelope=envelope, goal=goal, plan=plan, observed_at=now)
    started = registry.start_next(
        compatibility=compatibility(plan),
        worker_instance_id=uuid4(),
        observed_at=now,
    )
    assert started is not None
    running, execution = started
    registry.begin_work_item(
        task_id=running.task_id,
        execution_id=execution.execution_id,
        stage_id="resolve_inputs",
        observed_at=now,
    )
    blocked = registry.block_work_item(
        task_id=running.task_id,
        execution_id=execution.execution_id,
        stage_id="resolve_inputs",
        failure_code="FIXABLE_CONTRACT_WIRING",
        observed_at=now,
    )

    unchanged = registry.mark_recovery_required(
        task_id=blocked.task_id,
        failure_code="FIXABLE_CONTRACT_WIRING",
        observed_at=now + timedelta(seconds=1),
    )
    assert unchanged.lifecycle is TaskLifecycle.BLOCKED
    # A reopening confirmed against one version is written against that version
    # or not at all: the version the person saw is BLOCKED, a competing
    # confirmation moves the Task first, and the second confirmation finds the
    # Task gone from the version it confirmed and applies nothing.
    confirmed = blocked.record_hash
    with pytest.raises(TaskVersionStale):
        registry.mark_recovery_required(
            task_id=blocked.task_id,
            failure_code="FIXABLE_CONTRACT_WIRING",
            observed_at=now + timedelta(seconds=2),
            allow_blocked=True,
            expected_task_hash="0" * 64,
        )
    assert registry.task(blocked.task_id).lifecycle is TaskLifecycle.BLOCKED
    reopened = registry.mark_recovery_required(
        task_id=blocked.task_id,
        failure_code="FIXABLE_CONTRACT_WIRING",
        observed_at=now + timedelta(seconds=2),
        allow_blocked=True,
        expected_task_hash=confirmed,
    )
    assert reopened.lifecycle is TaskLifecycle.RECOVERY_REQUIRED
    assert reopened.record_hash != confirmed
    with pytest.raises(TaskVersionStale):
        registry.mark_recovery_required(
            task_id=blocked.task_id,
            failure_code="FIXABLE_CONTRACT_WIRING",
            observed_at=now + timedelta(seconds=3),
            allow_blocked=True,
            expected_task_hash=confirmed,
        )
    assert registry.task(blocked.task_id) == reopened, "the stale loser changed nothing"


def test_a_versionless_cancel_aims_again_at_a_moving_task() -> None:
    """A versionless cancel aims again at a moving task."""

    class MovingPort:
        def __init__(self, moves: int, *, terminal: bool = False) -> None:
            self.version = 0
            self.moves = moves
            self.terminal = terminal
            self.requests: list[str] = []

        def safe_projection(self, task_id):
            return SimpleNamespace(
                task_id=task_id,
                task_record_hash=f"v{self.version}",
                lifecycle=TaskLifecycle.RUNNING,
            )

        def latest_safe_projections(self):
            return ()

        def tasks(self):
            return ()

        def request_cancel(self, *, task_id, expected_task_hash, observed_at):
            self.requests.append(expected_task_hash)
            if self.terminal:
                raise TaskTransitionRejected("terminal task cannot be cancelled")
            if self.moves > 0:
                self.moves -= 1
                self.version += 1
                raise TaskVersionStale("cancel command observed a stale task version")
            return object()

        def finalize_cancel_after_writer_stopped(self, **_values):
            raise AssertionError("no owned idle work here")

    def dispatcher_over(port: MovingPort) -> LocalBackgroundDispatcher:
        return LocalBackgroundDispatcher(
            status_port=port,  # type: ignore[arg-type]
            version_moved_error=TaskTransitionRejected,
            version_stale_error=TaskVersionStale,
        )

    moving = MovingPort(moves=3)
    assert dispatcher_over(moving).request_cancel(uuid4()) is True
    assert moving.requests == ["v0", "v1", "v2", "v3"], "aimed again at each version it found"
    runaway = MovingPort(moves=CANCEL_REAIM_LIMIT + 3)
    assert dispatcher_over(runaway).request_cancel(uuid4()) is False
    assert len(runaway.requests) == CANCEL_REAIM_LIMIT
    confirmed = MovingPort(moves=1)
    with pytest.raises(TaskVersionMovedError, match="cancel_version_stale"):
        dispatcher_over(confirmed).request_cancel(uuid4(), expected_task_hash="v0")
    assert confirmed.requests == ["v0"], "a confirmed version is aimed once"
    terminal = MovingPort(moves=0, terminal=True)
    assert dispatcher_over(terminal).request_cancel(uuid4()) is False
    assert len(terminal.requests) == 1, "a terminal refusal is not retried"


def _chains_contract(chains: int, *, salt: str):
    """`chains` independent two-stage chains (`c0_first` -> `c0_second`, ...)."""

    envelope = TaskInputEnvelope.create(
        task_kind="factor_research",
        input_schema_id="factor-research.confirmed-mandate",
        payload={"chains": chains, "salt": salt},
    )
    goal = ResearchGoal.create(
        goal_kind="RUN_FACTOR_RESEARCH",
        input_hash=envelope.input_hash,
        deliverable_kind="ResearchDeskFactorInput",
        summary="Independent chains.",
    )
    items = tuple(
        definition
        for index in range(chains)
        for definition in (
            work_item(f"c{index}_first"),
            work_item(f"c{index}_second", dependencies=(f"c{index}_first",)),
        )
    )
    plan = ResearchPlan.create(
        goal_hash=goal.goal_hash,
        workflow_definition_hash=digest("chains-workflow"),
        verifier_catalog_hash=digest("chains-verifiers"),
        work_items=items,
    )
    return envelope, goal, plan


class _ChainsAdapter:
    """Declares a width; records what ran at once, on which thread, after what."""

    task_kind = "factor_research"

    def __init__(self, registry, *, width: int, fail: str | None = None, block: str | None = None):
        self.registry = registry
        self.width = width
        self.fail = fail
        self.fail_verification = False
        self.block = block
        self.lock = Lock()
        self.running = 0
        self.most = 0
        self.threads: set[int] = set()
        self.order: list[str] = []
        self.first_stages_met = Event()
        self.seen_verified: dict[str, set[str]] = {}

    def concurrent_work_items(self, task) -> int:
        del task
        return self.width

    def compatibility(self, task):
        return compatibility(task.plan)

    def execute_stage(self, *, task, execution, work_item):
        del execution
        stage = work_item.stage_id
        with self.lock:
            self.running += 1
            self.most = max(self.most, self.running)
            self.threads.add(get_ident())
            if self.running >= min(2, self.width):
                self.first_stages_met.set()
        try:
            # Wait until two items run at once (a width of one never waits).
            self.first_stages_met.wait(timeout=5.0)
            self.seen_verified[stage] = {
                item.stage_id
                for item in self.registry.work_items(task.task_id)
                if item.lifecycle is WorkItemLifecycle.VERIFIED
            }
            if stage == self.fail and not self.fail_verification:
                raise RuntimeError("simulated failure of one item")
            if stage == self.block:
                return StageExecutionResult(
                    disposition=StageDisposition.BLOCKED, failure_code="FIXTURE_BLOCKED"
                )
            return StageExecutionResult(
                disposition=StageDisposition.READY,
                evidence=(
                    TaskEvidence(
                        evidence_kind="fixture",
                        reference=f"playpen://chains/{stage}",
                        content_hash=digest(stage),
                    ),
                ),
            )
        finally:
            with self.lock:
                self.running -= 1
                self.order.append(stage)

    def verify_stage(self, *, task, execution, work_item, evidence):
        del task, execution
        if work_item.stage_id == self.fail and self.fail_verification:
            raise RuntimeError("simulated failure of one item")
        return evidence


def _run_chains(tmp_path: Path, adapter_of, *, chains: int = 3, salt: str, width=None):
    now = datetime(2026, 9, 25, 12, tzinfo=UTC)
    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
    )
    envelope, goal, plan = _chains_contract(chains, salt=salt)
    task = registry.admit(input_envelope=envelope, goal=goal, plan=plan, observed_at=now).record
    adapter = adapter_of(registry)
    runner = TaskControlRunner(
        registry=registry,
        adapters={adapter.task_kind: adapter},
        runtime_path=str(tmp_path / "task-runtime.sqlite"),
        clock=lambda: now,
        heartbeat_seconds=0.01,
        width=width,
    )
    return registry, task, adapter, runner


def test_independent_work_items_run_at_once_within_the_declared_width(tmp_path: Path) -> None:
    """Independent work items run at once within the declared width."""

    registry, task, adapter, runner = _run_chains(
        tmp_path, lambda registry: _ChainsAdapter(registry, width=2), salt="width-two"
    )
    try:
        completed = runner.run_next()
    finally:
        runner.close()
    assert completed is not None and completed.lifecycle is TaskLifecycle.SUCCEEDED
    assert completed.active_work_item_id is None
    assert adapter.most == 2, "two items ran at once, never three"
    assert get_ident() not in adapter.threads, "a declared width runs on worker threads"
    for index in range(3):
        assert f"c{index}_first" in adapter.seen_verified[f"c{index}_second"]
    assert all(
        item.lifecycle is WorkItemLifecycle.VERIFIED for item in registry.work_items(task.task_id)
    )
    assert len(registry.stage_receipts(task.task_id)) == 6


def test_a_tasks_width_stays_within_its_cpu_budget(tmp_path: Path) -> None:
    """A task's execution width stays within its CPU budget."""

    registry, task, adapter, runner = _run_chains(
        tmp_path, lambda registry: _ChainsAdapter(registry, width=3), salt="budget-two", width=2
    )
    try:
        completed = runner.run_next()
    finally:
        runner.close()
    assert completed is not None and completed.lifecycle is TaskLifecycle.SUCCEEDED
    assert adapter.most == 2, "the budget's two cores, never the adapter's three"
    assert all(
        item.lifecycle is WorkItemLifecycle.VERIFIED for item in registry.work_items(task.task_id)
    )


def test_an_adapter_that_declares_no_width_runs_one_item_inline(tmp_path: Path) -> None:
    """requirement: every other domain is unchanged -- one item at a time, on
    the runner's own thread, in plan order."""

    _registry, _task, adapter, runner = _run_chains(
        tmp_path, lambda registry: _ChainsAdapter(registry, width=1), salt="width-one"
    )
    try:
        completed = runner.run_next()
    finally:
        runner.close()
    assert completed is not None and completed.lifecycle is TaskLifecycle.SUCCEEDED
    assert adapter.most == 1 and adapter.threads == {get_ident()}
    assert adapter.order == [
        "c0_first",
        "c0_second",
        "c1_first",
        "c1_second",
        "c2_first",
        "c2_second",
    ]


@pytest.mark.parametrize("fail_verification", [False, True], ids=["execute", "verify"])
def test_a_failing_item_waits_for_the_others_and_leaves_the_task_to_recovery(
    tmp_path: Path,
    fail_verification: bool,
) -> None:
    """requirement: an item that raises stops the run only after every item
    running beside it finished -- no worker outlives the execution -- and the
    Task is RECOVERY_REQUIRED; recovery completes it from the verified prefix."""

    registry, task, adapter, runner = _run_chains(
        tmp_path,
        lambda registry: _ChainsAdapter(registry, width=2, fail="c0_first"),
        chains=2,
        salt="width-failure",
    )
    adapter.fail_verification = fail_verification
    try:
        with pytest.raises(RuntimeError, match="simulated failure of one item"):
            runner.run_next()
        assert adapter.running == 0, "the item beside the failure finished first"
        snapshot = registry.board(task.task_id)
        assert snapshot.task.lifecycle is TaskLifecycle.RECOVERY_REQUIRED
        view = build_task_recovery_view(
            snapshot=snapshot,
            running=False,
            worker_failure=None,
            heartbeats=TaskHeartbeatReadout(signals=(), unreadable=()),
            recoverable_kinds=(),
            observed_at=snapshot.task.updated_at,
            replans={},
        )
        assert view.stop is not None and view.stop.stage_id == "c0_first"
        assert view.stop.cause is not None and view.stop.cause.exception_type == "RuntimeError"
        assert (view.stop.cause.step or "").startswith(f"{Path(__file__).name}:")
        assert {
            item.stage_id: item.failure_cause
            for item in snapshot.work_items
            if item.failure_cause is not None
        } == {"c0_first": view.stop.cause}
        adapter.fail = None
        recovered = runner.recover(task.task_id)
    finally:
        runner.close()
    assert recovered.lifecycle is TaskLifecycle.SUCCEEDED


def test_a_blocked_item_keeps_the_work_that_completed_beside_it(tmp_path: Path) -> None:
    """requirement: a block is recorded after the items running beside it
    finish; what they completed is verified (a later run carries it), and the
    Task is BLOCKED under the blocking item's code."""

    registry, task, _adapter, runner = _run_chains(
        tmp_path,
        lambda registry: _ChainsAdapter(registry, width=2, block="c0_first"),
        chains=2,
        salt="width-block",
    )
    try:
        blocked = runner.run_next()
    finally:
        runner.close()
    assert blocked is not None and blocked.lifecycle is TaskLifecycle.BLOCKED
    assert blocked.failure_code == "FIXTURE_BLOCKED"
    states = {item.stage_id: item.lifecycle for item in registry.work_items(task.task_id)}
    assert states["c0_first"] is WorkItemLifecycle.BLOCKED
    assert states["c1_first"] is WorkItemLifecycle.VERIFIED
    assert states["c0_second"] is WorkItemLifecycle.PENDING


@pytest.mark.parametrize(
    "task_kind",
    sorted(
        key.removeprefix("task_kind:")
        for key in runtime_json("config/registries/formats.json")["entries"]
        if key.startswith("task_kind:")
    ),
    ids=str,
)
def test_every_registered_task_kind_retains_a_child_start_stop_and_can_recover(
    task_kind, tmp_path, monkeypatch
):
    """TE12: the shared runner holds the stop for the complete registered Task-kind class."""

    from alphalattice.control.product_host.composition import application_session
    from alphalattice.control.task_control import child
    from alphalattice.control.task_control.child import run_in_child

    # The child's place starts empty, so the call below must start a worker: one a test before
    # left kept is retired here, in this process, and no child imports anything to end it.
    for worker, pool in list(child._WORKERS.items()):
        child._retire_worker(worker, pool)
    assert not child._WORKERS
    now = datetime(2026, 10, 3, 12, tzinfo=UTC)
    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
    )

    def admit(salt, observed_at):
        original, _, original_plan = task_contract(salt=salt)
        envelope = TaskInputEnvelope.create(
            task_kind=task_kind, input_schema_id=original.input_schema_id, payload=original.payload
        )
        goal = ResearchGoal.create(
            goal_kind="RUN_FACTOR_RESEARCH",
            input_hash=envelope.input_hash,
            deliverable_kind="ResearchDeskFactorInput",
            summary="Exercise the common child start seam.",
        )
        plan = ResearchPlan.create(
            goal_hash=goal.goal_hash,
            workflow_definition_hash=original_plan.workflow_definition_hash,
            verifier_catalog_hash=original_plan.verifier_catalog_hash,
            work_items=original_plan.work_items,
        )
        return registry.admit(
            input_envelope=envelope, goal=goal, plan=plan, observed_at=observed_at
        ).record

    # Preparation and the Daily start a worker before their first work item.
    ahead = task_kind in {"workspace_preparation", "portfolio_public_watermark_advancement"}
    if ahead:
        set_tasks_waiting(tmp_path, 2, now)
    admitted = admit(task_kind, now)
    successor = admit("after-preparation", now + timedelta(seconds=1)) if ahead else None

    class ChildStartAdapter(_FixtureTaskAdapter):
        needs_child = True
        entered = 0

        def execute_stage(self, **arguments):
            self.entered += 1
            if self.needs_child:
                run_in_child("builtins:str", {})
            return super().execute_stage(**arguments)

    adapter = ChildStartAdapter()
    adapter.task_kind = task_kind
    projections = []
    runtime = tmp_path / "runtime.sqlite"
    session = SimpleNamespace(
        workspace=tmp_path,
        task_control_registry=registry,
        runtime_path=runtime,
        processor="test",
        scratch_epoch=str(uuid4()),
        verified_run=VerifiedRun(),
    )
    session.task_resources = partial(WorkspaceApplicationSession.task_resources, session)

    def clock():
        return now + timedelta(seconds=2)

    runner = TaskControlRunner(
        registry=registry,
        adapters={task_kind: adapter},
        runtime_path=str(runtime),
        clock=clock,
        projection_sink=projections.append,
        heartbeat_seconds=0.01,
    )

    def cannot_start(process):
        raise OSError(1455, "fixture paging file too small")

    try:
        with monkeypatch.context() as patch:
            patch.setattr(multiprocessing.get_context("spawn").Process, "start", cannot_start)
            if ahead:
                patch.setattr(
                    application_session,
                    "TaskControlRunner",
                    partial(TaskControlRunner, projection_sink=projections.append),
                )
                stopped = WorkspaceApplicationSession.execute_admitted(
                    session, admitted, adapter, clock
                )
            else:
                stopped = runner.run_next()
        assert stopped is not None and stopped.task_id == admitted.task_id
        assert stopped.lifecycle is TaskLifecycle.RECOVERY_REQUIRED
        assert stopped.failure_code == "task_control.child_start_failed"
        assert registry.task(admitted.task_id) == stopped
        assert projections[-1].latest_failure_code == stopped.failure_code
        assert adapter.executed == []  # first attempt; no repeated untyped interruption
        # A Task that starts its worker ahead stops at claim, before its first stage runs.
        assert adapter.entered == (0 if ahead else 1)
        if successor is not None:
            assert registry.queued_task().task_id == successor.task_id
        adapter.needs_child = False
        recovered = runner.recover(admitted.task_id, expected_task_hash=stopped.record_hash)
        assert (
            recovered.task_id == admitted.task_id and recovered.lifecycle is TaskLifecycle.SUCCEEDED
        )
    finally:
        runner.close()


@pytest.mark.parametrize("phase", ["verify", "stored_recovery", "verified_prefix"])
def test_a_child_start_stop_preserves_verification_evidence(phase, tmp_path):
    """unavailable verification is never evidence invalidation on either recovery path."""
    from alphalattice.control.task_control.child import ChildStartFailed

    now = datetime(2026, 10, 3, 12, tzinfo=UTC)
    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
    )
    envelope, goal, plan = task_contract(salt=phase)
    admitted = registry.admit(input_envelope=envelope, goal=goal, plan=plan, observed_at=now).record

    class VerificationAdapter(_FixtureTaskAdapter):
        fail_verification = phase == "verify"
        interrupt_verification = phase == "stored_recovery"
        interrupt_execution = phase == "verified_prefix"

        def execute_stage(self, **arguments):
            if self.interrupt_execution and arguments["work_item"].stage_id == "publish_result":
                raise RuntimeError("fixture stop after verified prefix")
            return super().execute_stage(**arguments)

        def verify_stage(self, **arguments):
            if self.interrupt_verification:
                raise RuntimeError("fixture stop before receipt")
            if self.fail_verification:
                raise ChildStartFailed(OSError(1455, "fixture child cannot start"))
            return super().verify_stage(**arguments)

    adapter = VerificationAdapter()
    runner = TaskControlRunner(
        registry=registry,
        adapters={adapter.task_kind: adapter},
        runtime_path=str(tmp_path / "runtime.sqlite"),
        clock=lambda: now + timedelta(seconds=1),
        heartbeat_seconds=0.01,
    )
    try:
        if phase == "verify":
            stopped = runner.run_next()
        else:
            with pytest.raises(RuntimeError, match="fixture stop"):
                runner.run_next()
            before = registry.work_items(admitted.task_id)
            adapter.interrupt_verification = False
            adapter.interrupt_execution = False
            adapter.fail_verification = True
            stopped = runner.recover(admitted.task_id)
            after = registry.work_items(admitted.task_id)
            # Restart resets an interrupted, unverified item to pending before prefix checking.
            # The saved/verified item must keep its lifecycle and exact evidence through refusal.
            assert (after[0].lifecycle, after[0].evidence) == (
                before[0].lifecycle,
                before[0].evidence,
            )
            if phase == "verified_prefix":
                assert before[1].lifecycle is WorkItemLifecycle.IN_PROGRESS
                assert after[1].lifecycle is WorkItemLifecycle.PENDING
        assert stopped.lifecycle is TaskLifecycle.RECOVERY_REQUIRED
        assert stopped.failure_code == "task_control.child_start_failed"
        first = registry.work_items(admitted.task_id)[0]
        assert first.evidence
        assert first.lifecycle is (
            WorkItemLifecycle.VERIFIED
            if phase == "verified_prefix"
            else WorkItemLifecycle.READY_FOR_VERIFICATION
        )
        adapter.fail_verification = False
        finished = runner.recover(admitted.task_id)
        assert (
            finished.task_id == admitted.task_id and finished.lifecycle is TaskLifecycle.SUCCEEDED
        )
        assert adapter.executed.count("resolve_inputs") == 1
    finally:
        runner.close()


def test_recovery_links_seal_preview_and_confirmed_successor_in_the_event_journal(
    tmp_path: Path,
) -> None:

    from alphalattice.control.task_control.registry import TaskControlDatabaseAuthorityError

    now = datetime(2026, 8, 21, 12, tzinfo=UTC)
    set_tasks_waiting(tmp_path, 2, now)
    database = resolve_task_control_database(tmp_path)
    registry = DuckDbTaskControlRegistry(database, gate=WorkspaceMutationGate())

    source_input, source_goal, source_plan = task_contract(salt="recovery-source")
    source = registry.admit(
        input_envelope=source_input,
        goal=source_goal,
        plan=source_plan,
        observed_at=now,
    ).record
    stopped_source = registry.mark_recovery_required(
        task_id=source.task_id,
        failure_code="fixture.interrupted",
        observed_at=now + timedelta(seconds=1),
    )
    offered = {
        "operation": "EXPERIMENT_PLAN",
        "research_input_id": "research-input-1",
    }
    preview = registry.record_recovery_link(
        source_task_id=source.task_id,
        source_record_hash=stopped_source.record_hash,
        admission_request=offered,
        observed_at=now + timedelta(seconds=2),
    )
    repeated_preview = registry.record_recovery_link(
        source_task_id=source.task_id,
        source_record_hash=stopped_source.record_hash,
        admission_request=offered,
        observed_at=now + timedelta(seconds=3),
    )
    assert repeated_preview == preview
    assert preview.successor_task_id is None
    assert preview.link_hash == canonical_hash(
        preview.model_dump(mode="json", exclude={"link_hash"})
    )
    assert registry.task(source.task_id).record_hash == stopped_source.record_hash

    successor_input, successor_goal, successor_plan = task_contract(salt="recovery-successor")
    successor = registry.admit(
        input_envelope=successor_input,
        goal=successor_goal,
        plan=successor_plan,
        observed_at=now + timedelta(seconds=4),
    ).record

    with pytest.raises(
        TaskTransitionRejected, match=r"task_control\.recovery_link_preview_required"
    ):
        registry.record_recovery_link(
            source_task_id=source.task_id,
            source_record_hash=stopped_source.record_hash,
            admission_request={**offered, "research_input_id": "other-input"},
            successor_task_id=successor.task_id,
            observed_at=now + timedelta(seconds=5),
        )

    moved_source = registry.mark_recovery_required(
        task_id=source.task_id,
        failure_code="fixture.interrupted",
        observed_at=now + timedelta(seconds=6),
    )
    assert moved_source.record_hash != stopped_source.record_hash
    reopened = DuckDbTaskControlRegistry(database, gate=WorkspaceMutationGate())
    confirmed = reopened.record_recovery_link(
        source_task_id=source.task_id,
        source_record_hash=stopped_source.record_hash,
        admission_request=offered,
        successor_task_id=successor.task_id,
        observed_at=now + timedelta(seconds=7),
    )
    repeated_confirmation = reopened.record_recovery_link(
        source_task_id=source.task_id,
        source_record_hash=stopped_source.record_hash,
        admission_request=offered,
        successor_task_id=successor.task_id,
        observed_at=now + timedelta(seconds=8),
    )

    assert confirmed.successor_task_id == successor.task_id
    assert confirmed.source_record_hash == stopped_source.record_hash
    assert repeated_confirmation == confirmed
    assert reopened.task(source.task_id).record_hash == moved_source.record_hash
    assert reopened.recovery_links(source.task_id) == (preview, confirmed)
    assert reopened.recovery_links() == (preview, confirmed)
    returned = reopened.recovery_links(source.task_id)
    returned[0].admission_request["research_input_id"] = "caller-edited"
    assert reopened.recovery_links(source.task_id) == (preview, confirmed)
    with pytest.raises(TaskVersionStale, match=r"task_control\.recovery_link_source_version_stale"):
        reopened.record_recovery_link(
            source_task_id=source.task_id,
            source_record_hash=stopped_source.record_hash,
            admission_request=offered,
            observed_at=now + timedelta(seconds=8),
        )

    unrelated_input, unrelated_goal, unrelated_plan = task_contract(salt="unrelated-source")
    unrelated = registry.admit(
        input_envelope=unrelated_input,
        goal=unrelated_goal,
        plan=unrelated_plan,
        observed_at=now + timedelta(seconds=9),
    ).record
    unrelated_stopped = registry.mark_recovery_required(
        task_id=unrelated.task_id,
        failure_code="fixture.interrupted",
        observed_at=now + timedelta(seconds=10),
    )
    with pytest.raises(
        TaskTransitionRejected, match=r"task_control\.recovery_link_preview_required"
    ):
        registry.record_recovery_link(
            source_task_id=unrelated.task_id,
            source_record_hash=unrelated_stopped.record_hash,
            admission_request=offered,
            successor_task_id=successor.task_id,
            observed_at=now + timedelta(seconds=11),
        )

    # A fresh owner refuses a broken link seal.
    damaged = preview.model_dump(mode="json")
    damaged["link_hash"] = "f" * 64
    with history.held().unit() as connection:  # a damaged note, appended past its sealed one
        attrs, workspace = connection.execute(
            "SELECT attrs, workspace_id FROM event WHERE type = 'task.noted' AND subject_id = ?"
            " AND json_extract(attrs, '$.kind') = 'task.recovery_link'",
            [str(source.task_id)],
        ).fetchone()
        noted = json.loads(attrs) | {"event_id": str(uuid4())}
        noted["sequence"] += 100
        subject, text = ("task", str(source.task_id)), json.dumps(damaged)
        history.held().record("task.noted", subject, noted, workspace=workspace, text=text)
    fresh = DuckDbTaskControlRegistry(database, gate=WorkspaceMutationGate())
    with pytest.raises(
        TaskControlDatabaseAuthorityError, match=r"task_control\.recovery_link_invalid"
    ):
        fresh.recovery_links(source.task_id)
