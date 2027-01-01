"""NumPy-only deterministic statistical procedures for WP60C."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

import numpy as np
import numpy.typing as npt

type FloatArray = npt.NDArray[np.float64]
MINIMUM_CORRELATION_OBSERVATIONS: Final = 2


@dataclass(frozen=True, slots=True)
class NeweyWestResult:
    """Mean test statistics with a Newey-West variance estimate."""

    mean: float
    icir: float | None
    lag: int
    t_stat: float | None
    p_value: float


def _clean_zero(value: float) -> float:
    return 0.0 if value == 0.0 else value


def average_ranks(values: FloatArray) -> FloatArray:
    """Assign average ranks to ties in a finite vector.

    Args:
        values: One-dimensional values to rank.

    Returns:
        A read-only array of one-based average ranks.

    Raises:
        ValueError: If the vector is empty, nonfinite or not one-dimensional.

    """
    source = np.asarray(values, dtype=np.float64)
    if source.ndim != 1 or source.size == 0 or not np.isfinite(source).all():
        raise ValueError("average ranks require a non-empty finite vector")
    order = np.argsort(source, kind="stable")
    sorted_values = source[order]
    starts = np.flatnonzero(
        np.concatenate((np.asarray([True]), sorted_values[1:] != sorted_values[:-1]))
    )
    stops = np.concatenate((starts[1:], np.asarray([source.size])))
    ranks = np.empty(source.size, dtype=np.float64)
    average = ((starts + 1) + stops) / 2.0
    ranks[order] = np.repeat(average, stops - starts)
    ranks.setflags(write=False)
    return ranks


def sector_ranks(factors: FloatArray, sectors: Sequence[str | None]) -> FloatArray:
    """Each value's place from 0, the smallest, to 1 among its sector's that day: equal values
    share their middle place, and a sector's only value stands at 0.5. Missing where the value or
    the name's sector is."""
    ranks = np.full(factors.shape, np.nan)
    for sector in dict.fromkeys(name for name in sectors if name is not None):
        rows = np.flatnonzero([name == sector for name in sectors])
        order = np.argsort(factors[rows], axis=0, kind="stable")  # a missing value sorts last
        ordered = np.take_along_axis(factors[rows], order, axis=0)
        place = np.broadcast_to(np.arange(len(rows))[:, None], ordered.shape)
        begins = np.ones(ordered.shape, dtype=bool)
        begins[1:] = ordered[1:] != ordered[:-1]
        ends = np.ones(ordered.shape, dtype=bool)
        ends[:-1] = begins[1:]
        first = np.maximum.accumulate(np.where(begins, place, 0), axis=0)
        last = np.minimum.accumulate(np.where(ends, place, len(rows))[::-1], axis=0)[::-1]
        known = np.isfinite(ordered)
        widest = known.sum(axis=0) - 1
        shared = np.where(widest > 0, (first + last) / 2 / np.maximum(widest, 1), 0.5)
        placed = np.empty(ordered.shape)
        np.put_along_axis(placed, order, np.where(known, shared, np.nan), axis=0)
        ranks[rows] = placed
    return ranks


def stable_column_orders(values: FloatArray) -> npt.NDArray[np.intp]:
    """The stable ascending order of every column of one cross-section, NaN last.

    Sorted once per period: a subset of a column's rows sorts, stably, in the
    order this permutation lists them, so the ranks over any row mask are read
    off it without sorting again (``average_ranks_over_rows``).
    """
    source = np.asarray(values, dtype=np.float64)
    if source.ndim != 2:
        raise ValueError("column orders require a matrix")
    return np.argsort(source, axis=0, kind="stable")


