"""Read the Sector revision written by the workspace fixture."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from tests.researcher_methodology_surface.real_workspace import RealRiskWorkspace


def _sector_revision(workspace: RealRiskWorkspace) -> str:
    from alphalattice.foundation.feature_engine.panels.sector_maps import sector_revisions

    taken = sector_revisions(workspace.artifact_root.parent)
    assert taken, "the shared workspace takes its sectors into use"
    return taken[0]
