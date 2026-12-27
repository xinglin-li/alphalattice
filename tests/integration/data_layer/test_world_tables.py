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
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import (
    create_data_root,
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
from tests._support.declared_tables import BACKWARDS, CHOSEN, RAISED, TIDES, WIDER, changed
from tests._support.history_fixtures import open_store_fixture

TEST_SOURCE = "src/alphalattice/foundation/data_layer/world_tables.py"
ISSUER = str(uuid.UUID(int=1))


PRICE = {
    "subject_id": "00000000-0000-0000-0000-000000000001",
    "source_id": "AAPL",
    "date": "2026-07-23",
    "currency": "USD",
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
PRICE_MAP = "unit: currency_per_share\ncolumns:\n" + "".join(
    f"  {name}: {name}\n" for name in PRICE
)
US_JULY_23 = observation_forms.MarketSessions("US", frozenset({date(2026, 7, 23)}))


@pytest.mark.proves("data_layer.proposed_observations_map_without_admission")
@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({}, None),
        ({"unit": None}, "no_unit"),
        ({"currency": None}, "needs_currency"),
        ({"date": "2026-07-25"}, "no_session"),
        ({"public_at": "2026-07-23T16:00:00"}, "time_zone_missing"),
        ({"low": -1}, "price_range"),
        ({"split_ratio": 2, "prev_close": 321.66}, "split_unexplained"),
        ({"split_ratio": 2, "prev_close": 643.32}, None),
        ({"twice": True}, "key_twice"),
    ],
    ids=[
        "valid-price",
        "missing-unit",
        "missing-currency",
        "no-session",
        "missing-time-zone",
        "out-of-range",
        "split-unexplained",
        "split-explained",
        "duplicate-key",
    ],
)
def test_a_price_form_checks_the_mapped_facts_without_storing_them(changes, reason) -> None:
    """The accepted bar round trips and each rejected row is counted by its rule."""
    row = PRICE | changes
    mapping = PRICE_MAP + "".join(
        f"  {name}: {name}\n" for name in ("unit", "prev_close", "split_ratio") if name in changes
    )
    rows = [row, row] if changes.get("twice") else [row]
    with storage.memory() as connection:
        accepted, counts = observation_forms.mapped_rows(
            connection, "external_price", mapping, rows, sessions=US_JULY_23
        )
    if reason:
        assert accepted.num_rows == 0 and counts == {reason: len(rows)}
    else:
        assert counts == {}
        assert accepted["close"].to_pylist() == [PRICE["close"]]
        assert accepted["public_at"].to_pylist() == [datetime(2026, 7, 23, 20, tzinfo=UTC)]


@pytest.mark.proves("data_layer.proposed_observations_map_without_admission")
def test_a_named_source_column_must_be_present_in_the_batch_and_each_row() -> None:
    """A typo cannot admit an unexplained split, while a supplied null is still a value."""
    bar = PRICE | {"prev_close": 321.66, "split_ratio": 2}
    mapping = PRICE_MAP + "  prev_close: prev_close\n  split_ratio: split_rato\n"
    seen = bar | {"split_rato": None}
    missing = "mapped_column_missing:'split_rato':split_ratio"
    with storage.memory() as connection:
        with pytest.raises(ValueError, match=missing):
            observation_forms.mapped_rows(
                connection, "external_price", mapping, [bar], sessions=US_JULY_23
            )
        accepted, refused = observation_forms.mapped_rows(
            connection, "external_price", mapping, [bar, seen], sessions=US_JULY_23
        )
    assert refused == {missing: 1}
    assert accepted["split_ratio"].to_pylist() == [None]


