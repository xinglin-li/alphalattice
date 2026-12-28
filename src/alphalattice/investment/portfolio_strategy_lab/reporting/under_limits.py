"""On how many days of a judged past its owner's limits would have been met.

The past itself is as it was judged: no limit changes a day of it. A scorecard keeps the largest
name, the largest Sector and the trading of each day, so the days are counted at each read under
the limits that stand then.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Final

import numpy as np

from alphalattice.capabilities.portfolio_backtesting.contracts import FloatArray
from alphalattice.capabilities.portfolio_backtesting.execution import TOLERANCE
from alphalattice.foundation.data_layer.owner_limits import (
    LIMITS,
    Limit,
    OwnerLimits,
    exactly,
)

_KEPT: Final[Mapping[Limit, str]] = {
    "largest_name": "largest_name",
    "largest_sector": "largest_sector",
    "traded_a_day": "traded",
}
"""What a scorecard's days keep that each limit is held against; a fall is read from returns."""
_SAID: Final[Mapping[Limit, str]] = {
    "largest_name": "one company past {value} of the book",
    "largest_sector": "one Sector past {value}",
    "traded_a_day": "more than {value} added or reduced in a day",
    "deepest_fall": "more than {value} under its highest value",
}


def limits_met(scorecard: Mapping[str, Any], limits: OwnerLimits) -> list[dict[str, Any]]:
    """Each limit that is set, with the days of the span on which the book was past it.

    Args:
        scorecard: A strategy file's, as it was kept.
        limits: What the owner has set now.

    Returns:
        By limit its `value` and the `days`, None where a scorecard of before does not say; none
        for a file that did not run.
    """
    daily = scorecard["daily"]
    if not daily["sessions"]:
        return []
    rows: list[dict[str, Any]] = []
    for limit in LIMITS:
        if (value := getattr(limits, limit)) is None:
            continue
        if limit == "deepest_fall":
            worth: FloatArray = np.cumprod([1.0, *(1.0 + np.asarray(daily["strategy"]))])
            each = 1.0 - worth / np.maximum.accumulate(worth)
        elif (kept := daily.get(_KEPT[limit])) is None:
            rows.append({"limit": limit, "value": value, "days": None})
            continue
        else:
            each = np.asarray(kept)
        rows.append({"limit": limit, "value": value, "days": int((each > value + TOLERANCE).sum())})
    return rows


def limits_words(met: Sequence[Mapping[str, Any]]) -> list[str]:
    """The same in a sentence, which says that the past was judged without them."""
    if not met:
        return []
    told = [
        f"{_SAID[one['limit']].format(value=exactly(one['value']))} on"
        f" {one['days']:,} {'day' if one['days'] == 1 else 'days'}"
        for one in met
        if one["days"] is not None
    ]
    said = ["It was judged without the limits you have set, which change nothing of its past."]
    if told:
        said.append(f"Its book stood at {'; '.join(told)}.")
    if len(told) < len(met):
        said.append("How often it was past the others was not kept when it was judged.")
    return [" ".join(said)]


__all__ = ["limits_met", "limits_words"]
