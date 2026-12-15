"""Wire proof for the installed stdio entry and the workspace operation Door."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
import sysconfig
from contextlib import asynccontextmanager, contextmanager, suppress
from contextvars import ContextVar
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from threading import Event
from time import monotonic
from uuid import UUID, uuid4

import pytest
from mcp.types import CONNECTION_CLOSED

from alphalattice.capabilities.domain_contracts.project_layout import (
    RESEARCH_WORKSPACE_MANIFEST_NAME,
)
from alphalattice.control.product_host.composition import committee, mcp_entry
from alphalattice.control.product_host.composition.portfolio_research_operations import (
    PortfolioRunCommand,
)
from alphalattice.interface.local_application import mcp_stdio
from alphalattice.interface.local_application.cli_contract import (
    BUNDLE_WORKSPACE,
    command_table,
)
from alphalattice.interface.local_application.client import (
    REFERENCE_LEDGER_NAME,
    LocalResearchClient,
)
from alphalattice.interface.local_application.mcp_stdio import (
    CONNECTION_WIDTH,
    ConnectionGrant,
    tool_request,
)
from alphalattice.interface.local_application.native_bridge import BINDING_NAME
from alphalattice.interface.local_application.operations import tool_name
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest as Request,
)
from alphalattice.kernel.config import DATA_ROOT_ENV, data_root
from alphalattice.kernel.execution import EVENTS, execution_port
from tests._support.committee_fixtures import committee_readback
from tests._support.identity_fixtures import fixture_digest
from tests.portfolio_strategy_lab.goal_support import DECLARATION
from tests.portfolio_strategy_lab.host_requests import _json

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

ROOT = Path(__file__).resolve().parents[3]
_JOURNEY = command_table()["journey"]
_TOOLS = {
    tool_name(line) for line, ops in command_table()["commands"].items() if set(ops) & set(_JOURNEY)
} | {"wait_task", "resolve_data_issue"}
"""The registry's journey, each operation's command as a tool, and the two composed tools every
client is offered; a Windows Codex client is also offered `serve_workspace`."""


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

    async def close_pending(self, requests):
        self.process.stdin.close()
        expected = set(requests)
        async with asyncio.timeout(4):
            for _ in requests:
                reply = await self.receive()
                expected.remove(reply["id"])
                assert reply["error"] == {
                    "code": CONNECTION_CLOSED,
                    "message": "Connection closed",
                }
            assert not expected
            assert await self.process.wait() == 0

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
        assert hello["capabilities"] == {
            "experimental": {},
            "tools": {"listChanged": False},
            "resources": {"subscribe": False, "listChanged": False},
        }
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
    # The wire is a Codex client's: only on Windows does it run turns in a sandbox the Host
    # must not share, and only there is it offered the start.
    assert {tool["name"] for tool in tools} == _TOOLS | (
        {"serve_workspace"} if os.name == "nt" else set()
    )
    assert all(tool["inputSchema"]["additionalProperties"] is False for tool in tools)
    assert {tool["name"] for tool in tools if tool.get("annotations", {}).get("readOnlyHint")} == {
        "wait_task"
    }
    malformed = await wire.call("tools/call", name="task_show", arguments={})
    assert malformed["error"]["code"] == -32602
    cursor = await wire.call("tools/call", name="activity_list", arguments={"after": "a" * 257})
    assert cursor["error"]["code"] == -32602
    assert (await wire.call("resources/list"))["result"]["resources"] == []

    overview = (await wire.call("tools/call", name="workspace_show"))["result"]
    assert overview["isError"] is False
    details = overview["structuredContent"]
    assert details["workspace_id"] == live.workspace_id
    assert details["caller"] == "EXTERNAL_AUTOMATION"
    assert json.loads(overview["content"][0]["text"]) == details

    assert live.dispatcher.suspend_when_idle(0, live._suspend_workspace, live._reopen_workspace)
    recent = (await wire.call("tools/call", name="activity_list", arguments={"limit": 1}))["result"]
    assert recent["isError"] is False
    refusal = (
        await wire.call("tools/call", name="task_show", arguments={"task_id": str(UUID(int=1))})
    )["result"]
    assert refusal["isError"] is True
    reason = refusal["structuredContent"]
    assert reason["failure_code"] == "task_control.task_not_found"
    assert reason["next_action"] == "DISCOVER_TASK_IN_CURRENT_WORKSPACE"
    assert reason["next_requests"]["tasks"] == {"operation": "TASKS"}
    # A journey tool sends its own operation and answers the owner's refusal with its words.
    unknown = {"road_id": str(UUID(int=9))}
    road = (await wire.call("tools/call", name="road_run", arguments=unknown))["result"]
    assert road["isError"] is True, road
    assert road["structuredContent"]["failure_code"] == "road.unknown", road
    assert road["structuredContent"]["next_action"] == "PROPOSE_A_REGISTERED_ROAD", road

    ambiguous = "12345678-abc"
    candidates = [f"{ambiguous}{suffix}-4123-8123-000000000000" for suffix in ("1", "2")]
    ledger = live.workspace / "runtime" / REFERENCE_LEDGER_NAME
    ledger.write_text("\n".join(candidates) + "\n", encoding="utf-8")
    refusal = (await wire.call("tools/call", name="task_show", arguments={"task_id": ambiguous}))[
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
        answer = await wire.tool("strategy_book_run", spec=spec)
        assert answer["disposition"] == "ADMITTED", answer
        task_id = UUID(answer["task_id"])
        assert registry.task(task_id).lifecycle.value == "QUEUED"
        task_subject = ("task", str(task_id))
        return {"task_id": str(task_id)}

    async def follow(task, number, **metadata):
        await wire.send(
            "tools/call",
            number=number,
            params={
                "name": "wait_task",
                "arguments": {**task, "deadline_seconds": 540},
                **metadata,
            },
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
            # SDK v2 sends no reply to the cancelled request. The next call reads the same Task.
            still_queued = await wire.tool("task_show", **held_task)
            assert still_queued["task_id"] == held_task["task_id"]
            assert still_queued["lifecycle"] == "QUEUED"

            # Every observer can reach the Host before the first read's timeout only if the
            # cancelled MCP exchange released its place.
            observers = range(102, 102 + CONNECTION_WIDTH)
            async with asyncio.timeout(8):
                for number in observers:
                    queued_wait.clear()
                    await follow(held_task, number)
                    await queued_wait.wait()
            await wire.close_pending(observers)

            async with reconnect() as resumed:
                await resumed.initialize("codex", "2025-11-25", {})
                ongoing = await resumed.tool("task_show", **held_task)
                assert ongoing["task_id"] == held_task["task_id"]
                assert ongoing["lifecycle"] == "QUEUED"
                assert (await resumed.tool("task_cancel", **held_task))["cancel_requested"] is True
                release_queue.set()
                await asyncio.to_thread(live.dispatcher.drain_for_tests)
                assert (await resumed.tool("task_show", **held_task))["lifecycle"] == "CANCELLED"
                await _end_pending_read(resumed, live, patched)
                return held_task
        finally:
            release_queue.set()
            release_stage.set()
            await asyncio.to_thread(live.dispatcher.drain_for_tests)


def _prepared_issue(live):
    from alphalattice.control.product_host.composition.research_workspace import (
        read_research_workspace_manifest,
    )
    from alphalattice.control.product_host.data_preparation.application import (
        WorkspacePreparationPlan,
    )
    from alphalattice.control.product_host.maintenance.data_update import (
        installed_data_update_binding,
    )
    from alphalattice.control.task_control.contracts import (
        ResearchGoal,
        ResearchPlan,
        TaskExecutionCompatibility,
        TaskInputEnvelope,
    )
    from alphalattice.foundation.feature_engine.inputs.gateway import (
        FeatureInputGateway,
        FeatureInputGovernanceService,
    )
    from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
    from tests.feature_input_gateway.gateway_support import (
        _evidence,
        _manifest,
        _panel_impact,
        _sectors,
        _temporal,
        mark_building,
    )
    from tests.workspace_task_runner.task_control_support import work_item

    now = live.dispatcher.clock()
    session = live.session
    preparation = WorkspacePreparationPlan.create(
        workspace_manifest=read_research_workspace_manifest(live.workspace),
        binding=installed_data_update_binding(live.workspace),
        target_session=now.date(),
        planned_at=now,
        implementation_hash=fixture_digest("retained-preparation"),
    )
    envelope = TaskInputEnvelope.create(
        task_kind="workspace_preparation",
        input_schema_id="workspace-preparation-input",
        payload={"caller": "HUMAN", "plan": preparation.model_dump(mode="json")},
    )
    goal = ResearchGoal.create(
        goal_kind="PREPARE_RESEARCH_WORKSPACE",
        input_hash=envelope.input_hash,
        deliverable_kind="FactorInputBundle",
        summary="Prepare workspace inputs.",
    )
    work = work_item("prepare_feature_inputs")
    plan = ResearchPlan.create(
        goal_hash=goal.goal_hash,
        workflow_definition_hash=fixture_digest("preparation-workflow"),
        verifier_catalog_hash=fixture_digest("preparation-verifiers"),
        work_items=(work,),
    )
    registry = session.task_control_registry
    task = registry.admit(input_envelope=envelope, goal=goal, plan=plan, observed_at=now).record
    started = registry.start_next(
        compatibility=TaskExecutionCompatibility.create(
            task_contract_hash=fixture_digest("preparation-contract"),
            workflow_definition_hash=plan.workflow_definition_hash,
            input_schema_id=envelope.input_schema_id,
            domain_policy_hash=preparation.binding.content_hash,
            framework_identity_hash=preparation.implementation_hash,
        ),
        worker_instance_id=uuid4(),
        observed_at=now,
        expected_task_id=task.task_id,
    )
    assert started is not None
    _, execution = started
    first = {
        "task_id": task.task_id,
        "execution_id": execution.execution_id,
        "stage_id": work.stage_id,
        "observed_at": now,
    }
    registry.begin_work_item(**first)
    registry.block_work_item(**first, failure_code="data.truth_review_required")

    market = MarketDataRepository(live.workspace)
    panel = live.operations.data_issues.panel
    manifest = _manifest(30, market_profile_id="us-current-index-research")
    sectors = _sectors(manifest)
    evidence = _evidence(
        manifest, failed=set(range(26)), failure_code="data.unexplained_raw_move", extreme=True
    )
    recorded = FeatureInputGovernanceService(
        market, panel, session.mutation_gate, FeatureInputGateway()
    ).assess_and_record(
        candidate_manifest=manifest,
        evidence=tuple(
            replace(item, range_start=item.range_start + timedelta(days=index))
            for index, item in enumerate(evidence)
        ),
        sector_by_listing_id=sectors,
        temporal_boundary=_temporal(),
        panel_impact=_panel_impact(manifest, sectors),
        observed_at=now,
    )
    mark_building(market, manifest, now)
    assert len(recorded.agent_cases) == 26
    return max(recorded.agent_cases, key=lambda case: case.case_token), task, panel


async def _person_grant_roundtrip(wire, live):
    from alphalattice.control.data_platform.delegation import DataIssueDelegation

    case, task, panel = await asyncio.to_thread(_prepared_issue, live)
    option = next(o for o in case.options if o.option_id == "retain_isolated_raw_move_with_caveat")
    intent = {
        "task_id": str(task.task_id),
        "data_issue_case_token": case.case_token,
        "data_issue_evidence_hash": case.evidence_hash,
        "data_issue_option_id": option.option_id,
        "data_issue_option_hash": option.option_hash,
    }
    client = LocalResearchClient(live.workspace)
    first = client.request({"operation": "DATA_ISSUES"})
    offer = {"operation": "DATA_ISSUE_DELEGATE", **intent}
    assert offer not in first["next_requests"].values()
    later = client.request(first["next_requests"]["next_page"])
    assert offer in later["next_requests"].values()
    request = {"name": "resolve_data_issue", "arguments": intent}
    pending = (await wire.call("tools/call", **request, _meta={"clientApproval": True}))["result"]
    assert pending["isError"] is True
    body = pending["structuredContent"]
    assert body["status"] == "PENDING_APPROVAL", body
    assert body["failure_code"] == "feature_input.human_confirmation_required"
    approval = body["approval"]
    assert approval["kind"] == "PERSON_DATA_ISSUE_GRANT"
    assert "issue delegate" in approval["command"]
    assert str(live.workspace) in approval["command"]
    assert all(value in approval["command"] for value in intent.values())
    assert panel.feature_input_resolution(case.case_token) is None

    denied = client.request(offer)
    assert denied["failure_code"] == "feature_input.human_delegation_required"
    granted = _json(live, "/api/workspace/data-issues/delegate", method="POST", payload=intent)
    assert granted["status"] == "DELEGATED" and granted["effect_applied"] is False
    assert panel.feature_input_resolution(case.case_token) is None
    args = dict(granted["next_requests"]["confirm"])
    del args["operation"]
    competing = await wire.call(
        "tools/call", name="resolve_data_issue", arguments={**args, "task_id": str(uuid4())}
    )
    assert competing["error"]["code"] == -32602, competing
    assert panel.feature_input_resolution(case.case_token) is None

    foreign = DataIssueDelegation(live.workspace.parent / "other-grant-owner").issue(
        case=case,
        option=option,
        task_id=str(task.task_id),
        plan_hash=task.input.payload["plan"]["plan_hash"],
        now=live.dispatcher.clock(),
    )
    panel.record_feature_input_delegation(foreign)
    for rejected, reason in (
        (
            {**args, "data_issue_grant_hash": foreign["grant_hash"]},
            "feature_input.delegation_invalid",
        ),
        (
            {**args, "data_issue_option_hash": fixture_digest("stale")},
            "feature_input.option_changed",
        ),
    ):
        answer = (await wire.call("tools/call", name="resolve_data_issue", arguments=rejected))[
            "result"
        ]
        assert answer["isError"] is True
        assert answer["structuredContent"]["failure_code"] == reason, answer

    request = {"name": "resolve_data_issue", "arguments": args}
    for number in (110, 111):
        await wire.send("tools/call", number=number, params=request)
    replies = [await wire.receive(), await wire.receive()]
    saved = panel.feature_input_resolution(case.case_token)
    assert saved is not None
    expected = saved["receipt"]["receipt_hash"]
    assert {reply["id"] for reply in replies} == {110, 111}
    for reply in replies:
        assert reply["result"]["isError"] is False, reply
        assert reply["result"]["structuredContent"]["receipt_hash"] == expected
    assert (await wire.tool("resolve_data_issue", **args))["receipt_hash"] == expected
    assert panel.feature_input_resolution(case.case_token) == saved


async def _large_saved_result(wire, live, monkeypatch):
    client = LocalResearchClient(live.workspace)
    declaration = {**DECLARATION, "scope": "\u754c" * 3600}
    opened = client.request({"operation": "GOAL_OPEN", "goal_declaration": declaration})
    goal_id = opened["goal_id"]
    application = live.web.application
    dispatch = application.dispatch
    captured = []

    def observe(route, body):
        response = dispatch(route, body)
        if body and json.loads(body).get("operation") == "GOAL_SHOW":
            captured.append(response.body)
        return response

    with monkeypatch.context() as patched:
        patched.setattr(application, "dispatch", observe)
        summary = await wire.tool("goal_show", goal_id=goal_id)
    (expected,) = captured
    full = json.loads(expected)
    assert len(expected) > 8192 and declaration["scope"] in json.dumps(full, ensure_ascii=False)
    assert summary["representation"] == "alphalattice.mcp-result-summary.v1", summary
    assert summary["status"] == "GOAL_SHOW" == full["status"]
    assert len(json.dumps(summary, ensure_ascii=False).encode("utf-8")) <= 8192
    uri = summary["resource_uri"]
    scheme, remainder = uri.split(":", 1)
    for requested_uri in (uri, f"{scheme.upper()}:{remainder}"):
        reply = await wire.call("resources/read", uri=requested_uri)
        assert "result" in reply, reply
        (resource,) = reply["result"]["contents"]
        assert resource["uri"] == uri
        assert resource["mimeType"] == "application/json"
        assert resource["text"].encode("utf-8") == expected
    invalid = await wire.call("resources/read", uri="relative/path")
    assert invalid["error"]["code"] == -32602, invalid
    return uri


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
            await wire.send("tools/call", number=100, params={"name": "workspace_show"})
            await asyncio.wait_for(entered.wait(), timeout=8)
            await wire.close_pending((100,))
        finally:
            release.set()


def _bound(live, tmp_path):
    """An agent project bound to the live workspace, its environment, and the binding's writer."""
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
    return project, env, bind


