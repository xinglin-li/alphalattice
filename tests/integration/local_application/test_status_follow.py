"""A follow learns when its Task moves on: STATUS may wait on the Host for the
Task's next stage or lifecycle, and the CLI's `--wait` asks it to instead of polling.

For the UI line's suite: tests/integration/local_application/test_status_follow.py.
"""

from __future__ import annotations

import io
import itertools
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from collections.abc import Mapping
from contextlib import chdir, nullcontext
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any, ClassVar, cast
from unittest import mock
from uuid import UUID, uuid4

import pytest

from alphalattice.capabilities.domain_contracts import project_layout, spawn, waits
from alphalattice.capabilities.domain_contracts.project_layout import command_prefix
from alphalattice.control.product_host.composition.evidence_review_application import (
    BUNDLE_CATEGORY,
)
from alphalattice.control.product_host.composition.evidence_review_bundles import (
    analyst_reads_answer,
    set_analyst_reads,
)
from alphalattice.control.product_host.composition.goals import GoalApplication
from alphalattice.control.product_host.composition.plain_refusals import explain
from alphalattice.control.product_host.composition.portfolio_research_operations import (
    PortfolioResearchOperations,
)
from alphalattice.control.product_host.composition.research_experiments import (
    lifecycle_study_answer,
)
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceModelTrainingInput,
)
from alphalattice.control.task_control.contracts import TaskLifecycle
from alphalattice.evidence.alternative_evidence.publication.artifacts import (
    AlternativeEvidenceArtifactStore,
)
from alphalattice.interface.local_application import (
    cli_contract,
    host_lookup,
    native_bridge,
    native_setup,
    retrieval_environment,
)
from alphalattice.interface.local_application import client as client_module
from alphalattice.interface.local_application import request_offers as request_offers
from alphalattice.interface.local_application.answer_heads import PRINT_BYTES
from alphalattice.interface.local_application.cli import command_parser, main
from alphalattice.interface.local_application.cli_contract import (
    client_failure,
    client_refusal,
    command,
    outcome_of,
)
from alphalattice.interface.local_application.failure_codes import public_failure
from alphalattice.interface.local_application.portfolio_research import (
    LEAD_STEP_OPERATIONS,
    LocalApplicationError,
    PortfolioResearchOperationRequest,
)
from alphalattice.interface.local_application.questions import (
    AnalystReadLimit,
    analyst_subagent_minutes,
)
from alphalattice.interface.local_application.review_evidence import (
    NOTHING_TO_ANSWER,
    REVIEW_DETAIL,
)
from alphalattice.interface.local_application.thin_cli import HostContact
from alphalattice.interface.local_application.tool_lines import Door, turned
from alphalattice.kernel.config import AGENT_HOSTS, AgentHost, AppBehavior, agent_hosts
from alphalattice.protocols.actor_execution.bundles import (
    AgentBundleRecord,
    bundle_directory_key,
    bundle_slot,
)
from devtools.architecture.answer_continuations import request_line
from tests._support.goal_stores import goal_store
from tests._support.identity_fixtures import fixture_digest


@pytest.mark.parametrize("wait", [0, -1, 20.5, True, "5"])
def test_a_status_wait_outside_zero_to_twenty_seconds_is_refused(wait: Any) -> None:
    with pytest.raises(LocalApplicationError, match="wait_seconds_invalid"):
        PortfolioResearchOperationRequest(operation="STATUS", task_id=uuid4(), wait_seconds=wait)


@pytest.mark.proves("local_application.one_command_prints_within_an_agents_inline_read")
def test_the_follow_asks_the_host_to_wait_instead_of_polling(
    capsys, monkeypatch, tmp_path, native_host_services
) -> None:
    monkeypatch.setenv("ALPHALATTICE_SHELL", "posix")  # shlex replays the printed line
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "session-1")
    monkeypatch.delenv("CODEX_THREAD_ID", raising=False)
    output = tmp_path / "answer.json"
    with pytest.raises(KeyboardInterrupt):
        _wait_with_output(tmp_path, monkeypatch, [KeyboardInterrupt()])
    first = json.loads(capsys.readouterr().err.splitlines()[0])
    admission = json.loads(output.read_text("utf-8"))
    assert first["task_id"] == admission["task_id"] and first["output_file"] == str(output)
    reads = [dict(admission, status=state, lifecycle=state) for state in ("RUNNING", "SUCCEEDED")]
    resumed = _Admitting(admission, reads, tmp_path)
    exchange = resumed.exchange

    def with_receipt(document):
        receipt = json.loads(capsys.readouterr().err.splitlines()[0])
        assert receipt["task_id"] == document["task_id"] and "output_file" not in receipt
        return exchange(document)

    resumed.exchange = with_receipt
    monkeypatch.setattr(client_module, "LocalResearchClient", lambda *a, **k: resumed)
    assert main(shlex.split(first["read"])[1:], serve=lambda _: pytest.fail("no serve")) == 0
    final = json.loads(capsys.readouterr().out)["data"]
    assert final["lifecycle"] == "SUCCEEDED" and len(resumed.sent) == 2
    assert all(
        d["operation"] == "STATUS" and d["task_id"] == admission["task_id"] for d in resumed.sent
    )
    assert json.loads(output.read_text("utf-8")) == admission
    task_id = str(uuid4())
    sent: list[dict[str, Any]] = []
    running = dict(
        status="RUNNING",
        lifecycle="RUNNING",
        task_id=task_id,
        verified_stage_count=0,
        total_stage_count=2,
    )
    answers = iter(
        [{**running, "current_stage": stage} for stage in ("input", "input", "features")]
        + [dict(running, status="SUCCEEDED", lifecycle="SUCCEEDED", detail="Judge the next.")]
    )

    class _Client:
        workspace = Path("workspace")  # every client names one

        def request(self, document: dict[str, Any], timeout: float | None = None) -> dict[str, Any]:
            sent.append(document)
            return next(answers)

    unsaid = {"not_given": ["--change"], "detail": "Say what changed with `--change`."}
    admitted = {"status": "ADMITTED", "task_id": task_id, "lifecycle": "QUEUED", **unsaid}
    paced: list[float] = []
    monkeypatch.setattr(waits, "pause", lambda seconds, **_: paced.append(seconds))
    final = client_module._follow(_Client(), admitted, 60)  # type: ignore[arg-type]
    assert final["lifecycle"] == "SUCCEEDED" and final["admission"] == admitted
    said = f"{unsaid['detail']} Judge the next."
    assert final["detail"] == said, "what only its agent can say stands before the end's own"
    assert all(d["operation"] == "STATUS" and 0 < d["wait_seconds"] <= 20 for d in sent)
    # Only the unchanged read that came back at once waits, out to a second, before the next.
    assert len(sent) == 4 and len(paced) == 1 and 0.9 < paced[0] <= 1.0
    # Its first line tells the agent this call is the wait, and its host's way to wait for it.
    first, *progress = map(json.loads, capsys.readouterr().err.splitlines())
    assert first["follow"]["operation"] == "STATUS" and "do not poll" in first["returns"]
    assert first["task_id"] == task_id and "output_file" not in first
    assert "--max-wait" in first["returns"]  # one bounded foreground call
    assert [line["current_stage"] for line in progress] == ["input", "features", None]
    assert [line["state"] for line in progress[:2]] == [["RUNNING", 0, 2]] * 2
    # On Codex it names both ways: the queued wake when idle, this one call under a goal.
    codex = AGENT_HOSTS["codex"].follow
    assert "--notify codex-queue" in codex and "get_goal" in codex
    # A long follow's progress lines and its compact or summary answer together fit one inline
    # read: past their share the progress says once that the rest is left out, and the answer
    # leads with its step and names each part it leaves out.
    moves = [{**running, "current_stage": f"stage_{i:02d}_" + "s" * 900} for i in range(60)]
    ended = {
        **running,
        "status": "SUCCEEDED",
        "lifecycle": "SUCCEEDED",
        "next_action": "READ_THE_BOOK",
        **{f"part_{i:02d}": "p" * 1_500 for i in range(30)},
    }
    monkeypatch.setattr(client_module, "pause", lambda _s: None)
    for view in ("compact", "summary"):
        stub = _Admitting({}, [*moves, ended], tmp_path)
        monkeypatch.setattr(client_module, "attached", lambda *a, stub=stub, **k: stub)
        command = ["--workspace", str(tmp_path), "--view", view, "task", "show", task_id, "--wait"]
        assert main(command, serve=lambda _: pytest.fail("no serve")) == 0
        printed = capsys.readouterr()
        lines = [json.loads(line) for line in printed.err.splitlines()]
        assert lines[-1]["progress"] == "WITHHELD" and len(lines) < len(moves)
        total = len(printed.err.encode()) + len(printed.out.encode())
        assert total <= client_module.PRINTED_BYTES < 30_000, (view, total)
        answer = json.loads(printed.out)
        assert (answer["status"], answer["next_action"]) == ("SUCCEEDED", "READ_THE_BOOK")
        assert answer.get("omitted_sections"), view
        assert client_module._PRINT.get() is None


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ({"status": "QUEUED", "task_id": "t"}, "PENDING"),
        ({"status": "RUNNING", "task_id": "t"}, "PENDING"),
        ({"lifecycle": "DEFERRED"}, "PENDING"),
        ({"status": "DEFERRED", "failure_code": "data.daily_bar_not_final"}, "PENDING"),
        (
            {"status": "REFUSED", "failure_code": "workspace_data_update.retry_not_due"},
            "REFUSED",
        ),
        ({"lifecycle": "REVIEW_PENDING"}, "PENDING"),
        ({"status": "CANCEL_REQUESTED"}, "PENDING"),
        ({"lifecycle": "RECOVERY_REQUIRED"}, "PENDING"),
        ({"status": "BLOCKED"}, "REFUSED"),
        ({"lifecycle": "CANCELLED"}, "REFUSED"),
        ({"status": "FEATURE_TRIAL", "state": "RUNNING"}, "PENDING"),
        (
            {"status": "FEATURE_TRIAL", "state": "STOPPED", "stopped": {"failure_code": "x"}},
            "REFUSED",
        ),
        ({"status": "FEATURE_TRIAL", "state": "COMPLETED"}, "OK"),
        ({"status": "ADMITTED", "task_id": "t"}, "PENDING"),
        ({"status": "EXPERIMENT_PUBLISHED", "lifecycle": "SUCCEEDED"}, "OK"),
        ({"status": "SUCCEEDED", "lifecycle": "SUCCEEDED"}, "OK"),
    ],
    ids=[
        "queued",
        "running",
        "deferred-lifecycle",
        "deferred-provider-reason",
        "retry-too-early",
        "review-pending",
        "cancel-requested",
        "recovery-required",
        "blocked",
        "cancelled",
        "feature-trial-running",
        "feature-trial-stopped",
        "feature-trial-completed",
        "admitted",
        "experiment-published",
        "succeeded",
    ],
)
def test_an_outcome_reads_the_task_state_wherever_the_answer_writes_it(
    body: dict[str, Any], expected: str
) -> None:
    """requirement: work that waits, runs or awaits a decision is pending, in
    ``lifecycle`` or in ``status`` as readbacks write it; a blocked or cancelled Task and a
    stopped trial are refused; nothing unfinished answers OK."""

    assert outcome_of(body) == expected


def test_a_wait_follows_the_task_the_answer_started_and_stops_for_a_decision() -> None:
    """requirement: a Portfolio promotion names the new Alpha Task it started; the
    follow reads that Task, not the finished one the request was about, keeps the admission's
    next requests when the last read offers none, and stops at a review a wait cannot pass."""

    old, new = str(uuid4()), str(uuid4())
    sent: list[dict[str, Any]] = []
    answers = iter(
        [
            {"lifecycle": "RUNNING", "task_id": new},
            {"lifecycle": "REVIEW_PENDING", "task_id": new},
        ]
    )

    class _Client:
        workspace = Path("workspace")  # every client names one

        def request(self, document: dict[str, Any], timeout: float | None = None) -> dict[str, Any]:
            sent.append(document)
            return next(answers)

    promote = {"operation": "EXPERIMENT_PROMOTE", "task_id": old}
    requests = {
        "task": {"operation": "STATUS", "task_id": new},
        "alpha": {"operation": "EXPERIMENT_READBACK", "task_id": new},
        "promote": promote,
    }
    admitted = {
        "status": "UPSTREAM_PROMOTION_ADMITTED",
        "task_id": new,
        "follow_task_id": new,
        "promoted_from_task_id": old,
        "next_requests": requests,
    }
    final = client_module._follow(_Client(), admitted, 60)  # type: ignore[arg-type]
    assert [d["task_id"] for d in sent] == [new, new]
    assert final["lifecycle"] == "REVIEW_PENDING" and final["admission"] == admitted
    assert final["next_requests"] == requests
    assert outcome_of(final) == "PENDING"


class _Stub:
    """A client whose Host may be gone for a moment, as a restart leaves it."""

    workspace = Path("workspace")
    workspace_purpose = None
    connection: SimpleNamespace | None = None
    timeout = goal = None

    def __init__(self, answers: list[Any]) -> None:
        self.answers, self.sent, self.published = iter(answers), [], []

    def request(self, document: dict[str, Any], timeout: float | None = None) -> dict[str, Any]:
        self.sent.append(document)
        answer = next(self.answers)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    def publish_event(self, document: dict[str, Any]) -> dict[str, Any]:
        self.published.append(document)
        return {"status": "RECORDED"}


@pytest.mark.proves("local_application.strategy_build_bounds_host_reconnect")
@pytest.mark.parametrize(
    ("launch", "returns_after", "new_host", "request_timeout", "loss"),
    [
        pytest.param(None, None, False, None, None, id="ordinary-wait-through-restart"),
        pytest.param("foreground", None, False, None, None, id="foreground-host-ended"),
        pytest.param("detached", 31.0, True, None, None, id="detached-host-restarts"),
        pytest.param(
            "detached", None, True, None, "replacement-timeout", id="detached-replacement-times-out"
        ),
        pytest.param("detached", None, False, None, None, id="detached-host-does-not-return"),
        pytest.param("detached", 3.0, False, None, None, id="same-host-answers-again"),
        pytest.param("foreground", 12.0, False, 10.0, None, id="foreground-short-request-timeout"),
        pytest.param("foreground", None, False, 2.0, "timeout", id="foreground-timeout-to-cap"),
        pytest.param("foreground", 0.5, False, 2.0, None, id="foreground-immediate-status"),
        pytest.param("detached", None, False, None, "budget", id="review-host-stopped-by-budget"),
        pytest.param("detached", None, False, None, "idle", id="review-host-stopped-idle"),
        pytest.param("foreground", None, False, None, "crash", id="review-host-crashed"),
        pytest.param("detached", None, False, None, "kill", id="review-host-killed"),
    ],
)
def test_the_waiter_never_ends_on_a_timer_and_waits_out_a_host_restart(
    monkeypatch, tmp_path, launch, returns_after, new_host, request_timeout, loss
) -> None:
    if launch is None:
        _assert_ordinary_wait_through_host_restart(monkeypatch)
    else:
        _assert_strategy_build_after_host_loss(
            monkeypatch, tmp_path, launch, returns_after, new_host, request_timeout, loss
        )


def _assert_ordinary_wait_through_host_restart(monkeypatch) -> None:
    """requirement (WK): without --max-wait the follow waits until the Task ends, a
    Host that stopped or restarted included, and ends with one line: the event and its read."""

    from alphalattice.interface.local_application import thin_cli

    assert thin_cli.select(["first-use", "prepare", "--max-wait", "60"], Path.cwd()) is None
    task_id = str(uuid4())
    running = {"status": "RUNNING", "lifecycle": "RUNNING", "task_id": task_id}
    ended = {"status": "SUCCEEDED", "lifecycle": "SUCCEEDED", "task_id": task_id}
    lost = client_module.LocalResearchClientError("local_client.service_not_running")
    stub = _Stub(
        [running, lost, {"status": "REFUSED", "refused": "local_web.external_token_invalid"}, lost]
    )
    build = "0.2.12", "blake3:" + "a" * 64
    on_disk = [(1, 1, 1, 1, 1)]  # every input's stamp, as the file-trust owner reads it
    monkeypatch.setattr(
        thin_cli.FileDigestTrust, "stamp", staticmethod(lambda _path, **_: on_disk[0])
    )
    thin_cli._build.cache_clear()  # a new waiter process: no build read and no stamp accepted
    thin_cli._process_stamp.cache_clear()
    accepted = thin_cli._read_stamp()
    monkeypatch.setattr(thin_cli, "host_build", lambda: build)
    monkeypatch.setattr(thin_cli, "host_build_stamp", lambda: accepted)  # the build it would hash
    assert thin_cli.matches_host_build(*build, accepted)  # the waiter takes its build by stamp
    on_disk[0] = (2, 2, 2, 2, 2)  # an ordinary checkout update; a restarted Host publishes it
    changed = thin_cli._read_stamp()
    assert changed != accepted
    records = {}
    for port, (version, code, stamp) in enumerate(
        [(build[0], "blake3:" + "b" * 64, changed), (None, None, None), (*build, None)], start=40001
    ):
        descriptor = client_module.LocalResearchConnection(
            workspace=str(stub.workspace.resolve()),
            workspace_id="test",
            url=f"http://127.0.0.1:{port}",
            instance="0" * 32,
            token="0" * 32,
            build_version=version,
            build_code=code,
            build_stamp=stamp,
        )
        records[descriptor.url] = descriptor
    discovery = iter(records.values())
    contacted = []

    def read(_path):
        record = next(discovery)
        return json.loads(record.to_json())

    def answer(replacement, document, **_options):
        contacted.append(replacement.connection.url)
        assert document["operation"] == "STATUS"
        return ended

    monkeypatch.setattr(client_module.time, "sleep", lambda _s: None)
    monkeypatch.setattr(thin_cli, "read_host_endpoint", read)
    monkeypatch.setattr(client_module.LocalResearchClient, "request", answer)
    admitted = {"status": "TASK_ADMITTED", "task_id": task_id, "lifecycle": "QUEUED"}
    final = client_module._follow(stub, admitted, None)  # type: ignore[arg-type]
    assert contacted == ["http://127.0.0.1:40003"]
    assert final["lifecycle"] == "SUCCEEDED" and outcome_of(final) == "OK"
    event = final["wait_event"]
    assert event["event"] == "ENDED" and event["task_id"] == task_id
    assert "task show" in event["read"] and task_id in event["read"]
    # The installed command and the workspace, as every printed command starts.
    assert event["read"].startswith("alphalattice ") and "--workspace" in event["read"]
    assert len(stub.sent) == 4
    thin_cli._process_stamp.cache_clear()


