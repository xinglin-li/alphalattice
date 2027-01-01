"""The corrections of a workspace's bars and actions, on the log.

A writer finds a correction in its own transaction, so its row stands in the workspace's table until
a Host publishes it. The log then holds it for good and the table lets it go. A read sees both: the
log's corrections, and over them the rows no publish has told yet. A correction that is made again
after it was taken back is the same fact; the log is told its new number by an event of its own.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from functools import partial
from pathlib import Path
from typing import Any, Final, NamedTuple

import pyarrow as pa

from alphalattice.control.workspace_runtime.database import table_columns
from alphalattice.foundation.data_layer.list_updates import Forms, log_rows, tell
from alphalattice.foundation.data_layer.log import HostLog
from alphalattice.kernel import storage

from . import market_snapshots

FACTS: Final[Mapping[str, tuple[str, tuple[str, ...]]]] = {
    "bar_revision": (
        "market.bar_revision",
        (
            *("revision_id", "listing_id", "provider", "session_date", "prior_payload_hash"),
            *("next_payload_hash", "observed_at", "reason"),
        ),
    ),
    "corporate_action_revision": (
        "market.action_revision",
        (
            *("revision_id", "listing_id", "provider", "effective_date", "action_kind"),
            *("revision_kind", "prior_payload_hash", "next_payload_hash", "observed_at"),
        ),
    ),
}
"""Each table of corrections: the event that tells one of its rows, and the row's columns. Earlier
values kept only as digests remain digests; no numerical history is inferred."""
NUMBER: Final = "reapplied_seq"
"""The number of the last time a known correction was made again; none for one made once."""
MADE_AGAIN: Final = "market.correction_made_again"
_FORMS: Final[Forms] = {
    MADE_AGAIN: (
        "A known correction of a workspace's prices or actions is made again after it was taken"
        " back.",
        {"subject": "correction", "required": ["table", "number"], "text": "none"},
    )
}
_DAYS: Final = {"session_date", "effective_date"}

type _Read = Callable[[str, Sequence[object]], Sequence[Sequence[Any]]]
type _Owner = Callable[[Any], tuple[str, int, str] | None]


def _type(name: str) -> pa.DataType:
    if name == "observed_at":
        return pa.timestamp("us")
    return pa.date32() if name in _DAYS else pa.string()


def as_held(
    table: str, told: Sequence[Sequence[Any]], numbers: Sequence[Sequence[Any]]
) -> pa.Table:
    """The rows of a table of corrections, from what its events say and the numbers told since, the
    last of a correction being the one that stays."""
    facts, last = [json.loads(attrs) for (attrs,) in told], {one: n for one, n in numbers}
    rows = {
        name: pa.array([one[name] for one in facts], pa.string()).cast(_type(name))
        for name in FACTS[table][1]
    }
    return pa.table(
        rows | {NUMBER: pa.array([last.get(one["revision_id"]) for one in facts], pa.int64())}
    )


def on_log(
    workspace_id: str, table: str, through: int | None = None, *, read: _Read = log_rows
) -> pa.Table:
    """The corrections of one table the log holds for a workspace, in the order it was told them,
    with their numbers from the same read; as the log stood at its event `through`, if given."""
    told, numbers = list[tuple[Any]](), list[tuple[Any, Any]]()
    given = (FACTS[table][0], MADE_AGAIN, table, workspace_id, through)
    for one, attrs, number in read(_TOLD, given):
        if one is None:
            told.append((attrs,))
        else:
            numbers.append((one, number))
    return as_held(table, told, numbers)


_NUMBER_OF: Final = "json_extract(attrs, '$.number')"
_TOLD: Final = (
    "SELECT iif(type = ?1, NULL, subject_id), iif(type = ?1, attrs, NULL),"
    f" iif(type = ?1, NULL, {_NUMBER_OF}) FROM event WHERE type IN (?1, ?2)"
    " AND (type = ?1 OR json_extract(attrs, '$.table') = ?3) AND +workspace_id = ?4"
    " AND (?5 IS NULL OR seq <= ?5) ORDER BY seq"
)
"""In the log's order, so that the last number of a correction is the one that stays."""
_NUMBERS: Final = (
    f"SELECT subject_id, {_NUMBER_OF} FROM event WHERE type = ?"
    " AND +workspace_id = ? AND json_extract(attrs, '$.table') = ? ORDER BY seq"
)


class Told(NamedTuple):
    """Where a snapshot finds what its file let go: whose, and through which event of the log: its
    mark's (`_THROUGH`), or in a file with none, the last there was before the snapshot began."""

    workspace_id: str
    through: int


