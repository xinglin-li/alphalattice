"""One admitted-snapshot decision across research planning, execution and readback."""

from __future__ import annotations

import ast
import inspect
from functools import cache
from importlib import import_module
from pathlib import Path
from textwrap import dedent

import pytest

from alphalattice.control.product_host.composition.day_facts import raw_prices, strategy_days
from alphalattice.control.product_host.composition.operation_route_families import host_door
from alphalattice.control.product_host.composition.tool_calls import READERS
from alphalattice.foundation.data_layer.calls import PRICE_READ_OPERATIONS, record_price_read
from alphalattice.foundation.feature_engine.runtime.strategy_day_export import export_days
from alphalattice.interface.local_application.tool_table import WORK
from alphalattice.kernel.door import CLI_OPERATION

ROOT = Path(__file__).resolve().parents[2]


def _operation_branch(test: ast.expr, operation: str) -> bool | None:
    """Recognize a route's branches on the operation it was registered to serve."""
    if not isinstance(test, ast.Compare) or len(test.ops) != 1:
        return None
    subject = ast.unparse(test.left)
    if subject not in {"call.request.operation", "request.operation", "operation"}:
        return None
    comparison, expected = test.ops[0], test.comparators[0]
    if isinstance(comparison, ast.Eq) and isinstance(expected, ast.Constant):
        return operation == expected.value
    if (
        isinstance(comparison, ast.In)
        and isinstance(expected, (ast.Tuple, ast.Set))
        and all(isinstance(value, ast.Constant) for value in expected.elts)
    ):
        return operation in {value.value for value in expected.elts}
    return None


def _route_calls(body, operation):
    for statement in body:
        chosen = (
            _operation_branch(statement.test, operation) if isinstance(statement, ast.If) else None
        )
        if chosen is None:
            yield from (node for node in ast.walk(statement) if isinstance(node, ast.Call))
            branch = (statement,)
        else:
            branch = statement.body if chosen else statement.orelse
            yield from _route_calls(branch, operation)
        if any(isinstance(node, (ast.Return, ast.Raise)) for node in branch):
            return


@pytest.mark.proves("product_host.a_tool_that_reads_prices_is_registered")
def test_a_tool_that_adds_a_price_reader_must_register_its_operation() -> None:
    """The tool table and public door name operations that reach a held-price owner."""

    @cache
    def source(reader):
        variables = inspect.getclosurevars(reader)
        parsed = ast.parse(dedent(inspect.getsource(reader)))
        return parsed.body[0].body, reader.__globals__ | variables.nonlocals

    def reads_held_days(reader, operation, seen):
        reader = inspect.unwrap(reader)
        if reader in (record_price_read, raw_prices, strategy_days, export_days):
            return True
        if not inspect.isfunction(reader) or reader in seen:
            return False
        if reader.__module__ != __name__ and not reader.__module__.startswith(
            "alphalattice.control.product_host."
        ):
            return False
        seen.add(reader)
        body, names = source(reader)
        for node in _route_calls(body, operation):
            called = node.func
            if isinstance(called, ast.Name):
                owner = names.get(called.id)
            elif isinstance(called, ast.Attribute) and isinstance(called.value, ast.Name):
                module = names.get(called.value.id)
                owner = getattr(module, called.attr, None) if inspect.ismodule(module) else None
            else:
                owner = None
            if owner is not None and reads_held_days(owner, operation, seen):
                return True
        return False

    def missing(readers):
        registered = set(PRICE_READ_OPERATIONS)
        return {
            operation
            for operation, owners in readers.items()
            if operation not in registered
            and any(reads_held_days(owner, operation, set()) for owner in owners)
        }

    door = host_door()
    routes = {
        operation: family.route
        for operation, family in door._routes.items()
        if operation != CLI_OPERATION and operation not in WORK
    }
    public = {
        operation: (getattr(import_module(route.module), route.handler),)
        for operation, route in routes.items()
    }
    tools = {
        operation: tuple(READERS[name] for name in names) for operation, (_, names) in WORK.items()
    }

    def future_prices(days):
        record_price_read(days)

    def future_route(call):
        if call.request.operation == "FUTURE_CSV":
            return Path(call.request.path).read_text()
        return future_prices(call.request.days)

    assert all(
        reads_held_days(public[operation][0], operation, set())
        for operation in (
            "DATA_ASK",
            "DATA_TAKE",
            "EXPERIENCE_SQL",
            "STRATEGY_DAYS",
            "STRATEGY_WATCH",
        )
    )
    assert missing(tools | public) == set()
    assert missing(tools | {"FUTURE_TOOL": (future_prices,)}) == {"FUTURE_TOOL"}
    assert missing(public | {"FUTURE_PUBLIC": (future_route,), "FUTURE_CSV": (future_route,)}) == {
        "FUTURE_PUBLIC"
    }


def test_every_research_snapshot_reuse_reader_calls_the_cover_owner():
    """TE12: pin the consumer set, including receipt verification."""
    callers = set()
    for path in (ROOT / "src/alphalattice").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for owner in tree.body:
            if not isinstance(owner, ast.ClassDef):
                continue
            for method in owner.body:
                if not isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                if any(
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "historical_inputs_cover"
                    for node in ast.walk(method)
                ):
                    callers.add((path.relative_to(ROOT).as_posix(), owner.name, method.name))
    filename = "src/alphalattice/control/product_host/composition/decision_advancement.py"
    assert callers == {
        (filename, "DecisionAdvancementApplication", name)
        for name in ("_plan_body", "_execute", "_verify_products")
    }
    tree = ast.parse((ROOT / filename).read_text(encoding="utf-8"))
    # The three consumers must not independently compare the held bounds.
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            assert not any(
                isinstance(value, ast.Attribute)
                and value.attr in {"data_through", "adjusted_through", "panel_through"}
                for value in ast.walk(node)
            ), ast.unparse(node)


