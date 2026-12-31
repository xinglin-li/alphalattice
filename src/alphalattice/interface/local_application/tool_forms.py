"""What the server's tools take and give, from the declarations their requests and answers have.

A tool's output schema names what its answer holds: each field with its type, and the figures of a
question with their units. `status` alone is required and nothing is forbidden, since a long answer
goes out bounded, with its parts by name. A field with nothing in it is left out of an answer.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Any, Final, Protocol

from alphalattice.interface.local_application import answer_heads, answers
from alphalattice.interface.local_application.cli_contract import command_table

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
_BY_AN_ANSWER: Final = frozenset({"port", "resident", "no_resident", "document"})
"""What an answer's own call gives whole, as one that starts again does: no list names it."""
_FIGURE: Final = re.compile(r"`(\w+)` \((fraction|ratio|usd|count|years)\)")
_EVERY: Final = frozenset({"status", "error_info", "read_request", "next_requests", "network_use"})
"""What any answer may hold beside its own, which no tool says of itself."""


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


class FormRefused(ValueError):
    """A known tool's call that its declaration does not take."""

    def __init__(self, code: str, detail: str | None = None, fields: Sequence[str] = ()) -> None:
        """The refusal's code, what is wrong in plain words (None where the code has its own) and
        the fields at fault."""
        super().__init__(code if detail is None else f"{code}: {detail}")
        self.code, self.detail, self.fields = code, detail, list(dict.fromkeys(fields))


class Broken(Protocol):
    """What the validator says of one rule that a call breaks."""

    absolute_path: Iterable[str | int]
    validator: str
    validator_value: Any
    instance: Any
    schema: Mapping[str, Any]
    context: Sequence[Any]
    schema_path: Sequence[str | int]


_KINDS: Final = {
    "string": "text",
    "array": "a list",
    "object": "a group of named fields",
    "integer": "a whole number",
    "number": "a number",
    "boolean": "true or false",
}
_WRITTEN: Final = (
    (re.compile(r"\\d\{4\}-\\d\{2\}-\\d\{2\}"), "a day, written YYYY-MM-DD"),
    (re.compile(r"blake3|\{32\}"), "a key, whole, as an answer gives it"),
    (re.compile(r"\{8\}.*\{(3|12)\}|\{8,36\}"), "an id, as an answer gives it"),
)
"""What a value of each pattern is, in words."""
_CHOICES_SHOWN: Final = 12


def broken_rules(errors: Iterable[Broken]) -> list[tuple[str, str]]:
    """Each field of a refused call that is wrong with what is wrong in it, in plain words. Neither
    the declaration's own text nor the value is repeated."""
    told: dict[str, str] = {}
    for error in errors:
        for field, words in _broken(error):
            told.setdefault(field, words)
    return [*told.items()]


def _broken(error: Broken) -> list[tuple[str, str]]:
    path = ".".join(str(part) for part in error.absolute_path)
    rule, value, given = error.validator, error.validator_value, error.instance
    if rule == "required":
        lost = [f"{path}.{name}".lstrip(".") for name in value if name not in given]
        return [(name, f"`{name}` is missing.") for name in lost]
    if rule == "additionalProperties" and value is False:
        known = error.schema.get("properties", {})
        extra = [f"{path}.{name}".lstrip(".")[:100] for name in given if name not in known]
        return [(name, f"There is no field `{name}` here.") for name in extra]
    if rule in ("oneOf", "anyOf") and not path:
        return _one_way(value, given)
    if rule in ("oneOf", "anyOf"):
        return _nearest(error)
    return [(path, f"`{path}` {_rule(rule, value, given)}.")]


def _one_way(ways: Sequence[Mapping[str, Any]], given: Mapping[str, Any]) -> list[tuple[str, str]]:
    """A call whose tool takes one of several sets of fields and that gives none whole, or two."""
    sets = [way["required"] for way in ways]
    named = "; ".join(" with ".join(f"`{name}`" for name in one) for one in sets)
    fields = [name for one in sets for name in one]
    if any(all(name in given for name in one) for one in sets):
        return [(name, f"Only one of these can be given: {named}.") for name in fields][:1]
    return [(name, f"One of these is missing: {named}.") for name in fields][:1]


def _nearest(error: Broken) -> list[tuple[str, str]]:
    """What is wrong by the one of several forms that the value is nearest to: the first that takes
    its kind, else the kinds they all take."""
    forms: dict[str | int, list[Any]] = {}
    for one in error.context:
        forms.setdefault(one.schema_path[0], []).append(one)
    depth = len([*error.absolute_path])
    kinds = []
    for found in forms.values():
        wrong = [
            one.validator_value
            for one in found
            if one.validator == "type" and len([*one.absolute_path]) == depth
        ]
        if not wrong:
            return [said for one in found for said in _broken(one)]
        kinds += [_KINDS[one] for one in wrong if one in _KINDS]
    path = ".".join(str(part) for part in error.absolute_path)
    return [(path, f"`{path}` has to be {' or '.join(dict.fromkeys(kinds))}.")]


def _rule(rule: str, value: Any, given: Any) -> str:
    """The rest of a sentence that begins with the field: the bound it breaks."""
    if rule == "type":
        return f"has to be {_KINDS.get(value, value)}"
    if rule in ("enum", "const"):
        choices = value if rule == "enum" else [value]
        if len(choices) > _CHOICES_SHOWN:
            return f"is none of the {len(choices)} names it can be"
        return f"has to be {' or '.join(map(str, choices))}"
    if rule == "format":
        return "has to be an id, as an answer gives it"
    if rule == "pattern":
        if listed := re.fullmatch(r"\^\(([\w|]+)\)\$", value):
            return f"has to be {listed[1].replace('|', ' or ')}"
        meant = next((words for form, words in _WRITTEN if form.search(value)), None)
        return f"has to be {meant}" if meant else f"has to match {value}"
    if rule in ("maxItems", "minItems", "maxProperties"):
        bound = "at least" if rule == "minItems" else "at most"
        return f"holds {bound} {value}, and {len(given)} were given"
    if rule == "minLength" and value == 1:
        return "is empty"
    return {
        "maxLength": f"is longer than {value} characters",
        "minLength": f"is shorter than {value} characters",
        "maximum": f"has to be at most {value}",
        "minimum": f"has to be at least {value}",
        "exclusiveMinimum": f"has to be above {value}",
    }[rule]
