"""Collect named owner offers and quote their commands for the CLI."""

from __future__ import annotations

import json
import os
import re
import shlex
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from alphalattice.interface.local_application.cli_invocation import environment
from alphalattice.interface.local_application.thin_cli import WORKSPACE_OPTION

_ITEM_IDENTIFIERS = (
    "entry_id",
    "task_id",
    "case_token",
    "review_publication_hash",
    "feature_trial_id",
)
"""What names a listed item's requests apart when two items offer one name: a history row by
its entry, since one Task can have two reviews."""
_OFFER_DEPTH = 5
"""How deep the collector looks for offered requests: `workspace show`'s are three parts down
(`intents.0.flows.factor`), and a deeper part offers none."""


def offered_requests(
    body: dict[str, Any], operation: str | None = None
) -> dict[str, dict[str, Any]]:
    """Every next request an answer offers, wherever it sits.

    The top level's by their names; a nested part's (each of the pending decisions, each flow
    of `workspace show`'s intents) by its name, or, where two offer one name, by the name and
    the part's identifier (``recovery:<task_id>``), or its place (``decisions.2``,
    ``intents.0.flows.factor``) when it has none. The same named request offered twice is
    listed once; distinct printed aliases remain sendable;
    two items that name theirs alike keep both, each by its place.

    Args:
        body: The owner's answer.
        operation: A legacy operation-only continuation; explicit actions collect all.

    Returns:
        Each offered request by the name ``--action`` takes.
    """
    found: list[tuple[str, str | None, str | None, dict[str, Any]]] = []
    seen: set[str] = set()

    def walk(value: Any, place: str | None, depth: int) -> None:
        if isinstance(value, dict):
            offered = value.get("next_requests")
            if isinstance(offered, dict):
                named = next((str(value[f]) for f in _ITEM_IDENTIFIERS if value.get(f)), None)
                for name, request in offered.items():
                    key = json.dumps((name, request), sort_keys=True, default=str)
                    if isinstance(request, dict) and key not in seen:
                        seen.add(key)
                        found.append((name, named, place, request))
            parts = [(key, inner) for key, inner in value.items() if key != "next_requests"]
        elif isinstance(value, list):
            parts = [(str(index), inner) for index, inner in enumerate(value)]
        else:
            return
        if depth < _OFFER_DEPTH:
            for key, inner in parts:
                walk(inner, key if place is None else f"{place}.{key}", depth + 1)

    walk(body, None, 0)
    counts = Counter(name for name, _named, _place, _request in found)
    labels = [
        name if place is None or counts[name] == 1 else f"{name}:{named or place}"
        for name, named, place, _request in found
    ]
    # Two different requests under one label keep both, each by its place, never the first
    # alone: one Task's two reviews each offered their own export.
    clashes = Counter(labels)
    requests: dict[str, dict[str, Any]] = {}
    for label, (name, _named, place, request) in zip(labels, found, strict=True):
        requests[f"{name}:{place}" if clashes[label] > 1 and place is not None else label] = request
    if operation == "GOAL_SUBMIT" and "complete" in requests:
        peers = (q for name, q in requests.items() if name != "complete")
        if any(q.get("operation") == operation for q in peers):
            del requests["complete"]
    return requests


def _powershell(part: str) -> str:
    safe = bool(part) and part[0] != "@" and all(c.isalnum() or c in "-_.:/\\=" for c in part)
    return part if safe else "'" + part.replace("'", "''") + "'"


def join(parts: list[str], quoting: str) -> str:
    """One command line from its parts, each quoted as the shell reads it back.

    PowerShell takes single quotes (a quote doubled inside), quotes a leading ``@``, which it
    would read as splatting, and runs a quoted program through ``&``; POSIX takes `shlex`.

    Args:
        parts: The program and its arguments.
        quoting: ``powershell`` or ``posix``.

    Returns:
        The command line.
    """
    if quoting == "powershell":
        quoted = [_powershell(str(part)) for part in parts]
        return ("& " if quoted and quoted[0].startswith("'") else "") + " ".join(quoted)
    if parts and os.name == "nt":
        parts = [str(parts[0]).replace("\\", "/"), *parts[1:]]
    return " ".join(shlex.quote(str(part)) for part in parts)


_BUNDLE_PATH_FLAGS = frozenset(
    {
        WORKSPACE_OPTION,
        "--dir",
        "--file",
        "--with-requirements",
        "--overrides",
        "--constraints",
        "--build-constraints",
        "-b",
        "-c",
    }
)


def _bundle_word(value: str) -> str:
    if shlex.quote(value) == value and _powershell(value) == value:
        return value
    # Keep the root outside the quotes so PowerShell invokes a spaced executable
    # directly. Both shells concatenate the quoted and unquoted parts.
    drive, rest = os.path.splitdrive(value) if os.name == "nt" else ("", value)
    if value.startswith("//"):
        root = "//"
    elif rest.startswith("/"):
        root = drive + "/"
    else:
        root = ""
    # PowerShell treats curly apostrophes as delimiters too. An isolated
    # double-quoted fragment preserves each apostrophe in both shells.
    escaped = re.sub(r"['\u2018-\u201b]", lambda quote: f"""'"{quote[0]}"'""", value[len(root) :])
    return f"{root}'{escaped}'"


def bundle_command(parts: Sequence[str], *, cwd: Path | None = None) -> str:
    """Render a subagent route for Bash and PowerShell, independent of the caller's folder."""
    base = Path.cwd() if cwd is None else cwd
    words: list[str] = []
    path_flag = ""
    for index, part in enumerate(parts):
        flag, equals, operand = part.partition("=") if part.startswith("-") else ("", "", part)
        kind = path_flag or flag
        path_value = operand and "://" not in operand and operand != "-"
        path_source = operand.startswith(".") or any(mark in operand for mark in ("/", "\\"))
        if path_value and (
            kind in _BUNDLE_PATH_FLAGS
            or (kind == "--from" and (path_source or operand.endswith((".whl", ".zip", ".tar.gz"))))
            or (index == 0 and path_source)
        ):
            operand = Path(os.path.abspath(base / operand)).as_posix()
        words.append(f"{flag}={_bundle_word(operand)}" if equals else _bundle_word(operand or part))
        path_flag = (
            flag
            if not equals and not path_flag and (flag in _BUNDLE_PATH_FLAGS or flag == "--from")
            else ""
        )
    return " ".join(words)


def shell() -> str:
    """The shell printed commands are quoted for.

    ``ALPHALATTICE_SHELL`` (``powershell`` or ``posix``) when set; PowerShell on Windows
    outside a POSIX shell (Git Bash names itself in ``MSYSTEM``); POSIX otherwise.

    Returns:
        ``powershell`` or ``posix``.
    """
    chosen = environment().get("ALPHALATTICE_SHELL", "").strip().lower()
    if chosen in {"powershell", "posix"}:
        return chosen
    if os.name == "nt" and "MSYSTEM" not in environment():
        return "powershell"
    return "posix"
