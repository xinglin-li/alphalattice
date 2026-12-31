"""An older store's operations on a list, read as they stood once they are events."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import duckdb
import pytest

from alphalattice.foundation.data_layer.store_move import Moving
from alphalattice.foundation.market_data_ops.storage.list_work import ListWork
from alphalattice.foundation.market_data_ops.storage.list_work_move import moved_family
from tests._support.old_stores import LIST_WORK, WORK, into, keep_rows, taken

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/storage/list_work_move.py"
pytestmark = pytest.mark.proves("market_data_ops.an_older_stores_operations_stand_as_they_stood")
CHANGED = {"new_sessions": ["2026-07-31"]}


@pytest.fixture
def store() -> Any:
    """An older store with every way an operation on a list stood."""
    made = duckdb.connect()
    keep_rows(made, LIST_WORK, WORK)
    return made


@pytest.fixture
def moving(tmp_path: Path, store: Any) -> Iterator[Moving]:
    """That store into one data root."""
    with into(tmp_path / "one", store) as at:
        yield at


def carried(moving: Moving) -> ListWork:
    """The store taken in, its rows and its events saying the same."""
    moving.folder.mkdir(exist_ok=True)
    family = moved_family()
    family.carry(moving)
    assert all(was == now for was, now in family.proof(moving))
    family.take(moving)
    return ListWork("w")


def test_an_operation_that_ended_stands_as_it_stood(moving: Moving, store: Any) -> None:
    works = carried(moving)
    first = works.newest("us", ("COMPLETED",), left_a_list=True)
    assert first is not None and (first.work_id, first.taken_manifest_id) == ("taken", "id")
    assert (first.listed, first.history_start, works.candidate("taken")["candidates"][0]) == (
        *(2, "2016-08-03"),
        {"symbol": "AAPL"},
    )
    ready, failed = works.companies("taken")
    assert (ready.state, ready.through, ready.calendar_id) == (
        "FEATURE_READY",
        "2026-07-31",
        "XNAS",
    )
    assert (failed.state, failed.failure_code) == ("RAW_FAILED", "data.none")
    [over] = works.waits("taken")
    assert over.ended_us == over.retry_us

    updated, refused = works.companies("kept")
    assert (updated.state, updated.change, updated.told, updated.attempts) == (
        *("UPDATED", CHANGED, None),
        1,
    )
    assert (refused.change, refused.attempts, refused.grant_receipt_hash) == (
        *({"why": "none"}, 3),
        "receipt",
    )
    assert refused.grant_used_us is not None and refused.grant_used_us == refused.updated_us
    so_far = taken(moving, moved_family())
    assert taken(moving, moved_family()) == so_far  # nothing is told a second time


@pytest.mark.parametrize("why", ("it still ran", "no publication took its prices"))
def test_one_that_was_not_over_begins_anew_and_keeps_what_it_had_changed(
    moving: Moving, store: Any, why: str
) -> None:
    ran = why == "it still ran"
    if not ran:
        store.execute(
            "CREATE TABLE market_delta AS SELECT updated_at AS observed_at"
            " FROM current_universe_maintenance WHERE maintenance_id = 'kept'"
        )
    works = carried(moving)
    name = "died" if ran else "kept"
    stopped, earlier, half = works.one(name), works.one("taken"), works.one("half")
    assert stopped is not None and earlier is not None and half is not None
    assert (stopped.lifecycle, half.lifecycle, earlier.lifecycle) == (
        *("BLOCKED", "BLOCKED"),
        "COMPLETED",
    )
    changed, other = works.companies(name)
    assert (changed.state, changed.change, changed.told) == ("PENDING", None, CHANGED)
    assert (other.state, other.change, other.told, other.attempts) == ("PENDING", None, None, 0)
    [waits] = works.companies("half")
    assert (waits.state, waits.through) == ("PENDING", None)
    assert [one.ended_us for one in works.waits("half")] == [None]
    assert works.newest("us", ("RUNNING", "DEFERRED")) is None


def test_a_store_older_than_a_column_or_a_table_moves_with_what_it_has(
    moving: Moving, store: Any
) -> None:
    """Attempts and grants came later than the table: none is invented."""
    for column in (
        *("attempt_count", "retry_grant_receipt_hash", "retry_grant_wait_until"),
        "retry_grant_consumed_at",
    ):
        store.execute(f"ALTER TABLE current_universe_maintenance_listing DROP COLUMN {column}")
    store.execute("DROP TABLE current_universe_hydration_deferred")
    works = carried(moving)
    assert {one.attempts for one in works.companies("kept")} == {0}
    assert {one.grant_receipt_hash for one in works.companies("kept")} == {None}
    assert works.waits("taken") == []


def test_a_whole_lists_changes_move_in_a_reading_sessions_memory(
    moving: Moving, store: Any
) -> None:
    """Five hundred companies with some two kilobytes each, as an index's upkeep leaves: what a
    company says is read once, not once for each of the others."""
    store.execute(
        "INSERT INTO current_universe_maintenance_listing (maintenance_id, listing_id, symbol,"
        " state, change_json, updated_at) SELECT 'kept', 'l' || i, 's' || i, 'UPDATED',"
        " json_object('note', repeat('x', 2000)), now()::TIMESTAMP FROM range(500) r(i)"
    )
    changes = [one.change for one in carried(moving).companies("kept")]
    assert sum(one == {"note": "x" * 2000} for one in changes) == 500
