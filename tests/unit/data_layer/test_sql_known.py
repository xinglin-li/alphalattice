"""What a statement's columns carry, from its parse tree alone (data_layer.sql_known)."""

from __future__ import annotations

from fractions import Fraction
from typing import Any

import pytest

from alphalattice.foundation.data_layer.sql_known import Mark, marks

TEST_SOURCE = "src/alphalattice/foundation/data_layer/sql_known.py"
OWN = frozenset({"symbol"})
PRICE = {
    "day": Mark(True, day=True, power=Fraction(0)),
    "symbol": Mark(True, power=Fraction(0), key="symbol"),
    "close": Mark(True, ("shares_today",), power=Fraction(1), within=OWN),
    "gain": Mark(True, power=Fraction(0)),
}


def _column(name: str, **more: Any) -> dict[str, Any]:
    return {"class": "COLUMN_REF", "column_names": [name], **more}


def _told(*columns: dict[str, Any], modifiers: tuple[dict[str, Any], ...] = ()) -> list[Mark]:
    node = {
        "modifiers": list(modifiers),
        "type": "SELECT_NODE",
        "from_table": {"type": "BASE_TABLE", "table_name": "price"},
        "select_list": list(columns),
    }
    return marks(
        {"statements": [{"node": node}]}, {"price": PRICE}, frozenset({"*", "/", "-", "ln"})
    )


@pytest.mark.proves("data_layer.a_columns_mark_goes_with_all_that_is_made_of_it")
def test_what_misleads_in_a_column_goes_with_all_that_is_made_of_it():
    both = {
        "class": "FUNCTION",
        "function_name": "*",
        "children": [_column("close"), _column("gain")],
    }
    told = _told(both | {"alias": "x"}, _column("gain"))
    assert [(one.said, one.hides) for one in told] == [(True, ("shares_today",)), (True, ())]


@pytest.mark.proves("data_layer.a_columns_mark_goes_with_all_that_is_made_of_it")
def test_a_form_never_seen_is_unsaid_and_keeps_what_misleads():
    """A function off the list, an expression of no known class, a column of no view."""
    unseen = {"class": "FUNCTION", "function_name": "tomorrow", "children": [_column("close")]}
    odd = {"class": "SOMETHING_NEW", "child": _column("gain")}
    assert _told(unseen, odd, _column("elsewhere")) == [
        Mark(False, ("shares_today",)),
        Mark(False),
        Mark(False),
    ]


@pytest.mark.proves("data_layer.a_columns_mark_goes_with_all_that_is_made_of_it")
def test_a_distinct_over_known_columns_keeps_its_day_and_any_other_does_not():
    """It drops a row for the same one of its day; over some columns, over none of a day or over
    one that may read ahead, another day has its say."""
    every = {"type": "DISTINCT_MODIFIER", "distinct_on_targets": []}
    some = every | {"distinct_on_targets": [_column("gain")]}
    asked = (_column("day"), _column("gain"))
    assert [one.said for one in _told(*asked, modifiers=(every,))] == [True, True]
    assert [one.said for one in _told(*asked, modifiers=(some,))] == [False, False]
    assert [one.said for one in _told(_column("gain"), modifiers=(every,))] == [False]
    ahead = (*asked, _column("elsewhere"))
    assert [one.said for one in _told(*ahead, modifiers=(every,))] == [False] * 3


def _of_two(name: str, *of: dict[str, Any], **more: Any) -> dict[str, Any]:
    return {"class": "FUNCTION", "function_name": name, "children": [*of], **more}


@pytest.mark.proves("data_layer.a_later_splits_power_goes_with_what_is_made_of_a_price")
def test_a_values_power_of_a_later_split_follows_its_form():
    """A window over one name's rows keeps it, one over several names has none."""
    window: dict[str, Any] = {
        "class": "WINDOW",
        "function_name": "avg",
        "children": [_column("close")],
    }
    window["orders"] = [{"type": "ORDER_DEFAULT", "expression": _column("day")}]
    window |= {"type": "WINDOW_AGGREGATE", "end": "CURRENT_ROW_RANGE"}
    own = window | {"partitions": [_column("symbol")]}
    one = {"class": "CONSTANT", "literal": {"kind": "INTEGER", "text": "1"}}
    told = _told(
        *(_of_two(name, _column("close"), own) for name in "/*-"),
        *(_of_two(name, _column("close"), one) for name in ("/", "-", "ln")),
        window,
    )
    assert [mark.power for mark in told] == [0, 2, 1, 1, None, None, None]


@pytest.mark.proves("data_layer.a_later_splits_power_goes_with_what_is_made_of_a_price")
@pytest.mark.parametrize(("by", "stands"), [("close", None), ("gain", 0)])
def test_rows_put_in_order_by_what_a_later_split_changes_leave_nothing_sure(by, stands):
    order = {"type": "ORDER_MODIFIER", "orders": [{"expression": _column(by)}]}
    told = _told(_column("day"), _column("gain"), modifiers=(order,))
    assert [mark.power for mark in told] == [stands, stands]
