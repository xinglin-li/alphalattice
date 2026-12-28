"""What a strategy's page says in both languages, from its recorded figures and its rules."""

from datetime import date, timedelta

import pytest

from alphalattice.interface.local_application.strategy_page import (
    Strategy,
    model_name,
    strategy_page,
)

TEST_SOURCE = "src/alphalattice/interface/local_application/strategy_page.py"
FIGURES = {
    "annual": 0.2225,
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
        "first": "2024-04-02",
        "last": "2026-12-22",
        "sessions": 686,
        "held": 121,
        "picks": 35,
        "leaves": 70,
        "weights": "ew",
        "parts": 3,
        "scores": ("G2_R0_TREND", "G6_R0_FAST_REBOUND"),
        "todays_members": True,
        "beside": {"annual": 0.1471, "sharpe": 1.02, "drawdown": 0.189, "volatility": 0.161},
        "cost": 0.0394,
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
    assert _said(en["opened"]) == (
        "Annual return 22.2% Annual excess +7.5% Sharpe 0.97 Max drawdown \u221225% "
        "Volatility 24% Daily turnover 15%"
    )
    assert [(part["name"], part["value"]) for part in zh["built"]] == [
        ("因子构成", "动量 + 反转"),
        ("选股", "得分前 35 名"),
        ("退出", "跌出前 70 名"),
        ("加权方式", "等权"),
        ("调仓频率", "每日调整 1/3"),
        ("日换手率", "15%"),
        ("年成本", "3.9%"),
        ("回测期末持仓", "121 只"),
    ]
    assert en["basis"] == ["Backtest", "after costs", "survivorship bias"]


@pytest.mark.proves("local_application.a_strategys_card_says_its_figures_by_their_own_names")
def test_a_model_is_called_by_what_its_scores_follow():
    called = [model_name("G2_R0_TREND", language) for language in ("zh", "en")]
    assert (called, model_name("MY_SCORE", "en")) == (["动量模型", "Momentum model"], None)


@pytest.mark.proves("local_application.a_strategys_card_says_its_figures_by_their_own_names")
def test_what_the_record_does_not_hold_is_left_out():
    """A figure, a weight rule and a score with no name of its own are not explained."""
    card = _card(
        figures=FIGURES | {"sharpe": None},
        beside={},
        weights="own_rule",
        parts=None,
        scores=("MY_SCORE",),
        todays_members=False,
    )
    assert _said(card["opened"]) == (
        "Annual return 22.2% Max drawdown \u221225% Volatility 24% Daily turnover 15%"
    )
    said = ["the top 35", "out of the top 70", "15%", "3.9%", "121 stocks"]
    assert [part["value"] for part in card["built"]] == said
    assert card["basis"][1:] == ["after costs"]
    bare = _card(line=[])  # no index to draw beside: its figures are a backtest's all the same
    assert (bare["spans"], _said(bare["opened"])) == ([], _said(_card()["opened"]))
    assert bare["basis"] == ["Backtest", "after costs", "survivorship bias"]
    assert _card("zh", line=[])["basis"][0] == "回测"
    assert _card(line=[], figures={})["basis"] == []


@pytest.mark.proves("local_application.a_strategy_is_said_in_words")
def test_a_strategy_says_in_a_sentence_what_it_holds_by_what_measure_and_how_often_it_changes():
    """A rule its record does not hold is a clause left out, and a rule with no word of its own is
    never shown by its name."""
    assert _card("zh")["said"] == (
        "按动量和反转各选取得分最高的 35 只\uff0c等权持有\uff0c"
        "每日调整 1/3\uff0c跌出前 70 名时退出。"
    )
    assert _card()["said"] == (
        "Selects the top 35 by each of momentum and reversal, held at equal weight, "
        "1/3 rebalanced daily, and exits below the top 70."
    )
    one_score = {"scores": ("G6_R0_FAST_REBOUND",), "parts": 1, "leaves": None}
    assert _card("zh", **one_score)["said"] == (
        "按反转选取得分最高的 35 只\uff0c等权持有\uff0c每日调仓。"
    )
    own = {"scores": ("MY_SCORE",), "weights": "own_rule", "picks": None, "leaves": None}
    assert _card(**own, parts=None)["said"] == "Held 121 stocks at the backtest's end."
    assert _card("zh", **own)["said"] == "回测期末持有 121 只\uff0c每日调整 1/3。"


@pytest.mark.proves("local_application.a_strategys_figure_stands_beside_the_indexs_own")
def test_each_figure_says_the_indexs_own_and_how_steadily_ours_was_ahead():
    """What the index has no figure of says what it is made of: the months ahead, the cost."""
    notes = lambda card: {figure["key"]: figure["note"] for figure in card["opened"]}
    assert notes(_card()) == {
        "annual": "S&P 14.7%",
        "excess": "33/33 mo. won",
        "sharpe": "S&P 1.02",
        "drawdown": "S&P \u221219%",
        "volatility": "S&P 16%",
        "turnover": "Annual cost 3.9%",
    }
    zh = notes(_card("zh"))
    assert (zh["excess"], zh["turnover"]) == ("33/33 个月跑赢", "年成本 3.9%")
    short = notes(_card(line=_line(date(2026, 1, 2), 252), sessions=251))
    assert (short["total"], short["turnover"]) == ("S&P +12.6%", ""), "no year is made of less"
    assert set(notes(_card(line=[], beside={}, cost=None)).values()) == {""}


@pytest.mark.proves("local_application.a_strategys_figure_stands_beside_the_indexs_own")
def test_each_year_and_month_says_what_it_came_to_beside_the_index():
    """The newest first, each from where the one before ended; a fall is from its own highest."""
    points = (
        ("2025-12-30", 0.0, 0.0),
        ("2025-12-31", 0.1, 0.02),
        ("2026-01-02", 0.045, 0.04),
        ("2026-01-30", 0.21, 0.02),
        ("2026-02-02", 0.21, 0.071),
    )
    line = [dict(zip(("date", "ours", "index"), point, strict=True)) for point in points]
    periods = _card(line=line)["periods"]
    told = lambda kind: [
        tuple(row[k] for k in ("key", "ours", "index", "excess", "fall")) for row in periods[kind]
    ]
    assert told("year") == [
        ("2026", "+10.0%", "+5.0%", "+5.0%", "\u22125.0%"),
        ("2025", "+10.0%", "+2.0%", "+8.0%", "0.0%"),
    ]
    assert told("month") == [
        ("2026-02", "0.0%", "+5.0%", "\u22125.0%", "0.0%"),
        ("2026-01", "+10.0%", "0.0%", "+10.0%", "\u22125.0%"),
        ("2025-12", "+10.0%", "+2.0%", "+8.0%", "0.0%"),
    ]
    first = periods["year"][0]
    assert (first["from"], first["to"]) == ("2026-01-02", "2026-02-02")
    assert first["amounts"]["excess"] == pytest.approx(0.05)
    assert _card(line=[])["periods"] == {"year": [], "month": []}


@pytest.mark.proves("local_application.a_strategys_figure_stands_beside_the_indexs_own")
def test_how_steadily_it_was_ahead_is_said_by_the_month_and_by_the_year_up_to_each_day():
    """The months' average with the worst of them; the latest day's year back, with how many days'
    were ahead and the worst. Too few months or days for either say nothing."""
    levels = {"2025-11-30": (1.0, 1.0), "2025-12-31": (1.1, 1.02), "2026-01-30": (1.21, 1.02)}
    line = [
        {"date": day, "ours": ours - 1, "index": index - 1}
        for day, (ours, index) in (levels | {"2026-02-27": (1.21, 1.071)}).items()
    ]
    card = _card(line=line)
    assert card["monthly"] == {
        "value": "+4.3%",
        "note": "monthly average \u00b7 worst \u22125.0% in 2026-02",
    }
    assert card["rolling"] is None
    assert _card(line=line[:3])["monthly"] is None

    first, flat = date(2024, 4, 2), 1.2
    ours = [1 + n / 1000 if n < 400 else 1.4 - (n - 400) / 2000 for n in range(504)]
    line = [
        {"date": (first + timedelta(days=n)).isoformat(), "ours": one - 1, "index": flat - 1}
        for n, one in enumerate(ours)
    ]
    rolling = _card("zh", line=line)["rolling"]
    assert (len(rolling["days"]), rolling["days"][-1]) == (252, line[-1]["date"])
    worst = f"+{100 * (ours[-1] / ours[251] - 1):.1f}%"
    assert rolling["values"][0] == pytest.approx(0.252)
    assert (rolling["value"], rolling["note"]) == ("100%", f"的交易日跑赢 \u00b7 最差 {worst}")
    assert _card(line=line[:-1])["rolling"] is None, "a year of such days or none"


@pytest.mark.proves("local_application.no_return_of_a_strategy_stands_alone")
def test_beside_its_figures_stand_that_it_was_never_judged_and_the_days_they_are_of():
    assert _card()["judged"] == {"kind": "none", "from": "2024-04-02", "to": "2026-12-22"}
    assert _card(line=[])["judged"] == _card()["judged"], "without an index the days are the same"


@pytest.mark.proves("local_application.no_return_of_a_strategy_stands_alone")
def test_less_than_a_year_is_told_as_it_came_and_never_as_a_year():
    """One session short of annualized no figure is annualized's; at annualized they all stand."""
    short = {"line": _line(date(2026, 1, 2), 252), "sessions": 251}
    card = _card(**short)
    assert _said(card["opened"]) == (
        "Cumulative return +25.1% Cumulative excess +12.5% "
        "Max drawdown \u221225% Daily turnover 15%"
    )
    meant = {figure["name"]: figure["meaning"] for figure in card["opened"]}
    assert "year" not in meant["Cumulative return"] + meant["Cumulative excess"]
    assert _said(_card("zh", **short)["opened"]).startswith("累计收益 +25.1% 累计超额 +12.5%")
    assert _said(_card(**short | {"sessions": 252})["opened"]) == _said(_card()["opened"])
    unmeasured = _card(**short | {"line": []})
    assert _said(unmeasured["opened"]) == "Max drawdown \u221225% Daily turnover 15%"


@pytest.mark.proves("local_application.a_strategys_card_says_its_figures_by_their_own_names")
def test_a_shorter_span_is_offered_where_the_backtest_is_longer_and_starts_from_nothing():
    spans = _card()["spans"]
    assert [span["name"] for span in spans] == ["3M", "1Y", "All"]
    quarter, year, whole = (span["line"] for span in spans)
    assert (quarter[0]["date"], quarter[-1]["date"]) == ("2026-09-22", whole[-1]["date"])
    assert (year[0]["ours"], year[0]["index"]) == (0.0, 0.0)
    before = next(point for point in whole if point["date"] == year[0]["date"])
    assert year[-1]["ours"] == pytest.approx(
        (1 + whole[-1]["ours"]) / (1 + before["ours"]) - 1, abs=1e-6
    )
    assert year[0]["date"] == whole[-1]["date"].replace("2026", "2025")
    leap = _card(line=_line(date(2027, 2, 1), 394))["spans"]
    assert leap[1]["line"][0]["date"] == "2027-02-28", "the leap day's year began a day before"
    spring = _card(line=_line(date(2027, 1, 1), 151))["spans"]
    assert spring[0]["line"][0]["date"] == "2027-02-28", "three months before a day 31"


@pytest.mark.proves("local_application.a_strategys_card_says_its_figures_by_their_own_names")
def test_what_else_its_record_holds_stands_beside_its_rules_and_what_it_does_not_is_left_out():
    """A figure against a benchmark of the run's own stands only where the run brought one, and the
    data only where it goes on past the last day or left a company out."""

    def told(card):
        return {row["name"]: row["value"] for row in card["read"]}

    bare = _card(through="2026-12-22", figures=FIGURES | {"sortino": None})
    assert bare["read"] == [], "nothing is said of what stands already or was not recorded"
    assert not {"Cost per side", "Execution"} & {row["name"] for row in bare["built"]}
    whole = _strategy(
        figures=FIGURES | {"sortino": 1.4},
        side=5.0,
        fills="NEXT_COMMON_SESSION_OFFICIAL_OPEN",
        relative={"information_ratio": 0.42, "tracking_error": 0.171, "beta": 1.08}
        | {"zero_cash_jensen_alpha": -0.021, "benchmark_relative_return": 0.27, "sharpe": 9.0},
        through="2026-12-23",
        left_out=3,
        began="2026-12-24",
        until="2027-11-19",
    )
    [card] = strategy_page([whole], "en")["strategies"]
    assert told(card) == {
        "Sortino": "1.40",
        "Information ratio": "0.42",
        "Tracking error": "17.1%",
        "Beta": "1.08",
        "Jensen's alpha": "\u22122.1%",
        "Return over its benchmark": "+27.0%",
        "Data through": "2026-12-23",
        "Companies left out": "3 stocks",
        "In use since": "2026-12-24",
        "Runs until": "2027-11-19",
    }
    built = {row["name"]: row["value"] for row in card["built"]}
    assert (built["Cost per side"], built["Execution"]) == ("0.05%", "next session's open")
    young = _card(figures=FIGURES | {"sortino": 1.4}, sessions=251, line=[])
    assert told(young) == {}, "less than a year has no Sortino ratio"


@pytest.mark.proves("local_application.a_strategys_card_says_its_figures_by_their_own_names")
@pytest.mark.parametrize(
    ("language", "name"), [("zh", "12 月 9 日的研究"), ("en", "Study of Dec 9")]
)
def test_a_study_of_ones_own_is_named_by_its_day(language, name):
    assert _card(language, package="", state="saved")["name"] == name
    assert _card(language, package="NOT_INSTALLED")["name"] == "NOT_INSTALLED"


@pytest.mark.proves("local_application.a_strategys_card_says_its_figures_by_their_own_names")
def test_a_loss_and_a_negative_ratio_are_written_with_a_minus_sign():
    card = _card(figures=FIGURES | {"annual": -0.031, "sharpe": -0.4})
    said = _said(card["opened"])
    assert said.startswith("Annual return \u22123.1% Annual excess \u221217.8% Sharpe \u22120.40")
