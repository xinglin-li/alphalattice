"""Tests for the upgrade that brings an old workspace's own tables to the data root's."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
from collections import namedtuple
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pyarrow as pa
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.product_host.composition import entry, first_start
from alphalattice.control.product_host.composition.first_start import FirstStart
from alphalattice.control.product_host.composition.local_web_session import (
    LocalPortfolioWebSession,
)
from alphalattice.control.product_host.composition.research_workspace import named_workspace_id
from alphalattice.control.product_host.storage.backup import (
    WorkspaceBackupError,
    WorkspaceBackups,
    default_backup_root,
)
from alphalattice.control.product_host.upgrades import owed as owed_upgrade
from alphalattice.control.product_host.upgrades import store_move
from alphalattice.control.product_host.upgrades.owed import OwedUpgrade
from alphalattice.control.product_host.upgrades.store_move import StoreMove, owed
from alphalattice.control.workspace_runtime.database import (
    ASKED_NAMES_DATABASE_FILENAME,
    WorkspaceDatabase,
    open_workspace_database,
)
from alphalattice.control.workspace_runtime.writer_lease import WorkspaceWriterLease
from alphalattice.foundation.data_layer import (
    backup,
    carried_tables,
    history,
    root_return,
    told_move,
)
from alphalattice.foundation.data_layer import programs_using as file_users
from alphalattice.foundation.data_layer import store_move as data_move
from alphalattice.foundation.data_layer import upgrade as data_upgrade
from alphalattice.foundation.data_layer.backup import (
    backup_data_root,
    relocate_catalog,
    restore_data_root,
)
from alphalattice.foundation.data_layer.chain import digest
from alphalattice.foundation.data_layer.log import HostLog, attach
from alphalattice.foundation.data_layer.programs_using import programs_using
from alphalattice.foundation.data_layer.project import LATER_TABLES
from alphalattice.foundation.data_layer.root import SCHEMA_VERSION, UNMOVED, schema_text
from alphalattice.foundation.data_layer.root_return import RootReturnError
from alphalattice.foundation.data_layer.store import CHOICES
from alphalattice.foundation.data_layer.upgrade import Family
from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
from alphalattice.foundation.feature_engine.catalog.layer import FeatureCatalogLayer
from alphalattice.foundation.feature_engine.storage.lake_values import BUILT
from alphalattice.foundation.market_data_ops.storage import (
    listing_quality,
    listing_quality_move,
    market_snapshots,
    world,
    world_backup,
)
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.foundation.market_data_ops.storage.world_upgrade import BEFORE_THE_LAKE
from alphalattice.interface.local_application import cli
from alphalattice.kernel import storage
from alphalattice.kernel.files import ReplaceBlocked
from tests._support.old_stores import FACTOR_DAYS, QUALITY, TOLD, old_workspace

pytestmark = pytest.mark.proves("product_host.an_old_store_moves_whole_or_stands")
TEST_SOURCE = "src/alphalattice/control/product_host/upgrades/store_move.py"

if sys.platform == "win32":
    import _winapi


class Cut(BaseException):
    """The process ending: nothing after it runs, no refusal is written."""


LOG = "machine/log.sqlite"


def number(root: Path) -> int:
    """What a release reads before it opens a data root. Those before the move open 17 alone."""
    with closing(attach(root)) as log:
        ((found,),) = log.execute("PRAGMA user_version").fetchall()
    return int(found)


@pytest.fixture
def old(tmp_path: Path) -> Iterator[tuple[MarketDataRepository, str]]:
    """A workspace of an earlier release, on a log that release made."""
    made = old_workspace(tmp_path / "workspace")
    path = history.data_root() / LOG
    history.close_history()
    with closing(sqlite3.connect(path)) as log:
        log.execute(f"PRAGMA user_version = {UNMOVED}")
        for table in LATER_TABLES:
            log.execute(f"DROP TABLE {table}")
    yield made
    history.close_history()


def start(store: MarketDataRepository) -> StoreMove | None:
    """What a Host start of the workspace owes, its history open as the Host opens it first."""
    folder = store.path.parent
    if not history.recording():
        history.open_history(str(named_workspace_id(folder)), "old", folder)
    found = owed(history.data_root(), history.held(), store.path.parent)
    assert found is None or isinstance(found, StoreMove)
    return found


def asked(store: MarketDataRepository) -> StoreMove:
    """A start whose plan the person has acknowledged."""
    move = start(store)
    assert move is not None and move.plan is not None and move.state in {"PENDING", "ENDED"}
    move.admit(move.plan.plan_hash)
    return move


def old_table(store: MarketDataRepository) -> int:
    """How many rows the list's old table holds: a move leaves it, and the view that reads it, as
    the earlier release had them, in both stores."""
    named = (
        "SELECT count(*) FROM (SELECT table_name AS name FROM duckdb_tables()"
        " UNION ALL SELECT view_name FROM duckdb_views())"
        " WHERE name IN ('data_quality', 'quality_told')"
    )
    asked = WorkspaceDatabase(store.path.parent, filename=ASKED_NAMES_DATABASE_FILENAME)
    if asked.path.is_file():  # a backup gives a store without a price no file
        with asked.read_transaction(bind_relations=False) as connection:
            assert storage.first(connection.execute(named))[0]
    with store.database.read_transaction(bind_relations=False) as connection:
        assert storage.first(connection.execute(named))[0]
        counted = connection.execute("SELECT count(*) FROM data_quality")
        return int(storage.first(counted)[0])


def left_behind(store: MarketDataRepository) -> frozenset[str]:
    """What the workspace's record says a move left in it, where this data root has that move."""
    found: frozenset[str] = data_move.left(store.path.parent, history.held().read)
    return found


def moved(workspace_id: str) -> dict[str, str]:
    """What the new home says of the workspace's companies, by the reason."""
    port = history.store()
    assert port is not None
    with storage.cursor(port.lake) as cursor:
        rows = cursor.execute(
            "SELECT summary, judgement FROM listing_quality_latest WHERE workspace_id = ?",
            [workspace_id],
        ).fetchall()
    return dict(rows)


def listed(workspace_id: str) -> dict[str, int]:
    """How many events of the workspace's list the log has, by kind."""
    kinds = ", ".join(f"'{kind}'" for kind in TOLD)
    rows = history.held().read(
        f"SELECT type, count(*) FROM event WHERE workspace_id = ? AND type IN ({kinds})"
        " GROUP BY type",
        (workspace_id,),
    )
    return {str(kind): int(count) for kind, count in rows}


def factor_days(workspace_id: str) -> int:
    """How many days of the company's factor rows the workspace reads in the lake."""
    port = history.store()
    assert port is not None
    with storage.cursor(port.lake) as cursor:
        made = "SELECT count(*) FROM duckdb_tables() WHERE table_name = ?"
        if not storage.first(cursor.execute(made, [CHOICES]))[0]:
            return 0
        read = f"SELECT count(DISTINCT session_date) FROM lake.derived.{CHOICES}"
        found = cursor.execute(f"{read} WHERE workspace_id = ?", [workspace_id])
        return int(storage.first(found)[0])


def built(workspace_id: str) -> int:
    """How many builds of factor rows the workspace's log tells of."""
    said = "SELECT count(*) FROM event WHERE workspace_id = ? AND type = ?"
    ((found,),) = history.held().read(said, (workspace_id, BUILT))
    return int(found)


def later_tables() -> tuple[list[Any], list[Any]]:
    """What an earlier release's log lacks, with indexes and guards: here, and in a new log."""
    named = "SELECT name, sql FROM sqlite_schema WHERE tbl_name IN ({}) AND sql IS NOT NULL"
    named = named.format(", ".join(f"'{table}'" for table in LATER_TABLES)) + " ORDER BY name"
    with closing(sqlite3.connect(":memory:")) as new:
        new.executescript(schema_text("log.sql"))
        return [tuple(row) for row in history.held().read(named)], new.execute(named).fetchall()


