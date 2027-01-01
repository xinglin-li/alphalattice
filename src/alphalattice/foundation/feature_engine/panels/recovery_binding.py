"""Publish a recovery sidecar before a Panel snapshot becomes operational."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path

from alphalattice.control.workspace_runtime.artifacts import ArtifactResolver
from alphalattice.foundation.data_layer.panel_storage import open_panel_manifest_parts
from alphalattice.foundation.feature_engine.panels.feature_closure_contracts import (
    PanelRecoveryClosureBinding,
)
from alphalattice.foundation.feature_engine.panels.feature_closure_ledger import (
    FeatureClosureLedger,
    identified,
)
from alphalattice.foundation.feature_engine.panels.sector_maps import sector_map


class PanelRecoveryBindingPublisher:
    """Bind a Panel snapshot to exact Feature closure and sector evidence."""

    def __init__(self, *, ledger: FeatureClosureLedger, resolver: ArtifactResolver) -> None:
        """Bind the closure ledger and artifact resolver used for publication."""
        self._ledger = ledger
        self._resolver = resolver

    def publish(
        self,
        *,
        snapshot_hash: str,
        panel_content_hash: str,
        panel_binding_hash: str,
        catalog_hash: str,
        sector_revision: str,
        listing_ids: Sequence[str],
        factor_ids: Sequence[str],
        chunks: Sequence[Mapping[str, object]],
        panel_source_state_hash: str,
    ) -> PanelRecoveryClosureBinding:
        """Seal and verify a Panel's exact closure and sector binding.

        Resolve each chunk to derive the session axis, then publish the
        binding through the ledger and read it back before returning. The
        factor rows it was made of are bound by ``panel_source_state_hash``.
        """
        sectors = sector_map(Path(self._resolver.root).parent, sector_revision)
        sessions: set[date] = set()
        for part in open_panel_manifest_parts(self._resolver, chunks):
            session_column = part.rows(["session_date"])["session_date"]
            sessions.update(session_column.unique().to_pylist())
        binding = identified(
            PanelRecoveryClosureBinding,
            {
                "snapshot_hash": snapshot_hash,
                "panel_content_hash": panel_content_hash,
                "panel_binding_hash": panel_binding_hash,
                "catalog_hash": catalog_hash,
                "sector_map_hash": sectors.map_hash,
                "listing_ids": tuple(listing_ids),
                "sessions": tuple(sorted(sessions)),
                "factor_ids": tuple(factor_ids),
                "panel_source_state_hash": panel_source_state_hash,
            },
            "binding_hash",
        )
        try:
            self._ledger.publish_panel_binding(binding)
        except Exception as exc:
            raise ValueError("feature_closure.panel_binding_incomplete") from exc
        loaded = self._ledger.panel_binding(snapshot_hash)
        if loaded != binding:
            raise ValueError("feature_closure.panel_binding_incomplete")
        return binding


__all__ = ["PanelRecoveryBindingPublisher"]
