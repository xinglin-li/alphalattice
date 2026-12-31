from __future__ import annotations

import json
import os
from datetime import UTC, date, datetime
from pathlib import Path

import pyarrow as pa
import pytest

from alphalattice.control.workspace_runtime.artifacts import ArtifactResolver
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.named_files import FolderFiles
from alphalattice.foundation.data_layer.panel_storage import PanelArtifactResolver
from alphalattice.foundation.feature_engine.panels.closure_artifacts import (
    PanelClosureArtifactStore,
)
from alphalattice.foundation.feature_engine.panels.closure_contracts import (
    SectorRevisionEntry,
    SectorRevisionMap,
)
from alphalattice.foundation.feature_engine.panels.feature_closure_contracts import (
    PanelRecoveryClosureBinding,
    SectorRevisionMapActivationReceipt,
)
from alphalattice.foundation.feature_engine.panels.feature_closure_ledger import (
    FeatureClosureLedger,
    identified,
)
from alphalattice.foundation.feature_engine.panels.recovery_binding import (
    PanelRecoveryBindingPublisher,
)
from alphalattice.kernel import files as kernel_files
from alphalattice.kernel.identity import blake3_filename
from tests._support.identity_fixtures import fixture_digest as _hash
from tests.feature_engine.panel_workspace import panel_machine as panel_machine

NOW = datetime(2026, 8, 7, 14, tzinfo=UTC)


REVISION = _hash("sector-revision")
STANDING = "blake3:7fb2d7ab364e91dbf61e632851d75ec5acb374ba3c24ae3f0363d85a88f83127"
"""The hash 0.3.3 seals the headed binding below with."""


def _ledger(tmp_path) -> tuple[PanelClosureArtifactStore, FeatureClosureLedger]:
    """A ledger over a workspace's artifacts."""
    store = PanelClosureArtifactStore(ArtifactResolver(root=tmp_path / "artifacts"))
    return store, FeatureClosureLedger(store)


def _sector_activation_receipt(map_hash: str) -> SectorRevisionMapActivationReceipt:
    return identified(
        SectorRevisionMapActivationReceipt,
        {
            "manifest_revision": _hash("manifest"),
            "sector_revision": REVISION,
            "sector_map_hash": map_hash,
            "store_receipt_hash": _hash("store-receipt"),
            "changed": False,
            "observed_at": NOW,
        },
        "receipt_hash",
    )


@pytest.mark.proves("feature_engine.a_standing_panel_binding_keeps_its_hash")
def test_a_panels_binding_names_the_sector_map_its_revision_was_activated_with(
    tmp_path, panel_machine
) -> None:
    """It holds the sessions of the Panel's parts, and a revision no map stands for is refused."""
    history.workspace_on_log(tmp_path, tmp_path.name)
    _artifact_store, ledger = _ledger(tmp_path)
    resolver = PanelArtifactResolver(tmp_path / "artifacts")
    session = date(2026, 8, 5)
    table = pa.table({"session_date": [session], "listing_id": ["listing-a"], "beta": [1.0]})
    descriptor = resolver.publish_feature_panel_chunk(
        table=table, content_hash=_hash("binding-chunk"), metadata={"fixture": "recovery-binding"}
    )
    assert descriptor.storage is not None
    panel = {
        "snapshot_hash": _hash("snapshot"),
        "panel_content_hash": _hash("content"),
        "panel_binding_hash": _hash("binding"),
        "catalog_hash": _hash("catalog"),
        "sector_revision": REVISION,
        "listing_ids": ("listing-a",),
        "factor_ids": ("beta",),
        "chunks": (
            {
                "uri": descriptor.uri,
                "chunk_hash": descriptor.content_hash,
                "metadata_hash": descriptor.metadata_hash,
                "storage": descriptor.storage.to_payload(),
            },
        ),
        "panel_source_state_hash": _hash("source-state"),
    }
    publisher = PanelRecoveryBindingPublisher(ledger=ledger, resolver=resolver)
    with pytest.raises(ValueError, match="sector_map_capture_failed"):
        publisher.publish(**panel)
    entry = SectorRevisionEntry(
        listing_id="listing-a",
        provider="fixture",
        provider_symbol="AAA",
        sector_name="Technology",
        payload_hash=_hash("payload"),
        evidence_hash=_hash("evidence"),
    )
    sector_map = identified(
        SectorRevisionMap,
        {
            "manifest_revision": _hash("manifest"),
            "sector_revision": REVISION,
            "entries": (entry,),
        },
        "map_hash",
    )
    ledger.publish_sector_map(sector_map)
    ledger.publish_sector_activation(_sector_activation_receipt(sector_map.map_hash))
    binding = publisher.publish(**panel)
    assert (binding.sessions, binding.sector_map_hash) == ((session,), sector_map.map_hash)
    assert ledger.panel_binding(binding.snapshot_hash) == binding


