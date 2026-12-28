"""What the tools foretold: kept once in the Host's log, and read back to be marked."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

from alphalattice.capabilities.data.calendar import (
    exchange_calendar,
    next_us_session,
    nth_us_session_after,
)
from alphalattice.foundation.data_layer import history, history_forward_record
from alphalattice.foundation.data_layer.log import HostLog
from alphalattice.kernel.clock import utc_now
from alphalattice.protocols.plugin_contract.readers import Forecast, NotHeld


def _opened() -> tuple[HostLog, str]:
    opened = history.opened_log()
    if opened is None:
        raise NotHeld("experience.history_unavailable")
    return opened


def session_after(_operations: object, day: date, count: int) -> date:
    """The exchange's session `count` sessions after a day."""
    if count <= 1:
        return next_us_session(day) if count == 1 else day
    return nth_us_session_after(day, count)


def _at_us(day: date, bell: Literal["open", "close"]) -> int:
    """When a session opens or closes, an early close at its own hour, in microseconds."""
    calendar = exchange_calendar("XNYS")
    (session,) = calendar.sessions_in_range(day, day)
    at = calendar.schedule.loc[session, bell].to_pydatetime()
    return int((at - datetime(1970, 1, 1, tzinfo=UTC)) / timedelta(microseconds=1))


def has_opened(day: date) -> bool:
    """Whether a session has opened. From then on whoever asks may know some of what comes after
    the last close, and they ask most on wild days."""
    return _at_us(day, "open") <= utc_now().timestamp() * 1_000_000


def said_ranges(_operations: object, of: str) -> tuple[Forecast, ...]:
    """Every range said here of one listing or Sector, the newest first."""
    return tuple(_forecast(of, one) for one in history_forward_record.ranges(*_opened(), of))


def _forecast(of: str, one: Mapping[str, Any]) -> Forecast:
    return Forecast(
        of=of,
        name=one["name"],
        said=date.fromisoformat(one["said"]),
        settles=date.fromisoformat(one["settles"]),
        sessions=one["sessions"],
        low=one["low"],
        high=one["high"],
        chance=one["chance"],
        method=one["method"],
    )


def keep(operations: object, one: Forecast) -> Forecast | None:
    """Write down a forecast a tool gave, one a thing, said day and span, and give back the one
    that stands: the first. None where none was said before the market opened again: by then whoever
    asks may know some of its days."""
    following = session_after(operations, one.said, 1)
    saved = history_forward_record.record_range(
        *_opened(),
        of=one.of,
        name=one.name,
        said=one.said,
        settles=one.settles,
        sessions=one.sessions,
        low=one.low,
        high=one.high,
        chance=one.chance,
        method=one.method,
        horizon_us=_at_us(one.settles, "close"),
        before_open=lambda: not has_opened(following),
    )
    return _forecast(one.of, saved) if saved is not None else None
