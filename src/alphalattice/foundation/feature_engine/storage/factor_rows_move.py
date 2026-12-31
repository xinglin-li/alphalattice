"""The earlier releases' factor rows of a workspace, brought to the lake.

A row of `feature_daily_current` becomes a value row and its choice. Its digest is the name of the
receipt it was worked out under, so no build ever takes it for one of its own: it leaves as its day
is built anew. The receipts of one hour become one build of the log, as old as that hour, with why a
factor had no value: each old run of a reason goes to every receipt of its company whose sessions it
meets, since the old table told the present state alone.

A row the store has no receipt for, none of its listing, part and day over the raw input it names,
comes with all the others, its own hash its digest and the hour it was written its build's. That
build's body says of such rows which part and days they are of, under no listing: whoever asks for
the receipt of a listing finds none. How many there were stands in the upgrade's record.

A research input an earlier release froze is not moved: it is read from its own file on
(`earlier_inputs`).

A backup of those releases held the receipts alone. A store restored from one brings them, so a past
day is worked out again as before, and has no row until its next update.

What is not carried had no other reader: rows and receipts of a factor the installed catalog holds
no more, the hashes a replaced row had (`feature_daily_revision`) and the catalog last built.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from typing import Final

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc

from alphalattice.foundation.data_layer import arrays
from alphalattice.foundation.data_layer.array_uses import BUILD_RECEIPTS
from alphalattice.foundation.data_layer.chain import canonical, id_of_row
from alphalattice.foundation.data_layer.log import envelope
from alphalattice.foundation.data_layer.store import feature_table
from alphalattice.foundation.data_layer.store_move import (
    Digest,
    MovedFamily,
    Moving,
    beside,
    digest,
)
from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
from alphalattice.foundation.feature_engine.catalog.layer import FeatureCatalogLayer
from alphalattice.foundation.feature_engine.storage import lake_values
from alphalattice.foundation.feature_engine.storage.earlier_rows import (
    REASON,
    TABLES,
    EarlierRows,
)
from alphalattice.foundation.feature_engine.storage.lake_values import RECEIPTS

_BUILDS: Final = "factor-builds"
"""Laid down beside the rows: each build's hour, and the body of its receipts with its name."""
_FORM: Final = pa.schema([("began", pa.int64()), ("body", pa.binary()), ("name", pa.string())])
_WITHOUT: Final = "factor-rows-without-receipt"
"""Laid down beside them: how many rows of each hour and part no receipt tells of, and the first
and the last day of them."""
_ALONE: Final = pa.schema(
    [
        ("part", pa.string()),
        ("began", pa.int64()),
        ("session_date_min", pa.date32()),
        ("session_date_max", pa.date32()),
        ("session_date_count", pa.int64()),
    ]
)


def _parts() -> dict[str, tuple[str, ...]]:
    """The factors of each part of the installed catalog."""
    layer = FeatureCatalogLayer.over(FeatureCatalog.load())
    return {one.binding.catalog_hash: tuple(one.factor_ids) for one in layer.parts}


_NO_NAMES: Final = pa.array([], pa.string())


