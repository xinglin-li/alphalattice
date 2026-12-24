"""Codex's trust of a project, read as Codex documents it, names the person's one step."""

import json
import os

import pytest

from alphalattice.interface.local_application import native_bridge
from alphalattice.kernel.config import Config
from alphalattice.protocols.plugin_contract.agent_host import HostProfile, TomlSetup

TEST_SOURCE = "src/alphalattice/interface/local_application/native_bridge.py"


@pytest.mark.proves("local_application.codex_first_use_names_project_trust")
@pytest.mark.parametrize(
    "entry",
    [
        pytest.param(None, id="no-entry"),
        pytest.param("untrusted", id="marked-untrusted"),
        pytest.param("trusted", id="trusted"),
        pytest.param("trusted-folded", id="trusted-other-case"),
        pytest.param("trusted-subfolder", id="a-trusted-subfolder-is-not-the-root"),
        pytest.param("unreadable", id="an-unreadable-config-is-carried-as-unknown-by-its-path"),
        pytest.param("system-untrusted", id="a-system-entry-names-the-system-layer"),
    ],
)
def test_codex_trust_is_read_at_the_project_root_with_the_persons_step(
    tmp_path, monkeypatch, entry
):
    """Only the root Codex finds by `.git` counts; untrusted names the step or the setting and
    the layer that holds it; an unreadable configuration is unknown, named, and never a gate."""

    # This unit owns the trust cases. The installed descriptor is exercised by the native
    # contract and the CLI integration holders.
    trust_rules = TomlSetup.model_construct(
        windows_system_config="OpenAI/Codex/config.toml",
        windows_system_home="C:/ProgramData",
        windows_system_variable="PROGRAMDATA",
        root_markers_key="project_root_markers",
        default_root_marker=".git",
        projects_key="projects",
        trust_key="trust_level",
        trust_levels=("trusted", "untrusted"),
        trust_command=("codex", "exec", "--trust", "-C", "{project}", "Reply OK."),
    )
    profile = HostProfile.model_construct(
        configuration=".codex/config.toml", home_variable="CODEX_HOME", toml=trust_rules
    )
    monkeypatch.setattr(native_bridge, "native_profile", lambda _host: profile)
    project, home = tmp_path / "project", tmp_path / "codex-home"
    system = tmp_path / "system" / "OpenAI" / "Codex" / "config.toml"
    (project / ".git").mkdir(parents=True)
    (project / "research").mkdir()
    home.mkdir()
    system.parent.mkdir(parents=True)
    folds = os.name == "nt"  # Windows paths are case-insensitive; Codex folds them there only
    if not folds:
        monkeypatch.setattr(native_bridge, "codex_system_config", lambda _env: system)
    root = str(project.resolve())
    keyed = {
        "trusted-folded": root.swapcase(),
        "trusted-subfolder": str((project / "research").resolve()),
    }.get(entry or "", root)
    layer = system if entry == "system-untrusted" else home / "config.toml"
    if entry:
        level = "untrusted" if entry in {"untrusted", "system-untrusted"} else "trusted"
        text = f'[projects.{json.dumps(keyed)}]\ntrust_level = "{level}"\n'
        layer.write_text("[[not toml" if entry == "unreadable" else text, encoding="utf-8")
    program_data = "PROGRAMDATA" if entry == "system-untrusted" else "ProgramData"
    environ = Config({"CODEX_HOME": str(home), program_data: str(tmp_path / "system")}).public
    if folds:
        assert native_bridge.codex_system_config(environ) == system

    trust = native_bridge.codex_project_trust(project / "research", environ)

    if entry == "unreadable":
        named = trust["config"] in str(trust.get("words"))
        assert (trust["present"], trust["config"], named) == (None, str(layer), True)
        return
    if entry == "trusted" or (entry == "trusted-folded" and folds):
        assert trust == {"present": True, "project_root": root}
        return
    assert (trust["present"], trust["who_decides"], trust["project_root"]) == (
        False,
        "PERSON",
        root,
    )
    if entry in {"untrusted", "system-untrusted"}:
        assert (trust["commands"], trust["config"]) == ([], str(layer))
        assert trust["config"] in trust["words"]
    else:
        (step,) = trust["commands"]
        assert "codex exec --trust" in step and root in step and step in trust["words"]


@pytest.mark.proves("local_application.first_use_setup_refusal_names_the_installation")
@pytest.mark.parametrize(
    ("kind", "caller", "opening"),
    [
        pytest.param("checkout", None, "This checkout's first use", id="a checkout"),
        pytest.param("uvx", None, "This uvx run's first use", id="a uvx run"),
        pytest.param("wheel", None, "This installed release's", id="an installed release"),
        pytest.param("wheel", "uvx", "This uvx run's", id="a uvx caller of an installed Host"),
        pytest.param("wheel", "other", "This installed release's", id="an unknown caller kind"),
    ],
)
def test_the_first_use_setup_refusal_names_the_installation_kind(
    monkeypatch, kind, caller, opening
):
    """The setup refusal says which installation lacks setup, the forwarded caller's where a
    command carries it: a wheel is never a checkout, and a uvx caller is never a wheel."""
    from alphalattice.capabilities.domain_contracts.project_layout import INSTALLATION_SETTING

    monkeypatch.setattr(native_bridge, "installation", lambda: kind)
    settings = {} if caller is None else {INSTALLATION_SETTING: caller}
    monkeypatch.setattr(native_bridge.cli_invocation, "environment", lambda: settings)
    words = native_bridge.setup_missing_words()
    assert words.startswith(opening) and "lacks setup" in words


@pytest.mark.proves("local_application.a_usage_reading_is_named_by_its_bundles_key")
@pytest.mark.parametrize(
    ("spoke", "named"),
    [
        (["alphalattice_risk"], "alphalattice_risk"),
        (["alphalattice_risk", "alphalattice_cro"], None),
        ([], None),
    ],
    ids=("one-seat", "two-seats", "no-seat"),
)
@pytest.mark.parametrize(
    "seen", [{"spawned": "PLAIN_AGENT"}, {"observed_role": "alphalattice_factor"}], ids=str
)
def test_a_usage_reading_takes_the_role_its_bundles_key_proved(spoke, named, seen):
    """An agent started plain is recorded as the role it answered for, and one whose type names
    another role still as the role its key proved; a reading of no one seat names none."""
    usage = {"agent_session": "lead", "agent_id": "child", "model": "small", **seen}
    accepted = [
        {
            "agent_session": "lead",
            "agent_id": "child",
            "role": role,
            "authorship_basis": "HOST_ACCEPTED",
        }
        for role in spoke
    ]
    lead = {"agent_session": "lead", "agent_id": "lead", "model": "large"}
    said = {**lead, "role": "PM", "authorship_basis": "HOST_ACCEPTED", "model": None}
    rows = native_bridge.joined_members([usage, *accepted, lead, said])
    assert rows[0] == ({**usage, "role": named} if named else usage)
    assert rows[-2] == lead
