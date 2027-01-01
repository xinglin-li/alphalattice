"""Conditional Portfolio intent and observed settlement, without a second engine."""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Literal, NamedTuple, Protocol, Self, cast, runtime_checkable
from uuid import UUID

import numpy as np
import numpy.typing as npt
import pyarrow as pa
from pydantic import BaseModel, ConfigDict, Field, model_validator

from alphalattice.capabilities.data.enums import ExecutionSessionStatus
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.domain_contracts.sealing import (
    scoped_model_digest,
    scoped_payload_digest,
    seal_payload_digest,
    seal_scoped_model,
)
from alphalattice.capabilities.portfolio_backtesting.contracts import (
    FloatArray,
    PortfolioCostPolicy,
    PortfolioDecisionProvider,
    PortfolioPerSideCostAssumption,
    PortfolioWalkForwardState,
)
from alphalattice.capabilities.portfolio_backtesting.execution import (
    TOLERANCE,
    drift_holdings,
    execute_portfolio_entry,
    mark_book_to_session_close,
)
from alphalattice.capabilities.portfolio_backtesting.state import validate_portfolio_state
from alphalattice.foundation.causal_outcomes.execution.compile import _ELIGIBLE
from alphalattice.foundation.causal_outcomes.execution.contracts import (
    CausalExecutionSchedulePoint,
    LocalQAMarketSnapshot,
)
from alphalattice.foundation.causal_outcomes.execution.methods import (
    ExecutionDividendWindows,
    build_one_session_recipe,
)
from alphalattice.foundation.causal_outcomes.execution.readers import local_qa_point_rows
from alphalattice.foundation.market_data_ops.returns.execution import (
    admitted_open_to_open_simple_returns,
)
from alphalattice.foundation.market_data_ops.sources.contracts import CorporateActionEvent
from alphalattice.foundation.market_data_ops.storage.listing_terms import (
    WorkbookCoverage,
    workbook_coverage,
)
from alphalattice.foundation.market_data_ops.storage.rebase import RawBarRebase
from alphalattice.investment.portfolio_strategy_lab.application.calibration import (
    PreparedPortfolioBookInput,
    PreparedPortfolioComponentInput,
)
from alphalattice.investment.portfolio_strategy_lab.application.file_day import FileDayAnswer
from alphalattice.investment.portfolio_strategy_lab.application.limited_day import (
    DayLimits,
    DayRules,
    HeldToLimits,
    day_limits,
    hold_to_limits,
    rules_of,
    shared_out,
)
from alphalattice.investment.portfolio_strategy_lab.application.lot_execution import (
    HeldPaper,
    advance_paper_book,
    paper_turnover,
)
from alphalattice.investment.portfolio_strategy_lab.application.research_experiment import (
    SelectedPortfolioBook,
)
from alphalattice.investment.portfolio_strategy_lab.application.strategy_package import (
    FrozenStrategyPackage,
)
from alphalattice.investment.portfolio_strategy_lab.application.tranche_book_execution import (
    CappedSleeveBookProvider,
    ComponentBookPlan,
    ComponentBookProvider,
    build_component_book,
    first_short_formation,
)
from alphalattice.investment.portfolio_strategy_lab.optimizer.service import (
    _FEASIBILITY_WEIGHT_TOLERANCE,
)
from alphalattice.investment.portfolio_strategy_lab.policies.contracts import policy_recipe_hash
from alphalattice.investment.portfolio_strategy_lab.policies.post_observed_authority import (
    FrozenHistoricalBookRecipe,
)
from alphalattice.investment.portfolio_strategy_lab.policies.tranche_book import TrancheBookRecipe
from alphalattice.kernel.identity import BLAKE3_PATTERN
from alphalattice.markets import market


class _Sealed(BaseModel):  # type: ignore[misc]
    model_config = ConfigDict(extra="forbid", frozen=True)
    content_hash: str = Field(pattern=BLAKE3_PATTERN)

    @classmethod
    def create(cls, **values: object) -> Self:
        values.pop("content_hash", None)  # a record re-sealed from an earlier one's fields
        return seal_scoped_model(cls, values, field="content_hash", digest=canonical_hash)

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def identity(self) -> Self:
        digest = scoped_model_digest(self, "content_hash", digest=canonical_hash)
        if self.content_hash != digest or not self._parts_sealed():
            raise ValueError("portfolio_update.identity_invalid")
        return self

    def _parts_sealed(self) -> bool:
        """Whether the record's further identities agree with its content; a record has none."""
        return True


class PortfolioEntryBook(_Sealed):
    """Book immediately after one entry. It contains no later holding return.

    Sleeves remain the policy's target attribution, as in the historical engine;
    the next projection reconciles failed fills with the executed weights.
    """

    schedule: CausalExecutionSchedulePoint
    next_position: int = Field(ge=1)
    weights: tuple[float, ...]
    cash: float
    sleeves: tuple[tuple[float, ...], ...]
    paper: HeldPaper | None = Field(default=None, exclude_if=lambda v: v is None)
    component_sleeve_counts: tuple[int, ...] = Field(default=(), exclude_if=lambda v: not v)
    part_cash: tuple[float, ...] = Field(default=(), exclude_if=lambda v: not v)
    """Only a strategy file's book has it: each part's own cash, its sleeve being what the part
    holds after the entry."""
    unlimited: tuple[float, ...] = Field(default=(), exclude_if=lambda v: not v)
    """Only an installed strategy's book that its owner's limits hold back has it: what it would
    hold had none been set, which its next day is decided from. Its sleeves are of that book."""

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def state(self) -> Self:
        """Require normalized carry and finite sleeves within the optimizer's feasibility bound.

        Returns:
            This contract after its declared consistency checks.

        Raises:
            ValueError: Weights/cash/reference state, sleeve shape/finiteness or per-component
                sleeve count/mass violates the declared carry contract, or a file's parts are not
                together the book.
        """
        weights: FloatArray = np.asarray(self.weights, dtype=np.float64)
        validate_portfolio_state(
            PortfolioWalkForwardState(
                pretrade_weights=weights,
                pretrade_cash=self.cash,
                optimizer_reference=weights,
                optimizer_reference_cash=self.cash,
            ),
            len(self.weights),
        )
        sleeves: FloatArray = np.asarray(self.sleeves, dtype=np.float64)
        if (
            sleeves.ndim != 2
            or sleeves.shape[1] != weights.size
            or not np.isfinite(sleeves).all()
            or np.any(sleeves < -_FEASIBILITY_WEIGHT_TOLERANCE)
            or (
                not (self.component_sleeve_counts or self.part_cash)
                and abs(float(sleeves.sum()) - 1.0) > 1e-8
            )
        ):
            raise ValueError("portfolio_update.sleeve_state_invalid")
        if self.component_sleeve_counts:
            if any(n <= 0 for n in self.component_sleeve_counts) or sum(
                self.component_sleeve_counts
            ) != len(sleeves):
                raise ValueError("portfolio_update.component_sleeve_axis_invalid")
            start = 0
            for count in self.component_sleeve_counts:
                if abs(float(sleeves[start : start + count].sum()) - 1.0) > 1e-8:
                    raise ValueError("portfolio_update.component_sleeve_mass_invalid")
                start += count
        if self.part_cash:
            cash: FloatArray = np.asarray(self.part_cash, dtype=np.float64)
            if (
                self.component_sleeve_counts
                or len(cash) != len(sleeves)
                or not np.isfinite(cash).all()
                or np.any(cash < 0)
                or abs(float(cash.sum()) - self.cash) > TOLERANCE
                or np.abs(sleeves.sum(axis=0) - weights).max() > TOLERANCE
            ):
                raise ValueError("portfolio_update.part_state_invalid")
        if self.unlimited:
            free: FloatArray = np.asarray(self.unlimited, dtype=np.float64)
            if self.part_cash or free.shape != weights.shape:
                raise ValueError("portfolio_update.unlimited_state_invalid")
            cash_left = _cash_beside(free)
            validate_portfolio_state(
                PortfolioWalkForwardState(
                    pretrade_weights=free,
                    pretrade_cash=cash_left,
                    optimizer_reference=free,
                    optimizer_reference_cash=cash_left,
                ),
                len(weights),
            )
        return self


def _cash_beside(weights: FloatArray) -> float:
    """What a book of these shares leaves in cash."""
    return max(1.0 - float(weights.sum()), 0.0)


type DayInput = PreparedPortfolioComponentInput | PreparedPortfolioBookInput | FileDayAnswer
"""What one session's decision starts from: a model's prepared scores, or a file's own answer."""


class RunningBook(_Sealed):
    """What a checkpoint of either kind is to the estimate and the settlement of a day.

    A checkpoint that later ones continue on a longer axis gives all of them its history.
    """

    if TYPE_CHECKING:
        kind: str
        ordered_listing_ids: tuple[str, ...]
        listing_labels: tuple[str, ...]
        initial_book: PortfolioEntryBook
        lineage_root_hash: str | None
        previous_checkpoint_hash: str | None
        source_hashes: tuple[str, ...]

    @property
    def strategy(self) -> str:
        """The running strategy, by the id its days are kept and asked for under."""
        raise NotImplementedError

    @property
    def runs_bytes(self) -> str:
        """What runs, by its exact content: the package, or the judged file."""
        raise NotImplementedError

    @property
    def decides(self) -> tuple[date, date]:
        """The first and the last session it can decide."""
        raise NotImplementedError

    def on_todays_names(self, labels: Mapping[str, str], *, source_hash: str) -> Self:
        """This running book on an axis that also holds `labels`' names, each with its symbol, of
        the list's version `source_hash`; itself when it has them all."""
        raise NotImplementedError

    @property
    def history_hash(self) -> str:
        """Read the retained continuation lineage root or the checkpoint content fallback.

        Returns:
            lineage_root_hash when present, otherwise content_hash.
        """
        return self.lineage_root_hash or self.content_hash


