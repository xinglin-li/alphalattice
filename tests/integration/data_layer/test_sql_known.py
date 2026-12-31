"""Which columns of a statement's answer were known at their row's close (data_layer.sql_known)."""

from __future__ import annotations

import json
from typing import Any

import duckdb
import pytest

from alphalattice.foundation.data_layer import sql_read
from alphalattice.foundation.data_layer.sql_known import marks
from alphalattice.foundation.data_layer.world_tables import MARKS

TEST_SOURCE = "src/alphalattice/foundation/data_layer/sql_known.py"
BY_DAY = "OVER (PARTITION BY symbol ORDER BY day"
OWN = f"{BY_DAY})"
KINDS = dict.fromkeys(("symbol", "sector", "figure", "market", "source"), "VARCHAR") | {
    "day": "DATE",
    "known_day": "DATE",
}
TWENTY = "ROWS BETWEEN 20 PRECEDING AND"


@pytest.fixture(scope="module")
def read():
    con = duckdb.connect()
    for view in ("price", "figure", "source_price"):
        kinds = ", ".join(f"{one} {KINDS.get(one, 'DOUBLE')}" for one in MARKS[view])
        con.execute(f"CREATE TABLE {view} ({kinds})")
    scalars = frozenset(
        name
        for (name,) in con.execute(
            "SELECT DISTINCT function_name FROM duckdb_functions()"
            " WHERE function_type = 'scalar' AND stability = 'CONSISTENT'"
        ).fetchall()
    )

    def told(statement: str) -> list[Any]:
        named = [
            one[0] for one in con.execute(statement).description
        ]  # it is a statement DuckDB runs
        (tree,) = con.execute("SELECT json_serialize_sql(?)", [statement]).fetchone()
        found = marks(json.loads(tree), MARKS, scalars)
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


