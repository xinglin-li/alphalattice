"""Where a Task's stages spend their time: spans, their ledger and their readback (A4)."""

from __future__ import annotations

import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4
from weakref import ref

import pytest

from alphalattice.capabilities.domain_contracts import spans
from alphalattice.capabilities.domain_contracts.bounded_memo import BoundedMemo
from alphalattice.capabilities.domain_contracts.spans import (
    absorb,
    collect,
    readout,
    span,
    spanned,
)
from alphalattice.control.task_control.child import child_calls, run_in_child
from alphalattice.control.task_control.contracts import ResearchPlan, TaskEvidence, TaskLifecycle
from alphalattice.control.task_control.registry import (
    DuckDbTaskControlRegistry,
    resolve_task_control_database,
)
from alphalattice.control.task_control.runner import (
    StageDisposition,
    StageExecutionResult,
    TaskControlRunner,
)
from alphalattice.control.task_control.timing import (
    read_stage_spans,
    stage_spans_path,
    task_timing,
)
from alphalattice.control.workspace_runtime.mutation_gate import WorkspaceMutationGate
from alphalattice.control.workspace_runtime.storage.capacity import StorageCapStore
from alphalattice.kernel.resources import (
    ResourceAmounts,
    ResourceLease,
    ResourceLeftOpen,
    task_resource_lifetime,
    use_resource_lease,
)
from tests.workspace_task_runner.task_control_support import (
    compatibility,
    digest,
    task_contract,
    work_item,
)

HERE = __name__  # this module, wherever it lives


def _rows(value: dict[str, object]) -> dict[tuple[object, object, object], dict[str, object]]:
    return {
        (row["category"], row["detail"], row["origin"]): row
        for row in value["spans"]  # type: ignore[union-attr]
    }


def test_a_span_counts_its_own_time_apart_from_the_spans_it_holds() -> None:
    """requirement (A4): exclusive time is a span's own, less the spans it holds on its thread;
    a span never swallows the exception its block raises, and still counts its time."""

    @spanned("verify", "fixture")
    def checked() -> None:
        time.sleep(0.02)

    with collect() as ledger:
        with span("compute", "outer"):
            time.sleep(0.02)
            with span("read"):
                time.sleep(0.03)
            checked()
        with pytest.raises(ZeroDivisionError), span("compute", "outer"):
            _ = 1 / 0
    rows = _rows(readout(ledger))
    # The work census is off by default: no span names an input, no readout carries its rows.
    assert spans._CENSUS is None and ledger.census_rows == [] and "census" not in readout(ledger)
    outer = rows["compute", "outer", "host"]
    assert outer["count"] == 2
    held = (
        rows["read", None, "host"]["inclusive_seconds"]
        + rows["verify", "fixture", "host"]["inclusive_seconds"]
    )
    assert held >= 0.05
    assert outer["exclusive_seconds"] == pytest.approx(outer["inclusive_seconds"] - held, abs=0.005)
    assert readout(ledger)["wall_seconds"] >= outer["inclusive_seconds"]
    with span("compute"):  # outside a ledger: measured by nothing, harmless
        pass


