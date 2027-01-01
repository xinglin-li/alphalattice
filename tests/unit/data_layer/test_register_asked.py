"""A table asked by names, a list, fields and days, or by one SELECT, and what each refusal says."""

from datetime import date

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer.register_asked import (
    TableAsked,
    TableSelect,
    table_select,
)

TEST_SOURCE = "src/alphalattice/foundation/data_layer/register_asked.py"
pytestmark = pytest.mark.proves("data_layer.a_table_is_asked_by_names_or_by_one_select")
TODAY = {"ko": "KO", "KO": "KO", "FB": "META"}
"""The symbol today of each company asked, as the Host's one resolver gives it."""


def _select(**given: str) -> TableSelect:
    """The SELECT over two companies, two lists and one factor."""
    return table_select(
        TableAsked(**given),
        symbols=lambda names: [TODAY[one] for one in names],
        lists=lambda: ["DJIA", "SP500"],
        factors=lambda: ("mom_252_21",),
    )


@pytest.mark.parametrize(
    ("given", "statement"),
    [
        pytest.param(
            {"names": "ko", "fields": "Close", "last_day": "2026-12-04"},
            "SELECT symbol, day, close FROM price WHERE symbol IN ('KO') AND day <= '2026-12-04'"
            " ORDER BY symbol, day",
            id="one-field-to-a-day",
        ),
        pytest.param(
            {"listed": "S&P 500", "fields": "day, close, name"},
            "SELECT price.symbol, price.day, price.close, company.name FROM price JOIN company ON"
            " company.symbol = price.symbol WHERE price.symbol IN (SELECT symbol FROM member WHERE"
            " list = 'SP500' AND until IS NULL) ORDER BY price.symbol, day",
            id="a-list-with-its-names",
        ),
        pytest.param(
            {"names": "KO", "fields": "name, sector"},
            "SELECT symbol, name, sector FROM company WHERE symbol IN ('KO') ORDER BY symbol",
            id="companies-alone",
        ),
        pytest.param(
            {"names": "KO"},
            "SELECT symbol, day, open, high, low, close, volume, dividend, total_return,"
            " close_as_traded, currency, quote_scale, price_basis FROM price"
            " WHERE symbol IN ('KO') ORDER BY symbol, day",
            id="no-field-named",
        ),
        pytest.param({"statement": "SELECT 1 AS n"}, "SELECT 1 AS n", id="one-select-as-sent"),
    ],
)
def test_a_table_is_the_select_it_shows(given, statement) -> None:
    assert _select(**given).statement == statement


def test_the_export_keeps_the_symbol_selection_for_its_snapshot() -> None:
    """The lookup keeps a former symbol as today's and reads a list with the export."""
    asked = _select(names="KO, FB", first_day="2026-12-01", last_day="2026-12-04")
    assert asked.requested == "SELECT unnest(['KO', 'META']) AS symbol"
    assert asked.price_days == (date(2026, 12, 1), date(2026, 12, 4))
    listed = _select(listed="SP500", first_day="2026-12-01")
    assert listed.requested == "SELECT symbol FROM member WHERE list = 'SP500' AND until IS NULL"
    assert listed.price_days == (date(2026, 12, 1), date.max)


@pytest.mark.parametrize(
    ("given", "code", "words"),
    [
        pytest.param({}, "asked_two_ways", "give one SELECT alone", id="nothing-asked"),
        pytest.param({"names": " , "}, "asked_two_ways", "give one SELECT", id="no-name"),
        pytest.param(
            {"statement": "SELECT 1", "fields": "close"},
            "asked_two_ways",
            "give one SELECT alone",
            id="a-select-and-fields",
        ),
        pytest.param({"listed": "SP50"}, "list_unknown", "nearest is SP500", id="a-list"),
        pytest.param(
            {"listed": "russell"}, "list_unknown", "there are DJIA, SP500", id="no-like-list"
        ),
        pytest.param({"names": "KO", "fields": "clsoe"}, "field_unknown", "is close", id="field"),
        pytest.param(
            {"names": "KO", "fields": "adj_close"},
            "field_unknown",
            "is close",
            id="a-field-by-another-name-is-not-guessed",
        ),
        pytest.param(
            {"names": "KO", "fields": "mom_252_21"},
            "field_is_a_factor",
            "strategy days",
            id="a-factor",
        ),
        pytest.param(
            {"names": "KO", "first_day": "2026-12-05", "last_day": "2026-12-01"},
            "day_invalid",
            "comes after the last",
            id="days-in-the-wrong-order",
        ),
        pytest.param(
            {"names": "KO", "first_day": "2026-02-30"}, "day_invalid", "no date", id="no-day"
        ),
    ],
)
def test_a_refused_table_says_what_to_change(given, code, words) -> None:
    with pytest.raises(DataError) as refused:
        _select(**given)
    assert refused.value.failure.code == f"data_take.{code}" and words in str(refused.value)
