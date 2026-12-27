"""Tasks that may run beside others run at once, within the running places and the CPU budget."""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from threading import Barrier, Event, Thread
from types import SimpleNamespace
from typing import Any, Never
from uuid import uuid4

import pytest
from threadpoolctl import OpenBLASController, threadpool_limits  # type: ignore[import-untyped]

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.capabilities.domain_contracts.bounded_memo import open_stage_digests
from alphalattice.capabilities.domain_contracts.environment import (
    numerical_thread_limit,
    numerical_thread_pools,
)
from alphalattice.capabilities.domain_contracts.source_identity import open_source_role_acquisition
from alphalattice.control.product_host.composition.application_session import (
    WorkspaceApplicationSession,
)
from alphalattice.control.product_host.composition.local_web_session import (
    runs_beside,
    runs_beside_others,
)
from alphalattice.control.task_control.contracts import TaskLifecycle
from alphalattice.control.task_control.queue import (
    read_queue_setting,
    running_places,
    write_queue_setting,
)
from alphalattice.control.task_control.registry import (
    DuckDbTaskControlRegistry,
    TaskTransitionRejected,
    resolve_task_control_database,
)
from alphalattice.control.task_control.runner import StageDisposition, StageExecutionResult
from alphalattice.control.workspace_runtime.mutation_gate import WorkspaceMutationGate
from alphalattice.evidence.alternative_evidence.runtime import execution
from alphalattice.evidence.alternative_evidence.runtime.execution import (
    TASK_LEASES,
)
from alphalattice.interface.local_application.dispatcher import (
    CommandAdmission,
    LocalBackgroundDispatcher,
)
from tests.workspace_task_runner.task_control_support import (
    FixtureTaskAdapter,
    compatibility,
    task_contract,
)

NOW = datetime(2026, 10, 9, 15, tzinfo=UTC)


HOST_PROCESSORS = 8
"""The processors these holders assume, pinned through the owner's reader rather than read from the
machine: a Task's grant keeps one processor for foreground work, so on a four-processor runner a
budget of four holds three cores, and two Tasks beside each other one each."""


@pytest.fixture(autouse=True)
def _host_processors(monkeypatch: pytest.MonkeyPatch) -> None:
    capacity = execution.runtime_machine_capacity().model_copy(
        update={"allowed_logical_processor_ids": tuple(range(HOST_PROCESSORS))}
    )
    monkeypatch.setattr(execution, "runtime_machine_capacity", lambda: capacity)


def _places(runtime: Path, running: str) -> None:
    for field, value in (("tasks_waiting", "8"), ("tasks_running", running)):
        write_queue_setting(runtime, value, chosen_by="HUMAN", chosen_at=NOW, field=field)


class _Study:
    """A Factor study's command over a fixture Task; with `waiting`, one whose turn has not come
    returns and sets it, as a refused start does."""

    command_kind = "factor_research"

    def __init__(
        self,
        session: Any,
        salt: str,
        adapter: Any,
        waiting: Event | None = None,
        study: dict[str, Any] | None = None,
    ):
        self.session, self.salt, self.adapter, self.waiting = session, salt, adapter, waiting
        self.study = study

    def admit(self) -> CommandAdmission:
        envelope, goal, plan = task_contract(salt=self.salt, study=self.study)
        task = self.session.task_control_registry.admit(
            input_envelope=envelope, goal=goal, plan=plan, observed_at=NOW
        ).record
        return CommandAdmission(task.task_id, task.lifecycle.value)

    def execute(self, task_id: Any, *, expected_task_hash: str | None = None) -> None:
        registry = self.session.task_control_registry
        if self.waiting is not None and not registry.may_start(task_id):
            self.waiting.set()
            return
        task = registry.task(task_id)
        self.session.execute_admitted(task, self.adapter, lambda: NOW, expected_task_hash)


def test_tasks_that_may_run_beside_others_share_the_places_in_queue_order(tmp_path: Path) -> None:
    """requirement: Tasks that may run beside others start together within the running places;
    one that runs alone waits for them to end and holds back every Task behind it."""
    _places(tmp_path / "runtime", "2")
    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
    )
    registry.overlapping = lambda task: task.input.payload["salt"] != "alone"
    started: list[int] = []
    registry.started = lambda: started.append(1)
    ids = {}
    for i, salt in enumerate(("a", "b", "c", "alone", "d")):
        envelope, goal, plan = task_contract(salt=salt)
        at = NOW + timedelta(seconds=i)
        ids[salt] = registry.admit(
            input_envelope=envelope, goal=goal, plan=plan, observed_at=at
        ).record.task_id

    def start() -> str | None:
        begun = registry.start_next(
            compatibility=compatibility(plan), worker_instance_id=uuid4(), observed_at=NOW
        )
        return None if begun is None else begun[0].input.payload["salt"]

    def end(salt: str) -> None:
        for step in (registry.request_cancel, registry.finalize_cancel_after_writer_stopped):
            current = registry.task(ids[salt])
            step(task_id=current.task_id, expected_task_hash=current.record_hash, observed_at=NOW)

    assert (start(), start(), start()) == ("a", "b", None)
    assert not registry.may_start(ids["c"]) and not registry.may_start(ids["d"])
    end("a")
    assert registry.may_start(ids["c"]) and start() == "c"
    end("b")
    assert start() is None and not registry.may_start(ids["alone"])
    end("c")
    assert start() == "alone" and not registry.may_start(ids["d"]) and len(started) == 4
    assert running_places(read_queue_setting(tmp_path / "runtime")) == (2, "set to 2")
    # A recovery takes a place by the same rule: alone, not beside a running Task.
    registry.mark_recovery_required(task_id=ids["alone"], failure_code="RETRY_DUE", observed_at=NOW)
    assert start() == "d"
    recover = {"compatibility": compatibility(plan), "worker_instance_id": uuid4()}
    with pytest.raises(TaskTransitionRejected, match="recovery_waits_for_the_running_task"):
        registry.restart_recovery(task_id=ids["alone"], observed_at=NOW, **recover)
    registry.overlapping = lambda _task: True
    registry.restart_recovery(task_id=ids["alone"], observed_at=NOW, **recover)


