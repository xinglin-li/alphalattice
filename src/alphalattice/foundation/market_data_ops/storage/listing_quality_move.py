"""The earlier releases' `data_quality`, brought to the lake's `listing_quality`.

Every row is carried, a company's that was never refused among them: those of the workspace's
lists, and those of the companies asked about, whose store has the same table and which the lake
knows by listings of their own. A row's `latest_session`, a session the prices themselves name,
had no reader and is not carried.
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

from . import listing_quality as quality
from .listing_ids import asked_listing, world_listing

_OLD: Final = (
    "SELECT listing_id, quality_state AS judgement, summary, updated_at AS observed_at"
    " FROM data_quality"
)
_HELD: Final = (
    "SELECT count(*) FROM duckdb_tables() WHERE database_name = current_database()"
    " AND schema_name = 'main' AND table_name = 'data_quality'"
)


type _Judged = Iterator[tuple[pa.Table, Callable[[str], str]]]


def _old(moving: Moving) -> _Judged:
    """Each store's judgements, and how the lake names its listings."""
    yield from _judged(moving.source, world_listing)
    if moving.asked is not None:
        yield from _judged(moving.asked, asked_listing)


def _judged(
    store: Callable[[], AbstractContextManager[Any]], named: Callable[[str], str]
) -> _Judged:
    """One store's judgements; none where it has no such table."""
    with store() as connection:
        if storage.first(connection.execute(_HELD))[0]:
            yield connection.sql(_OLD).to_arrow_table(), named


def carry(moving: Moving) -> None:
    """Lay down each judgement as the lake keeps it."""
    rows = [quality.rows_of(moving.workspace_id, old, named) for old, named in _old(moving)]
    moving.keep(quality.TABLE, pa.concat_tables(rows))


def proof(moving: Moving) -> Iterator[tuple[Digest, Digest]]:
    """The judgements in both stores together, and all that was laid down."""
    said = "judgement, summary, epoch_us(observed_at)"
    stores = []
    for old, named in _old(moving):
        was = old["listing_id"].to_numpy(zero_copy_only=False)
        ids = pa.array(map(named, was), pa.string())
        stores.append(old.append_column("id", ids))
    with beside(old=pa.concat_tables(stores), new=moving.kept(quality.TABLE)) as both:
        yield (
            digest(both, f"SELECT '{moving.workspace_id}' AS whose, id, {said} FROM old"),
            digest(both, f"SELECT workspace_id, listing_id, {said} FROM new"),
        )


def take(moving: Moving) -> None:
    """Admit them to the lake. Where it holds a later judgement of a company, as after an old
    backup is restored beside a newer data root, the later one stands."""
    rows = moving.kept(quality.TABLE)
    if rows.num_rows:
        dropped = quality.admit(moving.port(), moving.workspace_id, rows)
        if dropped.keys() - {"older"}:
            raise ValueError(f"{quality.NOT_KEPT}: {dropped}")


def moved_family() -> MovedFamily:
    """The family `data_quality` moves in, alone."""
    return MovedFamily("listing-quality", ("data_quality",), carry, proof, take)


__all__ = ["carry", "moved_family", "proof", "take"]
