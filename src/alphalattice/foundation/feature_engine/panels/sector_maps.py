"""The sectors one revision names, worked out from what the workspace took and the lake holds.

A revision is the identity of one list's answers, so the event that a list took them, and the rows
it names, give the same map wherever it is asked, with the same hash. One an earlier release took
is told without its answers: that release sealed the map in a file, and it is read there.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Final

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.quant.sector_history import SectorHistory
from alphalattice.control.workspace_runtime.artifacts import ArtifactResolver
from alphalattice.control.workspace_runtime.database import WORKSPACE_MARKET_DATA_DATABASE_FILENAME
from alphalattice.foundation.feature_engine.panels.closure_artifacts import (
    PanelClosureArtifactStore,
)
from alphalattice.foundation.feature_engine.panels.closure_contracts import (
    SectorRevisionEntry,
    SectorRevisionMap,
)
from alphalattice.foundation.feature_engine.panels.feature_closure_ledger import identified
from alphalattice.foundation.market_data_ops.returns.sector_revision_identity import (
    sector_revision_hash,
)
from alphalattice.foundation.market_data_ops.storage import (
    company_sectors,
    sector_readings,
    world_reads,
)

UNCLASSIFIED: Final = "SECTOR_NOT_HELD"
"""The group of the companies whose sector is not held, in a map made for companies by name."""
ABSENT = "feature_closure.sector_map_capture_failed"
_CATEGORY = "sector-maps"


def sector_map(workspace: Path, sector_revision: str) -> SectorRevisionMap:
    """The map of one revision the workspace took, or a research input taken from it.

    Raises:
        ValueError: `feature_closure.sector_map_capture_failed` where neither its answers nor one
            sealed map of it is kept.
    """
    worked_out = _worked_out(workspace, sector_revision)
    if worked_out is not None:
        return worked_out
    sealed = {
        one.map_hash: one
        for store in _sealed(workspace)
        for one in store.find_models(
            category=_CATEGORY,
            model=SectorRevisionMap,
            matches=lambda one: one.sector_revision == sector_revision,
        )
    }
    if len(sealed) != 1:
        raise ValueError(ABSENT)
    return sealed.popitem()[1]


def named_map(workspace: Path, map_hash: str, *, root: Path) -> SectorRevisionMap:
    """The map a sealed book or a Panel's binding names by its hash.

    Args:
        workspace: The workspace whose lists took the sectors.
        map_hash: The map's identity.
        root: The artifacts the name was read from, where an earlier release sealed the map.

    Raises:
        ValueError: `feature_closure.sector_map_capture_failed` where no map kept has that hash.
    """
    for store in _sealed(workspace, root):
        if store.holds(_CATEGORY, map_hash):
            return store.load_model(
                category=_CATEGORY, content_hash=map_hash, model=SectorRevisionMap
            )
    for sector_revision in sector_revisions(workspace):
        found = _worked_out(workspace, sector_revision)
        if found is not None and found.map_hash == map_hash:
            return found
    raise ValueError(ABSENT)


def sector_history(workspace: Path, sector_revision: str) -> SectorHistory:
    """The Sector each session reads as of one revision, over its own listings: what had been said
    of them by the time the list last took it, each change from the session it holds from.

    Raises:
        ValueError: `feature_closure.sector_map_capture_failed` where no list here took it, or
            its map is not kept.
    """
    database, listed = _database(workspace), sector_map(workspace, sector_revision)
    current = {entry.listing_id: entry.sector_name for entry in listed.entries}
    try:
        take = sector_readings.take_of(database, sector_revision)
        if take is None:
            raise ValueError(ABSENT)
        said = company_sectors.at(database, tuple(current), [take.read_us])[take.read_us]
    except DataError as error:
        raise ValueError(ABSENT) from error
    return SectorHistory(
        current_revision=sector_revision, current=current, reclassifications=tuple(said.changes)
    )


def sectors_of(
    workspace: Path,
    listings: Sequence[str],
    *,
    manifest_revision: str,
    known_us: int = world_reads.LATEST,
) -> tuple[SectorRevisionMap, SectorHistory]:
    """The sectors of these companies and their changes, by what had last been said of each at a
    moment, whichever list took it and whether one took them all at once. The companies of which
    nothing was held stand together under `UNCLASSIFIED`, one whose sector was withdrawn from the
    session it was withdrawn on.

    Raises:
        DataError: `strategy_days.sector_not_kept` names a company of which it is known only that
            something had been said.
    """
    database = _database(workspace)
    said = company_sectors.at(database, listings, [known_us])[known_us]
    said.history(frozenset(listings))  # refuses one whose sector then was not kept
    standing = company_sectors.standing(database, listings, until=known_us)
    current = {one: said.current.get(one) or UNCLASSIFIED for one in sorted(listings)}
    entries = []
    for listing, sector in current.items():
        if sector == UNCLASSIFIED:
            absent = manifest_revision  # the list as it stands, which names no sector of it
            answer = ("NONE", listing, sector, None, absent, absent)
        else:
            of = standing[listing]
            payload = of["payload_hash"] or manifest_revision
            symbol, evidence = of["source_symbol"] or listing, of["evidence_hash"] or payload
            answer = (of["scheme"], symbol, sector, of["sector_key"], payload, evidence)
        names = ("provider", "provider_symbol", "sector_name", "sector_key")
        told = dict(zip((*names, "payload_hash", "evidence_hash"), answer, strict=True))
        entries.append(SectorRevisionEntry(listing_id=listing, **told))
    revision = sector_revision_hash(
        manifest_revision=manifest_revision,
        observations=[one.model_dump(mode="python") for one in entries],
    )
    values = {
        "manifest_revision": manifest_revision,
        "sector_revision": revision,
        "entries": tuple(entries),
    }
    changes = (
        replace(
            one,
            prior_sector=one.prior_sector or UNCLASSIFIED,
            sector=one.sector or UNCLASSIFIED,
        )
        for one in said.changes
    )
    history = SectorHistory(
        current_revision=revision,
        current=current,
        reclassifications=tuple(
            sorted(changes, key=lambda one: (one.effective_session, one.listing_id))
        ),
    )
    return identified(SectorRevisionMap, values, "map_hash"), history


def sector_revisions(workspace: Path) -> list[str]:
    """Every revision the workspace's lists took, newest first."""
    return sector_readings.revisions(_database(workspace))


