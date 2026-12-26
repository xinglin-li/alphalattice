"""A name's place among its sector's, by size alone."""

from __future__ import annotations

import numpy as np
import pytest

from alphalattice.control.task_control.strategy_day import sector_ranks

TEST_SOURCE = "src/alphalattice/control/task_control/strategy_day.py"

NONE = np.nan


@pytest.mark.proves("task_control.a_rank_is_a_place_inside_its_sector_with_ties_shared")
@pytest.mark.parametrize(
    ("values", "sectors", "places"),
    [
        pytest.param([3, 1, 2], "AAA", [1, 0, 0.5], id="by-size"),
        pytest.param([1, 2, 2, 5], "AAAA", [0, 0.5, 0.5, 1], id="equal-values-share"),
        pytest.param([7, 7], "AA", [0.5, 0.5], id="all-equal"),
        pytest.param([9, 1, 4, 8], "ABAB", [1, 0, 0, 1], id="each-sector-alone"),
        pytest.param([9, NONE, 4], "AAA", [1, NONE, 0], id="a-missing-value-takes-no-place"),
        pytest.param([9, NONE], "AA", [0.5, NONE], id="a-lone-value-stands-in-the-middle"),
        pytest.param([9, 4, 1], ["A", None, "A"], [1, NONE, 0], id="no-sector-no-place"),
        pytest.param([NONE, NONE], "AA", [NONE, NONE], id="no-value-at-all"),
    ],
)
def test_a_rank_is_a_place_inside_the_sector(values, sectors, places) -> None:
    """The second factor, the first turned over, is ranked by itself."""
    column = np.array(values, dtype=float)

    ranks = sector_ranks(np.column_stack([column, -column]), list(sectors))

    np.testing.assert_array_equal(ranks[:, 0], places)
    np.testing.assert_allclose(ranks[:, 1], 1 - np.array(places, dtype=float), atol=1e-15)
