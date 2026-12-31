"""Publication ends when research can resolve the Panel, not when a file exists.

A Panel used to be "published" with a manifest, chunks and a lifecycle entry, and
`WorkspaceResearchAuthorityResolver` still refused it with
`snapshot_handle_unresolved` because no semantic index existed. The index was
built lazily by whoever happened to ask, so every Panel this product published
was complete by the publisher's standard and unusable by the research path.

The handoff is bounded by a gate that already existed: a Panel with no Feature
Input Gateway admission is one research must not read, and its index is withheld
on purpose. Completing the handoff unconditionally would have converted that
deliberate refusal into an accident. That gate also creates a durable state
nothing used to leave: admission arrives later, and the published Panel stays
unresolvable forever because no path ever revisits it.

Recovery had the matching gap: a build that failed after the base closure was
indistinguishable from one that never finished it, so the only recovery anybody
could describe was starting over -- which is how 452 completed listings were
discarded once. And "terminal" was asserted rather than derived, so a Panel with
an active snapshot and no semantic index reported the same stage as one research
could actually use.
"""

from __future__ import annotations

import errno
import os
from datetime import UTC, date, datetime
from functools import partial
from pathlib import Path
from typing import Any, cast

import pytest

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.control.workspace_runtime.artifacts import ArtifactResolver
from alphalattice.control.workspace_runtime.mutation_gate import WorkspaceMutationGate
from alphalattice.foundation.data_layer.panel_storage import PanelArtifactResolver
from alphalattice.foundation.feature_engine.contracts import FeatureBuildStage
from alphalattice.foundation.feature_engine.panels.artifacts import (
    PanelArtifactCompositionOwner,
)
from alphalattice.foundation.feature_engine.panels.semantic_index import (
    FeaturePanelSemanticIndex,
    FeaturePanelSemanticIndexService,
)
from alphalattice.foundation.feature_engine.publication.persistence import (
    FeatureClosureDisposition,
)
from alphalattice.foundation.feature_engine.publication.snapshots import (
    FeaturePanelSnapshotPublisher,
)
from alphalattice.foundation.feature_engine.runtime.service import FeatureFoundationService
from alphalattice.foundation.market_data_ops.sources.manifest import (
    ManifestListing,
    MarketProfile,
    UniverseManifest,
)
from tests._support.identity_fixtures import fixture_digest as _hash

NOW = datetime(2026, 8, 19, 13, tzinfo=UTC)
PROFILE_ID = "panel-handoff-fixture"


SNAPSHOT_HASH = _hash("snapshot")
MANIFEST_URI = ArtifactResolver.feature_panel_manifest_uri(SNAPSHOT_HASH)


def _manifest() -> UniverseManifest:
    profile = MarketProfile(
        market_profile_id=PROFILE_ID,
        display_name="Panel handoff fixture",
        market="US",
        currency="USD",
        calendar_id="XNYS",
        provider="fixture",
        daily_price_basis="unadjusted",
        manifest_as_of=NOW.date(),
        data_validity_class="CURRENT_UNIVERSE_RESEARCH_ONLY",
    )
    return UniverseManifest(
        manifest_id=PROFILE_ID,
        profile=profile,
        listings=(
            ManifestListing(
                listing_id="listing-a", symbol="AAA", mic="XNYS", provider_symbol="AAA"
            ),
        ),
        revision_sha256=_hash("manifest"),
        universe_membership_basis="CURRENT_ACTIVE_SURVIVORS",
        is_point_in_time_historical=False,
    )


class _StubPanelState:
    """Only the two durable questions the stage classification actually asks."""

    def __init__(self, *, snapshot: dict[str, object] | None, gateway_qualified: bool) -> None:
        self.snapshot = snapshot
        self.gateway_qualified = gateway_qualified
        self.disclosure_calls = 0

    def feature_panel_snapshot_for_active(self, market_profile_id: str) -> dict[str, object] | None:
        assert market_profile_id == PROFILE_ID
        return self.snapshot

    def feature_input_quality_disclosure(
        self, *, result_manifest_revision: str
    ) -> dict[str, object]:
        self.disclosure_calls += 1
        return {"gateway_qualified": self.gateway_qualified}


class _StubClosure:
    def __init__(self, disposition: FeatureClosureDisposition) -> None:
        self.disposition = disposition
        self.expected_listing_ids: tuple[str, ...] = ()

    def closure_disposition(
        self, catalog_hash: str, *, expected_listing_ids: Any
    ) -> FeatureClosureDisposition:
        self.expected_listing_ids = tuple(expected_listing_ids)
        return self.disposition


class _PoisonedFeatureState:
    """Any Feature-store access at all fails the test that touches it."""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"semantic-index recovery read the Feature store: {name}")


class _StubMarketData:
    """A workspace whose Universe journal has no bootstrap yet: the manifest is the axis."""

    @staticmethod
    def universe_bootstrap(market_profile_id: str) -> None:
        return None

    @staticmethod
    def membership_events(market_profile_id: str) -> tuple[object, ...]:
        return ()

    @staticmethod
    def research_listing_sources(manifest: Any) -> dict[str, str]:
        # Without a bootstrap the store's coverage is the manifest itself,
        # every member admitted by this revision.
        return {item.listing_id: manifest.revision_sha256 for item in manifest.listings}


def _service(
    *,
    resolver: ArtifactResolver,
    panel_state: _StubPanelState,
    closure: _StubClosure,
) -> FeatureFoundationService:
    """The real service, given only the collaborators this question needs.

    ``_durable_build_stage`` reads the closure owner, the Panel state, the
    artifact resolver and the Universe journal (for the calculation axis the
    closure must hold) and nothing else, so the rest stay unbuilt rather
    than faked into something that looks like a workspace.
    """

    return FeatureFoundationService(
        market_data=cast(Any, _StubMarketData()),
        feature_state=cast(Any, None),
        panel_state=cast(Any, panel_state),
        manifest=_manifest(),
        provider=cast(Any, None),
        mutation_gate=WorkspaceMutationGate(),
        panel_artifacts=PanelArtifactCompositionOwner(resolver),
        feature_persistence=cast(Any, closure),
        sector_activation=cast(Any, None),
    )


def _publish_index(resolver: ArtifactResolver, *, catalog_hash: str) -> FeaturePanelSemanticIndex:
    identity = {
        "kind": "FeaturePanelSemanticIndex",
        "panel_snapshot_hash": SNAPSHOT_HASH,
        "panel_content_hash": _hash("panel-content"),
        "catalog_hash": catalog_hash,
        "listing_set_hash": _hash("listing-set"),
        "active_listing_count": 1,
        "calendar_hash": canonical_hash([date(2026, 8, 5)]),
        "slice_algorithm_identity": "ordered-session-row-hash-digest",
        "sessions": [
            {
                "session_date": "2026-08-05",
                "row_count": 1,
                "ordered_row_hash_digest": _hash("ordered-rows"),
            }
        ],
    }
    index = FeaturePanelSemanticIndex(**identity, index_hash=str(canonical_hash(identity)))
    resolver.publish_feature_panel_semantic_index(
        payload=index.model_dump(mode="json"), index_hash=index.index_hash
    )
    return index


