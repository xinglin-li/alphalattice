"""Shared fixtures for every case directory: the real-evidence lane's root resolver, and the
order a parallel run takes; and every operation's answer a test receives, held to the model
`alphalattice schema show` publishes for it.

Deliberately tiny. Directory-level ``conftest.py`` files keep their own session
fixtures; this one only exposes the typed evidence-root declaration so a test
that needs a dogfood artifact asks for it by name and skips with the reason the
declaration gives, instead of spelling a path of its own. A run records each
test's seconds, and an xdist run starts its longest modules first (TT).
"""

from __future__ import annotations

import builtins
import gc
import itertools
import json
import os
import shutil
import subprocess
import sys
import tempfile
import warnings
from collections.abc import Callable, Iterable, Iterator
from contextlib import ExitStack, nullcontext, suppress
from dataclasses import fields, is_dataclass
from pathlib import Path
from typing import Any

import pytest

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.interface.local_application.cli_contract import (
    AGENT_SESSION_VARIABLES,
    TRACE_VARIABLES,
)
from devtools import evaluation
from devtools.architecture.evidence_roots import EvidenceRoots
from devtools.evaluation.round_trip import (
    AdmissionPolicy,
    RoundTripObserver,
    TruthFacts,
)
from devtools.evaluation.round_trip import (
    plan_admission_problem as observed_plan_admission_problem,
)
from devtools.pipeline import run_below_the_person
from devtools.testing import isolation, lock_order, log_questions, own_process
from devtools.testing.collection import CONTRACT as LAYER_CONTRACT
from devtools.testing.collection import LANE_CONTRACT
from tests import pytest_environment as environment

try:
    from release.public_manifest import declare_github
except ModuleNotFoundError as missing:  # a test's own small checkout, built without scripts/release
    if missing.name != "release":
        raise

    def declare_github(items: Iterable[Any], lane_contract: Callable[[Any], str | None]) -> None:
        """A checkout without the export's rules publishes nothing, so no test in it is GitHub's."""


run_below_the_person()  # before a run starts its workers, which take this process's class
own_process.install()

# Initial conftests import shared fixtures before pytest_sessionstart makes this process's roots in
# its basetemp. Until then they are named, never made, so a run stopped before its session starts
# leaves nothing in the user's Temp; the session refuses one an import made (pytest_sessionstart).
_bootstrap_data = Path(tempfile.gettempdir()) / f"alphalattice-test-bootstrap-{os.getpid()}-unmade"
os.environ["ALPHALATTICE_DATA_ROOT"] = str(_bootstrap_data)
os.environ["ALPHALATTICE_BACKUP_ROOT"] = str(_bootstrap_data / "backups")
# The user's cache (source identity's canonical forms) is this process's own, never the person's;
# from the session's start it lives under the temporary root every layer's tests may read.
os.environ["ALPHALATTICE_CACHE_ROOT"] = str(_bootstrap_data / "cache")
# The suite is offline however it is started, as CI and the commit stage already start it; a test
# of the network-on path opts out with monkeypatch and says so in its docstring.
os.environ["ALPHALATTICE_NETWORK_DISABLED"] = "1"

# A test's Git acts on the repository it names, under a configuration the suite owns. A Git hook
# exports the variables that bind Git to the committing repository (git rev-parse
# --local-env-vars, less its config injection), and every Git command a test starts would act on
# that repository whatever its -C names; popped at import, so no worker inherits them.
REPOSITORY_BINDING = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_PREFIX",
    "GIT_IMPLICIT_WORK_TREE",
    "GIT_GRAFT_FILE",
    "GIT_NO_REPLACE_OBJECTS",
    "GIT_REPLACE_REF_BASE",
    "GIT_SHALLOW_FILE",
    "GIT_CONFIG",
)
for _variable in REPOSITORY_BINDING:
    os.environ.pop(_variable, None)
# A test names the product's command as its own interpreter does, whichever launcher started the
# run: under `uv run` the product would ask uv for its tool folder and print the machine's own
# installed command. A test of that launcher sets the marker itself.
os.environ.pop("UV_RUN_RECURSION_DEPTH", None)
environment.declare_launcher()

pytest_plugins = [
    "devtools.testing.collection",
    *(["tests.agent_eval.hooks"] if (Path(__file__).parent / "agent_eval").is_dir() else []),
]


_INTERPRETER = pytest.StashKey[isolation.State]()
_WORKERS_ORDERS: dict[str, list[list[str]] | None] = {}
"""Each finished xdist worker's lock orders, None when it sent none (`pytest_testnodedown`)."""


def _interpreter_leak(item: pytest.Item) -> str:
    """What a finished test left changed in its interpreter, every fixture's teardown done; ""
    for an item whose setup recorded nothing, such as a test's own stand-in."""
    before = item.stash.get(_INTERPRETER, None)
    restored = item.stash.get(_RESTORED, set())
    return "" if before is None else isolation.interpreter_leak(item.nodeid, before, restored)


def _host_leak(item: pytest.Item, nextitem: pytest.Item | None) -> str:
    """What a finished test left of a Host in its process, every fixture's teardown done; "" when
    it left nothing. A history still recording is a wider fixture's until its module's last test;
    with none, no Host is open and none of its workers runs. Either is ended here, so the test
    that left it fails and never a later one."""
    history = sys.modules.get("alphalattice.foundation.data_layer.history_runtime")
    if history is not None and history.recording():
        if nextitem is not None and nextitem.path == item.path:
            return ""
        root = Path(history._open["root"]).name
        history.close_history()
        leaks = [isolation.history_leak(f"a wider fixture of {item.path.name}", root, True)]
        return "; ".join(filter(None, [*leaks, isolation.workers_leak(item.nodeid)]))
    return isolation.workers_leak(item.nodeid)


def _unit_contract(request: pytest.FixtureRequest) -> bool:
    """Old-source counterfactuals keep their adapters until the unit producer exists."""
    from devtools.testing import collection

    key = getattr(collection, "CONTRACT", None)
    return key is not None and key in request.node.stash and request.node.stash[key].layer == "unit"


