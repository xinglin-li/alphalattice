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
from typing import Any, Final

import pyarrow as pa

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


def on_log(workspace_id: str, table: str, *, read: _Read = log_rows) -> pa.Table:
    """The corrections of one table the log holds for a workspace, in the order it was told them."""
    told = read(_TOLD, (FACTS[table][0], workspace_id))
    return as_held(table, told, read(_NUMBERS, (MADE_AGAIN, workspace_id, table)))


_TOLD: Final = "SELECT attrs FROM event WHERE type = ? AND +workspace_id = ? ORDER BY seq"
_NUMBERS: Final = (
    "SELECT subject_id, json_extract(attrs, '$.number') FROM event WHERE type = ?"
    " AND +workspace_id = ? AND json_extract(attrs, '$.table') = ? ORDER BY seq"
)
"""In the log's order, so that the last number of a correction is the one that stays."""


def _own(database: Path, table: str) -> str:
    """The workspace's own rows of a table, with their number, which a store no writer has journaled
    in has no column for."""
    held = market_snapshots.pending_table(database, table)
    return f"(FROM {held} UNION ALL BY NAME SELECT NULL::BIGINT AS {NUMBER} WHERE false)"


def bind(connection: Any, database: Path, owner: Callable[[], tuple[str, int, str] | None]) -> None:
    """Every read of a table of corrections on this connection sees the log's, and over them the
    workspace's own rows. A store with no `owner`, one never published or a frozen input, has its
    own rows alone."""

    def bound(table: str) -> None:
        if (home := owner()) is None:
            return
        name = f"log_{table}"
        connection.register(name, on_log(home[0], table))
        rows = market_snapshots.overlay(_own(database, table), name, "revision_id")
        connection.execute(f"CREATE OR REPLACE TEMP VIEW {table} AS {rows}")

    binds = {table: partial(bound, table) for table in FACTS}
    connection.bind_on_use(binds, before_transaction=False)


def archived(
    connection: Any, database: Path, workspace_id: str, table: str, *, read: _Read = log_rows
) -> pa.Table:
    """A table as a workspace holds it that keeps every correction itself, in its own columns."""
    own = connection.sql(f"FROM {market_snapshots.pending_table(database, table)} LIMIT 0")
    connection.register("corrections_held", on_log(workspace_id, table, read=read))
    try:
        rows = market_snapshots.overlay(_own(database, table), "corrections_held", "revision_id")
        held: pa.Table = connection.sql(
            f"SELECT {', '.join(own.columns)} FROM ({rows})"
        ).to_arrow_table()
    finally:
        connection.unregister("corrections_held")
    return held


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
    included."""
    left = " UNION ALL ".join(
        f"SELECT '{table}' AS place WHERE EXISTS (FROM {_own(database, table)})" for table in FACTS
    )
    with storage.transaction(connection):
        tables = connection.execute(left).fetchnumpy()["place"].tolist()
        for table in tables:
            connection.register(f"log_{table}", on_log(workspace_id, table))
        try:
            if tables:
                connection.execute(";".join(_equal_out(database, table) for table in tables))
        finally:
            for table in tables:
                connection.unregister(f"log_{table}")


def _equal_out(database: Path, table: str) -> str:
    names = ", ".join((*FACTS[table][1], NUMBER))
    return (
        f"DELETE FROM {market_snapshots.pending_table(database, table)} WHERE revision_id IN"
        f" (SELECT revision_id FROM (SELECT {names} FROM {_own(database, table)}"
        f" INTERSECT SELECT {names} FROM log_{table}))"
    )


__all__ = [
    "FACTS",
    "MADE_AGAIN",
    "NUMBER",
    "archived",
    "as_held",
    "bind",
    "lay_back",
    "on_log",
    "retire",
    "tell_numbers",
]
