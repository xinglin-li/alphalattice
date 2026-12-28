"""Durable single-writer task runner: one loop over a Task's work board (W10).

The registry's work items are the only state a run keeps: a step claims what is ready,
runs it and records its receipt, and recovery restarts from the verified items, so no
second store (a graph checkpoint) holds a Task's progress.
"""

from __future__ import annotations

import logging
import os
import re
import sqlite3
from collections.abc import Callable, Mapping
from concurrent.futures import FIRST_COMPLETED, Future, wait
from contextlib import AbstractContextManager, nullcontext, suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from functools import partial, wraps
from pathlib import Path
from threading import Event
from typing import Final, Protocol
from uuid import UUID, uuid4

from alphalattice.capabilities.domain_contracts.bounded_memo import (
    ScopedStageDigests,
    StageDigests,
    open_stage_digests,
    stage_digests,
)
from alphalattice.capabilities.domain_contracts.host_stop import HostStopping, checkpoint
from alphalattice.capabilities.domain_contracts.source_identity import source_role_acquisition
from alphalattice.capabilities.domain_contracts.spans import SpanLedger, collect
from alphalattice.control.workspace_runtime.content_store import verified_array_read_scope
from alphalattice.control.workspace_runtime.mutation_gate import carry_background
from alphalattice.control.workspace_runtime.verified_facts import VerifiedRun, verified_file_scope
from alphalattice.foundation.data_layer.history import held
from alphalattice.kernel.clock import carry_observation, task_observation, utc_now
from alphalattice.kernel.execution import (
    CANCELLED,
    TIMED_OUT,
    ExecutionHeartbeat,
    ExecutionStopped,
    carry_cancellation,
    child_process,
    execution_port,
    stop_reason,
)
from alphalattice.kernel.resources import (
    ResourceLeftOpen,
    active_task_resources,
    carry_resource_lease,
    check_task_resources,
    finish_task_resources,
    task_has_parallel_policy,
    task_parallel_width,
    worker_width,
)

from .child import (
    ChildInterrupted,
    ChildStartFailed,
    ChildStopDeadline,
    spare_task_workers,
    stop_task_workers,
)
from .contracts import (
    FAILURE_CODE_MAX_LENGTH,
    START_REFUSALS,
    StageFailureCause,
    TaskEvidence,
    TaskExecution,
    TaskExecutionCompatibility,
    TaskHeartbeatSignal,
    TaskLastSeen,
    TaskLifecycle,
    TaskRecord,
    TaskSafeProjection,
    TaskStageReceipt,
    TaskStartRefused,
    WorkItemDefinition,
    WorkItemLifecycle,
    failure_code_from,
    task_last_seen,
)
from .registry import DuckDbTaskControlRegistry, TaskTransitionRejected
from .scratch import carry_task_scratch
from .timing import record_stage_spans
from .upgrade import import_heartbeats, prepare_heartbeats, read_heartbeat, write_heartbeat

_LOG = logging.getLogger(__name__)

REPEATED_STAGE_RAISES: Final = 3
MEMORY_ALLOCATION_REFUSED: Final = "execution.memory_allocation_refused"
"""A stage that raises on this many attempts in a row is blocked with its error's type, not
resumed again; an attempt that defers or completes ends the row. One raise is a stop the
next run recovers from; the same stage raising on every attempt is a failure its owner did not
name, and resuming it would loop (found by LS1's acceptance: a Sector reader's database error
resumed nine times)."""


class StageDisposition(StrEnum):
    """Declare domain-stage readiness, deferral, block or checkpoint cancellation."""

    READY = "READY"
    DEFERRED = "DEFERRED"
    BLOCKED = "BLOCKED"
    CANCELLED = "CANCELLED"


@dataclass(frozen=True)
class StageExecutionResult:
    """Return a domain-stage disposition with retained evidence and optional stable cause.

    Attributes:
        disposition: Outcome of domain-stage execution.
        evidence: Evidence references proposed for verification.
        failure_code: Optional stable domain failure cause.
        failure_cause: What the owner saw beside that code, kept with the block.
    """

    disposition: StageDisposition
    evidence: tuple[TaskEvidence, ...] = ()
    failure_code: str | None = None
    failure_cause: StageFailureCause | None = None


class TaskDomainAdapter(Protocol):
    """Define the domain boundary for compatibility, stage execution and verification."""

    task_kind: str

    def compatibility(self, task: TaskRecord) -> TaskExecutionCompatibility:
        """Resolve installed domain/workflow/framework compatibility for this task.

        Args:
            task: Sealed task record whose domain work is requested.

        Returns:
            The sealed execution compatibility bindings.
        """
        ...

    def execute_stage(
        self,
        *,
        task: TaskRecord,
        execution: TaskExecution,
        work_item: WorkItemDefinition,
    ) -> StageExecutionResult:
        """Execute the declared domain stage under its task/execution binding.

        Args:
            task: Sealed task record whose domain work is requested.
            execution: Bound execution record for this run.
            work_item: Sealed definition of the stage to execute or verify.

        Returns:
            The domain disposition and retained evidence to be verified.
        """
        ...

    def verify_stage(
        self,
        *,
        task: TaskRecord,
        execution: TaskExecution,
        work_item: WorkItemDefinition,
        evidence: tuple[TaskEvidence, ...],
    ) -> tuple[TaskEvidence, ...] | StageExecutionResult:
        """Verify stage evidence under the declared deterministic domain verifier.

        Args:
            task: Sealed task record whose domain work is requested.
            execution: Bound execution record for this run.
            work_item: Sealed definition of the stage to execute or verify.
            evidence: Exact stage evidence references to retain or verify.

        Returns:
            The accepted evidence references or an explicit domain block.
        """
        ...


