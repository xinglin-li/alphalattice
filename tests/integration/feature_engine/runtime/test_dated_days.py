"""How the names of a dated list's early days are ranked.

integration: a day is made by the reader of the filings' prices over the exchange's own calendar.
"""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

from alphalattice.foundation.feature_engine.runtime.dated_days import DatedMarket
from alphalattice.foundation.feature_engine.runtime.file_lists import NamedList

TEST_SOURCE = "src/alphalattice/foundation/feature_engine/runtime/dated_days.py"

DAY = date(2021, 1, 5)
NAMES = tuple(f"n{at:02}" for at in range(10))
HALVES = {name: "Energy" if at < 5 else "Utilities" for at, name in enumerate(NAMES)}


def market() -> DatedMarket:
    """Ten names whose one factor rises with their number."""
    bars = pa.table({"session_date": [date(2021, 1, 4), DAY], "close": [1.0, 1.0]})
    listed: Any = SimpleNamespace(members={DAY: NAMES})
    raw: Any = SimpleNamespace(bars=dict.fromkeys(NAMES, bars), actions={})
    catalog: Any = SimpleNamespace(
        factor_ids=("size",),
        binding=SimpleNamespace(catalog_hash="", formula_implementation_hash=""),
    )
    made = {name: pd.DataFrame({"size": [float(at)]}, [DAY]) for at, name in enumerate(NAMES)}
    called = {name: name.upper() for name in NAMES}
    now = 1_700_000_000_000_000
    return DatedMarket(listed, raw, (bars, ()), catalog, "raw", now, {}, called, made)


@pytest.mark.proves("feature_engine.a_part_of_a_dated_list_is_ranked_as_entered")
@pytest.mark.parametrize(
    ("across", "tops"),
    [
        pytest.param(None, 0, id="the-whole-list-has-none"),
        pytest.param(False, 2, id="inside-each-industry"),
        pytest.param(True, 1, id="across-the-part"),
    ],
)
def test_a_part_of_a_dated_list_is_ranked_as_its_entry_says(across: bool | None, tops: int) -> None:
    """Inside two industries of five there are two first names, and across them one."""
    on = None if across is None else NamedList({DAY: NAMES}, {}, across=across)

    (day,) = market().days((DAY,), on, None if on is None else {DAY: HALVES})

    ranks = day.table.ranks[:, 0]
    assert np.isfinite(ranks).all() == (tops > 0)
    assert np.count_nonzero(ranks == np.nanmax(ranks, initial=0.0)) == tops
    assert day.table.sectors == ((None,) * 10 if on is None else tuple(HALVES.values()))
