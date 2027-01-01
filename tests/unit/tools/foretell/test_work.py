from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import date
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from alphalattice.protocols.plugin_contract.readers import Course, Forecast
from alphalattice.tools.foretell import work

TEST_SOURCE = "src/alphalattice/tools/foretell/work.py"
WEEKDAYS = np.arange(np.datetime64("2024-01-01"), np.datetime64("2027-06-01"))
WEEKDAYS = WEEKDAYS[np.is_busday(WEEKDAYS)]
COUNT = 601
"""The sessions a course has: enough to look back on 250 of them."""


def _course(name: str = "KO", *, size: float = 0.02, count: int = COUNT, **changes: Any) -> Course:
    """A price that goes up and down by the same step in turn, on a rising scale of ten steps."""
    steps = size * np.tile(np.arange(1, 11) / 10, count)[: count - 1]
    logs = np.r_[0.0, np.cumsum(steps * np.tile([1.0, -1.0], count)[: count - 1])]
    worth = np.exp(logs)
    own: dict[str, Any] = {
        "kind": "SHARE",
        "title": "Coca-Cola",
        "clock": "CLOSE",
        "sessions": WEEKDAYS[:count],
        "worth": worth[:, None],
        "index": np.ones(count),
        "price": 50.0 * worth,
        "traded": np.full(count, 2e6),
    }
    return Course(name=name, **(own | changes))


def _after(day: date, count: int) -> date:
    return np.busday_offset(day, count).item()


def _foretell(
    *found: Course,
    said: tuple[Forecast, ...] = (),
    opened: Callable[[date], bool] = lambda _day: False,
    **given: Any,
) -> Any:
    kept: list[Forecast] = []

    def keep(one: Forecast) -> Forecast | None:
        """The Host's own rule: the first said stands, and none is first once it has opened."""
        alike = (one.of, one.said, one.sessions)
        stands = [old for old in said if (old.of, old.said, old.sessions) == alike]
        if not stands and not opened(_after(one.said, 1)):
            kept.append(one)
            stands = [one]
        return stands[0] if stands else None

    told = work.answer(
        names=[one.name for one in found],
        say=lambda key, **filled: f"{key}({', '.join(map(str, filled.values()))})",
        courses=lambda _names: found,
        said_ranges=lambda name: tuple(one for one in said if one.of == name),
        session_after=_after,
        keep=keep,
        **given,
    )
    return SimpleNamespace(
        **{one: getattr(told, one) for one in told.__dataclass_fields__}, keeps=kept
    )


@pytest.mark.proves("tools.a_range_is_told_from_the_days_before_it_alone")
@pytest.mark.parametrize(("ahead", "sessions"), [("day", 1), ("week", 5), ("month", 21)])
def test_a_range_settles_after_its_span_and_widens_with_the_swing(ahead, sessions):
    """Twice the moves are twice the range; its price is the range put on the last close."""
    calm, wild = _foretell(_course(), _course("TSLA", size=0.04), ahead=ahead).subjects
    own = _course()
    last = own.sessions[-1].item()
    assert calm.facts["settles"] == _after(last, sessions).isoformat()
    low, high = (calm.figures[name].value for name in ("low", "high"))
    assert low < 0 < high
    twice = wild.figures["high"].value
    assert np.log1p(twice) == pytest.approx(2 * np.log1p(high), abs=2e-6)
    close = own.price[-1]
    assert calm.figures["low_price"].value == pytest.approx(close * (1 + low))
    assert calm.figures["high_price"].value == pytest.approx(close * (1 + high))


@pytest.mark.proves("tools.a_range_is_told_from_the_days_before_it_alone")
def test_how_ranges_held_is_replayed_on_days_none_of_them_knew():
    """The last month's returns are ten times as large: the ranges before it stand as they were,
    and the first large day falls outside its own."""
    plain = _course()
    logs = np.diff(np.log(plain.worth[:, 0]))
    logs[-1] *= 10
    worth = np.exp(np.r_[0.0, np.cumsum(logs)])
    one = _foretell(_course(worth=worth[:, None])).subjects[0].figures["held_before"]
    same = _foretell(plain).subjects[0].figures["held_before"]
    assert one.count == same.count == COUNT - 1 - work.BEGIN - work.TAIL
    lost = round(same.value * same.count) - round(one.value * one.count)
    assert lost in {0, 1}
    assert one.value < 1


