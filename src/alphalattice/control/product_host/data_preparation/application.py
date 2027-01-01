"""First-use preparation through existing Data/Feature owners and Task Control."""

from __future__ import annotations

import json
import time
from collections import deque
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Annotated, Any, Literal, Self, cast
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError, model_validator

from alphalattice.capabilities.causal_inputs.availability import information_available_at
from alphalattice.capabilities.data.enums import UniverseIndex
from alphalattice.capabilities.data.errors import DataProviderError
from alphalattice.capabilities.data.universe import FROZEN_UNIVERSE_SOURCES
from alphalattice.capabilities.domain_contracts import host_stop
from alphalattice.capabilities.domain_contracts.domain.errors import (
    AlphaLatticeError,
    WorkspaceConflictError,
)
from alphalattice.capabilities.domain_contracts.identity import canonical_hash, schema_structure
from alphalattice.capabilities.domain_contracts.identity_successors import is_current
from alphalattice.capabilities.domain_contracts.project_layout import resolve_playpen_root
from alphalattice.capabilities.domain_contracts.runtime_resources import message_entries
from alphalattice.capabilities.domain_contracts.sealing import (
    scoped_payload_digest,
    seal_model,
    seal_payload_digest,
)
from alphalattice.capabilities.domain_contracts.source_identity import source_rule_closure_hash
from alphalattice.control.data_platform.contracts import DataRemediationExecutionReceipt
from alphalattice.control.data_platform.data_decision_rule import DataDecisionRule
from alphalattice.control.data_platform.delegation import DataIssueDelegation
from alphalattice.control.data_platform.maintenance.contracts import (
    MaintenanceStatus,
    MaintenanceTrigger,
    WorkspaceDataUpdateBinding,
    WorkspaceInputStatus,
    WorkspaceMaintenanceRequest,
    workspace_maintenance_data_policy_hash,
)
from alphalattice.control.data_platform.readiness import (
    SourceLoader,
    WorkspaceConsentAction,
    WorkspaceReadinessConsent,
    WorkspaceReadinessGate,
    build_workspace_readiness,
    latest_settled_session,
    latest_settled_us_session,
    list_named,
)
from alphalattice.control.data_platform.task_telemetry import (
    TaskTelemetry,
)
from alphalattice.control.observation_runtime.telemetry.progress import (
    WorkProgressUpdate,
    WorkspaceProgressPublisher,
)
from alphalattice.control.product_host.composition.application_session import (
    WorkspaceApplicationSession,
)
from alphalattice.control.product_host.composition.plain_refusals import refused
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceManifest,
    read_research_workspace_manifest,
    update_research_workspace_manifest,
)
from alphalattice.control.product_host.composition.task_kinds import admission_waits_for
from alphalattice.control.product_host.composition.workspace import WorkspaceRuntime
from alphalattice.control.product_host.maintenance.data_update import (
    DATA_UPDATE_TASK_KIND,
    PROFILE,
    PreparationInputAfterDate,
    installed_data_update_binding,
    read_workspace_inputs,
)
from alphalattice.control.product_host.research_authoring.factor_inputs import (
    factor_input_paths,
    factor_template,
    factor_workflow,
    normalize_factor_document,
    publish_prepared_factor_inputs,
    read_factor_bundle,
)
from alphalattice.control.product_host.storage.inventory import require_storage_capacity
from alphalattice.control.product_host.storage.plan_previews import (
    PLAN_PREVIEWS_DIRECTORY,
    PreviewRegistry,
)
from alphalattice.control.product_host.storage.retention import (
    require_no_pending_cleanup,
    restored_from_backup,
)
from alphalattice.control.task_control.child import ChildStartFailed, stop_task_workers
from alphalattice.control.task_control.contracts import (
    ResearchGoal,
    ResearchPlan,
    StageFailureCause,
    TaskEvidence,
    TaskExecution,
    TaskExecutionCompatibility,
    TaskInputEnvelope,
    TaskLifecycle,
    TaskRecord,
    TaskReplan,
    WorkItemDefinition,
)
from alphalattice.control.task_control.file_list import LEAST_NAMES, FileList, read_list
from alphalattice.control.task_control.runner import (
    StageDisposition,
    StageExecutionResult,
)
from alphalattice.control.workspace_runtime.artifacts import ArtifactResolver
from alphalattice.control.workspace_runtime.database import WorkspaceDatabase, table_columns
from alphalattice.control.workspace_runtime.network_access import network_access
from alphalattice.foundation.feature_engine.inputs.gateway import FeatureInputPolicy
from alphalattice.foundation.feature_engine.runtime.service import PREPARATION_HOST_LISTINGS
from alphalattice.foundation.feature_engine.runtime.strategy_days import supports_sector_research
from alphalattice.foundation.feature_engine.storage.repositories import (
    FeatureStateRepository,
    PanelStateRepository,
)
from alphalattice.foundation.market_data_ops.runtime.universe_onboarding import (
    CurrentUniverseOnboardingOutcome,
    CurrentUniverseOnboardingStatus,
    DataTargetSessionLag,
    ListingUnitObservation,
    listing_outcome_category,
    provider_retry_at,
)
from alphalattice.foundation.market_data_ops.sources.manifest import UniverseManifest
from alphalattice.foundation.market_data_ops.sources.providers import (
    DEFERRED_PROVIDER_CODES,
    MarketDataProvider,
    fetches_locally,
)
from alphalattice.foundation.market_data_ops.sources.universe import (
    NAMED_MARKET_STANDARD,
    NASDAQ_100_STANDARD,
    ORIGINAL_RESEARCH_WHITELIST_STANDARD,
    ResearchWhitelistStandard,
    bootstrap_from_candidate_manifest_document,
    candidate_manifest_document,
    named_market_candidates,
)
from alphalattice.foundation.market_data_ops.storage.duckdb import (
    MarketDataRepository,
    holds_market,
)
from alphalattice.foundation.market_data_ops.storage.listing_terms import WORKBOOK_FILE
from alphalattice.interface.local_application.dispatcher import CommandAdmission
from alphalattice.interface.local_application.goals import NASDAQ_100
from alphalattice.interface.local_application.questions import network_question
from alphalattice.kernel import storage
from alphalattice.kernel.execution import EVENTS, ExecutionStopped
from alphalattice.kernel.files import read_replaced
from alphalattice.kernel.identity import BLAKE3_PATTERN
from alphalattice.markets import Market, holding_market

from .left_out import not_in_the_list

TASK_KIND = "workspace_preparation"
STAGES = ("freeze_sources", "prepare_data", "prepare_features", "publish_inputs", "verify_inputs")
PUBLISHING = "publishing"
ONBOARDING = "onboarding"
"""The onboarding a preparation's data stage runs, recorded once as it starts; its preview reads
that onboarding alone."""
"""Each manifest a preparation is about to publish, recorded under the mutation gate before the
write, so a request in between finds the Host's own manifest owned (the stage record follows)."""


ListingUnitState = Literal[
    "PENDING",
    "RAW_READY",
    "QUALITY_ELIGIBLE",
    "QUALITY_INELIGIBLE",
    "FEATURE_READY",
    "RAW_FAILED",
    "AUDIT_FAILED",
]


def strategy_requests(
    manifest: ResearchWorkspaceManifest, *, sector_research: bool
) -> dict[str, dict[str, str]]:
    """What a prepared workspace offers of its research strategy, beside a study on its input.

    With no research strategy installed, `strategy controls` names the strategy's required
    Alpha and Risk studies; once one is installed, its book's controls.
    """
    if manifest.strategy_installation == "NON_DEFAULT_RESEARCH":
        return {"strategy_book": {"operation": "CONTROLS"}}
    return (
        {"strategy_controls": {"operation": "RESEARCH_STRATEGY_CONTROLS"}}
        if sector_research
        else {}
    )


class ListingActivityRow(BaseModel):  # type: ignore[misc]
    """Retain one announced listing-unit transition and its distinct observation clocks.

    One listing-unit transition as the onboarding runner announced it: the symbol,
    the exact listing, the durable state it took, where its bars came from when that is
    known, and two instants that are not the same thing -- `observed_at` is the runner's
    run instant (the `observed_at` its whole run, and every unit of it, is recorded
    under; not a per-listing completion clock) and `noted_at` is the preparation owner's
    clock when the announcement arrived, right after the durable write. Never a payload.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    listing_id: str = Field(min_length=1, max_length=160)
    symbol: str = Field(min_length=1, max_length=40)
    state: ListingUnitState
    observed_at: AwareDatetime
    noted_at: AwareDatetime
    origin: Literal["ACQUIRED", "RETAINED", "LOCAL"] | None = None
    raw_through: date | None = None
    failure_code: str | None = Field(default=None, max_length=120)
    reasons: tuple[str, ...] = ()
    tail_acquired: bool = False


class ListingActivityCounts(BaseModel):  # type: ignore[misc]
    """Retain runner-derived listing-unit counts at the latest snapshot boundary.

    The runner's own unit counts at the last chunk boundary, advanced by every transition
    announced since: the same quantities as the chunk record (raw availability, quality,
    Feature admission and failures kept apart), at the snapshot's boundary rather than the
    chunk's. Derived from the runner's retained progress and every announcement, never from
    the bounded rows below; reconciled to the runner's count at each chunk boundary.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    candidates: int = Field(ge=0)
    raw_ready: int = Field(ge=0)
    quality_eligible: int = Field(ge=0)
    feature_ready: int = Field(ge=0)
    failed: int = Field(ge=0)
    exclusion_counts: dict[str, Annotated[int, Field(ge=0)]] | None = None


