"""Workspace CPU setting, grant policy and inherited process affinity."""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from pathlib import Path
from threading import Lock
from typing import Any, Literal, Protocol

from alphalattice.kernel.config import Change, declare
from alphalattice.kernel.config import current as process_config
from alphalattice.kernel.files import read_replaced, replace_with_retry

EXECUTION_DIRECTORY = "execution"
CPU_BUDGET_FILE = "cpu-budget.json"
MAXIMUM_CPU_BUDGET = 1024
NATIVE_THREAD_VARIABLES = ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS")
BLAS_THREAD_CAP = 8
"""The most threads a BLAS pool runs. Each OpenBLAS thread commits its own buffer, about 31 MB
for each copy loaded (NumPy's and SciPy's), whether or not it touches it, and a memory budget
counts commit; the product's BLAS work (Ridge's gram and eigh) is no faster past eight threads.
OpenMP, LightGBM's and scikit-learn's pool, keeps the full width."""
BLAS_THREAD_VARIABLES = frozenset({"OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "BLIS_NUM_THREADS"})
_BUDGET_LOCK = Lock()


def logical_cpu_count() -> int | None:
    """Read a machine fact for the policy resolver and diagnostic surfaces."""
    return os.cpu_count()


def native_thread_width(name: str, width: int) -> int:
    """The width a numerical library's variable publishes: a BLAS pool's is capped."""
    return min(width, BLAS_THREAD_CAP) if name in BLAS_THREAD_VARIABLES else width


def native_worker_thread_settings(width: int) -> dict[str, str]:
    """Publish an admitted width for the numerical libraries in a child environment."""
    return {name: str(native_thread_width(name, width)) for name in NATIVE_THREAD_VARIABLES}


def _declare_numerical_threads(
    width: int,
    supplemental: tuple[str, ...],
    kind: str,
    *,
    preserve_inherited: bool = False,
) -> None:
    settings = native_worker_thread_settings(width)
    settings.update({name: str(native_thread_width(name, width)) for name in supplemental})
    if preserve_inherited:
        inherited = process_config().child_environment()
        settings = {name: value for name, value in settings.items() if name not in inherited}
    if settings:
        declare(Change(kind, settings), native=True)


class _Budget(Protocol):
    @property
    def cpu_budget(self) -> Literal["auto"] | int: ...


class _MachineLoad(Protocol):
    @property
    def processors(self) -> int: ...

    @property
    def busy_processors(self) -> float | None: ...

    @property
    def preparations_running(self) -> int: ...


def read_cpu_budget[T](
    execution_root: Path, default: Callable[[], T], decode: Callable[[bytes], T]
) -> T:
    """Read the stored setting or its declared default, preserving its caller's typed schema."""
    path = execution_root / CPU_BUDGET_FILE
    if not path.is_file():
        return default()
    try:
        return decode(read_replaced(path).encode("utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError("execution.cpu_budget_unreadable") from error


def write_cpu_budget(execution_root: Path, encoded: str) -> None:
    """Replace a validated workspace budget atomically under the owner lock."""
    with _BUDGET_LOCK:
        execution_root.mkdir(parents=True, exist_ok=True)
        path = execution_root / CPU_BUDGET_FILE
        staged = path.with_name(path.name + ".partial")
        staged.write_text(encoded, encoding="utf-8")
        replace_with_retry(staged, path)


AUTO_FOREGROUND_PROCESSORS_PER_CORE = 8
AUTO_FOREGROUND_UNREAD_LOAD_HEADROOM = 2
AUTO_FOREGROUND_MAXIMUM_SHARE = 0.75


def safe_intra_op_threads(cpu_count: int | None = None) -> int:
    """The desktop-safe threads of one unit when no CPU budget says otherwise: the processors,
    up to four (`logical_cpu_count()` when `cpu_count` is None)."""
    detected = logical_cpu_count() if cpu_count is None else cpu_count
    return max(1, min(4, detected or 1))


def parse_cpu_budget(value: object) -> Literal["auto"] | int:
    """`auto` or a whole number of cores from 1; anything else refused by name."""
    if value == "auto":
        return "auto"
    if isinstance(value, str) and value.isdigit():
        value = int(value)
    if type(value) is not int or not 1 <= value <= MAXIMUM_CPU_BUDGET:
        raise ValueError("execution.cpu_budget_invalid")
    return value


def budget_cores(
    budget: _Budget,
    machine: _MachineLoad,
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


class ProcessCapacityError(RuntimeError):
    """Operational refusal: a declared capacity bound could not be enforced."""

    failure_class = "OPERATIONAL_FAILURE"

    def __init__(self, code: str) -> None:
        """Retain the operational refusal code for callers and exception text.

        Args:
            code: Machine-readable process capacity or enforcement failure code.
        """
        self.code = code
        super().__init__(code)


def _windows_kernel32() -> Any:
    import ctypes  # lazy: only the Windows affinity path

    loader: Any = getattr(ctypes, "WinDLL", None)
    if loader is None:
        raise ProcessCapacityError("process_capacity.logical_processor_bound_unenforceable")
    return loader("kernel32", use_last_error=True)


def _windows_process_mask() -> int:
    """Read the affinity mask this process is currently allowed, without changing it."""
    import ctypes  # lazy: only the Windows affinity path

    kernel32 = _windows_kernel32()
    get_current_process = kernel32.GetCurrentProcess
    get_current_process.restype = ctypes.c_void_p
    process_mask = ctypes.c_size_t(0)
    system_mask = ctypes.c_size_t(0)
    get_mask = kernel32.GetProcessAffinityMask
    get_mask.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_size_t),
        ctypes.POINTER(ctypes.c_size_t),
    ]
    get_mask.restype = ctypes.c_bool
    if not get_mask(get_current_process(), ctypes.byref(process_mask), ctypes.byref(system_mask)):
        raise ProcessCapacityError("process_capacity.logical_processor_bound_unenforceable")
    return int(process_mask.value)


def current_allowed_logical_processors() -> tuple[int, ...]:
    """The processors this process may already run on, read from the OS.

    A container, a job object or an operator may already have narrowed this
    process before it started. That narrowing is authority from outside and must
    never be widened by a bound that only knows about ``logical_cpu_count()``.
    """
    if os.name == "nt":
        mask = _windows_process_mask()
        detected = logical_cpu_count() or 1
        return tuple(index for index in range(detected) if mask & (1 << index))
    getter = getattr(os, "sched_getaffinity", None)
    if callable(getter):
        return tuple(sorted(getter(0)))
    if sys.platform == "darwin":
        # macOS has no processor affinity that could have narrowed this process: all are its.
        return tuple(range(logical_cpu_count() or 1))
    raise ProcessCapacityError("process_capacity.logical_processor_bound_unenforceable")


def workspace_cpu_ceiling(budget: Literal["auto"] | int) -> int:
    """Hold the workspace setting within the process's inherited allowance."""
    allowed = len(current_allowed_logical_processors()) or 1
    return allowed if budget == "auto" else min(allowed, budget)


def _windows_affinity(mask: int) -> int:
    """Set and read back this process's affinity mask, returning what took effect."""
    import ctypes  # lazy: only the Windows affinity path

    kernel32 = _windows_kernel32()
    get_current_process = kernel32.GetCurrentProcess
    get_current_process.restype = ctypes.c_void_p
    set_mask = kernel32.SetProcessAffinityMask
    set_mask.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
    set_mask.restype = ctypes.c_bool
    if not set_mask(get_current_process(), ctypes.c_size_t(mask)):
        raise ProcessCapacityError("process_capacity.logical_processor_bound_unenforceable")
    return _windows_process_mask()


def apply_process_affinity(
    limit: int | None = None, *, library_thread_limit: int | None = None
) -> dict[str, object]:
    """Hold this process to at most ``limit`` logical processors, or refuse.

    Record the machine's size, this process's existing allowance, the configured
    limit, and the bound read back from the operating system.

    ``limit`` can lower the processor allowance inherited from a container, a
    job object or an operator.

    Process affinity is the mechanism because it is the only one that reaches
    everything. ``OMP_NUM_THREADS`` and its siblings bind the linear-algebra
    libraries and do not touch DuckDB, which sizes its own pool from the core
    count; a database opened deep inside a workspace runtime is not reachable
    from a runner in any case. Threads created by this process inherit its
    affinity mask on both supported platforms, so a pool of any size is still
    scheduled onto the admitted processors.

    The environment variables are set as well, so the libraries that do read them
    stop oversubscribing inside the allowance rather than merely being throttled
    by it.
    """
    detected = logical_cpu_count() or 1
    allowed = current_allowed_logical_processors()
    if not allowed:
        raise ProcessCapacityError("process_capacity.logical_processor_bound_unenforceable")

    ceiling = len(allowed)
    configured = ceiling if limit is None else int(limit)
    if configured < 1 or configured > ceiling:
        raise ProcessCapacityError("process_capacity.logical_processor_budget_invalid")

    # A subset of what is already permitted, chosen from that set rather than
    # from ``range(configured)``: on a process pinned to processors 8..15,
    # ``range(4)`` would name processors it may not use at all.
    requested = tuple(allowed[:configured])
    if os.name == "nt":
        applied_mask = _windows_affinity(sum(1 << index for index in requested))
        applied = tuple(index for index in range(detected) if applied_mask & (1 << index))
    else:
        setter = getattr(os, "sched_setaffinity", None)
        if not callable(setter):
            raise ProcessCapacityError("process_capacity.logical_processor_bound_unenforceable")
        setter(0, set(requested))
        applied = current_allowed_logical_processors()
    if len(applied) != configured or not set(applied).issubset(allowed):
        # Requested and ignored, silently clamped, or somehow widened. Refuse
        # rather than continue under a ceiling that is not in force.
        raise ProcessCapacityError("process_capacity.logical_processor_bound_unenforceable")

    library_threads = configured if library_thread_limit is None else int(library_thread_limit)
    if library_threads < 1 or library_threads > configured:
        raise ProcessCapacityError("process_capacity.library_thread_budget_invalid")
    _declare_numerical_threads(
        library_threads,
        ("NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"),
        "process-capacity",
    )

    return {
        "kind": "ProcessCapacityBound",
        "logical_processors_detected": detected,
        "logical_processors_already_allowed": len(allowed),
        "effective_ceiling": ceiling,
        "configured_logical_processors": configured,
        "configured_share_of_machine": round(configured / detected, 4),
        "applied_logical_processors": list(applied),
        "enforcement": "PROCESS_AFFINITY",
        "library_thread_env": library_threads,
    }
