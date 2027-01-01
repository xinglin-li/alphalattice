"""An older store's Panels, read as they stood once they are events, their rows in the lake."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import duckdb
import pyarrow.compute as pc
import pytest

from alphalattice.control.workspace_runtime.artifacts import (
    PANEL_LIFECYCLES,
    feature_panel_lifecycles,
)
from alphalattice.foundation.data_layer.history_runtime import held
from alphalattice.foundation.data_layer.panels import Panels
from alphalattice.foundation.data_layer.panels_move import FOLDER, moved_family
from alphalattice.foundation.data_layer.store_move import Moving
from alphalattice.foundation.feature_engine.panels import availability_move
from alphalattice.kernel import storage
from tests._support.old_stores import LIST_PANELS, PANELS, TOLD_SO_FAR, into, keep_rows, taken
from tests.workspace_maintenance.acquisition_manifest import NOW

TEST_SOURCE = "src/alphalattice/foundation/data_layer/panels_move.py"
pytestmark = pytest.mark.proves("data_layer.an_older_stores_panels_stand_as_they_stood")
IN_USE, REPLACED, REFUSED = ("blake3:" + digit * 64 for digit in "213")


@pytest.fixture
def store() -> Any:
    """An older store with every way a Panel stood."""
    made = duckdb.connect()
    keep_rows(made, LIST_PANELS, PANELS)
    return made


@pytest.fixture
def moving(tmp_path: Path, store: Any) -> Iterator[Moving]:
    """That store into one data root."""
    with into(tmp_path / "one", store) as at:
        yield at


def lifecycles_told(home: Path, stands: dict[str, str]) -> None:
    """The earlier release's file of how the snapshots stand, which says this of each; one refused
    has no files."""
    files = {"QUARANTINED": "MISSING_OR_TAMPERED"}
    said = [
        {"snapshot_hash": one, "lifecycle": state, "reason": "why"}
        | {"physical_availability": files.get(state, "AVAILABLE")}
        for one, state in stands.items()
    ]
    (home / FOLDER).mkdir(parents=True, exist_ok=True)
    (home / FOLDER / PANEL_LIFECYCLES).write_bytes(feature_panel_lifecycles(said))


def test_every_panel_of_an_older_store_stands_as_it_stood(moving: Moving, tmp_path: Path) -> None:
    """A snapshot of before its Panel's binding was kept has it from the Panel in use. What the log
    knows already is told no second time. One refused in the file alone, by a release that stopped
    before its row, stays refused, and the proof asks for what tells it."""
    moving.folder.mkdir()
    lifecycles_told(tmp_path, {IN_USE: "ACTIVE", REPLACED: "ACTIVE", REFUSED: "ACTIVE"})
    moving, family = replace(moving, home=tmp_path), moved_family()
    family.carry(moving)
    ((was, now),) = family.proof(moving)
    assert was == now and was[0] == sum(len(PANELS[table]) for table in family.tables[:-1])
    family.take(moving)

    panels = Panels("w")
    panel = panels.in_use("us")
    assert panel is not None and panel["materialization_receipt_hash"] == "r1"
    serves = panels.of_the_one_in_use(panel)
    assert serves is not None and serves["snapshot_hash"] == IN_USE
    stood = {
        one["snapshot_hash"]: (one["state"], one["reason"], one["files"], one["panel_binding_hash"])
        for one in panels.snapshots()
    }
    assert stood == {
        IN_USE: ("ACTIVE", None, "AVAILABLE", "b1"),
        REPLACED: ("SUPERSEDED", "replaced_by_newer_snapshot", "EVICTED_BY_RETENTION", "b0"),
        REFUSED: ("QUARANTINED", "a column of one value", "AVAILABLE", "b2"),
    }
    began = round(NOW.timestamp() * 1_000_000)
    assert panels.begun_hours() == (began, began + 5)
    so_far = held().read(TOLD_SO_FAR, ())
    family.take(moving)
    assert held().read(TOLD_SO_FAR, ()) == so_far

    lifecycles_told(tmp_path, {IN_USE: "QUARANTINED", REPLACED: "QUARANTINED", REFUSED: "ACTIVE"})
    taken(moving, family)
    laid = moving.kept(family.name)
    by_the_file = pc.match_substring(laid["attrs"], PANEL_LIFECYCLES)
    assert laid.filter(by_the_file)["subject"].to_pylist() == [REPLACED, IN_USE, IN_USE]
    moving.keep(family.name, laid.filter(pc.invert(by_the_file)))
    ((was, now),) = family.proof(moving)
    assert was != now
    stands = {
        one["snapshot_hash"]: (one["state"], one["reason"], one["files"])
        for one in panels.snapshots()
    }
    assert stands == {
        IN_USE: ("QUARANTINED", "why", "MISSING_OR_TAMPERED"),
        REPLACED: ("QUARANTINED", "why", "EVICTED_BY_RETENTION"),
        REFUSED: stood[REFUSED][:3],
    }


def test_a_store_that_went_on_after_an_old_backup_adds_what_the_log_lacks(
    moving: Moving, store: Any
) -> None:
    """Another Panel since is told; the one before it, which the log has gone on from, stands."""
    so_far = taken(moving, moved_family())
    store.execute(
        "INSERT INTO panel_materialization_receipt SELECT * REPLACE ('r3' AS receipt_hash,"
        " observed_at + INTERVAL 1 HOUR AS observed_at) FROM panel_materialization_receipt"
        " WHERE receipt_hash = 'r2'"
    )
    assert taken(moving, moved_family()) == so_far + 1
    store.execute("DELETE FROM panel_materialization_receipt WHERE receipt_hash = 'r3'")
    assert taken(moving, moved_family()) == so_far + 1


def test_every_row_measured_before_stands_with_its_digest_and_its_hour(moving: Moving) -> None:
    """The hour is its last revision's, or its Panel's; a build that came to nothing left a row
    and no Panel, and that is of the day after its session."""
    moving.folder.mkdir()
    family = availability_move.moved_family()
    family.carry(moving)
    ((was, now),) = family.proof(moving)
    assert was == now and was[0] == len(PANELS["panel_cross_section_availability"])
    family.take(moving)
    family.take(moving)
    with storage.cursor(moving.port().lake) as cursor:
        rows = cursor.execute(
            "SELECT availability_hash, epoch_us(measured_at) FROM panel_availability_latest"
            " WHERE workspace_id = 'w'"
        ).fetchall()
        kept = storage.first(cursor.execute("SELECT count(*) FROM lake.world.panel_availability"))
    began = round(NOW.timestamp() * 1_000_000)
    midnight = NOW.replace(year=2026, month=7, day=31, hour=0, minute=0, second=0, microsecond=0)
    unnamed = round(midnight.timestamp() * 1_000_000)
    assert dict(rows) == {"h1": began, "h3": began + 5, "h4": unnamed}
    assert kept == (3,)
