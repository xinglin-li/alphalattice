"""Admission and lifetime of the resources an execution holds, and the register of the caches
that hold memory."""

from __future__ import annotations

import logging
import os
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from threading import Lock, RLock
from uuid import UUID

from alphalattice.kernel.config import Change, declare, declare_native_startup
from alphalattice.kernel.config import current as process_config

from .caches import CacheBound, CacheRow, cache_bound, cache_register
from .cpu_budget import (
    BLAS_THREAD_CAP,
    BLAS_THREAD_VARIABLES,
    CPU_BUDGET_FILE,
    EXECUTION_DIRECTORY,
    MAXIMUM_CPU_BUDGET,
    NATIVE_THREAD_VARIABLES,
    ProcessCapacityError,
    _declare_numerical_threads,
    apply_process_affinity,
    budget_cores,
    current_allowed_logical_processors,
    logical_cpu_count,
    native_thread_width,
    native_worker_thread_settings,
    parse_cpu_budget,
    read_cpu_budget,
    safe_intra_op_threads,
    workspace_cpu_ceiling,
    write_cpu_budget,
)
from .numerical import (
    OPENMP_SEARCH,
    SINGLE_THREAD_NUMERICAL_WIDTH,
    bundled_openmp,
    limit_numerical_threads,
    numerical_thread_counts,
    numerical_thread_pools,
    openmp_search,
)
from .port import ResourceAmounts, ResourceLease, ResourcesPort

__all__ = [
    "BLAS_THREAD_CAP",
    "BLAS_THREAD_VARIABLES",
    "CPU_BUDGET_FILE",
    "EXECUTION_DIRECTORY",
    "MAXIMUM_CPU_BUDGET",
    "NATIVE_THREAD_VARIABLES",
    "OPENMP_SEARCH",
    "SINGLE_THREAD_NUMERICAL_WIDTH",
    "CacheBound",
    "CacheRow",
    "ProcessCapacityError",
    "ResourceAmounts",
    "ResourceLease",
    "ResourceLeases",
    "ResourceLeftOpen",
    "ResourceRefused",
    "ResourcesPort",
    "TaskResource",
    "active_task_resources",
    "apply_process_affinity",
    "bound_native_fold_threads",
    "bound_native_threads",
    "budget_cores",
    "bundled_openmp",
    "cache_bound",
    "cache_register",
    "carry_resource_lease",
    "check_task_resources",
    "cpu_width",
    "current_allowed_logical_processors",
    "current_resource_lease",
    "finish_task_resources",
    "inherited_posix_cpu_count",
    "initialize_script_numerical_threads",
    "logical_cpu_count",
    "native_thread_ceiling",
    "native_thread_settings",
    "native_thread_width",
    "native_worker_thread_settings",
    "numerical_thread_counts",
    "numerical_thread_limit",
    "numerical_thread_pools",
    "open_file_limit",
    "openmp_search_is_late",
    "parse_cpu_budget",
    "raise_open_file_limit",
    "read_cpu_budget",
    "register_task_resource",
    "safe_intra_op_threads",
    "task_has_parallel_policy",
    "task_parallel_width",
    "task_resource_lifetime",
    "task_resource_owner",
    "use_resource_lease",
    "worker_resource_lease",
    "worker_width",
    "workspace_cpu_ceiling",
    "write_cpu_budget",
]


def inherited_posix_cpu_count() -> int:
    """Count the scheduler's allowed processors where a POSIX affinity query is offered."""
    affinity = getattr(os, "sched_getaffinity", None)
    return len(affinity(0)) if affinity is not None else logical_cpu_count() or 1


def open_file_limit() -> dict[str, int | None] | None:
    """Read the process's effective file descriptor limits, where POSIX supplies them."""
    if sys.platform == "win32":
        return None
    import resource  # lazy: Windows has no POSIX resource module

    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    return {
        "soft": None if soft == resource.RLIM_INFINITY else soft,
        "hard": None if hard == resource.RLIM_INFINITY else hard,
    }


def _darwin_file_limit() -> int:
    """Read Darwin's kernel limit per process without starting another process."""
    import ctypes  # lazy: only Darwin needs the separate kernel cap

    query = ctypes.CDLL(None, use_errno=True).sysctlbyname
    query.argtypes = (
        ctypes.c_char_p,
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_size_t),
        ctypes.c_void_p,
        ctypes.c_size_t,
    )
    query.restype = ctypes.c_int
    limit = ctypes.c_int()
    size = ctypes.c_size_t(ctypes.sizeof(limit))
    if query(b"kern.maxfilesperproc", ctypes.byref(limit), ctypes.byref(size), None, 0):
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))
    return limit.value


