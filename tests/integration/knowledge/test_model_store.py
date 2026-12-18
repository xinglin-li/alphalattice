"""The application model store installs a pack whole or not at all.

A pack is staged file by file, each verified against its pinned hash as it
arrives, and renamed into place only when the whole closure is present and
nothing else is; a cancelled, failed or tampered install is never a partly
installed pack a recipe could be bound to -- what it staged is kept and the
next install continues it, a byte range at a time. A recipe is bound into a
workspace only from installed, verified packs, as links to the store's one
physical copy; the store's location is the user's, never Git.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path

import pytest

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.capabilities.knowledge import model_store
from alphalattice.capabilities.knowledge.hybrid_contracts import RECIPE_QWEN3_GPU
from alphalattice.control.workspace_runtime import verified_facts


def _pack(
    tmp_path: Path, files: dict[str, bytes], name: str = "test-pack"
) -> model_store.PackDefinition:
    manifest = tuple(
        sorted((file, hashlib.sha256(payload).hexdigest()) for file, payload in files.items())
    )
    source = tmp_path / "source" if name == "test-pack" else tmp_path / f"source-{name}"
    for file, payload in files.items():
        path = source / file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
    return model_store.PackDefinition(
        name, f"tests/{name}", "0" * 40, manifest, "MIT", "ONNX_CPU", 42
    )


def test_a_pack_is_installed_whole_or_not_at_all(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(verified_facts, "wall_time_ns", lambda: time.time_ns() + 10**10)
    store = tmp_path / "store"
    pack = _pack(tmp_path, {"onnx/model.onnx": b"graph", "tokenizer.json": b"{}"})
    assert model_store.pack_status(store, pack).status == model_store.PACK_ABSENT
    seen: list[tuple[str, int, int]] = []
    hashed: list[Path] = []
    open_path = Path.open
    digest = model_store.integrity_sha256_model_release

    def watch(handle):
        path = Path(handle.name)
        if path.is_relative_to(store):
            hashed.append(path)
        return digest(handle)

    monkeypatch.setattr(model_store, "integrity_sha256_model_release", watch)
    local = model_store.local_directory_fetcher(tmp_path / "source")
    overlapped: list[str] = []

    def fetch(pack: model_store.PackDefinition, name: str, staging: Path) -> Path:
        if not overlapped:  # a second writer while this one stages: refused, writing nothing
            with pytest.raises(model_store.ModelStoreError) as refused:
                model_store.install_pack(store, pack, lambda *_: pytest.fail("must not fetch"))
            overlapped.append(str(refused.value))
        return local(pack, name, staging)

    status = model_store.install_pack(
        store,
        pack,
        fetch,
        progress=lambda name, index, total: seen.append((name, index, total)),
    )
    assert overlapped == ["model_store.install_in_progress"]
    assert status.status == model_store.PACK_INSTALLED
    assert [path.relative_to(status.directory.parent).as_posix() for path in hashed] == [
        f".staging-{pack.revision_directory}/{name}" for name, _ in pack.files
    ], "fresh pack files must be hashed once in staging"
    assert seen == [("onnx/model.onnx", 1, 2), ("tokenizer.json", 2, 2)]
    assert sorted(p.name for p in status.directory.rglob("*") if p.is_file()) == [
        "model.onnx",
        "tokenizer.json",
    ]
    # Installed again: neither fetch nor hash its pinned bytes again.
    hashed.clear()
    physical = status.directory.resolve()
    again = model_store.install_pack(
        store, pack, lambda *_args: (_ for _ in ()).throw(AssertionError("must not fetch"))
    )
    assert again.status == model_store.PACK_INSTALLED
    assert hashed == []

    fresh = spawn.run(
        [
            sys.executable,
            "-B",
            "-c",
            """
import json
import sys
import time
from pathlib import Path
from alphalattice.capabilities.knowledge import model_store
from alphalattice.control.workspace_runtime import verified_facts

verified_facts.wall_time_ns = lambda: time.time_ns() + 10**10
pack = model_store.PackDefinition(**json.loads(sys.argv[2]))
def unexpected_read(handle):
    raise AssertionError(f"reopened a pinned file for hashing: {handle.name}")
