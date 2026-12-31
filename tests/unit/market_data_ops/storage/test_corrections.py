"""A workspace's corrections are read back from the log as the table held them."""

from __future__ import annotations

import json
from datetime import date, datetime

import pytest

from alphalattice.foundation.market_data_ops.storage.corrections import (
    FACTS,
    NUMBER,
    as_held,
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
