"""Folder identity, stable shared-file reads, and first-start input comparison."""

from __future__ import annotations

from pathlib import Path

from alphalattice.control.product_host.composition.research_workspace import named_workspace_id
from alphalattice.foundation.data_layer.upgrade import InputStamp
from alphalattice.kernel.identity import FileDigestTrust, Stamp


def _examined(workspace: Path) -> list[object]:
    """Use the workspace ID and the folder identity for restores and manifest-less opens."""
    folder = workspace.stat()
    return [named_workspace_id(workspace), folder.st_dev, folder.st_ino]


def _shared_content(path: Path, stamp: Stamp) -> str:
    """A hard link can change the file's change clock without touching its bytes."""
    with path.open("rb") as stream:
        digest = FileDigestTrust.fresh_digest(path, handle=stream)
        if FileDigestTrust.stamp(path, handle=stream) != stamp:
            raise OSError(f"Upgrade input changed while being read: {path}")
    return digest


def _same_inputs(previous: InputStamp | None, current: InputStamp) -> bool:
    if previous is None or previous["basis"] != current["basis"]:
        return False
    older, files = previous["files"], current["files"]
    if older.keys() != files.keys():
        return False
    for path, stamp in files.items():
        prior = older[path]
        if prior == stamp:
            continue
        if (
            stamp["content"] is None
            or prior["content"] != stamp["content"]
            or prior["linked"] != stamp["linked"]
            or prior["metadata"][:-1] != stamp["metadata"][:-1]
        ):
            return False
    return True