class PortfolioDecisionCheckpoint(RunningBook):
    """A full starting state and one fixed model/axis epoch, admitted explicitly.

    An operator's QA admission, or a person's activation of a reviewed book that runs its
    strategy forward (LS1, OW12): then the person's time and the book are named, and the
    starting state is that book's sealed last state.
    """

    kind: Literal["PortfolioDecisionCheckpoint"] = "PortfolioDecisionCheckpoint"
    purpose: Literal[
        "POST_OBSERVED_QA_NOT_FORWARD_ADMISSION", "PERSON_ACTIVATED_FORWARD_RESEARCH"
    ] = "POST_OBSERVED_QA_NOT_FORWARD_ADMISSION"
    activated_at: datetime | None = Field(default=None, exclude_if=lambda v: v is None)
    book_task_id: UUID | None = Field(default=None, exclude_if=lambda v: v is None)
    package: FrozenStrategyPackage
    recipe: FrozenHistoricalBookRecipe
    selected_book: SelectedPortfolioBook | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    selected_risk_relative: str | None = Field(default=None, exclude_if=lambda value: value is None)
    ordered_listing_ids: tuple[str, ...]
    listing_labels: tuple[str, ...]
    model_authority_hash: str = Field(pattern=BLAKE3_PATTERN)
    inference_recipe_hash: str = Field(pattern=BLAKE3_PATTERN)
    epoch_start: date
    epoch_end: date
    formation_sessions: tuple[date, ...]
    initial_book: PortfolioEntryBook
    source_hashes: tuple[str, ...] = Field(min_length=1)
    component_authority_hashes: tuple[str, ...] = Field(default=(), exclude_if=lambda v: not v)
    component_recipe_hashes: tuple[str, ...] = Field(default=(), exclude_if=lambda v: not v)
    lineage_root_hash: str | None = Field(
        default=None, pattern=BLAKE3_PATTERN, exclude_if=lambda v: v is None
    )
    previous_checkpoint_hash: str | None = Field(
        default=None, pattern=BLAKE3_PATTERN, exclude_if=lambda v: v is None
    )

    @property
    def strategy(self) -> str:
        """The package's strategy."""
        return str(self.package.strategy_id)

    @property
    def runs_bytes(self) -> str:
        """The package's own hash."""
        return str(self.package.package_hash)

    @property
    def decides(self) -> tuple[date, date]:
        """The model epoch it was admitted on."""
        return self.epoch_start, self.epoch_end

    def on_todays_names(self, labels: Mapping[str, str], *, source_hash: str) -> Self:
        """The names today's models admit beside those it holds."""
        return cast(
            "Self",
            transition_decision_checkpoint(self, candidate_labels=labels, source_hash=source_hash),
        )

    @property
    def model_recipe_hashes(self) -> tuple[str, ...]:
        """Read per-component model recipes with compatible single-component fallback.

        Returns:
            Declared component_recipe_hashes, otherwise the one inference_recipe_hash.
        """
        return self.component_recipe_hashes or (self.inference_recipe_hash,)

    @property
    def model_authority_hashes(self) -> tuple[str, ...]:
        """Read per-component model authority with compatible single-component fallback.

        Returns:
            Declared component_authority_hashes, otherwise the one model_authority_hash.
        """
        return self.component_authority_hashes or (self.model_authority_hash,)

    def calibrates(self, component_index: int) -> bool:
        """Whether this component's executable policy consumes the causal rank curve."""
        if self.selected_book is None:
            return self.recipe.components[component_index].weight_rule == "mu.iv0"
        policy = self.selected_book.policy
        return isinstance(policy, TrancheBookRecipe) and policy.consumes_mu

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def binding(self) -> Self:
        """Require coherent frozen policy, component authority, axes and entry carry position.

        Returns:
            This contract after its declared consistency checks.

        Raises:
            ValueError: Package/policy/allocation/component plan disagrees, component model
                authority is partial, listing/formation/book/sleeve axes differ, entry
                position/clock is invalid or ordered component authority/recipe hashes contradict
                the declared aggregate bindings.
        """
        policy, component = self.package.frozen_policy, self.recipe.components
        axis, book = self.ordered_listing_ids, self.initial_book
        selected = self.selected_book
        recipe_hash = (
            self.recipe.recipe_hash if selected is None else policy_recipe_hash(selected.policy)
        )
        if selected is None:
            sleeve_rows = self.recipe.tranches * len(component)
        else:
            if len(component) != 1 or self.purpose != "PERSON_ACTIVATED_FORWARD_RESEARCH":
                raise ValueError("portfolio_update.checkpoint_selection_invalid")
            sleeve_rows = (
                selected.policy.tranches if isinstance(selected.policy, TrancheBookRecipe) else 1
            )
        if (
            policy is None
            or policy.policy_recipe_hash != recipe_hash
            or (
                self.selected_risk_relative is not None
                and (selected is None or selected.risk_surface_hash is None)
            )
            or self.package.strategy_id != self.recipe.strategy_id
            or not component
            or sum(c.allocation_basis_points for c in component) != 10_000
            or self.package.component_ids != tuple(c.component_id for c in component)
            or len(self.package.component_plan) != len(component)
            or len(self.model_recipe_hashes) != len(component)
            or (bool(self.component_authority_hashes) != bool(self.component_recipe_hashes))
            or (len(component) > 1 and not self.component_authority_hashes)
            or not axis
            or axis != tuple(sorted(set(axis)))
            or len(self.listing_labels) != len(axis)
            or len(book.weights) != len(axis)
            or len(book.sleeves) != sleeve_rows
            or (
                len(component) > 1
                and book.component_sleeve_counts != (self.recipe.tranches,) * len(component)
            )
            or (
                selected is None
                and len(self.formation_sessions) <= self.recipe.sizing_activation_formation
            )
            or self.formation_sessions != tuple(sorted(set(self.formation_sessions)))
            or book.next_position >= len(self.formation_sessions)
            or self.formation_sessions[book.next_position] != book.schedule.entry_session
            or self.formation_sessions[book.next_position - 1] != book.schedule.formation_session
            or not self.epoch_start <= book.schedule.entry_session <= self.epoch_end
        ):
            raise ValueError("portfolio_update.checkpoint_invalid")
        if self.component_authority_hashes and (
            len(self.component_authority_hashes) != len(component)
            or self.model_authority_hash
            != canonical_hash(
                tuple(zip(self.package.component_ids, self.component_authority_hashes, strict=True))
            )
            or self.inference_recipe_hash
            != canonical_hash(
                tuple(zip(self.package.component_ids, self.component_recipe_hashes, strict=True))
            )
        ):
            raise ValueError("portfolio_update.component_authority_binding_invalid")
        # A person's activation names its time and its book; a QA admission names neither.
        forward = self.purpose == "PERSON_ACTIVATED_FORWARD_RESEARCH"
        if (
            forward != (self.activated_at is not None)
            or forward != (self.book_task_id is not None)
            or (self.activated_at is not None and self.activated_at.utcoffset() is None)
        ):
            raise ValueError("portfolio_update.checkpoint_activation_invalid")
        return self


class PortfolioConditionalProposal(_Sealed):
    """Rule-bound intent: estimates and conditional execution weights are distinct."""

    kind: Literal["PortfolioConditionalProposal"] = "PortfolioConditionalProposal"
    checkpoint_hash: str
    input: DayInput
    book: PortfolioEntryBook
    schedule: CausalExecutionSchedulePoint
    source_snapshot_hash: str
    reference_weights: tuple[float, ...]
    close_weights: tuple[float, ...]
    close_cash: float
    estimated_weights: tuple[float, ...]
    estimated_weight_changes: tuple[float, ...]
    estimate_disposition: Literal["CLOSE_MARKED_ESTIMATE_NOT_EXECUTION_TARGET"] = (
        "CLOSE_MARKED_ESTIMATE_NOT_EXECUTION_TARGET"
    )
    execution_semantics: Literal["SEALED_INPUTS_AT_OBSERVED_ENTRY_NO_NEW_RESEARCH"] = (
        "SEALED_INPUTS_AT_OBSERVED_ENTRY_NO_NEW_RESEARCH"
    )
    limits: DayLimits | None = Field(default=None, exclude_if=lambda v: v is None)
    """What the owner's limits are for this day and what they changed; None where none is set."""


class PortfolioObservedSettlement(_Sealed):
    """Retain observed QA entry/outcome state and declared per-side cost lanes.

    Entry settlement carries no realized return; outcome settlement carries all realized gross/net
    lanes. Daily-bar QA observations do not establish verified venue execution. Optional pretrade
    weights retain the explicit settled carry axis.
    """

    kind: Literal["PortfolioObservedSettlement"] = "PortfolioObservedSettlement"
    phase: Literal["ENTRY_SETTLED", "OUTCOME_SETTLED"]
    execution_basis: Literal["DAILY_BAR_QA_NOT_VERIFIED_VENUE_EXECUTION"] = (
        "DAILY_BAR_QA_NOT_VERIFIED_VENUE_EXECUTION"
    )
    proposal_hash: str
    source_snapshot_hash: str
    formation_session: date
    entry: PortfolioEntryBook
    target_weights: tuple[float, ...]
    turnover: float
    missed_executions: int = Field(ge=0)
    pretrade_weights: tuple[float, ...] | None = Field(default=None, exclude_if=lambda v: v is None)
    limits: DayLimits | None = Field(default=None, exclude_if=lambda v: v is None)
    """What the owner's limits changed of this entry, on its own open's prices."""
    cost_fraction_5bps: float
    cost_fraction_10bps: float
    cost_fraction_native: float | None = Field(default=None, exclude_if=lambda v: v is None)
    net_return_native: float | None = Field(default=None, exclude_if=lambda v: v is None)
    cash_left_by_lots: Decimal | None = Field(default=None, exclude_if=lambda v: v is None)
    gross_return: float | None = None
    net_return_5bps: float | None = None
    net_return_10bps: float | None = None

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def outcome(self) -> Self:
        """Require phase-appropriate returns, finite economics and valid pretrade mass.

        Returns:
            This contract after its declared consistency checks.

        Raises:
            ValueError: Pretrade axes/weights/mass are invalid, entry/outcome return presence
                contradicts phase, or turnover/cost/return values violate finiteness/nonnegative
                turnover.
        """
        if self.pretrade_weights is not None and (
            len(self.pretrade_weights) != len(self.entry.weights)
            or not np.isfinite(self.pretrade_weights).all()
            or any(not -TOLERANCE <= value <= 1.0 + TOLERANCE for value in self.pretrade_weights)
            or sum(self.pretrade_weights) > 1.0 + TOLERANCE
        ):
            raise ValueError("portfolio_update.pretrade_weights_invalid")
        returns = (self.gross_return, self.net_return_5bps, self.net_return_10bps)
        if (
            (self.phase == "ENTRY_SETTLED" and any(v is not None for v in returns))
            or (self.phase == "OUTCOME_SETTLED" and any(v is None for v in returns))
            or any(v is not None and not np.isfinite(v) for v in returns)
            or not np.isfinite(
                (self.turnover, self.cost_fraction_5bps, self.cost_fraction_10bps)
            ).all()
            or self.turnover < 0
        ):
            raise ValueError("portfolio_update.settlement_invalid")
        return self


