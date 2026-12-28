"""What the product says to a person: never that something was bought or sold."""

import re

import pytest

from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
from alphalattice.interface.local_application.message_catalog import (
    catalog_words,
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
