"""The library of task graphs tells how a kind of question is taken apart, and decides nothing."""

from __future__ import annotations

import re

import pytest

from alphalattice.capabilities.domain_contracts.runtime_resources import runtime_json
from alphalattice.capabilities.knowledge.graphs import Graph, graphs, library
from alphalattice.capabilities.knowledge.methods import Told
from alphalattice.capabilities.knowledge.shapes import shapes

TEST_SOURCE = "src/alphalattice/capabilities/knowledge/graphs.py"
GRAPHS, LIBRARY, SHAPES = graphs(), library(), shapes()
ROWS = runtime_json("src/alphalattice/interface/local_application/requests.json")["commands"]
KEPT = {name for name, row in ROWS.items() if "line" in row}
OF_A_QUESTION = re.compile(
    r"\d|--|`|\$|[\w.]+[/\\][\w.]+|\b[A-Z]{2,}\b|\balphalattice \w", re.ASCII
)
"""What only one question or one call holds: a number, an option, a path, a symbol, a line."""


NOT_OURS = ("\u95e8\u69db", "\u8bc4\u5224", "\u8fd0\u6c14")
"""Words no Chinese text of ours holds: a bar to clear, a judging, luck."""


def _words(graph: Graph) -> list[str]:
    told: list[Told] = [graph.question, graph.not_for, graph.wrong, graph.joins]
    for node in graph.nodes.values():
        told += [one for one in (node.settles, node.needs, node.gives, node.sure) if one]
    for way in graph.ways:
        told += [one for one in (way.when, way.ends) if one]
    return [
        *graph.such_as.en,
        *graph.such_as.zh,
        *(say for one in told for say in (one.en, one.zh)),
    ]


@pytest.mark.proves("knowledge.a_graph_gives_an_idea_and_no_answer")
def test_a_graph_holds_nothing_of_any_one_question_and_no_line_to_send() -> None:
    """No number, symbol, path or option stands in its words: a command stands at a node by its
    name alone, as one we keep."""
    faults = [
        (name, said)
        for name, one in GRAPHS.items()
        for said in _words(one)
        if OF_A_QUESTION.search(said)
    ]
    assert not faults
    shared = (LIBRARY.head, LIBRARY.not_free)
    told = [said for one in GRAPHS.values() for said in _words(one)] + [one.zh for one in shared]
    assert [said for said in told if any(word in said for word in NOT_OURS)] == []
    named = {
        step for one in GRAPHS.values() for node in one.nodes.values() for step in node.commands
    }
    assert named <= KEPT


@pytest.mark.proves("knowledge.a_graph_gives_an_idea_and_no_answer")
def test_each_way_leads_to_a_node_and_each_turning_ends() -> None:
    """A way that leads back to a node before it, or to its own, says what ends the turning."""
    faults = []
    for name, one in GRAPHS.items():
        at = {node: place for place, node in enumerate(one.nodes)}
        for way in one.ways:
            if {way.start, way.end} - at.keys():
                faults.append((name, "no such node", way))
            elif at[way.end] <= at[way.start] and way.ends is None:
                faults.append((name, "never ends", way))
    assert not faults


@pytest.mark.proves("knowledge.a_graph_gives_an_idea_and_no_answer")
def test_the_library_holds_every_task_once_and_names_only_what_it_has() -> None:
    """Each task a person can bring is an example of one graph, and every graph that another names
    is there."""
    held = [task for one in GRAPHS.values() for task in one.examples]
    assert sorted(held) == sorted(SHAPES)
    for name, one in GRAPHS.items():
        for told in (one.not_for.en, one.joins.en):
            assert set(re.findall(r"\b[a-z]+(?:-[a-z]+)+\b", told)) <= GRAPHS.keys(), name
    assert LIBRARY.offer.endswith(f": {', '.join(GRAPHS)}.")
    assert LIBRARY.offer_short.startswith("eight maps") and len(GRAPHS) == 8
