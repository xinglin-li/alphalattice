"""CONTRACT: every composed Task admission reaches the recovery re-plan view.

Discover kinds from input construction, independently of re-plan declarations.
Unknown dynamic kind expressions require an explicit discovery update, never a
silent omission. Imported envelope factories count alongside in-module ones.
"""

from __future__ import annotations

import ast
import importlib
import inspect
import re
import sys
from dataclasses import dataclass, fields
from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, get_args, get_type_hints
from uuid import UUID

import pytest

from alphalattice.control.product_host.composition import (
    portfolio_operations_core,
    research_experiments,
    task_recovery,
)
from alphalattice.control.product_host.composition.first_use_journey import FirstUseJourney
from alphalattice.control.product_host.composition.goal_check import GoalJourney, journey_for
from alphalattice.control.product_host.composition.goals import GoalApplication
from alphalattice.control.product_host.composition.local_web_session import (
    HANDLED_OPERATION_ROUTES,
    OPERATION_ROUTES,
)
from alphalattice.control.product_host.composition.portfolio_research_operations import (
    PortfolioResearchOperations,
)
from alphalattice.control.product_host.composition.research_experiment_blocks import (
    CAPACITY_BLOCKS,
    INTERRUPTED_FIT_BLOCKS,
    RETRYABLE_ARTIFACT_BLOCKS,
)
from alphalattice.control.product_host.composition.task_kinds import DECISION_ADVANCEMENT_SCHEMA
from alphalattice.control.product_host.composition.tryout_journey import TryoutJourney
from alphalattice.control.product_host.data_preparation.remediation import (
    preparation_replan_refusal,
)
from alphalattice.control.task_control.contracts import TaskLifecycle, TaskReplan
from alphalattice.interface.local_application import request_offers
from alphalattice.interface.local_application.cli_contract import command_table, refusal_words
from alphalattice.interface.local_application.message_catalog import catalog_words
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest,
    PortfolioResearchRequestDocument,
)
from tests._support.identity_fixtures import fixture_digest


def _classes(namespace: dict[str, object]) -> list[type]:
    """The classes a module defines itself."""
    return [
        value
        for value in namespace.values()
        if inspect.isclass(value) and value.__module__ == namespace["__name__"]
    ]


def _kinds(source: str, namespace: dict[str, object]) -> set[str]:
    kinds = set()
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call) or ast.unparse(node.func) != "TaskInputEnvelope.create":
            continue
        expression = next(item.value for item in node.keywords if item.arg == "task_kind")
        if isinstance(expression, ast.Name):
            value = namespace[expression.id]
        elif isinstance(expression, ast.Constant):
            value = expression.value
        elif ast.unparse(expression) == "self.task_kind":
            # An owner whose heirs admit a kind of their own by its one constructor.
            owners = [one for one in _classes(namespace) if hasattr(one, "task_kind")]
            kinds.update(one.task_kind for one in owners)
            continue
        else:
            raise AssertionError(f"Review dynamic admitted kind: {ast.unparse(expression)}")
        assert isinstance(value, str) and value
        kinds.add(value)
    return kinds


def _admitted_kinds(owner: type) -> set[str]:
    module = inspect.getmodule(owner)
    assert module is not None
    kinds = _kinds(inspect.getsource(module), vars(module))
    # Portfolio and review owners import their input constructors from their
    # adapter modules. Discover those constructors by their bodies, not names.
    for value in vars(module).values():
        if inspect.isfunction(value) and value.__module__.startswith("alphalattice."):
            factory_module = inspect.getmodule(value)
            assert factory_module is not None
            kinds.update(_kinds(inspect.getsource(value), vars(factory_module)))
    if not kinds and "admit" not in vars(owner) and "task_kind" in vars(owner):
        heir_of = [base for base in owner.__mro__[1:] if "admit" in vars(base)]
        kinds.update({vars(owner)["task_kind"]} if heir_of else ())
    return kinds


