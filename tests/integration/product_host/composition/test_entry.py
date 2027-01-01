"""Which folder a command may start a Host in: the workspace itself, never a copy of it; and
`strategy new` and `strategy check` as a person or an agent runs them, the file in real guarded
children."""

import json
import shlex
import shutil
import sys
import tempfile
from collections.abc import Callable
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from alphalattice.capabilities.domain_contracts.project_layout import (
    RESEARCH_WORKSPACE_MANIFEST_NAME,
    WorkspaceDataRootRefusal,
    project_asked_in,
    question_homes,
    recorded_data_root,
)
from alphalattice.control.product_host import serving
from alphalattice.control.product_host.composition import entry
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceManifest,
    create_research_workspace_manifest,
    initialize_research_workspace,
    publish_research_workspace_manifest,
)
from alphalattice.control.product_host.storage.backup import WorkspaceBackups
from alphalattice.control.workspace_runtime.database import open_workspace_database
from alphalattice.control.workspace_runtime.writer_lease import WorkspaceWriterLease
from alphalattice.foundation.data_layer import history
from alphalattice.interface.local_application import (
    call_span,
    cli,
    client,
    example_host,
    mcp_stdio,
    retrieval_environment,
    thin_cli,
)
from alphalattice.interface.local_application.cli_contract import agent_session
from alphalattice.kernel.config import (
    AGENT_HOSTS,
    PROJECT_DECLARATION_NAME,
    PROJECT_DECLARATION_SCHEMA,
    UNNAMED,
    Change,
    current,
    data_root,
    process_override,
)

if sys.platform == "win32":
    import _winapi

TEST_SOURCE = "src/alphalattice/control/product_host/composition/entry.py"
COPY = "research_workspace.copy_of_an_open_workspace"
CONFLICT = "research_workspace.data_root_conflict"


def _files(folder: Path, *, but_the_logs_own: bool = False) -> dict[str, tuple[int, int]]:
    """Every file under `folder` by its size and last write; SQLite makes its own two beside a log
    that any start reads."""
    found = [path for path in folder.rglob("*") if path.is_file()]
    if but_the_logs_own:
        found = [path for path in found if path.name not in {"log.sqlite-wal", "log.sqlite-shm"}]
    return {str(p.relative_to(folder)): (p.stat().st_size, p.stat().st_mtime_ns) for p in found}


def _opened(data: Path, folder: Path) -> None:
    """Open `folder` as a Host does: its log on `data` last saw the workspace there."""
    with history.own_root(data):
        history.open_history("w", "w", folder)
        history.release_history()


def _copy(home: Path, name: str = "copy") -> Path:
    return Path(shutil.copytree(home / "original", home / name))


def _renamed(home: Path) -> Path:
    return (home / "original").rename(home / "renamed")


def _moved_drive(home: Path) -> Path:
    """The folder now under another letter, its log's row naming one no drive has."""
    folder = _renamed(home)
    _last_seen(home, r"Q:\research\original" if sys.platform == "win32" else "/gone/original")
    return folder


def _last_seen(home: Path, folder: str) -> None:
    import sqlite3
    from contextlib import closing

    with closing(sqlite3.connect(home / "data/machine/log.sqlite")) as log, log:
        log.execute("UPDATE workspace SET folder = ?", (folder,))


def _restored(home: Path) -> Path:
    """What a restore writes from a generation without Tasks, before its first open."""
    tasks = home / "original/runtime/research-task-control.duckdb"  # an old store with no table
    tasks.parent.mkdir(exist_ok=True)
    open_workspace_database(tasks, read_only=False).close()
    backups = WorkspaceBackups(home / "original", workspace_id="w", root=home / "backups")
    generation = backups.create(reason="REQUEST")
    tasks.unlink()
    assert not any(entry.path.startswith("task-control/") for entry in generation.entries)
    assert backups.restore(home / "restored")["status"] == "RESTORED"
    return home / "restored"


def _a_copy_of_an_opened_restore(home: Path) -> Path:
    WorkspaceWriterLease.acquire(_restored(home), keep_facts=False).close()
    _opened(home / "data", home / "restored")
    return Path(shutil.copytree(home / "restored", home / "copy"))


def _another_workspace_there(home: Path) -> Path:
    """The workspace moved away and a new one was made in its old folder."""
    folder = _renamed(home)
    publish_research_workspace_manifest(
        home / "original", ResearchWorkspaceManifest.research_only("other")
    )
    return folder


