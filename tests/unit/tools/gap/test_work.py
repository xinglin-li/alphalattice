"""Check the fitted gap against the reference and replay the later sessions."""

import warnings
from dataclasses import replace

import numpy as np
import pytest
from statsmodels.regression.linear_model import OLS
from statsmodels.tools.sm_exceptions import CollinearityWarning, InterpolationWarning
from statsmodels.tsa.stattools import adfuller, coint, kpss

from alphalattice.tools.gap.work import HalfTime, fit, replay

TEST_SOURCE = "src/alphalattice/tools/gap/work.py"


@pytest.mark.proves("tools.gap_figures_match_the_reference_tests")
def test_the_fit_matches_statsmodels() -> None:
    """The ratio, test statistics and p-values use the very same fitted sessions."""
    rng = np.random.default_rng(104)
    other = rng.normal(size=378).cumsum()
    own = 1.4 * other + rng.normal(size=len(other))
    result = fit(np.column_stack((own, other)), np.arange(len(other)))

    reference = OLS(own, np.column_stack((np.ones(len(other)), other))).fit()
    eg_stat, eg_p, _ = coint(own, other, trend="c", autolag="aic", return_results=False)
    adf = adfuller(reference.resid, regression="c", autolag="AIC", result_object=True)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", InterpolationWarning)
        kp = kpss(reference.resid, regression="c", nlags="auto", result_object=True)

    assert result.ratio == reference.params[1]
    assert result.engle_granger is not None
    assert (result.engle_granger.statistic, result.engle_granger.p_value) == (eg_stat, eg_p)
    assert (result.adf.statistic, result.adf.p_value) == (adf.statistic, adf.pvalue)
    assert (result.kpss.statistic, result.kpss.p_value) == (kp.statistic, kp.pvalue)
    assert result.verdict == "returns"

    close = other + rng.normal(scale=1e-7, size=len(other))
    with pytest.warns(CollinearityWarning):
        statistic, _, _ = coint(close, other, trend="c", autolag="aic", return_results=False)
    assert np.isneginf(statistic)
    degenerate = fit(np.column_stack((close, other)), np.arange(len(other)))
    assert degenerate.engle_granger is None
    assert degenerate.verdict == "cannot_tell"


@pytest.mark.proves("tools.a_later_open_gap_stays_open_when_it_narrows")
@pytest.mark.parametrize("has_half_time", [True, False])
@pytest.mark.parametrize(
    ("offset", "crosses", "breaks"),
    [
        pytest.param(None, False, False, id="first-breach-on-final-session"),
        pytest.param(-1, False, False, id="open-one-session-short"),
        pytest.param(0, False, True, id="open-at-the-boundary"),
        pytest.param(-1, True, False, id="crosses-before-the-boundary"),
        pytest.param(0, True, True, id="crosses-at-the-boundary"),
        pytest.param(1, True, True, id="crosses-after-the-boundary"),
    ],
)
def test_a_later_gap_can_narrow_without_closing(
    has_half_time: bool, offset: int | None, crosses: bool, breaks: bool
) -> None:
    """A break needs enough sessions from the first wide observation to a center crossing."""
    rng = np.random.default_rng(104)
    other = rng.normal(0.0, 0.01, 378).cumsum()
    model = fit(np.column_stack((1.4 * other + rng.normal(0.0, 0.004, 378), other)), np.arange(378))
    model = replace(model, half_time=HalfTime(3.0, 2.0, 4.0) if has_half_time else None)

    horizon = 9 if has_half_time else 63
    elapsed = 0 if offset is None else horizon + offset
    next_other = other[: horizon + 3]
    next_gap = np.full(len(next_other), 1.5 * model.swing)
    next_gap[-1 - elapsed] = 3.0 * model.swing
    if crosses:
        next_gap[-1] = -0.5 * model.swing
    next_own = model.intercept + model.ratio * next_other + next_gap
    later = replay(model, np.column_stack((next_own, next_other)), np.arange(len(next_gap)))

    assert later.ratio_broke is breaks
