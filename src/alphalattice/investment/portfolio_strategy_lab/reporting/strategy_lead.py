"""How far a strategy led holding its own list, and whether chance alone could have done it.

The lead is what a strategy earned a year above holding its list, on the same days and after both
paid their costs. Its error is what the lead would move by if the same history had come in another
order: days that follow each other are kept together, `TOGETHER` sessions at a time, since what a
book holds today it mostly held yesterday.

Trying many files finds one that led by luck. So the lead a file must show rises with the number of
files tried before it: with `bar`, the chance that any of them is called better by luck alone is
one in twenty, however many they are. It rises, too, as the span gets shorter, since fewer blocks
know their own spread less well.

The words assume an edge that holds over the whole span. One that comes and goes for months is
called better by luck two to three times too often, and no longer block cures it. A span under
`SPOKEN_FROM` holds too few blocks for the error to be right, so it gets no word at all.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Final, NamedTuple

import numpy as np

from alphalattice.capabilities.portfolio_backtesting.active_metrics import (
    TRADING_SESSIONS_PER_YEAR,
)
from alphalattice.capabilities.portfolio_backtesting.contracts import FloatArray

TOGETHER: Final = 21
"""The sessions kept together when the error is worked out: a month, as the engine's own."""
SPOKEN_FROM: Final = 504
"""The fewest sessions a word is spoken over, two years: the shortest of the spans measured, on
made-up and on real returns, where the error covers what it says, as it does on every longer one."""
_LUCK: Final = 0.05
"""The chance taken of calling a file better, or worse, by luck alone."""


class Word(StrEnum):
    """What a file's result means, derived each time it is read and kept nowhere."""

    DID_NOT_RUN = "did not run"
    TOO_SHORT = "the span is too short to tell"
    BETTER = "better"
    WORSE = "worse"
    LUCK = "cannot be told from luck"


class Lead(NamedTuple):
    """A strategy's yearly return above holding its list, and that number's error."""

    yearly: float
    error: float | None
    """None over `TOGETHER` sessions or fewer, which hold no two runs of them to compare."""


def lead(strategy: FloatArray, held_list: FloatArray) -> Lead:
    """The lead of a strategy's daily returns over its list's, both after costs, on the same days.

    The error is the one a circular block bootstrap of the daily difference tends to, worked out
    and not drawn: the spread of the mean of every run of `TOGETHER` sessions, over the square root
    of how many such runs the days hold. A span of `TOGETHER` sessions or fewer has a lead and no
    error.
    """
    ahead = np.asarray(strategy, dtype=np.float64) - np.asarray(held_list, dtype=np.float64)
    if ahead.ndim != 1 or not ahead.size:
        raise ValueError("a lead is of sessions, one after another")
    mean = float(ahead.mean())
    if ahead.size <= TOGETHER:
        return Lead(mean * TRADING_SESSIONS_PER_YEAR, None)
    total = np.concatenate(([0.0], np.cumsum(np.concatenate((ahead, ahead[:TOGETHER])) - mean)))
    runs = (total[TOGETHER : TOGETHER + ahead.size] - total[: ahead.size]) / TOGETHER
    error = float(np.sqrt(np.mean(np.square(runs)) * TOGETHER / ahead.size))
    return Lead(mean * TRADING_SESSIONS_PER_YEAR, error * TRADING_SESSIONS_PER_YEAR)


def bar(files: int, sessions: int) -> float:
    """How many errors above zero a lead over `sessions` must stand to be called better, once
    `files` were tried (Šidák, one-sided, by Student's t of the blocks the span holds): over nine
    years 1.66 for the first, 2.61 for the tenth and 3.38 for the hundredth; over two, 1.71, 2.80
    and 3.76. By the normal curve's bar, luck alone called one of a hundred files better in 13% of
    a thousand made-up sets of two years; by this one, in 4%."""
    if files < 1:
        raise ValueError("a file that was tried is one of the files tried")
    from scipy.special import stdtrit  # lazy: not at the Host's start

    return float(stdtrit(sessions / TOGETHER - 1.0, (1.0 - _LUCK) ** (1.0 / files)))


def word(found: Lead | None, files: int, sessions: int) -> Word:
    """What a lead over `sessions` means once `files` were tried; None is a file that did not
    run."""
    if found is None:
        return Word.DID_NOT_RUN
    if sessions < SPOKEN_FROM or found.error is None:
        return Word.TOO_SHORT
    if found.yearly > bar(files, sessions) * found.error:
        return Word.BETTER
    if found.yearly < -bar(1, sessions) * found.error:
        return Word.WORSE
    return Word.LUCK


__all__ = ["SPOKEN_FROM", "TOGETHER", "Lead", "Word", "bar", "lead", "word"]
