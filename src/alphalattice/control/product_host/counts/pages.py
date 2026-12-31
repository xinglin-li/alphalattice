"""How the agents' work went, for the Workbench's two pages of counts: each tool's calls beside the
shelf of plugins, and the works beside the record. The calls are the log's (`data_layer.calls`), the
works the record's; only what an agent called is counted, never a person's press or a script's."""

from __future__ import annotations

from bisect import bisect_right
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import date, datetime, time, timedelta
from operator import itemgetter
from statistics import median
from typing import TYPE_CHECKING, Any, Final
from uuid import UUID

from alphalattice.capabilities.domain_contracts.environment import package_versions
from alphalattice.control.product_host.composition.local_web_query import (
    _optional,
    days_of,
    moment,
)
from alphalattice.control.product_host.composition.plain_refusals import refused
from alphalattice.control.product_host.composition.task_kinds import STRATEGY_ACTIVATION_TASK_KIND
from alphalattice.control.product_host.goals.standing import stands, works_held
from alphalattice.control.product_host.strategies.started import StartedFile, started_files
from alphalattice.foundation.data_layer import calls
from alphalattice.foundation.data_layer.history_entries import (
    KINDS,
    goal_spans,
    tasks_of,
    tried_for,
)
from alphalattice.foundation.data_layer.history_runtime import opened_log
from alphalattice.interface.local_application.cli_contract import (
    EXIT_CODES,
    command_table,
    error_projection,
    refusal_says,
)
from alphalattice.interface.local_application.native_bridge import usage_reading
from alphalattice.interface.local_application.record_report import spoken, why_said
from alphalattice.interface.local_application.tool_shelf import shelf_tools
from alphalattice.interface.local_application.web import LocalWebError

if TYPE_CHECKING:
    from alphalattice.control.product_host.composition.portfolio_operations_core import (
        _PortfolioOperationsCore,
    )
    from alphalattice.foundation.data_layer.calls import Call, Counted, Went
    from alphalattice.foundation.data_layer.history_entries import Entry
    from alphalattice.foundation.data_layer.log import HostLog

SPANS: Final[Mapping[str, int | None]] = {"7": 7, "28": 28, "all": None}
"""The days a page may ask for, today among them."""
ENOUGH: Final = 5
"""The works from which a middle is told and a trend drawn; fewer are named one by one."""
_ENDS: Final[Mapping[int, Went]] = {
    EXIT_CODES["OK"]: "answered",
    EXIT_CODES["INVALID_INPUT"]: "refused",
    EXIT_CODES["REFUSED"]: "refused",
}
OTHERS: Final = "others"
"""The row of the commands no tool of the shelf has."""


class _Span:
    """The days asked for, on the reader's own clock."""

    def __init__(self, host: _PortfolioOperationsCore, query: Mapping[str, list[str]]) -> None:
        asked = _optional(query, "span") or "28"
        if asked not in SPANS:
            raise LocalWebError("local_web.query_parameter_invalid:span")
        self.days = days_of(query)
        now = host.goals.clock()
        self.now_us = round(now.timestamp() * 1e6)
        self.today = now.astimezone(self.days.zone).date()
        length = SPANS[asked]
        self.first = None if length is None else self.today - timedelta(days=length - 1)
        begun = self.first and datetime.combine(self.first, time(), self.days.zone)
        self.since_us = 0 if begun is None else round(begun.timestamp() * 1e6)

    def all(self, held: Iterable[int]) -> list[date]:
        """Every day of the span, from the first that holds something where none is named."""
        first = self.first or min((self.days.of(at) for at in held), default=self.today)
        return [first + timedelta(days=n) for n in range((self.today - first).days + 1)]


