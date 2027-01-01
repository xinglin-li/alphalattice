"""Every finished work of a workspace as the log holds it, by its own id.

An entry is a goal, a day's update under neither a goal nor another Task, a set of versions named
together for no goal, or a strategy file judged by itself for none. It is found by the uuid it has
already, whole or by its last characters, as a commit is. A page is one statement, a goal's end and
the one sentence it came to included.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Final, Literal, NamedTuple

from alphalattice.foundation.data_layer.history_file_results import (
    DAYS_TOGETHER,
    LEAD,
    LEAD_ERROR,
    RANKED_DAYS,
    RANKING,
    RANKING_ERROR,
    SCORECARDS,
    SESSIONS,
)
from alphalattice.foundation.data_layer.history_file_tries import (
    BACKUP_FILE_COUNT,
    HELD_TO,
    METHOD,
    SET_ENDED,
    SET_ENTERED,
    STARTS,
    TOLD,
)
from alphalattice.foundation.data_layer.history_work_facts import CONCLUDED
from alphalattice.foundation.data_layer.log import HostLog
from alphalattice.foundation.data_layer.project import GOAL_WORDS, QUESTION

type EntrySource = Literal["goal", "day", "file", "set", "strategy_stop"]
type EntryKind = Literal["research", "backtest", "factor", "day"]
type Holds = Callable[[str | None, bool], bool]
"""Whether a list holds a goal, by its title and whether anything was done under it: an update of a
day, or a study or a judged file that finished."""
KINDS: Final[tuple[EntryKind, ...]] = ("research", "backtest", "factor", "day")
"""What an entry was, for the person: a research unless its every study was a factor screen or a
book's own, a day where it brought the positions up to a date or was a first use, which is there
for one."""

_DAYS: Final = "('portfolio_public_watermark_advancement', 'portfolio_decision_update')"
"""The Tasks that bring positions up to a date."""
_METHOD: Final = "(SELECT definition_id FROM definition_name WHERE family = 'method' AND name = ?1)"
_STUDY: Final = (
    "CASE l.name WHEN 'portfolio_public_development_replay' THEN 'portfolio'"
    " WHEN 'strategy_judge' THEN 'file' WHEN 'strategy_set' THEN 'file'"
    " WHEN 'research_experiment' THEN"
    " json_extract(k.record_json, '$.input.payload.plan.program.kind') END"
)
_UNDER: Final = (
    "named AS MATERIALIZED (SELECT s.subject_id AS set_id, s.seq, v.key AS place,"
    " v.value AS trial_id, b.seq IS NOT NULL AND json_extract(b.attrs, '$.set') IS NULL AS alone,"
    " c.seq AS ended_seq, CASE WHEN c.seq IS NULL OR t.ended_seq < c.seq THEN v.value END AS came"
    f" FROM event s JOIN json_each(s.attrs, '$.tries') v ON s.type = '{SET_ENTERED}'"
    " AND json_extract(s.attrs, '$.goal') IS NULL LEFT JOIN event b ON b.type = 'trial'"
    " AND b.subject_id = v.value AND b.phase = 'started'"
    f" LEFT JOIN event c ON c.type = '{SET_ENDED}' AND c.subject_id = s.subject_id"
    " LEFT JOIN trial t ON t.trial_id = v.value),"
    " under AS MATERIALIZED (SELECT trial_id, set_id, min(((came IS NULL) << 52) + seq) FROM named"
    " WHERE trial_id IS NOT NULL AND NOT alone GROUP BY trial_id)"
)
"""The versions of each set named for no goal, and the set each try stands under: the first that
named it, and was not ended before it had its result (`came`) where another was not. One that was
judged by itself is a work of its own, whatever set names it later."""
_ENTRIES: Final = (
    f"{_UNDER},"
    " ran AS MATERIALIZED (SELECT k.goal_id, max(k.state_seq, k.lifecycle_seq) AS moved_seq,"
    f" l.name IN {_DAYS} AS days, k.lifecycle = 'SUCCEEDED' AS ended,"
    f" {_STUDY} AS study"
    " FROM task k JOIN definition_lineage l ON l.definition_id = k.type_id"
    " WHERE k.goal_id IS NOT NULL),"
    " work AS MATERIALIZED (SELECT goal_id, max(moved_seq) AS moved_seq, max(days) AS days,"
    " min(study) AS first_study, max(study) AS last_study,"
    " max(days OR ended AND ifnull(study, 'file') <> 'file') AS did FROM ran GROUP BY goal_id),"
    " came AS MATERIALIZED (SELECT w.goal_id FROM trial_scope w JOIN trial t"
    " ON t.trial_id = w.trial_id WHERE t.state = 'completed' AND w.goal_id IS NOT NULL"
    " UNION SELECT h.goal_id FROM hypothesis h JOIN event e ON e.seq = h.stated_seq"
    " JOIN trial t ON t.trial_id = json_extract(e.attrs, '$.trial_id')"
    " WHERE t.state = 'completed' AND h.goal_id IS NOT NULL),"
    " entries AS MATERIALIZED ("
    "SELECT 'goal' AS source, CASE WHEN json_extract(s.attrs, '$.kind') = 'FIRST_USE'"
    " THEN 'day' ELSE entry_kind(w.days, w.first_study, w.last_study) END AS kind,"
    " ifnull(json_extract(s.attrs, '$.kind') = 'FIRST_USE', 0) AS first_use,"
    " g.goal_id AS subject_id, g.workspace_id, json_extract(s.attrs, '$.title') AS title,"
    " json_extract(c.attrs, '$.state') AS state,"
    " g.set_seq AS opened_seq, c.seq AS ended_seq, s.seq AS asked_seq, g.experience_id,"
    " max(g.set_seq, ifnull(c.seq, 0), ifnull(w.moved_seq, 0), ifnull((SELECT max(e.seq)"
    " FROM event e WHERE e.type = 'product.operation'"
    " AND e.workspace_id = g.workspace_id"
    " AND json_extract(e.attrs, '$.subject.goal_id') = +g.goal_id), 0))"
    " AS moved_seq"
    " FROM goal g JOIN event s ON s.seq = (SELECT max(e.seq) FROM event e"
    f" WHERE e.type IN {GOAL_WORDS} AND e.subject_id = g.goal_id)"
    " LEFT JOIN event c ON c.seq = (SELECT max(e.seq) FROM event e"
    " WHERE e.type = 'goal.closed' AND e.subject_id = g.goal_id)"
    " LEFT JOIN work w ON w.goal_id = g.goal_id"
    " WHERE entry_held(json_extract(s.attrs, '$.title'), 0)"
    " OR entry_held(json_extract(s.attrs, '$.title'), ifnull(w.did, 0)"
    " OR g.goal_id IN (SELECT goal_id FROM came))"
    " UNION ALL SELECT 'day', 'day', 0, k.task_id, k.workspace_id, NULL, k.state,"
    " k.requested_seq, k.ended_seq, NULL, k.experience_id, max(k.state_seq, k.lifecycle_seq)"
    " FROM task k WHERE k.workspace_id IS NOT NULL AND k.type_id IN (SELECT definition_id"
    f" FROM definition_name WHERE family = 'event_type' AND name IN {_DAYS})"
    " UNION ALL SELECT 'file', 'backtest', 0, t.trial_id, s.workspace_id,"
    " json_extract(t.context, '$.label'), t.state, t.registered_seq, t.ended_seq, h.stated_seq,"
    " t.experience_id, t.state_seq"
    f" FROM recipe r JOIN trial t ON r.method_id = {_METHOD} AND t.recipe_key = r.recipe_key"
    " JOIN selection s ON s.selection_id = t.selection_id"
    " LEFT JOIN hypothesis h ON h.hypothesis_id = t.hypothesis_id WHERE h.goal_id IS NULL"
    " AND t.trial_id NOT IN (SELECT trial_id FROM under)"
    " UNION ALL SELECT 'set', 'backtest', 0, s.subject_id, s.workspace_id,"
    " json_extract(s.attrs, '$.label'), CASE WHEN n.ended_seq IS NOT NULL THEN 'cancelled'"
    " WHEN count(t.trial_id) = count(t.ended_seq) THEN 'completed' ELSE 'running' END, s.seq,"
    " coalesce(n.ended_seq, CASE WHEN count(t.trial_id) = count(t.ended_seq)"
    " THEN max(s.seq, ifnull(max(t.ended_seq), 0)) END), s.seq, NULL,"
    " coalesce(n.ended_seq, max(s.seq, ifnull(max(t.state_seq), 0)))"
    " FROM event s JOIN named n ON n.set_id = s.subject_id"
    " LEFT JOIN trial t ON t.trial_id = n.trial_id"
    f" WHERE s.type = '{SET_ENTERED}' GROUP BY s.seq"
    " UNION ALL SELECT 'strategy_stop', 'research', 0, s.event_id, s.workspace_id,"
    " (SELECT group_concat(value, ', ') FROM json_each(s.attrs, '$.stopped_strategies')),"
    " 'completed', s.seq, s.seq, NULL, NULL, s.seq"
    " FROM event s LEFT JOIN event_text r ON r.seq = s.seq"
    " WHERE (?2 IS NULL OR s.workspace_id = ?2)"
    " AND s.type = 'product.operation' AND s.phase = 'completed'"
    " AND json_extract(s.attrs, '$.operation') = 'STRATEGY_DEACTIVATE'"
    " AND json_extract(s.attrs, '$.status') = 'DEACTIVATED'"
    " AND json_type(s.attrs, '$.stopped_strategies') = 'array'"
    " AND (json_extract(s.attrs, '$.stop_reason_withheld') = 1"
    " OR CASE WHEN json_extract(s.attrs, '$.observation.in_text')"
    " THEN json_extract(r.text, '$.text') ELSE r.text END IS NOT NULL))"
)
"""Each entry of the store, what it was, and the event of its own that moved it last: every goal
the reader's list holds, a day's update asked for under neither a goal nor another Task, and a file
or a set of versions tried for no goal. What was done under a goal is looked for only where its
title alone does not settle it."""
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
    " WHERE a.trial_id = asked.came AND m.metric_id IN (SELECT definition_id FROM definition_name"
    " WHERE family = 'metric' AND name IN {names}))"
)
"""A try's own measure, by the name each kind of file has for it. A cross join reads in the order
written, so a page reads its own tries and never every result of the metric. `came` is the try,
and nothing where its result came after the set that asked it was ended. A bar is read as of
`until`, where that set was ended or the goal closed, as the work's own page reads it."""
_TOLD: Final = TOLD.format(file="json_extract(r.params, '$.file')")
_FROM_BACKUP: Final = BACKUP_FILE_COUNT.format(trial="t.trial_id", until="asked.until")
_TRIED: Final = (
    "asked AS MATERIALIZED (SELECT h.goal_id AS subject_id, coalesce(own.trial_id,"
    " json_extract(e.attrs, '$.trial_id')) AS trial_id, h.stated_seq AS seq, 0 AS place,"
    " coalesce(own.trial_id, json_extract(e.attrs, '$.trial_id')) AS came,"
    " (SELECT g.closed_seq FROM goal g WHERE g.goal_id = h.goal_id) AS until"
    " FROM hypothesis h"
    " JOIN event e ON e.seq = h.stated_seq"
    " LEFT JOIN trial own ON own.hypothesis_id = h.hypothesis_id"
    " WHERE h.goal_id IN (SELECT subject_id FROM page WHERE source = 'goal')"
    " UNION ALL SELECT subject_id, subject_id, opened_seq, 0, subject_id, NULL FROM page"
    " WHERE source = 'file'"
    " UNION ALL SELECT n.set_id, n.trial_id, h.stated_seq, n.place, n.came, n.ended_seq"
    " FROM page p"
    " JOIN named n ON n.set_id = p.subject_id JOIN trial t ON t.trial_id = n.trial_id"
    " JOIN hypothesis h ON h.hypothesis_id = t.hypothesis_id),"
    " tried AS MATERIALIZED (SELECT asked.subject_id, json_group_array(json_object("
    "'trial', t.trial_id, 'state', iif(asked.came IS NULL, 'cancelled', t.state),"
    f" 'held_to', {HELD_TO.format(until='asked.until')},"
    " 'label', json_extract(t.context, '$.label'),"
    " 'idea', iif(?8, (SELECT x.text FROM event_text x WHERE x.seq = asked.seq), NULL),"
    " 'asked_us', a.recorded_us,"
    f" 'files_from_backup', {_FROM_BACKUP},"
    f" 'told', {_TOLD},"
    f" 'lead', {_MEASURED.format(names=(LEAD, RANKING))},"
    f" 'error', {_MEASURED.format(names=(LEAD_ERROR, RANKING_ERROR))},"
    f" 'sessions', {_MEASURED.format(names=(SESSIONS, RANKED_DAYS))},"
    f" 'together', {_MEASURED.format(names=f"('{DAYS_TOGETHER}')")},"
    " 'scorecard', (SELECT a.content_digest FROM artifact a WHERE a.trial_id = asked.came"
    " AND a.type_id IN (SELECT definition_id FROM definition_name WHERE family = 'artifact_type'"
    f" AND name IN {tuple(card.type for card in SCORECARDS.values())}))"
    ") ORDER BY asked.place, asked.seq) AS tries"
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
    " ORDER BY o.lifecycle IN ('QUEUED', 'RUNNING', 'CANCEL_REQUESTED') DESC,"
    " o.lifecycle_seq DESC LIMIT 1) WHEN 'set' THEN"
    " (SELECT o.task_id FROM task o JOIN definition_lineage n ON n.definition_id = o.type_id"
    " WHERE n.name = 'strategy_set'"
    " AND json_extract(o.record_json, '$.input.payload.set') = p.subject_id"
    " ORDER BY o.requested_seq DESC LIMIT 1) END)"
)
_DAY: Final = (
    f"({_SAID} WHERE k.task_id = CASE p.source WHEN 'day' THEN p.subject_id WHEN 'goal' THEN"
    " (SELECT o.task_id FROM task o JOIN definition_lineage n ON n.definition_id = o.type_id"
    f" WHERE o.goal_id = p.subject_id AND n.name IN {_DAYS}"
    " ORDER BY o.lifecycle = 'SUCCEEDED' DESC, n.name DESC, o.lifecycle_seq DESC LIMIT 1) END)"
)
"""The update an entry's day is: its own Task, or the one of its goal that finished last, one of the
strategies before a saved book's."""
_PAGE: Final = (
    f"WITH begun AS MATERIALIZED ({STARTS.replace('?1', _METHOD)}),"
    f" {_ENTRIES}, {_PAGED}, {_TRIED}"
    " SELECT json_object("
    "'counts', (SELECT json_group_object(kind, held) FROM"
    " (SELECT kind, count(*) AS held FROM held GROUP BY kind)),"
    " 'total', (SELECT count(*) FROM wanted), 'files_now',"
    " (SELECT coalesce(sum(files), 0) FROM begun),"
    " 'reviews', (SELECT json_group_object(session, concluded) FROM (SELECT"
    " json_extract(b.target, '$.formation_session') AS session, max(json_extract(e.attrs,"
    " '$.publication') IN (SELECT json_extract(d.attrs, '$.review') FROM event d"
    f" WHERE d.type = '{CONCLUDED}')) AS concluded FROM event e JOIN prediction b"
    " ON b.prediction_id = e.subject_id WHERE e.type = 'review.published'"
    " AND (?2 IS NULL OR e.workspace_id = ?2) GROUP BY 1)),"
    " 'opens', (SELECT json_group_object(session, opens_us) FROM (SELECT"
    " json_extract(target, '$.formation_session') AS session,"
    " min(json_extract(target, '$.entry_open_us')) AS opens_us FROM prediction GROUP BY 1)),"
    " 'entries', (SELECT json_group_array(json_object("
    "'source', p.source, 'kind', p.kind, 'subject', p.subject_id, 'opened_seq', p.opened_seq,"
    " 'workspace', p.workspace_id, 'title',"
    " CASE WHEN ?8 OR p.source = 'goal' AND NOT entry_held(p.title, 0) THEN p.title END,"
    " 'asked', CASE WHEN ?8 THEN"
    " CASE p.source WHEN 'set' THEN json_extract(asks.text, '$.idea')"
    f" ELSE {QUESTION.format(event='said', text='asks')} END END,"
    " 'state', p.state,"
    " 'opened_us', opened.occurred_us, 'ended_us', ended.occurred_us,"
    " 'outcome', CASE p.source WHEN 'goal' THEN json_extract(ended.attrs, '$.outcome') END,"
    " 'came', CASE WHEN ?8 THEN CASE p.source WHEN 'goal' THEN came.text"
    " WHEN 'strategy_stop' THEN CASE WHEN json_extract(ended.attrs, '$.observation.in_text')"
    " THEN json_extract(came.text, '$.text') ELSE came.text END END END,"
    " 'by_agent', json_extract(ended.attrs, '$.stop_reason_by_agent'),"
    " 'word', CASE p.source WHEN 'day' THEN (SELECT json(d.attrs) FROM event d"
    f" WHERE d.type = '{CONCLUDED}' AND d.subject_id = p.subject_id"
    " ORDER BY d.seq DESC LIMIT 1) END,"
    " 'moved_us', moved.occurred_us, 'moved_seq', p.last_seq, 'noted_us', noted.occurred_us,"
    f" 'note', iif(?8, json(note.text), NULL), 'task', json({_TASK}), 'first_use', p.first_use,"
    f" 'day', json({_DAY}), 'tries', json(tried.tries)))"
    " FROM page p JOIN event opened ON opened.seq = p.opened_seq"
    " JOIN event moved ON moved.seq = p.last_seq LEFT JOIN event ended ON ended.seq = p.ended_seq"
    " LEFT JOIN event said ON said.seq = p.asked_seq"
    " LEFT JOIN event_text asks ON asks.seq = p.asked_seq"
    " LEFT JOIN event_text came ON came.seq = p.ended_seq"
    " LEFT JOIN event noted ON noted.seq = p.note_seq"
    " LEFT JOIN event_text note ON note.seq = p.note_seq"
    " LEFT JOIN tried ON tried.subject_id = p.subject_id))"
)