_HOME: Final = "market_profile"
_THROUGH: Final = "told_through"
"""Every row's marker of the corrections this file let go: through which event the log was read
when it last did (`retire`). It moves in the transaction that takes them out, so a snapshot finds
it where they are. A writer moves its own marker there, `input_revision`, and the two never meet:
the engine holds each column's changes apart. Only adding the column would, which is done with the
table, or as a Host first opens an older file."""


def _has_mark(connection: Any) -> bool:
    return _THROUGH in dict(table_columns(connection, _HOME))


def _mark_of(connection: Any, home: str = _HOME) -> int | None:
    """A file's mark, if it is one of this log: a file from another data root brings that one's,
    which this log may not have reached."""
    if not _has_mark(connection):
        return None
    (through,) = storage.first(connection.execute(f"SELECT max(told_through) FROM {home}"))
    return None if through is None or through > _log_end() else int(through)


def marked(connection: Any) -> bool:
    """Whether a file has a mark. One with no market at all has nothing to mark."""
    return _mark_of(connection) is not None or (
        _has_mark(connection)
        and storage.first(connection.execute(f"SELECT count(*) FROM {_HOME}"))[0] == 0
    )


def mark(connection: Any) -> None:
    """Before a Host opens a file to any reader, and before a publish tells the log anything, mark
    one that has no mark: what it ever let go the log has already."""
    if not marked(connection):
        _move_mark(connection, _log_end())


def _move_mark(connection: Any, through: int) -> None:
    with storage.transaction(connection):
        if not _has_mark(connection):
            connection.execute(f"ALTER TABLE {_HOME} ADD COLUMN told_through BIGINT")
        connection.execute(f"UPDATE {_HOME} SET told_through = ?", [through])


def _log_end(read: _Read = log_rows) -> int:
    ((end,),) = read("SELECT coalesce(max(seq), 0) FROM event", ()) or ((0,),)
    return int(end)


def _through(database: Path) -> str:
    return f"SELECT max(told_through) FROM {market_snapshots.pending_table(database, _HOME)}"


def _told(
    raw: Any, database: Path, owner: _Owner, stood: object, before: int | None
) -> Told | None:
    """Where the engine connection's open snapshot finds what its file let go; None where no publish
    has ever owned the file. The log ended at `before` as the snapshot was about to begin, None
    where the file is known to have a mark: what leaves a file with none does so after its mark is
    made, which this snapshot would show."""
    if not isinstance(stood, Told):
        if (home := owner(raw)) is None:
            return None
        stood = Told(home[0], 0)
    if before is None:
        return Told(stood.workspace_id, storage.first(raw.execute(_through(database)))[0])
    through = _mark_of(raw, market_snapshots.pending_table(database, _HOME))
    return Told(stood.workspace_id, before if through is None else through)


def _own(database: Path, table: str) -> str:
    """The workspace's own rows of a table, with their number, which a store no writer has journaled
    in has no column for."""
    held = market_snapshots.pending_table(database, table)
    return f"(FROM {held} UNION ALL BY NAME SELECT NULL::BIGINT AS {NUMBER} WHERE false)"


def bind(connection: Any, database: Path, owner: _Owner) -> None:
    """Every read of a table of corrections on this connection sees, as its snapshot holds them,
    those its file let go to the log, and over them the workspace's own rows. A store with no
    `owner`, one never published or a frozen input, has its own rows alone. The log is read again
    only where a snapshot stands past the last mark this connection read."""

    log_ended: list[int | None] = []

    def before() -> None:
        known = connection.market_fact(
            "corrections_marked", lambda: _mark_of(connection) is not None
        )
        log_ended[:] = [None if known else _log_end()]

    def bring(table: str, raw: Any, stood: object) -> object:
        told = _told(raw, database, owner, stood, *log_ended)
        if told is not None and told != stood:
            raw.register(f"told_{table}", on_log(told.workspace_id, table, told.through))
            if stood is None:
                rows = market_snapshots.overlay(
                    _own(database, table), f"told_{table}", "revision_id"
                )
                raw.execute(f"CREATE OR REPLACE TEMP VIEW {table} AS {rows}").complete()
        return told

    connection.bring_on_use({table: partial(bring, table) for table in FACTS}, before=before)