def test_recovery_stages_name_one_recovery_each() -> None:
    """Recovery stages name one recovery each."""

    assert {stage.value for stage in FeatureBuildStage} == {
        "base_closure_incomplete",
        "base_closure_complete_panel_pending",
        "transition_recovery_pending",
        "closure_authority_unavailable",
        "panel_published_awaiting_gateway_admission",
        "panel_semantic_index_pending",
        "terminal_panel_complete",
    }


@pytest.mark.parametrize(
    ("disposition", "expected"),
    [
        ("CLOSURE_ABSENT", FeatureBuildStage.BASE_CLOSURE_INCOMPLETE),
        ("MEMBERSHIP_INCOMPLETE", FeatureBuildStage.BASE_CLOSURE_INCOMPLETE),
        ("TRANSITION_RECOVERY_PENDING", FeatureBuildStage.TRANSITION_RECOVERY_PENDING),
        ("CLOSURE_AUTHORITY_UNAVAILABLE", FeatureBuildStage.CLOSURE_AUTHORITY_UNAVAILABLE),
    ],
)
def test_the_closure_owner_decides_the_closure_half_of_the_stage(
    tmp_path: Path, disposition: str, expected: FeatureBuildStage
) -> None:
    """The closure owner decides the closure half of the stage."""

    resolver = ArtifactResolver(tmp_path / "artifacts")
    closure = _StubClosure(cast(FeatureClosureDisposition, disposition))
    panel_state = _StubPanelState(
        snapshot={"snapshot_hash": SNAPSHOT_HASH, "manifest_uri": MANIFEST_URI},
        gateway_qualified=True,
    )
    service = _service(resolver=resolver, panel_state=panel_state, closure=closure)
    # A published, gateway-qualified, fully indexed Panel sits underneath, so the
    # only reason any of these is not terminal is the closure itself.
    _publish_index(resolver, catalog_hash=service.catalog.binding.catalog_hash)
    panel_state.snapshot = {
        "snapshot_hash": SNAPSHOT_HASH,
        "manifest_uri": MANIFEST_URI,
        "catalog_hash": service.catalog.binding.catalog_hash,
    }

    assert service._durable_build_stage() == expected
    assert closure.expected_listing_ids == ("listing-a",)


def _check_an_active_snapshot_without_a_semantic_index_is_not_terminal(
    tmp_path: Path, _monkeypatch: pytest.MonkeyPatch
) -> None:
    """An active snapshot without a semantic index is not terminal."""

    resolver = ArtifactResolver(tmp_path / "artifacts")
    closure = _StubClosure("MEMBERSHIP_COMPLETE")
    panel_state = _StubPanelState(snapshot=None, gateway_qualified=True)
    service = _service(resolver=resolver, panel_state=panel_state, closure=closure)
    catalog_hash = service.catalog.binding.catalog_hash

    assert service._durable_build_stage() == FeatureBuildStage.BASE_CLOSURE_COMPLETE_PANEL_PENDING

    # A snapshot produced by some other catalog is not this build's Panel.
    panel_state.snapshot = {
        "snapshot_hash": SNAPSHOT_HASH,
        "manifest_uri": MANIFEST_URI,
        "catalog_hash": _hash("other-catalog"),
    }
    assert service._durable_build_stage() == FeatureBuildStage.BASE_CLOSURE_COMPLETE_PANEL_PENDING

    panel_state.snapshot = {
        "snapshot_hash": SNAPSHOT_HASH,
        "manifest_uri": MANIFEST_URI,
        "catalog_hash": catalog_hash,
    }
    panel_state.gateway_qualified = False
    assert (
        service._durable_build_stage()
        == FeatureBuildStage.PANEL_PUBLISHED_AWAITING_GATEWAY_ADMISSION
    ), "a Panel whose inputs the Gateway never admitted is gated, not indexed and not terminal"

    panel_state.gateway_qualified = True
    assert service._durable_build_stage() == FeatureBuildStage.PANEL_SEMANTIC_INDEX_PENDING

    _publish_index(resolver, catalog_hash=catalog_hash)
    assert service._durable_build_stage() == FeatureBuildStage.TERMINAL_PANEL_COMPLETE


class _RecordingIndexOwner:
    """Stands in for the one real index writer, and counts what it is asked to do."""

    def __init__(self, resolver: ArtifactResolver, *, catalog_hash: str) -> None:
        self.resolver = resolver
        self.catalog_hash = catalog_hash
        self.calls: list[str] = []

    def obtain(self, panel_manifest_ref: str) -> tuple[FeaturePanelSemanticIndex, str, bool]:
        self.calls.append(panel_manifest_ref)
        index = _publish_index(self.resolver, catalog_hash=self.catalog_hash)
        return index, "playpen://feature-panel/semantic-index/" + index.index_hash, True


def _publisher(
    *, resolver: ArtifactResolver, panel_state: _StubPanelState, index_owner: Any
) -> FeaturePanelSnapshotPublisher:
    return FeaturePanelSnapshotPublisher(
        feature_state=cast(Any, _PoisonedFeatureState()),
        panel_state=cast(Any, panel_state),
        resolver=resolver,
        mutation_gate=WorkspaceMutationGate(),
        recovery_binding=cast(Any, None),
        logical_identity=cast(Any, None),
        semantic_index=cast(Any, index_owner),
    )


def test_semantic_index_recovery_recomputes_no_feature_value(tmp_path: Path) -> None:
    """Semantic index recovery recomputes no feature value."""

    resolver = ArtifactResolver(tmp_path / "artifacts")
    from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog

    catalog_hash = str(FeatureCatalog.load().binding.catalog_hash)
    panel_state = _StubPanelState(
        snapshot={
            "snapshot_hash": SNAPSHOT_HASH,
            "manifest_uri": MANIFEST_URI,
            "catalog_hash": catalog_hash,
        },
        gateway_qualified=True,
    )
    index_owner = _RecordingIndexOwner(resolver, catalog_hash=catalog_hash)
    publisher = _publisher(resolver=resolver, panel_state=panel_state, index_owner=index_owner)

    assert resolver.find_feature_panel_semantic_index(panel_snapshot_hash=SNAPSHOT_HASH) is None
    assert publisher.complete_semantic_index_handoff(manifest=_manifest()) == SNAPSHOT_HASH
    assert index_owner.calls == [MANIFEST_URI]
    assert resolver.find_feature_panel_semantic_index(panel_snapshot_hash=SNAPSHOT_HASH) is not None

    # Idempotent: a second maintenance cycle must not write a second index, and
    # must not ask the owner to derive one it already has.
    assert publisher.complete_semantic_index_handoff(manifest=_manifest()) is None
    assert index_owner.calls == [MANIFEST_URI]


