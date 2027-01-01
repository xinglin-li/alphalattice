"""Compact displays of declared command fields and one example."""

from __future__ import annotations

import argparse
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any, Final, NamedTuple
from uuid import UUID

from alphalattice.capabilities.domain_contracts.runtime_resources import json_file
from alphalattice.interface.local_application.cli_contract import command_table
from alphalattice.kernel.identity import blake3_digest

COMMON_FIELDS: Final = frozenset(
    {"workspace", "view", "request_timeout", "goal", "list_next", "next_from", "notify"}
)

WITHHELD: Final = frozenset(
    {"output", "declaration", "data_root", "from_answer", "choices", "format", "lang", "help"}
)
"""What a line takes and no call does. Each but the last three names a file the line reads or writes
wherever the caller says, and this server runs outside the caller's own sandbox."""
_NEEDED: Final = "required unless --from supplies it; "
"""How a line says that a field is required, whose `--from` no call has."""
_EXAMPLE_ID: Final = str(UUID(int=1, version=4))
_EXAMPLE_DATE: Final = "2026-01-02"
_EXAMPLE_HASH: Final = blake3_digest(b"illustrative command form")
_PATTERN_EXAMPLES: Final = (
    _EXAMPLE_ID,
    _EXAMPLE_DATE,
    _EXAMPLE_HASH,
    "0" * 32,
    "FIND-EXAMPLE",
    f"goal:{_EXAMPLE_ID}",
    "decline",
    "example-session",
)
_NOTE: Final = {
    "hypothesis": "The signal predicts next-session returns.",
    "method": "Compare paired out-of-sample sessions.",
    "conclusion": "The comparison is inconclusive.",
    "lessons": ["Keep the comparison on the same sessions."],
}
_CRITERION: Final = "paired-comparison"
# Free-form mappings at the command boundary have their contents read by the operation owner.
# These examples use synthetic selectors. They are illustrations, never offered requests.
_CHOICES_SHOWN: Final = 12
_ABOUT_A_PLACE: Final = 90
_EXAMPLE_FIELDS: Final[dict[str, Any]] = {
    "operation_name": "experience record",
    "review_subject": f"goal:{_EXAMPLE_ID}",
    "review_verdict": "inconclusive",
    "review_note": _NOTE,
    "experience_statement": "SELECT 1 AS sample",
    "sql": "SELECT 1 AS sample",
    "bundle_directory": "output/review/analyst-u01",
    "bundle_root": "output/review",
    "filing_quotes": {"FILING-1": "Risk Factors"},
    "filing_question": {
        "phrases": ["material weakness"],
        "filed_from": _EXAMPLE_DATE,
        "filed_to": "2026-03-31",
    },
    "agent_answer": {"findings": [], "notes": "The material held no supported finding."},
    "event": {
        "event_kind": "REPORT_CHECKED",
        "producer_id": "example-client",
        "producer_session": "example-session",
        "producer_sequence": 1,
        "occurred_at": f"{_EXAMPLE_DATE}T15:00:00Z",
        "summary": "Checked the report.",
    },
    "goal_declaration": {
        "kind": "OPERATIONS",
        "title": "Compare both saved results",
        "objective": "Check that the comparison uses matching sessions.",
        "criteria": [{"criterion_id": _CRITERION, "text": "Both results cover the same sessions."}],
    },
    "goal_reference": {
        "reference_id": "study-result",
        "label": "Saved study summary",
        "stage": "FACTOR_FOUNDATION",
        "request": {"operation": "EXPERIMENT_SUMMARY", "task_id": _EXAMPLE_ID},
    },
    "goal_statement": {
        "statement_id": "same-sessions",
        "kind": "HYPOTHESIS",
        "attribution": "Research lead",
        "text": "The two results cover the same sessions.",
        "disposition": "OPEN",
    },
    "goal_submission": {
        "outcome": "NOT_ACHIEVED",
        "summary": "The shared sessions could not be established.",
        "criteria": [{"criterion_id": _CRITERION, "answer": "NOT_ASSESSED"}],
    },
    "spec": {"strategy_package_id": "SYNTHETIC_SINGLE_BOOK", "top_k": 2},
    "risk_report_hash": _EXAMPLE_HASH,
    "upgrade_set_hash": _EXAMPLE_HASH,
}


