"""What a line typed in a terminal means where it names no workspace, and the line a person is
given to type."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from alphalattice.interface.local_application import (
    cli_invocation,
    host_lookup,
    request_offers,
    tool_lines,
)
from alphalattice.interface.local_application.host_lookup import workspaces_here

TEST_SOURCE = "src/alphalattice/interface/local_application/host_lookup.py"


def _made(*folders: Path) -> None:
    for one in folders:
        one.mkdir(parents=True, exist_ok=True)
        (one / "research-workspace.json").write_text("{}", encoding="utf-8")


@pytest.mark.proves("local_application.a_line_that_reads_finds_the_workspace_that_stands_there")
def test_a_folder_means_itself_or_the_nearest_above_it_else_those_inside_it(tmp_path):
    project = tmp_path.resolve() / "project"
    mine, older = project / "alphalattice-workspace", project / "workspaces" / "older"
    deep = mine / "notes" / "2026"
    deep.mkdir(parents=True)
    assert workspaces_here(project) == ([], False)
    _made(mine)
    assert workspaces_here(project) == ([mine], False)
    assert workspaces_here(mine) == workspaces_here(deep) == ([mine], False)
    _made(older, project / ".alphalattice")  # the project's own record goes by a manifest's name
    assert workspaces_here(project) == ([mine, older], False)
    assert workspaces_here(project / ".alphalattice") == ([mine, older], False)
    _made(deep)
    assert workspaces_here(deep) == workspaces_here(deep.parent) == ([deep], False)
    _made(project)
    assert workspaces_here(project) == ([project], False)
    assert workspaces_here(project / "workspaces") == ([older], False)  # inside before above


@pytest.mark.proves("local_application.a_line_that_reads_finds_the_workspace_that_stands_there")
@pytest.mark.parametrize("above", ["the home folder", "a mount", "a project"])
def test_a_folder_above_is_meant_only_where_it_is_one_projects(tmp_path, monkeypatch, above):
    """The home folder and a drive's or a share's root hold more than one project's work; what
    stands inside the home folder is still found from there."""
    root = tmp_path.resolve() / "someone"
    asked = root / "project" / "notes"
    asked.mkdir(parents=True)
    _made(root)
    home = root if above == "the home folder" else tmp_path
    monkeypatch.setattr(cli_invocation, "home", lambda: home)
    if above == "a mount":
        monkeypatch.setattr(host_lookup.os.path, "ismount", lambda one: Path(one) == root)
    found = [root] if above == "a project" else []
    assert workspaces_here(asked) == workspaces_here(root) == (found, False)
    _made(root / "alphalattice-workspace")
    inside = [root] if above == "a project" else [root / "alphalattice-workspace"]
    assert workspaces_here(root) == (inside, False)
    assert workspaces_here(asked) == (found, False)


@pytest.mark.proves("local_application.a_line_that_reads_finds_the_workspace_that_stands_there")
@pytest.mark.parametrize(
    ("command", "finds"),
    [
        ("analyze look", True),
        ("goal open", True),
        ("strategy new", True),
        ("strategy activate", False),
        ("network set", False),
        ("host stop", False),
        ("no command", False),
    ],
)
def test_a_command_finds_its_folder_unless_the_person_decides_it(command, finds):
    """Read from the registry, never from its words; one that is for a Host already there finds
    none by itself."""
    assert tool_lines.finds_its_folder(command) is finds


@pytest.mark.proves("local_application.a_line_that_reads_finds_the_workspace_that_stands_there")
def test_a_call_hands_over_a_table_by_whatever_name_its_field_has(tmp_path, monkeypatch):
    """Only a table that is there: one that is not opens no folder, and a strategy's own file is
    checked in the workspace that holds it."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "ret.csv").write_text("day,ret\n", encoding="utf-8")
    for fields, hands in (
        ({"file": "ret.csv", "tries": 40}, True),
        ({"plugin_name": str(tmp_path / "ret.csv")}, True),
        ({"path": "ret.CSV"}, (tmp_path / "ret.CSV").is_file()),
        ({"file": "gone.csv"}, False),
        ({"file": "momentum"}, False),
        ({}, False),
    ):
        call = {"command": "strategy check", "fields": fields}
        assert tool_lines.hands_a_table(call) is hands
        assert not tool_lines.hands_a_table({**call, "command": "strategy judge"})
    assert not tool_lines.hands_a_table({"document": {}})


@pytest.mark.proves("local_application.a_line_that_reads_finds_the_workspace_that_stands_there")
def test_a_line_is_one_that_every_shell_of_windows_reads(monkeypatch):
    """A plain word and a double-quoted one, read back as the same parts; a part one of the shells
    would expand keeps the one shell's form, and the answer names that shell."""
    monkeypatch.setattr(request_offers, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(request_offers, "environment", dict)
    write, words = request_offers.join, ["alphalattice", "--workspace"]
    program = r"D:\my work\alphalattice.exe"
    for parts, line in (
        ([*words, r"D:\R&D, O'Neil"], """alphalattice --workspace "D:\\R&D, O'Neil\""""),
        ([*words, r"D:\研究", "BRK-B"], 'alphalattice --workspace "D:\\研究" BRK-B'),
        ([*words, "D:/100%/w", "<dir>"], 'alphalattice --workspace "D:/100%/w" "<dir>"'),
        ([*words, "//server/a share"], 'alphalattice --workspace "//server/a share"'),
        ([program.replace("\\", "/"), "-x.y"], 'D":/my work/alphalattice.exe" "-x.y"'),
    ):
        for quoting in ("powershell", "posix"):
            assert write(parts, quoting) == line
            assert request_offers.split(line, quoting) == parts
        assert request_offers.one_shell(line) is None
    assert write([program], "powershell") == 'D":/my work/alphalattice.exe"'
    assert write([*words, r"\\server\a share"], "posix").endswith(' "//server/a share"')
    for part in ("%a% %b%", "$home", "a`b", "D:\\w w\\", "one\ntwo", "Go!now", "\u201cw\u201d"):
        line = write(["alphalattice", part], "powershell")
        assert line == request_offers.shells_own(["alphalattice", part], "powershell")
        assert request_offers.one_shell("alphalattice serve", line) == "PowerShell"
    words = ["alphalattice", "direction", "keep"]
    assert request_offers.line_of_a_page([*words, "--said=@said.txt"]).endswith(
        ' "--said=@said.txt"'
    )
    with pytest.raises(ValueError, match="no line that every shell reads"):
        request_offers.line_of_a_page([*words, "--said=Use $USD"])
    with pytest.raises(ValueError, match="no line that every shell reads"):  # cmd fills it in
        request_offers.line_of_a_page([*words, "--said=%USERNAME%"])
    for folder, told in ((r"D:\my work", False), ("D:/$work", True)):
        found: Any = SimpleNamespace(
            record={"workspace": folder},
            host=dict.fromkeys(("instance", "pid", "started_at"), 1),
            workbench=None,
        )
        answer = host_lookup.serving_answer(found)
        assert answer is not None and ("commands_for" in answer) is told, answer
