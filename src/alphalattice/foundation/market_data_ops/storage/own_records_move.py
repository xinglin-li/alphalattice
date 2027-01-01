"""The earlier releases' tables of a workspace's own measures and receipts, brought to the lake.

Every row is carried as it stands, those of the workspace's lists and those of the names it asked
about, whose store has the same tables.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Final

import pyarrow as pa

from alphalattice.control.workspace_runtime.database import table_columns
from alphalattice.foundation.data_layer.store_move import (
    Digest,
    MovedFamily,
    Moving,
    beside,
    digest,
)

from . import own_records

TABLES: Final = tuple(kind.old for kind in own_records.KINDS.values())


def _stores(moving: Moving, table: str) -> Iterator[tuple[pa.Table, bool]]:
    """A kind's rows in each store that has its table, and whether it is the asked names'."""
    for store, asked in ((moving.source, False), (moving.asked, True)):
        if store is None:
            continue
        with store() as connection:
            if table_columns(connection, own_records.KINDS[table].old):
                yield own_records.of_old(connection, table), asked


def _held(moving: Moving, table: str) -> pa.Table:
    """Every row of a kind, as the lake takes it."""
    rows = [own_records.schema(table).empty_table()]
    for old, asked in _stores(moving, table):
        rows.append(own_records.worded(moving.workspace_id, table, old, asked=asked))
    return pa.concat_tables(rows)


def carry(moving: Moving) -> None:
    """Lay down each kind's rows as the lake keeps them."""
    for table in own_records.KINDS:
        moving.keep(table, _held(moving, table))


def proof(moving: Moving) -> Iterator[tuple[Digest, Digest]]:
    """Every value of every row, as the stores hold them now and as they were laid down."""
    for table in own_records.KINDS:
        kept = own_records.old_schema(table)
        said = ", ".join(kept.names)
        for old, asked in _stores(moving, table):
            with beside(old=old.cast(kept), new=moving.kept(table)) as both:
                yield (
                    digest(both, f"SELECT {said} FROM old"),
                    digest(both, own_records.in_old_words(table, "new", asked=asked)),
                )


def take(moving: Moving) -> None:
    """Admit them to the lake, one kind after another; what it holds already adds nothing."""
    for table in own_records.KINDS:
        rows = moving.kept(table)
        if rows.num_rows:
            port = moving.port()
            own_records.admit(
                port, moving.workspace_id, table, own_records.later(port, table, rows)
            )


def moved_family() -> MovedFamily:
    """The family of a workspace's own measures and receipts."""
    return MovedFamily("own-records", TABLES, carry, proof, take)


__all__ = ["TABLES", "carry", "moved_family", "proof", "take"]
