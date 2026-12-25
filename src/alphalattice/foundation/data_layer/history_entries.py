"""Every finished work of a workspace as the log holds it, by its own id.

An entry is a goal, a day's update under neither a goal nor another Task, or a strategy file judged
for no goal. It is found by the uuid it has already, whole or by its last characters, as a commit
is. A page is one statement, a goal's end and the one sentence it came to included.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping
from typing import Any, Final, Literal, NamedTuple

from alphalattice.foundation.data_layer.history_file_results import LEAD, LEAD_ERROR, SESSIONS
from alphalattice.foundation.data_layer.history_file_tries import FIRST_STARTS, METHOD
from alphalattice.foundation.data_layer.log import HostLog

type EntrySource = Literal["goal", "day", "file"]
type EntryKind = Literal["research", "backtest", "factor", "day"]
KINDS: Final[tuple[EntryKind, ...]] = ("research", "backtest", "factor", "day")
"""What an entry was, for the person: a research unless its every study was a factor screen or a
book's own, a day where it brought the positions up to a date."""

_DAYS: Final = "('portfolio_public_watermark_advancement', 'portfolio_decision_update')"
"""The Tasks that bring positions up to a date."""
_METHOD: Final = "(SELECT definition_id FROM definition_name WHERE family = 'method' AND name = ?1)"
_STUDY: Final = (
    "CASE l.name WHEN 'portfolio_public_development_replay' THEN 'portfolio'"
    " WHEN 'strategy_judge' THEN 'file' WHEN 'research_experiment' THEN"
    " json_extract(k.record_json, '$.input.payload.plan.program.kind') END"
)
_ENTRIES: Final = (
    "ran AS MATERIALIZED (SELECT k.goal_id, max(k.state_seq, k.lifecycle_seq) AS moved_seq,"
    f" l.name IN {_DAYS} AS days,"
    f" {_STUDY} AS study"
    " FROM task k JOIN definition_lineage l ON l.definition_id = k.type_id"
    " WHERE k.goal_id IS NOT NULL),"
    " work AS MATERIALIZED (SELECT goal_id, max(moved_seq) AS moved_seq, max(days) AS days,"
    " min(study) AS first_study, max(study) AS last_study FROM ran GROUP BY goal_id),"
    " used AS MATERIALIZED (SELECT CAST(json_extract(attrs, '$.subject.goal_id') AS TEXT)"
    " AS goal_id, max(seq) AS moved_seq FROM event WHERE type = 'product.operation' GROUP BY 1),"
    " entries AS MATERIALIZED ("
    "SELECT 'goal' AS source, CASE WHEN json_extract(s.attrs, '$.kind') = 'FIRST_USE'"
    " THEN 'research' ELSE entry_kind(w.days, w.first_study, w.last_study) END AS kind,"
    " g.goal_id AS subject_id, g.workspace_id, json_extract(s.attrs, '$.title') AS title,"
    " json_extract(c.attrs, '$.state') AS state,"
    " g.set_seq AS opened_seq, c.seq AS ended_seq, s.seq AS asked_seq, g.experience_id,"
    " max(g.set_seq, ifnull(w.moved_seq, 0), ifnull(u.moved_seq, 0)) AS moved_seq"
    " FROM goal g JOIN event s ON s.seq = (SELECT max(e.seq) FROM event e"
    " WHERE e.type = 'goal.set' AND e.subject_id = g.goal_id)"
    " LEFT JOIN event c ON c.seq = (SELECT max(e.seq) FROM event e"
    " WHERE e.type = 'goal.closed' AND e.subject_id = g.goal_id)"
    " LEFT JOIN work w ON w.goal_id = g.goal_id LEFT JOIN used u ON u.goal_id = g.goal_id"
    " UNION ALL SELECT 'day', 'day', k.task_id, k.workspace_id, NULL, k.state,"
    " k.requested_seq, k.ended_seq, NULL, k.experience_id, max(k.state_seq, k.lifecycle_seq)"
    " FROM task k WHERE k.workspace_id IS NOT NULL AND k.type_id IN (SELECT definition_id"
    f" FROM definition_name WHERE family = 'event_type' AND name IN {_DAYS})"
    " UNION ALL SELECT 'file', 'backtest', t.trial_id, s.workspace_id,"
    " json_extract(t.context, '$.label'), t.state, t.registered_seq, t.ended_seq, h.stated_seq,"
    " t.experience_id, t.state_seq"
    f" FROM recipe r JOIN trial t ON r.method_id = {_METHOD} AND t.recipe_key = r.recipe_key"
    " JOIN selection s ON s.selection_id = t.selection_id"
    " LEFT JOIN hypothesis h ON h.hypothesis_id = t.hypothesis_id WHERE h.goal_id IS NULL)"
)
"""Each entry of the store, what it was, and the event of its own that moved it last: every goal,
a day's update asked for under neither a goal nor another Task, and a file tried for no goal."""
_PAGED: Final = (
    "held AS MATERIALIZED (SELECT i.*, max(i.moved_seq, ifnull(m.made_seq, 0)) AS last_seq,"
    " v.note_seq FROM entries i LEFT JOIN experience_made m ON m.experience_id = i.experience_id"
    " LEFT JOIN experience_version v ON v.experience_id = i.experience_id AND v.version = 1"
    " WHERE ?2 IS NULL OR i.workspace_id = ?2),"
    " wanted AS MATERIALIZED (SELECT * FROM held WHERE (?3 IS NULL OR kind = ?3)"
    " AND (?4 IS NULL OR substr(subject_id, -length(?4)) = ?4)),"
    " page AS MATERIALIZED (SELECT * FROM wanted"
    " WHERE ?5 IS NULL OR (last_seq, opened_seq) < (?5, ?6)"
    " ORDER BY last_seq DESC, opened_seq DESC LIMIT ?7)"
)
_MEASURED: Final = (
    "(SELECT m.value FROM artifact a CROSS JOIN measure m ON m.artifact_id = a.artifact_id"
    " WHERE a.trial_id = t.trial_id AND m.metric_id = (SELECT definition_id FROM definition_name"
    " WHERE family = 'metric' AND name = '{name}'))"
)
"""A try's own measure. A cross join reads in the order written, so a page reads its own tries and
never every result of the metric."""
_TRIED: Final = (
    "asked AS MATERIALIZED (SELECT h.goal_id AS subject_id, coalesce(own.trial_id,"
    " json_extract(e.attrs, '$.trial_id')) AS trial_id, h.stated_seq AS seq FROM hypothesis h"
    " JOIN event e ON e.seq = h.stated_seq"
    " LEFT JOIN trial own ON own.hypothesis_id = h.hypothesis_id"
    " WHERE h.goal_id IN (SELECT subject_id FROM page WHERE source = 'goal')"
    " UNION ALL SELECT subject_id, subject_id, opened_seq FROM page WHERE source = 'file'),"
    " tried AS MATERIALIZED (SELECT asked.subject_id, json_group_array(json_object("
    "'trial', t.trial_id, 'state', t.state, 'label', json_extract(t.context, '$.label'),"
    " 'asked_us', a.recorded_us,"
    f" 'lead', {_MEASURED.format(name=LEAD)}, 'error', {_MEASURED.format(name=LEAD_ERROR)},"
    f" 'sessions', ifnull({_MEASURED.format(name=SESSIONS)}, 0)) ORDER BY asked.seq) AS tries"
    " FROM asked CROSS JOIN trial t ON t.trial_id = asked.trial_id"
    " JOIN event a ON a.seq = asked.seq"
    f" JOIN recipe r ON r.recipe_key = t.recipe_key AND r.method_id = {_METHOD}"
    " GROUP BY asked.subject_id)"
)
_SAID: Final = (
    "SELECT json_object('task_id', k.task_id, 'kind', l.name, 'lifecycle', k.lifecycle,"
    " 'failure_code', json_extract(k.record_json, '$.failure_code'),"
    " 'package', coalesce(json_extract(k.record_json, '$.input.payload.plan.package_id'),"
    " json_extract(k.record_json, '$.input.payload.plan.strategy_package_id')),"
    " 'session', coalesce("
    "json_extract(k.record_json, '$.input.payload.plan.decision_sessions[#-1]'),"
    " json_extract(k.record_json, '$.input.payload.plan.observed_through')))"
    " FROM task k JOIN definition_lineage l ON l.definition_id = k.type_id"
)
_TASK: Final = (
    f"({_SAID} WHERE k.task_id = CASE p.source WHEN 'day' THEN p.subject_id WHEN 'goal' THEN"
    " (SELECT o.task_id FROM task o WHERE o.goal_id = p.subject_id"
    " ORDER BY o.lifecycle_seq DESC LIMIT 1) END)"
)
_PAGE: Final = (
    f"WITH begun AS MATERIALIZED ({FIRST_STARTS.replace('= ?', f'= {_METHOD}')}),"
    f" {_ENTRIES}, {_PAGED}, {_TRIED}"
    " SELECT json_object("
    "'counts', (SELECT json_group_object(kind, held) FROM"
    " (SELECT kind, count(*) AS held FROM held GROUP BY kind)),"
    " 'total', (SELECT count(*) FROM wanted), 'files_now', (SELECT count(*) FROM begun),"
    " 'entries', (SELECT json_group_array(json_object("
    "'source', p.source, 'kind', p.kind, 'subject', p.subject_id, 'opened_seq', p.opened_seq,"
    " 'workspace', p.workspace_id, 'title', p.title, 'asked', asks.text, 'state', p.state,"
    " 'opened_us', opened.occurred_us, 'ended_us', ended.occurred_us,"
    " 'outcome', CASE p.source WHEN 'goal' THEN json_extract(ended.attrs, '$.outcome') END,"
    " 'came', CASE p.source WHEN 'goal' THEN came.text END,"
    " 'moved_us', moved.occurred_us, 'moved_seq', p.last_seq, 'noted_us', noted.occurred_us,"
    f" 'note', json(note.text), 'task', json({_TASK}), 'tries', json(tried.tries)))"
    " FROM page p JOIN event opened ON opened.seq = p.opened_seq"
    " JOIN event moved ON moved.seq = p.last_seq LEFT JOIN event ended ON ended.seq = p.ended_seq"
    " LEFT JOIN event_text asks ON asks.seq = p.asked_seq"
    " LEFT JOIN event_text came ON came.seq = p.ended_seq"
    " LEFT JOIN event noted ON noted.seq = p.note_seq"
    " LEFT JOIN event_text note ON note.seq = p.note_seq"
    " LEFT JOIN tried ON tried.subject_id = p.subject_id))"
)