class _Works:
    """The agents' calls of a span, and the work each was made for: the goal its own record names,
    else the last one its session was under when the call began, unless that goal had been closed.
    Any other call is of no work."""

    def __init__(self, log: HostLog, workspace: str, since_us: int) -> None:
        """Read the calls that began from a moment on, and what a session that called before it was
        under then."""
        self.goals = goal_spans(log, workspace)
        found = calls.read(log, workspace, since_us, _ENDS, EXIT_CODES["PENDING"])
        self.made = [one for one in found if one.by == "agent"]
        self._under: dict[str, list[tuple[int, str]]] = defaultdict(list)
        unsure = set()
        for one in sorted(self.made, key=lambda one: one.began_us):
            if one.session and one.goal in self.goals:
                self._under[one.session].append((one.began_us, one.goal))
            elif one.session and one.session not in self._under:
                unsure.add(one.session)
        for session, goal in calls.under(log, workspace, since_us, unsure).items():
            if goal in self.goals:
                self._under[session].insert(0, (0, goal))

    def of(self, call: Call) -> str | None:
        """The goal of a call; None where it is of no work."""
        if call.goal in self.goals:
            return call.goal
        held = self._under.get(call.session or "", [])
        before = bisect_right(held, call.began_us, key=itemgetter(0))
        if not before:
            return None
        goal = held[before - 1][1]
        closed_us = self.goals[goal][1]
        return goal if closed_us is None or call.began_us <= closed_us else None


def _category(code: str) -> str | None:
    """What kind of refusal this code is, by the register of refusals."""
    held: Mapping[str, Any] = error_projection({"failure_code": code}).get("error_info") or {}
    return held.get("category")


def _counted(found: Counted) -> dict[str, Any]:
    held = found._asdict()
    return held | {"last_at": _moment(held.pop("last_us"))}


def _moment(at_us: int | None) -> str | None:
    return None if at_us is None else moment(at_us)


def read_tool_counts(
    host: _PortfolioOperationsCore, query: Mapping[str, list[str]]
) -> dict[str, Any]:
    """How the calls of each tool went over the days asked for, the most used first; or of the one
    named (`tool`), a day at a time, with why it refused and where each reason was met last."""
    if set(query) - {"span", "tz", "tool"}:
        raise LocalWebError("workbench.query_field_unknown")
    span, tool = _Span(host, query), _optional(query, "tool")
    if (opened := opened_log()) is None:
        return refused("experience.history_unavailable")
    log, workspace = opened
    shelf, language = shelf_tools(), spoken()
    of = {command: one.id for one in shelf for command in one.commands}
    if tool is not None and tool not in {*of.values(), OTHERS}:
        raise LocalWebError("local_web.query_parameter_invalid:tool")
    works = _Works(log, workspace, span.since_us)
    made, after = works.made, calls.passed_after(works.made, works.of)

    def count(some: Iterable[Call]) -> dict[str, Any]:
        return _counted(calls.count(some, _category, after))

    held: dict[str, list[Call]] = defaultdict(list)
    for one in made:
        held[of.get(one.command, OTHERS)].append(one)
    answer: dict[str, Any] = {
        "status": "TOOL_COUNTS",
        "first": span.all(one.began_us for one in made)[0].isoformat(),
        "last": span.today.isoformat(),
    }
    named = {
        one.id: {"name": getattr(one.name, language), "glyph": one.shelf.glyph} for one in shelf
    }
    if tool is not None:
        mine = held[tool]
        counted = count(mine)
        return answer | {
            "id": tool,
            **named.get(tool, {}),
            "counted": counted,
            "days": _by_day(span, mine) if counted["asked"] >= calls.ENOUGH else [],
            "reasons": _reasons(mine, works, after),
            "versions": _versions(log, span, mine, count),
        }
    rows = [{"id": one, **named.get(one, {}), "counted": count(held[one])} for one in held]
    rows.sort(key=lambda row: (row["id"] == OTHERS, -row["counted"]["asked"], str(row["id"])))
    return answer | {
        "counted": count(made),
        "tools": rows,
        "unused": [one["name"] for id, one in named.items() if id not in held],
    }


def _by_day(span: _Span, made: Sequence[Call]) -> list[dict[str, object]]:
    """How the calls that began on each day went, those that have their result."""
    went: dict[date, Counter[str]] = defaultdict(Counter)
    for one in made:
        went[span.days.of(one.began_us)][one.went] += 1
    ways = ("answered", "refused", "unanswered")
    return [
        {"date": day.isoformat(), "counts": {way: went[day][way] for way in ways}}
        for day in span.all(one.began_us for one in made)
    ]


