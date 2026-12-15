"""Cross-platform process resources shared by deterministic workspace runs.

The CPU owner supplies the process's inherited allowance. This module measures
load and private bytes and records the resulting capacity observations.

Nothing here is scientific evidence. A scheduling limit changes how long a run
takes and never what it computes, so none of it may enter a Formula, a catalog or
a Panel identity.
"""

from __future__ import annotations

import ctypes
import os
import sys
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, Self

import psutil
from pydantic import BaseModel, ConfigDict, Field, model_validator

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.domain_contracts.waits import pause
from alphalattice.kernel.clock import wall_time
from alphalattice.kernel.execution import TIMERS, Timers
from alphalattice.kernel.identity import BLAKE3_PATTERN
from alphalattice.kernel.resources import (
    ProcessCapacityError,
    current_allowed_logical_processors,
    logical_cpu_count,
)
from alphalattice.kernel.telemetry import private_bytes

_metric_lock = threading.RLock()
_metric_reader: Any = None
_metric_pid = 0


def _after_fork() -> None:
    """Do not inherit a locked reader when a POSIX worker starts by fork."""
    global _metric_lock
    _metric_lock = threading.RLock()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_after_fork)


def _current_process_cpu() -> float:
    """Collect the standard process CPU time from the local SDK reader."""
    global _metric_pid, _metric_reader
    with _metric_lock:
        if _metric_pid != os.getpid():
            from opentelemetry.instrumentation.system_metrics import (  # lazy: first sample
                SystemMetricsInstrumentor,
            )
            from opentelemetry.sdk.metrics import MeterProvider  # lazy: first sample
            from opentelemetry.sdk.metrics.export import InMemoryMetricReader  # lazy: first sample

            # The standard instrumentor is a singleton; this owner must not reset another's.
            own_type = type(
                "_ProcessMetricsInstrumentor", (SystemMetricsInstrumentor,), {"_instance": None}
            )
            instrumentor = own_type(
                config={
                    "process.cpu.time": ["user", "system"],
                    "process.thread.count": None,
                }
            )
            reader = InMemoryMetricReader()
            provider = MeterProvider(metric_readers=[reader], shutdown_on_exit=False)
            instrumentor.instrument(meter_provider=provider, raise_exception_on_conflict=True)
            _metric_reader, _metric_pid = reader, os.getpid()
        data = _metric_reader.get_metrics_data()
        values: dict[str, list[float]] = {}
        if data is not None:
            for resource in data.resource_metrics:
                for scope in resource.scope_metrics:
                    for metric in scope.metrics:
                        values[metric.name] = [
                            float(point.value) for point in metric.data.data_points
                        ]
        cpu = values.get("process.cpu.time", [])
        if len(cpu) != 2:
            raise RuntimeError("process_metrics.cpu_unavailable")
        return sum(cpu)


@dataclass(frozen=True, slots=True)
class ProcessResourceUsage:
    """Capacity evidence normalized to a percentage of the whole machine. Its memory fields are
    the one meter's private bytes (kernel.execution.meter), whatever their recorded names say."""

    wall_seconds: float
    average_machine_cpu_percent: float
    peak_machine_cpu_percent: float
    peak_rss_bytes: int
    process_tree_peak_rss_bytes: int = 0
    process_tree_peak_live_descendant_count: int = 0
    sample_interval_seconds: float = 0.25
    measurement_scope: Literal["PARENT_PROCESS_ONLY", "PARENT_AND_LIVE_DESCENDANTS"] = (
        "PARENT_PROCESS_ONLY"
    )
    instrumentation_limitation: str | None = None


@dataclass(frozen=True, slots=True)
class _ProcessTreeSample:
    """One simultaneous observation of the parent and presently live children."""

    cpu_seconds_by_pid: dict[int, float]
    private_bytes_by_pid: dict[int, int]
    instrumentation_limitation: str | None = None


def _descendants(root_pid: int, children: dict[int, list[int]]) -> tuple[int, ...]:
    """The root and every process under it, each once: a parent id the system reused, or PID 0
    as its own parent, makes a cycle that would otherwise never end."""
    pending, seen = [root_pid], {root_pid}
    result: list[int] = []
    while pending:
        current = pending.pop()
        result.append(current)
        fresh = [child for child in children.get(current, ()) if child not in seen]
        seen.update(fresh)
        pending.extend(fresh)
    return tuple(result)


def _windows_descendant_process_ids(root_pid: int) -> tuple[tuple[int, ...], str | None]:
    """Return the live descendant graph with ToolHelp, without a new dependency."""
    loader: Any = getattr(ctypes, "WinDLL", None)
    if loader is None:
        return (root_pid,), "PROCESS_TREE_ENUMERATION_UNAVAILABLE"

    class _ProcessEntry(ctypes.Structure):
        _fields_ = [
            ("dwSize", ctypes.c_ulong),
            ("cntUsage", ctypes.c_ulong),
            ("th32ProcessID", ctypes.c_ulong),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", ctypes.c_ulong),
            ("cntThreads", ctypes.c_ulong),
            ("th32ParentProcessID", ctypes.c_ulong),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", ctypes.c_ulong),
            ("szExeFile", ctypes.c_wchar * 260),
        ]

    kernel32 = loader("kernel32", use_last_error=True)
    snapshot = kernel32.CreateToolhelp32Snapshot(0x00000002, 0)
    invalid_handle = ctypes.c_void_p(-1).value
    if snapshot == invalid_handle:
        return (root_pid,), "PROCESS_TREE_ENUMERATION_UNAVAILABLE"
    try:
        first = kernel32.Process32FirstW
        next_entry = kernel32.Process32NextW
        first.argtypes = [ctypes.c_void_p, ctypes.POINTER(_ProcessEntry)]
        next_entry.argtypes = [ctypes.c_void_p, ctypes.POINTER(_ProcessEntry)]
        first.restype = next_entry.restype = ctypes.c_bool
        children: dict[int, list[int]] = {}
        entry = _ProcessEntry()
        entry.dwSize = ctypes.sizeof(entry)
        found = first(snapshot, ctypes.byref(entry))
        if not found:
            return (root_pid,), "PROCESS_TREE_ENUMERATION_UNAVAILABLE"
        while found:
            children.setdefault(int(entry.th32ParentProcessID), []).append(int(entry.th32ProcessID))
            entry = _ProcessEntry()
            entry.dwSize = ctypes.sizeof(entry)
            found = next_entry(snapshot, ctypes.byref(entry))
        return _descendants(root_pid, children), None
    finally:
        kernel32.CloseHandle(snapshot)


