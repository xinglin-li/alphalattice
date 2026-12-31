"""The one card of a command: its size, its order, and an example that its own command takes."""

from __future__ import annotations

import json
import re
import shlex
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from pydantic import ValidationError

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
from alphalattice.interface.local_application.questions import (
    question_asked_by,
    question_codes_for,
)

TEST_SOURCE = "src/alphalattice/interface/local_application/command_cards.py"

SAID: dict[str, dict[str, Any]] = runtime_json(REQUESTS_RESOURCE)["commands"]
SHORT_ID, SHORT_HASH = r"\b[0-9a-f]{8}-[0-9a-f]{3}\b", r"\bblake3:[0-9a-f]{12}\b"
"""An id and a hash as an answer prints them, read back whole before anything is sent."""
WHOLE_ID, WHOLE_HASH = str(UUID(int=1, version=4)), f"blake3:{'4' * 64}"
SHOWN = {name: row["example"] for name, row in SAID.items() if "example" in row}
CARDS = {
    name: (command_card(name), command_card(name, whole=True))
    for name in sorted(tool_lines.names())
}
TABLE = command_table()
CALLS = json.loads(Path(__file__).with_name("refused-calls.json").read_text(encoding="utf-8"))
ASKED = [tool_lines.asked(call) for call in CALLS]
TOLD = [command_cards.refused_form(name, given) for name, given in ASKED]
MADE = {name: command_cards.refused_form(name) for name in tool_lines.names() - SHOWN.keys()}
ANSWERED = 1_900
"""The most characters of a refusal's card, faults and call set right together."""
full_request_document()
"""The installed declarations, read once as the module loads: no case reads a file."""


@pytest.mark.proves("local_application.a_command_has_one_card")
def test_each_command_has_a_short_card_and_a_whole_one() -> None:
    """Both are within their room, in the one order, and name nothing the command does not take."""
    order = ["command", "does", "instead", "step_of", "same_as", "needs", "one_of", "often"]
    order += ["takes", "example", "only_in_a_terminal", "decides", "next", "more", "page", "whole"]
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
@pytest.mark.parametrize("part", [0, 1, 2, 3], ids=["one", "two", "three", "four"])
def test_an_example_is_a_call_its_command_takes(part: int, tmp_path: Path) -> None:
    """Each gives what its command needs and nothing else and is read by the command's own parser
    and its request's own schema, with nothing run; one that is not is named. A yes in it is a
    place for the person's own words."""
    broken = {name: why for name in [*SHOWN][part::4] if (why := _refused(name, tmp_path))}
    assert broken == {}


def _refused(name: str, scratch: Path) -> str:
    """Why a command would refuse its declared example; empty where it takes it."""
    if line := SHOWN[name].get("line"):  # a terminal's own, which names a file no call may
        return "" if read_line(shlex.split(line)[1:]) is not None else "the line does not parse"
    given, card = SHOWN[name]["fields"], CARDS[name][0]
    if card is None or "example" not in card:
        return "its card has no example"
    needed = card.get("needs", {})
    asked = {"person_confirmation"} & {
        key for key, one in needed.items() if isinstance(one, dict) and "question_id" in one
    }  # the Host's own question, which this very call brings
    if missing := needed.keys() - given.keys() - asked:
        return f"it lacks {sorted(missing)}"
    if (yes := given.get("person_confirmation")) and yes["words"] != command_cards.THEIR_WORDS:
        return "it says a yes for the person"
    if name in tool_lines.TERMINAL:
        return _unread(name, given, scratch)
    call = card["example"].get("run") or card["example"]["read"]
    if (call["command"], call.get("fields", {})) != (name, given):
        return "its card gives another call"
    return _unread(name, given, scratch)


def _unread(name: str, given: dict[str, Any], scratch: Path) -> str:
    """Why a call is not read as it is written, by the command's parser or its request."""
    own = tool_lines.fields_of(name)
    if unknown := tool_lines.unknown_fields(name, given):
        return f"it has no {unknown}"
    written = {
        key: json.dumps(value) if key in own and own[key].document else value
        for key, value in given.items()
    }
    if read_line(tool_lines.line_of(name, written, scratch)) is None:
        return "the line does not parse"
    whole = re.sub(SHORT_ID, WHOLE_ID, json.dumps(given))
    asked = json.loads(re.sub(SHORT_HASH, WHOLE_HASH, whole))
    asked.pop("person_confirmation", None)
    operations = TABLE["commands"].get(name, ())
    if not operations:
        return ""
    takes = [op for op in operations if asked.keys() <= {*TABLE["fields"][op]["allowed"]}]
    try:
        validate_request_document({"operation": takes[0], **asked})
    except (IndexError, ValidationError) as error:
        return str(error)
    return ""


