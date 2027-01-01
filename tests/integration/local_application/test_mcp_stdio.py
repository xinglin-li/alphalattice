"""Wire proof for the installed stdio entry and the workspace operation Door."""

from __future__ import annotations

import asyncio
import io
import json
import os
import shutil
import subprocess
import sys
import sysconfig
from collections.abc import Callable
from contextlib import asynccontextmanager, contextmanager, nullcontext, suppress
from contextvars import ContextVar
from dataclasses import fields, replace
from datetime import timedelta
from functools import partial
from http import HTTPStatus
from pathlib import Path
from threading import Event
from time import monotonic
from types import SimpleNamespace
from typing import Any, Final
from unittest.mock import Mock
from uuid import UUID, uuid4

import psutil
import pytest
from mcp import Client
from mcp.types import CONNECTION_CLOSED
from scripts.release import install_smoke, release_boot

from alphalattice.capabilities.domain_contracts.environment import package_versions
from alphalattice.capabilities.domain_contracts.project_layout import (
    RESEARCH_WORKSPACE_MANIFEST_NAME,
    RESEARCH_WORKSPACE_RECORD,
    question_home,
    record_research_workspace,
)
from alphalattice.capabilities.domain_contracts.telemetry_names import EVENT_ARTIFACT_VERIFIED
from alphalattice.control.product_host.composition import committee, mcp_entry
from alphalattice.control.product_host.composition.entry import run_line
from alphalattice.control.product_host.composition.evidence_road import EVIDENCE_REVIEW
from alphalattice.control.product_host.composition.first_use_road import first_use_again
from alphalattice.control.product_host.composition.portfolio_operations_core import (
    ArtifactReference,
)
from alphalattice.control.product_host.composition.portfolio_research_operations import (
    PortfolioRunCommand,
)
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceManifest,
    create_research_workspace_manifest,
)
from alphalattice.control.task_control.contracts import TaskLifecycle
from alphalattice.foundation.data_layer import history
from alphalattice.interface.local_application import (
    cli,
    cli_invocation,
    lead_steps,
    mcp_stdio,
    native_bridge,
    plain_agents,
    stands_here,
    thin_cli,
    tool_lines,
)
from alphalattice.interface.local_application.answer_heads import PRINT_BYTES
from alphalattice.interface.local_application.cli_contract import (
    BUNDLE_WORKSPACE,
    DELIVERY_LOST,
    READ_OPERATIONS,
    REQUEST_PROVENANCE,
    RequestProvenance,
    worded,
)
from alphalattice.interface.local_application.client import (
    REFERENCE_LEDGER_NAME,
    LocalResearchClient,
    LocalResearchClientError,
    saved_answer_json,
)
from alphalattice.interface.local_application.command_cards import command_card
from alphalattice.interface.local_application.goals import (
    DAILY_NETWORK_ASK,
    FIRST_USE_HOURS,
    Goal,
    GoalCompletion,
    GoalSession,
    GoalSubmission,
    relayed_decision,
    target_sessions,
    whole_answers,
)
from alphalattice.interface.local_application.host_lookup import question_workspace
from alphalattice.interface.local_application.mcp_stdio import (
    CONNECTION_WIDTH,
    ConnectionGrant,
    tool_request,
)
from alphalattice.interface.local_application.native_bridge import (
    BINDING_NAME,
    PROJECT_BINDING_FOLDER,
    NativeResearchBinding,
)
from alphalattice.interface.local_application.native_setup import bind_session, declare_project
from alphalattice.interface.local_application.native_usage import native_configuration
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest as Request,
)
from alphalattice.interface.local_application.questions import person_question
from alphalattice.interface.local_application.search_docs import NAMED_BYTES
from alphalattice.interface.local_application.tool_forms import FormRefused
from alphalattice.interface.local_application.web import LocalWebResponse
from alphalattice.kernel.config import DATA_ROOT_ENV, data_root
from alphalattice.kernel.execution import EVENTS, execution_port
from tests._support.committee_fixtures import committee_readback
from tests._support.identity_fixtures import fixture_digest
from tests.portfolio_strategy_lab.goal_support import DECLARATION
from tests.portfolio_strategy_lab.host_requests import _json
from tests.workspace_maintenance.registries import market_on_log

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
_TOOLS = {
    *("search_docs", "read", "run", "wait_task", "serve_workspace", "workspace_show", "data_ask"),
    *("look", "compare", "relate", "foretell", "goal_show", "research_update_show"),
    *("bundle_submit", "committee_submit"),
}
"""What every app is offered."""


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


async def _told_once_to_each_agent(wire, told):
    """What stands here is in the first answer that reaches an agent, whoever of its app asked
    before it, and in every answer where the app names no agent."""
    asks = {"name": "search_docs"}
    asks["arguments"] = {"sentence": "How much could I lose with these positions?"}

    async def facts(**call):
        answer = (await wire.call("tools/call", **asks, **call))["result"]["structuredContent"]
        assert answer["found"] == told["found"]
        return {*answer} & {*stands_here.STANDS}

    assert {*told} > {*stands_here.STANDS} == await facts()  # neither says whose it is
    helper, parent = ({"_meta": {"threadId": one}} for one in ("helper-thread", "parent-thread"))
    assert [len(await facts(**one)) for one in (helper, parent, helper, parent)] == [3, 3, 0, 0]
    both = {"_meta": {"threadId": "two-at-once"}}
    for number in (9101, 9102):
        await wire.send("tools/call", number=number, params=asks | both)
    answers = [(await wire.receive())["result"]["structuredContent"] for _ in range(2)]
    assert sorted(len({*one} & stands_here.STANDS) for one in answers) == [0, 3]
    late = {"_meta": {"threadId": "late-thread"}}
    await wire.send("tools/call", number=9001, params=asks | late)
    await wire.send("notifications/cancelled", params={"requestId": 9001})
    assert len(await facts(**late)) == 3  # its first answer never came


