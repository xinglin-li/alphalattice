"""Interpret official SEC observations and select filing and Companyfacts evidence."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta

from ..contracts import SecCompanyFactPoint
from .contracts import (
    SecFilingInventoryEntry,
    SecFilingSelectionDeferral,
    SecFilingSelectionDraft,
    SecUnreadFiling,
    companyfact_witnesses,
    sec_submission_fields,
)


def _material_inventory_entries(
    submissions: Mapping[str, object],
    *,
    entity_id: str,
    cik: str,
    evidence_as_of: datetime,
) -> tuple[SecFilingInventoryEntry, ...]:
    return tuple(
        SecFilingInventoryEntry(**{"entity_id": entity_id, "cik": cik, **row})
        for row in sec_submission_fields(submissions, evidence_as_of=evidence_as_of)
    )


def plan_sec_filing_selection(
    entries: tuple[SecFilingInventoryEntry, ...],
    *,
    entity_id: str,
    cik: str,
    evidence_as_of: datetime,
    event_window_days: int,
    policy_budget: int,
    unit_capacity: int,
    accession_scope: frozenset[str] | None = None,
    read_earlier: frozenset[str] = frozenset(),
    former_ciks: tuple[str, ...] = (),
    unread: tuple[SecUnreadFiling, ...] | None = None,
) -> SecFilingSelectionDraft:
    """Plan one issuer's selection from its cutoff-valid material inventory.

    What the issuer filed in the window, and nothing older: every 10-K, 10-Q,
    8-K and late-filing notice, amendments included, accepted in the
    `event_window_days` before the cutoff is a candidate -- major negatives
    first, then periodic reports, then the other current reports, each newest
    first. No baseline is kept from outside the window; an issuer with nothing
    in it has an empty plan, which the packing reports as nothing filed. The
    capacity is the bound, and what it cannot take is deferred by name. A
    candidate an earlier analysis read (`read_earlier`) is deferred as read
    earlier: its findings carry, and the capacity goes to what is new. What it filed in the
    window on a form with no reading here (`unread`) is named in the plan and never selected.
    """
    capacity = min(policy_budget, unit_capacity)
    ordered = tuple(sorted(entries, key=lambda value: (value.accepted_at, value.accession)))
    if accession_scope is not None:
        return _plan_scoped_selection(
            ordered,
            entity_id=entity_id,
            cik=cik,
            evidence_as_of=evidence_as_of,
            event_window_days=event_window_days,
            policy_budget=policy_budget,
            unit_capacity=unit_capacity,
            capacity=capacity,
            accession_scope=accession_scope,
            former_ciks=former_ciks,
        )
    window_start = evidence_as_of - timedelta(days=event_window_days)
    candidates = sorted(
        (entry for entry in reversed(ordered) if entry.accepted_at >= window_start),
        key=lambda entry: entry.signal_rank,
    )
    selected = [entry for entry in candidates if entry.accession not in read_earlier][:capacity]
    chosen = {entry.accession for entry in selected}
    deferred = tuple(
        SecFilingSelectionDeferral(
            accession=entry.accession,
            form=entry.form,
            accepted_at=entry.accepted_at,
            reason="READ_EARLIER" if entry.accession in read_earlier else "BEYOND_CAPACITY",
        )
        for entry in candidates
        if entry.accession not in chosen
    )
    beyond = sum(1 for value in deferred if value.reason == "BEYOND_CAPACITY")
    limitations: tuple[str, ...] = ()
    if beyond:
        limitations = (
            f"{entity_id}: {beyond} filing(s) inside the {event_window_days}-day window "
            f"deferred beyond the {capacity}-document capacity (policy budget {policy_budget}, "
            f"admitted-set share {unit_capacity}).",
        )
    limitations += tuple(
        f"{entity_id}: filings of the window read under its former SEC number {former} too: "
        f"{sum(entry.cik == former for entry in candidates)}."
        for former in former_ciks
    )
    return SecFilingSelectionDraft(
        entity_id=entity_id,
        cik=cik,
        former_ciks=former_ciks,
        evidence_as_of=evidence_as_of,
        event_window_days=event_window_days,
        policy_budget=policy_budget,
        unit_capacity=unit_capacity,
        capacity=capacity,
        discovered_count=len(ordered),
        required=(),
        events=tuple(selected),
        deferred=deferred,
        superseded_baseline_count=0,
        outside_window_event_count=len(ordered) - len(candidates),
        limitations=limitations,
        unread=unread,
    )


def _plan_scoped_selection(
    ordered: tuple[SecFilingInventoryEntry, ...],
    *,
    entity_id: str,
    cik: str,
    evidence_as_of: datetime,
    event_window_days: int,
    policy_budget: int,
    unit_capacity: int,
    capacity: int,
    accession_scope: frozenset[str],
    former_ciks: tuple[str, ...],
) -> SecFilingSelectionDraft:
    """Select only the issuer's named accessions under its budget.

    Exactly the named accessions the issuer's own index holds under the
    cutoff; every other discovered filing deferred as outside the scope; a
    named accession the index does not hold stated by name, never fetched
    from a guessed location.
    """
    if not accession_scope or len(accession_scope) > 4:
        raise ValueError("alternative_evidence.selection_accession_scope_invalid")
    found = tuple(entry for entry in ordered if entry.accession in accession_scope)
    limitations = [
        f"{entity_id}: accession {accession} is not in the cutoff-valid material "
        f"submissions of CIK {', '.join((cik, *former_ciks))}; not fetched."
        for accession in sorted(accession_scope - {entry.accession for entry in found})
    ]
    if len(found) > capacity:
        raise ValueError("alternative_evidence.selection_capacity_below_baselines")
    deferred = tuple(
        SecFilingSelectionDeferral(
            accession=entry.accession,
            form=entry.form,
            accepted_at=entry.accepted_at,
            reason="OUTSIDE_ACCESSION_SCOPE",
        )
        for entry in ordered
        if entry.accession not in accession_scope
    )
    limitations.append(
        f"{entity_id}: acquisition scoped to {len(accession_scope)} named accession(s); "
        f"{len(found)} found in the index, {len(deferred)} other discovered filing(s) "
        "deferred as outside the scope."
    )
    return SecFilingSelectionDraft(
        entity_id=entity_id,
        cik=cik,
        former_ciks=former_ciks,
        evidence_as_of=evidence_as_of,
        accession_scope=tuple(sorted(accession_scope)),
        event_window_days=event_window_days,
        policy_budget=policy_budget,
        unit_capacity=unit_capacity,
        capacity=capacity,
        discovered_count=len(ordered),
        required=found,
        events=(),
        deferred=deferred,
        superseded_baseline_count=0,
        outside_window_event_count=0,
        limitations=tuple(limitations),
    )


def _compact_companyfacts(payload: Mapping[str, object]) -> tuple[SecCompanyFactPoint, ...]:
    return tuple(SecCompanyFactPoint(**witness) for witness in companyfact_witnesses(payload))
