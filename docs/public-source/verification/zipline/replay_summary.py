"""Compare independently produced daily return paths on one verified session axis."""

from collections.abc import Mapping, Sequence
from datetime import date
from itertools import pairwise
from math import fsum, isfinite, prod
from typing import Any

CAUSES = ("whole_shares", "dividend_day", "split_day", "halt", "departure")
BPS = 10_000


def summarize(
    sessions: Sequence[date],
    alphalattice: Sequence[float],
    zipline: Sequence[float],
    without: Mapping[str, Sequence[float]],
) -> dict[str, Any]:
    """Report annual returns and the signed effects of one disabled cause at a time."""
    if not sessions or any(right <= left for left, right in pairwise(sessions)):
        raise ValueError("Daily return sessions must be nonempty and strictly increasing.")
    if set(without) != set(CAUSES):
        raise ValueError("Supply one comparison with each named cause disabled.")
    for name, daily in (("AlphaLattice", alphalattice), ("Zipline", zipline), *without.items()):
        if len(daily) != len(sessions) or not all(isfinite(value) for value in daily):
            raise ValueError(f"{name} does not have one finite return per session.")

    years: dict[int, list[int]] = {}
    for index, session in enumerate(sessions):
        years.setdefault(session.year, []).append(index)
    annual = {
        year: {
            "alphalattice": prod(1 + alphalattice[index] for index in indices) - 1,
            "zipline": prod(1 + zipline[index] for index in indices) - 1,
        }
        for year, indices in years.items()
    }
    gaps = [BPS * (other - own) for own, other in zip(alphalattice, zipline, strict=True)]
    signed_total = fsum(gaps)
    removed = {
        cause: fsum(
            BPS * (with_cause - without_cause)
            for with_cause, without_cause in zip(zipline, without[cause], strict=True)
        )
        for cause in CAUSES
    }
    unexplained = fsum([signed_total, *(-value for value in removed.values())])
    return {
        "annual_returns": annual,
        "largest_daily_gap_bp": max(map(abs, gaps)),
        "sum_absolute_daily_gaps_bp": fsum(map(abs, gaps)),
        "sum_signed_daily_gaps_bp": signed_total,
        "causes_bp": removed,
        "unexplained_bp": unexplained,
    }
