"""The Portfolio operation owner's core: its state, the owners it opens, and the module's
types, constants and helpers every responsibility reads."""

from __future__ import annotations

import threading
from collections.abc import Callable, Collection, Hashable, Iterable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager, nullcontext
from dataclasses import dataclass, field, fields
from datetime import date, datetime
from functools import partial
from pathlib import Path
from typing import (
    TYPE_CHECKING,
    Any,
    Final,
    Protocol,
    TypeVar,
    cast,
    runtime_checkable,
)
from uuid import UUID

from alphalattice.capabilities.domain_contracts.bounded_memo import BoundedMemo
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.control.product_host.composition.application_session import (
    WorkspaceApplicationSession,
)
from alphalattice.control.product_host.composition.data_question import names_told
from alphalattice.control.product_host.composition.goals import GoalApplication
from alphalattice.control.product_host.composition.research_review_outcome import (
    _review_outcome_body as _review_outcome_body,
)
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceManifest,
    ResearchWorkspaceManifestHolder,
)
from alphalattice.control.product_host.composition.resource_estimates import (
    MEMORY_INSUFFICIENT,
)
from alphalattice.control.product_host.composition.strategy_tasks import (
    StrategyRead,
    planned,
)
from alphalattice.control.product_host.composition.task_kinds import (
    DECISION_ADVANCEMENT_SCHEMA,
    PORTFOLIO_UPDATE_TASK_KIND,
    REPORTED_FIGURES_TASK_KIND,
    RESEARCH_EXPERIMENT_TASK_KIND,
    STRATEGY_CALIBRATION_TASK_KIND,
    STRATEGY_JUDGE_TASK_KIND,
    STRATEGY_REPRODUCE_TASK_KIND,
    STRATEGY_SCORE_TASK_KIND,
    STRATEGY_SET_TASK_KIND,
    YEARS_BEHIND_TASK_KIND,
)
from alphalattice.control.product_host.composition.task_recovery import (
    task_facts,
)
from alphalattice.control.product_host.composition.task_supervision import (
    TaskSupervisor,
)
from alphalattice.control.product_host.composition.work_notes import WorkNotes
from alphalattice.control.product_host.publication.goals import (
    GoalStore,
)
from alphalattice.control.task_control.contracts import (
    TaskLifecycle,
    TaskRecord,
    TaskReplan,
    TaskSafeProjection,
)
from alphalattice.control.task_control.registry import (
    DuckDbTaskControlRegistry,
    TaskQueueHeadAuthorityError,
)
from alphalattice.control.task_control.runner import (
    MEMORY_ALLOCATION_REFUSED,
    TaskHeartbeatReader,
)
from alphalattice.control.workspace_runtime.content_store import (
    CommittedIndex,
    full_content_proof,
)
from alphalattice.control.workspace_runtime.verified_readbacks import VerifiedReadbacks
from alphalattice.evidence.alternative_evidence.sources.admission import (
    EvidenceSourceConsent,
    OfficialSourceAdmission,
    admit_workspace_source,
    files_permitted,
)
from alphalattice.evidence.alternative_evidence.storage.inventory import EvidenceStorageBinding
from alphalattice.interface.local_application.activity import (
    ExternalActivityEventDocument,
    OperationObserver,
)
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    RequestProvenance,
)
from alphalattice.interface.local_application.cli_contract import (
    refused as is_refusal,
)
from alphalattice.interface.local_application.dispatcher import (
    CommandAdmission,
    LocalApplicationCommand,
    LocalBackgroundDispatcher,
)
from alphalattice.interface.local_application.goals import (
    NASDAQ_100,
    Goal,
    GoalAcceptedAnswerReceipt,
)
from alphalattice.interface.local_application.native_bridge import (
    NativeResearchBinding,
)
from alphalattice.interface.local_application.portfolio_research import (
    FrozenCandidateProjection,
    LocalPortfolioResearchService,
    OperationCaller,
    PortfolioResearchOperationRequest,
)
from alphalattice.investment.portfolio_strategy_lab.application.contracts import (
    PortfolioResearchResult,
    PortfolioResearchSpec,
)
from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
    PortfolioUpdatePositions,
)
from alphalattice.investment.portfolio_strategy_lab.application.strategy_package import (
    FrozenStrategyPackage,
)
from alphalattice.investment.portfolio_strategy_lab.policies.installed_strategies import (
    TREND_REBOUND_STRATEGY_ID,
)
from alphalattice.kernel.execution import TIMERS, Timers
from alphalattice.protocols.actor_execution.contracts import AgentExecutionBinding

if TYPE_CHECKING:
    from alphalattice.control.observation_runtime.question_digest import QuestionScope
    from alphalattice.control.product_host.composition.committee import Floor
    from alphalattice.control.product_host.composition.decision_advancement import (
        DecisionAdvancementApplication,
    )
    from alphalattice.control.product_host.composition.evidence_authority_setup import (
        EvidenceInstall,
    )
    from alphalattice.control.product_host.composition.evidence_review_application import (
        EvidenceReviewApplication,
    )
    from alphalattice.control.product_host.composition.feature_trials import (
        FeatureTrials,
    )
    from alphalattice.control.product_host.composition.first_use_evidence import FirstUsePacks
    from alphalattice.control.product_host.composition.portfolio_application import (
        AdmittedPortfolioResearch,
        PlannedPortfolioResearch,
        PortfolioResearchApplication,
    )
    from alphalattice.control.product_host.composition.portfolio_updates import (
        PortfolioUpdateApplication,
    )
    from alphalattice.control.product_host.composition.published_day import PublishedDay
    from alphalattice.control.product_host.composition.research_experiments import (
        ResearchExperimentApplication,
    )
    from alphalattice.control.product_host.composition.research_history import ResearchHistory
    from alphalattice.control.product_host.composition.research_update_automation import (
        ResearchUpdateAutomation,
    )
    from alphalattice.control.product_host.composition.roads import Roads
    from alphalattice.control.product_host.composition.strategy_activation import (
        StrategyActivation,
    )
    from alphalattice.control.product_host.composition.strategy_calibration import (
        StrategyCalibrationApplication,
    )
    from alphalattice.control.product_host.composition.strategy_scoring import (
        StrategyScoringApplication,
    )
    from alphalattice.control.product_host.composition.task_recovery import TaskAttentionFact
    from alphalattice.control.product_host.composition.verification_sweep import (
        StudyVerificationSweep,
    )
    from alphalattice.control.product_host.data_preparation.application import (
        WorkspacePreparationApplication,
    )
    from alphalattice.control.product_host.data_preparation.feature_research import (
        ResearchFeatureBuildApplication,
    )
    from alphalattice.control.product_host.data_preparation.input_capture import (
        ResearchInputCaptureApplication,
    )
    from alphalattice.control.product_host.data_preparation.model_training import (
        ModelTrainingInputApplication,
    )
    from alphalattice.control.product_host.data_preparation.remediation import (
        WorkspaceDataIssueApplication,
    )
    from alphalattice.control.product_host.data_preparation.research_strategy import (
        ResearchStrategyPreparation,
    )
    from alphalattice.control.product_host.maintenance.data_update import (
        WorkspaceDataUpdateApplication,
    )
    from alphalattice.control.product_host.maintenance.file_trust_scrub import IdleFileTrustScrub
    from alphalattice.control.product_host.plugins.registry import PluginRegistry
    from alphalattice.control.product_host.publication.portfolio_research import (
        PortfolioResearchPipelineStore,
    )
    from alphalattice.control.product_host.storage.input_references import (
        ResearchInputStorage,
    )
    from alphalattice.control.product_host.verdicts.strategy_reproduce import (
        StrategyReproduceCommand,
    )
    from alphalattice.control.product_host.verdicts.strategy_set import StrategySetCommand
    from alphalattice.control.task_control.plugin_staging import PluginStaging
    from alphalattice.evidence.alternative_evidence.publication.artifacts import (
        AlternativeEvidenceArtifactStore,
    )
    from alphalattice.evidence.alternative_evidence.sources.sec_edgar import SecEdgarSource
    from alphalattice.foundation.market_data_ops.sources.providers import (
        HistoricalHydrationProvider,
    )
    from alphalattice.oversight.chief_risk_officer.decision.book_evidence import BookSelector

    from .reported_figures_task import ReportedFigures
    from .strategy_activation_task import StrategyActivationCommand
    from .strategy_judge_task import StrategyJudgeCommand
    from .years_behind_task import YearsBehind


PORTFOLIO_RUN_COMMAND = "portfolio_public_development_replay"


@dataclass(frozen=True, slots=True)
class ArtifactReference:
    """One result an owner read back after a command returned."""

    artifact_kind: str
    artifact_hash: str


_REVIEW_TASK_KIND: Final = "chief_risk_officer.portfolio_review"
_REFLECTABLE_REVIEW_STATES: Final = frozenset({TaskLifecycle.SUCCEEDED, TaskLifecycle.CANCELLED})
"""The CRO review's publication Task (`portfolio_review_task.TASK_KIND`), read back to its
publication."""
_PUBLISHED_ARTIFACTS: dict[str, str] = {
    PORTFOLIO_RUN_COMMAND: "PortfolioResearchResult",
    RESEARCH_EXPERIMENT_TASK_KIND: "ResearchExecutionEvidence",
    _REVIEW_TASK_KIND: "PortfolioReviewPublication",
}
"""The command kinds whose result `artifact_reference` opens, and the artifact each publishes."""
_Observed = TypeVar("_Observed")