_STUDIES: Final = (
    "SELECT json_group_array(json_object('task_id', task_id, 'study', study, 'horizon',"
    " CASE WHEN study LIKE 'factor.%' THEN ifnull(horizon, 1) END)) FROM"
    f" (SELECT k.task_id, {_STUDY} AS study, json_extract(k.record_json,"
    " '$.input.payload.plan.document.factor.prediction_horizon_sessions') AS horizon FROM task k"
    " JOIN definition_lineage l ON l.definition_id = k.type_id"
    " WHERE (k.goal_id = ?1 OR k.task_id IN (SELECT t.task_id FROM trial_scope w"
    " JOIN trial t ON t.trial_id = w.trial_id WHERE w.goal_id = ?1))"
    " AND k.lifecycle = 'SUCCEEDED' ORDER BY k.requested_seq)"
    " WHERE study IS NOT NULL AND study <> 'file'"
)
_FACTOR_WORKS: Final = (
    "SELECT DISTINCT coalesce(k.goal_id, w.goal_id) FROM task k"
    " JOIN definition_lineage l ON l.definition_id = k.type_id"
    " LEFT JOIN trial t ON t.task_id = k.task_id LEFT JOIN trial_scope w ON w.trial_id = t.trial_id"
    f" WHERE k.lifecycle = 'SUCCEEDED' AND (?1 IS NULL OR k.ended_seq <= ?1)"
    f" AND {_STUDY} LIKE 'factor.%' AND coalesce(k.goal_id, w.goal_id) IS NOT NULL"
)
_DONE: Final = (
    f"WITH {_ENTRIES},"
    f" ended AS (SELECT DISTINCT CASE WHEN l.name IN {_DAYS} THEN 'day' ELSE {_STUDY} END AS study,"
    " k.task_id, coalesce(k.goal_id, w.goal_id) AS goal_id, k.ended_seq FROM task k"
    " JOIN definition_lineage l ON l.definition_id = k.type_id"
    " LEFT JOIN goal g ON g.goal_id = k.goal_id LEFT JOIN trial t ON t.task_id = k.task_id"
    " LEFT JOIN trial_scope w ON w.trial_id = t.trial_id"
    " WHERE k.lifecycle = 'SUCCEEDED' AND ?2 IN (k.workspace_id, g.workspace_id)),"
    " judged AS (SELECT coalesce(own.trial_id, json_extract(q.attrs, '$.trial_id')) AS trial_id,"
    " h.goal_id FROM hypothesis h JOIN event q ON q.seq = h.stated_seq"
    " LEFT JOIN trial own ON own.hypothesis_id = h.hypothesis_id"
    " UNION SELECT trial_id, NULL FROM trial WHERE hypothesis_id IS NULL),"
    " found AS (SELECT 'research' AS kind, ended_seq, subject_id AS own, subject_id AS work"
    " FROM entries WHERE workspace_id = ?2 AND source = 'goal' AND kind = 'research'"
    " AND state = 'done' AND entry_held(title, 0)"
    " UNION ALL SELECT CASE substr(study, 1, instr(study || '.', '.') - 1) WHEN 'day' THEN 'day'"
    " WHEN 'factor' THEN 'factor' WHEN 'alpha' THEN 'model' WHEN 'portfolio' THEN 'backtest' END,"
    " ended_seq, task_id, coalesce(goal_id, task_id) FROM ended"
    " UNION ALL SELECT 'backtest', t.ended_seq, t.trial_id,"
    " coalesce(j.goal_id, u.set_id, t.trial_id)"
    " FROM judged j JOIN trial t ON t.trial_id = j.trial_id AND t.state = 'completed'"
    " LEFT JOIN under u ON u.trial_id = t.trial_id"
    f" JOIN recipe r ON r.recipe_key = t.recipe_key AND r.method_id = {_METHOD}"
    " JOIN selection s ON s.selection_id = t.selection_id AND s.workspace_id = ?2)"
    " SELECT json_group_array(json_array(f.kind, e.occurred_us, f.own, f.work)"
    " ORDER BY f.ended_seq) FROM found f JOIN event e ON e.seq = f.ended_seq"
    " WHERE f.kind IS NOT NULL"
)
"""Everything of a workspace that came to a result of its own, with the entry it stands in: a
research its agent finished, a day's positions, a judged file or a book's own backtest, a factor
study and a trained model. A goal that is held only for what was done under it counts by that
alone."""
_TRIED_FOR: Final = (
    f"WITH {_UNDER} SELECT coalesce(w.goal_id, u.set_id, t.trial_id),"
    " json_extract(t.context, '$.label')"
    " FROM trial t JOIN trial_scope w ON w.trial_id = t.trial_id"
    " LEFT JOIN under u ON u.trial_id = t.trial_id"
    f" JOIN recipe r ON r.recipe_key = t.recipe_key AND r.method_id = {_METHOD}"
    " WHERE t.trial_id = ?2 AND w.workspace_id = ?3"
)
_TITLE: Final[Mapping[str, str]] = {
    "goal": f"SELECT json_extract(attrs, '$.title') FROM event WHERE type IN {GOAL_WORDS}"
    " AND subject_id = ?1 ORDER BY seq DESC LIMIT 1",
    "file": "SELECT json_extract(context, '$.label') FROM trial WHERE trial_id = ?1",
    "set": f"SELECT json_extract(attrs, '$.label') FROM event WHERE type = '{SET_ENTERED}'"
    " AND subject_id = ?1 LIMIT 1",
}
"""One entry's own title, as `_ENTRIES` has it; a day has none."""
_IDEA: Final = (
    "SELECT x.text FROM hypothesis h JOIN event e ON e.seq = h.stated_seq"
    " JOIN event_text x ON x.seq = h.stated_seq"
    " LEFT JOIN trial own ON own.hypothesis_id = h.hypothesis_id WHERE h.goal_id = ?1"
    " AND coalesce(own.trial_id, json_extract(e.attrs, '$.trial_id')) = ?2"
    " ORDER BY h.stated_seq LIMIT 1"
)
_READ_ON: Final = (
    "SELECT u.name, min(iif(t.task_id IN (SELECT value FROM json_each(?2)), s.valid_from, NULL)),"
    " max(iif(t.task_id IN (SELECT value FROM json_each(?2)), s.valid_to, NULL))"
    " FROM trial t JOIN selection s ON s.selection_id = t.selection_id"
    " JOIN definition_lineage u ON u.definition_id = s.universe_id"
    " WHERE t.trial_id IN (SELECT value FROM json_each(?1))"
    " OR t.task_id IN (SELECT value FROM json_each(?2)) GROUP BY 1 ORDER BY 1"
)