model_store.integrity_sha256_model_release = unexpected_read
assert model_store.pack_status(Path(sys.argv[1]), pack).status == model_store.PACK_INSTALLED
""",
            str(store),
            json.dumps(asdict(pack)),
        ],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        timeout=20,
    )
    assert fresh.returncode == 0, fresh.stderr
    assert model_store.verify_directory(physical, pack, reuse_installed=False) is None
    assert hashed == [physical / name for name, _ in pack.files]
    hashed.clear()

    # A file read earlier in this verification changes before the last file is hashed.
    graph = physical / "onnx" / "model.onnx"
    tokenizer = physical / "tokenizer.json"
    stat = tokenizer.stat()
    os.utime(tokenizer, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))

    def change_during_read(handle):
        if Path(handle.name) == tokenizer:
            with open_path(graph, "wb") as changed_graph:
                changed_graph.write(b"replaced graph")
        return watch(handle)

    with monkeypatch.context() as changed:
        changed.setattr(model_store, "integrity_sha256_model_release", change_during_read)
        unstable = model_store.pack_status(store, pack)
    assert unstable.status == model_store.PACK_TAMPERED
    assert unstable.detail == "pack changed during verification"
    assert hashed == [tokenizer]
    graph.write_bytes(b"graph")

    # Tampering after the install is seen, and named.
    (status.directory / "tokenizer.json").write_bytes(b'{"model_max_length": 16}')
    tampered = model_store.pack_status(store, pack)
    assert tampered.status == model_store.PACK_TAMPERED
    assert tampered.detail == "hash differs for tokenizer.json"
    (status.directory / "notes.txt").write_bytes(b"x")
    (status.directory / "tokenizer.json").write_bytes(b"{}")
    assert model_store.pack_status(store, pack).detail == "unadmitted file notes.txt"

    rename = Path.rename

    def replace_on_promotion(staging, final):
        promoted = rename(staging, final)
        pinned = promoted / "tokenizer.json"
        stamp = pinned.stat()
        replacement = promoted / "replacement"
        replacement.write_bytes(pinned.read_bytes())
        os.utime(replacement, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        replacement.replace(pinned)
        return promoted

    with monkeypatch.context() as replaced:
        replaced.setattr(Path, "rename", replace_on_promotion)
        with pytest.raises(model_store.ModelStoreError, match=r"promotion: tokenizer\.json"):
            model_store.install_pack(
                tmp_path / "replaced-store",
                pack,
                model_store.local_directory_fetcher(tmp_path / "source"),
            )
    refused = model_store.pack_status(tmp_path / "replaced-store", pack)
    assert refused.status == model_store.PACK_STAGED, "a refused promotion must return to staging"
    assert not refused.directory.exists()
    resumed = model_store.install_pack(
        tmp_path / "replaced-store", pack, lambda *_args: pytest.fail("must reuse staged files")
    )
    assert resumed.status == model_store.PACK_INSTALLED


def test_an_interrupted_install_is_continued_and_a_bad_file_is_refused(tmp_path: Path) -> None:
    """An interrupted install is continued and a bad file is refused."""

    store = tmp_path / "store"
    pack = _pack(tmp_path, {"onnx/model.onnx": b"graph", "tokenizer.json": b"{}"})
    fetch = model_store.local_directory_fetcher(tmp_path / "source")
    with pytest.raises(model_store.ModelStoreError, match="install_cancelled"):
        model_store.install_pack(store, pack, fetch, cancelled=lambda: True)
    assert model_store.pack_status(store, pack).status == model_store.PACK_STAGED

    (tmp_path / "source" / "tokenizer.json").write_bytes(b"other bytes")
    with pytest.raises(model_store.ModelStoreError, match=r"file_identity_invalid:tokenizer\.json"):
        model_store.install_pack(store, pack, fetch)
    staged = model_store.pack_status(store, pack)
    assert staged.status == model_store.PACK_STAGED
    assert staged.detail is not None and "installing again continues it" in staged.detail
    staging = store / pack.directory_name / f".staging-{pack.revision}"
    assert sorted(p.name for p in staging.rglob("*") if p.is_file()) == ["model.onnx"]

    (tmp_path / "source" / "tokenizer.json").write_bytes(b"{}")
    (staging / "notes.txt").write_bytes(b"not the pack's")
    fetched: list[str] = []

    def counting(value: model_store.PackDefinition, name: str, directory: Path) -> Path:
        fetched.append(name)
        return fetch(value, name, directory)

    status = model_store.install_pack(store, pack, counting)
    assert status.status == model_store.PACK_INSTALLED
    assert fetched == ["tokenizer.json"], "the verified staged file was kept, not fetched again"

    missing = _pack(tmp_path / "other", {"model.bin": b"weights"})
    (tmp_path / "other" / "source" / "model.bin").unlink()
    with pytest.raises(model_store.ModelStoreError, match="import_source_missing"):
        model_store.install_pack(
            tmp_path / "store-missing",
            missing,
            model_store.local_directory_fetcher(tmp_path / "other" / "source"),
        )
    assert (
        model_store.pack_status(tmp_path / "store-missing", missing).status
        == model_store.PACK_STAGED
    )


@pytest.mark.proves("egress.outbound_checks_each_destination")
@pytest.mark.parametrize(
    "case",
    [
        None,
        ("huggingface.co", None, False, None, ["huggingface.co"]),
        ("huggingface.co", "/resolved", False, None, ["huggingface.co", "huggingface.co"]),
        ("other.invalid", None, False, "egress.host_not_allowed", []),
        (
            "huggingface.co",
            "https://other.invalid/resolved",
            False,
            "egress.host_not_allowed",
            ["huggingface.co"],
        ),
        ("huggingface.co", None, True, "egress.network_disabled", []),
        (
            "huggingface.co",
            "https://us.aws.cdn.hf.co/xet-bridge-us/model",
            False,
            None,
            ["huggingface.co", "us.aws.cdn.hf.co"],
        ),
        (
            "huggingface.co",
            "https://evilhf.co/model",
            False,
            "egress.host_not_allowed",
            ["huggingface.co"],
        ),
        (
            "huggingface.co",
            "https://hf.co.other.invalid/model",
            False,
            "egress.host_not_allowed",
            ["huggingface.co"],
        ),
    ],
    ids=[
        "resume",
        "allowed",
        "same-host-redirect",
        "off-list",
        "off-list-redirect",
        "disabled",
        "hub-cdn-redirect",
        "lookalike-redirect",
        "spoofed-suffix-redirect",
    ],
)
def test_a_broken_download_continues_from_its_last_byte(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: tuple[str, str | None, bool, str | None, list[str]] | None,
) -> None:
    """An admitted download can resume; each new destination must be admitted."""
    if case is not None:
        _check_egress_destination(monkeypatch, *case)
        return
    monkeypatch.setenv("ALPHALATTICE_NETWORK_DISABLED", "0")

    import httpx

    monkeypatch.setattr(model_store, "pause", lambda _seconds: None)
    payload = bytes(range(256)) * 64
    pack = model_store.PackDefinition(
        "test-pack",
        "tests/test-pack",
        "1" * 40,
        (("onnx/model.onnx", hashlib.sha256(payload).hexdigest()),),
        "MIT",
        "ONNX_CPU",
        len(payload),
    )
    ranges: list[str | None] = []
    breaks = {"left": 1}

    class _Broken(httpx.SyncByteStream):
        def __init__(self, body: bytes) -> None:
            self.body = body

        def __iter__(self):  # type: ignore[no-untyped-def]
            yield self.body[: len(self.body) // 3]
            raise httpx.ReadError("the line dropped")

    def serve(request: httpx.Request) -> httpx.Response:
        assert request.url.path == f"/tests/test-pack/resolve/{'1' * 40}/onnx/model.onnx"
        wanted = request.headers.get("range")
        ranges.append(wanted)
        start = int(wanted.split("=")[1].rstrip("-")) if wanted else 0
        body = payload[start:]
        headers = {"content-length": str(len(body))}
        if start:
            headers["content-range"] = f"bytes {start}-{len(payload) - 1}/{len(payload)}"
        if breaks["left"]:
            breaks["left"] -= 1
            return httpx.Response(206 if start else 200, headers=headers, stream=_Broken(body))
        return httpx.Response(206 if start else 200, headers=headers, content=body)

    received: list[tuple[str, int, int | None]] = []
    fetch = model_store.hub_fetcher(
        received=lambda *value: received.append(value), transport=httpx.MockTransport(serve)
    )
    status = model_store.install_pack(tmp_path / "store", pack, fetch)
    assert status.status == model_store.PACK_INSTALLED
    third = len(payload) // 3
    assert ranges == [None, f"bytes={third}-"], "the second request asked only for the rest"
    assert received[-1] == ("onnx/model.onnx", len(payload), len(payload))
    assert all(total == len(payload) for _name, _done, total in received)

    # A partial left by an earlier install is continued by the next one.
    other = tmp_path / "later"
    staging = other / pack.directory_name / f".staging-{pack.revision}" / "onnx"
    staging.mkdir(parents=True)
    (staging / "model.onnx.part").write_bytes(payload[:1000])
    ranges.clear()
    model_store.install_pack(other, pack, fetch)
    assert ranges == ["bytes=1000-"]
    assert model_store.pack_status(other, pack).status == model_store.PACK_INSTALLED


def _check_egress_destination(
    monkeypatch: pytest.MonkeyPatch,
    entry: str,
    redirect: str | None,
    offline: bool,
    refusal: str | None,
    visited: list[str],
) -> None:
    """Use the HTTP transport seam to observe which requests reach the wire."""
    import httpx

    from alphalattice.kernel.egress import EgressRefusal, HttpEgress, HttpSource

    monkeypatch.setenv("ALPHALATTICE_NETWORK_DISABLED", "1" if offline else "0")
    sent: list[str] = []

    def serve(request: httpx.Request) -> httpx.Response:
        sent.append(request.url.host)
        assert request.extensions["timeout"] == {
            "connect": 30.0,
            "read": 60.0,
            "write": 60.0,
            "pool": 60.0,
        }
        if redirect is not None and request.url.path == "/model":
            return httpx.Response(302, headers={"location": redirect})
        return httpx.Response(200, content=b"pinned pack bytes")

    with HttpEgress(HttpSource.MODEL_HUB, transport=httpx.MockTransport(serve)) as egress:
        url = f"https://{entry}/model"
        if refusal is None:
            assert egress.get(url).content == b"pinned pack bytes"
        else:
            with pytest.raises(EgressRefusal) as caught:
                egress.get(url)
            assert caught.value.failure_code == refusal
    assert sent == visited


def test_a_recipe_binds_only_from_installed_verified_packs(tmp_path: Path) -> None:
    store = tmp_path / "store"
    with pytest.raises(
        model_store.ModelStoreError, match=r"pack_not_installed:qwen3-embedding-0\.6b:ABSENT"
    ):
        model_store.bind_recipe(store, RECIPE_QWEN3_GPU, tmp_path / "workspace" / "semantic-model")
    with pytest.raises(model_store.ModelStoreError, match="recipe_unsupported"):
        model_store.bind_recipe(store, "hybrid-v9-free-pairing", tmp_path / "workspace" / "x")
    readiness = model_store.recipe_readiness(store, RECIPE_QWEN3_GPU)
    assert readiness["ready"] is False and readiness["device"] == "gpu"
    assert readiness["encoder"]["status"] == model_store.PACK_ABSENT  # type: ignore[index]


def test_the_store_root_is_the_users(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The variable, else the store packs were last installed into, else the platform's; the
    Evidence setup says where it reads them and what a download takes."""
    from alphalattice.control.product_host.composition.evidence_source_ways import (
        evidence_setup,
    )

    # A sandboxed agent session cannot write the user's home: here it is a file, not a folder.
    (tmp_path / "home").write_text("", encoding="utf-8")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "home"))
    monkeypatch.setenv("ALPHALATTICE_DATA_ROOT", str(tmp_path / "data-root"))
    monkeypatch.setenv("ALPHALATTICE_MODEL_STORE", str(tmp_path / "elsewhere"))
    assert model_store.default_store_root() == tmp_path / "elsewhere"
    monkeypatch.delenv("ALPHALATTICE_MODEL_STORE")
    for name in ("LOCALAPPDATA", "XDG_DATA_HOME"):
        monkeypatch.setenv(name, str(tmp_path / "data"))
    root = model_store.default_store_root()
    assert "AlphaLattice" in str(root) or "alphalattice" in str(root)
    assert os.name != "nt" or root.parts[-2:] == ("AlphaLattice", "models")
    chosen = tmp_path / "tools" / "models"
    chosen.mkdir(parents=True)
    model_store.remember_store(chosen)
    pointer = tmp_path / "data-root" / model_store.MODEL_STORE_POINTER
    assert json.loads(pointer.read_text("utf-8")) == {"store": str(chosen.resolve())}
    assert model_store.default_store_root() == chosen.resolve()
    pack = evidence_setup(tmp_path / "workspace")["pack"]
    assert pack["store"] == str(chosen.resolve()) and pack["present"] is False  # type: ignore[index]
    assert pack["download_bytes"] > 0  # type: ignore[index,operator]
    root.mkdir(parents=True, exist_ok=True)
    model_store.remember_store(root)
    assert model_store.default_store_root() == root

    # The package's redirected AppData and the ordinary Host see different platform roots,
    # and share the data root they serve.
    redirected = tmp_path / "package" / "LocalCache" / "Local" / "AlphaLattice" / "models"
    redirected.mkdir(parents=True)
    for name in ("LOCALAPPDATA", "XDG_DATA_HOME"):
        monkeypatch.setenv(name, str(tmp_path / "package" / "LocalCache" / "Local"))
    legacy_pointer = root / model_store.STORE_POINTER
    legacy_pointer.write_text(json.dumps({"store": str(chosen)}), encoding="utf-8")
    before = legacy_pointer.read_bytes()
    model_store.remember_store(redirected)
    for name in ("LOCALAPPDATA", "XDG_DATA_HOME"):
        monkeypatch.setenv(name, str(tmp_path / "data"))
    assert model_store.default_store_root() == redirected.resolve()
    assert legacy_pointer.read_bytes() == before
    # A packaged process sees the ordinary logical name, but its handle resolves
    # to the private physical store. The ordinary Host reads that physical name.
    resolve = Path.resolve
    with monkeypatch.context() as patch:
        patch.setattr(
            Path,
            "resolve",
            lambda path, *a, **kw: redirected if path == root else resolve(path, *a, **kw),
        )
        model_store.remember_store(root)
    assert model_store.default_store_root() == redirected.resolve()
    monkeypatch.setenv("ALPHALATTICE_MODEL_STORE", str(chosen))
    assert model_store.default_store_root() == chosen
    monkeypatch.delenv("ALPHALATTICE_MODEL_STORE")
    for invalid in ("{", json.dumps({"store": "relative"})):
        pointer.write_text(invalid, encoding="utf-8")
        with pytest.raises(model_store.ModelStoreError, match="pointer_unreadable"):
            model_store.default_store_root()

    # The home pointer an earlier version wrote is still read while the data root holds none.
    pointer.unlink()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "legacy-home"))
    home_pointer = Path.home() / ".alphalattice" / model_store.MODEL_STORE_POINTER
    home_pointer.parent.mkdir(parents=True)
    home_pointer.write_text(json.dumps({"store": str(redirected)}), encoding="utf-8")
    assert model_store.default_store_root() == redirected
    # A data-root pointer this process cannot read is refused by its path, never passed over for
    # the home pointer; on Python 3.14 an access error makes the path read as absent to exists().
    pointer.write_text("{}", encoding="utf-8")
    read, exists = Path.read_text, Path.exists
    with monkeypatch.context() as patch:

        def denied(path: Path, *args: object, **kwargs: object) -> str:
            if path == pointer:
                raise PermissionError(13, "Access is denied", str(path))
            return read(path, *args, **kwargs)

        patch.setattr(Path, "read_text", denied)
        patch.setattr(Path, "exists", lambda path, **kw: path != pointer and exists(path, **kw))
        with pytest.raises(
            model_store.ModelStoreError, match=re.escape(f"pointer_unreadable:{pointer}")
        ):
            model_store.default_store_root()
    pointer.unlink()
    home_pointer.unlink()

    # An existing legacy pointer remains readable when no new pointer was written.
    root.mkdir(parents=True, exist_ok=True)
    (root / model_store.STORE_POINTER).write_text(json.dumps({"store": str(chosen)}))
    assert model_store.default_store_root() == chosen
    assert (root / model_store.STORE_POINTER).exists()


