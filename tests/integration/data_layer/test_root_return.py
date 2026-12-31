"""A real backup takes the data root's place: a process that ends anywhere, and a full disk."""

from __future__ import annotations

import errno
import json
import sqlite3
import subprocess
import sys
from collections.abc import Callable
from contextlib import ExitStack, closing
from pathlib import Path
from typing import Any

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts import project_layout, spawn
from alphalattice.capabilities.domain_contracts.project_layout import WorkspaceDataRootRefusal
from alphalattice.foundation.data_layer import backup, create_data_root, root_return
from alphalattice.foundation.data_layer import log as data_log
from alphalattice.foundation.data_layer.backup import backup_data_root, last_event
from alphalattice.foundation.data_layer.log import HostLog
from alphalattice.foundation.data_layer.root_return import RootReturnError, return_data_root
from alphalattice.kernel.config import DATA_ROOT_ENV
from alphalattice.kernel.storage import CUT, RUNNING, host_lease_held, read_return, write_return

TEST_SOURCE = "src/alphalattice/foundation/data_layer/root_return.py"
pytestmark = pytest.mark.proves("data_layer.a_cut_return_of_a_data_root_is_gone_on_with")
BETWEEN = ("rename_folder", 1, "after")


def note(root: Path, name: str) -> None:
    """One entry more in the root's log, as an ordinary start and its work leave it."""
    create_data_root(root)
    with closing(HostLog.open(root)) as log:
        log.record("workspace.created", ("workspace", name), {"folder": name, "name": name})


def last(root: Path) -> int:
    with closing(sqlite3.connect(root / "machine/log.sqlite")) as log:
        (count,) = log.execute(
            "SELECT count(*) FROM event WHERE type = 'workspace.created'"
        ).fetchone()
    return int(count)


@pytest.fixture
def roots(tmp_path: Path) -> tuple[Path, Path]:
    """A data root that went on since its backup, and that backup."""
    root = tmp_path / "home" / "data"
    note(root, "before")
    kept = backup_data_root(root, tmp_path / "backups")
    note(root, "since")
    return root, kept


def beside(root: Path) -> list[str]:
    """What else stands beside the root, but for the folders set aside."""
    named = [one.name for one in root.parent.iterdir() if one != root]
    return sorted(one for one in named if "-set-aside-" not in one)


def set_aside(root: Path) -> list[Path]:
    return [one for one in root.parent.iterdir() if "-set-aside-" in one.name]


ENDS = """
import os, sys
from pathlib import Path
from alphalattice.control.workspace_runtime import reader_threads
from alphalattice.foundation.data_layer import root_return
from alphalattice.kernel import storage
from alphalattice.kernel.storage import returns
storage.install_driver(reader_threads.DRIVER)
root, kept, name, nth, when, retry = Path(sys.argv[1]), Path(sys.argv[2]), *sys.argv[3:]
owner = returns if name.startswith("returns.") else root_return
name = name.removeprefix("returns.")
real, met = getattr(owner, name, None), []
def step(*args, **kwargs):
    met.append(1)
    if len(met) < int(nth):
        return real(*args, **kwargs)
    if when == "after":
        real(*args, **kwargs)
    os._exit(7)
if real is not None:
    setattr(owner, name, step)
said = {"confirm": None, "said": None, "asked": None}
if name != "-" and retry == "False":
    said = {"confirm": kept.name, "said": "yes", "asked": "May I?"}
answer = root_return.return_data_root(
    root, kept.parent.parent, kept if name != "-" or retry == "True" else None,
    stop=lambda: None, **said
)
print(answer["status"])
"""


def by_a_process(
    root: Path, kept: Path, step: str, nth: int = 1, when: str = "before", *, retry: bool = False
) -> Any:
    """The command in a process of its own, which ends at that call. A retry and the ordinary
    command (`-`) both use the saved yes."""
    line = [sys.executable, "-c", ENDS, str(root), str(kept), step, str(nth), when, str(retry)]
    return spawn.run(
        line, capture_output=True, stdin=subprocess.DEVNULL, encoding="utf-8", timeout=120
    )


