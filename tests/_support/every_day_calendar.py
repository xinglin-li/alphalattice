"""An exchange that trades every day of the calendar, for days a test makes up."""

from __future__ import annotations

from datetime import date, timedelta


def every_day(first: date, last: date, *, known_us: int) -> tuple[date, ...]:
    """The sessions closed by the moment, when every day is one."""
    assert known_us > 0
    return tuple(first + timedelta(days=at) for at in range((last - first).days + 1))
