"""Update warming uses the ordinary verified Forward read owner; a Host's start queues none."""

from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path
from queue import Queue
from threading import Event
from time import monotonic
from types import SimpleNamespace
from typing import get_args
from uuid import uuid4

import pytest

from alphalattice.control.product_host.composition import (
    company_days,
    forward_prewarm,
    local_web_session,
    tool_calls,
)
from alphalattice.control.product_host.composition.local_web_session import (
    LocalPortfolioWebSession,
    LocalWebSessionError,
    PortfolioForwardPrewarm,
    read_workbench_portfolio,
)
from alphalattice.control.product_host.composition.portfolio_updates import (
    TASK_KIND as PORTFOLIO_UPDATE_TASK_KIND,
)
from alphalattice.control.product_host.composition.research_update_automation import (
    require_service_operation,
)
from alphalattice.control.product_host.maintenance.data_update import DATA_UPDATE_TASK_KIND
from alphalattice.control.task_control.contracts import TaskLifecycle
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperation,
    PortfolioResearchOperationRequest,
)
from alphalattice.interface.local_application.web import LocalWebError
from alphalattice.investment.portfolio_strategy_lab.application.advancement_task import (
    ADVANCEMENT_TASK_KIND,
)

NOW = datetime(2026, 12, 25, 9, 30, tzinfo=UTC)


@pytest.fixture(autouse=True)
def readied(monkeypatch):
    """The books whose companies were read ahead, in order; nothing is loaded for a first page."""
    monkeypatch.setattr(forward_prewarm, "FIRST_LOADS", ())
    books = Queue()
    monkeypatch.setattr(company_days, "ready_companies", lambda _owner, book: books.put(book))
    return books


def _operations(states, **owners):
    """A Host's operations whose History is empty and whose workspace holds no price."""
    return SimpleNamespace(
        **owners,
        dispatcher=SimpleNamespace(
            observe_while_awake=lambda action: action(),
            serving_request=nullcontext,
            clock=lambda: NOW,
            serving=lambda: False,
        ),
        activations=SimpleNamespace(summary=lambda package: states[package]),
        _research_history=lambda: SimpleNamespace(
            listing=lambda limit: {"entries": [], "blocked_entries": []}
        ),
        workspace_session=SimpleNamespace(workspace=Path("no-workspace")),
        manifests=SimpleNamespace(
            current=SimpleNamespace(
                manifest_hash="manifest",
                decision_updates=tuple(
                    SimpleNamespace(strategy_package_id=package) for package in states
                ),
            )
        ),
    )


def _active(task_id, when="2026-10-05T10:00:00+00:00"):
    return {"status": "ACTIVE", "book_task_id": str(task_id), "activated_at": when}


@pytest.mark.proves("product_host.a_host_start_queues_no_forward_portfolio_read")
def test_start_queues_no_read_and_a_wake_reads_only_the_latest_active_book(monkeypatch, readied):
    """requirement: the forward prewarm queues no read at the Host's start, so none competes with
    its first answer; a later wake reads only the companies of the latest authoritative active book
    and then the book, so a person's first press of either waits for nothing."""
    earlier, latest = uuid4(), uuid4()
    operations = _operations(
        {
            "earlier": _active(earlier, "2026-10-04T10:00:00+00:00"),
            "latest": _active(latest),
            "moved": {**_active(uuid4(), "2026-10-06T10:00:00+00:00"), "status": "MOVED"},
            "inactive": {"status": "INACTIVE"},
            "unbound": {**_active(uuid4()), "book_task_id": None},
        }
    )
    entered, release = Event(), Event()
    calls = []

    def read(owner, query, *, caller):
        calls.append((owner, query, caller))
        entered.set()
        assert release.wait(5)
        return {"status": "READ"}

    prewarm = PortfolioForwardPrewarm(operations, read)
    woken = []
    prewarm.wake = lambda: woken.append("wake")
    prewarm.start()
    assert woken == []  # no startup read competes with the Host's first answer
    del prewarm.wake
    prewarm.wake()
    try:
        # the wake returned while the read is held, and the retained activation
        # owner selected the exact book rather than a newest Task or package.
        assert entered.wait(5)
        assert calls == [
            (
                operations,
                {"task_id": [str(latest)], "performance": ["latest"]},
                "SERVICE_AUTOMATION",
            )
        ]
        assert readied.get(timeout=5) == str(latest)  # its companies came before
        release.set()
    finally:
        release.set()
        assert prewarm.close()


