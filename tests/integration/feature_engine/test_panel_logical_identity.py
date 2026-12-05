from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.control.workspace_runtime.artifacts import ArtifactResolver
from alphalattice.control.workspace_runtime.verified_facts import verified_file_digest
from alphalattice.foundation.feature_engine.panels.closure_artifacts import (
    PanelClosureArtifactStore,
)
from alphalattice.foundation.feature_engine.panels.logical_contracts import PanelLogicalRevision
from alphalattice.foundation.feature_engine.panels.logical_identity import (
    PanelLogicalArtifactStore,
    PanelLogicalIdentityPublisher,
    logical_session_digest,
)


@pytest.mark.proves("feature_engine.logical_identity_moves_only_with_content")
def test_physical_encoding_and_provenance_do_not_change_logical_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolver = ArtifactResolver(tmp_path / "artifacts")
    first, second = (
        _publish_fixture(
            resolver,
            suffix=suffix,
            values=(0.0, -0.0, 1.0, np.nan),
            valid=(True, True, True, True),
            metadata_note=note,
        )
        for suffix, note in (("first", "physical-a"), ("second", "physical-b"))
    )
    store = PanelLogicalArtifactStore(PanelClosureArtifactStore(resolver))
    publisher = PanelLogicalIdentityPublisher(resolver=resolver, store=store)
    assert not hasattr(publisher, "publish_equivalence_attestation")

    from alphalattice.capabilities.domain_contracts.bounded_memo import stage_digests
    from alphalattice.foundation.feature_engine.panels import (
        logical_contracts,
        logical_semantic_index,
    )

    records: list[tuple[Path, str]] = []
    logical_hashes: dict[str, list[str]] = {
        "PanelLogicalContentManifest": [],
        "PanelLogicalRevision": [],
        "FeaturePanelLogicalSemanticIndex": [],
    }

    def counted(payload):
        digest = canonical_hash(payload)
        kind = payload.get("kind") if isinstance(payload, dict) else None
        if kind in logical_hashes:
            logical_hashes[kind].append(digest)
        return digest

    monkeypatch.setattr(logical_contracts, "canonical_hash", counted)
    monkeypatch.setattr(logical_semantic_index, "canonical_hash", counted)
    with stage_digests():
        first_marker = publisher.publish_snapshot(
            first,
            published_at=_now(),
            on_chunk_digest=lambda path, digest: records.append((path, digest)),
        )
        assert publisher.verify_snapshot(first_marker.legacy_snapshot_hash) == first_marker
    first_hashes = {kind: hashes.copy() for kind, hashes in logical_hashes.items()}
    assert all(len(hashes) == 1 for hashes in first_hashes.values())
    for hashes in logical_hashes.values():
        hashes.clear()
    with stage_digests():
        assert publisher.verify_snapshot(first_marker.legacy_snapshot_hash) == first_marker
        second_marker = publisher.publish_snapshot(second, published_at=_now())
    assert logical_hashes == first_hashes
    manifest = resolver.load_feature_panel_manifest(first)
    chunks = {
        resolver.resolve_feature_panel_chunk_ref(
            uri=chunk["uri"],
            content_hash=chunk["chunk_hash"],
            metadata_hash=chunk["metadata_hash"],
        )
        for chunk in manifest["chunks"]
    }
    assert len(records) == len(chunks)
    assert dict(records) == {path: verified_file_digest(path) for path in chunks}
    assert first_marker.logical_panel_hash == second_marker.logical_panel_hash
    assert first_marker.physical_materialization_hash != second_marker.physical_materialization_hash
    assert first_marker.retention_disposition == "PHYSICAL_RETENTION_REQUIRED"
    assert publisher.publish_snapshot(first, published_at=_later()) == first_marker


