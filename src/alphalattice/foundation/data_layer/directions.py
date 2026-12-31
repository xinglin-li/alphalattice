"""What the person said of how research should go, in their own words, before every later research.

A direction steers more than the work it was said in. It is one `direction.kept` event of the
workspace, its subject the direction's own id and its text the words; `direction.taken_back` ends
it, and nothing rewrites it. The same words said again while it stands are that direction once
more, as its newest `direction.kept`: it stands from then. `direction.handed` says that a goal's
work was told of it, and what the goal's conclusion says of one it was handed, that it followed it
or did not and why, is a `direction.answered`.

A direction grants no permission, moves no limit and changes no verdict: nothing that judges reads
one. The words stand in this log alone, which leaves the computer with a backup.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from contextlib import closing
from typing import TYPE_CHECKING, Any, Final, NamedTuple

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer.log import HostLog, define_in, uuid7

if TYPE_CHECKING:
    import sqlite3

KEPT: Final = "direction.kept"
TAKEN_BACK: Final = "direction.taken_back"
HANDED: Final = "direction.handed"
ANSWERED: Final = "direction.answered"
_DEFINITIONS: Final = {
    KEPT: (
        "The person said how research should go from then on; its text is their words.",
        {"required": [], "text": "required"},
    ),
    TAKEN_BACK: (
        "The person took a direction back; its text is the words they did it with.",
        {"required": [], "text": "required"},
    ),
    HANDED: ("A goal's work was handed a direction before its first try.", {"required": ["goal"]}),
    ANSWERED: (
        "A research's conclusion said whether it followed a direction; its text says why not.",
        {"required": ["goal", "followed"], "text": "optional"},
    ),
}
UNKNOWN: Final = "experience.direction_unknown"
AMBIGUOUS: Final = "experience.direction_ambiguous"
_SHORT: Final = 8
_LATEST: Final = (
    " NOT EXISTS (SELECT 1 FROM event n WHERE n.type = 'direction.kept'"
    " AND n.subject_id = k.subject_id AND n.seq > k.seq)"
)
_ALL: Final = (
    "SELECT k.subject_id, x.text, k.occurred_us, json_extract(k.attrs, '$.goal'),"
    " (SELECT min(b.occurred_us) FROM event b WHERE b.type = 'direction.taken_back'"
    " AND b.subject_id = k.subject_id) FROM event k JOIN event_text x ON x.seq = k.seq"
    " WHERE k.type = 'direction.kept' AND +k.workspace_id = ? AND"
    f"{_LATEST} ORDER BY k.seq DESC"
)
"""Every direction of a workspace whose words are still held, as last said, the newest first."""
_HANDED: Final = (
    "SELECT subject_id FROM event WHERE type = 'direction.handed'"
    " AND json_extract(attrs, '$.goal') = ?"
)
_TIMES_HANDED: Final = (
    "SELECT subject_id, count(DISTINCT json_extract(attrs, '$.goal')) FROM event"
    " WHERE type = 'direction.handed' GROUP BY subject_id"
)
_OF_A_GOAL: Final = (
    "SELECT a.subject_id, w.text, json_extract(a.attrs, '$.followed'), y.text FROM event a"
    " JOIN event k ON k.type = 'direction.kept' AND k.subject_id = a.subject_id"
    " JOIN event_text w ON w.seq = k.seq LEFT JOIN event_text y ON y.seq = a.seq"
    " WHERE a.type = 'direction.answered' AND json_extract(a.attrs, '$.goal') = ?"
    f" AND{_LATEST} ORDER BY k.seq DESC"
)


class Direction(NamedTuple):
    """One thing the person said of how research should go."""

    id: str
    said: str
    """Their words, as they said them."""
    said_us: int
    goal: str | None
    """The goal it was said in; None outside one."""
    taken_back_us: int | None = None
    end_is_shared: bool = False
    """Whether another direction of the workspace has an id with the same end."""

    @property
    def short(self) -> str:
        """The end of its id, by which it is named; the whole id where that names another too."""
        return self.id if self.end_is_shared else self.id[-_SHORT:]


class Answer(NamedTuple):
    """What a research's conclusion says of a direction."""

    id: str
    said: str
    followed: bool
    why: str | None


def every(log: HostLog, workspace: str) -> tuple[Direction, ...]:
    """Every direction of the workspace, those taken back included, the newest first."""
    rows = log.read(_ALL, (workspace,))
    ends = Counter(row[0][-_SHORT:] for row in rows)
    return tuple(Direction(*row, ends[row[0][-_SHORT:]] > 1) for row in rows)


def standing(log: HostLog, workspace: str) -> tuple[Direction, ...]:
    """The directions that stand, the newest first."""
    return tuple(one for one in every(log, workspace) if one.taken_back_us is None)


def fitting(held: Iterable[Direction], direction: str) -> tuple[Direction, ...]:
    """Those of `held` with this id, or whose id ends in it: one where it names a direction."""
    return tuple(one for one in held if direction in (one.id, one.id[-_SHORT:]))


def keep(
    log: HostLog, said: str, *, workspace: str, goal: str | None, actor: tuple[str, str]
) -> Direction:
    """Keep the person's words as they said them. The same words as a direction that stands are that
    direction said again: it is the newest from then on, with this day and goal."""
    with log.unit() as con:
        again = (one for one in standing(log, workspace) if one.said.strip() == said.strip())
        before = next(again, None)
        made = uuid7() if before is None else before.id
        attrs = {} if goal is None else {"goal": goal}
        _record(log, con, KEPT, made, attrs, said, workspace=workspace, actor=actor)
        (kept,) = fitting(standing(log, workspace), made)
    return kept


