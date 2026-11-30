"""A promoted Alpha study's own model, made a component the lifecycle refits.

A component is what the lifecycle refits each quarter and scores each day. The installed four
are fixed recipes; a study component is built from one completed, promoted model-development
study's sealed declaration: its estimator point, its base factors and its target. It keeps the
product's lifecycle geometry (a 1,260-session window, quarterly refits, three seeds by four
vintages) and the installed fast-rebound component's full-universe candidate and score surface,
so everything downstream of a component serves it unchanged.

What the lifecycle cannot refit is refused by name, with where a new model goes instead:
another model adapter or an early-stopping policy, a target the lifecycle does not compile, and
a base factor outside the frozen training axis.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from pydantic import ValidationError

from alphalattice.capabilities.alpha_modeling.adapters.lightgbm_dynamic_panel import (
    DYNAMIC_PANEL_LIGHTGBM_ADAPTER_ID,
    DYNAMIC_PANEL_LIGHTGBM_SEEDS,
)
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.investment.alpha_research.scores.heterogeneous_product import (
    INSTALLED_HETEROGENEOUS_ALPHA_STRATEGY,
    HeterogeneousAlphaComponentRecipe,
    HeterogeneousAlphaError,
)
from alphalattice.investment.alpha_research.scores.product_recipe import (
    AlphaEstimatorParameterPoint,
)
from alphalattice.investment.alpha_research.targets.total_return import (
    TOTAL_RETURN_ALPHA_TARGET_RECIPE_ID,
)
from alphalattice.kernel.identity import blake3_hex

STUDY_FEATURE_ROLE: Final = "RELATIVE_STOCK_CROSS_SECTION"
"""Each base factor enters the lifecycle under its standard sector-neutral cross-section scale."""

REFITTABLE_TARGETS: Final = {
    TOTAL_RETURN_ALPHA_TARGET_RECIPE_ID: "EXACT_FROZEN_G0_H1_WHOLE_UNIVERSE_TARGET",
}
"""A study target the lifecycle compiles, and the lifecycle target method that compiles it: the
whole-universe one-session total return, standardized across the cross-section."""

_POINT_FIELDS: Final = tuple(
    name for name in AlphaEstimatorParameterPoint.model_fields if name not in {"kind", "adapter_id"}
)


def study_component_id(plan_hash: str) -> str:
    """The component id a study's sealed program hash names: `STUDY_` and its first twelve hex
    digits in capitals, the form a training source's id and handle keep."""
    return "STUDY_" + blake3_hex(plan_hash)[:12].upper()


def study_component(
    *,
    plan_hash: str,
    model_adapter_id: str,
    model_parameters: Mapping[str, Any],
    base_factor_ids: tuple[str, ...],
    target_recipe_id: str,
    training_factor_ids: tuple[str, ...],
) -> HeterogeneousAlphaComponentRecipe:
    """Build the lifecycle component of one study's sealed declaration.

    Args:
        plan_hash: The study's sealed plan hash, which names the component.
        model_adapter_id: The study's model adapter.
        model_parameters: The study's admitted estimator parameters.
        base_factor_ids: The study's ordered base factors.
        target_recipe_id: The study's target recipe.
        training_factor_ids: The frozen training factor axis the lifecycle trains over.

    Returns:
        The component, sealed with its own recipe hash.

    Raises:
        HeterogeneousAlphaError: `alpha_research.study_adapter_not_refittable` for another
            adapter, an early-stopping policy or a point outside the adapter's bounds;
            `alpha_research.study_target_not_refittable` for a target the lifecycle does not
            compile; `alpha_research.study_factor_not_in_training_axis` for a base factor the
            lifecycle cannot train on.
    """
    if model_adapter_id != DYNAMIC_PANEL_LIGHTGBM_ADAPTER_ID:
        raise HeterogeneousAlphaError("alpha_research.study_adapter_not_refittable")
    try:
        point = AlphaEstimatorParameterPoint.model_validate(
            {name: model_parameters[name] for name in _POINT_FIELDS if name in model_parameters}
        )
        point.resolve(seed=int(model_parameters.get("seed", DYNAMIC_PANEL_LIGHTGBM_SEEDS[0])))
    except (ValidationError, ValueError) as error:
        raise HeterogeneousAlphaError("alpha_research.study_adapter_not_refittable") from error
    target = REFITTABLE_TARGETS.get(target_recipe_id)
    if target is None:
        raise HeterogeneousAlphaError("alpha_research.study_target_not_refittable")
    if not base_factor_ids or set(base_factor_ids) - set(training_factor_ids):
        raise HeterogeneousAlphaError("alpha_research.study_factor_not_in_training_axis")
    features = tuple(f"{STUDY_FEATURE_ROLE}::{factor}" for factor in base_factor_ids)
    # The installed fast-rebound component's geometry, candidate and score surface; the study's
    # own estimator, factors and target.
    template = INSTALLED_HETEROGENEOUS_ALPHA_STRATEGY.component("G6_R0_FAST_REBOUND")
    return HeterogeneousAlphaComponentRecipe.create(
        **template.model_dump(exclude={"kind", "parent_recipe_hash", "recipe_hash"})
        | {
            "component_id": study_component_id(plan_hash),
            "family_id": "STUDY_MODEL",
            "feature_axis_id": "STUDY_FEATURE_AXIS",
            "feature_axis_hash": canonical_hash(list(features)),
            "feature_count": len(features),
            "ordered_feature_ids": features,
            "target_recipe": target,
            "estimator_point": point,
        }
    )


def study_component_of(
    row: Mapping[str, Any], training_factor_ids: tuple[str, ...]
) -> HeterogeneousAlphaComponentRecipe:
    """Rebuild one listed study's component: it must have succeeded and be promoted.

    Args:
        row: The study listing's row: lifecycle, research lane, program hash, adapter,
            parameters, factors and target.
        training_factor_ids: The frozen training factor axis.

    Returns:
        The study's component.

    Raises:
        ValueError: `research_strategy.completed_parent_required` for a study that has not
            succeeded, `research_lane.exploration_not_promoted:<task>` for one not promoted,
            and `study_component`'s refusals.
    """
    if row.get("lifecycle") != "SUCCEEDED":
        raise ValueError("research_strategy.completed_parent_required")
    if row.get("research_lane") != "PROMOTION":
        raise ValueError(f"research_lane.exploration_not_promoted:{row['task_id']}")
    return study_component(
        plan_hash=str(row["program_hash"]),
        model_adapter_id=str(row.get("model_adapter_id")),
        model_parameters=dict(row["model_parameters"]),
        base_factor_ids=tuple(str(value) for value in row["factor_ids"]),
        target_recipe_id=str(row["target_recipe_id"]),
        training_factor_ids=training_factor_ids,
    )
