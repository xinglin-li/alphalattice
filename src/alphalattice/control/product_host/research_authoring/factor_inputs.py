"""Admit a local Factor input closure and prepare its existing authoring owners."""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import uuid
from collections.abc import Callable, Collection, Iterable, Mapping
from concurrent.futures import wait
from contextlib import ExitStack, closing, nullcontext
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Literal, Self, cast
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.bounded_memo import (
    stage_blake3_digest,
    stage_canonical_digest,
    stage_digest,
)
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.domain_contracts.persistence import (
    replace_durably,
    replace_with_retry,
)
from alphalattice.capabilities.domain_contracts.spans import spanned
from alphalattice.control.product_host.composition.application_session import (
    WorkspaceApplicationSession,
)
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceExperimentInput,
    ResearchWorkspaceManifest,
    read_research_workspace_manifest,
    update_research_workspace_manifest,
)
from alphalattice.control.product_host.storage.inventory import require_storage_capacity
from alphalattice.control.product_host.storage.retention import (
    require_available_input,
    restored_from_backup,
)
from alphalattice.control.task_control.scratch import own_task_scratch, task_scratch_directory
from alphalattice.control.task_control.upgrade import RETIRED_DIRECTORY, set_aside
from alphalattice.control.workspace_runtime.artifacts import (
    PANEL_LIFECYCLES,
    PANEL_PLACE,
    ArtifactResolver,
)
from alphalattice.control.workspace_runtime.content_store import (
    staging_directory,
    verified_source_value,
)
from alphalattice.control.workspace_runtime.database import open_workspace_database
from alphalattice.control.workspace_runtime.mutation_gate import WorkspaceMutationGate
from alphalattice.control.workspace_runtime.verified_facts import (
    carry_sealed_file_digest,
    file_fact,
    full_proof,
    published_body,
    record_file_fact,
    record_sealed_file,
    verified_file_digest,
)
from alphalattice.control.workspace_runtime.writer_lease import WorkspaceWriterLease
from alphalattice.foundation.causal_outcomes.execution.artifacts import PLACE as OUTCOMES_PLACE
from alphalattice.foundation.causal_outcomes.execution.contracts import (
    DevelopmentOnlyExecutionOutcomeManifest,
)
from alphalattice.foundation.causal_outcomes.execution.methods import (
    FIVE_SESSION_RECIPE_ID,
    ONE_SESSION_RECIPE_ID,
    TWENTY_ONE_SESSION_RECIPE_ID,
    build_installed_execution_outcome_method_catalog,
    build_installed_execution_outcome_publication_policy_catalog,
)
from alphalattice.foundation.causal_outcomes.execution.publication import (
    CausalExecutionOutcomePublisher,
)
from alphalattice.foundation.causal_outcomes.execution.readers import (
    CausalExecutionOutcomeDevelopmentReader,
    DevelopmentOnlyExecutionOutcomeReader,
)
from alphalattice.foundation.data_layer import history, inputs
from alphalattice.foundation.data_layer.backup import (
    backup_data_root,
    generation_reads,
    verify_data_root,
)
from alphalattice.foundation.data_layer.inputs import folder_files
from alphalattice.foundation.data_layer.named_files import FolderFiles, KeptFiles, NamedFiles
from alphalattice.foundation.data_layer.panel_storage import PanelInputProof, bind_panel_input
from alphalattice.foundation.data_layer.root import stage_sealed_copy
from alphalattice.foundation.data_layer.upgrade import Family
from alphalattice.foundation.factor_research.experiments.authoring import (
    FACTOR_EXPERIMENT_KIND,
    INSTALLED_REDUNDANCY_POLICIES,
    INSTALLED_SCREENING_POLICIES,
    FactorExperimentCompiler,
    FactorHorizon,
    FactorOutcomePreparation,
    factor_horizon,
    factor_inventory_from_panel_manifest,
)
from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
from alphalattice.foundation.feature_engine.panels.closure_artifacts import (
    PanelClosureArtifactStore,
)
from alphalattice.foundation.feature_engine.panels.closure_files import CLOSURE
from alphalattice.foundation.feature_engine.panels.logical_identity import (
    PanelLogicalArtifactStore,
    PanelLogicalIdentityPublisher,
)
from alphalattice.foundation.feature_engine.panels.reader import FeaturePanelReader
from alphalattice.foundation.feature_engine.producers.factors.registry import FeatureKernelRegistry
from alphalattice.foundation.feature_engine.storage.repositories import PanelStateRepository
from alphalattice.foundation.market_data_ops.sources.universe import (
    bootstrap_from_candidate_manifest_document,
)
from alphalattice.foundation.market_data_ops.storage import market_snapshots, world, world_reads
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.kernel import clock, storage
from alphalattice.kernel.execution import execution_port
from alphalattice.kernel.files import path_spelling, resolved_path
from alphalattice.kernel.identity import (
    BLAKE3_PATTERN,
    FileDigestTrust,
    Sealed,
    Stamp,
    blake3_filename,
    blake3_from_filename,
    is_blake3,
    record_sealed,
    seal_bytes,
)
from alphalattice.kernel.resources import current_allowed_logical_processors
from alphalattice.protocols.research_authoring.contracts import (
    AuthoringError,
    ResearchExperimentEnvelope,
    ResolvedResearchAuthority,
)

if TYPE_CHECKING:
    from alphalattice.control.research_program.authoring.workflow import (
        ResearchProgramWorkflow,
    )
    from alphalattice.foundation.factor_research.experiments.execution import (
        FactorExperimentExecutor,
    )
    from alphalattice.foundation.feature_engine.panels.development_input import (
        ResolvedDevelopmentFeatureInput,
    )

PROFILE = "us-current-index-research"


def _windows_long_path(path: Path) -> Path:
    """Use Windows extended paths without changing the workspace's recorded path."""
    if os.name != "nt":
        return path
    absolute = os.path.abspath(path)
    if absolute.startswith("\\\\?\\"):
        return Path(absolute)
    if absolute.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + absolute[2:])
    return Path("\\\\?\\" + absolute)


def _reported_path(path: Path) -> Path:
    """Return the ordinary Windows spelling of a path used for file I/O."""
    value = str(path)
    if os.name == "nt" and value.startswith("\\\\?\\UNC\\"):
        return Path("\\\\" + value[8:])
    if os.name == "nt" and value.startswith("\\\\?\\"):
        return Path(value[4:])
    return path


def confined(root: Path, relative: str) -> Path:
    """Resolve an explicit relative path and refuse workspace escape.

    Args:
        root: Explicit admitted confinement root.
        relative: Declared relative path.

    Returns:
        Resolved path beneath the root.

    Raises:
        AuthoringError: Path is absolute or resolves outside the workspace.
    """
    path = (root / relative).resolve()
    if Path(relative).is_absolute() or not path_spelling(path).is_relative_to(resolved_path(root)):
        raise AuthoringError("research_experiment.path_escapes_workspace")
    return path


def file_digest(path: Path) -> str:
    """The file's BLAKE3 identity, through the trust record: hashed only when its stamp changed.

    Args:
        path: Explicit file to read.

    Returns:
        Tagged BLAKE3 digest.
    """
    digest: str = verified_file_digest(path)
    return digest


_DIGEST_WORKERS = 4


_FileProof = tuple[str, Stamp]


def _stat_identity(stat: os.stat_result) -> tuple[int, int, int, int]:
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def _read_file_proofs(paths: tuple[Path, ...]) -> dict[Path, _FileProof | None]:
    """Hash each representative once, checking the same handle before and after."""
    try:
        initial = {path: os.stat(path) for path in paths}
    except FileNotFoundError as error:
        raise AuthoringError("research_experiment.input_file_unavailable") from error
    identities = {path: _stat_identity(stat) for path, stat in initial.items()}
    representative: dict[tuple[int, int, int, int], Path] = {}
    first_of = {
        path: representative.setdefault(key, path) if key[1] else path
        for path, key in identities.items()
    }

    def digest(path: Path) -> _FileProof | None:
        try:
            stream = path.open("rb")
        except FileNotFoundError as error:
            raise AuthoringError(
                "research_experiment.input_file_removed_during_verification"
            ) from error
        with stream as handle:
            stamp = FileDigestTrust.stamp(path, handle=handle)
            if stamp[:4] != identities[path]:
                return None
            answer = verified_file_digest(path, handle=handle)
            after = FileDigestTrust.stamp(path, handle=handle)
        if after == stamp:
            return answer, stamp
        return _same_bytes(path, (answer, stamp)) if after[:4] == stamp[:4] else None

    distinct = tuple(dict.fromkeys(first_of.values()))
    if len(distinct) <= 1:
        digests = {path: digest(path) for path in distinct}
    else:
        pool = execution_port().held_threads("factor-inputs", workers=_DIGEST_WORKERS)
        pending = {}
        try:
            for path in distinct:
                pending[path] = pool.submit(digest, path)
        finally:
            wait(pending.values())
        digests = {path: future.result(timeout=0) for path, future in pending.items()}
    return {path: digests[first_of[path]] for path in paths}


def _same_bytes(path: Path, proof: _FileProof) -> _FileProof | None:
    """The proof again when only the file's change time moved, else None.

    Making, removing or renaming a hard link moves the change time of every name of the file and
    never its bytes, and the Host's own views, doors and staging link the very files a plan
    proves, on other threads too. So a moved change time alone is settled by the bytes: one fresh
    read of the same file whose digest is the proof's keeps it, with the stamp it has now. A
    rewrite, even one that restores the modification time, reads other bytes and is refused."""
    try:
        with path.open("rb") as handle:
            stamp = FileDigestTrust.stamp(path, handle=handle)
            answer = FileDigestTrust.fresh_digest(path, handle=handle)
            after = FileDigestTrust.stamp(path, handle=handle)
    except FileNotFoundError as error:
        raise AuthoringError(
            "research_experiment.input_file_removed_during_verification"
        ) from error
    held = stamp[:4] == after[:4] == proof[1][:4]
    return (answer, after) if held and answer == proof[0] else None


def _file_proofs_match_paths(proofs: Mapping[Path, _FileProof | None]) -> bool:
    # Removing a hard link can change the surviving file's change time.
    # Check for removed paths before refusing any changed version.
    same = True
    for path, proof in proofs.items():
        try:
            current = path.stat()
            matches = (
                proof is not None
                and _stat_identity(current) == proof[1][:4]
                and (
                    (
                        FileDigestTrust.stamp(path) == proof[1]
                        if os.name == "nt"
                        else current.st_ctime_ns == proof[1][4]
                    )
                    or _same_bytes(path, proof) is not None
                )
            )
        except FileNotFoundError as error:
            raise AuthoringError(
                "research_experiment.input_file_removed_during_verification"
            ) from error
        same &= matches
    return same


