"""What a table an agent's blocks begin from is told with (data_layer.sql_read)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import sql_read, world_tables

TEST_SOURCE = "src/alphalattice/foundation/data_layer/sql_read.py"


@pytest.fixture
def con(monkeypatch):
    """A session whose statement took a table of two columns, eight bytes long, and parses no
    statement again: its tree came with the table."""

    def taken(_con, *, file, **_):
        file.write_bytes(b"12345678")
        told = {"rows": 9, "columns": {"day": None, "x": None}, "notes": []}
        return told, {"statements": []}

    names = SimpleNamespace(column=lambda _at: SimpleNamespace(to_numpy=lambda **_: ["abs"]))
    monkeypatch.setattr(sql_read, "take_with_tree", taken)
    told = {"SELECT max(day)::VARCHAR FROM price": "2026-12-21"}
    told["SELECT count(*) FROM duckdb_views() WHERE view_name = 'price'"] = "1"
    monkeypatch.setattr(sql_read.storage, "first", lambda asked: (told[asked],))
    return SimpleNamespace(
        sql=lambda _sql: SimpleNamespace(to_arrow_table=lambda: names),
        execute=lambda asked, _args=None: asked,
    )


@pytest.mark.proves("data_layer.a_table_past_its_size_is_refused_with_what_to_cut")
def test_a_table_past_its_size_names_its_rows_and_columns(con, tmp_path):
    asked = {"statement": "SELECT", "file": tmp_path / "rows"}
    assert sql_read.table(con, **asked, at_most=8)["rows"] == 9
    with pytest.raises(DataError, match="9 rows of 2 columns; name fewer columns") as refused:
        sql_read.table(con, **asked, at_most=7)
    assert refused.value.failure.code == "table.too_large"


@pytest.mark.proves("data_layer.a_table_is_told_what_is_known_of_every_column")
def test_a_form_that_does_not_say_its_columns_leaves_every_one_unsaid(con, tmp_path):
    told = sql_read.table(con, statement="SELECT", file=tmp_path / "rows", at_most=8)
    assert told["columns"] == [
        {"name": "day", "known": None, "hides": [], "in_shares": None},
        {"name": "x", "known": None, "hides": [], "in_shares": None},
    ]


@pytest.mark.proves("data_layer.a_table_is_told_what_is_known_of_every_column")
def test_the_register_marks_only_columns_its_views_have():
    """A misspelt one would leave a column known, or its warning unsaid."""
    ours = world_tables.SURFACE["market"] | world_tables.SURFACE["sources"]
    for name, view in ours.items():
        own = view["marks"]
        named = {*own.get("unsaid", ()), *own.get("hides", {}), own.get("day", "symbol")}
        assert named <= set(view["columns"]), name