def _untyped_stage_cause(error: BaseException, *, detail: str = "") -> StageFailureCause:
    """Name the raising source site without retaining its absolute path or arguments."""
    trace = error.__traceback__
    while trace is not None and trace.tb_next is not None:
        trace = trace.tb_next
    site = None
    if trace is not None:
        name = Path(trace.tb_frame.f_code.co_filename).name
        suffix = f":{trace.tb_lineno}"
        site = name[: 120 - len(suffix)] + suffix
    return StageFailureCause(
        exception_type=type(error).__name__[:120], detail=" ".join(detail.split())[:400], step=site
    )


WRITE_DENIED: Final = "workspace_runtime.write_denied"
"""A stage's write the operating system refused (`denied_write`)."""


def denied_write(error: BaseException) -> StageExecutionResult | None:
    """Block a stage whose write the operating system refused, by its typed code, with the
    refused operation and every path the refusal named, whole; None for any other error.

    The operation is the function that made the refused call, read from the raising frame, and
    the paths are the error's own, so the block says which write was refused where rather than
    a message cut to a code's length. The cause keeps each path whole in its ``paths``; its
    400-character ``detail`` always opens with the operation, and shows the paths' end when
    they are longer than the rest of it.
    """
    if not isinstance(error, PermissionError) or error.filename is None:
        return None
    trace = error.__traceback__
    while trace is not None and trace.tb_next is not None:
        trace = trace.tb_next
    named = ("unknown",)
    if trace is not None:
        module = trace.tb_frame.f_globals.get("__name__", "")
        code = trace.tb_frame.f_code
        named = (f"{module}.{code.co_qualname}".lstrip("."), code.co_name)
    paths = tuple(
        os.fsdecode(name) if isinstance(name, (str, bytes)) else str(name)
        for name in (error.filename, error.filename2)
        if name is not None
    )
    operation = named[0] if len(named[0]) <= 200 else named[1][:200]
    detail = f"{operation}: {' -> '.join(paths)}"
    if len(detail) > 400:
        detail = f"{operation}: ...{' -> '.join(paths)[len(detail) - 397 :]}"
    cause = _untyped_stage_cause(error).model_copy(update={"detail": detail, "paths": paths})
    return StageExecutionResult(
        StageDisposition.BLOCKED, failure_code=WRITE_DENIED, failure_cause=cause
    )


type _StageScope = Callable[[], AbstractContextManager[object]]


def _bounded_raise(
    attempt: int,
    call: Callable[[], StageExecutionResult],
    scope: _StageScope | None = None,
) -> StageExecutionResult:
    """Run one stage, inside `scope` when one is given; on its last allowed attempt, an
    unnamed raise blocks it with its type."""
    try:
        with scope() if scope is not None else nullcontext():
            result = call()
        if (reason := stop_reason()) is not None:
            raise ExecutionStopped(reason)
        return result
    except ChildStopDeadline:
        raise
    except Exception as error:
        reason = stop_reason()
        if reason is not None and not isinstance(error, ExecutionStopped):
            raise ExecutionStopped(reason) from error
        if isinstance(error, MemoryError):
            return StageExecutionResult(
                StageDisposition.BLOCKED,
                failure_code=MEMORY_ALLOCATION_REFUSED,
                failure_cause=_untyped_stage_cause(error),
            )
        if isinstance(error, (ChildStartFailed, ExecutionStopped)):
            raise
        if getattr(error, "failure_class", None) or attempt < REPEATED_STAGE_RAISES:
            raise
        if (denied := denied_write(error)) is not None:
            return denied
        _LOG.exception("a stage raised on attempt %s; it is blocked, not resumed", attempt)
        return StageExecutionResult(
            StageDisposition.BLOCKED,
            failure_code=f"TASK_STAGE_RAISED:{type(error).__name__}",
            # What was raised rides beside the code, as an owner's cause does.
            failure_cause=_untyped_stage_cause(error, detail=str(error)),
        )


def _one_holder[**P, T](run: Callable[P, T]) -> Callable[P, T]:
    """Give a Task's run one digest holder, from its first read of the record to its end: a record
    it wrote and reads back is not hashed again, however large. The runner owns it, not the Task,
    whose resources are returned before the run ends."""

    @wraps(run)
    def held(*args: P.args, **kwargs: P.kwargs) -> T:
        with stage_digests(ScopedStageDigests(owner_lifetime=True)):
            return run(*args, **kwargs)

    return held


def _spanned[T](
    runtime: tuple[Path, Callable[[], datetime]],
    task_id: UUID,
    execution_id: UUID,
    stage_id: str,
    phase: str,
    call: Callable[[], T],
    digests: StageDigests | None = None,
    run: VerifiedRun | None = None,
) -> T:
    """Run one phase of a stage inside a span ledger and keep what it spent its time on (A4).

    The readout is kept whether the phase returned or raised; keeping it never fails the stage.
    """
    ledger: SpanLedger | None = None
    try:
        with (
            stage_digests(digests),
            source_role_acquisition(fresh=True),
            verified_file_scope(fresh=True, run=run),
            verified_array_read_scope(),
            collect((str(task_id), stage_id, phase)) as ledger,
        ):
            return call()
    finally:
        if ledger is not None and ledger.readout_value is not None:
            record_stage_spans(
                runtime[0],
                task_id=task_id,
                execution_id=execution_id,
                stage_id=stage_id,
                phase=phase,
                readout=ledger.readout_value,
                clock=runtime[1],
            )


