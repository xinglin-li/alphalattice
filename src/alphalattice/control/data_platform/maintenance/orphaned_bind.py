"""A working membership a cancelled Task left active, returned to its Panel's own.

Cancelling a deferred Task runs none of its stages, so its cycle keeps the membership it bound
(`record_working_manifest`) and every next plan meets one its Panel never published. A saga's
compensating action for the uncommitted step: only for the cancelled Task's own last cycle, while
the Panel still holds what the cycle was planned on, once, recorded and disclosed in the answer.
The stock list's changes the cycle had recorded are withdrawn with it (`withdrawal_events`), by
their own hashes, and a stock it had let in is set aside again as it was. They go first: a stop
before the membership is back leaves the rest to the next plan. A cycle says what it is about to
change before it does (`record_membership_work`), so one that stopped between two of those steps
is recovered too. The source's approved list stays: only a change that moved no member leaves the
cycle planned on its Panel's list, and that change is taken.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, NamedTuple, Protocol
from uuid import UUID

from alphalattice.capabilities.domain_contracts.project_layout import runtime_json
from alphalattice.foundation.feature_engine.inputs.contracts import (
    FEATURE_QUALIFICATION_DOMAINS,
    ListingQuarantine,
    quarantine_qualification_domain,
)
from alphalattice.foundation.feature_engine.storage.repositories import PanelStateRepository
from alphalattice.foundation.market_data_ops.sources.membership import (
    MembershipEvent,
    standing_events,
    withdrawal_events,
)
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository

from .contracts import (
    MaintenanceStatus,
    MembershipWork,
    WorkingManifestBind,
    WorkspaceMaintenanceCycle,
)
from .registry import DuckDbWorkspaceMaintenanceRegistry

RESTORED = DuckDbWorkspaceMaintenanceRegistry.MEMBERSHIP_RESTORED_EVENT
UNPROVED = "workspace_maintenance.membership_owner_unproved"


class _Tasks(Protocol):
    def task(self, task_id: UUID) -> Any: ...


def restore_owed(
    registry: DuckDbWorkspaceMaintenanceRegistry,
    market: MarketDataRepository,
    tasks: _Tasks,
    derived: Callable[[str], str | None] | None = None,
) -> bool:
    """Whether `restore_orphaned_membership` has a cancelled Task's membership to return."""
    owed = _unpublished_bind(registry, market, derived)
    return owed is not None and _lifecycle(tasks, owed.owner) == "CANCELLED"


def restore_orphaned_membership(
    registry: DuckDbWorkspaceMaintenanceRegistry,
    market: MarketDataRepository,
    tasks: _Tasks,
    observed_at: datetime,
    derived: Callable[[str], str | None] | None = None,
) -> dict[str, object]:
    """Return a cancelled Task's orphaned working membership to its Panel's own.

    The answer carries it as `restored_membership`; nothing when no restore is owed. `derived`
    names the Task whose own plan derives a cycle, for binds recorded before they named their
    Task (0.2.3 and earlier): a plan passes it, and a bind it cannot prove is refused by name. A
    cancel passes none: it restores only a proved owner's bind, and never refuses.
    """
    owed = _unpublished_bind(registry, market, derived)
    if owed is None or _lifecycle(tasks, owed.owner) != "CANCELLED":
        return {}
    before, record = owed.before, owed.record
    profile = record.market_profile_id
    details = {
        "reason": RESTORED,
        "owner_task": owed.owner,
        "from_revision": owed.held,
        "restored_revision": before,
    }
    for quarantine, receipt, at in owed.cleared:
        owed.panel.clear_listing_quarantine(
            quarantine_hash=quarantine,
            qualification_receipt_hash=receipt,
            cleared_at=at,
            taken_back=True,
        )
    market.append_membership_events(
        withdrawal_events(owed.events, recorded=owed.recorded, observed_at=observed_at)
    )
    registry.record_membership_restored(owed.cycle_id, details=details, observed_at=observed_at)
    market.readiness.save(
        market_profile_id=profile,
        status="RESEARCH_READY",
        active_manifest_id=market.load_universe_manifest_revision(before).manifest_id,
        active_manifest_revision=before,
        active_membership_fingerprint=record.active_membership_fingerprint,
        active_candidate_manifest_document=record.active_candidate_manifest_document,
        pending_membership_fingerprint=record.pending_membership_fingerprint,
        pending_candidate_manifest_document=record.pending_candidate_manifest_document,
        last_checked_at=record.last_checked_at,
        last_changed_at=record.last_changed_at,
        failure_code=None,
        observed_at=observed_at,
    )
    words = runtime_json("config/registries/messages.json")["entries"][RESTORED]["words"]
    return {"restored_membership": {"cycle_id": owed.cycle_id, **details, "words": words}}


def list_holder(
    registry: DuckDbWorkspaceMaintenanceRegistry,
    market: MarketDataRepository,
    derived: Callable[[str], str | None] | None,
) -> str | None:
    """The Task whose end gives back the stock list it left active, by its id."""
    owed = _unpublished_bind(registry, market, derived)
    return None if owed is None else owed.owner


def stopped_holder(
    registry: DuckDbWorkspaceMaintenanceRegistry, market: MarketDataRepository, tasks: _Tasks
) -> Any | None:
    """The stopped Task whose cancel would return the membership it left active: the restore's own
    proof, of a Task that is blocked and not yet cancelled. None where no cancel would."""
    owed = _unpublished_bind(registry, market, None)
    if owed is None or _lifecycle(tasks, owed.owner) != "BLOCKED":
        return None
    return tasks.task(UUID(owed.owner))


