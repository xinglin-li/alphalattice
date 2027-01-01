"""What a stock list's updates did stands on the machine's log, each workspace's by itself."""

from __future__ import annotations

from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from alphalattice.control.data_platform.maintenance.contracts import (
    MaintenancePhase,
    MaintenanceStatus,
    MaintenanceTrigger,
    WorkspaceMaintenanceRequest,
)
from alphalattice.control.data_platform.maintenance.registry import (
    DuckDbWorkspaceMaintenanceRegistry,
)
from alphalattice.foundation.data_layer.history_runtime import held
from alphalattice.foundation.data_layer.log import replay
from alphalattice.foundation.data_layer.project import differences
from tests._support.identity_fixtures import fixture_digest
from tests.workspace_maintenance.registries import registry_of

TEST_SOURCE = "src/alphalattice/control/data_platform/maintenance/registry.py"
NOW = datetime(2026, 7, 31, 21, 0, tzinfo=UTC)


def _registry(folder: Path) -> DuckDbWorkspaceMaintenanceRegistry:
    folder.mkdir(exist_ok=True)
    return registry_of(folder / "market-data.duckdb")


def _request() -> WorkspaceMaintenanceRequest:
    return WorkspaceMaintenanceRequest.create(
        market_profile_id="us-current-index-research",
        target_market_session=date(2026, 7, 31),
        knowledge_cutoff_at=NOW,
        trigger=MaintenanceTrigger.STARTUP,
        membership_revision=fixture_digest("membership"),
        data_policy_hash=fixture_digest("data-policy"),
        feature_policy_hash=fixture_digest("feature-policy"),
    )


@pytest.mark.proves("data_platform.a_lists_updates_stand_on_the_log")
def test_two_workspaces_keep_the_same_update_apart_and_the_log_makes_both_again(
    tmp_path: Path,
) -> None:
    """The same list asked for the same day has one name in every workspace, so a row is its
    workspace's own: one finishes its update while the other's stands blocked."""
    first, second = _registry(tmp_path / "first"), _registry(tmp_path / "second")
    done, stopped = (one.admit(_request(), observed_at=NOW) for one in (first, second))
    assert done.cycle_id == stopped.cycle_id
    later = NOW + timedelta(minutes=5)
    first.update(
        done.cycle_id,
        phase=MaintenancePhase.COMPLETED,
        status=MaintenanceStatus.COMPLETED,
        observed_at=later,
        effect_receipts=(fixture_digest("effect"),),
    )
    second.update(
        stopped.cycle_id,
        phase=MaintenancePhase.QUALITY,
        status=MaintenanceStatus.BLOCKED,
        observed_at=later,
        failure_code="feature.baseline_sector_required",
    )
    ours, theirs = first.cycle(done.cycle_id), second.cycle(stopped.cycle_id)
    assert (ours.status, ours.failure_code) == (MaintenanceStatus.COMPLETED, None)
    assert (theirs.status, theirs.effect_receipts) == (MaintenanceStatus.BLOCKED, ())
    log = held()
    log.flush()
    with log.reading() as source, closing(replay(source, tmp_path / "again.sqlite")) as again:
        assert differences(source, again) == []
        assert again.execute("SELECT count(*) FROM maintenance_cycle").fetchone()[0] == 2
    assert not list(tmp_path.glob("*/market-data.duckdb"))  # nothing is written beside the log
