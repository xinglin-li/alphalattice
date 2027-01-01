"""Background dispatch for commands that run on the Host.

Client-only model scaffold, check and sandbox commands run through their CLI owners.

`PortfolioResearchApplication.run()` blocks through a whole Task. That is right
for a script and wrong for a service: a browser asking for a run has to be told
*which task it now owns* long before the book has been walked, and it has to be
told that without a second lifecycle appearing behind the answer.

So this owns exactly one thing -- when the work happens -- and delegates
everything else:

- **Task Control still admits.** Admission runs on the calling thread so the caller
  gets the task ID. Task Control enforces the workspace's waiting and running limits
  and returns the refusal if the queue is full.
- **Task Control still executes.** The worker calls the command's own
  `execute`, which builds the same `TaskControlRunner` over the same checkpoint
  namespace and the same workspace lease.
- **Task Control still reports.** Status is `TaskSafeProjection`, read from the
  registry. Nothing here caches a lifecycle, and nothing here can report one the
  registry would not.

One execution slot per running place (`workers`), never more: Task Control decides which
Tasks may run beside others, and a worker past the places could only ever wait.
`close()` joins every worker, so none outlives the service that started it.

Generic on purpose. A command is a name, an admission and an execution; nothing
below knows what a Portfolio is, and Gate 9C2 registers its own commands without
a branch here.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from functools import partial, wraps
from time import monotonic
from typing import TYPE_CHECKING, Any, Literal, NamedTuple, Protocol, TypeVar, cast
from uuid import UUID

from alphalattice.capabilities.domain_contracts import waits
from alphalattice.capabilities.domain_contracts.bounded_memo import (
    open_stage_digests,
    stage_digests,
)
from alphalattice.capabilities.domain_contracts.host_stop import HOST_STOP_SECONDS, host_stop_scope
from alphalattice.capabilities.domain_contracts.source_identity import source_role_acquisition
from alphalattice.control.task_control.contracts import (
    TaskLifecycle,
    TaskRecord,
    TaskSafeProjection,
)
from alphalattice.control.workspace_runtime.content_store import verified_array_read_scope
from alphalattice.control.workspace_runtime.mutation_gate import gate_subject, run_background
from alphalattice.control.workspace_runtime.verified_facts import VerifiedRun, verified_file_scope
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    RequestProvenance,
    waited_for,
)
from alphalattice.interface.local_application.failure_codes import owner_failure_code
from alphalattice.interface.local_application.thin_cli import HOST_ABORTED, TREE_MEMORY_LIMIT
from alphalattice.kernel.clock import utc_now
from alphalattice.kernel.config import HOST_ITSELF
from alphalattice.kernel.execution import (
    EVENTS,
    TIMERS,
    ExecutionLane,
    ExecutionPool,
    Loop,
    Timer,
    Timers,
    child_process,
    prefer_task,
)

if TYPE_CHECKING:
    from alphalattice.interface.local_application.web import LocalWebApplication


class _DispatcherClosed(RuntimeError):
    """The existing closed admission, distinguished from a failed optional callback."""

    expected_end = True


_Value = TypeVar("_Value")


def _admitted[Function: Callable[..., object]](method: Function) -> Function:
    @wraps(method)
    def run(self: LocalBackgroundDispatcher, *args: object, **kwargs: object) -> object:
        with self._lock:
            self._submitting += 1
        try:
            return self._admit(lambda: method(self, *args, **kwargs))
        finally:
            with self._lock:
                self._submitting -= 1

    return cast(Function, run)


class AskedWork(NamedTuple):
    """What is asked of the Host now, as its own work reads it."""

    answering: bool
    """Whether a request that asks for more than a read is being answered."""
    tasks: frozenset[UUID]
    """The Tasks whose commands are held here, running, queued or waiting for their turn, the
    reader's own among them."""
    admitted: int
    """How many Tasks this dispatcher has admitted: more, once another has come."""


CommandDisposition = Literal[
    "ADMITTED",
    "JOINED",
    "REFUSED_QUEUE_FULL",
    "REFUSED_INVALID_COMMAND",
]
"""What happened to a submission, before any numerical work.

`REFUSED_QUEUE_FULL` is the workspace's real answer and is reported as a
disposition rather than an exception, because a UI has to render it as a state
and a retry rather than as a fault.
"""


@dataclass(frozen=True, slots=True)
class CommandAdmission:
    """What an admission already knows, without a second read.

    The registry hands back the record it just wrote, so the task id and its
    lifecycle are in hand. Reading a full `TaskSafeProjection` here instead would
    open six more gated database connections while a worker is holding the write
    gate -- measured at roughly 190 ms of the 250 ms budget, for facts the caller
    is about to poll for anyway.
    """

    task_id: UUID
    lifecycle: str
    joined: bool = False
    """The owner found this work running: the request joins that Task, with no second command."""
    expected_task_hash: str | None = None
    """The stopped Task's version its owner confirmed resuming in this admission: the command
    starts as that Task's confirmed recovery, which its start refuses if the Task has moved."""

    @classmethod
    def reopened(cls, before: TaskRecord, after: TaskRecord) -> CommandAdmission:
        """A stopped Task's admission after its owner's reopen (`after`, from `before`): one it
        moved into its recovery in this admission is that recovery, confirmed at the version
        it wrote; one it left as it stands is answered as it stands."""
        moved = after.lifecycle is TaskLifecycle.RECOVERY_REQUIRED and (
            after.record_hash != before.record_hash
        )
        return cls(
            after.task_id,
            after.lifecycle.value,
            expected_task_hash=after.record_hash if moved else None,
        )


class LocalApplicationCommand(Protocol):
    """One typed unit of local work: a name, an admission, an execution."""

    @property
    def command_kind(self) -> str:
        """Stable identity for the kind of work, for status and telemetry-free logs."""
        ...

    def admit(self) -> CommandAdmission:
        """Write one queued task and return what it wrote. No numerical work."""
        ...

    def execute(self, task_id: UUID, *, expected_task_hash: str | None = None) -> None:
        """Drive that task through Task Control until it stops. The work.

        `expected_task_hash` is the record version a person or Agent confirmed a
        resume against; the command carries it to Task Control's own start
        boundary, which refuses a Task that has moved. `None` is the versionless
        path (a service restart, a caller without a confirmation).
        """
        ...


class TaskStatusPort(Protocol):
    """The registry surface a dispatcher is allowed to touch: read and cancel."""

    def safe_projection(self, task_id: UUID) -> TaskSafeProjection:
        """Read the safe projection for one Task."""
        ...

    def latest_safe_projections(self) -> tuple[TaskSafeProjection, ...]:
        """Read the registry's latest safe Task projections."""
        ...

    def tasks(self) -> tuple[TaskRecord, ...]:
        """Read Task records needed for cancellation decisions, in admission order."""
        ...

    def task(self, task_id: UUID) -> TaskRecord:
        """Read one Task's record by its id."""
        ...

    def may_start(self, task_id: UUID) -> bool:
        """Whether the Task would take a running place now."""
        ...

    def turn_stamp(self) -> tuple[str, ...]:
        """Who holds the running places and heads the queue, read together."""
        ...

    def request_cancel(
        self, *, task_id: UUID, expected_task_hash: str, observed_at: datetime
    ) -> object:
        """Request cancellation against the caller's confirmed Task version."""
        ...

    def finalize_cancel_after_writer_stopped(
        self, *, task_id: UUID, expected_task_hash: str, observed_at: datetime
    ) -> object:
        """Finalize cancellation after the owned writer has stopped."""
        ...


