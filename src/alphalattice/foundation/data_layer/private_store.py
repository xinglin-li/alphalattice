"""What the Host must keep and may never show: the seeds its members' keys come from, and a text
of an earlier release that holds a credential.

It is a file of its own beside the log. No event holds what is in it, no read of the product
answers with it, and no backup carries it: a store restored elsewhere has none of it, and what
needed it ends by name. A row is written before the event that rests on it, so an event never names
a row that is not there; one no event names yet changes nothing, and is taken by the next try.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Final

FILE: Final = "private.sqlite"
SEED: Final = "committee_seed"
"""The seed of an update's committee or a review's thread, by its id."""
WITHHELD: Final = "withheld_text"
"""The text of an event that says its text is withheld, by the event's id."""
_TABLE: Final = (
    "CREATE TABLE IF NOT EXISTS private (workspace_id TEXT NOT NULL, kind TEXT NOT NULL,"
    " name TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY (workspace_id, kind, name))"
    " STRICT, WITHOUT ROWID"
)


def _file(root: Path) -> Path:
    return root / "machine" / FILE


@contextmanager
def _writing(root: Path) -> Iterator[sqlite3.Connection]:
    with closing(sqlite3.connect(_file(root))) as connection, connection:
        connection.execute("PRAGMA synchronous = FULL")
        connection.execute(_TABLE)
        yield connection


def keep(root: Path, workspace: str, kind: str, values: Mapping[str, str]) -> None:
    """Keep each value under its name, on the disk when this returns; one kept already stands."""
    with _writing(root) as connection:
        connection.executemany(
            "INSERT INTO private VALUES (?, ?, ?, ?) ON CONFLICT DO NOTHING",
            [(workspace, kind, name, value) for name, value in values.items()],
        )


def kept(root: Path, workspace: str, kind: str, name: str) -> str | None:
    """The value under a name; None where this store has none, or its first write was cut before
    its table was made. It may undo a write that was cut, which a read-only open refuses to do."""
    if not _file(root).is_file():
        return None
    with closing(sqlite3.connect(_file(root))) as connection:
        made = "SELECT 1 FROM sqlite_schema WHERE name = 'private'"
        if connection.execute(made).fetchone() is None:
            return None
        row = connection.execute(
            "SELECT value FROM private WHERE workspace_id = ? AND kind = ? AND name = ?",
            (workspace, kind, name),
        ).fetchone()
    return None if row is None else str(row[0])


def forget(root: Path, workspace: str) -> None:
    """Remove all of a workspace that was deleted."""
    if _file(root).is_file():
        with _writing(root) as connection:
            connection.execute("DELETE FROM private WHERE workspace_id = ?", (workspace,))


__all__ = ["FILE", "SEED", "WITHHELD", "forget", "keep", "kept"]