class Field(NamedTuple):
    """One field a command takes, as its own parser has it."""

    option: str
    """What the line writes before it; empty for the one it writes alone."""
    switch: bool = False
    many: bool = False
    repeated: bool = False
    """Whether the line gives several values by saying the option again for each."""
    document: bool = False
    """Whether it is a document, which the line takes from `--file`."""
    words: str = ""
    required: bool = False
    choices: tuple[str, ...] = ()


def _verbs(parser: argparse.ArgumentParser) -> list[argparse._SubParsersAction[Any]]:
    """What a parser's next word chooses among."""
    return [one for one in parser._actions if isinstance(one, argparse._SubParsersAction)]


def command_parsers(parser: argparse.ArgumentParser) -> Iterator[argparse.ArgumentParser]:
    """Each command's own parser: an object's actions, and an object that runs without one."""
    for action in _verbs(parser):
        for child in action.choices.values():
            verbs = _verbs(child)
            if not any(one.required for one in verbs):
                yield child
            if verbs:
                yield from command_parsers(child)


def parser_of(parser: argparse.ArgumentParser, name: str) -> argparse.ArgumentParser | None:
    """The one of `command_parsers` that has this name, found by its words."""
    prog = f"{parser.prog} {name}"
    for word in name.split(" "):
        found = [one.choices[word] for one in _verbs(parser) if word in one.choices]
        if not found:
            return None
        parser = found[0]
    runs = not any(one.required for one in _verbs(parser))
    return parser if runs and parser.prog == prog else None


class Grammar(NamedTuple):
    """How a line is read: the parser of the commands named, or of all, and a line's fields."""

    parser: Callable[[frozenset[str] | None], argparse.ArgumentParser]
    read_line: Callable[[Sequence[str]], dict[str, Any] | None]


_DECLARED: Final[list[Grammar]] = []


def declare_grammar(
    parser: Callable[[frozenset[str] | None], argparse.ArgumentParser],
    read_line: Callable[[Sequence[str]], dict[str, Any] | None],
) -> None:
    """Say how a line is read. The command line says it as it loads, so that what a command takes
    is known to whoever answers for it without the command line importing its own readers."""
    _DECLARED[:] = [Grammar(parser, read_line)]


def grammar() -> Grammar:
    """The grammar the command line declared as it loaded."""
    assert _DECLARED, "load alphalattice.interface.local_application.cli first"
    return _DECLARED[0]


def fields_of(name: str, own: argparse.ArgumentParser | None) -> dict[str, Field]:
    """What a command takes, by the names its request has them under; none for no command."""
    if own is None:
        return {}
    table = command_table()
    documents = [
        field
        for field in table["primary"]
        if any(field in table["fields"][op]["allowed"] for op in table["commands"].get(name, ()))
    ]
    found: dict[str, Field] = {}
    for action in own._actions:
        if action.dest in WITHHELD or action.dest.startswith("_sql_"):
            continue
        if action.help is argparse.SUPPRESS and action.dest in found:
            continue  # a released flag that still reads; the field is told by its present place
        said = "" if action.help in (None, argparse.SUPPRESS) else str(action.help)
        if action.dest == "primary_file":
            alone = len(documents) == 1 and action.required
            found |= {
                one: Field("--file", document=True, words=said, required=alone) for one in documents
            }
            continue
        option = next((one for one in action.option_strings if one.startswith("--")), "")
        many = isinstance(action.nargs, int | str) and str(action.nargs) in "*+"
        needed = said.startswith(_NEEDED)
        found[action.dest] = Field(
            option,
            action.nargs == 0,
            many,
            isinstance(action, argparse._AppendAction),
            words=said.removeprefix(_NEEDED),
            required=action.required or needed,
            choices=tuple(str(one) for one in action.choices or ()),
        )
    return found


def _example_value(node: Mapping[str, Any], definitions: Mapping[str, Any], depth: int = 0) -> Any:
    """Fill a request shape from its declared types, using one branch of alternatives."""
    if depth == 5:
        return None
    if ref := node.get("$ref"):
        return _example_value(definitions[ref.rsplit("/", 1)[-1]], definitions, depth)
    if "const" in node:
        return node["const"]
    if values := node.get("enum"):
        return values[0]
    if alternatives := node.get("anyOf") or node.get("oneOf"):
        form: Mapping[str, Any] = next(
            (form for form in alternatives if form.get("type") != "null"), {}
        )
        return _example_value(form, definitions, depth)
    kind = node.get("type")
    if kind == "object" or "properties" in node:
        properties = node.get("properties", {})
        return {
            name: _example_value(properties[name], definitions, depth + 1)
            for name in node.get("required", ())
            if name in properties
        }
    if kind == "array":
        return [
            _example_value(node.get("items", {}), definitions, depth + 1)
            for _ in range(min(int(node.get("minItems", 1)), 4))
        ]
    if kind in {"integer", "number"}:
        return node.get("minimum", node.get("exclusiveMinimum", 0) + 1)
    if kind == "boolean":
        return True
    if pattern := node.get("pattern"):
        return next(
            (sample for sample in _PATTERN_EXAMPLES if re.fullmatch(pattern, sample)), "example"
        )
    return {
        "uuid": _EXAMPLE_ID,
        "date": _EXAMPLE_DATE,
        "date-time": f"{_EXAMPLE_DATE}T00:00:00Z",
    }.get(str(node.get("format", "")), "example")


