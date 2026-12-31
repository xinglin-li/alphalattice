"""A workspace's maintenance registry for a test that has its folder and no Host, and what its
list updates and its goals left on a log, for a copy another data root opens."""

from __future__ import annotations

import json
import shutil
import uuid
import weakref
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import pyarrow as pa
from pyarrow import parquet

from alphalattice.control.data_platform.maintenance.contracts import WorkspaceMaintenanceCycle
from alphalattice.control.data_platform.maintenance.registry import (
    EVENTS as LIST_EVENTS,
)
from alphalattice.control.data_platform.maintenance.registry import (
    DuckDbWorkspaceMaintenanceRegistry,
)
from alphalattice.control.product_host.composition.research_workspace import named_workspace_id
from alphalattice.foundation.data_layer import carried_record, history_runtime
from alphalattice.foundation.data_layer.goal_record import EVENTS as GOAL_EVENTS
from alphalattice.foundation.data_layer.history_runtime import (
    held,
    holding,
    release_history,
    workspace_folder_key,
    workspace_on_log,
)
from alphalattice.foundation.data_layer.input_decisions import EVENTS as INPUT_EVENTS
from alphalattice.foundation.data_layer.input_decisions import InputDecisions
from alphalattice.foundation.data_layer.list_updates import workspace_of
from alphalattice.foundation.data_layer.log import HostLog, read_committed_log
from alphalattice.foundation.data_layer.panels import Panels
from alphalattice.foundation.data_layer.root import data_root
from alphalattice.foundation.feature_engine.storage import carried_values, lake_values
from alphalattice.foundation.market_data_ops.storage import world_reads
from alphalattice.foundation.market_data_ops.storage.company_audits import EVENTS as AUDIT_EVENTS
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.foundation.market_data_ops.storage.list_changes import EVENTS as CHANGE_EVENTS
from alphalattice.foundation.market_data_ops.storage.list_work import EVENTS as WORK_EVENTS
from alphalattice.foundation.research_foundation.storage.repository import EVENTS as REBUILD_EVENTS
from tests.pytest_environment import replace_for_good
from tests.workspace_maintenance import kept_panels
from tests.workspace_maintenance.factor_rows import (
    admit_factor_rows,
    bring_factor_rows,
    carry_factor_rows,
)

KINDS = frozenset().union(
    *(LIST_EVENTS, INPUT_EVENTS, WORK_EVENTS, CHANGE_EVENTS, REBUILD_EVENTS, AUDIT_EVENTS),
    *(GOAL_EVENTS, {lake_values.BUILT}),
)
"""The kinds of event a kept workspace brings with it: what its own tables held once."""
MARK = "kept-by-the-tests"
"""Beside a record these tests laid, never beside one a restore left."""
_DECISIONS, _LEFT = world_reads.decisions, carried_record._left
_PANELS, _KEPT_FILES = world_reads.panels, history_runtime.kept_file_workspace
_TAKEN: weakref.WeakKeyDictionary[HostLog, dict[Path, tuple[object, ...]]] = (
    weakref.WeakKeyDictionary()
)
"""By log, each folder whose kept record it took in: under which id, and which record."""
_NAMED: dict[Path, str] = {}
"""The workspace a record that is taken in from beside its folder is of."""


def registry_of(store: Path) -> DuckDbWorkspaceMaintenanceRegistry:
    """The registry of the workspace whose market store this is, by the id its manifest names it
    by, as its Host opens it."""
    return DuckDbWorkspaceMaintenanceRegistry(_known_here(store.resolve().parent))


def market_on_log(workspace: Path) -> MarketDataRepository:
    """The market store of a workspace the log knows, as its Host opens it."""
    store = MarketDataRepository(workspace)
    _known_here(store.path.resolve().parent)
    return store


def passes(store: Path) -> list[WorkspaceMaintenanceCycle]:
    """Each pass of the upkeep of a workspace's lists, the first begun first."""
    registry = registry_of(store)
    begun = registry._read(
        lambda log: log.execute(
            "SELECT cycle_id FROM maintenance_cycle WHERE workspace_id = ?"
            " ORDER BY created_us, status_seq",
            (registry.workspace_id,),
        ).fetchall()
    )
    return [registry.cycle(name) for (name,) in begun]