@pytest.fixture(autouse=True)
def _seeds_read_in_place(request: pytest.FixtureRequest) -> Iterator[None]:
    """A test's copies of a session seed read its market data and Parquet in place, linked and
    read-only; one marked private_data writes them, so it gets a private copy."""
    private = request.node.get_closest_marker("private_data") is not None
    environment.RUNNING_TEST.update(
        id=request.node.nodeid, private=private, factory=request.getfixturevalue("tmp_path_factory")
    )
    try:
        yield
    finally:
        try:
            if verify := environment.RUNNING_TEST.get("verify"):
                verify(request.node.nodeid)
        finally:
            environment.RUNNING_TEST.update(id=None, private=False, factory=None, verify=None)


_machines = itertools.count()


@pytest.fixture
def native_host_services() -> Iterator[None]:
    """Compose the installed host for tests calling native owners directly."""
    from alphalattice.control.product_host.plugins.registry import BUILTIN_NATIVE_HOSTS
    from alphalattice.interface.local_application.native_usage import native_host_scope

    with native_host_scope(BUILTIN_NATIVE_HOSTS):
        yield


@pytest.fixture
def monkeypatch(_one_machine_per_test: None, monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """The test environment's `monkeypatch`, set up after the test's machine, so its patches
    unwind before the machine restores the process's root; an autouse fixture that requests
    `monkeypatch` would otherwise set it up first, and its undo would bring back the removed
    per-test root (1219-T1-2)."""
    return monkeypatch


@pytest.fixture(autouse=True)
def _one_machine_per_test(request: pytest.FixtureRequest) -> Iterator[None]:
    """Each test is one machine: its data root is made the first time it opens a workspace, a
    Host or the log, copied from this process's empty root; a test that opens none pays nothing.
    A Host a wider fixture serves keeps its own root for the tests that share it; a unit test
    has no machine and imports no data layer."""
    contract = request.node.stash.get(LAYER_CONTRACT, None)
    if contract is not None and contract.layer == "unit":
        yield
        return
    from alphalattice.foundation.data_layer import history_runtime as history

    if history.recording():
        held = {name: history._open.get(name) for name in ("workspace", "provider_series")}
        yield
        # A Host the test opened beside the wider fixture's bound the history to its own
        # workspace; the fixture's Host reads its own again.
        if history.recording():
            history._open.update(held)
        return
    history.close_history()
    assert environment.DATA_ROOT is not None
    root, empty = environment.DATA_ROOT / f"t{next(_machines)}", environment.DATA_ROOT / "empty"
    make = history.create_data_root

    def from_empty(path: Path, *, before_log_writer: bool = False) -> Any:
        if not (path / "machine" / "log.sqlite").is_file():
            if not (empty / "machine" / "log.sqlite").is_file():
                make(empty)
            shutil.copytree(empty, path, dirs_exist_ok=True)
        return make(path, before_log_writer=before_log_writer)

    # Its own patch, not the test's `monkeypatch`: a test that undoes its patches keeps its root.
    with environment.ConfigMonkeyPatch.context() as patch:
        patch.setattr(history, "create_data_root", from_empty)
        patch.setenv(history.DATA_ROOT_ENV, str(root))
        try:
            yield
        finally:
            leaked = history.recording()
            history.close_history()
            shutil.rmtree(root, ignore_errors=True)
    if leak := isolation.history_leak(request.node.nodeid, root.name, leaked):
        pytest.fail(leak, pytrace=False)


def _verify_session_seeds() -> None:
    """A write through a session seed is still a session failure, never a unit dependency."""
    if seeds := sys.modules.get("tests.researcher_methodology_surface.session_workspace"):
        assert seeds.seeds_changed() == []


def _session_cleanup(config: pytest.Config) -> ExitStack:
    if not hasattr(config, "_golden_cleanup"):
        config._golden_cleanup = ExitStack()
    return config._golden_cleanup


@pytest.fixture(autouse=True)
def project_isolation(tmp_path, tmp_path_factory, request):
    """Every test confines discovery and reads to its invocation's temporary roots."""
    base = tmp_path_factory.getbasetemp()
    allowed = base.parent if os.environ.get("PYTEST_XDIST_WORKER") else base
    with environment.project_scope(tmp_path, allowed, host_reads=not _unit_contract(request)):
        yield


@pytest.fixture(scope="session")
def golden_cache(tmp_path_factory, request):
    """Keep golden reader leases until session cleanup, after the last test's contract."""
    kwargs = {}
    if hasattr(evaluation, "GoldenRuntime"):
        kwargs.update(runtime=environment.golden_runtime(), controller=False)
    base = tmp_path_factory.getbasetemp()
    stack = _session_cleanup(request.config)
    root = stack.enter_context(getattr(evaluation, "golden_run", nullcontext)(base, **kwargs))

    def verify() -> None:
        if seeds := sys.modules.get("tests.researcher_methodology_surface.session_workspace"):
            changed = seeds.seeds_changed()
            if not changed:
                seeds.LINKED_SEEDS.clear()
            assert changed == []

    stack.callback(verify)  # Verify before releasing the invocation's reader leases.
    return root


@pytest.fixture
def setup_done(tmp_path, monkeypatch, native_host_services):
    """A checkout whose first-use setup is done (`setup_support.setup_done`), in this process
    and in the environment its subprocesses inherit; a Codex session's own item, the person's
    trust of the project, is recorded in this test's own Codex home, as Codex records it."""
    from alphalattice.interface.local_application.native_bridge import codex_project_trust
    from tests.setup_support import setup_done as done

    home = tmp_path / "codex-home"
    home.mkdir()
    root = codex_project_trust(Path.cwd(), {"CODEX_HOME": str(home)})["project_root"]
    (home / "config.toml").write_text(
        f'[projects.{json.dumps(root)}]\ntrust_level = "trusted"\n', encoding="utf-8"
    )
    with done(tmp_path) as env:
        env = {**env, "CODEX_HOME": str(home)}
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        yield env


@pytest.fixture
def host_local_clock(monkeypatch):
    """A Host in New York after local evening has crossed midnight in UTC."""
    from datetime import UTC, datetime
    from zoneinfo import ZoneInfo

    from alphalattice.protocols.actor_execution import bundles

    class HostDatetime(datetime):
        def astimezone(self, tz=None):
            return super().astimezone(tz or ZoneInfo("America/New_York"))

    monkeypatch.setattr(bundles, "datetime", HostDatetime, raising=False)
    return HostDatetime(2026, 10, 18, 2, 44, tzinfo=UTC)


# Every test runs outside an agent session and outside its caller's trace: a vendor's session
# variable, or the W3C TRACEPARENT and BAGGAGE of the process that started the run, would
# otherwise ride into each request the tests send, and into its activity and its call spans
# (LAWS OP13). A test that needs one sets it itself. Popped at import, so each worker and the
# commands it starts inherit none, and cleared from the product's frozen view, which an earlier
# import may already have taken with the runner's own.
_MAINTAINER_THREAD = os.environ.get("CODEX_THREAD_ID") or os.environ.get("CLAUDE_CODE_SESSION_ID")
_OUTSIDE_SESSION = {*(name for _vendor, name in AGENT_SESSION_VARIABLES), *TRACE_VARIABLES}
for _variable in _OUTSIDE_SESSION:
    os.environ.pop(_variable, None)
environment.declare_outside_agent_session(_OUTSIDE_SESSION)


@pytest.fixture(scope="session", autouse=True)
def git_owned_config(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Each Git a test starts reads a global configuration the suite owns, never the machine's:
    no identity, alias, hook path or template the person set, and line endings the test's own on
    every host (a Windows system autocrlf=true never decides what a fixture commits)."""
    config = tmp_path_factory.getbasetemp() / "gitconfig"
    config.write_text(
        "[core]\n\tlongpaths = true\n\tautocrlf = false\n\tsafecrlf = false\n", encoding="utf-8"
    )
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("GIT_CONFIG_GLOBAL", str(config))
        yield


@pytest.fixture
def maintainer_thread(request):
    """Managed test runs retain their caller's owner without attributing product operations."""
    worker = getattr(request.config, "workerinput", {})
    return worker.get("maintainer_thread", _MAINTAINER_THREAD)


class EvidenceRootRequests:
    """``require`` skips with the declared reason; ``path`` merely answers."""

    def __init__(self, roots: EvidenceRoots) -> None:
        self._roots = roots

    def path(self, name: str) -> Path | None:
        return self._roots.path(name)

    def require(self, name: str) -> Path:
        path = self._roots.path(name)
        if path is None:
            pytest.skip(self._roots.describe(name))
        return path


@pytest.fixture(scope="session")
def evidence_roots() -> EvidenceRootRequests:
    return EvidenceRootRequests(EvidenceRoots.load())


_ROUND_TRIP_REPORT = os.environ.get("ALPHALATTICE_ROUND_TRIP_REPORT")
"""Discovery: each offer is sent back whole, a preview's body included, and what it finds is
written to this file. A sent preview records its link, so this never runs by default."""
_observer = RoundTripObserver(report=bool(_ROUND_TRIP_REPORT))
_HOST_SCOPES: dict[int, str] = {}
"""Each Host's operations, by id, and the node id of the test or fixture scope that started it.
The observer hears every answer in the process; a test judges only its own scopes' Hosts."""
_SCOPES: list[str] = []
"""The node ids of the fixture scopes being set up now, then the running test's, innermost last."""
_STAMPED: list[int] = [0]
"""The module count last searched for the Hosts' operations, or -1 once its constructor records
each Host's scope."""


def _operations_class() -> type | None:
    """The loaded `PortfolioResearchOperations`, found by its class among the loaded modules,
    never by a quoted module path, which the impact walk reads as every test's dependency."""
    return next(
        (
            found
            for module in list(sys.modules.values())
            if isinstance(found := getattr(module, "PortfolioResearchOperations", None), type)
            and found.__module__ == getattr(module, "__name__", None)
        ),
        None,
    )


_RUNNING: list[pytest.Item] = []
"""The test pytest runs now, its fixtures' setup included."""


@pytest.hookimpl(wrapper=True)
def pytest_runtest_protocol(item: pytest.Item, nextitem: pytest.Item | None) -> Iterator[Any]:
    _RUNNING.append(item)
    unit = item.nodeid.startswith("tests/unit/")
    try:
        with environment.as_shipped() if unit else nullcontext():
            return (yield)
    finally:
        _RUNNING.pop()


def _stamp_hosts() -> None:
    """Once its module is loaded, each Host's operations record the scope that started them, a
    wider fixture's Host too: this runs before any fixture or test body can start one, and after
    each import inside one (`_stamping_import`). A unit test starts no Host and reads no module
    inventory."""
    if _STAMPED[0] in (-1, len(sys.modules)):
        return
    contract = _RUNNING[-1].stash.get(LAYER_CONTRACT, None) if _RUNNING else None
    if contract is not None and contract.layer == "unit":
        return
    _STAMPED[0] = len(sys.modules)
    if (owner := _operations_class()) is None:
        return
    built = owner.__init__

    def init(self: Any, *args: Any, **kwargs: Any) -> None:
        built(self, *args, **kwargs)
        if _SCOPES:
            _HOST_SCOPES[id(self)] = _SCOPES[-1]
        else:  # an id another Host had: its scope is unknown, so it is judged
            _HOST_SCOPES.pop(id(self), None)

    owner.__init__ = init
    _STAMPED[0] = -1
    if builtins.__import__ is _stamping_import:
        builtins.__import__ = _import


_import = builtins.__import__
_IMPORTING: list[int] = [0]
"""How deep the import statement in hand is nested; only the outermost one looks."""


def _stamping_import(*args: Any, **kwargs: Any) -> Any:
    """A Host loads its owners at their first use, inside the scope that starts it: an import
    there that loads new modules stamps the Hosts' operations before their constructor runs.
    Only the outermost import looks, once every module it loaded has run, and the hook removes
    itself once they are stamped."""
    if _IMPORTING[0] or not _SCOPES or _STAMPED[0] == -1:
        return _import(*args, **kwargs)
    before = len(sys.modules)
    _IMPORTING[0] += 1
    try:
        module = _import(*args, **kwargs)
    finally:
        _IMPORTING[0] -= 1
    if len(sys.modules) != before:
        _STAMPED[0] = 0  # a nested import may have searched before the class was defined
        _stamp_hosts()
    return module


builtins.__import__ = _stamping_import


@pytest.hookimpl(wrapper=True)
def pytest_fixture_setup(fixturedef: Any, request: pytest.FixtureRequest) -> Iterator[Any]:
    """A Host a fixture starts belongs to that fixture's scope: its test, class, module or
    package, or the session (""). A wider-scoped fixture's change to the product roots is never
    the running test's (`_wider_fixture`)."""
    _stamp_hosts()
    _SCOPES.append(request.node.nodeid)
    before = isolation.product_roots() if fixturedef.scope != "function" else None
    try:
        result = yield
    finally:
        _SCOPES.pop()
    if before is not None:
        _wider_fixture(fixturedef, before)
    return result


@pytest.fixture(autouse=True)
def _one_lock_order(request: pytest.FixtureRequest) -> Iterator[None]:
    """A test whose locks close a circle fails by the places of each step, though none hung."""
    orders = lock_order.ORDERS
    orders.test = request.node.nodeid
    yield
    if refused := orders.take_refused():
        pytest.fail("\n".join(refused), pytrace=False)


@pytest.fixture(autouse=True)
def _no_test_replaces_its_process() -> Iterator[None]:
    """A test fails by each `os.exec*` it reached, though the product caught the refusal."""
    yield
    if refused := own_process.take_refused():
        pytest.fail("\n".join(refused), pytrace=False)


@pytest.fixture(autouse=True)
def _each_log_question_reads_what_it_names() -> Iterator[None]:
    """A test fails by each question its product code asks that reads a whole workspace's events."""
    yield
    if refused := log_questions.take_refused():
        pytest.fail("\n".join(refused), pytrace=False)


@pytest.hookimpl(optionalhook=True)
def pytest_testnodedown(node: Any, error: object) -> None:
    """xdist, in the main process: keep the lock orders a finished worker saw, or that it said
    none."""
    _WORKERS_ORDERS[node.gateway.id] = getattr(node, "workeroutput", {}).get("lock_orders")


def _join_lock_orders(session: pytest.Session) -> None:
    """Hold the whole run to one order, its processes together and what no test's check saw."""
    own = lock_order.ORDERS.rows()
    if (sent := getattr(session.config, "workeroutput", None)) is not None:
        sent["lock_orders"] = own
        return
    if silent := sorted(worker for worker, rows in _WORKERS_ORDERS.items() if rows is None):
        raise RuntimeError(f"lock_order.incomplete: {', '.join(silent)} sent no lock orders")
    runs = {"main": own, **_WORKERS_ORDERS}
    kept = session.config._tmp_path_factory.getbasetemp() / "lock-orders.json"
    kept.write_text(json.dumps(runs), encoding="utf-8")
    if refused := lock_order.joined(runs.values()):
        raise RuntimeError("\n".join(refused))


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item: pytest.Item) -> Iterator[None]:
    """A Host a test body starts belongs to that test."""
    _stamp_hosts()
    _SCOPES.append(item.nodeid)
    try:
        return (yield)
    finally:
        _SCOPES.pop()


def truth_problems(host, operation, body, admits):
    """What an answer says against its Task's record or its own offers (ANSWER-TRUTH).

    A stopped Task's answer, by its record, offers no wait on it; each recovery-bound preview it
    offers, sent back as it stands, passes its owner's admission check (`admits`, which writes
    nothing), never refused as not offered or invalid; and an update offered under a dated first
    use keeps that date.
    """
    from uuid import UUID

    from alphalattice.interface.local_application.answers import stopped_problem
    from alphalattice.interface.local_application.cli_contract import offered_requests
    from alphalattice.interface.local_application.failure_codes import public_failure
    from alphalattice.interface.local_application.portfolio_research import (
        PortfolioResearchRequestDocument,
    )

    named = body.get("task_id") or body.get("blocking_task_id")
    try:
        actual = host.workspace_session.task_control_registry.task(UUID(str(named))).lifecycle
    except (AttributeError, LookupError, TypeError, ValueError):
        actual = None
    # A preview that is its own admission writes its link while checked: it is left out.
    previews = {item.preview for item in host.replans().values() if item.preview != item.admitting}
    yield from _observer.truth(
        operation,
        body,
        TruthFacts(lifecycle=None if actual is None else actual.value, previews=previews),
        offered_requests=offered_requests,
        stopped_problem=stopped_problem,
        make_request=lambda offer: PortfolioResearchRequestDocument.model_validate(
            offer
        ).to_operation_request(),
        admits=admits,
        failure_code=lambda error: public_failure(error, "operation.raised"),
        dated_facts=lambda offer: _dated_truth_facts(host, offer),
    )


def _dated_truth_facts(host, offer):
    """Read delegation after admissions, which report mode can execute. A strategy a person put to
    work beside a first use is none of its own, and its update keeps no date of the goal's."""
    if offer.get("operation") != "RESEARCH_UPDATE_PLAN":
        return None, None
    from alphalattice.control.product_host.composition.first_use_road import first_use_strategies
    from alphalattice.interface.local_application.goals import target_sessions

    first_use = getattr(getattr(host, "goals", None), "first_use", lambda: None)()
    date = None if first_use is None else first_use.declaration.target_date
    if (
        date is not None
        and host.goals.first_use_delegation(first_use)["active"]
        and offer.get("strategy_package_id") in first_use_strategies(host, first_use)
    ):
        try:
            formation = str(target_sessions(date)["formation_session"])
        except ValueError:
            formation = None
        return "RESEARCH_UPDATE_PLAN", formation
    return None, None


def plan_admission_problem(operation, body, replans, routes):
    """Hold observed re-PLAN answers to the composed owners' admission declarations."""
    from alphalattice.control.task_control.contracts import TaskLifecycle
    from alphalattice.interface.local_application.cli_contract import (
        choices,
        offered_requests,
        refused,
        request_problem,
    )
    from alphalattice.interface.local_application.portfolio_research import (
        PortfolioResearchRequestDocument,
    )

    return observed_plan_admission_problem(
        operation,
        body,
        ((item.preview, item.admitting) for item in replans.values()),
        routes,
        AdmissionPolicy(
            confirmation_admissions={
                ("DATA_UPDATE_PLAN", "CONFIRMATION_REQUIRED"): {"DATA_CHANGE_CONFIRM"}
            },
            existing_work_states={
                "WORKSPACE_PREPARE_PLAN": {state.value for state in TaskLifecycle},
                "RESEARCH_INPUT_PLAN": {
                    "QUEUED",
                    "RUNNING",
                    "DEFERRED",
                    "REVIEW_PENDING",
                    "CANCEL_REQUESTED",
                    "RECOVERY_REQUIRED",
                },
            },
            no_plan_states={
                ("RESEARCH_INPUT_PLAN", "REUSED_EXACT"),
                ("WORKSPACE_PREPARE_PLAN", "ALREADY_PREPARED"),
                ("RESEARCH_UPDATE_PLAN", "OBSERVATIONS_PENDING"),
                ("PORTFOLIO_UPDATE_PLAN", "OBSERVATIONS_PENDING"),
                ("EVIDENCE_PREVIEW", "EVIDENCE_PREREQUISITES_MISSING"),
            },
            runnable_states={"PLANNED", "CONFIRMATION_REQUIRED", "DEFINITION_PLANNED", "AVAILABLE"},
            inaccessible_confirmation=("WORKSPACE_PREPARE_PLAN", "CONFIRMATION_REQUIRED"),
            personal_confirmation=("DATA_UPDATE_PLAN", "CONFIRMATION_REQUIRED", "UNIVERSE"),
        ),
        offered_requests=offered_requests,
        request_problem=request_problem,
        choices=choices,
        validate_request=PortfolioResearchRequestDocument.model_validate,
        refused=refused,
    )


@pytest.fixture
def plan_admission_check():
    """The same whole-class observer used by every executed operation."""
    return plan_admission_problem


@pytest.fixture
def truth_check():
    """The answer-truth observer every executed operation meets, for its planted cases."""
    return truth_problems


def _host_plan_admission(host, owner, operation, body):
    """Project the observed composer's public declarations and session routes."""
    replans = host.replans()
    if not any(
        item.preview == operation and item.preview != item.admitting for item in replans.values()
    ):
        return None
    # Load the composer beside the observed Host only for its previews. A static route-module
    # import would select every test for any owner Local Web composes (TE7).
    import importlib

    session_module = importlib.import_module(
        owner.__module__.rsplit(".", 1)[0] + ".local_web_session"
    )
    routes = {
        op: {"method": method, "path": path}
        for method, path, op in (
            *session_module.OPERATION_ROUTES,
            *session_module.HANDLED_OPERATION_ROUTES,
        )
    }
    return plan_admission_problem(operation, body, replans, routes)


@pytest.fixture(autouse=True)
def _memory_checks_read_no_host(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    """The early memory refusal reads unknown memory, and skips, unless a test sets it.

    The refusal compares a plan's estimate with the machine's free memory. A fixture's work
    passes or fails by its own code, never by what else the host runs (a
    preparation fixture was refused while another heavy set held commit).
    """
    if _unit_contract(request):
        return
    # Found by its class among the loaded modules, as below: any test that can reach the gate
    # loaded it at collection through the Host's composition.
    for module in list(sys.modules.values()):
        gate = getattr(module, "ResourceGate", None)
        if isinstance(gate, type) and gate.__module__ == getattr(module, "__name__", None):
            monkeypatch.setattr(module, "available_work_memory_bytes", lambda: None)
            return


@pytest.fixture(autouse=True)
def _answers_hold_their_models(request: pytest.FixtureRequest) -> Iterator[None]:
    """Every answer an operation gives a test holds the model `schema show` publishes for it.

    Each owner is held to its published reading by every test that runs the operation (
    SC3), at the one door every caller's request passes, `PortfolioResearchOperations.execute`;
    a test that never loaded the Host's operations pays nothing.
    """
    if _unit_contract(request):
        yield
        return
    heard = len(_observer.foreign)
    _observer.begin(request.node.nodeid)
    # Found by its class among the loaded modules, never by a quoted module path, which the
    # impact walk reads as every test's dependency: the wrapper reaches only the tests that run
    # an operation, and they select themselves by their own imports. Read here, inline: the
    # unit contract proves this fixture's own module inventory read, never a helper's.
    owner = next(
        (
            found
            for module in list(sys.modules.values())
            if isinstance(found := getattr(module, "PortfolioResearchOperations", None), type)
            and found.__module__ == getattr(module, "__name__", None)
        ),
        None,
    )
    if owner is not None and not getattr(owner.execute, "held", 0):
        from alphalattice.interface.local_application.answers import answer_problem
        from alphalattice.interface.local_application.cli_contract import refusal_words
        from alphalattice.interface.local_application.failure_codes import (
            public_failure,
            untyped_failure,
        )

        original = owner.execute

        def execute(self: Any, request: Any, **kwargs: Any) -> Any:
            started_in = _HOST_SCOPES.get(id(self))
            host = "an unrecorded scope" if started_in is None else started_in or "the session"
            workspace = self.workspace_manifest.workspace_id
            try:
                body = original(self, request, **kwargs)
            except Exception as error:
                # A raised failure without a product code is a crash the caller meets as a
                # bare fingerprint (AX15's review IndexError).
                code = public_failure(error, "operation.raised")
                _observer.raised(
                    request.operation,
                    code,
                    untyped_failure=untyped_failure,
                    refusal_words=refusal_words,
                    owner=started_in,
                    context=f"Task {getattr(request, 'task_id', None)}, workspace {workspace}, "
                    f"Host of {host}",
                )
                raise
            given = (
                {item.name: getattr(request, item.name) for item in fields(request)}
                if is_dataclass(request)
                else {}
            )

            task = (
                (body.get("task_id") or body.get("blocking_task_id"))
                if isinstance(body, dict)
                else None
            )

            def truth():
                admits = self._recovery_context
                if _ROUND_TRIP_REPORT:
                    admits = lambda sent: original(self, sent)
                return truth_problems(self, request.operation, body, admits)

            _observer.answered(
                request.operation,
                body,
                given,
                answer_problem=answer_problem,
                untyped_failure=untyped_failure,
                truth=truth,
                plan_admission=lambda: _host_plan_admission(self, owner, request.operation, body),
                owner=started_in,
                context=f"Task {task}, workspace {workspace}, Host of {host}",
            )
            return body

        execute.held = 1  # type: ignore[attr-defined]
        owner.execute = execute
    yield
    report = os.environ.get("ALPHALATTICE_UNWORDED_REPORT")
    observed = _observer.finish(
        allow_untyped=request.node.get_closest_marker("untyped_failure") is not None,
        report_unworded=bool(report),
    )
    for line in _observer.foreign[heard:]:  # said where it was heard, judged by no other test
        warnings.warn(f"another scope's Host answered during this test: {line}", stacklevel=1)
    if _ROUND_TRIP_REPORT and observed.trips:
        with open(_ROUND_TRIP_REPORT, "a", encoding="utf-8") as kept:
            kept.writelines(
                f"{issue['reason']}\t{request.node.nodeid}\n" for issue in observed.trips
            )
    if observed.failure_kind == "untyped":
        pytest.fail(
            "an operation failed without a product code, a crash or a failure naming no rule "
            "(a test that causes one on purpose is marked `untyped_failure`): "
            + "; ".join(issue["reason"] for issue in observed.failures[:5]),
            pytrace=False,
        )
    if observed.unworded and report:
        # Discovery: every such code a run meets, written down rather than failed.
        with open(report, "a", encoding="utf-8") as kept:
            kept.writelines(
                f"{issue['reason']}\t{request.node.nodeid}\n" for issue in observed.unworded
            )
    if observed.failure_kind == "answer":
        pytest.fail(
            "an answer does not hold its published model, offers a request the Host does not "
            "accept as it stands, or refuses without words and a way on (OP4): "
            + "; ".join(issue["reason"] for issue in observed.failures[:5]),
            pytrace=False,
        )


_DURATIONS = Path(__file__).resolve().parents[1] / "tmp" / "test-durations.json"
"""Each test's last recorded seconds, setup to teardown, by node id. A hint: a lost or stale file
costs only the order of the next parallel run."""
_WORKER = "PYTEST_XDIST_WORKER"
_measured: dict[str, float] = {}
_failed: set[str] = set()


def _recorded_durations() -> dict[str, float]:
    try:
        payload = json.loads(_DURATIONS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(payload, dict):
        return {}
    return {str(k): float(v) for k, v in payload.items() if isinstance(v, (int, float))}


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config: pytest.Config) -> None:
    """Refuse checkout temp before collection; keep the workers' longest-first queue."""
    config.addinivalue_line(
        "markers",
        "github: GitHub's public Verify runs this test, so the nightly never does; declared at "
        "collection (release.public_manifest.declare_github)",
    )
    # The work census loads the owners it watches first of all, so its child names no lock; a
    # speed run times the product's own locks (tests/__init__.py).
    unnamed = {"ALPHALATTICE_WORK_CENSUS", "ALPHALATTICE_PERFORMANCE_RUN"}
    if not (lock_order.installed() or any(map(os.environ.get, unnamed))):
        raise pytest.UsageError("lock_order.installed_late: a product lock was made first")
    log_questions.install()
    # The test process's DuckDB driver, as each product process's entry installs it.
    from alphalattice.control.workspace_runtime import reader_threads
    from alphalattice.kernel import storage

    storage.install_driver(reader_threads.DRIVER)
    if not config.pluginmanager.is_registered(environment):  # its fixture-roots hook
        config.pluginmanager.register(environment, "tests.pytest_environment")
    checkout = Path(__file__).resolve().parents[1]
    try:
        environment.configure_temporary_roots(checkout, config.getoption("basetemp"))
    except ValueError as error:
        raise pytest.UsageError(str(error)) from error
    if not hasattr(config, "workerinput"):  # the controller alone: one warning per run
        environment.warn_unplaced(config, checkout.parents, sys.stderr)
        recorded = _recorded_durations() if config.getoption("dist", "no") != "no" else {}
        if (
            os.environ.get("ALPHALATTICE_TEST_LANE") == "nightly"
            and config.getoption("dist", "no") == "load"
            and recorded
            and 0 in recorded.values()
        ):
            from devtools.testing.collection import load_policy, scheduling_hints

            with suppress(OSError, ValueError):  # the cache cannot stop a test suite
                recorded = scheduling_hints(recorded, load_policy(checkout))
        config._recorded_scheduling_hints = recorded
    if (
        config.getoption("dist", "no") == "load"
        and config.getoption("maxschedchunk", None) is None
        and getattr(config, "_recorded_scheduling_hints", {})
    ):
        # xdist otherwise reserves a large consecutive batch on each worker.
        # Two is its minimum prefetch; explicit operator settings stay intact.
        config.option.maxschedchunk = 2


@pytest.hookimpl(optionalhook=True)
def pytest_configure_node(node: object) -> None:
    """xdist, in the main process: every worker sorts by the one reading taken here, so their
    collections agree even when another run rewrites the file meanwhile."""
    node.workerinput["recorded_durations"] = node.config._recorded_scheduling_hints  # type: ignore[attr-defined]
    node.workerinput["maintainer_thread"] = _MAINTAINER_THREAD  # type: ignore[attr-defined]
    # xdist sets config.option.dist to "no" inside a worker. Preserve the
    # controller's mode alongside the snapshot its collection uses.
    node.workerinput["recorded_distribution"] = node.config.getoption("dist", "no")  # type: ignore[attr-defined]
    workers = node.config.getoption("numprocesses", 0)  # type: ignore[attr-defined]
    batch = node.config.getoption("maxschedchunk", None)  # type: ignore[attr-defined]
    node.workerinput.update(recorded_workers=workers, recorded_batch=batch)  # type: ignore[attr-defined]


def pytest_sessionstart(session: pytest.Session) -> None:
    """Every Local Web reader shares current assets before workers collect or start a Host.

    The tests' root is their narrowest common ancestor: other case directories also start
    the Host. Only the controller runs this prerequisite, so xdist workers never race a
    build. A read-only check decides freshness, including a removed output; no old marker
    or manifest alone can stand in for the actual files.
    """
    from alphalattice.kernel.config import CACHE_ROOT_ENV, Change, declare

    basetemp = session.config._tmp_path_factory.getbasetemp()
    os.environ[CACHE_ROOT_ENV] = str(basetemp / "user-cache")
    declare(Change("test-user-cache", {CACHE_ROOT_ENV: os.environ[CACHE_ROOT_ENV]}))
    # Each process's roots live in its own basetemp; the import-time names were never made.
    if _bootstrap_data.exists():
        raise pytest.UsageError(
            f"test_bootstrap_root_made: an import made {_bootstrap_data} before the session's roots"
            " existed; it would stay in the user's Temp. Make that import read its root lazily."
        )
    environment.make_process_roots(basetemp)
    if hasattr(session.config, "workerinput") or session.config.option.collectonly:
        return
    if factory := getattr(evaluation, "golden_controller", None):
        session.config._golden_controller = factory(
            session.config._tmp_path_factory.getbasetemp(), runtime=environment.golden_runtime()
        )
        session.config._golden_controller.__enter__()
    checkout = Path(__file__).resolve().parents[1]
    command = [sys.executable, str(checkout / "scripts/build_local_web_ui.py"), "--product"]
    attempts: list[str] = []

    def run(*flags: str) -> subprocess.CompletedProcess[str]:
        phase = "check" if flags else "build"
        try:
            result = spawn.run(
                [*command, *flags],
                cwd=checkout,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
        except OSError as error:
            attempts.append(f"{phase} could not start: {type(error).__name__}: {error}")
            raise pytest.UsageError(
                "The Local Web prerequisite failed:\n" + "\n".join(attempts)
            ) from error
        output = []
        if result.stdout:
            output.append("stdout:\n" + result.stdout)
        if result.stderr:
            output.append("stderr:\n" + result.stderr)
        attempts.append(f"{phase} exit {result.returncode}:\n" + ("\n".join(output) or "no output"))
        if result.returncode not in {0, 1} or (result.returncode == 1 and not flags):
            raise pytest.UsageError("The Local Web prerequisite failed:\n" + "\n".join(attempts))
        return result

    checked = run("--check")
    if checked.returncode == 1:
        run()
        checked = run("--check")
        if checked.returncode:
            raise pytest.UsageError(
                "The Local Web build did not produce current outputs:\n" + "\n".join(attempts)
            )


@pytest.hookimpl(tryfirst=True)
def pytest_runtestloop(session: pytest.Session) -> None:
    """Keep what the collection loaded out of the garbage collector's reach. A worker holds near
    a million such objects, and one whole pass over them fell inside whichever test came next:
    0.25 to 3.7 CPU seconds, once a worker, past a unit test's one second."""
    if not session.config.option.collectonly:
        gc.collect()
        gc.freeze()


def pytest_collection_finish(session: pytest.Session) -> None:
    """Every golden variant the collected tests read is published before the first test runs
    (golden_variants.GOLDEN_VARIANTS); a reader asking for an undeclared one stops the session."""
    builder = sys.modules.get("tests.researcher_methodology_surface.real_workspace")
    if builder is not None and not session.config.option.collectonly:
        from tests.researcher_methodology_surface import golden_variants

        try:
            variants = golden_variants.variants_read(session.items)
        except golden_variants.GoldenVariantUndeclared as error:
            raise pytest.UsageError(str(error)) from None
        if variants:
            (root := builder._golden_root()).mkdir(parents=True, exist_ok=True)
            with environment.project_scope(root, root):  # confined like any test's build
                builder.warm_real_risk_golden(*variants)
        fresh_panel = any("fresh_workspace" in item.fixturenames for item in session.items)
        factor_development = any(
            "input_seed" in item.fixturenames
            and getattr(getattr(item, "callspec", None), "params", {}).get("input_seed")
            == "development"
            for item in session.items
        )
        if fresh_panel or factor_development:
            factory = session.config._tmp_path_factory
            base = factory.getbasetemp()
            if os.environ.get("PYTEST_XDIST_WORKER"):
                base = base.parent
            with environment.project_scope(base, base):
                if fresh_panel:
                    with environment.built_for(session, "fresh_workspace"):
                        builder.session_fresh_seed(factory, builder.DEVELOPMENT_SYMBOLS)
                if factor_development:
                    from tests._support.researcher_methodology_surface_fixtures import (
                        session_factor_input_seed,
                    )

                    with environment.built_for(session, "input_seed[development]"):
                        session_factor_input_seed(factory, "development")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Declare the tests GitHub runs, then start the longest work first, at the scheduler's own
    unit of dispatch.

    Default ``--dist load`` dispatches individual tests. File/scope schedulers
    retain each file's order and start its aggregate work first.

    Every worker receives one timing snapshot before collection. The timing
    sort retains equal-cost order, then balances load's first two-case batches;
    absent timings retain the scheduler's default.
    Shared immutable prerequisites belong in the owning test package's session
    support, including when load dispatches their consumers across workers.
    """
    declare_github(items, lambda item: item.stash.get(LANE_CONTRACT, None))
    workerinput = getattr(config, "workerinput", {})
    recorded = workerinput.get("recorded_durations")
    distribution = workerinput.get("recorded_distribution", config.getoption("dist", "no"))
    if not recorded or distribution not in {"load", "loadfile", "loadscope"}:
        return
    if distribution == "load":
        items.sort(key=lambda item: -recorded.get(item.nodeid, 0.0))
        workers = workerinput.get("recorded_workers", 0)
        if (
            workerinput.get("recorded_batch") == 2
            and isinstance(workers, int)
            and workers > 1
            and len(items) >= 2 * workers
        ):
            # load reserves two consecutive cases on each worker initially.
            # Pair the longest with the shortest of that first wave, rather
            # than trapping both longest cases behind the same worker.
            wave = items[: 2 * workers]
            items[: 2 * workers] = [
                item for index in range(workers) for item in (wave[index], wave[-1 - index])
            ]
        return
    modules: dict[str, list[pytest.Item]] = {}
    for item in items:
        modules.setdefault(item.nodeid.split("::", 1)[0], []).append(item)
    cost = {name: sum(recorded.get(i.nodeid, 0.0) for i in its) for name, its in modules.items()}
    items[:] = [item for name in sorted(modules, key=lambda n: -cost[n]) for item in modules[name]]


_BACKUPS = pytest.StashKey[frozenset[str]]()


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_setup(item: pytest.Item) -> Iterator[None]:
    """The workspaces backed up while a test ran, its fixtures' setup and teardown included: the
    process root kept every one to the run's end, 1.13 GB a worker at a full run's peak (mac1,
    11-07). Every test that reads backups names its own root, so this one is only a sink. Read
    outermost, before a unit test's file audit begins."""
    item.stash[_BACKUPS] = environment.backups_made()
    item.stash[_INTERPRETER] = isolation.interpreter_state()  # read by _interpreter_leak
    environment.guard_person_roots()  # a Host root outside this run's own fails the test by name
    return (yield)


_WIDER: dict[int, tuple[dict[str, str | None], set[str], dict[str, str | None]]] = {}
"""Each live wider-scoped fixture's product roots before its setup, the roots its setup changed,
and, once its scope ends, the roots as its own teardown starts."""
_RESTORED = pytest.StashKey[set[str]]()


def _fold(roots: dict[str, str | None]) -> dict[str, str | None]:
    """The running test's baseline takes a wider-scoped fixture's change, so it is never the
    test's; the baseline before, or {} with no test running."""
    if not _RUNNING or (before := _RUNNING[-1].stash.get(_INTERPRETER, None)) is None:
        return {}
    _RUNNING[-1].stash[_INTERPRETER] = (before[0], before[1], {**before[2], **roots})
    return before[2]


def _wider_fixture(fixturedef: Any, before: dict[str, str | None]) -> None:
    """A wider-scoped fixture's setup change joins the running test's baseline; a finalizer that
    runs just before its own teardown reads the roots then, so its scope's end judges the
    teardown alone."""
    after = isolation.product_roots()
    changed = {name for name, value in after.items() if value != before[name]}
    _fold({name: after[name] for name in changed})
    started: dict[str, str | None] = {}
    fixturedef.addfinalizer(lambda: started.update(isolation.product_roots()))
    _WIDER[id(fixturedef)] = (before, changed, started)


def pytest_fixture_post_finalizer(fixturedef: Any, request: pytest.FixtureRequest) -> None:
    """At its scope's end, a wider-scoped fixture's teardown puts back every root its setup or
    its teardown changed; one it left changed is put back and the fixture named. A root the
    running test left changed when the teardown began stays that test's leak."""
    if (record := _WIDER.pop(id(fixturedef), None)) is None:
        return
    before, changed, started = record
    ended = isolation.product_roots()
    touched = changed | {name for name, value in ended.items() if started.get(name) != value}
    left = sorted(name for name in touched if ended[name] != before[name])
    for name in touched:
        value = before[name]
        os.environ.pop(name, None) if value is None else os.environ.__setitem__(name, value)
    baseline = _fold({name: before[name] for name in touched})
    outstanding = {name for name in touched & baseline.keys() if started[name] != baseline[name]}
    if outstanding:  # the teardown put back what the test changed: still the test's leak
        _RUNNING[-1].stash.setdefault(_RESTORED, set()).update(outstanding)
    if left:
        raise AssertionError(
            f"tests.fixture_state_leaked: fixture {fixturedef.argname} left {left} changed at its "
            "scope's end; put them back in its teardown"
        )


@pytest.hookimpl(wrapper=True)
def pytest_runtest_teardown(item: pytest.Item, nextitem: pytest.Item | None) -> Iterator[None]:
    """A passed test's scratch goes with it, as tmp_path_retention_policy "failed" asks, and so do
    the backups its body made.

    pytest's own removal ignores errors, and on Windows a sealed golden's read-only links defeat
    it, so a passed journey's whole scratch stayed to the run's end. What still cannot go is named
    in the test's JUnit properties, never swallowed.
    """
    from _pytest.tmpdir import tmppath_result_key

    path = getattr(item, "funcargs", {}).get("tmp_path")
    passed = item.stash.get(tmppath_result_key, {}).get(
        "call", False
    )  # tmp_path's teardown drops it
    try:
        yield
    except BaseException:
        _interpreter_leak(item)  # put back; a fixture teardown failure keeps its diagnostics
        _host_leak(item, nextitem)
        raise
    else:
        # The test that leaked fails, never a later one.
        if leak := "; ".join(filter(None, [_interpreter_leak(item), _host_leak(item, nextitem)])):
            raise AssertionError(leak)
        factory = item.config._tmp_path_factory  # type: ignore[attr-defined]
        if not passed or factory._retention_policy != "failed":
            return
        owned = [path] if isinstance(path, Path) and path.exists() else []
        roots = [(owned, factory.getbasetemp())]
        if environment.BACKUP_ROOT is not None:
            made = environment.backups_made() - item.stash.get(_BACKUPS, environment.backups_made())
            roots.append(([environment.BACKUP_ROOT / n for n in made], environment.BACKUP_ROOT))
        left = [
            line
            for paths, root in roots
            for each in paths
            for line in evaluation.golden_workspaces.remove_tree(each, root)
        ]
        if left:
            item.user_properties.append(("scratch_left", "; ".join(left)[:2000]))


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    """The main process adds each phase's seconds; a worker's reports reach it too."""
    if not os.environ.get(_WORKER):
        _measured[report.nodeid] = _measured.get(report.nodeid, 0.0) + report.duration
        if report.failed:
            _failed.add(report.nodeid)


def _remove_process_root(root: Path) -> None:
    """Remove a clean session's process root, or fail its cleanup naming what stayed."""
    if log := sys.modules.get("alphalattice.foundation.data_layer.log"):
        log.release_committed_log()  # the process keeps its last reader of a log in this root
    if left := evaluation.golden_workspaces.remove_tree(root, root.parent):
        raise RuntimeError(f"process root not removed: {'; '.join(left)[:2000]}")


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """The main process merges what this run measured into the recorded seconds."""
    try:
        with ExitStack() as cleanup:
            if controller := getattr(session.config, "_golden_controller", None):
                cleanup.callback(controller.__exit__, None, None, None)
            if goldens := getattr(session.config, "_golden_cleanup", None):
                cleanup.callback(goldens.close)
            cleanup.callback(_verify_session_seeds)
            cleanup.callback(_join_lock_orders, session)
            if (root := environment.PROCESS_ROOT) is not None and exitstatus == pytest.ExitCode.OK:
                # A failed session's roots stay for its diagnosis in pytest's basetemp retention.
                cleanup.callback(_remove_process_root, root)
    except Exception as error:
        # An xdist worker's exit status alone is not propagated as a test failure.
        message = f"session fixture cleanup failed: {type(error).__name__}: {error}"
        session.config.hook.pytest_collectreport(
            report=pytest.CollectReport("session cleanup", "failed", message, [])
        )
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
    if os.environ.get(_WORKER) or not _measured:
        return
    from devtools.testing.collection import merge_timing_hints

    lines: list[str] = []
    if log := session.config.getini("log_file"):
        with suppress(OSError, UnicodeError):  # the existing cache is only a scheduling hint
            lines = Path(log).read_text(encoding="utf-8").splitlines()
    merged = merge_timing_hints(_recorded_durations(), _measured, _failed, lines)
    staged = _DURATIONS.with_name(f"{_DURATIONS.name}.{os.getpid()}")
    try:
        _DURATIONS.parent.mkdir(parents=True, exist_ok=True)
        staged.write_text(json.dumps(dict(sorted(merged.items())), indent=0) + "\n", "utf-8")
        os.replace(staged, _DURATIONS)
    except OSError:
        return
