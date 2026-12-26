"""A Task's numerical work in the Host's worker process (W10)."""

from __future__ import annotations

import json
import multiprocessing
import os
import pickle
import subprocess
import sys
import threading
import time
import tomllib
from collections.abc import Callable
from concurrent.futures import Future, ProcessPoolExecutor, ThreadPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from contextlib import contextmanager, suppress
from datetime import UTC, date, datetime
from importlib import metadata
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import psutil
import pyarrow as pa
import pytest

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.capabilities.domain_contracts.bounded_memo import stage_digest
from alphalattice.capabilities.domain_contracts.host_stop import HostStopping, host_stop_scope
from alphalattice.capabilities.domain_contracts.source_identity import (
    open_source_role_acquisition,
    source_role_acquisition,
)
from alphalattice.capabilities.domain_contracts.waits import wait_until
from alphalattice.control.product_host.plugins import registry as plugins
from alphalattice.control.task_control import child
from alphalattice.control.task_control.child import (
    ChildInterrupted,
    ChildRefused,
    ChildStartFailed,
    KeptWorker,
    child_calls,
    run_in_child,
)
from alphalattice.control.task_control.plugin_staging import (
    ARROW_OUTPUT,
    PluginStaging,
    StagedCommit,
    StagingRefused,
)
from alphalattice.control.workspace_runtime.artifacts import ArtifactResolver
from alphalattice.control.workspace_runtime.mutation_gate import WorkspaceMutationGate
from alphalattice.foundation.data_layer import create_data_root, reading
from alphalattice.foundation.data_layer.log import HostLog
from alphalattice.kernel.config import Config, using
from alphalattice.kernel.door import DECISIONS_DATABASE, Decisions
from alphalattice.kernel.execution import (
    CANCELLED,
    ExecutionStopped,
    cancel_execution,
    child_process,
    execution_cancellation,
    interruptible,
    stop_reason,
)
from alphalattice.kernel.execution.spawn import WORKER_NICENESS
from alphalattice.kernel.identity import blake3_digest, blake3_from_filename, canonical_hash
from alphalattice.kernel.resources import (
    NATIVE_THREAD_VARIABLES,
    ResourceAmounts,
    ResourceLease,
    use_resource_lease,
)
from alphalattice.protocols.plugin_contract import (
    ActionReceipt,
    CatalogRead,
    EffectMode,
    ReceiptStatus,
)
from tests._support.identity_fixtures import fixture_digest
from tests._support.process_end import has_ended

HERE = __spec__.name if __spec__ else __name__


class _AlphaPartExecutor:
    kind = "alpha.model-development"

    def __init__(self, plan, arrays, program, batch, *, stop_after_fold=None):
        self.plan, self.arrays, self.program, self.batch = plan, arrays, program, batch
        self.stop_after_fold = stop_after_fold

    def set_cancellation_check(self, cancelled):
        self.cancelled = cancelled

    def execute(self, *, output_workspace, **_arguments):
        from alphalattice.investment.alpha_research.experiments.development_artifacts import (
            AlphaDevelopmentArtifactStore,
        )
        from alphalattice.investment.alpha_research.experiments.development_execution import (
            AlphaDevelopmentCancelled,
        )
        from alphalattice.investment.alpha_research.experiments.execution import (
            execute_alpha_model_batch,
        )
        from alphalattice.investment.alpha_research.experiments.mandate import (
            build_current_alpha_research_model_mandate,
        )

        def stop_at_fold_boundary(**_facts):
            if self.stop_after_fold == "recover_fold":
                os._exit(73)
            if self.stop_after_fold == "cancel_fold" or self.cancelled():
                raise AlphaDevelopmentCancelled("alpha_research.cancelled_at_fold_boundary")

        store = AlphaDevelopmentArtifactStore(output_workspace / "alpha-development")
        with store.admit_development_chunks():
            result = execute_alpha_model_batch(
                program=self.program,
                batch=self.batch,
                fold_plan=self.plan,
                store=store,
                array_workspace=self.arrays,
                model_mandate=build_current_alpha_research_model_mandate(),
                operational_progress=SimpleNamespace(record_candidate_fold=stop_at_fold_boundary),
            )
        return {"pid": os.getpid(), "batch": result}


class _AlphaPartRecipe:
    def __init__(self, executor):
        self.executor = executor

    def prepare(self):
        return SimpleNamespace(executor=self.executor)


def _check_alpha_child_parts(tmp_path: Path, *, interruption: str | None) -> None:
    """Fit the installed ridge model in a separate worker, then reopen its scores in the Host."""
    from alphalattice.control.product_host.research_authoring.factor_handoff import (
        ChildAlphaExecutor,
    )
    from alphalattice.control.task_control.contracts import TaskLifecycle
    from alphalattice.control.task_control.registry import (
        DuckDbTaskControlRegistry,
        resolve_task_control_database,
    )
    from alphalattice.control.task_control.runner import TaskControlRunner
    from alphalattice.control.workspace_runtime.mutation_gate import WorkspaceMutationGate
    from alphalattice.foundation.data_layer import history
    from alphalattice.investment.alpha_research.candidates.contracts import (
        AlphaExperimentBatch,
        seal_contract,
    )
    from alphalattice.investment.alpha_research.experiments.development_artifacts import (
        AlphaDevelopmentArtifactStore,
    )
    from alphalattice.investment.alpha_research.experiments.development_execution import (
        AlphaDevelopmentCancelled,
    )
    from tests.alpha_research.fixtures import _plan_and_workspace
    from tests.integration.alpha_research.test_model_adapter_boundary import _batch, _program
    from tests.workspace_task_runner.task_control_support import FixtureTaskAdapter, task_contract

    plan, arrays = _plan_and_workspace()
    program = _program(plan.foundation, plan)
    all_candidates = _batch(program)
    batch = seal_contract(
        AlphaExperimentBatch,
        all_candidates.model_dump(exclude={"batch_hash"}) | {"specs": all_candidates.specs[:1]},
        "batch_hash",
    )
    executor = _AlphaPartExecutor(plan, arrays, program, batch)
    history.open_history("child-parts", "child parts", tmp_path)
    try:
        store = AlphaDevelopmentArtifactStore(tmp_path / "alpha-development")
        if interruption is not None:
            stopped = _AlphaPartExecutor(plan, arrays, program, batch, stop_after_fold=interruption)
            child_executor = ChildAlphaExecutor(recipe=_AlphaPartRecipe(stopped), kind=stopped.kind)

            def stopped_call():
                return child_executor.execute(
                    program=program, document={}, authority=None, output_workspace=tmp_path
                )

            if interruption == "recover_fold":
                # A second worker also ends before finishing. The Host has already recovered
                # the first fold, so its pointer must be readable before any successful reply.
                for _ in range(2):
                    with pytest.raises(
                        ChildInterrupted, match=r"task_control\.child_process_ended"
                    ):
                        stopped_call()
            else:
                with pytest.raises(AlphaDevelopmentCancelled):
                    stopped_call()
            pointers = list(
                (store.root / "current/candidate-numerical-fold-by-binding").glob("*.json")
            )
            assert len(pointers) == 1
            binding_hash = blake3_from_filename(pointers[0].stem)
            assert binding_hash is not None
            try:
                recovered = store.find_candidate_numerical_fold_result(binding_hash)
            except FileNotFoundError as error:
                pytest.fail(f"the visible fold has no catalog score: {error}", pytrace=False)
            assert recovered is not None and recovered.score_chunk is not None
            assert history.read_alpha_development_chunks((recovered.score_chunk.content_hash,))
        result = None

        class FitStage(FixtureTaskAdapter):
            def execute_stage(self, *, task, execution, work_item):
                nonlocal result
                if work_item.stage_id == "publish_result":
                    result = ChildAlphaExecutor(
                        recipe=_AlphaPartRecipe(executor), kind=executor.kind
                    ).execute(
                        program=program, document={}, authority=None, output_workspace=tmp_path
                    )
                return super().execute_stage(task=task, execution=execution, work_item=work_item)

        registry = DuckDbTaskControlRegistry(
            resolve_task_control_database(tmp_path),
            gate=WorkspaceMutationGate(),
            workspace_id="child-parts",
        )
        envelope, goal, task_plan = task_contract(salt="alpha-child")
        now = datetime.now(UTC)
        admitted = registry.admit(
            input_envelope=envelope, goal=goal, plan=task_plan, observed_at=now
        ).record
        adapter = FitStage()
        runner = TaskControlRunner(
            registry=registry,
            adapters={adapter.task_kind: adapter},
            runtime_path=str(tmp_path / "task-runtime.sqlite"),
            clock=lambda: now,
        )
        stopped = None
        try:
            runner.run_next()
        except (ChildInterrupted, ChildRefused) as error:
            stopped = str(error)
        finally:
            runner.close()
        terminal = registry.task(admitted.task_id)
        assert terminal.lifecycle is TaskLifecycle.SUCCEEDED, (terminal.lifecycle, stopped)
        assert result is not None and result["pid"] != os.getpid()
        fitted = result["batch"]
        assert fitted.fit_call_count == plan.fold_count - int(interruption is not None)
        for result_hash in fitted.candidates[0].numerical_result_hashes:
            numerical, scores = store.read_candidate_numerical_fold_result(result_hash)
            assert scores is not None and scores.num_rows > 0
            chunk = numerical.score_chunk
            assert chunk is not None
            catalog = history.read_alpha_development_chunks((chunk.content_hash,))[
                chunk.content_hash
            ]
            assert catalog.replace_schema_metadata(None).equals(scores)
            assert (
                store.find_candidate_numerical_fold_result(numerical.execution_binding_hash)
                == numerical
            )
    finally:
        history.close_history()


@pytest.fixture(autouse=True)
def _no_kept_workers():
    """No test inherits a kept worker another left, whose idle wait its own never reaches."""

    def retire() -> None:
        for worker, pool in list(child._WORKERS.items()):
            child._retire_worker(worker, pool)

    retire()
    yield
    retire()
    # A retired worker leaves no pending idle retirement holding its executor's descriptors.
    assert not child._IDLE, child._IDLE


@pytest.mark.parametrize("spread", [False, True])
@pytest.mark.parametrize("at", ["constructor", "start"])
@pytest.mark.parametrize("error_type", [OSError, MemoryError], ids=lambda error: error.__name__)
def test_child_creation_refuses_by_name_and_the_next_call_replaces_it(
    monkeypatch, spread, at, error_type
):
    """both child APIs normalize constructor/start resource refusals and can recover."""
    # Retire even a warm worker through the public boundary before injecting at its next start.
    with pytest.raises(ChildInterrupted):
        run_in_child(f"{HERE}:ended", {})

    def fail(*args, **kwargs):
        raise error_type("fixture child start refused")

    with monkeypatch.context() as patch:
        if at == "constructor":
            patch.setattr(ProcessPoolExecutor, "__init__", fail)
        else:
            patch.setattr(multiprocessing.get_context("spawn").Process, "start", fail)
        with pytest.raises(
            ChildStartFailed, match=r"^task_control\.child_start_failed$"
        ) as stopped:
            if spread:
                with child_calls(f"{HERE}:doubled", workers=1) as calls:
                    calls.make({"value": 21})
            else:
                run_in_child(f"{HERE}:doubled", {"value": 21})
        # The refusal and its cause hold tracebacks back to this frame; held here, either keeps its
        # call's pool alive until a collection, so only plain values stay.
        cause = stopped.value.__cause__
        refusal = (type(cause), cause.args, stopped.value.type_name)
        del stopped, cause
        assert refusal == (error_type, ("fixture child start refused",), error_type.__name__)
    assert run_in_child(f"{HERE}:doubled", {"value": 21})["value"] == 42


class _Declared(RuntimeError):
    failure_class = "OPERATIONAL_FAILURE"


def doubled(*, value: int, cancelled) -> dict[str, object]:  # type: ignore[no-untyped-def]
    from alphalattice.foundation.data_layer.root import data_root

    return {"value": value * 2, "pid": os.getpid(), "root": str(data_root())}


_DIGESTED: list[str] = []
_ACQUIRED: list[object] = []


def digested(*, key: str, cancelled: Callable[[], bool]) -> tuple[int, bool, bool]:
    """Digest `key` in the worker's phase; answer how many times the worker hashed it, and
    whether the call observes its sources in an acquisition no earlier call held."""
    stage_digest(("phase-probe", key), key, lambda value: _DIGESTED.append(value) or value)
    acquired = open_source_role_acquisition()
    fresh = acquired is not None and all(acquired is not held for held in _ACQUIRED)
    _ACQUIRED.append(acquired)
    return _DIGESTED.count(key), fresh, child._PHASE is not None


