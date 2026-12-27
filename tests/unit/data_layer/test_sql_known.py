"""What a statement's columns carry, from its parse tree alone (data_layer.sql_known)."""

from __future__ import annotations

from typing import Any

import pytest

from alphalattice.foundation.data_layer.sql_known import Mark, marks

TEST_SOURCE = "src/alphalattice/foundation/data_layer/sql_known.py"
PRICE = {"day": Mark(True, day=True), "close": Mark(True, ("shares_today",)), "gain": Mark(True)}


def _column(name: str, **more: Any) -> dict[str, Any]:
    return {"class": "COLUMN_REF", "column_names": [name], **more}


def _told(*columns: dict[str, Any], modifiers: tuple[dict[str, Any], ...] = ()) -> list[Mark]:
    node = {
        "modifiers": list(modifiers),
        "type": "SELECT_NODE",
        "from_table": {"type": "BASE_TABLE", "table_name": "price"},
        "select_list": list(columns),
    }
    return marks({"statements": [{"node": node}]}, {"price": PRICE}, frozenset({"*"}))


@pytest.mark.proves("data_layer.a_columns_mark_goes_with_all_that_is_made_of_it")
def test_what_misleads_in_a_column_goes_with_all_that_is_made_of_it():
    both = {
        "class": "FUNCTION",
        "function_name": "*",
        "children": [_column("close"), _column("gain")],
    }
    assert _told(both | {"alias": "x"}, _column("gain")) == [
        Mark(True, ("shares_today",)),
        Mark(True),
    ]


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
