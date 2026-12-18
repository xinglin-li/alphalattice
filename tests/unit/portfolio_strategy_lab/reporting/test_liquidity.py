"""The portfolio's liquidity read requires a declared capital and causal volume."""

from datetime import date

import pytest

from alphalattice.investment.portfolio_strategy_lab.reporting.liquidity import liquidity_read

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/reporting/liquidity.py"

_HELD = [
    {"alias": "H1", "name": "ONE", "listing_id": "a", "weight": 0.5},
    {"alias": "H2", "name": "TWO", "listing_id": "b", "weight": 0.3},
    {"alias": "H3", "name": "OUT", "listing_id": "c", "weight": 0.0},
]


@pytest.mark.proves("portfolio_strategy_lab.liquidity_uses_declared_capital")
@pytest.mark.parametrize(
    ("capital", "adv", "days", "targets", "missing"),
    (
        (None, {}, None, [], None),
        (100.0, {"a": 500.0, "b": 500.0}, "H1 ONE 0.5 (USD 50.00, ADV20 USD 500.00)", [], "none"),
        (
            100.0,
            {"a": 100.0, "b": 500.0},
            "H1 ONE 2.5 (USD 50.00, ADV20 USD 100.00)",
            ["H1"],
            "none",
        ),
        (100.0, {"b": 500.0}, "H2 TWO 0.3 (USD 30.00, ADV20 USD 500.00)", [], "H1 ONE"),
    ),
    ids=("undeclared", "under", "above", "missing-adv"),
)
def test_liquidity_uses_declared_capital(capital, adv, days, targets, missing):
    """A declared capital gives measured days, an above-limit name or a named gap."""
    view = liquidity_read(capital, date(2026, 12, 3), adv, _HELD)
    if capital is None:
        assert view is None
        return
    assert view is not None
    assert days in view["days"] and "OUT" not in view["days"]
    assert (view["targets"], view["missing"]) == (targets, missing)
