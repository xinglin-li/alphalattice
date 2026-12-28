"""The Host owns complete profile reads; the CLI bounds only their display."""

import inspect
import json
import threading
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import DEFAULT, Mock
from uuid import UUID, uuid4

import pytest

from alphalattice.control.observation_runtime.log_reads import LogObservations
from alphalattice.control.product_host.composition.local_web_session import LocalPortfolioWebSession
from alphalattice.control.product_host.publication.goals import session_work_declaration
from alphalattice.control.task_control.queue import write_queue_setting
from alphalattice.control.task_control.runner import TaskHeartbeatReader
from alphalattice.control.task_control.timing import record_stage_spans, stage_spans_path
from alphalattice.control.workspace_runtime.verified_facts import FILE_FACTS, FILE_TRUST
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    RequestProvenance,
)
from alphalattice.interface.local_application.client import LocalResearchClient
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest,
)
from alphalattice.kernel import clock as clocks
from alphalattice.kernel.clock import ReplayClock
from tests.portfolio_strategy_lab.cli_support import _cli
from tests.workspace_task_runner.task_control_support import task_contract

NOW = datetime.fromisoformat("2026-09-15T00:00:00+00:00")


def _profile_scene(live, monkeypatch, kind, namespace, stages=1, close=True, existing_goal=None):
    clock = live.clock
    correlation = clock.correlation if isinstance(clock.correlation, dict) else {}
    start = datetime.fromisoformat(correlation["replay_anchor"]) if correlation else NOW
    phase_start = datetime.fromisoformat(correlation["system_anchor"]) if correlation else start
    clock.return_value = start
    runtime = live.workspace / "runtime" / namespace / "checkpoints.sqlite"
    monkeypatch.setattr(live.operations, "heartbeats", TaskHeartbeatReader(runtime))
    client = LocalResearchClient(live.workspace)
    goal = (
        existing_goal
        or client.request(
            {
                "operation": "GOAL_OPEN",
                "goal_declaration": session_work_declaration("PLAN", "codex")
                | dict(kind=kind, objective=namespace),
                "change_reason": "Register fixture",
            }
        )["goal_id"]
    )
    registry = live.session.task_control_registry
    envelope, research, plan = task_contract(salt=namespace)
    task = registry.admit(
        input_envelope=envelope, goal=research, plan=plan, observed_at=start
    ).record
    token = REQUEST_PROVENANCE.set(RequestProvenance(goal_id=goal))
    try:
        span = live.activity.entered(
            PortfolioResearchOperationRequest(
                operation="EXPERIMENT_RUN", experiment_plan_hash="a" * 64
            ),
            caller="HUMAN",
        )
        clock.return_value = start + timedelta(seconds=5)
        live.activity.returned(span, {"status": "DONE", "task_id": str(task.task_id)})
    finally:
        REQUEST_PROVENANCE.reset(token)
    for stage in range(stages):
        execution = uuid4()
        for phase, t, wall in (("execute", 2, 5), ("verify", 8, 2)):
            record_stage_spans(
                runtime,
                task_id=task.task_id,
                execution_id=execution,
                stage_id=f"stage-{stage}",
                phase=phase,
                clock=clock,
                readout={
                    "started_at": (phase_start + timedelta(seconds=t)).isoformat(),
                    "wall_seconds": wall,
                },
            )
    clock.return_value = start + timedelta(seconds=12)
    if close:
        client.request(
            {"operation": "GOAL_ABANDON", "goal_id": goal, "change_reason": "End fixture"}
        )
    return client, goal, registry, runtime


