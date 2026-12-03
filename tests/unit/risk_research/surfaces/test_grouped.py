"""A replay's factor store holds its surfaces and admits them in groups of bounded rows."""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

import numpy as np
import pytest

from alphalattice.investment.risk_research.surfaces.decomposition import (
    INSTALLED_RISK_DECOMPOSITION_RECIPE,
    FactorIdiosyncraticRiskSurface,
)
from alphalattice.investment.risk_research.surfaces.grouped import GroupedFactorSurfaces

TEST_SOURCE = "src/alphalattice/investment/risk_research/surfaces/grouped.py"
NAMES, FACTORS = 4, 2  # each surface holds 4 + 8 + 4 = 16 native rows


def _surface(
    day: int, names: int = NAMES, factors: int = FACTORS
) -> FactorIdiosyncraticRiskSurface:
    rng = np.random.default_rng(day)
    exposures = np.zeros((names, factors), dtype=np.float64)
    exposures[np.arange(names), np.arange(names) % factors] = 1.0
    root = rng.normal(size=(factors, factors))
    return FactorIdiosyncraticRiskSurface.create(
        recipe=INSTALLED_RISK_DECOMPOSITION_RECIPE,
        formation_session=date(2024, 1, 2) + timedelta(days=day),
        ordered_listing_ids=tuple(f"L{index}" for index in range(names)),
        ordered_factor_ids=tuple(f"factor_{index}" for index in range(factors)),
        exposures=exposures,
        factor_covariance=root @ root.T * 0.0004,
        idiosyncratic_variance=rng.uniform(1e-4, 9e-4, names),
        conditional_volatility=rng.uniform(0.01, 0.04, names),
        producer_identity=f"PRODUCER_{day}",
    )


@pytest.mark.proves("risk_research.a_replay_admits_its_factor_surfaces_in_bounded_groups")
def test_a_replay_holds_its_surfaces_and_admits_them_in_groups_of_bounded_rows() -> None:
    """Held surfaces are admitted as one group before the next would pass the bound, one past it
    alone at once, the rest at admit_held, in production order; a held surface reads from memory."""
    groups: list[list[str]] = []
    catalog = SimpleNamespace(
        read=lambda _: None,
        admit_all=lambda held: groups.append([s.producer_identity for s in held]),
        admit=lambda alone: groups.append([alone.producer_identity]) or alone,
    )
    store = GroupedFactorSurfaces(catalog, rows=40)
    wide = _surface(5, names=8, factors=4)  # 8 + 32 + 16 = 56 native rows, past the bound
    surfaces = [_surface(day) for day in range(5)] + [wide, _surface(6)]
    returned = [store.admit(surface) for surface in surfaces[:2]]
    held_before_the_bound = list(groups)
    read_from_memory = store.read("PRODUCER_1")
    for surface in surfaces[2:6]:
        store.admit(surface)
    admitted_with_the_wide_one = len(groups)  # the wide one went at once, not with the next
    store.admit(surfaces[6])
    store.admit_held()
    store.admit_held()
    assert returned == surfaces[:2] and held_before_the_bound == []
    assert read_from_memory is surfaces[1] and admitted_with_the_wide_one == 4
    assert groups == [
        ["PRODUCER_0", "PRODUCER_1"],
        ["PRODUCER_2", "PRODUCER_3"],
        ["PRODUCER_4"],
        ["PRODUCER_5"],
        ["PRODUCER_6"],
    ]
