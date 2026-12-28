"""What the record of a workspace's factor builds says of a day no factor row is held for."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.feature_engine.runtime.past_rows import built_by

TEST_SOURCE = "src/alphalattice/foundation/feature_engine/runtime/past_rows.py"
MONDAY, TUESDAY = date(2026, 8, 3), date(2026, 8, 4)
FIRST, SECOND = 1, 2  # the moments, in microseconds


def _told(*rows: tuple[int, str, str, date]) -> Any:
    """A connection whose record of builds answers these rows, in their order."""
    names = ("known_us", "listing_id", "catalog_hash", "session_date")
    columns = {
        name: np.array(column, dtype="datetime64[us]" if name == "session_date" else None)
        for name, column in zip(names, zip(*rows, strict=True), strict=False)
    } or {name: np.array([], dtype="datetime64[us]") for name in names}
    return SimpleNamespace(execute=lambda *_: SimpleNamespace(fetchnumpy=lambda: columns))


@pytest.mark.proves("feature_engine.a_day_with_no_row_is_known_by_its_builds")
def test_a_day_has_the_rows_its_builds_wrote_by_its_own_moment() -> None:
    connection = _told(
        (FIRST, "A", "base", MONDAY), (SECOND, "A", "base", TUESDAY), (SECOND, "B", "base", TUESDAY)
    )

    built = built_by(
        connection, listing_ids="AB", parts=("base",), known={MONDAY: FIRST, TUESDAY: SECOND}
    )

    assert built == {
        FIRST: {("A", "base"): (MONDAY,)},
        SECOND: {("A", "base"): (TUESDAY,), ("B", "base"): (TUESDAY,)},
    }


@pytest.mark.proves("feature_engine.a_day_with_no_row_is_known_by_its_builds")
@pytest.mark.parametrize(
    "rows",
    [
        pytest.param((), id="no-build"),
        pytest.param(((FIRST, "A", "base", MONDAY),), id="a-part-has-none"),
        pytest.param(
            ((FIRST, "A", "added", TUESDAY), (FIRST, "A", "base", MONDAY)), id="another-days"
        ),
    ],
)
def test_a_day_no_build_is_kept_for_is_refused_by_name(rows) -> None:
    """Each part of the catalog has its own build, so a day needs one of every part."""
    with pytest.raises(DataError, match="2026-08-03") as refused:
        built_by(_told(*rows), listing_ids="A", parts=("base", "added"), known={MONDAY: FIRST})

    assert refused.value.failure.code == "feature.past_row_unavailable"
