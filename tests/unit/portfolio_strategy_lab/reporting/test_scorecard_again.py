"""Tests for a kept scorecard held against the one worked out again."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from alphalattice.investment.portfolio_strategy_lab.reporting.scorecard_again import held_against

pytestmark = pytest.mark.proves("portfolio_strategy_lab.two_scorecards_are_held_against_each_other")
TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/reporting/scorecard_again.py"
KEPT: dict[str, Any] = {
    "file": "a",
    "span": {"first": "2024-01-02", "sessions": 3},
    "daily": {"sessions": ["2024-01-02", "2024-01-03", "2024-01-04"], "strategy": [0.1, 0.2, 0.3]},
    "years": [{"year": 2024, "strategy": 0.6}],
    "before_it": {"yearly": 0.1, "left_out": 1},
    "last_book": {"parts": [{"names": {"one": 0.5}}]},
    "read_from": {"known_us": 1, "code": "c", "definitions": "d"},
}


def again(**changed: Any) -> dict[str, Any]:
    return copy.deepcopy(KEPT) | changed


def test_two_equal_scorecards_differ_in_nothing() -> None:
    """A tuple is what JSON keeps of it."""
    found = held_against(KEPT, again(years=({"year": 2024, "strategy": 0.6},)))
    assert found == ([], [])


@pytest.mark.parametrize(
    ("changed", "said"),
    [
        (
            {"daily": KEPT["daily"] | {"strategy": [0.1, 0.25, 0.35]}},
            {"field": "daily.strategy", "at": "2024-01-03", "kept": 0.2, "again": 0.25}
            | {"places": 2},
        ),
        (
            {"years": [{"year": 2024, "strategy": 0.7}]},
            {"field": "years", "at": "strategy", "kept": 0.6, "again": 0.7, "places": 1},
        ),
        (
            {"last_book": {"parts": [{"names": {"one": 0.5, "two": 0.1}}]}},
            {"field": "last_book.parts", "at": "0.names.two", "kept": None, "again": 0.1}
            | {"places": 1},
        ),
        ({"file": 1}, {"field": "file", "kept": "a", "again": 1, "places": 1}),
    ],
    ids=["two-days", "a-year", "a-name-more", "another-form"],
)
def test_a_fact_that_differs_is_named_where_it_first_does(
    changed: dict[str, Any], said: dict[str, Any]
) -> None:
    """With both values and in how many places; a name that was not in the book is a difference."""
    assert held_against(KEPT, again(**changed)) == ([said], [])


def test_what_is_not_compared_is_named() -> None:
    """A fact a later judge adds, as the names of the files that were left out of a comparison are
    one; one that is gone differs."""
    named = KEPT["before_it"] | {"left_out_files": [{"trial": "t", "name": "Short"}]}
    later = again(days_read={"as_they_stood": 0}, daily=KEPT["daily"] | {"traded_more": [1.0]})
    later["before_it"] = named
    del later["file"]

    differs, not_compared = held_against(KEPT, later)

    assert [one["field"] for one in not_compared] == [
        "daily.traded_more",
        "before_it.left_out_files",
        "days_read",
    ]
    assert differs == [{"field": "file", "kept": "a", "again": None, "places": 1}]
