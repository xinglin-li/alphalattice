"""A strategy's child: what its owner does around it, and what the real process does.

integration: the child's end, its memory limit, its audit hook and its open files are a real
guarded process's own, under its Job or process group.
"""

from __future__ import annotations

import importlib.metadata
import json
import re
import sys
import threading
from pathlib import Path
from types import EllipsisType
from typing import Any
from uuid import uuid4

import psutil
import pytest
from packaging.requirements import Requirement

from alphalattice.capabilities.domain_contracts import spawn, waits
from alphalattice.control.task_control import strategy_child, strategy_guard
from alphalattice.control.task_control.file_exam import sample_days, sample_past
from alphalattice.control.task_control.strategy_authoring import STARTS
from alphalattice.control.task_control.strategy_child import StrategyChild
from alphalattice.control.task_control.strategy_guard import StrategyRefused
from alphalattice.control.task_control.strategy_learning import Learns
from alphalattice.kernel.resources import (
    ResourceAmounts,
    ResourceLease,
    task_resource_lifetime,
    use_resource_lease,
)
from tests._support.process_end import process_end

TEST_SOURCE = "src/alphalattice/control/task_control/strategy_child.py"

DAY = sample_days(("vol_63", "mom_252_21"))[0]


@pytest.mark.proves("task_control.a_strategys_child_ends_whole")
def test_every_library_a_strategy_may_import_finds_what_it_needs() -> None:
    """The list names each library's own requirements, so none is told that one is absent; and
    no engine that opens files in its own code is on it."""
    known = {*strategy_guard.RUNTIME, *strategy_guard.BESIDE}
    owners = importlib.metadata.packages_distributions()
    needed, todo = set[str](), {owners[name][0] for name in strategy_guard.RUNTIME}
    while todo:
        needed.add(package := todo.pop())
        wanted = map(Requirement, importlib.metadata.requires(package) or ())
        todo |= {
            need.name for need in wanted if need.marker is None or need.marker.evaluate()
        } - needed
    spelled = {name.lower().replace("_", "-") for name in needed}
    modules = {
        module
        for module, packages in owners.items()
        if not module.startswith("_") and "-" not in module
        for package in packages
        if package.lower().replace("_", "-") in spelled
    }

    assert modules <= known, modules - known
    assert not known & {"duckdb", "pyarrow", "sqlalchemy", "lightgbm"}


# Every way a file's author opens something, each caught as a file might; the guard keeps them.
_DOORS = """
import json, os, shutil, sqlite3, sys
from pathlib import Path
from types import EllipsisType
import numpy as np
import pandas as pd
from alphalattice.control.task_control.plugin_guard import environment_folders, install
from alphalattice.control.task_control.strategy_guard import StrategyGuard

mine = Path(sys.argv[1])
os.chdir(sys.argv[2])
guard = StrategyGuard(sys.argv[2], environment=environment_folders())
install(guard)
doors = {
    "open": lambda: open(mine / "day.csv"),
    "os.open": lambda: os.open(mine / "day.csv", os.O_RDONLY),
    "read_text": lambda: (mine / "day.csv").read_text(),
    "listdir": lambda: os.listdir(mine),
    "glob": lambda: list(mine.glob("*")),
    "sqlite3": lambda: sqlite3.connect(mine / "lake.db"),
    "read_csv": lambda: pd.read_csv(mine / "day.csv"),
    "np.load": lambda: np.load(mine / "day.npy"),
    "np.fromfile": lambda: np.fromfile(mine / "day.npy"),
    "copy": lambda: shutil.copy(mine / "day.csv", "here.csv"),
}
heard = {}
for name, door in doors.items():
    guard.refusals.clear()
    try:
        door()
    except OSError:
        pass
    heard[name] = [refusal["code"].rpartition(".")[2] for refusal in guard.refusals]
guard.refusals.clear()
Path("notes.txt").write_text("1")
Path("notes.txt").read_text()
heard["own scratch"] = guard.refusals
print(json.dumps(heard))
"""


