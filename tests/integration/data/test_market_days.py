"""A market's days are its own: its week, its zone and its hours come from its file."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from threading import Barrier
from zoneinfo import ZoneInfo

import exchange_calendars
import pandas
import pytest
from pandas import Timestamp

from alphalattice.capabilities.data import calendar, market_days
from alphalattice.capabilities.data.errors import DataQualityError
from alphalattice.capabilities.domain_contracts.bounded_memo import BoundedMemo
from alphalattice.markets import MARKETS, market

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


def test_shanghais_year_is_the_one_its_exchange_announced() -> None:
    """The first days of 2027 and the spring holiday, by the notice, and Shenzhen's say the same."""
    of, last = market("XSHG"), date(2026, 12, 31)
    assert market_days.session_after(of, last) == date(2027, 1, 4)
    spring = market_days.sessions(of, date(2027, 2, 4), date(2027, 2, 16)).tolist()
    assert spring == [date(2027, 2, 4), date(2027, 2, 15), date(2027, 2, 16)]
    span = calendar.recorded_schedule("XSHG", last, date(2027, 1, 5)).index
    assert [str(day.date()) for day in span] == ["2026-12-31", "2027-01-04", "2027-01-05"]
    assert [one.days for one in of.closures] == [one.days for one in market("XSHE").closures]


def test_threads_that_ask_first_at_once_are_answered_alike(monkeypatch: pytest.MonkeyPatch) -> None:
    """Three markets asked cold by eight threads. The library's own table stays as it was."""
    table = {code: type(exchange_calendars.get_calendar(code)) for code in ("XSHG", "XTKS")}
    monkeypatch.setattr(calendar, "CALENDARS_HELD", BoundedMemo(capacity=16))
    began = Barrier(8)

    def ask(place: int) -> tuple[date, int]:
        of = market(("XSHG", "XSHE", "XTKS")[place % 3])
        began.wait(timeout=30)
        return market_days.session_after(of, date(2026, 12, 31)), id(
            calendar.exchange_calendar(of.calendar)
        )

    with ThreadPoolExecutor(8) as threads:
        told = list(threads.map(ask, range(8)))
    assert {day for day, _ in told} == {date(2027, 1, 4)}
    assert len({held for _, held in told}) == 2  # Shanghai's is Shenzhen's too
    assert all(type(exchange_calendars.get_calendar(one)) is kind for one, kind in table.items())


def test_a_year_no_exchange_announced_is_unknown_by_name_and_never_guessed() -> None:
    """Days that are known are told, across the end of the record too; a day after it is refused."""
    shanghai = type(exchange_calendars.get_calendar("XSHG", end="2026-12-31"))
    ends = classmethod(lambda cls: Timestamp("2026-12-31"))
    made_up = type("Ended", (shanghai,), {"bound_max": ends})
    exchange_calendars.register_calendar_type("XEND", made_up, force=True)
    of = replace(market("XSHG"), id="XEND", mics=("XEND",), calendar="XEND", closures=())
    known, after = [date(2026, 12, day) for day in (30, 31)], date(2027, 1, 4)
    assert market_days.sessions(of, known[0], after).tolist() == known
    span = calendar.recorded_schedule("XEND", known[1], after).index
    assert [day.date() for day in span] == known[1:]
    noon = datetime(2027, 1, 4, 4, tzinfo=UTC)
    assert market_days.session_of(of, noon) == known[1]
    assert market_days.unrecorded(of, noon) == 2027
    assert market_days.unrecorded(of, noon - timedelta(days=7)) is None
    for ask in (
        lambda: market_days.session_after(of, known[1]),
        lambda: market_days.sessions(of, after, after),
        lambda: calendar.recorded_schedule("XEND", after, after + timedelta(days=9)),
    ):
        with pytest.raises(DataQualityError, match="The 2027 trading days of XEND") as refused:
            ask()
        assert refused.value.failure.code == "data.market_days_not_recorded:2027, XEND"


@pytest.mark.parametrize("code", ["XNYS", "XHKG", "XTKS", "XLON"], ids=str)
def test_a_calendar_that_records_a_span_gives_the_librarys_own(
    code: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing is laid over a calendar whose market declares no year."""
    span = date(2026, 12, 20), date(2027, 1, 9)
    own = exchange_calendars.get_calendar(code, start=span[0], end=span[1]).schedule
    held, built = calendar.exchange_calendar(code), []
    monkeypatch.setattr(type(held), "__init__", lambda *of, **_: built.append(of))
    told = calendar.recorded_schedule(code, *span)
    pandas.testing.assert_frame_equal(told, own, check_freq=False)
    assert not built, "the one calendar every reader shares holds these days already"
    assert not MARKETS[code].closures


LEAST_AHEAD = 60
"""How many sessions of a market are to be recorded ahead of a day a release may go out on."""
ANNOUNCED = {"XSHG": (12, 26)}
"""Where an exchange tells a year's days late in the year before, the day its notice is out by:
Shanghai's came on 2025-12-22 and 2026-12-23. Before it nobody can record the year."""


def _short_of_days(today: date) -> list[str]:
    """The calendars with too few sessions recorded, whose exchange has said more by today."""
    short = []
    for code in sorted({one.calendar for one in MARKETS.values()}):
        end = today + timedelta(days=2 * LEAST_AHEAD)
        ahead = len(calendar.recorded_schedule(code, today, end))
        if ahead < LEAST_AHEAD and (today.month, today.day) >= ANNOUNCED.get(code, (1, 1)):
            short.append(f"{code}: {ahead} sessions recorded after {today}")
    return short


def test_no_release_goes_out_with_a_market_whose_days_end_soon() -> None:
    """Red: put the year the exchange announced in its market's file (`closures`)."""
    assert not _short_of_days(date.today())
    ends = calendar.last_recorded_day(calendar.exchange_calendar("XSHG"))
    assert ends is not None and not _short_of_days(date(ends.year, 12, 25))
    (short,) = _short_of_days(date(ends.year, 12, 27))
    assert short.startswith("XSHG: ")