@pytest.mark.proves("composition.preparation_tasks_release_market_selection_tables")
def test_preparation_tasks_release_market_selection_tables(tmp_path, monkeypatch) -> None:
    from inspect import getsourcelines
    from uuid import UUID
    from weakref import ref

    from alphalattice.capabilities.data.calendar import materialize_calendar_schedule
    from alphalattice.control.product_host.composition.local_web_session import (
        LocalPortfolioWebSession,
    )
    from alphalattice.foundation.market_data_ops.storage import market_snapshots
    from tests.researcher_methodology_surface.real_workspace import (
        AS_OF,
        FACTOR_SCALE,
        OBSERVED_AT,
        SeededWalkProvider,
        _source_loader_for,
        history_start,
    )

    lines, first = getsourcelines(market_snapshots._read_selection)
    line = next(i for i, body in enumerate(lines, first) if ".to_arrow_table()" in body)
    allocation = f"src/alphalattice/foundation/market_data_ops/storage/market_snapshots.py:{line}"
    ending_tables = []
    release = market_snapshots.release_selection_reads

    def observe_release(reader: object) -> None:
        ending_tables.append(
            [
                (name, ref(table))
                for bodies, _ in market_snapshots._READ.values()
                for name, table in bodies.items()
                if table.num_rows
            ]
        )
        release(reader)

    def check_end(live, task_id: UUID, kind: str) -> None:
        record = live.session.task_control_registry.task(task_id)
        assert record.task_kind == kind
        assert record.lifecycle is TaskLifecycle.SUCCEEDED, (
            record.failure_code,
            live.dispatcher.failure(task_id),
        )
        (tables,) = ending_tables
        assert tables, f"market_selection.task_allocation_unobserved: {kind} {allocation}"
        alive = [name for name, table in tables if table() is not None]
        assert not alive, (
            f"market_selection.task_arrow_table_retained: {kind} {allocation} {alive}"
            + _holders(tables)  # read only on failure: a passing check keeps no reference
        )
        ending_tables.clear()

    monkeypatch.setattr(market_snapshots, "release_selection_reads", observe_release)
    symbols = tuple(f"F{i:03d}" for i in range(120))
    schedule = materialize_calendar_schedule(
        ("XNAS",), start=history_start(FACTOR_SCALE), end=AS_OF, as_of_timestamp=OBSERVED_AT
    )
    sessions = tuple(row["session_date"] for row in schedule.to_pylist())
    for repeat in range(2):
        # Fresh workspaces prevent exact Task reuse. Both run in this Host process.
        live = LocalPortfolioWebSession.from_workspace(
            tmp_path / f"workspace-{repeat}", clock=lambda: OBSERVED_AT
        )
        live.data_provider = SeededWalkProvider(symbols, sessions)
        live.data_source_loader = _source_loader_for(symbols, FACTOR_SCALE)
        with live:
            live.operations.set_cpu_budget("4", chosen_by="EXTERNAL_AUTOMATION")
            app = live.operations.preparation
            admitted = app.confirm(app.plan()["plan_hash"], caller="HUMAN")
            assert admitted.task_id is not None
            app.execute(admitted.task_id)
            check_end(live, admitted.task_id, app.task_kind)

            training = live.operations.model_training_inputs
            plan = training.plan("factor-development", None, "G2_R0_TREND")
            sent = training.prepare(plan["plan_hash"], caller="HUMAN", dispatcher=live.dispatcher)
            live.dispatcher.drain_for_tests(timeout=600)
            check_end(live, UUID(str(sent["task_id"])), training.task_kind)


def _holders(tables: list[tuple[str, Any]]) -> str:
    """What keeps each table alive at a failed ending check, read only when the check fails.

    A pyarrow Table, and a tuple or dict holding only such values, is not tracked by the
    collector, so `gc.get_referrers` cannot see its holder. Each tracked object is searched
    downward through those untracked containers, and each holder's referrers are followed up
    to a module global, a frame or a class; one holder of several tables (a projection's
    mapping) is named for each. Then the threads whose stacks hold a table, and whether each
    table is still alive once the others die or 2 s pass, and after `gc.collect`. Each table
    keeps its own lines, at most four, so a bound never hides one."""
    import gc
    import sys
    import types
    from threading import Event
    from threading import enumerate as threads
    from weakref import finalize

    own = {id(frame) for frame in _stack(sys._getframe())}
    # ids only: a strong reference here would keep a table alive through the later checks
    targets = {id(ref()): f"#{i} {name}" for i, (name, ref) in enumerate(tables) if ref()}
    found: dict[int, list[str]] = {target: [] for target in targets}

    def inside(obj: object, depth: int) -> set[int]:
        hits = set()
        for inner in gc.get_referents(obj):
            if id(inner) in targets:
                hits.add(id(inner))
            elif depth and type(inner) in (tuple, list, dict, set) and not gc.is_tracked(inner):
                hits |= inside(inner, depth - 1)
        return hits

    def named(obj: object) -> str:
        if isinstance(obj, types.FrameType):
            return f"frame {obj.f_code.co_name} {obj.f_code.co_filename}:{obj.f_lineno}"
        module = next((m for m, v in list(sys.modules.items()) if vars(v) is obj), None)
        return f"module {module}" if module else type(obj).__qualname__

    gc.unfreeze()  # a module the collection loaded can be the holder (tests/conftest.py)
    objects = gc.get_objects()  # read once; never a holder in a chain

    def chain(obj: object) -> list[str]:
        path, seen = [named(obj)], own | {id(obj), id(objects)}
        for _ in range(6):
            if path[-1].startswith(("module", "frame")):
                break
            up = [r for r in gc.get_referrers(obj) if id(r) not in seen]
            seen.add(id(up))  # this search's own list, never a holder
            if not up:
                break
            obj = next((r for r in up if named(r).startswith("module")), up[0])
            seen.add(id(obj))
            path.append(named(obj))
        return path

    for obj in objects:
        hits = set() if id(obj) in own else {t for t in inside(obj, 4) if len(found[t]) < 4}
        line = " <- ".join(chain(obj)) if hits else ""
        for target in hits:
            found[target].append(f"held by {line}")
    objects.clear()  # it holds every tracked object: a cycle must be free to die below
    obj = None

    def stacks() -> None:  # its frames end with it, before either liveness reading
        names = {thread.ident: thread.name for thread in threads()}
        for ident, frame in sys._current_frames().items():
            for f in _stack(frame):
                for target in {id(v) for v in list(f.f_locals.values())} & found.keys():
                    where = f"{f.f_code.co_name} {f.f_code.co_filename}:{f.f_lineno}"
                    found[target].append(f"thread {names.get(ident)} frame {where}")

    stacks()
    dead, live = Event(), [ref for _, ref in tables if ref() is not None]
    for ref in live:
        if (table := ref()) is not None:
            finalize(table, lambda: live.pop() if len(live) > 1 else dead.set())
    table = None
    dead.wait(2)  # the step itself: every table's death, bounded at 2 s
    later = [name for name, ref in tables if ref() is not None]
    gc.collect()
    collected = [name for name, ref in tables if ref() is not None]
    return (
        "".join(f"\n{targets[t]}: {lines or ['no tracked holder']}" for t, lines in found.items())
        + f"\nalive after up to 2 s: {later}\nalive after gc.collect: {collected}"
    )


def _stack(frame: Any) -> list[Any]:
    frames = []
    while frame is not None:
        frames.append(frame)
        frame = frame.f_back
    return frames


