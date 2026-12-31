"""A store's named files on the log: a body and its names come together or not at all, and what a
file is about finds it."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from alphalattice.foundation.data_layer import history, kept_files
from alphalattice.foundation.data_layer.named_files import (
    MANIFEST,
    FolderFiles,
    KeptFiles,
    named_files,
)
from tests._support.identity_fixtures import fixture_digest

TEST_SOURCE = "src/alphalattice/foundation/data_layer/named_files.py"
PLACE = Path("artifacts", "proofs")
SEEN, OTHER = fixture_digest("seen"), fixture_digest("other")


def _workspace(folder: Path) -> Path:
    """A registered workspace's own store of proofs, with nothing in it."""
    folder.mkdir()
    (folder / MANIFEST).write_text("{}", encoding="utf-8")
    place = {"folder": str(folder.resolve()), "name": folder.name}
    history.held().record("workspace.created", ("workspace", folder.name), place)
    return folder / PLACE


def _nothing(_workspace: Path) -> bool:
    return False


@pytest.mark.proves("data_layer.a_named_file_is_a_body_and_its_names")
def test_a_file_is_found_by_its_name_and_by_what_it_is_about(tmp_path: Path) -> None:
    """One body, whatever names it has; and no file in the folder."""
    root = _workspace(tmp_path / "one")
    files = named_files(root, PLACE, _nothing)
    assert isinstance(files, KeptFiles)
    first = files.write_sealed("seals/a.json", b"[1]", about=SEEN)
    files.write_sealed("seals/b.json", b"[2]", about=OTHER)
    files.write_sealed("seals/c.json", b"[3]")
    assert files.names("seals") == ["a.json", "b.json", "c.json"]
    assert (files.about("seals", SEEN), files.about("seals", OTHER)) == (["a.json"], ["b.json"])
    assert files.about("seals", fixture_digest("nobody")) == []
    assert files.read("seals/a.json") == b"[1]"
    bodies = history.held().read("SELECT count(*) FROM artifact WHERE content_digest = ?", (first,))
    assert (bodies[0][0], root.exists()) == (1, False)


@pytest.mark.proves("data_layer.a_named_file_is_a_body_and_its_names")
def test_a_stop_before_the_name_leaves_no_body_that_is_held(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The body's event goes with its name's, so nothing is kept for ever that nobody can ask
    for; the next try writes both, and a body that stood already is only named."""
    files = named_files(_workspace(tmp_path / "one"), PLACE, _nothing)
    log, index = history.held(), kept_files.index

    def held() -> list[int]:
        log.flush()
        return [row[0] for row in log.read("SELECT count(*) FROM live_ref")]

    def cut(*_args: object, **_more: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(kept_files, "index", cut)
    with pytest.raises(KeyboardInterrupt):
        files.write_sealed("seals/a.json", b"[1]", about=SEEN)
    assert (held(), files.read("seals/a.json")) == ([0], None)
    monkeypatch.setattr(kept_files, "index", index)
    files.write_sealed("seals/a.json", b"[1]", about=SEEN)
    files.write_sealed("seals/b.json", b"[1]", about=OTHER)
    assert (held(), files.read("seals/b.json")) == ([1], b"[1]")


@pytest.mark.proves("data_layer.a_named_file_is_a_body_and_its_names")
def test_each_root_reads_where_its_files_are(tmp_path: Path) -> None:
    """A workspace's own store is on the log. Any other root keeps its folder, and so does an
    earlier release's until it is moved; there every file may be about anything."""
    root = _workspace(tmp_path / "one")
    copy = tmp_path / "copy" / PLACE
    for folder, unmoved in ((copy, _nothing), (root, lambda _workspace: True)):
        files = named_files(folder, PLACE, unmoved)
        assert isinstance(files, FolderFiles)
        files.write_sealed("seals/a.json", b"[1]", about=SEEN)
        assert (folder / "seals" / "a.json").read_bytes() == b"[1]"
        assert files.about("seals", OTHER) == files.names("seals") == ["a.json"]
    assert isinstance(named_files(root / "within", PLACE, _nothing), FolderFiles)
    history.keep_workspace_file("one", PLACE.as_posix(), b"{}")  # the move, as its last write
    assert isinstance(named_files(root, PLACE, lambda _workspace: True), KeptFiles)

    # A frozen input reads by the lines it was bound with, one still laid out from its folder.
    digest = named_files(root, PLACE, _nothing).write_sealed("a.json", b"1")
    lines = json.dumps({"files": [[f"{PLACE.as_posix()}/a.json", digest], ["other", digest]]})
    for binding, body in (("one", b"1"), (".binding-1/complete", None)):
        source = tmp_path / "research-inputs" / binding / "source"
        source.mkdir(parents=True)
        (source.parent / "manifest.json").write_text(lines, encoding="utf-8")
        assert named_files(source / PLACE, PLACE, _nothing).read("a.json") == body
