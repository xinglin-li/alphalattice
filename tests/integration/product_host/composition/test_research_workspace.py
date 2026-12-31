"""What is asked in a project stays outside its folder until the project's first workspace takes it
over (research_workspace, host_lookup)."""

from __future__ import annotations

import argparse
import asyncio
import ctypes
import errno
import json
import os
import shutil
import sys
import tempfile
from contextlib import nullcontext
from pathlib import Path
from threading import Event, Thread
from unittest.mock import Mock

import pytest
from mcp import Client

from alphalattice.capabilities.domain_contracts import project_layout
from alphalattice.capabilities.domain_contracts.project_layout import (
    ARRIVING,
    held_questions_of,
    held_serve_data_root,
    keep_question_home,
    question_home,
    question_homes,
    questions_of,
)
from alphalattice.capabilities.domain_contracts.project_layout import (
    RESEARCH_WORKSPACE_MANIFEST_NAME as MANIFEST,
)
from alphalattice.control.product_host import serving
from alphalattice.control.product_host.composition import entry, research_workspace
from alphalattice.control.product_host.composition.local_web_session import LocalPortfolioWebSession
from alphalattice.interface.local_application import host_lookup, mcp_stdio, thin_cli
from alphalattice.interface.local_application.cli_contract import LocalResearchClientError
from alphalattice.interface.local_application.goals import first_use_here
from alphalattice.interface.local_application.host_lookup import (
    asked_workspace,
    moved_from,
    one_start,
    question_workspace,
    workspaces_here,
)
from alphalattice.kernel import files
from alphalattice.kernel.config import Change, data_root, port, process_override
from alphalattice.kernel.execution import execution_port
from tests.portfolio_strategy_lab import local_web_support
from tests.portfolio_strategy_lab.local_web_support import _resolved, _Resolver

TEST_SOURCE = "src/alphalattice/control/product_host/composition/research_workspace.py"
OWN = "workspaces/my-research"
NOTE = "asked-names/as-read/VOD.L.json"


@pytest.fixture
def asked(tmp_path, monkeypatch):
    """A project whose questions left a workspace in the data root, and that workspace's id."""
    monkeypatch.setenv("ALPHALATTICE_DATA_ROOT", str(tmp_path / "data"))
    project = tmp_path / "project"
    project.mkdir()
    home = question_home(project, data_root().resolve())
    assert asked_workspace(project) == home and not home.exists()
    keep_question_home(home, project)
    research_workspace.initialize_research_workspace(home)
    (home / NOTE).parent.mkdir(parents=True)
    (home / NOTE).write_text("{}", "utf-8")
    (home / "runtime").mkdir(exist_ok=True)
    (home / "runtime/one.json").write_text("1", "utf-8")
    assert not [*project.iterdir()]
    return project, home, (home / MANIFEST).read_bytes()


def _whole(workspace: Path, home: Path, manifest: bytes) -> bool:
    assert {one.name for one in workspace.iterdir()} >= {MANIFEST, "asked-names", "runtime"}
    assert (workspace / NOTE).read_text("utf-8") == "{}"
    assert (workspace / "runtime/one.json").read_text("utf-8") == "1"
    assert (workspace / MANIFEST).read_bytes() == manifest
    return not (home.exists() or (workspace / ARRIVING).exists())


@pytest.mark.proves("product_host.the_first_work_takes_over_what_was_asked")
def test_every_reader_finds_the_one_place_a_projects_questions_have(asked):
    """Before the first work each finds the place outside the project, after it the project's."""
    project, home, manifest = asked
    own = project / OWN
    assert (asked_workspace(project), question_workspace(project)) == (home, own)
    assert workspaces_here(project) == ([home], False)
    assert moved_from(home) is None
    assert not held_questions_of(home, own), "nobody has taken it over"
    assert str(own) in first_use_here(home)["next_command"].replace("\\\\", "\\")
    research_workspace.initialize_research_workspace(own)
    assert _whole(own, home, manifest)
    assert asked_workspace(project) == question_workspace(project) == moved_from(home) == own
    assert workspaces_here(project) == ([own], False)
    # The old place named again is the new one's; a copy of that one has no part in it.
    assert mcp_stdio._serve_location({"workspace": str(home)}, project, True)[0] == own
    assert held_questions_of(home, own) and not held_questions_of(home, own.with_name("a-copy"))