class _WorkPool:
    """The work items of one execution in flight: at most `width` at once.

    Width 1 runs each item inline on the runner's thread, as the runner always
    has. A wider pool runs each item's `execute_stage` on a worker thread of
    its own and nothing else there: every registry transition -- the claim,
    the receipt, a block -- stays on the runner's thread, one completion per
    step. An adapter declares the width (`concurrent_work_items`) when
    its items are independent and it keeps its own numerics and shared state
    under that concurrency; no other adapter is run concurrently.
    """

    def __init__(self, width: int, ordinals: Mapping[str, int]) -> None:
        self.width = max(1, width)
        self._ordinals = ordinals
        self._executor = (
            execution_port().open_threads("task-work-item", workers=self.width)
            if self.width > 1
            else None
        )
        self._running: dict[Future[StageExecutionResult], WorkItemDefinition] = {}
        self._finished: list[tuple[WorkItemDefinition, StageExecutionResult]] = []
        self.digests: dict[str, StageDigests] = {}
        self.failed_stage_id: str | None = None

    def __len__(self) -> int:
        return len(self._running) + len(self._finished)

    def stage_ids(self) -> set[str]:
        return {item.stage_id for item in self._running.values()} | {
            item.stage_id for item, _result in self._finished
        }

    def has_room(self) -> bool:
        return len(self) < task_parallel_width(self.width)

    @staticmethod
    def _run_parallel(call: Callable[[], StageExecutionResult]) -> StageExecutionResult:
        with child_process.below_normal_thread():
            return call()

    def start(
        self, definition: WorkItemDefinition, call: Callable[[], StageExecutionResult]
    ) -> None:
        if self._executor is None:
            self.failed_stage_id = definition.stage_id
            self._finished.append((definition, call()))
            self.failed_stage_id = None
        else:
            if task_has_parallel_policy():
                call = partial(self._run_parallel, call)
            future = self._executor.submit(
                carry_task_scratch(
                    carry_cancellation(
                        carry_resource_lease(carry_observation(carry_background(call)))
                    )
                )
            )
            self._running[future] = definition

    def next_done(self) -> tuple[WorkItemDefinition, StageExecutionResult]:
        """The next finished item, the earliest in the plan among those that
        finished together. An item that raised is re-raised only after every
        other running item has finished: no worker outlives its execution."""

        if self._finished:
            return self._finished.pop(0)
        done, _pending = wait(self._running, return_when=FIRST_COMPLETED)
        future = min(done, key=lambda value: self._ordinals[self._running[value].stage_id])
        definition = self._running.pop(future)
        try:
            return definition, future.result()
        except BaseException:
            self.failed_stage_id = definition.stage_id
            self.drain()
            raise

    def drain(self) -> list[tuple[WorkItemDefinition, StageExecutionResult]]:
        """Wait for every running item; the results of those that returned, in
        plan order (an item that raised is left to the recovery that follows)."""

        wait(self._running)
        finished = [
            (definition, future.result())
            for future, definition in self._running.items()
            if future.exception() is None
        ]
        self._running.clear()
        finished += self._finished
        self._finished = []
        return sorted(finished, key=lambda value: self._ordinals[value[0].stage_id])

    def close(self) -> None:
        try:
            self.drain()
        finally:
            try:
                if self._executor is not None:
                    self._executor.close()
            finally:
                for digests in self.digests.values():
                    digests.close()
                self.digests.clear()


@dataclass(frozen=True)
class _RunnerContext:
    registry: DuckDbTaskControlRegistry
    adapter: TaskDomainAdapter
    clock: Callable[[], datetime]
    pool: _WorkPool
    stage_scope: _StageScope | None
    digests: StageDigests | None = None
    """The execution's own holder, each stage's `task` (`open_task_digests`)."""


_OWNER_CODE = re.compile(r"[a-z][a-z0-9_]*(?:\.[a-z0-9_]+)+")
"""An owner's typed refusal code (`alternative_evidence.acquisition_deadline_exceeded`)."""


RECOVERY_EVIDENCE_INVALID: Final = "TASK_RECOVERY_EVIDENCE_INVALID:"
"""The stop code's prefix when a recovery's verifier refuses a verified stage."""
RECOVERY_PREFIX_UNVERIFIABLE: Final = "task_control.recovery_prefix_unverifiable"
"""Why such a Task is not resumed again: it would stop at the same stage; it starts fresh."""


def recovery_prefix_refusal(stage_id: str, verifier: Exception) -> str:
    """What a recovery's stop names when its verifier refuses a verified stage: the stage
    and the verifier's own refusal. That is its explicit typed code (``failure_code``,
    ``failure.code`` as an `AlphaLatticeError` carries it, or ``code``), else the owner code its
    message leads with, else its type; the message's prose never."""
    failure = getattr(verifier, "failure", None)
    for said in (
        getattr(verifier, "failure_code", None),
        getattr(failure, "code", None),
        getattr(verifier, "code", None),
        str(verifier).split(":", 1)[0].strip(),
    ):
        if isinstance(said, str) and _OWNER_CODE.fullmatch(said):
            return f"{stage_id}:{said}"
    return f"{stage_id}:{type(verifier).__name__}"


class _RecoveryEvidenceError(ValueError):
    """A verified stage its verifier refuses on recovery (`recovery_prefix_refusal`)."""

    failure_class = "TASK_RECOVERY_EVIDENCE_INVALID"


class _StoreUnreadable(RuntimeError):
    """One operational heartbeat sidecar exists but cannot be read; its message is the code."""


def heartbeat_store_path(runtime_path: Path) -> Path:
    """The runner's operational heartbeat sidecar, named from its runtime file."""
    return runtime_path.with_name(
        f"{runtime_path.stem}-heartbeats{runtime_path.suffix or '.sqlite'}"
    )


