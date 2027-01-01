"""Keep pinned model packs outside Git and research workspaces.

The application model store: where retrieval packs are installed, verified
and bound into a workspace, outside Git and outside every workspace.

One directory per pack and revision (`<owner>--<repo>/<revision>/`), holding
exactly the files the pack's loader consumes. A pack is installed only once
every file is present with its pinned hash and nothing else is in the
directory; it is staged under a sibling `.staging-<revision>` directory
first and renamed into place last, so an interrupted install is never an
installed pack -- and what it staged is kept, so the next install continues
it instead of fetching 541 MB again. A recipe is bound into a workspace as a small directory of
links (`encoder`, `reranker`; NTFS junctions on Windows, symlinks elsewhere)
pointing at the store's packs, so one physical copy serves every workspace
and the workspace manifest still names a confined path.

The store's location is the user's: `ALPHALATTICE_MODEL_STORE`, else the store
packs were last installed into (remembered in the data root; the user's home and the
legacy platform pointer are still read), else that directory. Downloading is a separate, admitted
step (`fetch`): this module verifies, it never reaches the network itself.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import threading
from collections.abc import Callable
from contextlib import ExitStack, nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO, Final

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.capabilities.domain_contracts.persistence import replace_with_retry
from alphalattice.capabilities.domain_contracts.waits import pause
from alphalattice.capabilities.knowledge.hybrid_contracts import (
    BGE_MODEL_ARTIFACT_SHA256,
    BGE_MODEL_ID,
    BGE_MODEL_REVISION,
    BGE_TOKENIZER_SHA256,
    MODEL_ARTIFACT_SHA256,
    MODEL_ID,
    MODEL_INT8_ARTIFACT_SHA256,
    MODEL_INT8_GRAPH,
    MODEL_REVISION,
    NEW_BUILD_RECIPE,
    QWEN3_EMBEDDING_MODEL_ID,
    QWEN3_EMBEDDING_MODEL_REVISION,
    QWEN3_EMBEDDING_PACK,
    QWEN3_RERANKER_MODEL_ID,
    QWEN3_RERANKER_MODEL_REVISION,
    QWEN3_RERANKER_PACK,
    RECIPE_BGE_SMALL_CPU,
    RECIPE_MINILM_CPU,
    RECIPE_MINILM_INT8_CPU,
    RECIPE_QWEN3_ENCODER_GPU,
    RECIPE_QWEN3_GPU,
    RECIPE_QWEN3_RERANKER_GPU,
    RERANKER_INT8_PACK,
    RERANKER_MODEL_ID,
    RERANKER_MODEL_REVISION,
    RERANKER_PACK,
    SUPPORTED_RECIPES,
    TOKENIZER_SHA256,
)
from alphalattice.kernel.config import current as process_config
from alphalattice.kernel.config import data_root, pinned_root
from alphalattice.kernel.egress import EgressPort, EgressTransportError, HttpEgress, HttpSource
from alphalattice.kernel.files import resolved_path
from alphalattice.kernel.identity import (
    FileDigestTrust,
    Stamp,
    blake3_digest,
    integrity_sha256_model_release,
    record_sealed,
    seal_read,
    sealed_pack_proofs,
)
from alphalattice.kernel.storage import lock_byte


@dataclass(frozen=True, slots=True)
class PackDefinition:
    """Declare an exact model repository revision and required file digests.

    One supported pack: the repository and revision it is fetched from and
    every file its loader reads, with the hash each must have.
    """

    pack_id: str
    repository: str
    revision: str
    files: tuple[tuple[str, str], ...]
    license_id: str
    runtime: str
    approximate_bytes: int
    variant: str = ""
    """Names another set of files of the same repository revision (`int8`), which is
    installed in its own directory beside the revision's."""

    @property
    def directory_name(self) -> str:
        """Return the filesystem-safe repository directory name.

        Returns:
            Repository identifier with each slash replaced by two hyphens.
        """
        return self.repository.replace("/", "--")

    @property
    def revision_directory(self) -> str:
        """Return the revision's directory name, with the variant's suffix when it has one.

        Returns:
            The pinned revision, or the revision, a hyphen and the variant.
        """
        return f"{self.revision}-{self.variant}" if self.variant else self.revision