def _proved_digests(proofs: Mapping[Path, _FileProof | None]) -> dict[Path, str]:
    digests = {}
    for path, proof in proofs.items():
        if proof is None:
            raise AuthoringError("research_experiment.input_file_replaced_during_verification")
        digests[path] = proof[0]
    return digests


def file_digests(paths: Iterable[Path], *, staged: bool = False) -> dict[Path, str]:
    """Return each digest only after every path still matches its worker's proof.

    `staged`: the paths are the binding's own private staged files, which the keeper links and
    nothing rewrites in place, so each proof names its file a published body for the scope and the
    keeper's read answers from it with no second hash, even inside the stamp's racy tick."""
    ordered = tuple(dict.fromkeys(paths))
    with storage.outside(*ordered):
        proofs = _read_file_proofs(ordered)
        if not _file_proofs_match_paths(proofs):
            raise AuthoringError("research_experiment.input_file_replaced_during_verification")
    digests = _proved_digests(proofs)
    if staged:
        for path, proof in proofs.items():
            if proof is not None:
                published_body(path, proof[0], stamp=proof[1])
    return digests


def _closed_files(root: Path) -> set[str]:
    """No unadmitted WAL, sidecar or link may change what an owner opens."""
    pending = [root]
    found: set[str] = set()
    while pending:
        directory = pending.pop()
        for path in directory.iterdir():
            if path.is_symlink() or path.is_junction():
                raise AuthoringError("research_experiment.input_link_not_admitted")
            if path.is_dir():
                pending.append(path)
            elif path.name != ".alphalattice-writer.lock":
                found.add(path.relative_to(root).as_posix())
    return found


class FactorInputBundle(BaseModel):  # type: ignore[misc]
    """Manifest-last local bytes, not new scientific authority."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    panel_snapshot_hash: str = Field(pattern=BLAKE3_PATTERN)
    outcome_snapshot_hash: str = Field(pattern=BLAKE3_PATTERN)
    sessions: tuple[date, ...]
    files: tuple[tuple[str, str], ...]
    database_snapshot_hash: str | None = Field(
        default=None, pattern=BLAKE3_PATTERN, exclude_if=lambda v: v is None
    )
    # A 0.2.7 file-bound bundle's manifest carries no binding version.
    binding_version: Literal[2, 3] | None = Field(default=None, exclude_if=lambda v: v is None)
    # A version 3 binding names the catalog selection it read and that selection's snapshot.
    market_selection_id: str | None = Field(
        default=None,
        pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$",
        exclude_if=lambda v: v is None,
    )
    market_catalog_snapshot: int | None = Field(
        default=None, gt=0, strict=True, exclude_if=lambda v: v is None
    )
    # A version 3 binding's sealed index, by what it holds (`market_snapshots.content_hash`): the
    # rows a reader of it reads, Feature values among them, without the engine file's padding.
    market_index_hash: str | None = Field(
        default=None, pattern=BLAKE3_PATTERN, exclude_if=lambda v: v is None
    )
    outcomes: tuple[tuple[str, str], ...] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    panel_source_workspace_id: str | None = Field(
        default=None, min_length=1, exclude_if=lambda v: v is None
    )
    panel_parts: tuple[PanelInputProof, ...] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    binding_hash: str = Field(pattern=BLAKE3_PATTERN)

    @classmethod
    def create(cls, **values: Any) -> Self:
        """Seal the exact Factor input bundle fields and file/session axes.

        Args:
            values: Explicit model fields excluding the generated self identity.

        Returns:
            Validated model with canonical binding_hash; construction grants no execution or
            publication authority.

        Raises:
            pydantic.ValidationError: Fields or declared consistency violate the concrete model.
        """
        draft = cls.model_construct(**values, binding_hash="0" * 64)
        identity = draft._binding_key()
        stage_digest(
            ("factor-bundle", identity),
            draft,
            lambda _: identity,
            snapshot=lambda bundle: bundle.model_dump_json(exclude={"binding_hash"}),
        )
        return cls(**values, binding_hash=identity)

    @property
    def market_selection(self) -> tuple[str, int] | None:
        """The catalog selection and snapshot a version 3 binding read, or None."""
        if self.market_selection_id is None or self.market_catalog_snapshot is None:
            return None
        return self.market_selection_id, self.market_catalog_snapshot

    def _binding_key(self) -> str:
        payload = self.model_dump(
            mode="json", exclude={"binding_hash", "panel_source_workspace_id", "panel_parts"}
        )
        if self.panel_parts is not None:
            payload["panel_parts"] = [list(part[:2]) for part in self.panel_parts]
        if self.market_selection is not None:
            # The selection is the index's identity. Its engine-file seal is held by the input
            # door along with this document, so nondeterministic DuckDB padding moves no binding.
            payload["files"] = [
                item for item in payload["files"] if item[0] != "market-data.duckdb"
            ]
        return str(stage_canonical_digest(payload))

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_identity(self) -> Self:
        """Require ordered unique nonempty sessions/files and exact bundle/database bindings.

        Returns:
            This contract after its declared consistency checks.

        Raises:
            AuthoringError: Session/file axis, canonical identity or the declared database digest
                differs.
        """
        if (
            not self.sessions
            or self.sessions != tuple(sorted(set(self.sessions)))
            or not self.files
            or self.files != tuple(sorted(set(self.files)))
            or len({p for p, _ in self.files}) != len(self.files)
            or self.binding_hash
            != stage_digest(
                ("factor-bundle", self.binding_hash),
                self,
                lambda bundle: bundle._binding_key(),
                snapshot=lambda bundle: bundle.model_dump_json(exclude={"binding_hash"}),
            )
        ):
            raise AuthoringError("research_experiment.input_manifest_invalid")
        if (self.binding_version is None) != (self.outcomes is None):
            raise AuthoringError("research_experiment.input_manifest_invalid")
        if (self.panel_source_workspace_id is None) != (self.panel_parts is None):
            raise AuthoringError("research_experiment.input_manifest_invalid")
        if self.panel_parts is not None and (
            not self.panel_parts
            or len({part[0] for part in self.panel_parts}) != len(self.panel_parts)
            or not all(is_blake3(digest) for part in self.panel_parts for digest in part[:3])
        ):
            raise AuthoringError("research_experiment.input_manifest_invalid")
        if (
            (self.market_selection_id is None) != (self.market_catalog_snapshot is None)
            or (self.binding_version == 3) != (self.market_selection is not None)
            or (self.market_index_hash is None) != (self.market_selection is None)
        ):
            raise AuthoringError("research_experiment.input_manifest_invalid")
        if self.market_selection is not None and (
            self.database_snapshot_hash is not None or "market-data.duckdb" not in dict(self.files)
        ):
            raise AuthoringError("research_experiment.input_database_binding_mismatch")
        if self.outcomes is not None and (
            not self.outcomes
            or self.outcomes != tuple(sorted(set(self.outcomes)))
            or len({artifact for artifact, _ in self.outcomes}) != len(self.outcomes)
            or any(
                not re.fullmatch(
                    r"[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}",
                    artifact,
                )
                or not is_blake3(content)
                for artifact, content in self.outcomes
            )
        ):
            raise AuthoringError("research_experiment.input_manifest_invalid")
        if (
            self.database_snapshot_hash is not None
            and dict(self.files).get("market-data.duckdb") != self.database_snapshot_hash
        ):
            raise AuthoringError("research_experiment.input_database_binding_mismatch")
        return self


def input_absent(error: BaseException) -> bool:
    """Whether a read failed because the binding, or a file of it, is not there: absent from the
    workspace's copies, or not kept on this data root (`data_layer.input_missing`)."""

    return isinstance(error, FileNotFoundError) or (
        isinstance(error, DataError)
        and error.failure.code in {"data_layer.input_missing", INPUT_NOT_IN_BACKUP}
    )


INPUT_NOT_IN_BACKUP: Final = "research_experiment.input_not_in_backup"
"""An earlier study's input, asked for in a workspace a backup gave back on a data root that never
held it."""


def read_factor_bundle(
    workspace: Path, binding_hash: str, *, verify: bool = True
) -> FactorInputBundle:
    """Reopen an exact admitted bundle and optionally verify its complete closed byte set.

    Args:
        workspace: Caller-owned admitted workspace.
        binding_hash: Exact lowercase bundle identity.
        verify: Whether to require availability, closed files and every recorded file/database
            digest.

    Returns:
        Identity-validated bundle; verify=False reads metadata without whole-file verification.

    Raises:
        AuthoringError: Identity/path, availability, closed file set or exact file/database bytes
            differ.
    """
    workspace = _windows_long_path(workspace)
    if not is_blake3(binding_hash):
        raise AuthoringError("research_experiment.input_hash_invalid")
    inputs = _inputs_root(workspace, binding_hash)
    root = confined(inputs, blake3_filename(binding_hash))
    manifest = confined(root, "manifest.json")
    index_path = _reported_path(root / "source" / "market-data.duckdb")
    if verify:
        # A fresh admission of this input supersedes anything already carried within the stage.
        carry_sealed_file_digest(index_path, None)

    def _manifest() -> tuple[bytes, FactorInputBundle]:
        # The bytes the bundle is validated from are the bytes handed back for the input door's
        # check: one read, under the verification center's observation of the manifest.
        document = manifest.read_bytes()
        return document, FactorInputBundle.model_validate_json(document)

    # Read and validated once per content through the verification center's record
    # (FileDigestTrust.identity): a later read of the same manifest takes the kept pair, a
    # replaced file is read again, and full proof reads the current bytes (EV2).
    try:
        manifest_bytes, bundle = verified_source_value(
            ("factor-bundle-manifest-v2", binding_hash),
            (manifest,),
            _manifest,
            nbytes=lambda held: len(held[0]),
            published_change=_bundle_source_changed,
        )
    except FileNotFoundError as error:
        raise FileNotFoundError(
            error.errno, error.strerror, str(_reported_path(manifest))
        ) from error
    if bundle.binding_hash != binding_hash:
        raise AuthoringError("research_experiment.input_manifest_identity_mismatch")
    selection = bundle.market_selection
    if selection is not None and not history.research_input_manifest_held(
        binding_hash, manifest_bytes
    ):
        raise AuthoringError("research_experiment.input_manifest_identity_mismatch")
    if verify:
        if selection is not None and not world_reads.market_selection_held(*selection):
            raise AuthoringError("research_experiment.input_market_selection_unavailable")
        source = confined(root, "source")
        absent = input_files_absent(source, bundle)
        for name in absent:
            require_available_input(workspace, _released_name(inputs, confined(source, name)))
        placed = _closed_files(source)
        if absent or not placed <= {name for name, _ in bundle.files}:
            raise AuthoringError("research_experiment.input_file_set_changed")
        database: Path | None = None
        if bundle.database_snapshot_hash is not None:
            database = confined(
                inputs,
                f"databases/{blake3_filename(bundle.database_snapshot_hash)}/market-data.duckdb",
            )
            if not database.is_file():
                require_available_input(workspace, _released_name(inputs, database))
                raise AuthoringError("research_experiment.input_database_unavailable")
        # What the folder has no file of is a document of the log, proved as it is read.
        targets = {name: confined(source, name) for name, _ in bundle.files if name in placed}
        # The bundle's sealed bytes are proved once per content through the verification
        # center's file-fact record: a later read, in any process, answers from it while every
        # source keeps its stamp; a replaced or changed source, or full proof, proves them again
        # (EV2). The key holds every seal the proof compares against, each member's and the
        # pooled database's, not the logical binding alone: a v3 binding omits the engine
        # file's seal.
        verified_source_value(
            ("factor-bundle-sealed-files-v2", bundle.files, bundle.database_snapshot_hash),
            (*targets.values(), *((database,) if database is not None else ())),
            lambda: _verify_sealed_files(bundle, targets, database),
            nbytes=0,
            published_change=_bundle_source_changed,
        )
        if bundle.market_index_hash is not None:
            carry_sealed_file_digest(index_path, dict(bundle.files)["market-data.duckdb"])
    return bundle