_STUDIES: Final = (
    "SELECT json_group_array(json_object('task_id', task_id, 'study', study)) FROM"
    f" (SELECT k.task_id, {_STUDY} AS study FROM task k"
    " JOIN definition_lineage l ON l.definition_id = k.type_id"
    " WHERE k.goal_id = ? AND k.lifecycle = 'SUCCEEDED' ORDER BY k.requested_seq)"
    " WHERE study IS NOT NULL AND study <> 'file'"
)


_CAME: Final = (
    "SELECT g.value, (SELECT json_extract(e.attrs, '$.kind') FROM event e"
    " WHERE e.type = 'goal.set' AND e.subject_id = g.value ORDER BY e.seq DESC LIMIT 1),"
    f" ({_SAID} WHERE k.goal_id = g.value AND k.lifecycle = 'SUCCEEDED'"
    " AND l.name = 'portfolio_public_watermark_advancement'"
    " ORDER BY k.lifecycle_seq DESC LIMIT 1) FROM json_each(?) g"
)


def kind_of(updated: int | None, first_study: str | None, last_study: str | None) -> EntryKind:
    """What a goal was: `updated` says whether it brought the positions up to a date, and the two
    studies are the first and the last of its own by name, None where it ran none."""
    if updated:
        return "day"
    ran = {(study or "").partition(".")[0] for study in (first_study, last_study)}
    found: dict[str, EntryKind] = {"factor": "factor", "portfolio": "backtest"}
    return found.get(ran.pop(), "research") if len(ran) == 1 else "research"


