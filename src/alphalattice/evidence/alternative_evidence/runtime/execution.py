"""Control CPU use for preparation, Task reads, and Alpha model fits.

An execution parameter is the operator's, never identity (the final close-out, F1). A budget
changes how fast a preparation runs and never what it prepares: no number depends on how
the cores are split. The operator sets `auto` or a number of cores in
the workspace's typed configuration (`runtime/execution/cpu-budget.json`), by the CLI
(`cpu-budget set --cores`) or in the Workbench's settings; `auto` takes the processors not
in use when a preparation starts, never fewer than one session's safe threads
(`safe_intra_op_threads`). A preparation splits its cores between units at once and each
session's threads: the book's first unit runs alone on up to `MAXIMUM_SESSION_THREADS`
(S2 measured 1.6-1.8x at 8-16), then the later units share the cores at each safe width.
What each preparation used, and why, is appended to
`runtime/execution/preparations.jsonl`: a receipt, never identity. An Alpha study fits
one model at a time. A solo study uses the operator's budget behind the LightGBM canary.
A study admitted to share uses the canary's sealed width. What its fits used is appended to
`runtime/execution/model-fits.jsonl`. Each Task the Host starts reads
DuckDB and Arrow on the budget's cores (`workspace_runtime.reader_threads`); what it started
with is appended to `runtime/execution/tasks.jsonl`; Tasks that run at once
share the budget's cores by lease (`TaskCpuLeases`). What the Host's process tree held in private
bytes, by process kind, when a Task released its resources, when the idle workspace was suspended
and when its warm work was retired is appended to `runtime/execution/memory.jsonl`. A Feature
build in the Task spreads its listings' computation over the Host's kept workers on those cores,
one of them left to the build's writer (`feature_engine.runtime.service`); the rows are the same
at any count.
"""

from __future__ import annotations

import importlib.metadata
import logging
import os
import platform
import time
from collections import deque
from collections.abc import Callable, Hashable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from threading import Condition, Lock
from typing import Annotated, Any, Literal, Protocol, TypeVar, cast
from uuid import UUID

import psutil
from pydantic import BaseModel, ConfigDict, Field

from alphalattice.capabilities.domain_contracts.host_stop import checkpoint
from alphalattice.control.observation_runtime.telemetry.process_metrics import (
    busy_logical_processors,
    runtime_machine_capacity,
)
from alphalattice.control.task_control.contracts import TaskLifecycle, TaskRecord
from alphalattice.kernel.execution import EVENTS, EventDeadline, below_normal_thread
from alphalattice.kernel.identity import BLAKE3_PATTERN
from alphalattice.kernel.resources import (
    ResourceAmounts,
    ResourceLeases,
    current_resource_lease,
    logical_cpu_count,
    use_resource_lease,
)
from alphalattice.kernel.telemetry import tree_reading

_LOG = logging.getLogger(__name__)
AUTO_FOREGROUND_PROCESSORS_PER_CORE = 8
AUTO_FOREGROUND_UNREAD_LOAD_HEADROOM = 2
AUTO_FOREGROUND_MAXIMUM_SHARE = 0.75

MAXIMUM_SESSION_THREADS = 16
"""The most threads one unit is planned (S2 measured 1-16, identical)."""


def safe_intra_op_threads(cpu_count: int | None = None) -> int:
    """The desktop-safe threads of one unit when no CPU budget says otherwise: the processors,
    up to four (`logical_cpu_count()` when `cpu_count` is None)."""
    detected = logical_cpu_count() if cpu_count is None else cpu_count
    return max(1, min(4, detected or 1))


EXECUTION_DIRECTORY = "execution"
"""Under the workspace's `runtime/`, beside the Host's own state and outside the managed
evidence roots: a setting and a log, not evidence."""
CPU_BUDGET_FILE = "cpu-budget.json"
PREPARATIONS_FILE = "preparations.jsonl"
FIRST_UNIT_WAIT_SECONDS = 1800.0
"""The longest a later unit waits for its book's first unit (162 s on the median book)."""
MODEL_FITS_FILE = "model-fits.jsonl"
TASKS_FILE = "tasks.jsonl"
MEMORY_FILE = "memory.jsonl"
MAXIMUM_CPU_BUDGET = 1024

