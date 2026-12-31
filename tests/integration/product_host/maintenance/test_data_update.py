"""Tests for the one update a stock list has at a time."""

from __future__ import annotations

import shutil
import sys
from contextlib import nullcontext
from datetime import timedelta
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pytest

from alphalattice.control.product_host.composition import decision_advancement as advancement
from alphalattice.control.product_host.maintenance import data_update
from alphalattice.control.product_host.maintenance.data_update import (
    bind_existing_data_workspace,
    one_update,
)
from alphalattice.control.task_control.runner import StageDisposition
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.log import define_in
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.foundation.market_data_ops.storage.listing_ids import world_listing
from alphalattice.foundation.market_data_ops.storage.listing_terms import (
    WORKBOOK_FILE,
    listing_terms_history,
)
from alphalattice.foundation.market_data_ops.storage.world_reads import LATEST
from tests._support.hkex_workbooks import write_workbook
from tests.portfolio_strategy_lab.local_web_support import admit_market_fixture
from tests.workspace_maintenance.data_update_support import data_update_session
from tests.workspace_maintenance.local_data_provider import NOW

TEST_SOURCE = "src/alphalattice/control/product_host/maintenance/data_update.py"


@pytest.fixture
def workbook_update(tmp_path, monkeypatch):
    """Keep the real workbook and stage, supplying the list and stopping at formation work."""
    folder = tmp_path / "workspace"
    folder.mkdir()
    history.open_history("workbook", "workbook", folder, root=tmp_path / "data")
    owner = object.__new__(data_update.WorkspaceDataUpdateApplication)
    owner.session = SimpleNamespace(workspace=folder)
    owner._manifests = SimpleNamespace(current=SimpleNamespace(workspace_id="workbook"))
    owner.clock = lambda: NOW
    owner.provider = None
    owner.data_rule = None
    owner.changes = SimpleNamespace(maintain_formation=lambda **_: ("fixture.after_workbook", {}))
    owner._require_plan = lambda _: None
    owner.network_work = lambda _: {}
    owner.historical_inputs_cover = lambda _: True
    plan = SimpleNamespace(
        binding=SimpleNamespace(market_profile_id="XHKG"),
        request=SimpleNamespace(target_market_session=NOW.date()),
        before=SimpleNamespace(manifest_revision="revision", content_hash="held"),
        change=None,
    )
    manifest = SimpleNamespace(
        listings=(SimpleNamespace(provider_symbol="0700.HK", listing_id="listing-hk"),)
    )
    market = SimpleNamespace(
        readiness=SimpleNamespace(load=lambda _: SimpleNamespace(active_manifest_id="list")),
        load_universe_manifest=lambda _: manifest,
        load_universe_manifest_revision=lambda _: manifest,
        writing=nullcontext,
    )
    monkeypatch.setattr(data_update, "MarketDataRepository", lambda _: market)
    monkeypatch.setattr(data_update, "require_storage_capacity", lambda *args, **kwargs: None)
    try:
        yield owner, plan, folder / WORKBOOK_FILE
    finally:
        history.release_history()