def _assert_strategy_build_after_host_loss(
    monkeypatch, tmp_path, launch, returns_after, new_host, request_timeout, loss
):
    """A missing Host cannot make a strategy build or review publish a stale Task status."""
    from alphalattice.control.product_host.serving import READY_SECONDS

    task = str(uuid4())
    admission = {"status": "TASK_ADMITTED", "task_id": task, "lifecycle": "QUEUED"}
    running = {"status": "RUNNING", "task_id": task, "lifecycle": "RUNNING"}
    finished = {**running, "status": "SUCCEEDED", "lifecycle": "SUCCEEDED"}
    clock = [0.0]
    reads = []
    controls = []
    lost = (
        "local_client.connection_lost_task_may_still_run"
        if loss in {"budget", "crash"}
        else "local_client.service_not_running"
    )

    class Host:
        workspace = tmp_path
        goal = None
        connection = SimpleNamespace(launch=launch)
        timeout = request_timeout or client_module.DEFAULT_HTTP_WAIT_SECONDS

        def request(self, request, *, timeout=None):
            if request["operation"] == "RESEARCH_STRATEGY_CONTROLS":
                controls.append(self)
                return {"status": "REFUSED" if new_host and self is not replacement else "OK"}
            reads.append(request)
            if request_timeout is not None or (
                loss == "replacement-timeout" and self is replacement
            ):
                # A serving Host can hold STATUS at the same stage until its requested
                # wait ends. The socket has its own, possibly shorter, reply budget.
                response_time = request.get("wait_seconds", 0.0) + 0.25
                socket_budget = max(0.1, min(self.timeout, timeout))
                if (
                    loss in {"timeout", "replacement-timeout"}
                    or response_time > socket_budget
                    or (request_timeout == 10.0 and len(reads) == 1)
                ):
                    clock[0] += socket_budget
                    raise client_module.LocalResearchClientError(
                        "local_client.connection_lost_task_may_still_run"
                    ) from TimeoutError("still waiting for a reply")
                clock[0] += response_time
                return finished if clock[0] >= returns_after else running
            if len(reads) == 1:
                return running
            if (
                returns_after is not None
                and clock[0] >= returns_after
                and (not new_host or self is replacement)
            ):
                return finished
            raise client_module.LocalResearchClientError(lost)

    host, replacement = Host(), Host()

    def reconnect(*_args, **_kwargs):
        if new_host and (returns_after is None or clock[0] >= returns_after):
            return replacement
        raise client_module.LocalResearchClientError("local_client.service_not_running")

    monkeypatch.setattr(client_module.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(
        client_module, "pause", lambda value: clock.__setitem__(0, clock[0] + value)
    )
    monkeypatch.setattr(client_module, "LocalResearchClient", reconnect)
    chain = client_module._Chain(
        host,
        "book_review" if loss else "strategy_build",
        5.0 if loss == "timeout" else 3600.0,
        receipt=lambda *_: None,
    )
    answer = chain.followed("training", admission)
    read = {"operation": "STATUS", "task_id": task}
    assert all({k: v for k, v in item.items() if k != "wait_seconds"} == read for item in reads)
    if returns_after is not None:
        assert answer is None and chain.followed_answer["lifecycle"] == "SUCCEEDED"
        assert chain.send("controls", {"operation": "RESEARCH_STRATEGY_CONTROLS"}) == {
            "status": "OK"
        }
        assert controls == [replacement if new_host else host]
        if request_timeout is None:
            assert clock[0] == returns_after
        else:
            assert len(reads) >= 2 and clock[0] >= returns_after
            expected_wait = 5.0 if request_timeout == 10.0 else None
            assert {item.get("wait_seconds") for item in reads} == {expected_wait}
    elif loss == "timeout":
        assert outcome_of(answer) == "PENDING"
        assert answer.get("wait_status") == "MAX_WAIT_TASK_CONTINUES"
        assert clock[0] == 5.0
    else:
        assert answer["status"] == "REFUSED"
        assert answer["failure_code"] == "local_client.connection_lost_task_may_still_run"
        assert answer["next_requests"]["read"] == read
        assert "lifecycle" not in answer
        assert clock[0] == (0 if launch == "foreground" else READY_SECONDS)
        if loss == "replacement-timeout":
            assert len(reads) > 2


RUN = {"operation": "RUN", "spec": {"strategy_package_id": "fixture"}}
UPDATE = {"operation": "RESEARCH_UPDATE_RUN", "update_plan_hash": "a" * 64}


@pytest.mark.parametrize(
    ("sent", "status", "old_code", "passed_over"),
    [
        pytest.param(None, None, None, None, id="known-in-admission"),
        pytest.param(RUN, "JOINED", "work_stalled", True, id="resumed-task"),
        pytest.param(RUN, "REUSED_IN_FLIGHT", "work_stalled", False, id="stalled-in-flight"),
        pytest.param(UPDATE, "REUSED_IN_FLIGHT", "work_stalled", False, id="stalled-update"),
        pytest.param(UPDATE, "REUSED_IN_FLIGHT", "recovery_required", True, id="recovered-update"),
    ],
)
def test_a_follow_wakes_on_a_new_incident_and_not_on_one_it_began_with(
    monkeypatch, tmp_path, capsys, sent, status, old_code, passed_over
) -> None:
    """requirement (GY2, WK): an incident the Supervisor opens while a Task runs wakes the agent
    following it; one open when the follow began is not news."""

    if sent is not None:
        _a_run_waits_past_the_incident_of_an_earlier_attempt_alone(
            tmp_path, monkeypatch, capsys, sent, status, f"task_runtime.{old_code}", passed_over
        )
        return
    task_id = str(uuid4())
    old = {"key": "a" * 64, "code": "task_runtime.work_stalled"}
    new = {"key": "b" * 64, "code": "task_runtime.liveness_stale"}
    running = {"status": "RUNNING", "lifecycle": "RUNNING", "task_id": task_id}
    stub = _Stub([{**running, "incident": old}, {**running, "incident": new}])
    monkeypatch.setattr(client_module.time, "sleep", lambda _s: None)
    admitted = {
        "status": "TASK_ADMITTED",
        "task_id": task_id,
        "lifecycle": "QUEUED",
        "incident": old,
    }
    final = client_module._follow(stub, admitted, None)  # type: ignore[arg-type]
    assert final["wait_event"]["event"] == "INCIDENT" and final["incident"] == new
    assert len(stub.sent) == 2


def _a_run_waits_past_the_incident_of_an_earlier_attempt_alone(
    tmp_path, monkeypatch, capsys, request, status, old_code, passed_over
) -> None:
    """An earlier attempt's incident is passed over and a later one still ends the wait. A Task
    joined in flight keeps what was found of the attempt that runs, whenever it was found."""
    task = str(uuid4())
    run_at = datetime(2026, 8, 10, 9, tzinfo=UTC)
    before, after = (run_at + timedelta(seconds=by) for by in (-2, 2))
    old = {"key": "a" * 64, "code": old_code, "detected_at": before.isoformat()}
    new = {"key": "b" * 64, "code": "task_runtime.work_stalled", "detected_at": after.isoformat()}
    running = {"status": "RUNNING", "lifecycle": "RUNNING", "task_id": task}
    host = _Admitting(
        {**running, "status": status},
        [{**running, "incident": old}, {**running, "incident": new}],
        tmp_path,
    )
    monkeypatch.setattr(client_module, "LocalResearchClient", lambda *_a, **_k: host)
    monkeypatch.setattr(client_module, "utc_now", lambda: run_at)
    if status == "JOINED":
        request = {**request, "recovery_task_id": task}
    line = request_line(request, tmp_path / "resume.json")
    main(["--workspace", str(tmp_path), *line, "--wait"], serve=lambda _: pytest.fail("no serve"))

    final = json.loads(capsys.readouterr().out)["data"]
    ended_on = new if passed_over else old
    assert final["wait_event"]["event"] == "INCIDENT"
    # An update's compact answer names the event alone.
    assert final.get("incident", ended_on) == ended_on
    assert len(host.sent) == (3 if passed_over else 2)


def test_a_wait_on_each_stage_returns_as_a_stage_is_verified(monkeypatch, capsys) -> None:
    """A wait on each stage returns as a stage is verified; a preparation's listings are said
    as each chunk lands, its preview only once it shows a part the last one said lacked, and a
    Host lost at that read leaves the preview's request for the next status read to ride out."""

    task_id = str(uuid4())
    running = {"status": "RUNNING", "lifecycle": "RUNNING", "task_id": task_id}
    preview = {"operation": "PREPARATION_PREVIEW", "task_id": task_id}
    loading = {**running, "current_stage": "prepare_data", "preview": preview}
    seen = {
        "status": "PREVIEW",
        "task_id": task_id,
        "preliminary": True,
        "state": "25 of 100 listings loaded; preliminary",
        "universe": {"listings": 100, "by_index": {"SP500": 100}},
        "market": {"candidates": 100, "loaded": 25, "listings": [{"symbol": "AAA"}]},
    }
    lost = client_module.LocalResearchClientError("local_client.service_not_running")
    stub = _Stub(
        [
            {
                **loading,
                "verified_stage_count": 1,
                "progress": {"candidates": 100, "raw_ready": 25},
            },
            seen,
            {
                **loading,
                "verified_stage_count": 1,
                "progress": {"candidates": 100, "raw_ready": 50},
            },
            {**seen, "state": "50 of 100 listings loaded; preliminary"},
            {
                **loading,
                "verified_stage_count": 1,
                "progress": {"candidates": 100, "raw_ready": 75},
            },
            lost,
            {**running, "verified_stage_count": 2, "total_stage_count": 5},
            {**running, "verified_stage_count": 3, "total_stage_count": 5},
        ]
    )
    monkeypatch.setattr(client_module.time, "sleep", lambda _s: None)
    held = {**running, "verified_stage_count": 2, "total_stage_count": 5}
    final = client_module._follow(stub, held, None, each_stage=True)  # type: ignore[arg-type]
    event = final["wait_event"]
    assert (event["event"], event["verified_stage_count"]) == ("STAGE_VERIFIED", 3), event
    assert outcome_of(final) == "PENDING"
    assert [sent["operation"] for sent in stub.sent] == [
        "STATUS",
        "PREPARATION_PREVIEW",
        "STATUS",
        "PREPARATION_PREVIEW",
        "STATUS",
        "PREPARATION_PREVIEW",
        "STATUS",
        "STATUS",
    ]
    said = [json.loads(line) for line in capsys.readouterr().err.splitlines()]
    chunks = [line for line in said if "listings_loaded" in line]
    assert [line["listings_loaded"] for line in chunks] == [
        "25 of 100 listings loaded; preliminary",
        "50 of 100 listings loaded; preliminary",
        "75 of 100 listings loaded; preliminary",
    ]
    assert all(line["current_stage"] == "prepare_data" for line in chunks)
    shown = [line.get("preview") for line in chunks]
    assert shown == [client_module.compact_display(seen), None, preview]
    assert all("preview" not in line for line in said if line not in chunks)
    ended = {"status": "SUCCEEDED", "lifecycle": "SUCCEEDED", "task_id": task_id}
    stub = _Stub([{**ended, "verified_stage_count": 5, "total_stage_count": 5}])
    final = client_module._follow(stub, held, None, each_stage=True)  # type: ignore[arg-type]
    assert final["wait_event"]["event"] == "ENDED"
    goal = SimpleNamespace(task_id=None, goal_id=str(uuid4()), max_wait=None, notify=None)
    with pytest.raises(client_module.LocalResearchClientError, match="each_stage_needs_task"):
        client_module._wait(stub, SimpleNamespace(**vars(goal), each_stage=True))  # type: ignore[arg-type]


@pytest.mark.proves("local_application.a_capped_wait_offers_a_wait_that_waits")
@pytest.mark.parametrize("end", ["cap", "cap-null", "cap-explicit", "host-loss", "replacement"])
def test_max_wait_is_the_waiters_only_timer(monkeypatch, tmp_path, capsys, end) -> None:
    """The CLI keeps the follow outcome and reads storage only from its answering Host."""
    task_id = str(uuid4())
    running = {"status": "RUNNING", "lifecycle": "RUNNING", "task_id": task_id}
    if end == "cap-null":
        running["next_action"] = None
    if end == "cap-explicit":
        running["next_action"] = "OPEN_REVIEW"
        running["next_command"] = "alphalattice task show " + task_id
    capped = end.startswith("cap")
    ended = {**running, "status": "SUCCEEDED", "lifecycle": "SUCCEEDED"}
    storage = {"reclaimable_bytes": 7}
    lost = client_module.LocalResearchClientError("local_client.service_not_running")
    shelf = {**ended, "storage": storage}
    stub = _Admitting({}, [running, running if capped else lost, shelf], tmp_path)
    stub.connection = SimpleNamespace(launch="foreground" if end == "host-loss" else "detached")
    replacement = _Admitting({}, [ended, shelf], tmp_path)
    replacement_read = replacement.request
    now = 0.0
    read = stub.request

    def read_replacement(document, timeout=None):
        if document.get("status_section") == "storage":
            assert timeout == 10.0 - now
        return replacement_read(document, timeout)

    monkeypatch.setattr(replacement, "request", read_replacement)

    def request(document, timeout=None):
        nonlocal now
        if capped and document.get("wait_seconds"):
            now += 1.0
        return read(document, timeout)

    monkeypatch.setattr(stub, "request", request)
    monkeypatch.setattr(client_module.time, "monotonic", lambda: now)

    def advance(seconds):
        nonlocal now
        now += seconds

    monkeypatch.setattr(client_module, "pause", advance)
    monkeypatch.setattr(client_module, "attached", lambda *a, **k: stub)
    monkeypatch.setattr(client_module, "LocalResearchClient", lambda *a, **k: replacement)
    output = tmp_path / "answer.json"
    command = ["--workspace", str(tmp_path), "task", "show", task_id, "--wait", "--max-wait"]
    exit_code = main(
        [*command, "1" if capped else "10", "--section", "storage", "--output", str(output)],
        serve=lambda _: pytest.fail("no serve"),
    )
    final = json.loads(output.read_text("utf-8"))
    reported = json.loads(capsys.readouterr().out)
    if end == "replacement":
        assert final.get("storage") == storage and exit_code == 0
        assert reported["data"]["value"] == storage
        assert [d.get("status_section") for d in replacement.sent] == [None, "storage"]
    elif end == "host-loss":
        assert final.get("failure_code") == "local_client.connection_lost_task_may_still_run"
        assert outcome_of(final) == "REFUSED"
        assert "storage" not in final and not replacement.sent
    else:
        assert final.get("wait_status") == "MAX_WAIT_TASK_CONTINUES"
        event = final["wait_event"]
        assert event["event"] == "MAX_WAIT_REACHED" and task_id in event["read"]
        assert final["lifecycle"] == "RUNNING" and outcome_of(final) == "PENDING"
        assert "storage" not in final and exit_code == 3
        if end == "cap-explicit":
            assert reported["next_action"] == "OPEN_REVIEW"
            assert reported["next_command"] == running["next_command"]
            return
        assert reported["next_command"] == reported["next_commands"]["wait"]
        # The wait at its cap leads with its own step: read its status, then the same wait.
        assert final["next_action"] == "READ_ITS_STATUS_AND_WAIT_AGAIN"
        assert reported["next_action"] == "READ_ITS_STATUS_AND_WAIT_AGAIN"
        # Its progress lines bounded only this command's print: the next command counts afresh.
        assert client_module._PRINT.get() is None
        # The offered wait is a command that waits: run as given, it waits at the Host on the
        # Task to its own cap, and ends with the same step; the plain read stays the event's.
        words = shlex.split(reported["next_commands"]["wait"])
        again = _Admitting({}, [running, running, running], tmp_path)
        asked: list[dict[str, Any]] = []

        def waits(document, timeout=None):
            nonlocal now
            asked.append(document)
            if document.get("wait_seconds"):
                now += 1.0
            return _Admitting.request(again, document, timeout)

        monkeypatch.setattr(again, "request", waits)
        monkeypatch.setattr(client_module, "attached", lambda *a, **k: again)
        # It keeps the caller's cap (a host's shell limit) and runs exactly as printed.
        offered = words[words.index("activity") :]
        assert offered[-2:] == ["--max-wait", "1"]
        assert main(["--workspace", str(tmp_path), *offered], serve=lambda _: 99) == 3
        waited = json.loads(capsys.readouterr().out)
        assert any(d.get("wait_seconds") for d in asked), asked
        assert waited["next_action"] == "READ_ITS_STATUS_AND_WAIT_AGAIN"
        assert waited["next_command"] == reported["next_commands"]["wait"]
        assert "--wait" not in shlex.split(event["read"])
    assert [d.get("status_section") for d in stub.sent] == [None, None]
    if not capped:
        return

    admitted = {"status": "TASK_ADMITTED", "task_id": task_id, "lifecycle": "QUEUED"}
    with pytest.raises(client_module.LocalResearchClientError, match="max_wait_invalid"):
        client_module._follow(stub, admitted, 0)  # type: ignore[arg-type]
    # A chain's omitted --max-wait is the hour. Read where its deadline less the clock rounds
    # past that hour (an unmoved coarse clock), its follow takes the deadline, never a refusal.
    now = 496.2857142857143
    monkeypatch.setattr(client_module.time, "monotonic", lambda: now)
    ended = {"status": "SUCCEEDED", "lifecycle": "SUCCEEDED", "task_id": task_id}
    chain = client_module._Chain(_Stub([ended]), "book_review", now + 3600.0)  # type: ignore[arg-type]
    try:
        stopped = chain.followed("book", admitted)
    except client_module.LocalResearchClientError as refused:  # it refused its own deadline
        stopped = refused.args
    assert stopped is None and chain.followed_answer["lifecycle"] == "SUCCEEDED"
    # A goal's wait at its cap, and a Task's whose cap came before its first status, lead with
    # their own step and offer the command that waits again, never the plain read.
    goal = str(uuid4())
    narrative = {
        "status": "GOAL_NARRATIVE",
        "narrative_mark": "0" * 16,
        "state": "OPEN",
        "record": {"tasks": [], "conversation": []},
    }
    stub = _Admitting({}, [narrative] * 4, tmp_path)
    now = 0.0
    read = stub.request

    def request(document, timeout=None):
        nonlocal now
        now += 1.0
        return read(document, timeout)

    monkeypatch.setattr(stub, "request", request)
    monkeypatch.setattr(client_module.time, "monotonic", lambda: now)
    monkeypatch.setattr(client_module.time, "sleep", lambda _s: None)
    monkeypatch.setattr(client_module, "attached", lambda *a, **k: stub)
    line = ["--workspace", str(tmp_path), "activity", "wait", "--goal", goal, "--max-wait", "1"]
    assert main(line, serve=lambda _: 99) == 3
    answer = json.loads(capsys.readouterr().out)
    assert answer["next_action"] == "READ_ITS_STATUS_AND_WAIT_AGAIN"
    offer = ["activity", "wait", "--goal", goal, "--max-wait", "1"]
    assert shlex.split(answer["next_command"])[-6:] == offer

    task = str(uuid4())
    pending = client_module.LocalResearchClientError("local_client.service_not_running")
    pending.__cause__ = TimeoutError()  # its first status still on its way at the cap

    def unanswered(document, timeout=None):
        nonlocal now
        now += 2.0
        raise pending

    monkeypatch.setattr(stub, "request", unanswered)
    line = ["--workspace", str(tmp_path), "activity", "wait", "--task", task, "--max-wait", "1"]
    assert main(line, serve=lambda _: 99) == 3
    answer = json.loads(capsys.readouterr().out)
    assert (answer["status"], answer["next_action"]) == (
        "STILL_RUNNING",
        "READ_ITS_STATUS_AND_WAIT_AGAIN",
    )
    offer = ["activity", "wait", "--task", task, "--max-wait", "1"]
    assert shlex.split(answer["next_command"])[-6:] == offer


def test_a_goal_wait_ends_on_the_next_task_end_it_did_not_see_begin(monkeypatch) -> None:
    """requirement (WK, OP13): `activity wait --goal-id` ends on the first of the goal's Tasks
    to end or need a decision after it began, not on one that had ended before."""

    goal, old, new = str(uuid4()), str(uuid4()), str(uuid4())

    def narrative(*tasks: tuple[str, str]) -> dict[str, Any]:
        return {
            "status": "GOAL_NARRATIVE",
            "narrative_mark": "0" * 16,
            "state": "OPEN",
            "record": {
                "tasks": [{"task_id": t, "state": s} for t, s in tasks],
                "conversation": [],
            },
        }

    stub = _Stub(
        [
            narrative((old, "SUCCEEDED")),
            narrative((old, "SUCCEEDED"), (new, "RUNNING")),
            narrative((old, "SUCCEEDED"), (new, "RECOVERY_REQUIRED")),
        ]
    )
    monkeypatch.setattr(client_module.time, "sleep", lambda _s: None)
    final = client_module._wait_for_goal(stub, goal, None)  # type: ignore[arg-type]
    event = final["wait_event"]
    assert (event["event"], event["task_id"], event["goal_id"]) == ("NEEDS_DECISION", new, goal)
    first = {"operation": "GOAL_NARRATIVE", "goal_id": goal}
    moved = {**first, "wait_seconds": client_module.HOST_WAIT, "goal_seen": "0" * 16}
    assert stub.sent == [first, moved, moved]  # each later read waits at the Host on the mark


def test_a_goal_wait_ends_on_the_next_message_under_the_goal(monkeypatch) -> None:
    """A goal wait ends on the next message under the goal."""

    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.delenv("CODEX_THREAD_ID", raising=False)
    goal = str(uuid4())
    heard = {"observation_id": "o-1", "message_kind": "decision", "agent_id": "lead"}
    assigned = {
        "observation_id": "o-2",
        "message_kind": "assignment",
        "message_id": "assign-1",
        "agent_id": "lead",
        "recipient_id": "child",
    }

    def narrative(*messages: dict[str, Any]) -> dict[str, Any]:
        return {
            "status": "GOAL_NARRATIVE",
            "narrative_mark": "0" * 16,
            "state": "OPEN",
            "record": {"tasks": [], "conversation": list(messages)},
        }

    request = {
        "message_kind": "AGENT_BUNDLE_PREPARE",
        "message_id": "request-0",
        "input_channel": "PRODUCT_OPERATION",
        "agent_id": "lead",
    }
    stub = _Stub([narrative(heard), narrative(heard, request), narrative(heard, request, assigned)])
    monkeypatch.setattr(client_module.time, "sleep", lambda _s: None)
    event = client_module._wait_for_goal(stub, goal, None)["wait_event"]  # type: ignore[arg-type]
    assert len(stub.sent) == 3, "a product request's row ended the wait"
    assert (event["event"], event["message_kind"], event["message_id"]) == (
        "MESSAGE",
        "assignment",
        "assign-1",
    )
    assert (event["sender"], event["recipient"], event["goal_id"]) == ("lead", "child", goal)
    assert "goal show" in event["read"] and goal in event["read"]


def test_a_goal_wait_wakes_only_for_its_own_messages(monkeypatch) -> None:
    """A goal wait wakes only for its own messages."""

    goal = str(uuid4())
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "00000000-0000-4000-8000-0000000000aa")
    monkeypatch.delenv("CODEX_THREAD_ID", raising=False)
    lead = "00000000-0000-4000-8000-0000000000aa"
    own = {"observation_id": "o-1", "message_id": "m-1", "agent_id": lead, "recipient_id": "a"}
    between = {
        "observation_id": "o-2",
        "message_kind": "question",
        "message_id": "m-2",
        "agent_id": "a",
        "recipient_id": "b",
    }
    answer = {
        "observation_id": "o-3",
        "message_kind": "answer",
        "message_id": "m-3",
        "agent_id": "a",
        "reply_to": "m-1",
    }

    def narrative(*messages: dict[str, Any]) -> dict[str, Any]:
        return {
            "status": "GOAL_NARRATIVE",
            "narrative_mark": "0" * 16,
            "state": "OPEN",
            "record": {"tasks": [], "conversation": list(messages)},
        }

    stub = _Stub([narrative(own), narrative(own, between), narrative(own, between, answer)])
    monkeypatch.setattr(client_module.time, "sleep", lambda _s: None)
    event = client_module._wait_for_goal(stub, goal, None)["wait_event"]  # type: ignore[arg-type]
    assert (event["event"], event["message_id"]) == ("MESSAGE", "m-3"), event
    assert len(stub.sent) == 3, "the question between two subagents did not end the wait"


def test_every_waiter_ends_on_a_deferral_with_its_retry_time_and_resume(monkeypatch) -> None:
    """Every waiter ends on a deferral with its retry time and resume."""

    task_id = str(uuid4())
    resume = {"operation": "WORKSPACE_PREPARE_CONFIRM", "preparation_plan_hash": "a" * 64}
    read = {"operation": "WORKSPACE_PREPARE_READBACK", "task_id": task_id}
    deferred = {
        "lifecycle": "DEFERRED",
        "task_id": task_id,
        "retry_after_at": "2026-10-02T17:00:00+00:00",
        "next_requests": {"resume": resume, "read": read},
    }
    monkeypatch.setattr(client_module.time, "sleep", lambda _s: None)
    stub = _Stub([{"lifecycle": "RUNNING", "task_id": task_id}, deferred])
    admitted = {"status": "ADMITTED", "task_id": task_id, "lifecycle": "QUEUED"}
    final = client_module._follow(stub, admitted, None)  # type: ignore[arg-type]
    assert final["wait_event"]["event"] == "DEFERRED" and len(stub.sent) == 2
    assert final["retry_after_at"] == deferred["retry_after_at"]
    assert final["next_requests"] == {"resume": resume, "read": read}
    assert outcome_of(final) == "PENDING"
    # `activity wait --task` on a Task already deferred names the deferral, not an end.
    args = SimpleNamespace(
        task_id=task_id, goal_id=None, max_wait=None, notify=None, each_stage=False
    )
    waited = client_module._wait(_Stub([deferred]), args)  # type: ignore[arg-type]
    assert waited["wait_event"]["event"] == "DEFERRED"
    goal = str(uuid4())

    def narrative(state: str) -> dict[str, Any]:
        return {
            "status": "GOAL_NARRATIVE",
            "narrative_mark": "0" * 16,
            "state": "OPEN",
            "record": {"tasks": [{"task_id": task_id, "state": state}], "conversation": []},
        }

    stub = _Stub([narrative("RUNNING"), narrative("DEFERRED")])
    woke = client_module._wait_for_goal(stub, goal, None)  # type: ignore[arg-type]
    assert (woke["wait_event"]["event"], woke["wait_event"]["task_id"]) == ("DEFERRED", task_id)


def test_a_deferred_tasks_status_names_its_retry_time_and_resume() -> None:
    """requirement: the read a waiter ends on says when a deferred Task's plan may be
    sent again and by which request, as its owner's readback words them, and names that
    readback; a kind with no deferral readback goes on by its recovery view."""

    task_id = uuid4()
    projection = SimpleNamespace(
        task_id=task_id,
        task_kind="workspace_preparation",
        lifecycle=TaskLifecycle.DEFERRED,
        goal_summary=None,
        current_stage="prepare_data",
        verified_stage_count=1,
        total_stage_count=3,
        running_since=None,
        last_activity_at=datetime(2026, 10, 2, 16, tzinfo=UTC),
        cancel_available=True,
        cancel_pending=False,
        queued_next_task_id=None,
        latest_failure_code="data.rate_limited",
        task_record_hash="h" * 64,
    )

    class Registry:
        """A registry whose work items this read does not need."""

        def task_with_work_items(self, task: object) -> None:
            raise KeyError(task)

    class Preparation:
        """The preparation owner's readback of its deferred Task."""

        def readback(self, _task_id: object) -> dict[str, Any]:
            return {
                "status": "DEFERRED",
                "failure_code": "data.rate_limited",
                "progress": {"retry_after_at": "2026-10-02T17:00:00+00:00"},
                "plan_hash": "a" * 64,
                "inputs": None,
            }

    host = PortfolioResearchOperations.__new__(PortfolioResearchOperations)
    host.dispatcher = SimpleNamespace(status=lambda _t: projection, failure=lambda _t: None)  # type: ignore[assignment]
    host.resume_refusal = None
    host.review = None
    host.workspace_session = SimpleNamespace(task_control_registry=Registry())  # type: ignore[assignment]
    host.preparation = Preparation()  # type: ignore[assignment]
    host.review = None  # no Evidence owner: a preparation Task's status reads none (EVRB)
    body = host.status(task_id)
    assert body["lifecycle"] == "DEFERRED"
    assert body["retry_after_at"] == "2026-10-02T17:00:00+00:00"
    assert body["next_requests"] == {
        "resume": {"operation": "WORKSPACE_PREPARE_CONFIRM", "preparation_plan_hash": "a" * 64},
        "read": {"operation": "WORKSPACE_PREPARE_READBACK", "task_id": str(task_id)},
    }
    assert "provider" in str(body["detail"])
    # A preparation's read names its preview, a read to send when the person asks.
    assert body["preview"] == {"operation": "PREPARATION_PREVIEW", "task_id": str(task_id)}
    recovery = {"operation": "TASK_RECOVERY", "task_id": str(task_id)}
    assert host._deferred_way("research_experiment", task_id) == {
        "next_requests": {"recovery": recovery}
    }


def test_a_deferred_tasks_clock_stops_while_it_waits() -> None:
    """A deferred Task's recorded clock stops while it waits, including its listed row."""

    from alphalattice.control.task_control.timing import task_timing

    started = datetime(2026, 10, 2, 9, tzinfo=UTC)
    deferred = SimpleNamespace(
        lifecycle=TaskLifecycle.DEFERRED,
        admitted_at=started - timedelta(seconds=5),
        started_at=started,
        updated_at=started + timedelta(minutes=3),
    )
    later = started + timedelta(hours=4)
    timing = task_timing(deferred, (), now=later)  # type: ignore[arg-type]
    assert timing["running_seconds"] == 180.0, timing
    running = SimpleNamespace(**{**vars(deferred), "lifecycle": TaskLifecycle.RUNNING})
    assert task_timing(running, (), now=later)["running_seconds"] == 4 * 3600.0  # type: ignore[arg-type]


def test_a_remedy_that_resumed_its_task_is_followed_to_the_tasks_end(monkeypatch) -> None:
    """regression (the user's review at 244900d8): `incident remediate --remedy RECOVER
    --wait` answered OK at once, the resumed Task's RUNNING nested in `answer`. The receipt
    names the Task and its lifecycle, so the wait follows the Task to its end."""

    task_id = str(uuid4())
    receipt = {
        "status": "REMEDY_ATTEMPTED",
        "task_id": task_id,
        "lifecycle": "RUNNING",
        "answer": {"task_id": task_id, "lifecycle": "RUNNING"},
    }
    assert outcome_of(receipt) == "PENDING"
    monkeypatch.setattr(client_module.time, "sleep", lambda _s: None)
    stub = _Stub([{"lifecycle": "SUCCEEDED", "task_id": task_id}])
    final = client_module._follow(stub, receipt, None)  # type: ignore[arg-type]
    assert final["wait_event"]["event"] == "ENDED" and stub.sent[0]["task_id"] == task_id


def test_the_compact_view_leaves_out_the_timing_no_decision_reads() -> None:
    """Compact output omits execution timing and retains the person's complete coded question."""
    from alphalattice.interface.local_application.goals import DAILY_NETWORK_ASK

    stage = {"stage_id": "prepare_data", "seconds": 125.0}
    questions = [{"code": "network.daily_updates", "words": DAILY_NETWORK_ASK}]
    shown = client_module.compact_display(
        {
            "status": "RUNNING",
            "lifecycle": "RUNNING",
            "timing": {"stages": [stage] * 50},
            "stage_timing": stage,
            "person_questions": questions,
            **{f"noise_{index}": index for index in range(60)},
        }
    )
    assert "timing" not in shown["data"] and "timing" in shown["omitted_sections"]
    assert shown["data"]["stage_timing"] == stage
    assert shown["data"]["person_questions"] == questions


@pytest.mark.parametrize(
    "overdue, language, timer_failure, operation",
    [
        (False, "en", None, "PLAN"),
        (True, "en", None, "PLAN"),
        (True, "zh", None, "PLAN"),
        (False, "en", "create", "PLAN"),
        (False, "en", "start", "PLAN"),
        (True, "en", None, "RUN"),
    ],
)
def test_a_pending_plan_explains_validation_once_without_changing_json_stdout(
    live, tmp_path, monkeypatch, capsys, overdue, language, timer_failure, operation
):
    """A scheduled validation message leaves the CLI answer intact and closes with the request."""
    from alphalattice.interface.local_application.cli import main

    scheduled, finished = [], []

    def timer(seconds, callback):
        scheduled.append(seconds)
        if timer_failure == "create":
            raise RuntimeError("timer unavailable")

        def start():
            if timer_failure == "start":
                raise RuntimeError("thread unavailable")
            if overdue:
                callback()

        return SimpleNamespace(
            start=start,
            cancel=lambda: finished.append("cancel"),
            join=lambda timeout=None: finished.append("join"),
        )

    monkeypatch.setattr(client_module, "Timer", timer)
    line = request_line({"operation": operation, "spec": {}}, tmp_path / "plan-request.json")
    main(
        [
            "--workspace",
            str(live.workspace),
            "--lang",
            language,
            *line,
        ],
        serve=lambda _: 99,
    )
    captured = capsys.readouterr()
    assert json.loads(captured.out)["operation"] == operation
    assert scheduled == [5.0] and finished == ([] if timer_failure else ["cancel", "join"])
    assert bool(captured.err) is overdue
    if overdue:
        message = json.loads(captured.err)
        assert (message["operation"], message["status"]) == (operation, "VALIDATING")
        assert message["task_id"] is None
        assert message["elapsed_seconds"] >= 0 and message["detail"]
        assert any("\u4e00" <= letter <= "\u9fff" for letter in message["detail"]) is (
            language == "zh"
        )


class _Admitting(_Stub):
    """A client that admits one Task, then answers its STATUS reads."""

    def __init__(self, admitted: dict[str, Any], answers: list[Any], workspace: Any) -> None:
        super().__init__(answers)
        self.admitted, self.workspace = admitted, workspace

    def exchange(self, document: dict[str, Any]) -> tuple[dict[str, Any], bytes]:
        if document["operation"] == "STATUS":
            body = self.request(document)
            return body, json.dumps(body).encode("utf-8")
        self.sent.append(document)
        return dict(self.admitted), json.dumps(self.admitted).encode("utf-8")


def _wait_with_output(
    tmp_path: Any, monkeypatch: Any, answers: list[Any], *, wait: bool = True
) -> tuple[Any, str]:
    from alphalattice.interface.local_application.cli import main as client_main

    task_id = str(uuid4())
    admitted = {"status": "TASK_ADMITTED", "task_id": task_id, "lifecycle": "QUEUED"}
    stub = _Admitting(admitted, answers, tmp_path)
    monkeypatch.setattr(client_module, "LocalResearchClient", lambda *a, **k: stub)
    monkeypatch.setattr(client_module.time, "sleep", lambda _s: None)
    output = tmp_path / "answer.json"
    argv = ["--workspace", str(tmp_path), "study", "run", "--plan", fixture_digest("p")]
    if wait:
        argv.append("--wait")
    client_main([*argv, "--output", str(output)], serve=lambda _: pytest.fail("no serve"))
    return output, task_id


def test_an_interrupted_wait_keeps_the_admitted_task_in_its_output(tmp_path, monkeypatch) -> None:
    """regression (OP3, OP12): `--wait --output` wrote the answer only after the wait, so
    a Ctrl-C while waiting left no file and named the admitted Task nowhere. The admission is
    written first."""

    output = tmp_path / "answer.json"
    with pytest.raises(KeyboardInterrupt):
        _wait_with_output(tmp_path, monkeypatch, [KeyboardInterrupt()])
    saved = json.loads(output.read_text(encoding="utf-8"))
    assert saved["status"] == "TASK_ADMITTED" and saved["task_id"]


@pytest.mark.parametrize("wait", [True, False], ids=["follow", "background"])
def test_a_finished_wait_replaces_the_admission_with_its_final_answer(
    tmp_path, monkeypatch, capsys, wait
) -> None:
    """requirement: the final answer takes the admission's place in `--output`, and the
    envelope names the file."""

    answers = [{"status": "SUCCEEDED", "lifecycle": "SUCCEEDED"}]
    output, task_id = _wait_with_output(tmp_path, monkeypatch, answers, wait=wait)
    saved = json.loads(output.read_text(encoding="utf-8"))
    envelope = json.loads(capsys.readouterr().out)
    assert not output.with_name(output.name + ".tmp").exists()
    assert envelope["output_file"] == str(output.resolve())
    if wait:
        assert saved["lifecycle"] == "SUCCEEDED" and saved["admission"]["task_id"] == task_id
    else:
        assert saved["lifecycle"] == "QUEUED" and saved["task_id"] == task_id
        assert f"activity wait --task {task_id}" in envelope["next_commands"]["wait"]


def _goal_narrative(task: str, state: str) -> dict[str, Any]:
    return {
        "status": "GOAL_NARRATIVE",
        "narrative_mark": "0" * 16,
        "state": "OPEN",
        "record": {"tasks": [{"task_id": task, "state": state}], "conversation": []},
    }


def test_a_goal_wait_ends_on_a_task_that_turned_blocked(monkeypatch) -> None:
    """Control: Goal wait ends on task turned blocked."""

    goal, task = str(uuid4()), str(uuid4())

    stub = _Stub([_goal_narrative(task, "RUNNING"), _goal_narrative(task, "BLOCKED")])
    monkeypatch.setattr(client_module.time, "sleep", lambda _s: None)
    final = client_module._wait_for_goal(stub, goal, None)  # type: ignore[arg-type]
    event = final["wait_event"]
    assert (event["event"], event["task_id"], event["lifecycle"]) == ("STOPPED", task, "BLOCKED")
    assert "--workspace" in event["read"] and task in event["read"], event


