"""What a session is told as it goes on with a research another one worked, in another app or in an
earlier conversation: which works can be gone on with, and where the one it takes stands.

Everything is read from its owner's record as it is asked, and nothing of it is kept: the tries from
the research, the Tasks and the person's answers from the goal's record, the helpers' work from its
roads. Taking grants nothing: what the person allowed is said with its day and its end, and one that
has ended is said to have ended. All of it takes the room an opening's answer has; what has no room
is counted, never silently left out.
"""

from __future__ import annotations

import json
import sqlite3
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from functools import partial
from itertools import islice
from typing import TYPE_CHECKING, Any, Final, NamedTuple, Protocol
from uuid import UUID

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.product_host.composition import goal_opening
from alphalattice.control.product_host.composition.goal_check import MOVING, WAITING, goal_refusal
from alphalattice.control.product_host.composition.goal_opening import ROOM
from alphalattice.control.product_host.composition.plain_refusals import refused
from alphalattice.control.product_host.composition.task_kinds import (
    RESEARCH_EXPERIMENT_TASK_KIND,
    STRATEGY_JUDGE_TASK_KIND,
    STRATEGY_SET_TASK_KIND,
)
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.history_entries import began_on
from alphalattice.interface.local_application import goal_history
from alphalattice.interface.local_application.cli_contract import (
    entry,
    refusal_words,
    shell,
    worded,
)
from alphalattice.interface.local_application.goals import is_first_use
from alphalattice.interface.local_application.portfolio_research import (
    PERSON_DECISIONS,
    PortfolioResearchOperationRequest,
)
from alphalattice.interface.local_application.record_report import (
    entry_word,
    short,
    spoken,
    step_word,
)
from alphalattice.interface.local_application.request_offers import join as command_line
from alphalattice.kernel.config import AGENT_HOSTS

if TYPE_CHECKING:
    from pathlib import Path

    from alphalattice.control.product_host.composition.roads import RoadLedger
    from alphalattice.control.product_host.publication.goals import GoalStore
    from alphalattice.foundation.data_layer.history_entries import Entry
    from alphalattice.interface.local_application.goals import Goal, GoalStatement


@dataclass
class RecordRead:
    """What one read of a goal's record was made from, so that nothing is read twice."""

    entries: Sequence[Mapping[str, Any]] = ()
    """The requests and events recorded under it, oldest first."""
    facts: dict[str, tuple[Any, ...]] = field(default_factory=dict)
    """Each of its Tasks' facts, by its id."""


class GoalRecords(Protocol):
    """What is read of the goals' owner; nothing here writes."""

    store: GoalStore
    workspace: Path
    read: Callable[[PortfolioResearchOperationRequest, str], dict[str, Any]]
    roads: Callable[[], RoadLedger] | None
    questions: Callable[[], Mapping[str, Sequence[tuple[str, str]]]]

    def record(self, goal: Goal, *, read: RecordRead | None = None) -> dict[str, Any]:
        """The goal's Tasks and open assignments, as its record holds them, with what they were
        made from in `read`."""
        ...

    def first_use_delegation(self, goal: Goal) -> dict[str, Any]:
        """What a first use's own sentence allows, and until when."""
        ...


WORKS: Final = 5
"""The most works one answer names."""
_FINISHED: Final = 3
_SENT: Final = ("next_requests", "next_commands")
_ASKED: Final = 100
_LINE: Final = 160
_SAID: Final = 80
_OF_THE_RESEARCH: Final = frozenset(
    {STRATEGY_JUDGE_TASK_KIND, STRATEGY_SET_TASK_KIND, RESEARCH_EXPERIMENT_TASK_KIND}
)
"""The Tasks whose results stand as the research's own tries."""
_STAND: Final = frozenset(
    {"NETWORK_ACCESS_SET", "EVIDENCE_CONSENT_SET", "ANALYST_READS_SET", "COMMITTEE_DAILY_SET"}
)
"""The person's answers that set something: each stands until they set it otherwise. Any other
answered the one request it was given for."""


class Line(NamedTuple):
    """One thing that is said, the part of `stands` it goes in, and the requests that act on it,
    which stand or fall with it."""

    part: str
    said: dict[str, Any] | str
    requests: Mapping[str, dict[str, Any]] = {}


