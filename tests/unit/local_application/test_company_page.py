"""What an opened company says of its place in a book and of its prices, in both languages."""

from dataclasses import replace

import pytest

from alphalattice.interface.local_application.company_page import (
    Company,
    Market,
    Moves,
    Risk,
    company_cards,
    company_page,
)
from alphalattice.interface.local_application.strategy_page import worded
from alphalattice.markets import MARKETS

TEST_SOURCE = "src/alphalattice/interface/local_application/company_page.py"

TREND, REBOUND = "G2_R0_TREND", "G6_R0_FAST_REBOUND"
DAYS = ["2026-12-16", "2026-12-17", "2026-12-18", "2026-12-21", "2026-12-22"]
HELD = Company(
    key="listing-uri",
    ticker="URI",
    days=DAYS,
    close=[100.0, 101.0, 99.0, 102.0, None],
    opened=[99.0, 100.0, 100.5, 98.0, None],
    weight=[0.0, 0.0050, 0.0100, 0.0101, 0.0052],
    before=[0.0, 0.0, 0.0051, 0.0101, 0.0101],
    lived="2026-12-21",
    entered="2026-12-17",
    picked="2026-12-16",
    since=0.0312,
    counted=4,
    replayed=2,
    parts=(3,),
    risk=0.0144,
    formed=["2026-12-15", *DAYS[:4]],
    ranks={REBOUND: [40, 30, 3, 90, 313], TREND: [None, None, None, None, 80]},
    ranked_of={REBOUND: 469, TREND: 100},
    rule={"picks": 35, "leaves": 70, "parts": 3},
    chosen={"out": (REBOUND, 313)},
)
MARKET = Market(
    name="联合租赁",
    sector="Industrials",
    came={"month": (0.032, 0.011, -0.009), "quarter": (0.0, None, 0.02), "year": (None,) * 3},
    volatility=0.474,
    fall=0.255,
    traded=6.41e8,
    through="2026-12-21",
    closest=["西屋制动", "美国模拟器件"],
    index=[500.0, 505.0, None, 510.12346, None],
)


def _zh(*parts):
    """A sentence of these parts, as the page joins them in Chinese."""
    return "\uff0c".join(parts)


def _told(language="zh", market=MARKET, **changed):
    return company_page(replace(HELD, **changed), market, language)


@pytest.mark.proves("local_application.an_opened_company_says_why_the_book_changed_it")
@pytest.mark.parametrize(
    ("changed", "said"),
    [
        ({}, _zh("反转由第 30 名降至第 313 名", "跌出前 70 名", "减持 1 批\uff08共 3 批\uff09")),
        (
            {"weight": [*HELD.weight[:4], 0.0]},
            _zh("反转由第 30 名降至第 313 名", "跌出前 70 名", "退出最后一批"),
        ),
        ({"chosen": {}}, _zh("反转第 313 名", "动量第 80 名", "无进出信号", "仅重新配平")),
        ({"chosen": {"out": (TREND, None)}}, _zh("无动量得分", "减持 1 批\uff08共 3 批\uff09")),
        (
            {"weight": [*HELD.weight[:4], 0.0151], "chosen": {"in": (REBOUND, 12)}},
            _zh("反转由第 30 名升至第 12 名", "进入前 35 名", "增持 1 批\uff08共 3 批\uff09"),
        ),
        (
            {"ranks": {REBOUND: [40, 30, 3, 90, 60]}, "weight": [*HELD.weight[:4], 0.0101]},
            _zh("反转第 60 名", "继续持有"),
        ),
        (
            {"weight": [0.0] * 5, "before": [0.0] * 5, "chosen": {}},
            _zh("反转第 313 名", "动量第 80 名", "未进入前 35 名"),
        ),
        (
            {"rule": HELD.rule | {"parts": 1}},
            _zh("反转由第 90 名降至第 313 名", "跌出前 70 名", "减持"),
        ),
        ({"formed": [*HELD.formed[:4], ""]}, ""),
        ({"rule": None}, ""),
    ],
    ids=[
        *("cut in part", "let go", "only reset", "no longer scored", "added to", "kept"),
        *("never held", "a book in one part", "scores not kept", "weighed as a whole"),
    ],
)
def test_the_day_says_why_it_changed_a_company(changed, said):
    told = _told(**changed)
    assert told.get("said", "") == said
    assert told.get("unheld", False) is (changed.get("before") == [0.0] * 5)


WHOLE = {"rule": HELD.rule | {"parts": 1}}
"""A book in one part, whose days each follow the one before."""


