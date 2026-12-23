"""A set-aside listing waits under its first decision while its source has no bar."""

from __future__ import annotations

import json
from datetime import date, timedelta

import pytest

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.foundation.feature_engine.inputs.gateway import (
    FeatureInputGateway,
    ListingQualityEvidence,
    QuarantineContinuation,
    QuarantineContinuationRefusal,
)
from tests.feature_input_gateway.gateway_support import (
    DAY_ONE,
    DAY_TWO,
    NOW,
    _anomaly_evidence,
    _quarantine_decision,
)

TEST_SOURCE = "src/alphalattice/foundation/feature_engine/inputs/gateway.py"


def _ended_evidence(
    code: str = "data.maintenance_stale_payload", *, through: date = date(2026, 7, 31)
):
    """What the coordinator records for a listing whose source has no bar for the session."""
    return ListingQualityEvidence(
        listing_id="listing-000",
        provider="fixture",
        range_start=DAY_ONE[0][0],
        range_end=through,
        evidence_hash=canonical_hash([code, through]),
        failure_code=code,
        reason_codes=(code.upper().replace(".", "_"),),
        retry_exhausted=True,
    )


@pytest.mark.proves("feature_engine.a_set_aside_listing_without_bars_stays_set_aside")
@pytest.mark.parametrize("original", ["ended", "unexplained_move"])
@pytest.mark.parametrize(
    "code", ["data.maintenance_stale_payload", "data.empty_payload", "data.provider_fetch_failed"]
)
def test_a_set_aside_listing_whose_bars_have_not_come_back_stays_set_aside(original, code) -> None:
    """No second decision while its source has no bar; it is judged again once one comes."""
    gateway = FeatureInputGateway()
    first = _ended_evidence() if original == "ended" else _anomaly_evidence(closes=DAY_ONE)
    case, execution, standing = _quarantine_decision(
        gateway, first, option_id="recoverable_quarantine"
    )

    def judge(quarantine, current, day):
        return gateway.continue_quarantine(
            quarantine=quarantine,
            original_case=case,
            original_option_id="recoverable_quarantine",
            original_execution_policy_hash=gateway.policy.policy_hash,
            original_execution=execution,
            current=current,
            observed_at=NOW + timedelta(days=day),
        )

    second = judge(standing, _ended_evidence(code, through=date(2026, 8, 3)), 1)
    assert isinstance(second, QuarantineContinuation), second
    assert second.rule == "recoverable_quarantine.source_still_without_bars.v1"
    assert second.quarantine.execution_receipt_hash == standing.execution_receipt_hash
    document = json.dumps(second.document(), sort_keys=True)
    assert QuarantineContinuation.read_document(document) == second
    # Its source may stop answering in another way on the next day; the listing still waits.
    third = judge(second.quarantine, _ended_evidence(through=date(2026, 8, 4)), 2)
    assert isinstance(third, QuarantineContinuation)
    # Bars again: a clean history is admitted, never continued; the move first judged stands as
    # decided; and a history that fails otherwise is a new question.
    clean = _anomaly_evidence(closes=DAY_TWO, actions=frozenset({date(2026, 7, 31)}))
    assert "EVIDENCE_ADMITTED" in judge(third.quarantine, clean, 3).reasons
    moved = judge(third.quarantine, _anomaly_evidence(closes=DAY_TWO), 3)
    assert isinstance(moved, QuarantineContinuation) == (original == "unexplained_move")
    corrupted = _ended_evidence("data.sanitizer.corrupted_payload")
    assert isinstance(judge(standing, corrupted, 1), QuarantineContinuationRefusal)
