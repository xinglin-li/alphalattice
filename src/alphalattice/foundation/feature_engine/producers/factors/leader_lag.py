"""Lagged Sector leader propagation with explicit membership-as-of input."""

from __future__ import annotations

from collections.abc import Mapping
from math import ceil
from typing import TYPE_CHECKING, Final

import numpy as np

from alphalattice.capabilities.quant.factor_contracts import FactorFamily, FactorSpec, FactorTrack
from alphalattice.foundation.feature_engine.catalog.observation_clock import (
    NO_ECONOMIC_SKIP,
)

if TYPE_CHECKING:
    import pandas as pd

SECTOR_LEADER_LAG_METHOD_FAMILY: Final = "SECTOR_LEADER_LAG"
SECTOR_LEADER_LAG_5_ID: Final = "factor.desktop.experimental.sector_leader_lag_5.v1"
SECTOR_LEADER_LAG_REQUIRED_FIELDS: Final = (
    "close_raw",
    "provider_adjusted_close",
    "sector_membership_asof",
    "volume_raw",
)
SECTOR_LEADER_LAG_DECLARATION: Final[Mapping[str, str]] = {
    "implementation_id": SECTOR_LEADER_LAG_5_ID,
    "leader_formation": "ell=t-5",
    "adv21_interval": "[t-25,t-5] inclusive, mean(close_raw*volume_raw)",
    "membership": "SectorMembershipAsOf(ell)",
    "leader_count": "max(2,ceil(0.20*N)), sector N>=10",
    "leader_tie_break": "ADV descending, listing_id ascending",
    "return_interval": "ln(A[t]/A[t-5]) = (t-5,t]",
    "output": "leave-one-out leader mean minus own return",
}


def leader_lag_factor_specs() -> tuple[FactorSpec, ...]:
    """Describe the as-of sector-leader lag recipe and its formation history.

    Returns:
        The leader-minus-own five-session return specification. Recipes retain their declared source
        fields, economic skips,
        minimum ordered observations, tolerances, and implementation references.
    """
    return (
        FactorSpec(
            factor_id="sector_leader_lag_5",
            family=FactorFamily.MOMENTUM,
            formula_ref=SECTOR_LEADER_LAG_5_ID,
            formula=(
                "LOO mean leader ln(A[t]/A[t-5])-own return; leaders from ADV21 "
                "[t-25,t-5] and SectorMembershipAsOf(t-5)"
            ),
            window_sessions=25,
            # The five-session leader return is the Formula's economics and it
            # ends at the observation session. The leader-formation offset ell is
            # part of the leader/laggard construction, not a session of safety.
            lag_sessions=NO_ECONOMIC_SKIP,
            return_convention="raw_dollar_volume_and_provider_adjusted_log_return",
            required_fields=SECTOR_LEADER_LAG_REQUIRED_FIELDS,
            literature_sources=("https://doi.org/10.1093/rfs/hhn108",),
            minimum_observations=26,
            absolute_tolerance=1e-10,
            relative_tolerance=1e-10,
            track=FactorTrack.MODEL,
            core_anchor=False,
        ),
    )