def test_a_goal_wait_wakes_on_a_task_stopped_again_after_its_recovery(monkeypatch) -> None:
    """Control: Goal wait wakes on task stopped again after its recovery."""

    goal, task = str(uuid4()), str(uuid4())

    stub = _Stub(
        [
            _goal_narrative(task, "RECOVERY_REQUIRED"),
            _goal_narrative(task, "RECOVERY_REQUIRED"),
            _goal_narrative(task, "RUNNING"),
            _goal_narrative(task, "RECOVERY_REQUIRED"),
        ]
    )
    monkeypatch.setattr(client_module.time, "sleep", lambda _s: None)
    final = client_module._wait_for_goal(stub, goal, None)  # type: ignore[arg-type]
    event = final["wait_event"]
    assert (event["event"], event["task_id"], event["lifecycle"]) == (
        "NEEDS_DECISION",
        task,
        "RECOVERY_REQUIRED",
    )
    assert len(stub.sent) == 4


@pytest.mark.proves("local_application.bundle_indexes_name_available_personal_cards")
def test_a_bundles_submit_command_is_quoted_for_the_shell_in_use(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """The bundle preserves its arguments and names a personal card only if present."""

    from alphalattice.capabilities.domain_contracts.project_layout import launch_prefix
    from alphalattice.interface.local_application.cli_contract import entry
    from alphalattice.kernel.identity import blake3_digest

    body = {
        "status": "AGENT_BUNDLE_READY",
        "agent_role": "ANALYST",
        "files": [{"name": "README.md", "text": "Read.\n"}],
    }
    folder = tmp_path / "it's a bundle"
    launch = tmp_path / "launch folder"
    recorded = launch_prefix((), [["uvx", "--from", "./our wheel.whl", "alphalattice"]], cwd=launch)
    assert recorded is not None
    prefix = (*recorded, *entry(tmp_path)[1:])
    monkeypatch.setattr(client_module.cli_invocation, "cwd", lambda: folder)
    monkeypatch.setenv("ALPHALATTICE_SHELL", "powershell")
    written = client_module._write_bundle(folder, body, tmp_path, prefix=prefix)
    monkeypatch.setenv("ALPHALATTICE_SHELL", "posix")
    again = client_module._write_bundle(folder, body, tmp_path, prefix=prefix)
    assert written["submit_command"] == again["submit_command"]
    words = shlex.split(written["submit_command"])
    assert words[:4] == ["uvx", "--from", (launch / "our wheel.whl").as_uri(), "alphalattice"]
    assert words[-4:] == [
        "--dir",
        folder.as_posix(),
        "--file",
        (folder / "answer.json").as_posix(),
    ]
    assert written["submit_arguments"][-4:] == [
        "--dir",
        str(folder),
        "--file",
        str(folder / "answer.json"),
    ]

    # An earlier route is allowed only by the Host's complete previous index digest.
    readme = folder / "README.md"
    held = readme.read_bytes()
    answer = folder / "answer.json"
    answer.write_bytes(b"{}")
    new = {
        **body,
        "read_through": 40,
        "files": [{"name": "README.md", "text": "Read the new route.\n"}],
        "previous_indexes": [
            {"digest": blake3_digest(b"A spelling between them.\n"), "read_through": 30},
            {"digest": blake3_digest(held), "read_through": 12},
        ],
    }
    try:
        continued = client_module._write_bundle(folder, new, tmp_path, prefix=prefix)
    except client_module.LocalResearchClientError as error:
        if str(error) == "local_client.bundle_directory_exists":
            raise AssertionError("The held README digest must match") from error
        raise
    assert continued["read_through"] == 12 and continued["files"][0]["bytes"] == len(held)
    assert "previous_indexes" not in continued
    assert (readme.read_bytes(), answer.read_bytes()) == (held, b"{}")
    readme.write_bytes(held + b"Changed evidence.\n")
    with pytest.raises(
        client_module.LocalResearchClientError, match=r"^local_client\.bundle_directory_exists$"
    ):
        client_module._write_bundle(folder, new, tmp_path, prefix=prefix)

    card = launch / ".alphalattice/user/cards/alphalattice_evidence_analyst.md"
    assert card.name.encode() not in held
    card.parent.mkdir(parents=True)
    personal_method = "Use the person's method."
    card.write_text(personal_method, encoding="utf-8")
    monkeypatch.setattr(client_module.cli_invocation, "cwd", lambda: launch)
    with_card = tmp_path / "bundle with a personal card"
    written = client_module._write_bundle(
        with_card, {**body, "read_through": 1}, tmp_path, prefix=prefix
    )
    index = (with_card / "README.md").read_text(encoding="utf-8")
    assert card.name in "\n".join(index.splitlines()[: written["read_through"]])
    assert personal_method not in index
    older = {
        **new,
        "previous_indexes": [{"digest": blake3_digest(held), "read_through": 1}],
    }
    monkeypatch.setattr(client_module.cli_invocation, "cwd", lambda: tmp_path)
    try:
        reopened = client_module._write_bundle(with_card, older, tmp_path, prefix=prefix)
    except client_module.LocalResearchClientError as error:
        if str(error) == "local_client.bundle_directory_exists":
            pytest.fail("The verified README should reopen from a project with no personal card")
        raise
    assert (with_card / "README.md").read_bytes() == held
    assert reopened["read_through"] == 1
    monkeypatch.setattr(client_module.cli_invocation, "cwd", lambda: launch)
    client_module._write_bundle(with_card, older, tmp_path, prefix=prefix)
    card.unlink()
    reopened = client_module._write_bundle(with_card, older, tmp_path, prefix=prefix)
    assert (with_card / "README.md").read_bytes() == held
    assert reopened["read_through"] == 1


def test_a_wait_on_a_trial_ends_when_a_step_needs_its_recovery(monkeypatch) -> None:
    """A wait on a trial ends when a step needs its recovery."""

    from alphalattice.control.product_host.composition.feature_trials import waiting_step

    task_id = str(uuid4())
    steps = [
        {"step": "FEATURE_BUILD", "task_id": str(uuid4()), "state": "SUCCEEDED"},
        {"step": "ALPHA_STUDY", "task_id": task_id, "state": "RECOVERY_REQUIRED"},
        {"step": "PORTFOLIO_STUDY", "state": "WAITING"},
    ]
    assert waiting_step(steps) == steps[1] and waiting_step(steps[:1]) is None
    trial = {"status": "FEATURE_TRIAL", "feature_trial_id": "trial-1", "state": "RUNNING"}
    recovery = {"operation": "TASK_RECOVERY", "task_id": task_id}
    waiting = {
        **trial,
        "steps": steps,
        "lifecycle": "RECOVERY_REQUIRED",
        "task_id": task_id,
        "next_requests": {"recovery": recovery},
    }
    stub = _Stub([{**trial, "steps": steps[:1]}, waiting])
    monkeypatch.setattr(client_module.time, "sleep", lambda _s: None)
    final = client_module._follow(stub, trial, None)  # type: ignore[arg-type]
    assert final["wait_event"]["event"] == "NEEDS_DECISION"
    assert final["next_requests"]["recovery"] == recovery
    assert len(stub.sent) == 2


def test_a_request_reads_a_completed_trial_once() -> None:
    """requirement: a goal resolves the trial its reference names and the review packet
    another names, which reads the same trial again; inside one request a completed trial is
    read once, a running one each time, and outside a request every read is new."""

    from alphalattice.control.product_host.composition import feature_trials

    reads: list[str] = []
    states = {"done": "COMPLETED", "running": "RUNNING"}

    class Trials:
        def _readback(self, trial_id: str) -> dict[str, Any]:
            reads.append(trial_id)
            return {"state": states[trial_id], "comparison": {"read": len(reads)}}

    trials = Trials()
    readback = feature_trials.FeatureTrials.readback
    with feature_trials.trial_reads_once():
        first = readback(trials, "done")  # type: ignore[arg-type]
        first["comparison"]["read"] = 99  # a caller's change stays its own
        again = readback(trials, "done")  # type: ignore[arg-type]
        with feature_trials.trial_reads_once():  # an operation inside another joins its scope
            nested = readback(trials, "done")  # type: ignore[arg-type]
        readback(trials, "running")  # type: ignore[arg-type]
        readback(trials, "running")  # type: ignore[arg-type]
    assert reads == ["done", "running", "running"]
    assert again == nested == {"state": "COMPLETED", "comparison": {"read": 1}}
    readback(trials, "done")  # type: ignore[arg-type]
    assert reads == ["done", "running", "running", "done"]


@pytest.mark.proves("local_application.strategy_build_bounds_host_reconnect")
def test_goal_and_status_waits_name_a_host_loss_before_the_first_read(monkeypatch) -> None:
    """Goal and Task waiters preserve their subject after a lost first read."""

    down = client_module.LocalResearchClientError("local_client.service_not_running")
    clock = {"now": 0.0}
    monkeypatch.setattr(client_module.time, "monotonic", lambda: clock["now"])
    monkeypatch.setattr(client_module.time, "sleep", lambda s: clock.update(now=clock["now"] + s))
    goal_stub = _Stub(itertools.repeat(down))  # type: ignore[arg-type]
    goal_stub.connection = SimpleNamespace(launch="foreground")
    monkeypatch.setattr(client_module, "LocalResearchClient", lambda *a, **k: goal_stub)
    goal = str(uuid4())
    capped = client_module._wait_for_goal(goal_stub, goal, 0.05)  # type: ignore[arg-type]
    assert capped.get("failure_code") == "local_client.connection_lost_task_may_still_run"
    assert capped["next_requests"]["read"] == {"operation": "GOAL_SHOW", "goal_id": goal}
    assert outcome_of(capped) == "REFUSED"
    task_stub = _Stub(itertools.repeat(down))  # type: ignore[arg-type]
    task_stub.connection = SimpleNamespace(launch="foreground")
    monkeypatch.setattr(client_module, "LocalResearchClient", lambda *a, **k: task_stub)
    task = str(uuid4())
    args = SimpleNamespace(
        task_id=task, goal_id=None, max_wait=0.05, notify=None, _follow_receipt=lambda *_: None
    )
    followed = client_module._wait(task_stub, args)  # type: ignore[arg-type]
    assert followed["failure_code"] == capped["failure_code"]
    assert followed["next_requests"]["read"] == {"operation": "STATUS", "task_id": task}
    assert outcome_of(followed) == "REFUSED"


def test_a_read_followed_to_its_end_reads_its_selection_again(monkeypatch) -> None:
    """A read followed to its end reads its selection again."""

    from alphalattice.interface.local_application.client import continued

    task, child = str(uuid4()), str(uuid4())
    read_request = {
        "operation": "EXPERIMENT_READBACK",
        "task_id": task,
        "portfolio_session": "2026-09-01",
    }
    monkeypatch.setattr(client_module.time, "sleep", lambda _s: None)
    stub = _Stub(
        [{"status": "SUCCEEDED", "lifecycle": "SUCCEEDED", "task_id": task}],
    )
    shown = {
        "status": "RUNNING",
        "lifecycle": "RUNNING",
        "task_id": task,
        "read_request": read_request,
    }
    final = client_module._follow(stub, shown, None)  # type: ignore[arg-type]
    assert final["read_request"] == read_request and final["admission"] == shown
    allowed = frozenset({"task_id", "portfolio_session"})
    again = continued("EXPERIMENT_READBACK", final, {}, allowed)
    assert again["portfolio_session"] == "2026-09-01" and again["task_id"] == task
    moved = continued("EXPERIMENT_READBACK", final, {"portfolio_session": "2026-09-02"}, allowed)
    assert moved["portfolio_session"] == "2026-09-02"
    promoted = _Stub([{"status": "SUCCEEDED", "lifecycle": "SUCCEEDED", "task_id": child}])
    promotion = {**shown, "follow_task_id": child}
    final = client_module._follow(promoted, promotion, None)  # type: ignore[arg-type]
    assert "read_request" not in final and final["task_id"] == child


class _ScriptedHost:
    """A Host answering each operation as its owner does, by the fields the verb reads."""

    def __init__(self, workspace: Path, *, prerequisites: bool = True) -> None:
        self.workspace = workspace
        self.goal = None
        self.sent: list[dict[str, Any]] = []
        self.prerequisites = prerequisites
        self.previews = 0
        self.prepares = 0
        self.second_pending = False
        self.prepared_request: dict[str, Any] | None = None
        self.failure: dict[str, Any] | None = None
        self.empty = False
        self.bundle_text = "Read the packet.\n"

    def activity(self) -> dict[str, Any]:
        return {"observer": {"codex_queue": {"present": True}}}

    def request(self, document: dict[str, Any], timeout: float | None = None) -> dict[str, Any]:
        self.sent.append(document)
        book = {"result_hash": "b" * 64}
        match document["operation"]:
            case "ACTIVITY_LIST":
                return self.activity()
            case "CONTROLS":
                return {
                    "status": "CONTROLS",
                    "template": {"strategy_package_id": "pkg", "lookback": 20},
                    "next_requests": {"preview": {"operation": "PLAN", "spec": {}}},
                }
            case "RUN":
                assert document["spec"] == {"strategy_package_id": "pkg", "lookback": 20}
                return {"status": "ADMITTED", "disposition": "ADMITTED", "task_id": "t-book"}
            case "STATUS" if document.get("task_id") == "t-evidence" and self.second_pending:
                self.second_pending = False
                return {**document, "status": "RUNNING", "lifecycle": "RUNNING"}
            case "STATUS":
                return {
                    "status": "SUCCEEDED",
                    "lifecycle": "SUCCEEDED",
                    **document,
                    **(
                        {
                            "units_failed": 1,
                            "failed_units": [self.failure],
                            "next_requests": {"coverage": {"operation": "EVIDENCE_CRO"}},
                        }
                        if document.get("task_id") == "t-evidence" and self.failure
                        else {}
                    ),
                }
            case "RESULTS":
                # The book's Task names no result; the saved results do, by their Task.
                return {
                    "results": [
                        {"task_id": "other", "result_hash": "a" * 64},
                        {"task_id": "t-book", **book},
                    ]
                }
            case "REPORT":
                assert document["result_hash"] == book["result_hash"]
                return {
                    "result_hash": book["result_hash"],
                    "review_selector": book,
                    "next_requests": {
                        "review": {"operation": "EVIDENCE_CRO", **book},
                        "evidence_preview": {"operation": "EVIDENCE_PREVIEW", **book},
                    },
                }
            case "RESEARCH_UPDATE_READBACK":
                selector = {"update_task_id": document["task_id"], **PUBLICATION}
                return {
                    "status": "PUBLISHED",
                    "update": {"target_session": "2026-10-12"},
                    "review_selector": selector,
                    "next_requests": {
                        "evidence_preview": {"operation": "EVIDENCE_PREVIEW", **selector},
                        "review": {"operation": "EVIDENCE_CRO", **selector},
                    },
                }
            case "EVIDENCE_PREVIEW":
                self.previews += 1
                if not self.prerequisites:
                    return {
                        "status": "EVIDENCE_PREREQUISITES_MISSING",
                        "next_requests": {"setup": {"operation": "EVIDENCE_SETUP"}},
                    }
                subject = {k: v for k, v in document.items() if k != "operation"}
                subject["evidence_as_of"] = f"2026-10-12T12:{self.previews:02d}:00+00:00"
                subject["preparation_binding_hash"] = "c" * 64
                prior = {}
                if self.prepared_request:
                    prior = {
                        f"packet_{unit}": {
                            "operation": "EVIDENCE_PACKET",
                            "evidence_unit_id": unit,
                            "task_id": "t-evidence",
                            **{k: v for k, v in document.items() if k != "operation"},
                        }
                        for unit in (() if self.empty else ("u1", "u2"))
                    }
                return {
                    "status": "EVIDENCE_PREPARATION_READY",
                    "evidence_as_of": subject["evidence_as_of"],
                    "coverage": {"unit_count": 2},
                    **(
                        {
                            "resumable_preparation": {
                                "task_id": "t-evidence",
                                "evidence_as_of": self.prepared_request["evidence_as_of"],
                                "preparation_binding_hash": self.prepared_request[
                                    "preparation_binding_hash"
                                ],
                            }
                        }
                        if self.prepared_request
                        else {}
                    ),
                    "next_requests": {
                        "prepare": {"operation": "EVIDENCE_PREPARE", **subject},
                        **prior,
                        **(
                            {"resume": {"operation": "STATUS", "task_id": "t-evidence"}}
                            if self.prepared_request
                            else {}
                        ),
                    },
                }
            case "EVIDENCE_PREPARE" if not self.prepares:
                self.prepares += 1
                self.prepared_request = document
                return {
                    "status": "ADMITTED",
                    "task_id": "t-evidence",
                    "lifecycle": "QUEUED",
                    "next_requests": {"resume": {"operation": "STATUS", "task_id": "t-evidence"}},
                }
            case "EVIDENCE_PREPARE" | "EVIDENCE_CRO":
                if document["operation"] == "EVIDENCE_PREPARE":
                    assert document == self.prepared_request
                # The same preparation asked again: reused, its own units offered.
                subject = {
                    k: v
                    for k, v in self.prepared_request.items()
                    if k not in {"operation", "evidence_as_of", "preparation_binding_hash"}
                }
                units = {
                    f"packet_{unit}": {
                        "operation": "EVIDENCE_PACKET",
                        "evidence_unit_id": unit,
                        "task_id": "t-evidence",
                        **subject,
                    }
                    for unit in (() if self.empty else ("u1", "u2"))
                }
                return {"status": "REUSED_EXACT", "task_id": "t-evidence", "next_requests": units}
            case "WAKE_REGISTER":
                return {"status": "WAKE_REGISTERED", "task_id": document["task_id"]}
            case "ANALYST_READS":
                if "analyst_reads_bytes" in document:
                    return analyst_reads_answer(
                        self.workspace,
                        document["analyst_reads_bundles"],
                        bundle_bytes=document["analyst_reads_bytes"],
                        bundle_directory=document.get("bundle_directory"),
                    )
                return analyst_reads_answer(self.workspace, document["analyst_reads_bundles"])
            case "AGENT_BUNDLE_PREPARE":
                return {
                    "status": "AGENT_BUNDLE_READY",
                    "agent_role": "ANALYST",
                    "bundle_directory": document["bundle_directory"],
                    "index": "README.md",
                    "files": [{"name": "README.md", "text": self.bundle_text}],
                    "next_requests": {"submit": {"operation": "AGENT_ANSWER_SUBMIT"}},
                }
        raise AssertionError(document)


_BEFORE = {
    "README.md": "Read brief.md. Send with `alphalattice bundle submit --dir here`.\n",
    "brief.md": "The filing says 4.\n",
}
"""A bundle as an earlier release worded it."""


@pytest.mark.proves("local_application.a_later_release_reads_a_briefs_folder_on")
@pytest.mark.parametrize(
    "case", ["reworded", "changed-by-hand", "same-release", "another-binding", "damaged-marker"]
)
def test_a_folder_written_by_an_earlier_release_is_known_for_its_own(
    tmp_path: Path, case: str
) -> None:
    """Another release's words for the same binding are read on; anything else is refused."""
    folder = tmp_path / "analyst-book"
    store = AlternativeEvidenceArtifactStore(tmp_path / "runtime" / "artifacts")
    reference = bundle_slot(str(folder.resolve()))
    record = AgentBundleRecord(
        role="ANALYST",
        bundle_directory=bundle_directory_key(str(folder.resolve())),
        submission={"operation": "EVIDENCE_ANALYSIS_SUBMIT", "analysis_id": "one"},
        files=tuple(_BEFORE),
        record_hash=reference,
    )
    store.publish(BUNDLE_CATEGORY, reference, record)

    def write(program: str, files: Mapping[str, str]) -> dict[str, Any]:
        named = {n: s.replace("`alphalattice ", f"`{program} ") for n, s in files.items()}
        body = {
            "status": "AGENT_BUNDLE_READY",
            "agent_role": "ANALYST",
            "bundle_reference": reference,
            "read_through": 1,
            "files": [{"name": name, "text": text} for name, text in named.items()],
        }
        return client_module._write_bundle(folder, body, tmp_path, prefix=(program,))

    write("/old/alphalattice", _BEFORE)
    marker = folder / "workspace.json"
    held = json.loads(marker.read_text(encoding="utf-8"))
    changed = {"release": "0.0.1"} if case != "same-release" else {}
    changed |= {"binding": f"blake3:{'0' * 64}"} if case == "another-binding" else {}
    changed |= {"files": "none"} if case == "damaged-marker" else {}
    marker.write_text(json.dumps(held | changed) + "\n", encoding="utf-8")
    if case == "changed-by-hand":
        (folder / "brief.md").write_bytes(b"The filing says 5.\n")
    stood = {path.name: path.read_bytes() for path in folder.iterdir()}
    now = {
        "README.md": "One page. Send with `alphalattice bundle submit --dir here`.\n",
        "figures.md": "4\n",
    }
    if case != "reworded":
        with pytest.raises(client_module.LocalResearchClientError, match="bundle_directory_exists"):
            write("/new/alphalattice", now)
        assert {path.name: path.read_bytes() for path in folder.iterdir()} == stood
        return
    written = write("/new/alphalattice", now)
    assert [row["name"] for row in written["files"]] == list(_BEFORE)
    readme = _BEFORE["README.md"].replace("`alphalattice ", "`/new/alphalattice ")
    assert {path.name: path.read_bytes() for path in folder.iterdir()} == stood | {
        "README.md": readme.encode()
    }


PUBLICATION = {"update_publication_hash": "p" * 64, "position_basis": "CONDITIONAL_ESTIMATE"}
"""A date's sealed publication, as an update's readback names it."""


def _chained_review(client: Any, args: Any) -> dict[str, Any]:
    """The review's chain, as the first use and the Host's evidence road run it: a book or a
    date's Evidence to its Analyst bundles, ending at the first stop."""
    root = Path(args.bundle_root).resolve()
    client_module._bundle_output(root, {})
    chain = client_module._chain(client, args, "book_review")
    return client_module._reviewed(chain, args, str(args.strategy_package_id), root)


def _review_args(root: Path, update: str | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        strategy_package_id="pkg", bundle_root=root, max_wait=None, update_task_id=update
    )


@pytest.mark.parametrize(
    "preparation",
    [
        "ready",
        "pending-again",
        "pending-at-cap",
        "closed-output",
        "oversized",
        "no-bundles",
        "occupied",
        "stale-folder",
        "consent-absent",
        "superseded",
        "carry-forward",
    ],
)
def test_a_book_review_runs_the_book_prepares_evidence_and_writes_each_analyst_bundle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, preparation: str
) -> None:
    """requirement: one call sends the requests the
    answers offer, in their order, following each Task to its end, and returns every Analyst
    bundle written with its answer path and submit command; each step stays a command."""
    host = _ScriptedHost(tmp_path / "workspace")
    review_client = cast(client_module.LocalResearchClient, host)
    root = tmp_path / "analysts"
    root.mkdir()
    args = _review_args(root, "t-update" if preparation == "carry-forward" else None)
    if preparation in {"occupied", "stale-folder"}:
        marker = root / "kept"
        if preparation == "stale-folder":
            (root / "workspace.json").write_text(
                json.dumps({"workspace": str(host.workspace.resolve())}) + "\n",
                encoding="utf-8",
            )
            marker = root / "analyst-u1" / "README.md"
            marker.parent.mkdir()
        marker.write_bytes(b"kept")
        with pytest.raises(client_module.LocalResearchClientError, match="bundle_directory_exists"):
            _chained_review(review_client, args)
        assert marker.read_bytes() == b"kept"
        assert host.sent == []
        return
    if preparation in {"consent-absent", "superseded", "carry-forward"}:
        consent = "evidence_review.explicit_sec_network_consent_required"
        superseded = "alternative_evidence.preparation_superseded"
        request = host.request

        def boundary(document: dict[str, Any], timeout: float | None = None) -> dict[str, Any]:
            operation = document["operation"]
            if preparation == "carry-forward" and operation == "EVIDENCE_PREPARE":
                host.sent.append(document)
                return {
                    "disposition": "NOTHING_NEW",
                    "task_id": "t-carry",
                    "lifecycle": "QUEUED",
                }
            body = request(document, timeout=timeout)
            if preparation == "consent-absent" and operation == "EVIDENCE_PREVIEW":
                return {
                    "status": "EVIDENCE_PREREQUISITES_MISSING",
                    "failure_code": consent,
                    "source_ways": {"official": {"command": "evidence-consent set --per-issuer 3"}},
                }
            if preparation == "superseded" and host.prepared_request is not None:
                if operation == "EVIDENCE_PREVIEW":
                    body["resumable_preparation"]["task_id"] = "replacement-task"
                if operation == "EVIDENCE_PREPARE" and body["status"] == "REUSED_EXACT":
                    body["task_id"] = "replacement-task"
            return body

        monkeypatch.setattr(host, "request", boundary)
        if preparation == "consent-absent":
            args.evidence_as_of = "2026-10-12T12:01:00+00:00"
            args.preparation_binding_hash = "c" * 64
        answer = _chained_review(review_client, args)
        if preparation == "carry-forward":
            assert answer["status"] == "EVIDENCE_PREPARED", answer
            assert answer["evidence"]["status"] == "NOTHING_NEW"
            assert answer["analyst_bundles"] == []
            assert answer["next_requests"]["review"] == {
                "operation": "EVIDENCE_CRO",
                "update_task_id": "t-update",
                **PUBLICATION,
            }
            assert any(
                doc["operation"] == "STATUS" and doc["task_id"] == "t-carry" for doc in host.sent
            )
            assert host.previews == 1
        else:
            assert answer.get("failure_code") == (
                consent if preparation == "consent-absent" else superseded
            )
        if preparation == "consent-absent":
            assert (
                answer["source_ways"]["official"]["command"]
                == "evidence-consent set --per-issuer 3"
            )
            assert host.prepares == 0
        assert not list(root.iterdir())
        assert not any(d["operation"] == "AGENT_BUNDLE_PREPARE" for d in host.sent)
        return
    host.second_pending = preparation.startswith("pending-")
    if preparation == "oversized":
        host.bundle_text = "x" * 196_608
        set_analyst_reads(host.workspace, mode="IN_SESSION", bundles=2, relayed_by=None)
    host.empty = preparation == "no-bundles"
    if preparation == "pending-at-cap":
        tick = 0.0
        request = host.request

        def running_at_cap(document, timeout=None):
            nonlocal tick
            body = request(document, timeout=timeout)
            if document.get("task_id") == "t-evidence" and not host.second_pending:
                tick = client_module.WAIT_CEILING
                return {
                    **body,
                    "status": "RUNNING",
                    "lifecycle": "RUNNING",
                    "next_requests": {"resume": {"operation": "STATUS", "task_id": "t-evidence"}},
                }
            return body

        monkeypatch.setattr(client_module, "time", SimpleNamespace(monotonic=lambda: tick))
        monkeypatch.setattr(host, "request", running_at_cap)
    host.failure = {
        "unit_id": "u2",
        "detail": "AAPL filing rejected heading_path",
        "next_action": "REPORT_THE_CAUSE_AND_READ_COVERAGE",
    }

    if host.empty:
        host.failure = None

    class ClosingPipe:
        def write(self, value: str) -> int:
            if (tmp_path / "analysts" / "analyst-u1" / "README.md").is_file():
                raise BrokenPipeError("the reader closed after the first bundle")
            return len(value)

        def flush(self) -> None:
            pass

    try:
        with monkeypatch.context() as output:
            if preparation == "closed-output":
                pipe = ClosingPipe()
                output.setattr(client_module.sys, "stdout", pipe)
                output.setattr(client_module.sys, "stderr", pipe)
            answer = _chained_review(review_client, args)
    except BrokenPipeError:
        pytest.fail("A closed output pipe interrupted Analyst bundle writing.")
    if preparation == "pending-at-cap":
        assert answer["wait_status"] == "MAX_WAIT_TASK_CONTINUES"
        assert answer["wait_event"]["event"] == "MAX_WAIT_REACHED"
        words = shlex.split(answer["wait_event"]["read"])
        task = words.index("task")
        assert words[task : task + 3] == ["task", "show", "t-evidence"]
        assert answer["next_requests"] == {
            "resume": {"operation": "STATUS", "task_id": "t-evidence"}
        }
        assert answer["book_review"]["stopped_at"] == "evidence"
        assert not any(d["operation"] == "AGENT_BUNDLE_PREPARE" for d in host.sent)
        return
    if preparation == "no-bundles":
        assert answer["status"] == "EVIDENCE_PREPARED" and "next_action" not in answer
        assert answer["analyst_bundles"] == [] and answer["detail"] == NOTHING_TO_ANSWER
        assert "ask_now" not in answer
        assert not any(doc["operation"] == "ANALYST_READS" for doc in host.sent)
        return
    if preparation == "oversized":
        assert answer["next_action"] == "ASK_THE_PERSON_ONCE"
        question = answer["person_questions"][0]
        assert set(question["choices"]) == {"SUBAGENTS"}
        assert "393,216 bytes" in question["words"]
        assert "300,000 bytes" in question["words"]
        assert "minutes" in question["words"]
        assert "--mode SUBAGENTS " in answer["ask_now"][-1]
        return
    assert answer["evidence"].get("failed_units") == [host.failure]
    if preparation == "pending-again":
        assert answer["evidence"]["evidence_as_of"] == "2026-10-12T12:01:00+00:00"
        assert answer["evidence"]["coverage"] == {"unit_count": 2}

    # regression (a daily asked in its own words): two bundles ask the coded question first.
    assert (answer["status"], answer["next_action"]) == ("BOOK_REVIEW_READY", "ASK_THE_PERSON_ONCE")
    question = answer["person_questions"][0]
    assert question["code"] == "review.analyst_reads"
    assert set(question["choices"]) == {"SUBAGENTS", "IN_SESSION"}
    assert "34 bytes" in question["words"] and "300,000 bytes" in question["words"]
    assert "minutes" in question["choices"]["SUBAGENTS"]["en"]
    assert "minutes" in question["choices"]["IN_SESSION"]["en"]
    assert "--bundles 2 " in answer["ask_now"][-1]
    assert answer["detail"] == REVIEW_DETAIL["ASK_THE_PERSON_ONCE"]  # no Analyst starts yet
    assert [step["step"] for step in answer["steps"]] == [
        "controls",
        "book",
        "book_task",
        "book_result",
        "book_readback",
        "evidence_preview",
        "evidence",
        "evidence_task",
        "evidence_prepared",
        "analyst_bundle",
        "analyst_bundle",
        "analyst_reads",
    ]
    # The Task is followed to completion and its exact offers are read without another prepare.
    assert host.previews == 2
    assert sum(d["operation"] == "EVIDENCE_PREPARE" for d in host.sent) == 1
    assert [bundle["unit"] for bundle in answer["analyst_bundles"]] == ["u1", "u2"]
    for bundle in answer["analyst_bundles"]:
        folder = Path(bundle["bundle_directory"])
        assert folder.parent == (tmp_path / "analysts").resolve()
        assert (folder / "README.md").read_text(encoding="utf-8") == "Read the packet.\n"
        assert bundle["answer_file"] == str(folder / "answer.json")
        assert bundle["submit_arguments"][-4:] == [
            "--dir",
            str(folder),
            "--file",
            bundle["answer_file"],
        ]
    assert answer["book"]["review_selector"] == {"result_hash": "b" * 64}
    assert answer["next_requests"] == {
        "review": {"operation": "EVIDENCE_CRO", "result_hash": "b" * 64}
    }
    offered = next(d for d in host.sent if d["operation"] == "ANALYST_READS")
    bound = AnalystReadLimit(  # the issued question's limits: its answer stands within them
        f"bundles:{bundle_slot(offered['bundle_directory'])}",
        2,
        analyst_subagent_minutes(offered["analyst_reads_bytes"]),
        standing=True,
    )
    set_analyst_reads(host.workspace, mode="SUBAGENTS", bundles=2, relayed_by=None, issued=bound)
    for index in range(2):  # the answer stands for later reviews within its limits
        repeated = _chained_review(host, _review_args(tmp_path / f"repeat-{index}"))
        assert repeated["next_action"] == "DISPATCH_ANALYSTS", repeated
        assert "ask_now" not in repeated and repeated["analyst_reads"] == "SUBAGENTS"
        said = repeated["standing_choice"]
        assert said.startswith("The person's standing choice, given for an earlier review"), said
        assert repeated["evidence"]["prepared_task_id"] == "t-evidence"
        assert host.prepares == 1
    set_analyst_reads(host.workspace, mode="IN_SESSION", bundles=2, relayed_by=None)
    here = _chained_review(host, _review_args(tmp_path / "in-session"))
    assert here["detail"] == REVIEW_DETAIL[here["next_action"]]
    assert here["next_action"] == "READ_EACH_BUNDLE_HERE"
    request, seen = host.request, []

    def moved(document, timeout=None):
        result = request(document, timeout)
        if document["operation"] == "EVIDENCE_PREVIEW":
            seen.append(True)
            if len(seen) == 2:
                result["resumable_preparation"]["task_id"] = "another-task"
        return result

    host.request = moved
    changed = _chained_review(host, _review_args(tmp_path / "moved"))
    assert changed["book_review"]["stopped_at"] == "evidence_prepared" and host.prepares == 1
    host.request = request
    assert {d["task_id"] for d in host.sent if d["operation"] == "STATUS"} == {
        "t-book",
        "t-evidence",
    }
    (folder / "answer.json").write_bytes(b"{}\n")
    resume = _review_args(tmp_path / "resumed")
    resume.evidence_as_of = host.prepared_request["evidence_as_of"]
    resume.preparation_binding_hash = host.prepared_request["preparation_binding_hash"]
    host.prerequisites = False
    stopped = _chained_review(host, _review_args(tmp_path / "prerequisite-missing"))
    assert stopped["book_review"]["stopped_at"] == "evidence_preview"
    host.prerequisites = True
    before_resume = len(host.sent)
    resumed = _chained_review(host, resume)
    assert resumed["evidence"]["prepared_task_id"] == answer["evidence"]["prepared_task_id"]
    assert [bundle["files"] for bundle in resumed["analyst_bundles"]] == [
        bundle["files"] for bundle in answer["analyst_bundles"]
    ]
    assert not any(d["operation"] == "EVIDENCE_PREPARE" for d in host.sent[before_resume:])
    assert (folder / "answer.json").read_bytes() == b"{}\n"
    empty = _ScriptedHost(tmp_path / "workspace")
    empty.empty = True
    empty.failure = {
        "unit_id": "u1",
        "detail": "AAPL filing rejected heading_path",
        "next_action": "REPORT_THE_CAUSE_AND_READ_COVERAGE",
    }
    stopped = _chained_review(empty, _review_args(tmp_path / "empty-analysts"))
    assert stopped["book_review"]["stopped_at"] == "evidence"
    assert stopped["failed_units"] == [empty.failure]
    assert stopped["next_requests"]["coverage"]["operation"] == "EVIDENCE_CRO"


