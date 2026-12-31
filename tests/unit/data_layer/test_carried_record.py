"""What a backup's events say of themselves before any log is asked."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pytest
from pyarrow import parquet

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import carried_record
from alphalattice.foundation.data_layer.history_forward_record import BOOK

pytestmark = pytest.mark.proves("data_layer.a_backups_events_are_known_before_they_are_written")
TEST_SOURCE = "src/alphalattice/foundation/data_layer/carried_record.py"


@pytest.fixture
def left(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Read each fixture's single Parquet file without PyArrow's database integrations."""

    def read_month(path: Path) -> pa.Table:
        with parquet.ParquetFile(path) as month:
            return month.read()

    monkeypatch.setattr(carried_record, "parquet", SimpleNamespace(read_table=read_month))

    def months(*rows: dict[str, Any]) -> Path:
        folder = tmp_path / "record"
        (folder / carried_record.TABLE).mkdir(parents=True)
        for seq, row in enumerate(rows):
            table = pa.table({"seq": [seq], "event": [json.dumps(row)]})
            month = folder / carried_record.TABLE / f"2026-{12 - seq}.parquet"
            parquet.write_table(table, month)
        return folder

    return months


def event(name: str, cause: str | None = None, kind: str = "trial") -> dict[str, Any]:
    """As much of an event as its own folder is asked about."""
    return {"event_id": name, "type": kind, "cause": cause}


def test_a_form_of_a_newer_product_is_refused_by_name() -> None:
    """Its rows could be read as something they do not say."""
    carried_record.known_form(carried_record.FORMAT)
    with pytest.raises(DataError, match=r"alphalattice\.record\.v2") as why:
        carried_record.known_form("alphalattice.record.v2")
    assert why.value.failure.code == "data_layer.backup_record_newer"


def test_an_event_of_a_kind_no_backup_carries_is_refused_by_name(left) -> None:
    """A newer product may carry a kind more, and this one would leave it out in silence."""
    folder = left(event("one"), event("two", kind="lesson.of.later"))
    with pytest.raises(DataError, match=r"lesson\.of\.later") as why:
        carried_record.without_cause(folder)
    assert why.value.failure.code == "data_layer.backup_record_newer"


def test_an_event_is_named_only_where_its_cause_is_not_in_the_backup(left) -> None:
    """Whatever month the cause was kept in."""
    rows = (event("asked"), event("tried", "asked"), event("ended", "another"))
    folder = left(*rows)
    assert carried_record.without_cause(folder) == ["ended"]


def test_an_event_that_names_one_no_backup_carries_is_left_out(left) -> None:
    """Its place there is another event's here: a text let go would take a neighbour's with it."""
    let_go = [event(name, kind="record.forgotten") for name in ("first", "second", "third")]
    rows = [
        event("told"),
        let_go[0] | {"place": "told"},
        let_go[1] | {"place": "an agent's own step"},
        let_go[2] | {"place": None},
    ]
    folder = left(*rows)
    assert [row["event_id"] for row in carried_record._left(folder)] == ["told", "first"]


def test_events_kept_by_month_are_read_in_the_order_they_were_written(left) -> None:
    """A month's file is named before the one of an event written earlier."""
    names = ("first", "second", "third")
    folder = left(*(event(name, "another") for name in names))
    assert carried_record.without_cause(folder) == list(names)


@pytest.mark.parametrize(
    ("kind", "name", "own"),
    [
        pytest.param("trial.registered", None, True, id="a-try"),
        pytest.param("definition.registered", "w/filings/NASDAQ-100", True, id="its-list"),
        pytest.param("definition.registered", "other/filings/NASDAQ-100", False, id="another-s"),
        pytest.param("definition.registered", "strategy-file", False, id="every-log-has-it"),
    ],
)
def test_a_definition_every_log_has_is_no_record_of_a_workspace(kind, name, own) -> None:
    """A backup of a workspace nothing was tried in holds no record, whatever the log defines."""
    row = {"type": kind, "attrs": json.dumps({"name": name})}
    assert carried_record._own(row, "w") is own


def test_a_thing_is_counted_once_however_often_it_is_said() -> None:
    """A direction said again is one; a book of a day is a forward day, and any other forecast a
    forecast; a question nobody answered is no answer; each lesson of a subject is its own."""

    def row(kind: str, subject: str, name: str, **attrs: Any) -> dict[str, Any]:
        return event(name, kind=kind) | {"subject_id": subject, "attrs": json.dumps(attrs)}

    rows = [
        row("direction.kept", "costs", "one"),
        row("direction.kept", "costs", "two"),
        row("prediction.registered", "book", "three", target={"kind": BOOK}),
        row("prediction.registered", "call", "four", target={"kind": "price"}),
        row("person.question", "asked", "five", state="ASKED"),
        row("person.question", "said", "six", state="ANSWERED"),
        row("lesson.recorded", "goal", "seven"),
        row("lesson.recorded", "goal", "eight"),
        row("tag.added", "goal", "nine"),
    ]
    assert carried_record.counted(rows) == {
        "answers": 1,
        "directions": 1,
        "forecasts": 1,
        "forward_days": 1,
        "lessons": 2,
    }


@pytest.mark.parametrize(
    ("task", "admitted_us", "goal", "before"),
    [
        ("early", 0, "goal", "note"),
        ("early", 0, None, "goal"),
        ("late", 99, None, "day"),
        ("late", 99, "goal", "day"),
        ("last", 99, None, None),
    ],
    ids=[
        "after its goal",
        "at its own time",
        "before what names it",
        "before what names it, for a goal",
        "after all",
    ],
)
def test_a_task_comes_back_among_the_events_of_its_time(
    task: str, admitted_us: int, goal: str | None, before: str | None
) -> None:
    """Whatever moment a clock gave it, it stands after its goal and before what names it. A goal
    revised later is set again, and was that Task's goal from its first setting."""
    names = ("goal", "note", "day", "again")
    kinds = ("goal.set", "agent.activity", "day.concluded", "goal.set")
    said = [
        event(name, kind=kind)
        | {"recorded_us": at, "subject_kind": "goal", "subject_id": name, "attrs": "{}"}
        for at, (name, kind) in enumerate(zip(names, kinds, strict=True), start=1)
    ]
    said[2] |= {"subject_kind": "task", "subject_id": "late"}
    said[3] |= {"subject_id": "goal"}
    wrote: list[str | None] = []
    beside = carried_record.Beside(task, admitted_us, goal, lambda: wrote.append(task))
    for row in carried_record.Merged(said, [beside]):
        wrote.append(row["event_id"])
    assert [*wrote, None][wrote.index(task) + 1] == before
