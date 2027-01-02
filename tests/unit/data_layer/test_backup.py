"""The backup's manifest, file pool and SQLite URI construction, without databases."""

import errno
import json
import os
import stat
from pathlib import Path, PurePosixPath, PureWindowsPath

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import arrays, backup, chain, root
from alphalattice.kernel.identity import blake3_digest

TEST_SOURCE = "src/alphalattice/foundation/data_layer/backup.py"
HEAD = {"seq": 7, "head": chain.digest(b"saved chain head"), "chain_version": chain.CHAIN_VERSION}
FILE = {"path": "data/bar.parquet", "size": 4, "digest": blake3_digest(b"PAR1")}
LANE = arrays.describe_packed(b"lane")
ARRAY = {
    "path": f"blobs/{LANE.artifact_id}",
    "size": len(LANE.body()),
    "kind": "array",
    "digest": LANE.content_digest,
}
MANIFEST = {
    "version": backup.MANIFEST_VERSION,
    "databases": list(backup.DATABASES),
    "head": HEAD,
    "files": [FILE],
    "let_go": [],
}


@pytest.mark.proves("data_layer.backup_manifest_is_portable")
def test_a_manifest_keeps_its_saved_head_and_relative_file_set(tmp_path):
    """The restore reader accepts portable database/file handles and keeps the saved head."""
    expected = MANIFEST | {"files": [FILE, ARRAY]}
    (tmp_path / "manifest.json").write_text(json.dumps(expected), encoding="utf-8")
    found = backup.read_manifest(tmp_path)
    assert found["head"] == HEAD
    assert found["files"] == [FILE, ARRAY]


@pytest.mark.proves("data_layer.backup_manifest_is_portable")
def test_a_manifest_names_the_arrays_let_go_and_an_earlier_one_reads_without_them(tmp_path):
    """A body let go before the backup is named by its digest and use; a generation of the version
    before has no such list and restores as it did."""
    gone = [{"digest": LANE.content_digest, "use": "training-set", "size": 4}]
    (tmp_path / "manifest.json").write_text(json.dumps(MANIFEST | {"let_go": gone}), "utf-8")
    assert backup.read_manifest(tmp_path)["let_go"] == gone
    earlier = {key: value for key, value in MANIFEST.items() if key != "let_go"} | {"version": 3}
    (tmp_path / "manifest.json").write_text(json.dumps(earlier), "utf-8")
    assert backup.read_manifest(tmp_path)["files"] == [FILE]


@pytest.mark.proves("data_layer.backup_manifest_is_portable")
@pytest.mark.parametrize(
    "change",
    [
        pytest.param({"version": 1}, id="unsealed old format"),
        pytest.param({"version": True}, id="a boolean is not a version"),
        pytest.param({"databases": ["log.sqlite"]}, id="missing database"),
        pytest.param({"head": HEAD | {"head": "bad"}}, id="unbound head"),
        pytest.param({"let_go": [{"digest": "bad", "use": "score"}]}, id="unnamed body let go"),
        pytest.param({"files": [FILE | {"path": "../outside"}]}, id="parent traversal"),
        pytest.param({"files": [FILE | {"path": "data/invalid\0"}]}, id="null byte"),
        pytest.param({"files": [FILE | {"path": "C:/outside"}]}, id="absolute drive"),
        pytest.param({"files": [FILE | {"path": "machine/host.lock"}]}, id="process lock"),
        pytest.param({"files": [FILE | {"size": -1}]}, id="negative size"),
        pytest.param({"files": [FILE | {"kind": "unknown"}]}, id="unknown body kind"),
        pytest.param({"files": [ARRAY | {"path": FILE["path"]}]}, id="array outside blobs"),
        pytest.param(
            {"files": [ARRAY | {"digest": "bad"}]},
            id="malformed array identity",
        ),
        pytest.param({"files": [FILE, FILE]}, id="duplicate handle"),
        pytest.param(
            {"files": [FILE | {"digest": "blake3:v2:" + "a" * 64}]}, id="unknown seal version"
        ),
    ],
)
def test_an_unsafe_or_incomplete_manifest_is_refused_before_restore(tmp_path, change):
    """A malformed manifest cannot choose a database or write beyond the admitted file set."""
    (tmp_path / "manifest.json").write_text(json.dumps(MANIFEST | change), encoding="utf-8")
    with pytest.raises(DataError, match="manifest") as refused:
        backup.read_manifest(tmp_path)
    assert refused.value.failure.code == "data_layer.backup_manifest_invalid"


