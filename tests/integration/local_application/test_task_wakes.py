"""A Codex lead's wake is held by the Host in the Task's journal, not by the turn that asked
for it, and sent from the activity's hooks and the start's replay."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from time import monotonic
from types import SimpleNamespace
from uuid import uuid4

import pytest

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.capabilities.domain_contracts.project_layout import command_prefix
from alphalattice.control.product_host.composition import session_wakes
from alphalattice.control.task_control.contracts import TaskEvidence, TaskStageReceipt
from alphalattice.control.task_control.queue import write_queue_setting
from alphalattice.interface.local_application import cli_invocation, native_bridge
from alphalattice.interface.local_application.cli import main
from alphalattice.interface.local_application.client import LocalResearchClient
from alphalattice.interface.local_application.dispatcher import CommandAdmission
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest as Request,
)
from alphalattice.protocols.plugin_contract.agent_host import HostProfile, QueueTransport
from tests._support.identity_fixtures import fixture_digest
from tests.portfolio_strategy_lab.cli_support import cli_environment
from tests.workspace_task_runner.task_control_support import compatibility, task_contract

pytestmark = pytest.mark.usefixtures("native_host_services")

SCRIPT = Path(__file__).resolve().parents[3] / "scripts/run_alphalattice.py"
THREAD = "019a0000-0000-7000-8000-00000000c0de"
NO_ROLLOUT = (
    "Error: failed to queue session message: thread/queue/add failed: failed to read thread: "
    f"invalid thread-store request: no rollout found for thread id {THREAD} (code -32603)"
)


@pytest.fixture(autouse=True)
def silent_sessions(monkeypatch):
    """Each lead here has ended its turn: when a wake waits for that is
    `composition/test_session_wakes.py`'s."""
    monkeypatch.setattr(session_wakes, "QUIET_SECONDS", 0.0)


@pytest.fixture
def codex(tmp_path, monkeypatch):
    """A `codex` on PATH that records each call and can refuse with recorded stderr."""
    folder = tmp_path / "bin"
    folder.mkdir()
    home = tmp_path / "host-codex-home"
    home.mkdir()
    (home / THREAD).touch()
    calls = tmp_path / "codex-calls.jsonl"
    recorder = folder / "recorder.py"
    recorder.write_text(
        "import json, os, pathlib, sys\n"
        "args = sys.argv[1:]\n"
        "home = 'Error: failed to find Codex home: Could not find home directory'\n"
        "boxed = os.environ.get('FAKE_CODEX_SANDBOXED')\n"
        "if 'migrate-rollouts' in args:\n"
        "    thread = args[args.index('--thread') + 1]\n"
        "    assert '--apply' not in args\n"
        "    with open(os.environ['FAKE_CODEX_PROBES'], 'a') as out: out.write(thread + '\\n')\n"
        "    if boxed or os.environ.get('FAKE_CODEX_PROBE_EXIT'):\n"
        "        sys.exit(home if boxed else 'Error: probe failed')\n"
        "    store = pathlib.Path(os.environ['CODEX_HOME']).resolve()\n"
        "    for name in ('CODEX_SQLITE_HOME', 'TMPDIR', 'TEMP', 'TMP'):\n"
        "        if (value := os.environ.get(name)):\n"
        "            assert not pathlib.Path(value).resolve().is_relative_to(store)\n"
        "    config = args[args.index('-c') + 1]\n"
        "    assert json.loads(config.split('=', 1)[1]) == os.environ['CODEX_SQLITE_HOME']\n"
        "    outcomes = [{'thread_id': row.name, 'status': 'already_paginated'}\n"
        "                for row in store.iterdir()]\n"
        "    print(json.dumps({'outcomes': outcomes}))\n"
        "    sys.exit(0)\n"
        "reach = args[:2] == ['queue', '--thread'] and args[2] != os.environ['CODEX_THREAD_ID']\n"
        "if args == ['queue', '--help'] or reach:\n"
        "    with open(os.environ['FAKE_CODEX_PROBES'], 'a') as out: out.write('probe\\n')\n"
        "    code = int(os.environ.get('FAKE_CODEX_PROBE_EXIT', '0'))\n"
        "    if reach:\n"
        "        known = f'Error: no rollout found for thread id {args[2]}'\n"
        "        sys.exit(home if boxed else 'Error: probe failed' if code else known)\n"
        "    sys.exit(code)\n"
        "with open(os.environ['FAKE_CODEX_CALLS'], 'a', encoding='utf-8') as out:\n"
        "    out.write(json.dumps(args) + '\\n')\n"
        "if error := home if boxed else os.environ.get('FAKE_CODEX_QUEUE_STDERR'):\n"
        "    sys.exit(error)\n"
        "print(f'Queued message fixture-item for thread {args[2]}.')\n",
        encoding="utf-8",
    )
    if os.name == "nt":
        (folder / "codex.cmd").write_text(f'@"{sys.executable}" "{recorder}" %*\r\n')
    else:
        (folder / "codex").write_text(f'#!/bin/sh\nexec "{sys.executable}" "{recorder}" "$@"\n')
        (folder / "codex").chmod(0o755)
    monkeypatch.setenv("PATH", str(folder))
    monkeypatch.setenv("CODEX_HOME", str(home))
    monkeypatch.setenv("CODEX_THREAD_ID", THREAD)
    monkeypatch.setenv("FAKE_CODEX_CALLS", str(calls))
    monkeypatch.setenv("FAKE_CODEX_PROBES", str(tmp_path / "codex-probes.txt"))
    return SimpleNamespace(
        folder=folder,
        home=home,
        other_thread=str(uuid4()),
        command=Path(shutil.which("codex")),
        probes=lambda: (tmp_path / "codex-probes.txt").read_text().splitlines(),
        calls=lambda: (
            [json.loads(line) for line in calls.read_text("utf-8").splitlines()]
            if calls.exists()
            else []
        ),
    )


