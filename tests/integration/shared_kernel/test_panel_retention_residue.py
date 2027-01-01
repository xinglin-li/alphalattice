from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.panel_storage import PanelArtifactResolver
from alphalattice.foundation.feature_engine.panels.retention_residue import (
    PanelRetentionResidueOwner,
)
from alphalattice.foundation.feature_engine.storage.repositories import PanelStateRepository
from alphalattice.foundation.market_data_ops.storage import world_reads
from alphalattice.kernel.identity import blake3_filename
from tests._support.history_fixtures import recording_history as recording_history

NOW = datetime(2026, 8, 7, 15, 0, tzinfo=UTC)


@pytest.mark.proves("feature_engine.a_clean_up_says_which_panels_files_stand")
def test_a_clean_up_tells_of_each_panel_whether_its_files_stand(
    tmp_path: Path, recording_history: str
) -> None:
    """One let go by a plan is named with it, one that is gone without a plan is said to be
    missing, and nothing is told where the Panel in use has lost a file."""
    workspace = tmp_path / "runtime"
    artifact_root = workspace / "artifacts"
    workspace.mkdir(parents=True)
    history.workspace_on_log(workspace, "clean-up")
    resolver = PanelArtifactResolver(artifact_root)
    identity: dict[str, object] = {"chunks": []}
    in_use = canonical_hash(identity)
    let_go, missing = canonical_hash("evicted-panel"), canonical_hash("missing-panel")
    resolver.publish_feature_panel_manifest(
        payload={**identity, "snapshot_hash": in_use}, snapshot_hash=in_use
    )
    plan_hash = canonical_hash("eviction-plan")
    availability = artifact_root / "storage-governance" / "availability"
    availability.mkdir(parents=True)
    index = {
        "kind": "StoragePhysicalAvailabilityIndex",
        "eviction_plan_hash": plan_hash,
        "entries": [
            {
                "relative_path": (
                    f"artifacts/feature-panel/manifests/{blake3_filename(let_go)}.json"
                ),
                "availability": "EVICTED_BY_RETENTION",
            }
        ],
    }
    index_hash = canonical_hash(index)
    (availability / f"{blake3_filename(index_hash)}.json").write_text(
        json.dumps({**index, "index_hash": index_hash}), encoding="utf-8"
    )
    panels = world_reads.panels(workspace / "market-data.duckdb")

    def facts(name: str) -> dict[str, object]:
        made = ("manifest_revision", "sector_revision", "catalog_hash", "spy_revision")
        return {
            **dict.fromkeys((*made, "policy_hash"), "made"),
            **{"panel_binding_hash": name, "panel_content_hash": name, "metadata_hash": name},
            **{"as_of_session": date(2026, 8, 6), "knowledge_cutoff_at": NOW},
            **{"temporal_identity_hash": name, "active_listing_count": 1, "chunk_count": 0},
        }

    with panels.telling() as telling:
        for snapshot in (let_go, missing, in_use):
            telling.activate("us", facts(snapshot), NOW)
            uri = resolver.feature_panel_manifest_uri(snapshot)
            telling.publish(snapshot, facts(snapshot) | {"manifest_uri": uri}, NOW)

    def stand() -> dict[str, tuple[object, ...]]:
        return {
            one["snapshot_hash"]: (one["state"], one["files"], one["eviction_plan_hash"])
            for one in panels.snapshots()
        }

    owner = PanelRetentionResidueOwner(workspace=workspace, resolver=resolver)
    owner.reconcile_physical_availability()
    after = {
        in_use: ("ACTIVE", "AVAILABLE", None),
        let_go: ("SUPERSEDED", "EVICTED_BY_RETENTION", plan_hash),
        missing: ("SUPERSEDED", "MISSING_OR_TAMPERED", None),
    }
    assert stand() == after
    events = "SELECT count(*) FROM event"
    told = history.held().read(events)
    owner.reconcile_physical_availability()
    assert history.held().read(events) == told
    resolver.panel_files.remove(f"manifests/{blake3_filename(in_use)}.json")
    with pytest.raises(ValueError, match=r"storage\.eviction_readback_failed"):
        owner.reconcile_physical_availability()
    assert stand() == after


@pytest.mark.parametrize("log", ("absent", "corrupt"))
def test_retention_decision_discovery_is_empty_only_before_a_store_exists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, log: str
) -> None:
    "regression: optional first-use discovery never hides an existing unreadable log."
    monkeypatch.setenv("ALPHALATTICE_DATA_ROOT", str(tmp_path / "data"))
    panel = PanelStateRepository(tmp_path / "workspace")
    assert not panel.path.exists()
    if log == "absent":
        assert panel.feature_input_decisions(effect_status="raw_value_retained_with_caveat") == ()
        assert not panel.path.exists()
    else:
        panel.path.write_bytes(b"synthetic store")
        machine = tmp_path / "data" / "machine"
        machine.mkdir(parents=True)
        (machine / "log.sqlite").write_bytes(b"synthetic invalid database" * 100)
        with pytest.raises(ValueError, match=r"feature_input\.case_store_unavailable"):
            panel.feature_input_decisions(effect_status="raw_value_retained_with_caveat")
