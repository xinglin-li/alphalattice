"""The factor rows of one workspace: what its builds write, and what they left to read.

The Host's store is their one writer. Rows are read through `value_reads`, and the spans in which
a factor had no value from the receipts of the builds that worked them out: for a listing, a
session and a factor the newest build that worked it out says it.
"""

from __future__ import annotations

from collections.abc import Collection, Iterator, Sequence
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Any, Final

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import history_runtime as history
from alphalattice.foundation.data_layer import inputs
from alphalattice.foundation.data_layer.factor_view import Part
from alphalattice.foundation.data_layer.store import CHOICES, feature_table
from alphalattice.foundation.feature_engine.catalog.layer import FeatureCatalogLayer
from alphalattice.foundation.feature_engine.storage import (
    earlier_inputs,
    lake_values,
    value_reads,
)
from alphalattice.foundation.feature_engine.storage.contracts import FeatureMaterializationWrite
from alphalattice.foundation.feature_engine.storage.lake_values import RECEIPTS, Build
from alphalattice.foundation.feature_engine.storage.value_reads import ValueRows
from alphalattice.foundation.feature_engine.storage.value_writes import batch
from alphalattice.foundation.market_data_ops.storage import world_reads
from alphalattice.foundation.market_data_ops.storage.world import LATEST
from alphalattice.kernel.identity import integrity_blake3, tagged_blake3

EVER: Final = (date.min, date.max)
"""Every session."""
_TOLD: Final = (
    "part",
    "listing_id",
    "first_session",
    "last_session",
    "factor_ids",
    "ineligible",
)
WITHOUT: Final = pa.schema(
    [
        ("listing_id", pa.string()),
        ("catalog_hash", pa.string()),
        ("factor_id", pa.string()),
        ("reason", pa.string()),
        ("first_session", pa.date32()),
        ("last_session", pa.date32()),
    ]
)
"""A span in which a factor had no value: its catalog is its part's."""


_FOLD_ROWS: Final = 65_536
_ROWS: Final = pa.schema(
    [("listing_id", pa.string()), ("session_date", pa.date32()), ("input_digest", pa.string())]
)


class _TextBytes:
    """A text column's bytes, a run of rows at a time as they stand beside each other."""

    def __init__(self, text: pa.LargeStringArray) -> None:
        _, offsets, data = text.buffers()
        self._ends = np.frombuffer(offsets, np.int64)[text.offset : text.offset + len(text) + 1]
        self._data = memoryview(data) if data is not None else memoryview(b"")

    def __getitem__(self, rows: slice) -> memoryview:
        return self._data[self._ends[rows.start] : self._ends[rows.stop]]


def text_bytes(column: pa.Array | pa.ChunkedArray) -> _TextBytes:
    """The bytes of a text column's rows, each run of them one slice, without a copy a row."""
    text = column.cast(pa.large_string())
    if isinstance(text, pa.ChunkedArray):
        text = pa.concat_arrays([pa.array([], pa.large_string()), *text.chunks])
    return _TextBytes(text)


def _cut(fold: Any, cut: date, cuts: Sequence[date]) -> tuple[str, Any]:
    """The fold at a cut, and the one that goes on: a new one where the next cut is of another
    year."""
    later = [other for other in cuts if other > cut]
    ends = not later or later[0].year != cut.year
    return tagged_blake3(fold), integrity_blake3() if ends else fold


def builds_of(
    database: Path, within: tuple[date, date] = EVER, *, by_us: int = LATEST
) -> list[Build]:
    """The builds of the workspace in `database` begun by a moment that wrote a session in a
    span, the newest first."""
    database = world_reads.placed(database)
    workspace = world_reads.workspace(database)
    with history.log_reader() as (_, read):
        if workspace is None:
            return []
        first, last = within
        found = lake_values.builds(read, workspace, first=first, last=last, by_us=by_us)
        if (of := world_reads.frozen(database)) is None:
            return found
        unread = set(inputs.factors_unread(read, of.moment_us, by_us))
        return [one for one in found if one.event_id not in unread]


