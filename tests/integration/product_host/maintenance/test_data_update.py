"""Tests for the one update a stock list has at a time."""

from __future__ import annotations

import shutil
from datetime import timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from alphalattice.control.product_host.maintenance.data_update import (
    bind_existing_data_workspace,
    one_update,
)
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from tests.portfolio_strategy_lab.local_web_support import admit_market_fixture
from tests.workspace_maintenance.data_update_support import data_update_session
from tests.workspace_maintenance.local_data_provider import NOW

pytestmark = pytest.mark.proves("product_host.a_list_has_one_update_at_a_time")
TEST_SOURCE = "src/alphalattice/control/product_host/maintenance/data_update.py"


def plan(profile: str = "us", before: str = "monday", change: str | None = None) -> Any:
    return SimpleNamespace(
        request=SimpleNamespace(market_profile_id=profile), before=before, change=change
    )


@pytest.mark.parametrize(
    ("its", "asked", "begun", "one"),
    [
        pytest.param(plan(), plan(), False, True, id="both-on-the-same-data"),
        pytest.param(plan(), plan(before="tuesday"), False, False, id="its-data-moved"),
        pytest.param(plan(), plan(before="tuesday"), True, True, id="it-moved-them-itself"),
        pytest.param(plan(), plan("cn"), True, False, id="another-list"),
        pytest.param(plan(), plan(change="split"), True, False, id="a-correction-of-the-data"),
    ],
)
def test_an_update_not_ended_is_the_one_asked_for(its: Any, asked: Any, begun: bool, one: bool):
    assert one_update(its, asked, begun=begun) is one


def test_two_updates_of_a_list_asked_for_a_moment_apart_are_one(qualified, tmp_path, monkeypatch):
    """Both were planned before either ran, each at its own hour. The second is answered with the
    first, which runs once. Where the data moved between the two plans the first can only end by
    name, so the second is an update of its own."""
    workspace = tmp_path / "workspace"
    shutil.copytree(qualified, workspace)
    manifest = bind_existing_data_workspace(workspace)
    admit_market_fixture(workspace, manifest.workspace_id)
    monkeypatch.setenv("ALPHALATTICE_BACKUP_ROOT", str(tmp_path / "backups"))
    service = data_update_session(workspace, manifest)
    service.start()
    try:
        app = service.operations.data_update

        def planned(seconds: int) -> Any:
            app.clock = lambda: NOW + timedelta(seconds=seconds)
            app.plan(fresh=True)
            return app.last_plan

        first, second = planned(0), planned(1)
        assert first.content_hash != second.content_hash
        runs, joins = app.admit(first), app.admit(second)
        assert (joins.task_id, runs.joined, joins.joined) == (runs.task_id, False, True)

        market = MarketDataRepository(workspace)
        payload = market.readiness.load("us-current-index-research").__dict__.copy()
        payload["observed_at"] = payload.pop("updated_at")
        market.readiness.save(**{**payload, "last_checked_at": NOW})
        later = app.admit(planned(2))
        assert later.task_id != runs.task_id and not later.joined
    finally:
        service.stop()