@pytest.mark.proves("local_application.an_opened_company_says_what_each_time_it_was_held_came_to")
@pytest.mark.parametrize(
    ("changed", "rounds"),
    [
        (WHOLE, [("2026-12-17", "", 4, "1.01%", "+2.0%", "反转第 30 名", "")]),
        (
            WHOLE | {"weight": [*HELD.weight[:4], 0.0]},
            [("2026-12-17", "2026-12-22", 3, "1.01%", "+2.0%", "反转第 30 名", "反转第 313 名")],
        ),
        (
            {"weight": [*HELD.weight[:4], 0.0], "opened": [*HELD.opened[:4], 90.0]}
            | {"chosen": {"out": (TREND, None)}},
            [("2026-12-17", "2026-12-22", 3, "1.01%", "\u221210.0%", "", "动量第 100 名以外")],
        ),
        (
            {"weight": [0.004, 0.0, 0.0, 0.0101, 0.0052]},
            [
                ("2026-12-21", "", 2, "1.01%", "+4.1%", "", ""),
                ("2026-12-16", "2026-12-17", 1, "0.40%", "+1.0%", "", ""),
            ],
        ),
        (
            {"weight": [0.004, 0.0, 0.0, 0.0101, 0.0052], "before": [0.003, *HELD.before[1:]]},
            [("2026-12-21", "", 2, "1.01%", "+4.1%", "", "")],
        ),
        (
            {"weight": [0.0, 0.0050, None, 0.0101, 0.0052]},
            [("2026-12-17", "", 3, "1.01%", "+2.0%", "", "")],
        ),
        (
            WHOLE | {"formed": [HELD.formed[0], "", *HELD.formed[2:]]},
            [("2026-12-17", "", 4, "1.01%", "+2.0%", "", "")],
        ),
        (
            {"weight": [0.004, 0.0, 0.0, 0.0101, 0.0052], "opened": [None, *HELD.opened[1:]]},
            [
                ("2026-12-21", "", 2, "1.01%", "+4.1%", "", ""),
                ("2026-12-16", "2026-12-17", 1, "0.40%", "", "", ""),
            ],
        ),
        ({"weight": [0.0] * 5}, []),
        ({"opened": [None] * 5}, []),
    ],
    ids=[
        *("held still", "let go before that open is in", "let go by a score that ranks it no more"),
        *("held from the first day shown", "begun before the days shown", "a day of no record"),
        *("scores not kept", "no price when it was entered", "never held", "no opens"),
    ],
)
def test_each_time_it_was_held_says_what_it_came_to(changed, rounds):
    """The newest first, each from its open in to its open out, or to the last close."""
    told = _told(**changed).get("rounds", {"rows": []})["rows"]
    said = ("from", "to", "days", "most", "said", "in", "out")
    assert [tuple(one[key] for key in said) for one in told] == rounds


@pytest.mark.proves("local_application.an_opened_company_says_what_each_time_it_was_held_came_to")
def test_the_times_it_was_held_are_said_together():
    """Their average and how many rose count those whose prices are known."""
    twice = {
        "weight": [0.004, 0.0, 0.0050, 0.0, 0.0052],
        "opened": [99.0, 100.0, 100.5, 98.0, 98.0],
    }
    told, en = _told(**twice)["rounds"], _told("en", **twice)["rounds"]
    assert [one["came"] for one in told["rows"]] == [None, -0.0249, 0.0101]
    assert (told["mean"], told["note"]) == ("\u22120.7%", _zh("平均每次", "2 次中 1 次上涨"))
    assert en["note"] == "each on average; 1 of 2 rose"


@pytest.mark.proves("local_application.an_opened_company_says_why_the_book_changed_it")
@pytest.mark.parametrize(
    ("changed", "rows"),
    [
        ({}, [("反转", 30, 313, 469), ("动量", None, 80, 100)]),
        (
            {"ranks": HELD.ranks | {TREND: [None, 28, None, None, None]}}
            | {"chosen": {"out": (TREND, None)}},
            [("动量", 28, None, 100), ("反转", 30, 313, 469)],
        ),
        (
            {"weight": [*HELD.weight[:4], 0.0101], "picked": "2026-12-18"},
            [("反转", 90, 313, 469), ("动量", None, 80, 100)],
        ),
        (
            {"weight": [*HELD.weight[:4], 0.0101], "picked": "2026-11-02"},
            [("反转", "", 313, 469), ("动量", "", 80, 100)],
        ),
        (
            {"weight": [0.0] * 5, "before": [0.0] * 5, "chosen": {}, "picked": ""},
            [("反转", "", 313, 469), ("动量", "", 80, 100)],
        ),
        ({"ranks": HELD.ranks | {TREND: [3, None, 3, 3, None]}}, [("反转", 30, 313, 469)]),
        ({"formed": [*HELD.formed[:4], ""]}, []),
        ({"rule": None}, []),
    ],
    ids=[
        *("the score that decided first", "one that ranks it no more", "kept since it was chosen"),
        *(
            "chosen before the days shown",
            "never chosen",
            "a score of neither day",
            "scores not kept",
            "no rule",
        ),
    ],
)
def test_its_places_stand_beside_the_lines_that_take_it_in_and_let_it_go(changed, rows):
    """Its rank by each score when it was chosen, where that is known, and now, by the score that
    decided first."""
    places = _told(**changed).get("places", {"rows": []})
    assert [
        (one["name"], one.get("was", ""), one["now"], one["of"]) for one in places["rows"]
    ] == rows
    if rows:
        assert (places["in"], places["out"], places["of"]) == (35, 70, 469)