IN_NO_BACKUP = {
    f"feature_panel.{one}" for one in ("activated", "files_checked", "moved", "published")
}
"""What no release's backup says of a Panel: which was in use, and how its snapshots stood."""
WHOLE = {why: state for state, why, _ in QUALITY.values()} | {"asked": "READY"}
"""Every judgement of the lists, and the one of the company asked about."""


def cut_at(owner: Any, name: str, when: str) -> Any:
    """The step, with the process ending before it does its work, or after."""
    name, _, part = name.partition(":")
    real = getattr(owner, name)
    if part:  # one of what the switch returns
        return lambda *said: real(*said)._replace(**{part: cut_at(real(*said), part, when)})

    def step(*args: Any, **kwargs: Any) -> Any:
        if when == "after":
            real(*args, **kwargs)
        raise Cut

    return step


@pytest.fixture
def backed_up(monkeypatch: pytest.MonkeyPatch) -> Iterator[pytest.MonkeyPatch]:
    """The upgrade's own backups answered for, where a case looks at none of them. Undone, they
    are real again."""
    with monkeypatch.context() as patch:
        # Nothing is ever written after it.
        machine = {"generation": "kept", "head": {"seq": sys.maxsize}}
        kept: dict[str, Any] = {"machine": machine, "workspaces": []}
        patch.setattr(WorkspaceBackups, "create", lambda *_, **__: None)
        patch.setattr(owed_upgrade, "backup_data_root", lambda root, _, **_options: root)
        for owner in (owed_upgrade, store_move):
            patch.setattr(owner, "verify_upgrade_backups", lambda *_, **__: kept)
        patch.setattr(store_move, "read_manifest", lambda _: kept["machine"])
        yield patch


STEPS = {
    "backup": (WorkspaceBackups, "create"),
    "carry": (listing_quality_move, "carry"),
    "proof": (listing_quality_move, "proof"),
    "take": (listing_quality_move, "take"),
    "told": (told_move, "tell"),
    "ready": (store_move, "switch:ready"),
    "switch": (store_move, "switch:take"),
    "settle": (StoreMove, "settle"),
    "mark": (data_upgrade, "mark_moved"),
}
"""What a run does in turn. The record that switches stands between `ready` and `switch`, in one
transaction with the `mark`; every family is taken in one snapshot, which `switch` ends."""


def cut_in_turn(
    store: MarketDataRepository,
    workspace_id: str,
    patches: pytest.MonkeyPatch,
    cuts: tuple[Any, ...],
) -> None:
    """The process ends at each of these steps, one start after another. Until the switch the old
    table is in use; after it the new home is, the lake's part before the log's. The old one is
    whole through all of it, and is recorded as left once all is taken."""
    for place, (step, when, begins) in enumerate(cuts):
        owner, name = STEPS[step]
        with patches.context() as patch:
            patch.setattr(owner, name.partition(":")[0], cut_at(owner, name, when))
            move = begins(store)
            assert move is not None and move.state == "RUNNING", (step, when)
            with pytest.raises(Cut):
                move.run()
        switched = step == "settle"
        assert old_table(store) == len(QUALITY), (step, when)
        assert ("data_quality" in left_behind(store)) == (switched and when == "after")
        taken = switched or (step, when) == ("switch", "after")
        between = step == "told" and ("switch", "before", start) in cuts[:place]
        assert moved(workspace_id) == (WHOLE if taken or between else {}), (step, when)
        marked = between or step in {"switch", "settle"}
        assert number(history.data_root()) == (SCHEMA_VERSION if marked else UNMOVED), (step, when)
        assert listed(workspace_id) == (TOLD if taken else {}), (step, when)
        assert factor_days(workspace_id) == (FACTOR_DAYS if taken or between else 0), (step, when)
        history.close_history()

    last = start(store)
    if last is not None:
        last.run()
    assert moved(workspace_id) == WHOLE and start(store) is None
    assert old_table(store) == len(QUALITY) and "data_quality" in left_behind(store)
    assert listed(workspace_id) == TOLD and factor_days(workspace_id) == FACTOR_DAYS
    taken = "SELECT attrs -> 'factor-rows' ->> 'rows_without_receipt' FROM event"
    ((alone,),) = history.held().read(f"{taken} WHERE attrs ->> 'kind' = 'taken'", ())
    assert alone == len(FeatureCatalogLayer.over(FeatureCatalog.load()).parts)
    given, new = later_tables()
    assert given == new and len(new) > len(LATER_TABLES)
    folder = store.path.parent / store_move.FOLDER
    assert [one.name for one in folder.rglob("*") if one.is_file()] == ["left.json"]
    ((told,),) = history.held().read(
        "SELECT attrs -> 'left' FROM event WHERE attrs ->> 'kind' = 'completed'", ()
    )
    said = json.loads(next(folder.glob("*/left.json")).read_text("utf-8"))
    assert said["left"]["data_quality"] >= len(QUALITY) and said["bytes"] > 0
    assert json.loads(told) == {
        "tables": len(said["left"]),
        "rows": sum(said["left"].values()),
        "bytes": said["bytes"],
    }


