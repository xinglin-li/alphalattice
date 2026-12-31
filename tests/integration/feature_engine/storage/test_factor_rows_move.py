"""An earlier release's factor rows of a workspace, brought to the lake and read there."""

from __future__ import annotations

from datetime import UTC, date, datetime
from types import SimpleNamespace

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.store import CHOICES, feature_table
from alphalattice.foundation.data_layer.store_move import proved
from alphalattice.foundation.feature_engine.storage import factor_rows_move
from alphalattice.foundation.feature_engine.storage.value_store import (
    EVER,
    FeatureValueStore,
    builds_of,
    receipts_of,
)
from alphalattice.foundation.market_data_ops.storage import world_reads
from tests._support.frozen_inputs import frozen_copy
from tests._support.old_stores import into, keep_factor_rows, old_store

TEST_SOURCE = "src/alphalattice/foundation/feature_engine/storage/factor_rows_move.py"
PART = "blake3:" + "a" * 64
FACTORS = ("beta", "momentum")
BINDING = "blake3:" + "f" * 64
DAYS = [date(2024, 12, 31), date(2025, 1, 2)]
FIRST, FROZEN, LATE, SPLIT = 1_000, 1_500, 1_600, 2_000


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
    """Take the family over as the road does; what its proof said first, None where it failed."""
    moving.folder.mkdir(exist_ok=True)
    factor_rows_move.carry(moving)
    said = proved(factor_rows_move.moved_family(), moving)
    with moving.port().admitting(whole=True):
        factor_rows_move.take(moving)
    return said


@pytest.mark.proves("feature_engine.an_old_workspaces_factor_rows_are_read_in_the_lake")
def test_every_row_receipt_and_reason_comes_over_once(tmp_path, installed):
    """A second taking adds nothing, and a build is as old as it was."""
    with old_store() as store:
        built(store, FIRST, "A", reason=("momentum", "short", DAYS))
        built(store, FIRST, "B")
        built(store, SPLIT, "A", DAYS[1:], 2.0)
        with into(tmp_path, store) as moving:
            assert brought(moving) is not None
            values, wanted = values_of(moving, installed), {("A", DAYS[1]): 2.0}
            wanted |= {("A", DAYS[0]): 1.0} | {("B", day): 1.0 for day in DAYS}
            told = [one.began_us for one in builds_of(values.database)]
            assert (read(values), told) == (wanted, [SPLIT, FIRST])
            for day in DAYS:
                said = values.without_values(["A", "B"], FACTORS, day).to_pylist()
                assert [(one["listing_id"], one["reason"]) for one in said] == [("A", "short")]
            assert brought(moving) is not None
            assert (read(values), len(builds_of(values.database))) == (wanted, 2)


@pytest.mark.proves("feature_engine.an_old_workspaces_factor_rows_are_read_in_the_lake")
def test_an_input_frozen_before_is_read_from_its_own_file(tmp_path, installed):
    """Every row its copy holds with its hash and cutoffs, one no receipt tells of too, also once
    the workspace has other rows and the replaced ones went; a later input reads the lake."""
    body, bare = tmp_path / "body.duckdb", tmp_path / "bare.duckdb"
    with old_store(body) as frozen:
        built(frozen, FIRST, "A", reason=("momentum", "short", DAYS))
        built(frozen, LATE, "A", DAYS[1:], 3.0)
        built(frozen, FIRST, "B", value=4.0)
        frozen.execute("DELETE FROM feature_materialization_receipt WHERE listing_id = 'B'")
    with old_store(bare) as frozen:
        frozen.execute("CREATE TABLE research_workspace (name VARCHAR)")
    with old_store() as store:
        built(store, FIRST, "A", value=5.0)
        built(store, SPLIT, "A", value=2.0)
        with into(tmp_path, store) as moving:
            earlier = frozen_copy(tmp_path / "w", "1", FROZEN, store=body)
            later = frozen_copy(tmp_path / "w", "2", SPLIT, store=bare)
            wanted = {("A", DAYS[0]): 1.0, ("A", DAYS[1]): 3.0} | {("B", day): 4.0 for day in DAYS}
            for _ in ("moved", "cleaned up"):
                assert brought(moving) is not None
                own = FeatureValueStore(world_reads.placed(earlier), installed)
                away = earlier.rename(earlier.with_name("away"))
                with pytest.raises(DataError) as gone:
                    read(own)
                assert gone.value.failure.code == "research_experiment.input_file_unavailable"
                away.rename(earlier)
                assert read(own) == wanted
                with own.reading() as rows:
                    said = rows.relation(PART, ["A", "B"], EVER, row_hash=True, cutoffs=True)
                    told = rows.cursor.sql(f"FROM ({said}) ORDER BY ALL").fetchall()
                assert [(day, *names) for _, day, *names in told] == [
                    (DAYS[0], "A1000", f"A{DAYS[0]}1.0", "{}"),
                    (DAYS[1], "A1600", f"A{DAYS[1]}3.0", "{}"),
                    *((day, *2 * [f"B{day}4.0"], "{}") for day in DAYS),
                ]
                (why,) = own.without_values(["A"], FACTORS, DAYS[0]).to_pylist()
                assert (why["factor_id"], why["reason"]) == ("momentum", "short")
                assert read(FeatureValueStore(later, installed)) == {("A", d): 2.0 for d in DAYS}
                moving.port().let_go_replaced(datetime(2030, 1, 1, tzinfo=UTC))


