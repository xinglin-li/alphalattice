"""Deterministic XNYS/XNAS schedule materialization and hashing."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Final, Protocol, cast
from zoneinfo import ZoneInfo

import pyarrow as pa

from alphalattice.capabilities.data.errors import DataQualityError
from alphalattice.capabilities.domain_contracts.bounded_memo import BoundedMemo
from alphalattice.markets import MARKETS

CALENDAR_SCHEMA_VERSION: Final = "calendar-schedule-v1"
SUPPORTED_CALENDARS: Final = frozenset({"XNYS", "XNAS"}) | frozenset(
    venue.calendar for venue in MARKETS.values() if venue.reach == "held"
)
_US_EXCHANGE_TZ = ZoneInfo("America/New_York")
_FIRST_DAY: Final = date(1993, 1, 1)
"""Where every calendar starts: a fixed day before the oldest fund filing a list holds. The
library's own start is twenty years before today, so it moves on by a day every day."""


class _ExchangeCalendar(Protocol):
    schedule: Any

    def sessions_in_range(self, start: date, end: date) -> Iterable[Any]: ...

    def date_to_session(self, day: date, *, direction: str) -> Any: ...


def calendar_schedule_schema() -> pa.Schema:
    """Return the frozen Arrow schema for qualified exchange sessions."""
    timestamp = pa.timestamp("us", tz="UTC")
    return pa.schema(
        [
            pa.field("calendar_id", pa.string(), nullable=False),
            pa.field("session_date", pa.date32(), nullable=False),
            pa.field("session_open_timestamp", timestamp, nullable=False),
            pa.field("session_close_timestamp", timestamp, nullable=False),
        ]
    )


def _python_date(value: Any) -> date:
    conversion = getattr(value, "date", None)
    result = conversion() if callable(conversion) else value
    if isinstance(result, datetime):
        return result.date()
    if not isinstance(result, date):
        raise DataQualityError(
            "calendar session label is invalid", code="data.provider_schema_drift"
        )
    return result


def exchange_calendar(calendar_id: str) -> _ExchangeCalendar:
    """The one calendar of an exchange its readers share: the library keeps only its last build,
    so a caller that asks it for another range makes the next reader build this one again."""
    from exchange_calendars import get_calendar  # lazy: only needed for session-day reads

    return cast(_ExchangeCalendar, get_calendar(calendar_id, start=_FIRST_DAY))


def _us_session(day: date, *, direction: str) -> date:
    return _python_date(exchange_calendar("XNYS").date_to_session(day, direction=direction))


def planned_history_floor() -> date:
    """The first session a plan's history may start on: the library's own first, twenty years
    before today, read from the one held calendar."""
    from exchange_calendars.exchange_calendar import GLOBAL_DEFAULT_START  # lazy: as above

    return _us_session(GLOBAL_DEFAULT_START.date(), direction="next")


def _us_day_start(day: date) -> datetime:
    return datetime.combine(day, time.min, _US_EXCHANGE_TZ).astimezone(UTC)


def next_us_session(day: date) -> date:
    """The first US exchange session after a day: the one that positions decided at its close are
    for."""
    return _us_session(day + timedelta(days=1), direction="next")


def nth_us_session_after(day: date, sessions: int) -> date:
    """Use the exchange schedule to date a minimum number of new sessions."""
    calendar = exchange_calendar("XNYS")
    later = calendar.schedule.loc[(day + timedelta(days=1)).isoformat() :].index
    if len(later) < sessions:
        # An explicit horizon beyond the common calendar must not replace its cached instance.
        end = day + timedelta(weeks=sessions)
        later = type(calendar)(start=day + timedelta(days=1), end=end).schedule.index
    return _python_date(later[sessions - 1])


def next_us_session_day_start(stamp: datetime) -> datetime:
    """Return the start of the first US exchange session day after the stamp's local date."""
    return _us_day_start(next_us_session(stamp.astimezone(_US_EXCHANGE_TZ).date()))


