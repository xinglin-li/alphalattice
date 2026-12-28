"""On how many days of a judged past its owner's limits would have been met."""

from __future__ import annotations

import copy
from datetime import date
from typing import Any

import numpy as np
import pytest

from alphalattice.capabilities.quant.sector_history import SectorHistory
from alphalattice.foundation.data_layer.owner_limits import OwnerLimits
from alphalattice.investment.portfolio_strategy_lab.application.list_book import BookPath
from alphalattice.investment.portfolio_strategy_lab.application.strategy_trial import held_a_day
from alphalattice.investment.portfolio_strategy_lab.reporting.under_limits import (
    limits_met,
    limits_words,
)

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/reporting/under_limits.py"
DAILY: dict[str, Any] = {
    "sessions": ["2026-09-01", "2026-09-02", "2026-09-03", "2026-09-04"],
    "strategy": [0.1, -0.2, 0.05, 0.3],
    "largest_name": [0.1, 0.12, 0.09, 0.2],
    "largest_sector": [0.3, 0.3, 0.3, 0.3],
    "traded": [1.0, 0.1, 0.05, 0.2],
}
ALL = OwnerLimits(largest_name=0.1, largest_sector=0.3, traded_a_day=0.1, deepest_fall=0.15)


@pytest.mark.proves("portfolio_strategy_lab.a_judged_past_counts_the_days_past_a_limit")
def test_a_scorecard_counts_the_days_past_each_limit_and_stays_as_it_was() -> None:
    """A day at a limit is within it; the fall is from the highest value so far."""
    scorecard = {"daily": DAILY}
    before = copy.deepcopy(scorecard)
    met = limits_met(scorecard, ALL)
    assert [(one["limit"], one["value"], one["days"]) for one in met] == [
        ("largest_name", 0.1, 2),
        ("largest_sector", 0.3, 0),
        ("traded_a_day", 0.1, 2),
        ("deepest_fall", 0.15, 2),
    ]
    assert scorecard == before
    assert limits_met(scorecard, OwnerLimits(deepest_fall=0.5)) == [
        {"limit": "deepest_fall", "value": 0.5, "days": 0}
    ]


@pytest.mark.proves("portfolio_strategy_lab.a_judged_past_counts_the_days_past_a_limit")
def test_a_judged_day_keeps_what_each_limit_is_held_against() -> None:
    """The first day buys half the book from cash, of which its turnover says a quarter; on the
    second, after both names rose by a tenth, more is bought than sold; the last sells all."""
    held = np.array([[0.3, 0.2, 0.0], [0.2, 0.2, 0.4], [0.0, 0.0, 0.0]])
    before = np.array([[0.0, 0.0, 0.0], [0.33 / 1.05, 0.22 / 1.05, 0.0], held[1]])
    path = BookPath(np.array([0.05, 0.0, 0.0]), np.abs(held - before).sum(axis=1) / 2.0, held)
    sectors = SectorHistory("r", {"a": "Technology", "b": "Technology"})
    kept = held_a_day([date(2026, 9, day) for day in (1, 2, 3)], ("a", "b", "c"), path, sectors)
    assert kept["largest_name"] == [0.3, 0.4, 0.0]
    assert kept["largest_sector"] == pytest.approx([0.5, 0.4, 0.0])
    assert kept["traded"] == pytest.approx([0.5, 0.4, 0.8])


@pytest.mark.proves("portfolio_strategy_lab.a_judged_past_counts_the_days_past_a_limit")
def test_a_verdict_of_before_says_the_fall_and_that_the_rest_was_not_kept() -> None:
    old = {"daily": {name: DAILY[name] for name in ("sessions", "strategy")}}
    met = limits_met(old, ALL)
    assert [one["days"] for one in met] == [None, None, None, 2]
    assert limits_words(met) == [
        "It was judged without the limits you have set, which change nothing of its past. Its book"
        " stood at more than 15% under its highest value on 2 days. How often it was past the"
        " others was not kept when it was judged."
    ]


@pytest.mark.proves("portfolio_strategy_lab.a_judged_past_counts_the_days_past_a_limit")
def test_a_file_that_did_not_run_met_no_limit() -> None:
    assert limits_met({"daily": {"sessions": [], "strategy": []}}, ALL) == []
    assert limits_words([]) == []