STANDS = {
    # What no later split changes, alone or worked out of what one changes.
    "SELECT day, symbol, total_return AS x FROM price": 0,
    "SELECT day, symbol, close_as_traded AS x FROM price": 0,
    "SELECT day, symbol, close * volume AS x FROM price": 0,
    f"SELECT day, symbol, close / lag(close, 21) {OWN} - 1 AS x FROM price": 0,
    f"SELECT day, symbol, ln(close / lag(close) {OWN}) AS x FROM price": 0,
    f"SELECT day, symbol, close / max(close) {OWN} AS x FROM price": 0,
    f"SELECT day, symbol, sum(dividend) {OWN} / close AS x FROM price": 0,
    f"SELECT day, symbol, volume / avg(volume) {OWN} AS x FROM price": 0,
    f"SELECT day, symbol, corr(close, volume) {OWN} AS x FROM price": 0,
    f"SELECT day, symbol, stddev(close) {OWN} / avg(close) {OWN} AS x FROM price": 0,
    f"SELECT day, symbol, close > avg(close) {OWN} AS x FROM price": 0,
    f"SELECT day, symbol, CASE WHEN close > lag(close) {OWN} THEN 1 ELSE 0 END AS x FROM price": 0,
    f"SELECT day, symbol, close / lag(close, 5, 0) {OWN} AS x FROM price": 0,
    f"SELECT day, symbol, greatest(close - lag(close) {OWN}, 0) / close AS x FROM price": 0,
    "SELECT day, symbol, close / lag(close) OVER (ORDER BY day) AS x FROM price"
    " WHERE symbol = 'KO'": 0,
    f"WITH a AS (SELECT day, symbol, close, lag(close, 5) {OWN} AS was FROM price)"
    " SELECT day, symbol, close / was AS x FROM a WHERE was > 0 ORDER BY day": 0,
    "SELECT day, symbol, rank() OVER (PARTITION BY day ORDER BY total_return) AS x FROM price": 0,
    "SELECT known_day AS day, symbol, value AS x FROM figure WHERE figure = 'net_income'": 0,
    "SELECT day, symbol, total_return AS x FROM price WHERE close > 0": 0,
    f"SELECT day, symbol, total_return AS x FROM price QUALIFY close > lag(close) {OWN}": 0,
    # Names given anew, which are read in the order they are declared.
    "WITH a(d, s, c) AS (SELECT day, symbol, close FROM price) SELECT d::DATE AS day,"
    " s::TEXT AS symbol, c / lag(c) OVER (PARTITION BY s ORDER BY d) AS x FROM a": 0,
    "SELECT p.d AS day, p.s AS symbol, P.x FROM (SELECT day, symbol, close AS x, total_return"
    " FROM price) AS p(d, s, y, X)": 0,
    # What a later split changes, by how much.
    "WITH f(day, symbol, x, y) AS (SELECT day, symbol, close AS y, total_return AS x FROM price)"
    " SELECT day, symbol, x FROM f": 1,
    "SELECT day, symbol, x FROM (SELECT day, symbol, close AS y, total_return AS x FROM price)"
    " AS f(day, symbol, x, y)": 1,
    "SELECT day, symbol, close AS x FROM price": 1,
    "SELECT day, symbol, -volume AS x FROM price": -1,
    "SELECT day, symbol, close * close AS x FROM price": 2,
    "SELECT day, symbol, sqrt(close) AS x FROM price": 0.5,
    f"SELECT day, symbol, avg(close) {OWN} AS x FROM price": 1,
    f"SELECT day, symbol, close - lag(close) {OWN} AS x FROM price": 1,
    "SELECT day, symbol, close / close_as_traded AS x FROM price": 1,
    f"SELECT day, symbol, sum(close * volume) {OWN} / sum(volume) {OWN} AS x FROM price": 1,
    "SELECT known_day AS day, symbol, value AS x FROM figure"
    " WHERE figure = 'earnings_per_share'": 1,
    "SELECT known_day AS day, symbol, value AS x FROM figure"
    " WHERE 'shares_outstanding' = figure": -1,
    # What shows no answer: a level beside a number, names beside each other, a form not read.
    "SELECT day, symbol, close > 20 AS x FROM price": None,
    "SELECT day, symbol, close + 1 AS x FROM price": None,
    "SELECT day, symbol, close + volume AS x FROM price": None,
    "SELECT day, symbol, ln(close) AS x FROM price": None,
    "SELECT day, symbol, round(close) AS x FROM price": None,
    "SELECT day, symbol, close::INT AS x FROM price": None,
    "SELECT day, symbol, close IN (1, 2) AS x FROM price": None,
    "SELECT day, symbol, greatest(close, 1) AS x FROM price": None,
    f"SELECT day, symbol, close / lag(close, 5, 1) {OWN} AS x FROM price": None,
    f"SELECT day, symbol, close / nullif(lag(close) {OWN}, 0) AS x FROM price": None,
    "SELECT day, symbol, CASE WHEN close > 20 THEN 1 ELSE -1 END AS x FROM price": None,
    "SELECT day, symbol, CASE WHEN total_return > 0 THEN close ELSE 1 END AS x FROM price": None,
    "SELECT day, symbol, rank() OVER (PARTITION BY day ORDER BY close) AS x FROM price": None,
    "SELECT day, symbol, close / avg(close) OVER (PARTITION BY day) AS x FROM price": None,
    "SELECT day, symbol, close / lag(close) OVER (ORDER BY day) AS x FROM price": None,
    # two names ranked by price, every other 0: a trial of other splits could miss it
    "SELECT day, symbol, CASE WHEN symbol IN ('A', 'B') THEN rank() OVER (PARTITION BY day,"
    " symbol IN ('A', 'B') ORDER BY close) ELSE 0 END AS x FROM price": None,
    f"SELECT day, symbol, avg(total_return) FILTER (WHERE close > 20) {OWN} AS x FROM price": None,
    f"SELECT day, symbol, nth_value(close, close::INT) {OWN} AS x FROM price": None,
    f"SELECT day, symbol, avg(total_return) {BY_DAY} ROWS close::INT PRECEDING) AS x"
    " FROM price": None,
    "SELECT known_day AS day, symbol, value AS x FROM figure": None,
    "SELECT known_day AS day, symbol, close / lag(close) OVER (PARTITION BY symbol"
    " ORDER BY known_day) AS x FROM source_price": None,
    # Names made one, or a value rounded, by a cast; and a name that is another value's.
    "SELECT day, symbol, total_return + CASE WHEN close::FLOAT = close THEN 1 ELSE 0 END AS x"
    " FROM price": None,
    "SELECT day, symbol, total_return + CASE WHEN CAST(close AS REAL) = close THEN 1 ELSE 0 END"
    " AS x FROM price": None,
    **{
        f"SELECT day, symbol, close / max(close) OVER (PARTITION BY {one} ORDER BY day) AS x"
        " FROM price": None
        for one in (
            "TRY_CAST(symbol AS BIGINT)",
            "upper(symbol)",
            "left(symbol, 1)",
            "symbol COLLATE NOCASE",
            "[symbol]",
            "sector",
            "TRY_CAST(symbol AS BIGINT), day",
        )
    },
    "SELECT day, symbol, close / max(close) OVER (PARTITION BY k ORDER BY day) AS x"
    " FROM (SELECT *, TRY_CAST(symbol AS BIGINT) AS k FROM price)": None,
    "SELECT day, symbol, s.total_return AS x FROM (SELECT day, symbol, total_return,"
    " {'total_return': close} AS s FROM price)": None,
    "SELECT day, symbol, [close, total_return][1] AS x FROM price": None,
    "WITH a AS (SELECT known_day AS day, symbol, figure, value::INT AS v FROM figure)"
    f" SELECT day, symbol, v / lag(v) {OWN} AS x FROM a WHERE figure = 'earnings_per_share'": None,
    # Rows that such a value chose or ordered: no column of the answer is judged.
    "SELECT day, symbol, total_return AS x FROM price WHERE close > 20": "ROWS",
    "SELECT day, symbol, total_return AS x FROM price WHERE sector = 'Energy' AND volume > 1e6": (
        "ROWS"
    ),
    "WITH daily AS (SELECT symbol, day, total_return, close AS level FROM price)"
    " SELECT symbol, day, total_return AS x FROM daily WHERE level > 20": "ROWS",
    "SELECT symbol, day, x FROM (SELECT symbol, day, total_return AS x FROM price"
    " WHERE close > 20)": "ROWS",
    "SELECT day, symbol, total_return AS x FROM price QUALIFY rank() OVER (PARTITION BY day"
    " ORDER BY close) < 9": "ROWS",
    "SELECT day, symbol, total_return AS x FROM price ORDER BY close": "ROWS",
    "SELECT close, day, symbol, total_return AS x FROM price ORDER BY 1": "ROWS",
    "SELECT day, symbol, close AS total_return, close * volume AS x FROM price"
    " ORDER BY total_return": "ROWS",
    "SELECT day, symbol, close AS total_return, close * volume AS x FROM price"
    " ORDER BY total_return + 0": "ROWS",
    "SELECT DISTINCT day, symbol, close AS x FROM price": "ROWS",
    # Forms this reader does not follow.
    "SELECT day, symbol, total_return AS x FROM (SELECT * FROM price) TABLESAMPLE 40%": "ROWS",
    "SELECT day, symbol, total_return AS x FROM main.price": "ROWS",
    "SELECT * FROM (SELECT day, symbol, COLUMNS('^close$'), total_return FROM price)"
    " AS f(day, symbol, y, x)": "ROWS",
    "SELECT day, symbol, x FROM (SELECT * RENAME (close AS x) FROM price)": "ROWS",
    "SELECT day, symbol, max(COLUMNS(['total_return'])) OVER () AS x FROM price": None,
    "SELECT * EXCLUDE (sector) REPLACE (close * 1 AS close) FROM price": "ROWS",
    "SELECT a.day, a.symbol, a.total_return AS x FROM price a JOIN price b USING (symbol, day)": (
        "ROWS"
    ),
}
"""Every form known here, with the power of a later split its last column stands in; None where
the form shows none, and ROWS where one may have had a say in which rows there are."""