@pytest.mark.proves("data_layer.proposed_observations_map_without_admission")
def test_a_session_in_canada_does_not_open_the_us_market() -> None:
    """The Canadian holiday calendar cannot admit a bar from the closed US market."""
    july_third = date(2026, 7, 3)
    canada = PRICE | {
        "market": "CA",
        "date": july_third,
        "public_at": "2026-07-03T16:00:00-04:00",
        "fetched_at": "2026-07-03T21:00:00Z",
        "source_id": "SHOP:CA",
    }
    us = canada | {"market": "US", "source_id": "AAPL:US", "subject_id": str(uuid.UUID(int=2))}
    with storage.memory() as connection:
        accepted, refused = observation_forms.mapped_rows(
            connection,
            "external_price",
            PRICE_MAP,
            [canada, us],
            sessions=observation_forms.MarketSessions("CA", frozenset({july_third})),
        )
        closed, us_refused = observation_forms.mapped_rows(
            connection,
            "external_price",
            PRICE_MAP,
            [canada, us],
            sessions=observation_forms.MarketSessions("US", frozenset({date(2026, 7, 2)})),
        )
    assert refused == {"market_mismatch:US:CA": 1}
    assert accepted["source_id"].to_pylist() == ["SHOP:CA"]
    assert not closed.num_rows and us_refused == {"market_mismatch:CA:US": 1, "no_session": 1}


@pytest.mark.proves("data_layer.proposed_observations_map_without_admission")
def test_date_only_availability_keeps_distinct_revisions_and_canonical_values() -> None:
    """A date-only observation does not enter the day early or erase its earlier version."""
    price = PRICE | {"public_basis": "source_date", "public_at": "2026-07-23"}
    altered = price | {
        "close": 321.8,
        "revision": "2026-07-25",
        "fetched_at": "2026-07-25T14:00:00Z",
    }
    alias = {f"source_{column}": value for column, value in price.items()} | {
        "source_provider": "second source",
        "source_source_id": "AAPL:US",
    }
    mapping = "zone: America/New_York\n" + PRICE_MAP
    altered_map = "zone: America/New_York\nunit: currency_per_share\ncolumns:\n" + "".join(
        f"  {column}: source_{column}\n" for column in price
    )
    with storage.memory() as connection:
        rows, refused = observation_forms.mapped_rows(
            connection, "external_price", mapping, [price, altered], sessions=US_JULY_23
        )
        other, other_refused = observation_forms.mapped_rows(
            connection, "external_price", altered_map, [alias], sessions=US_JULY_23
        )
        early = price | {"fetched_at": "2026-07-23T17:00:00-04:00"}
        seen, early_refused = observation_forms.mapped_rows(
            connection, "external_price", mapping, [early], sessions=US_JULY_23
        )
    assert refused == other_refused == {}
    assert rows["close"].to_pylist() == [321.66, 321.8]
    assert rows["revision"].to_pylist() == ["2026-07-24", "2026-07-25"]
    assert rows["public_at"].to_pylist()[0] == datetime(2026, 7, 24, 4, tzinfo=UTC)
    assert rows["public_basis"].to_pylist() == ["source_date", "source_date"]
    assert early_refused == {}
    assert seen["public_at"].to_pylist() == [datetime(2026, 7, 23, 21, tzinfo=UTC)]
    assert seen["public_basis"].to_pylist() == ["first_seen"]
    declared = world_tables.proposed("external_price").declared
    assert declared is not None
    shared = [name for name, column in declared.columns.items() if column.compared]
    assert rows.select(shared).slice(0, 1).equals(other.select(shared))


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
    """A correction leaves one current value in the writer's session and in the reader's that was
    open before the table was made; each cutoff has the value known by then."""
    with HostLog.open(root) as log, closing(open_store_fixture(root, log)) as port:
        reader = reading.reading_session(root, log=False, owner=port.session)
        with closing(reader):
            assert forms(reader) == []
            assert admit(port, "filing_notice", notice("a")).rows == 1
            assert forms(reader) == forms(port.lake) == [("a", "10-K")]
            admit(port, "filing_notice", notice("a", fetched=21, form="10-K/A"))
            for session in (reader, port.lake):
                assert forms(session) == [("a", "10-K/A")]
                assert forms(session, f"filing_notice_asof({_us(_at(5))})") == [("a", "10-K")]
                assert forms(session, f"filing_notice_asof({_us(_at(4))})") == []
                assert len(forms(session, "filing_notice_versions")) == 2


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
