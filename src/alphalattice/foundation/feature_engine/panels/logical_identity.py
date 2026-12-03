"""Logical/physical Feature Panel identity publication without data duplication."""

from __future__ import annotations

import json
import struct
from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import TypeVar, cast

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
from pydantic import BaseModel

from alphalattice.capabilities.domain_contracts.environment import package_versions
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.control.workspace_runtime.artifacts import ArtifactResolver
from alphalattice.control.workspace_runtime.verified_facts import verified_file_digest
from alphalattice.foundation.feature_engine.contracts import listing_set_digest
from alphalattice.foundation.feature_engine.panels.closure_artifacts import (
    PanelClosureArtifactStore,
    length_prefixed_listings,
    ordered_key_hash,
    panel_session_blocks,
)
from alphalattice.foundation.feature_engine.panels.closure_contracts import (
    PanelDerivationRecipe,
    PanelRetentionAssessment,
)
from alphalattice.foundation.feature_engine.panels.feature_closure_ledger import (
    FeatureClosureLedger,
)
from alphalattice.foundation.feature_engine.panels.identity import panel_chunk_order
from alphalattice.foundation.feature_engine.panels.logical_contracts import (
    PanelDerivationBinding,
    PanelLogicalAnnualContent,
    PanelLogicalContentManifest,
    PanelLogicalFactorDigest,
    PanelLogicalMembershipEpoch,
    PanelLogicalRevision,
    PanelPhysicalChunk,
    PanelPhysicalMaterializationManifest,
    PanelPublicationMarker,
    seal_logical_identity,
)
from alphalattice.foundation.feature_engine.panels.logical_semantic_index import (
    LOGICAL_SLICE_ALGORITHM_IDENTITY,
    FeaturePanelLogicalSemanticIndex,
    FeaturePanelLogicalSessionSemantic,
    build_logical_semantic_index,
    logical_calendar_hash,
)
from alphalattice.kernel.clock import observation_time
from alphalattice.kernel.identity import (
    blake3_filename,
    blake3_from_filename,
    identity_blake3,
    tagged_blake3,
)

_Model = TypeVar("_Model", bound=BaseModel)
_LOGICAL_ROW_HASH_BATCH_ROWS = 16_384
_ROW_DIGEST_BYTES = 32
_RESERVED_COLUMNS = frozenset(
    {
        "manifest_revision",
        "sector_revision",
        "catalog_hash",
        "policy_hash",
        "cross_section_identity",
        "session_date",
        "listing_id",
        "row_hash",
        "materialization_receipt_hash",
    }
)


type _Year = tuple[
    PanelLogicalAnnualContent,
    tuple[FeaturePanelLogicalSessionSemantic, ...],
    tuple[str, ...] | None,
]
"""A published year, its sessions, and the shared listing axis for a dense Panel."""


