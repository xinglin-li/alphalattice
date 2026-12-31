"""The Sector history an Alpha study reads, from what its workspace took."""

from __future__ import annotations

from pathlib import Path

from alphalattice.capabilities.quant.sector_history import SectorHistory
from alphalattice.control.workspace_runtime.artifacts import ArtifactResolver
from alphalattice.foundation.feature_engine.panels.sector_maps import sector_history


def load_sector_history(*, resolver: ArtifactResolver, sector_revision: str) -> SectorHistory:
    """The Sector each session reads as of one published revision.

    Args:
        resolver: The workspace's artifacts.
        sector_revision: The revision the Panel's lineage names.

    Returns:
        The history: the revision's own sectors, and each change from the session it holds from.

    Raises:
        ValueError: `alpha_research.current_sector_map_unavailable` when no list here took the
            revision, or its map is not kept.
    """
    try:
        found: SectorHistory = sector_history(Path(resolver.root).parent, sector_revision)
    except ValueError as error:
        raise ValueError("alpha_research.current_sector_map_unavailable") from error
    return found


__all__ = [
    "load_sector_history",
]
