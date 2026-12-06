"""Array firewall tests for factor order, missingness, and sealed isolation."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from math import expm1

import pyarrow as pa
import pytest

from alphalattice.investment.alpha_research.inputs.folds import AlphaArrayBoundaryError
from alphalattice.investment.alpha_research.publication.artifacts import (
    count_scored_development_rows,
)
from alphalattice.investment.alpha_research.targets.canonical import (
    build_canonical_alpha_target_recipe,
    compile_canonical_alpha_target_surface,
)
from alphalattice.investment.alpha_research.targets.execution_outcome import (
    AlphaTargetBoundaryError,
)
from alphalattice.investment.alpha_research.targets.total_return import (
    build_total_return_alpha_target_recipe,
    compile_total_return_alpha_target_surface,
)
from tests._support.identity_fixtures import fixture_digest
from tests.alpha_research.fixtures import FIXTURE_FACTOR_IDS, synthetic_prepared_arrays


def test_fold_contract_rejects_duplicate_factor_authority() -> None:
    fold = synthetic_prepared_arrays().folds[0]
    with pytest.raises(AlphaArrayBoundaryError, match="FACTOR_AUTHORITY"):
        replace(fold, ordered_factor_ids=(*FIXTURE_FACTOR_IDS[:-1], FIXTURE_FACTOR_IDS[0]))


@pytest.mark.proves("alpha_research.development_fold_counts_scored_labels")
def test_development_fold_counts_scored_labels() -> None:
    """Requirement: null and incomplete rows do not count as scored."""
    availability = pa.chunked_array(
        [["SCORED", None], ["FEATURE_INCOMPLETE", "SCORED"]], type=pa.string()
    )
    assert count_scored_development_rows(availability) == 2
    assert count_scored_development_rows(availability.slice(1, 1)) == 0


@pytest.mark.proves("alpha_research.canonical_target_reports_the_first_unavailability")
def test_canonical_target_keeps_the_first_unavailability_reason() -> None:
    """Requirement: the first failed admission condition determines the recorded reason."""
    listings = [f"L{i:02d}" for i in range(12)]
    days = [date(2026, 1, day) for day in range(5, 9)]
    returns = [i / 100 for i in range(len(listings))]
    source = pa.table(
        {
            "formation_session": [day for day in days for _ in listings],
            "holding_end_session": [day + timedelta(days=1) for day in days for _ in listings],
            "listing_id": listings * len(days),
            "fit_target": [None] * len(listings)
            + [float("nan"), *returns[1:]]
            + [0.0] * len(listings)
            + returns,
            "simple_economic_return": list(map(expm1, returns)) * len(days),
        }
    )
    recipe = build_canonical_alpha_target_recipe(
        execution_outcome_recipe_id="NEXT_OPEN_TO_OPEN_ONE_SESSION",
        sector_revision=fixture_digest("sector revision"),
    )
    surface = compile_canonical_alpha_target_surface(
        source_table=source,
        recipe=recipe,
        sector_by_listing_id=dict(zip(listings, ["TECH"] * 6 + ["FIN"] * 6, strict=True)),
    )
    assert surface.dispersion["unavailable_reason"].to_pylist() == [
        "SOURCE_TARGET_MISSING",
        "COVERAGE_BELOW_MINIMUM",
        "RESIDUAL_DISPERSION_ZERO",
        None,
    ]
    assert surface.dispersion["available"].to_pylist() == [False, False, False, True]
    assert surface.targets["fit_target"].null_count == 3 * len(listings)


@pytest.mark.proves("alpha_research.total_return_requires_valid_source_keys")
@pytest.mark.parametrize(
    ("listings", "end_offsets"),
    [
        pytest.param(["A", "A"], [1, 1], id="duplicate-key"),
        pytest.param(["A", "B"], [0, 1], id="non-later-holding-end"),
    ],
)
def test_total_return_target_refuses_unusable_source_keys(
    listings: list[str], end_offsets: list[int]
) -> None:
    """Requirement: invalid source keys cannot reach the target fit."""
    day = date(2026, 1, 5)
    source = pa.table(
        {
            "formation_session": [day, day],
            "holding_end_session": [day + timedelta(days=offset) for offset in end_offsets],
            "listing_id": listings,
            "fit_target": [0.01, 0.02],
            "simple_economic_return": [expm1(0.01), expm1(0.02)],
        }
    )
    recipe = build_total_return_alpha_target_recipe(
        execution_outcome_recipe_id="NEXT_OPEN_TO_OPEN_ONE_SESSION",
    )
    with pytest.raises(AlphaTargetBoundaryError, match="total_return_target_source_duplicated"):
        compile_total_return_alpha_target_surface(source_table=source, recipe=recipe)


@pytest.mark.proves("alpha_research.declared_axis_narrows_its_parent_never_widens_it")
def test_an_axis_outside_the_parent_evidence_is_refused() -> None:
    """A declared axis may narrow the parent's, never widen it."""

    from alphalattice.investment.alpha_research.inputs.folds import _assert_admissible_base_axis

    authorized = ("factor.a", "factor.b", "factor.c")
    _assert_admissible_base_axis(("factor.c", "factor.a"), authorized)

    with pytest.raises(AlphaArrayBoundaryError, match="NOT_AUTHORIZED"):
        _assert_admissible_base_axis(("factor.a", "factor.z"), authorized)
    with pytest.raises(AlphaArrayBoundaryError, match="DUPLICATED"):
        _assert_admissible_base_axis(("factor.a", "factor.a"), authorized)
    with pytest.raises(AlphaArrayBoundaryError, match="EMPTY"):
        _assert_admissible_base_axis((), authorized)
