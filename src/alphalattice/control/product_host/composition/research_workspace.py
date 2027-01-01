"""One identity-bound Research Workspace manifest and its readback.

The launcher receives a directory. This owner is the only code that turns that
directory into installed strategy artifacts, a catalog and a default selection.
Paths in the manifest are relative to the workspace and confined to it, so a
copied or edited manifest cannot silently point a local product at another
workspace.
"""

from __future__ import annotations

import errno
import json
import os
import shutil
from collections.abc import Callable, Iterable, Mapping
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING, Any, Literal, Self, cast
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, model_validator

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.domain_contracts.project_layout import (
    ARRIVING,
    LEAVING,
    WORKSPACE_LOCK_NAME,
    WorkspaceDataRootRefusal,
    absolute_recorded_data_root,
    keep_question_home,
    project_of,
    question_home,
    read_research_workspace_document,
    resolve_workspace_data_root,
    taken_over_by,
)
from alphalattice.capabilities.domain_contracts.project_layout import (
    RESEARCH_WORKSPACE_MANIFEST_NAME as RESEARCH_WORKSPACE_MANIFEST_NAME,
)
from alphalattice.capabilities.domain_contracts.project_layout import (
    WorkspacePurpose as WorkspacePurpose,
)
from alphalattice.capabilities.domain_contracts.retired_spellings import (
    PREPARED_BEFORE_RENAMES,
    retired_spelling_in,
)
from alphalattice.control.data_platform.data_decision_rule import DataDecisionRule
from alphalattice.control.data_platform.maintenance.contracts import WorkspaceDataUpdateBinding
from alphalattice.control.product_host.composition.committee_materials import AGENDA_LIMIT
from alphalattice.control.product_host.composition.workspace_folder import holds_foreign_files
from alphalattice.control.workspace_runtime.content_store import replace_shared_file
from alphalattice.interface.local_application.failure_codes import public_failure
from alphalattice.investment.portfolio_strategy_lab.application.contracts import (
    ScoreSourceMode,
)
from alphalattice.kernel.config import data_root
from alphalattice.kernel.files import path_spelling, replace_with_retry, resolved_path
from alphalattice.kernel.identity import BLAKE3_PATTERN, is_blake3

if TYPE_CHECKING:
    from alphalattice.control.workspace_runtime.mutation_gate import WorkspaceMutationGate
    from alphalattice.investment.alpha_research.publication.artifacts import (
        AlphaCurrentArtifactStore,
    )
    from alphalattice.investment.alpha_research.scores.model_renewal import (
        AlphaModelLifecycleAdmission,
    )
    from alphalattice.investment.portfolio_strategy_lab.application.strategy_package import (
        InstalledFrozenStrategyCatalog,
        InstalledPackageBinding,
    )


class ResearchWorkspaceError(ValueError):
    """Stable refusal for workspace configuration and admission."""


class PublishedManifestReadbackMemoryError(MemoryError):
    """The manifest replacement finished before its reread ran out of memory."""

    def __init__(self, manifest: ResearchWorkspaceManifest) -> None:
        """Carry the manifest whose replacement completed."""
        super().__init__()
        self.manifest = manifest


class _Contract(BaseModel):  # type: ignore[misc]
    model_config = ConfigDict(extra="forbid", frozen=True)


class ResearchWorkspaceArtifact(_Contract):
    """One installed-strategy artifact rooted inside the Research Workspace."""

    artifact_key: str = Field(min_length=1, max_length=160)
    relative_path: str = Field(min_length=1, max_length=1024)

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_path(self) -> Self:
        """Require a confined relative artifact path.

        Returns:
            This contract after its declared consistency checks.

        Raises:
            ResearchWorkspaceError: Path is absolute, contains backslashes or has dot traversal.
        """
        path = PurePosixPath(self.relative_path)
        if (
            path.is_absolute()
            or "\\" in self.relative_path
            or any(part in ("", ".", "..") for part in path.parts)
        ):
            raise ResearchWorkspaceError("research_workspace.artifact_path_invalid")
        return self


LEGACY_RESEARCH_STRATEGY_ID = "RESEARCH_" + "0" * 32
"""The single research slot's key in the installation list: a manifest holds one slot, and a
minted UUIDv7 is never all zeros."""


class ResearchStrategyInstallation(_Contract):
    """One installed research strategy, keyed by its minted id.

    Its status is `INSTALLED`, `ACTIVE` while a person's activation binds its book, or
    `RETIRED`, which is terminal: a retired strategy's book is no longer installed.
    """

    strategy_id: str = Field(pattern=r"^RESEARCH_[0-9A-F]{32}$")
    artifact: ResearchWorkspaceArtifact
    status: Literal["INSTALLED", "ACTIVE", "RETIRED"]


class ResearchWorkspaceEvidenceReview(_Contract):
    """The optional Evidence/CRO authority package installed in this workspace."""

    relative_path: str = Field(min_length=1, max_length=1024)
    file_digest: str = Field(pattern=BLAKE3_PATTERN)

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_path(self) -> Self:
        """Require a confined relative evidence review path.

        Returns:
            This contract after its declared consistency checks.

        Raises:
            ResearchWorkspaceError: Path is absolute, contains backslashes or has dot traversal.
        """
        path = PurePosixPath(self.relative_path)
        if (
            path.is_absolute()
            or "\\" in self.relative_path
            or any(part in ("", ".", "..") for part in path.parts)
        ):
            raise ResearchWorkspaceError("research_workspace.evidence_review_path_invalid")
        return self


class ResearchWorkspaceScoreInput(_Contract):
    """A component preparation capability, not another executable Portfolio mode."""

    strategy_package_id: str = Field(min_length=1)
    strategy_package_hash: str = Field(pattern=BLAKE3_PATTERN)
    component_id: str | None = Field(default=None, exclude_if=lambda v: v is None)
    authority_relative_path: str = Field(min_length=1)
    authority_hash: str = Field(pattern=BLAKE3_PATTERN)
    source_kind: Literal["WORKSPACE_DATA_FEATURE", "RECORDED_INPUT_SNAPSHOT"]
    observation_snapshot_hash: str | None = Field(default=None, pattern=BLAKE3_PATTERN)

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_source(self) -> Self:
        ResearchWorkspaceArtifact(
            artifact_key="SCORING_AUTHORITY", relative_path=self.authority_relative_path
        )
        if (self.source_kind == "RECORDED_INPUT_SNAPSHOT") != (
            self.observation_snapshot_hash is not None
        ):
            raise ResearchWorkspaceError("research_workspace.scoring_source_invalid")
        return self


