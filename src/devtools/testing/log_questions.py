"""The recorder that holds each question the product asks its log to the events it names.

SQLite keeps no statistics of the log, and so takes the index by workspace for a question that names
an event's type or subject beside its workspace: it reads all the workspace ever did, each time, and
once for every row where the question stands inside another. Seconds on a new log never show it. So
the tests read the plan of each different question instead, the first time a process asks it, on
the connection and with the arguments it is asked with; a plan is the same on an empty log.
"""

from __future__ import annotations

import re
import sqlite3
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from types import FrameType
from typing import Any, Self

PRODUCT = Path(__file__).resolve().parents[2] / "alphalattice"
LOG = "log.sqlite"
_ALONE = re.compile(r"SEARCH (\w+) USING (?:COVERING )?INDEX event_workspace \(workspace_id=\?\)$")
_PAGE = re.compile(r"ORDER BY (?:\w+\.)?seq(?: DESC)? LIMIT\b")
_asked: set[str] = set()
_refused: list[str] = []


def reads_the_whole_workspace(question: str, plan: list[str]) -> bool:
    """Whether a step of the plan goes by the workspace alone where the question names more of that
    event: its type or its subject. One that names neither, or a range of the log, may; so may one
    for the first or the newest rows in the log's own order, which stops once it has them."""
    if _PAGE.search(" ".join(question.split())):
        return False
    for step in plan:
        if (found := _ALONE.search(step)) is not None:
            name = found[1]
            named = rf"\b{name}\.(type|subject_id)\b"
            if name == "event":
                named += r"|(?<![\w.])(type|subject_id)\s*(=|IN\b)"
            if re.search(named, question):
                return True
    return False


def _asker() -> str | None:
    """The product's place that asks: past the log's own doors; None where a test asks."""
    frame: FrameType | None = sys._getframe(1)
    while frame is not None:
        at = Path(frame.f_code.co_filename)
        if at.name not in {Path(__file__).name, "log.py", "contextlib.py"}:
            own = at.is_relative_to(PRODUCT)
            return f"{at.relative_to(PRODUCT).as_posix()}:{frame.f_lineno}" if own else None
        frame = frame.f_back
    return None


class _Cursor(sqlite3.Cursor):
    def execute(self, sql: str, parameters: Any = (), /) -> Self:
        new = sql not in _asked and "event" in sql and "workspace_id" in sql
        if new and (place := _asker()) is not None:
            _asked.add(sql)
            plain = sqlite3.Cursor(self.connection)
            plain.row_factory = None
            plan = plain.execute(f"EXPLAIN QUERY PLAN {sql}", parameters).fetchall()
            if reads_the_whole_workspace(sql, [str(row[3]) for row in plan]):
                _refused.append(
                    f"log_questions.whole_workspace: {place} names an event's type or subject and"
                    " reads every event of its workspace; write `+` before workspace_id, or before"
                    f" seq where it orders by it: {' '.join(sql.split())[:300]}"
                )
        return super().execute(sql, parameters)


class _Connection(sqlite3.Connection):
    def cursor(self, factory: Any = _Cursor) -> Any:
        return super().cursor(factory)

    def execute(self, sql: str, parameters: Any = (), /) -> sqlite3.Cursor:
        cursor: sqlite3.Cursor = self.cursor()
        return cursor.execute(sql, parameters)


def install() -> None:
    """Have each log opened from here on answer through the recorder."""
    opened: Callable[..., sqlite3.Connection] = sqlite3.connect

    def connect(database: Any, *args: Any, **options: Any) -> sqlite3.Connection:
        if LOG in str(database):
            options.setdefault("factory", _Connection)
        return opened(database, *args, **options)

    vars(sqlite3)["connect"] = connect


@contextmanager
def recorded_apart() -> Iterator[None]:
    """Hold apart what a test asks on purpose: each question is new in here, and none is kept."""
    asked, refused = set(_asked), take_refused()
    _asked.clear()
    try:
        yield
    finally:
        _asked.clear()
        _asked.update(asked)
        _refused[:] = refused


def take_refused() -> list[str]:
    """The refusals since last asked, each once."""
    refused, _refused[:] = list(_refused), []
    return refused


__all__ = ["install", "reads_the_whole_workspace", "recorded_apart", "take_refused"]
