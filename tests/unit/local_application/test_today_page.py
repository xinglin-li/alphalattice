"""What the Portfolio page shows of a day in both languages, from its own answer, its result and its
review's value."""

import pytest

from alphalattice.interface.local_application.today_page import today_page

TEST_SOURCE = "src/alphalattice/interface/local_application/today_page.py"


def _result(*points):
    line = [{"date": f"2026-12-{day}", "ours": o, "index": i} for day, o, i in points]
    return {"line": line}


ONE_DAY = _result((16, 0.0, 0.0), (17, 0.0123, -0.004))


def _held(ticker, move, *, was=0.0, held=0.0):
    weights = {"before": f"{was:.2f}%", "now": f"{held:.2f}%"}
    row = {"ticker": ticker, "name": ticker, "move": move, "was": was, "held": held, **weights}
    return row | {"points": held - was}


DAY = {
    "compared": {"session": "2026-12-22", "words": "12-22"},
    "top": {"count": 10, "now": "19.4%", "before": "18.5%"},
    "holdings": [
        _held("APA", "kept", was=2.4, held=2.4),
        _held("HAS", "increased", was=0.9, held=1.99),
        _held("MU", "opened", held=0.6),
        _held("MPC", "exited", was=2.14),
    ],
}
SECTORS = {"APA": "Energy", "HAS": "Technology", "MU": "Technology", "MPC": "Energy"}
TREND, REBOUND = "G2_R0_TREND", "G6_R0_FAST_REBOUND"
CHOSEN = {
    "rule": {"picks": 35, "leaves": 70, "parts": 3},
    "ranks": {
        "HAS": {"in": (TREND, 15)},
        "MU": {"in": (REBOUND, 3), "out": (TREND, 96)},
        "MPC": {"out": (TREND, 88)},
    },
    "holds": {"APA": [(TREND, 9)], "HAS": [(TREND, 15), (REBOUND, None)]},
}


def _page(language="zh", *, day=None, review=None, **facts):
    known = {"result": None, "first": "2026-12-24", "sectors": {}, "listed": {}, "chosen": {}}
    facts = known | {"picked": "2026-12-22"} | facts
    return today_page(DAY | (day or {}), facts, review, language)


@pytest.mark.proves("local_application.a_day_opens_on_its_result_against_the_index")
def test_a_day_opens_on_the_last_settled_days_result_beside_the_index():
    """The figures are one day's; what both came to since the first is said from the second on. The
    excess is the difference of the two figures as they print."""
    said = _page("zh", result=ONE_DAY)["result"]
    assert (said["day"], said["ours"], said["index"]) == ("2026-12-17", "+1.2%", "\u22120.4%")
    assert (said["excess"], said["names"], said["total"]) == ("+1.6%", ["组合", "标普 500"], None)
    more = _page("en", result=_result((16, 0.0, 0.0), (17, 0.02, 0.01), (18, 0.0098, 0.0101)))
    assert (more["result"]["ours"], more["result"]["index"]) == ("\u22121.0%", "0.0%")
    whole = {"ours": "+1.0%", "index": "+1.0%", "excess": "0.0%", "since": "2026-12-16"}
    assert more["result"]["total"] == whole
    assert more["result"]["days"] == [
        {"date": "2026-12-17", "ours": "+2.0%", "index": "+1.0%", "excess": "+1.0%"},
        {"date": "2026-12-18", "ours": "\u22121.0%", "index": "0.0%", "excess": "\u22121.0%"},
    ], "and each settled day its own"
    assert more["waits"] == "", "a result needs no word of when it comes"


@pytest.mark.proves("local_application.a_day_opens_on_its_result_against_the_index")
@pytest.mark.parametrize(
    ("language", "said"),
    [("zh", "12 月 24 日收盘后有第一个结果"), ("en", "First result after the Dec 24 close")],
)
def test_before_a_day_settles_it_says_when_the_first_result_comes(language, said):
    page = _page(language)
    assert (page["result"], page["waits"]) == (None, said)


