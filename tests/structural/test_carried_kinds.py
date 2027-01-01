"""Every kind of event a Host may write is carried by a backup or left out of it with a reason."""

from __future__ import annotations

import ast
import json
from collections.abc import Iterator
from importlib import import_module
from pathlib import Path
from typing import Any, Final

import pytest

from alphalattice.foundation.data_layer import history_startup
from alphalattice.foundation.data_layer.carried_record import CARRIED, LEFT_OUT

pytestmark = pytest.mark.proves("data_layer.every_kind_of_event_is_carried_or_left_out_by_name")
TEST_SCOPE = "whole-tree"
TEST_SOURCE = "src/alphalattice/foundation/data_layer/carried_record.py"
SRC = Path(__file__).parents[2] / "src"
TABLED: Final = {
    "alphalattice.control.product_host.composition.roads": ("_EVENTS",),
    "alphalattice.foundation.data_layer.directions": ("_DEFINITIONS",),
    "alphalattice.foundation.data_layer.history_file_sets": (
        "SET_ENTERED",
        "SET_ENDED",
        "SET_SAID",
    ),
    "alphalattice.foundation.data_layer.history_startup": ("STEPS", "FACTS"),
    "alphalattice.foundation.data_layer.history_work_facts": ("_DEFINITIONS",),
    "alphalattice.foundation.data_layer.list_updates": (),  # of a table of `Forms`, read by itself
    "alphalattice.foundation.data_layer.log": (),  # a later version of a kind that is registered
    "alphalattice.foundation.data_layer.scripts": ("_DEFINITIONS",),
    "alphalattice.foundation.data_layer.upgrade": ("PROGRESS", "INPUT_FACTS"),
    "alphalattice.foundation.data_layer.work_words": ("_DEFINITIONS",),
    "alphalattice.foundation.market_data_ops.storage.price_basis": ("BASIS",),
    "alphalattice.foundation.market_data_ops.storage.sector_readings": ("_FORMS",),
    "alphalattice.foundation.market_data_ops.storage.world": ("UNIVERSE_EVENTS",),
}
"""The modules that register by a variable the kinds of a table of theirs, or a few they name."""


def _named(node: ast.AST) -> ast.expr | None:
    """The name of the kind of event `node` registers, where it registers one."""
    if isinstance(node, ast.Call) and ast.unparse(node.func).split(".")[-1].startswith("define"):
        said = {word.arg: word.value for word in node.keywords}
        after = [*node.args[1:], said.get("name")]
        for family, name in [*zip(node.args, after, strict=False), (said.get("family"), after[-1])]:
            if isinstance(family, ast.Constant) and family.value == "event_type":
                return name
    if isinstance(node, ast.Dict):
        fields = {k.value: v for k, v in zip(node.keys, node.values, strict=True) if _word(k)}
        family = fields.get("family")
        if isinstance(family, ast.Constant) and family.value == "event_type":
            return fields.get("name")
    return None


def _word(key: ast.expr | None) -> bool:
    return isinstance(key, ast.Constant)


def _dotted(table: dict[str, Any]) -> list[str]:
    """The kinds a table names, by its keys or by what they stand for."""
    return [one for pair in table.items() for one in pair if isinstance(one, str) and "." in one]


def _registered(path: Path) -> Iterator[str]:
    """The kinds a module registers itself; one it names by a variable is one of its table's."""
    source = path.read_text(encoding="utf-8")
    if "event_type" not in source and "Final[Forms]" not in source:
        return
    module = ".".join(path.relative_to(SRC).with_suffix("").parts)
    nodes = list(ast.walk(ast.parse(source)))
    for one in nodes:  # a table its module tells its events by
        if isinstance(one, ast.AnnAssign) and ast.unparse(one.annotation) == "Final[Forms]":
            yield from getattr(import_module(module), ast.unparse(one.target))
    local = {
        ast.unparse(one.targets[0]): one.value.value
        for one in nodes
        if isinstance(one, ast.Assign) and isinstance(one.value, ast.Constant)
    }
    for name in filter(None, map(_named, nodes)):
        if isinstance(name, ast.Constant):
            yield str(name.value)
            continue
        value: Any = import_module(module)
        for part in ast.unparse(name).split("."):
            value = getattr(value, part, local.get(part))
        if isinstance(value, str):
            yield value
            continue
        assert module in TABLED, f"{path}:{name.lineno} registers {ast.unparse(name)}, not named"
        for table in TABLED[module]:
            named = getattr(import_module(module), table)
            yield from (named,) if isinstance(named, str) else _dotted(named)


@pytest.mark.parametrize(
    "call",
    [
        "define('event_type', 'new.kind', text)",
        "history.define('event_type', name='new.kind', text=text)",
        "define(family='event_type', name='new.kind', text=text)",
    ],
)
def test_a_kind_is_seen_however_it_is_registered(call: str) -> None:
    """By its place, by its name, or by both, in either quotes."""
    name = _named(ast.parse(call, mode="eval").body)

    assert isinstance(name, ast.Constant) and name.value == "new.kind"


def test_every_kind_a_host_may_write_is_carried_or_left_out_with_a_reason() -> None:
    """Those the registry starts with, and those a module registers when it first writes one."""
    seeds = json.loads(Path(history_startup.__file__).with_name("seed_registry.json").read_bytes())
    kinds = {row["name"] for row in seeds["event_types"]}
    for path in sorted(SRC.rglob("*.py")):
        kinds.update(_registered(path))

    assert kinds - CARRIED.keys() - LEFT_OUT.keys() == set(), "say in carried_record what of it"
    assert CARRIED.keys() & LEFT_OUT.keys() == set()
    assert (CARRIED.keys() | LEFT_OUT.keys()) - kinds == set(), "no such kind is written"
    assert all(LEFT_OUT.values())
