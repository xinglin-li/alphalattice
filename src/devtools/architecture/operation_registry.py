"""Audit operation registrations, documented commands and userspace compatibility.

The registry checks request, route, activity and offer owners; the CLI walk needs no Host.
    python -m devtools.architecture.operation_registry [--write | --write-surface]

``--write`` refreshes commands; ``--write-surface`` freezes additions, preserving old entries.
"""

from __future__ import annotations

import argparse
import ast
import contextlib
import functools
import hashlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import tomllib
from collections.abc import Iterable
from dataclasses import fields as dataclass_fields
from pathlib import Path
from runpy import run_path
from typing import Any, Final, cast, get_args
from unittest import mock

from packaging.version import Version

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.interface.local_application import cli
from alphalattice.interface.local_application.answers import ANSWERS
from alphalattice.interface.local_application.cli_contract import (
    AGENT_SESSION_VARIABLES,
    LINE_AGAIN,
    SCHEMA_VERSION,
    SQL_ALIASES,
    SQL_COMMANDS,
    Outcome,
    client_failure,
    client_refusal,
    command_table,
    host_checked,
    worded,
)
from alphalattice.interface.local_application.cli_profile import RETIRED_COMMANDS, ROOT_COMMANDS
from alphalattice.interface.local_application.thin_cli import HOST_STARTER, HostStartOutcome
from alphalattice.interface.local_application.tool_table import ROUTES as TOOL_ROUTES
from alphalattice.kernel.config import Change, override
from alphalattice.kernel.identity import BLAKE3_PATTERN
from devtools.architecture import requests_page, structural, tool_table
from devtools.architecture.neutral_changes import source_syntax_tree
from devtools.architecture.registries import refusal_entries

_OFFERED = re.compile(r'"operation":\s*"([A-Z][A-Z0-9_]*[A-Z0-9])"')
_ENVELOPE = {
    "schema_version",
    "operation",
    "outcome",
    "status",
    "data",
    "failure_code",
    "detail",
    "next_requests",
    "timing",
}

SURFACE = "config/registries/agent-surface.json"


def _typed(value: Any, key: str = "") -> Any:
    """Keep interface constraints, excluding prose and presentation metadata."""
    if isinstance(value, dict):
        prose = set() if key in {"properties", "$defs"} else {"title", "description", "examples"}
        return {k: _typed(v, k) for k, v in value.items() if k not in prose}
    return [_typed(v) for v in value] if isinstance(value, (list, tuple)) else value


def _schema_surface(name: str, schema: dict[str, Any]) -> dict[str, Any]:
    definitions = schema.get("$defs", {})
    models = {name: schema} | {f"{name}/{k}": v for k, v in definitions.items()}
    shapes = {model: _typed(spec) for model, spec in models.items() if "properties" not in spec}
    # An answer can add a form while keeping its first object form's published fields.
    if name.startswith("answer:") and schema.keys() <= {"$defs", "anyOf", "title", "description"}:
        alternatives = schema.get("anyOf", [])
        if alternatives and set(alternatives[0]) == {"$ref"}:
            primary = definitions.get(alternatives[0]["$ref"].removeprefix("#/$defs/"), {})
            if "properties" in primary:
                models[name] = primary
    return shapes | {
        f"{model}.{field}": {"required": field in spec.get("required", []), "schema": _typed(value)}
        for model, spec in models.items()
        for field, value in spec.get("properties", {}).items()
    }


def _parser_surface() -> dict[str, Any]:
    found: dict[str, Any] = {}

    def visit(parser: argparse.ArgumentParser, name: str, inherited: dict[str, Any]) -> None:
        options = dict(inherited)
        for action in parser._actions:
            if isinstance(action, argparse._SubParsersAction):
                continue
            for option in action.option_strings:
                options[option] = {
                    "nargs": action.nargs,
                    "required": action.required,
                    "type": getattr(action.type, "__name__", None),
                    "choices": _typed(action.choices),
                }
        found[f"command:{name}"] = {}
        found.update({f"option:{name}/{k}": v for k, v in options.items()})
        for action in parser._actions:
            if isinstance(action, argparse._SubParsersAction):
                for child, nested in action.choices.items():
                    visit(nested, f"{name} {child}".strip(), options)

    visit(cli.command_parser(), "", {})
    return found


def agent_surface(root: Path) -> dict[str, Any]:
    """Inventory the typed agent interface from its current owners."""
    from alphalattice.interface.local_application import mcp_stdio  # lazy: tool registry
    from alphalattice.interface.local_application.operations import table
    from alphalattice.interface.local_application.portfolio_research import (
        PortfolioResearchRequestDocument,
    )

    entries = _parser_surface()
    entries.update({f"tool:{name}": {} for name in mcp_stdio.LISTED})
    entries.update(
        {f"view:{value}": {"const": value} for value in entries["option:/--view"]["choices"]}
    )
    formats = json.loads((root / "config/registries/formats.json").read_bytes())["entries"]
    entries.update(
        {
            f"representation:{version}": {"schema": row["schema"]}
            for row in formats.values()
            if row.get("kind") == "READ_REPRESENTATION"
            for version in row["version"]
        }
    )
    registry = table()
    local = root / "src/alphalattice/interface/local_application"
    entries.update(
        {f"command:{name}": {"operations": ops} for name, ops in registry["commands"].items()}
    )
    for op, field_contract in registry["fields"].items():
        if op in SQL_COMMANDS.values() and "sql" in field_contract["allowed"]:
            # This inventory holds what requests can still be read. A field that can be
            # supplied under any of these names has no single required spelling.
            field_contract = {
                "allowed": sorted(set(field_contract["allowed"]) | set(SQL_ALIASES)),
                "required": [field for field in field_contract["required"] if field != "sql"],
            }
        entries[f"operation:{op}"] = field_contract
    document = PortfolioResearchRequestDocument.model_json_schema()
    entries.update(_schema_surface("request:Request", document))
    for operation, model in ANSWERS.items():
        entries.update(_schema_surface(f"answer:{operation}", model.model_json_schema()))
    refusals = refusal_entries(json.loads((root / "config/registries/refusals.json").read_bytes()))
    words = json.loads((local / "refusal_words.json").read_bytes())
    entries.update({f"refusal:{code}": {} for code in refusals.keys() | words.keys()})
    catalog = json.loads((root / "config/registries/messages.json").read_bytes())["entries"]
    entries.update(
        {
            f"message:PERSON_QUESTION/{code}": {
                "owner": row["owner"],
                "operations": row["operations"],
            }
            for code, row in catalog.items()
            if row["kind"] == "PERSON_QUESTION"
        }
    )
    entries.update({f"envelope:{key}": {} for key in _ENVELOPE | {"error_info"}})
    entries["envelope:outcome"] = {"enum": list(get_args(Outcome))}
    entries["envelope:schema_version"] = {"const": SCHEMA_VERSION}
    for book, scope in (
        (root / "LAWS.md", "product"),
        (local / "assets/workbench-source/LAWS.md", "workbench"),
    ):
        entries.update(
            {
                f"law:{scope}/{key}": {}
                for key in re.findall(r"\*\*([A-Z]+\d+)\.", book.read_text(encoding="utf-8"))
            }
        )
    committee = root / "src/alphalattice/control/product_host/composition/committee.py"
    tree = source_syntax_tree(committee)
    for node in tree.body:
        match node:
            case ast.AnnAssign(
                target=ast.Name(id=("RULES" | "OUTCOMES") as kind),
                value=ast.Dict(keys=keys, values=values),
            ):
                for key, value in zip(keys, values, strict=True):
                    assert key is not None
                    entries[f"message:{kind}/{ast.literal_eval(key)}"] = (
                        {"enum": sorted(ast.literal_eval(cast(ast.Call, value).args[0]))}
                        if kind == "OUTCOMES"
                        else ast.unparse(value)
                    )
            case ast.AnnAssign(target=ast.Name(id="ROLES"), value=value) if value is not None:
                entries["message:roles"] = {"enum": list(ast.literal_eval(value))}
    for source in [
        committee,
        committee.with_name("committee_answer.py"),
        local / "native_bridge.py",
    ]:
        text = source.read_text(encoding="utf-8")
        for kind in re.findall(r'(?:kind=|"(?:message_)?kind":\s*)"([A-Za-z_]+)"', text):
            entries[f"exchange:{kind}"] = {}
    return entries