class TaskVersionMovedError(Exception):
    """Refuse a cancel aimed at a Task version that has already moved.

    The caller carried that version explicitly; nothing was applied.
    """


class TaskQueueFullError(Exception):
    """Raised by an admission when the workspace already holds its capacity.

    Declared here so the dispatcher can name the condition without importing the
    registry's own exception hierarchy, and matched structurally: any admission
    port may raise its own type as long as the dispatcher is told which one.
    """


@dataclass(frozen=True, slots=True)
class CommandSubmission:
    """What a caller gets back before the work starts.

    `task_id` is `None` exactly when the disposition is a refusal. `lifecycle` is
    the one the registry wrote, carried out of the admission itself -- so a
    caller never sees a lifecycle this dispatcher made up, and never waits on a
    projection read to learn it.
    """

    command_kind: str
    disposition: CommandDisposition
    submitted_at: datetime
    task_id: UUID | None = None
    lifecycle: str | None = None
    refusal_detail: str | None = None

    @property
    def admitted(self) -> bool:
        """Whether Task Control admitted the submitted command."""
        return self.disposition == "ADMITTED"

    def answer(self, *, next_requests: Mapping[str, object] | None = None) -> dict[str, object]:
        """Project admission facts and a named blocking Task's read/wait requests."""
        body: dict[str, object] = {
            "status": self.disposition,
            "task_id": str(self.task_id) if self.task_id else None,
            "lifecycle": self.lifecycle,
            "failure_code": self.refusal_detail,
        }
        if next_requests is not None:
            body["next_requests"] = dict(next_requests)
        elif self.task_id is not None and self.lifecycle == TaskLifecycle.RECOVERY_REQUIRED.value:
            body["next_requests"] = {
                "recovery": {"operation": "TASK_RECOVERY", "task_id": str(self.task_id)}
            }
        if self.task_id is None:
            body |= waited_for(self.refusal_detail or "")
        return body


_SETTLED_LIFECYCLES = frozenset(
    {TaskLifecycle.SUCCEEDED, TaskLifecycle.BLOCKED, TaskLifecycle.CANCELLED}
)
"""Lifecycles Task Control treats as final for the Task itself."""


CANCEL_REAIM_LIMIT = 8
"""How many times a versionless cancel re-reads a moving Task's version and
aims again before it keeps `False`: a running coverage Task moves its
version at every stage boundary, several times a second."""
INCIDENTAL_READ_WAIT_SECONDS = 10.0
"""The longest a due trim waits for an incidental background read to finish (a supervision pass
or a prewarm read), rather than lose the trim to it; past it the trim refuses as before."""
DRAIN_READ_SECONDS = 5.0
"""How often a test drain reads its running Tasks' versions for progress."""