class ResearchWorkspaceCalibrationInput(_Contract):
    """A package's calibration seed: an operator's QA epoch, or a person's activation (LS1)."""

    strategy_package_id: str = Field(min_length=1)
    strategy_package_hash: str = Field(pattern=BLAKE3_PATTERN)
    seed_hash: str = Field(pattern=BLAKE3_PATTERN)
    source_kind: Literal["RECORDED_INPUT_SNAPSHOT", "WORKSPACE_DATA_FEATURE"]


class ResearchWorkspaceTakeover(_Contract):
    """What a strategy took over when a person put it to work, written with the row that runs it.

    One write of the manifest is the whole swap. The schedule is moved from this row afterwards,
    so a Host stopped between the two finishes the move when it starts again.
    """

    replaced: tuple[str, ...]
    """The strategies that ran until it started; their records stay under their own names."""
    closes_after: date
    """The last session they decide: the one before this strategy's first."""
    schedule: str | None = Field(default=None, pattern=BLAKE3_PATTERN)
    """The daily schedule's setting the person's yes moved, by its hash; None where none was on."""
    approved_at: datetime
    """When the person said yes, or their first use's agent sent the start under its goal."""
    relayed: dict[str, str] | None = None
    """The question and their words as an agent relayed them; None from their own click."""
    delegation: str | None = Field(default=None, exclude_if=lambda value: value is None)
    """The first use's goal whose sentence was the yes; None where the person was asked."""


class ResearchWorkspaceDecisionUpdate(_Contract):
    """The checkpoint a package's decisions continue, a QA state or a person's activation.

    A person's activation of a reviewed research book runs its strategy forward (LS1, OW12).
    """

    strategy_package_id: str = Field(min_length=1)
    strategy_package_hash: str = Field(pattern=BLAKE3_PATTERN)
    checkpoint_hash: str = Field(pattern=BLAKE3_PATTERN)
    runs: Literal["STRATEGY_FILE"] | None = Field(default=None, exclude_if=lambda v: v is None)
    """A judged strategy file, whose bytes then stand where a package's hash does. It needs no
    installed strategy; None is a package."""
    takeover: ResearchWorkspaceTakeover | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    """What it took over; None for a strategy started beside whatever ran."""
    closes_after: date | None = Field(default=None, exclude_if=lambda value: value is None)
    """The last session it decides, once another took its place: it no longer runs, and its row
    stays only so that what it decided until then is entered and settled under its own name."""


class ResearchWorkspaceExperimentInput(_Contract):
    """An immutable local research input closure, never a caller path grant."""

    input_id: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]{0,95}$")
    binding_hash: str = Field(pattern=BLAKE3_PATTERN)


class ResearchWorkspaceModelTrainingInput(_Contract):
    """A research input/component capability, not a strategy installation."""

    component_id: str = Field(pattern=r"^[A-Z][A-Z0-9_]+$")
    input_binding_hash: str = Field(pattern=BLAKE3_PATTERN)
    source_identity_hash: str = Field(pattern=BLAKE3_PATTERN)
    authority_relative_path: str = Field(min_length=1)
    authority_hash: str = Field(pattern=BLAKE3_PATTERN)

    @property
    def source_handle(self) -> str:
        """Name this component training source with its exact authority identity.

        Returns:
            Normalized component-training handle bound to authority_hash.
        """
        return f"component-training.{self.component_id.lower()}@{self.authority_hash}"

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_path(self) -> Self:
        """Require the declared model training authority path to be confined.

        Returns:
            This contract after its declared consistency checks.

        Raises:
            ResearchWorkspaceError: Authority path is not a valid relative workspace artifact path.
        """
        ResearchWorkspaceArtifact(
            artifact_key="RESEARCH_MODEL_TRAINING", relative_path=self.authority_relative_path
        )
        return self


def component_training_selection(handle: str) -> tuple[str, str | None]:
    """Read legacy component handles and explicit research-input selectors."""
    if not handle.startswith("component-training."):
        raise ResearchWorkspaceError("research_workspace.training_handle_invalid")
    component, separator, binding = handle.removeprefix("component-training.").partition("@")
    if not component or (separator and not is_blake3(binding)):
        raise ResearchWorkspaceError("research_workspace.training_handle_invalid")
    return component.upper(), binding if separator else None


