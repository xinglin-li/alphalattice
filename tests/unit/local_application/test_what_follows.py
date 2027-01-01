"""What may follow an answer that succeeded: by name, each command with what its card says."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

import pytest

from alphalattice.interface.local_application import what_follows
from alphalattice.interface.local_application.cli_contract import join, shell
from alphalattice.interface.local_application.what_follows import command_of, laid_out

TEST_SOURCE = "src/alphalattice/interface/local_application/what_follows.py"
JUDGE = {"operation": "STRATEGY_JUDGE", "strategy_file": ["mine"]}
LINE = join(["alphalattice", "--workspace", "D:/my work/w", "goal", "close", "g"], shell())
OWES = {"next_action": "COMPLETE_THE_GOAL"}
CARDS = {"strategy judge": "Judges a strategy.", "goal close": "Ends a piece of work."}


@pytest.fixture(autouse=True)
def cards(monkeypatch):
    monkeypatch.setattr(what_follows, "first_line", lambda name, _: CARDS.get(name, ""))


def _size(value: Mapping[str, Any]) -> int:
    return len(json.dumps(value))


@pytest.mark.proves("local_application.what_follows_is_by_name")
@pytest.mark.parametrize(
    ("offer", "command"),
    [
        (JUDGE, "strategy judge"),
        (join(["alphalattice", "strategy", "judge", "mine"], shell()), "strategy judge"),
        ({"command": "alphalattice strategy judge <file>", "choose": ["file"]}, "strategy judge"),
        (
            {"mcp_tool": {"name": "run", "arguments": {"command": "strategy judge"}}},
            "strategy judge",
        ),
        (
            {"mcp_tool": {"name": "wait_task", "arguments": {"step": {"command": "road run"}}}},
            "road run",
        ),
        ({"mcp_tool": {"name": "serve_workspace", "arguments": {}}}, None),
        ({"operation": "NO_SUCH"}, None),
    ],
    ids=["request", "line", "template", "run", "wait", "a-tool", "unknown"],
)
def test_an_offer_is_told_by_the_command_it_runs(offer, command):
    assert command_of(offer) == command


@pytest.mark.proves("local_application.what_follows_is_by_name")
def test_the_offers_stand_by_name_each_command_told_once_in_its_cards_words():
    answer = {
        "status": "OK",
        "next_commands": {"judge": LINE, "again": LINE},
        "next_requests": {"judge": JUDGE},
        "data": {},
    }
    told = laid_out(answer, room=None, measure=_size)
    assert list(told["next_commands"]) == ["again", "judge"]
    assert told["next_gives"] == dict(sorted(CARDS.items()))
    assert list(told)[:4] == ["status", "next_commands", "next_requests", "next_gives"]
    assert laid_out(told, room=None, measure=_size) == told
    assert "next_gives" not in laid_out(answer, room=10, measure=_size)
    runs = answer | {"next_requests": {"wait": JUDGE, "packet": JUDGE}}
    for owed in ({**answer, "next_action": "COMPLETE_THE_GOAL"}, answer | {"data": OWES}, runs):
        assert list(laid_out(owed, room=None, measure=_size)["next_commands"]) == ["judge", "again"]