_KINDS = {"factor": "factor.screening-development", "risk": "risk.covariance-development"}
_KINDS["alpha"] = "alpha.model-development"


@pytest.mark.parametrize(
    ("kinds", "at_once", "ends", "held"),
    [
        (("factor", "factor"), True, ("SUCCEEDED", "SUCCEEDED"), None),
        (("risk", "alpha"), True, ("SUCCEEDED", "SUCCEEDED"), None),
        (("alpha", "alpha"), False, ("SUCCEEDED", "SUCCEEDED"), None),
        (("risk", "alpha"), True, ("SUCCEEDED", "RECOVERY_REQUIRED"), None),
        (("risk", "alpha"), True, ("CANCELLED", "SUCCEEDED"), None),
        (("risk", "alpha"), False, ("SUCCEEDED", "SUCCEEDED"), "os"),
        (("risk", "alpha"), False, ("SUCCEEDED", "SUCCEEDED"), 8_200_000_000),
        (("risk", "alpha"), False, ("SUCCEEDED", "SUCCEEDED"), 7_840_000_000),
        (("risk", "alpha"), True, ("SUCCEEDED", "SUCCEEDED"), 5_500_000_000),
    ],
    ids=[
        "two-beside",
        "risk-beside-alpha",
        "alpha-after-alpha",
        "one-fails",
        "a-cancel",
        "memory",
        "memory-tree-full",
        "memory-tree-unreserved-growth",
        "memory-tree-room",
    ],
)
def test_the_host_runs_two_studies_at_once_within_the_budget(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    kinds,
    at_once,
    ends,
    held,
) -> None:
    """requirement: two Tasks that may run beside each other (a Risk study beside an Alpha study,
    never two Alpha studies) run at once within the CPU budget, one failing or cancelled leaves
    the other to finish, and when memory admits none beside, the second runs after the first."""
    from alphalattice.capabilities.alpha_modeling.runtime.lightgbm_threads import (
        lightgbm_fit_threads,
    )
    from alphalattice.control.product_host.composition import (
        application_session,
        research_experiments,
    )
    from alphalattice.control.product_host.composition.local_web_session import runs_beside
    from tests._support.identity_fixtures import fixture_digest

    case = request.node.callspec.id
    expected_fit_threads = {"risk-beside-alpha": 1, "alpha-after-alpha": 4}.get(case)
    if held == "os":
        monkeypatch.setattr(application_session, "resident_memory_pressure", lambda: True)
    if isinstance(held, int):
        # Each study reserves 2 GiB of the 10 GB tree: 8.2 GB held leaves none; r24's 7.84 GB
        # left room for one join but not for both studies' growth; 5.5 GB leaves it for both.
        monkeypatch.setattr(application_session, "resident_memory_pressure", lambda: False)
        reading = {"private_bytes": held, "kinds": {}, "unlabelled": [], "unread": []}
        monkeypatch.setattr(application_session, "memory_reading", lambda: reading)
        # These Tasks are studies to the Host's hooks (`study`), so each reserves a study's bytes.
        reserved = {_Study.command_kind: 2 * 1024**3}
        reserve = reserved.get
        monkeypatch.setattr(application_session, "tree_reservation", lambda k, _c: reserve(k, 0))
        # The tree a serving Host owns, whose ledger its session binds.
        memory = application_session.spawn.TreeMemory("host", 10_000_000_000, "observe")
        monkeypatch.setattr(application_session.spawn, "tree_memory", lambda _kind: memory)
        monkeypatch.setattr(application_session.spawn, "host_tree_memory", lambda: memory)
    _places(tmp_path / "runtime", "2")
    execution.CpuBudgetStore(tmp_path / "runtime").write(4, chosen_by="HUMAN", chosen_at=NOW)
    both, leased, order = Barrier(2, timeout=60), [], []
    first_runs, second_leases = Event(), Event()
    load_samples: list[object] = []

    def sample_load(**kwargs):
        load_samples.append(kwargs)
        return 0.0

    def study(task: Any) -> Any:  # a study Task, as the Host's hooks read one
        return SimpleNamespace(task_kind="research_experiment", input=task.input)

    class Meeting(FixtureTaskAdapter):
        def execute_stage(self, *, task, execution, work_item):
            salt = task.input.payload["salt"]
            if work_item.stage_id == "resolve_inputs":
                leased.append(TASK_LEASES.current())
                order.append(salt)
                if at_once:
                    both.wait()  # each stage waits for the other Task's: they run at once
                elif salt == f"{kinds[0]}-0":  # the second is sent and asks its cores meanwhile
                    first_runs.set()
                    assert second_leases.wait(60)
                if expected_fit_threads is not None and salt.startswith("alpha"):
                    application = research_experiments.ResearchExperimentApplication
                    with application._fit_threads(fit, fixture_digest(salt)):
                        fit_threads.append(lightgbm_fit_threads())
            elif ends[sent.index(task.task_id)] == "RECOVERY_REQUIRED":
                raise RuntimeError("simulated process interruption")
            elif ends[sent.index(task.task_id)] == "CANCELLED":
                assert dispatcher.request_cancel(task.task_id)
                return StageExecutionResult(StageDisposition.CANCELLED)
            else:
                order.append(f"{salt}:end")
            return super().execute_stage(task=task, execution=execution, work_item=work_item)

    import platform

    original_processor = platform.processor
    expected_processor = original_processor() or platform.machine()
    processor_calls = []

    def processor():
        processor_calls.append(True)
        return original_processor()

    monkeypatch.setattr(platform, "processor", processor)
    with WorkspaceApplicationSession.acquire(tmp_path) as session:
        fit = SimpleNamespace(session=session, clock=lambda: NOW)
        fit_threads: list[int] = []
        assert len(processor_calls) == 1  # the persisted value is acquired at Host start
        monkeypatch.setattr(execution, "busy_logical_processors", sample_load)
        monkeypatch.setattr(
            research_experiments, "machine_load", lambda: execution.machine_load(sample_busy=False)
        )
        events = []
        watching = [True]

        def audit(event, _args):
            if watching[0] and event == "_wmi.exec_query":
                events.append(event)

        sys.addaudithook(audit)
        registry = session.task_control_registry
        registry.overlapping = lambda task: runs_beside_others(study(task))
        registry.beside = lambda first, second: runs_beside(study(first), study(second))
        dispatcher = LocalBackgroundDispatcher(
            registry, version_moved_error=TaskTransitionRejected, workers=lambda: 2
        )
        registry.started = dispatcher.drive_waiting
        lease = TASK_LEASES.lease

        def leasing(task_id, *args, **kwargs):
            if TASK_LEASES.holders():
                second_leases.set()
            return lease(task_id, *args, **kwargs)

        monkeypatch.setattr(TASK_LEASES, "lease", leasing)
        sent: list[Any] = []
        try:
            for index, kind in enumerate(kinds):
                assert at_once or not index or first_runs.wait(60)
                plan = {"program": {"kind": _KINDS[kind]}, "qualification_family": None}
                command = _Study(session, f"{kind}-{index}", Meeting(), study=plan)
                sent.append(dispatcher.submit(command).task_id)
            dispatcher.drain_for_tests()
            assert [registry.task(task_id).lifecycle.value for task_id in sent] == list(ends)
        finally:
            watching[0] = False
            dispatcher.close()
    assert not load_samples, "explicit Task CPU budgets do not sample live load"
    assert not (set(sent) & set(TASK_LEASES.holders()))
    assert events == []  # startup is excluded; served Task requests issue no WMI query
    log = (tmp_path / "runtime" / "execution" / "tasks.jsonl").read_text(encoding="utf-8")
    # Each Task's last line is the one it ran with; a command driven again wrote one before it.
    lines = list({row["task_id"]: row for row in map(json.loads, log.splitlines())}.values())
    assert len(processor_calls) == 1  # no processor/WMI lookup while requests run
    assert {line["platform"]["processor"] for line in lines} == {expected_processor}
    assert all(
        line["cpu_budget"] == 4 and line["machine"]["busy_processors"] is None for line in lines
    )
    assert sorted(leased) == sorted(line["cores"] for line in lines)
    if expected_fit_threads is not None:
        assert fit_threads == [expected_fit_threads] * kinds.count("alpha")
    if not at_once:  # the second starts once the first has ended, with the whole budget
        first, second = (f"{kind}-{index}" for index, kind in enumerate(kinds))
        assert order == [first, f"{first}:end", second, f"{second}:end"]
        assert [line["running_beside"] for line in lines] == [0, 0]
        assert ("memory admits none beside them: available memory" in lines[1]["reason"]) == (
            case == "memory"
        )
        assert ("after a release, as the Host's tree may reach" in lines[1]["reason"]) == (
            case.startswith("memory-tree")
        )
        return
    # Either task can observe the other after both have started; the barrier above
    # proves overlap, while each snapshot must stay within the two-place budget.
    assert sorted(line["running_beside"] for line in lines) in ([0, 1], [1, 1])
    assert sum(line["cores"] for line in lines) <= lines[0]["cpu_ceiling"]
    assert sorted(line["cores"] for line in lines) == [2, 2]
    assert all(
        ("thread below_normal" in line["priority"]) == (sys.platform == "win32") for line in lines
    )


