"""The native bridge: Session bindings and Host-read observations, no hooks."""

import ast
import importlib.metadata
import importlib.util
import json
import os
import shlex
import shutil
import subprocess
import sys
import tomllib
import urllib.request
from dataclasses import asdict
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote
from uuid import uuid4

import pytest

from alphalattice.capabilities.domain_contracts.adapter_families import product_entry_points
from alphalattice.capabilities.knowledge import model_store
from alphalattice.interface.local_application import (
    native_bridge,
    retrieval_environment,
    workbench_assets,
)
from alphalattice.interface.local_application import native_setup as setup
from alphalattice.interface.local_application.client import (
    LocalResearchClient,
    LocalResearchConnection,
    workspace_connection_key,
)
from alphalattice.interface.local_application.native_bridge import (
    BINDING_NAME,
    NativeBridgeError,
    NativeResearchBinding,
    file_observation,
    observation_request,
    session_setup,
)
from alphalattice.interface.local_application.native_setup import (
    PRODUCT_HOOK_MATCHER,
    declare_project,
    strip_product_hooks,
)
from tests.portfolio_strategy_lab.host_requests import _json

pytestmark = pytest.mark.usefixtures("native_host_services")

ROOT = Path(__file__).resolve().parents[3]
READINESS_KEYS = (
    "python",
    "uv",
    "installed_leg",
    "workbench_build",
    "retrieval_runtime",
    "background_notices",
    "disk",
    "cpu",
    "network",
    "user_layer",
    "user_backup",
    "system_libraries",
)


def _usage(host: str, **changes: object) -> dict[str, object]:
    return {
        "session_id": "parent",
        "agent_id": "child",
        "role": "alphalattice_cro",
        "host": host,
        "model": "synthetic-model",
        "efforts": ["medium", "high"],
        "pin_differs": ["model", "effort"],
        "last_at": "2026-10-06T12:00:00+00:00",
        "responses": 2,
        "input_tokens": 15,
        "cache_read_tokens": 3,
        "cache_write_tokens": 4,
        "output_tokens": 5,
        **changes,
    }


