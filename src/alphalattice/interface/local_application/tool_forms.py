"""What the server's tools take and give, from the declarations their requests and answers have.

A tool's output schema names what its answer holds: each field with its type, and the figures of a
question with their units. `status` alone is required and nothing is forbidden, since a long answer
goes out bounded, with its parts by name. A field with nothing in it is left out of an answer.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any, Final

from alphalattice.interface.local_application import answer_heads, answers
from alphalattice.interface.local_application.cli_contract import command_table, join, shell
from alphalattice.interface.local_application.cli_invocation import command_prefix
from alphalattice.interface.local_application.cli_profile import ROOT_COMMANDS
from alphalattice.interface.local_application.questions import question_codes_for
from alphalattice.interface.local_application.tool_lines import (
    call_named,
    effect_of,
    fields_of,
    line_of,
    local_row,
    names,
    only_terminal,
)

_SENTENCE: Final = re.compile(r"(?<=[.!?]) (?=[A-Z])")
_CHECKED_HERE: Final = frozenset(
    {
        *(
            "title",
            "default",
            "$defs",
            "oneOf",
            "minLength",
            "maxLength",
            "minItems",
            "maxItems",
            "maxProperties",
            "additionalProperties",
        ),
        *("pattern", "format", "exclusiveMinimum", "minimum", "maximum"),
    }
)
_GIVEN_WHOLE: Final = frozenset({"step"})
"""What an agent takes from an answer as it stands: its own fields are checked here, not listed."""
_BY_AN_ANSWER: Final = frozenset({"port", "resident", "no_resident"})
"""How a refused start says to start again: its own call gives them, and no list names them."""
_FIGURE: Final = re.compile(r"`(\w+)` \((fraction|ratio|usd|count|years)\)")
_EVERY: Final = frozenset({"status", "error_info", "read_request", "next_requests", "network_use"})
"""What any answer may hold beside its own, which no tool says of itself."""
_ASKED_AS: Final = "question"
_RELAYED: Final = frozenset(
    {
        *("person_confirmation", "person_question_code", "person_asked", "question_id"),
        *("person_repeat", "person_said", "asked"),
    }
)
"""The options by which a line relays the person's answer; a call gives them as one document."""
_ANY: Final = frozenset(
    {"workspace", "view", "request_timeout", "goal", "list_next", "next_from", "notify"}
)
"""What any command takes, for how its line prints or where it goes; a call needs none of them."""


def output_schema(operation: str | None) -> dict[str, Any]:
    """The schema of what a tool gives: its operation's own answer, or for a tool that gives many
    commands' answers, what each of them holds."""
    own = {"next_requests": {"type": "object"}} if operation is None else _own(operation)
    return {
        "type": "object",
        "properties": {"status": {"type": "string"}, **own},
        "required": ["status"],
    }


def _own(operation: str) -> dict[str, Any]:
    """An operation's own part of its answer: under `summary` the facts of its command's head,
    where the command has one; else the fields every answer of it holds; else each it may hold."""
    fields = _fields(operation)
    commands = command_table()["commands"].items()
    words = next((said for said, sent in commands if operation in sent), "")
    if head := answer_heads.HEADS.get(tuple(words.split())):
        facts = {path.partition(".")[0] for path in head.facts}
        held = {name: one for name, one in fields.items() if name in facts}
        return {"summary": {"type": "object", "properties": held}}
    always = {name for name, one in fields.items() if "null" not in one.get("type", ())}
    return {
        name: {**one, "type": _one_type(one["type"])} if "type" in one else one
        for name, one in fields.items()
        if not always or name in always
    }


def _one_type(kinds: str | list[str]) -> str | list[str]:
    """A top field's types without null: an answer leaves out a top field with nothing in it."""
    left = [kinds] if isinstance(kinds, str) else [kind for kind in kinds if kind != "null"]
    return left[0] if len(left) == 1 else left