def us_session_day_window(observed_at: datetime) -> tuple[datetime, datetime]:
    """Return the civil day bounds of the latest US session on or before this observation."""
    local_day = observed_at.astimezone(_US_EXCHANGE_TZ).date()
    session = _us_session(local_day, direction="previous")
    return _us_day_start(session), _us_day_start(session + timedelta(days=1))


def _utc_clock(values: Any, field: str) -> pa.Array:
    clocks = pa.array(values)
    if not pa.types.is_timestamp(clocks.type) or clocks.type.tz is None or clocks.null_count:
        raise DataQualityError(f"{field} is not timezone-aware", code="data.provider_schema_drift")
    return clocks.cast(pa.timestamp("us", tz="UTC"), safe=False)


def _as_of(as_of_timestamp: datetime) -> datetime:
    if as_of_timestamp.tzinfo is None or as_of_timestamp.utcoffset() is None:
        raise DataQualityError(
            "as_of_timestamp must be timezone-aware", code="data.provider_schema_drift"
        )
    return as_of_timestamp.astimezone(UTC)


@dataclass(frozen=True)
class CalendarSchedule:
    """A requested date range of exchange clocks, kept while its callers take slices."""

    start: date
    end: date
    _tables: tuple[pa.Table, ...]

    def closed(self, *, start: date, end: date, as_of_timestamp: datetime) -> pa.Table:
        """Return a date slice with only sessions closed by the explicit observation clock."""
        cutoff = pa.scalar(_as_of(as_of_timestamp), type=pa.timestamp("us", tz="UTC")).value
        parts = self._slice_tables(start, end, cutoff=cutoff)
        if not parts:
            raise DataQualityError("calendar schedule is empty", code="data.snapshot_incomplete")
        return pa.concat_tables(parts)

    def through(self, end: date) -> CalendarSchedule:
        """Keep the schedule through an earlier formation by slicing its exchange arrays."""
        if end == self.end:
            return self
        return CalendarSchedule(self.start, end, self._slice_tables(self.start, end))

    def _slice_tables(
        self, start: date, end: date, *, cutoff: int | None = None
    ) -> tuple[pa.Table, ...]:
        if end < start:
            raise DataQualityError("calendar end precedes start", code="data.provider_schema_drift")
        if start < self.start or end > self.end:
            raise DataQualityError(
                "calendar slice is outside its range", code="data.snapshot_incomplete"
            )
        first_day = pa.scalar(start, type=pa.date32()).value
        last_day = pa.scalar(end, type=pa.date32()).value
        parts = []
        for table in self._tables:
            days = table.column("session_date").chunk(0).view(pa.int32()).to_numpy()
            left = int(days.searchsorted(first_day))
            right = int(days.searchsorted(last_day, side="right"))
            if cutoff is not None:
                clocks = (
                    table.column("session_close_timestamp").chunk(0).view(pa.int64()).to_numpy()
                )
                right = min(right, int(clocks.searchsorted(cutoff, side="right")))
            if right > left:
                parts.append(table.slice(left, right - left))
        return tuple(parts)


_CALENDAR_READS: ContextVar[BoundedMemo[tuple[str, ...], CalendarSchedule] | None] = ContextVar(
    "calendar_reads", default=None
)


@contextmanager
def calendar_read_scope() -> Iterator[None]:
    """Hold one range for each NYSE, Nasdaq or joint exchange set in a plan."""
    token = _CALENDAR_READS.set(BoundedMemo(capacity=3))
    try:
        yield
    finally:
        _CALENDAR_READS.reset(token)