@pytest.mark.parametrize("host", ("codex", "claude-code"))
def test_complete_usage_snapshot_fits_public_event_subject_and_files_once(
    live, tmp_path, host, capsys
):
    """A Host-read snapshot fits the event contract, and the same snapshot files one row: its
    sequence is its own content's, so no stored counter or lock is needed."""
    project = tmp_path / "usage-project"
    (project / ".codex").mkdir(parents=True)
    binding = NativeResearchBinding(
        session_id="parent", workspace=live.workspace, roles=("alphalattice_cro",), host=host
    )
    usage = _usage(host)
    event = {"source": "native_usage", "usage": usage}
    document = observation_request(project, binding, event)
    subject = document["subject"]
    assert len(subject) == 15
    # A member's own messages are its proof: they take its verification's key, never a 17th.
    spoke = {**usage, "specialist_verified": True, "reference": "t M1", "first_at": "t0"}
    member = observation_request(project, binding, {"source": "native_usage", "usage": spoke})
    assert len(member["subject"]) == 16 and member["subject"]["reference"] == "t M1"
    assert "native_event_id" not in subject and "source_kind" not in subject
    assert subject["efforts"] == "medium,high"
    assert subject["pin_differs"] == "model,effort"
    assert subject["last_at"] == document["occurred_at"] == usage["last_at"]
    assert subject["sample_time_kind"] == "LATEST_USAGE_RECORD_AT"
    assert subject["input_channel"] == ("CODEX_OTLP" if host == "codex" else "CLAUDE_CODE_OTLP")
    for count in (
        "responses",
        "input_tokens",
        "cache_read_tokens",
        "cache_write_tokens",
        "output_tokens",
    ):
        assert subject[count] == str(usage[count])
    assert observation_request(project, binding, event) == document
    changed = observation_request(
        project, binding, {"source": "native_usage", "usage": _usage(host, output_tokens=6)}
    )
    assert changed["producer_sequence"] != document["producer_sequence"]
    goal = observation_request(
        project, binding, event, usage_goal_id="00000000-0000-4000-8000-000000000001"
    )
    assert goal["producer_sequence"] != document["producer_sequence"]

    client = LocalResearchClient(live.workspace)
    refused = client.publish_event(
        {
            **document,
            "subject": {**subject, "unexpected_field": "extra", "another_field": "extra"},
        }
    )
    assert refused["status"] == "REFUSED"
    assert refused["reasons"] == {"": "activity.event_subject_too_large"}
    first = file_observation(project, binding, event, publish=client.publish_event)
    assert first["status"] == "DELIVERED"
    assert file_observation(project, binding, event, publish=client.publish_event) == first
    (stored,) = _json(live, "/api/activity/external")["items"]
    assert stored["observation_id"] == first["observation_id"]
    assert stored["source_sequence"] == document["producer_sequence"]
    assert stored["payload"]["subject"] == subject

    # The native exporter uses this same authenticated Host socket and writer.
    from alphalattice.control.product_host.composition import entry
    from alphalattice.foundation.data_layer import history
    from alphalattice.interface.local_application.native_usage import native_host_scope

    connection = LocalResearchConnection.read(live.workspace)

    def uncomposed(_name):
        pytest.fail("CLI entry did not bind the native host profile reader")

    with native_host_scope(uncomposed):
        assert entry.main(["--workspace", str(live.workspace), "session", "exporters"]) == 0
    exporters = json.loads(capsys.readouterr().out.splitlines()[-1])["data"]
    exporter_headers = tomllib.loads(exporters["codex_config"])["otel"]["exporter"]["otlp-http"][
        "headers"
    ]
    attrs = {
        "conversation.id" if host == "codex" else "session.id": "socket-session",
        "model": "synthetic-model",
        "gen_ai.usage.input_tokens": 15,
        "gen_ai.usage.cache_read.input_tokens": 3,
        "gen_ai.usage.cache_write.input_tokens": 4,
        "gen_ai.usage.output_tokens": 5,
        "gen_ai.input.messages": "PRIVATE-PROMPT-CANARY",
    }
    payload = {
        "resourceLogs": [
            {
                "resource": {
                    "attributes": [{"key": "service.name", "value": {"stringValue": host}}]
                },
                "scopeLogs": [
                    {
                        "logRecords": [
                            {
                                "timeUnixNano": "123",
                                "body": {"stringValue": "PRIVATE-TOOL-CANARY"},
                                "attributes": [
                                    {
                                        "key": key,
                                        "value": {
                                            "intValue"
                                            if isinstance(value, int)
                                            else "stringValue": str(value)
                                        },
                                    }
                                    for key, value in attrs.items()
                                ],
                            }
                        ]
                    }
                ],
            }
        ],
    }
    request = urllib.request.Request(
        connection.url + "/v1/logs",
        data=json.dumps(payload).encode(),
        headers={
            "Content-Type": "application/json",
            **exporter_headers,
        },
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        assert response.status == 200 and response.read() == b"{}"
    (received,) = history.agent_telemetry(
        host, "socket-session", workspace_id=connection.workspace_id
    )
    assert received["output_tokens"] == 5 and received["workspace_id"] == connection.workspace_id
    assert "PRIVATE" not in json.dumps(received)
    assert received["parent_agent_id"] is None


def test_a_reading_with_an_unusable_record_time_files_at_its_reading_time(tmp_path):
    """A usage record time the activity contract cannot take never makes the reading invalid."""
    binding = NativeResearchBinding("parent", tmp_path, ("alphalattice_cro",), host="codex")
    for last_at in ("t", "2026-10-06T12:00:00"):
        document = observation_request(
            tmp_path, binding, {"source": "native_usage", "usage": _usage("codex", last_at=last_at)}
        )
        assert document["occurred_at"] != last_at and document["occurred_at"].endswith("+00:00")


def test_a_filing_failure_is_named_and_never_raised(tmp_path):
    """Optional observation: a refusal or an exception of the Host's owner is a named result."""
    binding = NativeResearchBinding("parent", tmp_path, ("alphalattice_cro",), host="codex")
    event = {"source": "native_usage", "usage": _usage("codex")}

    def refusing(_document):
        return {"status": "REFUSED", "failure_code": "activity.storage_unavailable"}

    def raising(_document):
        raise RuntimeError("SECRET-HOST-ERROR")

    assert file_observation(tmp_path, binding, event, publish=refusing) == {
        "status": "UNAVAILABLE",
        "reason": "activity.storage_unavailable",
    }
    failed = file_observation(tmp_path, binding, event, publish=raising)
    assert failed["status"] == "UNAVAILABLE" and "SECRET" not in json.dumps(failed)
    with pytest.raises(NativeBridgeError, match="event_source_invalid"):
        observation_request(tmp_path, binding, {"source": "actor_declared"})


def _entry():
    spec = importlib.util.spec_from_file_location(
        "native_entry", ROOT / "src/alphalattice/interface/local_application/native_setup.py"
    )
    entry = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(entry)
    return entry


def _bind(project, workspace):
    (project / ".codex").mkdir(parents=True)
    value = {"session_id": "parent", "workspace": str(workspace), "roles": ["alphalattice_cro"]}
    (project / ".codex" / BINDING_NAME).write_text(json.dumps(value))
    return NativeResearchBinding.read(project)


def test_a_binding_admits_only_its_own_fields(tmp_path):
    binding = _bind(tmp_path, tmp_path / "workspace")
    with pytest.raises(NativeBridgeError):
        NativeResearchBinding.from_document({**asdict(binding), "authority": "HUMAN"})
    with pytest.raises(NativeBridgeError, match="binding_invalid"):
        NativeResearchBinding.from_document(
            {"session_id": "parent", "workspace": "relative", "roles": ["alphalattice_cro"]}
        )


def test_off_binding_admits_only_its_exact_lead_without_native_discovery(tmp_path, monkeypatch):
    from alphalattice.interface.local_application import native_bridge as bridge

    binding = NativeResearchBinding("parent", tmp_path, ("alphalattice_cro",), usage="OFF")

    def no_native_access(*_args):
        pytest.fail("OFF binding discovered a native Session file.")

    monkeypatch.setattr(bridge, "codex_thread_spawn", no_native_access)
    assert binding.serves(("codex", "parent"))
    assert not binding.serves(("codex", "child"))
    assert not binding.serves(("claude-code", "parent"))


@pytest.mark.proves("local_application.agent_exporters_preview_before_project_write")
def test_configuration_and_detach_preserve_unrelated_settings(tmp_path, monkeypatch, capsys):
    entry = _entry()
    roles = entry._roles()
    assert set(roles) == {
        "alphalattice_data",
        "alphalattice_factor",
        "alphalattice_alpha",
        "alphalattice_risk",
        "alphalattice_portfolio",
        "alphalattice_evidence_analyst",
        "alphalattice_cro",
        "alphalattice_committee_cro",
        "alphalattice_maintainer",
    }
    assert set(entry._roles("claude-code")) == set(roles)
    config = tomllib.loads((ROOT / ".codex/config.toml").read_text())
    # The specialists run on one model at one reasoning effort. Both are the cards' own settings
    # (a change is made in them alone); a card left on another model or effort than the rest
    # fails here.
    models = set()
    efforts = set()
    for role in roles:
        card = tomllib.loads((ROOT / ".codex" / config["agents"][role]["config_file"]).read_text())
        assert card["name"] == role
        assert card["model"] and card["model_reasoning_effort"]
        models.add(card["model"])
        efforts.add(card["model_reasoning_effort"])
        # A specialist writes in the sandbox its session has, and Codex gives a card no other: a
        # card that named one would claim a setting that does nothing.
        assert "sandbox_mode" not in card and card["approval_policy"] == "never"
    assert len(models) == 1, f"the specialists' cards name different models: {sorted(models)}"
    assert len(efforts) == 1, f"the specialists' cards name different efforts: {sorted(efforts)}"
    assert "hooks" not in config  # the shipped declaration registers no product hook
    monkeypatch.setattr(entry, "ROOT", tmp_path)
    (tmp_path / ".codex").mkdir()
    hooks = tmp_path / ".codex/hooks.json"
    hooks.write_text('{"hooks":{"Stop":[]}}')
    before = hooks.read_bytes()
    with pytest.raises(NativeBridgeError, match="existing_configuration_differs"):
        entry._create_or_match("hooks.json", {"hooks": {}})
    assert hooks.read_bytes() == before
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    monkeypatch.setattr(entry, "_roles", lambda host="codex", root=None: ["alphalattice_cro"])
    declare_project(tmp_path, "codex")
    monkeypatch.setattr(
        entry.sys,
        "argv",
        ["native", "bind", "--workspace", str(workspace), "--session-id", "parent"],
    )
    assert entry.main() == 0
    assert entry.main() == 0
    capsys.readouterr()
    with monkeypatch.context() as command:
        command.setattr(entry.sys, "argv", [*entry.sys.argv, "--usage", "off"])
        assert entry.main() == 2
    refused = json.loads(capsys.readouterr().out)
    assert (refused["failure_code"], refused["configuration_field"], refused["next_action"]) == (
        "native_bridge.existing_configuration_differs",
        "usage",
        "UNBIND_THEN_BIND_THIS_WORKSPACE",
    )
    marker = tmp_path / ".codex" / entry.PROJECT_DECLARATION_NAME
    declared = marker.read_bytes()
    conflict = declared.replace(b'"codex"', b'"claude-code"')
    marker.write_bytes(conflict)
    with monkeypatch.context() as command:
        command.setattr(entry.sys, "argv", ["native", "configure", "--host", "codex"])
        assert entry.main() == 2
    refused = json.loads(capsys.readouterr().out)
    assert (refused["failure_code"], refused["configuration_field"], refused["next_action"]) == (
        "native_bridge.existing_configuration_differs",
        "host",
        "MOVE_THE_CONFLICTING_FILE_ASIDE_THEN_CONFIGURE",
    )
    assert refused["configuration_file"] == f".codex/{entry.PROJECT_DECLARATION_NAME}"
    assert marker.read_bytes() == conflict
    marker.write_bytes(declared)
    monkeypatch.setattr(entry.sys, "argv", ["native", "unbind", "--session-id", "wrong"])
    assert entry.main() == 2
    assert NativeResearchBinding.read(tmp_path).session_id == "parent"
    monkeypatch.setattr(entry.sys, "argv", ["native", "unbind", "--session-id", "parent"])
    assert entry.main() == 0
    assert NativeResearchBinding.read(tmp_path) is None
    assert hooks.read_bytes() == before
    assert "native_bridge.session_mismatch" in capsys.readouterr().out
    # Native exporter settings remain a preview until the person's explicit yes.
    connection = LocalResearchConnection(
        str(workspace.resolve()), "w1", "http://127.0.0.1:12345/", "a" * 32, "b" * 32
    )
    settings = tmp_path / ".claude/settings.local.json"
    settings.parent.mkdir()
    settings.write_text(json.dumps({"model": "kept", "env": {"KEPT": "yes"}}))
    settings_before = settings.read_bytes()
    preview = setup.agent_exporters(tmp_path, connection)
    assert settings.read_bytes() == settings_before and preview["claude_written"] is False
    assert preview["claude_env"]["OTEL_EXPORTER_OTLP_ENDPOINT"] == connection.url.rstrip("/")
    codex = tomllib.loads(preview["codex_config"])["otel"]
    assert codex["log_user_prompt"] is False
    transport = workspace_connection_key(workspace)
    assert codex["exporter"]["otlp-http"]["headers"]["X-Alphalattice-Workspace"] == transport
    assert (
        f"X-Alphalattice-Workspace={quote(transport, safe='')}"
        in preview["claude_env"]["OTEL_EXPORTER_OTLP_HEADERS"]
    )
    written = setup.agent_exporters(tmp_path, connection, configure_claude=True)
    configured = json.loads(settings.read_text())
    assert written["claude_written"] is True and configured["model"] == "kept"
    assert configured["env"] == {"KEPT": "yes", **preview["claude_env"]}
    assert hooks.read_bytes() == before


def _hook_group(event: str, matcher: str) -> dict[str, object]:
    command = {"type": "command", "command": f"run-{event} || exit 0", "timeout": 5}
    return {"matcher": matcher, "hooks": [command]}


def test_configure_removes_only_the_products_retired_hook_groups(tmp_path, monkeypatch, capsys):
    """an earlier configure's product hooks called a command that no longer exists and
    kept the host's trust prompts; configuring again removes exactly those groups, keeping every
    other hook and setting as written."""
    claude = tmp_path / "claude-project"
    (claude / ".claude").mkdir(parents=True)
    settings = {
        "permissions": {"allow": ["Read"]},
        "hooks": {
            "SubagentStart": [
                _hook_group("SubagentStart", PRODUCT_HOOK_MATCHER),
                _hook_group("SubagentStart", "^mine$"),
            ],
            "SubagentStop": [_hook_group("SubagentStop", PRODUCT_HOOK_MATCHER)],
            "Stop": [_hook_group("Stop", PRODUCT_HOOK_MATCHER)],
        },
    }
    (claude / ".claude/settings.json").write_text(json.dumps(settings), encoding="utf-8")
    assert strip_product_hooks(claude, "claude-code") == 2
    kept = json.loads((claude / ".claude/settings.json").read_text(encoding="utf-8"))
    assert kept == {
        "permissions": {"allow": ["Read"]},
        "hooks": {
            "SubagentStart": [_hook_group("SubagentStart", "^mine$")],
            "Stop": [_hook_group("Stop", PRODUCT_HOOK_MATCHER)],
        },
    }
    assert strip_product_hooks(claude, "claude-code") == 0

    codex = tmp_path / "codex-project"
    (codex / ".codex").mkdir(parents=True)
    product = (
        '[[hooks.{event}]]\nmatcher = "^alphalattice_.*$"\n[[hooks.{event}.hooks]]\n'
        'type = "command"\ncommand = "python -m native_setup hook || exit 0"\ntimeout = 5\n'
    )
    text = (
        '[agents.alphalattice_cro]\nconfig_file = "agents/alphalattice_cro.toml"\n\n'
        + product.format(event="SubagentStart")
        + '\n[[hooks.SubagentStart]]\nmatcher = "^mine$"\n[[hooks.SubagentStart.hooks]]\n'
        'type = "command"\ncommand = "mine"\n\n'
        + product.format(event="SubagentStop")
        + "\n[features]\nflag = true\n"
    )
    (codex / ".codex/config.toml").write_text(text, encoding="utf-8")
    entry = _entry()
    python = codex / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    python.parent.mkdir(parents=True)
    python.touch()
    (codex / ".codex/agents").mkdir()
    shutil.copyfile(
        ROOT / ".codex/agents/alphalattice_cro.toml", codex / ".codex/agents/alphalattice_cro.toml"
    )
    monkeypatch.setattr(entry.sys, "argv", ["native", "--project", str(codex), "configure"])
    assert entry.main() == 0
    answer = json.loads(capsys.readouterr().out)
    assert answer["retired_hook_groups_removed"] == 2 and answer["trust_changed"] is False
    result = tomllib.loads((codex / ".codex/config.toml").read_text(encoding="utf-8"))
    assert result["agents"] == {"alphalattice_cro": {"config_file": "agents/alphalattice_cro.toml"}}
    assert result["features"] == {"flag": True}
    assert result["hooks"] == {
        "SubagentStart": [{"matcher": "^mine$", "hooks": [{"type": "command", "command": "mine"}]}]
    }


@pytest.mark.proves("local_application.configure_offers_a_workspace")
@pytest.mark.proves("local_application.configure_offers_missing_setup_before_serve")
@pytest.mark.parametrize(
    "git_checkout",
    (
        False,
        True,
        "protected",
        "protected-existing",
        "protected-needs-build",
        "protected-needs-many",
        "protected-named",
        "protected-off-path",
        "other",
    ),
)
def test_ordinary_project_setup_validates_local_declarations_without_trust(
    tmp_path, monkeypatch, capsys, git_checkout
):
    project = tmp_path / "project"
    (project / ".codex").mkdir(parents=True)
    config = project / ".codex/config.toml"
    config.write_bytes((ROOT / ".codex/config.toml").read_bytes())
    python = project / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    python.parent.mkdir(parents=True)
    python.touch()
    if git_checkout:
        (project / ".git").mkdir()
        (project / ".git/HEAD").write_text("ref: refs/heads/main\n", newline="\n")
    if git_checkout == "protected-existing":
        existing = project / "workspaces" / "existing"
        existing.mkdir(parents=True)
        from alphalattice.control.product_host.composition.research_workspace import (
            ResearchWorkspaceManifest,
        )

        (existing / "research-workspace.json").write_text(
            ResearchWorkspaceManifest.research_only("existing").model_dump_json(), encoding="utf-8"
        )
    entry = _entry()
    monkeypatch.setattr(entry.sys, "argv", ["native", "--project", str(project), "doctor"])
    assert entry.main() == 2  # not yet configured: each step offered, ready to run
    preflight = json.loads(capsys.readouterr().out)["attachment_preflight"]
    assert preflight["next_action"] == "CONFIGURE_THE_AGENT_PROJECT_THEN_BIND_FROM_IT"
    configure, serve, bind = preflight["commands"]  # a bind is sent to a serving Host
    assert configure.endswith("configure --host codex") and str(project.resolve()) in configure
    assert serve.endswith("serve --no-browser --detach") and bind.endswith("session bind")
    if git_checkout is False:
        # Inside a Codex Session, whose sandbox refuses those three steps, the one step is the
        # Host's own binding on the first research request (the 12-14 Luna lead ran all three).
        monkeypatch.setenv("CODEX_THREAD_ID", "fixture-codex-thread")
        entry.main()
        answer = json.loads(capsys.readouterr().out)
        for inside in (answer, answer["attachment_preflight"]):  # the notice, never the refusal
            assert inside["status"] == "BIND_ON_FIRST_RESEARCH_REQUEST"
            assert not {"failure_code", "commands", "next_action"} & inside.keys()
        monkeypatch.delenv("CODEX_THREAD_ID")
    if isinstance(git_checkout, str):
        marker = project / ".codex" / native_bridge.PROJECT_DECLARATION_NAME
        opening = Path.open

        def denied(path, mode="r", *args, **kwargs):
            if path == marker and "x" in mode:
                refused = project / ".codex" / "other.json" if git_checkout == "other" else path
                raise PermissionError(13, "sandbox fixture", str(refused))
            return opening(path, mode, *args, **kwargs)

        monkeypatch.setattr(Path, "open", denied)
        ready = [
            {
                "key": "workbench_build",
                "present": git_checkout != "protected-needs-build",
                "who_decides": "AGENT",
                "facts": {"command": "uv run python scripts/build_local_web_ui.py --product"},
            }
        ]
        if git_checkout == "protected-needs-many":
            build = ready[0]["facts"]["command"]
            ready = [
                {
                    "key": "installed_leg",
                    "present": False,
                    "who_decides": "AGENT",
                    "facts": {"commands": ["install", build]},
                },
                {
                    "key": "workbench_build",
                    "present": False,
                    "who_decides": "AGENT",
                    "facts": {"command": build},
                },
                {
                    "key": "retrieval_runtime",
                    "present": False,
                    "who_decides": "AGENT",
                    "facts": {"commands": ["retrieval"]},
                },
            ]
        monkeypatch.setattr(entry, "host_readiness", lambda *_args: ready)
        workspace = tmp_path / "workspace"
        argv = ["native", "--project", str(project), "configure", "--host", "codex"]
        if git_checkout in {"protected-named", "protected-off-path"}:
            argv += ["--workspace", str(workspace)]
        if git_checkout == "protected-off-path":
            launcher = python.parent / ("alphalattice.exe" if os.name == "nt" else "alphalattice")
            launcher.touch()
            monkeypatch.setenv("PATH", "")
            monkeypatch.setattr(entry.sys, "executable", str(python))
        monkeypatch.setattr(entry.sys, "argv", argv)
        before = {p.relative_to(project): p.read_bytes() for p in project.rglob("*") if p.is_file()}
        assert entry.main() == (2 if git_checkout == "other" else 0)
        result = json.loads(capsys.readouterr().out)
        if git_checkout == "other":
            assert result["failure_code"] == "native_bridge.files_unavailable:PermissionError"
        else:
            assert result["session_binding"]["status"] == "WORKSPACE_REQUIRED"
            if git_checkout == "protected-existing":
                assert result["next_action"] == "CHOOSE_WORKSPACE_THEN_CONFIGURE"
                assert result["person_questions"][0]["code"] == "workspace.select_existing"
                assert result["workspaces"] == [str(existing.resolve())]
                assert "serve" not in result.get("next_commands", {})
            else:
                assert result["serve_who_decides"] == "AGENT"
                assert "yourself" in result["detail"].lower()
                assert "refus" in result["detail"].lower()
                if git_checkout in {"protected-needs-build", "protected-needs-many"}:
                    assert result["next_action"] == "COMPLETE_SETUP_THEN_SERVE"
                    if git_checkout == "protected-needs-build":
                        assert result["next_command"] == ready[0]["facts"]["command"]
                        assert result["setup_steps"][0]["key"] == "workbench_build"
                    else:
                        assert result["next_command"] == "install"
                        assert [step["key"] for step in result["setup_steps"]] == [
                            "installed_leg",
                            "workbench_build",
                            "retrieval_runtime",
                        ]
                        assert result["setup_steps"][1]["covered_by_prior_step"]
                        assert result["setup_steps"][2]["commands"] == ["retrieval"]
                else:
                    assert result["next_action"] == "SERVE_WORKSPACE_THEN_FIRST_USE"
                serve = result["next_commands"]["serve"]
                if git_checkout == "protected-off-path":
                    assert serve[0] == str(launcher.absolute())
                assert serve[serve.index("--workspace") + 1] == str(
                    project / "workspaces" / "my-research"
                    if git_checkout
                    in {"protected", "protected-needs-build", "protected-needs-many"}
                    else workspace
                )
            assert not marker.exists() and not workspace.exists()
            assert {
                p.relative_to(project): p.read_bytes() for p in project.rglob("*") if p.is_file()
            } == before
        return
    for command, status, code in (
        ("configure", "LOCAL_DECLARATIONS_VALIDATED", 0),
        ("doctor", "REFUSED", 2),
    ):
        monkeypatch.setattr(entry.sys, "argv", ["native", "--project", str(project), command])
        before = {path: path.read_bytes() for path in project.rglob("*") if path.is_file()}
        assert entry.main() == code
        result = json.loads(capsys.readouterr().out)
        assert result["status"] == status
        if command == "configure":
            # The installing session reads the guide and Skill; before each specialist it
            # checks the host's role list and opens a fresh session if the role is missing.
            here = result["continue_here"]
            assert result["next"] == setup.worded("native_setup.specialist_next")
            assert here["read"] == [
                str(project.resolve() / "AGENTS.md"),
                str(project.resolve() / ".agents/skills/alphalattice-research/SKILL.md"),
            ]
            assert here["specialists"] == str(project.resolve() / ".codex/agents")
            assert here["open_session"].startswith("codex exec --json --skip-git-repo-check -C ")
            directory = (
                project.resolve().as_posix() if setup.shell() == "posix" else str(project.resolve())
            )
            assert directory in here["open_session"]
            assert here["open_session"] in here["disclosure"]
            assert here["disclosure"] == str(setup.worded("native_setup.specialist_route")).replace(
                "{command}", here["open_session"]
            )
        if command == "doctor":
            assert result["failure_code"] == "native_bridge.not_bound"
            assert {"alphalattice_evidence_analyst", "alphalattice_cro"} <= set(result["roles"])
            assert result["session_bound"] is False
            assert result["attachment_preflight"]["missing"] == ["native_session_binding"]
            assert result["research_nonblocking"] is True
            readiness = {item["key"]: item for item in result["host_readiness"]}
            assert (
                set(READINESS_KEYS)
                | {"serving_workspaces", "windows_long_paths", "model_store_scope"}
                == readiness.keys()
            )
            assert readiness["disk"]["present"] is None and readiness["network"]["present"] is None
            assert "native_proof" not in result and "host_trust" not in result
            assert {
                path: path.read_bytes() for path in project.rglob("*") if path.is_file()
            } == before
    assert not (project / ".codex" / BINDING_NAME).exists()


def test_claude_host_configures_binds_and_inspects_without_the_codex_files(
    tmp_path, monkeypatch, capsys
):
    from alphalattice.control.task_control.plugin_child import GuardedPlugin

    def guarded_setup(*_args, **_kwargs):
        pytest.fail(
            "Claude setup opened a plugin child instead of applying its verified descriptor"
        )

    monkeypatch.setattr(GuardedPlugin, "guarded", guarded_setup)
    # A Claude-only tree ships the bridge, the Claude cards and settings, and no Codex file.
    project = tmp_path / "project"
    (project / ".claude/agents").mkdir(parents=True)
    for card in (ROOT / ".claude/agents").glob("*.md"):
        (project / ".claude/agents" / card.name).write_bytes(card.read_bytes())
    settings = (ROOT / ".claude/settings.json").read_bytes()
    (project / ".claude/settings.json").write_bytes(settings)
    python = project / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    python.parent.mkdir(parents=True)
    python.touch()
    (project / ".codex").mkdir()
    workspace = project / "workspace"
    workspace.mkdir()
    entry = _entry()
    monkeypatch.setattr(entry, "ROOT", project)
    # Configure's readiness may add a found retrieval environment's site packages in-process.
    monkeypatch.setattr(entry.sys, "path", list(entry.sys.path))

    def run(*argv):
        monkeypatch.setattr(entry.sys, "argv", ["native", *argv])
        code = entry.main()
        return code, json.loads(capsys.readouterr().out)

    cards = sorted(path.stem for path in (ROOT / ".claude/agents").glob("alphalattice_*.md"))
    assert set(cards) == {
        "alphalattice_data",
        "alphalattice_factor",
        "alphalattice_alpha",
        "alphalattice_risk",
        "alphalattice_portfolio",
        "alphalattice_evidence_analyst",
        "alphalattice_cro",
        "alphalattice_committee_cro",
        "alphalattice_maintainer",
    }

    # Workspaces the person keeps elsewhere, held through links: configure grants the real path
    # of the one the person names, beside their own local lines; one only found is not chosen.
    def linked(name):
        (kept := tmp_path / "elsewhere" / name).mkdir(parents=True)
        (kept / "research-workspace.json").write_text("{}")
        if os.name == "nt":
            import _winapi

            _winapi.CreateJunction(str(kept), str(project / "workspaces" / name))
        else:
            (project / "workspaces" / name).symlink_to(kept, target_is_directory=True)
        return kept.resolve()

    (project / "workspaces").mkdir()
    kept, found = linked("positions"), linked("found-only")
    local = project / ".claude/settings.local.json"
    local.write_text(json.dumps({"permissions": {"allow": ["Bash(ls:*)"]}, "env": {"MINE": "1"}}))
    # A link waiting at a fixed staging name takes no write: staging is fresh and exclusive.
    decoy, bait = tmp_path / "decoy.json", project / ".claude/settings.local.json.tmp"
    decoy.write_text("theirs")
    try:
        bait.symlink_to(decoy)
    except OSError:
        bait = None  # this Windows account may not create file links; the fresh name holds
    selected = str(project / "workspaces" / "positions")
    configured = run("configure", "--host", "claude-code", "--workspace", selected)[1]
    assert configured["status"] == "LOCAL_DECLARATIONS_VALIDATED"
    assert configured.get("workspace_directories_granted") == [str(kept)]
    granted = {"allow": ["Bash(ls:*)"], "additionalDirectories": [str(kept)]}
    assert json.loads(local.read_bytes()) == {"permissions": granted, "env": {"MINE": "1"}}
    assert str(found) not in local.read_text()
    assert decoy.read_text() == "theirs"
    again = run("configure", "--host", "claude-code", "--workspace", selected)[1]
    assert again["workspace_directories_granted"] == []
    (project / ".orca-task-folder.json").write_text("{}")  # what Orca leaves in a task's folder
    unnamed = run("configure", "--host", "claude-code")[1]
    assert unnamed["workspace_directories_granted"] == []
    here = configured["continue_here"]
    told = unnamed["continue_here"]["disclosure"].removeprefix(f"{here['disclosure']} ")
    assert str(Path.home() / "alphalattice") in told != unnamed["continue_here"]["disclosure"]
    (project / ".orca-task-folder.json").unlink()
    assert configured["next"] == setup.worded("native_setup.specialist_next")
    assert "claude --print --output-format json" in here["open_session"]
    directory = project.resolve().as_posix() if setup.shell() == "posix" else str(project.resolve())
    assert directory in here["open_session"]
    assert here["open_session"] in here["disclosure"]
    assert here["disclosure"] == str(setup.worded("native_setup.specialist_route")).replace(
        "{command}", here["open_session"]
    )
    assert (project / ".claude/settings.json").read_bytes() == settings
    monkeypatch.delenv("CODEX_THREAD_ID", raising=False)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "parent")
    unbound = run("doctor")[1]  # configured, not yet bound: the declaration read is Claude's
    assert unbound["attachment_preflight"]["host"] == "claude-code", unbound
    assert unbound["attachment_preflight"]["missing"] == ["native_session_binding"], unbound
    code, bound = run(
        "bind", "--host", "claude-code", "--session-id", "parent", "--workspace", str(workspace)
    )
    assert (code, bound["status"]) == (0, "BOUND")
    assert NativeResearchBinding.read(project).roles == tuple(cards)
    binding_before_doctor = (project / ".codex" / BINDING_NAME).read_bytes()
    monkeypatch.delenv("CODEX_THREAD_ID", raising=False)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "parent")
    code, report = run("doctor")
    assert (code, report["status"], report["host"], report["roles"]) == (
        0,
        "READY",
        "claude-code",
        cards,
    )
    assert report["session_bound"] is True and report["session_id"] == "parent"
    assert report["usage_reading"] == "READ"
    notices = next(item for item in report["host_readiness"] if item["key"] == "background_notices")
    assert notices["present"] is True and "who_decides" not in notices  # only a missing item's
    assert (project / ".codex" / BINDING_NAME).read_bytes() == binding_before_doctor
    assert not (project / ".codex/config.toml").exists()
    monkeypatch.setenv("ALPHALATTICE_SHELL", "posix")
    report["host_readiness"].append({"key": "中" * 8000, "detail": "中" * 12000})
    monkeypatch.setattr(entry, "host_readiness", lambda *_: report["host_readiness"])
    saved = tmp_path / "doctor.json"
    line = ("--project", str(project), "doctor", "--view", "summary", "--output")
    code, summary = run(*line, str(saved))
    assert code == 0 and len(json.dumps(summary).encode()) < 32768
    assert summary["full_answer"] == {"file": str(saved.resolve())}
    expected = json.dumps({**report["attachment_preflight"], **report}).encode()
    assert saved.read_bytes() == expected
    for held in (b"{}", b'{"status":"REFUSED","task_id":"held"}'):
        saved.write_bytes(held)
        code, refusal = run(*line, str(saved))
        assert code == 2
        assert refusal["failure_code"] == "local_client.output_exists_choose_another_path"
        assert refusal["path"] == str(saved) and refusal["detail"] and saved.read_bytes() == held
    retry = shlex.split(refusal["next_commands"][0])
    assert retry[1:3] == ["-m", "alphalattice.interface.local_application.native_setup"]
    code, retried = run(*retry[3:])
    assert code == 0 and Path(retried["output_file"]).read_bytes() == expected
    code, failed = run(*line, str(saved / "answer.json"))
    failed = failed["local_failure"]
    assert code == 0 and failed["failure_code"] == "local_client.output_write_refused"
    assert failed["path"] == str(saved / "answer.json") and failed["detail"]
    # The Codex host still reads its own file, and refuses without it.
    assert run("configure")[1]["status"] == "REFUSED"


