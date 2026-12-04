import json
import os
from concurrent.futures import Future
from pathlib import Path
from time import time_ns

import pytest

from alphalattice.control.workspace_runtime import content_store
from alphalattice.kernel.identity import (
    blake3_filename,
    blake3_from_filename,
    canonical_hash,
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
def test_a_full_proof_keeps_what_it_built_within_the_request_bound(tmp_path):
    """A full proof keeps the values it built to the same byte bound as a request, least recently
    read first out, and builds an evicted one again from its bytes, never from a value kept
    outside it: a proof over a whole evidence tree kept every array it read (5.6 GiB)."""
    charge = content_store._VERIFIED_ARRAY_CACHE_LIMIT_BYTES // 2
    built: list[str] = []
    sealed = tmp_path / "source"
    sealed.write_bytes(b"b" * 6)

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
    assert built == ["a", "b", "c", "b", "a"]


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
