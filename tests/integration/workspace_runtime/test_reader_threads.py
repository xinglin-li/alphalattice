"""A DuckDB instance the product's driver opens holds its memory and spills outside its folder."""

from types import SimpleNamespace

import pytest

from alphalattice.control.workspace_runtime import reader_threads

TEST_SOURCE = "src/alphalattice/control/workspace_runtime/reader_threads.py"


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
