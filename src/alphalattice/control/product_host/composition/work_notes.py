"""What is known of a work only while it happens, written behind the Host's answers: the word a
day came to, and that a work was opened in the Workbench.

One worker writes both once the Host is idle, so no page waits for a write, and it starts once a
page was shown or a Task moved, so a Host's first answer waits for no worker. A day's word is read
when its review is published, or when its committee closes if one sat; the days whose word an
earlier release left unsaid are read the same way, one at a time.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Mapping
from datetime import datetime
from threading import Event, Lock
from typing import TYPE_CHECKING, Any, NamedTuple, Protocol

from alphalattice.foundation.data_layer.history_runtime import opened_log
from alphalattice.foundation.data_layer.history_work_facts import conclude, open_work, unconcluded

from ..maintenance.signals import MaintenanceBackgroundHost, MaintenanceWakeController

if TYPE_CHECKING:
    from alphalattice.foundation.data_layer.log import HostLog
    from alphalattice.kernel.execution import Timers


class DayWord(NamedTuple):
    """What a published review says a day came to."""

    task: str
    """The day's update."""
    verdict: Mapping[str, Any] | None
    """Its `word`, `slots` and `tone`; None while its committee sits."""
    closes_at: datetime | None = None
    """When that committee closes at the latest."""


class _Idle(Protocol):
    @property
    def clock(self) -> Any: ...
    def foreground_idle(self) -> bool: ...
    def watch_foreground_idle(self, wake: Any, /) -> None: ...


class _Host(Protocol):
    @property
    def dispatcher(self) -> _Idle: ...
    def day_word(self, review: str) -> DayWord | None: ...


class WorkNotes:
    """The Host's one writer of what no record can say later."""

    def __init__(self, host: _Host, timers: Timers) -> None:
        """Bind the Host's idle wake and its reviews; nothing is written before `start`."""
        self._host, self._timers = host, timers
        self._starting = Lock()
        self._stopping = Event()
        self._begun = self._owes = False
        self._opened: deque[str] = deque()
        self._stands: set[str] = set()
        """The works this Host knows stand as opened, and the reviews it could not read."""
        self._wake = MaintenanceWakeController()
        self._worker: MaintenanceBackgroundHost | None = None

    def start(self) -> None:
        """Watch for the Host's idle moments; the first that owes something starts the worker."""
        self._host.dispatcher.watch_foreground_idle(self.idle)

    def idle(self) -> None:
        """Take a turn now where something is owed: the Host's idle signal."""
        if self._owes and self._working():
            self._wake.set_next_due(self._host.dispatcher.clock())
            self._wake.event.set()

    def _working(self) -> bool:
        """Whether the worker stands, started by the first turn that is owed; none starts once
        the Host stops."""
        with self._starting:
            if self._worker is None and not self._stopping.is_set():
                self._worker = MaintenanceBackgroundHost(
                    wake=self._wake,
                    run_once=self.write,
                    clock=self._host.dispatcher.clock,
                    timers=self._timers,
                    name="work-notes",
                )
                self._worker.start()
            return not self._stopping.is_set()

    def owe(self) -> None:
        """Have the days read again at the next idle moment: a Task or a committee moved."""
        self._owes = True

    def shown(self, answer: dict[str, object]) -> dict[str, object]:
        """The answer of a Workbench page as it is, its work noted as opened: an entry's own, or
        the one a day's positions or its review belong to. The first page a Host shows has the
        days read whose word is still unsaid."""
        if not self._begun:
            self._begun = self._owes = True
        selector = answer.get("selector")
        work = selector.get("update_task_id") if isinstance(selector, dict) else None
        if answer.get("status") == "RECORD_ENTRY":
            work = answer["id"]
        if work is not None and str(work) not in self._stands:
            self._opened.append(str(work))
            self._owes = True
        return answer

    def write(self) -> None:
        """Write each opening, then each day's word, until the Host has other work; what is left
        waits for its next idle moment, and an open committee for its close."""
        self._wake.set_next_due(None)
        self._owes = False
        try:
            done = self._write()
        except Exception:
            self._owes = True
            raise
        if not done:
            self._owes = True
            if self._available():
                self.idle()

    def close(self, timeout: float | None) -> bool:
        """Stop after the note at hand; whether the worker has ended within `timeout`."""
        with self._starting:
            self._stopping.set()
        return self._worker is None or self._worker.close(timeout=timeout)

    def _available(self) -> bool:
        return not self._stopping.is_set() and self._host.dispatcher.foreground_idle()

    def _note_openings(self, log: HostLog, workspace: str) -> None:
        """Each opening once; one the log is too busy for is dropped, and the next is noted."""
        while self._opened:
            work = self._opened.popleft()
            if work not in self._stands and open_work(log, workspace, work):
                self._stands.add(work)

    def _write(self) -> bool:
        """Whether nothing more can be written now."""
        opened = opened_log()
        if opened is None:
            return True
        self._note_openings(*opened)
        closing: list[datetime] = []
        for review in unconcluded(*opened):
            if review in self._stands:
                continue
            if not self._available():
                return False
            try:
                day = self._host.day_word(review)
            except (ValueError, LookupError, OSError):
                day = None
            if day is None:
                self._stands.add(review)
            elif day.verdict is not None:
                conclude(*opened, day.task, review=review, verdict=day.verdict)
            elif day.closes_at is not None:
                closing.append(day.closes_at)
        if closing:
            self._wake.set_next_due(min(closing))
        return True


__all__ = ["DayWord", "WorkNotes"]