def thread_variables(*, cancelled) -> dict[str, str | None]:  # type: ignore[no-untyped-def]
    return {name: os.environ.get(name) for name in NATIVE_THREAD_VARIABLES}


def numerical_product(*, cancelled) -> dict[str, object]:  # type: ignore[no-untyped-def]
    import numpy as np

    from alphalattice.capabilities.domain_contracts.environment import numerical_thread_counts
    from alphalattice.kernel.resources import current_resource_lease

    grant = current_resource_lease()
    values = np.arange(64, dtype=np.float64).reshape(8, 8)
    before = numerical_thread_counts()
    product = values @ values.T
    return {
        "counts": before,
        "after": numerical_thread_counts(),
        "product": product.tolist(),
        "granted_cpu": grant.amounts.cpu if grant is not None else None,
    }


def limited_once(*, cancelled) -> None:  # type: ignore[no-untyped-def]
    from alphalattice.capabilities.domain_contracts.environment import numerical_thread_limit

    with numerical_thread_limit(1):  # loads the libraries a limit holds, as a fit's first does
        pass


def refused(*, cancelled) -> None:  # type: ignore[no-untyped-def]
    raise ValueError("fixture.refused_by_name")


def interrupted(*, cancelled) -> None:  # type: ignore[no-untyped-def]
    raise _Declared("fixture.interrupted")


def until_cancelled(*, seconds: float, cancelled) -> str:  # type: ignore[no-untyped-def]
    ends = time.monotonic() + seconds
    while time.monotonic() < ends:
        if cancelled():
            return "cancelled"
        time.sleep(0.05)
    return "ran out"


def until_interrupted(*, seconds: float, cancelled: Callable[[], bool]) -> str:
    """Block in one interruptible operation until its interrupt, as a process the call runs
    does: a stop accepted before it registered is read at its start."""
    interrupted = threading.Event()
    with interruptible(interrupted.set):
        stopped = stop_reason() is not None or interrupted.wait(seconds)
    return "interrupted" if stopped else "ran out"


def interrupted_at(*, seconds: float, holds: bool, cancelled: Callable[[], bool]) -> object:
    """With ``holds``, an operation that registers no interrupt and answers "held" at its end;
    else `until_interrupted`, answering the wall time its interrupt came, or None."""
    if holds:
        threading.Event().wait(seconds)
        return "held"
    interrupted = threading.Event()
    with interruptible(interrupted.set):
        stopped = stop_reason() is not None or interrupted.wait(seconds)
    return time.time() if stopped else None


def ended(*, cancelled) -> None:  # type: ignore[no-untyped-def]
    os._exit(7)


def sized(*, value: int, size: int, cancelled) -> dict[str, object]:  # type: ignore[no-untyped-def]
    if value < 0:
        raise ValueError("fixture.refused_by_name")
    return {
        "value": value,
        "pid": os.getpid(),
        "payload": b"x" * size,
        "priority": psutil.Process().nice(),
    }


@pytest.mark.proves(
    "task_control.a_trusted_plugin_stages_its_answer_in_a_kept_worker",
    "product_host.a_trusted_call_requires_the_verified_entry",
)
@pytest.mark.parametrize(
    ("case", "code", "name"),
    [
        pytest.param("spread", "", "", id="spread"),
        pytest.param("live-width", "", "", id="live-width"),
        pytest.param("trusted-arrow", "", "", id="trusted-arrow"),
        pytest.param("trusted-commit-cancel", "", "", id="trusted-commit-cancel"),
        pytest.param("trusted-output-schema", "", "", id="trusted-output-schema"),
        pytest.param("invoke-staging", "", "", id="invoke-staging"),
        pytest.param("callable", "dispatch_unverified", "arbitrary", id="trusted-callable"),
        pytest.param("missing", "capability_unlisted", "test.missing", id="trusted-missing"),
        pytest.param("unverified", "closure_changed", "test.registered", id="trusted-unverified"),
        pytest.param("changed", "closure_changed", "test.registered", id="trusted-changed"),
        pytest.param(
            "unlisted", "plugin_registry.capability_unlisted", "test.missing", id="invoke-unlisted"
        ),
        pytest.param(
            "missing-required",
            "task_control.plugin_input_invalid",
            "test.registered",
            id="invoke-missing-required",
        ),
        pytest.param(
            "wrong-type",
            "task_control.plugin_input_invalid",
            "test.registered",
            id="invoke-wrong-type",
        ),
        pytest.param(
            "undeclared",
            "task_control.plugin_input_invalid",
            "test.registered",
            id="invoke-undeclared",
        ),
        pytest.param(
            "ledger",
            "plugin_registry.ledger_commit_unavailable",
            "test.registered",
            id="invoke-ledger",
        ),
        pytest.param(
            "unconfirmed",
            "plugin_registry.confirmation_required",
            "user.staged",
            id="invoke-unconfirmed",
        ),
        pytest.param(
            "confirmed",
            "plugin_registry.workspace_run_unavailable",
            "user.staged",
            id="invoke-confirmed",
        ),
    ],
)
def test_calls_spread_over_kept_workers_answer_in_order_and_bring_back_large_answers(
    case, code, name, tmp_path, monkeypatch
) -> None:
    """requirement (PF #1, W10): independent calls run on up to N kept workers and answer in
    the order made; an answer of megabytes comes back whole, through the calls' folder, where a
    worker's pipe refused one under load (WinError 1450); a refusal answers in its turn."""

    if case == "trusted-arrow":
        _check_trusted_arrow(tmp_path, monkeypatch)
        return
    if case == "trusted-commit-cancel":
        _check_cancel_at_commit_gate(tmp_path, monkeypatch)
        return
    if case == "trusted-output-schema":
        _check_readonly_output_schema(tmp_path, monkeypatch)
        return
    if case == "invoke-staging":
        _check_invoke_staging(tmp_path, monkeypatch)
        return
    if code.startswith(("plugin_registry.", "task_control.")):
        _check_invoke_refusal(tmp_path, monkeypatch, case, code, name)
        return
    if case == "live-width":
        from alphalattice.kernel.resources import task_resource_lifetime

        width = 1
        grant = ResourceLease(uuid4(), ResourceAmounts(cpu=1, workers=3))
        with (
            use_resource_lease(grant),
            task_resource_lifetime(strict=True, parallel_width=lambda: width),
            child.warm_child_workers(0, modules=()),
            child_calls(f"{HERE}:sized", workers=3) as calls,
        ):
            for value in range(4):
                if value == 2:
                    width = 2
                calls.make({"value": value, "size": 8})
            answers = [calls.answer() for _ in range(4)]
        assert [answer["value"] for answer in answers] == list(range(4))
        assert answers[0]["pid"] == answers[1]["pid"]
        assert len({answer["pid"] for answer in answers}) <= 2
        if sys.platform == "win32":
            assert all(
                answer["priority"]
                in (psutil.IDLE_PRIORITY_CLASS, psutil.BELOW_NORMAL_PRIORITY_CLASS)
                for answer in answers
            )
        else:
            assert all(answer["priority"] >= WORKER_NICENESS for answer in answers)
        _check_falling_child_width(monkeypatch)
        return
    if case != "spread":
        _check_trusted_refusal(tmp_path, monkeypatch, case, code, name)
        return

    with child_calls(f"{HERE}:sized", workers=3) as calls:
        for value in range(6):
            calls.make({"value": value, "size": 12_000_000 if value == 4 else 8})
        calls.make({"value": -1, "size": 8})
        answers = [calls.answer() for _ in range(6)]
        with pytest.raises(ChildRefused, match=r"^fixture.refused_by_name$"):
            calls.answer()
    assert [answer["value"] for answer in answers] == list(range(6))
    assert len({answer["pid"] for answer in answers}) == 3
    assert answers[4]["payload"] == b"x" * 12_000_000


def _check_falling_child_width(monkeypatch) -> None:
    from alphalattice.kernel.resources import task_resource_lifetime

    width = 1
    replies = []
    waited = []
    workers = []
    slots = 0

    class Reply(Future):
        def __init__(self, value, answer):
            super().__init__()
            self.value = value
            self.answer = answer

        def result(self, timeout=None):
            if not self.done():
                waited.append(self.value)
                self.answer.write_bytes(pickle.dumps(self.value))
                self.set_result({"status": "OK"})
            return super().result(timeout)

    class Pool:
        def __init__(self, **_kwargs):
            nonlocal slots
            slots += 1
            self.slot = slots

        def submit(self, _call, _target, arguments, _flag, _threads, answer, *_context):
            active = sum(not reply.done() for reply in replies)
            assert active < width, "new work was submitted above the lowered worker limit"
            reply = Reply(arguments["value"], Path(answer))
            replies.append(reply)
            workers.append(self.slot)
            return reply

        def shutdown(self, *, wait, cancel_futures):
            pass

    monkeypatch.setattr(child.child_process, "ProcessPoolExecutor", Pool)
    grant = ResourceLease(uuid4(), ResourceAmounts(cpu=1, workers=3))
    with (
        use_resource_lease(grant),
        task_resource_lifetime(strict=True, parallel_width=lambda: width),
        child.warm_child_workers(0, modules=()),
        child_calls(f"{HERE}:sized", workers=3) as calls,
    ):
        calls.make({"value": 0})
        width = 3
        for value in (1, 2):
            calls.make({"value": value})
        assert workers == [1, 2, 3]
        assert not waited
        width = 1
        calls.make({"value": 3})
        assert waited == [0, 1, 2]
        assert [calls.answer() for _ in range(4)] == [0, 1, 2, 3]


@pytest.mark.proves("task_control.alpha_child_returns_parts_to_host")
@pytest.mark.parametrize("case", ["plain", "complete", "recover_fold", "cancel_fold"])
def test_a_call_runs_in_one_kept_worker_and_answers_its_failures_by_kind(
    tmp_path: Path, case: str, monkeypatch
) -> None:
    """The child answers by kind and carries real fitted parts through the Host's held log; its
    warm second call reads the data root its caller names, not the one it was started under."""

    if case != "plain":
        _check_alpha_child_parts(tmp_path, interruption=None if case == "complete" else case)
        return

    from alphalattice.foundation.data_layer.root import DATA_ROOT_ENV

    monkeypatch.setenv(DATA_ROOT_ENV, str(tmp_path / "first"))
    first = run_in_child(f"{HERE}:doubled", {"value": 21})
    monkeypatch.setenv(DATA_ROOT_ENV, str(tmp_path / "second"))
    second = run_in_child(f"{HERE}:doubled", {"value": 1})
    assert (first["value"], second["value"]) == (42, 2)
    assert first["pid"] == second["pid"] != os.getpid()
    # The calls of one caller phase share its digests and each observes its sources afresh; a
    # call outside a phase holds its own digests.
    key = uuid4().hex
    with source_role_acquisition():
        calls = [run_in_child(f"{HERE}:digested", {"key": key}) for _ in "ab"]
    assert calls == [(1, True, True), (1, True, True)]
    assert run_in_child(f"{HERE}:digested", {"key": key}) == (2, True, False)
    assert (first["root"], second["root"]) == (str(tmp_path / "first"), str(tmp_path / "second"))
    with pytest.raises(ChildRefused, match=r"^fixture.refused_by_name$") as refusal:
        run_in_child(f"{HERE}:refused", {})
    assert refusal.value.type_name == "ValueError"
    with pytest.raises(ChildInterrupted, match=r"^fixture.interrupted$") as failure:
        run_in_child(f"{HERE}:interrupted", {})
    assert failure.value.type_name == "_Declared"
    assert failure.value.failure_class == "OPERATIONAL_FAILURE"


@pytest.mark.proves("task_control.a_stop_reaches_a_kept_workers_operation_when_accepted")
@pytest.mark.parametrize("call", ["run", "calls", "spread"])
def test_a_tasks_stop_interrupts_its_workers_operation_when_accepted(monkeypatch, call) -> None:
    """requirement: a Task's accepted stop reaches each kept worker's running operation of the
    call set through its flag and the worker's bell, with no period on either side, while the
    parent waits on another call (its answer wait set longer than the call)."""
    if call == "run":  # run_in_child's worker 0 is up before the window; no call set uses it
        assert run_in_child(f"{HERE}:doubled", {"value": 1})["value"] == 2
    monkeypatch.setattr(child, "POLL_SECONDS", 60.0)
    execution = UUID(int=41)
    stop = threading.Timer(0.5, cancel_execution, (execution,))
    with execution_cancellation(execution):
        if call != "run":  # the call set's kept workers (from 1; run_in_child's is 0) are up
            width = 2 if call == "spread" else 1  # before the window, which times only the stop
            with child_calls(f"{HERE}:interrupted_at", workers=width) as warm:
                for _ in range(width):
                    warm.make({"seconds": 0.0, "holds": True})
                assert [warm.answer() for _ in range(width)] == ["held"] * width
        stop.start()
        began, wall = time.monotonic(), time.time()
        if call == "run":
            answer = run_in_child(f"{HERE}:until_interrupted", {"seconds": 20.0})
        elif call == "calls":
            with child_calls(f"{HERE}:until_interrupted", workers=1) as calls:
                calls.make({"seconds": 20.0})
                answer = calls.answer()
        else:
            with child_calls(f"{HERE}:interrupted_at", workers=2) as calls:
                calls.make({"seconds": 6.0, "holds": True})
                calls.make({"seconds": 20.0, "holds": False})
                assert calls.answer() == "held"
                at = calls.answer()
            answer = "interrupted" if at is not None and at - wall < 4.0 else f"at {at}"
        stop.join(5)
    assert answer == "interrupted" and time.monotonic() - began < 10


