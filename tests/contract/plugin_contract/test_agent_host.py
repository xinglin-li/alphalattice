"""The native provider answers typed calls across the registered guarded boundary."""

from __future__ import annotations

import json
import re
import shutil
import sys
import threading
from dataclasses import replace
from fnmatch import fnmatchcase
from functools import partial
from importlib import metadata
from pathlib import Path
from typing import Any

import pytest
import yaml

from alphalattice.capabilities.knowledge import pages
from alphalattice.control.product_host.plugins import registry
from alphalattice.control.product_host.plugins.registry import (
    PluginRefused,
    agent_host_profile,
    run_agent_host,
)
from alphalattice.control.task_control.plugin_child import GuardedPlugin
from alphalattice.foundation.data_layer.chain import digest
from alphalattice.interface.local_application import mcp_stdio, native_setup
from alphalattice.interface.local_application.native_bridge import HOSTS
from alphalattice.interface.local_application.native_usage import native_host_scope
from alphalattice.interface.local_application.project_instructions import shipped_digests, whose
from alphalattice.interface.local_application.request_offers import bundle_command
from alphalattice.interface.local_application.thin_cli import (
    AGENT_SESSION_VARIABLES,
    CLI_ENVIRONMENT,
)
from alphalattice.kernel.config import (
    AGENT_HOSTS,
    Config,
    agent_app,
    agent_hosts,
    declared_agent_hosts,
)
from alphalattice.kernel.door import Decisions
from alphalattice.kernel.identity import integrity_blake3_canonical, integrity_blake3_path
from alphalattice.protocols.plugin_contract.agent_host import (
    CARD_FOLDER,
    CARD_TOOLS,
    Configure,
    Describe,
    HookSettings,
    HostProfile,
    HostReply,
    NativeOtlpName,
    Normalize,
    Probe,
    RoleTools,
    Session,
    SessionCommand,
    Wake,
    WakeProcessResult,
    WorkspaceDirectories,
    app_file_problems,
)

TEST_SOURCE = "src/alphalattice/protocols/plugin_contract/agent_host.py"
SEAM = "alphalattice.agent_hosts"
IMPLEMENTATIONS = tuple(AGENT_HOSTS)
HOST = "claude-code"
ADAPTER = "alphalattice.control.product_host.plugins.agent_app"
FOLDER = Path(registry.__file__).parent / "agent_apps"
NAMED = {name: name.lower() for name in CARD_TOOLS}
OWN_CARDS = [name for name in IMPLEMENTATIONS if agent_host_profile(name).role_tools]
OWN = {"role_tools": NAMED, "roles": ".my-agent/agents"}
PAGE = Path(__file__).resolve().parents[3] / "docs/public-source/plugins.md"
CHINESE_PAGE = PAGE.parents[1] / "site/prose/zh/guide/handbook/plugins.md"


def _sections(page: Path) -> dict[str, pages.Section]:
    return dict(pages.sections_of(page.read_text(encoding="utf-8"), ""))


def _least_app_file(sections: dict[str, pages.Section]) -> str:
    section = sections["#the-least-a-file-says"]
    (example,) = re.findall(r"(?ms)^```json\n(.*?)\n```$", section.words)
    return example


@pytest.mark.proves("plugin_contract.an_agent_app_is_its_declaration")
@pytest.mark.parametrize("host", IMPLEMENTATIONS, ids=IMPLEMENTATIONS)
def test_an_app_is_known_everywhere_by_its_declaration(host: str) -> None:
    """The console, the environment port and the Host's records read an app's names from the file
    the registry verifies."""
    profile = agent_host_profile(host)
    light = AGENT_HOSTS[host]
    assert light._asdict() == {name: getattr(profile, name) for name in light._fields}
    assert host in HOSTS
    assert dict(AGENT_SESSION_VARIABLES)[host] == profile.session_variable
    variables = {profile.session_variable: "s-1"}
    if profile.home_variable is not None:
        variables[profile.home_variable] = "folder"
    assert variables.keys() <= {*CLI_ENVIRONMENT}
    settings = Config(variables).public
    assert {name: settings.get(name) for name in variables} == variables