def test_a_book_review_stops_at_the_first_answer_that_needs_another_step(tmp_path: Path) -> None:
    """requirement: a missing prerequisite ends the call with that answer,
    its way on kept and the steps taken named; no bundle is written."""
    host = _ScriptedHost(tmp_path / "workspace", prerequisites=False)
    answer = _chained_review(host, _review_args(tmp_path / "analysts"))  # type: ignore[arg-type]

    assert answer["status"] == "EVIDENCE_PREREQUISITES_MISSING"
    assert answer["next_requests"] == {"setup": {"operation": "EVIDENCE_SETUP"}}
    assert answer["book_review"]["stopped_at"] == "evidence_preview"
    assert not (tmp_path / "analysts").exists()


def test_a_review_of_a_dates_positions_binds_their_publication(
    tmp_path: Path, monkeypatch, capsys, native_host_services
) -> None:
    """A date review's wake resumes its exact preparation despite an advancing preview clock."""
    host = _ScriptedHost(tmp_path / "workspace")
    request = host.request

    def with_progress(doc, timeout=None):
        if doc["operation"] == "RESEARCH_UPDATE_READBACK":
            *_, receipt, progress = map(json.loads, capsys.readouterr().err.splitlines())
            assert receipt["task_id"] == "t-update" and "output_file" not in receipt
            assert progress == dict(
                flow="book_review", step="update", operation=doc["operation"], task_id="t-update"
            )
        return request(doc, timeout)

    host.request = with_progress
    monkeypatch.setenv("CODEX_THREAD_ID", str(uuid4()))
    monkeypatch.setenv("ALPHALATTICE_SHELL", "posix")
    args = SimpleNamespace(
        **vars(_review_args(tmp_path / "analysts", "t-update")),
        command="book-review",
        notify="codex-queue",
        output=None,
    )
    waked = _chained_review(host, args)  # the chain's first running Task holds its wake
    assert waked["status"] == "WAKE_REGISTERED"
    wake = next(d for d in host.sent if d["operation"] == "WAKE_REGISTER")
    assert wake["task_id"] == "t-evidence"
    answer = _chained_review(host, _review_args(tmp_path / "analysts", "t-update"))

    assert answer["status"] == "BOOK_REVIEW_READY"
    assert answer["positions"]["review_selector"]["update_publication_hash"] == "p" * 64
    previews = [d for d in host.sent if d["operation"] == "EVIDENCE_PREVIEW"]
    assert [d["update_publication_hash"] for d in previews] == ["p" * 64] * 3
    assert not any(d["operation"] in {"CONTROLS", "RUN"} for d in host.sent)
    assert [bundle["unit"] for bundle in answer["analyst_bundles"]] == ["u1", "u2"]
    assert host.previews == 3 and host.prepares == 1
    assert answer["evidence"]["prepared_task_id"] == "t-evidence"


class _ReviewHost:
    """A Host answering a review's submissions, Evidence, dossier and offer as their owners do."""

    BOOK: ClassVar[dict[str, str]] = {"result_hash": "blake3:" + "b" * 64}

    def __init__(
        self, workspace: Path, *, correct: str | None = None, places: int = 8, dated: bool = False
    ) -> None:
        self.workspace, self.dated, self.published = workspace, dated, False
        self.goal = None
        self.sent: list[dict[str, Any]] = []
        self.correct = correct
        self.places, self.queued = places, set[str]()
        self.held = set[str]()  # directories an earlier attempt's bundle holds

    def request(self, document: dict[str, Any], timeout: float | None = None) -> dict[str, Any]:
        if document["operation"] == "ROAD_PROPOSE":  # a collection no review road wrote
            return {"status": "ROAD_PROPOSED", "road": document["road"]}
        self.sent.append(document)
        match document["operation"]:
            case "AGENT_ANSWER_SUBMIT" if len(self.queued) >= self.places:
                return {"status": "REFUSED", "failure_code": "REFUSED_QUEUE_FULL"}
            case "AGENT_ANSWER_SUBMIT":
                folder = Path(document["bundle_directory"])
                role = "CRO" if folder.name == "cro" else "ANALYST"
                if folder.name == self.correct:
                    return {
                        "status": "CORRECT",
                        "agent_role": role,
                        "problems": [{"item": 1, "text": "S9 is not an excerpt of this bundle."}],
                        "rounds_left": 2,
                    }
                task = f"t-{folder.name}"
                self.queued.add(task)
                self.published = role == "CRO"
                return {
                    "status": "ACCEPTED",
                    "agent_role": role,
                    "task_id": task,
                    "task_lifecycle": "QUEUED",
                    "receipt": {"agent_role": role, "verdict": "ACCEPTED", "task_id": task},
                    "next_requests": {
                        "task": {"operation": "STATUS", "task_id": task},
                    },
                    "review_selector": self.BOOK,
                }
            case "STATUS":
                self.queued.discard(document["task_id"])
                return {"status": "SUCCEEDED", "lifecycle": "SUCCEEDED", **document}
            case "EVIDENCE_CRO" if self.dated and self.published:  # the owner's dated offer
                floor = {"operation": "COMMITTEE_OPEN", "update_task_id": "u"}
                offers = {"export": {"operation": "EVIDENCE_CRO_EXPORT"}, "committee": floor}
                return {"state": "REVIEW_PUBLISHED", "next_requests": offers}
            case "EVIDENCE_CRO":
                return {
                    "state": "ALTERNATIVE_EVIDENCE_READY_FOR_REVIEW",
                    "next_requests": {"dossier": {"operation": "CRO_REVIEW_DOSSIER", **self.BOOK}},
                }
            case "CRO_REVIEW_DOSSIER":
                return {
                    "status": "CRO_DOSSIER_READY",
                    "coverage_words": "Every holding was read.",
                    "submission_template": {
                        "operation": "CRO_REVIEW_SUBMIT",
                        **self.BOOK,
                    },
                }
            case "AGENT_BUNDLE_PREPARE" if document["bundle_directory"] in self.held:
                return {
                    "status": "REFUSED",
                    "failure_code": "agent_bundle.directory_holds_another_bundle",
                }
            case "AGENT_BUNDLE_PREPARE":
                return {
                    "status": "AGENT_BUNDLE_READY",
                    "agent_role": "CRO",
                    "bundle_directory": document["bundle_directory"],
                    "index": "README.md",
                    "files": [{"name": "README.md", "text": "Read the dossier.\n"}],
                }
            case "CONTROLS":
                return {
                    "activation": {
                        "status": "INACTIVE",
                        "review_holdings": {"positions": []},
                        "next_requests": {"activate": {"operation": "STRATEGY_ACTIVATE"}},
                    }
                }
        raise AssertionError(document)


def _answers(root: Path, *names: str, workspace: Path | None = None) -> Path:
    bindings = (
        AlternativeEvidenceArtifactStore(workspace / "runtime" / "artifacts")
        if workspace is not None
        else None
    )
    for name in names:
        folder = root / name
        folder.mkdir(parents=True)
        (folder / "answer.json").write_text('{"findings": []}', encoding="utf-8")
        if bindings is not None:
            directory = bundle_directory_key(str(folder.resolve()))
            slot = bundle_slot(directory)
            bindings.publish(
                BUNDLE_CATEGORY,
                slot,
                AgentBundleRecord(
                    role="CRO" if name == "cro" else "ANALYST",
                    bundle_directory=directory,
                    record_hash=slot,
                    files=("README.md",),
                    submission={
                        "operation": "CRO_REVIEW_SUBMIT"
                        if name == "cro"
                        else "EVIDENCE_ANALYSIS_SUBMIT",
                        **_ReviewHost.BOOK,
                    },
                ),
            )
    return root


def _continue_args(root: Path, **fields: Any) -> SimpleNamespace:
    return SimpleNamespace(
        bundle_root=root,
        cro_root=fields.get("cro_root"),
        strategy_package_id=fields.get("package"),
        max_wait=None,
    )


@pytest.mark.parametrize("case", ["complete", "partial", "before-work", "after-acceptance"])
def test_review_continue_submits_the_analysts_and_writes_the_cros_bundle(
    tmp_path: Path, monkeypatch, capsys, case: str
) -> None:
    """requirement: one call submits every Analyst answer within the Host's
    waiting places, follows each publication, and writes the CRO's offered bundle with its
    answer path and submit command."""
    if case in {"before-work", "after-acceptance"}:
        _assert_review_continue_host_loss(tmp_path, monkeypatch, capsys, case == "after-acceptance")
        return
    partial = case == "partial"
    host = _ReviewHost(tmp_path / "workspace", places=1)
    root = _answers(
        host.workspace / "analysts",
        "analyst-u1",
        *(() if partial else ("analyst-u2",)),
        workspace=host.workspace,
    )
    if partial:
        set_analyst_reads(host.workspace, mode="IN_SESSION", bundles=2, relayed_by=None)
        workspace = host.workspace.resolve()
        (root / "workspace.json").write_bytes(
            (json.dumps({"workspace": str(workspace)}) + "\n").encode()
        )
        request = host.request

        def pending(document: dict[str, Any], timeout: float | None = None) -> dict[str, Any]:
            if document["operation"] == "ANALYST_READS":
                if "analyst_reads_bundles" not in document:
                    return analyst_reads_answer(host.workspace)
                assert document["analyst_reads_bundles"] == 1
                return analyst_reads_answer(
                    host.workspace,
                    document["analyst_reads_bundles"],
                    bundle_bytes=document.get("analyst_reads_bytes"),
                )
            if document["operation"] != "EVIDENCE_CRO":
                return request(document, timeout)
            return {
                "coverage_progress": {
                    "units": [
                        {"unit_id": "u1", "state": "ANALYZED"},
                        {"unit_id": "u2", "state": "PREPARED"},
                    ]
                },
                "next_requests": {
                    "packet_u2": {
                        "operation": "EVIDENCE_PACKET",
                        "task_id": "t-evidence",
                        "evidence_unit_id": "u2",
                        **host.BOOK,
                    }
                },
            }

        host.request = pending
    (tmp_path / "cro").mkdir()
    answer = client_module._continue_steps(  # type: ignore[arg-type]
        host, _continue_args(root, cro_root=tmp_path / "cro")
    )

    if partial:
        assert (root / "analyst-u2" / "README.md").is_file()
        assert answer.get("remaining_bundles") == 1
        assert client_module.compact_display(answer)["data"].get("remaining_bundles") == 1
        assert (answer["status"], answer["next_action"]) == (
            "BOOK_REVIEW_READY",
            "READ_EACH_BUNDLE_HERE",
        )
        assert answer["analyst_reads"] == "IN_SESSION" and "ask_now" not in answer
        assert [bundle["unit"] for bundle in answer["analyst_bundles"]] == ["u2"]
        assert [receipt["task_id"] for receipt in answer["receipts"]] == ["t-analyst-u1"]
        assert [d["agent_role"] for d in host.sent if d["operation"] == "AGENT_BUNDLE_PREPARE"] == [
            "ANALYST"
        ]
        assert json.loads((root / "analyst-u1" / "answer.json").read_bytes()) == {"findings": []}
        assert not list((tmp_path / "cro").iterdir())
        return

    assert answer["status"] == "CRO_BUNDLE_READY" and answer["next_action"] == "DISPATCH_CRO"
    assert answer.get("remaining_bundles") == 0
    assert client_module.compact_display(answer)["data"].get("remaining_bundles") == 0
    # The second answer met a full queue: the first publication was followed, then it was sent.
    assert sum(d["operation"] == "AGENT_ANSWER_SUBMIT" for d in host.sent) == 3
    assert [receipt["task_id"] for receipt in answer["receipts"]] == [
        "t-analyst-u1",
        "t-analyst-u2",
    ]
    assert {d["task_id"] for d in host.sent if d["operation"] == "STATUS"} == {
        "t-analyst-u1",
        "t-analyst-u2",
    }
    bundle = answer["cro_bundle"]
    assert Path(bundle["bundle_directory"]) == (tmp_path / "cro").resolve()
    assert (tmp_path / "cro" / "README.md").read_text(encoding="utf-8") == "Read the dossier.\n"
    assert bundle["answer_file"] == str((tmp_path / "cro").resolve() / "answer.json")
    assert answer["dossier"] == {"coverage_words": "Every holding was read."}
    (tmp_path / "cro" / "answer.json").write_bytes(b"{}\n")
    repeated = client_module._continue_steps(host, _continue_args(root, cro_root=tmp_path / "cro"))
    assert repeated["cro_bundle"] == bundle
    assert (tmp_path / "cro" / "answer.json").read_bytes() == b"{}\n"
    # A retry whose folder holds an earlier attempt's bundle: the new one goes in a folder inside
    # it, named in the reply, and the earlier one is left as it was.
    host.held.add(str((tmp_path / "cro").resolve()))
    retried = client_module._continue_steps(host, _continue_args(root, cro_root=tmp_path / "cro"))
    retry = (tmp_path / "cro").resolve() / "retry-2"
    assert retried["status"] == "CRO_BUNDLE_READY", retried
    assert Path(retried["cro_bundle"]["bundle_directory"]) == retry
    assert retried["cro_bundle"]["answer_file"] == str(retry / "answer.json")
    assert (retry / "README.md").read_text(encoding="utf-8") == "Read the dossier.\n"
    assert (tmp_path / "cro" / "answer.json").read_bytes() == b"{}\n"

    def cro_folder() -> Path:
        args = _continue_args(root, cro_root=tmp_path / "cro")
        return Path(client_module._continue_steps(host, args)["cro_bundle"]["bundle_directory"])

    # The same retry again continues its own folder; a parent the Host takes again stays valid.
    assert cro_folder() == retry and not (retry.parent / "retry-3").exists()
    host.held.clear()
    assert cro_folder() == retry.parent
    # Only a free name or a real folder is a retry folder: a file and a dangling link at retry
    # names are passed, and nothing is bound outside.
    host.held.update({str(retry.parent), str(retry)})
    (retry.parent / "retry-3").write_text("kept", encoding="utf-8")
    outside = tmp_path / "outside"
    outside.mkdir()
    _link_directory(retry.parent / "retry-4", outside)
    outside.rmdir()
    assert cro_folder() == retry.parent / "retry-5" and not outside.exists()
    assert (retry.parent / "retry-3").read_text(encoding="utf-8") == "kept"
    sent = {d.get("bundle_directory") for d in host.sent}
    passed = (retry.parent / "retry-3", retry.parent / "retry-4", outside)
    assert not sent & {str(path) for path in passed}


def _link_directory(link: Path, target: Path) -> None:
    """A directory link made without privilege: a junction on Windows, a symlink elsewhere."""
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
        return
    link.symlink_to(target, target_is_directory=True)


def _assert_review_continue_host_loss(tmp_path, monkeypatch, capsys, accepted):
    """The full CLI may have filed an answer even though the review verb has returned no body."""

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    collection = _answers(workspace / "answers", "analyst-u1", "analyst-u2", workspace=workspace)
    task = str(uuid4())
    connection = client_module.LocalResearchConnection(
        workspace=str(workspace),
        workspace_id="test",
        url="http://127.0.0.1:40003",
        instance="0" * 32,
        token="0" * 32,
    )
    admitted = []

    class Exchange:
        def request(self, _verb, _path, *, body, headers):
            document = json.loads(body)
            if document["operation"] == "ROAD_PROPOSE":
                self.body = {}
                return
            assert document["operation"] == "AGENT_ANSWER_SUBMIT"
            if len(admitted) == accepted:
                raise ConnectionRefusedError
            admitted.append(document["bundle_directory"])
            self.body = {"status": "ACCEPTED", "agent_role": "ANALYST", "task_id": task}

        def getresponse(self):
            return SimpleNamespace(
                status=200,
                getheader=lambda _name: None,
                read=lambda: json.dumps(self.body).encode("utf-8"),
            )

        def close(self):
            pass

    monkeypatch.setattr(
        client_module,
        "connect_current_host",
        lambda *args, **kwargs: HostContact("SERVING", json.loads(connection.to_json())),
    )
    monkeypatch.setattr(client_module, "loopback_connection", lambda *_args: Exchange())
    line = ["--workspace", str(workspace), "review", "continue", "--dir", str(collection)]
    assert main(line, serve=lambda _: pytest.fail("no serve")) == 4
    answer = json.loads(capsys.readouterr().out)
    assert answer["failure_code"] == "local_client.service_not_running"
    assert len(admitted) == accepted
    if accepted:
        assert answer["next_action"] == "RECONNECT_AND_INSPECT_SAME_TASK"
        assert list(answer["next_requests"]) == ["serve", "read"]
        assert answer["next_requests"]["read"] == {"operation": "STATUS", "task_id": task}
        commands = answer["next_commands"]
        assert list(commands) == ["serve", "read"]
        assert shlex.split(commands["serve"])[-3:] == ["serve", "--no-browser", "--detach"]
        assert shlex.split(commands["read"])[-3:] == ["task", "show", task]
    else:
        assert answer["next_requests"]["retry"]["prefix"]


def test_review_continue_names_each_correction_and_goes_no_further(tmp_path: Path) -> None:
    """requirement: an answer the Host asks to correct is named with its
    problems; the accepted ones stand, and nothing past the submissions runs."""
    host = _ReviewHost(tmp_path / "workspace", correct="analyst-u2")
    root = _answers(
        host.workspace / "analysts", "analyst-u1", "analyst-u2", workspace=host.workspace
    )
    answer = client_module._continue_steps(host, _continue_args(root))  # type: ignore[arg-type]

    assert answer["status"] == "REVIEW_ANSWERS_NEED_CORRECTION"
    assert [c["bundle_directory"] for c in answer["corrections"]] == [str(root / "analyst-u2")]
    assert answer["corrections"][0]["problems"][0]["item"] == 1
    assert [r["task_id"] for r in answer["receipts"]] == ["t-analyst-u1"]
    assert not any(d["operation"] in {"STATUS", "EVIDENCE_CRO"} for d in host.sent)
    # A folder with no answer, as a day with nothing new leaves it, offers the named strategy's
    # last review (the review of a28b30c73: unscoped, it named another strategy's).
    with pytest.raises(client_module.LocalResearchClientError) as missing:
        client_module._continue_steps(host, _continue_args(host.workspace / "none"))  # type: ignore[arg-type]
    refusal, unscoped = client_failure(str(missing.value), {}, None, 1.0, False)
    assert "NOTHING_NEW" in refusal.detail and "--package" in refusal.detail and not unscoped
    with pytest.raises(client_module.LocalResearchClientError) as named:
        client_module._continue_steps(host, _continue_args(host.workspace / "none", package="pkg"))  # type: ignore[arg-type]
    scoped, offered = client_failure(str(named.value), {}, None, 1.0, False)
    last = offered["next_requests"]["last_review"]
    assert scoped == refusal and last["strategy_package_id"] == "pkg"
    assert last["history_kind"] == "CRO_REVIEW" and last["history_limit"] == 1


def test_a_dated_review_goes_on_to_the_committee_its_evidence_offers(tmp_path: Path) -> None:
    """requirement: a dated update's published review answers with the committee its Evidence
    offers, ahead of an inactive strategy's activation."""
    host = _ReviewHost(tmp_path / "workspace", dated=True)
    root = _answers(host.workspace, "cro", workspace=host.workspace) / "cro"
    args = _continue_args(root, package="pkg")
    answer = client_module._continue_steps(host, args)  # type: ignore[arg-type]

    assert answer["status"] == "REVIEW_PUBLISHED", answer
    assert "next_action" not in answer
    assert answer["next_requests"]["committee"] == {
        "operation": "COMMITTEE_OPEN",
        "update_task_id": "u",
    }
    assert answer["next_requests"]["activate"] == {"operation": "STRATEGY_ACTIVATE"}


def test_review_continue_publishes_the_cros_review_and_reads_the_activation_offer(
    tmp_path: Path,
) -> None:
    """requirement: after the CRO's answer its publication is followed and
    the answer is Evidence's state with the strategy's activation offer and reviewed holdings."""
    host = _ReviewHost(tmp_path / "workspace")
    root = _answers(host.workspace, "cro", workspace=host.workspace) / "cro"
    (root / "workspace.json").write_text(
        json.dumps({"workspace": str(host.workspace.resolve())}) + "\n", encoding="utf-8"
    )
    request = host.request
    other_offer = analyst_reads_answer(host.workspace, 2, bundle_bytes=300_001)

    def with_other_pending(document, timeout=None):
        if document["operation"] == "ANALYST_READS":
            return {
                "status": "ANALYST_READS",
                "pending_analyst_reads": {
                    key: other_offer[key] for key in ("ask_now", "person_questions")
                },
            }
        return request(document, timeout)

    host.request = with_other_pending
    answer = client_module._continue_steps(  # type: ignore[arg-type]
        host, _continue_args(root, package="pkg")
    )

    assert answer["status"] == "REVIEW_PUBLISHED" and "next_action" not in answer
    assert answer["evidence"]["state"] == "ALTERNATIVE_EVIDENCE_READY_FOR_REVIEW"
    assert answer["activation"]["review_holdings"] == {"positions": []}
    assert answer["next_requests"] == {"activate": {"operation": "STRATEGY_ACTIVATE"}}
    assert host.sent[0]["operation"] == "AGENT_ANSWER_SUBMIT"