def receipts_of(
    database: Path,
    listings: Collection[str],
    within: tuple[date, date] = EVER,
    *,
    by_us: int = LATEST,
    columns: Sequence[str] = RECEIPTS.names,
) -> pa.Table:
    """What the builds of the workspace in `database` begun by a moment read for these listings'
    sessions in a span, the newest build first (`lake_values.receipts`)."""
    database = world_reads.placed(database)
    with earlier_inputs.opened(database, world_reads.frozen(database)) as own:
        told = None if own is None else earlier_inputs.receipts(own[0]).select(list(columns))
    if told is None:
        made = builds_of(database, within, by_us=by_us)
        with history.log_reader() as (root, read):
            told = lake_values.receipts(root, read, made, columns=columns)
    return told.filter(
        (pc.field("first_session") <= within[1])
        & (pc.field("last_session") >= within[0])
        & pc.field("listing_id").isin(sorted(listings))
    )


def rows_apart(database: Path) -> list[dict[str, Any]]:
    """The stored rows of the workspace in `database` that its newest sample worked out otherwise
    (`lake_values.rows_apart`), each `listing` by its world id."""
    workspace = world_reads.workspace(database)
    with history.log_reader() as (_, read):
        return [] if workspace is None else lake_values.rows_apart(read, workspace)


