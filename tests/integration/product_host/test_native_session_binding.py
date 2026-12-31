"""Prospective native attachment metadata is written by the served workspace Host."""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
import threading
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest

from alphalattice.capabilities.domain_contracts.project_layout import command_prefix
from alphalattice.control.product_host.composition.local_web_session import LocalPortfolioWebSession
from alphalattice.interface.local_application import cli
from alphalattice.interface.local_application.cli_contract import client_refusal
from alphalattice.interface.local_application.client import LocalResearchClient, lead_readings
from alphalattice.interface.local_application.native_bridge import (
    BINDING_NAME,
    NativeBridgeError,
    NativeResearchBinding,
    autobind_root,
    setup_reading,
)
from alphalattice.interface.local_application.native_setup import (
    PROJECT_DECLARATION_NAME,
    agent_setup,
    bind_session,
    declare_project,
    files_unavailable,
)
from alphalattice.interface.local_application.request_offers import join, shell
from tests.portfolio_strategy_lab.cli_support import _agent_project, _session_cli
from tests.portfolio_strategy_lab.host_requests import _json, _request
from tests.portfolio_strategy_lab.local_web_support import _manifest, _resolved, _Resolver

pytestmark = pytest.mark.usefixtures("native_host_services")

ROOT = Path(__file__).resolve().parents[3]


def _lead_usage_file(tmp_path, monkeypatch):
    """A labelled synthetic host Session file, never a supplied usage claim."""
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "synthetic-claude"))
    path = tmp_path / "synthetic-claude/projects/fixture-project/fixture-parent.jsonl"
    path.parent.mkdir(parents=True)
    record = {
        "type": "assistant",
        "timestamp": datetime.now(UTC).isoformat(),
        "message": {
            "id": "synthetic-response-1",
            "model": "claude-sonnet-5-5",
            "role": "assistant",
            "content": [{"type": "text", "text": "SECRET-SYNTHETIC-CONVERSATION"}],
            "usage": {
                "input_tokens": 7,
                "output_tokens": 3,
                "cache_read_input_tokens": 2,
                "cache_creation_input_tokens": 1,
            },
        },
    }
    path.write_bytes((json.dumps(record) + "\n").encode())
    return path


@pytest.mark.parametrize("problem", ("counts", "path", "child", "missing_telemetry"))
def test_lead_usage_request_accepts_no_claims_and_keeps_missing_usage_visible(
    live,
    tmp_path,
    monkeypatch,
    problem,
):
    """P2: the narrow read door names absence and admits neither supplied counts nor child ids."""
    project = _project(live, "claude-code")
    _session(monkeypatch, "claude-code")
    _lead_usage_file(tmp_path, monkeypatch)
    client = LocalResearchClient(live.workspace)
    assert (
        client.bind_native_session(project, usage="off" if problem == "off" else "read")["status"]
        == "BOUND"
    )
    event = {"source": "native_usage_read"}
    if problem == "counts":
        event["input_tokens"] = 999
    elif problem == "path":
        event["transcript_path"] = "SECRET-PATH"
    elif problem == "child":
        _session(monkeypatch, "claude-code", "synthetic-child")
    answer = client.publish_native_event(project, event)
    if problem == "missing_telemetry":
        assert answer == {
            "status": "UNAVAILABLE",
            "reason": "native_bridge.lead_usage_not_observed",
        }
    else:
        assert answer["status"] == "REFUSED"
    _session(monkeypatch, "claude-code")
    assert client.read_external()["items"] == []
    assert "SECRET-PATH" not in json.dumps(answer)


def _project(live, host: str) -> Path:
    project = live.workspace.parent
    if host == "codex":
        directory, declaration = ".codex", "config.toml"
    else:
        directory, declaration = ".claude", "settings.json"
        cards = project / directory / "agents"
        cards.mkdir(parents=True)
        card = "alphalattice_cro.md"
        (cards / card).write_bytes((ROOT / directory / "agents" / card).read_bytes())
    target = project / directory
    target.mkdir(exist_ok=True)
    (target / declaration).write_bytes((ROOT / directory / declaration).read_bytes())
    declare_project(project, host)
    return project


def _research(live: LocalPortfolioWebSession, folder: Path) -> list[str]:
    """A research command: a book run on an empty spec (an operational one opens no goal)."""
    (folder / "spec.yaml").write_text("{}", encoding="utf-8")
    return [
        "--workspace",
        str(live.workspace),
        "strategy-book",
        "run",
        "--file",
        str(folder / "spec.yaml"),
    ]