@pytest.mark.proves("local_application.doctor_names_windows_long_path_setting")
def test_doctor_reports_windows_path_and_packaged_shell(tmp_path, monkeypatch, capsys):
    if sys.platform == "win32":
        import ctypes
        import winreg
        from contextlib import nullcontext

        def packaged(length, buffer):
            if buffer is None:
                ctypes.cast(length, ctypes.POINTER(ctypes.c_uint32)).contents.value = 32
                return 122
            buffer.value = "Claude_example"
            return 0

        monkeypatch.setattr(winreg, "OpenKey", lambda *_: nullcontext(None))
        monkeypatch.setattr(winreg, "QueryValueEx", lambda *_: (0, winreg.REG_DWORD))
        monkeypatch.setattr(ctypes.windll.kernel32, "GetCurrentPackageFamilyName", packaged)
    monkeypatch.setattr(
        setup,
        "agent_setup",
        lambda _project, *, path_facts: {
            "installed_leg": {"present": True},
            "retrieval_runtime": {"present": True},
        },
    )
    monkeypatch.setattr(setup, "codex_queue_readiness", lambda: {"present": True})
    monkeypatch.setattr(model_store, "recipe_readiness", lambda *_: {"ready": True})
    from alphalattice.interface.local_application import cli, host_lookup, thin_cli

    good, stale = tmp_path / "workspaces" / "served", tmp_path / "workspaces" / "stale"
    launched = tmp_path / "alphalattice-workspace"  # the documented launch's own folder
    for directory in (good, stale, launched):
        directory.mkdir(parents=True)
        (directory / "research-workspace.json").write_text("{}", encoding="utf-8")
    (tmp_path / "notes.txt").write_text("", encoding="utf-8")  # a file is no workspace

    def contact(workspace, _timeout, *, mode):
        assert mode == "discover"
        return thin_cli.HostContact("SERVING" if workspace in {good, launched} else "REFUSED")

    monkeypatch.setattr(host_lookup, "connect_current_host", contact)
    monkeypatch.chdir(tmp_path)
    items = {item["key"]: item for item in setup.host_readiness(tmp_path, "codex", None)}
    assert "windows_long_paths" in items and "model_store_scope" in items
    assert "serving_workspaces" in items
    assert items["serving_workspaces"]["facts"]["workspaces"] == sorted([str(launched), str(good)])
    cli._refused("local_client.service_not_running", 0, workspace=tmp_path)
    refusal = json.loads(capsys.readouterr().out)
    assert str(good) in refusal["detail"]
    assert str(stale) not in refusal["detail"]
    with monkeypatch.context() as patch:
        patch.setattr(
            host_lookup,
            "serving_workspaces",
            lambda *args: {"status": "UNREADABLE", "workspaces": [], "reason": "PermissionError"},
        )
        cli._refused("local_client.service_not_running", 0, workspace=tmp_path)
        assert "PermissionError" in json.loads(capsys.readouterr().out)["detail"]
    long_paths, store = items["windows_long_paths"], items["model_store_scope"]
    if sys.platform == "win32":
        assert long_paths["present"] is False and "LongPathsEnabled" in long_paths["how_to_fill"]
        assert store["present"] is False and store["facts"]["package_family"] == "Claude_example"
        assert "redirect" in store["how_to_fill"].lower()
        monkeypatch.setattr(
            winreg, "QueryValueEx", lambda *_: (_ for _ in ()).throw(PermissionError())
        )
        monkeypatch.setattr(ctypes.windll.kernel32, "GetCurrentPackageFamilyName", lambda *_: 15700)
        unknown = {item["key"]: item for item in setup.host_readiness(tmp_path, "codex", None)}
        assert unknown["windows_long_paths"]["present"] is None
        assert unknown["windows_long_paths"]["facts"]["reason"] == "PermissionError"
        assert unknown["model_store_scope"]["present"] is True
    else:
        assert long_paths["facts"]["applicable"] is False
        assert store["facts"]["applicable"] is False


