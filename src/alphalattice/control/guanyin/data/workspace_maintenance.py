"""Guanyin G0 projection for ordinary pre-PM workspace maintenance."""

from __future__ import annotations

from alphalattice.capabilities.domain_contracts.project_layout import (
    REFUSAL_WORDS_RESOURCE,
    runtime_json,
)

_DETAILS: dict[str, str] = {
    "workspace_maintenance.data_engineer_diagnosis_deferred": (
        "Listings need a data decision before the update can continue. Open the "
        "data issues, choose a permitted option for each, then continue the Task."
    ),
    "DATA_REMEDIATION_BUSINESS_VALIDATION_FAILED": (
        "A recorded data decision could not be applied and no stable reason was "
        "declared. The decision is kept; continue the Task to apply it again, or "
        "choose another option."
    ),
    "feature_input.resolution_policy_changed": (
        "The data-issue policy changed after this decision was recorded. Reopen "
        "the data issues and choose again under the current catalog."
    ),
    "feature_input.resolution_catalog_changed": (
        "The option catalog changed after this decision was recorded. Reopen the "
        "data issues and choose again under the current catalog."
    ),
    "feature_input.sector_evidence_missing": (
        "Sector evidence for the current membership is missing, so an exclusion "
        "cannot be projected. The next Feature build establishes it."
    ),
    "workspace_maintenance.feature_source_reconciliation_failed": (
        "A source change since the published Panel does not reconcile with the Feature rows "
        "already built from it, so the update stopped before using it. Its cause names the "
        "listing; run the update again once that listing's source is settled."
    ),
    "workspace_maintenance.derived_manifest_evidence_incomplete": (
        "The membership the data decision derived could not inherit its parent's "
        "audit evidence: a listing's evidence is missing, expired or changed since "
        "the audit. Run the update again to re-audit before the membership changes."
    ),
    "data.truth_review_required": runtime_json(REFUSAL_WORDS_RESOURCE)[
        "data.truth_review_required"
    ]["detail"],
    "workspace_maintenance.manifest_update_consent_required": (
        "The index changed its companies: the cause names who joined, who left, the day it "
        "was seen and why it is asked. No position changed. Ask the person once, with both "
        "answers where the plan offers both: use the new list; or use it and let daily "
        "updates take later changes themselves, asking only about an unusual one. A new "
        "ticker alone counts as one left and one joined, so a holding of it exits: say so. "
        "Then plan a data update, confirm it with their words and run it; daily updates wait "
        "until then."
    ),
    "workspace_maintenance.membership_revision_mismatch": (
        "The research membership changed after this update was planned, so it stopped "
        "before using it. Plan the update again: a stock-list change that stopped "
        "part-way is offered to resume as the same Task."
    ),
    "workspace_data_update.membership_changed_review_required": (
        "The data decision changed the research membership, which this update plan "
        "did not declare. The update itself is applied; plan again against the new "
        "membership to publish it."
    ),
    "workspace_maintenance.worker_lost": (
        "A prior maintenance worker disappeared. Its verified artifacts were preserved "
        "and the orphaned cycle was terminalized."
    ),
    "workspace_maintenance.cancelled_at_safe_checkpoint": (
        "The update Task was cancelled at a safe checkpoint. Listing work already "
        "completed is kept for the next plan; plan again to continue."
    ),
    "data.full_history_audit_approval_required": (
        "An earlier release stopped this update because the source changed a stored price or "
        "dividend. Nobody has to answer that: plan the update again and run it, and it reads "
        "those listings' whole history itself."
    ),
    "data.listing_updates_incomplete": (
        "One or more listing refresh units exhausted their bounded attempts."
    ),
    "workspace_maintenance.candidate_recheck_source_changed": (
        "The candidate source or its admission changed after this update was "
        "planned, so the planned candidate recheck no longer describes it. Plan "
        "the update again against the current source."
    ),
    "workspace_maintenance.candidate_data_recheck_incomplete": (
        "The bounded retry of failed candidates did not complete. Run the update "
        "again to continue it."
    ),
}
"""The guardian's words for the maintenance stops it explains, by code."""


def maintenance_words(code: str) -> str | None:
    """The guardian's own words for a maintenance stop code, or None when it has none."""
    return _DETAILS.get(code)


def maintenance_failure_detail(code: str) -> str:
    """Explain a maintenance stop by its stable code or governed fallback.

    Args:
        code: Stable maintenance failure code to explain.

    Returns:
        The curated explanation for a known code, or the governed-boundary
        fallback when the code has no installed explanation.
    """
    return maintenance_words(code) or (
        "Workspace maintenance stopped at a governed boundary whose reason has no installed "
        "explanation. Read the Task's recovery view for the actions its owner permits."
    )


__all__ = []