@pytest.mark.proves("feature_engine.a_standing_panel_binding_keeps_its_hash")
def test_a_binding_made_while_the_rows_had_a_closure_reads_as_it_was_sealed(tmp_path) -> None:
    """Its head and cursor stay in what its hash seals, and a new one names neither."""
    _artifact_store, ledger = _ledger(tmp_path)
    panel = {
        "snapshot_hash": _hash("snapshot"),
        "panel_content_hash": _hash("content"),
        "panel_binding_hash": _hash("binding"),
        "catalog_hash": _hash("catalog"),
        "sector_map_hash": _hash("map"),
        "listing_ids": ("listing-a",),
        "sessions": (date(2026, 8, 5),),
        "factor_ids": ("beta",),
        "panel_source_state_hash": _hash("source-state"),
    }
    headed = {**panel, "closure_head_hash": _hash("head"), "closure_transition_cursor": 7}
    now, standing = (
        identified(PanelRecoveryClosureBinding, values, "binding_hash")
        for values in (panel, headed)
    )
    ledger.publish_panel_binding(standing)
    assert ledger.panel_binding(standing.snapshot_hash) == standing
    assert standing.binding_hash == STANDING
    assert not {"closure_head_hash", "closure_transition_cursor"} & now.model_dump().keys()


def test_republishing_an_unchanged_sector_activation_leaves_its_pointer_alone(
    tmp_path, monkeypatch
) -> None:
    """Control: Republishing unchanged sector activation leaves its pointer alone."""

    _artifact_store, ledger = _ledger(tmp_path)
    receipt = _sector_activation_receipt
    replaced: list[tuple[str, str]] = []
    real_replace = os.replace

    def counted_replace(source, destination):  # type: ignore[no-untyped-def]
        replaced.append((str(source), str(destination)))
        real_replace(source, destination)

    monkeypatch.setattr(os, "replace", counted_replace)

    ledger.publish_sector_activation(receipt(_hash("first-map")))
    pointer_name = f"{blake3_filename(REVISION)}.json"
    pointer = [d for _s, d in replaced if d.endswith(pointer_name)]
    assert len(pointer) == 1
    pointer_path = Path(pointer[0])
    before = pointer_path.read_bytes()

    ledger.publish_sector_activation(receipt(_hash("first-map")))
    assert [d for _s, d in replaced if d.endswith(pointer_name)] == pointer
    assert pointer_path.read_bytes() == before

    ledger.publish_sector_activation(receipt(_hash("another-map")))
    assert len([d for _s, d in replaced if d.endswith(pointer_name)]) == 2
    assert pointer_path.read_bytes() != before


