import json
import os
from collections import Counter
from concurrent.futures import Future
from pathlib import Path
from stat import S_IFLNK
from time import time_ns

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from blake3 import blake3

from alphalattice.control.workspace_runtime import content_store
from alphalattice.kernel.identity import (
    blake3_filename,
    blake3_from_filename,
    canonical_hash,
    file_facts,
    file_stamp,
    publish_keyed_file,
    read_keyed_file,
    read_sealed,
    record_sealed,
)
from tests._support.content_memo_fixtures import kept_here as kept_here

TEST_SOURCE = "src/alphalattice/control/workspace_runtime/content_store.py"


class _Interrupted(Future):
    """A check still running when the waiting thread is interrupted (Ctrl-C)."""

    def result(self, timeout=None):
        raise KeyboardInterrupt


@pytest.mark.proves("workspace_runtime.an_interrupt_ends_a_source_check_wait")
def test_an_interrupt_while_waiting_on_checks_is_raised_at_once():
    """An interrupt raised while a check still runs ends the wait at once; a finished check's own
    failure is kept, the first in input order."""
    failed: Future = Future()
    failed.set_exception(ValueError("first input"))
    later: Future = Future()
    later.set_exception(ValueError("second input"))
    assert str(content_store._joined([failed, later])) == "first input"
    with pytest.raises(KeyboardInterrupt):
        content_store._joined([failed, _Interrupted()])


@pytest.mark.proves("workspace_runtime.tagged_artifact_paths_are_portable")
@pytest.mark.parametrize(
    "portable",
    [
        pytest.param(False, id="raw digest component"),
        pytest.param(True, id="portable digest component"),
    ],
)
def test_a_tagged_document_has_one_portable_filename(tmp_path: Path, portable: bool) -> None:
    """A document writes and reads at the encoded path or refuses before touching disk."""
    store = content_store.ContentAddressedStore(tmp_path / "store", uri_prefix="artifact://qa")
    digest = "blake3:" + "a" * 64
    if not portable:
        with pytest.raises(
            content_store.ContentAddressedStoreError, match=r"content_store\.path_component_invalid"
        ):
            store.atomic_write(store.root / digest / "record.json", b"discard")
        with pytest.raises(
            content_store.ContentAddressedStoreError, match=r"content_store\.path_component_invalid"
        ):
            store.artifact_path(category=f"records/{digest}", content_hash=digest)
        assert not store.root.exists()
        return

    path = store.artifact_path(category="records", content_hash=digest)
    assert ":" not in path.name and blake3_from_filename(path.stem) == digest
    store.atomic_write(path, b"kept")
    assert path.read_bytes() == b"kept"


@pytest.mark.proves("workspace_runtime.a_full_proof_keeps_its_values_within_the_request_bound")
def test_a_full_proof_keeps_what_it_built_within_the_request_bound(tmp_path, kept_here):
    """A full proof keeps the values it built to the same byte bound as a request, least recently
    read first out, and builds an evicted one again from its bytes, never from a value kept
    outside it: a proof over a whole evidence tree kept every array it read (5.6 GiB)."""
    charge = content_store._VERIFIED_ARRAY_CACHE_LIMIT_BYTES // 2
    built: list[str] = []
    sealed = tmp_path / "source"
    sealed.write_bytes(b"b" * 6)  # settled under kept_here's clock, so a value is kept from it

    def read(name: str) -> bytes:
        def build() -> bytes:
            built.append(name)
            if name == "b":
                return sealed.read_bytes()
            return name.encode() * 6

        if name == "b":
            return content_store.verified_source_value(
                ("proof-bound", name), (sealed,), build, nbytes=charge
            )
        return content_store.verified_request_value(("proof-bound", name), build, nbytes=charge)

    with content_store.full_content_proof():
        for name in ("a", "b", "a", "c", "b", "a"):
            assert read(name) == name.encode() * 6
    # a and b fill the bound; c pushes out b (a was read last); b then pushes out a.
    assert built == (["a", "b", "c", "b", "a"] if kept_here else ["a", "b", "c", "b"])


