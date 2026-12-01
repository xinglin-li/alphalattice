"""The optimizer's deterministic selection, in memory."""

import numpy as np
import pytest

from alphalattice.investment.portfolio_strategy_lab.optimizer.service import (
    stable_rank_buffered_top_k,
    stable_top_k,
)

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/optimizer/service.py"


@pytest.mark.proves("portfolio_strategy_lab.top_k_selection_is_deterministic")
def test_top_k_ties_are_deterministic_and_universe_size_is_not_fixed() -> None:
    """Equal scores select by position at any universe size, and rank retention reads the target."""
    scores = np.asarray([1.0, 2.0, 2.0, 0.0, 2.0])
    eligible = np.asarray([True, True, True, True, True])
    np.testing.assert_array_equal(stable_top_k(scores, eligible, 3), [1, 2, 4])

    selected = stable_top_k(np.linspace(-1.0, 1.0, 317), np.ones(317, dtype=np.bool_), 20)
    assert selected.shape == (20,)

    buffered = stable_rank_buffered_top_k(
        scores=np.asarray([6.0, 5.0, 4.0, 3.0, 2.0]),
        eligible=np.ones(5, dtype=np.bool_),
        previous_target_weights=np.asarray([0.0, 0.0, 0.0, 0.5, 0.5]),
        top_k=2,
        exit_rank=4,
    )
    # Intended target, not the marked-reference book, decides rank retention.
    np.testing.assert_array_equal(buffered, [0, 1, 3])
