"""Frozen book recipes over independently materialized local lifecycle research.

This is a historical score source, never a fit owner or current-scoring adapter.
The Host verifies the Alpha executions and materializes their complete scores and
actual market lanes here; the ordinary Portfolio resolver/executor consumes them.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Self
from uuid import UUID

import numpy as np
import numpy.typing as npt
from pydantic import BaseModel, ConfigDict, Field, model_validator

from alphalattice.capabilities.domain_contracts.bounded_memo import stage_canonical_digest
from alphalattice.capabilities.portfolio_backtesting.contracts import (
    MARKED_TO_MARKET_AT_CLOSE_T,
    PortfolioStateTransitionBinding,
)
from alphalattice.capabilities.portfolio_backtesting.reference_marks import ReferenceMarkLane
from alphalattice.foundation.causal_outcomes.execution.methods import build_one_session_recipe
from alphalattice.investment.alpha_research.scores.heterogeneous_product import (
    INSTALLED_HETEROGENEOUS_ALPHA_STRATEGY,
    HeterogeneousAlphaComponentRecipe,
    is_study_component,
)
from alphalattice.investment.alpha_research.scores.product_lifecycle import (
    model_lifecycle_of,
)
from alphalattice.investment.portfolio_strategy_lab.application.contracts import (
    PortfolioResearchSpec,
)
from alphalattice.investment.portfolio_strategy_lab.application.research_experiment import (
    PortfolioDataExclusion,
    SelectedPortfolioBook,
)
from alphalattice.investment.portfolio_strategy_lab.application.strategy_package import (
    ALLOCATION_BASIS_POINTS_TOTAL,
    FrozenSharedMarketInputs,
    ScoreSupport,
    SharedPortfolioArtifactBinding,
    SharedPortfolioInputs,
    StrategyComponentResolution,
    StrategyPackageError,
)
from alphalattice.investment.portfolio_strategy_lab.application.tranche_book_execution import (
    ComponentBookFactory,
    TrancheBookComponent,
    TrancheFormationInputs,
)
from alphalattice.investment.portfolio_strategy_lab.campaign.authority import (
    ResolvedStageSixCovariance,
    load_stage_six_covariance,
)
from alphalattice.investment.portfolio_strategy_lab.contracts import PortfolioScoreMode
from alphalattice.investment.portfolio_strategy_lab.evaluation.walk_forward import (
    CatalogPolicyBook,
    PortfolioDecisionAxes,
)
from alphalattice.investment.portfolio_strategy_lab.policies.catalog import PortfolioPolicyCatalog
from alphalattice.investment.portfolio_strategy_lab.policies.contracts import (
    CausalRankReturnCurveSlice,
)
from alphalattice.investment.portfolio_strategy_lab.policies.post_observed_authority import (
    FrozenHistoricalBookRecipe,
    FrozenHistoricalComponentRecipe,
    _score_receipt,
    resolve_frozen_book_components,
)
from alphalattice.investment.portfolio_strategy_lab.policies.tranche_book import TrancheBookRecipe
from alphalattice.investment.portfolio_strategy_lab.publication.artifacts import (
    PortfolioResearchArtifactStore,
)
from alphalattice.kernel.files import path_spelling, resolved_path
from alphalattice.kernel.identity import BLAKE3_PATTERN, blake3_from_filename

if TYPE_CHECKING:
    from alphalattice.investment.portfolio_strategy_lab.campaign.authority import (
        ForwardSelectedBookRisk,
    )
    from alphalattice.investment.risk_research.surfaces.decomposition import (
        RiskAllocationProjection,
    )

CATEGORY = "lifecycle-research-authorities"
LANES = "lifecycle-research-lanes"
ARTIFACT_KEY = "LIFECYCLE_RESEARCH_STRATEGY_AUTHORITY"
DRAFTED_STRATEGY_PREFIX = "RESEARCH_"
"""The prefix of a minted id of a strategy drafted from a promoted study."""
_HASH = BLAKE3_PATTERN
type FloatArray = npt.NDArray[np.float64]


class LifecycleScoreEvidence(BaseModel):  # type: ignore[misc]
    """Bind one local lifecycle component recipe, score axis and numerical evidence identities."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    component_id: str
    task_id: UUID
    program_hash: str = Field(pattern=_HASH)
    receipt_hash: str = Field(pattern=_HASH)
    component_recipe_hash: str = Field(pattern=_HASH)
    lifecycle_hash: str = Field(pattern=_HASH)
    formation_sessions: tuple[date, ...]
    scores_hash: str = Field(pattern=_HASH)
    component_recipe: HeterogeneousAlphaComponentRecipe | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    """A promoted study's own component, which no installed recipe names; absent for an
    installed component, whose evidence keeps its hash."""

    def recipe(self) -> HeterogeneousAlphaComponentRecipe:
        """The component's recipe: the study's own, else the installed one by its id."""
        return self.component_recipe or INSTALLED_HETEROGENEOUS_ALPHA_STRATEGY.component(
            self.component_id
        )

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_frozen_recipe(self) -> Self:
        """Require installed or study component/lifecycle recipes and ordered score support.

        An installed lifecycle is the light default or the component's full one.

        Returns:
            This contract after its declared consistency checks.

        Raises:
            StrategyPackageError: Component/lifecycle recipe hash or sorted unique formation support
                differs, or a carried recipe is not this component's study.
        """
        study = self.component_recipe
        if study is not None and (
            not is_study_component(study) or study.component_id != self.component_id
        ):
            raise StrategyPackageError("portfolio_application.lifecycle_recipe_or_axis_mismatch")
        recipe = self.recipe()
        if (
            recipe.recipe_hash != self.component_recipe_hash
            or model_lifecycle_of(recipe, self.lifecycle_hash) is None
            or not self.formation_sessions
            or self.formation_sessions != tuple(sorted(set(self.formation_sessions)))
        ):
            raise StrategyPackageError("portfolio_application.lifecycle_recipe_or_axis_mismatch")
        return self