@pytest.mark.parametrize(
    ("cut", "stands", "retry_cut"),
    [
        pytest.param(("write_return", 1, "after"), "old", None, id="told"),
        pytest.param(("local_identity", 1, "after"), "old", None, id="copied"),
        pytest.param(("write_return", 2, "after"), "old", None, id="about to move"),
        pytest.param(BETWEEN, None, None, id="between"),
        pytest.param(("rename_folder", 2, "after"), "new", None, id="moved"),
        pytest.param(("returns._let_go", 1, "before"), "new", None, id="noted"),
        pytest.param(BETWEEN, None, ("rename_folder", 1, "before"), id="retry before recovering"),
        pytest.param(BETWEEN, None, ("rename_folder", 1, "after"), id="retry after recovering"),
        pytest.param(
            BETWEEN, None, ("returns._let_go", 1, "after"), id="retry after first cleanup"
        ),
        pytest.param(BETWEEN, None, ("write_return", 1, "before"), id="retry before writing"),
        pytest.param(BETWEEN, None, ("write_return", 1, "after"), id="retry after writing"),
        pytest.param(BETWEEN, None, ("local_identity", 1, "after"), id="retry after copying"),
        pytest.param(BETWEEN, None, ("staged_data_root", 1, "before"), id="retry with another yes"),
        pytest.param(BETWEEN, None, ("write_return", 3, "after"), id="retry about to move"),
        pytest.param(BETWEEN, None, ("rename_folder", 2, "after"), id="retry between renames"),
        pytest.param(BETWEEN, None, ("rename_folder", 3, "after"), id="retry after moving"),
        pytest.param(BETWEEN, None, ("returns._let_go", 2, "before"), id="retry after noting"),
    ],
)
def test_a_return_whose_process_ended_is_gone_on_with_by_the_same_command(
    roots: tuple[Path, Path],
    cut: tuple[str, int, str],
    stands: str | None,
    retry_cut: tuple[str, int, str] | None,
) -> None:
    """Whichever step it ended at, the ordinary command by a new process and without another yes
    leaves the backup in the root's place, one folder set aside with its note, and nothing else."""
    root, kept = roots
    chosen = kept
    if retry_cut is not None and retry_cut[0] == "staged_data_root":
        chosen = backup_data_root(root, kept.parent.parent)
        note(root, "since the second backup")
    was, before = last(root), last(chosen)
    assert by_a_process(root, kept, *cut).returncode == 7
    assert root.is_dir() is (stands is not None)
    assert stands is None or (last(root) >= was) is (stands == "old")
    if retry_cut is not None:
        interrupted = by_a_process(root, chosen, *retry_cut, retry=chosen == kept)
        assert interrupted.returncode == 7, interrupted.stderr

    done = by_a_process(root, kept, "-")

    assert done.stdout.split() == ["DATA_ROOT_RETURNED"], done.stderr
    assert last(root) == before < was
    (aside,) = set_aside(root)
    assert last(aside) == was and beside(root) == []
    words = json.loads((aside / "set-aside.json").read_text("utf-8"))
    assert words["said"] == "yes" and Path(words["backup"]) == chosen
    _, cutoff = last_event(chosen / "machine/log.sqlite")
    with closing(sqlite3.connect(root / "machine/log.sqlite")) as log:
        assert log.execute(
            "SELECT workspace_id, json_extract(attrs, '$.backup_cutoff_us') FROM event"
            " WHERE type = 'data_root.restored'"
        ).fetchall() == [(None, cutoff)]