@pytest.mark.proves("workspace_runtime.a_full_proof_keeps_its_values_within_the_request_bound")
def test_a_proof_that_passed_is_made_once_until_its_source_changes(tmp_path, kept_here):
    """What a full proof showed stays shown while arrays past its bound come and go. A replaced
    source is proved again, and so is the oldest proof once more passed than a proof remembers."""
    charge = content_store._VERIFIED_ARRAY_CACHE_LIMIT_BYTES // 2
    built: list[str] = []
    sealed = tmp_path / "source"
    sealed.write_bytes(b"sealed")

    def prove() -> None:
        content_store.verified_source_value(
            ("passed",), (sealed,), lambda: built.append("proof"), nbytes=0
        )

    def read(name: str, nbytes: int = charge) -> None:
        content_store.verified_request_value(
            ("array", name), lambda: built.append(name) or name, nbytes=nbytes
        )

    with content_store.full_content_proof():
        prove()
        for name in ("a", "b", "c", "a"):
            read(name)
        prove()
        assert built == ["proof", "a", "b", "c", "a", *([] if kept_here else ["proof"])]
        replacement = tmp_path / "replacement"
        replacement.write_bytes(b"changed")
        replacement.replace(sealed)
        built.clear()
        prove()
        assert built == ["proof"]

    with content_store.full_content_proof():
        prove()
        proof = content_store._FULL_PROOF.get()
        assert proof is not None
        values = content_store._proved_values(proof).values
        # Fill a fresh proof to its real bound before asking for the one mark that evicts.
        values.update(
            (("fixture", mark), (None, 0)) for mark in range(content_store._PROOF_MARKS - 1)
        )
        read("overflow", nbytes=0)
        built.clear()
        prove()
        assert built == ["proof"]


@pytest.mark.proves("workspace_runtime.an_equal_held_file_is_named_once")
@pytest.mark.parametrize("held", ["equal", "other bytes", "absent"])
def test_an_equal_file_held_elsewhere_is_named_again_not_written(tmp_path: Path, held: str) -> None:
    """The store's one placement decision: an equal file another owner holds is linked through the
    caller's link owner, which checks it first; other bytes there, or none, and it is written."""
    content, source = b"sealed body", tmp_path / "held" / "body"
    if held != "absent":
        source.parent.mkdir()
        source.write_bytes(content if held == "equal" else b"other body")
    linked = []

    def link(origin: Path, target: Path, *, equal_to: bytes) -> bool:
        if origin.read_bytes() != equal_to:
            return False
        target.parent.mkdir(parents=True, exist_ok=True)
        os.link(origin, target)
        linked.append(origin)
        return True

    store = content_store.ContentAddressedStore(tmp_path / "store", uri_prefix="test:", link=link)
    target = tmp_path / "store" / "body"
    store._place(target, content, source)
    assert target.read_bytes() == content and linked == ([source] if held == "equal" else [])


def _canonical_named():
    """A record named by its payload's canonical hash, as a governance plan or a sweep report."""
    payload = {"targets": {"a.parquet": "kept"}}
    digest = canonical_hash(payload)
    other = json.dumps({"targets": {}}).encode()
    return digest, payload, other, lambda value: canonical_hash(value) == digest


def _key_named(*, same_key=False):
    """A record named by a key it carries, as an incident or a Program index."""
    digest = canonical_hash("incident key")
    payload = {"key": digest, "state": "OPEN"}
    other_key = digest if same_key else canonical_hash("another key")
    other = json.dumps({"key": other_key, "state": "RESOLVED"}).encode()
    return digest, payload, other, lambda value: value["key"] == digest


_SEALED_FORMS = {
    "canonical-named": _canonical_named,
    "key-named": _key_named,
    "same-key-replacement": lambda: _key_named(same_key=True),
    "before-body-replace": lambda: _key_named(same_key=True),
    "after-body-replace": lambda: _key_named(same_key=True),
}