def _linux_descendant_process_ids(root_pid: int) -> tuple[tuple[int, ...], str | None]:
    """Read the Linux process parent graph from procfs when it is available."""
    parents: dict[int, list[int]] = {}
    try:
        for path in Path("/proc").iterdir():
            if not path.name.isdigit():
                continue
            try:
                payload = (path / "stat").read_text(encoding="ascii")
            except FileNotFoundError:
                try:
                    os.kill(int(path.name), 0)
                except ProcessLookupError:
                    continue
                raise
            tail = payload.rsplit(")", 1)[1].split()
            parents.setdefault(int(tail[1]), []).append(int(path.name))
    except (OSError, ValueError, IndexError):
        return (root_pid,), "PROCESS_TREE_ENUMERATION_UNAVAILABLE"
    return _descendants(root_pid, parents), None


class _ProcessExited(Exception):
    """A descendant that exited between the tree's enumeration and its read: gone, not
    unreadable, so its absence is no limitation of the measurement."""


_ERROR_INVALID_PARAMETER = 87
"""Windows' answer to opening a process id that no longer names a process."""


def _process_tree_ids(root_pid: int) -> tuple[tuple[int, ...], str | None]:
    if os.name == "nt":
        return _windows_descendant_process_ids(root_pid)
    if Path("/proc").is_dir():
        return _linux_descendant_process_ids(root_pid)
    return (root_pid,), "PROCESS_TREE_ENUMERATION_UNAVAILABLE"


def _windows_process_cpu(process_id: int) -> float | None:
    """Read one process's CPU seconds, skipping an exited child."""
    loader: Any = getattr(ctypes, "WinDLL", None)
    if loader is None:
        return None

    class _FileTime(ctypes.Structure):
        _fields_ = [("dwLowDateTime", ctypes.c_ulong), ("dwHighDateTime", ctypes.c_ulong)]

    kernel32 = loader("kernel32", use_last_error=True)
    handle = kernel32.OpenProcess(0x0400 | 0x0010, False, process_id)
    if not handle:
        if sys.platform == "win32" and ctypes.get_last_error() == _ERROR_INVALID_PARAMETER:
            raise _ProcessExited
        return None
    try:
        creation = _FileTime()
        exited = _FileTime()
        kernel = _FileTime()
        user = _FileTime()
        get_times = kernel32.GetProcessTimes
        get_times.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(_FileTime),
            ctypes.POINTER(_FileTime),
            ctypes.POINTER(_FileTime),
            ctypes.POINTER(_FileTime),
        ]
        get_times.restype = ctypes.c_bool
        if not get_times(
            handle,
            ctypes.byref(creation),
            ctypes.byref(exited),
            ctypes.byref(kernel),
            ctypes.byref(user),
        ):
            return None
        kernel_ticks = (int(kernel.dwHighDateTime) << 32) | int(kernel.dwLowDateTime)
        user_ticks = (int(user.dwHighDateTime) << 32) | int(user.dwLowDateTime)
        return (kernel_ticks + user_ticks) / 10_000_000.0
    finally:
        kernel32.CloseHandle(handle)


def _linux_process_cpu(process_id: int) -> float | None:
    try:
        stat = Path(f"/proc/{process_id}/stat").read_text(encoding="ascii").rsplit(")", 1)[1]
        values = stat.split()
        ticks = int(values[11]) + int(values[12])
        sysconf = getattr(os, "sysconf", None)
        if not callable(sysconf):
            return None
        return ticks / float(sysconf("SC_CLK_TCK"))
    except (FileNotFoundError, ProcessLookupError) as gone:
        raise _ProcessExited from gone
    except (OSError, ValueError, IndexError, AttributeError):
        return None


def _process_tree_sample(root_pid: int, *, include_descendants: bool) -> _ProcessTreeSample:
    process_ids, limitation = (
        _process_tree_ids(root_pid) if include_descendants else ((root_pid,), None)
    )
    cpu_seconds: dict[int, float] = {}
    held_bytes: dict[int, int] = {}
    unreadable = False
    for process_id in process_ids:
        cpu: float | None
        try:
            if process_id == root_pid:
                cpu = _current_process_cpu()
            elif os.name == "nt":
                cpu = _windows_process_cpu(process_id)
            elif Path("/proc").is_dir():
                cpu = _linux_process_cpu(process_id)
            else:
                cpu = None
        except _ProcessExited:
            continue
        held = private_bytes(None if process_id == root_pid else process_id)
        if cpu is None or held is None:
            unreadable = True
            continue
        cpu_seconds[process_id], held_bytes[process_id] = cpu, held
    if unreadable and limitation is None:
        limitation = "PROCESS_TREE_DESCENDANT_ACCESS_PARTIAL"
    return _ProcessTreeSample(cpu_seconds, held_bytes, limitation)


