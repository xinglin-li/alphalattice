"""A research as the log holds it: a goal's question, and the strategy files tried for it.

A try works for a goal when an idea stated on that goal is its own, or names it: a file another
research had judged joins under a new idea and its entry never changes (`history_file_tries`).
Everything here is read from the log, as it stood at any moment; nothing is stored, and what a
result means is not said. The files a bar counts are the whole store's, whatever research asked.
"""

from __future__ import annotations

import json
from bisect import bisect_right
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from operator import itemgetter
from typing import Any, Final, NamedTuple

from alphalattice.foundation.data_layer import project
from alphalattice.foundation.data_layer.history_file_results import TryResult, try_result
from alphalattice.foundation.data_layer.history_file_tries import (
    FIRST_STARTS,
    METHOD,
    require_goal,
)
from alphalattice.foundation.data_layer.log import HostLog

_OPEN: Final = frozenset({"registered", "running"})
_QUESTION: Final = (
    "SELECT g.title, x.text, e.recorded_us FROM goal g JOIN event e ON e.seq = g.set_seq"
    " LEFT JOIN event_text x ON x.seq = g.set_seq WHERE g.goal_id = ?"
)
_BEGUN: Final = f"SELECT json_group_array(seq) FROM ({FIRST_STARTS})"
_TRIES: Final = (
    "SELECT json_group_array(json_object("
    "'trial_id', t.trial_id, 'file', json_extract(r.params, '$.file'),"
    " 'label', json_extract(t.context, '$.label'), 'idea', x.text,"
    " 'parent', json_extract(t.context, '$.parent'),"
    " 'joined', h.hypothesis_id <> t.hypothesis_id, 'asked_us', e.recorded_us,"
    " 'asked_seq', e.seq, 'state', t.state, 'ended_seq', t.ended_seq,"
    " 'started_seq', (SELECT min(b.seq) FROM event b WHERE b.type = 'trial'"
    " AND b.subject_id = t.trial_id AND b.phase = 'started')))"
    " FROM hypothesis h JOIN event e ON e.seq = h.stated_seq JOIN event_text x ON x.seq = e.seq"
    " LEFT JOIN trial own ON own.hypothesis_id = h.hypothesis_id"
    " JOIN trial t ON t.trial_id = coalesce(own.trial_id, json_extract(e.attrs, '$.trial_id'))"
    " JOIN recipe r ON r.recipe_key = t.recipe_key"
    " WHERE h.goal_id IS ? AND e.workspace_id = ? AND r.method_id = ? AND e.seq <= ?"
)


class ResearchTry(NamedTuple):
    """One file's try as a research holds it."""

    trial_id: str
    file: str
    label: str
    idea: str
    """What this research asked it under."""
    parent: str | None
    """The try it was changed from."""
    joined: bool
    """Whether it was tried before this research asked it, and gave the result it had."""
    asked_us: int
    """When this research asked it."""
    state: str
    files_then: int | None
    """How many files the store had tried when it started, itself among them; None until then."""
    result: TryResult | None
    """What it came to; None while it is open, and when a person stopped it."""


@dataclass(frozen=True, slots=True)
class Research:
    """A goal's question and its tries, in the order they were asked; for no goal, the
    workspace's loose tries."""

    title: str | None
    objective: str | None
    began_us: int | None
    """When its goal was opened; the first loose try's moment for no goal."""
    files_now: int
    tries: tuple[ResearchTry, ...]


def research(
    log: HostLog, workspace: str, goal: str | None, *, known_us: int | None = None
) -> Research:
    """The research of `goal` in `workspace`, as the log stood at `known_us`, or stands.

    Raises:
        DataError: The workspace held no such goal then.
    """
    with log.reading() as con:
        until = con.execute(
            "SELECT ifnull(max(seq), 0) FROM event WHERE ? IS NULL OR recorded_us <= ?",
            (known_us, known_us),
        ).fetchone()[0]
        require_goal(con, workspace, goal, until)
        method = project.lineage(con, "method", METHOD)
        begun = sorted(json.loads(con.execute(_BEGUN, (method,)).fetchone()[0]))
        asked = json.loads(con.execute(_TRIES, (goal, workspace, method, until)).fetchone()[0])
        known = (as_known(row, begun, until) for row in sorted(asked, key=itemgetter("asked_seq")))
        tries = tuple(
            one if one.state in _OPEN else one._replace(result=try_result(con, one.trial_id))
            for one in known
        )
        title, objective, began = (
            (None, None, tries[0].asked_us if tries else None)
            if goal is None
            else con.execute(_QUESTION, (goal,)).fetchone()
        )
    return Research(title, objective, began, bisect_right(begun, until), tries)


def as_known(row: Mapping[str, Any], begun: Sequence[int], until: int) -> ResearchTry:
    """A try as it stood at the event `until`, before its result is read. `begun` holds where each
    file of the store first started, in order."""
    started, ended = (
        row[seq] is not None and row[seq] <= until for seq in ("started_seq", "ended_seq")
    )
    said = {name: row[name] for name in ("trial_id", "file", "label", "idea", "parent")}
    return ResearchTry(
        **said,
        joined=bool(row["joined"]),
        asked_us=row["asked_us"],
        state=row["state"] if ended else "running" if started else "registered",
        files_then=bisect_right(begun, row["started_seq"]) if started else None,
        result=None,
    )


__all__ = ["Research", "ResearchTry", "as_known", "research"]