class ListingActivitySnapshot(BaseModel):  # type: ignore[misc]
    """Retain a bounded atomic activity sidecar for one exact task execution.

    The Task-bound sidecar of recent listing activity: a bounded snapshot of one
    execution's latest unit transitions and its counts at that boundary, replaced
    atomically, never an event history. `observed` counts every transition of the
    execution, `retained` the rows kept, `dropped` the difference (disclosed, not
    reconstructed).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    task_id: str = Field(min_length=1)
    input_hash: str = Field(min_length=1)
    execution_id: str = Field(min_length=1)
    stage: str
    sequence: int = Field(ge=1)
    observed: int = Field(ge=0)
    retained: int = Field(ge=0)
    dropped: int = Field(ge=0)
    written_at: AwareDatetime
    counts: ListingActivityCounts
    rows: tuple[ListingActivityRow, ...]
    content_hash: str = Field(pattern=BLAKE3_PATTERN)

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_bounds(self) -> ListingActivitySnapshot:
        """Require an installed activity stage and exact observed/retained/dropped counts.

        Returns:
            This contract after its declared consistency checks.

        Raises:
            ValueError: Stage is unknown or counts do not describe retained rows.
        """
        if self.stage not in STAGES:
            raise ValueError("listing activity names an unknown stage")
        if self.retained != len(self.rows) or self.observed != self.retained + self.dropped:
            raise ValueError("listing activity counts do not describe its rows")
        return self


_LISTING_BINDING_KEYS = frozenset({"content_hash", "task_id", "input_hash"})


class _ListingActivityDelivery:
    """Optional, bounded and coalesced: the recent listing-unit transitions of one stage
    execution and their counts, recorded as one Task-bound span per delivery on the held log.

    Bounds: at most `RETAIN` rows are kept; one delivery attempt per `COALESCE_UNITS`
    observations or `COALESCE_SECONDS` of the product clock -- whether the last attempt
    succeeded or not -- plus one at each chunk boundary (`flush`); each attempt appends one
    observation, with no delivery retry. The
    observer is synchronous in the runner's thread, so those bounds are the cost the
    runner pays: a few milliseconds per unit on average, never a wait per unit and never
    a stop, a retry or a change of the work. A failed attempt is counted with its typed
    cause; the retained rows and counts wait for the next attempt, which carries them all.

    Counts start from the runner's retained progress (the store's units when the stage
    entered) and advance with every announcement by the affected listing's own transition
    -- from the state the run loaded it in, or the state this delivery last heard for it,
    to the announced state -- under the runner's state semantics; the chunk boundary
    reconciles them to the runner's outcome, which the durable chunk record also carries."""

    RETAIN = 96
    COALESCE_UNITS = 5
    COALESCE_SECONDS = 1.0

    def __init__(
        self,
        owner: WorkspacePreparationApplication,
        task: TaskRecord,
        binding: dict[str, str],
        path: Path,
        seed: CurrentUniverseOnboardingOutcome,
    ) -> None:
        self.owner, self.task_key, self.binding, self.path = owner, str(task.task_id), binding, path
        self.delivery = owner.telemetry.delivery(task.task_id, "listing-activity")
        self.rows: deque[dict[str, Any]] = deque(maxlen=self.RETAIN)
        self.counts = self._counts_of(seed)
        self.states: dict[str, str] = {}  # the last state announced per listing, this execution
        self.categories: dict[str, str | None] = {}
        self.observed = 0
        self.sequence = 0
        self.pending = 0
        self.dirty = False
        now = owner.clock()
        self.attempted_at = now
        self.written_at = now

    @staticmethod
    def _counts_of(outcome: CurrentUniverseOnboardingOutcome) -> dict[str, Any]:
        return {
            "candidates": outcome.candidates,
            "raw_ready": outcome.raw_ready,
            "quality_eligible": outcome.quality_eligible,
            "feature_ready": outcome.feature_ready,
            "failed": outcome.failed,
            "exclusion_counts": dict(outcome.exclusion_counts) or None,
        }

    _QUALITY = frozenset({"QUALITY_ELIGIBLE", "FEATURE_READY"})
    _FAILED = frozenset({"RAW_FAILED", "QUALITY_INELIGIBLE", "AUDIT_FAILED"})

    def _count(self, observation: ListingUnitObservation) -> None:
        # The runner counts a unit as raw-ready once it holds bars (a later failure keeps
        # them), as quality-eligible while it is QUALITY_ELIGIBLE or FEATURE_READY, and as
        # failed in RAW_FAILED, QUALITY_INELIGIBLE or AUDIT_FAILED. Each announcement moves
        # the counts by what this listing left and what it entered: a retained listing
        # whose audit fails while it is still PENDING adds a failure and revokes nothing;
        # one that fails after its quality admission gives that admission back.

        prior = self.states.get(observation.listing_id, observation.run_start_state)
        state = observation.state
        self.states[observation.listing_id] = state
        counts = self.counts
        if state == "RAW_READY" and prior == "PENDING":
            counts["raw_ready"] += 1
        counts["quality_eligible"] += int(state in self._QUALITY) - int(prior in self._QUALITY)
        counts["feature_ready"] += int(state == "FEATURE_READY") - int(prior == "FEATURE_READY")
        counts["failed"] += int(state in self._FAILED) - int(prior in self._FAILED)
        category = listing_outcome_category(state, observation.reasons, observation.failure_code)
        previous = self.categories.get(observation.listing_id)
        if (exclusions := counts["exclusion_counts"]) is not None:
            for kind, change in ((previous, -1), (category, 1)):
                if kind is not None and kind.lower() in exclusions:
                    exclusions[kind.lower()] += change
        self.categories[observation.listing_id] = category

    def observe(self, observation: ListingUnitObservation) -> None:
        now = self.owner.clock()
        self.rows.append(
            ListingActivityRow(
                listing_id=observation.listing_id,
                symbol=observation.symbol,
                state=observation.state,
                observed_at=observation.observed_at,
                noted_at=now,
                origin=observation.origin,
                raw_through=observation.raw_through,
                failure_code=observation.failure_code,
                reasons=observation.reasons,
                tail_acquired=observation.tail_acquired,
            ).model_dump(mode="json")
        )
        self._count(observation)
        self.observed += 1
        self.pending += 1
        self.dirty = True
        if (
            self.pending >= self.COALESCE_UNITS
            or (now - self.attempted_at).total_seconds() >= self.COALESCE_SECONDS
        ):
            self._attempt(now)

    def flush(self, outcome: CurrentUniverseOnboardingOutcome | None = None) -> None:
        """The chunk boundary: the runner's own counts replace the replayed ones, and one
        attempt carries everything retained since the last successful delivery."""

        if outcome is not None:
            counts = self._counts_of(outcome)
            if counts != self.counts:
                self.counts = counts
                self.dirty = True
        if self.dirty:
            self._attempt(self.owner.clock())

    def _attempt(self, now: datetime) -> None:
        # The coalescing budget restarts at every attempt, refused or not: a refusal costs
        # one bounded wait per budget, never one per unit.

        self.pending = 0
        self.attempted_at = now
        data: dict[str, Any] = {
            **self.binding,
            "sequence": self.sequence + 1,
            "observed": self.observed,
            "retained": len(self.rows),
            "dropped": self.observed - len(self.rows),
            "written_at": now.isoformat(),
            "counts": dict(self.counts),
            "rows": list(self.rows),
        }
        data["content_hash"] = canonical_hash(data)
        self.delivery["attempts"] += 1
        try:
            self.owner.telemetry.record_json(self.path, data)
        except (OSError, ValueError, RuntimeError, AlphaLatticeError) as error:
            self.owner.telemetry.delivery_failed(self.delivery, "LISTING_ACTIVITY", error)
            return
        self.sequence += 1
        self.dirty = False
        self.written_at = now
        self.delivery["delivered"] += 1
        self.delivery["last_delivered_at"] = now.isoformat()
        self.owner.telemetry.last_valid[(self.task_key, "listing-activity")] = data


IMPLEMENTATION_ROLE = "product_host.workspace_preparation"
"""The role a move of this implementation is recorded under in `config/identity-successors/`,
so a plan sealed under its predecessor stays current (LAWS.md ID1)."""


def _implementation() -> str:
    root = resolve_playpen_root(Path(__file__))
    source = source_rule_closure_hash(
        root=root,
        semantic_owner="product_host",
        numerical_role="WORKSPACE_PREPARATION",
        tracked_paths=(
            "src/alphalattice/control/product_host/data_preparation/application.py",
            "src/alphalattice/control/data_platform/readiness.py",
            "src/alphalattice/control/data_platform/candidate_requalification.py",
            "src/alphalattice/control/data_platform/data_decision_rule.py",
            "src/alphalattice/control/product_host/composition/workspace.py",
            "src/alphalattice/control/product_host/research_authoring/factor_inputs.py",
            "src/alphalattice/kernel/shared_kernel/persistence.py",
        ),
    )
    return str(
        canonical_hash({"source": source, "data_decision_rule": DataDecisionRule().rule_hash})
    )


class WorkspacePreparationPlan(BaseModel):  # type: ignore[misc]
    """Seal workspace preparation scope, target session and optional exact predecessor inputs."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    workspace_manifest: ResearchWorkspaceManifest
    binding: WorkspaceDataUpdateBinding
    target_session: date
    planned_at: datetime
    implementation_hash: str
    plan_hash: str
    existing_inputs: WorkspaceInputStatus | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    predecessor_task_id: UUID | None = Field(default=None, exclude_if=lambda v: v is None)
    information_cutoff_at: AwareDatetime | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    first_use_list: str | None = Field(default=None, exclude_if=lambda v: v is None)
    """The Nasdaq-100 where the first use it serves starts on it; no name is the large list."""

    @property
    def standard(self) -> ResearchWhitelistStandard:
        """What its list is made of and asked for."""
        if self.named is not None:
            return NAMED_MARKET_STANDARD
        named = self.first_use_list == NASDAQ_100
        return NASDAQ_100_STANDARD if named else ORIGINAL_RESEARCH_WHITELIST_STANDARD

    @property
    def named(self) -> FileList | None:
        """The person's explicit list, when preparation is for a second market."""
        return None if self.first_use_list is None else read_list(self.first_use_list)

    @property
    def venue(self) -> Market | None:
        """The declared market of the scored list, or the existing US default."""
        return None if (names := self.named) is None else names.venue

    @classmethod
    def create(cls, **values: Any) -> Self:
        """Seal an explicit workspace preparation plan.

        Args:
            values: Explicit model fields excluding the generated self identity.

        Returns:
            Validated model with canonical plan_hash; construction grants no execution or
            publication authority.

        Raises:
            pydantic.ValidationError: Fields or declared consistency violate the concrete model.
        """

        return seal_model(cls, values, field="plan_hash")

    def target_changed(self, latest: date) -> bool:
        """An ordinary preview follows the latest session; an explicit dated cap may precede it."""
        if self.information_cutoff_at:
            latest = min(latest, self.information_cutoff_at.date())
        return self.target_session != latest

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_identity(self) -> Self:
        """Require exact plan identity, aware planning time and qualified reused inputs.

        Returns:
            This contract after its declared consistency checks.

        Raises:
            ValueError: Plan identity/time or reused-input readiness/target differs.
        """
        if (
            self.plan_hash != canonical_hash(self.model_dump(mode="json", exclude={"plan_hash"}))
            or self.planned_at.tzinfo is None
            or (
                self.existing_inputs is not None
                and (
                    self.existing_inputs.readiness_status != "RESEARCH_READY"
                    or self.target_session != self.existing_inputs.panel_through
                )
            )
        ):
            raise ValueError("workspace_preparation.plan_invalid")
        return self


def _preparation_source_view(
    local_data: bool, first_use_list: str | None = None
) -> dict[str, str | list[str]]:
    """The source policy reported by preparation plans and readbacks."""
    small = first_use_list == NASDAQ_100
    return {
        "source_mode": "PREVIEW_EXISTING_DATA_REUSE"
        if local_data
        else "ACQUIRE_DECLARED_SOURCES_AFTER_CONFIRMATION",
        "sources": [
            "yfinance",
            *(
                f"{index.value}: {source.uri}"
                for index, source in FROZEN_UNIVERSE_SOURCES.items()
                if index is UniverseIndex.NASDAQ100 or not small
            ),
        ],
        "limits": [
            "CURRENT_UNIVERSE_RESEARCH_ONLY",
            "NO_DATA_API_KEY",
            "NO_FOUNDATION_OR_STRATEGY_ACTIVATION",
        ],
    }


def _prepared_panel_day(inputs: WorkspaceInputStatus) -> date:
    """A local preparation predecessor must hold its admitted research Panel."""
    if inputs.panel_through is None:
        raise ValueError("workspace_preparation.qualified_local_inputs_required")
    return inputs.panel_through