def _compatible(before: Any, after: Any, key: str = "") -> bool:
    if isinstance(before, dict) and isinstance(after, dict):
        if key not in {"properties", "$defs"} and before.keys() != after.keys():
            return False
        return all(k in after and _compatible(v, after[k], k) for k, v in before.items())
    if key in {"enum", "allowed", "choices"} and isinstance(before, list):
        if not isinstance(after, list):
            return False
        return all(v in after for v in before)
    if key in {"anyOf", "oneOf", "allOf"} and isinstance(before, list) and isinstance(after, list):
        return len(before) == len(after) and all(
            any(_compatible(a, b) for b in after) for a in before
        )
    return bool(before == after)


def _additive_request_union(key: str, before: dict[str, Any], after: Any) -> bool:
    """An inclusive input union preserves old clients when a branch is unchanged."""
    if (
        not key.startswith("request:")
        or not isinstance(before, dict)
        or not isinstance(after, dict)
    ):
        return False
    if before.keys() != {"required", "schema"} or after.keys() != before.keys():
        return False
    schema = after["schema"]
    return (
        before["required"] == after["required"]
        and isinstance(schema, dict)
        and schema.keys() == {"anyOf"}
        and isinstance(schema["anyOf"], list)
        and before["schema"] in schema["anyOf"]
    )


def _relaxed_operation(key: str, before: Any, after: Any) -> bool:
    """An operation that stops requiring a field still admits every old caller's request."""
    return (
        key.startswith("operation:")
        and isinstance(before, dict)
        and isinstance(after, dict)
        and before.keys() == after.keys() == {"allowed", "required"}
        and _compatible(before["allowed"], after["allowed"], "allowed")
        and set(after["required"]) <= set(before["required"])
    )


def _relaxed_option(key: str, before: Any, after: Any) -> bool:
    """A command's option that is no longer required, all else as it was, still admits every line
    an old caller wrote."""
    return (
        key.startswith("option:")
        and isinstance(before, dict)
        and isinstance(after, dict)
        and before.get("required") is True
        and after == {**before, "required": False}
    )


def _widened_question(key: str, before: Any, after: Any) -> bool:
    """A person's question whose answer may send more still admits every request it did."""
    return (
        key.startswith("message:PERSON_QUESTION/")
        and isinstance(before, dict)
        and isinstance(after, dict)
        and before.keys() == after.keys() == {"operations", "owner"}
        and before["owner"] == after["owner"]
        and set(before["operations"]) <= set(after["operations"])
    )


def _tag_digest_schema(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: BLAKE3_PATTERN
            if key == "pattern" and part == r"^[0-9a-f]{64}$"
            else _tag_digest_schema(part)
            for key, part in value.items()
        }
    if isinstance(value, list):
        return [_tag_digest_schema(part) for part in value]
    return value


def _digest_transition(key: str, row: Any, frozen: Any, *, retired: bool) -> Version | None:
    """Read one request transition whose sole schema change is the digest pattern."""
    if (
        not key.startswith(("request:Request.", "request:Request/"))
        or retired
        or not isinstance(row, dict)
        or row.keys() != {"old_schema", "new_schema", "release", "reason"}
        or not isinstance(frozen, dict)
        or row["old_schema"] != frozen
        or row["new_schema"] == frozen
        or row["new_schema"] != _tag_digest_schema(frozen)
        or not isinstance(row["reason"], str)
        or not row["reason"].strip()
    ):
        return None
    try:
        return Version(row["release"])
    except (TypeError, ValueError):
        return None


def _plus_null(entry: Any) -> Any:
    """A frozen answer field's entry with null added to its kind, as the live surface writes a
    `kind|null` answer: the frozen schema and null as alternatives, its default kept outside."""
    if not isinstance(entry, dict) or entry.keys() != {"required", "schema"}:
        return None
    schema = entry["schema"]
    if not isinstance(schema, dict) or "anyOf" in schema or schema.get("type") == "null":
        return None
    base = {key: value for key, value in schema.items() if key != "default"}
    kept = {"default": schema["default"]} if "default" in schema else {}
    return {"required": entry["required"], "schema": {"anyOf": [base, {"type": "null"}], **kept}}


def _another_kind(frozen: Any, live: Any, since: Any) -> Any:
    """The live field, where it differs from the frozen one by its one plain kind alone and `since`
    names a commit; None otherwise."""
    if not (isinstance(since, str) and re.fullmatch(r"[0-9a-f]{40}", since)):
        return None
    if not (isinstance(frozen, dict) and isinstance(live, dict)):
        return None
    kinds = [(one.get("schema") or {}).get("type") for one in (frozen, live)]
    plain = all(isinstance(kind, str) for kind in kinds)
    alike = {**frozen, "schema": None} == {**live, "schema": None}
    return live if plain and alike and kinds[0] != kinds[1] else None


def _corrected(key: str, row: Any, frozen: Any, live: Any) -> bool:
    """One release's correction of a frozen answer field: its kind gains null and nothing else, or,
    where no release ever sent the kind it declares, becomes the one it has sent since the commit
    the row names (`sent_since`)."""
    sent = isinstance(row, dict) and "sent_since" in row
    keys = {"from", "to", "reason", "release"} | ({"sent_since"} if sent else set())
    if not isinstance(row, dict) or row.keys() != keys:
        return False
    try:
        Version(row["release"])
    except (TypeError, ValueError):
        return False
    # A frozen kind that cannot gain null widens to nothing, and an absent field is no widening.
    widened = _another_kind(frozen, live, row["sent_since"]) if sent else _plus_null(frozen)
    return (
        key.startswith("answer:")
        and isinstance(row["reason"], str)
        and bool(row["reason"].strip())
        and widened is not None
        and row["from"] == frozen
        and row["to"] == widened
        and live == widened
    )


def correction_told(notes: str, key: str, row: Any) -> bool:
    """Whether a correction's key and reason stand under `### Corrected` in its own release's
    notes: `## <release> (unreleased)` while that release is pending, `## <release>` once cut."""
    if not isinstance(row, dict) or not row.get("release") or not row.get("reason"):
        return False
    return _release_note_told(notes, key, str(row["reason"]), str(row["release"]), "Corrected")


def _release_note_told(notes: str, key: str, reason: str, release: str, status: str) -> bool:
    """Require the key and reason together under their status in the named release."""
    heading = rf"^## {re.escape(release)}(?: \(unreleased\))?\n(.*?)(?=\n## |\Z)"
    section = re.search(heading, notes, re.M | re.S)
    if section is None:
        return False
    heading = rf"^### {re.escape(status)}\n(.*?)(?=\n### |\Z)"
    return any(
        key in entry and reason in entry for entry in re.findall(heading, section[1], re.M | re.S)
    )


def _command_removal(
    key: str,
    row: dict[str, Any],
    live: dict[str, Any],
    prior: dict[str, Any],
    building: Version,
) -> bool:
    """Allow a closed command spelling to retire with the answer that replaces it."""
    if not key.startswith("command:") or key in live or row.get("status") != "Removed":
        return False
    if not isinstance(reason := row.get("reason"), str) or not reason.strip():
        return False
    if not isinstance(target := row.get("replacement"), str) or not target.startswith(
        ("command:", "tool:")
    ):
        return False
    removed = Version(row["removed_in"])
    if prior.get("status") == "Removed":
        if prior != row:
            return False
        if removed < building:
            return True  # The recorded transition stands after the refusal window ends.
    name = key.removeprefix("command:")
    replacement = RETIRED_COMMANDS.get(name)
    return (
        removed == building
        and replacement is not None
        and target == (replacement if replacement.startswith("tool:") else f"command:{replacement}")
        and target in live
    )


