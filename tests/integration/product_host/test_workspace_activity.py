"""Card 31: product operations become visible activity, proved against the real Host.

The Host tests boot the actual composition (workspace session, dispatcher,
observation ledger, loopback HTTP) and drives it the way a person or Codex does:
through the maintained CLI and the same routes the workbench reads. The synthetic
Portfolio resolver stands in for numerical work. The receipt-only test exercises
the public observer without admitting or running a scientific Task.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest

from alphalattice.control.observation_runtime.adapters import safe_observation_draft
from alphalattice.control.observation_runtime.contracts import (
    ObservationAuthority,
    ObservationRetentionClass,
)
from alphalattice.control.observation_runtime.log_reads import ObservationStorageError
from alphalattice.control.observation_runtime.policy import (
    EXTERNAL_ACTIVITY_FIELDS,
    EXTERNAL_ACTIVITY_MAX_INLINE_BYTES,
    EXTERNAL_ACTIVITY_SCHEMA,
    ObservationSchemaPolicy,
    default_observation_policies,
)
from alphalattice.control.product_host.composition import native_usage_reader as usage_module
from alphalattice.control.product_host.composition.local_web_session import LocalPortfolioWebSession
from alphalattice.control.product_host.composition.workspace_activity import WorkspaceActivity
from alphalattice.control.task_control.contracts import TaskLifecycle
from alphalattice.control.workspace_runtime.mutation_gate import (
    WorkspaceMutationGate,
    background_task,
    gate_subject,
)
from alphalattice.foundation.data_layer import history
from alphalattice.interface.local_application.activity import (
    OBSERVED_OPERATIONS,
    READ_OPERATIONS,
    RECORDS_ITSELF,
    ActivityReadQuery,
    opens_goal,
)
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    RequestProvenance,
    refusal_words,
)
from alphalattice.interface.local_application.client import LocalResearchClient
from alphalattice.interface.local_application.failure_codes import FAILURE_DETAIL_WITHHELD
from alphalattice.interface.local_application.native_bridge import BINDING_NAME
from alphalattice.interface.local_application.native_bridge import (
    CHILD_USAGE_BINDING_UNVERIFIED as UNVERIFIED,
)
from alphalattice.interface.local_application.native_setup import declare_project, unbind_session
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchRequestDocument,
)
from alphalattice.interface.local_application.questions import person_question
from alphalattice.interface.local_application.request_offers import join, shell
from tests._support.identity_fixtures import fixture_digest
from tests.portfolio_strategy_lab.host_requests import _json, _request
from tests.portfolio_strategy_lab.local_web_support import _cli
from tests.workspace_task_runner.task_control_support import task_log

pytestmark = pytest.mark.usefixtures("native_host_services")

UNKNOWN_ID = "01a1e448-0000-0000-0000-000000000000"  # an event id's shape no event has
SHAPED_ID, OTHER_ID = UNKNOWN_ID.replace("0", "a"), UNKNOWN_ID.replace("0", "b")


@pytest.mark.proves("composition.wake_submission_and_shutdown_are_serial")
def test_a_wake_submission_and_shutdown_share_the_same_boundary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exercise the activity's pool boundary while a close starts inside submission."""
    from alphalattice.control.product_host.composition import workspace_activity

    closing = threading.Event()
    lock = threading.Lock()
    events: list[str] = []

    class ObservedLock:
        def __enter__(self) -> None:
            if threading.current_thread() is closer:
                closing.set()
            lock.acquire()

        def __exit__(self, *_: object) -> None:
            lock.release()

    class WakeWork:
        def submit(self, *_: object) -> None:
            closer.start()
            assert closing.wait(timeout=5)
            events.append("submitted")

        def close(self, *, cancel_pending: bool) -> None:
            assert not cancel_pending
            events.append("closed")
            closing.set()

    monkeypatch.setattr(workspace_activity, "Lock", ObservedLock, raising=False)
    monkeypatch.setattr(
        workspace_activity,
        "execution_port",
        lambda: SimpleNamespace(open_threads=lambda *_args, **_kwargs: WakeWork()),
    )
    activity = WorkspaceActivity(tmp_path, "wake-workspace", WorkspaceMutationGate(), "wake-host")
    closer = threading.Thread(target=activity.close)
    activity.attach(
        dispatcher=SimpleNamespace(),
        registry=SimpleNamespace(interrupt_wakes=lambda **_: (), started=lambda: None),
        artifacts=None,
    )
    try:
        activity.replay_wakes()
    finally:
        closer.join(timeout=5)
    assert not closer.is_alive()
    activity.replay_wakes()
    assert events == ["submitted", "closed"]


@pytest.mark.proves("composition.the_feed_says_how_long_a_task_has_run")
def test_the_feed_says_how_long_a_running_task_has_run_and_nothing_of_one_whose_clock_stopped(
    tmp_path: Path, recording_history: str
) -> None:
    """A page draws the time from the Host's clock as of the read, never from its own."""
    now, ids = datetime(2026, 12, 24, 16, tzinfo=UTC), [uuid4() for _ in range(3)]
    states = (
        (TaskLifecycle.RUNNING, 125),
        (TaskLifecycle.SUCCEEDED, 125),
        (TaskLifecycle.QUEUED, None),
    )
    rows = [
        SimpleNamespace(
            task_id=task_id,
            task_kind="research_experiment",
            lifecycle=lifecycle,
            goal_summary="",
            current_stage=None,
            verified_stage_count=1,
            total_stage_count=2,
            running_since=None if since is None else now - timedelta(seconds=since),
            last_activity_at=now - timedelta(seconds=5),
            cancel_available=False,
            cancel_pending=False,
            queued_next_task_id=None,
            latest_failure_code=None,
            task_record_hash="blake3:0",
        )
        for task_id, (lifecycle, since) in zip(ids, states, strict=True)
    ]
    activity = WorkspaceActivity(tmp_path, recording_history, WorkspaceMutationGate(), "timed")
    activity.attach(
        dispatcher=SimpleNamespace(
            masked=lambda row: row,
            failure=lambda _task_id: None,
            clock=lambda: now,
            observer_failures=0,
            last_observer_failure=None,
        ),
        registry=SimpleNamespace(
            projection_collection=lambda _ids: SimpleNamespace(
                projections=rows, refused_task_ids=()
            ),
            wake_registrations=lambda _task_id: (),
            interrupt_wakes=lambda **_: (),
            started=lambda: None,
        ),
        artifacts=None,
    )
    try:
        tasks = activity.read(ActivityReadQuery(watch=tuple(ids)))["tasks"]
        assert [tasks[str(task_id)]["running_seconds"] for task_id in ids] == [125.0, None, None]
    finally:
        activity.close()


@pytest.mark.proves("composition.observation_writes_do_not_wait_for_workspace_mutations")
@pytest.mark.parametrize("foreground", [False, True], ids=["background", "foreground-pair"])
def test_observation_entry_and_refusal_do_not_wait_for_workspace_mutations(
    tmp_path: Path, recording_history: str, foreground: bool
) -> None:
    """The Host can record a busy refusal while another workspace mutation is held."""
    gate = WorkspaceMutationGate()
    activity = WorkspaceActivity(tmp_path, recording_history, gate, "held-gate")
    request = PortfolioResearchRequestDocument(
        operation="AGENT_ANSWER_SUBMIT",
        bundle_directory=str(tmp_path / "bundle"),
        agent_answer={"text": "A bounded interpretation.", "references": []},
    ).to_operation_request()
    finished = threading.Event()
    errors: list[BaseException] = []

    def record() -> None:
        try:
            activity.entered(request, caller="EXTERNAL_AUTOMATION")
            activity.refused(
                request.operation, "workspace.mutation_busy", caller="EXTERNAL_AUTOMATION"
            )
        except BaseException as error:
            errors.append(error)
        finally:
            finished.set()

    with gate.hold():
        worker = threading.Thread(target=record)
        worker.start()
        completed_while_held = finished.wait(3)
    worker.join(timeout=5)
    try:
        assert completed_while_held and not errors
        assert activity.read(ActivityReadQuery())["items"][0]["payload"]["phase"] == "REQUESTED"
        counts = activity.refusals(days=1)["refusals"]
        assert counts[0]["failure_code"] == "workspace.mutation_busy"
        operations = (
            {"EVIDENCE_REFRESH": None, "RESEARCH_UPDATE_PLAN": None}
            if foreground
            else {"WAITING_TASK": "waiting-task"}
        )
        acquired: list[str] = []

        def wait_for_writer(operation: str, task_id: str | None) -> None:
            scope = gate_subject if foreground else background_task
            with scope(operation, task_id), gate.hold():
                acquired.append(operation)

        waiters = [
            threading.Thread(target=wait_for_writer, args=(operation, task_id))
            for operation, task_id in operations.items()
        ]
        try:
            with gate_subject("REAL_WRITER", "holder-task"), gate.hold():
                for waiter in waiters:
                    waiter.start()
                for _ in range(100):
                    writer = activity.recent().get("workspace_writer")
                    if writer and len(writer["waiters"]) == len(waiters):
                        break
                    threading.Event().wait(0.01)
                assert writer is not None
                assert writer["holder"]["operation"] == "REAL_WRITER"
                assert writer["holder"]["task_id"] == "holder-task"
                assert gate.has_waiters()
                assert {row["operation"]: row["task_id"] for row in writer["waiters"]} == operations
                assert activity.read(ActivityReadQuery())["workspace_writer"]["waiters"]
                assert not acquired
        finally:
            for waiter in waiters:
                waiter.join(timeout=5)
        assert sorted(acquired) == sorted(operations)
        assert not any(waiter.is_alive() for waiter in waiters)
        assert not gate.has_waiters()
        assert "workspace_writer" not in activity.recent()
    finally:
        activity.close()


