"""Tests for how a workspace's own record becomes a row of the lake's tables."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

import pyarrow as pa
import pytest

from alphalattice.foundation.market_data_ops.storage import own_record_rows
from alphalattice.foundation.market_data_ops.storage.listing_ids import asked_listing, world_listing

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/storage/own_record_rows.py"


@pytest.mark.proves("market_data_ops.an_own_record_is_laid_down_as_it_was_written")
@pytest.mark.parametrize("asked", [False, True], ids=["of-a-list", "asked-about"])
def test_a_record_names_its_company_by_where_its_prices_are_kept(asked: bool) -> None:
    """A company a question named has prices of its own beside those of the lists, so a record of
    the one is none of the other's; its hour, which names no zone, is UTC."""
    kept = own_record_rows.old_schema(own_record_rows.REFERENCE)
    row = dict.fromkeys(kept.names, "said") | {
        "listing_id": "listing-spy",
        "latest_session": None,
        "updated_at": datetime(2026, 7, 31, 23, 30),
    }
    rows = own_record_rows.worded(
        "w1", own_record_rows.REFERENCE, pa.Table.from_pylist([row], kept), asked=asked
    )
    (told,) = rows.to_pylist()
    place, known = (asked_listing, "asked/") if asked else (world_listing, "")
    assert told["listing_id"] == place("listing-spy")
    assert told["known_as"] == f"{known}listing-spy"
    assert told["observed_at"] == datetime(2026, 7, 31, 23, 30, tzinfo=UTC)


@pytest.mark.proves("market_data_ops.an_own_record_is_laid_down_as_it_was_written")
def test_two_receipts_of_one_moment_each_get_a_moment() -> None:
    """An update that reads a series twice, the last days and then the whole history, says both at
    its own moment: the second comes a microsecond later, one the lake holds keeps the moment it
    has there, and another company's stands where it was."""
    at, kept = datetime(2026, 7, 31, 23), own_record_rows.old_schema(own_record_rows.SERIES)
    values = {"timestamp[us]": at, "date32[day]": date(2026, 7, 31), "int64": 1, "bool": True}

    def receipt(name: str, listing: str = "aapl") -> dict[str, Any]:
        row = {field.name: values.get(str(field.type), "said") for field in kept}
        return row | {"receipt_hash": name, "listing_id": listing}

    given = [receipt("held"), receipt("whole"), receipt("again"), receipt("other", "msft")]
    rows = own_record_rows.worded("w1", own_record_rows.SERIES, pa.Table.from_pylist(given, kept))
    whose = rows.select(["workspace_id", "listing_id", "provider"])
    held = whose.slice(0, 1).append_column("receipt_hash", pa.array(["held"]))
    us = pa.array([int(at.replace(tzinfo=UTC).timestamp() * 1e6)])
    told = own_record_rows.apart(rows, whose, held.append_column("at_us", us))
    assert [one.microsecond for one in told["observed_at"].to_pylist()] == [0, 1, 2, 0]
    assert told.drop(["observed_at"]).equals(rows.drop(["observed_at"]))


@pytest.mark.proves("market_data_ops.an_own_record_is_laid_down_as_it_was_written")
def test_an_earlier_releases_tables_are_read_by_the_columns_they_had() -> None:
    """Those a store of 0.3.2 has, so a column named anew in the lake is still found there."""
    had = {table: set(own_record_rows.old_schema(table).names) for table in own_record_rows.KINDS}
    assert had == HAD


HAD = {
    "quality_measure": {
        "eligible",
        "evaluated_at",
        "expected_sessions",
        "listing_id",
        "maximum_consecutive_gap",
        "missing_ratio",
        "missing_sessions",
        "observed_sessions",
        "onboarding_id",
        "reasons_json",
    },
    "series_revision": {
        "changed_return_sessions_json",
        "changed_value_count",
        "disclosed_json",
        "full_history",
        "listing_id",
        "next_series_hash",
        "observed_at",
        "prior_series_hash",
        "provider",
        "receipt_hash",
        "scope_end",
        "scope_start",
        "session_set_changed",
        "source_receipt_hash",
        "uniform_rescale",
    },
    "price_rebase": {
        "ex_date",
        "first_session",
        "ingestion_id",
        "largest_difference",
        "last_session",
        "listing_id",
        "observed_at",
        "price_factor",
        "provider",
        "receipt_hash",
        "volume_factor",
    },
    "reference_reading": {
        "action_audit_receipt_hash",
        "latest_session",
        "listing_id",
        "provider",
        "reference_id",
        "revision_hash",
        "symbol",
        "updated_at",
    },
}