def _installed(project, env, log):
    """The server as the plugin launches it, by name on the path of an installed tool, on a wire
    in the agent project."""
    plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    server = plugin["mcpServers"]["alphalattice"]
    path = sysconfig.get_path("scripts")
    assert shutil.which("uv", path=path) is None
    assert shutil.which("uvx", path=path) is None
    found = shutil.which(server["command"], path=path)
    assert found is not None, server
    return _connected([found, *server["args"]], None, log, cwd=project, env={**env, "PATH": path})


@pytest.mark.proves("local_application.mcp_stdio_reaches_the_workspace_door")
def test_mcp_stdio_speaks_only_protocol_through_workspace_reads(live, tmp_path, monkeypatch):
    project, env, bind = _bound(live, tmp_path)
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
        async with _installed(project, env, tmp_path / "installed.log") as wire:
            await wire.initialize("codex", "2025-11-25", {})
            await _read_workspace(wire, live)
            await _person_grant_roundtrip(wire, live)
            resource_uri = await _large_saved_result(wire, live, monkeypatch)
            # A specialist's submit is routed by its bundle, as the CLI routes it.
            bundle = tmp_path / "bundle"
            bundle.mkdir()  # its locator as the CLI writes it, beside the bundle's README
            located = json.dumps({"workspace": str(live.workspace.resolve())}) + "\n"
            (bundle / BUNDLE_WORKSPACE).write_text(located, encoding="utf-8")
            (bundle / "README.md").write_text("# Bundle\n", encoding="utf-8")
            answer = {"bundle_directory": str(bundle), "agent_answer": {}}
            (project / ".codex" / BINDING_NAME).unlink()  # no binding: the bundle names its own
            routed = await wire.call("tools/call", name="bundle_submit", arguments=answer)
            bind(other)  # a binding to another workspace is refused by name, never followed
            crossed = await wire.call("tools/call", name="bundle_submit", arguments=answer)
            codes = [r["result"]["structuredContent"]["failure_code"] for r in (routed, crossed)]
            # The Host's own answer on the bundle, then the CLI's named mismatch.
            assert codes == ["agent_bundle.not_prepared", "local_client.workspace_context_mismatch"]
            denied = await wire.call("resources/read", uri=resource_uri)
            assert denied["error"]["message"] == "local_client.workspace_mismatch"
            refused = (await wire.call("tools/call", name="workspace_show"))["result"]
            assert refused["isError"]
            assert (
                refused["structuredContent"]["failure_code"]
                == "research_workspace.data_root_missing"
            )
            assert refused["structuredContent"]["recorded_data_root"] == missing_root
            assert missing_root in refused["structuredContent"]["detail"]
            assert missing.read_bytes() == manifest_bytes
        live.stop()

        diagnostic = tmp_path / "noisy.log"
        async with _connected(
            [sys.executable, "-B", "-c", _NOISY_IMPORT], live.workspace, diagnostic
        ) as wire:
            await wire.initialize("claude-code", "2025-06-18", {"roots": {"listChanged": True}})
            tools = (await wire.call("tools/list"))["result"]["tools"]
            assert {tool["name"] for tool in tools} == _TOOLS
            stale = await wire.call("resources/read", uri=resource_uri)
            assert stale["error"]["message"] == "local_client.document_missing"
            async with asyncio.timeout(3):
                cold = await wire.call(
                    "tools/call",
                    name="wait_task",
                    arguments={"task_id": str(uuid4()), "deadline_seconds": 3},
                )
            assert cold.get("result", {}).get("structuredContent", {}).get("failure_code") == (
                "local_client.service_not_running"
            ), cold
        said = diagnostic.read_text(encoding="utf-8", errors="replace")
        assert "application import diagnostic" in said
        assert "descriptor import diagnostic" in said
        assert "teardown diagnostic" in said

    asyncio.run(replay())


