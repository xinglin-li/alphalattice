"""The Host's declared data-decision rule's bounds, on their own."""

import pytest

from alphalattice.control.data_platform.data_decision_rule import DataDecisionRule

TEST_SOURCE = "src/alphalattice/control/data_platform/data_decision_rule.py"


@pytest.mark.proves("data_platform.a_decision_rule_bounds_cases_and_listing_share_apart")
def test_the_case_count_and_listing_share_have_independent_bounds() -> None:
    """Grouped cases count once while their distinct listings decide the population share."""
    rule = DataDecisionRule()
    assert not rule.capped(10, 1000, affected_listings=20)
    assert rule.capped(11, 1000, affected_listings=1)
    assert rule.capped(1, 100, affected_listings=3)
    assert not rule.capped(1, 100, affected_listings=2)
