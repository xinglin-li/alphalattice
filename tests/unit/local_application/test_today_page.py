"""What Today shows of a day in both languages, from its own answer and its review's value."""

import pytest

from alphalattice.interface.local_application.today_page import today_page

TEST_SOURCE = "src/alphalattice/interface/local_application/today_page.py"


def _result(*points):
    line = [{"date": f"2026-12-{day}", "ours": o, "index": i} for day, o, i in points]
    return {"line": line}


ONE_DAY = _result((16, 0.0, 0.0), (17, 0.0123, -0.004))


def _held(ticker, name, move, *, was=0.0, held=0.0):
    weights = {"before": f"{was:.2f}%", "now": f"{held:.2f}%"}
    return {"ticker": ticker, "name": name, "move": move, "was": was, "held": held, **weights}


DAY = {
    "compared": {"session": "2026-12-22", "words": "12-22"},
    "holdings": [
        _held("APA", "APA Corporation", "kept", was=2.4, held=2.41),
        _held("HAS", "Hasbro", "increased", was=0.9, held=1.99),
        _held("MU", "Micron", "opened", held=0.5),
        _held("LULU", "Lululemon", "opened", held=0.57),
        _held("MPC", "", "exited", was=2.14),
    ],
}


def _review(**risks):
    held = [{"ticker": t, "name": f"{t} Inc.", "kind": "watch", "share": "0.57%"} for t in risks]
    return {
        "holdings": [*held, {"ticker": "HAS", "name": "Hasbro", "kind": "read", "share": "1.99%"}],
        "risks": [
            {"tickers": [t], "title": title, "why": "A filing" if title[:2] == "A " else ""}
            for t, titles in risks.items()
            for title in titles
        ],
    }


def _page(language="zh", *, day=None, result=None, first="2026-12-24", review=None):
    return today_page(DAY | (day or {}), result, first, review, language)


def _rows(card, at=0):
    return [(row["ticker"], row["weight"]) for row in card["lists"][at]["rows"]]


@pytest.mark.proves("local_application.a_day_opens_on_its_result_against_the_index")
def test_a_day_opens_on_the_last_settled_days_two_figures():
    """The figures are one day's; what both came to since the first is said from the second on."""
    said = _page("zh", result=ONE_DAY)["result"]
    assert (said["day"], said["ours"], said["index"]) == ("2026-12-17", "+1.2%", "\u22120.4%")
    assert (said["names"], said["total"]) == (["组合", "标普 500"], [])
    more = _page("en", result=_result((16, 0.0, 0.0), (17, 0.02, 0.01), (18, 0.0098, 0.0101)))
    assert (more["result"]["ours"], more["result"]["index"]) == ("\u22121.0%", "0.0%")
    assert more["result"]["total"] == ["+1.0%", "+1.0%"]
    assert more["waits"] == "", "a result needs no word of when it comes"


@pytest.mark.proves("local_application.a_day_opens_on_its_result_against_the_index")
@pytest.mark.parametrize(
    ("language", "said"),
    [("zh", "12 月 24 日收盘后有第一个结果"), ("en", "First result after the Dec 24 close")],
)
def test_before_a_day_settles_it_says_when_the_first_result_comes(language, said):
    page = _page(language)
    assert (page["result"], page["waits"]) == (None, said)


@pytest.mark.proves("local_application.a_days_three_lists_name_companies_and_weights")
def test_the_changes_are_what_was_bought_and_what_was_sold():
    """A larger or smaller holding is no change; what was sold keeps the weight it had."""
    card = _page("en")["cards"]["changes"]
    assert (card["count"], [one["title"] for one in card["lists"]]) == (3, ["Bought", "Sold"])
    assert _rows(card) == [("LULU", "0.57%"), ("MU", "0.50%")]
    assert _rows(card, 1) == [("MPC", "2.14%")]
    assert _page(day={"compared": None})["cards"]["changes"] is None


@pytest.mark.proves("local_application.a_days_three_lists_name_companies_and_weights")
def test_the_companies_to_watch_are_the_reviews_own_with_their_first_named_risk():
    """A risk from a filing comes first, then a reviewer's own reason, then a bare objection."""
    review = _review(KO=[""], PWR=["Its score is low"], ACN=["", "A probe"], MU=["A ban", "A suit"])
    card = _page("en", review=review)["cards"]["watch"]
    assert card["count"] == 4
    told = [(row["ticker"], row["line"]) for row in card["lists"][0]["rows"]]
    filed, own = [("ACN", "A probe"), ("MU", "A ban")], ("PWR", "Its score is low")
    assert told == [*filed, own, ("KO", "Disputed")]
    assert _rows(card)[0] == ("ACN", "0.57%")
    assert _page()["cards"]["watch"] is None, "no list before the review is delivered"


@pytest.mark.proves("local_application.a_days_three_lists_name_companies_and_weights")
def test_the_holdings_leave_out_what_was_sold():
    card = _page()["cards"]["holdings"]
    assert card["count"] == len(card["lists"][0]["rows"]) == 4
    assert _rows(card)[0] == ("APA", "2.41%")