@dataclass(frozen=True)
class LateSplit:
    """A split reported after the sessions it moved were issued, with the market store's rebase
    of the bars before it: its receipt and when it was first observed."""

    listing_id: str
    effective_date: date
    new_shares_per_old_share: float
    observed_at: datetime
    rebase_receipt_hash: str


@dataclass(frozen=True)
class SplitSpanningHolding:
    """An issued settlement's holding across a late split: its return as issued and from the
    rebased prices, and the book's difference for that settlement, its weight times the
    difference, in basis points. The issued settlement stands as published."""

    proposal_hash: str
    listing_id: str
    weight: float
    issued_return: float
    rebased_return: float
    book_effect_bps: float


@dataclass(frozen=True)
class LateSplitDisclosure:
    """The book continues past splits reported late: each split, every issued publication that
    observed its unadjusted move, and each issued holding across one valued again from the
    rebased prices. The effect is the mechanical valuation alone, per settlement and never
    compounded: it excludes any change to signals, selection or rebalancing."""

    splits: tuple[LateSplit, ...]
    affected_publication_hashes: tuple[str, ...]
    holdings: tuple[SplitSpanningHolding, ...]
    unheld: tuple[tuple[str, str], ...]
    """Each settlement (proposal hash) and split listing it spans at or below the settlement
    owner's weight tolerance: named, with no figures."""


@dataclass(frozen=True)
class IssuedChainReads:
    """What a late split's disclosure reads, only when a split was reported late: an issued
    observation snapshot by its hash, the issued chain with each publication's settlement axis,
    and the market store's recorded rebases of the given listings."""

    issued: Callable[[str], LocalQAMarketSnapshot]
    history: Callable[[], Sequence[tuple[PortfolioUpdatePublication, tuple[str, ...]]]]
    rebases: Callable[[tuple[str, ...]], Sequence[RawBarRebase]]


class PortfolioSourceRevision(_Sealed):
    """Input-impact evidence, not adoption of a re-optimized historical book."""

    previous_market_hash: str
    revised_market_hash: str
    changed_bar_count: int = Field(ge=0)
    actions_changed: bool
    continuation_basis: Literal["AS_ISSUED"] = "AS_ISSUED"
    replay_status: Literal["NOT_ADOPTED_NOT_PERFORMED"] = "NOT_ADOPTED_NOT_PERFORMED"
    late_split: LateSplitDisclosure | None = Field(default=None, exclude_if=lambda v: v is None)
    settled_session: date | None = Field(default=None, exclude_if=lambda v: v is None)
    """The preceding snapshot's last session, when only its bars moved: its source settled it."""


@dataclass(frozen=True)
class UnpricedHolding:
    """A holding with no price on the publication's last session, held at its last official close:
    the session of that close. No order is made in it until a bar comes."""

    listing_id: str
    last_session: date


SESSIONS_WITHOUT_A_BAR = 5
"""After this many sessions in a row without a bar a holding leaves the book."""


@dataclass(frozen=True)
class LeftHolding:
    """A holding that left the book at its last official close, that close's session and the weight
    it left with, which stands as cash until the next formation. No sale was observed: what it pays
    may differ. It comes back only when a new formation selects it."""

    listing_id: str
    last_session: date
    weight: float


UpdateClaim = Literal["TIMELY_RESEARCH_NOT_TRADE_ADVICE", "POST_OBSERVED_QA_NOT_TIMELY_ADVICE"]
"""What a publication's positions are: research, never trade advice, timely or a replay."""


def update_claim(
    pending: PortfolioConditionalProposal | None, published_at: datetime
) -> UpdateClaim:
    """Positions published before their entry open are timely; any other is post-observed."""
    if pending is not None and published_at < pending.schedule.entry_open_at:
        return "TIMELY_RESEARCH_NOT_TRADE_ADVICE"
    return "POST_OBSERVED_QA_NOT_TIMELY_ADVICE"


def planned_claim(target: date, data_through: date | None) -> UpdateClaim:
    """A plan's claim: its entry, the session after `target`, is unobserved until data passes."""
    if data_through is None or target >= data_through:
        return "TIMELY_RESEARCH_NOT_TRADE_ADVICE"
    return "POST_OBSERVED_QA_NOT_TIMELY_ADVICE"


class PortfolioUpdatePublication(_Sealed):
    """Bind a research positions publication to source and continuation authority.

    Pending proposal, observed entry/events, optional source correction and retained HTML identity
    describe the issued update. Its sealed Risk and CRO statuses remain unevaluated for this
    proposal; these are research positions, not trade advice.

    `content_hash` seals every field, its rendering's `html_hash` included, and stays its identity
    in the store and its children's `parent_hash`. `publication_hash` is the same sealed content
    apart from its rendering, minted at its making: a review names the publication by it
    (`review_name`), so a re-render of the same content names the same publication. One stored
    before it was minted has none and is named by its `content_hash`; `names` takes either.
    """

    kind: Literal["PortfolioUpdatePublication"] = "PortfolioUpdatePublication"
    plan_hash: str
    checkpoint_hash: str
    parent_hash: str | None
    observed_through: date
    published_at: datetime
    book: PortfolioEntryBook
    pending_proposal: PortfolioConditionalProposal | None
    active_entry: PortfolioObservedSettlement | None
    events: tuple[PortfolioObservedSettlement, ...]
    source_snapshot_hash: str
    html_hash: str | None = Field(default=None, pattern=BLAKE3_PATTERN)
    claim: UpdateClaim = "POST_OBSERVED_QA_NOT_TIMELY_ADVICE"
    risk_status: Literal["NOT_EVALUATED_FOR_THIS_PROPOSAL"] = "NOT_EVALUATED_FOR_THIS_PROPOSAL"
    cro_status: Literal["NOT_REVIEWED_FOR_THIS_PROPOSAL"] = "NOT_REVIEWED_FOR_THIS_PROPOSAL"
    input_checkpoint_hash: str | None = Field(
        default=None, pattern=BLAKE3_PATTERN, exclude_if=lambda v: v is None
    )
    revised_source_hash: str | None = Field(
        default=None, pattern=BLAKE3_PATTERN, exclude_if=lambda v: v is None
    )
    source_revision: PortfolioSourceRevision | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    continuation_basis: Literal["AS_ISSUED"] = Field(
        default="AS_ISSUED", exclude_if=lambda v: v == "AS_ISSUED"
    )
    unpriced_holdings: tuple[UnpricedHolding, ...] = Field(default=(), exclude_if=lambda v: not v)
    left_holdings: tuple[LeftHolding, ...] = Field(default=(), exclude_if=lambda v: not v)
    provisional_session: date | None = Field(default=None, exclude_if=lambda v: v is None)
    workbook_coverage: WorkbookCoverage | None = Field(default=None, exclude_if=lambda v: v is None)
    publication_hash: str | None = Field(
        default=None, pattern=BLAKE3_PATTERN, exclude_if=lambda v: v is None
    )

    @classmethod
    def create(cls, **values: object) -> Self:
        """Seal a publication, minting its rendering-free digest from the content it seals."""
        values.pop("content_hash", None)  # a record re-sealed from an earlier one's fields
        values.pop("publication_hash", None)  # minted again from the content it is re-sealed with
        draft = cls.model_construct(**values, content_hash="0" * 64)
        values["publication_hash"] = seal_payload_digest(
            "publication_hash", _rendering_free(draft), digest=canonical_hash
        )
        return super().create(**values)

    def _parts_sealed(self) -> bool:
        """Whether its rendering-free digest, when it has one, is that of its content."""
        return self.publication_hash is None or self.publication_hash == scoped_payload_digest(
            _rendering_free(self), "publication_hash", self.publication_hash, digest=canonical_hash
        )

    @property
    def review_name(self) -> str:
        """What a review names this publication by: its rendering-free `publication_hash`, or its
        `content_hash` when it was stored before that was minted."""
        return self.publication_hash or self.content_hash

    def names(self, value: str | None) -> bool:
        """Whether `value` names this publication, as a review or its store names it."""
        return value is not None and value in (self.content_hash, self.publication_hash)


_RENDERING: frozenset[str] = frozenset({"content_hash", "publication_hash", "html_hash"})
"""The fields a publication's rendering-free identity leaves out: its seals and its rendering."""


def _rendering_free(value: PortfolioUpdatePublication) -> dict[str, object]:
    """A publication's sealed content apart from its rendering, under its own name."""
    body = value.model_dump(mode="json", exclude=set(_RENDERING))
    return {"identity": "PortfolioUpdatePublication.publication_hash", "content": body}


@dataclass(frozen=True, slots=True)
class PortfolioUpdatePositions:
    """One source-exact position basis for presentation and downstream review."""

    basis: Literal["CONDITIONAL_ESTIMATE", "OBSERVED_RESEARCH_ENTRY"]
    position_hash: str
    schedule: CausalExecutionSchedulePoint
    weights: tuple[float, ...]
    preceding: tuple[float, ...] | None

    @property
    def changes(self) -> tuple[float, ...] | None:
        """Subtract preceding weights on the exact declared listing axis when available.

        Returns:
            Ordered current-minus-preceding changes, or None for absent preceding positions.

        Raises:
            ValueError: Current and preceding weight axes have different lengths.
        """
        if self.preceding is None:
            return None
        return tuple(a - b for a, b in zip(self.weights, self.preceding, strict=True))

    @property
    def effective_n(self) -> float:
        """Compute reciprocal weight concentration for the declared position view.

        Returns:
            One over summed squared weights, or zero when squared concentration is nonpositive.
        """
        hhi = sum(v * v for v in self.weights)
        return 0.0 if hhi <= 0 else 1.0 / hhi


def portfolio_update_positions(
    value: PortfolioUpdatePublication, history: tuple[PortfolioUpdatePublication, ...] = ()
) -> PortfolioUpdatePositions:
    """Read sealed facts, never re-run the book to reconstruct missing facts."""
    proposal = value.pending_proposal
    if proposal is not None:
        if (
            tuple(
                a - b
                for a, b in zip(proposal.estimated_weights, proposal.close_weights, strict=True)
            )
            != proposal.estimated_weight_changes
        ):
            raise ValueError("portfolio_update.estimate_changes_invalid")
        return PortfolioUpdatePositions(
            "CONDITIONAL_ESTIMATE",
            proposal.content_hash,
            proposal.schedule,
            proposal.estimated_weights,
            proposal.close_weights,
        )
    # Later publications can carry the same book after its entry event completed.
    entries = [
        entry
        for publication in (*history, value)
        for entry in (*publication.events, publication.active_entry)
        if entry is not None and entry.entry.content_hash == value.book.content_hash
    ]
    preceding = entries[-1].pretrade_weights if entries else None
    return PortfolioUpdatePositions(
        "OBSERVED_RESEARCH_ENTRY",
        value.book.content_hash,
        value.book.schedule,
        value.book.weights,
        preceding,
    )