class ProcessResourceMonitor:
    """Sample a parent or its live process tree at shared sample instants."""

    def __init__(
        self,
        *,
        sample_interval_seconds: float = 0.25,
        include_live_descendants: bool = False,
    ) -> None:
        """Configure sampled parent or live-descendant operational resource measurements.

        Args:
            sample_interval_seconds: Positive interval between shared process-tree samples.
            include_live_descendants: Whether to sample presently live descendants with the parent.

        Raises:
            ValueError: The sample interval is not positive.
        """
        if sample_interval_seconds <= 0.0:
            raise ValueError("process_metrics.sample_interval_invalid")
        self._sample_interval_seconds = sample_interval_seconds
        self._include_live_descendants = include_live_descendants
        self._root_pid = os.getpid()
        self._logical_cpu_count = max(1, logical_cpu_count() or 1)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._start_wall = 0.0
        self._last_wall = 0.0
        self._cpu_seconds_by_pid: dict[int, float] = {}
        self._total_cpu_seconds = 0.0
        self._peak_machine_cpu_percent = 0.0
        self._peak_rss_bytes = 0
        self._process_tree_peak_rss_bytes = 0
        self._process_tree_peak_live_descendant_count = 0
        self._instrumentation_limitation: str | None = None
        self._sample_error: Exception | None = None
        self._usage: ProcessResourceUsage | None = None

    def start(self) -> None:
        """Take an initial sample and start the background operational sampler.

        Raises:
            RuntimeError: This monitor has already been started.
        """
        if self._thread is not None:
            raise RuntimeError("process_metrics.monitor_already_started")
        self._start_wall = self._last_wall = time.perf_counter()
        # The tree holds its root, so its peak starts at the root's first reading too.
        self._peak_rss_bytes = self._process_tree_peak_rss_bytes = private_bytes() or 0
        self._sample(initial=True)
        self._thread = threading.Thread(
            target=self._sample_until_stopped,
            name="alphalattice-process-resource-monitor",
            daemon=True,
        )
        self._thread.start()

    def _sample_until_stopped(self) -> None:
        while not self._stop.wait(self._sample_interval_seconds):
            try:
                self._sample()
            except Exception as error:
                self._sample_error = error
                return

    def _sample(self, *, initial: bool = False) -> None:
        wall = time.perf_counter()
        sample = _process_tree_sample(
            self._root_pid,
            include_descendants=self._include_live_descendants,
        )
        elapsed = wall - self._last_wall
        if sample.instrumentation_limitation is not None:
            self._instrumentation_limitation = sample.instrumentation_limitation
        cpu_delta = 0.0
        for process_id, cpu_seconds in sample.cpu_seconds_by_pid.items():
            previous = self._cpu_seconds_by_pid.get(process_id)
            if previous is not None:
                cpu_delta += max(0.0, cpu_seconds - previous)
            self._cpu_seconds_by_pid[process_id] = cpu_seconds
        if not initial:
            self._total_cpu_seconds += cpu_delta
        if elapsed > 0.0 and not initial:
            usage = cpu_delta / elapsed / self._logical_cpu_count * 100.0
            self._peak_machine_cpu_percent = max(
                self._peak_machine_cpu_percent,
                max(0.0, usage),
            )
        self._peak_rss_bytes = max(
            self._peak_rss_bytes, sample.private_bytes_by_pid.get(self._root_pid, 0)
        )
        self._process_tree_peak_rss_bytes = max(
            self._process_tree_peak_rss_bytes,
            sum(sample.private_bytes_by_pid.values()),
        )
        self._process_tree_peak_live_descendant_count = max(
            self._process_tree_peak_live_descendant_count,
            max(0, len(sample.private_bytes_by_pid) - 1),
        )
        self._last_wall = wall

    def finish(self) -> ProcessResourceUsage:
        """Stop sampling and return the cached operational usage receipt.

        CPU percentages are normalized by the detected logical processor count. Live-tree
        private bytes are a sum at shared sample instants, not a sum of per-child historical peaks.
        Short-lived descendants between samples may not be observed. Parent-only mode
        leaves tree-specific fields at zero and identifies its measurement scope.

        Returns:
            The sampled usage receipt; subsequent calls return the same receipt.

        Raises:
            RuntimeError: Sampling has not been started.
        """
        if self._usage is not None:
            return self._usage
        if self._thread is None:
            raise RuntimeError("process_metrics.monitor_not_started")
        self._stop.set()
        self._thread.join()
        self._sample()
        if self._sample_error is not None:
            raise self._sample_error
        wall_seconds = max(0.0, self._last_wall - self._start_wall)
        average = (
            self._total_cpu_seconds / wall_seconds / self._logical_cpu_count * 100.0
            if wall_seconds > 0.0
            else 0.0
        )
        self._usage = ProcessResourceUsage(
            wall_seconds=wall_seconds,
            average_machine_cpu_percent=max(0.0, average),
            peak_machine_cpu_percent=self._peak_machine_cpu_percent,
            peak_rss_bytes=self._peak_rss_bytes,
            process_tree_peak_rss_bytes=(
                self._process_tree_peak_rss_bytes if self._include_live_descendants else 0
            ),
            process_tree_peak_live_descendant_count=(
                self._process_tree_peak_live_descendant_count
                if self._include_live_descendants
                else 0
            ),
            sample_interval_seconds=self._sample_interval_seconds,
            measurement_scope=(
                "PARENT_AND_LIVE_DESCENDANTS"
                if self._include_live_descendants
                else "PARENT_PROCESS_ONLY"
            ),
            instrumentation_limitation=(
                self._instrumentation_limitation if self._include_live_descendants else None
            ),
        )
        return self._usage


class _CapacityContract(BaseModel):  # type: ignore[misc]
    model_config = ConfigDict(extra="forbid", frozen=True)


