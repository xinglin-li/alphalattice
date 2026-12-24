"""The one memory meter: a process's private bytes, the quantity its tree's budget charges.

- **Windows:** the process's private commit (``PrivateUsage``), what a Job's memory limit counts.
- **macOS:** its physical footprint (``proc_pid_rusage``), what Darwin charges the process.
- **Linux:** its unique set, the ``Private_*`` lines of ``/proc/<pid>/smaps_rollup``.

`private_bytes` reads one process, this one by default, and answers None once it has gone or the
platform cannot say. `label` records the registered kind (config/registries/process-budgets.json)
of each process this one starts, and `tree_reading` reads this process's tree once: each kind's
tree's bytes, and each other live descendant by name, never folded into another's. Every product
memory reading goes through this module: a structural guard refuses psutil's ``memory_info`` and
``memory_full_info``, ``resource.getrusage`` and the native counters anywhere else, so a Task's
admission, its telemetry and its tree's budget read one quantity. Over time one meter samples it,
process_metrics.ProcessResourceMonitor, beside each owned tree's TreeMemory watcher; a second
sampling loop is refused (memory-sampler). Standard
library only: the tree reading lists processes through the psutil its caller passes.
"""

from __future__ import annotations

import ctypes
import os
import sys
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any, Final

_QUERY_LIMITED_AND_READ: Final = 0x1000 | 0x0010  # PROCESS_QUERY_LIMITED_INFORMATION, VM_READ
_RUSAGE_INFO_V4: Final = 4
_RESIDENT, _FOOTPRINT, _STARTED, _LIFETIME_MAX_FOOTPRINT = 6, 7, 8, 28
"""Where rusage_info_v4 keeps ri_resident_size, ri_phys_footprint, ri_proc_start_abstime and
ri_lifetime_max_phys_footprint, counted in the 64-bit fields that follow its 16-byte uuid."""


class _Counters(ctypes.Structure):
    """PROCESS_MEMORY_COUNTERS_EX."""

    _fields_ = [
        ("cb", ctypes.c_uint32),
        ("PageFaultCount", ctypes.c_uint32),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
        ("PrivateUsage", ctypes.c_size_t),
    ]


class _RUsageInfoV4(ctypes.Structure):
    _fields_ = [("uuid", ctypes.c_ubyte * 16), ("fields", ctypes.c_uint64 * 35)]


@lru_cache(maxsize=1)
def _kernel32() -> Any:
    """Windows' kernel32, its calls typed once per process."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel.K32GetProcessMemoryInfo.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(_Counters),
        ctypes.c_uint32,
    ]
    kernel.K32GetProcessMemoryInfo.restype = ctypes.c_int
    times = [ctypes.c_void_p, *[ctypes.POINTER(ctypes.c_uint64)] * 4]
    kernel.GetProcessTimes.argtypes = times
    kernel.GetProcessTimes.restype = ctypes.c_int
    return kernel


@lru_cache(maxsize=1)
def _proc_pid_rusage() -> Any:
    """macOS' proc_pid_rusage, typed once per process."""
    call = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True).proc_pid_rusage
    call.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
    call.restype = ctypes.c_int
    return call


def _windows_counters(pid: int | None) -> _Counters | None:
    kernel = _kernel32()
    handle = (
        kernel.GetCurrentProcess()
        if pid is None
        else kernel.OpenProcess(_QUERY_LIMITED_AND_READ, 0, pid)
    )
    if not handle:
        return None  # it has ended, or this process may not read it
    try:
        counters = _Counters(cb=ctypes.sizeof(_Counters))
        if not kernel.K32GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
            return None
        return counters
    finally:
        if pid is not None:
            kernel.CloseHandle(handle)


def _darwin_usage(pid: int | None) -> _RUsageInfoV4 | None:
    usage = _RUsageInfoV4()
    read = _proc_pid_rusage()
    if read(os.getpid() if pid is None else pid, _RUSAGE_INFO_V4, ctypes.byref(usage)):
        return None  # it has ended, or this process may not read it
    return usage


def _linux_private(pid: int | None) -> int | None:
    """Its private bytes; 0 once its address space is released, as a process mid-exit reads
    before it is a zombie (the read refused with ESRCH, or no Private line); None when it has
    ended or this process may not read it."""
    path = Path(f"/proc/{'self' if pid is None else pid}/smaps_rollup")
    try:
        lines = path.read_bytes().splitlines()
    except ProcessLookupError:  # ESRCH: no address space is left to read
        return 0
    except OSError:  # it has ended, or this process may not read it
        return None
    return sum(int(line.split()[1]) for line in lines if line.startswith(b"Private")) * 1024


