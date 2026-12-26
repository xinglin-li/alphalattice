"""How far a strategy led holding its own list, and whether chance alone could have done it.

The lead is what a strategy earned a year above holding its list, on the same days and after both
paid their costs. Its error is what the lead would move by if the same history had come in another
order: days that follow each other are kept together, `TOGETHER` sessions at a time, since what a
book holds today it mostly held yesterday.

Trying many files finds one that led by luck. So the lead a file must show rises with the number of
files tried before it: with `bar`, the chance that any of them is called better by luck alone is
one in twenty, however many they are. It rises, too, as the span gets shorter, since fewer blocks
know their own spread less well.

A model is read by the same words: its mean rank correlation in the lead's place, and more days
kept together, since the returns two days foretell share most of their sessions (`together`).

The words assume an edge that holds over the whole span. One that comes and goes for months is
called better by luck two to three times too often, and no longer block cures it. A span under
`SPOKEN_FROM` holds too few blocks for the error to be right, so it gets no word at all.

Better is said only where each past day was read on the members the list had that day. Today's list
holds a company through the years whose rise put it there, and has lost those that failed, so a file
that finds such companies leads by far more than luck gives and has found nothing. There the lead
and its error stand as they are, and the word is that it cannot be told (`UNTOLD_SAID`).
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
RUN: Final = 4
"""How many times the sessions a model looks ahead are kept together in its error."""
LEAST_RUNS: Final = 4
"""The fewest runs of days kept together that an error is trusted over."""
_LUCK: Final = 0.05
"""The chance taken of calling a file better, or worse, by luck alone."""


class Word(StrEnum):
    """What a file's result means, derived each time it is read and kept nowhere."""

    DID_NOT_RUN = "did not run"
    TOO_SHORT = "the span is too short to tell"
    BETTER = "better"
    UNTOLD = "cannot be told on this list"
    """It leads as a better one would, on a list of today's members."""
    WORSE = "worse"
    LUCK = "cannot be told from luck"


UNTOLD_SAID: Final = (
    "Whether it is better cannot be told on this list: it holds today's companies in years before"
    " they joined it, and those that left are missing."
)
"""What a person or an agent reads where the word is `UNTOLD`, the same everywhere."""
UNTOLD_WAY: Final = (
    "A strategy file that does not learn from the past can be judged in a workspace of the"
    " Nasdaq-100, whose members are known for each day."
)
"""Where it can be told. The sectors of those earlier days are not known, which a file that learns
needs; a model and a study read today's members on every list."""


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
    found = error_of(ahead)
    return Lead(
        float(ahead.mean()) * TRADING_SESSIONS_PER_YEAR,
        None if found is None else found * TRADING_SESSIONS_PER_YEAR,
    )


def error_of(days: FloatArray, *, together: int = TOGETHER) -> float | None:
    """How far the mean of `days` would move had they come in another order, `together` of them at
    a time kept as they are; None for `together` days or fewer."""
    if days.size <= together:
        return None
    around = np.concatenate((days, days[:together])) - float(days.mean())
    total = np.concatenate(([0.0], np.cumsum(around)))
    runs = (total[together : together + days.size] - total[: days.size]) / together
    return float(np.sqrt(np.mean(np.square(runs)) * together / days.size))


def bar(files: int, sessions: int, *, together: int = TOGETHER) -> float:
    """How many errors above zero a lead over `sessions` must stand to be called better, once
    `files` were tried (Šidák, one-sided, by Student's t of the blocks the span holds): over nine
    years 1.66 for the first, 2.61 for the tenth and 3.38 for the hundredth; over two, 1.71, 2.80
    and 3.76. By the normal curve's bar, luck alone called one of a hundred files better in 13% of
    a thousand made-up sets of two years; by this one, in 4%."""
    if files < 1:
        raise ValueError("a file that was tried is one of the files tried")
    from scipy.special import stdtrit  # lazy: not at the Host's start

    return float(stdtrit(sessions / together - 1.0, (1.0 - _LUCK) ** (1.0 / files)))


def word(
    found: Lead | None,
    files: int,
    sessions: int,
    *,
    todays_members: bool,
    together: int = TOGETHER,
) -> Word:
    """What a lead over `sessions` means once `files` were tried; None is a file that did not
    run. `todays_members` says whether past days were read on the list as it is today, which its
    reader learns from what was kept of it: where nothing says, they were."""
    if found is None:
        return Word.DID_NOT_RUN
    if found.error is None or sessions < spoken_from(together):
        return Word.TOO_SHORT
    if found.yearly > bar(files, sessions, together=together) * found.error:
        return Word.UNTOLD if todays_members else Word.BETTER
    if found.yearly < -bar(1, sessions, together=together) * found.error:
        return Word.WORSE
    return Word.LUCK


def kept_together(ahead: int) -> int:
    """How many sessions stay together in the error of a model that looks so many ahead: the
    returns of two days share most of their sessions, so days nearer than that say the same thing
    twice. Of a hundred models whose scores say nothing, read over nine years at 21 sessions
    ahead, luck alone called one better in 4% of made-up sets; by a study's own t and the normal
    curve, in 36%."""
    return max(TOGETHER, RUN * ahead)


def spoken_from(together: int) -> int:
    """The fewest sessions a word is spoken over when so many days are kept together."""
    return max(SPOKEN_FROM, LEAST_RUNS * together)


__all__ = [
    "SPOKEN_FROM",
    "TOGETHER",
    "UNTOLD_SAID",
    "UNTOLD_WAY",
    "Lead",
    "Word",
    "bar",
    "error_of",
    "kept_together",
    "lead",
    "spoken_from",
    "word",
]