def raise_open_file_limit() -> None:
    """Raise only this Host's soft limit, within its inherited hard limit and the OS cap."""
    if sys.platform == "win32":
        return
    import resource  # lazy: Windows has no POSIX resource module

    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    if soft in (hard, resource.RLIM_INFINITY):
        return
    try:
        target = hard
        if sys.platform == "darwin":
            maximum = _darwin_file_limit()
            target = maximum if hard == resource.RLIM_INFINITY else min(hard, maximum)
        if target == resource.RLIM_INFINITY or target > soft:
            resource.setrlimit(resource.RLIMIT_NOFILE, (target, hard))
    except (OSError, ValueError) as error:
        logging.getLogger(__name__).warning("Could not raise the Host's open-file limit: %s", error)


_CURRENT: ContextVar[ResourceLease | None] = ContextVar("task_resource_lease", default=None)
_TASK_RESOURCES: ContextVar[_TaskResources | None]
_LOG = logging.getLogger(__name__)


class ResourceLeftOpen(RuntimeError):
    """A Task left a resource open or reached across execution scopes."""

    failure_class = "host.resource_left_open"

    def __init__(self, message: str, *, resource: str | None = None) -> None:
        """`resource` names what was left open or reached, with no path: its kind, the file
        and line that opened it, and its Task, for an answer to name."""
        super().__init__(message)
        self.resource = resource


class _TaskResources:
    def __init__(
        self, lease: ResourceLease, strict: bool, parallel_width: Callable[[], int] | None
    ) -> None:
        self.lease = lease
        self.strict = strict
        self.parallel_width = parallel_width
        self.open: dict[TaskResource, None] = {}
        self.ended = False
        self.lock = Lock()


class TaskResource:
    """One open resource in its Task's teardown list."""

    def __init__(
        self,
        scope: _TaskResources,
        kind: str,
        close: Callable[[], None],
        opener: tuple[str, int],
        settle_on_success: Callable[[], None] | None,
        transfer_after_receipt: bool,
    ) -> None:
        """Bind the closer and report the place and Task that opened it."""
        self._scope = scope
        self._close: Callable[[], None] | None = close
        self._settle_on_success = settle_on_success
        self._transfer_after_receipt = transfer_after_receipt
        self._lock = RLock()
        self._kind = kind
        self._opener = opener

    @property
    def _detail(self) -> str:
        file, line = self._opener
        return f"{self._kind} at {file}:{line}, task {self._scope.lease.holder}"

    @property
    def named(self) -> str:
        """The resource as an answer names it: `_detail` with its opener's file name only."""
        file, line = self._opener
        return f"{self._kind} at {Path(file).name}:{line}, task {self._scope.lease.holder}"

    def check_owner(self) -> None:
        """Refuse use once the resource or its Task has finished."""
        if self._scope is not _TASK_RESOURCES.get() or self._scope.ended or self._close is None:
            raise ResourceLeftOpen(f"host.resource_left_open: {self._detail}", resource=self.named)

    def release(self) -> None:
        """Discharge the entry after its owner closes or returns the resource. It waits for no
        close in progress, whose own locks its caller may hold."""
        self._close = None
        self._settle_on_success = None
        with self._scope.lock:
            self._scope.open.pop(self, None)

    def close(self) -> None:
        """Close the resource once, including from the Task's teardown."""
        self._finish(succeeded=False)

    def _finish(self, *, succeeded: bool) -> None:
        with self._lock:
            if (close := self._close) is not None:
                ((self._settle_on_success if succeeded else None) or close)()
                self.release()


_TASK_RESOURCES = ContextVar("task_resources", default=None)


def active_task_resources() -> bool:
    """Whether the current execution has a Task's teardown list."""
    return _TASK_RESOURCES.get() is not None


