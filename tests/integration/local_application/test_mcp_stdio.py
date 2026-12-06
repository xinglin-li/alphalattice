"""Wire proof for the installed stdio entry and the workspace operation Door."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import sysconfig
from contextlib import asynccontextmanager, contextmanager, suppress
from pathlib import Path
from threading import Event
from uuid import UUID

import pytest

from alphalattice.capabilities.domain_contracts.project_layout import (
    RESEARCH_WORKSPACE_MANIFEST_NAME,
)
from alphalattice.control.product_host.composition import mcp_entry
from alphalattice.control.product_host.composition.portfolio_research_operations import (
    PortfolioRunCommand,
)
from alphalattice.interface.local_application.client import REFERENCE_LEDGER_NAME
from alphalattice.interface.local_application.native_bridge import BINDING_NAME
from alphalattice.kernel.config import DATA_ROOT_ENV, data_root
from alphalattice.kernel.execution import EVENTS

TEST_SOURCE = "src/alphalattice/interface/local_application/mcp_stdio.py"

_NOISY_IMPORT = f"""
import atexit
import builtins
import os
import subprocess
from {mcp_entry.__name__} import main

load = builtins.__import__
run = subprocess.run

def launch(command, *args, **kwargs):
    if isinstance(command, list) and command[-2:] == ['--detach', '--no-browser']:
        raise AssertionError('bounded wait attempted to launch a Host')
    return run(command, *args, **kwargs)

def noisy(name, *args, **kwargs):
    if name == 'alphalattice.interface.local_application.mcp_stdio':
        print('application import diagnostic', flush=True)
        os.write(1, b'descriptor import diagnostic\\n')
        atexit.register(os.write, 1, b'teardown diagnostic\\n')
    return load(name, *args, **kwargs)

