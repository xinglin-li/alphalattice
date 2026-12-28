"""What a research's opening is handed unasked: what the person said of how research should go, then
the earlier works nearest its question, those the person dropped first, with why, and then those
that failed, with what each taught and the next steps it left open.

The works are earlier conclusions, never a reason for a try to pass, and the answer says so. Which
directions and works were handed over is kept on the log, so the same opening asked again hands the
same. A goal the Host opens by itself is handed its directions before its Session's first try.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from datetime import UTC, datetime
from functools import partial
from itertools import zip_longest
from types import MappingProxyType
from typing import Any, Final, NamedTuple
from uuid import UUID

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.product_host.composition.plain_refusals import refused
from alphalattice.control.product_host.publication.goals import GoalStore, session_work_operation
from alphalattice.foundation.data_layer import directions, earlier_works, history
from alphalattice.foundation.data_layer.directions import Direction
from alphalattice.foundation.data_layer.earlier_works import EarlierWork, Nearest
from alphalattice.foundation.data_layer.history_work_facts import work_facts
from alphalattice.foundation.data_layer.recall import ClosedHalf
from alphalattice.interface.local_application import goal_history
from alphalattice.interface.local_application.activity import TRIES
from alphalattice.interface.local_application.cli_contract import worded
from alphalattice.interface.local_application.goals import Goal, GoalDeclaration, GoalSubmission
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest,
)
from alphalattice.interface.local_application.record_report import short, step_names

ROOM: Final = 1500
"""The characters what an opening is handed may take, its words included."""
DIRECTIONS: Final = 5
"""The most of the person's directions an opening is handed."""
_QUESTION: Final = 100
_CONCLUSION: Final = 160
_LESSON: Final = 240
_MISSING: Final[dict[ClosedHalf, str]] = {
    "NOT_INSTALLED": "goal.earlier.no_models",
    "NOT_READABLE": "goal.earlier.models_unreadable",
    "NOT_IN_TIME": "goal.earlier.models_late",
}
_SAYS_IT: Final = frozenset(
    one
    for one in TRIES
    if "person_sentence" in PortfolioResearchOperationRequest.field_contract(one)[1]
)
"""The plans and runs that take the person's own sentence."""
type Lessons = Sequence[tuple[str, str]]
"""Lessons, each with its state now."""


class Directed(NamedTuple):
    """The person's directions handed over, the newest first, and how many more stand."""

    handed: tuple[Direction, ...] = ()
    more: int = 0


class Beside(NamedTuple):
    """What may stand beside an earlier work, as room allows."""

    taught: Lessons = ()
    nothing_new: str | None = None
    steps: Sequence[dict[str, str]] = ()


def directed(near: Nearest | None) -> tuple[Directed, Nearest | None]:
    """The newest of the person's directions that stand, and the works of `near` that have room
    beside them."""
    held = history.opened_log()
    return having_room(() if held is None else directions.standing(*held), near)


def directed_again(
    goal: Goal, caller: str, near: Nearest | None = None
) -> tuple[Directed, Nearest | None]:
    """The directions the work of `goal` was handed that still stand, and how many others do, with
    the works of `near` that have room beside them. A research that was handed none is handed
    those that stand now."""
    held = history.opened_log()
    if held is None:
        return Directed(), near
    if not directions.handed(*held, str(goal.goal_id)):
        if goal.declaration.kind != "RESEARCH":
            return Directed(), near
        found, near = directed(near)
        goal_history.direct(goal, found.handed, caller)
        return found, near
    handed = goal_history.directed(goal)
    return having_room(handed, near, beyond=len(directions.standing(*held)) - len(handed))


def before_a_try(
    store: GoalStore, operation: str, goal: Goal, caller: str
) -> dict[str, Any] | None:
    """The answer to a Session's first plan or run where the Host itself opened its goal and
    directions stand that were said elsewhere: it hands over what `goal open` does, and nothing runs
    until the same request is sent again. None where no direction is to be handed; what fails here
    stops no request."""
    if operation not in TRIES or session_work_operation(goal.declaration) is None:
        return None

    def first() -> dict[str, Any] | None:
        held, own = history.opened_log(), str(goal.goal_id)
        if held is None or directions.handed(*held, own):
            return None
        if all(one.goal == own for one in directions.standing(*held)):
            return None
        found, near = directed(nearest(goal.declaration))
        told = refused("goal.directions_first") | handed(store, near, goal.goal_id, found)
        goal_history.direct(goal, found.handed, caller)
        return told

    return _unless_it_fails(first, None)


def could_first_say_it(operation: str, before: Iterable[str]) -> bool:
    """Whether this is the first request of its goal that takes the person's sentence."""
    return operation in _SAYS_IT and _SAYS_IT.isdisjoint(before)


def asked_later(goal: Goal, sentence: str, caller: str) -> None:
    """Keep the person's sentence a later request brings to a research; the first given stands. A
    goal of another kind is not its question's."""
    if goal.declaration.kind == "RESEARCH":
        goal_history.asked(goal, sentence, caller)


