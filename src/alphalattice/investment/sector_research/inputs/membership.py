"""Sector membership resolution, read by the Desk that owns Sector state.

Alpha keeps its own reader for its own residualization; this one is not a shim
around it -- importing Alpha from here would close the ``alpha_research ->
sector_research`` edge Gate C created into a cycle. Both Desks read the same
lookup of what the workspace took, so the two readers cannot disagree about content,
only about who is asking.
"""

from __future__ import annotations

from pathlib import Path

from alphalattice.capabilities.quant.sector_history import SectorHistory
from alphalattice.control.workspace_runtime.artifacts import ArtifactResolver
from alphalattice.foundation.feature_engine.panels.sector_maps import sector_history

from ..contracts import SectorResearchError


def load_sector_membership(*, resolver: ArtifactResolver, sector_revision: str) -> SectorHistory:
    """Resolve one published sector revision to the Sector each session reads.

    The history adds to the revision's own sectors each change said of its companies by the
    time the list last took it, from the session it holds from; as a mapping it is the
    revision's own classification.

    Args:
        resolver: The artifacts of the workspace, or of the research input, that is read.
        sector_revision: Exact requested classification revision.

    Returns:
        The revision's classification, with each change from its session.

    Raises:
        SectorResearchError: No list here took the revision, or its map is not
            kept.
    """
    try:
        found: SectorHistory = sector_history(Path(resolver.root).parent, sector_revision)
    except ValueError as error:
        raise SectorResearchError("sector_research.sector_membership_unavailable") from error
    return found


__all__ = ["load_sector_membership"]