def reindex_entry_book(
    book: PortfolioEntryBook, before: tuple[str, ...], after: tuple[str, ...]
) -> PortfolioEntryBook:
    """Change coordinates only. A carried sleeve is never sold or normalized here."""
    if before == after:
        return book
    if len(before) != len(book.weights) or not set(before) <= set(after):
        raise ValueError("portfolio_update.carried_listing_cannot_disappear")
    positions = {listing: i for i, listing in enumerate(before)}

    def remap(row: tuple[float, ...]) -> tuple[float, ...]:
        return tuple(row[positions[v]] if v in positions else 0.0 for v in after)

    return PortfolioEntryBook.create(
        **{
            **{k: getattr(book, k) for k in type(book).model_fields if k != "content_hash"},
            "weights": remap(book.weights),
            "sleeves": tuple(remap(row) for row in book.sleeves),
            "unlimited": remap(book.unlimited) if book.unlimited else (),
        }
    )


def transition_decision_checkpoint(
    previous: PortfolioDecisionCheckpoint,
    *,
    candidate_labels: Mapping[str, str],
    source_hash: str,
) -> PortfolioDecisionCheckpoint:
    """Admitted candidates plus retained valuation names share one history root."""
    axis = tuple(sorted(set(previous.ordered_listing_ids) | set(candidate_labels)))
    labels = dict(zip(previous.ordered_listing_ids, previous.listing_labels, strict=True))
    labels.update(candidate_labels)
    if axis == previous.ordered_listing_ids:
        return previous
    return PortfolioDecisionCheckpoint.create(
        **{
            **{k: getattr(previous, k) for k in type(previous).model_fields if k != "content_hash"},
            "ordered_listing_ids": axis,
            "listing_labels": tuple(labels[v] for v in axis),
            "initial_book": reindex_entry_book(
                previous.initial_book, previous.ordered_listing_ids, axis
            ),
            "lineage_root_hash": previous.history_hash,
            "previous_checkpoint_hash": previous.content_hash,
            "source_hashes": (previous.content_hash, source_hash),
        }
    )


def market_on_axis(snapshot: LocalQAMarketSnapshot, axis: tuple[str, ...]) -> LocalQAMarketSnapshot:
    """Project observed market metadata and rows onto an explicitly admitted listing axis.

    Args:
        snapshot: Sealed local QA market snapshot.
        axis: Requested ordered listing axis contained in the snapshot population.

    Returns:
        Original snapshot for an identical axis, otherwise a re-sealed axis/subset-row projection.

    Raises:
        ValueError: A requested listing is absent from source authority.
    """
    if snapshot.ordered_listing_ids == axis:
        return snapshot
    if not set(axis) <= set(snapshot.ordered_listing_ids):
        raise ValueError("portfolio_update.valuation_axis_missing")
    return LocalQAMarketSnapshot.create(
        **{
            **{k: getattr(snapshot, k) for k in type(snapshot).model_fields if k != "content_hash"},
            "ordered_listing_ids": axis,
            "bars": tuple(v for v in snapshot.bars if v.listing_id in axis),
            "actions": tuple(v for v in snapshot.actions if v.listing_id in axis),
            "listing_terms": {k: v for k, v in snapshot.listing_terms.items() if k in axis},
            "later_split_basis": {k: v for k, v in snapshot.later_split_basis.items() if k in axis},
        }
    )


class SplitBasisRevision(ValueError):
    """A refused issued basis, with bounded words and the complete changed event subjects."""

    def __init__(
        self, previous: tuple[CorporateActionEvent, ...], current: tuple[CorporateActionEvent, ...]
    ) -> None:
        """Retain changed listing/date pairs and encode only a bounded public subject."""
        self.pairs = tuple(
            sorted(
                {
                    (v.listing_id, v.effective_date)
                    for v in (set(previous) ^ set(current)) or set(previous)
                }
            )
        )
        super().__init__(
            f"portfolio_update.revised_split_basis_requires_review:{_split_basis_subject(self.pairs)}"
        )


def _split_basis_subject(
    pairs: tuple[tuple[str, date], ...],
) -> str:
    """Name changed split events within the public refusal's bounded subject."""
    subjects = [f"{listing} effective {effective.isoformat()}" for listing, effective in pairs]
    subject = ", ".join(subjects)
    # Retain the first effective date and count, even when its identifier needs shortening.
    limit = 140
    if len(subject) > limit:
        listing, effective = pairs[0]
        tail = f" effective {effective.isoformat()}" + (
            f", +{len(pairs) - 1} more" if len(pairs) > 1 else ""
        )
        room = limit - len(tail)
        subject = (listing if len(listing) <= room else listing[: room - len("...")] + "...") + tail
    return subject


def _late_splits(
    factual: LocalQAMarketSnapshot, issued: LocalQAMarketSnapshot, current: LocalQAMarketSnapshot
) -> tuple[CorporateActionEvent, ...]:
    """The splits `current` holds, effective within the issued prefix, that its factual basis did
    not: reported after the sessions they moved were issued. A split the basis held that `current`
    changes or no longer holds cannot establish a unit conversion and refuses."""
    held = tuple(v for v in factual.actions if v.action_kind == "SPLIT")
    reported = tuple(
        v
        for v in current.actions
        if v.action_kind == "SPLIT"
        and v.effective_date <= issued.through
        and v.listing_id in issued.ordered_listing_ids
    )
    if not set(held) <= set(reported):
        raise SplitBasisRevision(held, reported)
    return tuple(v for v in reported if v not in held)


def verify_issued_continuation(
    previous: LocalQAMarketSnapshot,
    current: LocalQAMarketSnapshot,
    *,
    raw_previous: LocalQAMarketSnapshot | None = None,
) -> None:
    """Refuse as `continue_issued_observations` refuses, without building its sealed result.

    A stage that only verifies the as-issued bridge before its own reads (the research update's
    seal) proves each refusal here; a valid bridge's continued snapshot, built from these
    validated records, cannot refuse.
    """
    _issued_conversions(previous, current, raw_previous)


def _issued_conversions(
    previous: LocalQAMarketSnapshot,
    current: LocalQAMarketSnapshot,
    raw_previous: LocalQAMarketSnapshot | None,
) -> tuple[Callable[[str, date], float], tuple[CorporateActionEvent, ...]]:
    """The continuation's axis and clock checks, its late splits and each split's factor, every
    conversion proved against the factual basis bar by bar (`continue_issued_observations`)."""
    if current.through < previous.through or not set(previous.ordered_listing_ids) <= set(
        current.ordered_listing_ids
    ):
        raise ValueError("portfolio_update.correction_axis_or_clock_invalid")
    factual = raw_previous or previous
    if (
        factual.through != previous.through
        or factual.ordered_listing_ids != previous.ordered_listing_ids
    ):
        raise ValueError("portfolio_update.raw_basis_axis_or_clock_invalid")
    late = _late_splits(factual, previous, current)
    splits = []
    for action in current.actions:
        if action in late or (
            action.action_kind == "SPLIT" and action.effective_date > previous.through
        ):
            ratio = action.new_shares_per_old_share
            if ratio is None or not np.isfinite(ratio) or ratio <= 0:
                raise ValueError("portfolio_update.split_conversion_unavailable")
            if action.listing_id in previous.ordered_listing_ids:
                splits.append((action.listing_id, action.effective_date, ratio))

    def factor(listing: str, on: date) -> float:
        value = 1.0
        for held, effective, ratio in splits:
            if held == listing and effective > on:
                value /= ratio
        return value

    converted = {held for held, _, _ in splits}
    if not converted:
        return factor, late  # no conversion to prove: no bar is read
    known = {(v.session_date, v.listing_id): v for v in current.bars if v.listing_id in converted}
    # Establish the conversion from successive factual versions. Issued prices
    # may deliberately differ after a correction and cannot prove this ratio.
    for listing in sorted(converted):
        pairs = [
            (v, known.get((v.session_date, listing)))
            for v in factual.bars
            if v.listing_id == listing
        ]
        if (
            not pairs
            or any(b is None for _, b in pairs)
            or not all(
                b is not None
                and np.allclose(
                    np.asarray((a.open, a.high, a.low, a.close)) * factor(listing, a.session_date),
                    (b.open, b.high, b.low, b.close),
                    rtol=1e-12,
                    atol=0,
                )
                for a, b in pairs
            )
        ):
            raise ValueError("portfolio_update.split_conversion_unverified")
    return factor, late


def continue_issued_observations(
    previous: LocalQAMarketSnapshot,
    current: LocalQAMarketSnapshot,
    *,
    raw_previous: LocalQAMarketSnapshot | None = None,
) -> LocalQAMarketSnapshot:
    """Keep the issued prefix; only future observations extend its valuation.

    Provider bars are split-adjusted. A split the issued basis did not hold translates each
    issued bar before its effective date by its factor, one over its ratio, as the market store
    rebases them; bars from it stand. A newly effective split so moves the whole prefix, and a
    split reported late the sessions before it. Each conversion is proved against the factual
    basis, bar by bar. Corrections to an already observed split cannot establish a unit
    conversion and refuse. Other late revisions remain in the separately sealed current snapshot.
    """
    factor, late = _issued_conversions(previous, current, raw_previous)
    known = {(v.session_date, v.listing_id): v for v in current.bars}
    for bar in previous.bars:
        scale = factor(bar.listing_id, bar.session_date)
        known[bar.session_date, bar.listing_id] = replace(
            bar,
            open=bar.open * scale,
            high=bar.high * scale,
            low=bar.low * scale,
            close=bar.close * scale,
        )
    old_actions = tuple(
        replace(v, cash_amount=v.cash_amount * factor(v.listing_id, v.effective_date))
        if v.cash_amount is not None
        else v
        for v in previous.actions
    )
    actions = (
        old_actions
        + late
        + tuple(
            v
            for v in current.actions
            if v.effective_date > previous.through
            or v.listing_id not in previous.ordered_listing_ids
        )
    )
    return LocalQAMarketSnapshot.create(
        **{
            **{k: getattr(current, k) for k in type(current).model_fields if k != "content_hash"},
            "source_hash": canonical_hash(
                [previous.content_hash, current.content_hash, "AS_ISSUED"]
                + ([] if raw_previous is None else [raw_previous.content_hash])
            ),
            "bars": tuple(known[k] for k in sorted(known)),
            "actions": tuple(
                sorted(actions, key=lambda v: (v.listing_id, v.effective_date, v.action_kind))
            ),
        }
    )


