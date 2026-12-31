"""Guarded SEC EDGAR source over Host-supplied official observations."""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import timedelta
from typing import Any
from uuid import UUID

from alphalattice.protocols.plugin_contract import ExecutionContext

from .contracts import unread_filings
from .sec_observations import (
    SEC_SOURCE_ID,
    SEC_SOURCE_VERSION,
    SecCompanyfactsOutcome,
    SecFilingOutcome,
    SecObservation,
    SecObservationBatch,
    SecOutcome,
    SecReadResults,
    SecRefusal,
)
from .sec_selection import (
    _compact_companyfacts,
    _material_inventory_entries,
    plan_sec_filing_selection,
)


def read(params: Mapping[str, Any], context: ExecutionContext) -> object:
    """Select and normalize official observations, returning their held references."""
    batch = SecObservationBatch.model_validate_json(json.dumps(params))
    outcomes = tuple(interpret(observation, context.invocation_id) for observation in batch.reads)
    return SecReadResults(results=outcomes).model_dump(mode="json")


def interpret(observation: SecObservation, invocation_id: UUID) -> SecOutcome:
    """Interpret one scoped observation without acquiring or publishing material."""
    request = observation.request
    binding = request.binding
    reference = observation.proof.reference
    expected_class = "SEC_FILING" if observation.kind == "submissions" else "SEC_COMPANYFACTS"
    if (
        binding.source_id != SEC_SOURCE_ID
        or binding.source_version != SEC_SOURCE_VERSION
        or binding.invocation_id != invocation_id
        or observation.entity_id not in binding.ordered_entity_ids
        or expected_class not in request.evidence_classes
    ):
        raise ValueError("alternative_evidence.source_material_unbound")
    try:
        if observation.kind == "companyfacts":
            return SecCompanyfactsOutcome(
                proof_reference=reference, facts=_compact_companyfacts(observation.payload)
            )
        inventory = _material_inventory_entries(
            observation.payload,
            entity_id=observation.entity_id,
            cik=observation.cik,
            evidence_as_of=request.cutoff,
        )
        return SecFilingOutcome(
            proof_reference=reference,
            plan=plan_sec_filing_selection(
                inventory,
                entity_id=observation.entity_id,
                cik=observation.cik,
                evidence_as_of=request.cutoff,
                event_window_days=request.event_window_days,
                policy_budget=request.issuer_budget,
                unit_capacity=request.unit_capacity,
                accession_scope=(
                    None if observation.accessions is None else frozenset(observation.accessions)
                ),
                read_earlier=frozenset(request.read_revisions[observation.entity_id]),
                former_ciks=observation.former_ciks,
                unread=None
                if observation.accessions is not None
                else unread_filings(
                    observation.payload,
                    cik=observation.cik,
                    evidence_as_of=request.cutoff,
                    since=request.cutoff - timedelta(days=request.event_window_days),
                ),
            ),
        )
    except ValueError as error:
        return SecRefusal(proof_reference=reference, reason=str(error)[:240])