def surface_problems(
    manifest: dict[str, Any],
    live: dict[str, Any],
    *,
    previous: dict[str, Any] | None = None,
    unreleased: Version | None = None,
) -> list[str]:
    """Refuse silent interface loss, including edits that erase frozen obligations."""

    out, retirements = [], manifest.get("retirements", {})
    prefix = f"USERSPACE {SURFACE}:1"
    release = Version(manifest["release"])
    frozen = manifest["entries"]
    command_removals: set[str] = set()
    for key, row in retirements.items():
        try:
            prior = (previous or {}).get("retirements", {}).get(key, {})
            if key in frozen and _command_removal(key, row, live, prior, unreleased or release):
                command_removals.add(key)
                continue
            valid = all((bool(row["reason"]), row["status"] in {"Deprecated", "Removed"}))
            if row["status"] == "Deprecated":
                valid &= all(
                    (
                        row["replacement"] in live,
                        Version(row["announced"]) < Version(row["earliest_removal"]),
                    )
                )
                if key not in live:
                    valid &= release >= Version(row["earliest_removal"])
            else:
                valid &= key not in live and Version(row["removed_in"]) <= release
            if key in live and key in manifest["entries"]:
                valid &= _compatible(manifest["entries"][key], live[key])
            if previous and key in previous["entries"] and key not in live:
                valid &= prior.get("status") == "Deprecated"
                valid &= release >= Version(prior.get("earliest_removal", manifest["release"]))
        except (KeyError, ValueError, TypeError):
            valid = False
        if not valid:
            out.append(f"{prefix} {key}: invalid retirement; name replacement and removal release")
    for key, value in (previous or manifest)["entries"].items():
        if not _compatible(value, frozen.get(key)):
            out.append(f"{prefix} {key}: frozen obligation edited; keep it and record retirement")
    for key in (previous or {}).get("retirements", {}):
        if key not in retirements:
            out.append(f"{prefix} {key}: retirement erased; retain its history")
    transitions = manifest.get("digest_transitions", {})
    if not isinstance(transitions, dict):
        return [*out, f"{prefix} digest_transitions: expected a mapping"]
    for key, record in (previous or {}).get("digest_transitions", {}).items():
        if transitions.get(key) != record:
            out.append(f"{prefix} {key}: digest transition edited or erased; retain its history")
    corrected = set()
    for key, row in manifest.get("corrections", {}).items():
        if _corrected(key, row, frozen.get(key), live.get(key)):
            corrected.add(key)
        else:
            out.append(
                f"{prefix} {key}: invalid correction; an answer field's kind only gains null, "
                "or becomes the kind sent since a named commit where its own never was"
            )
    active = set()
    for key, row in transitions.items():
        cutover = _digest_transition(key, row, frozen.get(key), retired=key in retirements)
        if cutover is None:
            out.append(f"{prefix} {key}: invalid digest transition")
            continue
        if release < cutover and unreleased != cutover:
            continue
        active.add(key)
        observed = live.get(key)
        expected = row["new_schema"]
        valid = _compatible(expected, observed) if release > cutover else expected == observed
        if not valid:
            out.append(f"{prefix} {key}: live schema differs from the digest transition")
    for key, value in frozen.items():
        if key in active or key in retirements or key in corrected:
            continue
        if key.startswith("option:"):
            command = key.removeprefix("option:").partition("/")[0]
            if key not in live and f"command:{command}" in command_removals:
                continue
        observed = live.get(key)
        if not (
            _compatible(value, observed)
            or _additive_request_union(key, value, observed)
            or _relaxed_operation(key, value, observed)
            or _relaxed_option(key, value, observed)
            or _widened_question(key, value, observed)
        ):
            out.append(f"{prefix} {key}: interface changed; restore or declare Deprecated")
    return out


def userspace_problems(root: Path) -> list[str]:
    path = root / SURFACE
    if not path.is_file():
        return [f"USERSPACE {SURFACE}:1 missing manifest; restore the frozen registry"]
    manifest = json.loads(path.read_bytes())
    command = ["git", "show", f"HEAD:{SURFACE}"]
    old = spawn.run(command, cwd=root, capture_output=True)
    if old.stdout == path.read_bytes():
        command[-1] = f"HEAD^:{SURFACE}"
        old = spawn.run(command, cwd=root, capture_output=True)
    previous = json.loads(old.stdout) if old.returncode == 0 else None
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    manifest["release"] = project["version"]
    notes = (root / "docs/public-source/release-notes.md").read_text(encoding="utf-8")
    # The release notes name the in-development target before the package version is bumped.
    upcoming = re.findall(r"^## (\d+\.\d+\.\d+) \(unreleased\)$", notes, re.M)
    unreleased = Version(upcoming[0]) if len(upcoming) == 1 else None
    out = surface_problems(manifest, agent_surface(root), previous=previous, unreleased=unreleased)
    for key, row in manifest.get("corrections", {}).items():
        if not correction_told(notes, key, row):
            out.append(f"USERSPACE docs/public-source/release-notes.md:1 {key}: add Corrected")
    for key, row in manifest["retirements"].items():
        if row["status"] == "Deprecated":
            told = _release_note_told(notes, key, row["reason"], row["announced"], "Deprecated")
        else:
            # Historical removals can be documented after the release that removed them.
            section = re.search(r"^### Removed\n(.*?)(?=\n### |\n## |\Z)", notes, re.M | re.S)
            told = section is not None and key in section[1] and row["reason"] in section[1]
        if not told:
            out.append(
                f"USERSPACE docs/public-source/release-notes.md:1 {key}: add {row['status']}"
            )
    return out


def _route_operations(root: Path) -> set[str]:
    """Operations the Host routes by name: every ``(method, path, OPERATION)`` row."""

    source = root / "src/alphalattice/control/product_host/composition/local_web_session.py"
    tree = source_syntax_tree(source)
    found = set(TOOL_ROUTES)
    for node in ast.walk(tree):
        if isinstance(node, ast.Tuple) and len(node.elts) == 3:
            values = [e.value if isinstance(e, ast.Constant) else None for e in node.elts]
            if values[0] in {"GET", "POST"} and isinstance(values[2], str):
                found.add(values[2])
    return found


UI_ONLY_ACTIONS: Final[dict[str, str]] = {}
"""Named action/request exceptions, with reasons; an addition needs an agent route instead."""


def _decorated_routes(node: ast.FunctionDef) -> list[tuple[str, str, bool]]:
    """Literal Host routes with their external-client admission."""
    found: list[tuple[str, str, bool]] = []
    for decorator in node.decorator_list:
        match decorator:
            case ast.Call(
                func=ast.Attribute(attr="route"),
                args=[
                    ast.Constant(value=("GET" | "POST") as method),
                    ast.Constant(value=str(path)),
                    *_,
                ],
                keywords=keywords,
            ):
                external = any(
                    key.arg == "external_client"
                    and isinstance(key.value, ast.Constant)
                    and key.value.value is True
                    for key in keywords
                )
                found.append((method, path, external))
    return found


def _literal_requests(node: ast.AST) -> set[str]:
    """Typed operation literals reached by a Host handler."""
    found = set()
    bindings = {
        ast.unparse(target): part.value
        for part in ast.walk(node)
        if isinstance(part, ast.Assign)
        for target in part.targets
    }
    for part in ast.walk(node):
        match part:
            case ast.Call(
                func=ast.Attribute(value=ast.Name(id="operations"), attr="execute"),
                args=[request, *_],
            ):
                if isinstance(request, ast.Name):
                    request = bindings.get(request.id, request)
                match request:
                    case ast.Call(
                        func=ast.Name(id="PortfolioResearchOperationRequest"), keywords=keywords
                    ):
                        for key in keywords:
                            match key:
                                case ast.keyword(
                                    arg="operation", value=ast.Constant(value=str(operation))
                                ):
                                    found.add(operation)
    return found


def _ui_host_routes(root: Path) -> tuple[dict[str, set[str]], set[str]]:
    tree = source_syntax_tree(
        root / "src/alphalattice/control/product_host/composition/local_web_session.py"
    )
    found: dict[str, set[str]] = {}
    external: set[str] = set()
    for node in ast.walk(tree):
        match node:
            case ast.Tuple(
                elts=[
                    ast.Constant(value="GET" | "POST"),
                    ast.Constant(value=str(path)),
                    ast.Constant(value=str(operation)),
                ]
            ):
                found.setdefault(path, set()).add(operation)
            case ast.FunctionDef():
                operations = _literal_requests(node)
                decorated = _decorated_routes(node)
                external.update(path for _method, path, admitted in decorated if admitted)
                if operations:
                    for _method, path, _external in decorated:
                        found.setdefault(path, set()).update(operations)
    return found, external