class LocalQAOutcomeBinding(BaseModel):  # type: ignore[misc]
    """Consumed rows of Foundation's admitted QA reader, never a holdout release."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    kind: Literal["LocalQAOutcomeBinding"] = "LocalQAOutcomeBinding"
    purpose: Literal["LOCAL_QA_OBSERVATIONS_NOT_HOLDOUT_RELEASE"] = (
        "LOCAL_QA_OBSERVATIONS_NOT_HOLDOUT_RELEASE"
    )
    input_binding_hash: str = Field(pattern=_HASH)
    method_recipe_hash: str = Field(pattern=_HASH)
    source_rows_hash: str = Field(pattern=_HASH)
    returns_hash: str = Field(pattern=_HASH)
    formation_sessions: tuple[date, ...]
    listing_axis_hash: str = Field(pattern=_HASH)
    through: date
    content_hash: str = Field(pattern=_HASH)

    @classmethod
    def create(cls, **values: Any) -> Self:
        """Seal one local QA outcome binding.

        Args:
            values: Explicit model fields excluding the generated self identity.

        Returns:
            Validated model with canonical content_hash; construction grants no execution or
            publication authority.

        Raises:
            pydantic.ValidationError: Fields or declared consistency violate the concrete model.
        """
        draft = cls.model_construct(**values, content_hash="0" * 64)
        return cls(
            **values,
            content_hash=stage_canonical_digest(
                draft.model_dump(mode="json", exclude={"content_hash"})
            ),
        )

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def verify(self) -> Self:
        """Require exact QA outcome identity, causal support and installed return recipe.

        Returns:
            This contract after its declared consistency checks.

        Raises:
            StrategyPackageError: Canonical identity, nonempty ordered support before through, or
                one-session method recipe differs.
        """
        if (
            self.content_hash
            != stage_canonical_digest(self.model_dump(mode="json", exclude={"content_hash"}))
            or not self.formation_sessions
            or self.formation_sessions != tuple(sorted(set(self.formation_sessions)))
            or self.formation_sessions[-1] >= self.through
            or self.method_recipe_hash != build_one_session_recipe().recipe_hash
        ):
            raise StrategyPackageError("portfolio_application.local_qa_outcome_binding_invalid")
        return self


class LifecyclePortfolioAuthority(BaseModel):  # type: ignore[misc]
    """Bind local lifecycle scores, market execution, calibration and explicit data disposition."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    kind: Literal["LocalLifecyclePortfolioAuthority"] = "LocalLifecyclePortfolioAuthority"
    input_binding_hash: str = Field(pattern=_HASH)
    preparation_request_hash: str = Field(pattern=_HASH)
    preparation_implementation_hash: str = Field(pattern=_HASH)
    components: tuple[LifecycleScoreEvidence, ...]
    formation_sessions: tuple[date, ...]
    ordered_listing_ids: tuple[str, ...]
    decision_hash: str = Field(pattern=_HASH)
    execution_hash: str = Field(pattern=_HASH)
    returns_hash: str = Field(pattern=_HASH)
    adv_hash: str = Field(pattern=_HASH)
    marks_hash: str = Field(pattern=_HASH)
    entry_sessions: tuple[date, ...]
    holding_end_sessions: tuple[date, ...]
    transition: PortfolioStateTransitionBinding
    tradability_decision_hash: str = Field(pattern=_HASH)
    outcome_snapshot_hash: str = Field(pattern=_HASH)
    risk_return_surface_hash: str = Field(pattern=_HASH)
    sector_map_hash: str = Field(pattern=_HASH)
    curve_hash: str = Field(pattern=_HASH)
    latest_calibration_hash: str = Field(pattern=_HASH)
    unavailable_return_policy: Literal["require_complete", "quarantine_listings"]
    data_exclusions: tuple[PortfolioDataExclusion, ...] = ()
    qa_outcome: LocalQAOutcomeBinding | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    selected_book: SelectedPortfolioBook | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    sizing_risk_relative: str | None = Field(default=None, exclude_if=lambda value: value is None)
    authority_hash: str = Field(pattern=_HASH)

    @classmethod
    def create(cls, **values: Any) -> Self:
        """Seal one local lifecycle portfolio authority.

        Args:
            values: Explicit model fields excluding the generated self identity.

        Returns:
            Validated model with canonical authority_hash; construction grants no execution or
            publication authority.

        Raises:
            pydantic.ValidationError: Fields or declared consistency violate the concrete model.
        """
        draft = cls.model_construct(**values, authority_hash="0" * 64)
        return cls(
            **values,
            authority_hash=stage_canonical_digest(
                draft.model_dump(mode="json", exclude={"authority_hash"})
            ),
        )

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_identity(self) -> Self:
        """Require exact lifecycle authority, common axes, causal execution and QA bindings.

        Returns:
            This contract after its declared consistency checks.

        Raises:
            StrategyPackageError: Identity, sorted unique/nonempty axes, entry/end timing,
                close-mark transition, unique components, exclusions or QA input/return/axis/through
                bindings differ.
        """
        if (
            self.authority_hash
            != stage_canonical_digest(self.model_dump(mode="json", exclude={"authority_hash"}))
            or not self.formation_sessions
            or self.formation_sessions != tuple(sorted(set(self.formation_sessions)))
            or not self.ordered_listing_ids
            or self.ordered_listing_ids != tuple(sorted(set(self.ordered_listing_ids)))
            or len(self.entry_sessions) != len(self.formation_sessions)
            or len(self.holding_end_sessions) != len(self.formation_sessions)
            or any(
                entry <= day
                for day, entry in zip(self.formation_sessions, self.entry_sessions, strict=True)
            )
            or self.transition.reference_mark_method != MARKED_TO_MARKET_AT_CLOSE_T
            or any(
                end <= entry
                for entry, end in zip(self.entry_sessions, self.holding_end_sessions, strict=True)
            )
            or not self.components
            or len({v.component_id for v in self.components}) != len(self.components)
            or (self.unavailable_return_policy == "require_complete" and self.data_exclusions)
            or not {v.listing_id for v in self.data_exclusions} <= set(self.ordered_listing_ids)
        ):
            raise StrategyPackageError("portfolio_application.lifecycle_authority_invalid")
        qa = self.qa_outcome
        if qa is not None and (
            qa.input_binding_hash != self.input_binding_hash
            or qa.formation_sessions != self.formation_sessions
            or qa.listing_axis_hash != stage_canonical_digest(self.ordered_listing_ids)
            or qa.returns_hash != self.returns_hash
            or qa.content_hash != self.outcome_snapshot_hash
            or any(end > qa.through for end in self.holding_end_sessions)
        ):
            raise StrategyPackageError("portfolio_application.local_qa_outcome_axis_mismatch")
        book = self.selected_book
        if (book is None and self.sizing_risk_relative is not None) or (
            book is not None
            and (
                book.input_binding_hash != self.input_binding_hash
                or len(self.components) != 1
                or self.components[0].component_recipe is None
                or (self.sizing_risk_relative is None) != (book.risk_surface_hash is None)
            )
        ):
            raise StrategyPackageError("portfolio_application.selected_book_authority_invalid")
        return self


