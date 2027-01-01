"""Read and seal the illustrative ranking inside its tryout workspace."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from datetime import date
from math import isfinite
from pathlib import Path
from uuid import UUID

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from alphalattice.capabilities.data.calendar import materialize_calendar_schedule
from alphalattice.capabilities.domain_contracts.identity import canonical_json
from alphalattice.control.data_platform.tryout_readiness import left_out_listings
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceManifest,
    read_research_workspace_manifest,
)
from alphalattice.control.product_host.publication.goals import GoalStore
from alphalattice.control.task_control.contracts import TaskLifecycle, TaskRecord
from alphalattice.control.workspace_runtime.paths import resolve_confined
from alphalattice.evidence.alternative_evidence.runtime.coverage import UNIT_LIMIT
from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
from alphalattice.foundation.feature_engine.producers.base_materializer import (
    BaseFeatureMaterializer,
)
from alphalattice.foundation.feature_engine.runtime.service import feature_source_frame
from alphalattice.foundation.feature_engine.storage.repositories import FeatureStateRepository
from alphalattice.foundation.market_data_ops.sources.manifest import UniverseManifest
from alphalattice.foundation.market_data_ops.sources.tryout import TRYOUT_WINDOW
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.investment.portfolio_strategy_lab.application.tryout import (
    TryoutRankingDeclaration,
    TryoutRule,
    TryoutRuleError,
    rank_tryout,
    tryout_ranking_declaration,
)
from alphalattice.investment.portfolio_strategy_lab.publication.artifacts import (
    PortfolioPublicationError,
    PortfolioResearchArtifactStore,
)
from alphalattice.kernel.clock import utc_now

_CATEGORY = "tryout-rankings"


class TryoutHolding(BaseModel):
    """An illustrative allocation at one ranked listing."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    listing_id: str = Field(min_length=1)
    symbol: str = Field(min_length=1)
    rank: int = Field(ge=1)
    weight: float = Field(gt=0, le=1)


class TryoutRankingRef(BaseModel):
    """The exact sealed ranking that an Evidence review reads."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    workspace_id: str
    goal_id: UUID
    formation_date: date
    rule: TryoutRule
    artifact_hash: str
    holdings: tuple[TryoutHolding, ...] = Field(min_length=1)
    unranked: tuple[str, ...]

    @property
    def by_weight(self) -> tuple[TryoutHolding, ...]:
        """The holdings in the order a review takes them: the highest weights first."""
        return tuple(sorted(self.holdings, key=lambda row: (-row.weight, row.rank)))

    @property
    def reviewed(self) -> tuple[TryoutHolding, ...]:
        """The holdings the trial's review reads: one unit of them."""
        return self.by_weight[:UNIT_LIMIT]


def _ranking_store(workspace: Path) -> PortfolioResearchArtifactStore:
    category = resolve_confined(workspace, f"artifacts/portfolio-strategy-lab/{_CATEGORY}")
    return PortfolioResearchArtifactStore(category.parents[1])


def read_tryout_ranking(
    workspace: Path,
    manifest: ResearchWorkspaceManifest,
    *,
    goal_id: UUID | str,
    artifact_hash: str | None,
) -> TryoutRankingRef:
    """Read one sealed result by its hash using the selected workspace manifest."""
    if manifest.purpose != "TRYOUT":
        raise TryoutRuleError("tryout.first_use_workspace")
    if artifact_hash is None:
        raise TryoutRuleError("tryout.ranking_not_ready")
    try:
        payload = _ranking_store(workspace).load_document(
            category=_CATEGORY, content_hash=artifact_hash
        )
    except PortfolioPublicationError as exc:
        if str(exc) == "portfolio_strategy_lab.artifact_absent":
            raise TryoutRuleError("tryout.ranking_not_ready") from exc
        raise
    try:
        document = json.loads(payload)
        if not isinstance(document, dict) or (document.get("kind"), document.get("purpose")) != (
            "TryoutRanking",
            "TRYOUT",
        ):
            raise ValueError("not a tryout ranking")
        rows = document.get("ranking")
        if not isinstance(rows, list):
            raise ValueError("missing ranked holdings")
        ref = TryoutRankingRef.model_validate(
            {
                "workspace_id": document.get("workspace_id"),
                "goal_id": document.get("goal_id"),
                "formation_date": document.get("formation_date"),
                "rule": document.get("rule"),
                "artifact_hash": artifact_hash,
                "unranked": document.get("unranked"),
                "holdings": [
                    {key: row.get(key) for key in TryoutHolding.model_fields}
                    if isinstance(row, dict)
                    else row
                    for row in rows
                ],
            }
        )
    except ValueError as exc:
        raise PortfolioPublicationError("portfolio_strategy_lab.artifact_tampered") from exc
    if ref.workspace_id != manifest.workspace_id or str(ref.goal_id) != str(goal_id):
        raise TryoutRuleError("tryout.ranking_not_ready")
    if any(holding.rank != rank for rank, holding in enumerate(ref.holdings, start=1)):
        raise PortfolioPublicationError("portfolio_strategy_lab.artifact_tampered")
    return ref


def _kept_ranking(goals: GoalStore, goal_id: UUID) -> str | None:
    """The hash of the one ranking a trial's goal keeps, or None before it has ranked."""
    kept = (entry.get("tryout_ranking") for entry in goals.attributed(goal_id))
    return next((str(value) for value in kept if value is not None), None)


