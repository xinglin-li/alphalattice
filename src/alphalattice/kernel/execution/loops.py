"""One failed turn of a long-lived loop never ends the loop or its process.

A loop runs each turn under its `Loop`: a turn that raises is logged once for its cause, counted,
and tried again no sooner than a pause that doubles with each failure in a row. Only the owner's
own stop ends the loop; KeyboardInterrupt and SystemExit pass through, being the process's. A turn
that raises once that stop is asked for, or an error whose class says `expected_end` (a stop, a
cancellation), is no failure: it is not counted, but its work is owed as any other's.

A failure is named by its class, the failure code its owner gave it, and the line that raised it.
Its text is kept nowhere: it may hold a private path.

A loop that another party reads as life, or a person waits on, never takes the long pause: its
`longest` is its own short interval.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable
from types import TracebackType
from weakref import WeakValueDictionary

FIRST_PAUSE_SECONDS, LONGEST_PAUSE_SECONDS = 30.0, 600.0
"""The pause after a first failed turn, and the longest one."""
SHOWN_AFTER = 3
"""The failed turns in a row from which a loop reads as failing."""
_LOG = logging.getLogger(__name__)
_CODE = re.compile(r"[a-z][a-z0-9_]*(?:\.[a-z0-9_]+)+")
_FAILING: WeakValueDictionary[int, Loop] = WeakValueDictionary()
"""The loops that read as failing, each put in and taken out by its own thread in one step."""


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
        `longest`; `stopped` says whether the owner's stop is asked for."""
        self.name, self.failures = name, 0
        self.owed = False
        """Whether the last turn did not end well, so that its work is still to do."""
        self.cause: tuple[str, str | None] | None = None
        """The last counted failure's class and product code; None after a turn that ended well."""
        self.pause = first
        """The seconds its last failure waits, for an owner that arms the next turn."""
        self._first, self._longest = first, longest
        self._stopped, self._clock = stopped, clock
        self._due = 0.0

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
            self.failures, self.cause, self.owed = 0, None, False
            _FAILING.pop(id(self), None)
            return False
        if not isinstance(error, Exception):
            return False
        self.failed(error)
        return True

    def failed(self, error: Exception) -> None:
        """Owe the turn's work until a pause is over, and count its failure, logged where its cause
        is not the last one's. An expected end is owed and not counted."""
        self.owed, self.pause = True, self._first
        if counted := not (getattr(error, "expected_end", False) or self._stopped()):
            self.failures += 1
            self.pause = min(self._first * 2 ** min(self.failures - 1, 16), self._longest)
        self._due = self._clock() + self.pause
        if not counted:
            return
        if self.failures >= SHOWN_AFTER:
            _FAILING[id(self)] = self
        cause = type(error).__name__, _failure_code(error)
        if cause != self.cause:
            self.cause = cause
            _LOG.warning(
                "%s failed and is tried again in %.0f s: %s",
                self.name,
                self.pause,
                " ".join(filter(None, (*cause, _raised_at(error)))),
            )

    def left(self) -> float:
        """The seconds until the next turn may run: 0.0 after one that ended well."""
        return max(0.0, self._due - self._clock()) if self.owed else 0.0


def failing_loops() -> list[dict[str, object]]:
    """Each loop of this process whose last `SHOWN_AFTER` turns or more all failed."""
    rows = []
    for loop in filter(None, [held() for held in _FAILING.valuerefs()]):
        if (cause := loop.cause) is not None:  # one that has ended well since is gone
            kind, code = cause
            row = {"loop": loop.name, "failures": loop.failures, "failure_type": kind}
            rows.append(row | ({} if code is None else {"failure_code": code}))
    return sorted(rows, key=lambda row: str(row["loop"]))


def _failure_code(error: Exception) -> str | None:
    """The product failure code the error's class gives it, never what its text says."""
    code = getattr(error, "failure_code", None) or getattr(error, "code", None)
    return code if isinstance(code, str) and _CODE.fullmatch(code) else None


def _raised_at(error: Exception) -> str | None:
    """The module and line that raised the error."""
    trace, where = error.__traceback__, None
    while trace is not None:
        where = f"at {trace.tb_frame.f_globals.get('__name__')}:{trace.tb_lineno}"
        trace = trace.tb_next
    return where