@pytest.mark.proves("product_host.the_first_work_takes_over_what_was_asked")
@pytest.mark.parametrize("apart", [False, True], ids=["one drive", "two drives"])
def test_a_move_that_is_cut_off_anywhere_goes_on_at_the_next_start(asked, monkeypatch, apart):
    """After every cut one place is found and no other, and the last start ends it whole."""
    project, home, manifest = asked
    own, rename, cuts = project / OWN, files.os.replace, 0
    (own / "asked-names/as-read").mkdir(parents=True)  # what a folder may hold and still begin

    class Cut(Exception):
        """The program ends here."""

    while True:
        done = 0

        def replace(source, target, *, until=cuts):
            nonlocal done
            placed = Path(target).is_relative_to(own) and not Path(target).is_relative_to(
                own / ARRIVING
            )
            if not (placed or Path(source).is_relative_to(home)):
                return rename(source, target)  # another file, or a copy not yet at its place
            leaves = Path(source).is_relative_to(home) and not Path(target).is_relative_to(home)
            if apart and leaves:
                raise OSError(errno.EXDEV, "another drive")
            if done == until:
                raise Cut
            done += 1
            return rename(source, target)

        monkeypatch.setattr(files.os, "replace", replace)
        try:
            research_workspace.initialize_research_workspace(own)
            break
        except Cut:
            assert asked_workspace(project) == question_workspace(project) == own
            assert not (own / MANIFEST).exists(), "no workspace stands before it is whole"
            assert serving._workspace_refusal(own) is None, "the same start may be sent again"
            assert moved_from(home) == own
            assert workspaces_here(project) == ([own], False), "no workspace above it is meant"
            cuts = 1 if cuts == 0 else cuts  # each start gets one step further
    assert cuts == 1 and _whole(own, home, manifest)


@pytest.mark.proves("product_host.the_first_work_takes_over_what_was_asked")
def test_a_task_of_a_question_is_named_and_nothing_is_moved_from_under_it(
    asked, monkeypatch, capsys
):
    """A served Host's own Task: the project's workspace is refused while it runs, by its id, and
    begins once it has ended."""
    project, home, _manifest = asked
    runs, may_end = Event(), Event()

    class Held(_Resolver):
        def resolve(self, *args, **kwargs):
            runs.set()
            assert may_end.wait(60)
            return super().resolve(*args, **kwargs)

    of_the_run = local_web_support._manifest("a-question-of-its-own")
    (home / MANIFEST).unlink()
    research_workspace.publish_research_workspace_manifest(home, of_the_run)
    with LocalPortfolioWebSession(
        workspace=home, workspace_manifest=of_the_run, resolver=Held(_resolved())
    ) as host:
        try:
            task = local_web_support._json(host, "/api/run", method="POST", payload={})["task_id"]
            assert runs.wait(60)
            assert serving._question_at_work(project / OWN) is not None
        finally:
            may_end.set()
        told = json.loads(capsys.readouterr().out.splitlines()[-1])
        assert told["failure_code"] == "local_client.question_task_runs" and task in told["detail"]
        assert asked_workspace(project) == home and not [*project.iterdir()]
        host.dispatcher.drain_for_tests()
        assert serving._question_at_work(project / OWN) is None


@pytest.mark.proves("product_host.the_first_work_takes_over_what_was_asked")
def test_the_first_work_starts_where_no_host_serves_the_questions(asked):
    """The command that begins it has stopped that Host, or its app was closed since."""
    project, home, _manifest = asked
    assert question_workspace(project) == project / OWN and questions_of(project) == home
    assert serving._reuse_before_launch(project / OWN) is None


@pytest.mark.proves("product_host.the_first_work_takes_over_what_was_asked")
def test_two_apps_that_begin_at_once_get_one_place(asked, monkeypatch):
    """The second start chooses once the first one's place stands, whichever data root it would
    have taken itself, and the first work goes where the questions are."""
    project, home, _manifest = asked
    fresh = project.with_name("another")
    fresh.mkdir()
    _outside, inside = question_homes(fresh)
    begun, chosen = Event(), []

    def begins_second():
        begun.set()
        with one_start(fresh):
            chosen.append(asked_workspace(fresh))

    second = Thread(target=begins_second)
    with one_start(fresh):
        assert asked_workspace(fresh, held=True) == inside
        second.start()
        assert begun.wait(10) and not chosen
        keep_question_home(inside, fresh)
        inside.mkdir()
        (inside / MANIFEST).write_text("{}", "utf-8")
    second.join(30)
    assert chosen == [inside]
    assert questions_of(project) == home, "another project's stay its own"

    # A held start inherits no data root, so it is told it even where this process has the same.
    root = inside.parents[1]
    assert held_serve_data_root(fresh / OWN, fresh / OWN) == root
    monkeypatch.setenv("ALPHALATTICE_DATA_ROOT", str(root))
    assert mcp_stdio._serve_location({"workspace": str(inside)}, fresh, False) == (inside, root)


