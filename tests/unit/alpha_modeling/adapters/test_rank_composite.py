"""Which factors the equal-weight composite keeps, and what it makes of them."""

from __future__ import annotations

import numpy as np
import pytest

from alphalattice.capabilities.alpha_modeling.adapters.rank_composite import (
    RankCompositeParameters,
    fit_rank_composite,
)

TEST_SOURCE = "src/alphalattice/capabilities/alpha_modeling/adapters/rank_composite.py"


@pytest.mark.proves("alpha_modeling.the_plain_composite_keeps_the_strongest")
def test_the_strongest_are_kept_alike_and_turned_the_right_way() -> None:
    """One that points down is turned, a flat one never wins a place, and of two equally strong the
    first by its name is kept, whatever the order of the columns."""
    came = np.array([1.0, 2.0, 3.0, 4.0])
    columns = {"up": came, "flat": np.ones(4), "down": -came, "a-twin": came, "weak": came % 3}
    for names in (tuple(columns), tuple(reversed(columns))):
        fit = fit_rank_composite(
            parameters=RankCompositeParameters(2),
            ordered_feature_ids=names,
            training_features=np.column_stack([columns[name] for name in names]),
            training_targets=came,
        )
        assert fit.selected_feature_ids == ("a-twin", "down")
        weights = dict(zip(names, fit.coefficients.tolist(), strict=True))
        assert weights == {"up": 0, "flat": 0, "down": -0.5, "a-twin": 0.5, "weak": 0}