@pytest.mark.proves("product_host.what_is_made_ready_ahead_gives_way_to_a_request")
def test_first_loads_and_a_read_ahead_give_way_to_a_request(monkeypatch):
    """requirement: a start loads one by one what the first page would be the first to import; what
    is left, and a book to be read ahead, waits while a request is answered and is looked at again
    by the Host's one timer, never at once."""
    served, done, armed = [False], Queue(), Queue()

    def load(name):
        def step(_operations):
            served[0] = True  # a request comes while this one loads
            done.put(name)

        return step

    monkeypatch.setattr(forward_prewarm, "FIRST_LOADS", (load("first"), load("second")))
    operations = _operations({"held": _active(uuid4())})
    operations.dispatcher.serving = lambda: served[0]
    timers = SimpleNamespace(
        job=lambda _name, _clock, fire: SimpleNamespace(arm=lambda due: armed.put((due, fire)))
    )
    prewarm = PortfolioForwardPrewarm(operations, lambda *_, **__: done.put("book"), timers)
    prewarm.start()
    try:
        assert done.get(timeout=5) == "first"
        due, fire = armed.get(timeout=5)
        assert due > NOW
        prewarm.wake()  # a day first shown, by the request still being answered
        assert armed.get(timeout=5)[0] > NOW and done.empty()
        served[0] = False
        fire()
        assert done.get(timeout=5) == "second"
        armed.get(timeout=5)
        served[0] = False
        fire()
        assert done.get(timeout=5) == "book"
    finally:
        assert prewarm.close()
    assert done.empty() and armed.empty()


def test_update_wake_preserves_activity_and_requires_terminal_success(monkeypatch):
    task_id = uuid4()
    state = [TaskLifecycle.SUCCEEDED]
    operations = _operations({})
    operations.workspace_session = SimpleNamespace(
        task_control_registry=SimpleNamespace(
            task=lambda identity: SimpleNamespace(task_id=identity, lifecycle=state[0])
        )
    )
    observed, wakes = [], []
    dispatcher = SimpleNamespace(on_command_returned=lambda *args: observed.append(args))
    prewarm = PortfolioForwardPrewarm(operations, read_workbench_portfolio)
    prewarm.wake = lambda: wakes.append("wake")
    prewarm.attach(dispatcher)
    for kind in (DATA_UPDATE_TASK_KIND, ADVANCEMENT_TASK_KIND, PORTFOLIO_UPDATE_TASK_KIND):
        dispatcher.on_command_returned(kind, task_id, None)
    dispatcher.on_command_returned("unrelated", task_id, None)
    dispatcher.on_command_returned(DATA_UPDATE_TASK_KIND, task_id, "worker_failed")
    for lifecycle in (TaskLifecycle.DEFERRED, TaskLifecycle.BLOCKED, TaskLifecycle.CANCELLED):
        state[0] = lifecycle
        dispatcher.on_command_returned(DATA_UPDATE_TASK_KIND, task_id, None)
    assert len(observed) == 8
    assert wakes == ["wake"] * 3

    kept = []
    monkeypatch.setattr(tool_calls, "keep_day", lambda *asked: kept.append(asked))
    prewarm._keep_ended_days()
    prewarm._keep_ended_days()
    assert kept == [(operations, task_id)]  # the dated update alone, and once
    assert prewarm.close()


