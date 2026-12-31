"""How far a strategy led holding its own list, and whether chance alone could have done it.

The lead is what a strategy earned a year above holding its list, on the same days and after both
paid their costs. Its error is what the lead would move by if the same history had come in another
order: days that follow each other are kept together, `TOGETHER` sessions at a time, since what a
book holds today it mostly held yesterday.

Trying many files finds one that led by luck. So the lead a file must show rises with the number of
files tried before it: `bar` aims at five in a hundred for the chance that any of them is called
better by luck alone, however many they are, and came to between 1.0 and 6.5 where it was measured
(`chance`). It rises, too, as the span gets shorter, since fewer blocks know their own spread less
well.

A model is read by the same words: its mean rank correlation in the lead's place, and more days
kept together, since the returns two days foretell share most of their sessions (`together`).

The words assume an edge that holds over the whole span. One that comes and goes for months is
called better by luck two to three times too often, and no longer block cures it. A span under
`SPOKEN_FROM` holds too few blocks for the error to be right, so it gets no word at all.

Better is said only where each past day was read on the members the list had that day. Today's list
holds a company through the years whose rise put it there, and has lost those that failed, so a file
that finds such companies leads by far more than luck gives and has found nothing. There the lead
and its error stand as they are, and the word is that it cannot be told (`UNTOLD_SAID`).

The bar counts files and does not see what they are made of. A file joined from the best of those
before it leads by the luck they were chosen for, so better is said only where what it adds to them
(`spanning.added`) passes the bar as well, by the error of its whole lead at the least: files joined
into one trade less, and what that saves is as steady as it is small. Where only the whole lead
passes, the word is that it cannot be told from the files before it (`REPEATS_SAID`).
"""

from __future__ import annotations

from bisect import bisect_left
from enum import StrEnum
from functools import partial
from typing import Final, NamedTuple

import numpy as np

from alphalattice.capabilities.domain_contracts.runtime_resources import message_entries
from alphalattice.capabilities.portfolio_backtesting.active_metrics import (
    TRADING_SESSIONS_PER_YEAR,
)
from alphalattice.capabilities.portfolio_backtesting.contracts import FloatArray
from alphalattice.capabilities.validation.chance import TOGETHER, bar, error_of, spoken_from


class Word(StrEnum):
    """What a file's result means, derived each time it is read and kept nowhere."""

    DID_NOT_RUN = "did not run"
    TOO_SHORT = "the span is too short to tell"
    BETTER = "better"
    UNTOLD = "cannot be told on this list"
    """It leads as a better one would, on a list of today's members."""
    REPEATS = "cannot be told from the files before it"
    """It leads as a better one would, by what files judged before it had already shown."""
    WORSE = "worse"
    LUCK = "cannot be told from luck"


UNTOLD_SAID: Final = message_entries()["report.strategy.untold"]["words"]["en"]
"""What a person or an agent reads where the word is `UNTOLD`, the same everywhere."""
UNTOLD_WAY: Final = message_entries()["report.strategy.untold_way"]["words"]["en"]
"""Where it can be told. The sectors of those earlier days are not known, which a file that learns
needs; a model and a study read today's members on every list."""


REPEATS_SAID: Final = message_entries()["report.strategy.repeats"]["words"]["en"]
"""What a person or an agent reads where the word is `REPEATS`, the same everywhere."""


MANY: Final = 100
"""The most tries `tries_borne` tells apart: this many says so many or more."""


class Lead(NamedTuple):
    """A strategy's yearly return above holding its list, and that number's error."""

    yearly: float
    error: float | None
    """None over `TOGETHER` sessions or fewer, which hold no two runs of them to compare."""


class Adds(NamedTuple):
    """What a file earned a year beyond the files judged before it, and that number's error."""

    yearly: float
    error: float | None
    sessions: int | None = None
    """How many of the file's sessions it stands on; None for all of them."""


def lead(
    strategy: FloatArray,
    held_list: FloatArray,
    *,
    annual_sessions: float = TRADING_SESSIONS_PER_YEAR,
    together: int = TOGETHER,
) -> Lead:
    """The lead of a strategy's daily returns over its list's, both after costs, on the same days.

    The error is the one a circular block bootstrap of the daily difference tends to, worked out
    and not drawn: the spread of the mean of every run of `TOGETHER` sessions, over the square root
    of how many such runs the days hold. A span of `TOGETHER` sessions or fewer has a lead and no
    error.
    """
    ahead = np.asarray(strategy, dtype=np.float64) - np.asarray(held_list, dtype=np.float64)
    if ahead.ndim != 1 or not ahead.size:
        raise ValueError("a lead is of sessions, one after another")
    found = error_of(ahead, together=together)
    return Lead(
        float(ahead.mean()) * annual_sessions,
        None if found is None else found * annual_sessions,
    )


def tries_borne(found: Lead, sessions: int, *, together: int = TOGETHER) -> int:
    """How many files could have been tried, at the most, for a lead over `sessions` still to pass
    its bar: none where it does not pass as the only one, and `MANY` where it passes as one of
    that many or more. It is what can be said of a lead whose maker tried nobody knows how many. A
    lead over longer stretches than a session has as many of them, and keeps `together` so many."""
    if not found.error:
        return 0
    errors = found.yearly / found.error
    needs = partial(bar, sessions=sessions, together=together)
    return bisect_left(range(1, MANY + 1), errors, key=needs)


def added_needs(found: Lead, adds: Adds, files: int, sessions: int) -> float:
    """What a file must add to those before it, once `files` were tried, for its lead over
    `sessions` to be more than theirs.

    That it is asked at all is the published spanning test; that it is held to the wider of its own
    error and the whole lead's is ours. By its own error alone, the ten best of a hundred files
    joined into one that saved 0.3 points a year of trading passed in 78 to 100% of the trials, on
    real returns with no edge: the saving is tiny, and so steady that no error is left. By the
    wider, none did, and a true edge of two deviations a year was still found in 86.5% of them over
    five years, where its own error alone found 88%."""
    over = sessions if adds.sessions is None else adds.sessions
    return bar(files, over) * max(adds.error or 0.0, found.error or 0.0)


def word(
    found: Lead | None,
    files: int,
    sessions: int,
    *,
    adds: Adds | None,
    todays_members: bool,
    together: int = TOGETHER,
) -> Word:
    """What a lead over `sessions` means once `files` were tried; None is a file that did not
    run. `adds` is what it adds to the files judged before it, and None where nothing was set
    against them: a model, a study, and a file judged before that was asked. `todays_members`
    says whether past days were read on the list as it is today, which its reader learns from what
    was kept of it: where nothing says, they were."""
    if found is None:
        return Word.DID_NOT_RUN
    if found.error is None or sessions < spoken_from(together):
        return Word.TOO_SHORT
    if found.yearly > bar(files, sessions, together=together) * found.error:
        if todays_members:
            return Word.UNTOLD
        repeats = adds is not None and adds.yearly <= added_needs(found, adds, files, sessions)
        return Word.REPEATS if repeats else Word.BETTER
    if found.yearly < -bar(1, sessions, together=together) * found.error:
        return Word.WORSE
    return Word.LUCK


__all__ = [
    "MANY",
    "REPEATS_SAID",
    "UNTOLD_SAID",
    "UNTOLD_WAY",
    "Adds",
    "Lead",
    "Word",
    "added_needs",
    "lead",
    "tries_borne",
    "word",
]