@pytest.mark.proves("task_control.a_cancel_ends_the_trusted_workers_tree")
@pytest.mark.parametrize("case", ["ordinary", "trusted"])
def test_a_cancellation_reaches_the_worker_and_a_worker_that_ends_is_replaced(
    case, request
) -> None:
    """requirement (W10): the parent relays the Task's cancellation while the call runs; a
    worker that ends without answering is an interruption, and the next call starts a new one."""

    if case == "trusted":
        _check_cancel_ends_tree(request)
        return

    asked = []

    def cancelled() -> bool:
        asked.append(True)
        return len(asked) >= 2

    answer = run_in_child(f"{HERE}:until_cancelled", {"seconds": 30.0}, cancelled=cancelled)
    assert answer == "cancelled"
    from alphalattice.control.task_control import child

    processes = tuple(child._WORKERS[0]._processes.values())
    assert len(processes) == 1
    with pytest.raises(ChildInterrupted, match="child_process_ended"):
        run_in_child(f"{HERE}:ended", {})
    assert processes[0].exitcode == 7
    assert run_in_child(f"{HERE}:doubled", {"value": 5})["value"] == 10


def _bounded_grandchild() -> None:
    threading.Event().wait(20)


def _open_capability_tree(*, cancelled) -> tuple[int, int]:
    leaf = multiprocessing.get_context("spawn").Process(target=_bounded_grandchild)
    leaf.start()
    assert leaf.pid is not None
    return os.getpid(), leaf.pid


def _check_cancel_ends_tree(request) -> None:
    """An accepted cancel is seen by the next look and ends a live worker and its descendant within
    the product's own close allowance, long before the call would end by itself."""
    worker = KeptWorker()
    first, leaf = worker.call(f"{HERE}:_open_capability_tree", {})
    assert psutil.pid_exists(first) and psutil.pid_exists(leaf)
    leaf_process = psutil.Process(leaf)
    execution = uuid4()
    checks = 0
    began = 0.0

    def accept_during_call() -> bool:
        nonlocal began, checks
        checks += 1
        if checks == 2:
            began = time.monotonic()
            cancel_execution(execution)
        return False

    try:
        with (
            execution_cancellation(execution),
            pytest.raises(ExecutionStopped, match=r"execution\.cancelled"),
        ):
            worker.call(f"{HERE}:until_cancelled", {"seconds": 20.0}, cancelled=accept_during_call)
        elapsed = time.monotonic() - began
        request.node.user_properties.append(("trusted_cancel_seconds", elapsed))
        assert 0 < elapsed < child.POLL_SECONDS + child.CALL_CLOSE_SECONDS < 20.0
        assert has_ended(first, reaped=True)
        # The OS can keep the exited leaf's PID visible until its adoptive parent reaps it.
        assert not leaf_process.is_running() or has_ended(leaf), (
            f"worker leaf {leaf} is still running"
        )
        assert not worker.is_alive()
        assert worker.call(f"{HERE}:doubled", {"value": 5})["pid"] != first
    finally:
        if psutil.pid_exists(first):
            spawn.stop_tree(first)


def _installed_fixture(tmp_path, monkeypatch, name, effect, body, required, schema=None):
    """Give the registry installed group metadata and real package bytes to verify."""
    package = tmp_path / "alphalattice"
    source = package / "control/product_host/plugins/sample.py"
    source.parent.mkdir(parents=True)
    source.write_text(body, encoding="utf-8")
    source.with_name(f"{name}.json").write_text(
        json.dumps(
            {
                "effect_mode": effect,
                "lease": {"memory_bytes": 1 << 28, "threads": 1, "timeout_ms": 10000},
                "input_schema": schema or {"type": "object"},
                "output_schema": {
                    "type": "object",
                    "required": required,
                    "properties": {"values": {"type": "array"}},
                },
                "files": [source.relative_to(package).as_posix()],
            }
        ),
        encoding="utf-8",
    )
    info = tmp_path / "alphalattice-0.dist-info"
    info.mkdir()
    (info / "entry_points.txt").write_text(
        "[alphalattice.capabilities]\n"
        f"{name} = alphalattice.control.product_host.plugins.sample:run\n",
        encoding="utf-8",
    )
    distribution = metadata.PathDistribution(info)
    monkeypatch.setattr(plugins, "product_entry_points", lambda: distribution.entry_points)
    return plugins.PluginRegistry(tmp_path), source


def _check_trusted_refusal(tmp_path, monkeypatch, case, code, name) -> None:
    """Every inadmissible trusted invocation names the entry before starting a worker."""
    registry, source = _installed_fixture(
        tmp_path, monkeypatch, "test.registered", "READ_ONLY", "def run(params): return {}\n", ()
    )
    spec = registry.trusted_spec("test.registered")

    def arbitrary():
        pytest.fail("an arbitrary callable reached execution")

    def no_worker(*_args, **_kwargs):
        pytest.fail("an inadmissible request started a worker")

    monkeypatch.setattr(KeptWorker, "calling", no_worker)
    if case == "missing":
        spec = spec.model_copy(update={"capability_id": name})
    elif case == "unverified":
        spec = spec.model_copy(update={"code_role_hash": "blake3:" + "1" * 64})
    elif case == "changed":
        source.write_text("def run(params): return {'changed': True}\n", encoding="utf-8")
    request = (
        arbitrary
        if case == "callable"
        else spec.invoke({}, CatalogRead(snapshot_id="lake:1", input_versions={}))
    )
    with pytest.raises(plugins.PluginRefused, match=rf"plugin_registry\.{code}: {name}"):
        registry.run_trusted(request)


def _check_invoke_staging(tmp_path, monkeypatch) -> None:
    """A staging write invoked on request commits through the Host's staging owner under its
    gate, and its receipt is the one the committed provenance records."""
    registry = _staging_registry(tmp_path, monkeypatch)
    snapshot = CatalogRead(snapshot_id="lake:1", input_versions={})
    held = []

    class Gate(WorkspaceMutationGate):
        @contextmanager
        def hold(self):
            held.append(True)
            with super().hold():
                yield

    resolver = ArtifactResolver(tmp_path / "artifacts")
    staging = PluginStaging(tmp_path, tmp_path, resolver, Gate(), lambda _tables, _at: snapshot)
    receipt = registry.invoke(
        "test.stage",
        {},
        catalog=lambda _tables: snapshot,
        as_of=date(2026, 11, 28),
        attended=False,
        staging=lambda: staging,
    )
    keyed = registry.trusted_spec("test.stage").invoke({}, snapshot)
    assert (receipt.idempotency_key, receipt.status, held) == (
        keyed.idempotency_key,
        ReceiptStatus.OK,
        [True],
    )
    assert receipt.output["values"] == (2, 3) and receipt.output["pid"] != os.getpid()
    (folder,) = (tmp_path / "artifacts").rglob("provenance.json")
    recorded = json.loads(folder.read_text(encoding="utf-8"))["receipt"]
    assert recorded == receipt.model_dump(mode="json")
    # The same key once its run completed: the run's code runs again, but the committed folder
    # stays the first run's, so the answer is that folder's receipt, the first one.
    again = registry.invoke(
        "test.stage",
        {},
        catalog=lambda _tables: snapshot,
        as_of=date(2026, 11, 28),
        attended=False,
        staging=lambda: staging,
    )
    assert (again, held) == (receipt, [True, True])
    assert [p.name for p in (tmp_path / "artifacts").rglob("provenance.json")] == [
        "provenance.json"
    ]


def _check_invoke_refusal(tmp_path, monkeypatch, case, code, name) -> None:
    """A request the Host cannot run is refused by name before any worker starts: a capability
    not listed, parameters the schema refuses, a ledger write, a workspace plugin."""
    schema = {
        "type": "object",
        "required": ["window"],
        "properties": {"window": {"type": "integer"}},
    }
    registry, _ = _installed_fixture(
        tmp_path,
        monkeypatch,
        "test.registered",
        "LEDGER_COMMIT" if case == "ledger" else "READ_ONLY",
        "def run(params): return {}\n",
        (),
        schema,
    )
    if name == "user.staged":
        folder = tmp_path / "plugins" / name
        folder.mkdir(parents=True)
        source, manifest = (
            b"def run(context, invocation): pass\n",
            json.dumps(
                {
                    "entry": "staged:run",
                    "files": ["staged.py"],
                    "effect_mode": "STAGING_WRITE",
                    "lease": {"memory_bytes": 1024, "threads": 1, "timeout_ms": 1000},
                    "input_schema": schema,
                    "output_schema": {"type": "object"},
                }
            ).encode(),
        )
        (folder / "staged.py").write_bytes(source)
        (folder / "plugin.json").write_bytes(manifest)
        digest = canonical_hash(
            {
                "form": "plugin-closure-v1",
                "name": name,
                "entry": "staged:run",
                "manifest": blake3_digest(manifest),
                "sources": {"staged.py": blake3_digest(source)},
            }
        )
        (tmp_path / "plugins.toml").write_text(f'[enabled]\n"{name}" = "{digest}"\n', "utf-8")
        registry = plugins.PluginRegistry(tmp_path)
    if case == "confirmed":
        with pytest.raises(plugins.PluginRefused) as asked:
            registry.admit_workspace(name, attended=True)
        question = asked.value.decision
        Decisions(tmp_path / DECISIONS_DATABASE, lambda: question.id).answer(
            question, "approve", by_person=True
        )

    def no_worker(*_args, **_kwargs):
        pytest.fail("an inadmissible request started a worker")

    monkeypatch.setattr(KeptWorker, "calling", no_worker)
    params = {
        "missing-required": {},
        "wrong-type": {"window": "twenty"},
        "undeclared": {"window": 20, "universe": ["A"]},
    }.get(case, {"window": 20})
    with pytest.raises((plugins.PluginRefused, StagingRefused)) as refused:
        registry.invoke(
            name,
            params,
            catalog=lambda tables: CatalogRead(snapshot_id="lake:1", input_versions={}),
            as_of=date(2026, 11, 28),
            attended=False,
            staging=no_worker,
        )
    assert refused.value.code == code
    if case == "unconfirmed":
        assert refused.value.decision is None and not (tmp_path / DECISIONS_DATABASE).exists()


