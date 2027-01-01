from datetime import date

import pytest

from alphalattice.foundation.market_data_ops.sources.h10_rates import checked_rates

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/sources/h10_rates.py"


@pytest.mark.proves("market_data_ops.h10_rates_keep_their_date_and_currency")
def test_the_reference_rate_keeps_its_day_and_is_normalized_to_usd() -> None:
    example = (
        '"Currency:","HKD","GBP","JPY"\n'
        '"Unique Identifier:","H10/H10/RXI_N.B.HK","H10/H10/RXI$US_N.B.UK","H10/H10/RXI_N.B.JA"\n'
        '"Time Period","RXI_N.B.HK","RXI$US_N.B.UK","RXI_N.B.JA"\n'
        "2026-08-06,8.00,1.25,100.00\n"
        "2026-08-07,ND,1.24,101.00\n"
    )
    first, absent = date(2026, 8, 6), date(2026, 8, 7)
    rates = checked_rates(example, {(first, "HKD"), (first, "GBP"), (absent, "HKD")})
    assert rates == {(first, "HKD"): 0.125, (first, "GBP"): 1.25}