def _bundle_source_changed() -> AuthoringError:
    return AuthoringError("research_experiment.input_file_replaced_during_verification")


def _verify_sealed_files(
    bundle: FactorInputBundle, targets: Mapping[str, Path], database: Path | None
) -> None:
    """Each file the bundle names holds the bytes it seals, and its pooled database the snapshot
    it names (`read_factor_bundle`, `carried_binding_check`)."""
    digests = file_digests((*targets.values(), *((database,) if database else ())))
    expected = dict(bundle.files)
    if any(digests[target] != expected[name] for name, target in targets.items()):
        raise AuthoringError("research_experiment.input_file_tampered")
    if database is not None and digests[database] != bundle.database_snapshot_hash:
        raise AuthoringError("research_experiment.input_database_tampered")


def carried_binding_check(binding_hash: str, members: Mapping[str, Path]) -> None:
    """A copy's carried binding, before its open keeps it or logs the selection it names
    (`inputs.import_carried`): its document is a bundle sealed under `binding_hash`; its files
    are exactly those the bundle names, with the bytes it seals, as `read_factor_bundle` verifies
    them, but for its documents, which the log keeps by then; and its index holds the logical
    content `market_index_hash` names, the index's seal in the key. `members` maps each path
    under the binding's folder to its carried body."""
    document = members.get("manifest.json")
    if document is None:
        raise AuthoringError("research_experiment.input_manifest_identity_mismatch")
    try:
        bundle = FactorInputBundle.model_validate_json(document.read_bytes())
    except ValueError as error:
        raise AuthoringError("research_experiment.input_manifest_invalid") from error
    if bundle.binding_hash != binding_hash:
        raise AuthoringError("research_experiment.input_manifest_identity_mismatch")
    source = {
        relative.removeprefix("source/"): body
        for relative, body in members.items()
        if relative.startswith("source/")
    }
    named = dict(bundle.files)
    if not source.keys() <= named.keys() or not all(
        is_input_document(name) and history.document_kept(named[name])
        for name in named.keys() - source.keys()
    ):
        raise AuthoringError("research_experiment.input_file_set_changed")
    _verify_sealed_files(bundle, source, None)
    if bundle.market_index_hash is not None:
        index = source["market-data.duckdb"]
        # its freeze recorded the index's content; a full proof, or a copy no fact names, reads it
        held = None if full_proof() else file_fact(index, market_snapshots.CONTENT_FACT)
        if held is None:
            observed = os.stat(index)  # the version the read proves; a replaced file keeps nothing
            with closing(open_workspace_database(index, read_only=True)) as reader:
                (database,) = storage.first(reader.execute("SELECT current_database()"))
                held = market_snapshots.content_hash(
                    reader, database, scratch=task_scratch_directory()
                )
            if held == bundle.market_index_hash:
                record_file_fact(index, market_snapshots.CONTENT_FACT, held, stat=observed)
        if held != bundle.market_index_hash:
            raise AuthoringError("research_experiment.input_file_tampered")


def carried_binding_checker(workspace: Path) -> Callable[[str, Mapping[str, Path]], None]:
    """`carried_binding_check` for a Host's admission of the copy at `workspace`, before its
    session holds the writer lease: each check takes the lease, nonblocking, and spills in a
    scratch it covers, since only the lease's holder reclaims a scratch. A workspace another
    process writes is refused by name (`workspace_runtime.writer_already_owned`)."""

    def check(binding_hash: str, members: Mapping[str, Path]) -> None:
        lease = WorkspaceWriterLease.acquire(workspace)
        try:
            with own_task_scratch(workspace, uuid.uuid4(), str(uuid.uuid4())):
                carried_binding_check(binding_hash, members)
        finally:
            lease.close()

    return check


def is_input_document(name: str) -> bool:
    """Whether a file an input names is a document: a new input names it by its digest alone."""
    return name.startswith("artifacts/") and name.endswith(".json")


def input_files_absent(source: Path, bundle: FactorInputBundle) -> list[str]:
    """The files a bundle names that are neither in its folder nor documents the log keeps."""
    return [
        name
        for name, digest in bundle.files
        if not confined(source, name).is_file()
        and not (is_input_document(name) and history.document_kept(digest))
    ]


def factor_input_paths(workspace: Path, binding_hash: str) -> tuple[Path, Path]:
    """Resolve legacy inline and referenced snapshots through one path owner."""
    workspace = _windows_long_path(workspace)
    if not is_blake3(binding_hash):
        raise AuthoringError("research_experiment.input_hash_invalid")
    root = _inputs_root(workspace, binding_hash)
    place = confined(root, f"{blake3_filename(binding_hash)}/source")
    source = inputs.InputPath.of(place, root.frozen)
    # Referenced bundles expose a local alias of a sealed DB object. No alias
    # ever points at the mutable market database or another workspace.
    return source, source / "artifacts"


def factor_input_baseline(binding_hash: str) -> str:
    """The workspace-relative source of a bound Factor input."""
    return f"research-inputs/{blake3_filename(binding_hash)}/source"


def _released_name(inputs: Path, path: Path) -> str:
    """The name a 0.2.7 cleanup's receipt gives a released input file: its workspace path under
    `research-inputs/`, whichever store the binding is read from now."""
    return "research-inputs/" + path_spelling(path).relative_to(resolved_path(inputs)).as_posix()


def _inputs_root(workspace: Path, binding_hash: str) -> inputs.InputPath:
    """The folder laid out as `research-inputs/` that a binding is read from: its kept view on the
    data root (kernel.data_layer.inputs)."""
    try:
        root: inputs.InputPath = history.research_input_root(binding_hash, workspace)
    except DataError as error:
        if input_absent(error) and restored_from_backup(workspace):
            raise DataError(
                f"no backup holds the research input {binding_hash}", code=INPUT_NOT_IN_BACKUP
            ) from error
        raise
    return root


def _held_market_index(source: Path, snapshot: int) -> tuple[str, str] | None:
    """Return the logical and file seals of an already frozen, held input index."""
    binding = source.parent
    if source.name != "source" or binding.parent.name != "research-inputs":
        return None
    binding_hash = blake3_from_filename(binding.name)
    document = binding / "manifest.json"
    if binding_hash is None or not document.is_file():
        return None
    wire = document.read_bytes()
    original = FactorInputBundle.model_validate_json(wire)
    if original.market_selection is None:
        return None
    seal = dict(original.files).get("market-data.duckdb")
    if (
        original.binding_hash != binding_hash
        or not history.research_input_manifest_held(binding_hash, wire)
        or original.market_catalog_snapshot != snapshot
        or not world_reads.market_selection_held(*original.market_selection)
        or original.market_index_hash is None
        or seal is None
    ):
        raise AuthoringError("research_experiment.input_market_selection_unavailable")
    return original.market_index_hash, seal


def _copy_input(workspace: Path, source: Path, target: Path) -> Sealed | None:
    """Stage a local immutable Parquet by link where possible; copy mutable and remote inputs.
    A private copy carries its writer's seal. A link shares its source and is proved on read."""

    target.parent.mkdir(parents=True, exist_ok=True)
    if source.suffix == ".parquet" and resolved_path(source).is_relative_to(
        resolved_path(workspace)
    ):
        try:
            os.link(source, target)
            return None
        except OSError:  # another volume, or no links: a copy
            pass
    require_storage_capacity(workspace, additional_bytes=source.stat().st_size)
    with storage.outside(source):
        sealed: Sealed = stage_sealed_copy(source, target, preserve_metadata=True)
    return sealed


def _move_own(source: Path, target: Path, proof: _FileProof) -> Sealed:
    """Stage a file this binding wrote for itself and proved, which nothing else names: the file
    itself moves, so its bytes are neither copied nor read again."""
    with storage.outside(source, replacing=True):
        replace_durably(source, target)
    digest, stamp = proof[0], FileDigestTrust.stamp(target)
    if stamp[:4] != proof[1][:4]:
        raise AuthoringError("research_experiment.source_changed_during_binding")
    sealed = Sealed(digest, stamp)
    record_sealed_file(target, sealed, durable=False, observed_stamp=stamp)
    return sealed


def _share_bound_artifacts(
    workspace: Path,
    kept: Path,
    source_files: tuple[tuple[str, str], ...],
    bundle: FactorInputBundle,
) -> None:
    """Share bytes of sealed tables between the workspace and its verified binding."""
    sealed = dict(bundle.files)
    for relative, digest in source_files:
        if sealed.get(relative) != digest or not relative.endswith(".parquet"):
            continue
        local, body = confined(workspace, relative), confined(kept, relative)
        try:
            if not local.samefile(body):
                with staging_directory(local.parent) as pending:
                    alias = Path(pending) / local.name
                    os.link(body, alias)
                    replace_with_retry(alias, local)
        except OSError as error:
            # The binding stays readable when the filesystem cannot share an inode.
            logging.getLogger(__name__).warning("research_input.content_sharing_held: %s", error)


