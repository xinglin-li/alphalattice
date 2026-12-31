"""A workspace's factor rows carried to a machine that never built them."""

from __future__ import annotations

import shutil
from datetime import date
from types import SimpleNamespace

import pytest

from alphalattice.foundation.data_layer import arrays
from alphalattice.foundation.data_layer.history_runtime import holding
from alphalattice.foundation.data_layer.log import envelope
from alphalattice.foundation.feature_engine.storage import (
    carried_values,
    lake_values,
    value_reads,
)
from alphalattice.foundation.feature_engine.storage.lake_values import BUILT
from alphalattice.foundation.feature_engine.storage.value_store import EVER, FeatureValueStore
from alphalattice.kernel.clock import wall_time_ns
from tests._support.factor_writes import factor_write
from tests._support.history_fixtures import workspace_recorded

TEST_SOURCE = "src/alphalattice/foundation/feature_engine/storage/carried_values.py"
DAYS = [date(2024, 1, 2), date(2024, 1, 3)]
AXES = {"blake3:" + "a" * 64: ("beta", "momentum"), "blake3:" + "b" * 64: ("added",)}
BASE, ADDED = AXES


def layer():
    """A catalog of a base part and one added factor."""
    parts = [
        SimpleNamespace(binding=SimpleNamespace(catalog_hash=part), factor_ids=factors)
        for part, factors in AXES.items()
    ]
    whole = SimpleNamespace(
        binding=SimpleNamespace(catalog_hash="blake3:" + "c" * 64),
        factor_ids=sum(AXES.values(), ()),
    )
    named = dict(zip(AXES, parts, strict=True))
    return SimpleNamespace(
        catalog=whole, parts=tuple(parts), part_hashes=tuple(AXES), part=named.__getitem__
    )


def row(listing, day, part=BASE, value=1.0, source=""):
    """A write of one row, its first factor `value`."""
    sent = factor_write(listing, [day], part, AXES[part], source=source)
    sent.rows[AXES[part][0]] = value
    names = [
        name.__class__(
            name.session_date,
            name.canonical_cutoffs,
            name.cutoff_set_hash,
            f"{name.row_hash}{value}",
            name.input_digest,
        )
        for name in sent.row_identities
    ]
    return factor_write(
        listing, [day], part, AXES[part], source=source, rows=sent.rows, row_identities=tuple(names)
    )


def read(values, part=BASE):
    """What a workspace reads of a part's first factor, by listing and day."""
    with values.reading() as rows:
        query = None if rows is None else rows.relation(part, ["A", "B"], EVER, AXES[part][:1])
        if query is None:
            return {}
        found = rows.cursor.sql(f"FROM ({query})").to_arrow_table().to_pylist()
    told = {(one["listing_id"], one["session_date"]): one[AXES[part][0]] for one in found}
    assert len(told) == len(found)  # each row is read once
    return told


def carried(folder, stands=lambda _: False):
    """The files of the workspace `kept` laid in `folder` as a restore lays them, by name."""
    laid, names = folder / carried_values.FOLDER, []
    laid.mkdir(parents=True, exist_ok=True)
    for name, rows, table in carried_values.read("kept", stands):
        names.append((name.rpartition("-")[2], rows, table is None))
        if table is not None:
            arrays.write_parquet_file(laid / name, table)
    return names


@pytest.fixture
def machine(tmp_path, monkeypatch):
    """Open a data root of its own, holding a workspace of this id; gives its rows' store."""

    def opened(name, workspace):
        folder = tmp_path / name / "ws"
        folder.mkdir(parents=True, exist_ok=True)
        monkeypatch.setenv("ALPHALATTICE_DATA_ROOT", str(tmp_path / name / "data"))
        return workspace_recorded(workspace, folder), FeatureValueStore(
            folder / "market-data.duckdb", layer()
        )

    return opened


@pytest.mark.proves("feature_engine.a_backup_carries_the_rows_a_workspace_reads")
def test_a_build_goes_in_a_file_of_the_rows_still_read_by_it(machine, tmp_path):
    """A file stands for as long as its build's rows are read, and a row chosen anew is in its
    new build's."""
    opened, values = machine("first", "kept")
    with opened:
        values.persist([row("A", DAYS[0]), row("B", DAYS[0])], began_us=1)
        values.persist([row("A", DAYS[1]), row("A", DAYS[1], ADDED)], began_us=2)
        assert sorted(carried(tmp_path)) == [("2.parquet", 2, False)] * 2
        assert sorted(carried(tmp_path, lambda _: True)) == [("2.parquet", 2, True)] * 2
        values.persist([row("B", DAYS[0], value=2.0, source="split")], began_us=3)
        kept = {path.name for path in (tmp_path / carried_values.FOLDER).iterdir()}
        again = carried(tmp_path, kept.__contains__)
    assert sorted(again) == [*[("1.parquet", 1, False)] * 2, ("2.parquet", 2, True)]


