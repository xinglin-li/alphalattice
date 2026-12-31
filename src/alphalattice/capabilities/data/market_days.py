"""A market's own days: its sessions, the hours they open and close, and the day a moment is in.

Every reader names the market (`alphalattice.markets`), whose file names the calendar and the zone.
`calendar` keeps the forms that sealed definitions were made with, which are New York's alone.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Literal, NamedTuple

import numpy as np
import pyarrow as pa
from numpy.typing import NDArray

from alphalattice.capabilities.data.calendar import (
    calendar_schedule_schema,
    days_not_recorded,
    exchange_calendar,
    last_recorded_day,
)
from alphalattice.markets import Market


def _calendar(of: Market) -> Any:
    """The market's one held calendar."""
    return exchange_calendar(of.calendar)


def _recorded(of: Market, first: date, last: date) -> date:
    """The last day of a span the market's calendar records; refused where it records none."""
    if (bound := last_recorded_day(_calendar(of))) is None or last <= bound:
        return last
    if first > bound:
        raise days_not_recorded(of.calendar, first)
    return bound


def unrecorded(of: Market, moment: datetime) -> int | None:
    """The year of a moment, where the market is, whose days its calendar does not record yet."""
    day, bound = moment.astimezone(of.zone).date(), last_recorded_day(_calendar(of))
    return None if bound is None or day <= bound else day.year


def sessions(of: Market, first: date, last: date) -> NDArray[np.datetime64]:
    """The market's sessions from one day through another, as far as its calendar is recorded; none
    where the second is earlier."""
    if last < first:
        return np.empty(0, dtype="datetime64[D]")
    found = _calendar(of).sessions_in_range(first, _recorded(of, first, last))
    return np.asarray(found, dtype="datetime64[D]")


def first_known(of: Market) -> date:
    """The first session the market's held calendar knows."""
    found: date = _calendar(of).first_session.date()
    return found


class SessionClock(NamedTuple):
    """The exchange's session label and its open and close."""

    day: date
    opens: datetime
    closes: datetime


def session_clocks(of: Market, first: date, last: date) -> tuple[SessionClock, ...]:
    """Read the market's labels and clocks together in exchange order, as far as recorded."""
    if last < first:
        return ()
    calendar = _calendar(of)
    days = calendar.sessions_in_range(first, _recorded(of, first, last))
    clocks = calendar.schedule.loc[days, ["open", "close"]]
    return tuple(
        map(
            SessionClock,
            days.date,
            clocks["open"].array.to_pydatetime(),
            clocks["close"].array.to_pydatetime(),
        )
    )


def market_schedule(of: Market, *, start: date, end: date, observed_at: datetime) -> pa.Table:
    """The standard session columns for a market's closed historical observations."""
    rows = (
        {
            "calendar_id": of.calendar,
            "session_date": v.day,
            "session_open_timestamp": v.opens,
            "session_close_timestamp": v.closes,
        }
        for v in session_clocks(of, start, end)
        if v.closes <= observed_at
    )
    return pa.Table.from_pylist(list(rows), schema=calendar_schedule_schema())


def session_after(of: Market, day: date, count: int = 1) -> date:
    """The market's session `count` sessions after a day, also past the end of the held calendar."""
    calendar = _calendar(of)
    tomorrow = (day + timedelta(days=1)).isoformat()
    later = calendar.schedule.loc[tomorrow:].index
    if len(later) < count:  # built apart, so the held calendar stays the one its readers share
        end = day + timedelta(weeks=count + 1)
        known = _recorded(of, day + timedelta(days=1), end)
        later = type(calendar)(start=day, end=known).schedule.loc[tomorrow:].index
        if len(later) < count:
            raise days_not_recorded(of.calendar, end)
    found: date = later[count - 1].date()
    return found


def session_of(of: Market, moment: datetime) -> date:
    """The market's latest session that had begun, by its own date, at a moment; after the last day
    its calendar records, the last session it does (`unrecorded` says when that is so)."""
    day = moment.astimezone(of.zone).date()
    day = min(day, last_recorded_day(_calendar(of)) or day)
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
    from exchange_calendars.exchange_calendar import GLOBAL_DEFAULT_START  # lazy: as above

    return session_after(of, GLOBAL_DEFAULT_START.date() - timedelta(days=1))


def bell(of: Market, session: date, which: Literal["open", "close"]) -> datetime:
    """When one of the market's sessions opens or closes, a half day at its own hour."""
    calendar = _calendar(of)
    (label,) = calendar.sessions_in_range(session, session)
    rung: datetime = calendar.schedule.loc[label, which].to_pydatetime()
    return rung


def prior_session_days(of: Market, moments: NDArray[np.datetime64]) -> NDArray[np.datetime64]:
    """The last scheduled day that ended at local midnight by each UTC moment."""
    import pandas as pd  # lazy: the vector of clocks uses the calendar's own date type.

    local = pd.DatetimeIndex(moments, tz=UTC).tz_convert(of.zone).date
    days = np.asarray(local, dtype="datetime64[D]")
    first = session_of(of, day_starts(of, local[0]) - timedelta(microseconds=1))
    available = sessions(of, first, local[-1])
    return available[np.searchsorted(available, days) - 1]


def close_times(of: Market, days: NDArray[np.datetime64]) -> NDArray[np.datetime64]:
    """The exchange's UTC close for each dated bar, including its early closes."""
    closes = _calendar(of).schedule["close"].reindex(days.astype("datetime64[ns]"))
    return np.asarray(closes.to_numpy(dtype="datetime64[us]"))


def session_end(of: Market, session: date) -> datetime:
    """The exchange close or the next local midnight, as the market declares."""
    if of.day_ends == "midnight":
        return day_starts(of, session + timedelta(days=1))
    return bell(of, session, "close")


__all__ = [
    "bell",
    "close_times",
    "day_starts",
    "first_known",
    "first_session",
    "market_schedule",
    "next_day_starts",
    "prior_session_days",
    "session_after",
    "session_clocks",
    "session_end",
    "session_of",
    "sessions",
    "unrecorded",
]
