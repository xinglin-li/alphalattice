"""A workspace's Panels for a copy another data root opens, and for a seed built with no Host.

What the log says of them, and what was measured of their factors, lie beside the workspace, where
no product looks. Whoever first reads or opens the copy in these tests has them on their own log
and lake. A seed built with no Host has no lake, so its rows lie there from the start."""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import duckdb
import pyarrow as pa
from pyarrow import parquet

from alphalattice.foundation.data_layer import history, history_runtime, reading
from alphalattice.foundation.data_layer.list_updates import tell, workspace_of
from alphalattice.foundation.data_layer.log import HostLog, read_committed_log
from alphalattice.foundation.data_layer.panels import EVENTS
from alphalattice.foundation.feature_engine.panels import availability
from alphalattice.foundation.market_data_ops.storage import world_reads
from alphalattice.kernel import storage

FOLDER = Path("held-state") / "panels-of-the-tests"
_EVENTS, _ROWS = FOLDER / "events.json", FOLDER / "availability.parquet"
_KEEP, _STANDING = availability.keep, availability.standing
_KEY = ["cross_section_identity", "catalog_hash", "policy_hash", "session_date", "factor_id"]
_KINDS = ", ".join(f"'{kind}'" for kind in EVENTS)
_TOLD = (
    "SELECT type, subject_id, occurred_us, attrs FROM event WHERE workspace_id = ?"
    f" AND type IN ({_KINDS}) ORDER BY seq"
)
_LATEST = (
    f"SELECT {availability.STOOD}, held.measured_at FROM panel_availability_latest held"
    " WHERE workspace_id = ?"
)


def carry_panels(source: Path, copy: Path, root: Path) -> None:
    """Leave what the log and the lake of `root` say of `source`'s Panels beside its `copy`. A copy
    whose source no log there knows a Panel of keeps what it was copied with."""
    if not (root / "machine" / "log.sqlite").is_file():
        return
    with read_committed_log(root) as log:
        own = workspace_of(log, source)
        told = [] if own is None else [list(row) for row in log.execute(_TOLD, (own,))]
    if not told:
        return
    (copy / FOLDER).mkdir(parents=True, exist_ok=True)
    (copy / _EVENTS).write_text(json.dumps(told), encoding="utf-8")
    port = history.store()
    if port is not None and Path(port.root).resolve() == root.resolve():
        with storage.cursor(port.lake) as cursor:
            _lay(copy, cursor.sql(_LATEST, params=[own]).to_arrow_table())
    elif (root / "machine" / "catalog.sqlite").is_file():
        session = reading.reading_session(root, log=False)
        assert session is not None
        try:
            _lay(copy, session.sql(_LATEST, params=[own]).to_arrow_table())
        finally:
            session.close()


def _lay(copy: Path, rows: pa.Table) -> None:
    """Keep the rows; a file a copy shares with its seed is replaced, never written into."""
    if rows.num_rows:
        (copy / FOLDER).mkdir(parents=True, exist_ok=True)
        staged = (copy / _ROWS).with_suffix(".new")
        parquet.write_table(rows, staged)
        staged.replace(copy / _ROWS)


def take_in(folder: Path, workspace_id: str, log: HostLog) -> None:
    """Tell the log of a kept copy's Panels, where it knows none of this workspace."""
    if (folder / _EVENTS).is_file() and not log.read(f"{_TOLD} LIMIT 1", (workspace_id,)):
        with log.unit() as connection:
            for type_, subject, at, attrs in json.loads((folder / _EVENTS).read_bytes()):
                minted = {"definition_ids", "catalog_snapshot"}
                said = {k: v for k, v in json.loads(attrs).items() if k not in minted}
                tell(log, connection, EVENTS, workspace_id, type_, subject, said, occurred_us=at)


class _Beside:
    """The rows of a workspace no Host has open, read and written as the lake's are."""

    def __init__(self, folder: Path, workspace_id: str) -> None:
        self.folder, self.log = folder, history_runtime.held()
        self.lake = duckdb.connect(config={"TimeZone": "UTC"})
        empty = availability.dated(availability.SCHEMA.empty_table(), None)
        path = folder / _ROWS
        rows = parquet.read_table(path).cast(empty.schema) if path.is_file() else empty
        self.rows = _newest(rows, _of_the_lake(workspace_id, empty.schema))
        whose = pa.repeat(pa.scalar(workspace_id), len(self.rows))
        whole = self.rows.append_column("workspace_id", whose)
        self.lake.register("whole", whole)
        self.lake.execute(
            "CREATE TABLE panel_availability_latest AS "
            "SELECT * RENAME (status AS judgement) FROM whole"
        )
        self.lake.unregister("whole")  # another cursor sees a table, never a registered one


