"""A scorecard read today: its word when it was judged, and the one its lead would get now."""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

import numpy as np
import pytest

from alphalattice.capabilities.portfolio_backtesting.metrics import (
    evaluate_net_simple_return_path,
)
from alphalattice.capabilities.validation.chance import bar
from alphalattice.foundation.data_layer.history_file_results import (
    NOT_RUN,
    TOO_SHORT,
    Chance,
    StandingResult,
    TryResult,
)
from alphalattice.interface.local_application.message_catalog import filled
from alphalattice.investment.portfolio_strategy_lab.reporting import strategy_scorecard
from alphalattice.investment.portfolio_strategy_lab.reporting.beside_a_word import Since
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_lead import (
    REPEATS_SAID,
    UNTOLD_SAID,
    UNTOLD_WAY,
    lead,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_scorecard import (
    NOT_ASKED,
    ONE_LIST,
    OPENED_OUTSIDE,
    KeptShut,
    list_words,
    priced_words,
    read_beside,
    read_books,
    read_scorecard,
    read_try,
)

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/reporting/strategy_scorecard.py"

KEPT: dict[str, Any] = {
    "span": {
        "first": "2017-01-03",
        "last": "2025-12-19",
        "prices_through": "2025-12-23",
        "sessions": 2250,
        "todays_members": False,
    },
    "lead": {"yearly": 0.03, "error": 0.015},
    "strategy": {
        "yearly_return": 0.112,
        "deepest_fall": -0.31,
        "traded_a_year": 3.14,
        "costs_a_year": 0.0031,
        "cash": 0.0,
        "names_held": 20.0,
    },
    "held_list": {"yearly_return": 0.082, "deepest_fall": -0.34, "costs_a_year": 0.0004},
    "failed": {"what": "2017-01-03: it returned a number", "change": "answer with shares"},
    "daily": {"sessions": [], "strategy": [], "list": []},
    "days_cut": 3,
}
DAY = 1_766_145_600_000_000  # 2025-12-19 12:00 UTC


LEAD = "By the average of its daily returns its lead is"


def read(
    lead: float | None,
    then: int,
    now: int,
    *,
    exported: bool = False,
    sessions: int = 2250,
    error: float | None = 0.015,
    locale: str = "en",
    since: Since = Since(date(2025, 12, 19), 1),  # noqa: B008 - a value that never changes
    heard: dict[str, dict[str, Any]] | None = None,
    told: int = 1,
    **kept: Any,
) -> dict[str, Any]:
    """A scorecard as it reads, and in `heard` the facts each of its sentences was given."""
    error = None if lead is None or sessions < 22 else error
    chance = Chance(0.4, None, None, NOT_RUN if lead is None else TOO_SHORT)
    if lead is not None and sessions == 2250:
        chance = Chance(0.4, lead > 0, 0.36 if lead > 0 else 0.16, None)

    def say(key: str, **slots: Any) -> str:
        if heard is not None:
            heard[key] = slots
        return filled(f"report.strategy.{key}", slots, locale=locale)

    return read_scorecard(
        KEPT | {"span": KEPT["span"] | {"sessions": sessions}} | kept,
        StandingResult("blake3:a", lead, error, then, now, DAY, chance, told=told),
        KeptShut(date(2026, 12, 21), exported=exported, opened=None),
        since,
        say=say,
    )


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
@pytest.mark.parametrize(
    ("locale", "fallback", "whole_lots", "single_shares", "mixed_lots"),
    [
        (
            "en",
            "sizes orders in single shares",
            "The last simulated fill used whole board lots.",
            "The last simulated fill used single shares.",
            "The last simulated fill used both whole board lots and single shares.",
        ),
        (
            "zh-CN",
            "按单股计算数量",
            "最后一次模拟成交使用了整手\u3002",
            "最后一次模拟成交使用了单股\u3002",
            "最后一次模拟成交同时使用了整手和单股\u3002",
        ),
    ],
)
def test_hong_kong_scorecard_names_the_sizing_used(
    locale: str, fallback: str, whole_lots: str, single_shares: str, mixed_lots: str
) -> None:
    """The scorecard names the last fill's sizing while keeping the same numbers."""
    costs = {
        "paper_capital": 1_000_000,
        "currency": "HKD",
        "charges": 9.5,
        "list_charges": 8.0,
        "cash_left_by_lots": 7.0,
    }
    venue = {"venue": "XHKG", "index": "2800.HK", "annual_sessions": 246.0}
    without = read(0.03, 1, 1, locale=locale, costs=costs | {"sizing": "single_shares"}, **venue)
    with_lots = read(
        0.03, 1, 1, locale=locale, costs=costs | {"sizing": "whole_board_lots"}, **venue
    )
    mixed = read(0.03, 1, 1, locale=locale, costs=costs | {"sizing": "mixed"}, **venue)
    without_words = " ".join(without["in_words"])
    with_words = " ".join(with_lots["in_words"])
    mixed_words = " ".join(mixed["in_words"])
    assert whole_lots in with_words and fallback not in with_words
    assert single_shares in without_words and fallback in without_words
    assert whole_lots not in without_words
    assert mixed_lots in mixed_words
    guide = "Workspace extension reference" if locale == "en" else "工作区扩展参考"
    assert guide in without_words and "https://" not in without_words
    for words in (without_words, with_words, mixed_words):
        assert "1,000,000 HKD" in words and "9.50" in words and "7.00" in words


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
@pytest.mark.parametrize(
    ("line", "chosen", "late", "not_held", "first", "which"),
    [
        pytest.param(
            *("index: SP500", False, (0, None), ["A", "B"], "It was judged on", "the list index: "),
            id="index",
        ),
        pytest.param(
            *("index: SP500", False, (12, "2026-07-30"), []),
            "The members its list had then are known from 2026-07-30 on; on 12 of its days the",
            "On some days HALF had no price or no factor.",
            id="an-index-known-late",
        ),
        pytest.param(
            *("index: SP500", False, (12, None), []),
            "On none of its days are the members its list had then known",
            "its members are those the store has listings of.",
            id="an-index-known-on-none-of-its-days",
        ),
        pytest.param(
            *("names: AAPL, MSFT", True, (0, None), list("ABCDEFG"), "Its names were chosen today"),
            "its names written by hand, 40 to 1,200 names a day, without A, B, C, D, E and 2 more,",
            id="names",
        ),
    ],
)
def test_a_verdict_on_a_named_list_says_first_which_and_whom_today_chose(
    line: str,
    chosen: bool,
    late: tuple[int, str | None],
    not_held: list[str],
    first: str,
    which: str,
) -> None:
    """What flatters both sides stands before every number: names chosen today, or an index's
    first known members on the days before."""
    listed = {
        "line": line,
        "form": line.partition(":")[0],
        "names_a_day": {"fewest": 40, "most": 1200},
        "ranks": "list",
        "chosen_today": chosen,
        "known_from": late[1],
        "stood_in": late[0],
        "roster_held": late != (12, None),
        "not_held": [{"name": name, "sessions": 3} for name in not_held],
        "lacking": [{"name": "HALF", "sessions": 1}],
    }
    flattered = chosen or late[0] > 0

    said = read(0.03, then=1, now=10, judged_on=listed)["in_words"]

    assert said[1].startswith(first) and which in said[1 + flattered]
    assert said[2 + flattered].startswith("From 2017-01-03")
    assert said[4 + flattered].startswith("Now that 10 files")
    card = {"judged_on": listed}
    assert list_words(card) == said[1 : 2 + flattered]  # a model's says the same English
    chinese = list_words(
        card, lambda key, **by: filled(f"report.strategy.{key}", by, locale="zh-CN")
    )
    assert len(chinese) == 1 + flattered and not any(" the " in one for one in chinese)


def claimed(**said: Any) -> dict[str, Any]:
    """What a publisher said, priced again: 20 points between the two figures."""
    steps = [("judged", 0.112, 0.082, 5.0), ("its_days", 0.172, 0.13, 5.0)]
    steps += [("its_costs", 0.182, 0.131, 0.0), ("at_the_close", 0.262, 0.12, 0.0)]
    days = {"first": "2019-01-02", "last": "2024-12-31", "sessions": 1500}
    told = [
        {"step": step, "yearly_return": ours, "list": listed, "basis_points_a_side": cost, **days}
        for step, ours, listed, cost in steps
    ]
    again = {"steps": told, "left_out": [{"step": "todays_list", "why": "not_held"}]}
    return {"source": "a post", "yearly": 0.312, **said} | {
        "priced_again": again | {"not_explained": 0.05}
    }


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
@pytest.mark.parametrize("locale", ["en", "zh-CN"])
def test_a_claimed_figure_is_followed_down_to_the_judged_one(locale: str) -> None:
    """Each part has its points, they add up to what is missing, and none of it moves the word."""
    heard: dict[str, dict[str, Any]] = {}
    said = read(0.03, then=1, now=1, claim=claimed(), locale=locale, heard=heard)

    assert heard["claim"] == {"claimed": "31.2%", "earned": "11.2%", "listed": "8.2%"}
    names = ("not_explained", "its_days", "its_costs_none", "at_the_close")
    parts = [heard[f"claim_{name}"]["points"] for name in names]
    assert [float(re.match(r"[+-][\d.]+", part)[0]) for part in parts] == [5.0, 6.0, 1.0, 8.0]
    assert sum((5.0, 6.0, 1.0, 8.0)) == pytest.approx(31.2 - 11.2)
    assert "claim_left_todays_list" in heard and "claim_its_costs" not in heard
    assert "claim_open_days" not in heard
    assert said["word"] == read(0.03, then=1, now=1)["word"]


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
@pytest.mark.parametrize("locale", ["en", "zh-CN"])
def test_the_days_still_filled_at_the_open_are_said_beside_the_figure_they_are_in(
    locale: str,
) -> None:
    """The first and the last day of a run have no close to be filled at, and what they earned at
    the open is in the figure of the clock's step: how many they are stands beside its points."""
    claim = claimed()
    claim["priced_again"]["steps"][3]["days_at_the_open"] = 2
    said = read(0.03, then=1, now=1, claim=claim, locale=locale)
    (sentence,) = [one for one in said["in_words"] if "+8.0" in one]
    beside = re.split("[;.\uff1b\u3002]", sentence.partition("+8.0")[2])[0]
    assert {"en": "(2 of its days", "zh-CN": "其中 2 个交易日"}[locale] in beside, sentence


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
@pytest.mark.parametrize("locale", ["en", "zh-CN"])
def test_a_claim_over_other_days_is_told_without_a_cause(locale: str) -> None:
    """The days both have and those left out are said; the gap is laid neither to them nor to
    nothing, and a step no price tells says how many holdings lack one."""
    heard: dict[str, dict[str, Any]] = {}
    claim = claimed()
    again = claim["priced_again"]
    again["steps"][1]["step"] = "shared_days"
    del again["steps"][3], again["not_explained"]
    again["not_compared"] = [{"first": "2025-01-02", "last": "2025-12-31"}]
    again["left_out"] = [
        {"step": step, "why": "unpriced", "rows": 1200} for step in ("at_the_close", "todays_list")
    ]
    read(0.03, then=1, now=1, claim=claim, locale=locale, heard=heard)

    days = heard["claim_shared_days"]
    assert days["earned"] == "17.2%" and "2025-12-31" in days["days"]
    assert heard["claim_left_at_the_close"] == {"rows": "1,200"}
    assert "claim_judged_steps" in heard and "claim_left_todays_list_unpriced" in heard
    assert not {"claim_its_days", "claim_not_explained", "claim_steps"} & heard.keys()


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
@pytest.mark.parametrize("locale", ["en", "zh-CN"])
@pytest.mark.parametrize(
    ("index", "said"),
    [
        pytest.param({}, "index_same_days", id="every-day"),
        pytest.param({"sessions": 1498, "left_out": 2}, "index_shared_days", id="some"),
        pytest.param({"sessions": 40, "left_out": 1460}, "index_too_few_days", id="too-few"),
    ],
)
def test_the_index_is_told_with_the_days_it_has(locale: str, index: Any, said: str) -> None:
    """Where some days are left out, all three figures are of the days that are left."""
    figures = {"yearly_return": 0.1, "yearly_volatility": 0.2, "deepest_fall": -0.3}
    if said != "index_too_few_days":
        index = index | figures | {"strategy": figures, "list": figures}
    heard: dict[str, dict[str, Any]] = {}
    read(0.03, then=1, now=1, sp500=index, locale=locale, heard=heard)
    assert [name for name in heard if name.startswith("index_")] == [said]


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
def test_the_tries_a_publisher_tells_raise_the_mark_of_his_file_alone() -> None:
    """The files counted here stay what they were; a lead that passes as the first file does not
    as one of the forty its publisher tried, and says how many it would bear."""
    heard: dict[str, dict[str, Any]] = {}
    alone = read(0.04, then=1, now=3, claim=claimed())
    told = read(0.04, then=1, now=3, claim=claimed(tried=40), heard=heard)
    assert (alone["word"], told["word"]) == ("better", "cannot be told from luck")
    assert alone["files_tried"] == told["files_tried"]
    assert (told["files_tried"]["when_judged"], told["files_tried"]["now"]) == (1, 3)
    borne = alone["tries_borne"]
    assert borne == told["tries_borne"] and 1 <= borne < 40
    within, beyond = (
        read(0.04, then=1, now=1, claim=claimed(tried=n))["word"] for n in (borne, borne + 1)
    )
    assert (within, beyond) == ("better", "cannot be told from luck")
    assert (heard["claim_borne"]["borne"], heard["claim_tried"]["tried"]) == (borne, "40")
    assert (heard["bar_told"]["number"], heard["bar_told"]["told"]) == ("1", "39")


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
@pytest.mark.parametrize("kept", [None, 1, 12, 40], ids=lambda one: f"kept-{one}")
def test_the_most_tries_ever_told_are_the_ones_that_count(kept: int | None) -> None:
    """A file entered as the only one its publisher tried, or as one nobody asked about, and said
    later to be one of forty, is held to forty; told fewer afterwards, it still is."""
    claim = {} if kept is None else {"claim": claimed(tried=kept)}
    first, more = (read(0.04, then=1, now=1, told=told, **claim) for told in (1, 40))
    assert first["word"] == ("better" if kept in {None, 1} else "cannot be told from luck")
    assert more["word"] == more["word_today"] == "cannot be told from luck"
    assert more["lead"]["needed_to_be_better"] == pytest.approx(bar(40, 2250) * 0.015)


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
def test_a_lead_on_todays_members_bears_no_number_of_tries() -> None:
    """What flatters it is the list, so no count of tries is said; nor is one where the file was
    not seen elsewhere."""
    todays = KEPT["span"] | {"todays_members": True}
    flattered = read(0.04, then=1, now=1, claim=claimed(), span=todays)
    assert flattered["word"] == "cannot be told on this list" and "tries_borne" not in flattered
    assert "tries_borne" not in read(0.04, then=1, now=1)


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
@pytest.mark.parametrize(
    ("public", "said"),
    [
        pytest.param(date(2026, 3, 2), "since_all_shut", id="this-year"),
        pytest.param(date(2025, 10, 1), "since_short", id="a-few-judged"),
    ],
)
def test_the_days_since_a_strategy_was_public_are_told_after_its_costs(
    public: date, said: str
) -> None:
    """Most posts are younger than the year kept shut, and the answer says that none of their days
    has spoken yet; a post that showed no figure is asked for none."""
    days = [str(day) for day in np.arange("2023-01-02", "2025-12-20", dtype="datetime64[D]")]
    ours, listed = np.random.default_rng(3).normal(0.0004, 0.01, (2, len(days)))
    daily = {"sessions": days, "strategy": [*ours], "list": [*listed]}
    daily["traded_more"] = [0.01] * len(days)
    claim = claimed() | {"yearly": None}
    heard: dict[str, dict[str, Any]] = {}
    read(
        *(0.04, 1, 1),
        **{"daily": daily, "costs": {"basis_points_a_side": 5.0}, "claim": claim},
        since=Since(public, 200, public=True),
        heard=heard,
    )
    assert heard["since_public"] == {"written": str(public), "sessions": "200"}
    assert {"cost_levels", said} <= heard.keys() and not {"since", "claim"} & heard.keys()


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
@pytest.mark.parametrize(
    ("changes", "error", "few"),
    [
        pytest.param(74, 0.021, False, id="many"),
        pytest.param(14, 0.021, True, id="some"),
        pytest.param(1, None, True, id="one-in-a-short-span"),
    ],
)
def test_a_file_that_times_a_fund_is_told_beside_its_own_average(
    changes: int, error: float | None, few: bool
) -> None:
    """A book that was only less invested did not choose its days, and says how often it chose."""
    beside = {"yearly_return": 0.07, "invested": 0.62, "changes": changes}
    beside["lead"] = {"yearly": 0.013, "error": error}
    heard: dict[str, dict[str, Any]] = {}
    read(0.03, then=1, now=1, beside_its_average=beside, heard=heard)
    told = heard["average" if error else "average_short"]
    assert (told["invested"], told["lead"]) == ("62%", "1.3 points")
    assert heard["average_changes"]["changes"] == str(changes)
    assert ("average_few" in heard) is few


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
@pytest.mark.parametrize(
    ("companies", "most", "first", "chinese"),
    [
        pytest.param([], 1, "It names funds alone", "均为基金", id="a-fund"),
        pytest.param(["NVDA"], 1, "It names one company", "只有一家公司", id="a-company"),
        pytest.param(["NVDA"], 2, "Its names were chosen today", "当前信息", id="and-a-fund"),
        pytest.param(None, 1, "Its names were chosen today", "当前信息", id="judged-before"),
    ],
)
def test_names_by_hand_are_said_by_what_was_known_of_them(
    companies: list[str] | None, most: int, first: str, chinese: str
) -> None:
    """A fund kept the companies that left it; one company was known to have lasted; any other
    list lacks those that did not, and so is a scorecard from before the kinds were told."""
    listed = {"form": "names", "names_a_day": {"fewest": 1, "most": most}, "not_held": []}
    listed |= {"lacking": [], "roster_held": True, "chosen_today": True}
    card = {"judged_on": listed if companies is None else listed | {"companies": companies}}

    assert list_words(card)[0].startswith(first)
    said = list_words(card, lambda key, **by: filled(f"report.strategy.{key}", by, locale="zh-CN"))
    assert chinese in said[0]


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
def test_a_lead_of_two_errors_is_better_as_the_first_file_and_not_once_ten_were_tried() -> None:
    """Two errors pass the first file's 1.66 and not the tenth's 2.61; both words are shown."""
    said = read(0.03, then=1, now=10)

    assert (said["word"], said["word_today"]) == ("better", "cannot be told from luck")
    assert said["only"] == ONE_LIST
    assert said["in_words"][1:] == [
        "From 2017-01-03 to 2025-12-19 it earned 11.2% a year after costs, and holding its list"
        " 8.2%.",
        f"{LEAD} 3.0 points a year: as the first file tried here it needed 2.5 points, so it"
        " is better than its list by more than luck gives, on one list only.",
        "Now that 10 files were tried, the same lead reads: cannot be told from luck.",
        NOT_ASKED,
        "Before it ran it was given a 40% chance to end ahead of its list, and it did.",
        "At its deepest it fell 31%, its list 34%. It traded 3.1 times its size a year, which cost"
        " 0.3 points.",
        "The file has stood here as it is since 2025-12-19 at the latest;"
        " 1 later exchange session has"
        " closed, which nobody could have fitted it to. How it did on them is said once it is"
        " judged on 504.",
        "The prices after 2025-12-23 were not used.",
    ]
    assert said["lead"]["needed_to_be_better"] == pytest.approx(1.6593 * 0.015, rel=1e-3)
    assert said["lead"]["needed_today"] == pytest.approx(2.6146 * 0.015, rel=1e-3)
    assert said["files_tried"] == {"when_judged": 1, "now": 10, "counted_since": "2025-12-19"}
    assert (said["days_cut"], "daily" in said, "opened_outside" in said) == (3, False, False)
    assert said["kept_shut"]["after"] == "2025-12-23"


LESS = {"strategy": KEPT["strategy"] | {"yearly_return": 0.08}}
"""A book that held less money in the end than its list."""
TODAYS = {"span": KEPT["span"] | {"todays_members": True}}


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
@pytest.mark.parametrize(
    ("lead", "tried", "kept", "verdict", "facts"),
    [
        pytest.param(0.03, 1, {}, "better", {}, id="better"),
        pytest.param(0.03, 12, {}, "luck", {"times": 4}, id="ahead-as-luck-is"),
        pytest.param(0.01, 12, {}, "luck_often", {}, id="ahead-less-than-luck-mostly-is"),
        pytest.param(0.0219, 12, {}, "luck_often", {}, id="ahead-as-luck-is-three-times-in-five"),
        pytest.param(-0.01, 1, LESS, "no_better", {}, id="behind"),
        pytest.param(-0.03, 1, LESS, "worse", {}, id="worse"),
        pytest.param(0.01, 1, LESS, "earned_less_within_luck", {}, id="ahead-by-luck-and-poorer"),
        pytest.param(-0.01, 1, {}, "earned_more_within_luck", {}, id="behind-by-luck-and-richer"),
        pytest.param(0.06, 1, LESS, "earned_less", {}, id="ahead-by-the-day-and-poorer"),
        pytest.param(-0.03, 1, {}, "earned_more", {}, id="behind-by-the-day-and-richer"),
        pytest.param(0.06, 1, TODAYS, "untold", {}, id="todays-list"),
    ],
)
def test_the_first_sentence_is_the_verdict(
    lead: float, tried: int, kept: dict[str, Any], verdict: str, facts: dict[str, int]
) -> None:
    """Before any figure: the word its lead reads today, how often luck does as well, and the
    money first where it says otherwise than the average day."""
    heard: dict[str, dict[str, Any]] = {}

    said = read(lead, then=1, now=tried, heard=heard, **kept)

    asked = {"sessions": "2,250"} | facts
    assert heard[f"verdict_{verdict}"] == asked
    assert said["in_words"][0] == filled(f"report.strategy.verdict_{verdict}", asked, locale="en")
    earned = kept.get("strategy", KEPT["strategy"])["yearly_return"]
    assert ("part_ways" in heard) is ((earned > KEPT["held_list"]["yearly_return"]) != (lead > 0))


def days_of(lead: Callable[[int, float], float], beta: float = 1.0) -> dict[str, Any]:
    """Nine years of a list that rises, and of a file so many times as rough that `lead`s it by
    some points on a day, by the year and a number drawn for the day."""
    rng, first = np.random.default_rng(7), date(2017, 1, 2)
    days = [first + timedelta(days=n) for n in range(0, 9 * 364) if n % 7 < 5][:2250]
    listed = rng.normal(0.0005, 0.008, len(days))
    ours = [
        beta * one + lead(day.year, drawn)
        for one, day, drawn in zip(listed, days, rng.normal(0, 0.002, len(days)), strict=True)
    ]
    sessions = [day.isoformat() for day in days]
    return {"daily": {"sessions": sessions, "strategy": ours, "list": listed.tolist()}}


GONE = {"yearly_return_if_those_paid_nothing": 0.05, "left": [{"listing_id": "A"}]}
STAYED = {"yearly_return_if_those_paid_nothing": 0.082, "left": []}
MINE = {"content": "blake3:t", "known": 0, "begins": "2017-01-03", "without": {}}


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
@pytest.mark.parametrize(
    ("kept", "said"),
    [
        pytest.param(days_of(lambda _year, drawn: 0.0002 + drawn), {}, id="nothing-weighs"),
        pytest.param(
            {"strategy": KEPT["strategy"] | GONE, "held_list": KEPT["held_list"] | STAYED},
            {"left_unpaid": {"count": 1, "earned": "5.0%", "listed": "8.2%"}},
            id="a-name-left-at-its-last-price",
        ),
        pytest.param(
            days_of(lambda _year, drawn: drawn / 10, beta=1.7),
            {"better_by_market": {"beta": "1.7"}},
            id="the-markets-own-rise",
        ),
        pytest.param(
            days_of(lambda year, drawn: drawn + (0.0006 if year < 2022 else -0.0001)),
            {"better_until": {"year": 2022}},
            id="a-lead-that-ended",
        ),
        pytest.param({"days_cut": 0}, {}, id="the-limit-never-met"),
        pytest.param({"days_cut": 2000}, {"limit_traded": {"days": "2,000"}}, id="the-limit"),
        pytest.param(
            {"tables": {"Mine": MINE | {"of_a_file": True}, "Ours": MINE}},
            {"table_told": {"tables": "Mine"}},
            id="a-persons-scores",
        ),
    ],
)
def test_what_weighs_on_a_better_verdict_stands_beside_it(
    kept: dict[str, Any], said: dict[str, dict[str, Any]]
) -> None:
    """Each by its own facts, and none of them where it does not weigh."""
    heard: dict[str, dict[str, Any]] = {}

    card = read(0.03, then=1, now=1, heard=heard, **kept)

    keys = {"left_unpaid", "better_by_market", "better_until", "limit_traded", "table_told"}
    assert card["word"] == "better" and heard.keys() & keys == said.keys()
    assert all(facts.items() <= heard[key].items() for key, facts in said.items())


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
@pytest.mark.parametrize(("lead", "doubted"), [(0.03, False), (0.2, True)], ids=["fair", "steady"])
def test_a_lead_too_steady_over_a_persons_scores_says_what_mostly_makes_one(
    lead: float, doubted: bool
) -> None:
    heard: dict[str, dict[str, Any]] = {}

    read(lead, then=1, now=1, heard=heard, tables={"Mine": MINE | {"of_a_file": True}})

    assert ("table_ahead" in heard) is doubted


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
def test_the_index_stands_after_the_span_it_was_read_over() -> None:
    """The lead is over the file's own list, and a person asks after the market."""
    index = {"yearly_return": 0.136, "yearly_volatility": 0.18, "deepest_fall": -0.24}
    alone, said = read(0.03, then=1, now=10), read(0.03, then=1, now=10, sp500=index)
    verdict, opening, *rest = alone["in_words"]
    assert said["sp500"] == index and "sp500" not in alone
    assert said["in_words"] == [
        verdict,
        opening,
        "Over the same days an S&P 500 fund (SPY), dividends included, earned 13.6% a year and at"
        " its deepest fell 24%.",
        *rest,
    ]


def before(yearly: float, *better: bool, error: float = 0.004) -> dict[str, Any]:
    """What a scorecard keeps of a file set against twelve, with as many named as `better` says."""
    names = ("Winners", "Calm", "Cheap")
    shown = [
        {"trial": name.lower(), "name": name, "yearly": part, "better": held}
        for name, part, held in zip(names, (0.03, 0.02, 0.01), better, strict=False)
    ]
    kept = {"yearly": yearly, "error": error, "judged": 12, "against": 12, "shown_by": shown}
    return {"before_it": kept}


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
def test_a_lead_shown_by_earlier_files_says_whose_it_was() -> None:
    """Its word, how much of its lead is its own and how much it needed, the files that had shown
    most of it, what can tell, and that it is no better than the one that was better. A line of a
    research has the same word."""
    kept = before(0.004, True, False, False)

    said = read(0.06, then=13, now=20, **kept)
    line = read_try(KEPT | kept, TryResult("blake3:a", 0.06, 0.015), files_then=13, files_now=20)

    words = "cannot be told from the files before it"
    assert (said["word"], said["word_today"], line["word"], line["word_today"]) == (words,) * 4
    assert "only" not in said
    assert said["in_words"][2:6] == [
        f"{LEAD} 6.0 points a year: as file number 13 tried here it needed 4.1 points, and it"
        " has that, but it cannot be told from the files judged before it.",
        "Set against the 12 files judged before it on this list, 0.4 points of that lead are its"
        " own, give or take 0.4 points, where it needed 4.1 points; most of the rest was shown by"
        " Winners (3.0 points), Calm (2.0 points) and Cheap (1.0 points).",
        REPEATS_SAID,
        "Winners was better when judged: this one is no better than it.",
    ]


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
@pytest.mark.parametrize(
    ("lead", "kept", "word", "beside"),
    [
        pytest.param(
            0.06,
            before(0.055, False),
            "better",
            [
                "Set against the 12 files judged before it on this list, 5.5 points of that lead"
                " are its own, give or take 0.4 points, where it needed 4.1 points."
            ],
            id="its-own",
        ),
        pytest.param(0.06, {}, "better", [NOT_ASKED], id="kept-before-it-was-asked"),
        pytest.param(
            0.06,
            {"before_it": dict(yearly=0.06, error=0.015, judged=0, against=0, shown_by=[])},
            "better",
            [],
            id="the-first",
        ),
        pytest.param(0.01, before(0.0), "cannot be told from luck", [], id="luck-anyway"),
        pytest.param(-0.06, before(0.0), "worse", [], id="worse-anyway"),
    ],
)
def test_what_a_file_adds_is_said_where_its_lead_passes(
    lead: float, kept: dict[str, Any], word: str, beside: list[str]
) -> None:
    """Of a lead that passes no bar there is nothing to divide, and of the first file neither."""
    said = read(lead, then=13, now=13, **kept)

    assert said["word"] == word
    assert [one for one in said["in_words"] if "Set against" in one or one == NOT_ASKED] == beside
    assert REPEATS_SAID not in said["in_words"]


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
@pytest.mark.parametrize(
    ("named", "left_out", "beside"),
    [
        ((), 0, ""),
        (("Winners",), 1, "One earlier file, Winners, was judged on too few of the same sessions"),
        (
            ("Winners", "Calm", "Cheap"),
            5,
            "5 earlier files were judged on too few of the same sessions to be compared: Winners,"
            " Calm, Cheap and 2 more.",
        ),
        ((), 3, "3 earlier files were judged on too few of the same sessions to be compared."),
    ],
    ids=["none", "one", "some-of-them-named", "kept-without-names"],
)
def test_better_is_said_only_of_what_was_compared(
    named: tuple[str, ...], left_out: int, beside: str
) -> None:
    """How many of its days what it adds stands on, held to the bar of so many; one judged on too
    few of those days is named, as this file may be the same idea. Better is said of the list and
    of the files set against it: of none tried on another list, nor of a script's versions."""
    kept = before(0.055, False)["before_it"]
    kept |= {"judged": 12 + left_out, "left_out": left_out}
    kept |= {"left_out_files": [{"trial": one, "name": one} for one in named]} if named else {}
    shared = {"before_it": kept | {"days": 1500}}

    said = read(0.06, then=13, now=13, **shared)

    sessions = KEPT["span"]["sessions"]
    (at,) = (at for at, one in enumerate(said["in_words"]) if "Set against" in one)
    days = f"That is worked out on the 1,500 of its {sessions:,} sessions that they share."
    of = "Better is said of its list and of the 12 files it was set against, and of no other."
    first, *over = said["in_words"][at + 1 : at + 4]
    assert first == days and over[0].startswith(of if left_out else "Before it ran")
    apart = "not said to be better than"
    assert (beside in over[1], apart in over[1]) == (True, bool(left_out))
    assert (f"12 of the {12 + left_out} files" in said["in_words"][at]) is bool(left_out)
    needed = f"{bar(13, 1500) * 0.015 * 100:.1f} points"
    assert f"where it needed {needed}" in said["in_words"][at]

    none = kept | {"judged": left_out, "against": 0, "shown_by": [], "days": sessions}
    alone = read(0.06, then=13, now=13, before_it=none)
    (lead,) = (at for at, one in enumerate(alone["in_words"]) if LEAD in one)
    after = alone["in_words"][lead + 1 : lead + 3]
    of = "Better is said of its list alone, and of no earlier file."
    assert alone["word"] == "better"
    assert (after[0], apart in after[1]) == (of, bool(left_out))
    first_one = none | {"judged": 0}
    assert of not in read(0.06, then=1, now=1, before_it=first_one)["in_words"]
    assert of in read(0.06, then=1, now=13, before_it=first_one)["in_words"], "tried since"
    elsewhere = read(0.06, then=20, now=20, before_it=kept | {"days": sessions})["in_words"]
    assert any(one.startswith("Better is said of its list and of the 12") for one in elsewhere)
    assert not any("Set against" in one for one in alone["in_words"])
    repeats = " ".join(read(0.06, then=13, now=13, before_it=kept | {"yearly": 0.0})["in_words"])
    assert "Better is said" not in repeats and beside in repeats


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
@pytest.mark.parametrize(
    ("kept", "then", "over"),
    [
        pytest.param(before(0.055), 13, {"files": 12, "of": 12}, id="every-file"),
        pytest.param(before(0.055), 41, {"files": 12, "of": 40}, id="some-on-other-lists"),
        pytest.param({}, 13, None, id="judged-before-files-were-compared"),
    ],
)
def test_a_line_of_a_research_says_how_many_files_its_word_stands_over(
    kept: dict[str, Any], then: int, over: dict[str, int] | None
) -> None:
    """The files it was set against, of all that were tried before it: so its word is never read
    without them."""
    result = TryResult("blake3:a", 0.06, 0.015)

    assert read_try(KEPT | kept, result, files_then=then, files_now=60).get("set_against") == over


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
def test_a_lead_past_the_mark_of_one_version_is_no_pass_in_words() -> None:
    """What a publisher's file would bear is a sum, and its mark is of versions fixed beforehand."""
    said = read(0.026, then=1, now=1, claim=claimed())

    assert said["tries_borne"] == 1
    [borne] = [one for one in said["in_words"] if "publisher tried" in one]
    assert "fixed before" in borne and " passes " not in borne


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
def test_a_scorecard_that_names_no_members_is_never_better() -> None:
    """Every scorecard kept before 0.3.1 is so: its lead, its error and its bar are those it had,
    and its word is that it cannot be told, with the reason and where it can."""
    span = {name: value for name, value in KEPT["span"].items() if name != "todays_members"}
    known, kept = read(0.06, then=1, now=10), read(0.06, then=1, now=10, span=span)
    line = read_try(
        KEPT | {"span": span}, TryResult("blake3:a", 0.06, 0.015), files_then=1, files_now=10
    )

    assert (known["word"], kept["word"]) == ("better", "cannot be told on this list")
    assert (line["word"], line["word_today"]) == (kept["word"],) * 2
    assert (line["todays_members"], line["t"]) == (True, pytest.approx(4.0))
    assert (kept["lead"], kept["chance"]) == (known["lead"], known["chance"])
    assert "only" in known and "only" not in kept
    assert kept["in_words"][2] == (
        f"{LEAD} 6.0 points a year: as the first file tried here it needed 2.5 points, and it"
        f" has that. {UNTOLD_SAID} {UNTOLD_WAY}"
    )


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
def test_a_file_that_did_not_run_has_a_word_and_no_number() -> None:
    """It still counts among the files tried, and a span exported for research is named."""
    said = read(None, then=2, now=2, exported=True)

    assert said["word"] == "did not run"
    assert said["in_words"] == [
        "It did not run: 2017-01-03: it returned a number. answer with shares."
    ]
    assert not {"lead", "word_today", "only"} & said.keys()
    assert said["opened_outside"] == OPENED_OUTSIDE


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
@pytest.mark.parametrize(("sessions", "missing"), [(252, 252), (21, 483)], ids=["year", "month"])
def test_a_span_too_short_to_tell_keeps_its_measures_and_shows_no_error(
    sessions: int, missing: int
) -> None:
    """A lead of sixty errors over one year is a lead and nothing more, and so is one over a
    month, which has no error at all."""
    said = read(0.9, then=1, now=1, sessions=sessions)

    assert (said["word"], said["lead"]) == ("the span is too short to tell", {"yearly": 0.9})
    assert said["sessions_missing"] == missing
    assert (said["days_cut"], "only" in said) == (3, False)
    assert said["in_words"][2] == (
        f"{LEAD} 90.0 points a year: the span is {missing} sessions too short to tell what"
        " that means."
    )


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
@pytest.mark.parametrize(
    ("lead", "meant"),
    [
        pytest.param(-0.03, "-3.0 points a year: it fell behind by more than luck gives", id="w"),
        pytest.param(
            0.01,
            "1.0 points a year: as file number 12 tried here it needed 4.0 points, so it cannot"
            " be told from luck",
            id="luck",
        ),
    ],
)
def test_a_lead_is_said_with_what_it_needed(lead: float, meant: str) -> None:
    """The twelfth file needs more than the first, and its place is named."""
    assert read(lead, then=12, now=12)["in_words"][2] == f"{LEAD} {meant}."


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
@pytest.mark.parametrize("lead", [-0.03, 0.01], ids=["behind", "ahead"])
def test_chinese_names_an_excess_return_with_its_sign(lead: float) -> None:
    """No sentence says that a file is ahead by a negative number."""
    said = read(lead, then=12, now=12, locale="zh-CN")["in_words"][2]

    assert said.startswith(f"按日均收益折算\uff0c策略的年化超额收益为 {100 * lead:.1f} 个百分点。")


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
@pytest.mark.parametrize(
    ("lead", "sessions", "word", "chance"),
    [
        pytest.param(0.06, 2250, "better", {"came_true": True, "score": 0.36}, id="better"),
        pytest.param(
            0.01, 2250, "cannot be told from luck", {"came_true": True, "score": 0.36}, id="luck"
        ),
        pytest.param(-0.06, 2250, "worse", {"came_true": False, "score": 0.16}, id="worse"),
        pytest.param(
            0.9, 252, "the span is too short to tell", {"not_scored": TOO_SHORT}, id="too-short"
        ),
        pytest.param(None, 2250, "did not run", {"not_scored": NOT_RUN}, id="did-not-run"),
    ],
)
def test_the_chance_it_was_given_stands_beside_each_word(
    lead: float | None, sessions: int, word: str, chance: dict[str, Any]
) -> None:
    """A lead that cannot be told from luck is still a lead, so its chance came true; the words
    say what came only where it has a score."""
    said = read(lead, then=1, now=1, sessions=sessions)

    assert (said["word"], said["chance"]) == (word, {"given": 0.4} | chance)
    spoken = [line for line in said["in_words"] if "40% chance" in line]
    assert [line.endswith("it did.") for line in spoken] == (
        [chance["came_true"]] if "score" in chance else []
    )


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
def test_a_scorecard_says_how_often_its_file_learned_and_what_failed() -> None:
    """A fit that failed is told with its cause and the day of the one that stayed in use."""
    fits = [
        {"due": "2017-01-03", "left_out": 3, "failed": None},
        {"due": "2017-04-03", "left_out": 0, "failed": {"code": "c", "what": "w", "change": "d"}},
        {"due": "2017-07-03", "left_out": 4, "failed": None},
    ]
    pace = {"every": "quarter", "sessions": 1260, "ahead": 21}
    said = read(0.03, then=1, now=1, learned=pace | {"fits": fits, "in_use": "blake3:b"})

    assert said["learned"] == pace | {
        "times": 2,
        "last": "2017-07-03",
        "returns_not_known": 7,
        "failed": [
            {"due": "2017-04-03", "kept": "2017-01-03", "days_old": 90}
            | {"code": "c", "what": "w", "change": "d"}
        ],
    }
    assert said["in_words"][-3] == (
        "It learned 2 times, the last on 2017-07-03; 1 more failed, and what it had learned before"
        " stayed in use."
    )
    assert "learned" not in read(0.03, then=1, now=1)
    report = {
        "tried": 12,
        "chosen": {"alpha": 0.1},
        "score": -0.9,
        "first": {"alpha": 0.01},
        "first_score": -1.0,
        "nearby": [],
    }
    fits[0]["tuning"] = report
    fits[2]["tuning"] = report
    fits[2]["tuned_on"] = fits[0]["due"]
    fits.append(
        {
            "due": "2017-10-02",
            "left_out": 0,
            "failed": None,
            "tuning": report | {"chosen": {"alpha": 0.2}},
        }
    )
    tuned = read(0.03, then=1, now=1, learned=pace | {"fits": fits})
    assert tuned["word"] == said["word"]
    assert [row["same_as_previous"] for row in tuned["learned"]["tuning"]] == [
        None,
        True,
        False,
    ]
    assert any("judge uses later days and counts one try" in line for line in tuned["in_words"])
    assert len([line for line in tuned["in_words"] if "fold scores" in line]) == 2
    assert any(
        'On 2017-07-03 it reused {"alpha": 0.1}, chosen on 2017-01-03.' in line
        for line in tuned["in_words"]
    )


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
def test_a_scorecard_says_which_kind_of_evidence_it_is() -> None:
    """Its days and its fits, as they stood at the time or from history fetched later. One kept
    before scorecards counted them says nothing of it."""
    days = {"as_they_stood": 41, "from_history": 2209}
    fits = {"as_they_stood": 1, "from_history": 11}
    said = read(0.03, then=1, now=1, days_read=days)
    learned = read(0.03, then=1, now=1, days_read=days, fits_read=fits)

    words = (
        "Of its 2,250 days, 41 were read as they stood at the time and 2,209 from history fetched"
        " later"
    )
    assert (said["days_read"], said["in_words"][-3]) == (days, f"{words}.")
    assert learned["in_words"][-3] == f"{words}; of its 12 fits, 1 and 11."
    before = read(0.03, then=1, now=1)
    assert "days_read" not in before and not any("Of its" in line for line in before["in_words"])


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
@pytest.mark.parametrize(
    ("lead", "error", "sessions"),
    [
        (0.03, 0.015, 2250),
        (0.0, 0.0, 2250),
        (0.03, 0.015, 252),
        (0.03, 0.015, 126),
        (None, None, 2250),
    ],
    ids=["told", "the-list-itself", "too-short", "half-a-year", "did-not-run"],
)
def test_a_try_reads_in_a_research_as_its_scorecard_did_when_it_was_judged(
    lead: float | None, error: float | None, sessions: int
) -> None:
    """What was tried since moves only the mark it would have to pass today. A span too short to
    tell has no mark, half a year gives its own lead, and no error leaves no lead to count in."""
    kept = KEPT | {"span": KEPT["span"] | {"sessions": sessions}}

    line = read_try(kept, TryResult("blake3:a", lead, error), files_then=2, files_now=40)

    card = read(lead, then=2, now=40, sessions=sessions, error=error)
    today = card.get("lead", {}).pop("needed_today", None)
    assert line["word"] == card["word"]
    span = {"from": "2017-01-03", "to": "2025-12-19", "todays_members": False}
    if lead is None:
        said = span | {"word": "did not run", "word_today": "did not run"}
        assert line == said | {"failed": KEPT["failed"]}
    else:
        led = {"over_the_span": 0.015} if sessions == 126 else card["lead"]
        assert (line["lead"], line["deepest_fall"]) == (led, -0.31)
        assert {name: line[name] for name in span} == span
        assert line.get("t") == (pytest.approx(2.0) if error and today is not None else None)
        marks = (line.get("mark"), line.get("mark_today"))
        assert marks == ((None, None) if today is None else (bar(2, sessions), bar(40, sessions)))


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
@pytest.mark.parametrize(
    ("without", "said"),
    [
        ([], "have a price."),
        (
            [{"ticker": "SGEN", "company": name, "sessions": 4} for name in ("Seagen", "Seattle")],
            "days are missing of SGEN.",
        ),
    ],
    ids=["all-priced", "one-missing"],
)
def test_a_list_read_on_its_own_members_names_whose_prices_are_missing(
    without: list[dict[str, Any]], said: str
) -> None:
    kept = {"priced": {"share": 0.974, "years": {"2021": 0.974}, "without": without}}
    [words] = priced_words(kept)
    assert "97.4% of their days" in words and words.endswith(said)
    assert priced_words({}) == []


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
def test_a_table_that_begins_the_span_is_said_first_and_its_missing_names_by_name() -> None:
    read_of = {"content": "blake3:t", "known": 0, "begins": "2017-01-03"}
    lacks = {"without": {"SGEN": 90, "ATVI": 4}, "days_without_a_row": 94}
    whole = {"without": {}, "days_without_a_row": 0, "share_without_a_row": 0.0}
    span = KEPT["span"] | {"sessions": 2250, "begins_with": "Ranks"}
    tables = {
        "Ranks": read_of | lacks | {"share_without_a_row": 0.013},
        "Sizes": read_of | whole,
    }

    said = read(0.03, then=1, now=1, span=span, tables=tables)["in_words"]

    assert said[1] == (
        "From 2017-01-03, the first day the rows of the table Ranks allow, to 2025-12-19 it earned"
        " 11.2% a year after costs, and holding its list over the same days 8.2%."
    )
    assert [one for one in said if one.startswith("The table")] == [
        "The table Ranks had no row for SGEN and ATVI on 94 of the 2,250 days, 1.3% of the days of"
        " its list's members; a name without one was not held anew.",
        "The table Sizes had a row for every name on every day.",
    ]


@pytest.mark.proves("portfolio_strategy_lab.an_opened_try_shows_its_book_beside_its_list")
def test_an_opened_try_shows_what_both_books_came_to_by_each_day() -> None:
    """The returns of the days are put together, not added; over less than a year no figure of a
    year is shown."""
    kept = KEPT | {
        "strategy": KEPT["strategy"]
        | {"yearly_volatility": 0.2, "names_held": 35.0}
        | {"largest_name": 0.04, "cash": 0.01},
        "daily": {
            "sessions": ["2025-01-02", "2025-01-03"],
            "strategy": [0.10, -0.10],
            "list": [0.0, 0.02],
        },
        "years": [{"year": 2025, "sessions": 2, "strategy": -0.01, "list": 0.02}],
        "costs": {"basis_points_a_side": 5},
        "last_book": {
            "session": "2025-01-03",
            "symbols": {"a": "AAA", "b": "BBB", "c": "CCC"},
            "parts": [
                {"names": {"b": 0.25, "a": 0.125}, "cash": 0.125},
                {"names": {"b": 0.125, "c": 0.25}, "cash": 0.125},
            ],
        },
    }
    kept |= {"held_list": kept["strategy"]}
    brief = kept | {"span": KEPT["span"] | {"sessions": 251}}

    opened, short = read_books(kept), read_books(brief)

    assert opened["days"] == ["2025-01-02", "2025-01-03"]
    assert opened["came_to"]["strategy"] == pytest.approx([0.1, -0.01])
    assert opened["came_to"]["list"] == pytest.approx([0.0, 0.02])
    assert (opened["years"], opened["basis_points_a_side"]) == (kept["years"], 5)
    for book, sharpe in (("strategy", 0.0), ("list", 11.225)):
        assert opened[book].pop("sharpe") == pytest.approx(sharpe, abs=1e-3)
        assert opened[book] == kept["strategy"]
    assert set(short["list"]) == {"deepest_fall", "names_held", "largest_name", "cash"}
    assert opened["ahead"] == -0.03  # the two as they are printed, one from the other
    assert opened["last_book"] == {
        "session": "2025-01-03",
        "cash": 0.25,
        "names": [
            {"listing_id": "b", "ticker": "BBB", "weight": 0.375},
            {"listing_id": "c", "ticker": "CCC", "weight": 0.25},
            {"listing_id": "a", "ticker": "AAA", "weight": 0.125},
        ],
    }


@pytest.mark.proves("portfolio_strategy_lab.an_opened_try_shows_its_book_beside_its_list")
def test_an_opened_try_puts_each_calendar_month_together_from_its_own_days() -> None:
    daily = {
        "sessions": ["2025-01-30", "2025-01-31", "2025-02-03"],
        "strategy": [0.10, -0.10, 0.05],
        "list": [0.0, 0.02, -0.01],
    }

    months = strategy_scorecard._months(daily)

    assert [one["month"] for one in months] == ["2025-01", "2025-02"]
    assert [one["strategy"] for one in months] == pytest.approx([-0.01, 0.05])
    assert [one["list"] for one in months] == pytest.approx([0.02, -0.01])


def judged(first: int, days: int, seed: int) -> dict[str, Any]:
    """A judged file whose span begins `first` sessions into 2020, its figures those of its days."""
    drawn = np.random.default_rng(seed).normal(0.0005, 0.01, (2, 800))[:, first : first + days]
    sessions = np.busday_offset("2020-01-01", np.arange(first, first + days), roll="forward")
    book = evaluate_net_simple_return_path(net_simple_returns=drawn[0])
    held = {"traded_a_year": 3.0, "costs_a_year": 0.003, "names_held": 35.0}
    figures = {
        "yearly_return": book.annualized_return,
        "yearly_volatility": book.annualized_volatility,
        "deepest_fall": -book.maximum_drawdown,
    }
    return KEPT | {
        "span": KEPT["span"] | {"sessions": days},
        "strategy": figures | held | {"largest_name": 0.04, "cash": 0.01},
        "lead": lead(drawn[0], drawn[1])._asdict(),
        "daily": {
            "sessions": [str(day) for day in sessions],
            "strategy": drawn[0].tolist(),
            "list": drawn[1].tolist(),
        },
    }


@pytest.mark.proves("portfolio_strategy_lab.tries_compared_stand_on_the_days_they_share")
def test_tries_of_one_span_compare_by_the_figures_each_was_judged_with() -> None:
    """Measured again on the days they share, which are all of them, each keeps its own scorecard's
    figures, with what only a whole span says."""
    kept = [judged(0, 600, seed) for seed in (1, 2)]

    beside = read_beside(kept)

    assert (beside["same_span"], len(beside["days"])) == (True, 600)
    for one, scorecard in zip(beside["tries"], kept, strict=True):
        assert {name: one[name] for name in scorecard["strategy"]} == pytest.approx(
            scorecard["strategy"]
        )
        assert one["lead"] == pytest.approx(scorecard["lead"]["yearly"])
        assert one["t"] == pytest.approx(one["lead"] / scorecard["lead"]["error"])
        assert len(one["came_to"]) == 600


@pytest.mark.proves("portfolio_strategy_lab.tries_compared_stand_on_the_days_they_share")
def test_a_saved_strategy_compared_has_its_yearly_excess_and_no_t_value() -> None:
    """It brings its days alone, since no judge scored it; each year says how many days it is of."""
    kept = [judged(0, 600, seed) for seed in (1, 2)]

    beside = read_beside([{"daily": one["daily"]} for one in kept])

    index = evaluate_net_simple_return_path(net_simple_returns=np.asarray(kept[0]["daily"]["list"]))
    one, yearly = beside["tries"][0], kept[0]["strategy"]["yearly_return"]
    assert (one["yearly_return"], one["lead"]) == pytest.approx(
        (yearly, yearly - index.annualized_return)
    )
    assert not {"t", "traded_a_year"} & set(one)
    years = {day[:4]: 0 for day in beside["days"]}
    for day in beside["days"]:
        years[day[:4]] += 1
    assert {str(year["year"]): year["sessions"] for year in one["years"]} == years


@pytest.mark.proves("portfolio_strategy_lab.tries_compared_stand_on_the_days_they_share")
@pytest.mark.parametrize(
    ("days", "yearly", "told"), [(550, True, True), (300, True, False), (100, False, False)]
)
def test_tries_of_two_spans_compare_on_the_days_both_hold(
    days: int, yearly: bool, told: bool
) -> None:
    """Each is measured on the shared days alone, as a file judged on just those days would be.
    Their trading and costs, known of a whole span only, are left out; under two years there is no
    t value, and under one no yearly figure at all."""
    early, late = judged(0, 50 + days, 1), judged(50, days + 40, 2)
    alone = judged(50, days, 1)

    beside = read_beside([early, late])

    one = beside["tries"][0]
    assert beside["same_span"] is False
    assert beside["days"] == alone["daily"]["sessions"]
    assert (one["from"], one["to"]) == tuple(early["daily"]["sessions"][at] for at in (0, -1))
    assert one["deepest_fall"] == pytest.approx(alone["strategy"]["deepest_fall"])
    assert ("yearly_return" in one, "t" in one, "traded_a_year" in one) == (yearly, told, False)
    if yearly:
        assert one["lead"] == pytest.approx(alone["lead"]["yearly"])
    assert read_beside([judged(0, 50, 1), judged(60, 50, 2)])["tries"] == []