def test_a_thread_an_owner_starts_counts_toward_the_one_open_ledger(caplog, monkeypatch) -> None:
    """requirement (A4): a thread an owner starts inherits no context, so its spans count
    toward the one open ledger, never a request's; with two open, toward neither, and both say
    they overlapped. A request's rows copy its own thread's spans and move nothing."""

    memo = BoundedMemo(cache_id="threads", retained_size_estimate=lambda k, v: len(v))
    memo["held"] = b"x"

    def work() -> None:
        assert memo["held"] == b"x"
        with span("hash", "thread"):
            time.sleep(0.01)

    with collect() as ledger:
        thread = threading.Thread(target=work)
        thread.start()
        thread.join()
    assert ("hash", "thread", "host") in _rows(readout(ledger))
    assert readout(ledger)["process"]["overlapped"] is False
    assert readout(ledger)["cache_observations"][0]["hits"] == 1

    # A request's rows (`requested`) copy its own thread's spans, read no resource, and leave
    # each span and census record where it went before: the stage ledger, or none.
    read = os.times
    reads: list[int] = []
    monkeypatch.setattr(os, "times", lambda: reads.append(1) or read())  # a resource reading
    with spans.requested() as alone:
        assert spans.active_ledger() is None
        with span("network", "own"):
            pass
    assert not reads and {(r["category"], r["detail"]) for r in alone.rows()} == {
        ("network", "own")
    }
    with collect() as stage, spans.requested() as request:
        assert spans.active_ledger() is stage
        with span("network", "own"):
            thread = threading.Thread(target=work)
            thread.start()
            thread.join()
    assert len(reads) == 2  # the stage ledger's own entry and exit readings alone
    assert {(r["category"], r["detail"]) for r in request.rows()} == {("network", "own")}
    assert {("network", "own", "host"), ("hash", "thread", "host")} <= set(_rows(readout(stage)))
    assert not readout(stage)["process"]["overlapped"]

    with collect() as first, collect() as second:
        thread = threading.Thread(target=work)
        thread.start()
        thread.join()
    assert not readout(first)["spans"] and not readout(second)["spans"]
    assert readout(first)["process"]["overlapped"] and readout(second)["process"]["overlapped"]
    assert not readout(first)["cache_observations"] and not readout(second)["cache_observations"]
    barrier = threading.Barrier(2)

    def scoped(_):
        with collect() as own:
            assert memo["held"] == b"x"
            barrier.wait(timeout=5)
        return readout(own)["cache_observations"][0]["hits"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(scoped, range(2))) == [1, 1]

    lease = ResourceLease(uuid4(), ResourceAmounts(cpu=1))
    owned: BoundedMemo[str, memoryview]
    retained: ref[memoryview]

    def failing_stage() -> None:
        nonlocal owned, retained
        with use_resource_lease(lease), task_resource_lifetime(strict=False):
            owned = BoundedMemo()
            value = memoryview(b"held by the Task")
            retained = ref(value)
            owned["value"] = value
            del value
            raise RuntimeError("stage raised")

    with pytest.raises(RuntimeError, match="stage raised"):
        failing_stage()
    assert retained() is None
    assert "host.resource_left_open: cache at" in caplog.text
    with pytest.raises(ResourceLeftOpen, match=str(lease.holder)):
        _ = owned["value"]
    assert memo["held"] == b"x"


def spanned_work(*, seconds: float, cancelled) -> int:  # type: ignore[no-untyped-def]
    memo = BoundedMemo(cache_id="worker", retained_size_estimate=lambda k, v: len(v))
    memo["held"] = b"worker"
    assert memo["held"] == b"worker"
    with span("fit", "fixture"):
        time.sleep(seconds)
    return 1


def test_a_worker_call_brings_its_spans_back_to_its_stage() -> None:
    """requirement (A4): a Task's call in a worker process keeps its spans, its CPU seconds and
    bytes, and they come back with the answer into the calling stage's ledger, beside the time
    the stage waited for it."""
    with collect() as ledger:
        assert run_in_child(f"{HERE}:spanned_work", {"seconds": 0.05}) == 1
        with child_calls(f"{HERE}:spanned_work", workers=2) as calls:
            for _ in range(3):
                calls.make({"seconds": 0.02})
            assert [calls.answer() for _ in range(3)] == [1, 1, 1]
    value = readout(ledger)
    rows = _rows(value)
    assert rows["fit", "fixture", "worker"]["count"] == 4
    assert rows["fit", "fixture", "worker"]["inclusive_seconds"] >= 0.11
    assert rows["wait", "worker", "host"]["count"] == 4
    assert value["workers"]["calls"] == 4
    assert value["workers"]["wall_seconds"] >= 0.11
    observations = value["cache_observations"]
    assert len({row["instance_ref"] for row in observations}) == 4
    assert all(row["hits"] == 1 and row["retained_bytes_estimate"] == 6 for row in observations)
    assert all(row["origin"] == "worker" and row["source_pid"] > 0 for row in observations)