class _FirstUseHost:
    """A Host answering a first use's goal, data issues and preparation as their owners do;
    ``stopped`` holds the statuses of a stopped preparation's data issues."""

    workspace_purpose = "RESEARCH"

    def __init__(self, workspace: Path, *, stopped: tuple[str, ...] = (), prepared: bool = False):
        self.workspace, self.goal, self.prepared = workspace, None, prepared
        self.stopped, self.resumes = list(stopped), 1
        self.sent: list[dict[str, Any]] = []
        self.binding: dict[str, Any] | None = None
        self.forward: dict[str, Any] = {"status": "NO_RESEARCH_STRATEGY_INSTALLED"}
        self.forwards: list[dict[str, Any]] = []  # one per installed package, when set
        self.goals = GoalApplication(
            goal_store(workspace / "artifacts", f"client-goal-{workspace.name}"),
            lambda: datetime(2026, 10, 10, tzinfo=UTC),
            lambda *_: {},
            lambda _: datetime(2026, 10, 10, tzinfo=UTC),
            {}.get,
            workspace=workspace,
            preparation_completed=lambda: self.prepared,
        )

    def request(self, document: dict[str, Any], timeout: float | None = None) -> dict[str, Any]:
        self.sent.append(document)
        match document["operation"]:
            case "GOAL_OPEN":
                try:
                    opened = self.goals.operate(
                        PortfolioResearchOperationRequest(**document), "EXTERNAL_AUTOMATION"
                    )
                except ValueError as error:
                    opened = {"status": "REFUSED", "failure_code": str(error)}
                return {**opened, "session_binding": self.binding} if self.binding else opened
            case "DATA_ISSUES":
                resume = {"operation": "WORKSPACE_PREPARE_PLAN"}
                offers = {
                    f"continue:t-{n}": {**resume, "recovery_task_id": f"t-{n}"}
                    for n in range(1, self.resumes + 1)
                    if self.stopped
                }
                confirm = {"confirm:c1:retain": {"operation": "DATA_ISSUE_CONFIRM"}}
                return {
                    "issues": [{"status": status} for status in self.stopped],
                    "next_requests": {**offers, **confirm},
                }
            case "WORKSPACE_SHOW":
                # An input's flows follow the RUN_FORWARD intents, without a `flow` of their own.
                inputs = {"research_input_id": "in-1", "flows": []}
                forwards = self.forwards or [{"flow": "RUN_FORWARD", **self.forward}]
                return {"intents": [*forwards, inputs]}
            case "WORKSPACE_PREPARE_PLAN" if self.prepared:
                prepared = {"inputs": [{"input_id": "in-1"}], "published_binding_hash": "b"}
                return {"status": "ALREADY_PREPARED", **prepared}
            case "WORKSPACE_PREPARE_PLAN":
                recovery = {k: v for k, v in document.items() if k.startswith("recovery_")}
                confirm = {"operation": "WORKSPACE_PREPARE_CONFIRM", "preparation_plan_hash": "p"}
                return {"status": "PLANNED", "next_requests": {"confirm": {**confirm, **recovery}}}
            case "WORKSPACE_PREPARE_CONFIRM":
                task = "t-resumed" if self.stopped else "t-1"
                return {"status": "ADMITTED", "task_id": task, "lifecycle": "QUEUED"}
            case "STATUS" if document["task_id"] == "t-1":
                self.stopped = ["AWAITING_CHOICE"]
                return {"lifecycle": "BLOCKED", "latest_failure_code": "data.truth_review_required"}
            case "STATUS":
                self.prepared = True
                return {"status": "SUCCEEDED", "lifecycle": "SUCCEEDED", **document}
        raise AssertionError(document)


def _first_use(
    host: _FirstUseHost,
    named: str = "2026-10-12",
    *,
    setup_ready: bool = True,
    offered: str | None = None,
    **fields: Any,
) -> dict[str, Any]:
    """Run the first use; its agent setup counts as filled unless the test reads the real gate
    (a fresh checkout, as on GitHub's runners, has no installed command or retrieval runtime).
    Given ``offered``, a command the product printed, it runs that command as the CLI parses it."""
    args: Any = SimpleNamespace(
        objective="Positions for Monday.",
        target_date=named,
        max_wait=None,
        output=None,
        **{"command": "first-use", "notify": None, **fields},
    )
    if offered is not None:
        words = shlex.split(offered)
        args = command_parser().parse_args(words[words.index("first-use") :])
    args.agent_setup = native_setup.agent_setup
    reading = native_bridge.setup_reading

    def filled(*where: Any) -> dict[str, Any]:  # the gate's items present, every other item as read
        found = reading(*where)
        return {
            **found,
            **{k: {**(found.get(k) or {}), "present": True} for k in native_bridge.SETUP_GATE},
        }

    ready = mock.patch.object(native_bridge, "setup_reading", filled)
    with chdir(host.workspace.parent), ready if setup_ready else nullcontext():
        return client_module._first_use_steps(host, args)  # type: ignore[arg-type]


def _assert_first_use_continues_on_the_same_task(
    tmp_path,
    monkeypatch,
    capsys,
    view: str,
) -> None:
    """A real CLI cap resumes the owner-held preparation using a free answer path."""
    host = _FirstUseHost(tmp_path)
    host.forward = {"strategy_package_id": "pkg", "status": "ACTIVE"}
    task_id = str(uuid4())
    now = 0.0
    admissions = []
    reads = []
    held = False
    finishing = False
    original = host.request

    def receive(document, timeout=None):
        nonlocal now, held
        operation = document["operation"]
        if operation == "WORKSPACE_PREPARE_CONFIRM":
            assert not held
            held = True
            admissions.append(task_id)
            return {"status": "ADMITTED", "lifecycle": "QUEUED", "task_id": task_id}
        if operation == "WORKSPACE_PREPARE_PLAN" and held and not host.prepared:
            return {"status": "REUSED_EXACT", "lifecycle": "RUNNING", "task_id": task_id}
        if operation == "STATUS":
            reads.append(document["task_id"])
            if finishing:
                host.prepared = True
                return {"status": "SUCCEEDED", "lifecycle": "SUCCEEDED", "task_id": task_id}
            if document.get("wait_seconds"):
                now += 2
            return {"status": "RUNNING", "lifecycle": "RUNNING", "task_id": task_id}
        return original(document, timeout)

    monkeypatch.setattr(host, "request", receive)
    monkeypatch.setattr(client_module, "attached", lambda *a, **k: host)
    monkeypatch.setattr(client_module, "LocalResearchClient", lambda *a, **k: host)
    monkeypatch.setattr(native_bridge, "first_use_setup", lambda *_: ({}, None))
    monkeypatch.setattr(client_module.time, "monotonic", lambda: now)
    powershell = view == "powershell"
    summary = view == "oversize-claude-summary"
    saved = view not in {
        "stdout",
        "oversize-stdout",
        "oversize-claude-stdout",
    }
    oversized = view.startswith("oversize-")
    if view.startswith("oversize-claude-"):
        monkeypatch.delenv("CODEX_THREAD_ID", raising=False)
        monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", str(uuid4()))
    long_continuation = view == "long-continuation"
    if oversized:
        # Long enough that the print overflows under a short folder, and short enough that the
        # question still stands in it under a long one: the folder is part of the command.
        launcher = "C:/proof/" + "\u79d1" * 180 + "/alphalattice.exe"
        monkeypatch.setattr(cli_contract, "command_prefix", lambda **_: (launcher,))
    sentence = "\u95ee" * 1200 if long_continuation else "Positions for Monday."
    if powershell:
        sentence = (
            "Positions for \u201cMonday\u201d from the person\u2019s \u201eopening\u201c notes.\n"
            'Use "C:\\research\\" and keep the $100 limit in C:\\research\\'
        )
        echo = tmp_path / "echo.py"
        echo.write_text("import json, sys\nprint(json.dumps(sys.argv[1:]))\n", encoding="utf-8")
        monkeypatch.setattr(
            cli_contract, "command_prefix", lambda **_: ("alphalattice-echo", echo.name)
        )
    monkeypatch.setenv("ALPHALATTICE_SHELL", "powershell" if powershell else "posix")
    monkeypatch.chdir(tmp_path)
    saved_path = tmp_path / "answer.json"
    if not saved:
        saved_path.write_text("an earlier answer", encoding="utf-8")
    prefix = ["--workspace", str(tmp_path), "--request-timeout", "37"]
    argv = [
        *prefix,
        *(["--view", "summary"] if summary else []),
        "first-use",
        "prepare",
        "--sentence",
        sentence,
        "--date",
        "2026-10-12",
        "--max-wait",
        "1",
        *(["--output", str(saved_path)] if saved else []),
        *(["--list", "large"] if powershell else []),  # the road whose book run sends a document
    ]
    assert main(argv, serve=lambda _: pytest.fail("no serve")) == 3
    output = capsys.readouterr()
    answer = json.loads(output.out)
    assert next(iter(answer)) == "status", answer
    # The question's words stand whole, once: on a line of their own where the session reads the
    # command as it runs, else in the answer. Every other part is read from the saved answer, which
    # a first use given no `--output` saves itself.
    assert len(output.out.encode("utf-8")) + len(output.err.encode("utf-8")) <= PRINT_BYTES
    kept = Path(answer["output_file"])
    assert (kept == saved_path) == saved
    assert saved or kept == host.workspace / "output/answers/first-use-prepare-2026-10-12.json"
    saved_first_use = json.loads(kept.read_text(encoding="utf-8"))["first_use"]
    lines = [json.loads(line) for line in output.err.splitlines()]
    (asks,) = [line["ask_now"] for line in (*lines, answer) if line.get("ask_now")]
    intact = saved_first_use["ask_now"]
    said = "prompt_zh" if long_continuation else "prompt"  # in the sentence's own language
    assert [ask[said] for ask in asks] == [ask[said] for ask in intact] and len(asks) == 1
    assert client_module.answer_part({"first_use": saved_first_use}, "first_use.ask_now.0.relay")
    if oversized:
        assert ("ask_now" in answer) == view.startswith("oversize-claude-")
        named = [name.partition(".")[0] for name in answer["omitted_sections"]]
        # Beside a command this long the names give way to `data`, the whole answer.
        assert "first_use" in named or "data" in named
        return
    if long_continuation:
        assert "next_command" not in answer
        printed = saved_first_use["continuation"]
    else:
        printed = answer["next_command"]
    if powershell:
        script = tmp_path / "continue.ps1"
        steps = {step["step"]: step["command"] for step in saved_first_use["road"]}
        booked = steps["book"]
        executable = sys.executable.replace("'", "''")
        script.write_text(
            f"Set-Alias alphalattice-echo '{executable}'\n{printed}\n{booked}\n",
            encoding="utf-8-sig",
        )
        ran = spawn.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            stdin=subprocess.DEVNULL,
            timeout=30,
            check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        words, book = map(json.loads, ran.stdout.splitlines())
        # The road's book run reaches the program with its document whole.
        assert json.loads(book[book.index("--file") + 1]) == {"strategy_package_id": "<package>"}
    else:
        words = shlex.split(printed)
    assert words[words.index("--sentence") + 1] == sentence
    assert words[words.index("--request-timeout") + 1] == "37"
    goal = host.goal
    assert words[words.index("--goal") + 1] == goal
    resumed = Path(words[words.index("--output") + 1])
    assert resumed.parent == tmp_path and resumed != saved_path and not resumed.exists()

    finishing = True
    workspace = words[words.index("--workspace") :]
    assert main(workspace, serve=lambda _: pytest.fail("no serve")) == 0
    assert resumed.is_file() and admissions == [task_id] and set(reads) == {task_id}
    assert host.goal == goal


@pytest.mark.proves("local_application.first_use_offers_delegated_network")
def test_first_use_offers_delegated_network_before_daily_consent(tmp_path, setup_done):
    """The plan's delegated opening is sent by the flow, which plans again: no agent step."""
    from alphalattice.control.workspace_runtime.network_access import NetworkAccess

    host = _FirstUseHost(tmp_path / "workspace")
    host.forward = {"strategy_package_id": "pkg", "status": "ACTIVE"}  # its road ends here
    request = host.request
    sent, allowed = [], []

    def on_request(document, timeout=None):
        operation = document["operation"]
        if operation == "DATA_ISSUES":
            return {"issues": [], "next_requests": {}}
        if operation == "WORKSPACE_PREPARE_PLAN" and allowed:
            return {"status": "ALREADY_PREPARED", "next_requests": {}}
        if operation == "WORKSPACE_PREPARE_PLAN":
            access = NetworkAccess(False, "DEFAULT").body(
                for_refusal=True, delegation=f"first-use-goal:{host.goal}"
            )
            return {
                "status": "CONFIRMATION_REQUIRED",
                "next_action": "ADMIT_SOURCE_ACCESS_THEN_PREVIEW_AGAIN",
                "next_requests": {},
                "source_access": {"network_access": access},
            }
        if operation == "NETWORK_ACCESS_SET":
            sent.append(document)
            allowed.append(True)
            return {"status": "NETWORK_ACCESS", "network_allowed": True, "outcome": "OK"}
        return request(document, timeout=timeout)

    host.request = on_request
    from alphalattice.interface.local_application.goals import FIRST_USE_ASK_NOW

    answer = _first_use(host)
    assert sent == [{"operation": "NETWORK_ACCESS_SET", "network_enabled": True}]
    assert answer["status"] == "ALREADY_PREPARED", answer
    assert answer.get("next_action") != "SET_NETWORK_UNDER_FIRST_USE_DELEGATION"
    steps = [s["step"] for s in answer["first_use"]["steps"]]
    at = steps.index("network")
    assert steps[at - 1 : at + 2] == ["plan", "network", "plan"], steps
    assert answer["first_use"]["person_questions"][0]["code"] == "network.daily_updates"
    assert answer["first_use"]["before_first_use"][1] == FIRST_USE_ASK_NOW[0]


@pytest.mark.parametrize(
    ("stopped", "resumes", "resumed"),
    [
        (("CONFIRMED_PENDING_REVALIDATION",) * 2, 1, True),
        (("CONFIRMED_PENDING_REVALIDATION", "OPTION_REFUSED"), 1, False),
        (("WAITING_FOR_RETRY",), 1, False),
        (("CONFIRMED_PENDING_REVALIDATION",), 2, False),
    ],
    ids=["all-confirmed", "one-refused", "one-waiting", "two-stopped"],
)
def test_a_first_use_resumes_its_stopped_preparation_only_once_every_decision_is_confirmed(
    tmp_path: Path,
    setup_done: dict[str, str],
    stopped: tuple[str, ...],
    resumes: int,
    resumed: bool,
) -> None:
    """requirement (fewer agent steps): the same call resumes one stopped preparation once every
    decision is confirmed, and otherwise stops at the issues."""
    host = _FirstUseHost(tmp_path / "workspace", stopped=stopped)
    host.resumes = resumes
    host.forward = {"strategy_package_id": "pkg", "status": "ACTIVE"}  # its road ends here
    answer = _first_use(host)

    confirms = [d for d in host.sent if d["operation"] == "WORKSPACE_PREPARE_CONFIRM"]
    assert [d.get("recovery_task_id") for d in confirms] == (["t-1"] if resumed else [])
    assert (answer["first_use"].get("stopped_at") == "issues") is not resumed


class _RoadHost(_FirstUseHost):
    """A first use's Host that also answers the road past preparation as its owners do: the
    strategy's controls, plan, preparation and installation, the book, its activation and the
    date's update; the review's own operations are a `_ScriptedHost`'s."""

    def __init__(self, workspace: Path) -> None:
        super().__init__(workspace, stopped=("CONFIRMED_PENDING_REVALIDATION",))
        self.review = _ScriptedHost(workspace)
        self.held = False
        self.road = True  # the Host starts the review road on the activated book
        self.asks_analysts = False  # the road stops at its own question on who reads
        self.active = False  # the book's activation ended after the call's wait
        self.short: dict[str, Any] | None = None  # the activation of a book too short to run on
        self.packages = ["pkg"]
        self.first_use: str | None = None  # the package the installation names for a first use
        self.evidence_stops: list[dict[str, Any]] = []
        """The Evidence preview's stops before it is ready, each answered once."""
        self.consent: dict[str, Any] = {"status": "CONSENT_SET"}
        self.build_stop: dict[str, Any] | None = None  # the strategy's preparation refuses so

    def request(self, document: dict[str, Any], timeout: float | None = None) -> dict[str, Any]:
        task = {"status": "ADMITTED", "lifecycle": "QUEUED"}
        match document["operation"]:
            case "RESEARCH_STRATEGY_PREPARE" if self.build_stop is not None:
                answer = self.build_stop
            case "ACTIVITY_LIST":  # a Codex queue the Host can wake
                answer = {"observer": {"codex_queue": {"present": True}}}
            case "WAKE_REGISTER":
                answer = {"status": "WAKE_REGISTERED", "task_id": document["task_id"], "wake": "w"}
            case "EVIDENCE_PREVIEW" if self.evidence_stops:
                answer = self.evidence_stops.pop(0)
            case "EVIDENCE_INSTALL":
                answer = {**task, "task_id": "t-install"}
            case "EVIDENCE_CONSENT_SET":
                answer = self.consent
            case "RESEARCH_STRATEGY_CONTROLS":
                plan = {"operation": "RESEARCH_STRATEGY_PLAN", "experiment_document": {}}
                answer = {"status": "CONTROLS", "next_requests": {"plan": plan}}
            case "RESEARCH_STRATEGY_PLAN":
                prepare = {"operation": "RESEARCH_STRATEGY_PREPARE", "experiment_plan_hash": "e"}
                answer = {"next_requests": {"prepare": prepare}}
            case "RESEARCH_STRATEGY_PREPARE":
                install = {"operation": "RESEARCH_STRATEGY_INSTALL", "task_id": "t-strategy"}
                answer = {**task, "task_id": "t-strategy"}
                answer["next_requests"] = {"install_non_default": install}
            case "RESEARCH_STRATEGY_INSTALL":
                answer = {"status": "INSTALLED", "strategy_package_ids": self.packages}
                if self.first_use is not None:
                    answer["first_use_strategy_package_id"] = self.first_use
            case "RUN":
                assert document["spec"] == {"strategy_package_id": "pkg"}
                answer = {**task, "task_id": "t-book"}
            case "CONTROLS" if self.short is not None:
                answer = {"activation": self.short}
            case "CONTROLS" if self.active:
                answer = {"activation": {"status": "ACTIVE", "book_task_id": "t-book"}}
            case "CONTROLS":
                activate = {"operation": "STRATEGY_ACTIVATE", "task_id": "t-book"}
                answer = {
                    "activation": {"status": "INACTIVE", "next_requests": {"activate": activate}}
                }
            case "STRATEGY_ACTIVATE_RUN":
                assert document["task_id"] == "t-book"
                answer = {**task, "task_id": "t-activate"}
            case "STATUS" if document.get("task_id") == "t-activate":
                plan = {"status": "HELD" if self.held else "PLANNED"}
                update = {"plan": plan, **({} if self.held else {"run": {**task, "task_id": "u"}})}
                activation = {
                    "status": "ACTIVATED",
                    "strategy_package_id": "pkg",
                    "update": update,
                }
                if self.road:
                    review = {"operation": "ROAD_RUN", "road_id": "r-1"}
                    activation["next_requests"] = {"review": review}
                answer = {
                    "lifecycle": "SUCCEEDED",
                    "task_id": "t-activate",
                    "activation_result": activation,
                }
            case "ROAD_PROPOSE":  # the road a folder's checkpoints named, on its update
                found = {"road_id": "r-1", "road_inputs": {"update_task_id": "u"}}
                answer = {"status": "ROAD_PROPOSED", **(found if self.road else {})}
            case "ROAD_RUN":  # the Host's review road on the activated book, at its briefs
                checkpoint = {
                    "next_action": "DISPATCH_ANALYSTS",
                    "analyst_bundles": [{"bundle_directory": "a", "answer_file": "a/answer.json"}],
                }
                answer = {"status": "JUDGEMENT", "road_id": "r-1", "checkpoint": checkpoint}
                if self.asks_analysts:
                    asked = {"question": "This review has 1 Analyst bundle.", "question_id": "q"}
                    relay = {"operation": "ANALYST_READS_SET", "person_confirmation": asked}
                    checkpoint = {
                        "status": "PERSON_DECISION",
                        "next_action": "ASK_THE_PERSON_ONCE",
                        "detail": "Ask about these bundles.",
                        "person_questions": [{"code": "review.analyst_reads", **asked}],
                        "ask_now": [asked["question"]],
                        "next_requests": {"relay": relay},
                    }
                    answer = {
                        "status": "PERSON_DECISION",
                        "road_id": "r-1",
                        "checkpoint_seq": 3,
                        "next_action": checkpoint["next_action"],
                        "detail": checkpoint["detail"],
                        "checkpoint": checkpoint,
                        "next_requests": {
                            "relay": relay,
                            "run": {
                                "operation": "ROAD_RUN",
                                "road_id": "r-1",
                                "road_checkpoint": 3,
                            },
                        },
                    }
            case "RESEARCH_UPDATE_READBACK" | "ANALYST_READS" | "AGENT_BUNDLE_PREPARE":
                answer = self.review.request(document, timeout)
            case operation if operation.startswith("EVIDENCE_"):
                answer = self.review.request(document, timeout)
            case _:
                return super().request(document, timeout)
        self.sent.append(document)
        return answer


class _AskingHost(_RoadHost):
    """A first use's Host whose preparation runs 700 s of its own clock, which only a wait moves,
    and whose opening asks the questions the person has not answered."""

    PREPARES: ClassVar[float] = 700.0

    def __init__(self, workspace: Path) -> None:
        super().__init__(workspace)
        self.stopped = []
        self.now = 0.0
        self.admitted: list[str] = []
        self.ends_at = 0.0
        self.answered: set[str] = set()
        self.said_no = False  # a no names no reader, so the review asks its own question
        self.replies_at: float | None = None  # the person answers while the command runs
        self.dies_at: str | None = None  # the step at which the command is lost
        self.workbench_open = False

    def answer_all(self) -> None:
        self.answered = {"network.daily_updates"}

    def request(self, document: dict[str, Any], timeout: float | None = None) -> dict[str, Any]:
        operation, task = document["operation"], document.get("task_id")
        step = "ISSUE" if document.get("opening_asks") else operation
        if step == self.dies_at:
            self.dies_at = None
            raise KeyboardInterrupt
        # The Host prepares by itself: its clock ends the preparation, whoever waits.
        self.prepared = bool(self.admitted) and self.now >= self.ends_at
        if operation == "WORKSPACE_PREPARE_PLAN" and self.admitted and not self.prepared:
            return {"status": "RUNNING", "lifecycle": "RUNNING", "task_id": self.admitted[-1]}
        if operation == "WORKSPACE_PREPARE_CONFIRM":
            self.admitted.append(f"t-prepare-{len(self.admitted)}")
            self.ends_at = self.now + self.PREPARES
            goal, admitted = self.goals.first_use(), {"task_id": self.admitted[-1]}
            assert goal is not None
            self.goals.store.attribute(goal.goal_id, {"operation": operation, **admitted})
            return {"status": "ADMITTED", "lifecycle": "QUEUED", **admitted}
        if operation == "STATUS" and task in self.admitted:
            self.now = min(self.now + document.get("wait_seconds", 0.0), self.ends_at)
            if self.replies_at is not None and self.now >= self.replies_at:
                self.answer_all()
            self.prepared = self.now >= self.ends_at
            return {"lifecycle": "SUCCEEDED" if self.prepared else "RUNNING", "task_id": task}
        self.asks_analysts = "network.daily_updates" not in self.answered or self.said_no
        answer = super().request(document, timeout)
        if operation == "GOAL_OPEN" and (asked := answer.get("person_questions")):
            left = [
                {**question, "question_id": f"q-{question['code']}"}
                | ({"on_the_page": True} if self.workbench_open else {})
                for question in asked
                if question["code"] not in self.answered
            ]
            answer = {**answer, "person_questions": left}
            if left and document.get("opening_asks"):  # as the dispatcher, past its offers' write
                ids = [question["question_id"] for question in left]
                goal = UUID(answer["goal_id"])
                answer["opening_asks"] = self.goals.store.issue_opening(goal, ids, "now")
        return answer


def _printed(host: _AskingHost, words: list[str], capsys: pytest.CaptureFixture[str]) -> Any:
    """What one typed command prints, as its agent reads it."""
    capsys.readouterr()
    main(["--workspace", str(host.workspace), *words], serve=lambda _: pytest.fail("no serve"))
    return json.loads(capsys.readouterr().out)


@pytest.fixture
def asking(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _AskingHost:
    host = _AskingHost(tmp_path / "workspace")
    host.workspace.mkdir()
    monkeypatch.setattr(client_module, "attached", lambda *a, **k: host)
    monkeypatch.setattr(client_module, "LocalResearchClient", lambda *a, **k: host)
    monkeypatch.setattr(native_bridge, "first_use_setup", lambda *_: ({}, None))
    monkeypatch.setattr(client_module.time, "monotonic", lambda: host.now)
    monkeypatch.setattr(client_module, "spaced", lambda *_: None)
    monkeypatch.setenv("ALPHALATTICE_SHELL", "posix")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "session-1")
    monkeypatch.chdir(tmp_path)
    return host


_FIRST_USE_WORDS = [
    *("first-use", "prepare", "--sentence", "Positions for Monday.", "--date", "2026-10-12"),
    *("--max-wait", "540"),
]
_ASK = "ASK_THE_PERSON_THEN_RUN_THE_CONTINUATION"
_CODES = ["network.daily_updates"]