def _document_example(name: str) -> dict[str, Any]:
    """Read the sample declarations the catalogue publishes as document text."""
    sample: dict[str, Any] = json_file(Path(__file__).with_name("command-document-examples.json"))
    return dict(sample[name])


def ways_of(name: str, fields: Mapping[str, Field]) -> list[set[str]]:
    """The fields each way to call a command needs, as its parser and its operations say."""
    table = command_table()
    always = {key for key, field in fields.items() if field.required}
    ways = [
        always | (fields.keys() & {*table["fields"][op]["required"], *group})
        for op in table["commands"].get(name, ())
        for group in table["alternatives"].get(op, [()])
    ]
    return ways or [always]


def required_of(name: str, fields: Mapping[str, Field]) -> list[str]:
    """The fields every way to call a command needs."""
    every = set.intersection(*ways_of(name, fields))
    return [key for key in fields if key in every]


def made_example(
    name: str, fields: Mapping[str, Field], request: Mapping[str, Any]
) -> dict[str, Any]:
    """The fields one passing call of a command has, made from the types its request declares."""
    first = ways_of(name, fields)[0]
    needed = [key for key in fields if key in first and key not in COMMON_FIELDS]
    if name in {"declaration convert", "study plan"}:
        needed.append("experiment_document")
    properties, definitions = request.get("properties", {}), request.get("$defs", {})

    def value(key: str) -> Any:
        if key == "experiment_document":
            if name != "strategy plan":
                return _document_example("factor_study")
            return {
                "input_binding_hash": _EXAMPLE_HASH,
                "alpha_task_ids": [_EXAMPLE_ID],
                "risk_task_id": str(UUID(int=2, version=4)),
            }
        if key == "feature_document":
            return _document_example(key)
        if key in _EXAMPLE_FIELDS:
            return _EXAMPLE_FIELDS[key]
        chosen = fields[key].choices[:1]
        return chosen[0] if chosen else _example_value(properties.get(key, {}), definitions)

    return {key: value(key) for key in needed}


def place_of(path: Sequence[str | int], request: Mapping[str, Any]) -> Any:
    """What stands at a place of a request that its caller is still to write, as a form to fill.
    None at a name the request does not declare."""
    definitions = request.get("$defs", {})

    def resolved(node: Mapping[str, Any]) -> Mapping[str, Any]:
        while ref := node.get("$ref"):
            node = definitions[ref.rsplit("/", 1)[-1]]
        kinds = [
            one for one in node.get("anyOf", node.get("oneOf", ())) if one.get("type") != "null"
        ]
        return resolved(kinds[0]) if kinds else node

    def form(node: Mapping[str, Any], name: str, depth: int = 0) -> Any:
        node = resolved(node)
        if depth < 4 and node.get("properties"):
            required = node.get("required", ())
            return {key: form(node["properties"][key], key, depth + 1) for key in required}
        if depth < 4 and node.get("type") == "array":
            return [form(node.get("items", {}), name, depth + 1)]
        if values := node.get("enum"):
            return f"<{' or '.join(map(str, values[:_CHOICES_SHOWN]))}>"
        about = str(node.get("description", "")).split(". ")[0].split("\n")[0].rstrip(".")
        return f"<{about}>" if 0 < len(about) <= _ABOUT_A_PLACE else f"<{name}>"

    node: Mapping[str, Any] = request
    for part in path:
        node = resolved(node)
        inside = node.get("items") if str(part).isdigit() else node.get("properties", {}).get(part)
        if inside is None:
            return None
        node = {**inside, "description": inside.get("description", "")}
    return form(node, next((str(one) for one in reversed(path) if not str(one).isdigit()), ""))
