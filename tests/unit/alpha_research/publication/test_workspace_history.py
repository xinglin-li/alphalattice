"""Which frozen block a window of the kept observation history may name."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer.array_uses import LET_GO
from alphalattice.investment.alpha_research.publication.workspace_history import (
    HISTORY_PART_SESSIONS,
    block_naming,
    blocks_of,
)

TEST_SOURCE = "src/alphalattice/investment/alpha_research/publication/workspace_history.py"
SESSIONS = tuple(date(2026, 1, 1) + timedelta(days=day) for day in range(60))
WINDOW = SESSIONS[21:42]


@pytest.mark.proves("alpha_research.a_block_is_offered_for_its_own_sessions")
def test_a_block_is_offered_only_for_exactly_its_own_sessions():
    """requirement: a snapshot offers its block of the window's sessions, once, wherever its own
    history begins; a window that lies across two blocks, or past the last whole one, has none."""
    assert HISTORY_PART_SESSIONS == 21
    whole = (SESSIONS, ("one", "two", "three"))
    assert list(blocks_of([whole, whole, (WINDOW, ("alone",))], WINDOW)) == ["two", "alone"]
    assert not list(blocks_of([(SESSIONS[1:], ("one", "two", "three"))], WINDOW))
    assert not list(blocks_of([(SESSIONS[:40], ("one", "two"))], WINDOW))
    assert not list(blocks_of([(SESSIONS[:21], ("one",))], WINDOW))


@pytest.mark.proves("alpha_research.a_block_is_named_only_for_the_same_bits")
def test_a_block_is_named_only_where_every_column_it_holds_has_the_same_bits():
    """requirement: the first block equal to the bit is named with the columns it lacks; a zero of
    another sign, another shape, a block let go and one of nothing shared are passed over."""
    prices, factor = np.array([[1.0, 0.0]]), np.array([[np.nan, 3.0]])
    columns = {"formula::x": factor, "observations::x": factor, "ohlcv::open": prices}
    columns |= {"raw_simple": prices}
    blocks = {
        "signed": {"open": np.array([[1.0, -0.0]]), "formula::x": factor},
        "shaped": {"open": prices, "formula::x": factor[0]},
        "strange": {"market_context_values": prices},
        "same": {"open": prices.copy(), "formula::x": factor.copy(), "sector_trend_values": prices},
        "fewer": {"open": prices},
    }

    def read(name):
        if name == "gone":
            raise DataError("let go", code=LET_GO)
        return blocks[name]

    assert block_naming(["gone", *blocks], read, columns) == ("same", ("raw_simple",))
    lacks = ("formula::x", "observations::x", "raw_simple")
    assert block_naming(["fewer"], read, columns) == ("fewer", lacks)
    assert block_naming(["gone", "signed", "shaped", "strange"], read, columns) is None
    with pytest.raises(KeyError):  # any other failure to read a block is not passed over
        block_naming(["absent"], read, columns)
