"""A workspace's factor rows inside a backup, with the bits its results were judged on.

A backup holds the rows the workspace reads and those the research inputs it holds were frozen
with, one file a build that chose any, named by the build, how many they are and how many of them
the workspace reads now. A build of more rows than are read at once has a file for each month of its
sessions, so neither a backup nor a restore ever holds a whole store. A build's rows only ever leave
it, and are replaced once, so a file of that name holds the same rows for good: a day adds that
day's file, and what stands in the backup already is not read again. What the builds read, their
receipts, goes with the workspace's kept arrays, and the builds themselves with its record.

The first Host of a restored workspace makes them the workspace's choices again, each by the build
that chose it. A row this machine holds under the same digest with other bits stays as it is, and
the restored one goes by a name of its own beside it.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable, Iterable, Iterator
from datetime import date
from pathlib import Path
from typing import Any, Final, NamedTuple, TypedDict

import pyarrow as pa
import pyarrow.compute as pc

from alphalattice.foundation.data_layer import arrays, history, inputs
from alphalattice.foundation.data_layer.history_runtime import catalog_session, log_reader
from alphalattice.foundation.data_layer.store import CHOICES, OWN_BITS, feature_table
from alphalattice.foundation.feature_engine.storage import lake_values
from alphalattice.kernel import storage

STORE: Final = "factor-values"
"""What a backup's entries of these rows stand under."""
FOLDER: Final = Path("held-state") / STORE
"""Where a restore leaves them for the Host that opens the workspace first (`admit`)."""
_ADMITTED: Final = FOLDER.with_name(FOLDER.name + "-admitted")
"""The same folder once the lake has them, while it is being removed."""
_PARTS: Final = b"alphalattice.catalog_parts"
"""In a file's own metadata: the factors of each catalog part it has rows of."""
_LINEAGE: Final = frozenset({"recipe_key", *lake_values.ROW})
"""The columns of a value table that are no factor."""
_KEYS: Final = ("listing_id", "session_date", "input_digest")
_KEPT: Final = ("row_hash", "cutoff_set_hash", "receipt")
"""What a row carries beside its key, its digest and its factors."""
_REPEATED: Final = frozenset(
    {"part", "listing_id", "session_date", "replaced_by", "cutoff_set_hash", "receipt"}
)
"""The columns of a backup's file whose rows share their values; every other differs by row."""
NAMES_AT_MOST: Final = 400
"""More bytes than the names of one row take in a backup: a digest or hash of 71 for each of four,
one more in a digest that carries its row's hash (OWN_BITS), and its listing."""
ROWS_AT_ONCE: Final = 500_000
"""The rows of one read of a backup, some 350 MB: a statement that orders a million of them takes
all the memory a Host gives its statements."""


class _File(NamedTuple):
    """One file of a backup: the rows of a build, or of one month of its sessions."""

    build: str
    month: str
    """As in `202401`; empty where the build stands in one file."""
    rows: int
    read: int
    """How many of them the workspace reads now."""
    first: str
    last: str

    @property
    def stem(self) -> str:
        return f"{self.build}.{self.month}" if self.month else self.build

    @property
    def name(self) -> str:
        return f"{self.stem}-{self.rows}-{self.read}.parquet"


class Held(TypedDict):
    """What a backup holds of a workspace's factor rows."""

    builds: int
    rows: int


def read(
    workspace_id: str, stands: Callable[[str], bool], root: Path | None = None
) -> Iterator[tuple[str, int, pa.Table | None]]:
    """The files of the factor rows a workspace reads, all of one moment: the name of each, how
    many rows it has, and the rows, or None where `stands` says the backup has that file. They
    are read on this process's data root, or on `root`, which no Host holds."""
    with log_reader(root) as (home, log), catalog_session(root) as lake:
        if lake is None or CHOICES not in (made := _columns(lake)):
            return
        with storage.transaction(lake) as snapshot:
            snapshot.discard()  # a read: it ends in ROLLBACK
            absent = lake_values.unrecorded(lake, log)
            held = inputs.moments(home, log, workspace_id)
            unread = {inputs.factors_unread(log, at) for _, _, at in held if at is not None}
            looks = [(*absent, *events) for events in sorted(unread)]
            parts = lake.execute(
                f"SELECT DISTINCT recipe_key FROM lake.derived.{CHOICES}"
                " WHERE workspace_id = ? ORDER BY 1",
                [workspace_id],
            ).fetchnumpy()["recipe_key"]
            chosen = " UNION ALL ".join(
                f"SELECT build, session_date, replaced_by FROM ({query})"
                for part in parts
                for query in [
                    _bound(lake_values.standing(part, (), absent, looks=looks), workspace_id, part)
                ]
            )
            if not chosen:
                return
            counted = lake.sql(
                "SELECT build, CASE WHEN parted THEN month ELSE '' END AS month,"
                " sum(n)::BIGINT AS rows, sum(now)::BIGINT AS read, min(first), max(last)"
                " FROM (SELECT build, strftime(session_date, '%Y%m') AS month, count(*) AS n,"
                " count(*) FILTER (replaced_by IS NULL) AS now,"
                " min(session_date)::VARCHAR AS first, max(session_date)::VARCHAR AS last,"
                f" sum(count(*)) OVER (PARTITION BY build) > {ROWS_AT_ONCE} AS parted"
                f" FROM ({chosen}) GROUP BY 1, 2) GROUP BY 1, 2 ORDER BY 1, 2"
            ).fetchnumpy()
            files = [
                _File(*one) for one in zip(*(counted[of].tolist() for of in counted), strict=True)
            ]
            yield from ((one.name, one.rows, None) for one in files if stands(one.name))
            factors = {
                part: [one for one in made[feature_table(part)] if one not in _LINEAGE]
                for part in parts
            }
            told = json.dumps(factors, sort_keys=True, separators=(",", ":")).encode()
            for portion in _portions(files):
                if not (asked := [one for one in portion if not stands(one.name)]):
                    continue
                first = date.fromisoformat(min(one.first for one in asked))
                last = date.fromisoformat(max(one.last for one in asked))
                builds = {one.build for one in asked}
                queries = {
                    part: _bound(
                        lake_values.standing(
                            *(part, [*_KEPT, *of], absent),
                            within=(first, last),
                            looks=looks,
                            chosen_by=builds,
                        ),
                        workspace_id,
                        part,
                    )
                    for part, of in factors.items()
                }
                rows = lake_values.by_file(lake, queries, by_month=bool(portion[0].month))
                # A month between two that are asked for comes too, and is left.
                found = dict(lake_values.in_runs(rows.to_batches(), "file"))
                for one in asked:
                    held = found[one.stem].drop_columns(["file", "build"])
                    yield one.name, one.rows, held.replace_schema_metadata({_PARTS: told})