@pytest.mark.parametrize(
    "refusal", [ValueError, TaskTransitionRejected], ids=["value_error", "transition_rejected"]
)
def test_a_command_that_read_the_head_before_another_start_is_driven_again(
    tmp_path: Path, refusal: type[Exception]
) -> None:
    """regression: a Task's command read the queue's head before an earlier Task's start
    committed, was refused (the runner's or the registry's mismatch) and was dropped though it
    could then start; a run that stops stays the command's, with its failure."""
    _places(tmp_path / "runtime", "2")
    with WorkspaceApplicationSession.acquire(tmp_path) as session:
        registry = session.task_control_registry
        registry.overlapping = lambda _task: True
        envelope, goal, plan = task_contract(salt="first")
        registry.admit(input_envelope=envelope, goal=goal, plan=plan, observed_at=NOW)
        calls: list[object] = []
        scoped: list[object] = []  # each run hashes and observes once outside its stages

        class Second:
            command_kind = "factor_research"

            def admit(self) -> CommandAdmission:
                scoped.append(open_stage_digests() is not None)
                envelope, goal, plan = task_contract(salt="second")
                task = registry.admit(
                    input_envelope=envelope, goal=goal, plan=plan, observed_at=NOW
                ).record
                return CommandAdmission(task.task_id, task.lifecycle.value)

            def execute(self, task_id, *, expected_task_hash=None):
                calls.append(task_id)
                scoped.append(None not in (open_stage_digests(), open_source_role_acquisition()))
                if len(calls) == 1:  # the first Task's start lands after this read of the head
                    registry.start_next(
                        compatibility=compatibility(plan),
                        worker_instance_id=uuid4(),
                        observed_at=NOW,
                    )
                    raise refusal("task_control.queued_task_identity_mismatch")
                session.execute_admitted(
                    registry.task(task_id), FixtureTaskAdapter(), lambda: NOW, expected_task_hash
                )

        dispatcher = LocalBackgroundDispatcher(
            registry, version_moved_error=TaskTransitionRejected, workers=lambda: 2
        )
        registry.started = dispatcher.drive_waiting
        try:
            second = dispatcher.submit(Second()).task_id
            dispatcher.drain_for_tests()
            assert registry.task(second).lifecycle is TaskLifecycle.SUCCEEDED and len(calls) == 2
            assert all(scoped) and len(scoped) == 3
            stopping = FixtureTaskAdapter(fail_once=True)
            Second.execute = lambda self, task_id, **_: session.execute_admitted(  # type: ignore[method-assign]
                registry.task(task_id), stopping, lambda: NOW
            )
            stopped = dispatcher.submit(Second()).task_id
            dispatcher.drain_for_tests()
            assert registry.task(stopped).lifecycle is TaskLifecycle.RECOVERY_REQUIRED
            failure = str(dispatcher.failure(stopped))
            assert "simulated process interruption" in failure and stopping.executed == [
                "resolve_inputs"
            ]
        finally:
            dispatcher.close()


def test_a_command_waiting_its_turn_at_a_close_runs_before_the_workers_stop(
    tmp_path: Path,
) -> None:
    """regression: a command deferred behind a running Task was dropped when the dispatcher
    closed, though a queued one runs before the workers stop; its Task stayed queued."""
    _places(tmp_path / "runtime", "2")
    release, tried = Event(), Event()

    class Held(FixtureTaskAdapter):
        def execute_stage(self, *, task, execution, work_item):
            release.wait(60)  # the first Task runs until the close has begun
            return super().execute_stage(task=task, execution=execution, work_item=work_item)

    with WorkspaceApplicationSession.acquire(tmp_path) as session:
        registry = session.task_control_registry
        dispatcher = LocalBackgroundDispatcher(
            registry, version_moved_error=TaskTransitionRejected, workers=lambda: 2
        )
        registry.started = dispatcher.drive_waiting
        dispatcher.submit(_Study(session, "one", Held(), tried))
        second = dispatcher.submit(_Study(session, "two", FixtureTaskAdapter(), tried)).task_id
        assert tried.wait(60)  # its turn had not come: the first Task holds the place
        closing = Thread(target=dispatcher.close)
        closing.start()
        while not dispatcher.closing:
            closing.join(0.01)
        release.set()
        closing.join(60)
        assert registry.task(second).lifecycle is TaskLifecycle.SUCCEEDED


