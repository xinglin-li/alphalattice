"""The one owner of an engine transaction: its BEGIN, COMMIT and ROLLBACK are written here.

`transaction(connection)` begins, runs the block, and commits after the block, outside the
handler that rolls back: a COMMIT that fails raises its own cause, never a ROLLBACK's complaint
that no transaction is open. A ROLLBACK runs only while the transaction is open (the block
raised before COMMIT, or a COMMIT the engine left open, as SQLite does when it is busy); one that
fails itself is noted on the block's error, which stays the cause. A block inside another on the
same connection joins it: only the outermost begins and ends it. The connection is anything whose
`execute(statement)` runs a statement, a DuckDB or SQLite connection or a product's wrapper of
one; a result that streams (DuckDB's) is run to its end.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

_OPEN: set[int] = set()
"""The connections inside an owner's transaction, by identity, while it is open."""
_LOCK = threading.Lock()


class Transaction:
    """An open transaction: `discard` makes its normal end a ROLLBACK, for a block that only
    proves what its writes would do, or that found nothing to keep."""

    def __init__(self, connection: Any, *, joined: bool = False) -> None:
        """Hold `connection`'s open transaction; `joined` when an outer block on it owns its end."""
        self.connection = connection
        self.joined = joined
        self.discarded = False

    def discard(self) -> None:
        """End the transaction with ROLLBACK when the block ends normally; a block that joined
        another's cannot, since the outer block decides its end."""
        if self.joined:
            raise RuntimeError("storage.transaction_joined_cannot_discard")
        self.discarded = True


def _run(connection: Any, statement: str) -> None:
    result = connection.execute(statement)
    complete = getattr(result, "complete", None)
    if callable(complete):
        complete()


def _still_open(connection: Any, error: BaseException) -> bool:
    """Whether a COMMIT that failed left the transaction open, read from the engine itself: a
    SQLite connection's `in_transaction` attribute, a product wrapper's `in_transaction()`
    method. A raw DuckDB connection has neither, and DuckDB ends a failed COMMIT's transaction.
    A check that fails itself is noted on the COMMIT's error, which stays the cause, and nothing
    more is sent."""
    try:
        state = getattr(connection, "in_transaction", False)
        return bool(state() if callable(state) else state)
    except Exception as failed:
        error.add_note(f"its open state could not be read: {failed}")
        return False


@contextmanager
def transaction(connection: Any, *, begin: str = "BEGIN TRANSACTION") -> Iterator[Transaction]:
    """Run the block in one transaction on `connection`, begun with `begin`.

    Args:
        connection: What runs the statements, held by the caller, who also closes it.
        begin: The statement that opens it: ``BEGIN IMMEDIATE`` for a SQLite writer, ``BEGIN
            TRANSACTION READ ONLY`` for a DuckDB reader.

    Yields:
        The open transaction; a block inside another on the same connection joins it.

    Raises:
        The block's own error after the ROLLBACK, or the COMMIT's own error.
    """
    key = id(connection)
    with _LOCK:
        joined = key in _OPEN
        _OPEN.add(key)
    if joined:
        yield Transaction(connection, joined=True)
        return
    try:
        _run(connection, begin)
        held = Transaction(connection)
        try:
            yield held
        except BaseException as error:
            _rollback(connection, error)
            raise
        if held.discarded:
            _run(connection, "ROLLBACK")
            return
        try:
            _run(connection, "COMMIT")
        except BaseException as error:
            if _still_open(connection, error):
                _rollback(connection, error)
            raise
    finally:
        with _LOCK:
            _OPEN.discard(key)


def _rollback(connection: Any, error: BaseException) -> None:
    try:
        _run(connection, "ROLLBACK")
    except Exception as failed:  # the block's error stays the cause
        error.add_note(f"its rollback also failed: {failed}")
