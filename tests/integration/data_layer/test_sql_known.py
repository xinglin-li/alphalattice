"""Which columns of a statement's answer were known at their row's close (data_layer.sql_known)."""

from __future__ import annotations

import json

import duckdb
import pytest

from alphalattice.foundation.data_layer.sql_known import Mark, marks

TEST_SOURCE = "src/alphalattice/foundation/data_layer/sql_known.py"
PRICE = {
    "symbol": Mark(True),
    "day": Mark(True, day=True),
    "close": Mark(True, ("shares_today",)),
    "volume": Mark(True, ("shares_today",)),
    "sector": Mark(True, ("industry_today",)),
    "total_return": Mark(True),
}
BY_DAY = "OVER (PARTITION BY symbol ORDER BY day"
TWENTY = "ROWS BETWEEN 20 PRECEDING AND"


@pytest.fixture(scope="module")
def read():
    con = duckdb.connect()
    con.execute(
        "CREATE TABLE price (symbol VARCHAR, day DATE, close DOUBLE, volume DOUBLE,"
        " sector VARCHAR, total_return DOUBLE)"
    )
    scalars = frozenset(
        name
        for (name,) in con.execute(
            "SELECT DISTINCT function_name FROM duckdb_functions()"
            " WHERE function_type = 'scalar' AND stability = 'CONSISTENT'"
        ).fetchall()
    )

    def told(statement: str) -> list[Mark]:
        named = [
            one[0] for one in con.execute(statement).description
        ]  # it is a statement DuckDB runs
        (tree,) = con.execute("SELECT json_serialize_sql(?)", [statement]).fetchone()
        found = marks(json.loads(tree), {"price": PRICE}, scalars)
        assert len(found) in {0, len(named)}
        return found

    return told


