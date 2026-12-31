"""Replacing a file by name: the one owner every product replace goes through.

A reader holding a file for an instant (a page polling it, a scanner opening a fresh file, a
stopped Host's last read) makes a replace fail on Windows with a sharing violation. Each replace
here retries that refusal over a short table of delays, and one that outlasts them is
`ReplaceBlocked`, naming the whole target; the target is untouched when a replace fails. A read of
such a file meets the same refusal the other way round, and `read_replaced` waits it out.
"""

from __future__ import annotations

import errno
import os
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from .paths import path_spelling, resolved_path
from .port import FilesPort

__all__ = [
    "DURABLE_REPLACE_DELAYS",
    "QUICK_REPLACE_DELAYS",
    "FilesPort",
    "ReplaceBlocked",
    "fsync_directory",
    "path_spelling",
    "pause",
    "publish_new",
    "read_replaced",
    "rename_folder",
    "replace_durably",
    "replace_with_retry",
    "resolved_path",
    "retry_held",
    "unlink_with_retry",
]

QUICK_REPLACE_DELAYS: tuple[float, ...] = (0.01, 0.025, 0.05, 0.1)
"""Catalog swaps: a reader holds the file for an instant, or the swap is refused."""

DURABLE_REPLACE_DELAYS: tuple[float, ...] = (0.01, 0.02, 0.05, 0.1, 0.2, 0.3, 0.3)
"""Publications read by pages and scanners: about one second before refusal."""


class ReplaceBlocked(PermissionError):
    """A replace another program's open handle refused past every retry.

    A `PermissionError`, as the refused replace itself was, carrying the refusal's code and the
    whole target path; its cause is the last OS error.
    """

    code = "catalog.replace_blocked"

    def __init__(self, target: Path) -> None:
        """Name the target whose replacement is blocked."""
        super().__init__(f"replacement of {target} is blocked by an open handle")
        self.target = target


def pause(seconds: float) -> None:
    """Wait ``seconds`` between a refused replace and its retry."""
    time.sleep(seconds)


def fsync_directory(path: Path) -> None:
    """Flush directory metadata on POSIX; Windows has no equivalent here."""
    if os.name == "nt":
        return
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def retry_held(
    act: Callable[[], object],
    target: Path,
    *,
    delays: Sequence[float] = QUICK_REPLACE_DELAYS,
    within: float | None = None,
    held: Callable[[Exception], bool] = lambda error: isinstance(error, PermissionError),
    settled: Callable[[], bool] | None = None,
) -> None:
    """Run ``act``, which replaces ``target``, retrying while another program's handle refuses it.

    ``held`` says which failure is that refusal. The act is run again after each delay in
    ``delays``, and a refusal that outlasts them is raised as `ReplaceBlocked`, the OS error its
    cause. ``within`` bounds the wait in seconds from its first refusal, the acts' own time
    included: no act begins past it. ``settled``, asked after each refusal, says another writer
    already put the same target in place, which ends the retry with nothing left to do. Any other
    failure is raised as it is.
    """
    until: float | None = None
    for attempt, delay in enumerate((*delays, 0.0)):
        try:
            act()
            return
        except Exception as exc:
            if not held(exc):
                raise
            if settled is not None and settled():
                return
            if within is not None and until is None:
                until = time.monotonic() + within
            late = until is not None and time.monotonic() + delay > until
            if attempt == len(delays) or late:
                raise ReplaceBlocked(target) from exc
            pause(delay)


def replace_with_retry(
    source: Path | str,
    target: Path | str,
    *,
    delays: Sequence[float] = QUICK_REPLACE_DELAYS,
    settled: Callable[[], bool] | None = None,
    before_replace: Callable[[], None] | None = None,
) -> None:
    """Replace ``target`` with ``source`` atomically, retrying a sharing violation.

    A refused ``os.replace`` (``PermissionError`` on Windows) is retried by `retry_held` after
    each delay in ``delays``, ending early once ``settled`` says another writer placed the
    target; a refusal that outlasts them is `ReplaceBlocked`. Any other failure is raised as it
    is. When the replace does not succeed the target is untouched. Recheck any caller
    admission immediately before each replace attempt.
    """

    def replace() -> None:
        if before_replace is not None:
            before_replace()
        os.replace(source, target)

    retry_held(replace, Path(target), delays=delays, settled=settled)


