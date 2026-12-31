"""Where a Panel closure root's files are: its folder, or its workspace's kept files on the log.

A workspace's own closure root (`artifacts/feature-panel/closure`) moves onto the log at the
upgrade (`closure_upgrade_family`): every file, byte for byte, under its name in the workspace
(`kept_files`), in the folder's write order, and last the root's own kept entry (`MOVED`), its
durable cutover. From then on the closure store, the Feature ledger and the logical identity read
and write it there. A closure root anywhere else (a published output's, or one outside any
workspace) keeps its folder.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, Final

from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.named_files import (
    NamedFiles,
    moved_onto_the_log,
    named_files,
    staged,
)
from alphalattice.foundation.data_layer.upgrade import PROGRESS, Family, workspace_files
from alphalattice.kernel.files import path_spelling, resolved_path

CLOSURE: Final = Path("artifacts", "feature-panel", "closure")
"""A workspace's own closure root, under its folder."""
MOVED: Final = CLOSURE.as_posix()
"""The closure root's own kept entry, kept after its last file: the durable cutover. No closure file
has this name, since each lies under the root; a copy carries it with the files, and its event on
the copy's log precedes any upgrade run there."""


def closure_files(root: Path) -> NamedFiles:
    """The files of the closure root `root`: a workspace's own root reads its kept files, unless
    its folder holds a closure the upgrade has not moved yet (`MOVED`); every other root reads its
    folder. A new workspace, its folder empty, starts on the log."""
    return named_files(root, CLOSURE, _unmoved)


def _moved(held: str) -> bool:
    """Whether the workspace's closure was moved onto the log: its cutover is kept."""
    return moved_onto_the_log(held, CLOSURE)


def _moved_by(runner: Any, held: str) -> bool:
    """Whether `runner`'s run moved the workspace's closure: its cutover's event on this log
    follows the run's durable start (`upgrade.progress` `started`), which a resumed run keeps.
    A cutover carried by a copy, or moved by an earlier run, precedes it. A run with no start
    recorded (a family driven outside the runner) owns every cutover."""
    import alphalattice.foundation.data_layer.kept_files as kept_files  # lazy: the array door

    started = runner.log.read(
        "SELECT min(seq) FROM event WHERE type = ? AND subject_id = ?"
        " AND json_extract(attrs, '$.kind') = 'started'",
        (PROGRESS, runner.subject),
    )
    moved = runner.log.read(
        "SELECT max(seq) FROM event WHERE type = ? AND subject_id = ?",
        (kept_files.EVENT, kept_files.subject(held, MOVED)),
    )
    return started[0][0] is None or (moved[0][0] is not None and moved[0][0] > started[0][0])


def _root(workspace: Path) -> Path | None:
    """The workspace's closure root, None when it has none. The root and each folder from the
    workspace down to it must be the workspace's own: one that is a link, or resolves outside the
    workspace, is refused by name, as `workspace_files` refuses a linked directory."""
    where = workspace
    for part in CLOSURE.parts:
        where = where / part
        if where.is_symlink() or where.is_junction():
            raise ValueError(f"workspace closure root is an alias: {where}")
        if not where.is_dir():
            return None
    if not resolved_path(where).is_relative_to(resolved_path(workspace)):
        raise ValueError(f"workspace closure root is an alias: {where}")
    return where


def _members(workspace: Path) -> Iterator[tuple[Path, Path]]:
    """The closure root's files, each with the root, a staged file none. A file that is a link, or
    resolves outside the root, is refused by name: its bytes are not the workspace's."""
    root = _root(workspace)
    if root is None:
        return
    inside = root.resolve()
    for path in workspace_files(root):
        if staged(path.name):
            continue
        if (
            path.is_symlink()
            or path.is_junction()
            or not resolved_path(path).is_relative_to(path_spelling(inside))
        ):
            raise ValueError(f"workspace closure file is an alias: {path}")
        yield root, path


def _unmoved(workspace: Path) -> bool:
    """Whether the workspace's folder holds any closure file, read up to the first one."""
    return next(_members(workspace), None) is not None


def _folder(workspace: Path) -> dict[str, Path]:
    """The workspace closure folder's files, by their names in the workspace, in their write order
    (`FolderFiles.written`'s)."""
    found = [
        (path.stat().st_mtime_ns, (CLOSURE / path.relative_to(root)).as_posix(), path)
        for root, path in _members(workspace)
    ]
    return {name: path for _written, name, path in sorted(found)}


def _kept(held: str) -> dict[str, str]:
    """The workspace's kept closure files, by their names in the workspace: their digests, in the
    order of their newest writes."""
    inside = f"{CLOSURE.as_posix()}/"
    return {n: d for n, d in history.kept_files_held(held).items() if n.startswith(inside)}


def _in_order(folder: dict[str, Path], kept: dict[str, str]) -> bool:
    """Whether each closure folder lists its files in the same write order on the log as in the
    workspace (`NamedFiles.written`), so the newest file of a folder stays its newest."""

    def by_parent(names: list[str]) -> dict[str, list[str]]:
        found: dict[str, list[str]] = {}
        for name in names:
            found.setdefault(name.rpartition("/")[0], []).append(name)
        return found

    return by_parent(list(folder)) == by_parent(list(kept))


def closure_upgrade_family(holder: Callable[[Path], str | None]) -> Family:
    """The upgrade's move of each workspace's closure folder onto the log: every file kept with
    its workspace (`holder` names its id) in its write order, then its cutover (`MOVED`), the
    folder left as it is. A workspace already moved (by an earlier run, or carried by a copy), or
    whose empty folder holds nothing to move, is not touched, so a later run that includes it
    keeps what was written since. Its ALL EQUAL reads every file this run moved (`_moved_by`)
    back from the log against its bytes, in the folder's write order, and the log holds no other;
    a resumed run checks its own moves again."""

    def step(runner: Any) -> None:
        for workspace in runner.workspaces:
            held = history.workspace_on_log(
                workspace, workspace.name, holder(workspace), runner.root
            )
            folder = _folder(workspace)
            if _moved(held) or not folder:
                continue
            for name, path in folder.items():
                history.keep_workspace_file(
                    held, name, path.read_bytes(), durable=False, rewrite=True
                )
            for name in _kept(held).keys() - folder.keys():  # an earlier step's, gone since
                history.remove_workspace_file(held, name)
            cutover = {"files": len(folder), "store": "panel-closure"}
            history.keep_workspace_file(held, MOVED, json.dumps(cutover).encode(), durable=False)
            runner.log.flush()

    def verify(runner: Any) -> bool:
        for workspace in runner.workspaces:
            held = history.kept_file_workspace(workspace)
            folder = _folder(workspace)
            if held is None or not _moved(held):
                if folder:
                    return False
                continue
            if not _moved_by(runner, held):  # carried, or an earlier run's: current since
                continue
            kept = _kept(held)
            if sorted(kept) != sorted(folder) or not _in_order(folder, kept):
                return False
            for name, path in folder.items():
                if history.read_kept_file(held, name) != path.read_bytes():
                    return False
        return True

    def holds(workspace: Path) -> bool:
        if not _folder(workspace):  # every member, so a linked one is refused here
            return False
        held = history.kept_file_workspace(workspace)
        return held is None or not _moved(held)

    return Family("panel-closure", step, verify, holds)
