"""Shared shapes for running books and dated decision plans in Portfolio tests."""

from datetime import date

from alphalattice.control.data_platform.maintenance.contracts import (
    WorkspaceDataUpdateBinding,
    WorkspaceDataUpdatePlan,
)
from alphalattice.control.product_host.composition.decision_advancement import (
    DecisionAdvancementPlan,
)
from alphalattice.foundation.causal_outcomes.execution.contracts import (
    CausalExecutionSchedulePoint,
)
from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
    PortfolioEntryBook,
)
from alphalattice.markets import Market


def entry_book_without_paper(entry_session: date) -> PortfolioEntryBook:
    """Give a running-book double an entry session and the standard paper default."""
    schedule = CausalExecutionSchedulePoint.model_construct(entry_session=entry_session)
    return PortfolioEntryBook.model_construct(schedule=schedule)


def advancement_plan_at_venue(venue: Market, **fields: object) -> DecisionAdvancementPlan:
    """Mirror the plan and Data binding that readback opens for a declared market."""
    binding = WorkspaceDataUpdateBinding.model_construct(market_profile_id=venue.id)
    data_plan = WorkspaceDataUpdatePlan.model_construct(binding=binding)
    return DecisionAdvancementPlan.model_construct(data_plan=data_plan, **fields)