@runtime_checkable
class _AdmitsTasks(Protocol):
    """An owner that admits Tasks declares how each kind it admits is planned again."""

    @property
    def replans(self) -> tuple[TaskReplan, ...]: ...


@dataclass
class PortfolioRunCommand:
    """One admitted Portfolio run, as the shared dispatcher sees it."""

    application: PortfolioResearchApplication
    spec: PortfolioResearchSpec | None = None
    planned: PlannedPortfolioResearch | None = None
    recovering: bool = False
    _admitted: AdmittedPortfolioResearch | None = field(default=None, init=False, repr=False)

    @property
    def command_kind(self) -> str:
        """Identify the portfolio run command consumed by the background dispatcher.

        Returns:
            Installed portfolio run command kind.
        """
        return PORTFOLIO_RUN_COMMAND

    def admit(self) -> CommandAdmission:
        """Admit the explicit portfolio spec once and retain its exact admission.

        Returns:
            Task identity and lifecycle supplied by the deterministic application.

        Raises:
            ValueError: This is a recovery command or its declared spec is absent.
        """
        if self.recovering:
            raise ValueError("portfolio_application.recovery_command_cannot_admit")
        if self.spec is None:
            raise ValueError("portfolio_application.command_spec_absent")
        self._admitted = self.application.admit(spec=self.spec, planned=self.planned)
        return CommandAdmission(task_id=self._admitted.task_id, lifecycle=self._admitted.lifecycle)

    def execute(self, task_id: UUID, *, expected_task_hash: str | None = None) -> None:
        """Execute or recover the exact admitted portfolio task.

        Task Control owns cancellation races. Only the named dispatch/result cancellation refusals
        are suppressed when the task is already cancelling or cancelled; unrelated failures
        propagate.

        Args:
            task_id: Exact task to execute or recover.
            expected_task_hash: Optional optimistic task identity.
        """
        if self.recovering:
            self.application.recover(task_id=task_id, expected_task_hash=expected_task_hash)
            return
        if self.spec is None:
            raise ValueError("portfolio_application.command_spec_absent")
        admitted = self._admitted
        if admitted is None or admitted.task_id != task_id:
            admitted = self.application.admit(spec=self.spec)
        try:
            self.application.execute(admitted, expected_task_hash=expected_task_hash)
        except ValueError as error:
            # Task Control owns cancellation between the QUEUED read and the runner's claim.
            # Keep the strict result contract; never hide an unrelated error.
            lifecycle = self.application.session.task_control_registry.task(task_id).lifecycle
            if lifecycle in {TaskLifecycle.CANCEL_REQUESTED, TaskLifecycle.CANCELLED} and str(
                error
            ) in {
                "portfolio_application.task_not_dispatched",
                "portfolio_application.task_not_succeeded:CANCEL_REQUESTED",
                "portfolio_application.task_not_succeeded:CANCELLED",
            }:
                return
            raise

    @classmethod
    def recover(cls, *, application: PortfolioResearchApplication) -> PortfolioRunCommand:
        """Drive owed work from the recovery-required Task's durable input."""
        return cls(application=application, recovering=True)


def _read_at(request: PortfolioResearchOperationRequest) -> datetime | None:
    """When a review's dossier was read, as its bundle or first part sealed it."""
    return (
        None if request.review_read_at is None else datetime.fromisoformat(request.review_read_at)
    )


TODAYS_HELD: Final = 8
"""How many first screens a Host holds: the last dates a person opened, each in its language."""

FULL_PROOF_OPERATIONS = frozenset(
    {
        "EXPERIMENT_CURATE",
        "EXPERIMENT_PROMOTE",
        "EXPERIMENT_FOUNDATION_SEAL",
        "FEATURE_ACTIVATE",
        "MODEL_ACTIVATE",
        "STRATEGY_ACTIVATE",
        "RESEARCH_STRATEGY_INSTALL",
        "FREEZE",
        "FINALIZATION",
        "EXPERIMENT_REPLAY",
    }
)
"""Publications seal a decision from sealed evidence; a replay derives a result again."""


def edge_proof(operation: str) -> AbstractContextManager[None]:
    """An export, publication or replay proves its sealed bytes in full (LAWS.md EV2)."""
    edge = (
        operation == "EXPORT" or operation.endswith("_EXPORT") or operation in FULL_PROOF_OPERATIONS
    )
    return full_content_proof() if edge else nullcontext()


