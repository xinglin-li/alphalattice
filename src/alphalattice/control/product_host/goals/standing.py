"""Which works of a workspace the record's list holds, and how each stands, as the log alone has
it: what every page that names a work or counts them asks first."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final, Protocol

from alphalattice.control.product_host.composition.task_kinds import PORTFOLIO_UPDATE_TASK_KIND
from alphalattice.control.product_host.publication.goals import opened_by_host
from alphalattice.foundation.data_layer.history_entries import (
    Entry,
    EntryPage,
    EntryTask,
    entries,
)
from alphalattice.interface.local_application.cli_contract import refusal_words, worded
from alphalattice.interface.local_application.web import DEFAULT_IDLE_TIMEOUT_SECONDS
from alphalattice.kernel.clock import wall_time_ns

if TYPE_CHECKING:
    from alphalattice.foundation.data_layer.log import HostLog

_STANDING: Final = {
    "requested": "running",
    "registered": "running",
    "running": "running",
    "waiting": "running",
    "completed": "finished",
    "failed": "stopped",
    "cancelled": "dropped",
    "done": "finished",
    "dropped": "dropped",
}
"""How an entry stands, from its state on the log; a goal's is `done` or `dropped` at its end."""
_HELD_UP: Final = frozenset({"BLOCKED", "RECOVERY_REQUIRED"})
"""A Task that goes on only by a command."""
_TASK_ENDS: Final = frozenset({"SUCCEEDED", "CANCELLED"})
_QUIET_US: Final = DEFAULT_IDLE_TIMEOUT_SECONDS * 1_000_000
"""How long after its last move a goal with no Task running is still worked on: as long as this
Host waits for more work before it stops."""


class Ends(Protocol):
    """What a Host knows of the goals' own records it has read."""

    def waits(self, goal_id: str) -> bool:
        """Whether this goal's own record is still to be read."""
        ...

    def refused(self, goal_id: str) -> str | None:
        """Why this goal's own record cannot be read, by its code; None where it can."""
        ...


def is_listed(title: str | None, did: bool) -> bool:
    """The one rule of which goals the list, its counts, its days and its search hold: every one,
    but one that the Host opened by itself for a session only where something was done under it.
    What a session only planned, looked at or asked another for is no work: the day it asked for
    stands once, as itself, with what its review found. By its id it is found all the same."""
    return bool(did) or not opened_by_host(title)


def works_held(log: HostLog, workspace: str, *, told: bool = True) -> EntryPage:
    """Every work the list holds, the last moved first, as the log alone has it; for one who only
    counts them, not `told`, without the words of any."""
    return entries(log, holds=is_listed, workspace=workspace, told=told)


def goals_listed(log: HostLog, workspace: str) -> tuple[Entry, ...]:
    """Every goal the list holds, the last moved first."""
    return tuple(one for one in works_held(log, workspace).entries if one.source == "goal")


def listed_works(log: HostLog, workspace: str) -> frozenset[str]:
    """The ids of every work the list holds."""
    return frozenset(one.subject for one in works_held(log, workspace, told=False).entries)


def of_the_host(entry: Entry) -> bool:
    """Whether the Host opened it by itself for a session, so that nobody asked it by a question."""
    return entry.source == "goal" and opened_by_host(entry.title)


def delivered(day: EntryTask | None) -> bool:
    """Whether an update brought the strategies up to a date, whose report is that day's; a saved
    book's own update has none."""
    if day is None or day.lifecycle != "SUCCEEDED":
        return False
    return day.kind != PORTFOLIO_UPDATE_TASK_KIND


def stands(entry: Entry, ends: Ends | None) -> tuple[str, str | None, str | None]:
    """How an entry stands, and, where it stopped, was dropped or cannot be read, the code and the
    words of why. A goal whose own record this Host has not read yet is never said to have
    ended or to go on."""
    if entry.source == "goal" and entry.state is None and ends is not None:
        if (lost := ends.refused(entry.subject)) is not None:
            return "unreadable", *why_of(lost)
        if ends.waits(entry.subject):
            return "reading", None, None
    standing = _STANDING[entry.state or "running"]
    if standing == "running" and entry.task and entry.task.lifecycle in _HELD_UP:
        standing = "stopped"
    if standing == "running" and entry.source == "goal":
        # nobody closes what the Host opened for a session: it ends with its update or its work
        if of_the_host(entry):
            standing = "finished" if delivered(entry.day) or _left(entry) else standing
        elif _left(entry):
            standing = "open"
    if entry.source == "goal" and standing == "dropped":
        return standing, "goal.abandoned", entry.came
    if standing == "dropped":
        code = entry.task.failure_code if entry.task else None
        known = None if code is None else refusal_words(code).get("detail")
        return standing, code, str(known or worded("record.cancelled"))
    failed = entry.task.failure_code if standing == "stopped" and entry.task else None
    return standing, *why_of(failed)


def _left(entry: Entry) -> bool:
    """Whether nothing works on a goal that nobody closed: no Task of it runs, and nothing of it
    moved for as long as the Host waits."""
    runs = entry.task is not None and entry.task.lifecycle not in _TASK_ENDS
    return not runs and wall_time_ns() // 1000 - entry.moved_us > _QUIET_US


def why_of(code: str | None) -> tuple[str | None, str | None]:
    """A code and the words it has; none where the record names none."""
    return code, None if code is None else str(refusal_words(code).get("detail") or code)


__all__ = [
    "Ends",
    "delivered",
    "goals_listed",
    "is_listed",
    "listed_works",
    "of_the_host",
    "stands",
    "why_of",
    "works_held",
]