def test_a_retained_copy_is_linked_to_the_store_only_when_it_holds_the_packs_bytes(
    tmp_path: Path,
) -> None:
    """A retained copy links to the store only when it holds the pack's exact bytes."""

    encoder_files = {"onnx/model.onnx": b"encoder graph", "sentencepiece.bpe.model": b"spm"}
    reranker_files = {"config.json": b"{}", "onnx/model.onnx": b"reranker graph"}
    encoder = _pack(tmp_path, encoder_files, "encoder")
    reranker = _pack(tmp_path, reranker_files, "reranker")
    store = tmp_path / "store"
    for pack, name in ((encoder, "encoder"), (reranker, "reranker")):
        fetcher = model_store.local_directory_fetcher(tmp_path / f"source-{name}")
        assert model_store.install_pack(store, pack, fetcher).status == model_store.PACK_INSTALLED

    def copy(root: Path, *, differ: bool = False) -> Path:
        for file, payload in encoder_files.items():
            (root / file).parent.mkdir(parents=True, exist_ok=True)
            (root / file).write_bytes(payload + (b"!" if differ else b""))
        for file, payload in reranker_files.items():
            (root / "reranker" / file).parent.mkdir(parents=True, exist_ok=True)
            (root / "reranker" / file).write_bytes(payload)
        (root / ".cache" / "note").parent.mkdir(parents=True)
        (root / ".cache" / "note").write_bytes(b"download metadata")
        return root

    root = copy(tmp_path / "workspace" / "semantic-model")
    installed = model_store.pack_directory(store, encoder) / "sentencepiece.bpe.model"
    loose = root / "sentencepiece.bpe.model"
    assert not loose.samefile(installed)
    assert model_store.retained_copy(root)
    released = model_store.relink_retained_copy(store, root, packs=(encoder, reranker))
    assert released == sum(map(len, (*encoder_files.values(), *reranker_files.values()))) + 17
    assert not model_store.retained_copy(root)
    assert (root / "onnx" / "model.onnx").read_bytes() == b"encoder graph"
    assert (root / "reranker" / "onnx" / "model.onnx").read_bytes() == b"reranker graph"
    assert (root / "sentencepiece.bpe.model").read_bytes() == b"spm"
    assert loose.samefile(installed), "the retained loose file duplicated its installed body"
    assert not (root / ".cache").exists()
    assert model_store.pack_status(store, encoder).status == model_store.PACK_INSTALLED
    assert model_store.relink_retained_copy(store, root, packs=(encoder, reranker)) == 0

    # The former binder linked both directories and left a loose encoder file.
    loose.unlink()
    loose.write_bytes(b"bad")
    metadata = root / "metadata"
    metadata.write_bytes(b"keep")
    assert model_store.retained_copy(root)
    assert model_store.retained_copy_bytes(root) == len(b"spm")
    with pytest.raises(
        model_store.ModelStoreError,
        match=r"retained_copy_differs:encoder:sentencepiece\.bpe\.model",
    ):
        model_store.relink_retained_copy(store, root, packs=(encoder, reranker))
    assert loose.read_bytes() == b"bad" and not loose.samefile(installed)
    loose.write_bytes(b"spm")
    assert model_store.relink_retained_copy(store, root, packs=(encoder, reranker)) == len(b"spm")
    assert loose.samefile(installed)
    assert (root / "onnx").samefile(installed.parent / "onnx")
    assert (root / "reranker").samefile(model_store.pack_directory(store, reranker))
    assert metadata.read_bytes() == b"keep"
    assert not model_store.retained_copy(root)
    assert model_store.relink_retained_copy(store, root, packs=(encoder, reranker)) == 0

    differing = copy(tmp_path / "other" / "semantic-model", differ=True)
    with pytest.raises(model_store.ModelStoreError, match="retained_copy_differs:encoder"):
        model_store.relink_retained_copy(store, differing, packs=(encoder, reranker))
    assert model_store.retained_copy(differing)

    # Cut short between the two renames: the copy retired, the layout staged, no root.
    cut = copy(tmp_path / "cut" / "semantic-model")
    staging = cut.with_name("semantic-model.relinking")
    model_store.bind_retained_recipe(store, staging, packs=(encoder, reranker))
    cut.rename(cut.with_name("semantic-model.retired"))
    assert model_store.relink_retained_copy(store, cut, packs=(encoder, reranker)) > 0
    assert (cut / "onnx" / "model.onnx").read_bytes() == b"encoder graph"
    assert not cut.with_name("semantic-model.retired").exists() and not staging.exists()