def _check_trusted_arrow(tmp_path, monkeypatch) -> None:
    """A verified installed entry crosses the process boundary and commits its mapped answer."""
    group = "alphalattice.capabilities"
    manifest = Path(__file__).resolve().parents[3] / "pyproject.toml"
    installed = tomllib.loads(manifest.read_text("utf-8"))["project"]["entry-points"][group]
    entry, target = next(iter(installed.items()))
    entries = metadata.EntryPoints([metadata.EntryPoint(entry, target, group)])
    monkeypatch.setattr(plugins, "product_entry_points", lambda: entries)
    snapshot = CatalogRead(snapshot_id="lake:1", input_versions={})
    shipped = plugins.PluginRegistry(tmp_path)
    spec = shipped.trusted_spec(entry)
    assert spec.effect_mode is EffectMode.READ_ONLY
    monkeypatch.setitem(sys.modules, target.partition(":")[0], None)  # never execute in this Host
    with pytest.raises(StagingRefused, match=r"plugin_input_invalid.*factor.session_dollar_volume"):
        shipped.run_trusted(spec.invoke({"close_raw": 2.0, "volume_raw": 4.0}, snapshot))
    assert shipped.state(entry) is plugins.PluginState.VERIFIED
    assert shipped.run_trusted(
        spec.invoke({"close_raw": [2.0, 3.0], "volume_raw": [4.0, 5.0]}, snapshot)
    ) == {"values": [8.0, 15.0]}
    assert shipped.state(entry) is plugins.PluginState.ACTIVE

    registry = _staging_registry(tmp_path, monkeypatch)
    stage_spec = registry.trusted_spec("test.stage")
    staged = stage_spec.invoke({}, snapshot, is_speculative=True)
    resolver = ArtifactResolver(tmp_path / "artifacts")
    staging = PluginStaging(
        tmp_path, tmp_path, resolver, WorkspaceMutationGate(), lambda _tables, _at: snapshot
    )

    def write_json(context):
        (context.staging_dir / "output.json").write_text("{}", encoding="utf-8")
        return ActionReceipt(
            invocation_id=context.invocation_id,
            idempotency_key=staged.idempotency_key,
            status=ReceiptStatus.OK,
            wall_ms=0,
            peak_bytes=0,
        )

    with pytest.raises(StagingRefused, match=r"task_control\.plugin_staged_entry_invalid"):
        staging.request(stage_spec, staged, write_json).result()

    native_map = pa.memory_map
    mapped = []

    def map_output(path, mode):
        mapped.append((Path(path).name, mode))
        return native_map(path, mode)

    monkeypatch.setattr(pa, "memory_map", map_output)
    result = registry.run_trusted(staged, staging=staging)
    assert isinstance(result, StagedCommit) and isinstance(result.output, dict)
    assert result.output == {"pid": result.output["pid"], "values": [2, 3], "speculative": True}
    assert result.output["pid"] != os.getpid()
    assert mapped == [(ARROW_OUTPUT, "r")]
    assert sorted(p.name for p in resolver.resolve_plugin_result(result.artifact).iterdir()) == [
        "output.json",
        "provenance.json",
    ]
    worker = psutil.Process(result.output["pid"])
    worker.kill()
    wait_until(lambda _: not worker.is_running(), timeout=3, what="the exited idle worker")
    assert registry.state("test.stage") is plugins.PluginState.EVICTED
    again = registry.trusted_spec("test.stage").invoke({"second": True}, snapshot)
    replacement = registry.run_trusted(again, staging=staging)
    assert replacement.output["pid"] != result.output["pid"]


def _staging_registry(tmp_path, monkeypatch):
    registry, _ = _installed_fixture(
        tmp_path,
        monkeypatch,
        "test.stage",
        "STAGING_WRITE",
        "import os\n"
        "from alphalattice.protocols.plugin_contract import ActionReceipt, ReceiptStatus\n"
        "def run(context, invocation):\n"
        "    return ActionReceipt(invocation_id=context.invocation_id, "
        "idempotency_key=invocation.idempotency_key, status=ReceiptStatus.OK, "
        "output={'pid': os.getpid(), 'values': [2, 3], "
        "'speculative': context.is_speculative}, wall_ms=0, peak_bytes=0)\n",
        ("pid", "values", "speculative"),
    )
    return registry


def _check_readonly_output_schema(tmp_path, monkeypatch) -> None:
    registry, _ = _installed_fixture(
        tmp_path,
        monkeypatch,
        "test.read",
        "READ_ONLY",
        "def run(params): return {'values': 3}\n",
        ("values",),
    )
    snapshot = CatalogRead(snapshot_id="lake:1", input_versions={})
    invocation = registry.trusted_spec("test.read").invoke({}, snapshot)
    with pytest.raises(StagingRefused, match=r"plugin_output_invalid.*test.read"):
        registry.run_trusted(invocation)


def _check_cancel_at_commit_gate(tmp_path, monkeypatch) -> None:
    """A Task's durable cancel prevents publication even before its live signal arrives."""
    from alphalattice.control.task_control import registry as task_control
    from alphalattice.control.task_control.contracts import TaskLifecycle
    from alphalattice.control.task_control.runner import TaskControlRunner
    from tests.workspace_task_runner.task_control_support import FixtureTaskAdapter, task_contract

    gate_wait = threading.Event()
    owner = threading.current_thread()

    class HeldGate(WorkspaceMutationGate):
        @contextmanager
        def hold(self):
            if threading.current_thread() is not owner:
                gate_wait.set()
            with super().hold():
                yield

    registry = _staging_registry(tmp_path, monkeypatch)
    snapshot = CatalogRead(snapshot_id="lake:1", input_versions={})
    invocation = registry.trusted_spec("test.stage").invoke({}, snapshot)
    gate = HeldGate()
    staging = PluginStaging(
        tmp_path,
        tmp_path,
        ArtifactResolver(tmp_path / "artifacts"),
        gate,
        lambda _tables, _at: snapshot,
    )

    class Stage(FixtureTaskAdapter):
        def execute_stage(self, *, task, execution, work_item):
            registry.run_trusted(invocation, staging=staging)
            return super().execute_stage(task=task, execution=execution, work_item=work_item)

    authority = task_control.DuckDbTaskControlRegistry(
        task_control.resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
    )
    envelope, goal, plan = task_contract(salt="trusted-commit-cancel")
    now = datetime.now(UTC)
    admitted = authority.admit(
        input_envelope=envelope, goal=goal, plan=plan, observed_at=now
    ).record
    stage = Stage()
    runner = TaskControlRunner(
        registry=authority,
        adapters={stage.task_kind: stage},
        runtime_path=str(tmp_path / "task-runtime.sqlite"),
        clock=lambda: now,
    )
    # The publisher must honor the committed command even if the dispatch signal is delayed.
    dispatched: list[UUID | None] = []
    monkeypatch.setattr(
        task_control, "execution_port", lambda: SimpleNamespace(cancel=dispatched.append)
    )
    with ThreadPoolExecutor(max_workers=1) as executor:
        with gate.hold():
            pending = executor.submit(runner.run_next)
            reached = gate_wait.wait(timeout=child.WEDGED_SECONDS)  # its start's own allowance
            assert reached, "the worker never reached the commit gate"
            (answer,) = (tmp_path / "staging/plugin-runs").glob("*/output.json")
            process = psutil.Process(json.loads(answer.read_text("utf-8"))["pid"])
            current = authority.task(admitted.task_id)
            requested, _command = authority.request_cancel(
                task_id=current.task_id, expected_task_hash=current.record_hash, observed_at=now
            )
            assert requested.lifecycle is TaskLifecycle.CANCEL_REQUESTED
            assert dispatched == [current.latest_execution_id]
        completed = pending.result(timeout=5)
    assert not list((tmp_path / "artifacts/plugin-result").glob("*")), (
        "cancelled artifact published"
    )
    assert completed.lifecycle is TaskLifecycle.CANCELLED
    assert not process.is_running() or has_ended(process.pid, reaped=True)
    assert not list((tmp_path / "staging/plugin-runs").iterdir())
    assert registry.state("test.stage") is plugins.PluginState.EVICTED


def test_stage_plans_keep_both_consumers_canonical_work_items() -> None:
    """The shared stage constructor preserves both consumers' complete plans and work items."""
    from alphalattice.capabilities.domain_contracts.identity import canonical_hash
    from alphalattice.control.product_host.composition import (
        research_experiments,
        strategy_calibration,
    )
    from alphalattice.control.task_control.contracts import ResearchPlan, WorkItemDefinition

    goal_hash = fixture_digest("stage plan goal")
    for owner, namespace in (
        (research_experiments, "research_experiment"),
        (strategy_calibration, "portfolio_calibration"),
    ):
        stages = owner.STAGES
        expected = ResearchPlan.create(
            goal_hash=goal_hash,
            workflow_definition_hash=canonical_hash(stages),
            verifier_catalog_hash=canonical_hash(stages),
            work_items=tuple(
                WorkItemDefinition.create(
                    stage_id=stage, dependency_ids=stages[:i], verifier_id=f"{namespace}.{stage}"
                )
                for i, stage in enumerate(stages)
            ),
        )
        assert (
            ResearchPlan.from_stages(
                goal_hash=goal_hash, stages=stages, verifier_namespace=namespace
            )
            == expected
        )


def test_a_cached_read_sees_a_write_another_registry_made(tmp_path: Path) -> None:
    """regression (W10): Task reads are answered again while the database files show no write;
    a write through another registry on the same file is seen by the next read."""

    from alphalattice.control.task_control.registry import (
        TASK_CONTROL_DATABASE_FILENAME,
        DuckDbTaskControlRegistry,
    )
    from alphalattice.control.workspace_runtime.mutation_gate import WorkspaceMutationGate
    from tests.workspace_task_runner.task_control_support import task_contract

    now = datetime(2026, 9, 29, tzinfo=UTC)
    database = tmp_path / "runtime" / TASK_CONTROL_DATABASE_FILENAME
    first = DuckDbTaskControlRegistry(database, gate=WorkspaceMutationGate())
    envelope, goal, plan = task_contract()
    admitted = first.admit(input_envelope=envelope, goal=goal, plan=plan, observed_at=now).record
    assert first.tasks() == (admitted,)
    assert first.task(admitted.task_id) is first.task(admitted.task_id)  # answered again
    second = DuckDbTaskControlRegistry(database, gate=WorkspaceMutationGate())
    second.request_cancel(
        task_id=admitted.task_id, expected_task_hash=admitted.record_hash, observed_at=now
    )
    assert first.task(admitted.task_id).lifecycle != admitted.lifecycle
    record, items = first.task_with_work_items(admitted.task_id)
    assert record == first.task(admitted.task_id) and len(items) == len(plan.work_items)


def test_a_fit_log_records_the_numerical_thread_counts(tmp_path: Path) -> None:
    """requirement (V68, LAWS PA3): the BLAS thread count can move an Alpha metric's last bits,
    so the fit log keeps the numerical libraries' counts beside the run; a record written before
    it was kept still reads, with none."""

    import numpy  # noqa: F401 -- the Host's numerical libraries are loaded when it fits

    from alphalattice.capabilities.domain_contracts.environment import (
        numerical_thread_counts,
        numerical_thread_limit,
    )
    from alphalattice.evidence.alternative_evidence.runtime.execution import ModelFitExecution

    # Exercise a fresh process: no prior cached pool view may hide the Windows race.
    probe = """import importlib
import numpy
import threadpoolctl
from alphalattice.kernel.resources import numerical as environment
from alphalattice.kernel.resources import numerical_thread_limit
# Fit loads its numerical libraries before reading their thread pools.
with numerical_thread_limit(1):
    pass
original = threadpoolctl.ThreadpoolController
for kind, expected in (("transient", 2), ("persistent", 16), ("other", 1)):
    importlib.reload(environment)
    environment._loaded_module_handles = lambda: (101,)
    attempts = []
    def discover():
        attempts.append(1)
        if kind == "other": raise OSError("other failure")
        if kind == "persistent" or len(attempts) == 1:
            raise OSError("GetModuleFileNameEx failed")
        return original()
    threadpoolctl.ThreadpoolController = discover
    try:
        pools = environment.numerical_thread_pools()
        assert kind == "transient" and pools
    except OSError as error:
        assert kind != "transient", error
    assert len(attempts) == expected, (kind, attempts)
threadpoolctl.ThreadpoolController = original

# A changing module set must be rebuilt for this call, never applied or recorded.
importlib.reload(environment)
environment._load_limited_libraries = lambda *, preload_models: None
built, limited = [], []
class Controller:
    def __init__(self):
        self.number = len(built) + 1
        built.append(self)
    def info(self):
        return [{"user_api": "blas", "internal_api": "fixture", "filepath": "fixture-blas",
                 "num_threads": self.number}]
    def select(self, filepath): return self  # the scope holds each pool through its own limiter
    def limit(self, limits):
        limited.append((self.number, limits))
        return self
    def restore_original_limits(self): pass
threadpoolctl.ThreadpoolController = Controller
snapshots = iter([(101,)] + [(101, 202)] * 5)  # the close reads it once
environment._loaded_module_handles = lambda: next(snapshots)
with numerical_thread_limit(1):
    assert environment.numerical_thread_counts() == (("fixture", 2),)
assert limited == [(2, 1)] and len(built) == 2

# Sustained churn refuses both callers before applying or recording a partial view.
for caller in ("limit", "counts"):
    importlib.reload(environment)
    environment._load_limited_libraries = lambda *, preload_models: None
    built.clear(); limited.clear()
    snapshots = iter([(101,), (101, 202)] * 16)
    environment._loaded_module_handles = lambda: next(snapshots)
    try:
        if caller == "counts": environment.numerical_thread_counts()
        else:
            with numerical_thread_limit(1):
                raise AssertionError("unproved controller was applied")
    except RuntimeError as error:
        assert "module" in str(error).lower()
    else: raise AssertionError("unstable view was accepted")
    assert len(built) == 16 and not limited and not environment._LIMITS
if environment.os.name == "nt":
    importlib.reload(environment)
    built.clear()
    environment._loaded_module_handles = lambda: None
    try: environment.numerical_thread_counts()
    except RuntimeError as error: assert "unavailable" in str(error)
    else: raise AssertionError("unavailable snapshot was accepted")
    assert not built
threadpoolctl.ThreadpoolController = original
"""
    result = spawn.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert result.returncode == 0, result.stdout + result.stderr

    with numerical_thread_limit(4):
        counts = numerical_thread_counts()
    assert counts and all(isinstance(api, str) and threads >= 1 for api, threads in counts)
    record = {
        "program_hash": fixture_digest("fit execution program"),
        "cpu_budget": "auto",
        "cores": 4,
        "lightgbm_threads": 4,
        "reason": "fixture",
        "machine": {
            "processors": 8,
            "busy_processors": 1.0,
            "total_memory_bytes": 1,
            "available_memory_bytes": 1,
            "preparations_running": 0,
        },
        "planned_at": "2026-09-29T00:00:00+00:00",
    }
    assert ModelFitExecution.model_validate(record).numerical_threads == ()
    kept = ModelFitExecution.model_validate({**record, "numerical_threads": counts})
    assert kept.numerical_threads == counts