def _database(workspace: Path) -> Path:
    return workspace / WORKSPACE_MARKET_DATA_DATABASE_FILENAME


def _sealed(workspace: Path, *roots: Path) -> list[PanelClosureArtifactStore]:
    """Where an earlier release may have sealed a map: these artifacts, the workspace's own, and
    those of the workspace a research input was taken from."""
    home = world_reads.home(_database(workspace)) or workspace
    held = dict.fromkeys((*roots, workspace / "artifacts", home / "artifacts"))
    return [PanelClosureArtifactStore(ArtifactResolver(root)) for root in held]


def _worked_out(workspace: Path, sector_revision: str) -> SectorRevisionMap | None:
    """The map of the answers the list took; None where they were not told, or not all."""
    try:
        take = sector_readings.take_of(_database(workspace), sector_revision)
    except DataError as error:
        raise ValueError(ABSENT) from error
    if take is None or not take.answers:
        return None
    entries = tuple(
        SectorRevisionEntry(**one.observation(listing))
        for listing, one in sorted(take.answers.items())
    )
    observations = [one.model_dump(mode="python") for one in entries]
    if sector_revision != sector_revision_hash(
        manifest_revision=take.manifest_revision, observations=observations
    ):
        return None
    values = {
        "manifest_revision": take.manifest_revision,
        "sector_revision": sector_revision,
        "entries": entries,
    }
    return identified(SectorRevisionMap, values, "map_hash")


__all__ = [
    "UNCLASSIFIED",
    "named_map",
    "sector_history",
    "sector_map",
    "sector_revisions",
    "sectors_of",
]