def take_back(
    log: HostLog,
    direction: str,
    said: str,
    *,
    workspace: str,
    goal: str | None,
    actor: tuple[str, str],
) -> Direction:
    """End a direction by the person's words; one already taken back stays as it is. Refused where
    the workspace holds none of that id, or several whose ids end so."""
    with log.unit() as con:
        found = fitting(every(log, workspace), direction)
        if len(found) != 1:
            raise DataError(
                f"{len(found)} directions are named by {direction}",
                code=AMBIGUOUS if found else UNKNOWN,
            )
        (held,) = found
        if held.taken_back_us is None:
            attrs = {} if goal is None else {"goal": goal}
            _record(log, con, TAKEN_BACK, held.id, attrs, said, workspace=workspace, actor=actor)
        (after,) = fitting(every(log, workspace), held.id)
    return after


def hand(
    log: HostLog,
    handed_over: Sequence[Direction],
    *,
    workspace: str,
    goal: str,
    actor: tuple[str, str],
) -> None:
    """Record that the work of `goal` was handed these directions."""
    with log.unit() as con:
        for one in handed_over:
            _record(
                log, con, HANDED, one.id, {"goal": goal}, None, workspace=workspace, actor=actor
            )


def handed(log: HostLog, workspace: str, goal: str) -> tuple[Direction, ...]:
    """The directions the work of `goal` was handed, those taken back since included, the newest
    first."""
    ids = {row[0] for row in log.read(_HANDED, (goal,))}
    return tuple(one for one in every(log, workspace) if one.id in ids) if ids else ()


def times_handed(log: HostLog) -> dict[str, int]:
    """How many goals' works were handed each direction, by its whole id."""
    return {str(row[0]): int(row[1]) for row in log.read(_TIMES_HANDED)}


def answer(
    log: HostLog,
    direction: str,
    followed: bool,
    why: str | None,
    *,
    workspace: str,
    goal: str,
    actor: tuple[str, str],
) -> None:
    """Record what the conclusion of `goal` says of a direction, by its whole id."""
    said = {"goal": goal, "followed": followed}
    with log.unit() as con:
        _record(log, con, ANSWERED, direction, said, why, workspace=workspace, actor=actor)


def prepare_end(
    con: sqlite3.Connection,
    workspace: str,
    goal: str,
    revision: str,
    answers: Iterable[tuple[str, bool, str | None]],
    *,
    host: str | None,
    model: str | None,
) -> None:
    """Replace the previous unpublished attempt in the caller's durable log unit."""
    con.execute(
        "INSERT INTO goal_end_pending VALUES (?, ?, ?, ?, ?)"
        " ON CONFLICT(workspace_id, goal_id) DO UPDATE SET"
        " revision = excluded.revision, host = excluded.host, model = excluded.model",
        (workspace, goal, revision, host, model),
    )
    con.execute(
        "DELETE FROM goal_direction_pending WHERE workspace_id = ? AND goal_id = ?",
        (workspace, goal),
    )
    con.executemany(
        "INSERT INTO goal_direction_pending VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            (workspace, goal, revision, pos, direction, followed, why)
            for pos, (direction, followed, why) in enumerate(answers)
        ),
    )


def take_end(
    con: sqlite3.Connection, workspace: str, goal: str, revision: str
) -> dict[str, str] | None:
    """Take the closing session's facts for this revision inside the end's log unit."""
    with closing(
        con.execute(
            "DELETE FROM goal_end_pending WHERE workspace_id = ? AND goal_id = ? AND revision = ?"
            " RETURNING host, model",
            (workspace, goal, revision),
        )
    ) as rows:
        row = next(rows, None)
    if row is None:
        return None
    return {key: row[key] for key in ("host", "model") if row[key] is not None}


def finish_end(
    log: HostLog,
    con: sqlite3.Connection,
    workspace: str,
    goal: str,
    revision: str,
    actor: tuple[str, str],
) -> None:
    """Consume this Goal's staged answers in the transaction that records its published end."""
    rows = con.execute(
        "DELETE FROM goal_direction_pending WHERE workspace_id = ? AND goal_id = ?"
        " RETURNING revision, position, direction_id, followed, why",
        (workspace, goal),
    )
    for draft, _, direction, followed, why in sorted(rows, key=lambda row: row[1]):
        if draft == revision:
            _record(
                log, con, ANSWERED, direction, {"goal": goal, "followed": bool(followed)}, why,
                workspace=workspace, actor=actor,
            )  # fmt: skip


def answers(log: HostLog, goal: str) -> tuple[Answer, ...]:
    """What the conclusion of `goal` says of each direction it was handed, the newest first."""
    return tuple(
        Answer(one, said, bool(followed), why)
        for one, said, followed, why in log.read(_OF_A_GOAL, (goal,))
    )


def _record(
    log: HostLog,
    con: sqlite3.Connection,
    kind: str,
    direction: str,
    attrs: dict[str, Any],
    text: str | None,
    *,
    workspace: str,
    actor: tuple[str, str],
) -> None:
    words, form = _DEFINITIONS[kind]
    spec = {"work": False, "subject": "direction", "durable": True} | form
    define_in(log, con, "event_type", kind, words, spec, workspace=workspace)
    log.record(kind, ("direction", direction), attrs, text=text, workspace=workspace, actor=actor)


__all__ = [
    "Answer",
    "Direction",
    "answer",
    "answers",
    "every",
    "finish_end",
    "fitting",
    "hand",
    "handed",
    "keep",
    "prepare_end",
    "standing",
    "take_back",
    "take_end",
    "times_handed",
]