def _correlated_clock(anchor, system, quantized=False):
    clock = Mock(return_value=anchor)
    offset = [0.0]

    def elapsed():
        return (clock.return_value - anchor).total_seconds()

    replay = ReplayClock(
        anchor,
        ticks=lambda: (elapsed() // (1 / 64)) * (1 / 64) if quantized else elapsed(),
        wall=lambda: system + timedelta(seconds=elapsed() + offset[0]),
    )
    offset[0] = 1 / 1024 if quantized else 0
    clock.wall_offset = offset
    clock.reference, clock.correlation = replay.reference, replay.correlation
    clock.phase_metadata = replay.phase_metadata
    return clock


@pytest.mark.parametrize("fault", [None, "missing", "drift", "quantized", "physical_drift"])
@pytest.mark.parametrize("terminal", ["GOAL_ABANDON", "GOAL_SUBMIT"])
@pytest.mark.parametrize(
    "live",
    [pytest.param(_correlated_clock(NOW, NOW + timedelta(days=30)), id="a-month-ahead")],
    indirect=True,
)
def test_profile_aligns_two_hosts_without_charging_the_scripted_date_jump(
    live, monkeypatch, fault, terminal
):
    """Served terminal returns bound both closures despite later refused traffic or clock faults."""
    system = NOW + timedelta(days=30)
    client, goal, _, _ = _profile_scene(live, monkeypatch, "OPERATIONS", "portfolio", close=False)
    active = client.request({"operation": "GOAL_PROFILE", "goal_id": goal})
    assert active["window"]["end"] == (system + timedelta(seconds=12)).isoformat()
    live.stop()
    if fault in {"quantized", "physical_drift"}:
        monkeypatch.setattr(
            clocks, "get_clock_info", lambda _: Mock(resolution=1 / 64), raising=False
        )
    clock = _correlated_clock(
        NOW + timedelta(days=7), system + timedelta(seconds=60), quantized=fault == "quantized"
    )
    if fault == "physical_drift":
        clock.wall_offset[0] = 1
    if fault == "missing":
        clock.reference = "missing-clock"
        clock.phase_metadata = lambda: {"clock_ref": clock.reference, "clock_drift": False}
    if fault == "drift":
        clock.phase_metadata = lambda: {"clock_ref": clock.reference, "clock_drift": True}
    second = LocalPortfolioWebSession(
        workspace=live.workspace,
        workspace_manifest=live.workspace_manifest,
        resolver=live.resolver,
        clock=clock,
    )
    second.start()
    try:
        client, _, _, _ = _profile_scene(
            second, monkeypatch, "OPERATIONS", "portfolio", close=False, existing_goal=goal
        )
        closing = {"operation": terminal, "goal_id": goal}
        if terminal == "GOAL_ABANDON":
            closing["change_reason"] = "End fixture"
        else:
            closing["goal_submission"] = {
                "outcome": "NOT_ACHIEVED",
                "summary": "Clock fixture kept no scientific publication",
                "criteria": [dict(criterion_id="recorded", answer="NOT_ASSESSED", note="Fixture")],
            }
        closed = client.request(closing)
        assert closed["status"] == ("COMPLETE" if terminal == "GOAL_SUBMIT" else "GOAL_SAVED")
        result = client.request({"operation": "GOAL_PROFILE", "goal_id": goal})
        assert result == client.request({"operation": "GOAL_PROFILE", "goal_id": goal})
        (live.workspace.parent / "clock-profile.json").write_text(
            json.dumps(result), encoding="utf-8"
        )
        if fault in {"missing", "drift", "physical_drift"}:
            code = "CLOCK_MAPPING_MISSING" if fault == "missing" else "CLOCK_MAPPING_DRIFT"
            assert code in {g["code"] for g in result["gaps"]}
            assert result["coverage"]["status"] == "PARTIAL"
        else:
            assert "CLOCK_MAPPING_DRIFT" not in {g["code"] for g in result["gaps"]}
            assert result["window"]["start"] == system.isoformat()
            assert result["window"]["end"] == (system + timedelta(seconds=72)).isoformat()
            assert result["window"]["source"] == "GOAL_TERMINAL_RETURN"
            assert "CLOCK_WINDOW_UNOBSERVED" not in {g["code"] for g in result["gaps"]}
            assert result["coverage"]["host_seconds"] == 18
            assert result["coverage"]["phase_seconds"] == 14
            assert result["clock_domains"] == ["UTC"]
            if fault == "quantized":
                assert clock.correlation.get("resolution_seconds") == dict(
                    time=1 / 64, monotonic=1 / 64
                )
            clock.return_value += timedelta(seconds=20)
            assert client.request(closing)["status"] == "REFUSED"
            assert second.operations.goals.store.head(UUID(goal)).goal_hash == closed["goal_hash"]
            later = client.request({"operation": "GOAL_PROFILE", "goal_id": goal})
            assert later["window"] == result["window"]
    finally:
        second.stop()


def _stored(workspace: Path) -> dict[Path, bytes]:
    """Every stored input, without the two journals of files already verified: a read of a file
    that has stood long enough adds its line there."""
    kept = {workspace / FILE_FACTS, workspace / FILE_TRUST}
    return {p: p.read_bytes() for p in workspace.rglob("*.json*") if p not in kept}


@pytest.mark.parametrize("kind,namespace", [("FIRST_USE", "research"), ("RESEARCH", "portfolio")])
@pytest.mark.parametrize("clock_declared", [True, False])
@pytest.mark.parametrize("live", [Mock(return_value=NOW)], indirect=True, ids=["now"])
def test_host_profile_scopes_unions_reads_once_and_writes_nothing(
    live, monkeypatch, kind, namespace, clock_declared
):
    """A served read scopes the history and phase owner once and preserves every stored input."""
    live.clock.clock_domain = "UTC" if clock_declared else None
    default_clock = (
        inspect.signature(LocalPortfolioWebSession.from_workspace).parameters["clock"].default
    )
    assert clocks.clock_metadata(default_clock).get("clock_domain") == "UTC"
    write_queue_setting(
        live.workspace / "runtime", 2, chosen_by="HUMAN", chosen_at=NOW, field="tasks_waiting"
    )
    client, goal, registry, runtime = _profile_scene(live, monkeypatch, kind, namespace)
    _profile_scene(live, monkeypatch, "OPERATIONS", "foreign")
    monkeypatch.setattr(live.operations, "heartbeats", TaskHeartbeatReader(runtime, runtime))
    log = live.activity._reads
    assert log is not None
    before_bytes = _stored(live.workspace)
    before = log.head_ordinal(), registry.tasks()
    calls, original = [], LogObservations.observations_after

    def page(self, cursor, *, limit):
        calls.append(cursor.ordinal)
        return original(self, cursor, limit=1)

    monkeypatch.setattr(LogObservations, "observations_after", page)
    from alphalattice.control.product_host.composition import workspace_activity

    reads, reader = [], workspace_activity.read_stage_spans

    def phases(path, task, **kwargs):
        reads.append((path, task))
        return reader(path, task, **kwargs)

    monkeypatch.setattr(workspace_activity, "read_stage_spans", phases)

    def read():
        return client.request({"operation": "GOAL_PROFILE", "goal_id": goal})

    answer = read()
    assert answer["status"] == "GOAL_PROFILE", answer
    assert {
        k: answer["coverage"][k]
        for k in ("host_seconds", "rpc_seconds", "phase_seconds", "unattributed_seconds")
    } == {"host_seconds": 9, "rpc_seconds": 5, "phase_seconds": 7, "unattributed_seconds": 3}
    assert len(reads) == 1 and reads[0][0] == runtime
    assert calls[0] == 0 and calls == sorted(set(calls))
    assert answer == read()
    assert before == (log.head_ordinal(), registry.tasks())
    assert before_bytes == _stored(live.workspace)
    assert "UNPAIRED_RPC" not in {gap["code"] for gap in answer["gaps"]}
    assert (
        "CLOCK_DOMAINS_UNALIGNED" in {gap["code"] for gap in answer["gaps"]}
    ) is not clock_declared
    assert answer["cache_counts"]["status"] == "UNOBSERVED" and "critical_path" not in answer
    assert all(v["en"] != v["zh-CN"] for v in answer["labels"].values())
    assert not answer.keys() & {"ask_now", "person_questions"}


@pytest.mark.parametrize(
    "live", [pytest.param(Mock(return_value=NOW), id="fixed-clock")], indirect=True
)
def test_active_profile_window_keeps_background_work_after_the_last_rpc(live, monkeypatch):
    """The read snapshot includes kept background phases after the last synchronous return:
    one clock read of its own, counted on its thread; the open Host's workers share the clock."""
    _, goal, _, _ = _profile_scene(live, monkeypatch, "OPERATIONS", "portfolio", close=False)
    held = live.operations.goals.store.head(UUID(goal))
    readers: list[int] = []
    monkeypatch.setattr(
        live.clock, "side_effect", lambda: readers.append(threading.get_ident()) or DEFAULT
    )
    answer = live.activity.goal_profile(held, live.operations.heartbeats.runtime_paths)
    assert readers.count(threading.get_ident()) == 1
    assert answer["window"]["end"] == (NOW + timedelta(seconds=12)).isoformat()
    assert answer["window"]["source"] == "HOST_READ_SNAPSHOT"
    assert answer["coverage"]["host_seconds"] == 9


@pytest.mark.parametrize("language", ["en", "zh"])
@pytest.mark.parametrize("fault", ["stages", "unreadable"])
@pytest.mark.parametrize("live", [Mock(return_value=NOW)], indirect=True, ids=["fixed-host-clock"])
def test_cli_profile_bounds_stdout_but_keeps_complete_output(
    live, monkeypatch, tmp_path, language, fault
):
    """Many stages survive the complete answer file even when stdout becomes a bounded pointer."""
    client, goal, registry, runtime = _profile_scene(
        live, monkeypatch, "OPERATIONS", "portfolio", stages=150
    )
    if fault == "unreadable":
        path = stage_spans_path(runtime, registry.tasks()[0].task_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{\n" * 1000, encoding="utf-8")
    complete = client.request({"operation": "GOAL_PROFILE", "goal_id": goal})
    saved = tmp_path / "profile.json"
    code, body, stdout = _cli(
        live.workspace, "--lang", language, "goal", "profile", goal, "--output", str(saved)
    )
    assert code == 0, body
    output = json.loads(saved.read_text(encoding="utf-8"))
    for field in ("stages", "gaps", "coverage", "labels", "stdout_hint"):
        assert output[field] == complete[field]
    assert len(output["stages"]) == (150 if fault == "stages" else 0)
    assert len(stdout.encode("utf-8")) <= 32768 < len(saved.read_bytes())
    locale = "zh-CN" if language == "zh" else "en"
    assert body["full_response"] == complete["stdout_hint"][locale]
    (tmp_path / "profile-receipt.json").write_text(
        json.dumps(
            {
                "language": language,
                "fault": fault,
                "stdout_bytes": len(stdout.encode("utf-8")),
                "saved_bytes": saved.stat().st_size,
                "stages": len(output["stages"]),
                "gaps": len(output["gaps"]),
            }
        ),
        encoding="utf-8",
    )


@pytest.mark.parametrize("live", [Mock(return_value=NOW)], indirect=True)
def test_terminal_profile_window_ignores_later_refused_traffic(live, monkeypatch):
    """A refused request after closure cannot extend the terminal revision's window."""
    client, goal, _, _ = _profile_scene(live, monkeypatch, "OPERATIONS", "portfolio")
    held = live.operations.goals.store.head(UUID(goal))
    before = live.activity.goal_profile(held, live.operations.heartbeats.runtime_paths)
    live.clock.return_value = NOW + timedelta(seconds=20)
    denied = client.request(
        {"operation": "GOAL_ABANDON", "goal_id": goal, "change_reason": "Later refused traffic"}
    )
    assert denied["status"] == "REFUSED"
    assert live.operations.goals.store.head(UUID(goal)).goal_hash == held.goal_hash
    after = live.activity.goal_profile(held, live.operations.heartbeats.runtime_paths)
    assert after["window"] == before["window"]