@pytest.mark.proves("feature_engine.logical_identity_moves_only_with_content")
@pytest.mark.parametrize(
    ("changed_values", "changed_valid"),
    [
        pytest.param((-0.0, -0.0, 1.0, np.nan), (True, True, True, True), id="signed-zero"),
        pytest.param((0.0, -0.0, 1.0, np.nan), (True, True, True, False), id="null-mask"),
        pytest.param((0.0, -0.0, 2.0, np.nan), (True, True, True, True), id="value"),
    ],
)
def test_signed_zero_null_mask_and_values_rotate_logical_identity(
    tmp_path: Path,
    changed_values: tuple[float, ...],
    changed_valid: tuple[bool, ...],
) -> None:
    assert (
        logical_session_digest(
            session=date(2026, 1, 2),
            listing_ids=("A", "\u5236"),
            factor_ids=("first", "second"),
            valid_matrix=np.array([[1, 1], [0, 1]], dtype=np.uint8),
            bits_matrix=np.array([[-0.0, 7.0], [0.0, -8.0]], dtype="<f8").view("<u8"),
        )
        == "blake3:84dc7aa09f3cdec246620d599e5e4c1392a3660f2e937ae3a558c8daa3ef557b"
    )
    resolver = ArtifactResolver(tmp_path / "artifacts")
    baseline = _publish_fixture(
        resolver,
        suffix="baseline",
        values=(0.0, -0.0, 1.0, np.nan),
        valid=(True, True, True, True),
    )
    changed = _publish_fixture(
        resolver,
        suffix="changed",
        values=changed_values,
        valid=changed_valid,
    )
    publisher = PanelLogicalIdentityPublisher(
        resolver=resolver,
        store=PanelLogicalArtifactStore(PanelClosureArtifactStore(resolver)),
    )

    assert publisher.publish_snapshot(baseline, published_at=_now()).logical_panel_hash != (
        publisher.publish_snapshot(changed, published_at=_now()).logical_panel_hash
    )


@pytest.mark.proves("feature_engine.logical_identity_moves_only_with_content")
def test_policy_rotates_revision_without_changing_logical_content_manifest(
    tmp_path: Path,
) -> None:
    resolver = ArtifactResolver(tmp_path / "artifacts")
    first = _publish_fixture(
        resolver,
        suffix="policy-a",
        values=(1.0, 2.0, 3.0, 4.0),
        valid=(True, True, True, True),
        policy_hash=canonical_hash("policy-a"),
    )
    second = _publish_fixture(
        resolver,
        suffix="policy-b",
        values=(1.0, 2.0, 3.0, 4.0),
        valid=(True, True, True, True),
        policy_hash=canonical_hash("policy-b"),
    )
    store = PanelLogicalArtifactStore(PanelClosureArtifactStore(resolver))
    publisher = PanelLogicalIdentityPublisher(resolver=resolver, store=store)
    first_marker = publisher.publish_snapshot(first, published_at=_now())
    second_marker = publisher.publish_snapshot(second, published_at=_now())
    first_revision = store.load_model(
        "revisions", first_marker.logical_panel_hash, PanelLogicalRevision
    )
    second_revision = store.load_model(
        "revisions", second_marker.logical_panel_hash, PanelLogicalRevision
    )

    assert first_revision.logical_manifest_hash == second_revision.logical_manifest_hash
    assert first_revision.logical_panel_hash != second_revision.logical_panel_hash


@pytest.mark.proves("feature_engine.logical_identity_moves_only_with_content")
def test_logical_semantic_index_binds_panel_factor_axis_and_selected_sessions(
    tmp_path: Path,
) -> None:
    resolver = ArtifactResolver(tmp_path / "artifacts")
    manifest = _publish_fixture(
        resolver,
        suffix="index",
        values=(1.0, 2.0, 3.0, 4.0),
        valid=(True, True, True, True),
    )
    store = PanelLogicalArtifactStore(PanelClosureArtifactStore(resolver))
    publisher = PanelLogicalIdentityPublisher(resolver=resolver, store=store)
    marker = publisher.publish_snapshot(manifest, published_at=_now())
    index = publisher.semantic_index(marker)

    selected = (date(2026, 1, 2),)
    assert index.slice_hash(selected) == index.slice_hash(selected)
    assert index.logical_panel_hash == marker.logical_panel_hash
    assert index.factor_ids == ("factor_a",)
    with pytest.raises(ValueError, match="outside"):
        index.slice_hash((date(2025, 1, 2),))


@pytest.mark.proves("feature_engine.logical_identity_moves_only_with_content")
def test_legacy_safe_summary_may_be_subset_of_physical_factor_axis(
    tmp_path: Path,
) -> None:
    resolver = ArtifactResolver(tmp_path / "artifacts")
    manifest = _publish_fixture(
        resolver,
        suffix="legacy-summary-subset",
        values=(1.0, 2.0, 3.0, 4.0),
        valid=(True, True, True, True),
        include_legacy_extra_factor=True,
    )
    publisher = PanelLogicalIdentityPublisher(
        resolver=resolver,
        store=PanelLogicalArtifactStore(PanelClosureArtifactStore(resolver)),
    )

    marker = publisher.publish_snapshot(manifest, published_at=_now())
    index = publisher.semantic_index(marker)

    assert index.factor_ids == ("factor_a", "legacy_factor")