@dataclass(slots=True)
class _PortfolioOperationsCore:
    """The operation owner's state and the owners it opens; its responsibilities are its
    mixins, and `PortfolioResearchOperations` is the one class callers construct."""

    dispatcher: LocalBackgroundDispatcher
    workspace_manifest: ResearchWorkspaceManifest
    workspace_session: WorkspaceApplicationSession
    heartbeats: TaskHeartbeatReader
    """Read-only access to the runners' operational heartbeat sidecars, by execution id;
    what it reads never raises past its boundary and never changes what Task Control says."""
    review_factory: Callable[[], EvidenceReviewApplication] | None = field(
        default=None, kw_only=True, repr=False
    )
    review_artifacts: AlternativeEvidenceArtifactStore | None = field(
        default=None, kw_only=True, repr=False
    )
    portfolio_factory: (
        Callable[[], tuple[PortfolioResearchApplication, LocalPortfolioResearchService]] | None
    ) = field(default=None, kw_only=True, repr=False)
    portfolio_pipeline: PortfolioResearchPipelineStore | None = field(
        default=None, kw_only=True, repr=False
    )
    installed_packages: Callable[[], Mapping[str, FrozenStrategyPackage]] | None = field(
        default=None, kw_only=True, repr=False
    )
    data_update_factory: Callable[[], WorkspaceDataUpdateApplication] | None = field(
        default=None, kw_only=True, repr=False
    )
    timers: Timers = field(default=TIMERS, kw_only=True, repr=False)
    """The Host's timer: its supervision, update and file-trust jobs arm it, and the Host closes it
    at its stop and on a failed start."""
    manifests: ResearchWorkspaceManifestHolder | None = None
    """The one holder of the workspace manifest the applications read; made from
    `workspace_manifest` when the composition passes none."""
    recover_task: Callable[..., tuple[UUID, ...]] | None = None
    """`(task_id, *, expected_task_hash=None)`: the service's own resume. A confirmed
    version rides the dispatcher's queue item to Task Control's start boundary."""
    recoverable_task_kinds: Callable[[], frozenset[str]] | None = None
    """The Task kinds this service can resume, read at the moment a recovery view is built."""
    install_review: Callable[[], Any] | None = None
    """The service's own composition of an Evidence package an install Task just bound
    (`LocalPortfolioWebSession.serve_installed_review`), answering the runtime it replaced;
    None outside a Host."""
    official_source: OfficialSourceAdmission | None = None
    """The Host's admitted source, shared by Evidence installation and review."""
    resume_refusal: Callable[[TaskRecord], str | None] | None = None
    """Why a Task cannot resume under what is installed now, asked before any resume; the
    service's own check (`LocalPortfolioWebSession.resume_refusal`). Nothing is written."""
    observer: OperationObserver | None = None
    """Records entry, return and refusal of the operations it classifies as
    activity. Optional: every path below runs identically without one, and an
    observer that raises is counted here and otherwise ignored."""

    read_question_digest: Callable[[QuestionScope], bytes] | None = None
    """The served observation ledger reader for an owner-bound question."""
    read_native_usage: Callable[[], dict[str, object]] | None = None
    """Reads the bound Sessions' usage now (`NativeUsageReader.read`); None without a Host."""
    stop_host: Callable[[], dict[str, object]] | None = None
    """The served Host's own stop (`host stop`), set by its launcher; None without one."""
    page_open: Callable[[], bool] = bool
    """Whether the Workbench is open in a browser, as its web service sees it; never without one."""
    question_waits: dict[object, str] = field(default_factory=dict)
    """The question each agent's read is held for, while it is held."""
    plugins: PluginRegistry | None = None
    """The Host's installed and enabled capabilities (`PLUGIN_LIST`, `PLUGIN_INVOKE`)."""
    plugin_staging: PluginStaging | None = None
    """The Host's one staging owner, made at its first staging run."""
    native_projects: set[Path] = field(default_factory=set)
    """Agent projects this Host admitted a Session binding from, for a workspace kept outside
    them; found again after a restart by the next bind or milestone."""
    usage_filed: dict[tuple[str, str], frozenset[int]] = field(default_factory=dict)
    """The readings of usage each Session's last read left filed, by its host and id."""
    autobound: set[tuple[str, str]] = field(default_factory=set)
    """The Sessions this Host checked for a binding, once each per run (AUTOBIND)."""
    goals_named: set[tuple[str, str, str]] = field(default_factory=set)
    """Each Session and goal whose holding this Host filed, once per run."""

    observer_failures: int = field(default=0, init=False)
    last_observer_failure: str | None = field(default=None, init=False)
    _backup_lock: threading.RLock = field(default_factory=threading.RLock, init=False, repr=False)
    _backup_stored: dict[tuple[str, object], tuple[str, int]] = field(
        default_factory=dict, init=False, repr=False
    )
    """What a backup that yielded to a writer has stored, until it is taken (`_take_backup`)."""
    _fitted: bool = field(default=False, init=False)
    """Whether a Task that fits models has ended since this Host opened the workspace."""
    _needed_sets: frozenset[str] = field(default=frozenset(), init=False, repr=False)
    """The training sets the last end left held, each the newest of its recipe."""
    _trial_lock: threading.RLock = field(default_factory=threading.RLock, init=False, repr=False)
    _manifest_stamp: tuple[int, int] | None = field(default=None, init=False)
    """The manifest file's stamp when it last read as the held manifest (W10)."""
    """Exception class of the last observer failure; never its message."""

    _application: PortfolioResearchApplication | None = field(
        init=False, default=None, repr=False, metadata={"owner": "application"}
    )
    _service: LocalPortfolioResearchService | None = field(init=False, default=None, repr=False)
    _scoring: StrategyScoringApplication | None = field(
        init=False, default=None, repr=False, metadata={"owner": "scoring"}
    )
    _calibration: StrategyCalibrationApplication | None = field(
        init=False, default=None, repr=False, metadata={"owner": "calibration"}
    )
    _updates: PortfolioUpdateApplication | None = field(
        init=False, default=None, repr=False, metadata={"owner": "updates"}
    )
    _research_updates: DecisionAdvancementApplication | None = field(
        init=False, default=None, repr=False, metadata={"owner": "research_updates"}
    )
    _automation: ResearchUpdateAutomation | None = field(init=False, default=None, repr=False)
    _roads: Roads | None = field(init=False, default=None, repr=False)
    _activations: StrategyActivation | None = field(init=False, default=None, repr=False)
    _experiments: ResearchExperimentApplication | None = field(
        init=False, default=None, repr=False, metadata={"owner": "experiments"}
    )
    model_contracts: dict[str, dict[str, Any]] = field(init=False, default_factory=dict)
    """Each Alpha model's contract answer by its identity, for the Host's life."""
    request_offered: Callable[[UUID], None] | None = field(init=False, default=None, repr=False)
    """Told a Task's id once its status offers a request it did not (a Risk writer's sealed
    returns), so a wake held for that offer is sent; the activity observer sets it."""
    goals: GoalApplication = field(init=False)
    _preparation: WorkspacePreparationApplication | None = field(
        init=False, default=None, repr=False
    )
    _data_update: WorkspaceDataUpdateApplication | None = field(
        init=False, default=None, repr=False
    )
    _data_issues: WorkspaceDataIssueApplication | None = field(init=False, default=None, repr=False)
    _input_capture: ResearchInputCaptureApplication | None = field(
        init=False, default=None, repr=False, metadata={"owner": "input_capture"}
    )
    _model_training_inputs: ModelTrainingInputApplication | None = field(
        init=False, default=None, repr=False, metadata={"owner": "model_training_inputs"}
    )
    _feature_builds: ResearchFeatureBuildApplication | None = field(
        init=False, default=None, repr=False, metadata={"owner": "feature_builds"}
    )
    _trials: FeatureTrials | None = field(default=None, init=False, repr=False)
    _owner_lock: threading.RLock = field(default_factory=threading.RLock, init=False, repr=False)
    _research_strategies: ResearchStrategyPreparation | None = field(
        init=False, default=None, repr=False, metadata={"owner": "research_strategies"}
    )
    _storage: ResearchInputStorage | None = field(init=False, default=None, repr=False)
    _review: EvidenceReviewApplication | None = field(
        init=False, default=None, repr=False, metadata={"owner": "review"}
    )
    _packages: dict[str, FrozenStrategyPackage] = field(init=False, repr=False)
    _sweep: StudyVerificationSweep | None = field(
        init=False, default=None, repr=False, metadata={"owner": "sweep"}
    )
    _file_scrub: IdleFileTrustScrub | None = field(init=False, default=None, repr=False)
    _first_use_packs: FirstUsePacks | None = field(init=False, default=None, repr=False)
    work_notes: WorkNotes = field(init=False, repr=False)
    _activation_task: StrategyActivationCommand | None = field(
        init=False, default=None, repr=False, metadata={"owner": "activation_task"}
    )
    _judge_task: StrategyJudgeCommand | None = field(
        init=False, default=None, repr=False, metadata={"owner": "judge_task"}
    )
    _reproduce_task: StrategyReproduceCommand | None = field(
        init=False, default=None, repr=False, metadata={"owner": "reproduce_task"}
    )
    _set_task: StrategySetCommand | None = field(
        init=False, default=None, repr=False, metadata={"owner": "set_task"}
    )
    _years_behind: YearsBehind | None = field(
        init=False, default=None, repr=False, metadata={"owner": "years_behind"}
    )
    _reported_figures: ReportedFigures | None = field(
        init=False, default=None, repr=False, metadata={"owner": "reported_figures"}
    )
    _evidence_install: EvidenceInstall | None = field(
        init=False, default=None, repr=False, metadata={"owner": "evidence_install"}
    )
    supervisor: TaskSupervisor = field(init=False)
    readbacks: VerifiedReadbacks = field(init=False, repr=False)
    todays: BoundedMemo[Hashable, dict[str, Any]] = field(
        default_factory=lambda: BoundedMemo(capacity=TODAYS_HELD, cache_id="product_host.today"),
        init=False,
        repr=False,
    )
    """Each delivery's first screen in one language by its digests, `until` the moment its words
    change: its entry opens, or its review's evidence expires."""
    day_shown: Callable[[], None] | None = field(default=None, init=False, repr=False)
    """Told each time a day's first screen was made anew, so what a person opens from it is read
    ahead of them; None in a Host that reads nothing ahead."""
    remake_table: Callable[..., None] | None = field(default=None, init=False, repr=False)
    """Makes a kept table again by its own steps for a day, from what was known at a moment
    (`tool_calls.remake_table`); given by the Host, since the tools stand above this owner."""

    def __post_init__(self) -> None:
        """Compose the dispatcher and the workspace's shared readers.

        The workspace readers share the retained writer session and manifest. The
        other owners open through the operations that need them.
        """
        if self.manifests is None:
            self.manifests = ResearchWorkspaceManifestHolder(self.workspace_manifest)
        self.readbacks = VerifiedReadbacks()
        self.supervisor = TaskSupervisor(self, timers=self.timers)
        self.goals = GoalApplication(
            GoalStore(
                self.workspace_session.workspace / "artifacts", self.workspace_manifest.workspace_id
            ),
            self.dispatcher.clock,
            lambda request, actor: self.execute(request, caller=cast(OperationCaller, actor)),
            lambda task_id: self.workspace_session.task_control_registry.task(task_id).admitted_at,
            lambda task_id: task_facts(
                self.workspace_session.task_control_registry, task_id, self.day_done
            ),
            workspace=self.workspace_session.workspace,
            roads=lambda: self.roads.ledger,
            tryout=self.workspace_manifest.purpose == "TRYOUT",
            preparation_completed=lambda: (
                self.workspace_manifest.purpose != "TRYOUT"
                and any(t.lifecycle.value == "SUCCEEDED" for t in self.preparation.tasks())
            ),
            update_names=self._update_names,
            update_reviewed=self._update_reviewed,
            schedule=lambda: self.automation,
            questions=self._goal_questions,
        )
        self.work_notes = WorkNotes(self, self.timers)
        self.bound_statements()
        self.dispatcher.on_idle, self.dispatcher.timers = self._worker_idle, self.timers
        self.workspace_session.task_control_registry.ending = self._work_ending
        self._packages = {}
        if self.portfolio_factory is not None:
            assert self.review_factory is not None and self.installed_packages is not None
            self._packages = {
                package.strategy_id: package for package in self.installed_packages().values()
            }

    @property
    def has_portfolio(self) -> bool:
        """Whether this Host can compose the Portfolio application."""
        return self.portfolio_factory is not None or self._application is not None

    def _open_portfolio(self) -> None:
        factory = self.portfolio_factory
        if factory is not None and self._application is None:
            with self._owner_lock:
                if self._application is None:
                    application, self._service = factory()
                    self._application = application

    @property
    def application(self) -> PortfolioResearchApplication | None:
        """Open the workspace Portfolio application on first use."""
        self._open_portfolio()
        return self._application

    @application.setter
    def application(self, owner: PortfolioResearchApplication | None) -> None:
        self._application, self.portfolio_factory = owner, None

    @property
    def service(self) -> LocalPortfolioResearchService | None:
        """Open the workspace Portfolio service and its application on first use."""
        self._open_portfolio()
        return self._service

    @property
    def review(self) -> EvidenceReviewApplication | None:
        """Open the workspace Evidence review on first use."""
        factory = self.review_factory
        if factory is None:
            return self._review
        with self._owner_lock:
            if self._review is not None:
                return self._review
            self._review = review = factory()
            try:
                self._configure_review(review)
                self._bind_evidence_storage_admission()
            except BaseException as error:
                self._review, failed = None, error
            else:
                return review
        review.close_source()  # outside the lock, as an idle release closes it
        raise failed

    @review.setter
    def review(self, owner: EvidenceReviewApplication | None) -> None:
        self._review, self.review_factory = owner, None

    def release_idle_review[T](self, beside: Callable[[], T]) -> T:
        """Release a composed review while preserving its first-use factory. `beside` takes away
        what it was composed on in the same turn, so one composed from here on has its own; the
        caller closes that last. The source closes outside the lock: a call that holds it may ask
        for the review."""
        released = None
        with self._owner_lock:
            if self.review_factory is not None:
                released, self._review = self._review, None
            taken = beside()
        if released is not None:
            released.close_source()
        return taken

    def _update_held(self, task: str) -> bool:
        """Whether an open review road holds this update Task, read fresh from the road ledger."""
        road = self.roads.ledger.update_road(task)
        return road is not None and road.ended is None

    def _active_review_book(self, result_hash: str) -> tuple[str, str] | None:
        owner = self.activations
        return owner.active_review_book(result_hash) if owner is not None else None

    def _open_review_road(
        self, package: str, update: str | None, book_task: str | None
    ) -> str | None:
        ledger = self.roads.ledger
        if update is not None:
            held = ledger.update_road(update)
            return held.road_id if held is not None and held.ended is None else None
        spec = self.roads.specs["evidence-review"]
        return next(
            (
                road_id
                for road_id in ledger.unended()
                if (state := ledger.read(road_id)) is not None
                and (state.road, state.version) == (spec.name, spec.version)
                and state.inputs.get("strategy_package_id") == package
                and state.inputs.get("book_task_id") == book_task
            ),
            None,
        )

    def _configure_review(self, review: EvidenceReviewApplication) -> None:
        review.read_experiment = lambda task_id, session: self.experiments.readback(
            task_id, session
        )
        review.network_delegation = lambda caller: self.goals.network_delegation(
            REQUEST_PROVENANCE.get(), caller
        )
        review.install_delegation = self._install_delegation
        review.update_held = self._update_held
        review.active_review_book = self._active_review_book
        review.open_review_road = self._open_review_road
        if self.application is not None:
            review.read_update = self._read_review_update
            review.installed_packages = self.application.resolver.installed_packages
            workspace = self.workspace_session.workspace

            def review_temporal_statements(
                start: date, end: date, *, authority_hash: str
            ) -> tuple[str, ...]:

                # A review of a trained strategy's book reads its own temporal statements.
                from .portfolio_result_context import (  # lazy: on use
                    installed_temporal_statements,
                )

                return installed_temporal_statements(
                    *(workspace, self.current_manifest, start, end), authority_hash=authority_hash
                )

            review.installed_temporal_statements = review_temporal_statements

    @contextmanager
    def sec_source(self) -> Iterator[SecEdgarSource]:
        """The official SEC source as this workspace's consent and network control admit it: the
        review's own where Evidence is installed, else one opened for this call."""
        review, fixed = self.review, self.official_source
        if fixed is None and review is not None and review.official_source is not None:
            with review.lent_source() as source:
                yield source
            return
        admission = fixed or admit_workspace_source(
            self.workspace_session.workspace, clock=self.goals.clock
        )
        if admission.source is None or admission.refusal_code is not None:
            raise ValueError("evidence_search.source_not_open")
        try:
            yield admission.source
        finally:
            if fixed is None:
                admission.source.close()  # with its campaign's ownership

    @property
    def has_data_update(self) -> bool:
        """Whether this Host can compose workspace data update."""
        return self.data_update_factory is not None

    @property
    def data_update(self) -> WorkspaceDataUpdateApplication | None:
        """Open the workspace data update owner with its retained Goal authority."""
        factory = self.data_update_factory
        if factory is None:
            return None
        with self._owner_lock:
            if self._data_update is None:
                update = factory()
                update.recorded_data_confirmation = self.goals.recorded_data_confirmation
                update.data_rule = self.goals.data_rule
                from .index_change_rule import index_rule  # lazy: with the first data update

                update.index_rule = index_rule(
                    lambda: self.automation, lambda: self.review, self.sec_source, self.goals.clock
                )
                if self.has_portfolio:
                    update.portfolio_obligations = self._portfolio_obligations
                    update.names_apart = self._names_apart
                    update.cycle_owner = lambda cycle_id: self._decision_advancement()._cycle_owner(
                        cycle_id
                    )
                self._data_update = update
            return self._data_update

    @property
    def preparation(self) -> WorkspacePreparationApplication:
        """Open workspace preparation with the Host's data authority."""
        if (owner := self._preparation) is not None:
            return owner
        with self._owner_lock:
            if self._preparation is None:
                preparation_type: type[WorkspacePreparationApplication]
                if self.workspace_manifest.purpose == "TRYOUT":
                    from ..data_preparation.tryout import (  # lazy: trial data.
                        TrialPreparation,
                    )

                    preparation_type = TrialPreparation
                else:
                    from ..data_preparation.shared_prices import (  # lazy: first-use data.
                        SharedPricePreparation,
                    )

                    preparation_type = SharedPricePreparation
                update = self.data_update
                self._preparation = preparation_type(
                    self.workspace_session,
                    clock=self.dispatcher.clock,
                    provider=update.provider if update else None,
                    source_loader=update.source_loader if update else None,
                    recorded_data_confirmation=self.goals.recorded_data_confirmation,
                    data_rule=self.goals.data_rule,
                    first_use_list=self.goals.first_use_list,
                )
            return self._preparation

    @preparation.setter
    def preparation(self, owner: WorkspacePreparationApplication) -> None:
        self._preparation = owner

    @property
    def experiments(self) -> ResearchExperimentApplication:
        """Open the experiment owner on its first read or admission."""
        if self._experiments is None:
            with self._owner_lock:
                if self._experiments is None:
                    assert self.manifests is not None

                    from .research_experiments import (  # lazy: the owner loads with its first use.
                        ResearchExperimentApplication,
                    )

                    self._experiments = ResearchExperimentApplication(
                        session=self.workspace_session,
                        manifest=self.manifests,
                        dispatcher=self.dispatcher,
                        clock=self.dispatcher.clock,
                        offered=self._offered,
                    )
        return self._experiments

    @experiments.setter
    def experiments(self, owner: ResearchExperimentApplication) -> None:
        self._experiments = owner

    def _offered(self, task_id: UUID) -> None:
        if (told := self.request_offered) is not None:
            told(task_id)

    def risk_returns_held(self, task_id: UUID, input_binding_hash: str) -> bool:
        """Whether this Host's live Risk writer holds its proved returns; an experiment owner
        not yet opened has run no writer, and is not opened here."""
        experiments = self._experiments
        return experiments is not None and (
            experiments.risk_returns(task_id, input_binding_hash) is not None
        )

    @property
    def storage(self) -> ResearchInputStorage:
        """Open the workspace's research input storage on first use."""
        if self._storage is None:
            with self._owner_lock:
                if self._storage is None:
                    # The owner loads with its first use.
                    from ..storage.input_references import (  # lazy: on use
                        ResearchInputStorage,
                    )

                    evidence = self._evidence_storage_binding()
                    # Opening the Evidence owner may have bound admission to this store.
                    if self._storage is None:
                        self._storage = ResearchInputStorage(
                            self.workspace_session,
                            evidence=evidence,
                            clock=self.dispatcher.clock,
                        )
        return self._storage

    @property
    def scoring(self) -> StrategyScoringApplication | None:
        """Open the Strategy scoring owner on first use."""
        if self.application is None:
            return None
        if self._scoring is None:
            with self._owner_lock:
                if self._scoring is None:
                    manifests = self.manifests
                    assert manifests is not None

                    from ..storage.input_references import (  # lazy: with the scoring owner.
                        ResearchInputStorage,
                    )
                    from .strategy_scoring import (  # lazy: the owner loads with its first use.
                        StrategyScoringApplication,
                    )

                    self._scoring = StrategyScoringApplication(
                        session=self.workspace_session,
                        manifest=manifests,
                        packages=lambda: self._packages,
                        clock=self.dispatcher.clock,
                    )
                    self._scoring.named_elsewhere = lambda: ResearchInputStorage(
                        self.workspace_session
                    ).named_identities(manifests.current)
                    if self.has_data_update:
                        self._scoring.legacy_daily_publication = lambda task: (
                            self._decision_advancement()._legacy_daily_publication(task)
                        )
                        self._scoring.additional_publications = lambda publications, opened: (
                            self._decision_advancement()._completed_scores(publications, opened)
                        )
        return self._scoring

    @property
    def calibration(self) -> StrategyCalibrationApplication | None:
        """Open the Strategy calibration owner on first use."""
        if self.application is None:
            return None
        if self._calibration is None:
            with self._owner_lock:
                if self._calibration is None:
                    scoring = self.scoring
                    assert scoring is not None

                    from .strategy_calibration import (  # lazy: the owner loads with its first use.
                        StrategyCalibrationApplication,
                    )

                    self._calibration = StrategyCalibrationApplication(
                        scoring=scoring, clock=self.dispatcher.clock
                    )
                    if self.has_data_update:
                        self._calibration.additional_input = lambda content_hash: (
                            self._decision_advancement()._completed_input(content_hash)
                        )
        return self._calibration

    @property
    def updates(self) -> PortfolioUpdateApplication | None:
        """Open the Portfolio update owner on first use."""
        application = self.application
        if application is None:
            return None
        if self._updates is None:
            with self._owner_lock:
                if self._updates is None:
                    calibration = self.calibration
                    assert self.manifests is not None and calibration is not None

                    from .portfolio_updates import (  # lazy: the owner loads with its first use.
                        PortfolioUpdateApplication,
                    )

                    self._updates = PortfolioUpdateApplication(
                        application=application,
                        calibration=calibration,
                        manifest=self.manifests,
                        clock=self.dispatcher.clock,
                    )
        return self._updates

    def _portfolio_obligations(self) -> dict[str, tuple[str, tuple[str, ...]]]:
        updates = self.updates
        assert updates is not None
        return updates.valuation_obligations()

    def _names_apart(self) -> tuple[str, ...]:
        updates = self.updates
        return () if updates is None else updates.names_apart()

    def _held_listings(self) -> frozenset[str]:
        """Every listing a book of this workspace holds or is about to enter."""
        if self.updates is None:
            return frozenset()
        return frozenset(v for _, ids in self._portfolio_obligations().values() for v in ids)

    def _goal_questions(self) -> dict[str, list[tuple[str, str]]]:
        """What still waits for the person, by the goal it was asked in."""
        from .person_answers import waiting_by_goal  # lazy: only a goal being gone on with

        found: dict[str, list[tuple[str, str]]] = waiting_by_goal(cast(Any, self))
        return found

    def _update_names(self, task_id: UUID) -> dict[str, Any]:
        """What an update's readback would name its review by, from the Task's record and the
        review's own; neither is opened, so a goal's attach proves both when it is sent."""
        updates = self.research_updates
        names = updates.final_names(task_id) if updates is not None else ()
        if not names:
            raise KeyError(task_id)  # no publication to attach: the offer leaves this Task out
        owner = self.review
        review = None if owner is None else owner.published_review_named(task_id, names)
        if review is None or review.update_subject is None:
            return {}
        fields = ("update_task_id", "update_publication_hash", "position_basis")
        return {
            "review_selector": {n: str(getattr(review.update_subject, n)) for n in fields},
            "review_standing": {
                "status": "REVIEWED",
                "review_publication_hash": review.publication_hash,
            },
        }

    def _update_reviewed(self, task_id: UUID) -> UUID | None:
        """The update a CRO Task's review read, from the dossier it names; None for any other
        Task, and for the review of a book no update made."""
        task = self.workspace_session.task_control_registry.task(task_id)
        digest = task.input.payload.get("dossier_hash")
        if task.task_kind != _REVIEW_TASK_KIND or not digest or self.review is None:
            return None
        from alphalattice.oversight.chief_risk_officer.decision import (  # lazy: with a review
            portfolio_review,
        )

        kept = self.review.artifacts
        dossier = kept.load(
            "cro-review-dossiers", str(digest), portfolio_review.PortfolioReviewDossier
        )
        subject = dossier.update_subject
        return None if subject is None else UUID(str(subject.update_task_id))

    def _decision_advancement(self) -> DecisionAdvancementApplication:
        advancement = self.research_updates
        assert advancement is not None
        return advancement

    def day_done(
        self, task: TaskRecord, tasks: Iterable[TaskRecord] | None = None
    ) -> TaskRecord | None:
        """The update that published a dated one's own day, by the updates' owner."""
        updates = self.research_updates
        return None if updates is None else updates.day_done(task, tasks)

    @property
    def research_updates(self) -> DecisionAdvancementApplication | None:
        """Open the decision-advancement owner on first use."""
        if self.application is None or self.data_update is None:
            return None
        if self._research_updates is None:
            with self._owner_lock:
                if self._research_updates is None:
                    updates = self.updates
                    assert updates is not None

                    from alphalattice.control.product_host.strategies import (  # lazy: first use
                        kept_tables,
                    )

                    from .daily_portfolio_sizing import (  # lazy: first decision advancement.
                        DailyPortfolioSizing,
                    )
                    from .decision_advancement import (  # lazy: the owner loads with its first use.
                        DecisionAdvancementApplication,
                    )
                    from .strategy_file_daily import (  # lazy: first decision advancement.
                        StrategyFileDays,
                    )

                    self._research_updates = DecisionAdvancementApplication(
                        updates,
                        self.data_update,
                        selected_sizing=DailyPortfolioSizing(updates.session.workspace),
                        file_days=StrategyFileDays(
                            updates.session.workspace,
                            updates.clock,
                            partial(kept_tables.of_the_day, self),
                            tell_lists=partial(names_told, self),
                        ),
                    )
                    registry = updates.session.task_control_registry
                    registry.works_done = self._research_updates.days_done
        return self._research_updates

    @property
    def activations(self) -> StrategyActivation | None:
        """Open the workspace's Strategy activation owner on first use."""
        application = self.application
        if application is None:
            return None
        if self._activations is None:
            with self._owner_lock:
                if self._activations is None:
                    manifests = self.manifests
                    assert manifests is not None

                    from .strategy_activation import (  # lazy: the owner loads with its first use.
                        StrategyActivation,
                    )

                    self._activations = StrategyActivation(
                        session=self.workspace_session,
                        manifest=lambda: manifests.current,
                        packages=lambda: self._packages,
                        ledger=application.ledger,
                        read_experiment=lambda task_id: self.experiments.readback(task_id),
                        read_information=lambda task_id: self.experiments.summary(task_id),
                        read_review=self._book_review_standing,
                        clock=self.dispatcher.clock,
                        hold=self._hold_activation,
                        owes=lambda name: self.updates is not None and self.updates.owes(name),
                        updating=self._running_update,
                    )
        return self._activations

    @activations.setter
    def activations(self, owner: StrategyActivation | None) -> None:
        self._activations = owner

    @property
    def data_issues(self) -> WorkspaceDataIssueApplication:
        """Open the workspace data issue owner on first use."""
        if self._data_issues is None:
            with self._owner_lock:
                if self._data_issues is None:
                    # The owner loads with its first use.
                    from ..data_preparation.remediation import (  # lazy: on use
                        WorkspaceDataIssueApplication,
                    )

                    self._data_issues = WorkspaceDataIssueApplication(
                        self.workspace_session,
                        self.dispatcher.clock,
                        recorded_data_confirmation=self.goals.recorded_data_confirmation,
                        preparation_current=self.preparation.binding_current,
                        held_listings=self._held_listings,
                    )
        return self._data_issues

    @property
    def input_capture(self) -> ResearchInputCaptureApplication:
        """Open research input capture on its first request."""
        if self._input_capture is None:
            with self._owner_lock:
                if self._input_capture is None:
                    # The owner loads with its first use.
                    from ..data_preparation.input_capture import (  # lazy: on use
                        ResearchInputCaptureApplication,
                    )

                    self._input_capture = ResearchInputCaptureApplication(
                        self.workspace_session, clock=self.dispatcher.clock
                    )
        return self._input_capture

    @property
    def feature_builds(self) -> ResearchFeatureBuildApplication:
        """Open the Feature build owner on its first request."""
        if self._feature_builds is None:
            with self._owner_lock:
                if self._feature_builds is None:
                    from ..data_preparation import (  # lazy: the owner loads with its first use.
                        feature_research,
                    )

                    self._feature_builds = feature_research.ResearchFeatureBuildApplication(
                        self.workspace_session, clock=self.dispatcher.clock
                    )
        return self._feature_builds

    @property
    def activation_task(self) -> StrategyActivationCommand:
        """Bind the activation Task owner when the Host needs its command or recovery."""
        if self._activation_task is None:
            with self._owner_lock:
                if self._activation_task is None:
                    from . import strategy_activation_task  # lazy: the activation worker's owners

                    self._activation_task = strategy_activation_task.StrategyActivationCommand(self)
        return self._activation_task

    @property
    def file_recoveries(self) -> dict[str, Callable[[], LocalApplicationCommand]]:
        """The Task kinds of a strategy's own file and of the work behind it, each with what
        builds the owner that goes on with one."""
        return {
            STRATEGY_JUDGE_TASK_KIND: lambda: self.judge_task,
            STRATEGY_REPRODUCE_TASK_KIND: lambda: self.reproduce_task,
            STRATEGY_SET_TASK_KIND: lambda: self.set_task,
            YEARS_BEHIND_TASK_KIND: lambda: self.years_behind.command,
            REPORTED_FIGURES_TASK_KIND: lambda: self.reported_figures.command,
        }

    @property
    def market_source(self) -> HistoricalHydrationProvider:
        """The workspace's own market source."""
        update = self.data_update
        assert update is not None  # a workspace on the Nasdaq-100 was prepared to be updated
        return cast("HistoricalHydrationProvider", update.provider)

    @property
    def current_manifest(self) -> ResearchWorkspaceManifest:
        """What the workspace binds now."""
        return self.workspace_manifest if self.manifests is None else self.manifests.current

    @property
    def years_behind(self) -> YearsBehind:
        """The owner of the years behind a first use on the Nasdaq-100, opened by it."""
        if self._years_behind is None:
            with self._owner_lock:
                if self._years_behind is None:
                    from . import years_behind_task  # lazy: only such a first use has them

                    self._years_behind = years_behind_task.YearsBehind(self, self.timers)
        return self._years_behind

    @property
    def reported_figures(self) -> ReportedFigures:
        """The owner of what the list's companies have reported, opened by the person's yes."""
        if self._reported_figures is None:
            with self._owner_lock:
                if self._reported_figures is None:
                    from . import reported_figures_task  # lazy: only a yes to filings has them

                    self._reported_figures = reported_figures_task.ReportedFigures(
                        self, self.timers
                    )
        return self._reported_figures

    def go_on_behind(self) -> None:
        """Take on the work behind the person's own at an idle moment: the years behind a first
        use on the Nasdaq-100, and what the list's companies have reported, once filings are
        agreed to."""
        if self.goals.first_use_list() == NASDAQ_100:
            self.years_behind.idle()
        if files_permitted(self.workspace_session.workspace, self.dispatcher.clock()):
            self.reported_figures.idle()

    @property
    def judge_task(self) -> StrategyJudgeCommand:
        """Bind the owner of a judged file's Task when a request, a status or a recovery needs
        it."""
        if self._judge_task is None:
            with self._owner_lock:
                if self._judge_task is None:
                    from . import strategy_judge_task  # lazy: the judge's owners

                    self._judge_task = strategy_judge_task.StrategyJudgeCommand(self)
        return self._judge_task

    @property
    def reproduce_task(self) -> StrategyReproduceCommand:
        """Bind the owner of a verdict worked out again when a request, a status or a recovery
        needs it."""
        if self._reproduce_task is None:
            with self._owner_lock:
                if self._reproduce_task is None:
                    from alphalattice.control.product_host.verdicts import (  # lazy: only on a call
                        strategy_reproduce,
                    )

                    self._reproduce_task = strategy_reproduce.StrategyReproduceCommand(self)
        return self._reproduce_task

    @property
    def set_task(self) -> StrategySetCommand:
        """Bind the owner of a set of versions when a request, a status or a recovery needs it."""
        if self._set_task is None:
            with self._owner_lock:
                if self._set_task is None:
                    from alphalattice.control.product_host.verdicts import (  # lazy: only on a call
                        strategy_set,
                    )

                    self._set_task = strategy_set.StrategySetCommand(self)
        return self._set_task

    @property
    def evidence_install(self) -> EvidenceInstall:
        """Open Evidence installation on its first request."""
        if self._evidence_install is None:
            with self._owner_lock:
                if self._evidence_install is None:
                    from . import (  # lazy: the owner loads with its first use.
                        evidence_authority_setup,
                    )

                    self._evidence_install = evidence_authority_setup.EvidenceInstall(
                        session=self.workspace_session,
                        clock=self.dispatcher.clock,
                        installed=self._evidence_installed,
                        official_source=self.official_source,
                    )
        return self._evidence_install

    def first_use_task_returned(self, task_id: UUID) -> None:
        """A Task's command returned: the first use's book run, ended with its result committed,
        has the Host admit its Evidence install from that handoff (`install_at_book`)."""
        from .first_use_evidence import install_at_book  # lazy: a first use's Task event

        install_at_book(self, task_id)

    @property
    def sweep(self) -> StudyVerificationSweep:
        """Open saved-study verification when due or requested."""
        if self._sweep is None:
            with self._owner_lock:
                if self._sweep is None:
                    from .verification_sweep import (  # lazy: the owner loads with its first use.
                        StudyVerificationSweep,
                    )

                    self._sweep = StudyVerificationSweep(
                        session=self.workspace_session,
                        experiments=lambda: self.experiments,
                        installed=lambda: str(canonical_hash(self._installed_study_identities())),
                        clock=self.dispatcher.clock,
                        asked_work=self.dispatcher.asked_work,
                    )
        return self._sweep

    @property
    def model_training_inputs(self) -> ModelTrainingInputApplication:
        """Open model training input preparation on first use."""
        if self._model_training_inputs is None:
            with self._owner_lock:
                if self._model_training_inputs is None:
                    # The owner loads with its first use.
                    from ..data_preparation.model_training import (  # lazy: on use
                        ModelTrainingInputApplication,
                    )

                    self._model_training_inputs = ModelTrainingInputApplication(
                        self.workspace_session,
                        clock=self.dispatcher.clock,
                        list_experiments=self.experiments.listing,
                    )
        return self._model_training_inputs

    @property
    def research_strategies(self) -> ResearchStrategyPreparation:
        """Open research Strategy preparation on first use."""
        if self._research_strategies is None:
            with self._owner_lock:
                if self._research_strategies is None:
                    from ..data_preparation import (  # lazy: the owner loads with its first use.
                        research_strategy,
                    )

                    self._research_strategies = research_strategy.ResearchStrategyPreparation(
                        self.workspace_session,
                        clock=self.dispatcher.clock,
                        read_experiment=lambda task_id: self.experiments.readback(task_id),
                        list_experiments=self.experiments.listing,
                        live_risk_returns=self.experiments.risk_returns,
                    )
        return self._research_strategies

    @research_strategies.setter
    def research_strategies(self, owner: ResearchStrategyPreparation) -> None:
        self._research_strategies = owner

    def _running_update(self) -> UUID | None:
        """The daily update that runs here or is about to, by its Task."""
        updates = self.research_updates
        return None if updates is None else updates.running()

    def _closing_strategies(self) -> tuple[str, ...]:
        """The replaced strategies that still have a session to decide, enter or settle."""
        updates = self.updates
        return () if updates is None else tuple(filter(updates.owes, updates.closing()))

    def _published_days(self, package: str) -> Iterator[UUID]:
        """A strategy's published dated updates, newest first."""
        read = _STRATEGY_READS["RESEARCH_UPDATE_READBACK"]
        for task in reversed(self.workspace_session.task_control_registry.tasks()):
            if (
                read.kind(task)
                and task.lifecycle is TaskLifecycle.SUCCEEDED
                and planned(task, read.path) == package
            ):
                yield task.task_id

    @property
    def automation(self) -> ResearchUpdateAutomation | None:
        """Compose the update automation once when the Host starts it or a request needs it."""
        application = self.application
        if application is None:
            return None
        with self._owner_lock:
            if self._automation is None:
                from . import (  # lazy: the owner loads with its first use.
                    research_update_automation,
                )

                self._automation = research_update_automation.ResearchUpdateAutomation(
                    index=CommittedIndex(application.ledger.root, application.ledger.content),
                    manifest=self.workspace_manifest,
                    ledger=self.goals.store,
                    installed_package_ids=self._scheduled(),
                    clock=self.dispatcher.clock,
                    execute=lambda request: self.execute(request, caller="SERVICE_AUTOMATION"),
                    continues=lambda *day: (
                        self.research_updates is not None
                        and research_update_automation.planned_again(self.research_updates, *day)
                    ),
                    published=self._published_days,
                    closing=self._closing_strategies,
                    index_owes=lambda: (
                        "" if (data := self.data_update) is None else data.index_owes()
                    ),
                    resume=partial(research_update_automation.resume_held, self),
                    first_use=research_update_automation.FirstUseYes(self),
                    admit=self.dispatcher._admit,
                    timers=self.timers,
                )
            return self._automation

    @property
    def roads(self) -> Roads:
        """The workspace's registered roads, composed at the first road call or Host start."""
        if self._roads is not None:
            return self._roads
        with self._owner_lock:
            if self._roads is None:
                from .evidence_review_bundles import (  # lazy: review-road composition
                    EvidenceReviewBundles,
                )
                from .evidence_road import EVIDENCE_REVIEW  # lazy: the roads' steps load with them
                from .roads import Roads  # lazy: the owner loads with its first use.

                def bundle_owner() -> EvidenceReviewBundles | None:
                    review = self.review
                    return None if review is None else EvidenceReviewBundles(review)

                self._roads = Roads(
                    self, (EVIDENCE_REVIEW,), _LIVE_LIFECYCLES, bundle_owner=bundle_owner
                )
            return self._roads

    @property
    def trials(self) -> FeatureTrials:
        """Open the trial owner once, on a trial request or recovery."""
        with self._trial_lock:
            if self._trials is None:
                from .feature_trials import (  # lazy: the owner loads with its first use.
                    FeatureTrials,
                )

                self._trials = FeatureTrials(
                    workspace=self.workspace_session.workspace,
                    experiments=self.experiments,
                    feature_builds=lambda: self.feature_builds,
                    dispatcher=self.dispatcher,
                    clock=self.dispatcher.clock,
                )
            return self._trials

    if TYPE_CHECKING:
        # Members one responsibility calls in another, declared for the type checker.

        def _worker_idle(self) -> None: ...

        def _work_ending(self, ending: Collection[UUID]) -> Callable[[], None]: ...

        def cancel(
            self, task_id: UUID, *, expected_task_hash: str | None = None
        ) -> dict[str, object]: ...

        def _source_consent(self) -> EvidenceSourceConsent: ...

        def _led_on(
            self, body: dict[str, object], task: TaskRecord, fact: TaskAttentionFact | None
        ) -> None: ...

        def _data_decisions(self, caller: str) -> str | None: ...

        @staticmethod
        def _evidence_consent(consent: EvidenceSourceConsent) -> dict[str, object]: ...

        def execute(
            self,
            request: PortfolioResearchOperationRequest,
            *,
            caller: OperationCaller = "HUMAN",
            agent_execution: AgentExecutionBinding | None = None,
        ) -> dict[str, object]: ...

        def _open_session_goal(
            self,
            operation: str,
            provenance: RequestProvenance | None,
            sentence: str | None = None,
        ) -> Goal | None: ...

        def _autobind(
            self, provenance: RequestProvenance | None, goal: Goal | None = None
        ) -> None: ...

        def _name_goal(self, provenance: RequestProvenance | None, goal: Goal | None) -> None: ...

        def _session_binding(
            self, session: tuple[str, str], workspace: Path
        ) -> tuple[Path, NativeResearchBinding] | None: ...

        @staticmethod
        def _relay(said: Any) -> dict[str, Any]: ...

        def _answered_with(self, said: Any) -> dict[str, Any]: ...

        def _network(self) -> dict[str, Any]: ...

        def _delegating_goal(self) -> Goal | None: ...

        def start_first_use_packs(self, goal_id: UUID) -> None: ...

        def _settle_first_use(self, goal: Goal | None) -> None: ...

        def close_delegation(self, goal: Goal) -> None: ...

        def _observe(self, step: Callable[[], _Observed]) -> _Observed | None: ...

        def _execute(
            self,
            request: PortfolioResearchOperationRequest,
            *,
            caller: OperationCaller,
            agent_execution: AgentExecutionBinding | None,
            direct_person: bool = False,
        ) -> dict[str, object]: ...

        def _refresh_prepared_inputs(self) -> None: ...

        def _hold(self, current: ResearchWorkspaceManifest) -> None: ...

        def installed(self) -> bool: ...

        def has_strategy(self) -> bool: ...

        def _install_delegation(self, setup: str, caller: str) -> str | None: ...

        def _install_evidence(self, setup: str, caller: str) -> dict[str, object]: ...

        def _evidence_installed(self) -> None: ...

        def _hold_activation(self, current: ResearchWorkspaceManifest) -> None: ...

        def _book_review_standing(self, task_id: UUID) -> dict[str, object]: ...

        def _strategy_activation(
            self, request: PortfolioResearchOperationRequest, caller: OperationCaller
        ) -> dict[str, object]: ...

        def _date_risk(
            self, body: dict[str, object], positions: PortfolioUpdatePositions
        ) -> dict[str, Any]: ...

        def _file_floor(self, task: str, now: datetime) -> None: ...

        def _research_history(self) -> ResearchHistory: ...
        def bound_statements(self) -> None: ...

        def seal_promise(self, package_id: str) -> None: ...

        def _delivery_parts(
            self,
            request: PortfolioResearchOperationRequest,
            now: datetime,
            positions: Callable[..., dict[str, object]] | None = None,
            floor: Callable[[str, str], Floor | None] | None = None,
            day: PublishedDay | None = None,
        ) -> dict[str, Any]: ...

        def session_projection(
            self,
            *,
            session_token: str,
            include_context: bool = False,
            opening: bool = False,
            caller: OperationCaller = "HUMAN",
        ) -> dict[str, object]: ...

        def _update_configured(self, package_id: str) -> bool: ...

        def _scheduled(self) -> tuple[str, ...]: ...

        def _forward_intents(self) -> list[dict[str, object]]: ...

        def _intents(self) -> Iterator[dict[str, object]]: ...

        def _onward(self, task: TaskRecord) -> dict[str, object]: ...

        def status(
            self,
            task_id: UUID,
            *,
            wait_seconds: float | None = None,
            awaited_request: str | None = None,
        ) -> dict[str, object]: ...

        def _positions(
            self,
            body: dict[str, Any],
            caller: str | None = None,
            *,
            committee_context: dict[str, Any] | None = None,
            before: dict[str, str] | None = None,
            day: PublishedDay | None = None,
            position_at: datetime | None = None,
        ) -> dict[str, object]: ...

        def pending_decisions(self, *, caller: OperationCaller = "HUMAN") -> dict[str, object]: ...

        def upgrade(self, request: PortfolioResearchOperationRequest) -> dict[str, object]: ...

        def _installed_study_identities(self) -> dict[str, str]: ...

        def _upgrade_overview(
            self, tasks: tuple[TaskRecord, ...], task_refusals: list[dict[str, Any]] | None = None
        ) -> dict[str, object]: ...

        def _resume_refusal(self, projection: TaskSafeProjection) -> str | None: ...

        def recovery_view(self, task_id: UUID, *, inputs: bool = True) -> dict[str, object]: ...

        def _offers_replan(self, task: TaskRecord) -> bool: ...

        def _recovery_context(
            self, request: PortfolioResearchOperationRequest
        ) -> tuple[TaskRecord, TaskReplan, bool, dict[str, object]] | dict[str, object] | None: ...

        def _recovery_preview_answer(
            self, source: TaskRecord, declaration: TaskReplan, body: dict[str, object]
        ) -> dict[str, object]: ...

        def _recovery_admission_answer(
            self, source: TaskRecord, admission_request: dict[str, object], body: dict[str, object]
        ) -> dict[str, object]: ...

        def _stopped_answer(self, projection: TaskSafeProjection) -> dict[str, Any]: ...

        def _resume_offer(self, task_id: UUID) -> dict[str, object]: ...

        def _stopped_way(
            self,
            task_id: UUID,
            code: str,
            lifecycle: str,
            replan: dict[str, object] | None = None,
        ) -> dict[str, Any]: ...

        def _inputs_readiness(self) -> str | None: ...

        def _inputs_way(self, answer: dict[str, Any]) -> dict[str, Any]: ...

        def _settling(self) -> TaskRecord | None: ...

        @staticmethod
        def task_queue_authority_refusal(
            error: TaskQueueHeadAuthorityError,
        ) -> dict[str, object]: ...

        def _evidence_completion(self, projection: TaskSafeProjection) -> dict[str, object]: ...

        def _read_back(self, projection: TaskSafeProjection) -> dict[str, object] | None: ...

        def _read_review_update(
            self,
            task_id: UUID,
            publication_hash: str | None,
            *,
            readback: dict[str, object] | None = None,
            floor: Callable[[str, str], Floor | None] | None = None,
            proved: bool = True,
        ) -> dict[str, object]: ...

        def _published_day(
            self,
            selector: BookSelector,
            floor: Callable[[str, str], Floor | None] | None = None,
            *,
            every_record: bool = False,
        ) -> PublishedDay: ...

        def _bind_evidence_storage_admission(self) -> None: ...

        def _model_operation(
            self, request: PortfolioResearchOperationRequest, caller: OperationCaller
        ) -> dict[str, object]: ...

        def _feature_extension_operation(
            self, request: PortfolioResearchOperationRequest, caller: OperationCaller
        ) -> dict[str, object]: ...

        def _selector_refusal(
            self, code: str, request: PortfolioResearchOperationRequest
        ) -> dict[str, object] | None: ...

        def _host_stop(self) -> dict[str, object]: ...

        def declare_event(
            self,
            observer: OperationObserver,
            event: dict[str, Any] | None,
            *,
            accepted_receipt: GoalAcceptedAnswerReceipt | None = None,
        ) -> dict[str, object]: ...

        def file_usage(
            self,
            documents: Sequence[dict[str, Any]],
            provenance: RequestProvenance | None,
            *,
            stands: Callable[[], bool],
        ) -> list[dict[str, object]]: ...

        def _file_declared_event(
            self,
            observer: OperationObserver,
            document: ExternalActivityEventDocument,
            *,
            accepted_receipt: GoalAcceptedAnswerReceipt | None,
        ) -> dict[str, object]: ...

        def _evidence_storage_binding(self) -> EvidenceStorageBinding | None: ...

        def _package(self, strategy_package_id: str | None) -> FrozenStrategyPackage: ...

        def _package_controls(
            self,
            package: FrozenStrategyPackage,
            *,
            spec: PortfolioResearchSpec | None = None,
            eligible_count: int | None = None,
            support: tuple[str, str] | None = None,
        ) -> tuple[list[dict[str, object]], list[dict[str, object]]]: ...

        def _result_spec(
            self, result: PortfolioResearchResult, task_id: UUID | None
        ) -> PortfolioResearchSpec: ...