def average_ranks_over_rows(
    values: FloatArray,
    orders: npt.NDArray[np.intp],
    mask: npt.NDArray[np.bool_],
    columns: Sequence[int],
) -> FloatArray:
    """``average_ranks`` of ``values[mask, column]`` for every column, at once.

    Row ``i`` of the result is the rank vector of column ``columns[i]`` over
    the masked rows, in their row order, as its own contiguous vector -- the
    operand the one-column owner hands a reduction. The ranks are bitwise the
    one-column ones: filtering the column's stable order to the masked rows
    lists those rows exactly as the stable sort of the masked values alone
    does (removing rows changes no comparison between the rows that remain
    and keeps their original order among ties), every tie group takes the
    same ``((start + 1) + stop) / 2`` average, and the arithmetic is on
    exact integers. Every masked row of every requested column must be
    finite.
    """
    source = np.asarray(values, dtype=np.float64)
    selected: npt.NDArray[np.intp] = np.asarray(columns, dtype=np.intp)
    count = int(mask.sum())
    if source.ndim != 2 or selected.size == 0 or count == 0:
        raise ValueError("average ranks over rows require a matrix, columns and rows")
    column_orders = np.ascontiguousarray(orders[:, selected].T)
    kept = mask[column_orders]
    # Each column keeps exactly the masked rows; their positions in the
    # column's order are read in that order, giving the masked rows sorted.
    sorted_positions = np.nonzero(kept)[1].reshape(selected.size, count)
    sorted_rows = np.take_along_axis(column_orders, sorted_positions, axis=1)
    sorted_values = np.take_along_axis(
        np.ascontiguousarray(source[:, selected].T), sorted_rows, axis=1
    )
    if not np.isfinite(sorted_values).all():
        raise ValueError("average ranks over rows require finite masked values")
    new_group = np.ones(sorted_values.shape, dtype=np.bool_)
    new_group[:, 1:] = sorted_values[:, 1:] != sorted_values[:, :-1]
    positions: npt.NDArray[np.int64] = np.arange(count, dtype=np.int64)[None, :]
    starts = np.maximum.accumulate(np.where(new_group, positions, -1), axis=1)
    next_starts = np.minimum.accumulate(np.where(new_group, positions, count)[:, ::-1], axis=1)[
        :, ::-1
    ]
    stops = np.concatenate(
        (next_starts[:, 1:], np.full((selected.size, 1), count, dtype=np.int64)), axis=1
    )
    compact: npt.NDArray[np.intp] = np.cumsum(mask, dtype=np.intp) - 1
    ranks: FloatArray = np.empty((selected.size, count), dtype=np.float64)
    np.put_along_axis(ranks, compact[sorted_rows], ((starts + 1) + stops) / 2.0, axis=1)
    ranks.setflags(write=False)
    return ranks


def centered_ranks(ranks: FloatArray) -> tuple[FloatArray, float]:
    """One side of a rank correlation: the centered ranks and their squared norm.

    Computed once per rank vector and reused against every partner, so a
    vector correlated with many others is centered once; the values are the
    ones the pairwise formula computed inline.
    """
    centered = ranks - float(np.mean(ranks))
    return centered, float(np.dot(centered, centered))


def correlation_from_centered_ranks(
    left_centered: FloatArray, left_norm: float, right_centered: FloatArray, right_norm: float
) -> float | None:
    """Correlate two pre-centered rank vectors from their squared norms.

    Args:
        left_centered: First centered rank vector.
        left_norm: Squared norm of the first vector.
        right_centered: Second centered rank vector.
        right_norm: Squared norm of the second vector.

    Returns:
        Clipped correlation, or None when the denominator is unusable.
    """
    denominator = math.sqrt(left_norm * right_norm)
    if denominator <= 0.0 or not math.isfinite(denominator):
        return None
    value = float(np.dot(left_centered, right_centered) / denominator)
    if not math.isfinite(value):
        return None
    return _clean_zero(max(-1.0, min(1.0, value)))


def pairwise_rank_correlations(ranked: FloatArray) -> FloatArray:
    """Compute common-finite correlations among ranked factor columns.

    Args:
        ranked: Rows by factor columns, with non-finite entries excluded pairwise.

    Returns:
        Symmetric factor correlation matrix; unresolved pairs are NaN.
    """
    return counted_pairwise_correlations(ranked)[0]