def unlink_with_retry(path: Path, *, missing_ok: bool = False) -> None:
    """Unlink a file, waiting only for a Windows sharing violation.

    An exhausted wait raises the operating system's last refusal. The caller
    decides whether a missing file is acceptable.
    """
    if os.name != "nt":
        path.unlink(missing_ok=missing_ok)
        return
    try:
        retry_held(
            lambda: path.unlink(missing_ok=missing_ok),
            path,
            delays=DURABLE_REPLACE_DELAYS,
            held=lambda error: getattr(error, "winerror", None) == 32,
        )
    except ReplaceBlocked as blocked:
        raise (blocked.__cause__ or blocked) from None


def read_replaced(path: Path) -> str:
    """The text of a file that is replaced while it is read.

    Windows refuses to open a file at the instant of its replacement, under a millisecond. The
    read is made again after each of `QUICK_REPLACE_DELAYS`; a refusal that outlasts them is
    raised as the system said it.
    """
    for delay in QUICK_REPLACE_DELAYS:
        try:
            return path.read_text(encoding="utf-8")
        except PermissionError:
            pause(delay)
    return path.read_text(encoding="utf-8")


def read_held(path: Path) -> bytes:
    """The bytes of a file just written, which a virus scanner may hold for a moment.

    The read is made again after each of `DURABLE_REPLACE_DELAYS`; a refusal that outlasts them is
    raised as the system said it.
    """
    for delay in DURABLE_REPLACE_DELAYS:
        try:
            return path.read_bytes()
        except PermissionError:
            pause(delay)
    return path.read_bytes()


def publish_new(source: Path, target: Path) -> None:
    """Give a complete sibling its target name only if the name is still free.

    The caller cleans the sibling. Where POSIX hardlinks are unavailable, use the platform's
    exclusive rename so a competing reader has no empty reservation to mistake for a file.
    """
    if os.name == "nt":
        retry_held(lambda: source.rename(target), target, delays=DURABLE_REPLACE_DELAYS)
        return
    try:
        target.hardlink_to(source)
        return
    except OSError as error:
        if error.errno not in {
            errno.EOPNOTSUPP,
            errno.ENOTSUP,
            errno.EPERM,
            errno.ENOSYS,
            errno.EXDEV,
        }:
            raise
        if sys.platform not in {"darwin", "linux"}:
            raise

    from ctypes import CDLL, c_char_p, c_int, c_uint, get_errno  # lazy: POSIX without links

    library = CDLL(None, use_errno=True)
    darwin = sys.platform == "darwin"
    move = getattr(library, "renamex_np" if darwin else "renameat2", None)
    if move is None:
        raise OSError(errno.ENOSYS, "Exclusive rename is unavailable", str(target))
    old, new = os.fsencode(source), os.fsencode(target)
    if darwin:
        move.argtypes = (c_char_p, c_char_p, c_uint)
        rename_exclusive = 0x4
        result = move(old, new, rename_exclusive)
    else:
        move.argtypes = (c_int, c_char_p, c_int, c_char_p, c_uint)
        current_directory, rename_noreplace = -100, 1
        result = move(current_directory, old, current_directory, new, rename_noreplace)
    if result != 0:
        code = get_errno()
        raise OSError(code, os.strerror(code), str(source), None, str(target))


def rename_folder(
    built: Path, target: Path, *, delays: Sequence[float] = DURABLE_REPLACE_DELAYS
) -> None:
    """Give a finished folder its target's name, over the empty folder that may stand there.

    Windows renames a folder over no other, an empty one included, so there the empty one goes
    just before. A refusal that outlasts ``delays`` is `ReplaceBlocked`.
    """

    def rename() -> None:
        if os.name == "nt" and target.is_dir():
            target.rmdir()
        os.replace(built, target)

    retry_held(rename, target, delays=delays)
    fsync_directory(target.parent)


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