MINILM_ENCODER = PackDefinition(
    "minilm-l12-multilingual",
    MODEL_ID,
    MODEL_REVISION,
    (("onnx/model.onnx", MODEL_ARTIFACT_SHA256), ("sentencepiece.bpe.model", TOKENIZER_SHA256)),
    "Apache-2.0",
    "ONNX_CPU",
    475_370_661,
)
MINILM_INT8_ENCODER = PackDefinition(
    "minilm-l12-multilingual-int8",
    MODEL_ID,
    MODEL_REVISION,
    ((MODEL_INT8_GRAPH, MODEL_INT8_ARTIFACT_SHA256), ("sentencepiece.bpe.model", TOKENIZER_SHA256)),
    "Apache-2.0",
    "ONNX_CPU",
    123_481_449,
    variant="int8",
)
MSMARCO_RERANKER = PackDefinition(
    "ms-marco-minilm-l6",
    RERANKER_MODEL_ID,
    RERANKER_MODEL_REVISION,
    RERANKER_PACK,
    "Apache-2.0",
    "FASTEMBED_ONNX_CPU",
    91_707_303,
)
MSMARCO_INT8_RERANKER = PackDefinition(
    "ms-marco-minilm-l6-int8",
    RERANKER_MODEL_ID,
    RERANKER_MODEL_REVISION,
    RERANKER_INT8_PACK,
    "Apache-2.0",
    "FASTEMBED_ONNX_CPU",
    23_727_592,
    variant="int8",
)
BGE_ENCODER = PackDefinition(
    "bge-small-en-v1.5",
    BGE_MODEL_ID,
    BGE_MODEL_REVISION,
    # The ONNX adapter reads the graph and `tokenizer.json`; the tokenizer's
    # companion files are fetched with it (the upstream tokenizer
    # distribution is these files together) and pinned, never read.
    (
        ("config.json", "094f8e891b932f2000c92cfc663bac4c62069f5d8af5b5278c4306aef3084750"),
        ("onnx/model.onnx", BGE_MODEL_ARTIFACT_SHA256),
        (
            "special_tokens_map.json",
            "b6d346be366a7d1d48332dbc9fdf3bf8960b5d879522b7799ddba59e76237ee3",
        ),
        ("tokenizer.json", BGE_TOKENIZER_SHA256),
        (
            "tokenizer_config.json",
            "9261e7d79b44c8195c1cada2b453e55b00aeb81e907a6664974b4d7776172ab3",
        ),
        ("vocab.txt", "07eced375cec144d27c900241f3e339478dec958f92fddbc551f295c992038a3"),
    ),
    "MIT",
    "ONNX_CPU",
    134_037_628,
)
QWEN3_ENCODER = PackDefinition(
    "qwen3-embedding-0.6b",
    QWEN3_EMBEDDING_MODEL_ID,
    QWEN3_EMBEDDING_MODEL_REVISION,
    QWEN3_EMBEDDING_PACK,
    "Apache-2.0",
    "TORCH_CUDA",
    1_207_469_357,
)
QWEN3_RERANKER = PackDefinition(
    "qwen3-reranker-0.6b",
    QWEN3_RERANKER_MODEL_ID,
    QWEN3_RERANKER_MODEL_REVISION,
    QWEN3_RERANKER_PACK,
    "Apache-2.0",
    "TORCH_CUDA_CAUSAL_LM",
    1_207_471_008,
)
STATIC_ENCODER = PackDefinition(
    "bekko-static-512-int8",
    "hotchpotch/bekko-static-embedding-v1",
    "c18167b8f244c1bc6de21ce9b710bac8a29c4615",
    (
        (
            "onnx/model_int8_dim512.onnx",
            "2b906189a954cc1df2fa8ccc463a7e304dfc088f9aa2e6e0b928b24ae4200f22",
        ),
        ("tokenizer.json", "308823060352e35bf9fff6b42ef343f31cc68fa800e284568cc44e9cc0f70a73"),
    ),
    "MIT",
    "ONNX_CPU",
    108_305_839,
    variant="512-int8",
)
ETTIN_RERANKER = PackDefinition(
    "ettin17-int8",
    "cross-encoder/ettin-reranker-17m-v1",
    "9e4aa35321a6dd1a43ca313f500c4b4f7cfb5cc6",
    (
        (
            "onnx/model_qint8_avx512.onnx",
            "b485f6bf9da93544a6caee44c3170d12db4d5aa35350ea21d1dfd4a8281ed903",
        ),
        ("tokenizer.json", "28c5e078e4c52aa37cf0e6de1a212878f3dbd58dd1c70466298efe0b6b86db35"),
        (
            "2_Dense/model.safetensors",
            "85e9596d9250a871deb159fb5db6979e910b4cf181d05c806733c49bc43d47c8",
        ),
        (
            "3_LayerNorm/model.safetensors",
            "de99fa351fb4badb74b56e85fa70b5bbd3fcf4d0e74de79eb749dba1e9e28b4a",
        ),
        (
            "4_Dense/model.safetensors",
            "654827171b89c76d19d663162243f38d63d1ba812ac1ec9c1b36512f1a8e9ce8",
        ),
    ),
    "Apache-2.0",
    "ONNX_CPU",
    20_976_635,
    variant="int8",
)
RETRIEVAL_STORE_PACKS: tuple[PackDefinition, PackDefinition] = (STATIC_ENCODER, ETTIN_RERANKER)
"""The retrieval store's encoder and English reranker (kernel/data_layer/encoders.py), every file
upstream at its pinned revision; the retrieval measurement chose them."""
RETRIEVAL_STORE: Final = "retrieval-store"
"""The name the pack installer takes for RETRIEVAL_STORE_PACKS, beside the recipes'."""
WORKSPACE_RETRIEVAL_DIRECTORY: Final = f"evidence-cro-authority/semantic-model-{RETRIEVAL_STORE}"
"""The workspace links rebuilt from the application's installed retrieval packs."""
PACKS: tuple[PackDefinition, ...] = (
    MINILM_ENCODER,
    MSMARCO_RERANKER,
    BGE_ENCODER,
    QWEN3_ENCODER,
    QWEN3_RERANKER,
    MINILM_INT8_ENCODER,
    MSMARCO_INT8_RERANKER,
)
RECIPE_PACKS: dict[str, tuple[PackDefinition, PackDefinition]] = {
    RECIPE_MINILM_CPU: (MINILM_ENCODER, MSMARCO_RERANKER),
    RECIPE_BGE_SMALL_CPU: (BGE_ENCODER, MSMARCO_RERANKER),
    RECIPE_QWEN3_ENCODER_GPU: (QWEN3_ENCODER, MSMARCO_RERANKER),
    RECIPE_QWEN3_RERANKER_GPU: (MINILM_ENCODER, QWEN3_RERANKER),
    RECIPE_QWEN3_GPU: (QWEN3_ENCODER, QWEN3_RERANKER),
    RECIPE_MINILM_INT8_CPU: (MINILM_INT8_ENCODER, MSMARCO_INT8_RERANKER),
}
"""Encoder and reranker of every supported recipe; the two presets a user
chooses between are recipes, never a free pairing."""
assert set(RECIPE_PACKS) == set(SUPPORTED_RECIPES)
INSTALLABLE: dict[str, tuple[PackDefinition, PackDefinition]] = {
    **RECIPE_PACKS,
    RETRIEVAL_STORE: RETRIEVAL_STORE_PACKS,
}
"""Every pair of packs the installer takes by name."""

