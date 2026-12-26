"""What a statement the SQL parser cannot read is told to change."""

import pytest

from alphalattice.foundation.data_layer import sql_slips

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
