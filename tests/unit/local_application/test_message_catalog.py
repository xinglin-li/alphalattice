"""What the product says to a person: never that something was bought or sold."""

import re

import numpy as np
import pandas as pd
import pytest

from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
from alphalattice.foundation.feature_engine.producers.base_materializer import (
    BaseFeatureMaterializer,
)
from alphalattice.interface.local_application.message_catalog import (
    catalog_words,
    factor_formula,
    factor_named,
    filled,
)
from tests.portfolio_strategy_lab.message_counts import COUNT_CASES

TEST_SOURCE = "src/alphalattice/interface/local_application/message_catalog.py"

# the spread between a bid and an ask is a measure, and its Chinese name holds both characters
TRADES = re.compile(
    r"\b(?:bought|buys?|buying|sold|sells?|selling)\b|\u4e70(?!\u5356\u4ef7\u5dee)|(?<!\u4e70)\u5356",
    re.IGNORECASE,
)


@pytest.mark.proves("local_application.nothing_is_bought_or_sold_on_a_page")
def test_no_word_of_the_product_buys_or_sells() -> None:
    said = [(code, one) for code, forms in catalog_words().items() for one in forms.values()]
    assert [(code, one) for code, one in said if TRADES.search(one)] == []


@pytest.mark.proves("local_application.a_factor_is_offered_by_what_it_is")
def test_every_factor_on_offer_says_what_it_is() -> None:
    """An agent asked in words picks one from a list: its id alone says nothing to it."""
    offered = [one.factor_id for one in FeatureCatalog.load().factors]
    assert [one for one in offered if ": " not in factor_named(one)] == []
    assert factor_named("rev_21").startswith("Reversal (1 month): ")
    assert factor_named("a_factor_of_my_own") == "a_factor_of_my_own"


PRODUCER = BaseFeatureMaterializer(FeatureCatalog.load())
OFFERED = {one.factor_id: one.formula for one in FeatureCatalog.load().factors}
DAYS = pd.bdate_range("2023-01-03", periods=300)
A_YEAR_AGO = [n for n, day in enumerate(DAYS) if day.to_period("M") == DAYS[-1].to_period("M") - 12]
MOVES = {
    # Each factor whose words speak of the price's move: the closes, counted from the end, between
    # which the price moves, and which moves it can show.
    "mom_126_21": (126, 21, (0.3, -0.3)),
    "mom_252_21": (252, 21, (0.3, -0.3)),
    "rev_5": (5, 0, (0.3, -0.3)),
    "rev_21": (21, 0, (0.3, -0.3)),
    "rev_63": (63, 0, (0.3, -0.3)),
    "seasonality_12m": (300 - A_YEAR_AGO[0], 299 - A_YEAR_AGO[-1], (0.3, -0.3)),
    "max_21": (1, 0, (0.3,)),
    "min_21": (1, 0, (-0.3,)),
    "dist_52w_high": (1, 0, (-0.3,)),
    "dist_52w_low": (1, 0, (0.3,)),
    "drawdown_252": (1, 0, (-0.3,)),
}
NO_MOVE = (
    "amihud_21 amihud_252 beta_252 beta_63 bollinger_pctb_20_2 cmf_21 corwin_schultz_spread_21"
    " coskew_252 cutler_rsi_14 directional_strength_14 dollar_volume_21 dollar_volume_252"
    " downside_beta_252 downside_vol_63 garman_klass_vol_21 idio_skew_252 idio_vol_252"
    " information_discreteness_252 kurt_63 ma_gap_50_200 market_corr_252 market_corr_63"
    " momentum_consistency_252 obv_slope_63 parkinson_vol_21 price_to_ma_200 price_volume_corr_63"
    " residual_mom_252_21 return_autocorr_21 rogers_satchell_vol_21 skew_252 skew_63 stoch_k_14"
    " top5_return_mean_21 trend_r2_252 vol_21 vol_252 vol_63 volume_trend_slope_63 volume_vol_63"
    " volume_zscore_21 yang_zhang_vol_21"
)
"""The others: no value of theirs is the price's move over the days that their words name."""
SPLIT, TOTAL = "split_adjusted", "close_total_return_adjusted"


def _evenly(first: int, last: int, whole: float) -> np.ndarray:
    """Closes that are still but between two of them, counted from the end, where the price moves
    evenly to ``whole`` times itself."""
    begins, ends = len(DAYS) - 1 - first, len(DAYS) - 1 - last
    close = np.full(len(DAYS), 100.0)
    close[begins : ends + 1] = np.geomspace(100.0, 100.0 * whole, ends - begins + 1)
    close[ends:] = 100.0 * whole
    return close


