"""Trusted, content-addressed artifact publication for one local workspace."""

from __future__ import annotations

import json
import shutil
import stat
from collections.abc import Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import cast
from uuid import uuid4

from alphalattice.capabilities.domain_contracts.bounded_memo import stage_digest
from alphalattice.capabilities.domain_contracts.identity import canonical_hash, canonical_json
from alphalattice.capabilities.domain_contracts.identity_successors import latest
from alphalattice.capabilities.domain_contracts.persistence import replace_with_retry
from alphalattice.capabilities.domain_contracts.sealing import scoped_payload_digest
from alphalattice.control.workspace_runtime.content_store import verified_request_value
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


ADJUSTED_RETURN_CHAIN = "adjusted-return-chain"
"""The stage slot of an adjusted-return revision chain's identity: its builder, its publisher and
its readers hash the same deltas once per stage."""


def _verify_adjusted_return_deltas(deltas: Sequence[object]) -> list[str]:
    """Verify the deltas and return their semantic identities in order."""
    hashes: list[str] = []
    for value in deltas:
        if not isinstance(value, Mapping):
            raise ValueError("adjusted-return revision delta is invalid")
        identity = dict(value)
        semantic_hash = identity.pop("semantic_hash", None)
        if not isinstance(semantic_hash, str) or _breaks_seal(
            identity, "semantic_hash", semantic_hash
        ):
            raise ValueError("adjusted-return revision delta identity is invalid")
        hashes.append(semantic_hash)
    return hashes


def _require_adjusted_return_chain(hashes: list[str], chain_hash: str) -> None:
    sealed = stage_digest((ADJUSTED_RETURN_CHAIN, tuple(hashes)), hashes, canonical_hash)
    if sealed != chain_hash:
        raise ValueError(
            f"adjusted-return semantic revision part identity is invalid: {chain_hash}"
        )


def _adjusted_return_revision_suffix(
    deltas: Sequence[object], hashes: list[str], previous: list[object]
) -> tuple[list[object], list[list[int]]] | None:
    """Reference retained deltas, with adjacent positions sharing one range."""
    positions = {
        cast(Mapping[str, object], row)["semantic_hash"]: i for i, row in enumerate(previous)
    }
    new: list[object] = []
    ranges: list[list[int]] = []
    for delta, digest in zip(deltas, hashes, strict=True):
        position = positions.get(digest)
        if position is None:
            position = len(previous) + len(new)
            new.append(delta)
        if ranges and ranges[-1][1] == position:
            ranges[-1][1] += 1
        else:
            ranges.append([position, position + 1])
    return (new, ranges) if len(new) < len(deltas) else None


