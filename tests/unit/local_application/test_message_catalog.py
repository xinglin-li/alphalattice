"""What the product says to a person: never that something was bought or sold."""

import re

import pytest

from alphalattice.interface.local_application.message_catalog import catalog_words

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
