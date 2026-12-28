"""A library's map stays a map: the library asks, reads and tries again, and we never do."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

TEST_SCOPE = "whole-tree"
MAPS = Path("src/alphalattice/protocols/plugin_contract")
WORDS = {"__future__", "collections.abc", "datetime", "json", "typing"}
WORDS |= {"alphalattice.protocols.plugin_contract.data_source"}
"""All a map may import: no client, no parser, and the library itself never."""


SWITCHED_ON = re.compile(
    r"""["']?(sends_by["']?\s*[:=]\s*["']native|may_keep["']?\s*[:=]\s*false)""", re.IGNORECASE
)
"""What a declaration of ours may never say: that its code is not held to its hosts, or that its
rows may not be kept. A person's own source may say either."""


def faults(text: str) -> list[str]:
    """What makes a map more than one."""
    tree = ast.parse(text)
    imported = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    imported |= {
        one.name for node in ast.walk(tree) if isinstance(node, ast.Import) for one in node.names
    }
    tried = any(isinstance(node, ast.Try | ast.TryStar) for node in ast.walk(tree))
    return [
        *sorted(f"imports {name}" for name in imported - WORDS),
        *(["tries something again or hides a failure"] if tried else []),
        *(["has more than 100 lines"] if len(text.splitlines()) > 100 else []),
    ]


@pytest.mark.proves("plugin_contract.a_librarys_map_asks_nothing_itself")
def test_a_map_of_a_library_holds_no_client_no_parser_and_no_retry() -> None:
    """Every module that asks a library is held, and each way of being more is found."""
    maps = {
        path.name: path.read_text(encoding="utf-8")
        for path in sorted(MAPS.glob("*.py"))
        if path.name != "data_source.py" and "ASKS_LIBRARY" in path.read_text(encoding="utf-8")
    }
    assert {"akshare.py", "ccxt.py", "openbb.py"} <= maps.keys()
    assert {name: faults(text) for name, text in maps.items() if faults(text)} == {}
    planted = "import httpx\nfrom html import parser\ntry:\n    x = 1\nexcept OSError:\n    x = 2\n"
    assert faults(planted + "\n" * 100) == [
        "imports html",
        "imports httpx",
        "tries something again or hides a failure",
        "has more than 100 lines",
    ]


@pytest.mark.proves("plugin_contract.a_librarys_map_asks_nothing_itself")
def test_nothing_we_ship_goes_around_the_gate_or_keeps_what_it_may_not() -> None:
    """A source that is on for everyone is held to its hosts and its rows may be kept; each way of
    saying otherwise is found, in a declaration and in code."""
    shipped = [
        path
        for path in sorted(Path("src/alphalattice").rglob("*"))
        if path.suffix in {".json", ".py", ".toml"}
    ]
    assert [
        path.as_posix()
        for path in shipped
        if SWITCHED_ON.search(path.read_text(encoding="utf-8", errors="replace"))
    ] == []
    for planted in ('"sends_by": "native"', "sends_by='native'", '"may_keep": false'):
        assert SWITCHED_ON.search(planted)