def named(app: GoalRecords, request: PortfolioResearchOperationRequest) -> list[UUID]:
    """The goals a request to take names: the one of its whole id, or each whose id ends so. Two
    ways of naming that name two goals are refused, and nothing is bound."""
    ending = str(request.record_id or request.goal_id).lower()
    if request.goal_id is not None:
        if not str(request.goal_id).endswith(ending):
            raise ValueError("goal.two_goals_named")
        return [request.goal_id]
    return [one for one in app.store.goal_ids() if str(one).endswith(ending)]


def _names(app: GoalRecords) -> Callable[[Goal], str]:
    """What each goal is taken by: the end of its id, or the whole of it where another goal here,
    open or ended, has that end too."""
    ends = Counter(short(str(one)) for one in app.store.goal_ids())

    def name(goal: Goal) -> str:
        own = str(goal.goal_id)
        return short(own) if ends[short(own)] == 1 else own

    return name


def which(found: Sequence[UUID]) -> dict[str, Any]:
    """The refusal of an ending two goals share, with a take of each by its whole id."""
    return refused("record.id_ambiguous") | {
        "next_requests": {f"take:{one}": _take(str(one)) for one in found}
    }


def ended(
    app: GoalRecords, goal: Goal, request: PortfolioResearchOperationRequest
) -> dict[str, Any]:
    """The refusal to take a goal that has ended: what it came to and the next steps it left, each
    of which a new goal may take up."""
    error = ValueError("goal.closed_open_a_follow_up")
    told = goal_refusal(error, replace(request, goal_id=goal.goal_id, record_id=None))
    return told | {"finished": _finished([goal], _names(app))[0]}


def unnamed(app: GoalRecords, goal: Goal, caller: str) -> dict[str, Any]:
    """The refusal to bind an app that names no session, which goes on by naming the goal in each
    request: it is told where the work stands all the same."""
    words = refused("goal.agent_session_required_name_the_goal_instead")
    return words | stands(app, goal, caller)


def offered(app: GoalRecords) -> dict[str, Any]:
    """The works that can be gone on with, the last worked first; with none open, the newest that
    ended and the next steps they left. Binds nothing."""
    from alphalattice.control.product_host.composition.record_operations import (  # lazy: a list
        goals_listed,
    )

    if (held := history.opened_log()) is None:
        return refused("experience.history_unavailable")
    listed, name = goals_listed(*held), _names(app)
    works = [(goal, one) for goal, one in _heads(app, listed, "OPEN") if not _is_a_day(one)]
    if not works:
        last = [goal for goal, _ in islice(_heads(app, listed, "COMPLETE"), _FINISHED)]
        kept, dropped = _finished(last, name)
        return {
            "status": "GOALS_TO_TAKE",
            "works": [],
            "finished": kept,
            **({"left_out": dropped} if dropped else {}),
            "detail": str(worded("goal.take.finished" if kept else "goal.take.none")),
        }
    waiting = app.questions()
    answer: dict[str, Any] = {"works": []}
    for goal, one in works[:WORKS]:
        row = _work(app, goal, one, waiting) | {"id": name(goal)}
        sent: dict[str, dict[str, Any]]
        if is_first_use(goal.declaration.kind):
            sent = {"next_commands": {f"first_use:{row['id']}": _first_use(app, goal)}}
        else:
            sent = {"next_requests": {f"take:{row['id']}": _take(row["id"])}}
        longer = {"works": [*answer["works"], row]}
        longer |= {part: answer.get(part, {}) | sent.get(part, {}) for part in _SENT}
        if answer["works"] and _size(longer) > ROOM:
            break
        answer = longer
    left = len(works) - len(answer["works"])
    said = [str(worded("goal.take.which"))]
    if left:
        said.append(str(worded("goal.take.more")).format(count=left))
    return {
        "status": "GOALS_TO_TAKE",
        "works": answer["works"],
        **({"left_out": left} if left else {}),
        "detail": " ".join(said),
        **{part: answer[part] for part in _SENT if answer[part]},
    }