@pytest.mark.proves("feature_engine.a_backup_carries_the_rows_a_workspace_reads")
def test_a_restored_workspace_reads_its_own_bits_where_others_stand(machine, tmp_path):
    """Another workspace of the new machine keeps the bits it reads by the same digest, a day the
    restored one has built since keeps that build, and a second open changes nothing."""
    opened, values = machine("first", "kept")
    with opened:
        rows = [*(row("A", day) for day in DAYS), row("A", DAYS[0], ADDED)]
        values.persist(rows, began_us=1)
        wanted = read(values)
        carried(tmp_path / "second" / "kept")
    opened, other = machine("second", "other")
    kept = tmp_path / "second" / "kept"
    with opened:
        other.persist([row("A", DAYS[0], value=1.5)], began_us=1)
        with workspace_recorded("kept", kept):
            mine = FeatureValueStore(kept / "market-data.duckdb", layer())
            assert carried_values.admit(kept, "kept") == 3
            assert (read(mine), read(mine, ADDED)) == (wanted, {("A", DAYS[0]): 1.0})
            assert read(other) == {("A", DAYS[0]): 1.5}
            assert carried_values.admit(kept, "kept") == 0


@pytest.mark.proves("feature_engine.a_backup_carries_the_rows_a_workspace_reads")
def test_a_build_of_more_rows_than_are_read_at_once_goes_by_month(machine, tmp_path, monkeypatch):
    """A month that stands is not written again, one between two that changed included, and a
    restore reads them all."""
    monkeypatch.setattr(carried_values, "ROWS_AT_ONCE", 3)
    january, _, march, april = days = [date(2024, month, 2) for month in range(1, 5)]
    kept = tmp_path / "second" / "kept"
    opened, values = machine("first", "kept")
    with opened:
        values.persist([row("B", january)], began_us=1)
        values.persist([*(row("A", day) for day in days), row("A", april, ADDED)], began_us=2)
        assert [one[1] for one in carried(kept)] == [1, 1, 1, 1, 2]
        names = {one.name for one in (kept / carried_values.FOLDER).iterdir()}
        split = [row("A", day, value=2.0, source="split") for day in (january, march)]
        monkeypatch.setattr(lake_values, "frozen", lambda *_: {"input": wall_time_ns() // 1000})
        frozen = lake_values.frozen()
        monkeypatch.setattr(lake_values, "frozen", lambda *_: frozen)
        values.persist(split, began_us=3)
        wanted, again = read(values), carried(kept, names.__contains__)
        assert sorted(one[1] for one in again if one[2]) == [1, 1, 2]
        shutil.rmtree(kept)
        assert sorted(one[1] for one in carried(kept)) == [1, 1, 1, 1, 2, 2]
    with machine("second", "other")[0], workspace_recorded("kept", kept):
        mine = FeatureValueStore(kept / "market-data.duckdb", layer())
        assert carried_values.admit(kept, "kept") == 8
        assert (read(mine), read(mine, ADDED)) == (wanted, {("A", april): 1.0})


@pytest.mark.proves("feature_engine.a_backup_carries_the_rows_a_workspace_reads")
def test_a_restored_input_reads_the_rows_it_was_frozen_with(machine, tmp_path, monkeypatch):
    """A row replaced since goes with those the workspace reads, and is not read as one of them; a
    day corrected and corrected back is one row that two builds chose."""
    kept, moment = tmp_path / "second" / "kept", 0

    def as_frozen(values):
        with monkeypatch.context() as look:
            look.setattr(value_reads, "seen_us", lambda *_: moment)
            return read(values)

    opened, values = machine("first", "kept")
    with opened:
        values.persist([row("A", day) for day in DAYS], began_us=1)
        moment = wall_time_ns() // 1000
        values.persist([row("A", day, value=2.0, source="split") for day in DAYS], began_us=2)
        values.persist([row("A", DAYS[0])], began_us=3)
        monkeypatch.setattr(lake_values, "frozen", lambda *_: {"input": moment})
        wanted = as_frozen(values), read(values)
        carried(kept)
        told = holding().read(
            "SELECT event_id, type, occurred_us, attrs FROM event WHERE type = ?", (BUILT,)
        )
        told = [tuple(one) for one in told]
    assert wanted == ({("A", day): 1.0 for day in DAYS}, {("A", DAYS[0]): 1.0, ("A", DAYS[1]): 2.0})
    with machine("second", "other")[0], workspace_recorded("kept", kept):
        lake_values.define_built(holding(), "kept")
        for event, type_, at, attrs in told:
            one = envelope(type_, ("workspace", "kept"), workspace="kept", node="store")
            one |= {"event_id": event, "occurred_us": at, "attrs": attrs}
            holding().append(one)
        mine = FeatureValueStore(kept / "market-data.duckdb", layer())
        assert carried_values.admit(kept, "kept") == 4
        assert (as_frozen(mine), read(mine)) == wanted
