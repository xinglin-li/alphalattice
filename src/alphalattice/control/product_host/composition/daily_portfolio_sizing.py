"""Compose the installed Portfolio executor and the linked Risk forecast for a Daily."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import numpy as np

from alphalattice.capabilities.domain_contracts.identity_successors import is_current
from alphalattice.capabilities.domain_contracts.spans import span
from alphalattice.foundation.causal_outcomes.execution.readers import planned_local_qa_schedule
from alphalattice.foundation.feature_engine.storage.repositories import FeatureStateRepository
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.investment.portfolio_strategy_lab.application.calibration import (
    FloatArray,
    ForwardPortfolioSizing,
    ForwardRiskForecast,
    PreparedPortfolioComponentInput,
)
from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
    PortfolioDecisionCheckpoint,
    PortfolioEntryBook,
)
from alphalattice.investment.portfolio_strategy_lab.application.tranche_book_execution import (
    ComponentBookProvider,
    open_component_book,
)
from alphalattice.investment.portfolio_strategy_lab.campaign.authority import (
    ForwardSelectedBookRisk,
)
from alphalattice.investment.portfolio_strategy_lab.inputs.shared_lanes import sector_exposure_lanes
from alphalattice.investment.portfolio_strategy_lab.policies.lifecycle_research import (
    open_selected_book_risk,
    selected_book_component,
)
from alphalattice.investment.portfolio_strategy_lab.policies.tranche_book import TrancheBookRecipe
from alphalattice.investment.risk_research.estimators.catalog import (
    build_installed_risk_estimator_catalog,
    numerical_binding_role,
)
from alphalattice.investment.risk_research.estimators.contracts import (
    BoundRiskReturnInput,
    EstimatedCovariance,
)
from alphalattice.investment.risk_research.estimators.matrix_identity import matrix_content_hash
from alphalattice.investment.risk_research.evaluation.campaign_metrics import unpack_chunk_matrices
from alphalattice.investment.risk_research.experiments.development import admit_covariance_estimate
from alphalattice.investment.risk_research.experiments.development_artifacts import (
    RiskDevelopmentCovarianceSurface,
)
from alphalattice.investment.risk_research.experiments.window import REQUIRED_LOOKBACK_SESSIONS
from alphalattice.investment.risk_research.surfaces.artifacts import RiskArtifactStore
from alphalattice.investment.risk_research.surfaces.returns import causal_forecast_returns

from ..research_authoring.factor_inputs import PROFILE


class DailyPortfolioSizing:
    """Read the selected formation and hand its sealed inputs to the Portfolio executor."""

    def __init__(self, workspace: Path) -> None:
        """Bind the forecast and executor to the Daily's workspace."""
        self.workspace = workspace

    def prepare(
        self,
        checkpoint: PortfolioDecisionCheckpoint,
        base: PreparedPortfolioComponentInput,
        *,
        check_cancelled: Callable[[], None],
    ) -> PreparedPortfolioComponentInput:
        """Seal this formation's inputs inside the admitted Daily's existing preparation stage."""
        selected = checkpoint.selected_book
        assert selected is not None
        workspace = self.workspace
        day, listings = base.formation_session, base.ordered_listing_ids
        if listings != checkpoint.ordered_listing_ids:
            raise ValueError(f"research_update.selected_listing_axis_unavailable:{day}")
        market = MarketDataRepository(workspace)
        risk = None
        if not isinstance(selected.policy, TrancheBookRecipe) or selected.policy.consumes_risk:
            try:
                historical = open_selected_book_risk(
                    workspace, checkpoint.selected_risk_relative, selected
                ).surface
            except (OSError, ValueError) as error:
                raise ValueError(f"research_update.risk_estimator_unavailable:{day}") from error
            with span("compute", "forward_risk"):
                estimate, return_window = estimate_forward_risk(
                    market=market, historical=historical, formation=day, listings=listings
                )
            check_cancelled()
            chunk = RiskArtifactStore(workspace / "artifacts").publish_covariance_chunk(
                formation_sessions=(day,),
                matrices=(estimate.matrix,),
                matrix_hashes=(estimate.diagnostics.matrix_hash,),
                ordered_listing_ids=listings,
            )
            risk = ForwardRiskForecast.create(
                historical_surface_hash=historical.surface_hash,
                recipe_hash=historical.recipe_hash,
                return_window_hash=return_window,
                ordered_listing_ids=listings,
                covariance=chunk,
            )
        try:
            manifest = market.current_quality_filtered_research_manifest(market_profile_id=PROFILE)
            if manifest is None:
                raise ValueError("research_update.selected_universe_unavailable")
            feature = FeatureStateRepository(market.database, market_data=market)
            history = feature.sector_history(manifest, listing_ids=listings)
            if history is None:
                raise ValueError("research_update.selected_sectors_unavailable")
            classification = history.at(day)
            sectors = tuple(classification[listing] for listing in listings)
        except (KeyError, OSError, ValueError) as error:
            raise ValueError(f"research_update.selected_sectors_unavailable:{day}") from error
        return base.with_forward_sizing(ForwardPortfolioSizing(sectors=sectors, risk=risk))

    def read_risk(self, forecast: ForwardRiskForecast) -> ForwardSelectedBookRisk:
        """Reopen a proposal's sealed matrix without touching the market or estimating again."""
        (day,) = forecast.covariance.formation_sessions
        try:
            (matrix,) = unpack_chunk_matrices(
                store=RiskArtifactStore(self.workspace / "artifacts"),
                chunk=forecast.covariance,
                ordered_listing_ids=forecast.ordered_listing_ids,
            )
            if (
                not np.isfinite(matrix).all()
                or (matrix_content_hash(matrix),) != forecast.covariance.matrix_hashes
            ):
                raise ValueError("research_update.risk_forecast_matrix_invalid")
        except (OSError, ValueError) as error:
            raise ValueError(f"research_update.risk_forecast_unavailable:{day}") from error
        matrix.setflags(write=False)
        return ForwardSelectedBookRisk(
            forecast.content_hash, forecast.recipe_hash, forecast.ordered_listing_ids, day, matrix
        )

    def open_book(
        self,
        checkpoint: PortfolioDecisionCheckpoint,
        book: PortfolioEntryBook,
        prepared: PreparedPortfolioComponentInput,
    ) -> ComponentBookProvider:
        """Open the installed book executor on one verified forward formation."""
        selected, sizing = checkpoint.selected_book, prepared.forward_sizing
        day, listings = prepared.formation_session, checkpoint.ordered_listing_ids
        if selected is None or sizing is None or prepared.ordered_listing_ids != listings:
            raise ValueError(f"portfolio_update.selected_input_invalid:{day}")
        if not isinstance(selected.policy, TrancheBookRecipe) or selected.policy.consumes_risk:
            if (
                sizing.risk is None
                or sizing.risk.historical_surface_hash != selected.risk_surface_hash
            ):
                raise ValueError(f"research_update.risk_forecast_unavailable:{day}")
            risk = self.read_risk(sizing.risk)
        else:
            risk = None
        exposure, anchor = sector_exposure_lanes(
            dict(zip(listings, sizing.sectors, strict=True)), listings=listings, sessions=(day,)
        )
        formation = prepared.formation_input()
        component = selected_book_component(
            book=selected,
            component_id=checkpoint.package.component_ids[0],
            workspace=_ForwardDecisionAxes((day,), listings, exposure, anchor),
            scores=formation.scores[None, :],
            decision_eligible=formation.decision_eligible[None, :],
            risk=risk,
            curves=(
                ()
                if formation.causal_rank_return_curve is None
                else (formation.causal_rank_return_curve,)
            ),
        )
        return open_component_book(
            (component,),
            initial_sleeve_weights=np.asarray(book.sleeves),
            schedule_offset=book.next_position,
        )