class ResearchWorkspaceManifest(_Contract):
    """The complete local configuration the ordinary launcher may consume."""

    kind: Literal["ResearchWorkspaceManifest"] = "ResearchWorkspaceManifest"
    manifest_schema: Literal["research-workspace-manifest-v2"] = "research-workspace-manifest-v2"
    workspace_id: str = Field(min_length=1, max_length=160)
    default_strategy_package_id: str | None = Field(default=None, min_length=1, max_length=160)
    default_score_source_mode: ScoreSourceMode | None = None
    strategy_installation: Literal["NOT_INSTALLED", "NON_DEFAULT_RESEARCH"] | None = None
    strategy_artifacts: tuple[ResearchWorkspaceArtifact, ...]
    research_strategies: tuple[ResearchStrategyInstallation, ...] | None = None
    """The research strategies drafted from promoted studies, in installation order; the
    installed books' authority stays in `strategy_artifacts`."""
    evidence_review: ResearchWorkspaceEvidenceReview | None = None
    data_update: WorkspaceDataUpdateBinding | None = None
    data_decision_rule: DataDecisionRule | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    committee_agenda_limit: int | None = Field(
        default=None, ge=1, le=24, strict=True, exclude_if=lambda v: v in (None, AGENDA_LIMIT)
    )
    """Identity-bearing maximum seeded agenda size; absent uses the shipped committee default."""
    score_inputs: tuple[ResearchWorkspaceScoreInput, ...] | None = None
    calibration_inputs: tuple[ResearchWorkspaceCalibrationInput, ...] | None = None
    decision_updates: tuple[ResearchWorkspaceDecisionUpdate, ...] | None = None
    experiment_inputs: tuple[ResearchWorkspaceExperimentInput, ...] | None = None
    model_training_inputs: tuple[ResearchWorkspaceModelTrainingInput, ...] | None = None
    data_root: str | None = Field(default=None, exclude_if=lambda value: value is None)
    """Absolute launch location, outside the portable research identity."""
    purpose: WorkspacePurpose = Field(default="RESEARCH", exclude_if=lambda v: v == "RESEARCH")
    manifest_hash: str = Field(pattern=BLAKE3_PATTERN)

    @classmethod
    def create(
        cls,
        *,
        workspace_id: str,
        default_strategy_package_id: str | None,
        default_score_source_mode: ScoreSourceMode | None,
        strategy_artifacts: tuple[ResearchWorkspaceArtifact, ...],
        evidence_review: ResearchWorkspaceEvidenceReview | None = None,
        data_update: WorkspaceDataUpdateBinding | None = None,
        data_decision_rule: DataDecisionRule | None = None,
        committee_agenda_limit: int | None = None,
        score_inputs: tuple[ResearchWorkspaceScoreInput, ...] | None = None,
        calibration_inputs: tuple[ResearchWorkspaceCalibrationInput, ...] | None = None,
        decision_updates: tuple[ResearchWorkspaceDecisionUpdate, ...] | None = None,
        experiment_inputs: tuple[ResearchWorkspaceExperimentInput, ...] | None = None,
        model_training_inputs: tuple[ResearchWorkspaceModelTrainingInput, ...] | None = None,
        strategy_installation: Literal["NOT_INSTALLED", "NON_DEFAULT_RESEARCH"] | None = None,
        data_root: str | None = None,
        research_strategies: tuple[ResearchStrategyInstallation, ...] | None = None,
        purpose: WorkspacePurpose = "RESEARCH",
    ) -> Self:
        """Seal normalized workspace declarations with absent optional fields excluded.

        Args:
            workspace_id: Explicit workspace identity.
            default_strategy_package_id: Optional declared default strategy.
            default_score_source_mode: Optional declared default score source.
            strategy_artifacts: Explicit artifacts ordered by artifact key.
            evidence_review: Optional admitted review declaration.
            data_update: Optional admitted data update declaration.
            data_decision_rule: Optional operator-declared, identity-bearing data policy.
            committee_agenda_limit: Optional identity-bearing maximum seeded committee agenda.
            score_inputs: Optional score source declarations.
            calibration_inputs: Optional calibration source declarations.
            decision_updates: Optional decision checkpoint declarations.
            experiment_inputs: Optional experiment input declarations.
            model_training_inputs: Optional component authority declarations, sorted by
                component/authority.
            strategy_installation: Optional explicit installation mode.
            data_root: Optional absolute launch location, outside the manifest hash.
            research_strategies: Optional research strategies drafted from promoted studies;
                each one's status follows the decision updates that bind its book.

        Returns:
            Validated manifest with canonical identity over its non-null fields.
        """
        ordered = tuple(sorted(strategy_artifacts, key=lambda value: value.artifact_key))
        values: dict[str, object] = {
            "kind": "ResearchWorkspaceManifest",
            "manifest_schema": "research-workspace-manifest-v2",
            "workspace_id": workspace_id,
            "purpose": purpose,
            "default_strategy_package_id": default_strategy_package_id,
            "default_score_source_mode": default_score_source_mode,
            "strategy_artifacts": ordered,
        }
        if evidence_review is not None:
            values["evidence_review"] = evidence_review
        if data_update is not None:
            values["data_update"] = data_update
        if data_decision_rule is not None:
            values["data_decision_rule"] = data_decision_rule
        if committee_agenda_limit is not None:
            try:
                values["committee_agenda_limit"] = TypeAdapter(
                    cls.model_fields["committee_agenda_limit"].rebuild_annotation()
                ).validate_python(committee_agenda_limit)
            except ValidationError as error:
                raise ResearchWorkspaceError(
                    "research_workspace.committee_agenda_limit_invalid"
                ) from error
        if score_inputs is not None:
            values["score_inputs"] = score_inputs
        if calibration_inputs is not None:
            values["calibration_inputs"] = calibration_inputs
        if decision_updates is not None:
            values["decision_updates"] = decision_updates
        if experiment_inputs is not None:
            values["experiment_inputs"] = experiment_inputs
        if model_training_inputs is not None:
            values["model_training_inputs"] = tuple(
                sorted(model_training_inputs, key=lambda v: (v.component_id, v.authority_hash))
            )
        if strategy_installation is not None:
            values["strategy_installation"] = strategy_installation
        if research_strategies:
            bound = {v.strategy_package_id for v in decision_updates or ()}
            values["research_strategies"] = tuple(
                value
                if value.status == "RETIRED"
                else ResearchStrategyInstallation(
                    strategy_id=value.strategy_id,
                    artifact=value.artifact,
                    status="ACTIVE" if value.strategy_id in bound else "INSTALLED",
                )
                for value in research_strategies
            )
        identity = cls.model_construct(**values, manifest_hash="0" * 64).model_dump(
            mode="json", exclude={"manifest_hash"}, exclude_none=True
        )
        return cls(**identity, data_root=data_root, manifest_hash=canonical_hash(identity))

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_identity(self) -> Self:
        """Require exact manifest identity and consistent unique installed bindings.

        Require installation-mode consistency, unique sorted bindings and exact manifest identity.

        Returns:
            This contract after its declared consistency checks.

        Raises:
            ResearchWorkspaceError: Default strategy, installation/artifact keys, input uniqueness
                or canonical manifest binding differs.
        """
        if self.purpose == "TRYOUT" and self.decision_updates:
            raise ResearchWorkspaceError("tryout.write_refused")
        if self.strategy_installation == "NOT_INSTALLED":
            if (
                self.default_strategy_package_id is not None
                or self.default_score_source_mode is not None
                or self.strategy_artifacts
                or self.research_strategies
                or self.score_inputs
                or self.calibration_inputs
                or any(v.runs is None for v in self.decision_updates or ())
            ):
                raise ResearchWorkspaceError("research_workspace.uninstalled_strategy_conflict")
        elif self.strategy_installation == "NON_DEFAULT_RESEARCH":
            from ....investment.portfolio_strategy_lab.policies import (  # lazy: research mode
                lifecycle_research,
            )

            # A research installation has no default; its live bindings are a person's
            # activation of one of its books (LS1), so they may stand beside it.
            # Its installed books' authority, its strategies drafted from studies, or both.
            if (
                self.default_strategy_package_id is not None
                or self.default_score_source_mode is not None
                or tuple(v.artifact_key for v in self.strategy_artifacts)
                not in {(lifecycle_research.ARTIFACT_KEY,), ()}
                or not (self.strategy_artifacts or self.research_strategies)
                or any(
                    v.artifact.artifact_key != lifecycle_research.ARTIFACT_KEY
                    for v in self.research_strategies or ()
                )
            ):
                raise ResearchWorkspaceError("research_workspace.non_default_research_conflict")
        elif self.default_strategy_package_id is None or self.default_score_source_mode is None:
            raise ResearchWorkspaceError("research_workspace.strategy_default_required")
        ids = tuple(v.input_id for v in self.experiment_inputs or ())
        if len(set(ids)) != len(ids):
            raise ResearchWorkspaceError("research_workspace.experiment_input_duplicate")
        training_keys = tuple(
            (v.component_id, v.authority_hash) for v in self.model_training_inputs or ()
        )
        if training_keys != tuple(sorted(set(training_keys))):
            raise ResearchWorkspaceError("research_workspace.model_training_input_duplicate")
        keys = tuple(value.artifact_key for value in self.strategy_artifacts)
        if keys != tuple(sorted(keys)) or len(set(keys)) != len(keys):
            raise ResearchWorkspaceError("research_workspace.artifact_keys_invalid")
        if keys:
            from ....investment.portfolio_strategy_lab.policies import (  # lazy: artifact keys
                installed_strategies,
            )

            unknown = tuple(sorted(set(keys) - set(installed_strategies.STRATEGY_ARTIFACT_KEYS)))
            if unknown:
                raise ResearchWorkspaceError(
                    "research_workspace.artifact_key_unknown:" + ",".join(unknown)
                )
        strategies = tuple(v.strategy_id for v in self.research_strategies or ())
        bound = {v.strategy_package_id for v in self.decision_updates or ()}
        if len(set(strategies)) != len(strategies) or any(
            (v.status == "ACTIVE") != (v.strategy_id in bound)
            for v in self.research_strategies or ()
        ):
            raise ResearchWorkspaceError("research_workspace.research_strategy_invalid")
        if self.data_root is not None:
            try:
                absolute_recorded_data_root(self.data_root)
            except WorkspaceDataRootRefusal as error:
                raise ResearchWorkspaceError(error.failure_code) from error
        identity = self.model_dump(
            mode="json", exclude={"manifest_hash", "data_root"}, exclude_none=True
        )
        if self.manifest_hash != canonical_hash(identity):
            raise ResearchWorkspaceError("research_workspace.manifest_identity_invalid")
        return self

    @classmethod
    def research_only(
        cls,
        workspace_id: str,
        *,
        data_root: str | None = None,
        purpose: WorkspacePurpose = "RESEARCH",
    ) -> Self:
        """Declare a workspace with strategy installation explicitly absent.

        Args:
            workspace_id: Explicit workspace identity.
            data_root: Absolute data root at initialization, when known.

        Returns:
            Sealed NOT_INSTALLED workspace manifest with no strategy defaults or artifacts.
        """
        return cls.create(
            workspace_id=workspace_id,
            default_strategy_package_id=None,
            default_score_source_mode=None,
            strategy_artifacts=(),
            strategy_installation="NOT_INSTALLED",
            data_root=data_root,
            purpose=purpose,
        )

    def research_installations(self) -> tuple[ResearchStrategyInstallation, ...]:
        """The research installation as a list, in installation order.

        A manifest sealed with the single research slot reads as a one-element list, keyed by
        the one id no minted id takes, with no recovery.
        """
        legacy: tuple[ResearchStrategyInstallation, ...] = ()
        if self.strategy_installation == "NON_DEFAULT_RESEARCH" and self.strategy_artifacts:
            from ....investment.portfolio_strategy_lab.policies import (  # lazy: research mode
                installed_strategies,
            )

            (artifact,) = self.strategy_artifacts
            books = {v.strategy_id for v in installed_strategies.FROZEN_RESEARCH_BOOK_RECIPES}
            legacy = (
                ResearchStrategyInstallation(
                    strategy_id=LEGACY_RESEARCH_STRATEGY_ID,
                    artifact=artifact,
                    status="ACTIVE"
                    if any(v.strategy_package_id in books for v in self.decision_updates or ())
                    else "INSTALLED",
                ),
            )
        return (*legacy, *(self.research_strategies or ()))

    def closes_after(self, package_id: str) -> date | None:
        """The last session a strategy decides, once another took its place; None while it runs."""
        rows = self.decision_updates or ()
        return next((v.closes_after for v in rows if v.strategy_package_id == package_id), None)

    @property
    def running_files(self) -> tuple[str, ...]:
        """The strategy files that run, by the names they run under."""
        rows = self.decision_updates or ()
        return tuple(
            row.strategy_package_id
            for row in rows
            if row.runs is not None and row.closes_after is None
        )

    @property
    def runs_files_alone(self) -> bool:
        """Whether strategies run or close here and each is a file, with none installed."""
        rows = self.decision_updates
        return self.strategy_installation == "NOT_INSTALLED" and bool(rows)

    def with_bindings(self, **changes: Any) -> Self:
        """Preserve typed configuration when one owner replaces its bindings."""
        allowed = {
            "evidence_review",
            "data_update",
            "data_decision_rule",
            "committee_agenda_limit",
            "score_inputs",
            "calibration_inputs",
            "decision_updates",
            "experiment_inputs",
            "model_training_inputs",
        }
        if set(changes) - allowed:
            raise ResearchWorkspaceError("research_workspace.binding_field_unknown")
        values = {
            name: getattr(self, name)
            for name in type(self).model_fields
            if name not in {"kind", "manifest_schema", "manifest_hash"}
        }
        return self.create(**{**values, **changes})


