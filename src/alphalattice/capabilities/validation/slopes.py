"""How one series moved with others over the same sessions, with an error that allows for time."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from alphalattice.capabilities.validation.screening_statistics import FloatArray, newey_west_lag


@dataclass(frozen=True, slots=True)
class SlopesOverTime:
    """A series on others, by least squares beside a constant."""

    slopes: FloatArray
    """How far the series moved for each one of another's, the others held still."""
    covariance: FloatArray
    """Of the slopes, allowing for days that are alike when they follow each other and for days
    that swing more than others (Newey and West)."""
    explained: float
    """The share of the series' variance they explain together."""

    def weighed(self, *weights: float) -> tuple[float, float]:
        """A weighted sum of the slopes, and its standard error."""
        by = np.asarray(weights, dtype=np.float64)
        return float(by @ self.slopes), float(np.sqrt(by @ self.covariance @ by))


def slopes_over_time(values: FloatArray, beside: FloatArray) -> SlopesOverTime:
    """The slopes of a series on others.

    Args:
        values: The series, one finite value a session in time order.
        beside: The others over the same sessions, a column each.
    """
    from statsmodels.regression.linear_model import OLS  # lazy: only a fit
    from statsmodels.stats.sandwich_covariance import cov_hac  # lazy: only a fit

    constant = np.ones(len(beside))
    fitted = OLS(values, np.column_stack((constant, beside)), missing="raise").fit()
    covariance = np.asarray(cov_hac(fitted, nlags=newey_west_lag(len(values)), use_correction=True))
    return SlopesOverTime(np.asarray(fitted.params[1:]), covariance[1:, 1:], float(fitted.rsquared))


__all__ = ["SlopesOverTime", "slopes_over_time"]