def logical_panel_owner(source: Path) -> PanelLogicalIdentityPublisher:
    """Compose the existing logical Panel identity publisher beneath an exact source root.

    Args:
        source: Explicit retained source workspace.

    Returns:
        Panel logical identity owner with its deterministic artifact store.
    """

    resolver = ArtifactResolver(source / "artifacts")
    return PanelLogicalIdentityPublisher(
        resolver=resolver, store=PanelLogicalArtifactStore(PanelClosureArtifactStore(resolver))
    )


def _logical_files(source: Path, snapshot: str) -> dict[str, bytes]:
    """This verified snapshot's closure by its files' names, never its current pointer."""

    closure = PanelClosureArtifactStore(ArtifactResolver(source / "artifacts"))
    store = PanelLogicalArtifactStore(closure)
    marker = store.marker_for_snapshot(snapshot)
    if marker is None:
        return {}
    logical_panel_owner(source).verify_snapshot(snapshot)
    if isinstance(closure.files, KeptFiles):
        return {}  # kept on the log: the staged copy's publisher writes this snapshot's closure
    refs = {
        "publication-markers": marker.marker_hash,
        "revisions": marker.logical_panel_hash,
        "semantic-indexes": marker.logical_semantic_index_hash,
        "derivation-bindings": marker.derivation_binding_hash,
        "physical-materializations": marker.physical_materialization_hash,
    }
    revision = closure.load_json(
        category="logical/revisions", content_hash=marker.logical_panel_hash
    )
    refs["content-manifests"] = str(revision["logical_manifest_hash"])
    refs["operational/snapshot-mappings"] = snapshot
    names = [f"logical/{kind}/{blake3_filename(one)}.json" for kind, one in refs.items()]
    return _documents(source, closure.files, CLOSURE, names)


def _documents(
    source: Path, files: NamedFiles, place: Path, names: Iterable[str]
) -> dict[str, bytes]:
    """The documents a store at `place` in the source names, by their paths there; one that is
    not there, or whose path leads out of the source, is refused."""
    found = {}
    for name in names:
        relative = f"{place.as_posix()}/{name}"
        confined(source, relative)
        content = files.read(name)
        if content is None:
            raise AuthoringError("research_experiment.source_changed_during_binding")
        found[relative] = content
    return found


def _refuse_links(source: Path, files: NamedFiles, place: Path, *categories: str) -> None:
    """Refuse a source whose folder a store looks through leads out of it: a folder of documents,
    or one of them, that is a link. The log's have no path."""
    if isinstance(files, FolderFiles):
        for category in categories:
            confined(source, f"{place.as_posix()}/{category}")
            for name in files.names(category):
                confined(source, f"{place.as_posix()}/{category}/{name}")


def compatible_factor_inputs(
    original: FactorInputBundle,
    candidate: FactorInputBundle,
    *,
    read_legacy: Callable[[str], Any] | None = None,
    read_catalog: Callable[[str], Any] | None = None,
) -> bool:
    """A mixed handoff is compatible only after the old and catalog rows compare equal."""

    def outcome_file(name: str) -> bool:
        return (
            name.startswith("artifacts/data-operations/execution-outcomes/")
            and "/chunks/" in name
            and name.endswith(".parquet")
        )

    if not (
        original.panel_snapshot_hash == candidate.panel_snapshot_hash
        and original.outcome_snapshot_hash == candidate.outcome_snapshot_hash
        and original.sessions == candidate.sessions
        and original.panel_source_workspace_id == candidate.panel_source_workspace_id
        and original.panel_parts == candidate.panel_parts
        and original.market_selection == candidate.market_selection
        and original.market_index_hash == candidate.market_index_hash
        and (
            original.market_selection is not None
            or dict(original.files).get("market-data.duckdb", original.database_snapshot_hash)
            == dict(candidate.files).get("market-data.duckdb", candidate.database_snapshot_hash)
        )
    ):
        return False
    if original.outcomes is None and candidate.outcomes is None:
        return {(p, h) for p, h in original.files if p != "market-data.duckdb"}.issubset(
            {(p, h) for p, h in candidate.files if p != "market-data.duckdb"}
        )
    if not {
        (p, h) for p, h in original.files if p != "market-data.duckdb" and not outcome_file(p)
    }.issubset(
        {(p, h) for p, h in candidate.files if p != "market-data.duckdb" and not outcome_file(p)}
    ):
        return False
    if original.outcomes is not None and candidate.outcomes is not None:
        return original.outcomes == candidate.outcomes
    if read_legacy is None or read_catalog is None:
        return False
    legacy = original if original.outcomes is None else candidate
    current = candidate if original.outcomes is None else original
    files: dict[str, str] = {}
    for name, _ in legacy.files:
        if not outcome_file(name):
            continue
        digest = blake3_from_filename(Path(name).stem)
        if digest is None or digest in files:
            return False
        files[digest] = name
    artifacts = {digest: artifact for artifact, digest in current.outcomes or ()}
    return (
        bool(files)
        and files.keys() == artifacts.keys()
        and all(
            (old := read_legacy(files[digest])) is not None
            and old.equals(read_catalog(artifacts[digest]).cast(old.schema))
            for digest in files
        )
    )


def bind_factor_inputs(
    *,
    workspace: Path,
    source: Path,
    input_id: str = "factor-development",
    panel_snapshot_hash: str | None = None,
    outcome_snapshot_hash: str | None = None,
    include_alpha_handoff: bool = False,
) -> ResearchWorkspaceExperimentInput:
    """Copy only the selected public-development input graph while both writers are stopped,
    its sealed index's spill in a scratch the workspace's lease covers."""
    workspace, source = workspace.resolve(), source.resolve()
    with ExitStack() as stack:
        for root in sorted({workspace, source}):
            lease = WorkspaceWriterLease.acquire(root, keep_facts=root == workspace)
            stack.callback(lease.close)
        stack.enter_context(own_task_scratch(workspace, uuid.uuid4(), str(uuid.uuid4())))
        return _bind_factor_inputs(
            workspace=_windows_long_path(workspace),
            source=_windows_long_path(source),
            input_id=input_id,
            panel_snapshot_hash=panel_snapshot_hash,
            outcome_snapshot_hash=outcome_snapshot_hash,
            include_alpha_handoff=include_alpha_handoff,
            # Both writers' leases are held, so this process is the only writer.
            gate=WorkspaceMutationGate(),
        )


@spanned("write", "factor_inputs")
def publish_prepared_factor_inputs(
    session: WorkspaceApplicationSession,
    task_id: UUID,
    *,
    input_id: str,
    panel_snapshot_hash: str,
    completed_at: datetime,
    bind_configuration: bool,
    claim: Callable[[ResearchWorkspaceManifest], None] | None = None,
) -> ResearchWorkspaceExperimentInput:
    """One Outcome/logical-Panel/bundle handoff for first use and later capture; `claim` records
    the Host's ownership of the manifest that binds it, under the gate before it is written."""

    task = session.task_control_registry.task(task_id)
    expected_kind = "workspace_preparation" if bind_configuration else "research_input_capture"
    if not session.writer_lease.held or task.task_kind != expected_kind:
        raise AuthoringError("research_experiment.preparation_writer_required")
    root = session.workspace
    manifest_ref = ArtifactResolver.feature_panel_manifest_uri(panel_snapshot_hash)
    outcome = CausalExecutionOutcomePublisher(
        store=MarketDataRepository(root),
        resolver=ArtifactResolver(root / "artifacts"),
        artifact_root=root / "artifacts",
        mutation_gate=session.mutation_gate,
        # The processors this Host is allowed, never more: a bound job or
        # the half-machine rule narrows the derivation's workers with it;
        # the publisher applies its own ceiling under that allowance.
        derivation_workers=len(current_allowed_logical_processors()) or 1,
    ).publish_daily(
        panel_manifest_ref=manifest_ref,
        completed_at=completed_at,
        recipe_id=ONE_SESSION_RECIPE_ID,
    )
    logical_panel_owner(root).publish_snapshot(manifest_ref)
    return _bind_factor_inputs(
        workspace=_windows_long_path(root),
        source=_windows_long_path(root),
        input_id=input_id,
        panel_snapshot_hash=panel_snapshot_hash,
        outcome_snapshot_hash=outcome.manifest.snapshot_hash,
        include_alpha_handoff=True,
        gate=session.mutation_gate,
        bind_configuration=bind_configuration,
        claim=claim,
        require_research_ready=bind_configuration,
    )


