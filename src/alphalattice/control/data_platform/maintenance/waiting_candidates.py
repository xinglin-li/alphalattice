"""A recheck's candidates wait outside when they would stop the day, and the day goes on.

A listing set aside outside the active membership is asked again each day with the members. One
its source still has no bar of says nothing new: it raises no question and stops no member's
update. On a day a member's own refresh failed, every candidate waits: the member can be set
aside only over the active membership, whose Sector evidence is whole. The maintenance
coordinator takes them out of the day's working membership before the quality governance judges
the rest; they are asked again on the next session's update. A failure as wide as the source's own
is nobody's failure: the day waits for its source with its list as it is.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from alphalattice.capabilities.data.market_days import next_day_starts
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
from alphalattice.foundation.market_data_ops.runtime.universe_maintenance import (
    current_universe_maintenance_id,
)
from alphalattice.foundation.market_data_ops.sources.manifest import UniverseManifest
from alphalattice.foundation.market_data_ops.sources.price_integrity import REFUSED_ROW_CODES
from alphalattice.foundation.market_data_ops.storage.duckdb import (
    CurrentUniverseMaintenanceListing,
)
from alphalattice.foundation.market_data_ops.storage.world import market_of
from alphalattice.markets import market as market_named

from .contracts import WorkspaceMaintenanceRequest


def leave_out_waiting_candidates(
    coordinator: Any,
    request: WorkspaceMaintenanceRequest,
    maintenance_id: str,
    observed_at: datetime,
) -> bool:
    """Bind the day's membership without the recheck's candidates that have to wait.

    Those that have no bar yet; all of them when an active member's refresh failed. Only a
    candidate of the request's own rechecks leaves, one its data retry admitted this day
    included, never an active member, and none on a day the quality gateway waits for its source
    (`_source_failed`). What is left is the active membership itself, or that
    and the candidates whose bars came back. Each one left out stays set aside under the decision
    that set it aside, over this session's failed observation of it where there is one. Answers
    whether the membership changed, so the cycle runs again over it.
    """
    rechecks = (request.candidate_recheck, request.candidate_data_recheck)
    if not any(rechecks) or coordinator.feature_input is None:
        return False
    market, working = coordinator.market_data, coordinator.manifest
    active = market.load_universe_manifest_revision(request.membership_revision)
    members = {item.listing_id for item in active.listings}
    rows = {
        row.listing_id: row for row in market.current_universe_maintenance_listings(maintenance_id)
    }
    failed = {
        one: code for one in members & rows.keys() if (code := rows[one].failure_code) is not None
    }
    if _source_failed(coordinator, request, active, failed):
        return False
    waiting = {
        one: rows[one]
        for one in {one for scope in rechecks if scope for one in scope.listing_ids} & rows.keys()
        if one not in members and (failed or rows[one].failure_code in WITHOUT_BARS_CODES)
    }
    kept = tuple(
        sorted(item.listing_id for item in working.listings if item.listing_id not in waiting)
    )
    if not waiting or len(kept) == len(working.listings):
        return False
    reduced = (
        active if set(kept) == members else coordinator._sector_reduced_manifest(working, kept)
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
    quarantines = still_set_aside(coordinator, waiting, request, observed_at)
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
    _carry_progress(coordinator, reduced, request, maintenance_id, observed_at)
    return True


def _source_failed(
    coordinator: Any,
    request: WorkspaceMaintenanceRequest,
    active: UniverseManifest,
    failed: Mapping[str, str],
) -> bool:
    """Whether the members' failures are the source's own, by the gateway's judgement of them over
    the day's list as it stands: a list kept for it is one the governance then waits on.

    Only members speak for the source, and none that is set aside already: a candidate with no bar
    says nothing new, so many of them never hold the members' day.
    """
    market, working = coordinator.market_data, coordinator.manifest
    aside = {
        item.listing_id
        for item in coordinator.panel_state.active_listing_quarantines(
            working.revision_sha256, include_profile_history=True
        )
    }
    judged = tuple(sorted(failed.keys() - aside))
    if not judged:
        return False
    sessions = market.raw_bar_sessions_by_listing(judged, through=request.target_market_session)
    state = coordinator.feature_state
    sector = state.current_sector_state(working) or state.current_sector_state(active)
    known = {} if sector is None else sector.sector_by_listing_id
    listed = [item.listing_id for item in working.listings]
    cohort = coordinator.feature_input.gateway.source_cohort(
        tuple(
            coordinator.failed_listing_evidence(
                one, failed[one], request, since=next(iter(sessions[one]), None)
            )
            for one in judged
        ),
        active_count=len(listed),
        sector_by_listing_id={one: known[one] for one in listed if one in known},
    )
    return cohort is not None


def _carry_progress(
    coordinator: Any,
    reduced: UniverseManifest,
    request: WorkspaceMaintenanceRequest,
    maintenance_id: str,
    observed_at: datetime,
) -> None:
    """The next round over what is left fetches again only what this one could not update."""
    market = coordinator.market_data
    session = request.target_market_session
    following = current_universe_maintenance_id(
        reduced,
        as_of_session=session,
        authorized_full_history_listing_ids=coordinator._granted_full_audits(request),
    )
    coordinator.mutation_gate.run(
        market.admit_current_universe_maintenance,
        reduced,
        maintenance_id=following,
        as_of_session=session,
        observed_at=observed_at,
    )
    coordinator.mutation_gate.run(
        market.seed_current_universe_maintenance_verified_prefix,
        source_maintenance_id=maintenance_id,
        target_maintenance_id=following,
        excluded_listing_ids=(),
        observed_at=observed_at,
    )


def still_set_aside(
    coordinator: Any,
    waiting: Mapping[str, CurrentUniverseMaintenanceListing],
    request: WorkspaceMaintenanceRequest,
    observed_at: datetime,
) -> tuple[ListingQuarantine, ...]:
    """Each waiting listing's quarantine, carried on over this session's failed observation, or as
    it stands where nothing failed.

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
    recheck = next_day_starts(market_named(market_of(working.profile.calendar_id)), observed_at)
    for listing_id, row in sorted(waiting.items()):
        held = standing.get(listing_id)
        # A refused price is judged below, as a member's is: another row takes no old decision on.
        judged_codes = WITHOUT_BARS_CODES | REFUSED_ROW_CODES
        if row.failure_code not in judged_codes and held is not None:
            quarantines.append(
                ListingQuarantine.create(
                    listing_id=listing_id,
                    reason_codes=held.reason_codes,
                    evidence_hash=held.evidence_hash,
                    agent_proposal_hash=held.agent_proposal_hash,
                    execution_receipt_hash=held.execution_receipt_hash,
                    recheck_after_at=recheck,
                )
            )
            continue
        if row.failure_code is None:  # admitted this day, no Sector of it read yet
            quarantines.append(
                ListingQuarantine.create(
                    listing_id=listing_id,
                    reason_codes=("SECTOR_CLASSIFICATION_UNAVAILABLE",),
                    evidence_hash=working.revision_sha256,  # the list it was admitted into
                    execution_receipt_hash=waiting_receipt(None, None, working.revision_sha256),
                    recheck_after_at=recheck,
                )
            )
            continue
        evidence = coordinator.failed_listing_evidence(
            listing_id,
            row.failure_code,
            request,
            since=next(iter(sessions[listing_id]), None),
            document=row.change_document,
        )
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
                recheck_after_at=recheck,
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