class FeatureValueStore:
    """What the builds of the workspace in `database` write and left."""

    def __init__(self, database: Path, layer: FeatureCatalogLayer) -> None:
        """Take the workspace's database, whose folder names it in the log, and the installed
        catalog's layer."""
        self.database = database
        self._layer = layer

    def persist(
        self, writes: Sequence[FeatureMaterializationWrite], *, began_us: int
    ) -> tuple[str, ...]:
        """Write a build's group of writes, its receipts and its event in one commit.

        Args:
            writes: The group, no session of a part's listing in two of them.
            began_us: When the build began, in microseconds.

        Returns:
            The receipts' hashes, by part, listing and key.

        Raises:
            DataError: `feature.values_need_host` when no Host holds the store to write.
        """
        port, workspace = history.store(), world_reads.workspace(self.database)
        if port is None or workspace is None:
            raise DataError(
                "factor values are written by the workspace's Host; start it, then build again",
                code="feature.values_need_host",
            )
        ordered = sorted(
            writes, key=lambda one: (one.catalog_hash, one.listing_id, one.idempotency_key)
        )
        factors = {part.binding.catalog_hash: part.factor_ids for part in self._layer.parts}
        parts, receipts = batch(ordered, factors)
        lake_values.publish(port, workspace, parts, receipts, began_us=began_us)
        return tuple(receipts.column("receipt_hash").to_numpy(zero_copy_only=False))

    def end_outside(self, listings: Sequence[str]) -> int:
        """End what the workspace reads of parts the installed catalog does not hold, such as a
        factor a person took back: the rows of theirs it reads no more, none of them where it
        read none."""
        port, workspace = history.store(), world_reads.workspace(self.database)
        with self.reading() as rows:
            if port is None or workspace is None or rows is None or not rows.outside(listings):
                return 0
        return lake_values.end_parts(port, workspace, self._layer.part_hashes, listings=listings)

    def settle(self, parts: Sequence[str], *, loading: bool = False) -> None:
        """Merge the files of parts loaded whole, a commit a group of listings; `loading`: those
        of the groups written since the last time, while more are to come."""
        port = history.store()
        if port is not None:
            tables = [*(feature_table(part) for part in parts), CHOICES]
            port.merge_derived(tables, small=loading)

    @contextmanager
    def reading(self) -> Iterator[ValueRows | None]:
        """One look at the rows (`value_reads.reading`)."""
        with value_reads.reading(self.database, self._layer) as rows:
            yield rows

    def asked(self, *, by_us: int | None = None) -> tuple[Part, ...]:
        """What a statement may read of the workspace's rows (`value_reads.ValueRows.asked`), as
        they stand or as the workspace read them at a moment."""
        with value_reads.reading(self.database, self._layer, by_us=by_us) as rows:
            return () if rows is None else rows.asked()

    def held(
        self, catalog_hash: str, listings: Sequence[str], within: tuple[date, date] = EVER
    ) -> frozenset[str]:
        """The listings that have a row of every part of a catalog on some session."""
        with self.reading() as rows:
            query = None if rows is None else rows.relation(catalog_hash, listings, within)
            if rows is None or query is None:
                return frozenset()
            found = rows.cursor.sql(f"SELECT DISTINCT listing_id FROM ({query})").fetchnumpy()
            return frozenset(found["listing_id"].tolist())

    def prefix_folds(
        self, catalog_hash: str, listings: Sequence[str], start: date, ends: Sequence[date]
    ) -> dict[date, str]:
        """What the listings read of a catalog in the year of each end up to that end, and in each
        year before the last end's up to its last day, by a hash of every session, listing and
        digest from `start` on: a changed, added or missing row moves its year's. The choices
        alone are read, in one stream."""
        asked = sorted({*ends, *(date(year, 12, 31) for year in range(start.year, max(ends).year))})
        folds: dict[date, str] = {}
        fold = integrity_blake3()
        with self.reading() as rows:
            query = (
                None if rows is None else rows.relation(catalog_hash, listings, (start, asked[-1]))
            )
            if rows is not None and query is not None:
                stream = rows.cursor.sql(
                    "SELECT session_date, session_date::VARCHAR || '|' || listing_id || '|'"
                    f" || input_digest || chr(10) AS told FROM ({query})"
                    " ORDER BY session_date, listing_id"
                )
                with stream.to_arrow_reader(_FOLD_ROWS) as reader:
                    for part in reader:
                        days = part.column(0).to_numpy(zero_copy_only=False)
                        text, at = text_bytes(part.column(1)), 0
                        for cut in asked[len(folds) :]:
                            day = np.datetime64(cut, "D")
                            stop = int(np.searchsorted(days, day, side="right"))
                            fold.update(text[at:stop])
                            at = stop
                            if stop == len(days):
                                break
                            folds[cut], fold = _cut(fold, cut, asked)
        for cut in asked[len(folds) :]:
            folds[cut], fold = _cut(fold, cut, asked)
        return folds

    def sessions_held(
        self, catalog_hash: str, listings: Sequence[str], within: tuple[date, date] = EVER
    ) -> pa.Table:
        """Each `listing_id` and `session_date` with a row of a catalog, in no order."""
        with self.reading() as rows:
            query = None if rows is None else rows.relation(catalog_hash, listings, within)
            if rows is None or query is None:
                return _ROWS.empty_table().select(["listing_id", "session_date"])
            return rows.cursor.sql(
                f"SELECT listing_id, session_date FROM ({query})"
            ).to_arrow_table()

    def listing_rows(
        self, catalog_hash: str, listings: Sequence[str], within: tuple[date, date]
    ) -> pa.Table:
        """The digest each listing reads on each session, by listing, then session."""
        with self.reading() as rows:
            query = None if rows is None else rows.relation(catalog_hash, listings, within)
            if rows is None or query is None:
                return _ROWS.empty_table()
            return rows.cursor.sql(
                f"SELECT * FROM ({query}) ORDER BY listing_id, session_date"
            ).to_arrow_table()

    def without_values(
        self, listings: Collection[str], factors: Collection[str], session: date
    ) -> pa.Table:
        """The spans (`WITHOUT`) that say why these listings' factors have no value on a session,
        each from the newest build that worked the factor out there."""
        told = receipts_of(self.database, listings, (session, session), columns=_TOLD)
        wanted, said, spans = frozenset(factors), set(), []
        axes = {part.binding.catalog_hash: part.factor_ids for part in self._layer.parts}
        for row in told.to_struct_array():  # newest first; a listing and part has a few at most
            part, listing = row["part"].as_py(), row["listing_id"].as_py()
            worked = row["factor_ids"].as_py() or axes.get(part, ())
            new = {name for name in wanted.intersection(worked) if (listing, name) not in said}
            said.update((listing, name) for name in new)
            spans += [
                span | {"listing_id": listing, "catalog_hash": part}
                for span in row["ineligible"].as_py()
                if span["factor_id"] in new
                and span["first_session"] <= session <= span["last_session"]
            ]
        return pa.Table.from_pylist(spans, WITHOUT)


__all__ = [
    "EVER",
    "WITHOUT",
    "FeatureValueStore",
    "builds_of",
    "receipts_of",
    "rows_apart",
    "text_bytes",
]
