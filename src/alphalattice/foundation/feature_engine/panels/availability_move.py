"""The earlier releases' `panel_cross_section_availability`, brought to the lake.

Each row comes as it is, with its digest, which its Panel's own is made of. Its hour is that of the
build that measured it: of its last revision, or of the first Panel of its binding. The table of
revisions held the digests of what was replaced and none of its numbers, so it gives those hours
and nothing else. Two older tables, whose rows were known by a Panel's binding, had their last row
written before the first release this upgrade reads: the plan refuses a store that has one.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from typing import Any, Final

import pyarrow as pa

from alphalattice.foundation.data_layer.store_move import (
    Digest,
    MovedFamily,
    Moving,
    beside,
    digest,
)
from alphalattice.kernel import storage

from . import availability

_NOW: Final = "panel_cross_section_availability"
_REVISED: Final = "panel_cross_section_availability_revision"
_BUILT: Final = "panel_materialization_receipt"
_BY_BINDING: Final = ("panel_factor_availability", "panel_factor_availability_revision")
TABLES: Final = (_NOW, _REVISED, *_BY_BINDING)
_ROWS: Final = ", ".join(availability.SCHEMA.names)


def _measured(standing: frozenset[str]) -> str:
    """The rows with their hours, from the tables a store has."""
    hours = []
    if _REVISED in standing:
        hours.append(
            f"(SELECT max(r.observed_at) FROM {_REVISED} r"
            " WHERE r.next_availability_hash = a.availability_hash"
            " AND r.cross_section_identity = a.cross_section_identity"
            " AND r.session_date = a.session_date AND r.factor_id = a.factor_id)"
        )
    if _BUILT in standing:
        hours.append(
            f"(SELECT min(b.observed_at) FROM {_BUILT} b"
            " WHERE b.panel_binding_hash = a.panel_binding_hash)"
        )
    # a build that came to nothing left rows and no Panel: they were measured after their session
    hours.append("a.session_date + INTERVAL 1 DAY")
    return (
        f"SELECT {_ROWS}, timezone('UTC', coalesce({', '.join(hours)})) AS measured_at"
        f" FROM {_NOW} a ORDER BY session_date, factor_id, cross_section_identity, catalog_hash"
    )


def _old(moving: Moving) -> list[pa.Table]:
    """The rows of the workspace's store, and of that of the companies asked about."""
    asked = moving.asked
    return [*_of(moving.source), *(() if asked is None else _of(asked))]


def _of(store: Callable[[], AbstractContextManager[Any]]) -> Iterator[pa.Table]:
    with store() as connection:
        (held,) = storage.first(
            connection.execute(
                "SELECT list(table_name) FROM duckdb_tables() WHERE schema_name = 'main'"
                " AND database_name = current_database()"
            )
        )
        standing = frozenset(held or ())
        if _NOW in standing:
            yield connection.sql(_measured(standing)).to_arrow_table()


def carry(moving: Moving) -> None:
    """Lay down each row as the lake keeps it."""
    empty = availability.dated(availability.SCHEMA.empty_table(), None)
    rows = [old.cast(empty.schema) for old in _old(moving)]
    moving.keep(availability.TABLE, pa.concat_tables([empty, *rows]))


def proof(moving: Moving) -> Iterator[tuple[Digest, Digest]]:
    """Every column of every row, in the stores and as it was laid down."""
    olds = _old(moving)
    if olds:
        said = f"{_ROWS}, epoch_us(measured_at) AS hour"
        with beside(old=pa.concat_tables(olds), new=moving.kept(availability.TABLE)) as both:
            yield digest(both, f"SELECT {said} FROM old"), digest(both, f"SELECT {said} FROM new")


def take(moving: Moving) -> None:
    """Admit them to the lake. Where it holds a later measure of a row, the later one stands."""
    rows = moving.kept(availability.TABLE)
    if rows.num_rows:
        port = moving.port()
        provider = availability.source(port, moving.workspace_id)
        dropped = availability.admit(port, moving.workspace_id, rows, provider=provider)
        if dropped.keys() - {"older"}:
            raise ValueError(f"{availability.NOT_KEPT}: {dropped}")


def moved_family() -> MovedFamily:
    """The family these tables move in."""
    return MovedFamily("panel-availability", TABLES, carry, proof, take)


__all__ = ["TABLES", "carry", "moved_family", "proof", "take"]