def reused_read(
    registry: DuckDbTaskControlRegistry, plan_hash: str, read: str
) -> dict[str, object]:
    """An exact reuse's Task and its read: the succeeded Task that ran the plan reused.

    So a read continued from the reuse reads what it reused, never another latest Task,
    as the data update's reuse does. It returns nothing when no retained Task ran the plan,
    as for a score an admitted publication supplied.
    """
    for task in reversed(registry.tasks()):
        stored = task.input.payload.get("plan")
        if (
            task.lifecycle is TaskLifecycle.SUCCEEDED
            and isinstance(stored, dict)
            and stored.get("plan_hash") == plan_hash
        ):
            return {
                "publication_task_id": str(task.task_id),
                "next_requests": {"read": {"operation": read, "task_id": str(task.task_id)}},
            }
    return {}


_STRATEGY_READS: Final[dict[str, StrategyRead]] = {
    "RESEARCH_UPDATE_READBACK": StrategyRead(
        "research_update",
        "package_id",
        "NO_RESEARCH_UPDATE",
        lambda task: task.input.input_schema_id == DECISION_ADVANCEMENT_SCHEMA,
    ),
    "PORTFOLIO_UPDATE_READBACK": StrategyRead(
        "portfolio_update",
        "strategy_package_id",
        "NO_PORTFOLIO_UPDATE",
        lambda task: task.task_kind == PORTFOLIO_UPDATE_TASK_KIND,
    ),
    "STRATEGY_SCORE_READBACK": StrategyRead(
        "strategy_score",
        "binding.strategy_package_id",
        "NO_SCORE_PUBLICATION",
        lambda task: task.task_kind == STRATEGY_SCORE_TASK_KIND,
    ),
    "STRATEGY_CALIBRATION_READBACK": StrategyRead(
        "strategy_calibration",
        "binding.strategy_package_id",
        "NO_CALIBRATION_PUBLICATION",
        lambda task: task.task_kind == STRATEGY_CALIBRATION_TASK_KIND,
    ),
}
"""Each readback of work planned per strategy, read by its Task or by a strategy's latest, never
another strategy's: the one place a reader of "the latest" of such work picks it."""


