"""Governed streaming reader for immutable Feature Panel snapshots."""

from __future__ import annotations

from collections.abc import Collection, Iterator
from dataclasses import dataclass
from datetime import date
from typing import Any, cast

import pyarrow as pa
import pyarrow.compute as pc

from alphalattice.capabilities.domain_contracts.bounded_memo import (
    BoundedMemo,
    open_stage_digests,
    open_task_digests,
)
from alphalattice.capabilities.domain_contracts.spans import spanned
from alphalattice.control.workspace_runtime.artifacts import ArtifactResolver
from alphalattice.control.workspace_runtime.verified_facts import full_proof
from alphalattice.foundation.data_layer.panel_storage import (
    PanelCatalogChunk,
    PanelPart,
    PanelPartRead,
    PanelValueProof,
    PublishedPanelChunk,
    open_panel_manifest_parts,
)
from alphalattice.foundation.feature_engine.contracts import canonical_hash, listing_set_digest
from alphalattice.foundation.feature_engine.panels.identity import (
    panel_chunk_hash,
    panel_rows_match_their_hashes,
    panel_schema_hash,
)

_VALUES_VERIFIED: BoundedMemo[tuple[PanelValueProof, str, tuple[str, ...] | None], bool] = (
    BoundedMemo()
)
"""Panel value proofs for settled file versions and their expected row identities."""


def configure_panel_proof_memo(*, capacity: int | None = None) -> None:
    """Set this reader owner's capacity; evicted chunks receive full validation again."""
    global _VALUES_VERIFIED
    _VALUES_VERIFIED = BoundedMemo(capacity=capacity)


@dataclass(frozen=True, slots=True)
class PanelRowClaim:
    """The exact identity and row-hash rule proved by a Panel composition."""

    schema_hash: str
    binding_hash: str
    year: int
    part: int
    row_count: int
    factors: tuple[str, ...] | None


def hold_written_panel_rows(chunk: PublishedPanelChunk, claim: PanelRowClaim) -> None:
    """Carry the composition writer's proof to readers in the same publication stage, and in
    the later stages of its Task (`open_task_digests`), keyed by the exact body it wrote."""
    if chunk.writer_body_proof is None:
        return
    for holder in (open_stage_digests(), open_task_digests()):
        if holder is not None:
            holder["panel-written-rows", chunk.writer_body_proof, chunk.storage] = (
                claim,
                chunk.content_hash,
            )


def _written_rows_claim(proof: object, binding: object) -> tuple[object, str] | None:
    """The writer's claim on this exact body, held by this stage or by an earlier stage of its
    Task (`hold_written_panel_rows`); None when no writer in this Task proved it."""
    for holder in (open_stage_digests(), open_task_digests()):
        if holder is not None and (held := holder.get(("panel-written-rows", proof, binding))):
            return held
    return None


def _validate_manifest_chunk(part: PanelPart, manifest: dict[str, object], item: dict) -> None:
    """Prove the admitted part against the identity `manifest` records for its entry `item`:
    schema hash, row count, the chunk hash over its row hashes, and its values against those row
    hashes (FeaturePanelReader._validate_chunk_content); raises ValueError on a mismatch."""
    summary = manifest.get("safe_summary")
    catalog = summary.get("factor_catalog_summary") if isinstance(summary, dict) else None
    # A chunk is hashed with the binding of the build that wrote it. A manifest that reuses
    # another build's partition records that origin; one written before partition reuse
    # recorded none, and every such writer used the snapshot's own binding.
    origin = item.get("origin_binding_hash")
    FeaturePanelReader._validate_chunk_content(
        part,
        expected_chunk_hash=str(item["chunk_hash"]),
        expected_schema_hash=str(manifest.get("schema_hash", "")),
        panel_binding_hash=str(
            origin if origin is not None else manifest.get("panel_binding_hash", "")
        ),
        year=int(item["year"]),
        part=int(item.get("part") or 0),
        expected_row_count=int(item["row_count"]),
        row_hash_factor_ids=(
            tuple(sorted(str(value) for value in catalog)) if isinstance(catalog, dict) else None
        ),
    )