def _session(monkeypatch, host: str, session: str | None = "fixture-parent") -> None:
    monkeypatch.delenv("CODEX_THREAD_ID", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    if session is not None:
        monkeypatch.setenv(
            "CODEX_THREAD_ID" if host == "codex" else "CLAUDE_CODE_SESSION_ID", session
        )


@pytest.mark.parametrize("host", ("codex", "claude-code"))
def test_session_bind_uses_the_host_writer_and_never_claims_attachment(
    live, monkeypatch, capsys, host, tmp_path
):
    project = _project(live, host)
    _session(monkeypatch, host)
    monkeypatch.chdir(live.workspace)
    binding_path = project / ".codex" / BINDING_NAME
    opening = Path.open
    calling_thread = threading.get_ident()

    def agent_cannot_write(path, mode="r", *args, **kwargs):
        if path == binding_path and "x" in mode and threading.get_ident() == calling_thread:
            raise PermissionError(13, "fixture sandbox denial", str(path))
        if path.parent == project / ".codex" and any(flag in mode for flag in "wxa+"):
            assert threading.get_ident() != calling_thread
        return opening(path, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", agent_cannot_write)
    output = tmp_path / "bind-answer.json"
    assert (
        cli.main(
            [
                "--lang",
                "zh",
                "--workspace",
                str(live.workspace),
                "session",
                "bind",
                "--output",
                str(output),
            ],
            serve=lambda _: 99,
        )
        == 0
    )
    answer = json.loads(capsys.readouterr().out)
    assert answer["status"] == "BOUND"
    assert "workbench" not in answer
    assert "workbench" not in json.loads(output.read_bytes())
    assert answer["detail"]
    assert answer["data"]["project"] == str(project)
    # No hook exists to trust or attach: the answer claims neither.
    assert "host_trust" not in answer["data"] and "foreground_attachment" not in answer["data"]
    assert answer["data"]["attachment_preflight"]["failure_code"] is None
    assert answer["data"]["attachment_preflight"]["missing"] == []
    assert "native_proof" not in answer["data"]["attachment_preflight"]
    assert (
        "prospective_observation_checkpoint"
        not in answer["data"]["attachment_preflight"]["missing"]
    )
    binding = NativeResearchBinding.read(project)
    assert (binding.host, binding.session_id, binding.workspace) == (
        host,
        "fixture-parent",
        live.workspace,
    )
    assert binding.observation_started_at.tzinfo is not None
    before = binding_path.read_bytes()
    client = LocalResearchClient(live.workspace)
    assert client.bind_native_session(project)["status"] == "BOUND"
    assert binding_path.read_bytes() == before
    _session(monkeypatch, host, "another-session")
    assert client.bind_native_session(project)["status"] == "BOUND"
    another = NativeResearchBinding.read(project, session=(host, "another-session"))
    assert another.session_id == "another-session"
    assert another.workspace == binding.workspace
    assert NativeResearchBinding.read(project, session=(host, "fixture-parent")) == binding
    assert binding_path.read_bytes() == before
    assert _json(live, "/api/activity/external")["items"] == []


@pytest.mark.parametrize(
    "problem",
    (
        "outside",
        "symlink",
        "declaration_symlink",
        "marker_symlink",
        "marker_missing",
        "marker_corrupt",
        "marker_wrong_host",
        "payload_session",
        "no_session",
    ),
)
@pytest.mark.parametrize("host", ("codex", "claude-code"))
def test_host_bind_refuses_unadmitted_paths_and_session_fields(live, monkeypatch, problem, host):
    project = _project(live, host)
    _session(monkeypatch, host)
    directory = ".codex" if host == "codex" else ".claude"
    declaration = "config.toml" if host == "codex" else "settings.json"
    marker = project / directory / PROJECT_DECLARATION_NAME
    payload = {"project": str(project)}
    expected = "native_bridge.project_mismatch"
    if problem == "outside":
        payload["project"] = str(project.parent / "other-project")
    elif problem in {"symlink", "declaration_symlink", "marker_symlink"}:
        is_symlink = Path.is_symlink
        alias = (
            project
            if problem == "symlink"
            else marker
            if problem == "marker_symlink"
            else project / directory / declaration
        )
        monkeypatch.setattr(Path, "is_symlink", lambda path: path == alias or is_symlink(path))
        expected = (
            "native_bridge.project_path_invalid"
            if problem == "symlink"
            else "native_bridge.configuration_path_invalid"
        )
    elif problem.startswith("marker_"):
        expected = "native_bridge.configuration_path_invalid"
        if problem == "marker_missing":
            marker.unlink()
            expected = "native_bridge.project_declaration_missing"
        elif problem == "marker_corrupt":
            marker.write_bytes(b"{broken")
        else:
            document = json.loads(marker.read_bytes())
            document["host"] = "claude-code" if host == "codex" else "codex"
            marker.write_text(json.dumps(document), encoding="utf-8")
    elif problem == "payload_session":
        payload["session_id"] = "invented"
        expected = "native_bridge.request_invalid"
    else:
        _session(monkeypatch, host, None)
        expected = "local_client.session_unnamed"
    answer, _ = LocalResearchClient(live.workspace)._exchange("/api/client/session/bind", payload)
    if (host, problem) == ("codex", "marker_missing"):
        # A Codex project its sandbox keeps from declaring: the bind is kept in the workspace's
        # own folder, where its first research request would bind it, never the named path.
        assert answer["session_binding"]["status"] == "BOUND_IN_WORKSPACE", answer
        kept = autobind_root(live.workspace)
        assert NativeResearchBinding.read(kept, session=(host, "fixture-parent")) is not None
        assert not (project / ".codex" / BINDING_NAME).exists()
        return
    assert answer["status"] == "REFUSED"
    assert answer["failure_code"] == expected
    assert answer.get("error_info", {}).get("reason") == expected
    assert not (project / ".codex" / BINDING_NAME).exists()


@pytest.mark.proves("composition.session_observation_attribution")
@pytest.mark.parametrize("held", [False, True])
@pytest.mark.parametrize("read_denied", [False, True])
def test_a_project_binding_a_sandbox_denies_is_kept_in_the_workspace_and_said(
    live, monkeypatch, capsys, tmp_path, held, read_denied
):
    """A sandbox fallback stays disclosed after memo eviction and transient binding read denial."""
    from alphalattice.interface.local_application import native_setup

    project = _project(live, "codex")
    if held:  # another Session already holds the project's first binding file
        bind_session(project, host="codex", session_id="holder", workspace=live.workspace)
    _session(monkeypatch, "codex", "sandboxed")
    binding_path = project / ".codex" / BINDING_NAME
    root = native_setup.autobind_root(live.workspace)
    read_blocked = block_workspace_read = False
    project_sessions = {"sandboxed", "memo-other", "explicit", "nowhere"}

    def deny_binding(candidate, *, host, session_id, workspace, **kwargs):
        if host == "codex" and workspace == live.workspace:
            if candidate == project and session_id in project_sessions:
                path = (
                    NativeResearchBinding.slot_path(project, (host, session_id))
                    if held
                    else binding_path
                )
                raise PermissionError(13, "secret fixture exception text", str(path))
            if candidate == root and session_id == "nowhere":
                path = NativeResearchBinding.slot_path(root, (host, session_id))
                raise PermissionError(13, "secret fixture exception text", str(path))
        return bind_session(
            candidate, host=host, session_id=session_id, workspace=workspace, **kwargs
        )

    monkeypatch.setattr(native_setup, "bind_session", deny_binding)
    read_binding, reads = native_setup.session_binding, []

    def rehydrate(candidate, workspace, session):
        reads.append((candidate, workspace, session))
        if read_blocked and session == ("codex", "sandboxed"):
            if (candidate, workspace) == (project, None) and held:
                raise NativeBridgeError("native_bridge.binding_unreadable")
            if (candidate, workspace) == (None, live.workspace) and block_workspace_read:
                raise NativeBridgeError("native_bridge.binding_unreadable")
        return read_binding(candidate, workspace, session)

    monkeypatch.setattr(native_setup, "session_binding", rehydrate)
    native_setup.configure_binding_memo(capacity=1)
    try:
        for block_read in (False, True) if read_denied else (False,):
            read_blocked = block_read
            for index, session in enumerate(("sandboxed", "memo-other", "sandboxed")):
                if index == 2:
                    reads.clear()
                _session(monkeypatch, "codex", session)
                cli.main(_research(live, tmp_path), serve=lambda _: 99)
                answer = json.loads(capsys.readouterr().out)
                data = answer["data"]
                assert isinstance(data, dict), answer
                notice = data["session_binding"]
                assert notice["status"] == "BOUND_IN_WORKSPACE", notice
                assert notice["next_action"] == "NAME_THE_WORKSPACE_ON_EACH_COMMAND"
        key = ("codex", "sandboxed")
        assert reads == [(project, None, key), (None, live.workspace, key)]
        native_setup.configure_binding_memo(capacity=1)
        block_workspace_read = True
        for block_read in (True, False):
            read_blocked = block_read
            cli.main(_research(live, tmp_path), serve=lambda _: 99)
            answer = json.loads(capsys.readouterr().out)
            recovered = answer["data"]
            assert isinstance(recovered, dict), answer
        assert recovered.get("session_binding", {}).get("status") == "BOUND_IN_WORKSPACE"
    finally:
        native_setup.configure_binding_memo()
    assert NativeResearchBinding.read(root, session=("codex", "sandboxed")) is not None
    # Compare an identified caller with a sessionless caller of the same bound workspace.
    client = LocalResearchClient(live.workspace)
    declaration = {
        "title": "Session evidence",
        "objective": "Assess attribution",
        "kind": "FIRST_USE",
        "target_date": "2026-11-02",
        "criteria": [{"criterion_id": "done", "text": "Check."}],
        "deliverables": [{"deliverable_id": "result", "kind": "RESULT", "description": "It"}],
    }
    _session(monkeypatch, "codex", "sandboxed")
    named_goal = client.request({"operation": "GOAL_OPEN", "goal_declaration": declaration})
    assert named_goal["status"] == "GOAL_SAVED"
    assert named_goal.get("session_binding", {}).get("status") == "BOUND_IN_WORKSPACE"
    _session(monkeypatch, "codex", None)
    anonymous_goal = client.request(
        {"operation": "GOAL_OPEN", "goal_declaration": {**declaration, "kind": "REVIEW"}}
    )
    assert anonymous_goal["status"] == "GOAL_SAVED"
    rows = [
        row["payload"]["subject"]
        for row in client.activity(limit=200)["items"]
        if row["payload"].get("operation") == "GOAL_OPEN"
        and row["payload"].get("phase") == "RETURNED"
    ]
    named = next(row for row in rows if row.get("goal_id") == named_goal["goal_id"])
    anonymous = next(row for row in rows if row.get("goal_id") == anonymous_goal["goal_id"])
    assert named.get("agent_session") == "sandboxed" and named.get("agent_vendor") == "codex"
    question = next(
        question
        for question in named["person_questions"]
        if question["code"] == "network.daily_updates"
    )
    assert question["catalog_hash"] == named_goal["person_questions"][0]["catalog_hash"]
    assert question["references"]["agent_session"] == "sandboxed"
    assert question["references"]["goal_id"] == named_goal["goal_id"]
    assert question["references"]["goal_hash"] == named_goal["goal_hash"]
    assert question["references"]["workspace_id"] == live.workspace_manifest.workspace_id
    assert question["references"]["operation_ref"]
    assert anonymous.get("agent_session") is None and anonymous.get("agent_vendor") is None
    recent = client.activity_recent()["groups"]
    named_group = next(group for group in recent if group["goal_id"] == named_goal["goal_id"])
    anonymous_group = next(
        group for group in recent if group["goal_id"] == anonymous_goal["goal_id"]
    )
    assert named_group["agent"] == {"vendor": "codex", "session_id": "sandboxed"}
    assert named_group["agent_attribution"] == "RECORDED"
    assert anonymous_group["agent"] is None and anonymous_group["agent_attribution"] == "UNKNOWN"
    product = client.read_external(native_session_id="sandboxed")["product_items"]
    shown = [item["payload"]["subject"].get("goal_id") for item in product]
    assert named_goal["goal_id"] in shown and anonymous_goal["goal_id"] not in shown
    _session(monkeypatch, "codex", "sandboxed")
    _usage_files(tmp_path, monkeypatch, "sandboxed")
    _usage_observation(live, "codex", "sandboxed")
    monkeypatch.chdir(live.workspace.parent)  # the workspace named relatively, as the guide does
    named_here = Path(live.workspace.name)
    (reading,) = lead_readings(Path.cwd(), dict(os.environ), workspace=named_here)
    assert reading["status"] == "DELIVERED", reading
    assert (
        cli.main(["--workspace", str(live.workspace), "session", "unbind"], serve=lambda _: 99) == 0
    )
    assert json.loads(capsys.readouterr().out)["status"] == "DETACHED"
    _session(monkeypatch, "codex", "explicit")  # an explicit bind takes the same way
    answer = LocalResearchClient(live.workspace).bind_native_session(project)
    assert answer["next_action"] == answer["session_binding"]["next_action"], answer
    assert "secret fixture exception text" not in json.dumps(answer)
    assert binding_path.exists() == held
    _session(monkeypatch, "codex", "nowhere")  # neither folder writable: said, never silent
    cli.main(_research(live, tmp_path), serve=lambda _: 99)  # its exit follows the first Task
    notice = json.loads(capsys.readouterr().out)["data"]["session_binding"]
    assert (notice["status"], notice["next_action"]) == (
        "NOT_BOUND",
        "ASK_THE_PERSON_TO_SERVE_FROM_A_WRITABLE_SHELL",
    )
    outside = PermissionError(13, "secret", str(project.parent / "outside-private-file"))
    assert "path" not in files_unavailable(outside, project=project)


@pytest.mark.parametrize("host", ("codex", "claude-code"))
def test_two_named_sessions_keep_their_own_workspace_and_detach_only_their_slot(
    live, monkeypatch, capsys, host
):
    """Two named sessions keep their own workspace and detach only their slot."""
    project = _project(live, host)
    second_workspace = project / "second-workspace"
    second_workspace.mkdir()
    second_host = LocalPortfolioWebSession(
        workspace=second_workspace,
        workspace_manifest=_manifest("qa-native-second"),
        resolver=_Resolver(_resolved()),
    )
    second_host.start()
    try:
        monkeypatch.chdir(project)

        def run(session, *line):
            _session(monkeypatch, host, session)
            code = cli.main(list(line), serve=lambda _: 99)
            return code, json.loads(capsys.readouterr().out)

        assert run("fixture-first", "--workspace", str(live.workspace), "session", "bind")[0] == 0
        first = NativeResearchBinding.read(project, session=(host, "fixture-first"))
        first_before = first.record_path(project).read_bytes()
        assert (
            run("fixture-second", "--workspace", str(second_workspace), "session", "bind")[0] == 0
        )
        second = NativeResearchBinding.read(project, session=(host, "fixture-second"))
        second_before = second.record_path(project).read_bytes()
        assert second.workspace == second_workspace
        assert first.record_path(project).read_bytes() == first_before
        _usage_observation(live, host, "fixture-first")
        _session(monkeypatch, host, "fixture-first")
        first_client = LocalResearchClient(live.workspace)
        reading = first_client.publish_native_event(project, {"source": "native_usage_read"})
        assert reading["status"] == "DELIVERED", reading
        # Equal native ids in the other Host must never enter this workspace's activity.
        _usage_observation(second_host, host, "fixture-first", output_tokens=999)
        reading = first_client.publish_native_event(project, {"source": "native_usage_read"})
        assert reading["status"] == "DELIVERED", reading
        assert {
            row["payload"]["subject"]["output_tokens"]
            for row in first_client.read_external()["items"]
        } == {"4" if host == "codex" else "3"}
        for session, workspace in (
            ("fixture-first", live.workspace),
            ("fixture-second", second_workspace),
        ):
            code, answer = run(session, "task", "list")
            assert (code, answer["outcome"]) == (0, "OK"), answer
            assert answer["context"]["workspace_from"] == "BINDING"
            assert answer["context"]["workspace"] == str(workspace)
        code, removed = run("fixture-first", "session", "unbind")
        assert (code, removed["data"]["status"]) == (0, "DETACHED")
        assert removed["data"]["session_id"] == "fixture-first"
        assert removed["data"]["research_unchanged"] is True
        assert second.record_path(project).read_bytes() == second_before
        assert NativeResearchBinding.read(project, session=(host, "fixture-first")) is None
        code, answer = run("fixture-second", "task", "list")
        assert (code, answer["context"]["workspace"]) == (0, str(second_workspace))
        code, refused = run("fixture-first", "session", "unbind")
        assert (code, refused["failure_code"]) == (
            2,
            "local_client.session_unbind_refused:native_bridge.session_mismatch",
        )
        assert second.record_path(project).read_bytes() == second_before
    finally:
        second_host.stop()


def test_two_hosts_with_the_same_session_text_have_separate_sources_and_detach(
    live, tmp_path, monkeypatch, capsys
):
    """P2-NH: a Session identifier alone grants no other host's binding or public source."""
    project = _project(live, "codex")
    _project(live, "claude-code")
    monkeypatch.chdir(project)
    client = LocalResearchClient(live.workspace)
    session = "fixture-shared-text"
    _usage_files(tmp_path, monkeypatch, session)
    bindings = {}
    for host in ("codex", "claude-code"):
        _session(monkeypatch, host, session)
        assert client.bind_native_session(project)["status"] == "BOUND"
        binding = NativeResearchBinding.read(project, session=(host, session))
        bindings[host] = binding
        assert (binding.host, binding.session_id) == (host, session)
        _usage_observation(live, host, session)
        reading = client.publish_native_event(project, {"source": "native_usage_read"})
        assert reading["status"] == "DELIVERED", reading
    rows = client.read_external()["items"]
    assert len(rows) == 2
    assert {row["source_id"].partition(":")[0] for row in rows} == {
        "codex-native",
        "claude-code-native",
    }
    assert {row["payload"]["subject"]["native_host"] for row in rows} == {"codex", "claude-code"}
    other_before = bindings["claude-code"].record_path(project).read_bytes()
    _session(monkeypatch, "codex", session)
    assert cli.main(["session", "unbind"], serve=lambda _: 99) == 0
    answer = json.loads(capsys.readouterr().out)
    assert answer["data"]["host"] == "codex"
    assert bindings["claude-code"].record_path(project).read_bytes() == other_before
    assert NativeResearchBinding.read(project, session=("codex", session)) is None
    assert (
        NativeResearchBinding.read(project, session=("claude-code", session))
        == bindings["claude-code"]
    )
    assert len(client.read_external()["items"]) == 2


@pytest.mark.parametrize("host", ("codex", "claude-code"))
@pytest.mark.parametrize("changed", ("workspace", "usage", "roles", "workspace_alias"))
def test_exact_session_retry_keeps_checkpoint_and_refuses_changed_scope(
    live, monkeypatch, host, changed
):
    """A new slot does not weaken the same Session's immutable admitted scope."""
    project = _project(live, host)
    _session(monkeypatch, host)
    assert bind_session(project, host=host, session_id="fixture-parent", workspace=live.workspace)
    binding = NativeResearchBinding.read(project, session=(host, "fixture-parent"))
    before = binding.record_path(project).read_bytes()
    assert bind_session(project, host=host, session_id="fixture-parent", workspace=live.workspace)
    assert NativeResearchBinding.read(project, session=(host, "fixture-parent")) == binding
    assert binding.record_path(project).read_bytes() == before
    workspace, usage = live.workspace, "read"
    if changed == "workspace":
        workspace = project / "other-workspace"
        workspace.mkdir()
    elif changed == "usage":
        usage = "off"
    elif changed == "roles":
        if host == "claude-code":
            (project / ".claude/agents/alphalattice_cro.md").unlink()
        else:
            (project / ".codex/config.toml").write_text(
                '[agents.alphalattice_cro]\nconfig_file = "agents/alphalattice_cro.toml"\n',
                encoding="utf-8",
            )
    else:
        alias = project / "alias-child"
        alias.mkdir()
        workspace = alias / ".." / live.workspace.name
    code = (
        "binding_path_invalid" if changed == "workspace_alias" else "existing_configuration_differs"
    )
    with pytest.raises(NativeBridgeError, match=code):
        bind_session(
            project, host=host, session_id="fixture-parent", workspace=workspace, usage=usage
        )
    assert binding.record_path(project).read_bytes() == before


@pytest.mark.parametrize("relation", ("parented", "foreign", "off"))
def test_a_child_is_served_by_its_ancestry_but_never_reads_its_leads_usage(
    live, tmp_path, monkeypatch, relation
):
    """A Codex child's command works in its recorded parent's workspace; it asks for no
    reading, which is the bound Session's own milestone, and a foreign or OFF binding never
    adopts it."""

    project = _project(live, "codex")
    parent, child = str(UUID(int=1001)), str(UUID(int=1002))
    home = tmp_path / "synthetic-codex-home"
    day = home / "sessions/2026/10/06"
    day.mkdir(parents=True)
    spawn = {
        "parent_thread_id": str(UUID(int=1999)) if relation == "foreign" else parent,
        "agent_role": "alphalattice_cro",
    }
    header = {"id": child, "source": {"subagent": {"thread_spawn": spawn}}}
    (day / f"rollout-2026-10-06T00-00-00-{child}.jsonl").write_text(
        json.dumps({"type": "session_meta", "payload": header}) + "\n", encoding="utf-8"
    )
    monkeypatch.setenv("CODEX_HOME", str(home))
    _session(monkeypatch, "codex", parent)
    client = LocalResearchClient(live.workspace)
    assert (
        client.bind_native_session(project, usage="off" if relation == "off" else "read")["status"]
        == "BOUND"
    )
    binding = NativeResearchBinding.read(project, session=("codex", parent))
    before = binding.record_path(project).read_bytes()
    _session(monkeypatch, "codex", child)
    answer = client.publish_native_event(project, {"source": "native_usage_read"})
    assert answer["status"] == "REFUSED"
    assert answer["failure_code"] == (
        "native_bridge.event_scope_invalid" if relation == "parented" else "native_bridge.not_bound"
    )
    assert client.read_external()["items"] == []
    assert binding.record_path(project).read_bytes() == before


def _usage_observation(live, host: str, session: str, *, output_tokens: int | None = None) -> None:
    """Seed numerical exports through the held Host's catalog, independent of metadata files."""
    from alphalattice.foundation.data_layer import history
    from alphalattice.foundation.data_layer.telemetry import decode

    codex = host == "codex"
    service = "codex" if codex else "claude_code"
    values = {
        "conversation.id" if codex else "session.id": session,
        "event.name": f"{service}.api_request",
        "request_id": "fixture-response",
        "model": "gpt-6-luna" if codex else "claude-sonnet-5-5",
        "gen_ai.usage.input_tokens": 9 if codex else 7,
        "gen_ai.usage.cache_read.input_tokens": 2,
        "gen_ai.usage.cache_write.input_tokens": 0 if codex else 1,
        "gen_ai.usage.output_tokens": output_tokens
        if output_tokens is not None
        else 4
        if codex
        else 3,
    }
    record = {
        "timeUnixNano": str(int(datetime.now(UTC).timestamp() * 1e9)),
        "attributes": [
            {
                "key": key,
                "value": {"intValue": str(value)}
                if isinstance(value, int)
                else {"stringValue": value},
            }
            for key, value in values.items()
        ],
    }
    payload = {"resourceLogs": [{"scopeLogs": [{"logRecords": [record]}]}]}
    from alphalattice.interface.local_application.native_usage import native_profile

    profile = native_profile(host)
    rows = decode(
        "logs",
        json.dumps(payload).encode(),
        "application/json",
        workspace_id=live.workspace_id,
        native_hosts={profile.host_id: profile.telemetry},
    )
    history.receive_agent_telemetry(rows)


def _usage_files(tmp_path, monkeypatch, session: str) -> None:
    """One synthetic usage file for ``session`` under each host's own root."""
    _lead_usage_file(tmp_path, monkeypatch)
    claude = tmp_path / "synthetic-claude/projects/fixture-project"
    (claude / "fixture-parent.jsonl").rename(claude / f"{session}.jsonl")
    home = tmp_path / "synthetic-codex"
    day = home / "sessions/2026/10/07"
    day.mkdir(parents=True)
    counts = {
        "input_tokens": 9,
        "cached_input_tokens": 2,
        "cache_write_input_tokens": 0,
        "output_tokens": 4,
    }
    records = [
        {"type": "session_meta", "payload": {"id": session, "source": "cli"}},
        {"type": "turn_context", "payload": {"model": "gpt-6-luna", "effort": "high"}},
        {
            "type": "token_usage_record",
            "timestamp": datetime.now(UTC).isoformat(),
            "payload": {"response_id": "r1", "usage": counts},
        },
    ]
    (day / f"rollout-2026-10-07T00-00-00-{session}.jsonl").write_text(
        "".join(json.dumps(r) + "\n" for r in records), encoding="utf-8"
    )
    monkeypatch.setenv("CODEX_HOME", str(home))


@pytest.mark.parametrize("host", ("codex", "claude-code", "codex-protected"))
def test_a_fresh_clone_binds_a_workspace_kept_outside_it_after_the_documented_configure(
    live, tmp_path, monkeypatch, capsys, host
):
    """A fresh clone binds a workspace kept outside it after the documented configure."""
    from scripts import native_research

    from alphalattice.interface.local_application import native_setup
    from alphalattice.interface.local_application.native_bridge import autobind_root

    protected = host == "codex-protected"
    if protected:
        host = "codex"
    monkeypatch.setattr(native_research, "ROOT", native_research.ROOT)
    clone = tmp_path / "fresh-clone"
    (clone / ".codex").mkdir(parents=True)
    (clone / ".codex/config.toml").write_bytes((ROOT / ".codex/config.toml").read_bytes())
    if host == "claude-code":
        (clone / ".claude/agents").mkdir(parents=True)
        card = ".claude/agents/alphalattice_cro.md"
        (clone / card).write_bytes((ROOT / card).read_bytes())
        (clone / ".claude/settings.json").write_bytes((ROOT / ".claude/settings.json").read_bytes())
    python = clone / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    python.parent.mkdir(parents=True)
    python.touch()
    assert not live.workspace.resolve().is_relative_to(clone.resolve())
    if protected:
        marker = clone / ".codex" / PROJECT_DECLARATION_NAME
        opening = Path.open

        def denied(path, mode="r", *args, **kwargs):
            if path == marker and "x" in mode:
                raise PermissionError(13, "sandbox fixture", str(path))
            return opening(path, mode, *args, **kwargs)

        monkeypatch.setattr(Path, "open", denied)
    monkeypatch.setattr(
        sys, "argv", ["native_research.py", "--project", str(clone), "configure", "--host", host]
    )
    assert native_research.main() == 0
    assert json.loads(capsys.readouterr().out)["status"] == (
        "WORKSPACE_REQUIRED" if protected else "LOCAL_DECLARATIONS_VALIDATED"
    )
    _session(monkeypatch, host)
    if protected:
        for _ in range(2):
            native_setup._BINDING_MEMO.clear()
            cli.main(_research(live, tmp_path), serve=lambda _: 99)
            notice = json.loads(capsys.readouterr().out)["data"]["session_binding"]
            assert (notice["status"], notice["next_action"]) == (
                "BOUND_IN_WORKSPACE",
                "NAME_THE_WORKSPACE_ON_EACH_COMMAND",
            )
        assert (
            NativeResearchBinding.read(
                autobind_root(live.workspace), session=("codex", "fixture-parent")
            )
            is not None
        )
        assert not marker.exists()
        return
    if host == "codex":
        _usage_files(tmp_path, monkeypatch, "fixture-parent")
    else:
        _lead_usage_file(tmp_path, monkeypatch)
    client = LocalResearchClient(live.workspace)
    bound = client.bind_native_session(clone)
    assert bound["status"] == "BOUND", bound
    assert bound["attachment_preflight"]["status"] == "READY"
    binding = NativeResearchBinding.read(clone)
    assert binding.workspace == live.workspace and binding.host == host
    _usage_observation(live, host, "fixture-parent")
    reading = client.publish_native_event(clone, {"source": "native_usage_read"})
    assert reading["status"] == "DELIVERED", reading
    (row,) = client.read_external()["items"]
    assert row["payload"]["subject"]["native_agent_id"] == "fixture-parent"
    subject = row["payload"]["subject"]
    assert subject["native_agent_id"] == subject["native_session_id"] == "fixture-parent"
    # A page's request reads the same Session, found through the project it was admitted from.
    asked = client.request({"operation": "SESSION_USAGE_READ"})
    assert asked["status"] == "READ"
    assert [session["host"] for session in asked["sessions"]] == [host]
    # A project that declares nothing is not admitted for an outside workspace: a Codex Session,
    # whose sandbox keeps it from declaring, is kept in the workspace's own folder instead.
    plain = tmp_path / "undeclared"
    (plain / ".codex").mkdir(parents=True)
    _session(monkeypatch, host, "fixture-other")
    answered = client.bind_native_session(plain)
    if host == "codex":
        assert answered["session_binding"]["status"] == "BOUND_IN_WORKSPACE", answered
        kept = autobind_root(live.workspace)
        assert NativeResearchBinding.read(kept, session=(host, "fixture-other")) is not None
    else:
        assert answered["failure_code"] == "native_bridge.project_declaration_missing"
    assert not (plain / ".codex" / BINDING_NAME).exists()


def test_only_a_person_turns_usage_reading_off_and_then_nothing_is_read(
    live: LocalPortfolioWebSession,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """requirement (privacy): reading is on by default; a person's Settings switch
    turns it off for every Session of the workspace, an agent can read the switch but never
    set it, and with it off a page's or a milestone's request reads no Session file."""
    from alphalattice.interface.local_application.portfolio_research import (
        PortfolioResearchOperationRequest,
    )

    client = LocalResearchClient(live.workspace)
    shown = client.request({"operation": "USAGE_READING"})
    assert (shown["status"], shown["usage_reading"]) == ("USAGE_READING", "READ")
    refused = client.request({"operation": "USAGE_READING_SET", "usage_reading_enabled": False})
    assert refused["failure_code"] == "native_bridge.usage_reading_human_only"
    assert client.request({"operation": "USAGE_READING"})["usage_reading"] == "READ"
    # The review's Analyst reads are the person's setting too: an agent asks, never answers.
    asked = client.request({"operation": "ANALYST_READS", "analyst_reads_bundles": 3})
    assert asked["person_questions"][0]["code"] == "review.analyst_reads"
    choice = {"analyst_reads_mode": "SUBAGENTS", "analyst_reads_bundles": 3}
    refused = client.request({"operation": "ANALYST_READS_SET", **choice})
    assert refused["failure_code"] == "evidence_review.analyst_reads_human_only"

    def person(enabled: bool) -> dict:
        return live.operations.execute(
            PortfolioResearchOperationRequest(
                operation="USAGE_READING_SET", usage_reading_enabled=enabled
            ),
            caller="HUMAN",
        )

    assert person(False)["usage_reading"] == "OFF"
    assert client.request({"operation": "SESSION_USAGE_READ"}) == {
        "status": "OFF",
        "sessions": [],
    }
    assert person(True)["usage_reading"] == "READ"
    assert client.request({"operation": "SESSION_USAGE_READ"})["status"] == "NOT_BOUND"

    from concurrent.futures import ThreadPoolExecutor
    from contextlib import closing
    from sqlite3 import connect
    from threading import Event

    monkeypatch.chdir(_project(live, "claude-code"))
    _session(monkeypatch, "claude-code", "analyst-lead")
    opened = client.request(
        {
            "operation": "GOAL_OPEN",
            "goal_declaration": {
                "title": "Review the book",
                "objective": "Read its Evidence.",
                "kind": "FIRST_USE",
                "criteria": [{"criterion_id": "read", "text": "The Evidence is read."}],
            },
        }
    )
    assert opened["status"] == "GOAL_SAVED", opened
    analysts = (live.workspace / "analysts").resolve()
    (analysts / "analyst-u01").mkdir(parents=True)
    (analysts / cli.BUNDLE_WORKSPACE).write_text(
        json.dumps({"workspace": str(live.workspace.resolve())}) + "\n", encoding="utf-8"
    )
    offered = {
        "operation": "ANALYST_READS",
        "analyst_reads_bundles": 3,
        "bundle_directory": str(analysts),
    }
    fitting = client.request({**offered, "analyst_reads_bytes": 300_000})["person_questions"][0]
    large = client.request({**offered, "analyst_reads_bytes": 300_001})
    question = large["person_questions"][0]
    assert set(fitting["choices"]) == {"IN_SESSION", "SUBAGENTS"}
    assert set(question["choices"]) == {"SUBAGENTS"}

    from alphalattice.interface.local_application.questions import offered_question

    def decisions(kind: str) -> list[tuple[dict, str | None]]:
        with closing(connect(live.operations.goals.store.decisions.path)) as connection:
            rows = connection.execute(
                "SELECT id, request, answer FROM decision WHERE kind = ? AND operation = ?",
                (kind, "ANALYST_READS" if kind == "question" else "ANALYST_READS_SET"),
            )
            return [
                (
                    offered_question(json.loads(payload), qid)
                    if kind == "question"
                    else json.loads(payload),
                    answer,
                )
                for qid, payload, answer in rows
            ]

    def answered(asked: dict, mode: str, words: str) -> tuple[dict, str]:
        """The question as its relayed answer leaves it: the choice, the road and the time."""
        at = next(each["relayed_at"] for each, said in decisions("confirmation") if said == words)
        return {**asked, "choice": mode, "road": "conversation", "answered_at": at}, words

    pending = [
        (stored, answer)
        for stored, answer in decisions("question")
        if stored["words"] == question["words"]
    ]
    assert len(pending) == 1, pending
    assert pending[0][0]["analyst_review"] == question["analyst_review"] and pending[0][1] is None
    assert question["words"] in large["ask_now"] and "Subagents take about" in question["words"]
    another_review = client.request(
        {"operation": "ANALYST_READS", "bundle_directory": str(analysts.with_name("other-review"))}
    )
    assert another_review["status"] == "ANALYST_READS", another_review
    assert "pending_analyst_reads" not in another_review
    other_offer = {**offered, "bundle_directory": str(analysts.with_name("other-review"))}
    other = client.request({**other_offer, "analyst_reads_bytes": 300_001})["person_questions"][0]
    assert other["words"] == question["words"]
    assert other.get("question_id") and other["question_id"] != question.get("question_id")
    run = _session_cli(monkeypatch, capsys)
    code, continued = run(
        "--workspace",
        str(live.workspace),
        "--view",
        "full",
        "review",
        "continue",
        "--dir",
        str(analysts),
        session="analyst-lead",
    )
    assert code == 0 and continued["next_action"] == "ASK_THE_PERSON_ONCE", continued
    continuation = continued["data"]
    assert continuation["person_questions"] == [question]
    command = shlex.split(continuation["ask_now"][-1])
    command = command[command.index("analyst-reads") :]
    assert command[command.index("--asked") + 1] == question["words"]

    def relay(
        mode: str,
        words: str,
        *,
        bundles: str = "3",
        said: str = "Yes, use subagents.",
        qid: str | None = None,
    ) -> tuple[int, dict]:
        arguments = command.copy()
        for flag, value in (
            ("--mode", mode),
            ("--bundles", bundles),
            ("--asked", words),
            ("--person-said", said),
        ):
            arguments[arguments.index(flag) + 1] = value
        if qid is not None:
            arguments[arguments.index("--question-id") + 1] = qid
        return run("--workspace", str(live.workspace), *arguments, session="analyst-lead")

    unnamed = command.index("--question-id")
    arguments = command[:unnamed] + command[unnamed + 2 :]
    arguments[arguments.index("--person-said") + 1] = "Yes, use subagents."
    code, refused = run("--workspace", str(live.workspace), *arguments, session="analyst-lead")
    assert code == 2
    assert refused["failure_code"] == "person_confirmation.analyst_offer_changed"

    for rejected in (
        relay("IN_SESSION", question["words"]),
        relay("SUBAGENTS", question["words"], bundles="4"),
        relay("IN_SESSION", fitting["words"]),
    ):
        assert rejected[0] != 0, rejected
        assert rejected[1]["failure_code"] == "person_confirmation.analyst_offer_changed"
    assert decisions("confirmation") == []
    assert client.request({"operation": "ANALYST_READS"})["analyst_reads"] == "UNANSWERED"

    # The agent asked in the person's own language: the id names the question (Luna, 12-21).
    said_as = "最多三个分析师子代理并行阅读"
    code, accepted = relay("SUBAGENTS", said_as)
    assert code == 0, accepted
    ((record, words),) = decisions("confirmation")
    assert record["shown"] == said_as
    assert (record["question"], words) == (question["words"], "Yes, use subagents.")
    question_rows = decisions("question")
    assert answered(question, "SUBAGENTS", words) in question_rows
    assert (other, None) in question_rows
    other_again = client.request({**other_offer, "analyst_reads_bytes": 300_001})
    # The answer stands for the workspace: another review within its limits asks nothing.
    assert "person_questions" not in other_again and other_again["analyst_reads"] == "SUBAGENTS"
    standing = other_again["standing_choice"]
    assert standing.startswith("The person's standing choice, given for an earlier review"), (
        standing
    )
    # Its question queued before the answer is covered too: the folder's read asks nothing.
    queued = client.request(
        {"operation": "ANALYST_READS", "bundle_directory": other_offer["bundle_directory"]}
    )
    assert "pending_analyst_reads" not in queued, queued
    reading = client.request({"operation": "ANALYST_READS"})
    assert (reading["analyst_reads"], reading["answered_for"]) == ("SUBAGENTS", 3)
    assert "pending_analyst_reads" not in reading
    with monkeypatch.context() as later_session:
        _session(later_session, "claude-code", "daily-lead")
        daily = client.request(
            {**offered, "analyst_reads_bundles": 2, "analyst_reads_bytes": 172_000}
        )
    assert daily["analyst_reads"] == "SUBAGENTS" and "ask_now" not in daily

    # Put the larger offer at the reservation boundary of a fitting relay.
    offered["analyst_reads_bundles"] = 4
    fitting = client.request({**offered, "analyst_reads_bytes": 300_000})["person_questions"][0]
    assert set(fitting["choices"]) == {"IN_SESSION", "SUBAGENTS"}
    store = live.operations.goals.store
    reserving, overlapping = Event(), Event()
    reserve, ask = store.reserve_relay, store.decisions.ask_all
    before_replacement = []

    def reserve_during_read(key, record, *, operation, question=None):
        reserving.set()
        assert overlapping.wait(15), "the second Analyst request did not reach the reservation"
        return reserve(key, record, operation=operation, question=question)

    def capture_question(kind, asked, **options):
        if any(operation == "ANALYST_READS" for operation, _request, _key in asked):
            before_replacement.extend(decisions("question"))
        return ask(kind, asked, **options)

    def read_larger_offer():
        assert reserving.wait(15), "the fitting relay did not reach reservation"
        if store.decisions.answering.acquire(blocking=False):
            store.decisions.answering.release()
            # On the old path the second offer can be queued before the reservation.
        else:
            # The answer holds the lock. Let it settle before the new request can replace it.
            overlapping.set()
        try:
            return LocalResearchClient(live.workspace).request(
                {**offered, "analyst_reads_bytes": 300_001}
            )
        finally:
            overlapping.set()

    monkeypatch.setattr(store, "reserve_relay", reserve_during_read)
    monkeypatch.setattr(store.decisions, "ask_all", capture_question)
    said = "Yes, read these in this session."
    with ThreadPoolExecutor(max_workers=1) as executor:
        newer = executor.submit(read_larger_offer)
        code, accepted = relay(
            "IN_SESSION", fitting["words"], bundles="4", said=said, qid=fitting["question_id"]
        )
        large = newer.result(timeout=15)
    assert code == 0, accepted
    assert answered(fitting, "IN_SESSION", said) in before_replacement, before_replacement
    assert set(large["person_questions"][0]["choices"]) == {"SUBAGENTS"}
    assert (large["analyst_reads"], large["answered_for"]) == ("IN_SESSION", 4)


@pytest.mark.parametrize(
    ("host", "declared"),
    [("codex", True), ("claude-code", True), pytest.param("codex", False, id="codex-undeclared")],
)
def test_a_session_that_opens_a_goal_here_is_bound_without_a_separate_step(
    live: LocalPortfolioWebSession, monkeypatch, capsys, host, tmp_path, declared
) -> None:
    """An authenticated request binds to the project or the active workspace."""
    declaration = {
        "title": "A study",
        "objective": "Does the signal survive costs?",
        "kind": "REVIEW",
        "criteria": [{"criterion_id": "done", "text": "The review is recorded."}],
        "deliverables": [{"deliverable_id": "result", "kind": "RESULT", "description": "It"}],
    }

    project = _project(live, host) if declared else live.workspace.parent
    root = project if declared else autobind_root(live.workspace)
    _session(monkeypatch, host)
    session = (host, "fixture-parent")
    if not declared:
        monkeypatch.chdir(project)
        offered = setup_reading(project, live.workspace, session, agent_setup)
        assert offered["status"] == "BIND_ON_FIRST_RESEARCH_REQUEST"
        assert "commands" not in offered
        # Its explicit bind is kept where its first research request would bind it, with its
        # usage choice, never refused to configure first (the 12-14 Luna lead met that refusal
        # on both days and configured a folder of its own); the opt-out holds from then on.
        line = ["--workspace", str(live.workspace), "session", "bind", "--usage", "off"]
        assert cli.main(line, serve=lambda _: 99) == 0
        asked = json.loads(capsys.readouterr().out)
        assert asked["status"] == "BOUND" and asked["failure_code"] is None, asked
        assert asked["next_action"] == "NAME_THE_WORKSPACE_ON_EACH_COMMAND", asked
        chosen = NativeResearchBinding.read(root, session=session)
        assert chosen is not None and chosen.usage == "OFF"
    else:
        assert NativeResearchBinding.read(root, session=session) is None
    client = LocalResearchClient(live.workspace)
    opening = {"operation": "GOAL_OPEN", "goal_declaration": declaration}
    opened = client.request(opening)
    assert opened["status"] == "GOAL_SAVED", opened
    binding = NativeResearchBinding.read(root, session=session)
    assert binding is not None and binding.workspace == live.workspace.resolve()
    assert binding.usage == ("READ" if declared else "OFF")
    if not declared:
        assert (
            setup_reading(project, live.workspace, session, agent_setup)["status"]
            == "BOUND_IN_WORKSPACE"
        )
        assert not (project / ".codex").exists()
    record = binding.record_path(root).read_bytes()
    again = client.request({**opening, "goal_declaration": {**declaration, "title": "Another"}})
    assert again["status"] == "GOAL_SAVED", again
    assert binding.record_path(root).read_bytes() == record
    # Binding a workspace alone offers no page. Opening a goal offers it once, and a
    # sealed Goal opens its own view.
    if not declared:
        assert "workbench" not in asked
    offered = opened["workbench"]
    assert offered["next_action"] == "OPEN_THE_WORKBENCH" and "workbench" not in again
    assert offered["launch_url"].startswith(live.url.rstrip("/") + "/launch?key=")
    assert [_launch_status(offered["launch_url"]) for _ in "ab"] == [303, 403]
    done = dict(again["next_requests"]["submit"])
    done["goal_submission"] = dict(
        outcome="NOT_ACHIEVED",
        summary="Fixture",
        criteria=[dict(criterion_id="done", answer="NOT_ASSESSED", note="Fixture")],
        deliverables=[dict(deliverable_id="result", references=["f"])],
        files=[dict(reference_id="f", name="Record", media_type="text/plain", text="Fixture")],
    )
    closed = client.request(done)
    assert closed["status"] == "COMPLETE", closed
    assert "workbench" in closed
    link = closed["workbench"]["launch_url"]
    assert link.endswith("#follow=goal%3A" + closed["goal_id"])
    assert closed["workbench"]["goal_hash"] == closed["goal_hash"]
    assert closed["workbench"]["words"] == offered["words"]  # no day's report to end the reply on
    assert [_launch_status(link) for _ in "ab"] == [303, 403]
    _session(monkeypatch, host, "fixture-helper")
    seen = client.request({"operation": "GOAL_SHOW", "goal_id": closed["goal_id"]})
    assert "workbench" not in seen
    followed = client.request({"operation": "GOAL_TAKE", "goal_id": opened["goal_id"]})
    assert followed["status"] == "GOAL_TAKEN", followed
    assert followed["workbench"]["next_action"] == "OPEN_THE_WORKBENCH"
    _session(monkeypatch, host, "fixture-other")
    monkeypatch.chdir(project)
    path = tmp_path / "goal.json"
    path.write_text(json.dumps(declaration), encoding="utf-8")
    assert (
        cli.main(
            [
                "--workspace",
                str(live.workspace),
                "--view",
                "summary",
                "goal",
                "open",
                "--file",
                str(path),
            ],
            serve=lambda _: 99,
        )
        == 0
    )
    other = json.loads(capsys.readouterr().out)
    assert other["status"] == "GOAL_SAVED"
    assert other["workbench"]["launch_url"] != offered["launch_url"]
    assert "workbench" not in client.request({"operation": "GOAL_LIST"})

    # A person outside a native Session can ask this same Host again after spending an offer.
    _session(monkeypatch, host, "")
    command = ["--workspace", str(live.workspace), "workbench", "link"]
    seen = set()
    for _ in range(2):
        assert cli.main(command, serve=lambda _: 99) == 0
        link = json.loads(capsys.readouterr().out)["workbench"]["launch_url"]
        assert link.startswith(live.url.rstrip("/") + "/launch?key=") and link not in seen
        seen.add(link)
        browser = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())
        with browser.open(link, timeout=10) as opened:
            assert opened.status == 200
        with browser.open(live.url.rstrip("/") + "/api/session", timeout=10) as session:
            assert session.status == 200
        assert _launch_status(link) == 403
    for path_ in ("/launch", "/api/session"):
        assert _request(live, path_, token=None, cookie=None)[0] == 403


def _launch_status(url: str) -> int:
    """The status a browser gets opening a launch link, without following its redirect."""
    from http.client import HTTPConnection
    from urllib.parse import urlsplit

    parts = urlsplit(url)
    connection = HTTPConnection(parts.hostname, parts.port, timeout=10)
    connection.request("GET", f"{parts.path}?{parts.query}", headers={"Host": parts.netloc})
    status = connection.getresponse().status
    connection.close()
    return status


@pytest.mark.parametrize("host", ("codex", "claude-code"))
def test_one_research_command_binds_the_session_and_opens_its_goal(
    live: LocalPortfolioWebSession, monkeypatch, capsys, host, tmp_path
) -> None:
    """One research command binds the session and opens its goal."""
    from alphalattice.interface.local_application.native_setup import autobind_root

    _session(monkeypatch, host, "fixture-lead")
    line = _research(live, tmp_path)
    assert cli.main(line, serve=lambda _: 99) == 3  # admitted, its Task pending
    capsys.readouterr()
    root = autobind_root(live.workspace)
    binding = NativeResearchBinding.read(root, session=(host, "fixture-lead"))
    assert binding is not None and binding.workspace == live.workspace.resolve()
    assert binding.usage == "READ"
    client = LocalResearchClient(live.workspace)
    bound = [
        row
        for row in client.read_external()["items"]
        if row["payload"]["subject"].get("message_kind") == "session_bound"
    ]
    assert [row["payload"]["subject"]["native_session_id"] for row in bound] == ["fixture-lead"]
    listing = client.request({"operation": "GOAL_LIST"})
    assert listing["current_goal"] is None
    goals = listing["goals"]
    assert len(goals) == 1, goals
    record = client.request({"operation": "GOAL_SHOW", "goal_id": goals[0]["goal_id"]})["record"]
    assert record["question"] is None
    requests = [
        row for row in record["conversation"] if row.get("input_channel") == "PRODUCT_OPERATION"
    ]
    # The Conversation shows the binding, then the request, both the Session's.
    assert [row["message_kind"] for row in requests] == ["session_bound", "RUN"]
    assert requests[1]["agent_session"] == "fixture-lead"
    assert bound[0]["payload"]["subject"]["goal_id"] == goals[0]["goal_id"]
    # The fact names the goal the Session holds, as its Sessions row reads it.
    held = client.request({"operation": "GOAL_SHOW", "goal_id": goals[0]["goal_id"]})
    assert bound[0]["payload"]["subject"]["reference"] == f"case:{held['goal']['goal_hash']}"
    record_bytes = binding.record_path(root).read_bytes()
    live.dispatcher.drain_for_tests()  # type: ignore[union-attr]  # the admitted Task has ended
    assert cli.main(line, serve=lambda _: 99) == 0  # the same plan answers its admitted Task
    capsys.readouterr()
    assert len(client.request({"operation": "GOAL_LIST"})["goals"]) == 1
    assert binding.record_path(root).read_bytes() == record_bytes


@pytest.mark.proves("composition.session_observation_attribution")
def test_two_first_requests_are_recorded_under_the_goal_they_share(live, monkeypatch):
    """Concurrent arrivals reach the documented REUSED_EXACT path at the real Host."""
    from concurrent.futures import ThreadPoolExecutor

    _session(monkeypatch, "codex", "fixture-simultaneous")
    operations = live.operations
    application = type(operations.goals)
    original = application.operate
    both = threading.Barrier(2)

    def opening(self, request, caller, provenance=None):
        if request.operation == "GOAL_OPEN":
            both.wait(timeout=10)
        return original(self, request, caller, provenance)

    monkeypatch.setattr(application, "operate", opening)
    request = {"operation": "PLAN", "spec": {}}

    def plan():
        return LocalResearchClient(live.workspace).request(request)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = (pool.submit(plan), pool.submit(plan))
        results = [one.result(timeout=25) for one in (first, second)]
    [goal] = LocalResearchClient(live.workspace).request({"operation": "GOAL_LIST"})["goals"]
    assert [one.get("attributed_goal_id") for one in results] == [goal["goal_id"]] * 2
    work = operations.goals.store.attributed(UUID(goal["goal_id"]))
    assert sum(one.get("operation") == "PLAN" for one in work) == 2
    assert sum(one.get("goal_origin") == "SESSION_WORK" for one in work) == 1


def test_a_session_bound_by_a_read_names_the_goal_its_first_request_opens(
    live: LocalPortfolioWebSession, monkeypatch, capsys, tmp_path
) -> None:
    """regression: a Session bound by its
    first read held no goal, and when its next request opened one its Sessions row still read
    "No research question is declared". The Host now names the goal once it is held."""
    _session(monkeypatch, "claude-code", "fixture-reader")
    assert (
        cli.main(["--workspace", str(live.workspace), "workspace", "show"], serve=lambda _: 99) == 0
    )
    assert cli.main(_research(live, tmp_path), serve=lambda _: 99) == 3  # admitted
    capsys.readouterr()
    client = LocalResearchClient(live.workspace)
    [goal] = client.request({"operation": "GOAL_LIST"})["goals"]
    held = client.request({"operation": "GOAL_SHOW", "goal_id": goal["goal_id"]})["goal"]
    facts = [
        row["payload"]["subject"]
        for row in client.read_external()["items"]
        if row["payload"]["subject"].get("message_kind") == "session_bound"
    ]
    assert [fact.get("reference") for fact in facts] == [None, f"case:{held['goal_hash']}"]
    assert facts[1]["goal_id"] == goal["goal_id"]


# Additional imports for test_native_session_binding.py.


def test_a_workspace_left_out_is_the_bound_sessions_and_any_other_is_refused_in_words(
    live: LocalPortfolioWebSession,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Workspace selection uses this session's binding or answers the named absence."""

    project = _agent_project(tmp_path, project=live.workspace.parent)
    workspace = live.workspace
    monkeypatch.chdir(project / "notes" / "deep")
    run = _session_cli(monkeypatch, capsys)
    lead, other = str(uuid4()), str(uuid4())
    code, body = run("task", "list", session=lead)
    assert (code, body["failure_code"]) == (1, "local_client.workspace_unbound")
    offered = [shlex.split(command) for command in re.findall(r"`([^`]+)`", body["detail"])]
    assert "session command's bind action" in body["detail"]
    assert "Name the directory with the global `--workspace` option" in body["detail"]
    # The refused line itself, its workspace named: the exact next command.
    assert [*command_prefix(), "--workspace", "<dir>", "task", "list"] in offered, body["detail"]
    assert body["detail"].startswith(client_refusal("local_client.workspace_unbound").detail)
    assert body["next_action"] == client_refusal("local_client.workspace_unbound").next_action
    code, body = run("--workspace", str(workspace), "session", "bind", session=None)
    assert (code, body["failure_code"]) == (1, "local_client.session_unnamed")
    assert not (project / ".codex" / BINDING_NAME).exists()
    code, body = run("--workspace", str(workspace), "session", "bind", session=lead)
    assert (code, body["data"]["status"]) == (0, "BOUND")
    assert "foreground_attachment" not in body["data"], "no hook asks to attach"
    assert (body["data"]["project"], body["data"]["session_id"]) == (str(project), lead)
    code, body = run("task", "list", session=other)
    assert (code, body["failure_code"]) == (1, "local_client.workspace_unbound")
    assert [*command_prefix(), "--workspace", "<dir>", "task", "list"] in [
        shlex.split(command) for command in re.findall(r"`([^`]+)`", body["detail"])
    ]
    assert body["detail"].startswith(client_refusal("local_client.workspace_unbound").detail)
    assert body["next_action"] == client_refusal("local_client.workspace_unbound").next_action
    code, body = run("--workspace", str(workspace), "session", "bind", session=other)
    assert (code, body["data"]["status"]) == (0, "BOUND")
    code, body = run("task", "list", session=other)
    assert body["outcome"] == "OK", body
    assert body["context"]["workspace"] == str(workspace.resolve())
    assert body["context"]["workspace_from"] == "BINDING"
    code, body = run("task", "list", session=None)
    assert (code, body["failure_code"]) == (1, "local_client.workspace_unbound")
    # The bound session's own served workspace, from below the project.
    code, body = run("task", "list", session=lead)
    assert body["outcome"] == "OK", body
    assert body["context"]["workspace"] == str(workspace.resolve())
    assert body["context"]["workspace_from"] == "BINDING"
    code, body = run("--workspace", str(tmp_path), "task", "list", session=lead)
    assert body["context"]["workspace_from"] == "OPTION"
    assert body["context"]["workspace"] == str(tmp_path.resolve())


def test_a_bound_session_is_printed_its_commands_clean_and_any_other_the_full_form(
    live: LocalPortfolioWebSession,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Every printed command is clean for a bound session and explicit for any other session."""

    project = _agent_project(tmp_path, project=live.workspace.parent)
    monkeypatch.chdir(project)
    run = _session_cli(monkeypatch, capsys)
    lead = str(uuid4())
    named = ("--workspace", str(live.workspace))
    assert run(*named, "session", "bind", session=lead)[0] == 0

    def printed(body: dict[str, Any]) -> list[str]:
        found: list[str] = []
        pending: list[object] = [body]
        while pending:
            value = pending.pop()
            if isinstance(value, dict):
                pending.extend(value.values())
            elif isinstance(value, list):
                pending.extend(value)
            elif isinstance(value, str) and value.startswith("alphalattice "):
                found.append(value)
        return found

    # An unknown Task is refused with its next requests, each printed as a command.
    asked = ("task", "show", str(uuid4()))
    for line in (asked, (*named, *asked)):
        code, body = run(*line, session=lead)
        assert code == 2, body
        commands = printed(body)
        assert commands and all("--workspace" not in command for command in commands), commands
        assert "--workspace" not in json.dumps(body)
    for session in (str(uuid4()), None):
        code, body = run(*named, *asked, session=session)
        commands = printed(body)
        named_line = join(
            [*command_prefix(), "--workspace", str(live.workspace.resolve())], shell()
        )
        assert commands and all(command.startswith(named_line) for command in commands), commands


def test_session_unbind_removes_this_projects_binding_for_its_session_or_the_person(
    live: LocalPortfolioWebSession,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Unbinding affects only this project's selected session and never an outer project."""

    project = _agent_project(tmp_path, project=live.workspace.parent)
    workspace = live.workspace
    monkeypatch.chdir(project / "notes" / "deep")
    run = _session_cli(monkeypatch, capsys)
    first, second = str(uuid4()), str(uuid4())
    bind = ("--workspace", str(workspace), "session", "bind")
    assert run(*bind, session=first)[0] == 0
    before = (project / ".codex" / BINDING_NAME).read_bytes()
    code, body = run("session", "unbind", session=second)
    assert (code, body["failure_code"]) == (
        2,
        "local_client.session_unbind_refused:native_bridge.session_mismatch",
    )
    assert "other Sessions' bindings stay" in body["detail"]
    words = client_refusal("local_client.session_unbind_refused:native_bridge.session_mismatch")
    assert body["detail"] == words.detail
    assert body["next_action"] == words.next_action
    assert (
        "session command's bind action with the intended `--workspace` directory" in body["detail"]
    )
    assert run(*bind, session=second)[0] == 0
    assert (project / ".codex" / BINDING_NAME).read_bytes() == before
    code, body = run("session", "unbind", session=None)
    assert (code, body["failure_code"]) == (
        2,
        "local_client.session_unbind_refused:native_bridge.binding_ambiguous",
    )
    assert "alphalattice session unbind" in body["detail"]
    assert body["next_action"] == "RESOLVE_THE_NAMED_CAUSE_THEN_UNBIND"
    code, body = run("session", "unbind", session=second)
    assert (code, body["data"]["status"], body["data"]["session_id"]) == (0, "DETACHED", second)
    assert (project / ".codex" / BINDING_NAME).read_bytes() == before
    code, body = run("session", "unbind", session=second)
    assert (code, body["failure_code"]) == (
        2,
        "local_client.session_unbind_refused:native_bridge.session_mismatch",
    )
    code, body = run("session", "unbind", session=first)
    assert (code, body["data"]["status"], body["data"]["session_id"]) == (0, "DETACHED", first)
    assert run("session", "unbind", session=first)[1]["data"]["status"] == "NOT_BOUND"
    assert run(*bind, session=second)[0] == 0
    code, body = run("session", "unbind", session=None)
    assert (code, body["data"]["status"], body["data"]["session_id"]) == (0, "DETACHED", second)
    assert not (project / ".codex" / BINDING_NAME).exists()
    # An inner project's unbind, by the person, never reaches the outer project's binding.
    assert run(*bind, session=first)[0] == 0
    inner = _agent_project(project / "notes")
    monkeypatch.chdir(inner)
    code, body = run("session", "unbind", session=None)
    assert (code, body["data"]["status"], body["data"]["project"]) == (0, "NOT_BOUND", str(inner))
    assert (project / ".codex" / BINDING_NAME).exists()
