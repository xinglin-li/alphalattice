"""What a person's whole question needs to know, as it is laid ready."""

import pytest

from alphalattice.capabilities.knowledge.graphs import graphs
from alphalattice.capabilities.knowledge.known import known_entries
from alphalattice.capabilities.knowledge.needs import needs

TEST_SOURCE = "src/alphalattice/capabilities/knowledge/needs.py"
NEEDS, GRAPHS, ENTRIES = needs(), graphs(), known_entries()
"""Read once as the module loads: no case reads a file."""


@pytest.mark.proves("knowledge.a_whole_question_is_told_what_it_needs")
def test_each_fact_can_be_had_and_what_is_named_is_there() -> None:
    """A fact names the call that brings it or the words that ask the person, and says what goes
    unnoticed without it; the graphs and entries it leads to can be opened by those names."""
    for name, need in NEEDS.items():
        assert {*need.like} <= GRAPHS.keys() and {*need.pages} <= ENTRIES.keys(), name
        for fact in need.facts:
            assert fact.call is not None or fact.ask is not None, (name, fact.know.en)
            assert fact.missed.en != fact.know.en and fact.missed.zh != fact.know.zh, name
        for said in (need.asks.en, need.asks.zh):
            assert len(said) == len({*said}) >= 7, name
