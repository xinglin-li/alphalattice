"""The formulas the documents show of each kind of model, worked as they are written, give what the
product's own fit gives."""

from __future__ import annotations

import base64
import math
import pickle
from collections.abc import Callable, Iterable, Mapping
from typing import Any

import numpy as np
import pytest
from numpy.typing import NDArray

from alphalattice.capabilities.alpha_modeling.adapters import (
    hist_gradient_boosting,
    huber,
    lightgbm_dynamic_panel,
    rank_composite,
    regularized_linear,
)
from alphalattice.capabilities.alpha_modeling.contracts import (
    BoundAlphaModelFitInput,
    BoundAlphaPredictionInput,
    BoundAlphaTrainingInput,
)
from alphalattice.capabilities.alpha_modeling.runtime.numerical_environment import (
    alpha_model_numerical_scope,
)
from alphalattice.capabilities.knowledge.methods import methods

TEST_SOURCE = "src/alphalattice/capabilities/alpha_modeling/adapters/__init__.py"
Series = NDArray[np.float64]
Pair = tuple[object, object]
"""What the formula gives, and what the product gives."""
HANDLE = "blake3:" + "0" * 64


def _learned(model: Any, recipe: Any, x: Series, y: Series) -> tuple[Mapping[str, Any], Series]:
    """What a kind of model keeps of these rows, and the scores it gives them."""
    fixed = [np.array(one, order="C") for one in (x, y)]
    for one in fixed:
        one.setflags(write=False)
    names = tuple(f"factor-{at}" for at in range(x.shape[1]))
    inputs = BoundAlphaTrainingInput(HANDLE, names, *fixed)
    plan = BoundAlphaModelFitInput(HANDLE, "DIRECT_FIT", HANDLE, names)
    asked = BoundAlphaPredictionInput(HANDLE, names, fixed[0])
    with alpha_model_numerical_scope(model.describe_numerical_binding()):  # as a study fits it
        kept = model.fit(recipe=recipe, inputs=inputs, fit_plan=plan).estimator_content
        return kept.payload, model.predict(estimator=kept, inputs=asked).predictions


def _learned_from(rng: np.random.Generator, count: int = 300) -> tuple[Series, Series]:
    """Four factors of unlike spread, and returns that follow three of them, one in a curve."""
    x = rng.normal(size=(count, 4)) * (1.0, 0.5, 2.0, 1.0)
    y = 0.5 * x[:, 0] - 0.4 * x[:, 1] + 0.1 * x[:, 2] ** 2 + 0.3 * x[:, 3]
    return x, y + rng.normal(size=count)


def _in_spreads(x: Series) -> Series:
    return (x - x.mean(axis=0)) / x.std(axis=0)


def _ridge(rng: np.random.Generator) -> Pair:
    x, y = _learned_from(rng)
    z, penalty = _in_spreads(x), 10.0
    beta = np.linalg.solve(z.T @ z + penalty * np.eye(4), z.T @ (y - y.mean()))
    recipe = regularized_linear.build_regularized_linear_recipe(
        regularized_linear.RegularizedLinearParameters(family="ridge", alpha=penalty)
    )
    _, scores = _learned(regularized_linear.RegularizedLinearAdapter(), recipe, x, y)
    return y.mean() + z @ beta, scores


def _elastic_net(rng: np.random.Generator) -> Pair:
    x, y = _learned_from(rng)
    z, left, kappa, theta = _in_spreads(x), y - y.mean(), 0.1, 0.5
    penalty = kappa / theta * max(abs(z.T @ left) / len(y))
    beta = np.zeros(4)
    for _ in range(200):
        for j in range(4):
            g = z[:, j] @ (left - z @ beta + z[:, j] * beta[j]) / len(y)
            over = max(abs(g) - theta * penalty, 0)
            beta[j] = np.sign(g) * over / (np.mean(z[:, j] ** 2) + (1 - theta) * penalty)
    recipe = regularized_linear.build_regularized_linear_recipe(
        regularized_linear.RegularizedLinearParameters(
            family="elastic_net", alpha_max_multiplier=kappa, l1_ratio=theta
        )
    )
    kept, _ = _learned(regularized_linear.RegularizedLinearAdapter(), recipe, x, y)
    by_code = [float.fromhex(one) for one in kept["coefficient_hex"]] * x.std(axis=0)
    return beta, by_code


