"""When a source may next ask a host: one gate in the process for each exact host."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable, Iterator
from threading import Lock

from alphalattice.kernel.files import pause


class Pace:
    """The last start of a request to each host, whoever asked it.

    A host's pace is its own: the slowest of the sources that have a session open to it holds for
    every request it gets, and for the one after a slow source's last. A source waits its own
    interval after the last start on any of its hosts too, so they keep to its one number."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        """Bind the clock the starts are read on."""
        self._clock = clock
        self._lock = Lock()
        self._started: dict[str, tuple[float, float]] = {}
        self._open: dict[str, list[float]] = {}

    def join(self, hosts: Iterable[str], seconds: float) -> None:
        """Hold each of `hosts` to one request in `seconds` until `leave`."""
        with self._lock:
            for host in hosts:
                self._open.setdefault(host, []).append(seconds)

    def leave(self, hosts: Iterable[str], seconds: float) -> None:
        """Let go of what one `join` held."""
        with self._lock:
            for host in hosts:
                self._open[host].remove(seconds)

    def take(
        self,
        host: str,
        permitted: Callable[[], object],
        among: Iterable[str] = (),
        seconds: float = 0.0,
        wait: Callable[[float], object] | None = None,
    ) -> None:
        """Return as this request may leave for `host`, its start then on record (`turns`), having
        waited each time by `wait`, which may return sooner where `permitted` then raises."""
        for away in self.turns(host, permitted, among, seconds):
            (wait or pause)(away)

    def turns(
        self,
        host: str,
        permitted: Callable[[], object],
        among: Iterable[str] = (),
        seconds: float = 0.0,
    ) -> Iterator[float]:
        """Give each wait before this request may leave for `host`, and end with its start recorded.

        What a host is held to is read when the request would leave and not when it was asked for,
        so one that waits also waits for a slower source that came meanwhile, and one that is
        stopped while it waits leaves no start behind.

        Args:
            host: The exact host it goes to.
            permitted: Raises where it may not leave, asked just before it would.
            among: The hosts of the source that asks.
            seconds: That source's own interval, none for one that has no pace.
        """
        permitted()
        due = self._clock()
        while (away := self._admit(host, among, seconds, due)) > 0.0:
            yield away
            permitted()
            due = max(due + away, self._clock())

    def _admit(self, host: str, among: Iterable[str], seconds: float, now: float) -> float:
        """Record a start at `now` and answer 0, or how many seconds too early it is."""
        with self._lock:
            held, starts = max([seconds, *self._open.get(host, ())]), [now]
            if host in self._started:
                last, kept = self._started[host]
                starts.append(last + max(held, kept))
            if seconds:
                starts += [self._started[one][0] + seconds for one in among if one in self._started]
            if (away := max(starts) - now) <= 0.0:
                self._started[host] = (now, held)
            return away


PACE = Pace()
"""The process's own gate, which every live session passes."""