def _holding_returns(
    snapshot: LocalQAMarketSnapshot,
    axis: tuple[str, ...],
    schedule: CausalExecutionSchedulePoint,
    weights: Sequence[float],
) -> FloatArray:
    """Each listing's simple return over a holding, on the settlement's axis; NaN where none.

    A listing held with no bar at an end of the holding is valued there at its last official
    close: its return is to that close on the session it stops, zero while no bar comes, and from
    that close once one does. A dividend dated while it has no price counts once, in the window
    it trades again or leaves the book. At an end whose bar has a price and no volume it is valued
    at that price (`_untraded`). A bar that is there and cannot be read stays without a return.
    """
    observed = market_on_axis(snapshot, axis)
    rows = local_qa_point_rows(observed, schedule)
    untraded_entry, untraded_end = _untraded(rows, "entry"), _untraded(rows, "holding_end")
    returns = np.array(rows.column("simple_return").to_numpy(zero_copy_only=False), dtype=float)
    unpriced = np.flatnonzero(np.isnan(returns) & (np.asarray(weights) > 0))
    if not unpriced.size:
        return returns
    market = market_on_axis(observed, tuple(axis[index] for index in unpriced))
    entry = _last_closes(market, schedule.entry_session)
    end = _last_closes(market, schedule.holding_end_session)
    leaving = _leaving(market, end, schedule.holding_end_session)
    for index, row in zip(unpriced, rows.take(unpriced).to_pylist(), strict=True):
        listing, no_open = axis[index], ExecutionSessionStatus.NO_OFFICIAL_OPEN
        first, last = row["entry_open_split_adjusted"], row["holding_end_open_split_adjusted"]
        paid, since = 0.0, None
        priced = row["holding_end_status"] in _ELIGIBLE or bool(untraded_end[index])
        if row["entry_status"] == no_open:
            since, first = entry.get(listing, (None, None))
        elif untraded_entry[index] or (row["entry_status"] in _ELIGIBLE and untraded_end[index]):
            since = schedule.entry_session
        elif row["entry_status"] not in _ELIGIBLE:
            continue
        if since is not None and (priced or listing in leaving):
            paid = _dividends_after(market, listing, since, schedule.holding_end_session)
        if row["holding_end_status"] == no_open:
            _, last = end.get(listing, (None, None))
        elif not priced:
            continue
        if first is not None and last is not None:
            returns[index] = admitted_open_to_open_simple_returns(
                *(np.array([value]) for value in (first, last, paid))
            )[0]
    return returns


def _untraded(rows: pa.Table, end: Literal["entry", "holding_end"]) -> npt.NDArray[np.bool_]:
    """Where a listing's bar at that end of the holding has a price and no volume: a session
    nobody traded it in, so no order is made and a holding stays at that price, as a list is
    judged (`list_book._over_windows`). None where no listing at all has a volume in the session:
    that is a fault of the data, not a quiet day."""
    status = rows.column(f"{end}_status").to_numpy(zero_copy_only=False)
    price = rows.column(f"{end}_open_split_adjusted").to_numpy(zero_copy_only=False).astype(float)
    untraded = (status == ExecutionSessionStatus.ELIGIBILITY_UNKNOWN) & (price > 0.0)
    traded = np.isin(status, [v.value for v in _ELIGIBLE]).any()
    return np.asarray(untraded & np.isfinite(price) & traded, dtype=np.bool_)


def _dividends_after(
    market: LocalQAMarketSnapshot, listing: str, since: date, through: date
) -> float:
    """What a listing paid after `since` through `through`, by the settlement's own windows.

    Its actions are the ones the settlement's rows of the same snapshot have admitted.
    """
    sessions = {
        day
        for point in market.schedule
        for day in (point.formation_session, point.entry_session, point.holding_end_session)
    }
    cash: dict[date, float] = {}
    for action in market.actions:
        if action.listing_id == listing and action.action_kind == "CASH_DIVIDEND":
            day = action.effective_date
            cash[day] = cash.get(day, 0.0) + float(action.cash_amount or 0.0)
    paid = ExecutionDividendWindows(
        recipe=build_one_session_recipe(),
        ordered_sessions=tuple(sorted(sessions)),
        points=tuple(p for p in market.schedule if since < p.holding_end_session <= through),
    ).read(cash)
    paid.require_complete()
    return float(sum(paid.values.tolist()))


def _last_closes(observed: LocalQAMarketSnapshot, session: date) -> dict[str, tuple[date, float]]:
    """The last official close, and its session, of each listing with no bar on `session`.

    The bars are in session order, so the read goes back from `session` only until each such
    listing's last bar is met.
    """
    end = bisect_right(observed.bars, session, key=lambda bar: bar.session_date)
    missing, closes = set(observed.ordered_listing_ids), {}
    while end and missing:
        end -= 1
        bar = observed.bars[end]
        if bar.listing_id in missing:
            missing.remove(bar.listing_id)
            if bar.session_date < session and np.isfinite(bar.close) and bar.close > 0:
                closes[bar.listing_id] = (bar.session_date, bar.close)
    return closes


def _leaving(
    observed: LocalQAMarketSnapshot, closes: Mapping[str, tuple[date, float]], session: date
) -> dict[str, date]:
    """Of the listings with no bar on `session`, those with none on enough sessions in a row that
    a holding of them leaves the book there, and the session of their last official close."""
    sessions = [v.formation_session for v in observed.schedule if v.formation_session <= session]
    since = sessions[-SESSIONS_WITHOUT_A_BAR:][0]
    return {listing: last for listing, (last, _) in closes.items() if last < since}


def _left_holdings(
    active: PortfolioObservedSettlement, axis: tuple[str, ...], leaving: Mapping[str, date]
) -> tuple[LeftHolding, ...]:
    """What the entry's book held, on its axis, and left at its last close."""
    return tuple(
        LeftHolding(listing, leaving[listing], weight)
        for listing, weight in zip(axis, active.pretrade_weights or (), strict=True)
        if listing in leaving and weight > TOLERANCE
    )


def late_split_disclosure(
    factual: LocalQAMarketSnapshot, continued: LocalQAMarketSnapshot, *, reads: IssuedChainReads
) -> LateSplitDisclosure | None:
    """Disclose the splits reported after the sessions they moved were issued, or None.

    `continued` is the sealed continuation the publication values. Each late split is bound to
    the market store's recorded rebase of its bars, at one over its ratio, and carries the time it
    was first observed; a split no such rebase records cannot prove its conversion and refuses.
    Every issued publication observed through a split's effective date is named, and each issued
    holding whose period spans it is valued again from the rebased prices against the
    observations its settlement was valued on. The issued publications themselves do not
    change.
    """
    late = _late_splits(factual, factual, continued)
    if not late:
        return None
    recorded = reads.rebases(tuple(sorted({v.listing_id for v in late})))
    splits = []
    for action in late:
        ratio = float(action.new_shares_per_old_share or 0.0)
        rebase = min(
            (
                v
                for v in recorded
                if v.listing_id == action.listing_id
                and v.provider == action.provider
                and v.ex_date == action.effective_date
                and v.price_factor == 1.0 / ratio
                and v.last_session < action.effective_date
            ),
            key=lambda v: v.observed_at,
            default=None,
        )
        if rebase is None:
            raise ValueError("portfolio_update.split_conversion_unverified")
        splits.append(
            LateSplit(
                listing_id=action.listing_id,
                effective_date=action.effective_date,
                new_shares_per_old_share=ratio,
                observed_at=rebase.observed_at,
                rebase_receipt_hash=rebase.receipt_hash,
            )
        )
    chain = reads.history()
    holdings: list[SplitSpanningHolding] = []
    unheld: list[tuple[str, str]] = []
    for publication, axis in chain:
        for event in publication.events:
            if event.phase != "OUTCOME_SETTLED":
                continue
            schedule, weights = event.entry.schedule, event.entry.weights
            spanning = sorted(
                {
                    v.listing_id
                    for v in late
                    if v.listing_id in axis
                    and schedule.entry_session < v.effective_date <= schedule.holding_end_session
                }
            )
            # Held as the settlement owner holds it: above its weight tolerance.
            spanned = [v for v in spanning if weights[axis.index(v)] > TOLERANCE]
            unheld.extend((event.proposal_hash, v) for v in spanning if v not in spanned)
            if not spanned:
                continue
            issued = reads.issued(event.source_snapshot_hash)
            before = _holding_returns(issued, axis, schedule, weights)
            after = _holding_returns(continued, axis, schedule, weights)
            for listing in spanned:
                index = axis.index(listing)
                weight, was, now = weights[index], before[index], after[index]
                if not np.isfinite(was) or not np.isfinite(now):
                    raise ValueError("portfolio_update.settlement_invalid")
                holdings.append(
                    SplitSpanningHolding(
                        proposal_hash=event.proposal_hash,
                        listing_id=listing,
                        weight=weight,
                        issued_return=float(was),
                        rebased_return=float(now),
                        book_effect_bps=float(weight * (now - was) * 10_000),
                    )
                )
    first = min(v.effective_date for v in late)
    return LateSplitDisclosure(
        splits=tuple(splits),
        affected_publication_hashes=tuple(
            publication.content_hash
            for publication, _ in chain
            if publication.observed_through >= first
        ),
        holdings=tuple(holdings),
        unheld=tuple(unheld),
    )