class RuntimeCapacityRequest(_CapacityContract):
    """Declare memory reservation and processor headroom for operational admission.

    Attributes:
        maximum_memory_gib: Optional positive absolute memory reservation; live admission may refuse
            it.
        maximum_memory_fraction: Fractional memory ceiling used when no absolute reservation is
            supplied.
        reserved_logical_processors: Positive processor headroom kept outside the workload.
        maximum_kept_workers: The most kept workers a Task's spread work starts, however many
            cores its budget holds: each is a process the person sees for as long as it is kept.
    """

    maximum_memory_gib: float | None = Field(default=None, gt=0.0)
    maximum_memory_fraction: float = Field(default=0.60, gt=0.0, le=0.90)
    reserved_logical_processors: int = Field(default=1, ge=1)
    maximum_kept_workers: int = Field(default=8, ge=1)


class RuntimeParallelismRequest(_CapacityContract):
    """Declare supported fold, database and numerical-library concurrency.

    AUTO lets the owner resolve fold and DuckDB counts under machine and profile
    bounds. Installed LightGBM and BLAS policies remain single-threaded; the request
    does not authorize an unverified model-thread override.

    Attributes:
        fold_workers: AUTO or a positive requested fold worker limit.
        lightgbm_threads_per_fit: Installed fixed single-thread model policy.
        duckdb_threads: AUTO or a positive requested DuckDB thread limit.
        blas_threads: Fixed single-thread BLAS policy.
    """

    fold_workers: Literal["AUTO"] | int = "AUTO"
    # The only deterministic model-thread evidence installed for this adapter
    # is its fixed single-thread recipe.  Do not present an override as active
    # until a bounded parity receipt installs another count.
    lightgbm_threads_per_fit: Literal[1] = 1
    duckdb_threads: Literal["AUTO"] | int = "AUTO"
    blas_threads: Literal[1] = 1

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_positive_overrides(self) -> Self:
        """Reject nonpositive integer concurrency overrides.

        Returns:
            This validated request.

        Raises:
            ProcessCapacityError: A declared integer override is below one.
        """
        if any(
            isinstance(value, int) and value < 1
            for value in (
                self.fold_workers,
                self.lightgbm_threads_per_fit,
                self.duckdb_threads,
            )
        ):
            raise ProcessCapacityError("process_capacity.parallelism_override_invalid")
        return self


class ResearchRuntimeRequest(_CapacityContract):
    """Compose a runtime profile, capacity reservation and concurrency request.

    Attributes:
        profile: Explicit operating profile or AUTO resolution policy.
        capacity: Memory reservation and processor headroom.
        parallelism: Supported fold/database/numerical-library concurrency.
    """

    profile: Literal["AUTO", "LOW_MEMORY", "BALANCED", "THROUGHPUT"] = "AUTO"
    capacity: RuntimeCapacityRequest = Field(default_factory=RuntimeCapacityRequest)
    parallelism: RuntimeParallelismRequest = Field(default_factory=RuntimeParallelismRequest)


RuntimeWorkload = Literal[
    "METADATA_PREFLIGHT",
    "ALPHA_FOLDS",
    "SCORE_FILTER_NUMERICAL",
    "PORTFOLIO_NUMERICAL",
]


class RuntimeMachineCapacity(_CapacityContract):
    """Carry a live machine snapshot used to admit a sealed execution policy.

    Attributes:
        detected_logical_processors: Positive logical processor count detected on the machine.
        allowed_logical_processor_ids: Nonempty distinct IDs permitted by current process affinity.
        total_memory_bytes: Positive observed physical RAM capacity.
        available_memory_bytes: Positive observed available RAM, no larger than total RAM.
    """

    detected_logical_processors: int = Field(ge=1)
    allowed_logical_processor_ids: tuple[int, ...] = Field(min_length=1)
    total_memory_bytes: int = Field(ge=1)
    available_memory_bytes: int = Field(ge=1)

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_capacity(self) -> Self:
        """Require distinct allowed processors and bounded available memory.

        Returns:
            This validated machine snapshot.

        Raises:
            ProcessCapacityError: Processor IDs repeat or available memory exceeds total RAM.
        """
        if (
            len(set(self.allowed_logical_processor_ids)) != len(self.allowed_logical_processor_ids)
            or self.available_memory_bytes > self.total_memory_bytes
        ):
            raise ProcessCapacityError("process_capacity.machine_snapshot_invalid")
        return self


