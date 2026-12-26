"""What the Risk Desk's front says of one book under a day's model."""

from __future__ import annotations

from datetime import date

import numpy as np
import pytest

from alphalattice.investment.risk_research import front
from alphalattice.investment.risk_research.surfaces.decomposition import (
    INSTALLED_RISK_DECOMPOSITION_RECIPE,
    FactorIdiosyncraticRiskSurface,
)

TEST_SOURCE = "src/alphalattice/investment/risk_research/front.py"


@pytest.mark.proves("risk_research.a_books_risk_is_the_models_covariance_at_its_weights")
def test_a_books_risk_is_the_models_whole_covariance_at_its_weights() -> None:
    """A hedged book's variance, its two parts and each name's share, against the matrix whole."""
    exposures = np.array([[1.0, 0.0], [0.0, 1.0], [1.0, 0.0]])
    model = FactorIdiosyncraticRiskSurface.create(
        recipe=INSTALLED_RISK_DECOMPOSITION_RECIPE,
        formation_session=date(2026, 1, 5),
        ordered_listing_ids=("A", "B", "C"),
        ordered_factor_ids=("energy", "technology"),
        exposures=exposures,
        factor_covariance=np.array([[4e-4, 1e-4], [1e-4, 9e-4]]),
        idiosyncratic_variance=np.array([1e-4, 2e-4, 3e-4]),
        conditional_volatility=np.array([0.01, 0.02, 0.03]),
        producer_identity="PRODUCER",
    )
    weights = np.array([0.6, 0.5, -0.1])
    scale = np.diag(model.rescaling)
    factors = scale @ exposures @ model.factor_covariance @ exposures.T @ scale
    names = scale @ np.diag(model.idiosyncratic_variance) @ scale
    whole = factors + names

    risk = front.book_risk(model, weights)

    assert risk.variance == pytest.approx(weights @ whole @ weights)
    assert risk.systematic == pytest.approx(weights @ factors @ weights)
    assert risk.specific == pytest.approx(weights @ names @ weights)
    assert risk.shares == pytest.approx(weights * (whole @ weights) / risk.variance)
    assert risk.shares.sum() == pytest.approx(1.0) and risk.shares[2] < 0  # the hedge
