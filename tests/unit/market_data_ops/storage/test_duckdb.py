"""The failure rows the market store writes as one relation, as writes one at a time leave them."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from alphalattice.foundation.market_data_ops.sources.contracts import FailureEvidence
from alphalattice.foundation.market_data_ops.storage.duckdb import failure_writes

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/storage/duckdb.py"
NOW = datetime(2026, 8, 3, 22, tzinfo=UTC)
START, END = date(2026, 7, 27), date(2026, 7, 30)


@pytest.mark.proves("market_data_ops.failures_record_once_and_review_by_the_last")
def test_failures_write_each_attempt_once_and_review_each_listing_by_its_last() -> None:
    def failed(listing: str, code: str, seconds: int = 0) -> FailureEvidence:
        return FailureEvidence(listing, "us", code, START, END, NOW + timedelta(seconds=seconds))

    first, other, later = (
        failed("a", "data.first"),
        failed("b", "data.only"),
        failed("a", "data.later", 1),
    )
    attempts, reviews = failure_writes([first, other, later, first])
    assert [row[1:3] for row in attempts] == [
        ("a", "data.first"),
        ("b", "data.only"),
        ("a", "data.later"),
    ]
    assert len({row[0] for row in attempts}) == 3  # the repeat is the same attempt
    assert reviews == [
        ("a", "data.first", NOW.replace(tzinfo=None)),
        ("b", "data.only", NOW.replace(tzinfo=None)),
    ]
    assert failure_writes([]) == ([], [])
