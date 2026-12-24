"""Sealed workspaces and frame assertions for tests of report writers."""

import json
from pathlib import Path

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.domain_contracts.page_frame import TRYOUT_LABEL
from alphalattice.capabilities.domain_contracts.project_layout import (
    RESEARCH_WORKSPACE_MANIFEST_NAME,
    WorkspacePurpose,
)


def report_workspace(
    workspace: Path, purpose: WorkspacePurpose = "RESEARCH", *, workspace_id: str | None = None
) -> Path:
    """Supply the minimal retained manifest wire for a synthetic report fixture."""
    path = workspace / RESEARCH_WORKSPACE_MANIFEST_NAME
    if not path.is_file():
        document = {
            "kind": "ResearchWorkspaceManifest",
            "manifest_schema": "research-workspace-manifest-v2",
            "workspace_id": workspace_id or workspace.name,
            "strategy_installation": "NOT_INSTALLED",
            "strategy_artifacts": [],
            **({"purpose": purpose} if purpose == "TRYOUT" else {}),
        }
        workspace.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({**document, "manifest_hash": canonical_hash(document)}), encoding="utf-8"
        )
    return workspace


def assert_tryout_page(page: str) -> None:
    assert f"<title>{TRYOUT_LABEL}" in page
    assert f'<aside id="tryout-banner" role="note"><strong>{TRYOUT_LABEL}</strong></aside>' in page
    assert page.count('id="tryout-banner"') == 1