@pytest.mark.proves("data_layer.backup_copies_only_new_files")
def test_a_damaged_body_of_the_pool_is_taken_from_the_root_again(tmp_path):
    """Else no later backup could stand beside it; a restore has no other to take it from."""
    source, pool = tmp_path / "source", tmp_path / "pool"
    for place, held in ((source, b"PAR1"), (pool, b"BAD1")):
        (place / "data").mkdir(parents=True)
        (place / "data/bar.parquet").write_bytes(held)
    with pytest.raises(DataError, match="sealed"):
        backup.copy_files(source, pool, [FILE])
    assert backup.copy_files(source, pool, [FILE], link=True) == ("data/bar.parquet",)
    assert (pool / "data/bar.parquet").read_bytes() == b"PAR1"


@pytest.mark.proves("data_layer.backup_copies_only_new_files")
def test_the_file_pool_reuses_a_sealed_name_and_copies_only_its_new_file(tmp_path, monkeypatch):
    """Link a new file, restore it as a copy, reuse it, copy what cannot link, refuse a change."""
    source, pool = tmp_path / "source", tmp_path / "pool"
    (source / "data").mkdir(parents=True)
    (source / "blobs").mkdir()
    (source / "data/bar.parquet").write_bytes(b"PAR1")
    assert backup.copy_files(source, pool, [FILE], link=True) == ("data/bar.parquet",)
    assert (pool / "data/bar.parquet").samefile(source / "data/bar.parquet")
    restored = tmp_path / "restored"
    assert backup.copy_files(pool, restored, [FILE]) == ("data/bar.parquet",)
    assert not (restored / "data/bar.parquet").samefile(pool / "data/bar.parquet")
    held_at = (pool / "data/bar.parquet").stat().st_mtime_ns

    def another_volume(*_paths):
        raise OSError(errno.EXDEV, os.strerror(errno.EXDEV))

    monkeypatch.setattr(os, "link", another_volume)
    (source / "blobs/result").write_bytes(b"kept result")
    blob = {
        "path": "blobs/result",
        "size": 11,
        "digest": blake3_digest(b"kept result"),
    }
    assert backup.copy_files(source, pool, [FILE, blob], link=True) == ("blobs/result",)
    assert (pool / "data/bar.parquet").stat().st_mtime_ns == held_at
    assert (pool / "blobs/result").read_bytes() == b"kept result"
    assert not (pool / "blobs/result").samefile(source / "blobs/result")
    (pool / "data/bar.parquet").write_bytes(b"BAD1")
    with pytest.raises(DataError) as same_size:
        backup.copy_files(source, pool, [FILE], link=True)
    assert same_size.value.failure.code == "data_layer.backup_file_changed"
    (pool / "data/bar.parquet").write_bytes(b"PAR1")
    (source / "data/bar.parquet").write_bytes(b"changed sealed name")
    with pytest.raises(DataError, match="sealed") as refused:
        backup.copy_files(source, pool, [FILE | {"size": len(b"changed sealed name")}], link=True)
    assert refused.value.failure.code == "data_layer.backup_file_changed"
    monkeypatch.undo()  # a linked body is verified before the pool names it
    (source / "blobs/other").write_bytes(b"other bytes")
    other = {"path": "blobs/other", "size": 11, "digest": blake3_digest(b"other BYTES")}
    with pytest.raises(DataError, match="sealed"):
        backup.copy_files(source, pool, [other], link=True)
    assert not any(path.name.startswith((".other", "other")) for path in (pool / "blobs").iterdir())
    sealed = source / "blobs/sealed"  # a read-only body is copied: its link could not be synced
    sealed.write_bytes(b"sealed body")
    writable = sealed.stat().st_mode
    sealed.chmod(stat.S_IREAD)
    try:
        entry = {"path": "blobs/sealed", "size": 11, "digest": blake3_digest(b"sealed body")}
        assert backup.copy_files(source, pool, [entry], link=True) == ("blobs/sealed",)
        assert not (pool / "blobs/sealed").samefile(sealed)
        assert not sealed.stat().st_mode & stat.S_IWRITE
    finally:
        sealed.chmod(writable)
    open_path = Path.open
    refusals = {  # each refuses the write-open: an ACL that withholds writes, a read-only mount
        "acl": PermissionError(errno.EACCES, "the ACL withholds writes"),
        "mount": OSError(errno.EROFS, "a read-only file system"),
    }
    for name, refusal in refusals.items():
        withheld = source / "blobs" / name
        withheld.write_bytes(b"withheld body")

        def refused(path, mode="r", *args, withheld=withheld, refusal=refusal, **kwargs):
            if mode == "r+b" and path.exists() and path.samefile(withheld):  # any name of the file
                raise refusal
            return open_path(path, mode, *args, **kwargs)

        monkeypatch.setattr(Path, "open", refused)
        entry = {"path": f"blobs/{name}", "size": 13, "digest": blake3_digest(b"withheld body")}
        assert backup.copy_files(source, pool, [entry], link=True) == (f"blobs/{name}",)
        assert not (pool / "blobs" / name).samefile(withheld)
        assert (pool / "blobs" / name).read_bytes() == b"withheld body"
        assert withheld.stat().st_nlink == 1
        assert not [path for path in (pool / "blobs").iterdir() if path.name.startswith(".")]


