"""Conditional-decision QA composition of the existing advancement Task.

The common-watermark contract remains distinct: a decision can be ready while
its future outcome is absent. This composition calls the same standalone domain
steps, never admits child Tasks, and keeps timestamped intermediate results in
the existing advancement store until the Portfolio branch is ready to expose.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import suppress
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, date, datetime
from itertools import chain, dropwhile
from pathlib import Path
from sys import getsizeof
from typing import TYPE_CHECKING, Any, Literal, NamedTuple, Protocol, Self, cast
from uuid import UUID

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from alphalattice.capabilities.data.calendar import calendar_read_scope
from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.identity import canonical_hash, schema_structure
from alphalattice.capabilities.domain_contracts.identity_successors import is_current
from alphalattice.capabilities.domain_contracts.project_layout import (
    resolve_playpen_root,
    runtime_json,
)
from alphalattice.capabilities.domain_contracts.sealing import (
    scoped_model_digest,
    seal_model_from_dump,
)
from alphalattice.capabilities.domain_contracts.source_identity import (
    source_role_acquisition,
    source_rule_closure_hash,
)
from alphalattice.capabilities.domain_contracts.spans import span
from alphalattice.capabilities.portfolio_inputs.tradability.surface import (
    decision_eligible_at_close,
)
from alphalattice.control.data_platform.maintenance.contracts import (
    WorkingManifestBind,
    WorkspaceDataUpdatePlan,
    WorkspaceDataUpdateReceipt,
)
from alphalattice.control.data_platform.readiness import latest_settled_session
from alphalattice.control.product_host.composition.portfolio_application import (
    PLAN_FIELDS as PORTFOLIO_PLAN_FIELDS,
)
from alphalattice.control.product_host.composition.portfolio_updates import (
    PLAN_FIELDS as DECISION_PLAN_FIELDS,
)
from alphalattice.control.product_host.composition.portfolio_updates import (
    PortfolioUpdateApplication,
    PortfolioUpdatePlan,
    provisional_session,
    record_forward_days,
)
from alphalattice.control.product_host.composition.portfolio_updates import (
    _implementation_hash as decision_identity,
)
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceScoreInput,
    manifest_fields_hash,
)
from alphalattice.control.product_host.composition.strategy_calibration import (
    PLAN_FIELDS as CALIBRATION_PLAN_FIELDS,
)
from alphalattice.control.product_host.composition.strategy_calibration import (
    STAGES as CALIBRATION_STAGES,
)
from alphalattice.control.product_host.composition.strategy_calibration import (
    CalibrationPlan,
)
from alphalattice.control.product_host.composition.strategy_calibration import (
    _implementation_hash as calibration_identity,
)
from alphalattice.control.product_host.composition.strategy_score_inputs import (
    PreparedWorkspaceComponentInputs,
    StepBackings,
    workspace_input_status,
    workspace_score_source_identity,
)
from alphalattice.control.product_host.composition.strategy_scoring import (
    PLAN_FIELDS as SCORE_PLAN_FIELDS,
)
from alphalattice.control.product_host.composition.strategy_scoring import (
    STAGES as SCORE_STAGES,
)
from alphalattice.control.product_host.composition.strategy_scoring import (
    StrategyScorePlan,
)
from alphalattice.control.product_host.composition.strategy_scoring import (
    _implementation_hash as scoring_identity,
)
from alphalattice.control.product_host.composition.task_kinds import (
    DECISION_ADVANCEMENT_SCHEMA,
    does_its_work,
)
from alphalattice.control.product_host.composition.task_recovery import (
    GOES_ON,
    continued_by,
    stands_aside,
    task_facts,
    updates_since,
)
from alphalattice.control.product_host.limits.owner_limits import Bound, bound_now, day_rules
from alphalattice.control.product_host.maintenance.data_update import (
    _STAGES as DATA_STAGES,
)
from alphalattice.control.product_host.maintenance.data_update import (
    PLAN_FIELDS as DATA_PLAN_FIELDS,
)
from alphalattice.control.product_host.maintenance.data_update import (
    InputStatus,
    WorkspaceDataUpdateApplication,
    owner_answer,
    read_workspace_inputs,
    score_source_identity,
)
from alphalattice.control.product_host.storage.inventory import require_storage_capacity
from alphalattice.control.task_control.carried import carried_by
from alphalattice.control.task_control.contracts import (
    START_REFUSALS,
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
    TaskStartRefused,
    WorkItemDefinition,
    WorkItemLifecycle,
    failure_code_from,
)
from alphalattice.control.task_control.registry import (
    TaskTransitionRejected,
    TaskVersionStale,
)
from alphalattice.control.task_control.runner import (
    StageDisposition,
    StageExecutionResult,
)
from alphalattice.control.workspace_runtime.content_store import (
    CommittedIndex,
    CommittedKind,
    verified_array_read_scope,
    verified_model_read_scope,
    verified_request_value,
)
from alphalattice.foundation.causal_outcomes.execution.contracts import LocalQAMarketSnapshot
from alphalattice.foundation.causal_outcomes.execution.readers import (
    PreparedLocalQASnapshotRows,
    local_qa_prefix,
    planned_local_qa_schedule,
    read_local_qa_market_snapshot,
)
from alphalattice.foundation.data_layer.history_alpha_scores import ScoreStagePublication
from alphalattice.foundation.data_layer.history_runtime import opened_log
from alphalattice.foundation.data_layer.owner_limits import OwnerLimits
from alphalattice.foundation.feature_engine.storage.repositories import read_sector_exclusions
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.interface.local_application.cli_contract import worded
from alphalattice.interface.local_application.dispatcher import CommandAdmission
from alphalattice.interface.local_application.questions import network_question
from alphalattice.investment.alpha_research.publication.contracts import (
    FrozenComponentScoreSnapshot,
    FrozenFeaturePreparation,
)
from alphalattice.investment.alpha_research.scores.model_renewal import (
    AdmittedRenewingInference,
    AlphaModelSetPublication,
    verified_lifecycle_admissions,
)
from alphalattice.investment.portfolio_strategy_lab.application.advancement_task import (
    ADVANCEMENT_TASK_KIND,
)
from alphalattice.investment.portfolio_strategy_lab.application.calibration import (
    BoolArray,
    PreparedPortfolioBookInput,
    PreparedPortfolioComponentInput,
    compile_ew_component_input,
    load_observations,
    select_calibration_scores,
)
from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
    DayInput,
    ForwardBookProvider,
    LineAtClose,
    PortfolioDecisionCheckpoint,
    PortfolioUpdatePublication,
    RunningBook,
    advance_decision_state,
    first_undecided,
    line_at_close,
    planned_claim,
    portfolio_update_positions,
)
from alphalattice.investment.portfolio_strategy_lab.application.file_book import old_answer
from alphalattice.investment.portfolio_strategy_lab.application.file_day import FileDayAnswer
from alphalattice.investment.portfolio_strategy_lab.application.strategy_package import (
    recipe_hashes_match,
)
from alphalattice.investment.portfolio_strategy_lab.publication.advancement_ledger import (
    AdvancementLedgerStore,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.static import render_decision_update
from alphalattice.markets import MARKETS, Market

from .portfolio_updates import running_venue

if TYPE_CHECKING:
    from .strategy_file_daily import StrategyFileDays

SCHEMA = DECISION_ADVANCEMENT_SCHEMA
STAGES = (
    "verify_request",
    "update_inputs",
    "seal_inputs",
    "prepare_scores",
    "prepare_calibration",
    "advance_book",
    "publish_readback",
)
FILE_STAGES = tuple(stage for stage in STAGES if not stage.startswith("prepare_"))
"""A strategy file's update: no model scores it, and its book is asked for day by day."""
PLAN_FIELDS = tuple(
    sorted(
        {
            *PORTFOLIO_PLAN_FIELDS,
            *DATA_PLAN_FIELDS,
            *SCORE_PLAN_FIELDS,
            *CALIBRATION_PLAN_FIELDS,
            *DECISION_PLAN_FIELDS,
            "experiment_inputs",
            "data_decision_rule",  # the scores' rebase agreement (strategy_score_inputs)
        }
    )
)
"""The manifest fields a research update reads: the strategy it serves, the data update it
runs, each stage owner's fields (scores, calibration, decision updates), the research inputs
and the data decision rule its scores rebase by. Its plan binds these, never the whole
manifest (OW10), so another owner's publication of fields it does not read (an Evidence
review binding, a model's training inputs) leaves a planned update startable."""


_IMPLEMENTATION_ROLE = "product_host.conditional_decision_advancement"
_FILE_IMPLEMENTATION_ROLE = "product_host.strategy_file_daily"
RESUMED_OWN_MOVE = "research_update.resumed_own_move"
_COMPLETED_OWN_MOVE = "completed_data_update"


class RecoveryStartHeld(ValueError):
    """A stopped update waits for another Task's running place."""

    def __init__(self, holder: UUID | None, stopped: TaskRecord) -> None:
        """Retain the running Task's ID and the stopped Task's exact record."""
        super().__init__("task_control.recovery_waits_for_the_running_task")
        self.holder = holder
        self.stopped = stopped


def start_refusal(task: TaskRecord, error: ValueError) -> ValueError:
    """The update's start check's refusal as its start meets it: a queued Task's refusal in
    START_REFUSALS ends it there (`TaskStartRefused`); any other, and one owed its recovery,
    stands as raised."""
    refused: ValueError = error
    if task.lifecycle is TaskLifecycle.QUEUED and str(error) in START_REFUSALS:
        refused = TaskStartRefused(str(error))
    return refused


def _formed_on(value: PortfolioUpdatePublication) -> date:
    """The session a publication's newest positions were decided on."""
    proposal = value.pending_proposal
    return (value.book if proposal is None else proposal).schedule.formation_session


def _of_day(
    history: tuple[PortfolioUpdatePublication, ...], day: date
) -> tuple[PortfolioUpdatePublication, ...]:
    """The publications of one exact day, the newest first: those whose positions were decided on
    it, or, for a day that only settled what an earlier one decided, its own."""
    newest = tuple(reversed(history))
    return tuple(v for v in newest if _formed_on(v) == day) or tuple(
        v for v in newest if v.observed_through == day
    )


def latest_per_recipe(
    completed: tuple[tuple[FrozenComponentScoreSnapshot, ...], ...],
) -> tuple[int, ...]:
    """The completed updates holding a recipe's latest score, by their position.

    A recipe is a package and a component recipe; its latest score has the latest formation
    session, and every update holding one is named, ties included.
    """
    latest: dict[tuple[str, str], date] = {}
    for scores in completed:
        for score in scores:
            key = (score.strategy_package_hash, score.component_recipe_hash)
            latest[key] = max(latest.get(key, score.formation_session), score.formation_session)
    return tuple(
        index
        for index, scores in enumerate(completed)
        if any(
            score.formation_session
            == latest[(score.strategy_package_hash, score.component_recipe_hash)]
            for score in scores
        )
    )


_REQUEST_SOURCE: ContextVar[list[InputStatus] | None] = ContextVar("request_source", default=None)
"""Within one plan request, the workspace's input status as its first read found it: the plan
compares its source with every prior plan it weighs, and reads the input status whole once."""


class _Sealed(BaseModel):  # type: ignore[misc]
    """A record sealed by the canonical hash of its JSON: hashed once in its stage, where it is
    made or read, and checked again in full when read anywhere else."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    content_hash: str

    @classmethod
    def create(cls, **values: object) -> Self:
        return seal_model_from_dump(cls, values, field="content_hash")

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def identity(self) -> Self:
        if self.content_hash != scoped_model_digest(self, "content_hash", digest=canonical_hash):
            raise ValueError("research_update.identity_invalid")
        return self


class DecisionAdvancementPlan(_Sealed):
    """Bind exact QA checkpoint, component score requests, data plan and numerical owners."""

    purpose: Literal["CONDITIONAL_DECISION_QA"] = "CONDITIONAL_DECISION_QA"
    workspace_manifest_hash: str
    catalog_hash: str
    package_id: str
    score_binding: ResearchWorkspaceScoreInput | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    score_bindings: tuple[ResearchWorkspaceScoreInput, ...] = Field(
        default=(), exclude_if=lambda v: not v
    )
    checkpoint_hash: str
    parent_hash: str | None
    target: date
    decision_sessions: tuple[date, ...]
    score_sessions: tuple[date, ...]
    score_requests: tuple[tuple[int, date], ...] = Field(default=(), exclude_if=lambda v: not v)
    history_score_hashes: tuple[str, ...]
    data_plan: WorkspaceDataUpdatePlan
    implementation_hash: str
    score_implementation_hash: str | None = Field(default=None, exclude_if=lambda v: v is None)
    calibration_implementation_hash: str | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    decision_implementation_hash: str
    file_hash: str | None = Field(default=None, exclude_if=lambda v: v is None)
    """The strategy file whose days this update asks, by its judged bytes; none for a model's."""
    limits: OwnerLimits | None = Field(default=None, exclude_if=lambda v: v is None)
    """What the owner of the money limited every strategy's book to; None with nothing set."""
    opened_again: date | None = Field(default=None, exclude_if=lambda v: v is None)
    """The settled day the person last let this book buy again from, where its fall is limited."""

    @property
    def stages(self) -> tuple[str, ...]:
        """The stages this plan runs, in order."""
        return STAGES if self.file_hash is None else FILE_STAGES

    @property
    def bindings(self) -> tuple[ResearchWorkspaceScoreInput, ...]:
        """Read explicit component bindings or the supported single-binding representation.

        Returns:
            Ordered component bindings, or the retained singleton.
        """
        return self.score_bindings or (() if self.score_binding is None else (self.score_binding,))

    @property
    def requests(self) -> tuple[tuple[int, date], ...]:
        """Read explicit component/session requests or project singleton score sessions.

        Returns:
            Ordered component-index/session pairs; single-binding compatibility uses index zero.
        """
        return (
            self.score_requests
            if self.score_bindings
            else tuple((0, day) for day in self.score_sessions)
        )

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def binding_axis(self) -> Self:
        """Require one coherent component binding representation and unique admitted requests.

        Returns:
            This contract after its declared consistency checks.

        Raises:
            ValueError: Single/multiple bindings are ambiguous, package/component axes differ or
                request indices/sessions are invalid.
        """
        models = (*self.bindings, *self.score_sessions, *self.requests, *self.history_score_hashes)
        rules = {self.score_implementation_hash, self.calibration_implementation_hash}
        if self.file_hash is not None:
            if models or rules != {None}:
                raise ValueError("research_update.component_binding_axis_invalid")
            return self
        if None in rules:
            raise ValueError("research_update.component_binding_axis_invalid")
        if (
            (self.score_binding is None) == (not self.score_bindings)
            or any(b.strategy_package_id != self.package_id for b in self.bindings)
            or len({b.component_id for b in self.bindings}) != len(self.bindings)
        ):
            raise ValueError("research_update.component_binding_axis_invalid")
        if len(set(self.requests)) != len(self.requests) or any(
            not 0 <= i < len(self.bindings) or d not in self.score_sessions
            for i, d in self.requests
        ):
            raise ValueError("research_update.score_request_axis_invalid")
        return self


class _ScoreWork(NamedTuple):
    """What a model's update scores: its components, each asked for some sessions, and the scores
    it holds already."""

    bindings: tuple[ResearchWorkspaceScoreInput, ...]
    requests: tuple[tuple[int, date], ...]
    historical: tuple[str, ...]


class DecisionAdvancementStep(_Sealed):
    """Retain exact advancement plan/stage products and source identity for durable readback."""

    plan_hash: str
    step: str
    products: tuple[str, ...]
    source_hash: str
    known_us: int | None = Field(default=None, exclude_if=lambda v: v is None)
    """The moment, in microseconds, a file's update sealed its inputs at: each of its days is read
    as the workspace knew it then."""


def _same_strategy(checkpoint: RunningBook, root: RunningBook, file_hash: str | None) -> bool:
    """Whether a line's later checkpoint still runs what its first one did: the package and its
    models, or the judged file the plan names."""
    if isinstance(checkpoint, PortfolioDecisionCheckpoint):
        return (
            isinstance(root, PortfolioDecisionCheckpoint)
            and file_hash is None
            and checkpoint.package == root.package
            and checkpoint.model_authority_hashes == root.model_authority_hashes
        )
    return checkpoint.kind == root.kind and checkpoint.runs_bytes == root.runs_bytes == file_hash


def task_contract(
    plan: DecisionAdvancementPlan,
) -> tuple[TaskInputEnvelope, ResearchGoal, ResearchPlan]:
    """Construct the exact task envelope, goal and ordered advancement workflow.

    Args:
        plan: Sealed admitted decision advancement plan.

    Returns:
        Task input, research goal and workflow bound to the declared stages/schema.
    """
    envelope = TaskInputEnvelope.create(
        task_kind=ADVANCEMENT_TASK_KIND,
        input_schema_id=SCHEMA,
        payload={"plan": plan.model_dump(mode="json")},
    )
    goal = ResearchGoal.create(
        goal_kind="ADVANCE_CONDITIONAL_DECISION_QA",
        input_hash=envelope.input_hash,
        deliverable_kind="PortfolioUpdatePublication",
        summary="Update captured inputs, catch up in order, publish one complete QA branch.",
    )
    workflow = ResearchPlan.create(
        goal_hash=goal.goal_hash,
        workflow_definition_hash=canonical_hash(plan.stages),
        verifier_catalog_hash=canonical_hash([SCHEMA, plan.stages]),
        work_items=tuple(
            WorkItemDefinition.create(
                stage_id=s, dependency_ids=plan.stages[:i], verifier_id=SCHEMA + "." + s
            )
            for i, s in enumerate(plan.stages)
        ),
    )
    return envelope, goal, workflow


