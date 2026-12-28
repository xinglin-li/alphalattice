"""Which row of a kept table a day may use, and which name it is of."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.feature_engine.runtime.strategy_tables import (
    KeptRows,
    TableDays,
    bearers,
    companies,
)

pytestmark = pytest.mark.proves("feature_engine.a_tables_row_counts_once_it_was_known")
TEST_SOURCE = "src/alphalattice/foundation/feature_engine/runtime/strategy_tables.py"
TUESDAY, WEDNESDAY, FRIDAY, MONDAY = (date(2026, 11, day) for day in (24, 25, 27, 30))
"""Four sessions in a row: Thanksgiving is a Thursday."""
NONE = float("nan")


SESSIONS = np.array([TUESDAY, WEDNESDAY, FRIDAY, MONDAY], dtype="datetime64[D]")


def rows(*said: tuple[date, str, float], known: int = 0) -> KeptRows:
    days = np.array([day for day, _, _ in said], dtype="datetime64[D]")
    values = np.array([[value] for _, _, value in said])
    symbols = np.array([symbol for _, symbol, _ in said], dtype=object)
    return KeptRows("T", "blake3:t", ("score",), days, symbols, values, known)


def on(day: date, tables: TableDays, names: tuple[str, ...], ids: tuple[str, ...]) -> Any:
    """What a day of these names says of the table: each name's score, in the order it is given."""
    asked = SimpleNamespace(listings=ids, table=SimpleNamespace(day=day, names=names, tables=()))
    (found,) = (tables._on(one, day, *_ordered(asked)) for one in tables._tables)
    values = [None if np.isnan(value) else float(value) for value in found.values[:, 0]]
    assert [value is not None for value in values] == found.stands.tolist()
    return dict(zip(found.names, values, strict=True))


def _ordered(day: Any) -> tuple[tuple[str, ...], list[str]]:
    order = sorted(range(len(day.listings)), key=day.listings.__getitem__)
    return tuple(day.table.names[n] for n in order), [day.listings[n] for n in order]


@pytest.mark.parametrize(
    ("known", "within", "day", "score"),
    [
        pytest.param(0, None, TUESDAY, 1.0, id="its-own-close"),
        pytest.param(0, None, FRIDAY, 2.0, id="the-newest"),
        pytest.param(1, None, WEDNESDAY, 1.0, id="known-a-session-later"),
        pytest.param(1, None, FRIDAY, 2.0, id="over-the-holiday"),
        pytest.param(1, None, TUESDAY, None, id="not-known-yet"),
        pytest.param(0, 0, FRIDAY, None, id="too-old"),
        pytest.param(0, 1, FRIDAY, 2.0, id="as-old-as-it-may-be"),
        pytest.param(0, 1, MONDAY, None, id="a-table-that-ended"),
        pytest.param(0, None, date(2026, 11, 23), None, id="before-its-first-row"),
    ],
)
def test_a_row_counts_from_the_close_it_was_known_by(
    known: int, within: int | None, day: date, score: float | None
) -> None:
    held = rows((TUESDAY, "KO", 1.0), (WEDNESDAY, "KO", 2.0), known=known)
    tables = TableDays([held], {}, sessions=SESSIONS, within=within)
    assert on(day, tables, ("KO", "PEP"), ("x", "y")) == {"KO": score, "PEP": None}


def test_a_company_keeps_its_rows_through_a_change_of_symbol() -> None:
    """The rows are the listing's, whatever the table or the day calls it, and the names stand in
    the order of the companies' own ids."""
    held = rows((TUESDAY, "FB", 1.0), (WEDNESDAY, "META", 2.0), (TUESDAY, "BRK-B", 3.0))
    borne = {"FB": [(date.min, "b")], "META": [(date.min, "b")]}
    tables = TableDays([held], {"T": borne}, sessions=SESSIONS, within=None)
    assert on(TUESDAY, tables, ("META", "BRK.B"), ("b", "a")) == {"BRK.B": 3.0, "META": 1.0}
    assert list(on(MONDAY, tables, ("META", "BRK.B"), ("b", "a")).items()) == [
        ("BRK.B", 3.0),
        ("META", 2.0),
    ]