class _Unpublished(NamedTuple):
    """What a cycle no Panel published left changed, and the one Task that ran it. The Panel's
    manifest and the cycle's own record say so, never the journal of the stock list: a cycle
    records a stock's entry before the Panel that would first hold it."""

    cycle_id: str
    held: str
    """The list the cycle made active or was about to."""
    before: str
    owner: str
    panel: PanelStateRepository
    record: Any
    events: tuple[MembershipEvent, ...]
    recorded: frozenset[str]
    """The hashes of the journal's standing events that are the cycle's own."""
    cleared: tuple[tuple[str, str | None, datetime], ...]
    """The quarantines the cycle ended for the stocks it let in, each with the receipt where it is
    known and the instant."""


def _unpublished_bind(
    registry: DuckDbWorkspaceMaintenanceRegistry,
    market: MarketDataRepository,
    derived: Callable[[str], str | None] | None,
) -> _Unpublished | None:
    binds, work = registry.working_binds(), registry.membership_work()
    steps: list[WorkingManifestBind | MembershipWork] = [*binds, *work]
    last = max(steps, key=lambda one: (one.recorded_at, one.cycle_id, one.sequence), default=None)
    if last is None or (last.owner_task is None and derived is None):
        return None
    cycle = registry.cycle(last.cycle_id)
    profile, before = cycle.request.market_profile_id, cycle.request.membership_revision
    record = market.readiness.load(profile)
    state = PanelStateRepository(market.database, market_data=market)
    panel = state.feature_panel_snapshot_for_active(profile)
    if (
        record is None
        or panel is None
        or panel["manifest_revision"] != before
        or cycle.status in {MaintenanceStatus.COMPLETED, MaintenanceStatus.NOOP}
    ):
        return None
    binds = tuple(one for one in binds if one.cycle_id == last.cycle_id)
    work = tuple(one for one in work if one.cycle_id == last.cycle_id)
    active, bound = record.active_manifest_revision, binds[-1].manifest_revision if binds else None
    if active != before and active != bound:
        return None
    events = market.membership_events(profile)
    recorded = _own_events(cycle, events, binds, work)
    cleared = _own_clearances(state, profile, events, recorded, work)
    if active == before and not recorded and not cleared:
        return None  # it is all as the Panel has it
    owners = {one.owner_task for one in binds} | {one.owner_task for one in work}
    if derived is not None and None in owners:
        owners = (owners - {None}) | {derived(last.cycle_id)}
    if len(owners) != 1 or None in owners:
        if derived is None:
            return None
        raise ValueError(f"{UNPROVED}:{last.cycle_id}")
    return _Unpublished(
        last.cycle_id,
        last.manifest_revision if active == before else str(active),
        before,
        str(owners.pop()),
        state,
        record,
        events,
        recorded,
        cleared,
    )


def _own_events(
    cycle: WorkspaceMaintenanceCycle,
    events: tuple[MembershipEvent, ...],
    binds: tuple[WorkingManifestBind, ...],
    work: tuple[MembershipWork, ...],
) -> frozenset[str]:
    """The hashes of the journal's standing events the cycle appended: those it said it would, and
    those it wrote under 0.3.0, which said nothing. They name a list it bound and were observed
    since its request, so never those of an earlier update that published the same list."""
    said = _said(work)
    bound = {one.manifest_revision for one in binds} - {cycle.request.membership_revision}
    return frozenset(
        item.event_hash
        for item in standing_events(events)
        if item.event_hash in said
        or (item.manifest_revision in bound and item.observed_at >= cycle.request.request_clock)
    )


def _said(work: tuple[MembershipWork, ...]) -> frozenset[str]:
    """The hashes of the events a cycle said it was about to append."""
    return frozenset(one for item in work for one in item.events)


def _own_clearances(
    panel: PanelStateRepository,
    profile: str,
    events: tuple[MembershipEvent, ...],
    recorded: frozenset[str],
    work: tuple[MembershipWork, ...],
) -> tuple[tuple[str, str | None, datetime], ...]:
    """The quarantines the cycle ended, by their identity: those it said it would and that have
    ended since, and, for an entry written under 0.3.0, the stock's own that a qualification ends,
    under the entry's receipt or the Sector reference's, at the entry's instant."""

    def ended(listing: str) -> list[ListingQuarantine]:
        rows = panel.quarantine_lineage(market_profile_id=profile, listing_id=listing)
        return [held for held, lifecycle, _ in rows if lifecycle == "CLEARED"]

    said = (
        (held.quarantine_hash, None, one.recorded_at.replace(tzinfo=UTC))
        for one in work
        for listing in one.listings
        for held in ended(listing)
        if held.quarantine_hash in one.quarantines
    )
    unsaid = recorded - _said(work)
    older = (
        (
            held.quarantine_hash,
            None if domain == "SECTOR_REFERENCE" else entry.reference_hash,
            entry.observed_at,
        )
        for entry in events
        if entry.event_hash in unsaid and entry.kind == "ENTRY"
        for held in ended(entry.listing_id)
        if (domain := quarantine_qualification_domain(held.reason_codes))
        in FEATURE_QUALIFICATION_DOMAINS
    )
    return (*said, *older)


def _lifecycle(tasks: _Tasks, owner: str) -> str | None:
    try:
        return str(tasks.task(UUID(owner)).lifecycle.value)
    except (KeyError, ValueError):
        return None