PACK_ABSENT = "ABSENT"
PACK_STAGED = "STAGED_INCOMPLETE"
PACK_TAMPERED = "TAMPERED"
PACK_INSTALLED = "INSTALLED_VERIFIED"


class ModelStoreError(ValueError):
    """The store refused: the code names what is missing or wrong."""


class PackNeedsInstall(ModelStoreError):
    """The recipe needs an absent or staged pack and has no integrity refusal."""


def writable_store(store: Path) -> Path:
    """The model store, made and shown to take a file before anything is staged in it.

    A store this process cannot create or write -- an application-data directory a sandbox
    denies -- is refused by name before any download, never met as an error halfway through.

    Args:
        store: The model store root.

    Returns:
        The store, which now exists and takes a file.

    Raises:
        ModelStoreError: `model_store.store_unwritable`.
    """
    try:
        store.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=store, prefix=".write-probe-"):
            pass
    except OSError as error:
        raise ModelStoreError("model_store.store_unwritable") from error
    return store


STORE_POINTER = "store.json"
"""In the platform's directory: the store packs were last installed into, when it lies elsewhere."""


MODEL_STORE_POINTER = "model-store.json"
"""In the data root: the store packs were last installed into. Any session the data root's Host
serves may write it, where a sandboxed agent session may not write the user's home."""


def default_store_root() -> Path:
    """Explicit variable, then the data root's pointer, then the home and legacy pointers, then
    platform. The home pointer, which earlier versions wrote, is read while no newer one is."""
    if (pinned := pinned_root("ALPHALATTICE_MODEL_STORE")) is not None:
        return pinned
    platform = _platform_store_root()
    for pointer in (
        data_root() / MODEL_STORE_POINTER,
        Path.home() / ".alphalattice" / MODEL_STORE_POINTER,
    ):
        if (remembered := _remembered(pointer)) is not None:
            return remembered
    # contract: retain legacy pointer readback while existing installations may hold one.
    try:
        remembered = Path(json.loads((platform / STORE_POINTER).read_text("utf-8"))["store"])
    except (OSError, ValueError, KeyError, TypeError):
        return platform
    return remembered if remembered.is_dir() else platform


def _remembered(pointer: Path) -> Path | None:
    """The store a pointer names; None only when the pointer is missing (no such file, or a
    folder on its path is not a folder). Any other failure to read it is refused by its path,
    never passed over for a lower pointer."""
    try:
        value = json.loads(pointer.read_text("utf-8"))["store"]
        if not isinstance(value, str) or not value:
            raise ValueError("invalid store")
        remembered = Path(value)
        if not remembered.is_absolute():
            raise ValueError("store is not absolute")
        if not remembered.is_dir():
            raise ValueError("store unavailable")
    except (FileNotFoundError, NotADirectoryError):
        return None
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ModelStoreError(f"model_store.pointer_unreadable:{pointer}") from error
    return remembered


def remember_store(store: Path) -> None:
    """Remember the physical store in the data root, which the Host and its sessions share."""
    pointer = data_root() / MODEL_STORE_POINTER
    staged: Path | None = None
    try:
        pointer.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=pointer.parent, prefix=".model-store-", delete=False
        ) as handle:
            staged = Path(handle.name)
            json.dump({"store": str(store.resolve())}, handle)
        replace_with_retry(staged, pointer)
    except OSError as error:
        if staged is not None:
            try:
                staged.unlink(missing_ok=True)
            except OSError as cleanup:
                raise ModelStoreError(f"model_store.pointer_unwritable:{staged}") from cleanup
        raise ModelStoreError(f"model_store.pointer_unwritable:{pointer}") from error


def _platform_store_root() -> Path:
    if os.name == "nt":
        base = process_config().get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "AlphaLattice" / "models"
    base = process_config().get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "alphalattice" / "models"


def pack_directory(store: Path, pack: PackDefinition) -> Path:
    """Locate the exact pack revision beneath a supplied model store.

    Args:
        store: Caller-selected local model-store root.
        pack: Exact repository and immutable pinned revision.

    Returns:
        Repository directory followed by the immutable pinned revision (and its variant).
    """
    return store / pack.directory_name / pack.revision_directory


def _staging_directory(store: Path, pack: PackDefinition) -> Path:
    return store / pack.directory_name / f".staging-{pack.revision_directory}"