async def _read_workspace(wire, live):
    tools = (await wire.call("tools/list"))["result"]["tools"]
    assert {tool["name"] for tool in tools} == _TOOLS
    changing = {"run", "wait_task", "serve_workspace", "foretell"}  # what adds or changes
    changing |= {"bundle_submit", "committee_submit"}
    read_only = {t["name"] for t in tools if t.get("annotations", {}).get("readOnlyHint")}
    assert read_only == _TOOLS - changing
    hints = {tool["name"]: tool.get("annotations", {}) for tool in tools}
    assert not any(hint.get("openWorldHint") for hint in hints.values())
    # Codex, whose terminal runs the same command unasked, is told that `run` adds alone.
    assert [hints["run"][one] for one in ("readOnlyHint", "destructiveHint")] == [False, False]
    told = await wire.tool("search_docs", sentence="How much could I lose with these positions?")
    assert "portfolio" in [one.get("family") for one in told["found"]]
    await _told_once_to_each_agent(wire, told)
    longest = {"sentence": "first-use prepare"}  # the card with the most to say, by its bare name
    named = (await wire.call("tools/call", name="search_docs", arguments=longest))["result"]
    assert len(named["content"][0]["text"].encode()) <= NAMED_BYTES
    malformed = (await wire.call("tools/call", name="task_show", arguments={}))["result"]
    assert malformed["isError"] and malformed["structuredContent"]["fields"] == ["task_id"]
    cursor = await wire.call("tools/call", name="activity_list", arguments={"after": "a" * 257})
    assert "256 characters" in cursor["result"]["structuredContent"]["detail"]
    unknown = await wire.call("tools/call", name="no_tool", arguments={})
    assert unknown["error"]["code"] == -32602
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
    listing = {"server": "alphalattice", "name": "read", "arguments": {"command": "task list"}}
    assert reason["next_requests"]["tasks"] == {"mcp_tool": listing}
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
            # Its call ended first: the same Task's wait is offered, and starts nothing.
            assert waited["workspace"] == str(live.workspace)
            onward = waited["next_requests"]["wait"]["mcp_tool"]
            assert onward["name"] == "wait_task" and task.items() <= onward["arguments"].items()
            admitted = len(registry.tasks())
            again = await wire.tool("wait_task", **{**onward["arguments"], "deadline_seconds": 3})
            assert again["task_id"] == task["task_id"] and len(registry.tasks()) == admitted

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
            # The waits fill the connection's width; what stops work, asked by its command's words,
            # is answered all the same.
            stop = {"command": "road cancel", "fields": {"road_id": str(uuid4())}}
            async with asyncio.timeout(8):
                stopped = await wire.call("tools/call", name="run", arguments=stop)
            assert stopped["result"]["structuredContent"]["failure_code"], stopped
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
    # A book holds the company, so the choice is the person's; any other the agent makes itself.
    live.operations.data_issues.held_listings = lambda: case.listing_ids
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
    assert competing["result"]["isError"], competing
    refused = competing["result"]["structuredContent"]
    assert refused["failure_code"] == "local_client.call_invalid", refused
    assert panel.feature_input_resolution(case.case_token) is None

    other = live.workspace.parent / "other-grant-owner"
    market_on_log(other)
    foreign = DataIssueDelegation(other).issue(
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
    # The server cuts it to the head its command prints, each other part named by its path.
    assert len(json.dumps(summary)) <= PRINT_BYTES and "record" in summary["omitted_sections"]
    uri = summary["resource_uri"]
    scheme, remainder = uri.split(":", 1)
    for requested_uri in (uri, f"{scheme.upper()}:{remainder}"):
        reply = await wire.call("resources/read", uri=requested_uri)
        assert "result" in reply, reply
        (resource,) = reply["result"]["contents"]
        assert resource["uri"] == uri
        assert resource["mimeType"] == "application/json"
        assert resource["text"].encode("utf-8") == saved_answer_json(full)
    # A part the head left out is read by a call too, for an app that reads no resource.
    part = {"command": "answer show", "fields": {"file": uri, "section": "record"}}
    shown = await wire.tool("read", **part)
    assert json.loads(json.dumps(shown["data"]["value"])) == full["record"], shown
    elsewhere = {**part, "fields": {"file": str(live.workspace / "kept.json")}}
    refused = (await wire.call("tools/call", name="read", arguments=elsewhere))["result"]
    assert refused["structuredContent"]["failure_code"] == "local_client.terminal_only"
    gone = {**part, "fields": {"file": f"{uri}0"}}
    refused = (await wire.call("tools/call", name="read", arguments=gone))["result"]
    assert refused["structuredContent"]["failure_code"] == "local_client.document_missing"

    # A date's report reaches the person through a tool as through the command: a page of its own.
    page = "<!doctype html><p>" + "held " * 3000 + "</p>"
    delivered = {"status": "RESEARCH_DELIVERY_EXPORTED", "html": page}
    delivered["summary"] = {"entry_session": "2026-10-09"}

    def deliver(route, body):
        if body and json.loads(body).get("operation") == "EXPERIMENT_DELIVERY_EXPORT":
            return LocalWebResponse(HTTPStatus.OK, json.dumps(delivered).encode(), "text/json")
        return dispatch(route, body)

    chosen = {"update_task_id": str(uuid4()), "update_publication_hash": fixture_digest("a")}
    with monkeypatch.context() as patched:
        patched.setattr(application, "dispatch", deliver)
        told = await wire.tool("book_export", **chosen, position_basis="CONDITIONAL_ESTIMATE")
    saved = live.workspace / "output" / "report-2026-10-09.html"
    assert told["report_page"]["file"] == str(saved.resolve()), told
    assert saved.read_text("utf-8") == page and "full path" in told["report_page"]["detail"]
    invalid = await wire.call("resources/read", uri="relative/path")
    assert invalid["error"]["code"] == -32602, invalid
    return uri, goal_id


def _offers(answer):
    """Every call an answer offers with nothing left to give, wherever in it the call stands."""
    if isinstance(answer, list):
        return [one for part in answer for one in _offers(part)]
    if not isinstance(answer, dict):
        return []
    if "mcp_tool" in answer:
        return [] if "to_give" in answer else [answer]
    return [one for part in answer.values() for one in _offers(part)]


async def _elsewhere(wire, live, goal_id):
    """From a connection bound to another workspace: a call that names its own reads, waits and
    opens its saved answer there, and one that names none does not."""
    here = {"workspace": str(live.workspace)}

    async def said(name, **arguments):
        turn = {"threadId": "reader-thread"}
        reply = await wire.call("tools/call", name=name, arguments=arguments, _meta=turn)
        return reply["result"]["structuredContent"]

    kept = await said("read", command="goal show", fields={"goal_id": goal_id}, **here)
    assert "resource_uri" in kept, kept
    opened = await wire.call("resources/read", uri=kept["resource_uri"])
    assert goal_id in opened["result"]["contents"][0]["text"]  # by its address alone
    part = {"command": "answer show", "fields": {"file": kept["resource_uri"], "section": "data"}}
    assert goal_id in json.dumps(await said("read", **part, **here))
    part["fields"]["section"] = "next_requests"
    answer = await said("read", **part)  # by its address alone it goes on where it was read
    offers = [one["mcp_tool"] for one in _offers(answer)]
    named = {one["arguments"].get("workspace") for one in offers if one["name"] in ("read", "run")}
    assert named == {str(live.workspace)}, answer
    first = next(one for one in offers if one["name"] == "read")
    assert goal_id in json.dumps(await said("read", **first["arguments"]))
    waits = {"deadline_seconds": 3}
    steps = {"step": {"command": "strategy-book controls", "package": "NONE"}, **waits}
    for arguments, there in (
        ({"task_id": str(uuid4()), **waits}, "task_control.task_not_found"),
        (steps, "goal.lead_step_not_covered"),
    ):
        told = await said("wait_task", **arguments, **here)
        assert told["failure_code"] == there, told
        told = await said("wait_task", **arguments)
        assert told["failure_code"] == "research_workspace.data_root_missing", told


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


@pytest.mark.proves("local_application.mcp_stdio_reaches_the_workspace_door")
def test_research_update_answer_names_its_issuing_connection(live, tmp_path, monkeypatch):
    project, env, _bind = _bound(live, tmp_path)
    binding = project / ".codex" / BINDING_NAME
    record = json.loads(binding.read_text(encoding="utf-8"))
    binding.write_text(json.dumps({**record, "host": "claude-code"}), encoding="utf-8")
    env["CLAUDE_CODE_SESSION_ID"] = env.pop("CODEX_THREAD_ID")
    package = "recorded-example-strategy"
    performance = {"return": 0.031}
    owner = {
        "status": "OUTCOME_SETTLED",
        "task_id": str(uuid4()),
        "realized_performance": performance,
        "positions": [{"symbol": "EXAMPLE", "identity": "held " * 4000}],
    }
    application = live.web.application
    dispatch = application.dispatch

    def update(route, body):
        if body and (request := json.loads(body)).get("operation") == "RESEARCH_UPDATE_READBACK":
            assert request["strategy_package_id"] == package
            return LocalWebResponse(HTTPStatus.OK, saved_answer_json(owner), "text/json")
        return dispatch(route, body)

    monkeypatch.setattr(application, "dispatch", update)

    async def replay():
        async with _installed(project, env, tmp_path / "reader.log") as reader:
            await reader.initialize("claude-code", "2025-11-25", {})
            async with _installed(project, env, tmp_path / "issuer.log") as issuer:
                await issuer.initialize("claude-code", "2025-11-25", {})
                told = await issuer.tool("research_update_show", strategy_package_id=package)
                assert told["status"] == owner["status"], told
                assert "resource_uri" in told, list(told.get("summary", told))
                uri = told["resource_uri"]
                part = {
                    "command": "answer show",
                    "workspace": str(live.workspace),
                    "fields": {"file": uri, "section": "realized_performance"},
                }
                assert (await issuer.tool("read", **part))["data"]["value"] == performance
                replied = await reader.call("tools/call", name="read", arguments=part)
                refusal = replied["result"]["structuredContent"]
                assert replied["result"]["isError"] and refusal["failure_code"] == (
                    "local_client.document_missing"
                )
                assert refusal["detail"] == worded("local_client.mcp_answer_elsewhere")
                assert not any(name in refusal for name in ("next_requests", "next_commands"))
        async with _installed(project, env, tmp_path / "restarted.log") as restarted:
            await restarted.initialize("claude-code", "2025-11-25", {})
            resource = await restarted.call("resources/read", uri=uri)
            assert resource["error"]["message"] == "local_client.document_missing"
            assert resource["error"]["data"]["detail"] == worded(
                "local_client.mcp_answer_elsewhere"
            )

    asyncio.run(replay())


def _installed(project, env, log):
    """The server the plugin starts, installed or through the release boot: the installed
    tool's MCP entry point by name on its own path, on a wire in the agent project. The boot
    itself is proved in test_wheel_runtime."""
    path = sysconfig.get_path("scripts")
    assert shutil.which("uv", path=path) is None
    assert shutil.which("uvx", path=path) is None
    found = shutil.which("alphalattice-mcp", path=path)
    assert found is not None, path
    return _connected([found], None, log, cwd=project, env={**env, "PATH": path})


_META = "io.modelcontextprotocol/"
_CLAUDE = {
    _META + "protocolVersion": release_boot.MODERN,
    _META + "clientInfo": {"name": "claude-code", "version": "1"},
    _META + "clientCapabilities": {},
}
_LISTS = [("tools/list", {}), ("resources/list", {})]


@pytest.mark.parametrize(
    ("client", "opening"),
    [
        pytest.param("codex-mcp-client", [("initialize", "2025-06-18"), ("ping", {})], id="codex"),
        pytest.param("claude-code", [("initialize", "2099-01-01")], id="claude-by-handshake"),
        pytest.param("claude-code", [("server/discover", {})], id="claude-without-handshake"),
        pytest.param(
            "claude-code",
            [("server/discover", {}), ("initialize", "2025-11-25")],
            id="claude-by-handshake-after-it-gave-up",
        ),
    ],
)
@pytest.mark.proves("local_application.the_first_answers_are_the_servers_own")
def test_the_start_answers_each_opening_question_as_the_server_does(
    client: str, opening: list, tmp_path: Path
) -> None:
    """What the hosts' start command says before the server stands is, answer for answer, what
    this release's server says: its version, capabilities, protocol and the whole tool list the
    cut packs. Only the server's own wire shows that answer as a host reads it."""
    asked = []
    for method, params in [*opening, *_LISTS]:
        if method == "initialize":
            named = {"name": client, "version": "1"}
            params = {"protocolVersion": params, "capabilities": {}, "clientInfo": named}
        elif "server/discover" in (method, opening[-1][0]):
            params = {"_meta": _CLAUDE}
        asked.append((method, params))
    ((_, version),) = package_versions(("alphalattice",))
    us, tools = json.loads(install_smoke.release_tools())
    session = release_boot.Session(io.BytesIO(), version, tools, us)

    async def replay() -> None:
        path = tmp_path / "server.log"
        command = [sys.executable, "-I", "-m", mcp_entry.__name__]
        async with _connected(command, None, path, cwd=tmp_path) as wire:
            for method, params in asked:
                reply = await wire.call(method, **params)
                assert session.opening(method, params) == reply["result"], method
                if method == "initialize":
                    await wire.send("notifications/initialized")

    asyncio.run(replay())


@pytest.mark.proves("local_application.a_tool_server_keeps_no_file_of_the_data_root")
def test_a_tool_server_between_two_calls_leaves_the_data_root_free(tmp_path):
    """The commands that need no Host run in the server's own process, which lives as long as the
    app that started it. A passed check reads the log; once it is answered the folder can be set
    aside, as the way back to an earlier release does, while the server stays."""
    root, workspace, aside = tmp_path / "data", tmp_path / "research", tmp_path / "aside"
    workspace.mkdir()
    create_research_workspace_manifest(workspace, ResearchWorkspaceManifest.research_only("test"))
    with history.own_root(root):
        history.open_history("w", "w", workspace)
        history.release_history()

    calls = [
        ("strategy new", "mine", "WRITTEN"),
        ("strategy check", "mine", "PASSED"),
        ("strategy check", "gone", "FAILED"),
    ]

    def held(pid: int) -> list[str]:
        """What the server has open under the root, where a renamed folder does not say it."""
        open_ = [] if os.name == "nt" else psutil.Process(pid).open_files()
        return [one.path for one in open_ if Path(one.path).is_relative_to(root.resolve())]

    async def asked() -> None:
        command = [sys.executable, "-m", mcp_entry.__name__]
        named = {"name": "claude-code", "version": "1"}
        env = {**os.environ, DATA_ROOT_ENV: str(root)}
        async with _connected(command, None, tmp_path / "log", cwd=tmp_path, env=env) as wire:
            opening = {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": named}
            await wire.call("initialize", **opening)
            await wire.send("notifications/initialized")
            for line, name, status in calls:
                called = {"command": line, "fields": {"name": name}, "workspace": str(workspace)}
                reply = await wire.call("tools/call", name="run", arguments=called)
                assert reply["result"]["structuredContent"]["status"] == status, reply
                assert held(wire.process.pid) == []
                root.rename(aside)  # Windows refuses it while any file below is open
                aside.rename(root)

    asyncio.run(asked())


async def _history_of_wait_arguments(wire) -> None:
    task = str(uuid4())
    await wire.call(
        "tools/call", name="wait_task", arguments={"task_id": task, "deadline_seconds": 2}
    )
    rejected = await wire.call(
        "tools/call",
        name="wait_task",
        arguments={
            "task_id": task,
            "deadline_seconds": 0,
            "caller_only_word": "free wording",
        },
    )
    told = rejected["result"]
    assert told["isError"] and "`caller_only_word`" in told["content"][0]["text"]
    history.flush()
    opened = history.opened_log()
    assert opened is not None
    rows = opened[0].read(
        "SELECT type, attrs FROM event WHERE phase = 'completed' AND ("
        "json_extract(attrs, '$.operation') = 'STATUS' OR "
        "(type = 'cli.call' AND json_extract(attrs, '$.failure_code') = "
        "'local_client.usage_invalid')) "
        "ORDER BY seq"
    )
    projected = [(row["type"], json.loads(row["attrs"]).get("call_inputs")) for row in rows]
    assert [
        (kind, sorted(json.loads(inputs)["left_out"]))
        for kind, inputs in projected
        if inputs is not None
    ][-2:] == [
        ("host.request", ["deadline_seconds", "task_id"]),
        ("cli.call", ["deadline_seconds", "task_id", "unknown"]),
    ]


@pytest.mark.parametrize(
    ("client", "ended", "lives"),
    [
        pytest.param("claude-code", 0, "after", id="it-left"),
        pytest.param("claude-code", 4, "with", id="nothing-may-leave"),
        pytest.param("codex-mcp-client", 0, "with", id="held-for-codex"),
    ],
)
@pytest.mark.proves("local_application.a_question_opens_its_folder")
def test_a_question_opens_its_folder_and_says_how_long_the_host_goes_on(
    client: str, ended: int, lives: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first question makes a workspace outside the folder; a later one, whose Host has ended,
    starts it."""
    starts = []
    for tool, command, opens in (
        ("read", "data show", True),
        ("run", "goal list", True),
        ("run", "strategy check", True),
        ("read", "goal open", False),
        ("read", "schema show", False),
        ("read", "workspace show", False),
        ("run", "host stop", False),
        ("run", "road cancel", False),
        ("run", "unknown command", False),
    ):
        assert mcp_stdio._opens_for_command(tool, {"command": command}) is opens, command

    def launch(workspace: Path, root: Path | None, **asked: Any) -> tuple[int, str]:
        starts.append((workspace, root, asked["may_leave"]))
        workspace.mkdir(parents=True, exist_ok=True)
        (workspace / RESEARCH_WORKSPACE_MANIFEST_NAME).write_text("{}", encoding="utf-8")
        return ended, "the launch line"

    monkeypatch.setattr(mcp_stdio, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(mcp_stdio, "serve_held", launch)
    for name in ("CODEX_THREAD_ID", "CLAUDE_CODE_SESSION_ID", "CLAUDECODE"):
        monkeypatch.delenv(name, raising=False)
    (project := tmp_path.resolve() / "project").mkdir()
    monkeypatch.chdir(project)
    first = mcp_stdio.opened_by_a_question(None, None, client)
    again = mcp_stdio.opened_by_a_question(None, None, client)
    assert first is not None and again is not None
    held = client != "claude-code"
    root = project / "alphalattice-data" if held else None
    home = question_home(project, root or data_root().resolve())
    assert starts == [(home, root, not held)] * 2
    assert str(home) in first["opened"] and "opened" not in again
    assert not (project / "workspaces").exists()
    assert first["lives"] == again["lives"] == str(worded(f"host.lives.{lives}_the_app"))
    # a table handed over below a workspace goes to that one, and none is made inside it
    (below := home / "tests").mkdir()
    monkeypatch.chdir(below)
    assert mcp_stdio.opened_by_a_question(None, None, client, by_line=True) is None
    # and a folder nothing can be made in keeps what is asked there elsewhere, as any other does
    (shut := tmp_path / "shut").mkdir()
    (shut / "workspaces").write_text("a file stands in the way", encoding="utf-8")
    monkeypatch.chdir(shut)
    assert mcp_stdio.opened_by_a_question(None, None, client, by_line=True) is not None
    assert starts[2:] and starts[-1][0].name == question_home(shut, home).name
    assert question_workspace(shut) is None


@pytest.mark.proves("local_application.a_question_opens_its_folder")
def test_a_line_that_a_tool_runs_tells_how_the_start_of_its_host_went(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A command's own line starts the Host it needs. A launch that is refused is the call's
    answer, as it is a question's, and no fault of the server; the folder that a start makes a
    workspace of is told as a terminal's is."""
    why = {"status": "REFUSED", "failure_code": "local_web.detached_host_exited", "detail": "why"}

    def line(_: list[str]) -> int:
        raise thin_cli.HostStartRefusal(dict(why))

    monkeypatch.chdir(tmp_path)
    (tmp_path / "ret.csv").write_text("day,ret\n", encoding="utf-8")
    called = {"command": "strategy check", "fields": {"file": "ret.csv"}}
    reply = mcp_stdio._command_answer(
        *("run", called, None, lambda _: nullcontext()),
        line=line,
        thread=None,
        served=None,
        arrived=0.0,
    )
    assert reply.answer == why

    monkeypatch.setattr(thin_cli, "configured_residency", lambda: True)
    for outcome in (thin_cli.HostStartOutcome.REFUSED, thin_cli.HostStartOutcome.READY):
        asked = thin_cli.OPENING.set(opening := thin_cli.Opening(tmp_path / "new"))
        starter = thin_cli.HOST_STARTER.set(lambda _, told=outcome: told)
        try:
            assert thin_cli.start_host(opening.workspace) is outcome
        finally:
            thin_cli.HOST_STARTER.reset(starter)
            thin_cli.OPENING.reset(asked)
        assert opening.made == (outcome is thin_cli.HostStartOutcome.READY)


@pytest.mark.proves("local_application.a_read_opens_the_one_workspace_that_stands")
@pytest.mark.parametrize("found", ["ABSENT", "OCCUPIED", "SERVING", "REFUSED"])
def test_a_read_starts_the_one_workspace_that_stands_and_remembers_no_choice(
    found: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On one open connection: only what a link leads to, one, a second beside it, whose next read
    is told of both and a change goes to neither, the first alone and recorded, then the project
    itself, which no read starts. A Host of any build is asked and left as it is."""
    for name in ("CODEX_THREAD_ID", "CLAUDE_CODE_SESSION_ID", "CLAUDECODE"):
        monkeypatch.delenv(name, raising=False)
    (project := tmp_path.resolve() / "project").mkdir()
    monkeypatch.chdir(project)
    started, went, ran, left = [], [], [], []

    def line(typed: list[str]) -> int:
        named = typed[1] if typed[0] == thin_cli.WORKSPACE_OPTION else None
        left.append(thin_cli.leaving_hosts())
        ran.append(named)
        unbound = {"status": "REFUSED", "failure_code": "local_client.workspace_unbound"}
        cli_invocation.cli_print(json.dumps({"status": "OK"} if named else unbound))
        return 0

    def launch(workspace: Path, *_: object, **__: object) -> tuple[int, str]:
        started.append(workspace)
        left.append(thin_cli.leaving_hosts())
        return 0, "the launch line"

    def reached(workspace: Path, **_: object) -> Mock:
        went.append(workspace)
        left.append(thin_cli.leaving_hosts())
        return Mock(exchange=lambda _: ({"status": "OK"}, b"{}"))

    def stand(folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / RESEARCH_WORKSPACE_MANIFEST_NAME).write_text("{}", encoding="utf-8")

    mine, other = project / "mine", project / "workspaces" / "other"
    stand(tmp_path / "theirs")
    if os.name == "nt":
        __import__("_winapi").CreateJunction(str(tmp_path / "theirs"), str(project / "theirs"))
    else:
        (project / "theirs").symlink_to(tmp_path / "theirs", target_is_directory=True)
    contact = Mock(return_value=thin_cli.HostContact(found))
    monkeypatch.setattr(mcp_stdio, "connect_current_host", contact)
    monkeypatch.setattr(mcp_stdio, "serve_held", launch)
    monkeypatch.setattr(mcp_stdio, "LocalResearchClient", reached)
    monkeypatch.setattr(mcp_stdio, "workspace_connection_key", str)
    work = execution_port().open_threads("mcp-stdio-reads", workers=CONNECTION_WIDTH + 1)
    kept, grant = mcp_stdio._Resources(tmp_path), ConnectionGrant(work)
    server = mcp_stdio._server(None, lambda _: nullcontext(), line, kept, grant)
    show, by_line = ("workspace_show", {}), ("read", {"command": "workspace show"})
    change = ("task_cancel", {"task_id": str(uuid4())})

    async def told() -> list[dict[str, Any]]:
        said = []
        async with Client(server) as app:
            for stands, calls in (
                (None, [show]),
                (mine, [show, by_line]),
                (other, [show, by_line, change]),
                (project / ".alphalattice", [("goal_show", {})]),
                (project, [show]),
            ):
                if stands is not None:
                    stand(stands)
                if stands == project / ".alphalattice":  # the first alone again, and recorded
                    (other / RESEARCH_WORKSPACE_MANIFEST_NAME).unlink()
                    record_research_workspace(project, mine)
                elif stands is project:
                    for one in (mine, project / ".alphalattice"):
                        (one / RESEARCH_WORKSPACE_MANIFEST_NAME).unlink()
                for name, arguments in calls:
                    answer = await app.call_tool(name, arguments)
                    said.append(json.loads(answer.content[0].text))
        return said

    none, one, one_by_line, several, several_by_line, changed, again, _ = asyncio.run(told())
    work.close()
    assert (none["status"], none["workspaces"]) == ("NO_WORKSPACE", [])
    assert one["status"] == again["status"] == "OK"
    assert started == ([mine, mine] if found == "ABSENT" else [])
    assert went == [mine, mine, project]
    assert all("mode" not in asked.kwargs for asked in contact.call_args_list)  # never to retire
    assert left and all(left)  # nor does the launch, the line or the client
    assert (one_by_line["status"], ran) == ("OK", [str(mine), None])
    assert several["status"] == several_by_line["status"] == "SEVERAL_WORKSPACES"
    assert several["workspaces"] == [str(mine), str(other)]
    assert {*several["next_requests"]} == {"mine", "workspaces/other"}
    assert changed["failure_code"] == "local_client.workspace_unbound"


_ASKED: dict[str, dict[str, Any]] = {
    "committee.daily": {},
    "network.asked_prices": {},
    "network.daily_updates": {"words": DAILY_NETWORK_ASK},
    "network.workspace_access": {},
    "review.analyst_reads": {
        "analyst_reads_bundles": 4,
        "choices": {"SUBAGENTS": {}, "IN_SESSION": {}},
    },
    "strategy.deploy": {"strategy_name": "calm", "choices": {"replace_old": {}, "beside": {}}},
    "strategy.limits": {"request": {"operation": "STRATEGY_LIMITS_SET", "deepest_fall": 0.2}},
    "strategy.open_again": {"request": {"operation": "STRATEGY_LIMITS_SET", "limit_opens": "calm"}},
    "a preparation's own": {
        "words": "May it start?",
        "request": {
            "operation": "WORKSPACE_PREPARE_CONFIRM",
            "preparation_plan_hash": fixture_digest("a"),
        },
    },
}
"""What each question for the person holds beside its registered words, as its owner asks it."""


@pytest.mark.proves("local_application.a_persons_answer_is_the_call_its_question_offers")
def test_every_registered_question_with_an_answer_is_among_them() -> None:
    """A new question is not left out unsaid; a workspace to choose is named, never a yes."""
    entries = json.loads((ROOT / "config/registries/messages.json").read_text("utf-8"))["entries"]
    codes = {code for code, one in entries.items() if one["kind"] == "PERSON_QUESTION"}
    assert codes - {"workspace.select_existing"} == _ASKED.keys() - {"a preparation's own"}


@pytest.mark.parametrize("code", _ASKED, ids=str)
@pytest.mark.proves("local_application.a_persons_answer_is_the_call_its_question_offers")
def test_a_question_is_answered_by_the_call_it_offers_with_the_words_filled_in(
    code: str, live: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing else is left to give, and what the Host is sent is what that answer means."""
    monkeypatch.setenv("CODEX_THREAD_ID", "lead-thread")
    qid, sent = str(UUID(int=7, version=7)), []

    def kept(self: Any, request: Any, **_: Any) -> dict[str, Any]:
        sent.append(request)
        return {"status": "OK"}

    monkeypatch.setattr(type(live.operations), "execute", kept)
    registered = code != "a preparation's own"
    question = {**(person_question(code) if registered else {}), **_ASKED[code]}
    offer = {**question, **({"question_id": qid} if registered else {})}
    door = tool_lines.Door(live.workspace, live.workspace)
    (asked,) = tool_lines.turned({"person_questions": [offer]}, door)["person_questions"]
    meant = whole_answers(offer)
    assert {len(requests) for requests in meant.values()} == {1}  # a yes is one call, never parts
    assert meant and "do not ask again" in asked["how"] and "way_on" not in asked
    for answer, requests in meant.items():
        for call, request in zip(asked[answer], requests, strict=True):
            assert [*call["to_give"]] == ["person_confirmation.words"]
            given = call["mcp_tool"]["arguments"]
            given["fields"]["person_confirmation"]["words"] = "Yes, do that."
            sent.clear()
            mcp_stdio._command_answer(
                "run",
                given,
                live.workspace,
                lambda _: nullcontext(),
                line=run_line,
                thread="lead-thread",
                served=None,
                arrived=monotonic(),
            )
            (got,) = [one for one in sent if one.operation == request["operation"]]
            wanted = {k: v for k, v in request.items() if k != "person_confirmation"}
            assert {key: str(getattr(got, key)) for key in wanted} == {
                key: str(value) for key, value in wanted.items()
            }
            said = got.person_confirmation
            assert (said.words, said.question_id) == ("Yes, do that.", offer.get("question_id"))
            document = {one.name: getattr(got, one.name) for one in fields(got)}
            assert relayed_decision(document, said) == said.decision_hash


@pytest.mark.proves("local_application.a_persons_answer_is_the_call_its_question_offers")
def test_a_yes_sent_wrong_is_offered_again_whole_and_then_admitted(
    live: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The turns two agents took after one yes: a file named in place of the goal, and a yes in a
    line's own names, without its question or under a short id."""
    monkeypatch.setenv("CODEX_THREAD_ID", "lead-thread")
    monkeypatch.delenv("ALPHALATTICE_NETWORK_DISABLED", raising=False)
    (project := tmp_path / "project").mkdir()
    monkeypatch.chdir(project)
    resources = mcp_stdio._Resources(tmp_path)

    def run(command: str, **fields: Any) -> dict[str, Any]:
        return send(command, fields)

    def send(command: str, fields: dict[str, Any], **beside: Any) -> dict[str, Any]:
        reply = mcp_stdio._command_answer(
            "run",
            {"command": command, "fields": fields, **beside},
            live.workspace,
            lambda _: nullcontext(),
            line=run_line,
            thread="lead-thread",
            served=None,
            arrived=monotonic(),
        )
        return mcp_stdio._tool_result(reply, resources, name="run").structured_content

    call = command_card("goal open")["example"]["run"]["fields"]
    goal = call["goal_declaration"] | {"title": "Winners", "objective": "Do winners go on?"}
    goal["criteria"][0]["text"] = "The result stands."
    for folder in (project, tmp_path):
        (folder / "goal.json").write_text(json.dumps(goal), encoding="utf-8")
    outside = run("goal open", file=str(tmp_path / "goal.json"))
    assert outside["failure_code"] == tool_lines.CALL_INVALID and "outside" in outside["detail"]
    sibling, other = tmp_path / "sibling", tmp_path / "other" / "workspaces" / "research"
    for folder in (sibling, other):
        folder.mkdir(parents=True)
        (folder / "goal.json").write_text(json.dumps(goal), encoding="utf-8")
    (other / RESEARCH_WORKSPACE_MANIFEST_NAME).write_text("{}", encoding="utf-8")
    for folder in (sibling, other):  # a call names it, and it is still not the project's
        reply = send("goal open", {"file": str(folder / "goal.json")}, workspace=str(folder))
        assert reply["failure_code"] == tool_lines.CALL_INVALID and "outside" in reply["detail"]
    if os.name == "nt":
        __import__("_winapi").CreateJunction(str(other), str(project / "linked"))
    else:
        (project / "linked").symlink_to(other, target_is_directory=True)
    linked = run("goal open", file="linked/goal.json")
    assert linked["failure_code"] == tool_lines.CALL_INVALID and "outside" in linked["detail"]
    assert question_workspace(project) is None  # nor does a question go on in what it leads to
    borrowed = tmp_path / "borrowed"  # nor in a folder of its own whose record is another's
    (borrowed / "workspaces" / "mine").mkdir(parents=True)
    record = borrowed / "workspaces" / "mine" / RESEARCH_WORKSPACE_MANIFEST_NAME
    with suppress(OSError):  # a Windows account may be let make none
        record.symlink_to(other / RESEARCH_WORKSPACE_MANIFEST_NAME)
    assert not record.is_symlink() or question_workspace(borrowed) is None
    (project / "large.json").write_text("x" * (128 * 1024 + 1), encoding="utf-8")
    large = run("goal open", file="large.json")
    assert large["failure_code"] == "local_client.document_too_large"
    named = tool_lines.settled("goal open", {"file": "large.json"}, [project])
    with pytest.raises(LocalResearchClientError, match="document_too_large"):  # by the first read
        tool_lines.documents_read("goal open", named, [project])
    opened = run("goal open", file="goal.json", sentence="Do winners go on?")
    assert "failure_code" not in opened, opened
    (project / "notes.txt").write_text("not a call's to read", encoding="utf-8")
    for said in ("@notes.txt", "@@notes.txt"):  # a text that is no document names no file
        kept = run("direction keep", direction_said=said)
        assert "failure_code" not in kept and f'"{said}"' in json.dumps(kept), kept
        assert "not a call's to read" not in json.dumps(kept)

    (first,) = run("network set", network_enabled=True)["person_questions"]
    named = {"network_enabled": True, "question_code": first["code"]}
    by_line = run("network set", **named, person_said="Yes.", asked=first["words"])
    short = run("decision answer", decision=first["question_id"][:12], answer="yes")
    assert "person_confirmation.question_id" in by_line["not_as_offered"]
    assert {"decision_id", "decision_answer"} <= {*short["not_as_offered"]}
    assert by_line["person_questions"][0]["on_yes"] == first["on_yes"]
    ((again,),) = [one["on_yes"] for one in short["person_questions"]]
    yes = again["mcp_tool"]["arguments"]["fields"]
    yes["person_confirmation"]["words"] = "Yes."
    assert run("network set", **yes)["data"]["network_allowed"]


def _checkout_serving_reply(tmp_path, monkeypatch):
    """The installation fence applies to launch while a matching Host's link can be read."""
    project = tmp_path.resolve()
    workspace = project / "workspaces" / "research"
    inside = project / ".venv" / "site-packages" / "alphalattice"
    named = {"workspace": "workspaces/research"}
    record = {"workspace": str(workspace), "workspace_id": "w", "instance": "i", "token": "test"}
    host = {"instance": "i", "pid": 1, "started_at": "2026-12-27T18:00:00+00:00"}
    workbench = {"url": "http://127.0.0.1:4321/launch?key=test"}
    exchange = Mock()
    exchange.getresponse.return_value.status = 200
    exchange.getresponse.return_value.read.return_value = json.dumps(
        {"workspace_id": "w", "observer": {"host": host}, "workbench": workbench}
    ).encode()
    contact = thin_cli.HostContact("SERVING", record, exchange)
    observe = Mock(return_value=contact)
    monkeypatch.setattr(mcp_stdio, "connect_current_host", observe, raising=False)
    outside = mcp_stdio.serve_target
    monkeypatch.setattr(mcp_stdio, "serve_target", partial(outside, installation=inside))
    start = Mock(side_effect=AssertionError("A serving workspace must never be started again."))
    monkeypatch.setattr(mcp_stdio, "serve_held", start)
    answer = mcp_stdio.serve_workspace(named, cwd=project)
    assert answer["status"] == "ALREADY_SERVING", answer
    assert answer["workspace"] == str(workspace) and answer["workbench"] == workbench
    assert observe.call_args.args[0] == workspace
    assert observe.call_args.kwargs.get("mode", "observe") == "observe"
    exchange.request.assert_called_once()
    exchange.close.assert_called_once()
    start.assert_not_called()

    observe.return_value = thin_cli.HostContact("ABSENT")
    refused = mcp_stdio.serve_workspace(named, cwd=project)
    assert refused["failure_code"] == "local_client.installation_inside_project"
    assert "your own terminal" in refused["detail"]
    assert "--workspace" in refused["detail"] and str(workspace) in refused["detail"]
    start.assert_not_called()

    # The tool says that its call may be sent again: sent twice, it starts one Host.
    monkeypatch.setattr(mcp_stdio, "serve_target", outside)

    def stands(*_: object, **__: object) -> tuple[int, str]:
        observe.return_value = contact
        return 0, "started"

    start.side_effect = stands
    twice = [mcp_stdio.serve_workspace(named, cwd=project)["status"] for _ in range(2)]
    assert twice == ["STARTED", "ALREADY_SERVING"]
    start.assert_called_once()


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
            await _history_of_wait_arguments(wire)
            resource_uri, goal_id = await _large_saved_result(wire, live, monkeypatch)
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
            await _elsewhere(wire, live, goal_id)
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


async def _left_by_reads(wire, live, monkeypatch):
    """The running Host is another build's: a read that names no workspace leaves it, through the
    session's own binding and where it came after the look, which the launch itself then finds."""
    published = thin_cli.endpoint_path(data_root(), live.workspace)
    as_served = published.read_bytes()
    earlier = json.loads(as_served) | {"build_code": "0" * 64, "build_stamp": None}
    published.write_text(json.dumps(earlier), encoding="utf-8")
    told, stops = [], []

    def stop() -> dict[str, str]:  # what a Host answers one that takes its place over
        stops.append("asked")
        return {"status": "HOST_STOPPING"}

    monkeypatch.setattr(live.operations, "stop_host", stop)
    for name, arguments in (("workspace_show", {}), ("read", {"command": "workspace show"})):
        answer = await wire.call("tools/call", name=name, arguments=arguments)
        told.append(answer["result"]["structuredContent"]["failure_code"])
    with monkeypatch.context() as unbound:
        for name in ("CODEX_THREAD_ID", "CLAUDE_CODE_SESSION_ID", "CLAUDECODE"):
            unbound.delenv(name, raising=False)
        unbound.chdir(live.workspace.parent)
        nobody = thin_cli.HostContact("ABSENT")
        unbound.setattr(mcp_stdio, "connect_current_host", lambda *_, **__: nobody)
        unbound.setattr(mcp_stdio, "host_lease_held", lambda _: False)
        late = await asyncio.to_thread(mcp_stdio.opened_by_a_read, None, None, "claude-code")
    assert (told, stops) == (["data_layer.host_running"] * 2, [])
    assert late is not None and late["status"] == "REFUSED", late
    assert json.loads(published.read_bytes()) == earlier
    published.write_bytes(as_served)
    shown = (await wire.call("tools/call", name="workspace_show"))["result"]
    assert shown["isError"] is False  # the same Host, still serving
    assert json.loads(published.read_bytes())["instance"] == live.host_instance


@pytest.mark.proves("local_application.mcp_stdio_reaches_the_workspace_door")
def test_mcp_stdio_reattaches_a_replaced_host_and_follows_its_tasks(live, tmp_path, monkeypatch):
    with monkeypatch.context() as checkout:
        _checkout_serving_reply(tmp_path, checkout)
    project, env, _ = _bound(live, tmp_path)

    async def replay():
        def reconnect():
            return _installed(project, env, tmp_path / "reconnected.log")

        async with _installed(project, env, tmp_path / "installed.log") as wire:
            await wire.initialize("codex", "2025-11-25", {})
            assert (await wire.call("tools/call", name="workspace_show"))["result"][
                "isError"
            ] is False
            await _left_by_reads(wire, live, monkeypatch)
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
            await wire.initialize("codex-mcp-client", "2025-06-18", {})
            risk = {**member, "committee_role": "RISK", "committee_key": floor.key("RISK")}
            # One server serves a Codex session and its agents: each call names its own thread.
            spoken = await wire.call(
                "tools/call",
                name="committee_submit",
                arguments={**risk, "committee_message": {**stance, "text": "RISK holds H1."}},
                _meta={"threadId": "reader-thread", "sessionId": "mcp-wire-owner"},
            )
            taken = spoken["result"]["structuredContent"]
            assert taken["status"] == "COMMITTEE_MESSAGE_ACCEPTED", taken
            # A stance sent with an outcome is offered back without it, as the call that passes.
            decided = {**stance, "outcome": "REJECT"}
            fields = {**member, "committee_message": decided}
            for name, arguments in (
                ("committee_submit", fields),
                ("run", {"command": "committee submit", "fields": fields}),
            ):
                spoken = await wire.call("tools/call", name=name, arguments=arguments)
                refused = spoken["result"]["structuredContent"]
                assert refused["failure_code"].endswith(":SHAPE"), refused
                assert "next_templates" not in refused["detail"] and "file" not in refused["detail"]
            offered = refused["next_requests"]["corrected"]["mcp_tool"]
            said = await wire.tool(offered["name"], **offered["arguments"])
            assert said["status"] == "COMMITTEE_MESSAGE_ACCEPTED", said
            again = await wire.tool("committee_submit", **member, committee_message=stance)
            assert again["message_id"] == said["message_id"]  # a resent keyed turn is one turn
            shown = await wire.tool("committee_show", **member)
            if shown.get("representation") == "alphalattice.mcp-result-summary.v1":
                reply = await wire.call("resources/read", uri=shown["resource_uri"])
                shown = json.loads(reply["result"]["contents"][0]["text"])
            assert (shown["status"], shown["stage"]) == ("COMMITTEE_FLOOR", "STANCES"), shown
            assert shown["members"]["ALPHA"] == "IN" and shown["verdict"] is None
            assert said["message_id"] in {m["id"] for m in shown["messages"]}
            forged = {**member, "committee_key": floor.key("RISK")}
            refused = await wire.call("tools/call", name="committee_show", arguments=forged)
            assert refused["result"]["structuredContent"]["failure_code"].endswith(":KEY")

    asyncio.run(replay())
    kept = committee.floor_of(goals.store, task)
    assert [m["author_session"] for m in kept.messages] == ["reader-thread", "mcp-wire-owner"]


def _concluded(store, goal_id, now, state, *, vendor="codex", session="lead-thread"):
    """The goal's own next revision, closed: given up, or complete by its session's submission."""
    goal = store.head(goal_id)
    content = dict(goal)
    content.pop("goal_hash")
    content.update(revision=goal.revision + 1, parent_hash=goal.goal_hash, state=state)
    content.update(recorded_at=now, change_reason="Fixture review concluded.")
    if state == "COMPLETE":
        met = [{"criterion_id": c.criterion_id, "answer": "MET"} for c in goal.declaration.criteria]
        said = {"outcome": "ACHIEVED", "summary": "The fixture concluded.", "criteria": met}
        content["submission"] = GoalSubmission.model_validate(said)
        content["completion"] = GoalCompletion(
            checked_at=now,
            sessions=(GoalSession(vendor=vendor, session_id=session),),
            request_count=1,
        )
    return store.publish(Goal.seal(**content), goal.goal_hash)


def _led_first_use(goals, now, objective="The positions I'd hold, reviewed."):
    """An open first use, as its command opens it, led by the Codex session `lead-thread`."""
    session = target_sessions(now.date(), now)["entry_session"]
    words = f"The positions for {session}, with their review, stand for the person."
    declaration = {
        "title": "First use",
        "objective": objective,
        "kind": "FIRST_USE",
        "criteria": [{"criterion_id": "positions", "text": words}],
        "target_date": str(session),
    }
    opened = goals.operate(
        Request(operation="GOAL_OPEN", goal_declaration=declaration),
        "EXTERNAL_AUTOMATION",
        RequestProvenance(vendor="codex", session="lead-thread"),
    )
    return UUID(opened["goal_id"])


@pytest.mark.parametrize("closed", ["OPEN", "ABANDONED", "COMPLETE"])
@pytest.mark.proves("local_application.a_first_uses_steps_run_under_its_yes")
def test_a_first_use_that_ends_between_two_requests_stops_its_step_there(live, monkeypatch, closed):
    """An ended first use leaves its lead a command for the original literal sentence."""
    goals = live.operations.goals
    now, sent = [goals.clock()], []
    monkeypatch.setattr(goals, "clock", lambda: now[0])
    monkeypatch.setattr(native_bridge, "first_use_setup", lambda *_: ({}, None))
    monkeypatch.setattr(plain_agents, "session_reads_only", lambda _environment: True)
    source = live.workspace / "objective.txt"
    source.write_text("Different words for this fixture.\n", encoding="utf-8")
    objective = f"@{source}"
    goal_id = _led_first_use(goals, now[0], objective)
    open_file, file_reads = Path.open, []

    def read(path, *args, **options):
        if path == source:
            file_reads.append(path)
        return open_file(path, *args, **options)

    monkeypatch.setattr(Path, "open", read)
    door = type(live.operations)
    execute = door.execute

    def ending(self, request, **given):
        sent.append(request.operation)
        if request.operation == "GOAL_OPEN":  # by which the Host offers the review it goes on with
            assert REQUEST_PROVENANCE.get().reads_only
        if request.operation == "DATA_ISSUES":
            now[0] += timedelta(hours=FIRST_USE_HOURS)
        return execute(self, request, **given)

    monkeypatch.setattr(door, "execute", ending)

    def step():
        return mcp_stdio._lead_step(
            live.workspace,
            lambda _: nullcontext(),
            {"step": {"command": "first-use prepare"}, "deadline_seconds": 60},
            line=run_line,
            thread="lead-thread",
            served=None,
            arrived=monotonic(),
        ).answer

    answer = step()
    assert not file_reads
    assert answer["failure_code"] == "goal.lead_step_not_covered", answer
    assert sent == ["GOAL_SHOW", "GOAL_OPEN", "DATA_ISSUES", "WORKSPACE_PREPARE_PLAN"], sent
    kept = goals.store.attributed(goal_id)
    assert not [entry for entry in kept if entry.get("operation")], kept  # no work was done
    fallback = tool_lines.as_call(
        answer["next_command"], tool_lines.Door(live.workspace, live.workspace)
    )
    assert fallback is not None
    assert fallback["mcp_tool"]["arguments"]["fields"]["objective"] == objective
    if closed != "OPEN":
        _concluded(goals.store, goal_id, now[0], closed)
    sent.clear()  # and one that had ended before its step began
    assert (again := step())["failure_code"] == "goal.lead_step_not_covered", again
    assert sent == ["GOAL_SHOW", "GOAL_OPEN"] and again["next_command"] == answer["next_command"]


@pytest.mark.proves("local_application.a_first_uses_steps_run_under_its_yes")
def test_a_step_names_the_goal_it_is_for_and_no_other_is_taken_for_it(live, monkeypatch):
    """The open first use's own line is offered as a step that names its goal. For another session
    it is the person's to allow, with the goal's own words; a goal that is no first use has none."""
    goals = live.operations.goals
    monkeypatch.setattr(native_bridge, "first_use_setup", lambda *_: ({}, None))
    goal = goals.store.head(_led_first_use(goals, goals.clock()))
    line = first_use_again(live.workspace, goal)
    offered = tool_lines.as_call(line, tool_lines.Door(live.workspace, live.workspace))
    call = offered["mcp_tool"]["arguments"]
    assert call["step"] == {"command": "first-use prepare", "goal": str(goal.goal_id)}

    def refused(given):
        arguments = {"step": given, "deadline_seconds": 60}
        reply = mcp_stdio._lead_step(
            live.workspace,
            lambda _: nullcontext(),
            arguments,
            line=run_line,
            thread="reader-thread",
            served=None,
            arrived=monotonic(),
        )
        assert reply.answer["failure_code"] == "goal.lead_step_not_covered", reply.answer
        return tool_lines.turned(reply.answer, reply.door).get("next_requests") or {}

    way = refused(call["step"])["next"]["mcp_tool"]
    assert way["name"] == "run"
    assert (
        way["arguments"]["fields"].items()
        >= {
            "goal": str(goal.goal_id),
            "objective": goal.declaration.objective,
            "target_date": str(goal.declaration.target_date),
        }.items()
    )
    declaration = {**DECLARATION, "title": "Another question"}
    other = goals.operate(
        Request(operation="GOAL_OPEN", goal_declaration=declaration), "EXTERNAL_AUTOMATION"
    )
    assert refused({**call["step"], "goal": other["goal_id"]}) == {}


@pytest.mark.proves("local_application.a_first_uses_steps_run_under_its_yes")
def test_a_step_whose_wait_ran_out_goes_on_by_the_call_that_gives_the_whole_answer(
    live, monkeypatch
):
    """Its continuation asks for the answer's file; the call keeps that answer for its reader, and
    a question an earlier line of the command asked stands in the one answer a call is given."""
    goals = live.operations.goals
    monkeypatch.setattr(native_bridge, "first_use_setup", lambda *_: ({}, None))
    for owner in (lead_steps, plain_agents):
        monkeypatch.setattr(owner, "session_reads_only", lambda _environment: True)
    _led_first_use(goals, goals.clock())
    request, silent = LocalResearchClient.request, [True]

    def lost(self, document, **given):
        if silent[0] and document["operation"] == "DATA_ISSUES":
            raise LocalResearchClientError(DELIVERY_LOST)
        return request(self, document, **given)

    monkeypatch.setattr(LocalResearchClient, "request", lost)

    def step(given, seconds):
        arguments = {"step": given, "deadline_seconds": seconds}
        return mcp_stdio._lead_step(
            live.workspace,
            lambda _: nullcontext(),
            arguments,
            line=run_line,
            thread="lead-thread",
            served=None,
            arrived=monotonic(),
        )

    ran_out = step({"command": "first-use prepare"}, 2).answer
    assert ran_out["wait_status"] == "MAX_WAIT_REACHED", ran_out
    assert ran_out.get("next_command") is None and "answer.json" not in json.dumps(ran_out)
    assert (list(ran_out["next_requests"]), ran_out["next_commands"]) == (["again"], None)
    silent[0] = False
    call = ran_out["next_requests"]["again"]["mcp_tool"]["arguments"]
    reply = step(call["step"], 60)
    asked = json.loads(reply.whole)["first_use"]["ask_now"]
    assert [one["kind"] for one in reply.answer["ask_now"]] == [one["kind"] for one in asked] != []


@pytest.mark.proves("local_application.a_first_uses_steps_run_under_its_yes")
def test_the_server_sends_what_the_leads_own_command_sends(live, tmp_path, monkeypatch, capsys):
    """One record by either way: the Host is sent the same requests in the same order, under the
    same session and goal, and gives the same answer, printed and whole. Only the server's say
    nobody was asked, and go on by its own calls."""
    goals = live.operations.goals
    monkeypatch.setattr(native_bridge, "first_use_setup", lambda *_: ({}, None))
    # One shell for both: the run puts its own programs on this process's path alone.
    monkeypatch.setenv("PATH", thin_cli.caller_settings()["PATH"])
    for vendor in ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID"):
        monkeypatch.setenv(vendor, "lead-thread" if vendor.startswith("CODEX") else "")
    goal = goals.store.head(_led_first_use(goals, goals.clock()))
    sent, door = [], type(live.operations)
    execute = door.execute

    def kept(self, request, **given):
        said = REQUEST_PROVENANCE.get()
        sent.append((request, said.vendor, said.session, said.goal_id, said.lead_step))
        return execute(self, request, **given)

    monkeypatch.setattr(door, "execute", kept)
    words = ["--sentence", goal.declaration.objective, "--date", str(goal.declaration.target_date)]
    named = ["--package", "NO_SUCH_PACKAGE"]
    for command, step, typed in (
        ("first-use prepare", {}, words),
        ("strategy-book controls", {"package": named[1]}, ["--goal", str(goal.goal_id), *named]),
    ):
        head = typed[:2] if typed[0] == "--goal" else []
        line = [*head, *command.split(), *typed[len(head) :]]
        for _ in range(2):  # a session's first answer also opens the Workbench, once
            sent.clear()
            cli.main(["--workspace", str(live.workspace), *line], serve=lambda _: 99)
            printed = capsys.readouterr()
            by_command, asked = json.loads(printed.out), [*sent]
        lines = [json.loads(line) for line in printed.err.splitlines() if line.startswith("{")]
        kept = tmp_path / f"{command}.json"
        saved = [*line, "--output", str(kept)]
        cli.main(["--workspace", str(live.workspace), *saved], serve=lambda _: 99)
        capsys.readouterr()
        sent.clear()
        reply = mcp_stdio._lead_step(
            live.workspace,
            lambda _: nullcontext(),
            {"step": {"command": command, **step}, "deadline_seconds": 60},
            line=run_line,
            thread="lead-thread",
            served=None,
            arrived=monotonic(),
        )
        whole = [json.loads(each) for each in (reply.whole, kept.read_bytes())]
        for each in whole:  # the machine at that moment, where shown
            each.pop("resource_estimate", None)
        assert whole[0] == whole[1]
        assert sent.pop(0)[0].operation == "GOAL_SHOW"  # which goal the step is for, no part of it
        assert [each[:4] for each in sent] == [each[:4] for each in asked] != []
        assert {each[4] for each in sent} == {True} and {each[4] for each in asked} == {False}
        for told in (by_command, reply.answer):
            # Each call's own count, and the file the command saves its whole answer in.
            for own in ("request_id", "timing", "session_launches", "output_file"):
                told.pop(own, None)
            told["data"].pop("resource_estimate", None)  # the machine at that moment, where shown
            for part in (told, told["data"]):  # a line for the one, a call for the other
                for way in ("next_command", "next_commands", "next_requests"):
                    part.pop(way, None)
        # What the command asks on a line before its answer stands in the call's one answer.
        said = [line["ask_now"] for line in lines if "ask_now" in line]
        assert [reply.answer.pop(key) for key in ("ask_now",) if key in reply.answer] == said
        assert reply.answer == by_command
        sent.clear()


@pytest.mark.proves("local_application.a_first_uses_steps_run_under_its_yes")
def test_a_first_uses_lead_sends_its_steps_through_the_server_under_the_open_goal(
    live, tmp_path, monkeypatch
):
    """The step is the lead's own command, judged request by request: it runs for the session
    that leads the open first use, and for nobody else, no other step and no ended goal."""
    project, env, _ = _bound(live, tmp_path)
    env["CODEX_HOME"] = str(tmp_path / "codex-home")  # as the plugin's own entry passes it
    record = tmp_path / "codex-home/sessions/2026/12/24/rollout-lead-thread.jsonl"
    record.parent.mkdir(parents=True)
    turn = {"type": "turn_context", "payload": {"sandbox_policy": {"type": "read-only"}}}
    record.write_text(json.dumps(turn) + "\n", encoding="utf-8")
    goals = live.operations.goals
    now = [goals.clock()]
    monkeypatch.setattr(goals, "clock", lambda: now[0])
    goal_id = _led_first_use(goals, now[0])
    controls = {"command": "strategy-book controls", "package": "NO_SUCH_PACKAGE"}
    sent = []
    door = type(live.operations)
    execute = door.execute

    def kept(self, request, **given):
        sent.append((request.operation, REQUEST_PROVENANCE.get()))
        return execute(self, request, **given)

    monkeypatch.setattr(door, "execute", kept)

    async def replay():
        async with _installed(project, env, tmp_path / "lead.log") as wire:
            await wire.initialize("codex-mcp-client", "2025-06-18", {})

            async def step(thread, **given):
                reply = await wire.call(
                    "tools/call",
                    name="wait_task",
                    arguments={"step": given, "deadline_seconds": 60},
                    _meta={"threadId": thread},
                )
                return reply["result"]["structuredContent"] if "result" in reply else reply

            ran = await step("lead-thread", **controls)
            assert ran.get("failure_code") != "goal.lead_step_not_covered" and sent, ran
            assert [operation for operation, _ in sent] == ["GOAL_SHOW", "CONTROLS"]
            # Which goal the step is for is a read like any other; what it does is judged.
            assert [(p.session, p.lead_step) for _, p in sent] == [
                ("lead-thread", False),
                ("lead-thread", True),
            ]
            reply = await wire.call("resources/read", uri=ran["resource_uri"])
            whole = json.loads(reply["result"]["contents"][0]["text"])
            assert whole["failure_code"] == ran["failure_code"], whole
            assert sent[-1][1].goal_id == str(goal_id)  # as `--goal` names it for the command
            for wrong in (
                {"command": "strategy activate"},
                {"command": "network set"},
                {**controls, "package": "-h"},  # never an option of the command it runs
                {"command": "review continue", "dir": "--help"},
            ):
                refused = await step("lead-thread", **wrong)
                assert refused["failure_code"] == "local_client.call_invalid", refused
            unread = await step("lead-thread", command="strategy-book review")  # no package named
            assert unread["failure_code"] == "local_client.usage_invalid", unread
            folder = str(live.workspace / "output/review")
            await step("lead-thread", command="strategy-book review", package="NONE", dir=folder)
            asked = [said for operation, said in sent if operation == "ROAD_RUN"]
            assert asked and all(said.reads_only and said.lead_step for said in asked), sent
            for thread in ("reader-thread", "lead-thread"):
                if thread == "lead-thread":
                    now[0] += timedelta(hours=FIRST_USE_HOURS)  # the yes ends with its hours
                refused = await step(thread, **controls)
                assert refused["failure_code"] == "goal.lead_step_not_covered", refused
                way = refused["next_requests"]["next"]["mcp_tool"]["arguments"]
                assert way == {  # today's command, as the call the app asks the person about
                    "command": "strategy-book controls",
                    "fields": {"strategy_package_id": "NO_SUCH_PACKAGE"},
                }

    asyncio.run(replay())


def _closed_reflection_goal(live, vendor, session, kind, *, observed=True):
    operations = live.operations
    observer = live.activity
    declaration = {
        "title": "Question under review" if observed else "Question without a trace",
        "objective": "Document the held answer.",
        "kind": kind,
        "criteria": [{"criterion_id": "result", "text": "The answer is recorded."}],
    }
    provenance = RequestProvenance(vendor=vendor, session=session)
    request = Request(operation="GOAL_OPEN", goal_declaration=declaration)
    token = REQUEST_PROVENANCE.set(provenance)
    try:
        opening = observer.entered(request, caller="EXTERNAL_AUTOMATION") if observed else None
        opened = operations.goals.operate(request, "EXTERNAL_AUTOMATION", provenance)
        if opening is not None:
            observer.returned(opening, opened)
        goal_id = UUID(opened["goal_id"])
        goal = operations.goals.store.head(goal_id)
        assert goal is not None
        submit = Request(operation="GOAL_SUBMIT", goal_id=goal_id, goal_submission={})
        closing = observer.entered(submit, caller="EXTERNAL_AUTOMATION") if observed else None
        store, now = operations.goals.store, operations.goals.clock()
        terminal = _concluded(store, goal_id, now, "COMPLETE", vendor=vendor, session=session)
        if closing is not None:
            observer.returned(
                closing,
                {
                    "status": "COMPLETE",
                    "goal_id": str(goal_id),
                    "goal_hash": terminal.goal_hash,
                },
            )
        return terminal
    finally:
        REQUEST_PROVENANCE.reset(token)


def _reflection_road(live, vendor, session, *, daily=False, outcome="ENDED"):
    road = live.operations.roads.ledger
    task = uuid4()
    inputs = {"update_task_id" if daily else "book_task_id": str(task)}
    held = road.approve(
        EVIDENCE_REVIEW,
        inputs,
        caller="EXTERNAL_AUTOMATION",
        wake=None,
        requester={"agent_vendor": vendor, "agent_session": session},
    )
    _observe_reflection_task(live, vendor, session, task, Request(operation="CANCEL", task_id=task))
    if outcome is not None:
        refs = (
            {"status": "REVIEW_PUBLISHED", "publication": {"review_publication_hash": "a" * 64}}
            if outcome == "ENDED"
            else {"status": "REFUSED", "failure_code": "task_control.task_not_found"}
        )
        road.ended(held, outcome, refs)
    return held


def _observe_reflection_task(live, vendor, session, task, request, **result) -> None:
    token = REQUEST_PROVENANCE.set(RequestProvenance(vendor=vendor, session=session))
    try:
        observation = live.activity.entered(request, caller="EXTERNAL_AUTOMATION")
        assert observation is not None
        live.activity.returned(observation, {"task_id": str(task), **result})
    finally:
        REQUEST_PROVENANCE.reset(token)


def _reflection_tasks(live, vendor, session, monkeypatch):
    """Record a published review and a synchronous cancellation, with no worker return."""
    operations = live.operations
    registry = operations.workspace_session.task_control_registry
    kind = "chief_risk_officer.portfolio_review"
    recovering, completed, cancelled = uuid4(), uuid4(), uuid4()
    cancellation_hash = fixture_digest("cancelled review Task")
    records = {
        recovering: SimpleNamespace(task_kind=kind, lifecycle=TaskLifecycle.RECOVERY_REQUIRED),
        completed: SimpleNamespace(task_kind=kind, lifecycle=TaskLifecycle.SUCCEEDED),
        cancelled: SimpleNamespace(
            task_kind=kind, lifecycle=TaskLifecycle.CANCELLED, record_hash=cancellation_hash
        ),
    }
    submitter = SimpleNamespace(vendor=vendor, session=session, goal_id=None)
    task, submitted = registry.task, registry.submitted_by
    monkeypatch.setattr(registry, "task", lambda key: records[key] if key in records else task(key))
    monkeypatch.setattr(
        registry, "submitted_by", lambda key: submitter if key in records else submitted(key)
    )
    publication = ArtifactReference("PortfolioReviewPublication", fixture_digest("b"))
    owner = type(operations).recorded_review_artifact_reference
    monkeypatch.setattr(
        type(operations),
        "recorded_review_artifact_reference",
        lambda host, record: publication if record is records[completed] else owner(host, record),
    )
    submission = Request(
        operation="AGENT_ANSWER_SUBMIT",
        bundle_directory=str(live.workspace / "review"),
        agent_answer={},
    )
    _observe_reflection_task(live, vendor, session, completed, submission, status="RECORDED")
    history.fact(
        EVENT_ARTIFACT_VERIFIED,
        {
            "artifact_kind": publication.artifact_kind,
            "artifact_hash": publication.artifact_hash,
            "result_ref_hash": publication.artifact_hash,
            "availability": "AVAILABLE",
            "observation": {"task_id": str(completed)},
        },
        subject=("artifact", publication.artifact_hash),
        workspace=operations.goals.store.workspace_id,
    )
    _observe_reflection_task(live, vendor, session, cancelled, submission, status="RECORDED")
    _observe_reflection_task(
        live,
        vendor,
        session,
        cancelled,
        Request(operation="CANCEL", task_id=cancelled),
        lifecycle="CANCELLED",
        cancel_requested=True,
    )
    return recovering, completed, publication.artifact_hash, cancelled, cancellation_hash


@pytest.mark.proves("local_application.mcp_stdio_reaches_the_workspace_door")
@pytest.mark.parametrize("vendor", ["codex", "claude-code"])
def test_reflection_tools_read_terminal_questions_without_starting_work(
    live, read_only_live, tmp_path, vendor, monkeypatch, record_property
):
    """Both tools read the same terminal shapes without changing observations or Tasks."""
    project, env, _ = _bound(live, tmp_path)
    session = env["CODEX_THREAD_ID"]
    if vendor == "claude-code":
        binding = project / ".codex" / BINDING_NAME
        saved = json.loads(binding.read_bytes())
        binding.write_text(json.dumps({**saved, "host": vendor}), encoding="utf-8")
        env["CLAUDE_CODE_SESSION_ID"] = env.pop("CODEX_THREAD_ID")
        env["CLAUDECODE"] = "1"
    foreign_env = dict(env)
    foreign = "unrelated-session"
    variable = "CODEX_THREAD_ID" if vendor == "codex" else "CLAUDE_CODE_SESSION_ID"
    foreign_env[variable] = foreign
    slot = NativeResearchBinding.slot_path(project, (vendor, foreign))
    slot.parent.mkdir(parents=True, exist_ok=True)
    slot.write_text(
        json.dumps(
            {
                "host": vendor,
                "session_id": foreign,
                "workspace": str(live.workspace),
                "roles": ["research"],
            }
        ),
        encoding="utf-8",
    )

    first = _closed_reflection_goal(live, vendor, session, "FIRST_USE")
    goal = _closed_reflection_goal(live, vendor, session, "RESEARCH")
    untraced = _closed_reflection_goal(live, vendor, session, "RESEARCH", observed=False)
    other = _closed_reflection_goal(live, vendor, foreign, "RESEARCH")
    foreign_workspace_goal = _closed_reflection_goal(
        read_only_live, vendor, session, "RESEARCH", observed=False
    )
    daily = _reflection_road(live, vendor, session, daily=True)
    standalone = _reflection_road(live, vendor, session)
    failed = _reflection_road(live, vendor, session, outcome="REFUSED_AT_START")
    open_road = _reflection_road(live, vendor, session, outcome=None)
    recovering, published_task, publication_hash, cancelled_task, cancellation_hash = (
        _reflection_tasks(live, vendor, session, monkeypatch)
    )

    log = history.opened_log()
    assert log is not None

    def recorded():
        return log[0].read(
            "SELECT count(*) FROM event WHERE workspace_id=?",
            (first.workspace_id,),
        )[0][0]

    before = recorded()
    registry = live.operations.workspace_session.task_control_registry
    tasks = registry.tasks()

    reader = live.operations.read_question_digest
    assert reader is not None
    reads = []
    fixtures = []

    def read_once(scope):
        reads.append(scope.question_id)
        return reader(scope)

    monkeypatch.setattr(live.operations, "read_question_digest", read_once)

    async def replay():
        async with _installed(project, env, tmp_path / "reflection.log") as wire:
            await wire.initialize(vendor, "2025-06-18", {})
            for expected_kind, outcome, scope in (
                ("FIRST_USE", "COMPLETE", {"goal_id": str(first.goal_id)}),
                ("GOAL", "COMPLETE", {"goal_id": str(goal.goal_id)}),
                ("DAILY", "COMPLETE", {"road_id": daily}),
                ("REVIEW", "COMPLETE", {"road_id": standalone}),
                ("REVIEW", "FAILED", {"road_id": failed}),
            ):
                reads_before = len(reads)
                answer = await wire.tool("reflection_read", **scope)
                assert answer["status"] == "REFLECTION_READ", answer
                assert reads[reads_before:] == [next(iter(scope.values()))]
                fixtures.append(
                    {"request": {"operation": "REFLECTION_READ", **scope}, "response": answer}
                )
                digest = answer["digest"]
                assert (digest["question"]["kind"], digest["question"]["outcome"]) == (
                    expected_kind,
                    outcome,
                )
                assert digest["question"]["opening"] and digest["question"]["terminal"]
                assert digest["calls"]["host"] >= 1
                assert await wire.tool("reflection_read", **scope) == answer
            for scope, error in (
                ({"goal_id": str(untraced.goal_id)}, "observation.question_trace_unavailable"),
                (
                    {"goal_id": str(foreign_workspace_goal.goal_id)},
                    "observation.question_scope_invalid",
                ),
                ({"road_id": open_road}, "observation.question_open"),
                ({"task_id": str(recovering)}, "observation.question_open"),
            ):
                reads_before = len(reads)
                reply = await wire.call("tools/call", name="reflection_read", arguments=scope)
                answer = reply["result"]["structuredContent"]
                assert answer["failure_code"] == error
                assert len(reads) - reads_before == int(
                    error == "observation.question_trace_unavailable"
                )
                fixtures.append(
                    {"request": {"operation": "REFLECTION_READ", **scope}, "response": answer}
                )
            async with _installed(project, foreign_env, tmp_path / "other-reflection.log") as peer:
                await peer.initialize(vendor, "2025-06-18", {})
                reads_before = len(reads)
                other_answer, first_again = await asyncio.gather(
                    wire.tool("reflection_read", goal_id=str(other.goal_id)),
                    peer.tool("reflection_read", goal_id=str(first.goal_id)),
                )
                assert sorted(reads[reads_before:]) == sorted(
                    [str(first.goal_id), str(other.goal_id)]
                )
                assert other_answer["digest"]["question"]["id"] == str(other.goal_id)
                assert first_again == fixtures[0]["response"]
                for selected_goal, response in ((first, first_again), (other, other_answer)):
                    fixtures.append(
                        {
                            "request": {
                                "operation": "REFLECTION_READ",
                                "goal_id": str(selected_goal.goal_id),
                            },
                            "response": response,
                        }
                    )
            # The new tool issues neither a Workbench launch key nor a durable observation.
            assert recorded() == before
            scope = {"task_id": str(published_task)}
            (expected,) = log[0].read(
                "SELECT event_id FROM event WHERE type = 'artifact.verified' AND subject_id = ?"
                " AND json_extract(attrs, '$.observation.task_id') = ?",
                (publication_hash, scope["task_id"]),
            )
            answer = await wire.tool("reflection_read", **scope)
            assert answer["digest"]["question"]["result_ref"] == {
                "kind": "review",
                "reference": publication_hash,
            }
            assert answer["digest"]["question"]["terminal"] == expected[0]
            assert recorded() == before
            live.activity._record_wake(
                {"task_id": published_task, "lifecycle": "SUCCEEDED", "result": {"delivered": True}}
            )
            after_wake = recorded()
            assert after_wake == before + 1
            assert await wire.tool("reflection_read", **scope) == answer
            assert recorded() == after_wake
            fixtures.append(
                {"request": {"operation": "REFLECTION_READ", **scope}, "response": answer}
            )
            scope = {"task_id": str(cancelled_task)}
            (expected,) = log[0].read(
                "SELECT event_id FROM event WHERE type = 'product.operation'"
                " AND json_extract(attrs, '$.operation') = 'CANCEL' AND phase = 'completed'"
                " AND json_extract(attrs, '$.task_id') = ?",
                (scope["task_id"],),
            )
            answer = await wire.tool("reflection_read", **scope)
            question = answer["digest"]["question"]
            assert question["outcome"] == "CANCELLED"
            assert question["terminal"] == expected[0]
            assert question["result_ref"] == {"kind": "review", "reference": cancellation_hash}
            assert recorded() == after_wake
            live.activity._record_wake(
                {"task_id": cancelled_task, "lifecycle": "CANCELLED", "result": {"delivered": True}}
            )
            assert recorded() == after_wake + 1
            assert await wire.tool("reflection_read", **scope) == answer
            assert recorded() == after_wake + 1
            fixtures.append(
                {"request": {"operation": "REFLECTION_READ", **scope}, "response": answer}
            )
            for _ in range(2):
                answer = await wire.tool("goal_show", goal_id=str(first.goal_id))
                assert "reflect" not in (answer["next_requests"] or {})
                assert "next_requests.reflect" not in answer.get("omitted_sections", ())

    asyncio.run(replay())
    assert registry.tasks() == tasks
    record_property("reflection_wire", json.dumps({"host": vendor, "fixtures": fixtures}))


_STANCE: Final = {
    "update_task_id": str(uuid4()),
    "committee_role": "PM",
    "committee_key": "a" * 32,
    "committee_message": {"kind": "STANCE", "text": "The book stands."},
}
_TWO: Final = "local_client.workspace_one_of_two"
_REPLACED: Final = "local_client.workspace_replaced"
_UNVERIFIED: Final = "local_client.workspace_binding_unverified:native_bridge."


@pytest.mark.proves("local_application.a_change_goes_where_only_one_workspace_can_be_meant")
@pytest.mark.parametrize(
    ("served", "recorded", "binding", "read", "change"),
    [
        pytest.param(
            *("", "", "", "NO_WORKSPACE", "local_client.workspace_unbound"), id="nothing-stands"
        ),
        pytest.param("a", "", "", "served", "served", id="served"),
        pytest.param("new", "", "", "served", "served", id="served-a-new-folder"),
        pytest.param("", "a", "", "recorded", "recorded", id="recorded"),
        pytest.param("", "=a", "", "recorded", "recorded", id="the-one-that-stands"),
        pytest.param("a", "=b", "", "served", "served", id="served-beside-another"),
        pytest.param("a", "a", "", "served", "served", id="both-one-workspace"),
        pytest.param("a", "b", "", "served", _TWO, id="two-workspaces"),
        pytest.param("new", "b", "", "served", _TWO, id="a-new-folder-and-another"),
        pytest.param("a>b", "", "", "served", _REPLACED, id="the-served-folder-replaced"),
        pytest.param("a>b", "b", "", "served", _REPLACED, id="replaced-by-the-recorded-one"),
        pytest.param("a>", "a", "", "served", _REPLACED, id="the-served-folder-emptied"),
        pytest.param(
            *("a", "unreadable", "", "served"),
            "local_client.research_workspace_record_unreadable",
            id="an-unreadable-record",
        ),
        pytest.param(
            *("a", "a", "unreadable", "served", f"{_UNVERIFIED}binding_invalid"),
            id="an-unreadable-binding",
        ),
        pytest.param(
            *("a", "a", "another project's", "served", f"{_UNVERIFIED}project_mismatch"),
            id="another-projects-binding",
        ),
        pytest.param("a", "a", "own", "bound", "bound", id="bound"),
        pytest.param("a", "a", "the caller's", "served", "bound", id="bound-by-its-own-thread"),
    ],
)
def test_a_change_that_names_no_workspace_goes_where_only_one_can_be_meant(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    served: str,
    recorded: str,
    binding: str,
    read: str,
    change: str,
) -> None:
    """A read falls back on the workspace this server served, then on the project's. A change does
    only for a session with no binding, while the two hold one workspace by its id and the folder
    served still holds it; else it is refused, with each folder's own line that binds."""
    project, bound = tmp_path / "opened", tmp_path / "bound"
    folders = {"served": project / "served", "recorded": project / "recorded", "bound": bound}
    project.mkdir()

    def holds(folder: Path, name: str) -> None:
        manifest = folder / RESEARCH_WORKSPACE_MANIFEST_NAME
        manifest.unlink(missing_ok=True)
        if name:
            manifest.write_text(json.dumps({"workspace_id": name}), encoding="utf-8")

    for folder in folders.values():
        folder.mkdir()
    holds(folders["bound"], "c")
    started = None
    if served:
        first, moved, later = served.partition(">")
        holds(folders["served"], "" if first == "new" else first)
        started = mcp_stdio._Served.at(folders["served"])
        if moved:
            holds(folders["served"], later)
            started = mcp_stdio._Served.kept(started, folders["served"])  # a question asked since
    if recorded == "unreadable":
        (project / RESEARCH_WORKSPACE_RECORD).parent.mkdir(parents=True)
        (project / RESEARCH_WORKSPACE_RECORD).write_text("{}", encoding="utf-8")
    elif recorded:
        holds(folders["recorded"], recorded.strip("="))
        if not recorded.startswith("="):  # else it only stands in the project
            record_research_workspace(project, folders["recorded"])
    session, sender = str(uuid4()), None
    for name in ("CODEX_THREAD_ID", "CLAUDE_CODE_SESSION_ID", "CLAUDECODE"):
        monkeypatch.delenv(name, raising=False)
    if binding:
        host = "claude-code" if binding == "another project's" else "codex"
        settings = project / native_configuration(host)
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text("" if host == "codex" else "{}", encoding="utf-8")
        declare_project(project, host)
        if binding == "unreadable":
            kept = project / PROJECT_BINDING_FOLDER / BINDING_NAME
            kept.parent.mkdir(parents=True, exist_ok=True)
            kept.write_text("[]", encoding="utf-8")
        elif host == "codex":
            roles = ("alphalattice_cro",)
            bind_session(project, host="codex", session_id=session, workspace=bound, roles=roles)
        if binding == "the caller's":
            sender = ("codex", session)
        else:
            monkeypatch.setenv("CODEX_THREAD_ID", session)
    monkeypatch.chdir(project)
    reached: list[Path] = []

    class Reached(Exception):
        """The workspace a call opened its Host contact in; no Host serves here."""

    @contextmanager
    def bind(chosen: Path):
        reached.append(chosen)
        raise Reached
        yield

    host_of_any = SimpleNamespace(exchange=lambda _: ({"status": "ADMITTED"}, b"{}"))
    for name in ("attached", "LocalResearchClient"):
        monkeypatch.setattr(mcp_stdio, name, lambda *_, **__: host_of_any)
    monkeypatch.setattr(mcp_stdio, "workspace_connection_key", lambda _: None)

    @contextmanager
    def serves(chosen: Path):
        reached.append(chosen)
        yield

    def goes(send: Callable[[], Any]) -> str:
        reached.clear()
        try:
            reply = send()
        except Reached:
            return next(name for name, folder in folders.items() if folder == reached[0])
        answer = reply.answer
        if reached:  # a change that named none says where it went
            went = next(name for name, folder in folders.items() if folder == reached[0])
            shown = mcp_stdio._tool_result(reply, mcp_stdio._Resources(tmp_path)).structured_content
            unnamed = reply.sent["operation"] not in READ_OPERATIONS and went != "bound"
            assert shown.get("workspace") == (str(reached[0]) if unnamed else None)
            return went
        if "failure_code" not in answer:
            return answer["status"]
        ways = answer.get("next_commands") or {}
        if answer["failure_code"] in (_TWO, _REPLACED):
            known = {"served"} | ({"recorded"} if recorded else set())
            assert ways.keys() == known, answer
            for name, line in ways.items():
                assert str(folders[name]) in answer["detail"] and line.endswith("session bind")
                call = tool_lines.as_call(line, tool_lines.Door())["mcp_tool"]
                assert call["arguments"]["workspace"] == str(folders[name]), call
        return answer["failure_code"]

    def by_command(tool: str, words: str, fields: dict[str, Any]) -> str:
        thread = sender[1] if sender else None
        return goes(
            lambda: mcp_stdio._command_call(
                tool,
                {"command": words, "fields": fields},
                None,
                bind,
                line=run_line,
                thread=thread,
                served=started,
                arrived=monotonic(),
                host="codex",
            )
        )

    def sent(name: str, arguments: dict[str, Any]) -> str:
        document = tool_request(name, arguments)
        return goes(
            lambda: mcp_stdio._request(None, serves, document, served=started, sender=sender)
        )

    assert sent("workspace_show", {}) == read
    assert sent("committee_submit", _STANCE) == change
    if served or recorded:  # with neither, the line itself says what it needs one for
        assert by_command("read", "workspace show", {}) == read
        assert by_command("run", "committee submit", _STANCE) == change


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
    served.mkdir()
    named.mkdir()

    class Reached(Exception):
        """The workspace an exchange opened its Host contact in; no Host serves here."""

    @contextmanager
    def bind(chosen: Path):
        reached.append(chosen)
        raise Reached
        yield

    wait = tool_request("wait_task", {"task_id": str(uuid4()), "deadline_seconds": 5})
    started_here = mcp_stdio._Served.at(served)
    for chosen in (None, named):
        with pytest.raises(Reached):
            mcp_stdio._request(chosen, bind, wait, deadline=monotonic() + 5, served=started_here)
    assert reached == [served, named]

    monkeypatch.chdir(tmp_path)
    overview = tool_request("workspace_show", {})
    assert mcp_stdio._request(None, bind, overview).answer["status"] == "NO_WORKSPACE"
    change = tool_request("task_cancel", {"task_id": str(uuid4())})
    unbound = mcp_stdio._request(None, bind, change).answer
    assert unbound["failure_code"] == "local_client.workspace_unbound"
    assert "serve_workspace" in unbound["detail"]
    serve = unbound["next_requests"]["serve"]["mcp_tool"]
    assert serve["name"] == "serve_workspace"  # with the folder it opens, else it is refused
    assert serve["arguments"] == {"workspace": str(tmp_path / "workspaces" / "my-research")}
    # A sentence needs no workspace, and one that does not open takes nothing from its answer.
    asked = "How much could I lose with these positions?"
    bare = mcp_stdio._looked_up(None, bind, asked, served=None)
    assert "portfolio" in [one.get("family") for one in bare["found"]]

    record_research_workspace(tmp_path, named)
    (named / RESEARCH_WORKSPACE_MANIFEST_NAME).write_text("{}", encoding="utf-8")
    (served / RESEARCH_WORKSPACE_MANIFEST_NAME).write_text("{}", encoding="utf-8")
    for selection, read in (
        (None, overview),
        (None, tool_request("research_update_show", {})),
        (served, overview),
    ):
        with pytest.raises(Reached):
            mcp_stdio._request(selection, bind, read)
    assert reached[-3:] == [named, named, served]

    @contextmanager
    def ended(chosen: Path):
        """The later session's usual state: the Host ended with the session that started it."""
        raise mcp_stdio.LocalResearchClientError("local_client.service_not_running")
        yield

    # The project's recorded workspace is offered to this server's own tool. A workspace the
    # session named keeps the launch line.
    assert mcp_stdio._looked_up(named, ended, asked, served=None) == bare
    refused = mcp_stdio._request(None, ended, overview).answer
    assert refused["failure_code"] == "local_client.service_not_running"
    assert refused["next_requests"]["serve"]["mcp_tool"] == {
        "server": "alphalattice",
        "name": "serve_workspace",
        "arguments": {"workspace": str(named)},
    }
    launch = mcp_stdio._request(served, ended, overview).answer
    assert "serve" in launch["next_requests"]["serve"]["argv"], launch
    missing = tmp_path / "missing"
    cases = {
        "wait_task": {"task_id": str(uuid4()), "deadline_seconds": 17.25},
        "resolve_data_issue": {
            "task_id": str(uuid4()),
            "data_issue_case_token": fixture_digest("a"),
            "data_issue_evidence_hash": fixture_digest("b"),
            "data_issue_option_id": "retain_isolated_raw_move_with_caveat",
            "data_issue_option_hash": fixture_digest("c"),
        },
    }
    for name, arguments in cases.items():
        document = tool_request(name, arguments)
        refused = mcp_stdio._request(missing, bind, document, tool=(name, arguments)).answer
        assert refused["failure_code"] == "local_client.workspace_absent"
        offered = refused["next_requests"]["retry"]["mcp_tool"]
        expected = {**arguments, "workspace": str(named.resolve())}
        assert offered == {"server": "alphalattice", "name": name, "arguments": expected}
        assert "workspace" not in tool_request(name, offered["arguments"])
        wrong = {**arguments, "workspace": str(tmp_path.parent / "outside")}
        denied = mcp_stdio._request(missing, bind, document, tool=(name, wrong)).answer
        assert denied["failure_code"] == "local_client.workspace_absent"
        assert denied["next_requests"]["retry"]["mcp_tool"] == offered
        with pytest.raises(Reached):
            mcp_stdio._request(missing, bind, document, tool=(name, offered["arguments"]))
    assert reached == [served, named, named, named, served, named, named]

    (tmp_path / RESEARCH_WORKSPACE_RECORD).write_text("{}", encoding="utf-8")
    refused = mcp_stdio._request(None, bind, overview).answer
    assert refused["failure_code"] == "local_client.research_workspace_record_unreadable"
    assert str(tmp_path) in refused["detail"]
    assert reached == [served, named, named, named, served, named, named]


@pytest.mark.proves("local_application.a_refused_form_is_told_in_the_answer")
def test_a_refused_form_is_answered_with_a_call_that_its_tool_takes() -> None:
    """The answer is a result, as any refusal is, and its card's example can be sent as it is."""
    resources, refused = mcp_stdio._Resources(Path()), FormRefused("local_client.call_invalid", "-")
    for name in mcp_stdio.TOOLS:
        reply = mcp_stdio._OwnerReply(mcp_stdio._form_answer(name, refused))
        result = mcp_stdio._tool_result(reply, resources, name=name)
        answer = result.structured_content
        assert result.is_error and answer["detail"] == "-", name
        assert len(result.content[0].text) < mcp_stdio._SUMMARY_BYTES, name
        ((tool, call),) = ((t, c) for t, c in answer["card"]["example"].items() if t != "line")
        mcp_stdio.tool_request(tool, call)
