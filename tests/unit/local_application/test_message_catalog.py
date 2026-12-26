"""What the product says to a person: never that something was bought or sold."""

import re

import pytest

from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
from alphalattice.interface.local_application.message_catalog import catalog_words, factor_named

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
