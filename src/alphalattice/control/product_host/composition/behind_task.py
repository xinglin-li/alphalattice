"""Work a Host does behind the person's own, one Task of a kind a workspace.

It reads a company at a time and gives its place up to whatever else waits: a pause ends the run,
since a deferred Task would hold its place against the very work it makes way for. The Task then
goes on at the Host's next idle moment, after a restart or once its source answers again. What a
kind reads, and when it begins, is its owner's (`years_behind_task`, `reported_figures_task`).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from functools import partial
from threading import Lock
from typing import TYPE_CHECKING, Any, ClassVar, Final, NamedTuple, Protocol
from uuid import UUID

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.product_host.composition import strategy_documents
from alphalattice.control.product_host.composition.strategy_documents import CATEGORY
from alphalattice.control.product_host.maintenance.signals import (
    MaintenanceBackgroundHost,
    MaintenanceWakeController,
)
from alphalattice.control.task_control.contracts import (
    ResearchGoal,
    ResearchPlan,
    TaskEvidence,
    TaskInputEnvelope,
    TaskLifecycle,
    TaskRecord,
    TaskReplan,
    WorkItemDefinition,
)
from alphalattice.control.task_control.runner import StageDisposition, StageExecutionResult
from alphalattice.control.workspace_runtime.content_store import full_content_proof
from alphalattice.interface.local_application.dispatcher import CommandAdmission
from alphalattice.interface.local_application.failure_codes import public_failure
from alphalattice.kernel.execution import ExecutionStopped, stop_reason
from alphalattice.kernel.identity import canonical_json, identity_blake3, tagged_blake3

if TYPE_CHECKING:
    from alphalattice.control.task_control.contracts import (
        TaskExecution,
        TaskExecutionCompatibility,
    )
    from alphalattice.interface.local_application.dispatcher import LocalBackgroundDispatcher
    from alphalattice.kernel.execution import Timers

    from .application_session import WorkspaceApplicationSession

_AGAIN: Final = timedelta(minutes=15)
"""How long a source that did not answer, or a split its daily has not settled, is left alone."""


class BehindHost(Protocol):
    """What such work needs of its Host: the workspace's session, and its dispatcher."""

    @property
    def workspace_session(self) -> WorkspaceApplicationSession:
        """The session that holds the workspace."""
        ...

    @property
    def dispatcher(self) -> LocalBackgroundDispatcher:
        """The Host's one queue of Tasks."""
        ...


class Paused(Exception):
    """The next company is not asked for now, for the `reason` named."""

    def __init__(self, reason: str) -> None:
        """Name why the work makes way."""
        super().__init__(reason)
        self.reason = reason


class Declared(NamedTuple):
    """What a kind's Tasks are, the same for each of them."""

    schema: str
    stage: str
    goal: str
    deliverable: str
    summary: str
    gave_way: str
    """The code of a run that made way for other work."""
    not_permitted: str
    """The code of a run whose permission had ended."""
    stopped: str
    """The code of a stop no other names."""