def _with_its_data(home: Path) -> Path:
    """The folder and its data root copied together: the copy's log still names the original, so
    its first start asks too, once."""
    folder = _copy(home)
    data = Path(shutil.copytree(home / "data", home / "data-copy"))
    manifest = folder / "research-workspace.json"
    document = json.loads(manifest.read_bytes()) | {"data_root": str(data.resolve())}
    manifest.write_text(json.dumps(document), encoding="utf-8")
    return folder


def _back_in_turn(home: Path) -> Path:
    """The person made the copy the workspace; the first folder is the copied one now."""
    _opened(home / "data", _copy(home))
    return home / "original"


def _taken_over(home: Path) -> Path:
    _back_in_turn(home)
    return home / "copy"


ARMS: dict[str, tuple[Callable[[Path], Path], str | None, str | None]] = {
    "original": (lambda home: home / "original", None, None),
    "copy": (_copy, COPY, "original"),
    "renamed": (_renamed, None, None),
    "moved-drive": (_moved_drive, None, None),
    "restored": (_restored, None, None),
    "a-copy-of-an-opened-restore": (_a_copy_of_an_opened_restore, COPY, "restored"),
    "copied-with-its-data": (_with_its_data, COPY, "original"),
    "another-workspace-in-its-old-folder": (_another_workspace_there, None, None),
    "the-other-of-two-in-turn": (_back_in_turn, COPY, "copy"),
    "the-one-taken-over": (_taken_over, None, None),
}
"""Each folder a start names, its refusal and the folder the refusal sends the reader to."""


def _refused_start(started: list[Any]) -> Callable[..., Any]:
    """A launcher that starts nothing: it notes its line, and its caller reads a refusal."""
    refused = SimpleNamespace(returncode=thin_cli.HostStartOutcome.REFUSED, stderr=b"")
    return lambda line, **_: started.append(line) or refused


def _run(monkeypatch: pytest.MonkeyPatch, line: list[str], *, thin: bool = False) -> int:
    """The command as a caller of the module runs it, or as the shell does: by the thin path."""
    monkeypatch.setattr(sys, "argv", ["alphalattice", *line])
    return entry.main(None if thin else line)


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """One workspace its data root's log last saw open in `original`, and no Host on it. The
    checkout's own retrieval environment is not read: with one built, serve starts a Host in it.
    Nor does serve start this process again, as it does on a Mac with no OpenMP of its own."""
    manifest = ResearchWorkspaceManifest.research_only("w").model_copy(
        update={"data_root": str((tmp_path / "data").resolve())}
    )
    publish_research_workspace_manifest(tmp_path / "original", manifest)
    _opened(tmp_path / "data", tmp_path / "original")
    monkeypatch.setenv("ALPHALATTICE_DATA_ROOT", str((tmp_path / "data").resolve()))
    monkeypatch.setenv("ALPHALATTICE_SHELL", "posix")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s")
    monkeypatch.setattr(retrieval_environment, "ENVIRONMENT", tmp_path / "no-environment")
    monkeypatch.setattr(serving, "openmp_search_is_late", lambda: False)
    return tmp_path


