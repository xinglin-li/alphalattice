"""A goal's research-history events, recorded beside each revision the goal store publishes."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from types import MappingProxyType
from typing import Any, Final

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import admit, directions, experiences, history, lessons
from alphalattice.foundation.data_layer.directions import Direction
from alphalattice.foundation.data_layer.history_file_tries import nothing_weighed
from alphalattice.foundation.data_layer.history_runtime import remote_spans
from alphalattice.foundation.data_layer.history_work_facts import SENTENCE
from alphalattice.foundation.data_layer.log import uuid7
from alphalattice.interface.local_application.goals import (
    Goal,
    GoalDirection,
    GoalEnding,
    GoalStatement,
    GoalSubmission,
    is_first_use,
)
from alphalattice.interface.local_application.record_report import spoken

_ADOPTED = {"SUPPORTS": True, "DOES_NOT_SUPPORT": False, "REJECTED": False}
"""A person's response to a conclusion, as feedback: adopted when it supports it."""
_ENDS: Final = {"COMPLETE": "done", "ABANDONED": "dropped"}
TRY_UNKNOWN: Final = "goal.taught_try_unknown"
TRY_UNNAMED: Final = "goal.taught_try_required"
UNSAID: Final = "goal.taught_without_words"
DIRECTION_UNKNOWN: Final = "goal.direction_unknown"
DIRECTION_UNANSWERED: Final = "goal.direction_unanswered"
DIRECTION_TWICE: Final = "goal.direction_answered_twice"
DIRECTION_SECRET: Final = "goal.direction_reason_credential"
_SECRET: Final = "data_layer.event_secret"
_ENDED: Final = "SELECT 1 FROM event WHERE type = 'goal.closed' AND subject_id = ?"
_UNENDED: Final = (
    "SELECT g.goal_id FROM goal g WHERE g.workspace_id = ? AND NOT EXISTS"
    f" ({_ENDED.replace('?', 'g.goal_id')}) ORDER BY g.set_seq"
)
_NAMED: Final = "SELECT goal_id FROM goal WHERE workspace_id = ? AND substr(goal_id, -8) = ?"
_SET: Final = (
    "SELECT e.attrs, x.text FROM event e LEFT JOIN event_text x ON x.seq = e.seq"
    " WHERE e.type = 'goal.set' AND e.subject_id = ? ORDER BY e.seq DESC LIMIT 1"
)


def prepare_note(document: dict[str, Any] | None) -> dict[str, Any]:
    """Keep the supplied statement name, or issue one when none was given."""
    value = dict(document or {})
    if value.get("kind") == "HYPOTHESIS":
        if not history.recording():
            raise ValueError("experience.history_unavailable")
        if "statement_id" not in value:
            value["statement_id"] = "s" + uuid7().replace("-", "")
    return value


def replay_note(
    document: dict[str, Any] | None, prior: Goal, store: Any, caller: str, reason: str | None
) -> tuple[Goal, dict[str, Any] | None]:
    """Recover the prior revision and issued statement name after a lost note reply."""
    if not document or document.get("kind") != "HYPOTHESIS":
        return prior, document
    head = store.head(prior.goal_id)
    if head is None or head.parent_hash is None or head.submitted_by != caller:
        return prior, document
    if head.change_reason != reason:
        return prior, document
    if head.goal_hash == prior.goal_hash:
        before = store.load(head.parent_hash)
    elif head.parent_hash == prior.goal_hash:
        before = prior
    else:
        return prior, document
    if (
        len(head.statements) != len(before.statements) + 1
        or head.statements[:-1] != before.statements
    ):
        return prior, document
    last = head.statements[-1]
    candidate = dict(document)
    candidate.setdefault("statement_id", last.statement_id)
    if GoalStatement.model_validate(candidate) == last:
        return before, candidate
    return prior, document