def _session_of(app: str, session: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Run the next commands as one session of `app`, declared by the least a file says."""
    least = AgentHost(
        app,
        app,
        "MY_AGENT_SESSION_ID",
        "wait for it",
        f".{app}/settings.json",
        behavior=AppBehavior(track_session_requests=True),
    )
    monkeypatch.setattr(agent_hosts, "AGENT_HOSTS", {app: least, **AGENT_HOSTS})
    for module in (client_module, cli_contract):
        monkeypatch.setattr(module, "AGENT_HOSTS", {app: least, **AGENT_HOSTS})
        monkeypatch.setattr(module, "agent_session", lambda _environ: (app, session))


def _onward(answer: dict[str, Any], verb: str = "first-use") -> list[str]:
    """The words of the one command an answer says to run next, which holds the call."""
    assert "run_in_background" not in json.dumps(answer)
    words = shlex.split(answer["next_command"])
    return words[words.index(verb) :]


@pytest.mark.parametrize(
    ("app", "reply"),
    [
        *(("claude-code", 300.0), ("claude-code", 900.0), ("claude-code", None)),
        *(("vs-code", 300.0), ("an-app-of-its-own", 300.0)),
    ],
    ids=["before", "after", "never", "vs-code", "an-app-we-never-saw"],
)
@pytest.mark.proves("local_application.first_use_ends_once_to_ask")
def test_a_literal_follower_asks_then_goes_on_to_the_review(
    asking: _AskingHost,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    app: str,
    reply: float | None,
) -> None:
    """One step at a time: the first call answers with the questions, the agent asks, and the
    reply, before the preparation ends or after it, is what it goes on from. The Host prepares
    meanwhile, so a late reply finds the data ready and nothing is waited for."""
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID")
    _session_of(app, "session-1", monkeypatch)
    answer = _printed(asking, _FIRST_USE_WORDS, capsys)
    assert (answer["outcome"], answer["status"], asking.now) == ("PENDING", "STILL_RUNNING", 0.0)
    assert answer["next_action"] == _ASK and "AskUserQuestion" in answer["detail"]
    assert ("Bash" in answer["detail"]) is (app == "claude-code")
    assert [item["kind"] for item in answer["ask_now"]] == _CODES
    onward = _onward(answer)
    assert float(onward[onward.index("--max-wait") + 1]) == 540.0

    # Another session, on a Host started since: the goal still says its questions were issued.
    asking.goals = _FirstUseHost(asking.workspace).goals
    _session_of(app, "session-2", monkeypatch)
    if reply is not None:
        asking.now = reply  # the person's own time, in which no command runs
        asking.answer_all()
    while (answer := _printed(asking, onward, capsys))["status"] == "STILL_RUNNING":
        assert answer["next_action"] != _ASK
        onward = _onward(answer)

    assert asking.admitted == ["t-prepare-0"]
    assert asking.now == max(asking.PREPARES, reply or 0.0)
    if reply is not None:
        assert answer["status"] == "JUDGEMENT"
        return
    # Repeated without a reply, it goes as far as the review, which waits for the one it needs.
    assert answer["next_action"] == "RELAY_FIRST_USE_ANSWERS"
    onward = _onward(answer, "road")
    asking.answer_all()
    asking.said_no = True  # then the review's own question on who reads is the one left
    asked = _printed(asking, onward, capsys)
    assert (asked["status"], asked["next_action"]) == ("PERSON_DECISION", "ASK_THE_PERSON_ONCE")
    asking.said_no = False
    assert _printed(asking, onward, capsys)["status"] == "JUDGEMENT"


@pytest.mark.proves("local_application.first_use_ends_once_to_ask")
def test_an_open_workbench_asks_and_the_first_use_goes_on(
    asking: _AskingHost, capsys: pytest.CaptureFixture[str]
) -> None:
    """Overview shows the questions, so the early answer points there and its command needs no
    reply; the person answers on the page while it runs."""
    asking.workbench_open = True
    answer = _printed(asking, _FIRST_USE_WORDS, capsys)
    assert (answer["status"], asking.now) == ("STILL_RUNNING", 0.0)
    assert answer["next_action"] != _ASK and "ask_now" not in answer
    assert "on Overview" in answer["detail"] and "needs no reply" in answer["detail"]

    asking.replies_at = 600.0
    onward = _onward(answer)
    while (answer := _printed(asking, onward, capsys))["status"] == "STILL_RUNNING":
        assert "on Overview" not in str(answer.get("detail"))  # said once
        onward = _onward(answer)
    assert answer["status"] == "JUDGEMENT" and asking.now == asking.PREPARES


@pytest.mark.proves("local_application.first_use_ends_once_to_ask")
def test_codex_reads_the_questions_as_it_runs_and_waits_as_before(
    asking: _AskingHost, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID")
    monkeypatch.setenv("CODEX_THREAD_ID", "thread-1")
    line = ["--workspace", str(asking.workspace), *_FIRST_USE_WORDS]
    main(line, serve=lambda _: pytest.fail("no serve"))
    printed = capsys.readouterr()
    first, lines = json.loads(printed.out), map(json.loads, printed.err.splitlines())
    (opening,) = [line for line in lines if "ask_now" in line]
    assert (first["status"], asking.now) == ("STILL_RUNNING", 540.0)
    assert first["next_action"] != _ASK and "ask_now" not in first  # its first line asked
    assert [item["kind"] for item in opening["ask_now"]] == _CODES
    assert not any("opening_asks" in sent for sent in asking.sent)


@pytest.mark.parametrize("case", ["prepared-at-once", "lost-after-its-admission", "lost-unissued"])
@pytest.mark.proves("local_application.first_use_ends_once_to_ask")
def test_the_questions_are_asked_once_whatever_came_of_the_first_call(
    asking: _AskingHost, capsys: pytest.CaptureFixture[str], case: str
) -> None:
    """A preparation that ended at once is no reason to go on into the strategy and the book
    unasked, and a call lost before the Host issued the questions asked nothing: the next one
    does, once."""
    if case == "prepared-at-once":
        asking.PREPARES = 0.0
    else:
        asking.dies_at = "STATUS" if case == "lost-after-its-admission" else "ISSUE"
        with pytest.raises(KeyboardInterrupt):
            _printed(asking, _FIRST_USE_WORDS, capsys)
        assert asking.admitted == ["t-prepare-0"]
        asking.goals = _FirstUseHost(asking.workspace).goals

    first = _printed(asking, _FIRST_USE_WORDS, capsys)

    assert (first["outcome"], first["next_action"], asking.now) == ("PENDING", _ASK, 0.0)
    assert (first["status"], first["task_id"]) == ("STILL_RUNNING", "t-prepare-0")
    assert _onward(first)[:2] == ["first-use", "prepare"]
    assert len(first["ask_now"]) == 1
    assert not any(sent["operation"] == "RUN" for sent in asking.sent)  # no book ran unasked
    again = _printed(asking, _FIRST_USE_WORDS, capsys)
    assert again.get("next_action") != _ASK and asking.admitted == ["t-prepare-0"]


_EVIDENCE_INSTALL = {"operation": "EVIDENCE_INSTALL", "evidence_setup": "--acquire-sec --install"}
_EVIDENCE_MISSING = {
    "status": "EVIDENCE_PREREQUISITES_MISSING",
    "next_requests": {"install": _EVIDENCE_INSTALL},
    "delegation": "first-use-goal:g",  # the caller's current first-use delegation, the Host's
    "setup": {"pack": {"present": True}},  # a directory check: the installer still decides
}
_CONSENT_SHORT = {
    "status": "REFUSED",
    "failure_code": "evidence.consent_required",
    "source_ways": {"next_requests": {"consent": {"operation": "EVIDENCE_CONSENT_SET"}}},
}


@pytest.mark.proves("local_application.first_use_carries_the_road")
def test_one_first_use_call_carries_the_road_to_the_reviews_preparation(
    tmp_path: Path,
    setup_done: dict[str, str],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """requirement (one agent wait): one first-use call opens the dated goal, asks the person's
    questions once as it opens, and carries the road to the review road the Host started on the
    activated book, joined at once, so its briefs reach the lead while the date's update runs."""
    host = _RoadHost(tmp_path / "workspace")
    # The installed two in their shipped order: the road takes the one the installation names.
    host.packages, host.first_use = ["pkg-2", "pkg"], "pkg"
    request = host.request
    before_wait = []

    def read_session(document, timeout=None):
        if document["operation"] == "ROAD_RUN":
            before_wait.extend(map(json.loads, capsys.readouterr().err.splitlines()))
            announced = [line for line in before_wait if line.get("step") == "review_road"]
            assert len(announced) == 1, (
                "The first-use session did not name the road before the wait"
            )
            assert announced[0]["road_id"] == document["road_id"]
            assert announced[0]["next_requests"] == {
                "run": {"operation": "ROAD_RUN", "road_id": "r-1"}
            }
        return request(document, timeout)

    with monkeypatch.context() as codex:
        codex.setenv("CODEX_THREAD_ID", "first-use-fixture")
        codex.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
        codex.setattr(host, "request", read_session)
        answer = _first_use(host, bundle_root=tmp_path / "analysts")

    sent = [d["operation"] for d in host.sent]
    assert {*sent} <= LEAD_STEP_OPERATIONS  # as the server sends it for a lead that only reads
    road = ("RESEARCH_STRATEGY_INSTALL", "RUN", "STRATEGY_ACTIVATE_RUN", "ROAD_RUN")
    assert [sent.index(operation) for operation in road] == sorted(
        sent.index(operation) for operation in road
    )
    assert sent.index("WORKSPACE_PREPARE_CONFIRM") < sent.index("RESEARCH_STRATEGY_CONTROLS")
    statuses = {d["task_id"] for d in host.sent if d["operation"] == "STATUS"}
    assert {"t-resumed", "t-strategy", "t-book", "t-activate"} <= statuses
    assert "u" not in statuses  # the road is joined at once, never after the update
    joined = next(d for d in host.sent if d["operation"] == "ROAD_RUN")
    named = str((tmp_path / "analysts").resolve())  # `--dir`, named in the activation
    assert {k: v for k, v in joined.items() if k != "wait_seconds"} == {
        "operation": "ROAD_RUN",
        "road_id": "r-1",
    }
    activated = next(d for d in host.sent if d["operation"] == "STRATEGY_ACTIVATE_RUN")
    assert activated["bundle_directory"] == named
    assert (answer["status"], answer["road_id"]) == ("JUDGEMENT", "r-1")
    assert answer["published_binding_hash"] == "b"  # the prepared data's version stays read
    assert answer["first_use"]["road"] and answer["first_use"]["date"]
    codes = [q["code"] for q in answer["first_use"]["person_questions"]]
    assert codes == _CODES
    book = {"operation": "RUN", "spec": {"strategy_package_id": "pkg-2"}}
    assert answer["first_use"]["other_packages"] == [{"strategy_package_id": "pkg-2", "book": book}]
    said = [*before_wait, *map(json.loads, capsys.readouterr().err.splitlines())]
    asks = [line for line in said if line.get("step") == "ask_now"]
    assert len(asks) == 1 and [ask["kind"] for ask in asks[0]["ask_now"]] == codes
    assert said.index(asks[0]) < next(
        i for i, line in enumerate(said) if line.get("operation") == "DATA_ISSUES"
    )

    # A wake's rerun names the road's package and update: with both packages forward, it joins
    # the road its folder names, building, booking and activating nothing again.
    host.prepared, sent_before = True, len(host.sent)
    host.forwards = [
        {"flow": "RUN_FORWARD", "strategy_package_id": "pkg", "activation": {"status": "ACTIVE"}},
        {"flow": "RUN_FORWARD", "strategy_package_id": "pkg-2", "status": "NO_BOOK_YET"},
    ]
    woken = _first_use(
        host, bundle_root=tmp_path / "woken-analysts", strategy_package_id="pkg", update_task_id="u"
    )
    assert woken["status"] == "JUDGEMENT", woken
    again = {d["operation"] for d in host.sent[sent_before:]}
    assert not again & {"RESEARCH_STRATEGY_CONTROLS", "RUN", "STRATEGY_ACTIVATE_RUN"}, again
    assert "ROAD_PROPOSE" in again and not any(
        d.get("task_id") == "u" for d in host.sent[sent_before:]
    )
    # A rerun on another update joins no road its folder names on "u": it reads its own update.
    sent_before = len(host.sent)
    other = _first_use(
        host, bundle_root=tmp_path / "woken-analysts", strategy_package_id="pkg", update_task_id="v"
    )
    assert other["status"] == "JUDGEMENT", other
    joined = [d for d in host.sent[sent_before:] if d["operation"] == "ROAD_RUN"]
    assert [d.get("road_inputs", {}).get("update_task_id") for d in joined] == ["v"], joined
    assert any(d.get("task_id") == "v" for d in host.sent[sent_before:])
    assert woken["first_use"]["other_packages"] == [{"strategy_package_id": "pkg-2", "book": book}]
    # The same command again after a wait that ended inside the activation names neither package
    # nor update: it takes the one package past its book and joins the review road the
    # activation approved on that book in its folder, booking and activating nothing again.
    host.active, sent_before = True, len(host.sent)
    brief = tmp_path / "analysts" / "analyst-u01" / "README.md"  # the road's briefs, written
    brief.parent.mkdir(parents=True)
    brief.write_bytes(b"brief")
    resumed = _first_use(host, bundle_root=tmp_path / "analysts")
    assert (resumed["status"], resumed["road_id"]) == ("JUDGEMENT", "r-1"), resumed
    again = host.sent[sent_before:]
    proposed = [d["road_inputs"] for d in again if d["operation"] == "ROAD_PROPOSE"]
    assert proposed == [client_module.first_use_review("pkg", named, book="t-book")["road_inputs"]]
    assert not {d["operation"] for d in again} & {"RUN", "STRATEGY_ACTIVATE_RUN"}, again
    host.active = False
    # A fresh start still refuses a folder holding files the review did not write, before its book.
    fresh = _RoadHost(tmp_path / "workspace-8")
    (tmp_path / "analysts-8").mkdir()
    (tmp_path / "analysts-8" / "notes.txt").write_bytes(b"mine")
    with pytest.raises(client_module.LocalResearchClientError, match="bundle_directory_exists"):
        _first_use(fresh, bundle_root=tmp_path / "analysts-8")
    assert not any(d["operation"] == "RUN" for d in fresh.sent)

    # Without --dir the same call reaches the review in the first use's own folder (the replay
    # below). A held update still joins the road on the book while the update waits for data.
    host = _RoadHost(tmp_path / "workspace-2")
    road = _first_use(host)
    assert (road["status"], road["road_id"]) == ("JUDGEMENT", "r-1"), road
    declaration = host.sent[0]["goal_declaration"]
    assert declaration["objective"] == "Positions for Monday."
    assert declaration["target_date"] == "2026-10-12"
    assert "2026-10-12" in declaration["criteria"][0]["text"]
    assert host.goal == str(host.goals.first_use().goal_id)
    host = _RoadHost(tmp_path / "workspace-3")
    host.held = True
    held = _first_use(host, bundle_root=tmp_path / "analysts-3")
    assert (held["status"], held["road_id"]) == ("JUDGEMENT", "r-1")
    # With no road from the Host (the network not allowed), the update is followed to its end
    # and the agent's own review runs on it; a held update then stops at the activation.
    host = _RoadHost(tmp_path / "workspace-5")
    host.road = False
    own = _first_use(host, bundle_root=tmp_path / "analysts-5")
    assert own["status"] == "JUDGEMENT", own
    joined = next(d for d in host.sent if d["operation"] == "ROAD_RUN")
    assert {k: v for k, v in joined.items() if k != "wait_seconds"} == (
        client_module.first_use_review("pkg", str((tmp_path / "analysts-5").resolve()), update="u")
    )
    assert any(d.get("task_id") == "u" for d in host.sent if d["operation"] == "STATUS")
    host = _RoadHost(tmp_path / "workspace-6")
    host.road, host.held = False, True
    held = _first_use(host, bundle_root=tmp_path / "analysts-6")
    assert held["first_use"]["stopped_at"] == "activate"
    assert not any(d["operation"] == "ROAD_RUN" for d in host.sent)
    # Data too thin for its strategy stops the build: the first use stands at its prepared data,
    # its version the preparation's, naming that stop, whose own offers are its next steps.
    host = _RoadHost(tmp_path / "workspace-9")
    code = "model_training.complete_model_history_unavailable"
    replan = {"replan": {"operation": "MODEL_TRAINING_INPUT_PLAN"}}
    host.build_stop = {"status": "REFUSED", "failure_code": code, "next_requests": replan}
    thin = _first_use(host, bundle_root=tmp_path / "analysts-9")
    assert (thin["status"], thin["next_requests"]) == ("ALREADY_PREPARED", replan), thin
    assert thin["published_binding_hash"] == "b" and "failure_code" not in thin, thin
    assert thin["first_use"]["stopped_at"] == "strategy", thin["first_use"]
    assert thin["first_use"]["stop"] == {"failure_code": code}
    # A build still running under a Codex wake answers that wake, its Task and receipt kept.
    monkeypatch.setenv("CODEX_THREAD_ID", "thread-1")
    host = _RoadHost(tmp_path / "workspace-10")
    opened = host.request

    def prepared_once_opened(document: dict[str, Any], timeout: float | None = None) -> Any:
        answer = opened(document, timeout)  # its data stands by the time the call reads it
        host.prepared = host.prepared or document["operation"] == "GOAL_OPEN"
        return answer

    monkeypatch.setattr(host, "request", prepared_once_opened)
    waked = _first_use(
        host, bundle_root=tmp_path / "analysts-10", notify="codex-queue", command="first-use"
    )
    assert (waked["status"], waked["task_id"], waked["wake"]) == (
        "WAKE_REGISTERED",
        "t-strategy",
        "w",
    )
    assert "stop" not in waked["first_use"], waked["first_use"]
    monkeypatch.delenv("CODEX_THREAD_ID")
    # The review holds for the opening's reading choice and keeps its exact resume handle.
    host = _RoadHost(tmp_path / "workspace-7")
    host.asks_analysts = True
    asked = _first_use(host, bundle_root=tmp_path / "analysts-7")
    assert (asked["status"], asked["next_action"]) == ("PERSON_DECISION", "RELAY_FIRST_USE_ANSWERS")
    checkpoint = asked["checkpoint"]
    assert not {"ask_now", "person_questions", "next_action", "detail"} & checkpoint.keys()
    assert "relay" not in checkpoint["next_requests"] and "relay" not in asked["next_requests"]
    command_words = shlex.split(asked["next_command"])
    resume = command_parser().parse_args(command_words[command_words.index("road") :])
    assert (resume.road_id, int(resume.road_checkpoint)) == (
        asked["road_id"],
        asked["checkpoint_seq"],
    )
    items = asked["first_use"]["ask_now"]
    assert "512" in items[0]["relay"][0][1]
    assert "--question-id" not in items[0]["relay"][0][1]
    assert [item["kind"] for item in items] == _CODES
    assert "workbench link" in asked["first_use"]["before_first_use"][0]
    # An unconfirmed data issue stops the call there, with the coded question in both languages.
    stopped = _first_use(_FirstUseHost(tmp_path / "workspace-4"))
    questions = stopped["first_use"].get("person_questions", [])
    assert [q["code"] for q in questions] == _CODES
    assert questions[0]["words"] == stopped["first_use"]["ask_now"][0]["prompt"]["title"]
    assert questions[0]["words_zh"] and questions[0]["words_zh"] != questions[0]["words"]
    assert stopped["first_use"]["stopped_at"] == "issues"
    assert "confirm:c1:retain" in stopped["next_requests"]
    # Without --dir, each case of the one call and of the opening's Analyst question.
    for case, row in _ROAD_CASES.items():
        _take_the_road(tmp_path / case, case, *row)


_TOO_SHORT = public_failure(  # as the workspace's read keeps the owner's refusal
    ValueError("strategy_activation.book_shorter_than_its_activation:1201:1764"), "refused"
)
_SHORT = {
    "status": "INACTIVE",
    "held": {"failure_code": _TOO_SHORT, "detail": explain(_TOO_SHORT)["detail"]},
}


@pytest.mark.proves("local_application.a_first_use_goes_on_past_a_book_too_short")
@pytest.mark.parametrize(
    ("installed", "kept", "onward"),
    [
        pytest.param(["pkg", "pkg-2"], [], "pkg-2", id="built-now-another-goes-on"),
        pytest.param(["pkg"], [], None, id="built-now-none-other"),
        pytest.param([], [_SHORT, None], "pkg-2", id="met-again-another-goes-on"),
        pytest.param([], [_SHORT, _SHORT], None, id="met-again-none-left"),
    ],
)
def test_a_first_use_whose_book_is_too_short_names_the_package_that_goes_on(
    tmp_path: Path, installed: list[str], kept: list[dict[str, Any] | None], onward: str | None
) -> None:
    """Its own answer says the sessions the book has and needs, and prints the next package's
    first use as the command line reads it, or says that none is left."""
    host = _RoadHost(tmp_path / "workspace")
    host.packages, host.short = installed, _SHORT
    names = ("pkg", "pkg-2")
    host.forwards = [
        {"flow": "RUN_FORWARD", "strategy_package_id": name}
        | ({"activation": held} if held else {"status": "NO_BOOK_YET"})
        for name, held in zip(names, kept, strict=False)
    ]
    answer = _first_use(host, command="first-use")
    language = cli_contract.ANSWER_LANGUAGE.set("zh")
    try:
        chinese = _first_use(host, command="first-use")["detail"]
    finally:
        cli_contract.ANSWER_LANGUAGE.reset(language)
    assert "交易日" in chinese  # the filled sentence reads in the person's language
    for detail in (answer["detail"], chinese):
        assert {"1201", "1764"} <= set(re.findall(r"\d+", detail)), detail
    if onward is None:
        assert "No other installed package" in answer["detail"], answer
        assert "first-use" not in answer.get("next_command", ""), answer
        return
    assert "next_action" not in answer and onward in answer["detail"], answer
    words = shlex.split(answer["next_command"])
    sent = command_parser().parse_args(words[words.index("first-use") :])
    assert sent.strategy_package_id == onward, words


_PAST_ITS_BOOK = {"flow": "RUN_FORWARD", "strategy_package_id": "pkg", "status": "ACTIVE"}
_AT_ITS_BOOK = {**_PAST_ITS_BOOK, "status": "BOOK_NOT_ACTIVATED"}
_NO_BOOK = {"flow": "RUN_FORWARD", "status": "NO_BOOK_YET"}
_JUDGED = ("status", "JUDGEMENT")
_TO_BUILD = ("next_command", "strategy build")
_TO_RUN = ("next_command", "first-use")
_AT_THE_BOOKS = ("next_commands", "--package pkg")
_ROAD_CASES: dict[str, tuple[Any, ...]] = {
    # (installed intents, prepared before the goal or its bound goal, standing reading answer,
    # where the call ends, the opening's question)
    "goes-on-in-its-own-folder": ([], False, None, _JUDGED, _CODES),
    "after-preparation": ([], True, None, _TO_BUILD, []),
    "after-preparation-in-a-bound-goal": ([], "g", None, _TO_BUILD, []),
    "several-intents": (
        [{**_NO_BOOK, "strategy_package_id": p} for p in ("pkg", "pkg-2")],
        False,
        None,
        _TO_RUN,
        _CODES,
    ),
    "past-its-book": (
        [_PAST_ITS_BOOK],
        False,
        None,
        _AT_THE_BOOKS,
        None,
    ),
    "at-its-book": ([_AT_ITS_BOOK], False, None, _JUDGED, None),
    "at-its-book-after-preparation": (  # no first use was opened: nothing here activates it
        [_AT_ITS_BOOK],
        True,
        None,
        _AT_THE_BOOKS,
        [],
    ),
    "past-its-book-after-an-unbooked-one": (  # the intent it takes decides, not the first listed
        [{**_NO_BOOK, "strategy_package_id": "pkg-2"}, _PAST_ITS_BOOK],
        False,
        None,
        _AT_THE_BOOKS,
        None,
    ),
    "legacy-subagents-count-only": (
        [],
        False,
        ("SUBAGENTS", 512),
        _JUDGED,
        _CODES,
    ),
    "answered-for-fewer": ([], False, ("SUBAGENTS", 511), _JUDGED, _CODES),
    "answered-in-session": ([], False, ("IN_SESSION", 512), _JUDGED, _CODES),
}
"""With data prepared under the first use's own goal and one intent forward, the call goes on
through the review in its own folder, from a finished book never activated too; the
after-preparation note, several intents and a book once activated keep their answers. The
opening asks its one question whatever standing choice names who reads."""


def _take_the_road(
    workspace: Path,
    case: str,
    forwards: list[dict[str, Any]],
    prepared: bool | str,
    reads: tuple[str, int] | None,
    ends: tuple[str, str],
    asked: list[str] | None,
) -> None:
    """One `_ROAD_CASES` row, replayed through a first use with no folder named."""
    host = _RoadHost(workspace)
    host.forwards, host.prepared = forwards, bool(prepared)
    if isinstance(prepared, str):  # a session already bound to a goal: only the note stops it
        host.goal = prepared
    if reads is not None:
        set_analyst_reads(host.workspace, mode=reads[0], bundles=reads[1], relayed_by=None)
    answer = _first_use(host)

    assert ends[1] in str(answer.get(ends[0])), (case, answer)
    if ends == _AT_THE_BOOKS:  # the book of the intent it would take
        assert answer["next_commands"]["books"].endswith("--package pkg"), (case, answer)
    sent = {d["operation"] for d in host.sent}
    assert ("STRATEGY_ACTIVATE_RUN" in sent) is (ends == _JUDGED), (case, sent)
    if case == "several-intents":  # sent as printed, it takes the road on the package it names
        assert "{" not in answer["next_command"], answer["next_command"]
        assert request_offers.one_shell(answer["next_command"]) is None
        onward = _first_use(host, offered=answer["next_command"])
        assert onward["status"] == "JUDGEMENT", onward
    if ends == _JUDGED:
        activated = next(d for d in host.sent if d["operation"] == "STRATEGY_ACTIVATE_RUN")
        own = host.workspace / client_module.FIRST_USE_REVIEW
        assert activated["bundle_directory"] == str(own.resolve()), case
        # Its answer names its package and the Tasks its road admitted, for a reader to go on.
        took = {e["step"]: e.get("task_id") for e in answer["first_use"]["steps"]}
        assert answer["first_use"]["strategy_package_id"] == "pkg", case
        assert took["dated_update"] == "u", (case, took)
        assert took.get("book") == (None if forwards else "t-book"), (case, took)
        if not forwards:
            assert answer["first_use"]["strategy_package_ids"] == ["pkg"], case
    codes = [q["code"] for q in answer["first_use"].get("person_questions", [])]
    if asked is not None:  # a first use after preparation opens no goal: nothing is asked
        assert codes == asked, (case, codes)
    said = answer["first_use"]["ask_now"]
    assert [item["kind"] for item in said] == codes, case
    assert all("512" in item["relay"][0][1] for item in said)
    # As the server gives it, its next step and each reply to its question are calls, and no line.
    told = turned(answer, Door())
    ways, replies = (part.get("next_requests") or {} for part in (told, told["first_use"]))
    if answer.get("next_command"):
        assert told["next_command"] is None and "mcp_tool" in ways["next"], (case, told)
    assert not any("relay" in item for item in told["first_use"]["ask_now"]), case
    assert not said or {"relay_yes", "relay_no"} <= replies.keys(), (case, replies)
    if case == "several-intents":  # the end of a preparation goes on by the wait, unasked
        assert ways["next"]["mcp_tool"]["name"] == "wait_task", ways["next"]


@pytest.mark.proves("local_application.delegated_preparation_takes_offered_evidence_steps")
def test_a_delegated_preparation_takes_each_evidence_step_the_host_offers_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """requirement (no agent step): the review's preparation, as the Host's road runs it, takes
    each Evidence step the first use's delegation gives, once, and an undelegated one stays the
    person's."""
    # Under the delegation the Host names, the preparation takes the Evidence install the preview
    # offers, after its packs, then the default consent, each once, and answers the review
    # prepared; an offer met again, or a step refused, is its answer. An install offered with
    # no delegation stays the person's. Every install hands its packs to their installer, which
    # decides what verifies: here, where the setup reads its pack folders present, its store
    # boundary refuses a store inside a workspace before any download. The other cases' packs
    # are a stand-in installer's, which answers installed.
    monkeypatch.chdir(tmp_path)  # where the stand-in installer below is found
    held = tmp_path / "held-workspace"
    held.mkdir()
    (held / "research-workspace.json").write_bytes(b"{}")
    monkeypatch.setenv("ALPHALATTICE_MODEL_STORE", str(held / "models"))
    (tmp_path / "packs_installed.py").write_bytes(b'print(\'{"status": "INSTALLED"}\')\n')
    undelegated = {k: v for k, v in _EVIDENCE_MISSING.items() if k != "delegation"}
    evidence = {"EVIDENCE_PREVIEW", "EVIDENCE_INSTALL", "EVIDENCE_CONSENT_SET"}
    installer = client_module.RETRIEVAL_PACK_SETUP
    answers = {}
    for case, stops, consent, packs in (
        ("offered", [_EVIDENCE_MISSING, _CONSENT_SHORT], {"status": "CONSENT_SET"}, None),
        ("met again", [_EVIDENCE_MISSING, _EVIDENCE_MISSING], {"status": "CONSENT_SET"}, None),
        ("refused", [_CONSENT_SHORT], {"status": "REFUSED", "failure_code": "consent"}, None),
        ("undelegated", [undelegated], {"status": "CONSENT_SET"}, None),
        ("packs refused", [_EVIDENCE_MISSING], {"status": "CONSENT_SET"}, installer),
    ):
        monkeypatch.setattr(client_module, "RETRIEVAL_PACK_SETUP", packs or "packs_installed")
        host = _RoadHost(tmp_path / case)
        host.evidence_stops, host.consent = list(stops), consent
        args = _review_args(tmp_path / f"{case}-analysts", update="u")
        chain = client_module._chain(host, args, "evidence_review")  # type: ignore[arg-type]
        found = client_module.review_subject(chain, args, "pkg")
        assert isinstance(found, client_module.ReviewSubject)
        ready = client_module.delegated_preparation(chain, args, found)
        answer = ready if isinstance(ready, dict) else {"status": "PREPARED"}
        sent = [d["operation"] for d in host.sent if d["operation"] in evidence]
        answers[case] = (answer["status"], answer.get("failure_code"), sent)

    preview, install, consent = "EVIDENCE_PREVIEW", "EVIDENCE_INSTALL", "EVIDENCE_CONSENT_SET"
    ready = [preview, preview]  # the ready preview, then its admitted preparation's units
    assert answers == {
        "offered": ("PREPARED", None, [preview, install, preview, consent, *ready]),
        "met again": ("EVIDENCE_PREREQUISITES_MISSING", None, [preview, install, preview]),
        "refused": ("REFUSED", "consent", [preview, consent]),
        "undelegated": ("EVIDENCE_PREREQUISITES_MISSING", None, [preview]),
        "packs refused": ("REFUSED", "model_store.store_inside_workspace", [preview]),
    }
    assert not (held / "models").exists()  # refused before the store is written


@pytest.mark.parametrize(
    "view",
    [
        "owner",
        "stdout",
        "saved",
        "long-continuation",
        "oversize-saved",
        "oversize-stdout",
        "oversize-claude-stdout",
        "oversize-claude-summary",
        pytest.param(
            "powershell",
            marks=pytest.mark.skipif(sys.platform != "win32", reason="Needs Windows PowerShell"),
        ),
    ],
)
def test_a_first_use_answer_lays_out_the_whole_first_use_and_what_it_did_not_record(
    tmp_path: Path, setup_done: dict[str, str], monkeypatch: pytest.MonkeyPatch, capsys, view: str
) -> None:
    """The answer offers the next command, including after an admitted Task outlives its wait."""
    if view != "owner":
        _assert_first_use_continues_on_the_same_task(tmp_path, monkeypatch, capsys, view)
        return
    monkeypatch.chdir(tmp_path)  # a project with no declaration for this session's host
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.setenv("CODEX_THREAD_ID", "thread-1")
    answer = _first_use(_FirstUseHost(tmp_path / "workspace", prepared=True))

    # Monday's positions are decided at Friday's close.
    date_ = answer["first_use"]["date"]
    assert (date_["named_is_session"], date_["entry_session"]) == (True, "2026-10-12")
    assert date_["formation_session"] == "2026-10-09"
    road = answer["first_use"]["road"]
    assert [step["step"] for step in road] == [
        *("prepare", "strategy", "book", "activate", "review", "cro", "publish"),
        *("committee", "report"),
    ]
    assert "next_action" not in answer and answer["next_command"] == road[1]["command"]
    launch = answer.get("next_command_launch", "")
    assert "--max-wait" in launch and "--notify codex-queue" in launch
    # regression (a fresh-folder first use): read again later, the road names the step the
    # workspace reached, an installed package's book run or the book it already holds.
    host = _FirstUseHost(tmp_path / "workspace", prepared=True)
    for forward, words in (
        ({"status": "NO_BOOK_YET"}, "strategy-book run"),
        ({"activation": {"status": "INACTIVE"}}, "controls"),
    ):
        host.forward = {"strategy_package_id": "PKG", **forward}
        later = _first_use(host)
        onward = later.get("next_command") or later["next_commands"]["books"]
        assert words in onward and "PKG" in onward, later
    watch, asked = answer["first_use"]["before_first_use"]
    assert "workbench link" in watch and "http://" not in watch
    assert "default budget" in asked and "retrieval model" in asked
    assert "SEC_USER_AGENT" not in asked
    assert "not recorded" in answer["first_use"]["sentence"]
    setup = answer["first_use"]["setup"]
    assert setup["session_binding"]["status"] == "BIND_ON_FIRST_RESEARCH_REQUEST"
    assert "commands" not in setup

    # A Host can bind the Session even when this workspace already has a first use.
    host.binding = native_bridge.binding_notice(
        "BOUND_IN_WORKSPACE", "native_bridge.project_declaration_missing"
    )
    bound = _first_use(host)["first_use"]
    assert "not recorded" in bound["sentence"]
    assert bound["setup"]["session_binding"] == host.binding
    assert bound["setup"]["status"] == "BOUND_IN_WORKSPACE"


@pytest.mark.parametrize(
    "launcher_case",
    [
        pytest.param(None, id="missing-checkout-setup"),
        pytest.param(("codex", "release", None), id="codex-verified"),
        pytest.param(("claude-code", "release", None), id="claude-verified"),
        pytest.param(("codex", "release", "LAUNCHER_MISSING"), id="release-missing"),
        pytest.param(("claude-code", "release", "LAUNCHER_MISMATCH"), id="release-mismatched"),
        pytest.param(("codex", "release", "LAUNCHER_UNREADABLE"), id="release-unreadable"),
        pytest.param(
            ("codex", "release", "RETRIEVAL_RUNTIME_MISSING"), id="release-retrieval-missing"
        ),
        pytest.param(("codex", "checkout", None), id="checkout-present"),
        pytest.param(("codex", "checkout", "PATH"), id="checkout-absent"),
    ],
)
def test_a_first_use_opens_nothing_while_its_agent_setup_is_missing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    launcher_case: tuple[str, str, str | None] | None,
    native_host_services: None,
) -> None:
    """The installed command and runtime gate first use; native role availability gates work."""
    if launcher_case is not None:
        _exercise_first_use_launcher(tmp_path, monkeypatch, *launcher_case)
        return
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.setenv("CODEX_THREAD_ID", "off-path-first-use")
    codex = Path(os.environ["CODEX_HOME"])  # this test's own Codex, which trusts no project yet
    (tmp_path / ".git").mkdir()  # an untrusted project still opens first use
    monkeypatch.setattr(retrieval_environment, "available", lambda: False)
    host, bare, held = _FirstUseHost(tmp_path / "w"), tmp_path / "a", tmp_path / "b"
    bare.mkdir()
    venv = tmp_path / "venv"  # under `uv run`, whose own command no specialist's shell has
    (venv / "Scripts").mkdir(parents=True)
    for name in ("alphalattice", "alphalattice.cmd"):
        (venv / "Scripts" / name).write_text("", encoding="utf-8")
        (venv / "Scripts" / name).chmod(0o755)
    monkeypatch.setenv("PATH", os.pathsep.join([str(venv / "Scripts"), str(bare)]))
    monkeypatch.setenv("VIRTUAL_ENV", str(venv))
    monkeypatch.setenv("UV_RUN_RECURSION_DEPTH", "1")
    refused, code = _first_use(host, setup_ready=False), "local_client.first_use_setup_missing"
    words = client_refusal(code)
    assert (refused["failure_code"], refused["next_action"]) == (code, words.next_action)
    named = native_bridge.setup_missing_words()  # the installation's own kind, never "checkout"
    assert refused["detail"] == named and host.goals.first_use() is None
    assert set(refused["missing"]) == {"installed_leg", "retrieval_runtime"}
    tool, runtime = refused["missing"]["installed_leg"], refused["missing"]["retrieval_runtime"]
    assert (tool["who_decides"], runtime["who_decides"]) == ("AGENT", "AGENT")
    assert tool["commands"][0].endswith("install-tool") and "--bin" in tool["words"]
    assert native_bridge.TOOL_INSTALL[-1].startswith("uv tool install")
    assert "--offline" not in runtime["commands"][0]
    assert runtime["network_commands"] and host.sent == []
    held.mkdir()  # uv holds the command where this PATH does not reach
    monkeypatch.setenv("UV_TOOL_BIN_DIR", str(held))
    for name, text in (  # a uv that records any start: finding its folder starts none
        ("uv", f'#!/bin/sh\necho p >>"{held}/queries"\nexit 1\n'),
        ("uv.cmd", f'@>>"{held}/queries" echo p\n@exit /b 1\n'),
    ):
        (bare / name).write_text(text, encoding="utf-8")
        (bare / name).chmod(0o755)
    assert native_bridge.tool_setup()["present"] is False
    for name in ("alphalattice", "alphalattice.cmd"):
        (held / name).write_text("", encoding="utf-8")
        (held / name).chmod(0o755)
    monkeypatch.setattr(retrieval_environment, "available", lambda: True)
    host.binding = native_bridge.binding_notice(
        "BOUND_IN_WORKSPACE", "native_bridge.project_declaration_missing"
    )
    continued = _first_use(host, setup_ready=False)
    assert continued["first_use"]["setup"]["session_binding"] == host.binding
    assert "installed_leg" not in continued.get("missing", {})
    assert host.goals.first_use() is not None
    road = {step["step"]: step for step in continued["first_use"]["road"]}
    assert "role_checkpoint" not in road["prepare"]
    for checkpoint, roles in (
        ("review", ("alphalattice_evidence_analyst",)),
        ("cro", ("alphalattice_cro",)),
        ("committee", ("alphalattice_alpha", "alphalattice_risk", "alphalattice_committee_cro")),
    ):
        gate = road[checkpoint]["role_checkpoint"]
        assert (tuple(gate["required_roles"]), gate["on_unavailable"]) == (
            roles,
            "STOP_BEFORE_ROLE",
        )
    assert not (codex / "config.toml").exists()
    assert not (tmp_path / ".codex").exists()
    program, *rooted = command_prefix(tool=True)
    assert program == shutil.which("alphalattice", path=str(held))
    assert rooted == []
    posix = command({"operation": "STORAGE_CAP_SHOW"}, quoting="posix")
    assert posix and shlex.split(posix)[0] == Path(command_prefix()[0]).as_posix()
    assert not (held / "queries").exists()


