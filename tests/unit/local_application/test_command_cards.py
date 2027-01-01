"""The one card of a command: its size, its order, and an example that its own command takes."""

from __future__ import annotations

import json
import re
import shlex
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from pydantic import ValidationError

from alphalattice.capabilities.domain_contracts.project_layout import runtime_json
from alphalattice.capabilities.domain_contracts.runtime_resources import REQUESTS_RESOURCE
from alphalattice.interface.local_application import command_cards, tool_lines
from alphalattice.interface.local_application.cli import command_parser, read_line
from alphalattice.interface.local_application.cli_contract import (
    agent_surface_manifest,
    command_table,
    join,
    worded,
)
from alphalattice.interface.local_application.command_cards import command_card
from alphalattice.interface.local_application.portfolio_research import (
    full_request_document,
    validate_request_document,
)
from alphalattice.interface.local_application.questions import (
    question_asked_by,
    question_codes_for,
)
from alphalattice.interface.local_application.request_offers import STAND_IN

TEST_SOURCE = "src/alphalattice/interface/local_application/command_cards.py"

SAID: dict[str, dict[str, Any]] = runtime_json(REQUESTS_RESOURCE)["commands"]
SHORT_ID, SHORT_HASH = r"\b[0-9a-f]{8}-[0-9a-f]{3}\b", r"\bblake3:[0-9a-f]{12}\b"
"""An id and a hash as an answer prints them, read back whole before anything is sent."""
CHOICES = r'"<(\w+)(?: or [^<>]+)?>"'
"""A place that lists what may be chosen or is one word, which is filled with the first word."""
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
agent_surface_manifest()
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
    place for the person's own words, and a choice of theirs one that lists what they may choose."""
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
    whole = re.sub(SHORT_ID, WHOLE_ID, re.sub(CHOICES, r'"\1"', json.dumps(given)))
    asked = json.loads(re.sub(SHORT_HASH, WHOLE_HASH, whole))
    asked.pop("person_confirmation", None)
    asked.pop("workspace", None)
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


def _at(value: Any, path: Sequence[str]) -> list[Any]:
    """What stands at a path of an example, in each member of a list it goes through."""
    if isinstance(value, list):
        return [found for one in value for found in _at(one, path)]
    if not path:
        return [value]
    return _at(value[path[0]], path[1:]) if isinstance(value, dict) and path[0] in value else []


@pytest.mark.proves("local_application.a_command_has_one_card")
def test_an_example_has_a_place_where_somebody_speaks() -> None:
    """What somebody did, saw, said or decided is a place to fill, in each declared example and in
    each one made for a command that has none."""
    made = {name: told["card"].get("example", {}) for name, told in MADE.items()}
    calls = {
        name: call for name, one in made.items() for call in one.values() if isinstance(call, dict)
    }
    fields = {name: row.get("fields", {}) for name, row in (*SHOWN.items(), *calls.items())}
    assert SHOWN["bundle submit"]["fields"]["agent_answer"]["findings"], "none is a finding too"
    said = {
        (name, path): [one for one in _at(given, path.split(".")) if not STAND_IN.fullmatch(one)]
        for name, given in fields.items()
        for path in command_cards.PLACES
    }
    assert {at: words for at, words in said.items() if words} == {}


@pytest.mark.proves("local_application.a_command_has_one_card")
def test_every_field_that_is_the_persons_own_is_known_as_a_place() -> None:
    """A field described as their words or their choice, so a new one is not forgotten."""
    theirs = re.compile(
        r"^The person's (?:own )?(?:words?|sentence|choice)|as they typed|researcher's words"
    )
    named = {key for key, about in TABLE["descriptions"].items() if theirs.search(str(about))}
    assert named and named <= {path.partition(".")[0] for path in command_cards.PLACES}


@pytest.mark.proves("local_application.a_command_has_one_card")
def test_a_place_says_where_its_words_come_from() -> None:
    asked = SHOWN["storage confirm"]["fields"]["person_confirmation"]["question"]
    judged, reason = (SHOWN[one]["fields"] for one in ("record judge", "goal abandon"))
    assert "ask_now" in asked and "their" in reason["change_reason"]
    assert all(one in judged["record_word"] for one in ("adopted", "redo", "dropped", "they said"))


@pytest.mark.proves("local_application.a_command_has_one_card")
def test_the_example_that_sets_a_limit_sets_the_one_asked_for() -> None:
    assert len(SHOWN["strategy set-limit"]["fields"]) == 1


