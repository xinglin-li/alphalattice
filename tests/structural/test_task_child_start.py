"""Every installed worker pool registers with the execution owner. A joblib ``Parallel`` starts its
own unregistered loky executor unless it is routed: only in the owner (kernel/execution/pool.py),
a ``with`` whose effective ``parallel_config`` sets the owner's ``_loky_backend``, and a
``Parallel`` that overrides no backend, runs on the ``LokyExecutor`` the owner registers; that
executor is counted here."""

from __future__ import annotations

import ast
from collections import Counter
from itertools import pairwise
from pathlib import Path

OWNER = "kernel/execution/pool.py"


def _config(call: ast.expr) -> ast.expr | None:
    """The backend a ``parallel_config(...)`` call sets, by keyword or first position; none when
    it unpacks its arguments, since those can set any backend."""
    if not (
        isinstance(call, ast.Call)
        and isinstance(call.func, ast.Name)
        and call.func.id == "parallel_config"
    ):
        return None
    if any(isinstance(a, ast.Starred) for a in call.args) or any(
        k.arg is None for k in call.keywords
    ):
        return ast.Constant(None)  # unpacked: an unknown backend
    named = [k.value for k in call.keywords if k.arg == "backend"]
    return named[0] if named else call.args[0] if call.args else ast.Constant(None)


def _registered(stream: ast.FunctionDef, name: str, before: int) -> bool:
    """Whether ``name``'s only binding in ``stream`` is ``name = self._loky_backend(...)`` above
    line ``before``: any other binding (a rebinding, an unpacking, a loop or ``with`` target, a
    walrus, a parameter) could reach the config instead."""
    bound = [
        node
        for node in ast.walk(stream)
        if (isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store) and node.id == name)
        or (isinstance(node, ast.arg) and node.arg == name)
    ]
    return (
        len(bound) == 1
        and bound[0].lineno < before
        and any(
            isinstance(node, ast.Assign)
            and node.targets == [bound[0]]
            and isinstance(node.value, ast.Call)
            and isinstance(node.value.func, ast.Attribute)
            and isinstance(node.value.func.value, ast.Name)
            and node.value.func.value.id == "self"
            and node.value.func.attr == "_loky_backend"
            for node in ast.walk(stream)
        )
    )


def _routed(tree: ast.Module) -> set[ast.AST]:
    """The owner's one routed ``Parallel``: in the method ``ExecutionPool.loky_stream`` itself, the
    ``with`` item right after ``parallel_config(backend=b)``, where ``b``'s one binding is
    ``b = self._loky_backend(...)`` above it, and the ``Parallel`` has no ``backend`` keyword, no
    positional argument and no unpacking, any of which would override that configuration. Every
    other form is refused."""
    routed: set[ast.AST] = set()
    streams = [
        method
        for owner in tree.body
        if isinstance(owner, ast.ClassDef) and owner.name == "ExecutionPool"
        for method in owner.body
        if isinstance(method, ast.FunctionDef) and method.name == "loky_stream"
    ]
    for stream in streams:
        for node in ast.walk(stream):
            if not isinstance(node, ast.With):
                continue
            items = [item.context_expr for item in node.items]
            for config, item in pairwise(items):
                backend = _config(config)
                if (
                    isinstance(backend, ast.Name)
                    and _registered(stream, backend.id, node.lineno)
                    and isinstance(item, ast.Call)
                    and not item.args
                    and all(k.arg not in {None, "backend"} for k in item.keywords)
                ):
                    routed.add(item)
    return routed


def test_every_process_pool_owner_is_in_the_child_start_class():
    root = Path(__file__).resolve().parents[2] / "src" / "alphalattice"
    registrations: Counter[str] = Counter()
    for path in root.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
        enrolled: set[ast.AST] = {
            call.args[0]
            for call in calls
            if isinstance(call.func, ast.Attribute)
            and call.func.attr == "_register_pool"
            and call.args
        }
        if path.relative_to(root).as_posix() == OWNER:
            enrolled |= _routed(tree)
        for call in calls:
            if isinstance(call.func, ast.Name) and call.func.id in {
                "ThreadPoolExecutor",
                "ProcessPoolExecutor",
                "LokyExecutor",
                "Parallel",
            }:
                relative = path.relative_to(root).as_posix()
                if call.func.id == "ThreadPoolExecutor":
                    assert relative == OWNER, f"{relative}:{call.lineno}"
                elif call.func.id == "ProcessPoolExecutor":
                    assert relative == "kernel/execution/spawn.py", f"{relative}:{call.lineno}"
                else:
                    assert call in enrolled, f"{relative}:{call.lineno}"
                registrations[call.func.id] += 1
    assert registrations == {
        "ThreadPoolExecutor": 2,
        "ProcessPoolExecutor": 1,
        "LokyExecutor": 1,
        "Parallel": 1,
    }