@pytest.mark.proves("workspace_runtime.sealed_control_plane_file_refused_when_replaced")
@pytest.mark.parametrize("form", sorted(_SEALED_FORMS), ids=sorted(_SEALED_FORMS))
def test_a_sealed_control_plane_file_reads_through_its_seal_and_is_refused_when_replaced(
    tmp_path, monkeypatch, kept_here, form
):
    """tamper: a control-plane file named by a digest of its data reads back through the seal its
    writer recorded, its proof not asked; another file of its form put under its name is proved,
    and refused."""
    from alphalattice.control.workspace_runtime import verified_facts as facts

    now = [time_ns()]  # the trust record's clock, moved past a file's racy tick without waiting
    monkeypatch.setattr(facts, "wall_time", lambda: now[0] / 1e9)
    monkeypatch.setattr(facts, "wall_time_ns", lambda: now[0])
    workspace = tmp_path / "workspace"
    digest, payload, other, proof = _SEALED_FORMS[form]()
    path = workspace / "store" / f"{blake3_filename(digest)}.json"
    path.parent.mkdir(parents=True)
    proved: list[object] = []

    def proves(value: object) -> bool:
        proved.append(value)
        return proof(value)

    def read() -> object:
        if form == "canonical-named":
            return read_sealed(path, digest, json.loads, proves)
        return read_keyed_file(path, json.loads, proves)

    facts.keep_file_facts(workspace)
    try:
        staged = path.with_name("staged.tmp")
        body = json.dumps(payload).encode()
        staged.write_bytes(body)
        os.replace(staged, path)
        if form == "canonical-named":
            record_sealed(path, digest)
        else:
            assert read() == payload
            assert proved == [payload] and set(path.parent.iterdir()) == {path}
            proved.clear()
            publish_keyed_file(path, body)
            facts.release_file_facts(workspace)
            facts.keep_file_facts(workspace)
        now[0] = max(now[0], max(file_stamp(path)[-2:]) + 10**10)
        assert read() == payload
        assert proved == ([payload] if form == "canonical-named" and not kept_here else [])
        proved.clear()
        if form in {"before-body-replace", "after-body-replace"}:
            replace = os.replace

            def interrupt(source, target):
                if target != path:
                    replace(source, target)
                    return
                if form == "after-body-replace":
                    replace(source, target)
                raise KeyboardInterrupt("stopped at the body replacement")

            with monkeypatch.context() as stop:
                stop.setattr(os, "replace", interrupt)
                with pytest.raises(KeyboardInterrupt, match="stopped at the body replacement"):
                    publish_keyed_file(path, other)
            assert read() == (json.loads(other) if form == "after-body-replace" else payload)
            assert not proved
            if form == "after-body-replace":
                staged.write_bytes(body)
                os.replace(staged, path)
                assert read() is None
            publish_keyed_file(path, body)
            assert read() == payload
        staged.write_bytes(other)
        os.replace(staged, path)
        now[0] = max(now[0], max(file_stamp(path)[-2:]) + 10**10)
        assert read() is None
        assert proved == ([json.loads(other)] if form == "canonical-named" else [])
    finally:
        facts.release_file_facts(workspace)


def _sealed_parquet(facts, target: Path) -> Path:
    staged = target.with_name(".part.partial")
    with file_facts.SealingOutput(staged) as output:
        pq.write_table(pa.table({"v": [1, 2]}), output, compression="zstd")
        sealed = output.seal()
    os.replace(staged, target)
    facts.record_sealed_file(target, sealed)
    return target


def _published_body(facts, target: Path) -> Path:
    from alphalattice.foundation.data_layer import root

    staged = target.with_name(".part.partial")
    root.publish_body(staged, target, sealed=file_facts.seal_bytes(staged, b"two"))
    return target


def _panel_manifest(facts, target: Path) -> Path:
    from alphalattice.foundation.data_layer.named_files import FolderFiles

    manifest = target.with_suffix(".json")
    FolderFiles(manifest.parent).write_sealed(manifest.name, b'{"chunks":[]}')
    return manifest


