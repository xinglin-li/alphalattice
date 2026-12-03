"""Which Alpha component a component id names: an installed one, or a promoted study's own.

Model training, the lifecycle and a research strategy each take a component by its id. An
installed id names one of the installed recipes; a `STUDY_<hex>` id names the completed,
promoted model-development study whose sealed program hash begins with that hex, rebuilt from
the study's declaration as the listing records it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from typing import Any, Final, cast

from alphalattice.investment.alpha_research.scores.heterogeneous_product import (
    INSTALLED_HETEROGENEOUS_ALPHA_STRATEGY,
    ComponentId,
    HeterogeneousAlphaComponentRecipe,
)
from alphalattice.investment.alpha_research.scores.study_component import (
    study_component_id,
    study_component_of,
)

TRAINED_COMPONENTS: Final = frozenset({"G2_R0_TREND", "G6_R0_FAST_REBOUND"})
"""The installed components model training prepares."""


def study_rows(rows: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The listing's model-development studies: the rows that record a model's declaration."""
    return [row for row in rows if "model_parameters" in row and "target_recipe_id" in row]


def study_offers(
    rows: Iterable[Mapping[str, Any]], training_factor_ids: Callable[[], tuple[str, ...]]
) -> list[dict[str, str]]:
    """Each completed, promoted model-development study as a component, or its refusal.

    Args:
        rows: The listing's rows.
        training_factor_ids: The frozen training factor axis.

    Returns:
        Per study, its task id and its component id, or the refusal that names why its model
        does not refit.
    """
    offers = []
    for row in study_rows(rows):
        if row.get("lifecycle") != "SUCCEEDED" or row.get("research_lane") != "PROMOTION":
            continue
        try:
            offer = {"component_id": study_component_of(row, training_factor_ids()).component_id}
        except ValueError as error:
            offer = {"refusal": str(error)}
        offers.append({"study_task_id": str(row["task_id"]), **offer})
    return offers


def resolve_component(
    component_id: str,
    *,
    list_experiments: Callable[[], Mapping[str, Any]] | None,
    training_factor_ids: Callable[[], tuple[str, ...]],
) -> HeterogeneousAlphaComponentRecipe:
    """The component an id names, for model training and the lifecycle.

    Raises:
        ValueError: `model_training.component_selection_invalid` for an id that names neither an
            installed trained component nor exactly one study, and a study's own refusals.
    """
    if component_id in TRAINED_COMPONENTS:
        return INSTALLED_HETEROGENEOUS_ALPHA_STRATEGY.component(cast(ComponentId, component_id))
    if not component_id.startswith("STUDY_") or list_experiments is None:
        raise ValueError("model_training.component_selection_invalid")
    named = [
        row
        for row in study_rows(list_experiments()["experiments"])
        if study_component_id(str(row["program_hash"])) == component_id
    ]
    if len(named) != 1:
        raise ValueError("model_training.component_selection_invalid")
    return study_component_of(named[0], training_factor_ids())
