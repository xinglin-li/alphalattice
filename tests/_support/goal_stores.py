"""A workspace's goals for a test that runs no Host: the workspace stands on the log first, as a
Host's own open puts it there."""

from __future__ import annotations

from pathlib import Path

from alphalattice.control.product_host.publication.goals import REVISIONS_READ, GoalStore
from alphalattice.foundation.data_layer.history_runtime import held, workspace_on_log


def goal_store(artifacts: Path, workspace_id: str = "workspace") -> GoalStore:
    """The goals of the workspace whose artifacts these are."""
    workspace_on_log(artifacts.parent, workspace_id, workspace_id)
    return GoalStore(artifacts, workspace_id)


def damaged(goal_id: object, text: str, *, entry: int | None = None) -> str:
    """Put `text` in place of a goal's last revision, or of the entry at this place of its record,
    as a damaged file leaves it for the Host that starts next; what stood there."""
    types = ("goal.revised", "goal.revised")
    if entry is not None:
        types = ("goal.entry_recorded", "update.entry_recorded")
    with held().unit() as con:
        ((seq, stood),) = con.execute(
            "SELECT t.seq, t.text FROM event e JOIN event_text t USING (seq) WHERE e.type IN (?, ?)"
            " AND e.subject_id = ? AND (?4 IS NULL OR json_extract(e.attrs, '$.place') = ?4)"
            " ORDER BY e.seq DESC LIMIT 1",
            (*types, str(goal_id), entry),
        )
        ((never,),) = con.execute(
            "SELECT sql FROM sqlite_schema WHERE name = 'event_text_no_update'"
        )
        con.execute("DROP TRIGGER event_text_no_update")
        con.execute("UPDATE event_text SET text = ? WHERE seq = ?", (text, seq))
        con.execute(never)
    REVISIONS_READ.clear()
    return str(stood)
