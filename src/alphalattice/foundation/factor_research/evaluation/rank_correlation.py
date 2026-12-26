"""Vectorized pairwise cross-sectional rank-correlation primitives."""

from __future__ import annotations

from collections import defaultdict

import numpy as np
import numpy.typing as npt

from alphalattice.capabilities.validation.screening_statistics import (
    average_ranks_over_rows,
    centered_ranks,
    correlation_from_centered_ranks,
    pairwise_rank_correlations,
    stable_column_orders,
)

type FloatArray = npt.NDArray[np.float64]


def ordinal_percentile_columns(values: FloatArray) -> tuple[FloatArray, npt.NDArray[np.bool_]]:
    """Per column: ``(ordinal rank + 0.5) / finite count`` of the finite entries.

    The stable ordinal ranks the turnover statistic is built on, for every
    column of a matrix at once. The ranks are taken among a column's finite
    entries alone, as the one-column rule takes them: every non-finite entry
    (NaN, ``+inf`` and ``-inf``, whichever side of the finite values it would
    sort to) is sorted as NaN, which a stable sort places last, so position
    ``i`` of the order is the column's ``i``-th finite value in the order the
    stable sort of the finite entries alone gives it -- the finite entries
    keep every comparison between them and their original order among ties.
    Non-finite entries stay NaN in the result and False in the mask; the
    source values are not touched.
    """
    source = np.asarray(values, dtype=np.float64)
    if source.ndim != 2:
        raise ValueError("ordinal percentile columns require a matrix")
    finite = np.isfinite(source)
    result: FloatArray = np.full(source.shape, np.nan, dtype=np.float64)
    if source.size:
        order = np.argsort(np.where(finite, source, np.nan), axis=0, kind="stable")
        positions = np.arange(source.shape[0], dtype=np.float64)[:, None]
        ranked = np.full(source.shape, np.nan, dtype=np.float64)
        np.put_along_axis(ranked, order, np.broadcast_to(positions, source.shape), axis=0)
        counts = finite.sum(axis=0).astype(np.float64)
        with np.errstate(divide="ignore", invalid="ignore"):
            result = np.where(finite, (ranked + 0.5) / counts, np.nan)
    result.setflags(write=False)
    return result, finite


def period_pair_correlation_matrix(
    values: FloatArray, *, minimum_common_count: int
) -> tuple[FloatArray, npt.NDArray[np.int64]]:
    """Pairwise common-finite Spearman of one period's columns, as a matrix.

    ``correlations[left, right]`` for ``left < right`` is the correlation of
    the two columns over the rows where both are finite, NaN when the pair is
    unresolved (fewer than ``minimum_common_count`` common rows, or a constant
    side); ``counts`` carries the common row count. Columns sharing one
    finite-row mask are ranked as a block and correlated by the matrix
    formula; a pair across two masks is ranked over the intersection and
    reduced pair by pair -- the two formulas the pairwise owner always used
    for those two cases, on the same operands.
    """
    finite = np.isfinite(values)
    groups: dict[bytes, list[int]] = defaultdict(list)
    packed = np.packbits(finite, axis=0)
    for column in range(values.shape[1]):
        groups[packed[:, column].tobytes()].append(column)
    columns = values.shape[1]
    correlations: FloatArray = np.full((columns, columns), np.nan, dtype=np.float64)
    counts = np.zeros((columns, columns), dtype=np.int64)
    group_values = list(groups.values())
    orders = stable_column_orders(values)
    for members in group_values:
        mask = finite[:, members[0]]
        common_count = int(mask.sum())
        if common_count < minimum_common_count or len(members) < 2:
            continue
        block = pairwise_rank_correlations(
            np.ascontiguousarray(average_ranks_over_rows(values, orders, mask, members).T)
        )
        index: npt.NDArray[np.intp] = np.asarray(members, dtype=np.intp)
        correlations[index[:, None], index[None, :]] = block
        counts[index[:, None], index[None, :]] = common_count

    for left_group_position, left_members in enumerate(group_values):
        for right_members in group_values[left_group_position + 1 :]:
            common = finite[:, left_members[0]] & finite[:, right_members[0]]
            common_count = int(common.sum())
            if common_count < minimum_common_count:
                continue
            # One ranking per side over the common rows and one centering per
            # column; each column is handed on as its own contiguous vector,
            # the operand the one-column path gave the reduction.
            left_ranks = [
                centered_ranks(ranks)
                for ranks in average_ranks_over_rows(values, orders, common, left_members)
            ]
            right_ranks = [
                centered_ranks(ranks)
                for ranks in average_ranks_over_rows(values, orders, common, right_members)
            ]
            for left_position, left in enumerate(left_members):
                left_centered, left_norm = left_ranks[left_position]
                for right_position, right in enumerate(right_members):
                    value = correlation_from_centered_ranks(
                        left_centered, left_norm, *right_ranks[right_position]
                    )
                    if value is not None:
                        correlations[left, right] = correlations[right, left] = value
                        counts[left, right] = counts[right, left] = common_count
    return correlations, counts


__all__ = [
    "ordinal_percentile_columns",
    "period_pair_correlation_matrix",
]