def test_planning_and_both_network_gates_read_one_provider_work_owner():
    """TE12: no unconditional gate can return beside the common decision."""
    callers = set()
    for path in (ROOT / "src/alphalattice/control/product_host").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for owner in tree.body:
            if isinstance(owner, ast.ClassDef):
                for method in owner.body:
                    if isinstance(method, ast.FunctionDef) and any(
                        isinstance(n, ast.Call)
                        and isinstance(n.func, ast.Attribute)
                        and n.func.attr == "network_work"
                        for n in ast.walk(method)
                    ):
                        callers.add((owner.name, method.name))
    assert callers == {
        ("WorkspaceDataUpdateApplication", "historical_inputs_cover"),
        ("WorkspaceDataUpdateApplication", "source_access"),
        # The plan's answer, sealed fresh or the data update's that has not ended.
        ("WorkspaceDataUpdateApplication", "_plan_answer"),
        ("WorkspaceDataUpdateApplication", "admit"),
        ("WorkspaceDataUpdateApplication", "_step"),
        ("DecisionAdvancementApplication", "_plan_body"),
        ("DecisionAdvancementApplication", "_execute"),
    }
    path = ROOT / "src/alphalattice/control/product_host/maintenance/data_update.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    gates = {
        method.name: method
        for owner in tree.body
        if isinstance(owner, ast.ClassDef)
        for method in owner.body
        if isinstance(method, ast.FunctionDef)
        and method.name != "resume_stopped"  # A kept Task's already named stop has its own check.
        and any(
            isinstance(n, ast.Constant)
            and n.value == "workspace_data_update.source_access_not_admitted"
            for n in ast.walk(method)
        )
    }
    assert set(gates) == {"admit", "_step"}
    for method in gates.values():
        assert any(
            isinstance(n, ast.If)
            and isinstance(n.test, ast.BoolOp)
            and isinstance(n.test.op, ast.And)
            and any(
                isinstance(call, ast.Call)
                and isinstance(call.func, ast.Attribute)
                and call.func.attr == "network_work"
                for call in ast.walk(n.test)
            )
            for n in ast.walk(method)
        ), method.name


def test_both_plan_labels_delegate_to_the_gate_owners_provider_boundary():
    root = ROOT / "src/alphalattice/control/product_host"
    owners = {
        "maintenance/data_update.py": ("WorkspaceDataUpdateApplication", "_plan_answer"),
        "composition/decision_advancement.py": ("DecisionAdvancementApplication", "_plan_body"),
    }
    for filename, (owner, method) in owners.items():
        tree = ast.parse((root / filename).read_text(encoding="utf-8"))
        producer = next(
            n
            for c in tree.body
            if isinstance(c, ast.ClassDef) and c.name == owner
            for n in c.body
            if isinstance(n, ast.FunctionDef) and n.name == method
        )
        assert any(
            isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute)
            and n.func.attr == "source_access"
            for n in ast.walk(producer)
        )
    tree = ast.parse((root / "maintenance/data_update.py").read_text(encoding="utf-8"))
    readers = {
        n.name
        for c in tree.body
        if isinstance(c, ast.ClassDef)
        for n in c.body
        if isinstance(n, ast.FunctionDef)
        and any(
            isinstance(v, ast.Attribute) and v.attr == "_provider_requires_network"
            for v in ast.walk(n)
        )
    }
    assert readers == {"source_access", "_source_access_admitted"}


def test_materialization_and_readiness_use_the_same_inclusive_bound_meaning():
    """complementary missing/ready checks never turn equal into missing."""
    root = ROOT / "src/alphalattice/control/data_platform"
    paths = {
        "maintenance/coordinator.py": {
            "candidate_raw_through < request.target_market_session",
            "candidate_adjusted_through < request.target_market_session",
            "active_panel['as_of_session'] >= request.target_market_session",
            "receipt.covered_through_session < request.target_market_session",
        },
        "maintenance/reconciliation.py": {"self.panel_as_of_session < self.target_market_session"},
        "readiness.py": {"us_exchange_session_day(_utc(last_checked_at)) < reference_session"},
    }
    for filename, wanted in paths.items():
        tree = ast.parse((root / filename).read_text(encoding="utf-8"))
        found = {ast.unparse(n) for n in ast.walk(tree) if isinstance(n, ast.Compare)}
        assert wanted <= found, (filename, wanted - found)


def test_held_child_and_candidate_parent_read_the_same_inclusive_bound_rule():
    tree = ast.parse(
        (ROOT / "src/alphalattice/control/product_host/maintenance/data_update.py").read_text(
            encoding="utf-8"
        )
    )
    readers = {
        method.name
        for owner in tree.body
        if isinstance(owner, ast.ClassDef)
        for method in owner.body
        if isinstance(method, ast.FunctionDef)
        and any(
            isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute)
            and n.func.attr == "_bound_covers"
            for n in ast.walk(method)
        )
    }
    # and a list of another market, which is complete once its Feature reaches the day asked for
    assert readers == {"_held_lanes", "_candidate_source_covers", "_verified_completion"}