@pytest.mark.proves("tools.a_range_is_told_from_the_days_before_it_alone")
def test_eight_in_ten_ranges_hold_on_returns_drawn_at_random():
    rng, held = np.random.default_rng(7), []
    for _ in range(20):
        logs = rng.normal(0.0, 0.02, COUNT - 1)
        worth = np.exp(np.r_[0.0, np.cumsum(logs)])
        told = _foretell(_course(worth=worth[:, None]), ahead="week").subjects[0]
        held.append(told.figures["held_before"].value)
    assert np.mean(held) == pytest.approx(work.CHANCE, abs=0.04)


@pytest.mark.proves("tools.a_range_is_told_from_the_days_before_it_alone")
def test_too_few_days_give_no_range_and_nothing_is_kept():
    """315 returns are the fewest; how ranges held needs ten more spans."""
    short = _foretell(_course(count=315))
    assert (short.subjects[0].figures, short.keeps) == ({}, [])
    assert [(one.figure, one.needs, one.has) for one in short.lacks] == [
        ("range", "315 daily returns", 314)
    ]
    enough = _foretell(_course(count=316))
    assert {"low", "high"} <= set(enough.subjects[0].figures)
    assert [one.figure for one in enough.lacks] == ["held_before"]
    assert (enough.lacks[0].needs, enough.lacks[0].has) == (
        "10 spans to look back on",
        0,
    )
    assert len(enough.keeps) == 1


@pytest.mark.proves("tools.a_range_is_told_from_the_days_before_it_alone")
@pytest.mark.parametrize(("ahead", "sessions"), [("day", 1), ("week", 5), ("month", 21)])
def test_no_day_is_looked_back_on_twice(ahead, sessions, monkeypatch):
    """The spans end at the last close, one begins where another ends, and one that lacks a
    price is passed, never drawn out to the next."""
    own = _course()
    told = _foretell(own, ahead=ahead).subjects[0].figures["held_before"]
    last, fewest = COUNT - 1, work.BEGIN + work.TAIL
    assert told.count == (last - fewest) // sessions
    assert told.first == own.sessions[last - told.count * sessions].item()
    worth = own.worth.copy()
    worth[last - 2 * sessions] = np.nan  # where two of them meet
    fewer = _foretell(_course(worth=worth), ahead=ahead).subjects[0].figures["held_before"]
    assert (fewer.count, fewer.first) == (told.count - 2, told.first)
    monkeypatch.setattr(work, "WINDOW", 252)  # ten years, however long the prices go back
    assert _foretell(own, ahead=ahead).subjects[0].figures["held_before"].count == 252 // sessions


@pytest.mark.proves("tools.a_range_said_before_is_marked_by_what_came")
def test_a_sectors_ranges_are_looked_back_on_as_one_said_here_is_marked():
    """Two companies rise and fall in opposite order. Bought in equal parts and left, a week
    brings 11 to 25%; weighed anew each day it would more than double, outside every range."""
    ups = np.where(np.arange(COUNT) % 2 == 0, 1.0, np.resize([1.6, 2.0, 1.8], COUNT))
    worth = np.column_stack([ups, 1.0 / ups])
    sector = _course("sector:Energy", kind="SECTOR", worth=worth, price=None, traded=None)
    begun = sector.sessions[-6].item()
    came = worth[-1] / worth[-6]
    said = Forecast(
        "sector:Energy", "sector:Energy", begun, _after(begun, 5), 5, 0.1, 0.26, 0.8, "m"
    )
    (told,) = _foretell(sector, said=(said,), ahead="week").subjects
    (mark,) = told.facts["said_before"]
    assert (mark["came"], mark["held"]) == (pytest.approx(came.mean() - 1, abs=1e-6), True)
    assert np.prod(1 + sector.daily()[-5:]) - 1 > told.figures["high"].value
    assert told.figures["held_before"].value == 1.0