@pytest.mark.parametrize(
    "missing",
    (
        None,
        "recorded-data-root",
        "installed-workbench",
        "installed-missing-workbench",
        *READINESS_KEYS,
    ),
    ids=lambda value: value or "none",
)
def test_host_readiness_checks_dependencies_against_bound_host(tmp_path, monkeypatch, missing):
    """Host facts override PATH, and only the checkout can build the Workbench."""
    python = tmp_path / "bin/python"
    installed = missing in {"installed-workbench", "installed-missing-workbench"}
    if not installed:
        (tmp_path / "pyproject.toml").write_text('[project]\nversion = "1.2.3"\n')
    monkeypatch.setattr(setup, "RESOURCE_ROOT", tmp_path)
    monkeypatch.setattr(setup, "INSTALLED", installed)
    monkeypatch.setattr(setup.sys, "executable", str(python))
    monkeypatch.setattr(
        setup,
        "recorded_environment",
        lambda: {"python": "3.12.0" if missing == "python" else "3.14.0"},
    )
    monkeypatch.setattr(os, "cpu_count", lambda: 0 if missing == "cpu" else 4)
    if installed:
        assets = tmp_path / "wheel/assets"
        current = workbench_assets.workbench_current
        monkeypatch.setattr(
            workbench_assets,
            "__file__",
            str(
                tmp_path
                / "wheel/site-packages/alphalattice/interface/local_application/workbench_assets.py"
            ),
        )
        for asset in (*workbench_assets.TYPES, "workbench-manifest.json"):
            if asset != "workbench.html" or missing == "installed-workbench":
                path = assets / asset
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"packaged")
        monkeypatch.setattr(workbench_assets, "workbench_current", lambda: current(assets))
    else:
        monkeypatch.setattr(
            workbench_assets, "workbench_current", lambda: missing != "workbench_build"
        )
    monkeypatch.delenv("UV", raising=False)

    def which(name, **_):  # no `alphalattice` resolves where the installed leg is missing
        gone = name == missing or (missing == "installed_leg" and name == "alphalattice")
        return None if gone else str(python.parent / name)

    monkeypatch.setattr(shutil, "which", which)
    distribution = SimpleNamespace(
        version="0" if missing == "installed_leg" else "1.2.3",
        entry_points=product_entry_points(),
        read_text=lambda _: json.dumps({"url": tmp_path.as_uri()}),
    )
    monkeypatch.setattr(importlib.metadata, "distribution", lambda _: distribution)
    monkeypatch.setattr(retrieval_environment, "available", lambda: missing != "retrieval_runtime")
    monkeypatch.setattr(model_store, "default_store_root", lambda: tmp_path / "packs")

    def installed_pack(store, pack):
        present = pack in model_store.RETRIEVAL_STORE_PACKS
        return model_store.PackStatus(
            pack,
            model_store.PACK_INSTALLED if present else model_store.PACK_ABSENT,
            None,
            model_store.pack_directory(store, pack),
        )

    monkeypatch.setattr(model_store, "pack_status", installed_pack)
    # Linux, here, without libgomp1: the locked Node finds libatomic, LightGBM finds no OpenMP.
    linux = {sys.platform: setup.SYSTEM_LIBRARIES["linux"]}
    monkeypatch.setattr(setup, "SYSTEM_LIBRARIES", linux if missing == "system_libraries" else {})
    monkeypatch.setattr(setup, "find_library", lambda name: None if name == "gomp" else name)

    def run(argv, **_):
        return subprocess.CompletedProcess(argv, 0, stdout="")

    from alphalattice.capabilities.domain_contracts import spawn

    monkeypatch.setattr(spawn, "run", run)
    user = tmp_path / ".alphalattice/user"
    user.mkdir(parents=True)
    if missing != "user_backup":
        (user / "backups/2026-10-09").mkdir(parents=True)
    opened, closed = (
        "1" * 8 + "-1111-4111-8111-" + "1" * 12,
        "2" * 8 + "-2222-4222-8222-" + "2" * 12,
    )
    if missing == "user_layer":  # over a bound (51 index lines); due and not due in each domain
        version, today = setup.package_versions(["alphalattice"])[0][1], date.today().isoformat()
        (user / "memory").mkdir()
        (user / "cards").mkdir()
        (user / "memory/MEMORY.md").write_text("- a\n" * 51, encoding="utf-8")
        now, old, risk = (
            f"{today} at {version}",
            f"2020-01-02 at {version}",
            "method:alphalattice_risk",
        )
        for name, front, text in (
            ("memory/op.md", f"domain: operating\nverified: {now}", ""),
            ("memory/op-before.md", f"domain: operating\nverified: {today} at 0.0.1", ""),
            ("memory/person.md", f"domain: person\nverified: {now}", ""),
            ("memory/risk.md", f"domain: {risk}\nverified: {now}", ""),
            ("memory/risk-old.md", f"domain: {risk}\nverified: {old}", ""),
            ("memory/book.md", f"domain: strategy:book\nverified: {today} at {'h' * 64}", ""),
            ("memory/book-moved.md", f"domain: strategy:book\nverified: {today} at {'g' * 64}", ""),
            ("memory/now.md", "domain: state", f"Goal {opened}."),
            ("memory/done.md", "domain: state", f"Goal {closed}."),
            ("memory/plain.md", f"type: correction\nverified: {now}", ""),
            ("guide.md", f"verified: {now}", "A method."),
        ):
            (user / name).write_text(f"---\n{front}\n---\n{text}\n", encoding="utf-8")
        (user / "cards/alphalattice_risk.md").write_text("A method.\n", encoding="utf-8")
    free = 0 if missing == "disk" else 2 * 1024**3
    capacity = {"measured_data_bytes": 1, "cap_bytes": 2, "free_disk_bytes": free}
    replies = {
        "STORAGE_CAP_SHOW": {"capacity": capacity, "recovery_headroom_bytes": 2 * 1024**3},
        "CPU_BUDGET_SHOW": {
            "status": "CPU_BUDGET",
            "cores": 4,
            "machine": {"open_file_limit": {"soft": 8192, "hard": 32_768}},
        },
        "NETWORK_ACCESS": None if missing == "network" else {"network_allowed": False},
        "GOAL_LIST": {"goals": [{"goal_id": opened, "state": "OPEN"}]},
        "TASKS": {"tasks": []},
        "CONTROLS": {"package_hash": "h" * 64},
    }
    client = LocalResearchClient
    monkeypatch.setattr(client, "request", lambda _self, request: replies[request["operation"]])
    queue = {"present": missing != "background_notices", "reason": None}
    monkeypatch.setattr(client, "activity", lambda _self, **_: {"observer": {"codex_queue": queue}})
    workspace = tmp_path / "workspace"
    recorded = None
    if missing == "recorded-data-root":
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local-appdata"))
        monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg-data"))
        monkeypatch.delenv("ALPHALATTICE_DATA_ROOT", raising=False)
        recorded = tmp_path / "recorded-data"
        recorded.mkdir()
        workspace.mkdir()
        (workspace / "research-workspace.json").write_text(
            json.dumps({"data_root": str(recorded)}), encoding="utf-8"
        )
    connection = LocalResearchConnection(
        str(workspace), "qa-readiness", "http://127.0.0.1:1", "i" * 16, "t" * 32
    )
    descriptor = LocalResearchConnection.path(workspace, root=recorded)
    descriptor.parent.mkdir(parents=True)
    descriptor.write_text(connection.to_json(), encoding="utf-8")
    binding = NativeResearchBinding("parent", workspace, ("alphalattice_cro",))
    items = {item["key"]: item for item in setup.host_readiness(tmp_path, "codex", binding)}
    assert items["cpu"]["facts"]["open_file_limit"] == {"soft": 8192, "hard": 32_768}
    if recorded is not None:
        assert items["cpu"]["facts"]["host_scope"] == "WORKSPACE_HOST"
        assert "ALPHALATTICE_DATA_ROOT" not in setup.process_config().public
    gate = session_setup(
        tmp_path, None, setup.agent_setup
    )  # a first use reads what the doctor reads
    fillable = ("installed_leg", "retrieval_runtime")
    assert [key in gate for key in fillable] == [items[key]["present"] is False for key in fillable]
    if missing in {None, "recorded-data-root", "installed-workbench"}:
        assert all(item["present"] is True for item in items.values())
    elif not installed:
        assert items[missing]["present"] is (None if missing == "network" else False)
    if missing == "installed-workbench":
        packs = items["retrieval_runtime"]["facts"]["packs"]
        assert (packs["recipe"], packs["ready"]) == (model_store.RETRIEVAL_STORE, True)
        assert (packs["encoder"]["pack"], packs["reranker"]["pack"]) == tuple(
            pack.pack_id for pack in model_store.RETRIEVAL_STORE_PACKS
        )
    if missing == "retrieval_runtime":
        assert (
            "-m alphalattice.control.product_host.composition.retrieval_pack_setup"
            " --install retrieval-store --network" in items[missing]["how_to_fill"]
        )
    if missing == "installed_leg":
        commands = items[missing]["facts"]["commands"]
        assert (
            len(commands) == 1
            and "alphalattice.interface.local_application.native_setup" in commands[0]
        )
        assert commands[0].endswith("install-tool")
    if missing == "workbench_build":
        offered = items[missing]["facts"]["command"]
        written = offered.replace("\\", "/")  # the shell's own spelling of a Windows path
        assert python.as_posix() in written and "scripts/build_local_web_ui.py" in written
        assert "uv run" not in offered
    if missing == "user_layer":
        facts = items[missing]["facts"]
        assert (facts["over"], facts["next_action"]) == (["index_lines"], "REVIEW_THE_USER_LAYER")
        assert {item["path"]: item["reason"] for item in facts["due"]} == {
            "cards/alphalattice_risk.md": "unverified",
            "memory/book-moved.md": "package_changed",
            "memory/done.md": f"points_to_closed:{closed}",
            "memory/op-before.md": "verified_at_another_version",
            "memory/plain.md": "unclassified",
            "memory/risk-old.md": "verified_over_30_days",
        }
        assert facts["counts"]["short_term"]["state_memories"] == 2
        assert facts["counts"]["domains"] == {
            "operating": 2,
            "person": 1,
            "method": 2,
            "strategy": 2,
            "state": 2,
            "none": 1,
        }
        absent = setup.user_layer(tmp_path / "absent", tmp_path / "absent")  # absent is fine
        assert (absent["exists"], absent["over"], absent["due"]) == (False, [], [])
        # The bounds' one declaration is what the maintenance Skill states.
        skill = (ROOT / ".agents/skills/alphalattice-maintenance/SKILL.md").read_text("utf-8")
        lasting, brief = setup.USER_LAYER_BOUNDS["long_term"], setup.USER_LAYER_BOUNDS["short_term"]
        assert f"at most {lasting['index_lines']} lines" in skill
        assert f"about {lasting['memories']} memories" in skill
        assert f"{brief['workspace_notes']} in a workspace" in skill
    if missing == "system_libraries":
        assert items[missing]["facts"]["install"] == "sudo apt install libgomp1"
        assert items[missing]["who_decides"] == "PERSON"
    assert all(item["what_it_enables"] for item in items.values())
    assert {key for key, item in items.items() if not item.get("how_to_fill")} == (
        {"workbench_build"} if missing == "installed-workbench" else set()
    )
    if installed:
        workbench = items["workbench_build"]
        assert "command" not in workbench["facts"]
        assert workbench["present"] is (missing == "installed-workbench")
        if missing == "installed-missing-workbench":
            assert workbench["how_to_fill"] == items["installed_leg"]["how_to_fill"]
    assert items["network"]["facts"]["scope"] == "WORKSPACE_HOST"


