"""An older store's changes of a stock list, read as they stood once they are events."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import duckdb
import pytest

from alphalattice.control.data_platform.maintenance.list_changes_move import moved_family
from alphalattice.foundation.data_layer.store_move import Moving
from alphalattice.foundation.market_data_ops.storage.list_changes import ListChanges
from tests._support.old_stores import CHANGES, LIST_CHANGES, into, keep_rows, taken

TEST_SOURCE = "src/alphalattice/control/data_platform/maintenance/list_changes_move.py"
pytestmark = pytest.mark.proves("data_platform.an_older_stores_changes_stand_as_they_stood")


@pytest.fixture(
    params=[True, False], ids=["the-last-release", "one-before-two-columns-and-a-table"]
)
def whole(request: pytest.FixtureRequest) -> bool:
    """Whether the store has all that the last release before the move kept."""
    return bool(request.param)


@pytest.fixture
def store(whole: bool) -> Any:
    """An older store with every way a change of a list stood."""
    made = duckdb.connect()
    keep_rows(made, LIST_CHANGES, CHANGES)
    if not whole:
        for column in ("renamed_json", "approved_by_json"):
            made.execute(f"ALTER TABLE manifest_transition DROP COLUMN {column}")
        made.execute("DROP TABLE universe_waiting_list")
    return made


@pytest.fixture
def moving(tmp_path: Path, store: Any) -> Iterator[Moving]:
    """That store into one data root."""
    with into(tmp_path / "one", store) as at:
        yield at


def carried(moving: Moving) -> ListChanges:
    """The store taken in, its rows and its events saying the same."""
    moving.folder.mkdir(exist_ok=True)
    family = moved_family()
    family.carry(moving)
    assert all(was == now for was, now in family.proof(moving))
    family.take(moving)
    return ListChanges("w")


def test_each_change_stands_as_it_stood_and_the_log_goes_on_from_there(
    moving: Moving, whole: bool
) -> None:
    """Taken in again it tells nothing twice, and takes nothing back that the log went on to."""
    changes = carried(moving)
    found = {name: changes.one(name) for name in ("first", "renames", "begun", "asked")}
    assert {name: one and one.lifecycle for name, one in found.items()} == {
        "first": "ACTIVATED",
        "renames": "SOURCE_CHANGED_ACTIVE_SET_UNCHANGED",
        "begun": "ONBOARDING_IN_PROGRESS",
        "asked": "PROPOSED",
    }
    begun = found["begun"]
    assert begun is not None and (begun.joins, begun.leaves, begun.next_revision) == (1, 1, None)
    assert [one.change_id for one in changes.in_force("us")] == ["renames", "first"]
    said = changes.said("renames")
    named = ((("FB", "META"),), {"by": "the person"}) if whole else ((), None)
    assert (said.renamed, said.approved_by) == named
    assert changes.said("first").approved_by is None  # an earlier release did not record who
    assert [one.observation_hash for one in changes.readings("us", 9)] == ["o2", "o1"]
    waiting = changes.waiting("us")
    kept = None if waiting is None else (waiting.read_on, waiting.settled)
    assert kept == ((("2026-07-31",), True) if whole else None)

    rebuilds = changes._read(
        "SELECT change_id, lifecycle, failure_code, marker_hash FROM foundation_rebuild"
        " WHERE workspace_id = ?1 ORDER BY created_us, change_id"
    )
    assert [tuple(row) for row in rebuilds] == [
        ("first", "FULFILLED", None, "blake3:mark"),
        ("second", "REQUIRED", None, None),
        ("third", "RUNNING", None, None),
        ("fourth", "BLOCKED", "data.none", None),
    ]
    so_far = taken(moving, moved_family())
    changes.keep_waiting("us", None, at_us=2**60)
    changes.approve("asked", None, at_us=2**60)
    assert taken(moving, moved_family()) == so_far + (2 if whole else 1)
    asked = changes.one("asked")
    assert asked is not None and asked.lifecycle == "ONBOARDING_IN_PROGRESS"
    assert changes.waiting("us") is None