def _composed_owner_hints() -> dict[str, object]:
    """Resolve the owning modules' declared types, including their typing-only imports."""
    namespace: dict[str, object] = {}
    # The fields are declared by the core dataclass and by the class callers construct.
    for owner in (PortfolioResearchOperations.__mro__[-2], PortfolioResearchOperations):
        module = inspect.getmodule(owner)
        assert module is not None
        namespace.update(vars(module))
        names = {
            node.id
            for annotation in owner.__annotations__.values()
            for node in ast.walk(ast.parse(annotation, mode="eval"))
            if isinstance(node, ast.Name)
        }
        for block in ast.parse(inspect.getsource(module)).body:
            if not isinstance(block, ast.If) or ast.unparse(block.test) != "TYPE_CHECKING":
                continue
            for declaration in block.body:
                assert isinstance(declaration, ast.ImportFrom) and declaration.module is not None
                for alias in declaration.names:
                    name = alias.asname or alias.name
                    if name in names:
                        imported = importlib.import_module(
                            "." * declaration.level + declaration.module, module.__package__
                        )
                        namespace[name] = getattr(imported, alias.name)
    return get_type_hints(PortfolioResearchOperations, globalns=namespace)


def test_every_composed_task_input_kind_reaches_recovery(plan_admission_check) -> None:
    operations = object.__new__(PortfolioResearchOperations)
    hints = _composed_owner_hints()
    declarations = {}
    admissions = set()
    for item in fields(PortfolioResearchOperations):
        setattr(operations, item.name, None)
        hint = hints[item.name]
        for owner in get_args(hint) or (hint,):
            if not inspect.isclass(owner) or not owner.__module__.startswith("alphalattice."):
                continue
            kinds = _admitted_kinds(owner)
            if not kinds:
                continue
            declared = {replan.task_kind: replan for replan in getattr(owner, "replans", ())}
            assert kinds == declared.keys(), (item.name, kinds, declared.keys())
            for replan in declared.values():
                if replan.preview is not None:
                    _required, allowed = PortfolioResearchOperationRequest.field_contract(
                        replan.preview
                    )
                    if allowed - {"recovery_task_id", "recovery_task_hash"}:
                        assert callable(getattr(owner, "replan_request", None)), (
                            item.name,
                            replan.preview,
                            "A preview with choices must bind the verified durable declaration "
                            "or name the missing selector before offering REPLAN",
                        )
            assert not admissions.intersection(kinds), (item.name, kinds)
            admissions.update(kinds)
            declarations.update(declared)
            setattr(operations, item.name, SimpleNamespace(replans=tuple(declared.values())))
    assert admissions
    # A new admission factory anywhere under the Host cannot disappear merely
    # because its composer forgot to declare or wire its owner.
    root = Path(__file__).resolve().parents[2] / "src"
    for path in (root / "alphalattice/control/product_host").rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        if "TaskInputEnvelope.create" not in source:
            continue
        module = importlib.import_module(".".join(path.relative_to(root).with_suffix("").parts))
        assert _kinds(source, vars(module)) <= admissions, path
    assert operations.replans() == declarations
    # Every operation the recovery view can offer is a CLI operation and a
    # session route, including an owner that declares no separate preview.
    replan_operations = {item.preview or item.admitting for item in declarations.values()}
    registered = command_table()["fields"]
    route_operations = {
        operation for _method, _path, operation in (*OPERATION_ROUTES, *HANDLED_OPERATION_ROUTES)
    }
    assert replan_operations <= registered.keys(), replan_operations - registered.keys()
    assert replan_operations <= route_operations, replan_operations - route_operations
    routes = {
        operation: {"method": method, "path": path}
        for method, path, operation in (*OPERATION_ROUTES, *HANDLED_OPERATION_ROUTES)
    }
    for declared in declarations.values():
        # Every named route remains a request the Host actually accepts.
        _required, allowed = PortfolioResearchOperationRequest.field_contract(
            declared.preview or declared.admitting
        )
        PortfolioResearchOperationRequest.field_contract(declared.admitting)
        assert routes[declared.admitting]["method"] == "POST", declared
        if declared.preview is None or declared.preview == declared.admitting:
            continue
        if not allowed - {"recovery_task_id", "recovery_task_hash"}:
            source = SimpleNamespace(
                task_kind=declared.task_kind,
                lifecycle=TaskLifecycle.BLOCKED,
                failure_code=None,
                task_id=UUID(int=83),
                record_hash=fixture_digest("a"),
            )
            offered = operations._task_replan(source)
            assert offered == {
                "operation": declared.preview,
                "recovery_task_id": str(source.task_id),
                "recovery_task_hash": source.record_hash,
            }, declared
            PortfolioResearchRequestDocument.model_validate(offered)
        admission = {
            "operation": declared.admitting,
            **{
                name: {} if name == "spec" else fixture_digest("a")
                for name in registered[declared.admitting]["required"]
            },
        }
        body = {"status": "PLANNED", "next_requests": {"run": admission}}

        def check(answer, table=routes, preview=declared.preview):
            return plan_admission_check(preview, answer, declarations, table)

        assert check(body) is None, declared
        assert check({"status": "PLANNED"}), declared
        assert check({"status": "PLANNED", "next_requests": {}}), declared
        for status in ("PLANNED", "UNKNOWN", None):
            assert check({"status": status, "task_id": "11111111-1111-1111-1111-111111111111"})
        assert check({"status": "DEFINITION_PLANNED", "failure_code": "synthetic.failure"})
        if declared.preview != "RESEARCH_INPUT_PLAN":
            assert check({"status": "REUSED_EXACT"})
        if declared.preview != "WORKSPACE_PREPARE_PLAN":
            assert check({"status": "ALREADY_PREPARED"})
        if declared.preview not in {"RESEARCH_UPDATE_PLAN", "PORTFOLIO_UPDATE_PLAN"}:
            assert check({"status": "OBSERVATIONS_PENDING"})
        if declared.preview == "WORKSPACE_PREPARE_PLAN":
            assert check({"status": "PLANNED", "confirmation_available": False})
        if declared.preview == "DATA_UPDATE_PLAN":
            consent = {**body, "status": "CONFIRMATION_REQUIRED"}
            assert check(consent), "A run cannot replace the required human confirmation"
            confirm = {**admission, "operation": "DATA_CHANGE_CONFIRM"}
            assert check({**consent, "next_requests": {"confirm": confirm}}) is None
            pending = {
                "status": "CONFIRMATION_REQUIRED",
                "change": {"action": "UNIVERSE"},
                "plan_hash": confirm["update_plan_hash"],
            }
            template = {**confirm, "person_confirmation": {"question": None, "words": None}}
            assert check({**pending, "next_templates": {"confirm": template}}) is None
            assert check({**pending, "next_requests": {"confirm": template}})
            wrong_plan = {**template, "update_plan_hash": fixture_digest("b")}
            assert check({**pending, "next_templates": {"confirm": wrong_plan}})
        assert check({**body, "next_requests": {"run": {"operation": "RESULTS"}}}), declared
        assert check(
            body, {key: value for key, value in routes.items() if key != declared.admitting}
        )
        assert check(body, {**routes, declared.admitting: {"method": "GET", "path": "/bad"}})
        for field in registered[declared.admitting]["required"]:
            for value in (None, "<unbound>"):
                assert check({**body, "next_requests": {"run": {**admission, field: value}}})
                assert check(
                    {
                        **body,
                        "next_requests": {
                            "run": admission,
                            "another": {**admission, field: value},
                        },
                    }
                )
    method = next(
        node
        for node in ast.walk(
            ast.parse(inspect.getsource(inspect.getmodule(type(operations).recovery_view)))
        )
        if isinstance(node, ast.FunctionDef) and node.name == "recovery_view"
    )
    calls = [
        node
        for node in ast.walk(method)
        if isinstance(node, ast.Call) and ast.unparse(node.func) == "build_task_recovery_view"
    ]
    assert len(calls) == 1
    assert any(
        keyword.arg == "replans" and ast.unparse(keyword.value) == "self.replans()"
        for keyword in calls[0].keywords
    ), "The recovery view must receive the complete composed declarations"