class _Cancelled(Exception):
    pass


class _DataStopped(Exception):
    """The data stage waits for its provider or blocks: the update stops with its result, the
    stage's own retry time or the cause its owner saw beside its code."""

    def __init__(self, result: StageExecutionResult) -> None:
        super().__init__(result.failure_code)
        self.result = result


def _work_asked(asked: TaskInputEnvelope) -> dict[str, object]:
    """A dated update's sealed plan without the time of asking and the three hashes that hold it:
    the daily update and an agent planning one day a moment apart ask for the same work."""
    plan = cast("dict[str, Any]", asked.payload["plan"])
    data, request = plan["data_plan"], plan["data_plan"]["request"]
    asking = {"content_hash": None, "request_hash": None, "requested_at": None}
    return {**plan, "data_plan": {**data, "request": request | asking} | asking} | asking


def _does_the_day(under_way: TaskInputEnvelope, asked: TaskInputEnvelope) -> bool:
    """Whether an update does the day another asks for: it is the same work, or it decides that
    day on its way to a later one, and the two differ in their days alone."""
    first, other = _work_asked(under_way), _work_asked(asked)
    if first == other:
        return True
    if other["target"] not in cast("list[str]", first["decision_sessions"]):
        return False
    for plan in (first, other):
        for days in ("target", "decision_sessions", "score_sessions", "score_requests"):
            plan.pop(days, None)
        cast("dict[str, Any]", plan["data_plan"])["request"]["target_market_session"] = None
    return first == other


def _run_request(plan_hash: str) -> dict[str, object]:
    """The request that runs a sealed update plan."""
    return {"operation": "RESEARCH_UPDATE_RUN", "update_plan_hash": plan_hash}


def _blocked_by(result: StageExecutionResult) -> _DataStopped:
    """A data step that did not finish, as the update's block: its code, fitted as a caught
    refusal's (`failure_code_from`), and the cause its owner saw beside it."""
    code = ValueError(result.failure_code or "research_update.inputs_incomplete")
    blocked = StageExecutionResult(
        StageDisposition.BLOCKED,
        failure_code=failure_code_from(code),
        failure_cause=result.failure_cause,
    )
    return _DataStopped(blocked)


_DECISION_STAGES = CommittedKind(
    "decision-stages", "decision-stages", DecisionAdvancementStep, "content_hash"
)
_DECISION_CANDIDATES = CommittedKind(
    "decision-candidates", "decision-candidates", PortfolioUpdatePublication, "content_hash"
)


class OwnMoveSuccessor(_Sealed):
    """The ledger row naming the successor made by an update's own Data cycle."""

    purpose: Literal["OWN_MOVE_SUCCESSOR"] = "OWN_MOVE_SUCCESSOR"
    plan_hash: str
    from_checkpoint_hash: str
    to_checkpoint_hash: str
    reason: str
    cycle_id: str
    owner_task: str
    added_listing_ids: tuple[str, ...]


PLANNED_ANEW = frozenset(
    {
        "feature.materialization_failed",
        "workspace_maintenance.derived_manifest_evidence_incomplete",
    }
)
"""The stops whose day is planned again rather than run on: the features' worker process ended
early, as when memory runs out, or the audit of the list the update had bound ran out, which only
an update of its own makes again."""


def _is_over(task: TaskRecord) -> bool:
    """Whether an update stopped as `PLANNED_ANEW` says: no run of its plan goes on with it."""
    return task.lifecycle is TaskLifecycle.BLOCKED and task.failure_code in PLANNED_ANEW


BEGINS_ANEW = 3
"""How often one request reads its strategy's updates anew because another plan or a person changed
them meanwhile, before it says so and stops."""
_OWN_MOVES = CommittedKind(
    "decision-own-moves", "decision-own-moves", OwnMoveSuccessor, "content_hash"
)


def _days_replaced(
    task_id: UUID,
    value: PortfolioUpdatePublication,
    branch: tuple[PortfolioUpdatePublication, ...],
    history: tuple[PortfolioUpdatePublication, ...],
) -> dict[str, object]:
    """Name the newest entry and the earlier entries it replaced in this update.

    A read of an earlier publication carries only its own replacement. A publication from
    outside this update has no replacement here.
    """
    if len(branch) < 2:
        return {}
    newest = branch[-1]
    earlier = branch[:-1]
    if value.content_hash != newest.content_hash:
        earlier = tuple(prior for prior in earlier if prior.content_hash == value.content_hash)
        if not earlier:
            return {}

    def day(v: PortfolioUpdatePublication) -> dict[str, object]:
        at = next(i for i, held in enumerate(history) if held.content_hash == v.content_hash)
        positions = portfolio_update_positions(v, history[:at])
        selector = {
            "update_task_id": str(task_id),
            "update_publication_hash": v.review_name,
            "position_basis": positions.basis,
        }
        entry = positions.schedule.entry_session.isoformat()
        return {"entry_session": entry, "review_selector": selector}

    return {"entry_session": day(newest)["entry_session"], "replaced": [day(v) for v in earlier]}


def _record_key(plan: DecisionAdvancementPlan, part: str | int) -> str:
    """Where one record of a plan is kept: its stage's by name, its later own moves' by place."""
    key: str = canonical_hash([plan.content_hash, part])
    return key


def _move_key(plan: DecisionAdvancementPlan, place: int) -> str:
    """Where a plan's own move is kept: the first under the plan, as earlier builds wrote it."""
    return _record_key(plan, place) if place else plan.content_hash


_VerifiedFeatures = tuple[
    dict[tuple[str, str, tuple[str, ...]], StrategyScorePlan],
    dict[str, FrozenFeaturePreparation],
]
"""The Feature plans and preparations one execution of a Task verified."""


def _advancement_identities() -> tuple[str, str, str, str]:
    with source_role_acquisition():
        # This file decides which publications feed scoring and calibration; Task
        # Control's runner and registry, formerly tracked here,
        # decide lifecycles and no number.
        own = source_rule_closure_hash(
            root=resolve_playpen_root(Path(__file__)),
            semantic_owner="product_host",
            numerical_role="CONDITIONAL_DECISION_ADVANCEMENT",
            tracked_paths=(
                "src/alphalattice/control/product_host/composition/decision_advancement.py",
            ),
        )
        score, calibration, decision = (
            scoring_identity(),
            calibration_identity(),
            decision_identity(),
        )
    return str(canonical_hash([own, score, calibration, decision])), score, calibration, decision


class SelectedDailySizing(Protocol):
    """Prepare and open the installed Portfolio book on sealed Daily inputs."""

    def prepare(
        self,
        checkpoint: PortfolioDecisionCheckpoint,
        base: PreparedPortfolioComponentInput,
        *,
        check_cancelled: Callable[[], None],
    ) -> PreparedPortfolioComponentInput:
        """Seal the selected policy's formation inputs before opening it."""
        ...

    @property
    def open_book(self) -> ForwardBookProvider:
        """The installed policy's executor on the prepared formation."""
        ...


