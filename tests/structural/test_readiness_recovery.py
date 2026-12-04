"""Every readiness a writer stores is registered with how a stopped or killed Task leaves it."""

import ast
import re
from pathlib import Path

import pytest

from alphalattice.control.product_host.composition.application_session import (
    RESUMED_READINESS,
    TERMINAL_READINESS,
)

TEST_SCOPE = "whole-tree"

_MEMBER = re.compile(r"WorkspaceReadinessStatus\.([A-Z_]+)(?:\.value)?")
_WRITE = re.compile(r"\b(?:UPDATE|INSERT\s+INTO)\s+workspace_readiness\b", re.I)
_SET = re.compile(r"\bSET\b(.*?)(?=\bWHERE\b|\bRETURNING\b|$)", re.I | re.S)
_INTO = re.compile(r"\bINSERT\s+INTO\s+workspace_readiness\b", re.I)
_INSERT = re.compile(r"INTO\s+workspace_readiness\s*\((.*?)\)\s*VALUES\s*\((.*?)\)", re.I | re.S)


def _items(text: str) -> list[str]:
    """A SQL list split at its top-level commas."""
    items, depth, start = [], 0, 0
    for at, char in enumerate(text):
        depth += {"(": 1, ")": -1}.get(char, 0)
        if char == "," and depth == 0:
            items.append(text[start:at])
            start = at + 1
    return [*items, text[start:]]


def _sql_statuses(sql: str) -> list[str | None]:
    """Each status a readiness SQL write sets: its literal, or None where it is bound."""
    if not _WRITE.search(sql):
        return []
    literal = lambda value: m[1] if (m := re.fullmatch(r"\s*'([A-Z_]+)'\s*", value)) else None
    found = [
        literal(value)
        for clause in _SET.findall(sql)
        for column, _, value in (item.partition("=") for item in _items(clause))
        if column.strip().rsplit(".", 1)[-1].lower() == "status"
    ]
    if _INTO.search(sql):
        inserted = _INSERT.search(sql)
        columns = [] if inserted is None else [c.strip().lower() for c in _items(inserted[1])]
        values = [] if inserted is None else _items(inserted[2])
        if inserted is None or len(values) != len(columns):  # INSERT ... SELECT, no column list
            found.append(None)
        elif "status" in columns:
            found.append(literal(values[columns.index("status")]))
    return found


def _stored_readiness(tree: ast.AST, where: str) -> set[str]:
    """Each readiness a module stores: a literal its readiness SQL sets, or a member a readiness
    save passes as its status, plain or chosen by a condition. Any other form is refused, but
    for the store's own `save` and the owner's `_save` passing on the status their callers name."""
    stored, owner = set(), where.endswith("data_platform/readiness.py")
    store = where.endswith("workspace_runtime/storage/readiness.py")
    passed = {
        id(inner)
        for function in ast.walk(tree)
        if isinstance(function, ast.FunctionDef)
        and ((store and function.name == "save") or (owner and function.name == "_save"))
        for inner in ast.walk(function)
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            for status in _sql_statuses(node.value):
                if status is not None:
                    stored.add(status)
                elif id(node) not in passed:
                    pytest.fail(f"{where}:{node.lineno} stores readiness the guard cannot name")
        named = (
            [ast.unparse(n) for n in (node.func, *node.args)] if isinstance(node, ast.Call) else []
        )
        if not (
            any(t.endswith("readiness.save") for t in named)
            or (named[:1] == ["self._save"] and owner)
        ):
            continue
        forms = [keyword.value for keyword in node.keywords if keyword.arg == "status"]
        while forms:
            form = forms.pop()
            if isinstance(form, ast.IfExp):
                forms += [form.body, form.orelse]
            elif member := _MEMBER.fullmatch(ast.unparse(form)):
                stored.add(member[1])
            elif not (id(node) in passed and ast.unparse(form) == "status.value"):
                pytest.fail(f"{where}:{form.lineno} stores readiness the guard cannot name")
    return stored


@pytest.mark.proves("task_control.stored_readiness_has_registered_recovery")
def test_each_stored_readiness_is_registered_with_its_recovery() -> None:
    """Every readiness a writer stores is terminal or moved on by its Task's recovery; the guard
    refuses an unregistered one and a stored form it cannot name."""
    src, stored = Path(__file__).resolve().parents[2] / "src", {}
    for path in src.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if "workspace_readiness" in text or "WorkspaceReadinessStatus" in text:
            for found in _stored_readiness(ast.parse(text), path.as_posix()):
                stored[found] = path.name
    assert {"FEATURE_BUILDING", "RESEARCH_READY", "ONBOARDING_IN_PROGRESS"} <= set(stored)
    registered = TERMINAL_READINESS | RESUMED_READINESS
    assert not {s: w for s, w in stored.items() if s not in registered}, "register it beside them"
    refused = (
        "self.readiness.save(status=WorkspaceReadinessStatus(code))",
        "self.readiness.save(status=code)",
        'q = "UPDATE workspace_readiness SET status = ? WHERE market_profile_id = ?"',
        'q = "INSERT INTO workspace_readiness (market_profile_id, status) VALUES (?, ?)"',
        'q = "INSERT INTO workspace_readiness (market_profile_id, status) SELECT id, s FROM t"',
        "q = \"INSERT INTO workspace_readiness VALUES ('p', 'PARKED')\"",
    )
    for sample in refused:
        with pytest.raises(pytest.fail.Exception, match="cannot name"):
            _stored_readiness(ast.parse(sample), "sample.py")
    read = (
        'q = """UPDATE  workspace_readiness\n SET failure_code = NULL,\n status=\'PARKED\'"""',
        "q = \"INSERT INTO workspace_readiness (id, status) VALUES (?, 'PARKED')\"",
    )
    for sample in read:
        assert _stored_readiness(ast.parse(sample), "sample.py") == {"PARKED"}