def counted_pairwise_correlations(columns: FloatArray) -> tuple[FloatArray, FloatArray]:
    """Correlate columns as they are over the rows both have, and count those rows.

    Args:
        columns: Rows by columns, with non-finite entries excluded pairwise.

    Returns:
        Symmetric correlation matrix, unresolved pairs NaN, and each pair's common rows.
    """
    finite = np.isfinite(columns)
    mask = finite.astype(np.float64)
    values = np.where(finite, columns, 0.0)
    count = mask.T @ mask
    left_sum = values.T @ mask
    square_sum = (values * values).T @ mask
    cross = values.T @ values
    with np.errstate(divide="ignore", invalid="ignore"):
        covariance = cross - left_sum * left_sum.T / count
        left_variance = square_sum - left_sum * left_sum / count
        denominator = np.sqrt(left_variance * left_variance.T)
        result = covariance / denominator
    result[(count < 2) | ~np.isfinite(result)] = np.nan
    return result, count


def spearman_rank_correlation(left: FloatArray, right: FloatArray) -> float | None:
    """Compute pairwise finite Spearman correlation with average tie ranks.

    Args:
        left: First observation vector.
        right: Second aligned observation vector.

    Returns:
        Correlation, or ``None`` when too few finite pairs or no dispersion exist.

    Raises:
        ValueError: If the input vectors do not have equal one-dimensional shape.

    """
    x = np.asarray(left, dtype=np.float64)
    y = np.asarray(right, dtype=np.float64)
    if x.ndim != 1 or y.ndim != 1 or x.shape != y.shape:
        raise ValueError("Spearman inputs must be equal one-dimensional vectors")
    mask = np.isfinite(x) & np.isfinite(y)
    if int(mask.sum()) < MINIMUM_CORRELATION_OBSERVATIONS:
        return None
    return correlation_from_centered_ranks(
        *centered_ranks(average_ranks(x[mask])), *centered_ranks(average_ranks(y[mask]))
    )


def decile_spread_from_ranks(ranks: FloatArray, finite_targets: FloatArray) -> float | None:
    """The formal decile spread from average ranks already taken over the common rows."""
    percentiles = (ranks - 0.5) / ranks.size
    bottom = finite_targets[percentiles <= 0.1]
    top = finite_targets[percentiles >= 0.9]
    if bottom.size == 0 or top.size == 0:
        return None
    result = float(np.mean(top) - np.mean(bottom))
    return _clean_zero(result) if math.isfinite(result) else None


def gross_decile_spread(scores: FloatArray, targets: FloatArray) -> float | None:
    """Compute the top-minus-bottom gross target spread by score rank.

    Args:
        scores: Cross-sectional ranking scores.
        targets: Aligned realized targets.

    Returns:
        Gross spread, or ``None`` when fewer than 100 finite pairs qualify.

    Raises:
        ValueError: If the inputs do not have equal one-dimensional shape.

    """
    x = np.asarray(scores, dtype=np.float64)
    y = np.asarray(targets, dtype=np.float64)
    if x.shape != y.shape or x.ndim != 1:
        raise ValueError("decile spread inputs must have equal one-dimensional shape")
    mask = np.isfinite(x) & np.isfinite(y)
    if int(mask.sum()) < 100:
        return None
    return decile_spread_from_ranks(average_ranks(x[mask]), y[mask])


def newey_west_lag(count: int) -> int:
    """How many sessions back a Newey-West variance looks over `count` of them.

    Newey and West's own rule of 1994 for Bartlett weights: 4 (n / 100) ^ (2 / 9), rounded down.
    """
    return math.floor(4.0 * (count / 100.0) ** (2.0 / 9.0))


