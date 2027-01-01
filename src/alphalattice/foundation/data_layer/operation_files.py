"""What an operation on a list has fetched, in a folder of its own until the lake takes it in.

An operation fetches a list's companies batch by batch and audits what came. The rows of one step
stand as one Parquet file, named by its content. An event gives the file its place among those of
the operation and says which table it holds, of which companies. A later place stands before an
earlier one: of what was fetched, for the whole company; of what was audited, by the table's own
key. Another event ends a place, once the lake has its rows or nobody needs them, and a file that no
open place names goes. Companies are fetched together and done with one by one: a file stays for as
long as one of its companies needs it, with a place of no rows after it for the others.

    operations/<a short digest of the workspace and the operation>/<the content's digest>.parquet

The file is written before the log is held, so nobody who writes the log waits for a disk, and a
stop between the two leaves a file no event names. A store move already holds the log and its
workspace's writer lease. The folder stands beside `staging/`, and no backup carries it: a restored
operation finds its files gone and fetches those companies again.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from contextlib import nullcontext
from dataclasses import dataclass
from functools import partial, reduce
from pathlib import Path
from typing import Any, Final, Literal, NamedTuple

import pyarrow as pa
import pyarrow.compute as pc

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.workspace_runtime.verified_facts import (
    verified_file_digest,
    write_sealed_file,
)
from alphalattice.foundation.data_layer.arrays import parquet_bytes, read_parquet_file
from alphalattice.foundation.data_layer.history_runtime import held, log_reader, opened_log
from alphalattice.foundation.data_layer.list_updates import Forms, define, tell
from alphalattice.foundation.data_layer.log import HostLog, envelope
from alphalattice.foundation.data_layer.operation_folder import (
    FOLDER,
    ONE_WRITER,
    file_of,
    folder_name,
    remove_but,
)
from alphalattice.kernel.identity import blake3_digest

COMPANY: Final = "listing_id"
TAKEN_BACK: Final = "taken_back"
"""The column by which an audited row says that its source no longer has it."""
State = Literal["fetched", "audited"]
Why = Literal["taken_in", "let_go", "not_whole"]


class Table(NamedTuple):
    """How the rows of one table are told apart within a company."""

    day: str
    kind: str | None = None


TABLES: Final[Mapping[str, Table]] = {
    "prices": Table("session_date"),
    "actions": Table("effective_date", "action_kind"),
}
_SUBJECT: Final = "operation"
EVENTS: Final[Forms] = {
    "operation_file.kept": (
        "An operation on a stock list keeps rows until the lake takes them in; its text is the "
        "companies they are of.",
        {
            "subject": _SUBJECT,
            "required": ["place", "table", "state", "rows", "file_digest", "companies"],
            "text": "required",
        },
    ),
    "operation_file.ended": (
        "Rows an operation kept stand in the lake, or nobody needs them any more.",
        {"subject": _SUBJECT, "required": ["places", "why"]},
    ),
}
"""Each event of an operation's files: what it says, and its form."""


class Laid(NamedTuple):
    """Rows one step lays down, each with the hour its source gave it."""

    table: str
    state: State
    rows: pa.Table
    companies: tuple[str, ...]
    """Those the rows are of, one that came back with none too."""


class Kept(NamedTuple):
    """A file that stands in its place."""

    place: int
    table: str
    state: State
    rows: int
    file_digest: str
    companies: tuple[str, ...]


def checked(laid: Laid) -> Laid:
    """The rows as they were given.

    Raises:
        ValueError: A reader could not tell them apart, or whose they are.
    """
    form, names = TABLES[laid.table], laid.rows.column_names
    marked = laid.state == "audited" and form.kind is not None
    needed = {COMPANY, form.day, *([form.kind] if form.kind else []), *([TAKEN_BACK] * marked)}
    if missing := sorted(needed.difference(names)):
        raise ValueError(f"an operation's {laid.table} lack {', '.join(missing)}")
    of = pc.unique(laid.rows[COMPANY]).to_numpy(zero_copy_only=False)
    if not laid.companies or not set(of.tolist()) <= set(laid.companies):
        raise ValueError(f"an operation's {laid.table} are of companies it does not name")
    return laid


