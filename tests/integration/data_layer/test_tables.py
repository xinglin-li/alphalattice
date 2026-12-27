"""The tables an agent's blocks make, on a real log and data root (data_layer.tables)."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from alphalattice.foundation.data_layer import governance, tables
from alphalattice.foundation.data_layer.log import HostLog
from alphalattice.foundation.data_layer.root import create_data_root
from tests._support.history_fixtures import open_store_fixture

TEST_SOURCE = "src/alphalattice/foundation/data_layer/tables.py"
STEPS = {"from": "SELECT * FROM price", "steps": [{"do": "transform", "new": {"a": "close"}}]}


@pytest.fixture
def opened(tmp_path: Path):
    """A log over a new data root, with a workspace in it."""
    root = tmp_path / "data"
    create_data_root(root)
    with HostLog.open(root) as log:
        for one in ("w1", "w2"):
            log.record("workspace.created", ("workspace", one), {"name": one}, workspace=one)
        yield log, root


def _keep(opened: Any, name: str = "gaps", *, body: bytes = b"rows", **more: Any) -> tables.Made:
    log, root = opened
    source = root / "made.parquet"
    source.write_bytes(body)
    told: dict[str, Any] = {
        "workspace": "w1",
        "steps": STEPS,
        "card": [{"name": "a", "known": 0}],
        "content": "c",
        "rows": 3,
        "through": "2026-12-21",
    } | more
    workspace = told.pop("workspace")
    return tables.keep(log, root, workspace, name, source=source, **told)


@pytest.mark.proves("data_layer.a_table_is_kept_by_name_and_can_be_made_again")
def test_a_table_whose_body_is_gone_keeps_what_makes_it_and_a_pin_keeps_the_body(
    opened, monkeypatch
):
    """The store's own sweep takes it once its time is over, or sooner past the cap; its steps
    stay, and it is made again under the same name."""
    log, root = opened
    kept, gone = _keep(opened, "kept", body=b"one"), _keep(opened, "gone", body=b"two")
    assert tables.held(log, root, "w2", "kept") is None
    tables.pin(log, "w1", kept.artifact)
    tables.pin(log, "w1", kept.artifact)
    monkeypatch.setattr(governance, "UNHELD", timedelta(0))
    port = open_store_fixture(root, log)
    assert port.collect_unheld() == [gone.artifact]
    assert tables.held(log, root, "w1", "kept") == kept
    left = tables.held(log, root, "w1", "gone")
    assert (left.body, left.steps) == (None, STEPS)
    monkeypatch.setattr(governance, "UNHELD", timedelta(days=7))
    assert _keep(opened, "gone", body=b"two").body.read_bytes() == b"two"
    assert port.collect_unheld() == []
    monkeypatch.setattr(governance, "TABLES_CAP_BYTES", 2)  # which the pinned one is no part of
    assert port.collect_unheld() == [tables.held(log, root, "w1", "gone").artifact]
    port.close()