def lifecycle_authority(
    manifest_path: Path,
) -> tuple[PortfolioResearchArtifactStore, LifecyclePortfolioAuthority]:
    """Reopen a sealed lifecycle manifest from its registered category.

    Args:
        manifest_path: Exact content-addressed lifecycle authority manifest.

    Returns:
        Its artifact store and the admitted authority.

    Raises:
        StrategyPackageError: The manifest's location is not its registered category.
    """
    path = manifest_path.resolve()
    digest = blake3_from_filename(path.stem)
    if (
        digest is None
        or path.suffix != ".json"
        or path.parent.name != CATEGORY
        or path.parent.parent.name != "portfolio-strategy-lab"
    ):
        raise StrategyPackageError("portfolio_application.lifecycle_manifest_path_invalid")
    store = PortfolioResearchArtifactStore(path.parents[2])
    return store, store.load(
        category=CATEGORY,
        content_hash=digest,
        model=LifecyclePortfolioAuthority,
        identity_field="authority_hash",
    )


def study_lanes(output_root: Path) -> tuple[frozenset[str], bool]:
    """The lanes a prepared study's authorities cite, and whether each authority could be read.

    Args:
        output_root: The study's own folder of prepared inputs, in the workspace.

    Returns:
        The digests of the lanes, and False when an authority there could not be read. One reached
        through a link is no authority of this folder.

    Raises:
        OSError: The folder cannot be listed.
    """
    cited: set[str] = set()
    whole = True
    folder = output_root.resolve() / "portfolio-strategy-lab" / CATEGORY
    for path in sorted(folder.iterdir()) if folder.is_dir() else ():
        if path.suffix != ".json" or resolved_path(path) != path_spelling(path):
            continue
        try:
            _, authority = lifecycle_authority(path)
        except (OSError, ValueError):
            whole = False
            continue
        cited.update(component.scores_hash for component in authority.components)
        cited.update(
            (
                authority.decision_hash,
                authority.execution_hash,
                authority.returns_hash,
                authority.adv_hash,
                authority.marks_hash,
                authority.curve_hash,
                authority.latest_calibration_hash,
            )
        )
    return frozenset(cited), whole