def _named(body: bytes) -> str:
    return "blake3:" + blake3(body).hexdigest()


# Each writer door, and the BLAKE3 hashes it takes of the bytes it writes: one per body; none
# reads a file it wrote back, staged or published.
_SEALED_WRITERS = {
    "a Parquet writer given the sink": (_sealed_parquet, 1),
    "a durable body": (_published_body, 1),
    "a panel manifest": (_panel_manifest, 1),
}


@pytest.mark.proves("workspace_runtime.a_writer_seals_what_it_writes")
@pytest.mark.parametrize("case", list(_SEALED_WRITERS), ids=list(_SEALED_WRITERS))
def test_a_writer_seals_the_bytes_it_writes_and_reads_none_back(
    tmp_path: Path, monkeypatch, case: str
) -> None:
    """Each writer hashes its body once as it writes it and reads no file back, staged or
    published; a read then takes the recorded digest without reading the file."""
    from alphalattice.control.workspace_runtime import verified_facts as facts

    write, hashers = _SEALED_WRITERS[case]
    made: list[bool] = []
    hasher = file_facts.integrity_blake3

    def counted_hasher(*args, **kwargs):
        made.append(True)
        return hasher(*args, **kwargs)

    workspace = tmp_path / "workspace"
    target = workspace / "store" / "part.parquet"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"one")
    now = [time_ns()]
    monkeypatch.setattr(facts, "wall_time", lambda: now[0] / 1e9)
    monkeypatch.setattr(facts, "wall_time_ns", lambda: now[0])
    # A unit test loads no Win32 library: the durable rename's sync is its owner's, not this case's.
    monkeypatch.setattr(facts, "replace_durably", os.replace)
    facts.keep_file_facts(workspace)
    try:
        monkeypatch.setattr(file_facts, "integrity_blake3", counted_hasher)
        reads: list[str] = []
        opened = Path.open

        class _Read:  # bytes read through a handle on a workspace file; a stamp reads none
            def __init__(self, handle) -> None:
                self._handle = handle

            def __getattr__(self, name: str):
                if name.startswith("read"):
                    reads.append(name)
                return getattr(self._handle, name)

            def __enter__(self):
                return self

            def __exit__(self, *exc) -> None:
                self._handle.close()

        def watched(path, mode="r", *args, **kwargs):
            handle = opened(path, mode, *args, **kwargs)
            inside = Path(path).parent.is_relative_to(target.parent)
            return _Read(handle) if inside and "r" in mode else handle

        monkeypatch.setattr(Path, "open", watched)
        written = write(facts, target)
        assert (len(made), reads) == (hashers, [])
        digest = _named(written.read_bytes())
        reads.clear()
        now[0] = max(now[0], max(file_stamp(written)[-2:]) + 10**10)  # past the racy tick
        assert facts.verified_file_digest(written) == digest
        assert reads == []  # the writer's record answers the read
        if case == "a lifecycle projection":
            previous = file_stamp(written)
            assert write(facts, target) == written
            assert file_stamp(written) == previous
            assert (len(made), reads) == (hashers, [])
            written.write_bytes(b"changed")
            assert write(facts, target) == written
            assert _named(written.read_bytes()) == digest
        if case == "a panel manifest":
            staged = target.parent / "private.json"
            alias = target.parent / "carried.json"
            payload = written.read_bytes()
            moved = file_facts.seal_bytes(staged, payload, digest)
            staged.replace(alias)
            journal = workspace / facts.FILE_TRUST
            previous = journal.read_bytes()
            assert facts.record_sealed_file(alias, moved, published=True, durable=False) == digest
            after = file_stamp(alias)
            now[0] = max(now[0], max(after[-2:]) + 10**10)
            reads.clear()
            assert facts.verified_file_digest(alias) == digest
            assert reads == []
            assert journal.read_bytes() == previous
            alias.write_bytes(b"other" + payload[5:])
            os.utime(alias, ns=(alias.stat().st_atime_ns, after[3]))
            assert facts.verified_file_digest(alias) != digest
    finally:
        facts.release_file_facts(workspace)


