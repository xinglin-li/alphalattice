"""What a backup's events say of themselves before any log is asked."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest
from pyarrow import parquet

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import carried_record

pytestmark = pytest.mark.proves("data_layer.a_backups_events_are_known_before_they_are_written")
TEST_SOURCE = "src/alphalattice/foundation/data_layer/carried_record.py"


def left(folder: Path, *rows: dict[str, Any]) -> Path:
    """The folder of a restore with these events, each in a month of its own, the last first."""
    (folder / carried_record.TABLE).mkdir(parents=True)
    for seq, row in enumerate(rows):
        table = pa.table({"seq": [seq], "event": [json.dumps(row)]})
        month = folder / carried_record.TABLE / f"2026-{12 - seq}.parquet"
        parquet.write_table(table, month)
    return folder


def event(name: str, cause: str | None = None, kind: str = "trial") -> dict[str, Any]:
    """As much of an event as its own folder is asked about."""
    return {"event_id": name, "type": kind, "cause": cause}


def test_a_form_of_a_newer_product_is_refused_by_name() -> None:
    """Its rows could be read as something they do not say."""
    carried_record.known_form(carried_record.FORMAT)
    with pytest.raises(DataError, match=r"alphalattice\.record\.v2") as why:
        carried_record.known_form("alphalattice.record.v2")
    assert why.value.failure.code == "data_layer.backup_record_newer"


def test_an_event_of_a_kind_no_backup_carries_is_refused_by_name(tmp_path: Path) -> None:
    """A newer product may carry a kind more, and this one would leave it out in silence."""
    folder = left(tmp_path / "record", event("one"), event("two", kind="lesson.of.later"))
    with pytest.raises(DataError, match=r"lesson\.of\.later") as why:
        carried_record.without_cause(folder)
    assert why.value.failure.code == "data_layer.backup_record_newer"


def test_an_event_is_named_only_where_its_cause_is_not_in_the_backup(tmp_path: Path) -> None:
    """Whatever month the cause was kept in."""
    rows = (event("asked"), event("tried", "asked"), event("ended", "another"))
    folder = left(tmp_path / "record", *rows)
    assert carried_record.without_cause(folder) == ["ended"]


def test_events_kept_by_month_are_read_in_the_order_they_were_written(tmp_path: Path) -> None:
    """A month's file is named before the one of an event written earlier."""
    names = ("first", "second", "third")
    folder = left(tmp_path / "record", *(event(name, "another") for name in names))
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