@pytest.mark.proves("local_application.mcp_stdio_reaches_the_workspace_door")
def test_mcp_stdio_reattaches_a_replaced_host_and_follows_its_tasks(live, tmp_path, monkeypatch):
    project, env, _ = _bound(live, tmp_path)

    async def replay():
        def reconnect():
            return _installed(project, env, tmp_path / "reconnected.log")

        async with _installed(project, env, tmp_path / "installed.log") as wire:
            await wire.initialize("codex", "2025-11-25", {})
            assert (await wire.call("tools/call", name="workspace_show"))["result"][
                "isError"
            ] is False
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
                reattached = (await wire.call("tools/call", name="workspace_show"))["result"]
                assert reattached["isError"] is False
                await _task_controls(wire, successor, monkeypatch, reconnect)
            finally:
                successor.stop()

    asyncio.run(replay())


@pytest.mark.proves("local_application.mcp_stdio_reaches_the_workspace_door")
def test_a_committee_member_speaks_and_reads_its_floor_through_the_tools(live, tmp_path):
    project, env, _ = _bound(live, tmp_path)
    goals, now = live.operations.goals, live.operations.dispatcher.clock()
    declaration = {
        "title": "Positions",
        "objective": "Positions for a date, argued.",
        "kind": "RESEARCH",
        "criteria": [{"criterion_id": "positions", "text": "The positions stand, argued."}],
    }
    opened = goals.operate(
        Request(operation="GOAL_OPEN", goal_declaration=declaration, change_reason="The ask"),
        "EXTERNAL_AUTOMATION",
    )
    task = str(uuid4())
    floor = committee.open_floor(
        goals.store,
        UUID(opened["goal_id"]),
        committee_readback(task, now),
        {"state": "EVIDENCE_AUTHORITY_NOT_ADMITTED", "evidence_as_of": None},
        session=("codex", "mcp-wire-owner"),
        now=now,
    )
    member = {
        "update_task_id": task,
        "committee_role": "ALPHA",
        "committee_key": floor.key("ALPHA"),
    }
    stance = {"kind": "STANCE", "text": "ALPHA holds H1."}

    async def replay():
        async with _installed(project, env, tmp_path / "member.log") as wire:
            await wire.initialize("claude-code", "2025-06-18", {})
            said = await wire.tool("committee_submit", **member, committee_message=stance)
            assert said["status"] == "COMMITTEE_MESSAGE_ACCEPTED", said
            again = await wire.tool("committee_submit", **member, committee_message=stance)
            assert again["message_id"] == said["message_id"]  # a resent keyed turn is one turn
            shown = await wire.tool("committee_show", **member)
            if shown.get("representation") == "alphalattice.mcp-result-summary.v1":
                reply = await wire.call("resources/read", uri=shown["resource_uri"])
                shown = json.loads(reply["result"]["contents"][0]["text"])
            assert (shown["status"], shown["stage"]) == ("COMMITTEE_FLOOR", "STANCES"), shown
            assert shown["members"]["ALPHA"] == "IN" and shown["verdict"] is None
            assert [m["id"] for m in shown["messages"]] == [said["message_id"]]
            forged = {**member, "committee_key": floor.key("RISK")}
            refused = await wire.call("tools/call", name="committee_show", arguments=forged)
            assert refused["result"]["structuredContent"]["failure_code"].endswith(":KEY")

    asyncio.run(replay())
    kept = committee.floor_of(goals.store, task)
    assert [m["author_session"] for m in kept.messages] == ["mcp-wire-owner"]


