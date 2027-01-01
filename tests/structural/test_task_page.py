"""The page of what a person can get done: its graphs are placed from the tasks as they stand, and
no line of one crosses another, a step or a word."""

from __future__ import annotations

import json
from itertools import combinations, pairwise
from pathlib import Path
from typing import Any

import pytest

from alphalattice.capabilities.knowledge.methods import methods
from alphalattice.capabilities.knowledge.shapes import Road, Shape, shapes, shelf
from alphalattice.interface.local_application.tool_shelf import method_uses

ROOT = Path(__file__).resolve().parents[2]
TEST_SOURCE = "docs/shapes.cjs"
TEST_SCOPE = "whole-tree"
AGAIN = "node docs/shapes.cjs"
type Point = tuple[float, float]
type Box = tuple[float, float, float, float]


def _line(points: list[list[float]]) -> list[Point]:
    """The drawn curve of a road, in short straight pieces, as the page draws it."""
    held = [(x, y) for x, y in points]
    if len(held) < 3:
        return held
    q, out = [held[0], held[0], *held, held[-1], held[-1]], [held[0]]
    for i in range(1, len(q) - 2):
        for t in (0.25, 0.5, 0.75, 1.0):
            f = (
                (1 - t) ** 3 / 6,
                (3 * t**3 - 6 * t * t + 4) / 6,
                (-3 * t**3 + 3 * t * t + 3 * t + 1) / 6,
                t**3 / 6,
            )
            near = (q[i - 1], q[i], q[i + 1], q[min(i + 2, len(q) - 1)])
            x, y = (sum(w * p[k] for w, p in zip(f, near, strict=True)) for k in (0, 1))
            out.append((x, y))
    return out


def _cross(a: Point, b: Point, c: Point, d: Point) -> bool:
    def side(p: Point, q: Point, r: Point) -> float:
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    return side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0


def _through(line: list[Point], box: Box) -> bool:
    left, top, right, bottom = box
    return any(
        left < a[0] + (b[0] - a[0]) * t / 20 < right
        and top < a[1] + (b[1] - a[1]) * t / 20 < bottom
        for a, b in pairwise(line)
        for t in range(21)
    )


def _over(a: Box, b: Box) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _breadth(text: str) -> float:
    return sum(1 if ord(one) > 255 else 0.56 for one in text)


def _word(road: Road, at: list[float], language: str) -> Box:
    half = _breadth(getattr(road.when, language)) * 6 + 5
    return at[0] - half, at[1] - 10, at[0] + half, at[1] + 10


def _faults(shape: Shape, placed: dict[str, Any], language: str) -> list[str]:
    faults = []
    for key, step in shape.steps.items():
        if "".join(placed["steps"][key]["lines"]).replace(" ", "") != getattr(
            step.says, language
        ).replace(" ", ""):
            faults.append(f"{key}: other words")
    if placed["steps"].keys() != {"in", *shape.steps, "out"}:
        faults.append("other steps")
    if len(placed["roads"]) != len(shape.roads):
        return [*faults, "other roads"]
    lines = [_line(one["points"]) for one in placed["roads"]]
    boxes = {
        key: (x - w / 2 + 1, y - h / 2 + 1, x + w / 2 - 1, y + h / 2 - 1)
        for key, (x, y, w, h) in ((key, one["at"]) for key, one in placed["steps"].items())
    }
    words = [
        _word(road, one["word"], language) if road.when else None
        for road, one in zip(shape.roads, placed["roads"], strict=True)
    ]
    names = [f"{road.start} to {road.end}" for road in shape.roads]
    for (i, first), (j, second) in combinations(enumerate(lines), 2):
        if any(_cross(*one, *other) for one in pairwise(first) for other in pairwise(second)):
            faults.append(f"{names[i]} crosses {names[j]}")
        if (a := words[i]) and (b := words[j]) and _over(a, b):
            faults.append(f"the words of {names[i]} and {names[j]} overlap")
    for i, road in enumerate(shape.roads):
        for key, box in boxes.items():
            if key not in (road.start, road.end):
                if _through(lines[i], box):
                    faults.append(f"{names[i]} runs through {key}")
                if (a := words[i]) and _over(a, box):
                    faults.append(f"the word of {names[i]} stands on {key}")
        faults += [
            f"{names[i]} runs through the word of {names[j]}"
            for j, word in enumerate(words)
            if j != i and word and _through(lines[i], word)
        ]
    return faults


@pytest.mark.proves("architecture.a_task_graph_can_be_read")
def test_no_line_of_a_task_crosses_another_a_step_or_a_word() -> None:
    placed = json.loads((ROOT / "docs/site/shapes-placed.json").read_text("utf-8"))
    assert list(placed) == list(shapes()), AGAIN
    faults = {
        f"{name} ({language})": told
        for name, shape in shapes().items()
        for language in ("en", "zh")
        if (told := _faults(shape, placed[name][language], language))
    }
    assert not faults, AGAIN


@pytest.mark.proves("architecture.a_task_graph_can_be_read")
def test_each_method_is_reached_from_a_step() -> None:
    """From a task to a step and from there to how it is worked out: a method that no command of a
    step uses has nobody it is for."""
    used = {name for kind in shelf().kinds.values() for name in kind.commands}
    met = {one for one, uses in method_uses().items() if used & {use.command for use in uses}}
    met |= {
        one for shape in shapes().values() for step in shape.steps.values() for one in step.methods
    }
    assert met == methods().keys()