def _huber(rng: np.random.Generator) -> Pair:
    """The smallest value of the sum, reached by weighing the rows anew, and the value at the
    product's own weights with the best size of an error beside them."""
    x, y = _learned_from(rng, 120)
    y[::20] += 15
    epsilon, penalty, ones = 1.35, 1e-4, np.column_stack((np.ones(len(y)), x))

    def size(error: Series, tau: float = 1.0) -> float:
        for _ in range(500):
            near = abs(error) < epsilon * tau
            tau = math.sqrt(sum(error[near] ** 2) / (len(error) - epsilon**2 * sum(~near)))
        return tau

    def value(beta: Series) -> float:
        error = y - ones @ beta
        tau = size(error)
        u = abs(error / tau)
        phi = np.where(u < epsilon, u**2, 2 * epsilon * u - epsilon**2)
        return sum(tau + tau * phi) + penalty * sum(beta[1:] ** 2)

    beta = np.linalg.lstsq(ones, y, rcond=None)[0]
    for _ in range(60):
        error = y - ones @ beta
        tau = size(error)
        near = np.minimum(1, epsilon * tau / np.maximum(abs(error), 1e-12))
        shrunk = np.diag([0, *[penalty * tau] * 4])
        beta = np.linalg.solve(ones.T @ (near[:, None] * ones) + shrunk, ones.T @ (near * y))
    recipe = huber.build_huber_recipe(huber.HuberParameters(epsilon, penalty))
    kept, _ = _learned(huber.HuberLinearAdapter(), recipe, x, y)
    by_code = [float.fromhex(one) for one in (kept["intercept_hex"], *kept["coefficient_hex"])]
    return value(beta), value(np.array(by_code))


def _boosted(
    y: Series, groups: Iterable[Series], step: float, value: Callable[[float, int], float]
) -> Series:
    """The scores the formula gives, each tree's groups of rows taken as the product made them. A
    library sums what is left unexplained in single precision, and so does this."""
    score = np.full(len(y), y.mean())
    for group in groups:
        left = (y - score).astype(np.float32).astype(np.float64)
        for one in np.unique(group):
            rows = group == one
            score[rows] += step * value(left[rows].sum(), int(rows.sum()))
    return score


def _histogram_boosting(rng: np.random.Generator) -> Pair:
    x, y = _learned_from(rng, 400)
    step, penalty = 0.03, 1.0
    recipe = hist_gradient_boosting.build_hist_gradient_boosting_recipe(
        hist_gradient_boosting.HistGradientBoostingParameters(step, 15, penalty)
    )
    kept, scores = _learned(hist_gradient_boosting.HistGradientBoostingAdapter(), recipe, x, y)
    made = pickle.loads(base64.b64decode(kept["estimator_base64"]))
    known = made._bin_mapper.make_known_categories_bitsets()
    groups = [tree.predict(np.ascontiguousarray(x), *known, 1) for [tree] in made._predictors]
    return _boosted(y, groups, step, lambda total, count: total / (count + penalty)), scores


def _lightgbm(rng: np.random.Generator) -> Pair:
    x, y = _learned_from(rng, 600)
    y = y.astype(np.float32).astype(np.float64)  # as the library holds a return
    step, soft, penalty = 0.05, 10.0, 100.0
    recipe = lightgbm_dynamic_panel.build_dynamic_panel_lightgbm_recipe(
        lightgbm_dynamic_panel.DynamicPanelLightGBMParameters(
            seed=1729,
            num_leaves=31,
            learning_rate=step,
            max_depth=5,
            min_child_samples=50,
            lambda_l1=soft,
            lambda_l2=penalty,
            min_gain_to_split=0.01,
            feature_fraction=0.7,
            bagging_fraction=1.0,
            bagging_freq=0,
            training_policy="FIXED_ITERATION",
            fixed_iterations=20,
        )
    )
    kept, scores = _learned(lightgbm_dynamic_panel.DynamicPanelLightGBMAdapter(), recipe, x, y)
    runtime = lightgbm_dynamic_panel.load_lightgbm_runtime()
    groups = runtime.Booster(model_str=kept["model_text"]).predict(x, pred_leaf=True).T

    def value(total: float, count: int) -> float:
        return float(np.sign(total)) * max(abs(total) - soft, 0) / (count + penalty)

    return _boosted(y, groups, step, value), scores


def _strongest(rng: np.random.Generator) -> Pair:
    x, y = _learned_from(rng)
    q, apart, came = 3, x - x.mean(axis=0), y - y.mean()
    c = came @ apart / np.sqrt((apart**2).sum(axis=0) * sum(came**2))
    kept = np.argsort(-abs(c))[:q]
    recipe = rank_composite.build_rank_composite_recipe(rank_composite.RankCompositeParameters(q))
    _, scores = _learned(rank_composite.RankCompositeAdapter(), recipe, x, y)
    return sum(np.sign(c[j]) * x[:, j] for j in kept) / q, scores


