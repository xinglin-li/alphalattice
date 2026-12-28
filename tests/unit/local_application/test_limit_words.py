"""What a day says of the limits its owner set."""

from __future__ import annotations

from typing import Any

import pytest

from alphalattice.interface.local_application.limit_words import limit_words

TEST_SOURCE = "src/alphalattice/interface/local_application/limit_words.py"
NAMES = {"a": "NVDA", "b": "AMD", "c": "MU", "d": "JPM", "e": "XOM"}


def _changed(limit: str, listing: str, asked: float, given: float) -> dict[str, Any]:
    return {"limit": limit, "listing_id": listing, "asked": asked, "given": given}


DAY: dict[str, Any] = {
    "limits": {
        "largest_name": 0.1,
        "largest_sector": 0.255,
        "traded_a_day": 0.2,
        "deepest_fall": 0.2,
    },
    "fall": {"share": 0.2134, "since": "2026-09-01", "through": "2026-09-08"},
    "unknown": ["e"],
    "changed": [
        _changed("deepest_fall", "e", 0.05, 0.02),
        _changed("largest_name", "b", 0.12, 0.1),
        _changed("largest_name", "a", 0.2, 0.1),
        _changed("largest_name", "c", 0.11, 0.1),
        _changed("largest_name", "d", 0.105, 0.1),
    ],
    "past": [{"limit": "largest_sector", "name": "Technology", "share": 0.31}],
}


@pytest.mark.proves("local_application.a_day_says_what_its_owners_limits_did")
def test_each_limit_met_says_what_it_changed_and_what_goes_on() -> None:
    """The names it changed most stand first, and a limit nothing met has no row."""
    said = {row["limit"]: (row["value"], row["words"]) for row in limit_words(DAY, NAMES, "en")}
    assert said == {
        "deepest_fall": (
            "20%",
            "The book stands 21.34% under its highest value of 2026-09-01. Nothing is added until"
            " you let it; reductions go on. It changed XOM from 5% to 2%.",
        ),
        "largest_name": (
            "10%",
            "It changed NVDA from 20% to 10%, AMD from 12% to 10%, MU from 11% to 10% and 1 more.",
        ),
        "largest_sector": (
            "25.5%",
            "Past it already, so not increased and not reduced for it: Technology 31%. Sector not"
            " known, each counted as one of its own: XOM.",
        ),
    }


@pytest.mark.proves("local_application.a_day_says_what_its_owners_limits_did")
def test_a_day_that_met_no_limit_says_nothing() -> None:
    assert limit_words(None, NAMES, "en") == []
    assert limit_words({"limits": DAY["limits"]}, NAMES, "zh") == []


@pytest.mark.proves("local_application.a_day_says_what_its_owners_limits_did")
def test_a_sector_nobody_knows_is_said_though_nothing_changed() -> None:
    [row] = limit_words({"limits": DAY["limits"], "unknown": ["e"]}, NAMES, "en")
    assert row["limit"] == "largest_sector"
    assert row["words"].endswith("Sector not known, each counted as one of its own: XOM.")


@pytest.mark.proves("local_application.a_day_says_what_its_owners_limits_did")
def test_the_same_day_is_said_in_chinese() -> None:
    changed = [_changed("traded_a_day", "a", 0.3, 0.2)]
    past = [{"limit": "largest_sector", "name": "Consumer Cyclical", "share": 0.31}]
    day = {"limits": DAY["limits"], "changed": changed, "past": past}
    sector, traded = limit_words(day, NAMES, "zh")
    assert sector["words"] == ("此前已超过上限\uff0c不增持\uff0c也不因此减持\uff1a可选消费 31%。")
    assert (traded["value"], traded["words"]) == (
        "20%",
        "调整\uff1aNVDA 30% → 20%。策略会在下一个交易日重新提出需求。",
    )
