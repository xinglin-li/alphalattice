"""The one memory meter: a process's private bytes, the quantity its tree's budget charges.

- **Windows:** the process's private commit (``PrivateUsage``), what a Job's memory limit counts.
- **macOS:** its physical footprint (``proc_pid_rusage``), what Darwin charges the process.
- **Linux:** its unique set, the ``Private_*`` lines of ``/proc/<pid>/smaps_rollup``.

`private_bytes` reads one process, this one by default, and answers None once it has gone or the
platform cannot say. `MemoryPeak` holds the highest reading a process reaches while a block
runs. Every product memory reading goes through this module: a structural guard refuses psutil's
``memory_info`` and ``memory_full_info``, ``resource.getrusage`` and the native counters anywhere
else, so a Task's admission, its telemetry and its tree's budget read one quantity. Standard
library only.
"""

from __future__ import annotations

import ctypes
import os
import sys
import threading
from functools import lru_cache
from pathlib import Path
from types import TracebackType
from typing import Any, Final

_QUERY_LIMITED_AND_READ: Final = 0x1000 | 0x0010  # PROCESS_QUERY_LIMITED_INFORMATION, VM_READ
_RUSAGE_INFO_V4: Final = 4
_FOOTPRINT, _LIFETIME_MAX_FOOTPRINT = 7, 28
"""Where rusage_info_v4 keeps ri_phys_footprint and ri_lifetime_max_phys_footprint, counted in
the 64-bit fields that follow its 16-byte uuid."""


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
    path = Path(f"/proc/{'self' if pid is None else pid}/smaps_rollup")
    try:
        lines = path.read_bytes().splitlines()
    except OSError:  # it has ended, or this process may not read it
        return None
    kibibytes = [line.split()[1] for line in lines if line.startswith(b"Private")]
    return sum(int(value) for value in kibibytes) * 1024 if kibibytes else None


def private_bytes(pid: int | None = None) -> int | None:
    """Process `pid`'s private bytes (this process's when None), or None when it has ended,
    may not be read, or its platform keeps no such count."""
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


class MemoryPeak:
    """The highest private bytes process `pid` (this one by default) reaches while the block runs,
    read at its start and end and every `interval` seconds between, on a thread of its own."""

    def __init__(self, pid: int | None = None, *, interval: float = 0.2) -> None:
        """Bind the process and the sampling interval; nothing is read until the block starts."""
        self.pid, self.interval = pid, interval
        self.bytes = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._sample, name="memory-peak", daemon=True)

    def _read(self) -> None:
        self.bytes = max(self.bytes, private_bytes(self.pid) or 0)

    def _sample(self) -> None:
        while not self._stop.wait(self.interval):
            self._read()

    def __enter__(self) -> MemoryPeak:
        """Read once, then sample on its own thread until the block ends."""
        self._read()
        self._thread.start()
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        """Stop sampling and read once more, while the block's memory is still held."""
        self._stop.set()
        self._thread.join(self.interval + 1.0)  # it ends within one interval and one read
        self._read()