# Each sealing form a closed private file must still hold its writer's flushed stamp for; another
# writer's bytes under its name refuse the seal.
_SEAL_FORMS = {
    "bytes hashed as written": lambda path: file_facts.seal_bytes(path, b"two"),
    "bytes named by their digest": lambda path: file_facts.seal_bytes(path, b"two", _named(b"two")),
}


@pytest.mark.proves("workspace_runtime.a_writer_seals_what_it_writes")
@pytest.mark.parametrize("form", list(_SEAL_FORMS), ids=list(_SEAL_FORMS))
def test_a_seal_is_the_stamp_its_writers_flushed_handle_held(
    tmp_path: Path, monkeypatch, form: str
) -> None:
    """A seal carries the stamp its writer's own handle held once flushed, and refuses when the
    closed file no longer has it."""
    sealed = _SEAL_FORMS[form](tmp_path / "kept")
    assert sealed == file_facts.Sealed(_named(b"two"), file_stamp(tmp_path / "kept"))
    stamp = file_facts.file_stamp  # the closed file's time moved after its writer's flush
    monkeypatch.setattr(file_facts, "file_stamp", lambda p: (*stamp(p)[:3], 1, stamp(p)[4]))
    with pytest.raises(OSError, match="changed after its writer sealed it"):
        _SEAL_FORMS[form](tmp_path / "moved")


@pytest.mark.proves("workspace_runtime.a_writer_seals_what_it_writes")
def test_a_staged_file_named_after_its_write_is_synced_on_its_hashing_handle(
    tmp_path: Path, monkeypatch
) -> None:
    """A staged file its publisher did not write through a sink (a plugin's result) is hashed and
    synced off one open handle, and refused when it changes meanwhile."""
    staged = tmp_path / "result.json"
    staged.write_bytes(b"two")
    synced: list[int] = []
    hashed: list[int] = []
    digest = file_facts.whole_digest
    monkeypatch.setattr(file_facts.os, "fsync", synced.append)

    def counted(handle, *args):
        hashed.append(handle.fileno())
        return digest(handle, *args)

    monkeypatch.setattr(file_facts, "whole_digest", counted)
    assert file_facts.seal_file(staged).digest == _named(b"two")
    assert synced == hashed and len(synced) == 1


