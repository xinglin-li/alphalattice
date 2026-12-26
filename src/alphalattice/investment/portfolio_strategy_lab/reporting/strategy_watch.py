"""Whether a strategy at work does as its history promised, and since when it does not.

What is read is each day's excess, the strategy's return less its own benchmark's, both after
costs, as it compounds. The history gives two things, once, on the day the strategy goes to work:

- The usual range of the excess by days at work: eight in ten for one new day read alone. It is
  worked out and not drawn, from how far the history's own days and runs of days spread and from
  the error of its mean. A day outside it says little: a healthy strategy stands below it on some
  day of its first 75 in four cases of ten.
- The bar of the alarm. The alarm is a running sum (CUSUM) of how far each day fell short of the
  history's mean, in the history's own deviations, less a slack each day; it never goes below
  zero. The bar is the height that one healthy strategy in ten reaches within a year, found by
  drawing the history again a run of days at a time.

The alarm speaks once, when the sum passes the bar, and names the day the sum last stood at zero as
the day the change began. It is silent again only once the sum has come back to zero.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from statistics import NormalDist
from typing import Any, Final, NamedTuple

import numpy as np

from alphalattice.capabilities.portfolio_backtesting.active_metrics import (
    TRADING_SESSIONS_PER_YEAR,
    sample_deviation,
)
from alphalattice.capabilities.portfolio_backtesting.contracts import FloatArray
from alphalattice.capabilities.portfolio_backtesting.metrics import (
    evaluate_net_simple_return_path,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_lead import TOGETHER

NEEDED: Final = 20
"""The forward days before anything is said of the range or the alarm."""
A_YEAR: Final = int(TRADING_SESSIONS_PER_YEAR)
"""The fewest sessions a history promises anything by, and those the bar is set over."""
IN_RANGE: Final = 0.8
"""How often one new day's excess since it went to work lies in the usual range."""
_WIDE: Final = NormalDist().inv_cdf(1 - (1 - IN_RANGE) / 2)
SPEAKS: Final = 0.1
"""The share of healthy strategies the alarm speaks of within a year."""
SLACK: Final = 0.1
"""How many deviations a day may fall short before it counts. Of 0, 0.05, 0.1, 0.15, 0.2 and 0.3,
on the shipped strategy's history, this one finds a fall of 0.2 to 0.3 deviations a day soonest:
110 and 69 days in the middle, against 124 and 87 without any."""
DRAWN: Final = 40_000
"""The years the bar is set by: enough that another set moves the share that speaks by less than
half a point."""
_DIGITS: Final = 6


class State(StrEnum):
    """What the platform says of a strategy at work."""

    USUAL = "USUAL"
    BELOW = "BELOW_ITS_HISTORY"
    TOO_FEW_DAYS = "TOO_FEW_DAYS"
    NOT_READABLE = "NOT_READABLE"


@dataclass(frozen=True, slots=True)
class Promise:
    """What a history says a strategy will do, worked out once."""

    sessions: int
    mean: float
    """The day's mean excess, as it compounds."""
    deviation: float
    """One day's deviation from it, the alarm's own unit."""
    spreads: tuple[float, ...]
    """How far the excess of 1, 2, … `TOGETHER` days one after another stands from its mean."""
    bar: float
    deepest_fall: float
    """The deepest fall of the strategy's own value after costs, below zero."""


class WorkedDay(NamedTuple):
    """One forward day: the session it was entered on, and both returns after costs."""

    day: str
    ours: float
    beside: float


def promised(ours: FloatArray, beside: FloatArray, *, identity: str) -> Promise:
    """What a history of daily returns after costs promises, the bar drawn by the strategy's own
    `identity`, a tagged digest, so the same history always gives the same bar.

    Raises:
        ValueError: The history holds fewer than `A_YEAR` sessions, or its excess never moves.
    """
    excess = np.log1p(np.asarray(ours, dtype=np.float64) - np.asarray(beside, dtype=np.float64))
    if excess.ndim != 1 or excess.size < A_YEAR:
        raise ValueError("strategy_watch.history_too_short")
    mean, deviation = float(excess.mean()), sample_deviation(excess, ours, beside)
    if not deviation:
        raise ValueError("strategy_watch.history_has_no_excess")
    around = np.concatenate((excess, excess[:TOGETHER])) - mean
    total = np.concatenate(([0.0], np.cumsum(around)))
    spreads = (
        np.sqrt(np.mean(np.square(total[days : days + excess.size] - total[: excess.size])))
        for days in range(1, TOGETHER + 1)
    )
    path = evaluate_net_simple_return_path(net_simple_returns=np.asarray(ours, dtype=np.float64))
    return Promise(
        excess.size,
        mean,
        deviation,
        tuple(map(float, spreads)),
        _bar((mean - excess) / deviation - SLACK, identity),
        -float(path.maximum_drawdown),
    )