def test_a_move_cut_while_its_backups_are_made_goes_on_by_itself_and_is_whole(
    old: tuple[MarketDataRepository, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The person said yes once: that is recorded before the first backup, and asked for no more."""
    cuts = (("backup", "before", asked), ("backup", "after", start), ("carry", "before", start))
    cut_in_turn(*old, monkeypatch, cuts)


@pytest.mark.usefixtures("backed_up")
def test_a_move_cut_at_every_step_once_begun_goes_on_by_itself_and_is_whole(
    old: tuple[MarketDataRepository, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each state a stop can leave, once: before any other step is after the one it follows."""
    cuts = (
        ("carry", "after", asked),
        ("proof", "after", start),
        ("take", "after", start),
        ("told", "after", start),
        ("ready", "after", start),
        ("mark", "before", start),
        ("mark", "after", start),
        ("switch", "before", start),
        ("told", "after", start),
        ("switch", "after", start),
        ("settle", "before", start),
        ("settle", "after", start),
    )
    cut_in_turn(*old, monkeypatch, cuts)


@pytest.mark.usefixtures("backed_up")
def test_a_second_start_while_the_first_still_takes_is_refused_by_name(
    old: tuple[MarketDataRepository, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The workspace's one writer decides; the one refused takes nothing, and the next is whole."""
    store, workspace_id = old
    with monkeypatch.context() as patch:
        patch.setattr(store_move, "switch", cut_at(store_move, "switch:take", "before"))
        with pytest.raises(Cut):
            asked(store).run()
    history.close_history()
    second = start(store)
    assert second is not None and second.state == "RUNNING"
    with closing(WorkspaceWriterLease.acquire(store.path.parent)):
        with pytest.raises(RuntimeError, match="writer_already_owned"):
            second.run()
        assert (moved(workspace_id), listed(workspace_id)) == ({}, {})
    history.close_history()
    last = start(store)
    assert last is not None
    last.run()
    assert (moved(workspace_id), listed(workspace_id)) == (WHOLE, TOLD)


@contextmanager
def full(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A drive with five bytes free."""
    usage = namedtuple("usage", "total used free")
    with monkeypatch.context() as patch:
        patch.setattr(store_move.shutil, "disk_usage", lambda _: usage(1 << 40, 1 << 40, 5))
        yield


def test_too_little_room_is_said_with_its_number_before_a_byte_is_written(
    old: tuple[MarketDataRepository, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The plan says it and refuses its acknowledgement; once there is room the same yes begins."""
    store, _ = old
    with full(monkeypatch):
        move = start(store)
        assert move is not None and move.plan is not None
        shown: Any = move.view()["first_start"]
        assert "MiB free and needs" in shown["refusal"] and shown["room"][0]["free"] == 5
        with pytest.raises(DataError) as short:
            move.admit(move.plan.plan_hash)
    assert short.value.failure.code == "upgrade.backup_space"
    begun = "SELECT 1 FROM event WHERE json_extract(attrs, '$.kind') = 'started'"
    assert not history.held().read(begun)
    move.admit(move.plan.plan_hash)
    assert move.state == "RUNNING"


def test_the_plan_counts_the_results_a_backup_takes_from_the_data_root(
    old: tuple[MarketDataRepository, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A workspace's backup holds more than its folder: its room and its time are said with it,
    and the tables its strategies were judged on."""
    store, workspace_id = old

    def told() -> tuple[int, Any]:
        move = start(store)
        assert move is not None and move.plan is not None
        (counted,) = (row["bytes"] for row in move.plan.backups if row["kind"] == "workspace")
        return counted, move.view()["first_start"]

    bare, before = told()
    history.keep_array(packed=os.urandom(4_000_000), use="score")
    counted, after = told()
    kept = WorkspaceBackups(
        store.path.parent, workspace_id=workspace_id, root=tmp_path / "backups"
    ).create(reason="REQUEST")

    assert counted - bare >= 4_000_000
    assert counted >= sum(entry.size for entry in kept.entries) >= 4_000_000
    assert after["seconds"] > before["seconds"]
    needed = [sum(drive["needed"] for drive in one["room"]) for one in (before, after)]
    assert needed[1] - needed[0] >= 2 * 4_000_000  # once in each of the two backups
    monkeypatch.setattr(carried_tables, "bytes_at_most", lambda _, mine: {workspace_id: 7}[mine])
    assert told()[0] == counted + 7


@pytest.mark.usefixtures("backed_up")
def test_a_cut_run_that_finds_too_little_room_ends_by_name_and_waits_for_the_same_yes(
    old: tuple[MarketDataRepository, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """It is not taken up by itself: the page says why, and what is left to move needs."""
    store, workspace_id = old
    with monkeypatch.context() as patch:
        patch.setattr(*STEPS["carry"], cut_at(*STEPS["carry"], "before"))
        move = asked(store)
        with pytest.raises(Cut):
            move.run()
    history.close_history()
    with full(monkeypatch):
        cut = start(store)
        assert cut is not None and cut.state == "RUNNING"
        with pytest.raises(DataError):
            cut.run()
    assert cut.state == "ENDED"
    history.close_history()

    waits = start(store)
    assert waits is not None and waits.state == "ENDED" and "MiB free" in str(waits.failure)
    assert old_table(store) == len(QUALITY)
    told: Any = waits.view()
    assert told["next_requests"] and told["first_start"]["room"][0]["needed"] > 0
    assert waits.plan is not None
    owed_whole, owed_once_proved = (
        waits._room(waits.plan, frozenset(done))[0]["needed"] for done in ((), waits.plan.families)
    )
    assert owed_whole == 2 * owed_once_proved, "what is proved is still owed to the data root"
    asked(store).run()
    assert moved(workspace_id) == WHOLE and start(store) is None


@pytest.mark.parametrize("refusal", ["space", "workspace-backup"])
def test_room_gone_since_the_yes_ends_the_run_before_its_first_backup(
    old: tuple[MarketDataRepository, str], monkeypatch: pytest.MonkeyPatch, refusal: str
) -> None:
    """A backup refusal ends the run, and the same yes can begin it after repair."""
    store, workspace_id = old
    move = asked(store)
    if refusal == "workspace-backup":
        code = "workspace_backup.root_unwritable"

        def unreadable(*_args, **_kwargs):
            raise WorkspaceBackupError(code)

        with monkeypatch.context() as patch:
            patch.setattr(WorkspaceBackups, "create", unreadable)
            with pytest.raises(DataError, match="cannot create or write the backup root"):
                move.run()
        assert move.state == "ENDED" and move.failure_code == code
        history.close_history()
        waits = start(store)
        assert waits is not None
        shown = waits.view()["first_start"]
        assert shown["state"] == "ENDED" and shown["failure_code"] == code
        assert shown["refusal"] == move.failure
        return
    with full(monkeypatch), monkeypatch.context() as patch:
        patch.setattr(WorkspaceBackups, "create", lambda *_, **__: pytest.fail("a backup began"))
        patch.setattr(
            owed_upgrade, "backup_data_root", lambda *_, **_options: pytest.fail("a backup began")
        )
        with pytest.raises(DataError) as short:
            move.run()
    assert short.value.failure.code == "upgrade.backup_space"
    history.close_history()

    waits = start(store)
    assert waits is not None and waits.state == "ENDED" and "MiB free" in str(waits.failure)
    cuts = (("backup", "before", asked), ("backup", "after", start))  # cut after the second yes
    cut_in_turn(store, workspace_id, monkeypatch, cuts)


def test_a_backup_gone_since_the_run_began_ends_it_by_name_and_the_next_yes_makes_another(
    old: tuple[MarketDataRepository, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """No start takes the run up by itself without the backups it rests on: the page says which is
    gone, and offers a plan that makes them anew."""
    store, workspace_id = old
    with monkeypatch.context() as patch:
        patch.setattr(*STEPS["carry"], cut_at(*STEPS["carry"], "after"))
        with pytest.raises(Cut):
            asked(store).run()
    history.close_history()
    cut = start(store)
    assert cut is not None and cut.plan is not None and cut.state == "RUNNING"
    machine = Path(cut.plan.backups[0]["generation"])
    shutil.rmtree(machine)
    with pytest.raises(DataError, match="no longer where it was written"):
        cut.run()
    history.close_history()

    waits = start(store)
    assert waits is not None and waits.plan is not None and waits.state == "ENDED"
    assert str(machine) in str(waits.failure) and waits.view()["next_requests"]
    assert [row["generation"] for row in waits.plan.backups if row["kind"] == "machine"] == [None]
    assert old_table(store) == len(QUALITY) and moved(workspace_id) == {}
    asked(store).run()
    assert moved(workspace_id) == WHOLE and start(store) is None


@pytest.mark.parametrize("cut", ["carry", "ready"], ids=["resumed", "in one run"])
@pytest.mark.parametrize("harmed", ["a body", "the catalog", "the workspace's"])
def test_no_marker_stands_without_a_way_back_that_was_read_whole(
    old: tuple[MarketDataRepository, str], monkeypatch: pytest.MonkeyPatch, harmed: str, cut: str
) -> None:
    """A backup whose list of files still reads, and one of them does not: the earlier release
    opens all it had, and the next yes takes a backup that gives everything back."""
    store, workspace_id = old
    blob = history.data_root() / "blobs/kept"
    first = start(store)
    assert first is not None
    history.held().record(*_a_result(blob))

    def harm(*_: object) -> None:
        folder = store.path.parent
        if harmed == "the workspace's":
            kept = WorkspaceBackups(folder, workspace_id=workspace_id).root / "objects"
            _harm(max((one for one in kept.rglob("*") if one.is_file()), key=_size))
            return
        repository = default_backup_root("machine")
        (generation,) = backup.machine_generations(repository)
        body = repository / "files/blobs/kept"
        if body.samefile(blob):  # a pool on one volume shares the root's own
            body.unlink()
            body.write_bytes(blob.read_bytes())
        _harm(body if harmed == "a body" else generation / "machine/catalog.sqlite")

    with monkeypatch.context() as patch:
        if cut == "carry":
            patch.setattr(*STEPS["carry"], cut_at(*STEPS["carry"], "after"))
            with pytest.raises(Cut):
                asked(store).run()
            history.close_history()
            patch.undo()
            harm()
            move = start(store)
            assert move is not None and move.state == "RUNNING"
        else:
            move = asked(store)
            real = listing_quality_move.proof
            patch.setattr(listing_quality_move, "proof", lambda *said: (harm(), real(*said))[1])
        with pytest.raises(DataError, match="there would be no way back"):
            move.run()
    assert number(history.data_root()) == UNMOVED and moved(workspace_id) == {}
    history.close_history()

    waits = start(store)
    assert waits is not None and waits.plan is not None and waits.state == "ENDED"
    assert waits.failure == store_move.DAMAGED and waits.view()["next_requests"]
    asked(store).run()
    assert moved(workspace_id) == WHOLE and start(store) is None
    taken = backup.before_the_move(default_backup_root("machine"), history.data_root())
    assert taken is not None and backup.verify_data_root(taken)


def _size(path: Path) -> int:
    return path.stat().st_size


def _harm(path: Path) -> None:
    """Other bytes at the same size, as a bad sector leaves them."""
    held = path.read_bytes()
    path.chmod(0o644)
    path.write_bytes(held[: len(held) // 2] + b"\0" * (len(held) - len(held) // 2))


def _a_result(blob: Path) -> tuple[str, tuple[str, str], dict[str, Any]]:
    """A result of the data root's own, which its backup keeps in the pool."""
    blob.write_bytes(b"a retained result")
    said = {"type": "report", "type_version": 1, "meaning": "a result", "storage": "blob"}
    whose = {"identity_kind": "content", "content_digest": digest(blob.read_bytes())}
    return "artifact.produced", ("artifact", blob.name), said | whose


def test_a_backup_the_plan_offered_and_that_is_gone_ends_the_run_by_name_before_it_begins(
    old: tuple[MarketDataRepository, str],
) -> None:
    """The page offered to rest on a backup that stood. The yes finds it gone: the run says so and
    waits, with a plan that makes one, as it does for one gone later."""
    store, workspace_id = old
    first = start(store)
    assert first is not None
    kept = WorkspaceBackups(store.path.parent, workspace_id=workspace_id)
    kept.create(reason="REQUEST")
    move = asked(store)
    assert move.plan is not None
    offered = [row["generation"] for row in move.plan.backups if row["kind"] == "workspace"]
    assert offered == [kept.generations()[0].generation_hash]
    shutil.rmtree(kept.root)
    with pytest.raises(DataError, match="no longer where it was written"):
        move.run()
    kinds = "SELECT json_extract(attrs, '$.kind') FROM event WHERE subject_id = ? ORDER BY seq"
    told = [kind for (kind,) in history.held().read(kinds, (move.plan.subject,))]
    assert told == ["accepted", "ended"] and move.state == "ENDED"
    history.close_history()

    waits = start(store)
    assert waits is not None and waits.plan is not None and waits.state == "ENDED"
    assert str(kept.root) in str(waits.failure) and waits.view()["next_requests"]
    assert [row["generation"] for row in waits.plan.backups] == [None, None]
    assert old_table(store) == len(QUALITY) and moved(workspace_id) == {}
    asked(store).run()
    assert moved(workspace_id) == WHOLE and start(store) is None


@pytest.mark.usefixtures("backed_up")
@pytest.mark.parametrize("cut", ["before", "after"])
def test_rows_the_lake_has_committed_are_not_charged_for_room_again(
    old: tuple[MarketDataRepository, str], monkeypatch: pytest.MonkeyPatch, cut: str
) -> None:
    """The process ends about the lake's commit, before the run's own record. Past it nothing
    is charged or staged, and a drive below the store's floor ends the move; before it the rows are
    owed still, and the run ends by name."""
    store, workspace_id = old
    usage, free = namedtuple("usage", "total used free"), [1 << 40]
    monkeypatch.setattr(store_move.shutil, "disk_usage", lambda _: usage(1 << 40, 0, free[0]))
    little = 1 << 20  # what the yes itself adds to the log, and more
    heavy = tuple(
        replace(one, bytes_per_row=one.bytes_per_row << 20) for one in store_move.ROAD.families
    )
    monkeypatch.setattr(store_move, "ROAD", replace(store_move.ROAD, families=heavy))
    move = asked(store)
    assert move.plan is not None
    (drive,) = move._room(move.plan, frozenset())
    free[0] = drive["needed"] + store_move.FREE_FLOOR_BYTES + little
    with monkeypatch.context() as patch:
        patch.setattr(store_move, "switch", cut_at(store_move, "switch:take", cut))
        with pytest.raises(Cut):
            move.run()
    history.close_history()
    free[0] = 5 if cut == "after" else store_move.FREE_FLOOR_BYTES + little

    again = start(store)
    assert again is not None and again.state == "RUNNING"
    if cut == "after":
        port, commit = history.store(), move.plan.subject
        assert port is not None and (stood := port.committed_for(commit)) is not None
        assert port.newest_snapshot() == stood
        again.run()
        told = "SELECT json_extract(attrs, '$.snapshot') FROM event WHERE subject_id = ?"
        told += " AND json_extract(attrs, '$.kind') = 'taken'"
        assert [taken for (taken,) in history.held().read(told, (commit,))] == [stood]
        assert port.newest_snapshot() == stood, "the lake was asked for them again"
        assert moved(workspace_id) == WHOLE and start(store) is None
    else:
        with pytest.raises(DataError, match="too little room"):
            again.run()
        assert moved(workspace_id) == {} and old_table(store) == len(QUALITY)


@pytest.mark.parametrize("stands", ["beside", "in its place", "renamed", "another computer"])
def test_a_data_root_that_is_a_copy_or_was_moved_ends_the_run_it_brings_by_name(
    old: tuple[MarketDataRepository, str],
    monkeypatch: pytest.MonkeyPatch,
    backed_up: pytest.MonkeyPatch,
    tmp_path: Path,
    stands: str,
) -> None:
    """A copy is another folder; the first itself is another by its path once renamed, and by the
    computer it is opened on. It takes nothing up and opens no backup of the run; the page says why
    and offers a plan of its own."""
    store, workspace_id = old
    with monkeypatch.context() as patch:
        patch.setattr(*STEPS["carry"], cut_at(*STEPS["carry"], "after"))
        with pytest.raises(Cut):
            asked(store).run()
    root = history.data_root()
    history.close_history()
    first = root
    if stands == "another computer":
        monkeypatch.setattr(store_move.socket, "gethostname", lambda: "another")
    elif stands == "in its place":
        first = root.rename(tmp_path / "aside")
    else:
        root = tmp_path / "elsewhere"
        monkeypatch.setenv("ALPHALATTICE_DATA_ROOT", str(root))
    if stands == "renamed":
        first.rename(root)
    elif root != first:
        shutil.copytree(first, root)
    relocate_catalog(root / "machine/catalog.sqlite", root / "data")

    opened = lambda _: pytest.fail("a backup the run recorded was opened")
    backed_up.setattr(store_move, "read_manifest", opened)  # undone with the stand-in it covers
    copy = start(store)
    assert history.data_root() == root and copy is not None and copy.plan is not None
    assert copy.state == "ENDED" and copy.failure == store_move.COPIED
    assert not copy.plan.recorded and copy.view()["next_requests"]
    asked(store).run()
    assert moved(workspace_id) == WHOLE and start(store) is None


def test_a_data_root_a_workspace_has_moved_in_is_refused_by_the_releases_before_the_move(
    old: tuple[MarketDataRepository, str], tmp_path: Path
) -> None:
    """The first of two workspaces to move marks the root for both, and both open here. The backup
    the move took is a root of before it; a later release's refusal names it and who moved it."""
    store, workspace_id = old
    move = asked(store)
    other, _ = old_workspace(tmp_path / "other")  # made beside a Host, which has the log's tables
    root = history.data_root()
    assert move.plan is not None and number(root) == UNMOVED
    assert "earlier releases refuse it" in str(move.view()["first_start"])
    move.run()
    begun = (
        "SELECT attrs ->> '$.backups.machine.generation' FROM event WHERE attrs ->> '$.kind' = ?"
    )
    ((taken,),) = history.held().read(begun, ("started",))
    kept = Path(taken)
    assert number(root) == SCHEMA_VERSION and moved(workspace_id) == WHOLE
    history.close_history()

    waits = start(other)
    assert waits is not None and waits.state == "PENDING" and old_table(other) == len(QUALITY)
    history.close_history()
    assert start(store) is None
    history.close_history()

    restore_data_root(kept, tmp_path / "before")
    assert number(tmp_path / "before") == UNMOVED
    with closing(sqlite3.connect(root / LOG, isolation_level=None)) as log:
        log.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
    with pytest.raises(DataError, match="moved by AlphaLattice") as refused:
        attach(root)
    assert refused.value.failure.code == "data_layer.schema_mismatch"
    assert str(kept) in refused.value.failure.message


def test_a_data_root_goes_back_whole_to_before_the_first_of_its_workspaces_moved(
    old: tuple[MarketDataRepository, str], tmp_path: Path
) -> None:
    """A second workspace's plan names the backup from before the first one's move, since its own
    is of a root the earlier release refuses. On the person's yes it stands in the data root's
    place, with each workspace's old tables where they were; what stood there is set aside."""
    store, workspace_id = old
    folder, root = store.path.parent, history.data_root()
    yes = {"said": "yes", "asked": "May I?"}

    def back(confirm: str | None = None, named: Path | None = None, **words: Any) -> Any:
        said = {"said": None, "asked": None} | words
        return entry.return_root(folder, named, confirm=confirm, **said)

    history.close_history()
    with pytest.raises(RootReturnError, match="no_backup"):
        back()
    assert backup.before_the_move(tmp_path, tmp_path / "gone") is None
    move = asked(store)
    other, other_id = old_workspace(tmp_path / "other")  # made beside a Host, as the case above
    move.run()
    history.close_history()
    planned = back()
    second = asked(other)
    told = second._afterwards()
    assert told is not None and all(planned["backup"] in words for words in told.values())
    second.run()
    assert moved(other_id) == WHOLE
    with pytest.raises(RootReturnError, match="still_running"):
        back(planned["confirm"], **yes)
    history.close_history()

    again = back()
    assert again["status"] == "DATA_ROOT_RETURN_PLANNED"
    assert again["backup"] == planned["backup"] and again["entries_since"] > 0
    assert all(str(root) in words for words in again["question"].values())
    with pytest.raises(RootReturnError, match="person_required"):
        back(again["confirm"], said="yes")
    with pytest.raises(RootReturnError, match="other_backup"):
        back("another", **yes)
    elsewhere = tmp_path / "elsewhere"
    restore_data_root(Path(again["backup"]), elsewhere)
    with closing(HostLog.open(elsewhere)) as log:
        log.record("workspace.created", ("workspace", "w"), {"folder": "w", "name": "w"})
    with pytest.raises(RootReturnError, match="other_root"):
        back(named=backup_data_root(elsewhere, tmp_path / "machine"))
    assert number(root) == SCHEMA_VERSION

    done = back(again["confirm"], **yes)

    aside = Path(done["set_aside"])
    assert number(root) == UNMOVED and number(aside) == SCHEMA_VERSION
    _, cutoff = backup.last_event(Path(again["backup"]) / LOG)
    with HostLog.open(root) as log:
        [marker] = log.read(
            "SELECT workspace_id, json_extract(attrs, '$.backup_cutoff_us') FROM event"
            " WHERE type = 'data_root.restored'"
        )
        assert tuple(marker) == (None, cutoff)
    assert json.loads((aside / "set-aside.json").read_text("utf-8"))["said"] == "yes"
    for one, its in ((store, workspace_id), (other, other_id)):
        assert old_table(one) == len(QUALITY)
        waits = start(one)  # what the first run left is the earlier release's again
        assert waits is not None and waits.state == "PENDING" and moved(its) == {}
        assert not left_behind(one)
        history.close_history()
    asked(store).run()
    assert moved(workspace_id) == WHOLE and start(store) is None
    history.close_history()
    assert back()["status"] == "DATA_ROOT_RETURN_PLANNED"
    with closing(HostLog.open(root)) as log:  # the later release's first write
        log.record("workspace.created", ("workspace", "n"), {"folder": "n", "name": "n"})
    refused = back()
    assert refused["failure_code"] == "data_root_return.written_since"
    assert Path(refused["written"]["backup"]).is_dir() and number(root) == SCHEMA_VERSION


@pytest.mark.parametrize(
    ("raised", "next_action", "recovery"),
    [
        (RootReturnError("data_root_return.no_backup"), "NAME_THE_BACKUP", None),
        (
            DataError("the catalog does not read", code="data_layer.backup_unreadable"),
            "NAME_THE_BACKUP",
            None,
        ),
        (RuntimeError("no code of its own"), "LOOK_AT_BOTH_FOLDERS_AND_PLAN_AGAIN", None),
        (
            RootReturnError("data_root_return.no_room", original=Path("original root")),
            "FREE_DISK_SPACE_AND_RUN_AGAIN",
            None,
        ),
        (
            RootReturnError("data_root_return.failed"),
            "LOOK_AT_BOTH_FOLDERS_AND_PLAN_AGAIN",
            "RESTARTED",
        ),
        (
            TimeoutError("the stop acknowledgment did not arrive"),
            "STOP_ALPHALATTICE_AND_RUN_AGAIN",
            "RESTART_REQUIRED",
        ),
        (
            TimeoutError("the stop acknowledgment did not arrive"),
            "STOP_ALPHALATTICE_AND_RUN_AGAIN",
            "SERVING",
        ),
    ],
    ids=[
        "named",
        "unreadable backup",
        "unnamed",
        "full disk names the original",
        "host restarted",
        "departing host still answers",
        "replacement host answers",
    ],
)
def test_a_data_root_that_did_not_go_back_says_why_in_its_own_words(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    raised: Exception,
    next_action: str,
    recovery: str | None,
) -> None:
    """The person is about to give up a release: a general word would not say what stands where."""

    def back(*_: object, stop: Callable[[], None] | None = None, **__: object) -> dict[str, object]:
        if stop is not None:
            stop()
        if isinstance(raised, RootReturnError) and raised.original is not None:
            return {
                "status": "REFUSED",
                "failure_code": str(raised),
                "original_path": str(tmp_path / raised.original),
            }
        raise raised

    line = ["--workspace", str(tmp_path), "backup", "restore", "--data-root-backup"]
    operation = back
    if recovery is not None:
        from alphalattice.foundation.data_layer import root_return
        from alphalattice.interface.local_application import thin_cli

        root, workspace = tmp_path / "root", tmp_path / "the serving workspace"
        monkeypatch.setattr(entry, "recorded_workspace", lambda _: (str(root), None))
        monkeypatch.setattr(root_return, "return_data_root", back)
        if isinstance(raised, TimeoutError):
            version, code = thin_cli.host_build()
            endpoint = thin_cli.endpoint_path(root, workspace)
            endpoint.parent.mkdir(parents=True)
            record = {
                "workspace": str(workspace),
                "workspace_id": "fixture",
                "url": "http://127.0.0.1:8765",
                "instance": "test-instance-identity",
                "token": "x" * 32,
                "build_version": version,
                "build_code": code,
            }
            endpoint.write_text(json.dumps(record), encoding="utf-8")
            exchange = Mock()
            confirmed = Mock(status=200, read=Mock(return_value=b'{"cli":"local"}'))
            exchange.getresponse.side_effect = [confirmed, raised, confirmed]
            monkeypatch.setattr(thin_cli, "loopback_connection", lambda *_: exchange)
            monkeypatch.setattr(entry, "command_prefix", lambda: ("uvx", "alphalattice==0.3.4"))
        else:

            def stop_owner(stopped_root: Path, requested: Callable[[Path, str], None]) -> None:
                assert stopped_root == root
                requested(workspace, "test-instance-identity")

            monkeypatch.setattr(thin_cli, "stop_host_of", stop_owner)
        attempts = []

        def start(owner: Path) -> thin_cli.HostStartOutcome:
            attempts.append(owner)
            if recovery == "RESTARTED":
                return thin_cli.HostStartOutcome.READY
            if recovery == "SERVING":
                record["instance"] = "replacement-instance"
                endpoint.write_text(json.dumps(record), encoding="utf-8")
            return thin_cli.HostStartOutcome.REUSED

        monkeypatch.setattr(thin_cli, "start_host", start)
        operation = entry.return_root
    assert cli.main(line, serve=lambda _: 99, return_root=operation) != 0
    answer = json.loads(capsys.readouterr().out)
    assert answer["outcome"] == "REFUSED" and answer["next_action"] == next_action
    if isinstance(raised, DataError):
        assert answer["failure_code"] == "data_layer.backup_unreadable"
        assert "--data-root-backup" in answer["detail"]
    if isinstance(raised, RootReturnError) and raised.original is not None:
        original = str(tmp_path / raised.original)
        assert answer["failure_code"] == "data_root_return.no_room"
        assert f"The prior data folder is at {original}." in answer["detail"]
        assert cli.main(["--lang", "zh", *line], serve=lambda _: 99, return_root=operation) != 0
        translated = json.loads(capsys.readouterr().out)
        assert original in translated["detail"] and translated["detail"] != answer["detail"]
    if recovery is not None:
        assert attempts == [workspace]
        host = answer["data"]["host_recovery"]
        assert host["status"] == recovery
        if isinstance(raised, TimeoutError):
            asked = [json.loads(call.kwargs["body"]) for call in exchange.request.call_args_list]
            assert asked[1] == {"operation": "HOST_STOP"}
            assert len(asked) == 3
        if recovery == "RESTART_REQUIRED":
            assert host["command"].startswith("uvx alphalattice==0.3.4 ")
            assert "--data-root" in host["command"] and str(root) in host["command"]
            assert str(workspace) in host["command"]


def test_the_last_backup_from_before_the_move_outlives_every_later_one(tmp_path: Path) -> None:
    """A release from before the move opens no other. Of two of one data root the later serves;
    that of another data root is kept beside it."""
    names = {"early": ("a", 1), "late": ("a", 2), "another": ("b", 2)}
    moved = {f"since-{index}": ("a", 3 + index) for index in range(backup.GENERATIONS_KEPT + 1)}
    for age, (name, (whose, events)) in enumerate((names | moved).items()):
        machine = tmp_path / "generations" / name / "machine"
        machine.mkdir(parents=True)
        said = {
            "of": whose,
            "version": 4,
            "databases": list(backup.DATABASES),
            "files": [],
            "let_go": [],
        }
        head = {"seq": 0, "head": "", "chain_version": 1}
        (machine.parent / "manifest.json").write_text(json.dumps(said | {"head": head}), "utf-8")
        with closing(sqlite3.connect(machine / "log.sqlite")) as log, log:
            log.execute(f"PRAGMA user_version = {UNMOVED + (name in moved)}")
            log.execute("CREATE TABLE event (seq INTEGER PRIMARY KEY, event_id, occurred_us)")
            told = [(seq, f"{whose}-{seq}", seq) for seq in range(1, events + 1)]
            log.executemany("INSERT INTO event VALUES (?, ?, ?)", told)
        os.utime(machine.parent, (1e9 + age,) * 2)
    (tmp_path / "files").mkdir()

    backup._prune(tmp_path, backup.GENERATIONS_KEPT)

    left = [path.name for path in backup.machine_generations(tmp_path)]
    assert left == [*reversed(list(moved)[1:]), "another", "late"]
    # The one way back is not let go because it did not read this once.
    (tmp_path / "generations/late/manifest.json").write_text("{", "utf-8")
    with pytest.raises(DataError, match="late"):
        backup._prune(tmp_path, 1)
    assert [path.name for path in backup.machine_generations(tmp_path)] == left


@pytest.mark.usefixtures("backed_up")
def test_a_workspace_that_only_ever_asked_a_question_is_moved_too(
    old: tuple[MarketDataRepository, str],
) -> None:
    """It has no store of prices and no list, only the one of the companies it asked about; what
    another part of the Host keeps in memory is not taken for them."""
    store, workspace_id = old
    store.path.unlink()
    with storage.memory() as others:
        others.execute(f"CREATE OR REPLACE TABLE {market_snapshots.ANCHOR} AS SELECT 1 AS one")
        try:
            asked(store).run()
        finally:
            others.execute(f"DROP TABLE {market_snapshots.ANCHOR}")
    assert moved(workspace_id) == {"asked": "READY"} and start(store) is None
    assert not store.path.exists()


@pytest.mark.usefixtures("backed_up")
def test_a_research_input_frozen_after_the_move_takes_nothing_that_was_left(
    old: tuple[MarketDataRepository, str], tmp_path: Path
) -> None:
    """A file that holds the old tables answers from them, as one the earlier release froze does.
    The input is the one a store without them gives, by the hash of what it holds."""
    store, _ = old
    asked(store).run()

    def frozen(name: str) -> tuple[str, frozenset[str]]:
        with store.database.connect(read_only=False) as connection:
            *_, digest = market_snapshots.write_selection_index(
                connection,
                store.path,
                tmp_path / name,
                scratch=tmp_path,
                archive=world.universe_archive_tables(store.path, connection),
            )
        with closing(open_workspace_database(tmp_path / name, read_only=True)) as made:
            named = "SELECT table_name FROM duckdb_tables() UNION ALL "
            named += "SELECT view_name FROM duckdb_views() WHERE NOT internal"
            rows = made.execute(named).fetchall()
        return digest, frozenset(one for (one,) in rows)

    digest, holds = frozen("after.duckdb")
    stays = left_behind(store)
    tables = sorted(name for name in stays if "/" not in name)
    assert "feature_daily_current" in tables and not holds & {*tables, "quality_told"}
    with store.database.transaction() as connection:
        connection.execute("DROP VIEW quality_told")
        for name in tables:
            connection.execute(f"DROP TABLE IF EXISTS {name}")
    assert frozen("without.duckdb") == (digest, holds)


def test_a_run_cut_before_its_switch_makes_its_backups_anew_where_work_was_done_since(
    old: tuple[MarketDataRepository, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The earlier release opens the data root until the switch. A row it writes then is in no
    backup of the run: that ends by name, and the next yes makes others, which hold it."""
    store, workspace_id = old
    with monkeypatch.context() as patch:
        patch.setattr(*STEPS["carry"], cut_at(*STEPS["carry"], "after"))
        with pytest.raises(Cut):
            asked(store).run()
    state, _, at = QUALITY["listing-msft"]
    history.held().record("workspace.created", ("workspace", "w"), {"folder": "w", "name": "w"})
    with store.database.transaction() as connection:
        connection.execute(
            "INSERT INTO data_quality VALUES ('listing-new', NULL, ?, 'since', ?)",
            [state, at.replace(tzinfo=None)],
        )
    history.close_history()

    ended = start(store)

    assert ended is not None and ended.plan is not None and not ended.plan.recorded
    assert (ended.state, ended.failure) == ("ENDED", store_move.WRITTEN_SINCE)
    asked(store).run()
    assert moved(workspace_id) == WHOLE | {"since": state} and start(store) is None
    made = history.held().read(
        "SELECT count(DISTINCT attrs ->> '$.backups.machine.generation') FROM event"
        " WHERE attrs ->> '$.kind' = 'started'",
        (),
    )
    assert [tuple(row) for row in made] == [(2,)]


def test_a_store_of_before_the_lake_is_refused_for_good_with_the_two_ways_on(
    old: tuple[MarketDataRepository, str],
) -> None:
    """No yes is asked for, no backup is worked out, and nothing is written."""
    store, _ = old
    with store.database.transaction() as connection:
        connection.execute("COMMENT ON TABLE market_profile IS NULL")
    move = start(store)
    assert move is not None and move.plan is not None
    before = history.held().read("SELECT max(seq) FROM event")

    told: Any = move.view()
    assert not told["next_requests"] and told["first_start"]["backups"] == []
    assert told["first_start"]["refusal"] == BEFORE_THE_LAKE
    with pytest.raises(DataError, match=r"before 0\.2\.8"):
        move.admit(move.plan.plan_hash)
    assert history.held().read("SELECT max(seq) FROM event") == before
    assert old_table(store) == len(QUALITY)
    assert not (store.path.parent / store_move.FOLDER).exists()


@pytest.mark.usefixtures("backed_up")
@pytest.mark.parametrize("later", [True, False], ids=["later", "of the same moment"])
def test_a_judgement_the_data_root_holds_already_is_asked_for_before_the_switch(
    old: tuple[MarketDataRepository, str], later: bool
) -> None:
    """One later than the store's stands, as after an old backup is restored beside a newer data
    root. Another of the same moment cannot both be kept: the run ends by name, the store in use."""
    store, workspace_id = old
    move = asked(store)
    state, _, at = QUALITY["listing-msft"]
    kept = listing_quality.Judged("listing-msft", state, "held here", at + timedelta(days=later))
    listing_quality.record(workspace_id, [kept])
    if later:
        move.run()
        assert start(store) is None
        assert moved(workspace_id) == {
            why: said for why, said in WHOLE.items() if why != QUALITY["listing-msft"][1]
        } | {"held here": state}
        return
    with pytest.raises(DataError, match="does not take this workspace's rows"):
        move.run()
    assert move.state == "ENDED" and old_table(store) == len(QUALITY)
    assert moved(workspace_id) == {"held here": state}


@pytest.mark.parametrize("case", ["unknown", "unknown but empty", "damaged"])
def test_what_cannot_move_is_named_before_anything_is_written(
    old: tuple[MarketDataRepository, str], monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """A table no release made that holds a row, and one that does not read."""
    store, _ = old
    with store.database.transaction() as connection:
        connection.execute(
            "CREATE TABLE somebodys AS SELECT 1 AS one LIMIT ?", [int(case[-1] == "n")]
        )
    if case == "damaged":
        real = store_move.pending_table
        broken = {"data_quality": "broken.data_quality"}  # one of them all, found by its name
        monkeypatch.setattr(
            store_move, "pending_table", lambda path, name: broken.get(name) or real(path, name)
        )

    move = start(store)

    assert move is not None and move.plan is not None
    refusal = str(move.plan.refusal)
    assert ("somebodys" in refusal) == (case == "unknown")
    named = "does not read: data_quality in market-data.duckdb" in refusal
    assert named == (case == "damaged")
    assert (move.plan.refusal is None) == (case == "unknown but empty")
    assert old_table(store) == len(QUALITY)


@pytest.mark.usefixtures("backed_up")
@pytest.mark.parametrize("rows", [0, 1], ids=["empty", "one row"])
def test_a_store_with_a_row_older_than_the_upgrade_reads_stands_as_it_was(
    old: tuple[MarketDataRepository, str], rows: int
) -> None:
    """Two tables whose last row was written before 0.2.13 go empty; with one row the workspace is
    named, nothing is written and the store opens as before."""
    store, _ = old
    early = sorted(store_move.ROAD.written_before)
    with store.database.transaction() as connection:
        for table in early:
            connection.execute(f"CREATE TABLE {table} AS SELECT 'a' AS binding LIMIT {rows}")
    move = start(store)
    assert move is not None and move.plan is not None
    if not rows:
        move.admit(move.plan.plan_hash)
        move.run()
        assert start(store) is None
        return
    refusal = str(move.plan.refusal)
    assert str(store.path.parent) in refusal and "older than this upgrade reads" in refusal
    assert all(table in refusal for table in early)
    before = history.held().read("SELECT max(seq) FROM event")
    with pytest.raises(DataError, match="older than this upgrade reads"):
        move.admit(move.plan.plan_hash)
    assert history.held().read("SELECT max(seq) FROM event") == before
    assert old_table(store) == len(QUALITY)


@pytest.mark.usefixtures("backed_up")
@pytest.mark.parametrize("restored", ["the data root", "the workspace"])
def test_a_run_recorded_before_either_side_was_restored_is_history(
    old: tuple[MarketDataRepository, str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    restored: str,
) -> None:
    """The log says a run was begun at these very paths. A data root restored in the place of the
    one that began it is another, and a workspace restored has not the run's own folder: each is
    asked about anew."""
    store, workspace_id = old
    with monkeypatch.context() as patch:
        patch.setattr(*STEPS["carry"], cut_at(*STEPS["carry"], "after"))
        with pytest.raises(Cut):
            asked(store).run()
    root = history.data_root()
    history.close_history()
    if restored == "the workspace":
        shutil.rmtree(store.path.parent / store_move.FOLDER)
    else:
        generation = backup_data_root(root, tmp_path / "machine")
        root.rename(tmp_path / "aside")
        restore_data_root(generation, root)

    anew = start(store)
    assert anew is not None and anew.state == "PENDING"
    assert anew.plan is not None and not anew.plan.recorded
    asked(store).run()
    assert moved(workspace_id) == WHOLE and start(store) is None


def test_a_plan_made_in_another_place_is_history(
    old: tuple[MarketDataRepository, str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A folder moved or restored elsewhere begins anew, whatever its log was in the middle of."""
    store, _ = old
    monkeypatch.setattr(*STEPS["carry"], cut_at(*STEPS["carry"], "before"))
    move = asked(store)
    with pytest.raises(Cut):
        move.run()
    elsewhere = tmp_path / "elsewhere"
    shutil.copytree(store.path.parent, elsewhere)

    there = StoreMove(history.data_root(), history.held(), elsewhere)

    assert there.state == "PENDING" and there.plan is not None and not there.plan.recorded
    assert [row["workspace"] for row in there.plan.backups[1:]] == [str(elsewhere.resolve())]


@pytest.mark.usefixtures("backed_up")
def test_an_upgrade_begun_by_the_earlier_list_ends_by_it_before_the_move_begins(
    old: tuple[MarketDataRepository, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The run to 0.2.8 that a stop left goes on by itself, by the list it recorded; only then is
    the move planned, and it waits for an acknowledgement of its own."""
    store, workspace_id = old
    brought = store.path.parent / "brought"
    stops = [RuntimeError("the disk was busy")]

    def step(_runner: Any) -> None:
        if stops:
            raise stops.pop()
        brought.touch()

    earlier = Family("held", step, lambda _: brought.is_file(), lambda _: not brought.is_file())
    monkeypatch.setattr(first_start, "FAMILIES", (lambda: earlier,))

    def begins() -> OwedUpgrade:
        if not history.recording():
            history.open_history(workspace_id, "old", store.path.parent)
        found = owed(history.data_root(), history.held(), store.path.parent)
        assert found is not None and found.plan is not None
        return found

    first = begins()
    assert isinstance(first, FirstStart) and first.plan is not None
    first.admit(first.plan.plan_hash)
    with pytest.raises(DataError, match="held stopped at step"):
        first.run()
    history.close_history()

    resumed = begins()
    assert isinstance(resumed, FirstStart) and resumed.state == "RUNNING"
    assert resumed.plan is not None and resumed.plan.families == ("held",)
    assert old_table(store) == len(QUALITY)
    resumed.run()

    move = begins()
    assert isinstance(move, StoreMove) and move.state == "PENDING"
    assert move.plan is not None and move.plan.families == (
        "listing-quality",
        "list-updates",
        "list-decisions",
        "list-work",
        "list-changes",
        "company-audits",
        "panel-availability",
        "panel-names",
        "factor-rows",
    )
    asked(store).run()
    assert moved(workspace_id) == WHOLE and start(store) is None


@pytest.mark.usefixtures("backed_up")
def test_an_unequal_family_never_switches(
    old: tuple[MarketDataRepository, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A row lost on the way stops the run at the comparison."""
    store, workspace_id = old
    rows = listing_quality.rows_of
    monkeypatch.setattr(listing_quality, "rows_of", lambda *said: rows(*said).slice(1))
    with pytest.raises(DataError, match="ALL EQUAL"):
        asked(store).run()
    assert old_table(store) == len(QUALITY) and moved(workspace_id) == {}


def _cut(*_: object) -> None:
    raise OSError("cut short")


@pytest.mark.parametrize(
    "made",
    ["before the move", "before it, without prices", "before it, a start cut short", "after it"],
)
def test_a_backup_made_on_either_side_of_the_move_gives_every_judgement_back(
    old: tuple[MarketDataRepository, str],
    monkeypatch: pytest.MonkeyPatch,
    backed_up: pytest.MonkeyPatch,
    tmp_path: Path,
    made: str,
) -> None:
    """On a computer that never saw the workspace. An earlier release's backup lays its table down
    and the same upgrade brings it over, though a first start ended once it had taken in what the
    restore left; a later one has the judgements among its prices."""
    store, workspace_id = old
    backups = WorkspaceBackups(
        store.path.parent, workspace_id=workspace_id, root=tmp_path / "backups"
    )
    if made == "after it":
        asked(store).run()
    else:
        start(store)
    backed_up.undo()
    if made.endswith("without prices"):
        monkeypatch.setattr(world_backup, "read", lambda *_: None)
    elif made == "before the move":  # it holds a table that ended since, by its name of then
        real, rows = world_backup.read, pa.table({"sector_code": ["Energy"]})
        ended = [("sector", "2026-08"), ("undated-sector", None)]

        def then(*of: Any) -> Any:
            if (found := real(*of)) is None:  # the names asked about have no price
                return None
            return found[0], (*found[1], *(world_backup.Part(*one, rows) for one in ended))

        monkeypatch.setattr(world_backup, "read", then)
    kept = backups.create(reason="REQUEST")
    assert not [entry.path for entry in kept.entries if "store-move" in entry.path]
    paths = {entry.path for entry in kept.entries}
    assert ("market/data_quality" in paths) == (made != "after it")
    assert ({"world/sector", "world/undated-sector"} <= paths) == (made == "before the move")
    assert ("world/listing_quality" in paths) == (made == "after it")
    history.close_history()
    monkeypatch.setenv("ALPHALATTICE_DATA_ROOT", str(tmp_path / "another"))
    restored = tmp_path / "restored"
    told: Any = backups.restore(restored)
    assert "market/data_quality" not in told["absent"] and "columns_left_out" not in told

    back = MarketDataRepository(restored)
    if made.endswith("cut short"):
        with monkeypatch.context() as cut:
            cut.setattr(store_move, "owed", _cut)
            with pytest.raises(OSError, match="cut short"):
                LocalPortfolioWebSession.from_workspace(restored).start()
        assert not (restored / world_backup.FOLDER).exists()
    host = LocalPortfolioWebSession.from_workspace(restored)
    try:
        host.start()  # it takes in what the restore left, and then asks what it owes
        if made == "after it":
            assert host.first_start is None
        else:
            assert host.first_start is not None and host.first_start.plan is not None
            assert old_table(back) == len(QUALITY)
            host.first_start.admit(host.first_start.plan.plan_hash)
            host._upgrade_in_background()
            assert host.upgraded(timeout=300), host.first_start.failure
        assert moved(workspace_id) == WHOLE and start(back) is None
        assert ("data_quality" in store_move._tables_of(back)) == (made != "after it")
        assert listed(workspace_id) == {k: n for k, n in TOLD.items() if k not in IN_NO_BACKUP}
        # An earlier release's backup held the receipts alone: a past day is worked out from them.
        days = FACTOR_DAYS if made == "after it" else 0
        assert built(workspace_id) == 1 and factor_days(workspace_id) == days
    finally:
        host.stop()


def test_every_known_table_and_family_is_declared() -> None:
    """The families' tables are among those the releases made, each moved once."""
    named = [table for one in store_move.ROAD.families for table in one.open().tables]
    assert len(named) == len(set(named)) and set(named) <= store_move.ROAD.known
    assert {"universe_waiting_list", "raw_bar_rebase"} <= store_move.ROAD.known


def test_a_program_that_uses_a_folders_files_is_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On Windows, where an open file keeps its folder in place, each is named by its own file and
    number, or its number alone; what a junction leads to is no file of the folder."""
    outside, root = tmp_path / "outside", tmp_path / "data"
    log = outside / "log.sqlite"
    outside.mkdir()
    root.mkdir()
    log.write_bytes(b"x")
    if sys.platform == "win32":
        _winapi.CreateJunction(str(outside), str(root / "elsewhere"))
    reads = f"held = open({str(log)!r}, 'rb'); print(os.getpid(), flush=True); sys.stdin.read()"
    with subprocess.Popen(
        [sys.executable, "-c", f"import os, sys; {reads}"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),  # no window on Windows
    ) as reader:
        assert reader.stdout is not None
        user = int(reader.stdout.readline())  # a virtual environment's launcher is another
        named, through = programs_using(outside), programs_using(root)
        unreadable = Mock(side_effect=file_users.psutil.AccessDenied)
        monkeypatch.setattr(file_users.psutil, "Process", unreadable)
        untold = programs_using(outside)
        reader.communicate(b"", timeout=30)
    windows = sys.platform == "win32"
    assert [f"({user})" in one for one in named] == [True] * windows
    assert (untold, through) == ((f"process {user}",) * windows, ())
    assert programs_using(outside) == ()
    if windows:
        (root / "elsewhere").rmdir()  # the junction alone


@pytest.mark.parametrize(("nth", "moving"), [(1, "data"), (2, ".data.staged")])
def test_a_refused_move_names_who_uses_the_folder_it_moved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, nth: int, moving: str
) -> None:
    """Of a return's two moves the second is of the staged copy: its own files are asked about."""
    moved: list[Path] = []

    def rename(built: Path, target: Path) -> None:
        moved.append(built)
        if len(moved) == nth:
            raise ReplaceBlocked(target)

    monkeypatch.setattr(root_return, "rename_folder", rename)
    monkeypatch.setattr(root_return, "programs_using", lambda at: (at.name,))
    record = {"aside": "data-other", "staged": ".data.staged"}
    with pytest.raises(RootReturnError, match="held") as refused:
        root_return._switch(tmp_path / "data", record, lambda: None)
    assert refused.value.in_use_by == (moving,)
