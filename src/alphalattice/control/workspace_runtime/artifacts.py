"""Trusted, content-addressed artifact publication for one local workspace."""

from __future__ import annotations

import json
import shutil
import stat
from collections.abc import Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from alphalattice.capabilities.domain_contracts.bounded_memo import stage_digest
from alphalattice.capabilities.domain_contracts.identity import canonical_hash, canonical_json
from alphalattice.capabilities.domain_contracts.identity_successors import latest
from alphalattice.capabilities.domain_contracts.persistence import replace_with_retry
from alphalattice.capabilities.domain_contracts.sealing import scoped_payload_digest
from alphalattice.control.workspace_runtime.content_store import verified_request_value
from alphalattice.control.workspace_runtime.named_files import (
    FilesAt,
    NamedFiles,
    holds_documents,
)
from alphalattice.control.workspace_runtime.paths import (
    resolve_confined,
    resolve_workspace_root,
)
from alphalattice.control.workspace_runtime.verified_facts import (
    held_digest,
    record_model_file_seal,
    record_sealed_file,
    verified_bytes,
    verified_file_digest,
    verified_model_file_seal,
    write_sealed_file,
)
from alphalattice.kernel.identity import (
    blake3_digest,
    blake3_filename,
    blake3_from_filename,
    integrity_blake3,
    is_blake3,
    seal_file,
    tagged_blake3,
)

_PANEL_MANIFEST_SEAL = "feature-panel-manifest-seal-v1"
PANEL_PLACE: Final = Path("artifacts", "feature-panel")
"""Where a workspace's own Panel documents are named: under it, on the log, each has its name."""
PANEL_ABOUT: Final[Mapping[str, str | None]] = {
    "manifests": None,
    "semantic-index": "panel_snapshot_hash",
    "preprocessing-bindings": None,
    "clipping-evidence": None,
    "clip-observations": None,
    "preprocessing-markers": None,
}
"""Every category of a Panel's documents, and the field one is looked for by where its own
identity is not known."""


_PANEL_FILES: list[FilesAt] = []
"""What finds the files of a Panel's documents (`bind_panel_files`)."""


def bind_panel_files(files_at: FilesAt) -> None:
    """Find every resolver's Panel documents through `files_at(root, place, unmoved)`. The owner of
    the log they stand on binds itself as it is imported, since this package knows no log."""
    _PANEL_FILES[:] = [files_at]


def _panel_unmoved(workspace: Path) -> bool:
    """Whether the workspace's folder still holds a document the upgrade has not moved."""
    folders = (workspace / PANEL_PLACE / name for name in PANEL_ABOUT)
    return any(holds_documents(folder) for folder in folders)


def feature_panel_manifest_identity(
    payload: Mapping[str, object], *, ensure_ascii: bool = True
) -> str:
    """Seal the manifest's semantic fields, independent of the Data admission locator."""
    chunks = payload.get("chunks")
    identity = payload
    if isinstance(chunks, list) and any(
        isinstance(chunk, Mapping) and "storage" in chunk for chunk in chunks
    ):
        identity = {
            **payload,
            "chunks": [
                {k: v for k, v in chunk.items() if k != "storage"}
                if isinstance(chunk, Mapping)
                else chunk
                for chunk in chunks
            ],
        }
    wire = canonical_json(identity, ensure_ascii=ensure_ascii).encode("utf-8")
    return stage_digest((_PANEL_MANIFEST_SEAL, wire), wire, blake3_digest)


def artifact_metadata_hash(metadata: Mapping[bytes, bytes]) -> str:
    """Seal the canonical UTF-8 metadata of an already opened artifact."""
    normalized = {
        key.decode("utf-8"): value.decode("utf-8") for key, value in sorted(metadata.items())
    }
    return canonical_hash(normalized)


def _matches_binding_digest(payload: Mapping[str, object], field: str, expected: object) -> bool:
    identity = dict(payload)
    return (
        isinstance(expected, str)
        and identity.pop(field, None) == expected
        and not _breaks_seal(identity, field, expected)
    )


def _breaks_seal(identity: dict[str, object], field: str, expected: str) -> bool:
    """Whether `identity` does not hash to `expected`, checked once per stage for its content: its
    writer's check and its readers' share one hash."""
    return scoped_payload_digest(identity, field, expected, digest=canonical_hash) != expected


