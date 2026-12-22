"""The fault table: which fault meets which stage of a first use and a Daily, and each case's grade.

A lane walks one workspace from empty through its Dailies on a served offline Host, with one fault
at each stage it lists, and its reader sends only what the answers print. A case holds when its
fault acted inside its stage, no printed command was refused after it, and the walk it is part of
published positions with no Task left blocked.
"""

import json
import sqlite3
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

import yaml

FAULTS = (
    "host_killed",
    "worker_killed",
    "late_exit",
    "late_answer",
    "rate_limited",
    "write_refused",
    "book_too_short",
    "no_other_package",
)
DAILY = "daily_update"
ENDED_WELL = frozenset({"SUCCEEDED", "CANCELLED"})
RECOVERED = frozenset({"SUCCESSOR_SUCCEEDED", "INCIDENT_RESOLVED"})
"""What the product's own recovery read says of a stopped Task whose work was carried on."""
_TASKS = """
select json_group_array(json(record) order by place) from (
  select admission_sequence as place, json_object(
    'task', json(record_json),
    'began', (select min(recorded_us) from event
              where type = 'execution.started' and subject_id = task_id),
    'saved', (select max(recorded_us) from event
              where type = 'task.saved' and subject_id = task_id)) as record
  from task)
"""


@dataclass(frozen=True)
class Stage:
    """One stage of the road: the Task kind that does it (its `nth` on this workspace, when the
    road starts several), the operation whose request starts it, whether it `fits` models on the
    recorded set and, for a stage no offline road passes, the refusal it always `stops_at`."""

    task: str
    operation: str
    nth: int | None = None
    fits: bool = False
    stops_at: str | None = None


@dataclass(frozen=True)
class Case:
    """A fault set in a stage, `inside` one of the Task's own stages when it names one."""

    fault: str
    stage: str
    inside: str | None = None

    @property
    def id(self) -> str:
        """The case's name in the grade."""
        return "/".join(part for part in (self.fault, self.stage, self.inside) if part)


@dataclass(frozen=True)
class FaultTable:
    """The stages, the lanes that walk them, the pairs left out and what the product still owes."""

    stages: dict[str, Stage]
    lanes: dict[str, tuple[Case, ...]]
    left_out: dict[tuple[str, str], str]
    still_owed: dict[str, frozenset[str]]
    by_timing: frozenset[str]
    """The owed codes a walk may miss, where its work happened to end sooner."""


def load(text: str) -> FaultTable:
    """The table in `text`, refused by name when a pair is neither walked nor left out, or both."""
    raw = yaml.safe_load(text)
    if raw.get("version") != 1:
        raise ValueError(f"fault_table.version_unknown: {raw.get('version')}")
    stages = {name: Stage(**row) for name, row in raw["stages"].items()}
    lanes = {name: tuple(Case(**row) for row in rows) for name, rows in raw["lanes"].items()}
    left_out = {
        (fault, stage): row["reason"]
        for row in raw["left_out"]
        for fault in row["faults"]
        for stage in row["stages"]
    }
    walked = {(case.fault, case.stage) for cases in lanes.values() for case in cases}
    pairs = {(fault, stage) for fault in FAULTS for stage in stages}
    for name, wrong in (
        ("pair_unknown", (walked | left_out.keys()) - pairs),
        ("pair_unnamed", pairs - walked - left_out.keys()),
        ("pair_walked_and_left_out", walked & left_out.keys()),
    ):
        if wrong:
            raise ValueError(f"fault_table.{name}: {sorted(wrong)}")
    owed = {row["code"]: frozenset(row["lanes"]) for row in raw["still_owed"]}
    by_timing = frozenset(row["code"] for row in raw["still_owed"] if row.get("by_timing"))
    return FaultTable(stages, lanes, left_out, owed, by_timing)


def read_tasks(log: sqlite3.Connection) -> list[dict[str, Any]]:
    """Each Task's record in admission order, from a served Host's log its caller opened, with
    when it `ran`: its first start and its end by the machine's clock, either still ahead of a
    Task that has not come to it."""
    (kept,) = log.execute(_TASKS).fetchone()
    ahead = float("inf")

    def ran(began: int | None, saved: int, lifecycle: str) -> tuple[float, float]:
        return (began / 1e6 if began else ahead, ahead if lifecycle == "RUNNING" else saved / 1e6)

    return [
        {**row["task"], "ran": ran(row["began"], row["saved"], row["task"]["lifecycle"])}
        for row in json.loads(kept)
    ]


def grade(table: FaultTable, lane: str, facts: dict[str, Any]) -> dict[str, Any]:
    """Each case of `lane` and the walk's own end, with every reason that failed it.

    `facts` holds `acted` (case id to where its fault acted), `refused` (each command sent that an
    answer refused, and each act of the reader's own that no answer offered: its code, its line and
    the case last acted before it, None before any), `published` (each walk's verdict: the first
    use's, then each Daily's) and `tasks` (each Task's end, in admission order). A code under the
    table's `still_owed` is owed by the product: it is reported and holds no case, and a lane that
    no longer meets it fails until its row goes, unless the row says timing decides it."""
    owed = {code for code, lanes in table.still_owed.items() if lane in lanes}
    ends = {stage.stops_at: stage.task for stage in table.stages.values() if stage.stops_at}
    passed = owed | ends.keys()
    strays = [*facts["refused"], *left_behind(facts["tasks"], ends)]
    named = [(row, {row["code"], row["code"].partition(":")[0]}) for row in strays]
    refused = [row for row, codes in named if not codes & passed]
    met = {code for _, codes in named for code in codes}
    cases = {}
    for case in table.lanes[lane]:
        reasons = [] if case.id in facts["acted"] else ["fault_table.fault_not_met"]
        reasons += [
            f"fault_table.road_not_as_printed: {row['code']}"
            for row in refused
            if row["after"] == case.id
        ]
        cases[case.id] = reasons
    walk = [
        f"fault_table.no_positions: {name} {verdict}"
        for name, verdict in facts["published"].items()
        if verdict != "POSITIONS"
    ]
    dailies = sum(case.stage == DAILY for case in table.lanes[lane])
    if len(facts["published"]) != 1 + dailies:
        walk.append(f"fault_table.walk_unfinished: {len(facts['published'])} of {1 + dailies}")
    walk += [
        f"fault_table.road_not_as_printed: {row['code']}" for row in refused if row["after"] is None
    ]
    walk += [f"fault_table.no_longer_owed: {code}" for code in sorted(owed - met - table.by_timing)]
    held = not walk and not any(cases.values())
    return {"lane": lane, "held": held, "cases": cases, "walk": walk}


def left_behind(tasks: Iterable[dict[str, Any]], ends: Mapping[str, str]) -> list[dict[str, Any]]:
    """Each Task that stopped and that the product does not read as carried on, by its own
    recovery; never one that stopped where its stage `ends` offline by rule."""
    return [
        {"code": f"walk.task_left:{task['task_kind']} {task['lifecycle']}", "after": None}
        for task in tasks
        if task["lifecycle"] not in ENDED_WELL
        and task["resolution"] not in RECOVERED
        and ends.get(str(task["failure_code"]).partition(":")[0]) != task["task_kind"]
    ]