def _ui_client_paths(root: Path) -> set[str]:
    tree = source_syntax_tree(root / "src/alphalattice/interface/local_application/client.py")
    found = set()
    client = next(
        node
        for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == "LocalResearchClient"
    )
    for node in client.body:
        if not isinstance(node, ast.FunctionDef) or node.name.startswith("_"):
            continue
        for call in ast.walk(node):
            match call:
                case ast.Call(
                    func=ast.Attribute(value=ast.Name(id="self"), attr="_exchange"),
                    args=[ast.Constant(value=str(path)), _, *_],
                ):
                    found.add(path)
    return found


def _ui_requests(
    row: dict[str, Any], routes: dict[str, set[str]], client_paths: set[str]
) -> set[str]:
    operations, paths = set(row.get("operations", ())), set(row.get("paths", ()))
    offered = "@offered" in operations | paths
    requests = operations - {"@offered"}
    paths.discard("@offered")
    requests.update(op for path in paths for op in routes.get(path, ()))
    if offered:
        requests.update(op for values in routes.values() for op in values)
    requests.update(paths - routes.keys() - client_paths)
    requests.update(row.get("unbounded", ()))
    return requests


def _relay_forms(forms: dict[str, set[str]], internal: set[str]) -> list[str]:
    from alphalattice.interface.local_application.operations import fields
    from alphalattice.interface.local_application.portfolio_research import PERSON_DECISIONS

    return [
        f"person relay => {operation}; add the CLI form or the relay"
        for operation in PERSON_DECISIONS
        if "person_confirmation" not in fields(operation)[1]
        or (
            operation not in internal
            and not {"--person-said", "--asked"} <= forms.get(operation, set())
        )
    ]


def ui_agent_parity(
    root: Path,
    inventory: dict[str, Any],
    *,
    gaps: dict[str, str] | None = None,
    previous_gaps: dict[str, str] | None = None,
) -> list[str]:
    """Refuse a Workbench mutation without a parsed CLI form, client verb or person relay."""
    from alphalattice.interface.local_application.operations import COMMANDS

    options = _cli_options()
    forms = {op: options[form] for form, ops in COMMANDS.items() if form in options for op in ops}
    internal = set(command_table()["internal"])
    routes, external = _ui_host_routes(root)
    client_paths = _ui_client_paths(root) & external
    allowed = UI_ONLY_ACTIONS if gaps is None else gaps
    previous = {} if previous_gaps is None else previous_gaps
    out = [
        f"{key}: a new UI-only census row; add the CLI form or the relay"
        for key in allowed.keys() - previous.keys()
    ]
    out.extend(
        f"{action}: no Workbench handler; add the CLI form or the relay"
        for action in inventory.get("unhandled", ())
    )
    out.extend(_relay_forms(forms, internal))
    unresolved: set[str] = set()
    for row in (*inventory.get("actions", ()), *inventory.get("posts", ())):
        for request in _ui_requests(row, routes, client_paths) - forms.keys() - internal:
            key = f"{row['action']} => {request}"
            unresolved.add(key)
            if not allowed.get(key):
                out.append(f"{row.get('source', '')}: {key}; add the CLI form or the relay")
    out.extend(
        f"{key}: its agent route exists; lower the UI-only census"
        for key in allowed.keys() - unresolved
    )
    return sorted(set(out))


def _relayed_authority(expression: ast.expr | None) -> bool:
    """A delegation or a relay acts as the person, but for the one operation whose owner checks
    the relayed words itself."""
    if (
        isinstance(expression, ast.IfExp)
        and isinstance(expression.test, ast.BoolOp)
        and isinstance(either := expression.test.values[-1], ast.BoolOp)
    ):
        for at, one in enumerate(either.values):
            match one:
                case ast.BoolOp(op=ast.And(), values=[relayed, exception]) if (
                    ast.unparse(exception) == "request.operation != 'GOAL_NOTE'"
                ):
                    either.values[at] = relayed
    match expression:
        case ast.IfExp(
            body=ast.Constant(value="HUMAN"),
            orelse=ast.Name(id="caller"),
            test=ast.BoolOp(
                op=ast.And(),
                values=[
                    ast.Compare(
                        left=ast.Name(id=subject),
                        ops=[ast.IsNot()],
                        comparators=[ast.Constant(value=None)],
                    ),
                    ast.BoolOp(
                        op=ast.Or(),
                        values=[
                            ast.Attribute(value=ast.Name(id=left), attr=first),
                            ast.Attribute(value=ast.Name(id=right), attr=second),
                        ],
                    ),
                ],
            ),
        ):
            return subject == left == right and {first, second} == {"delegation", "relayed"}
    return False


def _relay_dispatch(observed: ast.FunctionDef | None) -> bool:
    if observed is None:
        return False
    assignments = {
        ast.unparse(target): node.value
        for node in ast.walk(observed)
        if isinstance(node, ast.Assign)
        for target in node.targets
    }
    dispatch = False
    for node in ast.walk(observed):
        match node:
            case ast.Call(func=ast.Attribute(attr="_execute_within_memory"), keywords=keywords):
                dispatch = any(
                    key.arg == "caller" and ast.unparse(key.value) == "authority"
                    for key in keywords
                )
                if not dispatch:
                    return False
    return dispatch and _relayed_authority(assignments.get("authority"))


def _relay_boundary_checks(nodes: list[ast.FunctionDef]) -> list[str]:
    out = []
    for node in nodes:
        for check in (
            part
            for part in ast.walk(node)
            if isinstance(part, ast.If | ast.IfExp | ast.Assert | ast.Call)
        ):
            text = ast.unparse(check.func if isinstance(check, ast.Call) else check.test)
            if ("HUMAN" in text and re.search(r"\bcaller\b", text)) or any(
                word in text
                for word in ("'UI'", "'BROWSER'", "browser_session", "ui_origin", "'WORKBENCH'")
            ):
                out.append(f"{node.name}:{check.lineno}: raw caller refuses the person relay")
    return out


def _provenance_aliases(tree: ast.Module) -> set[str]:
    """Direct raw-context aliases, distinct from an owner's computed actor or authority."""
    assignments = [
        (target, node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign | ast.AnnAssign) and node.value is not None
        for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
    ]
    raw: set[str] = set()
    changed = True
    while changed:
        expanded = raw | {
            ast.unparse(target)
            for target, value in assignments
            if ast.unparse(value).startswith("REQUEST_PROVENANCE.get()")
            or (
                isinstance(value, ast.Name | ast.Attribute | ast.Subscript)
                and any(ast.unparse(part) in raw for part in ast.walk(value))
            )
        }
        changed = expanded != raw
        raw = expanded
    return raw


def _raw_provenance_checks(name: str, tree: ast.Module) -> list[str]:
    raw = _provenance_aliases(tree)
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.If | ast.IfExp | ast.Assert | ast.Compare):
            continue
        check = node if isinstance(node, ast.Compare) else node.test
        text = ast.unparse(check)
        bypass = (
            any(
                ast.unparse(node) in raw
                or (
                    isinstance(node, ast.Attribute)
                    and node.attr in {"caller", "origin", "browser_session"}
                    and ast.unparse(node.value) in raw
                )
                for node in ast.walk(check)
            )
            or "REQUEST_PROVENANCE.get()" in text
        )
        if bypass and any(
            word in text for word in ("HUMAN", "'UI'", "'BROWSER'", "browser_session", "ui_origin")
        ):
            out.append(f"{name}:{check.lineno}: raw provenance bypasses relay authority")
    return out


def _relay_owner_forwards(methods: dict[str, ast.FunctionDef]) -> list[str]:
    positions = {
        name: index - 1
        for name, node in methods.items()
        for index, argument in enumerate([*node.args.posonlyargs, *node.args.args])
        if argument.arg == "caller"
    }
    out = []
    for name, node in methods.items():
        parameters = [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]
        if name in {"execute", "_execute_observed"} or not any(
            arg.arg == "caller" for arg in parameters
        ):
            continue
        for call in (part for part in ast.walk(node) if isinstance(part, ast.Call)):
            values = [key.value for key in call.keywords if key.arg in {"caller", "chosen_by"}]
            match call.func:
                case ast.Attribute(value=ast.Name(id="self"), attr=target):
                    position = positions.get(target)
                    if position is not None and position < len(call.args):
                        values.append(call.args[position])
            for value in values:
                if ast.unparse(value) not in {"caller", "chosen_by"}:
                    out.append(
                        f"{name}:{call.lineno}: preserve normalized caller for the person relay"
                    )
    return out


