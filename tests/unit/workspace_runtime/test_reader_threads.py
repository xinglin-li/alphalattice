"""A connection whose owner installs the digest at every instance's open asks no catalog for it,
and Arrow's pool takes the process's budget once."""

from typing import Any, cast

import pyarrow as pa
import pytest

from alphalattice.control.workspace_runtime import reader_threads
from alphalattice.kernel.identity import identity_blake3, tagged_blake3

TEST_SOURCE = "src/alphalattice/control/workspace_runtime/reader_threads.py"


class _Untouchable:
    """A connection any statement on which fails the test."""

    BLAKE3_SQL_INSTALLED = True

    def execute(self, *_: object) -> None:
        raise AssertionError("the digest's catalog was asked")


@pytest.mark.proves("workspace_runtime.a_workspace_connection_asks_no_catalog_for_the_digest")
def test_a_connection_that_holds_the_digest_runs_no_statement() -> None:
    """Installing the digest on a connection whose owner declares it installed (as the workspace
    database's connections do) runs no statement at all."""
    reader_threads.install_blake3_sql(cast(Any, _Untouchable()))


@pytest.mark.proves("workspace_runtime.arrow_digest_preserves_the_utf8_wire")
@pytest.mark.parametrize(
    "values",
    [
        pa.array(["one", "two"]),
        pa.array(["CAFÉ", "株", "a\u0301"]),
        pa.array(["", ""]),
        pa.array(["outside", None, "", None, "inside"]).slice(1, 4),
        pa.array(["outside", "one", "outside"]).slice(1, 1),
        pa.chunked_array(
            [
                pa.array(["trim", "株", None, "", "ASCII"] * 512, type=pa.large_string()).slice(1),
                pa.array([], type=pa.large_string()),
                pa.array(["last", None, "é"] * 512, type=pa.large_string()),
            ]
        ),
    ],
    ids=["ascii", "utf8", "empty", "null", "one-sliced-row", "large-chunked"],
)
def test_the_arrow_digest_matches_the_scalar_digest(values: pa.Array | pa.ChunkedArray) -> None:
    expected = [
        None if text is None else tagged_blake3(identity_blake3(text.encode("utf-8")))
        for text in values.to_pylist()
    ]
    assert reader_threads._identity_batch(values).equals(pa.array(expected, type=pa.string()))


@pytest.mark.proves("workspace_runtime.arrow_first_grant_takes_the_process_budget")
@pytest.mark.parametrize(
    ("loaded", "ceiling", "share", "width"),
    [(16, None, 16, 16), (2, 2, None, 2), (32, 2, None, 2), (32, None, None, 32), (4, 8, None, 4)],
    ids=[
        "operator-share",
        "startup-ceiling-without-share",
        "loaded-wide-before-the-startup",
        "no-bound-takes-every-core",
        "never-wider-than-loaded",
    ],
)
def test_arrow_takes_the_startup_ceiling_else_the_share_never_wider_than_it_loaded(
    loaded: int, ceiling: int | None, share: int | None, width: int
) -> None:
    """Arrow's width is the startup's ceiling, else the share, else every core, never wider."""
    assert reader_threads.arrow_pool_width(loaded, ceiling, share, 32) == width


class _Statement:
    """A connection whose one statement returns ``table`` as DuckDB's Arrow result would."""

    def __init__(self, table: pa.Table) -> None:
        self.table, self.asked = table, []

    def sql(self, sql: str, params: list[object] | None = None) -> "_Statement":
        self.asked.append((sql, params))
        return self

    def to_arrow_table(self) -> pa.Table:
        return self.table


@pytest.mark.proves("workspace_runtime.sql_row_hashes_match_the_sql_digest")
def test_the_sql_row_hash_owner_hashes_each_wire_in_place_once(monkeypatch) -> None:
    """Each named wire column becomes the SQL function's digests (its own `_identity_batch`),
    null for null, in its place and under its name, one bounded slice at a time across the
    column's chunks; every other column is left as it was."""
    monkeypatch.setattr(reader_threads, "SQL_ROW_HASH_SLICE_ROWS", 2)  # 5 rows: three slices
    wire = pa.chunked_array(
        [pa.array(["a|1", None, "株"], pa.large_string()), pa.array(["", "z"], pa.large_string())]
    )
    table = pa.table(
        {"i": [0, 1, 2, 3, 4], "w": wire, "j": pa.array(['{"k":1}'] * 5), "tail": [9] * 5}
    )
    connection = _Statement(table)
    hashed = reader_threads.sql_row_hashes(
        cast(Any, connection), "SELECT ...", ["p"], hashed=("w", "j")
    )
    assert connection.asked == [("SELECT ...", ["p"])]
    assert hashed.column_names == ["i", "w", "j", "tail"]
    assert hashed.column("w").equals(pa.chunked_array([reader_threads._identity_batch(wire)]))
    assert hashed.column("j").equals(
        pa.chunked_array([reader_threads._identity_batch(table.column("j"))])
    )
    assert hashed.column("w").null_count == 1
    assert [len(chunk) for chunk in hashed.column("w").chunks] == [2, 2, 1]
    assert hashed.select(["i", "tail"]).equals(table.select(["i", "tail"]))
