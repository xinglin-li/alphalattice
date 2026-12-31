"""Panel artifacts are resolved by their stored identities."""

from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from alphalattice.capabilities.domain_contracts import identity_successors
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.control.workspace_runtime.artifacts import (
    ArtifactDescriptor,
    ArtifactResolver,
    artifact_metadata_hash,
    feature_panel_manifest_identity,
)
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.named_files import MANIFEST
from alphalattice.foundation.data_layer.panel_storage import (
    PanelArtifactResolver,
    panel_manifest_hashes,
)
from alphalattice.kernel.identity import blake3_filename
from tests._support.identity_fixtures import fixture_digest
from tests._support.surfaces_0210 import keep_legacy_panel_part

TEST_SOURCE = "src/alphalattice/control/workspace_runtime/artifacts.py"

HASH = fixture_digest("a")


@pytest.mark.proves("workspace_runtime.feature_panel_chunk_resolves_to_its_stored_file")
def test_a_published_chunk_resolves_to_its_stored_parquet_file(tmp_path: Path):
    """An old descriptor resolves to its original sealed file without a writer."""
    resolver = PanelArtifactResolver(tmp_path / "artifacts")
    descriptor = keep_legacy_panel_part(
        resolver, table=pa.table({"value": [1.0, 2.0]}), content_hash=HASH, metadata={}
    )
    part = resolver.open_feature_panel_chunk_ref(
        uri=descriptor.uri, content_hash=HASH, metadata_hash=descriptor.metadata_hash
    )
    stored = resolver.root / "feature-panel" / "chunks" / f"{blake3_filename(HASH)}.parquet"
    assert part.path == stored
    assert part.rows().column("value").to_pylist() == [1.0, 2.0]


def _old_feature_input(resolver, content_hash, kind):
    """A Feature input body as a release before its Data admission wrote it."""
    metadata = {
        b"alphalattice.snapshot_kind": kind,
        b"alphalattice.snapshot_hash": content_hash.encode(),
    }
    path = resolver._feature_input_path(content_hash)
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.table({"close": [1.0, 2.0]}).replace_schema_metadata(metadata), path)
    return path, ArtifactDescriptor(
        kind="feature-input",
        content_hash=content_hash,
        metadata_hash=artifact_metadata_hash(metadata),
        uri=ArtifactResolver.feature_input_uri(content_hash),
    )


@pytest.mark.proves("workspace_runtime.feature_input_sealed_before_admission_resolves_unchanged")
def test_a_feature_input_sealed_before_admission_resolves_without_a_write(tmp_path: Path):
    """A pre-admission Feature input resolves by its own seal with no write; other bodies refuse."""
    resolver = PanelArtifactResolver(tmp_path / "artifacts")
    path, descriptor = _old_feature_input(resolver, HASH, b"FeatureInputSnapshot")

    def files() -> dict[Path, tuple[int, bytes]]:
        return {
            f: (f.stat().st_mtime_ns, f.read_bytes()) for f in tmp_path.rglob("*") if f.is_file()
        }

    before = files()
    assert resolver.resolve_feature_input(descriptor) == path
    assert files() == before
    stale = ArtifactDescriptor("feature-input", HASH, fixture_digest("b"), descriptor.uri)
    with pytest.raises(ValueError, match="metadata hash does not match descriptor"):
        resolver.resolve_feature_input(stale)
    other_hash = fixture_digest("c")
    _, other = _old_feature_input(resolver, other_hash, b"FeaturePanelChunk")
    with pytest.raises(ValueError, match="not a FeatureInputSnapshot"):
        resolver.resolve_feature_input(other)
    with pytest.raises(FileNotFoundError, match="feature input is missing"):
        resolver.resolve_feature_input(
            ArtifactDescriptor(
                "feature-input",
                fixture_digest("d"),
                HASH,
                ArtifactResolver.feature_input_uri(fixture_digest("d")),
            )
        )


def _preprocessing_marker(resolver, revision, policy="e", receipt="c"):
    implementation = dict(
        implementation_id="fixture", implementation_content_hash=fixture_digest(revision)
    )
    implementation_hash = canonical_hash(implementation)
    method = {
        "recipe_id": "robust",
        "recipe_hash": HASH,
        "implementation_id": implementation["implementation_id"],
        "implementation_binding_hash": implementation_hash,
        "catalog_hash": fixture_digest(revision),
        "panel_binding_hash": fixture_digest("b"),
    }
    binding = {
        **method,
        "kind": "PanelPreprocessingBinding",
        "policy_hash": fixture_digest(policy),
        "implementation": dict(implementation, implementation_binding_hash=implementation_hash),
    }
    binding_hash = canonical_hash(binding)
    resolver.publish_panel_preprocessing_binding(
        payload=dict(binding, binding_hash=binding_hash), binding_hash=binding_hash
    )
    marker = dict(
        method,
        kind="PanelPreprocessingSealMarker",
        panel_content_hash=HASH,
        preprocessing_binding_hash=binding_hash,
        clipping_evidence_hash=fixture_digest(receipt),
    )
    return dict(marker, marker_hash=canonical_hash(marker))