def _install_lease(store: Path, pack: PackDefinition) -> BinaryIO:
    """The pack's one writer across processes: an exclusive lease on a file beside its staging
    directory, held while the returned handle is open and let go at its holder's death. While
    another install holds it this one is refused by name (`model_store.install_in_progress`)
    and writes nothing; its next try reads the pack the other published and does no work."""
    path = store / pack.directory_name / f".install-{pack.revision_directory}.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("a+b", buffering=0)
    try:
        lock_byte(handle)
    except OSError:
        handle.close()
        raise ModelStoreError("model_store.install_in_progress") from None
    return handle


def _sha256(path: Path, *, handle: BinaryIO | None = None) -> str:
    """Read the pack's external hash from the file its caller already holds, when supplied."""
    with nullcontext(handle) if handle is not None else path.open("rb") as body:
        return integrity_sha256_model_release(body)


_PACK_CHECK = threading.Lock()


def _pin_seal(pin: str) -> str:
    """Name a proved upstream SHA-256 with the model pack's local seal."""
    return blake3_digest(f"model-pack-sha256-v1:{pin}".encode("ascii"))


def verify_directory(
    directory: Path, pack: PackDefinition, *, reuse_installed: bool = True
) -> str | None:
    """Verify that a pack directory contains exactly its pinned files and digests.

    None when every consumed file is present with its hash and nothing
    else is there; otherwise what is wrong, naming the first file.
    Installed packs can reuse each pinned proof while that file keeps its identity and stamp.

    Args:
        directory: Local pack directory to verify.
        pack: Exact expected file names and SHA-256 digests.
        reuse_installed: Disable kept proofs for import sources even if their layout matches.

    Returns:
        None for an exact verified pack, otherwise the first verification problem.
    """
    return _verify_pack(directory, pack, reuse_installed=reuse_installed)


def _pack_layout_problem(directory: Path, expected: frozenset[str]) -> str | None:
    """Name the first missing or unadmitted file before any pack proof is used."""
    if not directory.is_dir():
        return "directory is absent"
    present = {p.relative_to(directory).as_posix() for p in directory.rglob("*") if p.is_file()}
    missing = sorted(expected - present)
    if missing:
        return f"missing {missing[0]}"
    unexpected = sorted(present - expected)
    if unexpected:
        return f"unadmitted file {unexpected[0]}"
    return None


def _verify_pack(
    directory: Path,
    pack: PackDefinition,
    *,
    reuse_installed: bool = True,
    promoted: dict[str, tuple[Stamp, str]] | None = None,
) -> str | None:
    """Prove the named files or record proofs carried from this install's staging directory."""
    expected = frozenset(name for name, _digest in pack.files)
    if problem := _pack_layout_problem(directory, expected):
        return problem
    installed = reuse_installed and directory == pack_directory(directory.parent.parent, pack)
    root = directory.resolve()
    with (
        _PACK_CHECK,
        sealed_pack_proofs(root, expected) if installed else nullcontext(),
        ExitStack() as opened_files,
    ):
        stamps: dict[Path, Stamp] = {}
        fresh: list[tuple[Path, str, BinaryIO, Stamp]] = []
        for name, pin in pack.files:
            path = root / name
            handle = opened_files.enter_context(path.open("rb"))
            seal = _pin_seal(pin) if promoted is None else promoted[name][1]
            reusable, stamp, _racy = (
                seal_read(path, seal, handle)
                if installed and promoted is None
                else (False, None, False)
            )
            observed = stamp if stamp is not None else FileDigestTrust.stamp(path, handle=handle)
            stamps[path] = observed
            if promoted is not None:
                if observed != promoted[name][0]:
                    return f"pack changed during promotion: {name}"
                fresh.append((path, seal, handle, observed))
            elif not reusable and _sha256(path, handle=handle) != pin:
                return f"hash differs for {name}"
            elif not reusable and stamp is not None:
                fresh.append((path, seal, handle, stamp))
        if any(FileDigestTrust.stamp(path) != stamp for path, stamp in stamps.items()):
            return "pack changed during verification"
        for path, seal, handle, stamp in fresh:
            record_sealed(path, seal, opened=stamp, handle=handle)
    return None


@dataclass(frozen=True, slots=True)
class PackStatus:
    """Describe an installed, absent, staged-incomplete or tampered local model pack.

    pack identifies the pinned definition; status and detail report verification/presence, and
    directory locates its intended installed revision. Staged bytes do not count as an installed
    pack.
    """

    pack: PackDefinition
    status: str
    detail: str | None
    directory: Path


def pack_status(store: Path, pack: PackDefinition) -> PackStatus:
    """Inspect installed and staged bytes for one pinned model pack.

    Args:
        store: Local model-store root.
        pack: Exact repository revision and expected file digests.

    Returns:
        INSTALLED_VERIFIED only after verification; otherwise absent, staged-incomplete or tampered
        details.
    """
    directory = pack_directory(store, pack)
    if not directory.exists():
        staged = _staging_directory(store, pack)
        if staged.exists():
            held = sum(path.stat().st_size for path in staged.rglob("*") if path.is_file())
            return PackStatus(
                pack,
                PACK_STAGED,
                f"a staged install was not completed: {held} of about "
                f"{pack.approximate_bytes} bytes staged; installing again continues it",
                directory,
            )
        return PackStatus(pack, PACK_ABSENT, None, directory)
    problem = verify_directory(directory, pack)
    if problem is None:
        return PackStatus(pack, PACK_INSTALLED, None, directory)
    return PackStatus(pack, PACK_TAMPERED, problem, directory)