@pytest.mark.parametrize(
    "outcome, reason",
    (
        ("ready", None),
        ("missing", "COMMAND_MISSING"),
        ("failed", "COMMAND_FAILED"),
        ("timeout", "COMMAND_TIMED_OUT"),
        ("start_failed", "COMMAND_START_FAILED"),
    ),
)
def test_codex_queue_check_names_its_bounded_probe_result(tmp_path, monkeypatch, outcome, reason):
    """Queue readiness distinguishes absence, exit failure, timeout and failure to start."""
    executable = str(tmp_path / "codex")
    monkeypatch.setattr(
        shutil,
        "which",
        lambda command: (
            None if outcome == "missing" else executable if command == "codex" else command
        ),
    )
    calls = []

    def run(argv, **options):
        calls.append((argv, options))
        if outcome == "timeout":
            raise subprocess.TimeoutExpired(argv, options["timeout"])
        if outcome == "start_failed":
            raise OSError("private launch detail")
        return subprocess.CompletedProcess(argv, 1 if outcome == "failed" else 0)

    from alphalattice.capabilities.domain_contracts import spawn

    monkeypatch.setattr(spawn, "run", run)
    result = setup.codex_queue_readiness()
    assert (result["present"], result["reason"]) == (outcome == "ready", reason)
    assert len(calls) == (0 if outcome == "missing" else 1)
    if calls:
        argv, options = calls[0]
        assert argv == [executable, "queue", "--help"] and 0 < options["timeout"] <= 30
    if outcome == "ready":
        assert result["command_source"] == "HOST_PATH"
        for name in ("codex", "codex.exe", "codex.cmd"):
            candidate = tmp_path / "client" / name
            candidate.parent.mkdir(exist_ok=True)
            candidate.touch()
            selected = setup.codex_queue_readiness(str(candidate))
            assert selected["command"] == str(candidate)
            assert selected["present"] and selected["command_source"] == "CLIENT_PATH"
        wrong = tmp_path / "other"
        wrong.touch()
        for path in ("codex", str(wrong), str(tmp_path), str(tmp_path / "absent/codex")):
            fallback = setup.codex_queue_readiness(path)
            assert fallback["command"] == executable
            assert fallback["present"] and fallback["command_source"] == "HOST_PATH"


