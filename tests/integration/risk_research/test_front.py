"""A day's risk model is one answer, asked for alone or with a whole study's days."""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.quant.sector_history import SectorHistory
from alphalattice.investment.risk_research import front
from alphalattice.investment.risk_research.surfaces import factors
from alphalattice.investment.risk_research.surfaces.decomposition import RiskDecompositionError
from alphalattice.investment.risk_research.surfaces.producer import (
    RiskDecompositionInputs,
    RiskSurfaceProducer,
)

TEST_SOURCE = "src/alphalattice/investment/risk_research/front.py"
SECTORS = {"A": "energy", "B": "technology", "C": "energy", "D": "technology"}


@pytest.mark.proves("risk_research.a_days_model_is_one_answer_for_every_caller")
def test_a_days_model_is_the_same_alone_or_among_a_studys_days(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Three days from one read of the returns equal each day made by the producer from its own
    window, are kept as one snapshot, and are read back where held; a day too early is refused."""
    held: dict[str, Any] = {}
    kept: list[int] = []

    def admit_all(surfaces: list[Any]) -> None:
        kept.append(len(surfaces))
        held.update({surface.producer_identity: surface for surface in surfaces})

    store = SimpleNamespace(read=held.get, admit_all=admit_all)
    monkeypatch.setattr(factors, "catalog_factor_surfaces", lambda: store)
    needed = front.day_model().history_sessions
    sessions = tuple(date(2020, 1, 1) + timedelta(days=index) for index in range(needed + 9))
    returns = np.random.default_rng(3).normal(0.0, 0.01, (len(sessions), len(SECTORS)))
    listings, source = tuple(SECTORS), canonical_hash("returns")
    classes: Any = SimpleNamespace(
        map_hash="map",
        sector_revision="sectors",
        manifest_revision="universe",
        entries=[
            SimpleNamespace(listing_id=k, sector_name=v, sector_key=v) for k, v in SECTORS.items()
        ],
    )
    asked = (returns, listings, classes, source, SectorHistory(source, SECTORS))
    days = (sessions[needed], sessions[needed + 4], sessions[-1] + timedelta(days=1))

    models = front.day_risks(days, sessions, *asked)

    for day in days:
        stop = sum(session < day for session in sessions)
        alone = RiskSurfaceProducer().produce(
            RiskDecompositionInputs(
                formation_session=day,
                history_sessions=sessions[stop - needed : stop],
                ordered_listing_ids=listings,
                open_to_open_log_returns=returns[stop - needed : stop].copy(),
                classification=classes,
                return_surface_hash=source,
            )
        )
        assert models[day].surface.producer_identity == alone.surface.producer_identity
        assert models[day].surface.surface_hash == alone.surface.surface_hash
        assert models[day].attribution.projection_hash == alone.attribution.projection_hash
    assert kept == [3]
    again = front.day_risks(days[:1], sessions, *asked)
    assert again[days[0]].surface is models[days[0]].surface and kept == [3]
    with pytest.raises(RiskDecompositionError, match="producer_input_axis_invalid"):
        front.day_risks((sessions[needed - 1],), sessions, *asked)