def _reasons(made: Iterable[Call], works: _Works, after: Mapping[str, str]) -> list[dict[str, Any]]:
    """Why each step was refused, the most frequent first, with the call each reason was met at
    last, and how many calls passed that a refusal for this reason stood last before. A step is a
    registered operation; the commands that have none stand together, and so do the reasons of a
    step that have no words, whose codes the opened step alone names."""
    passed, operations = set(after.values()), command_table()["commands"]
    met: dict[tuple[str | None, str | None, str], list[Call]] = defaultdict(list)
    for one in made:
        if one.went == "refused":
            operation = next(iter(operations.get(one.command, ())), None)
            says = None if one.code is None else refusal_says(one.code)
            met[operation, says, calls.refusal(one.code, _category)].append(one)
    return [
        {
            "operation": operation,
            "kind": kind,
            "says": says,
            "times": len(found),
            "retried": sum(one.span in passed for one in found),
            "work": works.of(found[-1]),
            "step": found[-1].span,
            "at": _moment(found[-1].ended_us),
        }
        for (operation, says, kind), found in sorted(
            met.items(), key=lambda held: (-len(held[1]), held[0][0] or "~", held[0][1] or "~")
        )
    ]


def _versions(
    log: HostLog, span: _Span, made: Iterable[Call], count: Callable[[Iterable[Call]], Any]
) -> list[dict[str, object]]:
    """The same counts by the version that answered, the newest first; nothing where one version
    answered them all."""
    ((_, own),) = package_versions(("alphalattice",))
    known = calls.Versions(log, (span.now_us, str(own)))
    by: dict[str | None, list[Call]] = {}
    for one in reversed(list(made)):
        by.setdefault(known.of(one), []).append(one)
    if len(by.keys() - {None}) < 2:
        return []
    return [{"version": version, "counted": count(some)} for version, some in by.items()]


def read_work_counts(
    host: _PortfolioOperationsCore, query: Mapping[str, list[str]]
) -> dict[str, Any]:
    """How the works went over the days asked for: those finished a day by kind, how long one took,
    what stopped and why, what the agents' apps used, the calls refused in each work in their
    order, and the tries behind each strategy that stands."""
    if set(query) - {"span", "tz"}:
        raise LocalWebError("workbench.query_field_unknown")
    span = _Span(host, query)
    if (opened := opened_log()) is None:
        return refused("experience.history_unavailable")
    log, workspace = opened
    page = works_held(log, workspace, told=False)
    stood = {one.subject: stands(one, host.goal_ends) for one in page.entries}
    ended = sorted(
        (
            (one.ended_us or one.moved_us, one)  # nobody closes the work of a session's own
            for one in page.entries
            if stood[one.subject][0] == "finished"
        ),
        key=lambda held: held[0],
    )
    finished = [(at, one) for at, one in ended if at >= span.since_us]
    begun = min((one.opened_us for _, one in finished if one.source == "goal"), default=None)
    works = _Works(log, workspace, min(span.since_us, begun or span.since_us))
    of: dict[str | None, list[Call]] = defaultdict(list)
    for call in works.made:
        of[works.of(call)].append(call)
    worked = [(at, one) for at, one in finished if one.subject in of]
    rows, middle = _refused_in(worked, of), None
    if len(rows) >= ENOUGH and sum(one["asked"] for one in rows) >= calls.ENOUGH:
        middle = median(one["refused"] for one in rows)
    else:  # few enough to be named: only what is shown is read by its name
        from ..composition.record_operations import listed_title  # lazy: the names of a few works

        for row, (_, one) in zip(rows, worked, strict=True):
            row["title"] = listed_title(host, log, page, one)
        rows.sort(key=lambda one: -one["refused"])
    alone = [one for one in of.get(None, ()) if one.began_us >= span.since_us]
    return {
        "status": "WORK_COUNTS",
        "first": span.all(at for at, _ in finished)[0].isoformat(),
        "last": span.today.isoformat(),
        "finished": len(finished),
        "days": _finished_by_day(span, finished) if len(finished) >= ENOUGH else [],
        "took": _took(finished),
        "stopped": _stopped(span, page.entries, stood),
        "usage": _usage(host, log, workspace, [one.subject for _, one in finished]),
        "refused": {
            "works": rows,
            "middle": middle,
            "alone": {
                "asked": len(alone),
                "refused": sum(one.went == "refused" for one in alone),
            },
        },
        "tries": _tries_behind(host, log, workspace, page.entries),
    }


