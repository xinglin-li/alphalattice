"""The newest daily row of a Yahoo chart answer, made the session's own before anything reads it.

Yahoo answers a finished session's daily row with no close until it settles the row, some time
after the next session has begun. Before that next session opens, the row's open, high, low and
volume are the session's own. Once it trades, the row keeps its date and shows the new session's
live values, so nothing of it is the session's. A library that rebuilds the missing close from
hourly bars takes the last after-hours trade for it, and then stores a row of two days.

`settle` gives the row its close from the answer's own regular price while that price is the
session's, else builds the row from the session's regular hours and its proved close, which is
provisional until the source settles it, else removes the row: a missing session, never a price.
The hours leave out the auctions and other prints, about a third of a day's volume and not the
same share for every name, so a built row's volume is estimated by the name's own share.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime, time, timedelta
from enum import StrEnum
from statistics import median
from typing import Any, Final
from zoneinfo import ZoneInfo

import numpy as np

_EPOCH: Final = datetime.fromtimestamp(0, tz=UTC)
_DST_MIDNIGHT_HOUR: Final = 22
_FIELDS: Final = ("open", "high", "low", "close", "volume")
CLOSE_AGREEMENT: Final = 0.01
"""How far a proved close may stand from the session's last regular bar, relatively. The closing
auction moved it by at most 0.25% over 516 names on 2026-12-22; past 1% the two are in different
units, or an action between them is not known."""

_SHARE_SESSIONS: Final = 5
"""The settled sessions whose volume says what share of a day the name's regular hours carry."""
_SHARES_NEEDED: Final = 3
_ALL_NAMES_SHARE: Final = 1.4
"""A day's volume over its regular hours' for a name with fewer: the median over 516 names, 1.30
to 1.55 on nine of the ten sessions before 2026-12-22."""


class NewestRow(StrEnum):
    """What the newest row of an answer became."""

    AS_ANSWERED = "AS_ANSWERED"
    REGULAR_CLOSE = "REGULAR_CLOSE"
    PROVISIONAL = "PROVISIONAL"
    REMOVED = "REMOVED"


def chart_session(stamp: float, timezone: ZoneInfo) -> date:
    """The session of a chart's stamp, with Yahoo's DST-shifted midnight read as yfinance does."""
    local_time = (_EPOCH + timedelta(seconds=stamp)).astimezone(timezone)
    session = local_time.date()
    if local_time.minute == 0 and local_time.hour >= _DST_MIDNIGHT_HOUR:
        return session + timedelta(days=1)
    return session


def drop_after(document: Any, last: date) -> None:
    """Take every row of a later day than `last` out of a quote's answer, in place. The day that
    runs comes twice there, as its own row and as the quote of this minute, and is no day yet."""
    try:
        chart = document["chart"]["result"][0]
        stamps, timezone = chart["timestamp"], ZoneInfo(chart["meta"]["exchangeTimezoneName"])
        bars = chart["indicators"]["quote"][0]
        adjusted = [item["adjclose"] for item in chart["indicators"].get("adjclose", ())]
        columns = (stamps, *(bars[name] for name in _FIELDS), *adjusted)
        later = [at for at, stamp in enumerate(stamps) if chart_session(stamp, timezone) > last]
    except (IndexError, KeyError, OSError, OverflowError, TypeError, ValueError):
        return  # the library names a malformed answer itself, as in `settle`
    for column in columns:
        for at in reversed(later):
            del column[at]


def settle(
    document: Any,
    hours: Callable[[int, int], Any],
    quote: Callable[[], Any],
) -> tuple[NewestRow, date | None]:
    """Make the answer's newest row its session's own, in place; say what it became and of when.

    `hours` answers the regular hourly bars between two stamps and `quote` the symbol's quote:
    each is asked once, and only for a row the answer itself cannot settle.
    """
    try:
        chart = document["chart"]["result"][0]
        stamps, meta = chart["timestamp"], chart["meta"]
        bars = chart["indicators"]["quote"][0]
        if not stamps or bars["close"][-1]:  # a zero is no close either
            return NewestRow.AS_ANSWERED, None
        timezone = ZoneInfo(meta["exchangeTimezoneName"])
        session = chart_session(stamps[-1], timezone)
    except (IndexError, KeyError, OSError, OverflowError, TypeError, ValueError):
        # The library names a malformed answer itself, as before.
        return NewestRow.AS_ANSWERED, None
    traded = _session_of(meta.get("regularMarketTime"), timezone)
    row: dict[str, float] | None = None
    became = NewestRow.REMOVED
    if traded == session:
        row, became = _closed(meta, bars), NewestRow.REGULAR_CLOSE
    elif traded is not None and traded > session:
        shown = min(_SHARE_SESSIONS, len(stamps) - 1)
        settled = {
            chart_session(stamps[at], timezone): (bars["close"][at], bars["volume"][at])
            for at in range(-1 - shown, -1)
        }
        start, end = (
            int(datetime.combine(day, time.min, timezone).timestamp())
            for day in (min(settled, default=session), traded + timedelta(days=1))
        )
        row = provisional_row(hours(start, end), quote(), session, traded, settled)
        became = NewestRow.PROVISIONAL
    adjusted = [item["adjclose"] for item in chart["indicators"].get("adjclose", ())]
    if row is None:
        for column in (stamps, *(bars[name] for name in _FIELDS), *adjusted):
            column.pop()
        return NewestRow.REMOVED, session
    for name in _FIELDS:
        bars[name][-1] = row[name]
    for column in adjusted:  # no later action is known: the newest close is its own adjusted one
        column[-1] = row["close"]
    return became, session


