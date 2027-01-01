"""One tool as the Plugins page says it, from its declaration alone."""

from __future__ import annotations

import json
from typing import Any

import pytest

from alphalattice.interface.local_application import tool_shelf

TEST_SOURCE = "src/alphalattice/interface/local_application/tool_shelf.py"
SHELF: dict[str, Any] = {
    "does": {"en": "Keeps a lesson.", "zh": "记录经验。"},
    "unfit": {"en": "It judges nothing.", "zh": "不评判结论。"},
    "methods": "NOTHING_WORKED_OUT",
    "glyph": "record",
    "reads": ["RESULTS"],
    "writes": ["EXPERIENCE"],
}
SAID = {
    command: {
        "en": [f"{command} {n}?" for n in (1, 2, 3)],
        "zh": [f"{command} {n}" for n in (4, 5, 6)],
    }
    for command in ("bundle prepare", "review dossier", "evidence run", "evidence show")
}


@pytest.mark.proves("local_application.a_tool_offers_three_different_questions")
@pytest.mark.parametrize(
    ("commands", "asked"),
    [
        (1, ["bundle prepare 1?", "bundle prepare 2?", "bundle prepare 3?"]),
        (2, ["bundle prepare 1?", "review dossier 1?", "bundle prepare 2?"]),
        (4, ["bundle prepare 1?", "review dossier 1?", "evidence run 1?"]),
    ],
    ids=["one command", "two commands", "more than three"],
)
def test_a_tool_of_several_commands_says_a_sentence_of_each_in_turn(
    monkeypatch: pytest.MonkeyPatch, commands: int, asked: list[str]
) -> None:
    monkeypatch.setattr(tool_shelf, "runtime_json", lambda _name: {"commands": SAID})
    group = {"name": {"en": "Lessons", "zh": "经验"}, "commands": list(SAID)[:commands]}
    tool = tool_shelf.shelf_tool("lessons", json.dumps(group | {"shelf": SHELF}).encode())
    assert (tool.id, tool.name.zh, tool.takes) == ("lessons", "经验", ())
    assert tool.commands == tuple(SAID)[:commands], "each counts as a use of it"
    assert tool.says["en"] == asked
    assert len(set(tool.says["zh"])) == 3
    assert (tool.shelf.writes, tool.shelf.reaches) == (("EXPERIENCE",), ())
