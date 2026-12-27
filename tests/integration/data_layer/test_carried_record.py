"""A workspace's record carried from one machine's log to another's."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest
from pyarrow import parquet

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import carried_record, history
from alphalattice.foundation.data_layer import history_file_tries as tries
from alphalattice.foundation.data_layer import log as host_log
from alphalattice.foundation.data_layer.history_file_results import file_result, record_result
from alphalattice.foundation.data_layer.log import HostLog, uuid7, verify_whole
from alphalattice.kernel.clock import wall_time_ns
from tests._support.history_fixtures import FILE_ENTRY as ENTRY
from tests.integration.data_layer.test_history_file_results import AGENT, RESULT

pytestmark = pytest.mark.proves("data_layer.a_carried_record_says_what_it_said")
TEST_SOURCE = "src/alphalattice/foundation/data_layer/carried_record.py"
LISTS = f"{carried_record.FOLDER.as_posix()}/{carried_record.TABLE}"


@contextmanager
def host(root: Path, workspace: str = "w1") -> Iterator[HostLog]:
    """A Host's log on a data root, as a workspace opens it."""
    folder = root.parent / workspace
    folder.mkdir(exist_ok=True)
    with history.own_root(root):
        history.open_history(workspace, workspace, folder, root=root)
        try:
            opened = history.opened_log()
            assert opened is not None
            yield opened[0]
        finally:
            history.release_history()


def begun(log: HostLog, name: str, workspace: str = "w1", **said: Any) -> str:
    """A file of this name entered and started: its trial."""
    entry = replace(ENTRY, file=f"blake3:{name}", label=name, **said)
    trial = tries.enter(log, workspace, entry, actor=AGENT).trial_id
    under = {"judge": entry.judge, "costs": entry.costs}
    tries.start(log, workspace, trial, entry.file, **under, actor=AGENT)
    return trial


def left(folder: Path, months: list[tuple[str, pa.Table]]) -> Path:
    """The folder of a restored workspace with these months of its record."""
    (folder / LISTS).mkdir(parents=True)
    for month, rows in months:
        parquet.write_table(rows, folder / LISTS / f"{month}.parquet")
    return folder


def said(table: pa.Table) -> list[dict[str, Any]]:
    """The events of a month."""
    return [json.loads(one) for one in table["event"].to_pylist()]


def told(rows: list[dict[str, Any]]) -> pa.Table:
    """A month of these events."""
    return pa.Table.from_pylist([{"seq": row["seq"], "event": json.dumps(row)} for row in rows])


def events(root: Path) -> dict[str, dict[str, Any]]:
    """What a backup of `w1` would keep now, by event, but for its place in that log."""
    found = carried_record.read(root, "w1")
    assert found is not None
    rows = [row for _, table in found[1] for row in said(table)]
    assert found[0] == {"format": carried_record.FORMAT, "events": len(rows)}
    for row in rows:
        row["attrs"] = {k: v for k, v in json.loads(row["attrs"]).items() if k != "definition_ids"}
        del row["seq"]
    return {row["event_id"]: row for row in rows}


@pytest.fixture
def kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[Path, list[tuple[str, pa.Table]], list[str]]:
    """A log on which `w1` asked a question, judged a file for it and has another still running:
    its data root, its months and the two tries. Its clock is a day ahead of the other logs'."""
    root = tmp_path / "first" / "data"
    root.parent.mkdir()
    with monkeypatch.context() as ahead, host(root) as log:
        ahead.setattr(host_log, "wall_time_ns", lambda: wall_time_ns() + 86_400 * 10**9)
        goal, attrs = uuid7(), {"title": "Do they go on?", "sentence": "Do winners go on?"}
        log.record("goal.set", ("goal", goal), attrs, workspace="w1")
        judged = begun(log, "judged", goal=goal)
        record_result(log, "w1", judged, RESULT, actor=AGENT)
        running = begun(log, "running", parent=judged, change="It holds fewer names.")
        log.flush()
        found = carried_record.read(root, "w1")
    assert found is not None
    return root, found[1], [judged, running]