def _adjusted_return_revision_order[T](
    rows: list[T], ranges: object, cursor: int, name: str
) -> list[T]:
    """Assemble the cited order within the predecessor and this part's additions."""
    if not isinstance(ranges, list):
        raise ValueError(f"adjusted-return semantic revision part ranges are invalid: {name}")
    ordered: list[T] = []
    for extent in ranges:
        if not isinstance(extent, list) or len(extent) != 2:
            raise ValueError(f"adjusted-return semantic revision part range is invalid: {name}")
        start, end = extent
        if (
            type(start) is not int
            or type(end) is not int
            or not 0 <= start < end <= len(rows)
            or len(ordered) + end - start > cursor
        ):
            raise ValueError(f"adjusted-return semantic revision part range is invalid: {name}")
        if len(ranges) == 1 and start == 0 and end == len(rows):
            return rows
        ordered.extend(rows[start:end])
    return ordered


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
    _ADJUSTED_RETURN_REVISION_POINTER = "adjusted-return-semantic-revision-current.json"
    _PLUGIN_RESULT_KIND = "plugin-result"

    def __init__(self, root: Path) -> None:
        """Bind trusted artifact resolution to one resolved store root.

        Args:
            root: Workspace or store root used by this owner.
        """
        self._root = root.resolve()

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

    def _feature_panel_manifest_path(self, content_hash: str) -> Path:
        self._require_hash(content_hash)
        return (
            self._root
            / self._FEATURE_PANEL_ROOT
            / "manifests"
            / f"{blake3_filename(content_hash)}.json"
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

    def _feature_panel_semantic_index_path(self, content_hash: str) -> Path:
        self._require_hash(content_hash)
        return (
            self._root
            / self._FEATURE_PANEL_ROOT
            / "semantic-index"
            / f"{blake3_filename(content_hash)}.json"
        )

    def _feature_panel_lifecycle_path(self) -> Path:
        return self._root / self._FEATURE_PANEL_ROOT / self._FEATURE_PANEL_LIFECYCLE

    def _adjusted_return_revision_path(self, chain_hash: str) -> Path:
        self._require_hash(chain_hash)
        return (
            self._root
            / self._DATA_OPERATIONS_ROOT
            / "adjusted-return-semantic-revisions"
            / f"{blake3_filename(chain_hash)}.json"
        )

    def _adjusted_return_revision_pointer_path(self) -> Path:
        return self._root / self._DATA_OPERATIONS_ROOT / self._ADJUSTED_RETURN_REVISION_POINTER

    @staticmethod
    def adjusted_return_semantic_revision_uri(chain_hash: str) -> str:
        """Construct a path-free adjusted-return semantic revision address.

        Args:
            chain_hash: Canonical identity of the ordered semantic-delta hash chain.

        Returns:
            Adjusted-return semantic revision URI; address construction does not validate the stored
            artifact.
        """
        return f"playpen://data-operations/adjusted-return-semantic-revisions/{chain_hash}"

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
        target = self._feature_panel_semantic_index_path(index_hash)
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            if target.read_bytes() != serialized:
                raise ValueError("feature panel semantic index identity was reused")
            metadata_hash = tagged_blake3(integrity_blake3(serialized))
        else:
            metadata_hash = write_sealed_file(target, serialized, published=True, durable=False)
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

    def _panel_preprocessing_binding_path(self, binding_hash: str) -> Path:
        self._require_hash(binding_hash)
        return (
            self.root
            / self._FEATURE_PANEL_ROOT
            / "preprocessing-bindings"
            / f"{blake3_filename(binding_hash)}.json"
        )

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
        target = self._panel_preprocessing_binding_path(binding_hash)
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            # Content-addressed, so identical bytes are the only lawful rewrite and a
            # true collision is the only way to reach the raise.
            if target.read_bytes() != serialized:  # pragma: no cover - hash collision only
                raise ValueError("panel preprocessing binding identity was reused")
            metadata_hash = tagged_blake3(integrity_blake3(serialized))
        else:
            metadata_hash = write_sealed_file(target, serialized, published=True, durable=False)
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
        target = self._panel_preprocessing_binding_path(binding_hash)
        if not target.is_file():
            return None
        payload = json.loads(target.read_text(encoding="utf-8"))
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

    def _panel_clipping_evidence_path(self, evidence_hash: str) -> Path:
        return (
            self.root
            / self._FEATURE_PANEL_ROOT
            / "clipping-evidence"
            / f"{blake3_filename(evidence_hash)}.json"
        )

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
        target = self._panel_clipping_evidence_path(evidence_hash)
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            if target.read_bytes() != serialized:
                raise ValueError("panel clipping evidence identity was reused")
            metadata_hash = tagged_blake3(integrity_blake3(serialized))
        else:
            metadata_hash = write_sealed_file(target, serialized, published=True, durable=False)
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
        target = self._panel_clipping_evidence_path(evidence_hash)
        if not target.is_file():
            raise FileNotFoundError("panel clipping evidence is missing")
        payload = json.loads(target.read_text(encoding="utf-8"))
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

    def _panel_clip_observation_path(self, receipt_hash: str) -> Path:
        self._require_hash(receipt_hash)
        return (
            self.root
            / self._FEATURE_PANEL_ROOT
            / "clip-observations"
            / f"{blake3_filename(receipt_hash)}.json"
        )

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
        target = self._panel_clip_observation_path(receipt_hash)
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            # The receipt hashes the binding, the availability and the
            # admission of the batch, and the observations are a deterministic
            # function of the same arrays; a different document under the same
            # receipt is a contradiction, not a rewrite.
            if target.read_bytes() != serialized:
                raise ValueError("panel clip observation receipt was reused")
            metadata_hash = tagged_blake3(integrity_blake3(serialized))
        else:
            metadata_hash = write_sealed_file(target, serialized, published=True, durable=False)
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
        target = self._panel_clip_observation_path(receipt_hash)
        if not target.is_file():
            return None
        payload = json.loads(target.read_text(encoding="utf-8"))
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

    def _panel_preprocessing_marker_path(self, panel_content_hash: str) -> Path:
        return (
            self.root
            / "feature-panel"
            / "preprocessing-markers"
            / f"{blake3_filename(panel_content_hash)}.json"
        )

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
        target = self._panel_preprocessing_marker_path(panel_content_hash)
        if target.exists():
            # One Panel content can legitimately be produced by more than one
            # build -- a full materialization and a later incremental replay
            # reach the same rows while doing different amounts of work, so
            # their clipping receipts differ. What may *not* differ is which
            # method produced it. The first marker therefore stands, and a
            # rewrite is refused only when it disagrees about the method.
            marker_bytes, metadata_hash = verified_bytes(target)
            existing = json.loads(marker_bytes)
            if not self._same_panel_preprocessing_method(
                existing, payload, panel_content_hash=panel_content_hash
            ):
                raise ValueError("panel preprocessing marker contradicts the sealed method")
            marker_hash = str(existing["marker_hash"])
        else:
            marker_bytes = canonical_json(payload, ensure_ascii=False).encode("utf-8")
            target.parent.mkdir(parents=True, exist_ok=True)
            metadata_hash = write_sealed_file(target, marker_bytes, published=True)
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
        target = self._panel_preprocessing_marker_path(panel_content_hash)
        if not target.is_file():
            return None
        return self._verify_panel_preprocessing_marker(
            json.loads(target.read_text(encoding="utf-8")), panel_content_hash
        )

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
        target = self._feature_panel_semantic_index_path(index_hash)
        if not target.is_file():
            raise FileNotFoundError("feature panel semantic index is missing")
        payload = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("feature panel semantic index payload is invalid")
        identity = dict(payload)
        if identity.pop("index_hash", None) != index_hash or _breaks_seal(
            identity, "index_hash", index_hash
        ):
            raise ValueError("feature panel semantic index content is invalid")
        return payload

    def feature_panel_semantic_indices(self) -> Iterator[tuple[dict[str, object], str]]:
        """Each published semantic index, verified as it is read, with its URI, in file-name
        order: a caller keeps only the ones it needs."""
        root = self._root / self._FEATURE_PANEL_ROOT / "semantic-index"
        for path in sorted(root.glob("*.json")) if root.is_dir() else ():
            index_hash = blake3_from_filename(path.stem)
            if index_hash is None:
                continue
            uri = self.feature_panel_semantic_index_uri(index_hash)
            yield self.load_feature_panel_semantic_index(uri), uri

    def find_feature_panel_semantic_index(
        self, *, panel_snapshot_hash: str
    ) -> tuple[dict[str, object], str] | None:
        """Find the unique immutable index for one panel snapshot."""
        self._require_hash(panel_snapshot_hash)
        matches = [
            (payload, uri)
            for payload, uri in self.feature_panel_semantic_indices()
            if payload.get("panel_snapshot_hash") == panel_snapshot_hash
        ]
        if len(matches) > 1:
            raise ValueError("panel snapshot has multiple semantic indices")
        return matches[0] if matches else None

    def publish_adjusted_return_semantic_revision(
        self,
        *,
        payload: Mapping[str, object],
        chain_hash: str,
        previous: tuple[dict[str, object], str] | None = None,
    ) -> ArtifactDescriptor:
        """Publish the ledger's new deltas and move its pointer last.

        The caller carries the verified previous payload and its stored byte digest.
        Its deltas are referenced in the exact order this revision requires. A ledger
        with no retained deltas starts a standalone body under its own hash.
        """
        self._require_hash(chain_hash)
        if payload.get("chain_hash") != chain_hash or "previous" in payload or "ranges" in payload:
            raise ValueError("adjusted-return revision chain hash does not match payload")
        deltas = payload.get("deltas")
        if not isinstance(deltas, Sequence) or isinstance(deltas, (str, bytes)):
            raise ValueError("adjusted-return revision deltas are invalid")
        delta_hashes = _verify_adjusted_return_deltas(deltas)
        if payload.get("cursor") != len(delta_hashes):
            raise ValueError("adjusted-return revision cursor is invalid")
        _require_adjusted_return_chain(delta_hashes, chain_hash)

        serialized = canonical_json(payload, ensure_ascii=False).encode("utf-8")
        target = self._adjusted_return_revision_path(chain_hash)
        target.parent.mkdir(parents=True, exist_ok=True)
        metadata_hash = blake3_digest(serialized)
        if target.exists():
            if previous is not None and previous[0].get("chain_hash") == chain_hash:
                existing = previous[0]
            else:
                existing, _ = self._read_adjusted_return_semantic_revision(chain_hash)
            if canonical_json(existing, ensure_ascii=False).encode("utf-8") != serialized:
                raise ValueError("adjusted-return revision identity was reused")
        else:
            body, stored_digest = serialized, metadata_hash
            if previous is not None:
                prior, prior_digest = previous
                prior_hash = str(prior["chain_hash"])
                retained = cast(list[object], prior["deltas"])
                suffix = _adjusted_return_revision_suffix(deltas, delta_hashes, retained)
                if suffix is not None:
                    additions, ranges = suffix
                    if not self._adjusted_return_revision_path(prior_hash).is_file():
                        raise ValueError(
                            f"adjusted-return semantic revision part is missing: {prior_hash}"
                        )
                    body = canonical_json(
                        dict(
                            payload,
                            previous={"chain_hash": prior_hash, "digest": prior_digest},
                            ranges=ranges,
                            deltas=additions,
                        ),
                        ensure_ascii=False,
                    ).encode("utf-8")
                    stored_digest = None
            write_sealed_file(target, body, digest=stored_digest, published=True, durable=False)

        pointer_payload = {
            "chain_hash": chain_hash,
            "cursor": len(delta_hashes),
            "uri": self.adjusted_return_semantic_revision_uri(chain_hash),
        }
        pointer = self._adjusted_return_revision_pointer_path()
        pointer.parent.mkdir(parents=True, exist_ok=True)
        pointer_bytes = json.dumps(pointer_payload, sort_keys=True, separators=(",", ":")).encode(
            "utf-8"
        )
        pointer_staged = pointer.with_name(f".{pointer.name}.{uuid4().hex}.tmp")
        pointer_staged.write_bytes(pointer_bytes)
        replace_with_retry(pointer_staged, pointer)
        pointer_staged.unlink(missing_ok=True)
        return ArtifactDescriptor(
            kind="adjusted-return-semantic-revision",
            content_hash=chain_hash,
            metadata_hash=metadata_hash,
            uri=self.adjusted_return_semantic_revision_uri(chain_hash),
        )

    def load_adjusted_return_semantic_revision(self, uri: str) -> dict[str, object]:
        """Read a semantic revision and verify every delta and the ordered chain.

        Args:
            uri: Artifact URI in the method's declared category.

        Returns:
            Verified ledger mapping, including its cursor and ordered deltas.

        Raises:
            ValueError: The URI category, mapping, cursor or content identity is invalid.
            FileNotFoundError: The addressed artifact is missing.
        """
        prefix = "playpen://data-operations/adjusted-return-semantic-revisions/"
        if not uri.startswith(prefix):
            raise ValueError("unsupported adjusted-return semantic revision URI")
        payload, _ = self._read_adjusted_return_semantic_revision(uri[len(prefix) :])
        return payload

    def _read_adjusted_return_semantic_revision(
        self, chain_hash: str
    ) -> tuple[dict[str, object], str]:
        """Prove the named parts, then the assembled semantic chain."""
        parts, digest = self._adjusted_return_revision_parts(chain_hash)
        payload = parts[0][1]
        rows: list[tuple[object, str]] = []
        for name, part in reversed(parts):
            values = part.get("deltas")
            cursor = part.get("cursor")
            if not isinstance(values, list) or type(cursor) is not int:
                raise ValueError(
                    f"adjusted-return semantic revision part cursor is invalid: {name}"
                )
            try:
                hashes = _verify_adjusted_return_deltas(values)
            except ValueError as error:
                raise ValueError(
                    f"adjusted-return semantic revision part {name}: {error}"
                ) from error
            rows.extend(zip(values, hashes, strict=True))
            if "previous" in part:
                rows = _adjusted_return_revision_order(rows, part.get("ranges"), cursor, name)
            if len(rows) != cursor:
                raise ValueError(
                    f"adjusted-return semantic revision part cursor is invalid: {name}"
                )
        _require_adjusted_return_chain([value for _, value in rows], chain_hash)
        payload.pop("previous", None)
        payload.pop("ranges", None)
        payload["deltas"] = [value for value, _ in rows]
        return payload, digest

    def _adjusted_return_revision_parts(
        self, chain_hash: str
    ) -> tuple[list[tuple[str, dict[str, object]]], str]:
        """Read newest to oldest, verifying each predecessor's stored bytes on the way."""
        parts: list[tuple[str, dict[str, object]]] = []
        seen: set[str] = set()
        head_digest = ""
        expected_digest = None
        name = chain_hash
        while name not in seen:
            seen.add(name)
            path = self._adjusted_return_revision_path(name)
            try:
                body, digest = verified_bytes(path)
                part = json.loads(body)
            except FileNotFoundError as error:
                message = f"adjusted-return semantic revision part is missing: {name}"
                if not parts:
                    raise FileNotFoundError(message) from error
                raise ValueError(message) from error
            except (OSError, ValueError) as error:
                raise ValueError(
                    f"adjusted-return semantic revision part is unreadable: {name}"
                ) from error
            if (
                not isinstance(part, dict)
                or part.get("chain_hash") != name
                or (expected_digest is not None and expected_digest != digest)
            ):
                raise ValueError(
                    f"adjusted-return semantic revision part identity is invalid: {name}"
                )
            if not parts:
                head_digest = digest
            parts.append((name, part))
            if "previous" not in part:
                return parts, head_digest
            previous = part["previous"]
            if not isinstance(previous, dict) or not (
                is_blake3(previous.get("chain_hash")) and is_blake3(previous.get("digest"))
            ):
                raise ValueError(
                    f"adjusted-return semantic revision part predecessor is invalid: {name}"
                )
            name, expected_digest = previous["chain_hash"], previous["digest"]
        raise ValueError(f"adjusted-return semantic revision part repeats: {name}")

    def load_current_adjusted_return_semantic_revision(self) -> dict[str, object]:
        """Resolve only the marker-last revision projection; never query mutable storage."""
        payload, _ = self.read_adjusted_return_semantic_revision_head()
        return payload

    def read_adjusted_return_semantic_revision_head(self) -> tuple[dict[str, object], str]:
        """Read the current revision and carry the byte seal of its stored head."""
        pointer = self._adjusted_return_revision_pointer_path()
        if not pointer.is_file():
            raise FileNotFoundError("adjusted-return semantic revision pointer is missing")
        payload = json.loads(pointer.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("adjusted-return semantic revision pointer is invalid")
        chain_hash = str(payload.get("chain_hash", ""))
        uri = str(payload.get("uri", ""))
        if uri != self.adjusted_return_semantic_revision_uri(chain_hash):
            raise ValueError("adjusted-return semantic revision pointer URI is invalid")
        try:
            revision, digest = self._read_adjusted_return_semantic_revision(chain_hash)
        except FileNotFoundError as error:
            raise ValueError(str(error)) from error
        if payload.get("cursor") != revision.get("cursor"):
            raise ValueError("adjusted-return semantic revision pointer cursor is invalid")
        return revision, digest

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
        payload = self._load_feature_panel_manifest(
            self._feature_panel_manifest_path(snapshot_hash), snapshot_hash
        )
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
        path = self._feature_panel_manifest_path(snapshot_hash)
        try:
            content, physical = verified_bytes(path) if wire_digest else (path.read_bytes(), None)
        except FileNotFoundError as error:
            raise FileNotFoundError(
                "content-addressed feature panel manifest is missing"
            ) from error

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
            (_PANEL_MANIFEST_SEAL, path, snapshot_hash, content),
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

    @staticmethod
    def _load_feature_panel_manifest(path: Path, snapshot_hash: str) -> dict[str, object]:
        if not path.is_file():
            raise FileNotFoundError("content-addressed feature panel manifest is missing")
        payload = json.loads(path.read_text(encoding="utf-8"))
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