@pytest.mark.proves("local_application.an_opened_company_says_why_the_book_changed_it")
def test_its_prices_are_said_beside_its_industry_and_the_index():
    zh, en = _told(), _told("en", replace(MARKET, name="United Rentals"))
    assert zh["index"] == {"name": "标普 500", "close": [500.0, 505.0, None, 510.1235, None]}
    assert zh["peers"] == {
        "names": ["联合租赁", "工业", "标普 500"],
        "rows": [
            {"name": "近 1 月", "values": ["+3.2%", "+1.1%", "\u22120.9%"]},
            {"name": "近 3 月", "values": ["0.0%", "", "+2.0%"]},
        ],
    }
    assert {one["key"]: one["value"] for one in zh["facts"]} == {
        "ticker": "URI",
        "sector": "工业",
        "picked": "2026-12-16",
        "entered": "2026-12-17",
        "parts": _zh("第 3 批", "共 3 批"),
        "volatility": "47.4%",
        "fall": "\u221225.5%",
        "traded": "6.4 亿美元",
        "through": "2026-12-21",
        "closest": "西屋制动、美国模拟器件",
    }
    away = replace(MARKET, exchange="Hong Kong", currency="HKD")
    facts = {one["name"]: one["value"] for one in _told("en", away)["facts"]}
    assert (facts["Exchange"], facts["Average daily volume"]) == ("Hong Kong", "HKD 641.0M")
    facts = {one["key"]: one["value"] for one in _told("zh", away)["facts"]}
    assert facts["traded"] == "6.4 亿港元"
    for code in {one.currency for one in MARKETS.values()} - {None}:
        assert worded(f"report.currency.{code.lower()}", "zh") != code, (
            "every market's money has its name"
        )
    assert [(one["key"], one["value"], one["note"], one["tone"]) for one in en["figures"]] == [
        ("risk", "1.4%", "", ""),
        ("held", "4 sessions", "2 in the backtest", ""),
        ("since", "+3.1%", "held from Dec 17", "gain"),
    ]
    assert (zh["lived_said"], en["lived_said"]) == (
        "12 月 21 日之前为回测",
        "Backtest before Dec 21",
    )
    first = _told("en", counted=1, replayed=0)["figures"]
    assert [one["value"] for one in first if one["key"] == "held"] == ["1 session"]
    year = _told(market=replace(MARKET, came={"year": (-0.1, None, 0.147)}))["figures"][1]
    assert (year["value"], year["note"], year["tone"]) == ("\u221210.0%", "标普 14.7%", "loss")


@pytest.mark.proves("local_application.an_opened_company_says_why_the_book_changed_it")
def test_a_filings_day_says_what_the_company_came_to_since():
    """Beside the index over the same sessions; alone without one, and nothing before a close."""
    said = {
        language: _told(language, replace(MARKET, after=(-0.041, -0.023, 8)))["filed"]
        for language in ("zh", "en")
    }
    assert (said["zh"]["value"], said["zh"]["tone"]) == ("\u22124.1%", "loss")
    assert said["zh"]["note"] == _zh("8 个交易日", "标普 500 \u22122.3%")
    assert said["en"]["note"] == "8 sessions, S&P 500 \u22122.3%"
    alone = _told(market=replace(MARKET, after=(0.02, None, 3)))["filed"]
    assert (alone["value"], alone["note"]) == ("+2.0%", "3 个交易日")
    assert "filed" not in _told(market=replace(MARKET, after=(None, None, 0)))