def _session_of(stamp: Any, timezone: ZoneInfo) -> date | None:
    if isinstance(stamp, bool) or not isinstance(stamp, int | float) or stamp <= 0:
        return None
    return chart_session(stamp, timezone)


def _price(value: Any) -> float | None:
    """A quoted price in the chart's own precision, which its settled row will hold."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    price = float(np.float32(value))
    return price if np.isfinite(price) and price > 0.0 else None


def _ranged(row: dict[str, float]) -> dict[str, float]:
    """The row with its open and close inside its range: both auctions are trades of the session,
    and the row leaves them out of its range until it settles."""
    row["high"] = max(row["high"], row["open"], row["close"])
    row["low"] = min(row["low"], row["open"], row["close"])
    return row


def _closed(meta: Mapping[str, Any], bars: Mapping[str, Any]) -> dict[str, float] | None:
    """The row with the answer's regular price as its close, once regular trading has ended."""
    price = _price(meta.get("regularMarketPrice"))
    values = {name: bars[name][-1] for name in _FIELDS if name != "close"}
    regular = (meta.get("currentTradingPeriod") or {}).get("regular") or {}
    start, end = regular.get("start"), regular.get("end")
    if start is not None and end is not None and start <= meta["regularMarketTime"] < end:
        return None  # still trading, or halted before the close: its last price is no close
    if price is None or any(value is None for value in values.values()):
        return None
    return _ranged({**values, "close": price})


def provisional_row(
    hours: Any,
    quote: Any,
    session: date,
    traded: date,
    settled: Mapping[date, tuple[float | None, float | None]],
) -> dict[str, float] | None:
    """`session`'s row from its regular hours and its proved close; None when one is not proved.

    `hours` begin at the first of the `settled` sessions, each with its close and its volume. The
    volume is the hours' sum times the median of what those sessions' volumes were to theirs.

    `traded` is the session trading now. The previous close of its quote is `session`'s own only
    when the hours name `session` as the one before it, and it is `session`'s price only with the
    cash dividend that goes ex on `traded` added back: Yahoo takes that off. Any other action of
    `traded`, a different unit or a close far from the last regular bar leaves it unproved.
    """
    try:
        chart = hours["chart"]["result"][0]
        timezone = ZoneInfo(chart["meta"]["exchangeTimezoneName"])
        periods = {
            chart_session(day[0]["start"], timezone): day[0]
            for day in chart["meta"]["tradingPeriods"]
        }
        *_, before, last = periods
        if (before, last) != (session, traded):
            return None
        bars = chart["indicators"]["quote"][0]
        columns = (chart["timestamp"], *(bars[name] for name in _FIELDS))
        whole = [row for row in zip(*columns, strict=True) if None not in row[:5]]
        days = {
            day: [row for stamp, *row in whole if period["start"] <= stamp < period["end"]]
            for day, period in periods.items()
        }
        rows = days[session]
        listed = quote["quoteResponse"]["result"][0]
        close = _own_close(listed, traded, timezone)
    except (IndexError, KeyError, OSError, OverflowError, TypeError, ValueError):
        return None
    # The last settled session's hours end at its own close, or the hours are in other units.
    ends = [(settled[day][0], bars[-1][3]) for day, bars in days.items() if bars and day in settled]
    if not rows or not all(
        known and abs(known / last - 1.0) <= CLOSE_AGREEMENT
        for known, last in (*ends[-1:], (close, rows[-1][3]))
    ):
        return None
    sums = {day: sum(row[4] or 0 for row in held) for day, held in days.items()}
    shares = [
        volume / sums[day] for day, (_, volume) in settled.items() if volume and sums.get(day)
    ]
    share = median(shares) if len(shares) >= _SHARES_NEEDED else _ALL_NAMES_SHARE
    return _ranged(
        {
            "open": rows[0][0],
            "high": max(row[1] for row in rows),
            "low": min(row[2] for row in rows),
            "close": close,
            "volume": round(sums[session] * share),
        }
    )


def _own_close(listed: Mapping[str, Any], traded: date, timezone: ZoneInfo) -> float | None:
    """The previous close of a quote of `traded`, its ex-dividend cash added back."""
    if _session_of(listed["regularMarketTime"], timezone) != traded:
        return None
    cash = 0.0
    for action in listed.get("corporateActions") or ():
        facts = action["meta"]
        if chart_session(facts["dateEpochMs"] / 1000, timezone) != traded:
            continue
        if facts["eventType"] != "DIVIDEND":
            return None
        cash += float(facts["amount"])
    return _price(listed["regularMarketPreviousClose"] + cash)


def regular_hours(document: Any) -> Any:
    """An intraday answer with only the bars of its sessions' regular hours, in place.

    Yahoo sometimes returns after-hours bars nobody asked for, mostly on a half day.
    """
    try:
        chart = document["chart"]["result"][0]
        periods = [day[0] for day in chart["meta"]["tradingPeriods"]]
        stamps = chart["timestamp"]
        kept = [
            any(period["start"] <= stamp < period["end"] for period in periods) for stamp in stamps
        ]
        indicators = chart["indicators"]
        columns = [
            *indicators["quote"][0].values(),
            *(item["adjclose"] for item in indicators.get("adjclose", ())),
        ]
    except (IndexError, KeyError, TypeError):
        return document
    for column in (stamps, *columns):
        column[:] = [value for value, keep in zip(column, kept, strict=True) if keep]
    return document