def _latest_update(task: TaskRecord | None) -> dict[str, object] | None:
    """A strategy's latest research update Task, its read bound to it; none before its first."""
    if task is None:
        return None
    return {
        "task_id": str(task.task_id),
        "lifecycle": task.lifecycle.value,
        "target_session": planned(task, "target"),
        "next_requests": {
            "readback": {"operation": "RESEARCH_UPDATE_READBACK", "task_id": str(task.task_id)}
        },
    }


def _file_stamp(path: Path) -> tuple[int, int] | None:
    """A file's modification time and size, as its own record of a rewrite; none when unread."""
    try:
        status = path.stat()
    except OSError:
        return None
    return status.st_mtime_ns, status.st_size


def _request_fields(request: PortfolioResearchOperationRequest, *left: str) -> dict[str, str]:
    """A request's plain fields as its document writes them, `left` left out."""
    return {
        item.name: str(value)
        for item in fields(request)
        if item.name not in left
        and isinstance(value := getattr(request, item.name), str | int | float | UUID)
        and not isinstance(value, bool)
    }


def _runner_retry_reason(task: TaskRecord) -> str | None:
    """Why a Task the runner itself blocked may be reopened, or nothing."""
    if task.lifecycle is not TaskLifecycle.BLOCKED:
        return None
    if task.failure_code == MEMORY_INSUFFICIENT:
        return (
            "The stage did not start: its estimated peak memory exceeded what the machine "
            "had available. Once running Tasks have ended or memory is free, RECOVER with "
            "this version reopens the same Task: its verified stages are kept and the memory "
            "check runs again before the stage."
        )
    if task.failure_code == MEMORY_ALLOCATION_REFUSED:
        return (
            "The stage's allocator could not obtain memory. Once memory is free, RECOVER "
            "with this version reopens the same Task and keeps its verified stages."
        )
    if not str(task.failure_code or "").startswith("TASK_STAGE_RAISED:"):
        return None
    return (
        "The stage raised the same unnamed error on three attempts in a row; its type and "
        "message are beside the code. Once its cause is fixed, RECOVER with this version "
        "reopens the same Task: its verified stages are kept and the stage runs again."
    )