def test_cache_observations_merge_counts_and_keep_the_latest_instance_gauge(monkeypatch) -> None:
    """Transport keeps scoped counts and each instance's latest retained bytes (estimate)."""
    row = dict(cache_id="fixture", instance_ref="one", source_pid=123)
    row.update(sequence=2, hits=2, misses=1, capacity_evictions=0, retained_bytes_estimate=8)
    row.update(retained_size_status="OBSERVED", missing=[], outcome_scope="LOOKUP")
    missing = row | dict(hits=0, misses=0, sequence=0, retained_bytes_estimate=None)
    missing.update(retained_size_status="UNOBSERVED", missing=["CACHE_RETAINED_BYTES_UNOBSERVED"])
    with collect() as ledger:
        absorb(dict(cache_observations=[missing]))
        absorb(dict(cache_observations=[row], cache_observation_gaps=[]))
        absorb(
            dict(cache_observations=[row | dict(sequence=1, hits=1, retained_bytes_estimate=99)])
        )
    rows = readout(ledger).get("cache_observations", [])
    assert len(rows) == 1
    assert rows[0] == row | dict(hits=3, misses=2, origin="worker")
    snapshot = readout(ledger)
    ledger.observe_cache(row | dict(sequence=3, retained_bytes_estimate=0))
    assert (
        snapshot["cache_observations"][0]["retained_bytes_estimate"],
        snapshot["cache_observation_gaps"],
    ) == (8, ["CACHE_RETAINED_BYTES_UNOBSERVED"])
    from alphalattice.capabilities.domain_contracts import spans

    monkeypatch.setattr(spans, "MAXIMUM_SPAN_KEYS", 2)
    with collect() as limited:
        absorb(
            dict(
                cache_observations=[row | dict(instance_ref=str(i)) for i in range(3)],
                cache_observation_gaps=["FIXTURE_MISSING"],
            )
        )
        absorb({"spans": []})
    bounded = readout(limited)
    assert len(bounded["cache_observations"]) == 2 and bounded["dropped_cache_observations"] == 1
    assert bounded["cache_observation_gaps"] == [
        "CACHE_CHANNEL_UNOBSERVED",
        "CACHE_OBSERVATIONS_DROPPED",
        "FIXTURE_MISSING",
    ]


class _SpannedAdapter:
    task_kind = "factor_research"

    def compatibility(self, task):  # type: ignore[no-untyped-def]
        return compatibility(task.plan)

    def execute_stage(self, *, task, execution, work_item):  # type: ignore[no-untyped-def]
        del task, execution
        with span("compute", work_item.stage_id):
            time.sleep(0.01)
        memo = BoundedMemo(cache_id="stage", retained_size_estimate=lambda k, v: len(v))
        memo["held"] = work_item.stage_id.encode()
        assert memo["held"] == work_item.stage_id.encode()
        kind = {"resolve_inputs": "input_binding", "publish_result": "screening_report"}
        return StageExecutionResult(
            disposition=StageDisposition.READY,
            evidence=(
                TaskEvidence(
                    evidence_kind=kind[work_item.stage_id],
                    reference=f"playpen://runner/{work_item.stage_id}",
                    content_hash=digest(work_item.stage_id),
                ),
            ),
        )

    def verify_stage(self, *, task, execution, work_item, evidence):  # type: ignore[no-untyped-def]
        del task, execution, work_item
        with span("verify", "fixture"):
            return evidence


