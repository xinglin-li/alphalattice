"""What an operation on a list has fetched, in its folder, through a stop and to its end."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from pathlib import Path
from weakref import ref

import pyarrow as pa
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import history, operation_files
from alphalattice.foundation.data_layer.history_runtime import held, workspace_on_log
from alphalattice.foundation.data_layer.operation_files import Laid, OperationFiles, State
from alphalattice.foundation.data_layer.operation_folder import FOLDER, sweep

TEST_SOURCE = "src/alphalattice/foundation/data_layer/operation_files.py"
FRIDAY, MONDAY = date(2026, 7, 31), date(2026, 8, 3)


@pytest.fixture
def update(tmp_path: Path) -> Iterator[OperationFiles]:
    """One update of the list of a workspace, on a log of its own."""
    history.open_history("w", "w", tmp_path / "w", root=tmp_path / "data")
    workspace_on_log(tmp_path / "w", "w", "w", tmp_path / "data")
    yield OperationFiles("w", "update")
    history.close_history()


def prices(
    state: State, *rows: tuple[str, date, float], companies: tuple[str, ...] | None = None
) -> Laid:
    listings, days, closes = zip(*rows, strict=True) if rows else ((), (), ())
    table = {
        "listing_id": pa.array(listings, pa.string()),
        "session_date": pa.array(days, pa.date32()),
    }
    whose = tuple(dict.fromkeys(listings)) if companies is None else companies
    return Laid("prices", state, pa.table(table | {"close": pa.array(closes, pa.float64())}), whose)


def split(company: str, ratio: float, *, taken_back: bool) -> Laid:
    rows = {
        "listing_id": [company],
        "effective_date": [FRIDAY],
        "action_kind": ["SPLIT"],
        "ratio": [ratio],
        "taken_back": [taken_back],
    }
    return Laid("actions", "audited", pa.table(rows), (company,))


def closes(rows: pa.Table | None) -> list[tuple[object, ...]]:
    assert rows is not None
    return [*zip(*(column.to_pylist() for column in rows.columns), strict=True)]


def files(tmp_path: Path) -> list[Path]:
    return sorted((tmp_path / "data" / FOLDER).rglob("*.parquet"))


@pytest.mark.proves("data_layer.an_operations_later_rows_stand")
def test_what_came_last_stands_for_the_company_and_what_was_audited_for_the_day(
    update: OperationFiles,
) -> None:
    """A company that came back with nothing has nothing; an action its source took back is gone;
    another operation's files are its own."""
    update.keep(
        [
            prices(
                "fetched",
                ("a", FRIDAY, 1.0),
                ("a", MONDAY, 2.0),
                ("b", FRIDAY, 5.0),
                ("c", FRIDAY, 7.0),
            )
        ],
        at_us=1,
    )
    update.keep([prices("fetched", ("a", MONDAY, 3.0), companies=("a", "c"))], at_us=2)
    assert closes(update.rows("prices", "fetched")) == [("a", MONDAY, 3.0), ("b", FRIDAY, 5.0)]
    assert update.rows("prices", "fetched", ["c", "unknown"]) is None

    whole = prices("audited", ("a", FRIDAY, 1.5), ("a", MONDAY, 3.0))
    update.keep([whole, split("a", 2.0, taken_back=False)], at_us=3)
    update.keep([prices("audited", ("a", FRIDAY, 1.0))], at_us=4)
    assert closes(update.rows("prices", "audited")) == [("a", FRIDAY, 1.0), ("a", MONDAY, 3.0)]
    assert closes(update.rows("actions", "audited")) == [("a", FRIDAY, "SPLIT", 2.0, False)]
    update.keep([split("a", 2.0, taken_back=True)], at_us=5)
    assert update.rows("actions", "audited") is None
    assert [one.place for one in update.waiting("prices")] == [1, 2, 3, 5]
    assert OperationFiles("w", "another").waiting() == []