def _bind_factor_inputs(
    *,
    workspace: Path,
    source: Path,
    input_id: str,
    panel_snapshot_hash: str | None,
    outcome_snapshot_hash: str | None,
    include_alpha_handoff: bool,
    gate: WorkspaceMutationGate,
    bind_configuration: bool = True,
    claim: Callable[[ResearchWorkspaceManifest], None] | None = None,
    require_research_ready: bool = False,
) -> ResearchWorkspaceExperimentInput:

    from ....foundation.causal_outcomes.selection.listing_set import (  # lazy: not at start
        resolve_published_execution_outcome,
    )
    from ....foundation.feature_engine.panels.observation_clock_authority import (  # lazy: on use
        FeaturePanelObservationClockVerifier,
    )
    from .feature_activations import panel_feature_catalog  # lazy: on Panel binding

    manifest = read_research_workspace_manifest(workspace)
    if not confined(source, "market-data.duckdb").is_file():
        raise AuthoringError("research_experiment.source_database_absent")
    if (source / "market-data.duckdb.wal").exists():
        raise AuthoringError("research_experiment.source_database_not_quiescent")
    market = MarketDataRepository(source)
    if panel_snapshot_hash is None:
        snapshot = PanelStateRepository(
            market.database, market_data=market
        ).feature_panel_snapshot_for_active(PROFILE)
        if snapshot is None:
            raise AuthoringError("research_experiment.panel_absent")
        panel_snapshot_hash = str(snapshot["snapshot_hash"])
    artifacts = source / "artifacts"
    resolver = ArtifactResolver(artifacts)
    _refuse_links(source, resolver.panel_files, PANEL_PLACE, "manifests", "semantic-index")
    panel = resolver.load_feature_panel_manifest(
        resolver.feature_panel_manifest_uri(panel_snapshot_hash)
    )
    panel_chunks = cast(list[dict[str, object]], panel["chunks"])
    verified = FeaturePanelObservationClockVerifier(
        resolver=resolver, catalog=panel_feature_catalog(source, panel_snapshot_hash)
    ).verify(panel_snapshot_hash)
    if not verified.verified:
        raise AuthoringError(str(verified.failure_code))
    found = resolver.find_feature_panel_semantic_index(panel_snapshot_hash=panel_snapshot_hash)
    if found is None:
        raise AuthoringError("research_experiment.semantic_index_absent")
    index, index_uri = found
    sessions = tuple(
        date.fromisoformat(str(r["session_date"]))
        for r in cast(list[dict[str, Any]], index["sessions"])
    )
    reader = CausalExecutionOutcomeDevelopmentReader(artifacts)
    store = reader.artifacts
    categories = ("manifests", "markers", "method-bindings", "method-seal-markers")
    _refuse_links(source, store.files, OUTCOMES_PLACE, *categories)
    outcome = resolve_published_execution_outcome(
        artifact_root=artifacts,
        listing_set_hash=str(panel["listing_set_hash"]),
        snapshot_handle=outcome_snapshot_hash,
    )
    seal = reader.resolve_method_seal(outcome.snapshot_hash)
    if (
        seal.disposition != "METHOD_BOUND"
        or seal.binding is None
        or seal.seal_marker is None
        or seal.outcome_marker is None
    ):
        raise AuthoringError("research_experiment.outcome_method_not_admitted")
    names = [
        resolver.panel_document("manifests", panel_snapshot_hash),
        resolver.panel_document("semantic-index", index_uri.rsplit("/", 1)[-1]),
        PANEL_LIFECYCLES,
    ]
    documents = _documents(source, resolver.panel_files, PANEL_PLACE, names)
    paths = [source / "market-data.duckdb"]
    resolver.feature_panel_snapshot_lifecycle(
        resolver.feature_panel_manifest_uri(panel_snapshot_hash)
    )
    outcome_refs = tuple(
        (store.verify_chunk_extent(chunk), chunk.content_hash)
        for chunk in outcome.development_chunks
    )
    names = [
        store.name("manifests", outcome.snapshot_hash),
        store.name("markers", seal.outcome_marker.marker_hash),
        store.name("method-bindings", seal.binding.binding_hash),
        store.name("method-seal-markers", seal.seal_marker.seal_marker_hash),
    ]
    documents |= _documents(source, store.files, OUTCOMES_PLACE, names)
    logical_files = _logical_files(source, panel_snapshot_hash) if include_alpha_handoff else {}
    documents |= logical_files
    sources = {resolved_path(p).relative_to(path_spelling(source)).as_posix(): p for p in paths}
    universe = str(panel["safe_summary"]["lineage"]["manifest_revision"])
    parent = confined(workspace, "research-inputs")
    parent.mkdir(parents=True, exist_ok=True)
    with market.database.read_transaction(bind_relations=False) as connection:
        snapshot = market_snapshots.closed_selection(connection, market.path)
    held_index = _held_market_index(source, snapshot[0]) if snapshot is not None else None
    index_hash, index_seal = held_index if held_index is not None else (None, None)
    freeze = snapshot is not None and held_index is None
    with staging_directory(parent, ".selection-") if freeze else nullcontext() as temporary:
        if temporary is not None:
            index = Path(temporary) / "market-data.duckdb"
            require_storage_capacity(workspace, additional_bytes=0)
            with market.database.connect(read_only=False) as connection:
                *selected, index_hash = market_snapshots.write_selection_index(
                    connection,
                    market.path,
                    index,
                    scratch=task_scratch_directory(),
                    archive=world.universe_archive_tables(market.path, connection),
                )
            snapshot = (selected[0], selected[1])
            sources["market-data.duckdb"] = index
        return _seal_factor_inputs(
            workspace=workspace,
            source=source,
            sources=sources,
            documents=documents,
            panel_chunks=panel_chunks,
            manifest=manifest,
            input_id=input_id,
            panel_snapshot_hash=panel_snapshot_hash,
            outcome_snapshot_hash=outcome.snapshot_hash,
            sessions=sessions,
            outcome_refs=tuple(sorted(outcome_refs)),
            universe=universe,
            snapshot=snapshot,
            index_hash=index_hash if snapshot else None,
            index_seal=index_seal,
            include_alpha_handoff=include_alpha_handoff,
            has_logical_files=bool(logical_files),
            require_research_ready=require_research_ready,
            gate=gate,
            bind_configuration=bind_configuration,
            claim=claim,
        )


@spanned("write", "factor_inputs_seal")
def _seal_factor_inputs(
    *,
    workspace: Path,
    source: Path,
    sources: Mapping[str, Path],
    documents: Mapping[str, bytes],
    panel_chunks: list[dict[str, object]],
    manifest: ResearchWorkspaceManifest,
    input_id: str,
    panel_snapshot_hash: str,
    outcome_snapshot_hash: str,
    sessions: tuple[date, ...],
    outcome_refs: tuple[tuple[str, str], ...],
    universe: str,
    snapshot: tuple[int, int] | None,
    index_hash: str | None,
    index_seal: str | None,
    include_alpha_handoff: bool,
    has_logical_files: bool,
    require_research_ready: bool,
    gate: WorkspaceMutationGate,
    bind_configuration: bool,
    claim: Callable[[ResearchWorkspaceManifest], None] | None,
) -> ResearchWorkspaceExperimentInput:
    """Verify and keep the selected input files, then publish one binding."""

    # The named prior binding may create hard links to the same immutable files.
    # Resolve and verify its view before observing the source versions.
    candidate = prior_source = None
    if include_alpha_handoff:
        prior = next((v for v in manifest.experiment_inputs or () if v.input_id == input_id), None)
        # one a backup's restore names and does not hold gives nothing to reuse
        if prior is not None and history.research_input_kept(prior.binding_hash, workspace):
            candidate = read_factor_bundle(workspace, prior.binding_hash)
            prior_source = factor_input_paths(workspace, prior.binding_hash)[0]
    index = sources["market-data.duckdb"]
    panel_resolver = ArtifactResolver(source / "artifacts")
    panel_owner, panel_proofs = bind_panel_input(panel_resolver, panel_chunks)
    index_stat = index.stat() if index_hash is not None else None
    # Only the database is confirmed by its path now: its digest is recorded below. Every other
    # source is confirmed once, after its proof is used: by the final pass when staged, or by
    # this proof when the binding is kept.
    ordered = tuple(dict.fromkeys(sources.values()))
    with storage.outside(*ordered):
        source_proofs = _read_file_proofs(ordered)
        if not require_research_ready and not _file_proofs_match_paths(
            {index: source_proofs[index]}
        ):
            raise AuthoringError("research_experiment.input_file_replaced_during_verification")
    if require_research_ready:
        record = MarketDataRepository(index.parent).readiness.load(PROFILE)
        status = "UNKNOWN" if record is None else record.status
        if status != "RESEARCH_READY":
            raise AuthoringError(f"research_input.qualified_data_update_required:{status}")
        with storage.outside(index):
            if not _file_proofs_match_paths({index: source_proofs[index]}):
                raise AuthoringError("research_experiment.input_file_replaced_during_verification")
    source_digests = _proved_digests(source_proofs)
    digests = {name: source_digests[path] for name, path in sources.items()}
    digests |= {name: stage_blake3_digest(content) for name, content in documents.items()}
    files = tuple(sorted(digests.items()))
    database_hash = source_digests[index]
    if index_seal is not None and database_hash != index_seal:
        raise AuthoringError("research_experiment.input_file_tampered")
    if index_hash is not None and index_seal is None:
        record_file_fact(
            index,
            market_snapshots.CONTENT_FACT,
            index_hash,
            written=True,
            stat=index_stat,
            _content=database_hash,
        )
    selection_id, number = None, None
    if snapshot is not None:
        number, cutoff = snapshot
        window = inputs.market_selection_window(
            cutoff_us=cutoff,
            universe=universe,
            first=min(sessions).isoformat(),
            last=max(sessions).isoformat(),
            snapshot=number,
            recipes={
                "feature_panel": panel_snapshot_hash,
                "execution_outcome": outcome_snapshot_hash,
            },
        )
        selection_id = history.selection(window, actor=("host", "host"))
        if selection_id is None:
            raise AuthoringError("research_experiment.input_market_selection_unavailable")
    bundle = FactorInputBundle.create(
        panel_snapshot_hash=panel_snapshot_hash,
        outcome_snapshot_hash=outcome_snapshot_hash,
        sessions=tuple(sorted(set(sessions))),
        files=files,
        database_snapshot_hash=database_hash if selection_id is None else None,
        binding_version=2 if selection_id is None else 3,
        market_selection_id=selection_id,
        market_catalog_snapshot=number,
        market_index_hash=index_hash if selection_id is not None else None,
        outcomes=outcome_refs,
        panel_source_workspace_id=panel_owner,
        panel_parts=panel_proofs,
    )
    if candidate is not None and prior_source is not None:

        def legacy_rows(name: str) -> Any:
            digest = blake3_from_filename(Path(name).stem)
            return history.read_legacy_execution_outcome(confined(prior_source, name), str(digest))

        def catalog_rows(artifact: str) -> Any:
            digests = dict(bundle.outcomes or candidate.outcomes or ())
            return history.read_execution_outcome(digests[artifact])

        if compatible_factor_inputs(
            bundle,
            candidate,
            read_legacy=legacy_rows,
            read_catalog=catalog_rows,
        ) and _logical_files(prior_source, panel_snapshot_hash):
            bundle = candidate
            has_logical_files = True
    binding = ResearchWorkspaceExperimentInput(input_id=input_id, binding_hash=bundle.binding_hash)
    parent = confined(workspace, "research-inputs")  # the binding's staging place only
    kept = history.research_input_kept(bundle.binding_hash, workspace)
    needs_logical = include_alpha_handoff and not has_logical_files
    if kept and not needs_logical:
        read_factor_bundle(workspace, bundle.binding_hash)
        deferred = {path: proof for path, proof in source_proofs.items() if path != index}
        with storage.outside(*deferred):
            if not _file_proofs_match_paths(deferred):
                raise AuthoringError("research_experiment.input_file_replaced_during_verification")
    else:
        market = MarketDataRepository(source)
        with (
            market_snapshots.proved_selection_index(market.path, database_hash)
            if index_seal is not None
            else nullcontext()
        ):
            market.load_universe_manifest_revision(universe)
        links_available = False
        with staging_directory(parent) as probe:
            first = Path(probe) / "first"
            first.write_bytes(b"")
            try:
                os.link(first, Path(probe) / "second")
                links_available = True
            except OSError:
                pass
        required = sum(
            0
            if links_available and item.suffix == ".parquet" and item.is_relative_to(workspace)
            else item.stat().st_size
            for item in sources.values()
        ) + sum(len(content) for content in documents.values())
        require_storage_capacity(workspace, additional_bytes=required)
        with staging_directory(parent, ".binding-") as temporary:
            staged = Path(temporary) / "complete"
            sealed_files: dict[Path, Sealed] = {}
            for name, expected in files:
                target = confined(staged / "source", name)
                target.parent.mkdir(parents=True, exist_ok=True)
                if name in documents:  # the bytes the digest was taken of, for the publisher
                    sealed_files[target] = seal_bytes(target, documents[name], expected)
                    continue
                src = sources[name]
                proof = source_proofs[src]
                if src == index and index_hash and not index_seal and proof is not None:
                    sealed_files[target] = _move_own(src, target, proof)
                    continue
                copied = _copy_input(workspace, src, target)
                actual = file_digests((target,))[target] if copied is None else copied.digest
                if actual != expected:
                    raise AuthoringError("research_experiment.source_changed_during_binding")
                if copied is not None:
                    sealed_files[target] = copied
            if include_alpha_handoff:
                owner = logical_panel_owner(staged / "source")
                owner.publish_snapshot(
                    ArtifactResolver.feature_panel_manifest_uri(panel_snapshot_hash),
                    reuse_source=logical_panel_owner(source),
                )
                owner.verify_snapshot(panel_snapshot_hash)
                # The publisher adds the logical files under the staged
                # artifacts; the copied objects were verified above and are
                # named by their digests, so only what it added is read.
                verified_names = dict(files)
                added = tuple(
                    sorted(
                        name
                        for name in _closed_files(staged / "source")
                        if name not in verified_names
                    )
                )
                added_digests = file_digests(
                    (confined(staged / "source", name) for name in added), staged=True
                )
                files_with_logical = tuple(
                    sorted(
                        (
                            *files,
                            *(
                                (name, added_digests[confined(staged / "source", name)])
                                for name in added
                            ),
                        )
                    )
                )
                bundle = FactorInputBundle.create(
                    panel_snapshot_hash=bundle.panel_snapshot_hash,
                    outcome_snapshot_hash=bundle.outcome_snapshot_hash,
                    sessions=bundle.sessions,
                    files=files_with_logical,
                    database_snapshot_hash=bundle.database_snapshot_hash,
                    binding_version=bundle.binding_version,
                    market_selection_id=bundle.market_selection_id,
                    market_catalog_snapshot=bundle.market_catalog_snapshot,
                    market_index_hash=bundle.market_index_hash,
                    outcomes=bundle.outcomes,
                    panel_source_workspace_id=bundle.panel_source_workspace_id,
                    panel_parts=bundle.panel_parts,
                )
                binding = ResearchWorkspaceExperimentInput(
                    input_id=input_id, binding_hash=bundle.binding_hash
                )
            if (source / "market-data.duckdb.wal").exists():
                raise AuthoringError("research_experiment.source_changed_during_binding")
            # Each live source against the digest proved before staging, read through the
            # verification center: a link's new change time costs a fresh read, never a copy.
            # The private selection index's copied bytes already proved their digest.
            live_sources = tuple(
                (sources[name], expected)
                for name, expected in files
                if name in sources and (snapshot is None or name != "market-data.duckdb")
            )
            final_digests = file_digests(path for path, _ in live_sources)
            sources_match = all(final_digests[path] == expected for path, expected in live_sources)
            if not sources_match:
                raise AuthoringError("research_experiment.source_changed_during_binding")
            if bind_panel_input(panel_resolver, panel_chunks) != (panel_owner, panel_proofs):
                raise AuthoringError("research_experiment.source_changed_during_binding")
            require_storage_capacity(workspace, additional_bytes=0)
            (staged / "manifest.json").write_text(
                bundle.model_dump_json(indent=2), encoding="utf-8"
            )
            if not history.research_input_kept(bundle.binding_hash, workspace):
                own = f"{blake3_filename(bundle.binding_hash)}/source"
                history.keep_research_input(
                    bundle.binding_hash,
                    _kept_files(staged, bundle.binding_hash, bundle),
                    sealed_files=sealed_files,
                    documents={f"{own}/{n}" for n, _ in bundle.files if is_input_document(n)},
                )
            read_factor_bundle(workspace, bundle.binding_hash)
    history.hold_research_input(bundle.binding_hash)  # kept for another workspace: held here too
    bound_source, _ = factor_input_paths(workspace, bundle.binding_hash)
    if source == workspace:
        _share_bound_artifacts(workspace, bound_source, files, bundle)
    select_research_inputs(bound_source.parent, source, bundle, universe)
    if not bind_configuration:
        return binding

    # Onto the manifest as it stands under the gate (WM): a writer since keeps what it wrote.
    def bind(current: ResearchWorkspaceManifest) -> ResearchWorkspaceManifest:
        existing = tuple(v for v in current.experiment_inputs or () if v.input_id != input_id)
        updated = current.with_bindings(experiment_inputs=(*existing, binding))
        if updated != current:
            _record_input_publication(parent, input_id, binding, current, updated, claim)
        return updated

    update_research_workspace_manifest(workspace, bind, gate=gate)
    return binding