_CARRIED_TARGETS: Final = ("strategy_package_id",)
_CARRIED_BOOK: Final = (
    "result_hash",
    "handoff_hash",
    "update_task_id",
    "update_publication_hash",
    "experiment_task_id",
    "experiment_receipt_hash",
    "position_basis",
    "portfolio_session",
)


def _carried(
    body: dict[str, object], request: PortfolioResearchOperationRequest
) -> dict[str, object]:
    """A refusal's way on carries the target its request named.

    The refusal knows what was asked for: a package, a book. A next request it offers that
    takes the same target and names none is bound to it, so a client following it reads that
    package or book, never the workspace's default. A next request naming its own target keeps
    it, and a book's fields travel together or not at all.
    """
    offered = body.get("next_requests")
    if not is_refusal(body) or not isinstance(offered, dict) or not offered:
        return body
    asked = {
        name: value if isinstance(value, str) else str(value)
        for name in (*_CARRIED_TARGETS, *_CARRIED_BOOK)
        if (value := getattr(request, name, None)) is not None
    }
    target = {k: asked[k] for k in _CARRIED_TARGETS if k in asked}
    book: dict[str, str] = {k: asked[k] for k in _CARRIED_BOOK if k in asked}
    changed: dict[str, object] = {}
    for name, offer in offered.items():
        if (
            not isinstance(offer, dict)
            or not isinstance(offer.get("operation"), str)
            or offer.get("schema_operation")
        ):
            continue
        _required, allowed = PortfolioResearchOperationRequest.field_contract(offer["operation"])
        add = {k: v for k, v in target.items() if k in allowed and k not in offer}
        if book and not set(_CARRIED_BOOK) & set(offer) and set(book) <= allowed:
            add.update(book)
        changed[name] = {**offer, **add}
    return {**body, "next_requests": {**offered, **changed}}