def test_each_stage_phase_keeps_its_spans_and_its_timing_reads_them_back(tmp_path: Path) -> None:
    """requirement (A4): the runner keeps each stage's execution and verification spans beside
    the Task, and the Task's timing lists them under their stage; a torn line is skipped and a
    Task without spans reads as before."""
    now = datetime(2026, 10, 7, 18, tzinfo=UTC)
    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
    )
    envelope, goal, plan = task_contract(salt="stage-spans")
    task = registry.admit(input_envelope=envelope, goal=goal, plan=plan, observed_at=now).record
    runtime = tmp_path / "runtime" / "task-runtime.sqlite"
    runtime.parent.mkdir(exist_ok=True)

    class Clock:
        def __call__(self):
            return now + timedelta(seconds=1)

        def phase_metadata(self):
            return {"clock_ref": "fixture-clock", "clock_drift": False}

    runner = TaskControlRunner(
        registry=registry,
        adapters={"factor_research": _SpannedAdapter()},
        runtime_path=str(runtime),
        clock=Clock(),
        heartbeat_seconds=0.01,
    )
    try:
        runner.run_next()
    finally:
        runner.close()

    kept_on_log = read_stage_spans(runtime, task.task_id)
    assert len(kept_on_log) == 4
    path = stage_spans_path(runtime, task.task_id)
    assert path == tmp_path / "runtime" / "execution" / "spans" / f"{task.task_id}.jsonl"
    assert not path.exists()
    # The old reader still names a torn legacy source before that source can switch.
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row) + "\n" for row in kept_on_log), encoding="utf-8")
    with path.open("a", encoding="utf-8") as sink:
        sink.write('{"torn": \n')
    diagnostics = []
    kept = read_stage_spans(runtime, task.task_id, diagnostics=diagnostics)
    assert all(row.get("clock_ref") == "fixture-clock" for row in kept)
    assert all(row.get("clock_drift") is False for row in kept)
    assert diagnostics == [{"code": "PHASE_ROW_UNREADABLE", "source": str(path), "line": 5}]
    assert [(value["stage_id"], value["phase"]) for value in kept] == [
        ("resolve_inputs", "execute"),
        ("resolve_inputs", "verify"),
        ("publish_result", "execute"),
        ("publish_result", "verify"),
    ]
    record, items = registry.task_with_work_items(task.task_id)
    timing = task_timing(
        record, items, now=now + timedelta(seconds=2), spans=kept, selected_stage="resolve_inputs"
    )
    assert timing["sampled_at"] == (now + timedelta(seconds=2)).isoformat()
    stages = {stage["stage_id"]: stage for stage in timing["stages"]}  # type: ignore[union-attr]
    assert timing["selected_stage"] is stages["resolve_inputs"]
    assert all(stages[item.stage_id]["updated_at"] == item.updated_at.isoformat() for item in items)
    first = stages["resolve_inputs"]["phases"]
    assert [phase["phase"] for phase in first] == ["execute", "verify"]
    assert ("compute", "resolve_inputs", "host") in _rows(first[0])
    assert ("verify", "fixture", "host") in _rows(first[1])
    assert all(phase["execution_id"] for phase in first)
    assert first[0]["cache_observations"][0]["retained_bytes_estimate"] == 14
    assert first[0]["cache_observations"] == kept[0]["cache_observations"]
    plain = task_timing(record, items, now=now + timedelta(seconds=2), selected_stage="absent")
    assert plain["selected_stage"] is None
    assert all(stage["phases"] == [] for stage in plain["stages"])  # type: ignore[union-attr]
    path.write_bytes(b"\xff")
    diagnostics.clear()
    assert read_stage_spans(runtime, task.task_id, diagnostics=diagnostics) == ()
    assert diagnostics == [{"code": "PHASE_ROWS_UNREADABLE", "source": str(path)}]
    path.unlink()
    assert read_stage_spans(runtime, task.task_id) == kept_on_log


