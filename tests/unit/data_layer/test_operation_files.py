"""Which of an operation's files stands for a company, and what a file must say of its rows."""

from __future__ import annotations

from pathlib import Path

import pyarrow as pa
import pytest

from alphalattice.foundation.data_layer import operation_folder
from alphalattice.foundation.data_layer.operation_files import (
    Kept,
    Laid,
    State,
    checked,
    nothing,
    outlived,
    standing,
)

pytestmark = pytest.mark.proves("data_layer.an_operations_file_names_its_rows")
TEST_SOURCE = "src/alphalattice/foundation/data_layer/operation_files.py"


def kept(place: int, *companies: str, rows: int = 1) -> Kept:
    return Kept(place, "prices", "fetched", rows, "digest", companies)


def test_the_last_file_that_names_a_company_stands_for_it() -> None:
    """Whatever the order they are read in, and for the companies asked for alone."""
    files = [kept(3, "b"), kept(1, "a", "b"), kept(2, "a", "c")]
    assert standing(files, None) == {"a": 2, "b": 3, "c": 2}
    assert standing(files, ["b", "unknown"]) == {"b": 3}


@pytest.mark.parametrize(
    ("files", "gone", "ends"),
    [
        pytest.param([kept(1, "a", "b")], "a", ([], ("a",)), id="another-needs-it"),
        pytest.param([kept(1, "a", "b")], "ab", ([1], ()), id="its-last-one"),
        pytest.param([kept(1, "a", "b"), kept(2, "a")], "a", ([2], ("a",)), id="an-older-one-too"),
        pytest.param([kept(1, "a", "b"), kept(2, "a")], "b", ([1], ()), id="fetched-once-more"),
        pytest.param(
            [kept(1, "a", "b", "c"), kept(2, "a", rows=0)], "b", ([2], ("a", "b")), id="one-by-one"
        ),
        pytest.param([kept(1, "a", "b", rows=0)], "a", ([1], ()), id="it-holds-no-row"),
    ],
)
def test_a_file_ends_with_the_last_company_that_needs_it(
    files: list[Kept], gone: str, ends: tuple[list[int], tuple[str, ...]]
) -> None:
    """A company a file still holds rows of after its end is named, so they never come back."""
    assert outlived(files, set(gone)) == ends


@pytest.mark.parametrize("table", ["prices", "actions"])
def test_a_place_of_no_rows_is_laid_as_any_other(table: str) -> None:
    """It stands for companies whose earlier rows count no more, whichever table they are of."""
    laid = Laid(table, "fetched", nothing(table), ("a",))
    assert checked(laid).rows.num_rows == 0


@pytest.mark.parametrize(
    ("laid", "says"),
    [
        (Laid("prices", "fetched", pa.table({"listing_id": ["a"]}), ("a",)), "lack session_date"),
        (
            Laid(
                "actions", "audited", pa.table({"listing_id": ["a"], "effective_date": [1]}), ("a",)
            ),
            "lack action_kind, taken_back",
        ),
        (
            Laid("prices", "fetched", pa.table({"listing_id": ["b"], "session_date": [1]}), ("a",)),
            "companies it does not name",
        ),
        (
            Laid("prices", "fetched", pa.table({"listing_id": [], "session_date": []}), ()),
            "companies it does not name",
        ),
    ],
    ids=["no-day", "no-mark", "a-stranger", "of-nobody"],
)
def test_rows_that_cannot_be_told_apart_are_refused(laid: Laid, says: str) -> None:
    with pytest.raises(ValueError, match=says):
        checked(laid)


def test_a_file_that_cannot_go_yet_keeps_its_folder_for_the_next_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """As one another process still reads on Windows; the others go."""
    folder = tmp_path / "update"
    folder.mkdir()
    for name in ("read.parquet", "free.parquet"):
        (folder / name).write_bytes(b"rows")
    real = Path.unlink

    def unlink(path: Path, missing_ok: bool = False) -> None:
        if path.name == "read.parquet":
            raise PermissionError(path)
        real(path, missing_ok=missing_ok)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", unlink)
        operation_folder.remove_but(folder, ())
    assert [path.name for path in folder.iterdir()] == ["read.parquet"]
    operation_folder.remove_but(folder, ())
    assert not folder.exists()


def test_a_start_removes_what_no_open_place_names_of_each_workspace_apart(tmp_path: Path) -> None:
    """Two workspaces may name an operation alike: what one still needs keeps nothing of the
    other's, and a folder nobody knows goes whole."""
    for name in (operation_folder.folder_name("a", "update"), "nobody"):
        folder = tmp_path / operation_folder.FOLDER / name
        folder.mkdir(parents=True)
        for digest in ("needed", "stray"):
            operation_folder.file_of(folder, digest).write_bytes(b"rows")
    other = tmp_path / operation_folder.FOLDER / operation_folder.folder_name("b", "update")
    other.mkdir()
    operation_folder.file_of(other, "needed").write_bytes(b"rows")
    operation_folder.file_of(other, "stray").write_bytes(b"rows")
    places = [("a", "update", "needed"), ("b", "update", "stray")]
    operation_folder.sweep(tmp_path, lambda _sql, _given: places)
    assert {(path.parent.name, path.stem) for path in tmp_path.rglob("*") if path.is_file()} == {
        (operation_folder.folder_name(of, name), digest) for of, name, digest in places
    }
    assert not (tmp_path / operation_folder.FOLDER / "nobody").exists()


@pytest.mark.parametrize("state", ["fetched", "audited"])
def test_only_what_was_audited_says_what_its_source_took_back(state: State) -> None:
    """Fetched rows are the source's own, which marks nothing; prices are never taken back."""
    rows = {"listing_id": ["a"], "effective_date": [1], "action_kind": ["SPLIT"]}
    actions = Laid("actions", state, pa.table(rows), ("a",))
    prices = Laid("prices", state, pa.table({"listing_id": ["a"], "session_date": [1]}), ("a",))
    assert checked(prices) is prices
    if state == "fetched":
        assert checked(actions) is actions
    else:
        with pytest.raises(ValueError, match="lack taken_back"):
            checked(actions)
