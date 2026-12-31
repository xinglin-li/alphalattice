"""What a line typed in a terminal means where it names no workspace, and the line a person is
given to type."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from alphalattice.interface.local_application import request_offers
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
    assert workspaces_here(project) == []
    _made(mine)
    assert workspaces_here(project) == [mine]
    assert workspaces_here(mine) == workspaces_here(deep) == [mine]
    _made(older, project / ".alphalattice")  # the project's own record goes by a manifest's name
    assert workspaces_here(project) == [mine, older]
    assert workspaces_here(project / ".alphalattice") == [mine, older]
    _made(deep)
    assert workspaces_here(deep) == [deep]
    _made(project)
    assert workspaces_here(project) == workspaces_here(project / "workspaces") == [project]


@pytest.mark.proves("local_application.a_line_that_reads_finds_the_workspace_that_stands_there")
def test_a_line_for_a_person_is_one_that_every_shell_of_windows_reads(monkeypatch):
    """A plain word and a double-quoted one; a part one of them would expand keeps the shell's own
    form, and so does a program whose path needs quotes."""
    monkeypatch.setattr(request_offers, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(request_offers, "environment", dict)
    typed = request_offers.typed
    spaced = r"D:\my work\资料"
    line = ["alphalattice", "--workspace", spaced, "analyze", "look", "BRK-B"]
    assert typed(line) == f'alphalattice --workspace "{spaced}" analyze look BRK-B'
    for part in (r"D:\100%\w", r"\\server\a share", "$home", "a`b", "D:\\my work\\"):
        assert typed(["alphalattice", part]) == f"alphalattice '{part}'"
    assert typed([r"D:\my work\alphalattice.exe", "serve"]).startswith("& '")