def test_studies_other_than_alpha_and_the_install_may_run_beside_others() -> None:
    """requirement: Risk and Factor studies and the Evidence install may run beside others; an
    Alpha study, a qualification and any other Task run alone. The default preparation shares the
    place of the Risk study whose returns it reads only once that exact writer has proved them."""

    def task(kind: str, kept: dict | None = None) -> Any:
        return SimpleNamespace(task_kind=kind, input=SimpleNamespace(payload=kept or {}))

    def study(kind: str, family: object = None) -> Any:
        plan = {"program": {"kind": kind}, "qualification_family": family}
        return task("research_experiment", {"plan": plan})

    assert all(
        map(runs_beside_others, (study("risk.covariance-development"), task("evidence_install")))
    )
    assert runs_beside_others(study("factor.screening-development"))
    assert not any(
        map(
            runs_beside_others,
            (
                study("alpha.model-development"),
                study("risk.covariance-development", {"members": []}),
                task("workspace_preparation"),
            ),
        )
    )
    risk = study("risk.covariance-development")
    risk.task_id = uuid4()
    request = {"risk_task_id": str(risk.task_id)}
    plan = {"request": request}
    build = task("research_strategy_preparation", {"plan": plan})
    proved: list[tuple[Any, Any]] = []
    ready = lambda preparation, writer: proved.append((preparation, writer)) or True
    assert runs_beside(build, risk, returns_ready=ready)
    assert runs_beside(risk, build, returns_ready=ready)
    assert proved == [(build, risk), (build, risk)]  # asked of that exact writer, either order
    # A queued or recovered preparation waits until its restarted writer proves the returns.
    assert not runs_beside(build, risk, returns_ready=lambda preparation, writer: False)
    assert not runs_beside(build, risk)
    plan["selected_book"] = {"risk_surface_hash": "sizing"}
    assert not runs_beside(build, risk, returns_ready=ready)
    del plan["selected_book"]
    request["risk_task_id"] = str(uuid4())
    assert not runs_beside(build, risk, returns_ready=ready)
    # The writer's proof drives the queue, so the preparation held back above starts then.
    from alphalattice.control.product_host.composition.research_experiments import (
        ResearchExperimentApplication as Experiments,
    )

    driven: list[int] = []
    told: list[object] = []  # the Task's status now offers its Strategy controls: a held wake
    writer = SimpleNamespace(
        _risk_returns={},
        dispatcher=SimpleNamespace(drive_waiting=lambda: driven.append(1)),
        offered=told.append,
    )
    Experiments._risk_returns_ready(writer, risk.task_id, "binding", Path("returns"), "digest")
    assert driven == [1] and told == [risk.task_id]
    assert Experiments.risk_returns(writer, risk.task_id, "binding") == (Path("returns"), "digest")
    assert Experiments.risk_returns(writer, risk.task_id, "another-input") is None


_PRELOADED_INSIDE = """import contextlib, json
import numpy  # numpy's BLAS is loaded before any scope opens
from alphalattice.capabilities.domain_contracts.environment import (
    numerical_thread_limit, numerical_thread_pools)
from alphalattice.kernel.resources import numerical
from alphalattice.kernel.resources.numerical import _scipy_blas
loads, override = [], numerical.native_override
@contextlib.contextmanager
def watched(change):  # SciPy's load override: held under the scope lock, by one owner
    loads.append(numerical._LIMITS_LOCK.locked())
    with override(change):
        yield
numerical.native_override = watched
def pools(): return sorted((p["internal_api"], _scipy_blas(p["filepath"]), p["num_threads"])
                           for p in numerical_thread_pools())
with numerical_thread_limit(2, preload_models=False):  # loads SciPy's BLAS, not OpenMP
    outer = pools()
    with numerical_thread_limit(3):  # its preload loads scikit-learn's OpenMP inside the scope
        inner = pools()
print(json.dumps({"outer": outer, "inner": inner, "after": pools(), "loads": loads}))
"""


