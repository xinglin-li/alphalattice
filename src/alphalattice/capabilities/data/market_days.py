"""A market's own days: its sessions, the hours they open and close, and the day a moment is in.

Every reader names the market (`alphalattice.markets`), whose file names the calendar and the zone.
`calendar` keeps the forms that sealed definitions were made with, which are New York's alone.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from importlib import import_module
from typing import Any, Literal

import numpy as np
from numpy.typing import NDArray

from alphalattice.capabilities.data.calendar import exchange_calendar
from alphalattice.markets import Market


def _calendar(of: Market) -> Any:
    """The market's one held calendar: from the day every calendar here starts, or from its own
    first where the library knows it only since."""
    try:
        return exchange_calendar(of.calendar)
    except ValueError:  # its record begins later; a code the library has not is refused here again
        return import_module("exchange_calendars").get_calendar(of.calendar)  # lazy: as there


def sessions(of: Market, first: date, last: date) -> NDArray[np.datetime64]:
    """The market's sessions from one day through another; none where the second is earlier."""
    if last < first:
        return np.empty(0, dtype="datetime64[D]")
    found = _calendar(of).sessions_in_range(first, last)
    return np.asarray(found, dtype="datetime64[D]")


def session_after(of: Market, day: date, count: int = 1) -> date:
    """The market's session `count` sessions after a day, also past the end of the held calendar."""
    calendar = _calendar(of)
    later = calendar.schedule.loc[(day + timedelta(days=1)).isoformat() :].index
    if len(later) < count:  # built apart, so the held calendar stays the one its readers share
        end = day + timedelta(weeks=count + 1)
        later = type(calendar)(start=day + timedelta(days=1), end=end).schedule.index
    found: date = later[count - 1].date()
    return found


def session_of(of: Market, moment: datetime) -> date:
    """The market's latest session that had begun, by its own date, at a moment."""
    day = moment.astimezone(of.zone).date()
    found: date = _calendar(of).date_to_session(day, direction="previous").date()
    return found


def day_starts(of: Market, day: date) -> datetime:
    """The moment a day begins where the market is."""
    return datetime.combine(day, time.min, of.zone).astimezone(UTC)


def next_day_starts(of: Market, moment: datetime) -> datetime:
    """The moment the day of the market's next session begins, after the day of a moment."""
    return day_starts(of, session_after(of, moment.astimezone(of.zone).date()))


def first_session(of: Market) -> date:
    """The first session a plan's history may start on: the library's own first, twenty years
    before today."""
    library = import_module("exchange_calendars.exchange_calendar")  # lazy: as above
    return session_after(of, library.GLOBAL_DEFAULT_START.date() - timedelta(days=1))


def bell(of: Market, session: date, which: Literal["open", "close"]) -> datetime:
    """When one of the market's sessions opens or closes, a half day at its own hour."""
    calendar = _calendar(of)
    (label,) = calendar.sessions_in_range(session, session)
    rung: datetime = calendar.schedule.loc[label, which].to_pydatetime()
    return rung


def session_end(of: Market, session: date) -> datetime:
    """The exchange close or the next local midnight, as the market declares."""
    if of.day_ends == "midnight":
        return day_starts(of, session + timedelta(days=1))
    return bell(of, session, "close")


__all__ = [
    "bell",
    "day_starts",
    "first_session",
    "next_day_starts",
    "session_after",
    "session_end",
    "session_of",
    "sessions",
]