def _task(live, salt: str):  # type: ignore[no-untyped-def]
    envelope, goal, plan = task_contract(salt=salt)
    return live.session.task_control_registry.admit(
        input_envelope=envelope, goal=goal, plan=plan, observed_at=live.clock()
    ).record


def _register(live, task, *, env=None) -> dict:  # type: ignore[no-untyped-def,type-arg]
    """The lead's call: a real CLI process that answers and exits before the Task ends."""
    done = spawn.run(
        [
            sys.executable,
            str(SCRIPT),
            *("--workspace", str(live.workspace), "--view", "full"),
            *("activity", "wait", "--task", str(task.task_id), "--notify", "codex-queue"),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        env=cli_environment() if env is None else env,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    answer = json.loads(done.stdout)["data"]
    assert answer["status"] == "WAKE_REGISTERED" and answer["wake"]["state"] == "PENDING"
    return answer["wake"]


def _run(live, task, *, decision: bool = False) -> dict:  # type: ignore[no-untyped-def,type-arg]
    """Run the Task on the Host's dispatcher to its end, or to a decision; answer its wake."""
    registry = live.session.task_control_registry

    def execute(task_id, *, expected_task_hash=None):  # type: ignore[no-untyped-def]
        started, execution = registry.start_next(
            compatibility=compatibility(task.plan),
            worker_instance_id=uuid4(),
            observed_at=live.clock(),
            expected_task_id=task_id,
        )
        if decision:
            registry.mark_recovery_required(
                task_id=task_id, failure_code="TASK_EXECUTION_INTERRUPTED", observed_at=live.clock()
            )
            return
        for definition in started.plan.work_items:
            stage = {
                "task_id": task_id,
                "execution_id": execution.execution_id,
                "stage_id": definition.stage_id,
                "observed_at": live.clock(),
            }
            registry.begin_work_item(**stage)
            evidence = tuple(
                TaskEvidence(
                    evidence_kind=kind,
                    reference=f"playpen://wake/{definition.stage_id}/{kind}",
                    content_hash=fixture_digest(("wake evidence", definition.stage_id, kind)),
                )
                for kind in definition.required_evidence_kinds
            )
            registry.mark_ready(**stage, evidence=evidence)
            registry.verify_work_item(
                TaskStageReceipt.from_identity(
                    **stage,
                    receipt_id=uuid4(),
                    evidence=evidence,
                    status="VERIFIED",
                    failure_code=None,
                    work_item_definition_hash=definition.definition_hash,
                    verifier_id=definition.verifier_id,
                )
            )

    live.dispatcher.submit(
        SimpleNamespace(
            command_kind="factor_research",
            admit=lambda: CommandAdmission(task.task_id, "QUEUED"),
            execute=execute,
        )
    )
    live.dispatcher.drain_for_tests()
    live.activity.drain_wakes()
    (wake,) = registry.wake_registrations(task.task_id)
    return wake


def _restart(live) -> None:  # type: ignore[no-untyped-def]
    live.stop()
    live.start()
    live.activity.drain_wakes()


def test_the_host_sends_a_wake_once_after_the_cli_has_gone(live, codex, monkeypatch) -> None:
    """Registered Tasks send one wake when they end or need a decision after the CLI exits."""
    task = _task(live, "ended")
    wake = _register(live, task)
    assert codex.calls() == []
    assert _run(live, task)["result"] == {
        "channel": "codex-queue",
        "delivered": True,
        "command": str(codex.command),
        "command_source": "CLIENT_PATH",
    }
    ((*queue, message),) = codex.calls()
    assert queue == ["queue", "--thread", THREAD, "--message"]
    # The line names the Task and what happened before the command that reads it.
    assert message.startswith("Host: ") and "finished" in message
    assert message.endswith(wake["read_command"])
    assert wake["read_command"].endswith(f"task show {task.task_id}")
    live.activity.command_returned("factor_research", task.task_id, None)
    live.activity.drain_wakes()
    assert len(codex.calls()) == 1

    stopped = _task(live, "decision")
    _register(live, stopped)
    assert _run(live, stopped, decision=True)["event"] == "NEEDS_DECISION"
    assert len(codex.calls()) == 2 and "needs a decision" in codex.calls()[-1][-1]
    # A stopped Task moves only on a request: a wake on it is refused, with its way on.
    sent = Request(
        operation="WAKE_REGISTER", task_id=stopped.task_id, wake_thread=THREAD, wake_read="read"
    )
    refused = live.operations.execute(sent)
    assert refused["failure_code"] == "task_control.wake_task_stopped:RECOVERY_REQUIRED"
    assert refused["next_requests"]["read"]["task_id"] == str(stopped.task_id)

    # A wake naming the request its caller awaits also comes once, at that request's first
    # offer (a Risk writer's sealed returns); one naming none does not, and a STATUS wait naming
    # it answers at once on an offer made before the wait began.
    offered: set[object] = set()
    monkeypatch.setattr(
        type(live.operations),
        "offers",
        lambda _, status, request: request == "strategy_controls" and status.task_id in offered,
    )
    # Its two Tasks wait at once: the operator's setting holds two places, whatever `auto` gives.
    runtime = live.session.task_control_registry.database_path.parent
    write_queue_setting(runtime, 2, chosen_by="HUMAN", chosen_at=live.clock())
    awaited, plain = _task(live, "awaited"), _task(live, "plain")
    for task, named in ((awaited, {"awaited_request": "strategy_controls"}), (plain, {})):
        sent = Request(
            operation="WAKE_REGISTER",
            task_id=task.task_id,
            wake_thread=THREAD,
            wake_read=f"read {task.task_id}",
            **named,
        )
        assert live.operations.execute(sent)["status"] == "WAKE_REGISTERED"
    live.activity.drain_wakes()
    assert len(codex.calls()) == 2  # nothing offered yet
    offered.update((awaited.task_id, plain.task_id))
    for _ in range(2):  # the writer's proof, told twice: one wake, none for the plain one
        for task in (awaited, plain):
            live.operations.request_offered(task.task_id)
        live.activity.drain_wakes()
    assert len(codex.calls()) == 3
    message = codex.calls()[-1][-1]
    assert "offers strategy_controls" in message and message.endswith(f"read {awaited.task_id}")
    began = monotonic()
    live.operations.status(awaited.task_id, wait_seconds=20, awaited_request="strategy_controls")
    assert monotonic() - began < 5
    live.operations.status(awaited.task_id, wait_seconds=0.3)  # naming none: waits for a move
    assert monotonic() - began >= 0.3


def test_a_held_wake_outlives_a_restart_and_an_interrupted_send_reads_uncertain(
    live, codex
) -> None:
    """requirement (WAKE ruling 1 and 4, board 16:32): a pending wake survives a Host restart;
    a Task that ended while no hook saw it is sent by the start's replay; a send the Host did
    not finish is named uncertain at the next start and never sent again."""
    task = _task(live, "restart")
    _register(live, task)
    _restart(live)
    assert codex.calls() == []
    assert _run(live, task)["state"] == "DELIVERED"
    _restart(live)
    assert len(codex.calls()) == 1

    registry = live.session.task_control_registry
    unseen = _task(live, "unseen")
    _register(live, unseen)
    registry.request_cancel(
        task_id=unseen.task_id, expected_task_hash=unseen.record_hash, observed_at=live.clock()
    )  # straight to the registry: no hook sees it
    live.activity.drain_wakes()
    assert len(codex.calls()) == 1
    _restart(live)
    assert "stopped" in codex.calls()[-1][-1]  # a cancelled Task ended, not finished

    interrupted = _task(live, "interrupted")
    held = _register(live, interrupted)
    registry.mark_recovery_required(
        task_id=interrupted.task_id,
        failure_code="TASK_EXECUTION_INTERRUPTED",
        observed_at=live.clock(),
    )
    assert registry.claim_wake(
        held["registration_id"],
        interrupted.task_id,
        event="NEEDS_DECISION",
        lifecycle="RECOVERY_REQUIRED",
        observed_at=live.clock(),
    )
    from alphalattice.control.product_host.composition import workspace_activity

    # Simulate the supported interruption window after the transport returned and before
    # finish_wake could record its result. Replay must communicate uncertainty exactly once.
    line = f"Read and verify this Task. {held['read_command']}"
    delivery = workspace_activity._queue_wake(THREAD, line)
    assert delivery["delivered"] is True
    assert codex.calls()[-1] == ["queue", "--thread", THREAD, "--message", line]
    _restart(live)
    page = LocalResearchClient(live.workspace).activity(watch=(str(interrupted.task_id),))
    (wake,) = page["tasks"][str(interrupted.task_id)]["wakes"]
    assert (wake["state"], wake["result"]["failure"]) == (
        "UNDELIVERED",
        "CODEX_WAKE_DELIVERY_UNCERTAIN",
    )
    assert wake["next_action"] == "READ_THE_SAME_TASK"
    assert len(codex.calls()) == 3


def _check_wake_sender_controls(monkeypatch):
    """The sender requires confirmation for the exact thread even when Codex exits zero."""
    from alphalattice.control.product_host.composition import workspace_activity

    calls = []
    stderr = "Error: queue refused (17)"

    def refuse(argv, **options):
        calls.append(argv)
        raise subprocess.CalledProcessError(17, argv, stderr=stderr)

    with monkeypatch.context() as sender:
        sender.setattr(spawn, "run", refuse)
        sender.setattr(
            workspace_activity, "codex_command", lambda _, **_options: (None, "HOST_PATH")
        )
        missing = workspace_activity._queue_wake(THREAD, "read the Task")
        assert (missing["delivered"], missing["failure"]) == (False, "CODEX_COMMAND_MISSING")
        assert calls == []

        sender.setattr(
            workspace_activity, "codex_command", lambda _, **_options: ("codex", "HOST_PATH")
        )
        line = "Read the Task.\nVerify its result."
        failed = workspace_activity._queue_wake(THREAD, line)
        assert (failed["delivered"], failed["failure"], failed["detail"]) == (
            False,
            "CODEX_QUEUE_FAILED",
            stderr,
        )
        assert calls == [["codex", "queue", "--thread", THREAD, "--message", line]]

        for stdout, stderr, delivered, failure in (
            (f"Queued message fixture-item for thread {THREAD}.", "", True, None),
            ("", NO_ROLLOUT, False, "local_client.codex_thread_not_found"),
            ("Queued message fixture-item for thread other.", "", False, "CODEX_QUEUE_FAILED"),
            ("", "", False, "CODEX_QUEUE_FAILED"),
        ):
            completed = subprocess.CompletedProcess(calls[0], 0, stdout, stderr)
            sender.setattr(spawn, "run", lambda *_, result=completed, **_options: result)
            delivery = workspace_activity._queue_wake(THREAD, line)
            assert (delivery["delivered"], delivery.get("failure")) == (delivered, failure)


def test_a_wake_the_host_cannot_send_is_named_in_the_tasks_activity_and_not_retried(
    live, codex, monkeypatch
) -> None:
    """A refused stdio wake names the same Task to read and never retries the queue."""
    _check_wake_sender_controls(monkeypatch)
    task = _task(live, "stdio")
    _register(live, task)
    monkeypatch.setenv("FAKE_CODEX_QUEUE_STDERR", NO_ROLLOUT)
    wake = _run(live, task)

    failure = "local_client.codex_thread_not_found"
    assert (wake["state"], wake["result"]["failure"]) == ("UNDELIVERED", failure)
    assert wake["result"]["detail"] == NO_ROLLOUT
    live.activity.command_returned("factor_research", task.task_id, None)
    live.activity.drain_wakes()
    client = LocalResearchClient(live.workspace)
    notice = client.request()["wake_delivery"]
    page = client.activity(watch=(str(task.task_id),))
    assert any(
        row["task_id"] == str(task.task_id)
        and row["payload"].get("disposition") == "WAKE_UNDELIVERED"
        and row["payload"].get("failure_code") == failure
        for row in page["items"]
    )
    assert notice["task_id"] == str(task.task_id)
    assert notice["failure_code"] == failure
    assert notice["next_requests"]["read"] == {
        "operation": "STATUS",
        "task_id": str(task.task_id),
    }
    assert NO_ROLLOUT not in json.dumps(notice)
    assert notice["next_action"] == "WAIT_IN_THE_TURN"
    assert client.request(notice["next_requests"]["read"])["task_id"] == str(task.task_id)
    with monkeypatch.context() as other:
        other.setenv("CODEX_THREAD_ID", codex.other_thread)
        assert "wake_delivery" not in LocalResearchClient(live.workspace).activity()
    assert len(codex.calls()) == 1


def _check_one_profile_for_a_missing_reach_probe(tmp_path, monkeypatch):
    """The reach refusal resolves the offered command through one profile."""
    tmp_path.mkdir()
    profile = HostProfile.model_construct(
        supports_wake=True,
        queue_reach=None,
        wake_transport=QueueTransport.model_construct(
            executable="codex", client_names=("codex.exe",)
        ),
    )
    command = tmp_path / "codex.exe"
    command.touch()
    lookups = []

    def read(host):
        lookups.append(host)
        return profile

    monkeypatch.setattr(native_bridge, "native_profile", read)
    assert native_bridge.codex_queue_reach(
        "fixture-thread", str(command), scratch_root=tmp_path
    ) == {
        "present": False,
        "command": str(command),
        "command_source": "CLIENT_PATH",
        "reason": "CODEX_UNREACHABLE",
    }
    assert lookups == ["codex"]


@pytest.mark.parametrize("caller", ["sandboxed", "different-home", "current", "unset", "stale"])
def test_a_host_that_cannot_reach_codex_refuses_the_wake_and_waits_in_the_turn(
    live, codex, monkeypatch, caller, tmp_path, capsys
):
    """Only the exact reachable caller can register a wake."""
    if caller in {"current", "unset", "stale"}:
        _assert_wait_uses_the_callers_thread_and_compact_task(
            live, codex, monkeypatch, capsys, caller
        )
        return
    sandboxed = caller == "sandboxed"
    if sandboxed:
        with monkeypatch.context() as probe:
            _check_one_profile_for_a_missing_reach_probe(tmp_path / "missing-probe", probe)
        monkeypatch.setenv("FAKE_CODEX_SANDBOXED", "1")
    else:
        host_home = codex.home.with_name("different-home")
        host_home.mkdir()
        (host_home / codex.other_thread).touch()
        monkeypatch.setenv("CODEX_HOME", str(host_home))
    task = _task(live, "unreachable-thread")
    client = LocalResearchClient(live.workspace)
    registration = {
        "operation": "WAKE_REGISTER",
        "task_id": str(task.task_id),
        "wake_thread": THREAD,
        "wake_read": "task show",
    }
    answer = client.request(registration)
    assert answer.get("status") != "WAKE_REGISTERED", answer
    assert answer["failure_code"] == (
        "local_client.codex_unreachable" if sandboxed else "local_client.codex_thread_not_found"
    )
    assert answer["next_action"] == "WAIT_IN_THE_TURN"
    assert "`activity wait` using the Task ID in `--task`" in answer["detail"]
    assert "same Codex home" in answer["detail"]
    assert client.request(answer["next_requests"]["read"])["task_id"] == str(task.task_id)
    assert live.session.task_control_registry.wake_registrations(task.task_id) == ()
    assert codex.calls() == []
    if not sandboxed:
        monkeypatch.setenv("CODEX_HOME", str(codex.home))
        inside_home = codex.home / "tmp"
        inside_home.mkdir()
        for name in ("TMPDIR", "TEMP", "TMP"):
            monkeypatch.setenv(name, str(inside_home))
        monkeypatch.setattr(tempfile, "tempdir", str(inside_home))
        reachable = client.request(registration)
        assert reachable["status"] == "WAKE_REGISTERED"
        assert reachable["wake"]["thread_id"] == THREAD
        assert codex.probes() == [THREAD, THREAD]
        # The Host serves in this process, whose stores may hold a temporary file of their own here.
        assert list(inside_home.glob(".codex-thread-probe-*")) == []
        monkeypatch.setenv("CODEX_HOME", str(live.workspace))
        assert client.request(registration)["failure_code"] == "local_client.codex_unreachable"
        assert codex.probes() == [THREAD, THREAD]


def _assert_wait_uses_the_callers_thread_and_compact_task(
    live, codex, monkeypatch, capsys, caller
) -> None:
    """Forwarding must keep the caller's thread, and refusal never holds a delivery."""
    task = _task(live, "caller")
    task_id = str(task.task_id)
    read = LocalResearchClient(live.workspace).request({"operation": "STATUS", "task_id": task_id})
    assert read["task_id"] == task_id
    monkeypatch.setenv("CODEX_THREAD_ID", codex.other_thread)  # the serving process is separate
    environment = cli_environment()
    environment.pop("CODEX_THREAD_ID", None)
    if caller != "unset":
        environment["CODEX_THREAD_ID"] = THREAD if caller == "current" else codex.other_thread
    forward = cli_invocation.Call(live.workspace, environment, sys.stdout, sys.stderr)
    scope = cli_invocation.CLI_CALL.set(forward)
    try:
        main(
            [
                "--workspace",
                str(live.workspace),
                "--view",
                "full",
                "activity",
                "wait",
                "--task",
                task_id[:12],
                "--notify",
                "codex-queue",
            ],
            serve=lambda _: pytest.fail("no serve"),
        )
    finally:
        cli_invocation.CLI_CALL.reset(scope)
    answer = json.loads(capsys.readouterr().out)
    registrations = live.session.task_control_registry.wake_registrations(task.task_id)
    if caller == "current":
        assert answer["data"]["wake"]["thread_id"] == THREAD
        assert task_id in answer["data"]["wake"]["read_command"]
        assert len(registrations) == 1
        assert codex.probes() == [THREAD]
    else:
        code = "codex_queue_unavailable" if caller == "unset" else "codex_thread_not_found"
        assert answer["failure_code"] == "local_client." + code
        assert answer["next_action"] == "WAIT_IN_THE_TURN"
        assert not registrations
        if caller == "stale":
            assert codex.probes() == [codex.other_thread]
    assert not codex.calls()


def test_a_missing_queue_refuses_before_the_host_holds_a_wake(live, codex, monkeypatch):
    """Missing background wakes refuse admission and offer an in-turn wait."""
    monkeypatch.setenv("PATH", "")
    task = _task(live, "queue-unavailable")
    client = LocalResearchClient(live.workspace)
    assert client.activity()["observer"]["codex_queue"]["present"] is False
    registration = {
        "operation": "WAKE_REGISTER",
        "task_id": str(task.task_id),
        "wake_thread": THREAD,
        "wake_read": "task show",
    }
    answer = client.request(registration)
    assert answer["failure_code"] == "local_client.codex_queue_unavailable"
    assert answer["next_action"] == "WAIT_IN_THE_TURN" and answer["detail"]
    assert client.request(answer["next_requests"]["read"])["task_id"] == str(task.task_id)
    assert live.session.task_control_registry.wake_registrations(task.task_id) == ()
    assert codex.calls() == []
    monkeypatch.setenv("FAKE_CODEX_PROBE_EXIT", "17")
    refused = client.request({**registration, "wake_codex_path": str(codex.command)})
    assert refused["failure_code"] == "local_client.codex_unreachable"
    assert live.session.task_control_registry.wake_registrations(task.task_id) == ()
    monkeypatch.delenv("FAKE_CODEX_PROBE_EXIT")
    # The same Host receives the fresh client's PATH; it never restarts.
    wake = _register(live, task, env={**os.environ, "PATH": str(codex.folder)})
    assert wake["codex_path"] == str(codex.command)
    delivered = _run(live, task)["result"]
    assert delivered == {
        "channel": "codex-queue",
        "delivered": True,
        "command": str(codex.command),
        "command_source": "CLIENT_PATH",
    }
    assert len(codex.calls()) == 1 and len(codex.probes()) == 2


def _cli(arguments: list[str], capsys) -> dict:  # type: ignore[no-untyped-def,type-arg]
    """The answer's envelope, its `data` the owner's answer."""
    main(arguments, serve=lambda _args: pytest.fail("a wake uses the running Host"))
    return json.loads(capsys.readouterr().out)


def test_a_goal_wake_is_refused_and_offers_each_unfinished_task_its_own(
    live, codex, monkeypatch, capsys, native_host_services
) -> None:
    """requirement (WAKE ruling 2): a wake follows a Task. `--goal` with `--notify` is refused
    by name and offers each of the goal's unfinished Tasks its registration; `--each-stage`
    never wakes."""
    running = _task(live, "goal-running")
    monkeypatch.setenv("ALPHALATTICE_SHELL", "posix")
    original = LocalResearchClient.request

    def request(client, document=None, **options):  # type: ignore[no-untyped-def]
        if document and document["operation"] == "GOAL_NARRATIVE":
            tasks = [{"task_id": str(running.task_id), "state": "RUNNING"}]
            return {"record": {"tasks": [*tasks, {"task_id": str(uuid4()), "state": "SUCCEEDED"}]}}
        return original(client, document, **options)

    monkeypatch.setattr(LocalResearchClient, "request", request)
    wait = ["--workspace", str(live.workspace), "--view", "full", "activity", "wait"]
    goal = str(uuid4())
    refused = _cli([*wait, "--goal", goal, "--notify", "codex-queue"], capsys)["data"]
    assert refused["failure_code"] == "local_client.codex_notify_needs_task"
    offered = refused["next_requests"]
    assert set(offered) == {f"wake:{running.task_id}", "goal"}
    assert offered[f"wake:{running.task_id}"]["wake_thread"] == THREAD

    # The offer is sent as any other next request.
    sent = original(LocalResearchClient(live.workspace), offered[f"wake:{running.task_id}"])
    assert sent["status"] == "WAKE_REGISTERED" and sent["task_id"] == str(running.task_id)
    each = _cli(
        [*wait, "--task", str(running.task_id), "--each-stage", "--notify", "codex-queue"], capsys
    )
    assert each["failure_code"] == "local_client.each_stage_never_wakes"
    assert codex.calls() == []


_VERB_ARGUMENTS = {
    "strategy-book review": ("--package", "installed-book"),
    "review continue": (),
    "first-use prepare": ("--sentence", "Build me a book.", "--date", "2026-10-09"),
    "strategy build": (),
}
"""Each agent verb's own arguments beside its folder, where it takes one."""


_TASK_WAKE_VERBS = sorted(set(_VERB_ARGUMENTS) - {"strategy-book review"})
"""The verbs whose wake is a running Task's; `strategy-book review` holds its review road's wake
instead (test_evidence_road)."""


@pytest.mark.parametrize("verb", _TASK_WAKE_VERBS, ids=str)
def test_an_agent_verb_registers_its_running_task_and_its_rerun_keeps_every_answer(
    live, codex, tmp_path, monkeypatch, capsys, verb, setup_done, native_host_services
) -> None:
    """An agent verb registers its running task and its rerun keeps every answer."""
    (Path(setup_done["CODEX_HOME"]) / THREAD).touch()
    if verb == "first-use prepare":
        from alphalattice.interface.local_application.native_bridge import fresh_path

        launcher = shutil.which("alphalattice", path=fresh_path())
        assert launcher is not None and Path(launcher).parent == tmp_path / "setup-done"
    task = _task(live, "verb")
    monkeypatch.setenv("ALPHALATTICE_SHELL", "posix")
    original = LocalResearchClient.request
    running = {"status": "ADMITTED", "task_id": str(task.task_id), "lifecycle": "RUNNING"}
    planned = {"operation": "WORKSPACE_PREPARE_CONFIRM", "preparation_plan_hash": "p"}
    trained = {"operation": "MODEL_TRAINING_INPUT_PREPARE", "experiment_plan_hash": "p"}
    route = {"operation": "MODEL_TRAINING_INPUT_PLAN", "component_id": "G2"}
    folder = (live.workspace / "answer bundles").resolve()
    answers = {
        "ROAD_PROPOSE": {
            "status": "ROAD_PROPOSED",
            "bound_folder": str(folder),
            "bundle_reference": "blake3:" + "b" * 64,
        },
        "ACTIVITY_LIST": {"observer": {"codex_queue": {"present": False}}},
        "CONTROLS": {"status": "CONTROLS", "template": {}},
        "RUN": running,
        "AGENT_ANSWER_SUBMIT": {**running, "status": "ACCEPTED"},
        "GOAL_OPEN": {"status": "REFUSED", "failure_code": "goal.first_use_after_preparation"},
        "DATA_ISSUES": {"issues": []},
        "WORKSPACE_PREPARE_PLAN": {"status": "PLANNED", "next_requests": {"confirm": planned}},
        "WORKSPACE_PREPARE_CONFIRM": running,
        "RESEARCH_STRATEGY_CONTROLS": {"next_requests": {"component:G2": route}},
        "MODEL_TRAINING_INPUT_PLAN": {"status": "PLANNED", "next_requests": {"prepare": trained}},
        "MODEL_TRAINING_INPUT_PREPARE": running,
    }

    def request(client, document=None, **options):  # type: ignore[no-untyped-def]
        if document and document["operation"] in answers:
            return answers[document["operation"]]
        return original(client, document, **options)

    monkeypatch.setattr(LocalResearchClient, "request", request)
    folder.mkdir()
    if verb == "review continue":
        (folder / "answer.json").write_text("{}\n", encoding="utf-8")
    output = tmp_path / "receipt.json"
    line = [
        *("--workspace", str(live.workspace), "--view", "full", "--lang", "zh"),
        *verb.split(),
        *(("--dir", str(folder)) if verb.endswith(("review", "continue")) else ()),
        *_VERB_ARGUMENTS[verb],
        *("--notify", "codex-queue", "--max-wait", "900", "--output", str(output)),
    ]
    answer = _cli(line, capsys)["data"]
    assert answer["status"] == "WAKE_REGISTERED" and answer["task_id"] == str(task.task_id)
    saved = output.read_bytes()
    (wake,) = live.session.task_control_registry.wake_registrations(task.task_id)
    rerun = shlex.split(wake["read_command"])[len(command_prefix()) :]
    assert rerun[rerun.index("--output") + 1] == str(tmp_path.resolve() / "receipt.wake1.json")
    assert {"--lang", "zh", "--notify", "codex-queue", "--max-wait", *verb.split()} <= set(rerun)

    _cli(rerun, capsys)  # the real parser takes the Host's command back
    assert output.read_bytes() == saved
    assert json.loads((tmp_path / "receipt.wake1.json").read_text("utf-8"))["task_id"] == str(
        task.task_id
    )
    (again,) = live.session.task_control_registry.wake_registrations(task.task_id)
    assert again["registration_id"] == wake["registration_id"]
    following = shlex.split(again["read_command"])
    assert following[following.index("--output") + 1] == str(
        tmp_path.resolve() / "receipt.wake2.json"
    )
    assert codex.calls() == []


@pytest.mark.parametrize("verb", sorted(_VERB_ARGUMENTS), ids=str)
def test_an_agent_verb_refuses_unavailable_wakes_before_any_work(
    live, codex, monkeypatch, capsys, tmp_path, verb, native_host_services
):
    """An unavailable wake stops an agent verb before it changes the workspace."""
    folder = live.workspace / "answer bundles"
    folder.mkdir()
    if verb == "review continue":
        (folder / "answer.json").write_text("{}\n", encoding="utf-8")
    monkeypatch.setenv("PATH", "")
    sent = []
    original = LocalResearchClient.request

    def request(client, document=None, **options):
        sent.append(document["operation"])
        return original(client, document, **options)

    monkeypatch.setattr(LocalResearchClient, "request", request)
    line = [
        "--workspace",
        str(live.workspace),
        "--view",
        "full",
        *verb.split(),
        *(("--dir", str(folder)) if verb.endswith(("review", "continue")) else ()),
        *_VERB_ARGUMENTS[verb],
        "--notify",
        "codex-queue",
    ]
    answer = _cli(line, capsys)
    assert answer["failure_code"] == "local_client.codex_queue_unavailable"
    assert answer["next_action"] == "WAIT_IN_THE_TURN" and answer["detail"]
    assert sent == ["ACTIVITY_LIST"] and codex.calls() == []
