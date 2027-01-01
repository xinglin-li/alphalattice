"""A workspace's factor rows through the Host that writes them, and with none."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pandas as pd
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import history, store
from alphalattice.foundation.feature_engine.storage import value_reads
from alphalattice.foundation.feature_engine.storage.value_store import (
    EVER,
    FeatureValueStore,
    builds_of,
)
from tests._support.factor_writes import factor_write
from tests._support.frozen_inputs import frozen_copy
from tests._support.history_fixtures import workspace_recorded

TEST_SOURCE = "src/alphalattice/foundation/feature_engine/storage/value_store.py"
PART = "blake3:" + "a" * 64
DAYS = [date(2024, 1, 2), date(2024, 1, 3)]
FACTORS = ("beta", "momentum")


def layer():
    """A catalog of one part, as the store asks it."""
    only = SimpleNamespace(binding=SimpleNamespace(catalog_hash=PART), factor_ids=FACTORS)
    return SimpleNamespace(catalog=only, parts=(only,), part_hashes=(PART,), part=lambda _: only)


def write(listing, reason="short", *, factors=None, days=DAYS, source=""):
    """A listing's rows, each factor in `factors` without a value for `reason`."""
    facts = [(day, name, reason) for day in days for name in factors or FACTORS]
    return factor_write(
        listing,
        days,
        PART,
        FACTORS,
        source=source,
        ineligibility=pd.DataFrame(facts, columns=["session_date", "factor_id", "reason"]),
        idempotency_key=f"{listing}{reason}",
        factor_ids=factors,
    )


@pytest.fixture
def folder(tmp_path):
    """A workspace this process's Host holds open."""
    workspace = tmp_path / "ws"
    workspace.mkdir()
    with workspace_recorded("factors", workspace):
        yield workspace


@pytest.mark.proves("feature_engine.the_host_writes_and_any_process_reads_factor_rows")
def test_a_group_is_written_and_read_under_the_workspaces_own_names(folder):
    """A listing no build reached holds nothing."""
    values = FeatureValueStore(folder / "market-data.duckdb", layer())
    receipts = values.persist([write("US:B"), write("US:A")], began_us=1)
    assert len(set(receipts)) == 2
    assert values.held(PART, ["US:A", "US:B", "US:C"]) == {"US:A", "US:B"}
    assert values.held(PART, ["US:A"], (DAYS[1], EVER[1])) == {"US:A"}
    assert values.held(PART, ["US:A"], (date(2024, 2, 1), EVER[1])) == frozenset()


@pytest.mark.proves("feature_engine.the_host_writes_and_any_process_reads_factor_rows")
def test_a_long_load_merges_the_files_of_its_groups_and_not_what_it_merged(folder, monkeypatch):
    """Its rows read as before, and the last merge takes every file."""
    values = FeatureValueStore(folder / "market-data.duckdb", layer())
    listings = ["US:A", "US:B", "US:C"]
    for at, listing in enumerate(listings, start=1):
        values.persist([write(listing)], began_us=at)

    def files():
        said = "SELECT file_count FROM ducklake_table_info('lake') WHERE table_name = ?"
        return history.store().lake.execute(said, [store.feature_table(PART)]).fetchone()[0]

    assert files() == 3
    with monkeypatch.context() as patch:
        patch.setattr(store, "SMALL_FILE", 1)  # as if each were merged already
        values.settle([PART], loading=True)
    assert files() == 3
    values.settle([PART], loading=True)
    assert files() == 1 and values.held(PART, listings) == set(listings)
    values.persist([write("US:D")], began_us=9)
    values.settle([PART])
    assert files() == 1 and values.held(PART, [*listings, "US:D"]) == {*listings, "US:D"}


@pytest.mark.proves("feature_engine.the_host_writes_and_any_process_reads_factor_rows")
def test_the_newest_build_of_a_factor_says_why_it_has_no_value(folder):
    """A build of one factor leaves what an earlier one said of the others, and of the days it did
    not reach."""
    values = FeatureValueStore(folder / "market-data.duckdb", layer())
    values.persist([write("US:A")], began_us=1)
    values.persist([write("US:A", "flat", factors=["beta"], days=DAYS[1:], source="2")], began_us=2)

    def why(day):
        rows = values.without_values(["US:A", "US:B"], FACTORS, day).to_pylist()
        return {row["factor_id"]: row["reason"] for row in rows}

    assert why(DAYS[0]) == {"beta": "short", "momentum": "short"}
    assert why(DAYS[1]) == {"beta": "flat", "momentum": "short"}
    assert why(date(2024, 1, 4)) == {}


@pytest.mark.proves("feature_engine.the_host_writes_and_any_process_reads_factor_rows")
def test_a_workspace_no_host_holds_is_not_written(tmp_path):
    """It is refused by name, and holds no row to read."""
    values = FeatureValueStore(tmp_path / "unknown" / "market-data.duckdb", layer())
    sent = [write("US:A")]
    with pytest.raises(DataError) as refused:
        values.persist(sent, began_us=1)
    assert refused.value.failure.code == "feature.values_need_host"
    assert values.held(PART, ["US:A"]) == frozenset()
    assert values.without_values(["US:A"], FACTORS, DAYS[0]).num_rows == 0


@pytest.mark.proves("feature_engine.a_frozen_input_reads_the_rows_it_was_frozen_with")
def test_a_frozen_input_reads_and_names_the_builds_of_its_moment(folder):
    """A correction its workspace reads is not there, nor the build that made it."""
    values = FeatureValueStore(folder / "market-data.duckdb", layer())
    values.persist([write("US:A")], began_us=1)
    values.persist([write("US:A", source="corrected")], began_us=3)
    frozen = FeatureValueStore(frozen_copy(folder, "1", 2), layer())
    asked = (PART, ["US:A"], EVER)
    now = values.listing_rows(*asked).column("input_digest").to_pylist()
    then = frozen.listing_rows(*asked).column("input_digest").to_pylist()
    assert [name.endswith("corrected") for name in (*now, *then)] == [True, True, False, False]
    for later in (3, 2**62):  # a moment that is asked for never reaches past the input's own
        with value_reads.reading(frozen.database, layer(), by_us=later) as rows:
            found = rows.cursor.sql(rows.relation(*asked)).to_arrow_table()
        assert sorted(found.column("input_digest").to_pylist()) == sorted(then)
        assert [one.began_us for one in builds_of(frozen.database, by_us=later)] == [1]
