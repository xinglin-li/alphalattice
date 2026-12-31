"""What a person says for each command, checked, and the skill's requests page made from it.

``requests.json`` is the one home of both. ``operation_registry`` writes the page and says what is
missing: `search_docs` finds a command by these sentences, so one without them would never be found.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Final

DECLARED: Final = "src/alphalattice/interface/local_application/requests.json"
PAGE: Final = ".agents/skills/alphalattice-research/references/intents.md"
EACH: Final = 3
"""How many sentences a command has at least in each language; more where people ask for one thing
in ways that share no word."""
_HAN: Final = re.compile(r"[\u4e00-\u9fff]")
_NAMED: Final = re.compile(r"`([a-z][a-z -]*)`")


def missing(declared: Mapping[str, Any], commands: Sequence[str]) -> list[str]:
    """What `declared` lacks for `commands`, or holds for none of them."""
    said, ends, out = declared["commands"], declared["families"], []
    for name in commands:
        for language in ("en", "zh"):
            own = [one.strip() for one in said.get(name, {}).get(language, ())]
            right = [one for one in own if one and bool(_HAN.search(one)) == (language == "zh")]
            if len(set(right)) < EACH or len(set(right)) != len(own):
                out.append(
                    f"{DECLARED}: `{name}` needs {EACH} sentences or more in {language}, each once"
                )
        tasks = [one.strip() for one in said.get(name, {}).get("tasks", ("a task",))]
        if not tasks or len({one for one in tasks if one and not _HAN.search(one)}) != len(tasks):
            out.append(f"{DECLARED}: the tasks of `{name}` are English phrases, each once")
        out += _astray(said, name, commands)
    families = {name.partition(" ")[0] for name in commands}
    out += [
        f"{DECLARED}: the family `{name}` needs a clause on what it does not answer"
        for name in sorted(families - {name for name, clause in ends.items() if clause.strip()})
    ]
    out += [
        f"{DECLARED}: `{name}` is no command"
        for name in sorted({*said} - {*commands} | {*ends} - families)
    ]
    out += [
        f"{DECLARED}: what `{name}` does not answer names `{sent}`, which is no command"
        for name, clause in sorted(ends.items())
        for sent in _NAMED.findall(clause)
        if sent not in commands
    ]
    return out


def _astray(said: Mapping[str, Any], name: str, commands: Sequence[str]) -> list[str]:
    """What is wrong with the way from a step, or a second command for one thing, to the command
    that does the whole: it leads to one that stands by itself, and never round."""
    passed = [name]
    while named := [
        one for part in ("step_of", "same_as") if (one := said.get(passed[-1], {}).get(part))
    ]:
        if len(named) > 1 or named[0] in passed or named[0] not in commands:
            break
        passed.append(named[0])
    return [f"{DECLARED}: `{name}` is a part of `{one}`, which is no whole" for one in named[:1]]


def page(declared: Mapping[str, Any], commands: Sequence[str]) -> str:
    """The requests page: its text as declared, and its tables' rows, a row of a whole family
    with the help of each of its commands."""

    def cells(row: Mapping[str, str]) -> list[str]:
        if "family" not in row:
            return list(row.values())
        verbs = [name for name in sorted(commands) if name.partition(" ")[0] == row["family"]]
        return [
            row["asks"],
            "; ".join(f"`alphalattice {name} --help`" for name in verbs),
            row["note"],
        ]

    lines: list[str] = []
    for block in declared["guide"]:
        if "text" in block:
            lines += block["text"]
            continue
        rows = [block["columns"], ["---"] * len(block["columns"]), *map(cells, block["rows"])]
        lines += [f"| {' | '.join(row)} |" for row in rows]
    return "\n".join(lines)


def _read(root: Path) -> tuple[dict[str, Any], list[str]]:
    from alphalattice.interface.local_application import search_docs  # lazy: the live commands

    return json.loads((root / DECLARED).read_text(encoding="utf-8")), [*search_docs.commands()]


def problems(root: Path) -> list[str]:
    """What is missing, and whether the page differs from its declaration."""
    declared, commands = _read(root)
    if out := missing(declared, commands):
        return out
    if (root / PAGE).read_bytes() == page(declared, commands).encode("utf-8"):
        return []
    return [f"{PAGE} differs from {DECLARED}: run the operation registry with --write"]


def write(root: Path) -> None:
    """Write the page from its declaration."""
    (root / PAGE).write_bytes(page(*_read(root)).encode("utf-8"))
