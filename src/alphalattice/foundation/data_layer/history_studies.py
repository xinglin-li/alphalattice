"""The studies of a research as the log holds them, beside its strategy files.

A study is a trial of any method but a strategy file's. It works for the goal its idea was stated
on, else for the goal its Task ran under; for no goal it is a loose one of its workspace. Two
trials tried nothing of their own and are left out: one that read an earlier result back, and a
stop whose same Task then ran to its end.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Collection, Iterable, Mapping
from operator import itemgetter
from typing import TYPE_CHECKING, Any, Final, NamedTuple

from alphalattice.foundation.data_layer.history_file_tries import METHOD

if TYPE_CHECKING:
    from alphalattice.foundation.data_layer.log import HostLog

_STUDIES: Final = (
    "SELECT json_group_array(json_object('trial_id', t.trial_id, 'task_id', t.task_id,"
    " 'question', t.hypothesis_id, 'idea', x.text, 'method', n.name, 'universe', u.name,"
    " 'valid_from', s.valid_from, 'valid_to', s.valid_to, 'asked_us', e.recorded_us,"
    " 'asked_seq', t.registered_seq, 'state', t.state, 'ended_seq', t.ended_seq,"
    " 'produced', t.result_artifact IS NOT NULL,"
    " 'started_seq', (SELECT min(b.seq) FROM event b WHERE b.type = 'trial'"
    " AND b.subject_id = t.trial_id AND b.phase = 'started')))"
    " FROM trial t JOIN trial_scope w ON w.trial_id = t.trial_id"
    " JOIN selection s ON s.selection_id = t.selection_id"
    " JOIN recipe r ON r.recipe_key = t.recipe_key"
    " JOIN definition_lineage n ON n.definition_id = r.method_id"
    " LEFT JOIN definition_lineage u ON u.definition_id = s.universe_id"
    " JOIN event e ON e.seq = t.registered_seq"
    " LEFT JOIN hypothesis h ON h.hypothesis_id = t.hypothesis_id"
    " LEFT JOIN event_text x ON x.seq = h.stated_seq"
    " WHERE w.workspace_id = ? AND w.goal_id IS ? AND t.registered_seq <= ?"
)
_MEASURES: Final = (
    "SELECT json_group_object(trial_id, json(held)) FROM (SELECT a.trial_id,"
    " json_group_array(json_array(n.name, json(m.dims), m.value) ORDER BY n.name, m.dims) AS held"
    " FROM json_each(?) o CROSS JOIN artifact a ON a.trial_id = o.value"
    " JOIN measure m ON m.artifact_id = a.artifact_id"
    " JOIN definition_lineage n ON n.definition_id = m.metric_id GROUP BY a.trial_id)"
)
"""What each of the studies named recorded, all of them in one read."""


class StudyMeasure(NamedTuple):
    """One recorded measure of a study."""

    metric: str
    dims: dict[str, Any]
    value: float | None


class Study(NamedTuple):
    """One study as a research holds it."""

    trial_id: str
    task_id: str | None
    question: str | None
    """The stated idea it tries, by its id; None where nobody stated one."""
    idea: str | None
    """That idea's words."""
    method: str
    universe: str | None
    """The list of stocks it read."""
    valid_from: str | None
    valid_to: str | None
    asked_us: int
    state: str
    measures: tuple[StudyMeasure, ...]
    """What it recorded once it had ended."""


def studies(
    con: sqlite3.Connection,
    workspace: str,
    goal: str | None,
    until: int,
    *,
    apart: Collection[str] = (),
) -> tuple[Study, ...]:
    """The studies of `goal` in `workspace`, or its loose ones, in the order they were asked, as
    the log stood at the event `until`.

    Args:
        con: An open reading of the log.
        workspace: The workspace they ran in.
        goal: The goal they ran for; None for no goal.
        until: The last event known.
        apart: The methods that answer no question.
    """
    rows = json.loads(con.execute(_STUDIES, (workspace, goal, until)).fetchone()[0])
    known = as_known(rows, until, apart)
    ended = json.dumps([row["trial_id"] for row in known if row["state"] == "completed"])
    recorded = json.loads(con.execute(_MEASURES, (ended,)).fetchone()[0])
    return tuple(
        Study(
            **{name: row[name] for name in Study._fields if name != "measures"},
            measures=tuple(StudyMeasure(*one) for one in recorded.get(row["trial_id"], ())),
        )
        for row in known
    )


def beside(
    log: HostLog, workspace: str, task: str, *, apart: Collection[str] = ()
) -> tuple[Study, ...]:
    """Every study of the research the study of `task` stands in, itself among them, in the order
    they were asked; none where the log holds no study of that Task in `workspace`."""
    with log.reading() as con:
        found = con.execute(
            "SELECT w.goal_id FROM trial t JOIN trial_scope w ON w.trial_id = t.trial_id"
            " WHERE t.task_id = ? AND w.workspace_id = ?",
            (task, workspace),
        ).fetchone()
        if found is None:
            return ()
        (until,) = con.execute("SELECT ifnull(max(seq), 0) FROM event").fetchone()
        return studies(con, workspace, found[0], until, apart=apart)


def as_known(
    rows: Iterable[Mapping[str, Any]], until: int, apart: Collection[str] = ()
) -> list[dict[str, Any]]:
    """The studies that tried something of their own, in the order they were asked, each in the
    state the events up to `until` had left it in."""
    asked = []
    for row in sorted(rows, key=itemgetter("asked_seq")):
        started, ended = (
            row[seq] is not None and row[seq] <= until for seq in ("started_seq", "ended_seq")
        )
        state = row["state"] if ended else "running" if started else "registered"
        read_back = state == "completed" and not row["produced"]
        if row["method"] != METHOD and row["method"] not in apart and not read_back:
            asked.append({**row, "state": state})
    done = {row["task_id"] for row in asked if row["state"] == "completed"} - {None}
    return [row for row in asked if row["state"] != "failed" or row["task_id"] not in done]


__all__ = ["Study", "StudyMeasure", "as_known", "beside", "studies"]