@pytest.mark.proves("data_layer.an_operations_file_goes_with_its_last_place")
def test_a_file_goes_once_no_place_names_it(update: OperationFiles, tmp_path: Path) -> None:
    """Two places may hold the same rows. An end that names a place that does not stand is refused
    whole, and a start removes what a stop left without an event."""
    same = prices("fetched", ("a", FRIDAY, 1.0))
    update.keep([same, same, prices("fetched", ("b", FRIDAY, 2.0))], at_us=1)
    assert len(files(tmp_path)) == 2
    update.end([1], "taken_in", at_us=2)
    assert len(files(tmp_path)) == 2
    with pytest.raises(DataError, match="does not stand"):
        update.end([1, 2], "taken_in", at_us=3)
    assert [one.place for one in update.waiting()] == [2, 3]

    stray = files(tmp_path)[0].with_name("no-event-names-it.parquet")
    stray.write_bytes(b"rows")
    begun = tmp_path / "data" / FOLDER / "never-told" / ".half.partial"
    begun.parent.mkdir()
    begun.write_bytes(b"ro")
    assert set(sweep(tmp_path / "data", held(tmp_path / "data").read)) == {begun.name, stray.name}
    assert not stray.exists() and not begun.parent.exists() and len(files(tmp_path)) == 2

    held(tmp_path / "data").append(update.ended([2, 3], "let_go"))  # as a lake's commit owes it
    update.clear()
    assert files(tmp_path) == [] and update.waiting() == []


@pytest.mark.proves("data_layer.an_operations_file_goes_with_its_last_company")
def test_companies_fetched_together_are_done_with_one_by_one(
    update: OperationFiles, tmp_path: Path
) -> None:
    """A file stays while one of its companies needs it, and what is done with never comes back:
    neither its last rows nor those a later fetch had taken the place of."""
    update.keep([prices("fetched", ("a", FRIDAY, 1.0), ("b", FRIDAY, 2.0))], at_us=1)
    update.keep([prices("fetched", ("a", MONDAY, 3.0), ("c", MONDAY, 4.0))], at_us=2)
    update.let_go(["a"], "taken_in", at_us=3)
    assert closes(update.rows("prices", "fetched")) == [("b", FRIDAY, 2.0), ("c", MONDAY, 4.0)]
    update.let_go(["c", "unknown"], "let_go", at_us=4)
    assert closes(update.rows("prices", "fetched")) == [("b", FRIDAY, 2.0)]
    assert update.rows("prices", "fetched", ["a", "c"]) is None

    update.keep([prices("fetched", ("a", MONDAY, 5.0))], at_us=5)  # asked for once more
    update.let_go(["b"], "let_go", at_us=6)
    assert closes(update.rows("prices", "fetched")) == [("a", MONDAY, 5.0)]
    assert [one.companies for one in update.waiting()] == [("a",)] and len(files(tmp_path)) == 1
    update.let_go(["a"], "taken_in", at_us=7)
    assert update.waiting() == [] and files(tmp_path) == []


@pytest.mark.proves("data_layer.an_operation_goes_on_where_its_files_are_whole")
def test_after_a_stop_what_is_whole_goes_on_and_the_rest_is_fetched_again(
    update: OperationFiles, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stop between a file and its event leaves neither place nor rows. A step holds one table
    at a time. A damaged file is never read as rows, and is said by name until the operation goes
    on."""
    monkeypatch.setattr(operation_files, "tell", _stopped)
    with pytest.raises(_Stop):
        update.keep([prices("fetched", ("z", FRIDAY, 9.0))], at_us=1)
    monkeypatch.undo()
    assert update.waiting() == [] and len(files(tmp_path)) == 1

    names, seen = ("whole", "damaged", "gone"), list[ref[pa.Table]]()

    def one_by_one() -> Iterator[Laid]:
        for name in names:  # each is on the disk and let go before the next is made
            assert len(files(tmp_path)) == 1 + len(seen) and not any(one() for one in seen)
            made = prices("fetched", (name, FRIDAY, 1.0))
            seen.append(ref(made.rows))
            yield made
            del made

    laid = update.keep(one_by_one(), at_us=2)
    found = {path.stem: path for path in files(tmp_path)}
    _, damaged, gone = (found[one.file_digest.partition(":")[2]] for one in laid)
    damaged.write_bytes(damaged.read_bytes()[:-1] + b"?")
    gone.unlink()
    for name in names[1:]:
        with pytest.raises(DataError, match="fetches those companies again") as said:
            update.rows("prices", "fetched", [name])
        assert said.value.failure.code == "data_layer.operation_file_not_whole"

    assert update.settle(at_us=3) == {"damaged", "gone"}
    assert closes(update.rows("prices", "fetched")) == [("whole", FRIDAY, 1.0)]
    assert len(files(tmp_path)) == 1 and update.settle(at_us=4) == frozenset()


class _Stop(BaseException):
    """The process ends here."""


def _stopped(*_: object, **__: object) -> None:
    raise _Stop
