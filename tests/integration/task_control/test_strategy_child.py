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

import psutil
import pytest
from packaging.requirements import Requirement

from alphalattice.capabilities.domain_contracts import spawn, waits
from alphalattice.control.task_control import strategy_child, strategy_guard
from alphalattice.control.task_control.strategy_authoring import STARTS, sample_days
from alphalattice.control.task_control.strategy_child import StrategyChild
from alphalattice.control.task_control.strategy_guard import StrategyRefused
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


def _kill_once_written(pid: int, scratch: Path) -> None:
    """End a child in the middle of its day; one that wrote nothing is left to its limit."""
    waits.wait_until(
        lambda _: any(half.stat().st_size for half in scratch.rglob("half.txt")),
        timeout=20,
        what="the file the child writes",
    )
    psutil.Process(pid).kill()


@pytest.mark.proves("task_control.a_strategys_child_ends_whole")
@pytest.mark.parametrize(
    ("body", "code", "words", "line"),
    [
        pytest.param("while True: pass", "strategy_too_slow", "more than 1 s", None, id="hangs"),
        pytest.param(
            "half = open('half.txt', 'w'); half.write('1'); half.flush()\n    while True: pass",
            *("strategy_unanswered", "ended without an answer", None),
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
    and goes on as if it had not is refused by name, and once its owner has the refusal the
    process and its folder are gone."""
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
    with child, process_end(started[0], reaped=True) as ended:
        if code == "strategy_unanswered":  # someone ends it once it has written
            threading.Thread(target=_kill_once_written, args=(started[0], tmp_path)).start()
        with pytest.raises(StrategyRefused, match=code) as refused:
            child.shares(DAY, {})
        assert ended() and len(started) == 1

    # of too much memory either may tell first: its owner, or the file's own failed line
    assert re.search(words, refused.value.detail)
    assert line is ... or refused.value.line == line
    assert not list(tmp_path.iterdir()) and child.peak_bytes > 0


@pytest.mark.proves("task_control.a_strategys_child_ends_whole")
def test_a_file_loads_the_numerical_libraries_and_no_engine(tmp_path: Path) -> None:
    """One real child fits with scikit-learn, names a time zone and answers; a file that asks
    for an engine that opens files by itself is told, by its line, that it is not there."""
    fits = STARTS["hold-the-list"].replace(
        "def positions(day):\n",
        "import pandas as pd\nfrom sklearn.linear_model import Ridge\n\n\ndef positions(day):\n"
        "    pd.Timestamp(day.date, tz='America/New_York')\n"
        "    Ridge().fit(day.scores, day.returns.iloc[-1])\n",
    )
    with StrategyChild(fits.encode(), tmp_path) as child:
        answer = child.shares(DAY, {"NAME001": 1.0})
    with (
        pytest.raises(StrategyRefused, match="strategy_import_refused: duckdb") as refused,
        StrategyChild(b"import duckdb\n", tmp_path),
    ):
        pytest.fail("loaded")

    assert dict(answer) == dict.fromkeys(DAY.names, 0.01) and refused.value.line == 1
    assert child.start_seconds > 0 and (child.memory_held or sys.platform != "win32")