def test_changed_pointer_outlives_a_transient_sharing_violation_and_refuses_a_lasting_one(
    tmp_path, monkeypatch
) -> None:
    """Control: Changed pointer outlives transient sharing violation and refuses lasting one."""

    from alphalattice.capabilities.domain_contracts import persistence
    from alphalattice.capabilities.domain_contracts.domain.errors import WorkspaceConflictError

    artifact_store, ledger = _ledger(tmp_path)
    receipt = _sector_activation_receipt
    monkeypatch.setattr(kernel_files, "pause", lambda _seconds: None)

    ledger.publish_sector_activation(receipt(_hash("first-map")))
    pointer = artifact_store.root / ledger._pointer_name("sector-maps", REVISION)
    before = pointer.read_bytes()
    staged_glob = f".{pointer.name}.*.tmp"

    # A violation on the pointer's replace that clears after two refusals
    # (the receipt and marker published before it are content the store
    # already accepts once).
    real_replace = os.replace
    refusals = {"left": 2, "pointer_calls": 0}

    def flaky_replace(source, destination) -> None:
        if str(destination) != str(pointer):
            real_replace(source, destination)
            return
        refusals["pointer_calls"] += 1
        if refusals["left"]:
            refusals["left"] -= 1
            raise PermissionError(32, "The process cannot access the file", str(destination))
        real_replace(source, destination)

    monkeypatch.setattr(persistence.os, "replace", flaky_replace)
    ledger.publish_sector_activation(receipt(_hash("second-map")))
    assert refusals["pointer_calls"] == 3
    assert json.loads(pointer.read_text(encoding="utf-8")) == {
        "sector_map_hash": _hash("second-map")
    }
    assert list(pointer.parent.glob(staged_glob)) == []
    second = pointer.read_bytes()

    # A violation that lasts: typed refusal, previous pointer intact, no staged file.
    def blocked_replace(source, destination) -> None:
        if str(destination) != str(pointer):
            real_replace(source, destination)
            return
        refusals["pointer_calls"] += 1
        raise PermissionError(32, "The process cannot access the file", str(destination))

    refusals["pointer_calls"] = 0
    monkeypatch.setattr(persistence.os, "replace", blocked_replace)
    with pytest.raises(WorkspaceConflictError) as blocked:
        ledger.publish_sector_activation(receipt(_hash("third-map")))
    assert blocked.value.failure.code == "catalog.replace_blocked"
    assert isinstance(blocked.value.__cause__, PermissionError)
    assert refusals["pointer_calls"] == len(persistence.DURABLE_REPLACE_DELAYS) + 1
    assert pointer.read_bytes() == second
    assert list(pointer.parent.glob(staged_glob)) == []

    # A readback the ledger's reader does not accept is refused, not retried.
    refusals["pointer_calls"] = 0

    def counting_replace(source, destination) -> None:
        if str(destination) == str(pointer):
            refusals["pointer_calls"] += 1
        real_replace(source, destination)

    monkeypatch.setattr(persistence.os, "replace", counting_replace)
    # The pointer reads back naming another map, through the store's own files.
    pointer_name = ledger._pointer_name("sector-maps", REVISION)
    real_read = FolderFiles.read

    def forged(files: FolderFiles, name: str) -> bytes | None:
        data = real_read(files, name)
        if name == pointer_name and data:
            return json.dumps({"sector_map_hash": _hash("wrong-map")}).encode("utf-8")
        return data

    monkeypatch.setattr(FolderFiles, "read", forged)
    with pytest.raises(ValueError, match="readback"):
        ledger.publish_sector_activation(receipt(_hash("third-map")))
    assert refusals["pointer_calls"] == 1
    monkeypatch.undo()
    monkeypatch.setattr(kernel_files, "pause", lambda _seconds: None)

    # The next legitimate attempt converges: the receipt and marker the store
    # already holds are not rewritten, only the pointer moves.
    receipts_dir = artifact_store.root / "sector-activation-receipts"
    receipt_files = sorted(p.stat().st_mtime_ns for p in receipts_dir.glob("*.json"))
    ledger.publish_sector_activation(receipt(_hash("third-map")))
    assert json.loads(pointer.read_text(encoding="utf-8")) == {
        "sector_map_hash": _hash("third-map")
    }
    assert sorted(p.stat().st_mtime_ns for p in receipts_dir.glob("*.json")) == receipt_files
    assert list(pointer.parent.glob(staged_glob)) == []
    assert before != second


@pytest.mark.parametrize("kind", ["json", "parquet"])
def test_closure_artifact_replace_failure_cleans_staging_and_retry_reuses_bytes(
    tmp_path, monkeypatch, kind
):
    from alphalattice.capabilities.domain_contracts.domain.errors import WorkspaceConflictError

    store = PanelClosureArtifactStore(ArtifactResolver(root=tmp_path))
    content_hash = _hash("publication")
    target = store.root / store._name("test", content_hash, "." + kind)

    def publish():
        if kind == "json":
            return store.publish_json(category="test", content_hash=content_hash, payload={"a": 1})
        return store.publish_parquet(
            category="test", content_hash=content_hash, kind="test", table=pa.table({"a": [1]})
        )

    retry_held = kernel_files.retry_held

    def blocked() -> None:
        raise PermissionError("fixture sharing violation")

    def retry_blocked(_replace, destination, **options) -> None:
        retry_held(blocked, destination, **options)

    with monkeypatch.context() as fault:
        fault.setattr(kernel_files, "retry_held", retry_blocked)
        fault.setattr(kernel_files, "pause", lambda _: None)
        with pytest.raises(WorkspaceConflictError):
            publish()
    assert not target.exists()
    assert list(target.parent.iterdir()) == []
    reference = publish()
    before = target.read_bytes(), target.stat().st_mtime_ns
    monkeypatch.setattr(
        kernel_files, "retry_held", lambda *_, **__: pytest.fail("rewrote artifact")
    )
    assert publish() == reference
    assert (target.read_bytes(), target.stat().st_mtime_ns) == before


def test_shared_replace_preserves_the_default_catalog_bound(tmp_path, monkeypatch):
    from alphalattice.capabilities.domain_contracts import persistence
    from alphalattice.capabilities.domain_contracts.domain.errors import WorkspaceConflictError

    waits = []

    def blocked(*_args):
        raise PermissionError("fixture")

    monkeypatch.setattr(persistence.os, "replace", blocked)
    monkeypatch.setattr(kernel_files, "pause", waits.append)
    with pytest.raises(WorkspaceConflictError) as failure:
        persistence.replace_with_retry(tmp_path / "staged", tmp_path / "catalog")
    assert waits == [0.01, 0.025, 0.05, 0.1]
    assert failure.value.failure.code == "catalog.replace_blocked"