@pytest.mark.proves("local_application.stdio_exchanges_run_on_the_connection_grant")
def test_a_full_connection_grant_still_runs_a_cancel_and_frees_a_waiting_exchange(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Long waits fill the connection's width: a cancel still runs, a waiting exchange is
    cancelled before it starts, and the waits finish once released. A wait whose Session holds
    no binding runs in the workspace this server served; a named one keeps its own."""
    work = execution_port().open_threads("mcp-stdio-holder", workers=CONNECTION_WIDTH + 1)
    release, started = Event(), []

    async def exchange() -> None:
        loop, full = asyncio.get_running_loop(), asyncio.Event()

        def long_wait(index: int) -> int:
            started.append(index)
            if len(started) == CONNECTION_WIDTH:
                loop.call_soon_threadsafe(full.set)
            release.wait(10)
            return index

        grant = ConnectionGrant(work)
        contact = ContextVar("contact", default=None)
        contact.set("connection")
        assert await grant.run(contact.get) == "connection"
        assert await grant.run(contact.get, control=True) == "connection"
        width = range(CONNECTION_WIDTH)
        waits = [asyncio.create_task(grant.run(long_wait, index)) for index in width]
        queued = asyncio.create_task(grant.run(long_wait, 99))  # one more than the width
        await asyncio.wait_for(full.wait(), 10)
        waits[0].cancel()
        with pytest.raises(asyncio.CancelledError):
            await waits[0]
        # Cancelling a caller leaves its blocking worker occupied until it returns.
        assert await asyncio.wait_for(grant.run(str, "CANCEL", control=True), 5) == "CANCEL"
        queued.cancel()
        with suppress(asyncio.CancelledError):
            await queued
        control_started = asyncio.Event()
        control_submitted = asyncio.Event()
        cancellation_delivered = asyncio.Event()
        disconnected = Event()

        def active_control() -> int:
            loop.call_soon_threadsafe(control_started.set)
            return long_wait(100)

        async def queued_control() -> int:
            loop.call_soon(control_submitted.set)
            return await grant.run(long_wait, 101, control=True, disconnect=disconnected.set)

        running = asyncio.create_task(grant.run(active_control, control=True))
        await asyncio.wait_for(control_started.wait(), 5)
        pending = asyncio.create_task(queued_control())
        try:
            await control_submitted.wait()
            pending.cancel()
            loop.call_soon(cancellation_delivered.set)
            await cancellation_delivered.wait()
            assert not disconnected.is_set(), "a queued control must never start or disconnect"
            with pytest.raises(asyncio.CancelledError):
                await pending
        finally:
            release.set()
        assert await asyncio.wait_for(running, 5) == 100
        assert await asyncio.wait_for(asyncio.gather(*waits[1:]), 10) == list(width)[1:]

    try:
        asyncio.run(exchange())
    finally:
        release.set()
        work.close()
    assert {99, 101}.isdisjoint(started), "a cancelled exchange never took a worker"

    # A serve's workspace is a bounded wait's fallback only where its Session holds no binding (a
    # Codex turn's sandbox keeps it from binding, and the 12-14 Luna lead's waits were refused
    # unbound); a named workspace, as a binding, stays the one the wait goes to.
    for name in ("CODEX_THREAD_ID", "CLAUDE_CODE_SESSION_ID", "CLAUDECODE"):
        monkeypatch.delenv(name, raising=False)
    served, named, reached = tmp_path / "served", tmp_path / "named", []

    class Reached(Exception):
        """The workspace an exchange opened its Host contact in; no Host serves here."""

    @contextmanager
    def bind(chosen: Path):
        reached.append(chosen)
        raise Reached
        yield

    wait = tool_request("wait_task", {"task_id": str(uuid4()), "deadline_seconds": 5})
    for chosen in (None, named):
        with pytest.raises(Reached):
            mcp_stdio._request(chosen, bind, wait, deadline=monotonic() + 5, served=served)
    assert reached == [served, named]
