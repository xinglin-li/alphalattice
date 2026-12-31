"""Every tool as the Plugins page says it: its declaration, what a person asks of it and the
commands its uses are counted by. Read from the tools' own folders when the page asks."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from functools import cache
from importlib import resources
from types import MappingProxyType
from typing import Any, Final, NamedTuple

from alphalattice.capabilities.domain_contracts.runtime_resources import (
    REQUESTS_RESOURCE,
    runtime_json,
)
from alphalattice.protocols.plugin_contract.tool_declaration import (
    NOTHING_WORKED_OUT,
    CommandsSpec,
    QuestionSpec,
    ToolShelf,
    ToolSpec,
    ToolWords,
)

_FORMS: Final = {"commands": CommandsSpec, "question": QuestionSpec}
"""The field that tells a declaration's form, and the form; any other is a whole one."""


class ShelfTool(NamedTuple):
    """One tool on the page."""

    id: str
    name: ToolWords
    shelf: ToolShelf
    commands: tuple[str, ...]
    says: Mapping[str, Sequence[str]]
    """What a person asks of it, by language."""
    takes: tuple[str, ...] = ()
    """What it can be asked about, for a tool that answers one question."""


def shelf_tools() -> tuple[ShelfTool, ...]:
    """Every tool this release ships, by its folder's name."""
    folders = resources.files("alphalattice.tools").iterdir()
    declared = {one.name: one / "tool.json" for one in folders if (one / "tool.json").is_file()}
    return tuple(shelf_tool(name, declared[name].read_bytes()) for name in sorted(declared))


def shelf_tool(folder: str, body: bytes) -> ShelfTool:
    """One tool by the declaration in its folder."""
    held: dict[str, Any] = json.loads(body)
    form = next((spec for field, spec in _FORMS.items() if field in held), ToolSpec)
    spec = form.model_validate_json(body)
    if isinstance(spec, CommandsSpec):
        return ShelfTool(folder, spec.name, spec.shelf, spec.commands, _asked(spec.commands))
    whole = spec.whole(folder) if isinstance(spec, QuestionSpec) else spec
    command, says = f"{whole.command.noun} {whole.command.verb}", whole.command.says
    takes = spec.takes if isinstance(spec, QuestionSpec) else ()
    asks = {"en": says.en, "zh": says.zh}
    return ShelfTool(folder, whole.name, whole.shelf, (command,), asks, takes)


@cache
def tools_by_command() -> Mapping[str, ShelfTool]:
    """Each tool by the command it is asked with, the first where it has several."""
    return MappingProxyType({one.commands[0]: one for one in shelf_tools()})


class MethodUse(NamedTuple):
    """One command whose answer rests on a method: the fields it gives by it, and when it does."""

    command: str
    fields: tuple[str, ...]
    when: ToolWords | None


@cache
def method_uses() -> Mapping[str, tuple[MethodUse, ...]]:
    """Each method that a tool's answer rests on, by its record, with every use of it as the tools
    declare it: two uses of one field stay two, told apart by the command or by when."""
    used: dict[str, list[MethodUse]] = {}
    for tool in shelf_tools():
        shelf = tool.shelf
        for one in () if shelf.methods == NOTHING_WORKED_OUT else shelf.methods:
            given: dict[str, list[str]] = {}
            for field in one.of:
                for command in shelf.given_by.get(field, tool.commands[:1]):
                    given.setdefault(command, []).append(field)
            used.setdefault(one.id, []).extend(
                MethodUse(command, tuple(fields), one.when) for command, fields in given.items()
            )
    return MappingProxyType({name: tuple(uses) for name, uses in used.items()})


def _asked(commands: Sequence[str]) -> dict[str, list[str]]:
    """Three things a person says for these commands, in each language: the first sentence of each
    in turn, then the second, so that no two ask the same where there are several."""
    said = [runtime_json(REQUESTS_RESOURCE)["commands"][one] for one in commands[:3]]
    return {
        language: [
            one for turn in zip(*(ways[language] for ways in said), strict=False) for one in turn
        ][:3]
        for language in ("en", "zh")
    }


__all__ = [
    "MethodUse",
    "ShelfTool",
    "method_uses",
    "shelf_tool",
    "shelf_tools",
    "tools_by_command",
]