@pytest.mark.proves("task_control.a_strategys_child_ends_whole")
def test_every_way_a_file_opens_something_is_heard(tmp_path: Path) -> None:
    """The interpreter, pandas and numpy raise the events the guard refuses by, with the path
    where the guard reads it, on every system."""
    mine, scratch = tmp_path / "mine", tmp_path / "scratch"
    mine.mkdir()
    scratch.mkdir()
    (mine / "day.csv").write_text("name,share\n", encoding="utf-8")
    (mine / "day.npy").write_bytes(bytes(16))
    ran = spawn.run(
        [sys.executable, "-I", "-B", "-c", _DOORS, str(mine), str(scratch)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert ran.returncode == 0, ran.stderr
    heard = json.loads(ran.stdout)

    assert heard.pop("own scratch") == []
    assert {name: codes[:1] for name, codes in heard.items()} == {
        name: ["strategy_read_refused"] for name in heard
    }


def _kill_each_once_written(started: list[int], scratch: Path) -> None:
    """End a child in the middle of its day, and the one started after it too; one that wrote
    nothing is left to its limit."""
    for nth in range(2):
        waits.wait_until(
            lambda _, nth=nth: (
                len(started) > nth
                and any(half.stat().st_size for half in scratch.rglob("half.txt"))
            ),
            timeout=20,
            what="the file the child writes",
        )
        process = psutil.Process(started[nth])
        process.kill()
        process.wait(20)


@pytest.mark.proves("task_control.a_strategys_child_ends_whole")
@pytest.mark.parametrize(
    ("body", "code", "words", "line"),
    [
        pytest.param("while True: pass", "strategy_too_slow", "more than 1 s", None, id="hangs"),
        pytest.param(
            "half = open('half.txt', 'w'); half.write('1'); half.flush()\n    while True: pass",
            *("strategy_ended", "it ended at .*, and again there", None),
            id="killed-in-the-middle",
        ),
        pytest.param(
            "held = np.ones(200_000_000)\n    while held.any(): pass",
            *("strategy_memory", "it held|Unable to allocate", ...),
            id="too-large",
        ),
        pytest.param(
            f"try: open({__file__!r})\n    except OSError: pass",
            *("strategy_read_refused", "test_strategy_child.py", 6),
            id="opens-a-file-and-goes-on",
        ),
    ],
)
def test_a_child_at_fault_leaves_no_process_and_no_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    body: str,
    code: str,
    words: str,
    line: int | EllipsisType | None,
) -> None:
    """A real child that hangs, is killed while it writes, needs too much memory or opens a file
    and goes on as if it had not is refused by name, under a Task as it is judged, and once its
    owner has the refusal the process and its folder are gone."""
    monkeypatch.setattr(strategy_child, "DAY_SECONDS", 1.0 if "slow" in code else 30.0)
    monkeypatch.setattr(strategy_child, "MEMORY_BYTES", 1_000_000_000)
    source = (
        f"import math\nimport numpy as np\n\n\ndef positions(day):\n    {body}\n    return {{}}\n"
    )
    started: list[int] = []
    real = spawn.InteractiveSession.start

    def start(session: Any, *args: Any, **kwargs: Any) -> Any:
        child = real(session, *args, **kwargs)
        started.append(child.pid)
        return child

    monkeypatch.setattr(spawn.InteractiveSession, "start", start)
    child = StrategyChild(source.encode(), tmp_path)
    task = ResourceLease(uuid4(), ResourceAmounts(workers=1))
    with (
        use_resource_lease(task),
        task_resource_lifetime(strict=True),
        child,
        process_end(started[0], reaped=True) as ended,
    ):
        if code == "strategy_ended":  # someone ends it once it has written
            threading.Thread(target=_kill_each_once_written, args=(started, tmp_path)).start()
        with pytest.raises(StrategyRefused, match=code) as refused:
            child.shares(DAY, {})
        assert ended() and len(started) == (2 if code == "strategy_ended" else 1)

    # of too much memory either may tell first: its owner, or the file's own failed line
    assert re.search(words, refused.value.detail)
    assert line is ... or refused.value.line == line
    assert not list(tmp_path.iterdir()) and child.peak_bytes > 0


@pytest.mark.proves("task_control.a_strategys_child_ends_whole")
def test_a_child_someone_ended_is_started_again_and_its_day_answered(tmp_path: Path) -> None:
    """The file is asked the same day by a process of its own again, and the asker is told
    nothing of the first."""
    source = b"def positions(day):\n    return {name: 0.1 for name in day.names[:2]}\n"
    task = ResourceLease(uuid4(), ResourceAmounts(workers=1))
    with (
        use_resource_lease(task),
        task_resource_lifetime(strict=True),
        StrategyChild(source, tmp_path) as child,
    ):
        before = child.shares(DAY, {})
        assert child._session is not None and child._session.child is not None
        first = psutil.Process(child._session.child.pid)
        first.kill()
        first.wait(20)
        again = child.shares(DAY, {})
        assert child._session.child.pid != first.pid

    assert again == before and len(before) == 2
    assert not list(tmp_path.iterdir())


@pytest.mark.proves("task_control.a_strategys_child_ends_whole")
def test_a_file_loads_the_numerical_libraries_and_no_engine(tmp_path: Path) -> None:
    """One real child fits with scikit-learn, answers by the fitted model read back from its bytes,
    and names a time zone; a file that asks for an engine that opens files by itself is told, by
    its line, that it is not there."""
    fits = STARTS["hold-the-list"].replace(
        "def positions(day):\n",
        "import pandas as pd\nfrom sklearn.linear_model import Ridge\n\n\ndef fit(day):\n"
        "    x, y = day.learn(sessions=60, ahead=5)\n"
        "    return Ridge().fit(x.fillna(0.5), y)\n\n\ndef positions(day):\n"
        "    pd.Timestamp(day.date, tz='America/New_York')\n"
        "    assert len(day.model.predict(day.ranks.fillna(0.5))) == len(day.names)\n",
    )
    with StrategyChild(fits.encode(), tmp_path) as child:
        child.model = _fit(fits, tmp_path, child)
        answer = child.shares(DAY, {"NAME001": 1.0})
    with (
        pytest.raises(StrategyRefused, match="strategy_import_refused: duckdb") as refused,
        StrategyChild(b"import duckdb\n", tmp_path),
    ):
        pytest.fail("loaded")

    assert dict(answer) == dict.fromkeys(DAY.names, 0.01) and refused.value.line == 1
    assert child.start_seconds > 0 and (child.memory_held or sys.platform != "win32")


_LEARNS = """
import os
import numpy as np

HERE = os.path.dirname(os.environ["HOME"])


def fit(day):
    x, y = day.learn(sessions=60, ahead=5)
    given = "past.table" in os.listdir(HERE)
    x = x.fillna(0.5).to_numpy()
    slope = np.linalg.solve(x.T @ x + np.eye(x.shape[1]), x.T @ y.to_numpy())
    return {"slope": slope, "asked": [], "given": given}


def positions(day):
    day.model["asked"].append(day.date)
    alone = day.model["given"] and "past.table" not in os.listdir(HERE)
    share = 0.25 if alone and len(day.model["asked"]) == 1 else 0.5
    best = (day.ranks.fillna(0.5).to_numpy() @ day.model["slope"]).argmax()
    return {day.names[best]: share}
"""


def _fit(source: str, scratch: Path, child: StrategyChild | None = None) -> bytes:
    """What a file's own new child learns, or one that has started."""
    with sample_past(Learns("quarter", 60, 5), DAY).written(scratch) as written:
        if child is not None:
            return child.fit(DAY, written)
        with StrategyChild(source.encode(), scratch) as own:
            return own.fit(DAY, written)


@pytest.mark.proves("task_control.a_fit_is_made_and_read_in_its_files_own_processes")
def test_two_processes_learn_the_same_bytes_and_one_reads_the_others(tmp_path: Path) -> None:
    """What a fit returned comes back as equal bytes from two processes. The second first
    answers days by what the other learned: it reads that afresh for each, though the file changes
    its copy, and finds no file of past days where the fit had its own."""
    first = _fit(_LEARNS, tmp_path)
    with StrategyChild(_LEARNS.encode(), tmp_path) as child:
        child.model = first
        answers = [child.shares(DAY, {}) for _ in range(2)]
        second = _fit(_LEARNS, tmp_path, child)

    assert first == second and len(first) > 100
    assert answers[0] == answers[1] and [share for _, share in answers[0]] == [0.25]
    assert not list(tmp_path.iterdir())


@pytest.mark.proves("task_control.a_fit_is_made_and_read_in_its_files_own_processes")
@pytest.mark.parametrize(
    ("returns", "code", "words"),
    [
        pytest.param("None", "strategy_fit_invalid", "returned nothing", id="nothing"),
        pytest.param("lambda: 1", "strategy_fit_invalid", "cannot be kept", id="no-bytes"),
        pytest.param("bytes(17_000_000)", "strategy_fit_invalid", "17.0 MB", id="too-large"),
        pytest.param("day.model", "strategy_failed", "no model", id="its-own-model"),
        pytest.param("open('/etc/hosts')", "strategy_read_refused", "hosts", id="opens-a-file"),
    ],
)
def test_a_fit_that_returns_nothing_to_keep_is_refused(
    tmp_path: Path, returns: str, code: str, words: str
) -> None:
    """What cannot be handed on as a few megabytes is named, and the process and its past days
    are gone."""
    source = "def fit(day):\n    return " + returns + "\n\n\ndef positions(day):\n    return {}\n"

    with pytest.raises(StrategyRefused, match=code) as refused:
        _fit(source, tmp_path)

    assert words in refused.value.detail and not list(tmp_path.iterdir())
