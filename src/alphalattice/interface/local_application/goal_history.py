"""What a goal's revision tells the research history beside itself, in the same unit of the log."""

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
from alphalattice.foundation.data_layer.history_work_facts import SENTENCE, SENTENCE_GIVEN
from alphalattice.foundation.data_layer.log import HostLog, define_in, uuid7
from alphalattice.interface.local_application.goals import (
    Goal,
    GoalDirection,
    GoalEnding,
    GoalStatement,
    GoalSubmission,
)
from alphalattice.interface.local_application.record_report import spoken

_SENTENCE_FORM: Final = (
    "A person's own sentence was given for a goal that had none.",
    {"work": False, "subject": "goal", "required": ["sentence"], "text": "none", "durable": False},
)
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
type Held = tuple[HostLog, str]
"""A log and the workspace that is recorded on it."""
_ENDED: Final = "SELECT 1 FROM event WHERE type = 'goal.closed' AND subject_id = ?"
_NAMED: Final = "SELECT goal_id FROM goal WHERE workspace_id = ? AND substr(goal_id, -8) = ?"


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
    """Left out where it holds a credential: such a sentence is never written."""
    host: str | None = None
    step: str | None = None
    asks: tuple[str, ...] = ()
    handed: tuple[str, ...] | None = None

    def given(self) -> dict[str, Any]:
        """What the opening says, a thing nobody gave left out."""
        sentence = self.sentence
        if sentence is not None and admit.text_secret(sentence):
            sentence = None
        said: dict[str, Any] = {"sentence": sentence, "host": self.host, "step": self.step}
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


@dataclass(frozen=True, slots=True)
class RelayedNote:
    """The session that passed on the exact words of a person."""

    agent: str


def opening(goal: Goal, beside: Opening | None) -> dict[str, Any]:
    """What the first revision's event says beside the revision. The work it follows stands on this
    event alone: a later one would read as a work opened later."""
    parent = goal.declaration.parent_goal_id
    known = {} if beside is None else beside.given()
    return known if parent is None else {**known, "parent": str(parent)}


def saved(
    prior: Goal, goal: Goal, caller: str, beside: Ending | RelayedNote | None = None
) -> str | None:
    """Tell what a revision after the first adds: a statement, or the goal's end."""
    if len(goal.statements) > len(prior.statements):
        relay = beside if isinstance(beside, RelayedNote) else None
        return noted(str(goal.goal_id), goal.statements[-1], caller, relay)
    if goal.state != "OPEN":
        closed(goal, beside if isinstance(beside, Ending) else Ending())
    return None


def asked(goal: Goal, sentence: str, caller: str) -> None:
    """Record the person's own sentence for a goal that has none: the first one given stands. One
    that holds a credential is never written."""
    held, goal_id = history.opened_log(), str(goal.goal_id)
    if held is None or admit.text_secret(sentence):
        return
    log, workspace = held
    with log.unit() as con:
        if con.execute(SENTENCE, (goal_id,)).fetchone() is None:
            define_in(log, con, "event_type", SENTENCE_GIVEN, *_SENTENCE_FORM, workspace=workspace)
            said = {"sentence": sentence}
            history.record(SENTENCE_GIVEN, ("goal", goal_id), said, actor=actor_of(caller))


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
            held[0], found, workspace=held[1], goal=str(goal.goal_id), actor=actor_of(caller)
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