def nothing(table: str) -> pa.Table:
    """No rows of a table, with the columns that tell its rows apart."""
    form = TABLES[table]
    names = {COMPANY: pa.string(), form.day: pa.date32()}
    return pa.schema(names | ({form.kind: pa.string()} if form.kind else {})).empty_table()


def outlived(kept: Sequence[Kept], gone: Collection[str]) -> tuple[list[int], tuple[str, ...]]:
    """Which places of one table nobody needs once these companies are done with, and the companies
    that a place still needed holds rows of all the same.

    A place without rows is needed by none: it stands for what no longer does.
    """
    stands, rows = standing(kept, None), {one.place: one.rows for one in kept}
    alive = {company for company, at in stands.items() if rows[at] and company not in gone}
    needed = {
        one.place: one.companies
        for one in kept
        if any(stands[company] == one.place for company in alive.intersection(one.companies))
    }
    held = {company for companies in needed.values() for company in companies}
    return [place for place in rows if place not in needed], tuple(sorted(held - alive))


def standing(kept: Iterable[Kept], companies: Collection[str] | None) -> dict[str, int]:
    """The last place that holds each company, of those asked for or of all."""
    return {
        company: one.place
        for one in sorted(kept)
        for company in one.companies
        if companies is None or company in companies
    }


