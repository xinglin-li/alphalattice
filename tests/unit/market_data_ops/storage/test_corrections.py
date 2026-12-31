"""A workspace's corrections are read back from the log as the table held them."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pytest

from alphalattice.foundation.market_data_ops.storage.corrections import (
    FACTS,
    NUMBER,
    Told,
    as_held,
    bind,
)

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/storage/corrections.py"


@pytest.mark.proves("market_data_ops.a_correction_is_read_from_the_log_as_its_table_held_it")
@pytest.mark.parametrize("table", FACTS, ids=str)
def test_the_log_gives_each_correction_back_with_its_last_number(table: str) -> None:
    """One made again twice has the later number, one made once has none, and an action that was
    taken back keeps its missing hash."""
    _type, columns = FACTS[table]
    given = dict.fromkeys(columns, "x") | {
        columns[3]: "2026-07-28",
        "next_payload_hash": None,
        "observed_at": "2026-07-28T22:00:00.000001",
    }
    told = [(json.dumps(given | {"revision_id": one}),) for one in ("again", "once")]
    rows = as_held(table, told, [("again", 7), ("again", 9)])
    at = {columns[3]: date(2026, 7, 28), "observed_at": datetime(2026, 7, 28, 22, 0, 0, 1)}
    assert rows.to_pylist() == [
        given | at | {"revision_id": one, NUMBER: number}
        for one, number in (("again", 9), ("once", None))
    ]


@pytest.mark.proves("market_data_ops.a_correction_is_read_from_the_log_as_its_table_held_it")
def test_a_number_told_for_a_correction_the_log_lacks_makes_no_row() -> None:
    """The log is told the correction first; a number alone says nothing of a price."""
    for table, (_type, columns) in FACTS.items():
        told = [(json.dumps(dict.fromkeys(columns, "2026-07-28")),)]
        rows = as_held(table, told, [("unknown", 3), ("2026-07-28", 5)])
        assert rows.select(["revision_id", NUMBER]).to_pylist() == [
            {"revision_id": "2026-07-28", NUMBER: 5}
        ]


@pytest.mark.proves("market_data_ops.a_correction_is_read_from_the_log_as_its_table_held_it")
def test_corrections_come_back_in_the_order_the_log_was_told_them() -> None:
    for table, (_type, columns) in FACTS.items():
        given = dict.fromkeys(columns, "2026-07-28")
        told = [(json.dumps(given | {"revision_id": one}),) for one in ("c", "a", "b")]
        rows = as_held(table, told, [])
        assert rows["revision_id"].to_pylist() == ["c", "a", "b"]


class _Handle:
    """A connection to a marked file: what it is asked to bring before each statement that uses a
    table, and what it runs before the snapshot of that statement begins."""

    def bring_on_use(self, brings: dict[str, Any], *, before: Callable[[], None]) -> None:
        self.brings, self.before = brings, before

    def market_fact(self, name: str, _read: Callable[[], bool]) -> bool:
        assert name == "corrections_marked"
        return True

    def bring(self, table: str, engine: object, stood: object) -> object:
        self.before()
        return self.brings[table](engine, stood)


class _Engine:
    """An engine connection whose statements answer one value; it registers nothing."""

    def __init__(self, answer: object) -> None:
        self.answer, self.ran = answer, 0

    def execute(self, _statement: str) -> _Engine:
        self.ran += 1
        return self

    def complete(self) -> None:
        return None

    def fetchone(self) -> tuple[object]:
        return (self.answer,)


@pytest.mark.proves("market_data_ops.a_correction_is_read_from_the_log_as_its_table_held_it")
def test_each_table_of_corrections_is_brought_to_the_snapshot_that_reads_it() -> None:
    """One table left out would show what the file still holds and lack what it let go."""
    handle = _Handle()
    bind(handle, Path("market-data.duckdb"), lambda _: None)
    assert set(handle.brings) == set(FACTS)


@pytest.mark.proves("market_data_ops.a_correction_is_read_from_the_log_as_its_table_held_it")
def test_a_file_no_publish_owned_keeps_its_own_rows() -> None:
    """It is asked for an owner again at the next read, since the first publish may have come."""
    asked, handle, engine = [], _Handle(), _Engine(None)
    bind(handle, Path("market-data.duckdb"), lambda raw: asked.append(raw))
    assert [handle.bring("bar_revision", engine, None) for _ in range(2)] == [None, None]
    assert asked == [engine] * 2 and engine.ran == 0


@pytest.mark.proves("market_data_ops.a_correction_is_read_from_the_log_as_its_table_held_it")
def test_a_snapshot_marked_as_the_last_one_costs_one_statement() -> None:
    handle, engine, stood = _Handle(), _Engine(7), Told("w1", 7)
    bind(handle, Path("market-data.duckdb"), lambda _: None)
    assert handle.bring("bar_revision", engine, stood) == stood
    assert engine.ran == 1
