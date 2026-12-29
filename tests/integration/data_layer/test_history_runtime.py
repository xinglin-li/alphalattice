"""A workspace's folder that was removed and made again under its old name: what this process
remembers of the first never answers for the second."""

from __future__ import annotations

import shutil
from collections.abc import Callable
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from alphalattice.control.product_host.composition import company_reports
from alphalattice.control.product_host.storage.inventory import workspace_storage_capacity
from alphalattice.control.workspace_runtime.database import release_idle_workspace_databases
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.market_data_ops.runtime.asked_names import AskedNames
from alphalattice.foundation.market_data_ops.storage import world, world_reads
from alphalattice.investment.portfolio_strategy_lab.publication import artifacts
from alphalattice.kernel.identity import blake3_filename
from tests._support.identity_fixtures import fixture_digest
from tests.integration.market_data_ops.runtime.test_asked_names import NOW, PROFILE, Source

TEST_SOURCE = "src/alphalattice/foundation/data_layer/history_runtime.py"
DAY = date(2026, 8, 3)


def _prices(folder: Path, _first: bool, _patch: pytest.MonkeyPatch) -> bool:
    """Whether the source is asked for a company, here one it does not know."""
    source = Source()
    AskedNames(folder, PROFILE).fetch(["NOPE"], source, through=DAY, observed_at=NOW)
    return bool(source.asked)


def _reports(folder: Path, _first: bool, patch: pytest.MonkeyPatch) -> bool:
    """Whether a company's reports are read."""
    brought = SimpleNamespace(reports=1, figures=2, lacking=())
    patch.setattr(company_reports, "named_source", object)
    patch.setattr(company_reports, "points_reader", lambda _folder: None)
    patch.setattr(company_reports, "keep_up", lambda *_asked: brought)
    client = SimpleNamespace(close=lambda: None)
    patch.setattr(company_reports, "workspace_files_transport", lambda *_a, **_limits: client)
    company = company_reports.Company("APP", "app", DAY)
    registry: Any = SimpleNamespace(entries=[SimpleNamespace(ticker="APP", cik="0001751008")])
    told = company_reports.bring_reports(
        folder, [company], registry, through=DAY, clock=lambda: NOW, permitted=lambda: True
    )
    return bool(told["APP"]["read_now"])


def _lanes(folder: Path, first: bool, _patch: pytest.MonkeyPatch) -> bool:
    """Whether the folder's own lane files are read: the first was made before the array store."""
    (folder / artifacts.MANIFEST).write_text("{}", encoding="utf-8")
    if first:
        lanes = folder / artifacts.LAB / "books"
        lanes.mkdir(parents=True)
        (lanes / f"{blake3_filename(fixture_digest('lane'))}.parquet").write_bytes(b"lane")
    return artifacts._files(folder) is not None


def _world(folder: Path, _first: bool, patch: pytest.MonkeyPatch) -> bool:
    """Whether the world store answers for its prices: only the first was published there."""
    patch.setattr(world, "published", lambda owner: owner == "first")
    row = SimpleNamespace(fetchone=lambda: ("lake",), complete=lambda: None)
    cursor = SimpleNamespace(execute=lambda _statement: row)
    return world_reads._serves(cursor, folder / "market-data.duckdb")


def _size(folder: Path, first: bool, _patch: pytest.MonkeyPatch) -> int:
    """The bytes counted against its storage cap."""
    (folder / "artifacts").mkdir()
    (folder / "artifacts" / "kept").write_bytes(b"x" * (4096 if first else 10))
    return int(workspace_storage_capacity(folder, last_sample=True).measured_data_bytes)


type _Ask = Callable[[Path, bool, pytest.MonkeyPatch], object]
MEMORIES: dict[str, tuple[_Ask, object, object]] = {
    "prices-asked": (_prices, True, True),
    "reports-brought": (_reports, True, True),
    "lane-files": (_lanes, True, False),
    "world-serves": (_world, True, False),
    "storage-counted": (_size, 4096, 10),
}


@pytest.mark.proves("data_layer.a_folder_made_again_is_answered_for_itself")
@pytest.mark.parametrize("memory", list(MEMORIES), ids=list(MEMORIES))
def test_a_folder_made_again_is_answered_for_itself(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, memory: str
) -> None:
    """The first is used and removed; another workspace in its place is then asked the same."""
    ask, *answers = MEMORIES[memory]
    folder, told = tmp_path / "workspace", []
    for named in ("first", "second"):
        folder.mkdir()
        history.open_history(named, named, folder, root=tmp_path / "data")
        try:
            told.append(ask(folder, named == "first", monkeypatch))
        finally:
            release_idle_workspace_databases()
            history.release_history()
        shutil.rmtree(folder)

    assert told == answers