@pytest.mark.proves("feature_engine.current_pointer_swaps_fail_closed")
def test_current_pointer_compare_and_swap_is_fail_closed(tmp_path: Path) -> None:
    resolver = ArtifactResolver(tmp_path / "artifacts")
    first = _publish_fixture(
        resolver,
        suffix="one",
        values=(1.0, 2.0, 3.0, 4.0),
        valid=(True, True, True, True),
    )
    second = _publish_fixture(
        resolver,
        suffix="two",
        values=(1.0, 2.0, 3.0, 5.0),
        valid=(True, True, True, True),
    )
    store = PanelLogicalArtifactStore(PanelClosureArtifactStore(resolver))
    publisher = PanelLogicalIdentityPublisher(resolver=resolver, store=store)
    first_marker = publisher.publish_snapshot(first, published_at=_now())
    second_marker = publisher.publish_snapshot(second, published_at=_now())

    store.compare_and_swap_current(expected_marker_hash=None, next_marker=first_marker)
    with pytest.raises(ValueError, match="identity_migration_cas_failed"):
        store.compare_and_swap_current(
            expected_marker_hash=canonical_hash("different-current-marker"),
            next_marker=second_marker,
        )
    assert store.current_marker() == first_marker


@pytest.mark.proves("feature_engine.logical_identity_moves_only_with_content")
def test_an_unchanged_chunk_is_taken_as_published(tmp_path: Path, monkeypatch) -> None:
    """A chunk the current publication holds gives its year as published, equal to a build."""
    reads: list[object] = []
    read_table = pq.read_table
    monkeypatch.setattr(
        pq, "read_table", lambda *a, **k: reads.append(k.get("columns")) or read_table(*a, **k)
    )
    markers = []
    kept = {"suffix": "kept", "values": (1.0, 2.0, 3.0, 4.0), "valid": (True,) * 4}
    for mode in ("cold", "warm", "copied"):
        resolver = ArtifactResolver(tmp_path / mode)
        store = PanelLogicalArtifactStore(PanelClosureArtifactStore(resolver))
        publisher = PanelLogicalIdentityPublisher(resolver=resolver, store=store)
        later = _publish_fixture(
            resolver, **kept, temporal_identity_hash=canonical_hash("later-session-axis")
        )
        source = None
        if mode == "warm":
            publisher.publish_snapshot(_publish_fixture(resolver, **kept), published_at=_now())
        elif mode == "copied":
            original = ArtifactResolver(tmp_path / "original")
            source = PanelLogicalIdentityPublisher(
                resolver=original,
                store=PanelLogicalArtifactStore(PanelClosureArtifactStore(original)),
            )
            same_snapshot = _publish_fixture(
                original, **kept, temporal_identity_hash=canonical_hash("later-session-axis")
            )
            source.publish_snapshot(same_snapshot, published_at=_now())
        markers.append(publisher.publish_snapshot(later, published_at=_now(), reuse_source=source))
    cold, *reused = markers
    for marker in reused:
        for field in (
            "logical_panel_hash",
            "logical_semantic_index_hash",
            "physical_materialization_hash",
        ):
            assert getattr(cold, field) == getattr(marker, field), field
    assert reads == [["session_date", "listing_id", "factor_a"]] * 3  # reuse reads no rows


