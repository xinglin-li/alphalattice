"""The one card of a command: its size, its order, and an example that its own command takes."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from alphalattice.capabilities.domain_contracts.project_layout import runtime_json
from alphalattice.capabilities.domain_contracts.runtime_resources import REQUESTS_RESOURCE
from alphalattice.interface.local_application import command_cards, tool_lines
from alphalattice.interface.local_application.cli import read_line
from alphalattice.interface.local_application.cli_contract import command_table
from alphalattice.interface.local_application.command_cards import command_card
from alphalattice.interface.local_application.portfolio_research import (
    full_request_document,
    validate_request_document,
)

TEST_SOURCE = "src/alphalattice/interface/local_application/command_cards.py"

SAID: dict[str, dict[str, Any]] = runtime_json(REQUESTS_RESOURCE)["commands"]
SHORT_ID = "01a2bfb2-020"
"""An id as an answer prints it, which the client reads back whole before it sends anything."""
WHOLE_ID = str(UUID(int=1, version=4))
SHOWN = {name: row["example"]["fields"] for name, row in SAID.items() if "example" in row}
CARDS = {
    name: (command_card(name), command_card(name, whole=True))
    for name in sorted(tool_lines.names())
}
TABLE = command_table()
full_request_document()
"""The installed declarations, read once as the module loads: no case reads a file."""


@pytest.mark.proves("local_application.a_command_has_one_card")
def test_each_command_has_a_short_card_and_a_whole_one() -> None:
    """Both are within their room, in the one order, and name nothing the command does not take."""
    order = ["command", "does", "instead", "needs", "often", "takes", "example"]
    order += ["only_in_a_terminal", "decides", "next", "more", "page", "whole"]
    for name, (short, whole) in CARDS.items():
        assert short is not None and whole is not None
        assert command_cards.card_size(short) <= command_cards.CARD_SHORT, name
        assert command_cards.card_size(whole) <= command_cards.CARD_WHOLE, name
        for card in (short, whole):
            assert [*card] == [part for part in order if part in card], name
            assert card["does"], name
        takes = tool_lines.fields_of(name).keys() | {"person_confirmation"}
        told = whole.get("needs", {}) | whole.get("often", {}) | whole.get("takes", {})
        assert told.keys() <= takes, name
        assert all(told.values()), (name, [key for key, words in told.items() if not words])
        assert short["whole"] == f"schema show {name}"
    assert command_card("find my imaginary command") is None


@pytest.mark.proves("local_application.a_command_has_one_card")
@pytest.mark.parametrize("name", sorted(SHOWN), ids=str)
def test_an_example_is_a_call_its_command_takes(name: str, tmp_path: Path) -> None:
    """It gives what the command needs and nothing else, its line is read by the command's own
    parser and its request by the operation's own schema; nothing is run. A yes in it is a place
    for the person's own words, which the client binds to its question as it sends them."""
    given = SHOWN[name]
    card, _ = CARDS[name]
    assert card is not None and "example" in card
    assert card.get("needs", {}).keys() <= given.keys()
    own = tool_lines.fields_of(name)
    assert not tool_lines.unknown_fields(name, given)
    written = {
        key: json.dumps(value) if key in own and own[key].document else value
        for key, value in given.items()
    }
    assert read_line(tool_lines.line_of(name, written, tmp_path)) is not None
    if name in tool_lines.TERMINAL:
        return
    call = card["example"].get("run") or card["example"]["read"]
    assert call["command"] == name and call.get("fields", {}) == given
    if yes := given.get("person_confirmation"):
        assert yes["words"] == command_cards.THEIR_WORDS
    asked = json.loads(json.dumps(given).replace(SHORT_ID, WHOLE_ID))
    asked.pop("person_confirmation", None)
    takers = [
        operation
        for operation in TABLE["commands"].get(name, ())
        if asked.keys() <= {*TABLE["fields"][operation]["allowed"]}
    ]
    if TABLE["commands"].get(name):
        assert takers, name
        validate_request_document({"operation": takers[0], **asked})
