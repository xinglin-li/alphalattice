"""The Sector runs an append-only successor must keep, read from values or a snapshot's record."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from alphalattice.capabilities.quant.sector_history import SectorHistory, SectorReclassification
from alphalattice.investment.alpha_research.inputs.frozen_price_volume import prefix_sectors

TEST_SOURCE = "src/alphalattice/investment/alpha_research/inputs/frozen_price_volume.py"
SESSIONS = tuple(date(2026, 1, 5) + timedelta(days=day) for day in range(6))


def _history(*moves: SectorReclassification) -> SectorHistory:
    current = {"a": "Energy", "b": "Utilities"}
    for move in moves:
        current[move.listing_id] = move.sector
    return SectorHistory(current_revision="r", current=current, reclassifications=moves)


@pytest.mark.proves("alpha_research.prefix_sectors_read_from_the_record")
def test_prefix_sectors_compare_only_the_shared_sessions_with_their_reclassifications():
    """requirement: an append-only successor's Sector runs are compared over the predecessor's
    sessions alone, its reclassifications included."""
    plain = {"a": "Energy", "b": "Utilities"}
    later = _history(SectorReclassification("a", SESSIONS[4], "Energy", "Materials"))
    earlier = _history(SectorReclassification("a", SESSIONS[1], "Energy", "Materials"))
    assert prefix_sectors(plain, SESSIONS, 4) == ((slice(0, 4), plain),)
    # A move on the fifth session is past a four-session predecessor: the append keeps it.
    assert prefix_sectors(later, SESSIONS, 4) == prefix_sectors(plain, SESSIONS, 4)
    assert prefix_sectors(later, SESSIONS, 5) != prefix_sectors(plain, SESSIONS, 5)
    # A move inside the shared sessions changes the past.
    assert prefix_sectors(earlier, SESSIONS, 4) != prefix_sectors(plain, SESSIONS, 4)
