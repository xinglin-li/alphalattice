"""Compact displays of declared command fields and one example."""

from __future__ import annotations

import argparse
import json
import re
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Final, NamedTuple
from uuid import UUID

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
_EXAMPLE_FIELDS: Final[dict[str, Any]] = {
    "operation_name": "experience record",
    "review_subject": f"goal:{_EXAMPLE_ID}",
    "review_verdict": "inconclusive",
    "review_note": _NOTE,
    "experience_statement": "SELECT 1 AS sample",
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
        if action.dest in WITHHELD:
            continue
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
    path = Path(__file__).with_name("command-document-examples.json")
    sample: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))[name]
    return sample


def command_form(
    name: str, fields: Mapping[str, Field], operation_schema: Callable[[str], dict[str, Any]]
) -> dict[str, Any]:
    """The catalogue's compact, display-only correction for a named command."""
    fields = {key: field for key, field in fields.items() if key not in COMMON_FIELDS}
    table = command_table()
    operations = table["commands"].get(name, ())
    required = {key for key, field in fields.items() if field.required}
    if operations:
        required |= fields.keys() & set(table["fields"][operations[0]]["required"])
    if name in {"declaration convert", "study plan"}:
        required.add("experiment_document")
    schema = operation_schema(operations[0]) if operations else {}
    properties, definitions = schema.get("properties", {}), schema.get("$defs", {})
    example: dict[str, Any] = {}
    for key in sorted(required):
        field = fields[key]
        value = _EXAMPLE_FIELDS.get(key)
        if key == "experiment_document":
            value = (
                {
                    "input_binding_hash": _EXAMPLE_HASH,
                    "alpha_task_ids": [_EXAMPLE_ID],
                    "risk_task_id": str(UUID(int=2, version=4)),
                }
                if name == "strategy plan"
                else _document_example("factor_study")
            )
        elif key == "feature_document":
            value = _document_example(key)
        elif value is None:
            value = (
                field.choices[0]
                if field.choices
                else _example_value(properties.get(key, {}), definitions)
            )
        example[key] = (
            json.dumps(value, ensure_ascii=False)
            if field.document and not isinstance(value, str)
            else value
        )
    return {
        "command": name,
        "takes": {
            key: ({"option": field.option, "type": "document"} if field.document else field.option)
            for key, field in fields.items()
        },
        "required": sorted(required),
        "example": {"command": name, "fields": example},
    }