@pytest.mark.proves("product_host.workbook_admission_belongs_to_the_data_update")
def test_daily_admits_a_workbook_given_after_its_other_inputs_were_held(
    workbook_update, tmp_path, monkeypatch
) -> None:
    """A Daily keeps a new workbook for its workspace and day before reusing held inputs."""
    owner, plan, path = workbook_update
    listings = {"0700.HK": "listing-hk"}
    official, june, july = (NOW.date().replace(month=month, day=1) for month in (4, 6, 7))
    port = history.store()
    assert port is not None
    other = tmp_path / "other"
    other.mkdir()
    history.workspace_on_log(other, "other", workspace_id="other", root=port.root)
    with port.log.unit() as log:
        hkex = define_in(port.log, log, "provider", "HKEX", "HKEX", workspace="workbook")
    port.publish(
        "listing_terms",
        hkex,
        pa.table(
            {
                "listing_id": [world_listing("listing-hk")],
                "board_lot": [50],
                "stamp_duty": [True],
                "workbook_on": [official],
                "read_on": [official],
                "workbook_digest": ["before"],
                "refreshed_session": [official],
                "observed_at": [NOW.replace(month=4, day=1)],
            }
        ),
    )
    monkeypatch.setattr(advancement, "read_workspace_inputs", lambda *_: plan.before)
    monkeypatch.setattr(advancement, "score_source_identity", lambda _: "held-source")
    daily = SimpleNamespace(
        data=owner,
        session=SimpleNamespace(workspace=owner.session.workspace, task_control_registry=None),
        _commit=lambda _plan, _stage, _products, source: source,
    )
    run = SimpleNamespace(data_plan=plan)
    task = SimpleNamespace(task_id=None)

    def readback():
        return advancement.DecisionAdvancementApplication._execute(
            daily, run, advancement.STAGES[1], task, None
        )

    assert readback() == "held-source"
    write_workbook(path, june, ("00700", 100, "N"))
    june_body = path.read_bytes()
    with pytest.raises(advancement._DataStopped) as prepared:
        readback()
    assert prepared.value.result.failure_code == "fixture.after_workbook"
    write_workbook(path, july, ("00700", 200, "Y"))
    with pytest.raises(advancement._DataStopped):
        readback()
    held = listing_terms_history(listings, LATEST, workspace="workbook")
    assert [(row.workbook_on, row.board_lot, row.stamp_duty) for row in held["0700.HK"]] == [
        (official, 50, True),
        (june, 100, False),
        (july, 200, True),
    ]
    other_terms = listing_terms_history(listings, LATEST, workspace="other")
    assert [row.board_lot for row in other_terms["0700.HK"]] == [50]
    path.write_bytes(june_body)
    owner.clock = lambda: NOW + timedelta(days=1)
    plan.request.target_market_session = owner.clock().date()
    assert readback() == "held-source"
    assert listing_terms_history(listings, LATEST, workspace="workbook") == held


def _workbook_blocked(workbook_update, code, advice) -> None:
    owner, plan, _ = workbook_update
    result = owner.execute_step(plan, data_update._STAGES[1], cancelled=lambda: False)
    assert (result.disposition, result.failure_code) == (StageDisposition.BLOCKED, code)
    assert result.failure_cause is not None
    assert WORKBOOK_FILE in result.failure_cause.detail
    assert advice in result.failure_cause.detail


@pytest.mark.proves("product_host.workbook_admission_belongs_to_the_data_update")
@pytest.mark.parametrize("kind", ["wrong format", "duplicate"])
def test_bad_workbooks_block_the_data_stage_by_name(workbook_update, kind) -> None:
    """Invalid workbook contents end the data step with the named file and a replacement action."""
    _, _, path = workbook_update
    if kind == "wrong format":
        path.parent.mkdir()
        path.write_bytes(b"not a workbook")
    else:
        write_workbook(path, NOW.date(), ("00700", 100, "N"), ("00700", 100, "N"))
    _workbook_blocked(workbook_update, "data.listing_workbook_invalid", "Replace it")


@pytest.mark.proves("product_host.workbook_admission_belongs_to_the_data_update")
@pytest.mark.skipif(sys.platform != "win32", reason="Windows can deny workbook read sharing")
def test_an_open_excel_workbook_blocks_the_data_stage_by_name(workbook_update) -> None:
    """Denying read sharing ends the step with the workbook's name and an action to close it."""
    import ctypes
    from ctypes import wintypes

    _, _, path = workbook_update
    write_workbook(path, NOW.date(), ("00700", 100, "N"))
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.argtypes = (
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    )
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel.CloseHandle.restype = wintypes.BOOL
    handle = kernel.CreateFileW(str(path), 0x80000000, 0, None, 3, 0x80, None)
    assert handle not in (None, ctypes.c_void_p(-1).value)
    try:
        _workbook_blocked(workbook_update, "data.listing_workbook_unreadable", "Close the workbook")
    finally:
        assert kernel.CloseHandle(handle)


def plan(profile: str = "us", before: str = "monday", change: str | None = None) -> Any:
    return SimpleNamespace(
        request=SimpleNamespace(market_profile_id=profile), before=before, change=change
    )


@pytest.mark.proves("product_host.a_list_has_one_update_at_a_time")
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


@pytest.mark.proves("product_host.a_list_has_one_update_at_a_time")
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