def _files(folder: Path, prefix: str = "") -> list[str]:
    """Every regular file under `folder`, relative to it, in name order. The folder itself is
    proved first, a real directory and no link or reparse point; an unreadable folder raises,
    never skipped; a link-like or hard-linked entry, or one neither a regular file nor a
    folder, is refused through the workspace's path confinement."""
    if not prefix:
        resolve_workspace_root(folder)
    found: list[str] = []
    for name in sorted(entry.name for entry in (folder / prefix).iterdir()):
        relative = f"{prefix}{name}"
        mode = resolve_confined(folder, relative).lstat().st_mode
        if stat.S_ISDIR(mode):
            found.extend(_files(folder, f"{relative}/"))
        elif stat.S_ISREG(mode):
            found.append(relative)
        else:
            raise ValueError(f"a published entry is not a regular file: {relative}")
    return found


@dataclass(frozen=True)
class ArtifactDescriptor:
    """A path-free artifact identity which may cross a task boundary."""

    kind: str
    content_hash: str
    metadata_hash: str
    uri: str


@dataclass(frozen=True)
class ArtifactReachabilityReport:
    """Read-only artifact inventory.  It never authorizes deletion."""

    reachable: tuple[str, ...]
    unreferenced: tuple[str, ...]
    incomplete_publication: tuple[str, ...]
    unknown_owner: tuple[str, ...]