def register_task_resource(
    kind: str,
    close: Callable[[], None],
    *,
    opener: tuple[str, int] | None = None,
    settle_on_success: Callable[[], None] | None = None,
    transfer_after_receipt: bool = False,
) -> TaskResource | None:
    """Enroll an open resource in the current Task if this call runs under its lease."""
    scope = _TASK_RESOURCES.get()
    if scope is None:
        return None
    if opener is None:
        caller = sys._getframe(1)
        opener = (caller.f_code.co_filename, caller.f_lineno)
    resource = TaskResource(scope, kind, close, opener, settle_on_success, transfer_after_receipt)
    with scope.lock:
        if not scope.ended:
            scope.open[resource] = None
            return resource
    resource.close()
    raise ResourceLeftOpen(f"host.resource_left_open: {resource._detail}", resource=resource.named)


def check_task_resources() -> None:
    """Prove disposable teardown before the receipt, retaining transfers until success."""
    _finish_task_resources(preparing=True, succeeded=False)


def finish_task_resources(*, succeeded: bool = False) -> None:
    """Finish remaining resources, returning declared borrows only after committed success."""
    _finish_task_resources(preparing=False, succeeded=succeeded)


def _finish_task_resources(*, preparing: bool, succeeded: bool) -> None:
    scope = _TASK_RESOURCES.get()
    if scope is None:
        return
    with scope.lock:
        scope.ended = True
        resources = tuple(reversed(scope.open))
    failures, named = [], []
    unproved = False
    for resource in resources:
        if preparing and resource._transfer_after_receipt:
            continue
        if resource._settle_on_success is None:
            failures.append(resource._detail)
            named.append(resource.named)
        try:
            resource._finish(succeeded=succeeded or preparing)
        except Exception as error:
            unproved = True
            failures.append(f"cleanup failed for {resource._detail}: {type(error).__name__}")
            if resource.named not in named:
                named.append(resource.named)
    if failures:
        detail = "host.resource_left_open: " + ", ".join(failures)
        if scope.strict or (preparing and unproved):
            raise ResourceLeftOpen(detail, resource=", ".join(named) or None)
        _LOG.warning("%s", detail)


@contextmanager
def task_resource_lifetime(
    *, strict: bool, parallel_width: Callable[[], int] | None = None
) -> Iterator[None]:
    """Carry a grant's resources and live parallel limit for a Task execution."""
    lease = current_resource_lease()
    token = _TASK_RESOURCES.set(
        _TaskResources(lease, strict, parallel_width) if lease is not None else None
    )
    try:
        yield
    finally:
        try:
            finish_task_resources()
        finally:
            _TASK_RESOURCES.reset(token)


def task_has_parallel_policy() -> bool:
    """Whether the Task admitted below-normal parallel workers."""
    scope = _TASK_RESOURCES.get()
    return scope is not None and scope.parallel_width is not None


def task_parallel_width(requested: int) -> int:
    """Read the Task's current parallel limit at an independent unit's admission."""
    scope = _TASK_RESOURCES.get()
    if requested > 1 and scope is not None and scope.parallel_width is not None:
        return max(1, min(requested, scope.parallel_width()))
    return requested


def current_resource_lease() -> ResourceLease | None:
    """Read the grant held by this Task, if any."""
    return _CURRENT.get()


def task_resource_owner() -> ResourceLease | None:
    """Keep the Task's original owner when its grant grows between work items."""
    scope = _TASK_RESOURCES.get()
    return current_resource_lease() if scope is None else scope.lease


def worker_width(requested: int | None = None) -> int:
    """Size the current operation's worker pool within the holder's grant.

    An operation's requested width also limits parallelism. A standalone caller
    keeps its explicit width or uses the machine's capacity when it supplies none.
    """
    lease = current_resource_lease()
    if lease is None:
        return max(1, requested or logical_cpu_count() or 1)
    available = lease.amounts.workers
    if available < 1:
        raise ResourceRefused("resources.capacity_exceeded:workers")
    return max(1, min(requested or available, available))


def cpu_width(requested: int | None = None) -> int:
    """Give a numerical or database engine the current CPU grant within configured limits."""
    lease = current_resource_lease()
    share = process_config().settings.cpu_cores
    available = lease.amounts.cpu if lease is not None else share or logical_cpu_count()
    if lease is not None and not available:
        raise ResourceRefused("resources.capacity_exceeded:cpu")
    ceiling = available or 1
    return max(1, min(requested or ceiling, share or ceiling, ceiling))


