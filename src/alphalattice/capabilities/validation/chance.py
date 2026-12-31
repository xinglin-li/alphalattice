"""How far chance alone moves the mean of days that say partly the same thing, and the mark a mean
has to pass.

The error of a mean is what it would move by if the same history had come in another order: days
that follow each other are kept together, since what stands behind one mostly stood behind the day
before, and the returns two days foretell share most of their sessions (`kept_together`).

Trying many things finds one that came out well by luck. So the mark rises with the number tried:
`bar` aims at five in a hundred for the chance that any of them passes by luck alone, however many
they are. That is its aim and not what it does: the error is itself worked out from the days. On
20,000 made-up series that know nothing, of two, four and nine years and for 1 to 63 sessions
ahead, 4.9 to 6.1 in a hundred passed as the only one tried, and the best of twenty did in 1.0 to
6.5. The mark rises, too, as the span gets shorter, since fewer runs of days know their own spread
less well; under `spoken_from` they know it too badly for any word.
"""

from __future__ import annotations

from typing import Final

import numpy as np

from .screening_statistics import FloatArray

TOGETHER: Final = 21
"""The sessions kept together when the error is worked out: a month, as the engine's own."""
SPOKEN_FROM: Final = 504
"""The fewest sessions a word is spoken over, two years: the shortest of the spans measured, on
made-up and on real returns, where the error covers what it says, as it does on every longer one."""
RUN: Final = 4
"""How many times the sessions a model looks ahead are kept together in its error."""
LEAST_RUNS: Final = 4
"""The fewest runs of days kept together that an error is trusted over."""
CHANCE: Final = 2.0
"""The errors under which a mean, or a change of it, cannot be told from chance."""
_LUCK: Final = 0.05
"""The chance aimed at of calling a file better, or worse, by luck alone."""


def error_of(days: FloatArray, *, together: int = TOGETHER) -> float | None:
    """How far the mean of `days` would move had they come in another order, `together` of them at
    a time kept as they are; None for `together` days or fewer."""
    if days.size <= together:
        return None
    around = np.concatenate((days, days[:together])) - float(days.mean())
    total = np.concatenate(([0.0], np.cumsum(around)))
    runs = (total[together : together + days.size] - total[: days.size]) / together
    return float(np.sqrt(np.mean(np.square(runs)) * together / days.size))


def bar(files: int, sessions: int, *, together: int = TOGETHER, by_luck: float = _LUCK) -> float:
    """How many errors above zero a lead over `sessions` must stand to be called better, once
    `files` were tried (Šidák, one-sided, by Student's t of the blocks the span holds): over nine
    years 1.66 for the first, 2.61 for the tenth and 3.38 for the hundredth; over two, 1.71, 2.80
    and 3.76. By the normal curve's bar, luck alone called one of a hundred files better in 13% of
    a thousand made-up sets of two years; by this one, in 4%. With `by_luck` it is where the best
    of so many files that know nothing stands, or higher, with that chance."""
    if files < 1:
        raise ValueError("a file that was tried is one of the files tried")
    from scipy.special import stdtrit  # lazy: not at the Host's start

    return float(stdtrit(sessions / together - 1.0, (1.0 - by_luck) ** (1.0 / files)))


def by_luck(errors: float, files: int, sessions: int, *, together: int = TOGETHER) -> float:
    """How often the best of so many files that know nothing stands so many errors above zero over
    `sessions`, or higher: `bar` asked the other way round. It takes them as independent, as `bar`
    does, so of files that are much alike it is more than the truth: an estimate, and no count."""
    from scipy.special import stdtr  # lazy: not at the Host's start

    return 1.0 - float(stdtr(sessions / together - 1.0, errors)) ** files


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


def in_errors(mean: float, error: float | None) -> float | None:
    """A mean in its own errors, its t; None where it has no error, or one of zero."""
    return mean / error if error else None


def mean_in_errors(days: FloatArray, *, together: int) -> tuple[float, float | None]:
    """The mean of some days and its t, by the error of days kept `together`."""
    mean = float(np.mean(days)) + 0.0  # never a minus zero
    return mean, in_errors(mean, error_of(days, together=together))


def fell(before: FloatArray, recent: FloatArray, *, together: int) -> bool:
    """Whether the mean of the `recent` days stands below that of the days `before` them by more
    than chance; never where too few stand before to know their error."""
    if not recent.size or (error := error_of(before, together=together)) is None:
        return False
    # Six months hold too few runs for an error of their own: by it, luck alone called one model
    # in seven fading at 21 sessions ahead; by that of the days before, one in thirty.
    luck = error * float(np.sqrt(1 + before.size / recent.size))
    return bool(before.mean() - recent.mean() > CHANCE * luck)


__all__ = [
    "CHANCE",
    "LEAST_RUNS",
    "RUN",
    "SPOKEN_FROM",
    "TOGETHER",
    "bar",
    "by_luck",
    "error_of",
    "fell",
    "in_errors",
    "kept_together",
    "mean_in_errors",
    "spoken_from",
]