@dataclass(frozen=True, slots=True)
class AdmittedResearchWorkspace:
    """Verified manifest plus its installed generic strategy catalog."""

    root: Path
    manifest: ResearchWorkspaceManifest
    catalog: InstalledFrozenStrategyCatalog | None

    def require_catalog(self) -> InstalledFrozenStrategyCatalog:
        """Require the installed frozen strategy catalog before strategy operations.

        Returns:
            Exact admitted strategy catalog.

        Raises:
            ResearchWorkspaceError: Strategy installation is absent.
        """
        if self.catalog is None:
            raise ResearchWorkspaceError("research_workspace.strategy_not_installed")
        return self.catalog


def publish_research_workspace_manifest(
    workspace: Path, manifest: ResearchWorkspaceManifest
) -> Path:
    """Atomically publish a whole manifest file, replacing any there.

    The product never calls it beside its writes: a new workspace's first manifest is
    `create_research_workspace_manifest`, and every change of an existing one is
    `update_research_workspace_manifest` (WM). What still calls it holds the
    workspace alone: a test's fixture, or a script under the workspace's writer lease.
    """
    root = workspace.resolve()
    root.mkdir(parents=True, exist_ok=True)
    destination: Path = root / RESEARCH_WORKSPACE_MANIFEST_NAME
    payload = manifest.model_dump_json(indent=2).encode("utf-8") + b"\n"
    with NamedTemporaryFile(dir=root, prefix=".research-workspace-", delete=False) as handle:
        temporary = Path(handle.name)
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())
    try:
        replace_shared_file(temporary, destination)  # every request reads it
    finally:
        if temporary.exists():
            temporary.unlink()
    return destination