OPERATION_OWNER_SOURCES: tuple[str, ...] = (
    "portfolio_research_operations.py",
    *(
        f"portfolio_operations_{part}.py"
        for part in (
            "core",
            "upkeep",
            "dispatch",
            "sessions",
            "answers",
            "installs",
            "views",
            "plans",
            "recovery",
            "results",
            "settings",
        )
    ),
)
"""The operation owner's source files: its class's module and one module per responsibility."""


def relay_authority_problems(root: Path, *, sources: dict[str, str] | None = None) -> list[str]:
    """Relay admission uses normalized authority, never a browser-only or raw-caller gate."""
    base = "src/alphalattice/control/product_host/composition/"

    def read(name: str) -> ast.Module:
        return (
            ast.parse(sources[name])
            if sources is not None
            else source_syntax_tree(root / base / name)
        )

    host = read("local_web_session.py")
    # The operation owner's class is composed in portfolio_research_operations.py from one
    # module per responsibility; its methods are read from every one of them that is present.
    services = {
        name: read(name)
        for name in OPERATION_OWNER_SOURCES
        if (name in sources if sources is not None else (root / base / name).is_file())
    }
    external = [
        node
        for node in ast.walk(host)
        if isinstance(node, ast.FunctionDef)
        and any(
            path == "/api/client/operations" and admitted
            for _method, path, admitted in _decorated_routes(node)
        )
    ]
    methods = {
        node.name: node
        for service in services.values()
        for node in ast.walk(service)
        if isinstance(node, ast.FunctionDef)
    }
    out = [] if external else ["person relay: /api/client/operations needs external_client=True"]
    if not _relay_dispatch(methods.get("_execute_observed")):
        out.append("person relay: dispatch needs normalized delegation/relayed authority")
    out.extend(
        _relay_boundary_checks(
            [
                *external,
                *(methods[name] for name in ("execute", "_execute_observed") if name in methods),
            ]
        )
    )
    trees = {"local_web_session.py": host, **services}
    if sources is not None:
        trees.update({name: ast.parse(text) for name, text in sources.items() if name not in trees})
    else:
        trees.update(
            {
                path.relative_to(root).as_posix(): source_syntax_tree(path)
                for path in (root / "src/alphalattice").rglob("*.py")
                if path.name not in trees and b"REQUEST_PROVENANCE" in path.read_bytes()
            }
        )
    return (
        out
        + _relay_owner_forwards(methods)
        + [issue for name, tree in trees.items() for issue in _raw_provenance_checks(name, tree)]
    )


def _goal_set_operations(root: Path) -> dict[str, set[str]]:
    """The goal owner's sets (``*_OPERATIONS``), read from source: the Host is not imported."""

    source = root / "src/alphalattice/control/product_host/composition/goals.py"
    tree = source_syntax_tree(source)
    found: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign | ast.AnnAssign):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names = [t.id for t in targets if isinstance(t, ast.Name)]
            for name in names:
                if name.endswith("_OPERATIONS") and node.value is not None:
                    # A mapping is keyed by operation; its values are something else.
                    scope = (
                        [k for k in node.value.keys if k is not None]
                        if isinstance(node.value, ast.Dict)
                        else [node.value]
                    )
                    found[name] = {
                        c.value
                        for part in scope
                        for c in ast.walk(part)
                        if isinstance(c, ast.Constant) and isinstance(c.value, str)
                    }
    return found


_FACTS: structural.FileFacts | None = None
"""The running ``problems`` call's per-file facts; scans called alone compute every file."""
LAST_SCAN_CACHE = ""
"""How the last ``problems`` call's per-file facts were served, for the gate to print."""


def _fact(root: Path, part: str, path: Path, compute: Any) -> Any:
    """One file's fact for ``part``, ``compute`` of its bytes: served by the running store when
    it holds one of the part's shape (``_SHAPES``), else computed."""
    if _FACTS is not None and _FACTS.root == root:
        return _FACTS.get(part, path, compute, _SHAPES[part])
    return compute(path.read_bytes())