def _exercise_first_use_launcher(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, host_name: str, state: str, reason: str | None
) -> None:
    """The release uses its wheel RECORD, and ordinary setup still reads the shell's launcher."""
    scripts = tmp_path / "archive-v0" / "environment" / ("Scripts" if os.name == "nt" else "bin")
    scripts.mkdir(parents=True)
    # No .exe on any OS: Windows can hold a new one back from the reads this case drives.
    system = ModuleType("os")
    vars(system).update(vars(os), name="posix")
    monkeypatch.setattr(project_layout, "os", system)
    launcher, interpreter = scripts / "alphalattice", scripts / "python"
    interpreter.touch()
    shell_name = "alphalattice.cmd" if os.name == "nt" else "alphalattice"
    expected = b"registered launcher\n"
    if reason != "LAUNCHER_MISSING":
        launcher.write_bytes(b"!" + expected[1:] if reason == "LAUNCHER_MISMATCH" else expected)
        launcher.chmod(0o755)
    if os.name == "nt":  # what a Windows shell finds on its PATH
        (scripts / shell_name).touch()
    info = scripts.parent / "alphalattice-1.dist-info"
    info.mkdir()
    digest = "lXKRawDyVj8Lp4aM2oiNti85R0953MZGPfLLCQfWuGM"  # RECORD SHA-256 of expected
    (info / "RECORD").write_text(
        f"{scripts.name}/{launcher.name},sha256={digest},{len(expected)}\n", encoding="utf-8"
    )
    project = tmp_path / "project"
    (project / ".codex").mkdir(parents=True)
    boot = ["run", "--no-project", "--no-config", "--isolated", "--managed-python"]
    if state == "release":
        boot += [
            "--python",
            "3.14",
            "python",
            "-I",
            "-c",
            "release boot",
            "alphalattice==1",
            "https://github.com/xinglin-li/alphalattice/releases/download/v1/alphalattice-runtime-requirements.txt",
            "pin",
            "https://github.com/xinglin-li/alphalattice/releases/download/v1/alphalattice-runtime-overrides.txt",
            "pin",
        ]
    (project / ".codex/config.toml").write_text(
        f'[mcp_servers.alphalattice]\ncommand = "uv"\nargs = {json.dumps(boot)}\n',
        encoding="utf-8",
    )
    path = tmp_path / "shell"
    path.mkdir()
    if reason and state == "release":
        # A discovered tool can never stand in for this release's recorded file.
        stale = path / shell_name
        stale.touch()
        stale.chmod(0o755)
    monkeypatch.setenv("PATH", str(scripts if state == "checkout" and reason is None else path))
    monkeypatch.delenv("UV_RUN_RECURSION_DEPTH", raising=False)
    monkeypatch.delenv("CODEX_THREAD_ID", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    session_key = "CODEX_THREAD_ID" if host_name == "codex" else "CLAUDE_CODE_SESSION_ID"
    monkeypatch.setenv(session_key, "00000000-0000-0000-0000-000000000001")
    monkeypatch.setattr(
        project_layout, "sys", SimpleNamespace(executable=str(interpreter), prefix=sys.prefix)
    )
    monkeypatch.setattr(
        project_layout, "installation", lambda: "uvx" if state == "release" else "checkout"
    )
    monkeypatch.setattr(project_layout, "launch_from_parents", lambda: None)
    monkeypatch.setattr(project_layout, "get_path", lambda _: str(info.parent))
    monkeypatch.setattr(
        retrieval_environment, "available", lambda: reason != "RETRIEVAL_RUNTIME_MISSING"
    )
    if reason == "LAUNCHER_UNREADABLE":

        def unreadable(*args):
            raise PermissionError("test launcher")

        monkeypatch.setattr(project_layout, "verified_install_file", unreadable)

    host = _FirstUseHost(project / "workspace")
    answer = _first_use(host, setup_ready=False)
    assert (host.goals.first_use() is not None) is (reason is None), answer
    if reason is None:
        setup = answer["first_use"]["setup"]
        if state == "release":
            assert setup["installed_leg"]["command_prefix"] == [str(launcher)]
            if host_name == "codex":
                from alphalattice.capabilities.domain_contracts.bounded_memo import stage_digests
                from alphalattice.interface.local_application import web
                from alphalattice.kernel.identity import file_facts

                stamp = file_facts.file_stamp
                observed = []

                def count(target):
                    observed.append(target)
                    return stamp(target)

                monkeypatch.setattr(file_facts, "file_stamp", count)
                application = web.LocalWebApplication()

                def format_answer(_query, _payload):
                    action = ("bundle", "submit")
                    assert command_prefix() == (str(launcher),)
                    assert command_prefix(action=action) == (str(launcher), *action)
                    assert observed == [launcher]
                    lstat = Path.lstat
                    visible = launcher.lstat()
                    launcher.write_bytes(b"!" + expected[1:])
                    os.utime(launcher, ns=(visible.st_atime_ns, visible.st_mtime_ns))
                    # Windows path metadata can still show the same creation time.
                    with monkeypatch.context() as storage:
                        storage.setattr(
                            Path, "lstat", lambda path: visible if path == launcher else lstat(path)
                        )
                        with pytest.raises(project_layout.BundleLauncherUnavailable) as refused:
                            project_layout.bundle_tool_command()
                    assert refused.value.reason == "LAUNCHER_MISMATCH"
                    assert observed == [launcher, launcher]
                    return {"status": "READY"}

                route = web.Route("GET", "/launcher-proof", format_answer, traced=False)
                admitted = web.AdmittedRequest(
                    route, None, {}, 0, False, provenance=web.RequestProvenance(vendor=host_name)
                )
                with stage_digests():
                    assert application.dispatch(admitted, b"").status == 200
        else:
            assert "installed_leg" not in setup
        return
    assert answer["failure_code"] == "local_client.first_use_setup_missing"
    assert host.sent == []
    if reason == "RETRIEVAL_RUNTIME_MISSING":
        assert answer["next_action"] == "REPORT_RELEASE_SETUP_PROBLEM"
        assert set(answer["missing"]) == {"retrieval_runtime"}
        assert answer["missing"]["retrieval_runtime"]["commands"] == []
        return
    missing = answer["missing"]["installed_leg"]
    if state == "checkout":
        assert missing["commands"][0].endswith("install-tool")
    else:
        assert (missing["launcher"], missing["reason"]) == (str(launcher), reason)
        assert not missing["commands"]
        assert answer["next_action"] == "REPORT_RELEASE_SETUP_PROBLEM"


@pytest.mark.parametrize(
    ("named", "read"),
    [
        ("2026-09-07", "first_use.date_not_session"),
        ("2025-01-01", "first_use.date_not_session"),  # a far-past first use (FAR-PAST)
        ("2010-01-04", "first_use.date_before_history"),  # its history precedes the calendars
        ("2026-10-09", (True, "2026-10-09", "2026-10-08")),
        ("2026-13-01", "local_client.first_use_date_invalid"),
        ("0001-01-01", "local_client.first_use_date_outside_calendar"),
        ("2099-01-02", "local_client.first_use_date_outside_calendar"),
    ],
    ids=[
        "exchange-holiday",
        "far-past-holiday",
        "before-history",
        "exchange-session",
        "invalid-date",
        "before-calendar",
        "after-calendar",
    ],
)
def test_a_first_use_reads_the_named_date_by_the_exchange_calendars(
    tmp_path: Path, setup_done: dict[str, str], named: str, read: object, capsys
) -> None:
    """Preparation refuses non-session dates before opening a Goal and names its nearest entry."""
    from alphalattice.capabilities.data.calendar import exchange_calendar

    host = _FirstUseHost(tmp_path / "workspace", prepared=True)
    held = exchange_calendar("XNYS")
    answer = _first_use(host, named)

    assert exchange_calendar("XNYS") is held  # reading a date builds no second calendar
    if isinstance(read, str):
        assert answer["failure_code"] == read and answer["detail"], answer
        assert all(d["operation"] == "GOAL_OPEN" for d in host.sent)
        assert host.goals.first_use() is None
        if read.startswith("local_client.first_use_date_"):
            assert not host.sent and not capsys.readouterr().err
        nearest = {"2026-09-07": "2026-09-08", "2025-01-01": "2025-01-02"}.get(named)
        if read == "first_use.date_not_session":
            assert answer["target_date"] == named and answer["nearest_date"] == nearest
            assert nearest in answer["next_command"]
            assert "Positions for Monday." in answer["next_command"]
        if read == "first_use.date_before_history":  # the calendars' floor plus ten years
            assert answer["nearest_date"] > "2016" and answer["nearest_date"] in answer["detail"]
        return
    date_ = answer["first_use"]["date"]
    assert (date_["named_is_session"], date_["entry_session"], date_["formation_session"]) == read


WINDOW = {"start": "2022-07-01", "end": "2026-09-03", "formation_history": {"start": "2021-06-30"}}
"""The window a calibrated study names, with the history a Risk study needs before it."""
LAST = {"start": "2026-08-07", "end": "2026-09-04"}
"""A Risk template's default: the last formations only."""
RAN = {"start": "2021-06-30", "end": "2026-09-04"}
"""The sessions a Risk study ran over: the named window from its formation history."""


def _lifecycle_study(component: str) -> dict[str, object]:
    """A published lifecycle study's own readback fields, from the Host's readback function: a
    light rule, as a study prepared by default binds it."""
    from alphalattice.investment.alpha_research.experiments.lifecycle_authoring import (
        AlphaLifecycleResearchReceipt,
    )
    from alphalattice.investment.alpha_research.scores.heterogeneous_product import (
        INSTALLED_HETEROGENEOUS_ALPHA_STRATEGY,
    )
    from alphalattice.investment.alpha_research.scores.product_lifecycle import (
        AlphaModelLifecycleRecipe,
    )

    geometry = INSTALLED_HETEROGENEOUS_ALPHA_STRATEGY.component("G6_R0_FAST_REBOUND")
    hashes = dict.fromkeys(("content_hash", "program_hash", "authority_hash"), "blake3:0")
    receipt = AlphaLifecycleResearchReceipt.model_construct(
        **hashes,
        method_binding_hash="blake3:0",
        component_recipe_hash=geometry.recipe_hash,
        implementation_hash="blake3:0",
        lifecycle=AlphaModelLifecycleRecipe.named(geometry, "LIGHT"),
        model_sets=(),
        projections=(),
        projection_files=(),
        formation_sessions=(),
    )
    source = ResearchWorkspaceModelTrainingInput.model_construct(
        component_id=component,
        input_binding_hash="blake3:0",
        source_identity_hash="blake3:0",
        authority_relative_path=f"artifacts/{component}",
        authority_hash="blake3:0",
    )
    return lifecycle_study_answer(source, receipt)


class _BuildHost:
    """A Host serving build controls, with a separate Risk return and covariance boundary."""

    timeout = client_module.DEFAULT_HTTP_WAIT_SECONDS

    def __init__(
        self,
        workspace: Path,
        *,
        risk_template: bool = True,
        covers: bool = True,
        missing: tuple[str, ...] = ("G2", "G6"),
        done: frozenset[str] = frozenset(),
        failing: frozenset[str] = frozenset(),
        refused: frozenset[str] = frozenset(),
        return_timing: str | None = None,
        unreachable: bool = False,
    ):
        self.workspace, self.goal, self.risk_template = workspace, None, risk_template
        self.unreachable = unreachable  # the Host cannot queue a wake to the Codex thread
        self.covers, self.missing, self.failing = covers, missing, failing
        self.refused = refused  # a study whose run is refused before any Task
        self.done: set[str] = set(done)
        self.unfinished: set[str] = set()
        self.admitted: list[tuple[str, frozenset[str]]] = []
        self.wake_read = ""
        self.wake_awaited: str | None = None
        self.return_timing = return_timing
        self.return_ready = return_timing == "beside"
        self.return_waited = False

    def controls(self) -> dict[str, Any]:
        held = self.done - self.failing  # a failed study holds nothing
        trained = {"t-train-G2", "t-train-G6"} <= held
        alphas = {"t-alpha-G2", "t-alpha-G6"} <= held
        covered = self.covers and (
            "t-risk" in held or ("t-risk" in self.unfinished and self.return_ready)
        )
        step = "EXPERIMENT_CONTROLS" if trained else "MODEL_TRAINING_INPUT_PLAN"
        routes = {} if alphas else {f"component:{c}": c for c in ("G2", "G6")}
        routes = {name: c for name, c in routes.items() if f"t-alpha-{c}" not in held}
        plan = {"alpha_task_ids": ["t-alpha-G2", "t-alpha-G6"], "risk_task_id": "t-risk"}
        return {  # the calibrated G6's study names the Risk window
            "alpha_tasks": [  # each completed study, as the Host's experiment rows carry it
                {"task_id": f"t-alpha-{c}", "component_recipe_id": c, "model_lifecycle": "LIGHT"}
                for c in ("G2", "G6")
                if f"t-alpha-{c}" in held
            ],
            "risk_tasks": [  # an earlier, unrelated Risk study among them once it completed
                {"task_id": task, "sessions": RAN}
                for task in ("t-old-risk", "t-risk")
                if task in held
            ],
            "missing_components": [c for c in self.missing if f"t-alpha-{c}" not in held],
            "risk_windows": [WINDOW] if "t-alpha-G6" in held else [],
            "next_requests": {
                **{name: {"operation": step, "component_id": c} for name, c in routes.items()},
                **({} if covered else {"risk": {"operation": "EXPERIMENT_CONTROLS"}}),
                "plan": {
                    "operation": "RESEARCH_STRATEGY_PLAN",
                    "experiment_document": plan if covered else None,
                },
            },
        }

    def admit(self, task: str, *, exclusive: bool) -> dict[str, Any]:
        if task in self.refused:
            return {"status": "REFUSED", "failure_code": "research_experiments.replan_required"}
        if task in self.failing and task in self.done:  # a failed study, reused
            return {"status": "BLOCKED", "lifecycle": "BLOCKED", "task_id": task}
        if task in self.done:
            return {"status": "REUSED_EXACT", "task_id": None, "publication_task_id": task}
        if exclusive and self.unfinished:
            return {"status": "REFUSED", "failure_code": "finish_or_recover_existing_task"}
        self.admitted.append((task, frozenset(self.unfinished)))
        self.unfinished.add(task)
        return {"status": "ADMITTED", "task_id": task}

    def request(self, document: dict[str, Any], timeout: float | None = None) -> dict[str, Any]:
        operation = document["operation"]
        offered = {
            "MODEL_TRAINING_INPUT_PLAN": ("prepare", "MODEL_TRAINING_INPUT_PREPARE"),
            "EXPERIMENT_PLAN": ("run", "EXPERIMENT_RUN"),
            "RESEARCH_STRATEGY_PLAN": ("prepare", "RESEARCH_STRATEGY_PREPARE"),
        }
        match operation:
            case "RESEARCH_STRATEGY_CONTROLS":
                return self.controls()
            case _ if operation in offered:
                name, next_operation = offered[operation]
                of = document.get("component_id") or document.get("experiment_document")
                request = {"operation": next_operation, "experiment_plan_hash": "p", "of": of}
                return {"status": "PLANNED", "next_requests": {name: request}}
            case "MODEL_TRAINING_INPUT_PREPARE":
                return self.admit(f"t-train-{document['of']}", exclusive=True)
            case "EXPERIMENT_CONTROLS" if "component_id" not in document and not self.risk_template:
                return {"status": "REFUSED", "failure_code": "risk_research.insufficient_history"}
            case "EXPERIMENT_CONTROLS":
                component = document.get("component_id")
                return {
                    "status": "READY",
                    "input_id": "in-1",
                    "template": {"experiment": {"kind": component or "risk", "sessions": LAST}},
                    "model_lifecycle": "LIGHT" if component else None,
                }
            case "EXPERIMENT_RUN":
                kind = document["of"]["experiment"]["kind"]
                task = "t-risk" if kind == "risk" else f"t-alpha-{kind}"
                return self.admit(task, exclusive=False)
            case "STATUS" if (
                self.return_timing == "between"
                and document["task_id"] == "t-risk"
                and "t-risk" in self.unfinished
                and not (
                    self.return_ready
                    and document.get("wait_seconds")
                    and document.get("awaited_request") != "strategy_controls"
                )
            ):
                # The returns are sealed after this read answers, before the next one arrives. A
                # wait that begins on them answers at once only when it names the request it
                # awaits; else the Host waits for the next move, the Risk Task's end (below).
                offered, self.return_ready = self.return_ready, True
                return {
                    "status": "RUNNING",
                    "lifecycle": "RUNNING",
                    "task_kind": "research_experiment",
                    "task_id": "t-risk",
                    "next_requests": (
                        {"strategy_controls": {"operation": "RESEARCH_STRATEGY_CONTROLS"}}
                        if offered
                        else {}
                    ),
                }
            case "STATUS" if (
                self.return_timing in ("beside", "last")
                and document["task_id"] == "t-risk"
                and "t-risk" in self.unfinished
                and not (self.return_waited and document.get("wait_seconds"))
            ):
                if document.get("wait_seconds"):
                    self.return_ready = True
                    self.return_waited = True
                return {
                    "status": "RUNNING",
                    "lifecycle": "RUNNING",
                    "task_kind": "research_experiment",
                    "task_id": "t-risk",
                    "next_requests": (
                        {"strategy_controls": {"operation": "RESEARCH_STRATEGY_CONTROLS"}}
                        if self.return_ready
                        else {}
                    ),
                }
            case "STATUS":
                self.unfinished.discard(document["task_id"])
                self.done.add(document["task_id"])
                ended = "BLOCKED" if document["task_id"] in self.failing else "SUCCEEDED"
                kind = "research_experiment" if "-train-" not in document["task_id"] else "model"
                return {"status": ended, "lifecycle": ended, "task_kind": kind, **document}
            case "EXPERIMENT_READBACK" if document["task_id"] in self.done - self.failing:
                task = document["task_id"]
                component = task.removeprefix("t-alpha-") if task.startswith("t-alpha-") else None
                experiment = {"kind": component or "risk", "sessions": LAST if component else RAN}
                alpha = {"alpha": {"component_recipe_id": component}} if component else {}
                return {
                    "status": "EXPERIMENT_PUBLISHED",
                    "document": {"experiment": experiment, **alpha},
                    **(_lifecycle_study(component) if component else {}),
                }
            case "EXPERIMENT_READBACK":
                return {"status": "REFUSED", "failure_code": "research_experiment.not_published"}
            case "WAKE_REGISTER" if self.unreachable:
                return {
                    "status": "REFUSED",
                    "failure_code": "local_client.codex_unreachable",
                    "next_action": "WAIT_IN_THE_TURN",
                }
            case "WAKE_REGISTER":
                self.wake_read = document["wake_read"]
                self.wake_awaited = document.get("awaited_request")
                return {"status": "WAKE_REGISTERED", "task_id": document["task_id"]}
            case "RESEARCH_STRATEGY_PREPARE":
                read = {"operation": "RESEARCH_STRATEGY_READBACK", "task_id": "t-strategy"}
                if "t-strategy" in self.unfinished:  # met running: its own readback, no next step
                    return {"status": "RUNNING", "task_id": "t-strategy", "next_requests": {}}
                assert not self.return_timing or self.return_ready
                return {
                    **self.admit("t-strategy", exclusive=not self.return_timing),
                    "next_requests": {"readback": read},
                }
            case "RESEARCH_STRATEGY_READBACK":
                install = {"operation": "RESEARCH_STRATEGY_INSTALL", "task_id": "t-strategy"}
                return {"status": "SUCCEEDED", "next_requests": {"install_non_default": install}}
            case "RESEARCH_STRATEGY_INSTALL":
                packages = ["G6", "BAL"]  # the shipped order: the first use's book is not first
                return {
                    "status": "INSTALLED_NON_DEFAULT_RESEARCH",
                    "strategy_package_ids": packages,
                    "first_use_strategy_package_id": "BAL",
                    "book_weight_rules": {"BAL": "ew", "G6": "mu.iv0"},
                    "detail": "An installed strategy uses its frozen book's sizing.",
                    "next_requests": {
                        f"books:{p}": {"operation": "CONTROLS", "strategy_package_id": p}
                        for p in packages
                    },
                }
        raise AssertionError(document)


def _build(host: _BuildHost, studies: list[str] | None = None) -> dict[str, Any]:
    args = SimpleNamespace(max_wait=None, notify=None, output=None, study_task_ids=studies)
    return client_module._build_steps(host, args)  # type: ignore[arg-type]


_ROAD_DELIVERY_CASES = (
    ("read", "WORKSPACE_SHOW", 123, 300, "OK", [120, 120], 0),
    ("notify", "ACTIVITY_LIST", 123, 300, "OK", [120, 120], 0),
    ("plan", "EXPERIMENT_PLAN", 123, 300, "PLANNED", [120, 120], 0),
    ("prep", "WORKSPACE_PREPARE_PLAN", 123, 300, "OK", [120, 120], 0),
    ("book", "PLAN", 123, 300, "OK", [120, 120], 0),
    ("run", "EXPERIMENT_RUN", 123, 300, "OK", [120], 4),
    ("bound", "EXPERIMENT_PLAN", 150, 130, "OK", [120, 8], 3),
    ("first-use-cap", "WORKSPACE_SHOW", 150, 130, "OK", [120, 8], 3),
    ("pause", "EXPERIMENT_PLAN", 150, 121, "OK", [120], 3),
    ("refused", "EXPERIMENT_PLAN", 123, 300, "REFUSED", [120, 120], 2),
    ("gone", "EXPERIMENT_PLAN", 123, 300, "spawn.host_aborted", [120, 120], 4),
    ("backoff", "WORKSPACE_SHOW", 128, 600, "OK", [1] * 8, 0),
)


def _check_road_delivery(case, tmp_path, monkeypatch, capsys):
    operation, ready, cap, reply, waits, exit_code = case
    now, sent, pauses = 0.0, [], []
    document = {"operation": operation}
    if operation == "EXPERIMENT_PLAN":
        document["experiment_document"] = {"kind": "fixture"}

    def pause(delay):
        nonlocal now
        now += delay
        pauses.append(delay)

    def ask(request, *, timeout):
        nonlocal now
        assert now < cap and request == document
        timeout = min(timeout, host.timeout)
        sent.append(timeout)
        if now + timeout < ready:
            now += timeout
            raise client_module.LocalResearchClientError(
                cli_contract.DELIVERY_LOST
            ) from TimeoutError()
        if reply == "spawn.host_aborted":
            raise client_module.LocalResearchClientError(reply)
        return {
            "status": reply,
            "detail": "the Host answered",
            "observer": {"codex_queue": {"present": True}},
        }

    host = SimpleNamespace(
        workspace=tmp_path,
        timeout=waits[0],
        goal=None,
        request=ask,
        workspace_purpose="RESEARCH",
    )
    clock = SimpleNamespace(monotonic=lambda: now, perf_counter=lambda: now)
    monkeypatch.setattr(client_module, "time", clock)
    monkeypatch.setattr(client_module, "pause", pause)
    monkeypatch.setattr(client_module, "attached", lambda *_, **__: host)

    def step(h, args):
        chain = client_module._chain(h, args, args.command.replace("-", "_"))
        if operation == "ACTIVITY_LIST":
            assert chain.wake and chain.wake[0] == "test-thread"
            return {"status": "OK"}
        return chain.send("step", document)

    if operation == "ACTIVITY_LIST":
        monkeypatch.setattr(native_bridge, "codex_command", lambda *, host: (None, None))
        monkeypatch.setenv("CODEX_THREAD_ID", "test-thread")
    verb = "first-use" if operation == "WORKSPACE_SHOW" and exit_code == 3 else "strategy-build"
    monkeypatch.setitem(client_module.AGENT_STEPS, verb, step)
    args = SimpleNamespace(command=verb, workspace=tmp_path, request_timeout=host.timeout)
    args.objective, args.target_date = "Prepare the workspace", "2026-10-02"
    args.format, args.view, args.max_wait = "json", "full", cap
    args.notify = "codex-queue" if operation == "ACTIVITY_LIST" else None
    assert client_module.run(args) == exit_code
    stdout, stderr = capsys.readouterr()
    answer = json.loads(stdout)
    assert sent == waits
    assert [json.loads(line)["operation"] for line in stderr.splitlines()] == [operation] * len(
        waits
    )
    if exit_code == 3:
        assert now == cap and answer["outcome"] == "PENDING"
        assert answer["wait_status"] == "MAX_WAIT_REACHED" and "operation_outcome" not in answer
        assert answer["next_requests"] == {"retry": document} and answer["next_commands"]["retry"]
        assert f"--max-wait {cap}" in answer["next_command"]
        if verb == "first-use":
            assert "first-use prepare" in answer["next_command"]
            assert "Prepare the workspace" in answer["next_command"]
            assert "2026-10-02" in answer["next_command"]
        else:
            assert "strategy build" in answer["next_command"]
    if reply == "spawn.host_aborted":
        assert answer["transport_state"] == "CONFIRMED_HOST_LOSS"
    elif exit_code == 4:
        assert answer["operation_outcome"] == "UNKNOWN"
    if reply == "REFUSED":
        assert answer["detail"] == "the Host answered"
    if host.timeout == 1:
        assert pauses == [2, 4, 8, 16, 30, 30, 30]


_UPDATE_RUN = ["research-update", "run", "--plan", "p"]


@pytest.mark.proves("local_application.a_late_answer_is_never_no_host")
@pytest.mark.parametrize(
    ("line", "host", "code", "outcome", "way", "onward"),
    [
        (["study", "run", "--plan", "p"], "SERVING", 5, "NO_ANSWER", "read", "task list"),
        (["workspace", "show"], "SERVING", 5, "NO_ANSWER", "read", "workspace show"),
        (["strategy", "build"], "SERVING", 5, "NO_ANSWER", "read", "strategy build"),
        (_UPDATE_RUN, "SERVING", 5, "NO_ANSWER", "retry", "research-update run --plan p"),
        (["study", "run", "--plan", "p"], "ABSENT", 4, "NO_HOST", "read", "task list"),
        (_UPDATE_RUN, "ABSENT", 4, "NO_HOST", "retry", "research-update run --plan p"),
    ],
    ids=["work", "read", "flow", "update", "host-silent", "update-host-silent"],
)
def test_an_answer_past_the_clients_wait_names_its_way_on_while_the_host_is_up(
    tmp_path: Path, monkeypatch, capsys, line, host, code, outcome, way, onward
) -> None:
    """A Host that still answers is never called absent: the answer prints the read that finds
    the work, or the same request where it changes nothing."""

    def late(*_: Any, **__: Any) -> dict[str, Any]:
        raise client_module.LocalResearchClientError(cli_contract.DELIVERY_LOST) from TimeoutError()

    served = SimpleNamespace(
        workspace=tmp_path, timeout=1.0, goal=None, request=late, workspace_purpose="RESEARCH"
    )
    served.exchange = late
    monkeypatch.setenv("ALPHALATTICE_SHELL", "posix")
    monkeypatch.setattr(client_module, "attached", lambda *_, **__: served)
    monkeypatch.setitem(client_module.AGENT_STEPS, "strategy-build", late)
    monkeypatch.setattr(
        host_lookup, "connect_current_host", lambda *_, **__: HostContact(cast(Any, host))
    )
    assert main(["--workspace", str(tmp_path), *line], serve=lambda _: 99) == code
    answer = json.loads(capsys.readouterr().out)
    assert (answer["outcome"], list(answer["next_requests"])) == (outcome, [way]), answer
    assert ("serve --no-browser" in answer["detail"]) is (host == "ABSENT"), answer
    assert answer["next_command"].endswith(onward), answer


@pytest.mark.proves("local_application.a_late_answer_is_never_no_host")
def test_a_line_the_host_ran_whole_goes_again_when_its_answer_is_late(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """The short road to the Host reads a late answer as the whole client does."""
    from alphalattice.interface.local_application import cli

    monkeypatch.setenv("ALPHALATTICE_SHELL", "posix")
    monkeypatch.setattr(
        host_lookup, "connect_current_host", lambda *_, **__: HostContact("SERVING")
    )
    lost = cli.DeliveryLost(cli_contract.DELIVERY_LOST, tmp_path, 1.0)
    lost.__cause__ = TimeoutError()
    assert cli.delivery_lost(["--workspace", str(tmp_path), "study", "list"], lost) == 5
    answer = json.loads(capsys.readouterr().out)
    assert answer["outcome"] == "NO_ANSWER" and answer["next_command"].endswith(" study list")


def _check_a_contact_deadline(tmp_path, monkeypatch, capsys, *, old_spelling: bool):
    """A valid saved endpoint that times out never comes back as an unreadable file."""
    from alphalattice.interface.local_application import cli, thin_cli
    from alphalattice.kernel.identity import blake3_filename

    class SlowListener:
        def connect(self):
            raise TimeoutError("fixture contact deadline")

        def close(self):
            pass

    monkeypatch.setenv("ALPHALATTICE_SHELL", "posix")
    endpoint = thin_cli.endpoint_path(tmp_path, tmp_path)
    workspace = tmp_path
    if old_spelling:
        workspace = Path(os.sep * 2 + "?" + os.sep + str(tmp_path))
        assert thin_cli.endpoint_path(tmp_path, workspace) == endpoint
        old_key = thin_cli.issued_workspace_key(workspace)
        assert old_key != thin_cli.workspace_connection_key(tmp_path)
        endpoint = endpoint.with_name(blake3_filename(old_key) + endpoint.suffix)
    endpoint.parent.mkdir(parents=True)
    endpoint.write_text(
        json.dumps(
            {
                "workspace": str(workspace),
                "workspace_id": "fixture",
                "url": "http://127.0.0.1:8765",
                "instance": "test-instance-identity",
                "token": "x" * 32,
            }
        ),
        encoding="utf-8",
    )
    if old_spelling:
        for named in (tmp_path, workspace):
            connection = client_module.LocalResearchConnection.read(named, root=tmp_path)
            assert connection.workspace_key == old_key
    monkeypatch.setattr(thin_cli, "loopback_connection", lambda *_: SlowListener())
    contact = thin_cli.connect_current_host(tmp_path, 20, mode="start", root=tmp_path)
    line = ["--workspace", str(tmp_path), "--request-timeout", "20", "first-use", "prepare"]
    assert cli.refuse_host_contact(line, contact, tmp_path) == 5
    answer = json.loads(capsys.readouterr().out)
    assert answer["outcome"] == "NO_ANSWER"
    assert answer["failure_code"] == "local_client.host_contact_timeout"
    assert answer["next_command"].endswith("--request-timeout 20 first-use prepare")
    assert "serve --no-browser" not in answer["detail"]


@pytest.mark.proves("local_application.a_line_no_host_took_is_printed_again")
@pytest.mark.parametrize(
    ("line", "given"),
    [
        (["--goal", "g", "task", "show", "t"], None),
        (["goal", "open", "--file", "-"], '{"title": "A retry", "objective": "Open this goal."}'),
        (None, None),
        pytest.param(
            None,
            "old-spelling",
            marks=pytest.mark.skipif(sys.platform != "win32", reason="Windows extended path"),
        ),
    ],
    ids=["read", "with-its-input", "contact-timeout", "old-spelling"],
)
def test_a_line_no_host_took_is_printed_to_send_again_beside_the_start(
    tmp_path: Path, monkeypatch, capsys, line, given
) -> None:
    """The answer offers the unsent command again, with a start only for an absent Host."""
    if line is None:
        _check_a_contact_deadline(
            tmp_path, monkeypatch, capsys, old_spelling=given == "old-spelling"
        )
        return

    def absent(*_: Any, **__: Any) -> None:
        raise client_module.LocalResearchClientError("local_client.service_not_running")

    monkeypatch.setenv("ALPHALATTICE_SHELL", "posix")
    monkeypatch.setattr(client_module, "attached", absent)
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO((given or "").encode())))
    sent = ["--workspace", str(tmp_path), *line]
    assert main(sent, serve=lambda _: 99) == 4
    ways = json.loads(capsys.readouterr().out)["next_commands"]
    assert list(ways) == ["serve", "retry"] and " serve --no-browser --detach" in ways["serve"]
    again = shlex.split(ways["retry"])
    assert again[-len(sent) :] == sent, ways
    assert again[:3] == ["printf", "%s", given] if given else "printf" not in again, ways


