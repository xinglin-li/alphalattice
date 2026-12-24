"""Where a table made for research must end."""

from __future__ import annotations

from datetime import date

import pytest

from alphalattice.foundation.feature_engine.runtime.strategy_day_export import open_until

TEST_SOURCE = "src/alphalattice/foundation/feature_engine/runtime/strategy_day_export.py"


@pytest.mark.proves("feature_engine.a_research_table_ends_a_year_before_the_last_session")
@pytest.mark.parametrize(
    ("last", "until"),
    [
        pytest.param(date(2026, 8, 3), date(2025, 8, 3), id="a-year-before"),
        pytest.param(date(2028, 2, 29), date(2027, 2, 28), id="a-leap-day"),
    ],
)
def test_a_table_for_research_ends_a_year_before_the_last_session(last, until) -> None:
    """The year that judges a file is the last one held."""
    assert open_until(last) == until