@pytest.mark.proves("product_host.a_copied_workspace_starts_no_host")
@pytest.mark.parametrize("form", ["serve", "a-command", "a-thin-command"])
@pytest.mark.parametrize("arm", ARMS, ids=str)
def test_a_copied_folder_starts_no_host_and_changes_no_file(home, monkeypatch, capsys, arm, form):
    """A start and a command that would start one are refused alike, before anything is written or
    a Host looked up, by one read of the log's row."""
    make, refusal, sent_to = ARMS[arm]
    folder, started, looked, read = make(home), list[Any](), list[Any](), list[Any]()
    find, copied = thin_cli.connect_current_host, entry.workspace_copied_from
    monkeypatch.setattr(
        thin_cli, "connect_current_host", lambda *a, **k: looked.append(a) or find(*a, **k)
    )
    monkeypatch.setattr(
        entry, "workspace_copied_from", lambda *a, **k: read.append(a) or copied(*a, **k)
    )
    monkeypatch.setenv("ALPHALATTICE_DATA_ROOT", str(recorded_data_root(folder)))
    monkeypatch.setattr(serving, "main", lambda line, **_: started.append(line) or 0)
    monkeypatch.setattr(thin_cli.subprocess, "run", _refused_start(started))
    listed = partial(_files, home, but_the_logs_own=refusal is None)
    before = listed()
    line = ["serve", "--no-browser"] if form == "serve" else ["workspace", "show"]
    thin = form == "a-thin-command"
    code = _run(monkeypatch, ["--workspace", str(folder), *line], thin=thin)
    said = json.loads(capsys.readouterr().out or "{}")
    assert listed() == before
    assert len(read) == 1 or (
        thin and refusal is None
    )  # with no Host to take it, the full CLI's too
    assert refusal is None or not looked
    assert (said.get("failure_code") == COPY) is (refusal == COPY), said
    assert bool(started) is (refusal is None)
    if sent_to is not None:
        assert code == 2 and said["next_action"] == "WORK_IN_THE_ORIGINAL_OR_ASK_THE_PERSON"
        ways = said["next_commands"]
        there = [str(home / sent_to), "workspace", "show"]
        here = [str(folder), "serve", "--no-browser", "--detach", "--use-this-copy"]
        assert shlex.split(ways["original"])[-3:] == there
        assert shlex.split(ways["use_this_copy"])[-5:] == here


@pytest.mark.proves("product_host.a_copied_workspace_starts_no_host")
def test_the_persons_yes_starts_the_copy_and_a_read_says_what_the_folder_is(
    home, monkeypatch, capsys
):
    """The option alone goes past the refusal; a read that needs no Host stays allowed."""
    folder, started = _copy(home), list[Any]()
    monkeypatch.setattr(serving, "main", lambda line, **_: started.append(line) or 0)
    before = _files(home)
    assert entry.main(["--workspace", str(folder), "schema", "show", "WORKSPACE_SHOW"]) == 0
    assert str(home / "original") in capsys.readouterr().err
    assert _files(home) == before and not started
    named = ["--workspace", str(folder), "serve", "--no-browser", "--use-this-copy"]
    assert entry.main(named) == 0, capsys.readouterr()
    assert started and "--use-this-copy" not in started[0]


@pytest.mark.proves("product_host.a_copied_workspace_starts_no_host")
@pytest.mark.parametrize("given", ["inherited", "named"])
def test_a_data_root_beside_the_recorded_one_is_refused(home, monkeypatch, capsys, given):
    """One the environment carries never gives way unsaid to the workspace's own, but in a folder
    a restore wrote and no Host opened yet."""
    other, line = str(home / "other"), ["--workspace", str(home / "original"), "workspace", "show"]
    if given == "inherited":
        monkeypatch.setenv("ALPHALATTICE_DATA_ROOT", other)
    else:
        line = ["--data-root", other, *line]
    before = _files(home)
    assert entry.main(line) == 2
    said = json.loads(capsys.readouterr().out)
    assert (said["failure_code"], said["recorded_data_root"]) == (CONFLICT, str(home / "data"))
    assert "ALPHALATTICE_DATA_ROOT" in said["detail"] and _files(home) == before
    if given == "inherited":
        restored = ["--workspace", str(_restored(home)), "schema", "show", "WORKSPACE_SHOW"]
        assert entry.main(restored) == 0, capsys.readouterr()


@pytest.mark.proves("product_host.a_copied_workspace_starts_no_host")
@pytest.mark.parametrize("thin", [False, True], ids=["full", "thin"])
def test_only_a_takeover_records_a_copys_moved_data_root(home, monkeypatch, capsys, thin):
    """With the data root moved and the original still there, a refused command and a read leave
    the copy as it was; the person's yes records the move."""
    folder, moved = _copy(home), (home / "data").rename(home / "moved")
    monkeypatch.setenv("ALPHALATTICE_DATA_ROOT", str(moved.resolve()))
    before = _files(home)
    assert _run(monkeypatch, ["--workspace", str(folder), "workspace", "show"], thin=thin) == 2
    assert json.loads(capsys.readouterr().out)["failure_code"] == COPY
    assert _files(home) == before
    read = ["--workspace", str(folder), "schema", "show", "WORKSPACE_SHOW"]
    assert _run(monkeypatch, read, thin=thin) == 0
    assert str(home / "original") in capsys.readouterr().err
    assert _files(home) == before
    monkeypatch.setattr(serving, "main", lambda *_, **__: 0)
    taken = ["--workspace", str(folder), "serve", "--no-browser", "--use-this-copy"]
    assert _run(monkeypatch, taken, thin=thin) == 0
    assert recorded_data_root(folder) == str(moved)


