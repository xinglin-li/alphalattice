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
from dataclasses import replace
from datetime import datetime
from functools import partial
from itertools import islice
from typing import TYPE_CHECKING, Any, Final, Protocol
from uuid import UUID

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.product_host.composition import goal_opening
from alphalattice.control.product_host.composition.goal_check import MOVING, WAITING, goal_refusal
from alphalattice.control.product_host.composition.goal_opening import ROOM
from alphalattice.control.product_host.composition.plain_refusals import refused
from alphalattice.control.product_host.composition.task_kinds import (
    RESEARCH_EXPERIMENT_TASK_KIND,
    STRATEGY_JUDGE_TASK_KIND,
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


class GoalRecords(Protocol):
    """What is read of the goals' owner; nothing here writes."""

    store: GoalStore
    workspace: Path
    read: Callable[[PortfolioResearchOperationRequest, str], dict[str, Any]]
    task_facts: Callable[[UUID], tuple[Any, ...] | None]
    roads: Callable[[], RoadLedger] | None

    def record(self, goal: Goal) -> dict[str, Any]:
        """The goal's Tasks and open assignments, as its record holds them."""
        ...

    def first_use_delegation(self, goal: Goal) -> dict[str, Any]:
        """What a first use's own sentence allows, and until when."""
        ...


WORKS: Final = 5
"""The most works one answer names."""
_FINISHED: Final = 3
_ASKED: Final = 100
_LINE: Final = 160
_SAID: Final = 80
_OF_THE_RESEARCH: Final = frozenset({STRATEGY_JUDGE_TASK_KIND, RESEARCH_EXPERIMENT_TASK_KIND})
"""The Tasks whose results stand as the research's own tries."""
_STAND: Final = frozenset(
    {"NETWORK_ACCESS_SET", "EVIDENCE_CONSENT_SET", "ANALYST_READS_SET", "COMMITTEE_DAILY_SET"}
)
"""The person's answers that set something: each stands until they set it otherwise. Any other
answered the one request it was given for."""
type _Line = tuple[str, dict[str, Any] | str]
"""One thing that is said, with the part of the answer it stands in."""


def named(app: GoalRecords, request: PortfolioResearchOperationRequest) -> list[UUID]:
    """The goals a request to take names: the one of its whole id, or each whose id ends so."""
    if request.goal_id is not None:
        return [request.goal_id]
    ending = str(request.record_id).lower()
    return [one for one in app.store.goal_ids() if str(one).endswith(ending)]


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
    return told | {"finished": [_finished(app, goal)]}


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
    listed = goals_listed(*held)
    works = [(goal, one) for goal, one in _heads(app, listed, "OPEN") if not _is_a_day(one)]
    if not works:
        last = [goal for goal, _ in islice(_heads(app, listed, "COMPLETE"), _FINISHED)]
        kept = [_finished(app, goal) for goal in last]
        while kept and _size(kept) > ROOM:
            kept.pop()
        return {
            "status": "GOALS_TO_TAKE",
            "works": [],
            "finished": kept,
            "detail": str(worded("goal.take.finished" if kept else "goal.take.none")),
        }
    rows: list[dict[str, Any]] = []
    requests, commands = {}, {}
    ends = Counter(short(str(goal.goal_id)) for goal, _ in works)
    for goal, one in works[:WORKS]:
        row = _work(app, goal, one)
        if rows and _size([*rows, row]) > ROOM:
            break
        rows.append(row)
        own = str(goal.goal_id)
        name = short(own) if ends[short(own)] == 1 else own
        if is_first_use(goal.declaration.kind):
            commands[f"first_use:{name}"] = _first_use(app, goal)
        else:
            requests[f"take:{name}"] = _take(name)
    left = len(works) - len(rows)
    said = [str(worded("goal.take.which"))]
    if left:
        said.append(str(worded("goal.take.more")).format(count=left))
    return {
        "status": "GOALS_TO_TAKE",
        "works": rows,
        **({"left_out": left} if left else {}),
        "detail": " ".join(said),
        **({"next_requests": requests} if requests else {}),
        **({"next_commands": commands} if commands else {}),
    }


def stands(app: GoalRecords, goal: Goal, caller: str) -> dict[str, Any]:
    """Where the work of `goal` stands, for the session that takes it: the person's directions,
    then as `stands` what is done, what failed and why, and what is left, the tries, the data it
    began with and what the person allowed; with the requests that go on."""
    record = app.record(goal)
    entries = app.store.attributed(goal.goal_id)
    found = _research(app, goal, caller)
    told: dict[str, Any] = {
        "asked": _asked(goal, None),
        "worked_by": _worked_by(entries),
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
    }
    roads = dict(_roads(app, goal))
    lines = [
        *_left(app, goal, record, found, roads),
        *(("allowed", one) for one in _allowed(app, goal, entries)),
        *_came(app, record, found),
    ]
    directed = _directed(app, goal, caller)
    requests: dict[str, Any] = {
        f"road:{short(road)}": {"operation": "ROAD_RUN", "road_id": road} for road in roads
    }
    requests |= {
        f"recover:{short(one['task_id'])}": {
            "operation": "TASK_RECOVERY",
            "task_id": one["task_id"],
        }
        for one in _stopped(record)
    }
    own = str(goal.goal_id)
    requests["show"] = {"operation": "GOAL_SHOW", "goal_id": own}
    answer = {**directed, "stands": _fitted(told, lines, directed), "next_requests": requests}
    if is_first_use(goal.declaration.kind):
        answer["next_command"] = _first_use(app, goal)
    elif any(one["state"] in MOVING for one in record["tasks"]):
        wait = [*entry(app.workspace), "activity", "wait", "--goal", own]
        answer["next_command"] = command_line(wait, shell())
    return answer


def _fitted(
    told: dict[str, Any], lines: Iterable[_Line], before: Mapping[str, Any]
) -> dict[str, Any]:
    """`told` with every line that fits beside what stands `before` it, in the order of what each
    is worth to who goes on: what runs, waits and comes next, what was allowed, what failed, then
    what is done, the newest first. What has no room is counted by the part it belongs to."""
    said = list(lines)
    left: Counter[str] = Counter()
    counted = {"left_out": dict(Counter(part for part, _ in said))}  # the count's own room first
    for part, line in said:
        of, _, own = part.rpartition(".")
        held = told[of][own] if of else told[own]
        held.append(line)
        if _size({**before, "stands": told | counted}) > ROOM:
            held.pop()
            left[part] += 1
    return told | ({"left_out": dict(left)} if left else {})


def _directed(app: GoalRecords, goal: Goal, caller: str) -> dict[str, Any]:
    """The person's directions this work follows, the newest first, in at most half the room: where
    the work stands has the rest, and what stands beyond them is counted."""
    found = goal_opening.directed_again(goal, caller)[0]
    for most in range(len(found.handed), -1, -1):
        more = found.more + len(found.handed) - most
        told: dict[str, Any] = goal_opening.directing(
            goal_opening.Directed(found.handed[:most], more)
        )
        if _size(told) <= ROOM // 2:
            return told
    return {}


def _left(
    app: GoalRecords,
    goal: Goal,
    record: Mapping[str, Any],
    found: Mapping[str, Any],
    roads: Mapping[str, str],
) -> Iterator[_Line]:
    """What is under way, what waits for somebody and the next steps the record holds."""
    language = spoken()
    judged = False
    for one in record["tasks"]:
        if one["state"] in MOVING:
            judged |= one["kind"] == STRATEGY_JUDGE_TASK_KIND
            if one["kind"] != STRATEGY_JUDGE_TASK_KIND:
                yield "left.running", f"{step_word(one['kind'], language)}, Task {one['task_id']}"
    for one in found.get("tries", ()):
        if one["state"] in {"registered", "running"}:
            said = str(worded("goal.take.judged_now" if judged else "goal.take.no_result"))
            yield (
                "left.running" if judged else "left.next",
                said.format(name=_try_name(one)),
            )
    for road, name in roads.items():
        yield "left.waits", str(worded("goal.take.road")).format(road=name, id=short(road))
    for one in record["open_assignments"]:
        said = str(worded("goal.take.assignment"))
        yield (
            "left.waits",
            said.format(role=one["agent_role"], day=str(one["prepared_at"])[:10]),
        )
    for one in found.get("to_test", ()):
        yield "left.next", _cut(str(worded("goal.take.to_test")).format(idea=one["idea"]), _LINE)
    for choice in _open_choices(goal):
        yield "left.next", _cut(choice.text, _LINE)


def _open_choices(goal: Goal) -> Iterator[GoalStatement]:
    """The decisions its notes left open, but for the ideas, which the research holds."""
    return (s for s in goal.statements if s.disposition == "OPEN" and s.kind != "HYPOTHESIS")


def _came(app: GoalRecords, record: Mapping[str, Any], found: Mapping[str, Any]) -> Iterator[_Line]:
    """What stopped, with the reason, then what came to a result, each the newest first."""
    language, done = spoken(), []
    for one in _stopped(record):
        facts = app.task_facts(UUID(str(one["task_id"])))
        code = None if facts is None or len(facts) < 7 else facts[6]
        why = one["state"] if code is None else refusal_words(str(code)).get("detail") or code
        yield "failed", _cut(f"{step_word(one['kind'], language)}: {why}", _LINE)
    for one in reversed(found.get("tries", ())):
        if (failed := one.get("failed")) is not None or "why" in one:
            why = one["why"] if failed is None else failed["what"]
            yield "failed", _cut(f"{_try_name(one)}: {why}", _LINE)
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
    yield from (("done", one) for one in done)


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
    """The list its first try read, the last day of the prices held then and when they were read;
    and whether the workspace has published others since, None where that cannot be read. None
    before a first try."""
    held = history.opened_log()
    began = None if held is None else began_on(held[0], str(goal.goal_id))
    if began is None:
        return None
    from alphalattice.foundation.feature_engine.runtime.prices_then import (  # lazy: a take
        prices_then,
    )

    found = _read(lambda: prices_then(app.workspace, began.cutoff_us), None)
    then, now = (None, None) if found is None else (found.through, found.now_through)
    return {
        "list": began.universe,
        "through": None if then is None else then.isoformat(),
        "read_at": datetime.fromtimestamp(began.cutoff_us / 1e6).astimezone().isoformat()[:16],
        "now_through": None if now is None else now.isoformat(),
        "moved": None if found is None else found.moved,
    }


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


def _work(app: GoalRecords, goal: Goal, one: Entry) -> dict[str, Any]:
    """An open work as the list of them says it."""
    record = app.record(goal)
    found = _research(app, goal, "EXTERNAL_AUTOMATION")
    stopped = _stopped(record)
    if is_first_use(goal.declaration.kind):
        step = str(worded("goal.take.first_use"))
    elif stopped:
        name = step_word(stopped[0]["kind"], spoken())
        step = str(worded("goal.take.stopped")).format(name=name)
    else:
        left = _left(app, goal, record, found, dict(_roads(app, goal)))
        step = str(next((line for _, line in left), worded("goal.take.nothing_left")))
    return {
        "id": short(str(goal.goal_id)),
        "asked": _asked(goal, one),
        "last_worked": _day(one.moved_us),
        "app": (_worked_by(app.store.attributed(goal.goal_id)) or {}).get("app"),
        "next_step": _cut(step, _LINE),
    }


def _finished(app: GoalRecords, goal: Goal) -> dict[str, Any]:
    """A goal that ended: what it came to and the next steps of it no later one has taken up."""
    came = goal.submission
    return {
        "id": short(str(goal.goal_id)),
        "asked": _asked(goal, None),
        "ended": goal.recorded_at.astimezone().date().isoformat(),
        "came_to": _cut(came.summary if came else goal.change_reason or goal.state, _LINE),
        "open_steps": [
            {"step": one["step"], "text": _cut(one["text"], _LINE)}
            for one in goal_opening.open_steps(str(goal.goal_id), came)
        ],
    }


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


__all__ = ["ROOM", "WORKS", "ended", "named", "offered", "stands", "unnamed", "which"]