def _finished_by_day(span: _Span, finished: Sequence[tuple[int, Entry]]) -> list[dict[str, object]]:
    done: dict[date, Counter[str]] = defaultdict(Counter)
    for at, one in finished:
        done[span.days.of(at)][one.kind] += 1
    return [
        {"date": day.isoformat(), "counts": {kind: done[day][kind] for kind in KINDS}}
        for day in span.all(at for at, _ in finished)
    ]


def _took(finished: Sequence[tuple[int, Entry]]) -> list[dict[str, object]]:
    """The seconds from a work's question to its end, the middle of each kind's; None of a kind too
    few of which were finished."""
    by: dict[str, list[float]] = defaultdict(list)
    for at, one in finished:
        by[one.kind].append(max(0, at - one.opened_us) / 1e6)
    return [
        {"kind": kind, "works": len(by[kind]), "middle": _middle(by[kind])}
        for kind in KINDS
        if kind in by
    ]


def _middle(values: Sequence[float]) -> float | None:
    return median(values) if len(values) >= ENOUGH else None


def _stopped(
    span: _Span,
    works: Iterable[Entry],
    stood: Mapping[str, tuple[str, str | None, str | None]],
) -> list[dict[str, object]]:
    """The works that stopped or were given up, by why, the most frequent reason first."""
    met: dict[tuple[str, str | None, str | None], list[Entry]] = defaultdict(list)
    for one in works:
        state, code, _ = stood[one.subject]
        if state in {"stopped", "dropped"} and one.moved_us >= span.since_us:
            # why one was given up is somebody's own words, which its own page alone has
            why = why_said(
                {"state": state, "reason_code": code, "reason": None}, one.source, spoken()
            )
            met[state, code, why].append(one)
    return [
        {
            "state": state,
            "code": code,
            "says": why,
            "works": [one.subject for one in sorted(found, key=lambda one: -one.moved_us)],
        }
        for (state, code, why), found in sorted(met.items(), key=lambda held: -len(held[1]))
    ]


def _usage(
    host: _PortfolioOperationsCore, log: HostLog, workspace: str, works: Iterable[str]
) -> dict[str, object]:
    """What the sessions that did these works used, by model; nothing where the person has not let
    the Host read it."""
    if not usage_reading(host.workspace_session.workspace):
        return {"read": False, "models": []}
    return {"read": True, "models": [one._asdict() for one in calls.used(log, workspace, works)]}


def _refused_in(
    worked: Iterable[tuple[int, Entry]], made: Mapping[str | None, Sequence[Call]]
) -> list[dict[str, Any]]:
    """The calls refused in each finished work, in the order they ended."""
    return [
        {
            "id": one.subject,
            "kind": one.kind,
            "at": moment(at),
            "asked": len(made[one.subject]),
            "refused": sum(call.went == "refused" for call in made[one.subject]),
        }
        for at, one in worked
    ]


def _tries_behind(
    host: _PortfolioOperationsCore, log: HostLog, workspace: str, works: Iterable[Entry]
) -> list[dict[str, object]]:
    """For each strategy file that stands, the tries its research had made by the one it came from,
    that one among them."""
    held = {one.subject: [tried.trial for tried in one.tries] for one in works}
    rows: list[dict[str, object]] = []
    for one in _started(host, tasks_of(log, workspace, STRATEGY_ACTIVATION_TASK_KIND)):
        if (found := tried_for(log, workspace, one.trial)) is None:
            continue
        work, _ = found
        tried = held.get(work, [])
        rows.append(
            {
                "key": one.trial,
                "name": one.name,
                "work": work,
                "tries": tried.index(one.trial) + 1 if one.trial in tried else 1,
            }
        )
    return rows


def _started(host: _PortfolioOperationsCore, tasks: Iterable[str]) -> list[StartedFile]:
    """The strategy files these Tasks put to work, each by its newest start, the newest first."""
    registry = host.workspace_session.task_control_registry
    found = started_files(registry, [registry.task(UUID(one)) for one in tasks]).values()
    newest = {one.trial: one for one in sorted(found, key=lambda one: one.at)}
    return list(reversed(newest.values()))


__all__ = ["OTHERS", "SPANS", "read_tool_counts", "read_work_counts"]
