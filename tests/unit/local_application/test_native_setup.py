"""The doctor names a library only where no locked package brings it."""

import json
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

from alphalattice.interface.local_application import native_setup as setup
from alphalattice.protocols.plugin_contract.agent_host import CARD_FOLDER, HostProfile

TEST_SOURCE = "src/alphalattice/interface/local_application/native_setup.py"


@pytest.mark.proves("local_application.doctor_asks_only_for_what_no_package_brings")
@pytest.mark.parametrize("bundled", [True, False], ids=["a-package-brings-it", "nothing-brings-it"])
def test_a_mac_is_asked_for_openmp_only_where_no_package_brings_it(monkeypatch, tmp_path, bundled):
    """The person is asked once for `brew install libomp`, never when it changes nothing."""
    runtime = tmp_path / "libomp.dylib"
    mac = setup.SYSTEM_LIBRARIES["darwin"]
    openmp = {**mac["libraries"][0], "paths": (), "bundled": lambda: runtime if bundled else None}
    monkeypatch.setattr(setup, "SYSTEM_LIBRARIES", {sys.platform: {**mac, "libraries": (openmp,)}})
    monkeypatch.setattr(setup, "find_library", lambda _: None)
    found = setup._system_library()
    assert found["present"] is bundled
    assert found["found"] == ({"libomp": str(runtime)} if bundled else {})
    assert [library["package"] for library in found["missing"]] == ([] if bundled else ["libomp"])
    if not bundled:
        assert found["install"] == "brew install libomp"


@pytest.mark.proves("local_application.setup_publishes_each_app_card_whole")
@pytest.mark.parametrize(
    ("host", "role_folder", "read_tool"),
    [("cursor", ".cursor/agents", "Read"), ("vs-code", ".github/agents", "read")],
)
def test_setup_restarts_after_an_app_card_write_stops(
    tmp_path, monkeypatch, host, role_folder, read_tool
):
    """A partial generated card never claims the place of the app's complete helper."""
    resources, project = tmp_path / "resources", tmp_path / "project"
    shipped = resources / CARD_FOLDER / "alphalattice_factor.md"
    shipped.parent.mkdir(parents=True)
    shipped.write_text("---\nname: factor\ntools: Read\n---\nAnalyze.\n", "utf-8")
    profile = HostProfile.model_construct(
        host_id=host, roles=role_folder, role_tools={"Read": read_tool}, configuration="settings"
    )
    monkeypatch.setattr(setup, "RESOURCE_ROOT", resources)
    monkeypatch.setattr(setup, "ROOT", project)
    monkeypatch.setattr(setup, "INSTALLED", False)
    monkeypatch.setattr(setup, "tool_command", lambda: ("alphalattice",))
    monkeypatch.setattr(setup, "native_profile", lambda _host: profile)
    monkeypatch.setattr(setup.released_texts, "released", dict)
    relative = f"{role_folder}/{shipped.name}"
    expected = f"---\nname: factor\ntools: {read_tool}\n---\nAnalyze.\n".encode()
    card = project / relative
    opened = Path.open

    @contextmanager
    def stopped(path, mode="r", *args, **kwargs):
        with opened(path, mode, *args, **kwargs) as handle:
            if mode in {"wb", "xb"} and card.name in path.name:
                handle.write(expected[:8])
                raise RuntimeError("setup stopped during its write")
            yield handle

    with monkeypatch.context() as interrupted:
        interrupted.setattr(Path, "open", stopped)
        with pytest.raises(RuntimeError, match="setup stopped during its write"):
            setup._install_declarations(host)
    assert not card.exists()
    setup._install_declarations(host)
    assert card.read_bytes() == expected

    card.write_bytes(expected + b"\nPersonal instructions.\n")
    with pytest.raises(
        setup._ConfigurationDiffers, match=r"native_bridge\.existing_configuration_differs"
    ) as refused:
        setup._install_declarations(host)
    assert refused.value.field == "roles"
    assert card.read_bytes().endswith(b"Personal instructions.\n")