def _no_owner_table(log: Path, *, version: int | None = None) -> None:
    import sqlite3
    from contextlib import closing

    with closing(sqlite3.connect(log)) as connection:
        connection.execute("ALTER TABLE workspace RENAME TO lost")
        if version is not None:
            connection.execute(f"PRAGMA user_version = {version}")
        connection.commit()
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")


@pytest.mark.proves("product_host.a_copied_workspace_starts_no_host")
@pytest.mark.parametrize(
    ("damage", "code"),
    [
        (lambda log: log.write_bytes(b"no database" * 400), "data_layer.log_unavailable"),
        (_no_owner_table, "data_layer.log_unavailable"),
        (partial(_no_owner_table, version=1), "data_layer.schema_mismatch"),
    ],
    ids=["no-database", "no-owner-table", "another-release"],
)
def test_a_start_whose_log_cannot_name_the_folder_is_refused(
    home, monkeypatch, capsys, damage, code
):
    """A row that cannot be read is no proof that the folder is the workspace; a read goes on."""
    damage(home / "data/machine/log.sqlite")
    folder, started = _copy(home), list[Any]()
    monkeypatch.setattr(thin_cli.subprocess, "run", _refused_start(started))
    listed = partial(_files, home, but_the_logs_own=True)  # its format is read the ordinary way
    before = listed()
    assert _run(monkeypatch, ["--workspace", str(folder), "workspace", "show"]) == 2
    said = json.loads(capsys.readouterr().out)
    assert said["failure_code"] == code and said["detail"] and said["next_action"]
    assert _run(monkeypatch, ["--workspace", str(folder), "schema", "show", "WORKSPACE_SHOW"]) == 0
    assert listed() == before and not started


@pytest.mark.proves("product_host.a_copied_workspace_starts_no_host")
def test_the_mcp_server_refuses_a_copy_and_another_data_root_as_the_cli_does(home, monkeypatch):
    """Its requests bind the root the CLI binds, and its own start never drops one unsaid."""
    folder = _copy(home)
    with pytest.raises(WorkspaceDataRootRefusal, match=COPY), entry.workspace_read_binding(folder):
        pytest.fail("bound")
    with entry.workspace_read_binding(home / "original"):
        pass
    assert mcp_stdio.serve_target({"workspace": "original"}, cwd=home) == (
        home / "original",
        home / "data",
    )
    restored = _restored(home)
    monkeypatch.setenv("ALPHALATTICE_DATA_ROOT", str(home / "other"))
    refused = mcp_stdio.serve_target({"workspace": "original"}, cwd=home)
    assert isinstance(refused, dict) and refused["failure_code"] == CONFLICT
    with (
        pytest.raises(WorkspaceDataRootRefusal, match=CONFLICT),
        entry.workspace_read_binding(home / "original"),
    ):
        pytest.fail("bound")
    with entry.workspace_read_binding(restored):
        pass
    assert mcp_stdio.serve_target({"workspace": "restored"}, cwd=home) == (restored, home / "data")