def question_not_kept(goal: Goal | None, sentence: str | None) -> dict[str, Any]:
    """What an answer says where the `sentence` its request brought is kept with no work."""

    def kept() -> bool:
        return goal is not None and goal_history.sentence(goal) is not None

    if sentence is None or _unless_it_fails(kept, False):
        return {}
    return {"question_missing": worded("goal.question_not_kept")}


def question_missing(store: GoalStore, operation: str, goal: Goal, place: int) -> dict[str, Any]:
    """What the one answer says that tells an agent how to hand the person's question over, where
    the Host itself opened the goal and holds none: the first request recorded under it that could
    have said it. `place` is this request's own in that record, so of several at once one is first.
    What fails here stops no request."""
    if operation not in _SAYS_IT or session_work_operation(goal.declaration) is None:
        return {}

    def told() -> bool:
        before = (str(one.get("operation")) for one in store.attributed(goal.goal_id)[:place])
        return could_first_say_it(operation, before) and goal_history.sentence(goal) is None

    said = _unless_it_fails(told, False)
    return {"question_missing": worded("goal.question_missing")} if said else {}


def having_room(
    standing: Sequence[Direction], near: Nearest | None, *, beyond: int = 0
) -> tuple[Directed, Nearest | None]:
    """What of `standing` and then of the works of `near` an opening is handed within `ROOM`: the
    first directions, at most `DIRECTIONS`, and after them the first works. `beyond` counts the
    directions that stand and are not among `standing`."""
    works = () if near is None else near.works

    def fits(directed: Directed, kept: int) -> bool:
        rest = near and near._replace(works=works[:kept], left=len(works) - kept)
        return _size(directing(directed) | {"earlier": _named(rest) | {"left_out": ROOM}}) <= ROOM

    most = min(DIRECTIONS, len(standing))
    some = [Directed(tuple(standing[:n]), len(standing) - n + beyond) for n in range(most, -1, -1)]
    first = next((one for one in some if fits(one, 0)), some[-1])
    if near is None:
        return first, None
    kept = next((n for n in range(len(works), 0, -1) if fits(first, n)), 0)
    return first, near._replace(works=works[:kept], left=len(works) - kept)


def directing(found: Directed) -> dict[str, Any]:
    """The part of an answer that hands the person's directions over; nothing where none stands."""
    if not found.handed and not found.more:
        return {}
    said = [str(worded("goal.directions.said"))]
    if found.more:
        said.append(str(worded("goal.directions.more")).format(count=found.more))
    standing = [
        {"id": one.short, "said": one.said, "said_on": _day(one.said_us)} for one in found.handed
    ]
    more = {"more": found.more} if found.more else {}
    return {"directions": {"standing": standing, **more, "detail": " ".join(said)}}


def _day(at_us: int) -> str:
    """The day of a moment by this computer's clock, which is the person's."""
    return datetime.fromtimestamp(at_us / 1e6, UTC).astimezone().date().isoformat()


def nearest(declaration: GoalDeclaration) -> Nearest | None:
    """The earlier works nearest the question of `declaration`; None where the search failed,
    which stops no opening."""
    question = f"{declaration.title}\n{declaration.objective}"
    return _unless_it_fails(partial(earlier_works.nearest, question), None)


def again(works: tuple[str, ...] | None) -> Nearest | None:
    """The works a goal's opening was handed before; None where its search failed."""
    return None if works is None else _unless_it_fails(partial(earlier_works.again, works), None)


def handed(
    store: GoalStore, near: Nearest | None, goal_id: UUID, found: Directed
) -> dict[str, Any]:
    """The part of an opening's answer that hands over to `goal_id` the person's directions `found`
    and then every work of `near`, and beside them what can be read and has room."""
    own = _unless_it_fails(partial(earlier_works.lessons_near, str(goal_id)), [])
    works = () if near is None else near.works
    beside = [_unless_it_fails(partial(_beside, store, work), Beside()) for work in works]
    told = fitted(near, own, beside, directing(found))
    if near is not None and near.unready:
        earlier_works.make_ready()
    return told


def bring_in() -> None:
    """Bring what a goal just taught into the search by words, for the next opening; that one makes
    up for a bringing in that fails."""
    _unless_it_fails(earlier_works.bring_in, None)


def _unless_it_fails[Read](read: Callable[[], Read], otherwise: Read) -> Read:
    try:
        return read()
    except (DataError, sqlite3.Error, OSError, ValueError):
        return otherwise


def _size(told: dict[str, Any]) -> int:
    return len(json.dumps(told, ensure_ascii=False))