def _strings(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


_SHAPES: dict[str, Any] = {
    "offered": _strings,
    "names": _strings,
    "named": lambda v: (
        v is None
        or (
            isinstance(v, list)
            and len(v) == 2
            and _strings(v[0])
            and isinstance(v[1], list)
            and all(
                isinstance(p, list)
                and len(p) == 4
                and all(x is None or isinstance(x, str) for x in p)
                for p in v[1]
            )
        )
    ),
    "offers": lambda v: (
        isinstance(v, list)
        and all(
            isinstance(r, list)
            and len(r) == 3
            and type(r[0]) is int
            and isinstance(r[1], str)
            and _strings(r[2])
            for r in v
        )
    ),
    "text-as-code": lambda v: isinstance(v, list) and all(type(n) is int for n in v),
}
"""Each kept fact's JSON shape; a stored value of another shape is recomputed."""


def _offered(root: Path) -> dict[str, set[str]]:
    """Every operation an owner offers as a next request, by the file that offers it."""

    offered: dict[str, set[str]] = {}
    for path in (root / "src/alphalattice").rglob("*.py"):
        for name in _fact(
            root, "offered", path, lambda data: _OFFERED.findall(structural.file_text(data))
        ):
            offered.setdefault(name, set()).add(path.relative_to(root).as_posix())
    return offered


_NAMING_TEXTS = (
    "AGENTS.md",
    "src/alphalattice",
    ".agents/skills",
    ".claude/skills",
    ".claude/agents",
    ".codex/agents",
    "case-study",
    "docs",
    "README.md",
)
"""The texts a person or an agent reads for how to run the product; the plans are history."""
_OUTSIDE_TOOLS = frozenset({"git", "uv", "pip", "python", "codex", "claude", "brew"})
"""Commands outside the product that a guide names beside its own."""
_OUTSIDE_NAMES = ("ANTHROPIC_",)
"""Name prefixes that belong to a host, not the product, such as its environment variables."""
_NAME = re.compile(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b")
"""A product name in capitals: an operation, a status, an action or a code."""

_NAMED = re.compile(
    r"`(alphalattice |python scripts/run_alphalattice\.py )?(?:--[a-z][a-z-]* \S+ )*"
    r"([a-z][a-z-]*)(?: ([a-z][a-z-]*))?((?: [^`\n]*)?)`"
)


def _cli_options() -> dict[tuple[str, str], set[str]]:
    """Each ``(noun, verb)`` the CLI parses, ``verb`` empty for a noun alone, with its options."""

    surface = _parser_surface()
    return {
        name.partition(" ")[::2]: {
            key.rsplit("/", 1)[1] for key in surface if key.startswith(f"option:{name}/")
        }
        for entry in surface
        if (name := entry.removeprefix("command:")) and entry.startswith("command:")
    }


def named_commands(root: Path) -> list[str]:
    """Each command or flag a product text names in backticks that the CLI does not have.

    A phrase is a command when it starts with a noun the CLI has, with the root command's
    prefix, or with a word and then a flag: refusal words named `capabilities --operation`
    after the command had gone, and a noun the CLI no longer has is exactly that case.

    Args:
        root: The checkout.

    Returns:
        One line per unknown command or flag, naming the text that names it.
    """

    options = _cli_options()
    nouns = {noun for noun, _verb in options}
    verbs = {verb for _noun, verb in options if verb}
    names = _code_names(root)
    out: list[str] = []
    for base in _NAMING_TEXTS:
        start = root / base
        paths = [start] if start.is_file() else sorted(start.rglob("*"))
        for path in paths:
            if path.suffix not in {".py", ".md", ".toml"} or "__pycache__" in path.parts:
                continue
            named = _fact(root, "named", path, _named_phrases)
            if named is None:
                continue
            candidates, phrases = named
            relative = path.relative_to(root).as_posix()
            guide = path.suffix != ".py"
            out.extend(_retired_names(relative, candidates, names) if guide else ())
            for phrase in phrases:
                _prefix, noun, verb, rest = phrase
                flags = [token.split("=", 1)[0] for token in rest.split() if token.startswith("--")]
                if noun not in nouns:
                    if _a_command(tuple(phrase), guide=guide, verbs=verbs):
                        out.append(f"{relative} names `{noun}`, a command the CLI does not have")
                    continue
                command = (noun, verb or "")
                if command not in options:
                    out.append(f"{relative} names `{noun} {verb}`, a command the CLI does not have")
                    continue
                for flag in flags:
                    if flag not in options[command]:
                        named = f"{noun} {verb} {flag}" if verb else f"{noun} {flag}"
                        out.append(f"{relative} names `{named}`, a flag the CLI does not have")
    return out


def _named_phrases(data: bytes) -> list[Any] | None:
    """One text's backticked capitalised names and command phrases; None when it has no backtick."""
    text = structural.file_text(data, errors="replace")
    if "`" not in text:
        return None
    return [
        sorted(set(re.findall(r"`([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)`", text))),
        [list(match.groups()) for match in _NAMED.finditer(text)],
    ]


def _code_names(root: Path) -> set[str]:
    """Every capitalised name the code has; a guide naming another names a retired one."""
    return {
        name
        for code in (root / "src", root / "scripts")
        for path in (code.rglob("*") if code.is_dir() else ())
        if path.suffix in {".py", ".json", ".js", ".cjs"} and "__pycache__" not in path.parts
        for name in _fact(
            root,
            "names",
            path,
            lambda data: sorted(set(_NAME.findall(structural.file_text(data, errors="replace")))),
        )
    }


def _retired_names(relative: str, candidates: list[str], names: set[str]) -> list[str]:
    """Each capitalised name a guide gives in backticks that the code no longer has."""
    return [
        f"{relative} names `{name}`, a name the product does not have"
        for name in candidates
        if name not in names and not name.startswith(_OUTSIDE_NAMES)
    ]


def _a_command(phrase: tuple[str, ...], *, guide: bool, verbs: set[str]) -> bool:
    """Whether a phrase whose first word is no CLI noun still reads as a command.

    With the root command's prefix it does. A word and then a flag does, and in a guide a noun
    and a CLI verb with no prefix does too, unless the word is a tool outside the product.
    """
    prefix, noun, verb, rest = phrase
    outside = noun in _OUTSIDE_TOOLS
    retired = guide and verb in verbs and not outside
    flagged = verb is None and rest.lstrip().startswith("--") and not outside
    return bool(prefix) or retired or flagged


def _goal_store_receivers(constructor: ast.FunctionDef) -> set[str]:
    """Resolve only attributes assigned from explicitly typed GoalStore parameters."""
    stores = {
        a.arg
        for a in constructor.args.args
        if isinstance(a.annotation, ast.Name) and a.annotation.id == "GoalStore"
    }
    receivers = set()
    for node in ast.walk(constructor):
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            targets = target.elts if isinstance(target, ast.Tuple) else [target]
            values = node.value.elts if isinstance(node.value, ast.Tuple) else [node.value]
            for assigned, value in zip(targets, values, strict=False):
                if (
                    isinstance(value, ast.Name)
                    and value.id in stores
                    and isinstance(assigned, ast.Attribute)
                ):
                    receivers.add(ast.unparse(assigned))
    return receivers


def _goal_records(tree: ast.AST) -> set[int]:
    """Dictionaries published to the typed Goal store are records, not requests."""
    records: set[int] = set()
    for owner in (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)):
        constructor = next(
            (n for n in owner.body if isinstance(n, ast.FunctionDef) and n.name == "__init__"), None
        )
        if constructor is None:
            continue
        receivers = _goal_store_receivers(constructor)
        for node in ast.walk(owner):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "attribute"
                and ast.unparse(node.func.value) in receivers
            ):
                records.update(id(arg) for arg in node.args if isinstance(arg, ast.Dict))
    return records


def incomplete_offers(root: Path) -> list[str]:
    """Each next request an owner offers without a field its operation requires.

    A field the reader must choose is written as None, so the CLI shows the request as a
    template naming it; an absent one is a mistake. A request built with ``**`` takes fields
    this check cannot see, and is left to the owner.

    Args:
        root: The checkout.

    Returns:
        One line per offered request that neither fills nor names a required field.
    """

    from alphalattice.interface.local_application.operations import OPERATIONS, fields

    out: list[str] = []
    for path in sorted((root / "src/alphalattice").rglob("*.py")):
        for lineno, operation, written in _fact(root, "offers", path, _offered_requests):
            if operation not in OPERATIONS:
                continue
            for name in sorted(fields(operation)[0] - set(written)):
                relative = path.relative_to(root).as_posix()
                out.append(
                    f"{relative}:{lineno} offers {operation} without its required "
                    f"{name}; write it, or None for the reader's choice"
                )
    return out


def _offered_requests(data: bytes) -> list[list[Any]]:
    """One file's offered requests: each dictionary naming an operation, outside a Goal record,
    as its line, operation and the field names it writes."""
    text = structural.file_text(data)
    if '"operation"' not in text:
        return []
    tree = ast.parse(text)
    records = _goal_records(tree)
    found: list[list[Any]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Dict) or None in node.keys or id(node) in records:
            continue
        written = {
            key.value: value
            for key, value in zip(node.keys, node.values, strict=True)
            if isinstance(key, ast.Constant) and isinstance(key.value, str)
        }
        value = written.get("operation")
        operation = value.value if isinstance(value, ast.Constant) else None
        if isinstance(operation, str):
            found.append([node.lineno, operation, sorted(written)])
    return found


_TEXT_AS_CODE_ROOTS = (
    "src/alphalattice/control/product_host",
    "src/alphalattice/interface/local_application",
)


def text_served_as_code(root: Path) -> list[str]:
    """Each place an exception's text (``str(error)`` of an ``except ... as error``) is served
    as a failure code: a ``failure_code`` key or keyword, or the code of ``refused(...)``.
    The owner's code is ``public_failure(error, fallback)``; a comparison of the text
    with known codes is not serving it."""

    found: list[str] = []
    for base in _TEXT_AS_CODE_ROOTS:
        for path in sorted((root / base).rglob("*.py")):
            for lineno in _fact(root, "text-as-code", path, _texts_served):
                relative = path.relative_to(root).as_posix()
                found.append(
                    f"{relative}:{lineno} serves an exception's text as a failure "
                    "code; answer public_failure(error, fallback)"
                )
    return found


def _texts_served(data: bytes) -> list[int]:
    """The lines in one file where a caught exception's text is served as a failure code."""
    tree = ast.parse(structural.file_text(data))
    caught = {
        node.name for node in ast.walk(tree) if isinstance(node, ast.ExceptHandler) and node.name
    }

    def text_of(value: ast.expr | None) -> bool:
        if isinstance(value, ast.Subscript):
            value = value.value
        return (
            isinstance(value, ast.Call)
            and isinstance(value.func, ast.Name)
            and value.func.id == "str"
            and len(value.args) == 1
            and isinstance(value.args[0], ast.Name)
            and value.args[0].id in caught
        )

    lines: list[int] = []
    for node in ast.walk(tree):
        served: list[ast.expr | None] = []
        if isinstance(node, ast.Dict):
            served = [
                value
                for key, value in zip(node.keys, node.values, strict=True)
                if isinstance(key, ast.Constant) and key.value == "failure_code"
            ]
        elif isinstance(node, ast.Call):
            served = [k.value for k in node.keywords if k.arg == "failure_code"]
            if isinstance(node.func, ast.Name) and node.func.id == "refused" and node.args:
                served.append(node.args[0])
        lines.extend(value.lineno for value in served if value is not None and text_of(value))
    return lines


