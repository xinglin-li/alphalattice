"""What a store asks of its named files, wherever they are: this package knows no log."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Protocol


class NamedFiles(Protocol):
    """A store's files, by their names under it (`category/<hash>.json`)."""

    def read(self, name: str) -> bytes | None:
        """The file's bytes, or None when it does not exist."""
        ...

    def exists(self, name: str) -> bool:
        """Whether the file exists, its bytes unread."""
        ...

    def place(self, name: str) -> Path | None:
        """The file's path where a folder keeps it, or None where the log does."""
        ...

    def write(self, name: str, data: bytes | memoryview) -> None:
        """Write the file whole, replacing what it held."""
        ...

    def write_sealed(self, name: str, data: bytes | memoryview, *, about: str | None = None) -> str:
        """Write the file whole and return the BLAKE3 of its bytes, taken once as it is kept;
        `about`, the digest of what it is of, is what `about` finds it by."""
        ...

    def names(self, folder: str) -> list[str]:
        """The names of the files directly in `folder`, sorted."""
        ...

    def about(self, folder: str, what: str) -> list[str]:
        """The names, sorted, of the files in `folder` that may be about `what`: exactly those
        written so where the log keeps them, and every one where a folder does."""
        ...

    def written(self, folder: str) -> list[str]:
        """The names of the files directly in `folder`, the one written last at the end."""
        ...

    def remove(self, name: str) -> None:
        """Remove the file; nothing when it does not exist."""
        ...


type FilesAt = Callable[[Path, Path, Callable[[Path], bool]], NamedFiles]
"""Finds the files of the store at a root: its place in a workspace, and whether that workspace's
folder still holds files an upgrade has not moved."""


def holds_documents(folder: Path) -> bool:
    """Whether a JSON document lies directly in `folder`. One that does not read raises: taken for
    empty, its documents would be looked for where they are not."""
    return folder.is_dir() and any(path.suffix == ".json" for path in folder.iterdir())


__all__ = ["FilesAt", "NamedFiles", "holds_documents"]
