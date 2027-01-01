"""What a workspace's updates measured and took, on its way to the lake.

A writer journals a row in the transaction that writes the prices it speaks of (`record`), so
neither stands without the other, and the update's publish takes both to the lake (`publish`).
`own_records` says what the four kinds are and reads them.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator, Mapping
from datetime import UTC, date, datetime, timedelta
from typing import Any, Final, NamedTuple

import pyarrow as pa
import pyarrow.compute as pc

from alphalattice.control.workspace_runtime.database import table_columns
from alphalattice.foundation.data_layer import world_tables
from alphalattice.foundation.data_layer.log import define_in
from alphalattice.foundation.data_layer.store import StorePort, stage
from alphalattice.kernel import storage

from .listing_ids import ASKED, world_listing

JOURNAL: Final = "market_delta"
"""The workspace's journal of unpublished market writes (duckdb.MARKET_DELTA)."""
NOT_KEPT: Final = "market_data.own_record_not_kept"
QUALITY: Final = "quality_measure"
SERIES: Final = "series_revision"
REBASE: Final = "price_rebase"
REFERENCE: Final = "reference_reading"


class Kind(NamedTuple):
    """One of the four."""

    old: str
    """The table an earlier release kept it in."""
    moment: str
    """That table's name of when it was observed."""
    key: tuple[str, ...]
    """What names a row there; of two rows of one name the one written later stands."""
    at: str = "observed_at"
    """The lake's column of that moment. `observed_at` orders the lake's rows, and a row written
    where the clock had not moved on stands a little later there (`later`)."""


KINDS: Final[Mapping[str, Kind]] = {
    QUALITY: Kind(
        "current_universe_quality_admission",
        "evaluated_at",
        ("onboarding_id", "listing_id"),
        at="measured_at",
    ),
    SERIES: Kind("provider_adjusted_series_revision", "observed_at", ("receipt_hash",)),
    REBASE: Kind("raw_bar_rebase", "observed_at", ("receipt_hash",)),
    REFERENCE: Kind("market_reference_current", "updated_at", ("reference_id",)),
}
_SOURCES: Final = {
    "workspace-checks": "What a workspace's own checks said of a company's prices.",
    "workspace-updates": "What a workspace's own updates read of a company's prices.",
}
_ARROW: Final = {
    "VARCHAR": pa.string(),
    "UUID": pa.string(),
    "DATE": pa.date32(),
    "DOUBLE": pa.float64(),
    "INTEGER": pa.int64(),
    "BOOLEAN": pa.bool_(),
    "TIMESTAMP WITH TIME ZONE": pa.timestamp("us", tz="UTC"),
}


def schema(table: str) -> pa.Schema:
    """The table's own columns, as rows are staged for it."""
    declared = world_tables.WORLD[table].declared
    assert declared is not None
    return pa.schema([(name, _ARROW[said.kind]) for name, said in declared.columns.items()])


def back(table: str) -> dict[str, str]:
    """The earlier releases' name of each column they had, by this table's."""
    kind = KINDS[table]
    named = {"known_as": "listing_id", kind.at: kind.moment}
    ours = {"workspace_id", "listing_id", "observed_at"} - {kind.at}
    own = (name for name in schema(table).names if name not in ours)
    return {name: named.get(name, name) for name in own}


def old_schema(table: str) -> pa.Schema:
    """The columns of the earlier releases' table: a moment there has no zone, and is UTC."""
    kinds = schema(table)
    fields = []
    for name, old in back(table).items():
        kind = kinds.field(name).type
        fields.append((old, pa.timestamp("us") if pa.types.is_timestamp(kind) else kind))
    return pa.schema(fields)


def record(connection: Any, table: str, rows: Iterable[Mapping[str, Any]]) -> None:
    """Journal rows of a kind, given in the earlier releases' words, in the transaction that is
    open on `connection`: the update's publish takes them to the lake."""
    moment = KINDS[table].moment
    given = [{**row, moment: _utc(row[moment])} for row in rows]
    if not given:
        return
    texts = [json.dumps(row, default=lambda day: day.isoformat(), sort_keys=True) for row in given]
    connection.execute(
        f"INSERT INTO {JOURNAL} (seq, kind, observed_at, revision_id)"
        f" SELECT nextval('{JOURNAL}_seq'), ?, unnest(?::TIMESTAMP[]), unnest(?::VARCHAR[])",
        [table, [row[moment] for row in given], texts],
    ).complete()


def _utc(at: datetime) -> datetime:
    """A moment in UTC, without its zone."""
    return at if at.tzinfo is None else at.astimezone(UTC).replace(tzinfo=None)


def journaled(connection: Any, table: str, through: int | None = None) -> pa.Table:
    """The rows of a kind that a publish has not taken yet, or through one of the journal's: of
    those of one name the last."""
    if not table_columns(connection, JOURNAL):
        return old_schema(table).empty_table()
    texts = connection.execute(
        f"SELECT revision_id AS said FROM {JOURNAL} WHERE kind = ? AND (? IS NULL OR seq <= ?)"
        " ORDER BY seq",
        [table, through, through],
    ).fetchnumpy()["said"]
    said = json.loads(f"[{','.join(texts)}]")
    kept, key = old_schema(table), KINDS[table].key
    last = {tuple(row[name] for name in key): row for row in said}
    return pa.table(
        {
            field.name: pa.array([_read(row[field.name], field.type) for row in last.values()])
            if len(last)
            else pa.array([], field.type)
            for field in kept
        }
    ).cast(kept)


def _read(value: Any, kind: pa.DataType) -> Any:
    """A value as JSON gave it back."""
    if value is None:
        return pa.scalar(None, kind)
    if pa.types.is_timestamp(kind):
        value = datetime.fromisoformat(value)
    elif pa.types.is_date(kind):
        value = date.fromisoformat(value)
    return pa.scalar(value, kind)


