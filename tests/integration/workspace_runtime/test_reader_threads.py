"""A DuckDB instance the product's driver opens holds its memory and spills outside its folder, and
Arrow's CPU pool keeps one width for the process."""

import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from alphalattice.control.workspace_runtime import reader_threads

TEST_SOURCE = "src/alphalattice/control/workspace_runtime/reader_threads.py"

_GRANTS = """
from alphalattice.kernel.resources import bound_native_threads
bound_native_threads(2)  # the Host's startup publishes its budget's ceiling before Arrow loads
import pyarrow as pa
from alphalattice.control.workspace_runtime.reader_threads import apply_reader_threads
table = pa.concat_tables(
    [pa.table({"k": [i % 5000 for i in range(n, n + 50_000)], "v": list(range(50_000))})
     for n in range(0, 2_000_000, 50_000)]
)
table.group_by("k").aggregate([("v", "sum")])  # a plan before any grant fixes Acero's capacity
for width in (4, 16, 4, 16):
    apply_reader_threads(width)
    table.group_by("k").aggregate([("v", "sum")])
print(pa.cpu_count())
"""


@pytest.mark.proves("workspace_runtime.arrow_keeps_one_pool_width_per_process")
def test_a_wider_grant_after_a_narrow_tasks_arrow_plan_runs_its_plans(tmp_path) -> None:
    """In a fresh Host-like process whose startup bounds it to two threads and no operator
    share, Arrow plans before and after narrow and wide grants all run, at those two threads."""
    environment = {k: v for k, v in os.environ.items() if k != "OMP_NUM_THREADS"}
    done = subprocess.run(
        [sys.executable, "-c", _GRANTS],
        capture_output=True,
        stdin=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        env=environment,
        cwd=tmp_path,
        timeout=300,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert done.returncode == 0, done.stderr[-2000:]
    assert done.stdout.split() == ["2"], done.stdout


@pytest.mark.proves("workspace_runtime.a_duckdb_instance_spills_past_its_limit_outside_its_folder")
def test_an_instance_past_its_memory_limit_spills_outside_the_folder_it_reads(
    tmp_path, monkeypatch
) -> None:
    """Every instance the driver opens holds to its memory limit and spills past it into its own
    folder outside the database's: a spill beside a sealed file adds a member to its folder. The
    same file opens again with the same settings, as DuckDB requires of one instance."""
    monkeypatch.setattr(reader_threads, "MEMORY_LIMIT", "64MB")
    monkeypatch.setattr(reader_threads, "SPILL_ROOT", tmp_path / "spill")
    sealed = tmp_path / "sealed"
    sealed.mkdir()
    database = str(sealed / "market-data.duckdb")
    connection = reader_threads.DRIVER.connect(database, read_only=False, config={})
    try:
        again = reader_threads.DRIVER.connect(database, read_only=False, config={})
        again.close()
        connection.execute("SET threads = 1")
        ((limit, spill),) = connection.execute(
            "SELECT current_setting('memory_limit'), current_setting('temp_directory')"
        ).fetchall()
        ((rows,),) = connection.execute(
            "SELECT count(*) FROM (SELECT md5(i::VARCHAR) AS m FROM range(2000000) t(i) ORDER BY m)"
        ).fetchall()
        spilled = list((tmp_path / "spill").iterdir())
    finally:
        connection.close()
    assert rows == 2_000_000 and limit.endswith("MiB") and float(limit.split()[0]) < 64
    assert [path.name for path in sealed.iterdir() if not path.name.endswith(".wal")] == [
        "market-data.duckdb"
    ]
    assert [str(path) for path in spilled] == [spill]

    replacement = SimpleNamespace(path=reader_threads.os.path, getpid=lambda: -1)
    monkeypatch.setattr(reader_threads, "os", replacement)
    assert reader_threads._spill_directory(database) == spill