def create_research_workspace_manifest(
    workspace: Path, manifest: ResearchWorkspaceManifest
) -> ResearchWorkspaceManifest:
    """Publish the first manifest of a workspace that has none.

    Args:
        workspace: The workspace, held by its writer lease.
        manifest: Its first manifest.

    Returns:
        The manifest published.

    Raises:
        ResearchWorkspaceError: `research_workspace.manifest_exists` when one is there:
            a change of it goes through `update_research_workspace_manifest`.
    """
    if (workspace.resolve() / RESEARCH_WORKSPACE_MANIFEST_NAME).exists():
        raise ResearchWorkspaceError("research_workspace.manifest_exists")
    publish_research_workspace_manifest(workspace, manifest)
    return manifest


def update_research_workspace_manifest(
    workspace: Path,
    change: Callable[[ResearchWorkspaceManifest], ResearchWorkspaceManifest],
    *,
    gate: WorkspaceMutationGate,
) -> tuple[ResearchWorkspaceManifest, ResearchWorkspaceManifest]:
    """Change the workspace manifest as it stands, under the workspace's mutation gate.

    The manifest is one file its writers replace whole. A writer that read it, built its
    change and published later lost whatever another wrote in between: a strategy
    installation beside a model-training publication, an installation beside a
    preparation's recovery. Here each writer's change is applied to the manifest
    read under the gate, so none replaces what another wrote; a change refuses by
    raising when a field it planned on has moved. The one write of an existing
    manifest (WM).

    Args:
        workspace: The workspace whose manifest changes.
        change: The writer's change, given the current manifest; it returns the new
            one, or the current one when it has nothing to write.
        gate: The workspace's mutation gate: the Host session's, or a writer's own
            while it holds the workspace's writer lease.

    Returns:
        The manifest before the change and after it.

    Raises:
        ResearchWorkspaceError: `research_workspace.publication_readback_failed` when
            the file does not read back as the manifest published.
        PublishedManifestReadbackMemoryError: An allocation failed during the reread
            after the replacement returned. The exception carries the published manifest.
    """
    with gate.hold():
        current = read_research_workspace_manifest(workspace)
        updated = change(current)
        if updated.purpose != current.purpose:
            raise ResearchWorkspaceError("research_workspace.purpose_immutable")
        if updated != current:
            publish_research_workspace_manifest(workspace, updated)
            try:
                readback = read_research_workspace_manifest(workspace)
            except MemoryError as error:
                raise PublishedManifestReadbackMemoryError(updated) from error
            if readback != updated:
                raise ResearchWorkspaceError("research_workspace.publication_readback_failed")
        return current, updated


class ResearchWorkspaceManifestHolder:
    """The one copy of the workspace manifest the Host's applications read.

    The Host refreshes it once when a verified publication moves the manifest, and every
    application reads its `current`, so none keeps a copy of its own to fall behind.
    """

    __slots__ = ("current",)

    def __init__(self, manifest: ResearchWorkspaceManifest) -> None:
        self.current = manifest


def held(
    manifest: ResearchWorkspaceManifest | ResearchWorkspaceManifestHolder,
) -> ResearchWorkspaceManifestHolder:
    """The holder an application reads: the Host's own, or one for a manifest given alone."""
    if isinstance(manifest, ResearchWorkspaceManifestHolder):
        return manifest
    return ResearchWorkspaceManifestHolder(manifest)


def manifest_fields_hash(manifest: ResearchWorkspaceManifest, fields: Iterable[str]) -> str:
    """Name the fields of a manifest a plan reads and writes, by their values.

    A plan binds these, never the whole manifest, so another owner's publication of
    fields the plan does not read leaves it applicable: a model-training publication
    no longer stops a strategy installation or an input capture.

    Args:
        manifest: The manifest as the plan read it, or as it stands when it applies.
        fields: The manifest's field names the plan reads or writes.

    Returns:
        A digest equal whenever those fields are.

    Raises:
        ResearchWorkspaceError: `research_workspace.manifest_field_unknown` for a name
            the manifest does not have.
    """
    names = sorted(set(fields))
    if not names or set(names) - set(type(manifest).model_fields):
        raise ResearchWorkspaceError("research_workspace.manifest_field_unknown")
    values = manifest.model_dump(mode="json")
    # A field the manifest leaves out while absent (`exclude_if`) is named as absent.
    return str(canonical_hash({name: values.get(name) for name in names}))


