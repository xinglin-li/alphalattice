"""What a clean-up of a workspace's old Panel files left: whether each published Panel's stand.

What was measured of a Panel's factors is kept for good, a row of the lake at a time, so there is
nothing of it to clean up.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import cast

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.control.workspace_runtime.artifacts import ArtifactResolver
from alphalattice.foundation.data_layer.panel_storage import panel_snapshot_missing_files
from alphalattice.foundation.data_layer.panels import ACTIVE, AVAILABLE
from alphalattice.foundation.market_data_ops.storage import world_reads
from alphalattice.kernel.clock import observation_time
from alphalattice.kernel.identity import blake3_from_filename, read_sealed


def _index(digest: str) -> Callable[[object], bool]:
    """Whether an availability index is the one its file's name digests: its index_hash is that
    digest, the canonical hash of the rest of the index."""
    return lambda body: (
        isinstance(body, dict)
        and body.get("index_hash") == digest
        and canonical_hash({k: v for k, v in body.items() if k != "index_hash"}) == digest
    )


class PanelRetentionResidueOwner:
    """Say of each published Panel whether its files stand, once an approved plan let some go."""

    def __init__(self, *, workspace: Path, resolver: ArtifactResolver) -> None:
        """Locate the Panels of the selected workspace."""
        self.workspace = workspace.resolve()
        self.resolver = resolver

    def reconcile_physical_availability(self) -> None:
        """Tell what is found of each snapshot's files, where the log says otherwise.

        Raises:
            ValueError: The files of a Panel to be read are gone; nothing is told.
        """
        panels = world_reads.panels(self.workspace / "market-data.duckdb")
        evicted = self._evicted_paths()
        found = []
        for one in panels.snapshots():
            files, plan_hash = self._classify_snapshot(
                snapshot_hash=one["snapshot_hash"],
                manifest_uri=one["manifest_uri"],
                evicted=evicted,
            )
            if one["state"] == ACTIVE and files != AVAILABLE:
                raise ValueError("storage.eviction_readback_failed")
            if (files, plan_hash) != (one["files"], one["eviction_plan_hash"]):
                found.append((one["snapshot_hash"], files, plan_hash))
        if found:
            with panels.telling() as telling:
                for snapshot_hash, files, plan_hash in found:
                    telling.checked(snapshot_hash, files, plan_hash, observation_time())

    def _classify_snapshot(
        self,
        *,
        snapshot_hash: str,
        manifest_uri: str,
        evicted: dict[Path, str],
    ) -> tuple[str, str | None]:
        missing = panel_snapshot_missing_files(
            self.resolver, snapshot_hash=snapshot_hash, manifest_uri=manifest_uri
        )
        if not missing:
            return AVAILABLE, None
        plans = {evicted[path] for path in missing if path in evicted}
        if all(path in evicted for path in missing) and len(plans) == 1:
            return "EVICTED_BY_RETENTION", plans.pop()
        return "MISSING_OR_TAMPERED", None

    def _evicted_paths(self) -> dict[Path, str]:
        values: dict[Path, str] = {}
        root = self.workspace / "artifacts" / "storage-governance" / "availability"
        for path in sorted(root.glob("*.json")) if root.is_dir() else ():
            named = blake3_from_filename(path.stem)
            payload = None if named is None else read_sealed(path, named, json.loads, _index(named))
            if payload is None:  # an availability index its name does not prove claims nothing
                continue
            plan_hash = str(payload.get("eviction_plan_hash", ""))
            for entry in cast(list[dict[str, object]], payload.get("entries", [])):
                if entry.get("availability") != "EVICTED_BY_RETENTION":
                    continue
                target = (self.workspace / str(entry["relative_path"])).resolve()
                values[target] = plan_hash
        return values


__all__ = ["PanelRetentionResidueOwner"]
