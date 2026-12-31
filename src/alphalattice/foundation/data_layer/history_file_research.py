"""A research as the log holds it: a goal's question, and what was tried for it.

A try works for a goal when an idea stated on that goal is its own, or names it: a file another
research had judged joins under a new idea and its entry never changes (`history_file_tries`).
Everything here is read from the log, as it stood at any moment; nothing is stored, and what a
result means is not said. The files a bar counts are the whole store's, whatever research asked.
The studies run for the goal stand beside its files (`history_studies`), and an idea written on
the goal that nothing was asked under is still to test.
"""

from __future__ import annotations

import json
from bisect import bisect_right
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from itertools import accumulate
from operator import itemgetter
from typing import Any, Final, NamedTuple

from alphalattice.foundation.data_layer import project
from alphalattice.foundation.data_layer.history_file_results import TryResult, try_result
from alphalattice.foundation.data_layer.history_file_tries import (
    BACKUP_FILE_COUNT,
    HELD_TO,
    METHOD,
    STARTS,
    require_goal,
)
from alphalattice.foundation.data_layer.history_studies import Study, studies
from alphalattice.foundation.data_layer.log import HostLog

_OPEN: Final = frozenset({"registered", "running"})
_QUESTION: Final = (
    "SELECT json_extract(e.attrs, '$.title'),"
    f" {project.QUESTION.format(event='e', text='x')}, o.recorded_us"
    " FROM goal g JOIN event o ON o.seq = g.set_seq JOIN event e ON e.seq = (SELECT max(s.seq)"
    f" FROM event s WHERE s.type IN {project.GOAL_WORDS} AND s.subject_id = g.goal_id"
    " AND s.seq <= ?) LEFT JOIN event_text x ON x.seq = e.seq WHERE g.goal_id = ?"
)
"""A goal's title and question as they stood at an event, and when it was opened."""
BEGUN: Final = f"SELECT json_group_array(json_array(seq, files)) FROM ({STARTS})"
_TRIES: Final = (
    "SELECT json_group_array(json_object("
    "'trial_id', t.trial_id, 'file', json_extract(r.params, '$.file'),"
    " 'model_file', json_extract(r.params, '$.costs') = '{}',"
    " 'label', json_extract(t.context, '$.label'), 'idea', x.text,"
    " 'parent', json_extract(t.context, '$.parent'),"
    " 'joined', h.hypothesis_id <> t.hypothesis_id, 'asked_us', e.recorded_us,"
    " 'asked_seq', e.seq, 'state', t.state, 'ended_seq', t.ended_seq,"
    " 'ended_us', (SELECT ended.recorded_us FROM event ended WHERE ended.seq = t.ended_seq),"
    " 'search_name', json_extract(e.attrs, '$.search_name'),"
    " 'search_overrun_reason', json_extract(e.attrs, '$.search_overrun_reason'),"
    f" 'files_from_backup', {BACKUP_FILE_COUNT.format(trial='t.trial_id', until='?4')},"
    " 'started_seq', (SELECT min(b.seq) FROM event b WHERE b.type = 'trial'"
    " AND b.subject_id = t.trial_id AND b.phase = 'started'),"
    f" 'held_to', {HELD_TO.format(until='?4')}))"
    " FROM hypothesis h JOIN event e ON e.seq = h.stated_seq JOIN event_text x ON x.seq = e.seq"
    " LEFT JOIN trial own ON own.hypothesis_id = h.hypothesis_id"
    " JOIN trial t ON t.trial_id = coalesce(own.trial_id, json_extract(e.attrs, '$.trial_id'))"
    " JOIN recipe r ON r.recipe_key = t.recipe_key"
    " WHERE h.goal_id IS ?1 AND e.workspace_id = ?2 AND r.method_id = ?3 AND e.seq <= ?4"
)