def initialize_research_workspace(
    workspace: Path, *, purpose: WorkspacePurpose = "RESEARCH"
) -> None:
    """Create configuration only for a genuinely empty workspace, under its lease."""
    from alphalattice.control.workspace_runtime.writer_lease import WorkspaceWriterLease

    root = workspace.resolve()
    if (root / RESEARCH_WORKSPACE_MANIFEST_NAME).exists():
        if (root / ARRIVING).is_dir():
            _left(root, question_home(project_of(root), data_root().resolve()))
        return
    lease = WorkspaceWriterLease.acquire(root)
    try:
        if (root / RESEARCH_WORKSPACE_MANIFEST_NAME).exists():
            return
        if purpose == "RESEARCH" and _took_over_a_question(root):
            return
        if holds_foreign_files(root):
            raise ResearchWorkspaceError("research_workspace.nonempty_manifest_absent")
        create_research_workspace_manifest(
            root,
            ResearchWorkspaceManifest.research_only(
                f"research-{uuid4()}", data_root=str(data_root().resolve()), purpose=purpose
            ),
        )
    finally:
        lease.close()


def _took_over_a_question(workspace: Path) -> bool:
    """Whether the project's first workspace took over what its questions left in the data root,
    by steps that each can be sent again: a stop at any of them leaves `ARRIVING` in the project's,
    which is then the one meant, and the next start goes on. The manifest comes last, so no
    workspace stands before it is whole."""
    from alphalattice.control.workspace_runtime.writer_lease import (  # lazy: a start's lock
        WorkspaceWriterLease,
    )

    home = question_home(project_of(workspace), data_root().resolve())
    if not home.is_dir():
        return False
    # Nobody may serve it while it leaves; a Host that does refuses this start by name, and of two
    # first workspaces the second finds it gone.
    lease = WorkspaceWriterLease.acquire(home, keep_facts=False)
    try:
        arriving, manifest = workspace / ARRIVING, home / RESEARCH_WORKSPACE_MANIFEST_NAME
        begun = taken_over_by(home)
        if begun not in (None, workspace) or not (
            manifest.is_file() or (begun and (home / LEAVING).is_file())
        ):
            return False
        if begun is None:
            if holds_foreign_files(workspace):
                return False
            _without_empty_folders(workspace)
            keep_question_home(home, project_of(workspace), workspace)
            arriving.mkdir()
        if manifest.is_file():
            replace_with_retry(manifest, home / LEAVING)
        for entry in home.iterdir():
            if entry.name not in (WORKSPACE_LOCK_NAME, LEAVING):
                _moved(entry, workspace / entry.name, arriving)
        _moved(home / LEAVING, workspace / RESEARCH_WORKSPACE_MANIFEST_NAME, arriving)
    finally:
        lease.close()
    _left(workspace, home)
    return True


def _without_empty_folders(workspace: Path) -> None:
    """Remove the empty folders a workspace may begin with (`holds_foreign_files`), so that what
    stands in it during a move is what the move placed."""
    for folder, _, _ in workspace.walk(top_down=False):
        if folder != workspace:
            folder.rmdir()


def _left(workspace: Path, home: Path) -> None:
    """Remove what a finished move leaves: the empty old place, and the folder that said it went
    on."""
    if not (home / RESEARCH_WORKSPACE_MANIFEST_NAME).is_file():
        shutil.rmtree(home, ignore_errors=True)
    shutil.rmtree(workspace / ARRIVING, ignore_errors=True)


def _moved(entry: Path, target: Path, arriving: Path) -> None:
    """Move one entry. From another drive it is copied beside its place, has its name once whole,
    and only then leaves the old one: a target that stands is whole."""
    if not target.exists():
        try:
            replace_with_retry(entry, target)
            return
        except OSError as error:
            if error.errno != errno.EXDEV and getattr(error, "winerror", None) != 17:
                raise
        coming = arriving / entry.name
        if coming.is_dir():
            shutil.rmtree(coming)
        if entry.is_dir():
            shutil.copytree(entry, coming, copy_function=_copied)
        else:
            _copied(entry, coming)
        replace_with_retry(coming, target)
    shutil.rmtree(entry) if entry.is_dir() else entry.unlink()


def _copied(source: str | Path, target: str | Path) -> None:
    """Copy one file to another drive and read the copy back, since the first one is removed."""
    from alphalattice.control.workspace_runtime.verified_facts import (  # lazy: only a move
        verified_file_digest,
    )
    from alphalattice.foundation.data_layer.root import link_body  # lazy: only a move takes it

    kept = Path(source)

    def same(copy: Path) -> None:
        if verified_file_digest(copy) != verified_file_digest(kept):
            raise OSError(errno.EIO, "the copy differs from the file it was made of", str(target))

    link_body(kept, Path(target), verify=same)


def select_tryout_workspace(project: Path, requested: Path | None) -> Path:
    """Choose the open tryout, or the next number when its goal has ended."""
    from alphalattice.control.product_host.publication.goals import (  # lazy: read trial state
        GoalStore,
    )

    parent = project / "workspaces"
    if resolved_path(parent) != path_spelling(parent):
        raise ResearchWorkspaceError("tryout.first_use_workspace")
    candidates = {
        int(suffix): path
        for path in (parent.iterdir() if parent.is_dir() else ())
        if (suffix := path.name.removeprefix("tryout-")) != path.name
        and suffix.isascii()
        and suffix.isdecimal()
        and not suffix.startswith("0")
    }
    if requested is not None and requested.parent != parent:
        raise ResearchWorkspaceError("tryout.first_use_workspace")
    pending: Path | None = None
    latest_ended = 0
    vacant: set[int] = set()
    for number in sorted(candidates, reverse=True):
        workspace = candidates[number]
        if resolved_path(workspace) != path_spelling(workspace) or not workspace.is_dir():
            continue
        manifest_path = workspace / RESEARCH_WORKSPACE_MANIFEST_NAME
        if not manifest_path.exists():
            if not holds_foreign_files(workspace):
                vacant.add(number)
            continue
        manifest = read_research_workspace_manifest(workspace)
        if manifest.purpose != "TRYOUT":
            continue
        goal = GoalStore(
            workspace / "artifacts", manifest.workspace_id, manifest.data_root
        ).tryout()
        if goal is None:
            pending = pending or workspace
        elif goal.state == "OPEN":
            if requested is not None and requested != workspace:
                raise ResearchWorkspaceError("tryout.first_use_workspace")
            return workspace
        else:
            latest_ended = max(latest_ended, number)

    # An unallocated number exists within one step beyond the occupied names.
    first_free = next(
        number
        for number in range(latest_ended + 1, latest_ended + len(candidates) + 2)
        if number not in candidates or number in vacant
    )
    selected = pending or parent / f"tryout-{first_free}"
    ended = candidates.get(latest_ended)
    if (
        requested is not None
        and requested != selected
        and (pending is not None or requested != ended)
    ):
        raise ResearchWorkspaceError("tryout.first_use_workspace")
    return selected