def fitted(
    near: Nearest | None,
    own: Lessons,
    beside: Sequence[Beside],
    before: Mapping[str, Any] = MappingProxyType({}),
) -> dict[str, Any]:
    """What an opening is handed, within `ROOM` as one object: what stands `before`, then as
    `earlier` the works of `near` and the goal's `own` lessons in the words of an answer.

    Every work says its question, how it ended and, where the person dropped it, what they said,
    whole where the room allows. The lessons come next, the goal's before each work's, then what
    each work came to, its further lessons and its open steps, a line of each work in turn, while
    they fit; what is left out is counted, a work with no room as one, and `record show` opens a
    work whole."""
    told, found = _named(near), () if near is None else near.works
    first: dict[str, Any] = {"lessons": []}
    lines = [(first, {"lessons": _lesson(*one)}) for one in own]
    lines += _lines(found, beside, told["works"])
    left = 0 if near is None else near.left

    def fits() -> bool:
        whole = {"earlier": first | told | {"left_out": left + len(lines)}}
        return _size({**before, **whole}) <= ROOM

    for one, to in zip(found, told["works"], strict=True):
        said = "" if one.dropped is None else one.dropped.said or ""
        for most in range(len(said), _LESSON - 1, -1):  # its first `_LESSON` stand in any case
            to["said"] = cut(said, most)
            if fits():
                break
    for to, line in lines:
        kept = {name: list(own) if isinstance(own, list) else own for name, own in to.items()}
        for name, value in line.items():
            to[name] = [*to[name], value] if name in kept else value
        if not fits():
            to.clear()
            to.update(kept)
            left += 1
    shown = (first if first["lessons"] else {}) | told | ({"left_out": left} if left else {})
    return {**before, "earlier": shown}


def _named(near: Nearest | None) -> dict[str, Any]:
    """What always stands of `near`: every work's question, how it ended and what the person said
    as they dropped it, and what the search did not answer."""
    found, missing, count, _, more = near or Nearest()
    said = [str(worded("goal.earlier.said" if found or more else "goal.earlier.none"))]
    if near is None:
        said = [str(worded("goal.earlier.search_failed"))]
    if any(one.dropped is not None for one in found):
        said.append(str(worded("goal.earlier.dropped")))
    if missing is not None:
        said.append(str(worded(_MISSING[missing])))
    if count:
        said.append(str(worded("goal.earlier.unreviewed")).format(count=count))
    shown = [
        {
            "id": short(one.work),
            "question": cut(one.question, _QUESTION),
            "came_to": one.verdict,
            **_dropped(one),
            "taught": [],
            "open_steps": [],
        }
        for one in found
    ]
    return {"works": shown, "detail": " ".join(said)}


def _dropped(work: EarlierWork) -> dict[str, str]:
    """The person's word on a work they dropped, with the first of what they added, which always
    stands; nothing on any other."""
    if work.dropped is None:
        return {}
    said = work.dropped.said
    return {"word": work.dropped.word} | ({} if said is None else {"said": cut(said, _LESSON)})


def _lines(
    found: Sequence[EarlierWork], beside: Sequence[Beside], shown: list[dict[str, Any]]
) -> Iterator[tuple[dict[str, Any], dict[str, Any]]]:
    """Each line that may stand with a work, beside that work, those worth most first."""
    works = list(zip(found, beside, shown, strict=True))
    lessons = [[(to, {"taught": _lesson(*one)}) for one in by.taught] for _, by, to in works]
    for own, (_, by, to) in zip(lessons, works, strict=True):
        if own:
            yield own[0]
        elif by.nothing_new is not None:
            yield to, {"nothing_new": cut(by.nothing_new, _CONCLUSION)}
    for work, _, to in works:
        yield to, {"conclusion": cut(work.conclusion, _CONCLUSION)}
    steps = [[(to, {"open_steps": step}) for step in by.steps] for _, by, to in works]
    for group in ([own[1:] for own in lessons], steps):
        for row in zip_longest(*group):
            yield from (one for one in row if one is not None)


def _beside(store: GoalStore, work: EarlierWork) -> Beside:
    came = _submitted(store, work.work)
    new = None if came is None or came.taught is None else came.taught.nothing_new
    return Beside(earlier_works.taught(work), new, open_steps(work.work, came))


def _submitted(store: GoalStore, work: str) -> GoalSubmission | None:
    """What a goal's end said; None for a work of another kind, or whose record cannot be read."""
    try:
        goal = store.head(UUID(work))
    except (ValueError, OSError):
        return None
    return None if goal is None else goal.submission


def open_steps(work: str, came: GoalSubmission | None) -> list[dict[str, str]]:
    """The next steps a goal left that no later one has taken up."""
    held = history.opened_log()
    left: Sequence[str] = () if came is None or held is None else came.follow_ups
    if held is None or not left:
        return []
    taken = work_facts(held[0], held[1], work, steps=short(work), tries=()).steps
    named = zip(step_names(work, len(left)), left, strict=True)
    return [{"step": name, "text": text} for name, text in named if name not in taken]


def _lesson(text: str, state: str) -> dict[str, str]:
    return {"lesson": cut(text, _LESSON), "state": state}


def cut(text: str, most: int) -> str:
    """`text` on one line of at most this many characters, its cut marked."""
    said = " ".join(text.split())
    return said if len(said) <= most else said[: most - 1].rstrip() + "…"


__all__ = [
    "DIRECTIONS",
    "ROOM",
    "Beside",
    "Directed",
    "again",
    "bring_in",
    "cut",
    "directed",
    "directed_again",
    "directing",
    "fitted",
    "handed",
    "having_room",
    "nearest",
    "open_steps",
]