Fetcher = Callable[[PackDefinition, str, Path], Path]
"""`(pack, file name, destination directory) -> the fetched file's path`:
the admitted way a file reaches the staging directory (a Hub download, or a
copy from a local directory). The store verifies what arrived."""

PARTIAL_SUFFIX = ".part"
"""A file's bytes while they arrive, beside the name it takes when whole."""

Received = Callable[[str, int, int | None], None]
"""`(file name, bytes held, the file's size when the server says it)`, as bytes arrive."""


def _staged_stamp(
    path: Path, digest: str, *, seal: str | None = None, handle: BinaryIO | None = None
) -> Stamp | None:
    """Bind a checked external SHA-256 to the native stamp of the file hashed."""
    with nullcontext(handle) if handle is not None else path.open("rb") as body:
        opened = FileDigestTrust.stamp(path, handle=body)
        if (
            opened[1]
            and (
                (seal is not None and seal_read(path, seal, body)[0])
                or _sha256(path, handle=body) == digest
            )
            and FileDigestTrust.stamp(path) == opened
        ):
            return opened
    return None


def install_pack(
    store: Path,
    pack: PackDefinition,
    fetch: Fetcher,
    *,
    progress: Callable[[str, int, int], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> PackStatus:
    """Stage, verify and publish one pinned pack with resumable arrival handling.

    Stage every consumed file, verify each as it arrives, rename into place
    last. A cancelled or interrupted install keeps what it staged (the pack is
    `STAGED_INCOMPLETE`, never installed): the next install keeps each staged
    file that verifies and continues a partial one where it stopped (the
    fetcher's `.part`); a file that arrives with another hash is removed and
    refused by name. An already installed and verified pack is returned
    without work.

    Args:
        store: Local model-store root.
        pack: Exact pack definition to install.
        fetch: Caller-admitted arrival function; installation verifies every arriving file.
        progress: Optional observer receiving file name, one-based file index and file count.
        cancelled: Optional cancellation predicate checked during installation.

    Returns:
        Status of the verified installed pack; cancellation retains staged bytes and raises.

    Raises:
        ModelStoreError: Installation is cancelled or an arriving file/complete pack fails
            verification.
    """
    current = pack_status(store, pack)
    if current.status == PACK_INSTALLED:
        return current
    writable = writable_store(store)
    with _install_lease(writable, pack):
        # Another writer may have published it before this one took the lease.
        current = pack_status(store, pack)
        if current.status == PACK_INSTALLED:
            return current
        staging = _staging_directory(writable, pack)
        staging.mkdir(parents=True, exist_ok=True)
        expected = frozenset(name for name, _digest in pack.files)
        for path in [p for p in staging.rglob("*") if p.is_file()]:
            name = path.relative_to(staging).as_posix()
            if name not in expected and name.removesuffix(PARTIAL_SUFFIX) not in expected:
                path.unlink()
        admitted: dict[str, tuple[Stamp, str]] = {}
        for index, (name, digest) in enumerate(pack.files, start=1):
            if cancelled is not None and cancelled():
                raise ModelStoreError("model_store.install_cancelled")
            if progress is not None:
                progress(name, index, len(pack.files))
            destination = staging / name
            seal = _pin_seal(digest)
            if (
                destination.is_file()
                and (stamp := _staged_stamp(destination, digest, seal=seal)) is not None
            ):
                admitted[name] = stamp, seal
                continue
            fetched = fetch(pack, name, staging)
            if resolved_path(fetched) != resolved_path(destination):
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(fetched, destination)
            with destination.open("rb") as handle:
                stamp = _staged_stamp(destination, digest, handle=handle)
                if stamp is not None:
                    record_sealed(destination, seal, opened=stamp, handle=handle)
            if stamp is None:
                destination.unlink(missing_ok=True)
                raise ModelStoreError(f"model_store.file_identity_invalid:{name}")
            admitted[name] = stamp, seal
        if problem := _pack_layout_problem(staging, expected):
            raise ModelStoreError(f"model_store.pack_incomplete:{problem}")
        for name, (stamp, _seal) in admitted.items():
            if FileDigestTrust.stamp(staging / name) != stamp:
                raise ModelStoreError(
                    f"model_store.pack_incomplete:pack changed before promotion: {name}"
                )
        final = pack_directory(store, pack)
        if final.exists():
            shutil.rmtree(final)
        staging.rename(final)
        try:
            if problem := _verify_pack(final, pack, promoted=admitted):
                raise ModelStoreError(f"model_store.pack_incomplete:{problem}")
        except BaseException:
            replace_with_retry(final, staging)
            raise
        return PackStatus(pack, PACK_INSTALLED, None, final)


def local_directory_fetcher(source: Path) -> Fetcher:
    """Import from a directory that already holds the pack's files."""

    def fetch(_pack: PackDefinition, name: str, _staging: Path) -> Path:
        path = source / name
        if not path.is_file():
            raise ModelStoreError(f"model_store.import_source_missing:{name}")
        return path

    return fetch


HUB_ENDPOINT = "https://huggingface.co"
DOWNLOAD_ATTEMPTS = 5
"""A transfer that breaks is asked again for the rest this many times in one install."""


def hub_fetcher(
    *,
    received: Received | None = None,
    transport: object | None = None,
) -> Fetcher:
    """Create the pinned HTTPS fetcher for a caller-admitted model-pack download.

    Download the pinned revision's file from the Hub over HTTPS, continuing
    a partial one: its bytes arrive in `<name>.part` beside the staged name, a
    later attempt -- in this install after a broken transfer, or in the next
    install -- asks only for the rest (an HTTP range), and the file takes its
    name when whole. `received(name, bytes, total)` reports as bytes arrive.
    The caller admits the network before asking for this; the store verifies
    what arrived by its pinned hash, so a wrong byte is never installed.

    Args:
        received: Optional observer of file name, received bytes and total.
        transport: Optional HTTP transport for a controlled replay.

    Returns:
        Pinned-revision fetcher using resumable partial arrivals; network admission is the caller's
        responsibility.
    """

    def fetch(pack: PackDefinition, name: str, staging: Path) -> Path:
        destination = staging / name
        partial = destination.with_name(destination.name + PARTIAL_SUFFIX)
        destination.parent.mkdir(parents=True, exist_ok=True)
        url = f"{HUB_ENDPOINT}/{pack.repository}/resolve/{pack.revision}/{name}"
        with HttpEgress(HttpSource.MODEL_HUB, transport=transport) as session:
            for attempt in range(1, DOWNLOAD_ATTEMPTS + 1):
                start = partial.stat().st_size if partial.is_file() else 0
                try:
                    _transfer(session, url, name, partial, start, received)
                    break
                except (EgressTransportError, _RetryableStatus) as error:
                    if attempt == DOWNLOAD_ATTEMPTS:
                        raise ModelStoreError(
                            f"model_store.download_interrupted:{name}; "
                            "installing again continues it"
                        ) from error
                    pause(min(30.0, 2.0**attempt))
        replace_with_retry(partial, destination)
        return destination

    return fetch


class _RetryableStatus(RuntimeError):
    """The Hub answered with a server error: asked again, like a broken transfer."""


def _transfer(
    session: EgressPort,
    url: str,
    name: str,
    partial: Path,
    start: int,
    received: Received | None,
) -> None:
    headers = {"Range": f"bytes={start}-"} if start else {}
    with session.stream(url, headers=headers) as response:
        if response.status_code == 416 and start:
            # The partial already holds every byte the file has: it is whole.
            return
        if response.status_code >= 500:
            raise _RetryableStatus(f"{response.status_code}")
        if response.status_code not in (200, 206):
            raise ModelStoreError(f"model_store.download_refused:{name}:{response.status_code}")
        if response.status_code == 200:
            start = 0  # the server sent the whole file: it replaces the partial
        total = _content_total(response.headers, start)
        done = start
        with partial.open("ab" if start else "wb") as handle:
            # Each network chunk as it arrives: a break loses nothing already received.
            for chunk in response.iter_bytes():
                handle.write(chunk)
                done += len(chunk)
                if received is not None:
                    received(name, done, total)


def _content_total(headers: Any, start: int) -> int | None:
    ranged = headers.get("content-range", "")
    if "/" in ranged and ranged.rsplit("/", 1)[1].isdigit():
        return int(ranged.rsplit("/", 1)[1])
    length = headers.get("content-length", "")
    return start + int(length) if length.isdigit() else None


def _link_directory(link: Path, target: Path) -> None:
    """A directory link the OS follows: a junction on Windows, a symlink elsewhere."""

    if link.exists() or link.is_symlink():
        if link.is_symlink() or os.name == "nt":
            link.unlink() if link.is_symlink() else os.rmdir(link)
        else:
            shutil.rmtree(link)
    if os.name == "nt":
        spawn.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            process_kind="model_store_windows_junction",
            check=True,
            capture_output=True,
        )
    else:
        link.symlink_to(target, target_is_directory=True)


def recipe_pack_statuses(store: Path, recipe: str) -> tuple[PackStatus, PackStatus]:
    """Inspect the encoder and reranker packs required by an installed recipe.

    Args:
        recipe: Installed recipe identifier.
        store: Local model-store root used for both pack inspections.

    Returns:
        Encoder and reranker status records in that order.

    Raises:
        ModelStoreError: The recipe identifier is unsupported.
    """
    if recipe not in INSTALLABLE:
        raise ModelStoreError(f"model_store.recipe_unsupported:{recipe}")
    encoder, reranker = INSTALLABLE[recipe]
    return pack_status(store, encoder), pack_status(store, reranker)


def _pack_not_installed(status: PackStatus) -> str:
    return f"model_store.pack_not_installed:{status.pack.pack_id}:{status.status}"


def packs_needing_install(statuses: tuple[PackStatus, PackStatus]) -> tuple[PackStatus, ...]:
    """Return resumable packs after checking both statuses for an integrity refusal."""
    pending = tuple(status for status in statuses if status.status != PACK_INSTALLED)
    for status in pending:
        if status.status not in (PACK_ABSENT, PACK_STAGED):
            raise ModelStoreError(_pack_not_installed(status))
    return pending


def bind_recipe(store: Path, recipe: str, root: Path) -> Path:
    """Link verified local encoder/reranker packs into the recipe binding root.

    Compose `root/{encoder,reranker}` as links to the store's verified packs
    for `recipe`; refused while either pack is not installed and verified.

    Args:
        store: Local store containing verified packs.
        recipe: Installed recipe identifier.
        root: Local binding root for the recipe's encoder/reranker links.

    Returns:
        Root containing verified model-pack bindings.

    Raises:
        ModelStoreError: The recipe is unsupported or a required local pack fails verification.
    """
    encoder, reranker = recipe_pack_statuses(store, recipe)
    if pending := packs_needing_install((encoder, reranker)):
        raise PackNeedsInstall(_pack_not_installed(pending[0]))
    root.mkdir(parents=True, exist_ok=True)
    _link_directory(root / "encoder", encoder.directory)
    _link_directory(root / "reranker", reranker.directory)
    return root


def _is_link(path: Path) -> bool:
    return path.is_symlink() or (os.name == "nt" and path.is_junction())


def _unlink_links(root: Path) -> None:
    """Remove a layout's links themselves, never what they point at."""
    for child in root.iterdir() if root.is_dir() else ():
        if _is_link(child):
            child.unlink() if child.is_symlink() else os.rmdir(child)


def _tree_bytes(root: Path) -> int:
    return sum(p.stat().st_size for p in root.rglob("*") if p.is_file()) if root.exists() else 0


def _bind_pack_file(source: Path, target: Path, staged: Path, *, allow_copy: bool = True) -> bool:
    """Replace a loose layout file, returning whether a new link or copy took its place."""
    source = source.resolve(strict=True)
    if target.is_file() and target.samefile(source):
        return False
    try:
        staged.symlink_to(source)
    except OSError:
        try:
            os.link(source, staged)
        except OSError:
            if not allow_copy:
                return False
            shutil.copy2(source, staged)
    replace_with_retry(staged, target)
    return True


def bind_retained_recipe(
    store: Path,
    root: Path,
    *,
    packs: tuple[PackDefinition, PackDefinition] | None = None,
) -> Path:
    """Compose the retained recipe's layout from the store's verified packs.

    The retained `hybrid-v2-minilm` reads its encoder at the root and its reranker under
    `reranker/`. The directories and loose files alias the store's packs where links work.
    The bytes the capability hash binds are the packs' own.

    Args:
        store: The application model store.
        root: The layout's directory, created here.
        packs: The encoder and reranker, the retained recipe's unless named.

    Returns:
        The composed root.

    Raises:
        ModelStoreError: A pack is not installed and verified.
    """
    encoder, reranker = (
        recipe_pack_statuses(store, RECIPE_MINILM_CPU)
        if packs is None
        else tuple(pack_status(store, pack) for pack in packs)
    )
    for status in (encoder, reranker):
        if status.status != PACK_INSTALLED:
            raise ModelStoreError(
                f"model_store.pack_not_installed:{status.pack.pack_id}:{status.status}"
            )
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".pack-files-", dir=root) as temp:
        for top in sorted({name.split("/")[0] for name, _digest in encoder.pack.files}):
            source = encoder.directory / top
            if source.is_dir():
                _link_directory(root / top, source)
            else:
                _bind_pack_file(source, root / top, Path(temp) / top)
    _link_directory(root / "reranker", reranker.directory)
    return root


