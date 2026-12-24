"""Whether a stopped process has ended, asked at once of the process itself."""

import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager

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