_TO_TEST: Final = (
    "SELECT json_group_array(json_array(x.text, e.recorded_us) ORDER BY e.seq)"
    " FROM hypothesis h JOIN event e ON e.seq = h.stated_seq JOIN event_text x ON x.seq = e.seq"
    " WHERE h.goal_id = ? AND e.seq <= ?"  # the goal is the workspace's own: `require_goal`
    " AND json_extract(e.attrs, '$.statement_id') IS NOT NULL"
    " AND (h.standing = 'open' OR h.standing_seq > ?) AND NOT EXISTS (SELECT 1 FROM trial t"
    " WHERE t.hypothesis_id = h.hypothesis_id AND t.registered_seq <= ?)"
)
_RESEARCHED: Final = (
    "SELECT json_group_array(goal_id ORDER BY last DESC) FROM"
    " (SELECT goal_id, max(seq) AS last FROM"
    " (SELECT w.goal_id, t.registered_seq AS seq FROM trial_scope w"
    " JOIN trial t ON t.trial_id = w.trial_id WHERE w.workspace_id = ?"
    " UNION ALL SELECT h.goal_id, h.stated_seq FROM hypothesis h"
    " JOIN event e ON e.seq = h.stated_seq WHERE e.workspace_id = ?) GROUP BY goal_id)"
)


_FILES: Final = (
    "SELECT json_extract(r.params, '$.file'), (SELECT json_extract(p.params, '$.file')"
    " FROM trial f JOIN recipe p ON p.recipe_key = f.recipe_key"
    " WHERE f.trial_id = json_extract(t.context, '$.parent'))"
    " FROM trial t JOIN recipe r ON r.recipe_key = t.recipe_key"
    " JOIN selection s ON s.selection_id = t.selection_id"
    " WHERE t.trial_id = ? AND s.workspace_id = ?"
)


_GOALS_OF: Final = (
    "SELECT json_group_object(s.task_id, s.goal_id) FROM json_each(?) n"
    " JOIN task_scope s ON s.task_id = n.value WHERE s.goal_id IS NOT NULL"
)


class Idea(NamedTuple):
    """An idea written on a goal before anything was tried for it."""

    text: str
    stated_us: int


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
    ended_us: int | None = None
    asked_seq: int = 0
    ended_seq: int | None = None
    search_name: str | None = None
    search_overrun_reason: str | None = None
    model_file: bool = False
    """A model's file has no trade costs in its recipe."""
    files_from_backup: int | None = None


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
    studies: tuple[Study, ...] = ()
    to_test: tuple[Idea, ...] = ()
    """The ideas written on its goal that no try was asked under, in the order written."""


def research(
    log: HostLog,
    workspace: str,
    goal: str | None,
    *,
    known_us: int | None = None,
    through_close: bool = False,
    apart: Collection[str] = (),
) -> Research:
    """The research of `goal` in `workspace`, as the log stood at `known_us`, or stands. With
    `through_close`, its own closing event also bounds the read. A study whose method is in
    `apart` answers no question and is left out.

    Raises:
        DataError: The workspace held no such goal then.
    """
    with log.reading() as con:
        until = con.execute(
            "SELECT ifnull(max(seq), 0) FROM event WHERE ? IS NULL OR recorded_us <= ?",
            (known_us, known_us),
        ).fetchone()[0]
        require_goal(con, workspace, goal, until)
        if through_close and goal is not None:
            (closed,) = con.execute(
                "SELECT closed_seq FROM goal WHERE goal_id = ? AND workspace_id = ?",
                (goal, workspace),
            ).fetchone()
            if closed is not None:
                until = min(until, closed)
        method = project.lineage(con, "method", METHOD)
        begun = begun_by(json.loads(con.execute(BEGUN, (method,)).fetchone()[0]))
        asked = json.loads(con.execute(_TRIES, (goal, workspace, method, until)).fetchone()[0])
        known = (as_known(row, begun, until) for row in sorted(asked, key=itemgetter("asked_seq")))
        tries = tuple(
            one if one.state in _OPEN else one._replace(result=try_result(con, one.trial_id))
            for one in known
        )
        ran = studies(con, workspace, goal, until, apart=apart)
        written = con.execute(_TO_TEST, (goal, until, until, until)).fetchone()[0]
        tested = {one.idea for one in tries}
        title, objective, began = (
            (None, None, min((one.asked_us for one in (*tries, *ran)), default=None))
            if goal is None
            else con.execute(_QUESTION, (until, goal)).fetchone()
        )
    ideas = (Idea(*one) for one in json.loads(written))
    return Research(
        title=title,
        objective=objective,
        began_us=began,
        files_now=begun(until),
        tries=tries,
        studies=ran,
        to_test=tuple(one for one in ideas if one.text not in tested),
    )


