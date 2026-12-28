"""What the Portfolio page shows of a day in both languages, from its own answer, its result and its
review's value."""

from datetime import UTC, datetime, timedelta

import pytest

from alphalattice.interface.local_application.today_page import day_without, today_page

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
    "counts": {"held": 3, "before": 3, "net": 0, "opened": 1, "increased": 1, "exited": 1},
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


DUE = datetime(2026, 12, 24, 23, tzinfo=UTC)
"""When the prices of the close that brings the first result are in."""


def _page(language="zh", *, day=None, review=None, now=DUE - timedelta(hours=1), **facts):
    known = {"result": None, "first": "2026-12-24", "sectors": {}, "listed": {}, "chosen": {}}
    known |= {"put_off": []}
    facts = known | {"due": DUE, "picked": "2026-12-22"} | facts
    return today_page(
        DAY | (day or {}), facts, review, language, now=now, names={"KDP": "Keurig Dr Pepper"}
    )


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
    late = _page("en", result=ONE_DAY, now=DUE)
    for told in (more, late):
        assert (told["waits"], told["owed"]) == ("", False), "a result needs no word of its coming"


@pytest.mark.proves("local_application.a_day_opens_on_its_result_against_the_index")
@pytest.mark.parametrize(
    ("language", "said"),
    [("zh", "12 月 24 日收盘后产生首个结果"), ("en", "First result after the Dec 24 close")],
)
def test_before_a_day_settles_it_says_when_the_first_result_comes(language, said):
    page = _page(language)
    assert (page["result"], page["waits"], page["owed"]) == (None, said, False)


@pytest.mark.proves("local_application.a_day_opens_on_its_result_against_the_index")
@pytest.mark.parametrize(
    ("language", "said"),
    [
        ("zh", "行情截至 12 月 22 日\uff0c更新后产生首个结果"),
        ("en", "Prices through Dec 22; the first result follows an update"),
    ],
)
def test_once_its_close_has_passed_an_update_brings_the_first_result(language, said):
    """The page never names a day that is over: it says how far the prices it used go."""
    page = _page(language, now=DUE)
    assert (page["result"], page["waits"], page["owed"]) == (None, said, True)


@pytest.mark.proves("local_application.a_days_holdings_name_their_industry")
def test_every_holding_names_its_industry_and_the_industries_add_up_what_is_held():
    """Each says what it held before and how far it stands from its part of the list, as the two
    print; one the day left and one it never held are among them, and those of none on record
    stand after the others held."""
    listed = {"Technology": 17.7, "Energy": 4.26, "Utilities": 6.0}
    page = _page(sectors=SECTORS | {"APA": ""}, listed=listed)
    assert [row["sector"] for row in page["holdings"]] == ["", "Technology", "Technology", "Energy"]
    fields = ("sector", "share", "held", "before", "was", "listed", "of_list", "over", "gap")
    assert [tuple(row[field] for field in fields) for row in page["sectors"]] == [
        ("Technology", "2.6%", 2.59, "0.9%", 0.9, "17.7%", 17.7, "\u221215.1", -15.1),
        ("", "2.4%", 2.4, "2.4%", 2.4, "0.0%", 0.0, "+2.4", 2.4),
        ("Energy", "0.0%", 0.0, "2.1%", 2.14, "4.3%", 4.26, "\u22124.3", -4.3),
        ("Utilities", "0.0%", 0.0, "0.0%", 0.0, "6.0%", 6.0, "\u22126.0", -6.0),
    ]
    none = _page()
    assert (none["sectors"], none["apart"]) == ([], None), "none on record, none drawn"


@pytest.mark.proves("local_application.a_days_holdings_name_their_industry")
def test_a_book_stands_apart_from_its_list_by_what_its_industries_hold_over_it():
    """In all, as each prints, with the industry furthest over and the one furthest under; those of
    no industry on record are neither, and a book with the list's own mix does not stand apart."""
    day = {
        "holdings": [
            _held("HAS", "kept", was=62.14, held=62.14),
            _held("APA", "kept", was=22.04, held=22.04),
            _held("DIS", "kept", was=15.82, held=15.82),
        ]
    }
    listed = {"Technology": 40.0, "Energy": 20.0, "Utilities": 25.0, "Healthcare": 15.0}
    page = _page(day=day, sectors=SECTORS, listed=listed)
    assert page["apart"] == {"over": "39.9%", "most": "Technology", "least": "Utilities"}
    own = _page(day=day, sectors=SECTORS, listed={"Technology": 62.1, "Energy": 22.0})
    assert own["apart"] is None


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
    rule = {"in": "进入前 35 名", "out": "跌出前 70 名", "trades": "每日调整 1/3"}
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
    stands = {"APA": ("quiet", 0), "HAS": ("watch", 3)}
    review = {
        "holdings": [
            {"ticker": ticker, "level": level, "heavy": heavy}
            for ticker, (level, heavy) in stands.items()
        ],
        "companies": [{"ticker": "HAS"}],
        "levels": [{"level": "watch", "count": 1, "share": "1.99%"}],
        "partly": {"count": 0, "share": "0.00%"},
        "said": "Most findings rest on one filing.",
    }
    page = _page(review=review)
    assert [(row["level"], row["heavy"]) for row in page["holdings"]] == [
        ("quiet", 0),
        ("watch", 3),
        ("", 0),
        ("", 0),
    ]
    assert page["reviewed_as"] == {key: review[key] for key in review if key != "holdings"}
    assert _page()["reviewed_as"] is None, "nothing is said of a review before it is delivered"