def _portions(files: Iterable[_File]) -> Iterator[list[_File]]:
    """The files in runs that are read at once: a build filed by month apart from every other."""
    held: list[_File] = []
    for one in files:
        apart = held and (one.month or held[-1].month) and one.build != held[-1].build
        if held and (apart or sum(other.rows for other in held) + one.rows > ROWS_AT_ONCE):
            yield held
            held = []
        held.append(one)
    if held:
        yield held


def distinct(rows: pa.Table) -> frozenset[str]:
    """The columns of a build's rows whose values seldom repeat: its digests and its factors."""
    return frozenset(rows.column_names) - _REPEATED


def _bound(query: str, workspace_id: str, part: str) -> str:
    """`lake_values.standing` with its two parameters in place."""
    for value in (workspace_id, part):
        query = query.replace("?", "'{}'".format(value.replace("'", "''")), 1)
    return query


def _columns(lake: Any) -> dict[str, list[str]]:
    """The columns of each derived table a build made, in their order."""
    found = lake.execute(
        "SELECT table_name, column_name FROM duckdb_columns() WHERE database_name = 'lake'"
        " AND schema_name = 'derived' ORDER BY table_name, column_index"
    ).fetchnumpy()
    made: dict[str, list[str]] = {}
    for table, name in zip(*(found[one].tolist() for one in found), strict=True):
        made.setdefault(table, []).append(name)
    return made


def bytes_at_most(workspace_id: str) -> int:
    """What the factor rows a workspace reads may take in a backup, counted and not read."""
    with catalog_session() as lake:
        if lake is None or CHOICES not in (made := _columns(lake)):
            return 0
        counted = lake.execute(
            f"SELECT recipe_key AS part, count(*) AS n FROM lake.derived.{CHOICES}"
            " WHERE workspace_id = ? GROUP BY 1",
            [workspace_id],
        ).fetchnumpy()
        return sum(
            int(rows) * (NAMES_AT_MOST + 8 * len(made[feature_table(part)]))
            for part, rows in zip(counted["part"].tolist(), counted["n"].tolist(), strict=True)
        )


def admit(workspace: Path, workspace_id: str) -> int:
    """A Host's open: make the factor rows a restore left in the workspace's folder its choices on
    this machine, once its record stands on the log. A session the workspace has a choice for here
    keeps it, so an open cut short is finished by the next one. Returns the choices made."""
    if (done := workspace / _ADMITTED).is_dir():  # an open that ended before the folder was gone
        shutil.rmtree(done)
    port = history.store()
    if port is None or not (folder := workspace / FOLDER).is_dir():
        return 0
    brought = 0
    for files in _together(sorted(folder.iterdir())):
        tables, parts = [], dict[str, list[str]]()
        for path in files:
            table = arrays.parquet_table(path.read_bytes())
            build, _ = _named(path)
            parts |= json.loads(table.schema.metadata[_PARTS])
            tables.append(table.append_column("build", pa.repeat(build, len(table))))
        kept = pa.concat_tables(tables, promote_options="default")
        with port.admitting(whole=True):
            for part, factors in parts.items():
                rows = kept.filter(pc.field("part") == part)
                if len(rows):
                    rows = rows.select([*_KEYS, "build", "replaced_by", *_KEPT, *factors])
                    named = feature_table(part)
                    came = port.choose(named, rows, part, workspace_id, None, restored=True)
                    brought += came.chosen
    folder.rename(done)
    shutil.rmtree(done)
    return brought


def _named(path: Path) -> tuple[str, int]:
    """The build a file's rows are of, and how many they are, as its name says (`_File.name`)."""
    stem, rows, _read = path.stem.rsplit("-", 2)
    return stem.partition(".")[0], int(rows)


def _together(files: Iterable[Path]) -> Iterator[list[Path]]:
    """A restore's files in runs of no more rows than are read at once: each run is a commit."""
    held: list[Path] = []
    rows = 0
    for path in files:
        _, count = _named(path)
        if held and rows + count > ROWS_AT_ONCE:
            yield held
            held, rows = [], 0
        held.append(path)
        rows += count
    if held:
        yield held


def same(held: str, digest: str) -> bool:
    """Whether a row was worked out from what `digest` names, brought by a restore with bits of
    its own or not."""
    return held == digest or held.partition(OWN_BITS)[0] == digest


__all__ = ["FOLDER", "STORE", "Held", "admit", "bytes_at_most", "distinct", "read", "same"]