@pytest.mark.proves("workspace_runtime.a_writer_seals_what_it_writes")
def test_a_named_model_body_seals_the_bytes_one_verified_read_compared(
    tmp_path: Path, monkeypatch
) -> None:
    """A model body already named is compared and digested by one read through the verification
    center, and its seal joins that digest; other bytes under its name are refused."""
    from pydantic import BaseModel

    class _Plan(BaseModel):
        content_hash: str

    store = content_store.ContentAddressedStore(tmp_path / "store", uri_prefix="artifact://qa")
    value = _Plan(content_hash=_named(b"plan"))
    target = store.artifact_path(category="plans", content_hash=value.content_hash)
    target.parent.mkdir(parents=True)
    content = json.dumps(value.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    target.write_bytes(content.encode())
    reads: list[str] = []
    recorded: list[str] = []
    opened = Path.open

    def counted(path, mode="r", *args, **kwargs):
        if Path(path) == target and "r" in mode:
            reads.append(mode)
        return opened(path, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", counted)
    monkeypatch.setattr(
        content_store, "record_model_file_seal", lambda *args: recorded.append(args[-1])
    )
    store.publish_model(
        category="plans", value=value, identity_field="content_hash", record_seal=True
    )
    assert reads == ["rb"] and recorded == [_named(content.encode())]  # one read for both
    target.write_bytes(content.encode() + b" ")  # other bytes under the model's name
    with pytest.raises(content_store.ContentAddressedStoreError, match="identity_reused"):
        store.publish_model(
            category="plans", value=value, identity_field="content_hash", record_seal=True
        )


def _counted_published_body(facts, tmp_path: Path, monkeypatch) -> tuple[Path, list[bool]]:
    """Count every BLAKE3 hash of a body published in the current file scope."""
    hashed: list[bool] = []
    for name in ("integrity_blake3", "integrity_blake3_stream"):
        hasher = getattr(file_facts, name)
        monkeypatch.setattr(
            file_facts, name, lambda *a, h=hasher, **k: (hashed.append(True), h(*a, **k))[1]
        )
    return _published_body(facts, tmp_path / "body.bin"), hashed


@pytest.mark.proves("workspace_runtime.a_published_body_is_proved_once_per_scope")
def test_a_published_body_is_hashed_once_across_its_links_and_reads(
    tmp_path: Path, monkeypatch
) -> None:
    """A body sealed as it is written is hashed once across three links and subsequent reads."""
    from alphalattice.control.workspace_runtime import verified_facts as facts
    from alphalattice.foundation.data_layer import root

    facts.keep_file_facts(tmp_path)
    try:
        with facts.verified_file_scope(fresh=True):
            target, hashed = _counted_published_body(facts, tmp_path, monkeypatch)
            digest = facts.verified_file_digest(target)
            for name in ("a", "b", "c"):
                link = tmp_path / name / target.name
                root.link_body(target, link, verify=lambda p: facts.verified_file_digest(p))
                assert facts.verified_file_digest(link) == digest
            assert facts.verified_file_digest(target) == digest
            assert len(hashed) == 1  # its writer's, as it wrote the bytes

            refused = tmp_path / "alias" / target.name
            expected = target.read_bytes()
            lstat = Path.lstat

            def staged_alias(path: Path) -> os.stat_result:
                entry = lstat(path)
                if path.parent == refused.parent and path.name.endswith(".partial"):
                    # An open sees the source's bytes; the directory entry is an alias.
                    return os.stat_result((S_IFLNK, *entry[1:]))
                return entry

            with monkeypatch.context() as staged:
                staged.setattr(Path, "lstat", staged_alias)
                assert not root.link_body(
                    target,
                    refused,
                    equal_to=expected,
                    equal_to_digest=digest,
                    reuse_only=True,
                )
                assert not refused.exists()
                assert root.link_body(target, refused, equal_to=expected, equal_to_digest=digest)
                assert refused.read_bytes() == expected
                assert not refused.samefile(target)
    finally:
        facts.release_file_facts(tmp_path)


@pytest.mark.proves("workspace_runtime.a_published_body_is_proved_once_per_scope")
def test_a_published_body_edited_in_place_is_proved_cold(tmp_path: Path, monkeypatch) -> None:
    """An in-place edit that moves a published body's modification time is hashed again, and the
    digest read is that of its new bytes."""
    from alphalattice.control.workspace_runtime import verified_facts as facts

    facts.keep_file_facts(tmp_path)
    try:
        with facts.verified_file_scope(fresh=True):
            target, hashed = _counted_published_body(facts, tmp_path, monkeypatch)
            stat = target.stat()
            with target.open("r+b") as handle:  # same size, another byte
                handle.write(b"Q")
            os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
            assert facts.verified_file_digest(target) == _named(target.read_bytes())
            assert len(hashed) == 2
    finally:
        facts.release_file_facts(tmp_path)


@pytest.mark.proves("workspace_runtime.a_runs_tasks_share_the_centers_proofs")
def test_a_runs_tasks_share_the_centers_proofs_until_a_file_moves(
    tmp_path: Path, monkeypatch
) -> None:
    """A run's next Task neither proves a published body nor loads a model again until its file
    moves, and full proof loads every model (1125-L-9, 1129-L-18)."""
    from pydantic import BaseModel, ConfigDict

    from alphalattice.control.workspace_runtime import verified_facts as facts

    class _Plan(BaseModel):
        model_config = ConfigDict(frozen=True)
        content_hash: str

    loaded: list[object] = []  # each body the store reads and validates, never a cache entry
    validate = _Plan.model_validate_json
    monkeypatch.setattr(
        _Plan, "model_validate_json", lambda b, **k: (loaded.append(b), validate(b, **k))[1]
    )

    facts.keep_file_facts(tmp_path)
    run = facts.VerifiedRun()
    try:
        with facts.verified_file_scope(fresh=True, run=run):  # the first Task writes and reads
            target, hashed = _counted_published_body(facts, tmp_path, monkeypatch)
            digest = facts.verified_file_digest(target)
        with facts.verified_file_scope(fresh=True, run=run):  # the run's next Task
            assert facts.verified_file_digest(target) == digest
        assert len(hashed) == 1  # its writer's alone
        stat = target.stat()
        with target.open("r+b") as handle:  # same size, another byte, a later time
            handle.write(b"Q")
        os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
        with facts.verified_file_scope(fresh=True, run=run):
            assert facts.verified_file_digest(target) == _named(target.read_bytes())
        assert len(hashed) == 2
        plain = tmp_path / "plain.bin"
        plain.write_bytes(b"unsettled")  # written now: its stamp is inside the racy tick
        for _ in range(2):
            with facts.verified_file_scope(fresh=True, run=run):
                facts.verified_file_digest(plain)
        assert len(hashed) == 4
        store = content_store.ContentAddressedStore(tmp_path / "store", uri_prefix="artifact://qa")
        plan = _Plan(content_hash=_named(b"plan"))
        store.publish_model(category="plans", value=plan, identity_field="content_hash")
        model_file = store.artifact_path(category="plans", content_hash=plan.content_hash)
        other_name = tmp_path / "elsewhere.json"  # the same file under another path
        os.link(model_file, other_name)  # before any read: a new link moves the change clock
        read = lambda: store.load_model(
            category="plans",
            content_hash=plan.content_hash,
            model=_Plan,
            identity_field="content_hash",
        )
        for _ in range(2):  # two Tasks, each reading it twice: one load
            with facts.verified_file_scope(fresh=True, run=run):
                assert read() == plan and read() is read()
        with facts.verified_file_scope(fresh=True, models_of=run):  # the session's request
            assert read() == plan
        run.close()  # the session lends its writer, then takes it back
        with facts.verified_file_scope(fresh=True, run=run):
            assert read() == plan
            key = (plan.content_hash, _Plan, "content_hash", False)
            assert facts.run_model(other_name, key, lambda: None, shared=bool) == plan
        assert len(loaded) == 1
        stat, sealed = model_file.stat(), model_file.read_bytes()
        digit = b"1" if sealed[-3:-2] == b"0" else b"0"  # the hash's last digit, before '"}'
        model_file.write_bytes(sealed[:-3] + digit + sealed[-2:])  # tampered in place, same size
        os.utime(model_file, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))  # a later time
        with facts.verified_file_scope(fresh=True, run=run):
            # the same file at its name, its stamp moved: an ordinary read checks the current
            # bytes and refuses them, and so does full proof
            def refused():
                return pytest.raises(content_store.ContentAddressedStoreError, match="tampered")

            with refused():
                read()
            with refused(), facts.full_content_proof():
                read()
        assert len(loaded) == 3  # each read checked the rewritten body
        model_file.unlink()
        model_file.write_bytes(sealed)  # another file at the name
        with facts.verified_file_scope(fresh=True, run=run):
            assert read() == plan
        assert len(loaded) == 4  # the replacement is read and validated
    finally:
        run.close()
        facts.release_file_facts(tmp_path)


@pytest.mark.proves("workspace_runtime.a_runs_tasks_share_the_centers_proofs")
def test_a_model_a_source_value_reads_is_read_again_once_its_stamp_moves(tmp_path: Path) -> None:
    """tamper: a model a source value's builder reads is kept by its file and change stamp, so
    the same file rewritten in place, its stamp moved, is read again and refused by name."""
    from pydantic import BaseModel, ConfigDict

    class _Plan(BaseModel):
        model_config = ConfigDict(frozen=True)
        content_hash: str

    store = content_store.ContentAddressedStore(tmp_path / "store", uri_prefix="artifact://qa")
    plan = _Plan(content_hash="blake3:" + blake3(b"plan").hexdigest())
    store.publish_model(category="plans", value=plan, identity_field="content_hash")
    target = store.artifact_path(category="plans", content_hash=plan.content_hash)
    outer = tmp_path / "outer.bin"  # the source the enclosing value declares
    outer.write_bytes(b"outer")
    model = {"category": "plans", "content_hash": plan.content_hash, "model": _Plan}

    def read(step: int) -> object:  # a new outer key each time: its builder always runs
        with content_store.verified_model_read_scope():
            build = lambda: store.load_model(**model, identity_field="content_hash")
            return content_store.verified_source_value(("nested", step), (outer,), build, nbytes=64)

    assert read(1) == plan
    stat, sealed = target.stat(), target.read_bytes()
    digit = b"1" if sealed[-3:-2] == b"0" else b"0"  # the hash's last digit, before '"}'
    target.write_bytes(sealed[:-3] + digit + sealed[-2:])  # tampered in place, same size
    os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))  # a later time
    with pytest.raises(content_store.ContentAddressedStoreError, match="tampered"):
        read(2)