@pytest.mark.proves("local_application.a_days_holdings_name_their_industry")
def test_every_holding_names_its_industry_and_the_industries_add_up_what_is_held():
    """Each says what it held before the day too, one the day left among them, and its part of the
    list the strategy chooses from; those of no industry on record stand after the others the day
    holds."""
    listed = {"Technology": 17.7, "Energy": 4.26, "Utilities": 6.0}
    page = _page(sectors=SECTORS | {"APA": ""}, listed=listed)
    assert [row["sector"] for row in page["holdings"]] == ["", "Technology", "Technology", "Energy"]
    fields = ("sector", "share", "held", "before", "was", "listed", "of_list")
    assert [tuple(row[field] for field in fields) for row in page["sectors"]] == [
        ("Technology", "2.6%", 2.59, "0.9%", 0.9, "17.7%", 17.7),
        ("", "2.4%", 2.4, "2.4%", 2.4, "", 0.0),
        ("Energy", "0.0%", 0.0, "2.1%", 2.14, "4.3%", 4.26),
    ]
    assert page["leading"] == {"count": 3, "now": "5.0%", "before": "5.4%"}
    assert _page(day={"compared": None}, sectors=SECTORS)["leading"]["before"] == ""
    none = _page()
    assert (none["sectors"], none["leading"]) == ([], None), "none on record, none drawn"


@pytest.mark.proves("local_application.a_days_change_says_how_much_moved_and_why")
def test_each_change_says_why_and_each_kind_how_much_it_moved():
    """Why is its rank by the score that took it in or let it go; a kept one says none, and each
    held says its rank by the scores that hold it."""
    said = {language: _page(language, chosen=CHOSEN) for language in ("zh", "en")}
    whys = {k: [row["reason"] for row in page["holdings"]] for k, page in said.items()}
    assert whys["zh"] == ["", "动量第 15 名", "反转第 3 名", "动量第 88 名"]
    assert whys["en"][1:3] == ["No. 15 by momentum", "No. 3 by reversal"]
    ranks = [row["ranks"] for row in said["zh"]["holdings"]]
    assert ranks == ["动量 9", "动量 15 \u00b7 反转 \u2013", "", ""]
    assert said["zh"]["moved"] == {
        "turnover": "1.9%",
        "opened": "+0.6%",
        "increased": "+1.1%",
        "reduced": "",
        "exited": "\u22122.1%",
        "across": "",
    }
    rule = {"in": "进前 35 名", "out": "跌出前 70 名", "trades": "每天换 1/3"}
    assert said["zh"]["rule"] == rule


@pytest.mark.proves("local_application.a_days_change_says_how_much_moved_and_why")
def test_each_industry_says_how_far_it_moved_and_the_day_how_much_changed_industry():
    """An industry's change is the difference of its two shares as they print; what went from one
    industry to another is one side of them all."""
    page = _page(sectors=SECTORS)
    changes = {row["sector"]: row["change"] for row in page["sectors"]}
    assert changes == {"Technology": "+1.7", "Energy": "\u22122.1"}
    assert page["moved"]["across"] == "1.9%"
    kept = _page(sectors=SECTORS, day={"holdings": DAY["holdings"][:1]})
    assert (kept["sectors"][0]["change"], kept["moved"]["across"]) == ("0.0", "0.0%")
    first = _page(sectors=SECTORS, day={"compared": None})
    assert {row["change"] for row in first["sectors"]} == {""}, "a first day has no day before"


@pytest.mark.proves("local_application.a_days_change_says_how_much_moved_and_why")
def test_a_company_no_score_ranked_says_so_and_a_book_chosen_otherwise_says_no_reason():
    unranked = CHOSEN | {"ranks": {"MPC": {"out": (TREND, None)}}}
    assert _page(chosen=unranked)["holdings"][-1]["reason"] == "无动量得分"
    other = _page()
    assert (other["rule"], {row["reason"] for row in other["holdings"]}) == (None, {""})
    assert _page(day={"compared": None})["moved"] is None, "a first day moved nothing"
    assert other["picked"] == "2026-12-22", "the day its stocks were chosen on is the update's"


@pytest.mark.proves("local_application.a_days_holdings_name_their_industry")
def test_the_largest_ten_say_how_far_their_share_moved():
    assert _page()["top"] == DAY["top"] | {"points": "+0.9"}
    first = _page(day={"compared": None, "top": DAY["top"] | {"before": ""}})
    assert first["top"]["points"] == ""


@pytest.mark.proves("local_application.a_days_holdings_name_their_industry")
def test_each_holding_says_how_it_stands_in_the_review():
    levels = {"APA": "quiet", "HAS": "watch"}
    review = {
        "holdings": [{"ticker": ticker, "level": level} for ticker, level in levels.items()],
        "companies": [{"ticker": "HAS"}],
        "levels": [{"level": "watch", "count": 1, "share": "1.99%"}],
        "partly": {"count": 0, "share": "0.00%"},
        "said": "Most findings rest on one filing.",
    }
    page = _page(review=review)
    assert [row["level"] for row in page["holdings"]] == ["quiet", "watch", "", ""]
    assert page["reviewed_as"] == {key: review[key] for key in review if key != "holdings"}
    assert _page()["reviewed_as"] is None, "nothing is said of a review before it is delivered"