_PUBLISHED = """
import sys
from contextlib import suppress
from pathlib import Path
from alphalattice.control.product_host import serving as web_launcher
from alphalattice.control.product_host.composition import entry
def published(_workspace):
    print(*(m for m in ("numpy", "pyarrow", "duckdb") if m in sys.modules), flush=True)
    raise SystemExit
web_launcher.prepare_native_threads = published
with suppress(SystemExit):
    entry.serve(["--workspace", sys.argv[1]])
with suppress(SystemExit):
    entry.sandbox(Path(sys.argv[1]), "m", study=None, keep=False)
"""


@pytest.mark.proves("task_control.native_threads_are_held_and_polite")
def test_the_host_publishes_its_ceiling_first_and_its_workers_stay_polite(monkeypatch, tmp_path):
    """The Host and the sandbox publish their ceiling before numpy loads; a worker takes the
    grant up to it and runs below normal; a spread worker loads its libraries on one thread."""
    published = spawn.run(
        [sys.executable, "-c", _PUBLISHED, str(tmp_path)],
        capture_output=True,
        encoding="utf-8",
        stdin=subprocess.DEVNULL,
        timeout=120,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert published.stdout.splitlines() == ["", ""], published.stdout + published.stderr
    grant = ResourceLease("task", ResourceAmounts(cpu=6, workers=1))
    for ceiling, threads, width in ((None, None, 6), (4, None, 4), (4, 1, 1)):
        monkeypatch.setattr(child, "native_thread_ceiling", lambda held=ceiling: held)
        with using(Config({})), use_resource_lease(grant):  # no operator share narrows it
            assert child._native_width(threads) == width
    from alphalattice.control.product_host import serving as web_launcher
    from alphalattice.evidence.alternative_evidence.runtime.execution import CpuBudgetStore
    from alphalattice.kernel.resources import cpu_budget

    sixteen, published = tuple(range(16)), []
    monkeypatch.setattr(cpu_budget, "current_allowed_logical_processors", lambda: sixteen)
    monkeypatch.setattr(web_launcher, "bound_native_threads", published.append)
    store = CpuBudgetStore(tmp_path / "runtime")
    assert cpu_budget.workspace_cpu_ceiling(store.read().cpu_budget) == 16
    for budget, allowed in (("auto", 16), (32, 16), (8, 8), (2, 2)):
        store.write(budget, chosen_by="HUMAN", chosen_at=datetime.now(UTC))
        assert cpu_budget.workspace_cpu_ceiling(store.read().cpu_budget) == allowed
        web_launcher.prepare_native_threads(tmp_path)
    assert published == [4, 4, 4, 2]
    for name in NATIVE_THREAD_VARIABLES:
        monkeypatch.setenv(name, "2")
    parent = {name: os.environ.get(name) for name in NATIVE_THREAD_VARIABLES}
    assert run_in_child(f"{HERE}:thread_variables", {}) == parent
    grant = ResourceLease("feature-spread", ResourceAmounts(cpu=2, workers=2))
    with use_resource_lease(grant), child.warm_child_workers(2, modules=("numpy",)) as warm:
        warm()
        with child_calls(f"{HERE}:thread_variables", workers=2) as calls:
            for _ in range(2):
                calls.make({})
            assert all(set(calls.answer().values()) == {"1"} for _ in range(2))
    priority = run_in_child(f"{HERE}:sized", {"value": 0, "size": 0})["priority"]  # a serial one
    lowered = {getattr(psutil, f"{name}_PRIORITY_CLASS", None) for name in ("IDLE", "BELOW_NORMAL")}
    assert priority in lowered if sys.platform == "win32" else priority >= 5


def test_spread_numerical_calls_hold_one_thread_and_leave_normal_calls_unchanged() -> None:
    """Spread numerical calls hold one thread and leave normal calls unchanged."""
    import numpy as np

    values = np.arange(64, dtype=np.float64).reshape(8, 8)
    expected = (values @ values.T).tolist()
    run_in_child(f"{HERE}:limited_once", {})  # the kept worker's first limited call came first
    ordinary = run_in_child(f"{HERE}:numerical_product", {})
    with child_calls(f"{HERE}:numerical_product", workers=2) as calls:
        for _ in range(2):
            calls.make({})
        spread = [calls.answer() for _ in range(2)]
    for answer in spread:
        assert answer["product"] == expected
        assert answer["counts"] and all(threads == 1 for _api, threads in answer["counts"])
        assert answer["after"] == answer["counts"]
    from alphalattice.kernel.resources import ResourceAmounts, ResourceLeases, use_resource_lease

    amounts = ResourceAmounts(cpu=1, workers=1)
    with use_resource_lease(ResourceLeases(amounts).grant("child-test", amounts)):
        scoped = run_in_child(f"{HERE}:numerical_product", {})
    assert scoped["granted_cpu"] == 1, "the kept child carries the Task's CPU grant"
    assert scoped["counts"] and all(threads == 1 for _api, threads in scoped["counts"])
    assert scoped["counts"] == scoped["after"] and scoped["product"] == expected
    again = run_in_child(f"{HERE}:numerical_product", {})
    assert again["granted_cpu"] is None
    assert ordinary["counts"] and ordinary["counts"] == ordinary["after"]
    assert again["counts"] == again["after"] == ordinary["counts"]
    assert ordinary["product"] == again["product"] == expected


def observe_cancellation(*, started: str, stopped: str, cancelled):
    Path(started).write_text("running", encoding="utf-8")
    deadline = time.monotonic() + 10
    while not cancelled() and time.monotonic() < deadline:
        time.sleep(0.02)
    Path(stopped).write_text("cancelled" if cancelled() else "expired", encoding="utf-8")


def test_a_later_start_refusal_cancels_an_already_running_child(monkeypatch, tmp_path):
    """a second worker start refusal drains a real first call through its cancel flag."""
    start = multiprocessing.get_context("spawn").Process.start
    processes = []

    def fail_second(process):
        if processes:
            raise OSError(1455, "fixture second worker start refused")
        start(process)
        processes.append(process)

    running = tmp_path / "running"
    stopped = tmp_path / "stopped"
    with monkeypatch.context() as patch:
        patch.setattr(multiprocessing.get_context("spawn").Process, "start", fail_second)
        # The worker reports its own PID: on Linux the started process is its pool guardian.
        with child_calls(f"{HERE}:doubled", workers=2) as preparation:
            preparation.make({"value": 0})
            worker = preparation.answer()["pid"]
        with (
            pytest.raises(ChildStartFailed, match=r"^task_control\.child_start_failed$"),
            child_calls(f"{HERE}:observe_cancellation", workers=2) as calls,
        ):
            calls.make({"started": str(running), "stopped": str(stopped)})
            deadline = time.monotonic() + 10
            while not running.exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            assert running.exists()
            refused_at = time.monotonic()
            calls.make({"started": str(running), "stopped": str(stopped)})
    assert time.monotonic() - refused_at < 3
    assert stopped.read_text(encoding="utf-8") == "cancelled"
    # The first worker is intentionally kept idle; its next answer proves no owned call remains.
    with child_calls(f"{HERE}:doubled", workers=2) as follow_up:
        follow_up.make({"value": 21})
        assert follow_up.answer()["pid"] == worker
    with child_calls(f"{HERE}:doubled", workers=2) as calls:
        calls.make({"value": 21})
        calls.make({"value": 22})
        assert [calls.answer()["value"] for _ in range(2)] == [42, 44]


class _Counted:
    """A payload that counts, in the parent, each time it is pickled for a worker."""

    pickled = 0

    def __init__(self, data: bytes) -> None:
        self.data = data

    def __reduce__(self) -> tuple[type[_Counted], tuple[bytes]]:
        type(self).pickled += 1
        return (_Counted, (self.data,))


def shared_length(value: int, payload: _Counted, cancelled) -> dict[str, int]:
    return {"value": value, "length": len(payload.data)}


def _check_spare_workers(monkeypatch, case: str) -> None:
    """A finished Task's idle workers are the Host's spares: the next Task adopts one started as
    its own, a stop accepted meanwhile keeps it with the Task, and one unfit, idle, past the cap
    or at the Host's stop retires, a start publishing none until each shutdown succeeds. A stop
    accepted before a spare's transfer leaves it with the Host. Under a short memory meter the
    Task joins them."""
    pools, order, bounds, exits = [], [], [], threading.Event()
    exits.set()  # a spare's process exits at once, unless a case holds it

    class Pool:
        def __init__(self, **_):
            self._processes = {1: self}
            self.alive, self.joined = True, False
            pools.append(self)

        def is_alive(self):
            return self.alive

        def submit(self, call, *args):
            future = Future()
            future.set_result(None)
            return future

        def shutdown(self, *, wait, cancel_futures):
            if not wait:  # the join by a deadline asks first, then waits on the manager
                return
            exits.wait(10)
            self.joined = True
            order.append("joined")
            self._processes.clear()

    monkeypatch.setattr(child.child_process, "ProcessPoolExecutor", Pool)

    def stop_pool(pool, *, deadline=None):
        order.append("signalled")
        bounds.append(deadline)

    monkeypatch.setattr(child.spawn, "stop_pool", stop_pool)
    idle = 0.0 if case in {"idle", "retiring"} else 180
    monkeypatch.setattr(child, "KEPT_WORKER_IDLE_SECONDS", idle)
    meter = child._MEMORY_METER.get("short")
    child.install_memory_check(lambda: False)  # never the machine's own meter another test bound

    def task(number, during=None):
        execution = UUID(int=number)
        lease = ResourceLease(execution, ResourceAmounts(cpu=4, workers=2))
        with (
            use_resource_lease(lease),
            execution_cancellation(execution),
            child.warm_child_workers(2, modules=("fixture",)) as start,
        ):
            (during or start)()
            held = list(child._TASK_WORKERS[lease].pools.values())
            child.spare_task_workers()
        return held

    def stop_while_metered():  # the stop is accepted after the entry check, before a transfer
        cancel_execution(UUID(int=2))
        return False

    def cancelled():
        child.install_memory_check(stop_while_metered)
        with pytest.raises(ExecutionStopped):
            child._worker(1, threads=1, warm=(("fixture",), None, None))
        child._worker(0, threads=1)  # stopped: it starts none and retires no spare

    def start_beside():  # a start beside spares whose idle expiry is retiring them
        child._worker(1, threads=1)
        order.append("started")

    def unwarmed():  # a start without the spares' warm imports adopts none; every spare retires
        child._worker(1, threads=1)
        assert all(pool.joined for pool in first)

    def narrower():  # a Task of one worker hands back one: the spares keep the newest
        child._worker(1, threads=1, warm=(("fixture",), None, None))

    try:
        if case == "retiring":
            exits.clear()  # each retirement stays in flight
        if case == "short":
            child.install_memory_check(lambda: True)
        first = task(1)
        if case == "short":  # none is handed back; the Task joins each
            assert not child._SPARES and len(first) == 2 and all(pool.joined for pool in first)
            return
        if case == "retiring":
            retiring = lambda _: len(child._RETIRING) == 2
            wait_until(retiring, timeout=10, what="the spares' idle expiry")
            starter = threading.Thread(target=start_beside, daemon=True)
            starter.start()
            starter.join(1.0)
            assert starter.is_alive()  # it waits for the retiring shutdowns
            assert child._WORKERS.get(1) is None  # and publishes nothing a caller could take
            exits.set()
            starter.join(10)
            assert [step for step in order if step != "signalled"] == [
                "joined",
                "joined",
                "started",
            ]
            assert order.count("signalled") == 2 and not child._RETIRING
            return
        if case == "idle":  # each spare's wait ends at once
            joined = lambda _: all(pool.joined for pool in first)
            wait_until(joined, timeout=10, what="the spares' idle wait")
            assert not child._SPARES
            return
        assert list(child._SPARES) == first and not any(pool.joined for pool in first)
        if case == "adopted":
            child._BELLS[first[0]].set()  # an earlier Task's cancel rang it
            assert task(2) == first and len(pools) == 2
            assert not child._BELLS[first[0]].is_set()
        elif case in {"unhealthy", "phase-changed"}:
            if case == "unhealthy":
                first[0].alive = False
            else:
                child._PHASES[first[0]] = "an earlier caller's phase"
            assert task(2) == [first[1], pools[2]] and first[0].joined
        elif case == "cancelled-adoption":
            with pytest.raises(ExecutionStopped):
                task(2, cancelled)
            assert list(child._SPARES) == first and len(pools) == 2
            assert not any(pool.joined for pool in first)
        elif case == "started":
            assert task(2, unwarmed) == [pools[2]]
        elif case == "cap":
            assert task(2, narrower) == [first[0]]
            assert list(child._SPARES) == [first[0]] and first[1].joined
        else:  # the Host stops with its spares alive: each signalled, then joined by its deadline
            exits.clear()  # a spare's process outlives the stop's deadline
            for pool in first:
                pool._executor_manager_thread = threading.Thread(target=exits.wait, daemon=True)
                pool._executor_manager_thread.start()
            began = time.monotonic()
            with pytest.raises(child_process.TreeNotStopped):
                child.retire_idle_workers(began + 0.2)
            assert time.monotonic() - began < 5 and order == ["signalled"]
            assert bounds == [began + 0.2]  # the tree's stop ends by the stop's deadline too
            exits.set()
            child.retire_idle_workers()
            assert not child._SPARES and not child._RETIRING and all(p.joined for p in first)
            # The Host's own positional worker past the deadline stays owned until its join
            # succeeds, so a retry joins it.
            exits.clear()
            positional = child._worker(5, threads=1)
            positional._executor_manager_thread = threading.Thread(target=exits.wait, daemon=True)
            positional._executor_manager_thread.start()
            with pytest.raises(child_process.TreeNotStopped):
                child.retire_idle_workers(time.monotonic() + 0.2)
            assert child._WORKERS[5] is positional and not positional.joined
            exits.set()
            child.retire_idle_workers()
            assert 5 not in child._WORKERS and positional.joined
    finally:
        exits.set()
        child.install_memory_check(meter or (lambda: False))
        child.retire_idle_workers()
        pools.clear()


def _check_late_spare(monkeypatch, caplog, case: str) -> None:
    """A spare still running when its idle stop's allowance ends is logged once and taken over by
    the next start, one thread stopping it at a time. The start waits until it has exited, refuses
    by name past its bound and tries again, and ends at once with its Task's or its Host's stop.
    A finishing Task is never failed by it, and a kept worker of its own ends before its next call.
    A further spare handed back meanwhile joins the start's wait and never renews its bound.
    """
    exits, stops, over, active, together = threading.Event(), [], [], [], []

    class Pool:
        pid, exitcode = 4321, None

        def __init__(self, **_):
            self._processes = {4321: self}

        def is_alive(self):
            return True

        def submit(self, call, *args):
            future = Future()
            future.set_result(None)
            return future

        def shutdown(self, *, wait, cancel_futures):
            self._processes = None

    def stop_pool(pool, *, deadline=None):
        if pool not in (late, further):
            return
        stops.append(threading.current_thread().name)
        active.append(pool)
        together.append(len(active))
        try:
            allowed = 0.1 if deadline is None else max(0.0, deadline - time.monotonic())
            if not (exits if pool is late else further_exits).wait(allowed):
                raise child_process.TreeNotStopped("spawn.tree_not_stopped: [4321]")
        finally:
            over.append(active.pop())

    monkeypatch.setattr(child.child_process, "ProcessPoolExecutor", Pool)
    monkeypatch.setattr(child.spawn, "stop_pool", stop_pool)
    monkeypatch.setattr(child, "KEPT_WORKER_IDLE_SECONDS", 0.0)
    monkeypatch.setattr(child, "CALL_CLOSE_SECONDS", 0.1)
    monkeypatch.setattr(child, "RETIRING_RETRY_SECONDS", 0.05)
    meter = child._MEMORY_METER.get("short")
    child.install_memory_check(lambda: False)
    stopping, ended = threading.Event(), {}

    def start(number):  # a Task whose worker's start finds the late spare
        execution = UUID(int=number)
        lease = ResourceLease(execution, ResourceAmounts(cpu=4, workers=1))
        with (
            use_resource_lease(lease),
            execution_cancellation(execution),
            host_stop_scope(stopping.is_set),
            child.warm_child_workers(1, modules=()),
        ):
            try:
                child._worker(1, threads=1)
                ended[number] = "started" if exits.is_set() else "started beside it"
            except (child_process.TreeNotStopped, ExecutionStopped, HostStopping) as error:
                ended[number] = type(error)

    def waiting(number):
        thread = threading.Thread(target=start, args=(number,), daemon=True)
        thread.start()
        return thread

    def tried(count):
        wait_until(lambda _: len(stops) >= count, timeout=10, what=f"{count} stops of the spare")

    late, worker = None, KeptWorker()
    further, further_exits = None, threading.Event()
    try:
        late = Pool()
        timer = threading.Timer(0.0, child._retire_spare, (late,))
        if case == "kept":
            timer = child._IDLE[late] = threading.Timer(0.0, child._idle_expired, (worker, late))
            child._WORKERS[worker] = late
        else:
            child._SPARES[late] = child._Spare((1, ()), timer)
        if case == "finish":
            finished = []
            owned = child._TaskWorkers({1: Pool()}, None)
            timer = threading.Thread(target=lambda: finished.append(child._hand_back(owned)))
        with caplog.at_level("WARNING", logger=child.__name__):
            timer.start()
            timer.join(10)
            assert len(stops) == 1  # nothing retries it alone
            if case == "kept":
                assert child._WORKERS[worker] is late
                exits.set()
                assert not worker.is_alive() and worker not in child._WORKERS
            elif case == "finish":
                assert late in child._RETIRING and finished == [None]
            elif case == "ended":
                exits.set()
                start(1)
                assert ended == {1: "started"} and len(stops) == 2
            elif case == "never-ends":
                monkeypatch.setattr(child, "RETIRING_WAIT_SECONDS", 0.3)
                monkeypatch.setattr(child, "CALL_CLOSE_SECONDS", 0.0)  # each stop fails at once
                waiting(1).join(5)
                assert 2 <= len(stops) <= 9  # one each retry pause, never as fast as they fail
                assert ended == {1: child_process.TreeNotStopped} and late in child._RETIRING
                exits.set()
                monkeypatch.setattr(child, "RETIRING_WAIT_SECONDS", 10.0)
                start(2)
                assert ended[2] == "started"
            elif case == "further-spare":
                monkeypatch.setattr(child, "RETIRING_WAIT_SECONDS", 1.5)
                began, thread = time.monotonic(), waiting(1)
                tried(2)
                further = Pool()  # another Task's, started otherwise, so this start retires it
                child._SPARES[further] = child._Spare((9, ()), threading.Timer(0.0, print))
                time.sleep(max(0.0, began + 1.0 - time.monotonic()))
                first_ended = time.monotonic()
                exits.set()
                thread.join(10)
                assert ended == {1: child_process.TreeNotStopped} and further in child._RETIRING
                assert time.monotonic() < first_ended + 1.5  # a bound begun again ends later
            else:  # it is still running while each start waits
                if case == "task-stop":  # its own signal ends the wait, not the next look
                    monkeypatch.setattr(child, "POLL_SECONDS", 10.0)
                    time.sleep(child.RETIRING_RETRY_SECONDS)  # so the start takes it over at once
                starts = [waiting(number) for number in ((1, 2) if case == "two-tasks" else (1,))]
                # taken over, and again after that stop failed too
                tried(2 if case == "task-stop" else 3)
                if case == "task-stop":  # that stop's own end has already woken the start
                    wait_until(lambda _: len(over) >= 2, timeout=10, what="two stops' ends")
                assert not ended
                if case == "task-stop":
                    cancel_execution(UUID(int=1))
                elif case == "host-stop":
                    stopping.set()
                    with pytest.raises(child_process.TreeNotStopped):
                        child.retire_idle_workers(time.monotonic() + 0.1)  # its own deadline
                else:
                    exits.set()
                began = time.monotonic()
                for thread in starts:
                    thread.join(10)
                assert time.monotonic() - began < 1.5
                outcome = {"task-stop": ExecutionStopped, "host-stop": HostStopping}
                assert set(ended.values()) == {outcome.get(case, "started")}
                assert len(ended) == len(starts)
        logged = [r.getMessage() for r in caplog.records if r.name == child.__name__]
        assert len(logged) == (1 if further is None else 2)
        assert all("4321" in line and "tree_not_stopped" in line for line in logged)
        exits.set()
        further_exits.set()
        child.retire_idle_workers()
        assert not child._RETIRING and set(together) == {1}  # one thread at a time
    finally:
        exits.set()
        further_exits.set()
        child.install_memory_check(meter or (lambda: False))
        child.retire_idle_workers()


def _seen_late(deadline: Callable[[], float | None], seconds: float) -> Callable[[], float | None]:
    """The waiting thread's first look at an accepted stop's deadline, that long after it."""
    late = [seconds]

    def look() -> float | None:
        found = deadline()
        if found is not None and late:
            time.sleep(late.pop())
        return found

    return look


def _check_own_late_workers(monkeypatch, caplog, case: str) -> None:
    """A Task stops its own workers at once and waits for them together: one that outlives a
    stop's allowance is stopped again and logged once, and delays the Task without failing it or
    taking another's time. One past the bound, or past the deadline of the Task's or the Host's
    stop, whichever is first, is refused by its process, stays the Task's, and the next stop ends
    it."""
    fails = {"one-late": (1, 0, 0), "all-late": (1, 1, 1), "retry-wakes": (1, 0, 0)}
    fails |= dict.fromkeys(("healthy", "past-cancel"), (0, 0, 0))
    ends, stops, joined, launched = threading.Event(), [], [], []
    cancels = {"cancel", "cancel-after-host-stop", "cancel-before-the-wait"}

    class Pool:
        def __init__(self, pid, late):  # how many stops it outlives; None: each until `ends`
            self.pid, self.late, self._processes = pid, late, {pid: self}

        def shutdown(self, *, wait, cancel_futures):
            joined.append(self.pid)

    def stop_pool(pool, *, deadline=None):
        stops.append(pool.pid)
        if not ends.is_set() if pool.late is None else stops.count(pool.pid) <= pool.late:
            raise child_process.TreeNotStopped(f"spawn.tree_not_stopped: worker {pool.pid} runs")

    start = threading.Thread.start

    def begin(thread):  # a stop's thread is slow to begin, as on a busy machine
        if thread.name == "spare-stop":
            launched.append(thread)
            thread = threading.Timer(0.1, start, (thread,))
        start(thread)

    monkeypatch.setattr(child.spawn, "stop_pool", stop_pool)
    # The next try comes after a single stop's whole allowance, which a late exit outlives.
    monkeypatch.setattr(child, "CALL_CLOSE_SECONDS", 5.0 if case.endswith("exits") else 0.2)
    monkeypatch.setattr(child, "RETIRING_RETRY_SECONDS", 0.5)
    if case in {"healthy", "host-stop"}:  # no second try of one stop; a later stop has its own
        monkeypatch.setattr(child, "RETIRING_RETRY_SECONDS", 30.0)
    if case == "healthy":
        monkeypatch.setattr(child, "POLL_SECONDS", 0.01)
        monkeypatch.setattr(threading.Thread, "start", begin)
    if case == "never":
        monkeypatch.setattr(child, "RETIRING_WAIT_SECONDS", 1.0)
    if case == "retry-wakes":  # the pause's end wakes the wait, not the next look
        monkeypatch.setattr(child, "POLL_SECONDS", 20.0)
    if case == "cancel-after-host-stop":  # the Host stop's own allowance is far longer
        monkeypatch.setattr(child, "CALL_CLOSE_SECONDS", 20.0)
        monkeypatch.setattr(child, "POLL_SECONDS", 0.05)
        monkeypatch.setattr(child, "stop_deadline", _seen_late(child.stop_deadline, 0.7))
    pools = [Pool(4321 + index, late) for index, late in enumerate(fails.get(case, (None, 0, 0)))]
    execution, stopping = UUID(int=7), threading.Event()
    lease = ResourceLease(execution, ResourceAmounts(cpu=4, workers=3))
    stop = {"cancel": lambda: cancel_execution(execution), "host-stop": stopping.set}.get(
        case.removesuffix("-then-exits")
    )

    def stopped(_):  # a later stop; past a cancel's deadline it refuses again, and yet ends it
        with suppress(child_process.TreeNotStopped):
            child.stop_task_workers()
        return not owned.pools

    def logged():
        return [r.getMessage() for r in caplog.records if r.name == child.__name__]

    def ended_by_another(frame, event, _):  # between a failed stop and its record
        if (
            event == "return"
            and frame.f_code.co_name == "_stop_retiring"
            and frame.f_locals["pool"] is pools[0]
            and not ends.is_set()
        ):
            ends.set()
            child._stop_retiring(pools[0], owned.retiring)

    def act():
        if case == "cancel-after-host-stop":  # and the wait sees the cancel 0.7 s late
            stopping.set()
            time.sleep(0.3)
            cancel_execution(execution)
        if stop is not None:
            stop()
        if case.endswith("exits"):
            ends.set()

    with (
        caplog.at_level("WARNING", logger=child.__name__),
        use_resource_lease(lease),
        execution_cancellation(execution),
        host_stop_scope(stopping.is_set),
        child.warm_child_workers(0, modules=()),
    ):
        owned = child._TASK_WORKERS[lease]
        owned.pools.update(enumerate(pools, 1))
        threading.Timer(0.3, act).start()
        if case == "past-cancel":  # its stage saw the cancel only after the cancel's deadline
            cancel_execution(execution)
            passed = lambda _: time.monotonic() > (child.stop_deadline() or 0.0)
            wait_until(passed, timeout=10, what="the cancel's deadline")
        if case == "cancel-before-the-wait":
            cancel_execution(execution)
            time.sleep(0.7)
        if case == "ended-by-another":
            threading.setprofile(ended_by_another)
        began = time.monotonic()
        try:
            if case in {"never", "host-stop"} or case in cancels:
                with pytest.raises(child_process.TreeNotStopped, match=r"\[4321\] worker 4321"):
                    child.stop_task_workers()
                # The bound, the Host stop's allowance from 0.3 s, or a cancel's accepted deadline.
                now, least = time.monotonic(), {"never": 1.0, "host-stop": 0.4}.get(case, 0.0)
                assert least <= now - began < 15
                assert case not in cancels or 0 <= now - child.stop_deadline() < 0.5
                assert owned.pools == {1: pools[0]} and sorted(joined) == [4322, 4323]
                ends.set()
                wait_until(stopped, timeout=10, what="the late worker's exit at a later stop")
            else:
                child.stop_task_workers()
                assert time.monotonic() - began < 15
                if case == "ended-by-another":  # its first stop's thread may still be logging
                    wait_until(lambda _: logged(), timeout=5, what="the failed stop's log")
        finally:
            threading.setprofile(None)
            ends.set()
        assert not owned.pools and not owned.retiring and sorted(joined) == [4321, 4322, 4323]
    if case != "ended-by-another":  # each is signalled before any is tried again
        assert sorted(stops[:3]) == [4321, 4322, 4323]
    if case == "one-late":
        assert joined[-1] == 4321
    if case == "healthy":  # one thread for each worker, however slow it is to begin
        assert len(launched) == len(stops) == 3
    late = [pool.pid for pool in pools if pool.late != 0]
    assert sorted(line.split(" has not exited ")[0] for line in logged()) == [
        f"Worker ({pid},)" for pid in late
    ]


def _check_idle_worker_retirement(monkeypatch) -> None:
    """Kept workers are capped however many cores, and one idle past its wait ends; the next
    call starts it again with the same answer."""
    from alphalattice.control.observation_runtime.telemetry.process_metrics import (
        RuntimeCapacityRequest,
        worker_processes,
    )

    assert worker_processes(64) <= RuntimeCapacityRequest().maximum_kept_workers
    with child_calls(f"{HERE}:doubled", workers=1) as calls:
        calls.make({"value": 1})
        assert calls.answer()["value"] == 2
    pool = child._WORKERS[1]  # a call set's first place; 0 is the Task's own
    deadline = time.monotonic() + 30
    while pool not in child._IDLE and time.monotonic() < deadline:
        time.sleep(0.01)
    waiting = child._IDLE[pool]
    # A replaced wait's callback, already past its cancel, leaves the pool and the wait in place.
    child._retire_idle(1, pool)
    assert child._WORKERS[1] is pool and child._IDLE[pool] is waiting
    # A call that takes the pool takes it out of its wait before it is counted busy.
    assert child._worker(1, threads=1) is pool and pool not in child._IDLE
    child._retire_idle(1, pool)
    assert child._WORKERS[1] is pool
    monkeypatch.setattr(child, "KEPT_WORKER_IDLE_SECONDS", 0.5)
    with child_calls(f"{HERE}:doubled", workers=2) as calls:
        calls.make({"value": 2})
        calls.make({"value": 3})
        assert [calls.answer()["value"], calls.answer()["value"]] == [4, 6]
    started = [process for pool in child._WORKERS.values() for process in pool._processes.values()]
    deadline = time.monotonic() + 30
    while (child._WORKERS or any(p.is_alive() for p in started)) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not child._WORKERS and started and not any(p.is_alive() for p in started)
    with child_calls(f"{HERE}:doubled", workers=1) as calls:
        calls.make({"value": 5})
        assert calls.answer()["value"] == 10

    monkeypatch.setattr(child, "KEPT_WORKER_IDLE_SECONDS", 180)
    worker = KeptWorker()
    try:
        first = worker.call(f"{HERE}:doubled", {"value": 4})
        assert first["value"] == 8 and worker.is_alive()
        held, release = threading.Event(), threading.Event()

        def hold() -> None:  # an idle retirement of its own holds the worker's lock
            with worker._lock:
                held.set()
                release.wait(10)

        holder = threading.Thread(target=hold, daemon=True)
        holder.start()
        assert held.wait(10)
        began = time.monotonic()
        with pytest.raises(child_process.TreeNotStopped):
            child.retire_idle_workers(began + 0.3)
        assert time.monotonic() - began < 2  # the stop waits for the lock only to its deadline
        release.set()
        holder.join(10)
        child.retire_idle_workers()
        assert not worker.is_alive()
        resumed = worker.call(f"{HERE}:doubled", {"value": 4})
        assert resumed["value"] == first["value"] and resumed["pid"] != first["pid"]
    finally:
        child.retire_idle_workers()


def _check_bounded_host_calls(case: str) -> None:
    """Two admitted tasks keep their calls and stop signals separate without spawning."""
    first_stop = {
        "host-call": None,
        "host-call-cancelled": ExecutionStopped,
        "host-call-stopped": HostStopping,
    }[case]
    first = UUID(int=5)
    second = UUID(int=6)
    stopping = threading.Event()
    with (
        use_resource_lease(ResourceLease(first, ResourceAmounts(cpu=1, workers=1))),
        execution_cancellation(first),
        host_stop_scope(stopping.is_set),
        child_calls(
            f"{HERE}:doubled", workers=1, preload_models=False, opens=(), in_host=True
        ) as a,
    ):
        a.make({"value": 1})
        with (
            use_resource_lease(ResourceLease(second, ResourceAmounts(cpu=1, workers=1))),
            execution_cancellation(second),
            host_stop_scope(lambda: False),
            child_calls(
                f"{HERE}:doubled", workers=1, preload_models=False, opens=(), in_host=True
            ) as b,
        ):
            b.make({"value": 2})
            if first_stop is ExecutionStopped:
                cancel_execution(first)
            if first_stop is HostStopping:
                stopping.set()
            result = b.answer()
            assert (result["value"], result["pid"]) == (4, os.getpid())
        if first_stop is None:
            assert a.answer()["value"] == 2
        else:
            with pytest.raises(first_stop):
                a.answer()


@pytest.mark.proves("task_control.ahead_children_follow_their_owner")
@pytest.mark.parametrize(
    "case",
    [
        "idle",
        "used",
        "unused",
        "cancelled-during-start",
        "deferred-start",
        "worker-dies",
        "reader-dies",
        "host-call",
        "host-call-cancelled",
        "host-call-stopped",
        "spare-adopted",
        "spare-unhealthy",
        "spare-phase-changed",
        "spare-cancelled-adoption",
        "spare-idle",
        "spare-retiring",
        "spare-short",
        "spare-started",
        "spare-cap",
        "spare-host-stop",
        "late-ended",
        "late-ends",
        "late-never-ends",
        "late-two-tasks",
        "late-task-stop",
        "late-host-stop",
        "late-finish",
        "late-kept",
        "late-further-spare",
        "own-one-late",
        "own-all-late",
        "own-never",
        "own-cancel",
        "own-cancel-then-exits",
        "own-host-stop",
        "own-host-stop-then-exits",
        "own-past-cancel",
        "own-healthy",
        "own-cancel-after-host-stop",
        "own-cancel-before-the-wait",
        "own-ended-by-another",
        "own-retry-wakes",
    ],
)
def test_an_idle_kept_worker_retires_and_the_next_call_starts_it_again(
    tmp_path, monkeypatch, caplog, case
):
    """Start ahead, use the same leased worker, join or replace at the owner's boundary, and hand
    a finished Task's idle workers to the next Task or retire them."""
    if case == "idle":
        _check_idle_worker_retirement(monkeypatch)
        return
    if case.startswith("late-"):
        _check_late_spare(monkeypatch, caplog, case.removeprefix("late-"))
        return
    if case.startswith("own-"):
        _check_own_late_workers(monkeypatch, caplog, case.removeprefix("own-"))
        return
    if case.startswith("spare-"):
        _check_spare_workers(monkeypatch, case.removeprefix("spare-"))
        return
    if case.startswith("host-call"):
        _check_bounded_host_calls(case)
        return
    if case == "reader-dies":
        create_data_root(tmp_path)
        with HostLog.open(tmp_path):
            reader = reading.LogReader(tmp_path)
            try:
                reader.start_ahead()
                first = reader._child
                assert first is not None
                first.kill()
                first.wait(timeout=10)
                reader.start_ahead()
                assert reader._child is first
                assert reader.read("trials_and_notes") == ([], [])
                replacement = reader._child
                assert replacement is not None and replacement is not first
            finally:
                reader.close()
        assert replacement.poll() is not None
        return

    pools = []

    class Pool:
        def __init__(self, **_):
            self._processes = {1: self}
            self.broken = False
            self.started = False
            self.stopped = False
            self.joined = False
            pools.append(self)

        def submit(self, call, *args):
            future = Future()
            if call is child.os.getpid:
                self.started = True
                return future  # the start can still be in flight when the Task ends
            if self.broken:
                raise child.BrokenProcessPool
            # Spread replies travel through the call's answer file.
            Path(args[4]).write_bytes(pickle.dumps(pools.index(self)))
            future.set_result({"status": "OK"})
            return future

        def terminate(self):
            self.stopped = True

        def shutdown(self, *, wait, cancel_futures):
            self.joined = wait
            self._processes.clear()

    monkeypatch.setattr(child.child_process, "ProcessPoolExecutor", Pool)
    monkeypatch.setattr(child.spawn, "stop_pool", lambda pool, **_kwargs: pool.terminate())
    execution = UUID(int=3)
    lease = ResourceLease(execution, ResourceAmounts(cpu=4, workers=3))
    with use_resource_lease(lease), execution_cancellation(execution):
        with child.warm_child_workers(4, modules=("fixture",)) as start:
            if case == "deferred-start":
                assert not pools
                child.warm_task_workers()
            start()
            assert len(pools) == 3 and all(pool.started for pool in pools)
            if case == "cancelled-during-start":
                cancel_execution(execution)
                assert stop_reason() == CANCELLED
            elif case in {"worker-dies", "used"}:
                with child_calls("fixture:work", workers=4) as calls:
                    if case == "worker-dies":
                        pools[0].broken = True
                        with pytest.raises(
                            child.ChildInterrupted, match=r"^task_control\.child_process_ended$"
                        ):
                            calls.make({})
                    calls.make({})
                    replacement = case == "worker-dies"
                    assert calls.answer() == (3 if replacement else 0)
                    assert len(pools) == (4 if replacement else 3)
        assert all(pool.joined and not pool._processes for pool in pools)
        assert all(pool.stopped for pool in pools[1:])
    # The fake's class closes over this list, a cycle that would keep each fake and its real
    # doorbell (five semaphores) until a collection.
    pools.clear()


def test_a_shared_argument_ships_once_to_each_worker_of_a_call_set() -> None:
    """requirement: a shared argument goes to each worker once per call set, by its
    content key after that; another set ships its own, even interleaved on one worker, so
    nothing one set shipped answers another."""
    payload = _Counted(b"x" * 1_000_000)
    _Counted.pickled = 0
    with child_calls(f"{HERE}:shared_length", workers=2) as calls:
        for value in range(6):
            calls.make({"value": value}, shared={"payload": ("payload-key", payload)})
        answers = [calls.answer() for _ in range(6)]
    assert [answer["value"] for answer in answers] == list(range(6))
    assert {answer["length"] for answer in answers} == {1_000_000}
    assert _Counted.pickled == 2
    with child_calls(f"{HERE}:shared_length", workers=2) as calls:
        calls.make({"value": 6}, shared={"payload": ("payload-key", payload)})
        assert calls.answer() == {"value": 6, "length": 1_000_000}
    assert _Counted.pickled == 3
    small = _Counted(b"y" * 10)
    with (
        child_calls(f"{HERE}:shared_length", workers=1) as first,
        child_calls(f"{HERE}:shared_length", workers=1) as second,
    ):
        for value in range(2):
            first.make({"value": value}, shared={"payload": ("payload-key", payload)})
            assert first.answer()["length"] == 1_000_000
            second.make({"value": value}, shared={"payload": ("payload-key", small)})
            assert second.answer()["length"] == 10


def _check_child_call_deadline(tmp_path, monkeypatch, finishes, entry):
    """Take a late reply inside the close budget and name a worker still live at its end."""
    monkeypatch.setattr(child, "task_scratch_directory", lambda: tmp_path)
    retained = []
    monkeypatch.setattr(child, "retain_task_scratch_until", retained.append)
    calls = child.ChildCalls("owner:call", workers=1)

    class Pool:
        """Provide the weak-referenceable identity the relay addresses."""

    class Reply(Future):
        def result(self, timeout=None):
            if entry == "host-stop" and self.running():
                assert calls._flag.is_file() and timeout is not None and timeout > 0
                if not finishes:
                    raise child.FutureTimeout
                self.set_result({"status": "OK", "result": "settled"})
            return super().result(timeout=timeout)

    future = Reply()
    assert future.set_running_or_notify_cancel()
    calls._pending.append(child._Submitted(1, Pool(), future))
    wait = child.futures.wait

    def draining(pending, *, timeout=None):
        assert calls._flag.is_file() and timeout is not None and timeout > 0
        if finishes:
            future.set_result({"status": "OK"})
        return wait(pending, timeout=0)

    monkeypatch.setattr(child, "futures", SimpleNamespace(wait=draining))
    if entry == "host-stop":
        with host_stop_scope(lambda: True):
            if finishes:
                assert calls.answer() == "settled"
            else:
                with pytest.raises(ChildInterrupted, match=r"task_control\.child_stop_deadline"):
                    calls.answer()
        if finishes:
            calls.close()
            return
    if finishes:
        calls.close()
        assert future.result(timeout=0) == {"status": "OK"}
        assert not calls._flag.exists() and not retained
    else:
        with pytest.raises(ChildInterrupted, match=r"task_control\.child_stop_deadline.*worker 1"):
            calls.close()
        assert calls._flag.is_file()
        assert len(retained) == 1 and not retained[0]()
        future.set_result({"status": "OK"})
        assert retained[0]()
        calls.close()


def _check_settled_child_answers(tmp_path, monkeypatch, fault):
    """Keep delivered data after an ordered-read failure until its handler succeeds."""
    monkeypatch.setattr(child, "task_scratch_directory", lambda: tmp_path)
    calls = child.ChildCalls("owner:call", workers=1)

    class Pool:
        def shutdown(self, **_options):
            pass

    class Queued(Future):
        def result(self, timeout=None):
            assert self.cancelled(), "a queued call was read before cancellation"
            return super().result(timeout=timeout)

    first, refusal, fit, queued = Future(), Future(), Future(), Queued()
    if fault == "settled-beside-stop":
        first.set_result(child._failed_call(ExecutionStopped(CANCELLED)))
        expected = CANCELLED
    else:
        first.set_exception(BrokenProcessPool("worker lost its reply"))
        expected = "task_control.child_process_ended"
    refusal.set_result(child._failed_call(ValueError("REFIT_REFUSED")))
    fit.set_result({"status": "OK"})
    answer_path = Path(calls._folder.name) / "fit.answer"
    answer_path.write_bytes(pickle.dumps("fitted"))
    accounts = []

    def record_refusal(take):
        with pytest.raises(ChildRefused, match="REFIT_REFUSED") as refused:
            take()
        accounts.append(str(refused.value))

    def publish(take):
        accounts.append(take())

    calls._pending.extend(
        (
            child._Submitted(1, Pool(), first),
            child._Submitted(2, Pool(), refusal, on_close=record_refusal),
            child._Submitted(3, Pool(), fit, answer_path, on_close=publish),
            child._Submitted(4, Pool(), queued, on_close=publish),
        )
    )
    with pytest.raises(ChildInterrupted, match=expected):
        calls.answer()
    calls.close()
    assert accounts == ["REFIT_REFUSED", "fitted"]
    assert queued.cancelled()
    assert not answer_path.exists()


def _check_held_fit_refusal_recovery(tmp_path):
    """A refused write leaves the fit open for the next run of the same Task."""
    from alphalattice.control.task_control.scratch import own_task_scratch
    from alphalattice.investment.alpha_research.scores.model_renewal import AlphaRefitBudget
    from alphalattice.kernel.identity import blake3_filename
    from tests._support.identity_fixtures import fixture_digest

    task, epoch = uuid4(), str(uuid4())
    admission, operation = map(fixture_digest, ("stopped-study", "refused-fit"))
    attempts = tmp_path / "current/lifecycle-fit-attempts" / blake3_filename(admission)
    block_writes = False

    def write(path, payload):
        if block_writes and path.is_relative_to(attempts):
            raise PermissionError("the entire admission is held")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)

    store = SimpleNamespace(
        root=tmp_path, _atomic_write=write, has_model_fit_sidecar=lambda _: False
    )

    class Pool:
        def shutdown(self, **_options):
            pass

    def remember_refusal(take):
        with pytest.raises(ChildRefused, match="REFIT_REFUSED") as refused:
            take()
        budget.refuse(operation, str(refused.value))

    def answered_fit():
        future = Future()
        future.set_result(child._failed_call(ValueError("REFIT_REFUSED")))
        return child._Submitted(2, Pool(), future, on_close=remember_refusal)

    budget = AlphaRefitBudget(1, store=store, admission_hash=admission)

    def stop_with_a_delivered_refusal():
        nonlocal block_writes
        with own_task_scratch(tmp_path, task, epoch), child_calls("owner:fit", workers=1) as calls:
            budget.charge(operation)
            lost = Future()
            lost.set_exception(BrokenProcessPool("the earlier worker ended"))
            calls._pending.extend((child._Submitted(1, Pool(), lost), answered_fit()))
            block_writes = True
            calls.answer()

    with pytest.raises(ChildInterrupted, match=r"task_control\.child_process_ended") as stop:
        stop_with_a_delivered_refusal()

    assert any("the entire admission is held" in note for note in stop.value.__notes__)
    block_writes = False
    with own_task_scratch(tmp_path, task, epoch), child_calls("owner:fit", workers=1) as recovered:
        budget = AlphaRefitBudget(1, store=store, admission_hash=admission)
        budget.require(1)
        budget.charge(operation)
        recovered._pending.append(answered_fit())
        remember_refusal(recovered.answer)
    assert not (tmp_path / "staging/task-scratch" / str(task)).exists()
    record = attempts / f"{blake3_filename(operation)}.json"
    assert json.loads(record.read_text(encoding="utf-8"))["refusals"] == ["REFIT_REFUSED"]