class DecisionAdvancementApplication:
    """One advancement schema, composed into the existing dispatcher and ledger."""

    task_kind = ADVANCEMENT_TASK_KIND
    replans = (
        TaskReplan(
            task_kind=ADVANCEMENT_TASK_KIND,
            preview="RESEARCH_UPDATE_PLAN",
            admitting="RESEARCH_UPDATE_RUN",
        ),
    )
    """The re-plan of the Task kind this owner admits, which the recovery view offers."""

    def __init__(
        self,
        updates: PortfolioUpdateApplication,
        data: WorkspaceDataUpdateApplication,
        *,
        selected_sizing: SelectedDailySizing | None = None,
        file_days: StrategyFileDays | None = None,
    ) -> None:
        """Compose decision, data, scoring and calibration owners for durable QA updates.

        The application registers its completed score/input readbacks with the retained
        scoring/calibration owners.

        Args:
            updates: Portfolio update owner retaining checkpoint, session and clock.
            data: Workspace data transition owner.
            selected_sizing: Composed owner for installed selected Portfolio books.
            file_days: Composed owner that asks a running strategy file for its days.
        """
        self.updates, self.data = updates, data
        self.selected_sizing, self.file_days = selected_sizing, file_days
        self.calibration, self.scoring = updates.calibration, updates.calibration.scoring
        self.session, self.clock = updates.session, updates.clock
        self.ledger = AdvancementLedgerStore(self.session.workspace / "runtime" / "artifacts")
        self.index = CommittedIndex(self.ledger.root, self.ledger.content)
        self.scoring.legacy_daily_publication = self._legacy_daily_publication
        self.scoring.additional_publications = self._completed_scores
        self.calibration.additional_input = self._completed_input
        data.cycle_owner = self._cycle_owner
        self._waiting: dict[str, tuple[UUID, str, datetime]] = {}
        # A stopped Task `resuming` confirmed on its own move, by plan: its id and version.
        self._confirmed: dict[str, tuple[UUID, str]] = {}
        # Each running Task's Feature steps as its current execution verified them, carried to
        # that execution's later stages in this process (task_control.carried).
        self._verified: dict[UUID, tuple[UUID, _VerifiedFeatures]] = {}

    def implementation(self) -> str:
        """Bind advancement rule syntax and its scoring, calibration and decision owner identities.

        Returns:
            Exact combined implementation identity; operational task runner state is outside
            numerical meaning.
        """
        return _advancement_identities()[0]

    def _load[M: BaseModel](
        self, category: str, identity: str, model: type[M], field: str = "content_hash"
    ) -> M:
        if (
            category == "market-inputs"
            and field == "content_hash"
            and model is LocalQAMarketSnapshot
        ):
            return cast(M, self.ledger.load_decision_observation(identity))
        return self.ledger.content.load_model(
            category=category, content_hash=identity, model=model, identity_field=field
        )

    def _save(self, category: str, value: BaseModel, field: str = "content_hash") -> str:
        if (
            category == "market-inputs"
            and field == "content_hash"
            and isinstance(value, LocalQAMarketSnapshot)
        ):
            return self.ledger.publish_decision_observations(value)[0]
        return self.ledger.content.publish_model(
            category=category, value=value, identity_field=field
        )

    def _step(self, plan: DecisionAdvancementPlan, step: str) -> DecisionAdvancementStep | None:
        value = self.index.open(_DECISION_STAGES, _record_key(plan, step))
        if value is not None and (value.plan_hash != plan.content_hash or value.step != step):
            raise ValueError("research_update.stage_binding_invalid")
        return value

    def _need(self, plan: DecisionAdvancementPlan, step: str) -> DecisionAdvancementStep:
        value = self._step(plan, step)
        if value is None:
            raise ValueError("research_update.stage_missing:" + step)
        return value

    def _commit(
        self,
        plan: DecisionAdvancementPlan,
        step: str,
        products: tuple[str, ...],
        source: str,
        *,
        known_us: int | None = None,
    ) -> DecisionAdvancementStep:
        value = DecisionAdvancementStep.create(
            plan_hash=plan.content_hash,
            step=step,
            products=products,
            source_hash=source,
            known_us=known_us,
        )
        self.index.commit(_DECISION_STAGES, _record_key(plan, step), value)
        return value

    def prepare(self, identity: str) -> DecisionAdvancementPlan:
        """Reopen one exact sealed decision advancement program.

        Args:
            identity: Content identity in decision-programs.

        Returns:
            Validated DecisionAdvancementPlan from durable storage.
        """
        return self._load("decision-programs", identity, DecisionAdvancementPlan)

    def _require(self, plan: DecisionAdvancementPlan, moved: str | None = None) -> None:
        captured = self._step(plan, STAGES[2]) is not None
        moved = moved or self._input(plan)
        checkpoint = (
            self.updates.store.load_running_book(moved)
            if captured
            else self.updates.running(plan.package_id)
        )
        root = self.updates.running(plan.package_id, current=False)
        if (
            plan.workspace_manifest_hash
            != self._bound_fields(plan if captured else None, of=running_venue(checkpoint))
            # what the owner says once the inputs are captured is the next plan's
            or (not captured and (plan.limits, plan.opened_again) != bound_now(plan.package_id))
            or plan.catalog_hash != self.updates.application.resolver.strategy_catalog_hash
            or (moved != checkpoint.content_hash and not self._waits(plan))
            or checkpoint.history_hash != root.content_hash
            or not _same_strategy(checkpoint, root, plan.file_hash)
            or any(
                b != self.scoring._binding(plan.package_id, b.component_id) for b in plan.bindings
            )
            or not self._rules_stand(plan)
        ):
            raise ValueError("research_update.binding_changed")

    def _rules_stand(self, plan: DecisionAdvancementPlan) -> bool:
        """Whether what decided this plan's days still decides them."""
        if plan.file_hash is None:
            return is_current(_IMPLEMENTATION_ROLE, plan.implementation_hash, self.implementation())
        return is_current(
            _FILE_IMPLEMENTATION_ROLE, plan.implementation_hash, self._files().implementation()
        )

    def _files(self) -> StrategyFileDays:
        if self.file_days is None:
            raise ValueError("research_update.file_days_not_composed")
        return self.file_days

    def _parent(self, plan: DecisionAdvancementPlan) -> PortfolioUpdatePublication | None:
        if plan.parent_hash is None:
            return None
        return self.updates.store.content.load_model(
            category="decision-updates",
            content_hash=plan.parent_hash,
            model=PortfolioUpdatePublication,
            identity_field="content_hash",
        )

    def _fresh(self, plan: DecisionAdvancementPlan) -> None:
        self._require(plan)
        history = self.updates.history(plan.checkpoint_hash)
        if (history[-1].content_hash if history else None) != plan.parent_hash:
            raise ValueError("research_update.parent_advanced")

    def plan(self, package_id: str, target: date | None = None) -> dict[str, object]:
        """Prepare or reuse bounded QA advancement through the latest completed market session.

        Args:
            package_id: Installed strategy package with retained checkpoint.
            target: Optional completed target session; defaults to the latest common completed
                session.

        Returns:
            Plan/task reuse view, or OBSERVATIONS_PENDING when no executable change is due; an
            undated request an earlier session's unfinished update holds names the latest one
            beside it (`latest_session`);
            first, the membership a cancelled update left, restored (`restored_membership`),
            its owner proved by its own plan (`_cycle_owner`) where its bind names none.

        Raises:
            ValueError: Target/session/epoch admission fails, required score authority is
                unavailable, workspace transition is not prepared, or a bind's owner is unproved
                (`workspace_maintenance.membership_owner_unproved`).
        """
        if (owner := self.data.transition_owner()) is not None:
            # An unfinished update owns the workspace's membership transition: the Daily waits on
            # it, asked first, so no package, book or input read refuses before naming it.
            return {
                "status": "REFUSED",
                "failure_code": "research_update.workspace_transition_required",
                "next_action": "RESOLVE_EXISTING_WORKSPACE_TRANSITION",
                **owner_answer(owner),
            }
        # Read before a list is given back: an update another plan ends from here on is met as it
        # stood, and this plan waits for its list (`_ended_the_stopped`).
        seen = self.session.task_control_registry.tasks()
        restored = self.data.restored(self._cycle_owner)
        source = _REQUEST_SOURCE.set([])
        try:
            with calendar_read_scope(), verified_array_read_scope():
                return {**self._plan(package_id, target, seen=seen), **restored}
        finally:
            _REQUEST_SOURCE.reset(source)

    def _source_now(self, *, recheck: bool = False, of: Market | None = None) -> str:
        """The workspace's score source: read whole once per plan request and carried in it,
        rechecked by its revisions where a decision rests on it now (`recheck`), or read whole
        for a caller outside a plan request."""
        held = _REQUEST_SOURCE.get()
        if held is None:
            return workspace_input_status(self.session.workspace, of=of).source_identity
        if not held:
            held.append(workspace_input_status(self.session.workspace, of=of))
        elif recheck:
            held[0] = held[0].recheck()
        return held[0].source_identity

    def _plan(
        self,
        package_id: str,
        target: date | None,
        *,
        beside: UUID | None = None,
        seen: Iterable[TaskRecord] | None = None,
        anew: int = 0,
    ) -> dict[str, object]:
        """Plan the strategy's day, `beside` the Task whose own day it plans again, on the Tasks
        as `seen` where they were read before. It begins `anew` after a stopped update was ended
        or its day changed, `BEGINS_ANEW` times at most, and is then refused by name."""
        checkpoint = self.updates.running(package_id)
        venue = running_venue(checkpoint)
        latest = latest_settled_session(self.clock(), of=venue)
        undated = target is None
        target = target or latest
        if target > latest:
            raise ValueError("research_update.target_not_completed")
        if target not in {
            p.formation_session for p in planned_local_qa_schedule(target, target, of=venue)
        }:
            raise ValueError("research_update.target_not_session")
        # Exact results come first, then pending requests; both keep their original identity
        # despite changed preparation timestamps or the branch they themselves published.
        tasks = [
            task
            for task in reversed(tuple(seen or self.session.task_control_registry.tasks()))
            if task.input.input_schema_id == SCHEMA
            and task.lifecycle is not TaskLifecycle.CANCELLED
            and task.task_id != beside
        ]
        for task in tasks:
            if task.lifecycle is not TaskLifecycle.SUCCEEDED:
                continue  # only a finished update has a result; `_in_flight` reads a stopped one
            prior = self._plan_of(task, current=False)
            if prior.package_id == package_id and prior.target == target:
                if (
                    not self._rules_stand(prior)
                    or prior.checkpoint_hash != checkpoint.content_hash
                    or prior.workspace_manifest_hash != self._bound_fields(of=venue)
                ):
                    continue
                sealed = self._step(prior, STAGES[2])
                if sealed is not None and sealed.source_hash != self._source_now(of=venue):
                    continue
                if self.reusable(prior):
                    return self._plan_body(prior, True)
        history = self.updates.store.decision_history(checkpoint.history_hash)
        previous = history[-1] if history else None
        earlier = previous is not None and target < previous.observed_through
        if earlier and (way := self._published_positions(history, target)):
            return {
                "status": "REFUSED",
                "failure_code": "research_update.target_before_publication",
                **way,
            }
        if (over := self._ended_as_done(package_id, history)) is not None:
            return {**self._plan(package_id, None if undated else target, anew=anew), **over}
        owned = self._in_flight(tasks, package_id)
        day = None if undated else target
        if owned is None and beside is None:
            given = self._ended_the_stopped(tasks, package_id, day, checkpoint, history)
            if given is not None:  # read anew: the list given back may have moved the book
                if anew == BEGINS_ANEW:
                    raise ValueError("research_update.day_changing")
                return {**self._plan(package_id, day, anew=anew + 1), **given}
        if owned is not None:
            if undated and str(owned.get("target_session", latest)) < latest.isoformat():
                owned["latest_session"] = latest.isoformat()
            return owned
        # A day planned again is already the one asked for: no other owed day is looked for.
        if beside is None and (again := self._day_to_plan_again(package_id, day, history)):
            planned = self._in_place_of(*again[0], package_id=package_id, day=again[1])
            return planned | ({"latest_session": latest.isoformat()} if again[1] < latest else {})
        if earlier:
            raise ValueError("research_update.target_before_publication")
        pending = None if previous is None else previous.pending_proposal
        first = first_undecided(checkpoint, previous)
        decides_from, decides_to = checkpoint.decides
        # One whose place another strategy took decides no later session, as past its models' epoch,
        # and only what it decided until then is entered and settled.
        closes = self.updates.manifest.closes_after(package_id)
        if closes is not None:
            decides_to = min(decides_to, closes)
        settlement_end = max(
            [decides_to]
            + ([] if pending is None else [pending.schedule.holding_end_session])
            + (
                []
                if previous is None or previous.active_entry is None
                else [previous.active_entry.entry.schedule.holding_end_session]
            )
        )
        if closes is not None:
            if not self.updates.owes(package_id):
                raise ValueError("portfolio_update.not_installed")
            target = min(target, settlement_end) if undated else target
        if target < decides_from or target > settlement_end:
            raise ValueError("research_update.model_epoch_unavailable")
        decisions = tuple(
            p.formation_session
            for p in planned_local_qa_schedule(first, target, of=venue)
            if first <= p.formation_session <= min(target, decides_to)
        )
        # Asked only where no session is owed: features a dead worker left half built name no
        # source, and the owed day's own update is what finishes them.
        source_changed = (
            not decisions
            and previous is not None
            and self.updates._load_plan(previous.plan_hash).source_hash
            != self._source_now(of=venue)
            and self.updates.revision_impact(self.updates._market(checkpoint, target), previous)
            is not None
        )
        if (
            not decisions
            and not source_changed
            and (
                previous is None
                or not (
                    (pending is not None and pending.schedule.entry_session <= target)
                    or (
                        previous.active_entry is not None
                        and previous.active_entry.entry.schedule.holding_end_session <= target
                    )
                )
            )
        ):
            return {
                "status": "OBSERVATIONS_PENDING",
                "task_id": None,
                "next_action": "WAIT_FOR_NEXT_COMPLETED_SESSION",
            }
        work = (
            self._score_work(checkpoint, package_id, decisions, target, min(target, decides_to))
            if isinstance(checkpoint, PortfolioDecisionCheckpoint)
            else _ScoreWork((), (), ())
        )
        score_days = tuple(sorted({d for _, d in work.requests}))
        # Seal this Task's own data plan.
        state = (
            self.data.plan(fresh=True)
            if venue is None
            else self.data.plan(fresh=True, of=venue, through=target)
        )
        change = cast("dict[str, object]", state.get("change") or {})
        if state["status"] == "PLANNED" and change.get("taken_under"):
            # The index's own change is taken by an update of its own, and the day is then planned
            # on the list it leaves.
            return {
                **state,
                "status": "REFUSED",
                "failure_code": "research_update.index_change_first",
            }
        if state["status"] != "PLANNED":
            state.setdefault("next_requests", {"issues": {"operation": "DATA_ISSUES"}})
            return {
                **state,
                "status": "REFUSED",
                "failure_code": "research_update.workspace_transition_required",
            }
        # Read only the plan this call made, by its exact hash.
        data_plan = self.data.prepare(str(state["plan_hash"]))
        # A bounded target grants no later data; its candidate rechecks stay due.
        request = data_plan.request.with_changes(
            target_market_session=target,
            **(
                {"candidate_recheck": None, "candidate_data_recheck": None}
                if target < data_plan.request.target_market_session
                else {}
            ),
        )
        data_plan = WorkspaceDataUpdatePlan.seal(
            workspace_id=data_plan.workspace_id,
            workspace_manifest_hash=data_plan.workspace_manifest_hash,
            binding=data_plan.binding,
            before=data_plan.before,
            request=request,
            valuation_grants=data_plan.valuation_grants,
        )
        bindings = work.bindings
        implementation, score, calibration, decision = _advancement_identities()
        rules: dict[str, str] = {
            "implementation_hash": implementation,
            "score_implementation_hash": score,
            "calibration_implementation_hash": calibration,
        }
        if not isinstance(checkpoint, PortfolioDecisionCheckpoint):
            rules = {
                "implementation_hash": self._files().implementation(),
                "file_hash": checkpoint.runs_bytes,
            }
        plan = DecisionAdvancementPlan.create(
            workspace_manifest_hash=self._bound_fields(of=venue),
            catalog_hash=self.updates.application.resolver.strategy_catalog_hash,
            package_id=package_id,
            score_binding=bindings[0] if len(bindings) == 1 else None,
            score_bindings=bindings if len(bindings) != 1 else (),
            checkpoint_hash=checkpoint.content_hash,
            parent_hash=None if previous is None else previous.content_hash,
            target=target,
            decision_sessions=decisions,
            score_sessions=score_days,
            score_requests=work.requests if len(bindings) != 1 else (),
            history_score_hashes=work.historical,
            data_plan=data_plan,
            decision_implementation_hash=decision,
            **bound_now(package_id)._asdict(),
            **rules,
        )
        self._save("decision-programs", plan)
        return self._plan_body(plan, False)

    def _score_work(
        self,
        checkpoint: PortfolioDecisionCheckpoint,
        package_id: str,
        decisions: tuple[date, ...],
        target: date,
        until: date,
    ) -> _ScoreWork:
        """The scores a model's decisions need and do not hold yet, `until` the last session of
        the update it can decide."""
        bindings = (
            (self.scoring._binding(package_id),)
            if len(checkpoint.recipe.components) == 1
            else tuple(
                self.scoring._binding(package_id, c.component_id)
                for c in checkpoint.recipe.components
            )
        )
        requests: list[tuple[int, date]] = []
        historical: list[str] = []
        observation_checks: list[tuple[int, date, str]] = []
        for index, binding in enumerate(bindings):
            authority = self.scoring.authority_for_formation(binding, until)
            existing = self._historical_scores(
                package_id, authority.authority.model_set.recipe_hash
            )
            needed = set(decisions)
            if checkpoint.calibrates(index):
                seed, _, _, _ = load_observations(
                    self.calibration.store, self.calibration._binding(package_id).seed_hash
                )
                needed.update(
                    p.formation_session
                    for p in planned_local_qa_schedule(seed.formation_sessions[-1], until)
                    if seed.formation_sessions[-1] < p.formation_session <= until
                )
            if any(
                not (
                    authority.authority.supports(d)
                    or (
                        isinstance(authority, AdmittedRenewingInference)
                        and authority.authority.can_prepare(d)
                    )
                )
                for d in needed
            ):
                raise ValueError("research_update.model_epoch_unavailable")
            for day in sorted(needed):
                if day not in existing:
                    requests.append((index, day))
                elif day in decisions:
                    observation_checks.append((index, day, existing[day].observation_snapshot_hash))
            historical.extend(existing[d].snapshot_hash for d in sorted(existing) if d <= target)
        observations = self.scoring.store.load_frozen_observation_snapshots(
            digest for _, _, digest in observation_checks
        )
        try:
            current_source = self._source_now() if observation_checks else None
        except ValueError as error:
            if str(error) != "workspace_data_update.panel_binding_mismatch":
                raise
            # Features a dead worker left half built name no source: no score kept for an owed day
            # can be compared with them, and each is asked for again with the day's own update.
            current_source = None
        requests.extend(
            (index, day)
            for index, day, digest in observation_checks
            if observations[digest].source_binding_hash != current_source
        )
        requests.sort(key=lambda item: (item[1], item[0]))
        return _ScoreWork(bindings, tuple(requests), tuple(historical))

    def running(self) -> UUID | None:
        """The newest update of any strategy that runs or is about to, by its Task: its plan is
        bound to the workspace's strategies as they stand, so none of them changes until it ends.
        One put off or stopped holds nobody: the strategy's next plan takes its place
        (`_in_flight`)."""
        return next(
            (
                task.task_id
                for task in reversed(self.session.task_control_registry.tasks())
                if task.input.input_schema_id == SCHEMA
                and task.lifecycle
                in (
                    TaskLifecycle.QUEUED,
                    TaskLifecycle.RUNNING,
                    TaskLifecycle.CANCEL_REQUESTED,
                )
            ),
            None,
        )

    def _in_flight(self, tasks: list[TaskRecord], package_id: str) -> dict[str, object] | None:
        """The unfinished update that owns the package's plan, named by its Task, one its data stage
        stopped with the stock list still its own included; a later date waits for it to end. One
        that waits on what only other work has moved is ended, and its day planned anew. One that
        runs owns the plan whatever moves: its own data stage moves the book before the Task has
        written that move down."""
        for task in tasks:
            if task.lifecycle in (
                TaskLifecycle.QUEUED,
                TaskLifecycle.RUNNING,
                TaskLifecycle.RECOVERY_REQUIRED,
                TaskLifecycle.DEFERRED,
            ) or (not _is_over(task) and self.data.holds_list(task)):
                prior = self._plan_of(task, current=False)
                if prior.package_id == package_id:
                    try:
                        if (
                            self._stopped(task.input, matched=task) is None
                            or self._own_move(prior, task) is None
                        ):
                            self._require(prior)
                    except ValueError as error:
                        if str(error) not in START_REFUSALS:
                            raise
                        if task.lifecycle is not TaskLifecycle.RUNNING:
                            try:
                                return self._planned_anew(prior, task)
                            except TaskVersionStale:  # it started, or ended, since it was read
                                raise error from None
                    owner = {"task_id": str(task.task_id), "lifecycle": task.lifecycle.value}
                    return {**self._plan_body(prior, False), "in_flight": owner}
        return None

    def _ended_the_stopped(
        self,
        tasks: list[TaskRecord],
        package_id: str,
        day: date | None,
        checkpoint: RunningBook,
        history: tuple[PortfolioUpdatePublication, ...],
    ) -> dict[str, object] | None:
        """End the strategy's updates that stopped for good (`_is_over`), so the plan begun anew
        after them takes their day up (`_day_to_plan_again`): one that still holds a stock list
        it bound, and each whose day is still wanted and is `day`, where one is named.

        Each is decided again under the writer, where no update can be admitted: only a day still
        wanted is asked for with the end, and one that is not ends for its list alone. One that
        another plan or a person ends meanwhile is left as they ended it, its list given back.

        Returns:
            The list given back, for the plan's answer; None where nothing ended, no update of the
            strategy has changed since `tasks` was read and `checkpoint` is the book that runs, as
            a plan with no stopped update asks too.
        """
        registry = self.session.task_control_registry
        over = [
            task
            for task in tasks
            if _is_over(task) and task.input.payload["plan"]["package_id"] == package_id
        ]

        def ends(task: TaskRecord, wanted: bool) -> bool:
            named = day is None or str(task.input.payload["plan"]["target"]) == day.isoformat()
            return (wanted and named) or self.data.bound_the_list(task, self._cycle_owner)

        def stands(read: Iterable[TaskRecord]) -> dict[UUID, str]:
            return {
                task.task_id: task.record_hash
                for task in read
                if task.input.input_schema_id == SCHEMA
                and task.lifecycle is not TaskLifecycle.CANCELLED
                and task.input.payload["plan"]["package_id"] == package_id
            }

        def another_book() -> bool:
            return bool(self.updates.running(package_id).content_hash != checkpoint.content_hash)

        due = any(ends(t, self._still_wanted(t, history)) for t in over)
        if not due and (not over or stands(registry.tasks()) == stands(tasks)):
            return {} if another_book() else None
        given: dict[str, object] = {}
        with self.session.mutation_gate.hold():
            now = self.updates.store.decision_history(self.updates.running(package_id).history_hash)
            standing = stands(registry.tasks())
            for task in over:
                wanted = self._still_wanted(task, now)
                if standing.get(task.task_id) == task.record_hash and ends(task, wanted):
                    asked = self.replan_request(task) if wanted else None
                    with suppress(TaskVersionStale):  # a person's cancel takes no writer
                        given |= self._ended_with_its_list(task, asked)[1]
            given |= self._list_given_back()
            same = stands(registry.tasks()) == stands(tasks) and not another_book()
            return None if same else given

    def _planned_anew(self, plan: DecisionAdvancementPlan, task: TaskRecord) -> dict[str, object]:
        """Plan again the day of a waiting Task whose binding only other work has moved: what it
        kept is taken by content. The Task waits on until the new plan is run, whose admission
        ends it; one that bound the stock list ends first, its day written with its end.

        Raises:
            ValueError: The strategy's own row moved, by its name: whether that day is still
                wanted is for whoever moved it.
        """
        if (row := self._own_row_moved(plan)) is not None:
            raise ValueError(f"research_update.binding_changed:{row}")
        given: dict[str, object] = {}
        if self.data.bound_the_list(task, self._cycle_owner):
            task, given = self._ended_with_its_list(task, self.replan_request(task))
        planned = self._in_place_of(task, package_id=plan.package_id, day=plan.target)
        return {**planned, **given}

    def _ended_with_its_list(
        self, task: TaskRecord, asked: dict[str, object] | None
    ) -> tuple[TaskRecord, dict[str, object]]:
        """End an update and give back the list it had bound, before any other plan reads either:
        the ended Task, and the list for the plan's answer. One that stopped for good keeps the
        reason it stopped for."""
        why = {"failure_code": str(task.failure_code)} if _is_over(task) else {}
        with self.session.mutation_gate.hold():
            ended = self.session.task_control_registry.end_waiting(
                task, next_request=asked, observed_at=self.clock(), **why
            )
            return ended, self._list_given_back()

    def _in_place_of(
        self, task: TaskRecord, *beside: TaskRecord, package_id: str, day: date
    ) -> dict[str, object]:
        """Plan a day again and write on the Task it waited in, and on each other one `beside` it
        that the same day ended in, which plan is made in its place, so that plan's admission, and
        no other, ends and names them (`admit`)."""
        body = self._plan(package_id, day, beside=task.task_id)
        if (planned := body.get("update_plan_hash")) is None:
            return body
        for one in (task, *beside):
            self.session.task_control_registry.record_recovery_link(
                source_task_id=one.task_id,
                source_record_hash=one.record_hash,
                admission_request=_run_request(str(planned)),
                observed_at=self.clock(),
            )
        return {**body, "replaces_task_id": str(task.task_id)}

    def _list_given_back(self) -> dict[str, object]:
        """The stock list an ended Task had bound, given back, for the plan's answer."""
        given = self.data.restored(self._cycle_owner)
        if held := _REQUEST_SOURCE.get():
            held.clear()  # read before the list was given back
        return given

    def _day_to_plan_again(
        self,
        package_id: str,
        day: date | None,
        history: tuple[PortfolioUpdatePublication, ...],
    ) -> tuple[list[TaskRecord], date] | None:
        """The day of the strategy that was written with the end of its Task, that no update since
        can go on to do (`GOES_ON`) and that can still be done: a Host that stopped before it was
        planned again owes it first. The earliest of them, or `day` alone where one is named, with
        each Task that ended in it."""
        registry = self.session.task_control_registry
        links = registry.recovery_links()
        followed = {link.source_task_id for link in links if link.successor_task_id}
        owed: dict[date, list[TaskRecord]] = {}
        for link in links:
            request = link.admission_request
            if (
                request.get("operation") != "RESEARCH_UPDATE_PLAN"
                or request.get("strategy_package_id") != package_id
                or link.source_task_id in followed
            ):
                continue
            task = registry.task(link.source_task_id)
            if (
                task.lifecycle is TaskLifecycle.CANCELLED
                and task.record_hash == link.source_record_hash
                and self._still_wanted(task, history)
            ):
                rows = owed.setdefault(self._plan_of(task, current=False).target, [])
                rows += [task] if task not in rows else []
        first = min(owed, default=None) if day is None else day
        return None if first is None or first not in owed else (owed[first], first)

    def _still_wanted(
        self, task: TaskRecord, history: tuple[PortfolioUpdatePublication, ...]
    ) -> bool:
        """Whether an ended or stopped update's day is still owed on the book that runs now: one
        of a book the strategy no longer runs is asked for no more, nor one whose book cannot be
        read."""
        try:
            moved = self._own_row_moved(self._plan_of(task, current=False))
            return moved is None and self._still_owed(task, history)
        except (OSError, LookupError, ValueError):
            return False

    def _still_owed(
        self, task: TaskRecord, history: tuple[PortfolioUpdatePublication, ...]
    ) -> bool:
        """Whether an ended or stopped update's day is still to be done: none has done it, none
        since can go on to do it (`GOES_ON`), and its history has not gone past it."""
        tasks = self.session.task_control_registry.tasks()
        return (
            not any(
                later.lifecycle in GOES_ON for later in updates_since(task, tasks, self.one_history)
            )
            and self.day_done(task, tasks) is None
            and not self._passed(task, history)
        )

    def one_history(self, checkpoint: str, other: str) -> bool:
        """Whether two of a strategy's checkpoints go on one history of decisions, as a renewed
        book's do and one started anew does not. One that cannot be read is another history."""
        if checkpoint == other:
            return True
        try:
            first, second = map(self.updates.store.load_running_book, (checkpoint, other))
        except (OSError, ValueError):
            return False
        return bool(first.history_hash == second.history_hash)

    def day_done(
        self,
        task: TaskRecord,
        tasks: Iterable[TaskRecord] | None = None,
        *,
        ending: UUID | None = None,
    ) -> TaskRecord | None:
        """The update by which a dated one's day is over: the one that published its own date
        (`published_day`), whichever of the two was admitted first, and by nothing else. The
        publications are read only where an update that may have done it succeeded; `ending` is one
        whose success is being written. A record that cannot be read ends no day."""
        since = tasks if tasks is not None else self.session.task_control_registry.tasks()
        succeeded = TaskLifecycle.SUCCEEDED
        may = [
            t
            for t in since
            if (t.lifecycle is succeeded or t.task_id == ending)
            and t.task_id != task.task_id
            and does_its_work(task.input, t.input, self.one_history)
        ]
        if not may:
            return None
        try:
            producer = self.published_day(task, ending).get("publication_task_id")
        except (OSError, LookupError, ValueError):
            return None
        return next((t for t in may if str(t.task_id) == producer), None)

    def days_done(self, ending: UUID, continued: Iterable[UUID]) -> tuple[UUID, ...]:
        """Which stopped days are over with the success of the update admitted to go on for them:
        one read of the publications for each."""
        task = self.session.task_control_registry.task
        return tuple(t for t in continued if self.day_done(task(t), ending=ending) is not None)

    def _passed(self, task: TaskRecord, history: tuple[PortfolioUpdatePublication, ...]) -> bool:
        """Whether an update's day can no longer be done: this history, its own, went on past it,
        and no publication holds it."""
        plan = self._plan_of(task, current=False)
        if not history or history[-1].observed_through <= plan.target:
            return False
        its = self.updates.store.load_running_book(plan.checkpoint_hash).history_hash
        return its == history[-1].checkpoint_hash and not _of_day(history, plan.target)

    def did_instead(self, identity: str) -> tuple[UUID | None, dict[str, object]]:
        """The update that published a plan's day in its place, if any did, and the request that
        reads that day's positions: its producer by that exact publication. A plan whose run joined
        a longer update has no Task of its own: its day is looked for among what was published
        since it was made, for a plan made later does a published day again on corrected data."""
        registry, plan = self.session.task_control_registry, self.prepare(identity)
        envelope = task_contract(plan)[0]
        own = next((t for t in reversed(registry.tasks()) if t.input == envelope), None)
        if own is None:
            history = self.updates.history(plan.checkpoint_hash)
            if plan.parent_hash is not None:
                parent = dropwhile(lambda v: v.content_hash != plan.parent_hash, history)
                history = tuple(parent)[1:]
            published = self._published(_of_day(history, plan.target))
        else:
            facts = task_facts(registry, own.task_id, self.day_done)
            if facts is None or facts[3] is None:
                return None, {}
            published = self.published_day(own)
        if "publication_task_id" not in published:
            return None, {}
        ways = cast("dict[str, dict[str, object]]", published["next_requests"])
        return UUID(str(published["publication_task_id"])), ways["positions"]

    def _ended_as_done(
        self, package_id: str, history: tuple[PortfolioUpdatePublication, ...]
    ) -> dict[str, object] | None:
        """End a stopped update of the strategy that would hold every later day for nothing: one
        whose day another has published since, naming that other in it, or one whose day has
        passed, by the code that says so (`overtaken_positions`)."""
        registry = self.session.task_control_registry
        for task in registry.tasks():
            if (
                task.input.input_schema_id != SCHEMA
                or task.input.payload["plan"]["package_id"] != package_id
                or task.lifecycle is not TaskLifecycle.RECOVERY_REQUIRED
            ):
                continue
            if (done := self.day_done(task)) is not None:
                registry.end_waiting(
                    task,
                    next_request=_run_request(done.input.payload["plan"]["content_hash"]),
                    successor_task_id=done.task_id,
                    observed_at=self.clock(),
                )
                return {**self._list_given_back(), "replaces_task_id": str(task.task_id)}
            if self._passed(task, history):
                registry.end_waiting(
                    task,
                    next_request=None,
                    observed_at=self.clock(),
                    failure_code="research_update.parent_advanced",
                )
                return self._list_given_back()
        return None

    def _own_row_moved(self, plan: DecisionAdvancementPlan) -> str | None:
        """The strategy's own row that reads otherwise than when the plan was sealed, by its field.

        An activation writes a strategy's rows together, its checkpoint among them, so the
        checkpoint stands for its calibration too. The last session it decides (`closes_after`) is
        written by the strategy that takes its place, and the day planned anew keeps to it.
        """
        planned = self.updates.store.load_running_book(plan.checkpoint_hash)
        root = self.updates.running(plan.package_id, current=False)
        if planned.history_hash != root.content_hash or not _same_strategy(
            planned, root, plan.file_hash
        ):
            return "decision_updates"
        if any(b != self.scoring._binding(plan.package_id, b.component_id) for b in plan.bindings):
            return "score_inputs"
        return None

    def _plan_body(self, plan: DecisionAdvancementPlan, cached: bool) -> dict[str, object]:
        checkpoint = self.updates.store.load_running_book(plan.checkpoint_hash)
        models = checkpoint if isinstance(checkpoint, PortfolioDecisionCheckpoint) else None
        lifecycles = {}
        for index, binding in enumerate(plan.bindings):
            inference = self.scoring.authority_for_formation(
                binding, min(plan.target, checkpoint.decides[1])
            )
            if isinstance(inference, AdmittedRenewingInference):
                jobs = (
                    ()
                    if cached
                    else inference.authority.planned_refits(
                        self.scoring.store,
                        tuple(d for i, d in plan.requests if i == index),
                        allow_preparation=True,
                    )
                )
                lifecycles[inference.authority.component.component_id] = {
                    "rules": inference.authority.lifecycle.model_dump(mode="json"),
                    "fit_count": len(jobs),
                    "jobs": [{"vintage": v, "seed": s} for v, s in jobs],
                }
        lifecycle = (
            next(iter(lifecycles.values())) if len(plan.bindings) == 1 and lifecycles else None
        )
        held_inputs = self.data.historical_inputs_cover(plan.data_plan)
        provider_work = self.data.network_work(plan.data_plan)
        inputs_work = (
            f"Use admitted Data/Feature through session {plan.target.isoformat()}; "
            "no provider request. "
            if held_inputs
            else "Provider work: " + "; ".join(provider_work.values()) + ". "
            if provider_work
            else f"Complete local Feature/Panel through session {plan.target.isoformat()}; "
            "no provider request. "
        )
        body: dict[str, object] = {
            "status": "PLANNED",
            "update_plan_hash": plan.content_hash,
            "strategy_package_id": plan.package_id,
            "target_session": plan.target.isoformat(),
            "decision_sessions": [d.isoformat() for d in plan.decision_sessions],
            "score_sessions": [d.isoformat() for d in plan.score_sessions],
            "cached": cached,
            "model_lifecycle": lifecycle,
            "component_lifecycles": lifecycles,
            **({"model_epoch_end": models.epoch_end.isoformat()} if models else {}),
            "source_access": "NOT_REQUIRED_EXACT_REUSE"
            if cached
            else self.data.source_access(plan.data_plan),
            "calibration": "NOT_CONSUMED_STRATEGY_FILE"
            if models is None
            else "CAUSAL_MATURED_HISTORY"
            if any(models.calibrates(i) for i in range(len(models.recipe.components)))
            else "NOT_CONSUMED_EW_COMPONENTS",
            "continuation_basis": "AS_ISSUED",
            "work": "Reopen verified artifacts; no source request, predictions or fits."
            if cached
            else inputs_work
            + (
                "Each session asked of the strategy file \u2192 book \u2192 report. No model."
                if models is None
                else "Declared model renewal → scores → declared component sizing → book → report."
                if lifecycles
                else "Frozen scores → component sizing → book → report. Zero fits."
            ),
            "limitation": planned_claim(plan.target, plan.data_plan.before.data_through),
            # The plan's way on: its run, which reuses an identical update already made or in
            # flight.
            "next_requests": {
                "run": {"operation": "RESEARCH_UPDATE_RUN", "update_plan_hash": plan.content_hash}
            },
        }
        return self._network_asked(body, needed=not (cached or held_inputs) and bool(provider_work))

    def _network_asked(self, body: dict[str, object], *, needed: bool) -> dict[str, object]:
        """A plan whose provider work needs a network the workspace does not admit: its network
        read beside its run, and the person's coded question that opens it."""
        asked = network_question(self.session.workspace, self.clock()) if needed else []
        if not asked:
            return body
        ways = cast("dict[str, object]", body["next_requests"])
        network = {"network": {"operation": "NETWORK_ACCESS"}}
        return body | {"next_requests": ways | network, "person_questions": asked}

    def expected_minutes(self, sessions: int) -> int | None:
        """About how long an update over that many sessions takes here, by the newest one that
        finished without a stop: its inputs once, then each session's own share. None before one.
        """
        registry = self.session.task_control_registry
        for task in reversed(registry.tasks()):
            if (
                task.input.input_schema_id != SCHEMA
                or task.lifecycle is not TaskLifecycle.SUCCEEDED
                or task.started_at is None
            ):
                continue
            receipts = registry.stage_receipts(task.task_id)
            ended = {receipt.stage_id: receipt.observed_at for receipt in receipts}
            decided: int = len(task.input.payload["plan"]["decision_sessions"])
            if any(r.status != "VERIFIED" for r in receipts) or not decided:
                continue
            inputs = (ended[STAGES[2]] - task.started_at).total_seconds()
            each = (ended[STAGES[-1]] - ended[STAGES[2]]).total_seconds() / decided
            minutes: float = (inputs + each * sessions) / 60
            return max(1, math.ceil(minutes))
        return None

    def _plan_of(self, task: TaskRecord, *, current: bool = True) -> DecisionAdvancementPlan:
        if task.task_kind != ADVANCEMENT_TASK_KIND or task.input.input_schema_id != SCHEMA:
            raise ValueError("research_update.task_kind_invalid")
        plan = DecisionAdvancementPlan.model_validate(task.input.payload["plan"])
        if (task.input, task.goal, task.plan) != task_contract(plan):
            raise ValueError("research_update.task_contract_invalid")
        if current:
            try:
                self._require(plan)
            except ValueError as error:
                if (refused := start_refusal(task, error)) is error:
                    raise
                raise refused from error
        return cast(DecisionAdvancementPlan, plan)

    def replan_request(self, task: TaskRecord) -> dict[str, object]:
        """Replan the validated Task's original package and target without readmitting it.

        Args:
            task: Durable Task whose declaration supplies the next request.

        Returns:
            The filled research-update planning request.

        Raises:
            ValueError: The Task's kind, sealed plan or workflow does not validate.
        """
        plan = self._plan_of(task, current=False)
        return {
            "operation": "RESEARCH_UPDATE_PLAN",
            "strategy_package_id": plan.package_id,
            "observed_through": plan.target.isoformat(),
        }

    def admit(self, plan: DecisionAdvancementPlan) -> CommandAdmission:
        """Admit exact planned advancement after verifying current source and plan freshness.

        Args:
            plan: Exact sealed prepared plan.

        Returns:
            Existing uncancelled matching task admission, a stopped one a rerun resumes reopened,
            one whose stop still holds as it stands, or a newly admitted durable task.

        Raises:
            ValueError: Plan authority/freshness or captured workspace inputs changed before
                admission.
        """
        envelope, goal, workflow = task_contract(plan)
        registry = self.session.task_control_registry
        for task in registry.tasks():
            runs = task.lifecycle is TaskLifecycle.RUNNING  # it may have moved the book itself
            if (runs or _is_over(task)) and (task.input, task.plan) == (envelope, workflow):
                return CommandAdmission(task.task_id, task.lifecycle.value, joined=runs)
        self._require(plan)
        duplicate = registry.duplicate_admission(input_envelope=envelope, plan=workflow)
        confirmed = self._confirmed.pop(plan.content_hash, None)
        if duplicate is not None and duplicate.record.lifecycle is not TaskLifecycle.DEFERRED:
            active = duplicate.record
            if (beside := self._in_its_place(active)) is not None:
                return CommandAdmission(beside.task_id, beside.lifecycle.value, joined=True)
            # The stopped Task `resuming` confirmed, at the version it confirmed: resumed as that
            # Task's confirmed recovery. Any other stopped Task waits for its own recovery.
            resumes = active.lifecycle is TaskLifecycle.RECOVERY_REQUIRED and confirmed == (
                active.task_id,
                active.record_hash,
            )
            return CommandAdmission(
                active.task_id,
                active.lifecycle.value,
                joined=duplicate.duplicate_active and not resumes,
                expected_task_hash=active.record_hash if resumes else None,
            )

        def underway(task: TaskRecord) -> bool:
            return (
                task.task_kind == envelope.task_kind
                and task.lifecycle in (TaskLifecycle.QUEUED, TaskLifecycle.RUNNING)
                and _does_the_day(task.input, envelope)
            )

        # Read before the plan's freshness: the one under way may already have moved the data.
        if duplicate is None and (first := next(filter(underway, registry.tasks()), None)):
            return CommandAdmission(first.task_id, first.lifecycle.value, joined=True)
        retained = (
            duplicate.record
            if duplicate is not None
            else next(
                (
                    task
                    for task in registry.tasks()
                    if task.input == envelope
                    and task.plan == workflow
                    and task.lifecycle in (TaskLifecycle.BLOCKED, TaskLifecycle.SUCCEEDED)
                ),
                None,
            )
        )
        if retained is not None:
            # Its data stage's stop a rerun resumes reopens it, as the data update's own does.
            found = retained
            try:
                retained = self.data.resume_stopped(retained, plan.data_plan)
            except ValueError as error:
                if str(error) != retained.failure_code:
                    raise
            return CommandAdmission.reopened(found, retained)
        self._fresh(plan)
        if (
            read_workspace_inputs(self.session.workspace, plan.data_plan.binding)
            != plan.data_plan.before
        ):
            raise ValueError("research_update.source_changed_before_admission")
        run = _run_request(plan.content_hash)
        replaces = tuple(
            task
            for link in registry.recovery_links()
            if link.successor_task_id is None and link.admission_request == run
            if (task := registry.task(link.source_task_id)).record_hash == link.source_record_hash
            and task.lifecycle not in (TaskLifecycle.BLOCKED, TaskLifecycle.RECOVERY_REQUIRED)
        )
        # A stopped one holds work: its recovery stands until its day is published.
        stopped = tuple(
            task
            for task in registry.tasks()
            if task.lifecycle is TaskLifecycle.RECOVERY_REQUIRED
            and does_its_work(task.input, envelope, self.one_history)
        )
        try:
            admitted = registry.admit(
                input_envelope=envelope,
                goal=goal,
                plan=workflow,
                observed_at=self.clock(),
                same_work=underway,
                replaces=replaces,
                continues=stopped,
                admission_request=run,
            )
        except TaskTransitionRejected as error:  # the Task it goes on for has just started
            raise ValueError("research_update.source_changed_before_admission") from error
        task = admitted.record
        return CommandAdmission(
            task.task_id, task.lifecycle.value, joined=admitted.duplicate_active
        )

    def _in_its_place(self, stopped: TaskRecord) -> TaskRecord | None:
        """The update that has done a stopped one's day or can still do it, beside which nothing
        starts that one; none where none can go on."""
        if stopped.lifecycle is not TaskLifecycle.RECOVERY_REQUIRED:
            return None
        registry = self.session.task_control_registry
        fact = continued_by(registry, stopped, self.day_done)
        if not stands_aside(stopped, fact):
            return None
        return cast(TaskRecord, registry.task(UUID(str(fact.successor_task_id))))

    def resuming(self, identity: str) -> DecisionAdvancementPlan:
        """The plan a run names, resuming its stopped Task on its own move's checkpoint once due.

        Borrowed from compare-and-swap admitting the writer's own version bump: the checkpoint
        its own data stage moved to (`_own_move`) is named in the ledger. Any other mover is
        refused.
        """
        plan = self.prepare(identity)
        stopped = self._stopped(task_contract(plan)[0])
        if stopped is not None and self._in_its_place(stopped) is not None:
            return plan  # its admission joins that one, and nothing here is confirmed
        if stopped is not None and stopped.lifecycle is TaskLifecycle.RECOVERY_REQUIRED:
            registry = self.session.task_control_registry
            if not registry.may_start(stopped.task_id):
                if registry.task(stopped.task_id).lifecycle is TaskLifecycle.RUNNING:
                    return plan
                holder = registry.running_place_holder()
                raise RecoveryStartHeld(None if holder is None else holder.task_id, stopped)
            self._resume_checkpoint(plan, stopped)
            self._confirmed[plan.content_hash] = (stopped.task_id, stopped.record_hash)
            return plan

        self._waiting.pop(identity, None)
        self._confirmed.pop(identity, None)
        if stopped is None:
            return plan
        moved = self._moves(plan)
        latest_bind = None
        if moved:
            # Each stopped resume revalidates the recorded move: no writer bound after its own.
            latest_bind = self.data._registry().working_binds()[-1]
            if (latest_bind.cycle_id, latest_bind.owner_task) != (
                moved[-1].cycle_id,
                moved[-1].owner_task,
            ):
                raise ValueError("research_update.binding_changed")
        record = self._own_move(plan, stopped, moved=moved, latest_bind=latest_bind)
        if record is None:
            return plan
        retry = self.data.retry_after(plan.data_plan)
        if stopped.lifecycle is TaskLifecycle.DEFERRED and retry and retry > self.clock():
            self._waiting[plan.content_hash] = (stopped.task_id, stopped.record_hash, retry)
        else:
            self._record_move(plan, len(moved), record)
            self._confirmed[plan.content_hash] = (stopped.task_id, stopped.record_hash)
        return plan

    def _resume_checkpoint(self, plan: DecisionAdvancementPlan, task: TaskRecord) -> None:
        """Revalidate a stopped Task's last bind and record only a new checkpoint."""
        moved = self._moves(plan)
        last = moved[-1] if moved else None
        binds = self.data._registry().working_binds()
        latest_bind = binds[-1] if binds else None
        if latest_bind is None or (
            last is not None
            and (latest_bind.cycle_id, latest_bind.owner_task) != (last.cycle_id, last.owner_task)
        ):
            raise ValueError("research_update.binding_changed")
        record = self._own_move(
            plan, task, moved=moved, verify_recorded=True, latest_bind=latest_bind
        )
        if record is None:
            if last is not None and self._step(plan, STAGES[2]) is None:
                raise ValueError("research_update.binding_changed")
            self._require(plan)
        elif last is None or record.to_checkpoint_hash != last.to_checkpoint_hash:
            self._record_move(plan, len(moved), record)

    def _input(self, plan: DecisionAdvancementPlan) -> str:
        """The checkpoint the plan's stages read: its own, or its last own move's successor."""
        moved = self._moves(plan)
        return moved[-1].to_checkpoint_hash if moved else plan.checkpoint_hash

    def _moves(self, plan: DecisionAdvancementPlan) -> list[OwnMoveSuccessor]:
        """The plan's recorded own moves in order. A resumed data stage binds again, and each
        entry names one fact once, so a later move takes the plan's next place."""
        moves: list[OwnMoveSuccessor] = []
        while (move := self.index.open(_OWN_MOVES, _move_key(plan, len(moves)))) is not None:
            moves.append(move)
        return moves

    def _record_move(
        self, plan: DecisionAdvancementPlan, slot: int, move: OwnMoveSuccessor
    ) -> None:
        self.index.commit(_OWN_MOVES, _move_key(plan, slot), move)

    def _waits(self, plan: DecisionAdvancementPlan) -> bool:
        """Whether a run before the retry time meets its deferral (`admit`), its Task unchanged."""
        held = self._waiting.get(plan.content_hash)
        registry = self.session.task_control_registry
        return bool(
            held and self.clock() < held[2] and registry.task(held[0]).record_hash == held[1]
        )

    def _stopped(
        self, envelope: TaskInputEnvelope, *, matched: TaskRecord | None = None
    ) -> TaskRecord | None:
        """The plan's stopped Task a rerun takes up as itself, if any: deferred, owed a recovery,
        or blocked by a data stage stop its rerun resumes (a full-history audit confirmed)."""
        tasks = (matched,) if matched is not None else self.session.task_control_registry.tasks()
        stops = {TaskLifecycle.DEFERRED, TaskLifecycle.RECOVERY_REQUIRED}
        return next(
            (
                t
                for t in tasks
                if t.input == envelope
                and (
                    t.lifecycle in stops
                    or (t.lifecycle is TaskLifecycle.BLOCKED and self.data.resumes(t.failure_code))
                )
                and not _is_over(t)
            ),
            None,
        )

    def _cycle_owner(self, cycle_id: str) -> str | None:
        """The update Task whose own plan derives a data cycle, for a bind recorded before binds
        named their Task (0.2.3 and earlier): an unfinished or failed one first, else the last
        cancelled; none when no update's plan derives it."""
        found = []
        for task in self.session.task_control_registry.tasks():
            try:
                plan = (
                    self._plan_of(task, current=False).data_plan
                    if task.task_kind == ADVANCEMENT_TASK_KIND
                    else self.data._plan_of(task, require_current=False)
                )
            except (KeyError, ValueError):
                continue
            if self.data._cycle_id(plan) == cycle_id:
                found.append(task)
        held = [t for t in found if t.lifecycle is not TaskLifecycle.CANCELLED] or found
        return str(held[-1].task_id) if held else None

    def _own_move(
        self,
        plan: DecisionAdvancementPlan,
        task: TaskRecord,
        *,
        completed: WorkspaceDataUpdateReceipt | None = None,
        moved: list[OwnMoveSuccessor] | None = None,
        verify_recorded: bool = False,
        latest_bind: WorkingManifestBind | None = None,
    ) -> OwnMoveSuccessor | None:
        """The checkpoint this Task's latest bind moved to, with all other bindings held: a direct
        successor, or the plan's own again once its data stage excluded every name it added."""
        # A plan whose checkpoint is captured, or already moved here, reads what it holds.
        if self._step(plan, STAGES[2]):
            return None
        current = self.updates.running(plan.package_id)
        returned = current.content_hash == plan.checkpoint_hash
        moved = self._moves(plan) if moved is None else moved
        held = moved[-1].to_checkpoint_hash if moved else plan.checkpoint_hash
        if (current.content_hash == held and not (verify_recorded and moved)) or not (
            returned or current.previous_checkpoint_hash == plan.checkpoint_hash
        ):
            return None
        if latest_bind is None:
            binds = self.data._registry().working_binds()
            if not binds:
                return None
            latest_bind = binds[-1]
        cycle = self.data._cycle_id(plan.data_plan)
        if (latest_bind.cycle_id, latest_bind.owner_task) != (cycle, str(task.task_id)) or not (
            returned or current.source_hashes[-1] == latest_bind.manifest_revision
        ):
            return None
        if latest_bind.authority == "feature_input_gateway":
            receipt = completed or self.data._receipt(plan.data_plan.content_hash)
            if (
                receipt is None
                or receipt.plan_hash != plan.data_plan.content_hash
                or receipt.cycle_id != cycle
                or receipt.before != plan.data_plan.before
                or receipt.after.manifest_revision != latest_bind.manifest_revision
            ):
                return None
        elif latest_bind.authority not in {"candidate_preparation", "sector_partial_exclusion"}:
            return None
        self._require(plan, current.content_hash)
        before = self.updates.store.load_running_book(plan.checkpoint_hash)
        added = set(current.ordered_listing_ids) - set(before.ordered_listing_ids)
        return OwnMoveSuccessor.create(
            plan_hash=plan.content_hash,
            from_checkpoint_hash=plan.checkpoint_hash,
            to_checkpoint_hash=current.content_hash,
            reason=_COMPLETED_OWN_MOVE if completed is not None else RESUMED_OWN_MOVE,
            cycle_id=cycle,
            owner_task=str(task.task_id),
            added_listing_ids=tuple(sorted(added)),
        )

    def resumed(self, task_id: UUID) -> dict[str, object]:
        """A run answer's disclosure of the own move its update resumed on, in its words."""
        task = self.session.task_control_registry.task(task_id)
        if task.input.input_schema_id != SCHEMA:
            return {}
        moves = self._moves(self._plan_of(task, current=False))
        if not moves or moves[-1].reason != RESUMED_OWN_MOVE:
            return {}
        last = moves[-1]
        words = runtime_json("config/registries/messages.json")["entries"][last.reason]["words"]
        return {"resumed_on_own_move": {**last.model_dump(mode="json"), "words": words}}

    def execute(self, task_id: UUID, *, expected_task_hash: str | None = None) -> None:
        """Execute one admitted advancement through retained session task ownership.

        Args:
            task_id: Exact task to reopen and validate.
            expected_task_hash: Optional optimistic task identity required by execution.
        """
        task = self.session.task_control_registry.task(task_id)
        # A queued Task's binding is checked at its start (`compatibility`), which ends it on a
        # moved binding; checked here, the refusal would leave it queued with nothing to run.
        # A stopped one a recovery starts takes up its own move first, as its run does.
        plan = self._plan_of(task, current=False)
        if task.lifecycle is TaskLifecycle.RECOVERY_REQUIRED:
            self._resume_checkpoint(plan, task)
        elif task.lifecycle is TaskLifecycle.RUNNING:
            self._require(plan)
        elif task.lifecycle is not TaskLifecycle.QUEUED:
            self._require(self.resuming(plan.content_hash))
        # Its stages take the market snapshot it sealed once verified, and run as one request:
        # each frozen observation block it decoded, proved or wrote is held in the request's
        # verified values, which its source checks share, within that holder's bound, until
        # this run returns. The previous publication's issued snapshot and raw basis, proved by
        # the seal's bridge, are taken again at each book day and at the branch's publication.
        with (
            self.ledger.task_observation_reads(),
            self.updates.store.task_observation_reads(keep=2),
            verified_array_read_scope(),
        ):
            self.session.execute_admitted(task, self, self.clock, expected_task_hash)

    def compatibility(self, task: TaskRecord) -> TaskExecutionCompatibility:
        """Describe structural plan/schema, checkpoint and framework execution compatibility.

        Args:
            task: Exact admitted task retaining its sealed plan.

        Returns:
            Compatibility contract bound to checkpoint, workflow and session execution identity.
        """
        plan = self._plan_of(task)
        return TaskExecutionCompatibility.create(
            task_contract_hash=canonical_hash(schema_structure(DecisionAdvancementPlan)),
            workflow_definition_hash=task.plan.workflow_definition_hash,
            input_schema_id=SCHEMA,
            domain_policy_hash=plan.checkpoint_hash,
            framework_identity_hash=self.session.execution_identity(plan.implementation_hash),
        )

    @staticmethod
    def _evidence(value: DecisionAdvancementStep) -> tuple[TaskEvidence, ...]:
        return (
            TaskEvidence(
                evidence_kind="portfolio-public.decision-advancement",
                content_hash=value.content_hash,
                reference="playpen://advancement/decision-stages/" + value.content_hash,
            ),
        )

    def _cancel(self, task: TaskRecord) -> None:
        if (
            self.session.task_control_registry.task(task.task_id).lifecycle
            is TaskLifecycle.CANCEL_REQUESTED
        ):
            raise _Cancelled

    @verified_model_read_scope()
    def execute_stage(
        self, *, task: TaskRecord, execution: TaskExecution, work_item: WorkItemDefinition
    ) -> StageExecutionResult:
        """Execute or reopen one exact advancement stage under verified lifecycle admission.

        Args:
            task: Exact admitted advancement task.
            execution: Execution record supplied by task control.
            work_item: Declared advancement stage.

        Returns:
            READY with exact durable products, CANCELLED on cancellation or BLOCKED with typed
            refusal code.
        """
        plan, stage = self._plan_of(task), work_item.stage_id
        try:
            with verified_lifecycle_admissions():
                self._cancel(task)
                value = self._step(plan, stage)
                if value is None:
                    value = self._execute(plan, stage, task, execution)
            return StageExecutionResult(StageDisposition.READY, evidence=self._evidence(value))
        except _Cancelled:
            return StageExecutionResult(StageDisposition.CANCELLED)
        except _DataStopped as stopped:
            return stopped.result
        except DataError as error:
            if stage != STAGES[5] or error.failure.code != "data.snapshot_incomplete":
                raise
            recovery = (
                "Refresh that market's settlement calendar, then resume from the last kept book."
            )
            return StageExecutionResult(
                StageDisposition.BLOCKED,
                failure_code=error.failure.code,
                failure_cause=StageFailureCause.from_facts(
                    {
                        "exception_type": type(error).__name__,
                        "step": stage,
                        "detail": f"{error.failure.message} {recovery}",
                    }
                ),
            )
        except ValueError as error:
            return StageExecutionResult(
                StageDisposition.BLOCKED, failure_code=failure_code_from(error)
            )

    def _execute(
        self,
        plan: DecisionAdvancementPlan,
        stage: str,
        task: TaskRecord,
        execution: TaskExecution,
    ) -> DecisionAdvancementStep:
        if stage == STAGES[0]:
            self._fresh(plan)
            result = self.data.execute_step(plan.data_plan, DATA_STAGES[0], cancelled=lambda: False)
            if result.disposition is not StageDisposition.READY:
                raise _blocked_by(result)
            self.data.verify_step(plan.data_plan, DATA_STAGES[0], result.evidence)
            return self._commit(plan, stage, (), plan.data_plan.content_hash)
        if stage == STAGES[1]:
            if self.data.historical_inputs_cover(plan.data_plan) and not self.data.workbook_pending(
                plan.data_plan
            ):
                if (
                    read_workspace_inputs(self.session.workspace, plan.data_plan.binding)
                    != plan.data_plan.before
                ):
                    raise ValueError("research_update.source_changed_before_readback")
                return self._commit(
                    plan,
                    stage,
                    (plan.data_plan.before.content_hash,),
                    score_source_identity(plan.data_plan.before),
                )
            registry = self.session.task_control_registry
            for s in DATA_STAGES[1:]:
                result = self.data.execute_step(
                    plan.data_plan,
                    s,
                    decision_task=task.task_id,
                    cancelled=lambda: (
                        registry.task(task.task_id).lifecycle is TaskLifecycle.CANCEL_REQUESTED
                    ),
                )
                if result.disposition is StageDisposition.CANCELLED:
                    raise _Cancelled
                if result.disposition is StageDisposition.DEFERRED:
                    # The provider asked to wait: the update defers with the data stage's own
                    # retry time, and its plan run again once due resumes it.
                    raise _DataStopped(result)
                if result.disposition is not StageDisposition.READY:
                    if result.failure_code == "workspace_data_update.source_access_not_admitted":
                        raise ValueError(
                            "research_update.input_source_access_not_admitted:"
                            + plan.target.isoformat()
                            + ","
                            + ",".join(self.data.network_work(plan.data_plan))
                        )
                    raise _blocked_by(result)
                self.data.verify_step(plan.data_plan, s, result.evidence)
            completed = self.data._receipt(plan.data_plan.content_hash)
            if completed is not None:
                moved = self._moves(plan)
                move = self._own_move(plan, task, completed=completed, moved=moved)
                if move is not None:
                    self._record_move(plan, len(moved), move)
            return self._commit(
                plan,
                stage,
                (str(result.evidence[0].content_hash),),
                workspace_score_source_identity(
                    self.session.workspace, of=MARKETS.get(plan.data_plan.binding.market_profile_id)
                ),
            )
        source = self._need(plan, STAGES[1]).source_hash
        if stage == STAGES[2]:
            self._fresh(plan)
            # The stage's one whole read: every later check rechecks its recorded revisions.
            running = self.updates.running(plan.package_id)
            venue = running_venue(running)
            carried = workspace_input_status(self.session.workspace, of=venue)
            if carried.source_identity != source:
                raise ValueError("research_update.source_changed_before_seal")
            market = MarketDataRepository(self.session.workspace)
            manifest = market.current_quality_filtered_research_manifest(
                market_profile_id="us-current-index-research" if venue is None else venue.id
            )
            assert manifest is not None
            covered = market.manifest_raw_range(manifest)
            assert covered is not None
            first_input = running.initial_book.schedule.formation_session
            if isinstance(running, PortfolioDecisionCheckpoint) and any(
                running.calibrates(i) for i in range(len(running.recipe.components))
            ):
                seed, _, _, _ = load_observations(
                    self.calibration.store, self.calibration._binding(plan.package_id).seed_hash
                )
                first_input = seed.formation_sessions[0]
            calendar = tuple(
                p.formation_session
                for p in planned_local_qa_schedule(covered[0], first_input, of=venue)
            )
            if first_input not in calendar:
                raise ValueError("research_update.calibration_seed_history_unavailable")
            warm_start = calendar[max(0, calendar.index(first_input) - 20)]
            # Tradability uses twenty prior sessions; models retain their captured history.
            market_start = min(warm_start, running.initial_book.schedule.formation_session)
            observed_at = self.clock()
            known_us = (
                None
                if plan.file_hash is None
                else self._files().known_us(running, source, plan.target)
            )
            with span("materialize", "market_snapshot"):
                snapshot = read_local_qa_market_snapshot(
                    store=market,
                    start=market_start,
                    through=plan.target,
                    listing_ids=running.ordered_listing_ids,
                    observed_at=observed_at,
                    retained_listing_ids=running.ordered_listing_ids,
                    of=venue,
                )
            if not set(plan.decision_sessions) <= {v.session_date for v in snapshot.bars}:
                raise ValueError("research_update.session_observations_missing")
            previous = self._parent(plan)
            # Verify the as-issued valuation bridge before prediction. Revised
            # inputs still feed new research; old proposals consume their own seal.
            with span("verify", "valuation_bridge"):
                self.updates.verify_continued_market(snapshot, previous)
            with span("write", "market_inputs"):
                self._save("market-inputs", snapshot)
            products = [snapshot.content_hash]
            effective_authorities = {}
            # A file's day binds no model, so no model's owner is asked for one.
            authorities = self.scoring.authorities(plan.bindings) if plan.bindings else ()
            with span("read", "historical_scores"):
                prior_scores = tuple(
                    self.scoring.store.load_frozen_component_score(h)
                    for h in plan.history_score_hashes
                )
            for index, current_authority in enumerate(authorities):
                historical = [
                    s
                    for s in prior_scores
                    if recipe_hashes_match(
                        s.component_recipe_hash, current_authority.authority.model_set.recipe_hash
                    )
                ]
                if not historical:
                    continue
                prior_score = max(historical, key=lambda s: s.formation_session)
                effective_authorities[index] = prior_score.inference_authority_hash
            pending = {
                index: tuple(
                    day
                    for component, day in plan.requests
                    if component == index
                    and self._step(
                        plan,
                        "features_"
                        + (f"{index}_" if plan.score_bindings else "")
                        + day.isoformat(),
                    )
                    is None
                )
                for index in range(len(plan.bindings))
            }
            through = {
                index: max(days)
                for index, days in pending.items()
                if days and plan.bindings[index].source_kind == "WORKSPACE_DATA_FEATURE"
            }
            remaining = set(through)
            prepared_inputs: dict[int, PreparedWorkspaceComponentInputs | None] = {}
            # Each slot read once, before the first preparation: its load takes this read, and
            # its key counts the history's readers, so a history held for several components goes
            # when the last of them finishes.
            frontiers = {
                index: self.scoring.history_frontier(plan.bindings[index]) for index in through
            }
            backings = StepBackings(
                {index: None if read is None else read.key for index, read in frontiers.items()}
            )
            without_rebases: set[int] = set()
            sealed: list[tuple[int, Any]] = []
            checked = False  # a full source check after every source read of this stage
            try:
                for index, day in plan.requests:
                    self._cancel(task)
                    score_plan = self._score_plan(plan, day, source, index)
                    self._save("score-programs", score_plan, "plan_hash")
                    key = (
                        "features_" + (f"{index}_" if plan.score_bindings else "") + day.isoformat()
                    )
                    held = self._step(plan, key)
                    if held is None:
                        binding = plan.bindings[index]
                        if index in remaining:
                            with span("materialize", "score_inputs"):
                                component_capture = self.scoring.prepare_inputs(
                                    binding,
                                    through=through[index],
                                    expected_source_hash=source,
                                    captured_authority_hash=effective_authorities.get(index),
                                    observed_at=observed_at,
                                    decoded_backings=backings.decoded,
                                    prepared_backings=backings.prepared,
                                    inputs=carried,
                                    history_frontier=frontiers.pop(index),
                                )
                            prepared_inputs[index] = component_capture
                            if component_capture is not None and not component_capture.rebases:
                                without_rebases.add(index)
                            del component_capture
                            remaining.remove(index)
                            if not remaining:
                                backings.clear()
                        with span("features", "score_features"):
                            result = self.scoring.execute_step(
                                score_plan,
                                SCORE_STAGES[1],
                                lambda _: "",
                                captured_authority_hash=effective_authorities.get(index),
                                prepared_inputs=prepared_inputs.get(index),
                            )
                        if day == through.get(index):
                            del prepared_inputs[index]
                            backings.finished(index)
                        evidence = (score_plan.plan_hash, str(result.evidence[0].content_hash))
                        # The whole source, the Panel's files with it, before the receipt publishes.
                        carried = carried.recheck()
                        if carried.source_identity != source:
                            raise ValueError("research_update.source_changed_during_seal")
                        checked = True
                        held = self._commit(plan, key, evidence, source)
                    plans, preparations = carried_by(self._verified, execution, lambda: ({}, {}))
                    with span("verify", "score_features"):
                        self._verify_features(
                            held,
                            verified_feature_plans=plans,
                            verified_feature_preparations=preparations,
                        )
                    feature_preparation = preparations[held.products[1]]
                    effective_authorities[index] = feature_preparation.inference_authority_hash
                    sealed.append((index, feature_preparation))
                    products.append(held.content_hash)
            finally:
                backings.clear()
                prepared_inputs.clear()
            self._record_kept(task, plan, sealed, without_rebases)
            if not checked and carried.recheck().source_identity != source:
                raise ValueError("research_update.source_changed_during_seal")
            return self._commit(plan, stage, tuple(products), source, known_us=known_us)
        captured = self._need(plan, STAGES[2])
        if stage == STAGES[3]:
            products = []
            for identity in captured.products[1:]:
                self._cancel(task)
                features = self._load("decision-stages", identity, DecisionAdvancementStep)
                plans, preparations = carried_by(self._verified, execution, lambda: ({}, {}))
                with span("verify", "score_features"):
                    sp = self._verify_features(
                        features,
                        verified_feature_plans=plans,
                        verified_feature_preparations=preparations,
                    )
                with span("predict", "scores"):
                    result = self.scoring.execute_step(
                        sp, SCORE_STAGES[2], {SCORE_STAGES[1]: features.products[1]}.__getitem__
                    )
                with span("verify", "scores"):
                    self.scoring.verify_step(sp, SCORE_STAGES[2], result.evidence)
                products.append(str(result.evidence[0].content_hash))
            return self._commit(plan, stage, tuple(products), source)
        market_snapshot = self._load("market-inputs", captured.products[0], LocalQAMarketSnapshot)
        if stage == STAGES[4]:
            market_rows: PreparedLocalQASnapshotRows | None = None
            checkpoint = self.updates.store.load_decision_checkpoint(self._input(plan))
            scores = {}
            for h in (*plan.history_score_hashes, *self._need(plan, STAGES[3]).products):
                value = self.scoring.store.load_frozen_component_score(h)
                scores[value.component_recipe_hash, value.formation_session] = value
            products = []
            for day in plan.decision_sessions:
                children = []
                for index, recipe_hash in enumerate(checkpoint.model_recipe_hashes):
                    self._cancel(task)
                    calibrates = checkpoint.calibrates(index)
                    score = scores[recipe_hash, day]
                    key = (
                        ("calibration_" if calibrates else "ew_")
                        + (f"{index}_" if plan.score_bindings else "")
                        + day.isoformat()
                    )
                    held = self._step(plan, key)
                    if held is None and calibrates:
                        if market_rows is None:
                            with span("materialize", "calibration_rows"):
                                # Taken as the ledger's identity-checked read gives it (the
                                # Task's held snapshot), with no second JSON pass over it.
                                market_rows = PreparedLocalQASnapshotRows.from_source(
                                    self.ledger.load_decision_observation,
                                    market_snapshot.content_hash,
                                    artifact_root=self.session.workspace / "artifacts",
                                    capacity=lambda size: require_storage_capacity(
                                        self.session.workspace, additional_bytes=size
                                    ),
                                )
                        cp = CalibrationPlan.create(
                            workspace_manifest_hash=self._owner_fields(CALIBRATION_PLAN_FIELDS),
                            binding=self.calibration._binding(plan.package_id),
                            score_snapshot_hash=score.snapshot_hash,
                            history_score_hashes=tuple(
                                v.snapshot_hash
                                for (r, d), v in sorted(scores.items())
                                if r == recipe_hash and d <= day
                            ),
                            source_hash=source,
                            implementation_hash=plan.calibration_implementation_hash,
                        )
                        self._save("calibration-programs", cp, "plan_hash")
                        with (
                            self.session.mutation_gate.hold(),
                            span("compute", "calibration_observations"),
                        ):
                            obs = self.calibration.execute_step(
                                cp, CALIBRATION_STAGES[1], lambda _: "", captured=market_rows
                            )
                        obs_hash = str(obs.evidence[0].content_hash)
                        with span("compute", "calibration"):
                            result = self.calibration.execute_step(
                                cp,
                                CALIBRATION_STAGES[2],
                                {CALIBRATION_STAGES[1]: obs_hash}.__getitem__,
                            )
                        held = self._commit(
                            plan,
                            key,
                            (cp.plan_hash, obs_hash, str(result.evidence[0].content_hash)),
                            source,
                        )
                    elif held is None:
                        with span("compute", "ew_input"):
                            value = self._ew_input(checkpoint, score, market_snapshot, source)
                        self.calibration.store.publish(
                            category="prepared-component-inputs",
                            value=value,
                            identity_field="content_hash",
                        )
                        held = self._commit(
                            plan,
                            key,
                            (
                                score.snapshot_hash,
                                value.content_hash,
                                market_snapshot.content_hash,
                                checkpoint.content_hash,
                            ),
                            source,
                        )
                    with span("verify", "component_input"):
                        self._verify_input(held)
                    children.append(held.content_hash)
                if checkpoint.selected_book is not None:
                    original = self._load("decision-stages", children[0], DecisionAdvancementStep)
                    base = self._verify_input(original)
                    if self.selected_sizing is None or not isinstance(
                        base, PreparedPortfolioComponentInput
                    ):
                        raise ValueError("research_update.selected_input_invalid")
                    key = "selected_input_" + day.isoformat()
                    step = self._step(plan, key)
                    if step is None:
                        selected = self.selected_sizing.prepare(
                            checkpoint, base, check_cancelled=lambda: self._cancel(task)
                        )
                        self.calibration.store.publish(
                            category="prepared-component-inputs",
                            value=selected,
                            identity_field="content_hash",
                        )
                        step = self._commit(
                            plan,
                            key,
                            (original.content_hash, selected.content_hash, checkpoint.content_hash),
                            source,
                        )
                    products.append(step.content_hash)
                elif len(children) == 1:
                    products.append(children[0])
                else:
                    parts = tuple(
                        self._verify_input(
                            self._load("decision-stages", h, DecisionAdvancementStep)
                        )
                        for h in children
                    )
                    if any(not isinstance(part, PreparedPortfolioComponentInput) for part in parts):
                        raise ValueError("research_update.nested_book_input_invalid")
                    value = PreparedPortfolioBookInput.create(
                        component_ids=checkpoint.package.component_ids, components=parts
                    )
                    self.calibration.store.publish(
                        category="prepared-book-inputs", value=value, identity_field="content_hash"
                    )
                    step = self._commit(
                        plan,
                        "book_input_" + day.isoformat(),
                        (*children, value.content_hash),
                        source,
                    )
                    products.append(step.content_hash)
            return self._commit(plan, stage, tuple(products), source)
        if stage == STAGES[5]:
            running = self.updates.store.load_running_book(self._input(plan))
            previous = self._parent(plan)
            history = self.updates.history(plan.checkpoint_hash)
            products = []
            day_input, open_book = self._day_inputs(plan, running, source)
            sector_exclusions = self._sector_exclusions(plan, task)
            days = list(plan.decision_sessions)
            if not days or days[-1] < plan.target:
                days.append(plan.target)
            for day in days:
                self._cancel(task)
                key = "book_" + day.isoformat()
                held = self._step(plan, key)
                if held is None:
                    candidate_key = canonical_hash([plan.content_hash, day])
                    orphan = self.index.open(_DECISION_CANDIDATES, candidate_key)
                    if orphan is not None:
                        held = self._commit(plan, key, (orphan.content_hash,), source)
                if held is None:
                    excluded = (
                        sector_exclusions
                        if day == plan.data_plan.request.target_market_session
                        else {}
                    )
                    do_not_trade = frozenset(excluded)
                    raw = local_qa_prefix(
                        market_snapshot,
                        through=day,
                        start=running.initial_book.schedule.formation_session,
                    )
                    self.updates.store.publish_decision_observations(raw)
                    prefix = self.updates.continued_market(raw, previous)
                    self.updates.store.publish_decision_observations(prefix)
                    with span("compute", "advance_state"):
                        line = line_at_close(
                            checkpoint=running,
                            previous=previous,
                            observed=prefix,
                            previous_checkpoint=self.updates.prior_checkpoint(previous, running),
                            open_selected_book=open_book,
                            do_not_trade=do_not_trade,
                        )
                    prepared = day_input(day, previous, line, prefix)
                    dp = PortfolioUpdatePlan.create(
                        strategy_package_id=plan.package_id,
                        workspace_manifest_hash=self._owner_fields(DECISION_PLAN_FIELDS),
                        catalog_hash=plan.catalog_hash,
                        checkpoint_hash=running.content_hash,
                        parent_hash=None if previous is None else previous.content_hash,
                        prepared_input_hash=None if prepared is None else prepared.content_hash,
                        requested_input_hash=None if prepared is None else prepared.content_hash,
                        observed_through=day,
                        source_hash=source,
                        market_hash=prefix.content_hash,
                        raw_market_hash=raw.content_hash if raw != prefix else None,
                        prior_market_hash=None
                        if previous is None
                        else previous.source_snapshot_hash,
                        prior_raw_market_hash=None
                        if previous is None
                        else self.updates.raw_basis(previous).content_hash,
                        implementation_hash=plan.decision_implementation_hash,
                    )
                    self.updates.store.content.publish_model(
                        category="decision-plans", value=dp, identity_field="plan_hash"
                    )
                    with span("compute", "advance_state"):
                        value = advance_decision_state(
                            checkpoint=running,
                            previous=previous,
                            prepared=prepared,
                            observed=prefix,
                            plan_hash=dp.plan_hash,
                            published_at=self.clock(),
                            line=line,
                            do_not_trade=do_not_trade,
                            rules=day_rules(
                                MarketDataRepository(self.session.workspace),
                                Bound(plan.limits, plan.opened_again),
                                running,
                                history,
                                line,
                                day,
                            ),
                            open_selected_book=open_book,
                            revised_source_hash=raw.content_hash if raw != prefix else None,
                            source_revision=self.updates.revision_impact(
                                raw, previous, continued=prefix
                            ),
                            provisional_session=provisional_session(
                                MarketDataRepository(self.session.workspace), raw
                            ),
                        )
                    with span("write", "decision_html"):
                        html, _ = self.updates.store.publish_html(
                            render_decision_update(
                                running,
                                (value,),
                                stands=old_answer(running, chain((value,), reversed(history))),
                                sector_exclusions=excluded,
                            )
                        )
                    value = PortfolioUpdatePublication.create(
                        **{
                            **{
                                k: getattr(value, k)
                                for k in type(value).model_fields
                                if k != "content_hash"
                            },
                            "html_hash": html,
                        }
                    )
                    # Timestamped value is committed under the request before it
                    # becomes reachable from the public Portfolio parent.
                    self.index.commit(_DECISION_CANDIDATES, candidate_key, value)
                    held = self._commit(plan, key, (value.content_hash,), source)
                value = self._load(
                    "decision-candidates", held.products[0], PortfolioUpdatePublication
                )
                if value.parent_hash != (None if previous is None else previous.content_hash):
                    raise ValueError("research_update.branch_parent_invalid")
                previous = value
                history = (*history, value)
                products.append(value.content_hash)
            return self._commit(plan, stage, tuple(products), source)
        if stage == STAGES[6]:
            branch = self._branch(plan)
            # Tail links are unreachable until the original parent's first link
            # commits; interruption cannot expose half of the catch-up branch.
            for value in reversed(branch):
                self.updates.store.publish_decision_update(value)
            record_forward_days(opened_log(), branch)
            if plan.file_hash is not None:  # its past is its judge's scorecard, no study's report
                return self._commit(plan, stage, tuple(v.content_hash for v in branch), source)
            from alphalattice.control.product_host.composition.rolling_portfolio_report import (
                publish_rolling_report_heads,
            )

            checkpoint = self.updates.store.load_decision_checkpoint(self._input(plan))
            with span("write", "rolling_report"):
                publish_rolling_report_heads(
                    application=self.updates.application,
                    checkpoint=checkpoint,
                    publications=self.updates.history(plan.checkpoint_hash),
                )
            return self._commit(plan, stage, tuple(v.content_hash for v in branch), source)
        raise ValueError("research_update.stage_unknown")

    def _sector_exclusions(self, plan: DecisionAdvancementPlan, task: TaskRecord) -> dict[str, str]:
        """Read the dated admission of the Sector reduction this update's data stage committed."""
        products = self._need(plan, STAGES[1]).products
        if products == (plan.data_plan.before.content_hash,):
            return {}
        receipt = self.data._receipt(plan.data_plan.content_hash)
        if receipt is None or products != (receipt.content_hash,):
            raise ValueError("research_update.input_readback_evidence_invalid")
        bound = next(
            (
                bind
                for bind in reversed(self.data._registry().working_binds(receipt.cycle_id))
                if bind.owner_task == str(task.task_id)
                and bind.authority == "sector_partial_exclusion"
            ),
            None,
        )
        if bound is None:
            return {}
        market = MarketDataRepository(self.session.workspace)
        excluded: dict[str, str] = read_sector_exclusions(
            market,
            result_revision=bound.manifest_revision,
            session=receipt.target_session,
            recorded_at=bound.recorded_at.replace(tzinfo=UTC),
        )
        if bound.manifest_revision == receipt.after.manifest_revision:
            return excluded
        final = market.load_universe_manifest_revision(receipt.after.manifest_revision)
        admitted = {item.listing_id for item in final.listings}
        return {listing: name for listing, name in excluded.items() if listing not in admitted}

    def _day_inputs(
        self, plan: DecisionAdvancementPlan, running: RunningBook, source: str
    ) -> tuple[
        Callable[
            [date, PortfolioUpdatePublication | None, LineAtClose, LocalQAMarketSnapshot],
            DayInput | None,
        ],
        ForwardBookProvider | None,
    ]:
        """What each session's book is decided from, and what opens it: a model's sealed scores,
        or a file asked in turn, since what it answers starts from what the day before left."""
        if plan.file_hash is not None:

            def asked(
                day: date,
                previous: PortfolioUpdatePublication | None,
                line: LineAtClose,
                observed: LocalQAMarketSnapshot,
            ) -> DayInput | None:
                if day not in plan.decision_sessions:
                    return None
                return self._asked(plan, running, previous, line, observed, source)

            return asked, self._files().open_book
        inputs = [
            self._verify_input(self._load("decision-stages", h, DecisionAdvancementStep))
            for h in self._need(plan, STAGES[4]).products
        ]
        sealed = {v.formation_session: v for v in inputs}
        return (
            lambda day, *_: sealed.get(day),
            self.selected_sizing.open_book if self.selected_sizing else None,
        )

    def _asked(
        self,
        plan: DecisionAdvancementPlan,
        running: RunningBook,
        previous: PortfolioUpdatePublication | None,
        line: LineAtClose,
        observed: LocalQAMarketSnapshot,
        source: str,
    ) -> FileDayAnswer:
        """The file's answer for the session `observed` ends with: the one sealed for it, else
        asked now and sealed before anything is decided from it."""
        key = "asked_" + observed.through.isoformat()
        held = self._step(plan, key)
        if held is None:
            known_us = self._need(plan, STAGES[2]).known_us
            assert known_us is not None  # `_verify_products` holds a file's sealed inputs to it
            with span("compute", "file_day"):
                before = None if previous is None else previous.pending_proposal
                last = None if before is None else before.input
                factors = plan.data_plan.binding.feature_catalog_hash
                answer = self._files().ask(
                    *(running, line, observed),
                    known_us=known_us,
                    source=source,
                    factors=factors,
                    last=last,
                )
            self._save("file-days", answer)
            held = self._commit(plan, key, (answer.content_hash,), source)
        return self._load("file-days", held.products[0], FileDayAnswer)

    def _bound_fields(
        self, captured: DecisionAdvancementPlan | None = None, *, of: Market | None = None
    ) -> str:
        """The manifest fields this update's plan binds (`PLAN_FIELDS`), as it seals them and as
        `_require` and a reuse compare them.

        Once its inputs are `captured`, a file's update reads the data update's binding from its
        own plan: a factor turned on or off since is the next update's, and does not refuse it.
        """
        if of is not None:
            return self._owner_fields(
                tuple(field for field in PLAN_FIELDS if field != "data_update")
            )
        if captured is None or captured.file_hash is None:
            return self._owner_fields(PLAN_FIELDS)
        begun = self.updates.manifest.with_bindings(data_update=captured.data_plan.binding)
        return manifest_fields_hash(begun, PLAN_FIELDS)

    def _owner_fields(self, fields: tuple[str, ...]) -> str:
        """The manifest fields a stage's owner binds, as that owner binds them.

        Each owner seals its plan with the fields it reads (OW10), not the whole manifest; the
        update verified its own fields, which hold every stage owner's, against its plan before
        the stage (`_require`), so these are the planned fields.
        """
        return manifest_fields_hash(self.updates.manifest, fields)

    def _score_plan(
        self,
        plan: DecisionAdvancementPlan,
        day: date,
        source: str,
        binding_index: int = 0,
        *,
        fields: str | None = None,
    ) -> StrategyScorePlan:
        return StrategyScorePlan.create(
            workspace_id=self.updates.manifest.workspace_id,
            workspace_manifest_hash=fields or self._owner_fields(SCORE_PLAN_FIELDS),
            binding=plan.bindings[binding_index],
            formation_session=day,
            source_identity_hash=source,
            implementation_hash=plan.score_implementation_hash,
        )

    def _verify_features(
        self,
        step: DecisionAdvancementStep,
        *,
        verified_feature_plans: dict[tuple[str, str, tuple[str, ...]], StrategyScorePlan]
        | None = None,
        verified_feature_preparations: dict[str, FrozenFeaturePreparation] | None = None,
    ) -> StrategyScorePlan:
        return self._verify_feature_group(
            (step,),
            verified_feature_plans=verified_feature_plans,
            verified_feature_preparations=verified_feature_preparations,
        )[0]

    def _verify_feature_group(
        self,
        steps: tuple[DecisionAdvancementStep, ...],
        *,
        verified_feature_plans: dict[tuple[str, str, tuple[str, ...]], StrategyScorePlan] | None,
        verified_feature_preparations: dict[str, FrozenFeaturePreparation] | None,
    ) -> tuple[StrategyScorePlan, ...]:
        opened = verified_feature_plans if verified_feature_plans is not None else {}
        keys = tuple((step.plan_hash, step.content_hash, step.products) for step in steps)
        missing = {}
        requests = []
        for key, step in zip(keys, steps, strict=True):
            if key in opened or key in missing:
                continue
            plan = self._load("score-programs", step.products[0], StrategyScorePlan, "plan_hash")
            missing[key] = plan
            requests.append((plan, self.scoring._evidence(SCORE_STAGES[1], step.products[1])))
        preparations = self.scoring.verify_feature_steps(tuple(requests)) if requests else ()
        if verified_feature_preparations is not None:
            verified_feature_preparations.update((p.preparation_hash, p) for p in preparations)
        opened.update(missing)
        return tuple(opened[key] for key in keys)

    def _ew_input(
        self,
        checkpoint: PortfolioDecisionCheckpoint,
        score: FrozenComponentScoreSnapshot,
        snapshot: LocalQAMarketSnapshot,
        source_hash: str,
    ) -> PreparedPortfolioComponentInput:
        matching = [
            index
            for index, value in enumerate(checkpoint.model_recipe_hashes)
            if recipe_hashes_match(score.component_recipe_hash, value)
        ]
        if len(matching) != 1 or score.strategy_package_hash != checkpoint.package.package_hash:
            raise ValueError("research_update.score_component_invalid")
        component = checkpoint.recipe.components[matching[0]]
        if checkpoint.calibrates(matching[0]):
            raise ValueError("research_update.calibration_required")
        day = score.formation_session
        history = tuple(
            p.formation_session for p in snapshot.schedule if p.formation_session <= day
        )[-20:]
        bars = {
            (bar.session_date, bar.listing_id): bar
            for bar in snapshot.bars
            if bar.session_date <= day
        }
        eligible: BoolArray = np.asarray(
            [
                decision_eligible_at_close(
                    listing_id=name, formation_session=day, history=history, bars=bars
                )
                for name in score.ordered_listing_ids
            ],
            dtype=np.bool_,
        )
        return compile_ew_component_input(
            request_hash=canonical_hash(
                [source_hash, score.snapshot_hash, checkpoint.content_hash]
            ),
            score=score,
            current_eligible=eligible,
            outsider_sentinel=component.outsider_sentinel,
        )

    def _verify_input(
        self, step: DecisionAdvancementStep
    ) -> PreparedPortfolioComponentInput | PreparedPortfolioBookInput:
        if step.step.startswith("selected_input_"):
            original, input_hash, checkpoint_hash = step.products
            base = self._verify_input(
                self._load("decision-stages", original, DecisionAdvancementStep)
            )
            value = self.calibration.store.load(
                category="prepared-component-inputs",
                content_hash=input_hash,
                model=PreparedPortfolioComponentInput,
                identity_field="content_hash",
            )
            checkpoint = self.updates.store.load_decision_checkpoint(checkpoint_hash)
            sizing, selected = value.forward_sizing, checkpoint.selected_book
            if (
                not isinstance(base, PreparedPortfolioComponentInput)
                or sizing is None
                or selected is None
                or (
                    sizing.risk is not None
                    and sizing.risk.historical_surface_hash != selected.risk_surface_hash
                )
                or value != base.with_forward_sizing(sizing)
            ):
                raise ValueError("research_update.selected_input_evidence_invalid")
            return value
        if step.step.startswith("ew_"):
            if len(step.products) != 4:
                raise ValueError("research_update.ew_evidence_invalid")
            score = self.scoring.store.load_frozen_component_score(step.products[0])
            value = self.calibration.store.load(
                category="prepared-component-inputs",
                content_hash=step.products[1],
                model=PreparedPortfolioComponentInput,
                identity_field="content_hash",
            )
            snapshot = self._load("market-inputs", step.products[2], LocalQAMarketSnapshot)
            checkpoint = self.updates.store.load_decision_checkpoint(step.products[3])
            if value != self._ew_input(checkpoint, score, snapshot, step.source_hash):
                raise ValueError("research_update.ew_evidence_invalid")
            return value
        if step.step.startswith("book_input_"):
            value = self.calibration.store.load(
                category="prepared-book-inputs",
                content_hash=step.products[-1],
                model=PreparedPortfolioBookInput,
                identity_field="content_hash",
            )
            parts = tuple(
                self._verify_input(self._load("decision-stages", h, DecisionAdvancementStep))
                for h in step.products[:-1]
            )
            if value.components != parts:
                raise ValueError("research_update.book_input_evidence_invalid")
            return value
        plan = self._load("calibration-programs", step.products[0], CalibrationPlan, "plan_hash")
        observation, _, _, _ = load_observations(self.calibration.store, step.products[1])
        if (
            observation.source_hashes[:2] != (plan.binding.seed_hash, plan.source_hash)
            or observation.score_snapshot_hashes != plan.history_score_hashes
        ):
            raise ValueError("research_update.calibration_evidence_invalid")
        return self.calibration.read_input(plan, step.products[1], step.products[2])

    def _legacy_daily_publication(self, task: TaskRecord) -> ScoreStagePublication | None:
        if task.task_kind != ADVANCEMENT_TASK_KIND or task.input.input_schema_id != SCHEMA:
            return None
        stages = self.session.task_control_registry.work_items(task.task_id)
        if not any(
            stage.stage_id == STAGES[3] and stage.lifecycle is WorkItemLifecycle.VERIFIED
            for stage in stages
        ):
            return None
        plan = self._plan_of(task, current=False)
        step = self._need(plan, STAGES[3])
        return ScoreStagePublication(task.task_id, STAGES[3], step.content_hash, step.products)

    def _completed_scores(
        self,
        publications: tuple[tuple[TaskRecord, tuple[str, ...]], ...],
        opened: Mapping[str, FrozenComponentScoreSnapshot],
    ) -> tuple[FrozenComponentScoreSnapshot, ...]:
        """Verify the matched Daily receipts and keep one proof per planning request."""
        key = (
            "daily-completed-scores",
            str(self.scoring.store.root),
            tuple((task.task_id, identities) for task, identities in publications),
        )

        def read() -> tuple[FrozenComponentScoreSnapshot, ...]:
            completed: list[
                tuple[DecisionAdvancementPlan, tuple[FrozenComponentScoreSnapshot, ...]]
            ] = []
            with span("verify", "completed_scores"):
                for task, identities in publications:
                    plan = self._plan_of(task, current=False)
                    self._verify_task_evidence(task, plan)
                    if not set(identities) <= set(self._need(plan, STAGES[3]).products):
                        raise ValueError("research_update.task_evidence_invalid")
                    scores = tuple(
                        opened.get(digest) or self.scoring.store.load_frozen_component_score(digest)
                        for digest in identities
                    )
                    completed.append((plan, scores))
                # Re-prove the latest chain. Each older score keeps its own seal.
                for index in latest_per_recipe(tuple(scores for _plan, scores in completed)):
                    plan, scores = completed[index]
                    self._verify_products(
                        plan, STAGES[3], opened_scores={v.snapshot_hash: v for v in scores}
                    )
            return tuple(score for _plan, scores in completed for score in scores)

        def retained_bytes(value: object) -> int:
            size = getsizeof(value)
            if isinstance(value, FrozenComponentScoreSnapshot):
                fields = vars(value)
                return size + getsizeof(fields) + sum(map(retained_bytes, fields.values()))
            if isinstance(value, tuple):
                return size + sum(map(retained_bytes, value))
            return size

        return verified_request_value(
            key, read, nbytes=lambda scores: retained_bytes((key, scores)), _request_only=True
        )

    def _completed_input(
        self, content_hash: str
    ) -> tuple[str, PreparedPortfolioComponentInput | PreparedPortfolioBookInput] | None:
        for task in self.session.task_control_registry.tasks():
            if task.input.input_schema_id == SCHEMA and task.lifecycle is TaskLifecycle.SUCCEEDED:
                plan = self._plan_of(task, current=False)
                if plan.file_hash is not None:  # its days prepare no model's input
                    continue
                for h in self._need(plan, STAGES[4]).products:
                    step = self._load("decision-stages", h, DecisionAdvancementStep)
                    value = self._verify_input(step)
                    if value.content_hash == content_hash:
                        self._verify_task_evidence(task, plan)
                        return step.source_hash, value
        return None

    def _historical_scores(
        self, package_id: str, component_recipe_hash: str
    ) -> dict[date, FrozenComponentScoreSnapshot]:
        package_hash = self.scoring.packages[package_id].package_hash
        return {
            v.formation_session: v
            for v in select_calibration_scores(
                self.scoring.published_scores(package_hash, (component_recipe_hash,)),
                package_hash=package_hash,
                component_recipe_hash=component_recipe_hash,
                issued=self.updates.issued_score_hashes(package_id, component_recipe_hash),
            )
        }

    def _branch(self, plan: DecisionAdvancementPlan) -> tuple[PortfolioUpdatePublication, ...]:
        branch = tuple(
            self._load("decision-candidates", h, PortfolioUpdatePublication)
            for h in self._need(plan, STAGES[5]).products
        )
        parent = plan.parent_hash
        prior = self._parent(plan)
        checkpoint = self.updates.store.load_running_book(self._input(plan))
        with self.updates.store.comparison_reads() as read:
            for value in branch:
                if (
                    value.parent_hash != parent
                    or value.checkpoint_hash != checkpoint.history_hash
                    or value.html_hash is None
                    or not self._is_asked(plan, value)
                ):
                    raise ValueError("research_update.branch_binding_invalid")
                dp = self.updates._load_plan(value.plan_hash)
                if (
                    dp.parent_hash != value.parent_hash
                    or dp.checkpoint_hash != checkpoint.content_hash
                    or dp.market_hash != value.source_snapshot_hash
                    or (
                        dp.raw_market_hash is not None
                        and dp.prior_market_hash
                        != (None if prior is None else prior.source_snapshot_hash)
                    )
                    or (
                        dp.prior_raw_market_hash is not None
                        and (
                            prior is None
                            or dp.prior_raw_market_hash
                            != self.updates.raw_basis(prior, read=read).content_hash
                        )
                    )
                ):
                    raise ValueError("research_update.branch_source_lineage_invalid")
                self.updates._observed(dp, read=read)
                self.updates.store.load_html(value.html_hash)
                parent = value.content_hash
                prior = value
        if not branch or branch[-1].observed_through != plan.target:
            raise ValueError("research_update.branch_incomplete")
        return branch

    def _is_asked(self, plan: DecisionAdvancementPlan, value: PortfolioUpdatePublication) -> bool:
        """Whether a file's day trades the answer this update sealed for it. A proposal carried
        from an earlier update was checked by that one, and a model's by its own stages."""
        proposal = value.pending_proposal
        if plan.file_hash is None or proposal is None:
            return True
        session = proposal.schedule.formation_session
        if session not in plan.decision_sessions:
            return True
        held = self._need(plan, "asked_" + session.isoformat())
        return held.products == (proposal.input.content_hash,)

    def _verify_products(
        self,
        plan: DecisionAdvancementPlan,
        stage: str,
        *,
        verified_branch: tuple[PortfolioUpdatePublication, ...] | None = None,
        opened_scores: Mapping[str, FrozenComponentScoreSnapshot] | None = None,
        verified_feature_plans: dict[tuple[str, str, tuple[str, ...]], StrategyScorePlan]
        | None = None,
        verified_feature_preparations: dict[str, FrozenFeaturePreparation] | None = None,
    ) -> tuple[PortfolioUpdatePublication, ...] | None:
        step = self._need(plan, stage)
        if stage == STAGES[0]:
            if step.products or step.source_hash != plan.data_plan.content_hash:
                raise ValueError("research_update.request_evidence_invalid")
        elif stage == STAGES[1]:
            if step.products == (plan.data_plan.before.content_hash,):
                if not self.data.historical_inputs_cover(
                    plan.data_plan
                ) or step.source_hash != score_source_identity(plan.data_plan.before):
                    raise ValueError("research_update.input_readback_evidence_invalid")
                return None
            evidence = (
                TaskEvidence(
                    evidence_kind="workspace_data_update.stage",
                    reference=f"playpen://workspace-data-update/{DATA_STAGES[-1]}/{step.products[0]}",
                    content_hash=step.products[0],
                ),
            )
            self.data.verify_step(plan.data_plan, DATA_STAGES[-1], evidence, require_current=False)
        elif stage == STAGES[2]:
            snapshot = self._load("market-inputs", step.products[0], LocalQAMarketSnapshot)
            if (
                snapshot.through != plan.target
                or len(step.products) != len(plan.requests) + 1
                or (step.known_us is None) != (plan.file_hash is None)
            ):
                raise ValueError("research_update.input_axis_invalid")
            feature_steps = tuple(
                self._load("decision-stages", h, DecisionAdvancementStep) for h in step.products[1:]
            )
            score_plans = self._verify_feature_group(
                feature_steps,
                verified_feature_plans=verified_feature_plans,
                verified_feature_preparations=verified_feature_preparations,
            )
            # Another strategy's start or stop moves the fields this update bound: a finished one
            # is then read by those it ran with, as its own sealed step holds them.
            stands = plan.workspace_manifest_hash == self._bound_fields(
                of=MARKETS.get(plan.data_plan.binding.market_profile_id)
            )
            for (index, day), v, sp in zip(plan.requests, feature_steps, score_plans, strict=True):
                fields = None if stands else sp.workspace_manifest_hash
                if (
                    sp != self._score_plan(plan, day, step.source_hash, index, fields=fields)
                    or v.plan_hash != plan.content_hash
                ):
                    raise ValueError("research_update.features_binding_invalid")
        elif stage == STAGES[3]:
            product_pairs = tuple(
                zip(step.products, self._need(plan, STAGES[2]).products[1:], strict=True)
            )
            if opened_scores is not None:
                product_pairs = tuple(pair for pair in product_pairs if pair[0] in opened_scores)
            feature_steps = tuple(
                self._load("decision-stages", feature_hash, DecisionAdvancementStep)
                for _, feature_hash in product_pairs
            )
            preparations = (
                verified_feature_preparations if verified_feature_preparations is not None else {}
            )
            score_plans = self._verify_feature_group(
                feature_steps,
                verified_feature_plans=verified_feature_plans,
                verified_feature_preparations=preparations,
            )
            for (h, _), v, sp in zip(product_pairs, feature_steps, score_plans, strict=True):
                score = self.scoring.verify_score_step(
                    sp,
                    SCORE_STAGES[2],
                    self.scoring._evidence(SCORE_STAGES[2], h),
                    opened=None if opened_scores is None else opened_scores[h],
                )
                preparation = preparations.get(v.products[1])
                if preparation is None:
                    preparation, _ = self.scoring.store.load_frozen_feature_preparation(
                        v.products[1]
                    )
                if (
                    score.observation_snapshot_hash != preparation.observation_snapshot_hash
                    or score.feature_values_hashes != preparation.feature_values_hashes
                ):
                    raise ValueError("research_update.score_input_mismatch")
        elif stage == STAGES[4]:
            for day, h in zip(plan.decision_sessions, step.products, strict=True):
                v = self._load("decision-stages", h, DecisionAdvancementStep)
                value = self._verify_input(v)
                if v.plan_hash != plan.content_hash or value.formation_session != day:
                    raise ValueError("research_update.input_binding_invalid")
        elif stage in STAGES[5:]:
            branch = verified_branch if verified_branch is not None else self._branch(plan)
            if stage == STAGES[6]:
                if step.products != tuple(v.content_hash for v in branch):
                    raise ValueError("research_update.publication_evidence_invalid")
                for value in branch:
                    if (
                        self.updates.store.decision_successor(
                            value.checkpoint_hash, value.parent_hash
                        )
                        != value
                    ):
                        raise ValueError("research_update.publication_missing")
            elif stage == STAGES[5]:
                return branch
        else:
            raise ValueError("research_update.stage_unknown")
        return None

    @verified_model_read_scope()
    def _record_kept(
        self,
        task: TaskRecord,
        plan: DecisionAdvancementPlan,
        sealed: Sequence[tuple[int, Any]],
        without_rebases: set[int],
    ) -> None:
        """Record on the update's Goal the observations its snapshots kept as stored, by the rule.

        Only a workspace snapshot whose inputs carried a rebase, or that an earlier run sealed,
        is read: an ordinary day reads nothing more.
        """
        rebased = [
            preparation
            for index, preparation in sealed
            if plan.bindings[index].source_kind == "WORKSPACE_DATA_FEATURE"
            and index not in without_rebases
        ]
        decide = self.data.data_rule(task.task_id) if rebased and self.data.data_rule else None
        if decide is None:
            return
        for preparation in rebased:
            decide.retained(
                self.scoring.store.load_frozen_observation_snapshot(
                    preparation.observation_snapshot_hash
                )
            )

    def verify_stage(
        self,
        *,
        task: TaskRecord,
        execution: TaskExecution,
        work_item: WorkItemDefinition,
        evidence: tuple[TaskEvidence, ...],
    ) -> tuple[TaskEvidence, ...]:
        """Verify durable stage products and require exact task evidence equality.

        Args:
            task: Exact admitted advancement task.
            execution: Execution record supplied by task control.
            work_item: Declared advancement stage.
            evidence: Proposed durable stage evidence.

        Returns:
            Original evidence after product verification.

        Raises:
            ValueError: Reopened products or exact declared evidence differ.
        """
        plan = self._plan_of(task)
        plans, preparations = carried_by(self._verified, execution, lambda: ({}, {}))
        with verified_lifecycle_admissions():
            self._verify_products(
                plan,
                work_item.stage_id,
                verified_feature_plans=plans,
                verified_feature_preparations=preparations,
            )
        step = self._need(plan, work_item.stage_id)
        if evidence != self._evidence(step):
            raise ValueError("research_update.task_evidence_invalid")
        if work_item.stage_id == "update_inputs":
            from ..maintenance.daily_health import (  # lazy: after verifying Daily inputs
                record_daily_health,
            )

            record_daily_health(
                self.session.task_control_registry,
                task,
                plan.target,
                self.clock(),
                self.session.workspace,
            )
        if work_item.stage_id == STAGES[3]:  # the last stage that reads a Feature step
            self.scoring.score_registrations.attach(
                ScoreStagePublication(task.task_id, STAGES[3], step.content_hash, step.products)
            )
            self._verified.pop(task.task_id, None)
        return evidence

    def _verify_task_evidence(self, task: TaskRecord, plan: DecisionAdvancementPlan) -> None:
        """Self-consistent replacement artifacts cannot replace what this Task verified."""
        states = {
            v.stage_id: v for v in self.session.task_control_registry.work_items(task.task_id)
        }
        for stage in plan.stages:
            state = states.get(stage)
            if (
                state is None
                or state.lifecycle.value != "VERIFIED"
                or state.evidence != self._evidence(self._need(plan, stage))
            ):
                raise ValueError("research_update.task_evidence_invalid")

    def reusable(self, plan: DecisionAdvancementPlan) -> UUID | None:
        """Verify succeeded exact-plan task evidence, all stage products and current score source.

        Args:
            plan: Exact prepared plan whose authority is required.

        Returns:
            Reusable succeeded task identity, or None.

        Raises:
            ValueError: Existing task/product evidence differs or changed source requires a new
                plan.
        """
        self._require(plan)
        for task in self.session.task_control_registry.tasks():
            if (
                task.input.input_schema_id == SCHEMA
                and task.lifecycle is TaskLifecycle.SUCCEEDED
                and self._plan_of(task, current=False) == plan
            ):
                self._verify_task_evidence(task, plan)
                for stage in plan.stages:
                    self._verify_products(plan, stage)
                break
        else:
            return None
        venue = MARKETS.get(plan.data_plan.binding.market_profile_id)
        if self._source_now(recheck=True, of=venue) != self._need(plan, STAGES[2]).source_hash:
            raise ValueError("research_update.source_changed_requires_new_plan")
        return cast(UUID, task.task_id)

    def published_day(self, task: TaskRecord, ending: UUID | None = None) -> dict[str, object]:
        """The Task and the publication of an update's own day, by its date (empty until it is
        published), with the request that reads those positions and no later day's: the one that
        ends a stopped day is the one its reader is led to, positions decided on it or not."""
        plan = self._plan_of(task, current=False)
        return self._published(
            _of_day(self.updates.history(plan.checkpoint_hash), plan.target), ending
        )

    def overtaken_positions(self, task: TaskRecord) -> dict[str, object]:
        """The published positions that answer a stopped update's original date."""
        if (
            task.input.input_schema_id != SCHEMA
            or task.failure_code != "research_update.parent_advanced"
        ):
            return {}
        plan = self._plan_of(task, current=False)
        published = self._published_positions(
            self.updates.history(plan.checkpoint_hash), plan.target
        )
        if published:
            return published
        words = str(worded("research_update.positions_date_passed"))
        return {"detail": words.replace("{subject}", plan.target.isoformat())}

    def _published_positions(
        self, history: tuple[PortfolioUpdatePublication, ...], target: date
    ) -> dict[str, object]:
        """The positions decided on an exact day, and their producer."""
        decided = tuple(v for v in reversed(history) if _formed_on(v) == target)
        return self._published(decided)

    def _published(
        self,
        values: tuple[PortfolioUpdatePublication, ...],
        ending: UUID | None = None,
    ) -> dict[str, object]:
        """The first of a day's publications a succeeded Task made, by its exact read, even when
        that Task published other days as well."""
        for value in values:
            proposal = value.pending_proposal
            task = self.publication_task(value.content_hash, ending)
            if task is not None:
                words = str(worded("research_update.positions_already_published"))
                return {
                    "detail": words.replace("{subject}", _formed_on(value).isoformat()),
                    "next_action": "READ_PUBLISHED_POSITIONS",
                    "publication_task_id": str(task),
                    "publication_hash": value.content_hash,
                    "next_requests": {
                        "positions": {
                            "operation": "EXPERIMENT_DELIVERY_EXPORT",
                            "update_task_id": str(task),
                            "update_publication_hash": value.content_hash,
                            "position_basis": "CONDITIONAL_ESTIMATE"
                            if proposal is not None
                            else "OBSERVED_RESEARCH_ENTRY",
                        },
                    },
                }
        return {}

    def publication_task(self, publication_hash: str, ending: UUID | None = None) -> UUID | None:
        """Find one succeeded advancement task that produced an exact publication.

        Args:
            publication_hash: Exact retained update publication identity.
            ending: A Task whose success is being written, which counts as succeeded.

        Returns:
            Unique matching task identity, or None.

        Raises:
            ValueError: More than one succeeded task binds this publication.
        """
        matches = [
            t.task_id
            for t in self.session.task_control_registry.tasks()
            if t.input.input_schema_id == SCHEMA
            and (t.lifecycle is TaskLifecycle.SUCCEEDED or t.task_id == ending)
            and publication_hash in self._need(self._plan_of(t, current=False), STAGES[5]).products
        ]
        if len(matches) > 1:
            raise ValueError("research_update.publication_task_ambiguous")
        return matches[0] if matches else None

    def inputs_known_at(self, publication_hash: str, decided: date) -> datetime | None:
        """The moment the update that made a publication had its inputs, by its Task's own receipt.
        The update reads the market after it, and only while the workspace's inputs are the same
        ones, so what was known by then is what the day was decided from. None where no update kept
        here made the publication.

        Args:
            publication_hash: The publication that chose a day's positions.
            decided: The session they were chosen on.
        """
        registry, day = self.session.task_control_registry, decided.isoformat()
        plans = {
            task.task_id: self._plan_of(task, current=False)
            for task in registry.tasks()
            if task.input.input_schema_id == SCHEMA
            and day in task.input.payload["plan"]["decision_sessions"]
        }
        made = {
            plan.content_hash
            for plan in plans.values()
            if (step := self._step(plan, STAGES[5])) and publication_hash in step.products
        }
        # An update taken up again by another Task sealed its inputs in the first.
        return min(
            (
                receipt.observed_at
                for task, plan in plans.items()
                if plan.content_hash in made
                for receipt in registry.stage_receipts(task)
                if receipt.stage_id == STAGES[1] and receipt.status == "VERIFIED"
            ),
            default=None,
        )

    def final_names(self, task_id: UUID) -> tuple[str, ...]:
        """The names of the publication a succeeded advancement task's readback reads as its
        final, from its record (its final stage's last product): its content hash and its
        reviews' digest; none for another Task or before its final stage is recorded, whose
        readback refuses by its own first missing stage."""
        task = self.session.task_control_registry.task(task_id)
        if task.input.input_schema_id != SCHEMA or task.lifecycle is not TaskLifecycle.SUCCEEDED:
            return ()
        step = self._step(self._plan_of(task, current=False), STAGES[5])
        products = () if step is None else step.products
        if not products:
            return ()
        final = self._load("decision-candidates", products[-1], PortfolioUpdatePublication)
        return final.content_hash, final.review_name

    def produced(self, task_id: UUID, name: str) -> bool:
        """Whether a succeeded advancement task's own final stage produced the publication a
        review names, by its content hash or its rendering-free digest."""
        task = self.session.task_control_registry.task(task_id)
        if task.input.input_schema_id != SCHEMA or task.lifecycle is not TaskLifecycle.SUCCEEDED:
            return False
        products = self._need(self._plan_of(task, current=False), STAGES[5]).products
        return name in products or any(
            self._load("decision-candidates", h, PortfolioUpdatePublication).names(name)
            for h in products
        )

    @verified_lifecycle_admissions()
    def readback(
        self, task_id: UUID | None = None, *, publication_hash: str | None = None
    ) -> dict[str, object]:
        """Read exact task/publication lineage and bounded QA update facts.

        Args:
            task_id: Optional exact task; otherwise select latest advancement task.
            publication_hash: Optional exact publication bound to the task or its parent.

        Returns:
            No-update/task state or verified publication view with exact plan, target, counts and
            completed score/model evidence.

        Raises:
            ValueError: Requested publication is not task-bound or completed task/product
                verification fails.
        """
        task = (
            self.session.task_control_registry.task(task_id)
            if task_id
            else next(
                (
                    t
                    for t in reversed(self.session.task_control_registry.tasks())
                    if t.input.input_schema_id == SCHEMA
                ),
                None,
            )
        )
        if task is None:
            return {"status": "NO_RESEARCH_UPDATE", "task_id": None}
        plan = self._plan_of(task, current=False)
        completed = task.lifecycle is TaskLifecycle.SUCCEEDED
        value: PortfolioUpdatePublication | None
        branch: tuple[PortfolioUpdatePublication, ...] | None = None
        if completed:
            self._verify_task_evidence(task, plan)
            verified_feature_plans: dict[tuple[str, str, tuple[str, ...]], StrategyScorePlan] = {}
            verified_feature_preparations: dict[str, FrozenFeaturePreparation] = {}
            for stage in plan.stages:
                stage_branch = self._verify_products(
                    plan,
                    stage,
                    verified_branch=branch,
                    verified_feature_plans=verified_feature_plans,
                    verified_feature_preparations=verified_feature_preparations,
                )
                if stage_branch is not None:
                    branch = stage_branch
            assert branch is not None
            value = (
                branch[-1]
                if publication_hash is None
                else next((v for v in branch if v.names(publication_hash)), None)
            )
            if value is None and plan.parent_hash is not None:  # named by its review or store
                parent = self._parent(plan)
                value = parent if parent is not None and parent.names(publication_hash) else None
        else:
            value = self._parent(plan)
        if publication_hash is not None and (value is None or not value.names(publication_hash)):
            raise ValueError("research_update.publication_not_bound_to_task")
        failure: dict[str, object] = {"failure_code": task.failure_code}
        if (
            task.lifecycle is TaskLifecycle.BLOCKED
            and task.failure_code == "data.snapshot_incomplete"
        ):
            for item in self.session.task_control_registry.work_items(task.task_id):
                if item.stage_id == STAGES[5] and item.failure_cause is not None:
                    failure["failure_cause"] = item.failure_cause.model_dump(mode="json")
                    break
        if value is None:
            return {
                "status": task.lifecycle.value,
                "task_id": str(task.task_id),
                **failure,
            }
        checkpoint = self.updates.store.load_running_book(
            value.input_checkpoint_hash or value.checkpoint_hash
        )
        history = (
            self.updates.store.decision_history(checkpoint.history_hash)
            if checkpoint.content_hash == plan.checkpoint_hash
            else self.updates.history(plan.checkpoint_hash)
        )
        prefix = history[
            : next(i for i, v in enumerate(history) if v.content_hash == value.content_hash) + 1
        ]
        body = self.updates.publication_body(
            checkpoint,
            value,
            prefix,
            task_id=task.task_id,
            lifecycle=None if completed else task.lifecycle.value,
        )
        scores = (
            tuple(
                self.scoring.store.load_frozen_component_score(h)
                for h in (self._need(plan, STAGES[3]).products if plan.file_hash is None else ())
            )
            if completed
            else None
        )
        body["update"] = {
            "plan_hash": plan.content_hash,
            "target_session": plan.target.isoformat(),
            "decision_count": len(plan.decision_sessions),
            "requested_score_sessions": len(plan.score_sessions),
            "score_artifact_prediction_calls": (
                sum(v.prediction_calls for v in scores) if scores is not None else None
            ),
            "claim": value.claim,
            **({} if branch is None else _days_replaced(task.task_id, value, branch, history)),
        }
        if completed:
            assert scores is not None
            update = cast(dict[str, object], body["update"])
            update["score_artifact_fit_calls"] = sum(v.fit_calls for v in scores)
            update["model_set_publications"] = tuple(
                dict.fromkeys(
                    v.model_set_publication_hash
                    for v in scores
                    if v.model_set_publication_hash is not None
                )
            )
            update["model_vintages"] = [
                value.lifecycle.vintages(value.formation)
                for identity in cast(tuple[str, ...], update["model_set_publications"])
                if (
                    value := self.scoring.store._load(
                        "lifecycle-model-sets", identity, "content_hash", AlphaModelSetPublication
                    )
                )
            ]
        if not completed:
            body.update(failure)
        return body


@dataclass
class DecisionAdvancementCommand:
    """Carry a prepared plan through the deterministic task admission/execution owner."""

    application: DecisionAdvancementApplication
    plan: DecisionAdvancementPlan | None = None
    command_kind: str = ADVANCEMENT_TASK_KIND

    def admit(self) -> CommandAdmission:
        """Require a prepared plan and delegate exact advancement admission.

        Returns:
            Durable task admission from the retained application.

        Raises:
            ValueError: No plan is retained or application admission refuses it.
        """
        if self.plan is None:
            raise ValueError("research_update.plan_required")
        return self.application.admit(self.plan)

    def execute(self, task_id: UUID, *, expected_task_hash: str | None = None) -> None:
        """Delegate admitted advancement execution with optional optimistic task identity.

        Args:
            task_id: Exact admitted task.
            expected_task_hash: Optional expected task identity.
        """
        self.application.execute(task_id, expected_task_hash=expected_task_hash)