SPLITS = ((4.0, 0.125, 2.0, 32.0, 0.5), (1.5, 7.0, 3.0, 0.7, 1 / 3))
"""Later splits of the five names: those a float holds exactly, and 3 for 2 and 7 for 1, which it
rounds."""


def _of_five_names(con, by: tuple[float, ...]) -> None:
    """Forty days of five names, each name's prices in shares split `by` times since."""
    split = f"[{', '.join(map(str, by))}][n]"
    con.execute(
        "CREATE OR REPLACE TABLE world AS SELECT DATE '2024-01-01' + d::INT AS day, n,"
        " 'K' || n AS symbol, hash(n * 1000 + d) % 1000 / 1000 AS u, 10 * n + 9 * u AS paid"
        " FROM range(1, 6) a(n), range(40) b(d)"
    )
    con.execute(
        f"CREATE OR REPLACE VIEW price AS SELECT day, CASE n WHEN 5 THEN 'KO' ELSE symbol END AS"
        f" symbol, if(n < 3, 'Energy', 'Utilities') AS sector, paid / {split} AS close,"
        f" 1e6 * (1 + u) * {split} AS volume, u / {split} AS dividend, u - 0.5 AS total_return,"
        " paid AS close_as_traded FROM world"
    )
    con.execute(
        "CREATE OR REPLACE VIEW figure AS SELECT day AS known_day, symbol, figure, u * CASE figure"
        f" WHEN 'earnings_per_share' THEN 1 / {split} WHEN 'shares_outstanding' THEN {split}"
        " ELSE 1 END AS value FROM world, unnest(['net_income', 'earnings_per_share',"
        " 'shares_outstanding']) f(figure)"
    )
    con.execute(
        "CREATE OR REPLACE VIEW source_price AS SELECT *, day AS known_day, 'US' AS market,"
        " 'one' AS source FROM price"
    )


