"""A project an earlier release set up: which of its texts are ours, and what setup makes of it."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path
from typing import Any

import pytest

from alphalattice.capabilities.domain_contracts.project_layout import own_launcher
from alphalattice.control.product_host.plugins.registry import agent_host_profile
from alphalattice.foundation.data_layer.chain import digest
from alphalattice.interface.local_application import native_setup, released_texts
from alphalattice.interface.local_application.native_usage import native_host_scope
from alphalattice.interface.local_application.project_instructions import shipped_digests, whose

pytestmark = pytest.mark.usefixtures("installed")
TEST_SOURCE = "src/alphalattice/interface/local_application/released_texts.py"
GUIDE = "AGENTS.md"
OVERLAY = ".dsh/alphalattice-mcp.patch.yml"
THROUGH_UVX = ("uvx", "--from", "alphalattice==0.3.0")
PRINTED = (
    *("uvx", "--offline", "--isolated", "--managed-python", "--python", "3.14"),
    *("--from", "alphalattice==0.3.0", "--with-requirements"),
    "file:///D:/mine/alphalattice-runtime-requirements.txt",
    *("--overrides", "file:///D:/mine/alphalattice-runtime-overrides.txt"),
)
"""The README's line for a first install, its two files in a folder of the person's."""


@pytest.fixture
def installed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Setup as an installed release runs it, in a project of its own."""
    monkeypatch.setattr(native_setup, "INSTALLED", True)
    monkeypatch.setattr(native_setup, "ROOT", tmp_path)
    monkeypatch.setattr(native_setup, "bundle_tool_command", lambda: ("alphalattice",))


def _set_up(host: str, monkeypatch: pytest.MonkeyPatch, capsys: Any) -> tuple[int, dict[str, Any]]:
    monkeypatch.setattr(native_setup.sys, "argv", ["native", "configure", "--host", host])
    with native_host_scope(agent_host_profile):
        code = native_setup.main()
    return code, json.loads(capsys.readouterr().out)


def _files(project: Path) -> dict[str, bytes]:
    held = (path for path in project.rglob("*") if path.is_file())
    return {path.relative_to(project).as_posix(): path.read_bytes() for path in held}