class BehindCommand[Host: BehindHost]:
    """One kind of work behind the person's own, on a Task worker."""

    command_kind: ClassVar[str]
    task_kind: ClassVar[str]
    declared: ClassVar[Declared]

    def __init__(self, host: Host) -> None:
        """Bind the Host whose workspace and permission the Task reads."""
        self.host, self.session = host, host.workspace_session
        self.clock = host.dispatcher.clock
        verifier = f"{self.task_kind}.{self.declared.stage}"
        self._verifier = verifier
        self._workflow_id = _id(self.declared.stage)
        self._verifier_id = _id(verifier)

    def asked(self) -> TaskInputEnvelope:
        """What the next Task is asked to read."""
        raise NotImplementedError

    def read(self) -> dict[str, Any]:
        """Read company after company and say what it came to; what was read stays, whatever stops
        it. Raises `Paused` where the next is not asked for now."""
        raise NotImplementedError

    def permitted(self) -> bool:
        """Whether the person lets it be read now."""
        raise NotImplementedError

    def paused(self, task: TaskRecord) -> bool:
        """Whether the Task waits to be taken up again: it made way, or its permission had ended;
        any other stop is its end."""
        waits = (self.declared.gave_way, self.declared.not_permitted)
        return task.lifecycle is TaskLifecycle.BLOCKED and str(task.failure_code) in waits

    def followed(self, task: TaskRecord) -> bool:
        """Whether another Task comes after this one."""
        return task.lifecycle is TaskLifecycle.SUCCEEDED

    def admit(self) -> CommandAdmission:
        """Admit the workspace's Task of this kind, or take up the one that waits. One that has
        ended well is followed by another, which takes the place of one its owner no longer goes
        on with."""
        registry = self.session.task_control_registry
        found = self.task()
        if found is not None and not self.followed(found):
            if not self.paused(found):
                return CommandAdmission(found.task_id, found.lifecycle.value, joined=True)
            owed = registry.mark_recovery_required(
                task_id=found.task_id,
                failure_code=str(found.failure_code),
                observed_at=self.clock(),
                allow_blocked=True,
                expected_task_hash=found.record_hash,
            )
            return CommandAdmission.reopened(found, owed)
        envelope = self.asked()
        goal = ResearchGoal.create(
            goal_kind=self.declared.goal,
            input_hash=envelope.input_hash,
            deliverable_kind=self.declared.deliverable,
            summary=self.declared.summary,
        )
        plan = ResearchPlan.create(
            goal_hash=goal.goal_hash,
            workflow_definition_hash=self._workflow_id,
            verifier_catalog_hash=self._verifier_id,
            work_items=(
                WorkItemDefinition.create(
                    stage_id=self.declared.stage, dependency_ids=(), verifier_id=self._verifier
                ),
            ),
        )
        record = registry.admit(
            input_envelope=envelope,
            goal=goal,
            plan=plan,
            observed_at=self.clock(),
            same_work=lambda _: True,  # one Task of a kind a workspace
            supersede_owed=True,
        ).record
        return CommandAdmission(task_id=record.task_id, lifecycle=record.lifecycle.value)

    def task(self) -> TaskRecord | None:
        """The workspace's newest Task of this kind, once one was admitted."""
        registry = self.session.task_control_registry
        if not registry.has_tasks(self.task_kind):
            return None
        return [task for task in registry.tasks() if task.task_kind == self.task_kind][-1]

    def execute(self, task_id: UUID, *, expected_task_hash: str | None = None) -> None:
        """Dispatch or take up the Task through the workspace's runner."""
        task = self.session.task_control_registry.task(task_id)
        self.session.execute_admitted(task, self, self.clock, expected_task_hash)

    def compatibility(self, task: TaskRecord) -> TaskExecutionCompatibility:
        """Bind the Task to the one thing it does."""
        return self.session.workflow_compatibility(
            task, contract=self._verifier_id, workflow=self._workflow_id
        )

    def execute_stage(
        self, *, task: TaskRecord, execution: TaskExecution, work_item: WorkItemDefinition
    ) -> StageExecutionResult:
        """Read on, and keep what it came to."""
        try:
            read = self.read()
        except Paused as pause:
            return StageExecutionResult(StageDisposition.BLOCKED, failure_code=pause.reason)
        except (DataError, OSError, ValueError) as error:
            code = public_failure(error, self.declared.stopped)
            return StageExecutionResult(StageDisposition.BLOCKED, failure_code=code)
        digest = strategy_documents.publish(self.session.workspace, read)
        return StageExecutionResult(
            StageDisposition.READY,
            evidence=(
                TaskEvidence(
                    evidence_kind=self._verifier,
                    reference=f"playpen://{CATEGORY}/{digest}",
                    content_hash=digest,
                ),
            ),
        )

    def against(self) -> str | None:
        """Why the next company is not asked for now, if anything is against it."""
        if not self.permitted():
            return self.declared.not_permitted
        return self.declared.gave_way if self.others_wait() else None

    def still(self) -> None:
        """Keep nothing more once the Task was stopped or its permission has ended."""
        if reason := stop_reason():
            raise ExecutionStopped(reason)
        if not self.permitted():
            raise Paused(self.declared.not_permitted)

    def others_wait(self) -> bool:
        """Whether other work stands in the queue."""
        return bool(self.session.task_control_registry.turn_stamp()[-1])

    def verify_stage(
        self, *, evidence: tuple[TaskEvidence, ...], **_stage: object
    ) -> tuple[TaskEvidence, ...]:
        """Read back what it came to before the Task names it."""
        (item,) = evidence
        with full_content_proof():
            strategy_documents.read(self.session.workspace, item.content_hash)
        return evidence


def _id(name: str) -> str:
    return tagged_blake3(identity_blake3(canonical_json([name]).encode()))


class Behind[Command: BehindCommand[Any]]:
    """Takes one kind of work on whenever the Host has nothing else to do."""

    def __init__(self, command: Command, timers: Timers, *, name: str) -> None:
        """Bind the work; nothing is read before the Host's first idle moment."""
        self.command = command
        self._dispatcher = command.host.dispatcher
        self._starting = Lock()
        self._wake = MaintenanceWakeController()
        self._worker = MaintenanceBackgroundHost(
            wake=self._wake,
            run_once=partial(self._dispatcher.admit_idle, self._again),
            clock=self._dispatcher.clock,
            timers=timers,
            name=name,
        )
        self._begun = self._ended = False

    def go_on(self, task: TaskRecord | None) -> None:
        """Take the kind's newest Task on, or begin one: its owner's own rule."""
        raise NotImplementedError

    def idle(self) -> None:
        """Go on now, unless a source that did not answer is being left alone: the Host is idle,
        or has just started."""
        with self._starting:
            if self._ended:
                return
            if not self._begun:
                self._worker.start()
                self._begun = True
        self._wake.arm_if_disarmed(self._dispatcher.clock())

    def close(self, timeout: float | None) -> bool:
        """Stop; whether the worker has ended within `timeout`."""
        with self._starting:
            self._begun = self._ended = True  # none starts once the Host stops
        return self._worker.close(timeout=timeout)

    def _again(self) -> None:
        self._wake.set_next_due(None)
        self.go_on(self.command.task())

    def take_up(self, task: TaskRecord) -> None:
        """Go on with the Task at once where it gave way, and where a source is left alone, then."""
        if not self.command.permitted() or self.command.others_wait():
            return  # a yes and a waiting Task each end in an idle moment; a Task taken up again
            # goes before the queue
        now: datetime = self._dispatcher.clock()
        own = (self.command.declared.gave_way, self.command.declared.not_permitted)
        due = now if task.failure_code in own else task.updated_at + _AGAIN
        if due > now:
            self._wake.set_next_due(due)
        else:
            self._dispatcher.submit(self.command)


def replans(kind: str) -> tuple[TaskReplan, ...]:
    """How the Host takes up a Task of this kind that a stop left."""
    return (TaskReplan(task_kind=kind, admitting="RECOVER"),)


__all__ = [
    "Behind",
    "BehindCommand",
    "BehindHost",
    "Declared",
    "Paused",
    "replans",
]