def _has_copied_encoder(root: Path) -> bool:
    return (root / "onnx").is_dir() and not _is_link(root / "onnx")


def _retained_loose_copies(root: Path, pack: PackDefinition) -> dict[str, int]:
    if not (_is_link(root / "onnx") and _is_link(root / "reranker")):
        return {}
    copies: dict[str, int] = {}
    for name, _digest in pack.files:
        path = root / name
        if "/" not in name and not _is_link(path) and path.is_file():
            info = path.stat()
            if info.st_nlink == 1:
                copies[name] = info.st_size
    return copies


def retained_copy(root: Path) -> bool:
    """Whether a retained recipe holds a complete copy or loose copies beside its links."""
    return _has_copied_encoder(root) or bool(_retained_loose_copies(root, MINILM_ENCODER))


def retained_copy_bytes(root: Path) -> int:
    """Count the copied bodies in a retained recipe's layout."""
    if _has_copied_encoder(root):
        return _tree_bytes(root)
    return sum(_retained_loose_copies(root, MINILM_ENCODER).values())


def _relink_loose_copies(
    root: Path, encoder: PackStatus, reranker: PackStatus, copies: dict[str, int]
) -> int:
    if not (root / "onnx").samefile(encoder.directory / "onnx"):
        raise ModelStoreError(f"model_store.retained_copy_differs:{encoder.pack.pack_id}")
    if not (root / "reranker").samefile(reranker.directory):
        raise ModelStoreError(f"model_store.retained_copy_differs:{reranker.pack.pack_id}")
    pins = dict(encoder.pack.files)
    stamps: dict[str, Stamp] = {}
    for name in copies:
        if name not in pins or (stamp := _staged_stamp(root / name, pins[name])) is None:
            raise ModelStoreError(
                f"model_store.retained_copy_differs:{encoder.pack.pack_id}:{name}"
            )
        stamps[name] = stamp
    released = 0
    with tempfile.TemporaryDirectory(prefix=".pack-files-", dir=root) as temporary:
        for name, size in copies.items():
            path = root / name
            if FileDigestTrust.stamp(path) != stamps[name]:
                raise ModelStoreError(
                    f"model_store.retained_copy_differs:{encoder.pack.pack_id}:{name}"
                )
            try:
                replaced = _bind_pack_file(
                    encoder.directory / name, path, Path(temporary) / name, allow_copy=False
                )
            except OSError as error:
                raise ModelStoreError("model_store.retained_copy_in_use") from error
            if replaced:
                released += size
    return released


