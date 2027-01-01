from datetime import UTC, datetime

import pytest

from alphalattice.foundation.market_data_ops.storage.issuers import issuer_rows

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/storage/issuers.py"


@pytest.mark.proves("market_data_ops.issuer_links_follow_published_instruments")
def test_two_verified_instruments_share_an_issuer_and_an_identical_name_does_not() -> None:
    when = datetime(2026, 12, 28, 21, tzinfo=UTC)
    entries = (
        ("hk-share", "0700.HK", "XHKG", "HKD", "2018-01-01"),
        ("us-receipt", "TCEHY", "XNYS", "USD", "2018-01-01"),
        ("other-share", "OTHER", "XNYS", "USD", "2018-01-01"),
        ("different-clock", "TCEHY", "XTKS", "USD", "2018-01-01"),
        ("later-ticker-owner", "TCEHY", "XNYS", "USD", "2027-01-01"),
    )
    aliases = [
        dict(
            listing_id=key,
            symbol=symbol,
            issuer_name="Tencent Holdings",
            valid_from=first,
            valid_to=None,
        )
        for key, symbol, _, _, first in entries
    ]
    rows = issuer_rows(
        aliases, {key: (mic, currency) for key, _, mic, currency, _ in entries}, when
    )
    assert {row["listing_id"] for row in rows} == {"hk-share", "us-receipt"}
    assert len({row["issuer_id"] for row in rows}) == 1
    assert {row["instrument_figi"] for row in rows} == {"BBG000BJ35N5", "BBG000SGZ3Z0"}
