"""What a strategy's card says in both languages, from its recorded figures and its rules."""

from datetime import date, timedelta

import pytest

from alphalattice.interface.local_application.strategy_page import Strategy, strategy_page

TEST_SOURCE = "src/alphalattice/interface/local_application/strategy_page.py"
FIGURES = {
    "annual": 0.2225,
    "excess": 0.0751,
    "sharpe": 0.97,
    "drawdown": 0.2522,
    "volatility": 0.2359,
    "turnover": 0.1494,
}


def _line(first, days):
    return [
        {"date": (first + timedelta(days=n)).isoformat(), "ours": n / 1000, "index": n / 2000}
        for n in range(days)
    ]


def _strategy(**changed):
    own = {
        "key": "task-1",
        "package": "BALANCED_G2_G6_EQUAL_CAPITAL",
        "saved": "2026-12-09",
        "state": "in_use",
        "figures": FIGURES,
        "line": _line(date(2024, 4, 2), 995),
        "held": 121,
        "weights": "ew",
        "parts": 3,
        "scores": ("G2_R0_TREND", "G6_R0_FAST_REBOUND"),
        "todays_members": True,
    }
    return Strategy(**own | changed)


def _card(language="en", **changed):
    return strategy_page([_strategy(**changed)], language)["strategies"][0]


def _said(figures):
    return " ".join(f"{figure['name']} {figure['value']}" for figure in figures)


@pytest.mark.proves("local_application.a_strategys_card_says_its_figures_by_their_own_names")
def test_a_card_names_its_figures_by_their_terms_in_both_languages():
    zh, en = _card("zh"), _card("en")
    assert (zh["name"], zh["standing"], en["name"]) == ("趋势反弹", "在用", "Trend Rebound")
    assert _said(zh["figures"]) == "年化 22.2% 超额 +7.5% 最大回撤 \u221225%"
    assert _said(en["opened"]) == (
        "Annual 22.2% Excess +7.5% Sharpe 0.97 Max drawdown \u221225% "
        "Volatility 24% Daily turnover 15%"
    )
    assert zh["tags"] == ["动量 + 反转", "121 只", "等权", "每天换 1/3"]
    assert en["basis"] == ["Backtest 2024 to 2026", "after costs", "survivorship bias"]


@pytest.mark.proves("local_application.a_strategys_card_says_its_figures_by_their_own_names")
def test_what_the_record_does_not_hold_is_left_out():
    """A figure, a weight rule and a score with no name of its own are not explained."""
    card = _card(
        figures=FIGURES | {"sharpe": None, "excess": None},
        weights="own_rule",
        parts=None,
        scores=("MY_SCORE",),
        todays_members=False,
    )
    assert _said(card["figures"]) == "Annual 22.2% Max drawdown \u221225%"
    assert "Sharpe" not in _said(card["opened"])
    assert (card["tags"], card["basis"][1:]) == (["121 stocks"], ["after costs"])
    bare = _card(line=[])  # no index to draw beside: its figures are a backtest's all the same
    assert (bare["spans"], _said(bare["figures"])) == ([], _said(_card()["figures"]))
    assert bare["basis"] == ["Backtest", "after costs", "survivorship bias"]
    assert _card("zh", line=[])["basis"][0] == "回测"
    assert _card(line=[], figures={})["basis"] == []


@pytest.mark.proves("local_application.a_strategys_card_says_its_figures_by_their_own_names")
def test_a_shorter_span_is_offered_where_the_backtest_is_longer_and_starts_from_nothing():
    spans = _card()["spans"]
    assert [span["name"] for span in spans] == ["1Y", "All"]
    year, whole = (span["line"] for span in spans)
    assert (year[0]["ours"], year[0]["index"]) == (0.0, 0.0)
    before = next(point for point in whole if point["date"] == year[0]["date"])
    assert year[-1]["ours"] == pytest.approx(
        (1 + whole[-1]["ours"]) / (1 + before["ours"]) - 1, abs=1e-6
    )
    assert year[0]["date"] == whole[-1]["date"].replace("2026", "2025")
    leap = _card(line=_line(date(2027, 2, 1), 394))["spans"]
    assert leap[0]["line"][0]["date"] == "2027-02-28", "the leap day's year began a day before"


@pytest.mark.proves("local_application.a_strategys_card_says_its_figures_by_their_own_names")
@pytest.mark.parametrize(
    ("language", "name"), [("zh", "12 月 9 日的研究"), ("en", "Study of Dec 9")]
)
def test_a_study_of_ones_own_is_named_by_its_day(language, name):
    assert _card(language, package="", state="saved")["name"] == name
    assert _card(language, package="NOT_INSTALLED")["name"] == "NOT_INSTALLED"


@pytest.mark.proves("local_application.a_strategys_card_says_its_figures_by_their_own_names")
def test_a_loss_and_a_negative_ratio_are_written_with_a_minus_sign():
    card = _card(figures=FIGURES | {"annual": -0.031, "excess": -0.2, "sharpe": -0.4})
    said = _said(card["opened"])
    assert said.startswith("Annual \u22123.1% Excess \u221220.0% Sharpe \u22120.40")
