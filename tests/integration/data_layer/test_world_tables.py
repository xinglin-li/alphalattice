"""A table made from its file alone, on a real data root and catalog: how it is made, bound in every
open session, judged, widened and refused."""

from __future__ import annotations

import io
import json
import pickle
import struct
import uuid
from contextlib import closing
from datetime import UTC, date, datetime
from functools import partial
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import (
    create_data_root,
    history,
    observation_forms,
    reading,
    store,
    world_tables,
)
from alphalattice.foundation.data_layer.backup import backup_data_root, restore_data_root
from alphalattice.foundation.data_layer.chain import canonical
from alphalattice.foundation.data_layer.log import HostLog
from alphalattice.foundation.data_layer.store import StorePort, as_columns, stage
from alphalattice.kernel import storage
from tests._support.declared_tables import BACKWARDS, CHOSEN, CLOSES, RAISED, TIDES, WIDER, changed
from tests._support.history_fixtures import open_store_fixture

TEST_SOURCE = "src/alphalattice/foundation/data_layer/world_tables.py"
ISSUER = str(uuid.UUID(int=1))


PRICE = {
    "subject_id": "00000000-0000-0000-0000-000000000001",
    "source_id": "AAPL",
    "date": "2026-07-23",
    "currency": "USD",
    "unit": "currency_per_share",
    "bar": "1d",
    "closed_at": "2026-07-23T20:00:00Z",
    "prices_are": "raw",
    "volume_unit": "shares",
    "market": "US",
    "public_at": "2026-07-23T16:00:00-04:00",
    "public_basis": "source_timestamp",
    "provider": "CBOE",
    "fetched_at": "2026-07-24T16:00:00Z",
    "revision": "2026-07-24",
    # OpenBB's CBOE equity history recording, last observation of the final response.
    "open": 321.8,
    "high": 323.3,
    "low": 319.35,
    "close": 321.66,
    "volume": 40840778,
}
US_JULY_23 = observation_forms.MarketSessions("US", [date(2026, 7, 23)])


def _checked(*rows: dict[str, Any], sessions: Any = US_JULY_23) -> tuple[Any, list[Any]]:
    with storage.memory() as connection:
        taken, refused = observation_forms.checked_rows(
            connection, "external_price", pa.Table.from_pylist([*rows]), sessions=sessions
        )
    return taken, refused


@pytest.mark.proves("data_layer.an_observation_stands_only_in_its_kinds_form")
@pytest.mark.parametrize(
    ("changes", "reason", "reads"),
    [
        ({}, None, ()),
        ({"unit": None}, "no_unit", ("unit",)),
        ({"currency": None}, "needs_currency", ("unit", "currency")),
        ({"currency": "GBp"}, "needs_currency", ("unit", "currency")),
        ({"date": "2026-07-25"}, "no_session", ("date",)),
        ({"market": "CA"}, "market_mismatch", ("market",)),
        ({"date": "July 23"}, "value_invalid", ("date",)),
        ({"low": -1}, "price_range", ("unit", "low", "open", "close", "high", "volume")),
        ({"bar": "1h"}, "bar_not_a_day", ("bar",)),
        ({"prices_are": "backwards"}, "adjustment_unknown", ("prices_are",)),
        (
            {"split_ratio": 2, "prev_close": 321.66},
            "split_unexplained",
            ("split_ratio", "prev_close", "close"),
        ),
        ({"split_ratio": 2, "prev_close": 643.32}, None, ()),
    ],
    ids=lambda value: value if isinstance(value, str) else None,
)
def test_a_price_form_checks_the_facts_and_names_the_row_and_what_the_rule_reads(
    changes: dict[str, Any], reason: str | None, reads: tuple[str, ...]
) -> None:
    """The accepted bar round trips; a refused one says which row it was and which columns."""
    other = PRICE | {"subject_id": str(uuid.UUID(int=9))}
    taken, refused = _checked(other | dict.fromkeys(changes), PRICE | changes)
    if reason:
        assert [one[1:] for one in refused if one.row == 1] == [(reason, reads)]
        assert taken.num_rows <= 1
    else:
        assert not [one for one in refused if one.row == 1]
        assert taken["close"].to_pylist()[-1] == PRICE["close"]
        assert taken["public_at"].to_pylist()[-1] == datetime(2026, 7, 23, 20, tzinfo=UTC)
        assert taken["split_ratio"].to_pylist()[-1] == changes.get("split_ratio")


