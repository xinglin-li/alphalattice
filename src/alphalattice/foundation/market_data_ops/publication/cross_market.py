"""Point-in-time alignment of two markets' already-read closes and their currency marks."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from alphalattice.kernel import storage


@dataclass(frozen=True, slots=True)
class ClosePairs:
    """Row indexes into the original series, on the first market's UTC cutoff."""

    first: NDArray[np.int64]
    second: NDArray[np.int64]
    cutoff: NDArray[np.datetime64]

    def new_observations(self) -> NDArray[np.int64]:
        """A second-market close can serve several cutoffs but only one observed return."""
        return np.flatnonzero(np.r_[True, self.second[1:] != self.second[:-1]][: len(self.second)])


def close_pairs(first: NDArray[np.datetime64], second: NDArray[np.datetime64]) -> ClosePairs:
    """Pair each first-market close with the last other close at or before it."""
    first = first.astype("datetime64[us]", copy=False)
    second = second.astype("datetime64[us]", copy=False)
    for closes in (first, second):
        if np.isnat(closes).any() or (closes[1:] <= closes[:-1]).any():
            raise ValueError("market.close_order: closes must be finite and strictly increasing")
    import pyarrow as pa  # lazy: only the paired read uses Arrow.

    with storage.memory() as connection:
        for table, closes in (("first_market", first), ("second_market", second)):
            connection.register(table, pa.table({"at": closes, "pos": np.arange(len(closes))}))
        paired = connection.sql(
            "SELECT a.pos AS first, b.pos AS second FROM first_market a"
            " ASOF JOIN second_market b ON a.at >= b.at ORDER BY a.pos"
        ).to_arrow_table()
    left = paired["first"].to_numpy()
    right = paired["second"].to_numpy()
    return ClosePairs(left, right, first[left])


def rate_on(
    days: NDArray[np.datetime64],
    rate_days: NDArray[np.datetime64],
    usd_per_unit: NDArray[np.float64],
) -> NDArray[np.float64]:
    """Take the exact eligible day's rate, leaving an absent rate empty."""
    found = np.full(len(days), np.nan)
    if len(rate_days) != len(usd_per_unit) or (rate_days[1:] <= rate_days[:-1]).any():
        raise ValueError("market.rate_order: rates must match strictly increasing dates")
    positions = np.searchsorted(rate_days, days)
    in_range = np.flatnonzero(positions < len(rate_days))
    matching = in_range[rate_days[positions[in_range]] == days[in_range]]
    available = usd_per_unit[positions[matching]]
    usable = np.isfinite(available) & (available > 0.0)
    found[matching[usable]] = available[usable]
    return found