@pytest.mark.proves("plugin_contract.an_agent_app_is_its_declaration")
def test_an_app_is_added_by_the_one_file_its_page_shows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The least file on the page for app authors makes one more app and sets up a folder, whose
    session reads the guide, the Skill and every role there and writes no settings file."""
    english, chinese = _sections(PAGE), _sections(CHINESE_PAGE)
    declared = json.loads(_least_app_file(english))
    assert app_file_problems("my-agent", _least_app_file(chinese).encode(), ()) == []
    fields_shown = english["#what-more-a-file-can-say"].words
    other_fields = HostProfile.model_fields.keys() - declared.keys()
    assert {name for name in other_fields if f"`{name}`" not in fields_shown} == {"schema_version"}
    assert HostProfile.model_validate(declared).behavior == AGENT_HOSTS["agent"].behavior
    without_route = {key: value for key, value in declared.items() if key != "first_request"}
    assert app_file_problems("my-agent", json.dumps(without_route).encode(), ())[0]["field"] == (
        "first_request"
    )
    declared["behavior"] = {
        "mcp_client_prefixes": ["fixture app"],
        "noninteractive_mcp_hints": True,
        "mcp_session_tools": True,
        "windows_server_start": "host.open_the_workbench",
    }
    least = json.dumps(declared)
    apps, project = tmp_path / "apps", tmp_path / "project"
    shutil.copytree(FOLDER, apps)
    (apps / "my-agent.json").write_text(least, encoding="utf-8")
    found = declared_agent_hosts(apps)
    assert found.keys() == {*AGENT_HOSTS, "my-agent"}
    profile = HostProfile.model_validate_json(least)
    assert found["my-agent"]._asdict() == {
        name: getattr(profile, name) for name in found["my-agent"]._fields
    }

    monkeypatch.setattr(
        native_setup.sys, "argv", ["native", "check-app", str(apps / "my-agent.json")]
    )
    assert native_setup.main() == 0
    assert json.loads(capsys.readouterr().out)["status"] == "APP_FILE_VALID"
    monkeypatch.setattr(native_setup, "HOSTS", tuple(found))
    monkeypatch.setattr(native_setup, "AGENT_APPS", apps)
    monkeypatch.setattr(native_setup, "INSTALLED", True)
    monkeypatch.setattr(native_setup, "ROOT", project)
    legacy = declared.copy()
    del legacy["first_request"]
    (apps / "my-agent.json").write_text(json.dumps(legacy), encoding="utf-8")
    profile = HostProfile.model_validate(legacy)
    assert profile.first_request.guidance == profile.first_request.tools == "unmeasured"
    monkeypatch.setattr(native_setup.sys, "argv", ["native", "configure", "--host", "my-agent"])
    with native_host_scope(
        lambda name: profile if name == "my-agent" else agent_host_profile(name)
    ):
        assert native_setup.main() == 0
        assert native_setup.session_project(project, "my-agent") == project
    answer = json.loads(capsys.readouterr().out)
    assert answer["status"] == "LOCAL_DECLARATIONS_VALIDATED"
    read_on = answer["continue_here"]
    assert "open_session" not in read_on
    assert all(Path(path).is_file() for path in read_on["read"])
    cards = {path.name for path in Path(read_on["specialists"]).iterdir()}
    assert "alphalattice_evidence_analyst.md" in cards
    assert not (project / profile.configuration).exists()

    monkeypatch.setattr(agent_hosts, "AGENT_HOSTS", found)
    for name, hints_expected in (("Fixture App 1.0", True), ("undeclared", False)):
        hints = {tool.name: tool.annotations for tool in mcp_stdio.tools_for(name)}
        told = [hints[one] for one in ("run", *mcp_stdio.ANSWERS)]
        unasked = [one is not None and one.destructive_hint is False for one in told]
        assert unasked == [hints_expected] * 3
        again = {one for one, hint in hints.items() if hint and hint.idempotent_hint}
        assert again == {"serve_workspace", "committee_submit"}
    workspace, data_root = project / "workspaces" / "my-research", tmp_path / "data"
    assert mcp_stdio.holds_its_host("Fixture App 1.0") is (sys.platform == "win32")
    assert mcp_stdio.member_session(
        "Fixture App 1.0", {"threadId": "fixture"}, {"step": "fixture"}
    ) == ("my-agent", "fixture")
    app_file = apps / "my-agent.json"
    transport = json.loads((FOLDER / "codex.json").read_bytes())["wake_transport"]
    for changes, field, problem in (
        ({"behavior": {"mcp_session_tools": "yes"}}, "behavior", "mcp_session_tools"),
        (
            {"behavior": {"mcp_client_prefixes": ["codex"]}},
            "behavior.mcp_client_prefixes",
            "mcp_client_prefixes",
        ),
        (
            {"behavior": {"first_use_message": "first_use.unknown_to_the_catalog"}},
            "behavior.first_use_message",
            "first_use_message",
        ),
        (
            {"behavior": {"first_use_message": "research_update.data_update_settles_inputs"}},
            "behavior.first_use_message",
            "subject",
        ),
        (
            {"supports_wake": True, "wake_transport": transport},
            "supports_wake",
            "track_session_requests",
        ),
    ):
        invalid = json.dumps(declared | changes).encode()
        assert app_file_problems("my-agent", invalid, AGENT_HOSTS.values())[0]["field"] == field
        app_file.write_bytes(invalid)
        monkeypatch.setattr(native_setup.sys, "argv", ["native", "check-app", str(app_file)])
        assert native_setup.main() != 0
        assert json.loads(capsys.readouterr().out)["fields"][0]["field"] == field
        with pytest.raises(ValueError, match=problem):
            declared_agent_hosts(apps)
    wake_app = declared | {
        "supports_wake": True,
        "wake_transport": transport,
        "behavior": declared["behavior"] | {"track_session_requests": True},
    }
    app_file.write_text(json.dumps(wake_app), encoding="utf-8")
    assert app_file_problems("my-agent", app_file.read_bytes(), AGENT_HOSTS.values()) == []
    assert declared_agent_hosts(apps)["my-agent"].supports_wake
    app_file.write_text(least, encoding="utf-8")
    launches = []

    def start(workspace, root, **options):
        launches.append((workspace, root, options["port"]))
        return mcp_stdio.HostStartOutcome.READY, "http://127.0.0.1:48000"

    monkeypatch.setattr(mcp_stdio, "serve_target", lambda _args, **_: (workspace, data_root))
    monkeypatch.setattr(mcp_stdio, "serve_held", start)
    first = mcp_stdio.serve_workspace({"port": 48000}, cwd=project, client="Fixture App 1.0")
    assert first["status"] == "STARTED"
    assert launches == [(workspace, data_root, 48000)]
    assert first["next_command_launch"] == f"{profile.follow[0].upper()}{profile.follow[1:]}."
    assert "<their exact sentence>" in first["next_command"]
    assert agent_app("unrecognized").behavior == agent_app("agent").behavior
    assert (
        mcp_stdio.member_session("codexlike", {"threadId": "attempt"}, {"step": "attempt"}) is None
    )
    assert (
        mcp_stdio.member_session("unrecognized", {"threadId": "attempt"}, {"step": "attempt"})
        is None
    )


_BUNDLE = ("bundle submit", "session unbind", "--workspace * session bind")
CARD_COMMANDS = {
    "alphalattice_evidence_analyst": _BUNDLE,
    "alphalattice_cro": _BUNDLE,
    "alphalattice_committee_cro": ("committee submit", "committee wait"),
}
"""Every command a card allows by itself; the page tells the person of each."""


def _decided(rules: list[tuple[str, str, str]], action: str, resource: str) -> str:
    """What an app that reads permissions does: the last rule that fits decides."""
    return next(
        effect
        for name, place, effect in reversed(rules)
        if fnmatchcase(action, name) and fnmatchcase(resource, place)
    )


@pytest.mark.proves("plugin_contract.a_helpers_card_is_in_its_apps_own_form")
@pytest.mark.parametrize("host", OWN_CARDS, ids=OWN_CARDS)
def test_a_folder_set_up_for_an_app_holds_every_helper_in_its_form(
    host: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Each helper has its tools by the app's names and no other, its shell the commands its shipped
    card lists, reads the same words and names no model; what the person denied stays so."""
    profile = agent_host_profile(host)
    assert profile.role_tools is not None
    monkeypatch.setattr(native_setup, "INSTALLED", True)
    monkeypatch.setattr(native_setup, "ROOT", tmp_path)
    monkeypatch.setattr(native_setup.sys, "argv", ["native", "configure", "--host", host])
    launch = (str(tmp_path / "our tools (x86)" / "alphalattice"),)
    monkeypatch.setattr(native_setup, "bundle_tool_command", lambda: launch)
    with native_host_scope(agent_host_profile):
        assert native_setup.main() == 0
        known = shipped_digests()
    answer = json.loads(capsys.readouterr().out)
    assert Path(answer["continue_here"]["specialists"]) == tmp_path / profile.roles
    assert not (tmp_path / ".claude").exists()
    for shipped in (native_setup.RESOURCE_ROOT / CARD_FOLDER).glob("*.md"):
        name = f"{profile.roles}/{shipped.name}"
        card = (tmp_path / name).read_text(encoding="utf-8")
        version = {"path": name, "blake3": digest((tmp_path / name).read_bytes())}
        assert whose([version], known) == "ours"
        _, header, role = card.split("---\n", 2)
        fields = yaml.safe_load(header)
        ours = shipped.read_text(encoding="utf-8")
        named = CARD_TOOLS if "Grep" in ours.split("---\n", 2)[1] else ("Read", "Write", "Bash")
        listed = re.findall(r"Bash\(alphalattice (.*?):\*\)", ours)
        if profile.role_form == "permissions":
            assert fields.keys() == {"name", "description", "mode", "permissions"}
            assert fields["mode"] == "subagent", "a helper, and no agent the person starts"
            rows = [tuple(row.values()) for row in fields["permissions"]]
            theirs = [("external_directory", "D:/mine/*"), ("read", "secrets/*"), ("edit", "x")]
            rules = [("*", "*", "allow"), *((*one, "deny") for one in theirs), *rows]
            decided = partial(_decided, rules)
            assert {decided(*one) for one in theirs} == {"deny"}
            assert decided("external_directory", "D:/bundles/*") == "allow", "as the person left it"
            commands = CARD_COMMANDS.get(shipped.stem, ())
            programs = {True: launch[0].replace("\\", "/"), False: native_setup.tool_command()[0]}
            printed = {True: bundle_command(launch), False: programs[False]}
            allowed = [
                f"{program} {words} *"
                for words in commands
                for ours in [words[0] in "bc"]
                for program in (
                    printed[ours],
                    f"& {printed[ours]}",
                    f'& "{programs[ours]}"',
                    f"& '{programs[ours]}'",
                )
            ]
            assert [row for row in rows if row[2] == "allow"] == [
                ("shell", place, "allow") for place in allowed
            ]
            told = {f"`{' '.join(words.split()[-2:])}`" for words in commands}
            assert not {one for one in told if one not in PAGE.read_text(encoding="utf-8")}
            refused = partial(_decided, [("*", "*", "allow"), ("shell", "*", "deny"), *rows])
            assert {refused("shell", place) for place in allowed} <= {"allow"}, "as the page says"
            others = {("notes_send", "*"), ("subagent", "general"), ("webfetch", "https://a.b/c")}
            assert {decided(*one) for one in others} == {"deny"}
            assert decided("shell", "git status") == ("deny" if listed else "allow")
            tools = {name for name in profile.role_tools.values() if decided(name, "*") == "allow"}
            tools |= {"shell"} if listed else set()
        else:
            assert fields.keys() == {"name", "description", "tools"}
            assert f"tools: {fields['tools']}\n" in header
            tools = fields["tools"].split(", ")
        assert sorted(tools) == sorted({profile.role_tools[name] for name in named})
        assert role.splitlines()[-1] == ours.splitlines()[-1]


