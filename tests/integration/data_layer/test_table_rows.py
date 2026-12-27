"""The session a person's own file is read in (data_layer.table_rows)."""

from __future__ import annotations

from pathlib import Path

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import table_rows

TEST_SOURCE = "src/alphalattice/foundation/data_layer/table_rows.py"
ROWS = "ticker,date,surprise\nNVDA,2026-12-01,0.5\nJPM,2026-12-02,\n"


@pytest.mark.proves("data_layer.a_persons_file_is_read_by_a_process_that_opens_it_alone")
def test_its_session_opens_no_other_path_and_takes_no_other_setting(tmp_path: Path) -> None:
    from alphalattice.control.workspace_runtime import reader_threads
    from alphalattice.kernel import storage

    storage.install_driver(reader_threads.DRIVER)
    mine, other = tmp_path / "mine.csv", tmp_path / "other.csv"
    for one in (mine, other):
        one.write_text(ROWS, encoding="utf-8")
    session = table_rows.open_file(mine, threads=1, memory_bytes=10**8)
    try:
        assert table_rows.file_written(session, mine, to=tmp_path / "a", at_most=10**6)["rows"] == 2
        with pytest.raises(DataError) as refused:
            table_rows.file_written(session, other, to=tmp_path / "b", at_most=10**6)
        assert refused.value.failure.code == "table.file_unreadable"
        assert str(tmp_path) not in str(refused.value)
    finally:
        session.close()
