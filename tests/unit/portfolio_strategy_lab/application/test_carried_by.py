"""Which names and industries a lead came from, and what money left out of the market did."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from typing import Any, cast

import numpy as np
import pytest

from alphalattice.investment.portfolio_strategy_lab.application.carried_by import carried_by

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/application/carried_by.py"
DAYS = (date(2025, 1, 2), date(2025, 1, 3))
YEARLY = 252 / 2


def book(shares: list[list[float]], returns: np.ndarray) -> Any:
    held = np.array(shares)
    gross = (held * np.nan_to_num(returns)).sum(axis=1)
    return SimpleNamespace(executed_weights=held, gross_simple_returns=gross)


@pytest.mark.proves("portfolio_strategy_lab.a_lead_is_shared_out_by_name_and_industry")
def test_the_parts_of_a_lead_are_the_whole_of_it() -> None:
    """Names add up to the lead before costs, an industry is read by day, and a name no book could
    hold gives nothing."""
    returns = np.array([[0.02, -0.01, np.nan], [0.01, 0.03, 0.05]])
    ours = book([[0.8, 0.0, 0.0], [0.5, 0.0, 0.3]], returns)
    beside = book([[0.5, 0.5, 0.0], [0.4, 0.3, 0.3]], returns)
    sectors = SimpleNamespace(
        slices=lambda _days: ((slice(0, 1), {"a": "Energy"}), (slice(1, 2), {"a": "Utilities"}))
    )

    names = {"a": "AAA"}, ("a", "b", "c")
    told = carried_by(
        *(DAYS, *names, returns, ours, beside, cast(Any, sectors)),
        annual_sessions=252,
    )

    whole = (ours.gross_simple_returns - beside.gross_simple_returns).sum() * YEARLY
    [best] = told["names"]
    assert best == {"name": "AAA", "points": pytest.approx((0.3 * 0.02 + 0.1 * 0.01) * YEARLY)}
    assert best["points"] + told["took_most"] == pytest.approx(whole)
    assert [one["name"] for one in told["industries"]] == ["Energy", "Utilities"]
    out = -0.2 * beside.gross_simple_returns.sum() * YEARLY
    assert told["cash"] == pytest.approx(out)
