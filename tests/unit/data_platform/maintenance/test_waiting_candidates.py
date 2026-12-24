"""What a listing left out of the day for want of a bar is set aside under."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.control.data_platform.maintenance.waiting_candidates import waiting_receipt
from alphalattice.foundation.feature_engine.inputs.contracts import ListingQuarantine
from alphalattice.foundation.feature_engine.inputs.gateway import QuarantineContinuationRefusal

TEST_SOURCE = "src/alphalattice/control/data_platform/maintenance/waiting_candidates.py"


def _receipts(reason: str, *, decided: bool) -> tuple[str, str, str]:
    """A quarantine's receipt, the one its listing waits under once its owner declines it for
    `reason`, and the one a listing set aside for the first time waits under."""
    held = ListingQuarantine.create(
        listing_id="listing-000",
        reason_codes=("UNEXPLAINED_RAW_MOVE",),
        evidence_hash=canonical_hash("first"),
        execution_receipt_hash=canonical_hash("receipt"),
        recheck_after_at=datetime(2026, 8, 3, 15, tzinfo=UTC),
        agent_proposal_hash=canonical_hash("proposal") if decided else None,
    )
    refused = QuarantineContinuationRefusal(held.listing_id, held.quarantine_hash, (reason,))
    today = canonical_hash("today")
    waits = waiting_receipt(held, refused, today)
    return held.execution_receipt_hash, waits, waiting_receipt(None, None, today)


@pytest.mark.proves("data_platform.a_declined_quarantine_decision_is_not_cited_again")
@pytest.mark.parametrize(
    "reason",
    [
        "ORIGINAL_DECISION_UNAVAILABLE",
        "ORIGINAL_DECISION_NOT_EXECUTED",
        "ORIGINAL_OPTION_NOT_CONTINUABLE",
        "WORKSPACE_PROFILE_CHANGED",
        "POLICY_CHANGED",
        "QUARANTINE_NOT_DUE",
        "LISTING_IDENTITY_CHANGED",
        "HISTORY_RANGE_START_CHANGED",
        "PROVIDER_CORRECTION_OBSERVED",
    ],
    ids=str.lower,
)
def test_a_decision_its_owner_does_not_carry_on_is_not_cited_again(reason) -> None:
    """Its listing waits as one set aside for the first time does: for want of a bar alone."""
    held, waits, first = _receipts(reason, decided=True)
    assert waits == first != held


@pytest.mark.proves("data_platform.a_declined_quarantine_decision_is_not_cited_again")
def test_a_rule_of_the_host_which_no_decision_made_keeps_its_receipt() -> None:
    """Its owner holds no decision to carry on, and says so; any other reason names one."""
    held, waits, _ = _receipts("ORIGINAL_DECISION_UNAVAILABLE", decided=False)
    assert waits == held
    held, waits, first = _receipts("POLICY_CHANGED", decided=False)
    assert waits == first != held
