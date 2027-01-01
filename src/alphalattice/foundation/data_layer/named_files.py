"""Where a store's named files are: its folder, or its workspace's kept files on the log.

A store under a workspace's `artifacts` whose files moved onto the log at an upgrade reads and
writes them there, each under its name in the workspace (`kept_files`), and the place it had is
their last kept entry, its durable cutover. A new workspace starts there. The same store anywhere
else (a published output's, or one outside any workspace) keeps its folder. A frozen input names
each of its files by the digest of its bytes: what it has no file of is the kept body.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from functools import lru_cache
from pathlib import Path
from typing import Final, Protocol, cast
from uuid import uuid4

from alphalattice.capabilities.domain_contracts.persistence import (
    DURABLE_REPLACE_DELAYS,
    replace_with_retry,
)
from alphalattice.control.workspace_runtime.named_files import NamedFiles
from alphalattice.control.workspace_runtime.verified_facts import write_sealed_file
from alphalattice.foundation.data_layer import history_runtime
from alphalattice.kernel.identity import blake3_filename

MANIFEST: Final = "research-workspace.json"
"""The file that marks a workspace's folder (the Host's RESEARCH_WORKSPACE_MANIFEST_NAME)."""
_OF: Final = "of"
"""Under a folder of kept files: a second name of each file that says what it is about."""


def place_file(target: Path, body: bytes | memoryview, *, sealed: bool = False) -> str | None:
    """Place one file of a store's folder whole. A `sealed` body is hashed once as it is written
    and synced, and its digest recorded with no read of the file and returned."""
    target.parent.mkdir(parents=True, exist_ok=True)
    if sealed:
        return cast(str, write_sealed_file(target, body))
    staged = target.with_name(f".{target.name}.{uuid4().hex}.tmp")
    try:
        staged.write_bytes(body)
        replace_with_retry(staged, target, delays=DURABLE_REPLACE_DELAYS)
    finally:
        staged.unlink(missing_ok=True)
    return None


class FolderFiles:
    """A store's files in its folder."""

    def __init__(self, root: Path) -> None:
        """Read and write under `root`."""
        self.root = root

    def read(self, name: str) -> bytes | None:
        """The file's bytes, or None when it does not exist."""
        path = self.root / name
        return path.read_bytes() if path.is_file() else None

    def exists(self, name: str) -> bool:
        """Whether the file exists."""
        return (self.root / name).is_file()

    def place(self, name: str) -> Path | None:
        """The file's path."""
        return self.root / name

    def write(self, name: str, data: bytes | memoryview) -> None:
        """Stage the bytes beside the file and replace it, outliving a momentary Windows sharing
        violation within a bound; the staged file is removed even when the replace is refused."""
        place_file(self.root / name, data)

    def write_sealed(self, name: str, data: bytes | memoryview, *, about: str | None = None) -> str:
        """Write the file as `write` does, hashed once as it is written and its digest recorded
        for the file's later reads; a folder keeps no second name of it."""
        return cast(str, place_file(self.root / name, data, sealed=True))

    def names(self, folder: str) -> list[str]:
        """The names of the files directly in `folder`, sorted; a staged file is none."""
        where = self.root / folder
        if not where.is_dir():
            return []
        return sorted(p.name for p in where.iterdir() if p.is_file() and not staged(p.name))

    def about(self, folder: str, what: str) -> list[str]:
        """Every file of the folder: what each is about, only its reader sees."""
        return self.names(folder)

    def written(self, folder: str) -> list[str]:
        """The names of the files directly in `folder`, by their last write's time."""
        return sorted(
            self.names(folder), key=lambda name: (self.root / folder / name).stat().st_mtime_ns
        )

    def remove(self, name: str) -> None:
        """Remove the file; nothing when it does not exist."""
        (self.root / name).unlink(missing_ok=True)


class _Documents(Protocol):
    """The documents a log keeps, by the digests of their bytes (`history_runtime`)."""

    def read_document(self, digest: str) -> bytes | None:
        """The document, proved, or None when the log never kept it."""
        ...

    def document_kept(self, digest: str) -> bool:
        """Whether the log keeps it, its body unread."""
        ...


class SealedFiles(FolderFiles):
    """A frozen input's files. A document it names by the digest of its bytes, and has no file of,
    is the body the log keeps under that digest; every other file is in its folder, as all are of
    an input bound before documents stood on the log."""

    def __init__(self, root: Path, lines: Mapping[str, str], log: _Documents) -> None:
        """Read under `root`, and else from `log`, the files `lines` names: each name's digest."""
        super().__init__(root)
        self.lines, self.log = lines, log

    def read(self, name: str) -> bytes | None:
        """The file's bytes, or the kept document's, proved; None when the input has neither."""
        found, digest = super().read(name), self.lines.get(name)
        return found if found is not None or digest is None else self.log.read_document(digest)

    def exists(self, name: str) -> bool:
        """Whether the input has the file, or its document is kept."""
        digest = self.lines.get(name)
        return super().exists(name) or (digest is not None and self.log.document_kept(digest))

    def place(self, name: str) -> Path | None:
        """The file's path, or None where the log keeps it."""
        path = super().place(name)
        return path if path is not None and path.is_file() else None

    def names(self, folder: str) -> list[str]:
        """The names of what the input has directly in `folder`, sorted."""
        inside = f"{folder}/"
        lines = {one.removeprefix(inside) for one in self.lines if one.startswith(inside)}
        there = {*super().names(folder)}
        kept = {n for n in lines - there if "/" not in n and self.exists(f"{inside}{n}")}
        return sorted(there | kept)

    def written(self, folder: str) -> list[str]:
        """The names in `folder`; an input is written once, so none is newer than another."""
        return self.names(folder)


