"""What a table's file may say, and what a file that moved is told, by the file's words alone."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import observation_forms
from alphalattice.foundation.data_layer.world_tables import WORLD, added, declare, raised, read
from tests._support.declared_tables import RAISED, TIDES, WIDER, changed

TEST_SOURCE = "src/alphalattice/foundation/data_layer/world_tables.py"
pytestmark = pytest.mark.proves("data_layer.a_tables_file_is_refused_where_it_is_wrong")
Move = tuple[str, str]
BODY: Move = (
    "description: The port.",
    "description: The port.\n        customProperties: [{property: body, value: true}]",
)
"""The port now names a file a backup must take."""


def _refused(*moves: Move) -> str:
    """What the file, moved so, is told."""
    with pytest.raises(DataError) as told:
        read("tides.yaml", changed(TIDES, *moves))
    assert told.value.failure.code == "data_layer.declaration_invalid"
    assert "declared in tides.yaml" in str(told.value)
    return str(told.value)


READ = datetime(2026, 7, 24, 16, tzinfo=UTC)
NEW_YORK = ZoneInfo("America/New_York")


@pytest.mark.parametrize(
    ("said", "zone", "expected"),
    [
        ("2026-07-23T16:00:00-04:00", None, ("2026-07-23T20:00:00+00:00", "source_timestamp")),
        ("2026-07-23", NEW_YORK, ("2026-07-24T04:00:00+00:00", "source_date")),
        ("2026-07-23", None, ("2026-07-24T12:00:00+00:00", "source_date")),
        ("2026-07-24", NEW_YORK, ("2026-07-24T16:00:00+00:00", "first_seen")),
        ("2026-07-23T16:00:00", None, "time_zone_missing"),
        ("2026-11-01T01:30", NEW_YORK, ("2026-11-01T06:30:00+00:00", "source_timestamp")),
        ("2026-03-08T02:30", NEW_YORK, "time_invalid"),
    ],
    ids=["a-time", "a-day", "no-zone", "not-over", "a-bare-time", "an-hour-twice", "no-such-hour"],
)
def test_a_value_is_public_no_earlier_than_its_source_proves(
    said: str, zone: ZoneInfo | None, expected: object
) -> None:
    """A day with no zone has ended once it has ended everywhere; an hour with none is refused,
    and one that a clock's change gives twice is the later."""
    if isinstance(expected, str):
        with pytest.raises(ValueError, match=expected):
            observation_forms.public_from(said, READ, zone)
        return
    at, basis = observation_forms.public_from(said, READ, zone)
    assert (at.isoformat(), basis) == expected


def test_a_name_two_markets_share_is_two_subjects() -> None:
    """The same name of one market is one subject, whichever source gives it."""
    ids = [observation_forms.subject_of(market, "ABC") for market in ("XNYS", "XLON", "XNYS")]
    assert ids[0] == ids[2] != ids[1]


def _held(text: str = TIDES) -> dict[str, tuple[str, bool]]:
    """The columns the catalog holds of a table this file made."""
    declared = read("tides.yaml", text).declared
    assert declared is not None
    return {name: (said.kind, said.required) for name, said in declared.columns.items()}


def _shape(text: str = TIDES) -> dict[str, Any]:
    table = read("tides.yaml", text)
    assert table.declared is not None
    return table.declared.shape(table.key)


@pytest.mark.parametrize(
    ("move", "word"),
    [
        (("status: active", "status: active\ntenant: sea"), "tenant"),
        (("    quality:", "    tags: [sea]\n    quality:"), "tags"),
        (("description: The port.", "description: The port.\n        unique: true"), "unique"),
        (("property: unit", "property: units"), "units"),
        (("    synonyms:", "    tags: [sea]\n    synonyms:"), "tags"),
        (("unsaid:", "unsayed:"), "unsayed"),
        (("{unsaid:", "{day: day, unsaid:"), "day"),
    ],
    ids=["the file", "its table", "a column", "our own words", "its view", "its marks", "its day"],
)
def test_a_word_nothing_reads_is_refused(move: Move, word: str) -> None:
    """A word misspelt or not ours is told, never passed over as if it held."""
    assert f"says {word}, which nothing here reads" in _refused(move)


