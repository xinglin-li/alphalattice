"""How a workspace's stock list is told of on the machine's log, and when its data updates were
published.

A past day is read as the workspace held it at a moment, and an update counts from the hour it was
published. That hour is a field of its event. It is read from the committed log, which any process
may read: a judge of past days may run in a worker, which holds no log.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Final

from alphalattice.foundation.data_layer.history_runtime import workspace_folder_key
from alphalattice.foundation.data_layer.log import HostLog, define_in, read_committed_log
from alphalattice.foundation.data_layer.root import data_root

AUDIT: Final = "action_audit.received"
Forms = dict[str, tuple[str, dict[str, object]]]
"""Event types by name: what each says, and its form."""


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
    words, form = forms[type_]
    spec = {"work": False, "durable": False} | form
    define_in(log, connection, "event_type", type_, words, spec, workspace=workspace_id)
    log.record(
        type_,
        (str(form["subject"]), subject),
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


__all__ = ["AUDIT", "Forms", "audit_says", "published_hours", "tell", "workspace_of"]
