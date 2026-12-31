"""The earlier releases' factor rows of a workspace, brought to the lake.

A row of `feature_daily_current` becomes a value row and its choice. Its digest is the name of the
receipt it was worked out under, so no build ever takes it for one of its own: it leaves as its day
is built anew. The receipts of one hour become one build of the log, as old as that hour, with why a
factor had no value: each old run of a reason goes to every receipt of its company whose sessions it
meets, since the old table told the present state alone.

A research input's copy of the store holds the rows it was frozen with. Those the workspace has
replaced since come too, ended by the build that replaced them, so the input reads them on. A build
is named by the hour it began, and an input may have been frozen before it was done: one whose
receipts such a copy lacks is told of as ended after that input's moment, so the input reads none
of its rows.

A backup of those releases held the receipts alone. A store restored from one brings them, so a past
day is worked out again as before, and has no row until its next update.

What is not carried had no other reader: rows and receipts of a factor the installed catalog holds
no more, the hashes a replaced row had (`feature_daily_revision`) and the catalog last built.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager
from functools import partial
from pathlib import Path
from typing import Any, Final, NamedTuple

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc

from alphalattice.foundation.data_layer import arrays, inputs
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
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.kernel.identity import blake3_filename

_BUILDS: Final = "factor-builds"
"""Laid down beside the rows: each build's hour, when it had ended as far as any input tells, and
the body of its receipts with its name."""
_FORM: Final = pa.schema(
    [("began", pa.int64()), ("ended", pa.int64()), ("body", pa.binary()), ("name", pa.string())]
)
_KEY: Final = ("listing_id", "session_date", "input_digest", "row_hash")
_ENDED: Final = "ended"
"""In the name of the rows of a part that the workspace has replaced since."""

type _Store = Callable[[], AbstractContextManager[Any]]


class _Input(NamedTuple):
    """A research input the workspace holds: when it was frozen, and its copy of the store."""

    at_us: int
    store: _Store


def _parts() -> dict[str, tuple[str, ...]]:
    """The factors of each part of the installed catalog."""
    layer = FeatureCatalogLayer.over(FeatureCatalog.load())
    return {one.binding.catalog_hash: tuple(one.factor_ids) for one in layer.parts}


def _inputs(moving: Moving) -> list[_Input]:
    """The inputs whose copy still stands, the earliest first."""
    port = moving.port()
    read = port.log.read
    (folder,) = read("SELECT folder FROM workspace WHERE workspace_id = ?", (moving.workspace_id,))
    door = Path(folder[0]) / inputs.DOOR if folder[0] else None
    found = []
    for binding, at_us in lake_values.frozen(read, moving.workspace_id).items():
        if not inputs.kept(port.root, read, binding, moving.workspace_id, door=door):
            continue  # a body of it was collected: nobody can read it any more
        view = inputs.view(port.root, read, binding, moving.workspace_id, door=door)
        copy = MarketDataRepository(view / blake3_filename(binding) / "source")
        if copy.path.is_file():
            opened = partial(copy.database.read_transaction, bind_relations=False)
            found.append(_Input(at_us, opened))
    return sorted(found, key=lambda one: one.at_us)


_NO_NAMES: Final = pa.array([], pa.string())


class _Laid:
    """What `carry` gathers beside the rows it lays down."""

    def __init__(self) -> None:
        self.receipts: list[pa.Table] = []
        self.texts: list[pa.Table] = []
        self.sets = [pa.table({"began": pa.array([], pa.int64()), "cutoff_set_hash": _NO_NAMES})]
        """Which cutoff sets the rows of each hour name."""
        self.frozen: list[tuple[int, pa.Array]] = []
        """The moment of each input, with the hours of the builds that were done by then."""

    def store(self, earlier: EarlierRows) -> None:
        """Gather a store's receipts and the texts of its cutoff sets."""
        self.receipts.append(earlier.receipts())
        self.texts.append(earlier.cutoffs())

    def rows(self, rows: pa.Table) -> None:
        """Note the cutoff sets of rows laid down."""
        self.sets.append(rows.group_by(["began", "cutoff_set_hash"]).aggregate([]))

    def builds(self, moving: Moving) -> pa.Table:
        """Each hour's receipts as one body, its cutoff sets with the first of them, kept already: a
        body is written outside the block its rows are taken in."""
        with beside(
            receipts=pa.concat_tables(self.receipts),
            texts=pa.concat_tables(self.texts),
            sets=pa.concat_tables(self.sets),
        ) as session:
            told = session.sql(
                "WITH told AS (SELECT DISTINCT ON (receipt_hash) * FROM receipts), r AS (SELECT *,"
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
        ended = hours.copy()
        for at_us, done in self.frozen:
            late = (hours <= at_us) & ~np.isin(hours, done.to_numpy())
            ended[late] = np.maximum(ended[late], at_us + 1)
        packed = pa.array(map(bytes, bodies), pa.binary())
        return pa.table([pa.array(hours), pa.array(ended), packed, pa.array(kept)], schema=_FORM)


def carry(moving: Moving) -> None:
    """Lay down the rows of each part and year, those replaced since an input was frozen, and the
    builds of them all."""
    parts, laid = _parts(), _Laid()
    with moving.source() as store:
        earlier = EarlierRows(store, parts)
        if not earlier:
            moving.keep(_BUILDS, _FORM.empty_table())
            return
        laid.store(earlier)
        for part, year, rows in earlier.built():
            laid.rows(rows)
            moving.keep(f"{feature_table(part)}-{year}", rows)
    ended: dict[str, list[pa.Table]] = {}
    for one in _inputs(moving):
        with one.store() as store:
            if earlier := EarlierRows(store, parts):
                laid.store(earlier)
                laid.frozen.append((one.at_us, laid.receipts[-1]["began"].combine_chunks()))
                for part, year, rows in earlier.built():
                    gone = _replaced(rows, _standing(moving, part, year))
                    ended.setdefault(part, []).append(gone)
    newest = pc.max(pa.concat_tables(laid.receipts)["began"]).as_py()
    for part, rows in _in_turn(ended, newest).items():
        laid.rows(rows)
        moving.keep(f"{feature_table(part)}-{_ENDED}", rows)
    moving.keep(_BUILDS, laid.builds(moving))


def _standing(moving: Moving, part: str, year: int) -> pa.Table | None:
    """The rows laid down of a part's year; None where the workspace reads none of it now."""
    name = f"{feature_table(part)}-{year}"
    return moving.kept(name) if (moving.folder / f"{name}.parquet").is_file() else None


def _replaced(rows: pa.Table, now: pa.Table | None) -> pa.Table:
    """An input's rows the workspace reads no more, with the hour of the row it reads instead."""
    key = ["listing_id", "session_date"]
    reads = (rows.slice(0, 0) if now is None else now).select([*key, "row_hash", "began"])
    reads = reads.rename_columns([*key, "now_hash", "replaced_began"])
    found = rows.join(reads, key, join_type="left outer")
    same = pc.fill_null(pc.equal(found["now_hash"], found["row_hash"]), False)
    return found.filter(pc.invert(same)).drop_columns("now_hash")


def _in_turn(ended: Mapping[str, Sequence[pa.Table]], newest: int) -> dict[str, pa.Table]:
    """The rows several inputs were frozen with, by part, each once and ended by the one after it,
    the last by the one the workspace reads, or by its newest build where it reads none of that
    day."""
    held = {part: pa.concat_tables(found) for part, found in ended.items()}
    if not held:
        return {}
    keys = [
        rows.select([*_KEY, "began", "replaced_began"])
        .append_column("part", pa.array([part] * len(rows), pa.string()))
        .append_column("place", pa.array(np.arange(len(rows))))
        for part, rows in held.items()
    ]
    with beside(rows=pa.concat_tables(keys)) as session:
        turns = session.sql(
            "SELECT part, place, coalesce(lead(began) OVER (PARTITION BY part, listing_id,"
            f" session_date ORDER BY began), replaced_began, {newest}) AS ended FROM (SELECT"
            f" DISTINCT ON (part, {', '.join(_KEY)}) * FROM rows)"
        ).to_arrow_table()
    kept = {}
    for part, rows in held.items():
        mine = turns.filter(pc.field("part") == part)
        kept[part] = (
            rows.drop_columns("replaced_began")
            .take(mine["place"])
            .append_column("replaced_began", mine["ended"])
        )
    return kept


def proof(moving: Moving) -> Iterator[tuple[Digest, Digest]]:
    """Every row of the installed catalog with its values, every receipt, every reason, and what
    each input reads at its moment, in the stores and in the folder."""
    parts, builds = _parts(), moving.kept(_BUILDS)
    bodies = [arrays.parquet_table(one) for one in builds["body"].to_numpy(zero_copy_only=False)]
    told = pa.concat_tables([RECEIPTS.empty_table(), *bodies])
    names, read = builds["name"].to_numpy(zero_copy_only=False), moving.port().log.read
    standing = sum(arrays.profile(read, name) is not None for name in names)
    yield (len(names), "kept"), (standing, "kept")
    ended = {
        part: moving.kept(name)
        for part in parts
        for name in [f"{feature_table(part)}-{_ENDED}"]
        if (moving.folder / f"{name}.parquet").is_file()
    }
    with moving.source() as store:
        earlier = EarlierRows(store, parts)
        if not earlier:
            return
        yield from _told_equal(earlier, told)
        for part, year, old in earlier.kept():
            columns = ("row_hash", "cutoff_set_hash", *parts[part])
            yield _equal(old, _standing(moving, part, year), columns)
    for one in _inputs(moving):
        done = builds.filter(pc.field("ended") <= one.at_us)["began"].combine_chunks()
        with one.store() as store:
            for part, year, old in EarlierRows(store, parts).kept(values=False):
                now, gone = _standing(moving, part, year), ended.get(part)
                then = pc.field("began").isin(done)
                held = [] if now is None else [now.filter(then)]
                if gone is not None:
                    then &= ~pc.field("replaced_began").isin(done)
                    that_year = gone.filter(pc.equal(pc.year(gone["session_date"]), year))
                    held.append(that_year.filter(then).drop_columns("replaced_began"))
                laid = pa.concat_tables(held, promote_options="default") if held else None
                yield _equal(old, laid, ("row_hash",))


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
    hours, told = builds["began"].to_numpy(), builds["ended"].to_numpy().tolist()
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
            if "replaced_began" in rows.column_names:
                ends = of(rows, "replaced_began", events)
                named = named.append_column("replaced_by", ends).drop_columns("replaced_began")
            port.choose(table, named, part, workspace, None, restored=True)
    for hour, ended, event, body, name in zip(
        hours.tolist(), told, events, bodies, kept, strict=True
    ):
        if log.read("SELECT 1 FROM event WHERE event_id = ?", (event,)):
            continue
        one = envelope(
            lake_values.BUILT,
            ("workspace", workspace),
            workspace=workspace,
            node="store",
            occurred_us=ended,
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


def moved_family() -> MovedFamily:
    """The family the factor rows and all that told of them move in."""
    return MovedFamily("factor-rows", TABLES, carry, proof, take)


__all__ = ["TABLES", "carry", "moved_family", "proof", "take"]