def upkeep_changes(market: MarketDataRepository, symbol: str | None = None) -> list[dict[str, Any]]:
    """What the upkeeps of a workspace's lists changed in the prices of their companies, or of one,
    the newest last."""
    works = world_reads.list_work(market.path)
    names = works._read(
        "SELECT work_id FROM list_work WHERE workspace_id = ?1 AND kind = 'upkeep'"
        " ORDER BY begun_seq"
    )
    units = [one for (name,) in names for one in works.companies(name)]
    ended = [one for one in units if one.state == "UPDATED" and symbol in {None, one.symbol}]
    return [one.change or {} for one in sorted(ended, key=lambda one: one.updated_us)]


def _known_here(folder: Path, *, opened: bool = True) -> str:
    """The id this process's log knows the workspace in `folder` by, which holds from now on what
    its record told of it. The record stays for the next log, or the next id. One that is only
    read stays where the log knows it, as its open copy has the same id."""
    log, named = held(), named_workspace_id(folder)
    if named is None or opened or not _stands_elsewhere(log, named, folder):
        named = workspace_on_log(folder, folder.name, named)
    record = folder / carried_record.FOLDER
    if (record / MARK).is_file():
        taken = _TAKEN.setdefault(log, {})
        if taken.get(folder) != (named, *_which(record)):
            with TemporaryDirectory() as apart:  # the folder may be a sealed one: it stays as it is
                shutil.copytree(
                    record, Path(apart) / carried_record.FOLDER, copy_function=shutil.copyfile
                )
                _NAMED[Path(apart)] = named
                carried_record.admit(Path(apart))
                del _NAMED[Path(apart)]
            taken[folder] = (named, *_which(record))
    else:
        carried_record.admit(folder)  # what a restore left, as a first open takes it in
    bring_factor_rows(folder, named, log)
    kept_panels.take_in(folder, named, log)
    return named


def _stands_elsewhere(log: HostLog, named: str, folder: Path) -> bool:
    with log.reading() as connection:
        row = connection.execute(
            "SELECT folder FROM workspace WHERE workspace_id = ? AND status = 'active'", (named,)
        ).fetchone()
    known = None if row is None else row[0]  # a copy's own log may know it by no folder yet
    return known is not None and known != workspace_folder_key(folder) and Path(known).is_dir()


def _which(record: Path) -> tuple[int, int]:
    at = (record / MARK).stat()
    return at.st_mtime_ns, at.st_ino


def _decisions(database: Path) -> InputDecisions:
    """`world_reads.decisions` of a kept workspace, which no Host may have opened on this log."""
    copied = world_reads.binding(database) is not None
    folder = world_reads._copy_workspace(database) if copied else database.resolve().parent
    found = _DECISIONS(database)
    if folder is None or not (folder / carried_record.FOLDER / MARK).is_file():
        return found
    return replace(found, workspace_id=_known_here(folder.resolve(), opened=False))


def _panels(database: Path) -> Panels:
    """`world_reads.panels` of a kept workspace, which no Host may have opened on this log."""
    copied = world_reads.binding(database) is not None
    folder = world_reads._copy_workspace(database) if copied else database.resolve().parent
    found = _PANELS(database)
    if folder is None or not (folder / kept_panels.FOLDER).is_dir():
        return found
    return replace(found, workspace_id=_known_here(folder.resolve(), opened=False))


def _kept_files(folder: Path) -> str | None:
    """`kept_file_workspace` of a kept workspace, which no Host may have opened on this log. A
    process that held no log holds none after: whoever serves the copy next takes it."""
    if not (folder / kept_panels.FOLDER).is_dir():
        return _KEPT_FILES(folder)
    if holding() is not None:
        return _known_here(folder.resolve(), opened=False)
    if (named := _KEPT_FILES(folder)) is not None:
        return named
    try:
        return _known_here(folder.resolve(), opened=False)
    finally:
        release_history()


