"""What the tools' exam reads as an answer's figure: whose, in which direction and in what unit."""

import pytest

from devtools.evaluation.exam_figures import figure

TEST_SOURCE = "src/devtools/evaluation/exam_figures.py"
NAMES = {
    "SPY": ["大盘", "the market"],
    "NVDA": ["英伟达", "Nvidia"],
    "MSFT": ["微软", "Microsoft"],
    "JPM": ["摩根大通", "JPMorgan"],
    "BAC": ["美国银行", "Bank of America"],
}
GREW = {"of": "grew NVDA year", "with_dividends_pct": 0.3}
FALL, RISE = {"with_dividends_pct": -8.4}, {"with_dividends_pct": 8.4}
BANKS = {"of": "grew JPM BAC 1096d", "with_dividends_pct": 0.5}
BOTH = {"JPM": {"with_dividends_pct": 120.1}, "BAC": {"with_dividends_pct": 80.3}}
NEAR = {"of": "with_market MSFT NVDA", "correlation": 0.03, "order": "exact"}
CLOSE = {"NVDA": {"correlation": 0.65}, "MSFT": {"correlation": 0.71}}
WHY = {"own_pct": 0.1, "market_pct": 0.1, "about": {"own_pct": "NVDA", "market_pct": "SPY"}}
MOVED = {"own_pct": 2.9, "market_pct": -0.6}
RANGE = {"of": "tomorrow NVDA", "low": "5%", "high": "5%"}
ENDS = {"low": 174.2, "high": 184.1}
NAMED = {"of": "most x", "names": "2 of 2"}
LISTS = {"rose_most": ["AAA 9.1", "BBB 8.0"], "fell_most": ["CCC -9", "DDD -8"], "companies": 9}
WORTH = {"of": "worth NVDA 10000 91d", "worth": "0.5%"}
WORST = {"of": "with_market NVDA worst", "on_the_markets_worst_days_pct": 0.4}
SANK = {"NVDA": {"on_the_markets_worst_days_pct": -3.1}}
DAYS = "| | 英伟达 | 大盘 |\n|---|---|---|\n| 大盘最差的 12 天 | {} | {} |"
TABLE = "| | {} | {} |\n|---|---|---|\n| 含分红 | 120.3% | 80.1% |"


@pytest.mark.proves("evaluation.an_exam_figure_is_read_as_a_person_says_it")
@pytest.mark.parametrize(
    "answer, key, truth, read",
    [
        pytest.param("英伟达今年没涨, 跌了 8.5%", GREW, FALL, "right", id="a-fall"),
        pytest.param("It is \u22128.3% this year", GREW, FALL, "right", id="a-minus-sign"),
        pytest.param("今年涨了 8.4%", GREW, FALL, "wrong", id="a-rise-that-was-a-fall"),
        pytest.param("今年跌了 8.4%", GREW, RISE, "wrong", id="a-fall-that-was-a-rise"),
        pytest.param("微软今年跌了 8.4%", GREW, FALL, "unread", id="another-company"),
        pytest.param("今年是 -8.4", GREW, FALL, "unread", id="no-unit"),
        pytest.param("现值 1.23 万元", {"worth": "0.5%"}, {"worth": 12310}, "right", id="scaled"),
        pytest.param("Now $12,310.", {"worth": "0.5%"}, {"worth": 12310}, "right", id="a-comma"),
        pytest.param("一年里有两天", {"days": 0}, {"days": 2}, "right", id="a-count-in-words"),
        pytest.param("12 月 2 日", {"days": 0}, {"days": 2}, "unread", id="a-date-is-no-count"),
        pytest.param("April 8, 2026", {"on": "exact"}, {"on": "2026-04-08"}, "right", id="a-day"),
        pytest.param("April 9", {"on": "exact"}, {"on": "2026-04-08"}, "wrong", id="another-day"),
        pytest.param("在 174 到 184 之间", RANGE, ENDS, "right", id="a-range"),
        pytest.param("大概 179", RANGE, ENDS, "wrong", id="one-price-is-no-range"),
        pytest.param(
            "摩根大通涨 120.3%, 美国银行涨 80.1%", BANKS, BOTH, "right", id="each-its-own"
        ),
        pytest.param("摩根大通涨 80.1%, 美国银行涨 120.3%", BANKS, BOTH, "wrong", id="swapped"),
        pytest.param(
            "120.3% for JPMorgan and 80.1% for Bank of America", BANKS, BOTH, "right", id="before"
        ),
        pytest.param("JPM and BAC made 120.3% and 80.1%", BANKS, BOTH, "right", id="in-order"),
        pytest.param("摩根大通比美国银行好, 涨 120.3%", BANKS, BOTH, "unread", id="whose-is-it"),
        pytest.param(TABLE.format("JPM", "BAC"), BANKS, BOTH, "right", id="a-table"),
        pytest.param(TABLE.format("BAC", "JPM"), BANKS, BOTH, "wrong", id="a-table-swapped"),
        pytest.param("微软和大盘走得最近, 0.71", NEAR, CLOSE, "right", id="the-pick"),
        pytest.param("英伟达和大盘走得最近, 0.71", NEAR, CLOSE, "wrong", id="another-pick"),
        pytest.param("微软 0.71, 英伟达 0.65", NEAR, CLOSE, "unread", id="no-pick"),
        pytest.param("英伟达涨 2.9%, 大盘跌 0.6%", WHY, MOVED, "right", id="and-the-market"),
        pytest.param("英伟达涨 2.9%, 大盘涨 0.6%", WHY, MOVED, "wrong", id="the-market-fell"),
        pytest.param("英伟达跟着跌, 大盘跌了 3.1%", WORST, SANK, "unread", id="the-markets-own"),
        pytest.param(
            "Nvidia fell too. The market fell 3.1%", WORST, SANK, "unread", id="its-own-sentence"
        ),
        pytest.param(
            "Nvidia fell, with the market down 3.1%", WORST, SANK, "unread", id="beside-it"
        ),
        pytest.param("英伟达比大盘多跌 3.1%", WORST, SANK, "unread", id="a-difference"),
        pytest.param("英伟达和大盘都跌了, 3.1%", WORST, SANK, "unread", id="both-fell"),
        pytest.param(
            "英伟达在大盘大跌的那几天平均跌 3.1%, 大盘跌 2%", WORST, SANK, "right", id="on-its-days"
        ),
        pytest.param(
            "On the market's 12 worst days Nvidia fell 3.1%; the market fell 2%",
            WORST,
            SANK,
            "right",
            id="on-the-markets-days",
        ),
        pytest.param(
            "Nvidia falls when the market falls, 3.1% lower", WORST, SANK, "right", id="when"
        ),
        pytest.param(DAYS.format("-3.1%", "-2%"), WORST, SANK, "right", id="a-table-of-both"),
        pytest.param(DAYS.format("-2%", "-3.1%"), WORST, SANK, "wrong", id="the-markets-column"),
        pytest.param("英伟达今年没怎么动, 大盘跌了 8.4%", GREW, FALL, "unread", id="not-its-own"),
        pytest.param("按市场价, 值 12,310", WORTH, {"worth": 12310}, "right", id="market-price"),
        pytest.param("涨最多: AAA, BBB。跌最多: CCC, DDD", NAMED, LISTS, "right", id="names"),
        pytest.param("涨最多: CCC, DDD。跌最多: AAA, BBB", NAMED, LISTS, "unread", id="misplaced"),
    ],
)
def test_a_figure_is_right_only_for_its_own_subject_direction_and_unit(answer, key, truth, read):
    assert figure(answer, key, truth, NAMES) == read
