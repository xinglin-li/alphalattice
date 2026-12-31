"""Factor values on a real catalog: one row on the machine, a choice a workspace, one commit."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, date, datetime, timedelta

import pyarrow as pa
import pytest

from alphalattice.foundation.data_layer import create_data_root, inputs
from alphalattice.foundation.data_layer import store as storeport
from alphalattice.foundation.data_layer.array_uses import RELEASED
from alphalattice.foundation.data_layer.log import HostLog, define_in
from alphalattice.foundation.data_layer.store import CHOICES, Published, feature_table
from alphalattice.foundation.feature_engine.storage.lake_values import (
    BUILT,
    RECEIPTS,
    PartRows,
    builds,
    end_parts,
    publish,
    receipts,
    rows_apart,
    standing,
    told_after,
    unrecorded,
)
from tests._support.frozen_inputs import keep_frozen
from tests._support.history_fixtures import open_store_fixture

TEST_SOURCE = "src/alphalattice/foundation/feature_engine/storage/lake_values.py"
PART = "blake3:" + "a" * 64
ADDED = "blake3:" + "b" * 64
NAMES = [str(uuid.UUID(int=at)) for at in (7, 8)]
DAYS = [date(2023, 12, 29), date(2024, 1, 2)]


@pytest.fixture
def port(tmp_path):
    """A new data root's open store."""
    create_data_root(tmp_path / "data")
    with HostLog.open(tmp_path / "data") as log:
        opened = open_store_fixture(tmp_path / "data", log)
        yield opened
        opened.close()


def rows(value: float = 1.0, *, factor: str = "momentum", moved: str = "") -> pa.Table:
    """Both names' rows on both days; `moved` gives the first name's rows other sources."""
    keys = [(name, day) for name in NAMES for day in DAYS]
    names = [f"{name}{day}{moved if name == NAMES[0] else ''}" for name, day in keys]
    return pa.table(
        {
            "listing_id": [name for name, _ in keys],
            "session_date": [day for _, day in keys],
            "input_digest": names,
            "row_hash": [f"{name}={value}" for name in names],
            "cutoff_set_hash": ["c"] * len(keys),
            factor: [value] * len(keys),
        }
    )


def read_from(raw: str = "raw") -> pa.Table:
    """The receipts of a build of both names: what it read, and a span with no value."""
    spans = {"factor_id": "momentum", "reason": "insufficient_history"}
    spans |= {"first_session": DAYS[0], "last_session": DAYS[0]}
    told = {"part": PART, "first_session": DAYS[0], "last_session": DAYS[1]}
    told |= dict.fromkeys(
        ("action_set_hash", "market_reference_revision", "coverage", "idempotency_key"), "{}"
    )
    told |= {"receipt_hash": raw, "raw_input_hash": raw, "ineligible": [spans]}
    told |= {"factor_ids": None, "cutoffs": [{"cutoff_set_hash": "c", "input_cutoffs_json": "{}"}]}
    return pa.Table.from_pylist([told | {"listing_id": name} for name in NAMES], RECEIPTS)


def build(port, workspace, value=1.0, *, began_us=1, **changed) -> Published:
    """One build of the part."""
    parts = [PartRows(PART, rows(value, **changed))]
    return publish(port, workspace, parts, read_from(f"raw{began_us}"), began_us=began_us)


def read(port, workspace, part=PART, factor="momentum", absent=()) -> list[float]:
    """The factor as the workspace reads it, by name and day."""
    found = port.lake.execute(
        standing(part, [factor], absent) + " ORDER BY c.listing_id, c.session_date",
        [workspace, part],
    ).fetchall()
    return [row[-1] for row in found]


@pytest.mark.proves("feature_engine.a_value_stands_once_and_a_workspace_chooses_it")
def test_two_workspaces_share_the_rows_whose_sources_were_the_same(port):
    """The second writes only what differs, and reads what stands and not what it worked out."""
    assert build(port, "w1") == Published(written=4, taken=0, chosen=4)
    assert build(port, "w2", 1.0000000001) == Published(written=0, taken=4, chosen=4)
    assert build(port, "w3", 3.0, moved="corrected") == Published(2, 2, 4)
    assert [read(port, name) for name in ("w1", "w2", "w3")] == [
        [1.0] * 4,
        [1.0] * 4,
        [3.0, 3.0, 1.0, 1.0],
    ]


@pytest.mark.proves("feature_engine.a_value_stands_once_and_a_workspace_chooses_it")
def test_a_correction_moves_the_choice_and_leaves_the_value(port):
    """What was chosen before stands beside it, and a build that changes nothing chooses nothing."""
    build(port, "w1")
    build(port, "w2")
    assert build(port, "w1", 2.0, moved="corrected") == Published(2, 2, 2)
    assert build(port, "w1", 2.0, moved="corrected") == Published(0, 4, 0)
    assert read(port, "w1") == [2.0, 2.0, 1.0, 1.0]
    assert read(port, "w2") == [1.0] * 4