def _publish_fixture(
    resolver: ArtifactResolver,
    *,
    suffix: str,
    values: tuple[float, ...],
    valid: tuple[bool, ...],
    metadata_note: str = "same",
    policy_hash: str = canonical_hash("policy-a"),
    catalog_hash: str = canonical_hash("factor-catalog"),
    include_legacy_extra_factor: bool = False,
    temporal_identity_hash: str = canonical_hash("first-session-axis"),
) -> str:
    manifest_revision = canonical_hash("market-manifest")
    sector_revision = canonical_hash("sector-revision")
    schema_hash = canonical_hash("panel-schema")
    sessions = (date(2026, 1, 2), date(2026, 1, 5))
    listings = ("L01", "L02")
    factor_values = pa.array(values, mask=np.logical_not(valid), type=pa.float64())
    columns: dict[str, object] = {
        "manifest_revision": [manifest_revision] * 4,
        "sector_revision": [sector_revision] * 4,
        "catalog_hash": [catalog_hash] * 4,
        "policy_hash": [policy_hash] * 4,
        "session_date": pa.array(
            [sessions[0], sessions[0], sessions[1], sessions[1]], type=pa.date32()
        ),
        "listing_id": [listings[0], listings[1], listings[0], listings[1]],
        "row_hash": [canonical_hash([suffix, index]) for index in range(4)],
        "materialization_receipt_hash": [canonical_hash("materialization-receipt")] * 4,
        "factor_a": factor_values,
    }
    if include_legacy_extra_factor:
        columns["legacy_factor"] = pa.array((4.0, 3.0, 2.0, 1.0), type=pa.float64())
    from alphalattice.foundation.data_layer.panel_storage import PanelArtifactResolver

    table = pa.Table.from_pydict(columns)
    resolver = PanelArtifactResolver(resolver.root)
    chunk_hash = canonical_hash(["chunk", suffix])
    descriptor = resolver.publish_feature_panel_chunk(
        table=table,
        content_hash=chunk_hash,
        metadata={
            "panel_binding_hash": canonical_hash(["binding", suffix]),
            "calendar_year": "2026",
            "schema_hash": schema_hash,
            "note": metadata_note,
        },
    )
    safe_summary = {
        "availability_count": 2,
        "factor_catalog_summary": {
            "factor_a": {
                "available_session_count": 2,
                "coverage_failure_count": 0,
                "null_ratio": 0.0,
                "small_sector_warning_count": 0,
                "unavailable_session_count": 0,
                "zero_mad_count": 0,
            }
        },
        "lineage": {
            "manifest_revision": manifest_revision,
            "sector_revision": sector_revision,
            "catalog_hash": catalog_hash,
            "policy_hash": policy_hash,
            "spy_revision": canonical_hash("spy-revision"),
        },
    }
    identity = {
        "kind": "FeaturePanelSnapshotManifest",
        "panel_binding_hash": canonical_hash(["binding", suffix]),
        "panel_content_hash": canonical_hash(["legacy-content", suffix]),
        "history_start": sessions[0].isoformat(),
        "as_of_session": sessions[-1].isoformat(),
        "knowledge_cutoff_at": _now().isoformat(),
        "temporal_identity_hash": temporal_identity_hash,
        "active_listing_count": 2,
        "listing_set_hash": canonical_hash(listings),
        "schema_hash": schema_hash,
        "chunks": [
            {
                "year": 2026,
                "first_session": sessions[0].isoformat(),
                "last_session": sessions[-1].isoformat(),
                "row_count": 4,
                "chunk_hash": chunk_hash,
                "metadata_hash": descriptor.metadata_hash,
                "uri": descriptor.uri,
            }
        ],
        "safe_summary": safe_summary,
    }
    snapshot_hash = canonical_hash(identity)
    descriptor = resolver.publish_feature_panel_manifest(
        payload={**identity, "snapshot_hash": snapshot_hash}, snapshot_hash=snapshot_hash
    )
    return descriptor.uri


def _now() -> datetime:
    return datetime(2026, 8, 7, tzinfo=UTC)


def _later() -> datetime:
    return datetime(2026, 8, 7, 0, 1, tzinfo=UTC)


@pytest.mark.proves("feature_engine.logical_identity_moves_only_with_content")
def test_the_write_batch_does_not_enter_a_panels_derivation_binding(tmp_path: Path) -> None:
    """Regression: the Feature closure's head is decided by how many listings each
    transition writes, an execution parameter, and it entered every Panel's derivation binding;
    two closures of one Panel that differ only in their heads publish one binding, without one."""

    from alphalattice.foundation.feature_engine.panels.logical_contracts import (
        PanelDerivationBinding,
    )

    def published(head: str, root: Path) -> PanelDerivationBinding:
        resolver = ArtifactResolver(root / "artifacts")
        manifest = _publish_fixture(resolver, suffix="batch", values=(1.0,) * 4, valid=(True,) * 4)
        ledger = SimpleNamespace(
            panel_binding=lambda _snapshot: SimpleNamespace(
                catalog_hash=canonical_hash("factor-catalog"),
                sector_map_hash=None,
                closure_head_hash=head,
            )
        )
        store = PanelLogicalArtifactStore(PanelClosureArtifactStore(resolver))
        publisher = PanelLogicalIdentityPublisher(
            resolver=resolver,
            store=store,
            closure_ledger=ledger,  # type: ignore[arg-type]
        )
        marker = publisher.publish_snapshot(manifest, published_at=_now())
        binding: PanelDerivationBinding = store.load_model(
            "derivation-bindings", marker.derivation_binding_hash, PanelDerivationBinding
        )
        return binding

    eight = published(canonical_hash("eight-listings-head"), tmp_path / "eight")
    sixteen = published(canonical_hash("sixteen-listings-head"), tmp_path / "16")
    assert eight.closure_head_hash is None
    assert eight == sixteen