@pytest.mark.proves("data_layer.a_value_a_later_split_changes_is_told_apart_by_its_form")
def test_the_power_of_a_later_split_is_read_from_the_form_or_not_at_all(
    read, tmp_path, monkeypatch
):
    """What is said of every form, and of a statement that reads it through another name. Then each
    said to have a power is asked again of names split by different numbers since: its values are
    what they were, times each name's split to that power, and its rows the same."""
    through = "WITH b AS (SELECT day, symbol, x AS y FROM ({}) t) SELECT * FROM b"
    for statement, stands in STANDS.items():
        found = read(statement)
        rows = [one.power for one in found if one.day or one.key == "symbol"] == [0, 0]
        assert (found[-1].power if rows else "ROWS") == stands, statement
        if stands == 0:
            assert read(through.format(statement))[-1].power == 0, statement
    con, answers = duckdb.connect(), []
    for by in ((1.0,) * 5, *SPLITS):
        _of_five_names(con, by)
        answers.append({one: con.execute(one).fetchall() for one in STANDS})
    for splits, split in zip(SPLITS, answers[1:], strict=True):
        of = {f"K{n}": by for n, by in enumerate(splits, 1)} | {"KO": splits[4]}
        for statement, power in STANDS.items():
            if type(power) not in {int, float}:
                continue
            was, now = ({row[:2]: row[2] for row in one[statement]} for one in (answers[0], split))
            assert was.keys() == now.keys() and was, statement
            for (day, name), value in was.items():
                told = now[day, name]
                if value is None or told is None:
                    assert value is told, (statement, day)
                    continue
                moved = value * of[name] ** -power
                assert told == pytest.approx(moved, rel=1e-9, nan_ok=True), (statement, day)
    _a_floor_on_a_price_is_offered_on_the_price_traded_that_day(read, tmp_path, monkeypatch)


FLOORS = {
    "SELECT day, symbol, total_return AS x FROM price WHERE close > 5": (
        "SELECT day, symbol, total_return AS x FROM price WHERE close_as_traded > 5"
    ),
    f'SELECT day, symbol, close / lag(close, 21) {OWN} AS "\u52a8\u91cf" FROM price p'
    " WHERE sector = 'Energy' AND 5 <= p.\"close\" AND close BETWEEN 5 AND 900": (
        f'SELECT day, symbol, close / lag(close, 21) {OWN} AS "\u52a8\u91cf" FROM price p'
        " WHERE sector = 'Energy' AND 5 <= p.close_as_traded AND close_as_traded BETWEEN 5 AND 900"
    ),
    "WITH a AS (SELECT * FROM price WHERE close > 5)"
    " SELECT day, symbol, total_return AS x FROM a": (
        "WITH a AS (SELECT * FROM price WHERE close_as_traded > 5)"
        " SELECT day, symbol, total_return AS x FROM a"
    ),
    # Nothing in one place mends these, or nothing in them wants mending.
    "SELECT day, symbol, total_return AS x FROM price WHERE volume > 1e6": None,
    "SELECT day, symbol, total_return AS x FROM price WHERE close > 5 AND volume > 1e6": None,
    "SELECT day, symbol, total_return AS x FROM price WHERE close > 5 ORDER BY close": None,
    "WITH a AS (SELECT day, symbol, close FROM price) SELECT * FROM a WHERE close > 5": None,
    "SELECT day, symbol, total_return AS x FROM price WHERE close * volume > 1e6": None,
    f"SELECT day, symbol, close AS x FROM price QUALIFY close > lag(close) {OWN}": None,
}


def _a_floor_on_a_price_is_offered_on_the_price_traded_that_day(read, tmp_path, monkeypatch):
    """The statement as typed with that one place changed, where it alone leaves no later split a
    say in the rows. A floor on dollar volume has none to begin with."""
    con = duckdb.connect()
    _of_five_names(con, SPLITS[1])
    taken = {"rows": 1, "notes": []}

    def take(con, *, statement, file, **_):
        file.write_bytes(b"")
        named = dict.fromkeys(one[0] for one in con.execute(statement).description)
        return taken | {"columns": named}, sql_read._tree(con, statement)

    monkeypatch.setattr(sql_read, "take_with_tree", take)
    monkeypatch.setattr(sql_read, "MARKS", MARKS)
    for statement, floor in FLOORS.items():
        told = sql_read.table(con, statement=statement, file=tmp_path / "rows", at_most=9)
        assert told["by_the_price_traded"] == floor, statement
        if floor is not None:
            assert con.execute(floor).fetchall(), floor
    dollars = read("SELECT day, symbol, total_return AS x FROM price WHERE close * volume > 1e6")
    assert [one.power for one in dollars] == [0, 0, 0]