Cores = Annotated[int, Field(ge=1, le=MAXIMUM_CPU_BUDGET, strict=True)]
Chooser = Literal["DEFAULT", "HUMAN", "INSTALLED_AGENT", "EXTERNAL_AUTOMATION"]


class _Record(BaseModel):  # type: ignore[misc]
    model_config = ConfigDict(extra="forbid", frozen=True)


class CpuBudget(_Record):
    """The operator's CPU budget: `auto`, or the cores a preparation may use."""

    schema_version: Literal[1] = 1
    cpu_budget: Literal["auto"] | Cores = "auto"
    chosen_by: Chooser = "DEFAULT"
    chosen_at: datetime | None = None


class MachineLoad(_Record):
    """Describe machine capacity and load at preparation time.

    An operator or agent reads these values to choose a budget.
    """

    processors: int = Field(ge=1)
    """The logical processors this process may run on."""
    busy_processors: float | None = Field(ge=0)
    """Processors in use over a quarter second, every process's work; None when unread."""
    total_memory_bytes: int = Field(ge=0)
    available_memory_bytes: int = Field(ge=0)
    preparations_running: int = Field(ge=0)
    """Book preparations of this Host running when read."""


class PreparationExecution(_Record):
    """What one preparation ran with, and why."""

    task_id: UUID | None
    units: int = Field(ge=1)
    cpu_budget: Literal["auto"] | Cores
    cores: int = Field(ge=1)
    units_at_once: int = Field(ge=1)
    threads_first_unit: int = Field(ge=1)
    threads_per_session: int = Field(ge=1)
    reason: str
    machine: MachineLoad
    planned_at: datetime


class PlatformIdentity(_Record):
    """Describe the machine and libraries used by a Task.

    This belongs to the realization record, not the Task identity.
    """

    system: str
    release: str
    architecture: str
    processor: str
    python: str
    libraries: dict[str, str]