@pytest.mark.proves("local_application.a_command_has_one_card")
@pytest.mark.parametrize("part", [0, 1, 2], ids=["one", "two", "three"])
def test_an_example_never_answers_a_question_the_host_has_not_asked(part: int) -> None:
    """A question of the Host's own is answered under the id it was put by, and the card says which
    call puts it; where that is the command's own call, the example is that call, with no answer.
    A network turned off answers none: it is the person's own word, said unasked."""
    for name in sorted(tool_lines.names())[part::3]:
        card, operations = command_cards.with_a_call(name) or {}, TABLE["commands"].get(name, ())
        call = next(iter(card.get("example", {}).values()), {})
        yes = call["fields"].get("person_confirmation", {}) if "fields" in call else {}
        unasked = name == "network set" and call["fields"]["network_enabled"] is False
        codes = [code for one in operations for code in question_codes_for(one)]
        assert (
            bool(codes and yes and not unasked)
            is ("question_code" in yes)
            is ("question_id" in yes)
        ), name
        asks = {one for code in codes for one in question_asked_by(code)}
        assert unasked or not (yes and asks & {*operations}), name
        if codes and "person_confirmation" in card.get("needs", {}):
            told = card["needs"]["person_confirmation"]["question_id"]
            by = [one for one, does in TABLE["commands"].items() if asks & {*does}]
            assert ("this call" in told) is bool(asks & {*operations}), name
            assert "this call" in told or all(f"`{one}`" in told for one in by), name


@pytest.mark.proves("local_application.a_command_has_one_card")
def test_the_example_that_sets_a_limit_sets_the_one_asked_for() -> None:
    assert len(SHOWN["strategy set-limit"]["fields"]) == 1


@pytest.mark.proves("local_application.a_refused_form_is_answered_with_its_card")
def test_a_call_once_refused_passes_or_its_answer_holds_one_that_does(tmp_path: Path) -> None:
    """Forty-one calls that agents wrote and were refused. The one that names no command is told
    of the commands on the same object. No answer repeats what the person said or says their yes."""
    passed, answered = [], []
    for at, ((name, given), told) in enumerate(zip(ASKED, TOLD, strict=True), 1):
        if name not in tool_lines.names():
            assert "preparation plan" in command_cards.commands_beside(name), at
            continue
        if "fields" not in told:
            assert not _unread(name, tool_lines.settled(name, given), tmp_path), at
            passed.append(at)
            continue
        example = told["card"]["example"]
        shown = (example.get("run") or example["read"]).get("fields", {})
        assert not _unread(name, shown, tmp_path), at
        right = told.get("set_right", {})
        fields = (right.get("run") or right.get("read") or {}).get("fields", {})
        assert fields.get("decision_answer", "<a place>").startswith("<"), at
        assert fields.get("person_confirmation", {"words": command_cards.THEIR_WORDS})["words"] == (
            command_cards.THEIR_WORDS
        ), at
        assert command_cards.card_size(told) <= ANSWERED, at
        answered.append(at)
    assert (len(passed), len(answered)) == (16, 24)


@pytest.mark.proves("local_application.a_refused_form_is_answered_with_its_card")
def test_a_command_with_no_example_of_its_own_is_answered_with_one_that_passes(
    tmp_path: Path,
) -> None:
    """It is made from what the request declares, and stands only where a call of it passes."""
    broken = {}
    for name, told in MADE.items():
        example = told["card"].get("example", {})
        call = example.get("run") or example.get("read")
        given = (call or {}).get("fields")
        if given and (why := _unread(name, given, tmp_path)):
            broken[name] = why
    assert broken == {}


@pytest.mark.proves("local_application.a_refused_form_is_answered_with_its_card")
def test_a_call_with_one_meaning_is_read_by_it_and_one_with_two_is_not() -> None:
    """A name with its dashes, a list as one text and a file by its path are read; a yes, a plain
    question put where SQL goes and a file only the caller can read are not."""
    read = tool_lines.settled
    assert read("data fetch", {"symbols": "SPY,QQQ"}) == {"companies": ["SPY", "QQQ"]}
    assert (
        read("strategy judge", {"strategy_file": "strategies/calm.py"})["strategy_file"] == "calm"
    )
    assert read("strategy judge", {"strategy-idea": "calm names lead"}) == {
        "strategy_idea": "calm names lead"
    }
    assert read("data fetch", {"companies": "Coca-Cola"}) == {"companies": "Coca-Cola"}
    for name, given in (
        ("data ask", {"question": "which are the ten largest"}),
        ("goal open", {"file": "goal.yaml"}),
        ("decision answer", {"decision_id": SHOWN["task show"]["fields"]["task_id"], "yes": "yes"}),
    ):
        assert read(name, given) == given
