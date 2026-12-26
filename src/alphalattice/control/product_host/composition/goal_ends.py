"""The ends of goals the ledger does not hold yet, written there behind the Host's start.

A goal that ended before the ledger kept ends, or whose Host stopped between sealing it and saying
so, has its end in its own record alone. Each such goal is read once, one after another, while the
Host already answers. Until then the list says that it is still being read, never how it ended; one
whose record cannot be read is passed over by name.
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING, Final
from uuid import UUID

from alphalattice.interface.local_application import goal_history
from alphalattice.interface.local_application.failure_codes import public_failure

from ..maintenance.signals import MaintenanceBackgroundHost, MaintenanceWakeController

if TYPE_CHECKING:
    from alphalattice.control.product_host.publication.goals import GoalStore

UNREADABLE: Final = "research_history.entry_unreadable"


class GoalEnds:
    """What is known of the goals without an end on the ledger, as this Host reads them."""

    def __init__(self, store: GoalStore) -> None:
        """Read the goals of `store`, nothing before `start`."""
        self._store = store
        self._waiting: dict[str, str | None] | None = None
        self._stopping = threading.Event()
        self._worker: MaintenanceBackgroundHost | None = None

    def waits(self, goal_id: str) -> bool:
        """Whether the goal's own record is still to be read; so is every one before `start`. A
        goal opened later says its own end on the ledger."""
        waiting = self._waiting
        return waiting is None or (goal_id in waiting and waiting[goal_id] is None)

    def refused(self, goal_id: str) -> str | None:
        """The code of why the goal's own record cannot be read, where this Host found that."""
        return (self._waiting or {}).get(goal_id)

    def start(self) -> None:
        """Name the goals to read, and read them on a worker of the Host's, once it answers."""
        if self._named() and not self._stopping.is_set():
            wake = MaintenanceWakeController()
            self._worker = MaintenanceBackgroundHost(
                wake=wake, run_once=self.read, name="goal-ends"
            )
            self._worker.start()
            wake.event.set()

    def read(self) -> None:
        """Read each goal still waiting; a stop ends it after the goal at hand, and the next start
        goes on with the rest."""
        waiting = self._named()
        for goal_id in [one for one, code in waiting.items() if code is None]:
            if self._stopping.is_set():
                return
            if (code := self._settled(goal_id)) is None:
                waiting.pop(goal_id)
            else:
                waiting[goal_id] = code

    def _named(self) -> dict[str, str | None]:
        if self._waiting is None:
            self._waiting = dict.fromkeys(goal_history.unended())
        return self._waiting

    def _settled(self, goal_id: str) -> str | None:
        with self._store.lock:  # no revision is published between the read and what it writes
            try:
                head = self._store.head(UUID(goal_id))
            except (ValueError, OSError) as error:
                return str(public_failure(error, UNREADABLE))
            if head is None:
                return "goal.head_invalid"
            goal_history.settle(head)
            return None

    def close(self, timeout: float | None) -> bool:
        """Stop after the goal at hand; whether the worker has ended within `timeout`."""
        self._stopping.set()
        return self._worker is None or self._worker.close(timeout=timeout)


__all__ = ["UNREADABLE", "GoalEnds"]