@pytest.mark.parametrize("second", ["KO", "COKE"], ids=["one-symbol", "two-symbols"])
def test_two_rows_of_a_company_on_a_day_are_refused_by_name(second: str) -> None:
    held = rows((TUESDAY, "KO", 1.0), (TUESDAY, second, 1.0))
    borne = {"KO": [(date.min, "x")], "COKE": [(date.min, "x")]}
    with pytest.raises(DataError, match=f"T has two rows of .* on {TUESDAY}") as refused:
        TableDays([held], {"T": borne}, sessions=SESSIONS, within=None)
    assert refused.value.failure.code == "strategy.table_rows_twice"


def test_a_symbols_rows_are_the_company_s_that_bore_it_then() -> None:
    """The second company to bear it scores by no row of the first one's, and the first keeps the
    ones from before the day its own record of the symbol begins."""
    held = rows((TUESDAY, "X", 1.0), (WEDNESDAY, "X", 2.0), (FRIDAY, "X", 3.0))
    borne = {"X": [(WEDNESDAY, "first"), (FRIDAY, "second")]}
    tables = TableDays([held], {"T": borne}, sessions=SESSIONS, within=None)
    said = [
        [one[name] for name in ("A", "B")]
        for one in (on(day, tables, ("A", "B"), ("first", "second")) for day in SESSIONS.tolist())
    ]
    assert said == [[1.0, None], [2.0, None], [2.0, 3.0], [2.0, 3.0]]


def test_a_judge_finds_a_past_members_rows_by_the_listing_of_its_older_prices() -> None:
    """The market's views call two numbers of one company by one symbol; a judge knows each number
    by its own listing, and calls the earlier one by its number."""
    held = rows((TUESDAY, "TEAM", 1.0))
    borne = bearers(lambda *_: [], "w", held, (), {"TEAM": ["filing/GB", "filing/US"]})
    tables = TableDays([held], {"T": borne}, sessions=SESSIONS, within=None)
    names = ("TEAM", "TEAM.US")
    assert on(TUESDAY, tables, names, ("filing/GB", "filing/US")) == dict.fromkeys(names, 1.0)


def test_a_row_of_a_day_nobody_bore_its_symbol_scores_no_company() -> None:
    """Between two that bore it, and after the last: no listing has it, and no name finds it."""
    held = rows((TUESDAY, "X", 1.0), (WEDNESDAY, "X", 2.0), (FRIDAY, "X", 3.0))
    borne = {"X": [(TUESDAY, "first"), (WEDNESDAY, None), (FRIDAY, "second"), (MONDAY, None)]}
    tables = TableDays([held], {"T": borne}, sessions=SESSIONS, within=0)
    asked = ("A", "B", "X"), ("first", "second", "third")
    said = [tuple(on(day, tables, *asked).values()) for day in SESSIONS.tolist()]
    nobody = (None, None, None)
    assert said == [(1.0, None, None), nobody, (None, 3.0, None), nobody]


def test_a_row_without_a_value_is_no_row_and_brings_back_no_older_one() -> None:
    """As a rolling column begins, and where a name's newest row lost its value."""
    held = rows((TUESDAY, "KO", NONE), (WEDNESDAY, "KO", 2.0), (FRIDAY, "KO", NONE))
    tables = TableDays([held], {}, sessions=SESSIONS, within=None)
    said = [on(day, tables, ("KO",), ("x",))["KO"] for day in SESSIONS.tolist()]
    assert (said, tables.begins) == ([None, 2.0, None, None], {"T": WEDNESDAY})
    missed = tables.missed({day: ("x",) for day in SESSIONS.tolist()}, {"x": "KO"})["T"]
    assert (missed.names, missed.share) == ({"KO": 3}, 0.75)


