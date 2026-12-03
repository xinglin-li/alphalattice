"""Public durable-file persistence primitives shared by bounded contexts."""

from __future__ import annotations

import os
from collections.abc import Callable, Sequence
from pathlib import Path

from alphalattice.capabilities.domain_contracts.domain.errors import WorkspaceConflictError
from alphalattice.capabilities.domain_contracts.waits import pause


def fsync_directory(path: Path) -> None:
    """Flush directory metadata on POSIX; Windows has no equivalent here."""
    if os.name == "nt":
        return
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def write_new(path: Path, data: bytes) -> None:
    """Create and durably write a new file without overwriting an existing target."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    fsync_directory(path.parent)


QUICK_REPLACE_DELAYS: tuple[float, ...] = (0.01, 0.025, 0.05, 0.1)
"""Catalog swaps: a reader holds the file for an instant, or the swap is refused."""

DURABLE_REPLACE_DELAYS: tuple[float, ...] = (0.01, 0.02, 0.05, 0.1, 0.2, 0.3, 0.3)
"""Publications read by pages and scanners: about one second before refusal."""


def retry_held(
    act: Callable[[], object],
    target: Path,
    *,
    delays: Sequence[float] = QUICK_REPLACE_DELAYS,
    held: Callable[[Exception], bool] = lambda error: isinstance(error, PermissionError),
    settled: Callable[[], bool] | None = None,
) -> None:
    """Run ``act``, which replaces ``target``, retrying while another program's handle refuses it.

    A reader holding a file for an instant -- a page polling it, a scanner opening a fresh
    file or link -- makes a replace fail on Windows; ``held`` says which failure that is. The
    act is run again after each delay in ``delays``, and a refusal that outlasts them is
    raised as a typed, retryable conflict naming the whole target path, the OS error its
    cause. ``settled``, asked after each refusal, says another writer already put the same
    target in place, which ends the retry with nothing left to do. Any other failure is
    raised as it is.
    """
    for attempt, delay in enumerate((*delays, 0.0)):
        try:
            act()
            return
        except Exception as exc:
            if not held(exc):
                raise
            if settled is not None and settled():
                return
            if attempt == len(delays):
                raise WorkspaceConflictError(
                    f"replacement of {target} is blocked by an open handle",
                    code="catalog.replace_blocked",
                ) from exc
            pause(delay)


def replace_with_retry(
    source: Path,
    target: Path,
    *,
    delays: Sequence[float] = QUICK_REPLACE_DELAYS,
    settled: Callable[[], bool] | None = None,
) -> None:
    """Replace ``target`` with ``source`` atomically, retrying a sharing violation.

    A refused ``os.replace`` (``PermissionError`` on Windows) is retried by ``retry_held``
    after each delay in ``delays``, ending early once ``settled`` says another writer placed
    the target; a refusal that outlasts them is a ``catalog.replace_blocked`` conflict. Any
    other failure is raised as it is. When the replace does not succeed the target is
    untouched.
    """
    retry_held(lambda: os.replace(source, target), target, delays=delays, settled=settled)


def replace_durably(source: Path, target: Path) -> None:
    """Sync a staged file and publish its name before returning."""
    with source.open("r+b") as handle:
        os.fsync(handle.fileno())
    if os.name != "nt":
        replace_with_retry(source, target)
        fsync_directory(target.parent)
        return

    from ctypes import WinDLL, WinError, wintypes  # lazy: the Windows branch alone binds Win32

    move_file = WinDLL("kernel32", use_last_error=True).MoveFileExW
    move_file.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
    move_file.restype = wintypes.BOOL

    def windows_path(path: Path) -> str:
        value = str(path.absolute())
        if value.startswith("\\\\?\\"):
            return value
        if value.startswith("\\\\"):
            return "\\\\?\\UNC\\" + value[2:]
        return "\\\\?\\" + value

    def replace() -> None:
        replace_existing, write_through = 0x1, 0x8
        if not move_file(
            windows_path(source), windows_path(target), replace_existing | write_through
        ):
            raise WinError()

    retry_held(replace, target)