def test_claude_code_host_binding_is_kept_apart_from_codex(tmp_path):
    """A binding names its host; producer id and channel name the host as source information."""
    workspace = tmp_path / "workspace"
    project = tmp_path / "project"
    (project / ".codex").mkdir(parents=True)
    document = {
        "session_id": "parent",
        "workspace": str(workspace),
        "roles": ["alphalattice_cro"],
        "host": "claude-code",
    }
    (project / ".codex" / BINDING_NAME).write_text(json.dumps(document))
    binding = NativeResearchBinding.read(project)
    assert binding.host == "claude-code"
    with pytest.raises(NativeBridgeError, match="binding_invalid"):
        NativeResearchBinding.from_document({**document, "host": "other-host"})
    assert (
        NativeResearchBinding.from_document({k: v for k, v in document.items() if k != "host"}).host
        == "codex"
    )
    filed = observation_request(
        project, binding, {"source": "native_usage", "usage": _usage("claude-code")}
    )
    assert filed["producer_id"] == "claude-code-native"
    assert filed["subject"]["native_host"] == "claude-code"
    assert filed["subject"]["input_channel"] == "CLAUDE_CODE_OTLP"
    with pytest.raises(NativeBridgeError, match="event_scope_invalid"):
        observation_request(project, binding, {"source": "native_usage", "usage": _usage("codex")})