@pytest.mark.parametrize("question_code", [None, "unregistered", "network.daily_updates"])
def test_answer_receipt_preserves_sealed_refs_without_creating_a_scientific_task(
    live, tmp_path, monkeypatch, question_code
):
    observer = live.activity
    request = PortfolioResearchRequestDocument(
        operation="AGENT_ANSWER_SUBMIT",
        bundle_directory=str(tmp_path / "bundle"),
        agent_answer={"text": "A bounded interpretation.", "references": []},
    ).to_operation_request()
    span = observer.entered(request, caller="EXTERNAL_AUTOMATION")
    assert span is not None
    observer.returned(
        span,
        {
            "answer_reference": fixture_digest("sealed answer"),
            "bundle_reference": fixture_digest("sealed bundle"),
            "text": "Owner prose is not retained in operation receipts.",
        },
    )
    page = observer.read(ActivityReadQuery())
    requested, returned = page["items"]
    assert requested["payload"]["phase"] == "REQUESTED"
    assert returned["payload"]["phase"] == "RETURNED"
    assert returned["payload"]["subject"] == {
        "answer_reference": fixture_digest("sealed answer"),
        "bundle_reference": fixture_digest("sealed bundle"),
    }
    assert returned["payload"].get("status") is None
    assert returned["task_id"] is None
    assert page["tasks"] == {}
    assert "Owner prose" not in json.dumps(page)
    # Words are a catalog projection, never added to the sealed observation payload.
    question = person_question("network.workspace_access")
    for index, proposed in enumerate(([question], [{"code": "unregistered"}], "foreign")):
        observer.returned(span, {"person_questions": proposed})
        page = observer.read(ActivityReadQuery())
        assert len(page["items"]) == index + 3 and not page["items"][-1].get("person_questions")
    request = PortfolioResearchRequestDocument(
        operation="NETWORK_ACCESS_SET", network_enabled=True
    ).to_operation_request()
    span = observer.entered(request, caller="EXTERNAL_AUTOMATION")
    assert span is not None
    observer.returned(span, {"person_questions": [question]})
    row = observer.read(ActivityReadQuery())["items"][-1]
    projected = row["person_questions"][0]
    assert (projected["words"], projected["words_zh"]) == (
        question["words"],
        question["words_zh"],
    )
    assert question["words"] not in json.dumps(row["payload"])
    monkeypatch.setattr(
        "alphalattice.interface.local_application.activity.person_question",
        lambda code: {
            **person_question(code),
            "catalog_hash": fixture_digest("changed question catalog"),
        },
    )
    changed = observer.read(ActivityReadQuery())["items"][-1]
    assert changed["payload"] == row["payload"]
    assert not changed["person_questions"][0]["catalog_available"]
    assert "words" not in changed["person_questions"][0]
    before = _json(live, "/api/activity")["cursor"]
    payload = {"network_enabled": False}
    if question_code is not None:
        payload["person_confirmation"] = {
            "question": "Unused metadata",
            "words": "Unused answer",
            "decision_hash": fixture_digest("unused network decision"),
            "question_code": question_code,
        }
    answer = _json(live, "/api/workspace/network", method="POST", payload=payload)
    assert answer["status"] == "NETWORK_ACCESS"
    page = _json(live, "/api/activity?after=" + before)
    rows = [r for r in page["items"] if r["payload"].get("operation") == "NETWORK_ACCESS_SET"]
    assert [r["payload"]["phase"] for r in rows] == ["REQUESTED", "RETURNED"]
    assert {r["payload"]["caller"] for r in rows} == {"HUMAN"}
    question = rows[-1]["person_questions"][0]
    assert (question["code"], question["state"]) == ("network.workspace_access", "ANSWERED")
    assert "decision_hash" not in question["references"]
    assert (page["observer"]["status"], page["observer"]["missing_observations"]) == ("OK", 0)
    if question_code is None:
        _assert_calls_of_one_trace(observer, request)


@pytest.mark.proves("composition.records_map_to_spans_and_log_records")
def test_selected_session_product_facts_share_its_span_and_paging(live, tmp_path, monkeypatch):
    """Session receipts share its span and paging, independently of the feed tail; the history
    holds the operation as one span, started then ended, a return with no start as its own ended
    span, and each agent event as a fact; a refusal is counted from its fact."""
    log = history.data_root() / "machine" / "log.sqlite"
    with closing(sqlite3.connect(log)) as con:
        (before,) = con.execute("SELECT coalesce(max(seq), 0) FROM event").fetchone()
    observer = live.activity
    monkeypatch.setattr(observer, "clock", lambda: datetime(2026, 9, 14, 12, 0, 1, tzinfo=UTC))
    client = LocalResearchClient(live.workspace)
    request = PortfolioResearchRequestDocument(
        operation="AGENT_ANSWER_SUBMIT",
        bundle_directory=str(tmp_path),
        agent_answer={"text": "Fixture answer", "references": []},
    ).to_operation_request()
    private_detail = "/synthetic/private-activity-detail"
    returns = (
        ("task_control.task_not_found", "task_control.task_not_found", "NOT_FOUND"),
        (
            "local_web.serving_host_unverified",
            "local_web.serving_host_unverified",
            "FAILED_PRECONDITION",
        ),
        ("legacy.unregistered_refusal", "legacy.unregistered_refusal", None),
        (f"task_control.task_not_found: {private_detail}", FAILURE_DETAIL_WITHHELD, "INTERNAL"),
        (None, None, None),
    )
    token = REQUEST_PROVENANCE.set(RequestProvenance(vendor="codex", session="session-a"))
    try:
        client.publish_event(_event(0, subject={"native_session_id": "session-a"}))
        span = observer.entered(request, caller="EXTERNAL_AUTOMATION")
        observer.returned(span, {"status": "REFUSED", "failure_code": returns[0][0]})
        usage = {"native_session_id": "session-a", "input_tokens": "5", "cache_read_tokens": "3"}
        client.publish_event(_event(2, subject=usage))
        page = _json(live, "/api/activity/external?native_session_id=session-a&limit=2")
        assert page["epoch"] == client.activity(limit=1)["epoch"] and page["more"]
        assert len(page["items"]) == len(page["product_items"]) == 1
        older = client.read_external(native_session_id="session-a", before=page["oldest"])
        assert not older["more"] and older["oldest"] < page["oldest"]
        assert {i["payload"]["phase"] for i in page["product_items"] + older["product_items"]} == {
            "REQUESTED",
            "RETURNED",
        }
        monkeypatch.setattr(observer, "clock", lambda: datetime(2026, 9, 14, 12, 0, 3, tzinfo=UTC))
        for supplied, _, _ in returns[1:]:
            observer.returned(
                span,
                {
                    "status": "REFUSED" if supplied else "ACCEPTED",
                    "failure_code": supplied,
                    "message": private_detail,
                },
            )
        product = client.read_external(native_session_id="session-a")["product_items"]
        assert len(product) == 1 + len(returns)
        assert client.read_external(native_session_id="session-b")["product_items"] == []
        observer.refused("AGENT_ANSWER_SUBMIT", "local_web.fixture_refusal", caller="HUMAN")
        rollup = observer.refusals(days=1)
        (refusal,) = rollup["refusals"]
        assert (refusal["count"], refusal["vendor"]) == (1, "codex")
        history.flush()
        persisted = (
            "SELECT seq, CAST(attrs AS BLOB) FROM event"
            " WHERE seq > ? AND type = 'product.operation' ORDER BY seq"
        )
        with closing(sqlite3.connect(log)) as con:
            saved = con.execute(persisted, (before,)).fetchall()
            start = min(item["ordinal"] for item in product)
            activity = client.activity(after=f"{page['epoch']}:{start}", limit=2)
            records = activity["items"]
            assert activity["more"] and len(records) == 2
            assert activity["cursor"] == f"{page['epoch']}:{records[-1]['ordinal']}"
            continuation = client.activity(after=activity["cursor"], limit=50)
            assert not continuation["more"]
            records += continuation["items"]
            returned = [item for item in records if item["payload"].get("phase") == "RETURNED"]
            assert len(records) == len(returns) + 1  # one external event shares the page
            for item, (_, code, category) in zip(returned, returns, strict=True):
                assert item["payload"].get("failure_code") == code
                assert item["payload"]["subject"]["agent_session"] == "session-a"
                assert private_detail not in json.dumps(item)
                if category is None:
                    assert "error_info" not in item
                else:
                    assert item.get("error_info", {}).get("reason") == code
                    assert item["error_info"]["category"] == category
                    assert item["error_info"]["field_violations"] == []
            assert len(saved) == 1 + len(returns)
            assert all(b'"error_info"' not in attrs for _, attrs in saved)
            assert con.execute(persisted, (before,)).fetchall() == saved
        assert observer.refusals(days=1) == rollup
    finally:
        REQUEST_PROVENANCE.reset(token)
    history.close_history()  # commits the Host's batch
    with closing(sqlite3.connect(log)) as con:
        traced = con.execute(
            "SELECT e.type, e.phase, e.actor_id, t.text, e.attrs FROM event e"
            " LEFT JOIN event_text t USING (seq)"
            " WHERE e.seq > ? AND e.type IN ('product.operation', 'agent.activity')"
            " ORDER BY e.seq",
            (before,),
        ).fetchall()
    fact = ("agent.activity", None, "codex-adapter", _event(0)["summary"])
    phases = ("started",) + ("completed",) * len(returns)
    operation = [("product.operation", phase, "host", None) for phase in phases]
    assert [row[:4] for row in traced] == [fact, *operation[:2], fact, *operation[2:]]
    genai = {"gen_ai.conversation.id": "session-a", "gen_ai.usage.cache_read.input_tokens": 3}
    assert json.loads(traced[3][4]).items() >= (genai | {"gen_ai.usage.input_tokens": 8}).items()