class ArtifactResolver:
    """Resolve only known content-addressed artifact kinds inside trusted code."""

    _FEATURE_INPUT_KIND = "feature-input"
    _FEATURE_PANEL_ROOT = "feature-panel"
    _FEATURE_PANEL_LIFECYCLE = "snapshot-lifecycle.json"
    _DATA_OPERATIONS_ROOT = "data-operations"
    _PLUGIN_RESULT_KIND = "plugin-result"

    def __init__(self, root: Path) -> None:
        """Bind trusted artifact resolution to one resolved store root.

        Args:
            root: Workspace or store root used by this owner.
        """
        self._root = root.resolve()
        self._panel_files: NamedFiles | None = None

    @property
    def panel_files(self) -> NamedFiles:
        """The Panel's documents, decided at the first use: a resolver reads one place."""
        if self._panel_files is None:
            if not _PANEL_FILES:
                raise RuntimeError("no owner of the log has bound the Panel's documents")
            root = self._root / self._FEATURE_PANEL_ROOT
            self._panel_files = _PANEL_FILES[0](root, PANEL_PLACE, _panel_unmoved)
        return self._panel_files

    @classmethod
    def panel_document(cls, category: str, value: str) -> str:
        """The name of a category's document among the Panel's."""
        cls._require_hash(value)
        return f"{category}/{blake3_filename(value)}.json"

    def _publish_panel_document(
        self, category: str, value: str, content: bytes, *, reused: str, about: str | None = None
    ) -> str:
        """Write one document under its identity, once, and return the digest of its bytes; other
        bytes under the same identity are refused as `reused`."""
        name = self.panel_document(category, value)
        existing = self.panel_files.read(name)
        if existing is None:
            return self.panel_files.write_sealed(name, content, about=about)
        if existing != content:
            raise ValueError(reused)
        return tagged_blake3(integrity_blake3(content))

    @property
    def root(self) -> Path:
        """Return the resolved physical root for trusted infrastructure.

        Returns:
            Resolved artifact-store root.
        """
        return self._root

    @staticmethod
    def feature_input_uri(content_hash: str) -> str:
        """Construct a path-free feature input address.

        Args:
            content_hash: Exact content identity used in the artifact address.

        Returns:
            Feature input URI; address construction does not validate the stored artifact.
        """
        return f"playpen://feature-input/{content_hash}"

    def _feature_input_path(self, content_hash: str) -> Path:
        return self._root / self._FEATURE_INPUT_KIND / f"{blake3_filename(content_hash)}.parquet"

    @staticmethod
    def feature_panel_chunk_uri(content_hash: str) -> str:
        """Construct a path-free feature panel chunk address.

        Args:
            content_hash: Exact content identity used in the artifact address.

        Returns:
            Feature panel chunk URI; address construction does not validate the stored artifact.
        """
        return f"playpen://feature-panel/chunks/{content_hash}"

    @staticmethod
    def feature_panel_manifest_uri(content_hash: str) -> str:
        """Construct a path-free feature panel manifest address.

        Args:
            content_hash: Exact content identity used in the artifact address.

        Returns:
            Feature panel manifest URI; address construction does not validate the stored artifact.
        """
        return f"playpen://feature-panel/manifests/{content_hash}"

    def _feature_panel_chunk_path(self, content_hash: str) -> Path:
        self._require_hash(content_hash)
        return (
            self._root
            / self._FEATURE_PANEL_ROOT
            / "chunks"
            / f"{blake3_filename(content_hash)}.parquet"
        )

    @staticmethod
    def feature_panel_semantic_index_uri(content_hash: str) -> str:
        """Construct a path-free feature panel semantic index address.

        Args:
            content_hash: Exact content identity used in the artifact address.

        Returns:
            Feature panel semantic index URI; address construction does not validate the stored
            artifact.
        """
        return f"playpen://feature-panel/semantic-index/{content_hash}"

    def _feature_panel_lifecycle_path(self) -> Path:
        return self._root / self._FEATURE_PANEL_ROOT / self._FEATURE_PANEL_LIFECYCLE

    def _plugin_result_path(self, idempotency_key: str) -> Path:
        return self._root / self._PLUGIN_RESULT_KIND / blake3_filename(idempotency_key)

    def publish_plugin_result(
        self,
        staged_dir: Path,
        idempotency_key: str,
        *,
        publication: AbstractContextManager[None] | None = None,
    ) -> ArtifactDescriptor:
        """Atomically publish a plugin run's checked staging folder under its run's key.

        Every staged file is checked and hashed before the key is exposed, so a failure leaves
        it unpublished; each file placed is then sealed in the trust record, and a target whose
        sealing fails is cleared again. A key already published keeps its first result, which
        the same inputs derive, and the staged folder is left to its owner. The descriptor's
        metadata hash names every published file's relative path and digest.
        """
        self._require_hash(idempotency_key)
        target = self._plugin_result_path(idempotency_key)
        target.parent.mkdir(parents=True, exist_ok=True)
        source = target if target.exists() else staged_dir
        if source is staged_dir:  # each staged file hashed once, and that digest recorded
            sealed = {relative: seal_file(source / relative) for relative in _files(source)}
            files = {relative: seal.digest for relative, seal in sealed.items()}
        else:
            files = {
                relative: verified_file_digest(source / relative) for relative in _files(source)
            }
        with publication if publication is not None else nullcontext():
            if source is staged_dir:
                replace_with_retry(staged_dir, target)
        if source is staged_dir:
            try:
                for relative, seal in sealed.items():
                    record_sealed_file(target / relative, seal)
            except BaseException:
                shutil.rmtree(target)
                raise
        return ArtifactDescriptor(
            kind=self._PLUGIN_RESULT_KIND,
            content_hash=idempotency_key,
            metadata_hash=artifact_metadata_hash(
                {relative.encode(): digest.encode() for relative, digest in files.items()}
            ),
            uri=f"playpen://{self._PLUGIN_RESULT_KIND}/{idempotency_key}",
        )

    def resolve_plugin_result(self, descriptor: ArtifactDescriptor) -> Path:
        """Return a published plugin result's folder only to trusted Host code."""
        if descriptor.kind != self._PLUGIN_RESULT_KIND:
            raise ValueError("unsupported artifact kind")
        return self._plugin_result_path(descriptor.content_hash)

    def publish_feature_panel_semantic_index(
        self, *, payload: Mapping[str, object], index_hash: str
    ) -> ArtifactDescriptor:
        """Publish the row-hash-only preflight index without changing panel bytes."""
        self._require_hash(index_hash)
        identity = dict(payload)
        if identity.pop("index_hash", None) != index_hash or _breaks_seal(
            identity, "index_hash", index_hash
        ):
            raise ValueError("feature panel semantic index identity is invalid")
        serialized = canonical_json(payload, ensure_ascii=False).encode("utf-8")
        metadata_hash = self._publish_panel_document(
            "semantic-index",
            index_hash,
            serialized,
            reused="feature panel semantic index identity was reused",
            about=str(payload["panel_snapshot_hash"]),
        )
        return ArtifactDescriptor(
            kind="feature-panel-semantic-index",
            content_hash=index_hash,
            metadata_hash=metadata_hash,
            uri=self.feature_panel_semantic_index_uri(index_hash),
        )

    @staticmethod
    def panel_preprocessing_binding_uri(binding_hash: str) -> str:
        """Construct a path-free panel preprocessing binding address.

        Args:
            binding_hash: Exact preprocessing method-binding identity.

        Returns:
            Panel preprocessing binding URI; address construction does not validate the stored
            artifact.
        """
        return f"playpen://feature-panel/preprocessing-bindings/{binding_hash}"

    def publish_panel_preprocessing_binding(
        self, *, payload: Mapping[str, object], binding_hash: str
    ) -> ArtifactDescriptor:
        """Publish the method binding the clipping receipt and seal marker both name.

        Without this the binding is a hash two documents quote at each other. Both
        the receipt and the marker carry ``preprocessing_binding_hash``, but they
        copy it from the same in-memory object, so agreeing about it proves only
        that one writer ran twice. Storing the binding is what lets a reader
        re-derive that hash from the method's own fields and find out whether the
        graph the marker describes exists.
        """
        self._require_hash(binding_hash)
        if not _matches_binding_digest(payload, "binding_hash", binding_hash):
            raise ValueError("panel preprocessing binding identity is invalid")
        serialized = canonical_json(payload, ensure_ascii=False).encode("utf-8")
        # Content-addressed, so identical bytes are the only lawful rewrite and a
        # true collision is the only way to reach the raise.
        metadata_hash = self._publish_panel_document(
            "preprocessing-bindings",
            binding_hash,
            serialized,
            reused="panel preprocessing binding identity was reused",
        )
        return ArtifactDescriptor(
            kind="panel-preprocessing-binding",
            content_hash=binding_hash,
            metadata_hash=metadata_hash,
            uri=self.panel_preprocessing_binding_uri(binding_hash),
        )

    def load_panel_preprocessing_binding(self, binding_hash: str) -> dict[str, object] | None:
        """Load one method binding by its exact hash.

        ``None`` means the marker named a binding this workspace does not hold.
        That is a broken graph rather than legacy readback -- a pre-seam Panel has
        no marker at all -- so the caller must refuse it, not treat it as absence.
        """
        content = self.panel_files.read(self.panel_document("preprocessing-bindings", binding_hash))
        if content is None:
            return None
        payload = json.loads(content)
        if not isinstance(payload, dict):
            raise ValueError("panel preprocessing binding payload is invalid")
        if not _matches_binding_digest(payload, "binding_hash", binding_hash):
            raise ValueError("panel preprocessing binding identity is invalid")
        return payload

    def panel_clipping_evidence_uri(self, evidence_hash: str) -> str:
        """Construct a path-free panel clipping evidence address.

        Args:
            evidence_hash: Exact clipping-evidence identity.

        Returns:
            Panel clipping evidence URI; address construction does not validate the stored artifact.
        """
        return f"playpen://feature-panel/clipping-evidence/{evidence_hash}"

    def publish_panel_clipping_evidence(
        self, *, payload: Mapping[str, object], evidence_hash: str
    ) -> ArtifactDescriptor:
        """Publish what one Panel's preprocessing actually changed.

        Lives in the existing Feature artifact store rather than a second one:
        clipping evidence is a fact about a Panel, and a separate store for it
        would be a second place to look for the same Panel's truth.
        """
        self._require_hash(evidence_hash)
        identity = dict(payload)
        if (
            identity.pop("evidence_hash", None) != evidence_hash
            or scoped_payload_digest(
                identity, "evidence_hash", evidence_hash, digest=canonical_hash
            )
            != evidence_hash
        ):
            raise ValueError("panel clipping evidence identity is invalid")
        serialized = canonical_json(payload, ensure_ascii=False).encode("utf-8")
        metadata_hash = self._publish_panel_document(
            "clipping-evidence",
            evidence_hash,
            serialized,
            reused="panel clipping evidence identity was reused",
        )
        return ArtifactDescriptor(
            kind="panel-clipping-evidence",
            content_hash=evidence_hash,
            metadata_hash=metadata_hash,
            uri=self.panel_clipping_evidence_uri(evidence_hash),
        )

    def load_panel_clipping_evidence(self, uri: str) -> dict[str, object]:
        """Read clipping evidence and verify its URI-bound canonical identity.

        Args:
            uri: Artifact URI in the method's declared category.

        Returns:
            Verified clipping-evidence mapping.

        Raises:
            ValueError: The URI category, mapping, cursor or content identity is invalid.
            FileNotFoundError: The addressed artifact is missing.
        """
        prefix = "playpen://feature-panel/clipping-evidence/"
        if not uri.startswith(prefix):
            raise ValueError("unsupported panel clipping evidence URI")
        evidence_hash = uri[len(prefix) :]
        content = self.panel_files.read(self.panel_document("clipping-evidence", evidence_hash))
        if content is None:
            raise FileNotFoundError("panel clipping evidence is missing")
        payload = json.loads(content)
        if not isinstance(payload, dict):
            raise ValueError("panel clipping evidence payload is invalid")
        identity = dict(payload)
        if (
            identity.pop("evidence_hash", None) != evidence_hash
            or scoped_payload_digest(
                identity, "evidence_hash", evidence_hash, digest=canonical_hash
            )
            != evidence_hash
        ):
            raise ValueError("panel clipping evidence identity is invalid")
        return payload

    def panel_clip_observation_uri(self, receipt_hash: str) -> str:
        """Construct a path-free panel clip observation address.

        Args:
            receipt_hash: Exact materialization-batch receipt identity.

        Returns:
            Panel clip observation URI; address construction does not validate the stored artifact.
        """
        return f"playpen://feature-panel/clip-observations/{receipt_hash}"

    def publish_panel_clip_observation(
        self, *, payload: Mapping[str, object], receipt_hash: str
    ) -> ArtifactDescriptor:
        """Persist one materialization batch's clipping facts under its receipt.

        Keyed by the batch receipt rather than by its own content hash because
        the receipt is the provenance key the Panel's rows and availability
        already carry; the evidence of a Panel that reuses partitions is folded
        from these records by that key. The document still seals its own
        ``record_hash``, so a tampered file is refused on read.
        """
        identity = dict(payload)
        record_hash = identity.pop("record_hash", None)
        if (
            payload.get("receipt_hash") != receipt_hash
            or not isinstance(record_hash, str)
            or scoped_payload_digest(identity, "record_hash", record_hash, digest=canonical_hash)
            != record_hash
        ):
            raise ValueError("panel clip observation identity is invalid")
        serialized = canonical_json(payload, ensure_ascii=False).encode("utf-8")
        # The receipt hashes the binding, the availability and the
        # admission of the batch, and the observations are a deterministic
        # function of the same arrays; a different document under the same
        # receipt is a contradiction, not a rewrite.
        metadata_hash = self._publish_panel_document(
            "clip-observations",
            receipt_hash,
            serialized,
            reused="panel clip observation receipt was reused",
        )
        return ArtifactDescriptor(
            kind="panel-clip-observation",
            content_hash=record_hash,
            metadata_hash=metadata_hash,
            uri=self.panel_clip_observation_uri(receipt_hash),
        )

    def load_panel_clip_observation(self, receipt_hash: str) -> dict[str, object] | None:
        """Load one batch's clipping record; ``None`` when the batch left none.

        Absence is a fact about the build that produced the receipt (every
        build before partition reuse), and the caller decides what it means --
        for reuse it means the year must be recomputed.
        """
        content = self.panel_files.read(self.panel_document("clip-observations", receipt_hash))
        if content is None:
            return None
        payload = json.loads(content)
        if not isinstance(payload, dict):
            raise ValueError("panel clip observation payload is invalid")
        identity = dict(payload)
        record_hash = identity.pop("record_hash", None)
        if (
            payload.get("receipt_hash") != receipt_hash
            or not isinstance(record_hash, str)
            or scoped_payload_digest(identity, "record_hash", record_hash, digest=canonical_hash)
            != record_hash
        ):
            raise ValueError("panel clip observation identity is invalid")
        return payload

    @staticmethod
    def _verify_panel_preprocessing_marker(
        payload: object, panel_content_hash: str
    ) -> dict[str, object]:
        if not isinstance(payload, dict):
            raise ValueError("panel preprocessing marker payload is invalid")
        marker_hash = str(payload.get("marker_hash", ""))
        if not _matches_binding_digest(payload, "marker_hash", marker_hash):
            raise ValueError("panel preprocessing marker identity is invalid")
        if payload.get("panel_content_hash") != panel_content_hash:
            raise ValueError("panel preprocessing marker does not name this panel")
        return payload

    def _same_panel_preprocessing_method(
        self,
        sealed: Mapping[str, object],
        proposed: Mapping[str, object],
        *,
        panel_content_hash: str,
    ) -> bool:
        exact = ("recipe_id", "recipe_hash", "implementation_id", "panel_binding_hash")
        if any(sealed.get(field) != proposed.get(field) for field in exact):
            return False
        roles = {
            "catalog_hash": "feature_engine.preprocessing_catalog",
            "implementation_binding_hash": (
                f"feature_engine.preprocessing_implementation.{sealed.get('recipe_id')}"
            ),
        }
        rotated = {field for field in roles if sealed.get(field) != proposed.get(field)}
        before_ref = sealed.get("preprocessing_binding_hash")
        after_ref = proposed.get("preprocessing_binding_hash")
        if not rotated:
            return before_ref == after_ref
        for field in rotated:
            before = sealed.get(field)
            if not isinstance(before, str) or latest(roles[field], before) != proposed.get(field):
                return False

        self._verify_panel_preprocessing_marker(sealed, panel_content_hash)
        # The enclosing hashes rotate with their children. Verify both sealed bindings and
        # compare all their other fields, including the policy hash that the marker omits.
        if not isinstance(before_ref, str) or not isinstance(after_ref, str):
            return False
        bindings = []
        for ref, marker in ((before_ref, sealed), (after_ref, proposed)):
            binding = self.load_panel_preprocessing_binding(ref)
            if binding is None or any(
                binding.get(field) != marker.get(field) for field in (*exact, *roles)
            ):
                return False
            if "implementation_binding_hash" in rotated:
                implementation = binding.get("implementation")
                if (
                    not isinstance(implementation, dict)
                    or implementation.get("implementation_id") != marker.get("implementation_id")
                    or not _matches_binding_digest(
                        implementation,
                        "implementation_binding_hash",
                        marker.get("implementation_binding_hash"),
                    )
                ):
                    return False
            bindings.append(binding)
        changed_fields = {"binding_hash", *rotated}
        if "implementation_binding_hash" in rotated:
            changed_fields.add("implementation")
        old, new = bindings
        return {field: value for field, value in old.items() if field not in changed_fields} == {
            field: value for field, value in new.items() if field not in changed_fields
        }

    def publish_panel_preprocessing_marker(
        self, *, payload: Mapping[str, object], panel_content_hash: str
    ) -> ArtifactDescriptor:
        """Publish the terminal marker that makes a Panel's method reachable.

        Keyed by ``panel_content_hash`` -- the Panel that was actually built -- so a
        reader holding a published Panel resolves it directly instead of scanning,
        and a rebuild producing identical content is idempotent. Keying by the
        panel *binding* would collide: one binding can be rebuilt over a different
        session coverage, and a second marker under one key would let write order
        decide which method the Panel is said to have used.
        """
        self._require_hash(panel_content_hash)
        marker_hash = str(payload.get("marker_hash", ""))
        self._require_hash(marker_hash)
        identity = dict(payload)
        if identity.pop("marker_hash", None) != marker_hash or (
            canonical_hash(identity) != marker_hash
        ):
            raise ValueError("panel preprocessing marker identity is invalid")
        name = self.panel_document("preprocessing-markers", panel_content_hash)
        marker_bytes = self.panel_files.read(name)
        if marker_bytes is not None:
            # One Panel content can legitimately be produced by more than one
            # build -- a full materialization and a later incremental replay
            # reach the same rows while doing different amounts of work, so
            # their clipping receipts differ. What may *not* differ is which
            # method produced it. The first marker therefore stands, and a
            # rewrite is refused only when it disagrees about the method.
            metadata_hash = blake3_digest(marker_bytes)
            existing = json.loads(marker_bytes)
            if not self._same_panel_preprocessing_method(
                existing, payload, panel_content_hash=panel_content_hash
            ):
                raise ValueError("panel preprocessing marker contradicts the sealed method")
            marker_hash = str(existing["marker_hash"])
        else:
            marker_bytes = canonical_json(payload, ensure_ascii=False).encode("utf-8")
            metadata_hash = self.panel_files.write_sealed(name, marker_bytes)
        return ArtifactDescriptor(
            kind="panel-preprocessing-marker",
            content_hash=marker_hash,
            metadata_hash=metadata_hash,
            uri=f"playpen://feature-panel/preprocessing-marker/{panel_content_hash}",
        )

    def load_panel_preprocessing_marker(self, panel_content_hash: str) -> dict[str, object] | None:
        """Load a panel preprocessing marker, retaining explicit legacy absence.

        Resolve one Panel's preprocessing marker, or ``None`` for a Panel built
        before the method seam existed. Absence is legacy readback, never a pass.
        """
        content = self.panel_files.read(
            self.panel_document("preprocessing-markers", panel_content_hash)
        )
        if content is None:
            return None
        return self._verify_panel_preprocessing_marker(json.loads(content), panel_content_hash)

    def load_feature_panel_semantic_index(self, uri: str) -> dict[str, object]:
        """Read a semantic index and verify its URI-bound canonical identity.

        Args:
            uri: Artifact URI in the method's declared category.

        Returns:
            Verified semantic-index mapping.

        Raises:
            ValueError: The URI category, mapping, cursor or content identity is invalid.
            FileNotFoundError: The addressed artifact is missing.
        """
        prefix = "playpen://feature-panel/semantic-index/"
        if not uri.startswith(prefix):
            raise ValueError("unsupported feature panel semantic index URI")
        index_hash = uri[len(prefix) :]
        content = self.panel_files.read(self.panel_document("semantic-index", index_hash))
        if content is None:
            raise FileNotFoundError("feature panel semantic index is missing")
        payload = json.loads(content)
        if not isinstance(payload, dict):
            raise ValueError("feature panel semantic index payload is invalid")
        identity = dict(payload)
        if identity.pop("index_hash", None) != index_hash or _breaks_seal(
            identity, "index_hash", index_hash
        ):
            raise ValueError("feature panel semantic index content is invalid")
        return payload

    def feature_panel_semantic_indices(
        self, panel_snapshot_hash: str | None = None
    ) -> Iterator[tuple[dict[str, object], str]]:
        """Each published semantic index, or those of one Panel snapshot, verified as it is read,
        with its URI, in the order of their names: a caller keeps only the ones it needs."""
        files, category = self.panel_files, "semantic-index"
        named = (
            files.names(category)
            if panel_snapshot_hash is None
            else files.about(category, panel_snapshot_hash)
        )
        for name in named:
            index_hash = blake3_from_filename(name.removesuffix(".json"))
            if index_hash is None or not name.endswith(".json"):
                continue
            uri = self.feature_panel_semantic_index_uri(index_hash)
            index = self.load_feature_panel_semantic_index(uri)
            if panel_snapshot_hash in {None, index.get("panel_snapshot_hash")}:
                yield index, uri

    def find_feature_panel_semantic_index(
        self, *, panel_snapshot_hash: str
    ) -> tuple[dict[str, object], str] | None:
        """Find the unique immutable index for one panel snapshot."""
        self._require_hash(panel_snapshot_hash)
        matches = [*self.feature_panel_semantic_indices(panel_snapshot_hash)]
        if len(matches) > 1:
            raise ValueError("panel snapshot has multiple semantic indices")
        return matches[0] if matches else None

    def publish_feature_panel_lifecycle_projection(
        self, *, snapshots: Sequence[Mapping[str, object]]
    ) -> str:
        """Atomically publish the read-side lifecycle gate maintained by the host.

        The projection contains no matrix data or physical paths.  Factor
        Research may consult it before opening an immutable snapshot without
        gaining access to mutable DuckDB authority.
        """
        normalized: list[dict[str, object]] = []
        seen: set[str] = set()
        for item in snapshots:
            snapshot_hash = str(item.get("snapshot_hash", ""))
            self._require_hash(snapshot_hash)
            if snapshot_hash in seen:
                raise ValueError("feature panel lifecycle projection has duplicate snapshots")
            seen.add(snapshot_hash)
            lifecycle = str(item.get("lifecycle", ""))
            if lifecycle not in {"ACTIVE", "SUPERSEDED", "QUARANTINED"}:
                raise ValueError("feature panel snapshot lifecycle is invalid")
            reason = item.get("reason")
            if reason is not None and (not isinstance(reason, str) or not reason.strip()):
                raise ValueError("feature panel snapshot lifecycle reason is invalid")
            physical_availability = str(item.get("physical_availability", "AVAILABLE"))
            if physical_availability not in {
                "AVAILABLE",
                "EVICTED_BY_RETENTION",
                "MISSING_OR_TAMPERED",
            }:
                raise ValueError("feature panel snapshot physical availability is invalid")
            eviction_plan_hash = item.get("eviction_plan_hash")
            if (physical_availability == "EVICTED_BY_RETENTION") != (
                isinstance(eviction_plan_hash, str) and is_blake3(eviction_plan_hash)
            ):
                raise ValueError("feature panel snapshot eviction evidence is incomplete")
            if lifecycle == "ACTIVE" and physical_availability != "AVAILABLE":
                raise ValueError("active feature panel snapshot must remain physically available")
            normalized.append(
                {
                    "snapshot_hash": snapshot_hash,
                    "lifecycle": lifecycle,
                    "reason": reason,
                    "physical_availability": physical_availability,
                    "eviction_plan_hash": eviction_plan_hash,
                }
            )
        identity = {
            "kind": "FeaturePanelSnapshotLifecycleProjection",
            "snapshots": sorted(normalized, key=lambda item: str(item["snapshot_hash"])),
        }
        projection_hash = canonical_hash(identity, ensure_ascii=False)
        payload = {**identity, "projection_hash": projection_hash}
        serialized = canonical_json(payload, ensure_ascii=False).encode("utf-8")
        target = self._feature_panel_lifecycle_path()
        if target.is_file():
            content = held_digest(target)
            if content is not None:
                with verified_model_file_seal(
                    target, ArtifactResolver, "projection_hash", projection_hash, content
                ) as unchanged:
                    if unchanged and held_digest(target) == content:
                        return projection_hash
            try:
                if target.read_bytes() == serialized:
                    return projection_hash
            except FileNotFoundError:
                pass
        target.parent.mkdir(parents=True, exist_ok=True)
        write_sealed_file(
            target, serialized, model_seal=(ArtifactResolver, "projection_hash", projection_hash)
        )
        return projection_hash

    def feature_panel_snapshot_lifecycle(self, manifest_uri: str) -> dict[str, object]:
        """Return the verified lifecycle entry for one snapshot URI."""
        snapshot_hash = self._hash_from_uri(manifest_uri, "manifests")
        for item in self.feature_panel_snapshot_lifecycles():
            if item.get("snapshot_hash") == snapshot_hash:
                return item
        raise ValueError("feature panel snapshot has no lifecycle admission")

    def feature_panel_snapshot_lifecycles(self) -> tuple[dict[str, object], ...]:
        """Read the verified snapshot lifecycle projection in one pass."""
        payload = self._load_feature_panel_lifecycle_projection()
        snapshots = payload.get("snapshots")
        if not isinstance(snapshots, list):
            raise ValueError("feature panel lifecycle projection has no snapshot catalog")
        return tuple(item for item in snapshots if isinstance(item, dict))

    def inspect_feature_panel_snapshot(self, manifest_uri: str) -> dict[str, object]:
        """Return only the safe summary; no path or matrix crosses the boundary."""
        snapshot_hash = self._hash_from_uri(manifest_uri, "manifests")
        payload = self._load_feature_panel_manifest(snapshot_hash)
        summary = payload.get("safe_summary")
        if not isinstance(summary, dict):
            raise ValueError("feature panel manifest has no safe summary")
        return dict(summary)

    def load_feature_panel_manifest(self, manifest_uri: str) -> dict[str, object]:
        """Load a verified manifest for trusted read-side infrastructure.

        Agents and the Front Desk must use :meth:`inspect_feature_panel_snapshot`
        instead.  This method exposes chunk references, never physical paths.
        """
        payload, _ = self._admitted_panel_manifest(manifest_uri, wire_digest=False)
        return payload

    def _admitted_panel_manifest(
        self, manifest_uri: str, *, wire_digest: bool
    ) -> tuple[dict[str, object], str | None]:
        """Read the semantic manifest and its requested physical fact off the same bytes."""
        snapshot_hash = self._hash_from_uri(manifest_uri, "manifests")
        content = self.panel_manifest_bytes(snapshot_hash)
        physical = blake3_digest(content) if wire_digest else None

        def verify() -> dict[str, object]:
            payload = json.loads(content.decode("utf-8"))
            if not isinstance(payload, dict) or payload.get("snapshot_hash") != snapshot_hash:
                raise ValueError("feature panel manifest content does not match requested URI")
            identity = dict(payload)
            identity.pop("snapshot_hash", None)
            if feature_panel_manifest_identity(identity, ensure_ascii=False) != snapshot_hash:
                raise ValueError("feature panel manifest payload hash is invalid")
            return payload

        payload = verified_request_value(
            (_PANEL_MANIFEST_SEAL, self._root, snapshot_hash, content),
            verify,
            nbytes=len(content),
            copy_mutable=True,
            _request_only=True,
        )
        return payload, physical

    @staticmethod
    def _require_hash(value: str) -> None:
        if not is_blake3(value):
            raise ValueError("artifact content hash must be tagged BLAKE3")

    def panel_manifest_bytes(self, snapshot_hash: str) -> bytes:
        """The manifest's bytes as they are kept, its identity not worked out again."""
        content = self.panel_files.read(self.panel_document("manifests", snapshot_hash))
        if content is None:
            raise FileNotFoundError("content-addressed feature panel manifest is missing")
        return content

    def _load_feature_panel_manifest(self, snapshot_hash: str) -> dict[str, object]:
        payload = json.loads(self.panel_manifest_bytes(snapshot_hash))
        if not isinstance(payload, dict) or payload.get("snapshot_hash") != snapshot_hash:
            raise ValueError("feature panel manifest content does not match requested URI")
        return payload

    def _load_feature_panel_lifecycle_projection(self) -> dict[str, object]:
        path = self._feature_panel_lifecycle_path()
        if not path.is_file():
            raise FileNotFoundError("feature panel lifecycle projection is missing")
        body, content = verified_bytes(path)
        payload = json.loads(body)
        if not isinstance(payload, dict):
            raise ValueError("feature panel lifecycle projection is invalid")
        claimed_hash = str(payload.get("projection_hash"))
        # The writer's seal names these exact bytes; other bytes re-prove their identity once.
        with verified_model_file_seal(
            path, ArtifactResolver, "projection_hash", claimed_hash, content
        ) as sealed:
            if not sealed:
                identity = dict(payload)
                identity.pop("projection_hash", None)
                if claimed_hash != canonical_hash(identity, ensure_ascii=False):
                    raise ValueError("feature panel lifecycle projection hash is invalid")
                record_model_file_seal(
                    path, ArtifactResolver, "projection_hash", claimed_hash, content
                )
        return payload

    @staticmethod
    def _hash_from_uri(uri: str, category: str) -> str:
        prefix = f"playpen://feature-panel/{category}/"
        if not uri.startswith(prefix):
            raise ValueError("unsupported feature panel artifact URI")
        content_hash = uri[len(prefix) :]
        ArtifactResolver._require_hash(content_hash)
        return content_hash
