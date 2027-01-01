"""uv's tool folder, read from the caller's settings as uv reads it, without starting uv."""

from __future__ import annotations

import base64
import json
import os
from hashlib import sha256
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from alphalattice.capabilities.domain_contracts import project_layout as layout
from alphalattice.capabilities.domain_contracts.project_layout import (
    INSTALLATION_SETTING,
    LAUNCH_SETTING,
    command_prefix,
    installation_kind,
    launch_prefix,
    tool_bin,
)
from alphalattice.kernel.config import DATA_ROOT_ENV

TEST_SOURCE = "src/alphalattice/capabilities/domain_contracts/project_layout.py"


_RUNNING = (str(layout.own_launcher()),)


@pytest.mark.proves("domain_contracts.uv_tool_folder_read_as_uv_reads_it")
def test_the_tool_folder_follows_uvs_order_and_a_relative_override_is_the_callers(tmp_path):
    """A nonempty UV_TOOL_BIN_DIR counts relative to the caller's directory; XDG only absolute."""
    home = {"HOME": str(tmp_path / "home"), "USERPROFILE": str(tmp_path / "home")}
    assert tool_bin({"UV_TOOL_BIN_DIR": "tools", **home}, tmp_path) == tmp_path / "tools"
    assert (
        tool_bin({"UV_TOOL_BIN_DIR": str(tmp_path / "set")}, Path("elsewhere")) == tmp_path / "set"
    )
    assert (
        tool_bin({"XDG_BIN_HOME": "relative", **home}, tmp_path)
        == tmp_path / "home" / ".local" / "bin"
    )
    assert tool_bin({"XDG_BIN_HOME": str(tmp_path / "xdg"), **home}, tmp_path) == tmp_path / "xdg"
    assert (
        tool_bin({"XDG_DATA_HOME": str(tmp_path / "share"), **home}, tmp_path) == tmp_path / "bin"
    )


@pytest.mark.proves("domain_contracts.uv_tool_folder_read_as_uv_reads_it")
def test_the_cache_is_the_one_uv_would_name(tmp_path):
    """UV_CACHE_DIR first, relative to the caller's directory; else uv's place for the system."""
    home, local = tmp_path / "home", tmp_path / "local"
    values = {"HOME": str(home), "LOCALAPPDATA": str(local)}
    assert layout.uv_cache({"UV_CACHE_DIR": "cache", **values}, tmp_path) == tmp_path / "cache"
    own = local / "uv/cache" if os.name == "nt" else home / ".cache/uv"
    assert layout.uv_cache({"UV_CACHE_DIR": "", **values}, tmp_path) == own
    assert layout.uv_cache({"XDG_CACHE_HOME": "relative", **values}, tmp_path) == own
    shared = layout.uv_cache({"XDG_CACHE_HOME": str(tmp_path / "xdg"), **values}, tmp_path)
    assert shared == (own if os.name == "nt" else tmp_path / "xdg/uv")


@pytest.mark.proves("domain_contracts.installation_kind_read_from_its_record")
@pytest.mark.parametrize(
    ("direct_url", "prefix", "kind"),
    [
        pytest.param(
            {"url": "file:///src", "dir_info": {"editable": True}},
            "env",
            "checkout",
            id="an editable checkout",
        ),
        pytest.param(None, "env", "checkout", id="a source tree with no distribution record"),
        pytest.param(
            {"url": "file:///src", "dir_info": {}}, "env", "checkout", id="a folder install"
        ),
        pytest.param(
            {"url": "file:///w.whl", "archive_info": {}},
            "cache/archive-v0/Ab12",
            "uvx",
            id="a uvx run in uv's cache archive",
        ),
        pytest.param(
            {"url": "file:///w.whl", "archive_info": {}},
            "tools/alphalattice",
            "wheel",
            id="an installed release",
        ),
    ],
)
def test_the_installation_kind_is_read_from_the_installations_own_record(direct_url, prefix, kind):
    """A wheel, a uvx run and an editable checkout are each told apart by their own record; a
    source tree is a checkout whatever record sits beside it (a build's egg-info)."""
    assert installation_kind(direct_url, Path(prefix)) == kind
    assert installation_kind(direct_url, Path(prefix), source_tree=True) == "checkout"


