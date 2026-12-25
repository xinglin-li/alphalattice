"""Non-blocking in-memory wake signal for Front Desk turns, and the job's place on the one timer.

A controller's due time arms the timer its host was given (its Host's own, or
`kernel.execution.timers.TIMERS` outside a Host) once the host names the clock owner; the timer
sets the wake event at that time, and the host's worker blocks on the event alone.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from threading import Event, Lock, Thread

from alphalattice.capabilities.domain_contracts.bounded_memo import stage_digests
from alphalattice.capabilities.domain_contracts.source_identity import source_role_acquisition
from alphalattice.capabilities.domain_contracts.waits import CEILING
from alphalattice.kernel.execution import TIMERS, Loop, Timer, Timers


class MaintenanceWakeController:
    """Keep Front Desk turn-time work to an O(1) timestamp comparison."""

    def __init__(self) -> None:
        """Create synchronized due-time and wake-event ownership."""
        self._lock = Lock()
        self._wake = Event()
        self._next_due_at: datetime | None = None
        self._timer: Timer | None = None

    def bind(self, name: str, clock: Callable[[], datetime], timers: Timers = TIMERS) -> None:
        """Declare this job on the one timer, read by ``clock``: each due time set from now on
        arms it, and the timer sets the wake event when that time comes."""
        with self._lock:
            self._timer = timers.job(name, clock, self._wake.set)
            self._timer.arm(self._next_due_at)

    @property
    def event(self) -> Event:
        """Read the wake event used by the background maintenance host.

        Returns:
            Retained thread wake event.
        """
        return self._wake

    def set_next_due(self, value: datetime | None) -> None:
        """Set or clear the next due time with explicit timezone awareness.

        Args:
            value: Optional timezone-aware due timestamp.

        Raises:
            ValueError: Supplied due timestamp is naive.
        """
        if value is not None and value.tzinfo is None:
            raise ValueError("maintenance due time must be timezone-aware")
        with self._lock:
            self._next_due_at = value.astimezone(UTC) if value is not None else None
            if self._timer is not None:
                self._timer.arm(self._next_due_at)

    def seconds_until_due(self, now: datetime) -> float | None:
        """Read the non-negative delay until due work using an explicit aware clock.

        Args:
            now: Explicit timezone-aware observation timestamp.

        Returns:
            Remaining seconds, bounded below by zero, or None when disarmed.

        Raises:
            ValueError: Observation timestamp is naive.
        """
        if now.tzinfo is None:
            raise ValueError("maintenance clock must be timezone-aware")
        with self._lock:
            return (
                None
                if self._next_due_at is None
                else max(0.0, (self._next_due_at - now.astimezone(UTC)).total_seconds())
            )

    def arm_if_disarmed(self, due: datetime) -> None:
        """Set a deadline on an idle handoff without resetting a scheduled retry."""
        if due.tzinfo is None:
            raise ValueError("maintenance due time must be timezone-aware")
        with self._lock:
            if self._next_due_at is None:
                self._next_due_at = due.astimezone(UTC)
                if self._timer is not None:
                    self._timer.arm(self._next_due_at)
                else:  # no clock owner: the worker reads it as due at once
                    self._wake.set()

    def signal_due_work(self, now: datetime) -> bool:
        """Signal the wake event only when the declared due time has been reached.

        Args:
            now: Explicit timezone-aware observation timestamp.

        Returns:
            Whether work was due and the event was signaled.

        Raises:
            ValueError: Observation timestamp is naive.
        """
        if now.tzinfo is None:
            raise ValueError("maintenance signal time must be timezone-aware")
        with self._lock:
            due = self._next_due_at is not None and now.astimezone(UTC) >= self._next_due_at
            if due:
                self._wake.set()
            return due


class MaintenanceBackgroundHost:
    """One coalescing wake event around a durable coordinator callback."""

    def __init__(
        self,
        *,
        wake: MaintenanceWakeController,
        run_once: Callable[[], None],
        clock: Callable[[], datetime] | None = None,
        timers: Timers = TIMERS,
        name: str = "workspace-maintenance-coordinator",
    ) -> None:
        """Create a bounded maintenance worker with explicit wake and run-once owners.

        Args:
            wake: Retained due-time/wake controller.
            run_once: Deterministic single-cycle callback.
            clock: Optional explicit observed-time source.
            timers: The timer that wakes it at each due time: its Host's own, else the process's.
            name: What the Host's state calls this worker while its runs fail.
        """
        self.wake = wake
        self.run_once = run_once
        self.clock = clock
        if clock is not None:
            wake.bind(name, clock, timers)
        self._stop = Event()
        self._loop = Loop(name, stopped=self._stop.is_set)
        self._thread = Thread(
            target=self._worker,
            name=name,
            daemon=True,
        )

    def start(self) -> None:
        """Start this retained maintenance worker thread."""
        self._thread.start()

    def close(self, *, timeout: float | None = 5.0) -> bool:
        """Request shutdown and report whether the worker has stopped; None waits until it has.

        A provider call cannot be cancelled safely.  Callers must not close
        resources used by ``run_once`` until this method returns ``True`` (or
        ``wait_stopped`` subsequently returns).
        """
        self._stop.set()
        self.wake.event.set()
        if self._thread.ident is not None:  # one never started has nothing to wait for
            self._thread.join(timeout=timeout)
        return not self._thread.is_alive()

    def wait_stopped(self) -> None:
        """Wait for a previously requested shutdown to finish."""
        self._thread.join()

    @property
    def last_error_code(self) -> str | None:
        """Read the bounded failure code retained by the maintenance worker.

        Returns:
            Last public worker failure code or None.
        """
        failed = self._loop.failures > 0
        return "workspace_maintenance.background_cycle_failed" if failed else None

    def _worker(self) -> None:
        unread = False
        while not self._stop.is_set():
            # The one timer sets the event at the due time, a signal at once, close to stop; an
            # hour with none of them runs nothing and blocks again. A clock that could not be
            # read is read again after the loop's pause, its signal still owed.
            signalled = self.wake.event.wait(self._loop.left() if unread else CEILING)
            if not signalled and not unread:
                continue  # no signal within the hour: nothing is read, nothing cleared
            if self._stop.is_set():
                return
            # Cleared only after the wait returned a signal, and before the due read: a timer
            # signal that lands while the clock is read stays set for the next pass.
            self.wake.event.clear()
            try:
                due = self.clock is None or self.wake.seconds_until_due(self.clock()) == 0
            except Exception as error:
                self._loop.failed(error)
                unread = True
                continue
            unread = False
            if not due:
                continue
            # The durable coordinator owns details; the chat surface gets only a stable safe code
            # (`last_error_code`) and the host remains wakeable.
            with self._loop, stage_digests(), source_role_acquisition():
                # A cycle hashes each payload and observes each source once.
                self.run_once()
            if self._loop.owed and self.clock is not None:
                try:
                    self._run_again(self.clock)
                except Exception as error:
                    self._loop.failed(error)
                    unread = True

    def _run_again(self, clock: Callable[[], datetime]) -> None:
        """Try work a failed run left due now after the loop's pause, never spun on; a time it
        armed, or its disarm, stands."""
        now = clock()
        if self.wake.seconds_until_due(now) == 0:
            self.wake.set_next_due(now + timedelta(seconds=self._loop.pause))