def _fields(operation: str) -> dict[str, Any]:
    model = answers.ANSWERS.get(operation)
    if model is None:
        return {}
    schema = model.model_json_schema()
    held = schema.get("$defs", {})

    def options(node: Mapping[str, Any]) -> list[Mapping[str, Any]]:
        if "$ref" in node:
            return options(held[str(node["$ref"]).rpartition("/")[2]])
        return (
            [one for part in node["anyOf"] for one in options(part)] if "anyOf" in node else [node]
        )

    found = {}
    for name, node in (schema.get("properties") or {}).items():
        if name in _EVERY:
            continue
        kinds = sorted({str(one["type"]) for one in options(node) if "type" in one})
        if node.get("default", "") is None and "null" not in kinds:
            kinds.append("null")
        said = _units(str(node.get("description", "")))
        kind = {"type": kinds[0] if len(kinds) == 1 else kinds} if kinds else {}
        found[name] = {**kind, **({"description": said} if said else {})}
    return found


def _units(words: str) -> str:
    """The figures a field holds, by their units."""
    by_unit: dict[str, list[str]] = {}
    for figure, unit in dict(_FIGURE.findall(words)).items():
        by_unit.setdefault(unit, []).append(figure)
    return "; ".join(f"{unit}: {', '.join(held)}" for unit, held in by_unit.items())


def input_schema(schema: Mapping[str, Any]) -> dict[str, Any]:
    """An input schema as an app's list shows it: each field's type or choices and its first
    sentence, in the first form it may take. The limits it leaves out are checked here, and refused
    by name."""
    held = schema.get("$defs", {})

    def plain(node: Any, *, named: bool = False) -> Any:
        if isinstance(node, list):
            return [plain(one) for one in node]
        if not isinstance(node, Mapping):
            return node
        if not named and (first := node.get("$ref") or node.get("anyOf")):
            form = held[first.rpartition("/")[2]] if isinstance(first, str) else first[0]
            node = {**{k: v for k, v in node.items() if k not in ("$ref", "anyOf")}, **form}
        told = {
            key: plain(value, named=key == "properties")
            for key, value in node.items()
            if key not in _BY_AN_ANSWER
            and (named or not (key in _CHECKED_HERE or (key == "type" and "enum" in node)))
        }
        for given in _GIVEN_WHOLE & told.keys() if named else ():
            told[given] = {key: told[given][key] for key in ("type", "description")}
        if not named and isinstance(words := told.get("description"), str):
            told["description"] = _SENTENCE.split(" ".join(words.split()))[0].rstrip(".")
        return told

    listed: dict[str, Any] = plain(schema)
    if not listed.get("required"):
        listed.pop("required", None)
    return listed


_PLACES: Final[Mapping[str, str]] = {
    "words": "<their words>",
    _ASKED_AS: "<the one-line question as you asked it>",
}
"""How a call names what it still wants, where the field's own name does not say it."""

_GOAL: Final[Mapping[str, Any]] = {
    "title": "<what it is, in a few words>",
    "objective": "<what is to be found out>",
    "kind": "RESEARCH",
    "criteria": [{"criterion_id": "answered", "text": "<what must stand when it is done>"}],
    "deliverables": [
        {"deliverable_id": "result", "kind": "RESULT", "description": "<what is handed over>"}
    ],
    "research": {
        "purpose": "NEW_RESEARCH",
        "comparison_design": "<what the result is compared with>",
        "required_stages": ["ALPHA"],
    },
}
"""A goal as `goal open` takes it, for the example a lookup of that command gives."""


