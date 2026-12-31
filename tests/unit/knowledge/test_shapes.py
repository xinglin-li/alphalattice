"""Every task a person can bring is told by steps that lead to an answer and by commands we have."""

from __future__ import annotations

import re

import pytest

from alphalattice.capabilities.domain_contracts.runtime_resources import runtime_json
from alphalattice.capabilities.knowledge.shapes import Shape, shapes, shelf

TEST_SOURCE = "src/alphalattice/capabilities/knowledge/shapes.py"
SHAPES, SHELF = shapes(), shelf()
ROWS = runtime_json("src/alphalattice/interface/local_application/requests.json")["commands"]
KEPT = {name for name, row in ROWS.items() if "line" in row}


def _reached(shape: Shape, first: str, *, back: bool = False) -> set[str]:
    ways = [(road.end, road.start) if back else (road.start, road.end) for road in shape.roads]
    held, waiting = {first}, [first]
    while waiting:
        here = waiting.pop()
        after = {end for start, end in ways if start == here} - held
        held |= after
        waiting.extend(after)
    return held


@pytest.mark.proves("knowledge.a_task_is_told_by_steps_that_lead_to_an_answer")
def test_each_task_goes_from_its_question_to_its_answer() -> None:
    """No step stands apart, none is a dead end, and a question has a road for each answer."""
    faults = []
    for name, shape in SHAPES.items():
        whole = {"in", *shape.steps, "out"}
        faults += [(name, "apart", one) for one in whole ^ _reached(shape, "in")]
        faults += [(name, "a dead end", one) for one in whole ^ _reached(shape, "out", back=True)]
        for key, step in shape.steps.items():
            roads = [road for road in shape.roads if road.start == key]
            if step.gate and (len(roads) < 2 or not all(road.when for road in roads)):
                faults.append((name, "a question without its answers", key))
            if step.option not in SHELF.kinds[step.kind].options:
                faults.append((name, "no such option", key))
            if step.opens is not None and (step.opens == name or step.opens not in SHAPES):
                faults.append((name, "opens no other task", key))
        faults += [(name, "no such rule", one) for one in shape.edges if one not in SHELF.edges]
        for one in shape.instead:
            kind, _, option = one.option.partition("/")
            if SHELF.kinds[kind].options[option].planned is None:
                faults.append((name, "works today", one.option))
    assert not faults


@pytest.mark.proves("knowledge.a_task_is_told_by_steps_that_lead_to_an_answer")
def test_each_kept_command_stands_in_a_task_or_beside_them() -> None:
    """A command a task names is one we keep, or a maker's; one we keep has a place where a reader
    meets it, and one place alone where it is no part of a task."""
    kinds = {name for kind in SHELF.kinds.values() for name in kind.commands}
    beside = [name for names in SHELF.beside.values() for name in names]
    steps = {
        name for shape in SHAPES.values() for step in shape.steps.values() for name in step.commands
    }
    told = {
        name
        for shape in SHAPES.values()
        for words in (shape.carries, *(one.do for one in shape.instead))
        for name in re.findall(r"`([^`]+)`", f"{words.en} {words.zh}")
    }
    makers = {name for name in ROWS if name.startswith("plugin ")}
    assert not (kinds | steps | set(beside) | told) - KEPT - makers
    assert not KEPT - kinds - steps - set(beside)
    assert len(beside) == len(set(beside))
    assert not (kinds | steps) & set(beside)


@pytest.mark.proves("knowledge.a_task_is_told_by_steps_that_lead_to_an_answer")
def test_an_option_works_or_says_when_it_will() -> None:
    """What works names the function that tells it; what does not says for which version it is
    planned, or in words that none is set."""
    faults = []
    for name, kind in SHELF.kinds.items():
        for key, one in kind.options.items():
            if (one.function is None) == (one.planned is None):
                faults.append((name, key))
            elif one.planned == "" and one.note is None:
                faults.append((name, key, "says nothing"))
            elif one.planned and not re.fullmatch(r"\d+(\.\d+)+", one.planned):
                faults.append((name, key, one.planned))
    assert not faults