@dataclass(frozen=True)
class FeaturePanelReadRequest:
    """Select factor columns and sessions with bounded Arrow scanning.

    Attributes:
        manifest_ref: Immutable snapshot manifest to admit before reading.
        start_session: Inclusive first session.
        end_session: Inclusive last session.
        factor_columns: Nonempty, sorted, unique factor names.
        exact_sessions: Optional sorted subset within the session range.
        include_row_hash: Include each row's content digest in the output.
        batch_size: Maximum rows per batch.
        batch_readahead: Number of batches Arrow may prefetch.
        fragment_readahead: Number of fragments Arrow may prefetch.
        use_threads: Allow Arrow to scan using its worker threads.
    """

    manifest_ref: str
    start_session: date
    end_session: date
    factor_columns: tuple[str, ...]
    exact_sessions: tuple[date, ...] | None = None
    include_row_hash: bool = False
    batch_size: int = 65_536
    batch_readahead: int = 4
    fragment_readahead: int = 2
    use_threads: bool = True

    def __post_init__(self) -> None:
        """Refuse reversed ranges, invalid columns, or invalid scan bounds.

        Raises:
            ValueError: The range, columns, session subset, or scan bounds are invalid.
        """
        if self.start_session > self.end_session:
            raise ValueError("feature panel read range is reversed")
        if not self.factor_columns or self.factor_columns != tuple(
            sorted(set(self.factor_columns))
        ):
            raise ValueError("factor columns must be non-empty, sorted, and unique")
        if self.batch_size < 1:
            raise ValueError("feature panel batch size must be positive")
        if self.batch_readahead < 0 or self.fragment_readahead < 0:
            raise ValueError("feature panel readahead cannot be negative")
        if self.exact_sessions is not None:
            if not self.exact_sessions or self.exact_sessions != tuple(
                sorted(set(self.exact_sessions))
            ):
                raise ValueError("exact sessions must be non-empty, sorted, and unique")
            if (
                self.exact_sessions[0] < self.start_session
                or self.exact_sessions[-1] > self.end_session
            ):
                raise ValueError("exact sessions are outside the requested panel range")


