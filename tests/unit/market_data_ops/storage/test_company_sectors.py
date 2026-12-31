"""The sectors said by one moment, read for a list's companies by session."""

from __future__ import annotations

from datetime import UTC, date, datetime

import numpy as np
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.quant.sector_history import SectorReclassification
from alphalattice.foundation.market_data_ops.storage import sector_readings
from alphalattice.foundation.market_data_ops.storage.company_sectors import (
    NOT_KEPT,
    SectorsAt,
    told,
)

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/storage/company_sectors.py"
MOVED = date(2026, 5, 4)


@pytest.mark.proves("market_data_ops.a_companys_sector_is_the_one_said_by_then")
def test_a_day_reads_the_sector_in_force_and_refuses_one_that_was_not_kept() -> None:
    """A company is read before its change as it was; one nothing was said of has no sector; one
    whose earlier sector no release kept is refused by its name, unless it was not asked for."""
    change = SectorReclassification("a", MOVED, "Health", "Energy")
    said = SectorsAt({"a": "Energy", "b": "Health", "d": ""}, [change], frozenset("d"))
    ((_, before), (_, since)) = said.history("abc").slices((date(2026, 5, 1), MOVED))
    assert dict(before) == {"a": "Health", "b": "Health"}
    assert dict(since) == {"a": "Energy", "b": "Health"}
    with pytest.raises(DataError) as refused:
        said.history("abcd")
    assert refused.value.failure.code == NOT_KEPT


@pytest.mark.proves("market_data_ops.a_companys_sector_is_the_one_said_by_then")
def test_an_answer_a_list_took_is_named_by_all_it_is_found_by() -> None:
    """Its event gives back the source, the session and both moments to the microsecond, and a
    moment with no zone is UTC."""
    at = datetime(2026, 5, 1, 20, 30, 15, 123_457)
    named = sector_readings.Named("fixture", MOVED, sector_readings.us(at), 7)
    text = sector_readings.written({"a": named})
    assert text == '{"a":["fixture","2026-05-04",1777667415123457,7]}'
    assert sector_readings.moment(named.told_us) == at.replace(tzinfo=UTC)


@pytest.mark.proves("market_data_ops.a_companys_sector_is_the_one_said_by_then")
def test_a_sector_the_source_does_not_know_reads_as_none() -> None:
    """The columns of a query mark what is missing apart from its value; the row says None, and a
    session is a day, with no hour."""
    rows = {
        "listing_id": np.array(["a", "b"], object),
        "sector": np.ma.array(["Energy", "?"], mask=[False, True], dtype=object),
        "valid_from": np.array(["2026-05-04", "1970-01-01"], "datetime64[us]"),
    }
    assert told(rows) == [
        {"listing_id": "a", "sector": "Energy", "valid_from": MOVED},
        {"listing_id": "b", "sector": None, "valid_from": date(1970, 1, 1)},
    ]