def _bar(short: FloatArray, identity: str) -> float:
    """The height the running sum of one healthy year in ten reaches, `TOGETHER` sessions of the
    history drawn at a time and kept in their order."""
    draw = np.random.default_rng(list(bytes.fromhex(identity.rpartition(":")[2])))
    held = highest = np.zeros(DRAWN)
    for day in range(A_YEAR):
        if not day % TOGETHER:
            first = draw.integers(0, short.size, size=DRAWN)
        held = np.maximum(0.0, held + short[(first + day % TOGETHER) % short.size])
        highest = np.maximum(highest, held)
    return float(np.quantile(highest, 1.0 - SPEAKS))


def usual(promise: Promise, days: int) -> dict[str, float]:
    """The low, the middle and the high of the excess after so many days at work."""
    whole = promise.spreads[-1]  # of a run; runs apart from each other add up
    spread = promise.spreads[days - 1] if days <= TOGETHER else whole * math.sqrt(days / TOGETHER)
    error = days * whole / math.sqrt(TOGETHER * promise.sessions)
    wide = _WIDE * math.hypot(spread, error)
    middle = days * promise.mean
    return {
        name: _came(at)
        for name, at in (("low", middle - wide), ("middle", middle), ("high", middle + wide))
    }


def read_watch(promise: Promise, days: Sequence[WorkedDay], *, course: bool) -> dict[str, Any]:
    """What a strategy's forward days say beside its promise.

    Args:
        promise: What its history gave on the day it went to work.
        days: Its forward days in order; a day that is none of them is no part of any figure.
        course: Whether each day is told too.

    Returns:
        `state` and `below_since`; its excess since it went to work and over its last month
        (`since_work`, `last_month`), each beside its `usual` range; its `fall` from the highest
        day since it went to work beside the deepest of its history; the `alarm`'s sum beside its
        bar and the day it spoke; and, where asked, its `course`, each day with the day its change
        began while the alarm spoke of one (`below`). Under `NEEDED` days no range is given and no
        alarm.
    """
    told = len(days) >= NEEDED
    excess = [math.log1p(day.ours - day.beside) for day in days]
    since: list[float] = np.cumsum(excess).tolist()
    level: FloatArray = np.cumprod([1.0 + day.ours for day in days])
    falls = (level / np.maximum.accumulate(np.maximum(level, 1.0)) - 1.0).tolist()
    alarms = _alarms(promise, days, excess) if told else [None] * len(days)
    month, last = excess[-TOGETHER:], alarms[-1] if days else None
    below = [None if one is None or one.spoke_on is None else one.since for one in alarms]
    state = State.TOO_FEW_DAYS if not told else State.BELOW if below[-1] else State.USUAL
    return {
        "state": state.value,
        "below_since": below[-1] if days else None,
        "since_work": _beside(since[-1], usual(promise, len(days)) if told else None)
        if days
        else None,
        "last_month": _beside(sum(month), usual(promise, len(month)) if told else None)
        | {"days": len(month), "from": days[-len(month)].day}
        if days
        else None,
        "fall": {
            "now": round(falls[-1], _DIGITS) if days else None,
            "deepest_of_history": round(promise.deepest_fall, _DIGITS),
        },
        "alarm": None
        if last is None
        else {
            "sum": round(last.sum, _DIGITS),
            "bar": round(promise.bar, _DIGITS),
            "spoke_on": last.spoke_on,
        },
    } | (
        {
            "course": [
                {
                    "day": day.day,
                    **_beside(value, usual(promise, at) if told else None),
                    "fall": round(fall, _DIGITS),
                    "below": spell,
                }
                for at, (day, value, fall, spell) in enumerate(
                    zip(days, since, falls, below, strict=True), 1
                )
            ]
        }
        if course
        else {}
    )


class _Alarm(NamedTuple):
    """The running sum after a day, the day it last stood at zero, and the day it spoke, None
    while it is silent."""

    sum: float
    since: str
    spoke_on: str | None


def _alarms(promise: Promise, days: Sequence[WorkedDay], excess: Sequence[float]) -> list[_Alarm]:
    """The alarm as it stood after each day."""
    held, since, spoke = 0.0, days[0].day, None
    found = []
    for day, value in zip(days, excess, strict=True):
        held = max(0.0, held + (promise.mean - value) / promise.deviation - SLACK)
        if held == 0.0:
            since, spoke = day.day, None
        elif spoke is None and held > promise.bar:
            spoke = day.day
        found.append(_Alarm(held, since, spoke))
    return found


def _beside(excess: float, range_: dict[str, float] | None) -> dict[str, Any]:
    return {"excess": _came(excess), "usual": range_}


def _came(excess: float) -> float:
    return round(math.expm1(excess), _DIGITS)


__all__ = ["NEEDED", "Promise", "State", "WorkedDay", "promised", "read_watch", "usual"]