def test_a_stage_gate_refusal_blocks_the_stage_before_its_work(tmp_path: Path) -> None:
    """requirement: the Host's memory check blocks a stage, recoverably, unexecuted."""
    now = datetime(2026, 10, 8, 11, tzinfo=UTC)
    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
    )
    envelope, goal, plan = task_contract(salt="stage-gate")
    task = registry.admit(input_envelope=envelope, goal=goal, plan=plan, observed_at=now).record
    runtime = tmp_path / "runtime" / "task-runtime.sqlite"
    runtime.parent.mkdir(exist_ok=True)
    executed: list[str] = []

    class Recording(_SpannedAdapter):
        def execute_stage(self, *, task, execution, work_item):  # type: ignore[no-untyped-def]
            executed.append(work_item.stage_id)
            return super().execute_stage(task=task, execution=execution, work_item=work_item)

    runner = TaskControlRunner(
        registry=registry,
        adapters={"factor_research": Recording()},
        runtime_path=str(runtime),
        clock=lambda: now + timedelta(seconds=1),
        heartbeat_seconds=0.01,
        stage_gate=lambda _task: "execution.memory_insufficient",
    )
    try:
        runner.run_next()
    finally:
        runner.close()
    record = registry.task(task.task_id)
    assert record.lifecycle is TaskLifecycle.BLOCKED
    assert record.failure_code == "execution.memory_insufficient"
    assert executed == []


@pytest.mark.parametrize("width", [1, 2], ids=["serial", "concurrent"])
def test_each_stage_on_the_runners_thread_measures_storage_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, width: int
) -> None:
    """Serial stages walk separately. Concurrent siblings share an invocation's measure."""
    from alphalattice.control.product_host.storage import inventory

    now = datetime(2026, 10, 8, 14, tzinfo=UTC)
    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
    )
    envelope, goal, plan = task_contract(salt="storage-scope")
    if width > 1:
        plan = ResearchPlan.create(
            goal_hash=goal.goal_hash,
            workflow_definition_hash=plan.workflow_definition_hash,
            verifier_catalog_hash=plan.verifier_catalog_hash,
            work_items=(
                plan.work_items[0],
                work_item("publish_result", required=("screening_report",)),
            ),
        )
    task = registry.admit(input_envelope=envelope, goal=goal, plan=plan, observed_at=now).record
    workspace = tmp_path / "workspace"
    (workspace / "artifacts").mkdir(parents=True)
    (workspace / "artifacts/panel.bin").write_bytes(b"p" * 100)
    database = workspace / "market-data.duckdb"
    database.write_bytes(b"d" * 20)
    StorageCapStore(workspace).write(180, chosen_by="HUMAN", chosen_at=now)
    meet = threading.Barrier(width, timeout=10)
    walks: list[Path] = []
    walk = inventory.managed_file_inventory
    monkeypatch.setattr(
        inventory, "managed_file_inventory", lambda root: walks.append(root) or walk(root)
    )

    class Admitting(_SpannedAdapter):
        def concurrent_work_items(self, _task):
            return width

        def execute_stage(self, *, task, execution, work_item):  # type: ignore[no-untyped-def]
            if width == 1:
                for _ in range(3):
                    inventory.require_storage_capacity(workspace, additional_bytes=10)
            else:
                meet.wait()
                inventory.require_storage_capacity(workspace, additional_bytes=20)
                (workspace / "artifacts" / work_item.stage_id).write_bytes(b"s" * 20)
                if work_item.stage_id == "resolve_inputs":
                    database.write_bytes(b"d" * 21)
                meet.wait()
                with pytest.raises(inventory.StorageInventoryError) as refusal:
                    inventory.require_storage_capacity(workspace, additional_bytes=20)
                assert refusal.value.failure_code == "storage.managed_capacity_exceeded"
            return super().execute_stage(task=task, execution=execution, work_item=work_item)

    runtime = tmp_path / "runtime" / "task-runtime.sqlite"
    runtime.parent.mkdir(exist_ok=True)
    runner = TaskControlRunner(
        registry=registry,
        adapters={"factor_research": Admitting()},
        runtime_path=str(runtime),
        clock=lambda: now + timedelta(seconds=1),
        heartbeat_seconds=0.01,
        width=width,
        stage_scope=inventory.storage_capacity_scope,
    )
    try:
        runner.run_next()
    finally:
        runner.close()
    assert registry.task(task.task_id).lifecycle is TaskLifecycle.SUCCEEDED
    assert len(walks) == (2 if width == 1 else 1)