def source_revision_impact(
    previous: LocalQAMarketSnapshot | None,
    current: LocalQAMarketSnapshot,
    *,
    continued: LocalQAMarketSnapshot | None = None,
    reads: IssuedChainReads | None = None,
) -> PortfolioSourceRevision | None:
    """Detect revised historical bars/actions relative to a preceding market snapshot.

    Args:
        previous: Prior source snapshot, or None when no comparison exists.
        current: Current revised/extended market snapshot.
        continued: The sealed continuation a publication values, given with `reads`.
        reads: The issued chain's reads a late split's disclosure takes.

    Returns:
        Sealed source revision with changed prior-bar count and action-change flag, or None when no
        prior snapshot/change is observed; at a publication, a split reported after the sessions
        it moved were issued adds its disclosure (`late_split_disclosure`).
    """
    if previous is None:
        return None
    known = {(v.session_date, v.listing_id): v for v in current.bars}
    moved = [
        v.session_date for v in previous.bars if known.get((v.session_date, v.listing_id)) != v
    ]
    actions_changed = previous.actions != tuple(
        v
        for v in current.actions
        if v.effective_date <= previous.through and v.listing_id in previous.ordered_listing_ids
    )
    if not moved and not actions_changed:
        return None
    disclosed = (
        late_split_disclosure(previous, continued, reads=reads)
        if actions_changed and continued is not None and reads is not None
        else None
    )
    return PortfolioSourceRevision.create(
        previous_market_hash=previous.content_hash,
        revised_market_hash=current.content_hash,
        changed_bar_count=len(moved),
        actions_changed=actions_changed,
        late_split=disclosed,
        settled_session=previous.through
        if set(moved) == {previous.through} and not actions_changed
        else None,
    )


def _values(values: FloatArray) -> tuple[float, ...]:
    return tuple(float(v) for v in values)


@runtime_checkable
class PartsProvider(PortfolioDecisionProvider, Protocol):
    """A book of parts that each keep what they truly hold: a strategy file's. The engine asks it
    for the whole book, its due part renewed by the sealed answer."""

    def entered(
        self, executed: FloatArray, cash: float, *, leaving: Mapping[str, date]
    ) -> tuple[FloatArray, FloatArray]:
        """Each part's names and cash once the book holds `executed` and `cash`, what it held of
        a name in `leaving` being cash of the part that held it."""
        ...

    def within(self, most: FloatArray, *, pretrade_weights: FloatArray) -> FloatArray:
        """The whole book's target with a `most` for each name, by the file's own rule."""
        ...


type ForwardBookProvider = Callable[
    [RunningBook, PortfolioEntryBook, PreparedPortfolioComponentInput | FileDayAnswer],
    ComponentBookProvider | PartsProvider,
]
"""Open the selected or the file's book through the Host's composed, verified owner."""


def _provider(
    checkpoint: RunningBook,
    book: PortfolioEntryBook,
    prepared: DayInput,
    open_selected_book: ForwardBookProvider | None,
) -> ComponentBookProvider | PartsProvider:
    if isinstance(prepared, FileDayAnswer) or checkpoint.selected_book is not None:
        if open_selected_book is None or isinstance(prepared, PreparedPortfolioBookInput):
            raise ValueError("portfolio_update.selected_input_invalid")
        return open_selected_book(checkpoint, book, prepared)
    recipe = checkpoint.recipe
    inputs = (
        prepared.components if isinstance(prepared, PreparedPortfolioBookInput) else (prepared,)
    )
    if len(inputs) != len(recipe.components):
        raise ValueError("portfolio_update.component_input_count_invalid")
    components = []
    for index, (component, item) in enumerate(zip(recipe.components, inputs, strict=True)):
        formation = item.formation_input()
        if item.ordered_listing_ids != checkpoint.ordered_listing_ids:
            source_columns = {v: i for i, v in enumerate(item.ordered_listing_ids)}
            formation = replace(
                formation,
                scores=np.asarray(
                    [
                        formation.scores[source_columns[v]] if v in source_columns else np.nan
                        for v in checkpoint.ordered_listing_ids
                    ]
                ),
                decision_eligible=np.asarray(
                    [
                        formation.decision_eligible[source_columns[v]]
                        if v in source_columns
                        else False
                        for v in checkpoint.ordered_listing_ids
                    ],
                    dtype=np.bool_,
                ),
            )
        # A session whose tradable, scored names are fewer than a rebalance selects is refused
        # before the update decides anything, by that session, never inside the decision;
        # the proposal and its settlement both decide through here.
        if first_short_formation((formation,), selected=recipe.top_k, walked=1) is not None:
            raise ValueError(f"portfolio_update.eligible_pool_short:{formation.formation_session}")
        provider = CappedSleeveBookProvider(
            top_k=recipe.top_k,
            exit_rank=recipe.exit_rank,
            tranches=recipe.tranches,
            aggregate_name_cap=recipe.aggregate_name_cap,
            aggregate_cap_start_formation=recipe.aggregate_cap_start_formation,
            formations=(formation,),
            ordered_listing_ids=checkpoint.ordered_listing_ids,
            initial_sleeve_weights=np.asarray(
                book.sleeves[index * recipe.tranches : (index + 1) * recipe.tranches]
            ),
            schedule_offset=book.next_position,
            weight_rule=component.weight_rule,
            review_phase=recipe.review_phase,
            sizing_activation_formation=recipe.sizing_activation_formation,
            sleeve_cap_equal_weight_multiple=recipe.sleeve_cap_equal_weight_multiple,
        )
        components.append(
            ComponentBookPlan(
                component_id=component.component_id,
                allocation_basis_points=component.allocation_basis_points,
                sleeve_rows=recipe.tranches,
                provider=provider,
            )
        )
    return build_component_book(tuple(components))


def _held_to_limits(
    rules: DayRules,
    provider: ComponentBookProvider | PartsProvider,
    *,
    axis: tuple[str, ...],
    asked: FloatArray,
    held: FloatArray,
    available: npt.NDArray[np.bool_],
) -> HeldToLimits:
    """The one place the owner's limits are applied, for the estimate and for the settlement, an
    installed strategy and a file alike."""

    def one_name(most: FloatArray) -> FloatArray:
        if isinstance(provider, PartsProvider):
            return provider.within(most, pretrade_weights=held)
        return shared_out(asked, most)

    return hold_to_limits(
        rules, axis=axis, asked=asked, held=held, available=available, one_name=one_name
    )


def require_proposal_position(
    *,
    checkpoint: RunningBook,
    prepared: DayInput,
    position: int,
    expected_session: date,
) -> None:
    """PLAN and execution share the same input/epoch/continuation refusal."""
    day = prepared.formation_session
    if isinstance(prepared, FileDayAnswer):
        if expected_session != day or not checkpoint.runs(prepared, position=position):
            raise ValueError("portfolio_update.proposal_input_or_position_mismatch")
        return
    if (
        prepared.strategy_package_hash != checkpoint.package.package_hash
        or not set(prepared.ordered_listing_ids) <= set(checkpoint.ordered_listing_ids)
        or expected_session != day
        or not 0 <= position < len(checkpoint.formation_sessions)
        or checkpoint.formation_sessions[position] != day
        or not checkpoint.epoch_start <= day <= checkpoint.epoch_end
    ):
        raise ValueError("portfolio_update.proposal_input_or_position_mismatch")
    items = prepared.components if isinstance(prepared, PreparedPortfolioBookInput) else (prepared,)
    if (
        isinstance(prepared, PreparedPortfolioBookInput)
        and prepared.component_ids != checkpoint.package.component_ids
    ):
        raise ValueError("portfolio_update.component_order_invalid")
    if len(items) != len(checkpoint.recipe.components):
        raise ValueError("portfolio_update.component_input_count_invalid")
    for index, (item, component, recipe_hash) in enumerate(
        zip(items, checkpoint.recipe.components, checkpoint.model_recipe_hashes, strict=True)
    ):
        calibrates = checkpoint.calibrates(index)
        if (
            item.component_recipe_hash != recipe_hash
            or (item.forward_sizing is not None) != (checkpoint.selected_book is not None)
            or (
                calibrates
                and (
                    item.rule is None
                    or item.rule.selected_top_k
                    != (
                        None if checkpoint.selected_book is None else checkpoint.selected_book.top_k
                    )
                    or item.rule.activation_position >= len(checkpoint.formation_sessions)
                    or checkpoint.formation_sessions[item.rule.activation_position]
                    != item.rule.activation_session
                )
            )
            or (not calibrates and item.rule is not None)
            or any(
                live and score == component.outsider_sentinel
                for live, score in zip(item.decision_eligible, item.scores, strict=True)
            )
        ):
            raise ValueError("portfolio_update.component_input_policy_invalid")


def _decision_eligible_listings(prepared: DayInput) -> set[str]:
    if isinstance(prepared, FileDayAnswer):
        return set()  # it may ask for a name with no price that day: nothing is traded in it
    components = (
        prepared.components if isinstance(prepared, PreparedPortfolioBookInput) else (prepared,)
    )
    return {
        listing
        for component in components
        for listing, eligible in zip(
            component.ordered_listing_ids, component.decision_eligible, strict=True
        )
        if eligible
    }