class WorkspacePreparationApplication:
    """Own explicitly confirmed workspace preparation and its task-bound retained checkpoints."""

    task_kind = TASK_KIND
    replans = (
        TaskReplan(
            task_kind=TASK_KIND,
            preview="WORKSPACE_PREPARE_PLAN",
            admitting="WORKSPACE_PREPARE_CONFIRM",
        ),
    )
    """The re-plan of the Task kind this owner admits, which the recovery view offers."""

    def __init__(
        self,
        session: WorkspaceApplicationSession,
        *,
        clock: Callable[[], datetime],
        provider: MarketDataProvider | None = None,
        source_loader: SourceLoader | None = None,
        recorded_data_confirmation: Callable[[DataRemediationExecutionReceipt], bool] | None = None,
        data_rule: Callable[[UUID], Any] | None = None,
        first_use_list: Callable[[], str | None] | None = None,
    ):
        """Wire retained preparation authority, optional sources and task telemetry.

        Args:
            session: Retained workspace writer/task session.
            clock: Explicit observed-time source.
            provider: Optional admitted market data provider.
            source_loader: Optional admitted source capture loader.
            recorded_data_confirmation: Owner proof of a retained first-use data decision.
            data_rule: The Host's rule for a first use's own data issues, by its Task.
            first_use_list: The list the workspace's open first use starts on, if it names one.
        """
        self.session, self.clock = session, clock
        self._first_use_list = first_use_list or (lambda: None)
        self.provider, self.source_loader = provider, source_loader
        self.recorded_data_confirmation = recorded_data_confirmation
        self.data_rule = data_rule or (lambda _task_id: None)
        self.last_plan: WorkspacePreparationPlan | None = None
        # The newest plan, sealed on disk: a confirm after a restart finds it, and a newer
        # plan removes it, one preparation running at a time.
        self._previews: PreviewRegistry[WorkspacePreparationPlan] = PreviewRegistry(
            model=WorkspacePreparationPlan,
            clock=clock,
            capacity=1,
            root=session.workspace / "runtime" / PLAN_PREVIEWS_DIRECTORY / "workspace-preparation",
            single=True,
        )
        self.data_issue_delegation = DataIssueDelegation(session.workspace)
        # The Task-bound telemetry sidecars (work progress, listing activity) beside this
        # owner's stage records; shared with the data update owner.
        self.telemetry = TaskTelemetry(
            session.workspace, root="runtime/preparation", stages=STAGES, clock=clock
        )

    def _gate(self) -> WorkspaceReadinessGate:
        return self._market_gate()

    def _market_gate(self, of: Market | None = None) -> WorkspaceReadinessGate:
        return build_workspace_readiness(
            MarketDataRepository(self.session.workspace),
            profile_path=PROFILE,
            provider=self.provider,
            source_loader=self.source_loader,
            of=of,
        )

    def _sources_allowed(self) -> None:
        if not network_access(self.session.workspace, now=self.clock()).allowed and (
            self.source_loader is None or not fetches_locally(self.provider)
        ):
            raise ValueError("workspace_preparation.source_access_not_admitted")

    def tasks(self) -> tuple[TaskRecord, ...]:
        """Read only retained workspace preparation task declarations.

        Returns:
            Ordered preparation tasks from Task Control.
        """
        return tuple(
            t for t in self.session.task_control_registry.tasks() if t.task_kind == TASK_KIND
        )

    def has_tasks(self) -> bool:
        """Whether a preparation Task was ever admitted: one count, no record read."""
        return bool(self.session.task_control_registry.has_tasks(TASK_KIND))

    def task_subject(self, task: TaskRecord) -> dict[str, object]:
        """Read the admitted date from this owner's canonical Task, without delegation IO."""

        try:
            if task.task_kind != TASK_KIND:
                raise ValueError("workspace_preparation.task_not_admitted")
            plan = WorkspacePreparationPlan.model_validate(task.input.payload["plan"])
        except (KeyError, ValidationError):
            return {"subject_refusal": refused("workspace_preparation.task_not_admitted")}
        return {"subject_context": {"date": plan.target_session.isoformat()}}

    def _data_issue_view(
        self, latest: TaskRecord | None, successor: TaskRecord | None, inputs: object
    ) -> tuple[list[dict[str, Any]] | None, bool]:
        """The companies a data fault left out of a prepared input, in words, or none; and whether
        a stopped Task still owes a data choice."""
        from .remediation import WorkspaceDataIssueApplication  # lazy: not at start

        stopped = bool(
            latest
            and successor is None
            and latest.lifecycle is TaskLifecycle.BLOCKED
            and latest.failure_code == "data.truth_review_required"
        )
        if not inputs and not stopped:
            return None, False
        issues = WorkspaceDataIssueApplication(
            self.session,
            self.clock,
            recorded_data_confirmation=self.recorded_data_confirmation,
            preparation_current=self.binding_current,
        )
        left_out = issues.left_out() if inputs else None
        return left_out or None, stopped and not issues.current_decisions_ready()

    def _not_in_the_list(self, task: TaskRecord) -> list[dict[str, Any]]:
        """The companies this Task's list was asked for and does not have, once it is made."""
        if (made := self._load(task.task_id, ONBOARDING, optional=True)) is None:
            return []  # it took a list that stood
        market, list_id = MarketDataRepository(self.session.workspace), str(made["onboarding_id"])
        units = market.current_universe_onboarding_listings(list_id)
        reasons = (
            {
                one.listing_id: one.reasons
                for one in market.current_universe_quality_admissions(list_id)
            }
            if any(one.state == "QUALITY_INELIGIBLE" for one in units)
            else {}
        )
        said: list[dict[str, Any]] = not_in_the_list(
            (one.symbol, one.state, reasons.get(one.listing_id, ()), one.failure_code)
            for one in units
        )
        return said

    def binding_current(self, task: TaskRecord) -> bool:
        """The preparation owner alone decides whether a sealed implementation can continue."""

        return is_current(
            IMPLEMENTATION_ROLE, self._stored_plan(task).implementation_hash, _implementation()
        )

    def readback(self, task_id: UUID | None = None) -> dict[str, Any]:
        """Read the selected preparation task and its exact retained verified input state.

        An explicit Task selects its own published input, never another Task's. Missing or
        wrong-kind selections refuse by name. A bare read discovers the latest preparation,
        or the workspace's verified inputs when no preparation exists.
        """

        manifest = read_research_workspace_manifest(self.session.workspace)
        tasks = self.tasks()
        latest = tasks[-1] if tasks else None
        if task_id is not None:
            selected = next((v for v in tasks if v.task_id == task_id), None)
            if selected is None:
                try:
                    other = self.session.task_control_registry.task(task_id)
                except KeyError:
                    other = None
                return {
                    "status": "REFUSED",
                    "failure_code": "workspace_preparation.task_kind_mismatch"
                    if other is not None
                    else "workspace_preparation.task_not_found",
                    "requested_task_id": str(task_id),
                    "task_kind": other.task_kind if other is not None else None,
                    "latest_task_id": str(latest.task_id) if latest else None,
                }
            latest = selected
        workspace_inputs = [v.model_dump(mode="json") for v in manifest.experiment_inputs or ()]
        # Task Control records success with the final verification receipt.
        published = (
            self._load(latest.task_id, STAGES[4], optional=True)
            if latest is not None and latest.lifecycle is TaskLifecycle.SUCCEEDED
            else None
        )
        inputs = (
            [v for v in workspace_inputs if v["binding_hash"] == published["binding_hash"]]
            if published is not None
            else []
            if latest
            else workspace_inputs
        )
        local_data = holds_market(self.session.workspace)
        successor = next(
            (
                task
                for task in tasks
                if latest is not None
                and task.input.payload.get("source_task_id") == str(latest.task_id)
            ),
            None,
        )
        replan = bool(
            latest
            and successor is None
            and latest.lifecycle is TaskLifecycle.BLOCKED
            and not is_current(
                IMPLEMENTATION_ROLE,
                self._stored_plan(latest).implementation_hash,
                _implementation(),
            )
        )
        left_out, truth_review_pending = self._data_issue_view(latest, successor, inputs)
        data = None if latest is None else self._load(latest.task_id, STAGES[1], optional=True)
        lacks: list[dict[str, Any]] = []
        workbook_on = None
        if latest is not None and data is not None:  # its list is made
            lacks = self._not_in_the_list(latest)
            if self._stored_plan(latest).venue is not None:
                workbook_on = data.get("listing_workbook_reused_on")
        source_view = _preparation_source_view(local_data, self._first_use_list())
        sector_research = bool(inputs and successor is None) and supports_sector_research(
            self.session.workspace
        )
        return {
            "status": latest.lifecycle.value
            if latest
            else "RESEARCH_INPUTS_READY"
            if inputs
            else "LOCAL_DATA_PRESENT"
            if local_data
            else "INITIALIZATION_REQUIRED",
            "source_mode": source_view["source_mode"],
            # A stopped preparation's way on; any other read orders nothing.
            "next_action": "DATA_ISSUES"
            if truth_review_pending
            else "WORKSPACE_PREPARE_PLAN"
            if replan
            else None,
            "next_requests": {
                "successor": {
                    "operation": "WORKSPACE_PREPARE_READBACK",
                    "task_id": str(successor.task_id),
                }
            }
            if successor is not None
            else {
                **({"issues": {"operation": "DATA_ISSUES"}} if truth_review_pending else {}),
                **(
                    {
                        "confirm": {
                            "operation": "WORKSPACE_PREPARE_CONFIRM",
                            "preparation_plan_hash": latest.input.payload["plan"]["plan_hash"],
                        }
                    }
                    if latest is not None
                    and self._resumable(latest)
                    and not replan
                    and not truth_review_pending
                    else {}
                ),
                **(
                    {"plan": {"operation": "WORKSPACE_PREPARE_PLAN"}}
                    if (replan and not truth_review_pending) or (not latest and not inputs)
                    else {}
                ),
                **(strategy_requests(manifest, sector_research=sector_research) if inputs else {}),
                **{
                    "research_controls:" + item["binding_hash"]: {
                        "operation": "EXPERIMENT_CONTROLS",
                        "research_input_id": item["input_id"],
                        "input_binding_hash": item["binding_hash"],
                    }
                    for item in inputs
                    if sector_research
                },
            },
            "superseded_by_task_id": str(successor.task_id) if successor else None,
            "superseded_task_ids": sorted(
                {
                    str(task.input.payload["source_task_id"])
                    for task in tasks
                    if task.lifecycle is TaskLifecycle.SUCCEEDED
                    and task.input.payload.get("source_task_id") is not None
                    and str(self._stored_plan(task).predecessor_task_id)
                    == task.input.payload["source_task_id"]
                }
            ),
            "confirmation_available": False
            if replan or successor is not None or truth_review_pending
            else None,
            "execution_binding_changed": replan,
            "task_id": str(latest.task_id) if latest else None,
            "selected": task_id is not None,
            "latest_task_id": str(tasks[-1].task_id) if tasks else None,
            "plan_hash": latest.input.payload["plan"]["plan_hash"] if latest else None,
            "failure_code": latest.failure_code if latest else None,
            "inputs": inputs,
            "left_out": [*lacks, *(left_out or ())] or None,
            "published_binding_hash": published["binding_hash"] if published else None,
            **({"listing_workbook_reused_on": workbook_on} if workbook_on is not None else {}),
            "profile": (
                self._stored_plan(latest).binding.market_profile_id
                if latest is not None
                else "us-current-index-research"
            ),
            "sources": source_view["sources"],
            "limits": source_view["limits"],
            **self.activity_readback(latest),
        }

    def preview(self, task_id: UUID | None = None) -> dict[str, Any]:
        """PREPARATION_PREVIEW: what a person can see while a preparation runs, read-only.

        Once its sources are frozen, the universe it prepares; once its data stage has loaded
        listings, a preliminary market view over them (`onboarding_preview`, bound to the
        onboarding this Task's data stage ran, its ONBOARDING record): each loaded listing's recent
        moves, and the loaded set's breadth. A preparation that reused the workspace's qualified
        data loads nothing and says so (PREVIEW_UNAVAILABLE). `state` says in one sentence what
        the view is. Nothing is written or sealed, and no stage, study or review reads it.
        """
        tasks = self.tasks()
        task = (
            next((t for t in tasks if t.task_id == task_id), None)
            if task_id is not None
            else (tasks[-1] if tasks else None)
        )
        if task is None:
            return {"status": "REFUSED", "failure_code": "workspace_preparation.task_not_found"}
        body: dict[str, Any] = {
            "task_id": str(task.task_id),
            "lifecycle": task.lifecycle.value,
            "current_stage": task.active_work_item_id,
        }
        sources = self._load(task.task_id, STAGES[0], optional=True)
        if sources is None:
            return {
                "status": "PREVIEW_WAITING",
                **body,
                "state": "The universe is shown once the preparation has frozen its sources.",
            }
        candidate = sources.get("candidate")
        if candidate is None:  # stage 1 reused the workspace's qualified data: nothing loads
            return {
                "status": "PREVIEW_UNAVAILABLE",
                **body,
                "source_mode": sources.get("source_mode"),
                "state": "This preparation reuses the workspace's qualified local data, so no "
                "listings load and there is no preliminary view; its inputs are read when it ends.",
            }
        names = {
            str(item["symbol"]): str(item["source_memberships"][0]["company_name"])
            for item in candidate["candidates"]
            if item["source_memberships"]
        }
        indexes: dict[str, int] = {}
        for item in candidate["candidates"]:
            for index in {str(m["index"]) for m in item["source_memberships"]}:
                indexes[index] = indexes.get(index, 0) + 1
        universe = {
            "listings": len(candidate["candidates"]),
            "by_index": dict(sorted(indexes.items())),
            "as_of": candidate["as_of_timestamp"],
        }
        owned = self._load(task.task_id, ONBOARDING, optional=True)
        market = (
            MarketDataRepository(self.session.workspace).onboarding_preview(
                str(owned["onboarding_id"])
            )
            if owned is not None and holds_market(self.session.workspace)
            else None
        )
        ready = task.lifecycle is TaskLifecycle.SUCCEEDED
        loaded, total = (market["loaded"], market["candidates"]) if market else (0, len(names))
        if market:
            rows = market["listings"]
            for row in rows:
                row["name"] = names.get(str(row.get("symbol")))
            moves = sorted(r["return_1m"] for r in rows if r.get("return_1m") is not None)
            market["breadth"] = {
                "listings_with_a_month": len(moves),
                "share_up_1m": round(sum(m > 0 for m in moves) / len(moves), 4) if moves else None,
                "median_return_1m": moves[len(moves) // 2] if moves else None,
            }
        return {
            "status": "PREVIEW",
            **body,
            "preliminary": not ready,
            "state": "Research inputs ready; this view is over the listings the preparation loaded."
            if ready
            else f"{loaded} of {total} listings loaded; preliminary, not research inputs, "
            "and it changes as listings load.",
            "universe": universe,
            "market": market,
            "hydration": (self._load(task.task_id, "progress", optional=True) or {}).get(
                "hydration"
            ),
        }

    def activity_readback(self, task: TaskRecord | None) -> dict[str, Any]:
        """Read task-bound work once, keeping its sample and actual work clocks separate."""
        work = self.telemetry.work_progress(task) if task else None
        listings = self._listing_activity(task) if task else None
        instants = []
        if work and work["availability"] == "BOUND":
            instants.append(self.telemetry.instant(work["updated_at"]))
        if listings and listings["availability"] == "BOUND":
            instants.extend(self.telemetry.instant(row["noted_at"]) for row in listings["rows"])
        return {
            "progress": self._load(task.task_id, "progress", optional=True) if task else None,
            "work_progress": work,
            "listing_activity": listings,
            "activity_timing": {
                "stage": task.active_work_item_id,
                "sampled_at": self.clock().isoformat(),
                "last_work_at": max(instants).isoformat() if instants else None,
            }
            if task
            else None,
        }

    def replan_request(self, task: TaskRecord) -> dict[str, object]:
        """Offer the retained preparation's own list when the Task is replanned."""
        named = self._stored_plan(task).named
        request: dict[str, object] = {"operation": "WORKSPACE_PREPARE_PLAN"}
        if named is not None:
            request["table_names"] = named.value
        return request

    def replan_refusal(self, task: TaskRecord) -> str | None:
        """Why no plan can resume this stopped preparation, as the Host's recovery view reads it.

        Args:
            task: The stopped preparation Task a recovery would resume.

        Returns:
            The refusal code that names why, or None when a plan resumes it.
        """
        from .remediation import preparation_replan_refusal  # lazy: not at start

        refused: str | None = preparation_replan_refusal(
            self.session.task_control_registry, self.session.workspace, task
        )
        return refused

    def _resumable(self, task: TaskRecord, *, already_admitted: bool = False) -> bool:
        """An admitted grant covers data review and cleared storage, never deferred work."""
        return (
            already_admitted
            and task.lifecycle
            in {
                TaskLifecycle.RECOVERY_REQUIRED,
                TaskLifecycle.QUEUED,
                TaskLifecycle.RUNNING,
                TaskLifecycle.CANCEL_REQUESTED,
                TaskLifecycle.SUCCEEDED,
            }
        ) or (
            task.lifecycle is TaskLifecycle.BLOCKED
            and (
                not already_admitted
                or task.failure_code in {"data.truth_review_required", "catalog.replace_blocked"}
            )
            and self.replan_refusal(task) is None
        )

    def retry_after(self, task: TaskRecord) -> datetime | None:
        """Read the provider's retained time for this preparation, if one was recorded."""
        progress = self._load(task.task_id, "progress", optional=True) or {}
        retry = progress.get("retry_after_at")
        return datetime.fromisoformat(retry) if retry else None

    def deferred_task(self, plan_hash: str) -> TaskRecord | None:
        """Find the preparation that still holds this exact plan at a provider deferral."""
        return next(
            (
                task
                for task in self.tasks()
                if task.lifecycle in {TaskLifecycle.DEFERRED, TaskLifecycle.BLOCKED}
                and task.input.payload["plan"]["plan_hash"] == plan_hash
            ),
            None,
        )

    def _held_list(self, manifest: ResearchWorkspaceManifest) -> Literal["nasdaq-100"] | None:
        """The one index list the workspace's own companies are of, where they are of one."""
        assert manifest.data_update is not None
        mine = MarketDataRepository(
            self.session.workspace
        ).current_quality_filtered_research_manifest(
            market_profile_id=manifest.data_update.market_profile_id
        )
        return NASDAQ_100 if mine is not None and mine.has_small_sectors else None

    def _restored_through(self, manifest: ResearchWorkspaceManifest) -> date | None:
        """The last session of a workspace's prices where a backup gave it them and nothing has
        worked out its Features from them yet, since a restore keeps no Panel; else None. Its
        preparation ends on that session, and the next data update fetches the days since."""
        store = MarketDataRepository(self.session.workspace)
        if (
            manifest.data_update is None
            or not restored_from_backup(self.session.workspace)
            or not store.path.is_file()
        ):
            return None
        profile = manifest.data_update.market_profile_id
        record = store.readiness.load(profile)
        if (
            record is None
            or record.status != "FEATURE_BUILDING"
            or record.active_manifest_id is None
            or PanelStateRepository(
                store.database, market_data=store
            ).feature_panel_snapshot_for_active(profile)
            is not None
        ):
            return None
        active = store.load_universe_manifest(record.active_manifest_id)
        through: date | None = store.manifest_raw_through(active)
        return through

    def _restored_empty(self, manifest: ResearchWorkspaceManifest) -> bool:
        """Whether a backup that held no prices gave the workspace its market store: it names no
        company, so its preparation fetches them as a first use does."""
        store = MarketDataRepository(self.session.workspace)
        if (
            manifest.data_update is None
            or not restored_from_backup(self.session.workspace)
            or not store.path.is_file()
            or store.readiness.load(manifest.data_update.market_profile_id) is not None
        ):
            return False
        with store.database.connect(read_only=True) as connection:
            return not table_columns(connection, "listing") or (
                storage.first(connection.execute("SELECT 1 FROM listing LIMIT 1")) is None
            )

    def _source_plan(
        self,
        manifest: ResearchWorkspaceManifest,
        resume: UUID | None,
        requested_formation_session: date | None,
        requested_information_cutoff_at: datetime | None,
        now: datetime,
        *,
        named: FileList | None = None,
    ) -> WorkspacePreparationPlan | dict[str, Any]:
        """Admit exact local/predecessor coverage or bind new acquisition to the date's cutoff."""

        existing_inputs, predecessor, named_list, held = None, None, None, None
        if resume is not None:
            task = self.session.task_control_registry.task(resume)
            if refused := self.replan_refusal(task):
                raise ValueError(refused)
            predecessor = self._stored_plan(task)
            existing_inputs, named_list = predecessor.existing_inputs, predecessor.first_use_list
        elif named is not None:
            named_list = named.line
        elif (held := self._restored_through(manifest)) is not None:
            named_list = self._held_list(manifest)
        elif holds_market(self.session.workspace) and not self._restored_empty(manifest):
            if manifest.data_update is None:
                raise ValueError("workspace_preparation.existing_data_requires_explicit_binding")
            try:
                existing_inputs = read_workspace_inputs(
                    self.session.workspace,
                    manifest.data_update,
                    through=requested_formation_session,
                )
            except PreparationInputAfterDate as error:
                return {
                    "status": "REFUSED",
                    "failure_code": error.failure_code,
                    "target_session": str(requested_formation_session),
                    "source_through": str(error.through),
                    "source_inputs": error.state.model_dump(mode="json"),
                    "next_requests": {"readback": {"operation": "WORKSPACE_PREPARE_READBACK"}},
                }
            if existing_inputs.readiness_status != "RESEARCH_READY":
                raise ValueError("workspace_preparation.qualified_local_inputs_required")
            named_list = self._held_list(manifest)
        else:
            named_list = NASDAQ_100 if self._first_use_list() == NASDAQ_100 else None
        named = None if named_list is None else read_list(named_list)
        venue = None if named is None else named.venue
        target = (
            predecessor.target_session
            if predecessor is not None
            else _prepared_panel_day(existing_inputs)
            if existing_inputs is not None
            else held or latest_settled_session(now, of=venue)
        )
        return WorkspacePreparationPlan.create(
            workspace_manifest=manifest,
            binding=installed_data_update_binding(self.session.workspace, of=venue),
            target_session=min(target, requested_formation_session)
            if requested_formation_session is not None
            else target,
            first_use_list=named_list,
            planned_at=now,
            implementation_hash=_implementation(),
            existing_inputs=existing_inputs,
            predecessor_task_id=resume,
            information_cutoff_at=predecessor.information_cutoff_at
            if predecessor is not None
            else requested_information_cutoff_at
            if requested_information_cutoff_at is not None
            and information_available_at(requested_information_cutoff_at) <= now
            else None,
        )

    def plan(
        self,
        *,
        network_delegation: str | None = None,
        recovery_task_id: UUID | None = None,
        requested_formation_session: date | None = None,
        requested_information_cutoff_at: datetime | None = None,
        list_names: str | None = None,
    ) -> dict[str, Any]:
        """Preview preparation or exact recovery within its retained date and authority."""
        from .remediation import superseded_preparations  # lazy: not at start

        recovery = (
            self.session.task_control_registry.task(recovery_task_id)
            if recovery_task_id is not None
            else None
        )
        if recovery is not None:
            self._stored_plan(recovery)
            if (refused := self.replan_refusal(recovery)) is not None:
                raise ValueError(refused)
        named = None
        if recovery is not None:  # the plan it retained; names sent beside it are not read
            named = self._stored_plan(recovery).named
        elif list_names is not None:
            try:
                named = read_list(f"names: {list_names}", least=LEAST_NAMES)
            except ValueError as error:  # too few, one that is no ticker, or of two markets
                raise ValueError("workspace_preparation.named_market_missing") from error
        venue = None if named is None else named.venue
        if named is not None:
            if venue is None:
                raise ValueError("workspace_preparation.named_market_missing")
            holding_market(venue)
        manifest = read_research_workspace_manifest(self.session.workspace)
        if venue is None and manifest.experiment_inputs and self._unready_anchor(manifest) is None:
            return {
                **self.readback(),
                "status": "ALREADY_PREPARED",
                "next_action": None,
            }
        producer = self.session.task_control_registry.pending_task_for_kind(DATA_UPDATE_TASK_KIND)
        if producer is not None and venue is None:
            task_id = str(producer.task_id)
            local_data = holds_market(self.session.workspace)
            return {
                "status": producer.lifecycle.value,
                "task_id": task_id,
                "lifecycle": producer.lifecycle.value,
                "confirmation_available": False,
                "plan_hash": None,
                **_preparation_source_view(local_data, self._first_use_list()),
                "next_action": None,
                "next_requests": {"producer": {"operation": "STATUS", "task_id": task_id}},
            }
        tasks = self.tasks()
        tasks = (
            tuple(task for task in tasks if self._stored_plan(task).first_use_list == named.line)
            if named is not None
            else tuple(task for task in tasks if self._stored_plan(task).venue is None)
        )
        superseded = superseded_preparations(self.session.task_control_registry, tasks)
        if recovery is not None:
            tasks = (recovery,)
        unfinished = [
            t
            for t in tasks
            if str(t.task_id) not in superseded
            and t.lifecycle not in {TaskLifecycle.SUCCEEDED, TaskLifecycle.CANCELLED}
        ]
        resume = next(
            (
                t.task_id
                for t in reversed(tasks)
                if t.lifecycle is TaskLifecycle.CANCELLED
                and self._load(t.task_id, STAGES[0], optional=True) is not None
            ),
            None,
        )
        if unfinished:
            previous = unfinished[-1]
            same_binding = self._stored_plan(previous).implementation_hash == _implementation()
            if (
                previous.lifecycle is not TaskLifecycle.BLOCKED
                or self._load(previous.task_id, STAGES[0], optional=True) is None
                or (
                    same_binding
                    and (
                        recovery_task_id is None
                        or previous.failure_code == "data.truth_review_required"
                    )
                )
            ):
                return (
                    {
                        **self.readback(previous.task_id),
                        "predecessor_task_id": str(previous.task_id),
                    }
                    if recovery is not None
                    else self.readback(previous.task_id)
                    if named is not None
                    else self.readback()
                )
            resume = previous.task_id
        now = self.clock()
        candidate_plan = self._source_plan(
            manifest,
            resume,
            requested_formation_session,
            requested_information_cutoff_at,
            now,
            named=named,
        )
        if isinstance(candidate_plan, dict):
            return candidate_plan
        prior = self.last_plan
        plan = (
            prior
            if prior is not None
            and all(
                getattr(prior, field) == getattr(candidate_plan, field)
                for field in (
                    "workspace_manifest",
                    "binding",
                    "target_session",
                    "implementation_hash",
                    "existing_inputs",
                    "predecessor_task_id",
                    "information_cutoff_at",
                    "first_use_list",
                )
            )
            else candidate_plan
        )
        # One assignment publishes the newest plan for the next plan's comparison; the
        # answer is built from this plan and resume alone.
        self.last_plan = plan
        captured_source = None
        recovery_work = None
        candidate_count = None
        if resume is not None:
            previous, captured_source = self._predecessor(plan)
            candidate_count = len(
                bootstrap_from_candidate_manifest_document(
                    captured_source["candidate"]
                ).candidate_symbols
            )
            retained = [
                item.stage_id
                for item in self.session.task_control_registry.work_items(previous.task_id)
                if item.lifecycle.value == "VERIFIED"
                and self._load(previous.task_id, item.stage_id, optional=True) is not None
            ]
            reused = [stage for stage in retained if stage == STAGES[0]]
            recovery_work = {
                "retained_verified_stages": retained,
                "reused_stages": reused,
                "remaining_stages": [stage for stage in STAGES if stage not in reused],
                "local_units": "REVALIDATE_AND_REUSE_COMPLETED_UNITS",
                "sources_may_be_accessed": ["yfinance"],
                "network_requests": "UNKNOWN_UNTIL_EXECUTION",
                "detail": (
                    "Captured sources are reused; completed local units are revalidated and "
                    "reused; missing units may access yfinance again. Remaining time is unknown."
                ),
            }
        try:
            if plan.existing_inputs is None:
                self._sources_allowed()
            access_failure = None
        except ValueError as error:
            access_failure = str(error)
        self._previews.remember(plan)
        readback = self.readback()
        # One answer, one instruction: admitted sources (a Host-supplied provider included) say
        # nothing about the network, whose own way on (a restart without the offline switch)
        # would contradict the offered confirmation; only a refusal carries it.
        refusal = (
            {}
            if access_failure is None
            else {
                "network_access": network_access(self.session.workspace, now=self.clock()).body(
                    for_refusal=True, delegation=network_delegation
                ),
                "workspace_path": str(self.session.workspace),
            }
        )
        # Past the person's own stop no request opens it, so the plan puts their question.
        stopped = refusal and not cast(Any, refusal["network_access"])["next_requests"]
        asked = network_question(self.session.workspace, self.clock()) if stopped else []
        workbook = None if plan.venue is None else plan.venue.listing_terms
        lot_fallback = (
            message_entries()["report.strategy.native_single_share_sizing"]["words"]
            if workbook
            else {}
        )
        return {
            "status": "CONFIRMATION_REQUIRED",
            "confirmation_available": access_failure is None,
            "source_access_failure": access_failure,
            "source_access": {
                "status": "ADMITTED" if access_failure is None else "NETWORK_CONTROL_REQUIRED",
                **refusal,
                "authorization_required": access_failure is not None,
                "verified_source_checkpoint_retained": captured_source is not None,
                "network_requests": "UNKNOWN_UNTIL_EXECUTION",
            },
            "plan_hash": plan.plan_hash,
            "resume_from_cancelled_task": str(resume)
            if resume
            and self.session.task_control_registry.task(resume).lifecycle is TaskLifecycle.CANCELLED
            else None,
            "predecessor_task_id": str(resume) if resume else None,
            "recovery_work": recovery_work,
            "target_session": str(plan.target_session),
            "initial_history_years": plan.standard.minimum_history_calendar_years
            if plan.existing_inputs is None
            else None,
            "source_mode": "REUSE_CAPTURED_SOURCES_REVALIDATE_LOCAL_STATE"
            if resume
            else "ACQUIRE_APPROVED_SOURCES"
            if plan.existing_inputs is None
            else "REUSE_QUALIFIED_LOCAL_DATA_NO_DOWNLOAD",
            "candidate_count": candidate_count,
            "candidate_count_basis": "VERIFIED_SOURCE_CHECKPOINT"
            if captured_source is not None
            else "KNOWN_AFTER_SOURCE_CAPTURE",
            "universe": plan.first_use_list
            if plan.venue is not None
            else (
                "current S&P 500 union NASDAQ-100 union DJIA"
                if plan.first_use_list is None
                else "current NASDAQ-100"
            ),
            "quality": {"maximum_missing_ratio": 0.02, "maximum_consecutive_missing_sessions": 20},
            "sources": [
                "yfinance",
                *(source["source_uri"] for source in captured_source["candidate"]["sources"]),
            ]
            if captured_source is not None
            else ["yfinance"]
            if workbook
            else readback["sources"],
            **(
                {
                    "listing_workbook": {
                        "en": (
                            f"Optional. Open {workbook} in your browser and save the workbook "
                            f"as {WORKBOOK_FILE} in this workspace. " + lot_fallback["en"]
                        ),
                        "zh-CN": (
                            f"可省略。用浏览器打开 {workbook}。"
                            f"将下载的名册保存在工作区的 {WORKBOOK_FILE}。" + lot_fallback["zh-CN"]
                        ),
                    },
                }
                if workbook
                else {}
            ),
            "next_action": "WORKSPACE_PREPARE_CONFIRM"
            if access_failure is None
            else "ASK_A_PERSON_TO_ALLOW_NETWORK_ACCESS"
            if asked
            else "ADMIT_SOURCE_ACCESS_THEN_PREVIEW_AGAIN",
            **({"person_questions": asked} if asked else {}),
            "next_requests": (
                {
                    "confirm": {
                        "operation": "WORKSPACE_PREPARE_CONFIRM",
                        "preparation_plan_hash": plan.plan_hash,
                    },
                    **{
                        "confirm_with_grant:" + grant["grant_hash"]: {
                            "operation": "WORKSPACE_PREPARE_CONFIRM",
                            "preparation_plan_hash": plan.plan_hash,
                            "data_issue_grant_hash": grant["grant_hash"],
                        }
                        for grant in self.data_issue_delegation.active_grants(now=now)
                        if str(plan.predecessor_task_id) == grant["preparation_task_id"]
                    },
                }
                if access_failure is None
                else {}
            ),
            "limits": readback["limits"],
        }

    def delegated_resume_allowed(self, plan_hash: str, grant_hash: str | None) -> bool:
        """Verify an exact unexpired delegation, recorded decision and preparation predecessor.

        Args:
            plan_hash: Exact requested predecessor or successor plan.
            grant_hash: Optional exact data issue delegation grant.

        Returns:
            Whether the granted external-automation decision authorizes this exact retained resume
            scope.
        """
        if grant_hash is None:
            return False
        grant = self.data_issue_delegation.read(grant_hash, now=self.clock())
        tasks = self.tasks()
        predecessor = next(
            (task for task in tasks if str(task.task_id) == grant["preparation_task_id"]),
            None,
        )
        if predecessor is None or (
            grant["preparation_task_id"],
            grant["preparation_plan_hash"],
        ) != (str(predecessor.task_id), predecessor.input.payload["plan"]["plan_hash"]):
            return False
        if plan_hash == grant["preparation_plan_hash"]:
            if not self._resumable(predecessor, already_admitted=True):
                return False
        elif not self.data_issue_delegation.matches_resume(
            grant,
            task_id=str(predecessor.task_id),
            plan_hash=grant["preparation_plan_hash"],
            lifecycle=predecessor.lifecycle.value,
            failure_code=predecessor.failure_code,
        ):
            return False
        market = MarketDataRepository(self.session.workspace)
        panel = PanelStateRepository(market.database, market_data=market)
        resolution = panel.feature_input_resolution(grant["case_token"])
        try:
            receipt = DataRemediationExecutionReceipt.model_validate(
                (resolution or {}).get("receipt")
            )
        except (ValueError, TypeError):
            return False
        if (receipt.actor_submission.actor_kind.value, receipt.actor_submission.actor_id) != (
            "EXTERNAL_AUTOMATION",
            self.data_issue_delegation.actor_id(grant_hash),
        ) or tuple(
            getattr(receipt.policy_decision, key)
            for key in ("case_token", "evidence_hash", "option_id", "option_hash")
        ) != tuple(
            grant[key] for key in ("case_token", "evidence_hash", "option_id", "option_hash")
        ):
            return False
        if plan_hash == predecessor.input.payload["plan"]["plan_hash"]:
            return True
        # Retire this successor reader only after no retained BLOCKED Task carries a
        # non-current implementation hash; the old grant still binds its exact predecessor.
        # A grant-bound successor can be repeated or recovered after a Host
        # restart. Its admitted envelope, rather than this process's last
        # preview, proves the exact predecessor and grant scope.
        admitted = next(
            (
                task
                for task in tasks
                if task.input.payload["plan"]["plan_hash"] == plan_hash
                and task.input.payload.get("source_task_id") == str(predecessor.task_id)
                and task.input.payload.get("data_issue_grant_hash") == grant_hash
                and task.input.payload.get("caller") == "EXTERNAL_AUTOMATION"
            ),
            None,
        )
        if admitted is not None:
            self._of(admitted)
            return True
        plan = self._planned(plan_hash)
        if plan is None or plan.predecessor_task_id != predecessor.task_id:
            return False
        self._predecessor(plan)
        self._require(plan)
        return True

    def require_confirmation_caller(
        self,
        plan_hash: str,
        *,
        caller: str,
        grant_hash: str | None,
        requested_formation_session: date | None = None,
        requested_information_cutoff_at: datetime | None = None,
    ) -> None:
        """Require lawful caller authority and the open first use's bound on the exact plan."""
        self._require_requested_date(
            plan_hash, requested_formation_session, requested_information_cutoff_at
        )
        if caller == "HUMAN" and grant_hash is not None:
            raise ValueError("workspace_preparation.human_confirmation_does_not_use_delegation")
        if caller == "EXTERNAL_AUTOMATION" and grant_hash is None:
            # The plan's own Task keeps the grant a person admitted it under: its resume needs no
            # second copy, and the validator still checks that grant's term and scope. A new
            # admission has no such Task and names its grant.
            grant_hash = next(
                (
                    str(task.input.payload["data_issue_grant_hash"])
                    for task in self.tasks()
                    if task.input.payload["plan"]["plan_hash"] == plan_hash
                    and task.lifecycle is not TaskLifecycle.CANCELLED
                    and task.input.payload.get("caller") == "EXTERNAL_AUTOMATION"
                    and task.input.payload.get("data_issue_grant_hash")
                ),
                None,
            )
            if grant_hash is None:
                # The original Human Task keeps its grant in the exact accepted decision,
                # not a rewritten input. New work still validates the live term and receipt.
                grant_hash = next(
                    (
                        grant["grant_hash"]
                        for grant in self.data_issue_delegation.active_grants(now=self.clock())
                        if grant["preparation_plan_hash"] == plan_hash
                        and self.delegated_resume_allowed(plan_hash, grant["grant_hash"])
                    ),
                    None,
                )
                if grant_hash is not None:
                    return
        if caller != "HUMAN" and not (
            caller == "EXTERNAL_AUTOMATION" and self.delegated_resume_allowed(plan_hash, grant_hash)
        ):
            raise ValueError("workspace_preparation.human_confirmation_required")

    def _require_requested_date(
        self, plan_hash: str, formation: date | None, cutoff: datetime | None
    ) -> None:
        """A retained Task or runnable preview cannot cross the workspace's dated boundary."""

        if formation is None:
            return
        retained = next(
            (t for t in self.tasks() if t.input.payload["plan"]["plan_hash"] == plan_hash), None
        )
        if (
            retained is not None
            and retained.lifecycle is TaskLifecycle.BLOCKED
            and (refused := self.replan_refusal(retained))
        ):
            raise ValueError(refused)
        plan = self._stored_plan(retained) if retained else self._planned(plan_hash)
        if plan is not None and (
            plan.target_session > formation
            or (
                cutoff is not None
                and information_available_at(cutoff) <= self.clock()
                and (plan.information_cutoff_at is None or plan.information_cutoff_at > cutoff)
            )
        ):
            raise ValueError("workspace_preparation.preview_stale")

    def confirm(
        self, plan_hash: str, *, caller: str, grant_hash: str | None = None
    ) -> CommandAdmission:
        """Confirm exact preparation under the shared revocation/admission mutation gate.

        Args:
            plan_hash: Exact current preview or retained task plan.
            caller: Declared human or granted external-automation caller.
            grant_hash: Optional exact resume delegation.

        Returns:
            Exact reused/recoverable or newly admitted task identity/lifecycle.

        Raises:
            ValueError: Caller, retry time, preview/source/predecessor scope is invalid or another
                task must finish or recover.
        """

        with self.session.mutation_gate.hold():
            # Revocation and admission share the mutation gate: a check made before
            # acquiring it cannot authorize work after a concurrent revocation.
            self.require_confirmation_caller(plan_hash, caller=caller, grant_hash=grant_hash)
            registry = self.session.task_control_registry
            for task in self.tasks():
                if (
                    task.input.payload["plan"]["plan_hash"] != plan_hash
                    or task.lifecycle is TaskLifecycle.CANCELLED
                ):
                    continue
                if task.lifecycle is TaskLifecycle.SUCCEEDED:
                    return CommandAdmission(task.task_id, task.lifecycle.value, joined=True)
                if task.lifecycle is not TaskLifecycle.BLOCKED:
                    same = registry.duplicate_admission(input_envelope=task.input, plan=task.plan)
                    if same is None:
                        continue
                    task = same.record
                    if task.lifecycle is not TaskLifecycle.DEFERRED:
                        return CommandAdmission(
                            task.task_id, task.lifecycle.value, joined=same.duplicate_active
                        )
                if task.lifecycle is TaskLifecycle.BLOCKED and (
                    refused := self.replan_refusal(task)
                ):
                    raise ValueError(refused)
                retry = self.retry_after(task)
                if retry is not None and self.clock() < retry:
                    raise ValueError("workspace_preparation.retry_not_due")
                retry_plan = self._of(task)
                if retry_plan.existing_inputs is None:
                    self._sources_allowed()
                reopened = registry.mark_recovery_required(
                    task_id=task.task_id,
                    failure_code=task.failure_code or "workspace_preparation.retry_due",
                    observed_at=self.clock(),
                    allow_blocked=task.lifecycle is TaskLifecycle.BLOCKED,
                )
                return CommandAdmission.reopened(task, reopened)
            plan = self._planned(plan_hash)
            if plan is None:
                raise ValueError("workspace_preparation.preview_required")
            require_no_pending_cleanup(self.session.workspace)
            resume = plan.predecessor_task_id
            if plan.existing_inputs is None:
                self._sources_allowed()
            current = self._require(plan)
            anchor = self._unready_anchor(plan.workspace_manifest)
            if anchor is not None and not any(
                entry.input_id == "factor-development" and entry.binding_hash == anchor
                for entry in current.experiment_inputs or ()
            ):
                raise ValueError("workspace_preparation.preview_stale")
            from .model_training import pinned_to_unready_anchor  # lazy: admission

            for t in self.session.task_control_registry.tasks():
                if (
                    admission_waits_for(self.session.task_control_registry, t, stopped=True)
                    and t.task_id != plan.predecessor_task_id
                    and (anchor is None or not pinned_to_unready_anchor(t, anchor))
                    and str(t.task_id)
                    not in {v.input.payload.get("source_task_id") for v in self.tasks()}
                ):
                    raise ValueError(
                        f"workspace_preparation.finish_or_recover_existing_task:{t.task_id}"
                    )
            approved_at = self.clock()
            if (
                resume is None
                and plan.existing_inputs is None
                and plan.target_changed(
                    latest_settled_session(approved_at, of=plan.venue)
                    if plan.venue is not None
                    else (
                        self._restored_through(plan.workspace_manifest)
                        or latest_settled_us_session(approved_at)
                    )
                )
            ):
                raise ValueError("workspace_preparation.preview_stale")
            if resume is not None:
                self._predecessor(plan)
            envelope = TaskInputEnvelope.create(
                task_kind=TASK_KIND,
                input_schema_id="workspace-preparation-input",
                payload={
                    "plan": plan.model_dump(mode="json"),
                    "approved_at": approved_at.isoformat(),
                    "caller": caller,
                    **(
                        {"data_issue_grant_hash": grant_hash}
                        if caller == "EXTERNAL_AUTOMATION"
                        else {}
                    ),
                    **({"source_task_id": str(resume)} if resume else {}),
                },
            )
            goal = ResearchGoal.create(
                goal_kind="PREPARE_RESEARCH_WORKSPACE",
                input_hash=envelope.input_hash,
                deliverable_kind="FactorInputBundle",
                summary="Prepare current-universe research inputs, not a strategy or Foundation.",
            )
            workflow_hash = canonical_hash(STAGES)
            workflow = ResearchPlan.create(
                goal_hash=goal.goal_hash,
                workflow_definition_hash=workflow_hash,
                verifier_catalog_hash=workflow_hash,
                work_items=tuple(
                    WorkItemDefinition.create(
                        stage_id=s,
                        dependency_ids=STAGES[:i],
                        verifier_id=f"workspace_preparation.{s}",
                    )
                    for i, s in enumerate(STAGES)
                ),
            )
            admitted = registry.admit(
                input_envelope=envelope, goal=goal, plan=workflow, observed_at=approved_at
            )
            task = admitted.record
            return CommandAdmission(
                task.task_id, task.lifecycle.value, joined=admitted.duplicate_active
            )

    def _unready_anchor(self, manifest: ResearchWorkspaceManifest) -> str | None:
        """Identify a first-use anchor whose own sealed readiness needs replacement, or that a
        restored workspace names and binds again: its backup lists the anchor and never holds it."""
        if manifest.data_update is None:
            return None
        anchor = next(
            (
                item
                for item in manifest.experiment_inputs or ()
                if item.input_id == "factor-development"
            ),
            None,
        )
        if anchor is None:
            return None
        if self._restored_through(manifest) is not None or self._restored_empty(manifest):
            return str(anchor.binding_hash)
        source, _ = factor_input_paths(self.session.workspace, anchor.binding_hash)
        record = MarketDataRepository(source).readiness.load(manifest.data_update.market_profile_id)
        if record is None:
            raise ValueError("research_input.qualified_data_update_required:UNKNOWN")
        return None if record.status == "RESEARCH_READY" else anchor.binding_hash

    def _require(self, plan: WorkspacePreparationPlan) -> ResearchWorkspaceManifest:

        through = cutoff.date() if (cutoff := plan.information_cutoff_at) else None
        current = read_research_workspace_manifest(self.session.workspace)
        restored = current.with_bindings(
            data_update=plan.workspace_manifest.data_update,
            experiment_inputs=plan.workspace_manifest.experiment_inputs,
        )
        if (
            restored != plan.workspace_manifest
            or plan.binding != installed_data_update_binding(self.session.workspace, of=plan.venue)
            or not is_current(IMPLEMENTATION_ROLE, plan.implementation_hash, _implementation())
        ):
            raise ValueError("workspace_preparation.binding_changed")
        if (
            plan.existing_inputs is not None
            and read_workspace_inputs(
                self.session.workspace,
                plan.binding,
                through=through,
            )
            != plan.existing_inputs
        ):
            raise ValueError("workspace_preparation.local_inputs_changed_new_scope_required")
        return current

    def _stored_plan(self, task: TaskRecord) -> WorkspacePreparationPlan:
        if task.task_kind != TASK_KIND:
            raise ValueError("workspace_preparation.task_not_admitted")
        plan: WorkspacePreparationPlan = WorkspacePreparationPlan.model_validate_json(
            json.dumps(task.input.payload["plan"])
        )
        if task.input.payload.get("caller") == "HUMAN":
            return plan
        if DataIssueDelegation.known_successor_receipt(
            task.input.payload
        ) and task.input.payload.get("source_task_id") == str(plan.predecessor_task_id):
            return plan
        grant_hash = task.input.payload.get("data_issue_grant_hash")
        if (
            task.input.payload.get("caller") == "EXTERNAL_AUTOMATION"
            and isinstance(grant_hash, str)
            and plan.predecessor_task_id is not None
            and task.input.payload.get("source_task_id") == str(plan.predecessor_task_id)
            and self.data_issue_delegation.read(grant_hash)["preparation_task_id"]
            == str(plan.predecessor_task_id)
        ):
            return plan
        raise ValueError("workspace_preparation.task_not_admitted")

    def _of(self, task: TaskRecord) -> WorkspacePreparationPlan:
        plan = self._stored_plan(task)
        self._require(plan)
        return plan

    def _predecessor(self, plan: WorkspacePreparationPlan) -> tuple[TaskRecord, dict[str, Any]]:
        if plan.predecessor_task_id is None:
            raise ValueError("workspace_preparation.predecessor_absent")
        previous = self.session.task_control_registry.task(plan.predecessor_task_id)
        original = self._stored_plan(previous)
        if previous.lifecycle not in {TaskLifecycle.CANCELLED, TaskLifecycle.BLOCKED} or any(
            getattr(original, key) != getattr(plan, key)
            for key in (
                "workspace_manifest",
                "binding",
                "target_session",
                "existing_inputs",
                "information_cutoff_at",
            )
        ):
            raise ValueError("workspace_preparation.resume_scope_changed")
        frozen = self._load(previous.task_id, STAGES[0])
        if frozen is None or not any(
            item.stage_id == STAGES[0] and item.lifecycle.value == "VERIFIED"
            for item in self.session.task_control_registry.work_items(previous.task_id)
        ):
            raise ValueError("workspace_preparation.predecessor_source_unverified")
        return previous, frozen

    def _planned(self, plan_hash: str) -> WorkspacePreparationPlan | None:
        """The plan an answer named while it is runnable, kept by the store whether or not the
        Host restarted since; a newer plan supersedes it. Never this Host's memory alone,
        which ran a plan past its hour that a restarted Host refused."""
        return self._previews.runnable(plan_hash)

    def _path(self, task_id: UUID, name: str) -> Path:
        return self.telemetry.path(task_id, name)

    def _load(self, task_id: UUID, name: str, *, optional: bool = False) -> dict[str, Any] | None:

        from ..storage.contracts import StorageBudgetResolution  # lazy: not at start

        path = self._path(task_id, name)
        if not path.exists() and optional:
            return None
        data: dict[str, Any] = json.loads(read_replaced(path))
        if not isinstance(data, dict):
            raise ValueError("workspace_preparation.stage_tampered")
        content_hash = data["content_hash"]
        content = {key: value for key, value in data.items() if key != "content_hash"}
        if content_hash != scoped_payload_digest(
            content, "content_hash", content_hash, digest=canonical_hash
        ):
            raise ValueError("workspace_preparation.stage_tampered")
        if data["task_id"] != str(task_id) or data["stage"] != name:
            raise ValueError("workspace_preparation.stage_misfiled")
        task = self.session.task_control_registry.task(task_id)
        if data["input_hash"] != task.input.input_hash:
            raise ValueError("workspace_preparation.stage_input_mismatch")
        item = next(
            (
                v
                for v in self.session.task_control_registry.work_items(task_id)
                if v.stage_id == name
            ),
            None,
        )
        if (
            item is not None
            and item.evidence
            and item.evidence[0].content_hash != data["content_hash"]
        ):
            raise ValueError("workspace_preparation.stage_evidence_changed")
        if "budget_upper_bound" in data:
            try:
                StorageBudgetResolution.model_validate(data["budget_upper_bound"])
            except ValueError as error:
                raise ValueError("workspace_preparation.stage_tampered") from error
        return data

    def _save(
        self, task: TaskRecord, name: str, values: dict[str, Any], *, progress: bool = False
    ) -> dict[str, Any]:

        data = {
            "task_id": str(task.task_id),
            "input_hash": task.input.input_hash,
            "stage": name,
            **values,
        }
        data["content_hash"] = seal_payload_digest("content_hash", data, digest=canonical_hash)
        existing = self._load(task.task_id, name, optional=True)
        if existing is not None and not progress:
            if existing != data:
                raise ValueError("workspace_preparation.stage_identity_conflict")
            return existing
        self.telemetry.replace_json(self._path(task.task_id, name), data)
        return data

    def _listings_progress(self, task: TaskRecord, values: dict[str, Any]) -> None:
        """Keep the data stage's listing counts, the "0 of N" and then each chunk's, and tell a
        STATUS follow on this Task, which reads them back (`listings_loaded`)."""
        self._save(task, "progress", values, progress=True)
        EVENTS.publish(("task", str(task.task_id)))

    def listings_loaded(self, task_id: UUID) -> int | None:
        """The listings this preparation's data stage has loaded so far, from its progress
        record; None outside that stage's counts. A STATUS follow wakes on its change."""
        loaded = (self._load(task_id, "progress", optional=True) or {}).get("raw_ready")
        return None if loaded is None else int(loaded)

    def _bound_progress_sink(
        self,
        task: TaskRecord,
        execution: TaskExecution,
        stage: str,
        publisher: WorkspaceProgressPublisher,
    ) -> Callable[[WorkProgressUpdate], object]:
        """The Feature owners' work progress kept beside this Task's stage records, bound to
        the Task, its execution and this stage (the shared Task telemetry)."""

        return self.telemetry.bound_progress_sink(task, execution, stage, publisher)

    def _bound_listing_observer(
        self,
        task: TaskRecord,
        execution: TaskExecution,
        stage: str,
        seed: CurrentUniverseOnboardingOutcome,
    ) -> _ListingActivityDelivery:
        """The onboarding runner's listing-unit transitions and running counts, kept beside
        this Task's stage records bound to the Task, its execution and this stage
        (`listing-activity.json`), seeded from the runner's retained progress. Telemetry,
        never authority: a lost write is a staler snapshot; the durable chunk record stays
        the record of the counts at each chunk boundary."""

        return _ListingActivityDelivery(
            self,
            task,
            {
                "task_id": str(task.task_id),
                "input_hash": task.input.input_hash,
                "execution_id": str(execution.execution_id),
                "stage": stage,
            },
            self._path(task.task_id, "listing-activity"),
            seed,
        )

    def _listing_activity(self, task: TaskRecord) -> dict[str, Any] | None:
        """The kept listing activity of one Task: BOUND while the snapshot names the Task's
        current execution and stage and the Task is executing, otherwise NOT_CURRENT (an
        earlier execution's or stage's rows, retained as history). Read, parsed and
        validated as the typed snapshot or said to be UNREADABLE with its cause beside
        the last valid snapshot this process wrote or read; another Task's is UNBOUND;
        nothing is promoted. `age_seconds` is the snapshot's age at the product clock."""

        task_key = str(task.task_id)
        key = (task_key, "listing-activity")
        delivery = self.telemetry.deliveries.get(key)
        report: dict[str, Any] = {} if delivery is None else {"delivery": dict(delivery)}

        def unreadable(cause: str) -> dict[str, Any]:
            retained = self.telemetry.last_valid.get(key)
            values = {"availability": "UNREADABLE", "cause": cause, **report}
            if retained is not None:
                values["last_valid"] = {
                    **{k: v for k, v in retained.items() if k != "content_hash"},
                    "age_seconds": self.telemetry.age(retained["written_at"]),
                }
            return values

        path = self._path(task.task_id, "listing-activity")
        try:
            data = self.telemetry.read_json(path, task.task_id)
        except (OSError, ValueError) as error:
            return unreadable(type(error).__name__)
        if data is None:
            return {"availability": "NONE", **report} if report else None
        if not isinstance(data, dict) or data.get("content_hash") != canonical_hash(
            {k: v for k, v in data.items() if k != "content_hash"}
        ):
            return unreadable("content_hash")
        try:
            snapshot = ListingActivitySnapshot.model_validate(data)
        except ValueError:
            return unreadable("snapshot_invalid")
        if snapshot.task_id != task_key or snapshot.input_hash != task.input.input_hash:
            return {"availability": "UNBOUND", **report}
        age = self.telemetry.age(snapshot.written_at)
        valid = snapshot.model_dump(mode="json")
        self.telemetry.last_valid[key] = valid
        current = (
            snapshot.execution_id == str(task.latest_execution_id)
            and snapshot.stage == task.active_work_item_id
            and task.lifecycle in {TaskLifecycle.RUNNING, TaskLifecycle.CANCEL_REQUESTED}
        )
        return {
            "availability": "BOUND" if current else "NOT_CURRENT",
            **{k: v for k, v in valid.items() if k not in _LISTING_BINDING_KEYS},
            "age_seconds": age,
            **report,
        }

    @staticmethod
    def _progress_values(stage: str, outcome: CurrentUniverseOnboardingOutcome) -> dict[str, Any]:
        return {
            "phase": stage,
            "candidates": outcome.candidates,
            "raw_ready": outcome.raw_ready,
            "quality_eligible": outcome.quality_eligible,
            "failed": outcome.failed,
            "exclusion_counts": dict(outcome.exclusion_counts) or None,
            "retry_after_at": (
                outcome.retry_after_at.isoformat() if outcome.retry_after_at else None
            ),
        }

    def compatibility(self, task: TaskRecord) -> TaskExecutionCompatibility:
        """Bind preparation schema, workflow, data policy and exact installed execution identity.

        Args:
            task: Exact admitted preparation task.

        Returns:
            Deterministic execution compatibility declaration.
        """
        plan = self._of(task)
        return TaskExecutionCompatibility.create(
            task_contract_hash=canonical_hash(schema_structure(WorkspacePreparationPlan)),
            workflow_definition_hash=task.plan.workflow_definition_hash,
            input_schema_id=task.input.input_schema_id,
            domain_policy_hash=plan.binding.content_hash,
            framework_identity_hash=self.session.execution_identity(plan.implementation_hash),
        )

    def execute(self, task_id: UUID, *, expected_task_hash: str | None = None) -> None:
        """Execute the exact retained preparation task through its writer session.

        Args:
            task_id: Exact admitted task.
            expected_task_hash: Optional optimistic task identity.
        """
        task = self.session.task_control_registry.task(task_id)
        self.session.execute_admitted(
            task, self, self.clock, expected_task_hash, warm_workers=self._warm_feature_workers
        )

    def _warm_feature_workers(self, task: TaskRecord) -> bool | None:
        """Start the larger preparation's workers once its source size is known."""
        frozen = self._load(task.task_id, STAGES[0], optional=True)
        if frozen is None:
            return None
        listings = frozen.get("input_estimate", {}).get("active_listing_count")
        return not (type(listings) is int and 0 < listings <= PREPARATION_HOST_LISTINGS)

    def owns_published_manifest(self, manifest_hash: str) -> bool:
        """Check retained preparation publication records for one exact manifest identity.

        Args:
            manifest_hash: Exact manifest identity.

        Returns:
            Whether a retained preparation stage published, or is publishing, this manifest.
        """
        return any(
            manifest_hash in (claimed or {}).get("manifest_hashes", ())
            or (record is not None and record["manifest_hash"] == manifest_hash)
            for task in self.tasks()
            for claimed, record in (
                (
                    self._load(task.task_id, PUBLISHING, optional=True),
                    self._load(task.task_id, STAGES[3], optional=True),
                ),
            )
        )

    def _publish(self, task: TaskRecord, **bindings: Any) -> ResearchWorkspaceManifest:
        """Bind `bindings` onto the manifest as it stands under the gate (an installation since
        stays), claiming the result as this preparation's before it is written."""

        def bind(current: ResearchWorkspaceManifest) -> ResearchWorkspaceManifest:
            updated = current.with_bindings(**bindings)
            self._claim(task, updated)
            return updated

        gate = self.session.mutation_gate
        return update_research_workspace_manifest(self.session.workspace, bind, gate=gate)[1]

    def _claim(self, task: TaskRecord, manifest: ResearchWorkspaceManifest) -> None:
        """Record that this preparation publishes `manifest`, before the manifest is written."""
        claimed = self._load(task.task_id, PUBLISHING, optional=True)
        hashes = [] if claimed is None else claimed["manifest_hashes"]
        if manifest.manifest_hash not in hashes:
            hashes = [*hashes, manifest.manifest_hash]
            self._save(task, PUBLISHING, {"manifest_hashes": hashes}, progress=True)

    def execute_stage(
        self, *, task: TaskRecord, execution: TaskExecution, work_item: WorkItemDefinition
    ) -> StageExecutionResult:
        """Reuse or perform and retain one exact preparation checkpoint.

        Args:
            task: Exact admitted preparation task.
            execution: Current execution declaration.
            work_item: Exact workflow stage.

        Returns:
            Ready checkpoint evidence or a bounded named storage/runtime/validation refusal.
        """

        try:
            plan = self._of(task)
            stage = work_item.stage_id
            existing = self._load(task.task_id, stage, optional=True)
            if existing is None:
                # A stage that writes market data is one market data update: its reads take the
                # workspace's own tables, its buffer, and the Host publishes what it wrote once,
                # at the stage's end, not after each listing's writes
                market = MarketDataRepository(self.session.workspace)
                update = market.writing() if stage in STAGES[1:3] else nullcontext()
                # The stage opens the market database call by call: one instance serves them, and
                # its publish too, which ends inside the hold.
                with WorkspaceDatabase(self.session.workspace).hold(), update:
                    result = self._perform(task, plan, stage, execution)
                if isinstance(result, StageExecutionResult):
                    return result
                existing = self._save(task, stage, result)
            return StageExecutionResult(
                StageDisposition.READY,
                evidence=(
                    TaskEvidence(
                        evidence_kind="workspace_preparation.stage",
                        reference=f"playpen://workspace-preparation/{task.task_id}/{stage}",
                        content_hash=existing["content_hash"],
                    ),
                ),
            )
        except (ChildStartFailed, ExecutionStopped):
            raise
        except (ValueError, OSError, RuntimeError) as error:
            return self._blocked_preparation(error)

    @staticmethod
    def _blocked_preparation(error: ValueError | OSError | RuntimeError) -> StageExecutionResult:
        """A stage's refusal by its code; a file another program held past the shared retry
        also keeps that file's whole path, its message as written, as the cause."""
        held = isinstance(error, WorkspaceConflictError) and (
            error.failure.code == "catalog.replace_blocked"
        )
        return StageExecutionResult(
            StageDisposition.BLOCKED,
            failure_code=(
                error.failure.code
                if isinstance(error, WorkspaceConflictError)
                else str(getattr(error, "failure_code", str(error)))[:120]
            ),
            failure_cause=StageFailureCause(
                exception_type=type(error.__cause__ or error).__name__[:120],
                detail=str(error)[:400],
            )
            if held
            else None,
        )

    def _perform(
        self,
        task: TaskRecord,
        plan: WorkspacePreparationPlan,
        stage: str,
        execution: TaskExecution,
    ) -> dict[str, Any] | StageExecutionResult:

        from ..storage.contracts import storage_input_estimate  # lazy: not at start

        root = self.session.workspace

        def cancelled() -> bool:
            return (
                self.session.task_control_registry.task(task.task_id).lifecycle
                is TaskLifecycle.CANCEL_REQUESTED
            )

        if plan.existing_inputs is not None and stage in STAGES[:3]:
            resolver = ArtifactResolver(root / "artifacts")
            panel_hash = plan.existing_inputs.panel_hash
            ref = resolver.feature_panel_manifest_uri(panel_hash)
            panel = resolver.load_feature_panel_manifest(ref)
            found = resolver.find_feature_panel_semantic_index(panel_snapshot_hash=panel_hash)
            if found is None:
                raise ValueError("workspace_preparation.local_panel_index_absent")
            estimate = storage_input_estimate(
                active_listing_count=int(panel["active_listing_count"]),
                research_session_count=len(found[0]["sessions"]),
            )
            require_storage_capacity(
                root,
                additional_bytes=estimate["estimated_core_bytes"],
            )
            return {
                "source_mode": "REUSED_QUALIFIED_LOCAL_DATA",
                "network_calls": 0,
                "snapshot_hash": panel_hash,
                "manifest_ref": ref,
                "input_estimate": estimate,
            }
        venue = plan.venue
        gate = self._gate() if venue is None else self._market_gate(venue)
        if stage == STAGES[0]:
            source_task_id = task.input.payload.get("source_task_id")
            if source_task_id is not None:
                previous_id = UUID(source_task_id)
                previous, frozen = self._predecessor(plan)
                if previous.task_id != previous_id:
                    raise ValueError("workspace_preparation.resume_scope_changed")
                return {
                    "captured_at": frozen["captured_at"],
                    "candidate": frozen["candidate"],
                    "input_estimate": {
                        key: value
                        for key, value in frozen.get(
                            "input_estimate", frozen.get("budget_upper_bound", {})
                        ).items()
                        if key
                        in {
                            "active_listing_count",
                            "research_session_count",
                            "listing_session_pairs",
                            "estimated_core_bytes",
                        }
                    },
                }
            self._sources_allowed()
            captured = self.clock()
            try:
                bootstrap = (
                    gate.source_loader(observed_at=captured, **list_named(plan.standard))
                    if plan.named is None
                    else named_market_candidates(plan.named.names, observed_at=captured)
                )
            except DataProviderError as error:
                if not error.failure.retryable or error.failure.code not in DEFERRED_PROVIDER_CODES:
                    raise
                progress = self._load(task.task_id, "progress", optional=True) or {}
                count = int(progress.get("source_deferrals", 0))
                backoff = provider_retry_at(self.clock(), str(task.task_id), count)
                retry_at = max(backoff, error.retry_after_at or backoff)
                self._listings_progress(
                    task,
                    {
                        "phase": stage,
                        "retry_after_at": retry_at.isoformat(),
                        "source_deferrals": count + 1,
                    },
                )
                return StageExecutionResult(
                    StageDisposition.DEFERRED, failure_code=error.failure.code
                )
            if bootstrap.standard.construction_rule != plan.standard.construction_rule:
                raise ValueError(
                    "candidate manifest does not match the workspace preparation scope"
                )
            estimate = storage_input_estimate(
                active_listing_count=len(bootstrap.candidate_symbols),
                research_session_count=plan.standard.minimum_history_calendar_years * 366,
            )
            require_storage_capacity(
                root,
                additional_bytes=estimate["estimated_core_bytes"],
            )
            return {
                "captured_at": captured.isoformat(),
                "candidate": candidate_manifest_document(bootstrap.source_manifest),
                "input_estimate": estimate,
            }
        if stage == STAGES[1]:
            self._sources_allowed()
            sources = self._load(task.task_id, STAGES[0])
            assert sources is not None
            state = gate.market_data.readiness.load(plan.binding.market_profile_id)
            status = None if state is None else state.status
            if state is None or (plan.venue is not None and status == "RESEARCH_READY"):
                approved = datetime.fromisoformat(task.input.payload["approved_at"])
                onboarding = gate.start_approved_onboarding(
                    WorkspaceReadinessConsent(
                        consent_id=uuid5(NAMESPACE_URL, plan.plan_hash),
                        market_profile_id=plan.binding.market_profile_id,
                        action=WorkspaceConsentAction.INITIALIZE
                        if state is None
                        else WorkspaceConsentAction.REFRESH_MANIFEST,
                        approved_at=approved,
                    ),
                    source_loader=lambda **_: bootstrap_from_candidate_manifest_document(
                        sources["candidate"]
                    ),
                    target_session=plan.target_session,
                )
            elif state.status == "ONBOARDING_IN_PROGRESS":
                onboarding = gate.resume_onboarding()
            else:
                manifest = gate.market_data.current_quality_filtered_research_manifest(
                    market_profile_id=plan.binding.market_profile_id
                )
                if manifest is None:
                    raise ValueError("workspace_preparation.data_not_ready")
                return {"manifest_revision": manifest.revision_sha256}
            # The runner announces each listing unit it records; kept beside this
            # Task bound to this execution and stage, bounded and coalesced, with the
            # counts seeded from the units the store already holds.
            # The onboarding this preparation runs, which its preview reads, never a later one
            # sharing its candidate manifest (a maintenance retry of its failed candidates).
            self._save(task, ONBOARDING, {"onboarding_id": onboarding.runner.onboarding_id})
            retained = onboarding.runner.retained_progress()
            activity = self._bound_listing_observer(task, execution, stage, retained)
            onboarding.runner.listing_observer = activity.observe
            progress = self._load(task.task_id, "progress", optional=True) or {}
            if progress.get("phase") != stage:
                # The denominator is known once the sources are captured and the
                # units admitted: say "0 of N" (or a continuation's retained counts)
                # before the first chunk returns, not after it.
                self._listings_progress(task, self._progress_values(stage, retained))
            minimum_target_listings = (
                FeatureInputPolicy().minimum_sector_size
                if plan.first_use_list is None
                else onboarding.bootstrap.standard.minimum_factor_listings
            )
            deferred: StageExecutionResult | None = None
            outcome = None
            began, loaded_before = time.monotonic(), retained.raw_ready

            def publish_progress(progress: CurrentUniverseOnboardingOutcome) -> None:
                activity.flush(progress)
                seconds = round(time.monotonic() - began, 3)
                loaded = progress.raw_ready - loaded_before
                rate = round(loaded / seconds, 3) if seconds > 0 else None
                hydration = {"seconds": seconds, "listings": loaded, "listings_per_second": rate}
                values = {**self._progress_values(stage, progress), "hydration": hydration}
                self._listings_progress(task, values)

            def checkpoint() -> bool:
                publish_progress(onboarding.runner.retained_progress())
                if cancelled():
                    return False
                self._capacity(task)
                return True

            while outcome is None or outcome.status is CurrentUniverseOnboardingStatus.RUNNING:
                # A Host's stop ends the stage here, after its applied downloads, for resumption.
                host_stop.checkpoint()
                if cancelled():
                    return StageExecutionResult(StageDisposition.CANCELLED)
                self._capacity(task)
                try:
                    outcome = onboarding.runner.run(
                        observed_at=self.clock(),
                        minimum_target_listings=minimum_target_listings,
                        checkpoint=checkpoint,
                    )
                except DataTargetSessionLag as error:
                    outcome = onboarding.runner.retained_progress()
                    deferred = StageExecutionResult(
                        StageDisposition.DEFERRED,
                        failure_code=error.failure_code,
                        failure_cause=StageFailureCause.from_facts(error.cause),
                    )
                publish_progress(outcome)
                if deferred is not None:
                    return deferred
            if outcome.status is not CurrentUniverseOnboardingStatus.COMPLETED:
                return StageExecutionResult(
                    StageDisposition.DEFERRED
                    if outcome.status is CurrentUniverseOnboardingStatus.DEFERRED
                    else StageDisposition.BLOCKED,
                    failure_code=outcome.failure_code or "workspace_preparation.data_incomplete",
                )
            ready = gate.complete_onboarding(onboarding, outcome, observed_at=self.clock())
            assert ready.manifest is not None
            return {
                "manifest_revision": ready.manifest.revision_sha256,
                **(
                    {"listing_workbook_reused_on": outcome.listing_workbook_reused_on.isoformat()}
                    if outcome.listing_workbook_reused_on is not None
                    else {}
                ),
            }
        if stage == STAGES[2]:
            return self._qualify_features(task, plan, execution, gate, cancelled)
        if stage == STAGES[3]:
            self._capacity(task)
            feature = self._load(task.task_id, STAGES[2])
            assert feature is not None
            if plan.venue is not None:
                return {
                    "binding_hash": None,
                    "manifest_hash": plan.workspace_manifest.manifest_hash,
                    "source_state_hash": feature["source_state_hash"],
                }
            # Feature assembly has finished. The Host publishes its prepared facts
            # without keeping the listing workers' inputs resident.
            stop_task_workers()
            binding = publish_prepared_factor_inputs(
                self.session,
                task.task_id,
                input_id="factor-development",
                panel_snapshot_hash=feature["snapshot_hash"],
                completed_at=self.clock(),
                bind_configuration=True,
                claim=lambda manifest: self._claim(task, manifest),
            )
            updated = self._publish(task, data_update=plan.binding)
            return {"binding_hash": binding.binding_hash, "manifest_hash": updated.manifest_hash}
        if stage == STAGES[4]:
            inputs = self._load(task.task_id, STAGES[3])
            assert inputs is not None
            if plan.venue is not None:
                return {
                    "binding_hash": None,
                    "source_state_hash": inputs["source_state_hash"],
                    "status": "STRATEGY_INPUTS_READY",
                }
            return {"binding_hash": inputs["binding_hash"], "status": "RESEARCH_INPUTS_READY"}
        raise ValueError("workspace_preparation.stage_unknown")

    def _feature_runtime(
        self,
        task: TaskRecord,
        plan: WorkspacePreparationPlan,
        execution: TaskExecution,
        gate: WorkspaceReadinessGate,
    ) -> tuple[WorkspaceRuntime, UniverseManifest]:
        """Bind Feature work to its active membership, catalog and retained progress sink."""
        from ..research_authoring.feature_activations import (  # lazy: not at start
            keep_feature_catalog,
            workspace_feature_catalog,
        )

        root, stage = self.session.workspace, STAGES[2]
        data = self._load(task.task_id, STAGES[1])
        assert data is not None
        # A retry after the recoverable sector exclusion below must compose
        # the runtime over the membership the readiness owner has already
        # activated (the derived child), not the admission ancestor the
        # data stage recorded; on a first pass both name the same revision.
        readiness_record = gate.market_data.readiness.load(plan.binding.market_profile_id)
        active_revision = (
            readiness_record.active_manifest_revision
            if readiness_record is not None
            and readiness_record.active_manifest_revision is not None
            and readiness_record.status == "FEATURE_BUILDING"
            else data["manifest_revision"]
        )
        manifest = gate.market_data.load_universe_manifest_revision(active_revision)
        catalog = workspace_feature_catalog(root, of=plan.venue)
        if plan.venue is not None:
            keep_feature_catalog(root, catalog)
        runtime = WorkspaceRuntime.create(
            workspace=root,
            manifest=manifest,
            provider=gate.provider,
            artifact_root=root / "artifacts",
            max_live_symbols=1000,
            feature_catalog=catalog,
            application_controls=self.session,
        )
        # The Feature owners report their finer work (listings materialized,
        # panel years computed) through the runtime's progress sink; bound
        # here to this Task, execution and stage so the page can show it for
        # the selected Task.
        runtime.feature_foundation.prepare_in_host = not self._warm_feature_workers(task)
        runtime.feature_foundation.progress_sink = self._bound_progress_sink(
            task, execution, stage, runtime.progress_publisher
        )
        return runtime, manifest

    def _qualify_features(
        self,
        task: TaskRecord,
        plan: WorkspacePreparationPlan,
        execution: TaskExecution,
        gate: WorkspaceReadinessGate,
        cancelled: Callable[[], bool],
    ) -> dict[str, Any] | StageExecutionResult:
        """Qualify the bound Feature closure, then admit only its rechecked data truth."""
        from .host import PreFactorWorkspaceHost, ProductWorkspacePaths  # lazy: not at start

        root, stage = self.session.workspace, STAGES[2]
        self._sources_allowed()
        runtime, manifest = self._feature_runtime(task, plan, execution, gate)
        try:
            self._capacity(task)
            self._save(
                task,
                "progress",
                {"phase": stage, "status": "PREPARING_FEATURE_CLOSURE"},
                progress=True,
            )
            coordinator = runtime.maintenance_coordinator(
                readiness_gate=gate,
                clock=self.clock,
                recorded_data_confirmation=self.recorded_data_confirmation,
                diagnose=self.data_rule(task.task_id),
            )
            request = WorkspaceMaintenanceRequest.create(
                market_profile_id=plan.binding.market_profile_id,
                target_market_session=plan.target_session,
                knowledge_cutoff_at=None,
                requested_at=plan.planned_at,
                trigger=MaintenanceTrigger.ONBOARDING,
                membership_revision=manifest.revision_sha256,
                data_policy_hash=workspace_maintenance_data_policy_hash(),
                feature_policy_hash=canonical_hash(
                    {
                        "catalog": runtime.feature_foundation.catalog.binding.catalog_hash,
                        "invalidation": "domain-topology",
                        "snapshot": "annual-content-addressed-zstd",
                    }
                ),
            )
            outcome = None
            while outcome is None or outcome.status is MaintenanceStatus.RUNNING:
                if cancelled():
                    return StageExecutionResult(StageDisposition.CANCELLED)
                self._capacity(task)
                # The coordinator may derive and activate a reduced child
                # membership during first-use governance (a qualified listing
                # whose provider reports no current sector is quarantined,
                # not invented). It answers RUNNING and continues only for a
                # request bound to that exact active membership, so rebind
                # before every call instead of re-presenting the admission
                # ancestor and blocking on membership_revision_mismatch.
                if coordinator.manifest.revision_sha256 != request.membership_revision:
                    request = WorkspaceMaintenanceRequest.create(
                        market_profile_id=request.market_profile_id,
                        target_market_session=request.target_market_session,
                        knowledge_cutoff_at=request.knowledge_cutoff_at,
                        requested_at=request.requested_at,
                        trigger=request.trigger,
                        membership_revision=coordinator.manifest.revision_sha256,
                        data_policy_hash=request.data_policy_hash,
                        feature_policy_hash=request.feature_policy_hash,
                    )
                outcome = coordinator.run(
                    request, observed_at=self.clock(), maintenance_work_budget=1
                )
                self._save(
                    task,
                    "progress",
                    {
                        "phase": stage,
                        "status": outcome.status.value,
                        # This call may have activated a child, even when it
                        # completes; report the result scope, not its request.
                        "membership_revision": coordinator.manifest.revision_sha256,
                        "retry_after_at": outcome.retry_after_at.isoformat()
                        if outcome.retry_after_at
                        else None,
                    },
                    progress=True,
                )
            if outcome.status not in {MaintenanceStatus.COMPLETED, MaintenanceStatus.NOOP}:
                return StageExecutionResult(
                    StageDisposition.DEFERRED
                    if outcome.status is MaintenanceStatus.DEFERRED
                    else StageDisposition.BLOCKED,
                    failure_code=outcome.failure_code or "workspace_preparation.feature_incomplete",
                    failure_cause=StageFailureCause.from_facts(outcome.failure_cause),
                )
            if plan.venue is not None:
                return self._named_feature_state(plan, coordinator.manifest, runtime.feature_state)
            snapshot = runtime.panel_state.feature_panel_snapshot_for_active(
                plan.binding.market_profile_id
            )
            if snapshot is None:
                raise ValueError("workspace_preparation.panel_absent")
        finally:
            runtime.close()
        check = PreFactorWorkspaceHost(
            ProductWorkspacePaths.at(root), PROFILE
        )._run_data_truth_preflight(
            market_profile_id=plan.binding.market_profile_id,
            as_of_session=plan.target_session,
            now=self.clock(),
        )
        if check is not None and check.blocks_research_ready:
            raise ValueError(check.blocking_failure_code)
        return {
            "snapshot_hash": str(snapshot["snapshot_hash"]),
            "manifest_ref": str(snapshot["manifest_uri"]),
        }

    @staticmethod
    def _named_feature_state(
        plan: WorkspacePreparationPlan, manifest: UniverseManifest, feature: FeatureStateRepository
    ) -> dict[str, str]:
        return {
            "source_state_hash": feature.panel_source_state_hash(
                listing_ids=tuple(item.listing_id for item in manifest.listings),
                catalog_hash=plan.binding.feature_catalog_hash,
                as_of_session=plan.target_session,
                allow_missing_market_observations=True,
            )
        }

    def _capacity(self, task: TaskRecord) -> None:

        require_no_pending_cleanup(self.session.workspace)
        frozen = self._load(task.task_id, STAGES[0])
        assert frozen is not None
        require_storage_capacity(
            self.session.workspace,
            additional_bytes=0,
        )

    def verify_stage(
        self,
        *,
        task: TaskRecord,
        execution: TaskExecution,
        work_item: WorkItemDefinition,
        evidence: tuple[TaskEvidence, ...],
    ) -> tuple[TaskEvidence, ...] | StageExecutionResult:
        """Require task-bound checkpoint evidence and verify the final Factor workflow.

        Args:
            task: Exact retained preparation task.
            execution: Current execution declaration.
            work_item: Exact workflow stage.
            evidence: Declared single-content stage evidence.

        Returns:
            Unchanged verified evidence, or the domain block if Factor inputs cannot run.

        Raises:
            ValueError: Retained checkpoint input/content differs from the task or evidence.
        """

        plan = self._of(task)
        record = self._load(task.task_id, work_item.stage_id)
        if (
            record is None
            or record["input_hash"] != task.input.input_hash
            or len(evidence) != 1
            or evidence[0].content_hash != record["content_hash"]
        ):
            raise ValueError("workspace_preparation.evidence_mismatch")
        if work_item.stage_id == STAGES[-1] and plan.venue is not None:
            from ..research_authoring.feature_activations import (  # lazy: not at start
                workspace_feature_catalog,
            )

            database = WorkspaceDatabase(self.session.workspace)
            with database.hold():
                store = MarketDataRepository(database)
                manifest = store.current_quality_filtered_research_manifest(
                    market_profile_id=plan.binding.market_profile_id
                )
                if (
                    manifest is None
                    or self._named_feature_state(
                        plan,
                        manifest,
                        FeatureStateRepository(
                            database,
                            market_data=store,
                            installed_catalog=workspace_feature_catalog(
                                self.session.workspace, of=plan.venue
                            ),
                        ),
                    )["source_state_hash"]
                    != record["source_state_hash"]
                ):
                    raise ValueError("workspace_preparation.evidence_mismatch")
        elif work_item.stage_id == STAGES[-1] and record["binding_hash"] is not None:
            root = self.session.workspace
            try:
                with WorkspaceDatabase(root).hold():
                    bundle = read_factor_bundle(root, record["binding_hash"])
                    binding = next(
                        v
                        for v in read_research_workspace_manifest(root).experiment_inputs or ()
                        if v.binding_hash == bundle.binding_hash
                    )
                    factor_workflow(
                        workspace=root,
                        binding_hash=bundle.binding_hash,
                        document=normalize_factor_document(
                            factor_template(bundle), binding, bundle
                        ),
                        bundle=bundle,
                    )
            except ChildStartFailed:
                raise
            except (ValueError, OSError, RuntimeError) as error:
                return self._blocked_preparation(error)
        return evidence


@dataclass
class WorkspacePreparationCommand:
    """Dispatch one explicit preparation confirmation through its deterministic owner."""

    application: WorkspacePreparationApplication
    plan_hash: str | None = None
    caller: str = "HUMAN"
    grant_hash: str | None = None
    command_kind: str = TASK_KIND

    def admit(self) -> CommandAdmission:
        """Require the exact preparation confirmation before task admission.

        Returns:
            Deterministic task admission.

        Raises:
            ValueError: Required plan_hash is absent or its declared admission checks refuse.
        """
        if self.plan_hash is None:
            raise ValueError("workspace_preparation.plan_required")
        return self.application.confirm(
            self.plan_hash, caller=self.caller, grant_hash=self.grant_hash
        )

    def execute(self, task_id: UUID, *, expected_task_hash: str | None = None) -> None:
        """Execute one exact task admitted for this preparation confirmation.

        Args:
            task_id: Exact retained task.
            expected_task_hash: Optional optimistic task identity.
        """
        self.application.execute(task_id, expected_task_hash=expected_task_hash)