class FeaturePanelReader:
    """Validate a frozen manifest, then yield bounded Arrow RecordBatches.

    The reader never connects to DuckDB and never materializes the complete
    panel with ``to_table()``.  Each worker may construct its own reader over
    the immutable chunks.
    """

    _IDENTITY_COLUMNS = ("session_date", "listing_id")

    def __init__(self, resolver: ArtifactResolver) -> None:
        """Use the workspace's resolver to verify snapshot artifacts.

        Args:
            resolver: Resolver owning manifest, lifecycle, and chunk access.
        """
        self.resolver = resolver

    @staticmethod
    def _unique_axis_values(column: pa.Array) -> list[Any]:
        """Convert only the distinct axis values to the caller's set or tuple."""
        return column.unique().to_pylist()

    @staticmethod
    def axis_positions(
        batch: pa.RecordBatch, sessions: pa.Array, listings: pa.Array
    ) -> tuple[pa.Array, pa.Array]:
        """Locate cells on the consumer's axes, leaving keys outside either axis null."""
        return (
            pc.index_in(batch["session_date"], value_set=sessions),
            pc.index_in(batch["listing_id"], value_set=listings),
        )

    def batches(self, request: FeaturePanelReadRequest) -> Iterator[pa.RecordBatch]:
        """Yield verified rows for the requested factor and session selection.

        Args:
            request: Snapshot, columns, sessions, and bounded scan settings.

        Yields:
            Batches containing session and listing keys, selected factors, and
            the row digest when requested.

        Raises:
            ValueError: Admission, snapshot identity, chunk integrity, or the
                requested range or columns fail verification.
        """
        manifest = self.admitted_manifest(request.manifest_ref, consumer="Factor Research")
        self._validate_request_identity(manifest, request)
        yield from self._admitted_batches(manifest, request)

    def _admitted_batches(
        self, manifest: dict[str, object], request: FeaturePanelReadRequest
    ) -> Iterator[pa.RecordBatch]:
        """Read verified immutable cells for this owner; research admission belongs to batches."""
        parts = self._qualified_parts(manifest, request)
        if not parts:
            raise ValueError("feature panel read range has no snapshot chunks")
        columns = [
            *self._IDENTITY_COLUMNS,
            *request.factor_columns,
            *(["row_hash"] if request.include_row_hash else []),
        ]
        read = PanelPartRead(
            start_session=request.start_session,
            end_session=request.end_session,
            sessions=request.exact_sessions,
            batch_size=request.batch_size,
            batch_readahead=request.batch_readahead,
            fragment_readahead=request.fragment_readahead,
            use_threads=request.use_threads,
        )
        for part in parts:
            missing = sorted(set(columns) - set(part.schema.names))
            if missing:
                raise ValueError(f"feature panel request contains unknown columns: {missing}")
            yield from part.batches(columns, read)

    @spanned("read", "panel_calendar")
    def available_sessions(self, manifest_ref: str) -> tuple[date, ...]:
        """Read the immutable panel calendar without consulting mutable authority.

        Args:
            manifest_ref: Immutable snapshot whose admitted calendar is requested.

        Returns:
            Sorted sessions spanning the manifest's full history range.

        Raises:
            ValueError: Admission, catalog, chunk integrity, or calendar coverage fails.
        """
        manifest = self.admitted_manifest(manifest_ref, consumer="Factor Research calendar")
        request = self._history_request(manifest_ref, manifest)
        observed: set[date] = set()
        for batch in self.batches(request):
            sessions = batch.column(batch.schema.get_field_index("session_date"))
            observed.update(self._unique_axis_values(sessions))
        return self._verified_calendar(observed, request)

    def coverage_axes(self, manifest_ref: str) -> tuple[tuple[date, ...], tuple[str, ...]]:
        """Read the admitted Panel's calendar and historical listings in one bounded pass."""
        manifest = self.admitted_manifest(manifest_ref, consumer="Factor Research calendar")
        request = self._history_request(manifest_ref, manifest)
        self._validate_request_identity(manifest, request)
        sessions: set[date] = set()
        listings: set[str] = set()
        for part in self._qualified_parts(manifest, request):
            factor = request.factor_columns[0]
            if factor not in part.schema.names:
                raise ValueError(f"feature panel request contains unknown columns: {[factor]}")
            for batch in part.batches(list(self._IDENTITY_COLUMNS)):
                days, ids = batch.columns
                # The calendar selects the manifest's range. The listing digest covers all
                # identities in the selected chunks, as it does in listing_ids.
                sessions.update(
                    day
                    for day in self._unique_axis_values(days)
                    if day is not None and request.start_session <= day <= request.end_session
                )
                listings.update(self._unique_axis_values(ids))
        return self._verified_calendar(sessions, request), self._verified_listing_ids(
            listings, manifest
        )

    @staticmethod
    def _history_request(manifest_ref: str, manifest: dict[str, object]) -> FeaturePanelReadRequest:
        summary = manifest.get("safe_summary")
        if not isinstance(summary, dict):
            raise ValueError("feature panel snapshot has no safe summary")
        factors = summary.get("factor_catalog_summary")
        if not isinstance(factors, dict) or not factors:
            raise ValueError("feature panel snapshot has no factor catalog")
        return FeaturePanelReadRequest(
            manifest_ref=manifest_ref,
            start_session=date.fromisoformat(str(manifest["history_start"])),
            end_session=date.fromisoformat(str(manifest["as_of_session"])),
            factor_columns=(min(str(value) for value in factors),),
            batch_size=65_536,
            batch_readahead=0,
            fragment_readahead=0,
        )

    @staticmethod
    def _verified_calendar(
        sessions: set[date], request: FeaturePanelReadRequest
    ) -> tuple[date, ...]:
        ordered = tuple(sorted(sessions))
        if not ordered or ordered[0] != request.start_session or ordered[-1] != request.end_session:
            raise ValueError("feature panel calendar does not cover its manifest range")
        return ordered

    @spanned("read", "panel_listing_axis")
    def listing_ids(self, manifest_ref: str) -> tuple[str, ...]:
        """The verified historical coverage axis, including members that later left.

        Args:
            manifest_ref: Immutable snapshot whose historical listing coverage is requested.

        Returns:
            Sorted unique listings matching the manifest's listing-set digest.

        Raises:
            ValueError: Snapshot admission or the listing-axis digest fails verification.
        """
        observed: set[str] = set()
        for batch in self.identity_batches(manifest_ref, include_row_hash=False):
            observed.update(
                self._unique_axis_values(batch.column(batch.schema.get_field_index("listing_id")))
            )
        manifest = self.resolver.load_feature_panel_manifest(manifest_ref)
        return self._verified_listing_ids(observed, manifest)

    @staticmethod
    def _verified_listing_ids(observed: set[str], manifest: dict[str, object]) -> tuple[str, ...]:
        result = tuple(sorted(observed))
        if not result or listing_set_digest(result) != manifest.get("listing_set_hash"):
            raise ValueError("feature_panel.listing_axis_mismatch")
        return result

    def listing_axis(self, manifest_ref: str) -> tuple[str, ...]:
        """The listing axis of an admitted snapshot, verified against ``listing_set_hash``.

        The same admission every research read passes -- physically
        available bytes, an ACTIVE lifecycle, a consistent temporal identity
        and a Feature Input Gateway admission -- and, per chunk the manifest
        names, the chunk's content-addressed descriptor, its schema and its
        row count. A body a physical seal binds is read only for its
        ``listing_id`` column: its rows' values are what a reader of them
        verifies before consuming them (``batches``, ``identity_batches``).
        A pre-change body no seal binds is proved by its row hashes and
        values first, as every reader proves it. The manifest's
        ``listing_set_hash`` must be the hash of exactly that axis.

        Args:
            manifest_ref: Immutable snapshot to admit and verify.

        Returns:
            Sorted unique listings from verified chunk descriptors.

        Raises:
            ValueError: Admission, temporal identity, chunk schema or row count,
                an unsealed chunk's row hashes or values, or the listing-axis
                digest is invalid.
        """
        manifest = self.admitted_manifest(manifest_ref, consumer="Panel coverage")
        self._validate_snapshot_identity(manifest)
        raw_chunks = manifest.get("chunks")
        if not isinstance(raw_chunks, list):
            raise ValueError("feature panel manifest has no chunk catalog")
        schema_hash = str(manifest.get("schema_hash", ""))
        observed: set[str] = set()
        if not all(isinstance(item, dict) for item in raw_chunks):
            raise ValueError("feature panel chunk entry is invalid")
        parts = open_panel_manifest_parts(self.resolver, raw_chunks)
        for item, part in zip(raw_chunks, parts, strict=True):
            if not part.body_committed:
                _validate_manifest_chunk(part, manifest, item)
            if panel_schema_hash(part.schema) != schema_hash:
                raise ValueError("feature panel chunk schema hash mismatch")
            if part.row_count != int(item["row_count"]):
                raise ValueError("feature panel chunk row count mismatch")
            column = part.rows(["listing_id"]).column("listing_id")
            observed.update(str(value) for value in column.unique().to_pylist())
        result = tuple(sorted(observed))
        if not result or listing_set_digest(result) != manifest.get("listing_set_hash"):
            raise ValueError("feature_panel.listing_axis_mismatch")
        return result

    def admitted_manifest(self, manifest_ref: str, *, consumer: str) -> dict[str, object]:
        """The verified manifest of a snapshot research may read now.

        One admission for every research read of a snapshot, whichever
        columns it reads: the bytes must be physically available and the
        lifecycle ACTIVE. A superseded or quarantined snapshot is refused
        here before a chunk is opened; its already-published derivatives
        remain readable through their own owners, which is a different
        question from admitting new research over it.

        Args:
            manifest_ref: Snapshot manifest reference resolved in this workspace.
            consumer: Consumer name used in refusal messages.

        Returns:
            Manifest of a physically available, active snapshot.

        Raises:
            ValueError: Snapshot bytes are unavailable or its lifecycle is not active.
        """
        lifecycle = self.resolver.feature_panel_snapshot_lifecycle(manifest_ref)
        if lifecycle.get("physical_availability", "AVAILABLE") != "AVAILABLE":
            raise ValueError(
                f"{consumer} requires physically available Feature Panel snapshot bytes "
                f"({lifecycle.get('physical_availability')})"
            )
        if lifecycle.get("lifecycle") != "ACTIVE":
            reason = lifecycle.get("reason") or "no lifecycle reason recorded"
            raise ValueError(
                f"{consumer} requires an ACTIVE Feature Panel snapshot "
                f"({lifecycle.get('lifecycle')}: {reason})"
            )
        return cast(dict[str, object], self.resolver.load_feature_panel_manifest(manifest_ref))

    def identity_batches(
        self,
        manifest_ref: str,
        *,
        include_row_hash: bool = True,
        chunk_hashes: Collection[str] | None = None,
    ) -> Iterator[pa.RecordBatch]:
        """Read only session/listing/row-hash identity for a one-time semantic index.

        Args:
            manifest_ref: Immutable snapshot to admit and verify.
            include_row_hash: Include each row's digest beside its session and listing.
            chunk_hashes: When given, only these chunks are opened and verified; a semantic
                index keeps what an earlier one read of every other chunk.

        Yields:
            Batches of identity columns from qualified snapshot chunks.

        Raises:
            ValueError: Catalog, admission, temporal identity, or chunk integrity is invalid.
        """
        manifest = self.resolver.load_feature_panel_manifest(manifest_ref)
        summary = manifest.get("safe_summary")
        factors = summary.get("factor_catalog_summary") if isinstance(summary, dict) else None
        if not isinstance(factors, dict) or not factors:
            raise ValueError("feature panel snapshot has no factor catalog")
        request = FeaturePanelReadRequest(
            manifest_ref=manifest_ref,
            start_session=date.fromisoformat(str(manifest["history_start"])),
            end_session=date.fromisoformat(str(manifest["as_of_session"])),
            factor_columns=(min(str(value) for value in factors),),
            include_row_hash=True,
            batch_readahead=0,
            fragment_readahead=0,
        )
        self.admitted_manifest(manifest_ref, consumer="semantic index")
        self._validate_request_identity(manifest, request)
        columns = ["session_date", "listing_id", *(["row_hash"] if include_row_hash else [])]
        for part in self._qualified_parts(manifest, request, chunk_hashes=chunk_hashes):
            yield from part.batches(columns)

    @spanned("verify", "panel_chunk_content")
    def _qualified_parts(
        self,
        manifest: dict[str, object],
        request: FeaturePanelReadRequest,
        *,
        chunk_hashes: Collection[str] | None = None,
    ) -> list[PanelPart]:
        raw_chunks = manifest.get("chunks")
        if not isinstance(raw_chunks, list):
            raise ValueError("feature panel manifest has no chunk catalog")
        entries = []
        for item in raw_chunks:
            if not isinstance(item, dict):
                raise ValueError("feature panel chunk entry is invalid")
            first = date.fromisoformat(str(item["first_session"]))
            last = date.fromisoformat(str(item["last_session"]))
            if last < request.start_session or first > request.end_session:
                continue
            if chunk_hashes is not None and item.get("chunk_hash") not in chunk_hashes:
                continue
            entries.append(item)
        parts = open_panel_manifest_parts(self.resolver, entries)
        for part, item in zip(parts, entries, strict=True):
            _validate_manifest_chunk(part, manifest, item)
        return list(parts)

    @classmethod
    def _validate_request_identity(
        cls, manifest: dict[str, object], request: FeaturePanelReadRequest
    ) -> None:
        start = date.fromisoformat(str(manifest["history_start"]))
        end = date.fromisoformat(str(manifest["as_of_session"]))
        if request.start_session < start or request.end_session > end:
            raise ValueError("feature panel read request is outside the frozen snapshot")
        summary = cls._validate_snapshot_identity(manifest)
        factor_summary = summary.get("factor_catalog_summary")
        if not isinstance(factor_summary, dict):
            raise ValueError("feature panel snapshot has no admitted factor catalog")
        unknown_factors = sorted(set(request.factor_columns) - set(factor_summary))
        if unknown_factors:
            raise ValueError(
                f"feature panel request contains factors outside the admitted catalog: "
                f"{unknown_factors}"
            )

    @staticmethod
    def _validate_snapshot_identity(manifest: dict[str, object]) -> dict[str, object]:
        """The snapshot's own admission: its temporal identity and Gateway admission.

        Every research read requires it, whatever it reads; the safe summary
        it was read from is returned for the request-specific checks.
        """
        summary = manifest.get("safe_summary")
        if not isinstance(summary, dict):
            raise ValueError("feature panel snapshot has no safe summary")
        temporal = summary.get("temporal_boundary")
        if not isinstance(temporal, dict):
            raise ValueError("feature panel snapshot has no temporal knowledge boundary")
        if temporal.get("market_as_of_session") != manifest.get("as_of_session"):
            raise ValueError("feature panel temporal market session is inconsistent")
        if not temporal.get("knowledge_cutoff_at") or not temporal.get("temporal_identity_hash"):
            raise ValueError("feature panel temporal knowledge identity is incomplete")
        temporal_identity = dict(temporal)
        claimed_temporal_hash = temporal_identity.pop("temporal_identity_hash")
        if canonical_hash(temporal_identity) != claimed_temporal_hash:
            raise ValueError("feature panel temporal knowledge hash is invalid")
        quality = summary.get("quality_governance")
        if not isinstance(quality, dict) or quality.get("gateway_qualified") is not True:
            raise ValueError("Factor Research requires a Feature Input Gateway admission")
        if not quality.get("quality_admission_hash"):
            raise ValueError("feature panel quality admission hash is missing")
        if int(quality.get("admitted_listing_count", -1)) + int(
            quality.get("quality_exclusion_count", -1)
        ) != int(quality.get("candidate_listing_count", -1)):
            raise ValueError("feature panel quality disclosure counts do not reconcile")
        return summary

    @staticmethod
    def _validate_chunk_content(
        body: PanelPart,
        *,
        expected_chunk_hash: str,
        expected_schema_hash: str,
        panel_binding_hash: str,
        year: int,
        part: int = 0,
        expected_row_count: int,
        row_hash_factor_ids: tuple[str, ...] | None,
    ) -> None:
        if panel_schema_hash(body.schema) != expected_schema_hash:
            raise ValueError("feature panel chunk schema hash mismatch")
        with body.value_reader() as (proof, read):
            if (
                isinstance(body, PanelCatalogChunk)
                and not full_proof()
                and _written_rows_claim(proof, body.binding)
                == (
                    PanelRowClaim(
                        expected_schema_hash,
                        panel_binding_hash,
                        year,
                        part,
                        expected_row_count,
                        row_hash_factor_ids,
                    ),
                    expected_chunk_hash,
                )
            ):
                return
            identity = read(["row_hash"])
            if identity.num_rows != expected_row_count:
                raise ValueError("feature panel chunk row count mismatch")
            actual = panel_chunk_hash(
                identity,
                panel_binding_hash=panel_binding_hash,
                year=year,
                schema=body.schema,
                part=part,
            )
            if actual != expected_chunk_hash:
                raise ValueError("feature panel chunk logical content hash mismatch")
            key = (proof, expected_chunk_hash, row_hash_factor_ids) if proof is not None else None
            if key is not None and key in _VALUES_VERIFIED:
                return
            if not panel_rows_match_their_hashes(
                read(None), row_hash_factor_ids=row_hash_factor_ids
            ):
                raise ValueError("feature panel chunk values do not match their row hashes")
        if key is not None:
            _VALUES_VERIFIED[key] = True
