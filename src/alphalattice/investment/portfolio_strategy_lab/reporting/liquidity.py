"""Position liquidation days at the portfolio's stated share of causal dollar volume."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any, Final

LIQUIDITY_PARTICIPATION: Final = 0.2


def liquidity_read(
    capital: float | None,
    session: date | None,
    adv20: Mapping[str, float],
    held: Sequence[Mapping[str, Any]],
) -> dict[str, Any] | None:
    """Describe the positive holdings, with a named gap wherever ADV20 cannot be used."""
    if capital is None:
        return None
    days, above, targets, missing = [], [], [], []
    for row in held:
        if row["weight"] <= 0:
            continue
        alias = row["alias"]
        name = f"{alias} {row['name']}"
        volume = adv20.get(row["listing_id"], 0.0)
        daily = volume * LIQUIDITY_PARTICIPATION
        if daily <= 0 or not math.isfinite(daily):
            missing.append(name)
            continue
        notional = capital * row["weight"]
        duration = notional / daily
        days.append(f"{name} {duration:.4g} (USD {notional:,.2f}, ADV20 USD {volume:,.2f})")
        if duration > 1:
            above.append(name)
            targets.append(alias)
    return {
        "capital": capital,
        "session": session or "unavailable",
        "share": LIQUIDITY_PARTICIPATION,
        "days": ", ".join(days) or "none",
        "above": ", ".join(above) or "none",
        "missing": ", ".join(missing) or "none",
        "targets": targets,
    }