class EntryTry(NamedTuple):
    """One strategy file tried for an entry, with what the word it gets is worked out from."""

    trial: str
    state: str
    label: str | None
    asked_us: int
    """When this entry asked it."""
    lead: float | None
    error: float | None
    sessions: int


class EntryTask(NamedTuple):
    """A day's Task, or the one a goal moved last."""

    task_id: str
    kind: str
    lifecycle: str
    failure_code: str | None
    package: str | None
    session: str | None
    """The last session an update decided, or a saved book was brought up to."""


class EntryStudy(NamedTuple):
    """A study a goal finished."""

    task_id: str
    study: str
    """What it studied, as its program names it."""


class Entry(NamedTuple):
    """A finished work, or one under way, as the log holds it."""

    source: EntrySource
    kind: EntryKind
    subject: str
    """Its uuid: the goal's, the update's Task's or the try's."""
    workspace: str
    title: str | None
    """As it was opened; None for a day, whose Task holds no words."""
    asked: str | None
    """What was asked; None where nothing was, and where the words were forgotten."""
    state: str | None
    """A day's or a file's; a goal's end, `done` or `dropped`, and None while it has none."""
    opened_seq: int
    opened_us: int
    ended_us: int | None
    outcome: str | None
    """A goal's, as its submission gave it."""
    came: str | None
    """The one sentence a goal came to: its submission's summary, or why it was dropped."""
    moved_us: int
    """When something of it last happened."""
    moved_seq: int
    noted_us: int | None
    note: Mapping[str, Any] | None
    """The review its current experience renders: its conclusion and lessons."""
    task: EntryTask | None
    tries: tuple[EntryTry, ...]
    """In the order they were asked."""