@pytest.mark.proves("data_layer.backup_copies_only_new_files")
@pytest.mark.parametrize("place", ["", "data/backups", "backups-of-mine", "backups/../blobs"])
def test_a_root_takes_backups_in_its_own_folder_for_them_and_nowhere_else(tmp_path, place):
    """Any other place in the root could be written into what a backup takes."""
    own = tmp_path / "backups" / "machine"
    assert backup._apart(tmp_path, own) == (tmp_path.resolve(), own.resolve())
    with pytest.raises(DataError) as refused:
        backup._apart(tmp_path, tmp_path / place)
    assert refused.value.failure.code == "data_layer.backup_overlaps_root"


@pytest.mark.proves("data_layer.backup_opens_read_only_sqlite_paths")
@pytest.mark.parametrize("prefix", ["", "//?/"], ids=["ordinary-windows", "extended-windows"])
def test_a_snapshot_addresses_its_source_with_a_read_only_file_uri(prefix):
    uri = getattr(root, "sqlite_read_only_uri", None)
    assert uri is not None
    path = PureWindowsPath(prefix + "D:/backup folder/log #1.sqlite")
    assert uri(path) == "file:///D:/backup%20folder/log%20%231.sqlite?mode=ro"


BASE = PurePosixPath("/root/data")
INSIDE = ("main/t/a.parquet", True)


@pytest.mark.proves("data_layer.backup_names_only_its_own_files")
@pytest.mark.parametrize(
    ("row", "outside", "named", "refused"),
    [
        pytest.param((*INSIDE,), True, "data/main/t/a.parquet", None, id="relative inside"),
        pytest.param(("/root/data/b.parquet", False), True, "data/b.parquet", None, id="absolute"),
        pytest.param(("/old/data/b.parquet", False), True, None, "backup_path_aliased", id="file"),
        pytest.param(("/old/data/b.parquet", False), False, None, None, id="moved-from deletion"),
        pytest.param(("../b.parquet", True), True, None, "backup_manifest_invalid", id="traversal"),
        pytest.param((None, True), True, None, "backup_catalog_invalid", id="unresolved"),
    ],
)
def test_a_catalog_row_is_named_only_inside_its_data_path(row, outside, named, refused):
    """A file inside the data path is the root's own; one outside is refused, or, when it is a
    file scheduled for deletion from the folder the catalog moved from, passed over."""
    found: set[str] = set()
    refusal = backup.catalog_files([row], BASE, Path("catalog.sqlite"), found, outside=outside)
    assert (refusal and refusal[0], found) == (refused, {named} - {None})


@pytest.mark.proves("data_layer.machine_backup_keeps_its_newest_generations")
@pytest.mark.parametrize("form", ["past its bound", "a kept manifest unreadable"])
def test_a_machine_repository_keeps_its_newest_generations_and_the_files_they_name(tmp_path, form):
    """Past its bound the oldest generations go, then each pooled file no kept one names. What a
    kept manifest that cannot be read names is unknown, so it refuses by name, removing nothing.
    Its caller holds the repository's lock; the integration holder proves the lock and aliases."""
    assert hasattr(backup, "_prune")  # its owner
    repository, total = tmp_path / "repository", backup.GENERATIONS_KEPT + 2
    for index in range(total):  # the oldest first; each names its own file and the shared one
        own = {"path": f"data/own-{index}.parquet", "size": 4, "digest": FILE["digest"]}
        generation = repository / "generations" / f"g{index}"
        generation.mkdir(parents=True)
        files = [FILE, own]
        (generation / "manifest.json").write_text(json.dumps(MANIFEST | {"files": files}), "utf-8")
        for entry in files:
            (repository / "files" / entry["path"]).parent.mkdir(parents=True, exist_ok=True)
            (repository / "files" / entry["path"]).write_bytes(b"PAR1")
        os.utime(generation, (1e9 + index,) * 2)
    if form == "a kept manifest unreadable":
        (repository / "generations/g8/manifest.json").write_text("{}", encoding="utf-8")
        with pytest.raises(DataError) as refused:
            backup._prune(repository, backup.GENERATIONS_KEPT)
        assert refused.value.failure.code == "data_layer.backup_manifest_invalid"
    else:
        backup._prune(repository, backup.GENERATIONS_KEPT)
    left = [path.name for path in backup.machine_generations(repository)]
    kept = total if form == "a kept manifest unreadable" else backup.GENERATIONS_KEPT
    assert left == [f"g{index}" for index in range(total - 1, total - 1 - kept, -1)]
    pooled = sorted(path.name for path in (repository / "files/data").iterdir())
    gone = ["own-0.parquet", "own-1.parquet"] if form == "past its bound" else []
    assert pooled == sorted(
        {"bar.parquet", *(f"own-{i}.parquet" for i in range(total))} - set(gone)
    )
