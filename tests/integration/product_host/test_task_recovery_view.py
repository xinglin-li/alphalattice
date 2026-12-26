"""Card 34: the recovery view of one Task, read from its owners over the real Host.

Every case boots the actual composition and drives it through the routes the
workbench and the CLI use. The synthetic Portfolio resolver stands in for
numerical work; interruption, cancellation and an owner's stop are produced at
the owners' own boundaries (a raising resolution, the cancel route inside the
runner's claim gap, the adapter's BLOCKED disposition), never by editing Task
Control. The view is Guanyin at G0: it explains and names what the owners permit,
and every mutation in these tests goes through the existing CANCEL and RECOVER
operations, bound to the exact Task version the confirmation was made against
and enforced by Task Control's own transaction -- the interleavings below move
the Task between the operation's entry and that boundary.
"""

from __future__ import annotations

import json
import sqlite3
import sys
import threading
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any, cast
from uuid import UUID, uuid4

import pytest

from alphalattice.capabilities.domain_contracts.project_layout import resolve_playpen_root
from alphalattice.control.product_host.composition.local_web_session import (
    LocalPortfolioWebSession,
)
from alphalattice.control.product_host.composition.task_kinds import (
    CAPTURE_TASK_KIND,
    WORKSPACE_DATA_UPDATE_TASK_KIND,
)
from alphalattice.control.product_host.composition.task_recovery import (
    CANCELLATION_REPLAN,
    TaskRecoveryView,
    build_task_recovery_view,
)
from alphalattice.control.task_control.contracts import (
    TaskExecution,
    TaskHeartbeatSignal,
    TaskLifecycle,
)
from alphalattice.control.task_control.registry import TaskBoardSnapshot
from alphalattice.control.task_control.runner import (
    StageDisposition,
    StageExecutionResult,
    TaskControlRunner,
    TaskHeartbeatReader,
    TaskHeartbeatReadout,
    heartbeat_store_path,
)
from alphalattice.control.task_control.upgrade import write_heartbeat
from alphalattice.interface.local_application.dispatcher import LocalBackgroundDispatcher
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest,
    PortfolioResearchRequestDocument,
)
from alphalattice.investment.portfolio_strategy_lab.application.task import (
    PortfolioResearchTaskAdapter,
)
from alphalattice.investment.portfolio_strategy_lab.application.tranche_book_execution import (
    EligiblePoolShort,
)
from tests._support.identity_fixtures import fixture_digest
from tests.portfolio_strategy_lab.host_requests import _json, _request
from tests.portfolio_strategy_lab.local_web_support import (
    TEST_PACKAGE,
    _InterruptsOnce,
    _manifest,
    _resolved,
    _Resolver,
)


def _service(tmp_path: Path, resolver: Any, name: str = "qa-recovery") -> LocalPortfolioWebSession:
    workspace = tmp_path / "workspace"
    workspace.mkdir(exist_ok=True)
    return LocalPortfolioWebSession(
        workspace=workspace, workspace_manifest=_manifest(name), resolver=resolver
    )


def _view(live: LocalPortfolioWebSession, task_id: str) -> dict[str, Any]:
    body = _json(live, f"/api/tasks/recovery?task_id={task_id}")
    # The document is the typed contract, hash and all; the status block is the projection of
    # the same snapshot as the operation reader sees it (the dispatcher's mask), not a re-read,
    # and the offered requests stand beside it as navigation.
    TaskRecoveryView.model_validate(
        {k: v for k, v in body.items() if k not in {"status", "next_requests", "next_action"}}
    )
    assert body["status"]["task_id"] == task_id == body["task_id"]
    assert body["status"]["task_record_hash"] == body["task_record_hash"]
    assert "running_since" in body["status"]
    assert datetime.fromisoformat(body["status"]["last_activity_at"]).tzinfo is not None
    if body["status"]["running_since"] is not None:
        assert datetime.fromisoformat(body["status"]["running_since"]).tzinfo is not None
    assert body["guardian_mode"] == "G0_READ_ONLY"
    assert body["active_remediation_attempt_count"] == 0
    assert body["model_facts"] == "NOT_OBSERVED"
    assert body["guardian"] is None and body["guardian_availability"] == "NOT_PUBLISHED"
    assert body["health"]["task_id"] == task_id
    return body


def _only(readout: TaskHeartbeatReadout) -> TaskHeartbeatSignal | None:
    """The one signal a readout over one sidecar can hold."""

    assert len(readout.signals) <= 1 and readout.unreadable == ()
    return readout.signals[0] if readout.signals else None


@pytest.mark.parametrize("provider_code", ["data.provider_timeout", "data.rate_limited"])
@pytest.mark.proves("product_host.a_worker_provider_stop_keeps_its_code")
def test_a_workers_provider_stop_names_the_owners_failure(tmp_path: Path, provider_code: str):
    """The recovery command says the provider's code without exposing its exception text."""
    from alphalattice.capabilities.data.errors import DataProviderError

    private_detail = "Provider could not answer this request."

    class ProviderStopped(_Resolver):
        def resolve(self, **_kwargs):
            raise DataProviderError(private_detail, code=provider_code)

    live = _service(tmp_path, ProviderStopped(_resolved()))
    live.start()
    try:
        admitted = _json(live, "/api/run", method="POST", payload={})
        task_id = admitted["task_id"]
        dispatcher = live.dispatcher
        assert dispatcher is not None
        dispatcher.drain_for_tests()
        stopped = _view(live, task_id)
        assert stopped["worker_failure"]["code"] == provider_code
        assert stopped["worker_failure"]["detail"]
        assert private_detail not in stopped["worker_failure"]["detail"]
    finally:
        live.stop()