@pytest.mark.proves("product_host.the_first_work_takes_over_what_was_asked")
@pytest.mark.parametrize(
    ("asked_under", "took", "named", "goes_to"),
    [
        ("users", "own", False, "users"),
        ("own", None, False, "own"),
        ("users", "own", True, "own"),
    ],
    ids=["bare", "only_the_workspace_named", "root_named"],
)
def test_a_terminal_that_begins_beside_a_question_chooses_after_it(
    tmp_path, monkeypatch, asked_under, took, named, goes_to
):
    """A typed `serve` infers a data root before it meets the question that another app is asking
    under another: it waits, and then goes where the question's place stands. A root the person
    named stays theirs."""
    project = tmp_path / "project"
    project.mkdir()
    roots = {"users": tmp_path / "users", "own": project / "alphalattice-data"}
    for owner in (project_layout, port):
        monkeypatch.setattr(owner, "users_data_root", lambda: roots["users"])
    monkeypatch.delenv("ALPHALATTICE_DATA_ROOT")
    line = argparse.Namespace(workspace=project / "alphalattice-workspace", made=True)
    home = question_home(project, roots[asked_under].resolve())
    begun, chosen = Event(), []

    def terminal():
        root = None if took is None else str(roots[took])
        with process_override(Change("a-start", {"ALPHALATTICE_DATA_ROOT": root}, not named)):
            begun.set()
            with serving._first_of_its_project(line, typed=True) as stands:
                chosen.append(data_root().resolve())
                stands()
                with one_start(project):
                    chosen.append("the next may begin")

    with one_start(project):
        second = Thread(target=terminal)
        second.start()
        assert begun.wait(10) and not chosen
        keep_question_home(home, project)
        home.mkdir()
        (home / MANIFEST).write_text("{}", "utf-8")
    second.join(30)
    assert chosen == [roots[goes_to].resolve(), "the next may begin"]


@pytest.mark.proves("product_host.the_first_work_takes_over_what_was_asked")
def test_two_starts_meet_whatever_folders_their_callers_chose(tmp_path, monkeypatch):
    monkeypatch.setattr(host_lookup, "HOST_READY_SECONDS", 0.0)
    with one_start(tmp_path):
        monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "another"))
        for name in ("ALPHALATTICE_DATA_ROOT", "LOCALAPPDATA", "HOME", "TMPDIR"):
            monkeypatch.setenv(name, str(tmp_path / "another"))
        beside = one_start(tmp_path)
        with pytest.raises(LocalResearchClientError, match="host_handover_pending"):
            beside.__enter__()


@pytest.mark.proves("product_host.a_start_the_system_refuses_a_lock_goes_on")
@pytest.mark.parametrize("refused", [1, 2], ids=["the system's", "the data root's too"])
def test_a_start_goes_on_where_the_system_refuses_its_lock(tmp_path, monkeypatch, refused):
    """An app's sandbox may close the system's place: starts then meet in the data root, and with
    that closed too each goes on, since the workspace's one writer judges them."""

    def closed(_key):
        raise PermissionError(errno.EPERM, "Operation not permitted")

    monkeypatch.setattr(host_lookup, "HOST_READY_SECONDS", 0.0)
    for place in ("in_the_system", "in_the_data_root")[:refused]:
        monkeypatch.setattr(host_lookup, place, closed)
    with one_start(tmp_path):
        beside = one_start(tmp_path)
        if refused == 2:
            with beside:
                return
        with pytest.raises(LocalResearchClientError, match="host_handover_pending"):
            beside.__enter__()
    with one_start(tmp_path):
        assert [*(data_root() / "machine").glob("start-*.lock")]


@pytest.mark.skipif(sys.platform != "win32", reason="a name in the system is Windows's own")
@pytest.mark.proves("product_host.a_start_the_system_refuses_a_lock_goes_on")
@pytest.mark.parametrize("rights", ["", "(A;;0x100000;;;WD)"], ids=["nobody may open it", "held"])
def test_windows_tells_a_refused_name_from_one_another_start_holds(tmp_path, rights):
    """Both answer a start's own try with the same refusal; one that stands can be opened."""
    api, name = ctypes.WinDLL("kernel32"), f"Global\\alphalattice-start-{tmp_path.name}"
    api.CreateMutexW.restype = ctypes.c_void_p
    given, described = ctypes.c_void_p(), ctypes.WinDLL("advapi32")
    described.ConvertStringSecurityDescriptorToSecurityDescriptorW(
        f"D:{rights}", 1, ctypes.byref(given), None
    )
    security = (ctypes.c_void_p * 3)(24, given.value, 0)
    held = api.CreateMutexW(security, False, name)
    assert held
    try:
        with pytest.raises(BlockingIOError if rights else PermissionError):
            host_lookup.in_the_system(tmp_path.name)
    finally:
        api.CloseHandle(ctypes.c_void_p(held))


