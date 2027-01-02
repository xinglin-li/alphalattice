"""Workspace selection, backup estimates, and new or recorded first-start upgrade plans."""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.control.product_host.composition.research_workspace import (
    RESEARCH_WORKSPACE_MANIFEST_NAME,
    named_workspace_id,
)
from alphalattice.control.product_host.storage.backup import (
    WorkspaceBackupError,
    WorkspaceBackups,
    default_backup_root,
    folder_bytes,
)
from alphalattice.control.workspace_runtime.storage.capacity import FREE_FLOOR_BYTES
from alphalattice.foundation.data_layer.backup import TAKEN, UPGRADE, verify_data_root
from alphalattice.foundation.data_layer.log import HostLog
from alphalattice.foundation.data_layer.upgrade import Family


def candidates(workspace: Path) -> tuple[Path, ...]:
    """The started workspace and its project's `workspaces/*`, whose old data a plan may name."""
    started = workspace.resolve()
    found = {started}
    if started.parent.name == "workspaces":
        found |= {
            path.resolve()
            for path in started.parent.iterdir()
            if path.is_dir()
            and not path.is_symlink()
            and (path / RESEARCH_WORKSPACE_MANIFEST_NAME).is_file()
        }
    return tuple(sorted(found))


@dataclass(frozen=True)
class Plan:
    """One upgrade run to acknowledge: its subject, workspaces, families and backups."""

    subject: str
    workspaces: tuple[Path, ...]
    families: tuple[str, ...]
    backups: tuple[dict[str, Any], ...]
    refusal: str | None = None
    recorded: bool = False

    @property
    def plan_hash(self) -> str:
        """What the person acknowledges, and what a resumed start shows again: the run, its
        workspaces and families, and the repository of each backup it keeps. The generation a
        backup gets once written, and the estimates, are left out of it."""
        kept = [{k: b.get(k) for k in ("kind", "workspace", "repository")} for b in self.backups]
        return str(
            canonical_hash(
                {
                    "subject": self.subject,
                    "workspaces": [str(path) for path in self.workspaces],
                    "families": list(self.families),
                    "backups": kept,
                }
            )
        )


def _free(path: Path) -> int:
    while not path.exists():
        path = path.parent
    return shutil.disk_usage(path).free


def _machine_backup(root: Path, written: int, *, repository: Path | None = None) -> dict[str, Any]:
    """The latest generation an upgrade made if it holds the current head, else a new one's place:
    no later backup removes an upgrade's."""
    repository = default_backup_root("machine") if repository is None else repository
    generations = repository / "generations"
    named = os.listdir(generations) if generations.is_dir() else []
    latest = max(
        (generations / n for n in named if n.startswith(UPGRADE) and (generations / n).is_dir()),
        key=lambda p: p.stat().st_mtime,
        default=None,
    )
    if latest is not None:
        try:
            verify_data_root(latest, source=root)
            return {"kind": "machine", "repository": str(repository), "generation": str(latest)}
        except DataError:
            pass
    estimate = sum(folder_bytes(root / one) for one in TAKEN if (root / one).is_dir())
    return {
        "kind": "machine",
        "repository": str(repository),
        "generation": None,
        "bytes": estimate,
        "free_after": _free(repository) - written - estimate,
    }


def _workspace_backup(workspace: Path, written: int, log: HostLog) -> dict[str, Any]:
    """The workspace's latest generation if it holds the workspace now, else a new one's place."""
    backups = WorkspaceBackups(workspace, workspace_id=str(named_workspace_id(workspace)))
    row = {"kind": "workspace", "workspace": str(workspace), "repository": str(backups.root)}
    try:
        return row | {"generation": backups.verify(current=True).generation_hash}
    except WorkspaceBackupError:
        estimate = backups.bytes_at_most(log)
        return row | {
            "generation": None,
            "bytes": estimate,
            "free_after": _free(backups.root) - written - estimate,
        }


def plan(
    subject: str,
    workspaces: tuple[Path, ...],
    families: tuple[Family, ...],
    root: Path,
    log: HostLog,
) -> Plan:
    """A new run's plan; it refuses, before any write, a backup that would cross the free floor.

    Each estimate counts the bytes the plan's earlier backups write, as if on one volume."""
    backups: list[dict[str, Any]] = [_machine_backup(root, 0)]
    for workspace in workspaces:
        written = sum(b.get("bytes", 0) for b in backups)
        backups.append(_workspace_backup(workspace, written, log))
    short = [
        b["repository"] for b in backups if b.get("free_after", FREE_FLOOR_BYTES) < FREE_FLOOR_BYTES
    ]
    refusal = (
        "Writing this upgrade's backups would leave less than "
        f"{FREE_FLOOR_BYTES >> 20} MiB free at {', '.join(short)}; free space there and "
        "start the Host again."
        if short
        else None
    )
    names = tuple(family.name for family in families)
    return Plan(subject, workspaces, names, tuple(backups), refusal)


def recorded(subject: str, started: dict[str, Any]) -> Plan:
    """A started run's plan, as its `started` progress recorded it."""
    rows, machine = started["backups"]["workspaces"], started["backups"]["machine"]["generation"]
    backups = (
        {
            "kind": "machine",
            "repository": str(Path(machine).parent.parent),  # <repository>/generations/<id>
            "generation": machine,
        },
        *(
            {
                "kind": "workspace",
                "workspace": r["workspace"],
                "repository": r["root"],
                "generation": r["generation"],
            }
            for r in rows
        ),
    )
    workspaces = tuple(Path(r["workspace"]) for r in rows)
    return Plan(subject, workspaces, tuple(started["families"]), backups, recorded=True)