def make_proposal(
    *,
    checkpoint: RunningBook,
    book: PortfolioEntryBook,
    prepared: DayInput,
    observed: LocalQAMarketSnapshot,
    open_selected_book: ForwardBookProvider | None = None,
    closes: Mapping[str, tuple[date, float]] | None = None,
    rules: DayRules | None = None,
    do_not_trade: frozenset[str] = frozenset(),
) -> PortfolioConditionalProposal:
    """Estimate a conditional formation proposal using explicit observed close marks.

    The numerical owner retains the executed-open reference carry; the close estimate is separate.
    An eligible listing requires a finite positive observed open and close. A held one with no bar
    today stands at its last official close and the estimate makes no order in it, while unused
    unsupported listings can contribute zero marks.

    Args:
        checkpoint: Frozen policy/component/axis and schedule authority.
        book: Current issued entry-book carry.
        prepared: Exact formation/component calibration input.
        observed: QA market observations through this formation on the checkpoint axis.
        closes: The formation's last closes where its caller has read them; read here otherwise.
        rules: The owner's limits for this day; None where none is set.
        do_not_trade: Listings set aside for this session whose positions are carried.

    Returns:
        Sealed conditional proposal with open reference, close estimate and estimated target
        changes.

    Raises:
        ValueError: Proposal position, source axis/clock/schedule or required observed close marks
            are invalid.
    """
    day = prepared.formation_session
    require_proposal_position(
        checkpoint=checkpoint,
        prepared=prepared,
        position=book.next_position,
        expected_session=book.schedule.entry_session,
    )
    if observed.ordered_listing_ids != checkpoint.ordered_listing_ids or day != observed.through:
        raise ValueError("portfolio_update.proposal_input_or_position_mismatch")
    point = next((v for v in observed.schedule if v.formation_session == day), None)
    if point is None:
        raise ValueError("portfolio_update.schedule_missing")
    bars = {(v.session_date, v.listing_id): v for v in observed.bars}
    eligible = _decision_eligible_listings(prepared) - do_not_trade
    closes = _last_closes(observed, day) if closes is None else closes
    marks = []
    for index, listing in enumerate(checkpoint.ordered_listing_ids):
        bar = bars.get((day, listing))
        if listing in closes and listing not in eligible:
            marks.append(0.0)  # no price today: it stands at its last official close
            continue
        if (
            bar is None
            or not np.isfinite((bar.open, bar.close)).all()
            or min(bar.open, bar.close) <= 0
        ):
            if (
                not any(
                    row[index] > 0 for row in (book.weights, *book.sleeves, book.unlimited) if row
                )
                and listing not in eligible
            ):
                marks.append(0.0)
                continue
            raise ValueError("portfolio_update.close_mark_unavailable")
        marks.append(bar.close / bar.open - 1.0)
    # The frozen component engine's reference lane is its executed-open proxy.
    # The explicit close estimate is a different value, never written into carry.
    close, cash = mark_book_to_session_close(
        weights=np.asarray(book.weights), cash=book.cash, marks_by_session={day: marks}, session=day
    )
    decides_from = close
    if book.unlimited:
        free: FloatArray = np.asarray(book.unlimited)
        decides_from, _ = mark_book_to_session_close(
            weights=free, cash=_cash_beside(free), marks_by_session={day: marks}, session=day
        )
    provider = _provider(checkpoint, book, prepared, open_selected_book)
    estimate = provider(
        formation_index=0,
        reference_weights=np.asarray(book.unlimited or book.weights),
        pretrade_weights=decides_from,
        decision_mode="REBALANCE",
    )
    target = estimate.target_weights
    available = np.array(
        [v not in closes and v not in do_not_trade for v in checkpoint.ordered_listing_ids],
        dtype=np.bool_,
    )
    limited: DayLimits | None = None
    if rules is not None:
        axis = checkpoint.ordered_listing_ids
        kept = _held_to_limits(
            rules, provider, axis=axis, asked=target, held=close, available=available
        )
        limited = day_limits(rules, kept, axis=axis, held=close, asked=target)
        estimate, target = replace(estimate, target_weights=kept.target), kept.target
    if bool(np.any(close[~available] > 0) or np.any(target[~available] > 0)):
        # The estimate carries positions that cannot trade in this session.
        target = execute_portfolio_entry(
            decision=estimate,
            pretrade_weights=close,
            pretrade_cash=cash,
            execution_available=available,
        )[0]
    return PortfolioConditionalProposal.create(
        checkpoint_hash=checkpoint.content_hash,
        input=prepared,
        book=book,
        schedule=point,
        source_snapshot_hash=observed.content_hash,
        reference_weights=book.weights,
        close_weights=_values(close),
        close_cash=cash,
        estimated_weights=_values(target),
        estimated_weight_changes=_values(target - close),
        limits=limited,
    )


def _drift_to_exit(
    book: PortfolioEntryBook, observed: LocalQAMarketSnapshot, *, unlimited: bool = False
) -> tuple[FloatArray, float, float]:
    if book.schedule.holding_end_session > observed.through:
        raise ValueError("portfolio_update.holding_observation_pending")
    if book.paper is not None and not unlimited:
        start, end = book.schedule.entry_session, book.schedule.holding_end_session
        market = book.paper.on(observed, at=start)
        before = book.paper.book
        after = advance_paper_book(before, market.prices, after=start, through=end)
        value = before.value(market.marks(start, before.shares.keys()))
        then = after.value(market.marks(end, after.shares.keys()))
        return *market.weights(after, end), float(then / value - 1)
    shares = book.unlimited if unlimited else book.weights
    held: FloatArray = np.asarray(shares)
    returns = _holding_returns(observed, observed.ordered_listing_ids, book.schedule, shares)
    cash = _cash_beside(held) if unlimited else book.cash
    return drift_holdings(weights=held, cash=cash, returns=returns)


def settle_entry(
    *,
    checkpoint: RunningBook,
    proposal: PortfolioConditionalProposal,
    observed: LocalQAMarketSnapshot,
    open_selected_book: ForwardBookProvider | None = None,
    leaving: Mapping[str, date] | None = None,
    do_not_trade: frozenset[str] = frozenset(),
) -> PortfolioObservedSettlement:
    """Settle a conditional proposal using observed QA entry prices and eligibility.

    A listing with no bar on the entry session has no order: a holding stays as it is carried, or
    after SESSIONS_WITHOUT_A_BAR such sessions in a row leaves for cash, and nothing new is bought.
    One whose bar has a price and no volume has none either, and its holding stays at that price.

    Args:
        checkpoint: Exact policy/component and listing authority.
        proposal: Issued conditional proposal and carry state.
        observed: Market observations covering the declared entry session.
        do_not_trade: Listings set aside for this entry session whose positions are carried.

    Returns:
        Entry-settled book/sleeves, actual turnover/missed count and registered 5/10 bps-per-side
        cost fractions.

    Raises:
        ValueError: Checkpoint/source/entry-carry binding differs or a present entry bar has no
            readable price or status.
    """
    if (
        proposal.checkpoint_hash != checkpoint.content_hash
        or observed.ordered_listing_ids != checkpoint.ordered_listing_ids
        or proposal.schedule.entry_session > observed.through
        or proposal.book.schedule.holding_end_session != proposal.schedule.entry_session
    ):
        raise ValueError("portfolio_update.entry_observation_or_state_invalid")
    table = local_qa_point_rows(observed, proposal.schedule)
    rows, untraded = table.to_pylist(), _untraded(table, "entry")
    eligible_statuses = {v.value for v in _ELIGIBLE}
    pretrade, cash, _ = _drift_to_exit(proposal.book, observed)
    provider = _provider(checkpoint, proposal.book, proposal.input, open_selected_book)
    paper = proposal.book.paper
    native = None if paper is None else paper.on(observed, at=proposal.book.schedule.entry_session)
    if native is not None:
        bind = getattr(provider, "with_market", None)
        if not callable(bind):
            raise ValueError("portfolio_update.file_opening_invalid")
        bind(native)
    free = proposal.book.unlimited
    decides_from = _drift_to_exit(proposal.book, observed, unlimited=True)[0] if free else pretrade
    decision = provider(
        formation_index=0,
        reference_weights=np.asarray(free or proposal.reference_weights),
        pretrade_weights=decides_from,
        decision_mode="REBALANCE",
    )
    eligible = _decision_eligible_listings(proposal.input)
    for index, row in enumerate(rows):
        if (
            row["entry_status"] == ExecutionSessionStatus.NO_OFFICIAL_OPEN
            or untraded[index]
            or checkpoint.ordered_listing_ids[index] in do_not_trade
        ):
            continue  # no order is made in it: a holding stays, and nothing new is bought
        if (
            checkpoint.ordered_listing_ids[index] in eligible
            or pretrade[index] > 0
            or decision.target_weights[index] > 0
        ):
            if row["entry_open_split_adjusted"] is None:
                raise ValueError("portfolio_update.entry_price_missing")
            if row["entry_status"] == "ELIGIBILITY_UNKNOWN":
                raise ValueError("portfolio_update.entry_status_unknown")
    available: np.ndarray[tuple[int], np.dtype[np.bool_]] = np.asarray(
        [
            row["entry_status"] in eligible_statuses and listing not in do_not_trade
            for listing, row in zip(checkpoint.ordered_listing_ids, rows, strict=True)
        ],
        dtype=np.bool_,
    )
    asked, limited = decision, None
    if proposal.limits is not None:
        rules, axis = rules_of(proposal.limits), checkpoint.ordered_listing_ids
        target = asked.target_weights
        kept = _held_to_limits(
            rules, provider, axis=axis, asked=target, held=pretrade, available=available
        )
        limited = day_limits(rules, kept, axis=axis, held=pretrade, asked=target)
        decision = replace(asked, target_weights=kept.target)
    native_fraction, lots_cash = None, None
    if native is None or paper is None:
        executed, executed_cash, turnover, missed = execute_portfolio_entry(
            decision=decision,
            pretrade_weights=pretrade,
            pretrade_cash=cash,
            execution_available=available,
        )
    else:
        day = proposal.schedule.entry_session
        before = advance_paper_book(
            paper.book, native.prices, after=proposal.book.schedule.entry_session, through=day
        )
        names = checkpoint.ordered_listing_ids
        eligible = {name for name, allowed in zip(names, available, strict=True) if allowed}
        filled, value = native.fill(before, day, decision.target_weights, eligible=eligible)
        executed, executed_cash = native.weights(filled.book, day)
        turnover = paper_turnover(filled.traded, value)
        missed = int(
            np.count_nonzero((np.abs(decision.target_weights - pretrade) > TOLERANCE) & ~available)
        )
        native_fraction, lots_cash = float(filled.charges / value), filled.cash_left_by_lots
        paper = replace(paper, book=filled.book)
    unlimited: FloatArray | None = None
    if not isinstance(provider, PartsProvider) and (free or decision is not asked):
        unlimited = execute_portfolio_entry(
            decision=asked,
            pretrade_weights=decides_from,
            pretrade_cash=_cash_beside(decides_from) if free else cash,
            execution_available=available,
        )[0]
    session = proposal.schedule.entry_session
    if leaving is None:
        leaving = _leaving(observed, _last_closes(observed, session), session)
    leaving = {listing: day for listing, day in leaving.items() if listing not in do_not_trade}
    if leaving:
        # The next formation projects its sleeves onto this book, so it leaves them there too.
        stays = np.array([v not in leaving for v in checkpoint.ordered_listing_ids], dtype=np.bool_)
        executed_cash += float(executed[~stays].sum())
        if native is not None and paper is not None:
            paper = replace(paper, book=native.payout(paper.book, session, leaving))
        executed = np.where(stays, executed, 0.0)
        unlimited = None if unlimited is None else np.where(stays, unlimited, 0.0)
    if unlimited is not None and np.abs(unlimited - executed).max() <= TOLERANCE:
        unlimited = None  # nothing holds the book back: it is the strategy's own again
    part_cash: tuple[float, ...] = ()
    if isinstance(provider, PartsProvider):
        sleeves, kept = provider.entered(executed, executed_cash, leaving=leaving)
        part_cash = _values(kept)
    else:
        target_sleeves = provider.sleeve_state
        assert target_sleeves is not None
        sleeves = target_sleeves
    book = PortfolioEntryBook.create(
        schedule=proposal.schedule,
        next_position=proposal.book.next_position + 1,
        weights=_values(executed),
        cash=executed_cash,
        sleeves=tuple(_values(row) for row in sleeves),
        component_sleeve_counts=proposal.book.component_sleeve_counts,
        part_cash=part_cash,
        paper=paper,
        unlimited=() if unlimited is None else _values(unlimited),
    )
    policy = PortfolioCostPolicy()
    costs = tuple(
        float(
            policy.cost_fraction(
                one_way_turnover=np.asarray([turnover]),
                cost_bps=PortfolioPerSideCostAssumption.from_bps_per_side(
                    str(bps)
                ).platform_cost_bps,
            )[0]
        )
        for bps in (5, 10)
    )
    return PortfolioObservedSettlement.create(
        phase="ENTRY_SETTLED",
        proposal_hash=proposal.content_hash,
        source_snapshot_hash=observed.content_hash,
        formation_session=proposal.schedule.formation_session,
        entry=book,
        target_weights=_values(decision.target_weights),
        turnover=turnover,
        missed_executions=missed,
        pretrade_weights=_values(pretrade),
        limits=limited,
        cost_fraction_5bps=costs[0],
        cost_fraction_10bps=costs[1],
        cost_fraction_native=native_fraction,
        cash_left_by_lots=lots_cash,
    )