def newey_west_mean_test(values: FloatArray, *, minimum_lag: int = 0) -> NeweyWestResult:
    """Test a series mean using a deterministic Newey-West lag.

    Args:
        values: Finite observations in time order.
        minimum_lag: Minimum bandwidth for a known overlapping return window.

    Returns:
        Mean, lag, information ratio and test results.

    Raises:
        ValueError: If the series is empty, nonfinite or not one-dimensional.

    """
    source = np.asarray(values, dtype=np.float64)
    if source.ndim != 1 or source.size == 0 or not np.isfinite(source).all():
        raise ValueError("Newey-West input must be a non-empty finite vector")
    count = source.size
    mean = float(np.mean(source))
    sample_std = float(np.std(source, ddof=1)) if count > 1 else 0.0
    icir = None
    if sample_std > 0.0 and math.isfinite(sample_std):
        icir = _clean_zero(mean / sample_std)
    lag = min(count - 1, max(minimum_lag, newey_west_lag(count)))
    centered = source - mean
    long_run_variance = float(np.dot(centered, centered) / count)
    for offset in range(1, lag + 1):
        covariance = float(np.dot(centered[offset:], centered[:-offset]) / count)
        weight = 1.0 - offset / (lag + 1.0)
        long_run_variance += 2.0 * weight * covariance
    if not math.isfinite(long_run_variance) or long_run_variance <= 0.0:
        return NeweyWestResult(
            mean=_clean_zero(mean),
            icir=icir,
            lag=lag,
            t_stat=None,
            p_value=1.0,
        )
    standard_error = math.sqrt(long_run_variance / count)
    if not math.isfinite(standard_error) or standard_error <= 0.0:
        return NeweyWestResult(
            mean=_clean_zero(mean),
            icir=icir,
            lag=lag,
            t_stat=None,
            p_value=1.0,
        )
    t_stat = mean / standard_error
    p_value = math.erfc(abs(t_stat) / math.sqrt(2.0))
    return NeweyWestResult(
        mean=_clean_zero(mean),
        icir=icir,
        lag=lag,
        t_stat=_clean_zero(t_stat),
        p_value=max(0.0, min(1.0, p_value)),
    )


def _harmonic(count: int) -> float:
    """What Benjamini and Yekutieli charge `count` hypotheses for depending on each other."""
    return sum(1.0 / rank for rank in range(1, count + 1))


def benjamini_yekutieli_mark(p_values: Sequence[float], alpha: float) -> float:
    """The largest p value that passes beside all the others at a false discovery rate.

    A hypothesis whose p value is at most this is one whose `benjamini_yekutieli` value is at most
    `alpha`. While none passes, it is the mark the first of them had to reach.

    Args:
        p_values: Every hypothesis tested together.
        alpha: The false discovery rate.

    Returns:
        The p value that had to be reached.
    """
    count = len(p_values)
    each = alpha / (count * _harmonic(count))
    passed = [rank for rank, p in enumerate(sorted(p_values), 1) if p <= each * rank]
    return each * max(passed, default=1)


def benjamini_yekutieli(
    p_values: tuple[tuple[str, float], ...],
) -> dict[str, float]:
    """Adjust ordered hypothesis probabilities for dependent tests.

    Args:
        p_values: Sorted, unique identifiers paired with finite probabilities.

    Returns:
        Adjusted probability by hypothesis identifier.

    Raises:
        ValueError: If identifiers or probabilities violate the input contract.

    """
    identifiers = tuple(item[0] for item in p_values)
    if identifiers != tuple(sorted(set(identifiers))):
        raise ValueError("BY hypotheses must be sorted and unique")
    if not p_values:
        raise ValueError("BY correction requires at least one hypothesis")
    if any(not math.isfinite(value) or not 0.0 <= value <= 1.0 for _, value in p_values):
        raise ValueError("BY p-values must be finite probabilities")
    count = len(p_values)
    harmonic = _harmonic(count)
    ordered = sorted(p_values, key=lambda item: (item[1], item[0]))
    adjusted = [1.0] * count
    running = 1.0
    for position in range(count - 1, -1, -1):
        rank = position + 1
        candidate = ordered[position][1] * count * harmonic / rank
        running = min(running, candidate)
        adjusted[position] = max(0.0, min(1.0, running))
    return {identifier: adjusted[position] for position, (identifier, _) in enumerate(ordered)}


__all__ = [
    "NeweyWestResult",
    "average_ranks",
    "average_ranks_over_rows",
    "benjamini_yekutieli",
    "benjamini_yekutieli_mark",
    "centered_ranks",
    "correlation_from_centered_ranks",
    "decile_spread_from_ranks",
    "gross_decile_spread",
    "newey_west_lag",
    "newey_west_mean_test",
    "sector_ranks",
    "spearman_rank_correlation",
    "stable_column_orders",
]
