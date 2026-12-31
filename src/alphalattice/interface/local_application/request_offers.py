"""Collect named owner offers and quote their commands for the CLI."""

from __future__ import annotations

import json
import os
import re
import shlex
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Final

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


def found_offers(body: dict[str, Any]) -> list[tuple[str, str | None, str | None, dict[str, Any]]]:
    """Each request an answer offers as it stands there: its name, its item's identifier, the
    place of its part, and the request; the same named request offered twice is found once."""
    found: list[tuple[str, str | None, str | None, dict[str, Any]]] = []
    seen: set[str] = set()

    def walk(value: Any, place: str | None, depth: int) -> None:
        if isinstance(value, dict):
            for field in ("next_requests", "next_templates"):
                offered = value.get(field)
                if not isinstance(offered, dict):
                    continue
                named = next((str(value[f]) for f in _ITEM_IDENTIFIERS if value.get(f)), None)
                for name, request in offered.items():
                    if not isinstance(request, dict) or (
                        field == "next_templates" and not request.get("operation")
                    ):
                        continue  # CLI-only templates describe a command and choices, not a request
                    key = json.dumps((name, request), sort_keys=True, default=str)
                    if key not in seen:
                        seen.add(key)
                        found.append((name, named, place, request))
            parts = [
                (key, inner)
                for key, inner in value.items()
                if key not in {"next_requests", "next_templates"}
            ]
        elif isinstance(value, list):
            parts = [(str(index), inner) for index, inner in enumerate(value)]
        else:
            return
        if depth < _OFFER_DEPTH:
            for key, inner in parts:
                walk(inner, key if place is None else f"{place}.{key}", depth + 1)

    walk(body, None, 0)
    return found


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
    found = found_offers(body)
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
    if safe:
        return part
    return "'" + re.sub(r"['\u2018-\u201b]", lambda quote: quote[0] * 2, part) + "'"


def _powershell_native_argument(part: str) -> str:
    """Preserve one Win32 argument through PowerShell's legacy native binder."""
    wrapped = not part or " " in part or "\t" in part
    # A pair of quotes inside the Win32 delimiters yields one literal quote. It
    # also leaves PowerShell's quote count balanced across whitespace.
    quote = '""' if wrapped else r"\""
    word = re.sub(r'(\\*)"', lambda match: match[1] * 2 + quote, part)
    if wrapped:
        # The C runtime consumes backslashes before the closing delimiter in pairs.
        trailing = len(word) - len(word.rstrip("\\"))
        word = '"' + word + "\\" * trailing + '"'
    literal = re.sub(r'[`$"\u201c\u201d\u201e]', r"`\g<0>", word)
    return '"' + literal.replace("\r", "`r").replace("\n", "`n") + '"'


def join(parts: list[str], quoting: str, *, native: bool = False) -> str:
    """One command line from its parts, each quoted as the shell reads it back.

    PowerShell takes single quotes (a quote doubled inside), quotes a leading ``@``, which it
    would read as splatting, and runs a quoted program through ``&``; POSIX takes `shlex`.

    Args:
        parts: The program and its arguments.
        native: The parts invoke a native executable and may need Win32 argument escaping.
        quoting: ``powershell`` or ``posix``.

    Returns:
        The command line.
    """
    if quoting == "powershell":
        if native and any(character in part for part in parts[1:] for character in '"\r\n'):
            # Win32 quoting survives the legacy binder used by Windows PowerShell. Scope that
            # binder to this call for newer PowerShell, and encode newlines as shell escapes.
            arguments = " ".join(_powershell_native_argument(part) for part in parts[1:])
            return (
                "& { $PSNativeCommandArgumentPassing = 'Legacy'; "
                f"& {_powershell(parts[0])} {arguments} }}"
            )
        quoted = [_powershell(str(part)) for part in parts]
        return ("& " if quoted and quoted[0].startswith("'") else "") + " ".join(quoted)
    if parts and os.name == "nt":
        parts = [str(parts[0]).replace("\\", "/"), *parts[1:]]
    return " ".join(shlex.quote(str(part)) for part in parts)


_ANY_SHELL_WORD: Final = re.compile(r"[\w.:/=,@+-]+")
_ANY_SHELL_QUOTED: Final = re.compile(r"(?!.*\\\\)[^\"`$%!\r\n]*[^\"`$%!\r\n\\]")


def typed(parts: list[str]) -> str:
    """One line for a person's own terminal. On Windows nothing says whether that is PowerShell,
    cmd or Git Bash, and all three read a plain word and a double-quoted one alike; a line with a
    part that one of them would expand, or whose program needs quotes, is `join`'s for the
    `shell`."""
    words = [part if _ANY_SHELL_WORD.fullmatch(part) else f'"{part}"' for part in parts]
    alike = all(
        word == part or _ANY_SHELL_QUOTED.fullmatch(part)
        for word, part in zip(words, parts, strict=True)
    )
    if os.name != "nt" or not alike or words[0] != parts[0]:
        return join(parts, shell(), native=True)
    return " ".join(words)


_POWERSHELL_WORD: Final = re.compile(r"'((?:[^'\u2018-\u201b]|(['\u2018-\u201b])\2)*)'|(\S+)")


def split(line: str, quoting: str) -> list[str] | None:
    """The parts of a line `join` made, as its shell reads them back; None for any other line, or
    one these rules would not write again letter for letter."""
    if quoting == "powershell":
        found = _POWERSHELL_WORD.finditer(line.removeprefix("& "))
        parts = [word[3] or re.sub(r"(['\u2018-\u201b])\1", r"\1", word[1] or "") for word in found]
    else:
        try:
            parts = shlex.split(line)
        except ValueError:
            return None
    return parts if parts and join(parts, quoting) == line else None


STAND_IN: Final = re.compile(r"<[^<>]+>")
"""What stands in an offer where its reader is to write: `<what to write>`."""


def stand_in(line: str, part: str, name: str, quoting: str) -> str | None:
    """A line `join` made with one argument left as `<name>`, for its caller to put back; None
    when the line does not hold that argument."""
    forms = (
        (_powershell(part), _powershell_native_argument(part))
        if quoting == "powershell"
        else (shlex.quote(part),)
    )
    held = next((form for form in forms if form in line), None)
    return None if held is None else line.replace(held, f'"<{name}>"', 1)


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
        path_value = (
            operand and "://" not in operand and operand != "-" and not STAND_IN.fullmatch(operand)
        )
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