def _keeps_facts(scan: Any) -> Any:
    """Run ``scan(root)`` with its per-file facts kept across runs when the gate names a store
    (``structural.FileFacts``), keyed by this module's own code, so any change to how a fact is
    derived is a miss; ``LAST_SCAN_CACHE`` then says how they were served and the result's
    digest, so a cached and an uncached run can be compared byte for byte."""

    @functools.wraps(scan)
    def kept(root: Path) -> list[str]:
        global _FACTS, LAST_SCAN_CACHE
        version = structural.loaded_identity(sys.modules[__name__], structural)
        _FACTS = facts = structural.FileFacts(root, "operation-registry", version)
        result: list[str] | None = None
        try:
            result = cast(list[str], scan(root))
            return result
        finally:
            _FACTS = None
            served = facts.close(returned=result is not None)
            digest = hashlib.sha256(json.dumps(result).encode()).hexdigest()[:16]
            LAST_SCAN_CACHE = f"{served} result {digest}"

    return kept


@_keeps_facts
def problems(root: Path) -> list[str]:
    """What disagrees with the registry at ``root``; empty when every name agrees."""

    from alphalattice.interface.local_application import activity  # lazy: contract checks.
    from alphalattice.interface.local_application.operations import (
        ALTERNATIVES,
        COMMANDS,
        COMMON_PATH,
        HELP_GROUPS,
        OPERATIONS,
        flag_name,
        table_text,
    )
    from alphalattice.interface.local_application.portfolio_research import (
        PortfolioResearchOperationRequest,
        PortfolioResearchRequestDocument,
    )

    known = set(OPERATIONS)
    out: list[str] = []
    declared_table = table_text()
    cli_operations = sorted(known - set(json.loads(declared_table)["internal"]))
    if sorted(op for ops in COMMANDS.values() for op in ops) != cli_operations:
        out.append("a public operation has no CLI command, or two")
    for (noun, verb), ops in sorted(COMMANDS.items()):
        selectors = [PortfolioResearchOperationRequest.field_contract(op)[0] for op in ops]  # type: ignore[arg-type]
        if len(ops) > 1 and any(
            a <= b for i, a in enumerate(selectors) for b in selectors[i + 1 :]
        ):
            out.append(f"{noun} {verb}: its operations' required selectors do not tell them apart")
        for op in ops:
            named = [flag_name(f) for f in PortfolioResearchOperationRequest.field_contract(op)[1]]  # type: ignore[arg-type]
            flags = [n for n in named if n != "file"]
            if len(flags) != len(set(flags)):
                out.append(f"{noun} {verb} ({op}): two fields share one flag")
    # An exactly-one rule names only the request's own fields.
    for operation, groups in sorted(ALTERNATIVES.items()):
        allowed = PortfolioResearchOperationRequest.field_contract(operation)[1]  # type: ignore[arg-type]
        for name in sorted({name for group in groups for name in group} - set(allowed)):
            out.append(f"{operation}'s alternatives name {name}, which it does not take")
    # The help lists each object the CLI has once, and its common path only commands.
    grouped = sorted(noun for _group, nouns in HELP_GROUPS for noun, _purpose in nouns)
    objects = {noun for noun, _verb in (*COMMANDS, *cli.CLIENT_COMMANDS)} | {
        name.partition(" ")[0] for name in ROOT_COMMANDS
    }
    if grouped != sorted(objects):
        out.append(f"the help's groups list objects other than each once: {grouped}")
    for command in COMMON_PATH:
        noun, _space, verb = command.partition(" ")
        if (noun, verb) not in COMMANDS and (noun, verb) not in cli.CLIENT_COMMANDS:
            out.append(f"the help's common path names {command}, which the CLI does not have")
    for operation in OPERATIONS:
        try:
            PortfolioResearchOperationRequest.field_contract(operation)  # type: ignore[arg-type]
        except KeyError:
            out.append(f"{operation} has no field contract")
    dataclass_names = {f.name for f in dataclass_fields(PortfolioResearchOperationRequest)}
    document_names = set(PortfolioResearchRequestDocument.model_fields)
    for name in sorted(dataclass_names ^ document_names):
        out.append(f"request field {name} is in one field list and not the other")

    def unknown(label: str, names: Iterable[object]) -> None:
        for name in sorted({str(n) for n in names} - known):
            out.append(f"{label} names {name}, which is not an operation")

    unknown("the Host's routes", _route_operations(root))
    for label in ("READ_OPERATIONS", "OBSERVED_OPERATIONS"):
        unknown(f"activity.{label}", getattr(activity, label))
    for label, value in _goal_set_operations(root).items():
        unknown(f"goals.{label}", value)
    for name, files in sorted(_offered(root).items()):
        if name not in known:
            out.append(f"{', '.join(sorted(files))} offers {name}, which is not an operation")
    out.extend(text_served_as_code(root))
    out.extend(tool_table.problems(root))
    out.extend(requests_page.problems(root))
    out.extend(named_commands(root))
    out.extend(incomplete_offers(root))
    out.extend(userspace_problems(root))
    table = root / "src/alphalattice/interface/local_application/operations.json"
    if not table.is_file() or table.read_text(encoding="utf-8") != declared_table:
        out.append(
            "operations.json is not the registry's table (the CLI reads it): "
            "python -m devtools.architecture.operation_registry --write"
        )
    return out


def _client_required(noun: str, verb: str) -> list[str]:
    """What one of the client's own commands needs, as its parser declares it: each required option
    with a value, and the instance it is asked about last."""

    def child(parser: argparse.ArgumentParser, name: str) -> argparse.ArgumentParser:
        found = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
        chosen: argparse.ArgumentParser = found.choices[name]
        return chosen

    command = child(child(cli.command_parser(), noun), verb)
    required = [a.option_strings[0] for a in command._actions if a.required and a.option_strings]
    # A required choice of one option among several: its first option stands for it.
    required += [
        group._group_actions[0].option_strings[0]
        for group in command._mutually_exclusive_groups
        if group.required
    ]
    asked = [a for a in command._actions if a.required and not a.option_strings]
    return [*(a for option in sorted(required) for a in (option, "x")), *("x" for _ in asked)]


_OFFLINE_CASES: Final[dict[tuple[str, str], list[tuple[str, list[str], int, str]]]] = {
    ("problem", "report"): [
        ("unsafe summary", ["--output", "x", "--sentence", "private text"], 1, "INVALID_INPUT"),
        ("a missing field", [], 1, "INVALID_INPUT"),
    ],
    ("answer", "show"): [
        ("no saved file", ["--file", "absent.answer.json"], 1, "INVALID_INPUT"),
        ("a missing field", [], 1, "INVALID_INPUT"),
    ],
    # It answers from the registry alone: a real operation, and no Host.
    ("schema", "show"): [
        ("an operation without a Host", ["STATUS"], 0, "OK"),
        ("the operation map without a Host", [], 0, "OK"),
        ("an unknown operation", ["no-such-operation"], 1, "INVALID_INPUT"),
    ],
    # It restores from the backup root alone, a restore the entry composes as it does
    # `serve`; nothing under src imports the Host, so the walk composes neither and the client
    # refuses by name (the backup tests run the real restore).
    ("backup", "restore"): [
        ("no Host", ["--dir", "x"], 2, "REFUSED"),
        ("a missing field", [], 1, "INVALID_INPUT"),
    ],
    # A model's files are the checkout's (EX): the walk names none, and each refuses by name.
    ("model", "scaffold"): [
        ("no declaration", ["--file", "absent.model.yaml"], 1, "INVALID_INPUT"),
        ("a missing field", [], 1, "INVALID_INPUT"),
    ],
    ("model", "check"): [
        ("no such model", ["absent_model"], 1, "INVALID_INPUT"),
        ("a missing field", [], 1, "INVALID_INPUT"),
    ],
    # The sandbox is the entry's, as a restore is: the walk composes none and the client refuses.
    ("model", "sandbox"): [
        ("no sandbox composed", ["absent_model"], 2, "REFUSED"),
        ("a missing field", [], 1, "INVALID_INPUT"),
    ],
    # A plugin's writing and checks are the entry's, as the sandbox is: the walk composes none.
    ("plugin", "new"): [
        ("no plugin composed", ["absent-plugin"], 2, "REFUSED"),
        ("a missing field", [], 1, "INVALID_INPUT"),
    ],
    ("plugin", "library"): [
        ("no plugin composed", ["absent-plugin"], 2, "REFUSED"),
        ("a missing field", [], 1, "INVALID_INPUT"),
    ],
    ("plugin", "record"): [
        ("no plugin composed", ["absent-plugin"], 2, "REFUSED"),
        ("a missing field", [], 1, "INVALID_INPUT"),
    ],
    ("plugin", "verify"): [
        ("no plugin composed", ["absent-plugin"], 2, "REFUSED"),
        ("a missing field", [], 1, "INVALID_INPUT"),
    ],
    ("model", "new"): [
        ("no plugin composed", ["absent-model"], 2, "REFUSED"),
        ("a missing field", [], 1, "INVALID_INPUT"),
    ],
    ("strategy", "new"): [
        ("no plugin composed", ["absent-strategy"], 2, "REFUSED"),
        ("a missing field", [], 1, "INVALID_INPUT"),
    ],
    # With nothing named it says what each kind of strategy needs, so nothing is missing.
    ("strategy", "check"): [
        ("no plugin composed", ["absent-strategy"], 2, "REFUSED"),
        ("no plugin composed, and nothing named", [], 2, "REFUSED"),
    ],
    # The walk runs as a shell outside any agent session (`walk`): there is no session to bind,
    # so the client refuses by name and writes nothing.
    ("session", "bind"): [
        ("no agent session", [], 1, "INVALID_INPUT"),
    ],
    # The person's own shell, in the walk's empty folder: no project up from it holds the
    # product's declarations, so the client refuses by name and removes nothing.
    ("session", "unbind"): [
        ("no project", [], 2, "REFUSED"),
    ],
}
"""How each of the client's offline commands answers the walk's empty workspace."""