class ResolvedRuntimeCapacityPlan(_CapacityContract):
    """Seal workload admission and execution limits separately from live RAM telemetry.

    The plan hash excludes total and available RAM snapshots while retaining the
    declared memory budget, resolved concurrency, processor policy and admission.
    Estimated tree RSS and NOT_MEASURED markers are not measured process-tree peaks.
    Applied affinity IDs are empty until a verified enforcement receipt is bound.

    Attributes:
        profile: Requested operating profile.
        profile_resolution: Resolved low-memory, balanced or throughput profile.
        workload: Metadata, Alpha fold or numerical workload being admitted.
        detected_logical_processors: Detected machine processor count.
        allowed_logical_processors: Count allowed by the current affinity snapshot.
        total_memory_bytes: Live RAM snapshot excluded from plan identity.
        available_memory_bytes: Live available RAM snapshot excluded from plan identity.
        admitted_memory_budget_bytes: Sealed positive memory reservation.
        reserved_logical_processors: Processor headroom outside the workload.
        process_logical_processor_limit: Positive process affinity limit.
        fold_workers: Admitted Alpha fold count, zero for other or refused work.
        lightgbm_threads_per_fit: One for Alpha models, zero for workloads with no model owner.
        duckdb_threads: Positive declared database thread bound.
        blas_threads: Fixed single-thread numerical-library policy.
        applied_logical_processor_ids: Distinct enforced affinity IDs, or empty before enforcement.
        estimated_peak_process_tree_rss_bytes: Reservation estimate, not a sampled peak.
        execution_waves: Positive estimated fold scheduling wave count.
        admission: ADMITTED or REFUSED under live capacity and sealed policy.
        refusal_code: Absent exactly when admission is ADMITTED.
        plan_hash: Canonical policy identity excluding its hash and live RAM snapshots.
    """

    kind: Literal["ResolvedRuntimeCapacityPlan"] = "ResolvedRuntimeCapacityPlan"
    profile: Literal["AUTO", "LOW_MEMORY", "BALANCED", "THROUGHPUT"]
    profile_resolution: Literal["LOW_MEMORY", "BALANCED", "THROUGHPUT"]
    workload: RuntimeWorkload
    detected_logical_processors: int = Field(ge=1)
    allowed_logical_processors: int = Field(ge=1)
    total_memory_bytes: int = Field(ge=1)
    available_memory_bytes: int = Field(ge=1)
    admitted_memory_budget_bytes: int = Field(ge=1)
    reserved_logical_processors: int = Field(ge=1)
    process_logical_processor_limit: int = Field(ge=1)
    fold_workers: int = Field(ge=0)
    lightgbm_threads_per_fit: int = Field(ge=0, le=1)
    duckdb_threads: int = Field(ge=1)
    blas_threads: Literal[1] = 1
    applied_logical_processor_ids: tuple[int, ...] = ()
    estimated_peak_process_tree_rss_bytes: int = Field(ge=1)
    execution_waves: int = Field(ge=1)
    admission: Literal["ADMITTED", "REFUSED"]
    refusal_code: str | None = None
    process_tree_peak_cpu_measurement: Literal["NOT_MEASURED"] = "NOT_MEASURED"
    process_tree_peak_rss_measurement: Literal["NOT_MEASURED"] = "NOT_MEASURED"
    plan_hash: str = Field(pattern=BLAKE3_PATTERN)

    @staticmethod
    def _identity_payload(values: dict[str, object]) -> dict[str, object]:
        """Exclude live machine telemetry from the sealed execution policy."""
        payload = dict(values)
        payload.pop("plan_hash", None)
        payload.pop("total_memory_bytes", None)
        payload.pop("available_memory_bytes", None)
        return payload

    @classmethod
    def create(cls, **values: object) -> Self:
        """Seal and validate resolved execution-policy fields.

        Args:
            values: Typed plan field values; the plan hash is derived here.

        Returns:
            The validated plan with its canonical policy identity.

        Raises:
            ProcessCapacityError: Admission, applied processors or the resulting identity is
                inconsistent.
        """
        provisional = cls.model_construct(**values, plan_hash="0" * 64)
        return cls(
            **values,
            plan_hash=str(
                canonical_hash(cls._identity_payload(provisional.model_dump(mode="json")))
            ),
        )

    def with_applied_logical_processors(
        self, processor_ids: tuple[int, ...]
    ) -> ResolvedRuntimeCapacityPlan:
        """Bind enforced processor IDs and reseal this execution plan.

        Args:
            processor_ids: Distinct IDs from the affinity enforcement receipt.

        Returns:
            A new validated plan retaining the other field values.

        Raises:
            ProcessCapacityError: Applied IDs repeat or their count differs from the declared limit.
        """
        values = self.model_dump(mode="python", exclude={"plan_hash"})
        values["applied_logical_processor_ids"] = processor_ids
        return type(self).create(**values)

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_plan(self) -> Self:
        """Validate admission, applied affinity shape and canonical policy identity.

        Returns:
            This validated plan.

        Raises:
            ProcessCapacityError: Admission/refusal, applied processors or the hash is inconsistent.
        """
        if (
            (self.admission == "ADMITTED") != (self.refusal_code is None)
            or len(set(self.applied_logical_processor_ids))
            != len(self.applied_logical_processor_ids)
            or (
                self.applied_logical_processor_ids
                and len(self.applied_logical_processor_ids) != self.process_logical_processor_limit
            )
            or self.plan_hash
            != canonical_hash(self._identity_payload(self.model_dump(mode="json")))
        ):
            raise ProcessCapacityError("process_capacity.resolved_plan_invalid")
        return self


def _windows_memory_status() -> Any:
    """GlobalMemoryStatusEx's answer: physical, commit (page file) and virtual memory."""
    loader: Any = getattr(ctypes, "WinDLL", None)
    if loader is None:
        raise ProcessCapacityError("process_capacity.memory_snapshot_unavailable")

    class _Status(ctypes.Structure):
        _fields_ = [
            ("length", ctypes.c_ulong),
            ("memory_load", ctypes.c_ulong),
            ("total_physical", ctypes.c_ulonglong),
            ("available_physical", ctypes.c_ulonglong),
            ("total_page_file", ctypes.c_ulonglong),
            ("available_page_file", ctypes.c_ulonglong),
            ("total_virtual", ctypes.c_ulonglong),
            ("available_virtual", ctypes.c_ulonglong),
            ("available_extended_virtual", ctypes.c_ulonglong),
        ]

    status = _Status()
    status.length = ctypes.sizeof(status)
    kernel32 = loader("kernel32", use_last_error=True)
    call = kernel32.GlobalMemoryStatusEx
    call.argtypes = [ctypes.POINTER(_Status)]
    call.restype = ctypes.c_bool
    if not call(ctypes.byref(status)):
        raise ProcessCapacityError("process_capacity.memory_snapshot_unavailable")
    return status


def available_work_memory_bytes() -> int | None:
    """Memory a new heavy Task can still take, or None where this platform does not say.

    Windows answers with the commit it can still give (GlobalMemoryStatusEx's available page
    file): a process fails there when commit runs out, whatever physical memory is free. Linux
    answers with MemAvailable plus SwapFree. Elsewhere the amount is unknown, and a check that
    needs it is skipped rather than guessed.
    """
    if os.name == "nt":
        try:
            return int(_windows_memory_status().available_page_file)
        except ProcessCapacityError:
            return None
    if not sys.platform.startswith("linux"):
        return None
    try:
        lines = Path("/proc/meminfo").read_text(encoding="ascii").splitlines()
    except OSError:
        return None
    kibibytes: dict[str, int] = {}
    for line in lines:
        name, _, rest = line.partition(":")
        fields = rest.split()
        if fields and fields[0].isdigit():
            kibibytes[name] = int(fields[0])
    if "MemAvailable" not in kibibytes:
        return None
    return (kibibytes["MemAvailable"] + kibibytes.get("SwapFree", 0)) * 1024