UVX = ["uvx", "--isolated", "--python", "3.14", "--from", "./w.whl", "alphalattice"]
OWN = ["--workspace", "./ws", "workspace", "show"]
DOCTOR = "alphalattice.interface.local_application.native_setup"
PRIVATE = ["uvx", "--from", "https://me:t0ken@pkgs.example/w.whl", "alphalattice"]


@pytest.mark.proves("domain_contracts.offered_commands_start_with_the_persons_launch")
@pytest.mark.parametrize(
    ("ancestors", "module", "launch"),
    [
        pytest.param([["python", "x"], UVX + OWN], None, tuple(UVX), id="the person's uvx line"),
        pytest.param(
            [["uv", "tool", "uvx", *UVX[1:], *OWN], UVX + OWN],
            None,
            tuple(UVX),
            id="the outermost of uvx and the uv it starts",
        ),
        pytest.param(
            [[*UVX[:-1], "python", "-m", DOCTOR, *OWN]],
            DOCTOR,
            tuple(UVX),
            id="the documented doctor's python -m names the product's command",
        ),
        pytest.param(
            [[*UVX[:-1], "python", "-c", "x", *OWN]], None, None, id="another program: the tool"
        ),
        pytest.param(
            [["uvx", "alphalattice@0.2.10", *OWN]],
            None,
            ("uvx", "alphalattice@0.2.10"),
            id="a versioned command",
        ),
        pytest.param(
            [
                [
                    "uvx",
                    "--from=alphalattice==0.2.12",
                    "--with-requirements",
                    "requirements.txt",
                    "--overrides=./overrides.txt",
                    "--constraints",
                    "../constraints.txt",
                    "--with-requirements=https://example.com/requirements.txt",
                    "alphalattice",
                    *OWN,
                ]
            ],
            None,
            (
                "uvx",
                "--from=alphalattice==0.2.12",
                "--with-requirements",
                "{cwd}/requirements.txt",
                "--overrides={cwd}/overrides.txt",
                "--constraints",
                "{parent}/constraints.txt",
                "--with-requirements=https://example.com/requirements.txt",
                "alphalattice",
            ),
            id="path operands and public sources",
        ),
        pytest.param([PRIVATE + OWN], None, None, id="a credential in the line: the tool"),
        pytest.param(
            [
                [
                    "uvx",
                    "--from",
                    "https://pkgs.example/w.whl?X-Amz-Signature=s",
                    "alphalattice",
                    *OWN,
                ]
            ],
            None,
            None,
            id="a signed URL's query: the tool",
        ),
        pytest.param(
            [["uvx", "--from", "https://pkgs.example/w.whl#sha256=0f", "alphalattice", *OWN]],
            None,
            None,
            id="a URL's fragment: the tool",
        ),
        pytest.param(
            [["uvx", "--from", "--index-url=https://pkgs.example/s?t=1", "alphalattice", *OWN]],
            None,
            None,
            id="a joined option's URL: the tool",
        ),
        pytest.param(
            [["uvx", "--from", "--token=abc", "alphalattice", *OWN]],
            None,
            None,
            id="a token's name: the tool",
        ),
        pytest.param(
            [["uvx", "--from", "API_KEY=abc", "alphalattice", *OWN]],
            None,
            None,
            id="a key's name: the tool",
        ),
        pytest.param(
            [["uvx", "alphalattice", "other"]], None, None, id="another command's arguments"
        ),
        pytest.param([["powershell", *OWN]], None, None, id="no uv in the parents"),
        pytest.param([[], OWN], None, None, id="unreadable parents"),
    ],
)
def test_a_uvx_launch_is_its_command_line_cut_before_this_processs_arguments(
    tmp_path, monkeypatch, ancestors, module, launch
):
    """The launch holds the original tool, resolved local inputs and untouched public sources."""
    cwd = tmp_path / "release folder"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    expected = (
        None
        if launch is None
        else tuple(
            (cwd / "w.whl").as_uri()
            if word == "./w.whl"
            else word.replace("{cwd}/requirements.txt", (cwd / "requirements.txt").as_uri())
            .replace("{cwd}/overrides.txt", (cwd / "overrides.txt").as_uri())
            .replace("{parent}/constraints.txt", (cwd.parent / "constraints.txt").as_uri())
            for word in launch
        )
    )
    assert launch_prefix(OWN, ancestors, search="", module=module) == expected