@contextmanager
def numerical_thread_limit(limits: int, *, preload_models: bool = True) -> Iterator[None]:
    """Hold the numerical libraries to a scoped limit within the active Task grant."""
    if current_resource_lease() is not None:
        limits = cpu_width(limits)
    with limit_numerical_threads(limits, preload_models=preload_models):
        yield


def bound_native_fold_threads(requested: int) -> None:
    """Set the admitted numerical width in a process dedicated to fold execution."""
    _declare_numerical_threads(
        cpu_width(requested),
        ("BLIS_NUM_THREADS", "NUMEXPR_NUM_THREADS"),
        "native-fold-thread-budget",
    )


def initialize_script_numerical_threads(*, preserve_inherited: bool) -> None:
    """Give a standalone numerical command its startup width before libraries load."""
    supplemental = (
        ("NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS")
        if preserve_inherited
        else ("NUMEXPR_NUM_THREADS",)
    )
    _declare_numerical_threads(
        SINGLE_THREAD_NUMERICAL_WIDTH,
        supplemental,
        "script-native-thread-budget",
        preserve_inherited=preserve_inherited,
    )


def native_thread_settings() -> dict[str, str | None]:
    """Read the operator's limits apart from the process's native defaults."""
    inherited = process_config().child_environment()
    return {name: inherited.get(name) for name in NATIVE_THREAD_VARIABLES}


_NATIVE_CEILING: list[int] = []


def native_thread_ceiling() -> int | None:
    """The thread ceiling this process's startup published (`bound_native_threads`); None when
    it published none. The operator's captured share (`process_config`) does not carry it."""
    return _NATIVE_CEILING[-1] if _NATIVE_CEILING else None


LATE_OPENMP: list[str] = []
"""The OpenMP folder this process published after it had started, so only its children have it."""


def openmp_search_is_late() -> bool:
    """Whether this process itself started without the OpenMP folder it published
    (`bound_native_threads`): what it starts loads LightGBM, and it cannot."""
    return bool(LATE_OPENMP)


def bound_native_threads(requested: int) -> None:
    """Publish thread ceilings, the Arrow pool and the OpenMP folder before native libraries load.

    macOS reads the folder as a process starts, so it reaches the processes this one starts."""
    ceiling = cpu_width(requested)
    _NATIVE_CEILING[:] = [ceiling]
    widths = {}
    for name, value in native_thread_settings().items():
        text = (value or "").strip()
        width = int(text) if text.isdecimal() else 0
        widths[name] = str(native_thread_width(name, min(ceiling, width or ceiling)))
    declare_native_startup(Change("native-thread-budget", widths))
    arrow_pool = process_config().child_environment().get("ARROW_DEFAULT_MEMORY_POOL") or "system"
    declare_native_startup(Change("native-memory-pool", {"ARROW_DEFAULT_MEMORY_POOL": arrow_pool}))
    search = openmp_search(process_config().child_environment().get(OPENMP_SEARCH))
    if search is not None:
        declare(Change("native-openmp-search", {OPENMP_SEARCH: search}), native=True)
        LATE_OPENMP[:] = [search]


def worker_resource_lease(threads: int | None) -> ResourceLease | None:
    """Carry the Task grant to a child, restricting each spread worker to its slice."""
    grant = current_resource_lease()
    if grant is None or threads is None:
        return grant
    return ResourceLease(grant.holder, grant.amounts._replace(cpu=cpu_width(threads), workers=1))


@contextmanager
def use_resource_lease(lease: ResourceLease | None) -> Iterator[None]:
    """Make the holder's already granted resources available in this execution context."""
    token = _CURRENT.set(lease)
    try:
        yield
    finally:
        _CURRENT.reset(token)


def carry_resource_lease[T](call: Callable[[], T]) -> Callable[[], T]:
    """Carry the same grant to the runner's worker thread."""
    lease = current_resource_lease()
    resources = _TASK_RESOURCES.get()

    def run() -> T:
        token = _TASK_RESOURCES.set(resources)
        try:
            with use_resource_lease(lease):
                return call()
        finally:
            _TASK_RESOURCES.reset(token)

    return run


class ResourceRefused(RuntimeError):
    """A resource request that cannot be admitted from the available budget."""