def _request_value(built: list[str], stamp: str) -> tuple[str, str]:
    """A settled decode under its stamp, request-only, counting each build."""
    build = lambda: built.append(stamp) or ("decoded", stamp)
    return content_store.verified_request_value(
        ("request", stamp), build, nbytes=8, _request_only=True
    )


@pytest.mark.proves("workspace_runtime.a_request_only_value_ends_with_its_request")
def test_a_request_only_value_is_built_again_in_the_next_request():
    """requirement: a request-only decode is built once in its request and again in the next,
    so no decode outlives the request that read it."""
    built: list[str] = []
    with content_store.verified_array_read_scope():
        first = _request_value(built, "a")
        assert _request_value(built, "a") is first
    with content_store.verified_array_read_scope():  # the build's next Task
        assert _request_value(built, "a") is not first
    assert built == ["a", "a"]


@pytest.mark.proves("workspace_runtime.a_request_only_value_ends_with_its_request")
def test_a_request_only_value_inside_a_source_build_is_built_once_with_its_checks(
    tmp_path, monkeypatch
):
    """requirement: inside a source build a request-only decode is its request's, so the build
    and its source checks, run on the check pool, build it once."""
    monkeypatch.setattr(content_store, "worker_width", lambda _: 2)
    (tmp_path / "sealed.bin").write_bytes(b"sealed")
    built: list[str] = []
    read: list[tuple[str, str]] = []

    def source() -> None:
        read.append(_request_value(built, "a"))
        content_store.verify_source_checks((lambda: read.append(_request_value(built, "a")),) * 2)

    with content_store.verified_array_read_scope():
        content_store.verified_source_value(("s",), (tmp_path / "sealed.bin",), source, nbytes=0)
    assert built == ["a"] and len(read) == 3 and all(value is read[0] for value in read)


@pytest.mark.proves("workspace_runtime.a_request_cache_stays_within_its_bytes")
def test_byte_bounds_rebuild_rejected_and_evicted_values():
    """A rejected size is never cached and an evicted value builds once on its next use."""
    builds: Counter[str] = Counter()
    limit = 512 * 1024 * 1024

    def read(name, size):
        def build():
            builds[name] += 1
            return (name,)

        return content_store.verified_request_value(("byte-bound", name), build, nbytes=size)

    with content_store.verified_array_read_scope():
        for _ in range(2):
            assert read("rejected", limit + 1) == ("rejected",)
        assert read("evicted", limit) == read("evicted", limit) == ("evicted",)
        assert read("replacement", limit) == ("replacement",)
    with content_store.verified_array_read_scope():
        assert read("evicted", limit) == read("evicted", limit) == ("evicted",)
    assert builds == {"rejected": 2, "evicted": 2, "replacement": 1}, (
        f"COUNT STOP op=bounded_builder observed={dict(builds)} budget=2/2/1 "
        "fixture=512MiB-metadata wayon=reduce-work"
    )