@pytest.mark.proves("feature_engine.a_value_stands_once_and_a_workspace_chooses_it")
def test_a_part_that_joins_writes_no_row_of_another(port):
    """A catalog that gains a factor gains a part with rows of its own."""
    build(port, "w1")
    parts = [PartRows(PART, rows()), PartRows(ADDED, rows(5.0, factor="quality"))]
    assert publish(port, "w1", parts, read_from(), began_us=2) == Published(
        written=4, taken=4, chosen=4
    )
    assert read(port, "w1", ADDED, "quality") == [5.0] * 4


@pytest.mark.proves("feature_engine.a_build_counts_once_its_event_stands")
def test_a_build_the_log_lacks_changes_nothing_that_is_read(port, monkeypatch):
    """A process that stops between the commit and the log leaves what stood before it to read,
    and the next start's repair makes the build count, with what its rows came to."""
    build(port, "w1")
    with monkeypatch.context() as stop:
        stop.setattr(storeport, "repair", lambda *_, **__: (_ for _ in ()).throw(KeyboardInterrupt))
        with pytest.raises(KeyboardInterrupt):
            build(port, "w1", 2.0, moved="corrected")
    absent = unrecorded(port.lake, port.log.read)
    assert read(port, "w1", absent=absent) == [1.0] * 4
    storeport.repair(port.log, port.lake)
    assert unrecorded(port.lake, port.log.read) == ()
    assert read(port, "w1") == [2.0, 2.0, 1.0, 1.0]
    told = port.log.read("SELECT event_id, attrs FROM event WHERE type = ? ORDER BY seq", (BUILT,))
    assert told[-1][0] in absent
    assert {"written": 2, "taken": 2, "chosen": 2}.items() <= json.loads(told[-1][1]).items()


@pytest.mark.proves("feature_engine.a_build_counts_once_its_event_stands")
def test_what_a_build_read_is_found_by_when_it_began_and_the_days_it_wrote(port):
    """The builds a moment knew, the newest first, each with its receipts as they were given, held
    for the workspace, and for one that reads a row they wrote; a day none wrote has none."""
    build(port, "w1", began_us=5)
    build(port, "w1", 2.0, moved="corrected", began_us=9)
    build(port, "w2", began_us=7)
    asked = {"first": DAYS[1], "last": DAYS[1]}
    known = [builds(port.log.read, "w1", by_us=us, **asked) for us in (4, 5, 9)]
    assert [[one.began_us for one in found] for found in known] == [[], [5], [9, 5]]
    given = receipts(port.root, port.log.read, known[2])
    assert given.column("began_us").to_pylist() == [9, 9, 5, 5]
    assert given.drop_columns("began_us").slice(2).equals(read_from("raw5"))
    assert builds(port.log.read, "w1", first=date(2024, 1, 3), last=date.max, by_us=9) == []
    held = "SELECT count(*) FROM live_ref WHERE root_kind = 'workspace' AND root_id = ?"
    assert [port.log.read(held, (name,))[0][0] for name in ("w1", "w2")] == [2, 2]


@pytest.mark.proves("feature_engine.a_build_counts_once_its_event_stands")
def test_a_build_that_fails_leaves_no_row_and_no_event(port):
    """A second part that cannot be written takes the first with it."""
    build(port, "w1")
    broken = rows(9.0, factor="quality", moved="x").set_column(0, "listing_id", [["no id"] * 4])
    parts = [PartRows(PART, rows(2.0, moved="x")), PartRows(ADDED, broken)]
    with pytest.raises(Exception, match="no id"):
        publish(port, "w1", parts, read_from("lost"), began_us=2)
    assert read(port, "w1") == [1.0] * 4
    asked = {"first": DAYS[0], "last": DAYS[1]}
    assert [one.began_us for one in builds(port.log.read, "w1", by_us=2, **asked)] == [1]
    assert build(port, "w1", 2.0, moved="x") == Published(2, 2, 2)


def stands(port, table) -> int:
    """How many rows a derived table holds."""
    return port.lake.execute(f"SELECT count(*) FROM lake.derived.{table}").fetchall()[0][0]


def left(port, days) -> tuple[int, int, int]:
    """What the clean-up `days` from now removes, and the choices and value rows it leaves."""
    gone = port.let_go_replaced(datetime.now(UTC) + timedelta(days=days))
    return gone, stands(port, CHOICES), stands(port, feature_table(PART))