@pytest.mark.proves("workspace_runtime.panel_preprocessing_marker_follows_recorded_methods")
@pytest.mark.parametrize(
    ("before", "after", "policy", "refusal", "fault"),
    [
        pytest.param("4", "4", "e", None, None, id="current"),
        pytest.param("3", "4", "e", None, None, id="one-predecessor"),
        pytest.param("2", "4", "e", None, None, id="two-predecessors"),
        pytest.param("5", "4", "e", "contradicts the sealed method", None, id="unrecorded"),
        pytest.param("4", "3", "e", "contradicts the sealed method", None, id="reverse"),
        pytest.param("3", "4", "f", "contradicts the sealed method", None, id="different-policy"),
        pytest.param(
            "3", "4", "e", "identity is invalid", "clipping_evidence_hash", id="changed-seal"
        ),
        pytest.param(
            "3", "4", "e", "does not name this panel", "panel_content_hash", id="wrong-panel"
        ),
    ],
)
def test_a_sealed_panel_method_follows_only_its_recorded_successors(
    tmp_path, monkeypatch, request, before, after, policy, refusal, fault
):
    resolver = ArtifactResolver(tmp_path)
    markers = {key: _preprocessing_marker(resolver, key) for key in "234"}
    roles = {
        "catalog_hash": "feature_engine.preprocessing_catalog",
        "implementation_binding_hash": "feature_engine.preprocessing_implementation.robust",
    }
    moves = tuple(
        {
            "role": role,
            "predecessor": markers[old][field],
            "successor": markers[new][field],
            "change": "fixture",
            "reason": "same method",
        }
        for field, role in roles.items()
        for old, new in (("2", "3"), ("3", "4"))
    )
    ledger = tmp_path / identity_successors.FROZEN_SUCCESSORS_PATH
    ledger.parent.mkdir()
    ledger.write_text(
        json.dumps({"schema": "identity-successors", "version": 1, "moves": moves}),
        encoding="utf-8",
    )
    monkeypatch.setattr(identity_successors, "resolve_playpen_root", lambda _: tmp_path)
    identity_successors._ledger.cache_clear()
    request.addfinalizer(identity_successors._ledger.cache_clear)
    publish = resolver.publish_panel_preprocessing_marker
    original = _preprocessing_marker(resolver, before)
    first = publish(payload=original, panel_content_hash=HASH)
    proposed = _preprocessing_marker(resolver, after, policy, receipt="d")
    path = tmp_path / "feature-panel" / "preprocessing-markers" / f"{blake3_filename(HASH)}.json"
    sealed = path.read_bytes()
    if fault:
        changed = dict(original, **{fault: fixture_digest("f")})
        if fault == "panel_content_hash":
            changed.pop("marker_hash")
            changed["marker_hash"] = canonical_hash(changed)
        sealed = json.dumps(changed).encode("utf-8")
        path.write_bytes(sealed)

    if refusal is None:
        assert publish(payload=proposed, panel_content_hash=HASH) == first
    else:
        with pytest.raises(ValueError, match=f"panel preprocessing marker {refusal}"):
            publish(payload=proposed, panel_content_hash=HASH)
    if fault:
        with pytest.raises(ValueError, match=f"panel preprocessing marker {refusal}"):
            resolver.load_panel_preprocessing_marker(HASH)
    else:
        assert resolver.load_panel_preprocessing_marker(HASH) == original
    assert path.read_bytes() == sealed


def _workspace(folder: Path) -> Path:
    """A registered workspace with nothing in it, whose documents therefore stand on the log."""
    folder.mkdir()
    (folder / MANIFEST).write_text("{}", encoding="utf-8")
    place = {"folder": str(folder.resolve()), "name": folder.name}
    history.held().record("workspace.created", ("workspace", folder.name), place)
    return folder


def _panel(artifacts: Path, label: str) -> str:
    """One Panel's index and manifest, published as a build does, and its snapshot."""
    resolver = PanelArtifactResolver(artifacts)
    said = {"kind": "FeaturePanelManifest", "label": label, "chunks": []}
    snapshot = feature_panel_manifest_identity(said, ensure_ascii=False)
    index = {"panel_snapshot_hash": snapshot, "label": label}
    identity = canonical_hash(index)
    resolver.publish_feature_panel_semantic_index(
        payload={**index, "index_hash": identity}, index_hash=identity
    )
    resolver.publish_feature_panel_manifest(
        payload={**said, "snapshot_hash": snapshot}, snapshot_hash=snapshot
    )
    return snapshot


def _labels(artifacts: Path, snapshot: str) -> tuple[object, ...]:
    """What a study that opens the Panel reads of it, by its address and by its snapshot."""
    resolver = PanelArtifactResolver(artifacts)
    manifest = resolver.load_feature_panel_manifest(resolver.feature_panel_manifest_uri(snapshot))
    index = resolver.find_feature_panel_semantic_index(panel_snapshot_hash=snapshot)
    return manifest["label"], index and index[0]["label"]


@pytest.mark.proves("workspace_runtime.a_panels_documents_stand_while_another_is_published")
def test_a_study_reads_its_panel_the_same_while_an_update_publishes_others(tmp_path: Path) -> None:
    """Two builds of one Panel and a build of another at once: each stands whole, what is the same
    is kept once, and the Panel in use reads the same all the while and after."""
    artifacts, over = _workspace(tmp_path / "one") / "artifacts", threading.Event()
    used = _panel(artifacts, "in use")

    def study() -> set[tuple[object, ...]]:
        seen = {_labels(artifacts, used)}
        while not over.is_set():
            seen.add(_labels(artifacts, used))
        return seen | {_labels(artifacts, used)}

    with ThreadPoolExecutor(4) as pool:
        reading = pool.submit(study)
        try:
            first, again, other = pool.map(partial(_panel, artifacts), ("next", "next", "other"))
        finally:
            over.set()
        assert reading.result() == {("in use", "in use")}
    assert first == again != other
    assert [_labels(artifacts, one) for one in (first, other)] == [("next",) * 2, ("other",) * 2]
    assert panel_manifest_hashes(PanelArtifactResolver(artifacts)) == {used, first, other}
    ((kept, bodies),) = history.held().read(
        "SELECT count(*), count(DISTINCT content_digest) FROM artifact"
    )
    assert kept == bodies == 6 and not (artifacts / "feature-panel").exists()