def _memory_capacity() -> tuple[int, int]:
    if os.name == "nt":
        status = _windows_memory_status()
        return int(status.total_physical), int(status.available_physical)
    # No commit limit as on Windows: the memory a new process can take without swapping, the
    # page cache counted free (Linux MemAvailable; macOS free and inactive pages), never free
    # pages alone, and never a page count the platform lacks (macOS has no SC_AVPHYS_PAGES).
    try:
        memory = psutil.virtual_memory()
        total, available = int(memory.total), int(memory.available)
    except (OSError, RuntimeError, AttributeError) as error:
        raise ProcessCapacityError("process_capacity.memory_snapshot_unavailable") from error
    return total, min(total, available)


def runtime_machine_capacity() -> RuntimeMachineCapacity:
    """Read live RAM capacity and the process's permitted logical processor IDs.

    Returns:
        The validated machine snapshot for operational capacity admission.

    Raises:
        ProcessCapacityError: RAM or affinity cannot be read or the snapshot is invalid.
    """
    total, available = _memory_capacity()
    return RuntimeMachineCapacity(
        detected_logical_processors=max(1, logical_cpu_count() or 1),
        allowed_logical_processor_ids=current_allowed_logical_processors(),
        total_memory_bytes=total,
        available_memory_bytes=available,
    )