def test_every_bound_the_bridge_applies_is_the_contract_of_what_it_carries(tmp_path):
    """Every bound the bridge applies is the contract of what it carries."""

    from pydantic import ValidationError

    from alphalattice.interface.local_application import host_lookup
    from alphalattice.interface.local_application import native_bridge as bridge
    from alphalattice.interface.local_application.activity import (
        SUMMARY_RETAINED_CHARACTERS,
        ExternalActivityEventDocument,
    )
    from alphalattice.protocols.actor_execution.bundles import AgentBundleRecord, bundle_slot

    def admitted(subject=None, correlation_ids=()):
        try:
            ExternalActivityEventDocument.model_validate(
                {
                    "event_kind": "NATIVE_AGENT_USAGE",
                    "producer_id": "codex-native",
                    "producer_session": "a" * 64,
                    "producer_sequence": 0,
                    "occurred_at": "2026-10-03T00:00:00+00:00",
                    "summary": "A reading.",
                    "subject": subject or {},
                    "correlation_ids": list(correlation_ids),
                }
            )
        except ValidationError:
            return False
        return True

    def edge(admits):
        """The longest length a contract admits; one more it refuses."""
        longest = max(n for n in range(1, 513) if admits(n))
        assert not admits(longest + 1)
        return longest

    subject_value = edge(lambda n: admitted({"reference": "r" * n}))
    correlation = edge(lambda n: admitted(correlation_ids=["s" * n]))
    subject_keys = edge(lambda n: admitted({f"k{i}": "v" for i in range(n)}))

    binding = NativeResearchBinding(
        session_id="parent", workspace=tmp_path, roles=("alphalattice_cro",), host="claude-code"
    )
    accepted = {
        "source": "product_accepted",
        "session_id": "parent",
        "agent_id": "parent",
        "role": "research_lead",
        "bundle_role": "CRO",
        "message_id": "accepted-" + "a" * 24,
        "message": "Product accepted deliverable (ACCEPTED): text: Read.",
        "reference": "r" * 36,
        "bundle_reference": "b" * 64,
        "answer_reference": "c" * 64,
        "submitted_by": "parent",
        "recipient_id": "parent",
        "occurred_at": "2026-10-03T00:00:00+00:00",
        "source_time_kind": "PRODUCT_ACCEPTED_AT",
    }
    widest = max(
        len(bridge.observation_request(tmp_path, binding, event)["subject"])
        for event in (accepted, {"source": "native_usage", "usage": _usage("claude-code")})
    )
    # The widest binding `session bind` writes, as it writes it (`_create_or_match`).
    document = {
        "session_id": "s" * bridge.CORRELATION_CHARACTERS,
        "workspace": tmp_path.anchor + "\u00e9" * (bridge.TEXT_CHARACTERS - len(tmp_path.anchor)),
        "roles": [f"r{index:02d}" + "x" * 61 for index in range(bridge.BINDING_ROLES)],
        "host": "claude-code",
        "usage": "OFF",
    }
    NativeResearchBinding.from_document(document)
    written = len((json.dumps(document, indent=2) + "\n").encode())
    directory = AgentBundleRecord.model_fields["bundle_directory"].metadata
    longest_directory = max(getattr(item, "max_length", 0) or 0 for item in directory)
    entry = _entry()
    shipped = {host: entry._roles(host) for host in ("codex", "claude-code")}
    # name: (the bridge's bound, how it stands to its contract, the contract's, what it bounds)
    table = {
        "WORKSPACE_SCAN_LIMIT": (
            host_lookup.WORKSPACE_SCAN_LIMIT,
            "==",
            64,
            "project workspaces checked before reporting a partial discovery",
        ),
        "SUBJECT_VALUE_CHARACTERS": (
            bridge.SUBJECT_VALUE_CHARACTERS,
            "==",
            subject_value,
            "each id, role and reference an event carries",
        ),
        "SUBJECT_KEYS": (bridge.SUBJECT_KEYS, "==", subject_keys, "an event's subject keys"),
        "CORRELATION_CHARACTERS": (
            bridge.CORRELATION_CHARACTERS,
            "==",
            correlation,
            "the bound session's id, every event's correlation id, at binding",
        ),
        "MESSAGE_KEPT_CHARACTERS": (
            bridge.MESSAGE_KEPT_CHARACTERS,
            "==",
            SUMMARY_RETAINED_CHARACTERS,
            "what the Host keeps of an accepted deliverable's preview",
        ),
        "PIN_CHARACTERS": (
            bridge.PIN_CHARACTERS,
            "<=",
            subject_value,
            "a card's model or effort pin, compared with a reading",
        ),
        "BINDING_BYTES": (
            bridge.BINDING_BYTES,
            ">=",
            written,
            "the binding file: the widest binding `bind` writes",
        ),
        "BINDING_ROLES": (
            bridge.BINDING_ROLES,
            ">=",
            max(len(roles) for roles in shipped.values()),
            "a binding's roles: the cards a host ships",
        ),
        "BINDING_RECORDS": (
            bridge.BINDING_RECORDS,
            "==",
            128,
            "the bounded exact host/Session collection; overflow refuses without replacing records",
        ),
        "TEXT_CHARACTERS": (
            bridge.TEXT_CHARACTERS,
            ">=",
            260,
            "a binding's host, reading and workspace, never carried: a Windows path",
        ),
        "SPAWN_HOPS": (
            bridge.SPAWN_HOPS,
            ">=",
            2,
            "the rollouts a Codex specialist's spawn chain reads, a first record each: its "
            "lead's own and a specialist's specialist's",
        ),
        "USAGE_MODEL_ROWS": (
            bridge.USAGE_MODEL_ROWS,
            "==",
            32,
            "one complete per-participant model projection; overflow publishes no rows",
        ),
    }
    relations = {"==": int.__eq__, "<=": int.__le__, ">=": int.__ge__}
    for name, (bound, relation, contract, _what) in table.items():
        assert relations[relation](bound, contract), (name, bound, relation, contract)
    assert widest <= subject_keys, widest
    # A bundle is named by its key, which any event carries; its directory may not fit one.
    assert len(bundle_slot("D:\\" + "d" * 1020)) <= subject_value < longest_directory
    for roles in shipped.values():
        assert roles and all(bridge._ROLE_NAME.match(role) for role in roles), roles

    # Every length bound is named, and every named one is a row.
    tree = ast.parse(Path(bridge.__file__).read_text(encoding="utf-8"))
    named = {
        target.id
        for node in tree.body
        if isinstance(node, ast.Assign)
        for target in node.targets
        if isinstance(target, ast.Name) and type(getattr(bridge, target.id)) is int
    }
    assert named <= set(table), named - set(table)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Compare):
            continue
        operands = [node.left, *node.comparators]
        if any(
            isinstance(item, ast.Call) and getattr(item.func, "id", "") == "len"
            for item in operands
        ):
            literals = [
                item.value
                for item in operands
                if isinstance(item, ast.Constant) and item.value not in (0, 1)
            ]
            assert not literals, (node.lineno, literals)

    # A binding the Host could never correlate, or naming no card, is refused when bound.
    for refused in (
        {**document, "session_id": "s" * (correlation + 1)},
        {**document, "roles": ["Alphalattice-CRO"]},
    ):
        with pytest.raises(NativeBridgeError, match="binding_invalid"):
            NativeResearchBinding.from_document(refused)
    # A carried value past the subject bound is refused by the bridge, before the Host.
    with pytest.raises(NativeBridgeError, match="activity_subject_invalid"):
        bridge.observation_request(
            tmp_path,
            binding,
            {
                "source": "native_usage",
                "usage": _usage("claude-code", model="m" * (subject_value + 1)),
            },
        )