def test_a_new_composed_owner_reaches_recovery_without_a_second_owner_list() -> None:
    @dataclass
    class ExtendedOperations(PortfolioResearchOperations):
        future_owner: object = None

    operations = object.__new__(ExtendedOperations)
    for item in fields(ExtendedOperations):
        setattr(operations, item.name, None)
    declared = TaskReplan(task_kind="synthetic.future", preview="PLAN", admitting="RUN")
    request = {"operation": "PLAN", "spec": {"strategy_package_id": "synthetic-selected"}}
    sentinel = SimpleNamespace(
        task_kind=declared.task_kind, lifecycle=TaskLifecycle.SUCCEEDED, failure_code=None
    )
    seen = []

    def bind(task):
        seen.append(task)
        return request

    operations.future_owner = SimpleNamespace(replans=(declared,), replan_request=bind)
    assert operations.replans() == {declared.task_kind: declared}
    filled = operations._task_replan(sentinel)
    assert filled == request and seen == [sentinel]
    PortfolioResearchRequestDocument.model_validate(filled)


def _stopped_update(monkeypatch, readings, holders):
    """A stopped dated update on a Host whose reads give each readiness and each holder of the
    running place in turn: its operations, its Task, and what is left of both."""
    from alphalattice.control.product_host.composition.decision_advancement import (
        DecisionAdvancementApplication,
    )
    from alphalattice.control.product_host.maintenance import data_update

    def read(*_named):
        if (state := readings.pop(0)) is None:
            raise ValueError("workspace_data_update.inputs_unread")
        return SimpleNamespace(readiness_status=state)

    def holder():
        if (kind := holders.pop(0)) is None:
            return None
        schema = DECISION_ADVANCEMENT_SCHEMA if kind == "daily" else "data-update"
        kinds = {
            "daily": DecisionAdvancementApplication.task_kind,
            "data": data_update.DATA_UPDATE_TASK_KIND,
        }
        return SimpleNamespace(
            task_id=UUID(int=84),
            task_kind=kinds.get(kind, kind),
            input=SimpleNamespace(input_schema_id=schema),
        )

    monkeypatch.setattr(data_update, "installed_data_update_binding", lambda _workspace: None)
    monkeypatch.setattr(data_update, "read_workspace_inputs", read)
    request = {"operation": "RESEARCH_UPDATE_PLAN", "strategy_package_id": "synthetic"}
    (declared,) = DecisionAdvancementApplication.replans

    @dataclass
    class OneOwner(PortfolioResearchOperations):
        updates_owner: object = None

    operations = object.__new__(OneOwner)
    for item in fields(OneOwner):
        setattr(operations, item.name, None)
    operations.updates_owner = SimpleNamespace(
        replans=(declared,), replan_request=lambda _task: request
    )
    registry = SimpleNamespace(running_place_holder=holder)
    operations.workspace_session = SimpleNamespace(workspace=None, task_control_registry=registry)
    task = SimpleNamespace(
        task_kind=declared.task_kind,
        lifecycle=TaskLifecycle.BLOCKED,
        failure_code="feature.materialization_failed",
        task_id=UUID(int=83),
        record_hash=fixture_digest("a"),
    )
    return operations, task