def test_pending_wakes_coalesce_and_reads_remain_serial(monkeypatch):
    operations = _operations({"active": _active(uuid4())})
    entered = (Event(), Event())
    release = (Event(), Event())
    calls = []

    def read(_owner, _query, *, caller):
        index = len(calls)
        calls.append(caller)
        assert index < 2
        entered[index].set()
        assert release[index].wait(5)
        return {"status": "READ"}

    prewarm = PortfolioForwardPrewarm(operations, read)
    prewarm.start()
    prewarm.wake()
    try:
        assert entered[0].wait(5)
        for _ in range(100):
            prewarm.wake()
        assert not entered[1].is_set()
        release[0].set()
        assert entered[1].wait(5)
        assert calls == ["SERVICE_AUTOMATION"] * 2
    finally:
        release[0].set()
        release[1].set()
        assert prewarm.close()


def test_bounded_stop_retains_session_until_the_read_has_ended(tmp_path: Path, monkeypatch):
    operations = _operations({"active": _active(uuid4())})
    entered, release = Event(), Event()
    exits = []

    def read(_owner, _query, *, caller):
        entered.set()
        assert release.wait(5)
        return {"status": "READ"}

    retained = SimpleNamespace(__exit__=lambda *args: exits.append(args))
    session = LocalPortfolioWebSession(
        workspace=tmp_path,
        workspace_manifest=SimpleNamespace(workspace_id="prewarm-shutdown"),
        resolver=None,
    )
    session.session = retained
    session.forward_prewarm = PortfolioForwardPrewarm(operations, read)
    session.forward_prewarm.start()
    session.forward_prewarm.wake()
    try:
        assert entered.wait(5)
        with pytest.raises(LocalWebSessionError, match=r"local_web_session\.writer_still_live"):
            session.stop(timeout=0)
        assert session.session is retained and exits == []
        session.forward_prewarm.wake()
    finally:
        release.set()
        session.stop()
    assert len(exits) == 1
    assert session.session is None and session.forward_prewarm is None


@pytest.mark.proves("product_host.host_stop_spends_one_allowance")
@pytest.mark.parametrize(
    ("timeout", "allowance"), [(None, 30.0), (2.0, 2.0)], ids=["host-default", "caller-bound"]
)
def test_host_stop_spends_one_allowance_across_its_owners(
    tmp_path, monkeypatch, timeout, allowance
):
    tick = 10.0
    monkeypatch.setattr(local_web_session, "monotonic", lambda: tick, raising=False)
    session = LocalPortfolioWebSession(
        workspace=tmp_path, workspace_manifest=SimpleNamespace(workspace_id="stop"), resolver=None
    )
    spent = []

    def prewarm_close(*, timeout):
        nonlocal tick
        spent.append(timeout)
        tick += 1.0
        return True

    def request_stop(*, timeout):
        spent.append(timeout)
        return False

    session.forward_prewarm = SimpleNamespace(close=prewarm_close)
    session.web = SimpleNamespace(stop=request_stop)
    with pytest.raises(LocalWebSessionError, match=r"local_web_session\.writer_still_live"):
        session.stop(timeout=timeout)
    # the stop keeps part of its one allowance for its end past the bound (STOP_END_SECONDS)
    reserve = min(local_web_session.STOP_END_SECONDS, allowance / 2)
    assert spent == [allowance - reserve, allowance - reserve - 1.0]


@pytest.mark.proves("product_host.a_host_stop_leaves_a_held_history_reading")
def test_a_history_another_host_holds_reads_again_after_this_host_stops(
    tmp_path, recording_history
):
    """A Host's stop closes the process's work pools; the history another Host holds keeps
    reading: its reader's pool is released by the history's owner first and opens again at
    the next read, never left closed under the reader."""
    from alphalattice.foundation.data_layer import history_runtime

    assert history_runtime.read_experience() is not None  # the reader and its pool open
    session = LocalPortfolioWebSession(
        workspace=tmp_path, workspace_manifest=SimpleNamespace(workspace_id="stop"), resolver=None
    )
    session.stop(timeout=5.0)
    assert history_runtime.read_experience() is not None


