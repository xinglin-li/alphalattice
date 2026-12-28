"""Whether a stopped process has ended, asked at once of the process itself."""

import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import psutil


@contextmanager
def process_end(pid: int, *, reaped: bool = False) -> Iterator[Callable[[], bool]]:
    """Yield a read of whether process `pid` has ended.

    On Windows the process's own handle answers, held from here on. Every reading of psutil's
    (`status`, `is_running`, `pid_exists`) asks the system's process list, which can name a
    process for some milliseconds after it ended; psutil's own `wait` polls until it no longer
    does. Elsewhere a PID with no process has ended, and a zombie too unless it must be `reaped`.
    """
    if sys.platform != "win32":

        def ended() -> bool:
            try:
                return psutil.Process(pid).status() == psutil.STATUS_ZOMBIE and not reaped
            except psutil.NoSuchProcess:
                return True

        yield ended
        return
    import _winapi

    try:
        handle = _winapi.OpenProcess(_winapi.SYNCHRONIZE, False, pid)
    except OSError as error:
        if error.winerror != 87:  # any other refusal leaves its end unknown
            raise
        yield lambda: True  # no process has this PID
        return
    try:
        yield lambda: _winapi.WaitForSingleObject(handle, 0) == _winapi.WAIT_OBJECT_0
    finally:
        _winapi.CloseHandle(handle)


def has_ended(pid: int, *, reaped: bool = False) -> bool:
    """Whether process `pid` has ended by now, read as `process_end` reads it."""
    with process_end(pid, reaped=reaped) as ended:
        return ended()


def said_number(folder: Path) -> int:
    """The number of a library's process, which it wrote as `pid`, a dot last, into its own folder
    under a run's staging in `folder`; it is waited for."""
    end = time.monotonic() + 60
    while time.monotonic() < end:
        for said in folder.glob("staging/plugin-runs/*/*/pid"):
            if (number := said.read_text(encoding="utf-8")).endswith("."):
                return int(number[:-1])
        time.sleep(0.05)
    raise AssertionError("the library was never asked")