@pytest.mark.proves("feature_engine.a_replaced_value_goes_once_nobody_names_it")
def test_a_replaced_row_goes_after_a_week_unless_another_workspace_reads_it(port):
    """The first name's old rows go with the last workspace that read them, and a second look
    finds nothing."""
    for name in ("w1", "w2"):
        build(port, name)
    build(port, "w1", 2.0, moved="corrected", began_us=2)
    assert left(port, 6) == (0, 10, 6)
    assert left(port, 8) == (2, 8, 6)
    build(port, "w2", 2.0, moved="corrected", began_us=3)
    assert left(port, 8) == (2, 8, 4)
    assert left(port, 8) == (0, 8, 4)
    assert [read(port, name) for name in ("w1", "w2")] == [[2.0, 2.0, 1.0, 1.0]] * 2


@pytest.mark.proves("feature_engine.a_replaced_value_goes_once_nobody_names_it")
def test_a_part_a_catalog_holds_no_more_goes_as_a_replaced_row_does(port):
    """Until the log knows of its end it is still read, and the other part is untouched."""
    parts = [PartRows(PART, rows()), PartRows(ADDED, rows(5.0, factor="quality"))]
    publish(port, "w1", parts, read_from(), began_us=1)
    before = port.log.read("SELECT max(recorded_us) FROM event")[0][0]
    assert end_parts(port, "w1", [PART], listings=NAMES[:1]) == 2
    assert read(port, "w1", ADDED, "quality") == [5.0, 5.0]
    assert read(port, "w1") == [1.0] * 4
    assert end_parts(port, "w1", [PART], listings=NAMES[1:]) == 2
    assert read(port, "w1", ADDED, "quality") == []
    assert read(port, "w1", ADDED, "quality", told_after(port.log.read, before)) == [5.0] * 4
    assert left(port, 8) == (4, 4, 4)
    assert stands(port, feature_table(ADDED)) == 0


@pytest.mark.proves("feature_engine.a_replaced_value_goes_once_nobody_names_it")
def test_what_a_research_input_was_frozen_with_stays_while_it_is_held(port, tmp_path):
    """Its moment is its Panel's hour, when the build of its rows began and was not done: a row
    replaced between it and when the input was kept is read, and goes once the input is let go. One
    that nothing dates holds all its workspace has."""
    build(port, "w1")
    build(port, "w1", 2.0, moved="first", began_us=2)
    build(port, "w1", 3.0, moved="second", began_us=4)
    spec = {"work": False, "subject": "artifact", "required": [], "text": "none", "durable": False}
    with port.log.unit() as con:
        define_in(port.log, con, "event_type", RELEASED, "Let go.", spec, workspace=None)

    def let_go(digit):
        held = "SELECT artifact_id FROM artifact WHERE content_digest = ?"
        ((artifact,),) = port.log.read(held, (f"blake3:{digit * 64}",))
        port.log.record(RELEASED, ("artifact", artifact), workspace="w1")

    keep_frozen(port.root, port.log, ("w1", tmp_path / "w1"), "2", None)
    assert left(port, 8) == (0, 8, 8)
    keep_frozen(port.root, port.log, ("w1", tmp_path / "w1"), "1", 2)
    let_go("2")
    ((whose, _, moment),) = inputs.moments(port.root, port.log.read)
    assert (whose, moment) == ("w1", 2)
    assert left(port, 8) == (2, 6, 6)
    assert read(port, "w1", absent=inputs.factors_unread(port.log.read, moment)) == [
        2.0,
        2.0,
        1.0,
        1.0,
    ]
    let_go("1")
    assert left(port, 8) == (2, 4, 4)
    assert read(port, "w1") == [3.0, 3.0, 1.0, 1.0]


@pytest.mark.proves("feature_engine.a_sample_of_taken_rows_is_held_to_what_was_worked_out")
@pytest.mark.parametrize(
    ("came", "apart"),
    [
        pytest.param(1.0 + 1e-10, 0, id="the-last-bits"),
        pytest.param(1.0 + 1e-8, 4, id="another-value"),
        pytest.param(float("nan"), 4, id="no-value"),
    ],
)
def test_rows_a_build_takes_are_held_to_its_own_once_a_month(port, came, apart):
    """Each row past the bound is told with both values, until a later sample holds."""
    build(port, "w1")
    build(port, "w2", came)
    found = rows_apart(port.log.read, "w2")
    assert [(row["listing"], row["session"]) for row in found] == [
        (name, str(day)) for day in reversed(DAYS) for name in NAMES
    ][:apart]
    assert {(row["stored"], row["worked_out"], row["factors"]) for row in found} <= {
        ("1.0", repr(came), 1)
    }
    build(port, "w2", began_us=2)
    assert rows_apart(port.log.read, "w2") == found
    build(port, "w2", began_us=int(timedelta(days=40) / timedelta(microseconds=1)))
    assert rows_apart(port.log.read, "w2") == []