@pytest.mark.proves("local_application.setup_renews_an_untouched_older_text")
@pytest.mark.parametrize("host", ["claude-code", "codex", "opencode"])
def test_setup_renews_what_an_earlier_release_wrote_and_keeps_what_was_changed(
    host: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    """Each text and server entry that stands as an earlier release wrote it becomes this one's,
    line ends turned or not. The one the person changed stays byte for byte and is named, with the
    current text beside it, and setup does not say that all is well."""
    assert _set_up(host, monkeypatch, capsys)[0] == 0
    fresh = _files(tmp_path)
    settings = native_setup.native_profile(host).configuration
    older = {
        name: body + b"\nAn older word.\n"
        for name, body in fresh.items()
        if name.endswith((".md", ".toml")) and name != settings
    }
    known = {
        name: {digest(released_texts.plain(name, body)): "0.3.1"} for name, body in older.items()
    }
    retired = f"{native_setup.native_profile(host).roles}/alphalattice_gone.md"
    older[retired] = b"A card of an earlier release.\n"
    known[retired] = {digest(older[retired]): "0.3.0"}
    table = "mcp_servers.alphalattice"
    if host == "codex":
        text = fresh[settings].decode()
        entry = released_texts.entry_of(text, table)
        before = (
            f'[{table}]\ncommand = "uv"\nargs = ["alphalattice==0.3.1"]\nenabled_tools = ["one"]'
        )
        known[f"{settings}#{table}"] = {digest(before.encode()): "0.3.1"}
        mine = '# mine\nmodel = "m"\n'
        older[settings] = (
            mine + text.replace(str(entry), before) + "\n# next\n[x]\ny = 1\n"
        ).encode()
    elif host == "opencode":
        ours, was = ({"model": "m"} | json.loads(fresh[settings]) for _ in range(2))
        was["mcp"]["servers"]["alphalattice"]["command"] = [*THROUGH_UVX, "alphalattice-mcp"]
        older[settings] = (json.dumps(was, indent=4) + "\n\n").encode()
    monkeypatch.setattr(released_texts, "released", lambda: known)
    changed = older[GUIDE] + b"Our desk asks twice.\n"
    for name, body in older.items():
        turned = body.replace(b"\n", b"\r\n") if name.endswith("SKILL.md") else body
        (tmp_path / name).write_bytes(changed if name == GUIDE else turned)
    with native_host_scope(agent_host_profile):
        assert native_setup.older_texts(tmp_path, host) == native_setup.Older("0.3.1")
        # The members' page tells the older card, by its words, from the person's.
        skill = next(name for name in older if name.endswith("alphalattice-maintenance/SKILL.md"))
        file = [{"path": skill, "blake3": digest((tmp_path / skill).read_bytes())}]
        bodies = {file[0]["blake3"]: (tmp_path / skill).read_bytes()}
        assert whose(file, shipped_digests(), bodies) == "ours"
        assert whose(file, shipped_digests()) == "changed"

    code, answer = _set_up(host, monkeypatch, capsys)

    held = _files(tmp_path)
    assert (code, answer["status"], answer["renewed_from"]) == (
        0,
        "LOCAL_DECLARATIONS_DIFFER",
        "0.3.1",
    )
    assert answer["kept"] == [{"file": GUIDE, "new": f".alphalattice/shipped/{GUIDE}"}]
    assert GUIDE in answer["detail"] and answer["removed"] == [retired]
    assert held.pop(GUIDE) == changed
    assert held.pop(f".alphalattice/shipped/{GUIDE}") == fresh[GUIDE]
    if host == "codex":
        renewed = held.pop(settings).decode()
        assert renewed == mine + text + "\n# next\n[x]\ny = 1\n", "every other byte as it stood"
        assert tomllib.loads(renewed)["mcp_servers"]["alphalattice"].get("enabled_tools") is None
    elif host == "opencode":
        renewed = held.pop(settings).decode()
        assert json.loads(renewed) == ours
        assert renewed.startswith('{\n    "model": "m",\n    "mcp": {\n')
        assert renewed.endswith("}\n\n"), "every other byte as it stood"
    fresh.pop(settings), fresh.pop(GUIDE), held.pop(settings, None)
    assert held == fresh
    # What is current is not renewed again, and the person's text still stands and is still named.
    again = _files(tmp_path)
    code, answer = _set_up(host, monkeypatch, capsys)
    assert code == 0 and "renewed_from" not in answer and len(answer["kept"]) == 1
    assert _files(tmp_path) == again


def _start(project: Path, host: str, words: tuple[str, ...]) -> str:
    """Let the app's entry for our server start with these words; the file it stands in."""
    if host == "codex":
        settings = project / ".codex/config.toml"
        text = settings.read_text("utf-8")
        entry = str(released_texts.entry_of(text, "mcp_servers.alphalattice"))
        lines = [line for line in entry.splitlines() if not line.startswith(("command", "args"))]
        started = [f"command = {json.dumps(words[0])}", f"args = {json.dumps(words[1:])}"]
        written = "\n".join([lines[0], *started, *lines[1:]])
        settings.write_text(text.replace(entry, written), "utf-8", newline="\n")
        return ".codex/config.toml"
    settings = project / (OVERLAY if host == "deepseek-harness" else ".opencode/opencode.json")
    held = json.loads(settings.read_text("utf-8"))
    if host == "deepseek-harness":
        held[0]["insert"][0]["config"] |= {"command": words[0], "args": list(words[1:])}
    else:
        held["mcp"]["servers"]["alphalattice"]["command"] = list(words)
    settings.write_text(
        json.dumps(held, indent=2, ensure_ascii=False) + "\n", "utf-8", newline="\n"
    )
    return settings.relative_to(project).as_posix()


@pytest.mark.proves("local_application.setup_renews_an_untouched_older_text")
@pytest.mark.parametrize("host", ["opencode", "deepseek-harness"])
def test_each_start_that_setup_wrote_is_renewed(
    host: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    """Through uvx by our package alone, or by the README's line wherever its two files stand; or
    in the environment of an earlier uvx run, in this computer's own cache of uv."""
    monkeypatch.setenv("UV_CACHE_DIR", str(tmp_path.parent / "uv-cache"))
    assert _set_up(host, monkeypatch, capsys)[0] == 0
    fresh = _files(tmp_path)
    beside = own_launcher()
    scripts = "Scripts" if beside.suffix else "bin"
    kept = tmp_path.parent / "uv-cache/archive-v0/x1" / scripts / f"alphalattice-mcp{beside.suffix}"
    for launch in (
        (*THROUGH_UVX, "alphalattice-mcp"),
        (*PRINTED, "alphalattice-mcp"),
        (str(kept),),
    ):
        file = _start(tmp_path, host, launch)
        assert (tmp_path / file).read_bytes() != fresh[file]
        code, answer = _set_up(host, monkeypatch, capsys)
        assert (code, answer.get("kept")) == (0, None), answer
        assert _files(tmp_path) == fresh, launch


@pytest.mark.proves("local_application.setup_renews_an_untouched_older_text")
@pytest.mark.parametrize("host", ["codex", "opencode", "deepseek-harness"])
def test_a_server_entry_that_was_changed_stays_and_goes_on_being_told(
    host: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    """The texts are renewed and the old program would serve under them, so setup names the entry
    with what it starts, and so does each later session, in words that say what to write there."""
    assert _set_up(host, monkeypatch, capsys)[0] == 0
    for launch in ((*THROUGH_UVX, "--with", "numpy"), (*PRINTED, "--with", "numpy")):
        file = _start(tmp_path, host, (*launch, "alphalattice-mcp"))
        before = (tmp_path / file).read_bytes()
        for _ in range(2):
            code, answer = _set_up(host, monkeypatch, capsys)
            assert (code, answer["status"]) == (0, "LOCAL_DECLARATIONS_DIFFER")
            (kept,) = answer["kept"]
            assert (kept["file"], kept["starts"]) == (file, "0.3.0")
            assert (tmp_path / file).read_bytes() == before
        with native_host_scope(agent_host_profile):
            told = native_setup.older_texts_said(tmp_path, host)
        assert told is not None and (told["starts"], told["file"]) == ("0.3.0", file)
        assert "next_commands" not in told, "setup would leave the line again"
        for said in (told["detail"], answer["detail"]):
            assert file in said and "in place of `alphalattice==0.3.0`" in said
            assert f"`alphalattice=={native_setup.program_version()}`" in said


@pytest.mark.proves("local_application.setup_renews_an_untouched_older_text")
@pytest.mark.parametrize("host", ["opencode", "deepseek-harness"])
def test_another_installation_of_the_persons_stays(
    host: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    """Its program has our name and another place, and names no release, so only setup tells."""
    assert _set_up(host, monkeypatch, capsys)[0] == 0
    beside = own_launcher()
    scripts = "Scripts" if beside.suffix else "bin"
    for place in ("mine", "another-cache/archive-v0/x1"):
        program = tmp_path / place / scripts / f"alphalattice-mcp{beside.suffix}"
        file = _start(tmp_path, host, (str(program),))
        before = (tmp_path / file).read_bytes()
        code, answer = _set_up(host, monkeypatch, capsys)
        assert (code, answer["status"]) == (0, "LOCAL_DECLARATIONS_DIFFER")
        assert [one["file"] for one in answer["kept"]] == [file] and file in answer["detail"]
        assert (tmp_path / file).read_bytes() == before, place
    with native_host_scope(agent_host_profile):
        assert native_setup.older_texts(tmp_path, host) is None
