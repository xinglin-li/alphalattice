"""Tests for how a judgement of a company's prices becomes a row of the lake's table."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pyarrow as pa
import pytest

from alphalattice.foundation.market_data_ops.storage import listing_quality
from alphalattice.foundation.market_data_ops.storage.world import world_listing

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/storage/listing_quality.py"


@pytest.mark.proves("market_data_ops.a_judgement_names_its_company_and_its_hour")
def test_a_judgement_is_laid_down_by_the_lakes_id_and_in_utc() -> None:
    """Its columns are taken by name, in whatever order they come, and its time, which names no
    zone, is UTC."""
    judged = pa.table(
        {
            "summary": ["TOO_FEW; A_GAP"],
            "observed_at": pa.array([datetime(2026, 7, 31, 23, 30)], pa.timestamp("us")),
            "listing_id": ["listing-msft"],
            "judgement": [listing_quality.INELIGIBLE],
        }
    )

    rows = listing_quality.rows_of("workspace-a", judged)

    assert rows.to_pydict() == {
        "workspace_id": ["workspace-a"],
        "listing_id": [world_listing("listing-msft")],
        "judgement": ["QUALITY_INELIGIBLE"],
        "summary": ["TOO_FEW; A_GAP"],
        "observed_at": [datetime(2026, 7, 31, 23, 30, tzinfo=UTC)],
    }


@pytest.mark.proves("market_data_ops.a_judgement_names_its_company_and_its_hour")
def test_what_the_checks_say_last_is_later_than_what_stands_whatever_their_clock() -> None:
    """One step refuses a company and takes it in again by one clock: the lake keeps the later of
    two judgements, so the second is told a microsecond after the first. A company's own hour
    stays where it is later already, or where nothing stands."""
    noon = datetime(2026, 7, 31, 12, tzinfo=UTC)
    names = ["the-same", "an-earlier", "a-later", "none"]
    hours = [noon, noon - timedelta(hours=1), noon + timedelta(hours=1), noon]
    judged = pa.table(
        {
            "listing_id": names,
            "judgement": [listing_quality.READY] * 4,
            "summary": [listing_quality.VALIDATED] * 4,
            "observed_at": pa.array([one.replace(tzinfo=None) for one in hours]),
        }
    )
    rows = listing_quality.rows_of("workspace-a", judged)
    standing = pa.table(
        {"listing_id": [world_listing(one) for one in names[:3]], "stands": [noon] * 3}
    )

    told = listing_quality.later_than(rows, standing)

    after = dict(zip(told["listing_id"].to_pylist(), told["observed_at"].to_pylist(), strict=True))
    just = noon + timedelta(microseconds=1)
    assert [after[world_listing(one)] for one in names] == [just, just, hours[2], noon]
    assert told.schema == rows.schema