@pytest.mark.proves("product_host.a_new_strategy_runs_as_it_stands")
def test_a_strategy_is_written_checked_and_told_what_to_change(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """From one name to a checked file with no script beside the product; an edit that is wrong
    is refused in one line that names the file's line and the change; and a folder that is no
    workspace is left as it is."""

    def run(workspace: Path, *line: str) -> tuple[int, dict[str, Any]]:
        code = cli.main(
            ["--workspace", str(workspace), "strategy", *line],
            serve=lambda _: 99,
            plugin=entry.plugin,
        )
        return code, json.loads(capsys.readouterr().out)

    bare, workspace = tmp_path / "bare", tmp_path / "research"
    for folder in (bare, workspace):
        folder.mkdir()
    create_research_workspace_manifest(workspace, ResearchWorkspaceManifest.research_only("test"))

    refused, nowhere = run(bare, "new", "mine")
    written, new = run(workspace, "new", "mine", "--like", "momentum")
    passed, checked = run(workspace, "check", "mine")
    path = workspace / new["data"]["file"]
    asked = path.read_text(encoding="utf-8")
    path.write_text(asked.replace('"mom_252_21"', '"mom_252"'), encoding="utf-8")
    failed, told = run(workspace, "check", "mine")

    assert (refused, nowhere["next_action"]) == (2, "SERVE_A_RESEARCH_WORKSPACE")
    assert not list(bare.iterdir())
    assert (written, passed, checked["data"]["status"]) == (0, 0, "PASSED"), checked
    assert (
        new["data"]["factors"]["vol_63"].startswith("Volatility (3 months): ")
        and "63 daily total returns" in new["data"]["factors"]["vol_63"]
    )
    assert new["next_commands"]["check"].endswith("strategy check mine")
    assert list(checked["next_templates"]) == ["judge"]
    assert "provider_adjusted_log_return" in new["data"]["factors"]["mom_252_21"]
    assert "Formula: logarithm of (" in new["data"]["factors"]["mom_252_21"]
    assert (failed, told["failure_code"]) == (2, "task_control.strategy_failed")
    line = (
        asked.splitlines().index('    rise = day.factors["mom_252_21"].dropna().sort_index()') + 1
    )
    assert told["detail"].startswith(f"strategies/mine.py line {line}, asked for ")
    assert "'mom_252'; the nearest names are mom_252_21" in told["detail"]
    assert "\n" not in told["detail"]


@pytest.mark.proves("product_host.a_new_strategy_runs_as_it_stands")
def test_returns_by_day_are_put_to_the_host_in_the_same_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A CSV named from the folder somebody works in goes to the Host as one whole question, with
    what it stands beside, how many were tried and which was kept; a strategy's own file takes
    none of these."""
    workspace, asked = tmp_path / "research", []
    workspace.mkdir()
    create_research_workspace_manifest(workspace, ResearchWorkspaceManifest.research_only("test"))
    (_in(tmp_path / "work", monkeypatch) / "mine.csv").write_text("day,ret\n", encoding="utf-8")
    monkeypatch.setattr(
        client, "run", lambda *_, document_override, **__: asked.append(document_override) or 0
    )

    def check(*line: str) -> int:
        named = ["--workspace", str(workspace), "strategy", "check", *line]
        return cli.main(named, serve=lambda _: 99, plugin=entry.plugin)

    line = ("--beside", "QQQ", "--tries", "6", "--kept", "ret", "--pool", "all", "--as", "share")
    line += ("--cash", "4")
    assert check("mine.csv", *line) == 0
    step = {"do": "curve", "of": "ret", "beside": "QQQ", "tries": 6, "kept": "ret"}
    step |= {"pool": "all", "as": "share", "cash": 4.0}
    rows = str(tmp_path / "work" / "mine.csv")
    assert asked == [{"operation": "ANALYZE_TABLE", "rows_from": rows, "steps": [step]}]
    for line, code in (
        (("mine", "--tries", "6"), "strategy_check.only_of_returns"),
        (("gone.csv",), "table.file_missing"),
        (("mine.csv", "--file", "gone.csv"), "strategy_check.one_file"),
    ):
        capsys.readouterr()
        assert check(*line) != 0
        assert json.loads(capsys.readouterr().out)["failure_code"] == code
    assert len(asked) == 1


@pytest.mark.proves("product_host.a_new_strategy_runs_as_it_stands")
def test_a_table_is_judged_where_no_workspace_was_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The first line anybody types in a folder of their own: its question is kept outside that
    folder, which stays as it was, by the file's name or by its place; it goes to the workspace
    above, where the folder lies in one; and nowhere where the file is missing."""
    for name in ("CODEX_THREAD_ID", "CLAUDE_CODE_SESSION_ID", "CLAUDECODE"):
        monkeypatch.delenv(name, raising=False)
    went: list[tuple[Path, bool]] = []

    def sent(args: Any, *_: Any, **__: Any) -> int:
        went.append((Path(args.workspace), thin_cli.OPENING.get() is not None))
        return 0

    monkeypatch.setattr(client, "run", sent)
    begun: list[Path] = []
    monkeypatch.setattr(
        cli, "start_host", lambda at: begun.append(at) or thin_cli.HostStartOutcome.READY
    )
    mine = _in(tmp_path / "mine", monkeypatch).resolve()
    (mine / "ret.csv").write_text("day,ret\n", encoding="utf-8")

    def check(*line: str) -> int:
        capsys.readouterr()
        return cli.main(["strategy", "check", *line], serve=lambda _: 99, plugin=entry.plugin)

    own, asked = mine / "workspaces" / "my-research", question_homes(mine)[0]
    assert check("gone.csv") != 0 and not asked.exists()
    assert json.loads(capsys.readouterr().out)["failure_code"] == "table.file_missing"
    assert check("--file", "ret.csv", "--tries", "4") == check("ret.csv") == 0
    assert went == [(asked, True)] * 2 and not begun  # one is started where the question is sent
    assert project_asked_in(asked) == mine and [*mine.iterdir()] == [mine / "ret.csv"]
    create_research_workspace_manifest(own, ResearchWorkspaceManifest.research_only("test"))
    _in(own / "tests", monkeypatch)
    assert check("--file", str(mine / "ret.csv")) == 0
    assert went[2:] == [(own, False)]


@pytest.mark.proves("product_host.the_example_opens_before_any_folder_is_read")
@pytest.mark.parametrize(
    "before",
    [(), ("--lang", "zh"), ("--workspace", "one", "--view=full")],
    ids=["alone", "a language", "a folder and a view"],
)
@pytest.mark.parametrize(
    ("asked", "answered"),
    [(("show",), 0), (("--no-browser",), 0), (("--prot", "1"), 1)],
    ids=["its research", "its pages", "a mistyped option"],
)
def test_the_example_reads_and_counts_nothing_of_the_folder_it_is_asked_in(
    tmp_path, monkeypatch, before, asked, answered
):
    """Asked in a folder an agent was set up in, with a data root nothing else would start on: no
    session is named for it, no launch is counted, and no Host hears of it."""
    mark = tmp_path / "one" / Path(AGENT_HOSTS[UNNAMED].configuration).parent
    mark.mkdir(parents=True)
    said = {"schema": PROJECT_DECLARATION_SCHEMA, "host": UNNAMED}
    (mark / PROJECT_DECLARATION_NAME).write_text(json.dumps(said), encoding="utf-8")
    monkeypatch.chdir(tmp_path / "one")
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "temp"))
    monkeypatch.setattr(example_host, "open_example", lambda *_, **__: 0)
    hosts: list[Path] = []
    monkeypatch.setattr(call_span, "at", hosts.append)
    kept = sorted(tmp_path.rglob("*"))
    unnamed: dict[str, str | None] = {one.session_variable: None for one in AGENT_HOSTS.values()}
    with process_override(Change("a-shell", {**unnamed, "ALPHALATTICE_DATA_ROOT": "no/folder"})):
        try:
            code = _run(monkeypatch, [*before, "demo", *asked], thin=True)
        except SystemExit as stopped:
            code = stopped.code
        assert agent_session(current().public) is None
    assert (code, sorted(tmp_path.rglob("*")), hosts) == (answered, kept, [])