def relocate_workspace_data_root(
    workspace: Path, *, admit: Callable[[Path], None]
) -> tuple[str | None, str | None]:
    """Recheck the binding under the existing workspace lease and publish a relocation.

    A root moved into a research workspace, or into the `workspaces` folder that holds this one
    as the guide lays workspaces out, is refused by name before anything moves: a data root is
    kept apart from every workspace.
    """
    from alphalattice.control.workspace_runtime.mutation_gate import (  # lazy: relocation writes
        WorkspaceMutationGate,
    )
    from alphalattice.control.workspace_runtime.writer_lease import (  # lazy: relocation writes
        WorkspaceWriterLease,
    )

    def moved(current: ResearchWorkspaceManifest) -> ResearchWorkspaceManifest:
        chosen, relocate = resolve_workspace_data_root(current.data_root)
        if not relocate:
            return current
        holder = workspace.resolve().parent
        if (holder.name == "workspaces" and chosen.is_relative_to(holder)) or any(
            (folder / RESEARCH_WORKSPACE_MANIFEST_NAME).is_file()
            for folder in (chosen, *chosen.parents)
        ):
            raise WorkspaceDataRootRefusal(
                "research_workspace.data_root_among_workspaces", current.data_root
            )
        admit(chosen)
        return cast(
            ResearchWorkspaceManifest, current.model_copy(update={"data_root": str(chosen)})
        )

    with closing(WorkspaceWriterLease.acquire(workspace.resolve())):
        before, after = update_research_workspace_manifest(
            workspace, moved, gate=WorkspaceMutationGate()
        )
    return before.data_root, after.data_root


def named_workspace_id(workspace: Path) -> str | None:
    """The id the workspace's manifest names it by; None for a folder that has no manifest."""
    if not (workspace.resolve() / RESEARCH_WORKSPACE_MANIFEST_NAME).is_file():
        return None
    return read_research_workspace_manifest(workspace).workspace_id


def read_research_workspace_manifest(workspace: Path) -> ResearchWorkspaceManifest:
    """Open and recursively verify the manifest at the workspace boundary.

    Check the persisted format before validating its fields or resolving any workspace data.
    The first format used SHA-256 seals. A different declared schema or extra field is
    reported as a newer format, with the unknown fields.
    """
    try:
        payload = read_research_workspace_document(workspace)
    except (FileNotFoundError, OSError, json.JSONDecodeError) as error:
        raise ResearchWorkspaceError("research_workspace.manifest_unreadable") from error
    if (
        isinstance(payload, dict)
        and payload.get("manifest_schema") == "research-workspace-manifest"
    ):
        raise ResearchWorkspaceError("research_workspace.manifest_before_blake3")
    retired = retired_spelling_in(payload)
    if retired is not None:
        raise ResearchWorkspaceError(f"{PREPARED_BEFORE_RENAMES}:{retired}")
    try:
        return cast(
            ResearchWorkspaceManifest,
            ResearchWorkspaceManifest.model_validate(payload),
        )
    except ValidationError as error:
        newer = sorted(
            {
                ".".join(str(part) for part in item["loc"])
                for item in error.errors()
                if item["type"] == "extra_forbidden"
                or (
                    item["type"] == "literal_error"
                    and item["loc"] in (("kind",), ("manifest_schema",))
                )
            }
        )
        if newer:
            raise ResearchWorkspaceError(
                "research_workspace.manifest_from_newer_build:" + ",".join(newer)
            ) from error
        # Each field refused and its rule, never the contract's text or a value: a caller
        # reads the code (the text reached an answer as an untyped failure).
        raise ResearchWorkspaceError(
            public_failure(error, "research_workspace.manifest_refused")
        ) from error
    except ValueError as error:
        raise ResearchWorkspaceError("research_workspace.manifest_refused:manifest") from error


def _workspace_training_admission_path(root: Path, authority_relative_path: str) -> Path | None:
    path = (root / authority_relative_path).resolve()
    if not path.is_relative_to(root):
        raise ResearchWorkspaceError("research_workspace.training_source_outside_workspace")
    if path.is_file() or (path / "model-lifecycle-admission.json").is_file():
        return path
    return None


def _bound_training_observations(
    store: AlphaCurrentArtifactStore,
    admission: AlphaModelLifecycleAdmission,
    binding: ResearchWorkspaceModelTrainingInput,
) -> str:
    from alphalattice.investment.alpha_research.scores.model_renewal import (  # lazy: Alpha
        AlphaTrainingObservations,
    )

    observation = store._load(
        "lifecycle-training-observations",
        admission.observations_hash,
        "content_hash",
        AlphaTrainingObservations,
    ).observation_hash
    snapshot = store.load_frozen_observation_snapshot(observation)
    if snapshot.source_binding_hash != binding.source_identity_hash:
        raise ResearchWorkspaceError("research_workspace.training_source_identity_mismatch")
    return observation