@pytest.mark.proves("feature_engine.an_old_workspaces_factor_rows_are_read_in_the_lake")
def test_a_row_no_receipt_of_its_own_tells_of_comes_with_the_others(tmp_path, installed):
    """It is read with its value and cutoffs, whoever asks for its receipt finds none, and the proof
    counts it, of rows whose digests and years are the store's alone."""
    with old_store() as store:
        built(store, FIRST, "A")
        built(store, FIRST, "B")
        built(store, LATE, "B", DAYS[1:], 3.0)
        store.execute("DELETE FROM feature_materialization_receipt WHERE receipt_hash = 'B1600'")
        with into(tmp_path, store) as moving:
            family, year = factor_rows_move.moved_family(), f"{feature_table(PART)}-{DAYS[0].year}"
            assert brought(moving) == {"rows_without_receipt": 1}
            laid = moving.kept(year)
            at = laid.column_names.index("input_digest")
            moving.keep(year, laid.set_column(at, "input_digest", laid["row_hash"]))
            assert proved(family, moving) is None
            moving.keep(year, laid)
            assert proved(family, moving) == {"rows_without_receipt": 1}
            moving.keep(f"{feature_table(PART)}-1999", laid)
            assert proved(family, moving) is None
            assert brought(moving) == {"rows_without_receipt": 1}
            values = values_of(moving, installed)
            assert read(values) == {
                **{("A", day): 1.0 for day in DAYS},
                ("B", DAYS[0]): 1.0,
                ("B", DAYS[1]): 3.0,
            }
            with values.reading() as rows:
                said = rows.relation(PART, ["B"], EVER, row_hash=True, cutoffs=True)
                told = rows.cursor.sql(f"FROM ({said}) ORDER BY session_date").fetchall()
            assert [one[2:] for one in told] == [
                ("B1000", f"B{DAYS[0]}1.0", "{}"),
                (f"B{DAYS[1]}3.0", f"B{DAYS[1]}3.0", "{}"),
            ]
            found = receipts_of(values.database, ["A", "B"])
            assert sorted(found["receipt_hash"].to_pylist()) == ["A1000", "B1000"]
            assert [one.began_us for one in builds_of(values.database, (DAYS[1], DAYS[1]))] == [
                LATE,
                FIRST,
            ]


@pytest.mark.proves("feature_engine.an_old_workspaces_factor_rows_are_read_in_the_lake")
def test_a_workspace_that_was_never_built_brings_nothing(tmp_path):
    """Its store has none of the tables."""
    with old_store() as store, into(tmp_path, store) as moving:
        assert brought(moving) is not None
        port = history.store()
        assert port is not None
        found = port.lake.execute(
            "SELECT count(*) FROM duckdb_tables() WHERE table_name = ?", [CHOICES]
        )
        assert found.fetchall() == [(0,)]
