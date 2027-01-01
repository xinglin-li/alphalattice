"""The factor rows of a kept workspace, which a copy brings to whichever data root opens it."""

from __future__ import annotations

import json
import shutil
import weakref
from contextlib import nullcontext
from datetime import date
from pathlib import Path
from typing import Any

import pyarrow as pa

import alphalattice.foundation.data_layer.arrays as arrays
from alphalattice.foundation.data_layer.array_uses import BUILD_RECEIPTS
from alphalattice.foundation.data_layer.history_runtime import holding, store
from alphalattice.foundation.data_layer.list_updates import workspace_of
from alphalattice.foundation.data_layer.log import HostLog, read_committed_log
from alphalattice.foundation.data_layer.root import data_root
from alphalattice.foundation.feature_engine.storage import carried_values, lake_values
from alphalattice.kernel.identity import blake3_filename

RECEIPTS = Path("held-state") / "receipts-of-the-tests"
_BUILDS = "builds.json"
_ADMIT = carried_values.admit
_BROUGHT: weakref.WeakKeyDictionary[HostLog, set[tuple[Path, str]]] = weakref.WeakKeyDictionary()
"""By log, each folder whose factor rows it made choices of, and of which workspace."""
_READ: weakref.WeakKeyDictionary[HostLog, set[tuple[Path, str]]] = weakref.WeakKeyDictionary()
"""By log, each folder whose builds' receipts it keeps, and of which workspace."""


def carry_factor_rows(machine: Path, workspace: str, source: Path, copy: Path) -> None:
    """Leave the factor rows `workspace` reads on the data root `machine` in the copy `copy` of
    its folder `source`, as a restore leaves them for the first Host, and beside them what their
    builds read. Rows left in `source` stay as they were copied while neither this log brought
    them nor a Host on `machine` opened that folder."""
    log = holding() if machine == data_root() else None
    source = source.resolve()
    left = (source / carried_values.FOLDER).is_dir()
    if left and not _taken_in(machine, log, source, workspace):
        return
    folder, beside = copy / carried_values.FOLDER, copy / RECEIPTS
    for one in (folder, beside):
        shutil.rmtree(one, ignore_errors=True)
    named: set[str] = set()
    for name, _, rows in carried_values.read(
        workspace, lambda _: False, None if log is not None else machine
    ):
        assert rows is not None
        folder.mkdir(parents=True, exist_ok=True)
        arrays.write_parquet_file(folder / name, rows)
        named.update(rows.column("receipt").unique().to_pylist())
    with nullcontext() if log is not None else read_committed_log(machine) as connection:

        def read(sql: str, values: tuple[Any, ...]) -> list[Any]:
            if log is not None:
                return list(log.read(sql, values))
            return list(connection.execute(sql, values).fetchall())

        made = _builds(read, workspace)
        beside.mkdir(parents=True, exist_ok=True)
        (beside / _BUILDS).write_text(json.dumps({one.event_id: one.receipts for one in made}))
        for digest in named.union(one.receipts for one in made):
            body = arrays.read_packed(machine, read, digest, packed_only=True)
            (beside / f"{blake3_filename(digest)}.bin").write_bytes(body)


def _taken_in(machine: Path, log: HostLog | None, source: Path, workspace: str) -> bool:
    if log is not None:
        return (source, workspace) in _BROUGHT.get(log, set())
    if not (machine / "machine" / "log.sqlite").is_file():
        return False
    with read_committed_log(machine) as connection:
        return workspace_of(connection, source) == workspace


def _builds(read: Any, workspace: str) -> list[lake_values.Build]:
    return lake_values.builds(read, workspace, first=date.min, last=date.max, by_us=2**62)


def bring_factor_rows(folder: Path, named: str, log: HostLog) -> None:
    """Make the factor rows left in a kept workspace's `folder` the choices of `named` on this
    log, once a Host's store is open, and leave them there for the next log. What their builds read
    comes at once, as a restore brings it before the record that tells of a build. A copy of a copy
    has its builds under other ids (`registries.carry_list_updates`), so each is found by what it
    read."""
    kept, brought = folder / carried_values.FOLDER, _BROUGHT.setdefault(log, set())
    if not kept.is_dir() or (folder, named) in brought:
        return
    if (folder, named) not in (read := _READ.setdefault(log, set())):
        read.add((folder, named))
        for body in sorted((folder / RECEIPTS).glob("*.bin")):
            payload = body.read_bytes()
            arrays.keep_packed(data_root(), log, payload, use=BUILD_RECEIPTS, workspace=named)
    if store() is None:
        return
    brought.add((folder, named))
    read_by = json.loads((folder / RECEIPTS / _BUILDS).read_text())
    here = {one.receipts: one.event_id for one in _builds(log.read, named)}
    aside = Path(shutil.copytree(kept, kept.with_name("factors-of-the-tests")))
    ids = {event: here[receipts] for event, receipts in read_by.items()}
    for path in sorted(kept.iterdir()):
        event, *counts = path.name.rsplit("-", 2)
        rows = arrays.parquet_table(path.read_bytes())
        place = rows.column_names.index("replaced_by")
        after = [one and ids[one] for one in rows.column(place).to_pylist()]
        path.unlink()
        arrays.write_parquet_file(
            path.with_name("-".join((ids[event], *counts))),
            rows.set_column(place, rows.schema.field(place), pa.array(after, pa.string())),
        )
    _ADMIT(folder, named)
    aside.rename(kept)


def admit_factor_rows(workspace: Path, named: str) -> int:
    """`carried_values.admit` at a Host's open, which takes the rows left in a kept workspace as
    `bring_factor_rows` does, and those of a restore as the product does."""
    log = holding()
    if log is None or not (workspace / RECEIPTS).is_dir():
        return _ADMIT(workspace, named)
    bring_factor_rows(workspace.resolve(), named, log)
    return 0


__all__ = ["RECEIPTS", "admit_factor_rows", "bring_factor_rows", "carry_factor_rows"]
