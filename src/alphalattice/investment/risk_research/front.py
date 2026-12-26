"""What the Risk Desk answers: enter it here, by the job at hand.

A function loads its work when it is called, so to import this module costs a start nothing. It
names that work in an import of its own, which a source identity follows: a caller's identity
covers what the answer was made by."""

from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass
from typing import TYPE_CHECKING, NamedTuple

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from datetime import date

    import numpy as np
    from numpy.typing import NDArray

    from alphalattice.capabilities.quant.sector_history import SectorHistory
    from alphalattice.foundation.feature_engine.panels.closure_contracts import SectorRevisionMap
    from alphalattice.investment.risk_research.surfaces.decomposition import (
        FactorIdiosyncraticRiskSurface,
    )
    from alphalattice.investment.risk_research.surfaces.producer import ProducedRiskSurface


class DayModel(NamedTuple):
    """What the installed model of a day's risk is made by."""

    recipe_hash: str
    history_sessions: int
    """The sessions of returns it reads, the last of them before the day."""


@dataclass(frozen=True, slots=True)
class BookRisk:
    """What a day's model says of one book's weights."""

    variance: float
    """Of the book's return in one session."""
    systematic: float
    """The part of the variance the Sector factors carry."""
    specific: float
    """The part each name carries by itself."""
    shares: NDArray[np.float64]
    """Each name's part of the variance, in the model's own order; they sum to one."""


def day_model() -> DayModel:
    """The installed model of a day's risk: its recipe and how many sessions it reads."""
    from alphalattice.investment.risk_research.surfaces.decomposition import (  # lazy: the front
        INSTALLED_RISK_DECOMPOSITION_RECIPE as recipe,
    )

    return DayModel(
        recipe.recipe_hash,
        recipe.conditional_volatility_initialization_sessions + recipe.factor_fit_sessions,
    )


def day_risks(
    days: Sequence[date],
    sessions: tuple[date, ...],
    returns: NDArray[np.float64],
    listings: tuple[str, ...],
    classification: SectorRevisionMap,
    source_hash: str,
    sectors: SectorHistory,
) -> Mapping[date, ProducedRiskSurface]:
    """Each day's risk model, read where it is held, else worked out from the returns and kept.

    Args:
        days: The formation sessions asked for.
        sessions: The sessions of `returns`, in order; a day reads those before it.
        returns: Open-to-open log returns, one row a session and one column a listing.
        listings: The listings of the columns.
        classification: The Sector of every listing.
        source_hash: The identity of what `returns` was read from.
        sectors: The Sector history that says which Sector was in force on a day.

    Raises:
        RiskDecompositionError: A day has too few sessions before it, or the inputs disagree.
    """
    from alphalattice.investment.risk_research.surfaces.decomposition import (  # lazy: the front
        INSTALLED_RISK_DECOMPOSITION_RECIPE as recipe,
    )
    from alphalattice.investment.risk_research.surfaces.factors import (  # lazy: the front
        catalog_factor_surfaces,
    )
    from alphalattice.investment.risk_research.surfaces.grouped import (  # lazy: the front
        GroupedFactorSurfaces,
    )
    from alphalattice.investment.risk_research.surfaces.producer import (  # lazy: the front
        RiskDecompositionInputs,
        RiskSurfaceProducer,
    )

    producer, needed = RiskSurfaceProducer(recipe), day_model().history_sessions
    store = GroupedFactorSurfaces(catalog_factor_surfaces())  # many days, few snapshots
    models = {}
    for day in days:
        stop = bisect_left(sessions, day)
        window = slice(max(0, stop - needed), stop)
        models[day] = producer.produce(
            RiskDecompositionInputs.at(
                day,
                sessions[window],
                listings,
                returns[window],
                classification,
                source_hash,
                sectors,
            ),
            store=store,
        )
    store.admit_held()
    return models


def book_risk(model: FactorIdiosyncraticRiskSurface, weights: NDArray[np.float64]) -> BookRisk:
    """What a day's model says of a book, its weights in the model's listing order."""
    systematic, specific = model.variance_split(weights)
    return BookRisk(
        float(model.book_variance(weights)), systematic, specific, model.variance_shares(weights)
    )