def test_an_empty_log_says_what_the_old_one_said(tmp_path: Path, kept: Any) -> None:
    """Every event with its id, times, text and cause; written once however often it is opened;
    and the try that was running goes on by the entry it had. The tries it brought are known as
    begun elsewhere, though no event before them has a later time; one begun here since is not."""
    old, months, (judged, running) = kept
    new = tmp_path / "second" / "data"
    folder = left(new.parent / "w1", months)

    with host(new) as log:
        first = carried_record.admit(folder)
        left(folder, months)
        again = carried_record.admit(folder)
        log.flush()
        held = file_result(log, judged)
        started = "SELECT seq FROM event WHERE subject_id = ? AND phase = 'started'"
        ended = log.read("SELECT cause_seq FROM event WHERE phase = 'completed' AND type = 'trial'")
        assert [tuple(row) for row in ended] == [tuple(log.read(started, (judged,))[0])]
        assert begun(log, "running") == running
        tried = (judged, running, begun(log, "its own"))
        elsewhere = [carried_record.begun_elsewhere(log, one) for one in tried]
        before = "SELECT recorded_us FROM event WHERE subject_id = ? AND phase = 'started'"
        later = f"SELECT 1 FROM event WHERE recorded_us > ({before}) AND seq < ({started})"
        assert elsewhere == [True, True, False] and not log.read(later, (judged, judged))
        with log.reading() as con:
            assert verify_whole(con)

    assert first is not None and first > 10 and again == 0
    assert carried_record.read(tmp_path / "a computer with no log", "w1") is None
    assert not (folder / carried_record.FOLDER).exists()
    assert held is not None and held[:5] == (RESULT.scorecard, 0.031, 0.012, 1, 2)
    was, now = events(old), events(new)
    assert {key: now[key] for key in was if key in now} == {k: was[k] for k in was if k in now}
    assert carried_record.BROUGHT not in {row["type"] for row in now.values()}
    lacking = {was[key]["type"] for key in was.keys() - now.keys()}
    assert lacking <= {"definition.registered"}  # one this log's own open had registered


def test_a_log_with_tries_of_its_own_gives_the_names_its_own_ids(tmp_path: Path, kept: Any) -> None:
    """There the method and the list have other ids, so a recipe has another key: the same file
    entered again is still the try that stands."""
    _, months, (judged, _) = kept
    new = tmp_path / "second" / "data"
    folder = left(new.parent / "w1", months)
    key = "SELECT recipe_key FROM trial WHERE trial_id = ?"
    with host(new, "w2") as log:
        own = begun(log, "judged", "w2")
        log.flush()

    with host(new) as log:
        carried_record.admit(folder)
        same = tries.enter(log, "w1", replace(ENTRY, file="blake3:judged"), actor=AGENT)
        recipes = [log.read(key, (one,))[0][0] for one in (judged, own)]

    was = next(row for _, t in months for row in said(t) if row["type"] == "recipe.defined")
    assert same.trial_id == judged
    assert recipes[0] == recipes[1] != json.loads(was["attrs"])["recipe_key"]


@pytest.mark.parametrize("at", ["restore", "open"])
def test_another_content_is_refused_before_anything_is_written(
    tmp_path: Path, kept: Any, at: str
) -> None:
    """An event this log holds otherwise, by the last of a backup's events."""
    old, months, _ = kept
    changed = []
    for month, table in months:
        rows = said(table)
        rows[-1] |= {"occurred_us": rows[-1]["occurred_us"] + 1}
        changed.append((month, told(rows)))
    folder = left(tmp_path / "again", changed)

    with host(old) as log:
        count = "SELECT count(*) FROM event"
        before = log.read(count)[0][0]
        ask = {
            "open": partial(carried_record.admit, folder),
            "restore": partial(carried_record.refuse_unfit, folder / carried_record.FOLDER, old),
        }[at]
        with pytest.raises(DataError) as refused:
            ask()
        assert log.read(count)[0][0] == before

    assert refused.value.failure.code == "data_layer.backup_record_conflict"
    assert (folder / LISTS).is_dir()