@pytest.mark.proves("tools.a_range_said_before_is_marked_by_what_came")
def test_what_was_said_is_marked_by_the_closes_that_came(monkeypatch):
    """One held, one did not, one settles tomorrow; and only those of the span asked are counted."""
    own = _course()
    days = [day.item() for day in own.sessions]
    came = float(own.worth[-5, 0] / own.worth[-6, 0] - 1)

    def said(begun: int, sessions: int, low: float, high: float) -> Forecast:
        day = days[begun]
        return Forecast("KO", "KO", day, _after(day, sessions), sessions, low, high, 0.8, "m")

    earlier = (
        said(-2, 5, -0.5, 0.5),
        said(-6, 1, came + 0.01, came + 0.02),
        said(-6, 5, -0.5, 0.5),
        said(-9, 1, -0.5, 0.5),
    )
    # Add older settled ranges of other spans. Only the four newest facts shown above matter.
    history = earlier + tuple(said(-day, 5, -0.5, 0.5) for day in range(10, 258))
    known = Course.known
    scans = []

    def count_days(course):
        scans.append(course.name)
        return known(course)

    monkeypatch.setattr(Course, "known", count_days)
    (told,) = _foretell(own, said=history).subjects
    marks = told.facts["said_before"][:4]
    assert len(scans) == 1, "all 252 ranges use the same axis of priced days"
    assert [one["state"] for one in marks] == ["OPEN", "SETTLED", "SETTLED", "SETTLED"]
    assert [one.get("held") for one in marks] == [None, False, True, True]
    assert marks[1]["came"] == pytest.approx(came, abs=1e-6)
    assert (told.figures["held_since"].value, told.figures["held_since"].count) == (0.5, 2)


@pytest.mark.proves("tools.a_range_said_before_is_marked_by_what_came")
def test_a_share_without_a_close_is_marked_at_its_next_or_never():
    """Its first close within five sessions of the day marks it; a later one does not."""
    own = _course()
    begun = own.sessions[-30].item()
    said = (Forecast("KO", "KO", begun, _after(begun, 1), 1, -0.5, 0.5, 0.8, "m"),)
    for missing, state in ((3, "SETTLED"), (12, "NOT_SETTLED")):
        kept = np.r_[0 : COUNT - 29, COUNT - 29 + missing : COUNT]
        gone = _course(
            sessions=own.sessions[kept],
            worth=own.worth[kept],
            index=own.index[kept],
            price=own.price[kept],
            traded=own.traded[kept],
        )
        (told,) = _foretell(gone, said=said).subjects
        assert told.facts["said_before"][0]["state"] == state


@pytest.mark.proves("tools.a_range_is_told_from_the_days_before_it_alone")
def test_the_direction_is_refused_and_each_thing_named_is_told_and_kept():
    told = _foretell(_course(), _course("sector:Energy", kind="SECTOR", price=None, traded=None))
    assert told.deceives[0] == "direction()"
    assert "todays_list()" in told.deceives
    assert told.sentence.startswith("end(then(one_priced_off(Coca-Cola")
    assert [one.name for one in told.keeps] == ["KO", "sector:Energy"]


@pytest.mark.proves("tools.a_range_said_before_is_marked_by_what_came")
def test_a_share_that_stopped_trading_leaves_open_by_the_markets_own_days():
    """No price ever comes; the range waits five sessions of the market and is then settled no
    more."""
    own = _course(listing="listing-1")
    last = own.sessions[-1].item()
    said = Forecast("listing-1", "KO", _after(last, -1), _after(last, 1), 2, -0.5, 0.5, 0.8, "m")
    at_its_last = replace(said, said=last, settles=_after(last, 1), sessions=1)
    for market, state in ((5, "OPEN"), (6, "NOT_SETTLED")):
        later = replace(own, market=_after(last, market))
        (told,) = _foretell(later, said=(at_its_last, said), opened=lambda _day: True).subjects
        assert [one["state"] for one in told.facts["said_before"]] == [state, state]
    same_day = _foretell(replace(own, market=last), said=(at_its_last,)).subjects[0]
    assert same_day.facts["said_before"] == []


@pytest.mark.proves("tools.a_range_said_before_is_marked_by_what_came")
def test_the_same_ask_gives_the_range_that_was_kept_whatever_a_price_says_since():
    own = _course(listing="listing-1")
    first = _foretell(own)
    (kept,) = first.keeps
    assert (kept.of, kept.name, kept.method) == ("listing-1", "KO", work.METHOD)
    worth = own.worth.copy()
    worth[-1] *= 1.05
    corrected = _course(worth=worth, listing="listing-1")
    assert _foretell(corrected).keeps[0].low != kept.low
    again = _foretell(corrected, said=(kept,), opened=lambda _day: True)
    figures = again.subjects[0].figures
    assert (figures["low"].value, figures["high"].value) == (kept.low, kept.high)
    assert figures["low_price"].value == pytest.approx(own.price[-1] * (1 + kept.low))
    assert (again.keeps, again.subjects[0].facts["kept"]) == ([], True)