def _kept_files(
    staged: Path, binding_hash: str, bundle: FactorInputBundle
) -> list[tuple[str, Path]]:
    """A binding's files at their paths under `research-inputs/`: its folder, and the database
    the bundle names at the pooled path the door reads it from, while the folder holds it (a
    0.2.7 copy a cleanup released keeps only what it has; the door refuses the rest by name)."""
    binding_name = blake3_filename(binding_hash)
    files = [(f"{binding_name}/{relative}", path) for relative, path in folder_files(staged)]
    database = confined(staged / "source", "market-data.duckdb")
    if bundle.database_snapshot_hash is not None and database.is_file():
        database_name = blake3_filename(bundle.database_snapshot_hash)
        files.append((f"databases/{database_name}/market-data.duckdb", database))
    return files


def legacy_bindings(workspace: Path) -> list[tuple[str, list[tuple[str, Path]]]]:
    """Read current-format bindings placed in the previous workspace-local layout.

    Return each binding with the paths the data-root owner uses to keep its files.
    Pooled files and publication records are outside the binding directories.
    """
    folder = _windows_long_path(workspace) / "research-inputs"
    try:
        names = sorted(os.listdir(folder))
    except FileNotFoundError:
        return []
    found = []
    for name in names:
        binding_hash = blake3_from_filename(name)
        if binding_hash is None:
            continue
        tree = folder / name
        if tree.is_symlink() or not tree.is_dir():
            raise AuthoringError("research_experiment.input_link_not_admitted")
        bundle = FactorInputBundle.model_validate_json((tree / "manifest.json").read_bytes())
        if bundle.binding_hash != binding_hash:
            raise AuthoringError("research_experiment.input_manifest_identity_mismatch")
        found.append((binding_hash, _kept_files(tree, binding_hash, bundle)))
    return found


def _reads_equal(
    root: Path,
    read: Any,
    binding_hash: str,
    files: list[tuple[str, Path]],
    holder: str | None = None,
    *,
    generation: Collection[str] | None = None,
) -> bool:
    """Whether the binding kept on `root` (as `read` records it) where `holder` reads it, or in
    the pool of a verified generation whose file set `generation` names, is the copy's files,
    byte for byte: the same paths, each body's BLAKE3 the copy's own."""
    kept = inputs.members(root, read, binding_hash, holder, generation=generation)
    copy = dict(files)
    return [relative for relative, _ in kept] == sorted(copy) and all(
        file_digest(body) == file_digest(copy[relative]) for relative, body in kept
    )


def research_input_upgrade_family(holder: Callable[[Path], str | None]) -> Family:
    """Each 0.2.7 binding copy kept once on the data root behind the door, held by its workspace
    (`holder` names its id on the log; a workspace with copies and no id is refused by name, so
    nothing is kept unheld); ALL EQUAL when every kept binding reads back as its copy's bytes.
    The upgrade reads the copies themselves."""

    def step(runner: Any) -> None:
        for workspace in runner.workspaces:
            held = holder(workspace)
            bindings = legacy_bindings(workspace)
            if bindings and held is None:
                raise DataError(
                    f"the workspace at {workspace} has research input copies and no id on the "
                    "log to hold them; open it once so the Host records it",
                    code="upgrade.refused",
                )
            for binding_hash, files in bindings:
                inputs.keep_binding(
                    runner.root, runner.log, binding_hash, files, workspace=held, durable=False
                )
            runner.log.flush()

    def verify(runner: Any) -> bool:
        return all(
            _reads_equal(runner.root, runner.log.read, binding_hash, files, holder(workspace))
            for workspace in runner.workspaces
            for binding_hash, files in legacy_bindings(workspace)
        )

    def holds(workspace: Path) -> bool:
        return any(
            not history.research_input_kept(b, workspace) for b, _ in legacy_bindings(workspace)
        )

    return Family("research-inputs", step, verify, holds)


_POOLS: Final = ("databases", "parquet")
"""The 0.2.7 pools under `research-inputs/` that its binding copies link."""


def _copies_left(workspace: Path) -> bool:
    """Whether `workspace` still holds a 0.2.7 binding copy, or a removal of them not finished
    (`set_aside`'s `retired-0.2.7/` under `research-inputs/`, recorded or not yet deleted)."""
    folder = _windows_long_path(workspace) / "research-inputs"
    return bool(legacy_bindings(workspace)) or (folder / RETIRED_DIRECTORY).exists()


def _remove_copies(folder: Path, binding_hashes: list[str]) -> None:
    """Retire one workspace's verified copies through the task upgrade's removal boundary: the
    set (both pools, then each binding tree) moves whole under `retired-0.2.7/`, its directory
    recorded before its first move, so a stop leaves each tree at its old name or retired, never
    part of one, and a resumed removal finishes the recorded set first; then it is deleted. The
    pools name only the copies they link, so they go with the set."""
    set_aside(
        folder,
        [
            *(folder / pool for pool in _POOLS),
            *(folder / blake3_filename(b) for b in binding_hashes),
        ],
    )
    shutil.rmtree(folder / RETIRED_DIRECTORY)


