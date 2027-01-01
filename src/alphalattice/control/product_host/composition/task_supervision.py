"""The Supervisor and the Recovery Center over Task Control (GY2, V83).

A Host thread, outside the worker process that runs a Task's numerics (W10), reads each
unfinished Task's recovery view and work board, lets Guanyin's rules classify it
(`guanyin/supervision.py`) and keeps the incident records: a new incident opens a record, a
seen one is marked seen again with the remedies offered now, and one whose condition cleared is
resolved. A Task's read carries its open incident, so an agent following the Task wakes on it
(WK). The pass reads no workspace inputs, so an incident lists no remedy only they can check (a
stopped update's new plan) and names the Task's recovery read, which checks it.

Two states nothing else can end are settled here. A Task whose command raised while it read
RUNNING has no worker, and when its own failure write died with it the Task is marked as owed its
recovery. A queued Task no command drives, seen on a second pass, is handed back through RECOVER:
nothing of it has run, and at the queue's head it would hold every Task behind it.

The Recovery Center performs one remedy the Host offered for an open incident, only through the
existing operation (RECOVER or CANCEL, confirmed against the Task's version; REPLAN answers the
owner's re-plan request, which admits nothing), and records the attempt with what the Task became
afterwards. It adds no power: what a person or an agent may do is what the recovery view offers.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from contextlib import suppress
from datetime import datetime, timedelta
from threading import Event, Lock, Thread
from typing import Literal, Protocol, cast
from uuid import UUID

from alphalattice.capabilities.domain_contracts.bounded_memo import (
    BoundedMemo,
    StageDigests,
    stage_digests,
)
from alphalattice.capabilities.domain_contracts.waits import CEILING
from alphalattice.control.guanyin.tasks.supervision import (
    IncidentRecord,
    IncidentStore,
    OfferedRemedy,
    RecoveryAttempt,
    TaskFacts,
    classify,
    first_detection,
    incident_key,
)
from alphalattice.control.product_host.composition.application_session import (
    WorkspaceApplicationSession,
)
from alphalattice.control.product_host.composition.plain_refusals import refused
from alphalattice.control.product_host.composition.task_kinds import DECISION_ADVANCEMENT_SCHEMA
from alphalattice.control.product_host.composition.task_recovery import (
    TaskAttentionFact,
    asked_work,
    stands_aside,
    task_attention,
)
from alphalattice.control.task_control.contracts import TaskLifecycle, TaskRecord, WorkItemLifecycle
from alphalattice.control.task_control.registry import (
    DuckDbTaskControlRegistry,
    TaskNotFoundError,
    TaskVersionStale,
)
from alphalattice.interface.local_application.activity import OperationObserver
from alphalattice.interface.local_application.cli_contract import STOPPED_STATES, refusal_words
from alphalattice.interface.local_application.dispatcher import LocalBackgroundDispatcher
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest,
)
from alphalattice.kernel.clock import utc_now
from alphalattice.kernel.execution import TIMERS, Loop, Timers


class _Host(Protocol):
    """What the Supervisor reads and acts through: the Host's operations, as they answer."""

    @property
    def workspace_session(self) -> WorkspaceApplicationSession: ...

    @property
    def dispatcher(self) -> LocalBackgroundDispatcher: ...

    def recovery_view(self, task_id: UUID, *, inputs: bool = True) -> dict[str, object]: ...

    def status(self, task_id: UUID, *, wait_seconds: float | None = None) -> dict[str, object]: ...

    def day_done(
        self, task: TaskRecord, tasks: Iterable[TaskRecord] | None = None
    ) -> TaskRecord | None: ...

    def execute(
        self,
        request: PortfolioResearchOperationRequest,
        *,
        caller: Literal["HUMAN", "EXTERNAL_AUTOMATION"] = "HUMAN",
    ) -> dict[str, object]: ...


SUPERVISION_SECONDS = 30.0
"""How often the Supervisor reads the unfinished Tasks: a read of the Task registry and one
recovery view each, the heartbeat's own cadence being a few seconds."""

_FINISHED = frozenset({TaskLifecycle.SUCCEEDED, TaskLifecycle.BLOCKED, TaskLifecycle.CANCELLED})

Remedy = Literal["CANCEL", "RECOVER", "REPLAN"]


