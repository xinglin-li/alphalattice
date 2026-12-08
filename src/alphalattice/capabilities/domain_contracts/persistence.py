"""Public durable-file persistence primitives shared by bounded contexts.

Replacing a file is `alphalattice.kernel.files`'s act; these names keep it for capabilities and
above, a replace another program's handle refused past every retry raised as the retryable
`catalog.replace_blocked` workspace conflict their readers know, which is also the
PermissionError a raw replace raised.
"""

from __future__ import annotations

import functools
import os
from collections.abc import Callable, Sequence
from pathlib import Path

from alphalattice.capabilities.domain_contracts.domain.errors import WorkspaceConflictError
from alphalattice.kernel import files
from alphalattice.kernel.files import (
    DURABLE_REPLACE_DELAYS,
    QUICK_REPLACE_DELAYS,
    ReplaceBlocked,
    fsync_directory,
)

__all__ = [
    "DURABLE_REPLACE_DELAYS",
    "QUICK_REPLACE_DELAYS",
    "ReplaceBlockedConflict",
    "fsync_directory",
    "replace_durably",
    "replace_with_retry",
    "retry_held",
    "write_new",
]


class ReplaceBlockedConflict(WorkspaceConflictError, PermissionError):
    """A replace another program's handle refused past every retry: the `catalog.replace_blocked`
    workspace conflict its readers know, and the PermissionError a raw replace raised, so a
    caller's `except OSError` around a replace holds unchanged."""


def _as_conflict[**P, R](act: Callable[P, R]) -> Callable[P, R]:
    """The kernel act, a replace blocked past every retry raised as `ReplaceBlockedConflict`, its
    OS error the cause: the one place the kernel refusal is converted."""

    @functools.wraps(act, assigned=("__name__", "__qualname__", "__doc__"))
    def answered(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return act(*args, **kwargs)
        except ReplaceBlocked as blocked:
            raise ReplaceBlockedConflict(str(blocked), code=blocked.code) from blocked.__cause__

    return answered


def write_new(path: Path, data: bytes) -> None:
    """Create and durably write a new file without overwriting an existing target."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    fsync_directory(path.parent)


retry_held = _as_conflict(files.retry_held)


@_as_conflict
def replace_with_retry(
    source: Path | str,
    target: Path | str,
    *,
    delays: Sequence[float] = QUICK_REPLACE_DELAYS,
    settled: Callable[[], bool] | None = None,
) -> None:
    """`files.replace_with_retry`; the target is untouched when it does not succeed."""
    files.replace_with_retry(source, target, delays=delays, settled=settled)


@_as_conflict
def replace_durably(source: Path, target: Path) -> None:
    """`files.replace_durably`: sync a staged file and publish its name before returning."""
    files.replace_durably(source, target)