@pytest.mark.proves("local_application.an_opened_company_says_why_the_book_changed_it")
def test_an_index_whose_exchange_was_closed_on_the_last_day_says_from_when_to_when():
    """Of a company in Hong Kong, whose own figures run to its own last day."""
    over = {"month": ("2026-11-20", "2026-12-18"), "filed": ("2026-12-09", "2026-12-18")}
    away = replace(MARKET, after=(-0.041, -0.023, 8), index_over=over)
    en, zh = _told("en", away), _told("zh", away)
    assert en["peers"]["rows"] == _told("en")["peers"]["rows"]
    assert en["peers"]["said"].endswith("The S&P 500 is over: 1 month (2026-11-20 to 2026-12-18).")
    assert "2026-11-20 \u81f3 2026-12-18" in zh["peers"]["said"]
    assert en["filed"]["note"] == "8 sessions, S&P 500 \u22122.3% (2026-12-09 to 2026-12-18)"
    assert "said" not in _told("en")["peers"]
    # its line stands on its own days, where those are others than the company's
    own = [("2026-12-16", 500.0), ("2026-12-19", 507.0), ("2026-12-22", 510.0)]
    assert _told("en", replace(MARKET, index_own=own))["index"] == {
        "name": "S&P 500",
        "days": ["2026-12-16", "2026-12-19", "2026-12-22"],
        "close": [500.0, 507.0, 510.0],
    }


@pytest.mark.proves("local_application.an_opened_company_says_why_the_book_changed_it")
def test_what_the_records_do_not_hold_is_left_out():
    """A company no book holds keeps its prices; one of an unknown industry has no column of it."""
    nothing = dict(weight=[None] * 5, before=[None] * 5, entered="", picked="", since=None)
    nothing |= dict(counted=0, replayed=0, parts=(), risk=None, ranks={}, ranked_of={}, rule=None)
    bare = replace(MARKET, sector="", volatility=None, fall=None, traded=None, closest=[])
    told = _told(market=bare, formed=[""] * 5, chosen=None, lived="", **nothing)
    assert told.keys() == {
        *("status", "id", "ticker", "name", "date", "days", "close", "index", "peers", "facts"),
    }
    assert "index" not in _told(market=replace(MARKET, index=[None] * 5))
    assert told["peers"]["names"] == ["联合租赁", "标普 500"]
    assert [one["key"] for one in told["facts"]] == ["ticker", "through"]


@pytest.mark.proves("local_application.an_opened_company_says_why_the_book_changed_it")
def test_a_days_cards_say_every_row_at_once():
    amd = replace(HELD, ticker="AMD", close=[None] * 5, risk=None)
    moves = [Moves("2026-12-22", {"opened": 2, "exited": 1, "kept": 90}, 0.1432, True)]
    rows = [(HELD, "联合租赁", "Industrials"), (amd, "超威半导体", "")]
    risk = Risk("", day=0.01216, year=0.19304, market=0.9604, as_of="2026-12-21")
    kept_out = [("没有参与挑选：永纯。", ("P",))]  # noqa: RUF001
    cards = company_cards(DAYS[-1], rows, moves, risk, kept_out, "zh")
    assert (cards["date"], cards["days"], cards["in"], cards["out"]) == (DAYS[-1], DAYS, 35, 70)
    first, second = cards["rows"]
    assert (first["before"], first["now"], first["said"]) == (1.01, 0.52, _told()["said"])
    assert first["ranks"] == [
        {"key": REBOUND, "name": "反转", "rank": 313},
        {"key": TREND, "name": "动量", "rank": 80},
    ]
    assert (first["close"][-2:], second["close"]) == ([102.0, None], [])
    assert first["risk"] == 1.44 and "risk" not in second
    assert [(one["name"], one["sector"]) for one in cards["rows"]] == [one[1:] for one in rows]
    counts = {"opened": 2, "increased": 0, "reduced": 0, "exited": 1}
    told = {"date": "2026-12-22", **counts, "turnover": "14.3%", "lived": True}
    assert cards["moves"] == [told]
    told = {"day": "1.22%", "year": "19.3%", "market": "96%", "as_of": "2026-12-21"}
    assert cards["risk"] == told
    part = company_cards(DAYS[-1], rows, moves, replace(risk, covered=0.7), kept_out, "en")
    assert part["risk"] == told | {"covered": "70.0%"}
    assert cards["left_out"] == [{"words": kept_out[0][0], "tickers": ["P"]}]
    bare = company_cards(DAYS[-1], [], [], Risk(why="risk_research.no_model"), (), "en")
    assert (bare["date"], bare["rows"]) == (DAYS[-1], [])
    assert bare["risk"] == {"why": "risk_research.no_model"}
    alone = replace(HELD, before=[*HELD.before[:4], None], risk=None)
    unsaid = company_cards(DAYS[-1], [(alone, "", "")], [], None, (), "en")
    assert not {"risk", "left_out"} & unsaid.keys()
    (row,) = unsaid["rows"]
    assert not {"before", "risk"} & row.keys() and row["now"] == 0.52
