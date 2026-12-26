"""What a path does beside another: one beta in two forms, and no ratio without its divisor."""

from __future__ import annotations

import numpy as np
import pytest

from alphalattice.capabilities.portfolio_backtesting.active_metrics import (
    beta,
    information_ratio,
    sample_deviation,
    window_beta,
)
from alphalattice.capabilities.portfolio_backtesting.metrics import (
    evaluate_raw_simple_return_path,
    sharpe_ratio,
)

TEST_SOURCE = "src/alphalattice/capabilities/portfolio_backtesting/active_metrics.py"


@pytest.mark.proves("portfolio_backtesting.one_beta_in_both_its_forms")
@pytest.mark.parametrize("size", [2, 3, 63, 252, 600])
def test_a_beta_for_a_path_and_one_for_a_window_are_one_number(size: int) -> None:
    """The form a portfolio's record holds and the form a factor's values hold agree to 1e-12."""
    rng = np.random.default_rng(size)
    for scale in (1e-4, 1e-2, 1.0):
        market = rng.normal(0.0, scale, size)
        own = 0.9 * market + rng.normal(0.0, scale, size)
        slope = beta(own, market)
        assert slope is not None
        assert window_beta(own, market) == pytest.approx(slope, rel=1e-12, abs=1e-12)


@pytest.mark.proves("portfolio_backtesting.no_ratio_without_its_divisor")
def test_a_benchmark_that_never_moves_gives_no_beta() -> None:
    """Rounding gives a constant path a variance near 1e-40, and no beta is read from it."""
    own = np.random.default_rng(11).normal(0.0004, 0.01, size=200)
    flat = np.full(200, 0.0007)
    assert float(np.var(flat, ddof=1)) > 0.0
    assert beta(own, flat) is None and beta(own, np.zeros(200)) is None
    assert np.isnan(window_beta(own, np.zeros(200)))


@pytest.mark.proves("portfolio_backtesting.no_ratio_without_its_divisor")
@pytest.mark.parametrize("size", [1e-9, 1e-4, 0.0007, 0.02, 0.1])
@pytest.mark.parametrize("sessions", [2, 200, 504, 2008])
def test_a_deviation_that_is_only_rounding_divides_nothing(size: float, sessions: int) -> None:
    """A path that is the same every day, or stays as far from its benchmark every day, has no
    ratio of either kind, however large its returns are; a hair's movement gives it one."""
    benchmark = np.random.default_rng(sessions).normal(0.0, size, size=sessions)
    for returns, beside in (
        (np.full(sessions, size), 0.0 * benchmark),
        (benchmark + size, benchmark),
    ):
        path = evaluate_raw_simple_return_path(
            gross_simple_returns=returns,
            one_way_turnovers=np.full(sessions, 0.1),
            benchmark_simple_returns=beside,
            cost_bps=5.0,
        )
        assert path.tracking_error == 0.0 and path.information_ratio is None
    assert sharpe_ratio(np.full(sessions, size)) is None
    moved = benchmark + size * (1.0 + 1e-9 * np.arange(sessions))
    assert sample_deviation(moved - benchmark, moved, benchmark) == np.std(
        moved - benchmark, ddof=1
    )


@pytest.mark.proves("portfolio_backtesting.no_ratio_without_its_divisor")
def test_a_path_that_repeats_its_benchmark_has_no_information_ratio() -> None:
    """Without a tracking error the ratio is absent, neither the best there is nor a zero."""
    benchmark = np.random.default_rng(3).normal(0.0004, 0.01, size=120)
    assert information_ratio(benchmark - benchmark, 0.0) is None
    repeated = evaluate_raw_simple_return_path(
        gross_simple_returns=benchmark,
        one_way_turnovers=np.zeros(120),
        benchmark_simple_returns=benchmark,
        cost_bps=5.0,
    )
    assert repeated.tracking_error == 0.0 and repeated.information_ratio is None
    assert repeated.beta == pytest.approx(1.0)