def relink_retained_copy(
    store: Path,
    root: Path,
    *,
    packs: tuple[PackDefinition, PackDefinition] | None = None,
) -> int:
    """Replace a retained recipe's own copy with its linked layout, the bytes released.

    Refused unless the store's packs are installed and verified and the copy holds, file by
    file, the bytes they hold, so the capability hash sealed indexes bind does not move. A
    full copy is swapped for a staged layout by two renames. In an already linked layout,
    verified loose copies are replaced individually.

    Args:
        store: The application model store.
        root: The retained recipe's directory in a workspace.
        packs: The encoder and reranker, the retained recipe's unless named.

    Returns:
        The bytes the copy held, released; 0 when there was no copy.

    Raises:
        ModelStoreError: A pack is missing, the copy's bytes differ, or a reader holds it.
    """
    staging = root.with_name(f"{root.name}.relinking")
    retired = root.with_name(f"{root.name}.retired")
    if retired.exists():
        if not root.exists():
            if not staging.exists():
                replace_with_retry(retired, root)
                return 0
            replace_with_retry(staging, root)
        released = _tree_bytes(retired)
        shutil.rmtree(retired)
        return released
    if staging.exists():
        _unlink_links(staging)
        shutil.rmtree(staging)
    full_copy = _has_copied_encoder(root)
    encoder_pack = MINILM_ENCODER if packs is None else packs[0]
    copies = {} if full_copy else _retained_loose_copies(root, encoder_pack)
    if not full_copy and not copies:
        return 0
    encoder, reranker = (
        recipe_pack_statuses(store, RECIPE_MINILM_CPU)
        if packs is None
        else tuple(pack_status(store, pack) for pack in packs)
    )
    for status in (encoder, reranker):
        if status.status != PACK_INSTALLED:
            raise ModelStoreError(
                f"model_store.pack_not_installed:{status.pack.pack_id}:{status.status}"
            )
    if copies:
        return _relink_loose_copies(root, encoder, reranker, copies)
    for status, held in ((encoder, root), (reranker, root / "reranker")):
        for name, digest in status.pack.files:
            if not (held / name).is_file() or _sha256(held / name) != digest:
                raise ModelStoreError(f"model_store.retained_copy_differs:{status.pack.pack_id}")
    bind_retained_recipe(store, staging, packs=(encoder.pack, reranker.pack))
    try:
        replace_with_retry(root, retired)
    except OSError as error:
        _unlink_links(staging)
        shutil.rmtree(staging)
        raise ModelStoreError("model_store.retained_copy_in_use") from error
    replace_with_retry(staging, root)
    released = _tree_bytes(retired)
    shutil.rmtree(retired)
    return released