@dataclass(frozen=True, slots=True)
class OperationFiles:
    """The files of one operation of a workspace."""

    workspace_id: str
    operation: str

    def _folder(self) -> Path:
        with log_reader() as (root, _read):
            return Path(root / FOLDER / folder_name(self.workspace_id, self.operation))

    def waiting(self, table: str | None = None, state: State | None = None) -> list[Kept]:
        """The files that stand, in their places."""
        with log_reader() as (_root, read):
            rows = read(
                "SELECT place, table_name, state, row_count, file_digest, text"
                " FROM operation_file JOIN event_text ON seq = kept_seq"
                " WHERE workspace_id = ?1 AND operation_id = ?2 AND ended_us IS NULL"
                " AND (?3 IS NULL OR table_name = ?3) AND (?4 IS NULL OR state = ?4)"
                " ORDER BY place",
                (self.workspace_id, self.operation, table, state),
            )
        return [Kept(*row)._replace(companies=tuple(json.loads(row[5]))) for row in rows]

    def keep(self, files: Iterable[Laid], *, at_us: int) -> list[Kept]:
        """Keep the rows of one step: all of these files stand after it, on the disk, or none does.
        Each is written and let go before the next is asked for, so a step holds one table at a
        time.

        Args:
            files: Each table's rows, in the order of their places. What makes them one by one
                keeps and ends no file itself: the folder is held meanwhile.
            at_us: The hour of the step.

        Returns:
            The files in their places.

        Raises:
            ValueError: Rows lack a column of their table's key, or are of a company not named.
        """
        return self._step(files, (), "let_go", at_us)

    def keep_in_move(self, files: Iterable[Laid], *, at_us: int, rehearsing: bool) -> None:
        """Keep these files in the move's log unit under its workspace writer lease.

        A rehearsal checks the rows and tells the same events, without publishing any files.
        """
        self._step(files, (), "let_go", at_us, mode="rehearsal" if rehearsing else "move")

    def _step(
        self,
        files: Iterable[Laid],
        ends: Collection[int],
        why: Why,
        at_us: int,
        *,
        mode: Literal["operation", "rehearsal", "move"] = "operation",
    ) -> list[Kept]:
        """Give these files their places and end those of others, all of it or none."""
        log = _log()
        folder = None if mode == "rehearsal" else self._folder()
        # The move already has the log and excludes this workspace's other writers.
        with ONE_WRITER if mode == "operation" else nullcontext():
            if folder is not None:
                folder.mkdir(parents=True, exist_ok=True)
            # `map` holds no table once it is written; a loop's own name would, until the next.
            written = [*map(partial(_written, folder), files)]
            with log.unit(durable=mode == "operation") as connection:
                say = partial(tell, log, connection, EVENTS, self.workspace_id, occurred_us=at_us)
                define(log, connection, EVENTS, "operation_file.ended", self.workspace_id)
                [(last,)] = log.read(
                    "SELECT coalesce(max(place), 0) FROM operation_file"
                    " WHERE workspace_id = ?1 AND operation_id = ?2",
                    (self.workspace_id, self.operation),
                )
                kept = [
                    one._replace(place=place)
                    for place, (one, _days) in enumerate(written, start=last + 1)
                ]
                for one, (_, days) in zip(kept, written, strict=True):
                    said = {
                        "place": one.place,
                        "table": one.table,
                        "state": one.state,
                        "rows": one.rows,
                        "file_digest": one.file_digest,
                        "companies": len(one.companies),
                    }
                    listed = json.dumps(one.companies, separators=(",", ":"))
                    say("operation_file.kept", self.operation, said | days, text=listed)
                if ends:
                    attrs = {"places": sorted(ends), "why": why}
                    say("operation_file.ended", self.operation, attrs)
        return kept

    def rows(
        self, table: str, state: State, companies: Collection[str] | None = None
    ) -> pa.Table | None:
        """The rows that stand, by company and day: what was fetched last for each company, or what
        was audited last for each day of it, without what its source took back. What came back with
        nothing, or was let go, is as what was never fetched.

        Args:
            table: A name of `TABLES`.
            state: Whether the rows were audited.
            companies: Those to read; None for all.

        Returns:
            The rows, or None where there are none.

        Raises:
            DataError: `data_layer.operation_file_not_whole` when a file is gone or damaged.
        """
        kept = self.waiting(table, state)
        stands = standing(kept, companies)
        needed = (
            [one for one in kept if one.rows and one.place in set(stands.values())]
            if state == "fetched"
            else [one for one in kept if one.rows and not stands.keys().isdisjoint(one.companies)]
        )
        if not needed:
            return None
        folder, form = self._folder(), TABLES[table]
        keys = [name for name in (COMPANY, form.day, form.kind) if name]
        files = []
        for one in needed:
            newest = [name for name, place in stands.items() if one.place == place]
            whose = newest if state == "fetched" else [*stands]
            rows = _read_file(folder, one)
            rows = rows.filter(pc.is_in(rows[COMPANY], pa.array(whose, pa.string())))
            files.append(rows.append_column("place", pa.repeat(one.place, rows.num_rows)))
        rows = pa.concat_tables(files)
        by = [(name, "ascending") for name in (*keys, "place")]
        rows = rows.take(pc.sort_indices(rows, sort_keys=by))
        if state == "audited":
            rows = rows.filter(_last_of(rows, keys))
            if TAKEN_BACK in rows.column_names:
                rows = rows.filter(pc.invert(rows[TAKEN_BACK]))
        rows = rows.drop_columns("place")
        return rows if len(rows) else None

    def ended(self, places: Collection[int], why: Why) -> dict[str, Any]:
        """The event that ends these places, for the lake commit that takes their rows in to owe
        (`StorePort.owe`); the files go by `clear`, after it."""
        attrs = {"places": sorted(places), "why": why}
        event: dict[str, Any] = envelope(
            "operation_file.ended", (_SUBJECT, self.operation), attrs, workspace=self.workspace_id
        )
        return event

    def end(self, places: Collection[int], why: Why, *, at_us: int) -> None:
        """End these places, and remove the files no other one names."""
        if places:
            self._step((), places, why, at_us)
            self.clear()

    def let_go(self, companies: Collection[str], why: Why, *, at_us: int) -> None:
        """End what was fetched for these companies, and remove the files that no other company
        needs."""
        laid, ends = list[Laid](), list[int]()
        for table in TABLES:
            kept = self.waiting(table, "fetched")
            if not standing(kept, companies):
                continue
            spent, done = outlived(kept, companies)
            ends += spent
            if done:
                laid.append(Laid(table, "fetched", nothing(table), done))
        if ends or laid:
            self._step(laid, ends, why, at_us)
            self.clear()

    def settle(
        self, *, at_us: int, requeue: Callable[[frozenset[str]], None] | None = None
    ) -> frozenset[str]:
        """End each place whose file is gone or damaged, before an operation goes on after a stop.

        Returns:
            The companies those files were of, which are to be fetched again.
        """
        folder = self._folder()
        broken = [one for one in self.waiting() if not _whole(folder, one)]
        companies = frozenset(company for one in broken for company in one.companies)
        if requeue is not None and companies:
            # If interrupted here, the open places still name the units to requeue.
            requeue(companies)
        self.end([one.place for one in broken], "not_whole", at_us=at_us)
        return companies

    def clear(self) -> None:
        """Remove the files of this operation that no open place names."""
        log, folder = _log(), self._folder()
        with ONE_WRITER:
            named = log.read(
                "SELECT DISTINCT file_digest FROM operation_file"
                " WHERE workspace_id = ?1 AND operation_id = ?2 AND ended_us IS NULL",
                (self.workspace_id, self.operation),
            )
            remove_but(folder, [digest for (digest,) in named])