def _of_the_lake(workspace_id: str, schema: pa.Schema) -> pa.Table:
    """What a Host this process opened and closed since has left there of the workspace."""
    with history_runtime.catalog_session() as cursor:
        if cursor is None:
            return schema.empty_table()
        held = cursor.sql(_LATEST, params=[workspace_id]).to_arrow_table()
        return held.select(schema.names).cast(schema)


def _newest(beside: pa.Table, held: pa.Table) -> pa.Table:
    """Each measure once, by the build that began last; the lake's where they began together."""
    if not held.num_rows:
        return beside
    with duckdb.connect(config={"TimeZone": "UTC"}) as connection:
        connection.register("beside", beside)
        connection.register("held", held)
        rows = connection.sql(
            "SELECT * EXCLUDE (first) FROM (SELECT 0 AS first, * FROM held UNION ALL BY NAME"
            " SELECT 1 AS first, * FROM beside) QUALIFY row_number() OVER"
            f" (PARTITION BY {', '.join(_KEY)} ORDER BY measured_at DESC NULLS LAST, first) = 1"
        )
        return rows.to_arrow_table().select(beside.schema.names).cast(beside.schema)


def _beside(workspace_id: str | None) -> _Beside | None:
    """Where the rows of the workspace stand while this process has no lake open."""
    if workspace_id is None or history.store() is not None:
        return None
    folder = world_reads._folder(workspace_id)
    return None if folder is None else _Beside(folder, workspace_id)


def _keep(workspace_id: str, rows: pa.Table, at: Any, *, named: Mapping[str, Any]) -> None:
    beside = _beside(workspace_id)
    if beside is None:
        _in_the_lake(workspace_id)
        _KEEP(workspace_id, rows, at, named=named)
        return
    left = beside.rows.join(rows.select(_KEY), _KEY, join_type="left anti")
    new = availability.dated(rows, at)
    _lay(beside.folder, pa.concat_tables([left.select(new.schema.names), new]))
    beside.log.append(dict(named))


def _standing(workspace_id: str | None, **asked: Any) -> pa.Table:
    beside = _beside(workspace_id)
    if beside is None:
        _in_the_lake(workspace_id)
        return _STANDING(workspace_id, **asked)
    with _reading(beside):
        return _STANDING(workspace_id, **asked)


@contextmanager
def _reading(beside: _Beside) -> Iterator[None]:
    held = availability.history
    availability.history = SimpleNamespace(store=lambda: beside)
    try:
        yield
    finally:
        availability.history = held
        beside.lake.close()


def _in_the_lake(workspace_id: str | None) -> None:
    """Admit a kept copy's rows to the lake that is open, where it has none of this workspace."""
    port = history.store()
    if port is None or workspace_id is None:
        return
    folder = world_reads._folder(workspace_id)
    if folder is None or not (folder / _ROWS).is_file():
        return
    with storage.cursor(port.lake) as cursor:
        there = storage.first(cursor.execute(f"SELECT count(*) FROM ({_LATEST})", [workspace_id]))
    if not there[0]:
        schema = availability.dated(availability.SCHEMA.empty_table(), None).schema
        rows = parquet.read_table(folder / _ROWS).select(schema.names).cast(schema)
        provider = availability.source(port, workspace_id)
        assert not availability.admit(port, workspace_id, rows, provider=provider)


def read_kept_panels() -> None:
    """From now on in this process a workspace no Host has open reads and writes its rows beside
    it, and one a Host opens brings them."""
    availability.keep, availability.standing = _keep, _standing


def lay_on(root: Path, folder: Path, workspace_id: str) -> None:
    """Have a data root a Host will serve this workspace on, in another process, hold its Panels
    before that Host starts."""
    if not (folder / _EVENTS).is_file():
        return
    with history.own_root(root):
        history.open_history(workspace_id, folder.name, folder, root=root)
        try:
            take_in(folder, workspace_id, history.held())
            _in_the_lake(workspace_id)
        finally:
            history.close_history()


__all__: Sequence[str] = ("FOLDER", "carry_panels", "lay_on", "read_kept_panels", "take_in")