@pytest.mark.proves("product_host.a_stopped_update_offers_only_a_plan_its_inputs_admit")
@pytest.mark.parametrize(
    ("readiness", "holder", "offered", "said"),
    [
        ("FEATURE_BUILDING", None, ["DATA_UPDATE_PLAN"], "Update the data first"),
        ("FEATURE_BUILDING", "study", ["DATA_UPDATE_PLAN"], "Update the data first"),
        ("FEATURE_BUILDING", "data", ["STATUS", "TASK_RECOVERY"], "A data update is running"),
        ("FEATURE_BUILDING", "daily", ["STATUS", "TASK_RECOVERY"], "Another strategy update"),
        ("RESEARCH_READY", "data", ["RESEARCH_UPDATE_PLAN"], None),
        (None, None, ["RESEARCH_UPDATE_PLAN"], None),
    ],
    ids=["free", "study-runs", "data-update-runs", "daily-runs", "ready", "inputs-unread"],
)
def test_a_stopped_update_offers_the_data_update_until_its_inputs_are_ready(
    monkeypatch, readiness, holder, offered, said
) -> None:
    """The offer reads once the readiness the plan's refusal reads, and its words name the step
    its command takes."""
    readings, holders = [readiness], [holder]
    operations, task = _stopped_update(monkeypatch, readings, holders)
    offer = operations._task_replan(task)
    held = offer.get("next_requests", {"replan": offer})
    assert [request["operation"] for request in held.values()] == offered, offer
    assert not readings and (said is None or offer["detail"].find(said) >= 0), offer
    assert ("detail" in offer) is (said is not None), offer
    if said is not None:  # its recovery view gives the same words as why no new plan is offered
        replan = _recovery_choices(operations, task, replan_refusal=offer["detail"])["REPLAN"]
        assert (replan.available, replan.reason) == (False, offer["detail"])


