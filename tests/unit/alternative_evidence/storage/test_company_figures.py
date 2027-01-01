"""Which ratios move a share figure."""

from __future__ import annotations

import pytest

from alphalattice.foundation.market_data_ops.publication.projection import is_share_split

TEST_SOURCE = "src/alphalattice/evidence/alternative_evidence/storage/company_figures.py"


@pytest.mark.proves("alternative_evidence.a_share_figure_moves_by_a_split_alone")
def test_a_split_moves_a_share_figure_and_a_part_given_away_does_not() -> None:
    """The figures' view has this rule in SQL, held to it beside the store."""
    splits = [4.0, 20.0, 1.5, 1.05, 1 / 8, 0.05, 0.333333, 250.0]
    given_away = [1.281, 1.253, 1.589, 1.128, 1.196, 1.324, 1.998, 0.9535]
    assert [is_share_split(one) for one in splits] == [True] * len(splits)
    assert [is_share_split(one) for one in given_away] == [False] * len(given_away)
