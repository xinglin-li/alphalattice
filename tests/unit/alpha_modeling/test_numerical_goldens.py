"""Numerical goldens for the active regularized-linear model owner."""

from __future__ import annotations

import numpy as np
import pytest
from sklearn.linear_model import Ridge

from alphalattice.capabilities.alpha_modeling.adapters.regularized_linear import (
    RegularizedLinearAdapter,
    RegularizedLinearParameters,
    build_regularized_linear_recipe,
    fit_regularized_linear,
)
from alphalattice.capabilities.alpha_modeling.contracts import (
    BoundAlphaPredictionInput,
    BoundAlphaTrainingInput,
)
from tests.alpha_research.fixtures import FIXTURE_FACTOR_IDS, registered_test_cards


def test_registered_ridge_weights_its_penalty_and_never_rewrites_the_panel() -> None:
    """Registered ridge weights its penalty and never rewrites the panel."""
    training = np.array([(0.0, 80.0), (1.0, -40.0), (2.0, 0.0), (3.0, 110.0), (4.0, -70.0)])
    validation = np.array([(0.5, 60.0), (2.5, -35.0), (4.5, 70.0)])
    targets = np.array([-2.4, 3.1, 2.2, -1.5, 6.4])
    for values in (training, validation, targets):
        values.setflags(write=False)
    training_before, validation_before = training.copy(), validation.copy()
    penalty_scale = training.std(axis=0)
    train_scaled, validation_scaled = training / penalty_scale, validation / penalty_scale
    binding, features = "blake3:" + "0" * 64, FIXTURE_FACTOR_IDS[:2]
    training_input = BoundAlphaTrainingInput(binding, features, training, targets)
    prediction_input = BoundAlphaPredictionInput(binding, features, validation)
    adapter = RegularizedLinearAdapter()
    for card in registered_test_cards()[2:]:
        assert card.alpha is not None
        recipe = build_regularized_linear_recipe(
            RegularizedLinearParameters(family="ridge", alpha=card.alpha)
        )
        fitted = adapter.fit(recipe=recipe, inputs=training_input)
        actual = adapter.predict(
            estimator=fitted.estimator_content, inputs=prediction_input
        ).predictions
        oracle = Ridge(alpha=card.alpha, fit_intercept=True, solver="svd", tol=1e-8)
        expected = oracle.fit(train_scaled, targets).predict(validation_scaled)
        superseded = oracle.fit(training, targets).predict(validation)
        np.testing.assert_allclose(actual, expected, rtol=1e-12, atol=1e-12)
        assert not np.allclose(actual, superseded, rtol=1e-8, atol=1e-8)
        np.testing.assert_array_equal(training, training_before)
        np.testing.assert_array_equal(validation, validation_before)


@pytest.mark.proves("alpha_modeling.sparse_multiplier_counts_from_alpha_max")
@pytest.mark.parametrize("ratio", [None, 0.5], ids=["lasso", "elastic_net"])
def test_a_sparse_multiplier_counts_from_the_alpha_that_zeroes_every_coefficient(ratio) -> None:
    """A sparse multiplier counts from the data's own alpha-max: zero above it, a fit below it."""
    family = "lasso" if ratio is None else "elastic_net"
    rng = np.random.default_rng(31)
    features = 3.0 + rng.normal(size=(40, 3)) * np.array([1.0, 0.5, 2.0])
    # The strongest link is negative and the mean is not zero: alpha-max needs |.| and centering.
    targets = 0.5 - 0.05 * features[:, 0] + 0.01 * rng.normal(size=40)

    def fit(multiplier: float, values: np.ndarray = targets) -> np.ndarray:
        parameters = RegularizedLinearParameters(
            family, alpha_max_multiplier=multiplier, l1_ratio=ratio
        )
        return fit_regularized_linear(
            parameters=parameters,
            training_features=features,
            training_targets=values,
            prediction_features=features[:1],
        ).coefficients

    assert not fit(1.001).any() and fit(0.99).any()
    with pytest.raises(ValueError, match=r"^ALPHA_REGULARIZED_LINEAR_ALPHA_MAX_INVALID$"):
        fit(0.5, np.full(40, 0.25))
