"""What a move's rehearsal leaves behind, on a real lake and log."""

from __future__ import annotations

import os
import sys
from collections.abc import Iterator
from contextlib import closing, contextmanager, nullcontext
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pytest

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.foundation.data_layer import create_data_root
from alphalattice.foundation.data_layer.log import HostLog, define_in
from alphalattice.foundation.data_layer.store import StorePort
from alphalattice.foundation.data_layer.store_move import MovedFamily, Moving, switch
from alphalattice.foundation.data_layer.upgrade import Switch, UpgradeEnded
from alphalattice.foundation.market_data_ops.storage import listing_quality as quality
from alphalattice.foundation.market_data_ops.storage.world import world_listing
from alphalattice.kernel import storage
from tests._support.history_fixtures import open_store_fixture

TEST_SOURCE = "src/alphalattice/foundation/data_layer/store_move.py"
ROOT = Path(__file__).parents[3]
RUNNER: Any = SimpleNamespace(subject="this run")


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """A data root with one workspace."""
    made = tmp_path / "data"
    create_data_root(made)
    return made


def moving(port: StorePort, ends: str) -> Switch:
    """The switch of two families, the first of the lake and the second of the log alone, whose
    rehearsal ends so."""
    judged = {
        "listing_id": ["listing-aapl"],
        "judgement": ["READY"],
        "summary": ["validated raw payload"],
        "observed_at": pa.array([datetime(2026, 7, 31, 22)], pa.timestamp("us")),
    }

    def to_the_lake(at: Moving) -> None:
        if ends == "stopped before the lake's commit":
            os._exit(9)
        quality.admit(at.port(), "w1", quality.rows_of("w1", pa.table(judged), world_listing))

    def to_the_log(at: Moving) -> None:
        log = at.port().log
        with log.unit() as con:
            define_in(log, con, "provider", "ELSEWHERE", "Another source.", workspace="w1")
        if ends in {"killed in a take", "stopped after the lake's commit"}:
            os._exit(9)
        if ends == "refused":
            raise ValueError("equal_time")
        if ends == "raised":
            raise ArithmeticError

    families = [MovedFamily("lake", (), to_the_lake, lambda _: (), to_the_lake)]
    families.append(MovedFamily("log", (), to_the_log, lambda _: (), to_the_log, on_log=True))
    at = Moving("w1", port.root, lambda: port, lambda: nullcontext(None))
    return switch(families, at, lambda _: None)


def held(port: StorePort) -> dict[str, Any]:
    """Every event of the log, and what the lake has."""
    with closing(storage.cursor(port.lake)) as lake:
        tables = lake.execute(
            "SELECT table_name, (SELECT max(snapshot_id) FROM lake.snapshots())"
            " FROM duckdb_tables() WHERE database_name = 'lake' ORDER BY ALL"
        ).fetchall()
    return {"log": [tuple(row) for row in port.log.read("SELECT * FROM event")], "lake": tables}


@contextmanager
def opened(root: Path) -> Iterator[StorePort]:
    """The data root as a process that starts on it has it."""
    with HostLog.open(root) as log, closing(open_store_fixture(root, log)) as port:
        yield port


@pytest.mark.proves("data_layer.a_rehearsed_move_leaves_nothing")
@pytest.mark.parametrize(
    "ends", ["well", "refused", "raised", "killed in a take", "killed between the two"]
)
def test_a_rehearsal_leaves_the_lake_and_the_log_as_they_were(root: Path, ends: str) -> None:
    """However it ends, the process dying in it among them; and the move that follows is taken
    whole, or not at all."""
    refused = {"refused": UpgradeEnded, "raised": ArithmeticError}.get(ends)
    with opened(root) as port:
        before = held(port)
        if not ends.startswith("killed"):
            with pytest.raises(refused) if refused else nullcontext():
                moving(port, ends).ready(RUNNER)
            assert held(port) == before
    if ends.startswith("killed"):
        ended(root, ends, "ready")
    with opened(root) as port:
        assert held(port) == before
        moving(port, "well").ready(RUNNER)
        taken = moving(port, "well").take(RUNNER)  # in the process that rehearsed it
        assert whole(port) and taken == {"snapshot": held(port)["lake"][0][1]}


@pytest.mark.proves("data_layer.a_stop_beside_the_lakes_commit_is_made_whole")
@pytest.mark.parametrize("side", ["before", "after"])
def test_a_stop_on_either_side_of_the_lakes_commit_is_made_whole_by_the_next_start(
    root: Path, side: str
) -> None:
    """Before it neither has anything; after it the lake has its rows and the log is still owed
    its events, which the next start tells once. A start after that adds nothing to either."""
    ended(root, f"stopped {side} the lake's commit", "take")
    with opened(root) as port:
        assert stands(port) == (side == "after", False)
        moving(port, "well").take(RUNNER)
        assert whole(port)
        rows, log = stands(port), held(port)["log"]
        moving(port, "well").take(RUNNER)
        assert whole(port) and (stands(port), held(port)["log"]) == (rows, log)


def ended(root: Path, ends: str, step: str) -> None:
    """A process of its own that dies so in this step of the switch."""
    env = os.environ | {"PYTHONPATH": os.pathsep.join((str(ROOT / "src"), str(ROOT)))}
    child = [sys.executable, "-c", CHILD, str(root), ends, step]
    assert spawn.run(child, cwd=ROOT, env=env, timeout=120).returncode == 9


def stands(port: StorePort) -> tuple[bool, bool]:
    """Whether the lake has the one judgement, once, and the log the other family's event."""
    with closing(storage.cursor(port.lake)) as lake:
        tables = "SELECT 1 FROM duckdb_tables() WHERE database_name = 'lake' AND table_name = ?"
        made = lake.execute(tables, [quality.TABLE]).fetchone() is not None
        rows = (
            lake.execute(f"SELECT judgement FROM lake.world.{quality.TABLE}").fetchall()
            if made
            else []
        )
    assert rows in ([], [("READY",)])
    told = port.log.read("SELECT count(*) FROM definition WHERE name = 'ELSEWHERE'")[0][0]
    return bool(rows), told == 1


def whole(port: StorePort) -> bool:
    """Whether each has its own, and the log each source and the table once."""
    named = port.log.read(
        "SELECT name FROM definition WHERE name IN ('ELSEWHERE', 'listing_quality', ?)",
        (quality.SOURCE,),
    )
    return stands(port) == (True, True) and sorted(row[0] for row in named) == sorted(
        ("ELSEWHERE", "listing_quality", quality.SOURCE)
    )


CHILD = """
import os, sys
from contextlib import closing
from pathlib import Path
from alphalattice.control.workspace_runtime import reader_threads
from alphalattice.foundation.data_layer.log import HostLog
from alphalattice.foundation.data_layer.store import StorePort
from alphalattice.kernel import storage
from tests._support.history_fixtures import open_store_fixture
from tests.integration.data_layer.test_store_move import RUNNER, moving
storage.install_driver(reader_threads.DRIVER)  # this process's entry installs its DuckDB driver
root, ends, step = Path(sys.argv[1]), *sys.argv[2:]
with HostLog.open(root) as log, closing(open_store_fixture(root, log)) as port:
    if ends == "killed between the two":  # the log's part is taken back, the lake's is not
        StorePort._taken_back = lambda *_: os._exit(9)
    getattr(moving(port, ends), step)(RUNNER)
"""