@pytest.mark.proves("data_layer.an_observation_stands_only_in_its_kinds_form")
def test_a_key_given_twice_in_one_reading_is_no_row_and_two_readings_are_two() -> None:
    """Nobody can say which of the two is meant; a later version is told apart by its own word."""
    later = PRICE | {"close": 321.8, "revision": "2026-07-25"}
    assert [one.why for one in _checked(PRICE, PRICE)[1]] == ["key_twice", "key_twice"]
    taken, refused = _checked(PRICE, later)
    assert not refused and taken["close"].to_pylist() == [PRICE["close"], 321.8]


@pytest.mark.proves("data_layer.an_observation_stands_only_in_its_kinds_form")
def test_a_form_takes_no_column_it_does_not_have_and_no_days_it_was_not_given() -> None:
    """A slip in a name is a fault of whoever hands the rows, never a value lost in silence."""
    with pytest.raises(ValueError, match="external_price has no column clse"):
        _checked(PRICE | {"clse": 1.0})
    with pytest.raises(ValueError, match="market_sessions_required"):
        _checked(PRICE, sessions=None)


def _at(day: int, hour: int = 12) -> datetime:
    return datetime(2026, 3, day, hour, tzinfo=UTC)


def notice(accession: str, *, fetched: int = 20, accepted: int = 5, **more: Any) -> dict[str, Any]:
    row = {"issuer_id": ISSUER, "accession": accession, "form": "10-K", "items": None}
    row |= {"accepted_at": _at(accepted), "fetched_at": _at(fetched)}
    row |= {"filed_on": _at(accepted).date(), "public_at": _at(accepted)}
    return row | more


@pytest.fixture
def root(tmp_path: Path) -> Path:
    create_data_root(tmp_path / "data")
    with HostLog.open(tmp_path / "data") as log:
        for name in ("SEC_EDGAR", "HARBOUR"):
            key = {"family": "provider", "name": name, "version": 1}
            text = canonical(key | {"text": f"The {name} provider."}).decode()
            log.record("definition.registered", ("definition", f"provider/{name}"), key, text=text)
    return tmp_path / "data"