@pytest.fixture
def declared(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    """Record the data-root declarations, with no data root set in the environment."""
    seen: list[object] = []
    monkeypatch.setattr(entry, "declare", lambda change, native=False: seen.append(change))
    monkeypatch.setattr(entry, "process_config", lambda: type("Config", (), {"public": {}})())
    return seen


def _in(folder: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    monkeypatch.chdir(folder)
    return folder


@pytest.mark.proves("product_host.serve_alone_makes_its_own_two_folders")
def test_serve_alone_in_an_empty_folder_names_its_own_folders(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, declared: list[object]
) -> None:
    folder = _in(tmp_path / "empty", monkeypatch)
    line = entry.serve_defaults(["serve", "--no-browser"])
    assert line == ["--workspace", "./alphalattice-workspace", "serve", "--no-browser"]
    (change,) = declared
    assert change.values == {"ALPHALATTICE_DATA_ROOT": str(folder.resolve() / "alphalattice-data")}


@pytest.mark.proves("product_host.serve_alone_makes_its_own_two_folders")
def test_a_second_serve_names_the_same_folders(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, declared: list[object]
) -> None:
    folder = _in(tmp_path / "again", monkeypatch)
    (folder / "alphalattice-workspace").mkdir()
    (folder / "alphalattice-workspace" / RESEARCH_WORKSPACE_MANIFEST_NAME).write_text(
        "{}", encoding="utf-8"
    )
    assert entry.serve_defaults(["serve"]) == ["--workspace", "./alphalattice-workspace", "serve"]


@pytest.mark.proves("product_host.serve_alone_makes_its_own_two_folders")
@pytest.mark.parametrize("inferred", [True, False], ids=["inferred", "named"])
def test_the_root_a_workspace_recorded_wins_over_one_only_inferred(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, inferred: bool
) -> None:
    """Another start may have made `./alphalattice-workspace` under another data root meanwhile;
    a root the person named is still refused."""
    workspace, users = tmp_path / "alphalattice-workspace", tmp_path / "users"
    users.mkdir()
    monkeypatch.setenv("ALPHALATTICE_DATA_ROOT", str(users))
    initialize_research_workspace(workspace)
    own = {"ALPHALATTICE_DATA_ROOT": str(tmp_path / "alphalattice-data")}
    with process_override(Change("a-start", own, inferred)):
        if inferred:
            assert entry._bind_workspace_data_root(workspace, named=False) is None
            assert data_root() == users.resolve()
        else:
            with pytest.raises(WorkspaceDataRootRefusal, match=CONFLICT):
                entry._bind_workspace_data_root(workspace, named=True)


@pytest.mark.proves("product_host.serve_alone_makes_its_own_two_folders")
def test_a_folder_that_holds_a_workspace_goes_on_as_typed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, declared: list[object]
) -> None:
    folder = _in(tmp_path / "project", monkeypatch)
    (folder / "workspaces" / "my-research").mkdir(parents=True)
    (folder / "workspaces" / "my-research" / RESEARCH_WORKSPACE_MANIFEST_NAME).write_text(
        "{}", encoding="utf-8"
    )
    assert entry.serve_defaults(["serve"]) == ["serve"]
    assert declared == []


@pytest.mark.proves("product_host.serve_alone_makes_its_own_two_folders")
def test_a_folder_inside_a_workspace_goes_on_as_typed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, declared: list[object]
) -> None:
    workspace = tmp_path / "w"
    workspace.mkdir()
    (workspace / RESEARCH_WORKSPACE_MANIFEST_NAME).write_text("{}", encoding="utf-8")
    _in(workspace / "notes", monkeypatch)
    assert entry.serve_defaults(["serve"]) == ["serve"]