def study_book(
    strategy_id: str, components: tuple[LifecycleScoreEvidence, ...]
) -> FrozenHistoricalBookRecipe | None:
    """The research book drafted from a promoted study: its one component, sized by `mu.iv0`.

    Args:
        strategy_id: The strategy's minted id.
        components: The lifecycle authority's component evidence.

    Returns:
        The one-component book when the evidence is a single study component, else None.
    """
    if len(components) != 1 or components[0].component_recipe is None:
        return None
    return FrozenHistoricalBookRecipe(
        strategy_id=strategy_id,
        components=(
            FrozenHistoricalComponentRecipe(
                component_id=components[0].component_id,
                allocation_basis_points=ALLOCATION_BASIS_POINTS_TOTAL,
                weight_rule="mu.iv0",
            ),
        ),
    )


class LifecycleResearchScoreSource:
    """One parameterized historical source for any admitted frozen component book."""

    mode: Literal["HISTORICAL_ARRAY_REPLAY"] = "HISTORICAL_ARRAY_REPLAY"

    def __init__(self, *, manifest_path: Path, recipe: FrozenHistoricalBookRecipe) -> None:
        """Reopen a sealed lifecycle manifest and admit the common component support.

        Args:
            manifest_path: Exact content-addressed lifecycle authority manifest in its registered
                category.
            recipe: Declared frozen historical component book recipe.

        Raises:
            StrategyPackageError: Manifest location, required component or common score support is
                invalid.
        """
        self._admit(*lifecycle_authority(manifest_path), recipe)

    @classmethod
    def drafted(
        cls, *, manifest_path: Path, strategy_id: str, workspace: Path | None = None
    ) -> Self | None:
        """A strategy drafted from a study: its authority read once, its book drafted from it.

        Args:
            manifest_path: The drafted strategy's lifecycle authority manifest.
            strategy_id: The strategy's minted id.

        Returns:
            The admitted source, or None when the authority holds no single study component.
        """
        store, manifest = lifecycle_authority(manifest_path)
        book = study_book(strategy_id, manifest.components)
        if book is None:
            return None
        source = cls.__new__(cls)
        source._admit(store, manifest, book, workspace=workspace)
        return source

    def _admit(
        self,
        store: PortfolioResearchArtifactStore,
        manifest: LifecyclePortfolioAuthority,
        recipe: FrozenHistoricalBookRecipe,
        *,
        workspace: Path | None = None,
    ) -> None:
        self.store, self.manifest, self.recipe = store, manifest, recipe
        self._workspace = workspace
        self._components = {v.component_id: v for v in self.manifest.components}
        if any(v.component_id not in self._components for v in recipe.components):
            raise StrategyPackageError("portfolio_application.lifecycle_component_absent")
        starts = [self._components[v.component_id].formation_sessions[0] for v in recipe.components]
        ends = [self._components[v.component_id].formation_sessions[-1] for v in recipe.components]
        self.formation_sessions = tuple(
            day for day in self.manifest.formation_sessions if max(starts) <= day <= min(ends)
        )
        if not self.formation_sessions or any(
            not set(self.formation_sessions)
            <= set(self._components[v.component_id].formation_sessions)
            for v in recipe.components
        ):
            raise StrategyPackageError("portfolio_application.lifecycle_interior_score_gap")
        self.ordered_listing_ids = self.manifest.ordered_listing_ids
        book = manifest.selected_book
        if (
            book is not None
            and isinstance(book.policy, TrancheBookRecipe)
            and book.policy.consumes_mu
        ):
            rows = self._rows(manifest.formation_sessions)
            latest = self._lane(
                manifest.latest_calibration_hash, (len(manifest.formation_sessions),), "<i8"
            )
            first = next((i for i, row in enumerate(rows) if latest[row] >= 0), len(rows))
            self.formation_sessions = self.formation_sessions[first:]
            if not self.formation_sessions:
                raise StrategyPackageError("portfolio_application.selected_book_curve_unavailable")

    @property
    def evidence_identity_hash(self) -> str:
        """Read the admitted lifecycle authority identity.

        Returns:
            Manifest authority_hash.
        """
        return self.manifest.authority_hash

    @property
    def model_lifecycle_hashes(self) -> dict[str, str]:
        """The lifecycle of each book component whose studies ran other than its full one.

        A package states these and no others, so a book of full lifecycles keeps its hash.

        Returns:
            Component id to lifecycle hash, for the light ones only.
        """
        hashes = {}
        for value in self.recipe.components:
            evidence = self._components[value.component_id]
            if model_lifecycle_of(evidence.recipe(), evidence.lifecycle_hash) != "FULL":
                hashes[value.component_id] = evidence.lifecycle_hash
        return hashes

    @property
    def tradability_decision_hash(self) -> str:
        """Read the declared lifecycle tradability decision identity.

        Returns:
            Manifest tradability_decision_hash.
        """
        return self.manifest.tradability_decision_hash

    @property
    def execution_outcome_manifest_hash(self) -> str:
        """Read the declared lifecycle execution outcome identity.

        Returns:
            Manifest outcome_snapshot_hash.
        """
        return self.manifest.outcome_snapshot_hash

    def support(self, *, spec: PortfolioResearchSpec) -> ScoreSupport:
        """Verify manifest bindings and expose frozen shared market/artifact support.

        Args:
            spec: Research controls unused by this frozen support declaration.

        Returns:
            Verified lifecycle score axes and shared market/Risk/sector artifact bindings.
        """
        del spec
        self._verify_manifest()
        book = self.manifest.selected_book
        return ScoreSupport(
            owner_id="local_lifecycle_research",
            lane="VERIFIED_LOCAL_LIFECYCLE_SCORES",
            identity_hash=self.evidence_identity_hash,
            formation_sessions=self.formation_sessions,
            ordered_listing_ids=self.ordered_listing_ids,
            frozen_shared_market_source=self,
            catalog_selection_width=(
                book.top_k
                if book is not None and not isinstance(book.policy, TrancheBookRecipe)
                else None
            ),
            shared_artifacts=SharedPortfolioArtifactBinding(
                artifact_root=self.store.root.parent,
                risk_return_surface_hash=self.manifest.risk_return_surface_hash,
                sector_map_hash=self.manifest.sector_map_hash,
                input_binding_hash=self.manifest.input_binding_hash,
            ),
        )

    def _lane(self, identity: str, shape: tuple[int, ...], dtype: str = "<f8") -> npt.NDArray[Any]:
        payload = self.store.load_packed_bytes(category=LANES, content_hash=identity)
        if len(payload) != int(np.prod(shape)) * np.dtype(dtype).itemsize:
            raise StrategyPackageError("portfolio_application.lifecycle_lane_axis_invalid")
        return np.frombuffer(payload, dtype=dtype).reshape(shape)

    def _verify_manifest(self) -> None:
        self.store.load(
            category=CATEGORY,
            content_hash=self.manifest.authority_hash,
            model=LifecyclePortfolioAuthority,
            identity_field="authority_hash",
        )

    def _rows(self, axis: tuple[date, ...]) -> list[int]:
        positions = {day: i for i, day in enumerate(axis)}
        return [positions[day] for day in self.formation_sessions]

    def verify(self) -> None:
        """Prove packed lanes and causal curve admissibility without executing a book."""
        self.resolve()
        for component in self.manifest.components:
            scores = self._lane(
                component.scores_hash,
                (len(component.formation_sessions), len(self.ordered_listing_ids)),
            )
            if np.isinf(scores).any():
                raise StrategyPackageError("portfolio_application.lifecycle_score_values_invalid")
        count = len(self.manifest.formation_sessions)
        curve = self._lane(self.manifest.curve_hash, (count, 20))
        latest = self._lane(self.manifest.latest_calibration_hash, (count,), "<i8")
        rows = self._rows(self.manifest.formation_sessions)
        book = self.manifest.selected_book
        uses_selected_curve = (
            book is not None
            and isinstance(book.policy, TrancheBookRecipe)
            and book.policy.consumes_mu
        )
        if uses_selected_curve or (
            book is None and any(c.weight_rule == "mu.iv0" for c in self.recipe.components)
        ):
            for local, row in enumerate(rows):
                if book is None and local < self.recipe.sizing_activation_formation:
                    continue
                last = int(latest[row])
                if (
                    not np.isfinite(curve[row]).all()
                    or not 0 <= last < row
                    or self.manifest.holding_end_sessions[last]
                    > self.manifest.formation_sessions[row]
                ):
                    raise StrategyPackageError("portfolio_application.lifecycle_curve_not_causal")

    def resolve(self) -> FrozenSharedMarketInputs:
        """The same score authority also binds its immutable observed market lanes."""
        self._verify_manifest()
        m = self.manifest
        shape = (len(m.formation_sessions), len(m.ordered_listing_ids))
        rows = self._rows(m.formation_sessions)
        decision = self._lane(m.decision_hash, shape, "?")[rows]
        execution = self._lane(m.execution_hash, shape, "?")[rows]
        returns = self._lane(m.returns_hash, shape)[rows]
        marks = self._lane(m.marks_hash, shape)[rows]
        if np.isinf(returns).any() or not np.isfinite(returns[decision]).all():
            raise StrategyPackageError("portfolio_application.lifecycle_market_values_invalid")
        return FrozenSharedMarketInputs(
            formation_sessions=self.formation_sessions,
            ordered_listing_ids=self.ordered_listing_ids,
            decision_eligible=decision,
            execution_available=execution,
            realized_simple_returns=returns,
            causal_adv20=self._lane(m.adv_hash, shape)[rows],
            reference_mark=ReferenceMarkLane(
                method=m.transition.reference_mark_method,
                marks_by_session=dict(zip(self.formation_sessions, marks, strict=True)),
                entry_session_by_formation={
                    day: m.entry_sessions[index]
                    for day, index in zip(self.formation_sessions, rows, strict=True)
                },
                state_transition_binding_hash=m.transition.binding_hash,
            ),
        )

    def resolve_components(
        self, *, shared: SharedPortfolioInputs, spec: PortfolioResearchSpec
    ) -> StrategyComponentResolution:
        """Verify lifecycle authority and align component/calibration arrays.

        Verify lifecycle authority and resolve exact component/calibration arrays on shared support.

        Args:
            shared: Exact common portfolio source, listing and execution support.
            spec: Admitted research controls selecting declared input consumption.

        Returns:
            Frozen component resolution from content-addressed score, curve and calibration lanes.

        Raises:
            StrategyPackageError: Shared formation support differs or retained manifest/array
                verification fails.
        """
        del spec
        self.verify()
        if shared.formation_sessions != self.formation_sessions:
            raise StrategyPackageError("portfolio_application.lifecycle_book_support_changed")
        scores = {}
        for recipe_component in self.recipe.components:
            component = self._components[recipe_component.component_id]
            scores[component.component_id] = self._lane(
                component.scores_hash,
                (len(component.formation_sessions), len(self.ordered_listing_ids)),
            )[self._rows(component.formation_sessions)]
        if self.manifest.selected_book is not None:
            component_id = self.recipe.components[0].component_id
            return self._resolve_selected_book(
                self.manifest.selected_book, component_id, scores[component_id], shared
            )
        rows = self._rows(self.manifest.formation_sessions)
        return resolve_frozen_book_components(
            recipe=self.recipe,
            authority_hash=self.evidence_identity_hash,
            authority_sessions=self.formation_sessions,
            ordered_listing_ids=self.ordered_listing_ids,
            score_arrays=scores,
            shared=shared,
            curve=self._lane(self.manifest.curve_hash, (len(self.manifest.formation_sessions), 20))[
                rows
            ],
            latest=self._lane(
                self.manifest.latest_calibration_hash,
                (len(self.manifest.formation_sessions),),
                "<i8",
            )[rows],
        )

    def _sizing_risk(self, book: SelectedPortfolioBook) -> ResolvedStageSixCovariance:
        lane = open_selected_book_risk(self._workspace, self.manifest.sizing_risk_relative, book)
        if not set(self.formation_sessions) <= set(lane.formation_sessions) or not set(
            self.ordered_listing_ids
        ) <= set(lane.ordered_listing_ids):
            raise StrategyPackageError("portfolio_application.selected_book_risk_axis_incomplete")
        return lane

    def verify_selected_risk(self) -> None:
        """Check the selected sizing surface at installation, before publishing the package."""
        book = self.manifest.selected_book
        if book is not None and book.risk_surface_hash is not None:
            self._sizing_risk(book)

    def _resolve_selected_book(
        self,
        book: SelectedPortfolioBook,
        component_id: str,
        scores: FloatArray,
        shared: SharedPortfolioInputs,
    ) -> StrategyComponentResolution:
        policy = book.policy
        tranche = isinstance(policy, TrancheBookRecipe)
        risk = self._sizing_risk(book) if not tranche or policy.consumes_risk else None
        component = selected_book_component(
            book=book,
            component_id=component_id,
            workspace=shared.workspace,
            scores=scores,
            decision_eligible=shared.decision_eligible,
            risk=risk,
            curves=self._selected_curves() if tranche and policy.consumes_mu else (),
        )
        return StrategyComponentResolution(
            components=(component,),
            score_receipt_hashes=tuple(
                _score_receipt(
                    authority_hash=self.evidence_identity_hash,
                    strategy_id=self.recipe.strategy_id,
                    session=session,
                    rows=(scores[i],),
                )
                for i, session in enumerate(self.formation_sessions)
            ),
        )

    def _selected_curves(self) -> tuple[CausalRankReturnCurveSlice, ...]:
        manifest = self.manifest
        count = len(manifest.formation_sessions)
        curves = self._lane(manifest.curve_hash, (count, 20))
        latest = self._lane(manifest.latest_calibration_hash, (count,), "<i8")
        return tuple(
            CausalRankReturnCurveSlice(
                formation_index=i,
                formation_session=session,
                bucket_means=curves[row],
                bucket_support_counts=(0,) * 20,
                admitted_formation_count=int(latest[row]) + 1,
                disposition="AVAILABLE",
                curve_hash=manifest.curve_hash,
            )
            for i, (session, row) in enumerate(
                zip(self.formation_sessions, self._rows(manifest.formation_sessions), strict=True)
            )
        )