def runtime_availability() -> dict[str, object]:
    """What the GPU runtime looks like on this host, resolved rather than assumed."""
    try:
        import torch  # type: ignore[import-not-found]
    except ImportError:
        return {"torch": None, "cuda_available": False, "device": None}
    device = None
    available = bool(torch.cuda.is_available())
    if available:
        try:
            device = str(torch.cuda.get_device_name(0))
        except Exception:  # a lost device answers nothing usable
            available = False
    return {
        "torch": str(torch.__version__),
        "cuda_available": available,
        "device": device,
        "python": sys.executable,
    }


def recipe_readiness(store: Path, recipe: str = NEW_BUILD_RECIPE) -> dict[str, object]:
    """One recipe's packs and runtime as they stand (a new build's by default)."""
    encoder, reranker = recipe_pack_statuses(store, recipe)
    gpu = any(pack.runtime.startswith("TORCH") for pack in (encoder.pack, reranker.pack))
    runtime = (
        runtime_availability() if gpu else {"torch": None, "cuda_available": None, "device": "cpu"}
    )
    ready = (
        encoder.status == PACK_INSTALLED
        and reranker.status == PACK_INSTALLED
        and (not gpu or bool(runtime["cuda_available"]))
    )
    return {
        "recipe": recipe,
        "device": "gpu" if gpu else "cpu",
        "encoder": {
            "pack": encoder.pack.pack_id,
            "repository": encoder.pack.repository,
            "revision": encoder.pack.revision,
            "license": encoder.pack.license_id,
            "approximate_bytes": encoder.pack.approximate_bytes,
            "status": encoder.status,
            "detail": encoder.detail,
        },
        "reranker": {
            "pack": reranker.pack.pack_id,
            "repository": reranker.pack.repository,
            "revision": reranker.pack.revision,
            "license": reranker.pack.license_id,
            "approximate_bytes": reranker.pack.approximate_bytes,
            "status": reranker.status,
            "detail": reranker.detail,
        },
        "runtime": runtime,
        "ready": ready,
    }


__all__ = [
    "BGE_ENCODER",
    "DOWNLOAD_ATTEMPTS",
    "HUB_ENDPOINT",
    "MINILM_ENCODER",
    "MSMARCO_RERANKER",
    "PACKS",
    "PACK_ABSENT",
    "PACK_INSTALLED",
    "PACK_STAGED",
    "PACK_TAMPERED",
    "PARTIAL_SUFFIX",
    "QWEN3_ENCODER",
    "QWEN3_RERANKER",
    "RECIPE_PACKS",
    "Fetcher",
    "ModelStoreError",
    "PackDefinition",
    "PackStatus",
    "Received",
    "bind_recipe",
    "default_store_root",
    "hub_fetcher",
    "install_pack",
    "local_directory_fetcher",
    "pack_directory",
    "pack_status",
    "recipe_pack_statuses",
    "recipe_readiness",
    "runtime_availability",
    "verify_directory",
    "writable_store",
]