class _Laid:
    """What `carry` gathers beside the rows it lays down."""

    def __init__(self) -> None:
        self.receipts: list[pa.Table] = []
        self.texts: list[pa.Table] = []
        self.sets = [pa.table({"began": pa.array([], pa.int64()), "cutoff_set_hash": _NO_NAMES})]
        """Which cutoff sets the rows of each hour name."""
        self.alone = [_ALONE.empty_table()]
        """The rows of each hour and part that no receipt tells of."""

    def store(self, earlier: EarlierRows) -> None:
        """Gather a store's receipts and the texts of its cutoff sets."""
        self.receipts.append(earlier.receipts())
        self.texts.append(earlier.cutoffs())

    def rows(self, part: str, rows: pa.Table) -> None:
        """Note the cutoff sets of rows laid down, and which of them name no receipt."""
        self.sets.append(rows.group_by(["began", "cutoff_set_hash"]).aggregate([]))
        alone = rows.filter(pc.equal(rows["input_digest"], rows["row_hash"]))
        days = [("session_date", "min"), ("session_date", "max"), ("session_date", "count")]
        told = alone.group_by(["began"]).aggregate(days)
        told = told.append_column("part", pa.repeat(part, len(told)))
        self.alone.append(told.select(_ALONE.names).cast(_ALONE))

    def builds(self, moving: Moving) -> pa.Table:
        """Each hour's receipts as one body, its cutoff sets with the first of them, kept already: a
        body is written outside the block its rows are taken in."""
        with beside(
            receipts=pa.concat_tables(self.receipts),
            texts=pa.concat_tables(self.texts),
            sets=pa.concat_tables(self.sets),
            alone=pa.concat_tables(self.alone),
        ) as session:
            told = session.sql(
                "WITH told AS (SELECT DISTINCT ON (receipt_hash) * FROM receipts UNION ALL BY NAME"
                " SELECT part, min(session_date_min) AS first_session,"
                " max(session_date_max) AS last_session, began, [] AS ineligible FROM alone"
                " GROUP BY part, began), r AS (SELECT *,"
                " row_number() OVER (PARTITION BY began ORDER BY part, listing_id, first_session,"
                " receipt_hash) AS place FROM told), s AS (SELECT began, 1 AS place,"
                " list_sort(list(DISTINCT {'cutoff_set_hash': cutoff_set_hash,"
                " 'input_cutoffs_json': input_cutoffs_json})) AS cutoffs"
                " FROM sets JOIN texts USING (cutoff_set_hash) GROUP BY began)"
                " SELECT r.* EXCLUDE (place), coalesce(s.cutoffs, []) AS cutoffs"
                " FROM r LEFT JOIN s USING (began, place) ORDER BY r.began, r.place"
            ).to_arrow_table()
        hours = np.unique(told["began"].to_numpy())
        bodies = [
            arrays.parquet_bytes(
                told.filter(pc.field("began") == hour).select(RECEIPTS.names).cast(RECEIPTS)
            )
            for hour in hours.tolist()
        ]
        port = moving.port()
        kept = [
            arrays.keep_packed(port.root, port.log, body, use=BUILD_RECEIPTS, workspace=None)
            for body in bodies
        ]
        packed = pa.array(map(bytes, bodies), pa.binary())
        return pa.table([pa.array(hours), packed, pa.array(kept)], schema=_FORM)


def carry(moving: Moving) -> None:
    """Lay down the rows of each part and year, and the builds of them all."""
    parts, laid = _parts(), _Laid()
    with moving.source() as store:
        earlier = EarlierRows(store, parts)
        if not earlier:
            moving.keep(_BUILDS, _FORM.empty_table())
            moving.keep(_WITHOUT, _ALONE.empty_table())
            return
        laid.store(earlier)
        for part, year, rows in earlier.built():
            laid.rows(part, rows)
            moving.keep(f"{feature_table(part)}-{year}", rows)
    moving.keep(_BUILDS, laid.builds(moving))
    moving.keep(_WITHOUT, pa.concat_tables(laid.alone))


def _standing(moving: Moving, part: str, year: int) -> pa.Table | None:
    """The rows laid down of a part's year; None where the workspace reads none of it now."""
    name = f"{feature_table(part)}-{year}"
    return moving.kept(name) if (moving.folder / f"{name}.parquet").is_file() else None


def proof(moving: Moving) -> Iterator[tuple[Digest, Digest]]:
    """Every row of the installed catalog with its values, every receipt and every reason."""
    parts, builds = _parts(), moving.kept(_BUILDS)
    bodies = [arrays.parquet_table(one) for one in builds["body"].to_numpy(zero_copy_only=False)]
    told = pa.concat_tables([RECEIPTS.empty_table(), *bodies])
    names, read = builds["name"].to_numpy(zero_copy_only=False), moving.port().log.read
    standing = sum(arrays.profile(read, name) is not None for name in names)
    yield (len(names), "kept"), (standing, "kept")
    with moving.source() as store:
        earlier = EarlierRows(store, parts)
        if not earlier:
            return
        yield from _told_equal(earlier, told)
        for part, year, old in earlier.kept():
            columns = ("row_hash", "cutoff_set_hash", *parts[part])
            yield _equal(old, _standing(moving, part, year), columns)