def process_start(pid: int) -> int | None:
    """Process `pid`'s start as its platform counts it (Windows' creation time, macOS' start
    abstime, Linux's start ticks), equal only for the same process; None once it has ended."""
    if sys.platform == "win32":
        kernel = _kernel32()
        handle = kernel.OpenProcess(_QUERY_LIMITED_AND_READ, 0, pid)
        if not handle:
            return None
        try:
            times = [ctypes.c_uint64() for _ in range(4)]  # creation, exit, kernel, user
            if not kernel.GetProcessTimes(handle, *map(ctypes.byref, times)):
                return None
            return int(times[0].value)
        finally:
            kernel.CloseHandle(handle)
    if sys.platform == "darwin":
        usage = _darwin_usage(pid)
        return None if usage is None else int(usage.fields[_STARTED])
    try:  # the 22nd field, after the parenthesized name, which may hold spaces
        stat = Path(f"/proc/{pid}/stat").read_bytes()
    except OSError:
        return None
    return int(stat.rpartition(b")")[2].split()[19])


def private_bytes(pid: int | None = None) -> int | None:
    """Process `pid`'s private bytes (this process's when None): 0 once it holds no address space
    as it exits, None when it has ended, may not be read, or its platform keeps no such count."""
    if sys.platform == "win32":
        counters = _windows_counters(pid)
        return None if counters is None else int(counters.PrivateUsage)
    if sys.platform == "darwin":
        usage = _darwin_usage(pid)
        return None if usage is None else int(usage.fields[_FOOTPRINT])
    if sys.platform.startswith("linux"):
        return _linux_private(pid)
    return None


def lifetime_peak_bytes() -> int | None:
    """This process's highest private bytes over its life where its platform keeps it (Windows'
    peak commit, macOS' lifetime footprint maximum); None on Linux, which keeps none."""
    if sys.platform == "win32":
        counters = _windows_counters(None)
        return None if counters is None else int(counters.PeakPagefileUsage)
    if sys.platform == "darwin":
        usage = _darwin_usage(None)
        return None if usage is None else int(usage.fields[_LIFETIME_MAX_FOOTPRINT])
    return None


_KINDS: dict[int, tuple[str, int]] = {}
"""Each process this one started with a registered kind since the last tree reading or still
alive: its pid, kind and start (`process_start`), so a pid reused after its process ended reads with
no kind. `tree_reading` drops the entries of ended processes."""
_KINDS_LOCK = threading.Lock()
_KINDS_MOST: Final = 4096
"""The most labels held between two tree readings; beyond it the oldest label is dropped, and its
process, if still alive, reads by name."""


def label(pid: int, kind: str) -> None:
    """Record that process `pid`, just started by this one (or this one), is of registered kind
    `kind`; one that has already ended is not recorded."""
    started = process_start(pid)
    if started is not None:
        with _KINDS_LOCK:
            if len(_KINDS) >= _KINDS_MOST:
                _KINDS.pop(next(iter(_KINDS)))
            _KINDS[pid] = (kind, started)


def _name(processes: Any, pid: int) -> str | None:
    """Process `pid`'s name, or None when it cannot be read."""
    try:
        return str(processes.Process(pid).name())
    except processes.Error:
        return None


def _gone(processes: Any, pid: int, began: int | None) -> bool:
    """The re-check of a member some fact of which could not be read: True only when `pid` is no
    longer live, or now names a process started after the one the walk found."""
    if not processes.pid_exists(pid):
        return True
    now = process_start(pid)
    return began is not None and now is not None and now != began


def _older(processes: Any, pid: int, parent: int) -> bool:
    """Whether `pid` started before `parent` by the starts psutil reads, which on Windows name a
    process this one may not open; False when either start cannot be read there too."""
    try:
        return bool(processes.Process(pid).create_time() < processes.Process(parent).create_time())
    except processes.Error:
        return False