@pytest.mark.proves("product_host.serve_alone_makes_its_own_two_folders")
@pytest.mark.parametrize(
    "line",
    [["serve", "--workspace", "x"], ["--workspace=x", "serve"], ["status"], []],
    ids=["named", "named-equals", "other-command", "none"],
)
def test_other_lines_are_left_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, declared: list[object], line: list[str]
) -> None:
    _in(tmp_path / "empty", monkeypatch)
    assert entry.serve_defaults(line) == line
    assert declared == []


@pytest.mark.proves("product_host.serve_alone_makes_its_own_two_folders")
@pytest.mark.parametrize("given", [["--workspace", "."], ["--workspace=."]], ids=["word", "equals"])
def test_a_folder_named_is_the_one_workspace_in_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, given: list[str]
) -> None:
    folder = _in(tmp_path / "project", monkeypatch).resolve()
    for line in ([*given, "serve"], ["record", "list", *given]):
        assert entry.meant_workspace(line) == line
    mine = folder / "alphalattice-workspace"
    for one, meant in ((mine, str(mine)), (folder / "second", "."), (folder, ".")):
        one.mkdir(exist_ok=True)
        (one / RESEARCH_WORKSPACE_MANIFEST_NAME).write_text("{}", encoding="utf-8")
        said = entry.meant_workspace(["record", *given, "list"])
        assert said in (["record", "--workspace", meant, "list"], ["record", *given, "list"])
        assert (str(mine) in said) is (one == mine)


@pytest.mark.proves("product_host.serve_alone_makes_its_own_two_folders")
@pytest.mark.parametrize("name", ["alphalattice-workspace", "alphalattice-data"])
def test_a_link_out_of_the_folder_is_never_chosen_for_the_person(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, declared: list[object], name: str
) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    folder = _in(tmp_path / "opened", monkeypatch)
    if sys.platform == "win32":
        _winapi.CreateJunction(str(elsewhere), str(folder / name))
    else:
        (folder / name).symlink_to(elsewhere, target_is_directory=True)
    assert entry.serve_defaults(["serve"]) == ["serve"]
    assert declared == []