@pytest.fixture
def tides(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> world_tables.WorldTable:
    """The table a second file declares, for one test, moved as the test asks."""
    table = world_tables.read("tides.yaml", changed(TIDES, *getattr(request, "param", ())))
    assert table.declared is not None and table.declared.view is not None
    monkeypatch.setitem(world_tables.WORLD, table.name, table)
    shown = table.declared.view
    monkeypatch.setitem(world_tables.SURFACE["market"], shown.name, shown.entry)
    monkeypatch.setitem(world_tables.MARKS, shown.name, world_tables.marks_of(shown.entry))
    return table


def admit(port: StorePort, table: str, *rows: dict[str, Any], source: str = "SEC_EDGAR") -> Any:
    provider = port.log.require_lineage("provider", source)
    with stage(port.root, table, provider, pa.table(as_columns(list(rows)))) as staged:
        return port.commit(staged)


def forms(session: Any, relation: str = "filing_notice_latest") -> list[tuple[str, str]]:
    return session.execute(f"SELECT accession, form FROM {relation} ORDER BY ALL").fetchall()


def tide(day: int, height: float | None, printed: int, **more: Any) -> dict[str, Any]:
    printed_on = _at(printed).date()
    return {"port": "Brest", "day": _at(day).date(), "height": height} | {
        "printed_on": printed_on, **more
    }  # fmt: skip


def heights(port: StorePort, relation: str = "tide_latest") -> list[float]:
    found = port.lake.execute(f"SELECT height FROM {relation} ORDER BY day, known_asof").fetchall()
    return [height for (height,) in found]


def asked(root: Path, *questions: tuple[str, dict[str, Any]]) -> list[tuple[bool, Any]]:
    """What the process an agent's statements are read in answers, one after another."""
    requests = io.BytesIO(b"".join(reading.framed(one) for one in questions))
    answers = io.BytesIO()
    reading.serve(root, requests, answers, statements=True)
    answers.seek(0)
    said = []
    while header := answers.read(8):
        said.append(pickle.loads(answers.read(struct.unpack("<Q", header)[0])))
    return said


@pytest.mark.proves("data_layer.a_table_is_made_from_its_file_alone")
def test_a_session_opened_before_the_table_shows_one_value_of_a_row(root: Path) -> None:
    """A correction leaves one current value in every session open before the table was made, the
    writer's, the reader's and a process's own outside a Host; each cutoff has the value then."""
    outside = partial(history.catalog_session, root)
    with HostLog.open(root) as log, closing(open_store_fixture(root, log)) as port:
        reader = reading.reading_session(root, log=False, owner=port.session)
        with closing(reader), outside() as before:
            assert forms(reader) == forms(before) == []
            assert admit(port, "filing_notice", notice("a")).rows == 1
            with outside() as first:
                assert forms(reader) == forms(port.lake) == forms(first) == [("a", "10-K")]
                kept = history._catalog_surfaces[root]
            admit(port, "filing_notice", notice("a", fetched=21, form="10-K/A"))
            with outside() as own:
                assert history._catalog_surfaces[root] is kept, "a row alone opens nothing anew"
                for session in (reader, port.lake, own):
                    assert forms(session) == [("a", "10-K/A")]
                    assert forms(session, f"filing_notice_asof({_us(_at(5))})") == [("a", "10-K")]
                    assert forms(session, f"filing_notice_asof({_us(_at(4))})") == []
                    assert len(forms(session, "filing_notice_versions")) == 2
            assert before.execute("SELECT 1").fetchone() == (1,), "one still reading is not cut"
    history._catalog_surfaces.pop(root).close()


def _us(moment: datetime) -> int:
    return int(moment.timestamp() * 1_000_000)


@pytest.mark.proves("data_layer.a_table_is_made_from_its_file_alone")
def test_each_value_of_a_key_is_judged_in_the_declared_order(root: Path, tides: Any) -> None:
    """One batch brings several values of a key as one snapshot; each is known from its own day,
    a late older one is left out and counted, and what a check refuses is counted by its word."""
    with HostLog.open(root) as log, closing(open_store_fixture(root, log)) as port:
        both = [tide(1, 2.0, 5), tide(1, 1.0, 3)]
        brought = admit(port, "tide", *both, tide(2, -30.0, 5), source="HARBOUR")
        assert (brought.rows, brought.dropped) == (2, {"below_the_sea_bed": 1})
        hour_past = 60 * 60 * 1_000_000
        midnight = [_us(_at(day, 0)) for day in (3, 5)]
        for at, known in ((midnight[0], []), (midnight[0] + hour_past, [1.0])):
            assert heights(port, f"tide_asof({at})") == known
        assert heights(port, f"tide_asof({midnight[1] + hour_past})") == heights(port) == [2.0]
        again = admit(port, "tide", *both, source="HARBOUR")
        assert (again.snapshot, again.rows, again.dropped) == (None, 0, {})
        late = admit(port, "tide", tide(1, 9.0, 4), tide(1, 8.0, 5), source="HARBOUR")
        assert (late.rows, late.dropped) == (0, {"older": 1, "equal_time": 1})
        assert heights(port) == [2.0]
        with pytest.raises(DataError, match="appears twice in one admission"):
            admit(port, "tide", tide(1, 3.0, 6), tide(1, 4.0, 6), source="HARBOUR")
        with pytest.raises(DataError, match="declared to come from HARBOUR"):
            admit(port, "tide", tide(1, 3.0, 6))
        last = "SELECT attrs FROM event WHERE type = 'admission.committed' ORDER BY seq"
        receipts = [
            json.loads(attrs)["dropped"] for (attrs,) in log.read(last) if "dropped" in attrs
        ]
        assert receipts == [{"below_the_sea_bed": 1}, {"older": 1, "equal_time": 1}]


def stopped_admission(port: StorePort, patched: pytest.MonkeyPatch, where: str) -> None:
    """An admission of the first height that ends at `where`, as a kill there would."""

    def stop(*_args: Any) -> str:
        raise KeyboardInterrupt

    if where == "in a block":
        with port.admitting():
            admit(port, "tide", tide(1, 1.0, 3), source="HARBOUR")
            stop()
    place = (StorePort, "_declared_rows") if where == "before the rows" else (store, "creation")
    patched.setattr(*place, stop)
    admit(port, "tide", tide(1, 1.0, 3), source="HARBOUR")


@pytest.mark.proves("data_layer.a_table_is_made_from_its_file_alone")
@pytest.mark.parametrize("stopped", ["before the table", "before the rows", "in a block"])
def test_a_table_left_half_made_is_finished_by_the_next_admission(
    root: Path, tides: Any, monkeypatch: pytest.MonkeyPatch, stopped: str
) -> None:
    """One id, one table and the rows once, wherever the first admission stopped."""

    with HostLog.open(root) as log, closing(open_store_fixture(root, log)) as port:
        with monkeypatch.context() as first, pytest.raises(KeyboardInterrupt):
            stopped_admission(port, first, stopped)
        with port.admitting():
            admit(port, "tide", tide(1, 1.0, 3), source="HARBOUR")
            admit(port, "tide", tide(1, 2.0, 4), source="HARBOUR")
    with HostLog.open(root) as log, closing(open_store_fixture(root, log)) as port:
        assert heights(port) == [2.0] and heights(port, "tide_versions") == [1.0, 2.0]
        ((registered,),) = log.read("SELECT count(*) FROM definition WHERE name = 'tide'")
        assert registered == 1


@pytest.mark.proves("data_layer.a_table_is_made_from_its_file_alone")
@pytest.mark.parametrize(
    ("moves", "refused"),
    [
        ((RAISED, WIDER), None),
        ((RAISED, ("physicalType: DOUBLE", "physicalType: BIGINT")), "changed height"),
        ((("The height of the water at one", "The water's height at a"),), None),
    ],
    ids=["a column more", "one changed", "words alone"],
)
def test_a_file_that_moved_is_compared_at_every_open(
    root: Path, tides: Any, monkeypatch: pytest.MonkeyPatch, moves: Any, refused: str | None
) -> None:
    """A column more is added under a higher version, and read as empty until it is; any other
    move is refused by name, by the writer's open and, for its columns, a reader's too."""
    with HostLog.open(root) as log, closing(open_store_fixture(root, log)) as port:
        admit(port, "tide", tide(1, 1.0, 3), source="HARBOUR")
    moved = world_tables.read("tides.yaml", changed(TIDES, *moves))
    monkeypatch.setitem(world_tables.WORLD, "tide", moved)
    with HostLog.open(root) as log:
        if refused is not None:
            with pytest.raises(DataError, match=refused) as told:
                open_store_fixture(root, log)
            assert told.value.failure.code == "data_layer.declaration_changed"
            return
        with closing(reading.reading_session(root, log=False)) as early:
            wide = {name for (name, *_) in early.execute("DESCRIBE tide_latest").fetchall()}
            assert wide >= moved.declared.columns.keys()
        with closing(open_store_fixture(root, log)) as port:
            if "gauge" in moved.declared.columns:
                admit(port, "tide", tide(1, 1.0, 4, gauge="old wall"), source="HARBOUR")
                assert port.lake.execute("SELECT gauge FROM tide_latest").fetchall() == [
                    ("old wall",)
                ]
            monkeypatch.setitem(world_tables.WORLD, "tide", tides)
    versions = {"a": 2} if len(moves) == 2 else {"a": 1}
    with HostLog.open(root) as log, closing(open_store_fixture(root, log)) as port:
        # The product before this one goes on: it reads the table, and leaves its rows alone.
        assert port.known["tide"].version == versions["a"]
        assert heights(port) == [1.0]
        if versions["a"] == 2:
            with pytest.raises(DataError, match="widened by a newer version"):
                admit(port, "tide", tide(1, 5.0, 6), source="HARBOUR")


@pytest.mark.proves("data_layer.a_table_is_made_from_its_file_alone")
def test_a_question_reads_a_table_no_line_of_the_product_names(root: Path, tides: Any) -> None:
    """`data show` tells of it before it holds a row, and `data ask` answers from it after."""
    question = ("sql", {"statement": "SELECT port, height FROM tides"})
    with HostLog.open(root) as log, closing(open_store_fixture(root, log)):
        pass  # a Host has started on it; nothing reads beside a writer (`read_apart`)
    (shown,), (empty,) = ([one] for one in asked(root, ("show", {}), question))
    assert shown[1]["market"]["tides"]["rows"] == 0 and empty[1]["rows"] == []
    with HostLog.open(root) as log, closing(open_store_fixture(root, log)) as port:
        admit(port, "tide", tide(1, 1.0, 3), tide(1, 2.0, 4), source="HARBOUR")
    (said,) = asked(root, question)
    assert said[0] and said[1]["rows"] == [["Brest", 2.0]]


@pytest.mark.proves("data_layer.a_table_is_made_from_its_file_alone")
@pytest.mark.parametrize(
    "tides",
    [(), (BACKWARDS,), (CHOSEN,), (CHOSEN, BACKWARDS)],
    ids=["plain", "backwards", "chosen", "chosen-backwards"],
    indirect=True,
)
def test_a_row_is_judged_from_the_first_close_that_knew_it_as_it_reads(
    root: Path, tides: Any
) -> None:
    """Printed on the second at midnight, an hour's lag after: the second's own close. A height
    corrected since is known from its admission, which no session here has closed after; and the
    height, unsaid by the file, stays unsaid whatever order the view's own statement has."""
    market = {"market_id": ISSUER}
    with HostLog.open(root) as log, closing(open_store_fixture(root, log)) as port:
        closes = [
            market | {"session_date": _at(day).date(), "close_utc": _at(day, 21), "half_day": False}
            for day in (1, 2, 3)
        ]
        admit(port, "market", market | {"mic": "XNYS", "valid_from": _at(1).date()})
        admit(port, "session", *closes)
        admit(port, "tide", tide(1, 4.0, 2), tide(2, 5.0, 2), source="HARBOUR")
        admit(port, "tide", tide(2, 6.0, 3), source="HARBOUR")
        with port.log.reading():
            pass
    statement = "SELECT * EXCLUDE (day), known_day AS day, height * 2 AS twice FROM tides"
    taken = {"file": root / "staging" / "rows", "at_most": 10**6}
    (done, told), (_, seen) = asked(
        root,
        ("table", taken | {"statement": statement}),
        ("sql", {"statement": "SELECT height, known_day FROM tides ORDER BY height"}),
    )
    assert done, told
    assert {one["name"] for one in told["columns"] if one["known"] is None} == {"height", "twice"}
    assert seen["rows"] == [[4.0, "2026-03-02"], [6.0, "2026-03-03"]]


@pytest.mark.proves("data_layer.a_table_is_made_from_its_file_alone")
@pytest.mark.parametrize(
    ("tides", "since", "known"),
    [
        (CLOSES, [_at(2, 22), _at(3, 9), None], [["2026-03-04"], ["2026-03-05"], [None]]),
        ((), [_at(3, 1)], [["2026-03-04"]]),
    ],
    indirect=["tides"],
    ids=["its listing's market", "no listing"],
)
def test_a_row_is_known_by_the_sessions_of_its_own_market(
    root: Path, tides: Any, since: list[Any], known: list[Any]
) -> None:
    """A row counts by its own market's closes, whichever other market closes between."""
    # New York closes on the 2nd and the 4th, Hong Kong on the 3rd and the 5th; the listing the
    # world does not name is known from its admission
    listings = [str(uuid.UUID(int=n)) for n in (11, 12)]
    with HostLog.open(root) as log, closing(open_store_fixture(root, log)) as port:
        for n, (mic, hour, days) in enumerate((("XNYS", 21, (2, 4)), ("XHKG", 8, (3, 5)))):
            row = {"market_id": str(uuid.UUID(int=n + 1))}
            admit(port, "market", row | {"mic": mic, "valid_from": _at(1).date()})
            admit(port, "listing", row | {"listing_id": listings[n]})
            closes = [{"session_date": _at(d).date(), "close_utc": _at(d, hour)} for d in days]
            admit(port, "session", *(row | {"half_day": False} | one for one in closes))
        day = _at(2).date()
        of = {"day": day, "height": 4.0, "printed_on": day}
        brought = [of | {"listing_id": one} for one in (*listings, ISSUER)]
        if not tides.declared.market_close:
            brought = [tide(3, 4.0, 3)]
        admit(port, "tide", *brought, source="HARBOUR")
        told = "SELECT CASE WHEN known_asof < known_at THEN known_asof END FROM tide_latest"
        with storage.cursor(port.lake) as cursor:
            assert [at for (at,) in cursor.execute(f"{told} ORDER BY ALL").fetchall()] == since
    ((_, seen),) = asked(root, ("sql", {"statement": "SELECT known_day FROM tides ORDER BY ALL"}))
    assert seen["rows"] == known


@pytest.mark.proves("data_layer.a_table_is_made_from_its_file_alone")
def test_a_backup_takes_a_declared_table_whole(root: Path, tides: Any, tmp_path: Path) -> None:
    """Restored, it reads as it did, its correction still in the first value's place."""
    with HostLog.open(root) as log, closing(open_store_fixture(root, log)) as port:
        admit(port, "tide", tide(1, 1.0, 3), tide(1, 2.0, 4), source="HARBOUR")
    saved = backup_data_root(root, tmp_path / "backups")
    restore_data_root(saved, tmp_path / "restored")
    copy = tmp_path / "restored"
    with HostLog.open(copy) as log, closing(open_store_fixture(copy, log)) as port:
        assert heights(port) == [2.0] and heights(port, "tide_versions") == [1.0, 2.0]


@pytest.mark.proves("data_layer.a_table_is_made_from_its_file_alone")
def test_a_table_whose_registration_was_not_copied_keeps_what_was_replaced(
    root: Path, tides: Any
) -> None:
    """A copy takes the log a moment before the catalog: a table made between them has no id in
    the log. It is given one, under which each replaced value stays replaced."""
    machine = root / "machine"
    before = (machine / "log.sqlite").read_bytes()
    with HostLog.open(root) as log, closing(open_store_fixture(root, log)) as port:
        admit(port, "tide", tide(1, 1.0, 3), tide(1, 2.0, 4), source="HARBOUR")
        lost = port.known["tide"].identity
    for name in ("log.sqlite-wal", "log.sqlite-shm"):
        (machine / name).unlink(missing_ok=True)
    (machine / "log.sqlite").write_bytes(before)
    with HostLog.open(root) as log, closing(open_store_fixture(root, log)) as port:
        admit(port, "tide", tide(1, 3.0, 5), source="HARBOUR")
        assert port.known["tide"].identity != lost
        assert heights(port) == [3.0] and heights(port, "tide_versions") == [1.0, 2.0, 3.0]