def settle_outcome(
    entry: PortfolioObservedSettlement, observed: LocalQAMarketSnapshot
) -> PortfolioObservedSettlement:
    """Settle observed holding outcomes and registered per-side net-return lanes.

    Args:
        entry: Exact observed entry settlement with retained turnover.
        observed: QA market observations covering the declared holding exit.

    Returns:
        Re-sealed outcome settlement with observed source identity, gross return and net 5/10
        bps-per-side returns.
    """
    _, _, gross = _drift_to_exit(entry.entry, observed)
    policy = PortfolioCostPolicy()
    net = tuple(
        float(
            policy.net_simple_returns(
                gross_simple_returns=np.asarray([gross]),
                one_way_turnovers=np.asarray([entry.turnover]),
                cost_bps=PortfolioPerSideCostAssumption.from_bps_per_side(
                    str(bps)
                ).platform_cost_bps,
            )[0]
        )
        for bps in (5, 10)
    )
    values = {
        name: getattr(entry, name) for name in type(entry).model_fields if name != "content_hash"
    }
    values.update(
        phase="OUTCOME_SETTLED",
        source_snapshot_hash=observed.content_hash,
        gross_return=gross,
        net_return_5bps=net[0],
        net_return_10bps=net[1],
        net_return_native=None
        if entry.cost_fraction_native is None
        else (1.0 + gross) * (1.0 - entry.cost_fraction_native) - 1.0,
    )
    return PortfolioObservedSettlement.create(**values)


class LineAtClose(NamedTuple):
    """A line of updates at a close, once what it owed by then has been observed, on the names of
    the checkpoint it goes on with."""

    book: PortfolioEntryBook
    pending: PortfolioConditionalProposal | None
    active: PortfolioObservedSettlement | None
    events: tuple[PortfolioObservedSettlement, ...]
    left: tuple[LeftHolding, ...]
    workbook_coverage: WorkbookCoverage | None


def _workbook_at_close(
    observed: LocalQAMarketSnapshot,
    checkpoint: RunningBook,
    prior_checkpoint: RunningBook,
    previous: PortfolioUpdatePublication | None,
    fill_day: date | None,
) -> WorkbookCoverage | None:
    """Use the entry's own names, or keep the disclosure of the entry whose outcome we read."""
    if market(observed.venue).listing_terms is None:
        return None
    if fill_day is None and previous is not None and previous.active_entry is not None:
        return previous.workbook_coverage
    book = prior_checkpoint if fill_day is not None else checkpoint
    names = dict(zip(book.ordered_listing_ids, book.listing_labels, strict=True))
    return workbook_coverage(observed.listing_terms, names, fill_day or observed.through)


def line_at_close(
    *,
    checkpoint: RunningBook,
    previous: PortfolioUpdatePublication | None,
    observed: LocalQAMarketSnapshot,
    previous_checkpoint: RunningBook | None = None,
    open_selected_book: ForwardBookProvider | None = None,
    do_not_trade: frozenset[str] = frozenset(),
) -> LineAtClose:
    """Settle what the last update left to be observed by the close `observed` ends with.

    What it returns is what `advance_decision_state` decides that session from; a decision that
    has to be asked with the book is asked with this one.

    Raises:
        ValueError: The observations are on other names, before the last update or of another
            line, or the names change while an entry has not been observed yet.
    """
    if observed.ordered_listing_ids != checkpoint.ordered_listing_ids:
        raise ValueError("portfolio_update.listing_epoch_mismatch")
    if previous is not None and (
        previous.checkpoint_hash != checkpoint.history_hash
        or observed.through < previous.observed_through
    ):
        raise ValueError("portfolio_update.parent_or_observation_invalid")
    prior_checkpoint = previous_checkpoint or checkpoint
    book = prior_checkpoint.initial_book if previous is None else previous.book
    pending = None if previous is None else previous.pending_proposal
    active = None if previous is None else previous.active_entry
    prior_market = market_on_axis(observed, prior_checkpoint.ordered_listing_ids)
    events: list[PortfolioObservedSettlement] = []
    left: tuple[LeftHolding, ...] = ()
    fill_day = None
    if active is not None and active.entry.schedule.holding_end_session <= observed.through:
        events.append(settle_outcome(active, prior_market))
        active = None
    if pending is not None and pending.schedule.entry_session <= observed.through:
        fill_day = pending.schedule.entry_session
        frozen = do_not_trade if fill_day == observed.through else frozenset()
        leaving = {
            listing: day
            for listing, day in _leaving(
                prior_market, _last_closes(prior_market, fill_day), fill_day
            ).items()
            if listing not in frozen
        }
        active = settle_entry(
            checkpoint=prior_checkpoint,
            proposal=pending,
            observed=prior_market,
            open_selected_book=open_selected_book,
            leaving=leaving,
            do_not_trade=frozen,
        )
        events.append(active)
        left = _left_holdings(active, prior_checkpoint.ordered_listing_ids, leaving)
        book, pending = active.entry, None
        if active.entry.schedule.holding_end_session <= observed.through:
            events.append(settle_outcome(active, prior_market))
            active = None
    book = reindex_entry_book(
        book, prior_checkpoint.ordered_listing_ids, checkpoint.ordered_listing_ids
    )
    if pending is not None and prior_checkpoint != checkpoint:
        raise ValueError("portfolio_update.axis_transition_waits_for_sealed_entry")
    if active is not None and prior_checkpoint != checkpoint:
        active = PortfolioObservedSettlement.create(
            **{
                **{k: getattr(active, k) for k in type(active).model_fields if k != "content_hash"},
                "entry": book,
                "pretrade_weights": None
                if active.pretrade_weights is None
                else tuple(
                    dict(
                        zip(
                            prior_checkpoint.ordered_listing_ids,
                            active.pretrade_weights,
                            strict=True,
                        )
                    ).get(v, 0.0)
                    for v in checkpoint.ordered_listing_ids
                ),
                "target_weights": tuple(
                    dict(
                        zip(
                            prior_checkpoint.ordered_listing_ids, active.target_weights, strict=True
                        )
                    ).get(v, 0.0)
                    for v in checkpoint.ordered_listing_ids
                ),
            }
        )
    workbook = _workbook_at_close(observed, checkpoint, prior_checkpoint, previous, fill_day)
    return LineAtClose(book, pending, active, tuple(events), left, workbook)


def first_undecided(checkpoint: RunningBook, previous: PortfolioUpdatePublication | None) -> date:
    """The first session a line has not decided: the one its last decision is entered at, or its
    book."""
    if previous is not None and previous.pending_proposal is not None:
        return previous.pending_proposal.schedule.entry_session
    book = checkpoint.initial_book if previous is None else previous.book
    return book.schedule.entry_session


def advance_decision_state(
    *,
    checkpoint: RunningBook,
    previous: PortfolioUpdatePublication | None,
    prepared: DayInput | None,
    observed: LocalQAMarketSnapshot,
    plan_hash: str,
    published_at: datetime,
    previous_checkpoint: RunningBook | None = None,
    revised_source_hash: str | None = None,
    source_revision: PortfolioSourceRevision | None = None,
    open_selected_book: ForwardBookProvider | None = None,
    provisional_session: date | None = None,
    line: LineAtClose | None = None,
    rules: DayRules | None = None,
    do_not_trade: frozenset[str] = frozenset(),
) -> PortfolioUpdatePublication:
    """Evaluate one observed prefix, then optionally issue the next close proposal.

    `provisional_session` is the last session when its source had not settled some bar of it.
    `line` is what `line_at_close` gave for this prefix, where its caller has it; worked out here
    otherwise. `rules` is what the owner's limits are for a day decided here.
    `do_not_trade` carries the positions set aside for this session.
    """
    book, pending, active, events, left, workbook = line or line_at_close(
        checkpoint=checkpoint,
        previous=previous,
        observed=observed,
        previous_checkpoint=previous_checkpoint,
        open_selected_book=open_selected_book,
        do_not_trade=do_not_trade,
    )
    closes = _last_closes(observed, observed.through)
    if prepared is not None:
        if pending is not None:
            raise ValueError("portfolio_update.previous_entry_pending")
        pending = make_proposal(
            checkpoint=checkpoint,
            book=book,
            prepared=prepared,
            observed=observed,
            open_selected_book=open_selected_book,
            closes=closes,
            rules=rules,
            do_not_trade=do_not_trade,
        )
    if not events and prepared is None and source_revision is None:
        raise ValueError("portfolio_update.no_new_observations")
    shown = book.weights if pending is None else pending.estimated_weights
    return PortfolioUpdatePublication.create(
        plan_hash=plan_hash,
        checkpoint_hash=checkpoint.history_hash,
        input_checkpoint_hash=checkpoint.content_hash
        if checkpoint.lineage_root_hash is not None
        else None,
        parent_hash=None if previous is None else previous.content_hash,
        observed_through=observed.through,
        published_at=published_at,
        book=book,
        pending_proposal=pending,
        active_entry=active,
        events=events,
        source_snapshot_hash=observed.content_hash,
        claim=update_claim(pending, published_at),
        revised_source_hash=revised_source_hash,
        source_revision=source_revision,
        unpriced_holdings=tuple(
            UnpricedHolding(listing, closes[listing][0])
            for listing, weight in zip(checkpoint.ordered_listing_ids, shown, strict=True)
            if weight > TOLERANCE and listing in closes
        ),
        left_holdings=left,
        provisional_session=provisional_session,
        workbook_coverage=workbook,
    )