def research_input_copies_family(repository: Path) -> Family:
    """The 0.2.7 copies removed: first a machine backup in `repository` that holds their kept
    bodies, its seals verified, and every binding replayed from it (its saved log, its pooled
    bodies: what a restore places) ALL EQUAL with its copy; then each workspace's copies and its
    pools (`_remove_copies`). A replay that differs keeps every copy and stops the upgrade by
    name. A stop part-way resumes: a removal begun finishes before any other step. It selects no
    store."""

    def step(runner: Any) -> None:
        for workspace in runner.workspaces:  # a removal a stop left part-way, first
            folder = _windows_long_path(workspace) / "research-inputs"
            if (folder / RETIRED_DIRECTORY).exists():
                _remove_copies(folder, [b for b, _ in legacy_bindings(workspace)])
        held = [(workspace, legacy_bindings(workspace)) for workspace in runner.workspaces]
        if not any(bindings for _, bindings in held):
            return
        runner.log.flush()  # the generation holds every kept body and its pin
        generation = backup_data_root(runner.root, repository)
        verified = verify_data_root(generation, source=runner.root)
        listed = frozenset(entry["path"] for entry in verified["files"])  # what it alone holds
        with generation_reads(generation) as (pool, read):
            for _workspace, bindings in held:
                for binding_hash, files in bindings:
                    if not _reads_equal(pool, read, binding_hash, files, generation=listed):
                        raise DataError(
                            f"the backup of research input {binding_hash} does not read back as "
                            "its copy; every copy is kept",
                            code="upgrade.refused",
                        )
        for workspace, bindings in held:
            if bindings:
                folder = _windows_long_path(workspace) / "research-inputs"
                _remove_copies(folder, [binding_hash for binding_hash, _files in bindings])

    def verify(runner: Any) -> bool:
        return not any(_copies_left(workspace) for workspace in runner.workspaces)

    return Family("research-input-copies", step, verify, _copies_left)


def select_research_inputs(
    destination: Path, source: Path, bundle: FactorInputBundle, universe: str
) -> None:
    """Fix what the bundle's research may see, once per binding: a selection at a moment world
    holds exactly the copy's market values, which the copy then reads through. None outside a
    Host, or while world does not hold them as of now (the source's tables, which their stages
    publish, are not the copy's, or world holds another value of one of their keys, another
    workspace's later one), and the copy reads its own tables."""
    if bundle.market_selection is not None:
        return
    host = history.opened_log()
    copy = MarketDataRepository(destination / "source")
    if host is None or world_reads.selected(copy.path) is not None:
        return
    cutoff = host[0].clock()
    if not world_reads.holds(copy.path, cutoff):
        return
    sessions = (bundle.sessions[0].isoformat(), bundle.sessions[-1].isoformat())
    recipes = {"feature_panel": bundle.panel_snapshot_hash}
    recipes["execution_outcome"] = bundle.outcome_snapshot_hash
    window = {"cutoff_us": cutoff, "universe": universe, "valid_from": sessions[0]}
    window |= {"valid_to": sessions[1]}
    history.selection(
        window | {"spec": {"binding_hash": bundle.binding_hash, "recipes": recipes}},
        actor=("host", "host"),
    )


def _record_input_publication(
    parent: Path,
    input_id: str,
    binding: ResearchWorkspaceExperimentInput,
    manifest: ResearchWorkspaceManifest,
    updated: ResearchWorkspaceManifest,
    claim: Callable[[ResearchWorkspaceManifest], None] | None,
) -> None:
    """Seal the receipt of one input's publication, and its writer's claim on the manifest that
    names it, before that manifest is written."""
    prior_hash = next(
        (v.binding_hash for v in manifest.experiment_inputs or () if v.input_id == input_id),
        None,
    )
    values = {
        "input_id": input_id,
        "prior_binding_hash": prior_hash,
        "binding_hash": binding.binding_hash,
        "prior_manifest_hash": manifest.manifest_hash,
        "next_manifest_hash": updated.manifest_hash,
    }
    identity = canonical_hash(values)
    folder = parent / "publications"
    folder.mkdir(exist_ok=True)
    target = folder / f"{blake3_filename(identity)}.json"
    payload = json.dumps(
        {**values, "receipt_hash": identity}, sort_keys=True, separators=(",", ":")
    )
    if target.exists() and target.read_text(encoding="utf-8") != payload:
        raise AuthoringError("research_experiment.input_publication_conflict")
    if not target.exists():
        with staging_directory(folder) as temporary:
            staged_receipt = Path(temporary) / "receipt.json"
            staged_receipt.write_text(payload, encoding="utf-8")
            staged_receipt.rename(target)
            record_sealed(target, identity)
    if claim is not None:
        claim(updated)


@dataclass(frozen=True)
class PreparedInputAuthority:
    """Retain one exact prepared envelope and its resolved research authority."""

    envelope: ResearchExperimentEnvelope
    authority: ResolvedResearchAuthority

    def resolve(self, envelope: ResearchExperimentEnvelope) -> ResolvedResearchAuthority:
        """Require the exact prepared envelope before returning retained authority.

        Args:
            envelope: Explicit sealed declaration.

        Returns:
            Exact prepared research authority.

        Raises:
            AuthoringError: Envelope differs from the one prepared.
        """
        if envelope != self.envelope:
            raise AuthoringError("research_experiment.prepared_envelope_mismatch")
        return self.authority


def factor_workflow(
    *,
    workspace: Path,
    binding_hash: str,
    document: Mapping[str, Any],
    bundle: FactorInputBundle | None = None,
    feature_input: ResolvedDevelopmentFeatureInput | None = None,
    mutation_gate: WorkspaceMutationGate | None = None,
) -> tuple[ResearchProgramWorkflow, ResolvedResearchAuthority, dict[str, Any]]:
    """Resolve once; compiler, executor and caller consume this same authority.

    ``bundle`` is the input bundle the caller verified moments earlier in the
    same request (``read_factor_bundle`` digests every file of the input); a
    caller that has not read it leaves it unset and it is read here. It must
    be the bundle of ``binding_hash``.
    """

    from .authority import WorkspaceResearchAuthorityResolver  # lazy: not at start

    if bundle is None:
        bundle = read_factor_bundle(workspace, binding_hash)
    elif bundle.binding_hash != binding_hash:
        raise AuthoringError("research_experiment.input_manifest_identity_mismatch")
    source, _artifact_root = factor_input_paths(workspace, binding_hash)
    envelope = ResearchExperimentEnvelope.create(**document["experiment"])
    if envelope.sessions.as_of.phase.name != "OFFICIAL_CLOSE":
        raise AuthoringError("research_experiment.official_close_cutoff_required")
    if envelope.kind != FACTOR_EXPERIMENT_KIND or envelope.data_snapshot_handle != (
        feature_input.source_handle if feature_input else bundle.panel_snapshot_hash
    ):
        raise AuthoringError("research_experiment.method_or_input_not_installed")
    if feature_input is not None and (
        feature_input.input_binding_hash != binding_hash
        or feature_input.base_panel_snapshot_hash != bundle.panel_snapshot_hash
    ):
        raise AuthoringError("research_experiment.prepared_features_input_mismatch")
    authority = WorkspaceResearchAuthorityResolver(
        workspace=source, feature_input=feature_input
    ).resolve(envelope)
    resolver = ArtifactResolver(source / "artifacts")
    panel = (
        feature_input.panel_manifest
        if feature_input
        else dict(resolver.load_feature_panel_manifest(str(authority.panel_manifest_ref)))
    )
    inventory = factor_inventory_from_panel_manifest(panel)
    section = document.get("factor")
    if not isinstance(section, dict):
        raise AuthoringError("factor_research.authoring_section_missing")
    horizon = factor_horizon(section)
    executor = build_factor_executor(
        workspace=source,
        artifact_root=source / "artifacts",
        envelope=envelope,
        causal_outcome_snapshot_handle=bundle.outcome_snapshot_hash,
        horizon=horizon,
        outcome_artifact_root=workspace / "artifacts" if horizon != 1 else None,
        outcome_source_panel_ref=resolver.feature_panel_manifest_uri(bundle.panel_snapshot_hash),
        source_input_binding_hash=bundle.binding_hash,
        mutation_gate=mutation_gate,
        resolved_panel=panel,
        feature_input=feature_input,
    )
    authority = ResolvedResearchAuthority.create(
        **{
            **authority.model_dump(
                mode="python", exclude={"authority_hash", "execution_input_binding_hash"}
            ),
            "execution_input_binding_hash": executor.execution_input_binding_hash,
        }
    )
    if len(authority.ordered_listing_ids) < executor.minimum_required_listings:
        raise AuthoringError(
            f"research_experiment.insufficient_listing_support:"
            f"{len(authority.ordered_listing_ids)}<{executor.minimum_required_listings}"
        )
    from alphalattice.control.product_host.composition.research_authoring import (
        build_research_program_workflow,
    )

    workflow = build_research_program_workflow(
        workspace=source,
        workspace_root=workspace,
        executors=(executor,),
        authority=PreparedInputAuthority(envelope, authority),
        compilers=(FactorExperimentCompiler(inventory),),
        verifier_kinds=(FACTOR_EXPERIMENT_KIND,),
    )
    return (
        workflow,
        authority,
        executor.describe_execution_window(str(authority.panel_manifest_ref)),
    )