@pytest.mark.proves("task_control.ahead_children_follow_their_owner")
@pytest.mark.parametrize(
    "fault",
    [
        "flag",
        "first-pool",
        "broken-before-close",
        "breaks-in-teardown",
        "close-reply",
        "close-deadline",
        "host-stop-reply",
        "host-stop-deadline",
        "settled-beside-loss",
        "settled-beside-stop",
        "settled-refusal-admission-held",
    ],
)
def test_a_failed_child_call_close_removes_its_answer_folder(monkeypatch, tmp_path, fault):
    """Closing keeps shared paths until both live call users have drained despite a stop error."""
    from alphalattice.control.task_control.scratch import own_task_scratch, reclaim_task_scratch

    if fault == "settled-refusal-admission-held":
        _check_held_fit_refusal_recovery(tmp_path)
        return
    if fault.startswith("settled-"):
        _check_settled_child_answers(tmp_path, monkeypatch, fault)
        return
    if fault.endswith(("-reply", "-deadline")):
        entry, _, outcome = fault.rpartition("-")
        _check_child_call_deadline(tmp_path, monkeypatch, outcome == "reply", entry)
        return
    failure = OSError("cancel_failed")
    task, epoch, next_epoch = uuid4(), str(uuid4()), str(uuid4())
    can_join = False

    class Pool:
        """A distinct weak-referenceable pool identity."""

        def shutdown(self, **_options):
            if self is pool_a and fault == "broken-before-close" and not can_join:
                raise failure
            joined.append(self)

    pool_a, pool_b = Pool(), Pool()
    touch, wait = Path.touch, child.futures.wait
    stopped, joined = [], []
    first, second = Future(), Future()
    assert first.set_running_or_notify_cancel() and second.set_running_or_notify_cancel()

    def wait_for_users(pending, *, timeout):
        assert timeout > 0
        for user in pending:
            if user is second or fault == "flag":
                user.set_result(
                    answer.read_bytes()
                )  # A live user's last access precedes its result.
        return wait(pending, timeout=0)

    def signal(path, *args, **options):
        if fault == "flag" and path == calls._flag:
            raise failure
        touch(path, *args, **options)

    def stop(pool, *, deadline):
        assert deadline > 0
        stopped.append(pool)
        if pool is pool_a and not can_join and fault in {"first-pool", "breaks-in-teardown"}:
            if fault == "breaks-in-teardown":
                first.set_exception(BrokenProcessPool("worker lost its reply during teardown"))
            raise failure

    monkeypatch.setattr(Path, "touch", signal)
    monkeypatch.setattr(spawn, "stop_pool", stop)
    monkeypatch.setattr(child, "stop_reason", lambda: CANCELLED if fault != "flag" else None)
    monkeypatch.setattr(child, "futures", SimpleNamespace(wait=wait_for_users))
    lease = ResourceLease(task, ResourceAmounts(workers=2))
    answer: Path
    calls: child.ChildCalls | child._HostCalls

    def unwind_calls():
        nonlocal answer, calls
        with (
            own_task_scratch(tmp_path, task, epoch),
            use_resource_lease(lease),
            child.warm_child_workers(0, modules=()),
            child_calls("unused:call", workers=1) as active,
        ):
            calls = active
            answer = Path(calls._folder.name) / "answer"
            answer.write_bytes(b"partial answer")
            calls._pending.extend(
                (child._Submitted(1, pool_a, first), child._Submitted(2, pool_b, second))
            )
            child._TASK_WORKERS[lease].pools.update({1: pool_a, 2: pool_b})
            if fault == "broken-before-close":
                first.set_exception(BrokenProcessPool("worker lost its reply before close"))

    try:
        missed_reply = fault in {"first-pool", "breaks-in-teardown"}
        error = ChildInterrupted if missed_reply else OSError
        match = "task_control.child_stop_deadline" if missed_reply else "cancel_failed"
        with pytest.raises(error, match=match) as raised:
            unwind_calls()
        if missed_reply:
            assert any("cancel_failed" in note for note in raised.value.__notes__)
        else:
            assert raised.value is failure
        assert second.result(timeout=10) == b"partial answer"
        assert set(stopped) == {pool_a, pool_b}
        if fault != "flag":
            assert joined == [pool_b]
            assert answer.is_file()
            assert answer.read_bytes() == b"partial answer"
            with (
                pytest.raises(ValueError, match=r"task_scratch\.users_unsettled"),
                own_task_scratch(tmp_path, task, epoch),
            ):
                pytest.fail("a live call still owns the original Task paths")
            assert reclaim_task_scratch(tmp_path, next_epoch)["removed"] == []
            assert calls._flag.is_file()
            if fault == "first-pool":
                assert not first.done()
                first.set_result(answer.read_bytes())
            else:
                assert isinstance(first.exception(timeout=10), BrokenProcessPool)
                can_join = True
                with use_resource_lease(lease):
                    child.stop_task_workers()
                assert joined == [pool_b, pool_a]
            if fault == "broken-before-close":
                with own_task_scratch(tmp_path, task, epoch):
                    assert not answer.parent.exists()
            else:
                assert reclaim_task_scratch(tmp_path, next_epoch)["removed"] == [str(task)]
        else:
            assert first.result(timeout=10) == b"partial answer"
    finally:
        child._TASK_WORKERS.pop(lease, None)
    assert not answer.parent.exists()