def researched(log: HostLog, workspace: str) -> tuple[str | None, ...]:
    """The goals of `workspace` something was tried or stated for, the one asked last first; None
    among them stands for its loose tries."""
    return tuple(json.loads(log.read(_RESEARCHED, (workspace, workspace))[0][0]))


def goals_of(log: HostLog, tasks: Iterable[str]) -> dict[str, str]:
    """The goal each of `tasks` ran for, its own or that of the Task around it; one that ran for
    none is not there."""
    found: dict[str, str] = json.loads(log.read(_GOALS_OF, (json.dumps(list(tasks)),))[0][0])
    return found


def files_of(log: HostLog, workspace: str, trial: str) -> tuple[str | None, str | None]:
    """The file a try of `workspace` judged and the one it was changed from, each by its hash;
    None for what it has none of."""
    found = log.read(_FILES, (trial, workspace))
    return (found[0][0], found[0][1]) if found else (None, None)


def parent_result(log: HostLog, workspace: str, trial: str) -> TryResult | None:
    """What the exact try this version started from came to, in this workspace."""
    with log.reading() as con:
        parent = con.execute(
            "SELECT p.trial_id FROM trial t JOIN selection s ON s.selection_id = t.selection_id"
            " JOIN trial p ON p.trial_id = json_extract(t.context, '$.parent')"
            " JOIN selection ps ON ps.selection_id = p.selection_id"
            " WHERE t.trial_id = ? AND s.workspace_id = ? AND ps.workspace_id = s.workspace_id",
            (trial, workspace),
        ).fetchone()
        return None if parent is None else try_result(con, parent[0])


def begun_by(starts: Iterable[Iterable[int]]) -> Callable[[int], int]:
    """How many files a bar counts by an event, from where each start stands and what it brings."""
    where, files = zip(*sorted(starts), strict=True) if starts else ((), ())
    so_far = [0, *accumulate(files)]
    return lambda until: so_far[bisect_right(where, until)]


def as_known(row: Mapping[str, Any], begun: Callable[[int], int], until: int) -> ResearchTry:
    """A try as it stood at the event `until`, before its result is read. `begun` counts the files
    the store had started by an event (`begun_by`)."""
    started, ended = (
        row[seq] is not None and row[seq] <= until for seq in ("started_seq", "ended_seq")
    )
    said = {name: row[name] for name in ("trial_id", "file", "label", "idea", "parent")}
    origin = row.get("files_from_backup") if started else None
    return ResearchTry(
        **said,
        joined=bool(row["joined"]),
        asked_us=row["asked_us"],
        state=row["state"] if ended else "running" if started else "registered",
        files_then=origin or row.get("held_to") or begun(row["started_seq"]) if started else None,
        result=None,
        ended_us=row.get("ended_us") if ended else None,
        asked_seq=row.get("asked_seq", 0),
        ended_seq=row["ended_seq"] if ended else None,
        search_name=row.get("search_name"),
        search_overrun_reason=row.get("search_overrun_reason"),
        model_file=bool(row.get("model_file")),
        files_from_backup=origin,
    )


__all__ = [
    "BEGUN",
    "Idea",
    "Research",
    "ResearchTry",
    "as_known",
    "begun_by",
    "files_of",
    "goals_of",
    "parent_result",
    "research",
    "researched",
]