@dataclass(frozen=True)
class TaskHeartbeatReadout:
    """What the runners' sidecars hold under one execution id, and what could not be read.

    `signals` are the rows recorded under that id in every sidecar that could be read:
    the runner that executed it wrote exactly one, and a row elsewhere is not that
    runner's and does not bind to the execution's worker (the reader that explains the
    Task decides that). `unreadable` names, by failure code, each sidecar that exists
    but could not be read -- a filesystem refusal, a store without the heartbeat table,
    a row that is not a signal -- so an absent signal beside one is not a verdict: it
    may be there. Neither is telemetry from the runner; both are only what was read.
    """

    signals: tuple[TaskHeartbeatSignal, ...]
    unreadable: tuple[str, ...]


class TaskHeartbeatReader:
    """Read operational heartbeat sidecars without owning task execution.

    Read-only access to the runners' operational heartbeats, for a reader that
    explains a Task without owning it.

    The runner is the only writer. Each configured source reads its signal
    from the log by execution id. An old sidecar that still needs upgrade or a
    log read failure stays visible beside any other source's signal. A missing
    row is simply no signal.
    """

    def __init__(self, *runtime_paths: Path | str) -> None:
        """Resolve distinct read-only heartbeat sidecars from the supplied runtime files.

        Args:
            runtime_paths: Runner runtime files whose heartbeat sidecars are read, deduplicated by
                resolved path.
        """
        self.runtime_paths = tuple(dict.fromkeys(Path(value).resolve() for value in runtime_paths))
        self.paths = tuple(dict.fromkeys(heartbeat_store_path(p) for p in self.runtime_paths))

    def read(self, execution_id: UUID) -> TaskHeartbeatReadout:
        """Inspect all resolved sidecars for this execution and report unreadable stores separately.

        Args:
            execution_id: Execution UUID whose record or event is addressed.

        Returns:
            Recorded signals and stable unreadability causes; missing sidecars/rows yield no signal.
        """
        signals: list[TaskHeartbeatSignal] = []
        unreadable: list[str] = []
        for path in self.paths:
            try:
                signal = self._read_store(path, execution_id)
            except _StoreUnreadable as error:
                unreadable.append(str(error))
                continue
            if signal is not None:
                signals.append(signal)
        return TaskHeartbeatReadout(signals=tuple(signals), unreadable=tuple(unreadable))

    @staticmethod
    def _read_store(path: Path, execution_id: UUID) -> TaskHeartbeatSignal | None:
        # Only upgrade opens an old file. A retained active sidecar has not been admitted.
        try:
            if path.is_file():
                raise _StoreUnreadable("task_control.heartbeat_store_unreadable")
            return read_heartbeat(path, execution_id)
        except (OSError, sqlite3.Error) as error:
            raise _StoreUnreadable("task_control.heartbeat_store_unreadable") from error
        except ValueError as error:
            raise _StoreUnreadable("task_control.heartbeat_signal_invalid") from error


def refused_for_good(error: BaseException) -> str | None:
    """The code of a start its owner refused for good (`TaskStartRefused` with a code listed in
    `START_REFUSALS`), which ends the queued Task; None for any other error, which may pass."""
    code = failure_code_from(error)
    return code if isinstance(error, TaskStartRefused) and code in START_REFUSALS else None