@pytest.mark.parametrize(
    "case",
    [
        pytest.param("this-thread", id="this-thread"),
        pytest.param("set-first", id="a-live-thread-set-first"),
        pytest.param("preloaded-inside", id="a-nested-scopes-preload-is-held"),
        pytest.param("blas-inside", id="a-blas-pool-loaded-inside-is-refused"),
        pytest.param("refused-at-close", id="a-discovery-refused-at-close-still-restores"),
        pytest.param("no-pools", id="a-nested-scope-over-no-reported-pool-opens"),
    ],
)
def test_thread_limits_closing_out_of_order_never_leave_an_open_scope_unlimited(
    case: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """regression: the limit is the process's, so no scope closing first, no other live thread
    holding OpenBLAS's pool and no nested scope's preload leaves it unlimited; a BLAS pool that
    bypassed the preload is refused by name at the close of the scope it appeared in."""

    def counts() -> list[int]:
        return [pool["num_threads"] for pool in numerical_thread_pools()]

    if case in {"blas-inside", "refused-at-close", "no-pools"}:  # a stubbed pool report
        pools = [] if case == "no-pools" else [{"user_api": "blas", "filepath": "preloaded-blas"}]
        limited: list[tuple[list[str], int]] = []
        restored: list[int] = []

        class View:  # the owner's pool view: what it reports, selects and limits
            def __init__(self, held: list[dict] | None = None) -> None:
                self.held = held

            def info(self) -> list[dict]:
                return list(pools if self.held is None else self.held)

            def select(self, filepath: list[str]) -> View:
                return View([pool for pool in self.info() if pool["filepath"] in filepath])

            def limit(self, limits: int) -> View:
                limited.append((sorted(pool["filepath"] for pool in self.info()), limits))
                return self

            def restore_original_limits(self) -> None:
                restored.append(len(limited))

        def read() -> View:  # a new view each read, as a module load gives
            if case == "refused-at-close" and limited:
                raise RuntimeError("numerical thread-pool module snapshot unavailable")
            return View()

        owner = "alphalattice.kernel.resources.numerical"
        monkeypatch.setattr(f"{owner}._thread_pool_controller", read)
    if case == "no-pools":  # macOS's Accelerate: the outer scope holds nothing, the inner opens
        with (
            numerical_thread_limit(2, preload_models=False),
            numerical_thread_limit(3, preload_models=False),
        ):
            pass
        assert limited == []
        return
    if case == "refused-at-close":  # the close's discovery refuses: its setting is still undone
        with pytest.raises(RuntimeError, match="unavailable"), numerical_thread_limit(1):
            pass
        assert (limited, restored) == ([(["preloaded-blas"], 1)], [1])
        return
    if case == "blas-inside":  # real BLAS is all preloaded at entry: a stub shows a late one
        outer = numerical_thread_limit(1, preload_models=False)
        outer.__enter__()
        with (  # the looser scope: its close alone would not set the pools again
            pytest.raises(RuntimeError, match="late-blas"),
            numerical_thread_limit(2, preload_models=False),
        ):
            pools.append({"user_api": "blas", "filepath": "late-blas"})
        assert limited[-1] == (["late-blas", "preloaded-blas"], 1)  # held, not at full width
        with pytest.raises(RuntimeError, match="late-blas"):  # absent at its open too
            outer.__exit__(None, None, None)
        return
    if case == "preloaded-inside":  # a fresh interpreter: this one has loaded every library
        probe = spawn.run(
            [sys.executable, "-c", _PRELOADED_INSIDE],
            capture_output=True,
            text=True,
            timeout=60,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        assert probe.returncode == 0, probe.stdout + probe.stderr
        read = json.loads(probe.stdout)
        assert read["loads"] == [True], read  # SciPy loaded once, under the scope lock
        apis = {scope: {api for api, _, _ in read[scope]} for scope in ("outer", "inner")}
        assert "openmp" not in apis["outer"] and "openmp" in apis["inner"]
        # SciPy's own BLAS copy stays at one thread; every other pool holds the inner limit.
        # Where SciPy links a BLAS threadpoolctl does not report (macOS's Accelerate) there is
        # no copy to read, so its set is empty there and {1} wherever it is seen.
        assert {threads for _, scipy, threads in read["inner"] if not scipy} == {2}, read
        assert {threads for _, scipy, threads in read["inner"] if scipy} <= {1}, read
        # ... and it loaded at one: the closed scopes restore it to its load width, still one.
        assert {threads for _, scipy, threads in read["after"] if scipy} <= {1}, read
        return

    def fitted_once() -> None:  # a Host thread that ran one fit and stays alive
        with numerical_thread_limit(2):
            pass
        fitted.set()  # its scope closed: the counts below are read with no scope of it open
        assert ended.wait(30)

    set_first = case == "set-first"
    fitted, ended = Event(), Event()
    other = Thread(target=fitted_once, daemon=True)
    with numerical_thread_limit(1):  # the first scope loads the libraries it holds; this does
        pass
    if set_first:  # as at a Host's start, no thread has set the pool before the other's fit
        OpenBLASController.clear_controlling_thread(force=True)
        other.start()
        assert fitted.wait(30)
    try:
        with threadpool_limits(limits=3):  # a known count above one for the scopes to narrow
            before = counts()
            assert before and max(before) > 1
            first, second = numerical_thread_limit(2), numerical_thread_limit(1)
            first.__enter__()
            second.__enter__()
            first.__exit__(None, None, None)
            assert set(counts()) == {1}
            with pytest.raises(RuntimeError), numerical_thread_limit(2):
                raise RuntimeError("a fit that failed inside its scope")
            assert set(counts()) == {1}
            second.__exit__(None, None, None)
            assert counts() == before
    finally:
        ended.set()
        if set_first:
            other.join(30)


def _dispatch_case(tmp_path: Path, *, width, extra, expected) -> None:
    runtime = tmp_path / "runtime"
    _places(runtime, str(width))
    execution.CpuBudgetStore(runtime).write(width, chosen_by="HUMAN", chosen_at=NOW)
    begun = Barrier(width + 1, timeout=20)
    release, queued_started = Event(), Event()
    order: list[str] = []
    lease = TASK_LEASES.lease

    def request_one_core(task_id, _cores, places, **policy):
        # These synthetic Tasks only hold their places while the dispatcher queues work.
        policy["workers"] = 1
        return lease(task_id, 1, places, **policy)

    class Held(FixtureTaskAdapter):
        def execute_stage(self, *, task, execution, work_item):
            if work_item.stage_id == "resolve_inputs":
                begun.wait()
                assert release.wait(20)
            return super().execute_stage(task=task, execution=execution, work_item=work_item)

    class Remembered(FixtureTaskAdapter):
        def execute_stage(self, *, task, execution, work_item):
            if work_item.stage_id == "resolve_inputs":
                queued_started.set()
                order.append(task.input.payload["salt"])
            return super().execute_stage(task=task, execution=execution, work_item=work_item)

    with (
        pytest.MonkeyPatch.context() as fixture,
        WorkspaceApplicationSession.acquire(tmp_path) as session,
    ):
        fixture.setattr(TASK_LEASES, "lease", request_one_core)
        registry = session.task_control_registry
        registry.overlapping = lambda _task: True
        dispatcher = LocalBackgroundDispatcher(
            registry, version_moved_error=TaskTransitionRejected, workers=lambda: width
        )
        registry.started = dispatcher.drive_waiting
        try:
            active = [
                dispatcher.submit(_Study(session, f"held-{index}", Held())).task_id
                for index in range(width)
            ]
            try:
                begun.wait()
                queued = []
                for lane in extra:
                    command = _Study(session, lane, Remembered())
                    submission = (
                        dispatcher.admit_request(partial(dispatcher.submit, command))
                        if lane == "interactive"
                        else dispatcher.submit(command)
                    )
                    queued.append(submission.task_id)
                assert not queued_started.is_set()
                assert {
                    task.task_id
                    for task in registry.tasks()
                    if task.lifecycle is TaskLifecycle.RUNNING
                } == set(active)
                assert set(TASK_LEASES.holders()) == set(active)
            finally:
                release.set()
            dispatcher.drain_for_tests(timeout=20)
            remaining = {}
            for task_id in (*active, *queued):
                task = registry.task(task_id)
                if task.lifecycle is not TaskLifecycle.SUCCEEDED:
                    remaining[task.input.payload["salt"]] = (
                        task.lifecycle,
                        task.failure_code,
                        dispatcher.failure(task_id),
                    )
            assert remaining == {}, (remaining, order)
        finally:
            dispatcher.close(timeout=5)
    assert tuple(order) == expected


def _query_stop_case(tmp_path: Path, *, deadline: bool) -> None:
    from concurrent.futures import Future
    from contextlib import closing, suppress
    from threading import Timer

    import duckdb

    import alphalattice.kernel.execution.cancel as cancellation
    from alphalattice.control.workspace_runtime.database import open_workspace_database

    entered, interrupted = Event(), Event()
    raw = []
    finished = Future()

    def announce(_index: int) -> bool:
        entered.set()
        return True

    class Query(FixtureTaskAdapter):
        def execute_stage(self, **_arguments: Any) -> Never:
            with closing(open_workspace_database(tmp_path / "query.duckdb", read_only=False)) as db:
                db.execute("SET threads = 1")
                db.create_function("announce", announce, ["BIGINT"], "BOOLEAN", side_effects=True)
                raw.append(db._raw)
                try:
                    db.execute(
                        "SELECT sum(hash(i)) FROM range(1000000000) AS work(i)"
                        " WHERE i <> 0 OR announce(i)"
                    ).fetchall()
                except duckdb.InterruptException:
                    interrupted.set()
                    raise
            raise AssertionError("the live query completed before its execution was stopped")

    def short_timer(seconds, action, args):
        assert 0 < seconds < float("inf")
        return Timer(3, action, args)

    with (
        WorkspaceApplicationSession.acquire(tmp_path) as session,
        pytest.MonkeyPatch.context() as patch,
    ):
        if deadline:
            patch.setattr(cancellation, "Timer", short_timer)
        registry = session.task_control_registry
        envelope, goal, plan = task_contract(salt="execution-query-stop")
        task = registry.admit(input_envelope=envelope, goal=goal, plan=plan, observed_at=NOW).record
        adapter = Query()

        def clock():
            return NOW + timedelta(seconds=1)

        def drive() -> None:
            try:
                finished.set_result(session.execute_admitted(task, adapter, clock))
            except BaseException as error:
                finished.set_exception(error)

        work = Thread(target=drive)
        work.start()
        try:
            assert entered.wait(8), (
                finished.exception() if finished.done() else "query never entered"
            )
            if not deadline:
                current = registry.task(task.task_id)
                registry.request_cancel(
                    task_id=task.task_id,
                    expected_task_hash=current.record_hash,
                    observed_at=NOW + timedelta(seconds=1),
                )
            assert interrupted.wait(5 if deadline else 1), "DuckDB did not receive its interrupt"
            stopped = finished.result(timeout=5)
            assert stopped is not None
            if deadline:
                assert stopped.lifecycle is TaskLifecycle.RECOVERY_REQUIRED
                assert stopped.failure_code == "execution.timeout"
            else:
                assert stopped.lifecycle is TaskLifecycle.CANCELLED
        finally:
            if work.is_alive() and raw and not interrupted.is_set():
                # A failing mutation must still release its test-owned raw query.
                with suppress(duckdb.Error):
                    raw[0].interrupt()
            work.join(5)
            assert not work.is_alive()


def _crash_case(tmp_path: Path) -> None:
    from alphalattice.control.task_control import child
    from alphalattice.control.task_control.runner import TaskControlRunner
    from tests.integration.task_control.test_task_child import HERE

    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
    )
    envelope, goal, plan = task_contract(salt="execution-crashed-worker")
    task = registry.admit(input_envelope=envelope, goal=goal, plan=plan, observed_at=NOW).record

    class CrashingStage(FixtureTaskAdapter):
        def execute_stage(self, **_arguments: Any) -> Never:
            child.run_in_child(f"{HERE}:ended", {})
            raise AssertionError("the exited child returned to its stage")

    adapter = CrashingStage()
    runner = TaskControlRunner(
        registry=registry,
        adapters={adapter.task_kind: adapter},
        runtime_path=str(tmp_path / "task-runtime.sqlite"),
        clock=lambda: NOW + timedelta(seconds=1),
    )
    try:
        first = child.run_in_child(f"{HERE}:doubled", {"value": 1})
        (generation,) = child._WORKERS[0]._processes.values()
        with pytest.raises(child.ChildInterrupted, match=r"^task_control\.child_process_ended$"):
            runner.run_next()
        stopped = registry.task(task.task_id)
        assert stopped.lifecycle is TaskLifecycle.RECOVERY_REQUIRED
        assert stopped.failure_code == "TASK_EXECUTION_INTERRUPTED"
        interrupted = next(
            item for item in registry.work_items(task.task_id) if item.stage_id == "resolve_inputs"
        )
        assert interrupted.failure_cause is not None
        assert interrupted.failure_cause.detail == "task_control.child_process_ended"
        assert generation.exitcode == 7 and 0 not in child._WORKERS

        second = child.run_in_child(f"{HERE}:doubled", {"value": 2})
        assert second["value"] == 4 and second["pid"] != first["pid"]
    finally:
        runner.close()
        if (worker := child._WORKERS.get(0)) is not None:
            child._retire_worker(0, worker, wait_for_exit=True)


@pytest.mark.proves("execution.orders_tasks_within_the_grant")
@pytest.mark.parametrize(
    "case",
    [
        pytest.param(
            partial(
                _dispatch_case,
                width=1,
                extra=("background", "interactive"),
                expected=("interactive", "background"),
            ),
            id="interactive ahead of queued background",
        ),
        pytest.param(
            partial(_dispatch_case, width=4, extra=("background",), expected=("background",)),
            id="five background Tasks on four cores",
        ),
        pytest.param(partial(_query_stop_case, deadline=False), id="cancel a running DuckDB query"),
        pytest.param(partial(_query_stop_case, deadline=True), id="Task execution timeout"),
        pytest.param(_crash_case, id="a crashed worker is replaced"),
    ],
)
def test_execution_admits_tasks_in_their_lane_within_the_grant(tmp_path: Path, case) -> None:
    case(tmp_path)


@pytest.mark.proves("execution.a_running_task_gives_way_to_the_dailys_task_at_its_work_boundary")
@pytest.mark.parametrize(
    "memory",
    [
        "admits",
        "refuses at the boundary",
        "budget unread when sent",
        "budget unread at the boundary",
        "reading unread when sent",
        "reading unread at the boundary",
    ],
)
def test_a_running_task_gives_its_cores_to_the_dailys_task_at_its_work_boundary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, memory: str
) -> None:
    """requirement: a follower submits a Task through the Host and, while it holds the whole
    grant, the Daily's Task: the Daily takes the cores when that Task's running stage ends,
    not at its end, unless memory, or a Host tree budget or reading it cannot read, refuses."""
    from alphalattice.control.product_host.composition import application_session

    # Memory admits the Daily when it is sent; "refuses" turns it away at the holder's boundary.
    pressure = iter([False] + [memory == "refuses at the boundary"] * 8)
    monkeypatch.setattr(application_session, "resident_memory_pressure", lambda: next(pressure))
    # An unread budget or reading from the start, or from when the Daily waits for its cores.
    unread = [memory.endswith("when sent")]

    def tree_memory(kind: str) -> SimpleNamespace:
        if kind == "host" and unread[0] and memory.startswith("budget"):
            raise ValueError("spawn.tree_memory_budget_invalid: host")
        budget = 10_000_000_000 if kind == "host" and memory.startswith("reading") else None
        return SimpleNamespace(budget_bytes=budget)

    reading = {"private_bytes": 1, "kinds": {}, "unlabelled": [], "unread": []}
    monkeypatch.setattr(application_session.spawn, "tree_memory", tree_memory)
    monkeypatch.setattr(
        application_session, "memory_reading", lambda: None if unread[0] else reading
    )
    monkeypatch.setattr(
        application_session,
        "lease_rank",
        lambda task: "daily" if task.input.payload["salt"] == "daily" else "ordinary",
    )
    _places(tmp_path / "runtime", "2")
    execution.CpuBudgetStore(tmp_path / "runtime").write(4, chosen_by="HUMAN", chosen_at=NOW)
    evidence_runs, go, daily_waits = Event(), Event(), Event()
    stages: list[str] = []
    granted: dict[Any, int] = {}

    class Stages(FixtureTaskAdapter):
        def execute_stage(self, *, task, execution, work_item):
            salt = task.input.payload["salt"]
            stages.append(f"{salt}:{work_item.stage_id}")
            if salt == "evidence" and work_item.stage_id == "resolve_inputs":
                evidence_runs.set()
                assert go.wait(60)
            return super().execute_stage(task=task, execution=execution, work_item=work_item)

    wait_for, grant = TASK_LEASES._turn.wait_for, TASK_LEASES._leases.grant

    def waiting(predicate):
        if any(waiter.rank == "daily" for waiter in TASK_LEASES._waiting):
            unread[0] = unread[0] or memory.endswith("at the boundary")
            daily_waits.set()
        return wait_for(predicate)

    def debit(holder, amount):  # the Evidence stages done when each grant is given
        granted.setdefault(holder, sum(stage.startswith("evidence:") for stage in stages))
        return grant(holder, amount)

    monkeypatch.setattr(TASK_LEASES._turn, "wait_for", waiting)
    monkeypatch.setattr(TASK_LEASES._leases, "grant", debit)
    with WorkspaceApplicationSession.acquire(tmp_path) as session:
        registry = session.task_control_registry
        registry.overlapping = lambda task: task.input.payload["salt"] == "daily"
        registry.beside = lambda first, second: True
        dispatcher = LocalBackgroundDispatcher(
            registry, version_moved_error=TaskTransitionRejected, workers=lambda: 2
        )
        registry.started = dispatcher.drive_waiting
        try:
            sent = [dispatcher.submit(_Study(session, "evidence", Stages())).task_id]
            assert evidence_runs.wait(60)  # it holds the whole grant, alone
            sent.append(dispatcher.submit(_Study(session, "daily", Stages())).task_id)
            assert daily_waits.wait(60)  # the Daily waits for cores behind it
            go.set()
            dispatcher.drain_for_tests()
            assert [registry.task(task_id).lifecycle.value for task_id in sent] == [
                "SUCCEEDED",
                "SUCCEEDED",
            ]
        finally:
            go.set()
            dispatcher.close()
    assert granted[sent[1]] == (1 if memory == "admits" else 2)
    assert sorted(stages) == sorted(
        f"{salt}:{stage}"
        for salt in ("evidence", "daily")
        for stage in ("resolve_inputs", "publish_result")
    )
    assert TASK_LEASES.holders() == ()