def described(name: str) -> dict[str, Any] | None:
    """One command for the call that takes it: its fields, what comes back and one example. None
    for words that are no command."""
    if name not in names():
        return None
    table = command_table()
    operations = table["commands"].get(name, ())
    row = local_row(name)
    takes: dict[str, Any] = {}
    for field, one in fields_of(name).items():
        if field in _ANY:
            continue
        kind = (
            "true"
            if one.switch
            else "list"
            if one.many or one.repeated
            else "document"
            if one.document
            else ""
        )
        takes[field] = {
            **({"type": kind} if kind else {}),
            **({"required": True} if one.required else {}),
            **({"one_of": [*one.choices]} if one.choices else {}),
            **({"about": one.words} if one.words else {}),
        }
    decided = any(op in table["person_only"] for op in operations)
    person = decided or bool(row and row.asks)
    if takes.keys() & _RELAYED:
        codes = [code for op in operations for code in question_codes_for(op)]
        coded = "question_id" in takes  # else it takes the words and their question alone
        takes = {field: one for field, one in takes.items() if field not in _RELAYED}
        takes["person_confirmation"] = _confirmation(codes, required=decided, coded=coded)
    return {
        "status": "FOUND",
        "command": name,
        "does": " Or: ".join(table["purposes"][op] for op in operations)
        or (
            row.purpose if row else ROOT_COMMANDS.get(name) or ROOT_COMMANDS[name.partition(" ")[0]]
        ),
        "leaves": effect_of(name),
        "decides": "the person" if person else "you",
        "takes": takes,
        "gives": {
            field: one.get("type", "any") for op in operations for field, one in _fields(op).items()
        },
        **_way(name, _needed(name)),
    }


def _needed(name: str) -> dict[str, Any]:
    """The fields a command cannot be sent without, None where one is still to give."""
    if name == "network set":  # the one that asks nothing first; an offer gives the other whole
        return {"network_enabled": False, "person_confirmation": {"words": None}}
    table, own = command_table(), fields_of(name)
    operations = table["commands"].get(name, ())
    needed: dict[str, Any] = {field: None for field, one in own.items() if one.required}
    if own.keys() & _RELAYED and any(op in table["person_only"] for op in operations):
        codes = [code for op in operations for code in question_codes_for(op)]
        only = codes[0] if len(codes) == 1 else None
        asked = {"question_code": only} if codes else {_ASKED_AS: None}
        needed["person_confirmation"] = {"words": None, **asked}
    if name == "goal open":
        needed["goal_declaration"] = {**_GOAL}
    return needed


def sent_here(name: str) -> dict[str, Any]:
    """The call that sends a command from an app: its tool with `command` and `fields`, each value
    still to give named in its place; or why only a terminal sends it."""
    if (why := only_terminal(name, {})) is not None:
        return {"only_in_a_terminal": why}

    def placed(field: str, value: Any) -> Any:
        if isinstance(value, Mapping):
            return {key: placed(key, part) for key, part in value.items()}
        return _PLACES.get(field, f"<{field}>") if value is None else value

    fields = {key: placed(key, value) for key, value in _needed(name).items()}
    tool = "read" if effect_of(name) == "reads" else "run"
    return {"example": {tool: {"command": name, **({"fields": fields} if fields else {})}}}


def _way(name: str, needed: dict[str, Any]) -> dict[str, Any]:
    """The call that sends a command, or why only a terminal can and the line to type there."""
    if (why := only_terminal(name, {})) is None:
        return {"example": call_named(name, needed)}
    line = line_of(name, {field: f"<{field}>" for field in needed}, None)
    return {"only_in_a_terminal": why, "next_command": join([*command_prefix(), *line], shell())}


def _confirmation(codes: list[str], *, required: bool, coded: bool) -> dict[str, Any]:
    """The person's answer as a call relays it, for the decisions that are theirs."""
    issued = {
        "question_id": "the id of the question an answer offered, where it gave one",
        "nonce": "only for a next yes to a decision already made, as its refusal named it",
    }
    return {
        "type": "document",
        **({"required": True} if required else {}),
        "about": "The person's own answer to the question you asked them, relayed whole. An answer "
        "that asks them gives the call that relays it.",
        "holds": {
            "words": "their answer, in their own words",
            **({"question_code": {"one_of": codes}} if codes else {}),
            _ASKED_AS: "the one-line question as you asked it"
            + (", in place of a code" if codes else ""),
            **(issued if coded else {}),
        },
    }
