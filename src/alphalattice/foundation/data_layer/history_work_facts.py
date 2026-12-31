"""What is known of a work only while it happens, on the log: the word a day came to, and that a
work was opened in the Workbench. And what the log holds of one work beside its row: who asked it
in which words, who did it, what was weighed and not run, and which next step was taken up.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any, Final, NamedTuple

from alphalattice.foundation.data_layer.log import HostLog, define_in
from alphalattice.kernel.config import HOST_ITSELF

CONCLUDED: Final = "day.concluded"
"""The event of the word a day's update came to; its subject is the update's Task."""
OPENED: Final = "workbench.opened"
"""The event of a work's first opening in the Workbench; its subject is the entry."""
SENT_ON: Final = "work.sent_on"
"""The event of what came of sending a finished work to the person's own receiver."""
_DEFINITIONS: Final = {
    CONCLUDED: (
        "A day's update came to its one word: its review was published, and its committee, if one"
        " sat, had closed.",
        {
            "work": False,
            "subject": "task",
            "required": ["word", "slots", "tone", "review"],
            "text": "none",
            "durable": False,
        },
    ),
    OPENED: (
        "A finished work was opened in the Workbench for the first time.",
        {"work": False, "subject": "entry", "required": [], "text": "none", "durable": False},
    ),
    SENT_ON: (
        "A finished work arrived at the person's own receiver, or was too large for it.",
        {"work": False, "subject": "goal", "required": ["came"], "text": "none", "durable": False},
    ),
}
_UNSENT: Final = (
    "SELECT e.subject_id, json_extract(e.attrs, '$.tell') AS tell FROM event e"
    " WHERE e.type = 'goal.closed' AND e.workspace_id = ? AND tell IS NOT NULL AND NOT EXISTS"
    f" (SELECT 1 FROM event s WHERE s.type = '{SENT_ON}' AND s.subject_id = e.subject_id)"
    " ORDER BY e.seq"
)
_UNCONCLUDED: Final = (
    "SELECT json_extract(e.attrs, '$.publication') AS review FROM event e"
    " WHERE e.type = 'review.published' AND e.workspace_id = ? AND review NOT IN"
    f" (SELECT json_extract(d.attrs, '$.review') FROM event d WHERE d.type = '{CONCLUDED}')"
    " GROUP BY review ORDER BY min(e.seq)"
)
_LATEST: Final = (
    f"SELECT attrs FROM event WHERE type = '{CONCLUDED}' AND subject_id = ?"
    " ORDER BY seq DESC LIMIT 1"
)
_IS_OPENED: Final = f"SELECT 1 FROM event WHERE type = '{OPENED}' AND subject_id = ?"
_ENTRY_OF: Final = "SELECT coalesce(goal_id, task_id) FROM task WHERE task_id = ?"
SENTENCE_GIVEN: Final = "goal.sentence_given"
SENTENCE: Final = (
    "SELECT json_extract(e.attrs, '$.sentence') AS said FROM event e"
    f" WHERE e.type IN ('goal.set', 'goal.revised', '{SENTENCE_GIVEN}') AND e.subject_id = ?1"
    " AND said IS NOT NULL ORDER BY e.seq LIMIT 1"
)
"""The person's sentence a goal was first given, at its opening or by a later request."""
_FACTS: Final = (
    "SELECT json_object("
    f"'sentence', ({SENTENCE}),"
    " 'began', (SELECT json(e.attrs) FROM goal g JOIN event e ON e.seq = g.set_seq"
    " WHERE g.goal_id = ?1),"
    " 'began_by', (SELECT e.actor_kind FROM goal g JOIN event e ON e.seq = g.set_seq"
    " WHERE g.goal_id = ?1),"
    " 'ended', (SELECT json(e.attrs) FROM event e WHERE e.type = 'goal.closed'"
    " AND e.subject_id = ?1 ORDER BY e.seq DESC LIMIT 1),"
    " 'asked_by', (SELECT json(k.submitted_by_json) FROM task k WHERE k.task_id = ?1),"
    " 'entered', (SELECT json_object('host', CASE e.actor_kind WHEN 'agent' THEN e.actor_id END,"
    " 'model', t.model) FROM trial t JOIN event e ON e.seq = t.registered_seq"
    " WHERE t.trial_id = ?1),"
    f" 'opened_us', (SELECT min(occurred_us) FROM event WHERE type = '{OPENED}'"
    " AND subject_id = ?1),"
    " 'steps', (SELECT json_group_object(json_extract(e.attrs, '$.step'), e.subject_id)"
    " FROM goal g JOIN event e ON e.seq = g.set_seq WHERE g.workspace_id = ?2"
    " AND json_extract(e.attrs, '$.step') LIKE ?3 || '-%'),"
    " 'tries', (SELECT json_group_object(t.trial_id, json_object("
    "'file', json_extract(r.params, '$.file'), 'parent', json_extract(t.context, '$.parent'),"
    " 'parent_file', (SELECT json_extract(q.params, '$.file') FROM trial p"
    " JOIN recipe q ON q.recipe_key = p.recipe_key"
    " WHERE p.trial_id = json_extract(t.context, '$.parent')),"
    " 'change', json_extract(o.attrs, '$.change'),"
    " 'considered', json(json_extract(o.attrs, '$.considered'))))"
    " FROM json_each(?4) one JOIN trial t ON t.trial_id = one.value"
    " JOIN recipe r ON r.recipe_key = t.recipe_key"
    " JOIN hypothesis h ON h.hypothesis_id = t.hypothesis_id"
    " JOIN event o ON o.seq = ifnull((SELECT a.stated_seq FROM hypothesis a JOIN event e"
    " ON e.seq = a.stated_seq WHERE a.goal_id = ?1"
    " AND json_extract(e.attrs, '$.trial_id') = t.trial_id), h.stated_seq)))"
)


