"""Who is on the list a file names on each day, from the workspace's own list of the day."""

from __future__ import annotations

from datetime import date, timedelta

import pyarrow as pa
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.feature_engine.runtime.file_lists import (
    TRADED_OVER,
    by_index,
    by_industry,
    by_largest,
    by_names,
)
from alphalattice.foundation.market_data_ops.storage.world_companies import IndexDays, Unlisted

TEST_SOURCE = "src/alphalattice/foundation/feature_engine/runtime/file_lists.py"

FIRST, SECOND, THIRD = (date(2026, 3, day) for day in (2, 3, 4))
OWN = {FIRST: ("a", "b", "c"), SECOND: ("a", "b", "c"), THIRD: ("a", "c")}


@pytest.mark.proves("feature_engine.a_named_list_holds_who_was_known_on_the_day")
def test_an_industry_is_who_was_in_it_on_the_day_and_on_the_list() -> None:
    """One name joins it on the second day; another leaves the list on the third."""
    early = {"a": "Real Estate", "b": "Real Estate", "c": "Energy"}
    late = early | {"c": "Real Estate"}

    named = by_industry(OWN, {FIRST: early, SECOND: late, THIRD: late}, "Real Estate")

    assert dict(named.members) == {FIRST: ("a", "b"), SECOND: ("a", "b", "c"), THIRD: ("a", "c")}
    assert named.absent == {} and named.union == {"a", "b", "c"}


@pytest.mark.proves("feature_engine.a_named_list_holds_who_was_known_on_the_day")
def test_an_industry_the_store_has_not_is_refused_with_those_it_has() -> None:
    """It is asked for letter for letter, and the refusal says what can be written."""
    held = {key: {"a": "Energy", "b": "Utilities"} for key in OWN}

    with pytest.raises(DataError, match="it holds Energy, Utilities") as refused:
        by_industry(OWN, held, "energy")

    assert refused.value.failure.code == "strategy_judge.list_not_held"


@pytest.mark.proves("feature_engine.a_named_list_holds_who_was_known_on_the_day")
def test_names_by_hand_are_the_same_every_day_and_one_with_no_listing_is_counted() -> None:
    """One the workspace never held is missing on every day, one it learned of later until then.
    A name that left the workspace's own list stays, since the hand chose it."""
    held = {"A": "a", "B": "b", "NEW": "n"}
    there = {FIRST: {"a", "b"}, SECOND: {"a", "b", "n"}, THIRD: {"a", "b", "n"}}

    named = by_names(OWN, held, ("A", "B", "GONE", "NEW"), there)

    assert dict(named.members) == {
        FIRST: ("a", "b"),
        SECOND: ("a", "b", "n"),
        THIRD: ("a", "b", "n"),
    }
    assert named.absent == {"GONE": 3, "NEW": 1}


@pytest.mark.proves("feature_engine.a_named_list_holds_who_was_known_on_the_day")
@pytest.mark.parametrize(
    ("roster", "missing"),
    [
        pytest.param(Unlisted(("NEW",), SECOND, 5), 2, id="from-the-day-of-the-list"),
        pytest.param(Unlisted(("NEW",), FIRST, 5), 3, id="stand-in-days-of-the-same-list"),
        pytest.param(Unlisted(("NEW",), SECOND, 8), 1, id="not-where-the-list-was-read-later"),
        pytest.param(Unlisted((), SECOND, 5), 0, id="all-are-listed"),
        pytest.param(None, 0, id="no-list-here"),
    ],
)
def test_a_company_without_a_listing_is_missed_from_the_list_that_names_it(
    roster: Unlisted | None, missing: int
) -> None:
    """The first day stands on the members of its own list, the second was lived through at an
    earlier moment than the third. Two listings that left under one symbol stay two."""
    read = {FIRST: (FIRST, 9), SECOND: (SECOND, 7), THIRD: (THIRD, 9)}
    members = {day: frozenset({"a", "x1", "x2"}) for day in OWN}
    dated = IndexDays(members, {"x1": "GONE", "x2": "GONE"}, SECOND, 1, read)

    named = by_index(OWN, {"a": "a"}, dated, roster)

    assert named.absent == {"x1": 3, "x2": 3} | ({"NEW": missing} if missing else {})
    assert (named.known_from, named.stood_in) == (SECOND, 1)
    assert named.roster_held is (roster is not None)


@pytest.mark.proves("feature_engine.a_named_list_holds_who_was_known_on_the_day")
def test_the_largest_are_by_the_money_traded_before_the_day_alone() -> None:
    """What was traded on the day itself, or earlier than the sessions counted, says nothing; a
    name nobody traded is never among them."""
    scheduled = [FIRST + timedelta(days=at) for at in range(TRADED_OVER + 3)]
    day, before = scheduled[-1], scheduled[-2]

    def bars(volumes: dict[date, float]) -> pa.Table:
        return pa.table(
            {
                "session_date": list(volumes),
                "close": [2.0] * len(volumes),
                "volume": list(volumes.values()),
            }
        )

    held = {
        "a": bars({scheduled[1]: 1e9, before: 30.0}),
        "b": bars({before: 40.0}),
        "c": bars({before: 20.0, day: 1e9}),
        "never": bars({}),
    }
    own = {day: ("a", "b", "c", "never", "unknown")}

    assert by_largest(own, scheduled, held, 2) == {day: ("a", "b")}
    assert by_largest(own, scheduled, held, 30) == {day: ("a", "b", "c")}