def workspace_training_observation_predecessor(
    workspace: Path,
    *,
    store: AlphaCurrentArtifactStore,
    input_binding_hash: str,
    source_identity_hash: str,
) -> str | None:
    """Resolve published observations as a candidate for exact block comparison.

    Args:
        workspace: Research Workspace whose manifest owns the admitted binding.
        store: Artifact store used by the workspace's training publisher.
        input_binding_hash: Exact accepted factor input binding.
        source_identity_hash: Exact current training source identity.

    Returns:
        Sealed observation identity for a matching binding, or None when none is published.

    Raises:
        ResearchWorkspaceError: A matching published binding is inconsistent.
    """
    from alphalattice.investment.alpha_research.scores.model_renewal import (  # lazy: Alpha
        read_lifecycle_admission,
    )

    root = workspace.resolve()
    manifest = read_research_workspace_manifest(root)
    for binding in manifest.model_training_inputs or ():
        if (
            binding.input_binding_hash == input_binding_hash
            and binding.source_identity_hash == source_identity_hash
        ):
            path = _workspace_training_admission_path(root, binding.authority_relative_path)
            if path is None:
                raise ResearchWorkspaceError("research_workspace.training_source_unresolved")
            admission = read_lifecycle_admission(path, expected_hash=binding.authority_hash)
            if admission.component.component_id != binding.component_id:
                raise ResearchWorkspaceError("research_workspace.training_source_unresolved")
            return _bound_training_observations(store, admission, binding)
    return None


def resolve_workspace_model_lifecycle(
    workspace: Path,
    *,
    component_id: str,
    artifact_root: Path | None = None,
    training_authority_hash: str | None = None,
) -> tuple[AlphaCurrentArtifactStore, AlphaModelLifecycleAdmission]:
    """Resolve one installed training source for compiler and authority consumers."""
    from alphalattice.investment.alpha_research.publication.artifacts import (
        AlphaCurrentArtifactStore,
    )
    from alphalattice.investment.alpha_research.scores.model_renewal import (  # lazy: Alpha
        admit_component_inference,
        read_lifecycle_admission,
    )

    root = workspace.resolve()
    artifacts = (artifact_root or root / "artifacts").resolve()
    if not artifacts.is_relative_to(root):
        raise ResearchWorkspaceError("research_workspace.training_artifacts_outside_workspace")
    matches: dict[str, AlphaModelLifecycleAdmission] = {}
    store = AlphaCurrentArtifactStore(artifacts)
    manifest = read_research_workspace_manifest(root)
    bindings = (
        tuple(
            v
            for v in manifest.model_training_inputs or ()
            if v.component_id == component_id and v.authority_hash == training_authority_hash
        )
        if training_authority_hash is not None
        else manifest.score_inputs or ()
    )
    for binding in bindings:
        directory = _workspace_training_admission_path(root, binding.authority_relative_path)
        if directory is not None:
            value = read_lifecycle_admission(directory, expected_hash=binding.authority_hash)
            if value.component.component_id == component_id:
                if isinstance(binding, ResearchWorkspaceModelTrainingInput):
                    admit_component_inference(
                        directory, store=store, expected_hash=binding.authority_hash
                    )
                    _bound_training_observations(store, value, binding)
                matches[value.content_hash] = value
    if len(matches) != 1:
        raise ResearchWorkspaceError("research_workspace.training_source_unresolved")
    return store, next(iter(matches.values()))


def install_frozen_strategies(
    *,
    artifacts: Mapping[str, Path],
    research_strategies: Mapping[str, Path] | None = None,
    workspace: Path | None = None,
) -> tuple[InstalledPackageBinding, ...]:
    """Resolve an installed catalog through the existing strategy admission owner."""
    from ....investment.portfolio_strategy_lab.policies import (  # lazy: installed artifacts
        installed_strategies,
    )

    return installed_strategies.install_frozen_strategies(
        artifacts=artifacts, research_strategies=research_strategies, workspace=workspace
    )


def admit_research_workspace(workspace: Path) -> AdmittedResearchWorkspace:
    """Read the manifest, confine its paths and install its declared catalog."""
    root = workspace.resolve()
    manifest = read_research_workspace_manifest(root)
    if manifest.strategy_installation == "NOT_INSTALLED":
        return AdmittedResearchWorkspace(root=root, manifest=manifest, catalog=None)

    def confined_artifact(binding: ResearchWorkspaceArtifact) -> Path:
        resolved = (root / Path(*PurePosixPath(binding.relative_path).parts)).resolve()
        try:
            resolved.relative_to(root)
        except ValueError as error:
            raise ResearchWorkspaceError("research_workspace.artifact_escapes_workspace") from error
        if not resolved.exists():
            raise ResearchWorkspaceError(
                f"research_workspace.artifact_unreadable:{binding.artifact_key}"
            )
        return resolved

    artifacts = {v.artifact_key: confined_artifact(v) for v in manifest.strategy_artifacts}
    # A retired strategy's book is no longer installed.
    strategies = {
        v.strategy_id: confined_artifact(v.artifact)
        for v in manifest.research_strategies or ()
        if v.status != "RETIRED"
    }
    from ....investment.portfolio_strategy_lab.application import (  # lazy: installed catalog
        strategy_package,
    )

    try:
        bindings = install_frozen_strategies(
            artifacts=artifacts, research_strategies=strategies, workspace=root
        )
        catalog = strategy_package.InstalledFrozenStrategyCatalog(
            bindings, default_strategy_id=manifest.default_strategy_package_id
        )
        if manifest.default_strategy_package_id is not None:
            catalog.select(
                strategy_id=manifest.default_strategy_package_id,
                score_source_mode=manifest.default_score_source_mode,
            )
    except ValueError as error:
        raise ResearchWorkspaceError(f"research_workspace.catalog_refused:{error}") from error
    return AdmittedResearchWorkspace(root=root, manifest=manifest, catalog=catalog)


__all__ = [
    "RESEARCH_WORKSPACE_MANIFEST_NAME",
    "AdmittedResearchWorkspace",
    "PublishedManifestReadbackMemoryError",
    "ResearchWorkspaceArtifact",
    "ResearchWorkspaceError",
    "ResearchWorkspaceEvidenceReview",
    "ResearchWorkspaceExperimentInput",
    "ResearchWorkspaceManifest",
    "ResearchWorkspaceModelTrainingInput",
    "admit_research_workspace",
    "component_training_selection",
    "create_research_workspace_manifest",
    "manifest_fields_hash",
    "publish_research_workspace_manifest",
    "read_research_workspace_manifest",
    "update_research_workspace_manifest",
]