def _log() -> HostLog:
    """The log `log_reader` reads, to write to."""
    opened = opened_log()
    return opened[0] if opened is not None else held()


def _place(folder: Path, digest: str, body: bytes) -> None:
    """Write a file under its content's name, unless it stands there whole."""
    path = file_of(folder, digest)
    if not (path.is_file() and verified_file_digest(path) == digest):
        write_sealed_file(path, body, digest=digest, published=True)


def _written(folder: Path | None, laid: Laid) -> tuple[Kept, dict[str, str]]:
    """Give one table's rows their digest and days, and write the file if given a folder."""
    rows = checked(laid).rows
    body = parquet_bytes(rows)
    digest = blake3_digest(body)
    if folder is not None:
        _place(folder, digest, body)
    days = pc.min_max(rows[TABLES[laid.table].day])
    first, last = days["min"].as_py(), days["max"].as_py()
    covers = {} if first is None else {"first_session": str(first), "last_session": str(last)}
    return Kept(0, laid.table, laid.state, len(rows), digest, laid.companies), covers


def _whole(folder: Path, one: Kept) -> bool:
    path = file_of(folder, one.file_digest)
    try:
        return bool(verified_file_digest(path) == one.file_digest)
    except OSError:
        return False


def _last_of(rows: pa.Table, keys: Sequence[str]) -> pa.Array:
    """Which rows are the last with their keys, in a table sorted by them."""
    if not rows.num_rows:
        return pa.array([], pa.bool_())
    sames = [
        pc.equal(rows[key].slice(0, rows.num_rows - 1), rows[key].slice(1)).combine_chunks()
        for key in keys
    ]
    return pa.concat_arrays([pc.invert(reduce(pc.and_, sames)), pa.array([True])])


def _read_file(folder: Path, one: Kept) -> pa.Table:
    try:
        return read_parquet_file(file_of(folder, one.file_digest), one.file_digest)
    except (OSError, DataError) as error:
        raise DataError(
            "a file of what this update fetched is gone or damaged; run the update again and it"
            " fetches those companies again",
            code="data_layer.operation_file_not_whole",
        ) from error


__all__ = [
    "EVENTS",
    "TABLES",
    "TAKEN_BACK",
    "Kept",
    "Laid",
    "OperationFiles",
    "checked",
    "nothing",
    "outlived",
    "standing",
]
