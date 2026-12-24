"""A recheck's candidates whose source still has no bar wait outside, and the day goes on.

A listing set aside outside the active membership is asked again each day with the members. One
its source still has no bar of says nothing new: it raises no question and stops no member's
update. The maintenance coordinator takes it out of the day's working membership before the
quality governance judges the rest; it is asked again on the next session's update.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from alphalattice.capabilities.data.calendar import next_us_session_day_start
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.foundation.feature_engine.contracts import TemporalKnowledgeBoundary
from alphalattice.foundation.feature_engine.inputs.contracts import ListingQuarantine
from alphalattice.foundation.feature_engine.inputs.gateway import (
    WITHOUT_BARS_CODES,
    FeatureInputAdmission,
    FeatureInputAssessment,
    FeatureInputGatewayResult,
    QuarantineContinuation,
    QuarantineContinuationRefusal,
)
from alphalattice.foundation.market_data_ops.storage.duckdb import (
    CurrentUniverseMaintenanceListing,
)

from .contracts import WorkspaceMaintenanceRequest


def leave_out_waiting_candidates(
    coordinator: Any,
    request: WorkspaceMaintenanceRequest,
    maintenance_id: str,
    observed_at: datetime,
) -> bool:
    """Bind the day's membership without the recheck's candidates that have no bar yet.

    Only a candidate of the request's own recheck leaves, never an active member. What is left
    is the active membership itself, or that and the candidates whose bars came back. Each one
    left out stays set aside under the decision that set it aside, over this session's failed
    observation of it. Answers whether the membership changed, so the cycle runs again over it.
    """
    scope = request.candidate_recheck
    if scope is None or coordinator.feature_input is None:
        return False
    market, working = coordinator.market_data, coordinator.manifest
    active = market.load_universe_manifest_revision(request.membership_revision)
    candidates = set(scope.listing_ids) - {item.listing_id for item in active.listings}
    waiting = {
        row.listing_id: row
        for row in market.current_universe_maintenance_listings(maintenance_id)
        if row.listing_id in candidates and row.failure_code in WITHOUT_BARS_CODES
    }
    kept = tuple(
        sorted(item.listing_id for item in working.listings if item.listing_id not in waiting)
    )
    if not waiting or len(kept) == len(working.listings):
        return False
    reduced = (
        active
        if set(kept) == {item.listing_id for item in active.listings}
        else coordinator._sector_reduced_manifest(working, kept)
    )
    session = request.target_market_session
    boundary = TemporalKnowledgeBoundary(
        market_as_of_session=session,
        knowledge_cutoff_at=request.knowledge_cutoff_at or observed_at,
        materialized_at=observed_at,
        universe_source_observed_at=datetime.combine(
            working.profile.manifest_as_of, datetime.min.time(), tzinfo=UTC
        ),
        sector_source_observed_at=observed_at,
        universe_point_in_time_qualified=False,
        sector_point_in_time_qualified=False,
    )
    quarantines = _still_set_aside(coordinator, waiting, request, observed_at)
    admission = FeatureInputAdmission.create(
        candidate_manifest_revision=working.revision_sha256,
        admitted_listing_ids=kept,
        quarantines=quarantines,
        quality_policy_hash=coordinator.feature_input.gateway.policy.policy_hash,
        temporal_boundary=boundary,
        # Declared preparation, as a Sector exclusion's: it admits no Feature and no entry.
        evidence_scope="SECTOR_ONLY",
    )
    coordinator.mutation_gate.run(
        coordinator.panel_state.record_feature_input_gateway_result,
        candidate_manifest=working,
        result=FeatureInputGatewayResult(
            FeatureInputAssessment.QUARANTINED,
            (),
            admission=admission,
            research_manifest=reduced,
            quarantines=quarantines,
        ),
        temporal_boundary=boundary,
        observed_at=observed_at,
    )
    coordinator._bind_manifest(
        reduced,
        observed_at=observed_at,
        effective_session=session,
        # The one authority for a dated exclusion that is no nominal exit.
        authority="sector_partial_exclusion",
        reference_hash=admission.admission_hash,
    )
    return True


def _still_set_aside(
    coordinator: Any,
    waiting: Mapping[str, CurrentUniverseMaintenanceListing],
    request: WorkspaceMaintenanceRequest,
    observed_at: datetime,
) -> tuple[ListingQuarantine, ...]:
    """Each waiting listing's quarantine, carried on over this session's failed observation.

    The governance that owns a standing quarantine judges it over that observation and records
    what it carries on, under the first decision's receipt. Any other is dated again under the
    receipt `waiting_receipt` names.
    """
    market, panel, working = coordinator.market_data, coordinator.panel_state, coordinator.manifest
    standing = {
        item.listing_id: item
        for item in panel.active_listing_quarantines(
            working.revision_sha256, include_profile_history=True
        )
    }
    sessions = market.raw_bar_sessions_by_listing(
        tuple(sorted(waiting)), through=request.target_market_session
    )
    quarantines = []
    for listing_id, row in sorted(waiting.items()):
        evidence = coordinator.failed_listing_evidence(
            listing_id, row.failure_code, request, since=next(iter(sessions[listing_id]), None)
        )
        held = standing.get(listing_id)
        judged = held and coordinator.feature_input.judge_standing_quarantine(
            candidate_manifest=working, quarantine=held, current=evidence, observed_at=observed_at
        )
        if isinstance(judged, QuarantineContinuation):
            coordinator.mutation_gate.run(
                panel.record_quarantine_continuation,
                candidate_manifest_revision=working.revision_sha256,
                continuation=judged,
                observed_at=observed_at,
                effective_session=request.target_market_session,
            )
            quarantines.append(judged.quarantine)
            continue
        quarantines.append(
            ListingQuarantine.create(
                listing_id=listing_id,
                reason_codes=("BASE_MARKET_OBSERVATION_UNAVAILABLE",),
                evidence_hash=evidence.evidence_hash,
                execution_receipt_hash=waiting_receipt(held, judged, evidence.evidence_hash),
                recheck_after_at=next_us_session_day_start(observed_at),
            )
        )
    return tuple(quarantines)


def waiting_receipt(
    held: ListingQuarantine | None,
    refused: QuarantineContinuationRefusal | None,
    evidence_hash: str,
) -> str:
    """The receipt a listing left out for want of a bar waits under.

    An exclusion by a rule of the Host (a Sector's), which no decision made, keeps its receipt. A
    decision its owner declines to carry on is not cited again: its listing waits, as one set
    aside for the first time does, under the Host's own rule for a missing bar.
    """
    no_decision = refused is not None and refused.reasons == ("ORIGINAL_DECISION_UNAVAILABLE",)
    receipt: str = (
        held.execution_receipt_hash
        if held is not None and held.agent_proposal_hash is None and no_decision
        else canonical_hash(["host-policy", "recoverable-missing-bars", evidence_hash])
    )
    return receipt
