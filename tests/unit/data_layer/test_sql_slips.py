"""What a statement the SQL parser cannot read is told to change."""

import pytest

from alphalattice.foundation.data_layer import sql_read, sql_slips

TEST_SOURCE = "src/alphalattice/foundation/data_layer/sql_slips.py"
COLUMNS = {"symbol", "day", "close", "sector"}
WORDS = {"days", "day", "close", "desc", "order", "from", "select", "where", "group", "and", "by"}


@pytest.mark.proves("data_layer.an_unread_statement_is_told_its_place_and_cause")
@pytest.mark.parametrize(
    ("stopped", "said"),
    [
        ("select symbol, count(*) ^days from price", "at days: days is a word of the language"),
        ("select close order ^from price", "at from: order is a word of the language"),
        ("select close, ^desc from price", "of that name stands in double quotes"),
        ("select symbol,\n close ^day from price", "line 2, at day: a comma is missing"),
        ("select max(close) hi ^low from price", "a comma or an operator is missing"),
        ("select day from price where day > '2026-01-01' ^symbol = 'KO'", "AND or OR is missing"),
        ("select close FRM ^price", "FRM reads like FROM"),
        ("^selec 1", "selec reads like SELECT"),
        ("select symbol from price group ^day", "GROUP wants BY"),
        ("select symbol from price ^where", "ends before it is finished"),
        ("select day from price where symbol = ^'KO", "the quote opened at 'KO is never closed"),
        ("select (close ^from price", "a bracket opened before it is not closed"),
        ("select sum(close)^) from price", "closes a bracket that was never opened"),
        ("select '\u00e9', count(*) ^days from price", "at days"),
        ("select symbol from price where close > ^> 3", "at >: it does not read from there"),
    ],
)
def test_an_unread_statement_is_told_its_place_and_cause(stopped: str, said: str) -> None:
    """requirement: the place is the parser's position, in bytes, and the cause what is there."""
    before, after = stopped.split("^")
    told = sql_slips.unread(before + after, len(before.encode()), COLUMNS, WORDS)
    assert said in told, told


@pytest.mark.proves("data_layer.an_unread_statement_is_told_its_place_and_cause")
@pytest.mark.parametrize(
    ("statement", "date"),
    [
        ("select day from price where day > 2026-01-01", "2026-01-01"),
        ("select day from price where day > '2026-01-01'", ""),
        ("select 2026 - 1", ""),
    ],
)
def test_a_date_without_its_quotes_is_found(statement: str, date: str) -> None:
    """A bare date reads as a subtraction, so only the statement's own text shows it."""
    assert sql_slips.bare_date(statement) == date


@pytest.mark.proves("data_layer.a_guessed_name_is_read_where_it_means_one_thing")
def test_another_spelling_is_a_view_only_where_it_means_all_its_rows() -> None:
    """The plural, or a word after it for all of it; not the latest rows, nor another thing. Its
    name changes in the statement and no text of it does."""
    views = ("price", "company", "figure")
    meant = {"prices": "price", "figure_history": "figure", "companies": "company"}
    meant |= dict.fromkeys(("price_latest", "splits", "my_prices"))
    assert {one: sql_slips.spelled(one, views) for one in meant} == meant
    statement = "SELECT 'é', close AS prices FROM \"Prices\" AS h JOIN prices USING (day)"
    places = [(statement.encode().index(b'"Prices"'), "Prices", "price", True)]
    places.append((statement.encode().index(b"prices USING"), "prices", "price", False))
    told = "SELECT 'é', close AS prices FROM price AS h JOIN price AS prices USING (day)"
    assert sql_slips.respelled(statement, places) == told
    assert sql_slips.respelled(statement, [(0, "prices", "price", False)]) == statement


@pytest.mark.proves("data_layer.a_guessed_name_is_read_where_it_means_one_thing")
@pytest.mark.parametrize(
    ("written", "read"),
    [
        ("SELECT value FROM ^figure_history", "SELECT value FROM figure AS figure_history"),
        ("SELECT close AS prices FROM ^prices", "SELECT close AS prices FROM price AS prices"),
        (
            "SELECT prices.day FROM ^prices WHERE 'prices' <> ''",
            "SELECT prices.day FROM price AS prices WHERE 'prices' <> ''",
        ),
    ],
)
def test_a_name_is_changed_at_its_own_place_alone(written: str, read: str) -> None:
    """A label, a qualified column and a text that are written the same stay, and the table keeps
    the name they go by."""
    before, after = written.split("^")
    name = after.split()[0]
    view = sql_slips.spelled(name, ("price", "figure"))
    assert view is not None
    assert sql_slips.respelled(before + after, [(len(before), name, view, False)]) == read


@pytest.mark.proves("data_layer.a_guessed_name_is_read_where_it_means_one_thing")
def test_who_asks_for_the_columns_is_told_them() -> None:
    """However a database is asked for them. A view that is not here is refused as ever, and a
    question for rows is none for columns."""
    for asked in (
        "DESCRIBE figure",
        "PRAGMA table_info('figure')",
        "SELECT * FROM (DESCRIBE figure_history)",
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'figure';",
        "SELECT * FROM columns WHERE view = 'figure'",
    ):
        told = sql_read.columns_listed(asked)
        assert told is not None, asked
        assert [row[:2] for row in told["rows"]] == [
            ["figure", column] for column in sql_read.VIEWS["figure"]["columns"]
        ]
    whole = sql_read.columns_listed("SHOW TABLES")
    assert whole is not None and {"price", "member"} <= {row[0] for row in whole["rows"]}
    for asked in ("DESCRIBE no_such_view", "SELECT day FROM price", "SUMMARIZE price", ""):
        assert sql_read.columns_listed(asked) is None, asked