@pytest.mark.proves("product_host.host_stop_spends_one_allowance")
@pytest.mark.untyped_failure  # The base misroutes this request to an untyped assertion.
def test_host_stop_without_a_process_owner_is_a_named_refusal(read_only_live):
    """A recorded-operations Host that cannot stop answers through the stop route."""
    from alphalattice.interface.local_application.cli_contract import refusal_code
    from alphalattice.interface.local_application.client import LocalResearchClient

    assert read_only_live.operations.stop_host is None
    answer = LocalResearchClient(read_only_live.workspace).request({"operation": "HOST_STOP"})
    assert answer["status"] == "REFUSED"
    assert refusal_code(answer) == "local_web.host_stop_unavailable"
    assert answer["detail"] and answer["next_action"] == "STOP_THE_HOST_FROM_ITS_LAUNCHER"


def test_shared_forward_read_preserves_exact_refusal_and_service_caller():
    task_id = uuid4()
    refusal = {"status": "REFUSED", "failure_code": "artifact_tampered"}
    calls = []

    def execute(request, **kwargs):
        calls.append((request, kwargs))
        return refusal

    operations = _operations({}, application=None, execute=execute)
    query = {"task_id": [str(task_id)], "performance": ["latest"]}
    assert read_workbench_portfolio(operations, query) is refusal
    with pytest.raises(LocalWebError, match="artifact_tampered"):
        read_workbench_portfolio(operations, query, caller="SERVICE_AUTOMATION")
    assert [(request.operation, request.task_id) for request, _ in calls] == [
        ("PORTFOLIO_READBACK", task_id)
    ] * 2
    assert [kwargs for _, kwargs in calls] == [{}, {"caller": "SERVICE_AUTOMATION"}]
    with pytest.raises(LocalWebError, match=r"workbench\.query_field_unknown"):
        read_workbench_portfolio(operations, {**query, "unknown": ["1"]})
    assert len(calls) == 2


def test_failed_verification_leaves_foreground_readable_and_worker_wakeable(monkeypatch):
    task_id = uuid4()
    operations = _operations({"active": _active(task_id)})
    operations.application = None
    refusal = {"status": "REFUSED", "failure_code": "artifact_tampered"}
    operations.execute = lambda request: refusal
    entered, repaired = Event(), Event()
    calls = []

    def read(_owner, _query, *, caller):
        calls.append(caller)
        if len(calls) == 1:
            entered.set()
            raise ValueError("synthetic_invalid_archive")
        repaired.set()
        return {"status": "READ"}

    prewarm = PortfolioForwardPrewarm(operations, read)
    prewarm.start()
    prewarm.wake()
    try:
        assert entered.wait(5)
        deadline = monotonic() + 5
        while prewarm.last_error_code is None and monotonic() < deadline:
            repaired.wait(0.01)
        assert prewarm.last_error_code == "workspace_maintenance.background_cycle_failed"
        assert read_workbench_portfolio(operations, {"task_id": [str(task_id)]}) is refusal
        prewarm.wake()
        assert repaired.wait(5)
    finally:
        assert prewarm.close()
    assert prewarm.last_error_code is None