@pytest.mark.proves("execution.a_running_task_gives_way_to_the_dailys_task_at_its_work_boundary")
def test_a_stop_while_a_task_waits_at_its_work_boundary_starts_no_further_stage(
    tmp_path: Path,
) -> None:
    """requirement: the Host's stop that comes while a Task waits at its work boundary for its
    cores is read after they are back, before any further stage starts; the stage it finished
    is kept for recovery."""
    from alphalattice.capabilities.domain_contracts.host_stop import host_stop_scope
    from alphalattice.control.task_control.runner import TaskControlRunner

    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
    )
    envelope, goal, plan = task_contract(salt="parked-stop")
    task = registry.admit(input_envelope=envelope, goal=goal, plan=plan, observed_at=NOW).record
    stopping, boundaries = Event(), []

    def boundary() -> None:  # the second boundary, between the stages, parks while the stop comes
        boundaries.append(len(boundaries))
        if len(boundaries) == 2:
            stopping.set()

    adapter = FixtureTaskAdapter()
    runner = TaskControlRunner(
        registry=registry,
        adapters={adapter.task_kind: adapter},
        runtime_path=str(tmp_path / "task-runtime.sqlite"),
        clock=lambda: NOW,
        heartbeat_seconds=0.01,
        work_boundary=boundary,
    )
    try:
        with host_stop_scope(stopping.is_set):
            stopped = runner.run_next()
    finally:
        runner.close()
    assert stopped is not None and stopped.lifecycle is TaskLifecycle.RECOVERY_REQUIRED
    assert adapter.executed == ["resolve_inputs"] and boundaries == [0, 1]
    assert registry.safe_projection(task.task_id).verified_stage_count == 1


