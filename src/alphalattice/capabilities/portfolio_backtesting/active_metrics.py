"""What a path does beside another: its beta and its information ratio, each computed here alone,
and the deviation every ratio divides by.

Simple returns throughout, not log. The active return of a portfolio against a benchmark is the
difference of their simple returns; differencing log returns gives the log of the wealth *ratio*,
which agrees only in the limit of small moves and is not what a tracking error means.

The module reads nothing but numpy, so a factor that takes its beta from here is not touched by an
edit to the path metrics beside it.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

import numpy as np
import numpy.typing as npt

type FloatArray = npt.NDArray[np.float64]

TRADING_SESSIONS_PER_YEAR = 252.0
ROUNDINGS = 64
"""The most that arithmetic alone moves a number, in roundings of the largest it was worked out
from: some tens of sums and products stand behind a book's return for a day."""


def sample_deviation(values: FloatArray, *worked_from: FloatArray) -> float:
    """How far `values` spread around their mean (ddof=1), and zero where that is only rounding.

    The mean of two hundred copies of one float is not that float, so a path that never moves has
    a deviation near a rounding of its own size, and a ratio over it is some 1e16 without a word.

    Args:
        values: At least two observations.
        worked_from: The series `values` are a difference of, whose size their rounding has.

    Returns:
        The deviation, or 0.0 when it is no more than `ROUNDINGS` roundings of the largest of these
        numbers.
    """
    deviation = float(np.std(values, ddof=1))
    return 0.0 if _is_rounding(deviation, values, *worked_from) else deviation


def _is_rounding(deviation: float, *worked_from: FloatArray) -> bool:
    largest = max(float(max(one.max(), -one.min())) for one in worked_from)
    return deviation <= ROUNDINGS * float(np.finfo(np.float64).eps) * largest


def beta(returns: FloatArray, benchmark: FloatArray) -> float | None:
    """The covariance of a path with its benchmark over the benchmark's variance (ddof=1).

    Args:
        returns: The path's simple returns, one a session.
        benchmark: The benchmark's, on the same sessions.

    Returns:
        The beta, or None when the benchmark did not move or has fewer than two sessions.

    Raises:
        ValueError: The two paths are not of one length.
    """
    if returns.shape != benchmark.shape:
        raise ValueError("portfolio_backtesting.active_axis_invalid")
    if benchmark.size < 2:
        return None
    variance = float(np.var(benchmark, ddof=1))
    if _is_rounding(math.sqrt(variance), benchmark):
        return None
    return float(np.cov(returns, benchmark, ddof=1)[0, 1] / variance)


def window_beta(returns: FloatArray, benchmark: FloatArray) -> float:
    """`beta` for one of a factor's many windows: a quarter of its time, and no refusal.

    The same slope from sums that no degree of freedom divides, so the two agree to rounding and
    not to the bit. A factor's stored values hold this form's bits, a portfolio's hold `beta`'s.

    Args:
        returns: The window's returns.
        benchmark: The benchmark's, of the same length and order.

    Returns:
        The slope; NaN where the benchmark is flat.
    """
    x = returns - float(np.mean(returns))
    y = benchmark - float(np.mean(benchmark))
    denominator = float(np.dot(y, y))
    if denominator <= 0.0:
        return float("nan")
    return float(np.dot(x, y) / denominator)


def downside_deviation(returns: Any, over: Callable[[Any], Any] | None = None) -> Any:
    """The root mean square of the losses among `returns`, a gain counted as nothing.

    Args:
        returns: One return a session, simple or log as its caller measures, an array or a series.
        over: The mean to take, a factor's over its rolling windows; the whole path's when absent.

    Returns:
        The deviation, of the shape the mean has.
    """
    losses = np.square(np.minimum(returns, 0.0))
    return np.sqrt(np.mean(losses) if over is None else over(losses))


def information_ratio(active: FloatArray, tracking_error: float) -> float | None:
    """A year's mean active return for each unit of tracking error.

    Args:
        active: The path's returns less its benchmark's, one a session.
        tracking_error: Their `sample_deviation`, for a year.

    Returns:
        The ratio, or None without a tracking error: a path that stays as far from its benchmark
        every day took no active risk, and nothing it is divided by is a number.
    """
    if tracking_error <= 0.0:
        return None
    return float(np.mean(active) * TRADING_SESSIONS_PER_YEAR / tracking_error)


__all__ = [
    "TRADING_SESSIONS_PER_YEAR",
    "beta",
    "downside_deviation",
    "information_ratio",
    "sample_deviation",
    "window_beta",
]