@pytest.mark.proves("local_application.strategy_build_bounds_flow_requests")
@pytest.mark.parametrize(
    "case",
    [
        "complete",
        "risk-beside",
        "resumed",
        "returns-beside",
        "returns-last",
        "returns-between",
        "flow-deadline",
        "receipt-deadline",
        "notify-deadline",
        "terminal-deadline",
        "all-carried",
        "strategy-running",
        "wake-unreachable",
        *_ROAD_DELIVERY_CASES,
    ],
    ids=lambda case: case if isinstance(case, str) else case[0],
)
def test_a_strategy_build_takes_each_offered_step_as_its_owner_admits_it_and_installs(
    tmp_path: Path,
    monkeypatch,
    capsys,
    case,
) -> None:
    """requirement (fewer agent steps): one call trains, runs the Alpha studies and the Risk study
    (beside the next Alpha study once a calibrated one names its window), then plans, prepares and
    installs, naming the book review next."""
    if isinstance(case, tuple):
        _check_road_delivery(case[1:], tmp_path, monkeypatch, capsys)
        return
    # The Strategy preparation starts beside the Risk study once its returns are sealed, even
    # when they are sealed after one read answers and before the next read's wait begins.
    if case in ("returns-beside", "returns-last", "returns-between"):
        return_timing = case.removeprefix("returns-")
        done = {"t-train-G2", "t-train-G6", "t-alpha-G6"}
        if return_timing == "last":
            done.add("t-alpha-G2")
        host = _BuildHost(
            tmp_path / "workspace",
            missing=("G6", "G2"),
            done=frozenset(done),
            return_timing=return_timing,
        )
        answer = _build(host)
        assert answer["status"] == "STRATEGY_INSTALLED"
        assert [running for task, running in host.admitted if task == "t-strategy"] == [{"t-risk"}]
        assert (
            next(s for s in answer["studies"] if s["task_id"] == "t-risk")["outcome"] == "PENDING"
        )
        if return_timing == "between":  # under a Codex wake, the Host also wakes at the offer
            done.add("t-alpha-G2")  # the Risk study is the one Task left to follow
            host = _BuildHost(tmp_path / "wake", missing=("G6", "G2"), done=frozenset(done))
            chain = client_module._Chain(
                host, "strategy_build", float("inf"), wake=("thread", "rerun"), receipt=print
            )
            assert client_module._built(chain, [])["task_id"] == "t-risk"
            assert host.wake_awaited == "strategy_controls"
        return
    if case == "wake-unreachable":  # the Host cannot queue to the thread: the turn waits, once
        host = _BuildHost(tmp_path / "workspace", unreachable=True)
        chain = client_module._Chain(
            host, "strategy_build", float("inf"), wake=("thread", "rerun"), receipt=lambda *_: None
        )
        assert client_module._built(chain, [])["status"] == "STRATEGY_INSTALLED"
        assert chain.wake is None
        refused = [s["outcome"] for s in chain.steps if s["sent"] == "WAKE_REGISTER"]
        assert refused == ["REFUSED"]
        return
    if case == "strategy-running":  # sent again after a killed Host, beside its own preparation
        done = {"t-train-G2", "t-train-G6", "t-alpha-G6", "t-risk", "t-alpha-G2"}
        host = _BuildHost(tmp_path / "workspace", done=frozenset(done))
        host.unfinished.add("t-strategy")
        assert _build(host)["status"] == "STRATEGY_INSTALLED"
        assert host.admitted == []
        return
    if case == "all-carried":  # a wake's last rerun: each study ran in a turn before, as carried
        done = {"t-train-G2", "t-train-G6", "t-alpha-G6", "t-risk", "t-alpha-G2"}
        host = _BuildHost(tmp_path / "workspace", missing=("G6", "G2"), done=frozenset(done))
        walk = mock.Mock(side_effect=AssertionError("a readback walked an admission"))
        for owner in (  # the Host's readback reads its receipt's rule, never an admission
            "composition.research_workspace.resolve_workspace_model_lifecycle",
            "research_authoring.lifecycle_handoff.resolve_workspace_model_lifecycle",
        ):
            monkeypatch.setattr(f"alphalattice.control.product_host.{owner}", walk)
        answer = _build(host, ["t-alpha-G6", "t-risk", "t-alpha-G2"])
        assert answer["status"] == "STRATEGY_INSTALLED"
        assert [
            (*(s[k] for k in ("task_id", "component_id", "kind", "sessions")), s["model_lifecycle"])
            for s in answer["studies"]
        ] == [
            ("t-alpha-G2", "G2", "G2", LAST, _lifecycle_study("G2")["model_lifecycle"]),
            ("t-alpha-G6", "G6", "G6", LAST, _lifecycle_study("G6")["model_lifecycle"]),
            ("t-risk", None, "risk", RAN, None),
        ]
        assert answer["studies"][0]["model_lifecycle"]["configuration"] == "LIGHT"
        assert not walk.called
        assert {s["outcome"] for s in answer["studies"]} == {"OK"}
        return
    if case not in ("complete", "risk-beside", "resumed"):
        _check_strategy_flow_deadline(tmp_path, monkeypatch, case)
        return
    # The controls list the calibrated G6 first in the risk-beside case; their requests stay in
    # name order. A resumed build's G6 has ended, so the controls offer its Risk window at once.
    missing = ("G2", "G6") if case == "complete" else ("G6", "G2")
    done = frozenset({"t-train-G2", "t-train-G6", "t-alpha-G6"}) if case == "resumed" else None
    host = _BuildHost(tmp_path / "workspace", missing=missing, done=done or frozenset())
    answer = _build(host)

    assert {
        step["sent"] for step in answer["steps"]
    } <= LEAD_STEP_OPERATIONS  # a first use builds it too
    assert answer["status"] == "STRATEGY_INSTALLED"
    assert answer["book_weight_rules"] == {"BAL": "ew", "G6": "mu.iv0"}
    assert "frozen book" in answer["detail"]
    # The answer lists the studies this build started as before, whatever order they ran in, each
    # with its outcome read from its Task; a resumed build's G6, an earlier call's, is not one.
    studies = ["t-alpha-G2", "t-alpha-G6", "t-risk"]
    if done:
        studies.remove("t-alpha-G6")
    assert [(s["task_id"], s["outcome"]) for s in answer["studies"]] == [(t, "OK") for t in studies]
    beside = {} if case == "complete" else {"t-alpha-G2": {"t-risk"}}
    assert {task: set(running) for task, running in host.admitted if running} == beside
    assert answer["studies"][0]["model_lifecycle"] == "LIGHT"
    # The Risk study covers the named window from its formation history, not the default.
    risk = next(s for s in answer["studies"] if s["task_id"] == "t-risk")
    assert risk["sessions"] == {"start": "2021-06-30", "end": "2026-09-04"}
    # Only the first use's book run is offered, the package the installation names, not the first
    # it lists; the other is named with its controls and book run, for after it, so no check runs.
    run = {"operation": "RUN", "spec": {"strategy_package_id": "BAL"}}
    controls = {"operation": "CONTROLS", "strategy_package_id": "BAL"}
    assert "next_action" not in answer
    assert answer["next_requests"] == {"books:BAL": controls, "book:BAL": run}
    assert answer["other_packages"] == [
        {
            "strategy_package_id": "G6",
            "controls": {"operation": "CONTROLS", "strategy_package_id": "G6"},
            "book": {"operation": "RUN", "spec": {"strategy_package_id": "G6"}},
        }
    ]


@pytest.mark.parametrize(
    ("case", "stopped_at", "risk"),
    [
        pytest.param("no-risk-template", "study_controls", [], id="no-risk-template"),
        pytest.param("uncovered", "controls", [("t-risk", None, "OK")], id="uncovered"),
        pytest.param("fails-beside-risk", "task", [("t-risk", None, "OK")], id="fails-beside-risk"),
        pytest.param("fails-beside-risk-wake", "task", [], id="fails-beside-risk-wake"),
        pytest.param("risk-blocked", "task", [], id="risk-blocked-starts-nothing-beside"),
        pytest.param("refused-beside-risk-wake", "study", [], id="refused-beside-risk-wake"),
    ],
)
def test_a_stopped_strategy_build_names_each_study_it_started_once(
    tmp_path: Path, case: str, stopped_at: str, risk: list[Any]
) -> None:
    """requirement (the guide's model disclosure): where a build stops, once the studies beside
    it have ended, its answer keeps each study it started once, with its lifecycle and outcome."""
    if case == "refused-beside-risk-wake":  # G2's run refused before any Task while Risk runs
        host = _BuildHost(tmp_path / "workspace", missing=("G6", "G2"), refused={"t-alpha-G2"})
        host.done |= {"t-train-G2", "t-train-G6", "t-alpha-G6"}
        wake = ("thread", "rerun --study t-alpha-G6")
        chain = client_module._Chain(
            host, "strategy_build", float("inf"), wake=wake, receipt=lambda *_: None
        )
        assert client_module._built(chain, [])["status"] == "WAKE_REGISTERED"
        carried = re.findall(r"--study (\S+)", host.wake_read)  # only Tasks the build admitted
        assert carried == ["t-alpha-G6", "t-risk"]
        host.request({"operation": "STATUS", "task_id": "t-risk"})  # Risk ends after the turn
        rerun = _build(host, carried)  # G2's refusal comes again, through the stop
        assert rerun["strategy_build"]["stopped_at"] == stopped_at
        assert rerun["failure_code"] == "research_experiments.replan_required"
        assert [(s["task_id"], s["outcome"]) for s in rerun["strategy_build"]["studies"]] == [
            ("t-alpha-G6", "OK"),
            ("t-risk", "OK"),
        ]
        return
    fails, blocked = case.startswith("fails"), case == "risk-blocked"
    host = _BuildHost(
        tmp_path / "workspace",
        risk_template=case != "no-risk-template",
        covers=case != "uncovered",
        missing=("G6", "G2") if fails or blocked else ("G2", "G6"),
        failing=frozenset({"t-alpha-G2"} if fails else {"t-risk"} if blocked else ()),
    )
    if blocked:  # the Risk study's request returns its blocked Task: nothing starts beside it
        host.done |= {"t-train-G2", "t-train-G6", "t-alpha-G6", "t-risk"}
        answer = _build(host)
        assert answer["strategy_build"]["stopped_at"] == "task"
        assert [(s["task_id"], s["outcome"]) for s in answer["strategy_build"]["studies"]] == [
            ("t-risk", "REFUSED"),
        ]
        assert all(task != "t-alpha-G2" for task, _ in host.admitted)
        return
    if case.endswith("wake"):  # G6 ran in an earlier turn, whose wake carried it; G2 failed
        host.done |= {"t-train-G2", "t-train-G6", "t-alpha-G6", "t-alpha-G2", "t-old-risk"}
        wake = ("thread", "rerun --study t-alpha-G6")
        chain = client_module._Chain(
            host, "strategy_build", float("inf"), wake=wake, receipt=lambda *_: None
        )
        studies: list[dict[str, Any]] = []
        answer = {**client_module._built(chain, studies), "studies": studies}
        assert answer["status"] == "WAKE_REGISTERED" and answer["task_id"] == "t-risk"
        assert [(s["task_id"], s.get("outcome")) for s in studies] == [
            ("t-risk", None),
            ("t-alpha-G2", "REFUSED"),
        ]
        carried = re.findall(r"--study (\S+)", host.wake_read)  # the rerun the wake holds
        assert carried == ["t-alpha-G6", "t-risk", "t-alpha-G2"]
        host.request({"operation": "STATUS", "task_id": "t-risk"})  # Risk ends after the turn
        rerun = _build(host, carried)  # no Risk offer is left; the older Risk study stays out
        assert rerun["strategy_build"]["stopped_at"] == "task"
        assert [(s["task_id"], s["outcome"]) for s in rerun["strategy_build"]["studies"]] == [
            ("t-alpha-G2", "REFUSED"),
            ("t-alpha-G6", "OK"),
            ("t-risk", "OK"),
        ]
        with pytest.raises(client_module.LocalResearchClientError, match="request_invalid"):
            _build(host, [*carried, "t-train-G2"])  # not a research experiment: fails closed
        return
    answer = _build(host)

    assert answer["strategy_build"]["stopped_at"] == stopped_at
    studies = answer["strategy_build"]["studies"]
    assert [(s["task_id"], s["model_lifecycle"], s.get("outcome")) for s in studies] == [
        ("t-alpha-G2", "LIGHT", "REFUSED" if fails else "OK"),
        ("t-alpha-G6", "LIGHT", "OK"),
        *risk,
    ]
    if fails:  # G2 ran beside the Risk study, which ended before the build stopped
        assert {task: set(running) for task, running in host.admitted if running} == {
            "t-alpha-G2": {"t-risk"}
        }


def _check_strategy_flow_deadline(tmp_path, monkeypatch, case):
    tick = 19.25
    monkeypatch.setattr(client_module, "time", SimpleNamespace(monotonic=lambda: tick))
    host = _BuildHost(tmp_path)
    waits = []
    request = host.request

    def timed(document, *, timeout=None):
        waits.append(timeout)
        if document["operation"] == "ACTIVITY_LIST":
            return {"observer": {}}
        return request(document, timeout=timeout)

    monkeypatch.setattr(host, "request", timed)
    if case == "notify-deadline":
        monkeypatch.setenv("CODEX_THREAD_ID", "test-thread")
        monkeypatch.setattr(native_bridge, "codex_command", lambda *, host: (None, None))
        monkeypatch.setattr(
            host, "activity", lambda: timed({"operation": "ACTIVITY_LIST"}), raising=False
        )
        args = SimpleNamespace(max_wait=0.75, notify="codex-queue", output=None)
        with pytest.raises(client_module.LocalResearchClientError, match="codex_queue_unavailable"):
            client_module._build_steps(host, args)
        assert waits == [0.75]
        return
    if case == "terminal-deadline":  # the install answers; the allowance ends before the reads

        def installing(document, *, timeout=None):
            nonlocal tick
            answered = timed(document, timeout=timeout)
            if document["operation"] == "RESEARCH_STRATEGY_INSTALL":
                tick = 20.0
            return answered

        monkeypatch.setattr(host, "request", installing)
        args = SimpleNamespace(max_wait=0.75, notify=None, output=None)
        answer = client_module._build_steps(host, args)
        assert answer["status"] == "STRATEGY_INSTALLED" and "next_action" not in answer
        assert answer["outcomes_unread"] == ["t-alpha-G2", "t-alpha-G6", "t-risk"]
        assert answer["next_requests"]["outcome:t-risk"] == {
            "operation": "STATUS",
            "task_id": "t-risk",
        }
        assert not any("outcome" in study for study in answer["studies"])
        return

    def receipt(*_):
        nonlocal tick
        tick = 20.0

    flow = client_module._Chain(host, "strategy_build", 20.0, receipt=receipt)
    document = {"operation": "RESEARCH_STRATEGY_CONTROLS"}
    if case == "flow-deadline":
        assert "next_requests" in flow.send("controls", document)
        tick = 20.0
    else:
        document["task_id"] = "fixture"
    with pytest.raises(
        client_module.LocalResearchClientError, match=r"local_client\.flow_deadline"
    ):
        flow.send("controls", document)
    assert waits == ([0.75] if case == "flow-deadline" else [])