@pytest.mark.proves("plugin_contract.a_helpers_card_is_in_its_apps_own_form")
@pytest.mark.parametrize("installed", [True, False], ids=["installed", "source-checkout"])
def test_a_card_the_person_has_is_never_written_over(
    installed: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    """Setup names the person's own card and writes none; what it made itself it accepts again.
    A bare folder has no environment of a checkout's, which setup asks for after the cards."""
    monkeypatch.setattr(native_setup, "INSTALLED", installed)
    monkeypatch.setattr(native_setup, "ROOT", tmp_path)
    monkeypatch.setattr(native_setup.sys, "argv", ["native", "configure", "--host", "vs-code"])
    (tmp_path / ".github/agents").mkdir(parents=True)
    theirs = tmp_path / ".github/agents/alphalattice_cro.md"
    theirs.write_text("mine", encoding="utf-8")
    with native_host_scope(agent_host_profile):
        assert native_setup.main() == 2
        refused = json.loads(capsys.readouterr().out)
        assert refused["configuration_file"] == ".github/agents/alphalattice_cro.md"
        assert [path.read_text("utf-8") for path in theirs.parent.iterdir()] == ["mine"]
        theirs.unlink()
        for _ in range(2):
            native_setup.main()
            answered = json.loads(capsys.readouterr().out)
            missing = None if installed else "native_bridge.local_environment_missing"
            assert answered.get("failure_code") == missing
            assert theirs.is_file()


@pytest.mark.proves("plugin_contract.our_server_stands_in_its_apps_settings")
def test_setup_refuses_a_vibe_alias_of_its_server_before_writing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    """Vibe treats the person's existing alias as the product server's name."""
    name = ".vibe/config.toml"
    path = tmp_path / name
    path.parent.mkdir()
    original = b'mcp_servers = [{name = "_alphalattice", transport = "stdio", command = "node"}]\n'
    path.write_bytes(original)
    template = (
        '[[mcp_servers]]\nname = "alphalattice"\ntransport = "stdio"\n'
        'command = "alphalattice-mcp"\n'
    )
    monkeypatch.setattr(native_setup, "ROOT", tmp_path)
    monkeypatch.setattr(native_setup, "INSTALLED", True)
    monkeypatch.setattr(
        native_setup,
        "generated_apps",
        lambda _: {"vibe": {"servers": [name], "files": {name: template}}},
    )
    monkeypatch.setattr(native_setup.project_layout, "own_launch", lambda: ("alphalattice",))
    monkeypatch.setattr(native_setup.sys, "argv", ["native", "configure", "--host", "vibe"])

    with native_host_scope(agent_host_profile):
        assert native_setup.main() == 2
    refusal = json.loads(capsys.readouterr().out)
    assert refusal["failure_code"] == "native_bridge.existing_configuration_differs"
    assert refusal["configuration_file"] == name
    assert "_alphalattice" in refusal["detail"]
    assert path.read_bytes() == original
    assert [item for item in tmp_path.rglob("*") if item.is_file()] == [path]


@pytest.mark.proves("plugin_contract.our_server_stands_in_its_apps_settings")
@pytest.mark.parametrize("installed", [True, False], ids=["installed", "source-checkout"])
def test_setup_lists_our_server_and_keeps_every_setting_of_the_persons(
    installed: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    """The entry starts this installation's own server. Another that stands under its name stays
    as it is and is named, for its launch may be the person's own, and in a project that holds
    texts of ours those are still renewed; a settings file we cannot read stops setup."""
    monkeypatch.setattr(native_setup, "INSTALLED", installed)
    monkeypatch.setattr(native_setup, "ROOT", tmp_path)
    monkeypatch.setattr(native_setup.sys, "argv", ["native", "configure", "--host", "opencode"])
    settings = tmp_path / ".opencode/opencode.json"

    def after(before: str | None) -> tuple[str, dict[str, Any]]:
        if before is not None:
            settings.write_text(before, encoding="utf-8")
        with native_host_scope(agent_host_profile):
            native_setup.main()
        return settings.read_text(encoding="utf-8"), json.loads(capsys.readouterr().out)

    made = json.loads(after(None)[0])
    ours = made["mcp"]["servers"]["alphalattice"]
    assert made == {"mcp": {"servers": {"alphalattice": ours}}}
    assert ours.keys() == {"type", "command", "codemode"} and ours["codemode"] is False
    assert Path(ours["command"][-1]).stem == "alphalattice-mcp"

    theirs = {"model": "a/b", "mcp": {"timeout": {"startup": 9}, "servers": {"x": {"url": "y"}}}}
    joined = json.loads(after(json.dumps(theirs))[0])
    assert joined["mcp"]["servers"].pop("alphalattice") == ours
    assert joined == theirs

    assert after(json.dumps(made))[0] == json.dumps(made)
    for another in ({"command": ["mine"]}, {"codemode": True}):
        kept = json.dumps({"mcp": {"servers": {"alphalattice": ours | another}}})
        text, said = after(kept)
        assert text == kept and "mcp.servers.alphalattice" in said["detail"]
        named = said["kept"][0]["file"] if installed else said["configuration_file"]
        assert named == ".opencode/opencode.json"
    text, refused = after('{"model": "a/b"} // mine')
    assert text == '{"model": "a/b"} // mine'
    assert refused["configuration_file"] == ".opencode/opencode.json"

    if installed:
        project = tmp_path / "continue-project"
        path = project / ".continue/mcpServers/mcp.json"
        path.parent.mkdir(parents=True)
        monkeypatch.setattr(native_setup, "ROOT", project)
        monkeypatch.setattr(native_setup.sys, "argv", ["native", "configure", "--host", "continue"])
        monkeypatch.setattr(
            native_setup.project_layout,
            "own_launch",
            lambda: ("owned uv", "tool", "run", "alphalattice"),
        )
        relative = path.relative_to(project).as_posix()
        template = {
            "mcpServers": {"alphalattice": {"command": "alphalattice-mcp", "type": "stdio"}}
        }
        reads = []

        skill = ".continue/skills/alphalattice-research/SKILL.md"
        other_role = project / ".claude/agents/alphalattice_factor.md"
        other_role.parent.mkdir(parents=True)
        other_role.write_bytes(b"Personal role for Claude only.\n")

        def templates(root):
            reads.append(root)
            return {
                "continue": {
                    "servers": [relative],
                    "files": {relative: json.dumps(template), skill: "# Research\n"},
                }
            }

        monkeypatch.setattr(native_setup, "generated_apps", templates)
        original = '{// project choice\n"model":"my-model","mcpServers":{"mine":{"type":null,"url":"https://mine"},},\n}\n'
        path.write_text(original, encoding="utf-8")
        with native_host_scope(agent_host_profile):
            assert native_setup.main() == 0
        assert reads == [native_setup.RESOURCE_ROOT]
        configured = json.loads(capsys.readouterr().out)
        assert configured["host"] == "continue"
        assert configured["status"] == "LOCAL_DECLARATIONS_CONFIGURED"
        assert configured["detail"] == native_setup.worded("native_setup.product_mcp_entry_checked")
        assert configured["continue_here"]["read"] == [
            str(project / "AGENTS.md"),
            str(project / skill),
        ]
        assert "specialists" not in configured["continue_here"]
        assert other_role.read_bytes() == b"Personal role for Claude only.\n"
        assert list(other_role.parent.iterdir()) == [other_role]
        written = path.read_text(encoding="utf-8")
        value = json.loads(native_setup._jsonc_text(written)[1])
        assert "// project choice" in written and value["model"] == "my-model"
        servers = value["mcpServers"]
        assert servers["mine"] == {"type": None, "url": "https://mine"}
        assert servers["alphalattice"] == {
            "type": "stdio",
            "command": "owned uv",
            "args": ["tool", "run", "alphalattice-mcp"],
        }

        servers["alphalattice"]["args"].append("--different")
        personal = json.dumps(value)
        path.write_text(personal, encoding="utf-8")
        with native_host_scope(agent_host_profile):
            assert native_setup.main() == 2
        refusal = json.loads(capsys.readouterr().out)
        assert refusal["failure_code"] == "native_bridge.existing_configuration_differs"
        assert path.read_text(encoding="utf-8") == personal

        bad_project = tmp_path / "continue-refused"
        bad_settings = bad_project / relative
        bad_settings.parent.mkdir(parents=True)
        malformed = b'{"mcpServers": {'
        bad_settings.write_bytes(malformed)
        monkeypatch.setattr(native_setup, "ROOT", bad_project)
        with native_host_scope(agent_host_profile):
            assert native_setup.main() == 2
        refusal = json.loads(capsys.readouterr().out)
        assert refusal["app"] == "continue"
        assert refusal["configuration_file"] == relative
        assert json.loads(refusal["manual_configuration"])["mcpServers"] == {
            "alphalattice": {
                "type": "stdio",
                "command": "owned uv",
                "args": ["tool", "run", "alphalattice-mcp"],
            }
        }
        assert bad_settings.read_bytes() == malformed
        assert [entry for entry in bad_project.rglob("*") if entry.is_file()] == [bad_settings]


@pytest.mark.proves("plugin_contract.an_agent_app_is_its_declaration")
def test_an_app_on_the_shared_cards_may_leave_their_model_out() -> None:
    """Its helpers then run on the session's model, and none is shown for them."""
    least = json.loads(_least_app_file(_sections(PAGE)))
    body = json.dumps(least | {"role_model": None}).encode()
    assert app_file_problems("my-agent", body, ()) == []
    header = "---\nmodel: haiku\neffort: medium\n---"
    assert HostProfile.model_validate_json(body).role_pins(header) == {"role_effort": "medium"}


@pytest.mark.proves("plugin_contract.an_agent_app_is_its_declaration")
@pytest.mark.parametrize(
    ("changed", "problem"),
    [
        ({"shel": "posix"}, ("shel", "is no field of an app's file", "shell")),
        ({"shell": "power-shell"}, ("shell", "'posix' or 'powershell'", "powershell")),
        ({"telemetry": {"prefixes": "x"}}, ("telemetry.prefixes", "is no field", "prefix")),
        ({"start_member": "start()"}, ("start_member", "no {role}", None)),
        ({"follow": None}, ("follow", "valid string", None)),
        ({"host_id": "another"}, ("host_id", "is not the file's name, my-agent", None)),
        ({"configuration": "my-agent.json"}, ("configuration", "the app's own folder", None)),
        ({"role_tools": {"Read": "read"}}, ("role_tools", "no name for Write, Edit, Grep", None)),
        ({"role_tools": NAMED | {"Web": "web"}}, ("role_tools", "names Web, which no", None)),
        (
            {"role_tools": NAMED | {"Bash": "run,edit"}},
            ("role_tools", "gives Bash no single", None),
        ),
        (
            {"role_tools": NAMED | {"Edit": "edit\nmodel: x"}},
            ("role_tools", "gives Edit no single", None),
        ),
        ({"role_tools": NAMED}, ("roles", "the cards of its own form", None)),
        ({"roles": ".my-agent/agents"}, ("role_tools", "cards in another folder", None)),
        (OWN | {"role_suffix": ".toml"}, ("role_suffix", "is .md where setup writes", None)),
        (OWN | {"role_model": "llm"}, ("role_model", "is model as our cards say it", None)),
        ({"role_form": "permissions"}, ("role_form", "is of the cards setup writes", None)),
        ({"role_withheld": ["web*"]}, ("role_withheld", "is of a card's permissions", None)),
        ({"role_effort": "depth"}, ("role_effort", "is effort as our cards say it", None)),
        ({"session_variable": "A;B"}, ("session_variable", "no name of an environment", None)),
        ({"configuration": ".codex/x.json"}, ("configuration", "that marks Codex", None)),
        (
            {"session_variable": AGENT_HOSTS[HOST].session_variable},
            ("session_variable", "the sessions of Claude Code", None),
        ),
    ],
    ids=lambda value: next(iter(value)) if isinstance(value, dict) else "",
)
def test_a_file_that_declares_no_app_is_refused_by_its_field(
    changed: dict[str, object],
    problem: tuple[str, str, str | None],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The check names each field at fault, with the nearest name or value that works."""
    least = json.loads(_least_app_file(_sections(PAGE)))
    file = tmp_path / "my-agent.json"
    file.write_text(json.dumps(least | changed), encoding="utf-8")
    monkeypatch.setattr(native_setup.sys, "argv", ["native", "check-app", str(file)])
    assert native_setup.main() == 2
    answer = json.loads(capsys.readouterr().out)
    assert answer["failure_code"] == "native_bridge.app_file_refused"
    named = {row["field"]: row for row in answer["fields"]}
    field, words, nearest = problem
    assert words in named[field]["problem"]
    assert named[field].get("nearest") == nearest


@pytest.mark.proves("plugin_contract.agent_host_dispatch_keeps_the_admitted_native_scope")
@pytest.mark.parametrize("host", IMPLEMENTATIONS, ids=IMPLEMENTATIONS)
def test_bundled_host_answers_typed_calls_without_importing_its_entry(
    host: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = agent_host_profile(host)
    session = Session(
        session_id="kept-session", role_header="---\nmodel: sonnet\neffort: medium\n---"
    )
    cases = (
        (Describe(), profile.model_dump(mode="json")),
        (Probe(declaration=True, session_bound=False), {"ready": False}),
        (
            session,
            {
                "session_id": "kept-session",
                "pins": {"role_model": "sonnet", "role_effort": "medium"},
            },
        ),
        (Configure(fields=SessionCommand()), {"argv": list(profile.continuation)}),
        (
            Configure(fields=HookSettings(matchers={"SubagentStart": (None, "^alphalattice_.*$")})),
            {"removed": {"SubagentStart": [1], "SubagentStop": []}},
        ),
        (
            Configure(
                fields=WorkspaceDirectories(admitted=("held", "new"), previously_granted=("held",))
            ),
            {"added": ["new"]},
        ),
        (
            Configure(
                fields=RoleTools(
                    installed="installed",
                    launchers=("bundled",),
                    roles={
                        "role.md": (
                            "---\ntools: Bash(installed bundle submit:*), "
                            "Bash(installed workspace show:*)\n---\n"
                        )
                    },
                )
            ),
            {
                "versions": [
                    {
                        "role.md": (
                            '---\ntools: "Bash(bundled bundle submit:*), '
                            'Bash(installed workspace show:*)"\n---\n'
                        )
                    }
                ]
            },
        ),
        (
            Normalize(
                observations=(
                    NativeOtlpName(name="api_request", service="claude_code"),
                    NativeOtlpName(name="unrecognized", service="claude-code"),
                )
            ),
            {"names": ["claude_code.api_request", None]},
        ),
        (Wake(session_id="kept-session"), {"supported": False}),
    )
    if host not in {HOST, "codex"}:  # what every app answers, whatever else its file says
        cases = (cases[0], cases[1], cases[3])
    elif host == "codex":
        thread = "kept-thread"
        line = "Read the Task.\nThen verify it."
        observed = WakeProcessResult(
            status="exit_failed",
            detail="Error: no rollout found for thread id kept-thread (code -32603)",
        )
        cases = (
            cases[0],
            cases[1],
            (
                Session(
                    session_id=thread,
                    role_header='model = "gpt-6-luna"\nmodel_reasoning_effort = "high"',
                ),
                {"session_id": thread, "pins": {"role_model": "gpt-6-luna", "role_effort": "high"}},
            ),
            cases[3],
            (
                Normalize(
                    observations=(
                        NativeOtlpName(name="codex.api_request"),
                        NativeOtlpName(name="api_request"),
                    )
                ),
                {"names": ["codex.api_request", None]},
            ),
            (
                Wake(session_id=thread, line=line),
                {
                    "session_id": thread,
                    "argv": ["queue", "--thread", thread, "--message", line],
                    "process_kind": "codex_wake_queue",
                    "deadline_seconds": 60,
                },
            ),
            (
                Wake(session_id=thread, line=line, observed=observed),
                {
                    "session_id": thread,
                    "delivered": False,
                    "failure": "local_client.codex_thread_not_found",
                    "detail": observed.detail,
                },
            ),
        )
    monkeypatch.delitem(sys.modules, ADAPTER, raising=False)
    for request, expected in cases:
        actual = run_agent_host(host, request)
        assert actual.model_dump(mode="json") == {
            "schema_version": "1",
            "host_id": host,
            "operation": request.operation,
            "value": expected,
        }
    assert ADAPTER not in sys.modules
    from alphalattice.control.product_host.plugins.agent_app import project

    asked = {"request": cases[1][0], "profile": profile}
    own = project({name: value.model_dump(mode="json") for name, value in asked.items()}, None)
    assert own == run_agent_host(host, cases[1][0]).model_dump(mode="json")


@pytest.mark.proves("plugin_contract.agent_host_dispatch_keeps_the_admitted_native_scope")
def test_verified_host_reply_cannot_substitute_a_foreign_session(monkeypatch) -> None:
    profile = agent_host_profile(HOST)
    refused = (
        (Probe(declaration=False, session_bound=True), {"ready": True}),
        (Probe(declaration=True, session_bound=True), {"ready": 1}),
        (Configure(fields=SessionCommand()), {"added": []}),
        (Configure(fields=SessionCommand()), {"argv": ["foreign"]}),
        (
            Configure(
                fields=HookSettings(
                    matchers={"SubagentStart": (profile.markdown_setup.retired_hook_matcher,)}
                )
            ),
            {"removed": {"SubagentStart": [False], "SubagentStop": []}},
        ),
        (
            Configure(fields=WorkspaceDirectories(admitted=("owned",), previously_granted=())),
            {"added": ["outside"]},
        ),
        (
            Configure(
                fields=RoleTools(installed="local", launchers=("bundle",), roles={"keep.md": ""})
            ),
            {"versions": [{"foreign.md": ""}]},
        ),
        (Wake(session_id="kept-session"), {"supported": True}),
    )
    for request, value in refused:
        reply = HostReply.model_validate(
            {"host_id": HOST, "operation": request.operation, "value": value}
        )
        assert not reply.binds(request, profile), request

    codex = agent_host_profile("codex")
    for request, changed in (
        (Wake(session_id="kept", line="read"), {"argv": ["queue", "--thread", "other"]}),
        (
            Wake(session_id="kept", line="read", observed=WakeProcessResult(status="timeout")),
            {"delivered": True},
        ),
    ):
        reply = HostReply.project(request, codex)
        forged = reply.model_copy(update={"value": reply.value | changed})
        assert not forged.binds(request, codex)

    original = GuardedPlugin.guarded

    def substituted(plugin, context, started=None):
        entry_source = plugin.entry.partition(":")[0].replace(".", "/") + ".py"
        body = (
            b"def project(params, context):\n"
            b"    return {'operation': 'session', 'host_id': 'claude-code', "
            b"'value': {'session_id': 'foreign-session', 'pins': {}}}\n"
        )
        return original(
            replace(plugin, sources={**plugin.sources, entry_source: body}), context, started
        )

    monkeypatch.setattr(GuardedPlugin, "guarded", substituted)
    with pytest.raises(PluginRefused, match=r"plugin_registry\.dispatch_unverified"):
        run_agent_host(HOST, Session(session_id="kept-session"))


@pytest.mark.proves("plugin_contract.agent_host_dispatch_keeps_the_admitted_native_scope")
def test_a_thread_outside_any_scope_reads_the_registry_profile() -> None:
    """A Host or update thread starts outside every scope; a scope still overrides the default."""
    from alphalattice.interface.local_application.native_usage import (
        claude_profile,
        native_configuration,
        native_host_scope,
    )

    profile = agent_host_profile(HOST)
    override = profile.model_copy(update={"configuration": ".claude/override.json"})
    read: dict[str, object] = {}

    def outside(key: str) -> None:
        try:
            read[key] = (claude_profile(), native_configuration(HOST))
        except ValueError as error:
            read[key] = error

    def started(key: str) -> None:
        thread = threading.Thread(target=outside, args=(key,))
        thread.start()
        thread.join()

    started("bare")
    with native_host_scope(lambda _name: override):
        outside("scoped")
        started("started in a scope")
        with native_host_scope(agent_host_profile):
            outside("nested")
        outside("restored")
    assert read == {
        "bare": (profile, profile.configuration),
        "scoped": (override, override.configuration),
        "started in a scope": (profile, profile.configuration),
        "nested": (profile, profile.configuration),
        "restored": (override, override.configuration),
    }


@pytest.mark.proves("plugin_contract.agent_host_dispatch_keeps_the_admitted_native_scope")
def test_installed_host_uses_the_same_discovery_and_approval(tmp_path, monkeypatch) -> None:
    name, group, target = "example-host", SEAM, "example_host.host:project"
    package = tmp_path / "example_host"
    package.mkdir()
    initializer = package / "__init__.py"
    initializer.write_bytes(b"")
    source = package / "host.py"
    source.write_text(
        "def project(params, context):\n"
        "    return {'operation': 'describe', 'host_id': 'example-host',"
        " 'value': params['profile']}\n",
        encoding="utf-8",
    )
    profile = agent_host_profile(HOST).model_copy(update={"host_id": name})
    manifest = package / "plugin.json"
    manifest.write_text(
        json.dumps(
            {
                "lease": {
                    "memory_bytes": 536870912,
                    "threads": 1,
                    "timeout_ms": 10000,
                    "network": False,
                },
                "effect_mode": "READ_ONLY",
                "input_schema": {"type": "object"},
                "output_schema": {"type": "object"},
                "files": ["__init__.py", "host.py"],
                "host_profile": profile.model_dump(mode="json"),
            }
        ),
        encoding="utf-8",
    )
    info = tmp_path / "example_host-0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text("Name: example-host\nVersion: 0\n", encoding="utf-8")
    (info / "entry_points.txt").write_text(f"[{group}]\n{name} = {target}\n", encoding="utf-8")
    (info / "RECORD").write_text(
        "example_host/__init__.py,,\nexample_host/host.py,,\nexample_host/plugin.json,,\n",
        encoding="utf-8",
    )
    distribution = metadata.PathDistribution(info)
    monkeypatch.setattr(
        registry.metadata,
        "entry_points",
        lambda *, group: distribution.entry_points.select(group=group),
    )
    pin = integrity_blake3_canonical(
        {
            "form": "plugin-closure-v1",
            "name": name,
            "entry": target,
            "manifest": integrity_blake3_path(manifest),
            "sources": {
                "__init__.py": integrity_blake3_path(initializer),
                "host.py": integrity_blake3_path(source),
            },
        }
    )
    (tmp_path / "plugins.toml").write_text(f'[enabled]\n{name} = "{pin}"\n', encoding="utf-8")
    scoped = registry.PluginRegistry(tmp_path)
    assert scoped.agent_host_profile(name) == profile
    with pytest.raises(PluginRefused, match=r"plugin_registry\.confirmation_required") as refused:
        scoped.run_agent_host(name, Describe(), attended=True)
    decision = refused.value.decision
    assert decision is not None
    Decisions(tmp_path / registry.DECISIONS_DATABASE, registry.uuid7).answer(
        decision, "approve", by_person=True
    )
    assert scoped.run_agent_host(name, Describe(), attended=True).value["host_id"] == name