def build_factor_executor(
    *,
    workspace: Path,
    artifact_root: Path,
    envelope: ResearchExperimentEnvelope,
    evidence_policy: Any | None = None,
    redundancy_policy: Any | None = None,
    outcome_artifact_root: Path | None = None,
    causal_outcome_snapshot_handle: str | None = None,
    feature_catalog: FeatureCatalog | None = None,
    feature_kernels: FeatureKernelRegistry | None = None,
    resolved_panel: dict[str, Any] | None = None,
    feature_input: ResolvedDevelopmentFeatureInput | None = None,
    walk_forward_policy: Any | None = None,
    horizon: FactorHorizon = 1,
    outcome_source_panel_ref: str | None = None,
    source_input_binding_hash: str | None = None,
    mutation_gate: WorkspaceMutationGate | None = None,
) -> FactorExperimentExecutor:
    """The Factor factory shared by legacy Desk installation and Local Web. A caller that
    states no policy gets the workspace standard's (`factor_scale_policies`)."""
    from alphalattice.foundation.factor_research.experiments.execution import (  # lazy: Factor
        FactorExperimentExecutor,
    )

    from ....foundation.causal_outcomes.selection.listing_set import (  # lazy: not at start
        resolve_published_execution_outcome,
    )
    from .authority import WorkspaceResearchAuthorityResolver  # lazy: not at start

    if evidence_policy is None and redundancy_policy is None and walk_forward_policy is None:
        scale = factor_scale_policies(workspace, envelope.universe_handle)
        evidence_policy = scale.get("evidence_policy")
        redundancy_policy = scale.get("redundancy_policy")
        walk_forward_policy = scale.get("walk_forward_policy")
    if resolved_panel is None:
        authority = WorkspaceResearchAuthorityResolver(
            workspace=workspace,
            artifact_root=artifact_root,
            feature_catalog=feature_catalog,
            feature_kernels=feature_kernels,
            feature_input=feature_input,
        ).resolve(envelope)
        if authority.panel_manifest_ref is None:
            raise AuthoringError("research_authoring.panel_authority_required")
        resolved_panel = (
            feature_input.panel_manifest
            if feature_input
            else dict(
                ArtifactResolver(artifact_root).load_feature_panel_manifest(
                    authority.panel_manifest_ref
                )
            )
        )
    outcome_root = outcome_artifact_root or artifact_root
    source_root = outcome_root if horizon == 1 else artifact_root
    source_reader = CausalExecutionOutcomeDevelopmentReader(source_root)
    source_outcome = resolve_published_execution_outcome(
        artifact_root=source_root,
        listing_set_hash=str(resolved_panel.get("listing_set_hash", "")),
        snapshot_handle=causal_outcome_snapshot_handle,
    )
    source_snapshot_hash = source_outcome.snapshot_hash
    reader: CausalExecutionOutcomeDevelopmentReader | DevelopmentOnlyExecutionOutcomeReader
    reader = source_reader
    target_policy = None
    outcome_preparation = None
    prepare_outcome: Callable[[], tuple[str, str]] | None = None
    if horizon != 1:
        if (
            outcome_source_panel_ref is None
            or source_input_binding_hash is None
            or mutation_gate is None
        ):
            raise AuthoringError("factor_research.horizon_outcome_source_required")
        from ....foundation.factor_research.evaluation.oos_evidence import (  # lazy: long horizon
            FactorEvidencePolicy,
        )
        from ....foundation.factor_research.inputs.execution_target import (  # lazy: long horizon
            build_factor_target_policy_for_method,
        )
        from ....foundation.factor_research.programs.sealed import (  # lazy: long horizon
            seal_contract,
        )
        from ....foundation.factor_research.programs.walk_forward import (  # lazy: long horizon
            build_factor_walk_forward_policy,
        )

        recipe_id = FIVE_SESSION_RECIPE_ID if horizon == 5 else TWENTY_ONE_SESSION_RECIPE_ID
        catalog = build_installed_execution_outcome_method_catalog(recipe_id)
        recipe = catalog.resolve(recipe_id)
        policies = build_installed_execution_outcome_publication_policy_catalog(recipe_id)
        policy = policies.resolve(recipe_id)
        policy.admit(recipe)
        prepared_source = FactorOutcomePreparation(
            source_outcome_snapshot_hash=source_snapshot_hash,
            source_panel_ref=outcome_source_panel_ref,
            recipe_catalog_hash=catalog.binding.catalog_hash,
            publication_policy_hash=policy.policy_hash,
            source_input_binding_hash=source_input_binding_hash,
        )
        outcome_preparation = prepared_source
        target_policy = build_factor_target_policy_for_method(recipe)
        development_reader = DevelopmentOnlyExecutionOutcomeReader(outcome_root)
        reader = development_reader

        def publish_outcome(
            gate: WorkspaceMutationGate = mutation_gate,
        ) -> tuple[str, str]:
            published = CausalExecutionOutcomePublisher(
                store=MarketDataRepository(workspace),
                resolver=ArtifactResolver(artifact_root),
                artifact_root=outcome_root,
                mutation_gate=gate,
            ).publish_daily(
                panel_manifest_ref=prepared_source.source_panel_ref,
                completed_at=clock.utc_now(),
                recipe_id=recipe_id,
                source_input_binding_hash=prepared_source.source_input_binding_hash,
            )
            if not isinstance(
                published.manifest, DevelopmentOnlyExecutionOutcomeManifest
            ) or not prepared_source.matches_seal(
                published.manifest.source_input_binding_hash, published.method_binding
            ):
                raise AuthoringError("research_authoring.factor_evidence_outcome_mismatch")
            if published.manifest.listing_set_hash != resolved_panel.get("listing_set_hash"):
                raise AuthoringError("research_experiment.outcome_panel_listing_mismatch")
            snapshot_hash = published.manifest.snapshot_hash
            return snapshot_hash, development_reader.manifest_uri(snapshot_hash)

        prepare_outcome = publish_outcome
        evidence = evidence_policy or FactorEvidencePolicy.model_construct()
        evidence_policy = seal_contract(
            FactorEvidencePolicy,
            "policy_hash",
            **(
                evidence.model_dump(exclude={"policy_hash"})
                | {"prediction_horizon_sessions": horizon}
            ),
        )
        walk_forward = walk_forward_policy or build_factor_walk_forward_policy()
        walk_forward_policy = build_factor_walk_forward_policy(
            **{
                name: getattr(walk_forward, name)
                for name in (
                    "train_sessions",
                    "validation_sessions",
                    "step_sessions",
                    "embargo_sessions",
                    "sealed_holdout_sessions",
                    "minimum_folds",
                )
            },
            prediction_horizon_sessions=horizon,
        )
    return FactorExperimentExecutor(
        panel_manifest=resolved_panel,
        feature_reader=feature_input.reader
        if feature_input
        else FeaturePanelReader(ArtifactResolver(artifact_root)),
        outcome_reader=reader,
        outcome_snapshot_hash=source_snapshot_hash,
        outcome_manifest_ref=source_reader.manifest_uri(source_snapshot_hash),
        outcome_preparation=outcome_preparation,
        prepare_outcome=prepare_outcome,
        frozen_at=datetime.combine(
            envelope.sessions.as_of.session, datetime.min.time(), tzinfo=UTC
        ),
        inventory=factor_inventory_from_panel_manifest(resolved_panel),
        target_policy=target_policy,
        evidence_policy=evidence_policy,
        redundancy_policy=redundancy_policy,
        walk_forward_policy=walk_forward_policy,
    )


def factor_scale_policies(workspace: Path, market_profile_id: str) -> dict[str, Any]:
    """The Factor policies of the workspace's active universe standard: its listing floor and
    history years (`factor_policies_at_scale`); none for a workspace with no active candidate set,
    or at the shipped scale."""
    from alphalattice.foundation.factor_research.experiments.execution import (  # lazy: Factor
        factor_policies_at_scale,
    )

    record = MarketDataRepository(workspace).readiness.load(market_profile_id)
    document = record.active_candidate_manifest_document if record else None
    if document is None:
        return {}
    standard = bootstrap_from_candidate_manifest_document(dict(document)).standard
    policies: dict[str, Any] = factor_policies_at_scale(
        minimum_listings=standard.minimum_factor_listings,
        history_years=standard.minimum_history_calendar_years,
    )
    return policies


def normalize_factor_document(
    document: Mapping[str, Any],
    binding: ResearchWorkspaceExperimentInput,
    bundle: FactorInputBundle,
    *,
    feature_input: ResolvedDevelopmentFeatureInput | None = None,
) -> dict[str, Any]:
    """Normalize Factor authoring against one exact bundle and optional prepared source.

    Args:
        document: Explicit authored Factor declaration.
        binding: Exact admitted input binding.
        bundle: Exact retained input bundle.
        feature_input: Optional exact resolved prepared feature source.

    Returns:
        Normalized Factor document supplied by the existing input authoring owner.
    """
    return normalize_input_document(
        document,
        binding,
        bundle,
        section_name="factor",
        source_handle=feature_input.source_handle if feature_input else None,
    )


def normalize_input_document(
    document: Mapping[str, Any],
    binding: ResearchWorkspaceExperimentInput,
    bundle: FactorInputBundle,
    *,
    section_name: str,
    source_handle: str | None = None,
    baseline_path: str | None = None,
) -> dict[str, Any]:
    """One managed envelope/path rule for input-bound standalone Desk documents."""
    value = json.loads(json.dumps(document, default=str))
    if set(value) != {"experiment", section_name} or not isinstance(value["experiment"], dict):
        raise AuthoringError("research_experiment.document_invalid")
    section = value["experiment"]
    if (
        section_name == "factor"
        and isinstance(factor := value["factor"], dict)
        and factor_horizon(factor) == 1
    ):
        factor.pop("prediction_horizon_sessions", None)
    handles = (
        {source_handle}
        if source_handle is not None
        else {"current", binding.input_id, bundle.panel_snapshot_hash}
    )
    if section.get("data_snapshot_handle") not in handles:
        raise AuthoringError("research_experiment.input_not_selected")
    section["data_snapshot_handle"] = source_handle or bundle.panel_snapshot_hash
    output = section.pop("output_workspace", "managed")
    baseline = section.pop("baseline_workspace", "managed")
    key = canonical_hash({"document": value, "input": binding.binding_hash})
    expected_output = f"research-experiments/{blake3_filename(key)}"
    expected_baseline = baseline_path or factor_input_baseline(binding.binding_hash)
    if output not in {"managed", expected_output} or baseline not in {"managed", expected_baseline}:
        raise AuthoringError("research_experiment.output_not_host_managed")
    section.update(output_workspace=expected_output, baseline_workspace=expected_baseline)
    return cast(dict[str, Any], value)


def factor_template(bundle: FactorInputBundle) -> dict[str, Any]:
    """Build an explicit Factor draft from one exact input bundle and installed policies.

    Args:
        bundle: Exact retained input bundle.

    Returns:
        Factor envelope with empty authored factor selection and installed screening/redundancy
        defaults.
    """
    return {
        "experiment": input_experiment_envelope(
            bundle, kind=FACTOR_EXPERIMENT_KIND, maximum_candidates=256, seed=20260816
        ),
        "factor": {
            "factor_ids": [],
            "screening_policy": INSTALLED_SCREENING_POLICIES[0],
            "redundancy_policy": INSTALLED_REDUNDANCY_POLICIES[0],
        },
    }


def input_experiment_envelope(
    bundle: FactorInputBundle, *, kind: str, maximum_candidates: int, seed: int
) -> dict[str, Any]:
    """Common host-managed envelope; each Desk supplies its own method and seed."""
    return {
        "kind": kind,
        "schema_id": "research-experiment-envelope",
        "data_snapshot_handle": bundle.panel_snapshot_hash,
        "universe_handle": PROFILE,
        "sessions": {
            "start": str(bundle.sessions[0]),
            "end": str(bundle.sessions[-1]),
            "as_of": {"session": str(bundle.sessions[-1]), "phase": "OFFICIAL_CLOSE"},
        },
        "budget": {"maximum_candidates": maximum_candidates, "maximum_numerical_calls": 5000},
        "determinism": {"seed": seed, "thread_limit": 1, "network_disabled": True},
        "output_workspace": "managed",
        "baseline_workspace": "managed",
        "publication_intent": "DEVELOPMENT_EVIDENCE_ONLY",
    }