CONSIDERED: Final = "considered"
"""An answer a goal's end owes: what was considered and not run."""
TAUGHT: Final = "taught"
"""An answer a goal's end owes: what it taught the next one."""
_VERDICTS: Final = {
    "ACHIEVED": "success",
    "PARTLY_ACHIEVED": "inconclusive",
    "NOT_ACHIEVED": "failure",
}
"""A goal's outcome as the verdict of the review its end records."""
_REVIEWED: Final = (
    "SELECT seq FROM event WHERE type = 'review.completed' AND subject_kind = 'goal'"
    " AND subject_id = ? ORDER BY seq DESC LIMIT 1"
)
_TRIES: Final = (
    "SELECT t.trial_id, e.event_id, s.goal_id FROM trial_scope s JOIN trial t USING (trial_id)"
    " JOIN event e ON e.seq = t.registered_seq WHERE s.workspace_id = ?1"
    " AND (s.goal_id = ?2 OR t.trial_id IN (SELECT value FROM json_each(?3)))"
    " ORDER BY t.registered_seq"
)
"""The tries of a goal and those named, each with the event that entered it, in their order."""
_ASKED: Final = (
    "SELECT json_extract(e.attrs, '$.asks') FROM goal g JOIN event e ON e.seq = g.set_seq"
    " WHERE g.goal_id = ?"
)

_HANDED: Final = _ASKED.replace("$.asks", "$.handed")


@dataclass(frozen=True, slots=True)
class Opening:
    """What is known of a goal only as it opens. The goal's own record holds none of it: that
    record is handed to other agents and printed, and this stays on the computer.

    `sentence` is the person's own, `host` the program whose agent opened it, `step` the open next
    step it takes up (the end of the earlier work's id and the step's letter), `asks` the answers
    its end owes, and `handed` the earlier works it was handed, by their ids, where any were looked
    for."""

    sentence: str | None = None
    host: str | None = None
    step: str | None = None
    asks: tuple[str, ...] = ()
    handed: tuple[str, ...] | None = None

    def given(self) -> dict[str, Any]:
        """What the opening says, a thing nobody gave left out."""
        said: dict[str, Any] = {"sentence": self.sentence, "host": self.host, "step": self.step}
        said["asks"] = list(self.asks) or None
        said["handed"] = None if self.handed is None else list(self.handed)
        return {name: value for name, value in said.items() if value is not None}


@dataclass(frozen=True, slots=True)
class Ending:
    """What is known of a goal only as it ends: the program that ended it and the model its session
    reported, None for none, and what its conclusion says of the person's directions."""

    host: str | None = None
    model: str | None = None
    directions: Mapping[str, GoalDirection] = MappingProxyType({})


def saved(
    prior: Goal | None, goal: Goal, caller: str, beside: Opening | Ending | None = None
) -> str | None:
    """A new goal's title, with its objective as its text, and again when a revision words it
    otherwise; a statement a revision adds; its end."""
    if prior is None:
        known = beside.given() if isinstance(beside, Opening) else {}
        opened(goal, caller, known)
    elif len(goal.statements) > len(prior.statements):
        return noted(str(goal.goal_id), goal.statements[-1], caller)
    elif goal.state != "OPEN":
        closed(goal)
    elif _said(goal) != _said(prior):
        _set(goal)
    return None


def opened(
    goal: Goal,
    caller: str,
    known: Mapping[str, Any] = MappingProxyType({}),
    *,
    recovering: bool = False,
) -> None:
    """A goal id is its declaration's and opener's digest, so a goal the history already holds
    (another workspace's same declaration, or a workspace made again) is not recorded twice. The
    work it follows stands on this event alone: a later one would read as a work opened later."""
    goal_id, (said, text) = str(goal.goal_id), _said(goal)
    if goal.declaration.parent_goal_id is not None:
        known = {**known, "parent": str(goal.declaration.parent_goal_id)}
    begin = partial(
        history.record_new,
        "SELECT 1 FROM goal WHERE goal_id = ?",
        (goal_id,),
        "goal.set",
        ("goal", goal_id),
        text=text,
        actor=_actor(caller),
    )
    try:
        begin({**said, **known})
    except DataError as error:
        if error.failure.code != _SECRET:
            raise
        if recovering:
            begin({**said, "title": "Goal details withheld"}, text=None)
            return
        if "sentence" not in known:
            raise
        kept = {name: value for name, value in known.items() if name != "sentence"}
        begin({**said, **kept})  # a sentence that holds a credential is never written