def _recovery_choices(operations, task, **reasons):
    """A stopped Task's recovery choices, as its view builds them."""
    projection = SimpleNamespace(
        lifecycle=task.lifecycle,
        cancel_available=True,
        cancel_pending=False,
        verified_stage_count=2,
    )
    kinds = frozenset({task.task_kind})
    actions = task_recovery._actions(
        task, projection, kinds, False, operations.replans(), **reasons
    )
    return {action.action: action for action in actions}


@pytest.mark.proves("product_host.a_stopped_update_offers_only_a_plan_its_inputs_admit")
def test_every_reason_a_stopped_task_can_give_fits_its_recovery_view(monkeypatch) -> None:
    """The words an owner gives for a choice are written elsewhere; one too long for the view
    would refuse the whole view, so each is read here from where it is written."""
    operations, task = _stopped_update(monkeypatch, [], [])
    # The catalogue's: each message the recovery module names, a full Task id in it.
    named = [
        "".join(re.escape(part.value) if isinstance(part, ast.Constant) else ".+" for part in parts)
        for node in ast.walk(ast.parse(inspect.getsource(task_recovery)))
        if isinstance(node, ast.Subscript) and ast.unparse(node.value) == "catalog_words()"
        for parts in [node.slice.values if isinstance(node.slice, ast.JoinedStr) else [node.slice]]
    ]
    catalog = [
        text.replace("{subject}", str(task.task_id))
        for name, words in catalog_words().items()
        if any(re.fullmatch(pattern, name) for pattern in named)
        for text in words.values()
    ]
    # The refusals': each code a stopped Task's plan is refused with, in its registered words.
    codes = [
        code
        for code in preparation_replan_refusal.__code__.co_consts
        if isinstance(code, str) and re.fullmatch(r"[a-z_]+\.[a-z_]+", code)
    ]
    refusals = [refusal_words(code)["detail"] for code in ("data.truth_review_required", *codes)]
    assert len(catalog) == 6 and len(refusals) > 1
    for text in (*catalog, *refusals):
        choices = _recovery_choices(operations, task, replan_refusal=text)
        assert choices["REPLAN"].reason == text
    # The study's and the runner's: why each stop they retry may be resumed.
    study = object.__new__(research_experiments.ResearchExperimentApplication)
    blocks = RETRYABLE_ARTIFACT_BLOCKS | {*CAPACITY_BLOCKS, *INTERRUPTED_FIT_BLOCKS}
    core = portfolio_operations_core
    raised = (
        core.MEMORY_INSUFFICIENT,
        core.MEMORY_ALLOCATION_REFUSED,
        "TASK_STAGE_RAISED:ValueError",
    )
    for owner, stops in (
        (study.blocked_retry_reason, blocks),
        (core._runner_retry_reason, raised),
    ):
        for code in stops:
            stopped = SimpleNamespace(
                task_kind=research_experiments.TASK_KIND,
                lifecycle=TaskLifecycle.BLOCKED,
                failure_code=code,
            )
            text = owner(stopped)
            choices = _recovery_choices(operations, task, blocked_retry_reason=text)
            assert choices["RECOVER"].reason == text