def _newest(factor: str, close: np.ndarray) -> float:
    """A factor's newest value for one price, beside a market of its own."""

    def bars(price: np.ndarray) -> pd.DataFrame:
        kinds = [f"{k}_{of}" for k in ("open", "high", "low", "close") for of in ("raw", SPLIT)]
        held = dict.fromkeys((*kinds, "provider_adjusted_close", TOTAL), price)
        return pd.DataFrame({"session_date": DAYS, "volume_raw": 1e6 + close, **held})

    market = 100.0 * np.exp(np.cumsum(np.random.default_rng(13).normal(0.0, 0.01, len(DAYS))))
    built = PRODUCER.materialize_listing(
        listing_id="fixture", projected_bars=bars(close), market_bars=bars(market)
    )
    return float(built.values[factor].iloc[-1])


@pytest.mark.filterwarnings("ignore::RuntimeWarning")
@pytest.mark.proves("local_application.a_factor_is_offered_by_what_it_is")
def test_the_two_factors_whose_number_is_no_move_of_the_price_do_not_call_it_one() -> None:
    """The residuals of a fit cancel over its own window: of a year's steady rise of 30% nothing
    is left, and the month before that year stands alone, with its sign reversed. The five best
    days are a mean of log returns, which leads back to no mean of the gains themselves."""
    factor = "residual_mom_252_21"
    told = factor_formula(factor, OFFERED[factor]).removeprefix(OFFERED[factor])
    assert re.findall(r"\d+", told) == ["252", "21"]  # all that cancel, and the first that stay
    assert abs(_newest(factor, _evenly(252, 21, 1.3))) < 0.03
    assert _newest(factor, _evenly(273, 252, 1.3)) == pytest.approx(-np.log(1.3), abs=0.03)

    factor, gains = "top5_return_mean_21", np.array([0.01, 0.02, 0.05, 0.1, 0.4])
    close = np.r_[np.full(len(DAYS) - 5, 100.0), 100.0 * np.cumprod(1 + gains)]
    value = _newest(factor, close)
    assert value == pytest.approx(np.log(1 + gains).mean())
    assert np.exp(value) - 1 != pytest.approx(gains.mean(), rel=0.05)
    assert "exp" not in factor_formula(factor, OFFERED[factor])


@pytest.mark.filterwarnings("ignore::RuntimeWarning")
@pytest.mark.proves("local_application.a_factor_is_offered_by_what_it_is")
@pytest.mark.parametrize("factor", MOVES, ids=str)
def test_a_factors_number_read_as_its_words_say_is_the_move_of_the_price(factor: str) -> None:
    """Whoever reads a value, or sets one as a limit, has the words alone: a logarithm is told as
    one, to an agent with the way back to the rise, on the page with a number and its move."""
    # A factor that is new in the panel is put beside a move of the price, or said to be none.
    assert sorted((*MOVES, *NO_MOVE.split())) == sorted(OFFERED)
    first, last, moves = MOVES[factor]
    words = factor_formula(factor, OFFERED[factor])
    page = catalog_words()[f"workbench.page.factor_says_{factor}"]
    for move in moves:
        value = read = _newest(factor, _evenly(first, last, 1 + move))
        if back := re.search(r"exp\((-?)value\) - 1 gives the return", words):
            read = np.exp(-value if back[1] else value) - 1
            number, way, size = re.search(r"(\S+) is a (rise|fall) of (\d+)%", page["en"]).groups()
            if (way == "rise") == (move > 0) and int(size) == round(100 * abs(move)):
                assert float(number.replace("\u2212", "-")) == round(value, 3)
            assert [one in page["zh-CN"] for one in (number, f"{size}%")] == [True, True]
        assert read == pytest.approx(move), words


@pytest.mark.proves("local_application.two_chinese_words_meet_without_a_space")
@pytest.mark.parametrize(
    ("words", "slots", "said"),
    [
        ("{name} 为月末值", {"name": "等权基准"}, "等权基准为月末值"),
        ("{name} 为月末值", {"name": "标普 500"}, "标普 500 为月末值"),
        ("由 {host} 完成", {"host": "Claude"}, "由 Claude 完成"),
        ("由 {host} 完成", {"host": "智能体"}, "由智能体完成"),
        ("新增 {n} 家公司", {"n": 3}, "新增 3 家公司"),
        (
            "{name} 和另外 {more} 个版本",
            {"name": "动量\uff08月度\uff09", "more": 2},
            "动量\uff08月度\uff09和另外 2 个版本",
        ),
        ("{name} at month ends", {"name": "S&P 500"}, "S&P 500 at month ends"),
    ],
    ids=["name", "ends-in-a-figure", "latin", "chinese-inside", "figure", "bracket", "english"],
)
def test_a_place_that_a_chinese_word_fills_leaves_no_space(words, slots, said) -> None:
    """A space stands beside a Latin word or a figure, never between two Chinese words."""
    assert filled(words, slots) == said


@pytest.mark.proves("local_application.counted_messages_choose_english_one")
def test_each_locale_reads_the_shared_count_table() -> None:
    """One selected argument controls the noun and its verb while other slots stay as given."""
    for key, slots, en, zh in COUNT_CASES:
        assert filled(key, slots, locale="en") == en
        assert filled(key, slots, locale="zh-CN") == zh