@pytest.mark.proves("product_host.a_start_the_system_refuses_a_lock_goes_on")
@pytest.mark.parametrize("own", [True, False], ids=["the data root's", "another's"])
@pytest.mark.parametrize("by", ["tool", "line"])
def test_what_the_system_refused_is_told_and_what_lets_it(tmp_path, monkeypatch, capsys, by, own):
    """A client words an error that leaves the server only "Internal server error". A path is told
    in the folders of AlphaLattice's own and of the work; any other, like the error's own prose,
    stays in the local log."""
    private = Path.home() / "private-notes"
    at = data_root().resolve() / "machine" if own else private
    closed = PermissionError(errno.EPERM, "prose of its own", str(at))
    failing = Mock(side_effect=closed)
    monkeypatch.chdir(tmp_path)
    if by == "line":
        monkeypatch.setattr(thin_cli, "invoke", failing)
        assert entry._run(["data", "ask", "SELECT 1"], example=False, thin=True) == 2
        told = json.loads(capsys.readouterr().out)
    else:
        monkeypatch.setattr(mcp_stdio, "opened_by_a_question", failing)
        work = execution_port().open_threads("mcp-stdio-reads", workers=2)
        kept = mcp_stdio._Resources(tmp_path)
        grant = mcp_stdio.ConnectionGrant(work)
        server = mcp_stdio._server(None, lambda _: nullcontext(), "", kept, grant)

        async def asks():
            async with Client(server) as app:
                return await app.call_tool("data_ask", {"experience_statement": "SELECT 1"})

        told = json.loads(asyncio.run(asks()).content[0].text)
        work.close()
    code, kind, _digest = told["failure_code"].split(":")
    assert (code, kind) == ("local_client.system_refused", "PermissionError")
    assert os.strerror(errno.EPERM) + (f": {at}." if own else ". ") in told["detail"]
    assert "ALPHALATTICE_DATA_ROOT" in told["detail"]
    assert "prose" not in json.dumps(told) and private.name not in json.dumps(told)


@pytest.mark.proves("product_host.the_first_work_takes_over_what_was_asked")
def test_an_old_place_named_in_a_terminal_is_read_again_under_the_lock(asked):
    """The first work ends its move while a serve of the old place waits: the one served is the
    project's, and the emptied place is never made anew."""
    project, home, _manifest = asked
    line = argparse.Namespace(workspace=home, made=False)
    begun, served = Event(), []

    def terminal():
        begun.set()
        with serving._first_of_its_project(line, typed=True):
            served.append((line.workspace, line.made))

    with one_start(project):
        second = Thread(target=terminal)
        second.start()
        assert begun.wait(10) and not served
        research_workspace.initialize_research_workspace(project / OWN)
    second.join(30)
    assert served == [(project / OWN, False)] and not home.exists()


@pytest.mark.proves("product_host.the_first_work_takes_over_what_was_asked")
def test_a_question_that_met_no_other_start_never_takes_a_move_back(asked, monkeypatch):
    """Where the system refuses a lock, a question may have found no record while the first work
    of another start wrote its own and moved what was asked."""
    project, home, _manifest = asked
    home.with_suffix(".project").unlink()
    publish = project_layout.publish_new

    def moved_meanwhile(staged, record):
        research_workspace.initialize_research_workspace(project / OWN)
        publish(staged, record)

    monkeypatch.setattr(project_layout, "publish_new", moved_meanwhile)
    keep_question_home(home, project)
    assert moved_from(home) == project / OWN
    assert [*home.parent.iterdir()] == [home.with_suffix(".project")]


@pytest.mark.proves("product_host.the_first_work_takes_over_what_was_asked")
def test_what_a_place_was_taken_over_by_is_never_forgotten(asked, monkeypatch):
    """The workspace's folder is lost and a question is asked anew: its backups of the old place
    are still its own, and the next workspace has its part beside it."""
    project, home, _manifest = asked
    own, other = project / OWN, project / "workspaces/another"
    research_workspace.initialize_research_workspace(own)
    keep_question_home(home, project)
    with monkeypatch.context() as held:
        held.setattr(project_layout, "read_replaced", Mock(side_effect=PermissionError))
        keep_question_home(home, project)
    assert moved_from(home) == own, "a late question's record takes nothing back, read or not"
    shutil.rmtree(own)
    assert moved_from(home) is None and held_questions_of(home, own)
    assert asked_workspace(project) == home
    keep_question_home(home, project)
    research_workspace.initialize_research_workspace(home)
    research_workspace.initialize_research_workspace(other)
    assert moved_from(home) == other
    assert held_questions_of(home, own) and held_questions_of(home, other)