@dataclass
class LocalBackgroundDispatcher:
    """Admit on the caller's thread; execute on one owned worker.

    Constructed with the queue-full exception type its admission port raises, so
    the capacity answer stays the registry's and this class stays generic.
    """

    status_port: TaskStatusPort
    queue_full_error: type[BaseException] = TaskQueueFullError
    version_moved_error: type[BaseException] = TaskVersionMovedError
    version_stale_error: type[BaseException] = TaskVersionMovedError
    """The registry's own stale-version refusal, matched structurally like the others: a
    caller that confirmed a version learns it moved; a versionless caller keeps the old
    `False`."""
    clock: Callable[[], datetime] = utc_now
    on_idle: Callable[[], None] | None = None
    timers: Timers = TIMERS
    """The Host's timer, which brings back idle work that failed."""
    on_command_returned: Callable[[str, UUID, str | None], None] | None = None
    """Told `(command_kind, task_id, worker_failure)` once a command has returned.

    An observer, not a participant: it runs after the running set is updated,
    so a status read inside it already sees the settled lifecycle, and it can
    neither change the Task's outcome nor re-run the command. Its own failure is
    kept on this dispatcher (`observer_failures`), never on the Task, because an
    observer that could not write is not a worker that failed.
    """

    stop_requested: Callable[[], bool] = bool
    """The owning Host's stop, never another workspace's."""

    workers: Callable[[], int] = lambda: 1
    """How many Tasks may run at once, read at each start: one worker each."""

    verified_run: VerifiedRun | None = None
    """The session's run: its served requests and commands share its validated models with
    its Tasks."""

    _threads: ExecutionPool | None = field(default=None, init=False, repr=False)
    _pending: int = field(default=0, init=False, repr=False)
    _progress: int = field(default=0, init=False, repr=False)
    """Attempts started or returned: what a test drain counts as its work moving."""
    _lanes: dict[UUID, ExecutionLane] = field(default_factory=dict, init=False, repr=False)
    _failures: dict[UUID, str] = field(default_factory=dict, init=False, repr=False)
    _behind: dict[UUID, tuple[LocalApplicationCommand, ExecutionLane, str | None]] = field(
        default_factory=dict, init=False, repr=False
    )
    """A command submitted for a Task whose command still runs: it starts when that one
    returns, so one Task never has two executions at once."""
    _reached: set[UUID] = field(default_factory=set, init=False, repr=False)
    """Tasks in `_running` that a cancel or a submission reached: whoever ends their place reads
    the registry again before it lets the place go (`_leave_place`)."""
    _cancelling: set[UUID] = field(default_factory=set, init=False, repr=False)
    """The places in `_running` an idle Task's cancel holds: no command runs in one, so a worker
    that ends beside it still finds the dispatcher idle."""
    _executing: set[UUID] = field(default_factory=set, init=False, repr=False)
    _running: dict[UUID, str | None] = field(default_factory=dict, init=False, repr=False)
    """Queued or executing work, with the confirmed Task version when it has one."""
    _waiting: dict[UUID, tuple[LocalApplicationCommand, str | None]] = field(
        default_factory=dict, init=False, repr=False
    )
    """Commands that returned before their Task's turn came: another Task held the running
    place (a deferral, which no command drives while it waits, among them) or stood ahead of
    it in the queue. Each is driven again once the place is free, in admission order."""
    _submitting: int = field(default=0, init=False, repr=False)
    """Submissions and resumes under way: a Task is recorded before its command is held."""
    _owned_tasks: set[UUID] = field(default_factory=set, init=False, repr=False)
    """Submitted here or restored with an installed command under the Host lease."""
    _lock: threading.Condition = field(default_factory=threading.Condition, init=False, repr=False)
    """This dispatcher's own state. No registry read or write runs under it: a session read holds
    the log while it asks what runs here, and the registry's every call waits for the log."""
    _closed: bool = field(default=False, init=False, repr=False)
    _admitting: int = field(default=0, init=False, repr=False)
    _observing: int = field(default=0, init=False, repr=False)
    """Incidental background reads among `_admitting` (`observe_while_awake`)."""
    _trim_waiting: int = field(default=0, init=False, repr=False)
    """Trims waiting for incidental reads to finish; a new incidental read waits for them."""
    _serving: int = field(default=0, init=False, repr=False)
    _asked: int = field(default=0, init=False, repr=False)
    """Those among `_serving` that ask for more than a read."""
    _foreground_wakes: list[Callable[[], None]] = field(
        default_factory=list, init=False, repr=False
    )
    _idle_resume: Callable[[], None] | None = field(default=None, init=False, repr=False)
    _deep_trimmed: bool = field(default=False, init=False, repr=False)
    _handing_over: bool = field(default=False, init=False, repr=False)
    """The workspace is being suspended, trimmed or reopened (`_hand_over`): new work waits."""
    _generation: int = field(default=0, init=False, repr=False)
    _depth: threading.local = field(default_factory=threading.local, init=False, repr=False)
    _last_needed: float = field(default_factory=lambda: monotonic(), init=False, repr=False)
    _reader_leases: dict[str, float] = field(default_factory=dict, init=False, repr=False)
    admissions: int = field(default=0, init=False)
    executions: int = field(default=0, init=False)
    _idle: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    """One idle observer at a time, however many workers come idle together."""
    _idle_again: bool = field(default=False, init=False, repr=False)
    """An idle moment that came while the observer or a Task ran: it runs once more after."""
    _idle_work: Loop = field(default_factory=lambda: Loop("idle-work"), init=False, repr=False)
    _idle_timer: Timer | None = field(default=None, init=False, repr=False)
    observer_failures: int = field(default=0, init=False)
    last_observer_failure: str | None = field(default=None, init=False)
    """Exception class of the last hook failure; never its message."""

    # ------------------------------------------------------------- lifecycle

    def _admit(
        self, action: Callable[[], _Value], activity: bool = True, *, idle: bool = False
    ) -> _Value:
        """Reserve an admitted action through its nested handoffs, outside the state lock. A new
        idle owner's work is refused once the dispatcher closed, whatever stop was asked."""
        depth = getattr(self._depth, "value", 0)

        def refuse_closed() -> None:
            if self._closed and not depth and (activity or idle or not self.stop_requested()):
                raise _DispatcherClosed("local_application.dispatcher_closed")

        def admitted() -> None:
            self._admitting += 1
            self._generation += activity

        self._enter(admitted, check=refuse_closed)
        self._depth.value = depth + 1
        try:
            # An admission hashes each payload once, sharing its caller's digests.
            with stage_digests(open_stage_digests()):
                return action()
        finally:
            self._depth.value = depth
            self._release_admission(activity)

    @contextmanager
    def serving_request(self, *, resume_writer: bool = True, asked: bool = False) -> Iterator[None]:
        """Keep idle work out of the whole served request, including its response; one that asks
        for more than a read (`asked`) has the Host's own work give way too (`asked_work`)."""

        def served() -> None:
            self._serving += 1
            self._asked += asked

        self._enter(served, reopen=resume_writer)
        try:
            with (
                stage_digests(),
                verified_array_read_scope(),
                verified_file_scope(models_of=self.verified_run),
            ):
                yield
        finally:
            with self._lock:
                self._serving -= 1
                self._asked -= asked
                self._wake_if_idle()

    def _release_admission(self, activity: bool, *, observing: bool = False) -> None:
        with self._lock:
            self._admitting -= 1
            self._observing -= observing
            if activity:
                self._last_needed = monotonic()
            self._lock.notify_all()
            self._wake_if_idle()

    def watch_foreground_idle(self, wake: Callable[[], None]) -> None:
        """Install the idle signal and offer the same handoff at startup."""
        with self._lock:
            self._foreground_wakes.append(wake)
            if self._foreground_idle():
                wake()

    def _wake_if_idle(self) -> None:
        if self._foreground_idle():
            for wake in self._foreground_wakes:
                wake()

    def admit_request(self, action: Callable[[], _Value], activity: bool = True) -> _Value:
        """Keep request admission on its caller and mark its queued work interactive."""
        previous = getattr(self._depth, "lane", "background")
        self._depth.lane = "interactive"
        try:
            return self._admit(action, activity)
        finally:
            self._depth.lane = previous

    def admit_idle(self, action: Callable[[], None]) -> bool:
        """Run an idle owner's work on the caller's thread under an admission the Host's stop
        drains, never counted as activity.

        Args:
            action: The idle work; it reads `closing` at its own boundaries.

        Returns:
            Whether it ran: False, with nothing run, once the dispatcher closed, the Host's stop
            included: a queued idle take never reopens a workspace the stop is draining.
        """
        try:
            self._admit(action, activity=False, idle=True)
        except _DispatcherClosed:
            return False
        return True

    def check_task_admission(self) -> None:
        """Refuse read-only preparation while stopping, before a Task has its lease."""
        if self.closing:
            raise _DispatcherClosed("local_application.dispatcher_closed")

    def _begin_drain(self, *, timeout: float = HOST_STOP_SECONDS) -> list[str] | None:
        """Refuse new top-level work while admitted handoffs finish. The drain is an event for each
        executing Task: a work item waiting on its Task's events reads the Host's stop at once."""
        if not self._lock.acquire(timeout=max(0.0, timeout)):
            return None
        try:
            self._closed = True
            executing = tuple(self._executing)
        finally:
            self._lock.release()
        for task_id in executing:
            EVENTS.publish(("task", str(task_id)))
        return sorted(str(task_id) for task_id in executing)

    def run_between_tasks(self, action: Callable[[], None]) -> None:
        """Try for an exclusive idle slice while the caller holds its owner's guards."""
        if not self._lock.acquire(blocking=False):
            return
        try:
            if (
                not self._closed
                and not self._running
                and not self._serving
                and self._admitting == 1
            ):
                action()
        finally:
            self._lock.release()

    def finishing(self, *, timeout: float = -1.0) -> list[str] | None:
        """Name the commands still executing while this Host stops; None when the dispatcher is
        busy past `timeout` (a stop past its bound reads them without waiting on it)."""
        if not self._lock.acquire(timeout=timeout):
            return None
        try:
            return sorted(str(task_id) for task_id in self._executing)
        finally:
            self._lock.release()

    def _foreground_idle(self, *, suspended: bool = False) -> bool:
        return not (
            self._closed
            or (self._idle_resume is not None and not suspended)
            or self._running
            or self._waiting
            or self._admitting
            or self._serving
        )

    def suspend_when_idle(
        self, seconds: float, suspend: Callable[[], None], reopen: Callable[[], None]
    ) -> bool:
        """Reserve a quiescent writer turn until suspension finishes."""
        with self._lock:
            self._let_reads_finish(seconds, suspended=False)
            if (
                not self._foreground_idle()
                or self._idle_busy()
                or monotonic() < self._last_needed + seconds
            ):
                return False
            self._idle_resume = reopen
            self._claim_workspace()
        try:
            self._hand_over(suspend)
        except BaseException:
            # Half suspended: reopened now, or by the next request while that cannot be done.
            self._enter(lambda: None)
            raise
        return True

    def _let_reads_finish(self, seconds: float, *, suspended: bool) -> None:
        """Under the lock, before a due trim judges idleness: when incidental reads are all that
        keep this dispatcher busy, wait on its Condition for them to finish (at most
        INCIDENTAL_READ_WAIT_SECONDS), new ones held back meanwhile, so a trim is not lost to a
        supervision pass. Any other work refuses the trim at once, as before."""
        reading = self._observing and self._admitting == self._observing
        others = (
            self._closed
            or (self._idle_resume is not None and not suspended)
            or self._running
            or self._waiting
            or self._serving
            or self._pending
            or self._idle_again
            or self._idle.locked()
        )
        if not reading or others or monotonic() < self._last_needed + seconds:
            return
        self._trim_waiting += 1
        try:
            self._lock.wait_for(lambda: not self._observing, INCIDENTAL_READ_WAIT_SECONDS)
        finally:
            self._trim_waiting -= 1
            self._lock.notify_all()

    def deepen_when_idle(
        self, seconds: float, release: Callable[[], None], settled: Callable[[], None]
    ) -> bool:
        """Trim reusable resources with no admitted work, including during suspension; `settled`
        runs once they are released, before any work is admitted again."""

        def retire() -> None:
            release()
            scope, self._threads = self._threads, None
            if scope is not None:
                scope.close()
            self._deep_trimmed = True
            settled()

        with self._lock:
            if not self._deep_trimmed:
                self._let_reads_finish(seconds, suspended=True)
            if (
                self._deep_trimmed
                or not self._foreground_idle(suspended=True)
                or self._idle_busy()
                or monotonic() < self._last_needed + seconds
            ):
                return False
            self._claim_workspace()
        self._hand_over(retire)
        return True

    def quiet(self, seconds: float) -> bool:
        """Whether nothing has been asked for that long, on a trimmed Host too."""
        with self._lock:
            return (
                self._foreground_idle(suspended=True)
                and not self._idle_busy()
                and monotonic() >= self._last_needed + seconds
            )

    def seconds_to_trim(self, light: float, deep: float) -> float | None:
        """Give the resident launcher its next deadline, or wait for an idle signal."""
        with self._lock:
            if not self._foreground_idle(suspended=True) or self._idle_busy():
                return None
            if self._idle_resume is None:
                seconds = light
            elif not self._deep_trimmed:
                seconds = deep
            else:
                return None
            return max(0.0, self._last_needed + seconds - monotonic())

    def _claim_workspace(self) -> None:
        """Under the lock, claim the workspace for the `_hand_over` that follows: admitted work, so
        nothing finds the Host idle and a close waits for it, while new work waits for its end."""
        self._handing_over = True
        self._admitting += 1

    def _hand_over(self, work: Callable[[], None]) -> None:
        """Suspend, trim or reopen the claimed workspace outside the lock: that work waits for the
        log, whose reader may be asking this dispatcher what runs."""
        depth = getattr(self._depth, "value", 0)
        self._depth.value = depth + 1
        try:
            work()
        finally:
            self._depth.value = depth
            with self._lock:
                self._handing_over = False
                self._admitting -= 1
                self._lock.notify_all()

    def _enter(
        self,
        admit: Callable[[], None],
        *,
        check: Callable[[], None] = lambda: None,
        reopen: bool = True,
    ) -> None:
        """Run `admit` under the lock once no hand-over is under way and, with `reopen`, what a
        trim closed stands open again. `check` refuses first, and again after a reopening. Work
        already admitted goes on, the hand-over's own included."""

        def entered() -> bool:
            """Whether it is admitted, or the reopening it needs is claimed."""
            with self._lock:
                if not getattr(self._depth, "value", 0):
                    self._lock.wait_for(lambda: not self._handing_over)
                check()
                if reopen and not self._handing_over:
                    if self._idle_resume is not None:
                        self._claim_workspace()
                        return False
                    if self._deep_trimmed:
                        self._reopened()
                admit()
                return True

        def resume() -> None:
            assert self._idle_resume is not None
            self._idle_resume()
            self._reopened()

        while not entered():
            self._hand_over(resume)

    def _reopened(self) -> None:
        self._idle_resume = None
        self._deep_trimmed = False
        self._last_needed = monotonic()

    def observe_while_awake(self, action: Callable[[], object]) -> None:
        """Reserve an incidental background read without reopening a suspended workspace."""
        with self._lock:
            # A waiting trim goes first, and one under way ends.
            self._lock.wait_for(lambda: not (self._trim_waiting or self._handing_over))
            if self._closed or self._idle_resume is not None:
                return
            self._admitting += 1
            self._observing += 1
        try:
            action()
        finally:
            self._release_admission(activity=False, observing=True)

    def serving(self) -> bool:
        """Whether a request is being answered now."""
        with self._lock:
            return self._serving > 0

    def foreground_idle(self) -> bool:
        """Observe an idle turn before beginning a non-writing slice."""
        with self._lock:
            return self._foreground_idle()

    def publish_when_idle(self, action: Callable[[], None]) -> bool:
        """Reserve the small visible write of an otherwise separately prepared publication."""
        with self._lock:
            if not self._foreground_idle():
                return False
            action()
            return True

    def _idle_busy(self) -> bool:
        """Read the current busy facts while the caller holds the admission lock."""
        return any(
            (
                self._admitting,
                self._running,
                self._pending,
                self._idle_again,
                self._idle.locked(),
            )
        )

    def admit_reader(self, reference: str, *, seconds: float) -> None:
        """Hold idle retirement for an external reader while the Host is open."""
        with self._lock:
            if self._closed:
                return  # an admitted handoff can finish as an explicit stop drains it
            now = monotonic()
            self._expire_readers(now)
            self._reader_leases[reference] = now + seconds

    def serve_reading(self, web: LocalWebApplication, seconds: Callable[[], float]) -> None:
        """Keep the Host for as long as a person reads its page: their own input there holds it for
        one idle span. It is a reader's lease, so it opens no writer and moves no trim."""

        @web.route(
            "POST", "/api/session/reading", mutates=True, traced=False, workspace_admission=False
        )
        def reading(_query: Mapping[str, list[str]], _payload: dict[str, Any]) -> object:
            self.check_task_admission()  # a Host that is stopping says so
            self.admit_reader("workbench", seconds=seconds())
            return {"status": "READING"}

    def release_reader(self, reference: str) -> None:
        """Release only the external read whose owner accepted its answer."""
        with self._lock:
            self._reader_leases.pop(reference, None)

    def _expire_readers(self, now: float) -> bool:
        """Discard elapsed leases and say whether any remain, under the admission lock."""
        for reference, deadline in tuple(self._reader_leases.items()):
            if now >= deadline:
                del self._reader_leases[reference]
        return bool(self._reader_leases)

    def _idle_expired(self, seconds: int, needed: Callable[[], bool]) -> bool:
        """Claim idle shutdown only after owner reads and admission facts agree."""
        now = monotonic()
        with self._lock:
            if not seconds or self._closed or self._serving or self._idle_busy():
                return False
            if now < self._last_needed + seconds:
                return False
            if self._expire_readers(now):
                return False
            generation, owned = self._generation, self._owned_tasks.difference(self._failures)
        try:
            keep = needed() or any(
                task.task_id in owned
                and task.lifecycle
                in {
                    TaskLifecycle.QUEUED,
                    TaskLifecycle.RUNNING,
                    TaskLifecycle.DEFERRED,
                    TaskLifecycle.RECOVERY_REQUIRED,
                }
                for task in self.status_port.tasks()
            )
        except Exception:
            keep = True
        with self._lock:
            if keep:
                self._last_needed = max(self._last_needed, now)
            if keep or self._closed or self._serving or self._generation != generation:
                return False
            if self._idle_busy():
                return False
            ended = monotonic()
            if ended < self._last_needed + seconds or self._expire_readers(ended):
                return False
            self._closed = True
            return True

    def start(self) -> None:
        """Bind the dispatcher to the process execution owner."""
        with self._lock:
            if self._closed and not getattr(self._depth, "value", 0):
                raise _DispatcherClosed("local_application.dispatcher_closed")
            self._open_slots()

    def _open_slots(self) -> ExecutionPool:
        if self._threads is None:
            self._threads = ExecutionPool(self._wanted())
        elif not self._closed:
            self._threads.grow(self._wanted())
        return self._threads

    def _enqueue(
        self,
        command: LocalApplicationCommand,
        task_id: UUID,
        expected_task_hash: str | None,
        lane: ExecutionLane,
    ) -> None:
        with self._lock:
            scope = self._open_slots()
            self._pending += 1
            try:
                scope.submit(
                    partial(
                        run_background,
                        partial(self._run_command, task_id, command, expected_task_hash, lane),
                        "BACKGROUND_TASK",
                        task_id,
                    ),
                    lane=lane,
                )
            except BaseException:
                self._pending -= 1
                raise

    def _wanted(self) -> int:
        """The workers the running places want; one when the setting cannot be read."""
        try:
            return max(1, self.workers())
        except Exception:
            return 1

    def close(self, *, timeout: float | None = None) -> bool:
        """Refuse new admissions and wait for the dispatcher's own commands to settle."""
        deadline = None if timeout is None else time.monotonic() + timeout
        if not self._lock.acquire(timeout=-1.0 if timeout is None else max(0.0, timeout)):
            return False
        try:
            self._closed = True
            while self._admitting or self._pending:
                left = None if deadline is None else deadline - time.monotonic()
                if getattr(self._depth, "worker", False) or (left is not None and left <= 0):
                    return False
                self._lock.wait(left)
            scope = self._threads
        finally:
            self._lock.release()
        if scope is not None:
            try:
                scope.close(deadline=deadline)
            except child_process.TreeNotStopped:
                return False
            # Admissions are closed. The owner stays reachable if this caller has no time
            # left to clear it; a later close can reap the same already-closed scope.
            left = -1.0 if deadline is None else max(0.0, deadline - time.monotonic())
            if not self._lock.acquire(timeout=left):
                return False
            try:
                if self._threads is scope:
                    self._threads = None
            finally:
                self._lock.release()
        return True

    @property
    def closing(self) -> bool:
        """Whether `close` was asked: idle work in hand stops at its next boundary."""
        return self._closed

    @property
    def worker_alive(self) -> bool:
        """Whether this dispatcher still holds its worker scope."""
        with self._lock:
            return self._threads is not None

    def __enter__(self) -> LocalBackgroundDispatcher:
        """Start the owned worker when entering the dispatch scope."""
        self.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        """Join the owned worker when leaving the dispatch scope."""
        self.close()

    # -------------------------------------------------------------- submit

    def begin(self, command: LocalApplicationCommand) -> CommandSubmission:
        """Submit what the Host does by itself, with nobody asking for it, now or by a standing
        yes: its Task's record says so, and no admission waits for it."""
        asker = REQUEST_PROVENANCE.set(RequestProvenance(vendor=HOST_ITSELF))
        try:
            return self.submit(command)
        finally:
            REQUEST_PROVENANCE.reset(asker)

    @_admitted
    def submit(self, command: LocalApplicationCommand) -> CommandSubmission:
        """Admit one command and return the task it owns. Never waits for the work.

        The admission itself is synchronous and that is deliberate: the task id,
        the queue position and the capacity refusal are all facts the caller
        needs *now*, and all three are Task Control's to state.
        """
        submitted_at = self.clock()
        try:
            admission = command.admit()
        except self.queue_full_error as error:
            return CommandSubmission(
                command_kind=command.command_kind,
                disposition="REFUSED_QUEUE_FULL",
                submitted_at=submitted_at,
                refusal_detail=str(error)[:200],
            )
        except (ValueError, KeyError) as error:
            return CommandSubmission(
                command_kind=command.command_kind,
                disposition="REFUSED_INVALID_COMMAND",
                submitted_at=submitted_at,
                refusal_detail=str(error)[:200],
            )
        # A stopped Task starts only through a confirmed recovery (`resume`, or an admission its
        # owner confirmed, each with its version): a versionless command is never queued for it,
        # and its answer names that recovery.
        confirmed = admission.expected_task_hash
        stopped_task = (
            admission.lifecycle == TaskLifecycle.RECOVERY_REQUIRED.value and confirmed is None
        )
        stopped = admission.lifecycle in {
            TaskLifecycle.BLOCKED.value,
            TaskLifecycle.CANCELLED.value,
        }
        lane: ExecutionLane = getattr(self._depth, "lane", "background")
        with self._lock:
            if (
                admission.joined
                or stopped_task
                or (confirmed is not None and self._running.get(admission.task_id) == confirmed)
            ):
                return CommandSubmission(
                    command_kind=command.command_kind,
                    disposition="JOINED",
                    submitted_at=submitted_at,
                    task_id=admission.task_id,
                    lifecycle=admission.lifecycle,
                )
            self.admissions += 1
            self._owned_tasks.add(admission.task_id)
            if not stopped and admission.task_id in self._running:
                self._behind[admission.task_id] = command, lane, confirmed
                self._reached.add(admission.task_id)
            else:
                if not stopped:
                    self._running[admission.task_id] = confirmed
                self._lanes[admission.task_id] = lane
                self._enqueue(command, admission.task_id, confirmed, lane)
        return CommandSubmission(
            command_kind=command.command_kind,
            disposition="ADMITTED",
            submitted_at=submitted_at,
            task_id=admission.task_id,
            lifecycle=admission.lifecycle,
        )

    @_admitted
    def resume(
        self,
        commands: Mapping[str, LocalApplicationCommand]
        | Callable[[], Mapping[str, LocalApplicationCommand]],
        *,
        only_task_id: UUID | None = None,
        expected_task_hash: str | None = None,
        refusal: Callable[[TaskRecord], str | None] | None = None,
        stopping: Callable[[], bool] | None = None,
    ) -> tuple[UUID, ...]:
        """Re-enqueue work the workspace still owes after a restart.

        A service that comes back up inherits whatever the last one left
        `RECOVERY_REQUIRED` or still `QUEUED`. Re-enqueuing is not re-admitting: the task, its
        identity and its verified stage prefix are already durable, and the
        command supplied here only has to know how to drive it. A factory
        loads the command registry only when there are Task records to own.
        A Task stopped by the Host's memory budget or native abort remains available
        to read and recover explicitly.

        `expected_task_hash` (with `only_task_id`) is the version a caller confirmed
        the resume against. It rides the queue item to the command, which hands it
        to Task Control's start boundary; a Task that moved meanwhile is refused
        there, inside the registry's transaction, not by a re-read here.

        `refusal` names a Task that cannot resume under the code installed now; it
        is not enqueued, and its code is this Task's failure, as for a kind this
        service does not run.

        `stopping` is asked before each Task: once a stop has come, the rest stay as
        they are, durable for the next service, and nothing is written for them.
        """
        resumed: list[UUID] = []
        # A Task that never started has no stored status projection. Restore
        # from the registry's records, with the active recovery before the queue.
        records = sorted(
            self.status_port.tasks(),
            key=lambda task: task.lifecycle is not TaskLifecycle.RECOVERY_REQUIRED,
        )
        if not records:
            return ()
        if callable(commands):
            commands = commands()
        for task in records:
            if stopping is not None and stopping():
                break
            if only_task_id is not None and task.task_id != only_task_id:
                continue
            if task.task_kind in commands:
                with self._lock:
                    self._owned_tasks.add(task.task_id)
            if task.lifecycle not in {TaskLifecycle.RECOVERY_REQUIRED, TaskLifecycle.QUEUED}:
                continue
            if only_task_id is None and task.failure_code in {TREE_MEMORY_LIMIT, HOST_ABORTED}:
                continue
            command = commands.get(task.task_kind)
            if command is None:
                # A task kind this service does not run. Leaving it alone is the
                # honest answer; another adapter owns it.
                with self._lock:
                    self._failures[task.task_id] = (
                        "local_application.recovery_command_not_installed:" + task.task_kind
                    )
                continue
            with self._lock:
                if task.task_id in self._running:
                    continue
            refused = None if refusal is None else refusal(task)
            if refused is not None:
                with self._lock:
                    self._failures[task.task_id] = refused
                continue
            with self._lock:
                if task.task_id in self._running:
                    continue
                confirmed = expected_task_hash if task.task_id == only_task_id else None
                self._running[task.task_id] = confirmed
            lane: ExecutionLane = (
                getattr(self._depth, "lane", "background")
                if only_task_id is not None
                else "background"
            )
            with self._lock:
                self._lanes[task.task_id] = lane
                self._enqueue(command, task.task_id, confirmed, lane)
            resumed.append(task.task_id)
        return tuple(resumed)

    # -------------------------------------------------------------- status

    def status(self, task_id: UUID) -> TaskSafeProjection:
        """The registry's projection, held short of terminal until work returns.

        Task Control's lifecycle is about the Task. A reader of this route is
        asking about the operation, and the operation is not over until the
        command that publishes the result has returned. Reporting the first as
        if it were the second is what let a finished run be announced before it
        could be opened.
        """
        projection = self.status_port.safe_projection(task_id)
        return self.masked(projection)

    def masked(self, projection: TaskSafeProjection) -> TaskSafeProjection:
        """Apply the operation-not-over rule to a projection read elsewhere.

        A recovery this dispatcher holds waits its turn, as a queued Task does: it awaits no
        one's decision, so a reader waits on it rather than ending there.
        """
        if not self.command_running(projection.task_id):
            return projection
        if projection.lifecycle is TaskLifecycle.RECOVERY_REQUIRED:
            return projection.model_copy(update={"lifecycle": TaskLifecycle.QUEUED})
        if projection.lifecycle not in _SETTLED_LIFECYCLES:
            return projection
        return projection.model_copy(update={"lifecycle": TaskLifecycle.RUNNING})

    def command_running(self, task_id: UUID) -> bool:
        """Whether this dispatcher's command for the Task has not yet returned.

        A command kept until the running place is free counts as not returned.
        """
        with self._lock:
            return task_id in self._running or task_id in self._waiting

    def asked_work(self) -> AskedWork:
        """What the Host's own work gives way to."""
        with self._lock:
            tasks = frozenset((self._running.keys() - self._cancelling) | self._waiting.keys())
            return AskedWork(self._asked > 0, tasks, self.admissions)

    def may_drive(self, task_id: UUID) -> bool:
        """Whether its command is held here, or may be about to be: a queued Task this dispatcher
        does not know yet, read while a submission is under way, is likely that submission's."""
        with self._lock:
            unknown = task_id not in self._owned_tasks
            return self.command_running(task_id) or (self._submitting > 0 and unknown)

    def active(self) -> tuple[TaskSafeProjection, ...]:
        """Return the registry's latest safe Task projections."""
        return self.status_port.latest_safe_projections()

    def final_lifecycle(self, projection: TaskSafeProjection) -> TaskLifecycle | None:
        """The Task's final lifecycle: one Task Control holds final, once its command returned.

        Args:
            projection: The Task, as Task Control projected it.

        Returns:
            `SUCCEEDED`, `BLOCKED` or `CANCELLED`; None while it runs, waits or may resume.
        """
        settled = self.masked(projection)
        return settled.lifecycle if settled.lifecycle in _SETTLED_LIFECYCLES else None

    def failure(self, task_id: UUID) -> str | None:
        """Why the worker stopped, when the failure was not Task Control's own.

        A stage that blocks is recorded by the registry and reads back through
        the projection. This is for the other case -- the command itself raised
        -- which would otherwise be visible only as a task that stopped moving.
        """
        with self._lock:
            return self._failures.get(task_id)

    def request_cancel(self, task_id: UUID, *, expected_task_hash: str | None = None) -> bool:
        """Request cancellation; finalize only for owned work with no command running.

        Running commands retain safe-checkpoint cancellation. Waiting work has
        no worker to observe that checkpoint, so the exclusive Host takes its
        place, which no command can then start in, and asks Task Control to
        finalize the exact accepted version before it lets the place go.

        The version handed to the registry is the caller's confirmed one when it
        carries one, else the record hash read immediately before the request;
        either way the registry's optimistic-concurrency guard decides: a cancel
        aimed at a version that has already moved is refused rather than applied
        to whatever the task became. A confirmed caller is told so
        (`TaskVersionMovedError`). A versionless caller means the Task as it is
        now: a running Task moves its version at every stage boundary, so the
        read and the command race, and the request is aimed again at the
        version it finds, `CANCEL_REAIM_LIMIT` times, before it keeps `False`
        (seen on the book journey: a cancel of a running eight-unit run was
        refused at the transaction and the run completed as if never asked).
        """
        for attempt in range(CANCEL_REAIM_LIMIT):
            projection = self.status_port.safe_projection(task_id)
            confirmed = (
                expected_task_hash
                if expected_task_hash is not None
                else projection.task_record_hash
            )
            try:
                self.status_port.request_cancel(
                    task_id=task_id,
                    expected_task_hash=confirmed,
                    observed_at=self.clock(),
                )
                break
            except self.version_moved_error as error:
                stale = isinstance(error, self.version_stale_error)
                if expected_task_hash is not None:
                    if stale:
                        raise TaskVersionMovedError("task_control.cancel_version_stale") from error
                    return False
                if not stale or attempt + 1 >= CANCEL_REAIM_LIMIT:
                    return False
        with self._lock:
            idle = task_id in self._owned_tasks and task_id not in self._running
            if idle:
                self._running[task_id] = None
                self._cancelling.add(task_id)
            elif task_id in self._running:
                self._reached.add(task_id)
        if idle:

            def leave(redrivable: bool, error: Exception | None) -> None:
                self._cancelling.discard(task_id)
                self._waiting.pop(task_id, None)
                if not self._start_behind(task_id, redrivable):
                    self._lanes.pop(task_id, None)

            if (failed := self._leave_place(task_id, leave)) is not None:
                raise failed
            # A cancelled deferral frees the running place no command held.
            self.drive_waiting()
        return True

    def _leave_place(
        self, task_id: UUID, leave: Callable[[bool, Exception | None], None]
    ) -> Exception | None:
        """End a Task's place in `_running`, once no command of it runs: `leave` runs under the
        lock as the place goes, told whether a command behind it may start and what finalizing
        its cancel raised, which is also returned.

        The registry is read, and a cancel no command will observe is finalized, before the lock
        is taken. The place is held until then, so no command of the Task starts meanwhile; a
        cancel or a submission that reached it since the read has it read again.
        """
        reached = True
        while reached:
            # Never a stopped Task, whose recovery is the confirmed path's (`resume`, with its
            # version); an unreadable status starts nothing.
            redrivable, error = False, None
            try:
                projection = self.status_port.safe_projection(task_id)
                redrivable = projection.lifecycle is not TaskLifecycle.RECOVERY_REQUIRED
                if projection.lifecycle is TaskLifecycle.CANCEL_REQUESTED:
                    self.status_port.finalize_cancel_after_writer_stopped(
                        task_id=task_id,
                        expected_task_hash=projection.task_record_hash,
                        observed_at=self.clock(),
                    )
            except Exception as raised:
                error = raised
            with self._lock:
                reached = task_id in self._reached
                self._reached.discard(task_id)
                if not reached:
                    self._running.pop(task_id, None)
                    leave(redrivable, error)
        return error

    def _start_behind(self, task_id: UUID, redrivable: bool) -> bool:
        """Under the lock, start the command submitted while the Task held its place, so the Task
        is never read as stopped between the two; whether one started."""
        behind = self._behind.pop(task_id, None)
        if behind is None or (behind[2] is None and not redrivable):
            return False
        self._running[task_id] = behind[2]
        self._lanes[task_id] = behind[1]
        self._enqueue(behind[0], task_id, behind[2], behind[1])
        return True

    def _waits_its_turn(self, task_id: UUID, seen: tuple[str, ...] | None) -> bool:
        """Whether the Task's command returned before its turn came.

        Its Task is still queued or owed its recovery, and it may not start now: a Task holds
        the places it needs or, for a queued one, stands ahead of it. A deferral holds a place
        while no command drives it, so every Task admitted meanwhile met this. A queued one that
        may start now met a turn that moved while its command ran (the places' holders or the
        queue's head, read after `may_start` against `seen`): an identity read or a refused
        start before another Task's start. A run that stopped stays the command's, with its
        failure.
        """
        try:
            own = next((task for task in self.status_port.tasks() if task.task_id == task_id), None)
            if own is None or own.lifecycle not in {
                TaskLifecycle.QUEUED,
                TaskLifecycle.RECOVERY_REQUIRED,
            }:
                return False
            if not self.status_port.may_start(task_id):
                return True
            return own.lifecycle is TaskLifecycle.QUEUED and self._stamp() != seen
        except Exception:
            return False

    def drive_waiting(self) -> None:
        """Drive again the commands whose turn had not come, each once it may start.

        The recoveries first, then the queue in its admission order, the order Task Control
        starts them in. Told of each start too, so a Task that may run beside it goes at once.
        """
        with self._lock:
            if not self._waiting or self.stop_requested():
                return
            waiting = set(self._waiting)
            lanes = dict(self._lanes)
        try:
            tasks = self.status_port.tasks()
            recoveries = [
                t.task_id for t in tasks if t.lifecycle is TaskLifecycle.RECOVERY_REQUIRED
            ]
            queue = [t.task_id for t in tasks if t.lifecycle is TaskLifecycle.QUEUED]
            interactive = [task_id for task_id in queue if lanes.get(task_id) == "interactive"]
            startable = []
            for task_id in (*recoveries, *(interactive or queue)[:1]):
                if task_id in waiting:
                    with prefer_task(task_id if task_id in interactive else None):
                        if self.status_port.may_start(task_id):
                            startable.append(task_id)
        except Exception:
            return
        with self._lock:
            for task_id in () if self.stop_requested() else startable:
                pending = self._waiting.pop(task_id, None)
                if pending is not None and task_id not in self._running:
                    command, expected_task_hash = pending
                    if expected_task_hash is None and task_id in recoveries:
                        self._lanes.pop(task_id, None)  # never a recovery nobody confirmed
                        continue
                    self._running[task_id] = expected_task_hash
                    self._enqueue(command, task_id, expected_task_hash, self._lanes[task_id])
            # A Task no longer queued or owed its recovery has nothing left for its command.
            live = {*recoveries, *queue}
            for task_id in [task_id for task_id in self._waiting if task_id not in live]:
                del self._waiting[task_id]
                self._lanes.pop(task_id, None)

    # -------------------------------------------------------------- worker

    def _run_command(
        self,
        task_id: UUID,
        command: LocalApplicationCommand,
        expected_task_hash: str | None,
        lane: ExecutionLane,
    ) -> None:
        self._depth.worker = True
        try:
            if self.stop_requested():

                def stop(_: bool, error: Exception | None) -> None:
                    self._behind.pop(task_id, None)
                    self._lanes.pop(task_id, None)
                    if error is not None:
                        self._failures[task_id] = (
                            f"{type(error).__name__}: {owner_failure_code(error) or error}"[:400]
                        )

                self._leave_place(task_id, stop)
                return
            with self._lock:
                self._executing.add(task_id)
                self._progress += 1
            with (
                gate_subject(command.command_kind, task_id),
                host_stop_scope(self.stop_requested),
                prefer_task(task_id if lane == "interactive" else None),
                # Outside its stages a command hashes each payload and observes each source
                # once, as a served request does.
                stage_digests(),
                source_role_acquisition(),
                verified_file_scope(models_of=self.verified_run),
            ):
                seen = self._stamp()
                try:
                    # Versionless work is called the way every command always was; only a
                    # confirmed version asks the command to carry it to Task Control.
                    if expected_task_hash is None:
                        command.execute(task_id)
                    else:
                        command.execute(task_id, expected_task_hash=expected_task_hash)
                    self.executions += 1
                    with self._lock:
                        self._failures.pop(task_id, None)
                except Exception as error:
                    with self._lock:
                        self._failures[task_id] = (
                            f"{type(error).__name__}: {owner_failure_code(error) or error}"[:400]
                        )
                finally:
                    waits = self._waits_its_turn(task_id, seen)
                    # Cleared whichever way it went: a caller waiting for a
                    # terminal answer must be released on failure too.

                    def leave(redrivable: bool, error: Exception | None) -> None:
                        self._executing.discard(task_id)
                        if waits and (expected_task_hash is not None or redrivable):
                            # Not a failure: its turn had not come.
                            self._behind.pop(task_id, None)
                            self._waiting[task_id] = (command, expected_task_hash)
                            self._failures.pop(task_id, None)
                        elif not self._start_behind(task_id, redrivable):
                            self._lanes.pop(task_id, None)
                        if error is not None:
                            self._failures[task_id] = (
                                f"{type(error).__name__}: {owner_failure_code(error) or error}"[
                                    :400
                                ]
                            )

                    self._leave_place(task_id, leave)
            # The command's return ends the operation a status reads (`masked`): an event.
            EVENTS.publish(("task", str(task_id)))
            self._notify_returned(command.command_kind, task_id)
            self.drive_waiting()
        finally:
            try:
                with self._lock:
                    self._last_needed = monotonic()
                    running = self._running.keys() - self._cancelling
                    callback = self.on_idle if not running and not self._closed else None
                    if self._idle_work.left() and not self._idle_again:
                        callback = None  # it failed: the timer brings it back after its pause
                    if callback is not None:
                        self._idle_again = True
                if callback is not None:
                    self._work_while_idle(callback, activity=True)
            finally:
                self._worker_returned()

    def _worker_returned(self) -> None:
        self._depth.worker = False
        with self._lock:
            self._pending -= 1
            self._progress += 1
            self._lock.notify_all()
            self._wake_if_idle()

    def _work_while_idle(self, callback: Callable[[], None], *, activity: bool) -> None:
        """Run the idle owner's work on this worker, one worker at a time. Its failure is its own:
        it never kills the worker nor reads as the failure of the Task before it, and the work
        comes back once its loop's pause is over, whether or not another Task ends."""
        while self._idle.acquire(blocking=False):
            try:
                with self._idle_work:
                    while self._idle_again:
                        self._idle_again = False
                        self._admit(callback, activity, idle=not activity)
            finally:
                self._idle.release()
            if not self._idle_again:
                break
        if self._idle_work.owed:
            if self._idle_timer is None:
                self._idle_timer = self.timers.job("idle-work", utc_now, self._bring_back_idle_work)
            self._idle_timer.arm(utc_now() + timedelta(seconds=self._idle_work.pause))

    def _bring_back_idle_work(self) -> None:
        """Give idle work that failed to a worker, at the timer's call, or leave it to the end of
        the Task that runs. It is no activity: the Host still trims and stops when idle."""
        with self._lock:
            callback = self.on_idle
            if callback is None or self._closed or not self._idle_work.owed:
                return
            self._idle_again = True
            if self._running:
                return
            turn = partial(self._idle_turn, callback)
            self._pending += 1
            try:
                self._open_slots().submit(partial(run_background, turn, "IDLE_WORK"))
            except BaseException:
                self._pending, self._idle_again = self._pending - 1, False
                raise

    def _idle_turn(self, callback: Callable[[], None]) -> None:
        self._depth.worker = True
        try:
            self._work_while_idle(callback, activity=False)
        finally:
            self._worker_returned()

    def _stamp(self) -> tuple[str, ...] | None:
        try:
            return self.status_port.turn_stamp()
        except Exception:
            return None

    def _notify_returned(self, command_kind: str, task_id: UUID) -> None:
        observer = self.on_command_returned
        if observer is None:
            return
        try:
            observer(command_kind, task_id, self.failure(task_id))
        except Exception as error:
            # The worker outlives its observer. The failure is visible on this
            # dispatcher and through the activity read, and stays off the Task:
            # its lifecycle and result were already established above.
            with self._lock:
                self.observer_failures += 1
                # The class, never the message: an observer's exception text is
                # not a safe fact and is not served or persisted anywhere.
                self.last_observer_failure = type(error).__name__

    def drain_for_tests(self, *, timeout: float = 120.0) -> None:
        """Block until the queue is empty. Test-only synchronisation.

        The bound counts from the work's last progress: an attempt that started or
        returned, or a running Task whose version moved, as it does at each stage it
        finishes. A loaded machine's slow work drains; work that makes none for
        `timeout` fails.

        Named for what it is. Production callers poll status, because a caller
        that waits for the work has undone the reason this class exists.
        """
        if not waits.wait_while_moving(
            self._lock,
            lambda: not self._pending,
            self._drain_progress,
            timeout=timeout,
            every=DRAIN_READ_SECONDS,
        ):
            raise TimeoutError("the dispatcher did not drain in time")

    def _drain_progress(self) -> tuple[int, tuple[tuple[str, int | None], ...]]:
        """Attempts started or returned, and the version of each Task whose command runs, each
        read by its id outside the lock the workers take."""
        with self._lock:
            attempts, running = self._progress, sorted(self._executing, key=str)
        return attempts, tuple((str(task_id), self._task_version(task_id)) for task_id in running)

    def _task_version(self, task_id: UUID) -> int | None:
        """A running Task's version; None when its record cannot be read, so it shows no move."""
        try:
            version: int = self.status_port.task(task_id).version
        except Exception:
            return None
        return version


__all__ = [
    "CommandAdmission",
    "CommandDisposition",
    "CommandSubmission",
    "LocalApplicationCommand",
    "LocalBackgroundDispatcher",
    "TaskQueueFullError",
    "TaskStatusPort",
    "TaskVersionMovedError",
]