@pytest.mark.proves("domain_contracts.offered_commands_start_with_the_persons_launch")
@pytest.mark.parametrize(
    ("launch", "root", "prefix"),
    [
        pytest.param(json.dumps(UVX), "data", tuple(UVX), id="uvx with a data root"),
        pytest.param(json.dumps(UVX), "", tuple(UVX), id="uvx on the default data root"),
        pytest.param(None, "data", _RUNNING, id="no launch with a data root"),
        pytest.param("[]", "", _RUNNING, id="an unreadable launch names the running program"),
        pytest.param(
            json.dumps(PRIVATE), "", _RUNNING, id="a forwarded credential names the running program"
        ),
        pytest.param(
            json.dumps(["uvx", "--from", "https://p.example/w.whl?sig=s", "alphalattice"]),
            "data",
            _RUNNING,
            id="a forwarded signed URL names the running program",
        ),
    ],
)
def test_an_offered_command_is_the_callers_launch_and_data_root(tmp_path, launch, root, prefix):
    """The workspace supplies its data root when following the caller's launch."""
    from alphalattice.kernel.config import Change, override

    settings = {"PATH": "", **({LAUNCH_SETTING: launch} if launch else {})}
    with override(Change("test", {DATA_ROOT_ENV: str(tmp_path / root) if root else None})):
        offered = command_prefix(environment=settings, cwd=tmp_path)
    assert offered == prefix


