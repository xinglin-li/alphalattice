"""Task-owned preparation and explicit non-default installation of research strategies."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Self
from uuid import UUID, uuid7

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from alphalattice.capabilities.domain_contracts.identity import canonical_hash, schema_structure
from alphalattice.capabilities.domain_contracts.identity_successors import is_current
from alphalattice.capabilities.domain_contracts.project_layout import resolve_playpen_root
from alphalattice.capabilities.domain_contracts.sealing import seal_model
from alphalattice.capabilities.domain_contracts.source_identity import (
    source_rule_closure_hash,
)
from alphalattice.control.product_host.composition.application_session import (
    WorkspaceApplicationSession,
)
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchStrategyInstallation,
    ResearchWorkspaceArtifact,
    ResearchWorkspaceManifest,
    admit_research_workspace,
    manifest_fields_hash,
    read_research_workspace_manifest,
    update_research_workspace_manifest,
)
from alphalattice.control.product_host.research_authoring.factor_inputs import (
    confined,
    read_factor_bundle,
)
from alphalattice.control.product_host.research_authoring.frozen_portfolio import (
    RISK_HISTORY_SESSIONS,
    FrozenPortfolioPreparationRequest,
    local_research_economic_schedule,
    prepare_frozen_portfolio_authority,
    risk_history_shortfall,
    risk_return_surface,
)
from alphalattice.control.product_host.research_authoring.model_training import (
    frozen_training_factor_ids,
)
from alphalattice.control.product_host.research_authoring.study_components import study_offers
from alphalattice.control.product_host.storage.plan_previews import (
    PLAN_PREVIEWS_DIRECTORY,
    PreviewRegistry,
)
from alphalattice.control.product_host.storage.retention import require_no_pending_cleanup
from alphalattice.control.task_control.contracts import (
    ResearchGoal,
    ResearchPlan,
    TaskEvidence,
    TaskExecution,
    TaskExecutionCompatibility,
    TaskInputEnvelope,
    TaskLifecycle,
    TaskRecord,
    TaskReplan,
    WorkItemDefinition,
)
from alphalattice.control.task_control.registry import LEDGER_REBUILT_DETAIL, LEDGER_REBUILT_NEXT
from alphalattice.control.task_control.runner import (
    StageDisposition,
    StageExecutionResult,
)
from alphalattice.interface.local_application.cli_contract import refusal_words
from alphalattice.interface.local_application.dispatcher import (
    CommandAdmission,
    LocalBackgroundDispatcher,
)
from alphalattice.investment.alpha_research.scores.study_component import study_component_id
from alphalattice.investment.portfolio_strategy_lab.application.research_experiment import (
    KIND as PORTFOLIO_KIND,
)
from alphalattice.investment.portfolio_strategy_lab.application.research_experiment import (
    TRANCHE_FIELDS,
    PortfolioBookDraft,
    PortfolioBookRequest,
    PortfolioExperimentSpec,
    PortfolioReplayReceipt,
    SelectedPortfolioBook,
)
from alphalattice.investment.portfolio_strategy_lab.application.strategy_package import (
    InstalledPackageBinding,
)
from alphalattice.investment.portfolio_strategy_lab.policies.installed_strategies import (
    FROZEN_RESEARCH_BOOK_RECIPES,
    install_frozen_strategies,
)
from alphalattice.investment.portfolio_strategy_lab.policies.lifecycle_research import (
    ARTIFACT_KEY,
    CATEGORY,
    DRAFTED_STRATEGY_PREFIX,
    LifecyclePortfolioAuthority,
    LifecycleResearchScoreSource,
    lifecycle_authority,
    study_book,
)
from alphalattice.investment.portfolio_strategy_lab.policies.post_observed_authority import (
    FrozenHistoricalBookRecipe,
)
from alphalattice.investment.portfolio_strategy_lab.publication.artifacts import (
    PortfolioResearchArtifactStore,
)
from alphalattice.investment.risk_research.experiments.contracts import (
    RISK_EXPERIMENT_KIND,
    RISK_RETURN_PREPARATION_KIND,
)
from alphalattice.investment.risk_research.experiments.window import REQUIRED_LOOKBACK_SESSIONS
from alphalattice.investment.risk_research.surfaces.returns import CausalRiskReturnReader
from alphalattice.kernel.identity import blake3_filename, blake3_from_filename

TASK_KIND = "research_strategy_preparation"
IMPLEMENTATION_ROLE = "product_host.research_strategy_preparation"
PLAN_FIELDS = (
    "calibration_inputs",
    "decision_updates",
    "default_score_source_mode",
    "default_strategy_package_id",
    "experiment_inputs",
    "score_inputs",
    "strategy_artifacts",
    "strategy_installation",
)
"""The manifest fields a strategy plan reads and its installation writes, and no others:
the installed strategy, its defaults and the bindings an installation must find empty,
and the inputs it was prepared from. A publication of other fields (a model's training
inputs, a data update) leaves the plan applicable."""
"""A move of `implementation_hash` recorded in `config/identity-successors/` keeps a
plan sealed under its predecessor preparable."""
STAGE = "materialize_verified_lifecycle_portfolio_inputs"


def implementation_hash() -> str:
    """Read the installed semantic closure for local frozen-recipe input preparation.

    Returns:
        Exact installed implementation identity; no closure record is changed.
    """
    root = resolve_playpen_root(Path(__file__))
    rule = source_rule_closure_hash(
        root=root,
        semantic_owner="product_host",
        numerical_role="LOCAL_FROZEN_RECIPE_INPUT_PREPARATION",
        tracked_paths=tuple(
            "src/alphalattice/" + p
            for p in (
                "control/product_host/data_preparation/research_strategy.py",
                "control/product_host/research_authoring/frozen_portfolio.py",
                "control/product_host/research_authoring/portfolio_handoff.py",
                "investment/alpha_research/experiments/lifecycle_authoring.py",
                "investment/alpha_research/scores/model_renewal.py",
                "investment/portfolio_strategy_lab/policies/lifecycle_research.py",
                "investment/portfolio_strategy_lab/policies/buffered_rank_return.py",
                "investment/portfolio_strategy_lab/policies/installed_strategies.py",
                "investment/portfolio_strategy_lab/application/research_experiment.py",
                "capabilities/portfolio_inputs/tradability/surface.py",
                "foundation/market_data_ops/publication/session_marks.py",
                "foundation/causal_outcomes/execution/readers.py",
                "foundation/causal_outcomes/execution/methods.py",
                "foundation/causal_outcomes/execution/compile.py",
                "foundation/causal_outcomes/execution/contracts.py",
            )
        ),
    )
    return rule


def _is_study(component_id: object) -> bool:
    """A promoted study's own component, by its id."""
    return str(component_id).startswith("STUDY_")


def _calibrated(component_id: object) -> bool:
    """A component whose book sizes by its calibrated return curve (`mu.iv0`): the installed
    rebound component, and a study's, whose drafted book is sized as the rebound book is."""
    return _is_study(component_id) or component_id in {
        v.component_id
        for recipe in FROZEN_RESEARCH_BOOK_RECIPES
        for v in recipe.components
        if v.weight_rule == "mu.iv0"
    }


def _books(authority: LifecyclePortfolioAuthority) -> tuple[FrozenHistoricalBookRecipe, ...]:
    """The books a prepared authority holds: one drafted from a study, else the installed two."""
    drafted = study_book(authority.components[0].component_id, authority.components)
    return FROZEN_RESEARCH_BOOK_RECIPES if drafted is None else (drafted,)