def worded(workspace_id: str, table: str, rows: pa.Table, *, asked: bool = False) -> pa.Table:
    """Rows in the earlier releases' words, as the lake's table takes them: those of the names a
    workspace asked about stand apart from its lists' own."""
    own = rows["listing_id"].cast(pa.string())
    known = pc.binary_join_element_wise(ASKED, own, "") if asked else own
    ids = map(world_listing, known.to_numpy(zero_copy_only=False))
    columns = {name: rows[old] for name, old in back(table).items() if name != "known_as"}
    columns |= {
        "workspace_id": pa.repeat(pa.scalar(workspace_id), len(own)),
        "listing_id": pa.array(ids, pa.string()),
        "known_as": known,
        "observed_at": rows[KINDS[table].moment],
    }
    kept = schema(table)
    zoned = {
        field.name: pc.assume_timezone(columns[field.name].cast(pa.timestamp("us")), "UTC")
        for field in kept
        if pa.types.is_timestamp(field.type)
    }
    return pa.table({name: (columns | zoned)[name] for name in kept.names}).cast(kept)


def publish(
    port: StorePort, connection: Any, workspace_id: str, through: int | None, *, asked: bool
) -> dict[str, int]:
    """Take the journal's rows of each kind to the lake, in the publish's own commit; the rows
    each table took."""
    taken = {}
    for table in ("quality_measure", "series_revision", "price_rebase", "reference_reading"):
        rows = journaled(connection, table, through)
        if rows.num_rows:
            said = later(port, table, worded(workspace_id, table, rows, asked=asked))
            taken[table] = admit(port, workspace_id, table, said)
    return {table: rows for table, rows in taken.items() if rows}


def later(port: StorePort, table: str, rows: pa.Table) -> pa.Table:
    """The rows, each later than the version of its key that stands: the lake orders by the
    moment, and a value may be read twice at one."""
    key = list(world_tables.WORLD[table].key)
    if "observed_at" in key:
        whose = pa.table({one: rows[one].cast(pa.string()) for one in key if one != "observed_at"})
        held = _standing(port, table, whose, "receipt_hash, epoch_us(observed_at) AS at_us")
        return apart(rows, whose, held)
    standing = _standing(port, table, rows.select(key), "observed_at AS stands")
    told, kept = rows.join(standing, key), rows.schema
    at, stands = told["observed_at"], told["stands"].cast(kept.field("observed_at").type)
    after = pc.add(stands, pa.scalar(timedelta(microseconds=1), pa.duration("us")))
    moved = pc.if_else(pc.fill_null(pc.greater(after, at), False), after, at)
    place = told.schema.get_field_index("observed_at")
    return told.set_column(place, "observed_at", moved).select(kept.names).cast(kept)


def _standing(port: StorePort, table: str, given: pa.Table, what: str) -> pa.Table:
    """What the lake holds of the companies of `given`, whose columns are the part of the key
    asked for, as text."""
    said = ", ".join(f"CAST({one} AS VARCHAR) AS {one}" for one in given.column_names)
    with storage.cursor(port.lake) as cursor:
        cursor.register("own_given", given)
        try:
            found: pa.Table = cursor.sql(
                f"SELECT * FROM (SELECT {said}, {what} FROM {table}_latest)"
                f" SEMI JOIN own_given USING ({', '.join(given.column_names)})"
            ).to_arrow_table()
        finally:
            cursor.unregister("own_given")
    return found


def apart(rows: pa.Table, whose: pa.Table, standing: pa.Table) -> pa.Table:
    """The rows of a table keyed by the moment, no two receipts of a company at one: an update that
    reads a series twice says both at its own moment, and the second comes a microsecond later. A
    receipt that stands keeps the moment it has there. `whose` is the rest of each row's key."""
    place = rows.schema.get_field_index("observed_at")
    own = rows["observed_at"].cast(pa.int64())
    held: dict[tuple[str, ...], dict[str, int]] = {}
    for *key, receipt, us in _each(standing, [*whose.column_names, "receipt_hash", "at_us"]):
        held.setdefault(tuple(key), {})[receipt] = us
    moments = []
    given = whose.append_column("receipt_hash", rows["receipt_hash"]).append_column("at_us", own)
    for *key, receipt, us in _each(given, given.column_names):
        receipts = held.setdefault(tuple(key), {})
        if receipt not in receipts:
            taken = set(receipts.values())
            while us in taken:
                us += 1
            receipts[receipt] = us
        moments.append(receipts[receipt])
    kind = rows.schema.field("observed_at").type
    return rows.set_column(
        place, rows.schema.field(place), pa.array(moments, pa.int64()).cast(kind)
    )


def _each(rows: pa.Table, names: list[str]) -> Iterator[tuple[Any, ...]]:
    """The rows' values of these columns."""
    columns = (rows[name].to_numpy(zero_copy_only=False).tolist() for name in names)
    return zip(*columns, strict=True)


def admit(port: StorePort, workspace_id: str, table: str, rows: pa.Table) -> int:
    """Write rows of a kind to `port`'s lake; how many it did not hold.

    Raises:
        ValueError: `market_data.own_record_not_kept` where the lake refuses one.
    """
    declared = world_tables.WORLD[table].declared
    assert declared is not None
    with port.log.unit() as con:
        source = declared.source
        provider = define_in(
            port.log, con, "provider", source, _SOURCES[source], workspace=workspace_id
        )
    with stage(port.root, table, provider, rows) as staged:
        done = port.commit(staged)
    if done.dropped:
        raise ValueError(f"{NOT_KEPT}: {table} {done.dropped}")
    return int(done.rows)