def _tree(
    processes: Any, snapshot: dict[int, int], root: int, *, owned: bool = False
) -> tuple[dict[int, int | None], dict[int, int]]:
    """`root` and its descendants in one parent snapshot: each member's start (`process_start`, None
    when it cannot be read) and parent. A listed child that started before its parent names a
    reused pid and is left out, with its own descendants: by `process_start`, or by psutil's
    starts (`_older`) where it cannot read one of the two. A child whose start neither reads stays
    in its branch. Each pid is visited, and its start read, once. An `owned` snapshot lists the
    tree's own members, so each is one whatever became of its parent: one the walk does not
    reach, its parent ended or its parent's pid reused, stands under `root` with its own
    descendants."""
    children: dict[int, list[int]] = {}
    for pid, parent in snapshot.items():
        if pid != parent:
            children.setdefault(parent, []).append(pid)
    starts: dict[int, int | None] = {root: process_start(root) or 0}

    def start(pid: int) -> int | None:
        if pid not in starts:
            starts[pid] = process_start(pid)
        return starts[pid]

    started, parents = dict(starts), dict[int, int]()

    def walk(top: int) -> None:
        waiting = [top]
        while waiting:
            parent = waiting.pop()
            for pid in children.get(parent, ()):
                if pid in started:
                    continue
                began, before = start(pid), started[parent]
                if (
                    _older(processes, pid, parent)
                    if began is None or before is None
                    else began < before
                ):
                    continue  # its parent's pid was reused
                started[pid], parents[pid] = began, parent
                waiting.append(pid)

    walk(root)
    if owned:
        # The topmost first: its parent is no such member, else (two reused pids) the oldest.
        left = snapshot.keys() - started.keys()
        for pid in sorted(left, key=lambda pid: (snapshot[pid] in left, start(pid) or 0)):
            if pid not in started:
                started[pid], parents[pid] = start(pid), root
                walk(pid)
    return started, parents


def memory_sample(pid: int) -> tuple[int, int] | None:
    """Process `pid`'s private and resident bytes, both from one sample of its platform's counters:
    Windows' commit and working set, macOS' footprint and resident size, Linux's private and
    resident lines of one smaps_rollup read. None when it has ended, may not be read, or its
    platform keeps no such count."""
    if sys.platform == "win32":
        counters = _windows_counters(pid)
        return (
            None if counters is None else (int(counters.PrivateUsage), int(counters.WorkingSetSize))
        )
    if sys.platform == "darwin":
        usage = _darwin_usage(pid)
        return (
            None if usage is None else (int(usage.fields[_FOOTPRINT]), int(usage.fields[_RESIDENT]))
        )
    if sys.platform.startswith("linux"):
        try:
            lines = Path(f"/proc/{pid}/smaps_rollup").read_bytes().splitlines()
        except OSError:  # it has ended, or this process may not read it
            return None
        private = sum(int(line.split()[1]) for line in lines if line.startswith(b"Private"))
        resident = sum(int(line.split()[1]) for line in lines if line.startswith(b"Rss:"))
        return private * 1024, resident * 1024
    return None


def tree_reading(processes: Any, snapshot: dict[int, int] | None = None) -> dict[str, Any]:
    """This process and its live descendants, found in one snapshot of parents by pid, each read
    once by `private_bytes`: the serving tree's own (`TreeMemory.parents`), whose every live
    process is read, else the whole system's, which `processes` (psutil) takes (27 ms on Windows
    beside 790 processes).
    `kinds` holds the bytes of each labelled kind's tree: the labelled process and its descendants
    that carry no label of their own (a venv launcher's interpreter, a worker's helper), as the
    kind's tree budget counts them. This process counts under its own label alone. `unlabelled`
    names each other descendant by pid, name and bytes; `unread`, each member whose start, name or
    bytes could not be read, by pid, name (None when unread) and kind. Only a re-check that finds
    such a member gone, or its pid reused, leaves it out. `private_bytes` is the sum of what was
    read."""
    root, owned = os.getpid(), snapshot is not None
    if snapshot is None:  # the one psutil's children() takes: Windows' ppid() takes one a call
        snapshot = processes._ppid_map()
    started, parents = _tree(processes, snapshot, root, owned=owned)
    with _KINDS_LOCK:
        for ended in [pid for pid in _KINDS if pid not in snapshot]:
            del _KINDS[ended]
        own = {pid: kind for pid, (kind, began) in _KINDS.items() if started.get(pid) == began}

    def kind_of(pid: int) -> str | None:
        if pid == root:
            return own.get(pid)
        while pid != root and pid not in own:
            pid = parents[pid]
        return own.get(pid) if pid != root else None

    by_kind: dict[str, int] = {}
    unlabelled: list[dict[str, Any]] = []
    unread: list[dict[str, Any]] = []
    for pid, began in started.items():
        held = private_bytes(None if pid == root else pid)
        kind, name = kind_of(pid), _name(processes, pid)
        if held is None or began is None or name is None:
            if pid == root or not _gone(processes, pid, began):
                unread.append({"pid": pid, "name": name, "kind": kind})
        elif kind is None:
            unlabelled.append({"pid": pid, "name": name, "private_bytes": held})
        else:
            by_kind[kind] = by_kind.get(kind, 0) + held
    read = sum(by_kind.values()) + sum(row["private_bytes"] for row in unlabelled)
    return {"private_bytes": read, "kinds": by_kind, "unlabelled": unlabelled, "unread": unread}