@pytest.mark.proves("local_application.setup_publishes_each_app_card_whole")
@pytest.mark.parametrize("when", ["during-staging", "between-retries"])
def test_a_guidance_write_keeps_an_edit_after_admission(tmp_path, monkeypatch, when):
    """A change made during the write or a sharing retry survives the setup refusal."""
    from alphalattice.kernel import files

    monkeypatch.setattr(setup, "ROOT", tmp_path)
    card = tmp_path / "card.md"
    previous, personal = b"Installed.", b"My own directions."
    card.write_bytes(previous)
    opened, replace = Path.open, files.os.replace

    @contextmanager
    def write_sibling(path, mode="r", *args, **kwargs):
        with opened(path, mode, *args, **kwargs) as handle:
            yield handle
        if path.name.startswith(".card.md.") and mode == "xb":
            card.write_bytes(personal)

    def held_once(source, target):
        if target == card and card.read_bytes() == previous:
            card.write_bytes(personal)
            raise PermissionError("The target was still held")
        return replace(source, target)

    if when == "during-staging":
        monkeypatch.setattr(Path, "open", write_sibling)
    else:
        monkeypatch.setattr(files.os, "replace", held_once)
        monkeypatch.setattr(files, "pause", lambda _delay: None)

    with pytest.raises(setup._ConfigurationDiffers) as refused:
        setup._write_guidance({card: (b"Updated.", previous)})
    assert refused.value.field == "guidance"
    assert card.read_bytes() == personal
    assert sorted(tmp_path.iterdir()) == [card]


def _declared(overlay, **more):
    """An app whose project has a file of its own for our MCP server."""
    return HostProfile.model_validate(
        {
            "host_id": "an-app",
            "title": "An App",
            "session_variable": "AN_APP_SESSION",
            "configuration": ".an-app/settings.json",
            "follow": "Wait.",
            "first_request": {"guidance": "project", "tools": "explicit", "overlay": overlay},
            **more,
        }
    )


@pytest.mark.proves("local_application.setup_publishes_each_app_card_whole")
def test_deepseek_mcp_overlay_keeps_the_persons_profile(tmp_path, monkeypatch):
    """Only setup's dedicated project patch receives the installed MCP command."""
    profile = _declared(".dsh/alphalattice-mcp.patch.yml", patch="cordis")
    monkeypatch.setattr(setup, "ROOT", tmp_path)
    monkeypatch.setattr(setup.project_layout, "own_launch", lambda: ("our-launcher", "serve"))
    personal = tmp_path / ".dsh/cordis.patch.yml"
    personal.parent.mkdir()
    personal.write_bytes(b"# My own profile\n[]\n")

    planned = setup._project_mcp_overlay(profile, [])
    setup._write_guidance(planned)
    setup._write_guidance(setup._project_mcp_overlay(profile, []))
    overlay = tmp_path / ".dsh/alphalattice-mcp.patch.yml"
    entry = json.loads(overlay.read_bytes())[0]["insert"][0]
    assert entry["config"] == {
        "transport": "stdio",
        "serverName": "alphalattice",
        "command": "our-launcher",
        "args": ["serve-mcp"],
        "startupTimeoutMs": 30000,
    }
    assert personal.read_bytes() == b"# My own profile\n[]\n"

    overlay.write_bytes(b"# I replaced the project patch\n[]\n")
    with pytest.raises(setup._ConfigurationDiffers):
        setup._project_mcp_overlay(profile, [])
    assert overlay.read_bytes() == b"# I replaced the project patch\n[]\n"


@pytest.mark.proves("local_application.setup_publishes_each_app_card_whole")
def test_another_apps_overlay_is_left_to_its_own_setup(tmp_path, monkeypatch):
    """An app's explicit overlay declaration does not select DeepSeek Harness setup."""
    profile = _declared(".another/mcp.json")
    monkeypatch.setattr(setup, "ROOT", tmp_path)
    own = tmp_path / ".another/mcp.json"
    own.parent.mkdir()
    original = b'{"own-format": true}\n'
    own.write_bytes(original)

    assert setup._project_mcp_overlay(profile, []) == {}
    assert own.read_bytes() == original