WORKED: dict[str, tuple[tuple[str, Callable[[np.random.Generator], Pair]], ...]] = {
    "histogram-gradient-boosting": (
        (
            (
                r"\hat y_i^{(0)} = \bar y, \qquad \hat y_i^{(k)} = \hat y_i^{(k-1)} + \eta\, "
                r"\frac{\sum_{l \in L_k(i)} \left( y_l - \hat y_l^{(k-1)} \right)}{|L_k(i)| + "
                r"\lambda}"
            ),
            _histogram_boosting,
        ),
    ),
    "huber-regression": (
        (
            (
                r"\begin{aligned} & \min_{\beta_0, \beta, \tau} \sum_{i=1}^{N} \left( \tau + "
                r"\tau\, \varphi(u_i) \right) + \lambda \sum_{j} \beta_j^2 \\ & u_i = \frac{y_i "
                r"- \beta_0 - \sum_j \beta_j x_{i,j}}{\tau} \\ & \varphi(u) = \begin{cases} u^2 "
                r"& |u| < \varepsilon \\ 2 \varepsilon |u| - \varepsilon^2 & |u| \ge "
                r"\varepsilon \end{cases} \end{aligned}"
            ),
            _huber,
        ),
    ),
    "lightgbm-boosting": (
        (
            (
                r"\hat y_i^{(k)} = \hat y_i^{(k-1)} + \eta\, \frac{\operatorname{sign}(R) "
                r"\max(|R| - \lambda_1,\, 0)}{|L_k(i)| + \lambda_2}, \qquad R = \sum_{l \in "
                r"L_k(i)} \left( y_l - \hat y_l^{(k-1)} \right)"
            ),
            _lightgbm,
        ),
    ),
    "ridge-and-elastic-net": (
        (
            (
                r"\hat\beta = (Z^\top Z + \lambda I)^{-1} Z^\top (y - \bar y), \qquad \hat y_i "
                r"= \bar y + \sum_{j} \hat\beta_j z_{i,j}, \qquad z_{i,j} = \frac{x_{i,j} - "
                r"\bar x_j}{d_j}"
            ),
            _ridge,
        ),
        (
            (
                r"\hat\beta_j = \frac{\operatorname{sign}(g_j) \max(|g_j| - \theta \lambda,\, "
                r"0)}{\frac{1}{N} \sum_{i} z_{i,j}^2 + (1 - \theta) \lambda}, \qquad g_j = "
                r"\frac{1}{N} \sum_{i=1}^{N} z_{i,j} \Big( y_i - \bar y - \sum_{k \ne j} "
                r"\hat\beta_k z_{i,k} \Big), \qquad \lambda = \frac{\kappa}{\theta} \max_{j} "
                r"\Big| \frac{1}{N} \sum_{i=1}^{N} z_{i,j} (y_i - \bar y) \Big|"
            ),
            _elastic_net,
        ),
    ),
    "signed-rank-composite": (
        (
            (
                r"\hat y_i = \frac{1}{q} \sum_{j \in Q} \operatorname{sign}(\rho_j)\, x_{i,j}, "
                r"\qquad \rho_j = \frac{\sum_i (x_{i,j} - \bar x_j)(y_i - \bar y)}{\sqrt{\sum_i "
                r"(x_{i,j} - \bar x_j)^2 \sum_i (y_i - \bar y)^2}}"
            ),
            _strongest,
        ),
    ),
}


WRITTEN = {
    key: [one.tex for one in method.formulas if not one.states]
    for key, method in methods().items()
    if ".alpha_modeling." in method.code[0]
}
"""The formulas of every record of a kind of model."""


@pytest.mark.proves("alpha_modeling.a_formula_shown_gives_what_the_fit_gives")
@pytest.mark.parametrize("kind", [*WRITTEN], ids=str)
def test_a_models_formula_gives_what_its_fit_gives(kind: str) -> None:
    """Each under its own text: a formula that is new, or written otherwise, has no working."""
    assert [tex for tex, _ in WORKED[kind]] == WRITTEN[kind]
    for _, worked in WORKED[kind]:
        by_formula, by_product = worked(np.random.default_rng(1231))
        np.testing.assert_allclose(
            np.asarray(by_product, dtype=float), np.asarray(by_formula, dtype=float), rtol=1e-9
        )