def _teach(goal: Goal, held: Held, *, moved: bool) -> None:
    """Record what the goal taught as its review, each lesson with the events that entered the
    tries it rests on. Without its words where the ledger may not keep them."""
    came = goal.submission
    if came is None or came.taught is None:
        return
    (log, workspace), goal_id = held, str(goal.goal_id)
    named = sorted({one for lesson in came.taught.lessons for one in lesson.tries})
    rows = log.read(_TRIES, (workspace, goal_id, json.dumps(named)))
    entered = {row[0]: row[1] for row in rows}
    text, about = _note(goal, came, entered)
    verdict = _VERDICTS[came.outcome]
    try:
        if moved:  # its workspace is not open yet, whose first read renders what it taught
            who = ("agent", goal.submitted_by)
            given = (log, "goal", goal_id, verdict, text)
            experiences.record_note(*given, workspace=workspace, actor=who, named=about)
        else:
            history.record_review("goal", goal_id, verdict, text, goal.submitted_by, None, about)
    except DataError as error:
        if error.failure.code != _SECRET:
            raise  # else the goal's own record alone has the words


def closed(goal: Goal, ending: Ending, *, moved: Held | None = None) -> None:
    """Record a goal's end, its lessons and what it says of the person's directions, once and in
    one unit. Where the person named a receiver, it says there that its work is sent on; one an
    earlier release left without it, `moved` with its workspace's record, does not."""
    held = moved or history.opened_log()
    if held is None:
        return
    log, workspace = held
    said = {"host": ending.host, "model": ending.model}
    if moved is None and remote_spans() is not None:
        said["tell"] = spoken()
    known = {name: value for name, value in said.items() if value is not None}
    with log.unit() as con:
        if not _close(goal, known, held):
            return
        _teach(goal, held, moved=moved is not None)
        directions.answered(
            log,
            con,
            ((key, one.followed, one.why) for key, one in ending.directions.items()),
            workspace=workspace,
            goal=str(goal.goal_id),
            actor=actor_of(goal.submitted_by),
        )


def _close(goal: Goal, known: Mapping[str, Any], held: Held) -> bool:
    """Say the end, unless the log has it: whether it was said now."""
    (log, workspace), goal_id = held, str(goal.goal_id)
    came, done = goal.submission, goal.completion
    if log.read(_ENDED, (goal_id,)):
        return False
    said = {"state": _ENDS[goal.state], **known}
    said |= {} if came is None else {"outcome": came.outcome}
    ended = goal.recorded_at if done is None else done.checked_at
    end = partial(
        log.record,
        "goal.closed",
        ("goal", goal_id),
        said,
        workspace=workspace,
        actor=actor_of(goal.submitted_by),
        occurred_us=round(ended.timestamp() * 1e6),
    )
    try:
        end(text=goal.change_reason if came is None else came.summary)
    except DataError as error:
        if error.failure.code != _SECRET:
            raise
        end()  # the ledger never keeps a credential: the goal's own record has the words
    return True


def ending_in(characters: str) -> tuple[str, ...]:
    """The workspace's goals whose id ends in these characters."""
    held = history.opened_log()
    if held is None:
        return ()
    return tuple(row[0] for row in held[0].read(_NAMED, (held[1], characters)))


def actor_of(caller: str) -> tuple[str, str]:
    """Who a caller is, as an event names its actor."""
    return ("person" if caller == "HUMAN" else "agent", caller)


def noted(
    goal_id: str, statement: GoalStatement, caller: str, relay: RelayedNote | None = None
) -> str | None:
    """A conclusion as the history's conclusion; a response to one as feedback. Whoever sent the
    statement said it, under the name it gives."""
    subject, actor = ("goal", goal_id), (actor_of(caller)[0], statement.attribution)
    if statement.kind == "HYPOTHESIS":
        return str(
            history.record_hypothesis(goal_id, statement.statement_id, statement.text, actor)
        )
    elif statement.kind == "CONCLUSION":
        history.record("conclusion.drawn", subject, text=statement.text, actor=actor)
    elif statement.kind == "PM_RESPONSE" and statement.disposition in _ADOPTED:
        adopted = {"adopted": _ADOPTED[statement.disposition]}
        if relay:
            adopted["relayed"] = True
            actor = ("agent", relay.agent)
        history.record("feedback.given", subject, adopted, text=statement.text, actor=actor)
    return None