class TaskSupervisor:
    """Guanyin's Supervisor thread and Recovery Center for one Host's workspace."""

    def __init__(
        self,
        operations: _Host,
        *,
        interval: float = SUPERVISION_SECONDS,
        timers: Timers = TIMERS,
    ) -> None:
        """Supervise the Tasks this Host's operations serve, woken by its Host's timer."""
        self.operations = operations
        self.store = IncidentStore(operations.workspace_session.workspace)
        self.interval = interval
        self._stop = Event()
        self._wake = Event()
        # Each pass is woken by the Host's one timer, armed `interval` after the last on the
        # clock owner's time: a Host whose dispatcher clock is held (an as-of Host) is still
        # supervised every `interval` that passes.
        self._timer = timers.job("guanyin-supervisor", utc_now, self._wake.set)
        self._passes = Loop("guanyin-supervisor", first=interval, stopped=self._stop.is_set)
        self._thread: Thread | None = None
        self._lock = Lock()
        # The passes share one digest holder: a slot is keyed by its exact payload, so a Task
        # record a later pass reads unchanged is not hashed again.
        self._digests: StageDigests = BoundedMemo(owner_lifetime=True)  # the supervisor's own

    # ------------------------------------------------------------------ the thread

    def start(self) -> None:
        """Begin supervising; idempotent."""
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = Thread(target=self._run, name="guanyin-supervisor", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Stop supervising and join the thread."""
        self._stop.set()
        self._timer.arm(None)
        self._wake.set()
        thread, self._thread = self._thread, None
        if thread is not None:
            thread.join(timeout=max(self.interval, 1.0) * 2)

    def _arm(self) -> None:
        self._timer.arm(utc_now() + timedelta(seconds=self.interval))

    def _run(self) -> None:
        with self._passes:
            self._arm()
        while not self._stop.is_set():
            # The timer at the next pass, or `stop`; an hour with neither blocks again. A pass
            # that failed, or whose next time could not be armed, waits its own pause instead.
            owed = self._passes.owed
            if not self._wake.wait(self._passes.left() if owed else CEILING) and not owed:
                continue
            self._wake.clear()
            if self._stop.is_set():
                return
            with self._passes:  # a pass and the arming of the next are one turn
                self.operations.dispatcher.observe_while_awake(self.supervise_once)
                self._arm()

    # ------------------------------------------------------------------ the rules' pass

    def supervise_once(self) -> tuple[IncidentRecord, ...]:
        """Classify every unfinished Task once; answer the incidents that opened."""
        with self._lock, stage_digests(self._digests):
            now = self.operations.dispatcher.clock()
            registry = self.operations.workspace_session.task_control_registry
            tasks = registry.tasks()
            observed_hashes = {str(task.task_id): task.record_hash for task in tasks}
            attention = self.attention(tasks)
            seen: set[str] = set()
            opened: list[IncidentRecord] = []
            parked: list[IncidentRecord] = []
            for task in tasks:
                if task.lifecycle in _FINISHED:
                    continue
                self._settle_dead_worker(task, now)
                view = self.operations.recovery_view(task.task_id, inputs=False)
                observed_hash = view.get("task_record_hash")
                if isinstance(observed_hash, str):
                    observed_hashes[str(task.task_id)] = observed_hash
                status = cast(Mapping[str, object], view["status"])
                liveness = cast(Mapping[str, object], view["liveness"])
                current_lifecycle = str(view["lifecycle"])
                fact = attention.get(task.task_id)
                if (
                    current_lifecycle in {"BLOCKED", "RECOVERY_REQUIRED"}
                    and fact is not None
                    and not fact.unresolved
                    and fact.task_record_hash == view.get("task_record_hash")
                ):
                    # A stopped Task with current owner proof no longer has a finding
                    # to reopen. RUNNING and QUEUED still need liveness/parked rules.
                    continue
                record, items = registry.task_with_work_items(task.task_id)
                current = cast(str | None, status.get("current_stage"))
                started = next(
                    (
                        item.started_at
                        for item in items
                        if item.stage_id == current
                        and item.lifecycle is WorkItemLifecycle.IN_PROGRESS
                    ),
                    None,
                )
                facts = TaskFacts(
                    task_id=str(task.task_id),
                    task_kind=task.task_kind,
                    execution_id=None
                    if record.latest_execution_id is None
                    else str(record.latest_execution_id),
                    lifecycle=str(view["lifecycle"]),
                    operation_running=bool(view["operation_running"]),
                    liveness=str(liveness["status"]),
                    telemetry=str(liveness["telemetry"]),
                    current_stage=current,
                    stage_started_at=started,
                )
                finding = classify(facts, now)
                if finding is None:
                    continue
                key = incident_key(facts, finding)
                seen.add(key)
                remedies = _remedies(view)
                kept = self.store.get(key)
                if (
                    finding.code == "task_runtime.parked"
                    and (kept is None or kept.state == "RESOLVED")
                    and self.operations.dispatcher.may_drive(task.task_id)
                ):
                    # Asked after the view was read: one just submitted has its command by now, or
                    # is about to; the next pass opens it if none came. An open incident stays so.
                    continue
                if kept is None or kept.state == "RESOLVED":
                    kept = IncidentRecord.create(
                        key=key,
                        task_id=facts.task_id,
                        task_kind=facts.task_kind,
                        execution_id=facts.execution_id,
                        code=finding.code,
                        incident=first_detection(facts, finding, now),
                        state="OPEN",
                        last_seen_at=now,
                        remedies=remedies,
                    )
                    opened.append(kept)
                else:
                    kept = kept.changed(last_seen_at=now, remedies=remedies)
                    if finding.code == "task_runtime.parked":
                        parked.append(kept)
                self.store.put(kept)
            self._resolve_cleared(seen, observed_hashes, now)
            for kept in parked:
                self.remediate(
                    PortfolioResearchOperationRequest(
                        operation="TASK_REMEDIATE",
                        task_id=UUID(kept.task_id),
                        incident_key=kept.key,
                        remedy="RECOVER",
                        expected_task_hash=observed_hashes[kept.task_id],
                    ),
                    selected_by="HOST_SUPERVISOR",
                )
            return tuple(opened)

    def _resolve_cleared(
        self, seen: set[str], observed_hashes: Mapping[str, str], now: datetime
    ) -> None:
        """Resolve every open incident this pass did not find again."""
        registry = self.operations.workspace_session.task_control_registry
        for kept in self.store.records():
            if kept.state == "OPEN" and kept.key not in seen:
                try:
                    resolved_task_id = UUID(kept.task_id)
                except ValueError:
                    resolved_task = None
                else:
                    try:
                        resolved_task = registry.task(resolved_task_id)
                    except TaskNotFoundError:
                        resolved_task = None
                observed_hash = observed_hashes.get(kept.task_id)
                self.store.put(
                    kept.changed(
                        state="RESOLVED",
                        resolved_at=now,
                        resolved_task_record_hash=(
                            None
                            if resolved_task is None or resolved_task.record_hash != observed_hash
                            else resolved_task.record_hash
                        ),
                    )
                )

    def _settle_dead_worker(self, task: TaskRecord, now: datetime) -> None:
        """Owe a recovery to a RUNNING Task whose command has raised and returned."""
        dispatcher = self.operations.dispatcher
        if (
            task.lifecycle is TaskLifecycle.RUNNING
            and not dispatcher.command_running(task.task_id)
            and dispatcher.failure(task.task_id) is not None
        ):
            with suppress(TaskVersionStale):  # it moved since this read: that stands
                self.operations.workspace_session.task_control_registry.mark_recovery_required(
                    task_id=task.task_id,
                    failure_code="TASK_EXECUTION_INTERRUPTED",
                    observed_at=now,
                    expected_task_hash=task.record_hash,
                )

    def attention(self, tasks: Iterable[TaskRecord]) -> dict[UUID, TaskAttentionFact]:
        """Resolve current attention from one link read, one incident read and canonical Tasks.

        Records already supplied by the caller are the canonical records for this
        projection batch. A child outside that batch is read through Task Control;
        a missing child or read-side OS error leaves its link unresolved. Typed Task
        Control authority refusals remain refusals. Recovery-link read errors are
        also allowed to retain Task Control's located refusal rather than being guessed.
        """
        records = tuple(tasks)
        registry = self.operations.workspace_session.task_control_registry
        canonical = registry.record_collection().records
        by_id = {record.task_id: record for record in canonical}
        admission_order = {record.task_id: index for index, record in enumerate(canonical)}
        by_id.update((record.task_id, record) for record in records)
        completed: dict[tuple[str, str], TaskRecord] = {}
        for record in by_id.values():
            if record.lifecycle is TaskLifecycle.SUCCEEDED:
                key = asked_work(record)
                previous = completed.get(key)
                if previous is None or (
                    admission_order.get(record.task_id, -1)
                    > admission_order.get(previous.task_id, -1)
                ):
                    completed[key] = record
        links = registry.recovery_links()
        incidents = self.store.records()
        successor_ids = {
            link.successor_task_id
            for link in links
            if link.successor_task_id is not None
            and link.source_task_id in by_id
            and link.source_record_hash == by_id[link.source_task_id].record_hash
        }
        successors = {
            task_id: record for task_id, record in by_id.items() if task_id in successor_ids
        }
        for task_id in sorted(successor_ids - successors.keys(), key=str):
            try:
                successors[task_id] = registry.task(task_id)
            except (TaskNotFoundError, OSError):
                # No readable canonical child means the explicit link cannot prove completion.
                continue

        def doer(record: TaskRecord) -> TaskRecord | None:
            """The later Task that did this one's work: a stopped dated update's, the one its owner
            names by its day's publication; any other's, the newest of the same ask."""
            if record.input.input_schema_id == DECISION_ADVANCEMENT_SCHEMA:
                stopped = {TaskLifecycle.BLOCKED, TaskLifecycle.RECOVERY_REQUIRED}
                if record.lifecycle not in stopped:
                    return None
                return self.operations.day_done(record, canonical)
            newest = completed.get(asked_work(record))
            order = admission_order.get
            if newest is None or order(newest.task_id, -1) <= order(record.task_id, len(canonical)):
                return None
            return newest

        return {
            record.task_id: task_attention(
                record,
                successors=successors,
                links=links,
                incidents=incidents,
                superseded_by=(done := doer(record)),
                superseded_is_later=done is not None,
            )
            for record in records
        }

    def stands_aside(self, task: TaskRecord) -> bool:
        """Whether nothing starts this stopped Task: a later one did its work, or is about to."""
        return bool(stands_aside(task, self.attention((task,))[task.task_id]))

    def open_incident(self, task_id: UUID) -> IncidentRecord | None:
        """The Task's open incident, as the rules last found it."""
        return next(
            (
                record
                for record in self.store.records()
                if record.task_id == str(task_id) and record.state == "OPEN"
            ),
            None,
        )

    # ------------------------------------------------------------------ the Recovery Center

    def incidents(self) -> dict[str, object]:
        """Every incident record, open ones first: what was found and what was done."""
        records = self.store.records()
        return {
            "status": "TASK_INCIDENTS",
            "incidents": [
                record.model_dump(mode="json")
                | (
                    {"read": {"operation": "TASK_RECOVERY", "task_id": record.task_id}}
                    if record.state == "OPEN"
                    else {}
                )
                for record in records
            ],
            "open": sum(record.state == "OPEN" for record in records),
            "detail": (
                f"{sum(record.state == 'OPEN' for record in records)} open of {len(records)}."
                if records
                else "No incident has been found."
            ),
        }

    def remediate(
        self,
        request: PortfolioResearchOperationRequest,
        *,
        selected_by: Literal["USER_COMMAND", "AGENT_PROPOSAL", "HOST_SUPERVISOR"],
    ) -> dict[str, object]:
        """Perform one remedy the Host offers for an open incident, and record the attempt."""
        assert request.task_id is not None and request.incident_key is not None
        record = self.store.get(request.incident_key)
        if record is None or record.task_id != str(request.task_id):
            return _refused("guanyin.incident_unknown", request)
        if record.state != "OPEN":
            return _refused("guanyin.incident_resolved", request)
        view = self.operations.recovery_view(
            request.task_id, inputs=selected_by != "HOST_SUPERVISOR"
        )
        offered = {remedy.action: remedy for remedy in _remedies(view)}
        chosen = offered.get(cast(Remedy, request.remedy))
        if chosen is None or not chosen.available:
            return {
                **_refused("guanyin.remedy_not_offered", request),
                "offered": [
                    remedy.model_dump(mode="json")
                    for remedy in offered.values()
                    if remedy.available
                ],
            }
        if chosen.action == "REPLAN":
            answer: dict[str, object] = {
                "status": "REPLAN_OFFERED",
                "next_requests": view.get("next_requests") or {},
            }
        else:
            answer = self.operations.execute(
                PortfolioResearchOperationRequest(
                    operation=cast("Literal['RECOVER', 'CANCEL']", chosen.operation),
                    task_id=request.task_id,
                    expected_task_hash=request.expected_task_hash,
                ),
                caller="HUMAN" if selected_by == "USER_COMMAND" else "EXTERNAL_AUTOMATION",
            )
        after = self.operations.status(request.task_id)
        attempt = RecoveryAttempt(
            ordinal=len(record.attempts) + 1,
            action=chosen.action,
            selected_by=selected_by,
            expected_task_hash=request.expected_task_hash or str(view["task_record_hash"]),
            requested_at=self.operations.dispatcher.clock(),
            disposition=str(answer.get("disposition") or answer.get("status") or "ANSWERED"),
            lifecycle_after=cast(str | None, after.get("lifecycle")),
            verified_stages_after=cast(int | None, after.get("verified_stage_count")),
            failure_code=cast(str | None, answer.get("failure_code")),
        )
        record = record.changed(attempts=(*record.attempts, attempt))
        self.store.put(record)
        # A recovery or a cancellation acted on the Task: the receipt's outcome is the Task's
        # and its owner's, so `--wait` follows a resumed Task and a refused remedy is refused,
        # never read off the nested answer. A re-plan leaves the Task as it was.
        acted = chosen.action != "REPLAN"
        code = answer.get("failure_code") if acted else None
        return {
            "status": "REMEDY_ATTEMPTED",
            **(
                {"task_id": str(request.task_id), "lifecycle": after.get("lifecycle")}
                if acted
                else {}
            ),
            **({"failure_code": code} if code else {}),
            "incident": record.model_dump(mode="json"),
            "attempt": attempt.model_dump(mode="json"),
            "answer": answer,
            "next_requests": {
                "status": {"operation": "STATUS", "task_id": str(request.task_id)},
                "incidents": {"operation": "TASK_INCIDENTS"},
            },
        }


def _remedies(view: Mapping[str, object]) -> tuple[OfferedRemedy, ...]:
    actions = cast(list[Mapping[str, object]], view["actions"])
    return tuple(
        OfferedRemedy(
            action=cast(Remedy, action["action"]),
            operation=str(action["operation"]),
            available=bool(action["available"]),
            reason=str(action["reason"])[:300],
        )
        for action in actions
    )


def _refused(code: str, request: PortfolioResearchOperationRequest) -> dict[str, object]:
    return {
        "status": "REFUSED",
        "failure_code": code,
        "next_requests": {"incidents": {"operation": "TASK_INCIDENTS"}},
        "task_id": None if request.task_id is None else str(request.task_id),
    }


def register_wake(
    registry: DuckDbTaskControlRegistry,
    wake: tuple[UUID, str, str],
    *,
    observed_at: datetime,
    observer: OperationObserver | None = None,
    codex_path: str | None = None,
    vendor: str | None = None,
    awaited_request: str | None = None,
) -> dict[str, object]:
    """Hold a lead's wake on a Task that still moves by itself (WAKE), and with
    ``awaited_request`` also at that request's first offer.

    A stopped Task moves only on a request, so its wake is refused with the read that names its
    way on; an unknown Task is refused by name.
    """
    task_id, thread, read = wake
    ready = (
        {} if observer is None else observer.wake_readiness(codex_path, thread=thread, host=vendor)
    )
    if not ready.get("present"):
        reason = ready.get("reason")
        code = {
            "CODEX_UNREACHABLE": "local_client.codex_unreachable",
            "CODEX_THREAD_NOT_FOUND": "local_client.codex_thread_not_found",
        }.get(str(reason), "local_client.codex_queue_unavailable")
        return {
            **refused(code),
            **(
                {"codex_reach": {"detail": refusal_words(code)["detail"]}}
                if reason == "CODEX_UNREACHABLE"
                else {}
            ),
            "next_action": "WAIT_IN_THE_TURN",
            "next_requests": {"read": {"operation": "STATUS", "task_id": str(task_id)}},
        }
    try:
        if (state := registry.task(task_id).lifecycle.value) in STOPPED_STATES:
            return {
                **refused(f"task_control.wake_task_stopped:{state}"),
                "task_id": str(task_id),
                "lifecycle": state,
                "next_requests": {"read": {"operation": "STATUS", "task_id": str(task_id)}},
            }
        held = registry.register_wake(
            task_id,
            thread,
            read,
            observed_at=observed_at,
            codex_path=codex_path,
            vendor=vendor,
            awaited_request=awaited_request,
        )
    except TaskNotFoundError:
        return refused("task_control.task_not_found")
    return {"status": "WAKE_REGISTERED", "task_id": str(task_id), "wake": held}
