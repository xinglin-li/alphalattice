"""A market's days are its own: its week, its zone and its hours come from its file."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import exchange_calendars
import pytest

from alphalattice.capabilities.data import calendar, market_days
from alphalattice.markets import market

TEST_SOURCE = "src/alphalattice/capabilities/data/market_days.py"
NEW_YORK = market("XNYS")
RIYADH = replace(NEW_YORK, id="XSAU", mics=("XSAU",), calendar="XSAU", zone=ZoneInfo("Asia/Riyadh"))
"""Made up here from a calendar the library has: its week begins on a Sunday."""
pytestmark = pytest.mark.proves("data.a_market_counts_its_own_days")


def test_a_week_that_begins_on_a_sunday_is_counted_by_its_own_calendar() -> None:
    """Friday and Saturday are its days off, and a moment is in the day it is there."""
    week = market_days.sessions(RIYADH, date(2026, 5, 1), date(2026, 5, 10))
    assert [str(day) for day in week] == [f"2026-05-{day:02}" for day in (3, 4, 5, 6, 7, 10)]
    assert market_days.session_after(RIYADH, date(2026, 5, 7)) == date(2026, 5, 10)
    assert market_days.session_after(RIYADH, date(2026, 5, 7), 3) == date(2026, 5, 12)
    late = datetime(2026, 5, 2, 22, tzinfo=UTC)  # a Saturday in New York, past midnight in Riyadh
    assert market_days.session_of(RIYADH, late) == date(2026, 5, 3)
    assert market_days.session_of(NEW_YORK, late) == date(2026, 5, 1)
    assert market_days.day_starts(RIYADH, date(2026, 5, 3)) == datetime(2026, 5, 2, 21, tzinfo=UTC)
    opens = market_days.bell(RIYADH, date(2026, 5, 3), "open")
    assert opens == datetime(2026, 5, 3, 7, tzinfo=UTC)


@pytest.mark.parametrize("day", [date(2026, 3, 6), date(2026, 7, 2), date(2026, 11, 26)], ids=str)
def test_new_yorks_days_are_the_ones_sealed_definitions_count(day: date) -> None:
    """Across a change of the clock, a holiday and a half day alike."""
    moment = datetime(day.year, day.month, day.day, 23, 30, tzinfo=UTC)
    begun = market_days.session_of(NEW_YORK, moment)
    assert market_days.day_starts(NEW_YORK, begun) == calendar.us_session_day_window(moment)[0]
    after = market_days.session_after(NEW_YORK, day)
    assert after == calendar.next_us_session(day)
    tomorrow = calendar.next_us_session_day_start(moment)
    assert market_days.day_starts(NEW_YORK, after) == tomorrow
    assert market_days.next_day_starts(NEW_YORK, moment) == tomorrow
    assert market_days.first_session(NEW_YORK) == calendar.planned_history_floor()
    far = market_days.session_after(NEW_YORK, day, 400)  # past the end of the held calendar
    assert far == calendar.nth_us_session_after(day, 400)


def test_a_half_day_closes_at_its_own_hour_and_a_span_turned_round_has_no_day() -> None:
    """The day after Thanksgiving ends at one in the afternoon."""
    closes = market_days.bell(NEW_YORK, date(2026, 11, 27), "close")
    assert closes == datetime(2026, 11, 27, 18, tzinfo=UTC)
    assert not len(market_days.sessions(NEW_YORK, date(2026, 5, 2), date(2026, 5, 1)))


@pytest.mark.parametrize(
    ("mic", "first", "last", "closes"),
    [("XHKG", (4, 0), (5, 0), (8, 0)), ("XTKS", (2, 30), (3, 30), (6, 30))],
    ids=["hong-kong-lunch", "tokyo-lunch"],
)
def test_a_cash_market_does_not_end_at_lunch(
    mic: str, first: tuple[int, int], last: tuple[int, int], closes: tuple[int, int]
) -> None:
    """A lunch break is inside one labelled trading session with an afternoon close."""
    of = market(mic)
    day = date(2026, 5, 11)
    exchange = exchange_calendars.get_calendar(of.calendar, start="2026-05-01", end="2026-05-31")
    begins, resumes = exchange.session_break_start_end(day.isoformat())
    assert (begins, resumes, market_days.bell(of, day, "close")) == tuple(
        datetime(2026, 5, 11, *hour, tzinfo=UTC) for hour in (first, last, closes)
    )


def test_a_quote_day_uses_the_declared_midnight_and_calendar() -> None:
    """Christmas is a weekday for rates, weekends are coin days, and count rules are explicit."""
    coin, fx, futures = (market(mic) for mic in ("COIN", "FX", "FUTURES"))
    days = (date(2026, 12, 25), date(2026, 12, 27))
    assert list(market_days.sessions(coin, *days).astype(object)) == [
        days[0],
        date(2026, 12, 26),
        days[1],
    ]
    assert list(market_days.sessions(fx, *days).astype(object)) == [days[0]]
    assert market_days.session_end(coin, days[1]) == datetime(2026, 12, 28, tzinfo=UTC)
    assert coin.session_count("annual_sessions") == 365
    for of in (fx, futures):
        for name in ("annual_sessions", "year_sessions"):
            with pytest.raises(ValueError, match=rf"market.rule_unknown: {of.id} {name}"):
                of.session_count(name)
    assert market("XSHE").calendar == market("XSHG").calendar == "XSHG"