def _equal(old: pa.Table, laid: pa.Table | None, columns: Sequence[str]) -> tuple[Digest, Digest]:
    """What a part's year comes to in a store and in the rows laid down."""
    said = ", ".join(f'"{name}"' for name in ("listing_id", "session_date", *columns))
    with beside(old=old, new=old.slice(0, 0) if laid is None else laid) as both:
        return digest(both, f"SELECT {said} FROM old"), digest(both, f"SELECT {said} FROM new")


def _told_equal(earlier: EarlierRows, told: pa.Table) -> Iterator[tuple[Digest, Digest]]:
    """The receipts of the workspace's store, and the reasons it tells, among those laid down."""
    names = ", ".join(name for name in RECEIPTS.names if name not in ("cutoffs", "ineligible"))
    with beside(old=earlier.receipts(), new=told, runs=earlier.reasons()) as both:
        ours = "new SEMI JOIN old USING (receipt_hash)"
        yield digest(both, f"SELECT {names} FROM old"), digest(both, f"SELECT {names} FROM {ours}")
        yield (
            digest(both, f"SELECT DISTINCT listing_id, part, {REASON} FROM runs"),
            digest(
                both,
                f"SELECT DISTINCT listing_id, part, {REASON} FROM (SELECT listing_id, part,"
                f" unnest(ineligible, recursive := true) FROM {ours})",
            ),
        )


def take(moving: Moving) -> None:
    """Choose the rows and tell the log of their builds, all in the open block. A day the
    workspace reads on this data root already keeps what it reads."""
    port, workspace = moving.port(), moving.workspace_id
    log, builds = port.log, moving.kept(_BUILDS)
    if not len(builds):
        return
    lake_values.define_built(log, workspace)
    hours = builds["began"].to_numpy()
    bodies = builds["body"].to_numpy(zero_copy_only=False).tolist()
    kept = builds["name"].to_numpy(zero_copy_only=False).tolist()
    events = [str(id_of_row(workspace, lake_values.BUILT, int(hour))) for hour in hours]

    def of(rows: pa.Table, hour: str, names: Sequence[str]) -> pa.Array:
        return pa.array(names, pa.string()).take(np.searchsorted(hours, rows[hour].to_numpy()))

    for part in _parts():
        table = feature_table(part)
        for path in sorted(moving.folder.iterdir()):
            if not path.name.startswith(f"{table}-"):
                continue
            rows = moving.kept(path.stem)
            named = rows.append_column("build", of(rows, "began", events))
            named = named.append_column("receipt", of(rows, "began", kept)).drop_columns("began")
            port.choose(table, named, part, workspace, None, restored=True)
    for hour, event, body, name in zip(hours.tolist(), events, bodies, kept, strict=True):
        if log.read("SELECT 1 FROM event WHERE event_id = ?", (event,)):
            continue
        one = envelope(
            lake_values.BUILT,
            ("workspace", workspace),
            workspace=workspace,
            node="store",
            occurred_us=hour,
            event_id=event,
        )
        attrs = lake_values.says(arrays.parquet_table(body), name, began_us=hour)
        port.owe(
            envelope(
                "artifact.held",
                ("artifact", arrays.describe_packed(body).artifact_id),
                workspace=workspace,
                node="store",
            )
        )
        port.owe(one | {"attrs": canonical(attrs).decode()})


def told(moving: Moving) -> dict[str, object]:
    """How many of the rows no receipt tells of."""
    alone = moving.kept(_WITHOUT)["session_date_count"]
    return {"rows_without_receipt": pc.sum(alone, min_count=0).as_py()}


def moved_family() -> MovedFamily:
    """The family the factor rows and all that told of them move in."""
    return MovedFamily("factor-rows", TABLES, carry, proof, take, told=told)


__all__ = ["TABLES", "carry", "moved_family", "proof", "take", "told"]