@pytest.mark.proves("local_application.a_refused_form_is_answered_with_its_card")
def test_a_call_once_refused_passes_or_its_answer_holds_one_that_does(tmp_path: Path) -> None:
    """Forty-one calls that agents wrote and were refused. The one that names no command is told
    of the commands on the same object. No answer repeats what the person said or says their yes."""
    assert command_cards.refused_form("strategy show", {"view": "full"}) == (
        command_cards.refused_form("strategy show", {})
    )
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
@pytest.mark.parametrize(
    ("old", "replacement", "arguments", "fields"),
    [
        ("model judge", "strategy judge", "foresight", {"strategy_file": "models/foresight.py"}),
        ("committee verdict", "committee submit", "--role CRO", {"committee_role": "CRO"}),
        (
            "evidence refresh",
            "bundle prepare",
            "",
            {"agent_role": "ANALYST", "bundle_directory": None},
        ),
        ("review request", "bundle prepare", "", {"agent_role": "CRO", "bundle_directory": None}),
        ("storage pin", "storage show", "", {}),
        ("storage rebuild", "storage show", "", {}),
        ("goal schema", "schema show", "", {"operation_name": ["goal"]}),
        (
            "operation list",
            "schema show",
            "--schema-operation STATUS",
            {"operation_name": ["STATUS"]},
        ),
        (
            "operation list",
            "strategy-book controls",
            "--package=example",
            {"strategy_package_id": "example"},
        ),
    ],
    ids=[
        "model",
        "committee",
        "refresh",
        "review",
        "pin",
        "rebuild",
        "goal-schema",
        "operation-list",
        "operation-package",
    ],
)
def test_a_retired_command_is_refused_with_a_callable_replacement(
    old: str,
    replacement: str,
    arguments: str,
    fields: dict[str, Any],
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    """An old public name cannot parse, and the refusal's example uses the surviving form."""
    selected = old in {"operation list", "model judge"}
    prefix = ["--workspace", str(tmp_path / "named workspace")] if selected else []
    line = [*prefix, *shlex.split(f"{old} {arguments}")]
    with pytest.raises(SystemExit, match=r"^1$"):
        command_parser().parse_args(line)
    refused = json.loads(capsys.readouterr().out)
    assert refused["status"] == "REFUSED"
    assert refused["failure_code"] == "local_client.usage_invalid"
    card = refused["card"]
    assert card["command"] == replacement
    example = card["example"]
    call = example.get("run") or example["read"]
    example_fields = call.get("fields", {})
    assert not _unread(replacement, example_fields, tmp_path)
    if "agent_role" in fields:
        assert example_fields["agent_role"] == fields["agent_role"]
        assert str(worded("local_client.bundle_preparation_after_retirement")) in refused["detail"]
    expected = {**fields, **({"workspace": prefix[-1]} if prefix else {})}
    wanted = tool_lines.call_named(replacement, expected)
    if selected:
        assert example_fields == expected
        assert refused["next_requests"]["replacement"] == wanted
        printed_fields = (
            {**expected, "strategy_file": [expected["strategy_file"]]}
            if old == "model judge"
            else expected
        )
        for printed in (refused["next_commands"]["correct"], example["line"]):
            assert tool_lines.as_call(printed, tool_lines.Door()) == tool_lines.call_named(
                replacement, printed_fields
            )
    saved = tool_lines.as_call(join(["alphalattice", *line], "posix"), tool_lines.Door())
    assert saved == wanted


@pytest.mark.proves("local_application.a_refused_form_is_answered_with_its_card")
def test_a_call_with_one_meaning_is_read_by_it_and_one_with_two_is_not() -> None:
    """A name with its dashes, a list as one text and a file by its path are read; a yes, a plain
    question put where SQL goes and a file only the caller can read are not."""
    read = tool_lines.settled
    assert read("data fetch", {"symbols": "SPY,QQQ"}) == {"companies": ["SPY", "QQQ"]}
    # what may be left out is known by its own words, never by another command's name for its own
    assert read("strategy check", {"strategy_file": "calm.py"}) == {"plugin_name": "calm.py"}
    assert read("goal take", {"goal_id": "one"}) == {"goal_id": "one"}
    assert (
        read("strategy judge", {"strategy_file": "strategies/calm.py"})["strategy_file"]
        == "strategies/calm.py"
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
