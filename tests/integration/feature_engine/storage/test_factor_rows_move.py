"""An earlier release's factor rows of a workspace, brought to the lake and read there."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

from alphalattice.foundation.data_layer import history, inputs
from alphalattice.foundation.data_layer.store import CHOICES
from alphalattice.foundation.feature_engine.storage import factor_rows_move, lake_values
from alphalattice.foundation.feature_engine.storage.value_store import (
    EVER,
    FeatureValueStore,
    builds_of,
)
from alphalattice.kernel.identity import blake3_filename
from tests._support.old_stores import into, keep_factor_rows, old_store

TEST_SOURCE = "src/alphalattice/foundation/feature_engine/storage/factor_rows_move.py"
PART = "blake3:" + "a" * 64
FACTORS = ("beta", "momentum")
BINDING = "blake3:" + "f" * 64
DAYS = [date(2024, 12, 31), date(2025, 1, 2)]
FIRST, LATE, FROZEN, SPLIT = 1_000, 1_400, 1_500, 2_000


@pytest.fixture(autouse=True)
def installed(monkeypatch):
    """A catalog of one part."""
    one = SimpleNamespace(binding=SimpleNamespace(catalog_hash=PART), factor_ids=FACTORS)
    layer = SimpleNamespace(
        catalog=one, parts=(one,), part_hashes=(PART,), part={PART: one}.__getitem__
    )
    over = SimpleNamespace(over=lambda _catalog: layer)
    monkeypatch.setattr(factor_rows_move, "FeatureCatalogLayer", over)
    return layer


def built(store, hour, listing, days=DAYS, value=1.0, reason=None):
    """A build of the earlier release at `hour`, in a store of its own form."""
    keep_factor_rows(store, FACTORS, PART, hour, listing, days, value, reason)


def values_of(moving, layer, where="w"):
    """The factor rows of the workspace as today's product reads them."""
    return FeatureValueStore(moving.folder.parent / where / "market-data.duckdb", layer)


def read(values):
    """The first factor of every row, by listing and day."""
    with values.reading() as rows:
        query = None if rows is None else rows.relation(PART, ["A", "B"], EVER, FACTORS[:1])
        if query is None:
            return {}
        found = rows.cursor.sql(f"FROM ({query})").fetchnumpy()
    days = found["session_date"].astype("datetime64[D]").tolist()
    return dict(zip(zip(found["listing_id"], days, strict=True), found["beta"], strict=True))


def brought(moving):
    """Take the family over as the road does; whether it was proved first."""
    moving.folder.mkdir(exist_ok=True)
    factor_rows_move.carry(moving)
    proved = all(old == new for old, new in factor_rows_move.proof(moving))
    with moving.port().admitting(whole=True):
        factor_rows_move.take(moving)
    return proved


@pytest.mark.proves("feature_engine.an_old_workspaces_factor_rows_are_read_in_the_lake")
def test_every_row_receipt_and_reason_comes_over_once(tmp_path, installed):
    """A second taking adds nothing, and a build is as old as it was."""
    with old_store() as store:
        built(store, FIRST, "A", reason=("momentum", "short", DAYS))
        built(store, FIRST, "B")
        built(store, SPLIT, "A", DAYS[1:], 2.0)
        with into(tmp_path, store) as moving:
            assert brought(moving)
            values, wanted = values_of(moving, installed), {("A", DAYS[1]): 2.0}
            wanted |= {("A", DAYS[0]): 1.0} | {("B", day): 1.0 for day in DAYS}
            told = [one.began_us for one in builds_of(values.database)]
            assert (read(values), told) == (wanted, [SPLIT, FIRST])
            for day in DAYS:
                said = values.without_values(["A", "B"], FACTORS, day).to_pylist()
                assert [(one["listing_id"], one["reason"]) for one in said] == [("A", "short")]
            assert brought(moving)
            assert (read(values), len(builds_of(values.database))) == (wanted, 2)


@pytest.mark.proves("feature_engine.an_old_workspaces_factor_rows_are_read_in_the_lake")
def test_an_input_reads_the_rows_it_was_frozen_with(tmp_path, installed, monkeypatch):
    """The row a split replaced since is its own alone, and so are the days of a build that had
    begun by then and was not done: its copy has no receipt of it."""
    copy = tmp_path / "w" / "research-inputs" / blake3_filename(BINDING) / "source"
    copy.mkdir(parents=True)
    with old_store(copy / "market-data.duckdb") as frozen:
        built(frozen, FIRST, "A")
    monkeypatch.setattr(lake_values, "frozen", lambda _read, _workspace: {BINDING: FROZEN})
    monkeypatch.setattr(inputs, "kept", lambda *_, **__: True)
    monkeypatch.setattr(inputs, "view", lambda *_, **__: copy.parents[1])
    with old_store() as store:
        built(store, FIRST, "A")
        built(store, LATE, "A", [date(2025, 1, 3)])
        built(store, SPLIT, "A", value=2.0)
        built(store, SPLIT, "B")
        with into(tmp_path, store) as moving:
            assert brought(moving)
            held = values_of(moving, installed, copy.relative_to(tmp_path))
            assert read(held) == {("A", day): 1.0 for day in DAYS}
            assert [one.began_us for one in builds_of(held.database)] == [FIRST]
            now = {("A", day): 2.0 for day in DAYS} | {("B", day): 1.0 for day in DAYS}
            now[("A", date(2025, 1, 3))] = 1.0
            assert read(values_of(moving, installed)) == now


@pytest.mark.proves("feature_engine.an_old_workspaces_factor_rows_are_read_in_the_lake")
def test_a_row_no_receipt_tells_of_is_not_brought_in_silence(tmp_path):
    """The proof says the store holds more than was laid down, so the road refuses it."""
    with old_store() as store:
        built(store, FIRST, "A")
        store.execute("DELETE FROM feature_materialization_receipt")
        with into(tmp_path, store) as moving:
            moving.folder.mkdir()
            factor_rows_move.carry(moving)
            assert not all(old == new for old, new in factor_rows_move.proof(moving))


@pytest.mark.proves("feature_engine.an_old_workspaces_factor_rows_are_read_in_the_lake")
def test_a_workspace_that_was_never_built_brings_nothing(tmp_path):
    """Its store has none of the tables."""
    with old_store() as store, into(tmp_path, store) as moving:
        assert brought(moving)
        port = history.store()
        assert port is not None
        found = port.lake.execute(
            "SELECT count(*) FROM duckdb_tables() WHERE table_name = ?", [CHOICES]
        )
        assert found.fetchall() == [(0,)]