@pytest.mark.proves("product_host.a_stopped_update_offers_only_a_plan_its_inputs_admit")
def test_a_stopped_update_is_reached_again_past_the_update_that_settles_its_inputs(
    monkeypatch,
) -> None:
    """A reader who sends only what is printed follows the running update to its end, then comes
    back to the stopped one's own plan; one that ends between two answers leaves no false step."""
    readings, holders = ["FEATURE_BUILDING", "RESEARCH_READY"], ["data"]
    operations, task = _stopped_update(monkeypatch, readings, holders)
    first = operations._task_replan(task)["next_requests"]
    assert first["status"] == {"operation": "STATUS", "task_id": str(UUID(int=84))}
    assert first["read_again"] == {"operation": "TASK_RECOVERY", "task_id": str(task.task_id)}
    assert operations._task_replan(task)["operation"] == "RESEARCH_UPDATE_PLAN"
    assert not readings and not holders


@pytest.mark.proves("product_host.a_books_controls_name_an_installed_package")
def test_every_offer_of_a_books_controls_names_an_installed_package() -> None:
    """Controls without a package are refused once two are installed, as a first use installs."""
    from alphalattice.control.product_host.composition.plain_refusals import named_books
    from alphalattice.control.product_host.data_preparation.application import strategy_requests

    manifest = SimpleNamespace(strategy_installation="NON_DEFAULT_RESEARCH")
    study = {"research_controls:b": {"operation": "EXPERIMENT_CONTROLS"}}
    prepared = {"next_requests": {**strategy_requests(manifest, sector_research=True), **study}}

    def book(package):
        return {"operation": "CONTROLS", "strategy_package_id": package}

    each = {"strategy_book:first": book("first"), "strategy_book:second": book("second")}
    installed = ("second", "first")
    assert named_books(prepared, installed)["next_requests"] == {**each, **study}
    asked = {"strategy_book": book("second"), **study}
    assert named_books(prepared, installed, "second")["next_requests"] == asked
    for unchanged in ({"next_requests": study}, {"status": "OK"}):
        assert named_books(unchanged, installed) == unchanged
    assert named_books(prepared, ()) == prepared


_FIRST_USE = {"flow": "FIRST_USE", "status": "OPEN", "next_command": "first-use prepare"}
_AGAIN = {"next_command": "first-use prepare"}


def _strategy(package: str, name: str) -> dict[str, object]:
    return {
        "flow": "RUN_FORWARD",
        "strategy_package_id": package,
        "next_requests": {name: {"strategy_package_id": package}},
    }


@pytest.mark.proves("product_host.a_finished_task_names_the_workspaces_first_intent")
@pytest.mark.parametrize(
    ("kind", "lifecycle", "in_first_use", "updated", "offered"),
    [
        pytest.param("data", "SUCCEEDED", False, None, "second", id="data-update"),
        pytest.param("dated", "SUCCEEDED", False, "third", "third", id="its-own-strategy"),
        pytest.param("dated", "SUCCEEDED", False, "first", None, id="its-strategy-does-not-run"),
        pytest.param("study", "SUCCEEDED", True, None, "first use", id="first-use-study"),
        pytest.param("study", "SUCCEEDED", False, None, None, id="another-study"),
        pytest.param("data", "BLOCKED", True, None, None, id="stopped"),
    ],
)
def test_a_finished_task_names_the_workspaces_first_intent(
    kind, lifecycle, in_first_use, updated, offered
) -> None:
    """Its way on is the first of `workspace show`'s intents that continues it."""
    from alphalattice.control.product_host.maintenance.data_update import DATA_UPDATE_TASK_KIND

    def studies():
        raise AssertionError("the inputs' flows are read only past the intents before them")

    forward = [_strategy("first", "books"), _strategy("second", "update")]
    forward.append(_strategy("third", "update"))

    class Workspace(PortfolioResearchOperations):
        def _forward_intents(self):
            return forward

    operations = object.__new__(Workspace)
    open_once = iter([_FIRST_USE] if in_first_use else [])  # it closes once it was read
    operations.goals = SimpleNamespace(first_use_intent=lambda _task: next(open_once, {}))
    operations.experiments = SimpleNamespace(intents=studies)
    operations._review = operations.review_factory = None
    kinds = {"data": DATA_UPDATE_TASK_KIND, "dated": "update"}
    task = SimpleNamespace(
        task_id=UUID(int=84),
        task_kind=kinds.get(kind, "research_experiment"),
        lifecycle=TaskLifecycle(lifecycle),
        input=SimpleNamespace(
            input_schema_id=DECISION_ADVANCEMENT_SCHEMA if kind == "dated" else "other",
            payload={"plan": {"package_id": updated}},
        ),
    )
    ways = {i["strategy_package_id"]: {"next_requests": i["next_requests"]} for i in forward}
    assert operations._onward(task) == (ways | {"first use": _AGAIN, None: {}})[offered]


