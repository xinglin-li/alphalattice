"""One list's sectors taken into use, and read back as the revision they are."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.control.workspace_runtime.mutation_gate import WorkspaceMutationGate
from alphalattice.foundation.feature_engine.storage.repositories import FeatureStateRepository
from alphalattice.foundation.market_data_ops.sources.manifest import UniverseManifest


class SectorRevisionMapActivationCoordinator:
    """Take a complete set of sectors into use under the workspace's one writer."""

    def __init__(
        self, *, store: FeatureStateRepository, mutation_gate: WorkspaceMutationGate
    ) -> None:
        """Bind the store and the gate its writes pass."""
        self._store = store
        self._mutation_gate = mutation_gate

    def activate(
        self,
        *,
        manifest: UniverseManifest,
        observations: Sequence[Mapping[str, object]],
        observed_at: datetime,
    ) -> tuple[str, bool, str]:
        """Take the answers a refresh was given; one with no evidence of its own is evidenced by
        its payload. Returns the revision, whether a payload changed and the store's receipt."""
        revision, changed, receipt, _effective = self._mutation_gate.run(
            self._store.activate_sector_revision,
            manifest=manifest,
            observations=tuple(
                {**item, "evidence_hash": item.get("evidence_hash") or _evidence(item)}
                for item in observations
            ),
            observed_at=observed_at,
        )
        self._read_back(manifest, revision)
        return revision, changed, receipt

    def bind_to_manifest(
        self, manifest: UniverseManifest, observed_at: datetime
    ) -> tuple[str, str] | None:
        """Take the sectors in use again for a list derived from the one that took them.

        A revision is of one list; the derived one takes it at ``observed_at``, its update's hour.
        None when they cannot be carried, which is the repository's own answer and not a failure.
        """
        bound: tuple[str, str] | None = self._mutation_gate.run(
            self._store.bind_current_sector_evidence_to_manifest, manifest, observed_at
        )
        if bound is None:
            return None
        self._read_back(manifest, bound[0])
        return bound

    def _read_back(self, manifest: UniverseManifest, revision: str) -> None:
        state = self._store.current_sector_state(manifest)
        if state is None or state.sector_revision != revision:
            raise ValueError("feature_closure.sector_map_capture_failed")


def _evidence(item: Mapping[str, object]) -> str:
    said = {
        "source": "YAHOO_CURRENT_SECTOR",
        "payload": item["payload_hash"],
        "symbol": item["provider_symbol"],
    }
    return str(canonical_hash(said))


__all__ = ["SectorRevisionMapActivationCoordinator"]