def test_a_binding_is_found_up_from_any_folder_and_serves_its_session_and_specialists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A binding is found up from any folder and serves its session and specialists."""

    from alphalattice.interface.local_application import native_bridge as bridge
    from alphalattice.interface.local_application.native_setup import (
        bind_session,
        session_project,
    )

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    claude = tmp_path / "claude-project"
    (claude / ".claude" / "agents").mkdir(parents=True)
    shutil.copyfile(ROOT / ".claude/settings.json", claude / ".claude/settings.json")
    shutil.copyfile(ROOT / ".claude/agents/alphalattice_cro.md", claude / ".claude/agents/c.md")
    (claude / ".claude/agents/c.md").rename(claude / ".claude/agents/alphalattice_cro.md")
    declare_project(claude, "claude-code")
    below = claude / "deep" / "er"
    below.mkdir(parents=True)
    lead = str(uuid4())
    assert session_project(below, "claude-code") == claude
    with pytest.raises(NativeBridgeError, match="project_declaration_missing"):
        session_project(below, "codex")
    written = bind_session(claude, host="claude-code", session_id=lead, workspace=workspace)
    assert written["workspace"] == str(workspace.resolve()) and (claude / ".codex").is_dir()
    assert bind_session(claude, host="claude-code", session_id=lead, workspace=workspace)
    second = str(uuid4())
    before = (claude / ".codex" / BINDING_NAME).read_bytes()
    assert bind_session(claude, host="claude-code", session_id=second, workspace=workspace)
    assert (claude / ".codex" / BINDING_NAME).read_bytes() == before
    with pytest.raises(NativeBridgeError, match="binding_ambiguous"):
        bridge.NativeResearchBinding.find(below)
    found = bridge.NativeResearchBinding.find(below, session=("claude-code", lead))
    assert found is not None and found[0] == claude
    binding = found[1]
    assert binding.serves(("claude-code", lead)) and not binding.serves(("codex", lead))
    assert not binding.serves(("claude-code", str(uuid4())))
    assert bridge.NativeResearchBinding.find(tmp_path) is None

    # A Codex lead's specialists, by their own rollouts' spawn chains.
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex-home"))
    day = tmp_path / "codex-home" / "sessions" / "2026" / "10" / "03"
    day.mkdir(parents=True)

    def spawned(parent: str) -> str:
        thread = str(uuid4())
        meta = {
            "id": thread,
            "source": {"subagent": {"thread_spawn": {"parent_thread_id": parent}}},
        }
        record = json.dumps({"type": "session_meta", "payload": meta})
        (day / f"rollout-2026-10-03T00-00-00-{thread}.jsonl").write_text(record + "\n", "utf-8")
        return thread

    codex = bridge.NativeResearchBinding(
        session_id=lead, workspace=workspace, roles=("alphalattice_cro",), host="codex"
    )
    chain = [lead]
    for _hop in range(bridge.SPAWN_HOPS + 1):
        chain.append(spawned(chain[-1]))
    served = [codex.serves(("codex", thread)) for thread in chain]
    assert served == [True] * (bridge.SPAWN_HOPS + 1) + [False]
    assert not codex.serves(("codex", spawned(str(uuid4()))))
    assert not codex.serves(("claude-code", chain[1]))


def _declared_binding_project(tmp_path):
    """A labelled fixture project; bindings confer no live native credit or trust."""
    project = tmp_path / "project"
    (project / ".codex").mkdir(parents=True)
    (project / ".codex/config.toml").write_bytes((ROOT / ".codex/config.toml").read_bytes())
    (project / ".claude/agents").mkdir(parents=True)
    (project / ".claude/settings.json").write_bytes((ROOT / ".claude/settings.json").read_bytes())
    card = ".claude/agents/alphalattice_cro.md"
    (project / card).write_bytes((ROOT / card).read_bytes())
    for host in ("codex", "claude-code"):
        declare_project(project, host)
    workspace = project / "workspace"
    workspace.mkdir()
    return project, workspace


@pytest.mark.parametrize("problem", ("malformed_json", "wrong_key", "unknown_file", "oversized"))
def test_binding_collection_keeps_exact_readable_slots_and_reports_each_bad_record(
    tmp_path, problem
):
    """TE12: one malformed metadata item cannot erase another Session or select its scope."""
    from alphalattice.interface.local_application.native_bridge import (
        BINDING_BYTES,
        BINDING_DIRECTORY,
    )
    from alphalattice.interface.local_application.native_setup import bind_session

    project, workspace = _declared_binding_project(tmp_path)
    for session in ("fixture-first", "fixture-second"):
        assert bind_session(project, host="codex", session_id=session, workspace=workspace)
    selected = NativeResearchBinding.read(project, session=("codex", "fixture-second"))
    before = selected.record_path(project).read_bytes()
    directory = project / ".codex" / BINDING_DIRECTORY
    bad = directory / ("blake3-" + "0" * 64 + ".json")
    if problem == "malformed_json":
        bad.write_bytes(b"{broken")
    elif problem == "oversized":
        bad.write_bytes(b"x" * (BINDING_BYTES + 1))
    elif problem == "unknown_file":
        bad = directory / "unknown.json"
        bad.write_bytes(before)
    else:
        bad.write_bytes(before)
    bindings, refusals = NativeResearchBinding.binding_entries(project)
    assert {(each.host, each.session_id) for each in bindings} == {
        ("codex", "fixture-first"),
        ("codex", "fixture-second"),
    }
    assert len(refusals) == 1
    assert refusals[0]["binding_key"] == bad.name
    assert refusals[0]["failure_code"] == (
        "native_bridge.binding_path_invalid"
        if problem == "unknown_file"
        else "native_bridge.binding_invalid"
    )
    assert NativeResearchBinding.read(project, session=("codex", "fixture-second")) == selected
    assert selected.record_path(project).read_bytes() == before
    with pytest.raises(NativeBridgeError, match=r"binding_(path_)?invalid"):
        NativeResearchBinding.read(project)


@pytest.mark.parametrize("inner_host", ("codex", "claude-code"))
def test_binding_discovery_stops_at_the_nearest_configured_project_even_when_unbound(
    tmp_path, inner_host
):
    """An outer exact Session record grants no implicit workspace to an inner project."""
    from alphalattice.interface.local_application.native_setup import bind_session

    outer, workspace = _declared_binding_project(tmp_path)
    assert bind_session(outer, host="codex", session_id="fixture-parent", workspace=workspace)
    before = (outer / ".codex" / BINDING_NAME).read_bytes()
    inner = outer / "inner"
    inner.mkdir()
    declare_project(inner, inner_host)
    below = inner / "notes"
    below.mkdir()
    if inner_host == "codex":
        assert NativeResearchBinding.find(below, session=("codex", "fixture-parent")) is None
    else:
        with pytest.raises(NativeBridgeError, match="project_mismatch"):
            NativeResearchBinding.find(below, session=("codex", "fixture-parent"))
    assert NativeResearchBinding.find(below) is None
    assert (outer / ".codex" / BINDING_NAME).read_bytes() == before
    assert NativeResearchBinding.find(outer, session=("codex", "fixture-parent"))[0] == outer


def test_an_unrelated_read_binding_cannot_discover_an_off_parents_child(tmp_path, monkeypatch):
    """OFF is a project privacy boundary for unknown children, independent of other slots."""
    from alphalattice.interface.local_application.native_setup import bind_session

    project, workspace = _declared_binding_project(tmp_path)
    assert bind_session(
        project, host="codex", session_id="fixture-off-parent", workspace=workspace, usage="off"
    )
    assert bind_session(
        project, host="codex", session_id="fixture-unrelated-read", workspace=workspace
    )
    home = tmp_path / "synthetic-codex-home"
    home.mkdir()
    monkeypatch.setenv("CODEX_HOME", str(home))
    scan = os.scandir
    opening = Path.open

    def no_discovery(path):
        assert not Path(path).is_relative_to(home), "OFF must not discover native files"
        return scan(path)

    def no_native_open(path, mode="r", *args, **kwargs):
        assert not path.is_relative_to(home), "OFF must not open a child or parent native file"
        return opening(path, mode, *args, **kwargs)

    with monkeypatch.context() as native_guard:
        native_guard.setattr(os, "scandir", no_discovery)
        native_guard.setattr(Path, "open", no_native_open)
        with pytest.raises(AssertionError, match="OFF must not discover native files"):
            os.scandir(home)
        with pytest.raises(AssertionError, match="OFF must not open a child or parent native file"):
            (home / "child.jsonl").open()
        assert (
            NativeResearchBinding.find(project, session=("codex", "fixture-unbound-child")) is None
        )
        exact = NativeResearchBinding.find(project, session=("codex", "fixture-unrelated-read"))
        assert exact[1].session_id == "fixture-unrelated-read"
        assert (
            NativeResearchBinding.read(project, session=("codex", "fixture-off-parent")).usage
            == "OFF"
        )