def _served(
    packages: tuple[InstalledPackageBinding, ...],
    selected_book: SelectedPortfolioBook | None = None,
) -> dict[str, object]:
    """What an installation serves at once: each package's whole-support book, the book whose
    review its activation reads."""
    return {
        "strategy_package_ids": [v.package.strategy_id for v in packages],
        "book_weight_rules": {
            v.package.strategy_id: control.frozen_display
            for v in packages
            for control in v.package.controls.frozen
            if control.control_id == "weight_rule"
        },
        "detail": (
            "This strategy uses the selected Portfolio book's sizing."
            if selected_book is not None
            else "This strategy uses its frozen book's sizing."
        ),
        **(
            {"portfolio_book": selected_book.model_dump(mode="json")}
            if selected_book is not None
            else {}
        ),
        "next_action": "READ_THE_PACKAGE_CONTROLS",
        "next_requests": {
            f"books:{v.package.strategy_id}": {
                "operation": "CONTROLS",
                "strategy_package_id": v.package.strategy_id,
            }
            for v in packages
        },
    }


def _require_promoted(row: dict[str, Any]) -> None:
    """A strategy is prepared and installed only from studies on the whole universe: an
    exploration study is refused until it is promoted."""

    if row.get("research_lane") == "EXPLORATION":
        raise ValueError(f"research_lane.exploration_not_promoted:{row['task_id']}")


class ResearchStrategyPlan(BaseModel):  # type: ignore[misc]
    """Seal local frozen-recipe input preparation and exact output home."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    workspace_manifest_hash: str
    request: FrozenPortfolioPreparationRequest
    implementation_hash: str
    selected_book: SelectedPortfolioBook | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    artifact_root_relative: str | None = Field(
        default=None,
        pattern=r"^artifacts/research-strategy-inputs/blake3-[0-9a-f]{64}$",
        exclude_if=lambda value: value is None,
    )
    plan_hash: str

    @classmethod
    def create(cls, **values: Any) -> Self:
        """Seal explicit local frozen-recipe input preparation and exact output home.

        Args:
            values: Explicit model fields excluding the generated self identity.

        Returns:
            Validated model with canonical plan_hash; construction grants no execution or
            publication authority.

        Raises:
            pydantic.ValidationError: Fields or declared consistency violate the concrete model.
        """
        return seal_model(cls, values, field="plan_hash")

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def verify(self) -> Self:
        """Require exact canonical plan_hash over the declared fields.

        Returns:
            This contract after its declared consistency checks.

        Raises:
            ValueError: Serialized fields differ from plan_hash.
        """
        if self.plan_hash != canonical_hash(self.model_dump(mode="json", exclude={"plan_hash"})):
            raise ValueError("research_strategy.plan_invalid")
        if (None if self.selected_book is None else self.selected_book.selection) != (
            self.request.portfolio_book
        ):
            raise ValueError("research_strategy.portfolio_selection_mismatch")
        return self


def _contract(plan: ResearchStrategyPlan, caller: str):  # type: ignore[no-untyped-def]
    envelope = TaskInputEnvelope.create(
        task_kind=TASK_KIND,
        input_schema_id="research-strategy-input",
        payload={"plan": plan.model_dump(mode="json"), "caller": caller},
    )
    goal = ResearchGoal.create(
        goal_kind="PREPARE_RESEARCH_STRATEGY",
        input_hash=envelope.input_hash,
        deliverable_kind="LocalLifecyclePortfolioAuthority",
        summary=(
            "Verify local lifecycle results and prepare frozen Portfolio inputs; "
            "no fit, book or current activation."
        ),
    )
    workflow_hash = canonical_hash((STAGE,))
    workflow = ResearchPlan.create(
        goal_hash=goal.goal_hash,
        workflow_definition_hash=workflow_hash,
        verifier_catalog_hash=workflow_hash,
        work_items=(
            WorkItemDefinition.create(
                stage_id=STAGE,
                dependency_ids=(),
                verifier_id="research_strategy.materialized_inputs",
            ),
        ),
    )
    return envelope, goal, workflow


def _economic_schedule(workspace: Path, alpha: Mapping[str, Any]) -> tuple[Any, ...]:
    """The calibrated Alpha study's matured economic formations, as preparation reads them."""
    bundle = read_factor_bundle(workspace, str(alpha["input_binding_hash"]))
    return tuple(
        local_research_economic_schedule(
            first=date.fromisoformat(str(alpha["sessions"]["start"])),
            last=date.fromisoformat(str(alpha["sessions"]["end"])),
            through=bundle.sessions[-1],
        )
    )


def risk_windows(
    workspace: Path, alphas: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], tuple[date, ...]]:
    """Each completed calibrated Alpha study's window a Risk study must cover."""
    windows = []
    formations: list[date] = []
    for alpha in alphas:
        if not _calibrated(alpha.get("component_recipe_id")):
            continue
        try:
            schedule = _economic_schedule(workspace, alpha)
        except (KeyError, OSError, ValueError):
            continue
        if schedule:
            calendar = read_factor_bundle(workspace, str(alpha["input_binding_hash"])).sessions
            if schedule[0].formation_session not in calendar:
                continue
            first = calendar.index(schedule[0].formation_session)
            formations.extend(point.formation_session for point in schedule)
            history_start = first - RISK_HISTORY_SESSIONS + REQUIRED_LOOKBACK_SESSIONS
            windows.append(
                {
                    "alpha_task_id": str(alpha["task_id"]),
                    "start": schedule[0].formation_session.isoformat(),
                    "end": schedule[-1].formation_session.isoformat(),
                    "formation_history": {
                        "start": calendar[history_start].isoformat()
                        if history_start >= 0
                        else None,
                        "end": calendar[first - 1].isoformat() if first else None,
                        "required_return_sessions": RISK_HISTORY_SESSIONS,
                    },
                }
            )
    return windows, tuple(formations)


def book_lifecycle_parents(
    rows: Iterable[dict[str, Any]], binding: str, component: str
) -> list[dict[str, Any]]:
    """Select the completed, promoted lifecycle study for an exact book component."""
    return [
        row
        for row in rows
        if row.get("lifecycle") == "SUCCEEDED"
        and row.get("research_lane") == "PROMOTION"
        and row.get("input_binding_hash") == binding
        and row.get("component_recipe_id") == component
    ]