def archived(
    connection: Any, database: Path, workspace_id: str, table: str, *, read: _Read = log_rows
) -> pa.Table:
    """A table as a workspace holds it that keeps every correction itself, in its own columns. Its
    rows and its mark are read in one statement, after the log's end, which bounds a file with
    no mark."""
    columns = connection.sql(f"FROM {market_snapshots.pending_table(database, table)} LIMIT 0")
    ended = _log_end(read)
    through = _through(database) if _has_mark(connection) else "SELECT NULL"
    held = connection.sql(
        f"SELECT coalesce(mark.through, {ended}) AS through, own.* FROM ({through}) mark(through)"
        f" LEFT JOIN {_own(database, table)} own ON true"
    ).to_arrow_table()
    told = on_log(workspace_id, table, held["through"][0].as_py(), read=read)
    names = {"own_rows": held.drop(["through"]), "told_rows": told}
    for name, rows in names.items():
        connection.register(name, rows)
    try:
        own = "(FROM own_rows WHERE revision_id IS NOT NULL)"
        whole: pa.Table = connection.sql(
            market_snapshots.overlay(own, "told_rows", "revision_id")
        ).to_arrow_table()
    finally:
        for name in names:
            connection.unregister(name)
    return whole.select(columns.columns)


def lay_back(
    connection: Any, database: Path, table: str, ids: str, parameters: Sequence[object]
) -> None:
    """Stand known corrections in the workspace's table again, where they get a new number."""
    target, day = market_snapshots.pending_table(database, table), FACTS[table][1][3]
    connection.execute(
        f"INSERT INTO {target} BY NAME SELECT * FROM {table} WHERE revision_id IN ({ids})"
        f" AND revision_id NOT IN (SELECT revision_id FROM {target})"
        f" ORDER BY listing_id, provider, {day}",
        parameters,
    )


def let_go(log: HostLog, connection: Any, database: Path, workspace_id: str) -> None:
    """Take out of the workspace what the log holds of its corrections, with the numbers the log
    lacked told to it first. A publish ends with it, one with nothing new too: a stop before it
    leaves told rows, as does an older release."""
    if waiting(connection, database):
        tell_numbers(log, connection, database, workspace_id)
        retire(connection, database, workspace_id)


def waiting(connection: Any, database: Path) -> bool:
    """Whether the workspace's own tables hold a correction."""
    held = [
        f"EXISTS (FROM {market_snapshots.pending_table(database, table)})"
        for table in FACTS
        if table_columns(connection, table)  # an older store may have none
    ]
    return bool(held) and bool(storage.first(connection.execute(f"SELECT {' OR '.join(held)}"))[0])


def tell_numbers(log: HostLog, connection: Any, database: Path, workspace_id: str) -> None:
    """Tell the numbers of the workspace's own rows that the log does not know. What the log was
    told before is on the disk too after it, so a row may be let go."""
    every = " UNION ALL ".join(
        f"SELECT '{table}' AS place, revision_id, {NUMBER} FROM {_own(database, table)}"
        for table in FACTS
    )
    rows = connection.execute(
        f"FROM ({every}) WHERE {NUMBER} IS NOT NULL ORDER BY {NUMBER}"
    ).fetchnumpy()
    with log.unit(durable=True) as unit:
        known = {
            (table, one): number
            for table in FACTS
            for one, number in log.read(_NUMBERS, (MADE_AGAIN, workspace_id, table))
        }
        for table, one, number in zip(*(rows[name].tolist() for name in rows), strict=True):
            if known.get((table, one)) != number:
                said = {"table": table, "number": number}
                given = (log, unit, _FORMS, workspace_id, MADE_AGAIN, one, said)
                tell(*given, occurred_us=log.clock())


def retire(connection: Any, database: Path, workspace_id: str) -> None:
    """Take out of the workspace's tables each correction the log gives back equal, number
    included, and mark how far the log was read for it. Where it takes none it writes nothing."""
    through = _log_end()
    with storage.transaction(connection):
        for table in FACTS:
            connection.register(f"log_{table}", on_log(workspace_id, table, through))
        try:
            equal = " UNION ALL ".join(
                f"SELECT '{table}' AS place WHERE EXISTS ({_equal(database, table)})"
                for table in FACTS
            )
            if tables := connection.execute(equal).fetchnumpy()["place"].tolist():
                _move_mark(connection, through)
                connection.execute(";".join(_equal_out(database, table) for table in tables))
        finally:
            for table in FACTS:
                connection.unregister(f"log_{table}")


def _equal(database: Path, table: str) -> str:
    names = ", ".join((*FACTS[table][1], NUMBER))
    return f"SELECT {names} FROM {_own(database, table)} INTERSECT SELECT {names} FROM log_{table}"


def _equal_out(database: Path, table: str) -> str:
    return (
        f"DELETE FROM {market_snapshots.pending_table(database, table)} WHERE revision_id IN"
        f" (SELECT revision_id FROM ({_equal(database, table)}))"
    )


__all__ = [
    "FACTS",
    "MADE_AGAIN",
    "NUMBER",
    "archived",
    "as_held",
    "bind",
    "lay_back",
    "let_go",
    "mark",
    "marked",
    "on_log",
    "retire",
    "tell_numbers",
    "waiting",
]