class ResourceLeases:
    """Track available resources and active grants in one in-memory owner."""

    def __init__(self, budget: ResourceAmounts) -> None:
        """Start with a budget resolved by policy at the Host boundary."""
        _validate(budget)
        self._budget = self._available = budget
        self._leases: dict[str | UUID, ResourceLease] = {}
        self._lock = Lock()

    @property
    def capacity(self) -> ResourceAmounts:
        """The policy ceiling currently in force, including resources already held."""
        with self._lock:
            return self._budget

    @property
    def available(self) -> ResourceAmounts:
        """Report the quantities currently available to the next grant."""
        with self._lock:
            return self._available

    def configure(self, budget: ResourceAmounts) -> None:
        """Apply a policy update while preserving the quantities existing holders own."""
        _validate(budget)
        with self._lock:
            self._available = ResourceAmounts(
                *(
                    available + limit - previous
                    for available, limit, previous in zip(
                        self._available, budget, self._budget, strict=True
                    )
                )
            )
            self._budget = budget

    def __len__(self) -> int:
        """Count the active grants without visiting them."""
        with self._lock:
            return len(self._leases)

    def holders(self) -> tuple[str | UUID, ...]:
        """Report the holders in admission order for the Host's status read."""
        with self._lock:
            return tuple(self._leases)

    def widest_cpu(self) -> int | None:
        """Report the CPU width the process's shared reader engines can use."""
        with self._lock:
            return max((lease.amounts.cpu for lease in self._leases.values()), default=None)

    def held(self, holder: str | UUID) -> ResourceLease | None:
        """Read the holder's current grant under the same lock that debits it."""
        with self._lock:
            return self._leases.get(holder)

    def grant(self, holder: str | UUID, request: ResourceAmounts) -> ResourceLease:
        """Debit all seven quantities atomically without consulting existing grants."""
        _validate(request)
        with self._lock:
            if holder in self._leases:
                raise ResourceRefused("resources.holder_already_leased")
            remaining = ResourceAmounts(
                *(left - taken for left, taken in zip(self._available, request, strict=True))
            )
            for name, left in zip(ResourceAmounts._fields, remaining, strict=True):
                if left < 0:
                    raise ResourceRefused(f"resources.capacity_exceeded:{name}")
            lease = ResourceLease(holder, request)
            self._leases[holder] = lease
            self._available = remaining
            return lease

    def widen(self, lease: ResourceLease, request: ResourceAmounts) -> ResourceLease:
        """Replace the current grant at a work boundary without changing issued grants."""
        _validate(request)
        with self._lock:
            if self._leases.get(lease.holder) is not lease:
                raise ResourceRefused("resources.holder_lease_changed")
            if any(wanted < prior for wanted, prior in zip(request, lease.amounts, strict=True)):
                raise ResourceRefused("resources.widen_reduces_grant")
            remaining = ResourceAmounts(
                *(
                    free + prior - wanted
                    for free, prior, wanted in zip(
                        self._available, lease.amounts, request, strict=True
                    )
                )
            )
            for name, left in zip(ResourceAmounts._fields, remaining, strict=True):
                if left < 0:
                    raise ResourceRefused(f"resources.capacity_exceeded:{name}")
            replacement = ResourceLease(lease.holder, request)
            self._leases[lease.holder] = replacement
            self._available = remaining
        if _CURRENT.get() is lease:
            _CURRENT.set(replacement)
        return replacement

    def resume(self, released: ResourceLease, request: ResourceAmounts) -> ResourceLease:
        """Grant a holder that gave its lease back at a work boundary again, and make the new
        grant its context's current lease, as `widen` does."""
        resumed = self.grant(released.holder, request)
        if _CURRENT.get() is released:
            _CURRENT.set(resumed)
        return resumed

    def release(self, lease: ResourceLease) -> None:
        """Credit only the current grant; repeated or stale releases are harmless."""
        with self._lock:
            if self._leases.get(lease.holder) is lease:
                self._available = ResourceAmounts(
                    *(
                        left + taken
                        for left, taken in zip(self._available, lease.amounts, strict=True)
                    )
                )
                del self._leases[lease.holder]

    def process_exited(self, lease: ResourceLease) -> None:
        """Use the Host's observed exit as the release event for a process grant."""
        self.release(lease)


def _validate(amounts: ResourceAmounts) -> None:
    for name, value in zip(ResourceAmounts._fields, amounts, strict=True):
        if type(value) is not int or value < 0:
            raise ValueError(f"resources.invalid_quantity:{name}")