def _selector(request: PortfolioResearchOperationRequest) -> BookSelector | None:
    if all(
        v is None
        for v in (
            request.result_hash,
            request.handoff_hash,
            request.update_task_id,
            request.update_publication_hash,
            request.position_basis,
            request.experiment_task_id,
            request.experiment_receipt_hash,
            request.portfolio_session,
        )
    ):
        return None
    from ....oversight.chief_risk_officer.decision import (  # lazy: supplied selector
        book_evidence,
    )

    return book_evidence.BookSelector(
        result_hash=request.result_hash,
        handoff_hash=request.handoff_hash,
        update_task_id=request.update_task_id,
        update_publication_hash=request.update_publication_hash,
        position_basis=request.position_basis,
        experiment_task_id=request.experiment_task_id,
        experiment_receipt_hash=request.experiment_receipt_hash,
        portfolio_session=request.portfolio_session,
    )


_CITATIONS_PER_PAGE = 20


def _pages_citations(request: PortfolioResearchOperationRequest) -> bool:
    return any(
        value is not None
        for value in (
            request.citation_entity_id,
            request.citation_unit_id,
            request.citation_page,
        )
    )


def _citation_page(
    items: list[dict[str, object]],
    request: PortfolioResearchOperationRequest,
    *,
    groups: dict[str, tuple[str, ...]],
    key: str,
) -> dict[str, object]:
    """One page of cited items for one issuer, one group or all of them,
    twenty a page, with the totals; a group of a book of one unit is the
    whole book. Refused by name: both filters at once, an unknown group, a
    page past the last."""

    if request.citation_entity_id is not None and request.citation_unit_id is not None:
        raise ValueError("portfolio_research.citation_filter_ambiguous")
    if request.citation_unit_id is not None:
        if groups and request.citation_unit_id not in groups:
            raise ValueError(
                f"portfolio_research.citation_group_unknown:{request.citation_unit_id}"
            )
        members = set(groups.get(request.citation_unit_id, ()))
        chosen = [item for item in items if not groups or item.get("entity_id") in members]
    elif request.citation_entity_id is not None:
        chosen = [item for item in items if item.get("entity_id") == request.citation_entity_id]
    else:
        chosen = list(items)
    page_count = max(1, -(-len(chosen) // _CITATIONS_PER_PAGE))
    page = 1 if request.citation_page is None else request.citation_page
    if not 1 <= page <= page_count:
        raise ValueError(f"portfolio_research.citation_page_out_of_range:{page} of {page_count}")
    return {
        key: chosen[(page - 1) * _CITATIONS_PER_PAGE : page * _CITATIONS_PER_PAGE],
        "page": page,
        "page_count": page_count,
        "per_page": _CITATIONS_PER_PAGE,
        "total": len(chosen),
        "total_unfiltered": len(items),
        "filter": {
            "entity_id": request.citation_entity_id,
            "unit_id": request.citation_unit_id,
        },
    }


_TASK_PAGE_ROWS = 50
"""How many Tasks one page of an agent session's listing holds at most, and by default."""

_LIVE_LIFECYCLES = frozenset(
    {
        TaskLifecycle.QUEUED,
        TaskLifecycle.RUNNING,
        TaskLifecycle.DEFERRED,
        TaskLifecycle.CANCEL_REQUESTED,
    }
)
_FINISHED_LIFECYCLES = frozenset({TaskLifecycle.SUCCEEDED, TaskLifecycle.CANCELLED})
_RECOVERY_SOURCES = frozenset(
    {TaskLifecycle.BLOCKED, TaskLifecycle.CANCELLED, TaskLifecycle.RECOVERY_REQUIRED}
)
FIRST_USE_STRATEGY_ID: Final = TREND_REBOUND_STRATEGY_ID
"""The installed book a first use checks and activates, the one the README pictures: an
installation serving it names it, and the CLI's build offer and first-use road go on with it."""
_PORTFOLIO_TASK_KINDS = frozenset(
    {
        PORTFOLIO_RUN_COMMAND,
        STRATEGY_SCORE_TASK_KIND,
        STRATEGY_CALIBRATION_TASK_KIND,
        PORTFOLIO_UPDATE_TASK_KIND,
    }
)
"""The Task kinds that read the installed packages while they run."""
"""A Task done with: its readback answers for it, not the Guardian read (GY)."""


def task_status_body(projection: TaskSafeProjection) -> dict[str, object]:
    """The one JSON shape of a Task Control projection every reader receives."""
    return {
        "task_id": str(projection.task_id),
        "task_kind": projection.task_kind,
        "lifecycle": projection.lifecycle.value,
        "goal_summary": projection.goal_summary,
        "current_stage": projection.current_stage,
        "verified_stage_count": projection.verified_stage_count,
        "total_stage_count": projection.total_stage_count,
        "running_since": (
            projection.running_since.isoformat() if projection.running_since is not None else None
        ),
        "last_activity_at": projection.last_activity_at.isoformat(),
        "cancel_available": projection.cancel_available,
        "cancel_pending": projection.cancel_pending,
        "queued_next_task_id": (
            None if projection.queued_next_task_id is None else str(projection.queued_next_task_id)
        ),
        "latest_failure_code": projection.latest_failure_code,
    }


def _frozen_body(frozen: FrozenCandidateProjection) -> dict[str, object]:
    return {
        "candidate_hash": frozen.candidate_hash,
        "workspace_id": frozen.workspace_id,
        "development_result_hash": frozen.development_result_hash,
        "development_task_id": frozen.development_task_id,
        "development_run_hash": frozen.development_run_hash,
        "program_hash": frozen.program_hash,
        "spec_hash": frozen.spec_hash,
        "control_receipt_hash": frozen.control_receipt_hash,
        "pre_protected_state_hash": frozen.pre_protected_state_hash,
        "last_formation_session": frozen.last_formation_session.isoformat(),
        "formation_count": frozen.formation_count,
        "frozen_at": frozen.frozen_at.isoformat(),
    }
