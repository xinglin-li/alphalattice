"""Content-addressed row-hash index for zero-value-read Factor Research preflight."""

from __future__ import annotations

from datetime import date
from itertools import pairwise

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
        summary = manifest.get("safe_summary")
        lineage = summary.get("lineage") if isinstance(summary, dict) else None
        catalog = lineage.get("catalog_hash") if isinstance(lineage, dict) else None
        # One pass over the published indices: this snapshot's own, and the newest earlier one of
        # its catalog, the only one the extension reads.
        found: list[tuple[dict[str, object], str]] = []
        previous: dict[str, object] | None = None
        for payload, uri in self.resolver.feature_panel_semantic_indices():
            if payload.get("panel_snapshot_hash") == snapshot_hash:
                found.append((payload, uri))
            elif payload.get("catalog_hash") == catalog and (
                previous is None or _last_session(payload) > _last_session(previous)
            ):
                previous = payload
        if len(found) > 1:
            raise ValueError("panel snapshot has multiple semantic indices")
        if found:
            payload, uri = found[0]
            return FeaturePanelSemanticIndex.model_validate(payload), uri, False
        entries = manifest.get("chunks")
        chunks = (
            [item for item in entries if isinstance(item, dict)]
            if isinstance(entries, list)
            else []
        )
        held, unread = self._held(manifest, chunks, previous)
        read = self.reader.identity_batches(panel_manifest_ref, chunk_hashes=unread)
        records = [*held, *_session_records(list(read))]
        sessions = tuple(sorted(records, key=lambda item: item.session_date))
        if len({item.session_date for item in sessions}) != len(sessions):
            raise ValueError("feature panel semantic index chunks share a session")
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

    def _held(
        self,
        manifest: dict[str, object],
        chunks: list[dict[str, object]],
        earlier: dict[str, object] | None,
    ) -> tuple[list[FeaturePanelSessionSemantic], frozenset[str]]:
        """The sessions the earlier index already holds for each chunk this manifest claims as
        that index's snapshot claimed it, and the chunks left to the qualifier.

        A chunk is a year or a part of one, so its sessions are the ones in its range. Its hash
        commits to its row hashes, which commit to each row's session and listing, and the
        qualifier checks it under the claim's origin binding, schema, year, part and row count:
        a chunk both manifests claim alike holds the earlier index's sessions. Any other chunk,
        and every chunk where ranges overlap, is read and qualified as before.
        """
        hashes = frozenset(str(item["chunk_hash"]) for item in chunks)
        if earlier is None or not _disjoint(chunks):
            return [], hashes
        previous = FeaturePanelSemanticIndex.model_validate(earlier)
        uri = self.resolver.feature_panel_manifest_uri(previous.panel_snapshot_hash)
        try:
            before = self.resolver.load_feature_panel_manifest(uri)
        except FileNotFoundError:  # its snapshot's manifest retired: nothing to keep from it
            return [], hashes
        prior_entries = before.get("chunks")
        prior = (
            [item for item in prior_entries if isinstance(item, dict)]
            if isinstance(prior_entries, list)
            else []
        )
        if not _disjoint(prior):
            return [], hashes
        claimed = {_claim(before, item) for item in prior}
        held: list[FeaturePanelSessionSemantic] = []
        kept_hashes: set[str] = set()
        for item in chunks:
            if _claim(manifest, item) not in claimed:
                continue
            first = date.fromisoformat(str(item["first_session"]))
            last = date.fromisoformat(str(item["last_session"]))
            kept = [s for s in previous.sessions if first <= s.session_date <= last]
            if sum(s.row_count for s in kept) != int(str(item["row_count"])):
                raise ValueError("feature panel semantic index disagrees with a chunk it shares")
            held.extend(kept)
            kept_hashes.add(str(item["chunk_hash"]))
        return held, hashes - kept_hashes


def _session_records(batches: list[pa.RecordBatch]) -> tuple[FeaturePanelSessionSemantic, ...]:
    """Each session's row count and ordered row-hash digest, from one chunk's identity rows."""
    if not batches:
        return ()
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
    return tuple(records)


def _claim(manifest: dict[str, object], item: dict[str, object]) -> tuple[str, ...]:
    """What the cold path checks a chunk against: its hash, URI and metadata hash, the effective
    origin binding, the manifest's schema and row-hash factors, its year, part and row count, and
    its session range. The storage locator is not compared: it names where the body lies."""
    origin = item.get("origin_binding_hash")
    summary = manifest.get("safe_summary")
    catalog = summary.get("factor_catalog_summary") if isinstance(summary, dict) else None
    return (
        str(item["chunk_hash"]),
        str(item["uri"]),
        str(item["metadata_hash"]),
        str(origin if origin is not None else manifest.get("panel_binding_hash", "")),
        str(manifest.get("schema_hash", "")),
        ",".join(sorted(str(v) for v in catalog)) if isinstance(catalog, dict) else "",
        str(item.get("year")),
        str(item.get("part") or 0),
        str(item["row_count"]),
        str(item["first_session"]),
        str(item["last_session"]),
    )


def _last_session(payload: dict[str, object]) -> str:
    """An index's last session date, as its payload records it (ISO dates order as text)."""
    sessions = payload.get("sessions")
    last = sessions[-1] if isinstance(sessions, list) and sessions else {}
    return str(last.get("session_date", "")) if isinstance(last, dict) else ""


def _disjoint(chunks: list[dict[str, object]]) -> bool:
    """Whether no two chunks' session ranges overlap."""
    ranges = sorted(
        (
            date.fromisoformat(str(item["first_session"])),
            date.fromisoformat(str(item["last_session"])),
        )
        for item in chunks
    )
    return all(after[0] > before[1] for before, after in pairwise(ranges))


__all__ = [
    "SLICE_ALGORITHM_IDENTITY",
    "FeaturePanelSemanticIndex",
    "FeaturePanelSemanticIndexService",
    "FeaturePanelSessionSemantic",
]