class ResearchStrategyPreparation:
    """Own local research authority preparation and explicit non-default strategy installation."""

    task_kind = TASK_KIND
    replans = (
        TaskReplan(
            task_kind=TASK_KIND,
            preview="RESEARCH_STRATEGY_PLAN",
            admitting="RESEARCH_STRATEGY_PREPARE",
        ),
    )
    """The re-plan of the Task kind this owner admits, which the recovery view offers."""

    def __init__(
        self,
        session: WorkspaceApplicationSession,
        *,
        clock: Callable[[], datetime],
        read_experiment: Callable[[UUID], dict[str, Any]],
        list_experiments: Callable[[], dict[str, Any]],
        live_risk_returns: Callable[[UUID, str], tuple[Path, str] | None] | None = None,
    ):
        """Wire retained task session and exact completed-study readers.

        Args:
            session: Retained workspace writer/task session.
            clock: Explicit observed-time source.
            read_experiment: Deterministic exact study readback callback.
            list_experiments: Deterministic retained study metadata callback.
            live_risk_returns: The Risk writer's already proved, sealed return manifest reference.
        """
        self.session, self.clock, self.read_experiment = session, clock, read_experiment
        self.list_experiments = list_experiments
        self.live_risk_returns = live_risk_returns
        self.last_plan: ResearchStrategyPlan | None = None
        # Every plan an answer named, by its hash, sealed on disk until it expires: a run
        # from any of them, after a restart too, reopens it and checks it again.
        self._plans: PreviewRegistry[ResearchStrategyPlan] = PreviewRegistry(
            model=ResearchStrategyPlan,
            clock=self.clock,
            root=self.session.workspace / "runtime" / PLAN_PREVIEWS_DIRECTORY / "research-strategy",
        )

    def replan_requests(self, plan_hash: str) -> dict[str, object]:
        """Bind re-planning to the declaration of a verified retained plan.

        Args:
            plan_hash: The refused plan's exact hash.

        Returns:
            Its bound declaration, or no offer when the source cannot be verified.
        """
        kept = self._plans.get(plan_hash)
        if kept is None:
            return {}
        return {
            "replan": {
                "operation": "RESEARCH_STRATEGY_PLAN",
                "experiment_document": kept.plan.request.model_dump(mode="json"),
            }
        }

    def replan_request(self, task: TaskRecord) -> dict[str, object]:
        """Keep the preparation's verified declaration when its ledger is rebuilt."""
        return {
            "operation": "RESEARCH_STRATEGY_PLAN",
            "experiment_document": self._of(task).request.model_dump(mode="json"),
        }

    def controls(self, input_binding_hash: str | None = None) -> dict[str, object]:
        """Project installed preparation declarations and exact completed parent selections.

        Returns:
            Required component set, completed Alpha/Risk task choices and the PLAN request, its
            declaration filled once its parents are determined, and each promoted study as a
            strategy of its own with its next request; no Portfolio is run.
        """
        rows = self.list_experiments()["experiments"]
        completed = [
            row
            for row in rows
            if row["lifecycle"] == "SUCCEEDED"
            and (input_binding_hash is None or row.get("input_binding_hash") == input_binding_hash)
        ]
        recipes = FROZEN_RESEARCH_BOOK_RECIPES
        required = sorted({v.component_id for recipe in recipes for v in recipe.components})
        alphas = [row for row in completed if row.get("component_recipe_id")]
        held = {row["component_recipe_id"] for row in alphas}
        # A calibrated component's study first: it names the Risk window, so the Risk study
        # runs beside the next component's. A client builds in this order.
        missing = sorted(
            (component for component in required if component not in held),
            key=lambda component: not _calibrated(component),
        )
        risks = [
            row
            for row in completed
            if row["kind"] in {RISK_EXPERIMENT_KIND, RISK_RETURN_PREPARATION_KIND}
        ]
        live_risks = [
            row
            for row in rows
            if row["lifecycle"] == "RUNNING"
            and row["kind"] == RISK_EXPERIMENT_KIND
            and row.get("research_lane") != "EXPLORATION"
            and (input_binding_hash is None or row.get("input_binding_hash") == input_binding_hash)
        ]
        # Default and unsized books need a return epoch. Legacy completed covariance studies
        # also supply one, and a live covariance study can still serve an installed book.
        parents = [[row for row in alphas if row["component_recipe_id"] == c] for c in required]
        windows, covering = self._covering(
            [*risks, *live_risks],
            [row for rows in parents for row in rows],
            allow_live=True,
        )
        declaration = self._declaration(parents, covering, windows)
        # Each promoted study drafts a strategy of its own: its model's lifecycle study, then the
        # plan over it and the covering Risk study.
        studies = []
        study_windows: list[dict[str, Any]] = []
        for offer in study_offers(completed, frozen_training_factor_ids):
            if "component_id" in offer:
                held_by = [
                    row for row in alphas if row["component_recipe_id"] == offer["component_id"]
                ]
                own_windows, own_covering = self._covering(risks, held_by)
                study_windows.extend(own_windows)
                plan = self._declaration([held_by], own_covering, own_windows)
                offer_next: dict[str, object] = (
                    {"operation": "RESEARCH_STRATEGY_PLAN", "experiment_document": plan}
                    if plan is not None
                    else self._risk_route(input_binding_hash)
                    if len(held_by) == 1
                    else self._component_routes([offer["component_id"]], input_binding_hash)[
                        f"component:{offer['component_id']}"
                    ]
                )
                studies.append({**offer, "next_request": offer_next})
            else:
                # The refusal's own words: why the study's model does not refit and the way on.
                studies.append({**offer, **refusal_words(offer["refusal"])})
        return {
            "status": "AVAILABLE",
            "declaration_schema": FrozenPortfolioPreparationRequest.model_json_schema(),
            "required_components": required,
            "alpha_tasks": alphas,
            "risk_tasks": risks,
            # The components no completed lifecycle study holds yet, each with its first step.
            "missing_components": missing,
            # Each completed, promoted model-development study: its own model as a strategy's one
            # component with its next request, or the refusal naming why it does not refit.
            "study_strategies": studies,
            # The research installation, in order: each strategy by its minted id and status.
            "research_strategies": [
                value.model_dump(mode="json")
                for value in read_research_workspace_manifest(
                    self.session.workspace
                ).research_installations()
            ],
            # The window the Risk study's `experiment.sessions` must cover, per calibrated Alpha
            # study: the installed books' parents, then each study's own; empty until one
            # completes. Each book's covering Risk study is judged against its own windows.
            "risk_windows": [*windows, *study_windows],
            # The declaration is filled when its parents are determined, else the reader's to
            # write.
            "next_requests": {
                **self._component_routes(missing, input_binding_hash),
                **({} if covering else {"risk": self._risk_route(input_binding_hash)}),
                "covariance": self._risk_route(input_binding_hash, kind=RISK_EXPERIMENT_KIND),
                "plan": {"operation": "RESEARCH_STRATEGY_PLAN", "experiment_document": declaration},
            },
            "claim": (
                "Select exact Alpha results and sealed Risk returns on the same input; "
                "preparation does not run a Portfolio."
            ),
        }

    def _covering(
        self,
        risks: list[dict[str, Any]],
        alphas: list[dict[str, Any]],
        *,
        allow_live: bool = False,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """The windows these Alpha parents name and the completed Risk studies covering them.

        A completed Risk study covers until a calibrated Alpha parent names its window. Once
        the window is known, the strategy requires the return history each formation needs.
        """
        windows, formations = risk_windows(self.session.workspace, alphas)
        covering = []
        for risk in risks:
            if not windows and risk["lifecycle"] != "SUCCEEDED":
                continue
            if not all(
                str(risk["sessions"]["start"]) <= window["start"]
                and str(risk["sessions"]["end"]) >= window["end"]
                for window in windows
            ):
                continue
            if windows:
                try:
                    root, surface = self._risk_returns(
                        UUID(str(risk["task_id"])),
                        str(risk.get("input_binding_hash")),
                        allow_live=allow_live and risk["lifecycle"] == "RUNNING",
                    )
                    if (
                        risk_history_shortfall(
                            CausalRiskReturnReader(root).available_sessions(surface), formations
                        )
                        is not None
                    ):
                        continue
                except (KeyError, OSError, ValueError):
                    continue
            covering.append(risk)
        prepared_inputs = {
            row.get("input_binding_hash")
            for row in covering
            if row["kind"] == RISK_RETURN_PREPARATION_KIND
        }
        return windows, [
            row
            for row in covering
            if row["kind"] == RISK_RETURN_PREPARATION_KIND
            or row.get("input_binding_hash") not in prepared_inputs
        ]

    def _risk_returns(
        self, task_id: UUID, input_binding_hash: str, *, allow_live: bool
    ) -> tuple[Path, Any]:
        """Read the active writer's exact surface, or the completed study's usual readback."""
        if (
            allow_live
            and self.live_risk_returns is not None
            and (reference := self.live_risk_returns(task_id, input_binding_hash))
        ):
            return risk_return_surface(self.session.workspace, {}, reference)
        return risk_return_surface(self.session.workspace, self.read_experiment(task_id))

    @staticmethod
    def _declaration(
        parents: list[list[dict[str, Any]]],
        covering: list[dict[str, Any]],
        windows: list[dict[str, Any]],
    ) -> dict[str, object] | None:
        """The plan's declaration once one completed study per component and one covering Risk
        study, on one input, are its only possible parents."""
        if not (
            windows
            and len(covering) == 1
            and all(len(rows) == 1 for rows in parents)
            and len(
                {row.get("input_binding_hash") for rows in [*parents, covering] for row in rows}
            )
            == 1
        ):
            return None
        return {
            "input_binding_hash": covering[0].get("input_binding_hash"),
            "alpha_task_ids": [rows[0]["task_id"] for rows in parents],
            "risk_task_id": covering[0]["task_id"],
        }

    def _selector(self, input_binding_hash: str | None = None) -> dict[str, object]:
        """Bind the declaration's input, or the workspace's sole input when unselected."""
        inputs = read_research_workspace_manifest(self.session.workspace).experiment_inputs or ()
        if input_binding_hash is not None:
            return {
                "research_input_id": next(
                    (v.input_id for v in inputs if v.binding_hash == input_binding_hash), None
                ),
                "input_binding_hash": input_binding_hash,
            }
        return (
            {"research_input_id": inputs[0].input_id, "input_binding_hash": inputs[0].binding_hash}
            if len(inputs) == 1
            else {"research_input_id": None}
        )

    def _risk_route(
        self, input_binding_hash: str | None = None, *, kind: str = RISK_RETURN_PREPARATION_KIND
    ) -> dict[str, object]:
        """The Risk controls on the input, its window from `risk_windows`."""
        return {
            "operation": "EXPERIMENT_CONTROLS",
            **self._selector(input_binding_hash),
            "experiment_kind": kind,
        }

    def _component_routes(
        self, missing: list[str], input_binding_hash: str | None = None
    ) -> dict[str, dict[str, object]]:
        """Each missing component's first step toward its lifecycle study (RR5).

        Its study's controls once its training inputs are prepared on the input, else the
        plan of those inputs. The input is bound when the workspace has one, and left to
        choose otherwise.
        """
        manifest = read_research_workspace_manifest(self.session.workspace)
        selector = self._selector(input_binding_hash)
        trained = {
            v.component_id
            for v in manifest.model_training_inputs or ()
            if v.input_binding_hash == selector.get("input_binding_hash")
        }
        return {
            f"component:{component}": (
                {
                    "operation": "EXPERIMENT_CONTROLS",
                    **selector,
                    "experiment_kind": "alpha.model-development",
                    "component_id": component,
                }
                if component in trained
                else {
                    "operation": "MODEL_TRAINING_INPUT_PLAN",
                    **selector,
                    "component_id": component,
                }
            )
            for component in missing
        }

    def _root(self, plan: ResearchStrategyPlan) -> Path:
        return confined(
            self.session.workspace,
            plan.artifact_root_relative
            or f"artifacts/research-strategy-inputs/{blake3_filename(plan.plan_hash)}",
        )

    def _selected_book(
        self,
        selection: PortfolioBookRequest,
        rows: dict[str, dict[str, Any]],
    ) -> SelectedPortfolioBook | dict[str, object]:
        if isinstance(selection, PortfolioBookDraft):
            return self._selected_draft(selection, rows)
        row = rows.get(str(selection.task_id), {})
        if (
            row.get("lifecycle") != "SUCCEEDED"
            or row.get("research_lane") != "PROMOTION"
            or row.get("kind") != PORTFOLIO_KIND
        ):
            raise ValueError(
                f"research_strategy.portfolio_selection_unavailable:{selection.task_id}"
            )
        published = self.read_experiment(selection.task_id)
        if published.get("status") != "EXPERIMENT_PUBLISHED" or "receipt" not in published:
            raise ValueError(
                f"research_strategy.portfolio_selection_unavailable:{selection.task_id}"
            )
        receipt = PortfolioReplayReceipt.model_validate(published["receipt"])
        book: SelectedPortfolioBook = receipt.selected_book(selection)
        self._require_book_parents(book, rows)
        return book

    def _selected_draft(
        self, draft: PortfolioBookDraft, rows: dict[str, dict[str, Any]]
    ) -> SelectedPortfolioBook | dict[str, object]:
        """Seal the chosen declaration over the promoted authorities the draft names."""
        if draft.policy is not None and any(
            getattr(draft, name) != PortfolioExperimentSpec.model_fields[name].default
            for name in TRANCHE_FIELDS
        ):
            raise ValueError("portfolio_research.policy_book_conflict")
        alpha_id = UUID(draft.alpha_task_id)
        risk_id = None if draft.risk_task_id is None else UUID(draft.risk_task_id)
        alpha = self._promoted_book_parent(
            rows,
            alpha_id,
            "alpha.model-development",
            "research_strategy.portfolio_alpha_authority_retired",
        )
        candidate_study = self.read_experiment(alpha_id)
        if candidate_study.get("status") != "EXPERIMENT_PUBLISHED" or not any(
            candidate.get("candidate_id") == draft.candidate_id
            for candidate in candidate_study.get("result", {}).get("candidates", ())
        ):
            raise ValueError("research_strategy.portfolio_candidate_unavailable")
        book = draft.book
        sizing_reads_risk = draft.policy is not None or draft.weight_rule != "ew"
        surface_hash = None
        risk_program_hash = None
        if sizing_reads_risk and risk_id is None:
            component = study_component_id(alpha["program_hash"])
            binding = alpha["input_binding_hash"]
            parents = book_lifecycle_parents(rows.values(), binding, component)
            if len(parents) != 1:
                return self._book_lifecycle_required(draft, binding, component)
            windows, _ = risk_windows(self.session.workspace, parents)
            code = "portfolio_research.risk_study_required"
            return {
                "status": "REFUSED",
                "failure_code": code,
                **refusal_words(code),
                "risk_windows": windows,
                "next_requests": {
                    "risk": {
                        **self._risk_route(binding, kind=RISK_EXPERIMENT_KIND),
                        "research_input_id": alpha["input_id"],
                        "component_id": component,
                    }
                },
            }
        if risk_id is not None:
            risk = self._promoted_book_parent(
                rows,
                risk_id,
                RISK_EXPERIMENT_KIND,
                "research_strategy.portfolio_risk_authority_retired",
                allow_returns=not sizing_reads_risk,
            )
            if risk.get("input_binding_hash") != alpha.get("input_binding_hash"):
                raise ValueError("research_strategy.portfolio_parent_mismatch")
            risk_program_hash = risk["program_hash"]
            if sizing_reads_risk:
                risk_body = self.read_experiment(risk_id)
                surface = risk_body.get("risk_surface")
                if (
                    risk_body.get("status") != "EXPERIMENT_PUBLISHED"
                    or not isinstance(surface, dict)
                    or surface.get("scope_surfaces")
                    or not surface.get("surface_hash")
                ):
                    raise ValueError(
                        f"research_strategy.portfolio_risk_authority_retired:{risk_id}"
                    )
                surface_hash = surface["surface_hash"]
        return SelectedPortfolioBook(
            selection=draft,
            executor_id=book.policy_id,
            policy=book,
            input_binding_hash=alpha["input_binding_hash"],
            alpha_task_id=alpha_id,
            alpha_program_hash=alpha["program_hash"],
            risk_task_id=risk_id,
            risk_program_hash=risk_program_hash,
            risk_surface_hash=surface_hash,
            unavailable_return_policy=draft.unavailable_return_policy,
        )

    @staticmethod
    def _promoted_book_parent(
        rows: dict[str, dict[str, Any]],
        task_id: UUID,
        kind: str,
        refusal: str,
        *,
        allow_returns: bool = False,
    ) -> dict[str, Any]:
        row = rows.get(str(task_id), {})
        kinds = {kind, RISK_RETURN_PREPARATION_KIND} if allow_returns else {kind}
        if (
            row.get("kind") not in kinds
            or row.get("lifecycle") != "SUCCEEDED"
            or row.get("research_lane") != "PROMOTION"
        ):
            raise ValueError(f"{refusal}:{task_id}")
        return row

    def _book_lifecycle_required(
        self, selection: PortfolioBookRequest, binding: str, component: str
    ) -> dict[str, object]:
        """Offer the book's lifecycle study before the Risk window can be named."""
        code = "research_strategy.portfolio_lifecycle_parent_required"
        return {
            "status": "REFUSED",
            "failure_code": code,
            **refusal_words(code),
            "component_id": component,
            "portfolio_book": selection.model_dump(mode="json"),
            "next_requests": self._component_routes([component], binding),
        }

    def _book_preparation(
        self, book: SelectedPortfolioBook, rows: dict[str, dict[str, Any]]
    ) -> dict[str, object]:
        component = study_component_id(book.alpha_program_hash)
        parents = book_lifecycle_parents(rows.values(), book.input_binding_hash, component)
        if len(parents) != 1:
            return self._book_lifecycle_required(book.selection, book.input_binding_hash, component)
        if book.risk_task_id is None:
            risks = [
                row
                for row in rows.values()
                if row.get("lifecycle") == "SUCCEEDED"
                and row.get("research_lane") == "PROMOTION"
                and row.get("input_binding_hash") == book.input_binding_hash
                and row.get("kind") in {RISK_EXPERIMENT_KIND, RISK_RETURN_PREPARATION_KIND}
            ]
            windows, covering = self._covering(risks, parents)
            if request := self._declaration([parents], covering, windows):
                return {**request, "portfolio_book": book.selection.model_dump(mode="json")}
            code = "research_strategy.portfolio_risk_parent_required"
            return {
                "status": "REFUSED",
                "failure_code": code,
                **refusal_words(code),
                "risk_windows": windows,
                "portfolio_book": book.selection.model_dump(mode="json"),
                "next_requests": {"risk": self._risk_route(book.input_binding_hash)},
            }
        return {
            "input_binding_hash": book.input_binding_hash,
            "alpha_task_ids": [parents[0]["task_id"]],
            "risk_task_id": str(book.risk_task_id),
            "portfolio_book": book.selection.model_dump(mode="json"),
        }

    @staticmethod
    def _require_book_parents(book: SelectedPortfolioBook, rows: dict[str, dict[str, Any]]) -> None:
        for kind, task_id, program_hash, refusal in (
            (
                "alpha.model-development",
                book.alpha_task_id,
                book.alpha_program_hash,
                "research_strategy.portfolio_alpha_authority_retired",
            ),
            (
                RISK_EXPERIMENT_KIND,
                book.risk_task_id,
                book.risk_program_hash,
                "research_strategy.portfolio_risk_authority_retired",
            ),
        ):
            if task_id is None:
                continue
            row = ResearchStrategyPreparation._promoted_book_parent(
                rows,
                task_id,
                kind,
                refusal,
                allow_returns=kind == RISK_EXPERIMENT_KIND and book.risk_surface_hash is None,
            )
            if (
                row.get("program_hash") != program_hash
                or row.get("input_binding_hash") != book.input_binding_hash
            ):
                raise ValueError(f"{refusal}:{task_id}")

    def plan(self, document: dict[str, Any]) -> dict[str, object]:
        """Require exact promoted parents and matured support before preparation.

        Require promoted completed parents and matured economic support before sealing preparation.

        Args:
            document: Explicit frozen portfolio preparation declaration.

        Returns:
            Exact retained plan, source support/counts and legal preparation request; no fit or
            Portfolio call.

        Raises:
            ValueError: Parent uniqueness, input/kind/component/promotion or matured Alpha/Risk
                support is invalid. The Alpha parents are the installed components' lifecycle
                studies, or one lifecycle study of a promoted study's own component.
        """
        require_no_pending_cleanup(self.session.workspace)
        selection_only = set(document) == {"portfolio_book"}
        request = (
            None if selection_only else FrozenPortfolioPreparationRequest.model_validate(document)
        )
        rows = {row["task_id"]: row for row in self.list_experiments()["experiments"]}
        selected_book = None
        if selection_only or (request is not None and request.portfolio_book is not None):
            selection = (
                TypeAdapter(PortfolioBookRequest).validate_python(document["portfolio_book"])
                if request is None
                else request.portfolio_book
            )
            assert selection is not None
            book = self._selected_book(selection, rows)
            if isinstance(book, dict):
                return book
            selected_book = book
            if request is None:
                document = self._book_preparation(selected_book, rows)
                if document.get("status") == "REFUSED":
                    return document
                request = FrozenPortfolioPreparationRequest.model_validate(document)
        assert request is not None
        if selected_book is not None:
            if selected_book.input_binding_hash != request.input_binding_hash or (
                selected_book.risk_task_id is not None
                and selected_book.risk_task_id != request.risk_task_id
            ):
                raise ValueError("research_strategy.portfolio_parent_mismatch")
            if selected_book.risk_task_id is None:
                risk = rows.get(str(request.risk_task_id), {})
                selected_book = selected_book.model_copy(
                    update={
                        "risk_task_id": request.risk_task_id,
                        "risk_program_hash": risk.get("program_hash"),
                    }
                )
                self._require_book_parents(selected_book, rows)
        if len(set(request.alpha_task_ids)) != len(request.alpha_task_ids):
            raise ValueError("research_strategy.duplicate_parent")
        for task_id in request.alpha_task_ids:
            task = self.session.task_control_registry.task(task_id)
            if task.lifecycle is not TaskLifecycle.SUCCEEDED:
                raise ValueError("research_strategy.completed_parent_required")
            row = rows.get(str(task_id), {})
            if row.get("input_binding_hash") != request.input_binding_hash:
                raise ValueError("research_strategy.parent_input_mismatch")
            _require_promoted(row)
        expected = {
            v.component_id for recipe in FROZEN_RESEARCH_BOOK_RECIPES for v in recipe.components
        }
        selected = [rows[str(task)].get("component_recipe_id") for task in request.alpha_task_ids]
        drafted = len(selected) == 1 and _is_study(selected[0])
        risk = rows.get(str(request.risk_task_id), {})
        risk_task = self.session.task_control_registry.task(request.risk_task_id)
        allow_live = (
            risk.get("kind") == RISK_EXPERIMENT_KIND
            and selected_book is None
            and not drafted
            and risk_task.lifecycle is TaskLifecycle.RUNNING
        )
        if not allow_live and risk_task.lifecycle is not TaskLifecycle.SUCCEEDED:
            raise ValueError("research_strategy.completed_parent_required")
        if risk.get("input_binding_hash") != request.input_binding_hash:
            raise ValueError("research_strategy.parent_input_mismatch")
        _require_promoted(risk)
        if selected_book is not None and (
            not drafted or study_component_id(selected_book.alpha_program_hash) != selected[0]
        ):
            raise ValueError("research_strategy.portfolio_parent_mismatch")
        if (not drafted and (set(selected) != expected or len(selected) != len(expected))) or (
            risk.get("kind") not in {RISK_EXPERIMENT_KIND, RISK_RETURN_PREPARATION_KIND}
        ):
            raise ValueError("research_strategy.parent_kind_or_component_mismatch")
        bundle = read_factor_bundle(self.session.workspace, request.input_binding_hash)
        primary = next(
            row
            for row in rows.values()
            if _calibrated(row.get("component_recipe_id"))
            and row["task_id"] in {str(v) for v in request.alpha_task_ids}
        )
        schedule = _economic_schedule(
            self.session.workspace, {**primary, "input_binding_hash": request.input_binding_hash}
        )
        if not schedule:
            raise ValueError("research_strategy.matured_economic_support_absent")
        risk_period = risk["sessions"]
        risk_start = date.fromisoformat(str(risk_period["start"]))
        risk_end = date.fromisoformat(str(risk_period["end"]))
        needed = (schedule[0].formation_session, schedule[-1].formation_session)
        if risk_start > needed[0] or risk_end < needed[1]:
            # The window the strategy needs and the one its Risk study covers, so the way on
            # is a Risk study over that window (RR5d).
            raise ValueError(
                "research_strategy.risk_parent_support_incomplete:"
                f"needed {needed[0]}..{needed[1]}, Risk study {risk_start}..{risk_end}"
            )
        # The Risk history every formation needs before it, judged by the one owner the
        # materialization reads, so a plan admits only what its preparation runs.
        surface_root, surface = self._risk_returns(
            request.risk_task_id, request.input_binding_hash, allow_live=allow_live
        )
        short = risk_history_shortfall(
            CausalRiskReturnReader(surface_root).available_sessions(surface),
            (point.formation_session for point in schedule),
        )
        if short is not None:
            first, held = short
            calendar = list(bundle.sessions)
            earlier = calendar.index(risk_start) - (RISK_HISTORY_SESSIONS - held)
            start = (
                f"a Risk study starting on or before {calendar[earlier]}"
                if risk_start in calendar and earlier >= 0
                else "an input with more history before its first formation"
            )
            raise ValueError(
                "research_strategy.risk_history_insufficient:"
                f"formation {first} has {held} Risk return sessions before it, "
                f"{RISK_HISTORY_SESSIONS} needed, {start}"
            )
        # Same declared inputs retain their content-addressed output home even
        # when a code correction requires a new plan. Existing files are still
        # independently validated by their publishers; no old Task is relabelled.
        previous = sorted(
            (
                task
                for task in self.session.task_control_registry.tasks()
                if task.task_kind == TASK_KIND and self._of(task).request == request
            ),
            key=lambda task: task.admitted_at,
        )
        request_hash = canonical_hash(request.model_dump(mode="json"))
        output_root = (
            self._root(self._of(previous[0])).relative_to(self.session.workspace).as_posix()
            if previous
            else f"artifacts/research-strategy-inputs/{blake3_filename(request_hash)}"
        )
        # The answer names this plan, never the owner's last one, which a concurrent plan
        # may have replaced in between.
        planned = ResearchStrategyPlan.create(
            workspace_manifest_hash=manifest_fields_hash(
                read_research_workspace_manifest(self.session.workspace), PLAN_FIELDS
            ),
            request=request,
            implementation_hash=implementation_hash(),
            selected_book=selected_book,
            artifact_root_relative=output_root,
        )
        self.last_plan = planned
        self._plans.remember(planned)
        return {
            "status": "PLANNED",
            "plan_hash": planned.plan_hash,
            "declaration": request.model_dump(mode="json"),
            "source_start": str(bundle.sessions[0]),
            "source_end": str(bundle.sessions[-1]),
            "fit_calls": 0,
            "portfolio_calls": 0,
            "economic_scope": "POST_OBSERVED_LOCAL_QA_NOT_HOLDOUT_RELEASE",
            "expected_economic_support": {
                "start": str(schedule[0].formation_session),
                "end": str(schedule[-1].formation_session),
                "count": len(schedule),
            },
            "claim": (
                "PREPARE_LOCAL_RESEARCH_AUTHORITY; install and Portfolio PLAN/RUN remain separate"
            ),
            "next_requests": {
                "prepare": {
                    "operation": "RESEARCH_STRATEGY_PREPARE",
                    "experiment_plan_hash": planned.plan_hash,
                }
            },
        }

    def _of(self, task: TaskRecord) -> ResearchStrategyPlan:
        if task.task_kind != TASK_KIND:
            raise ValueError("research_strategy.task_kind_mismatch")
        plan: ResearchStrategyPlan = ResearchStrategyPlan.model_validate(task.input.payload["plan"])
        if task.task_kind != TASK_KIND or (task.input, task.goal, task.plan) != _contract(
            plan, str(task.input.payload["caller"])
        ):
            raise ValueError("research_strategy.task_contract_invalid")
        return plan

    def _require(self, plan: ResearchStrategyPlan) -> None:
        if not is_current(
            IMPLEMENTATION_ROLE, plan.implementation_hash, implementation_hash()
        ) or plan.workspace_manifest_hash != manifest_fields_hash(
            read_research_workspace_manifest(self.session.workspace), PLAN_FIELDS
        ):
            raise ValueError("research_strategy.execution_changed_replan")

    def prepare(
        self, plan_hash: str, *, caller: str, dispatcher: LocalBackgroundDispatcher
    ) -> dict[str, object]:
        """Reuse verified local authority, recover its exact task or dispatch its retained preview.

        Args:
            plan_hash: Exact retained preparation plan.
            caller: Declared operation caller.
            dispatcher: Bounded local dispatcher.

        Returns:
            Verified reuse, explicit missing-outcome refusal, retained recovery or new submission
            metadata.

        Raises:
            ValueError: Exact preview or current retained plan authority is absent.
        """
        existing = next(
            (
                t
                for t in self.session.task_control_registry.tasks()
                if t.task_kind == TASK_KIND
                and self._of(t).plan_hash == plan_hash
                and t.lifecycle is not TaskLifecycle.CANCELLED
            ),
            None,
        )
        if existing is not None:
            if existing.lifecycle is TaskLifecycle.SUCCEEDED:
                prior = self.readback(existing.task_id)
                if prior.get("gap"):
                    return {**prior, "status": "REFUSED", "failure_code": prior["gap"]}
                return {
                    **prior,
                    "status": "REUSED_EXACT",
                    "task_id": None,
                    "publication_task_id": str(existing.task_id),
                }
            if existing.lifecycle is TaskLifecycle.BLOCKED:
                self._require(self._of(existing))
                self.session.task_control_registry.mark_recovery_required(
                    task_id=existing.task_id,
                    failure_code=existing.failure_code or "research_strategy.retry_requested",
                    observed_at=self.clock(),
                    allow_blocked=True,
                )
            if existing.lifecycle in {TaskLifecycle.BLOCKED, TaskLifecycle.RECOVERY_REQUIRED}:
                # This plan's Task only, never another of its kind.
                resumed = dispatcher.resume(
                    {TASK_KIND: ResearchStrategyCommand(self)}, only_task_id=existing.task_id
                )
                if existing.task_id in resumed:
                    return {"status": "REUSED_IN_FLIGHT", "task_id": str(existing.task_id)}
            return self.readback(existing.task_id)
        plan = self._plans.runnable(plan_hash)
        if plan is None:
            raise ValueError("research_strategy.preview_required")
        sent = dispatcher.submit(ResearchStrategyCommand(self, plan, caller))
        return sent.answer(
            next_requests={
                "readback": {
                    "operation": "RESEARCH_STRATEGY_READBACK",
                    "task_id": str(sent.task_id),
                }
            }
            if sent.task_id
            else {},
        )

    def admit(self, plan: ResearchStrategyPlan, caller: str) -> CommandAdmission:
        """Admit current preparation beside the exact Risk writer that proved its returns.

        Args:
            plan: Explicit sealed research strategy plan.
            caller: Declared submitting caller.

        Returns:
            Exact reused or newly admitted preparation task.

        Raises:
            ValueError: Plan/cleanup is invalid or another task must finish or recover.
        """
        with self.session.mutation_gate.hold():
            self._require(plan)
            require_no_pending_cleanup(self.session.workspace)
            registry = self.session.task_control_registry
            for task in registry.tasks():
                if (
                    task.task_kind == TASK_KIND
                    and self._of(task).plan_hash == plan.plan_hash
                    and task.lifecycle is not TaskLifecycle.CANCELLED
                ):
                    return CommandAdmission(task_id=task.task_id, lifecycle=task.lifecycle.value)
                if task.lifecycle not in {
                    TaskLifecycle.SUCCEEDED,
                    TaskLifecycle.CANCELLED,
                    TaskLifecycle.BLOCKED,
                }:
                    if (
                        task.lifecycle is TaskLifecycle.RUNNING
                        and task.task_id == plan.request.risk_task_id
                        and self._live_return_reference(plan) is not None
                    ):
                        continue
                    raise ValueError(
                        f"research_strategy.finish_or_recover_existing_task:{task.task_id}"
                    )
            envelope, goal, workflow = _contract(plan, caller)
            task = registry.admit(
                input_envelope=envelope, goal=goal, plan=workflow, observed_at=self.clock()
            ).record
            return CommandAdmission(task_id=task.task_id, lifecycle=task.lifecycle.value)

    def _live_return_reference(self, plan: ResearchStrategyPlan) -> tuple[Path, str] | None:
        """The source reference for a preparation that only uses the Risk returns."""
        if plan.selected_book is not None or self.live_risk_returns is None:
            return None
        return self.live_risk_returns(plan.request.risk_task_id, plan.request.input_binding_hash)

    def compatibility(self, task: TaskRecord) -> TaskExecutionCompatibility:
        """Bind exact plan schema, workflow, authored request and installed execution identity.

        Args:
            task: Exact admitted preparation task.

        Returns:
            Deterministic execution compatibility declaration.
        """
        plan = self._of(task)
        self._require(plan)
        return TaskExecutionCompatibility.create(
            task_contract_hash=canonical_hash(schema_structure(ResearchStrategyPlan)),
            workflow_definition_hash=task.plan.workflow_definition_hash,
            input_schema_id=task.input.input_schema_id,
            domain_policy_hash=canonical_hash(plan.request.model_dump(mode="json")),
            framework_identity_hash=self.session.execution_identity(plan.implementation_hash),
        )

    def execute(self, task_id: UUID, *, expected_task_hash: str | None = None) -> None:
        """Execute one exact admitted research strategy preparation task.

        Args:
            task_id: Exact retained task.
            expected_task_hash: Optional optimistic task identity.
        """
        task = self.session.task_control_registry.task(task_id)
        self.session.execute_admitted(task, self, self.clock, expected_task_hash)

    def execute_stage(
        self, *, task: TaskRecord, execution: TaskExecution, work_item: WorkItemDefinition
    ) -> StageExecutionResult:
        """Prepare exact frozen research authority with owner-supplied capacity and cancellation.

        Args:
            task: Exact admitted preparation task.
            execution: Current execution declaration.
            work_item: Exact installed preparation stage.

        Returns:
            Ready materialized-input authority evidence, safe-checkpoint cancellation or bounded
            named refusal.
        """
        del execution
        plan = self._of(task)
        try:
            self._require(plan)
            if work_item.stage_id != STAGE:
                raise ValueError("research_strategy.stage_unknown")
            read_factor_bundle(self.session.workspace, plan.request.input_binding_hash)
            # The existing budget owner remains authoritative. The materializer
            # charges actual new packed lanes; shared immutable Parquet stays shared.
            authority = prepare_frozen_portfolio_authority(
                workspace=self.session.workspace,
                request=plan.request,
                output_root=self._root(plan),
                read_experiment=self.read_experiment,
                implementation_hash=plan.implementation_hash,
                observed_at=self.clock(),
                live_returns=self._live_return_reference(plan),
                cancelled=lambda: (
                    self.session.task_control_registry.task(task.task_id).lifecycle
                    is TaskLifecycle.CANCEL_REQUESTED
                ),
                **({"selected_book": plan.selected_book} if plan.selected_book else {}),
            )
            return StageExecutionResult(
                StageDisposition.READY,
                evidence=(
                    TaskEvidence(
                        evidence_kind="research_strategy.materialized_inputs",
                        reference=f"playpen://portfolio-strategy-lab/{CATEGORY}/{authority.authority_hash}",
                        content_hash=authority.authority_hash,
                    ),
                ),
            )
        except (ValueError, OSError, RuntimeError) as error:
            if str(error) == "frozen_portfolio.cancelled_at_safe_checkpoint":
                return StageExecutionResult(StageDisposition.CANCELLED)
            return StageExecutionResult(
                StageDisposition.BLOCKED,
                failure_code=str(getattr(error, "failure_code", str(error)))[:240],
            )

    def _authority(
        self, task: TaskRecord, evidence: tuple[TaskEvidence, ...] | None = None
    ) -> LifecyclePortfolioAuthority:
        plan = self._of(task)
        if evidence is None:
            evidence = self.session.task_control_registry.work_items(task.task_id)[0].evidence
        if (
            len(evidence) != 1
            or evidence[0].reference
            != f"playpen://portfolio-strategy-lab/{CATEGORY}/{evidence[0].content_hash}"
        ):
            raise ValueError("research_strategy.evidence_invalid")
        value = PortfolioResearchArtifactStore(self._root(plan)).load(
            category=CATEGORY,
            content_hash=evidence[0].content_hash,
            model=LifecyclePortfolioAuthority,
            identity_field="authority_hash",
        )
        if (
            value.preparation_request_hash != canonical_hash(plan.request.model_dump(mode="json"))
            or value.preparation_implementation_hash != plan.implementation_hash
            or value.selected_book != plan.selected_book
        ):
            raise ValueError("research_strategy.evidence_binding_mismatch")
        path = (
            PortfolioResearchArtifactStore(self._root(plan)).root
            / CATEGORY
            / f"{blake3_filename(value.authority_hash)}.json"
        )
        for recipe in _books(value):
            source = (
                LifecycleResearchScoreSource(manifest_path=path, recipe=recipe)
                if value.selected_book is None
                else LifecycleResearchScoreSource.drafted(
                    manifest_path=path,
                    strategy_id=recipe.strategy_id,
                    workspace=self.session.workspace,
                )
            )
            if source is None:
                raise ValueError("research_strategy.portfolio_parent_mismatch")
            source.verify()
        return value

    def verify_stage(
        self,
        *,
        task: TaskRecord,
        execution: TaskExecution,
        work_item: WorkItemDefinition,
        evidence: tuple[TaskEvidence, ...],
    ) -> tuple[TaskEvidence, ...]:
        """Require the installed preparation stage and exact retained authority evidence.

        Args:
            task: Exact retained task.
            execution: Current execution declaration.
            work_item: Exact installed preparation stage.
            evidence: Declared materialized-input authority evidence.

        Returns:
            Unchanged verified evidence.

        Raises:
            ValueError: Stage, task plan or exact authority evidence is invalid.
        """
        del execution
        if work_item.stage_id != STAGE:
            raise ValueError("research_strategy.stage_unknown")
        self._authority(task, evidence)
        return evidence

    def readback(self, task_id: UUID) -> dict[str, object]:
        """Read exact prepared authority and any missing complete local QA outcome support.

        Args:
            task_id: Exact retained preparation task.

        Returns:
            Task state, verified authority and explicit replan/install request; preparation grants
            no current activation.
        """
        task = self.session.task_control_registry.task(task_id)
        self._of(task)
        value = self._authority(task) if task.lifecycle is TaskLifecycle.SUCCEEDED else None
        gap = (
            "research_strategy.full_local_qa_outcomes_required"
            if value is not None and value.qa_outcome is None
            else None
        )
        return {
            "status": task.lifecycle.value,
            "task_id": str(task_id),
            "failure_code": task.failure_code,
            **(
                {"detail": LEDGER_REBUILT_DETAIL, "stop_next": LEDGER_REBUILT_NEXT}
                if task.failure_code == "task_control.ledger_rebuilt"
                else {}
            ),
            "authority": value.model_dump(mode="json") if value else None,
            "gap": gap,
            "claim": "INPUTS_READY_NOT_PORTFOLIO_EXECUTED_NO_CURRENT_ACTIVATION",
            "next_requests": {
                "replan": {
                    "operation": "RESEARCH_STRATEGY_PLAN",
                    "experiment_document": self._of(task).request.model_dump(mode="json"),
                    **(
                        {
                            "recovery_task_id": str(task.task_id),
                            "recovery_task_hash": task.record_hash,
                        }
                        if task.lifecycle in {TaskLifecycle.BLOCKED, TaskLifecycle.CANCELLED}
                        else {}
                    ),
                }
            }
            if gap or task.lifecycle in {TaskLifecycle.BLOCKED, TaskLifecycle.CANCELLED}
            else {
                "install_non_default": {
                    "operation": "RESEARCH_STRATEGY_INSTALL",
                    "task_id": str(task_id),
                }
            }
            if value
            else {},
        }

    def install(self, task_id: UUID) -> dict[str, object]:
        """Install exact completed authority as non-default research under mutation ownership.

        Complete local QA outcomes and promoted parents are required. Existing immutable authority
        stays readable; only the research installation pointer changes, and no default strategy or
        current scoring is installed.

        Args:
            task_id: Exact succeeded preparation task.

        Returns:
            Exact reused or newly installed authority, its package identities and each package's
            book controls, which the running Host serves at once.

        Raises:
            ValueError: Cleanup, completion, full outcomes, parent promotion or exact
                configuration/head binding is invalid.
        """
        with self.session.mutation_gate.hold():
            require_no_pending_cleanup(self.session.workspace)
            task = self.session.task_control_registry.task(task_id)
            if task.lifecycle is not TaskLifecycle.SUCCEEDED:
                raise ValueError("research_strategy.completed_preparation_required")
            authority = self._authority(task)
            if authority.qa_outcome is None:
                raise ValueError("research_strategy.full_local_qa_outcomes_required")
            plan = self._of(task)
            rows = {row["task_id"]: row for row in self.list_experiments()["experiments"]}
            if plan.selected_book is not None:
                plan.selected_book.installed_policy()
                self._require_book_parents(plan.selected_book, rows)
            for parent in (*plan.request.alpha_task_ids, plan.request.risk_task_id):
                _require_promoted(rows.get(str(parent), {}))
            store = PortfolioResearchArtifactStore(self._root(plan))
            relative = (
                (store.root / CATEGORY / f"{blake3_filename(authority.authority_hash)}.json")
                .relative_to(self.session.workspace)
                .as_posix()
            )
            binding = ResearchWorkspaceArtifact(artifact_key=ARTIFACT_KEY, relative_path=relative)
            current = read_research_workspace_manifest(self.session.workspace)
            if study_book(authority.components[0].component_id, authority.components) is not None:
                return self._install_drafted(plan, authority, current, binding)
            return self._install_slot(plan, authority, current, binding)

    def _install_slot(
        self,
        plan: ResearchStrategyPlan,
        authority: LifecyclePortfolioAuthority,
        current: ResearchWorkspaceManifest,
        binding: ResearchWorkspaceArtifact,
    ) -> dict[str, object]:
        """Install the installed books' authority in the research slot, beside any drafted
        strategy; the previous slot, when there is one, stays readable. The mutation gate is
        held by the caller."""
        # Validate installation before the atomic manifest publication.
        served = _served(
            install_frozen_strategies(
                artifacts={ARTIFACT_KEY: self.session.workspace / binding.relative_path}
            )
        )
        if (
            current.strategy_installation == "NON_DEFAULT_RESEARCH"
            and current.strategy_artifacts == (binding,)
        ):
            admit_research_workspace(self.session.workspace)
            return {"status": "REUSED_EXACT", "authority_hash": authority.authority_hash, **served}
        if (
            current.strategy_installation not in {"NOT_INSTALLED", "NON_DEFAULT_RESEARCH"}
            or manifest_fields_hash(current, PLAN_FIELDS) != plan.workspace_manifest_hash
        ):
            raise ValueError("research_strategy.existing_installation_or_configuration_changed")
        if current.strategy_installation == "NON_DEFAULT_RESEARCH":
            # Keep the installation readable; validate its bindings before atomically
            # replacing only the research slot, which a workspace of drafted strategies lacks.
            admit_research_workspace(self.session.workspace)
        return self._publish(
            current,
            {"strategy_artifacts": (binding,)},
            authority=authority,
            previous=next(
                (
                    blake3_from_filename(Path(v.relative_path).stem)
                    for v in current.strategy_artifacts
                ),
                None,
            ),
            served=served,
        )

    def _publish(
        self,
        current: ResearchWorkspaceManifest,
        changes: Mapping[str, object],
        *,
        authority: LifecyclePortfolioAuthority,
        previous: str | None,
        served: Mapping[str, object],
    ) -> dict[str, object]:
        """Publish one research installation's manifest change in the one write."""
        values = {
            name: getattr(current, name)
            for name in type(current).model_fields
            if name not in {"kind", "manifest_schema", "manifest_hash"}
        }
        values.update(changes, strategy_installation="NON_DEFAULT_RESEARCH")
        updated = ResearchWorkspaceManifest.create(**values)

        def install(now: ResearchWorkspaceManifest) -> ResearchWorkspaceManifest:
            # The gate is held since `current` was read, so it is the manifest the
            # one write changes; were it not, nothing is installed.
            if now != current:
                raise ValueError("research_strategy.existing_installation_or_configuration_changed")
            return updated

        update_research_workspace_manifest(
            self.session.workspace, install, gate=self.session.mutation_gate
        )
        return {
            "status": "INSTALLED_NON_DEFAULT_RESEARCH",
            "authority_hash": authority.authority_hash,
            "workspace_manifest_hash": updated.manifest_hash,
            "default_strategy_package_id": None,
            "current_scoring_installed": False,
            "previous_non_default_authority_hash": previous,
            **served,
        }

    def _install_drafted(
        self,
        plan: ResearchStrategyPlan,
        authority: LifecyclePortfolioAuthority,
        current: ResearchWorkspaceManifest,
        binding: ResearchWorkspaceArtifact,
    ) -> dict[str, object]:
        """Append a strategy drafted from a study to the research installation list.

        The same authority installed again keeps its minted id; a retired one is refused, since
        retired is terminal. A strategy drafted earlier from the same study's component is
        retired; while a person's activation binds its book, the install is refused. The
        mutation gate is held by the caller.
        """
        held = current.research_strategies or ()
        same = next((v for v in held if v.artifact == binding), None)
        if same is not None and same.status == "RETIRED":
            raise ValueError("research_strategy.drafted_strategy_retired")
        strategy_id = (
            same.strategy_id
            if same is not None
            else f"{DRAFTED_STRATEGY_PREFIX}{uuid7().hex.upper()}"
        )
        # Validate installation before the atomic manifest publication.
        served = _served(
            install_frozen_strategies(
                artifacts={},
                research_strategies={strategy_id: self.session.workspace / binding.relative_path},
                **({"workspace": self.session.workspace} if authority.selected_book else {}),
            ),
            authority.selected_book,
        )
        if same is not None:
            admit_research_workspace(self.session.workspace)
            return {"status": "REUSED_EXACT", "authority_hash": authority.authority_hash, **served}
        if manifest_fields_hash(current, PLAN_FIELDS) != plan.workspace_manifest_hash:
            raise ValueError("research_strategy.existing_installation_or_configuration_changed")
        component = authority.components[0].component_id
        live = {
            v.strategy_id: lifecycle_authority(
                confined(self.session.workspace, v.artifact.relative_path)
            )[1]
            for v in held
            if v.status != "RETIRED"
        }
        earlier = {
            strategy: value.authority_hash
            for strategy, value in live.items()
            if value.components[0].component_id == component
        }
        if any(v.strategy_id in earlier and v.status == "ACTIVE" for v in held):
            raise ValueError("research_strategy.drafted_strategy_active")
        return self._publish(
            current,
            {
                "research_strategies": (
                    *(
                        ResearchStrategyInstallation(
                            strategy_id=v.strategy_id, artifact=v.artifact, status="RETIRED"
                        )
                        if v.strategy_id in earlier
                        else v
                        for v in held
                    ),
                    ResearchStrategyInstallation(
                        strategy_id=strategy_id, artifact=binding, status="INSTALLED"
                    ),
                )
            },
            authority=authority,
            previous=next(iter(earlier.values()), None),
            served=served,
        )


@dataclass
class ResearchStrategyCommand:
    """Dispatch one explicit local research authority preparation plan and declared caller."""

    application: ResearchStrategyPreparation
    plan: ResearchStrategyPlan | None = None
    caller: str = "EXTERNAL_AUTOMATION"
    command_kind: str = TASK_KIND

    def admit(self) -> CommandAdmission:
        """Require the exact local authority preparation preview before admission.

        Require the exact local research authority preparation preview before deterministic
        admission.

        Returns:
            Task admission from the owning application.

        Raises:
            ValueError: Exact preview is absent or declared admission checks refuse.
        """
        if self.plan is None:
            raise ValueError("research_strategy.preview_required")
        return self.application.admit(self.plan, self.caller)

    def execute(self, task_id: UUID, *, expected_task_hash: str | None = None) -> None:
        """Execute one exact task admitted for local research authority preparation.

        Args:
            task_id: Exact retained task.
            expected_task_hash: Optional optimistic task identity.
        """
        self.application.execute(task_id, expected_task_hash=expected_task_hash)
