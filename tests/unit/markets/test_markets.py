"""A market is what its file says, and one that is not declared is refused by name."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from alphalattice import markets
from alphalattice.markets import declared_markets, market

TEST_SOURCE = "src/alphalattice/markets/__init__.py"
OURS = {
    path.name: json.loads(path.read_text(encoding="utf-8"))
    for path in Path(markets.__file__).parent.glob("*.json")
}
"""Read once here: a unit test opens no shipped file."""
pytestmark = pytest.mark.proves("markets.a_market_is_what_its_file_says")


def test_new_york_is_the_market_of_its_exchanges_and_of_a_listing_that_names_none() -> None:
    """Every number is the one the product took for granted before it had a file."""
    ours = market("XNYS")
    assert market("XNAS") is ours and market(None) is ours
    assert (ours.calendar, ours.zone.key, ours.currency) == ("XNYS", "America/New_York", "USD")
    assert (ours.quote_scale, ours.annual_sessions, ours.year_sessions) == (1, 252, 252)
    assert (ours.reference, ours.reach) == ("SPY", "held")
    assert ours.sources["yfinance"].prices == "split_adjusted"
    with pytest.raises(ValueError, match=r"market\.undeclared: XASX"):
        market("XASX")


def test_a_rule_is_the_one_of_its_day_and_an_unproved_one_is_refused_with_why() -> None:
    """A day before it began has no answer either, and none is made up."""
    ours = market("XNYS")
    assert ours.rule("settlement_days", date(2024, 5, 28)) == 1
    for name, day, why in (
        ("settlement_days", date(2024, 5, 27), "says nothing of settlement_days on 2024-05-27"),
        ("band", date(2026, 7, 1), "limit-up limit-down band"),
        ("tax", date(2026, 7, 1), "says nothing of tax"),
    ):
        with pytest.raises(ValueError, match=rf"market\.rule_unknown: XNYS {name}: .*{why}"):
            ours.rule(name, day)


SUNDAY: dict[str, Any] = {
    **OURS["XNYS.json"],
    **{"id": "XTAE", "mics": ["XTAE"], "of_the_unnamed": False, "zone": "Asia/Jerusalem"},
}


NOTICE = {
    **{"year": 2027, "page": "https://example.com/notice", "published": "2026-12-23"},
    "days": ["2027-01-01"],
}


@pytest.mark.parametrize(
    ("change", "named"),
    [
        ({"id": "XSAU"}, "id"),
        ({"name": {"en": "Tel Aviv"}}, "name"),
        ({"zone": "Asia/Nowhere"}, "Asia/Nowhere"),
        ({"reach": "sold"}, "reach"),
        ({"annual_sessions": 0}, "annual_sessions"),
        ({"mics": ["XTAE", "XNAS"]}, "XNAS, which another file has"),
        ({"rules": {"lot": [{"value": None, "since": None, "page": "p"}]}}, "rules.lot"),
        ({"closures": [NOTICE | {"days": ["2027-01-01", "2027-01-02"]}]}, "closures"),
        ({"closures": [NOTICE | {"year": 2028}]}, "closures"),
        ({"colour": "blue"}, "colour"),
        ({"of_the_unnamed": True}, "One market's file, and one alone"),
    ],
    ids=[
        "id",
        "name",
        "zone",
        "reach",
        "year",
        "exchange",
        "rule",
        "a-saturday",
        "another-year",
        "unknown",
        "unnamed",
    ],
)
def test_a_file_that_breaks_its_form_stops_the_start_and_is_named(
    tmp_path: Path, change: dict[str, Any], named: str
) -> None:
    """The file and the field are said; whole, the same file is one more market and no code."""
    (tmp_path / "XNYS.json").write_text(json.dumps(OURS["XNYS.json"]), encoding="utf-8")
    added = tmp_path / "XTAE.json"
    added.write_text(json.dumps(SUNDAY), encoding="utf-8")
    found, unnamed = declared_markets(tmp_path)
    assert found.keys() == {"XNYS", "XNAS", "XTAE"} and unnamed.id == "XNYS"
    added.write_text(json.dumps(SUNDAY | change), encoding="utf-8")
    with pytest.raises(ValueError, match=named):
        declared_markets(tmp_path)


@pytest.mark.parametrize(
    ("mic", "zone", "suffix", "currency", "scale", "reach"),
    [
        ("XHKG", "Asia/Hong_Kong", ".HK", "HKD", 1, "held"),
        ("XTKS", "Asia/Tokyo", ".T", "JPY", 1, "compared"),
        ("XLON", "Europe/London", ".L", "GBP", 0.01, "compared"),
    ],
    ids=["hong-kong", "tokyo", "london-pence"],
)
def test_each_cash_market_names_its_quote(
    mic: str, zone: str, suffix: str, currency: str, scale: float, reach: str
) -> None:
    """A Yahoo price bears the local currency, published quote scale and calendar."""
    of = market(mic)
    assert (of.calendar, of.zone.key) == (mic, zone)
    assert (of.sources["yfinance"].suffix, of.sources["yfinance"].prices) == (
        suffix,
        "split_adjusted",
    )
    assert (of.currency, of.quote_scale, of.reach) == (currency, scale, reach)