def asked(goal: Goal, sentence: str, caller: str) -> None:
    """Record the person's own sentence for a goal that has none: the first one given stands. One
    that holds a credential is never written."""
    goal_id, (said, text) = str(goal.goal_id), _said(goal)
    known = {**said, "sentence": sentence}
    more: Any = {"text": text, "actor": _actor(caller)}
    try:
        history.record_new(SENTENCE, (goal_id,), "goal.set", ("goal", goal_id), known, **more)
    except DataError as error:
        if error.failure.code != _SECRET:
            raise


def sentence(goal: Goal) -> str | None:
    """The person's own sentence this goal was first given; None where nobody gave one."""
    held = history.opened_log()
    found = [] if held is None else held[0].read(SENTENCE, (str(goal.goal_id),))
    return str(found[0][0]) if found else None


def owed(goal: Goal) -> tuple[str, ...]:
    """The answers this goal's end owes, as its own opening said; none for one opened before a
    release asked, or that the history does not hold."""
    held = history.opened_log()
    if held is None:
        return ()
    found = held[0].read(_ASKED, (str(goal.goal_id),))
    return tuple(json.loads(found[0][0])) if found and found[0][0] else ()


def tries(goal: Goal) -> list[str]:
    """The whole ids of the tries the history holds of this goal's own, the oldest first."""
    held = history.opened_log()
    rows = [] if held is None else held[0].read(_TRIES, (held[1], str(goal.goal_id), "[]"))
    return [str(row[0]) for row in rows]


def closure(goal: Goal) -> str:
    """The message a sealed goal ends on: where files were judged for it, that none of them and not
    its end say what was weighed and not run."""
    held, came = history.opened_log(), goal.submission
    silent = came is not None and came.considered is None and held is not None
    unsaid = silent and nothing_weighed(held[0], str(goal.goal_id))
    return "goal.closure.nothing_weighed" if unsaid else "goal.closure.complete"


def handed(goal: Goal) -> tuple[str, ...] | None:
    """The earlier works this goal's own opening was handed; None where none were looked for."""
    held = history.opened_log()
    found = [] if held is None else held[0].read(_HANDED, (str(goal.goal_id),))
    return tuple(json.loads(found[0][0])) if found and found[0][0] else None


def direct(goal: Goal, found: Sequence[Direction], caller: str) -> None:
    """Record that this goal's work was handed these directions of the person's."""
    held = history.opened_log()
    if held is not None and found:
        directions.hand(
            held[0], found, workspace=held[1], goal=str(goal.goal_id), actor=_actor(caller)
        )


def _directions(goal: Goal) -> tuple[Direction, ...]:
    held = history.opened_log()
    return () if held is None else directions.handed(*held, str(goal.goal_id))


def directed(goal: Goal) -> tuple[Direction, ...]:
    """The person's directions this goal's work was handed that still stand, the newest first."""
    return tuple(one for one in _directions(goal) if one.taken_back_us is None)


def answered(
    goal: Goal, submission: GoalEnding
) -> tuple[dict[str, GoalDirection], list[tuple[str, dict[str, Any]]]]:
    """What a submission says of each direction this goal's work was handed, by the direction's
    whole id; and what keeps it from being recorded, by the code that says it: an end of an id
    that names two of the workspace's, one the goal was not handed, one answered twice, a reason
    the log refuses as a credential, and one that stands and is not answered."""
    handed, held = _directions(goal), history.opened_log()
    given = {one.id for one in handed}
    known = () if held is None else directions.every(*held)
    of: dict[str, GoalDirection] = {}
    open_ends: list[tuple[str, dict[str, Any]]] = []
    for one in submission.directions or ():
        named = directions.fitting(known, one.direction)
        if len(named) > 1:
            either = {"direction": one.direction, "ids": [each.id for each in named]}
            open_ends.append((directions.AMBIGUOUS, either))
        elif not named or named[0].id not in given:
            open_ends.append((DIRECTION_UNKNOWN, {"direction": one.direction}))
        elif named[0].id in of:
            open_ends.append((DIRECTION_TWICE, {"direction": named[0].short}))
        else:
            of[named[0].id] = one
            if one.why is not None and admit.text_secret(one.why):
                open_ends.append((DIRECTION_SECRET, {"direction": named[0].short}))
    return of, open_ends + [
        (DIRECTION_UNANSWERED, {"direction": one.short, "said": one.said})
        for one in handed
        if one.taken_back_us is None and one.id not in of
    ]


