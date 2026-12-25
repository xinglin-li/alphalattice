"""The scores a saved book was chosen by, as the authority of its strategy keeps them, and where
each company stood by them on a day."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt

from alphalattice.investment.portfolio_strategy_lab.application.strategy_package import (
    recipe_hashes_match,
)
from alphalattice.investment.portfolio_strategy_lab.policies import (
    installed_strategies,
    lifecycle_research,
)
from alphalattice.investment.portfolio_strategy_lab.policies.post_observed_authority import (
    FrozenHistoricalBookRecipe,
)
from alphalattice.investment.portfolio_strategy_lab.publication.artifacts import (
    PortfolioResearchArtifactStore,
)

type DayScores = tuple[Sequence[str], npt.NDArray[np.float64]]
"""The companies scored on a day and what each got: NaN for one that could not be chosen."""
type Scores = dict[str, dict[date, DayScores]]
"""Each score's own days."""


def book_recipe(
    authority: lifecycle_research.LifecyclePortfolioAuthority, policy_recipe_hash: str
) -> FrozenHistoricalBookRecipe | None:
    """The recipe of ours a saved book was chosen by; None for one a policy of one's own weighed.

    Args:
        authority: The lifecycle authority the book was run on.
        policy_recipe_hash: The policy the book's program names.
    """
    drafted = lifecycle_research.study_book("", authority.components)
    recipes: tuple[FrozenHistoricalBookRecipe, ...] = (
        *installed_strategies.FROZEN_RESEARCH_BOOK_RECIPES,
        *((drafted,) if drafted else ()),
    )
    for recipe in recipes:
        if recipe_hashes_match(recipe.recipe_hash, policy_recipe_hash):
            return recipe
    return None


def kept_scores(
    root: Path,
    authority: lifecycle_research.LifecyclePortfolioAuthority,
    recipe: FrozenHistoricalBookRecipe,
    through: date,
    last: int,
) -> Scores:
    """What each score gave each company on the last selection days its authority keeps.

    Args:
        root: The authority's artifact root.
        authority: The lifecycle authority the book was run on.
        recipe: The recipe whose scores are read (`book_recipe`).
        through: The last day read.
        last: How many days are read at most.
    """
    store, listings = PortfolioResearchArtifactStore(root), authority.ordered_listing_ids

    def lane(digest: str, sessions: Sequence[date], dtype: str) -> npt.NDArray[Any]:
        payload = store.load_packed_bytes(category=lifecycle_research.LANES, content_hash=digest)
        return np.frombuffer(payload, dtype=dtype).reshape(len(sessions), len(listings))

    eligible = lane(authority.decision_hash, authority.formation_sessions, "?")
    asked = [day for day in authority.formation_sessions if day <= through][-last:]
    chosen_on = {day: at for at, day in enumerate(authority.formation_sessions)}
    evidence = {one.component_id: one for one in authority.components}
    found: Scores = {}
    for component in recipe.components:
        if (own := evidence.get(component.component_id)) is None:
            continue
        scores = lane(own.scores_hash, own.formation_sessions, "<f8")
        rows = {day: at for at, day in enumerate(own.formation_sessions)}
        for day in asked:
            if day in rows:
                row = np.where(eligible[chosen_on[day]], scores[rows[day]], np.nan)
                if component.outsider_sentinel is not None:
                    row[row == component.outsider_sentinel] = np.nan
                found.setdefault(own.component_id, {})[day] = (listings, row)
    return found


def ranks_on(
    scored: Scores, columns: Mapping[str, int], days: Sequence[date | None]
) -> dict[str, npt.NDArray[np.int16]]:
    """Where each company stood by each score, a row a day and a column a listing: the best 1, a
    tie in the order of their listings as the engine breaks it, and 0 for none.

    Args:
        scored: The scores, each holding every day named.
        columns: Each listing's column.
        days: The day of each row; None for a row without scores.
    """
    found: dict[str, npt.NDArray[np.int16]] = {}
    axes: dict[int, tuple[npt.NDArray[np.int64], npt.NDArray[np.int64]]] = {}
    for score, own in scored.items():
        ranks = found[score] = np.zeros((len(days), len(columns)), dtype=np.int16)
        for at, day in enumerate(days):
            if day is None:
                continue
            listings, scores = own[day]
            if id(listings) not in axes:
                by_name = np.argsort(np.argsort(np.array(listings)))
                axes[id(listings)] = by_name, np.array([columns.get(one, -1) for one in listings])
            by_name, places = axes[id(listings)]
            order = np.lexsort((by_name, -scores))[: int(np.isfinite(scores).sum())]
            on = places[order] >= 0
            ranks[at, places[order][on]] = np.arange(1, len(order) + 1)[on]
    return found


__all__ = ["DayScores", "Scores", "book_recipe", "kept_scores", "ranks_on"]