def test_service_authority_admits_only_retained_forward_reads(live, monkeypatch):
    """Exercise the real operation authority before synthetic retained read ports."""
    operations = live.operations
    assert operations._activations is None and operations._experiments is None
    assert operations.activations is not None
    assert operations._experiments is None
    before = tuple(live.session.task_control_registry.tasks())
    calls = []

    def absent(code):
        return {
            "status": "REFUSED",
            "failure_code": code,
            "detail": "The retained artifact is absent in this synthetic workspace.",
            "next_requests": {"workspace": {"operation": "WORKSPACE_SHOW"}},
        }

    def report(_owner, result_hash, portfolio_session):
        calls.append(("REPORT", result_hash, portfolio_session))
        return absent("portfolio_research.result_not_found")

    def experiment(_owner, request, *, caller, agent_execution):
        calls.append((request.operation, request.task_id, caller))
        return absent("task_control.task_not_found")

    def update(_owner, task_id):
        calls.append(("PORTFOLIO_UPDATE_READBACK", task_id))
        return absent("portfolio_update.artifact_missing")

    monkeypatch.setattr(type(operations), "report", report)
    monkeypatch.setattr(type(operations.experiments), "operate", experiment)
    monkeypatch.setattr(type(operations.updates), "readback", update)
    monkeypatch.setattr(
        "alphalattice.control.product_host.composition.committee.floor_of",
        lambda _store, task: calls.append(("COMMITTEE", task)),
    )
    task_id = uuid4()
    requests = (
        PortfolioResearchOperationRequest(operation="REPORT", result_hash="a" * 64),
        PortfolioResearchOperationRequest(operation="EXPERIMENT_READBACK", task_id=task_id),
        PortfolioResearchOperationRequest(operation="PORTFOLIO_UPDATE_READBACK", task_id=task_id),
    )
    for request, code in zip(
        requests,
        (
            "portfolio_research.result_not_found",
            "task_control.task_not_found",
            "portfolio_update.artifact_missing",
        ),
        strict=True,
    ):
        answer = operations.execute(request, caller="SERVICE_AUTOMATION")
        assert answer["status"] == "REFUSED" and answer["failure_code"] == code
    assert calls == [
        ("REPORT", "a" * 64, None),
        ("EXPERIMENT_READBACK", task_id, "SERVICE_AUTOMATION"),
        ("PORTFOLIO_UPDATE_READBACK", task_id),
    ]
    refused = r"research_update\.automation_operation_not_admitted"
    for request in (
        PortfolioResearchOperationRequest(operation="RUN", spec={}),
        PortfolioResearchOperationRequest(operation="STRATEGY_ACTIVATE", task_id=task_id),
        PortfolioResearchOperationRequest(
            operation="PORTFOLIO_UPDATE_RUN", update_plan_hash="b" * 64
        ),
        PortfolioResearchOperationRequest(operation="DATA_UPDATE_RUN", update_plan_hash="b" * 64),
    ):
        with pytest.raises(ValueError, match=refused):
            operations.execute(request, caller="SERVICE_AUTOMATION")
    # Every operation the product has: these are admitted by name, and any other is refused.
    admitted = {
        "EXPERIMENT_READBACK",
        "PORTFOLIO_READBACK",
        "PORTFOLIO_UPDATE_READBACK",
        "REPORT",
        "RESEARCH_UPDATE_PLAN",
        "RESEARCH_UPDATE_READBACK",
        "RESEARCH_UPDATE_RUN",
    }
    every = get_args(PortfolioResearchOperation.__value__)
    assert admitted < {*every}
    for operation in every:
        stands = operation in admitted
        with nullcontext() if stands else pytest.raises(ValueError, match=refused):
            require_service_operation(operation, "SERVICE_AUTOMATION")
    assert len(calls) == 3
    assert tuple(live.session.task_control_registry.tasks()) == before


def test_returned_refusal_is_a_failed_prewarm_cycle():
    task_id = uuid4()
    operations = _operations({"active": _active(task_id)})
    operations.application = None
    entered = Event()

    def execute(request, *, caller):
        assert request.operation == "PORTFOLIO_READBACK" and request.task_id == task_id
        assert caller == "SERVICE_AUTOMATION"
        entered.set()
        return {"status": "REFUSED", "failure_code": "portfolio_update.artifact_missing"}

    operations.execute = execute
    prewarm = PortfolioForwardPrewarm(operations, read_workbench_portfolio)
    prewarm.start()
    prewarm.wake()
    try:
        assert entered.wait(5)
        deadline = monotonic() + 5
        while prewarm.last_error_code is None and monotonic() < deadline:
            Event().wait(0.01)
        assert prewarm.last_error_code == "workspace_maintenance.background_cycle_failed"
    finally:
        assert prewarm.close()
