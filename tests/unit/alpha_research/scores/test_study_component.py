"""A promoted model-development study's own model becomes a component the lifecycle refits."""

import pytest

from alphalattice.investment.alpha_research.scores.heterogeneous_product import (
    INSTALLED_HETEROGENEOUS_ALPHA_STRATEGY,
    is_installed_component,
    is_study_component,
)
from alphalattice.investment.alpha_research.scores.product_recipe import PRODUCT_ESTIMATOR_POINT
from alphalattice.investment.alpha_research.scores.study_component import study_component_of

TEST_SOURCE = "src/alphalattice/investment/alpha_research/scores/study_component.py"
FACTORS = ("mom_21", "vol_63")
PARAMETERS = PRODUCT_ESTIMATOR_POINT.model_dump(exclude={"kind", "adapter_id"})
ROW = {
    "task_id": "a-study",
    "lifecycle": "SUCCEEDED",
    "research_lane": "PROMOTION",
    "program_hash": "blake3:" + "ab" * 32,
    "model_adapter_id": "dynamic_panel_lightgbm",
    "model_parameters": PARAMETERS,
    "factor_ids": list(FACTORS),
    "target_recipe_id": "CROSS_SECTIONAL_TOTAL_RETURN_STD_Z",
}
CASES = {
    "promoted": ({}, None),
    "another-adapter": ({"model_adapter_id": "ridge"}, "study_adapter_not_refittable"),
    "early-stopping": (
        {"model_parameters": {**PARAMETERS, "training_policy": "EARLY_STOPPING"}},
        "study_adapter_not_refittable",
    ),
    "sector-residual-target": (
        {"target_recipe_id": "SECTOR_RESIDUAL_RANK_GAUSS"},
        "study_target_not_refittable",
    ),
    "factor-outside-the-axis": ({"factor_ids": ["mom_21", "own_factor"]}, "factor_not_in_training"),
    "exploration": ({"research_lane": "EXPLORATION"}, "exploration_not_promoted"),
    "not-succeeded": ({"lifecycle": "FAILED"}, "completed_parent_required"),
}


@pytest.mark.proves("alpha_research.a_promoted_study_is_a_refittable_component")
@pytest.mark.parametrize(("changed", "refusal"), CASES.values(), ids=CASES)
def test_a_promoted_study_is_a_component_and_anything_else_is_refused_by_name(changed, refusal):
    """A promoted study's dynamic-panel model on training-axis factors with the total-return
    target is a component, and every other study is refused by name."""
    if refusal is not None:
        with pytest.raises(ValueError, match=refusal):
            study_component_of(ROW | changed, FACTORS)
        return
    component = study_component_of(ROW, FACTORS)
    template = INSTALLED_HETEROGENEOUS_ALPHA_STRATEGY.component("G6_R0_FAST_REBOUND")
    assert component.component_id == "STUDY_ABABABABABAB"
    assert component.ordered_feature_ids == tuple(
        f"RELATIVE_STOCK_CROSS_SECTION::{factor}" for factor in FACTORS
    )
    assert component.target_recipe == "EXACT_FROZEN_G0_H1_WHOLE_UNIVERSE_TARGET"
    assert component.estimator_point == PRODUCT_ESTIMATOR_POINT
    assert (component.seeds, component.training_window_sessions) == (
        template.seeds,
        template.training_window_sessions,
    )
    assert is_study_component(component) and not is_installed_component(component)