@pytest.mark.parametrize(
    ("move", "why"),
    [
        (("physicalType: VARCHAR", "physicalType: TEXT"), "a column port of TEXT"),
        (("name: height", "name: known_at"), "a column known_at of DOUBLE"),
        (("name: height", "name: Height"), "a column Height of DOUBLE"),
        (("{property: unit, value: metres}", ""), "a number height with no unit"),
        (("name: height", "name: day"), "names a column or a check twice"),
    ],
    ids=["no kind of ours", "the store's own", "large letters", "no unit", "twice"],
)
def test_a_column_the_store_cannot_keep_is_refused(move: Move, why: str) -> None:
    """Its kind, its name and a number's unit are each told with the column's name."""
    assert why in _refused(move)


@pytest.mark.parametrize(
    ("moves", "why"),
    [
        ((("required: true", "required: false"),), "judged by port, which not every row has"),
        ((("knownFrom, value: printed_on", "knownFrom, value: noon"),), "judged by noon"),
        ((("judgedBy, value: printed_on", "judgedBy, value: height"),), "judged by height"),
        ((("knownFrom, value: printed_on", "knownFrom, value: port"),), "no day and no moment"),
        ((("primaryKey: true", "primaryKey: false"),) * 2, "has no key"),
    ],
    ids=["a key left empty", "no such day", "an order left empty", "a day of letters", "no key"],
)
def test_a_row_is_named_dated_and_judged_by_what_every_row_has(
    moves: tuple[Move, ...], why: str
) -> None:
    """A key, a day or an order that a row may lack would leave that row nowhere."""
    assert why in _refused(*moves)


@pytest.mark.parametrize(
    ("move", "why"),
    [
        (("value: forever", "value: P7Y"), "is kept `P7Y`"),
        (("value: 3600", "value: -1"), "a lag that is no whole number"),
        (("value: 3600", "value: true"), "a lag that is no whole number"),
        (("marketClose, value: false", "marketClose, value: XNYS"), "neither true nor false"),
        (("marketClose, value: false", "marketClose, value: true"), "no row names its listing"),
    ],
    ids=["kept for a while", "a lag before", "a lag of true", "a market by name", "no listing"],
)
def test_a_promise_the_store_does_not_keep_is_refused(move: Move, why: str) -> None:
    assert why in _refused(move)


@pytest.mark.parametrize("word", ["older", "Too Deep"])
def test_a_check_has_a_word_of_its_own(word: str) -> None:
    """A receipt counts what a check refused beside what the judging left out, by word."""
    assert f"a check named {word}" in _refused(("below_the_sea_bed", word))


@pytest.mark.parametrize(
    "move",
    [
        ("[day, day]", "[day, hour]"),
        ("unsaid: [height]", "unsaid: [height], hides: {hour: [a]}"),
        ("[height]", "[hour]"),
    ],
    ids=["its span", "what misleads", "what is not known by then"],
)
def test_a_view_that_spans_or_marks_a_column_it_does_not_show_is_refused(move: Move) -> None:
    """A mark misspelt would let a value nobody knew yet pass for one that was known."""
    told = _refused(move)
    assert "hour" in told and "height" not in told


def test_a_word_said_twice_is_refused() -> None:
    """The later would stand in the first one's place, and nothing would tell of it."""
    lag = "      - {property: knownLagSeconds, value: 3600}\n"
    assert "customProperties twice" in _refused((lag, lag + lag.replace("3600", "0")))


def test_a_view_says_what_its_columns_carry() -> None:
    assert "(KeyError: 'marks')" in _refused(
        ("      - {property: marks, value: {unsaid: [height]}}\n", "")
    )


def test_a_file_that_does_not_read_is_told_what_stopped_it() -> None:
    assert "does not read (KeyError: 'version')" in _refused(('version: "1"\n', ""))