class TryFacts(NamedTuple):
    """What a work said of a try as it asked it, and the files the try came from."""

    file: str
    parent: str | None
    parent_file: str | None
    change: str | None
    """What was changed from the parent, in one sentence."""
    considered: list[dict[str, str]] | None
    """What was weighed and not run; None where nobody said."""


class WorkFacts(NamedTuple):
    """What the log holds of a work beside its row. None is what nobody recorded."""

    sentence: str | None
    """The person's own, as they typed it."""
    began_by: str | None
    """Whose opening a goal's was: `person` or `agent`."""
    host: str | None
    """The program whose agent did it."""
    model: str | None
    """The model its session reported."""
    step: str | None
    """The open next step it took up."""
    opened_us: int | None
    """When it was first opened in the Workbench."""
    steps: Mapping[str, str]
    """Each of its next steps that a later goal took up, with that goal."""
    tries: Mapping[str, TryFacts]


def conclude(
    log: HostLog, workspace: str, task: str, *, review: str, verdict: Mapping[str, Any]
) -> None:
    """Record the word a day's update came to with its values, as `verdict` holds them (`word`,
    `slots`, `tone`), unless its latest is this one."""
    said = {name: verdict[name] for name in ("word", "slots", "tone")} | {"review": review}
    with log.unit() as con:
        latest = con.execute(_LATEST, (task,)).fetchone()
        if latest is None or json.loads(latest[0]) != said:
            _record(log, con, workspace, CONCLUDED, ("task", task), said)


def unconcluded(log: HostLog, workspace: str) -> tuple[str, ...]:
    """The published reviews of the workspace's days whose word is not recorded, by their hash,
    the first published first."""
    return tuple(row[0] for row in log.read(_UNCONCLUDED, (workspace,)))


def unsent(log: HostLog, workspace: str) -> dict[str, str]:
    """The works whose end says they are to be sent on (`tell`, the language to tell them in) and
    of which nothing says that they were, the first ended first."""
    return {row[0]: row[1] for row in log.read(_UNSENT, (workspace,))}


def sent_on(log: HostLog, workspace: str, work: str, came: str) -> None:
    """Record what came of sending a finished work, so that it is not sent again."""
    with log.unit() as con:
        _record(log, con, workspace, SENT_ON, ("goal", work), {"came": came})


def open_work(log: HostLog, workspace: str, work: str) -> bool:
    """Record that the entry `work` is, or that a day's Task belongs to, was opened in the
    Workbench, once for ever; whether it stands. It is never waited for: while another writer
    holds the log nothing is written, and the next opening tries again."""
    with log.unit_if_free() as con:
        if con is None:
            return False
        own = con.execute(_ENTRY_OF, (work,)).fetchone()
        entry = work if own is None else str(own[0])
        if con.execute(_IS_OPENED, (entry,)).fetchone() is None:
            _record(log, con, workspace, OPENED, ("entry", entry), {})
        return True


def work_facts(
    log: HostLog, workspace: str, work: str, *, steps: str, tries: Sequence[str]
) -> WorkFacts:
    """What the log holds of the entry `work` and of its `tries`; the names of its next steps
    begin with `steps`."""
    ((found,),) = log.read(_FACTS, (work, workspace, steps, json.dumps(list(tries))))
    held = json.loads(found)
    began, ended = held["began"] or {}, held["ended"] or {}
    entered, app = held["entered"] or {}, (held["asked_by"] or {}).get("vendor")
    asked = None if app == HOST_ITSELF else app
    return WorkFacts(
        sentence=held["sentence"],
        began_by=held["began_by"],
        host=began.get("host") or ended.get("host") or entered.get("host") or asked,
        model=ended.get("model") or entered.get("model"),
        step=began.get("step"),
        opened_us=held["opened_us"],
        steps=held["steps"] or {},
        tries={trial: TryFacts(**one) for trial, one in (held["tries"] or {}).items()},
    )


def _record(
    log: HostLog,
    con: Any,
    workspace: str,
    kind: str,
    subject: tuple[str, str],
    said: dict[str, Any],
) -> None:
    define_in(log, con, "event_type", kind, *_DEFINITIONS[kind], workspace=workspace)
    log.record(kind, subject, said, workspace=workspace)


__all__ = [
    "CONCLUDED",
    "OPENED",
    "SENTENCE",
    "SENT_ON",
    "TryFacts",
    "WorkFacts",
    "conclude",
    "open_work",
    "sent_on",
    "unconcluded",
    "unsent",
    "work_facts",
]
