"""Where the files of an operation on a list stand, and what goes from there.

A Host clears the folders as it starts, before anything asks for the rows in them: this says where
a file is and which one no event names, and reads no rows.
"""

from __future__ import annotations

from collections.abc import Callable, Collection
from contextlib import suppress
from pathlib import Path
from threading import Lock
from typing import Any, Final

from alphalattice.foundation.data_layer.chain import canonical
from alphalattice.kernel.identity import BLAKE3_TAG, blake3_digest

FOLDER: Final = "operations"
"""The operations' folders, under the data root."""
ONE_WRITER: Final = Lock()
"""Held from a file's writing to its event, and while files that no event names are removed. A Host
clears the folders as it opens its log, so whoever holds this has the log already and opens none."""


def folder_name(workspace_id: str, operation: str) -> str:
    """The name of an operation's folder."""
    named = blake3_digest(canonical([workspace_id, operation]))
    return named.removeprefix(BLAKE3_TAG)[:32]


def file_of(folder: Path, digest: str) -> Path:
    """The file with this content in an operation's folder."""
    return folder / f"{digest.removeprefix(BLAKE3_TAG)}.parquet"


def remove_but(folder: Path, named: Collection[str]) -> list[str]:
    """Remove what stands in a folder under no name of these, and the folder once it is empty. One
    another process has open stays for the next time."""
    stay = {file_of(folder, digest).name for digest in named}
    left = list(folder.iterdir()) if folder.is_dir() else []
    gone = [path for path in left if path.name not in stay]
    for path in gone:
        with suppress(OSError):
            path.unlink(missing_ok=True)
    if not stay:
        with suppress(OSError):
            folder.rmdir()
    return [path.name for path in gone]


def sweep(root: Path, read: Callable[..., Any]) -> list[str]:
    """Remove every operation's file that no open place names, as the Host starts.

    Returns:
        The names of what was removed.
    """
    folders = root / FOLDER
    with ONE_WRITER:
        named: dict[str, set[str]] = {}
        for workspace_id, operation, digest in read(
            "SELECT workspace_id, operation_id, file_digest FROM operation_file"
            " WHERE ended_us IS NULL",
            (),
        ):
            named.setdefault(folder_name(workspace_id, operation), set()).add(digest)
        stand = sorted(folders.iterdir()) if folders.is_dir() else []
        return [
            name for folder in stand for name in remove_but(folder, named.get(folder.name, set()))
        ]


__all__ = ["FOLDER", "ONE_WRITER", "file_of", "folder_name", "remove_but", "sweep"]
