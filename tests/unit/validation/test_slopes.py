"""The slopes of one series on others, with an error that allows for time (validation.slopes)."""

from __future__ import annotations

from math import sqrt

import numpy as np
import pytest

from alphalattice.capabilities.validation.screening_statistics import newey_west_lag
from alphalattice.capabilities.validation.slopes import slopes_over_time

TEST_SOURCE = "src/alphalattice/capabilities/validation/slopes.py"


@pytest.mark.proves("validation.a_slopes_error_allows_for_time")
def test_a_slope_and_its_error_are_what_the_formula_gives_by_hand() -> None:
    """One other beside a constant: the slope by deviations, and Newey and West's sum by lags."""
    rng = np.random.default_rng(3)
    x = rng.normal(size=200)
    noise = np.convolve(rng.normal(size=204), np.ones(5), "valid")
    y = 1.0 + 0.7 * x + noise
    found = slopes_over_time(y, x[:, None])
    apart = x - x.mean()
    slope = apart @ y / (apart @ apart)
    left = y - y.mean() - slope * apart
    pushed, lag = apart * left, newey_west_lag(200)
    spread = pushed @ pushed + sum(
        2 * (1 - back / (lag + 1)) * (pushed[back:] @ pushed[:-back]) for back in range(1, lag + 1)
    )
    error = sqrt(spread * 200 / 198) / (apart @ apart)
    assert found.weighed(1.0) == pytest.approx((slope, error))
    assert found.explained == pytest.approx(1 - left @ left / ((y - y.mean()) @ (y - y.mean())))


@pytest.mark.proves("validation.a_slopes_error_allows_for_time")
def test_a_difference_of_two_slopes_has_an_error_of_its_own() -> None:
    rng = np.random.default_rng(4)
    beside = rng.normal(size=(300, 2))
    found = slopes_over_time(beside @ [2.0, 0.5] + rng.normal(size=300), beside)
    value, error = found.weighed(1.0, -1.0)
    spread = found.covariance
    assert value == pytest.approx(found.slopes[0] - found.slopes[1])
    assert error == pytest.approx(sqrt(spread[0, 0] + spread[1, 1] - 2 * spread[0, 1]))
