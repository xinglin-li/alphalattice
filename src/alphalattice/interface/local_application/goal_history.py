"""A goal's research-history events, recorded beside each revision the goal store publishes."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from functools import partial
from types import MappingProxyType
from typing import Any, Final

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.log import uuid7
from alphalattice.interface.local_application.goals import Goal, GoalStatement, is_first_use

_ADOPTED = {"SUPPORTS": True, "DOES_NOT_SUPPORT": False, "REJECTED": False}
"""A person's response to a conclusion, as feedback: adopted when it supports it."""
_ENDS: Final = {"COMPLETE": "done", "ABANDONED": "dropped"}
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
"""The answer a goal's end owes: what was considered and not run."""
_ASKED: Final = (
    "SELECT json_extract(e.attrs, '$.asks') FROM goal g JOIN event e ON e.seq = g.set_seq"
    " WHERE g.goal_id = ?"
)


@dataclass(frozen=True, slots=True)
class Opening:
    """What is known of a goal only as it opens. The goal's own record holds none of it: that
    record is handed to other agents and printed, and this stays on the computer.

    `sentence` is the person's own, `host` the program whose agent opened it, `step` the open next
    step it takes up (the end of the earlier work's id and the step's letter), and `asks` the
    answers its end owes."""

    sentence: str | None = None
    host: str | None = None
    step: str | None = None
    asks: tuple[str, ...] = ()

    def given(self) -> dict[str, Any]:
        """What the opening says, a thing nobody gave left out."""
        said: dict[str, Any] = {"sentence": self.sentence, "host": self.host, "step": self.step}
        said["asks"] = list(self.asks) or None
        return {name: value for name, value in said.items() if value is not None}


@dataclass(frozen=True, slots=True)
class Ending:
    """Who ended a goal: the program, and the model its session reported, None for none."""

    host: str | None = None
    model: str | None = None

    def given(self) -> dict[str, Any]:
        """What is known of it, the rest left out."""
        said = {"host": self.host, "model": self.model}
        return {name: value for name, value in said.items() if value is not None}


def saved(
    prior: Goal | None, goal: Goal, caller: str, beside: Opening | Ending | None = None
) -> str | None:
    """A new goal's title, with its objective as its text, and again when a revision words it
    otherwise; a statement a revision adds; its end."""
    known = {} if beside is None else beside.given()
    if prior is None:
        opened(goal, caller, known)
    elif len(goal.statements) > len(prior.statements):
        return noted(str(goal.goal_id), goal.statements[-1])
    elif goal.state != "OPEN":
        closed(goal, known)
    elif _said(goal) != _said(prior):
        _set(goal)
    return None


def opened(goal: Goal, caller: str, known: Mapping[str, Any] = MappingProxyType({})) -> None:
    """A goal id is its declaration's and opener's digest, so a goal the history already holds
    (another workspace's same declaration, or a workspace made again) is not recorded twice."""
    goal_id, (said, text) = str(goal.goal_id), _said(goal)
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
        if error.failure.code != _SECRET or "sentence" not in known:
            raise
        kept = {name: value for name, value in known.items() if name != "sentence"}
        begin({**said, **kept})  # a sentence that holds a credential is never written


def owed(goal: Goal) -> tuple[str, ...]:
    """The answers this goal's end owes, as its own opening said; none for one opened before a
    release asked, or that the history does not hold."""
    held = history.opened_log()
    if held is None:
        return ()
    found = held[0].read(_ASKED, (str(goal.goal_id),))
    return tuple(json.loads(found[0][0])) if found and found[0][0] else ()


def closed(goal: Goal, known: Mapping[str, Any] = MappingProxyType({})) -> None:
    """A goal's end at its own moment, once: how it ended, with the one sentence it came to as the
    text, its submission's summary or why it was dropped; and what is known of who ended it."""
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
        end(text=goal.change_reason if came is None else came.summary)
    except DataError as error:
        if error.failure.code != _SECRET:
            raise
        end()  # the ledger never keeps a credential: the goal's own record alone has the words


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


def noted(goal_id: str, statement: GoalStatement) -> str | None:
    """A conclusion as the history's conclusion; the person's response to one as feedback."""
    subject = ("goal", goal_id)
    if statement.kind == "HYPOTHESIS":
        return str(
            history.record_hypothesis(
                goal_id, statement.statement_id, statement.text, statement.attribution
            )
        )
    elif statement.kind == "CONCLUSION":
        actor = ("agent", statement.attribution)
        history.record("conclusion.drawn", subject, text=statement.text, actor=actor)
    elif statement.kind == "PM_RESPONSE" and statement.disposition in _ADOPTED:
        adopted = {"adopted": _ADOPTED[statement.disposition]}
        actor = ("person", statement.attribution)
        history.record("feedback.given", subject, adopted, text=statement.text, actor=actor)
    return None
