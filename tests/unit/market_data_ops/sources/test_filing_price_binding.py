"""A filing's own value per share tells its security's price series from another's."""

from datetime import date

import pytest

from alphalattice.foundation.market_data_ops.sources.contracts import CorporateActionEvent
from alphalattice.foundation.market_data_ops.sources.filing_price_binding import (
    FiledPositionPrice,
    FilingPriceStatus,
    compare_filed_prices,
    filing_price_coverage,
    filing_price_needs,
)
from alphalattice.foundation.market_data_ops.sources.filings import FilingMember, FundFiling

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/sources/filing_price_binding.py"
REPORT = date(2022, 6, 30)
SPLIT = date(2022, 7, 18)


def _split(ratio: float) -> CorporateActionEvent:
    return CorporateActionEvent("staged", "fixture", SPLIT, "SPLIT", ratio)


@pytest.mark.proves("market_data_ops.named_list_prices_match_filed_closes")
@pytest.mark.parametrize(
    ("shares", "value", "close", "actions", "standing"),
    [
        ("10", "1480", 148.0, (), "VERIFIED"),
        ("10", "1480", 150.0, (), "PRICE_DIFFERS"),
        ("2", "4000", 100.0, (_split(20.0),), "VERIFIED"),
        ("2", "4000", 100.0, (_split(20.0), _split(10.0)), "NO_ACTION_DATA"),
        ("2", "4000", 100.0, None, "NO_ACTION_DATA"),
        ("10", "50", 5.01, (), "VERIFIED"),
        ("", "50", 5.0, (), "NO_VERIFIED_LISTING"),
        ("10", "1480", None, (), "NO_VERIFIED_LISTING"),
    ],
    ids=[
        "the-same-class",
        "the-other-class",
        "a-later-split",
        "two-ratios-one-day",
        "no-actions",
        "one-cent",
        "no-shares",
        "no-close",
    ],
)
def test_a_filed_value_per_share_proves_the_series(shares, value, close, actions, standing) -> None:
    """The close stands only on the filing's own basis, its later splits undone."""
    filed = {"isin": "US02079K3059", "filed_shares": shares, "filed_value_usd": value}
    position = FiledPositionPrice.from_source("001", REPORT, filed)
    closes = {} if close is None else {REPORT: close}
    (check,) = compare_filed_prices((position,), closes, actions)
    assert check.status == FilingPriceStatus[standing]


@pytest.mark.proves("market_data_ops.named_list_prices_match_filed_closes")
@pytest.mark.parametrize(
    ("last_close", "first_stay", "last_stay"),
    [
        (10.0, {}, {date(2022, 7, 12): "NOT_SERVED"}),
        (
            11.0,
            {date(2022, 7, 8): "PRICE_DIFFERS"},
            dict.fromkeys((date(2022, 7, 11), date(2022, 7, 12)), "PRICE_DIFFERS"),
        ),
    ],
    ids=["the-same-company", "the-ticker-was-given-away"],
)
def test_a_stay_ends_where_a_later_filing_says_another_company(
    last_close, first_stay, last_stay
) -> None:
    """Each filing is the list until the next is public, and its report day checks who it is."""
    source = {"isin": "US0000000000", "filed_shares": "10", "filed_value_usd": "100"}
    source |= {"as_filed_ticker": "OLD", "ticker": "NEW", "issuer": "Example"}
    member = FilingMember("1", source)

    def filed(accession: str, report: date, public: date) -> FundFiling:
        return FundFiling(accession, "NPORT-P", "-", report, public, None, ("1",), (member,))

    filings = (
        (date(2022, 7, 7), filed("001", REPORT, date(2022, 7, 6))),
        (date(2022, 7, 11), filed("002", date(2022, 7, 8), date(2022, 7, 8))),
    )
    july = tuple(date(2022, 7, day) for day in (1, 5, 6, 7, 8, 11, 12))
    last, first = filing_price_needs(filings, (REPORT, *july), REPORT, date(2022, 7, 12))
    assert (first.tickers, first.sessions) == (("OLD", "NEW"), (date(2022, 7, 7), date(2022, 7, 8)))
    assert last.sessions == (date(2022, 7, 11), date(2022, 7, 12))
    closes = {REPORT: 10.0, date(2022, 7, 7): 10.0}
    closes |= {date(2022, 7, 8): last_close, date(2022, 7, 11): last_close}
    rows = filing_price_coverage((last, first), closes, ())
    said = [{day: reason.name for day, reason in row.missing.items()} for row in rows]
    assert said == [last_stay, first_stay]
