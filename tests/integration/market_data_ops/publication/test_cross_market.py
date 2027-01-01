"""Market clocks and rates, using invented observations and UTC cutoffs."""

from __future__ import annotations

import numpy as np
import pytest

from alphalattice.foundation.market_data_ops.publication.cross_market import close_pairs, rate_on

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/publication/cross_market.py"


@pytest.mark.proves("market_data_ops.cross_market_asof_uses_utc")
def test_a_later_close_stays_out_and_a_closed_day_reuses_the_last_observation() -> None:
    tokyo = np.array(["2026-08-05T06:30", "2026-08-06T06:30", "2026-08-07T06:30"], "datetime64[m]")
    new_york = np.array(
        ["2026-08-04T20:00", "2026-08-05T20:00", "2026-08-07T20:00"], "datetime64[m]"
    )

    east = close_pairs(tokyo, new_york)
    assert east.first.tolist() == [0, 1, 2]
    assert east.second.tolist() == [0, 1, 1]
    assert east.new_observations().tolist() == [0, 1]
    assert np.array_equal(east.cutoff, tokyo)
    west = close_pairs(new_york, tokyo)
    assert west.first.tolist() == [1, 2]
    assert west.second.tolist() == [0, 2]
    assert (tokyo[west.second] <= new_york[west.first]).all()

    required = np.array(["2026-08-04", "2026-08-04", "2026-08-05", "2026-08-06"], "datetime64[D]")
    rates = np.array(["2026-08-04", "2026-08-06"], "datetime64[D]")
    np.testing.assert_equal(
        rate_on(required, rates, np.array([0.13, 0.125])), np.array([0.13, 0.13, np.nan, 0.125])
    )
