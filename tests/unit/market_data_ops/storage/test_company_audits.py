"""An audit's receipt as an event's text says it."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date, datetime

import pytest

from alphalattice.foundation.market_data_ops.storage.company_audits import (
    RECEIPT,
    ActionAuditReceipt,
    as_row,
    from_row,
)

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/storage/company_audits.py"
pytestmark = pytest.mark.proves("market_data_ops.an_audit_reads_back_as_it_was_sealed")
DAY, HOUR = date(2026, 7, 31), datetime(2026, 7, 31, 21, 5, 0, 123457)
FULL = ActionAuditReceipt(
    *("name", "listing-aapl", "fixture", "list", "map", DAY, date(2016, 8, 1), DAY),
    *("bars", "actions", "said", "closes", 0.1 + 0.2, 2, date(2020, 8, 31), "policy", HOUR),
)
BARE = replace(
    FULL,
    provider_adjusted_close_evidence_hash=None,
    max_adjusted_close_difference_bps=None,
    adjusted_close_mismatch_count=None,
    first_adjusted_close_mismatch_session=None,
    diagnostic_policy_hash=None,
)


@pytest.mark.parametrize(
    "receipt", [pytest.param(FULL, id="whole"), pytest.param(BARE, id="with-no-closes-checked")]
)
def test_a_receipt_reads_back_to_the_last_digit(receipt: ActionAuditReceipt) -> None:
    said = json.loads(json.dumps(as_row(receipt)))
    assert len(said) == len(RECEIPT)
    us = 1_785_531_900_123_457
    found = from_row(
        said, provider="fixture", manifest_revision="list", as_of="2026-07-31", observed_us=us
    )
    assert found == receipt


def test_the_same_audit_for_another_list_found_the_same() -> None:
    other = replace(FULL, receipt_hash="other", manifest_revision="another")
    assert other.content() == FULL.content()
    assert other.content() != BARE.content()