@pytest.mark.proves("execution.a_running_task_gives_way_to_the_dailys_task_at_its_work_boundary")
def test_a_task_reaches_its_work_boundary_only_with_no_item_in_flight(tmp_path: Path) -> None:
    """requirement: a Task running two items at once meets its work boundary only when neither
    is in flight, so it never hands back cores a sibling item still uses."""
    from alphalattice.control.task_control.contracts import ResearchPlan
    from alphalattice.control.task_control.runner import TaskControlRunner
    from tests.workspace_task_runner.task_control_support import work_item

    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
    )
    envelope, goal, plan = task_contract(salt="siblings")
    plan = ResearchPlan.create(  # two independent items, run at once
        goal_hash=goal.goal_hash,
        workflow_definition_hash=plan.workflow_definition_hash,
        verifier_catalog_hash=plan.verifier_catalog_hash,
        work_items=(
            plan.work_items[0],
            work_item("publish_result", required=("screening_report",)),
        ),
    )
    registry.admit(input_envelope=envelope, goal=goal, plan=plan, observed_at=NOW)
    claimed, collected, at_boundary = [], [], []
    both_started = Barrier(2, timeout=30)

    class Siblings(FixtureTaskAdapter):
        def concurrent_work_items(self, _task):
            return 2

        def execute_stage(self, *, task, execution, work_item):
            both_started.wait()  # the two items are in flight together
            return super().execute_stage(task=task, execution=execution, work_item=work_item)

    heartbeat = registry.heartbeat

    def collect(**kwargs):  # the runner's step records each item it collects with a heartbeat
        collected.append(kwargs)
        return heartbeat(**kwargs)

    registry.heartbeat = collect
    adapter = Siblings()
    runner = TaskControlRunner(
        registry=registry,
        adapters={adapter.task_kind: adapter},
        runtime_path=str(tmp_path / "task-runtime.sqlite"),
        clock=lambda: NOW,
        heartbeat_seconds=0.01,
        width=2,
        stage_gate=lambda _task: claimed.append(_task) and None,  # asked as each item is claimed
        work_boundary=lambda: at_boundary.append(len(claimed) - len(collected)),
    )
    try:
        done = runner.run_next()
    finally:
        runner.close()
    assert done is not None and done.lifecycle is TaskLifecycle.SUCCEEDED
    assert len(claimed) == 2 and at_boundary and at_boundary == [0] * len(at_boundary)