@pytest.mark.proves("product_host.a_held_file_leaves_an_activation_its_first_use")
@pytest.mark.parametrize(
    ("kind", "code", "held", "offered"),
    [
        ("strategy_activation", "catalog.replace_blocked", True, True),
        ("strategy_activation", "catalog.replace_blocked", False, False),
        ("strategy_activation", "storage.managed_capacity_exceeded", True, False),
        ("research_experiment", "catalog.replace_blocked", True, False),
    ],
    ids=["first-use", "outside-it", "another-stop", "another-kind"],
)
def test_an_activation_a_held_file_stopped_offers_the_first_use_again(
    tmp_path: Path, kind, code, held, offered
) -> None:
    """The first use sent again admits the activation anew, so its stop names that command."""
    declared = SimpleNamespace(
        kind="FIRST_USE",
        objective="Positions, please.",
        target_date=date(2026, 8, 6),
        scope=None,
        first_use_list=None,
    )
    now = datetime(2026, 8, 5, tzinfo=UTC)
    first = SimpleNamespace(
        declaration=declared, goal_id=UUID(int=2), state="OPEN", intent_registered_at=now
    )
    open_once = iter([first])
    followed = [{"task_id": str(UUID(int=1))}] if held else []
    store: Any = SimpleNamespace(
        first_use=lambda: next(open_once, None),  # it closes once it was read
        first_use_attributed=lambda _goal: followed,
    )
    unread: Any = None
    goals = GoalApplication(store, lambda: now, unread, unread, unread, workspace=tmp_path)
    way = goals.held_file_way(
        SimpleNamespace(task_id=UUID(int=1), task_kind=kind, failure_code=code)
    )
    assert list(way) == (["next_command"] if offered else [])
    if offered:
        argv = request_offers.split(way["next_command"], request_offers.shell())
        assert argv is not None
        assert argv[-10:] == [
            "--workspace",
            str(tmp_path),
            "--goal",
            str(first.goal_id),
            "first-use",
            "prepare",
            "--sentence",
            "Positions, please.",
            "--date",
            "2026-08-06",
        ]


@pytest.mark.proves("product_host.a_journey_is_added_by_its_own_module")
def test_a_new_kind_of_goal_brings_its_rules_in_its_own_module(tmp_path: Path, monkeypatch) -> None:
    """The goal owner asks the module its kind names, so a third journey changes no owner."""

    class Finding(GoalJourney):
        steps = frozenset({"WORKSPACE_PREPARE_CONFIRM"})
        revision_refusal = "goal.already_open_revise_it"

    module = f"{GoalJourney.__module__.rpartition('.')[0]}.finding_journey"
    monkeypatch.setitem(sys.modules, module, SimpleNamespace(JOURNEY=Finding))
    now = datetime(2026, 8, 5, tzinfo=UTC)
    unread: Any = None
    goals = GoalApplication(unread, lambda: now, unread, unread, unread, workspace=tmp_path)
    offered = {}
    for kind in ("RESEARCH", "FINDING"):
        goal: Any = SimpleNamespace(
            declaration=SimpleNamespace(kind=kind),
            goal_id=UUID(int=2),
            goal_hash="hash",
            state="OPEN",
            intent_registered_at=now,
        )
        offered[kind] = goals.delegated_steps(goal), "revise" in goals._next(goal)
    assert offered == {"RESEARCH": (frozenset(), True), "FINDING": (Finding.steps, False)}
    assert (journey_for("FIRST_USE"), journey_for("TRYOUT")) == (FirstUseJourney, TryoutJourney)
