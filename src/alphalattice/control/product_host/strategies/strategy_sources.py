"""Where the research input a strategy was trained on stands: by the name its own book gives it.

Several strategies may be at work, and one may be replaced or removed after a day it decided. So
nothing here answers for a book that names no input, and no strategy's stands for another's.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Final

from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceManifest,
    read_research_workspace_manifest,
)
from alphalattice.control.product_host.research_authoring.factor_inputs import confined
from alphalattice.foundation.feature_engine.panels.sector_maps import named_map, sector_history
from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
    PortfolioDecisionCheckpoint,
    RunningBook,
)
from alphalattice.investment.portfolio_strategy_lab.policies.lifecycle_research import (
    ARTIFACT_KEY,
    CATEGORY,
    LifecyclePortfolioAuthority,
)
from alphalattice.investment.portfolio_strategy_lab.publication.artifacts import (
    PortfolioResearchArtifactStore,
)
from alphalattice.kernel.identity import blake3_filename, blake3_from_filename

NOT_KEPT: Final = "portfolio_application.saved_source_not_installed"
"""The workspace no longer keeps the input a book names."""


def installed_authority(
    workspace: Path, manifest: ResearchWorkspaceManifest, expected: str
) -> tuple[Path, LifecyclePortfolioAuthority] | None:
    """The lifecycle authority a book names and its artifact root, if one is kept. Several
    strategies may be installed, so a book is asked for by name and none stands for another.

    Args:
        workspace: The Host's workspace.
        manifest: Its research workspace manifest.
        expected: The authority the book names. One that is replaced or removed since still
            answers while its record stands in the workspace.

    Returns:
        The admitted artifact root and verified authority, or None when the workspace has
        installed none and keeps none of that name.

    Raises:
        ValueError: A bound path escapes the workspace, names another authority, or fails readback.
        OSError: The bound artifact cannot be read.
    """
    bound = bound_authorities(workspace, manifest)
    named = [path for path in bound if blake3_from_filename(path.stem) == expected]
    if found := next(iter(named or _kept_authorities(workspace, bound, expected)), None):
        return read_authority(found)
    if not bound:
        return None
    raise ValueError(NOT_KEPT)


def bound_authorities(workspace: Path, manifest: ResearchWorkspaceManifest) -> list[Path]:
    """The authorities the workspace has installed, in the order they are asked in."""
    references = (
        *(a for a in manifest.strategy_artifacts if a.artifact_key == ARTIFACT_KEY),
        *(v.artifact for v in manifest.research_strategies or ()),
    )
    return [confined(workspace, v.relative_path) for v in references]


def _kept_authorities(workspace: Path, bound: Sequence[Path], expected: str) -> list[Path]:
    """Where an authority nothing installs any more still stands, by its own name."""
    name = f"{blake3_filename(expected)}.json"
    inputs = workspace / "artifacts" / "research-strategy-inputs"
    prepared = sorted(inputs.iterdir()) if inputs.is_dir() else ()
    places = (
        *(path.with_name(name) for path in bound),
        *(one / "portfolio-strategy-lab" / CATEGORY / name for one in prepared),
    )
    return [path for path in places if path.is_file()]


def read_authority(path: Path) -> tuple[Path, LifecyclePortfolioAuthority]:
    """The verified authority at one of these places, with its artifact root."""
    digest = blake3_from_filename(path.stem)
    if (
        digest is None
        or path.suffix != ".json"
        or path.parent.name != CATEGORY
        or path.parent.parent.name != "portfolio-strategy-lab"
    ):
        raise ValueError("portfolio_application.lifecycle_manifest_path_invalid")
    return path.parents[2], PortfolioResearchArtifactStore(path.parents[2]).load(
        category=CATEGORY,
        content_hash=digest,
        model=LifecyclePortfolioAuthority,
        identity_field="authority_hash",
    )


def made_from(running: RunningBook) -> str | None:
    """The authority a running book's own strategy was trained on, as its checkpoint says it; None
    for a file's, which was trained on none."""
    if not isinstance(running, PortfolioDecisionCheckpoint):
        return None
    source: str = running.package.score_source("HISTORICAL_ARRAY_REPLAY").evidence_identity_hash
    return source


def trained_sectors(workspace: Path, running: RunningBook, day: date) -> Mapping[str, str]:
    """The Sector of each name on `day` as a running book's own strategy was trained on; none for
    a file's book, or where that record is no longer kept."""
    if (source := made_from(running)) is None:
        return {}
    try:
        manifest = read_research_workspace_manifest(workspace)
        if (found := installed_authority(workspace, manifest, source)) is None:
            return {}
        root, authority = found
        classification = named_map(workspace, authority.sector_map_hash, root=root)
        history = sector_history(workspace, classification.sector_revision)
    except (ValueError, OSError):
        return {}
    known: Mapping[str, str] = history.at(day)
    return known