def _two_bound(tmp_path, monkeypatch, receipts):
    """Two Sessions bound to one workspace, each read from `receipts` in binding order."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    projects = [tmp_path / "a-project", usage_module.autobind_root(workspace)]

    def bind(project, **changes):
        document = (
            dict(
                session_id=project.name,
                host="codex",
                workspace=str(workspace),
                roles=["alphalattice_cro"],
            )
            | changes
        )
        declare_project(project, document["host"])
        (project / ".codex").mkdir(exist_ok=True)
        (project / ".codex" / BINDING_NAME).write_text(json.dumps(document), encoding="utf-8")

    for project in projects:
        bind(project)
    elapsed = [0.0]
    monkeypatch.setattr(usage_module, "monotonic", lambda: elapsed[0], raising=False)
    operations = SimpleNamespace(
        workspace_session=SimpleNamespace(workspace=workspace),
        workspace_manifest=SimpleNamespace(workspace_id="fixture-workspace"),
        dispatcher=SimpleNamespace(clock=lambda: datetime(2026, 10, 11, tzinfo=UTC)),
        native_projects=projects,
        usage_filed={},
        goals=SimpleNamespace(attributed_goal=lambda _: None),
    )

    def read(project, binding, **kwargs):
        assert kwargs["workspace_id"] == "fixture-workspace"
        receipt = receipts[projects.index(project)]
        if isinstance(receipt, Exception):
            raise receipt
        return receipt

    monkeypatch.setattr(usage_module, "read_session_usage", read)
    return workspace, projects, usage_module.NativeUsageReader(operations), elapsed, bind


@pytest.mark.proves("composition.workspace_binding_usage_unknown")
def test_a_complete_native_binding_does_not_hide_another_bindings_pending_read(
    tmp_path, monkeypatch
):
    """One complete binding never erases another binding's pending usage progress."""
    progress = {"read_through": 4, "total_bytes": 12, "bytes_read": 4, "rescan": False}
    pending = {"status": "PARTIAL", "reason": "native_bridge.usage_catching_up", **progress}
    receipts = [pending, {"status": "DELIVERED"}]
    workspace, projects, reader, elapsed, bind = _two_bound(tmp_path, monkeypatch, receipts)
    assert [row["status"] for row in reader.read()["sessions"]] == ["PARTIAL", "DELIVERED"]
    healthy = dict(status="OBSERVING", reason=None)
    expected_sessions = {
        "codex:" + projects[0].name: healthy | dict(reason=pending["reason"], **progress),
        "codex:" + projects[1].name: healthy,
    }
    expected = dict(
        status="OBSERVING", reason=pending["reason"], **progress, sessions=expected_sessions
    )
    assert reader.state() == expected
    assert reader.state()["sessions"]["codex:" + projects[1].name] == healthy
    assert [row["status"] for row in reader.read()["sessions"]] == ["RECENT", "RECENT"]
    assert reader.state() == expected
    receipts[:] = {"status": "DELIVERED"}, {"status": "DELIVERED"}
    elapsed[0] += 10
    assert [row["status"] for row in reader.read()["sessions"]] == ["DELIVERED", "DELIVERED"]
    for project in projects:
        bind(project, session_id="shared-session")
    receipts[:] = pending, pending
    elapsed[0] += 10
    reader.read()
    receipts[:] = {"status": "DELIVERED"}, {"status": "DELIVERED"}
    elapsed[0] += 10
    assert [row["status"] for row in reader.read()["sessions"]] == ["DELIVERED", "RECENT"]
    assert reader.state()["reason"] is None
    for project in projects:
        bind(project)
    failed = dict(status="UNAVAILABLE", reason="activity.observer_failed")
    lost = dict(status="UNAVAILABLE", reason="native_bridge.lead_usage_read_failed")
    for first, second, first_own, second_own in (
        (pending, failed, expected_sessions["codex:" + projects[0].name], failed),
        (RuntimeError("unavailable"), {"status": "DELIVERED"}, lost, healthy),
    ):
        receipts[:] = first, second
        elapsed[0] += 10
        reader.read()
        assert reader.state() == dict(
            status="UNAVAILABLE",
            reason=second.get("reason", lost["reason"]),
            sessions={
                "codex:" + projects[0].name: first_own,
                "codex:" + projects[1].name: second_own,
            },
        )
    for project, host in zip(projects, ("codex", "claude-code"), strict=True):
        bind(project, session_id="collision", host=host)
    receipts[:] = pending, {"status": "SKIPPED", "reason": "native_bridge.usage_disabled"}
    reader.read()
    assert reader.state()["sessions"] == {
        "codex:collision": expected_sessions["codex:" + projects[0].name],
        "claude-code:collision": {"status": "OFF", "reason": None},
    }
    assert reader.state()["status"] == "OBSERVING"

    bind(projects[0], usage="OFF")
    bind(projects[1])
    admitted = []
    monkeypatch.setattr(
        "alphalattice.foundation.data_layer.history.receive_agent_telemetry",
        lambda rows: admitted.extend(rows) or len(rows),
    )
    sample = {
        "vendor": "codex",
        "conversation_id": projects[0].name,
        "session_id": None,
        "agent_id": None,
        "parent_agent_id": None,
    }
    with pytest.raises(usage_module.NativeBridgeError, match=r"native_bridge\.usage_disabled"):
        reader.receive([sample])
    assert admitted == []
    assert reader.receive([sample | {"conversation_id": projects[1].name}]) == 1
    assert len(admitted) == 1
    reader.read()
    assert set(reader.state()["sessions"]) == {"codex:" + projects[1].name}
    for project in projects:
        bind(project, usage="OFF")
    reader.read()
    assert reader.state() == {"status": "OFF", "reason": None, "sessions": {}}
    for project in projects:
        unbind_session(project, session_id=project.name, host="codex")
    reader.read()
    assert reader.state() == {"status": "NOT_BOUND", "reason": None, "sessions": {}}
    # A damaged workspace-owned binding cannot be reported as no binding or hide a good one.
    reader.operations.native_projects = [projects[0]]
    bind(projects[0])
    broken = projects[1] / ".codex" / BINDING_NAME
    broken.write_text("{", encoding="utf-8")
    elapsed[0] += 10
    partial = reader.read()
    assert (
        partial["status"] == "UNAVAILABLE" and partial["reason"] == "native_bridge.binding_invalid"
    )
    assert [row["host"] for row in partial["sessions"]] == ["codex"]
    assert reader.state()["status"] == "UNAVAILABLE"
    unbind_session(projects[0], session_id=projects[0].name, host="codex")
    absent = reader.read()
    assert absent == {
        "status": "UNAVAILABLE",
        "reason": "native_bridge.binding_invalid",
        "sessions": [],
    }
    broken.unlink()
    bind(projects[1])
    project_binding = projects[0] / ".codex" / BINDING_NAME
    project_binding.write_text("{", encoding="utf-8")
    elapsed[0] += 10
    partial = reader.read()
    assert (
        partial["status"] == "UNAVAILABLE" and partial["reason"] == "native_bridge.binding_invalid"
    )
    assert [row["host"] for row in partial["sessions"]] == ["codex"]
    unbind_session(projects[1], session_id=projects[1].name, host="codex")
    project_binding.unlink()
    assert reader.read()["status"] == "NOT_BOUND"
    cache = workspace / "runtime/native-usage"
    cache.mkdir(parents=True)
    (cache / "orphan.lock").touch()
    monkeypatch.setattr(usage_module, "usage_reading", lambda _: False)
    assert reader.read() == {"status": "OFF", "sessions": []}
    # Retired scanner checkpoints are not read or allocated; old derived files belong to
    # the storage owner's normal collection, not to the telemetry read path.
    assert (cache / "orphan.lock").exists()
    with pytest.raises(usage_module.NativeBridgeError, match=r"native_bridge\.usage_disabled"):
        reader.receive([sample])
    assert len(admitted) == 1


@pytest.mark.proves("observation_runtime.usage_recording_exposes_only_safe_health")
@pytest.mark.parametrize("status", ["NOT_BOUND", "OFF", "OBSERVING", "STOPPED", "UNAVAILABLE"])
def test_native_usage_callback_exposes_only_owner_status_and_safe_reason(
    tmp_path, status, recording_history
):
    """Usage health exposes no callback identity, native path, content or supplied prose."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    calls = []
    progress = (
        {"read_through": 4, "total_bytes": 12, "bytes_read": 4, "rescan": False}
        if status == "OBSERVING"
        else {}
    )

    participants = [
        dict(agent_id=f"unknown-{i}", status="UNAVAILABLE", reason=UNVERIFIED) for i in range(101)
    ]
    sample = usage_module.own_standing(
        dict(status="PARTIAL", reason=UNVERIFIED, participants=participants)
    )
    assert sample == dict(
        status="OBSERVING",
        reason=None,
        unverified=[f"unknown-{i}" for i in range(8)],
        unverified_count=101,
    )

    def usage_state():
        calls.append("read")
        return {
            **sample,
            "unverified": [p["agent_id"] for p in participants],
            "status": status,
            "reason": "activity.observer_failed",
            "session_id": "PRIVATE-NATIVE-SESSION",
            "path": "C:/PRIVATE-NATIVE-SESSION/rollout.jsonl",
            "conversation": "PRIVATE-NATIVE-CONVERSATION",
            "detail": "PRIVATE-CALLBACK-DETAIL",
            "next_action": "PRIVATE-CALLBACK-ACTION",
            **progress,
        }

    observer = WorkspaceActivity(
        workspace=workspace,
        workspace_id=recording_history,
        gate=WorkspaceMutationGate(),
        instance="synthetic-usage-state",
        native_usage_state=usage_state,
    )
    try:
        state = observer.observer_state()
        assert calls == ["read"]
        usage = state["native_usage"]
        assert usage["status"] == status and usage["reason"] == "activity.observer_failed"
        assert (
            set(usage)
            <= {
                "status",
                "reason",
                "detail",
                "next_action",
                "unverified",
                "unverified_count",
                "unverified_detail",
            }
            | progress.keys()
        )
        assert usage["unverified"] == sample["unverified"] and usage["unverified_count"] == 101
        assert {key: usage.get(key) for key in progress} == progress
        words = refusal_words("activity.observer_failed")
        for field in ("detail", "next_action"):
            if field in usage:
                assert usage[field] == words[field]
        assert "PRIVATE-" not in json.dumps(state)
        assert state["status"] == state["recording"] == "OK"
        assert state["missing_observations"] == state["appends"] == 0
        if progress:
            progress.update(read_through=True, total_bytes=-1, bytes_read=1.5, rescan=0)
            assert not progress.keys() & observer.observer_state()["native_usage"].keys()
    finally:
        observer.close()


@pytest.mark.proves("observation_runtime.usage_recording_exposes_only_safe_health")
@pytest.mark.parametrize(
    "status,reason,expected_reason",
    [
        ("INVENTED_READY", None, None),
        ("OBSERVING", "PRIVATE-CALLBACK-REASON", "activity.failure_detail_withheld"),
    ],
)
def test_native_usage_callback_refuses_unknown_status_or_untyped_reason(
    tmp_path, status, reason, expected_reason, recording_history
):
    """Unknown states and arbitrary reasons cannot become owner health or private text."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    observer = WorkspaceActivity(
        workspace=workspace,
        workspace_id=recording_history,
        gate=WorkspaceMutationGate(),
        instance="synthetic-usage-state",
        native_usage_state=lambda: {"status": status, "reason": reason},
    )
    try:
        state = observer.observer_state()
        usage = state["native_usage"]
        assert usage["status"] == ("UNAVAILABLE" if status == "INVENTED_READY" else status)
        assert usage["reason"] == expected_reason
        assert "INVENTED_READY" not in json.dumps(state)
        assert "PRIVATE-CALLBACK-REASON" not in json.dumps(state)
        assert state["status"] == state["recording"] == "OK"
        assert state["missing_observations"] == 0
    finally:
        observer.close()