def _left(record: Path) -> list[dict[str, Any]]:
    """`carried_record._left` of a kept workspace: told as the workspace its folder is now, which
    may have been named only after it was copied, and which no Host may have opened on this log."""
    rows, folder = _LEFT(record), record.parents[len(carried_record.FOLDER.parts) - 1]
    if not (record / MARK).is_file():
        return rows
    if (named := _NAMED.get(folder) or named_workspace_id(folder)) is None:
        with held().reading() as connection:
            named = workspace_of(connection, folder)
        named = named or workspace_on_log(folder, folder.name)
    return rows if named is None else _told_as(rows, named)


def read_kept_workspaces() -> None:
    """From now on a kept workspace's record is taken in by whoever reads or opens it here first;
    whatever hands one out in this process says so."""
    replace_for_good(world_reads, "decisions", _decisions)
    replace_for_good(carried_record, "_left", _left)
    replace_for_good(carried_values, "admit", admit_factor_rows)
    replace_for_good(world_reads, "panels", _panels)
    replace_for_good(history_runtime, "kept_file_workspace", _kept_files)
    kept_panels.read_kept_panels()


def carry_list_updates(source: Path, copy: Path, *, root: Path | None = None) -> None:
    """Leave what the log (`root`'s when named) says of `source`'s list updates, of its goals and
    of what was decided of its inputs beside its copy `copy`, as a backup does, so whoever first
    reads or opens the copy has it on their own log. A copy that already has such a record, its
    source not read or opened yet, keeps it. Either comes under the id the copy's manifest names it
    by. Its Panels go with it (`kept_panels`)."""
    record, machine = copy / carried_record.FOLDER, root or data_root()
    kept_panels.carry_panels(source, copy, machine)
    lists, own = record / carried_record.TABLE, None
    here = holding() if root is None or root == data_root() else None
    taken = here is not None and source.resolve() in _TAKEN.get(here, {})
    if (taken or not lists.is_dir()) and (machine / "machine" / "log.sqlite").is_file():
        with read_committed_log(machine) as log:
            own = workspace_of(log, source)
    found = None if own is None else carried_record.read(machine, own)
    if found is not None:
        months = [(at, _list_updates(rows)) for at, rows in found[1]]
    elif lists.is_dir():
        months = [(one.stem, parquet.read_table(one)) for one in sorted(lists.iterdir())]
    else:
        return
    if own is not None:
        carry_factor_rows(machine, own, source, copy)
    named = named_workspace_id(copy)
    for month, rows in months:
        if rows.num_rows:
            lists.mkdir(parents=True, exist_ok=True)
            told = [json.loads(one) for one in rows["event"].to_pylist()]
            if named is not None:
                told = _told_as(told, named)
            events = pa.array([json.dumps(one) for one in told])
            parquet.write_table(rows.set_column(1, "event", events), lists / f"{month}.parquet")
            (record / MARK).write_bytes(b"")


def _list_updates(rows: pa.Table) -> pa.Table:
    """Of a month of a record, what a list's life is told in and the kinds of it."""

    def kind(event: dict[str, Any]) -> str:
        registered = event["type"] == "definition.registered"
        return str(event["subject_id"] if registered else event["type"])

    told = [json.loads(one) for one in rows["event"].to_pylist()]
    return rows.filter([kind(one).removeprefix("event_type/") in KINDS for one in told])


def _told_as(told: list[dict[str, Any]], named: str) -> list[dict[str, Any]]:
    """Events of a record as those of the workspace `named`. One another workspace was told of
    becomes an event of its own, so a log can hold both."""
    moved = {
        one["event_id"]: str(uuid.uuid5(uuid.UUID(one["event_id"]), named))
        for one in told
        if one["workspace_id"] not in {named, None}
    }
    for one in told:
        one["event_id"] = moved.get(one["event_id"], one["event_id"])
        one["cause"] = moved.get(one["cause"], one["cause"])
        one["workspace_id"] = named if one["workspace_id"] is not None else None
    return told