def sector_leader_lag_5(source: pd.DataFrame, specification: FactorSpec) -> pd.Series:
    """Calculate the cross-sectional method when historical membership is supplied."""
    import pandas as pd  # lazy: pandas loads where it is used, not at the Host's start

    frame = source[[*SECTOR_LEADER_LAG_REQUIRED_FIELDS, "session_date", "listing_id"]].assign(
        _position=np.arange(len(source), dtype=int)
    )
    frame["session_date"] = pd.to_datetime(frame["session_date"])
    frame = frame.sort_values(["session_date", "listing_id"], kind="mergesort")
    sessions = np.sort(frame["session_date"].unique())
    if len(sessions) < 26:
        return pd.Series(np.nan, index=source.index, dtype=float)

    prices = frame.pivot(
        index="session_date", columns="listing_id", values="provider_adjusted_close"
    )
    positions = prices.columns.get_indexer(frame["listing_id"])
    boundaries = np.searchsorted(frame["session_date"].to_numpy(), np.asarray(sessions))
    ends = np.r_[boundaries[1:], len(frame)]
    output = pd.Series(np.nan, index=frame.index.unique(), dtype=float)
    for session in range(25, len(sessions)):
        start = session - 5
        first, last = boundaries[start], ends[start]
        history = slice(boundaries[session - 25], last)
        adv = _average_dollar_volume(frame, positions, history, len(prices.columns))
        formation = frame["sector_membership_asof"].iloc[first:last].astype(str).to_numpy()
        formation_listings = positions[first:last]
        current = frame.iloc[boundaries[session] : ends[session]]
        current_listings = positions[boundaries[session] : ends[session]]
        start_prices = pd.to_numeric(prices.loc[sessions[start]], errors="coerce")
        end_prices = pd.to_numeric(prices.loc[sessions[session]], errors="coerce")
        for sector in np.unique(formation):
            members = formation_listings[formation == sector]
            if len(members) < 10:
                continue
            leader_count = max(2, ceil(0.20 * len(members)))
            # Keep the earlier sort's ordering even when an incomplete ADV is NaN.
            ranked = np.asarray(
                sorted(members, key=lambda i: (-float(adv[i]), str(prices.columns[i]))),
                dtype=np.intp,
            )
            leaders = ranked[np.isfinite(adv[ranked])][:leader_count]
            if len(leaders) < 2:
                continue

            current_rows = current.loc[np.isin(current_listings, members), "listing_id"]
            cells = prices.columns.get_indexer(current_rows.astype(str))
            eligible = np.union1d(leaders, cells[cells >= 0])
            prior = start_prices.iloc[eligible]
            now = end_prices.iloc[eligible]
            returns = np.log((now / prior).where((prior > 0.0) & (now > 0.0))).to_numpy(float)
            leader_returns = returns[np.searchsorted(eligible, leaders)]
            if not np.isfinite(leader_returns).all():
                continue

            # Keep the original reduction order of each leader's peers.
            others = ~np.eye(len(leaders), dtype=bool)
            peer_means = (
                np.broadcast_to(leader_returns, others.shape)[others]
                .reshape(len(leaders), len(leaders) - 1)
                .mean(axis=1)
            )
            present = cells >= 0
            own = returns[np.searchsorted(eligible, cells[present])]
            peers = (
                pd.Series(peer_means, index=leaders)
                .reindex(cells[present], fill_value=float(np.mean(leader_returns)))
                .to_numpy(float)
            )
            finite = np.isfinite(own)
            values = pd.Series(
                peers[finite] - own[finite], index=current_rows.index[present][finite]
            )
            values = values.loc[~values.index.duplicated(keep="last")]
            output.loc[values.index] = values.to_numpy()
    restored = output.reindex(frame.index).to_numpy(dtype=float)
    result = np.empty(len(source), dtype=float)
    result[frame["_position"].to_numpy()] = restored
    return pd.Series(result, index=source.index)


def _average_dollar_volume(
    frame: pd.DataFrame, positions: np.ndarray, window: slice, width: int
) -> np.ndarray:
    """Reduce complete 21-session listing runs with each listing's original session order."""
    import pandas as pd  # lazy: pandas loads where it is used, not at the Host's start

    values = pd.to_numeric(frame["close_raw"].iloc[window], errors="coerce") * pd.to_numeric(
        frame["volume_raw"].iloc[window], errors="coerce"
    )
    dtype = np.dtype(getattr(values.dtype, "numpy_dtype", values.dtype))
    # pandas uses float64 for the mean of integer observations.
    volume = values.to_numpy(dtype=dtype if dtype.kind == "f" else np.float64, na_value=np.nan)
    listing = positions[window]
    counts = np.bincount(listing, minlength=width)
    complete = counts == 21
    starts = np.cumsum(counts) - counts
    order = np.argsort(listing, kind="stable")
    measured = volume[order[starts[complete, None] + np.arange(21)]]
    mean = measured.mean(axis=1)
    adv = np.full(width, np.nan)
    adv[complete] = np.where(np.isfinite(measured).all(axis=1), mean, np.nan)
    return adv


__all__ = [
    "SECTOR_LEADER_LAG_5_ID",
    "SECTOR_LEADER_LAG_DECLARATION",
    "SECTOR_LEADER_LAG_METHOD_FAMILY",
    "SECTOR_LEADER_LAG_REQUIRED_FIELDS",
    "leader_lag_factor_specs",
    "sector_leader_lag_5",
]