def walk(root: Path) -> list[str]:
    """Every command against a workspace no Host serves, and with a required field missing.

    It runs as a shell outside any agent session, whichever session runs the gate: a session
    would bind (`session bind`) and print its bound workspace's commands clean. It runs
    in its empty folder, never the checkout, whose binding the person's `session unbind` would
    remove.
    """

    with contextlib.ExitStack() as outside:
        session_variables = dict.fromkeys(variable for _vendor, variable in AGENT_SESSION_VARIABLES)
        outside.enter_context(override(Change("operation-registry-unbound", session_variables)))
        # Each answer prints its command prefix, found on PATH: one lookup per name for the
        # walk's whole run, not one PATH scan per answer (179 scans, 1.3 s of the guard).
        outside.enter_context(mock.patch("shutil.which", functools.cache(shutil.which)))
        # A command that may start the Host is asked with none to be had: a start here would run a
        # real service in a folder this walk removes, ten times over, 2 s each.
        starter = HOST_STARTER.set(lambda _workspace: HostStartOutcome.REFUSED)
        outside.callback(HOST_STARTER.reset, starter)
        return _walk(root, cli)


def _unexpected_diagnostic_path(
    text: str, answer: dict[str, Any], outcome: str, empty: str, again: str
) -> bool:
    """Allow only the owner's checked-workspace context, its exact no-Host recovery words and the
    line sent, printed to send `again`."""
    checked = dict(answer)
    context = answer.get("context")
    if isinstance(context, dict) and context.get("workspace") == empty:
        checked["context"] = {k: v for k, v in context.items() if k != "workspace"}
    failure_code = answer.get("failure_code")
    if outcome == "NO_HOST" and failure_code == "local_client.service_not_running":
        line = LINE_AGAIN.set(lambda: again)
        refusal, recovery = client_failure(failure_code, {}, None, 0, False, Path(empty))
        LINE_AGAIN.reset(line)
        if (
            answer.get("detail") == refusal.detail
            and answer.get("next_action") == refusal.next_action
            and answer.get("next_requests") == recovery.get("next_requests")
            and answer.get("next_commands") == recovery.get("next_commands")
        ):
            for own in ("detail", "next_requests", "next_commands"):
                checked.pop(own)
    elif outcome == "NO_HOST" and isinstance(failure_code, str):
        detail = host_checked(str(worded(client_refusal(failure_code).detail)), Path(empty))
        if answer.get("detail") == detail:
            checked["detail"] = ""
    remaining = json.dumps(checked)
    previous = "\n".join(text.strip().splitlines()[:-1])
    return (
        "Traceback" in text
        or empty in previous
        or empty in remaining
        or json.dumps(empty)[1:-1] in remaining
    )


def _walk(root: Path, cli: Any) -> list[str]:
    from alphalattice.interface.local_application.operations import (
        COMMANDS,
        GRAMMAR,
        fields,
        flag_name,
    )

    def required_arguments(op: str) -> list[str]:
        """The operation's required fields as its command takes them; the positional last."""
        named = sorted(fields(op)[0])
        shown = GRAMMAR[op].positional
        flags = dict.fromkeys(f"--{flag_name(n)}" for n in named if n != shown)
        return [*(a for f in flags for a in (f, "x")), *(["x"] if shown in named else [])]

    out: list[str] = []
    commands: list[tuple[str, str, list[str]]] = [
        *((noun, verb, _client_required(noun, verb)) for noun, verb in sorted(cli.CLIENT_COMMANDS)),
        *(
            (noun, verb, required_arguments(op))
            for (noun, verb), ops in sorted(COMMANDS.items())
            for op in ops
        ),
    ]
    with tempfile.TemporaryDirectory() as folder, contextlib.chdir(folder):
        empty = os.getcwd()  # the physical spelling agrees with the CLI's resolved workspace
        for noun, verb, given in commands:
            cases = [("no Host", given, 4, "NO_HOST")]
            if given:
                cases.append(("a missing field", given[2:], 1, "INVALID_INPUT"))
            if (noun, verb) in cli.OFFLINE_COMMANDS:
                cases = _OFFLINE_CASES[(noun, verb)]
            for label, arguments, code, outcome in cases:
                printed = io.StringIO()
                line = ["--workspace", empty, noun, *([verb] if verb else []), *arguments]
                with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(io.StringIO()):
                    try:
                        exit_code = cli.main(line, serve=lambda _: 99)
                    except SystemExit as stop:
                        exit_code = int(stop.code or 0)
                text = printed.getvalue()
                lines = text.strip().splitlines()
                answer = json.loads(lines[-1]) if lines else {}
                if exit_code != code or answer.get("outcome") != outcome:
                    out.append(
                        f"{noun} {verb} ({label}): exit {exit_code}, {answer.get('outcome')}; "
                        f"expected {code}, {outcome}"
                    )
                elif not answer.keys() >= _ENVELOPE:
                    out.append(
                        f"{noun} {verb} ({label}): the envelope lacks {_ENVELOPE - answer.keys()}"
                    )
                elif _unexpected_diagnostic_path(
                    text, answer, outcome, empty, cli._same_line(line, None)
                ):
                    out.append(f"{noun} {verb} ({label}): the answer carries a traceback or a path")
    return out


def main() -> int:
    root = Path(__file__).resolve().parents[3]
    if sys.argv[1:] == ["--write-surface"]:
        path = root / SURFACE
        manifest = json.loads(path.read_bytes())
        live = agent_surface(root)
        for key, value in manifest["entries"].items():
            if not _compatible(value, live.get(key)):
                live[key] = value
        manifest["entries"] = live
        path.write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
        )
        return 0
    if sys.argv[1:] == ["--write"]:
        try:
            brought = tool_table.write(root)
        except tool_table.ToolRefused as error:
            print(error)
            return 1
        command = [sys.executable, "-m", "devtools.architecture.operation_registry", "--write"]
        if brought:  # this process read the front as it was: one that starts now reads the new rows
            return int(spawn.run(command, cwd=root).returncode)
        from alphalattice.interface.local_application.operations import TABLE, table_text

        TABLE.write_bytes(table_text().encode("utf-8"))
        # the requests page, the interfaces and the command reference are read from the table just
        # written
        requests_page.write(root)
        command[2] = "devtools.architecture.interface_registry"
        if refused := spawn.run(command, cwd=root).returncode:
            return int(refused)
    # The checkout command composes the same walk the gate uses. Its other
    # checks are selected only by the gate itself.
    compose_walk = run_path(str(root / "scripts/check_playpen.py"))["_walk_operation_registry"]
    found = problems(root) + compose_walk(walk)
    for line in found:
        print(line)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