class KeptFiles:
    """A workspace store's files kept on the log, under their names in the workspace."""

    def __init__(self, workspace_id: str, prefix: str) -> None:
        """The workspace's kept files under `prefix`, the store's place in its folder."""
        self.workspace_id, self.prefix = workspace_id, prefix

    def read(self, name: str) -> bytes | None:
        """The file's bytes, proved, or None when it is not kept."""
        found: bytes | None = history_runtime.read_kept_file(
            self.workspace_id, f"{self.prefix}/{name}"
        )
        return found

    def exists(self, name: str) -> bool:
        """Whether the file is kept, its body unread."""
        return (
            history_runtime.kept_file_digest(self.workspace_id, f"{self.prefix}/{name}") is not None
        )

    def place(self, name: str) -> Path | None:
        """None: the log keeps it."""
        return None

    def write(self, name: str, data: bytes | memoryview) -> None:
        """Keep the bytes as the file on the log this process holds."""
        history_runtime.keep_workspace_file(self.workspace_id, f"{self.prefix}/{name}", data)

    def write_sealed(self, name: str, data: bytes | memoryview, *, about: str | None = None) -> str:
        """Keep the bytes as `write` does and return the digest the log's array door took. What
        the file is about is a second name of the same body, written in the same unit."""
        also = () if about is None else (f"{self.prefix}/{about_name(name, about)}",)
        digest: str = history_runtime.keep_workspace_file(
            self.workspace_id, f"{self.prefix}/{name}", data, also=also
        )
        return digest

    def names(self, folder: str) -> list[str]:
        """The names of the kept files directly in `folder`, sorted."""
        found: list[str] = history_runtime.kept_file_names(
            self.workspace_id, f"{self.prefix}/{folder}"
        )
        return found

    def about(self, folder: str, what: str) -> list[str]:
        """The names of the kept files of `folder` that were written about `what`, sorted."""
        return self.names(about_name(f"{folder}/", what).rstrip("/"))

    def written(self, folder: str) -> list[str]:
        """The names of the kept files directly in `folder`, by their newest write."""
        name = f"{self.prefix}/{folder}"
        found: list[str] = history_runtime.kept_file_names(self.workspace_id, name, by_write=True)
        return found

    def remove(self, name: str) -> None:
        """Remove the file on the log this process holds."""
        history_runtime.remove_workspace_file(self.workspace_id, f"{self.prefix}/{name}")


def about_name(name: str, what: str) -> str:
    """The second name of a kept file that is about `what`: in a folder of its own, by that."""
    folder, _, last = name.rpartition("/")
    return f"{folder}/{_OF}/{blake3_filename(what)}/{last}"


def staged(name: str) -> bool:
    """Whether a file's name is one a write stages beside its target."""
    return name.startswith(".") and name.endswith((".tmp", ".partial"))


def named_files(root: Path, place: Path, unmoved: Callable[[Path], bool]) -> NamedFiles:
    """The files of the store at `root`: a workspace's own, whose `place` in it this is, reads its
    kept files, unless its folder holds files the upgrade has not moved yet (`unmoved`); a
    frozen input's reads by the digests the input names; every other root reads its folder."""
    above = _above(root, place)
    if above is not None and (lines := _sealed_lines(above, place)) is not None:
        return SealedFiles(root, lines, history_runtime)
    workspace = above if above is not None and (above / MANIFEST).is_file() else None
    held = None if workspace is None else history_runtime.kept_file_workspace(workspace)
    if workspace is None or held is None:
        return FolderFiles(root)
    if not moved_onto_the_log(held, place) and unmoved(workspace):
        return FolderFiles(root)  # an earlier release's store keeps its folder until it is moved
    return KeptFiles(held, place.as_posix())


def _above(root: Path, place: Path) -> Path | None:
    """The folder whose store at `place` `root` is, or None when it is a store of its own."""
    held = root.parts[-len(place.parts) :] == place.parts
    return root.parents[len(place.parts) - 1] if held else None


def _sealed_lines(source: Path, place: Path) -> dict[str, str] | None:
    """The files of the store at `place` that a frozen input names, each with its digest, or None
    when `source` is no input's: an input stands under its binding's name, its document beside."""
    document = source.parent / "manifest.json"
    if source.name != "source" or document.parent.parent.name != "research-inputs":
        return None
    try:
        facts = document.stat()
    except FileNotFoundError:
        return None
    inside = f"{place.as_posix()}/"
    named = _named_by(document, facts.st_mtime_ns, facts.st_size)
    return {n.removeprefix(inside): d for n, d in named.items() if n.startswith(inside)}


@lru_cache(maxsize=32)
def _named_by(document: Path, _written: int, _size: int) -> dict[str, str]:
    """The files a binding's document names, read once while it stands as it was written."""
    return {name: digest for name, digest in json.loads(document.read_bytes())["files"]}


def moved_onto_the_log(held: str, place: Path) -> bool:
    """Whether a workspace's store was moved onto the log: its place is a kept entry itself."""
    return history_runtime.kept_file_digest(held, place.as_posix()) is not None


__all__ = [
    "FolderFiles",
    "KeptFiles",
    "NamedFiles",
    "SealedFiles",
    "about_name",
    "moved_onto_the_log",
    "named_files",
    "place_file",
    "staged",
]