def platform_identity(*, processor: str) -> PlatformIdentity:

    libraries = {}
    for name in ("numpy", "pandas", "pyarrow", "duckdb", "lightgbm", "scikit-learn"):
        try:
            libraries[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            continue
    return PlatformIdentity(
        system=platform.system(),
        release=platform.release(),
        architecture=platform.machine(),
        processor=processor,
        python=platform.python_version(),
        libraries=libraries,
    )


class TaskReaderExecution(_Record):
    """What one Task's DuckDB and Arrow reads ran with, and why."""

    task_id: UUID
    task_kind: str
    cpu_budget: Literal["auto"] | Cores
    cores: int = Field(ge=1)
    reader_threads: int = Field(ge=1)
    reason: str
    machine: MachineLoad
    started_at: datetime
    platform: PlatformIdentity | None = None
    """Absent from what a Task recorded before the realization record (N4)."""
    running_beside: int = Field(default=0, ge=0)
    """Other Tasks holding cores when this one took its lease."""
    cpu_ceiling: int | None = Field(default=None, ge=1)
    """The cores every running Task's lease stays within, the budget's; None before leases."""
    priority: str | None = None
    """The process's scheduling priority the Task ran at; None before it was kept."""


class ModelFitExecution(_Record):
    """What one Alpha study's LightGBM fits ran with, and why."""

    program_hash: str = Field(pattern=BLAKE3_PATTERN)
    cpu_budget: Literal["auto"] | Cores
    cores: int = Field(ge=1)
    lightgbm_threads: int = Field(ge=1)
    reason: str
    machine: MachineLoad
    planned_at: datetime
    numerical_threads: tuple[tuple[str, int], ...] = ()
    """Each numerical library's thread count (BLAS, OpenMP) as the child inherits it: the fold
    metrics' sums split by it, so a result claims no equality with a run under another (PA3).
    Empty on records written before it was kept."""


class ProcessBytes(_Record):
    """One live process of the Host's tree with no registered kind, by name."""

    pid: int
    name: str
    private_bytes: int = Field(ge=0)


class UnreadProcess(_Record):
    """One live process of the Host's tree whose start, name or private bytes could not be read."""

    pid: int
    name: str | None
    kind: str | None


class MemoryBoundary(_Record):
    """What the Host's process tree held at one boundary, read once by the one meter
    (`kernel.telemetry.tree_reading`): its private bytes by registered process kind, and each
    process with no kind by name."""

    boundary: Literal["task_release", "idle_suspension", "deep_retirement"]
    task_id: UUID | None = None
    """The released Task's, at a task_release."""
    at: datetime
    private_bytes: int = Field(ge=0)
    kinds: dict[str, int]
    unlabelled: tuple[ProcessBytes, ...]
    unread: tuple[UnreadProcess, ...]


_Logged = TypeVar(
    "_Logged", PreparationExecution, ModelFitExecution, TaskReaderExecution, MemoryBoundary
)


def memory_reading() -> dict[str, Any] | None:
    """The Host's process tree as the one meter reads it now (`kernel.telemetry.tree_reading`),
    for a boundary's record; None, logged by name, when the reading fails (a process psutil may
    not read included, as Linux's parent snapshot raises), so a boundary's sample is omitted and
    never fails the transition that takes it."""
    try:
        reading: dict[str, Any] = tree_reading(psutil)
    except (OSError, ValueError, psutil.Error) as error:
        _LOG.warning("the memory reading was omitted: %r", error)
        return None
    return reading


class MemorySamples:
    """The boundary readings of one idle trim: each taken with its time at the end of its
    transition, under the dispatcher's lock, and appended in order once the dispatcher returns,
    outside admission."""

    def __init__(self, clock: Callable[[], datetime]) -> None:
        """Bind the Host's clock; nothing is read until a transition takes its sample."""
        self.clock = clock
        self.taken: list[tuple[Literal["idle_suspension", "deep_retirement"], datetime, Any]] = []

    def take(self, boundary: Literal["idle_suspension", "deep_retirement"]) -> None:
        """Read the tree and the time together, as the transition's last step."""
        self.taken.append((boundary, self.clock(), memory_reading()))

    def keep(self, store: CpuBudgetStore) -> None:
        """Append each sample taken, oldest first; an omitted one appends nothing."""
        for boundary, at, reading in self.taken:
            store.record_memory(boundary, reading, at=at)


def parse_cpu_budget(value: object) -> Literal["auto"] | int:
    """`auto` or a whole number of cores from 1; anything else refused by name."""
    if value == "auto":
        return "auto"
    if isinstance(value, str) and value.isdigit():
        value = int(value)
    if type(value) is not int or not 1 <= value <= MAXIMUM_CPU_BUDGET:
        raise ValueError("execution.cpu_budget_invalid")
    return value


def machine_load(*, preparations_running: int = 0, sample_busy: bool = True) -> MachineLoad:
    """Read capacity, sampling load only when the caller needs it for its policy."""
    capacity = runtime_machine_capacity()
    return MachineLoad(
        processors=len(capacity.allowed_logical_processor_ids),
        # The work on this process's own processors, not the machine's.
        busy_processors=(
            busy_logical_processors(processor_ids=capacity.allowed_logical_processor_ids)
            if sample_busy
            else None
        ),
        total_memory_bytes=capacity.total_memory_bytes,
        available_memory_bytes=capacity.available_memory_bytes,
        preparations_running=preparations_running,
    )


def budget_cores(
    budget: CpuBudget,
    machine: MachineLoad,
    *,
    floor: int = 1,
    floor_reason: str = "one thread",
    polite: bool = False,
) -> tuple[int, str]:
    """Return the cores available to one piece of work and the reason.

    `auto` is the processors not in use (other preparations' work among what is in use),
    never fewer than `floor`; a number of cores is held to the processors this process may
    use and shared with the preparations already running. Polite work adds foreground
    headroom to Auto while retaining its one-core minimum.
    """
    processors = machine.processors
    others = machine.preparations_running
    if budget.cpu_budget == "auto":
        if machine.busy_processors is None:
            idle = processors
            reason = f"auto: the {processors} processors (the machine's load was not read)"
        else:
            idle = max(0, int(processors - machine.busy_processors))
            reason = f"auto: {idle} of {processors} processors not in use"
            if others:
                reason += f", {others} other preparations running among the rest"
        if polite:
            processors_per_core = AUTO_FOREGROUND_PROCESSORS_PER_CORE
            headroom = (
                AUTO_FOREGROUND_UNREAD_LOAD_HEADROOM
                if machine.busy_processors is None
                else (processors + processors_per_core - 1) // processors_per_core
            )
            cores = max(1, min(idle - headroom, int(processors * AUTO_FOREGROUND_MAXIMUM_SHARE)))
            return cores, f"{reason}; {cores} after foreground headroom"
        cores = max(floor, min(processors, idle))
        if cores > idle:
            reason += f"; never fewer than {floor_reason}"
        return cores, reason
    cores = min(budget.cpu_budget, processors)
    reason = f"set to {budget.cpu_budget} cores"
    if budget.cpu_budget > processors:
        reason += f", held to the {processors} processors this process may use"
    if others:
        cores = max(1, cores // (others + 1))
        reason += f"; shared with {others} other preparations running"
    return cores, reason


def plan_execution(
    budget: CpuBudget,
    machine: MachineLoad,
    *,
    units: int,
    task_id: UUID | None,
    planned_at: datetime,
) -> PreparationExecution:
    """Split the budget between units at once and each session's threads.

    `auto` is the processors not in use (other preparations' work among what is in use); a
    number of cores is held to the processors this process may use and shared with the
    preparations already running. At least one session of the safe width runs.
    """
    safe = safe_intra_op_threads(machine.processors)
    cores, reason = budget_cores(
        budget, machine, floor=safe, floor_reason=f"one session's {safe} threads"
    )
    units = max(1, units)
    at_once = max(1, min(units, cores // safe))
    threads = max(1, min(MAXIMUM_SESSION_THREADS, cores // at_once))
    first = max(1, min(MAXIMUM_SESSION_THREADS, cores))
    reason += (
        f"; the first unit alone on {first} threads"
        if units == 1
        else f"; the first unit alone on {first} threads, then {at_once} units at once "
        f"on {threads} threads each"
    )
    return PreparationExecution(
        task_id=task_id,
        units=units,
        cpu_budget=budget.cpu_budget,
        cores=cores,
        units_at_once=at_once,
        threads_first_unit=first,
        threads_per_session=threads,
        reason=reason,
        machine=machine,
        planned_at=planned_at,
    )


_LOG_LOCK = Lock()
"""One for the process: the stores of Tasks that run at once append to the same logs."""


class CpuBudgetStore:
    """The workspace's CPU budget and the log of what preparations ran with."""

    def __init__(self, runtime_root: Path) -> None:
        """Locate the budget setting and execution logs under the runtime root."""
        self.root = runtime_root / EXECUTION_DIRECTORY
        self._lock = _LOG_LOCK

    def read(self) -> CpuBudget:
        """Read the selected budget, defaulting to ``auto``.

        Refuse an unreadable file by name so the operator can set it again.
        """
        path = self.root / CPU_BUDGET_FILE
        if not path.is_file():
            return CpuBudget()
        try:
            return cast(CpuBudget, CpuBudget.model_validate_json(path.read_bytes()))
        except (OSError, ValueError) as error:
            raise ValueError("execution.cpu_budget_unreadable") from error

    def write(self, value: object, *, chosen_by: Chooser, chosen_at: datetime) -> CpuBudget:
        """Validate and atomically write the operator's CPU budget."""
        budget = CpuBudget(
            cpu_budget=parse_cpu_budget(value), chosen_by=chosen_by, chosen_at=chosen_at
        )
        with self._lock:
            self.root.mkdir(parents=True, exist_ok=True)
            path = self.root / CPU_BUDGET_FILE
            staged = path.with_name(path.name + ".partial")
            staged.write_text(budget.model_dump_json(), encoding="utf-8")
            os.replace(staged, path)
        return budget

    def record(
        self,
        execution: PreparationExecution | ModelFitExecution | TaskReaderExecution | MemoryBoundary,
    ) -> None:
        """Append an execution receipt to its corresponding log."""
        name = (
            MODEL_FITS_FILE
            if isinstance(execution, ModelFitExecution)
            else TASKS_FILE
            if isinstance(execution, TaskReaderExecution)
            else MEMORY_FILE
            if isinstance(execution, MemoryBoundary)
            else PREPARATIONS_FILE
        )
        with self._lock:
            self.root.mkdir(parents=True, exist_ok=True)
            with (self.root / name).open("a", encoding="utf-8") as log:
                log.write(execution.model_dump_json() + "\n")

    def last(self) -> PreparationExecution | None:
        """Return the last readable preparation receipt.

        Return ``None`` before the first receipt or for a partial last line.
        """
        return self._last(PREPARATIONS_FILE, PreparationExecution)

    def last_task(self) -> TaskReaderExecution | None:
        """Return the last Task reader execution, if recorded."""
        return self._last(TASKS_FILE, TaskReaderExecution)

    def task_execution(self, task_id: UUID) -> TaskReaderExecution | None:
        """Return the latest reader execution for a Task, if recorded."""
        found = self._each(TASKS_FILE, TaskReaderExecution, lambda v: v.task_id == task_id)
        return found[-1] if found else None

    def model_fit_execution(self, program_hash: str) -> ModelFitExecution | None:
        """Return the latest LightGBM execution for a Program, if recorded."""
        found = self._each(
            MODEL_FITS_FILE, ModelFitExecution, lambda v: v.program_hash == program_hash
        )
        return found[-1] if found else None

    def _each(
        self, name: str, kind: type[_Logged], wanted: Callable[[_Logged], bool]
    ) -> list[_Logged]:
        try:
            lines = (self.root / name).read_bytes().splitlines()
        except OSError:
            return []
        found = []
        for line in lines:
            try:
                value = kind.model_validate_json(line)
            except ValueError:
                continue  # a partial line
            if wanted(value):
                found.append(value)
        return found

    def record_memory(
        self,
        boundary: Literal["task_release", "idle_suspension", "deep_retirement"],
        reading: dict[str, Any] | None,
        *,
        at: datetime,
        task_id: UUID | None = None,
    ) -> None:
        """Append `reading` (`memory_reading`), taken with `at` at the boundary, as its record; an
        omitted reading appends nothing, and a write refused is logged, never raised: the record
        explains memory and decides nothing."""
        if reading is None:
            return
        try:
            self.record(MemoryBoundary(boundary=boundary, task_id=task_id, at=at, **reading))
        except (OSError, ValueError) as error:
            _LOG.warning("the %s memory record was not kept: %r", boundary, error)

    def last_model_fits(self) -> ModelFitExecution | None:
        """Return the last Alpha study's LightGBM execution, if recorded."""
        return self._last(MODEL_FITS_FILE, ModelFitExecution)

    def _last(self, name: str, kind: type[_Logged]) -> _Logged | None:
        path = self.root / name
        try:
            with path.open("rb") as log:
                log.seek(max(0, path.stat().st_size - 16384))
                lines = log.read().splitlines()
        except OSError:
            return None
        try:
            return kind.model_validate_json(lines[-1]) if lines else None
        except ValueError:
            return None


class RunningPreparations:
    """The book preparations of this process, which a new plan shares the budget with."""

    def __init__(self) -> None:
        """Track the preparations running in this process."""
        self._lock = Lock()
        self._plans: dict[UUID, PreparationExecution] = {}

    def begin(self, task_id: UUID, plan: PreparationExecution) -> None:
        """Register a preparation's plan."""
        with self._lock:
            self._plans[task_id] = plan

    def running(self, alive: Callable[[UUID], bool]) -> int:
        """How many run, forgetting those `alive` says have ended."""
        with self._lock:
            for task_id in [value for value in self._plans if not alive(value)]:
                del self._plans[task_id]
            return len(self._plans)

    def running_on(self, registry: TaskReader) -> int:
        """How many run as `registry` reads their Tasks: one it no longer reads as running, or
        cannot read, has ended."""

        def alive(task_id: UUID) -> bool:
            try:
                return registry.task(task_id).lifecycle is TaskLifecycle.RUNNING
            except (KeyError, ValueError):
                return False

        return self.running(alive)


class TaskReader(Protocol):
    """The Task registry's one read a running count needs."""

    def task(self, task_id: UUID) -> TaskRecord:
        """The Task's record."""
        ...


PREPARATIONS = RunningPreparations()
"""This process's preparations."""


def first_unit_settled(state: Callable[[], object], subject: Hashable) -> bool:
    """Wait until `state()` reads a book's first unit as no longer ``PENDING``: True then; False
    at once when `state()` reads None (the Task ended or failed). It reads again on each event for
    `subject`, the Task's own (a Task Control row about it, or its Host's drain), never on a
    poll. A first unit still pending at `FIRST_UNIT_WAIT_SECONDS` ends the wait by name, so a
    stuck first unit holds no later unit without end and is seen.

    Raises:
        RuntimeError: ``alternative_evidence.first_unit_wait_expired``, the later unit's failure.
    """
    deadline = time.monotonic() + FIRST_UNIT_WAIT_SECONDS
    with EVENTS.subscribed(subject) as moved:
        heard = 0
        while (left := deadline - time.monotonic()) > 0:
            checkpoint()
            now = state()
            if now is None:
                return False
            if now != "PENDING":
                return True
            try:
                heard = moved.wait(heard, timeout=left, what="the book's first unit")
            except EventDeadline:
                break
    raise RuntimeError("alternative_evidence.first_unit_wait_expired")


@dataclass(slots=True)
class _TaskCpuAdmission:
    requested: ResourceAmounts
    last_release: int
    budget: CpuBudget
    machine: MachineLoad
    shared: bool


class TaskCpuLeases:
    """The cores the Tasks of this process hold at once, never more than the budget's.

    A Task takes its share before work starts. After a sibling returns its share, an admitted
    Task can widen at its next work-item boundary. Issued worker grants keep their widths.
    """

    def __init__(self) -> None:
        """Prepare the wait queue and let the first admitted group establish its grant."""
        self._leases = ResourceLeases(ResourceAmounts())
        self._turn = Condition()
        self._waiting: deque[object] = deque()
        self._requests: dict[UUID, _TaskCpuAdmission] = {}
        self._policy: tuple[CpuBudget, MachineLoad, str] | None = None
        self._released = 0

    @property
    def capacity(self) -> int:
        """Read the grant held through this group of admitted and waiting Tasks."""
        return self._leases.capacity.cpu

    @property
    def admitted_policy(self) -> tuple[CpuBudget, MachineLoad, str]:
        """Read the policy and sample that set the active group's capacity."""
        assert self._policy is not None
        return self._policy

    def current_policy(self) -> tuple[CpuBudget, MachineLoad, bool] | None:
        """Read this Task's starting policy and whether it was admitted to share."""
        lease = current_resource_lease()
        if lease is None or not isinstance(lease.holder, UUID):
            return None
        with self._turn:
            admission = self._requests.get(lease.holder)
            if admission is None:
                return None
            return admission.budget, admission.machine, admission.shared

    def _share(self, request: ResourceAmounts, places: int) -> ResourceAmounts:
        ceiling = self._leases.capacity.cpu
        share = max(1, ceiling // places)
        return ResourceAmounts(cpu=min(request.cpu, share), workers=min(request.workers, share))

    @contextmanager
    def lease(
        self,
        task_id: UUID,
        cores: int,
        places: int = 1,
        *,
        policy: tuple[CpuBudget, MachineLoad],
        workers: int | None = None,
        alone: bool = False,
        live_workers: bool = False,
    ) -> Iterator[int]:
        """Hold the reader grant and a ceiling for eligible workers until the Task ends."""
        request = ResourceAmounts(cpu=cores, workers=cores if workers is None else workers)
        ticket = object()
        with self._turn:
            if not self._leases and not self._waiting:
                budget, machine = policy
                grant, reason = budget_cores(budget, machine, polite=True)
                capacity = min(grant, max(1, machine.processors - 1))
                if capacity < grant:
                    reason += f"; {capacity} after keeping a processor for foreground work"
                self._leases.configure(ResourceAmounts(cpu=capacity, workers=capacity))
                self._policy = budget, machine, reason
            self._waiting.append(ticket)

            def wanted(others: int) -> ResourceAmounts:
                # Reserve room on the first arrival. A joiner's denominator is the live group.
                return self._share(request, others + 1 if others else places)

            def own_turn() -> bool:
                if self._waiting[0] is not ticket:
                    return False
                others = len(self._leases)
                if not others:
                    return True
                if alone or live_workers:
                    return False
                amount = wanted(others)
                free = self._leases.available
                return amount.cpu <= free.cpu and amount.workers <= free.workers

            try:
                self._turn.wait_for(own_turn)
                others = len(self._leases)
                amount = wanted(others)
                if not others:
                    ceiling = self._leases.capacity
                    worker_ceiling = ceiling.cpu
                    if live_workers:
                        # The solo Task's live inlet narrows this ceiling before each submission.
                        worker_ceiling = max(worker_ceiling, request.workers)
                        amount = amount._replace(workers=request.workers)
                    if worker_ceiling != ceiling.workers:
                        self._leases.configure(ceiling._replace(workers=worker_ceiling))
                granted = self._leases.grant(task_id, amount)
                self._requests[task_id] = _TaskCpuAdmission(
                    request, self._released, *policy, shared=places > 1 or bool(others)
                )
            finally:
                self._waiting.remove(ticket)
                self._turn.notify_all()
        try:
            with use_resource_lease(granted):
                yield others
        finally:
            with self._turn:
                self._leases.release(self._leases.held(task_id) or granted)
                del self._requests[task_id]
                self._released += 1
                self._turn.notify_all()

    def widen_at_work_item(self) -> bool:
        """Give a surviving Task its new share after a sibling leaves and waiters go first."""
        lease = current_resource_lease()
        if lease is None or not isinstance(lease.holder, UUID):
            return False
        with self._turn:
            state = self._requests.get(lease.holder)
            if state is None or state.last_release == self._released or self._waiting:
                return False
            state.last_release = self._released
            share = self._share(state.requested, len(self._leases))
            free = self._leases.available
            previous = lease.amounts
            widened = ResourceAmounts(
                cpu=max(previous.cpu, min(share.cpu, previous.cpu + free.cpu)),
                workers=max(previous.workers, min(share.workers, previous.workers + free.workers)),
            )
            if widened == previous:
                return False
            self._leases.widen(lease, widened)
            return True

    def current(self) -> int | None:
        """The cores the Task running here holds, if it holds a lease."""
        lease = current_resource_lease()
        return None if lease is None else lease.amounts.cpu

    def holders(self) -> tuple[UUID, ...]:
        """The Tasks holding cores now, the oldest lease first: the Tasks this process runs."""
        return tuple(task_id for task_id in self._leases.holders() if isinstance(task_id, UUID))

    def widest(self) -> int | None:
        """The widest running Task grant, or no grant when the Host is idle."""
        return self._leases.widest_cpu()


TASK_LEASES = TaskCpuLeases()
"""This process's Tasks' cores."""


def process_priority() -> str:
    """This process's scheduling priority: its Windows priority class, else its nice value."""
    value = psutil.Process().nice()
    names = {
        getattr(psutil, name): name.removesuffix("_PRIORITY_CLASS").lower()
        for name in dir(psutil)
        if name.endswith("_PRIORITY_CLASS")
    }
    return names.get(value, f"nice {value}")


__all__ = [
    "CPU_BUDGET_FILE",
    "EXECUTION_DIRECTORY",
    "MAXIMUM_CPU_BUDGET",
    "PREPARATIONS",
    "PREPARATIONS_FILE",
    "TASK_LEASES",
    "CpuBudget",
    "CpuBudgetStore",
    "MachineLoad",
    "PreparationExecution",
    "RunningPreparations",
    "TaskCpuLeases",
    "below_normal_thread",
    "machine_load",
    "parse_cpu_budget",
    "plan_execution",
]
