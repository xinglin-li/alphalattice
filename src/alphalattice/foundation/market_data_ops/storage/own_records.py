"""What a workspace's updates measured and took, in declared tables of the lake.

Four kinds, each row its workspace's own: the measures a company's prices were taken in on
(`quality_measure`), each change of its adjusted series (`series_revision`), each split that
brought its stored prices to another basis (`price_rebase`), and the market reference an update
read (`reference_reading`). A writer journals a row in the transaction that writes the prices it
speaks of (`record`), so neither stands without the other, and the update's publish takes both to
the lake (`publish`). A reader is handed them in the words and types of the earlier releases' own
tables (`placed`), which a store that was not brought over, and a research input frozen from one,
answers from; those an upgrade left for the release before answer nothing.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from itertools import count
from pathlib import Path
from typing import Any, Final

import pyarrow as pa

from alphalattice.control.workspace_runtime.database import (
    ASKED_NAMES_DATABASE_FILENAME,
    table_columns,
)
from alphalattice.foundation.data_layer import world_tables
from alphalattice.foundation.data_layer.store_move import left

from . import world_reads
from .listing_ids import ASKED
from .own_record_rows import (
    KINDS,
    NOT_KEPT,
    QUALITY,
    REBASE,
    REFERENCE,
    SERIES,
    Kind,
    admit,
    back,
    journaled,
    later,
    old_schema,
    record,
    schema,
    worded,
)

_PLACES: Final = count()


@contextmanager
def placed(
    connection: Any, database: Path, table: str, where: str = "true", params: Sequence[Any] = ()
) -> Iterator[str]:
    """The relation, in a session of the workspace's store `database`, of the rows of a kind that
    workspace has and `where` keeps, in the words of the earlier releases' table. A row its update
    has not published yet stands before the published one of its name; of a research input those
    there were when it was frozen."""
    kind, kept = KINDS[table], old_schema(table)
    waiting = journaled(connection, table)
    if table_columns(connection, kind.old) and kind.old not in left(database.parent):
        stands = of_old(connection, table, where, params)
    else:
        stands = _of_lake(database, table, where, params)
    if waiting.num_rows:
        key = list(kind.key)
        stands = stands.join(waiting.select(key), key, join_type="left anti")
    parts = _picked(connection, waiting, where, params), stands
    name = f"own_{table}_{next(_PLACES)}"
    connection.register(
        name, pa.concat_tables([one.select(kept.names).cast(kept) for one in parts])
    )
    try:
        yield name
    finally:
        connection.unregister(name)


def _picked(connection: Any, rows: pa.Table, where: str, params: Sequence[Any]) -> pa.Table:
    if not rows.num_rows:
        return rows
    connection.register("own_journaled", rows)
    try:
        return connection.sql(
            f"SELECT * FROM own_journaled WHERE {where}", params=[*params]
        ).to_arrow_table()
    finally:
        connection.unregister("own_journaled")


def of_old(
    connection: Any, table: str, where: str = "true", params: Sequence[Any] = ()
) -> pa.Table:
    """An earlier release's own rows; a column it did not have yet is empty."""
    old, kept = KINDS[table].old, old_schema(table)
    has = {name for name, _ in table_columns(connection, old)}
    said = ", ".join(name if name in has else f"NULL AS {name}" for name in kept.names)
    return connection.sql(
        f"SELECT {said} FROM {old} WHERE {where}", params=[*params]
    ).to_arrow_table()


def _of_lake(database: Path, table: str, where: str, params: Sequence[Any]) -> pa.Table:
    """What the lake holds of the workspace, of its lists or of the names it asked about."""
    database = world_reads.placed(database)
    whose, until = world_reads.workspace(database), world_reads.moment(database)
    with world_reads.session() as cursor:
        if cursor is None or whose is None:
            return old_schema(table).empty_table()
        asked = database.name == ASKED_NAMES_DATABASE_FILENAME
        rows = f"{table}_latest WHERE workspace_id = ?"
        if (
            until is not None
        ):  # as it stood then: a stage's rows reach the lake after the hour they were observed
            rows = (
                f"{table}_versions WHERE NOT retracted AND epoch_us(observed_at) <= {int(until)}"
                " AND workspace_id = ? QUALIFY row_number() OVER (PARTITION BY"
                f" {', '.join(world_tables.WORLD[table].key)} ORDER BY observed_at DESC) = 1"
            )
        return cursor.sql(
            f"SELECT * FROM ({in_old_words(table, f'(SELECT * FROM {rows})', asked=asked)})"
            f" WHERE {where}",
            params=[whose, *params],
        ).to_arrow_table()


def in_old_words(table: str, rows: str, *, asked: bool) -> str:
    """The query, in the words of the earlier releases' table, of the lake's `rows` of a kind that
    are of the workspace's lists, or of the names it asked about."""
    kinds, said = schema(table), []
    for name, old in back(table).items():
        value = name if name != "measured_at" else "coalesce(measured_at, observed_at)"
        if name == "known_as" and asked:
            value = f"substr(known_as, {len(ASKED) + 1})"
        elif pa.types.is_timestamp(kinds.field(name).type):
            value = f"timezone('UTC', {value})"
        said.append(f"{value} AS {old}")
    return f"SELECT {', '.join(said)} FROM {rows} WHERE starts_with(known_as, '{ASKED}') = {asked}"


__all__ = [
    "KINDS",
    "NOT_KEPT",
    "QUALITY",
    "REBASE",
    "REFERENCE",
    "SERIES",
    "Kind",
    "admit",
    "in_old_words",
    "later",
    "of_old",
    "old_schema",
    "placed",
    "record",
    "schema",
    "worded",
]