def without_secrets(submission: GoalEnding) -> GoalEnding:
    """The submission as it may be printed back: a reason the log refuses as a credential is left
    out, and its answer waits for one in other words."""
    said = submission.directions
    if not any(one.why is not None and admit.text_secret(one.why) for one in said or ()):
        return submission
    kept = tuple(
        one.model_copy(update={"why": None})
        if one.why is not None and admit.text_secret(one.why)
        else one
        for one in said or ()
    )
    shown: GoalEnding = submission.model_copy(update={"directions": kept})
    return shown


def unfounded(goal: Goal, submission: GoalSubmission) -> list[tuple[str, dict[str, Any]]]:
    """What keeps a submission's lessons from being recorded, by the code that says it: one that
    names a try this workspace never entered, or no try where the goal has some; and a part of
    its review with no words."""
    held = history.opened_log()
    if held is None or submission.taught is None:
        return []
    named = {one for lesson in submission.taught.lessons for one in lesson.tries}
    rows = held[0].read(_TRIES, (held[1], str(goal.goal_id), json.dumps(sorted(named))))
    entered = {row[0]: row[1] for row in rows}
    own = any(row[2] == str(goal.goal_id) for row in rows)
    found: list[tuple[str, dict[str, Any]]] = []
    try:
        _note(goal, submission, entered)
    except experiences.NoteIncomplete as error:
        found.append((UNSAID, {"part": error.key}))
    for lesson in submission.taught.lessons:
        if unknown := sorted(set(lesson.tries) - entered.keys()):
            found.append((TRY_UNKNOWN, {"lesson": lesson.lesson, "tries": unknown}))
        elif own and not lesson.tries:
            found.append((TRY_UNNAMED, {"lesson": lesson.lesson}))
    return found


def lessons_of(goal: Goal) -> list[dict[str, Any]]:
    """The lessons this goal's own end recorded, each with the earlier ones about the same for its
    author to say which word fits; none where the ledger has none."""
    held = history.opened_log()
    noted = [] if held is None else held[0].read(_REVIEWED, (str(goal.goal_id),))
    if held is None or not noted:
        return []
    own = lessons.of_note(held[0], int(noted[0][0]))
    found: list[dict[str, Any]] = lessons.earlier(held[0], own)
    return found


def _note(
    goal: Goal, came: GoalSubmission, entered: Mapping[str, str]
) -> tuple[str, list[tuple[tuple[str, str], ...]]]:
    """The review a goal's end records, as its text and what each lesson is about; refused by the
    part that has no words."""
    said = []
    for one in () if came.taught is None else came.taught.lessons:
        facts = [entered[t] for t in one.tries if t in entered]
        subjects = [subject.model_dump() for subject in one.about]
        cited = {"facts": facts} if facts else {}
        said.append({"lesson": one.lesson, "about": subjects} | cited)
    declared = goal.declaration
    text = experiences.note_text(
        declared.objective, declared.scope or declared.title, came.summary, said
    )
    return text, experiences.about(said)


def _teach(goal: Goal) -> None:
    """Record what the goal taught as its review, each lesson with the events that entered the
    tries it rests on. Without its words where the ledger may not keep them."""
    came, held = goal.submission, history.opened_log()
    if held is None or came is None or came.taught is None:
        return
    named = sorted({one for lesson in came.taught.lessons for one in lesson.tries})
    rows = held[0].read(_TRIES, (held[1], str(goal.goal_id), json.dumps(named)))
    entered = {row[0]: row[1] for row in rows}
    text, about = _note(goal, came, entered)
    verdict = _VERDICTS[came.outcome]
    try:
        history.record_review(
            "goal", str(goal.goal_id), verdict, text, goal.submitted_by, None, about
        )
    except DataError as error:
        if error.failure.code != _SECRET:
            raise  # else the goal's own record alone has the words


def prepare_end(goal: Goal, ending: Ending, *, prior: Goal | None = None) -> None:
    """Remember the candidate's closing session and direction answers before its head is visible."""
    held = history.opened_log()
    if held is None:
        return
    log, workspace = held
    with log.unit(durable=True) as con:
        opening = prior if prior is not None else goal
        opened(opening, opening.submitted_by, recovering=True)
        directions.prepare_end(
            con, workspace, str(goal.goal_id), goal.goal_hash,
            ((key, one.followed, one.why) for key, one in ending.directions.items()),
            host=ending.host, model=ending.model,
        )  # fmt: skip


