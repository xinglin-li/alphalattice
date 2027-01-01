"""When a Codex session is told of an event: once, in its turn or by a wake.

A session that waits in its turn reads its Task's end from the Host's own answer. A wake queued at
that same event would open another turn after the session's last answer, for news it already had.
So a wake goes out only to a session that has asked the Host nothing for `QUIET_SECONDS`; to one
at work it is held, until the session reads the event or falls silent. This module keeps when each
session last asked and says which events an answer tells; the activity sends or settles the wakes.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime, timedelta
from threading import Lock
from typing import Any, Final, NamedTuple

from alphalattice.control.task_control.contracts import TaskLifecycle
from alphalattice.interface.local_application.activity import returned_task_id
from alphalattice.interface.local_application.cli_contract import (
    TASK_STATE_FIELDS,
    WAIT_EXITS,
    outcome_of,
)
from alphalattice.kernel.execution import Timers

QUIET_SECONDS: Final = 60.0
"""A session that has asked the Host nothing for this long is taken to have ended its turn."""
READ_IN_ITS_TURN: Final = "READ_IN_ITS_TURN"
"""Why a wake was not sent: its session read the event itself."""
FLOW_OVER: Final = "FLOW_OVER"
"""Why a wake was not sent: the first use its Task belongs to is over."""


_LIFECYCLES: Final = frozenset(state.value for state in TaskLifecycle)


def event_of(lifecycle: str) -> str | None:
    """The event a Task's lifecycle is to the session that waits on it; none while it moves."""
    if (waits := WAIT_EXITS.get(lifecycle)) is not None:
        return waits
    return "ENDED" if outcome_of({"lifecycle": lifecycle}) != "PENDING" else None


class RoadWake(NamedTuple):
    """A road's wake, from its answer until it is sent or its session read that answer."""

    thread: str
    line: str
    checkpoint: int | None
    """The checkpoint the line tells of; none for the road's end."""
    goal: str | None
    held: bool = False
    """Whether the road's ledger holds it, for a Host that stops before it is decided."""
    vendor: str | None = None


class Told(NamedTuple):
    """What one answer tells its session."""

    tasks: dict[str, str]
    """Each Task at an event, by its id, with the lifecycle the answer names."""
    offered: dict[str, frozenset[str]]
    """The answer's own Task while it moves, with the requests the answer offers on it."""
    road: tuple[str, int | None] | None
    """A road at its answer, with the checkpoint it names; none for its end."""


def told_by(answer: Mapping[str, Any]) -> Told | None:
    """The events an answer tells its session: a Task's own read, a list of Tasks, or a road's
    checkpoint or end. None when it tells none."""
    listed = answer.get("tasks")
    rows = [answer, *(listed.values() if isinstance(listed, Mapping) else ())]
    tasks: dict[str, str] = {}
    for row in rows:
        if not isinstance(row, Mapping) or (task := returned_task_id(row)) is None:
            continue
        named = (row.get(field) for field in TASK_STATE_FIELDS)
        state = next((value for value in named if value in _LIFECYCLES), None)
        if state is not None and event_of(state) is not None:
            tasks[task] = state
    offered: dict[str, frozenset[str]] = {}
    requests, moving = answer.get("next_requests"), returned_task_id(answer)
    if moving is not None and moving not in tasks and isinstance(requests, Mapping):
        offered[moving] = frozenset(requests)
    road = None
    if isinstance(road_id := answer.get("road_id"), str) and "road" in answer:
        seq = answer.get("checkpoint_seq")
        if seq is not None or answer.get("status") == "ENDED":
            road = (road_id, seq)
    return Told(tasks, offered, road) if tasks or offered or road else None


class SessionsAtWork:
    """When each Codex session last asked the Host, and the one timer its held wakes wait on.

    A session not heard since this Host started counts from the start: the Host may have been
    restarted by a session in the middle of its turn.
    """

    def __init__(
        self, clock: Callable[[], datetime], timers: Timers, decide: Callable[[], None]
    ) -> None:
        """`decide` runs once at each due time and looks at every held wake again."""
        self._clock = clock
        self._timer = timers.job("codex-wake", clock, decide)
        self._started = clock()
        self._asked: dict[tuple[str | None, str], datetime] = {}
        self._asking: Counter[tuple[str | None, str]] = Counter()
        self._lock = Lock()

    @contextmanager
    def asking(self, thread: tuple[str | None, str]) -> Iterator[None]:
        """One request of the session, from its arrival until its answer is sent."""
        with self._lock:
            self._asking[thread] += 1
        try:
            yield
        finally:
            with self._lock:
                self._asking[thread] -= 1
                if not self._asking[thread]:
                    del self._asking[thread]
                self._asked[thread] = self._clock()

    def worked(self, thread: tuple[str | None, str]) -> None:
        """A helper of this session answered its road: the session is at work, though its own
        thread asked nothing."""
        with self._lock:
            self._asked[thread] = self._clock()

    def silent(self, thread: tuple[str | None, str]) -> bool:
        """Whether the session has asked nothing for `QUIET_SECONDS`; while it has not, the timer
        is armed for when it could have."""
        with self._lock:
            now = self._clock()
            last = now if thread in self._asking else self._asked.get(thread, self._started)
            # A clock set back leaves a last request in the future: it counts as just made.
            last = min(last, now)
            due = last + timedelta(seconds=QUIET_SECONDS)
            if due <= now:
                return True
            if self._timer.due is None or due < self._timer.due:
                self._timer.arm(due)
            return False

    def close(self) -> None:
        """Wake nothing more."""
        self._timer.arm(None)
