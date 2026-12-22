"""One failed turn of a long-lived loop never ends the loop or its process.

A loop runs each turn under its `Loop`: a turn that raises is logged once for its cause, counted,
and tried again no sooner than a pause that doubles with each failure in a row. Only the owner's
own stop ends the loop; KeyboardInterrupt and SystemExit pass through, being the process's. A turn
that raises once that stop is asked for, or an error whose class says `expected_end` (a stop, a
cancellation), has ended: it is no failure.

A loop that another party reads as life, or a person waits on, never takes the long pause: its
`longest` is its own short interval.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from threading import Lock
from types import TracebackType
from weakref import WeakSet

FIRST_PAUSE_SECONDS, LONGEST_PAUSE_SECONDS = 30.0, 600.0
"""The pause after a first failed turn, and the longest one."""
SHOWN_AFTER = 3
"""The failed turns in a row from which a loop reads as failing."""
_LOG = logging.getLogger(__name__)
_LOOPS: WeakSet[Loop] = WeakSet()
_LOOPS_LOCK = Lock()


class Loop:
    """One loop's turns: `with loop:` runs one, and `left` says when the next may run."""

    def __init__(
        self,
        name: str,
        *,
        first: float = FIRST_PAUSE_SECONDS,
        longest: float = LONGEST_PAUSE_SECONDS,
        stopped: Callable[[], bool] = lambda: False,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """No turn yet. `first` is the pause after one failure, doubled by each more up to
        `longest`; `stopped` says whether the owner's stop is asked for. The owner's reference
        keeps the loop in `failing_loops`."""
        self.name, self.failures = name, 0
        self.cause: str | None = None
        """The last turn's failure; None after one that ended well."""
        self._first, self._longest = first, longest
        self._stopped, self._clock = stopped, clock
        self._due = 0.0
        with _LOOPS_LOCK:
            _LOOPS.add(self)

    def __enter__(self) -> Loop:
        """Begin one turn."""
        return self

    def __exit__(
        self,
        _kind: type[BaseException] | None,
        error: BaseException | None,
        _trace: TracebackType | None,
    ) -> bool:
        """End the turn: a failure is kept here and goes no further."""
        if error is None:
            self.failures, self.cause = 0, None
            return False
        if not isinstance(error, Exception):
            return False
        self.failed(error)
        return True

    def failed(self, error: Exception) -> None:
        """Count one failed turn, logged where its cause is not the last one's. Its text is kept,
        never the error, whose frames would hold what the turn held. An expected end is none."""
        if getattr(error, "expected_end", False) or self._stopped():
            return
        cause = f"{type(error).__name__}: {error}"[:400]
        self.failures += 1
        pause = min(self._first * 2 ** min(self.failures - 1, 16), self._longest)
        self._due = self._clock() + pause
        if cause != self.cause:
            self.cause = cause
            _LOG.warning(
                "%s failed and is tried again in %.0f s: %s",
                self.name,
                pause,
                cause,
                exc_info=error,
            )

    def left(self) -> float:
        """The seconds until the next turn may run: 0.0 after one that ended well."""
        return max(0.0, self._due - self._clock()) if self.failures else 0.0


def failing_loops() -> list[dict[str, object]]:
    """Each loop of this process whose last `SHOWN_AFTER` turns or more all failed."""
    with _LOOPS_LOCK:
        loops = sorted(_LOOPS, key=lambda loop: loop.name)
    return [
        {"loop": loop.name, "failures": loop.failures, "cause": loop.cause}
        for loop in loops
        if loop.failures >= SHOWN_AFTER
    ]
