"""How a workspace's stock list is told of on the machine's log, and when its data updates were
published.

A past day is read as the workspace held it at a moment, and an update counts from the hour it was
published. That hour is a field of its event. It is read from the committed log, which any process
may read: a judge of past days may run in a worker, which holds no log.
"""

from __future__ import annotations

import json
import sqlite3
import sys
import uuid
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer.history_runtime import (
    held,
    log_reader,
    opened_log,
    workspace_folder_key,
)
from alphalattice.foundation.data_layer.log import HostLog, define_in, read_committed_log
from alphalattice.foundation.data_layer.root import data_root

AUDIT: Final = "action_audit.received"
LATEST: Final = sys.maxsize
"""Past every moment: what stands now."""
UNDATED_READ: Final = "data_layer.frozen_input_read_undated"
Forms = dict[str, tuple[str, dict[str, object]]]
"""Event types by name: what each says, and its form."""


def define(
    log: HostLog, connection: sqlite3.Connection, forms: Forms, type_: str, workspace_id: str
) -> None:
    """Register one event type in the log's open unit, unless the log has it."""
    words, form = forms[type_]
    spec = {"work": False, "durable": False} | form
    define_in(log, connection, "event_type", type_, words, spec, workspace=workspace_id)


def log_rows(sql: str, given: Sequence[object]) -> Sequence[Sequence[Any]]:
    """The rows of one read of the log: the one this process holds, else the data root's as it is
    committed. A data root with no log yet has none."""
    with log_reader() as (_root, read):
        rows: Sequence[Sequence[Any]] = read(sql, given)
    return rows


def require_dated(cutoff_us: int, given: Sequence[object]) -> None:
    """Refuse a frozen copy's read that is not given its moment: it would be told of what came
    later.

    Raises:
        DataError: `data_layer.frozen_input_read_undated` for such a read.
    """
    if cutoff_us != LATEST and cutoff_us not in given:
        raise undated()


def undated() -> DataError:
    """The refusal of a frozen copy's read that has no moment."""
    return DataError(
        "a research input was asked what stands now, which it cannot know: ask its workspace, or"
        " bring the input up to date",
        code=UNDATED_READ,
    )


@dataclass(frozen=True, slots=True)
class Dated:
    """What the log tells of one workspace: as things stand, or, to a research input's frozen copy,
    as they stood at the input's own moment."""

    workspace_id: str | None
    """None for a folder the log knows no workspace by: nothing was ever told there."""
    cutoff_us: int = LATEST
    """The last moment a frozen copy knows of."""

    def _read(self, sql: str, *given: object) -> Sequence[Sequence[Any]]:
        """The rows of one read, given its moment where it is a frozen copy's (`require_dated`)."""
        require_dated(self.cutoff_us, given)
        return log_rows(sql, (self.workspace_id, *given))


def known(workspace_id: str | None) -> str:
    """The workspace of this name.

    Raises:
        DataError: `history.workspace_unknown` for a folder the log knows no workspace by.
    """
    if workspace_id is None:
        raise DataError(
            "the log knows no workspace by this folder; open it once with its Host",
            code="history.workspace_unknown",
        )
    return workspace_id


@contextmanager
def workspace_unit(
    workspace_id: str | None,
) -> Iterator[tuple[HostLog, sqlite3.Connection, str]]:
    """One decision on a workspace's list: what is read in it and what it tells are on the log
    whole, or not at all. One the log does not know is refused (`known`).
    """
    workspace = known(workspace_id)
    opened = opened_log()
    log = opened[0] if opened is not None else held()  # the one its readers read
    with log.unit() as connection:
        yield log, connection, workspace


def tell(
    log: HostLog,
    connection: sqlite3.Connection,
    forms: Forms,
    workspace_id: str,
    type_: str,
    subject: str,
    attrs: Mapping[str, object],
    *,
    occurred_us: int,
    text: str | None = None,
    row: uuid.UUID | None = None,
) -> None:
    """Append one event of a workspace's list in the log's open unit, its type registered by the
    first one. One that comes from an earlier release's row has the id worked out from that `row`,
    and nothing in it that another data root would make otherwise but the hour it is recorded."""
    define(log, connection, forms, type_, workspace_id)
    log.record(
        type_,
        (str(forms[type_][1]["subject"]), subject),
        attrs,
        text=text,
        workspace=workspace_id,
        node="maintenance",
        occurred_us=occurred_us,
        event_id=None if row is None else str(row),
        trace=None if row is None else row.hex,
    )


def audit_says(attrs: Mapping[str, Any], text: str | None) -> dict[str, Any]:
    """What an audit of a company's actions says but for the hour it was seen at: two that say the
    same are one audit, and the one that stands keeps its hour. An attribute that is null says
    nothing."""
    receipt = json.loads(text or "{}") | {"observed_at": None}
    return {name: value for name, value in attrs.items() if value is not None} | {
        "receipt": receipt
    }


def workspace_of(connection: sqlite3.Connection, folder: Path) -> str | None:
    """The id the log knows a workspace's folder by; None where it knows none."""
    row = connection.execute(
        "SELECT workspace_id FROM workspace WHERE folder = ? AND status IN ('active', 'missing')",
        (workspace_folder_key(folder),),
    ).fetchone()
    return None if row is None else str(row[0])


def published_hours(workspace: Path) -> tuple[int, ...]:
    """The hours the updates of the workspace in this folder were published, in microseconds."""
    with read_committed_log(data_root()) as log:
        hours = log.execute(
            "SELECT json_group_array(json_extract(attrs, '$.published_us')) FROM event"
            " WHERE type = 'data_update.received' AND +workspace_id = ?",
            (workspace_of(log, workspace),),
        ).fetchone()[0]
    return tuple(json.loads(hours))


__all__ = [
    "AUDIT",
    "Forms",
    "audit_says",
    "define",
    "known",
    "log_rows",
    "published_hours",
    "tell",
    "workspace_of",
    "workspace_unit",
]
