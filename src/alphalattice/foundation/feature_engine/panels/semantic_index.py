"""Content-addressed row-hash index for zero-value-read Factor Research preflight."""

from __future__ import annotations

from datetime import date

import pyarrow as pa
from pydantic import BaseModel, ConfigDict, Field

from alphalattice.capabilities.domain_contracts.arrow_identity import canonical_value_group_items
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.domain_contracts.sealing import seal_payload_digest
from alphalattice.control.workspace_runtime.artifacts import ArtifactResolver
from alphalattice.foundation.feature_engine.contracts import panel_member_counts
from alphalattice.foundation.feature_engine.panels.closure_artifacts import panel_session_blocks
from alphalattice.foundation.feature_engine.panels.logical_semantic_index import (
    logical_calendar_hash,
)
from alphalattice.foundation.feature_engine.panels.reader import FeaturePanelReader
from alphalattice.kernel.identity import BLAKE3_PATTERN, identity_blake3, tagged_blake3

SLICE_ALGORITHM_IDENTITY = "ordered-session-row-hash-digest"


class FeaturePanelSessionSemantic(BaseModel):
    """Bind a session to its row count and ordered row-hash digest."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    session_date: date
    row_count: int = Field(ge=1)
    ordered_row_hash_digest: str = Field(pattern=BLAKE3_PATTERN)


class FeaturePanelSemanticIndex(BaseModel):
    """Bind Panel content and session row hashes for bounded slice checks."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: str = "FeaturePanelSemanticIndex"
    panel_snapshot_hash: str = Field(pattern=BLAKE3_PATTERN)
    panel_content_hash: str = Field(pattern=BLAKE3_PATTERN)
    catalog_hash: str = Field(pattern=BLAKE3_PATTERN)
    listing_set_hash: str = Field(pattern=BLAKE3_PATTERN)
    active_listing_count: int = Field(ge=1)
    calendar_hash: str = Field(pattern=BLAKE3_PATTERN)
    slice_algorithm_identity: str = SLICE_ALGORITHM_IDENTITY
    sessions: tuple[FeaturePanelSessionSemantic, ...] = Field(min_length=1)
    index_hash: str = Field(pattern=BLAKE3_PATTERN)

    def slice_hash(self, sessions: tuple[date, ...]) -> str:
        """Hash the selected sessions under this Panel semantic index."""
        by_date = {item.session_date: item for item in self.sessions}
        try:
            selected = tuple(by_date[value] for value in sessions)
        except KeyError as exc:
            raise ValueError("Factor Research slice is outside the semantic index") from exc
        return canonical_hash(
            {
                "slice_algorithm_identity": self.slice_algorithm_identity,
                "catalog_hash": self.catalog_hash,
                "listing_set_hash": self.listing_set_hash,
                "sessions": [
                    {
                        "session_date": item.session_date,
                        "row_count": item.row_count,
                        "ordered_row_hash_digest": item.ordered_row_hash_digest,
                    }
                    for item in selected
                ],
            }
        )


class FeaturePanelSemanticIndexService:
    """Backfill once from immutable row hashes, then serve manifest-only preflight."""

    def __init__(self, resolver: ArtifactResolver) -> None:
        """Use the resolver and Panel reader for index backfill."""
        self.resolver = resolver
        self.reader = FeaturePanelReader(resolver)

    def obtain(self, panel_manifest_ref: str) -> tuple[FeaturePanelSemanticIndex, str, bool]:
        """Read an existing semantic index or build it from immutable row hashes."""
        manifest = self.resolver.load_feature_panel_manifest(panel_manifest_ref)
        snapshot_hash = str(manifest["snapshot_hash"])
        found = self.resolver.find_feature_panel_semantic_index(panel_snapshot_hash=snapshot_hash)
        if found is not None:
            payload, uri = found
            return FeaturePanelSemanticIndex.model_validate(payload), uri, False
        batches = list(self.reader.identity_batches(panel_manifest_ref))
        sessions: tuple[FeaturePanelSessionSemantic, ...] = ()
        if batches:
            # Each session's row hashes in listing order (ties by row hash), as one sort:
            # Arrow orders strings by their UTF-8 bytes, which is their code-point order.
            table = pa.Table.from_batches(batches).sort_by(
                [(name, "ascending") for name in ("session_date", "listing_id", "row_hash")]
            )
            blocks = panel_session_blocks(table["session_date"])
            groups = canonical_value_group_items(
                table["row_hash"], [stop - start for _session, start, stop in blocks]
            )
            records = []
            copy_array_start = identity_blake3(b"[").copy
            for (session, start, stop), group in zip(blocks, groups, strict=True):
                digest = copy_array_start()
                digest.update(group.as_buffer())
                digest.update(b"]")
                records.append(
                    FeaturePanelSessionSemantic(
                        session_date=session,
                        row_count=stop - start,
                        ordered_row_hash_digest=tagged_blake3(digest),
                    )
                )
            sessions = tuple(records)
        summary = manifest.get("safe_summary")
        lineage = summary.get("lineage") if isinstance(summary, dict) else None
        if not isinstance(lineage, dict):
            raise ValueError("feature panel semantic index has no catalog lineage")
        # A session holds one row per member. A dense Panel's members are its
        # whole axis; one with per-session membership records, per epoch, how
        # many members each session has, and its rows must say the same.
        expected_rows = panel_member_counts(manifest, tuple(item.session_date for item in sessions))
        if not sessions or any(
            item.row_count != expected_rows[item.session_date] for item in sessions
        ):
            raise ValueError("feature panel semantic index has incomplete sessions")
        identity = {
            "kind": "FeaturePanelSemanticIndex",
            "panel_snapshot_hash": snapshot_hash,
            "panel_content_hash": str(manifest["panel_content_hash"]),
            "catalog_hash": str(lineage["catalog_hash"]),
            "listing_set_hash": str(manifest["listing_set_hash"]),
            "active_listing_count": int(manifest["active_listing_count"]),
            "calendar_hash": logical_calendar_hash(tuple(item.session_date for item in sessions)),
            "slice_algorithm_identity": SLICE_ALGORITHM_IDENTITY,
            "sessions": [item.model_dump(mode="json") for item in sessions],
        }
        sealed = seal_payload_digest("index_hash", identity, digest=canonical_hash)
        index = FeaturePanelSemanticIndex(**identity, index_hash=sealed)
        descriptor = self.resolver.publish_feature_panel_semantic_index(
            payload=index.model_dump(mode="json"), index_hash=index.index_hash
        )
        return index, descriptor.uri, True


__all__ = [
    "SLICE_ALGORITHM_IDENTITY",
    "FeaturePanelSemanticIndex",
    "FeaturePanelSemanticIndexService",
    "FeaturePanelSessionSemantic",
]