_BEGAN_ON: Final = (
    "SELECT u.name, (SELECT max(v.version) FROM definition_version v"
    " WHERE v.definition_id = s.universe_id AND v.registered_seq <= s.made_seq),"
    " s.valid_from, s.valid_to, s.cutoff_us FROM trial_scope w"
    " JOIN trial t ON t.trial_id = w.trial_id JOIN selection s ON s.selection_id = t.selection_id"
    " LEFT JOIN definition_lineage u ON u.definition_id = s.universe_id"
    " WHERE w.goal_id = ? ORDER BY t.registered_seq LIMIT 1"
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
    """One file tried for an entry, with what the word it gets is worked out from."""

    trial: str
    state: str
    label: str | None
    idea: str | None
    """What it was tried for, as it was written before its first day."""
    asked_us: int
    """When this entry asked it."""
    lead: float | None
    """A strategy's, or how a model's scores ranked what followed."""
    error: float | None
    sessions: int | None
    """How many it was judged on; None for one judged before the log kept them: `scorecard` has
    them too."""
    together: int | None
    """How many sessions stay together in a model's error; None for a strategy's, whose error
    keeps its own."""
    scorecard: str | None
    """The digest of its scorecard; None until it has ended."""
    held_to: int | None = None
    """How many files its bar counts at least: the whole of the set it began in, if it did."""
    todays_members: bool = True
    """Whether it was judged on the list as it is today. The log does not say: a reader of the
    scorecard does, and a result nobody read it of counts as one that was."""
    adds: tuple[float, float | None, int | None] | None = None
    """What a strategy's file added to those judged before it, a year, with its error and the days
    that stands on. Its scorecard alone says it; None where nobody read it, or it was not asked
    then."""
    files_from_backup: int | None = None
    told: int = 1
    """The most versions its maker was ever said to have tried, this one among them."""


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
    horizon: int | None
    """How many sessions ahead a factor study looked, one where it named none; None for any
    other."""


class Entry(NamedTuple):
    """A finished work, or one under way, as the log holds it."""

    source: EntrySource
    kind: EntryKind
    subject: str
    """Its uuid: the goal's, the update's Task's, the set's or the try's."""
    workspace: str
    title: str | None
    """As it was opened; None for a day, whose Task holds no words."""
    asked: str | None
    """What was asked; None where nothing was, and where the words were forgotten."""
    state: str | None
    """A day's, a file's or a set's; a goal's end, `done` or `dropped`, and None while it has
    none."""
    opened_seq: int
    opened_us: int
    ended_us: int | None
    outcome: str | None
    """A goal's, as its submission gave it."""
    came: str | None
    """The one sentence a goal came to: its submission's summary, or why it was dropped; or why a
    strategy was stopped."""
    word: Mapping[str, Any] | None
    """What a day came to, as its verdict's `word`, `slots` and `tone`; None until it is known."""
    moved_us: int
    """When something of it last happened."""
    moved_seq: int
    noted_us: int | None
    note: Mapping[str, Any] | None
    """The review its current experience renders: its conclusion and lessons."""
    task: EntryTask | None
    """A day's own; a set's last; a goal's that runs, else the one it moved last."""
    first_use: bool
    day: EntryTask | None
    """The update that says which strategy's day this is and which session; None for what brought
    no positions up to a date."""
    tries: tuple[EntryTry, ...]
    """In the order they were asked, a set's in the order they were named."""
    by_agent: bool = False
    """Whether `came`, why a strategy was stopped, is in the words of the person's agent."""


class Done(NamedTuple):
    """One thing that came to a result of its own."""

    kind: str
    """`day`, `research`, `backtest`, `factor` or `model`."""
    at_us: int
    own: str
    """Its own id: a goal's, an update's or a study's Task's, or a trial's."""
    work: str
    """The entry it stands in; one asked for by two researches is given once for each."""


class EntryPage(NamedTuple):
    """The entries asked for, the last moved first."""

    entries: tuple[Entry, ...]
    counts: Mapping[str, int]
    """How many of each kind the workspace holds, whatever was asked for."""
    total: int
    """How many of the kind asked for."""
    files_now: int
    """How many strategy files this store has tried: what the bar of a try rises with."""
    reviews: Mapping[str, int]
    """Each session a published review is of, by its day, and whether its word is recorded."""
    opens: Mapping[str, int]
    """When the positions decided at each session's close were bought: at the next one's open."""


def _every(_title: str | None, _did: bool) -> bool:
    return True


def entries(
    log: HostLog,
    *,
    holds: Holds = _every,
    workspace: str | None = None,
    kind: EntryKind | None = None,
    work: str | None = None,
    after: tuple[int, int] | None = None,
    limit: int | None = None,
    told: bool = True,
) -> EntryPage:
    """The entries of `workspace`, or of the whole store.

    Args:
        log: The Host's log.
        holds: Which goals the list holds; every one unless said.
        workspace: Whose entries; None for every workspace of this store.
        kind: Only this kind.
        work: Only the entry of this id, or those whose id ends in these characters.
        after: The last row read, as its `moved_seq` and `opened_seq`: the page goes on from there.
        limit: How many at most; None for all.
        told: Whether with the words of each: its title, its question, what it came to, its note
            and the idea of each try. A reader that only counts asks for none, and each stands as
            None but the title that a list would not hold a goal for, which is nobody's words.
    """
    moved, last = (None, None) if after is None else after
    asked = (METHOD, workspace, kind, work, moved, last)
    page = _answered(log, _PAGE, (*asked, -1 if limit is None else limit, told), holds)
    held = sorted((_entry(row) for row in page["entries"]), key=_moved, reverse=True)
    counts = {name: page["counts"].get(name, 0) for name in KINDS}
    return EntryPage(tuple(held), counts, *(page[name] for name in EntryPage._fields[2:]))


def _answered(log: HostLog, asks: str, values: tuple[object, ...], holds: Holds) -> Any:
    """The one document a statement over the entries answers."""
    with log.reading() as con:
        con.create_function("entry_held", 2, holds, deterministic=True)
        con.create_function("entry_kind", 3, kind_of, deterministic=True)
        return json.loads(con.execute(asks, values).fetchone()[0])


def tried_for(log: HostLog, workspace: str, trial: str) -> tuple[str, str | None] | None:
    """The entry a file's try was entered for, its set or itself where that was no goal, and the
    try's label; None for no try of this workspace."""
    found = log.read(_TRIED_FOR, (METHOD, trial, workspace))
    return None if not found else (str(found[0][0]), found[0][1])


def title_of(log: HostLog, entry: Entry) -> str | None:
    """What an entry was titled, as `Entry.title` has it, where it was read without its words."""
    found = log.read(_TITLE[entry.source], (entry.subject,)) if entry.source in _TITLE else ()
    return None if not found or found[0][0] is None else str(found[0][0])


def idea_of(log: HostLog, goal: str, trial: str) -> str | None:
    """What a goal's try was for, as `EntryTry.idea` has it, where the entry was read without its
    words; None where nothing says."""
    found = log.read(_IDEA, (goal, trial))
    return str(found[0][0]) if found else None


def goal_spans(log: HostLog, workspace: str) -> dict[str, tuple[int, int | None]]:
    """When each goal of a workspace was set and when it was closed, None while it is open, by its
    id; one the list leaves out stands among them."""
    found = log.read(
        "SELECT g.goal_id, s.occurred_us, c.occurred_us FROM goal g JOIN event s"
        " ON s.seq = g.set_seq LEFT JOIN event c ON c.seq = g.closed_seq WHERE g.workspace_id = ?",
        (workspace,),
    )
    return {str(goal): (set_us, closed_us) for goal, set_us, closed_us in found}


def tasks_of(log: HostLog, workspace: str, kind: str) -> tuple[str, ...]:
    """The Tasks of one kind in a workspace, by their ids, the first asked for first."""
    found = log.read(
        "SELECT k.task_id FROM task k JOIN definition_lineage l ON l.definition_id = k.type_id"
        " WHERE l.name = ? AND k.workspace_id = ? ORDER BY k.requested_seq",
        (kind, workspace),
    )
    return tuple(str(task) for (task,) in found)


def studies(log: HostLog, goal: str) -> tuple[EntryStudy, ...]:
    """The studies a goal finished, in the order they were asked for."""
    found = log.read(_STUDIES, (goal,))
    return tuple(EntryStudy(**one) for one in json.loads(found[0][0]))


def factor_works(log: HostLog, until: int | None = None) -> frozenset[str]:
    """The goals that finished a factor study, by a place in the log or by now."""
    return frozenset(str(row[0]) for row in log.read(_FACTOR_WORKS, (until,)))


def done(log: HostLog, workspace: str, holds: Holds = _every) -> tuple[Done, ...]:
    """What came to a result of its own in `workspace`, by when it ended, in the goals that the
    list `holds`."""
    return tuple(Done(*one) for one in _answered(log, _DONE, (METHOD, workspace), holds))


def read_on(
    log: HostLog, trials: Sequence[str], tasks: Sequence[str]
) -> list[tuple[str, str | None, str | None]]:
    """Each list of stocks these files' tries and these studies' Tasks read, by name, with the
    first and the last day the studies read on it; a file's days are its scorecard's to say."""
    found = log.read(_READ_ON, (json.dumps(trials), json.dumps(tasks)))
    return [(str(name), first, last) for name, first, last in found]


class BeganOn(NamedTuple):
    """The data a goal's first try read, as its selection recorded them."""

    universe: str | None
    version: int | None
    """The list's version when the selection was made."""
    valid_from: str | None
    valid_to: str | None
    """The span of market dates it read, both ends in it."""
    cutoff_us: int
    """The moment they were read at: nothing known later is in them."""


def began_on(log: HostLog, goal: str) -> BeganOn | None:
    """What the first try entered for a goal read; None before one was."""
    found = log.read(_BEGAN_ON, (goal,))
    return BeganOn(*found[0]) if found else None


def _moved(entry: Entry) -> tuple[int, int]:
    return entry.moved_seq, entry.opened_seq


def _entry(row: Mapping[str, Any]) -> Entry:
    task, day = (row[name] and EntryTask(**row[name]) for name in ("task", "day"))
    tries = tuple(
        EntryTry(
            **one
            | {
                name: None if one[name] is None else int(one[name])
                for name in ("sessions", "together")
            }
        )
        for one in row["tries"] or ()
    )
    known = {"task": task, "day": day, "tries": tries}
    known |= {"first_use": bool(row["first_use"]), "by_agent": bool(row["by_agent"])}
    return Entry(**{**row, **known})


__all__ = ["KINDS", "Entry", "EntryKind", "EntryPage", "EntrySource", "EntryStudy", "EntryTask"]
__all__ += [
    "BeganOn",
    "Done",
    "EntryTry",
    "began_on",
    "done",
    "entries",
    "factor_works",
    "goal_spans",
    "idea_of",
    "kind_of",
    "read_on",
    "studies",
    "tasks_of",
    "title_of",
    "tried_for",
]
