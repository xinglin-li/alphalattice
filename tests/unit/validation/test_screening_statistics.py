"""The corrections and errors every study shares, each by its own published rule."""

from __future__ import annotations

import numpy as np
import pytest

from alphalattice.capabilities.validation.screening_statistics import (
    benjamini_yekutieli,
    benjamini_yekutieli_mark,
    newey_west_lag,
    sector_ranks,
)

TEST_SOURCE = "src/alphalattice/capabilities/validation/screening_statistics.py"

NONE = np.nan


@pytest.mark.proves("validation.a_correction_says_the_same_as_a_value_and_as_a_mark")
@pytest.mark.parametrize("alpha", [0.01, 0.05, 0.1])
def test_the_mark_of_many_tests_lets_through_those_their_adjusted_values_do(alpha: float) -> None:
    """The mark a page shows and the adjusted values a study keeps let the same factors pass."""
    rng = np.random.default_rng(5)
    somebody = 0
    for tested in (1, 2, 53, 200):
        found = rng.random(tested) ** 6
        adjusted = benjamini_yekutieli(tuple((f"{i:03}", float(p)) for i, p in enumerate(found)))
        passed = {i for i in range(tested) if adjusted[f"{i:03}"] <= alpha}
        mark = benjamini_yekutieli_mark(found.tolist(), alpha)
        assert {i for i in range(tested) if found[i] <= mark} == passed
        somebody += len(passed)
    assert somebody
    # The published rule's own steps: 4 (n / 100) ^ (2 / 9), rounded down.
    assert [newey_west_lag(days) for days in (1, 50, 100, 252, 1000, 2500)] == [1, 3, 4, 4, 6, 8]


@pytest.mark.proves("validation.a_rank_is_a_place_inside_its_sector_with_ties_shared")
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