builtins.__import__ = noisy
subprocess.run = launch
raise SystemExit(main())
"""

_TOOLS = {
    "workspace_overview",
    "recent_activity",
    "read_goal",
    "task_status",
    "start_portfolio_run",
    "wait_task",
    "cancel_task",
}


class _Wire:
    def __init__(self, process, diagnostic):
        self.process = process
        self.diagnostic = diagnostic
        self.sequence = 0

    async def send(self, method, *, number=None, params=None):
        document = {"jsonrpc": "2.0", "method": method}
        if number is not None:
            document["id"] = number
        if params is not None:
            document["params"] = params
        assert self.process.stdin is not None
        self.process.stdin.write(json.dumps(document).encode("utf-8") + b"\n")
        await asyncio.wait_for(self.process.stdin.drain(), timeout=20)

    async def call(self, method, **params):
        self.sequence += 1
        await self.send(method, number=self.sequence, params=params)
        reply = await self.receive()
        assert reply["id"] == self.sequence
        return reply

    async def receive(self):
        assert self.process.stdout is not None
        raw = await asyncio.wait_for(self.process.stdout.readline(), timeout=20)
        assert raw, self.diagnostic.read_text(encoding="utf-8", errors="replace")
        reply = json.loads(raw)
        assert reply["jsonrpc"] == "2.0"
        return reply

    async def tool(self, name, **arguments):
        reply = await self.call("tools/call", name=name, arguments=arguments)
        assert "result" in reply, reply
        result = reply["result"]
        assert result["isError"] is False, result["structuredContent"]
        return result["structuredContent"]

    async def initialize(self, name, version, capabilities):
        hello = (
            await self.call(
                "initialize",
                protocolVersion=version,
                capabilities=capabilities,
                clientInfo={"name": name, "version": "fixture"},
            )
        )["result"]
        assert hello["protocolVersion"] == version
        assert hello["serverInfo"]["name"] == "alphalattice"
        assert hello["capabilities"] == {"experimental": {}, "tools": {"listChanged": False}}
        await self.send("notifications/initialized")


@asynccontextmanager
async def _connected(command, workspace, diagnostic, **launch):
    with diagnostic.open("wb") as errors:
        async with asyncio.timeout(20):
            process = await asyncio.create_subprocess_exec(
                *command,
                *(["--workspace", str(workspace)] if workspace is not None else []),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=errors,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                **launch,
            )
        try:
            yield _Wire(process, diagnostic)
            assert process.stdin is not None and process.stdout is not None
            process.stdin.close()
            async with asyncio.timeout(20):
                assert await process.stdout.readline() == b""
                assert await process.wait() == 0
        finally:
            if process.returncode is None:
                with suppress(ProcessLookupError):
                    process.kill()
                await asyncio.wait_for(process.wait(), timeout=20)


async def _read_workspace(wire, live):
    tools = (await wire.call("tools/list"))["result"]["tools"]
    assert {tool["name"] for tool in tools} == _TOOLS
    assert all(tool["inputSchema"]["additionalProperties"] is False for tool in tools)
    malformed = await wire.call("tools/call", name="task_status", arguments={})
    assert malformed["error"]["code"] == -32602
    cursor = await wire.call("tools/call", name="recent_activity", arguments={"after": "a" * 257})
    assert cursor["error"]["code"] == -32602
    assert (await wire.call("resources/list"))["error"]["code"] == -32601

    overview = (await wire.call("tools/call", name="workspace_overview"))["result"]
    assert overview["isError"] is False
    details = overview["structuredContent"]
    assert details["workspace_id"] == live.workspace_id
    assert details["caller"] == "EXTERNAL_AUTOMATION"
    assert json.loads(overview["content"][0]["text"]) == details

    assert live.dispatcher.suspend_when_idle(0, live._suspend_workspace, live._reopen_workspace)
    recent = (await wire.call("tools/call", name="recent_activity", arguments={"limit": 1}))[
        "result"
    ]
    assert recent["isError"] is False
    refusal = (
        await wire.call("tools/call", name="task_status", arguments={"task_id": str(UUID(int=1))})
    )["result"]
    assert refusal["isError"] is True
    reason = refusal["structuredContent"]
    assert reason["failure_code"] == "task_control.task_not_found"
    assert reason["next_action"] == "DISCOVER_TASK_IN_CURRENT_WORKSPACE"
    assert reason["next_requests"]["tasks"] == {"operation": "TASKS"}

    ambiguous = "12345678-abc"
    candidates = [f"{ambiguous}{suffix}-4123-8123-000000000000" for suffix in ("1", "2")]
    ledger = live.workspace / "runtime" / REFERENCE_LEDGER_NAME
    ledger.write_text("\n".join(candidates) + "\n", encoding="utf-8")
    refusal = (await wire.call("tools/call", name="task_status", arguments={"task_id": ambiguous}))[
        "result"
    ]
    assert refusal["isError"]
    reason = refusal["structuredContent"]
    assert reason["failure_code"] == "local_client.short_reference_ambiguous"
    assert reason["short_reference"] == {
        "field": "task_id",
        "value": ambiguous,
        "candidates": candidates,
    }


async def _task_controls(wire, live, monkeypatch, reconnect):
    loop = asyncio.get_running_loop()
    queued_wait, running_wait = asyncio.Event(), asyncio.Event()
    release_queue, release_stage = Event(), Event()
    registry = live.session.task_control_registry
    execute = PortfolioRunCommand.execute
    start_next = registry.start_next
    subscribe = type(EVENTS).subscribed
    task_subject = None

    def held(command, task_id):
        assert release_queue.wait(60), "the wire holder did not release the queued Task"
        return execute(command, task_id)

    def started(**kwargs):
        running = start_next(**kwargs)
        if running is not None:
            assert release_stage.wait(60), "the wire holder did not release the running stage"
        return running

    @contextmanager
    def watch(bus, *subjects):
        with subscribe(bus, *subjects) as subscription:
            if task_subject is not None and subjects == (task_subject,):
                record = registry.task(UUID(task_subject[1]))
                waiting = queued_wait if record.lifecycle.value == "QUEUED" else running_wait
                loop.call_soon_threadsafe(waiting.set)
            yield subscription

    async def admit(spec):
        nonlocal task_subject
        answer = await wire.tool("start_portfolio_run", spec=spec)
        assert answer["disposition"] == "ADMITTED", answer
        task_id = UUID(answer["task_id"])
        assert registry.task(task_id).lifecycle.value == "QUEUED"
        task_subject = ("task", str(task_id))
        return {"task_id": str(task_id)}

    async def follow(task, number, **metadata):
        await wire.send(
            "tools/call",
            number=number,
            params={"name": "wait_task", "arguments": {**task, "deadline_seconds": 60}, **metadata},
        )

    with monkeypatch.context() as patched:
        patched.setattr(PortfolioRunCommand, "execute", held)
        patched.setattr(registry, "start_next", started)
        patched.setattr(type(EVENTS), "subscribed", watch)
        try:
            task = await admit({})
            async with asyncio.timeout(3):
                waited = await wire.tool("wait_task", **task, deadline_seconds=3)
            assert waited["task_id"] == task["task_id"] and waited["lifecycle"] == "QUEUED"

            queued_wait.clear()
            await follow(task, 100, _meta={"progressToken": "portfolio"})
            for stage, (waiting, barrier) in enumerate(
                ((queued_wait, release_queue), (running_wait, release_stage))
            ):
                await asyncio.wait_for(waiting.wait(), timeout=8)
                barrier.set()
                progress = await wire.receive()
                assert progress.get("method") == "notifications/progress", (stage, progress)
                assert progress["params"]["progressToken"] == "portfolio"
                assert progress["params"]["progress"] == stage
                assert progress["params"]["total"] == 1
            reply = await wire.receive()
            assert reply["id"] == 100
            assert reply["result"]["structuredContent"]["lifecycle"] == "SUCCEEDED"

            release_queue.clear()
            held_task = await admit({"cost_bps_per_side": "13"})
            assert held_task != task
            queued_wait.clear()
            await follow(held_task, 101)
            await asyncio.wait_for(queued_wait.wait(), timeout=8)
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(wire.receive(), timeout=0.1)
            await wire.send(
                "notifications/cancelled", params={"requestId": 101, "reason": "Tool timeout"}
            )
            cancelled_call = await wire.receive()
            assert cancelled_call["id"] == 101 and "error" in cancelled_call, cancelled_call
            still_queued = await wire.tool("task_status", **held_task)
            assert still_queued["task_id"] == held_task["task_id"]
            assert still_queued["lifecycle"] == "QUEUED"

            queued_wait.clear()
            await follow(held_task, 102)
            await asyncio.wait_for(queued_wait.wait(), timeout=8)
            wire.process.stdin.close()
            assert await asyncio.wait_for(wire.process.wait(), timeout=4) == 0

            async with reconnect() as resumed:
                await resumed.initialize("codex", "2025-11-25", {})
                ongoing = await resumed.tool("task_status", **held_task)
                assert ongoing["task_id"] == held_task["task_id"]
                assert ongoing["lifecycle"] == "QUEUED"
                assert (await resumed.tool("cancel_task", **held_task))["cancel_requested"] is True
                release_queue.set()
                await asyncio.to_thread(live.dispatcher.drain_for_tests)
                assert (await resumed.tool("task_status", **held_task))["lifecycle"] == "CANCELLED"
                await _end_pending_read(resumed, live, patched)
                return held_task
        finally:
            release_queue.set()
            release_stage.set()
            await asyncio.to_thread(live.dispatcher.drain_for_tests)


async def _end_pending_read(wire, live, monkeypatch):
    application = live.web.application
    dispatch = application.dispatch
    loop = asyncio.get_running_loop()
    entered = asyncio.Event()
    release = Event()

    def pending(route, body):
        if body and json.loads(body).get("operation") == "WORKSPACE_SHOW":
            loop.call_soon_threadsafe(entered.set)
            release.wait(20)
        return dispatch(route, body)

    with monkeypatch.context() as patched:
        patched.setattr(application, "dispatch", pending)
        try:
            await wire.send("tools/call", number=100, params={"name": "workspace_overview"})
            await asyncio.wait_for(entered.wait(), timeout=8)
            wire.process.stdin.close()
            assert await asyncio.wait_for(wire.process.wait(), timeout=4) == 0
        finally:
            release.set()


@pytest.mark.proves("local_application.mcp_stdio_reaches_the_workspace_door")
def test_mcp_stdio_speaks_only_protocol_through_workspace_reads(live, tmp_path, monkeypatch):
    project = tmp_path / "agent-project"
    binding = project / ".codex" / BINDING_NAME
    binding.parent.mkdir(parents=True)
    session = "mcp-wire-owner"

    def bind(workspace):
        binding.write_text(
            json.dumps({"session_id": session, "workspace": str(workspace), "roles": ["research"]}),
            encoding="utf-8",
        )

    bind(live.workspace)
    env = dict(os.environ)
    env.pop(DATA_ROOT_ENV, None)
    env.pop("CLAUDE_CODE_SESSION_ID", None)
    env["CODEX_THREAD_ID"] = session
    active = live.workspace_manifest.model_copy(update={"data_root": str(data_root())})
    (live.workspace / RESEARCH_WORKSPACE_MANIFEST_NAME).write_text(
        active.model_dump_json(), encoding="utf-8"
    )
    other = tmp_path / "other-workspace"
    other.mkdir()
    missing_root = str(tmp_path / "missing-root")
    missing = other / RESEARCH_WORKSPACE_MANIFEST_NAME
    missing.write_text(
        live.workspace_manifest.research_only(
            "qa-mcp-other", data_root=missing_root
        ).model_dump_json(),
        encoding="utf-8",
    )
    manifest_bytes = missing.read_bytes()

    async def replay():
        scripts = Path(sysconfig.get_path("scripts"))
        name = "alphalattice-mcp.exe" if sys.platform == "win32" else "alphalattice-mcp"

        def reconnect():
            return _connected(
                [str(scripts / name)], None, tmp_path / "reconnected.log", cwd=project, env=env
            )

        async with _connected(
            [str(scripts / name)], None, tmp_path / "installed.log", cwd=project, env=env
        ) as wire:
            await wire.initialize("codex", "2025-11-25", {})
            await _read_workspace(wire, live)
            bind(other)
            refused = (await wire.call("tools/call", name="workspace_overview"))["result"]
            assert refused["isError"]
            assert (
                refused["structuredContent"]["failure_code"]
                == "research_workspace.data_root_missing"
            )
            assert refused["structuredContent"]["recorded_data_root"] == missing_root
            assert missing_root in refused["structuredContent"]["detail"]
            assert missing.read_bytes() == manifest_bytes
            bind(live.workspace)
            previous = live.host_instance
            live.stop()
            successor = type(live)(
                workspace=live.workspace,
                workspace_manifest=live.workspace_manifest,
                resolver=live.resolver,
            )
            successor.start()
            try:
                assert successor.host_instance != previous
                reattached = (await wire.call("tools/call", name="workspace_overview"))["result"]
                assert reattached["isError"] is False
                held_task = await _task_controls(wire, successor, monkeypatch, reconnect)
            finally:
                successor.stop()

        diagnostic = tmp_path / "noisy.log"
        async with _connected(
            [sys.executable, "-B", "-c", _NOISY_IMPORT], live.workspace, diagnostic
        ) as wire:
            await wire.initialize("claude-code", "2025-06-18", {"roots": {"listChanged": True}})
            tools = (await wire.call("tools/list"))["result"]["tools"]
            assert {tool["name"] for tool in tools} == _TOOLS
            async with asyncio.timeout(3):
                cold = await wire.call(
                    "tools/call",
                    name="wait_task",
                    arguments={**held_task, "deadline_seconds": 3},
                )
            assert cold.get("result", {}).get("structuredContent", {}).get("failure_code") == (
                "local_client.service_not_running"
            ), cold
        said = diagnostic.read_text(encoding="utf-8", errors="replace")
        assert "application import diagnostic" in said
        assert "descriptor import diagnostic" in said
        assert "teardown diagnostic" in said

    asyncio.run(replay())
