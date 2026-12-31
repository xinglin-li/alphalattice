"""The file of a taken table: hidden while it is written, named once whole, gone when it fails."""

from datetime import UTC, datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import taken
from alphalattice.kernel import files

TEST_SOURCE = "src/alphalattice/foundation/data_layer/taken.py"
pytestmark = pytest.mark.proves("data_layer.a_taken_table_is_whole_or_not_there")


LEFT = ".table-20261225T160102000001.csv.partial"
"""A person's file that has a former staging filename."""


def _standing(folder: Path) -> list[str]:
    return sorted(one.name for one in folder.iterdir())


def test_a_table_takes_its_name_once_whole_and_other_files_stay(tmp_path) -> None:
    folder = tmp_path / "output" / "taken"
    folder.mkdir(parents=True)
    kept = sorted([LEFT, ".mine.partial", ".table-of-mine.csv.partial", "table-1.csv"])
    for name in kept:
        (folder / name).write_text("half", encoding="utf-8")
    with taken.staged(folder, parquet=False, wait_seconds=0) as table:
        assert sorted(one.name for one in folder.iterdir() if one.is_file()) == kept
        table.staged.write_text("whole", encoding="utf-8")
        assert not table.file.exists() and table.staged.parent.name.startswith(".")
        table.name_it()
    assert table.file.read_text(encoding="utf-8") == "whole"
    assert _standing(folder) == [*kept, table.file.name]


def test_a_take_that_fails_leaves_nothing_and_its_own_refusal(tmp_path) -> None:
    refusal = DataError("it ran too long", code="experience.sql_too_long")

    def stopped() -> None:
        with taken.staged(tmp_path, parquet=True, wait_seconds=0) as table:
            table.staged.write_text("half", encoding="utf-8")
            raise refusal

    with pytest.raises(DataError) as refused:
        stopped()
    assert refused.value is refusal and _standing(tmp_path) == []


@pytest.mark.parametrize(
    ("fault", "code"),
    [
        pytest.param("another take", "experience.sql_busy", id="busy"),
        pytest.param("a file where the folder goes", "data_take.not_written", id="no-folder"),
    ],
)
def test_a_take_that_cannot_begin_is_told_why(tmp_path, fault, code) -> None:
    folder = tmp_path / "taken"
    if fault == "another take":
        with (
            taken.staged(folder, parquet=False, wait_seconds=0),
            pytest.raises(DataError) as refused,
            taken.staged(folder, parquet=False, wait_seconds=0),
        ):
            pytest.fail("two takes at once")
    else:
        folder.write_text("in the way", encoding="utf-8")
        with (
            pytest.raises(DataError) as refused,
            taken.staged(folder, parquet=False, wait_seconds=0),
        ):
            pytest.fail("a take without a folder")
    assert refused.value.failure.code == code


@pytest.mark.parametrize(("refusals", "stays"), [(2, False), (99, True)], ids=["instant", "long"])
def test_a_file_another_program_holds_costs_its_reader_no_row(
    tmp_path, monkeypatch, refusals, stays
) -> None:
    file = tmp_path / "table-1.parquet"
    pq.write_table(pa.table({"n": [1, 2]}), file)
    held, unlink = iter([True] * refusals), Path.unlink

    def scanned(path: Path, missing_ok: bool = False) -> None:
        if next(held, False):
            raise PermissionError(13, "another program holds it", str(path))
        unlink(path, missing_ok=missing_ok)

    with monkeypatch.context() as scanner:
        scanner.setattr(Path, "unlink", scanned)
        scanner.setattr(files, "pause", lambda _seconds: None)
        assert taken.once(file).column("n").to_pylist() == [1, 2]
    assert file.exists() is stays


@pytest.mark.parametrize("arrives_during_take", [False, True])
def test_a_taken_table_keeps_the_file_at_its_first_name(tmp_path, monkeypatch, arrives_during_take):
    """A file already there, including one put there during the take, keeps its bytes."""
    instant = datetime(2026, 12, 30, 12, 10, tzinfo=UTC)
    monkeypatch.setattr(taken, "utc_now", lambda: instant)
    existing = tmp_path / "table-20261230T121000000000.parquet"
    if not arrives_during_take:
        existing.write_bytes(b"the person owns this")
    with taken.staged(tmp_path, parquet=True, wait_seconds=0) as table:
        table.staged.write_bytes(b"the whole answer")
        if arrives_during_take:
            existing.write_bytes(b"the person owns this")
        published = table.name_it()
        assert existing.read_bytes() == b"the person owns this"
        assert published != existing and published.read_bytes() == b"the whole answer"
    assert sorted(tmp_path.iterdir()) == sorted([existing, published])