def closed(goal: Goal) -> None:
    """Record a goal's end, lessons and private direction answers in the same unit. Where the
    person named a receiver, an end this release prepared says there that its work is sent on."""
    held = history.opened_log()
    if held is None:
        return
    with held[0].unit() as con:
        closing = directions.take_end(con, held[1], str(goal.goal_id), goal.goal_hash)
        if closing is not None and remote_spans() is not None:
            closing["tell"] = spoken()
        if _close(goal, closing or {}) is not None:
            _teach(goal)
            directions.finish_end(
                held[0], con, held[1], str(goal.goal_id), goal.goal_hash, _actor(goal.submitted_by)
            )


def _close(goal: Goal, known: Mapping[str, Any]) -> int | None:
    goal_id, came, done = str(goal.goal_id), goal.submission, goal.completion
    said = {"state": _ENDS[goal.state], **known}
    said |= {} if came is None else {"outcome": came.outcome}
    ended = goal.recorded_at if done is None else done.checked_at
    end = partial(
        history.record_new,
        _ENDED,
        (goal_id,),
        "goal.closed",
        ("goal", goal_id),
        said,
        actor=_actor(goal.submitted_by),
        occurred_us=round(ended.timestamp() * 1e6),
    )
    try:
        seq: int | None = end(text=goal.change_reason if came is None else came.summary)
    except DataError as error:
        if error.failure.code != _SECRET:
            raise
        seq = end()  # the ledger never keeps a credential: the goal's own record has the words
    return seq


def ending_in(characters: str) -> tuple[str, ...]:
    """The workspace's goals whose id ends in these characters."""
    held = history.opened_log()
    if held is None:
        return ()
    return tuple(row[0] for row in held[0].read(_NAMED, (held[1], characters)))


def unended() -> tuple[str, ...]:
    """The workspace's goals whose end the ledger does not hold, in the order they were opened."""
    held = history.opened_log()
    return () if held is None else tuple(row[0] for row in held[0].read(_UNENDED, (held[1],)))


def settle(goal: Goal) -> None:
    """Bring the ledger up to a goal's own record: its present words, and its end when it has one.
    What the ledger already says is not said again."""
    held = history.opened_log()
    if held is None:
        return
    ((attrs, text),) = held[0].read(_SET, (str(goal.goal_id),))
    (said, words), before = _said(goal), json.loads(attrs)
    if text != words or any(before.get(name) != value for name, value in said.items()):
        _set(goal)
    if goal.state != "OPEN":
        closed(goal)


def _said(goal: Goal) -> tuple[dict[str, Any], str]:
    """A goal's words as its event holds them; a first use says that it is one."""
    declared = goal.declaration
    first = {"kind": declared.kind} if is_first_use(declared.kind) else {}
    return {"title": declared.title, **first}, declared.objective


def _set(goal: Goal) -> None:
    said, text = _said(goal)
    subject = ("goal", str(goal.goal_id))
    try:
        history.record("goal.set", subject, said, text=text, actor=_actor(goal.submitted_by))
    except DataError as error:
        if error.failure.code != _SECRET:
            raise  # else the ledger keeps the words it had


def _actor(caller: str) -> tuple[str, str]:
    return ("person" if caller == "HUMAN" else "agent", caller)


def noted(goal_id: str, statement: GoalStatement, caller: str) -> str | None:
    """A conclusion as the history's conclusion; a response to one as feedback. Whoever sent the
    statement said it, under the name it gives."""
    subject, actor = ("goal", goal_id), (_actor(caller)[0], statement.attribution)
    if statement.kind == "HYPOTHESIS":
        return str(
            history.record_hypothesis(goal_id, statement.statement_id, statement.text, actor)
        )
    elif statement.kind == "CONCLUSION":
        history.record("conclusion.drawn", subject, text=statement.text, actor=actor)
    elif statement.kind == "PM_RESPONSE" and statement.disposition in _ADOPTED:
        adopted = {"adopted": _ADOPTED[statement.disposition]}
        history.record("feedback.given", subject, adopted, text=statement.text, actor=actor)
    return None