@dataclass(frozen=True, slots=True)
class _ForwardDecisionAxes:
    formation_sessions: tuple[date, ...]
    ordered_listing_ids: tuple[str, ...]
    sector_exposure_matrix: FloatArray
    equal_weight_sector_exposure: FloatArray


def estimate_forward_risk(
    *,
    market: MarketDataRepository,
    historical: RiskDevelopmentCovarianceSurface,
    formation: date,
    listings: tuple[str, ...],
) -> tuple[EstimatedCovariance, str]:
    """Apply a linked Risk study's registered method to the Daily's causal return window."""
    binding = historical.program_binding
    try:
        adapter = build_installed_risk_estimator_catalog().resolve(historical.recipe_envelope)
        if adapter.adapter_id != binding.selected_adapter_id or not is_current(
            numerical_binding_role(adapter.adapter_id),
            binding.selected_numerical_binding_hash,
            adapter.describe_numerical_binding().numerical_binding_hash,
        ):
            raise ValueError("risk_research.resolved_numerical_binding_mismatch")
    except (TypeError, ValueError) as error:
        raise ValueError(
            f"research_update.risk_estimator_unavailable:{formation}:{error}"
        ) from error

    count = REQUIRED_LOOKBACK_SESSIONS + 2  # initial raw open plus the estimator's return rows
    calendar = planned_local_qa_schedule(formation - timedelta(days=count * 2), formation)
    sessions = tuple(
        point.formation_session for point in calendar if point.formation_session <= formation
    )
    manifest = market.current_quality_filtered_research_manifest(market_profile_id=PROFILE)
    if manifest is None or len(sessions) < count or sessions[-1] != formation:
        raise ValueError(f"research_update.risk_return_window_unavailable:{formation}")
    try:
        returns, return_window_hash = causal_forecast_returns(
            market, manifest, ordered_listing_ids=listings, raw_sessions=sessions[-count:]
        )
        inputs = BoundRiskReturnInput.create(
            return_surface_hash=return_window_hash,
            ordered_listing_ids=listings,
            formation_session=formation,
            returns=returns,
        )
    except (OSError, ValueError) as error:
        raise ValueError(
            f"research_update.risk_return_window_unavailable:{formation}:{error}"
        ) from error
    try:
        estimate = adapter.estimate(recipe=historical.recipe_envelope, inputs=inputs)
        admit_covariance_estimate(
            estimate, ordered_listing_ids=listings, formation_session=formation
        )
    except ValueError as error:
        raise ValueError(
            f"research_update.risk_forecast_unavailable:{formation}:{error}"
        ) from error
    return estimate, return_window_hash