class EntryPage(NamedTuple):
    """The entries asked for, the last moved first."""

    entries: tuple[Entry, ...]
    counts: Mapping[str, int]
    """How many of each kind the workspace holds, whatever was asked for."""
    total: int
    """How many of the kind asked for."""
    files_now: int
    """How many strategy files this store has tried: what the bar of a try rises with."""


def entries(
    log: HostLog,
    *,
    workspace: str | None = None,
    kind: EntryKind | None = None,
    work: str | None = None,
    after: tuple[int, int] | None = None,
    limit: int | None = None,
) -> EntryPage:
    """The entries of `workspace`, or of the whole store.

    Args:
        log: The Host's log.
        workspace: Whose entries; None for every workspace of this store.
        kind: Only this kind.
        work: Only the entry of this id, or those whose id ends in these characters.
        after: The last row read, as its `moved_seq` and `opened_seq`: the page goes on from there.
        limit: How many at most; None for all.
    """
    moved, last = (None, None) if after is None else after
    asked = (METHOD, workspace, kind, work, moved, last)
    with log.reading() as con:
        con.create_function("entry_kind", 3, kind_of, deterministic=True)
        found = con.execute(_PAGE, (*asked, -1 if limit is None else limit)).fetchone()
    page = json.loads(found[0])
    held = sorted((_entry(row) for row in page["entries"]), key=_moved, reverse=True)
    counts = {name: page["counts"].get(name, 0) for name in KINDS}
    return EntryPage(tuple(held), counts, page["total"], page["files_now"])


def studies(log: HostLog, goal: str) -> tuple[EntryStudy, ...]:
    """The studies a goal finished, in the order they were asked for."""
    found = log.read(_STUDIES, (goal,))
    return tuple(EntryStudy(**one) for one in json.loads(found[0][0]))


def updates(log: HostLog, goals: Collection[str]) -> dict[str, tuple[bool, EntryTask | None]]:
    """Whether each of `goals` is a first use, and the update of its own that finished last, whose
    day is what the goal came to."""
    found = log.read(_CAME, (json.dumps(sorted(goals)),))
    return {
        str(goal): (kind == "FIRST_USE", None if day is None else EntryTask(**json.loads(day)))
        for goal, kind, day in found
    }


def _moved(entry: Entry) -> tuple[int, int]:
    return entry.moved_seq, entry.opened_seq


def _entry(row: Mapping[str, Any]) -> Entry:
    task = None if row["task"] is None else EntryTask(**row["task"])
    tries = tuple(
        EntryTry(**{**one, "sessions": int(one["sessions"])}) for one in row["tries"] or ()
    )
    return Entry(**{**row, "task": task, "tries": tries})


__all__ = ["KINDS", "Entry", "EntryKind", "EntryPage", "EntrySource", "EntryStudy", "EntryTask"]
__all__ += ["EntryTry", "entries", "kind_of", "studies", "updates"]