@pytest.mark.proves("observation_runtime.usage_recording_exposes_only_safe_health")
@pytest.mark.untyped_failure
def test_native_usage_callback_failure_is_isolated_from_recording_health(
    tmp_path, recording_history
):
    """A failed health read reveals its safe code without changing recording or counters."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    def failed_state():
        raise RuntimeError("PRIVATE-NATIVE-CALLBACK-EXCEPTION")

    observer = WorkspaceActivity(
        workspace=workspace,
        workspace_id=recording_history,
        gate=WorkspaceMutationGate(),
        instance="synthetic-usage-state",
        native_usage_state=failed_state,
    )
    try:
        for _ in range(2):
            state = observer.observer_state()
            assert state["native_usage"]["status"] == "UNAVAILABLE"
            assert state["native_usage"]["reason"] == "activity.observer_failed"
            assert state["status"] == state["recording"] == "OK"
            assert state["missing_observations"] == state["appends"] == 0
            assert "PRIVATE-NATIVE-CALLBACK-EXCEPTION" not in json.dumps(state)
    finally:
        observer.close()


@pytest.mark.proves("composition.records_map_to_spans_and_log_records")
def test_the_spans_an_operations_own_thread_closes_ride_on_its_return(live, monkeypatch):
    """Where an operation spent its time (its own thread's spans, largest first) is its RETURNED
    record's, so a slow request names its parts."""
    from contextlib import contextmanager

    from alphalattice.capabilities.domain_contracts.spans import span
    from alphalattice.control.product_host.composition import portfolio_operations_dispatch

    proved = portfolio_operations_dispatch.edge_proof

    @contextmanager
    def measured(operation: str) -> Any:
        with proved(operation), span("network", "probe"):
            time.sleep(0.01)
            yield

    monkeypatch.setattr(portfolio_operations_dispatch, "edge_proof", measured)
    _cli(live, "cpu-budget", "set", "--cores", "2")  # a write: a read records no operation
    (returned,) = _items(_json(live, "/api/activity"), operation="CPU_BUDGET_SET", phase="RETURNED")
    (row,) = [row for row in returned["payload"]["spans"] if row["detail"] == "probe"]
    assert (row["category"], row["detail"], row["count"]) == ("network", "probe", 1)
    assert row["inclusive_seconds"] >= 0.01 and "origin" not in row


def _items(page: dict[str, Any], **where: object) -> list[dict[str, Any]]:
    rows = []
    for item in page["items"]:
        payload = item.get("payload") or {}
        facts = {**payload, "schema_kind": item["schema_kind"]}
        if all(facts.get(key) == value for key, value in where.items()):
            rows.append(item)
    return rows


def _event(sequence: int, **overrides: object) -> dict[str, Any]:
    document: dict[str, Any] = {
        "event_kind": "NATIVE_TURN_STARTED",
        "producer_id": "codex-adapter",
        "producer_session": "session-a",
        "producer_sequence": sequence,
        "occurred_at": datetime(2026, 9, 14, 12, 0, sequence, tzinfo=UTC).isoformat(),
        "summary": "Main PM asked the Analyst for a bounded factor screen.",
        "subject": {},
    }
    document.update(overrides)
    return document


@pytest.mark.parametrize("character", ("x", "中", "😀"), ids=("ascii", "cjk", "astral"))
def test_full_external_document_fits_ledger_and_preserves_old_retries(live, character):
    client = LocalResearchClient(live.workspace)
    old = _event(0)
    first = client.publish_event(old)
    assert first["status"] == "APPENDED"
    document = _event(
        1,
        event_kind="A" * 64,
        producer_id="p" * 64,
        producer_session="s" * 64,
        producer_sequence=2**63 - 1,
        summary=character * 4000,
        subject={f"s{index:02d}" + "k" * 61: character * 200 for index in range(16)},
        correlation_ids=[character * 128 for _ in range(8)],
    )
    admitted = client.publish_event(document)
    assert admitted["status"] == "APPENDED" and admitted["summary_truncated"] is True
    assert client.publish_event(document)["status"] == "REUSED_EXACT"
    stored = _json(live, "/api/activity/external")["items"]
    assert len(stored) == 2
    narrow, widest = stored
    original_policy = ObservationSchemaPolicy(
        EXTERNAL_ACTIVITY_SCHEMA, 1, EXTERNAL_ACTIVITY_FIELDS, max_inline_bytes=4096
    )
    assert default_observation_policies().policy(EXTERNAL_ACTIVITY_SCHEMA, 1).policy_hash == (
        original_policy.policy_hash
    )
    assert widest["payload"]["summary"] == character * 500
    assert widest["payload"]["subject"] == document["subject"]
    size = len(json.dumps(widest["payload"], sort_keys=True, separators=(",", ":")).encode())
    assert size <= EXTERNAL_ACTIVITY_MAX_INLINE_BYTES
    # The read projection does not expose transport policy versions. Check the
    # public adapter that builds the ledger draft without changing the payload.
    for item, expected_version in ((narrow, 1), (widest, 1 if size <= 4096 else 2)):
        draft = safe_observation_draft(
            policies=default_observation_policies(),
            schema_kind=EXTERNAL_ACTIVITY_SCHEMA,
            occurred_at=datetime.now(UTC),
            source_kind="EXTERNAL_CLIENT",
            source_id="test-source",
            source_sequence=0,
            payload=item["payload"],
            authority=ObservationAuthority.AGENT_PROPOSAL,
            retention_class=ObservationRetentionClass.TRANSIENT_OPERATIONAL,
        )
        assert draft.schema_version == expected_version
        if expected_version == 1:
            assert draft.policy_hash == original_policy.policy_hash
    replay = client.publish_event(old)
    assert replay["status"] == "REUSED_EXACT"
    assert replay["observation_id"] == first["observation_id"]
    for changes, fields in (
        ({"producer_sequence": 2**63}, [["producer_sequence"]]),
        ({"subject": {"s": character * 201}}, [[]]),
        ({"summary": character * 4001}, [["summary"]]),
    ):
        refused = client.publish_event({**document, **changes})
        assert refused["status"] == "REFUSED"
        assert refused["failure_code"] == "activity.event_invalid"
        assert refused["fields"] == fields
    assert len(_json(live, "/api/activity/external")["items"]) == 2


def _assert_calls_of_one_trace(observer, request) -> None:
    trace = uuid4().hex
    cases = (("network show", "workspace"), ("task show", "task_id"))
    for command, field in cases:
        span = uuid4().hex[:16]
        now = int(datetime.now(UTC).timestamp() * 1_000_000)
        history.call(
            (trace, span, None),
            now,
            {"command": command, "call_inputs": json.dumps({"values": {}, "left_out": [field]})},
            caller=None,
            ended=(now + 1, 0),
        )
        with history.step(
            "host.request",
            {"traceparent": f"00-{trace}-{span}-01"},
            operation="NETWORK_ACCESS_SET",
            route="POST /api/workspace/network",
        ):
            recorded = observer.entered(request, caller="EXTERNAL_AUTOMATION")
            observer.returned(recorded, {"status": "OK"})
    history.flush()
    page = observer.read(ActivityReadQuery())
    returned = [
        row
        for row in page["items"]
        if row.get("trace_id") == trace and row["payload"]["phase"] == "RETURNED"
    ]
    assert [
        (call.get("command"), call.get("inputs", {}).get("left_out"))
        for row in returned
        for call in [page["calls"].get(row.get("call_key"), {})]
    ] == [(command, [field]) for command, field in cases]


def test_every_operation_in_the_vocabulary_is_classified_once() -> None:
    """A new operation must be placed deliberately: recorded activity or a read."""

    from alphalattice.interface.local_application.activity import OBSERVED_READ_OPERATIONS
    from alphalattice.interface.local_application.operations import OPERATIONS

    vocabulary = frozenset(OPERATIONS)
    assert (
        READ_OPERATIONS & OBSERVED_OPERATIONS
        == OBSERVED_READ_OPERATIONS
        == {"EXPERIMENT_DELIVERY_EXPORT", "EXPERIENCE_READ", "ANALYST_READS"}
    )
    assert not opens_goal(
        "EXPERIMENT_DELIVERY_EXPORT", RequestProvenance(vendor="codex", session="session")
    )
    parts = (READ_OPERATIONS - OBSERVED_READ_OPERATIONS, OBSERVED_OPERATIONS, RECORDS_ITSELF)
    assert sum(len(part) for part in parts) == len(frozenset().union(*parts))
    assert vocabulary == frozenset().union(*parts)
    assert {"PLAN", "RUN", "EXPERIMENT_PLAN", "EXPERIMENT_RUN", "CANCEL"} <= OBSERVED_OPERATIONS
    assert {"STATUS", "TASKS", "RESULTS", "REPORT", "EXPERIMENT_READBACK"} <= READ_OPERATIONS


def test_every_refusal_is_counted_by_operation_code_caller_and_vendor_and_nothing_else(
    live: LocalPortfolioWebSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every refusal is counted by operation code caller and vendor and nothing else."""

    session = "00000000-0000-4000-8000-000000000001"
    unknown = "00000000-0000-4000-8000-000000000000"
    malformed = tmp_path / "malformed.yaml"
    malformed.write_text("operation: STATUS\ntask_id: not-a-task\n", encoding="utf-8")
    spec = tmp_path / "spec.yaml"
    spec.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", session)
    for _ in range(2):
        code, refused = _cli(live, "task", "show", unknown)
        assert code == 2 and refused["failure_code"] == "task_control.task_not_found", refused
    code, invalid = _cli(live, "request", "--file", str(malformed))
    assert code != 0 and invalid["failure_code"] == "local_client.request_invalid", invalid
    code, _planned = _cli(live, "strategy-book", "preview", "--file", str(spec))
    assert code == 0  # an answer that is no refusal counts nothing
    code, counted = _cli(live, "activity", "refusals", "--days", "7")
    assert code == 0, counted
    data = counted["data"]
    assert data["status"] == "ACTIVITY_REFUSALS" and data["days"] == 7
    rows = {(row["operation"], row["failure_code"]): row for row in data["refusals"]}
    assert set(rows) == {
        ("STATUS", "task_control.task_not_found"),
        ("STATUS", "local_client.request_invalid"),
    }
    status = rows[("STATUS", "task_control.task_not_found")]
    assert status["count"] == 2 and data["total"] == 3
    assert status["caller"] == "EXTERNAL_AUTOMATION" and status["vendor"] == "claude-code"
    assert set(status) == {
        "day",
        "operation",
        "failure_code",
        "caller",
        "vendor",
        "count",
        "first_at",
        "last_at",
    }
    assert data["refusals"][0] == status  # the most frequent first
    # The counts keep no session; the envelope's context names the caller's own (CG4).
    assert session not in json.dumps(data) and unknown not in json.dumps(data)
    code, refused = _cli(live, "activity", "refusals", "--days", "0")
    assert code != 0  # a window outside 1 to 3660 days is refused at its field


def test_a_malformed_agent_session_or_goal_is_refused_at_the_boundary() -> None:
    """requirement (OP13): the provenance headers are read at the Host's boundary and a
    malformed one is refused by name, never recorded as someone's session."""

    from alphalattice.interface.local_application.cli_contract import (
        AGENT_SESSION_HEADER,
        AGENT_VENDOR_HEADER,
        GOAL_HEADER,
        agent_provenance_headers,
        request_provenance,
    )

    assert request_provenance({}) is None
    goal = str(uuid4())
    read = request_provenance(agent_provenance_headers({"CODEX_THREAD_ID": "t-1"}, goal))
    assert read is not None and (read.vendor, read.session, read.goal_id) == ("codex", "t-1", goal)
    session = "local_web.agent_session_invalid"
    for headers, code in (
        ({AGENT_VENDOR_HEADER: "codex"}, session),
        ({AGENT_VENDOR_HEADER: "other", AGENT_SESSION_HEADER: "s"}, session),
        ({AGENT_VENDOR_HEADER: "codex", AGENT_SESSION_HEADER: "a b"}, session),
        ({GOAL_HEADER: "not-a-goal"}, "local_web.goal_header_invalid"),
    ):
        with pytest.raises(ValueError, match=code):
            request_provenance(headers)
    assert agent_provenance_headers({"CLAUDE_CODE_SESSION_ID": "a", "CODEX_THREAD_ID": "b"}) == {}


def test_external_events_carry_the_boundary_assigned_trust_and_refuse_spoofing(
    live: LocalPortfolioWebSession, tmp_path: Path
) -> None:
    client = LocalResearchClient(live.workspace)
    before = _json(live, "/api/activity")["cursor"]

    first = client.publish_event(_event(0))
    assert first["status"] == "APPENDED" and first["authority"] == "AGENT_PROPOSAL"
    assert first["source_id"] == "codex-adapter:session-a" and first["task_verified"] is False
    replay = client.publish_event(_event(0))
    assert replay["status"] == "REUSED_EXACT"
    assert replay["observation_id"] == first["observation_id"]
    collision = client.publish_event(_event(0, summary="a different claim, same sequence"))
    assert collision["status"] == "REFUSED"
    assert collision["failure_code"] == "observation.source_sequence_collision"

    page = _json(live, f"/api/activity?after={before}")
    (declared,) = page["items"]
    assert declared["schema_kind"] == "ExternalActivityObserved"
    assert declared["source_kind"] == "EXTERNAL_CLIENT"
    assert declared["authority"] == "AGENT_PROPOSAL"  # assigned here, not by the client
    assert declared["payload"]["event_kind"] == "NATIVE_TURN_STARTED"
    assert declared["payload"]["summary_truncated"] is False
    assert declared["task_id"] is None
    assert not declared.get("person_questions")  # External claims never become Host questions.

    # The document cannot name its own trust, caller or source.
    for field in ("authority", "caller", "source_kind", "claim_level"):
        spoofed = client.publish_event(_event(1, **{field: "HOST_DECISION"}))
        assert spoofed["status"] == "REFUSED"
        assert spoofed["failure_code"] == "activity.event_invalid"
        assert [field] in spoofed["fields"]
    assert client.publish_event(_event(1, event_kind="lower case"))["failure_code"] == (
        "activity.event_invalid"
    )
    secret = client.publish_event(_event(1, subject={"api_key_hint": "x"}))
    assert secret["failure_code"] == "observation.redaction_failed"
    assert client.publish_event(_event(1, summary="x" * 4001))["failure_code"] == (
        "activity.event_invalid"
    )

    # A Task reference is verified against Task Control before it is recorded.
    unknown = client.publish_event(_event(1, subject={"task_id": str(uuid4())}))
    assert (
        unknown["status"] == "REFUSED" and unknown["failure_code"] == "activity.event_task_unknown"
    )
    spec = tmp_path / "spec.yaml"
    spec.write_text("{}", encoding="utf-8")
    task_id = _cli(live, "strategy-book", "run", "--file", str(spec))[1]["data"]["task_id"]
    live.dispatcher.drain_for_tests()  # type: ignore[union-attr]
    long_summary = "word " * 300
    verified = client.publish_event(_event(1, subject={"task_id": task_id}, summary=long_summary))
    assert verified["status"] == "APPENDED" and verified["task_verified"] is True
    assert verified["summary_truncated"] is True
    page = _json(live, f"/api/activity?after={page['cursor']}")
    declared_about_task = _items(page, event_kind="NATIVE_TURN_STARTED")[-1]
    assert declared_about_task["task_id"] == task_id
    assert declared_about_task["run_id"] is None  # declared about a Task, not part of its run
    assert len(declared_about_task["payload"]["summary"]) == 500
    assert declared_about_task["payload"]["task_verified"] is True
    assert page["tasks"][task_id]["lifecycle"] == "SUCCEEDED"

    # The event and the feed are the client's operations, on the external-client route: a
    # browser origin, a session token or a foreign workspace never reach the observer.
    port = live.web.bound_port  # type: ignore[union-attr]
    status, _headers, body = _request(
        live,
        "/api/client/operations",
        method="POST",
        payload={"operation": "EVENT_DECLARE", "event": _event(2)},
        origin=f"http://127.0.0.1:{port}",
    )
    assert status == 403
    assert json.loads(body)["refused"] == "local_web.external_browser_origin_not_admitted"
    status, _headers, body = _request(
        live,
        "/api/client/operations",
        method="POST",
        payload={"operation": "ACTIVITY_LIST"},
        token=None,
        cookie=None,
    )
    assert status == 403 and json.loads(body)["refused"].startswith("local_web.external_")
    foreign = LocalResearchClient(live.workspace)
    foreign.workspace = live.workspace.parent / "another-workspace"
    assert "refused" in foreign.publish_event(_event(2))
    assert _json(live, "/api/activity")["head"] == page["head"]  # nothing was recorded


def test_observer_failure_degrades_visibly_without_failing_or_repeating_work(
    live: LocalPortfolioWebSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from alphalattice.control.product_host.composition import workspace_activity

    activity = live.activity
    assert activity is not None
    healthy_trace = workspace_activity.trace_record

    def broken_trace(*_args: object) -> None:
        raise ObservationStorageError("observation.storage_busy", "fixture: store locked")

    monkeypatch.setattr(workspace_activity, "trace_record", broken_trace)
    spec = tmp_path / "spec.yaml"
    spec.write_text("{}", encoding="utf-8")
    code, sent = _cli(live, "strategy-book", "run", "--file", str(spec))
    assert code == 3 and sent["data"]["disposition"] == "ADMITTED"  # result preserved
    task_id = sent["data"]["task_id"]
    live.dispatcher.drain_for_tests()  # type: ignore[union-attr]
    status = _json(live, f"/api/status?task_id={task_id}")
    assert status["lifecycle"] == "SUCCEEDED" and status["worker_failure"] is None
    assert live.dispatcher.executions == 1  # type: ignore[union-attr]

    page = _json(live, "/api/activity")
    assert page["items"] == []  # nothing could be written
    assert page["observer"]["status"] == "DEGRADED"
    assert page["observer"]["recording"] == "FAILING"
    assert page["observer"]["last_failure_code"] == "observation.storage_busy"
    assert page["observer"]["last_failure_type"] == "ObservationStorageError"
    assert page["observer"]["missing_observations"] >= 3  # requested, returned, command return
    assert page["observer"]["first_failure_at"]
    assert page["observer"]["claim"] == "OBSERVER_STATE_NOT_EXECUTION_STATE"
    assert "fixture: store locked" not in json.dumps(page)  # no failure prose leaves the owner
    assert page["tasks"] == {}
    assert _json(live, f"/api/activity?watch={task_id}")["tasks"][task_id]["lifecycle"] == (
        "SUCCEEDED"
    )

    # An unexpected hook failure stays on the dispatcher, never on the Task.
    monkeypatch.setattr(workspace_activity, "trace_record", healthy_trace)
    monkeypatch.setattr(
        live.dispatcher, "on_command_returned", lambda *_a: (_ for _ in ()).throw(RuntimeError("x"))
    )
    reused = _cli(live, "strategy-book", "run", "--file", str(spec))[1]["data"]
    assert reused["disposition"] == "REUSED_EXACT"  # exact reuse admits no second Task
    other = tmp_path / "other.yaml"
    other.write_text("top_k: 30\n", encoding="utf-8")
    second = _cli(live, "strategy-book", "run", "--file", str(other))[1]["data"]
    assert second["disposition"] == "ADMITTED"
    live.dispatcher.drain_for_tests()  # type: ignore[union-attr]
    status = _json(live, f"/api/status?task_id={second['task_id']}")
    assert status["lifecycle"] == "SUCCEEDED" and status["worker_failure"] is None
    assert live.dispatcher.worker_alive  # type: ignore[union-attr]
    assert live.dispatcher.observer_failures == 1  # type: ignore[union-attr]
    page = _json(live, "/api/activity")
    # A later successful append does not conceal what was lost: the gap stays
    # DEGRADED while current recording is reported healthy again.
    assert page["observer"]["status"] == "DEGRADED"
    assert page["observer"]["recording"] == "OK"
    assert page["observer"]["hook_failures"] == 1
    assert page["observer"]["hook_failure_type"] == "RuntimeError"
    assert page["observer"]["missing_observations"] >= 4
    assert _items(page, operation="RUN", phase="RETURNED", status="ADMITTED")
    assert live.dispatcher.executions == 2  # type: ignore[union-attr]


def test_cursor_reconnect_restart_and_typed_read_refusals(
    live: LocalPortfolioWebSession, tmp_path: Path, read_only_live, capsys, monkeypatch
) -> None:
    from alphalattice.control.product_host.composition import local_web_connection
    from alphalattice.kernel.execution import spawn as execution_spawn
    from tests.portfolio_strategy_lab.local_web_support import serve_conflict

    client = LocalResearchClient(live.workspace)
    for sequence in range(3):
        assert client.publish_event(_event(sequence))["status"] == "APPENDED"
    tail = _json(live, "/api/activity?limit=2")
    assert tail["disposition"] == "TAIL" and tail["more"] and len(tail["items"]) == 2
    assert tail["items"][-1]["payload"]["producer_sequence"] == 2
    epoch = tail["epoch"]
    host = tail["observer"]["host"]
    assert host["instance"] == client.connection.instance and host["pid"] == os.getpid()
    assert datetime.fromisoformat(host["started_at"]).tzinfo is not None
    assert client.activity(limit=1)["observer"]["host"] == host
    original = client.connection
    for change in ({"token": "0" * 32}, {"instance": "f" * 32}, {"url": read_only_live.url}):
        altered = replace(original, **change)
        local_web_connection.publish_client_connection(altered)
        assert serve_conflict(live.workspace, monkeypatch) == 2
        assert (
            json.loads(capsys.readouterr().out)["failure_code"]
            == "local_web.serving_host_unverified"
        )
        assert type(original).read(live.workspace) == altered
    # A workspace recreated at its path: its Host retires the stopped one's record.
    recreated = replace(original, workspace_id="recreated-at-this-path")
    local_web_connection.publish_client_connection(recreated)
    assert type(original).read(live.workspace) == recreated
    local_web_connection.publish_client_connection(original)
    assert serve_conflict(live.workspace, monkeypatch) == 0
    reused = json.loads(capsys.readouterr().out)
    assert reused["host"] == client.activity(limit=1)["observer"]["host"] == host
    assert type(original).read(live.workspace) == original
    assert host["memory"] == execution_spawn.held_memory()  # the serving tree's memory policy

    # A client that missed pages continues from where it stopped, in order, once.
    ordinals = [i["ordinal"] for i in _json(live, "/api/activity?limit=50")["items"]]
    assert len(ordinals) == 3 and ordinals == sorted(ordinals)  # positions, not counts
    early = f"{epoch}:{ordinals[0]}"
    page = _json(live, f"/api/activity?after={early}&limit=1")
    assert page["disposition"] == "CONTINUED" and page["more"]
    assert [i["ordinal"] for i in page["items"]] == ordinals[1:2]
    again = _json(live, f"/api/activity?after={early}&limit=1")
    assert again["items"] == page["items"]  # idempotent: the same cursor, the same rows
    rest = _json(live, f"/api/activity?after={page['cursor']}&limit=50")
    assert [i["ordinal"] for i in rest["items"]] == ordinals[2:] and not rest["more"]

    # A cursor from another store is reset with a fresh tail, not continued.
    reset = _json(live, f"/api/activity?after={'f' * 32}:1")
    assert reset["disposition"] == "RESET" and reset["epoch"] == epoch
    assert [i["ordinal"] for i in reset["items"]] == ordinals
    beyond = _json(live, f"/api/activity?after={epoch}:{ordinals[-1] + 10**6}")
    assert beyond["disposition"] == "RESET"

    for query, code in (
        ("after=not-a-cursor", "activity.cursor_invalid"),
        ("limit=0", "activity.limit_invalid"),
        ("limit=201", "activity.limit_invalid"),
        ("watch=not-a-task", "activity.watch_invalid"),
        ("watch=" + ",".join(str(uuid4()) for _ in range(17)), "activity.watch_invalid"),
        ("cursor=1", "activity.query_field_unknown"),
    ):
        status, _headers, body = _request(live, f"/api/activity?{query}")
        assert status == 400, query
        assert json.loads(body)["refused"] == code

    # A service restart keeps the store: the old cursor continues, new work is
    # attributed to the new launch, and the client connection is re-issued.
    old_instance = client.connection.instance
    live.stop()
    live.start()
    client = LocalResearchClient(live.workspace)
    assert client.connection.instance != old_instance
    resumed = _json(live, f"/api/activity?after={rest['cursor']}")
    assert resumed["observer"]["host"]["instance"] == client.connection.instance
    assert resumed["disposition"] == "CONTINUED" and resumed["items"] == []
    assert resumed["epoch"] == epoch
    spec = tmp_path / "spec.yaml"
    spec.write_text("{}", encoding="utf-8")
    assert _cli(live, "strategy-book", "preview", "--file", str(spec))[0] == 0
    after_restart = _json(live, f"/api/activity?after={rest['cursor']}")
    sources = {item["source_id"] for item in after_restart["items"]}
    assert sources == {f"local-web:{client.connection.instance}"}
    assert client.activity(after=rest["cursor"])["items"] == after_restart["items"]
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.setenv("CODEX_THREAD_ID", "reuse-control")
    if os.name == "nt":
        assert serve_conflict(live.workspace, monkeypatch) == 2
        refused = json.loads(capsys.readouterr().out)
        assert refused["failure_code"] == "local_web.host_start_in_agent_sandbox"
        assert refused["next_action"] == "SERVE_WITH_THE_MCP_TOOL"
        assert type(original).read(live.workspace) == client.connection
        monkeypatch.delenv("CODEX_THREAD_ID")
        monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "reuse-control")
    assert serve_conflict(live.workspace, monkeypatch) == 0
    offered = json.loads(capsys.readouterr().out)
    assert "workbench" not in offered
    assert client.connection.token not in json.dumps(offered)
    link = client.workbench_link()["workbench"]["launch_url"]
    assert link.startswith(client.connection.url)


def test_declared_sessions_are_read_from_their_owner_not_the_feed_tail(
    live: LocalPortfolioWebSession, tmp_path: Path
) -> None:
    """Session exchange paging preserves its latest usage despite a busy feed."""

    client = LocalResearchClient(live.workspace)
    for sequence in range(3):
        session = "session-a" if sequence < 2 else "session-b"
        assert (
            client.publish_event(
                _event(sequence, producer_session=session, subject={"native_session_id": session})
            )["status"]
            == "APPENDED"
        )
    spec = tmp_path / "spec.yaml"
    spec.write_text("{}", encoding="utf-8")
    for _ in range(2):
        assert (
            _cli(live, "strategy-book", "preview", "--file", str(spec))[0] == 0
        )  # product operations after them

    tail = _json(live, "/api/activity?limit=2")
    assert tail["disposition"] == "TAIL" and tail["more"]
    assert {item["schema_kind"] for item in tail["items"]} == {"ProductOperationObserved"}

    declared = _json(live, "/api/activity/external?limit=2")
    assert declared["disposition"] == "TAIL" and declared["epoch"] == tail["epoch"]
    assert declared["more"] and declared["oldest"] == declared["items"][0]["ordinal"]
    assert [i["schema_kind"] for i in declared["items"]] == ["ExternalActivityObserved"] * 2
    assert [i["payload"]["producer_sequence"] for i in declared["items"]] == [1, 2]
    assert [i["payload"]["producer_session"] for i in declared["items"]] == [
        "session-a",
        "session-b",
    ]
    assert "tasks" not in declared  # no Task join: a declared event names its Task as a flag

    older = _json(live, f"/api/activity/external?limit=2&before={declared['oldest']}")
    assert [i["payload"]["producer_sequence"] for i in older["items"]] == [0]
    assert not older["more"] and older["oldest"] == older["items"][0]["ordinal"]
    whole = _json(live, "/api/activity/external")
    assert [i["payload"]["producer_sequence"] for i in whole["items"]] == [0, 1, 2]
    assert "accepted_answer" not in whole
    selected_row = whole["items"][0]
    selected = _json(
        live, f"/api/activity/external?observation_id={selected_row['observation_id']}"
    )
    assert selected["observation_id"] == selected_row["observation_id"]
    assert selected["epoch"] == whole["epoch"]
    assert "items" not in selected and "head" not in selected and "more" not in selected
    assert selected["accepted_answer"]["status"] == "UNAVAILABLE"
    assert selected["accepted_answer"]["reason"] == "activity.accepted_answer_unavailable"
    assert "contribution" not in selected["accepted_answer"]
    missing = _json(live, f"/api/activity/external?observation_id={UNKNOWN_ID}")
    assert missing["observation_id"] == UNKNOWN_ID and "items" not in missing
    assert missing["accepted_answer"]["status"] == "UNAVAILABLE"
    assert missing["accepted_answer"]["reason"] == "activity.accepted_answer_unavailable"
    assert "contribution" not in missing["accepted_answer"]
    assert _json(live, "/api/activity/external")["items"] == whole["items"]

    for sequence in range(3, 208):
        assert (
            client.publish_event(
                _event(
                    3,
                    event_kind="NATIVE_AGENT_USAGE",
                    producer_sequence=sequence,
                    subject={
                        "native_session_id": "session-a",
                        "native_agent_id": "member-a",
                        "model": "test-model",
                        "input_tokens": str(sequence),
                    },
                )
            )["status"]
            == "APPENDED"
        )
    scoped = _json(live, "/api/activity/external?native_session_id=session-a&limit=1")
    assert [i["payload"]["producer_sequence"] for i in scoped["items"]] == [1]
    assert scoped["more"] and scoped["oldest"] == scoped["items"][0]["ordinal"]
    assert [i["payload"]["producer_sequence"] for i in scoped["snapshots"]] == [207]
    owned = client.read_external(native_session_id="session-a")
    assert owned["snapshots"] == scoped["snapshots"] and len(owned["items"]) == 2
    previous = _json(
        live,
        f"/api/activity/external?native_session_id=session-a&limit=1&before={scoped['oldest']}",
    )
    assert [i["payload"]["producer_sequence"] for i in previous["items"]] == [0]
    assert not previous["more"] and previous["snapshots"] == scoped["snapshots"]
    other = _json(live, "/api/activity/external?native_session_id=session-b")
    assert [i["payload"]["producer_sequence"] for i in other["items"]] == [2]
    assert other["snapshots"] == [] and not other["snapshots_more"]
    for sequence in range(208, 709):
        client.publish_event(
            _event(
                3,
                event_kind="NATIVE_AGENT_USAGE",
                producer_sequence=sequence,
                subject={
                    "native_session_id": "session-a",
                    "native_agent_id": "member-a",
                    "model": f"test-model-{sequence}",
                },
            )
        )
    bounded = client.read_external(native_session_id="session-a")
    assert len(bounded["snapshots"]) == 500 and bounded["snapshots_more"]

    for query, code in (
        ("limit=0", "activity.limit_invalid"),
        ("limit=201", "activity.limit_invalid"),
        ("before=0", "activity.cursor_invalid"),
        ("before=x", "activity.cursor_invalid"),
        ("after=1", "activity.query_field_unknown"),
        ("observation_id=x", "activity.observation_id_invalid"),
        (f"observation_id={'A' * 64}", "activity.observation_id_invalid"),
        (f"observation_id={SHAPED_ID}&limit=1", "activity.query_selection_conflict"),
        (f"observation_id={SHAPED_ID}&before=1", "activity.query_selection_conflict"),
        (
            f"observation_id={SHAPED_ID}&native_session_id=session-a",
            "activity.query_selection_conflict",
        ),
        ("native_session_id=%00", "activity.query_parameter_invalid:native_session_id"),
        (f"native_session_id={'x' * 201}", "activity.query_parameter_invalid:native_session_id"),
        (
            f"observation_id={SHAPED_ID}&observation_id={OTHER_ID}",
            "activity.query_parameter_invalid:observation_id",
        ),
    ):
        status, _headers, body = _request(live, f"/api/activity/external?{query}")
        assert status == 400, query
        assert json.loads(body)["refused"] == code
    words = refusal_words("activity.query_parameter_invalid:native_session_id")
    assert "native_session_id" in words["detail"] and words["next_action"]


# It raises an untyped failure on purpose, to prove its text stays out.


def test_artifact_is_verified_through_the_owner_readback_not_the_index(
    live: LocalPortfolioWebSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = live.service
    assert service is not None
    spec = tmp_path / "spec.yaml"
    spec.write_text("{}", encoding="utf-8")
    task_id = _cli(live, "strategy-book", "run", "--file", str(spec))[1]["data"]["task_id"]
    live.dispatcher.drain_for_tests()  # type: ignore[union-attr]
    page = _json(live, "/api/activity?limit=100")
    (artifact,) = _items(page, schema_kind="ArtifactVerificationObserved")
    opened = service.open_result(artifact["payload"]["artifact_hash"])
    assert opened.result_hash == artifact["payload"]["artifact_hash"]
    assert str(service.originating_task(opened.result_hash)) == task_id == artifact["task_id"]

    # An index entry whose artifact cannot be opened records no availability.
    def unreadable(_result_hash: str) -> None:
        raise ValueError("portfolio_ledger.result_unreadable")

    monkeypatch.setattr(service, "open_result", unreadable)
    other = tmp_path / "other.yaml"
    other.write_text("top_k: 30\n", encoding="utf-8")
    cursor = page["cursor"]
    second = _cli(live, "strategy-book", "run", "--file", str(other))[1]["data"]["task_id"]
    live.dispatcher.drain_for_tests()  # type: ignore[union-attr]
    page = _json(live, f"/api/activity?after={cursor}&limit=100")
    assert _items(page, schema_kind="TaskControlTransition")[-1]["task_id"] == second
    assert not _items(page, schema_kind="ArtifactVerificationObserved")
    assert page["tasks"][second]["lifecycle"] == "SUCCEEDED"  # the Task itself is untouched
    assert page["observer"]["status"] == "DEGRADED"
    assert page["observer"]["last_failure_code"] == "activity.artifact_readback_failed"
    assert page["observer"]["last_failure_type"] == "ValueError"


@pytest.mark.proves("product_host.a_sessions_first_try_waits_for_the_persons_directions")
def test_a_sessions_first_try_waits_for_the_persons_directions(
    live: LocalPortfolioWebSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A new Session that opens no goal of its own is handed what the person said in another, and
    nothing runs until it sends the same request again; then its tries run unasked."""
    dispatcher = live.dispatcher
    assert dispatcher is not None
    spec = tmp_path / "spec.yaml"
    spec.write_text("{}", encoding="utf-8")
    run = ("strategy-book", "run", "--file", str(spec))
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "said-in")
    kept = _cli(live, "direction", "keep", "--said", "少碰波动大的")[1]["data"]
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "next")

    code, held = _cli(live, *run)
    assert code != 0 and held["failure_code"] == "goal.directions_first", held
    assert set(held["data"]) >= {"directions", "earlier"}, "what an opening hands over"
    assert held["next_command"].endswith(join(["x", *run], shell(), native=True)[1:]), held
    (told,) = held["data"]["directions"]["standing"]
    assert (told["id"], told["said"]) == (kept["id"][-8:], "少碰波动大的")
    assert _json(live, "/api/tasks")["tasks"] == [], "nothing ran"

    sent = _cli(live, *run)[1]["data"]
    assert sent["disposition"] == "ADMITTED", sent
    dispatcher.drain_for_tests()
    spec.write_text("top_k: 30\n", encoding="utf-8")
    assert _cli(live, *run)[1]["data"]["disposition"] == "ADMITTED"
    dispatcher.drain_for_tests()


def test_a_sessions_task_listing_reads_each_artifact_from_its_owner_a_page_at_a_time(
    live: LocalPortfolioWebSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """requirement: TASKS names an agent session and lists the Tasks it submitted, newest
    first, a page at a time; each row names its submitter, its final state and the artifact its
    owner opens when the listing answers, unavailable when it cannot -- never the feed's."""

    service = live.service
    assert service is not None
    submitted: dict[str, list[str]] = {"c-54": [], "t-54": []}
    budget = ("cpu-budget", "set", "--cores", "auto")  # operational, as `host stop` is
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "c-54")
    assert _cli(live, *budget)[0] == 0  # opens no goal: the first research request does
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID")
    runs = (
        ("CLAUDE_CODE_SESSION_ID", "c-54", "{}"),
        ("CLAUDE_CODE_SESSION_ID", "c-54", "top_k: 30\n"),
        ("CODEX_THREAD_ID", "t-54", "top_k: 20\n"),
    )
    for index, (variable, session, text) in enumerate(runs):
        spec = tmp_path / f"spec-{index}.yaml"
        spec.write_text(text, encoding="utf-8")
        with monkeypatch.context() as m:
            m.setenv(variable, session)
            sent = _cli(live, "strategy-book", "run", "--file", str(spec))[1]["data"]
        assert sent["disposition"] == "ADMITTED", sent
        submitted[session].append(sent["task_id"])
        live.dispatcher.drain_for_tests()  # type: ignore[union-attr]

    page = _json(live, "/api/tasks?agent_session=c-54")
    assert [row["task_id"] for row in page["tasks"]] == submitted["c-54"][::-1]
    assert page["next_cursor"] is None
    # The session's first research request opened the goal its Tasks attach to (AUTOBIND).
    opened = {row["submitted_by"]["goal_id"] for row in page["tasks"]}
    assert len(opened) == 1
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "c-54")
    assert _cli(live, *budget)[0] == 0  # nor is it attributed to the goal the session holds
    goal = _cli(live, "goal", "show", *opened)[1]["data"]
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID")
    assert goal["goal"]["declaration"]["title"] == "Session work: strategy-book run", goal
    assert "CPU_BUDGET_SET" not in {row["message_kind"] for row in goal["record"]["conversation"]}
    # One decision opens a goal: never a committee message, nor a member's request on a thread.
    session = RequestProvenance(vendor="claude-code", session="s")
    assert opens_goal("RESEARCH_UPDATE_PLAN", session) and not opens_goal(
        "COMMITTEE_SUBMIT", session
    )
    assert not opens_goal("AGENT_ANSWER_SUBMIT", session, member=True)
    assert not opens_goal("STORAGE_PLAN", session)  # the machine's disk care, as `host stop` is
    for row in page["tasks"]:
        assert row["submitted_by"]["goal_id"] is not None
        assert (row["submitted_by"]["vendor"], row["submitted_by"]["session"]) == (
            "claude-code",
            "c-54",
        )
        assert row["final_state"] == "SUCCEEDED"
        artifact = row["artifact"]
        assert (artifact["artifact_kind"], artifact["availability"]) == (
            "PortfolioResearchResult",
            "AVAILABLE",
        )
        assert str(service.originating_task(artifact["artifact_hash"])) == row["task_id"]
    code, listed = _cli(live, "task", "list", "--session-id", "t-54")
    assert code == 0 and [row["task_id"] for row in listed["data"]["tasks"]] == submitted["t-54"]
    assert _json(live, "/api/tasks?agent_session=nobody")["tasks"] == []
    whole = _json(live, "/api/tasks")
    assert "next_cursor" not in whole and len(whole["tasks"]) == 3

    # A page at a time, by the cursor the previous page answered.
    first = _json(live, "/api/tasks?agent_session=c-54&history_limit=1")
    assert [row["task_id"] for row in first["tasks"]] == [submitted["c-54"][1]]
    assert first["next_cursor"] == submitted["c-54"][1]
    last = _json(
        live, f"/api/tasks?agent_session=c-54&history_limit=1&history_cursor={first['next_cursor']}"
    )
    assert [row["task_id"] for row in last["tasks"]] == [submitted["c-54"][0]]
    assert last["next_cursor"] is None
    _status, _headers, body = _request(
        live, f"/api/tasks?agent_session=c-54&history_cursor={submitted['t-54'][0]}"
    )
    assert json.loads(body)["failure_code"] == "tasks.cursor_moved_reload"

    # A request by hand has no session: the goal it names still holds the Task, and so its tries.
    spec = tmp_path / "by-hand.yaml"
    spec.write_text("top_k: 40\n", encoding="utf-8")
    ran = _cli(live, "--goal", *opened, "strategy-book", "run", "--file", str(spec))[1]["data"]
    assert ran["disposition"] == "ADMITTED", ran
    dispatcher = live.dispatcher
    assert dispatcher is not None
    dispatcher.drain_for_tests()
    shown = _cli(live, "task", "show", ran["task_id"])[1]["data"]
    assert shown["submitted_by"] == {"vendor": None, "session": None, "goal_id": min(opened)}

    # An artifact its owner cannot open now is unavailable, with the owner's code.
    def unreadable(_result_hash: str) -> None:
        raise ValueError("portfolio_ledger.result_unreadable")

    monkeypatch.setattr(service, "open_result", unreadable)
    (row,) = _json(live, "/api/tasks?agent_session=t-54")["tasks"]
    assert row["final_state"] == "SUCCEEDED"
    assert row["artifact"] == {
        "artifact_kind": "PortfolioResearchResult",
        "artifact_hash": None,
        "availability": "UNAVAILABLE",
        "failure_code": "portfolio_ledger.result_unreadable",
    }

    # A damaged derived projection is rebuilt from its canonical Task. If that exact Task is
    # unreadable too, TASKS and Activity keep their healthy peer and name the unreadable ID
    # without making up lifecycle or progress.

    def damage_projection(task_id: str) -> None:
        with task_log() as connection:
            connection.execute(
                "UPDATE workspace_task_projection SET projection_json = '\"damaged\"'"
                " WHERE task_id = ?",
                [task_id],
            )

    def remove_projection(task_id: str) -> None:
        with task_log() as connection:
            connection.execute("DELETE FROM workspace_task_projection WHERE task_id = ?", [task_id])

    target, peer = submitted["c-54"]
    damage_projection(target)
    rebuilt = _json(live, "/api/tasks?agent_session=c-54")
    assert {row["task_id"] for row in rebuilt["tasks"]} == {target, peer}
    assert not rebuilt.get("refusals")
    assert all(row["final_state"] == "SUCCEEDED" for row in rebuilt["tasks"])

    remove_projection(target)
    remove_projection(peer)
    with task_log() as connection:
        connection.execute(
            "UPDATE task SET record_json = '\"damaged\"' WHERE task_id = ?", [target]
        )

    partial = _json(live, "/api/tasks?agent_session=c-54")
    assert [row["task_id"] for row in partial["tasks"]] == [peer]
    (refusal,) = partial["refusals"]
    assert (refusal["task_id"], refusal["status"], refusal["failure_code"]) == (
        target,
        "REFUSED",
        "task_control.projection_unavailable",
    )
    assert refusal["detail"] and refusal["next_action"]
    assert {route["operation"] for route in refusal["next_requests"].values()} == {
        "WORKSPACE_SHOW",
        "WORKSPACE_BACKUPS",
    }
    assert not {"lifecycle", "current_stage", "verified_stage_count", "total_stage_count"} & set(
        refusal
    )

    activity = _json(live, f"/api/activity?watch={target},{peer}")
    assert activity["tasks"][peer]["lifecycle"] == "SUCCEEDED"
    joined_refusal = activity["tasks"][target]
    assert (joined_refusal["status"], joined_refusal["failure_code"]) == (
        "REFUSED",
        "task_control.projection_unavailable",
    )
    assert joined_refusal["detail"] and joined_refusal["next_action"]
    assert {route["operation"] for route in joined_refusal["next_requests"].values()} == {
        "WORKSPACE_SHOW",
        "WORKSPACE_BACKUPS",
    }
    assert not {"lifecycle", "current_stage", "verified_stage_count", "total_stage_count"} & set(
        joined_refusal
    )


def test_task_and_activity_lists_name_an_unreadable_queue_dependency_without_blaming_a_peer(
    live: LocalPortfolioWebSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A damaged queued head blocks cache reconstruction without assigning it to the peer."""
    from alphalattice.control.task_control.contracts import (
        ResearchGoal,
        ResearchPlan,
        TaskInputEnvelope,
        WorkItemDefinition,
    )

    monkeypatch.setenv("ALPHALATTICE_NETWORK_DISABLED", "1")
    session_id = "queue-authority-peer"
    spec = tmp_path / "queue-authority-peer.yaml"
    spec.write_text("{}", encoding="utf-8")
    with monkeypatch.context() as env:
        env.setenv("CLAUDE_CODE_SESSION_ID", session_id)
        admitted = _cli(live, "strategy-book", "run", "--file", str(spec))[1]["data"]
    peer_id = admitted["task_id"]
    live.dispatcher.drain_for_tests()  # type: ignore[union-attr]

    assert live.session is not None
    registry = live.session.task_control_registry
    envelope = TaskInputEnvelope.create(
        task_kind="factor_research",
        input_schema_id="factor-research.confirmed-mandate",
        payload={"purpose": "queue-authority-refusal-regression"},
    )
    goal = ResearchGoal.create(
        goal_kind="RUN_FACTOR_RESEARCH",
        input_hash=envelope.input_hash,
        deliverable_kind="ResearchDeskFactorInput",
        summary="Hold one queued Task while a peer is read back.",
    )
    plan = ResearchPlan.create(
        goal_hash=goal.goal_hash,
        workflow_definition_hash=fixture_digest("queued Factor workflow"),
        verifier_catalog_hash=fixture_digest("queued Factor verifiers"),
        work_items=(
            WorkItemDefinition.create(
                stage_id="resolve_inputs",
                dependency_ids=(),
                verifier_id="task-control.resolve_inputs",
            ),
        ),
    )
    head = registry.admit(
        input_envelope=envelope,
        goal=goal,
        plan=plan,
        observed_at=live.clock(),
    ).record
    assert head.lifecycle.value == "QUEUED" and str(head.task_id) != peer_id

    with task_log() as connection:
        connection.execute(
            "UPDATE task SET record_json = '\"damaged\"' WHERE task_id = ?",
            [str(head.task_id)],
        )
        connection.execute("DELETE FROM workspace_task_projection WHERE task_id = ?", [peer_id])

    expected_requests = {
        "workspace": {"operation": "WORKSPACE_SHOW"},
        "backups": {"operation": "WORKSPACE_BACKUPS"},
    }

    def assert_queue_refusal(answer: dict[str, Any]) -> None:
        assert answer["status"] == "REFUSED"
        assert answer["failure_code"] == "task_control.database_authority_unreadable"
        assert answer["queue_head_task_id"] == str(head.task_id)
        assert answer["detail"]
        assert answer["next_requests"] == expected_requests
        assert not {
            "task_id",
            "tasks",
            "refusals",
            "lifecycle",
            "current_stage",
            "verified_stage_count",
            "total_stage_count",
        } & set(answer)
        assert peer_id not in json.dumps(answer)

    try:
        code, task_answer = _cli(live, "task", "list", "--session-id", session_id)
        assert code == 2
        assert_queue_refusal(task_answer["data"])

        code, activity_answer = _cli(live, "activity", "list", "--watch", json.dumps([peer_id]))
        assert code == 2
        assert_queue_refusal(activity_answer["data"])
    finally:
        with task_log() as connection:
            connection.execute(
                "UPDATE task SET record_json = ? WHERE task_id = ?",
                [head.model_dump_json(), str(head.task_id)],
            )


@pytest.mark.parametrize(
    "history_available", [True, False], ids=["observation-only", "history-unavailable"]
)
def test_unopenable_activity_store_degrades_observation_not_the_product(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, history_available: bool
) -> None:
    from alphalattice.control.product_host.composition import local_web_session, workspace_activity
    from tests.portfolio_strategy_lab.local_web_support import _manifest, _resolved, _Resolver

    workspace = tmp_path / "workspace"
    runtime = workspace / "runtime"
    runtime.mkdir(parents=True)
    for name in ("observations.sqlite", "observations.sqlite-wal"):  # a 0.2.7 ledger, retired
        (runtime / name).write_bytes(b"0.2.7")
    if history_available:
        from opentelemetry.sdk.trace.export import SpanExportResult

        from alphalattice.foundation.data_layer.spans import LogSpanExporter

        def no_observation(*_args: object, **_kwargs: object) -> None:
            raise ObservationStorageError("observation.storage_busy", "fixture: observer stopped")

        monkeypatch.setattr(workspace_activity, "trace_record", no_observation)
        monkeypatch.setattr(LogSpanExporter, "export", lambda *_: SpanExportResult.FAILURE)
    else:
        monkeypatch.setattr(
            local_web_session.WorkspaceApplicationSession, "open_history", lambda *_, **__: None
        )
        monkeypatch.setattr(local_web_session, "release_history", lambda: None)
        monkeypatch.setattr(history, "recording", lambda: False)
        monkeypatch.setattr(history, "opened_log", lambda: None)
    session = LocalPortfolioWebSession(
        workspace=workspace,
        workspace_manifest=_manifest("qa-degraded"),
        resolver=_Resolver(_resolved()),
    )
    session.start()
    try:
        assert session.activity is not None and session.activity.available is history_available
        assert not list(runtime.glob("observations.sqlite*"))  # set aside, never imported
        kept = sorted(path.name for path in (runtime / "retired-0.2.7").iterdir())
        assert kept == ["observations.sqlite", "observations.sqlite-wal"]
        assert session.activity.store_failure == (
            None if history_available else "activity.storage_unavailable"
        )
        spec = tmp_path / "spec.yaml"
        spec.write_text("{}", encoding="utf-8")
        before = len(session.session.task_control_registry.tasks())
        code, sent = _cli(session, "strategy-book", "run", "--file", str(spec))
        if not history_available:
            assert (
                code != 0 and sent["data"].get("failure_code") == "data_layer.history_unavailable"
            )
            assert len(session.session.task_control_registry.tasks()) == before
            assert not list(
                (workspace / "runtime" / "artifacts" / "portfolio-strategy-lab").rglob("*.json")
            )
            return
        assert code == 3 and sent["data"]["disposition"] == "ADMITTED"
        session.dispatcher.drain_for_tests()  # type: ignore[union-attr]
        task_id = sent["data"]["task_id"]
        assert _json(session, f"/api/status?task_id={task_id}")["lifecycle"] == "SUCCEEDED"
        result_hash = _json(session, "/api/results")["results"][0]["result_hash"]
        assert (
            _json(session, f"/api/report?result_hash={result_hash}")["result_hash"] == result_hash
        )
        page = _json(session, f"/api/activity?watch={task_id}")
        assert page["observer"]["status"] == "DEGRADED"
        assert page["tasks"][task_id]["lifecycle"] == "SUCCEEDED"  # Task truth is still served
        code, cli_page = _cli(session, "activity", "list")
        assert code == 0 and cli_page["data"]["observer"]["status"] == "DEGRADED"
    finally:
        session.stop()