def open_trial_ranking(workspace: Path) -> TryoutRankingRef | None:
    """The sealed ranking the workspace's trial keeps, which its review and the review's
    sources read; None in a workspace that is no trial, or before the trial has ranked."""
    manifest = read_research_workspace_manifest(workspace)
    goals = GoalStore(workspace / "artifacts", manifest.workspace_id, manifest.data_root)
    goal = goals.tryout() if manifest.purpose == "TRYOUT" else None
    kept = None if goal is None else _kept_ranking(goals, goal.goal_id)
    if goal is None or kept is None:
        return None
    return read_tryout_ranking(workspace, manifest, goal_id=goal.goal_id, artifact_hash=kept)


def read_trial_momentum(
    workspace: Path,
    declaration: TryoutRankingDeclaration,
    universe: UniverseManifest,
    *,
    formation: date,
) -> tuple[dict[str, float], dict[str, dict[str, str]]]:
    """Each prepared listing's own value of the rule's Feature at the formation's close, and the
    hashes of the price rows and corporate actions it was computed from.

    The Feature's owner computes a value from that listing's stored prices up to that close, on
    the market's own sessions. A listing with too few prices for it, or with none at that close, is
    left out, never filled.
    """
    materializer = BaseFeatureMaterializer(FeatureCatalog.load())
    start = formation - TRYOUT_WINDOW
    schedule = materialize_calendar_schedule(
        universe.profile.calendar_id.split("_"),
        start=start,
        end=formation,
        as_of_timestamp=utc_now(),
    )
    held = schedule.column("session_date").to_numpy(zero_copy_only=False)
    sessions = np.unique(held).astype("datetime64[D]").tolist()
    sources = FeatureStateRepository(workspace).feature_source_inputs_by_listing(
        {listing.listing_id: (universe, start) for listing in universe.listings}, through=formation
    )
    values: dict[str, float] = {}
    for listing_id, source in sources.items():
        try:
            frame = feature_source_frame(source, sessions=sessions)
        except ValueError as error:
            raise TryoutRuleError("tryout.prices_not_ready") from error
        if not isfinite(frame["provider_adjusted_close"].iloc[-1]):
            continue  # it did not trade at the formation's close
        block = materializer.materialize_listing(
            listing_id=listing_id,
            projected_bars=frame,
            market_bars=frame.iloc[:0],  # a trial holds no market reference; its rule reads none
            sessions=(formation,),
        )
        value = float(block.values[declaration.feature_id].iloc[0])
        if isfinite(value):
            values[listing_id] = value
    return values, {
        key: {"raw_input_hash": source.raw_hash, "action_set_hash": source.action_hash}
        for key, source in sources.items()
    }


def publish_prepared_tryout_ranking(
    workspace: Path, goals: GoalStore, *, goal_id: UUID, tasks: Callable[[], Iterable[TaskRecord]]
) -> dict[str, object] | None:
    """The trial's ranking: sealed once, on the day its admitted preparation prepared, and kept by
    its goal, so no later price or session moves it."""
    manifest = read_research_workspace_manifest(workspace)
    if manifest.purpose != "TRYOUT":
        raise TryoutRuleError("tryout.first_use_workspace")
    if (kept := _kept_ranking(goals, goal_id)) is not None:
        read_tryout_ranking(workspace, manifest, goal_id=goal_id, artifact_hash=kept)
        sealed = _ranking_store(workspace).load_document(category=_CATEGORY, content_hash=kept)
        return {**json.loads(sealed), "artifact_hash": kept}
    if manifest.data_update is None:
        return None
    done = (task for task in tasks() if task.lifecycle is TaskLifecycle.SUCCEEDED)
    prepared = next((task.input.payload["plan"]["target_session"] for task in done), None)
    profile, market = manifest.data_update.market_profile_id, MarketDataRepository(workspace)
    universe = market.current_quality_filtered_research_manifest(market_profile_id=profile)
    if prepared is None or universe is None:
        return None
    formation, declaration = date.fromisoformat(prepared), tryout_ranking_declaration()
    values, inputs = read_trial_momentum(workspace, declaration, universe, formation=formation)
    ranked = rank_tryout(values)
    symbols = {row.listing_id: row.symbol for row in universe.listings}
    unranked = {symbol for listing_id, symbol in symbols.items() if listing_id not in values}
    unranked.update(left_out_listings(market, profile, universe))
    result: dict[str, object] = {
        "kind": "TryoutRanking",
        "purpose": manifest.purpose,
        "workspace_id": manifest.workspace_id,
        "goal_id": str(goal_id),
        "strategy_recipe_hash": declaration.recipe_hash,
        "formation_date": formation.isoformat(),
        "rule": declaration.rule,
        "universe": universe.revision_sha256,
        "feature_id": declaration.feature_id,
        "screen": "Illustrative 12-minus-1 momentum screen",
        "unranked": sorted(unranked),
        "ranking": [
            {
                "listing_id": listing_id,
                "symbol": symbols[listing_id],
                "rank": rank,
                "weight": 1 / len(ranked),
                "momentum": momentum,
                **inputs[listing_id],
            }
            for rank, (listing_id, momentum) in enumerate(ranked, start=1)
        ],
    }
    artifact_hash = _ranking_store(workspace).publish_document(
        category=_CATEGORY,
        payload=canonical_json(result).encode("utf-8"),
    )
    goals.attribute(goal_id, {"tryout_ranking": artifact_hash})
    return {**result, "artifact_hash": artifact_hash}