class PanelLogicalArtifactStore:
    """Own logical identity artifacts and tiny operational mapping pointers."""

    def __init__(self, closure_store: PanelClosureArtifactStore) -> None:
        """Place logical artifacts beside the immutable Panel closure store."""
        self._store = closure_store
        self._operational = "logical/operational"

    @property
    def closure_store(self) -> PanelClosureArtifactStore:
        """Return the underlying immutable closure artifact store."""
        return self._store

    def publish_model(self, category: str, identity: str, model: BaseModel) -> None:
        """Publish a logical model and verify its content by reading it back."""
        self._store.publish_json(
            category=f"logical/{category}",
            content_hash=identity,
            payload=model.model_dump(mode="json"),
        )
        loaded = self.load_model(category, identity, type(model))
        if loaded != model:
            raise ValueError("feature_panel.logical_content_mismatch")

    def load_model(self, category: str, identity: str, model: type[_Model]) -> _Model:
        """Load a named logical artifact as its declared model."""
        return self._store.load_model(
            category=f"logical/{category}", content_hash=identity, model=model
        )

    def marker_for_snapshot(self, snapshot_hash: str) -> PanelPublicationMarker | None:
        """Resolve a legacy snapshot to its sealed logical publication marker."""
        payload = self._pointer(self._mapping_name(snapshot_hash))
        if payload is None:
            return None
        marker = self.load_model(
            "publication-markers",
            str(payload["marker_hash"]),
            PanelPublicationMarker,
        )
        if marker.legacy_snapshot_hash != snapshot_hash:
            raise ValueError("feature_panel.logical_content_mismatch")
        return marker

    def publish_snapshot_mapping(self, marker: PanelPublicationMarker) -> None:
        """Publish an immutable snapshot-to-marker mapping pointer."""
        pointer = self._mapping_name(marker.legacy_snapshot_hash)
        current = self._pointer(pointer)
        if current is not None:
            if current.get("marker_hash") != marker.marker_hash:
                raise ValueError("feature_panel.logical_content_mismatch")
            return
        self._write_pointer(pointer, {"marker_hash": marker.marker_hash})

    def latest_marker(self) -> PanelPublicationMarker | None:
        """The marker published last, by its mapping pointer's write: the next one's predecessor."""
        written = self._store.files.written(f"{self._operational}/snapshot-mappings")
        pointers = [name.removesuffix(".json") for name in written if name.endswith(".json")]
        if not pointers:
            return None
        stem = pointers[-1]
        snapshot_hash = blake3_from_filename(stem)
        if snapshot_hash is None:
            raise ValueError(f"identity.blake3_digest_invalid: {stem}.json")
        return self.marker_for_snapshot(snapshot_hash)

    def current_marker(self) -> PanelPublicationMarker | None:
        """Read the current operational logical publication marker."""
        payload = self._pointer(f"{self._operational}/current.json")
        if payload is None:
            return None
        return self.load_model(
            "publication-markers", str(payload["marker_hash"]), PanelPublicationMarker
        )

    def compare_and_swap_current(
        self, *, expected_marker_hash: str | None, next_marker: PanelPublicationMarker
    ) -> None:
        """Advance the current marker only from the expected identity."""
        pointer = f"{self._operational}/current.json"
        held = self._pointer(pointer)
        current = None if held is None else held.get("marker_hash")
        if current != expected_marker_hash:
            if current == next_marker.marker_hash:
                return
            raise ValueError("feature_panel.identity_migration_cas_failed")
        self._write_pointer(pointer, {"marker_hash": next_marker.marker_hash})

    def restore_current(
        self,
        *,
        expected_marker_hash: str,
        replacement_marker_hash: str | None,
    ) -> None:
        """Restore the captured operational pointer after a failed HEAD cutover."""
        pointer = f"{self._operational}/current.json"
        held = self._pointer(pointer)
        current = None if held is None else held.get("marker_hash")
        if current != expected_marker_hash:
            raise ValueError("feature_panel.identity_migration_cas_failed")
        if replacement_marker_hash is None:
            self._store.files.remove(pointer)
            return
        marker = self.load_model(
            "publication-markers", replacement_marker_hash, PanelPublicationMarker
        )
        self._write_pointer(pointer, {"marker_hash": marker.marker_hash})

    def _mapping_name(self, snapshot_hash: str) -> str:
        return f"{self._operational}/snapshot-mappings/{blake3_filename(snapshot_hash)}.json"

    def _pointer(self, name: str) -> dict[str, object] | None:
        """The pointer's payload, or None when there is none."""
        data = self._store.files.read(name)
        if data is None:
            return None
        payload = json.loads(data.decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("feature Panel logical identity pointer is invalid")
        return payload

    def _write_pointer(self, name: str, payload: Mapping[str, object]) -> None:
        serialized = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        self._store.files.write(name, serialized)


class PanelLogicalIdentityPublisher:
    """Map one immutable annual-wide Panel into logical and physical authorities."""

    def __init__(
        self,
        *,
        resolver: ArtifactResolver,
        store: PanelLogicalArtifactStore,
        closure_ledger: FeatureClosureLedger | None = None,
    ) -> None:
        """Bind logical artifacts, resolver, and optional recovery ledger."""
        self._resolver = resolver
        self._store = store
        self._closure_ledger = closure_ledger

    def publish_snapshot(
        self,
        manifest_ref: str,
        *,
        published_at: datetime | None = None,
        on_chunk_digest: Callable[[Path, str], None] | None = None,
        reuse_source: PanelLogicalIdentityPublisher | None = None,
    ) -> PanelPublicationMarker:
        """Publish a Panel and report chunk digests, reusing this snapshot's proved parts
        from the source publisher when copying between stores."""
        manifest = self._resolver.load_feature_panel_manifest(manifest_ref)
        snapshot_hash = str(manifest["snapshot_hash"])
        existing = self._store.marker_for_snapshot(snapshot_hash)
        if existing is not None:
            return existing
        observed = published_at or observation_time()
        if observed.tzinfo is None or observed.utcoffset() is None:
            raise ValueError("Panel logical publication clock must be timezone-aware")
        built = self._build_logical_authorities(
            manifest, on_chunk_digest=on_chunk_digest, reuse_source=reuse_source
        )
        logical_manifest, revision, semantic_index, physical = built
        derivation = self._build_derivation(manifest=manifest, revision=revision)
        self._store.publish_model(
            "content-manifests", logical_manifest.logical_manifest_hash, logical_manifest
        )
        self._store.publish_model("revisions", revision.logical_panel_hash, revision)
        self._store.publish_model("semantic-indexes", semantic_index.index_hash, semantic_index)
        self._store.publish_model(
            "derivation-bindings", derivation.derivation_binding_hash, derivation
        )
        self._store.publish_model(
            "physical-materializations",
            physical.physical_materialization_hash,
            physical,
        )
        retention = (
            "REMATERIALIZATION_VERIFIED_CURRENT_ENVIRONMENT"
            if derivation.recovery_disposition == "RECOVERY_CLOSURE_VERIFIED"
            else "PHYSICAL_RETENTION_REQUIRED"
        )
        marker = seal_logical_identity(
            PanelPublicationMarker,
            {
                "legacy_snapshot_hash": snapshot_hash,
                "logical_panel_hash": revision.logical_panel_hash,
                "derivation_binding_hash": derivation.derivation_binding_hash,
                "physical_materialization_hash": physical.physical_materialization_hash,
                "logical_semantic_index_hash": semantic_index.index_hash,
                "retention_disposition": retention,
                "published_at": observed.astimezone(UTC),
            },
            "marker_hash",
        )
        self._store.publish_model("publication-markers", marker.marker_hash, marker)
        self._validate_publication(marker)
        self._store.publish_snapshot_mapping(marker)
        return marker

    def semantic_index(self, marker: PanelPublicationMarker) -> FeaturePanelLogicalSemanticIndex:
        """Load the logical semantic index named by a publication marker."""
        return self._store.load_model(
            "semantic-indexes",
            marker.logical_semantic_index_hash,
            FeaturePanelLogicalSemanticIndex,
        )

    def verify_snapshot(self, snapshot_hash: str) -> PanelPublicationMarker:
        """Read and validate the named publication without creating a mapping."""
        marker = self._store.marker_for_snapshot(snapshot_hash)
        if marker is None:
            raise ValueError("research_authoring.panel_logical_identity_unavailable")
        self._validate_publication(marker)
        self.semantic_index(marker)
        return marker

    def _build_logical_authorities(
        self,
        manifest: Mapping[str, object],
        *,
        on_chunk_digest: Callable[[Path, str], None] | None,
        reuse_source: PanelLogicalIdentityPublisher | None,
    ) -> tuple[
        PanelLogicalContentManifest,
        PanelLogicalRevision,
        FeaturePanelLogicalSemanticIndex,
        PanelPhysicalMaterializationManifest,
    ]:
        chunks = manifest.get("chunks")
        summary = manifest.get("safe_summary")
        if not isinstance(chunks, list) or not chunks or not isinstance(summary, dict):
            raise ValueError("feature_panel.logical_content_mismatch")
        lineage = summary.get("lineage")
        factor_summary = summary.get("factor_catalog_summary")
        if not isinstance(lineage, dict) or not isinstance(factor_summary, dict):
            raise ValueError("feature_panel.logical_content_mismatch")
        annual: list[PanelLogicalAnnualContent] = []
        physical_chunks: list[PanelPhysicalChunk] = []
        session_semantics: list[FeaturePanelLogicalSessionSemantic] = []
        all_sessions: list[date] = []
        factor_ids: tuple[str, ...] | None = None
        listing_ids: tuple[str, ...] | None = None
        # A Panel whose sessions hold their own members records its epochs in
        # the manifest; its rows are then judged session by session against
        # them, and its listing axis is the union the rows hold.
        membership_epochs = _membership_epochs(summary)
        published = (reuse_source or self)._published_years(
            dense=membership_epochs is None,
            snapshot_hash=str(manifest["snapshot_hash"]) if reuse_source is not None else None,
        )
        axis: set[str] = set()
        for year, year_chunks in _by_year(chunks).items():
            paths, factor_ids = self._year_files(year_chunks, factor_summary, factor_ids)
            raw_digests = tuple(verified_file_digest(path) for path in paths)
            annual_item, observed_listings, observed_sessions = _annual_content(
                paths,
                year,
                published.get(_parts_key(year_chunks, raw_digests)),
                factor_ids=factor_ids,
                expected_listing_ids=listing_ids if membership_epochs is None else None,
                membership_epochs=membership_epochs,
            )
            if listing_ids is None:
                listing_ids = observed_listings
            axis.update(observed_listings)
            annual.append(annual_item)
            all_sessions.extend(item.session_date for item in observed_sessions)
            session_semantics.extend(observed_sessions)
            annual_hash = canonical_hash(annual_item.model_dump(mode="json"))
            for path, raw_chunk, raw_digest in zip(paths, year_chunks, raw_digests, strict=True):
                physical_chunk = _physical_chunk(
                    path=path,
                    raw_chunk=raw_chunk,
                    raw_digest=raw_digest,
                    year=annual_item.year,
                    annual_hash=annual_hash,
                    schema_hash=str(manifest["schema_hash"]),
                )
                if on_chunk_digest is not None:
                    on_chunk_digest(path, physical_chunk.raw_digest)
                physical_chunks.append(physical_chunk)
        if factor_ids is None or listing_ids is None:
            raise ValueError("feature_panel.logical_content_mismatch")
        if membership_epochs is not None:
            listing_ids = tuple(sorted(axis))
        sessions = tuple(all_sessions)
        availability_semantics_hash = canonical_hash(
            {
                "active_listing_count": int(str(manifest["active_listing_count"])),
                "availability_count": int(summary.get("availability_count", 0)),
                "factor_catalog_summary": factor_summary,
            }
        )
        logical_values: dict[str, object] = {
            "sessions": sessions,
            "listing_ids": listing_ids,
            "factor_ids": factor_ids,
            "annual_content": tuple(annual),
            "availability_semantics_hash": availability_semantics_hash,
        }
        if membership_epochs is not None:
            logical_values["membership_epochs"] = membership_epochs
        logical_manifest = seal_logical_identity(
            PanelLogicalContentManifest, logical_values, "logical_manifest_hash"
        )
        listing_set_hash = listing_set_digest(listing_ids)
        if listing_set_hash != str(manifest["listing_set_hash"]):
            raise ValueError("feature_panel.logical_content_mismatch")
        revision = seal_logical_identity(
            PanelLogicalRevision,
            {
                "logical_manifest_hash": logical_manifest.logical_manifest_hash,
                "catalog_semantics_hash": str(lineage["catalog_hash"]),
                "cross_section_policy_hash": str(lineage["policy_hash"]),
                "listing_set_hash": listing_set_hash,
                "calendar_hash": logical_calendar_hash(sessions),
            },
            "logical_panel_hash",
        )
        semantic_index = build_logical_semantic_index(
            logical_panel_hash=revision.logical_panel_hash,
            catalog_semantics_hash=revision.catalog_semantics_hash,
            listing_set_hash=listing_set_hash,
            factor_ids=factor_ids,
            active_listing_count=len(listing_ids),
            sessions=tuple(session_semantics),
            membership_epochs=membership_epochs,
        )
        physical = seal_logical_identity(
            PanelPhysicalMaterializationManifest,
            {
                "logical_panel_hash": revision.logical_panel_hash,
                "physical_chunks": tuple(physical_chunks),
                # How these bytes were encoded: a fact of the record this hash
                # addresses, compared nowhere (LAWS.md ID6).
                "encoder_provenance": package_versions(("pyarrow",)),
            },
            "physical_materialization_hash",
        )
        return logical_manifest, revision, semantic_index, physical

    def _year_files(
        self,
        year_chunks: list[dict[str, object]],
        factor_summary: Mapping[str, object],
        factor_ids: tuple[str, ...] | None,
    ) -> tuple[list[Path], tuple[str, ...]]:
        """A year's chunk files in order, and the factor axis every one of them holds."""
        paths = []
        for raw_chunk in year_chunks:
            path = self._resolver.resolve_feature_panel_chunk_ref(
                uri=str(raw_chunk["uri"]),
                content_hash=str(raw_chunk["chunk_hash"]),
                metadata_hash=str(raw_chunk["metadata_hash"]),
            )
            paths.append(path)
            names = pq.read_schema(path).names
            observed_factors = tuple(name for name in names if name not in _RESERVED_COLUMNS)
            # ``factor_catalog_summary`` is a user-safe projection.  Some legacy
            # quarantined snapshots contain additional physical factor columns
            # that were no longer active when the summary was rendered.  The
            # Parquet schema is the exact machine axis authority; the summary
            # may only prove that every factor it names is present.
            if not {str(value) for value in factor_summary}.issubset(observed_factors):
                raise ValueError("feature_panel.logical_content_mismatch")
            if factor_ids is None:
                factor_ids = observed_factors
            elif observed_factors != factor_ids:
                raise ValueError("feature_panel.logical_content_mismatch")
        assert factor_ids is not None
        return paths, factor_ids

    def _published_years(
        self, *, dense: bool, snapshot_hash: str | None
    ) -> dict[tuple[tuple[str, str, str], ...], _Year]:
        """A published year's content, metadata and raw digests for its ordered chunks.

        Equal bytes give equal logical content, so an unchanged chunk's year is taken as published
        when that publication used this algorithm and this Panel's mode (dense or per-session
        membership), whose byte checks it then passed; `_annual_content` rechecks the rest.
        """
        marker = (
            self._store.latest_marker()
            if snapshot_hash is None
            else self._store.marker_for_snapshot(snapshot_hash)
        )
        if marker is None:
            return {}
        index = self.semantic_index(marker)
        revision = self._store.load_model(
            "revisions", marker.logical_panel_hash, PanelLogicalRevision
        )
        content = self._store.load_model(
            "content-manifests", revision.logical_manifest_hash, PanelLogicalContentManifest
        )
        if (
            index.slice_algorithm_identity != LOGICAL_SLICE_ALGORITHM_IDENTITY
            or (content.membership_epochs is None) != dense
        ):
            return {}
        physical = self._store.load_model(
            "physical-materializations",
            marker.physical_materialization_hash,
            PanelPhysicalMaterializationManifest,
        )
        annual = {item.year: item for item in content.annual_content}
        sessions: dict[int, list[FeaturePanelLogicalSessionSemantic]] = {}
        for item in index.sessions:
            sessions.setdefault(item.session_date.year, []).append(item)
        parts: dict[int, list[tuple[str, str, str]]] = {}
        for chunk in physical.physical_chunks:
            parts.setdefault(chunk.year, []).append(
                (chunk.legacy_chunk_hash, chunk.metadata_hash, chunk.raw_digest)
            )
        axis = content.listing_ids if dense else None
        return {
            tuple(keys): (annual[year], tuple(sessions[year]), axis) for year, keys in parts.items()
        }

    def _build_derivation(
        self, *, manifest: Mapping[str, object], revision: PanelLogicalRevision
    ) -> PanelDerivationBinding:
        summary = cast(dict[str, object], manifest["safe_summary"])
        lineage = cast(dict[str, object], summary["lineage"])
        snapshot_hash = str(manifest["snapshot_hash"])
        recipe = self._recipe_for_snapshot(snapshot_hash)
        recovery_binding = (
            self._closure_ledger.panel_binding(snapshot_hash)
            if self._closure_ledger is not None
            else None
        )
        if recovery_binding is not None and (
            recovery_binding.catalog_hash != str(lineage["catalog_hash"])
            or recovery_binding.sector_map_hash
            != (recipe.sector_map_hash if recipe is not None else recovery_binding.sector_map_hash)
        ):
            raise ValueError("feature_panel.logical_content_mismatch")
        return seal_logical_identity(
            PanelDerivationBinding,
            {
                "legacy_snapshot_hash": snapshot_hash,
                "legacy_panel_content_hash": str(manifest["panel_content_hash"]),
                "legacy_panel_binding_hash": str(manifest["panel_binding_hash"]),
                "logical_panel_hash": revision.logical_panel_hash,
                "manifest_revision": str(lineage["manifest_revision"]),
                "sector_revision": str(lineage["sector_revision"]),
                "sector_map_hash": recipe.sector_map_hash if recipe is not None else None,
                "catalog_hash": str(lineage["catalog_hash"]),
                "policy_hash": str(lineage["policy_hash"]),
                "spy_revision": str(lineage["spy_revision"]),
                "temporal_identity_hash": str(manifest["temporal_identity_hash"]),
                # The closure ledger's head is decided by how many listings each transition
                # writes, an execution parameter, so it stays out of the Panel's identity; the
                # ledger keeps it by snapshot. A legacy binding keeps its own.
                "closure_head_hash": None,
                "recovery_recipe_hash": recipe.recipe_hash if recipe is not None else None,
                "recovery_disposition": (
                    "RECOVERY_CLOSURE_VERIFIED"
                    if recipe is not None
                    else "PHYSICAL_RETENTION_REQUIRED"
                ),
            },
            "derivation_binding_hash",
        )

    def _recipe_for_snapshot(self, snapshot_hash: str) -> PanelDerivationRecipe | None:
        files = self._store.closure_store.files
        matches: set[str] = set()
        for name in files.names("retention-assessments"):
            data = files.read(f"retention-assessments/{name}")
            if name.endswith(".json") and data is not None:
                payload = json.loads(data.decode("utf-8"))
                if payload.get("snapshot_hash") != snapshot_hash:
                    continue
                assessment = PanelRetentionAssessment.model_validate(payload)
                if (
                    assessment.disposition == "REMATERIALIZATION_VERIFIED_CURRENT_ENVIRONMENT"
                    and assessment.recipe_hash is not None
                ):
                    matches.add(assessment.recipe_hash)
        if not matches:
            return None
        if len(matches) != 1:
            raise ValueError("feature_panel.logical_content_mismatch")
        return self._store.closure_store.load_model(
            category="recipes", content_hash=matches.pop(), model=PanelDerivationRecipe
        )

    def _validate_publication(self, marker: PanelPublicationMarker) -> None:
        revision = self._store.load_model(
            "revisions", marker.logical_panel_hash, PanelLogicalRevision
        )
        manifest = self._store.load_model(
            "content-manifests",
            revision.logical_manifest_hash,
            PanelLogicalContentManifest,
        )
        derivation = self._store.load_model(
            "derivation-bindings",
            marker.derivation_binding_hash,
            PanelDerivationBinding,
        )
        physical = self._store.load_model(
            "physical-materializations",
            marker.physical_materialization_hash,
            PanelPhysicalMaterializationManifest,
        )
        semantic = self.semantic_index(marker)
        if (
            derivation.logical_panel_hash != revision.logical_panel_hash
            or physical.logical_panel_hash != revision.logical_panel_hash
            or semantic.logical_panel_hash != revision.logical_panel_hash
            or manifest.logical_manifest_hash != revision.logical_manifest_hash
        ):
            raise ValueError("feature_panel.logical_content_mismatch")


def _membership_epochs(
    summary: Mapping[str, object],
) -> tuple[PanelLogicalMembershipEpoch, ...] | None:
    """The membership epochs a manifest records, or None for a dense Panel."""
    lineage = summary.get("lineage")
    basis = lineage.get("row_identity_basis") if isinstance(lineage, Mapping) else None
    membership = summary.get("membership")
    if basis is None:
        return None
    if not isinstance(membership, Mapping) or not isinstance(membership.get("epochs"), list):
        raise ValueError("feature_panel.logical_content_mismatch")
    epochs = tuple(
        PanelLogicalMembershipEpoch(
            first_session=date.fromisoformat(str(entry["first_session"])),
            last_session=date.fromisoformat(str(entry["last_session"])),
            member_count=int(str(entry["member_count"])),
            membership_hash=str(entry["membership_hash"]),
        )
        for entry in (
            cast(Mapping[str, object], item) for item in cast(list[object], membership["epochs"])
        )
    )
    if not epochs:
        raise ValueError("feature_panel.logical_content_mismatch")
    return epochs


def _annual_content(
    paths: list[Path],
    year: int,
    published: _Year | None,
    *,
    factor_ids: tuple[str, ...],
    expected_listing_ids: tuple[str, ...] | None,
    membership_epochs: tuple[PanelLogicalMembershipEpoch, ...] | None,
) -> tuple[
    PanelLogicalAnnualContent,
    tuple[str, ...],
    tuple[FeaturePanelLogicalSessionSemantic, ...],
]:
    """A chunk's year: as published for unchanged bytes, rechecked against this Panel, or built."""
    if published is None or published[0].year != year:
        columns = ["session_date", "listing_id", *factor_ids]
        return _build_annual_logical_content(
            table=pa.concat_tables(pq.read_table(path, columns=columns) for path in paths),
            year=year,
            factor_ids=factor_ids,
            expected_listing_ids=expected_listing_ids,
            membership_epochs=membership_epochs,
        )
    annual, sessions, listing_ids = published
    if membership_epochs is None:
        if listing_ids is None or (
            expected_listing_ids is not None and listing_ids != expected_listing_ids
        ):
            raise ValueError("feature_panel.logical_content_mismatch")
        return annual, listing_ids, sessions
    if any(
        _member_count(membership_epochs, item.session_date) != item.row_count for item in sessions
    ):
        raise ValueError("feature_panel.logical_content_mismatch")
    axis: set[str] = set()
    for path in paths:
        column = pq.read_table(path, columns=["listing_id"])["listing_id"]
        axis.update(str(value) for value in pc.unique(column).to_pylist())
    return annual, tuple(sorted(axis)), sessions


def _member_count(
    membership_epochs: tuple[PanelLogicalMembershipEpoch, ...], session: date
) -> int | None:
    """The member count of the epoch holding `session`, or None."""
    return next(
        (
            epoch.member_count
            for epoch in membership_epochs
            if epoch.first_session <= session <= epoch.last_session
        ),
        None,
    )


def _build_annual_logical_content(
    *,
    table: pa.Table,
    year: int,
    factor_ids: tuple[str, ...],
    expected_listing_ids: tuple[str, ...] | None,
    membership_epochs: tuple[PanelLogicalMembershipEpoch, ...] | None = None,
) -> tuple[
    PanelLogicalAnnualContent,
    tuple[str, ...],
    tuple[FeaturePanelLogicalSessionSemantic, ...],
]:
    dates = table["session_date"]
    listings = table["listing_id"].cast(pa.string())
    if dates.null_count or listings.null_count:
        raise ValueError("feature_panel.logical_content_mismatch")
    blocks = panel_session_blocks(dates)
    sessions = tuple(session for session, _start, _stop in blocks)
    if not sessions or any(session.year != year for session in sessions):
        raise ValueError("feature_panel.logical_content_mismatch")
    if sessions != tuple(sorted(set(sessions))):
        raise ValueError("feature_panel.logical_content_mismatch")
    # Each session's rows, in physical order. A dense Panel holds the same
    # listing block on every session; one with per-session membership holds
    # each session's members, as many as its epoch records, sorted.
    if membership_epochs is None:
        first = listings.slice(0, blocks[0][2])
        listing_ids = tuple(first.to_pylist())
        if expected_listing_ids is not None and listing_ids != expected_listing_ids:
            raise ValueError("feature_panel.logical_content_mismatch")
        if any(
            not listings.slice(start, stop - start).equals(first) for _day, start, stop in blocks
        ):
            raise ValueError("feature_panel.logical_content_mismatch")
    else:
        for session, start, stop in blocks:
            block = listings.slice(start, stop - start)
            expected = _member_count(membership_epochs, session)
            if expected != len(block) or (
                len(block) > 1
                and not pc.all(pc.less(block.slice(0, len(block) - 1), block.slice(1))).as_py()
            ):
                raise ValueError("feature_panel.logical_content_mismatch")
        listing_ids = tuple(sorted(pc.unique(listings).to_pylist()))
    key_hash = ordered_key_hash(table)
    # The annual column wire puts all validity bytes before any value bytes.
    # Take those from the part slices first, without flattening the values.
    factor_hashers = []
    for factor_id in factor_ids:
        digest = identity_blake3(b"PanelLogicalValueColumn\0")
        digest.update(factor_id.encode("utf-8"))
        digest.update(b"\0")
        digest.update(key_hash.encode("ascii"))
        digest.update(struct.pack(">Q", table.num_rows))
        for array in table[factor_id].chunks:
            digest.update(memoryview(_logical_validity(array)).cast("B"))
        factor_hashers.append(digest)

    # Both digests read each value lane from the same bounded slice. The row
    # wire needs interleaved lanes only for the batch being hashed.
    table = table.set_column(1, "listing_id", listings)
    row_digests = bytearray()
    axis = canonical_hash(factor_ids).encode("ascii")
    for batch in table.to_batches(max_chunksize=_LOGICAL_ROW_HASH_BATCH_ROWS):
        shape = (batch.num_rows, len(factor_ids))
        valid = np.empty(shape, dtype=np.uint8)
        bits = np.empty(shape, dtype="<u8")
        session_values, listing_values, *factor_values = batch.columns
        for index, (array, digest) in enumerate(zip(factor_values, factor_hashers, strict=True)):
            column_valid, column_bits = _column_mask_and_bits(array)
            valid[:, index] = column_valid
            bits[:, index] = column_bits
            digest.update(memoryview(column_bits).cast("B"))
        row_digests.extend(_logical_row_digests(session_values, listing_values, axis, valid, bits))
    factor_digests = tuple(
        PanelLogicalFactorDigest(factor_id=factor_id, value_null_digest=tagged_blake3(digest))
        for factor_id, digest in zip(factor_ids, factor_hashers, strict=True)
    )
    row_bytes = memoryview(row_digests)
    session_semantics: list[FeaturePanelLogicalSessionSemantic] = []
    for session, start, stop in blocks:
        session_semantics.append(
            FeaturePanelLogicalSessionSemantic(
                session_date=session,
                row_count=stop - start,
                ordered_logical_row_digest=_session_digest(
                    session, row_bytes[start * _ROW_DIGEST_BYTES : stop * _ROW_DIGEST_BYTES]
                ),
            )
        )
    annual = PanelLogicalAnnualContent(
        year=year,
        first_session=sessions[0],
        last_session=sessions[-1],
        session_count=len(sessions),
        row_count=table.num_rows,
        ordered_key_hash=key_hash,
        factor_digests=factor_digests,
    )
    return annual, listing_ids, tuple(session_semantics)


def _logical_validity(array: pa.Array) -> np.ndarray:
    valid: np.ndarray
    if not array.null_count:
        valid = np.ones(len(array), dtype=np.bool_)
    else:
        valid = np.asarray(array.is_valid().to_numpy(zero_copy_only=False), dtype=np.bool_)
    return valid


def _column_mask_and_bits(array: pa.Array) -> tuple[np.ndarray, np.ndarray]:
    if not pa.types.is_floating(array.type):
        raise ValueError("logical Panel factor column is not floating point")
    values = np.asarray(array.to_numpy(zero_copy_only=False), dtype="<f8")
    valid = _logical_validity(array)
    bits = np.ascontiguousarray(values).view("<u8")
    if array.null_count:
        bits = bits.copy()
        bits[~valid] = 0
    return valid, bits


def logical_session_digest(
    *,
    session: date,
    listing_ids: tuple[str, ...],
    factor_ids: tuple[str, ...],
    valid_matrix: np.ndarray,
    bits_matrix: np.ndarray,
    factor_axis_hash: str | None = None,
) -> str:
    """Hash one ordered logical session independently of physical row encoding."""
    valid = np.asarray(valid_matrix, dtype=np.uint8)
    bits = np.asarray(bits_matrix, dtype="<u8")
    expected_shape = (len(listing_ids), len(factor_ids))
    if valid.shape != expected_shape or bits.shape != expected_shape:
        raise ValueError("logical Panel session matrix differs from its axes")
    rows = _logical_row_digests(
        pa.repeat(pa.scalar(session, type=pa.date32()), len(listing_ids)),
        pa.array(listing_ids, type=pa.string()),
        (factor_axis_hash or canonical_hash(factor_ids)).encode("ascii"),
        valid,
        bits,
    )
    return _session_digest(session, memoryview(rows))


def _session_digest(session: date, row_digests: memoryview) -> str:
    digest = identity_blake3(b"FeaturePanelLogicalSession\0")
    digest.update(session.isoformat().encode("ascii"))
    digest.update(struct.pack(">I", len(row_digests) // _ROW_DIGEST_BYTES))
    digest.update(row_digests)
    return tagged_blake3(digest)


def _matrix_rows(matrix: np.ndarray) -> pa.Array:
    width = matrix.shape[1] * matrix.itemsize
    return pa.Array.from_buffers(
        pa.binary(width), len(matrix), [None, pa.py_buffer(np.ascontiguousarray(matrix))]
    ).cast(pa.binary())


def _logical_row_digests(
    sessions: pa.Array, listings: pa.Array, axis: bytes, valid: np.ndarray, bits: np.ndarray
) -> bytearray:
    """Pack the original row messages in Arrow, then hash their byte ranges with BLAKE3."""
    result = bytearray()
    copy_prefix = identity_blake3(b"FeaturePanelLogicalRow\0").copy
    for start in range(0, len(sessions), _LOGICAL_ROW_HASH_BATCH_ROWS):
        count = min(_LOGICAL_ROW_HASH_BATCH_ROWS, len(sessions) - start)
        stop = start + count
        packed = pc.binary_join_element_wise(
            sessions.slice(start, count).cast(pa.string()).cast(pa.binary()),
            length_prefixed_listings(listings.slice(start, count)),
            pa.scalar(axis),
            _matrix_rows(valid[start:stop]),
            _matrix_rows(bits[start:stop]),
            pa.scalar(b""),
        )
        _, offsets, content = packed.buffers()
        boundaries = memoryview(offsets).cast("i")
        data = memoryview(content)
        for index in range(count):
            row = copy_prefix()
            row.update(data[boundaries[index] : boundaries[index + 1]])
            result.extend(row.digest())
    return result


def _physical_chunk(
    *,
    path: Path,
    raw_chunk: Mapping[str, object],
    raw_digest: str,
    year: int,
    annual_hash: str,
    schema_hash: str,
) -> PanelPhysicalChunk:
    metadata = pq.ParquetFile(path).metadata
    codecs = {
        str(metadata.row_group(group).column(column).compression)
        for group in range(metadata.num_row_groups)
        for column in range(metadata.row_group(group).num_columns)
    }
    return PanelPhysicalChunk(
        year=year,
        logical_annual_hash=annual_hash,
        legacy_chunk_hash=str(raw_chunk["chunk_hash"]),
        uri=str(raw_chunk["uri"]),
        raw_digest=raw_digest,
        byte_count=path.stat().st_size,
        row_count=int(str(raw_chunk["row_count"])),
        part=int(str(raw_chunk["part"])) if raw_chunk.get("part") else None,
        schema_hash=schema_hash,
        metadata_hash=str(raw_chunk["metadata_hash"]),
        compression_codecs=tuple(sorted(codecs)),
        parquet_created_by=metadata.created_by,
    )


__all__ = [
    "PanelLogicalArtifactStore",
    "PanelLogicalIdentityPublisher",
    "logical_session_digest",
]


def _parts_key(
    chunks: list[dict[str, object]], raw_digests: tuple[str, ...]
) -> tuple[tuple[str, str, str], ...]:
    """A year's key binds its parts' declared identities to their verified bytes, in order."""
    return tuple(
        (str(item["chunk_hash"]), str(item["metadata_hash"]), digest)
        for item, digest in zip(chunks, raw_digests, strict=True)
    )


def _by_year(chunks: list[object]) -> dict[int, list[dict[str, object]]]:
    """A manifest's chunks by year, each year's in part order.

    A year is one logical record however it is stored: a whole-year chunk, or its sub-year
    parts in session order, read as the one table they concatenate to.
    """
    if not all(isinstance(item, dict) for item in chunks):
        raise ValueError("feature_panel.logical_content_mismatch")
    by_year: dict[int, list[dict[str, object]]] = {}
    for item in sorted(cast(list[dict[str, object]], chunks), key=panel_chunk_order):
        by_year.setdefault(int(str(item["year"])), []).append(item)
    return by_year