@pytest.mark.proves("local_application.a_day_without_positions_is_told_why")
@pytest.mark.parametrize(
    ("facts", "zh", "en"),
    [
        ({"why": "closed"}, "12 月 24 日休市", "No trading on Dec 24"),
        (
            {"why": "before", "at": "2026-12-28"},
            "12 月 24 日无持仓\uff0c策略自 12 月 28 日起运行",
            "No positions for Dec 24; the strategy started on Dec 28",
        ),
        (
            {"why": "later", "at": "2026-12-28"},
            "12 月 24 日与 12 月 28 日合并更新",
            "Dec 24 was updated together with Dec 28",
        ),
        ({"why": "running"}, "正在更新 12 月 24 日持仓", "Updating the positions of Dec 24"),
        ({"why": "cancelled"}, "12 月 24 日更新已取消", "The update for Dec 24 was cancelled"),
        ({"why": "ahead"}, "12 月 24 日尚未到来", "Dec 24 is in the future"),
        (
            {"why": "another"},
            "12 月 24 日持仓见另一次更新",
            "The positions of Dec 24 are in another update",
        ),
        ({"why": "none"}, "暂无持仓", "No positions"),
    ],
    ids=lambda one: one["why"] if isinstance(one, dict) else None,
)
def test_a_day_without_positions_is_told_why_in_one_sentence(facts, zh, en):
    told = [day_without("2026-12-24", facts, language) for language in ("zh", "en")]
    assert told == [{"said": zh, "why": "", "ask": ""}, {"said": en, "why": "", "ask": ""}]


@pytest.mark.proves("local_application.a_day_says_what_the_limits_did_at_its_open")
def test_what_the_limits_changed_of_the_entry_is_said_under_its_own_day():
    """The day's own rows are the estimate of its next entry; the one that is held has its own,
    and none where nothing was changed of it."""

    def under(*changed):
        rows = [{"limit": "largest_name", "listing_id": "x", **one} for one in changed]
        return {"limits": {"largest_name": 0.10004}, "changed": rows}

    entered = {"session": "2026-12-23", "limits": under({"asked": 0.12, "given": 0.10004})}
    page = _page("en", limits=under(), limits_entered=entered, labels={"x": "CCL"})
    assert page["limits"] == []
    assert page["limits_entered"]["title"] == "Your limits, at the open on Dec 23"
    [row] = page["limits_entered"]["limits"]
    assert (row["value"], row["words"]) == ("10.004%", "It changed CCL from 12% to 10%.")
    still = _page(limits_entered=entered | {"limits": under()}, labels={"x": "CCL"})
    assert still["limits_entered"] is None


@pytest.mark.proves("local_application.a_day_says_what_its_entry_could_not_buy")
def test_what_the_entry_before_could_not_buy_has_its_row_and_its_place_in_the_counts():
    """The day before named it among its holdings, so the two days' counts differ by it too; a
    first day, compared with none, has the row alone."""
    off = {"name": "KDP", "planned": "0.50%", "since": "2026-12-23", "why": "data.left_out.prices"}
    page = _page("en", put_off=[off], sectors={"KDP": "Consumer Defensive"})
    (row,) = page["put_off"]
    assert (row["ticker"], row["name"]) == ("KDP", "Keurig Dr Pepper")
    assert (row["planned"], row["sector"]) == ("0.50%", "Consumer Defensive")
    assert "12-23" in row["reason"]
    counts = page["counts"]
    assert (counts["before"], counts["net"], counts["put_off"]) == (4, -1, 1)
    assert counts["before"] + counts["opened"] - counts["exited"] - 1 == counts["held"]
    assert all(one["ticker"] != "KDP" for one in page["holdings"])
    whys = ("data.left_out.prices", "data.left_out.history", "data.left_out.sector", "")
    said = {_page(put_off=[off | {"why": why}])["put_off"][0]["reason"] for why in whys}
    assert len(said) == 4
    first = _page(day={"counts": {"held": 3}}, put_off=[off])
    assert first["counts"] == {"held": 3} and first["put_off"]