class TaskControlRunner:
    """Execute the next admitted task; DuckDB remains the business authority."""

    def __init__(
        self,
        *,
        registry: DuckDbTaskControlRegistry,
        adapters: Mapping[str, TaskDomainAdapter],
        runtime_path: str,
        clock: Callable[[], datetime] = utc_now,
        heartbeat_seconds: float = 5.0,
        projection_sink: Callable[[TaskSafeProjection], None] | None = None,
        heartbeat_sink: Callable[[TaskHeartbeatSignal], None] | None = None,
        width: int | None = None,
        task_scope: Callable[[TaskRecord], AbstractContextManager[object]] | None = None,
        stage_gate: Callable[[TaskRecord], str | None] | None = None,
        stage_scope: Callable[[], AbstractContextManager[_StageScope]] | None = None,
        execution_timeout: float | None = None,
        verified_run: VerifiedRun | None = None,
        work_boundary: Callable[[], object] | None = None,
    ) -> None:
        """Bind the installed adapters, business authority and operational heartbeat owner.

        Args:
            registry: Durable Task Control business authority.
            adapters: Installed task-kind to domain-adapter mapping.
            runtime_path: Runtime filename used to name this runner's heartbeat sidecar.
            clock: Product clock used for execution and heartbeat observations.
            heartbeat_seconds: Positive operational heartbeat interval.
            projection_sink: Optional callback receiving the task-safe business projection.
            heartbeat_sink: Optional callback receiving operational heartbeat signals.
            width: The cores a Task may use at once, its workspace's CPU budget as found when
                it starts (an execution parameter, PA2); the host's processors when None.
            task_scope: Holds the Host's grant before claiming or recovering a Task until
                the invocation including worker and heartbeat settlement has ended.
            stage_gate: Asked before each stage starts; a refusal code it returns blocks the
                stage, recoverably, before any of its work (an execution check, never a
                result: the Host's memory check).
            stage_scope: The Host's storage measurement. Serial stages each open their own
                scope. A wider pool enters the scope yielded by one opening per invocation.
            work_boundary: Called at each step with no item in flight, before the step reads
                the Task's cancel, time limit and the Host's stop: the Host's lease may hand the
                Task's cores to the Daily's Task here and return once they are back.

        Raises:
            ValueError: The heartbeat interval is not positive.
        """
        if heartbeat_seconds <= 0:
            raise ValueError("heartbeat interval must be positive")
        self.registry = registry
        self.adapters = dict(adapters)
        self.clock = clock
        self.heartbeat_seconds = heartbeat_seconds
        self.projection_sink = projection_sink
        self.heartbeat_sink = heartbeat_sink
        self.width = width
        self.task_scope = task_scope
        self.stage_gate = stage_gate
        self.stage_scope = stage_scope
        self.work_boundary = work_boundary
        self.execution_timeout = execution_timeout
        self.worker_instance_id = uuid4()
        # The runtime file's name names the heartbeat sidecar beside it; its folder keeps the
        # stages' spans.
        self._runtime_path = Path(runtime_path)
        self._heartbeat_store = _LogHeartbeatStore(heartbeat_store_path(self._runtime_path))
        # The center's proofs its Tasks share: the session's run, or this runner's own.
        self._owned_run = VerifiedRun() if verified_run is None else None
        self._verified_run = verified_run or self._owned_run

    def close(self) -> None:
        """Release what the runner holds between executions: its own run's proofs, if any."""
        if self._owned_run is not None:
            self._owned_run.close()

    @_one_holder
    def run_next(
        self, *, expected_task_id: UUID | None = None, expected_task_hash: str | None = None
    ) -> TaskRecord | None:
        """Claim the confirmed queue head and invoke its installed domain adapter.

        Args:
            expected_task_id: Optional queue-head identity the caller confirmed.
            expected_task_hash: Optional exact task version the caller confirmed.

        Returns:
            The resulting task record, or None when no queued work or running place is available.

        Raises:
            ValueError: The confirmed queue-head identifier differs.
        """
        queued = self.registry.queued_task()
        if queued is None:
            return None
        if expected_task_id is not None and queued.task_id != expected_task_id:
            raise ValueError("task_control.queued_task_identity_mismatch")
        adapter = self._adapter(queued)
        with self.task_scope(queued) if self.task_scope else nullcontext():
            try:
                compatibility = adapter.compatibility(queued)
            except ValueError as error:
                if (code := refused_for_good(error)) is None:
                    raise  # it may pass: left queued for the worker's retry
                # Its owner refuses this start for good: the Task ends BLOCKED with the code,
                # and whatever waits on it is answered at that end, not left on a queued Task.
                return self.registry.refuse_start(
                    task_id=queued.task_id,
                    expected_task_hash=expected_task_hash or queued.record_hash,
                    failure_code=code,
                    observed_at=self._now(),
                )
            started = self.registry.start_next(
                compatibility=compatibility,
                worker_instance_id=self.worker_instance_id,
                observed_at=self._now(),
                expected_task_id=queued.task_id,
                expected_task_hash=expected_task_hash,
            )
            if started is None:
                return None
            task, execution = started
            return self._invoke(task, execution, adapter)

    @_one_holder
    def recover(self, task_id: UUID, *, expected_task_hash: str | None = None) -> TaskRecord:
        """Resume from the verified prefix; a confirmed version is enforced by the registry."""
        task = self.registry.task(task_id)
        adapter = self._adapter(task)
        with self.task_scope(task) if self.task_scope else nullcontext():
            task, execution = self.registry.restart_recovery(
                task_id=task_id,
                compatibility=adapter.compatibility(task),
                worker_instance_id=self.worker_instance_id,
                observed_at=self._now(),
                expected_task_hash=expected_task_hash,
            )
            return self._invoke(task, execution, adapter, verify_prefix=True)

    def _invoke(
        self,
        task: TaskRecord,
        execution: TaskExecution,
        adapter: TaskDomainAdapter,
        *,
        verify_prefix: bool = False,
    ) -> TaskRecord:
        # One task's execution is one bounded unit of registry work: every
        # stage's begin, receipt, projection and the adapter's own reads share
        # the instance opened here rather than each reopening the file.
        heartbeat_stop = Event()
        with (
            execution_port().running(
                execution.execution_id,
                self.execution_timeout,
                ExecutionHeartbeat(
                    partial(self._publish_heartbeat, execution, stopped=heartbeat_stop.is_set),
                    self.heartbeat_seconds,
                    f"task-heartbeat-{task.task_id}",
                    heartbeat_stop,
                ),
                publication_check=partial(self.registry.publication_cancelled, task.task_id),
            ),
            task_observation(execution.started_at),
            self.registry.retain(read_only=False),
        ):
            return self._execute(task, execution, adapter, verify_prefix=verify_prefix)

    def _execute(
        self,
        task: TaskRecord,
        execution: TaskExecution,
        adapter: TaskDomainAdapter,
        *,
        verify_prefix: bool,
    ) -> TaskRecord:
        pool: _WorkPool | None = None
        task_id = task.task_id
        try:
            if verify_prefix:
                if self.registry.task(task.task_id).lifecycle is TaskLifecycle.CANCEL_REQUESTED:
                    raise ExecutionStopped(CANCELLED)
                definitions = {item.stage_id: item for item in task.plan.work_items}
                for item in self.registry.work_items(task.task_id):
                    if item.lifecycle is not WorkItemLifecycle.VERIFIED:
                        continue
                    checkpoint()
                    try:
                        verified = _spanned(
                            (self._runtime_path, self.clock),
                            task.task_id,
                            execution.execution_id,
                            item.stage_id,
                            "recovery_verify",
                            partial(
                                adapter.verify_stage,
                                task=task,
                                execution=execution,
                                work_item=definitions[item.stage_id],
                                evidence=item.evidence,
                            ),
                            run=self._verified_run,
                        )
                        if verified != item.evidence:
                            raise ValueError("verifier changed evidence identity")
                    except ChildStartFailed:
                        raise
                    except Exception as error:
                        raise _RecoveryEvidenceError(
                            recovery_prefix_refusal(item.stage_id, error)
                        ) from error
                final_receipt = self._keep_stored_evidence(task, execution, adapter, definitions)
                if final_receipt is not None:
                    return self._finish_task(final_receipt)
            pool = _WorkPool(
                _declared_width(adapter, task, self.width),
                {item.stage_id: ordinal for ordinal, item in enumerate(task.plan.work_items)},
            )
            # The runner's own record transitions between phases share one digest holder: a
            # record it writes or reads again in this execution is not hashed again.
            try:
                scope = (
                    self.stage_scope()
                    if pool.width > 1 and self.stage_scope is not None
                    else nullcontext(self.stage_scope)
                )
                with stage_digests(use_current=True), scope as stage_scope:
                    context = _RunnerContext(
                        registry=self.registry,
                        adapter=adapter,
                        clock=self.clock,
                        pool=pool,
                        stage_scope=stage_scope,
                        digests=open_stage_digests(),
                    )
                    while (step := self._step(task_id, execution.execution_id, context)) is True:
                        pass
            except BaseException:
                pool.drain()
                raise
            finally:
                pool.close()
            if isinstance(step, TaskStageReceipt):
                return self._finish_task(step)
            return self.registry.task(task.task_id)
        except HostStopping:
            stopped = self.registry.mark_recovery_required(
                task_id=task.task_id, failure_code="HOST_STOP_REQUESTED", observed_at=self._now()
            )
            self._publish_projection(task.task_id)
            return stopped
        except ChildStartFailed as error:
            _LOG.exception("the OS refused a Task's child start; recovery is required")
            task = self.registry.mark_recovery_required(
                task_id=task.task_id, failure_code=str(error), observed_at=self._now()
            )
            self._publish_projection(task.task_id)
            return task
        except ChildStopDeadline as error:
            stopped = self.registry.mark_recovery_required(
                task_id=task.task_id,
                failure_code=error.failure_code,
                failure_cause=_untyped_stage_cause(error, detail=str(error)),
                failed_stage_id=pool.failed_stage_id if pool is not None else None,
                observed_at=self._now(),
            )
            self._publish_projection(task.task_id)
            return stopped
        except BaseException as error:
            reason = stop_reason()
            if reason == CANCELLED or (
                isinstance(error, ExecutionStopped) and str(error) == CANCELLED
            ):
                current = self.registry.task(task.task_id)
                if current.lifecycle is TaskLifecycle.CANCEL_REQUESTED:
                    stop_task_workers()
                    finish_task_resources()
                    stopped = self.registry.apply_cancel(
                        task_id=task.task_id, observed_at=self._now()
                    )
                    self._publish_projection(task.task_id)
                    return stopped
            if reason == TIMED_OUT:
                stopped = self.registry.mark_recovery_required(
                    task_id=task.task_id,
                    failure_code=TIMED_OUT,
                    failed_stage_id=pool.failed_stage_id if pool is not None else None,
                    observed_at=self._now(),
                )
                self._publish_projection(task.task_id)
                return stopped
            declared_class = getattr(error, "failure_class", None)
            failure_code = (
                f"{declared_class}:{error}"[:120]
                if isinstance(declared_class, str) and declared_class
                else "TASK_EXECUTION_INTERRUPTED"
            )
            if declared_class == ResourceLeftOpen.failure_class:
                if self.registry.task(task_id).lifecycle is TaskLifecycle.SUCCEEDED:
                    raise  # The receipt committed before a transfer could report a failure.
                failure_code = ResourceLeftOpen.failure_class
            self.registry.mark_recovery_required(
                task_id=task.task_id,
                failure_code=failure_code,
                failure_cause=_untyped_stage_cause(
                    error, detail=str(error) if isinstance(error, ChildInterrupted) else ""
                )
                if failure_code == "TASK_EXECUTION_INTERRUPTED"
                else None,
                failed_stage_id=pool.failed_stage_id if pool is not None else None,
                observed_at=self._now(),
            )
            self._publish_projection(task.task_id)
            raise

    def _publish_heartbeat(
        self, execution: TaskExecution, sequence: int, *, stopped: Callable[[], bool]
    ) -> None:
        signal = TaskHeartbeatSignal.from_identity(
            task_id=execution.task_id,
            execution_id=execution.execution_id,
            worker_instance_id=self.worker_instance_id,
            sequence=sequence,
            observed_at=self._now(),
        )
        if self._heartbeat_store.touch(signal, stopped=stopped) and self.heartbeat_sink is not None:
            with suppress(Exception):
                # Observation failure cannot become Task lifecycle authority or
                # stop the independent liveness writer.
                self.heartbeat_sink(signal)

    def heartbeat_signal(self, execution_id: UUID) -> TaskHeartbeatSignal | None:
        """Read the latest operational signal without changing Task lifecycle."""
        return self._heartbeat_store.read(execution_id)

    def _adapter(self, task: TaskRecord) -> TaskDomainAdapter:
        try:
            return self.adapters[task.task_kind]
        except KeyError as exc:
            raise ValueError(f"no task adapter owns {task.task_kind!r}") from exc

    def _now(self) -> datetime:
        value = self.clock()
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("task runner clock must return a timezone-aware value")
        return value.astimezone(UTC)

    def _step(
        self, task_id: UUID, execution_id: UUID, context: _RunnerContext
    ) -> bool | TaskStageReceipt:
        """One step of the work board: claim what is ready, record what finished; go on or not."""
        registry = context.registry
        pool = context.pool
        if not pool and self.work_boundary is not None:
            self.work_boundary()  # no item in flight; the checks below follow its return
        task = registry.task(task_id)
        if task.lifecycle is TaskLifecycle.CANCEL_REQUESTED:
            raise ExecutionStopped(CANCELLED)
        if task.lifecycle is not TaskLifecycle.RUNNING:
            pool.drain()
            return False
        if stop_reason() == TIMED_OUT:
            raise ExecutionStopped(TIMED_OUT)
        checkpoint()
        work_states = registry.work_items(task_id)
        running = pool.stage_ids()
        if any(
            item.lifecycle not in {WorkItemLifecycle.VERIFIED, WorkItemLifecycle.PENDING}
            and item.stage_id not in running
            for item in work_states
        ):
            raise RuntimeError("task work-board contains an unreconciled active item")
        verified = {
            item.stage_id for item in work_states if item.lifecycle is WorkItemLifecycle.VERIFIED
        }
        definitions = {item.stage_id: item for item in task.plan.work_items}
        for item in work_states:
            if not pool.has_room():
                break
            definition = definitions[item.stage_id]
            if (
                item.lifecycle is not WorkItemLifecycle.PENDING
                or item.stage_id in running
                or any(value not in verified for value in definition.dependency_ids)
            ):
                continue
            try:
                registry.begin_work_item(
                    task_id=task_id,
                    execution_id=execution_id,
                    stage_id=definition.stage_id,
                    observed_at=self._now(),
                )
            except TaskTransitionRejected:
                # A cancel between the read and claim is the one case a running
                # worker can meet here. The cancel is applied at this
                # boundary, as it would have been one read earlier; anything
                # else is the interruption it always was (seen on the book
                # journey: a cancel twelve milliseconds after the start left
                # the run RECOVERY_REQUIRED and the queue behind it waiting).
                moved = registry.task(task_id)
                if moved.lifecycle is TaskLifecycle.CANCEL_REQUESTED:
                    raise ExecutionStopped(CANCELLED) from None
                raise
            self._publish_projection(task_id)
            # This attempt, after the stage's interrupted ones in a row.
            attempt = registry.consecutive_interruptions(task_id, definition.stage_id) + 1
            refused = None if self.stage_gate is None else self.stage_gate(task)
            digests = ScopedStageDigests(task=context.digests)
            pool.digests[definition.stage_id] = digests
            pool.start(
                definition,
                partial(
                    _spanned,
                    (self._runtime_path, self.clock),
                    task_id,
                    execution_id,
                    definition.stage_id,
                    "execute",
                    partial(
                        _bounded_raise,
                        attempt,
                        partial(
                            context.adapter.execute_stage,
                            task=task,
                            execution=registry.execution(execution_id),
                            work_item=definition,
                        )
                        if refused is None
                        else partial(
                            StageExecutionResult,
                            StageDisposition.BLOCKED,
                            failure_code=refused,
                        ),
                        context.stage_scope,
                    ),
                    digests,
                    self._verified_run,
                ),
            )
        if not pool:
            if len(verified) == len(work_states):
                return False
            raise RuntimeError("task work-board holds no runnable item")
        definition, result = pool.next_done()
        execution = registry.execution(execution_id)
        registry.heartbeat(
            execution_id=execution_id,
            worker_instance_id=execution.worker_instance_id,
            observed_at=self._now(),
        )
        if result.disposition is StageDisposition.READY:
            completed = self._complete(
                context,
                task_id,
                execution,
                definition,
                result,
                final=len(verified) + 1 == len(work_states),
            )
            if isinstance(completed, TaskStageReceipt):
                return completed
            if isinstance(completed, TaskRecord):
                return completed.lifecycle in {
                    TaskLifecycle.RUNNING,
                    TaskLifecycle.CANCEL_REQUESTED,
                }
            result = completed
        # A cancelled Task keeps none of the other items' work. A blocked
        # Task keeps work that completed beside the block.
        if result.disposition is StageDisposition.CANCELLED:
            current_task = registry.task(task_id)
            if current_task.lifecycle is not TaskLifecycle.CANCEL_REQUESTED:
                raise RuntimeError(
                    "stage reported cancellation without a pending task cancellation"
                )
            raise ExecutionStopped(CANCELLED)
        for other, value in pool.drain():
            if value.disposition is StageDisposition.READY:
                self._complete(context, task_id, execution, other, value)
        self._block_stage(task_id, execution_id, definition.stage_id, result)
        return False

    def _block_stage(
        self, task_id: UUID, execution_id: UUID, stage_id: str, result: StageExecutionResult
    ) -> None:
        # Bound the code before writing so an overlong refusal remains a block.
        self.registry.block_work_item(
            task_id=task_id,
            execution_id=execution_id,
            stage_id=stage_id,
            failure_code=(result.failure_code or "TASK_STAGE_DID_NOT_COMPLETE")[
                :FAILURE_CODE_MAX_LENGTH
            ],
            failure_cause=result.failure_cause,
            observed_at=self._now(),
            deferred=result.disposition is StageDisposition.DEFERRED,
        )
        self._publish_projection(task_id)

    def _keep_stored_evidence(
        self,
        task: TaskRecord,
        execution: TaskExecution,
        adapter: TaskDomainAdapter,
        definitions: Mapping[str, WorkItemDefinition],
    ) -> TaskStageReceipt | None:
        """Seal what an interrupted execution stored before its receipt, where it verifies.

        The stage ran and stored its evidence, and the process stopped before the receipt: its
        own verifier decides, and only a stage whose evidence fails runs again (EV1).
        """
        items = self.registry.work_items(task.task_id)
        remaining = sum(item.lifecycle is not WorkItemLifecycle.VERIFIED for item in items)
        for item in items:
            if item.lifecycle is not WorkItemLifecycle.READY_FOR_VERIFICATION:
                continue
            checkpoint()
            definition = definitions[item.stage_id]
            try:
                verified = _spanned(
                    (self._runtime_path, self.clock),
                    task.task_id,
                    execution.execution_id,
                    item.stage_id,
                    "recovery_verify",
                    partial(
                        adapter.verify_stage,
                        task=task,
                        execution=execution,
                        work_item=definition,
                        evidence=item.evidence,
                    ),
                    run=self._verified_run,
                )
            except ChildStartFailed:
                raise
            except Exception:
                verified = None
            if isinstance(verified, StageExecutionResult) and (
                verified.disposition is StageDisposition.BLOCKED
            ):
                self._block_stage(task.task_id, execution.execution_id, item.stage_id, verified)
                return None
            if not isinstance(verified, tuple) or verified != item.evidence:
                self.registry.return_to_pending(
                    task_id=task.task_id, stage_id=item.stage_id, observed_at=self._now()
                )
                continue
            receipt = TaskStageReceipt.from_identity(
                receipt_id=uuid4(),
                task_id=task.task_id,
                execution_id=execution.execution_id,
                stage_id=definition.stage_id,
                work_item_definition_hash=definition.definition_hash,
                verifier_id=definition.verifier_id,
                evidence=item.evidence,
                status="VERIFIED",
                failure_code=None,
                observed_at=self._now(),
            )
            remaining -= 1
            if remaining == 0:
                return receipt
            self.registry.verify_work_item(receipt)
        self._publish_projection(task.task_id)
        return None

    def _complete(
        self,
        context: _RunnerContext,
        task_id: UUID,
        execution: TaskExecution,
        definition: WorkItemDefinition,
        result: StageExecutionResult,
        *,
        final: bool = False,
    ) -> TaskRecord | StageExecutionResult | TaskStageReceipt:
        registry = context.registry
        context.pool.failed_stage_id = definition.stage_id
        registry.mark_ready(
            task_id=task_id,
            execution_id=execution.execution_id,
            stage_id=definition.stage_id,
            evidence=result.evidence,
            observed_at=self._now(),
        )
        digests = context.pool.digests.pop(definition.stage_id)
        try:
            verified = _spanned(
                (self._runtime_path, self.clock),
                task_id,
                execution.execution_id,
                definition.stage_id,
                "verify",
                partial(
                    context.adapter.verify_stage,
                    task=registry.task(task_id),
                    execution=execution,
                    work_item=definition,
                    evidence=result.evidence,
                ),
                digests,
                run=self._verified_run,
            )
            if final and context.digests is not None:
                # The Task's end reads back what its last stage proved, and hashes none of it again.
                context.digests.update(digests)
        finally:
            digests.close()
        if isinstance(verified, StageExecutionResult) and (
            verified.disposition is StageDisposition.BLOCKED
        ):
            context.pool.failed_stage_id = None
            return verified
        if not isinstance(verified, tuple) or verified != result.evidence:
            raise RuntimeError("stage verifier changed the proposed evidence identity")
        receipt = TaskStageReceipt.from_identity(
            receipt_id=uuid4(),
            task_id=task_id,
            execution_id=execution.execution_id,
            stage_id=definition.stage_id,
            work_item_definition_hash=definition.definition_hash,
            verifier_id=definition.verifier_id,
            evidence=verified,
            status="VERIFIED",
            failure_code=None,
            observed_at=self._now(),
        )
        if final:
            return receipt
        task = registry.verify_work_item(receipt)
        context.pool.failed_stage_id = None
        self._publish_projection(task_id)
        return task

    def _finish_task(self, receipt: TaskStageReceipt) -> TaskRecord:
        """Verify teardown and settle declared borrows according to the committed outcome."""
        if active_task_resources():
            spare_task_workers()
            stop_task_workers()
            check_task_resources()
        # Its own ledger: without one, what the end reads counts toward another Task's open stage.
        with collect((str(receipt.task_id), receipt.stage_id, "end")):
            task = self.registry.verify_work_item(receipt)
        if task.lifecycle is TaskLifecycle.CANCEL_REQUESTED:
            raise ExecutionStopped(CANCELLED)
        finish_task_resources(succeeded=task.lifecycle is TaskLifecycle.SUCCEEDED)
        self._publish_projection(receipt.task_id)
        return task

    def _publish_projection(self, task_id: UUID) -> None:
        projection = self.registry.safe_projection(task_id)
        if self.projection_sink is not None:
            self.projection_sink(projection)