@pytest.mark.parametrize("found", ["the-program", "a-copy-of-it", "another's"])
@pytest.mark.proves("domain_contracts.a_command_is_named_after_the_running_program")
def test_the_name_alone_is_offered_only_where_it_starts_the_running_program(
    found: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """uv copies a tool's command on Windows, so a copy is the program."""
    own, tools, name = tmp_path / "own", tmp_path / "tools", layout.own_launcher().name
    for folder, text in ((own, b"ours"), (tools, b"dead" if found == "another's" else b"ours")):
        folder.mkdir()
        (program := folder / name).write_bytes(text)
        program.chmod(0o755)
    monkeypatch.setattr(layout.sys, "executable", str(own / "python"))
    offered = command_prefix(environment={"PATH": str(own if found == "the-program" else tools)})
    whole = (str(own / name),)
    assert offered == (whole if found == "another's" else ("alphalattice",))


@pytest.mark.proves("domain_contracts.offered_commands_start_with_the_persons_launch")
def test_a_uvx_caller_whose_line_is_not_repeated_is_offered_its_environments_command(tmp_path):
    """A uvx caller whose line may carry a credential is offered its environment's absolute
    command, never the line or a bare name another shell resolves."""
    from alphalattice.kernel.config import Change, override

    folder = tmp_path / "bin"
    folder.mkdir()
    program = folder / ("alphalattice.exe" if os.name == "nt" else "alphalattice")
    program.write_bytes(b"")
    program.chmod(0o755)
    settings = {"PATH": str(folder), LAUNCH_SETTING: json.dumps(PRIVATE)}
    settings[INSTALLATION_SETTING] = "uvx"
    with override(Change("test", {DATA_ROOT_ENV: str(tmp_path / "data")})):
        offered = command_prefix(environment=settings, cwd=tmp_path)
    assert Path(offered[0]).samefile(program) and Path(offered[0]).is_absolute()
    assert len(offered) == 1


@pytest.mark.proves("domain_contracts.offered_commands_start_with_the_persons_launch")
@pytest.mark.parametrize("state", ("paired launcher", "missing launcher", "replaced launcher"))
def test_bundle_routes_use_the_serving_installations_launcher(tmp_path, monkeypatch, state):
    """A wheel Host emits its own executable beside a stale discovered tool."""
    from alphalattice.kernel.config import Change, override

    # No .exe on any OS: a held new one can be missing from the installation's file list.
    script = "alphalattice"
    system = ModuleType("os")
    vars(system).update(vars(os), name="posix")
    monkeypatch.setattr(layout, "os", system)
    tools = tmp_path / "old-tool"
    scripts = tmp_path / "release" / "Scripts"
    tools.mkdir()
    scripts.mkdir(parents=True)
    stale = tools / script
    release = scripts / script
    python = scripts / "python"
    for file in (stale, python):
        file.touch()
        file.chmod(0o755)
    info = scripts.parent / "alphalattice-1.dist-info"
    info.mkdir()
    registered = b"#!/path/to/release/python\n"
    digest = base64.urlsafe_b64encode(sha256(registered).digest()).decode("ascii").rstrip("=")
    (info / "RECORD").write_text(
        f"Scripts/{script},sha256={digest},{len(registered)}\n", encoding="utf-8"
    )
    if state != "missing launcher":
        release.write_bytes(b"!" + registered[1:] if state == "replaced launcher" else registered)
        release.chmod(0o755)

    def discovered(name, *, path=None):
        if name == "uv":
            return str(tools / "uv")
        return str(stale) if path == str(tools) else None

    monkeypatch.setattr(layout.sys, "executable", str(python))
    monkeypatch.setattr(
        layout.importlib.metadata,
        "distributions",
        lambda **_: iter((layout.importlib.metadata.PathDistribution(info),)),
    )
    monkeypatch.setattr(layout, "installation", lambda: "wheel")
    monkeypatch.setattr(layout, "launch_from_parents", lambda: None)
    monkeypatch.setattr(layout.shutil, "which", discovered)
    action = ("bundle", "submit")
    with override(Change("test", {"UV_TOOL_BIN_DIR": str(tools)})):
        # Another installation's command is never handed out for the program that runs.
        named = stale if state == "missing launcher" else release
        assert command_prefix() == (str(named),)
        if state != "paired launcher":
            with pytest.raises(ValueError, match=r"^local_client\.bundle_launcher_unavailable$"):
                command_prefix(action=action)
            return
        assert command_prefix(action=action) == (str(release), *action)
        token = layout.RELEASE_ROUTE_COMMANDS.set(layout.ResponseCommands(agent=True))
        try:
            assert command_prefix(environment={"PATH": str(tools)}) == (str(release),)
        finally:
            layout.RELEASE_ROUTE_COMMANDS.reset(token)
        # A uvx run started by its full path names its own launcher, never an older one on PATH,
        # and hands it on: a command it forwards starts the same one. A caller that hands on none
        # keeps its own PATH's, and so does a run whose record proves no launcher.
        monkeypatch.setattr(layout, "installation", lambda: "uvx")
        monkeypatch.setattr(layout, "own_launch", layout.own_launch.__wrapped__)
        monkeypatch.setattr(layout.shutil, "which", lambda *_, **__: str(stale))
        assert command_prefix() == (str(release),)
        sent = {"PATH": str(tools), layout.INSTALLATION_SETTING: "uvx"}
        launch = {LAUNCH_SETTING: json.dumps(layout.own_launch())}
        assert command_prefix(environment=sent | launch) == (str(release),)
        assert command_prefix(environment=sent) == (str(stale),)
        release.write_bytes(b"?" + registered[1:])
        assert command_prefix() == (str(stale),)
        with pytest.raises(ValueError, match=r"^local_client\.bundle_launcher_unavailable$"):
            command_prefix(action=action)


@pytest.mark.proves("domain_contracts.offered_commands_start_with_the_persons_launch")
@pytest.mark.parametrize(
    ("line", "rest", "root"),
    [
        pytest.param(
            ["--data-root", "<d>", "workspace", "show"], ["workspace", "show"], "d", id="spaced"
        ),
        pytest.param(["--data-root=<d>", "host", "stop"], ["host", "stop"], "d", id="joined"),
        pytest.param(
            ["--data-root", "<a>", "workspace", "show", "--data-root", "<b>"],
            ["workspace", "show"],
            "b",
            id="a later one wins and none is left to a parser",
        ),
        pytest.param(
            ["--", "--data-root", "d"],
            ["--", "--data-root", "d"],
            None,
            id="after the end of options",
        ),
        pytest.param(
            ["--data-root"],
            None,
            None,
            id="no value: refused",
        ),
        pytest.param(
            ["--data-root", "--workspace", "w"],
            None,
            None,
            id="an option for its value: refused",
        ),
        pytest.param(
            ["--data-root", "d", "workspace", "show"],
            None,
            None,
            id="a relative folder: refused",
        ),
        pytest.param(
            ["--data-root", "<a>", "workspace", "show", "--data-root="],
            None,
            None,
            id="a later joined empty one after a valid one: refused",
        ),
        pytest.param(
            ["--data-root= ", "host", "stop"],
            None,
            None,
            id="a blank one: refused",
        ),
        pytest.param(
            ["--data-root", "<a >", "workspace", "show"],
            None,
            None,
            id="an absolute folder with a trailing space: refused, never trimmed",
        ),
    ],
)
def test_the_data_root_option_sets_the_processs_data_root_before_it_is_read(
    tmp_path, monkeypatch, line, rest, root
):
    """`--data-root` is applied as ALPHALATTICE_DATA_ROOT and leaves the line; one that names
    no absolute folder is refused by name before any command runs, never read as another root."""
    declared = []
    monkeypatch.setattr(layout, "declare", lambda change, **_: declared.append(dict(change.values)))
    monkeypatch.chdir(tmp_path)
    line = [part.replace("<", str(tmp_path) + "/").rstrip(">") for part in line]
    if rest is None:
        with pytest.raises(layout.DataRootInvalid, match="--data-root needs an absolute folder"):
            layout.apply_data_root_option(line)
        assert declared == []
        return
    assert layout.apply_data_root_option(line) == rest
    assert declared == ([{DATA_ROOT_ENV: str(tmp_path) + "/" + root}] if root else [])


@pytest.mark.proves("domain_contracts.workspace_data_root_respects_the_manifest")
@pytest.mark.parametrize(
    ("recorded", "given", "expected", "rehome"),
    [
        pytest.param("kept", None, "kept", False, id="remembered"),
        pytest.param(None, None, "default", False, id="legacy"),
        pytest.param("kept", "kept", "kept", False, id="matching"),
        pytest.param("kept", "new", "research_workspace.data_root_conflict", False, id="different"),
        pytest.param("gone", None, "research_workspace.data_root_missing", False, id="missing"),
        pytest.param("gone", "new", "new", True, id="rehome"),
        pytest.param("gone", "gone", "gone", False, id="recreate"),
        pytest.param("kept", "relative", "invalid", False, id="relative"),
    ],
)
def test_the_workspace_data_root_is_resolved_before_use(
    tmp_path, monkeypatch, recorded, given, expected, rehome
):
    """A recorded root takes precedence over the machine default and governs relocation."""
    from alphalattice.kernel.config import Change, override

    (tmp_path / "kept").mkdir()
    monkeypatch.setattr(layout, "data_root", lambda: tmp_path / "default")
    override_value = str(tmp_path / given) if given not in (None, "relative") else given
    stored = str(tmp_path / recorded) if recorded is not None else None
    with override(Change("test", {DATA_ROOT_ENV: override_value})):
        if expected == "invalid":
            with pytest.raises(layout.DataRootInvalid, match="needs an absolute folder"):
                layout.resolve_workspace_data_root(stored)
        elif expected.startswith("research_workspace."):
            with pytest.raises(layout.WorkspaceDataRootRefusal) as refused:
                layout.resolve_workspace_data_root(stored)
            assert refused.value.failure_code == expected
            assert refused.value.recorded == stored
        else:
            assert layout.resolve_workspace_data_root(stored) == (tmp_path / expected, rehome)


@pytest.mark.proves("domain_contracts.workspace_data_root_respects_the_manifest")
@pytest.mark.parametrize(
    ("platform", "local", "profile", "given", "recorded", "expected", "offered"),
    [
        ("nt", None, "home", None, None, "home/AppData/Local/AlphaLattice", None),
        ("nt", "local", "home", None, None, "local/AlphaLattice", None),
        ("nt", "redirected", "home", None, None, None, "home/AppData/Local/AlphaLattice"),
        ("nt", "redirected", None, None, None, None, None),
        ("nt", "redirected", "home", "chosen", None, "chosen", None),
        ("nt", "redirected", "home", None, "kept", "kept", None),
        ("posix", "redirected", None, None, None, "xdg/alphalattice", None),
    ],
    ids=["unset", "normal", "redirected", "unknown-profile", "explicit", "recorded", "xdg"],
)
def test_an_unbound_workspace_requires_a_choice_for_redirected_windows_appdata(
    tmp_path, monkeypatch, platform, local, profile, given, recorded, expected, offered
):
    """Resolve an unbound default before startup while respecting a deliberate root."""
    from alphalattice.kernel.config import Change, data_paths, override, port

    platform_os = SimpleNamespace(name=platform)
    monkeypatch.setattr(layout, "os", platform_os)
    monkeypatch.setattr(port, "os", platform_os)
    monkeypatch.setattr(data_paths, "os", platform_os)
    monkeypatch.setattr(Path, "home", classmethod(lambda _cls: tmp_path / "home"))
    (tmp_path / "kept").mkdir()
    roots = {
        "LOCALAPPDATA": (
            str(tmp_path / "home/AppData/Local/Packages/Sandbox.fixture/AC")
            if local == "redirected"
            else str(tmp_path / local)
            if local
            else None
        ),
        "USERPROFILE": str(tmp_path / profile) if profile else None,
        "XDG_DATA_HOME": str(tmp_path / "xdg"),
        DATA_ROOT_ENV: str(tmp_path / given) if given else None,
    }
    stored = str(tmp_path / recorded) if recorded else None
    with override(Change("data-root-test", roots)):
        if expected is not None:
            assert layout.resolve_workspace_data_root(stored) == (tmp_path / expected, False)
        else:
            with pytest.raises(layout.WorkspaceDataRootRefusal) as refused:
                layout.resolve_workspace_data_root(stored)
            assert refused.value.failure_code == "research_workspace.data_root_redirected"
            assert refused.value.offered_data_root == (str(tmp_path / offered) if offered else None)


@pytest.mark.proves("domain_contracts.offered_commands_start_with_the_persons_launch")
@pytest.mark.parametrize(
    "inherited",
    [
        pytest.param("", id="set but empty"),
        pytest.param("relative", id="a relative folder"),
        pytest.param("<abs> ", id="an absolute folder with a trailing space"),
    ],
)
def test_an_inherited_data_root_that_names_no_absolute_folder_is_refused(tmp_path, inherited):
    """ALPHALATTICE_DATA_ROOT, read when no `--data-root` is given, is refused as the option is,
    rather than read as the current or default folder."""
    from alphalattice.kernel.config import Change, override

    with (
        override(Change("test", {DATA_ROOT_ENV: inherited.replace("<abs>", str(tmp_path))})),
        pytest.raises(layout.DataRootInvalid, match="ALPHALATTICE_DATA_ROOT needs an absolute"),
    ):
        layout.apply_data_root_option(["workspace", "show"])


@pytest.mark.proves("domain_contracts.offered_commands_start_with_the_persons_launch")
@pytest.mark.parametrize(
    ("kind", "parents", "handed", "launch"),
    [
        pytest.param("uvx", tuple(UVX), None, tuple(UVX), id="read from its parents"),
        pytest.param("uvx", None, json.dumps(UVX), tuple(UVX), id="handed on by its launcher"),
        pytest.param("uvx", None, None, ("own",), id="neither: its own launcher"),
        pytest.param("wheel", tuple(UVX), json.dumps(UVX), None, id="no uvx run"),
    ],
)
def test_a_host_whose_launcher_has_gone_keeps_the_persons_uvx_line(
    monkeypatch, kind, parents, handed, launch
):
    """A detached Host, whose uvx parent has exited, offers the line its launcher handed on."""
    from alphalattice.kernel.config import Change, override

    monkeypatch.setattr(layout, "installation", lambda: kind)
    monkeypatch.setattr(layout, "launch_from_parents", lambda: parents)
    monkeypatch.setattr(layout, "bundle_tool_command", lambda: ("own",))
    with override(Change("test", {LAUNCH_SETTING: handed})):
        assert layout.own_launch.__wrapped__() == launch