@pytest.mark.parametrize(
    ("moves", "taken"),
    [
        ((("id: tide\n", "id: raw_bar\n"), ("name: tide\n", "name: raw_bar\n")), "raw_bar"),
        ((("name: tides", "name: price"),), "price"),
        ((("synonym: water", "synonym: dividends"),), "dividends"),
    ],
    ids=["a table's", "a view's", "a word of data show"],
)
def test_a_name_in_use_is_refused_and_nothing_is_declared(
    moves: tuple[Move, ...], taken: str
) -> None:
    """A second meaning of a name would answer a question about the first."""
    before = dict(WORLD)
    with pytest.raises(DataError, match=rf"in use \(.*{taken}") as told:
        declare("tides.yaml", changed(TIDES, *moves))
    assert told.value.failure.code == "data_layer.declaration_name_taken"
    assert before == WORLD


def test_a_number_is_told_with_its_unit_and_a_check_with_what_every_row_has() -> None:
    declared = read("tides.yaml", TIDES).declared
    assert declared is not None and declared.view is not None
    assert declared.view.entry["columns"]["height"] == "The height of the water. In metres."
    needed = {f"no_{name}": f"{name} IS NOT NULL" for name in ("port", "day", "printed_on")}
    assert declared.words() == needed | {"below_the_sea_bed": "height > -20"}


@pytest.mark.parametrize(
    ("moves", "why"),
    [
        ((WIDER,), "changed under version 1"),
        ((RAISED, ("value: 3600", "value: 0")), "changed its lag_seconds"),
        ((RAISED, ("primaryKeyPosition: 1", "primaryKeyPosition: 3")), "changed its key"),
        ((RAISED, ("physicalType: DOUBLE", "physicalType: BIGINT")), "changed or lost a column"),
        ((RAISED, BODY), "changed or lost a column"),
        ((BODY,), "changed or lost a column"),
    ],
    ids=["one version", "its lag", "its key", "a column", "a body more", "a body, unsaid"],
)
def test_a_shape_that_moved_is_refused_by_what_moved(moves: tuple[Move, ...], why: str) -> None:
    """Rows judged by one shape are never read by another under the same name."""
    with pytest.raises(DataError, match=why):
        raised(read("tides.yaml", changed(TIDES, *moves)), _shape())


def test_only_a_higher_version_of_the_file_is_a_new_shape() -> None:
    """Words alone move nothing, and a file older than the table leaves it to the newer."""
    wider = changed(TIDES, RAISED, WIDER)
    words = changed(TIDES, ("The height of the water at one", "The water's height at a"))
    now, reworded, higher = (read("tides.yaml", text) for text in (TIDES, words, wider))
    assert not raised(now, _shape()) and not raised(reworded, _shape())
    assert raised(higher, _shape()) and not raised(now, _shape(wider))


@pytest.mark.parametrize(
    ("moves", "why"),
    [
        (
            (
                RAISED,
                ("name: height\n", "name: tall\n"),
                ("height >", "tall >"),
                ("[height]", "[tall]"),
            ),
            "lost height",
        ),
        ((RAISED, WIDER, ("{name: gauge,", "{name: gauge, required: true,")), "gained gauge"),
    ],
    ids=["one gone", "one more that every row must have"],
)
def test_a_held_table_gains_only_columns_a_row_may_lack(moves: tuple[Move, ...], why: str) -> None:
    """One such column is added; a file older than the table asks nothing of it."""
    wider = changed(TIDES, RAISED, WIDER)
    assert added(read("tides.yaml", wider), _held(), 1) == {"gauge": "VARCHAR"}
    assert added(read("tides.yaml", TIDES), _held(wider), 2) == {}
    with pytest.raises(DataError, match=why):
        added(read("tides.yaml", changed(TIDES, *moves)), _held(), 1)


def test_a_table_no_close_dates_keeps_the_shape_it_was_registered_with() -> None:
    """The word came after the first tables were made: said false it is no part of their shape,
    or every one of them would be told its file had moved."""
    assert "market_close" not in _shape()


def test_only_a_sector_counts_from_the_close_of_a_market() -> None:
    """Of the product's own tables; each other's rows are known from a moment they name, a Panel's
    from the hour the build that measured its factors began."""
    said = {name: table.declared for name, table in WORLD.items() if table.declared is not None}
    closes = {name: one.known for name, one in said.items() if one.market_close}
    assert closes == {"company_sector": "valid_from"}
    assert {one.known for name, one in said.items() if name not in closes} == {
        "public_at",
        "bound_from",
        "observed_at",
        "measured_at",
    }