def open_selected_book_risk(
    workspace: Path | None, relative: str | None, book: SelectedPortfolioBook
) -> ResolvedStageSixCovariance:
    """Reopen the exact linked Risk method and evidence under the installed workspace."""
    if relative is None or workspace is None or book.risk_surface_hash is None:
        raise StrategyPackageError("portfolio_application.selected_book_risk_unavailable")
    root = (workspace / relative).resolve()
    if not path_spelling(root).is_relative_to(resolved_path(workspace)):
        raise StrategyPackageError("portfolio_application.selected_book_risk_unavailable")
    return load_stage_six_covariance(evidence_root=root, surface_hash=book.risk_surface_hash)


def selected_book_component(
    *,
    book: SelectedPortfolioBook,
    component_id: str,
    workspace: PortfolioDecisionAxes,
    scores: FloatArray,
    decision_eligible: npt.NDArray[np.bool_],
    risk: ResolvedStageSixCovariance | ForwardSelectedBookRisk | None,
    curves: tuple[CausalRankReturnCurveSlice, ...] = (),
) -> ComponentBookFactory:
    """Bind a selected policy's existing executor to the decision inputs for its sessions."""
    adapter = book.installed_policy()
    policy = book.policy
    sessions, listings = tuple(workspace.formation_sessions), tuple(workspace.ordered_listing_ids)
    eligible = decision_eligible & np.isfinite(scores)
    if isinstance(policy, TrancheBookRecipe):
        allocations: tuple[RiskAllocationProjection | None, ...]
        if policy.consumes_risk:
            if risk is None:
                raise StrategyPackageError("portfolio_application.selected_book_risk_unavailable")
            allocations = risk.allocation_projections(sessions=sessions, listing_ids=listings)
        else:
            allocations = (None,) * len(sessions)
        return TrancheBookComponent(
            component_id=component_id,
            allocation_basis_points=ALLOCATION_BASIS_POINTS_TOTAL,
            recipe=policy,
            formations=tuple(
                TrancheFormationInputs(
                    formation_session=session,
                    scores=scores[index],
                    decision_eligible=eligible[index],
                    risk_allocation=projection,
                    causal_rank_return_curve=curve,
                )
                for index, (session, projection, curve) in enumerate(
                    zip(sessions, allocations, curves or (None,) * len(sessions), strict=True)
                )
            ),
            ordered_listing_ids=listings,
            sector_exposure_matrix=workspace.sector_exposure_matrix,
            equal_weight_sector_exposure=workspace.equal_weight_sector_exposure,
            attribution_required=False,
        )
    if risk is None:
        raise StrategyPackageError("portfolio_application.selected_book_risk_unavailable")
    return CatalogPolicyBook(
        component_id=component_id,
        allocation_basis_points=ALLOCATION_BASIS_POINTS_TOTAL,
        candidate_id=component_id,
        policy=policy,
        policies=PortfolioPolicyCatalog((adapter,)),
        workspace=_SelectedPolicyInputs(workspace, component_id, scores, eligible),
        covariance_for=lambda days: risk.covariance_lane(sessions=days, listing_ids=listings),
        covariance_surface_hash=risk.surface_hash,
        top_k=policy.top_k,
    )


@dataclass(frozen=True, slots=True)
class _SelectedPolicyInputs:
    """Present one installed score lane to the same catalog decision provider as the study."""

    workspace: PortfolioDecisionAxes
    component_id: str
    score_values: FloatArray
    decision_eligible: npt.NDArray[np.bool_]
    covariances: None = None

    @property
    def scores(self) -> dict[tuple[str, PortfolioScoreMode], FloatArray]:
        return {(self.component_id, PortfolioScoreMode.STOCK_ONLY): self.score_values}

    def __getattr__(self, name: str) -> Any:
        return getattr(self.workspace, name)
