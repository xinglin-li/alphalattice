"""A book drafted from a promoted study holds the study's own model, sized as the rebound book."""

from datetime import date
from uuid import UUID

import pytest

from alphalattice.investment.alpha_research.scores.heterogeneous_product import (
    INSTALLED_HETEROGENEOUS_ALPHA_STRATEGY,
)
from alphalattice.investment.alpha_research.scores.product_lifecycle import (
    AlphaModelLifecycleRecipe,
)
from alphalattice.investment.alpha_research.scores.product_recipe import PRODUCT_ESTIMATOR_POINT
from alphalattice.investment.alpha_research.scores.study_component import study_component
from alphalattice.investment.portfolio_strategy_lab.policies.installed_strategies import (
    REBOUND_RETURN_BOOK_RECIPE,
    frozen_book_package,
    research_book_controls,
)
from alphalattice.investment.portfolio_strategy_lab.policies.lifecycle_research import (
    LifecycleScoreEvidence,
    study_book,
)
from tests._support.identity_fixtures import fixture_digest

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/policies/lifecycle_research.py"
FACTORS = ("mom_21", "vol_63")
STUDY = study_component(
    plan_hash=fixture_digest("a promoted study"),
    model_adapter_id="dynamic_panel_lightgbm",
    model_parameters=PRODUCT_ESTIMATOR_POINT.model_dump(exclude={"kind", "adapter_id"}),
    base_factor_ids=FACTORS,
    target_recipe_id="CROSS_SECTIONAL_TOTAL_RETURN_STD_Z",
    training_factor_ids=FACTORS,
)
REBOUND = INSTALLED_HETEROGENEOUS_ALPHA_STRATEGY.component("G6_R0_FAST_REBOUND")
STRATEGY = "RESEARCH_" + "0" * 31 + "1"
CASES = {
    "study": (STUDY, STUDY, None),
    "installed-component": (REBOUND, None, None),
    "study-without-its-recipe": (STUDY, None, "heterogeneous_component_absent"),
    "another-components-recipe": (REBOUND, STUDY, "lifecycle_recipe_or_axis_mismatch"),
}


def _evidence(component, carried) -> LifecycleScoreEvidence:
    return LifecycleScoreEvidence(
        component_id=component.component_id,
        task_id=UUID(int=1),
        program_hash=fixture_digest("lifecycle program"),
        receipt_hash=fixture_digest("lifecycle receipt"),
        component_recipe_hash=(carried or component).recipe_hash,
        lifecycle_hash=AlphaModelLifecycleRecipe.from_component(carried or component).content_hash,
        formation_sessions=(date(2024, 1, 2), date(2024, 1, 3)),
        scores_hash=fixture_digest("lifecycle scores"),
        component_recipe=carried,
    )


@pytest.mark.proves("portfolio_strategy_lab.a_book_drafted_from_a_study_holds_its_own_model")
@pytest.mark.parametrize(("component", "carried", "refusal"), CASES.values(), ids=CASES)
def test_a_study_drafts_a_one_component_book_on_its_own_model(component, carried, refusal):
    """A study's evidence carries its own recipe and drafts one book sized as the rebound
    book, packaged with the study's recipe, its controls read by its id; installed evidence
    drafts none."""
    if refusal is not None:
        with pytest.raises(ValueError, match=refusal):
            _evidence(component, carried)
        return
    book = study_book(STRATEGY, (_evidence(component, carried),))
    if carried is None:
        assert book is None
        return
    assert book is not None
    assert (book.strategy_id, book.recipe_hash) == (
        STRATEGY,
        REBOUND_RETURN_BOOK_RECIPE.recipe_hash,
    )
    controls = research_book_controls(STRATEGY)
    assert controls is not None
    assert (controls.top_k, controls.exit_rank, controls.aggregate_name_cap) == (
        book.top_k,
        book.exit_rank,
        book.aggregate_name_cap,
    )
    package = frozen_book_package(
        recipe=book, evidence_identity_hash=fixture_digest("authority"), study=STUDY
    )
    (entry,) = package.component_plan
    assert package.strategy_id == STRATEGY
    assert (entry.component_id, entry.recipe_hash, entry.target_recipe, entry.objective) == (
        STUDY.component_id,
        STUDY.research_recipe_hash,
        STUDY.target_recipe,
        STUDY.objective,
    )