@pytest.mark.proves("tools.a_range_is_told_from_the_days_before_it_alone")
def test_a_range_whose_days_have_begun_is_said_so_for_each_thing_and_not_kept():
    """The first ends with the market and is kept; the second stopped five sessions before."""
    today = _course()
    old = _course("OLD", count=COUNT - 5, market=today.sessions[-1].item())
    following = _after(today.sessions[-1].item(), 1)
    told = _foretell(today, old, ahead="week", opened=lambda day: day < following)
    assert [one.facts["kept"] for one in told.subjects] == [True, False]
    assert [one.name for one in told.keeps] == ["KO"]
    assert told.following["the_newest_prices"] == {"operation": "DATA_UPDATE_PLAN"}
    assert [one for one in told.deceives if one.startswith("begun")] == [
        f"begun(Coca-Cola, {old.sessions[-1]})"
    ]


@pytest.mark.proves("tools.a_range_is_told_from_the_days_before_it_alone")
def test_ranges_side_by_side_count_from_the_last_close_all_still_trading_have() -> None:
    """One whose prices go further waits for the others and is named; one that stopped trading
    counts from its own last close and holds nobody back; an earlier range is marked to today."""
    newest, listed = WEEKDAYS[COUNT - 1].item(), WEEKDAYS[COUNT - 2].item()
    fetched = _course("VTI", title="VTI", market=newest)
    coke = _course(count=COUNT - 1, market=listed)
    gone = _course("OLD", title="OLD", count=COUNT - 40, market=listed)
    before = Forecast("VTI", "VTI", _after(newest, -1), newest, 1, -0.5, 0.5, 0.8, "an_old_way")
    told = _foretell(fetched, coke, gone, said=(before,))
    closes = [one.figures["low_price"].last for one in told.subjects]
    assert closes == [listed, listed, WEEKDAYS[COUNT - 41].item()]
    assert f"late({listed}, VTI ({newest}))" in told.deceives
    assert [one["state"] for one in told.subjects[0].facts["said_before"]] == ["SETTLED"]
    new = _course("NEW", title="NEW", market=newest)
    new = new.on(new.sessions[-1:])  # its first close comes after the others' last
    beside = _foretell(new, coke)
    assert [one.name for one in beside.subjects] == [coke.name]
    assert [(one.name, one.figure, one.has) for one in beside.lacks] == [("NEW", "range", 0)]
    assert f"late({listed}, NEW ({newest}))" in beside.deceives
    alone = _foretell(fetched)
    assert alone.subjects[0].figures["low_price"].last == newest
    assert not any(one.startswith("late(") for one in alone.deceives)


def _halted(course: Course) -> Course:
    """The same with no price two sessions before the last."""
    worth = course.worth.copy()
    worth[-3] = np.nan
    return replace(course, worth=worth)


def _walk(seed: int, last: float = 1.0, jump: float = 0.0, carried: float = 0.0) -> Course:
    """A price that walks by luck: its last five days `last` times as large, `jump` on the last but
    one, and each day carrying on that part of the day before."""
    made = np.random.default_rng(seed).normal(0.0, 0.01, COUNT - 1)
    for day in range(1, len(made)):
        made[day] += carried * made[day - 1]
    made[-5:] = 0.01 * last * np.array([1.0, -1.0, 1.0, -1.0, 1.0])
    made[-2] += jump
    worth = np.exp(np.r_[0.0, np.cumsum(made)])
    return _course(worth=worth[:, None], price=50.0 * worth)


@pytest.mark.proves("tools.a_range_is_told_from_the_days_before_it_alone")
@pytest.mark.parametrize(
    ("course", "opens", "says_risen"),
    [
        (_walk(3), "end(held(one_priced(", False),
        (_walk(3, last=3.0), "end(risen(held(one_priced(", True),
        (_halted(_walk(3, last=3.0)), "end(held(one_priced(", False),
        (_walk(3, jump=-0.12), "end(held(one_priced(", False),
        (_walk(3, carried=0.7), "end(one_priced_off(", False),
    ],
    ids=["as ever", "five large days", "a day without a price", "one jump", "moves that carry on"],
)
def test_the_sentence_says_what_such_ranges_held_and_a_swing_that_rose(course, opens, says_risen):
    """The 80% is said only where the looking back bears it out."""
    told = _foretell(course, ahead="week")
    assert told.sentence.startswith(opens)
    assert ("risen(" in told.sentence) is says_risen