def test_recovery_respects_the_gate_that_withheld_the_index(tmp_path: Path) -> None:
    """Recovery respects the gate that withheld the index."""

    resolver = ArtifactResolver(tmp_path / "artifacts")
    from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog

    catalog_hash = str(FeatureCatalog.load().binding.catalog_hash)
    panel_state = _StubPanelState(
        snapshot={
            "snapshot_hash": SNAPSHOT_HASH,
            "manifest_uri": MANIFEST_URI,
            "catalog_hash": catalog_hash,
        },
        gateway_qualified=False,
    )
    index_owner = _RecordingIndexOwner(resolver, catalog_hash=catalog_hash)
    publisher = _publisher(resolver=resolver, panel_state=panel_state, index_owner=index_owner)

    assert publisher.complete_semantic_index_handoff(manifest=_manifest()) is None
    assert index_owner.calls == []
    assert resolver.find_feature_panel_semantic_index(panel_snapshot_hash=SNAPSHOT_HASH) is None

    # The admission arrives later, and the same path finishes the handoff.
    panel_state.gateway_qualified = True
    assert publisher.complete_semantic_index_handoff(manifest=_manifest()) == SNAPSHOT_HASH
    assert index_owner.calls == [MANIFEST_URI]


def _check_panel_part_reuse(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq

    from alphalattice.control.workspace_runtime.artifacts import artifact_metadata_hash
    from alphalattice.foundation.data_layer import history_runtime
    from alphalattice.foundation.data_layer.panel_storage import open_panel_manifest_part

    resolver = PanelArtifactResolver(tmp_path)
    rows = pa.table(
        {
            "session_date": pa.array([date(2026, 1, 5)], type=pa.date32()),
            "listing_id": ["listing-a"],
            "row_hash": [_hash("row")],
            "zeta": [-0.0],
        }
    )
    digest = _hash("part")
    metadata = {
        "panel_binding_hash": _hash("binding"),
        "calendar_year": "2026",
        "schema_hash": _hash("schema"),
    }

    body = resolver._feature_panel_chunk_path(digest)
    body.parent.mkdir(parents=True)
    attributes = {
        b"alphalattice.snapshot_kind": b"FeaturePanelChunk",
        b"alphalattice.chunk_hash": digest.encode(),
        **{f"alphalattice.{key}".encode(): value.encode() for key, value in metadata.items()},
    }
    pq.write_table(rows.replace_schema_metadata(attributes), body, compression="zstd")
    original = body.read_bytes()

    original_stat = body.stat()
    uninstalled = tmp_path / "uninstalled-data"
    monkeypatch.setenv(history_runtime.DATA_ROOT_ENV, str(uninstalled))
    assert history_runtime.store() is None
    reopened = open_panel_manifest_part(
        resolver,
        {
            "uri": resolver.feature_panel_chunk_uri(digest),
            "chunk_hash": digest,
            "metadata_hash": artifact_metadata_hash(attributes),
        },
    )
    assert reopened.rows().replace_schema_metadata(None).equals(rows)
    assert not uninstalled.exists()
    assert body.stat().st_mtime_ns == original_stat.st_mtime_ns

    with pytest.raises(ValueError, match=r"feature_panel\.chunk_commitment_conflict"):
        resolver.publish_feature_panel_chunk(
            table=rows,
            content_hash=digest,
            metadata=metadata | {"calendar_year": "2025"},
        )
    assert body.read_bytes() == original
    assert list(body.parent.iterdir()) == [body]


def _commit_compatibility_part(resolver, part):
    from alphalattice.control.workspace_runtime.artifacts import feature_panel_manifest_identity

    content = {
        "kind": "FeaturePanelSnapshotManifest",
        "chunks": [
            {
                "uri": part.uri,
                "chunk_hash": part.content_hash,
                "metadata_hash": part.metadata_hash,
                "row_count": 1,
                **({"storage": part.storage.to_payload()} if part.storage is not None else {}),
            },
        ],
    }
    snapshot = feature_panel_manifest_identity(content, ensure_ascii=False)
    content["snapshot_hash"] = snapshot
    return resolver.publish_feature_panel_manifest(payload=content, snapshot_hash=snapshot)


def _change_catalog_panel_date(artifact_id: str) -> None:
    from alphalattice.foundation.data_layer import history
    from alphalattice.foundation.data_layer.panel_catalog import PART_ROWS

    store = history.store()
    assert store is not None
    column = "value_" + b"session_date".hex()
    store.lake.execute(
        f"UPDATE {PART_ROWS} SET {column} = ? WHERE artifact_id = ?",
        (date(2026, 1, 6), artifact_id),
    ).complete()


def _check_committed_compatibility_part(tmp_path, monkeypatch, *, case: str) -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq

    from alphalattice.control.workspace_runtime.artifacts import artifact_metadata_hash
    from alphalattice.control.workspace_runtime.verified_facts import verified_file_digest
    from alphalattice.foundation.data_layer import history, panel_storage
    from alphalattice.foundation.data_layer.panel_catalog import PART_KIND, PanelFileSeal
    from alphalattice.foundation.data_layer.panel_storage import (
        PublishedPanelChunk,
        admit_workspace_panel_files,
        open_panel_manifest_part,
    )

    root, original, second = (tmp_path / name for name in ("data", "first", "second"))
    original.mkdir()
    second.mkdir()
    monkeypatch.setenv(history.DATA_ROOT_ENV, str(root))
    history.open_history("panel", "Panel", original, root)
    try:
        first = PanelArtifactResolver(original / "artifacts")
        rows = pa.table({"session_date": pa.array([date(2026, 1, 5)], type=pa.date32())})
        digest, metadata = _hash("shared chunk"), {"calendar_year": "2026"}
        legacy = case in {"damaged", "cross-volume"}
        first_path = first._feature_panel_chunk_path(digest)
        if legacy:
            first_path.parent.mkdir(parents=True)
            attributes = {
                b"alphalattice.snapshot_kind": b"FeaturePanelChunk",
                b"alphalattice.chunk_hash": digest.encode(),
                b"alphalattice.calendar_year": b"2026",
            }
            pq.write_table(rows.replace_schema_metadata(attributes), first_path, compression="zstd")
            part = PublishedPanelChunk(
                "feature-panel-chunk",
                digest,
                artifact_metadata_hash(attributes),
                first.feature_panel_chunk_uri(digest),
                None,
            )
            sealed = pq.read_table(first_path)
            admit_workspace_panel_files(
                original,
                lambda: [
                    PanelFileSeal(
                        PART_KIND,
                        digest,
                        sealed.schema.serialize().to_pybytes(),
                        verified_file_digest(first_path),
                        sealed.num_rows,
                    )
                ],
            )
            manifest = _commit_compatibility_part(first, part)
            if case == "damaged":
                checks = []
                digest_file = panel_storage.verified_file_digest

                def checked(path, **kwargs):
                    if path.suffix == ".json":
                        checks.append(path)
                    return digest_file(path, **kwargs)

                with monkeypatch.context() as observation:
                    observation.setattr(panel_storage, "verified_file_digest", checked)
                    assert _commit_compatibility_part(first, part) == manifest
                assert not checks
        else:
            part = first.publish_feature_panel_chunk(
                table=rows, content_hash=digest, metadata=metadata
            )
            if case == "catalog-damaged":
                assert part.storage is not None
                artifact = part.storage.artifact_id
                _change_catalog_panel_date(artifact)
                with pytest.raises(
                    ValueError, match=f"feature_panel.chunk_commitment_conflict: {artifact}"
                ):
                    _commit_compatibility_part(first, part)
                return
            _commit_compatibility_part(first, part)
        if case == "damaged":
            from alphalattice.capabilities.domain_contracts.spans import collect

            descriptor = {
                "uri": part.uri,
                "chunk_hash": digest,
                "metadata_hash": part.metadata_hash,
            }
            opened = open_panel_manifest_part(first, descriptor)
            with collect() as timing, opened.value_reader() as (_, read):
                selected = read(["session_date"])
                assert read(["session_date"]) is selected
                all_values = read(None)
                assert all_values is not selected and all_values.equals(sealed)
            decodes = [
                row["count"]
                for row in timing.rows()
                if row["detail"] == "panel_compatibility_parquet_decode"
            ]
            assert sum(decodes) == 2

            from weakref import ref

            with opened.digest_reader() as (_, read):
                projection = read(["session_date"])
                assert projection.equals(sealed.select(["session_date"]))
                held = ref(projection)
                del projection
                assert held() is None

            replacement = sealed.set_column(0, "session_date", pa.array([date(2026, 1, 6)]))
            pq.write_table(replacement, first_path)
            with pytest.raises(ValueError, match=r"^feature_panel\.chunk_commitment_conflict$"):
                open_panel_manifest_part(
                    first,
                    {"uri": part.uri, "chunk_hash": digest, "metadata_hash": part.metadata_hash},
                ).rows()
        else:
            second_id = history.workspace_on_log(second, "Second Panel")
            other = PanelArtifactResolver(second / "artifacts")
            cross_volume = case == "cross-volume"
            link_sources = []

            def refuse_cross_volume_link(source, _target):
                link_sources.append(source)
                raise OSError(errno.EXDEV, "different device")

            with monkeypatch.context() as links:
                if cross_volume:
                    links.setattr(os, "link", refuse_cross_volume_link)
                reused = other.publish_feature_panel_chunk(
                    table=rows, content_hash=digest, metadata=metadata
                )
            assert reused.storage is not None
            if cross_volume:
                assert reused.content_hash == part.content_hash
                assert reused.metadata_hash == part.metadata_hash
                kept = open_panel_manifest_part(
                    first,
                    {"uri": part.uri, "chunk_hash": digest, "metadata_hash": part.metadata_hash},
                )
                assert kept.rows().equals(sealed, check_metadata=True)
                assert first_path.is_file()
            else:
                assert reused == part
                assert not first_path.exists()
            assert link_sources == []
            assert not other._feature_panel_chunk_path(digest).exists()
            _commit_compatibility_part(other, reused)
            workspace_path = Path("\\\\?\\" + str(second)) if os.name == "nt" else second
            reopened = open_panel_manifest_part(
                PanelArtifactResolver(workspace_path / "artifacts"),
                {
                    "uri": reused.uri,
                    "chunk_hash": reused.content_hash,
                    "metadata_hash": reused.metadata_hash,
                    "storage": reused.storage.to_payload(),
                },
            )
            assert reopened.rows().replace_schema_metadata(None).equals(rows)
            log = history.holding()
            holds = log.read(
                "SELECT count(*), count(DISTINCT l.artifact_id), max(l.root_id = ?) "
                "FROM live_ref l JOIN artifact a USING (artifact_id) "
                "JOIN definition d ON d.definition_id = a.type_id AND d.version = a.type_version "
                "WHERE a.content_digest = ? AND d.name = ? AND l.root_kind = 'workspace'",
                (second_id, digest, PART_KIND),
            )
            assert [tuple(row) for row in holds] == [(2, 2 if cross_volume else 1, 1)]
    finally:
        history.close_history()


def _check_an_admitted_feature_input(tmp_path, monkeypatch) -> None:
    """An admitted Feature input resolves by its admission while its bytes hold it."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    from alphalattice.control.workspace_runtime.artifacts import (
        ArtifactDescriptor,
        artifact_metadata_hash,
    )
    from alphalattice.control.workspace_runtime.verified_facts import verified_file_digest
    from alphalattice.foundation.data_layer import arrays, history
    from alphalattice.foundation.data_layer.panel_catalog import FEATURE_INPUT_KIND, PanelFileSeal
    from alphalattice.foundation.data_layer.panel_storage import (
        admit_workspace_panel_files,
        publish_feature_input_file,
    )

    root, workspace = tmp_path / "data", tmp_path / "workspace"
    workspace.mkdir()
    monkeypatch.setenv(history.DATA_ROOT_ENV, str(root))
    history.open_history("panel", "Panel", workspace, root)
    try:
        resolver = PanelArtifactResolver(workspace / "artifacts")
        digest = _hash("feature input")
        attributes = {
            b"alphalattice.snapshot_kind": b"FeatureInputSnapshot",
            b"alphalattice.snapshot_hash": digest.encode(),
        }
        rows = pa.table({"close": [1.0]}).replace_schema_metadata(attributes)
        path = resolver._feature_input_path(digest)
        sealed = []
        write = arrays.write_sealed_file

        def recorded(target, body):
            physical = write(target, body)
            sealed.append((target, physical))
            return physical

        with monkeypatch.context() as observation:
            observation.setattr(arrays, "write_sealed_file", recorded)
            publish_feature_input_file(path, rows)
        assert sealed == [(path, verified_file_digest(path))]
        admit_workspace_panel_files(
            workspace,
            lambda: [
                PanelFileSeal(
                    FEATURE_INPUT_KIND,
                    digest,
                    rows.schema.serialize().to_pybytes(),
                    verified_file_digest(path),
                    rows.num_rows,
                )
            ],
        )
        descriptor = ArtifactDescriptor(
            "feature-input",
            digest,
            artifact_metadata_hash(attributes),
            resolver.feature_input_uri(digest),
        )
        assert resolver.resolve_feature_input(descriptor) == path
        pq.write_table(pa.table({"close": [2.0]}).replace_schema_metadata(attributes), path)
        with pytest.raises(ValueError, match=r"^feature_panel\.chunk_commitment_conflict$"):
            resolver.resolve_feature_input(descriptor)
    finally:
        history.close_history()


def _check_daily_panel_admission(tmp_path, monkeypatch, *, catalog: bool) -> None:
    """Daily stops at Data's refusal before composing workspace readiness."""
    from types import SimpleNamespace

    import pyarrow as pa

    from alphalattice.control.product_host.maintenance import data_update
    from alphalattice.control.workspace_runtime.artifacts import ArtifactResolver
    from tests._support.identity_fixtures import fixture_digest
    from tests._support.surfaces_0210 import surface_history

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    profile = SimpleNamespace(
        market="US",
        currency="USD",
        provider="yfinance",
        calendar_id="XNYS_XNAS",
        daily_price_basis="split_adjusted",
        market_profile_id="test-market",
    )
    revision = fixture_digest("a")
    manifest = SimpleNamespace(revision_sha256=revision, profile=profile)
    readiness = SimpleNamespace(active_manifest_id="manifest", active_manifest_revision=revision)
    market = SimpleNamespace(
        readiness=SimpleNamespace(load=lambda _: readiness),
        database=None,
        load_universe_manifest=lambda _: manifest,
    )
    digest = fixture_digest("b")
    snapshot_hash = fixture_digest("d")
    catalog_hash = fixture_digest("e")
    panel = {
        "snapshot_hash": snapshot_hash,
        "chunks": [
            {
                "chunk_hash": digest,
                "uri": ArtifactResolver.feature_panel_chunk_uri(digest),
                "metadata_hash": fixture_digest("c"),
            }
        ],
    }
    monkeypatch.setattr(
        data_update,
        "PanelStateRepository",
        lambda *_args, **_kwargs: SimpleNamespace(
            feature_panel_snapshot_for_active=lambda _: {
                "manifest_uri": "panel",
                "snapshot_hash": snapshot_hash,
                "catalog_hash": catalog_hash,
                "manifest_revision": revision,
            }
        ),
    )
    monkeypatch.setattr(ArtifactResolver, "load_feature_panel_manifest", lambda *_: panel)
    binding = SimpleNamespace(
        market_profile_id=profile.market_profile_id, feature_catalog_hash=catalog_hash
    )
    if catalog:
        with surface_history(workspace):
            resolver = PanelArtifactResolver(workspace / "artifacts")
            rows = pa.table({"session_date": pa.array([date(2026, 1, 5)], type=pa.date32())})
            part = resolver.publish_feature_panel_chunk(
                table=rows, content_hash=digest, metadata={}
            )
            assert part.storage is not None
            artifact = part.storage.artifact_id
            panel["chunks"][0].update(
                metadata_hash=part.metadata_hash, storage=part.storage.to_payload()
            )
            _change_catalog_panel_date(artifact)

            def reached_readiness(*_args, **_kwargs):
                pytest.fail("Daily passed the corrupt Panel to workspace readiness")

            monkeypatch.setattr(data_update, "build_workspace_readiness", reached_readiness)
            with pytest.raises(
                ValueError, match=f"feature_panel.chunk_commitment_conflict: {artifact}"
            ):
                data_update._read_workspace_inputs(
                    workspace, binding, market, allow_transition=False
                )
        return

    body = ArtifactResolver(workspace / "artifacts")._feature_panel_chunk_path(digest)
    resolve = Path.resolve

    def resolve_panel_path(path, *args, **kwargs):
        if path == body:
            return tmp_path / "outside.parquet"
        return resolve(path, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", resolve_panel_path)
    with pytest.raises(ValueError, match=r"^workspace_data_update\.path_escapes_workspace$"):
        data_update._read_workspace_inputs(workspace, binding, market, allow_transition=False)


def _check_failed_panel_catalog_commit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import pyarrow as pa

    from alphalattice.foundation.data_layer import history, history_runtime
    from alphalattice.foundation.feature_engine.panels.closure_artifacts import (
        PanelClosureArtifactStore,
    )

    root, workspace = tmp_path / "data", tmp_path / "workspace"
    workspace.mkdir()
    monkeypatch.setenv(history.DATA_ROOT_ENV, str(root))
    history.open_history("panel", "Panel", workspace, root)
    try:
        resolver = PanelArtifactResolver(workspace / "artifacts")
        rows = pa.table({"session_date": pa.array([date(2026, 1, 5)], type=pa.date32())})
        digest = _hash("chunk")
        metadata = {"calendar_year": "2026"}
        store = history_runtime.store()
        assert store is not None

        import duckdb

        execute = duckdb.DuckDBPyConnection.execute
        staged = False

        def refuse_commit(connection, statement, *args, **kwargs):
            nonlocal staged
            if "INSERT INTO lake.results.panel_body" in statement:
                execute(connection, statement, *args, **kwargs)
                staged = True
                raise RuntimeError("catalog commit refused")
            return execute(connection, statement, *args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(duckdb.DuckDBPyConnection, "execute", refuse_commit)
            with pytest.raises(RuntimeError, match="catalog commit refused"):
                resolver.publish_feature_panel_chunk(
                    table=rows, content_hash=digest, metadata=metadata
                )
        assert staged
        assert not list((resolver.root / "feature-panel").rglob("*"))
        assert store.lake.execute("SELECT count(*) FROM lake.results.panel_body").fetchall() == [
            (0,)
        ]
        second = tmp_path / "second"
        second.mkdir()
        history.workspace_on_log(second, "Second Panel")
        other = PanelArtifactResolver(second / "artifacts")
        admitted = other.publish_feature_panel_chunk(
            table=rows, content_hash=digest, metadata=metadata
        )
        second_manifest = _commit_compatibility_part(other, admitted)
        part = resolver.publish_feature_panel_chunk(
            table=rows, content_hash=digest, metadata=metadata
        )
        first_manifest = _commit_compatibility_part(resolver, part)
        assert part == admitted
        assert first_manifest == second_manifest
        assert not resolver._feature_panel_chunk_path(digest).exists()
        assert not other._feature_panel_chunk_path(digest).exists()
        assert store.lake.execute(
            "SELECT content_hash, row_count, storage_form FROM lake.results.panel_body"
        ).fetchall() == [(part.content_hash, 1, "arrow")]
        assert store.lake.execute("SELECT count(*) FROM lake.results.panel_part").fetchall() == [
            (1,)
        ]
        holds = store.log.read(
            "SELECT count(*) FROM live_ref WHERE artifact_id = ? AND root_kind = 'workspace'",
            (part.storage.artifact_id,),
        )
        assert holds[0][0] == 2
        closure = PanelClosureArtifactStore(resolver)
        proofs = (
            ("records", _hash("receipt"), {"kind": "receipt"}),
            ("records", _hash("marker"), {"kind": "marker"}),
        )
        staged = False
        with monkeypatch.context() as patch:
            patch.setattr(duckdb.DuckDBPyConnection, "execute", refuse_commit)
            with pytest.raises(RuntimeError, match="catalog commit refused"):
                closure.publish_proofs(proofs)
        assert staged
        assert all(not closure.holds(category, digest) for category, digest, _ in proofs)

        closure.publish_proofs(proofs)
        assert all(
            closure.load_json(category=category, content_hash=digest) == payload
            for category, digest, payload in proofs
        )
        snapshots = store.log.read(
            "SELECT DISTINCT json_extract(shape, '$.catalog_snapshot') FROM artifact"
            " WHERE content_digest IN (?, ?)",
            tuple(digest for _, digest, _ in proofs),
        )
        assert len(snapshots) == 1 and snapshots[0][0] is not None
    finally:
        history.close_history()


def _check_a_catalog_part_requires_its_exact_hold(tmp_path, monkeypatch) -> None:
    """Read a real catalog body through its workspace hold and committed extent."""
    import json
    import math
    import os
    import sys

    import pyarrow as pa

    from alphalattice.capabilities.data.errors import DataError
    from alphalattice.capabilities.domain_contracts.bounded_memo import stage_digests
    from alphalattice.control.workspace_runtime.artifacts import (
        artifact_metadata_hash,
        feature_panel_manifest_identity,
    )
    from alphalattice.control.workspace_runtime.verified_facts import full_content_proof
    from alphalattice.foundation.data_layer import governance, history, history_runtime
    from alphalattice.foundation.data_layer.panel_catalog import (
        BODY_ROWS,
        PART_ROWS,
        PanelStorageBinding,
        publish_panel_part,
    )
    from alphalattice.foundation.data_layer.panel_storage import (
        PanelPartRead,
        bind_panel_input,
        open_panel_manifest_part,
        open_panel_manifest_parts,
        open_panel_part,
        panel_files_stand,
        panel_storage_facts,
        verify_panel_manifest_files,
        verify_panel_manifest_parts,
    )
    from alphalattice.kernel.identity import blake3_filename, file_facts

    root, workspace = tmp_path / "data", tmp_path / "workspace"
    workspace.mkdir()
    monkeypatch.setenv(history.DATA_ROOT_ENV, str(root))
    history.open_history("panel", "Panel", workspace, root)
    try:
        store = history.store()
        resolver = PanelArtifactResolver(workspace / "artifacts")
        digest = _hash("catalog part")
        metadata = {b"test-panel-schema": b"sealed"}
        later, earlier = date(2026, 1, 6), date(2026, 1, 5)
        rows = pa.table(
            {
                "session_date": pa.array([later, earlier, earlier], type=pa.date32()),
                "listing_id": ["a", "a", "b"],
                "factor": pa.array([-0.0, None, float("nan")]),
            }
        ).replace_schema_metadata(metadata)
        for reserved, refusal in (
            ({"snapshot_kind": "Other"}, "not a FeaturePanelChunk"),
            ({"chunk_hash": "other"}, "does not match requested URI"),
        ):
            with pytest.raises(ValueError, match=refusal):
                resolver.publish_feature_panel_chunk(
                    table=rows, content_hash=digest, metadata=reserved
                )
        workspace_id = history.kept_file_workspace(workspace)
        admitted = store.publish_panel_part(rows, content_hash=digest, workspace=workspace_id)
        binding = PanelStorageBinding(admitted.artifact_id, admitted.catalog_snapshot)
        chunk = {
            "uri": resolver.feature_panel_chunk_uri(digest),
            "chunk_hash": digest,
            "metadata_hash": artifact_metadata_hash(metadata),
            "storage": binding.to_payload(),
        }
        original = {key: value for key, value in chunk.items() if key != "storage"}
        assert feature_panel_manifest_identity(
            {"chunks": [chunk]}
        ) == feature_panel_manifest_identity({"chunks": [original]})
        part = open_panel_manifest_part(resolver, chunk)
        assert open_panel_manifest_parts(resolver, [chunk, chunk]) == (part, part)
        batches = list(
            part.batches(
                ["listing_id", "factor"], PanelPartRead(sessions=(earlier, later), batch_size=1)
            )
        )
        assert len(batches) == 3
        projected = pa.Table.from_batches(batches)
        assert projected.schema.equals(
            rows.select(["listing_id", "factor"]).schema, check_metadata=True
        )
        assert projected["listing_id"].to_pylist() == ["a", "a", "b"]
        values = projected["factor"].to_pylist()
        assert math.copysign(1.0, values[0]) == -1.0 and values[1] is None and math.isnan(values[2])
        with pytest.raises(
            ValueError, match=f"feature_panel.chunk_unserved: {binding.artifact_id}"
        ):
            open_panel_manifest_part(PanelArtifactResolver(tmp_path / "other" / "artifacts"), chunk)
        # A part this address opened before is admitted again, never served on its descriptor.
        claim = {k: v for k, v in original.items() if k != "chunk_hash"} | {"storage": binding}
        other = PanelArtifactResolver(tmp_path / "other" / "artifacts")
        with pytest.raises(
            ValueError, match=f"feature_panel.chunk_unserved: {binding.artifact_id}"
        ):
            open_panel_part(other, content_hash=digest, held=part, **claim)

        measured = panel_storage_facts(resolver, [chunk])
        assert panel_storage_facts(resolver, [chunk, chunk]) == measured
        assert measured.compressed_bytes == measured.reachable_bytes
        assert measured.compressed_bytes is not None and measured.compressed_bytes > 0
        assert measured.uncompressed_bytes is not None and measured.uncompressed_bytes > 0

        physical_date = "value_" + b"session_date".hex()

        def change_date(value):
            store.lake.execute(
                f"UPDATE {PART_ROWS} SET {physical_date} = ? WHERE artifact_id = ? AND row_no = 0",
                (value, binding.artifact_id),
            ).complete()

        store.lake.execute(
            "CALL ducklake_flush_inlined_data('lake', schema_name => ?, table_name => ?)",
            ("results", "panel_part"),
        ).complete()
        monkeypatch.setattr(file_facts, "RACY_SECONDS", 0)
        assert part.rows(["session_date"])["session_date"].to_pylist()[0] == later
        (carried_digest,) = store.lake.execute(
            f"SELECT body_digest FROM {BODY_ROWS} WHERE artifact_id = ?", (binding.artifact_id,)
        ).fetchone()
        seen = []

        def observe(frame, event, _arg):
            code = frame.f_code
            if (
                event == "call"
                and code.co_name in {"_panel_files", "_stream_seal"}
                and Path(code.co_filename).name == "panel_catalog.py"
            ):
                seen.append((code.co_name, frame.f_back.f_code.co_name))

        previous = sys.getprofile()
        sys.setprofile(observe)
        try:
            with stage_digests():
                current = open_panel_manifest_part(resolver, chunk)
                assert current.rows(["session_date"])["session_date"].to_pylist()[0] == later
            store.publish_panel_part(
                rows, content_hash=_hash("another catalog part"), workspace=workspace_id
            )
            with stage_digests():
                (current, _) = open_panel_manifest_parts(resolver, [chunk, chunk])
                assert current.rows(["session_date"])["session_date"].to_pylist()[0] == later
                assert (
                    store.read_panel_part(binding.artifact_id, columns=["session_date"])[
                        "session_date"
                    ].to_pylist()[0]
                    == later
                )
                carried = publish_panel_part(
                    store,
                    rows,
                    content_hash=digest,
                    workspace=workspace_id,
                    carried_digest=carried_digest,
                )
                assert carried.artifact_id == binding.artifact_id
        finally:
            sys.setprofile(previous)
        assert seen == [("_stream_seal", "_array_seal")] * 2

        seen.clear()
        sys.setprofile(observe)
        try:
            with full_content_proof():
                for _ in range(2):
                    assert part.rows(["session_date"])["session_date"].to_pylist()[0] == later
        finally:
            sys.setprofile(previous)
        assert seen == [("_stream_seal", "_verify_panel_seal")]

        (filename,) = store.lake.execute(
            f"SELECT filename FROM {PART_ROWS} WHERE artifact_id = ? LIMIT 1",
            (binding.artifact_id,),
        ).fetchone()
        path = Path(filename)
        original = path.read_bytes()
        original_stamp = path.stat()
        path.write_bytes(original[:-1] + b"!")
        os.utime(path, ns=(original_stamp.st_atime_ns, original_stamp.st_mtime_ns))
        try:
            with pytest.raises(
                ValueError, match=f"feature_panel.chunk_commitment_conflict: {binding.artifact_id}"
            ):
                part.rows(["listing_id"])
        finally:
            path.write_bytes(original)

        publish_results = type(store).publish_results

        def publish_different_body(owner, bodies):
            physical = bodies["panel_part"]
            date_field = physical.schema.field(physical_date)
            changed = physical.set_column(
                physical.schema.get_field_index(physical_date),
                date_field,
                pa.repeat(pa.scalar(earlier, type=date_field.type), physical.num_rows),
            )
            commit = publish_results(owner, {**bodies, "panel_part": changed})
            owner.lake.execute(
                "CALL ducklake_flush_inlined_data('lake', schema_name => ?, table_name => ?)",
                ("results", "panel_part"),
            ).complete()
            return commit

        # The descriptor seals the caller's Arrow values. The committed file has its own bytes.
        with monkeypatch.context() as publication:
            publication.setattr(type(store), "publish_results", publish_different_body)
            replaced = store.publish_panel_part(
                rows, content_hash=_hash("different committed body"), workspace=workspace_id
            )
            with pytest.raises(DataError, match=r"Panel part commitment conflict") as refused:
                store.read_panel_part(replaced.artifact_id, columns=["session_date"])
            assert refused.value.failure.code == "data_layer.panel_commitment_conflict"

        name = resolver.panel_document("manifests", digest)
        resolver.panel_files.write(name, b"{}")
        files = verify_panel_manifest_files(resolver, digest, [chunk, chunk])
        assert {held for held, _ in files} >= {resolver.panel_files.place(name)}
        assert [held.name for held, _ in files if held.suffix != ".json"] == [path.name]
        assert panel_files_stand(files)
        hidden = path.with_suffix(".withheld")
        path.rename(hidden)
        try:
            assert not panel_files_stand(files)  # a missing body sends a recheck to the whole read
            for read in (
                lambda: part.rows(["listing_id"]),
                lambda: verify_panel_manifest_parts(resolver, [chunk, chunk]),
            ):
                with pytest.raises(
                    ValueError,
                    match=f"feature_panel.chunk_commitment_conflict: .*{binding.artifact_id}",
                ):
                    read()
        finally:
            hidden.rename(path)

        with stage_digests():
            assert part.rows(["session_date"])["session_date"].to_pylist()[0] == later
            change_date(date(2026, 1, 7))
            message = f"feature_panel.chunk_commitment_conflict: {binding.artifact_id}"
            with pytest.raises(ValueError, match=message):
                open_panel_manifest_part(resolver, chunk).rows(["session_date"])
            parts = open_panel_manifest_parts(resolver, [chunk, chunk])
            with pytest.raises(ValueError, match=message):
                list(parts[0].batches(["listing_id"], PanelPartRead(sessions=(later,))))
        change_date(later)

        holder, proofs = bind_panel_input(resolver, [chunk])
        assert holder == workspace_id
        worker = tmp_path / "consumer"
        worker.mkdir()
        history.close_history()
        history.open_history("consumer", "Consumer", worker, root)
        document = tmp_path / "manifest.json"
        document.write_text(
            json.dumps({"panel_source_workspace_id": holder, "panel_parts": proofs}),
            encoding="utf-8",
        )
        input_hash = _hash("retained worker input")
        directory = blake3_filename(input_hash)
        history.keep_research_input(input_hash, [(f"{directory}/manifest.json", document)])
        store = history.store()
        governance.record_workspace_status(store.log, holder, "deleted")
        store.log.flush()
        worker_root = history.research_input_root(input_hash, worker)
        view = PanelArtifactResolver(worker_root / directory / "source" / "artifacts")
        assert not view._feature_panel_chunk_path(digest).exists()
        assert open_panel_manifest_part(view, chunk).rows(["listing_id"]).to_pylist() == [
            {"listing_id": listing} for listing in ("a", "a", "b")
        ]
        # Under the binding, several parts open together on one held catalog session, each
        # matched to the binding's proof as a single open is.
        sessions = []
        session = history_runtime.catalog_session

        def counted_session(*args, **kwargs):
            sessions.append(args)
            return session(*args, **kwargs)

        with monkeypatch.context() as counting:
            counting.setattr(history_runtime, "catalog_session", counted_session)
            batched = open_panel_manifest_parts(view, [chunk, chunk, chunk])
        assert len(sessions) == 1
        assert {part.rows(["listing_id"])["listing_id"].to_pylist()[2] for part in batched} == {"b"}
        altered = [
            (content, meta, _hash("another body"), held) for content, meta, _, held in proofs
        ]
        other = tmp_path / "altered.json"
        other.write_text(
            json.dumps({"panel_source_workspace_id": holder, "panel_parts": altered}),
            encoding="utf-8",
        )
        altered_hash = _hash("altered worker input")
        altered_directory = blake3_filename(altered_hash)
        history.keep_research_input(altered_hash, [(f"{altered_directory}/manifest.json", other)])
        altered_view = PanelArtifactResolver(
            history.research_input_root(altered_hash, worker)
            / altered_directory
            / "source"
            / "artifacts"
        )
        with pytest.raises(ValueError, match=f"chunk_commitment_conflict: input part {digest}"):
            open_panel_manifest_parts(altered_view, [chunk, chunk])
        with pytest.raises(ValueError, match=r"feature_panel\.chunk_unserved"):
            open_panel_manifest_part(resolver, chunk)
        store.lake.execute(
            f"DELETE FROM {PART_ROWS} WHERE artifact_id = ?", (binding.artifact_id,)
        ).complete()
        with pytest.raises(
            ValueError, match=f"feature_panel.chunk_commitment_conflict: {binding.artifact_id}"
        ):
            open_panel_manifest_part(view, chunk)
    finally:
        history.close_history()


_ENGINE_HELD_CATALOG = """
import subprocess, sys
from contextlib import closing
from pathlib import Path
from alphalattice.control.workspace_runtime import reader_threads
from alphalattice.foundation.data_layer import root as data_root
from alphalattice.foundation.data_layer import backup, panel_catalog
from alphalattice.kernel import storage
storage.install_driver(reader_threads.DRIVER)
reads = []
read = panel_catalog.catalog_part_sources
panel_catalog.catalog_part_sources = lambda *a, **k: reads.append(1) or read(*a, **k)
root, artifact, probe, repository = Path(sys.argv[1]), sys.argv[2], sys.argv[3], Path(sys.argv[4])
def guarded():
    return subprocess.run(
        [sys.executable, "-c", probe, str(root / "machine" / "catalog.sqlite-shm")],
        stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", timeout=60, check=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).stdout.strip()
lake = data_root.duckdb_session(root)
data_root.attach_catalog(lake, root, read_only=True)
with closing(lake.cursor()) as reader, storage.transaction(reader):
    storage.first(reader.execute("SELECT count(*) FROM lake.results.panel_part"))
    before = guarded()
    panel_catalog.require_panel_extents(reader, root, [(artifact, 1)], ("turn",))
    read = guarded()
    backup.backup_data_root(root, repository)
    print(len(reads), before, read, guarded())
"""

_DMS_PROBE = """
import sys
with open(sys.argv[1], "r+b") as index:
    try:
        if sys.platform == "win32":
            import msvcrt
            index.seek(128)
            msvcrt.locking(index.fileno(), msvcrt.LK_NBLCK, 1)
            index.seek(128)
            msvcrt.locking(index.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.lockf(index, fcntl.LOCK_EX | fcntl.LOCK_NB, 1, 128)
            fcntl.lockf(index, fcntl.LOCK_UN, 1, 128)
    except OSError:
        print("held")
    else:
        print("free")
"""


def _check_a_panel_admission_read_keeps_the_engines_wal_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Beside DuckDB's open catalog, the Panel's admission read goes through that engine. A second
    SQLite library's close would drop the process's POSIX locks, the engine's hold on its WAL index
    among them, and the next opener would truncate the index the engine maps: a SIGBUS on the
    engine's read. Another process probes that hold (byte 128 of the index) inside the engine's
    transaction: before and after the read, and after a machine backup of the same root."""
    import subprocess
    import sys
    from contextlib import closing

    import pyarrow as pa

    from alphalattice.foundation.data_layer import create_data_root
    from alphalattice.foundation.data_layer import root as data_root
    from alphalattice.foundation.data_layer.log import HostLog
    from alphalattice.kernel import storage
    from tests._support.history_fixtures import open_store_fixture

    del monkeypatch
    root = tmp_path / "data"
    create_data_root(root)
    rows = pa.table({"session_date": [date(2024, 1, 2)], "listing_id": ["first"]})
    with HostLog.open(root) as log, closing(open_store_fixture(root, log)) as port:
        log.record("workspace.created", ("workspace", "w1"), {"name": "w1"})
        part = port.publish_panel_part(
            rows, content_hash=_hash("engine-held catalog"), workspace="w1"
        )
        port.lake.execute(
            "CALL ducklake_flush_inlined_data('lake', schema_name => ?, table_name => ?)",
            ("results", "panel_part"),
        ).complete()
    held = subprocess.run(
        [
            sys.executable,
            "-c",
            _ENGINE_HELD_CATALOG,
            *(str(root), part.artifact_id, _DMS_PROBE, str(tmp_path / "backups")),
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        timeout=300,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert (held.returncode, held.stdout.split()) == (0, ["1", "held", "held", "held"]), (
        held.stderr[-4000:]
    )
    with (
        HostLog.open(root) as log,
        closing(open_store_fixture(root, log)) as port,
        closing(port.lake.cursor()) as reader,
        storage.transaction(reader),
    ):
        at = storage.first(reader.execute("SELECT max(snapshot_id) FROM lake.snapshots()"))[0]
        ((artifact, paths, extent),) = data_root.catalog_part_sources(
            root / "machine" / "catalog.sqlite", "results.panel_part", at, native=reader
        )
        assert (artifact, extent, len(paths)) == (part.artifact_id, 1, 1)
        assert all((root / path).is_file() for path in paths)


@pytest.mark.proves("feature_engine.panel_publication_requires_committed_proofs")
@pytest.mark.parametrize(
    "check",
    [
        pytest.param(_check_a_catalog_part_requires_its_exact_hold, id="catalog-held-body"),
        pytest.param(
            partial(_check_daily_panel_admission, catalog=False), id="daily-legacy-path-refusal"
        ),
        pytest.param(
            partial(_check_daily_panel_admission, catalog=True), id="daily-arrow-body-seal"
        ),
        pytest.param(_check_panel_part_reuse, id="immutable-part"),
        pytest.param(_check_failed_panel_catalog_commit, id="failed-commit"),
        pytest.param(
            partial(_check_committed_compatibility_part, case="same-volume"),
            id="shared-compatibility-body",
        ),
        pytest.param(
            partial(_check_committed_compatibility_part, case="cross-volume"),
            id="cross-volume-compatibility-body",
        ),
        pytest.param(
            partial(_check_committed_compatibility_part, case="damaged"), id="changed-admitted-body"
        ),
        pytest.param(_check_an_admitted_feature_input, id="changed-admitted-feature-input"),
        pytest.param(
            partial(_check_committed_compatibility_part, case="catalog-damaged"),
            id="publication-arrow-body-seal",
        ),
        pytest.param(
            _check_an_active_snapshot_without_a_semantic_index_is_not_terminal,
            id="semantic-handoff",
        ),
        pytest.param(
            _check_a_panel_admission_read_keeps_the_engines_wal_index, id="engine-held-catalog"
        ),
    ],
)
def test_panel_publication_requires_committed_proofs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, check
) -> None:
    """An immutable Panel reuses identical parts and is visible only after Data commits.
    The published snapshot is terminal only after semantic handoff.
    """
    check(tmp_path, monkeypatch)


def test_the_semantic_index_orders_each_sessions_row_hashes_by_listing_as_before() -> None:
    """Control: Panel indexes preserve listing order and row-hash tie order across batches."""

    import pyarrow as pa

    rows = [
        (date(2026, 1, 6), "Ãœnion", "blake3:" + "c" * 64),
        (date(2026, 1, 5), "zeta", "blake3:" + "d" * 64),
        (date(2026, 1, 6), "Alpha", "blake3:" + "e" * 64),
        (date(2026, 1, 5), "Ãœnion", "blake3:" + "a" * 64),
        (date(2026, 1, 5), "zeta", "blake3:" + "b" * 64),
        (date(2026, 1, 6), "zeta", "blake3:" + "f" * 64),
    ]
    batches = [
        pa.RecordBatch.from_pylist(
            [{"session_date": s, "listing_id": n, "row_hash": h} for s, n, h in part],
            schema=pa.schema(
                [
                    ("session_date", pa.date32()),
                    ("listing_id", pa.string()),
                    ("row_hash", pa.string()),
                ]
            ),
        )
        for part in (rows[:4], rows[4:])
    ]
    manifest = {
        "snapshot_hash": _hash("snapshot"),
        "panel_content_hash": _hash("content"),
        "listing_set_hash": _hash("listings"),
        "active_listing_count": 3,
        "safe_summary": {"lineage": {"catalog_hash": _hash("catalog")}},
        "chunks": [{"chunk_hash": _hash("chunk")}],
    }
    published: dict[str, object] = {}

    class _Resolver:
        def load_feature_panel_manifest(self, _ref: str) -> dict[str, object]:
            return manifest

        def find_feature_panel_semantic_index(self, **_: object) -> None:
            return None

        def feature_panel_semantic_indices(self) -> list[object]:
            return []

        def publish_feature_panel_semantic_index(self, *, payload: object, index_hash: str):
            published[index_hash] = payload
            return type("Descriptor", (), {"uri": index_hash})()

    class _Reader:
        def identity_batches(self, _ref: str, *, chunk_hashes: object):
            return iter(batches)

    service = FeaturePanelSemanticIndexService(cast(ArtifactResolver, _Resolver()))
    service.reader = cast(Any, _Reader())
    index, _uri, built = service.obtain("manifest")
    expected: dict[date, list[tuple[str, str]]] = {}
    for session, listing, row_hash in rows:
        expected.setdefault(session, []).append((listing, row_hash))
    assert built and published
    assert [
        (item.session_date, item.row_count, item.ordered_row_hash_digest) for item in index.sessions
    ] == [
        (session, len(values), canonical_hash([h for _n, h in sorted(values)]))
        for session, values in sorted(expected.items())
    ]
