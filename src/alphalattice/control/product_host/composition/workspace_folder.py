"""Whether a folder can become a research workspace, answerable before a Host's libraries load."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Final

from alphalattice.capabilities.domain_contracts.project_layout import WorkspaceDataRootRefusal

RESEARCH_WORKSPACE_MANIFEST_NAME: Final = "research-workspace.json"


def read_research_workspace_document(workspace: Path) -> Any:
    """Read the manifest bytes at the workspace boundary without loading Host libraries."""
    return json.loads((workspace.resolve() / RESEARCH_WORKSPACE_MANIFEST_NAME).read_text("utf-8"))


def recorded_data_root(workspace: Path) -> str | None:
    """Read the launch location from an existing manifest."""
    try:
        document = read_research_workspace_document(workspace)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        raise WorkspaceDataRootRefusal("research_workspace.manifest_unreadable", None) from error
    if not isinstance(document, dict):
        raise WorkspaceDataRootRefusal("research_workspace.manifest_unreadable", None)
    root = document.get("data_root")
    if root is not None and not isinstance(root, str):
        raise WorkspaceDataRootRefusal("research_workspace.manifest_unreadable", None)
    return root


def holds_foreign_files(workspace: Path) -> bool:
    """Whether a folder with no manifest holds anything that bars making it a workspace."""
    root = workspace.resolve()
    if (root / RESEARCH_WORKSPACE_MANIFEST_NAME).exists() or not root.is_dir():
        return False
    pending = [root]
    while pending:
        for p in pending.pop().iterdir():
            if p.name == ".alphalattice-writer.lock" and p.parent == root:
                continue
            if p.is_symlink() or p.is_junction() or not p.is_dir():
                return True
            pending.append(p)
    return False
