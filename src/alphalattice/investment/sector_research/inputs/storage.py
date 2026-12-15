"""Content-addressed persistence for one causal Sector state surface.

The on-disk root stays ``alpha-research/sector-context`` even though the code now
lives in Sector Research. That string is where every existing surface and
manifest was written; renaming it would make them unreadable and buy nothing but
tidiness.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from .contracts import SectorContextManifest
from .surface import SectorContextBoundaryError, SectorContextSurface, sector_context_table_digest


class SectorContextStore:
    """Publish and verify identity-addressed Sector context manifests and Parquet payloads.

    The compatibility storage location is alpha-research/sector-context beneath the caller artifact
    root. Existing identities admit exact replay only; readback verifies both payload bytes and
    logical table content.
    """

    def __init__(self, artifact_root: Path) -> None:
        """Bind context publication/readback to the caller artifact root.

        Args:
            artifact_root: Caller-owned root beneath which the context store is located.
        """
        self.root = artifact_root.resolve() / "alpha-research" / "sector-context"

    def publish(self, *, manifest: SectorContextManifest, payload: bytes | memoryview) -> None:
        """Publish a context payload before its manifest, accepting only exact replay.

        Args:
            manifest: Validated policy/source/axis and content commitments.
            payload: Parquet bytes matching manifest.payload_digest.

        Raises:
            SectorContextBoundaryError: Payload digest is invalid or an existing identity has
                different bytes.
        """
        from alphalattice.foundation.data_layer import history  # lazy: the Data compatibility store

        serialized = json.dumps(
            manifest.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
        ).encode()
        failure = history.publish_sector_context(
            self.root,
            manifest.manifest_hash,
            payload_digest=manifest.payload_digest,
            payload=payload,
            metadata=serialized,
        )
        if failure == "payload_invalid":
            raise SectorContextBoundaryError("alpha_research.sector_context_payload_invalid")
        if failure == "identity_reused":
            raise SectorContextBoundaryError("alpha_research.sector_context_identity_reused")

    def load(self, manifest_hash: str) -> SectorContextSurface:
        """Verify persisted context bytes and reconstruct a read-only four-feature tensor.

        Args:
            manifest_hash: Identity selecting the stored context manifest and Parquet payload.

        Returns:
            Verified manifest and float64 values with shape sessions by sectors by four.

        Raises:
            SectorContextBoundaryError: Readback, payload/table identity or tensor reconstruction
                fails.
        """
        from alphalattice.foundation.data_layer import history  # lazy: the Data compatibility store

        try:
            manifest = SectorContextManifest.model_validate_json(
                history.read_sector_context_metadata(self.root, manifest_hash)
            )
            table = history.read_sector_context_payload(
                self.root, manifest_hash, payload_digest=manifest.payload_digest
            )
            if table is None:
                raise SectorContextBoundaryError("alpha_research.sector_context_payload_tampered")
            table_hash = sector_context_table_digest(table)
            if table_hash != manifest.table_content_hash:
                raise SectorContextBoundaryError("alpha_research.sector_context_table_tampered")
            values = np.column_stack(
                [
                    table[name].to_numpy(zero_copy_only=False)
                    for name in (
                        "sector_trend_20",
                        "sector_surprise_0",
                        "sector_surprise_1",
                        "sector_surprise_5",
                    )
                ]
            ).astype(np.float64, copy=False)
            values = values.reshape(len(manifest.formation_sessions), len(manifest.sector_ids), 4)
            values.setflags(write=False)
        except SectorContextBoundaryError:
            raise
        except Exception as error:
            raise SectorContextBoundaryError(
                "alpha_research.sector_context_readback_failed"
            ) from error
        return SectorContextSurface(manifest=manifest, values=values)


__all__ = ["SectorContextStore"]