def _held_calendar(
    held: BoundedMemo[tuple[str, ...], CalendarSchedule],
    calendar_ids: tuple[str, ...],
    *,
    start: date,
    end: date,
) -> CalendarSchedule:
    schedule = held.get(calendar_ids)
    if schedule is None or end < schedule.start or start > schedule.end:
        schedule = load_calendar_schedule(calendar_ids, start=start, end=end)
    elif start < schedule.start or end > schedule.end:
        tables = []
        if start < schedule.start:
            before = load_calendar_schedule(
                calendar_ids, start=start, end=schedule.start - timedelta(days=1)
            )
            tables.extend(before._tables)
        tables.extend(schedule._tables)
        if end > schedule.end:
            after = load_calendar_schedule(
                calendar_ids, start=schedule.end + timedelta(days=1), end=end
            )
            tables.extend(after._tables)
        # Stable venue order also keeps each venue's earlier buffers before its later ones.
        tables.sort(key=lambda part: part.column("calendar_id")[0].as_py())
        schedule = CalendarSchedule(
            min(start, schedule.start), max(end, schedule.end), tuple(tables)
        )
    held[calendar_ids] = schedule
    return schedule


def _exchange_clocks(calendar: _ExchangeCalendar, start: date, end: date) -> tuple[pa.Array, ...]:
    sessions = calendar.sessions_in_range(start, end)
    clocks = calendar.schedule.loc[sessions, ["open", "close"]]
    if not len(clocks):
        return ()
    days = pa.array(clocks.index).cast(pa.date32())
    day_values = days.view(pa.int32()).to_numpy()
    if (day_values[1:] <= day_values[:-1]).any():
        raise DataQualityError(
            "calendar schedule contains duplicates", code="data.provider_schema_drift"
        )
    return (
        days,
        _utc_clock(clocks["open"], "session_open"),
        _utc_clock(clocks["close"], "session_close"),
    )


def load_calendar_schedule(
    calendar_ids: Iterable[str], *, start: date, end: date
) -> CalendarSchedule:
    """Take each exchange's date and clock columns once for a bounded date range."""
    if end < start:
        raise DataQualityError("calendar end precedes start", code="data.provider_schema_drift")
    normalized = tuple(sorted({item.strip().upper() for item in calendar_ids}))
    if not normalized or not set(normalized).issubset(SUPPORTED_CALENDARS):
        raise DataQualityError(
            "unknown or empty calendar mapping", code="data.provider_schema_drift"
        )
    schema = calendar_schedule_schema()
    tables = []
    clock_owner: _ExchangeCalendar | None = None
    clock_columns: tuple[pa.Array, ...] = ()
    for calendar_id in normalized:
        calendar = exchange_calendar(calendar_id)
        if calendar is not clock_owner:
            clock_owner = calendar
            clock_columns = _exchange_clocks(calendar, start, end)
        if clock_columns:
            tables.append(
                pa.Table.from_arrays(
                    [pa.repeat(pa.scalar(calendar_id), len(clock_columns[0])), *clock_columns],
                    schema=schema,
                )
            )
    return CalendarSchedule(start, end, tuple(tables))


def materialize_calendar_schedule(
    calendar_ids: Iterable[str],
    *,
    start: date,
    end: date,
    as_of_timestamp: datetime,
) -> pa.Table:
    """Materialize closed sessions through an explicit as-of clock."""
    as_of = _as_of(as_of_timestamp)
    held = _CALENDAR_READS.get()
    schedule = (
        load_calendar_schedule(calendar_ids, start=start, end=end)
        if held is None or end < start
        else _held_calendar(
            held,
            tuple(sorted({item.strip().upper() for item in calendar_ids})),
            start=start,
            end=end,
        )
    )
    return schedule.closed(start=start, end=end, as_of_timestamp=as_of)


def canonicalize_calendar_schedule(table: pa.Table) -> pa.Table:
    """Check schema and unique sessions, then sort the schedule canonically."""
    if table.schema != calendar_schedule_schema():
        raise DataQualityError(
            "calendar Arrow schema differs from frozen schema",
            code="data.provider_schema_drift",
        )
    canonical = table.combine_chunks().sort_by(
        [("calendar_id", "ascending"), ("session_date", "ascending")]
    )
    keys = [
        (row["calendar_id"], row["session_date"])
        for row in canonical.select(["calendar_id", "session_date"]).to_pylist()
    ]
    if len(keys) != len(set(keys)):
        raise DataQualityError(
            "calendar schedule contains duplicates", code="data.provider_schema_drift"
        )
    return canonical
