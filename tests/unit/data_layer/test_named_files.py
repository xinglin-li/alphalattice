"""How a frozen input's files are found by its lines, and what a folder's files are named."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from alphalattice.control.workspace_runtime.named_files import holds_documents
from alphalattice.foundation.data_layer.named_files import (
    FolderFiles,
    SealedFiles,
    about_name,
    staged,
)
from tests._support.identity_fixtures import fixture_digest

TEST_SOURCE = "src/alphalattice/foundation/data_layer/named_files.py"
FIRST, SECOND, GONE = (fixture_digest(name) for name in ("first", "second", "gone"))
BODIES = {FIRST: b"[1]", SECOND: b"[2]"}
"""The documents the log keeps, by their digests."""


LOG: Any = SimpleNamespace(read_document=BODIES.get, document_kept=BODIES.__contains__)


@pytest.mark.proves("data_layer.an_input_names_a_document_by_its_digest")
def test_an_input_reads_from_the_log_what_it_has_no_file_of(tmp_path: Path) -> None:
    """By the digest it was bound with; what neither has is not there."""
    lines = {"seals/a.json": FIRST, "seals/b.json": SECOND, "seals/deep/c.json": FIRST}
    files = SealedFiles(tmp_path, lines | {"seals/gone.json": GONE}, LOG)
    assert (files.read("seals/a.json"), files.read("seals/b.json")) == (b"[1]", b"[2]")
    assert files.names("seals") == files.about("seals", GONE) == ["a.json", "b.json"]
    assert (files.exists("seals/a.json"), files.place("seals/a.json")) == (True, None)
    for absent in ("seals/gone.json", "seals/unnamed.json"):
        assert (files.read(absent), files.exists(absent)) == (None, False)


@pytest.mark.proves("data_layer.an_input_names_a_document_by_its_digest")
def test_an_input_bound_with_its_files_is_read_from_them(tmp_path: Path) -> None:
    """Its folder stands before the log, for a file as for a list of them."""
    (tmp_path / "seals").mkdir()
    for name, body in (("a.json", b"own"), ("rows.parquet", b"rows")):
        (tmp_path / "seals" / name).write_bytes(body)
    files = SealedFiles(tmp_path, {"seals/a.json": FIRST, "seals/rows.parquet": GONE}, LOG)
    assert files.names("seals") == ["a.json", "rows.parquet"]
    assert files.read("seals/a.json") == b"own"
    assert files.place("seals/a.json") == tmp_path / "seals" / "a.json"


@pytest.mark.proves("data_layer.a_store_lists_its_whole_files_alone")
@pytest.mark.parametrize("name", [".a.json.12.tmp", ".a.json.ab12.partial"])
def test_a_file_still_being_written_is_none_of_a_folders(tmp_path: Path, name: str) -> None:
    """Neither of the two forms a write stages beside its target is listed."""
    for one in ("a.json", name):
        (tmp_path / one).write_bytes(b"{}")
    assert staged(name) and FolderFiles(tmp_path).names(".") == ["a.json"]


@pytest.mark.proves("data_layer.a_store_lists_its_whole_files_alone")
def test_a_second_name_stands_in_a_folder_of_what_it_is_about() -> None:
    """Beside its category's files and never among them, one folder for each thing."""
    first, other = (about_name("seals/a.json", what) for what in (FIRST, SECOND))
    folder, _, last = first.rpartition("/")
    assert last == "a.json" and folder.rpartition("/")[0] == "seals/of" and folder not in other


@pytest.mark.proves("data_layer.a_store_lists_its_whole_files_alone")
def test_a_refused_write_leaves_the_file_as_it_was(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The bytes are staged beside it, and gone when they cannot take its place."""
    files = FolderFiles(tmp_path)
    files.write("a.json", b"[1]")

    def refused(*_args: object, **_more: object) -> None:
        raise PermissionError("held by another program")

    monkeypatch.setattr(f"{FolderFiles.__module__}.replace_with_retry", refused)
    with pytest.raises(PermissionError):
        files.write("a.json", b"[2]")
    assert [(one.name, one.read_bytes()) for one in tmp_path.iterdir()] == [("a.json", b"[1]")]


@pytest.mark.proves("data_layer.a_store_lists_its_whole_files_alone")
def test_a_folder_that_does_not_read_is_never_taken_for_empty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its documents would be looked for on a log that never had them."""
    assert not holds_documents(tmp_path / "absent") and not holds_documents(tmp_path)
    (tmp_path / "a.json").write_bytes(b"{}")
    assert holds_documents(tmp_path)

    def refused(_self: Path) -> None:
        raise PermissionError("the folder does not read")

    monkeypatch.setattr(Path, "iterdir", refused)
    with pytest.raises(PermissionError):
        holds_documents(tmp_path)