def _declared_width(adapter: TaskDomainAdapter, task: TaskRecord, width: int | None) -> int:
    """How many of this Task's independent work items may run at once: what
    the adapter declares (`concurrent_work_items(task)`), within the cores its
    workspace's CPU budget gives it when it starts, else the host's processors;
    1 for an adapter that declares nothing. Each work item may hold a worker
    process, so under several Hosts at once a width from the processors alone
    multiplied the machine's processes."""

    declared = getattr(adapter, "concurrent_work_items", None)
    if declared is None:
        return 1
    return max(1, min(int(declared(task)), worker_width(width)))


class _LogHeartbeatStore:
    """Operational lease on the process's held log; it never owns task lifecycle."""

    def __init__(self, path: Path) -> None:
        self.path = path.resolve()

        # Older roots acquire the same derived index as fresh roots at this first use.
        with held().unit() as connection:
            prepare_heartbeats(connection)
            connection.execute(
                "CREATE INDEX IF NOT EXISTS wait_heartbeat ON wait("
                "json_extract(match_attrs, '$.source'),"
                "json_extract(match_attrs, '$.signal.execution_id'), started_seq)"
                " WHERE purpose = 'task.heartbeat'"
            )
        import_heartbeats(self.path)

    def touch(self, signal: TaskHeartbeatSignal, *, stopped: Callable[[], bool]) -> bool:
        return write_heartbeat(self.path, signal, stopped=stopped)

    def read(self, execution_id: UUID) -> TaskHeartbeatSignal | None:
        return read_heartbeat(self.path, execution_id)


__all__ = [
    "WRITE_DENIED",
    "StageDisposition",
    "StageExecutionResult",
    "TaskControlRunner",
    "TaskDomainAdapter",
    "TaskHeartbeatReader",
    "TaskHeartbeatReadout",
    "TaskLastSeen",
    "denied_write",
    "heartbeat_store_path",
    "task_last_seen",
]