@pytest.mark.proves("data_layer.a_statement_that_may_look_ahead_is_never_taken_for_known")
@pytest.mark.parametrize(
    ("asked", "known"),
    [
        pytest.param("*", True, id="every-column"),
        pytest.param("* EXCLUDE (volume)", True, id="all-but-one"),
        pytest.param("DISTINCT day, symbol, close", True, id="distinct-in-a-day"),
        pytest.param(
            "day, symbol, close * 2 + 1 AS x, x * 2 AS y, ln(volume) AS z",
            True,
            id="arithmetic-on-a-row",
        ),
        pytest.param(
            "day, symbol, CASE WHEN close > 5 THEN 1 ELSE 0 END AS a, close BETWEEN 1 AND 2 AS b,"
            " close::INT AS c, coalesce(volume, 0) AS d, sector IN ('Energy') AS e,"
            " close IS NULL AS f",
            True,
            id="forms-of-a-row",
        ),
        pytest.param(
            f"day, symbol, avg(close) {BY_DAY} {TWENTY} CURRENT ROW) AS a",
            True,
            id="a-window-to-its-row",
        ),
        pytest.param(
            f"day, symbol, avg(close) {BY_DAY} {TWENTY} 1 PRECEDING) AS a",
            True,
            id="a-window-before-its-row",
        ),
        pytest.param(f"day, symbol, sum(volume) {BY_DAY}) AS a", True, id="a-sum-until-then"),
        pytest.param(f"day, symbol, row_number() {BY_DAY}) AS a", True, id="a-count-of-rows"),
        pytest.param(f"day, symbol, lag(close, 5) {BY_DAY}) AS a", True, id="a-lag"),
        pytest.param(
            "day, symbol, rank() OVER (PARTITION BY day ORDER BY close DESC) AS a,"
            " avg(total_return) OVER (PARTITION BY day, sector) AS b",
            True,
            id="within-a-day",
        ),
        pytest.param(f"day, symbol, lead(close) {BY_DAY}) AS x", False, id="a-lead"),
        pytest.param(
            f"day, symbol, lag(close, -1) {BY_DAY}) AS x", False, id="a-lag-that-looks-ahead"
        ),
        pytest.param(
            "day, symbol, avg(close) OVER (PARTITION BY symbol ORDER BY day DESC) AS x",
            False,
            id="days-turned-round",
        ),
        pytest.param(
            "day, symbol, avg(close) OVER (PARTITION BY symbol) AS x", False, id="all-its-days"
        ),
        pytest.param(
            "day, symbol, avg(close) OVER (PARTITION BY symbol ORDER BY close) AS x",
            False,
            id="ordered-by-price",
        ),
        pytest.param(
            f"day, symbol, avg(close) {BY_DAY} ROWS BETWEEN CURRENT ROW AND 5 FOLLOWING) AS x",
            False,
            id="a-window-past-its-row",
        ),
        pytest.param(
            f"day, symbol, avg(volume) {BY_DAY} ROWS BETWEEN 21 PRECEDING AND 21 FOLLOWING)"
            " < 1e6 AS small",
            False,
            id="small-by-the-days-around-it",
        ),
        pytest.param(
            f"day, symbol, last_value(close) {BY_DAY} ROWS BETWEEN UNBOUNDED PRECEDING"
            " AND UNBOUNDED FOLLOWING) AS x",
            False,
            id="the-last-of-all",
        ),
        pytest.param(f"day, symbol, percent_rank() {BY_DAY}) AS x", False, id="a-share-of-all"),
        pytest.param(f"day, symbol, ntile(5) {BY_DAY}) AS x", False, id="a-group-of-all"),
        pytest.param(
            "day, symbol, (SELECT max(close) FROM price) AS x", False, id="a-query-inside"
        ),
        pytest.param("day, symbol, random() AS x", False, id="a-draw"),
        pytest.param(
            "SELECT CAST(day - INTERVAL 30 DAY AS DATE) AS day, symbol, close FROM price",
            None,
            id="another-day",
        ),
        pytest.param(
            "WITH a AS (SELECT day - 1 AS d, symbol, close FROM price)"
            " SELECT d AS day, close FROM a",
            None,
            id="another-day-inside",
        ),
        pytest.param(
            "SELECT a.day, b.close FROM price a JOIN price b ON b.day = a.day + 1",
            None,
            id="a-join",
        ),
        pytest.param(
            "SELECT day, close FROM price WHERE close > (SELECT avg(close) FROM price)",
            None,
            id="chosen-by-all",
        ),
        pytest.param(
            "SELECT max(day) AS day, symbol, sum(close) FROM price GROUP BY symbol",
            None,
            id="a-group",
        ),
        pytest.param(
            "SELECT day, close FROM price ORDER BY total_return DESC LIMIT 5", None, id="a-limit"
        ),
        pytest.param(
            f"SELECT day, close FROM price QUALIFY lead(close) {BY_DAY}) > close",
            None,
            id="chosen-by-a-lead",
        ),
        pytest.param("SELECT DISTINCT symbol, close FROM price", None, id="distinct-over-days"),
        pytest.param(
            "SELECT DISTINCT ON (symbol) day, symbol, close FROM price", None, id="one-of-a-share"
        ),
        pytest.param(
            f"SELECT DISTINCT day, lead(close) {BY_DAY}) AS x FROM price",
            None,
            id="distinct-by-a-lead",
        ),
        pytest.param("SELECT day, close FROM price USING SAMPLE 10%", None, id="a-sample"),
        pytest.param(
            "SELECT day, close FROM price UNION ALL SELECT day, close FROM price",
            None,
            id="a-union",
        ),
        pytest.param(
            f"SELECT * FROM (SELECT day, close AS x, lead(close) {BY_DAY}) AS x FROM price)",
            None,
            id="two-of-one-name",
        ),
    ],
)
def test_a_column_is_known_only_where_no_later_row_can_reach_it(read, asked, known):
    """A list of columns: the last alone is unsaid where its form may read a later row, here and
    in a statement that reads this one. A whole statement (`known` is None): a later day may have
    chosen or moved its rows, so all of it is unsaid."""
    if known is None:
        assert not any(one.said for one in read(asked))
        return
    told = [one.said for one in read(f"SELECT {asked} FROM price WHERE sector = 'Energy'")]
    assert told == [True] * (len(told) - 1) + [known]
    inside = f"WITH a AS (SELECT {asked} FROM price) SELECT * FROM a ORDER BY day"
    assert [one.said for one in read(inside)] == told