@pytest.mark.parametrize(
    ("made", "alike"),
    [
        pytest.param((1.0, 2.0 + 1e-9, 0.0), True, id="the-tenth-digit-of-a-sum"),
        pytest.param((1.0, 2.0 + 1e-8, 0.0), False, id="the-ninth"),
        pytest.param((1.0, 2.0, 1e-13), False, id="zero-no-more"),
        pytest.param((1.0, 2.0, NONE), False, id="one-gone"),
    ],
)
def test_a_table_made_again_decides_as_the_judged_one(
    made: tuple[float, float, float], alike: bool
) -> None:
    """Only through the last judged day, and of the companies the judged one had."""
    names = ("KO", "PEP", "NEW")

    def days(values: tuple[float, ...], *later: tuple[date, str, float]) -> TableDays:
        said = [(TUESDAY, name, value) for name, value in zip(names, values, strict=True)]
        return TableDays([rows(*said, *later)], {}, sessions=SESSIONS, within=None)

    judged = days((1.0, 2.0, 0.0), (FRIDAY, "KO", 5.0))
    again = days(made, (FRIDAY, "KO", 6.0), (TUESDAY, "JOINED", 9.0))
    span = TUESDAY, WEDNESDAY
    apart = None if alike else TUESDAY
    assert again.parts_from(judged, *span, ()) == apart
    # One that was on the list then, and had no row, would have been ranked by this one.
    assert again.parts_from(judged, *span, companies({}, ["JOINED"])) == TUESDAY
    assert again.parts_from(judged, *span, companies({}, ["GONE"])) == apart


@pytest.mark.parametrize(
    ("corrected", "apart"),
    [
        pytest.param(TUESDAY, None, id="superseded-before-the-span"),
        pytest.param(WEDNESDAY, WEDNESDAY, id="counting-on-its-first-day"),
        pytest.param(FRIDAY, FRIDAY, id="within-it"),
        pytest.param(MONDAY, None, id="after-its-last-day"),
    ],
)
def test_a_corrected_row_parts_two_makings_only_where_a_judged_day_read_it(
    corrected: date, apart: date | None
) -> None:
    def made(at: date | None) -> TableDays:
        said = [(day, "KO", 2.0 if day == at else 1.0) for day in SESSIONS.tolist()]
        return TableDays([rows(*said)], {}, sessions=SESSIONS, within=None)

    assert made(corrected).parts_from(made(None), WEDNESDAY, FRIDAY, ()) == apart


def test_a_tie_broken_is_another_decision() -> None:
    tied = rows((TUESDAY, "KO", 1.0), (TUESDAY, "PEP", 1.0))
    broken = rows((TUESDAY, "KO", 1.0), (TUESDAY, "PEP", 1.0 + 1e-13))
    was, now = (TableDays([one], {}, sessions=SESSIONS, within=None) for one in (tied, broken))
    assert was.parts_from(was, TUESDAY, TUESDAY, ()) is None
    assert now.parts_from(was, TUESDAY, TUESDAY, ()) == TUESDAY


@pytest.mark.parametrize(
    ("known", "begins"),
    [
        pytest.param(0, WEDNESDAY, id="its-own-close"),
        pytest.param(1, FRIDAY, id="known-a-session-later"),
        pytest.param(3, None, id="known-after-the-last-session"),
    ],
)
def test_a_table_begins_on_the_first_session_a_row_of_it_counts_on(
    known: int, begins: date | None
) -> None:
    held = rows((FRIDAY, "PEP", 1.0), (WEDNESDAY, "KO", 2.0), known=known)
    assert TableDays([held], {}, sessions=SESSIONS, within=None).begins == {"T": begins}


def test_the_members_a_table_has_no_row_of_are_counted_by_their_days() -> None:
    """The one that left is among them on the day it was a member, and on no later one."""
    held = rows((TUESDAY, "KO", 1.0), (FRIDAY, "PEP", 1.0))
    tables = TableDays([held], {}, sessions=SESSIONS, within=None)
    members = {TUESDAY: ("x", "gone"), WEDNESDAY: ("x", "y"), FRIDAY: ("x", "y")}

    found = tables.missed(members, {"x": "KO", "y": "PEP", "gone": "ATVI"})["T"]

    assert (found.names, found.days, found.share) == ({"ATVI": 1, "PEP": 1}, 2, 2 / 6)
