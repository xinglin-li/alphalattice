"""Which names of a day are measured beside their sector."""

from __future__ import annotations

import pytest

from alphalattice.capabilities.quant.cross_section import MIN_SECTOR_SAMPLE
from alphalattice.control.task_control.strategy_day import FEWEST, measured_sectors

TEST_SOURCE = "src/alphalattice/control/task_control/strategy_day.py"


@pytest.mark.proves("task_control.a_name_is_ranked_only_in_a_sector_of_five")
def test_a_sector_of_fewer_than_five_names_measures_nobody() -> None:
    """The fewest are those every factor is measured against."""
    assert FEWEST == MIN_SECTOR_SAMPLE
    assert measured_sectors(["A", "B", None, *"AABABAB"]) == [
        "A",
        None,
        None,
        *"AA",
        None,
        "A",
        None,
        "A",
        None,
    ]