def _system_memory_reserve(total: int) -> int:
    return max(4 * 1024**3, total // 10)


def resident_memory_pressure() -> bool:
    """Whether available physical memory has fallen below the existing OS reserve."""
    try:
        total, available = _memory_capacity()
    except ProcessCapacityError:
        return False
    return available < _system_memory_reserve(total)


def worker_processes(cores: int, *, inline_if_full: bool = False) -> int:
    """How many kept workers work given `cores` may use: one core stays with the caller.

    An execution parameter, never an identity: work spread over them answers what one worker
    answers, which the owner that spreads it proves. The cores are the CPU budget's for the Task
    (the operator's); one stays with the process that hands the work out and
    writes what comes back. Callers that can run inline may take zero workers. Memory admits
    as many workers of this process's current size as fit in the share a runtime plan admits by
    default: a worker imports what its parent imported, so the parent's size is a cautious
    measure of one. However many cores, no more than `maximum_kept_workers` (a 32-thread
    machine kept 21 idle processes for the Host's life).
    """
    _total, available = _memory_capacity()
    request = RuntimeCapacityRequest()
    admitted = int(available * request.maximum_memory_fraction)
    fit = admitted // max(1, private_bytes() or 0)
    return max(int(not inline_if_full), min(cores - 1, request.maximum_kept_workers, fit))


def resolve_runtime_capacity_plan(
    *,
    request: ResearchRuntimeRequest,
    machine: RuntimeMachineCapacity,
    fold_count: int,
    parent_reservation_bytes: int,
    worker_reservation_bytes: int,
    workload: RuntimeWorkload = "ALPHA_FOLDS",
) -> ResolvedRuntimeCapacityPlan:
    """Resolve one workload-specific plan from OS capacity and policy."""
    if fold_count < 1 or parent_reservation_bytes < 1 or worker_reservation_bytes < 1:
        raise ProcessCapacityError("process_capacity.resolution_input_invalid")
    gib = 1024**3
    declared_memory = (
        int(request.capacity.maximum_memory_gib * gib)
        if request.capacity.maximum_memory_gib is not None
        else machine.total_memory_bytes
    )
    fraction_budget = int(machine.total_memory_bytes * request.capacity.maximum_memory_fraction)
    os_reserve = _system_memory_reserve(machine.total_memory_bytes)
    available_budget = max(0, machine.available_memory_bytes - os_reserve)
    # An explicit absolute reservation is sealed policy. Machine total and
    # available RAM are live admission observations: they may refuse this plan,
    # never silently mint a smaller Program identity between preflight and run.
    memory_budget = (
        declared_memory if request.capacity.maximum_memory_gib is not None else fraction_budget
    )
    allowed_count = len(machine.allowed_logical_processor_ids)
    usable_processors = max(0, allowed_count - request.capacity.reserved_logical_processors)
    profile_memory_bytes = (
        declared_memory
        if request.capacity.maximum_memory_gib is not None
        else machine.total_memory_bytes
    )
    profile_resolution = (
        request.profile
        if request.profile != "AUTO"
        else (
            "LOW_MEMORY"
            if profile_memory_bytes <= 16 * gib
            else "THROUGHPUT"
            if profile_memory_bytes >= 128 * gib
            else "BALANCED"
        )
    )
    alpha_folds = workload == "ALPHA_FOLDS"
    # A fixed model count of one is a real applied adapter setting, while zero
    # means this workload has no model owner at all.  In particular, Portfolio
    # metadata and numerical stages must not reserve dormant Alpha threads.
    model_threads = int(request.parallelism.lightgbm_threads_per_fit) if alpha_folds else 0
    requested_duckdb_threads = request.parallelism.duckdb_threads
    requested_duckdb_limit = (
        max(1, min(4, usable_processors))
        if requested_duckdb_threads == "AUTO"
        else max(1, int(requested_duckdb_threads))
    )
    memory_worker_limit = max(
        0, (memory_budget - parent_reservation_bytes) // worker_reservation_bytes
    )
    processor_worker_limit = usable_processors // model_threads if alpha_folds else 0
    profile_limit = {
        "LOW_MEMORY": 1,
        "BALANCED": 3,
        "THROUGHPUT": 4,
    }[profile_resolution]
    requested_workers = request.parallelism.fold_workers
    worker_limit = profile_limit if requested_workers == "AUTO" else max(1, int(requested_workers))
    requested_workers_for_workload = (
        min(fold_count, worker_limit, memory_worker_limit, processor_worker_limit)
        if alpha_folds
        else 0
    )
    # Reserve one active DuckDB slot before admitting model workers.  This is
    # conservative by design: the process affinity receipt then bounds every
    # live native thread rather than relying on non-overlapping phases.
    workers = (
        min(requested_workers_for_workload, max(0, usable_processors - 1)) if alpha_folds else 0
    )
    duckdb_threads = min(
        requested_duckdb_limit,
        max(0, usable_processors - workers * model_threads),
    )
    estimated_peak = parent_reservation_bytes + workers * worker_reservation_bytes
    refusal = None
    if (
        (memory_budget < parent_reservation_bytes + worker_reservation_bytes and alpha_folds)
        or fraction_budget < memory_budget
        or available_budget < estimated_peak
    ):
        refusal = "process_capacity.memory_not_admitted"
    elif (
        workload in {"PORTFOLIO_NUMERICAL", "SCORE_FILTER_NUMERICAL"}
        and machine.total_memory_bytes <= 16 * gib
    ):
        # Metadata is admitted cold on a desktop.  A numerical claim needs a
        # contemporaneous tree receipt, not a parent-only reservation estimate.
        refusal = "process_capacity.desktop_numerical_tree_measurement_required"
    elif usable_processors < 1 or (alpha_folds and workers < 1):
        refusal = "process_capacity.processor_plan_not_admitted"
    elif duckdb_threads < 1:
        refusal = "process_capacity.duckdb_threads_not_admitted"
    elif workers * model_threads + duckdb_threads > usable_processors:
        refusal = "process_capacity.worker_model_threads_oversubscribed"
    if refusal is not None:
        workers = 0
    return ResolvedRuntimeCapacityPlan.create(
        profile=request.profile,
        profile_resolution=profile_resolution,
        workload=workload,
        detected_logical_processors=machine.detected_logical_processors,
        allowed_logical_processors=allowed_count,
        total_memory_bytes=machine.total_memory_bytes,
        available_memory_bytes=machine.available_memory_bytes,
        admitted_memory_budget_bytes=max(1, memory_budget),
        reserved_logical_processors=request.capacity.reserved_logical_processors,
        process_logical_processor_limit=max(
            1, min(usable_processors, duckdb_threads + workers * model_threads)
        ),
        fold_workers=workers,
        lightgbm_threads_per_fit=model_threads,
        duckdb_threads=max(1, duckdb_threads),
        blas_threads=1,
        estimated_peak_process_tree_rss_bytes=estimated_peak,
        execution_waves=(
            max(1, (fold_count + workers - 1) // workers) if alpha_folds and workers else 1
        ),
        admission="REFUSED" if refusal is not None else "ADMITTED",
        refusal_code=refusal,
    )


def _system_times() -> tuple[float, float] | None:
    """Read cumulative idle and total machine processor time.

    Values use the operating system's own unit. Return None where system
    processor times cannot be read.
    """
    if os.name == "nt":
        loader: Any = getattr(ctypes, "WinDLL", None)
        if loader is None:
            return None

        class _FileTime(ctypes.Structure):
            _fields_ = [("low", ctypes.c_ulong), ("high", ctypes.c_ulong)]

        idle, kernel, user = _FileTime(), _FileTime(), _FileTime()
        call = loader("kernel32", use_last_error=True).GetSystemTimes
        call.argtypes = [ctypes.POINTER(_FileTime)] * 3
        call.restype = ctypes.c_bool
        if not call(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            return None

        def value(time: _FileTime) -> float:
            return float((int(time.high) << 32) | int(time.low))

        # Kernel time includes the idle time.
        return value(idle), value(kernel) + value(user)
    try:
        fields = Path("/proc/stat").read_text(encoding="ascii").splitlines()[0].split()[1:]
        ticks = [float(field) for field in fields]
    except (OSError, IndexError, ValueError):
        return None
    return ticks[3] + (ticks[4] if len(ticks) > 4 else 0.0), sum(ticks)


_BUSY_WINDOW_SECONDS = 0.25
"""The window a busy count spans: two per-processor time readings this far apart."""


class BusySampler:
    """The processor load the Host keeps, so a Task start reads a completed window at once.

    A reading is every logical processor's cumulative times; a window is two readings at least
    `_BUSY_WINDOW_SECONDS` apart, and its busy share per processor is what a blocking sample of
    that window reports. From the Host's start (`prime`) to its exit, the Host's own timer takes
    one reading a window, so a Task start reads a window that ended at most one window ago, the
    load just before its admission. Elsewhere the timer reads only while a Task lease is held
    (`held`), and a Task start with no reading that recent samples its own window."""

    def __init__(
        self,
        window_seconds: float = _BUSY_WINDOW_SECONDS,
        *,
        timers: Timers = TIMERS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Hold no reading and arm nothing until `prime` or the first lease."""
        self.window_seconds = window_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._holders = 0
        self._kept = False
        self._reading: tuple[float, list[Any]] | None = None
        self._window: tuple[float, list[float]] | None = None
        self._armed = False
        self._timers = timers
        self._timer = timers.job("busy-sampler", _wall_now, self._tick)

    def prime(self, timers: Timers | None = None) -> None:
        """Read from now until the process exits: the Host calls this at its start with its own
        timer, so its readings run on the thread it already keeps, never a second one."""
        with self._lock:
            if timers is not None and timers is not self._timers:
                self._timers, self._armed = timers, False
                self._timer = timers.job("busy-sampler", _wall_now, self._tick)
            self._kept = True
            if self._reading is None:
                self._record()
            self._arm()

    @contextmanager
    def held(self) -> Iterator[None]:
        """Keep the sampler reading until the context ends."""
        with self._lock:
            self._holders += 1
            self._arm()
        try:
            yield
        finally:
            with self._lock:
                self._holders -= 1

    def shares(self) -> list[float] | None:
        """A completed window's per-processor busy percentages, ending at most one window ago or
        now, or None when the last reading is older than two windows or there is none: the
        caller then samples a window of its own. A reading younger than one window is waited
        out, which only a Task admitted within one window of the Host's start can meet."""
        with self._lock:
            age = None if self._reading is None else self._clock() - self._reading[0]
            if self._window is not None and self._clock() - self._window[0] <= self.window_seconds:
                return self._window[1]
            if age is None or age > 2 * self.window_seconds:
                return None
        if age < self.window_seconds:
            pause(self.window_seconds - age)
        with self._lock:
            self._record()
            return self._window[1] if self._window is not None else None

    def _arm(self) -> None:
        """Arm the next reading under the lock, unless one is armed."""
        if not self._armed:
            self._armed = True
            self._timer.arm(_wall_now() + timedelta(seconds=self.window_seconds))

    def _record(self) -> None:
        """Take a reading under the lock; with a kept one at least a window older, keep the
        window between them."""
        try:
            now, times = self._clock(), psutil.cpu_times(percpu=True)
        except (OSError, RuntimeError):
            return  # an unreadable counter leaves each Task start to the blocking reader
        if self._reading is not None and now - self._reading[0] >= self.window_seconds:
            self._window = (now, _busy_percents(self._reading[1], times))
        if self._reading is None or now - self._reading[0] >= self.window_seconds:
            self._reading = (now, times)

    def _tick(self) -> None:
        """One reading on the timer's thread, then the next arming in the Host or while a lease
        is held."""
        with self._lock:
            self._record()
            self._armed = False
            if self._kept or self._holders:
                self._arm()


def _busy_percents(before: Sequence[Any], after: Sequence[Any]) -> list[float]:
    """Each processor's busy percentage between two readings, as psutil computes a blocking
    sample's: a field that went back counts zero, and the busy time is the total, a guest's time
    excepted, less idle and I/O wait."""
    shares = []
    for first, last in zip(before, after, strict=False):
        delta = {
            name: max(0.0, getattr(last, name) - getattr(first, name)) for name in last._fields
        }
        total = sum(delta.values()) - delta.get("guest", 0.0) - delta.get("guest_nice", 0.0)
        busy = total - delta["idle"] - delta.get("iowait", 0.0)
        shares.append(round(busy / total * 100, 1) if total else 0.0)
    return shares


def _wall_now() -> datetime:
    return datetime.fromtimestamp(wall_time(), UTC)


BUSY_SAMPLER = BusySampler()
"""The process's kept sampler; the Task lease owner holds it while a lease is held."""


def _busy_share(shares: Sequence[float], processor_ids: Sequence[int]) -> float:
    busy = sum(float(shares[i]) for i in processor_ids if 0 <= i < len(shares)) / 100.0
    return round(min(float(len(processor_ids)), max(0.0, busy)), 1)


def busy_logical_processors(
    interval_seconds: float = _BUSY_WINDOW_SECONDS,
    *,
    processor_ids: Sequence[int] | None = None,
) -> float | None:
    """Estimate the number of busy logical processors: the whole machine's, or these alone.

    The count is bounded by the processors counted and includes work outside this process.
    A process confined to some processors shares those, not the machine: with
    `processor_ids` each is read on its own and only theirs is counted, so a busy
    machine outside them leaves them free. When processor-time counters are unavailable,
    the reader uses a bounded load-average fallback if the operating system exposes one.

    Args:
        interval_seconds: Sampling delay between machine processor-time reads.
        processor_ids: The logical processors to count, or None for the whole machine.

    A window of the kept sampler's length is answered at once from its last completed
    window while it reads (`BUSY_SAMPLER`), and otherwise sampled here.

    Returns:
        Estimated busy processor count, or None when both readers are unavailable.
    """
    if processor_ids is not None:
        if interval_seconds == BUSY_SAMPLER.window_seconds and (kept := BUSY_SAMPLER.shares()):
            return _busy_share(kept, processor_ids)
        try:
            shares = psutil.cpu_percent(interval=interval_seconds, percpu=True)
        except (OSError, RuntimeError):
            shares = []
        if shares:
            return _busy_share(shares, processor_ids)
    detected = logical_cpu_count() or 1
    first = _system_times()
    if first is None:
        getter = getattr(os, "getloadavg", None)
        return None if getter is None else min(float(detected), float(getter()[0]))
    pause(interval_seconds)
    second = _system_times()
    if second is None or second[1] <= first[1]:
        return None
    idle = (second[0] - first[0]) / (second[1] - first[1])
    return round(detected * min(1.0, max(0.0, 1.0 - idle)), 1)


def process_cpu_seconds() -> float:
    """Total CPU time this process has consumed, user plus system.

    Reported beside the configured bound rather than folded into it: what a run
    was *allowed* and what it actually used are different facts, and only the
    second one can show that a ceiling was doing anything.
    """
    return _current_process_cpu()


__all__ = [
    "BUSY_SAMPLER",
    "BusySampler",
    "ProcessCapacityError",
    "ProcessResourceMonitor",
    "ProcessResourceUsage",
    "ResearchRuntimeRequest",
    "ResolvedRuntimeCapacityPlan",
    "RuntimeCapacityRequest",
    "RuntimeMachineCapacity",
    "RuntimeParallelismRequest",
    "RuntimeWorkload",
    "busy_logical_processors",
    "current_allowed_logical_processors",
    "process_cpu_seconds",
    "resolve_runtime_capacity_plan",
    "runtime_machine_capacity",
    "worker_processes",
]