def stands(app: GoalRecords, goal: Goal, caller: str) -> dict[str, Any]:
    """Where the work of `goal` stands, for the session that takes it: the person's directions,
    then as `stands` what is done, what failed and why, and what is left, the tries, the data it
    began with and what the person allowed; with the requests that go on."""
    read = RecordRead()
    record = app.record(goal, read=read)
    found = _research(app, goal, caller)
    own = str(goal.goal_id)
    answer: dict[str, Any] = {
        "stands": {
            "asked": _asked(goal, None),
            "worked_by": _worked_by(read.entries),
            "tries": {
                "entered": len(found.get("tries", ())),
                "files_counted": found.get("files_tried_in_all"),
            },
            "data": _data(app, goal),
            "allowed": [],
            "left": {"running": [], "waits": [], "next": []},
            "failed": [],
            "done": [],
            "detail": str(worded("goal.take.stands")),
        },
        "next_requests": {"show": {"operation": "GOAL_SHOW", "goal_id": own}},
    }
    lines = [
        *_left(app, goal, record, found, app.questions()),
        *(Line("allowed", one) for one in _allowed(app, goal, read.entries)),
        *_came(record, read, found),
    ]
    counted = answer["stands"] | {"left_out": Counter(one.part for one in lines)}
    free = ROOM - _size(answer | {"stands": counted})
    answer = fitted(_directed(goal, caller, free // 2) | answer, lines)
    if is_first_use(goal.declaration.kind):
        answer["next_command"] = _first_use(app, goal)
    elif any(one["state"] in MOVING for one in record["tasks"]):
        wait = [*entry(app.workspace), "activity", "wait", "--goal", own]
        answer["next_command"] = command_line(wait, shell())
    return answer


def fitted(answer: dict[str, Any], lines: Sequence[Line]) -> dict[str, Any]:
    """`answer` with every line that has room, each with its requests, in the order of what each
    is worth to who goes on: what runs, waits and comes next, what was allowed, what failed, then
    what is done, the newest first. What has no room is counted by the part it belongs to."""
    stands, requests = answer["stands"], answer["next_requests"]
    left: Counter[str] = Counter()
    counted = {"left_out": Counter(one.part for one in lines)}  # the count's own room first
    for one in lines:
        of, _, own = one.part.rpartition(".")
        held = stands[of][own] if of else stands[own]
        held.append(one.said)
        longer = answer | {"stands": stands | counted, "next_requests": requests | one.requests}
        if _size(longer) > ROOM:
            held.pop()
            left[one.part] += 1
        else:
            requests = requests | one.requests
    told = stands | ({"left_out": dict(left)} if left else {})
    return answer | {"stands": told, "next_requests": requests}


def _directed(goal: Goal, caller: str, room: int) -> dict[str, Any]:
    """The person's directions this work follows, the newest first, in at most `room`; what stands
    beyond them is counted."""
    found = goal_opening.directed_again(goal, caller)[0]
    for most in range(len(found.handed), -1, -1):
        more = found.more + len(found.handed) - most
        told: dict[str, Any] = goal_opening.directing(
            goal_opening.Directed(found.handed[:most], more)
        )
        if _size(told) <= room:
            return told
    return {}


def _left(
    app: GoalRecords,
    goal: Goal,
    record: Mapping[str, Any],
    found: Mapping[str, Any],
    waiting: Mapping[str, Sequence[tuple[str, str]]],
) -> Iterator[Line]:
    """What is under way, what waits for somebody and the next steps the record holds."""
    language, begun = spoken(), []
    sets = {str(one["task_id"]) for one in record["tasks"] if one["kind"] == STRATEGY_SET_TASK_KIND}
    for one in record["tasks"]:
        if one["state"] in MOVING and one["kind"] != STRATEGY_JUDGE_TASK_KIND:
            name = step_word(one["kind"], language)
            yield Line("left.running", f"{name}, Task {short(str(one['task_id']))}")
    for one in found.get("tries", ()):
        if one.get("judged_by") in sets:
            continue  # its set's Task stands above, once for them all
        if "judged_by" in one:
            said = str(worded("goal.take.judged_now")).format(name=_try_name(one))
            yield Line("left.running", said)
        elif one["state"] in {"registered", "running"}:
            begun.append(str(worded("goal.take.no_result")).format(name=_try_name(one)))
    for asked, words in waiting.get(str(goal.goal_id), ()):
        said = str(worded("goal.take.question")).format(id=short(asked), words=words)
        whole = {"operation": "PENDING_DECISIONS", "decision_id": asked}
        yield Line("left.waits", _cut(said, _LINE), {f"question:{short(asked)}": whole})
    for road, name in _roads(app, goal):
        said = str(worded("goal.take.road")).format(road=name, id=short(road))
        run = {"operation": "ROAD_RUN", "road_id": road}
        yield Line("left.waits", said, {f"road:{short(road)}": run})
    for one in record["open_assignments"]:
        said = str(worded("goal.take.assignment"))
        yield Line(
            "left.waits",
            said.format(role=one["agent_role"], day=str(one["prepared_at"])[:10]),
        )
    for said in begun:
        yield Line("left.next", _cut(said, _LINE))
    for one in found.get("to_test", ()):
        said = str(worded("goal.take.to_test")).format(idea=one["idea"])
        yield Line("left.next", _cut(said, _LINE))
    for choice in _open_choices(goal):
        yield Line("left.next", _cut(choice.text, _LINE))


def _open_choices(goal: Goal) -> Iterator[GoalStatement]:
    """The decisions its notes left open, but for the ideas, which the research holds."""
    return (s for s in goal.statements if s.disposition == "OPEN" and s.kind != "HYPOTHESIS")


def _came(record: Mapping[str, Any], read: RecordRead, found: Mapping[str, Any]) -> Iterator[Line]:
    """What stopped, with the reason, then what came to a result, each the newest first."""
    language, done = spoken(), []
    for one in _stopped(record):
        task = str(one["task_id"])
        code = (*read.facts[task], *(None,) * 7)[6]
        why = one["state"] if code is None else refusal_words(str(code)).get("detail") or code
        again = {"operation": "TASK_RECOVERY", "task_id": task}
        said = _cut(f"{step_word(one['kind'], language)}: {why}", _LINE)
        yield Line("failed", said, {f"recover:{short(task)}": again})
    for one in reversed(found.get("tries", ())):
        if (failed := one.get("failed")) is not None or "why" in one:
            why = one["why"] if failed is None else failed["what"]
            yield Line("failed", _cut(f"{_try_name(one)}: {why}", _LINE))
        elif "file" not in one and one["state"] == "failed":
            continue  # its Task says why
        elif (judged := one.get("word_today")) is not None:
            came = ", ".join(filter(None, (_figure(one), str(judged))))
            done.append(_cut(f"{_try_name(one)}: {came}", _LINE))
    done += [
        f"{step_word(one['kind'], language)}, {str(one.get('updated_at'))[:10]}"
        for one in reversed(record["tasks"])
        if one["state"] == "SUCCEEDED" and not (found and one["kind"] in _OF_THE_RESEARCH)
    ]
    yield from (Line("done", one) for one in done)


def _stopped(record: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The Tasks that go on only by a command, and that no later one finished."""
    return [
        one
        for one in reversed(record["tasks"])
        if one["state"] in WAITING and one.get("continued_by") is None
    ]


def _try_name(one: Mapping[str, Any]) -> str:
    name = one.get("name") or one.get("label") or one.get("candidate")
    return str(name or step_word(str(one.get("method")), spoken()))


def _figure(one: Mapping[str, Any]) -> str | None:
    """What a try came to as one figure: a file's lead over its list a year, or a mean IC."""
    lead, language = one.get("lead"), spoken()
    if isinstance(lead, Mapping) and "yearly" in lead:
        return entry_word("lead", language, points=f"{100 * lead['yearly']:+.1f}")
    ic = one.get("value")
    return None if ic is None else entry_word("ranking", language, ic=f"{ic:.3f}")


def _allowed(
    app: GoalRecords, goal: Goal, entries: Iterable[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """What the person allowed for this goal, the newest first: its own sentence where that is
    their yes to its steps, and their last answer to each question, in their words, with its day
    and its end. Whether it stands is its owner's to say; nothing here grants."""
    last: dict[str, dict[str, Any]] = {}
    for one in entries:
        operation, relayed, pressed = one.get("operation"), one.get("relayed"), one.get("answered")
        if isinstance(relayed, Mapping) and operation in PERSON_DECISIONS:
            said, asked, at = relayed["words"], relayed["question"], relayed["relayed_at"]
        elif isinstance(pressed, Mapping):
            said, asked, at = pressed["choice"], pressed["question"], pressed["at"]
        else:
            continue
        until = "goal.take.until_changed" if operation in _STAND else "goal.take.answered_once"
        last.pop(key := f"{operation}:{asked}", None)
        last[key] = {
            "said": _cut(str(said), _SAID),
            "to": _cut(str(asked), _ASKED),
            "on": str(at)[:10],
            "until": str(worded(until)),
        }
    found = list(reversed(last.values()))
    delegated = app.first_use_delegation(goal)
    if delegated["steps"]:
        end = "until" if delegated["active"] else "ended"
        sentence = goal_history.sentence(goal) or goal.declaration.objective
        began = goal.intent_registered_at.date().isoformat()
        said = {"said": _cut(sentence, _SAID), "on": began, end: delegated["ends_at_reading"]}
        found.insert(0, said)
    return found


def _data(app: GoalRecords, goal: Goal) -> dict[str, Any] | None:
    """The list its first try read, by its version and the span of days its selection recorded,
    and when it was read; and what the workspace has published since: whether those days were
    written again, and the last of the later ones. None before a first try."""
    held = history.opened_log()
    began = None if held is None else began_on(held[0], str(goal.goal_id))
    if began is None:
        return None
    told = {
        "list": began.universe,
        "version": began.version,
        "from": began.valid_from,
        "through": began.valid_to,
        "read_at": datetime.fromtimestamp(began.cutoff_us / 1e6).astimezone().isoformat()[:16],
    }
    if began.valid_from is None or began.valid_to is None:
        return told
    from alphalattice.control.product_host.research_authoring import (  # lazy: a tried research
        feature_activations,
    )
    from alphalattice.foundation.feature_engine.runtime.prices_then import (  # lazy: the same
        moved_since,
    )

    span = date.fromisoformat(began.valid_from), date.fromisoformat(began.valid_to)
    read = partial(feature_activations.workspace_feature_catalog, app.workspace)
    universe = began.universe
    since = _read(
        lambda: moved_since(app.workspace, read(), began.cutoff_us, *span, universe=universe), None
    )
    if since is None:
        return told
    later = {} if since.later_to is None else {"later_to": since.later_to.isoformat()}
    return told | {"moved": since.own_days} | later


def _roads(app: GoalRecords, goal: Goal) -> Iterator[tuple[str, str]]:
    """The roads of this goal that have not ended, each with its name. One run by any session of
    the goal hands its helpers' work out again."""
    if app.roads is None:
        return
    ledger = app.roads()
    for road_id in ledger.unended():
        state = ledger.read(road_id)
        if state is not None and state.requester.get("goal_id") == str(goal.goal_id):
            yield road_id, state.road.replace("-", " ").replace("_", " ")


def _research(app: GoalRecords, goal: Goal, caller: str) -> dict[str, Any]:
    """The goal's tries as its research answers them; empty where that cannot be read, and its
    Tasks are named in their place."""
    request = PortfolioResearchOperationRequest(
        operation="EXPERIENCE_RESEARCH", goal_id=goal.goal_id
    )
    nothing: dict[str, Any] = {}
    found = _read(lambda: app.read(request, caller), nothing)
    return found if "tries" in found else {}


def _work(
    app: GoalRecords,
    goal: Goal,
    one: Entry,
    waiting: Mapping[str, Sequence[tuple[str, str]]],
) -> dict[str, Any]:
    """An open work as the list of them says it, but for its name."""
    read = RecordRead()
    record = app.record(goal, read=read)
    stopped = _stopped(record)
    if is_first_use(goal.declaration.kind):
        step = str(worded("goal.take.first_use"))
    elif stopped:
        name = step_word(stopped[0]["kind"], spoken())
        step = str(worded("goal.take.stopped")).format(name=name)
    else:
        found = _research(app, goal, "EXTERNAL_AUTOMATION")
        left = (line.said for line in _left(app, goal, record, found, waiting))
        step = str(next(left, worded("goal.take.nothing_left")))
    return {
        "id": "",
        "asked": _asked(goal, one),
        "last_worked": _day(one.moved_us),
        "app": (_worked_by(read.entries) or {}).get("app"),
        "next_step": _cut(step, _LINE),
    }


def _finished(
    goals: Sequence[Goal], name: Callable[[Goal], str]
) -> tuple[list[dict[str, Any]], int]:
    """Goals that ended, as many as have room, and how many have none: what each came to, then the
    next steps no later one has taken up, as many as have room beside them all; the rest of a
    goal's are counted (`steps_left_out`)."""
    rows: list[dict[str, Any]] = []
    steps = [goal_opening.open_steps(str(goal.goal_id), goal.submission) for goal in goals]
    for goal, own in zip(goals, steps, strict=True):
        came = goal.submission
        row: dict[str, Any] = {
            "id": name(goal),
            "asked": _asked(goal, None),
            "ended": goal.recorded_at.astimezone().date().isoformat(),
            "came_to": _cut(came.summary if came else goal.change_reason or goal.state, _LINE),
            "open_steps": [],
            **({"steps_left_out": len(own)} if own else {}),
        }
        if rows and _size([*rows, row]) > ROOM:
            break
        rows.append(row)
    for row, own in zip(rows, steps, strict=False):
        for one in own:
            row["open_steps"].append({"step": one["step"], "text": _cut(one["text"], _LINE)})
            if _size(rows) > ROOM:
                row["open_steps"].pop()
                break
            row["steps_left_out"] -= 1
        if not row.get("steps_left_out", 1):
            del row["steps_left_out"]
    return rows, len(goals) - len(rows)


def _asked(goal: Goal, one: Entry | None) -> str:
    """The person's own sentence; without one, what the goal says it is, or, for one the Host
    opened by itself, the first idea tried under it."""
    said = goal_history.sentence(goal)
    if said is None and one is not None and one.tries:
        said = one.tries[0].idea or one.tries[0].label
    return _cut(said or goal.declaration.objective, _ASKED)


def _worked_by(entries: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """The app and the session of the last request recorded; None where none named itself."""
    for one in reversed(entries):
        vendor, session = one.get("agent_vendor"), one.get("agent_session")
        if vendor and session:
            app = AGENT_HOSTS.get(str(vendor))
            return {
                "app": str(vendor) if app is None else app.title,
                "session": str(session),
                "last": str(one.get("recorded_at"))[:16],
            }
    return None


def _heads(app: GoalRecords, listed: Iterable[Entry], state: str) -> Iterator[tuple[Goal, Entry]]:
    """The goals that stand so by their own record; one whose record cannot be read is
    `goal list`'s to name."""
    for one in listed:
        goal = _read(partial(app.store.head, UUID(one.subject)), None)
        if goal is not None and goal.state == state:
            yield goal, one


def _is_a_day(one: Entry) -> bool:
    """Whether the goal is a finished day's update the Host opened for a session: it stands as that
    day and is nobody's to go on with."""
    return one.day is not None and not one.first_use and one.day.lifecycle == "SUCCEEDED"


def _first_use(app: GoalRecords, goal: Goal) -> str:
    from alphalattice.control.product_host.composition.first_use_road import (  # lazy: one open
        first_use_again,
    )

    command: str = first_use_again(app.workspace, goal)
    return command


def _take(name: str) -> dict[str, str]:
    return {"operation": "GOAL_TAKE", "record_id": name}


def _read[Found](read: Callable[[], Found], otherwise: Found) -> Found:
    try:
        return read()
    except (DataError, sqlite3.Error, OSError, ValueError, LookupError):
        return otherwise


def _day(at_us: int) -> str:
    return datetime.fromtimestamp(at_us / 1e6).astimezone().date().isoformat()


def _cut(text: str, most: int) -> str:
    short_of: str = goal_opening.cut(text, most)
    return short_of


def _size(told: object) -> int:
    return len(json.dumps(told, ensure_ascii=False))


__all__ = [
    "ROOM",
    "WORKS",
    "Line",
    "RecordRead",
    "ended",
    "fitted",
    "named",
    "offered",
    "stands",
    "unnamed",
    "which",
]