def _actions(view: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {item["action"]: item for item in view["actions"]}


def test_interrupted_run_is_explained_preserved_and_resumed_as_the_same_task(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Interrupted work -> retained evidence -> explicit permitted recovery -> the same Task's
    readback, with a stale confirmation refused without mutation on the way."""

    interrupting = _InterruptsOnce(_Resolver(_resolved()))
    live = _service(tmp_path, interrupting)
    live.start()

    def cli_read(expected_exit: int, expected: dict[str, Any]) -> None:

        from alphalattice.interface.local_application.cli import main

        code = main(
            [
                "--workspace",
                str(live.workspace),
                "--view",
                "full",
                "recovery",
                "show",
                expected["task_id"],
            ],
            serve=lambda _: 99,
        )
        captured = capsys.readouterr()
        body = json.loads(captured.out)["data"]
        assert code == expected_exit and not captured.err
        assert body["task_record_hash"] == expected["task_record_hash"]
        assert body["status"]["lifecycle"] == body["lifecycle"] == expected["lifecycle"]
        if expected["stop"] is not None:
            assert body["stop"]["cause"] == expected["stop"]["cause"]

    try:
        admitted = _json(live, "/api/run", method="POST", payload={})
        task_id = admitted["task_id"]
        live.dispatcher.drain_for_tests()  # type: ignore[union-attr]
        assert interrupting.failures == 1
        pending_before_view = _json(live, "/api/decisions")
        assert any(
            decision["kind"] == "STOPPED_TASK" and decision["task_id"] == task_id
            for decision in pending_before_view["decisions"]
        )
        stopped = _view(live, task_id)
        cli_read(3, stopped)
        assert stopped["lifecycle"] == "RECOVERY_REQUIRED" and stopped["status"]["lifecycle"] == (
            "RECOVERY_REQUIRED"
        )
        assert stopped["attention"]["unresolved"] is True
        assert stopped["attention"]["resolution"] == "STOPPED"
        assert stopped["operation_running"] is False
        assert stopped["cancellation"] == "NOT_REQUESTED"
        # What stopped: Task Control's own code, explained, marked resumable by Task Control.
        assert stopped["stop"]["code"] == "TASK_EXECUTION_INTERRUPTED"
        cause = stopped["stop"]["cause"]
        assert cause["exception_type"] == "RuntimeError"
        file, _, line = cause["step"].rpartition(":")
        assert file == "local_web_support.py" and line.isdecimal()
        assert cause["detail"] == ""
        status = _json(live, f"/api/status?task_id={task_id}")
        assert status["lifecycle"] == "RECOVERY_REQUIRED"
        assert status["attention"]["unresolved"] is True
        assert status["attention"]["resolution"] == "STOPPED"
        task_row = next(
            row for row in _json(live, "/api/tasks")["tasks"] if row["task_id"] == task_id
        )
        assert task_row["attention"]["unresolved"] is True
        assert any(
            decision["kind"] == "STOPPED_TASK" and decision["task_id"] == task_id
            for decision in _json(live, "/api/decisions")["decisions"]
        )
        assert status["detail"] and stopped["stop"]["code"] not in status["detail"]
        assert status["detail"].endswith(".")
        assert stopped["stop"]["recoverable"] is True
        assert "only the unverified stage again" in stopped["stop"]["detail"]
        assert stopped["worker_failure"]["failure_type"] == "RuntimeError"
        assert stopped["worker_failure"]["code"] == "qa.interrupted_mid_execution"
        # Unknown telemetry stays unknown: no execution is running, so no heartbeat is judged.
        assert stopped["liveness"]["status"] == "NOT_APPLICABLE"
        assert stopped["execution_binding_hash"] is not None  # the interrupted execution's
        # What is preserved: the plan's stage, unverified, with no invented evidence.
        assert stopped["verified_stage_count"] == 0 and stopped["total_stage_count"] == 1
        assert [s["lifecycle"] for s in stopped["stages"]] != ["VERIFIED"]
        assert all(s["evidence"] == [] and s["evidence_count"] == 0 for s in stopped["stages"])
        assert stopped["artifact_refs"] == []
        # What is permitted: cancel and resume, each with its scope and effect; a re-PLAN names
        # the installed Portfolio's own PLAN preview and RUN admission.
        actions = _actions(stopped)
        assert actions["CANCEL"]["available"] and actions["CANCEL"]["requires_confirmation"]
        assert "nothing is deleted or recomputed" in actions["CANCEL"]["scope"]
        assert "Requested is not acknowledged" in actions["CANCEL"]["expected_effect"]
        assert actions["RECOVER"]["available"] and actions["RECOVER"]["requires_confirmation"]
        assert actions["RECOVER"]["operation"] == "RECOVER" and actions["RECOVER"]["admits"]
        assert "no new Task and no new declaration" in actions["RECOVER"]["scope"]
        assert "An attempt" in actions["RECOVER"]["expected_effect"]
        assert "may stop again" in actions["RECOVER"]["expected_effect"]
        # each one taking a version is offered bound to the Task and the version this
        # view read, so `recovery run --from` sends what was seen.
        bound = {"task_id": stopped["task_id"], "expected_task_hash": stopped["task_record_hash"]}
        version = stopped["task_record_hash"]
        assert stopped["next_requests"] == {
            "cancel": {"operation": actions["CANCEL"]["operation"], **bound},
            "recover": {"operation": "RECOVER", **bound},
            "replan": {
                **live.application.replan_request(
                    live.session.task_control_registry.task(UUID(task_id))
                ),
                "recovery_task_id": task_id,
                "recovery_task_hash": version,
            },
        }
        replan = live.operations.replans()[stopped["task_kind"]]  # type: ignore[union-attr]
        assert (replan.preview, replan.admitting) == ("PLAN", "RUN")
        assert actions["REPLAN"]["operation"] == "PLAN" and actions["REPLAN"]["admits"] is False
        assert "admits nothing" in actions["REPLAN"]["scope"]
        assert "Nothing is admitted until RUN is confirmed" in actions["REPLAN"]["expected_effect"]
        # The generic G0 pieces that are source-backed, and the ones that are not.
        assert stopped["health"]["status"] == "TERMINAL_DEFERRED"
        assert [i["incident_code"] for i in stopped["incidents"]] == ["TASK_EXECUTION_INTERRUPTED"]
        assert _json(live, f"/api/status?task_id={task_id}")["task_record_hash"] == version

        # A confirmation made against another version is refused at the entry and changes nothing.
        stale = _json(
            live,
            "/api/recover",
            method="POST",
            payload={"task_id": task_id, "expected_task_hash": fixture_digest("stale task")},
        )
        assert stale["status"] == "REFUSED"
        assert stale["failure_code"] == "local_application.confirmation_stale"
        assert stale["refused_at"] == "OPERATION_ENTRY"
        assert stale["task_record_hash"] == version and stale["lifecycle"] == "RECOVERY_REQUIRED"
        unchanged = _view(live, task_id)
        assert unchanged["task_record_hash"] == version
        assert unchanged["lifecycle"] == "RECOVERY_REQUIRED"
        assert _json(live, "/api/results")["results"] == []
        assert len(_json(live, "/api/tasks")["tasks"]) == 1
        malformed = _json(
            live,
            "/api/cancel",
            method="POST",
            payload={"task_id": task_id, "expected_task_hash": "not-a-version"},
        )
        assert malformed["failure_code"] == "local_application.expected_task_hash_invalid"
        assert _view(live, task_id)["task_record_hash"] == version

        # The confirmed recovery of that exact version resumes the same Task through the
        # existing owner; it publishes once and is readable by its own identity.
        resumed = _json(
            live,
            "/api/recover",
            method="POST",
            payload={"task_id": task_id, "expected_task_hash": version},
        )
        assert resumed["resumed_task_ids"] == [task_id]
        live.dispatcher.drain_for_tests()  # type: ignore[union-attr]
        assert interrupting.failures == 1, "the interrupted stage ran once more, nothing else"
        done = _view(live, task_id)
        cli_read(0, done)
        assert done["lifecycle"] == "SUCCEEDED" and done["stop"] is None
        assert done["attention"]["unresolved"] is False
        assert done["attention"]["resolution"] == "NOT_STOPPED"
        assert not any(
            decision["kind"] == "STOPPED_TASK" and decision["task_id"] == task_id
            for decision in _json(live, "/api/decisions")["decisions"]
        )
        assert done["worker_failure"] is None
        assert done["task_record_hash"] != version
        assert done["verified_stage_count"] == done["total_stage_count"] == 1
        (stage,) = done["stages"]
        assert stage["lifecycle"] == "VERIFIED" and stage["evidence_count"] == len(
            stage["evidence"]
        )
        assert stage["evidence_count"] >= 1
        assert done["artifact_refs"] and set(done["artifact_refs"]) <= set(stage["evidence"])
        assert done["health"]["status"] == "TERMINAL_SUCCEEDED" and done["incidents"] == []
        actions = _actions(done)
        assert not actions["CANCEL"]["available"] and "has ended" in actions["CANCEL"]["reason"]
        assert not actions["RECOVER"]["available"]
        assert (
            "only an interrupted or parked queued Task can be resumed"
            in (actions["RECOVER"]["reason"])
        )
        assert actions["REPLAN"]["available"]
        results = _json(live, "/api/results")["results"]
        assert [r["task_id"] for r in results] == [task_id], "published once, by identity"
        report = _json(live, f"/api/report?result_hash={results[0]['result_hash']}")
        assert report["originating_task_id"] == task_id
        # Resuming again is not a second run: the owner answers with its disposition.
        again = _json(live, "/api/recover", method="POST", payload={"task_id": task_id})
        assert again["disposition"] == "NOT_RECOVERY_REQUIRED"
        assert len(_json(live, "/api/results")["results"]) == 1
    finally:
        live.stop()


def test_a_confirmed_recovery_is_refused_at_task_control_when_the_task_moved_meanwhile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A confirmed recovery is refused at task control when the task moved meanwhile."""

    interrupting = _InterruptsOnce(_Resolver(_resolved()), interruptions=2)
    live = _service(tmp_path, interrupting, "qa-race-recover")
    live.start()
    original = live.operations.recover_task  # type: ignore[union-attr]
    raced: list[str] = []

    def racing(task_id: UUID, *, expected_task_hash: str | None = None) -> tuple[UUID, ...]:
        if expected_task_hash is not None and not raced:
            raced.append(expected_task_hash)
            original(task_id)  # another actor's versionless recovery, in the gap
            live.dispatcher.drain_for_tests()  # type: ignore[union-attr]
        return original(task_id, expected_task_hash=expected_task_hash)

    monkeypatch.setattr(live.operations, "recover_task", racing)
    try:
        task_id = _json(live, "/api/run", method="POST", payload={})["task_id"]
        live.dispatcher.drain_for_tests()  # type: ignore[union-attr]
        version_a = _view(live, task_id)["task_record_hash"]
        accepted = _json(
            live,
            "/api/recover",
            method="POST",
            payload={"task_id": task_id, "expected_task_hash": version_a},
        )
        assert accepted["resumed_task_ids"] == [task_id], "enqueued: the entry check saw A"
        live.dispatcher.drain_for_tests()  # type: ignore[union-attr]
        assert raced == [version_a] and interrupting.failures == 2
        after = _view(live, task_id)
        version_b = after["task_record_hash"]
        assert version_b != version_a and after["lifecycle"] == "RECOVERY_REQUIRED"
        assert after["worker_failure"]["code"] == "task_control.recovery_version_stale"
        assert after["worker_failure"]["failure_type"] == "TaskVersionStale"
        assert "refused there; nothing was started or changed" in after["worker_failure"]["detail"]
        assert after["stop"]["code"] == "TASK_EXECUTION_INTERRUPTED", "Task Control's own fact"
        assert _json(live, "/api/results")["results"] == []
        assert interrupting.failures == 2, "the refused attempt never reached the resolver"
        # A confirmation against B is what starts the recovery.
        renewed = _json(
            live,
            "/api/recover",
            method="POST",
            payload={"task_id": task_id, "expected_task_hash": version_b},
        )
        assert renewed["resumed_task_ids"] == [task_id]
        live.dispatcher.drain_for_tests()  # type: ignore[union-attr]
        final = _view(live, task_id)
        assert final["lifecycle"] == "SUCCEEDED" and final["worker_failure"] is None
        assert len(_json(live, "/api/results")["results"]) == 1
    finally:
        live.stop()


def test_a_confirmed_cancel_is_refused_at_task_control_when_the_task_moved_meanwhile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """CANCEL confirmed against A; between the entry check and the dispatcher's request,
    a real recovery moves the Task to B. The registry refuses the confirmed version and B is
    not cancelled; the refusal names Task Control, not the entry."""

    interrupting = _InterruptsOnce(_Resolver(_resolved()), interruptions=2)
    live = _service(tmp_path, interrupting, "qa-race-cancel")
    live.start()
    original = LocalBackgroundDispatcher.request_cancel
    raced: list[str] = []

    def racing(
        self: LocalBackgroundDispatcher, task_id: UUID, *, expected_task_hash: str | None = None
    ) -> bool:
        if expected_task_hash is not None and not raced:
            raced.append(expected_task_hash)
            live.resume(task_id)  # another actor's versionless recovery, in the gap
            live.dispatcher.drain_for_tests()  # type: ignore[union-attr]
        return original(self, task_id, expected_task_hash=expected_task_hash)

    monkeypatch.setattr(LocalBackgroundDispatcher, "request_cancel", racing)
    try:
        task_id = _json(live, "/api/run", method="POST", payload={})["task_id"]
        live.dispatcher.drain_for_tests()  # type: ignore[union-attr]
        version_a = _view(live, task_id)["task_record_hash"]
        refused = _json(
            live,
            "/api/cancel",
            method="POST",
            payload={"task_id": task_id, "expected_task_hash": version_a},
        )
        assert refused["status"] == "REFUSED"
        assert refused["failure_code"] == "local_application.confirmation_stale"
        assert refused["error_info"]["reason"] == "local_application.confirmation_stale"
        assert refused["refused_at"] == "TASK_CONTROL"
        assert raced == [version_a]
        after = _view(live, task_id)
        version_b = after["task_record_hash"]
        assert version_b != version_a and refused["task_record_hash"] == version_b
        assert after["lifecycle"] == "RECOVERY_REQUIRED", "B was not cancelled"
        assert after["cancellation"] == "NOT_REQUESTED"
        # The confirmation renewed against B is what cancels; an idle owned Task finalizes.
        cancelled = _json(
            live,
            "/api/cancel",
            method="POST",
            payload={"task_id": task_id, "expected_task_hash": version_b},
        )
        assert cancelled["cancel_requested"] is True
        assert cancelled.get("status") != "REFUSED" and "error_info" not in cancelled
        final = _view(live, task_id)
        assert final["lifecycle"] == "CANCELLED" and final["cancellation"] == "ACKNOWLEDGED"
        assert final["stop"]["code"] == "TASK_CANCELLED_AFTER_WRITER_STOPPED"
        assert _json(live, "/api/results")["results"] == []
    finally:
        live.stop()


def test_cancellation_requested_is_shown_apart_from_acknowledged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The cancel route is driven inside the running stage; the view says REQUESTED with a
    live heartbeat and never ACKNOWLEDGED until the runner's own checkpoint says so."""

    resolver = _Resolver(_resolved())
    live = _service(tmp_path, resolver, "qa-cancel")
    live.start()
    inside: list[dict[str, Any]] = []
    resolve = resolver.resolve

    def resolve_then_cancel(**kwargs: Any) -> Any:
        value = resolve(**kwargs)
        if not inside:
            task_id = _json(live, "/api/tasks")["tasks"][0]["task_id"]
            running = _view(live, task_id)
            cancelled = _json(live, "/api/cancel", method="POST", payload={"task_id": task_id})
            inside.append({"running": running, "cancel": cancelled, "after": _view(live, task_id)})
        return value

    monkeypatch.setattr(resolver, "resolve", resolve_then_cancel)
    try:
        admitted = _json(live, "/api/run", method="POST", payload={})
        task_id = admitted["task_id"]
        live.dispatcher.drain_for_tests()  # type: ignore[union-attr]
        (seen,) = inside
        running, after = seen["running"], seen["after"]
        assert running["lifecycle"] == "RUNNING" and running["operation_running"] is True
        assert running["cancellation"] == "NOT_REQUESTED"
        assert running["liveness"]["status"] == "OBSERVED"
        assert running["health"]["status"] == "HEALTHY"
        assert _actions(running)["CANCEL"]["available"] is True
        assert seen["cancel"]["cancel_requested"] is True
        assert seen["cancel"]["next_action"] == "SEND_THE_OFFERED_REQUEST"
        assert seen["cancel"]["next_requests"]["task"] == {
            "operation": "STATUS",
            "task_id": task_id,
        }
        assert after["cancellation"] == "REQUESTED" and after["lifecycle"] == "CANCEL_REQUESTED"
        assert after["status"]["cancel_pending"] is True
        cancel = _actions(after)["CANCEL"]
        assert seen["cancel"]["detail"] == cancel["expected_effect"]
        assert cancel["available"] is False and "not acknowledged" in cancel["reason"]
        assert "ACKNOWLEDGED" not in (after["cancellation"], after["stop"])
        final = _view(live, task_id)
        assert final["cancellation"] in {"ACKNOWLEDGED", "NOT_REQUESTED"}
        if final["cancellation"] == "ACKNOWLEDGED":
            assert final["lifecycle"] == "CANCELLED"
            assert final["stop"]["code"].startswith("TASK_CANCELLED")
            assert "acknowledged at a safe checkpoint" in final["stop"]["detail"]
            assert final["health"]["status"] == "TERMINAL_BLOCKED"
        assert final["operation_running"] is False
    finally:
        live.stop()


def test_a_queued_task_cancelled_before_execution_reads_cancelled_while_its_command_returns(
    live, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """A queued task cancelled before execution reads cancelled while its command returns."""

    run_next = TaskControlRunner.run_next
    inside: list[dict[str, Any]] = []

    def cancel_before_claim(runner: TaskControlRunner, **kwargs: Any) -> Any:
        task_id = str(kwargs["expected_task_id"])
        _json(live, "/api/cancel", method="POST", payload={"task_id": task_id})
        inside.append(_view(live, task_id))
        return run_next(runner, **kwargs)

    monkeypatch.setattr(TaskControlRunner, "run_next", cancel_before_claim)
    task_id = _json(live, "/api/run", method="POST", payload={})["task_id"]
    live.dispatcher.drain_for_tests()  # type: ignore[union-attr]
    (gap,) = inside
    assert gap["operation_running"] is True, "read while the command had not returned"
    assert gap["lifecycle"] == "CANCELLED" and gap["cancellation"] == "ACKNOWLEDGED"
    assert gap["stop"]["code"] == "TASK_CANCELLED_BEFORE_START"
    assert gap["health"]["status"] == "TERMINAL_BLOCKED"
    assert gap["liveness"]["status"] == "NOT_APPLICABLE"
    assert gap["status"]["task_record_hash"] == gap["task_record_hash"]
    assert _actions(gap)["CANCEL"]["available"] is False
    assert _actions(gap)["RECOVER"]["available"] is False
    final = _view(live, task_id)
    assert final["lifecycle"] == "CANCELLED" and final["operation_running"] is False
    assert _json(live, "/api/results")["results"] == []
    from alphalattice.interface.local_application.cli import main

    code = main(
        [f"--workspace={live.workspace}", "--view=full", "activity", "wait", "--task", task_id],
        serve=lambda _: 99,
    )
    waited = json.loads(capsys.readouterr().out)["data"]
    assert code == 2 and waited["lifecycle"] == "CANCELLED"
    cancelled = _json(live, "/api/cancel", method="POST", payload={"task_id": task_id})
    status = _json(live, f"/api/status?task_id={task_id}")
    for read in (status, final):
        assert read.get("status") != "REFUSED" and "error_info" not in read
    for answer in (waited, status, cancelled):
        assert (
            answer["lifecycle"] == "CANCELLED"
            and answer.get("next_action") == "REPORT_THE_STOP"
            and answer["detail"] == CANCELLATION_REPLAN
        ), answer
        assert answer["next_requests"]["replan"] == final["next_requests"]["replan"]


@pytest.mark.parametrize(
    "code",
    [
        "portfolio_application.no_admissible_candidate",
        "portfolio_update.revised_split_basis_requires_review:qa-000 effective 2026-09-07",
    ],
)
def test_an_owner_stop_remains_a_stop_and_admits_no_resume(
    live, monkeypatch: pytest.MonkeyPatch, code: str
) -> None:
    """A stage the domain owner refuses to complete blocks the Task: the view says so with
    the owner's code, offers no recovery, and RECOVER answers without touching it. Its close
    is offered, on the person's confirmation, so a goal it served can complete."""

    def refuse(self: Any, **kwargs: Any) -> StageExecutionResult:
        return StageExecutionResult(
            disposition=StageDisposition.BLOCKED,
            failure_code=code,
        )

    monkeypatch.setattr(PortfolioResearchTaskAdapter, "execute_stage", refuse)
    task_id = _json(live, "/api/run", method="POST", payload={})["task_id"]
    live.dispatcher.drain_for_tests()  # type: ignore[union-attr]
    view = _view(live, task_id)
    assert view["lifecycle"] == "BLOCKED"
    assert view["stop"]["code"] == code
    assert view["stop"]["recoverable"] is False
    newer_book = code.startswith("portfolio_update.revised_split_basis_requires_review:")
    if newer_book:
        assert "qa-000" in view["stop"]["detail"]
    else:
        assert "Nothing was retried" in view["stop"]["detail"]
    assert view["health"]["status"] == "TERMINAL_BLOCKED"
    assert [i["incident_code"] for i in view["incidents"]] == [code]
    actions = _actions(view)
    assert actions["RECOVER"]["available"] is False
    assert actions["CANCEL"]["available"] is True and actions["CANCEL"]["requires_confirmation"]
    assert actions["CANCEL"]["expected_effect"].startswith("Closed at once")
    if newer_book:
        assert actions["REPLAN"]["available"] is False
        assert view["next_action"] == "ASK_A_PERSON_TO_ACTIVATE_A_NEWER_BOOK"
        assert view["next_requests"]["controls"] == {
            "operation": "CONTROLS",
            "strategy_package_id": TEST_PACKAGE.strategy_id,
        }
        assert set(view["next_requests"]) == {"controls", "cancel"}  # the close, confirmed
    else:
        assert actions["REPLAN"]["available"] is True
    from alphalattice.interface.local_application.cli_contract import outcome_of

    # The read of the stop is admitted, its stop data; its way on leads (feedback row 3).
    assert outcome_of(view) == "OK" and view["next_action"]
    if not newer_book:
        assert view["next_requests"]["replan"]
    # The PM's one read of every unfinished Task carries the same facts (GY, V78).
    guardian = _json(live, "/api/tasks/guardian")
    (entry,) = [item for item in guardian["tasks"] if item["task_id"] == task_id]
    assert entry["health"]["status"] == "TERMINAL_BLOCKED" and entry["lifecycle"] == "BLOCKED"
    assert [i["incident_code"] for i in entry["incidents"]] == [code]
    assert [action["action"] for action in entry["actions"]] == (
        ["CANCEL"] if newer_book else ["CANCEL", "REPLAN"]
    )
    assert entry["progress"]["total_stage_count"] == view["total_stage_count"]
    assert entry["next_requests"]["recovery"] == {
        "operation": "TASK_RECOVERY",
        "task_id": task_id,
    }
    # A read of the blocked Task answers REFUSED, so it says why and where it goes on, as a
    # refusal does (AX14: it named neither).
    status = _json(live, f"/api/status?task_id={task_id}")
    assert outcome_of(status) == "REFUSED"
    assert status["failure_code"] == code
    assert isinstance(status["detail"], str) and status["detail"], status
    assert status["next_requests"]["recovery"] == {
        "operation": "TASK_RECOVERY",
        "task_id": task_id,
    }
    answer = _json(live, "/api/recover", method="POST", payload={"task_id": task_id})
    assert answer["disposition"] == "NOT_RECOVERY_REQUIRED" and answer["lifecycle"] == "BLOCKED"
    assert _json(live, "/api/results")["results"] == []
    assert _view(live, task_id)["task_record_hash"] == view["task_record_hash"]


def test_a_stage_the_memory_check_blocked_is_offered_and_takes_its_recovery(
    live, monkeypatch: pytest.MonkeyPatch
) -> None:
    """requirement: the runner's memory block, read through the recovery view, offers
    RECOVER bound to its version; once memory is free the same Task resumes and completes."""

    from alphalattice.control.product_host.composition import resource_estimates
    from alphalattice.interface.local_application.cli_contract import refusal_words
    from alphalattice.interface.local_application.failure_codes import FAILURE_DETAIL_WITHHELD

    short = [True]
    monkeypatch.setattr(
        resource_estimates.ResourceGate,
        "stage_refusal",
        lambda self, task: resource_estimates.MEMORY_INSUFFICIENT if short[0] else None,
    )
    # A Host Task the session's runner executes (the sweep; heavy Tasks run the same way).
    task_id = _json(live, "/api/experiments/verify-all", method="POST", payload={})["task_id"]
    live.dispatcher.drain_for_tests()  # type: ignore[union-attr]
    status = _json(live, f"/api/status?task_id={task_id}")
    assert status["failure_code"] == resource_estimates.MEMORY_INSUFFICIENT, status
    assert status["detail"] == refusal_words(resource_estimates.MEMORY_INSUFFICIENT)["detail"]
    assert status["next_requests"]["recovery"] == {
        "operation": "TASK_RECOVERY",
        "task_id": task_id,
    }
    view = _view(live, task_id)
    assert view["lifecycle"] == "BLOCKED" and view["verified_stage_count"] == 0
    # Check the scrubbed Task reply before the outer refusal formatter fills in metadata.
    task_status = live.operations._execute_observed(
        PortfolioResearchOperationRequest(operation="STATUS", task_id=UUID(task_id))
    )
    for read in (task_status, view["status"]):
        assert read.get("status") != "REFUSED"
        assert read.get("error_info", {}).get("reason") == resource_estimates.MEMORY_INSUFFICIENT
        assert read["error_info"]["category"] == "RESOURCE_EXHAUSTED"

    # Both reads use the dispatcher mask on a Task projection. A stored diagnostic can
    # have a registered code prefix, but only the scrubbed code belongs in error_info.
    diagnostic = f"{resource_estimates.MEMORY_INSUFFICIENT}: synthetic/private-stage-detail"
    masked = live.dispatcher.masked
    with monkeypatch.context() as projection:
        projection.setattr(
            live.dispatcher,
            "masked",
            lambda value: masked(value).model_copy(update={"latest_failure_code": diagnostic}),
        )
        recovery = _view(live, task_id)
        stopped = _json(live, f"/api/status?task_id={task_id}")
        assert recovery["lifecycle"] == stopped["lifecycle"] == "BLOCKED"
        for read in (recovery["status"], stopped):
            assert read["latest_failure_code"] == FAILURE_DETAIL_WITHHELD
            assert read.get("error_info", {}).get("reason") == FAILURE_DETAIL_WITHHELD
            assert "private-stage-detail" not in json.dumps(read["error_info"])

    recover = _actions(view)["RECOVER"]
    assert recover["available"] and "memory check runs again" in recover["reason"]
    assert view["next_requests"]["recover"] == {
        "operation": "RECOVER",
        "task_id": task_id,
        "expected_task_hash": view["task_record_hash"],
    }
    # A study an earlier version stopped after an interruption cut its fits is offered the same.
    cut = SimpleNamespace(
        task_kind="research_experiment",
        lifecycle=TaskLifecycle.BLOCKED,
        failure_code="alpha_research.refit_budget_insufficient",
    )
    operations: Any = live.operations
    reason = operations.experiments.blocked_retry_reason(cut)
    assert cut.failure_code in reason
    assert "RECOVER" in reason and "again" in reason
    assert "refusals" in reason and "spent" in reason
    assert "stops again" in reason
    assert "0.2.15" not in reason
    short[0] = False
    resumed = _json(live, "/api/recover", method="POST", payload=view["next_requests"]["recover"])
    assert resumed["resumed_task_ids"] == [task_id]
    live.dispatcher.drain_for_tests()  # type: ignore[union-attr]
    assert _view(live, task_id)["lifecycle"] == "SUCCEEDED"


def test_a_strategy_book_too_short_for_a_rebalance_stops_before_its_walk_in_words(
    tmp_path: Path,
) -> None:
    """A strategy book too short for a rebalance stops before its walk in words."""

    import numpy as np

    from alphalattice.interface.local_application.cli_contract import outcome_of, refusal_words

    resolved = _resolved()
    (component,) = resolved.components
    short = component.formations[1]
    scores = np.where(np.arange(short.scores.size) < 20, short.scores, np.nan)
    formations = (component.formations[0], replace(short, scores=scores), *component.formations[2:])
    numerical = replace(resolved, components=(replace(component, formations=formations),))
    # The run reads this resolution verbatim, its admission the unchanged one.
    live = _service(tmp_path, _Resolver(resolved, numerical=numerical), "qa-short-pool")
    live.start()
    try:
        admitted = _json(live, "/api/run", method="POST", payload={})
        task_id = admitted["task_id"]
        live.dispatcher.drain_for_tests()  # type: ignore[union-attr]
        code = f"portfolio_strategy_lab.eligible_pool_short:{short.formation_session}"
        status = _json(live, f"/api/status?task_id={task_id}")
        assert outcome_of(status) == "REFUSED"
        assert status["failure_code"] == code, status
        assert status["detail"] == refusal_words(code)["detail"], status
        assert str(short.formation_session) in status["detail"]
        assert status["next_requests"]["recovery"] == {
            "operation": "TASK_RECOVERY",
            "task_id": task_id,
        }
        assert _json(live, "/api/results")["results"] == []
    finally:
        live.stop()


class _Held:
    """A resolver that waits inside its numerical resolution until released, so a Task is
    genuinely RUNNING with a live runner heartbeat while the view is read."""

    def __init__(self, inner: _Resolver) -> None:
        self.inner = inner
        self.entered = threading.Event()
        self.release = threading.Event()

    def resolve_authorities(self, **kwargs: Any) -> Any:
        return self.inner.resolve_authorities(**kwargs)

    @property
    def strategy_catalog_hash(self) -> str:
        return self.inner.strategy_catalog_hash

    def installed_packages(self) -> Any:
        return self.inner.installed_packages()

    def resolve(self, **kwargs: Any) -> Any:
        self.entered.set()
        assert self.release.wait(60), "the test releases the held resolution"
        return self.inner.resolve(**kwargs)


def test_stale_unreadable_or_unbound_telemetry_never_establishes_current_liveness(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Stale unreadable or unbound telemetry never establishes current liveness."""

    base = datetime(2026, 9, 15, 11, 0, tzinfo=UTC)
    offset = [0.0]
    held = _Held(_Resolver(_resolved()))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    live = LocalPortfolioWebSession(
        workspace=workspace,
        workspace_manifest=_manifest("qa-liveness-bound"),
        resolver=held,
        clock=lambda: base + timedelta(seconds=offset[0]),
    )
    live.start()
    try:
        task_id = _json(live, "/api/run", method="POST", payload={})["task_id"]
        assert held.entered.wait(30)
        registry = live.session.task_control_registry  # type: ignore[union-attr]
        offset[0] = 60.0
        snapshot = registry.board(UUID(task_id))
        execution = snapshot.execution
        assert execution is not None and snapshot.projection.lifecycle is TaskLifecycle.RUNNING
        now = base + timedelta(seconds=60)
        controlled = tmp_path / "controlled-checkpoints.sqlite"  # a sidecar the test writes
        store_path = heartbeat_store_path(controlled)
        reader = TaskHeartbeatReader(controlled)
        kinds = frozenset({"portfolio_public_development_replay"})

        def readout(*signals: TaskHeartbeatSignal, unreadable: int = 0) -> TaskHeartbeatReadout:
            return TaskHeartbeatReadout(
                signals=signals,
                unreadable=("task_control.heartbeat_store_unreadable",) * unreadable,
            )

        def build(heartbeats: TaskHeartbeatReadout, at: TaskBoardSnapshot = snapshot) -> Any:
            return build_task_recovery_view(
                snapshot=at,
                running=True,
                worker_failure=None,
                heartbeats=heartbeats,
                recoverable_kinds=kinds,
                observed_at=now,
                replans=live.operations.replans(),  # type: ignore[union-attr]
            )

        # No signal for this execution: the durable timestamp alone, 60 s old, says not recent.
        assert reader.read(execution.execution_id) == readout()
        from alphalattice.control.product_host.composition import task_recovery

        canonical_hash = task_recovery.canonical_hash
        hashes = 0
        thread = threading.get_ident()

        def count_view_hash(payload: object) -> str:
            nonlocal hashes
            if (
                threading.get_ident() == thread
                and isinstance(payload, dict)
                and payload.get("kind") == "TaskRecoveryView"
            ):
                hashes += 1
            return canonical_hash(payload)

        with monkeypatch.context() as probe:
            probe.setattr(task_recovery, "canonical_hash", count_view_hash)
            durable_only = build(readout())
        assert hashes == 1
        edited = durable_only.model_dump(mode="json")
        edited["operation_running"] = False
        with pytest.raises(ValueError, match="task recovery view hash is invalid"):
            TaskRecoveryView.model_validate(edited)
        assert durable_only.liveness.status == "NOT_RECENT"
        assert durable_only.liveness.telemetry == "DURABLE_ONLY"
        assert durable_only.liveness.last_heartbeat_source == "DURABLE_TIMESTAMP"
        assert durable_only.liveness.age_seconds == 60.0
        assert durable_only.liveness.operational_age_seconds is None
        assert "no runner heartbeat is recorded for this execution" in durable_only.liveness.note
        assert durable_only.health.status == "LIVENESS_STALE"
        # A fresh signal of a previous execution of this Task is never this execution's.
        previous = TaskHeartbeatSignal.from_identity(
            task_id=execution.task_id,
            execution_id=uuid4(),
            worker_instance_id=execution.worker_instance_id,
            sequence=9,
            observed_at=now,
        )
        # A signal for this execution from another worker is unbound and not counted.
        foreign = TaskHeartbeatSignal.from_identity(
            task_id=execution.task_id,
            execution_id=execution.execution_id,
            worker_instance_id=uuid4(),
            sequence=3,
            observed_at=now,
        )
        assert write_heartbeat(store_path, previous) is False
        assert write_heartbeat(store_path, foreign) is False
        unbound = build(readout(foreign))
        assert unbound.liveness.status == "NOT_RECENT" and unbound.liveness.telemetry == "UNBOUND"
        assert unbound.liveness.signal_sequence is None and unbound.liveness.operational_at is None
        assert unbound.liveness.last_heartbeat_source == "DURABLE_TIMESTAMP"
        assert "not bound to this execution's worker" in unbound.liveness.note
        # Beside a sidecar that could not be read, the unbound row settles nothing: the bound
        # signal may be in the store that could not be read, and that is what is said.
        hidden = build(readout(foreign, unreadable=1))
        assert hidden.liveness.telemetry == "UNREADABLE" and hidden.liveness.status == "NOT_RECENT"
        # Only the signal bound to this Task, execution and worker establishes liveness.
        assert write_heartbeat(
            store_path,
            TaskHeartbeatSignal.from_identity(
                task_id=execution.task_id,
                execution_id=execution.execution_id,
                worker_instance_id=execution.worker_instance_id,
                sequence=4,
                observed_at=now - timedelta(seconds=3),
            ),
        )
        bound_signal = _only(reader.read(execution.execution_id))
        assert bound_signal is not None and bound_signal.sequence == 4
        bound = build(reader.read(execution.execution_id))
        assert bound.liveness.status == "OBSERVED" and bound.liveness.telemetry == "OPERATIONAL"
        assert bound.liveness.last_heartbeat_source == "OPERATIONAL_SIGNAL"
        assert bound.liveness.signal_sequence == 4 and bound.liveness.age_seconds == 3.0
        assert bound.liveness.operational_age_seconds == 3.0
        assert (
            bound.liveness.note == "A heartbeat was recorded 3 s ago by the runner's heartbeat #4."
        )
        assert bound.health.status == "HEALTHY"
        # An unreadable sidecar is reported, not guessed; the store is read-only from here.
        garbage = heartbeat_store_path(tmp_path / "garbage-checkpoints.sqlite")
        garbage.write_bytes(b"not a database")
        assert TaskHeartbeatReader(tmp_path / "garbage-checkpoints.sqlite").read(
            execution.execution_id
        ) == readout(unreadable=1)
        unreadable = build(readout(unreadable=1))
        assert unreadable.liveness.telemetry == "UNREADABLE"
        assert unreadable.liveness.status == "NOT_RECENT"
        assert unreadable.liveness.last_heartbeat_source == "DURABLE_TIMESTAMP"
        assert "could not be read, so a signal for this execution may be hidden" in (
            unreadable.liveness.note
        )
        # The supervisor's two sidecars: a first SQLite store without the heartbeat table and
        # the second holding the bound signal. Read together, the first is reported unreadable
        # and the second's signal is exactly the one read alone; the view reads it as observed.
        tableless = tmp_path / "tableless-checkpoints.sqlite"
        with sqlite3.connect(heartbeat_store_path(tableless)) as first:
            first.execute("CREATE TABLE something_else (id INTEGER PRIMARY KEY)")
        first.close()
        combined = TaskHeartbeatReader(tableless, controlled).read(execution.execution_id)
        assert combined == readout(bound_signal, unreadable=1)
        assert combined.signals == (bound_signal,)
        second_owner = build(combined)
        assert second_owner.liveness.telemetry == "OPERATIONAL"
        assert second_owner.liveness.status == "OBSERVED"
        assert second_owner.liveness.signal_sequence == 4
        assert (
            build(TaskHeartbeatReader(tableless).read(execution.execution_id)).liveness.telemetry
            == "UNREADABLE"
        )
        # The reported age follows the later timestamp and names its source. Task Control's
        # durable timestamp moved to now (a stage boundary) while the runner's bound signal #5
        # is a minute old: the age is 0 s by the durable timestamp, the signal is available at
        # its own age of 60 s, and nothing says it refreshed. Older durable, newer signal: the
        # signal is the source.
        older_signal = TaskHeartbeatSignal.from_identity(
            task_id=execution.task_id,
            execution_id=execution.execution_id,
            worker_instance_id=execution.worker_instance_id,
            sequence=5,
            observed_at=now - timedelta(seconds=60),
        )
        durable_newer = TaskBoardSnapshot(
            task=snapshot.task,
            work_items=snapshot.work_items,
            execution=TaskExecution.from_identity(
                **execution.model_dump(exclude={"execution_hash"}) | {"last_heartbeat_at": now}
            ),
            projection=snapshot.projection,
        )
        by_durable = build(readout(older_signal), at=durable_newer)
        assert by_durable.liveness.status == "OBSERVED"
        assert by_durable.liveness.telemetry == "OPERATIONAL"
        assert by_durable.liveness.last_heartbeat_source == "DURABLE_TIMESTAMP"
        assert (
            by_durable.liveness.age_seconds == 0.0 and by_durable.liveness.last_heartbeat_at == now
        )
        assert by_durable.liveness.durable_at == now
        assert by_durable.liveness.operational_at == now - timedelta(seconds=60)
        assert by_durable.liveness.operational_age_seconds == 60.0
        assert by_durable.liveness.signal_sequence == 5
        assert by_durable.liveness.note == (
            "A heartbeat was recorded 0 s ago by Task Control's durable timestamp (a stage "
            "boundary); the runner's heartbeat #5 is older, 60 s ago."
        )
        assert by_durable.health.status == "HEALTHY"
        assert by_durable.health.heartbeat_age_seconds == 0.0
        by_signal = build(readout(older_signal))  # the durable timestamp is the start, 60 s old
        assert by_signal.liveness.last_heartbeat_source == "OPERATIONAL_SIGNAL"
        assert by_signal.liveness.status == "NOT_RECENT"
        assert by_signal.liveness.age_seconds == 60.0 == by_signal.liveness.operational_age_seconds
        assert by_signal.liveness.note.startswith(
            "No heartbeat for 60 s by the runner's heartbeat #5."
        )
        # Nothing above touched lifecycle authority or the permitted actions.
        for view in (durable_only, unbound, hidden, bound, unreadable, second_owner, by_durable):
            assert view.lifecycle == "RUNNING" and view.cancellation == "NOT_REQUESTED"
            actions = {a.action: a for a in view.actions}
            assert actions["CANCEL"].available is True and actions["RECOVER"].available is False
        missing = TaskHeartbeatReader(tmp_path / "never-written-checkpoints.sqlite")
        assert missing.read(execution.execution_id) == readout()
        assert not heartbeat_store_path(tmp_path / "never-written-checkpoints.sqlite").exists()
    finally:
        held.release.set()
        live.dispatcher.drain_for_tests()  # type: ignore[union-attr]
        live.stop()


def test_every_owner_that_offers_a_plan_is_its_stopped_tasks_re_plan(
    live: LocalPortfolioWebSession,
) -> None:
    """Each offered plan resumes the stopped task at its owner."""

    registry = json.loads(
        (
            resolve_playpen_root(Path(__file__))
            / "src/alphalattice/interface/local_application/operations.json"
        ).read_text(encoding="utf-8")
    )
    registered = {op for ops in registry["commands"].values() for op in ops}
    operations = live.operations
    assert operations is not None
    replans = operations.replans()
    for owner in (
        operations.model_training_inputs,
        operations.research_strategies,
        operations.feature_builds,
    ):
        assert replans[owner.task_kind].preview is not None, owner.task_kind
    for kind, replan in replans.items():
        assert replan.task_kind == kind
        assert {replan.preview or replan.admitting, replan.admitting} <= registered, kind


def test_recovery_context_fields_follow_composed_replan_offers(
    live: LocalPortfolioWebSession,
) -> None:
    """Every offered re-plan, including a single-step sweep, carries its exact source."""
    operations = live.operations
    assert operations is not None
    pairs = {
        operation
        for replan in operations.replans().values()
        if replan.preview is not None
        for operation in (replan.preview, replan.admitting)
    }
    assert pairs
    context_fields = {"recovery_task_id", "recovery_task_hash"}
    for operation in pairs:
        _required, allowed = PortfolioResearchOperationRequest.field_contract(cast(Any, operation))
        assert context_fields <= allowed, operation
    assert "EXPERIMENT_VERIFY_ALL" in pairs
    for operation in {"CRO_REVIEW"}:
        _required, allowed = PortfolioResearchOperationRequest.field_contract(cast(Any, operation))
        assert not context_fields <= allowed, operation


# Its last request raises an inner KeyError on purpose, to prove it is not read as an
# unknown Task.
@pytest.mark.untyped_failure
def test_the_view_refuses_an_unknown_task_and_a_missing_query_typed(
    live: LocalPortfolioWebSession,
    monkeypatch,
    capsys,
) -> None:

    from alphalattice.interface.local_application.cli import main

    unknown = "00000000-0000-4000-8000-000000000000"
    for route in ("/api/status", "/api/tasks/recovery"):
        status, _, body = _request(live, route)
        assert status == 400 and b"handler_failed" not in body
        status, _, body = _request(live, route + "?task_id=not-a-uuid")
        assert status == 400
        invalid_id = json.loads(body)
        assert invalid_id["failure_code"] == "local_web.task_id_invalid"
        assert invalid_id.get("error_info", {}).get("reason") == "local_web.task_id_invalid"
        status, _, body = _request(live, route + "?task_id=" + unknown)
        answer = json.loads(body)
        assert status == 404
        assert answer["failure_code"] == "task_control.task_not_found"
        assert answer.get("error_info", {}).get("reason") == "task_control.task_not_found"
        assert answer["error_info"]["category"] == "NOT_FOUND"
        assert answer["next_action"] == "DISCOVER_TASK_IN_CURRENT_WORKSPACE"
        assert answer["next_requests"] == {
            "tasks": {"operation": "TASKS"},
            "history": {"operation": "RESEARCH_HISTORY"},
        }
        assert "KeyError" not in body.decode()

    for noun in ("task", "recovery"):
        assert (
            main(
                ["--workspace", str(live.workspace), "--view", "full", noun, "show", unknown],
                serve=lambda _: 99,
            )
            == 2
        )
        answer = json.loads(capsys.readouterr().out)["data"]
        assert answer["failure_code"] == "task_control.task_not_found"
        assert answer["next_action"] == "DISCOVER_TASK_IN_CURRENT_WORKSPACE"

    def inner_failure(*args, **kwargs):
        raise KeyError("missing execution, not missing Task")

    monkeypatch.setattr(live.dispatcher, "status", inner_failure)
    status, _, body = _request(live, "/api/status?task_id=" + unknown)
    assert status == 400 and b"task_control.task_not_found" not in body


def test_a_cancelled_verification_sweep_offers_and_runs_its_replan(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """CONTRACT: the cancelled sweep's saved recovery admits a new sweep, not a resume."""

    from alphalattice.interface.local_application.cli import main

    held = _Held(_Resolver(_resolved()))
    live = _service(tmp_path, held, "qa-sweep-replan")
    live.start()

    def cli(*arguments: str) -> tuple[int, dict[str, Any]]:
        code = main(
            ["--workspace", str(live.workspace), "--view", "full", *arguments], serve=lambda _: 99
        )
        captured = capsys.readouterr()
        assert not captured.err
        return code, json.loads(captured.out)

    try:
        _json(live, "/api/run", method="POST", payload={})
        assert held.entered.wait(30)
        task_id = _json(live, "/api/experiments/verify-all", method="POST", payload={})["task_id"]
        assert _view(live, task_id)["lifecycle"] == "QUEUED"
        _json(live, "/api/cancel", method="POST", payload={"task_id": task_id})
        stopped = tmp_path / "stopped.json"
        code, saved = cli("recovery", "show", task_id, "--output", str(stopped))
        assert code == 0 and saved["data"]["lifecycle"] == "CANCELLED", saved
        action = _actions(saved["data"])["REPLAN"]
        assert (action["operation"], action["available"], action["admits"]) == (
            "EXPERIMENT_VERIFY_ALL",
            True,
            True,
        ), action
        assert "new Task" in action["expected_effect"]
        version = saved["data"]["task_record_hash"]
        assert saved["data"]["next_requests"]["replan"] == {
            "operation": "EXPERIMENT_VERIFY_ALL",
            "recovery_task_id": task_id,
            "recovery_task_hash": version,
        }
        stale = _json(
            live,
            "/api/experiments/verify-all",
            method="POST",
            payload={
                "recovery_task_id": task_id,
                "recovery_task_hash": fixture_digest("stale recovery task"),
            },
        )
        assert stale["failure_code"] == "local_application.confirmation_stale"
        code, admitted = cli("request", "--from", str(stopped), "--action", "replan")
        assert code == 3 and admitted["data"]["lifecycle"] == "QUEUED", admitted
        new_id = admitted["data"]["task_id"]
        assert new_id != task_id
        links = live.session.task_control_registry.recovery_links(UUID(task_id))
        assert len(links) == 2
        assert links[-1].source_record_hash == version
        assert str(links[-1].successor_task_id) == new_id
        assert links[-1].admission_request == {"operation": "EXPERIMENT_VERIFY_ALL"}
        original = _view(live, task_id)
        assert original["lifecycle"] == "CANCELLED" and original["task_record_hash"] == version
        assert _view(live, new_id)["task_kind"] == original["task_kind"]
        held.release.set()
        live.dispatcher.drain_for_tests()
        assert _view(live, new_id)["lifecycle"] == "SUCCEEDED"
        assert _view(live, task_id)["lifecycle"] == "CANCELLED"
        assert _view(live, task_id)["attention"]["successor_task_id"] == new_id
    finally:
        held.release.set()
        live.stop()


class _BlocksOnce:
    """A real typed Portfolio refusal once, then the same installed inputs resolve normally."""

    def __init__(self, inner: _Resolver) -> None:
        self.inner = inner
        self.block_next = True
        self.entered = threading.Event()
        self.release = threading.Event()

    @property
    def strategy_catalog_hash(self) -> str:
        return self.inner.strategy_catalog_hash

    def resolve_authorities(self, **kwargs: Any) -> Any:
        return self.inner.resolve_authorities(**kwargs)

    def installed_packages(self) -> Any:
        return self.inner.installed_packages()

    def resolve(self, **kwargs: Any) -> Any:
        if self.block_next:
            self.block_next = False
            raise EligiblePoolShort("portfolio_strategy_lab.eligible_pool_short:2024-01-03")
        self.entered.set()
        if not self.release.wait(timeout=30):
            raise TimeoutError("successor gate was not released by its test")
        return self.inner.resolve(**kwargs)


def test_a_replan_preview_and_admission_link_a_distinct_successor_across_restart(
    tmp_path: Path,
) -> None:
    """A blocked source stays pending through preview/admission until its child succeeds."""
    workspace_id = "qa-recovery-successor"
    resolver = _BlocksOnce(_Resolver(_resolved()))
    live = _service(tmp_path, resolver, workspace_id)
    live.start()

    def decision_for(task_id: str, session: LocalPortfolioWebSession) -> dict[str, Any] | None:
        return next(
            (
                decision
                for decision in _json(session, "/api/decisions")["decisions"]
                if decision.get("kind") == "STOPPED_TASK" and decision.get("task_id") == task_id
            ),
            None,
        )

    try:
        source_answer = _json(live, "/api/run", method="POST", payload={})
        source_id = source_answer["task_id"]
        live.dispatcher.drain_for_tests()  # type: ignore[union-attr]
        source_before = _view(live, source_id)
        assert source_before["lifecycle"] == "BLOCKED"
        source_hash = source_before["task_record_hash"]
        assert source_before["attention"]["unresolved"] is True
        assert decision_for(source_id, live) is not None

        recovery_request = source_before["next_requests"]["replan"]
        assert recovery_request["recovery_task_id"] == source_id
        assert recovery_request["recovery_task_hash"] == source_hash
        preview = live.operations.execute(  # type: ignore[union-attr]
            PortfolioResearchRequestDocument.model_validate(recovery_request).to_operation_request()
        )
        preview_request = preview["next_requests"]["run"]
        assert preview_request["recovery_task_id"] == source_id
        assert preview_request["recovery_task_hash"] == source_hash
        preview_links = live.session.task_control_registry.recovery_links(  # type: ignore[union-attr]
            UUID(source_id)
        )
        assert len(preview_links) == 1 and preview_links[0].successor_task_id is None
        assert "recovery_task_id" not in preview_links[0].admission_request
        assert "recovery_task_hash" not in preview_links[0].admission_request
        assert decision_for(source_id, live) is not None

        admitted = live.operations.execute(  # type: ignore[union-attr]
            PortfolioResearchRequestDocument.model_validate(preview_request).to_operation_request()
        )
        successor_id = admitted["task_id"]
        assert successor_id != source_id
        assert resolver.entered.wait(timeout=30)
        source_after_admission = _view(live, source_id)
        assert source_after_admission["task_record_hash"] == source_hash
        assert source_after_admission["lifecycle"] == "BLOCKED"
        assert source_after_admission["attention"]["unresolved"] is True
        assert decision_for(source_id, live) is not None

        resolver.release.set()
        live.dispatcher.drain_for_tests()  # type: ignore[union-attr]
        successor = _view(live, successor_id)
        assert successor["lifecycle"] == "SUCCEEDED"
        source_after_success = _view(live, source_id)
        assert source_after_success["task_record_hash"] == source_hash
        assert source_after_success["lifecycle"] == "BLOCKED"
        assert source_after_success["attention"]["unresolved"] is False
        assert source_after_success["attention"]["resolution"] == "SUCCESSOR_SUCCEEDED"
        assert source_after_success["attention"]["successor_task_id"] == successor_id
        successor_read = {"successor": {"operation": "STATUS", "task_id": successor_id}}
        assert source_after_success["next_requests"] == successor_read, source_after_success
        assert decision_for(source_id, live) is None
        # Resolved, the stop leaves the unfinished list, and its read leads to its successor.
        status = _json(live, f"/api/status?task_id={source_id}")
        assert status["next_requests"]["successor"]["task_id"] == successor_id, status
        assert source_id not in str(_json(live, "/api/tasks/guardian")["tasks"])
        links = live.session.task_control_registry.recovery_links(  # type: ignore[union-attr]
            UUID(source_id)
        )
        successor_link = next(link for link in links if link.successor_task_id is not None)
        assert str(successor_link.successor_task_id) == successor_id

        live.stop()
        restarted = _service(tmp_path, _Resolver(_resolved()), workspace_id)
        restarted.start()
        try:
            refetched = _view(restarted, source_id)
            assert refetched["task_record_hash"] == source_hash
            assert refetched["attention"]["resolution"] == "SUCCESSOR_SUCCEEDED"
            assert refetched["attention"]["successor_task_id"] == successor_id
            assert decision_for(source_id, restarted) is None
        finally:
            restarted.stop()
    finally:
        resolver.release.set()
        live.stop()


def test_every_declared_failure_keeps_its_owner_words_in_task_recovery():
    """Any declared refusal keeps its explanation when read as a Task stop."""
    from alphalattice.capabilities.domain_contracts.project_layout import (
        REFUSAL_WORDS_RESOURCE,
        runtime_json,
    )
    from alphalattice.control.product_host.composition.task_recovery import stop_detail

    unknown = stop_detail("evidence_install", "owner.future_stop", "TASK_CONTROL")
    for code in runtime_json(REFUSAL_WORDS_RESOURCE):
        assert stop_detail("evidence_install", code, "TASK_CONTROL") != unknown, code

    from alphalattice.control.product_host.composition.operation_route_families import (
        WorkspaceOperationCall,
    )
    from alphalattice.control.product_host.composition.task_operations import execute
    from alphalattice.interface.local_application.cli_contract import refusal_words

    task_id = uuid4()
    task_hash = fixture_digest("budget-stopped task")
    code = "spawn.tree_memory_limit"
    detail = refusal_words(code)["detail"]
    statuses = iter(
        [
            {
                "lifecycle": "RECOVERY_REQUIRED",
                "latest_failure_code": code,
                "detail": detail,
                "resume_refusal": None,
            },
            {"lifecycle": "RUNNING"},
        ]
    )

    def recover(kind, *, expected_task_hash):
        assert (kind, expected_task_hash) == (task_id, task_hash)
        return (task_id,)

    operations = SimpleNamespace(
        status=lambda _: next(statuses),
        _stale_confirmation=lambda request, status: None,
        recover_task=recover,
    )
    request = PortfolioResearchOperationRequest(
        operation="RECOVER", task_id=task_id, expected_task_hash=task_hash
    )
    resumed = execute(WorkspaceOperationCall(cast(Any, operations), request, "HUMAN"))
    assert resumed is not None
    assert resumed["lifecycle"] == "RUNNING"
    assert resumed["resumed_task_ids"] == [str(task_id)]
    assert resumed["previous_stop"] == {"code": code, "detail": detail}


class _Unloaded(ModuleType):
    """A command module that must not load: any name read from it fails the test."""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"{self.__name__} was loaded for {name}")


@pytest.mark.proves("composition.recovery_catalog_loads_only_the_resumed_kind")
def test_the_recovery_catalog_keys_capture_and_data_update_without_their_modules(monkeypatch):
    """Recovery names the Host's own kinds and loads a command's module only when that kind is
    built, so an unrelated recovery reads neither input capture nor the data update."""
    for name in (
        "alphalattice.control.product_host.maintenance.data_update",
        "alphalattice.control.product_host.research_authoring.input_revisions",
        "alphalattice.control.product_host.data_preparation.input_capture",
    ):
        monkeypatch.setitem(sys.modules, name, _Unloaded(name))
    operations = SimpleNamespace(
        has_portfolio=False, has_data_update=True, manifests=None, file_recoveries={}
    )
    owner = SimpleNamespace(
        operations=operations,
        workspace_manifest=SimpleNamespace(data_update=object()),
        session=SimpleNamespace(task_control_registry=SimpleNamespace(tasks=list)),
        review=None,
    )
    commands = LocalPortfolioWebSession._recovery_commands(cast(Any, owner))
    assert CAPTURE_TASK_KIND in commands and WORKSPACE_DATA_UPDATE_TASK_KIND in commands


@pytest.mark.proves("product_host.a_study_sent_again_waits_or_names_its_recovery")
def test_a_study_sent_again_after_a_restart_is_waited_for_or_names_its_recovery() -> None:
    """Two studies a killed Host left: while the first resumes, the second waits its turn and is
    answered as queued work with its words; once no command holds it, by its recovery."""
    from alphalattice.control.product_host.composition.research_experiments import (
        ResearchExperimentApplication,
    )
    from alphalattice.interface.local_application.answers import stopped_problem
    from alphalattice.interface.local_application.cli_contract import outcome_of

    first, second = (
        SimpleNamespace(
            task_id=uuid4(),
            task_kind="research_experiment",
            lifecycle=TaskLifecycle.RECOVERY_REQUIRED,
            failure_code="TASK_WRITER_INTERRUPTED",
        )
        for _ in range(2)
    )
    started, release = threading.Event(), threading.Event()

    def execute(task_id: UUID, *, expected_task_hash: str | None = None) -> None:
        started.set()
        assert release.wait(10)

    port = SimpleNamespace(
        tasks=lambda: (first, second), may_start=lambda _: True, turn_stamp=lambda: ("|",)
    )
    dispatcher = LocalBackgroundDispatcher(cast(Any, port))  # one worker: the second waits
    application = cast(Any, object.__new__(ResearchExperimentApplication))
    application.dispatcher = dispatcher
    command = cast(Any, SimpleNamespace(command_kind="research_experiment", execute=execute))
    try:
        dispatcher.resume({"research_experiment": command})
        assert started.wait(10)
        waiting = application._existing_task_answer(second)
        assert (waiting["lifecycle"], waiting["failure_code"]) == ("QUEUED", None)
        assert outcome_of(waiting) == "PENDING" and "its turn" in waiting["detail"]
        assert waiting["task_id"] == str(second.task_id) and stopped_problem(waiting) is None
        release.set()
        dispatcher.drain_for_tests()
        stopped = application._existing_task_answer(second)
        assert stopped["lifecycle"] == "RECOVERY_REQUIRED" and stopped_problem(stopped) is None
        assert stopped["detail"].startswith("The writer stopped")
        assert stopped["next_requests"] == {
            "recovery": {"operation": "TASK_RECOVERY", "task_id": str(second.task_id)}
        }
    finally:
        release.set()
        dispatcher.close(timeout=10)