@pytest.mark.parametrize("state", ["copying", "moved", "starts during open", "selected empty root"])
def test_a_start_after_a_cut_that_left_a_root_in_place_opens_it_and_clears_up(
    roots: tuple[Path, Path], state: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The person's data stands under its name, so nothing keeps a start from it."""
    root, kept = roots
    if state == "selected empty root":
        monkeypatch.setenv(DATA_ROOT_ENV, str(root))
        selected = root.parent.parent / "different-drive" / "data"
        assert not selected.exists()
        assert back(selected, kept)["set_aside"] is None
        with closing(sqlite3.connect(selected / "machine/log.sqlite")) as log:
            assert log.execute(
                "SELECT workspace_id, json_extract(attrs, '$.backup_cutoff_us') FROM event"
                " WHERE type = 'data_root.restored'"
            ).fetchall() == [(None, last_event(kept / "machine/log.sqlite")[1])]
        return
    if state == "starts during open":
        check = data_log.refuse_return
        staged = backup.staging_beside(root)
        record = {"step": "COPY", "staged": staged.name}
        with ExitStack() as held:

            def starts_after_check(path: Path, **kwargs: bool) -> None:
                check(path, **kwargs)
                if not kwargs and host_lease_held(path):
                    held.enter_context(root_return._alone(path))
                    staged.mkdir()
                    write_return(path, record)

            monkeypatch.setattr(data_log, "refuse_return", starts_after_check)
            with (
                pytest.raises(DataError, match="being put back") as refused,
                closing(HostLog.open(root)),
            ):
                pass
            assert refused.value.failure.code == RUNNING
            assert read_return(root) == record and staged.is_dir()
        return
    was, moved = last(root), state == "moved"
    step = ("rename_folder", 2) if moved else ("write_return", 1)
    assert by_a_process(root, kept, *step, "after").returncode == 7
    note(root, "later")
    assert (last(root) <= was) is moved and beside(root) == []
    assert [(one / "set-aside.json").is_file() for one in set_aside(root)] == [True] * moved


def told(root: Path) -> list[str]:
    """What each way to make or open the root is told: a Host's, and a command's or a first use's
    by the root the workspace records or by none."""
    codes = []
    for makes in (create_data_root, HostLog.open):
        with pytest.raises(DataError) as refused:
            makes(root)
        codes.append(refused.value.failure.code)
    for recorded in (None, str(root)):
        with pytest.raises(WorkspaceDataRootRefusal) as said:
            project_layout.resolve_workspace_data_root(recorded)
        codes.append(said.value.failure_code)
    return codes


def back(root: Path, kept: Path, stop: Callable[[], None] = lambda: None) -> dict[str, Any]:
    """The command with the person's yes."""
    words = {"confirm": kept.name, "said": "yes", "asked": "May I?"}
    return return_data_root(root, kept.parent.parent, kept, stop=stop, **words)


def test_no_start_makes_a_root_where_a_return_was_cut(
    roots: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A new empty root there would hide the person's own, and so would another data root that the
    workspace is given in its place."""
    root, kept = roots
    assert by_a_process(root, kept, "rename_folder", 1, "after").returncode == 7
    monkeypatch.setenv(DATA_ROOT_ENV, str(root))
    assert told(root) == [CUT] * 4
    elsewhere = root.with_name("elsewhere")
    monkeypatch.setenv(DATA_ROOT_ENV, str(elsewhere))
    with pytest.raises(WorkspaceDataRootRefusal, match=CUT):
        project_layout.resolve_workspace_data_root(str(root))
    assert not root.exists() and not elsewhere.exists()

    classify = root_return.what_stands
    checks = []

    def an_older_root_appears(path: Path, record: dict[str, Any]) -> Any:
        stands = classify(path, record)
        checks.append(stands)
        if len(checks) == 1:
            assert stands == "NONE"
            path.mkdir()
            (path / "earlier-workspace.txt").write_text("left by the old release", encoding="utf-8")
        return stands

    def stop() -> None:
        pending = read_return(root)
        assert pending is not None
        staged_log = root.with_name(pending["staged"]) / "machine/log.sqlite"
        with closing(sqlite3.connect(staged_log)) as log:
            assert log.execute(
                "SELECT count(*) FROM event WHERE type = 'data_root.restored'"
            ).fetchone() == (1,)

    monkeypatch.setattr(root_return, "what_stands", an_older_root_appears)
    assert (
        return_data_root(
            root, kept.parent.parent, None, confirm=None, said=None, asked=None, stop=stop
        )["status"]
        == "DATA_ROOT_RETURNED"
    )
    (saved,) = [one for one in set_aside(root) if (one / "earlier-workspace.txt").is_file()]
    assert (saved / "earlier-workspace.txt").read_text(
        encoding="utf-8"
    ) == "left by the old release"


def test_a_start_during_a_return_is_refused_by_name_and_one_that_wrote_before_it_ends_it(
    roots: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """From the Host's stop to the restored root's place, one owner. An earlier release knows no
    record: the root's own lease refuses it while the backup is copied. The stopped Host's Task
    workers are waited for, and what was still written is not set aside unread."""
    root, kept = roots
    monkeypatch.setenv(DATA_ROOT_ENV, str(root))
    asked: list[list[str]] = []
    rename, stamp = root_return.rename_folder, root_return.last_event

    def between(built: Path, target: Path) -> None:
        asked.append(told(root))
        rename(built, target)

    def written(path: Path) -> tuple[int, int]:
        if path.parent.parent in {root, kept}:
            return stamp(path)
        asked.append([*told(root), str(host_lease_held(root))])
        with closing(sqlite3.connect(root / "machine/log.sqlite")) as log, log:
            one = "SELECT * FROM event ORDER BY seq DESC LIMIT 1"
            log.execute(f"CREATE TEMP TABLE another AS {one}")
            log.execute("UPDATE another SET seq = seq + 1, event_id = lower(hex(randomblob(16)))")
            log.execute("INSERT INTO event SELECT * FROM another")
        return stamp(path)

    waited: list[Path] = []
    monkeypatch.setattr(root_return, "await_workers", waited.append)
    with monkeypatch.context() as patch:
        patch.setattr(root_return, "last_event", written)
        with pytest.raises(RootReturnError, match="still_running"):
            back(root, kept)
    assert asked.pop() == [*[RUNNING] * 4, "True"]
    assert set_aside(root) == [] and beside(root) == []
    monkeypatch.setattr(root_return, "rename_folder", between)
    assert back(root, kept)["status"] == "DATA_ROOT_RETURNED"
    assert asked == [[RUNNING] * 4] * 2 and waited == [root] * 2


WRITES = {
    "the record": (root_return, "write_return", 1),
    "a database": (backup, "_snapshot", 1),
    "the catalog": (backup, "_snapshot_catalog", 1),
    "the files": (backup, "copy_files", 1),
    "its own name": (root_return, "local_identity", 1),
    "the record again": (root_return, "write_return", 2),
}


BACKUP_DAMAGE = ("unreadable catalog", "missing catalog", "unreadable log", "missing log")


@pytest.mark.parametrize(
    ("write", "prior"),
    [
        *((write, "in place") for write in (*WRITES, *BACKUP_DAMAGE)),
        ("a database", "missing"),
        ("unreadable catalog", "missing"),
        ("a database", "intervening"),
        *((damage, "another's stands") for damage in BACKUP_DAMAGE),
    ],
    ids=[
        *WRITES,
        *BACKUP_DAMAGE,
        "retry on full disk",
        "retry with damaged backup",
        "another root arrives",
        *(f"another root stands, {damage}" for damage in BACKUP_DAMAGE),
    ],
)
def test_a_full_disk_at_any_write_leaves_the_root_under_its_name(
    roots: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch, write: str, prior: str
) -> None:
    root, kept = roots
    was = last(root)
    if prior != "in place":
        assert by_a_process(root, kept, *BETWEEN).returncode == 7
        assert not root.exists()
    if prior == "another's stands":
        root.mkdir()
        (root / "older-host.txt").write_text("another root serves", encoding="utf-8")
    owner, name, nth = WRITES["a database"] if write in BACKUP_DAMAGE else WRITES[write]
    real, met = getattr(owner, name), []

    def step(*args: Any, **kwargs: Any) -> Any:
        met.append(1)
        if len(met) >= nth:
            if prior == "intervening":
                root.mkdir()
                (root / "older-host.txt").write_text("another root serves", encoding="utf-8")
            raise OSError(errno.ENOSPC, "No space left on device")
        return real(*args, **kwargs)

    def stop() -> None:
        pytest.fail("the return requested a stop before its backup was ready")

    with ExitStack() as context, monkeypatch.context() as patch:
        after_stop = write == "the record again"
        live = (
            None
            if after_stop or prior != "in place"
            else context.enter_context(closing(HostLog.open(root)))
        )
        if write in BACKUP_DAMAGE:
            form, database = write.split()
            path = kept / "machine" / f"{database}.sqlite"
            if form == "missing":
                path.unlink()
            else:
                path.chmod(0o644)
                path.write_bytes(b"not a SQLite database")
        else:
            patch.setattr(owner, name, step)
        with pytest.raises((DataError, RootReturnError)) as refused:
            back(root, kept, stop=(lambda: None) if after_stop else stop)
        if write in BACKUP_DAMAGE:
            assert isinstance(refused.value, DataError)
            assert refused.value.failure.code.startswith("data_layer.backup_")
            if write.endswith("log"):
                assert refused.value.failure.code == "data_layer.backup_unreadable"
            if prior == "another's stands":  # it is no program's fault: neither folder is moved
                (aside,) = set_aside(root)
                assert last(aside) == was and (root / "older-host.txt").is_file()
                assert read_return(root) is not None  # the yes stands for a whole backup
                return
        else:
            assert isinstance(refused.value, RootReturnError)
            assert str(refused.value) == "data_root_return.no_room"
            if prior == "intervening":
                (aside,) = set_aside(root)
                assert refused.value.original == aside and last(aside) == was
                assert (root / "older-host.txt").is_file()
                return
            assert refused.value.original == root
        assert last(root) == was and set_aside(root) == [] and beside(root) == []
        if live is not None:
            assert host_lease_held(root)
            live.record(
                "workspace.created", ("workspace", "kept"), {"folder": "kept", "name": "kept"}
            )
    if write not in BACKUP_DAMAGE:
        assert back(root, kept)["status"] == "DATA_ROOT_RETURNED"
