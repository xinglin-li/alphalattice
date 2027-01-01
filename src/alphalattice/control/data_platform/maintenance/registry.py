"""What a workspace's stock list went through, told by events of the machine's log.

One update's work is a cycle: its request, each step's phase and outcome, what it changed and what
it noted on the way. The receipts of its audits, of a finished update and of a remediation that
failed stand as they were given, once each. Every row is the workspace's own: a cycle's and a
receipt's name is a digest of its content alone, so two workspaces on one list make equal ones.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Final, TypeVar, cast
from uuid import UUID

from alphalattice.control.data_platform.index_changes import (
    IndexChangeTaken,
    IndexReading,
    IndexTaken,
)
from alphalattice.control.data_platform.maintenance.contracts import (
    CANCELLED_AT_SAFE_CHECKPOINT,
    ActionAuditChainReceipt,
    ActionAuditScope,
    Cells,
    DataRemediationFailureReceipt,
    ListingMarketDataChange,
    MaintenancePhase,
    MaintenanceStatus,
    MaintenanceTrigger,
    MarketDataChangeSet,
    MembershipWork,
    WorkingManifestBind,
    WorkspaceDataUpdateReceipt,
    WorkspaceMaintenanceCycle,
    WorkspaceMaintenanceRequest,
    gathered_cells,
)
from alphalattice.foundation.data_layer.history_runtime import held
from alphalattice.foundation.data_layer.list_updates import Forms, tell, workspace_of
from alphalattice.foundation.feature_engine.contracts import canonical_hash
from alphalattice.foundation.feature_engine.inputs.contracts import FeatureCandidateRecheck
from alphalattice.foundation.market_data_ops.sources.contracts import CandidateDataRecheck


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


_Result = TypeVar("_Result")

_EPOCH: Final = datetime(1970, 1, 1, tzinfo=UTC)
FINISHED: Final = frozenset(
    {MaintenanceStatus.COMPLETED, MaintenanceStatus.NOOP, MaintenanceStatus.CANCELLED}
)
EVENTS: Final[Forms] = {
    "maintenance.admitted": (
        "An update of a stock list was taken on; its text is the request.",
        {
            "subject": "maintenance",
            "required": ["request_hash", "market_profile", "target_session"],
            "text": "required",
        },
    ),
    "maintenance.moved": (
        "A step of a list's update; its text holds what the step gave of changes and effects.",
        {"subject": "maintenance", "required": ["phase", "status"], "text": "optional"},
    ),
    "maintenance.settled": (
        "A list's update ended, or was stopped at a safe place; its text is a step's.",
        {
            "subject": "maintenance",
            "required": ["phase", "status"],
            "text": "optional",
            "durable": True,
        },
    ),
    "maintenance.noted": (
        "What a list's update noted on its way, by kind; its text is the note.",
        {"subject": "maintenance", "required": ["kind"], "text": "required"},
    ),
    "action_audit.received": (
        "One company's prices and distributions were checked; its text is the receipt.",
        {
            "subject": "action_audit",
            "required": [
                "listing_id",
                "provider",
                "audit_scope",
                "full_anchor_receipt_hash",
                "covered_session",
            ],
            "text": "required",
        },
    ),
    "data_update.received": (
        "An update of a workspace's data was published; its text is the receipt.",
        {
            "subject": "data_update",
            "required": ["receipt_hash", "published_us"],
            "text": "required",
            "durable": True,
        },
    ),
    "remediation.failed": (
        "A repair of data ended without an effect; its text is the receipt.",
        {
            "subject": "remediation",
            "required": ["maintenance_id", "failure_code"],
            "text": "required",
            "durable": True,
        },
    ),
}
"""Each event of a list's life: what it says, and its form."""
WORKER_LOST: Final = "workspace_maintenance.worker_lost"
"""Why an update that still ran when its process ended is stopped."""


def _us(value: datetime) -> int:
    return (value.astimezone(UTC) - _EPOCH) // timedelta(microseconds=1)


def _at(value: int) -> datetime:
    return _EPOCH + timedelta(microseconds=value)


class DuckDbWorkspaceMaintenanceRegistry:
    """One workspace's updates, notes and receipts on the log this process holds."""

    def __init__(self, workspace_id: str, *, owner_task: str | None = None) -> None:
        """Bind to the workspace the log names by this id.

        Args:
            workspace_id: The workspace's id on the log, as its Task Control holds it.
            owner_task: The Task whose stage writes through this handle; its binds name it.
        """
        self.workspace_id = workspace_id
        self.owner_task = owner_task

    @staticmethod
    def _write(operation: Callable[[sqlite3.Connection], _Result]) -> _Result:
        with held().unit() as connection:
            return operation(connection)

    @staticmethod
    def _read(operation: Callable[[sqlite3.Connection], _Result]) -> _Result:
        with held().reading() as connection:
            return operation(connection)

    def _record(
        self,
        connection: sqlite3.Connection,
        type_: str,
        subject: str,
        attrs: Mapping[str, object],
        *,
        at: datetime,
        text: str | None = None,
    ) -> None:
        """Append one event of this workspace's list, at its caller's clock, in the unit open."""
        tell(
            *(held(), connection, EVENTS, self.workspace_id, type_, subject, attrs),
            occurred_us=_us(at),
            text=text,
        )

    def _status(self, connection: sqlite3.Connection, cycle_id: str) -> tuple[str, str]:
        """A cycle's status and phase as the open unit has them."""
        row = connection.execute(
            "SELECT status, phase FROM maintenance_cycle WHERE workspace_id = ? AND cycle_id = ?",
            (self.workspace_id, cycle_id),
        ).fetchone()
        if row is None:
            raise ValueError("workspace maintenance cycle does not exist")
        return str(row[0]), str(row[1])

    def _note(
        self, cycle_id: str, kind: str, details: Mapping[str, object], observed_at: datetime
    ) -> None:
        """Keep one note of a cycle, whole, in the order it came."""
        self._write(
            lambda connection: self._record(
                connection,
                "maintenance.noted",
                cycle_id,
                {"kind": kind},
                at=observed_at,
                text=_json(details),
            )
        )

    def admit(
        self, request: WorkspaceMaintenanceRequest, *, observed_at: datetime
    ) -> WorkspaceMaintenanceCycle:
        """Create or reuse the request-derived durable maintenance cycle.

        Args:
            request: Sealed request whose scope this operation executes or projects.
            observed_at: Operational observation clock; callers supply an aware instant.

        Returns:
            The admitted cycle with recorded request and initial/current state.

        Raises:
            ValueError: Admission time is naive or the request identity is already bound to another
                cycle.
        """
        if observed_at.tzinfo is None:
            raise ValueError("maintenance admission time must be timezone-aware")
        cycle_id: str = canonical_hash(["workspace-maintenance", request.request_hash])

        def operation(connection: sqlite3.Connection) -> str:
            row = connection.execute(
                "SELECT cycle_id FROM maintenance_cycle"
                " WHERE workspace_id = ? AND request_hash = ?",
                (self.workspace_id, request.request_hash),
            ).fetchone()
            if row is None:
                self._record(
                    connection,
                    "maintenance.admitted",
                    cycle_id,
                    {
                        "request_hash": request.request_hash,
                        "market_profile": request.market_profile_id,
                        "target_session": request.target_market_session.isoformat(),
                    },
                    at=observed_at,
                    text=_json(asdict(request)),
                )
            elif str(row[0]) != cycle_id:
                raise ValueError("maintenance request hash is bound to another cycle")
            return cycle_id

        return self.cycle(self._write(operation))

    def update(
        self,
        cycle_id: str,
        *,
        phase: MaintenancePhase,
        status: MaintenanceStatus,
        observed_at: datetime,
        change_set: MarketDataChangeSet | None = None,
        effect_receipts: tuple[str, ...] | None = None,
        retry_after_at: datetime | None = None,
        failure_code: str | None = None,
        transport_workers: int | None = None,
    ) -> WorkspaceMaintenanceCycle:
        """Persist phase/status and supplied cycle effects under the mutation owner.

        Args:
            cycle_id: Durable maintenance cycle identifier.
            phase: Maintenance phase to record.
            status: Maintenance lifecycle state to record.
            observed_at: Operational observation clock; callers supply an aware instant.
            change_set: Observed market-data/membership changes to propagate.
            effect_receipts: Optional replacement for committed effect receipt references.
            retry_after_at: Optional next admissible retry clock.
            failure_code: Stable failure code retained for diagnosis.
            transport_workers: Optional replacement for the recorded transport worker count.

        Returns:
            The updated durable cycle.

        Raises:
            ValueError: The named cycle does not exist.
        """
        given: dict[str, object] = {}
        if change_set is not None:
            given["change_set"] = asdict(change_set)
        if effect_receipts is not None:
            given["effect_receipts"] = effect_receipts

        def operation(connection: sqlite3.Connection) -> None:
            self._status(connection, cycle_id)
            self._record(
                connection,
                "maintenance.settled" if status in FINISHED else "maintenance.moved",
                cycle_id,
                {
                    "phase": phase.value,
                    "status": status.value,
                    "retry_us": _us(retry_after_at) if retry_after_at else None,
                    "failure_code": failure_code,
                    "transport_workers": transport_workers,
                    "updated_us": _us(observed_at),
                },
                at=observed_at,
                text=_json(given) if given else None,
            )

        self._write(operation)
        return self.cycle(cycle_id)

    MARKET_DATA_SCOPE_EVENT = "workspace_maintenance.market_data_scope"

    def record_market_data_scope(
        self,
        cycle_id: str,
        *,
        maintenance_id: str,
        manifest_revision: str,
        as_of_session: date,
        observed_at: datetime,
    ) -> None:
        """Seal the actual maintenance-run scope in this cycle's event log.

        Record the maintenance run this cycle admitted, in the cycle's own event log, so a
        later reader resolves the cycle's listing units by the run the coordinator actually
        keyed them under -- a membership transition or a candidate recheck runs under a
        manifest the request does not name. Idempotent: the same scope is recorded once.
        """
        details = {
            "maintenance_id": maintenance_id,
            "manifest_revision": manifest_revision,
            "as_of_session": as_of_session.isoformat(),
        }
        if self.market_data_scope(cycle_id) == details:
            return
        self._note(cycle_id, self.MARKET_DATA_SCOPE_EVENT, details, observed_at)

    def market_data_scope(self, cycle_id: str) -> dict[str, str] | None:
        """Resolve the latest recorded market-data scope for this cycle.

        The maintenance run this cycle recorded (its latest scope event), or None for a
        cycle that recorded none (before this record existed, or before its market-data
        phase).
        """
        details = self._latest_event(cycle_id, self.MARKET_DATA_SCOPE_EVENT)
        if details is None:
            return None
        keys = ("maintenance_id", "manifest_revision", "as_of_session")
        return {key: str(details[key]) for key in keys}

    WORKING_MANIFEST_EVENT = "workspace_maintenance.working_manifest"
    MEMBERSHIP_RESTORED_EVENT = "workspace_maintenance.membership_restored"

    def owned_by(self, owner_task: UUID | str | None) -> DuckDbWorkspaceMaintenanceRegistry:
        """This registry as a writer's handle: its working-membership binds name ``owner_task``."""
        owner = None if owner_task is None else str(owner_task)
        return DuckDbWorkspaceMaintenanceRegistry(self.workspace_id, owner_task=owner)

    def record_working_manifest(
        self, cycle_id: str, *, manifest_revision: str, authority: str, observed_at: datetime
    ) -> None:
        """Record the membership this cycle made active, in its own event log.

        A cycle that moves the active membership -- a transition's qualified root or a child
        it derives (Sector exclusion, gateway quarantine, baseline qualification) -- owns that
        working membership until its Panel publishes. Recovery reads it here instead of
        deriving it again from the journal; the same membership is recorded once per writer,
        and only on an existing cycle that has not finished. A writer's handle (`owned_by`) names
        the Task whose stage ran the cycle, so its bind is told from another's (`working_binds`).

        Raises:
            ValueError: The cycle does not exist or has finished.
        """
        details = {"manifest_revision": manifest_revision, "authority": authority}
        if self.owner_task is not None:
            details["owner_task"] = self.owner_task
        latest = self._latest_event(cycle_id, self.WORKING_MANIFEST_EVENT) or {}
        if (latest.get("manifest_revision"), latest.get("owner_task")) == (
            manifest_revision,
            self.owner_task,
        ):
            return

        def operation(connection: sqlite3.Connection) -> None:
            status, _ = self._status(connection, cycle_id)
            if status in FINISHED:
                raise ValueError("workspace maintenance cycle has finished")
            self._note(cycle_id, self.WORKING_MANIFEST_EVENT, details, observed_at)

        self._write(operation)

    MEMBERSHIP_WORK_EVENT = "workspace_maintenance.membership_work"

    def record_membership_work(
        self,
        cycle_id: str,
        *,
        manifest_revision: str,
        observed_at: datetime,
        **about: Collection[str],
    ) -> None:
        """Say in the cycle's own log what it is about to change of the stock list's journal, so
        a stop at any later step leaves whose it is on record (`membership_work`): the
        `listings` whose `quarantines` end, or the hashes of its `events`."""
        details: dict[str, object] = {"manifest_revision": manifest_revision}
        details |= {name: sorted(values) for name, values in about.items()}
        if self.owner_task is not None:
            details["owner_task"] = self.owner_task
        self._note(cycle_id, self.MEMBERSHIP_WORK_EVENT, details, observed_at)

    def membership_work(self) -> tuple[MembershipWork, ...]:
        """What every cycle said it was about to change of the journal, in the order recorded."""
        return tuple(
            MembershipWork(
                cycle_id=cycle,
                sequence=sequence,
                manifest_revision=str(details["manifest_revision"]),
                owner_task=details.get("owner_task"),
                recorded_at=recorded_at,
                listings=tuple(details.get("listings", ())),
                quarantines=tuple(details.get("quarantines", ())),
                events=tuple(details.get("events", ())),
            )
            for cycle, sequence, details, recorded_at in self._events_of(
                self.MEMBERSHIP_WORK_EVENT, None
            )
        )

    def record_membership_restored(
        self, cycle_id: str, *, details: Mapping[str, object], observed_at: datetime
    ) -> None:
        """Record, once, that a cancelled Task's working membership returned to its Panel's.

        The compensating step of `restore_orphaned_membership`.
        """
        if self._latest_event(cycle_id, self.MEMBERSHIP_RESTORED_EVENT) == dict(details):
            return
        self._note(cycle_id, self.MEMBERSHIP_RESTORED_EVENT, details, observed_at)

    INDEX_READING_EVENT = "workspace_maintenance.index_reading"

    def record_index_reading(
        self, cycle_id: str, reading: IndexReading, *, observed_at: datetime
    ) -> None:
        """Record a change of the index this cycle read while no one was asked about it."""
        details = {
            "session": reading.session.isoformat(),
            "joined": list(reading.joined),
            "left": list(reading.left),
            "read_on": [day.isoformat() for day in reading.read_on],
            "settled": reading.settled,
            "names": dict(reading.names),
        }
        self._note(cycle_id, self.INDEX_READING_EVENT, details, observed_at)

    def index_reading(self, session: date) -> IndexReading | None:
        """The change of the index that trading day's updates read last, if one read any."""

        read = [
            (at, sequence, details)
            for _, sequence, details, at in self._events_of(self.INDEX_READING_EVENT, None)
            if details["session"] == session.isoformat()
        ]
        if not read:
            return None
        *_, details = max(read, key=lambda one: one[:2])
        return IndexReading(
            session=session,
            joined=tuple(details["joined"]),
            left=tuple(details["left"]),
            read_on=tuple(date.fromisoformat(day) for day in details["read_on"]),
            settled=bool(details["settled"]),
            names=details["names"],
        )

    INDEX_TAKEN_EVENT = "workspace_maintenance.index_taken"

    def record_index_taken(
        self, cycle_id: str, taken: IndexTaken, *, observed_at: datetime
    ) -> None:
        """Record the change of the list this cycle's update made active, once its membership
        transition proved it."""
        under = taken.under
        details = {
            "session": taken.session.isoformat(),
            "transition_id": taken.transition_id,
            "joined": list(taken.joined),
            "left": list(taken.left),
            "names": dict(taken.names),
            "under": None
            if under is None
            else {
                "rule": under.rule,
                "read_on": [day.isoformat() for day in under.read_on],
                "yes_at": None if under.yes_at is None else under.yes_at.isoformat(),
                "settings_hash": under.settings_hash,
            },
        }
        self._note(cycle_id, self.INDEX_TAKEN_EVENT, details, observed_at)

    def index_taken(self, session: date, sold: Collection[str] = ()) -> tuple[IndexTaken, ...]:
        """The changes of the list that concern a trading day, the newest first and each once:
        those taken in the week up to it, and earlier ones that moved a company it sold."""

        found = []
        noted = [(details, at) for *_, details, at in self._events_of(self.INDEX_TAKEN_EVENT, None)]
        for details in changes_of_a_day(noted, session, sold):
            under = details["under"]
            found.append(
                IndexTaken(
                    session=date.fromisoformat(details["session"]),
                    transition_id=details["transition_id"],
                    joined=tuple(details["joined"]),
                    left=tuple(details["left"]),
                    names=details["names"],
                    under=None
                    if under is None
                    else IndexChangeTaken(
                        rule=under["rule"],
                        read_on=tuple(date.fromisoformat(day) for day in under["read_on"]),
                        yes_at=under["yes_at"] and datetime.fromisoformat(under["yes_at"]),
                        settings_hash=under["settings_hash"],
                    ),
                )
            )
        return tuple(found)

    def working_manifest(self, cycle_id: str) -> str | None:
        """The membership this cycle last made active, or None when it moved none."""
        details = self._latest_event(cycle_id, self.WORKING_MANIFEST_EVENT)
        return None if details is None else str(details["manifest_revision"])

    def working_binds(self, cycle_id: str | None = None) -> tuple[WorkingManifestBind, ...]:
        """Every membership one cycle (or every cycle) made active, in the order recorded."""

        return tuple(
            WorkingManifestBind(
                cycle_id=cycle,
                sequence=sequence,
                manifest_revision=str(details["manifest_revision"]),
                authority=str(details["authority"]),
                owner_task=details.get("owner_task"),
                recorded_at=recorded_at,
            )
            for cycle, sequence, details, recorded_at in self._events_of(
                self.WORKING_MANIFEST_EVENT, cycle_id
            )
        )

    def _events_of(
        self, kind: str, cycle_id: str | None
    ) -> list[tuple[str, int, dict[str, Any], datetime]]:
        """One cycle's (or every cycle's) events of a kind, in the order recorded."""

        def operation(connection: sqlite3.Connection) -> list[tuple[Any, ...]]:
            return connection.execute(
                "SELECT e.subject_id, e.seq, t.text, e.occurred_us FROM event e"
                " JOIN event_text t USING (seq) WHERE e.type = 'maintenance.noted'"
                " AND +e.workspace_id = ? AND e.subject_id = coalesce(?, e.subject_id)"
                " AND json_extract(e.attrs, '$.kind') = ?"
                " ORDER BY e.occurred_us, e.subject_id, e.seq",
                (self.workspace_id, cycle_id, kind),
            ).fetchall()

        return [
            (str(cycle), int(sequence), json.loads(details), _at(at).replace(tzinfo=None))
            for cycle, sequence, details, at in self._read(operation)
        ]

    AUDIT_SUPPLEMENT_EVENT = "workspace_maintenance.audit_supplement"

    def record_audit_supplement(
        self,
        cycle_id: str,
        *,
        listing_ids: tuple[str, ...],
        requirement_receipt: str,
        audit_plan_hash: str,
        observed_at: datetime,
    ) -> None:
        """Admit full-history audits a stopped cycle receipted as required, onto that cycle.

        The cycle keeps its sealed request; its next run reads these listings beside the
        request's own. The requirement must be one this cycle receipted, and the same
        admission is recorded once.

        Raises:
            ValueError: `workspace_data_update.audit_requirement_unverified` when the cycle
                holds no such requirement receipt.
        """
        if requirement_receipt not in self.cycle(cycle_id).effect_receipts:
            raise ValueError("workspace_data_update.audit_requirement_unverified")
        details = {
            "listing_ids": sorted(listing_ids),
            "requirement_receipt": requirement_receipt,
            "audit_plan_hash": audit_plan_hash,
        }
        if self._latest_event(cycle_id, self.AUDIT_SUPPLEMENT_EVENT) == details:
            return
        self._note(cycle_id, self.AUDIT_SUPPLEMENT_EVENT, details, observed_at)

    def audit_supplement(self, cycle_id: str) -> tuple[str, ...]:
        """Every listing a supplement admitted onto this cycle, sorted."""
        return tuple(
            sorted({v for item in self._supplements(cycle_id) for v in item["listing_ids"]})
        )

    def admitted_audit_plans(self, cycle_id: str) -> frozenset[str]:
        """The audit plans whose confirmation admitted a supplement onto this cycle."""
        return frozenset(str(item["audit_plan_hash"]) for item in self._supplements(cycle_id))

    def _supplements(self, cycle_id: str) -> list[dict[str, Any]]:
        return [
            details for _, _, details, _ in self._events_of(self.AUDIT_SUPPLEMENT_EVENT, cycle_id)
        ]

    def _latest_event(self, cycle_id: str, kind: str) -> dict[str, Any] | None:
        newest = max(self._events_of(kind, cycle_id), key=lambda one: one[1], default=None)
        return None if newest is None else newest[2]

    def cancel(self, cycle_id: str, *, observed_at: datetime) -> WorkspaceMaintenanceCycle:
        """Record that the Task running this cycle was cancelled at a safe checkpoint.

        Only a cycle that was still open (running, deferred, review pending or
        blocked) can be cancelled; a completed cycle keeps its completion, and
        cancelling twice records nothing new. The phase is kept so the record
        says where the work stopped; no retry time survives.
        """

        def operation(connection: sqlite3.Connection) -> None:
            status, phase = self._status(connection, cycle_id)
            if status == MaintenanceStatus.CANCELLED:
                return
            if status in FINISHED:
                raise ValueError("workspace maintenance cycle is already complete")
            self._record(
                connection,
                "maintenance.settled",
                cycle_id,
                {
                    "phase": phase,
                    "status": MaintenanceStatus.CANCELLED.value,
                    "failure_code": CANCELLED_AT_SAFE_CHECKPOINT,
                    "updated_us": _us(observed_at),
                },
                at=observed_at,
            )

        self._write(operation)
        return self.cycle(cycle_id)

    def record_action_audit(self, receipt: ActionAuditChainReceipt) -> bool:
        """Persist one immutable audit receipt (`record_action_audits`)."""
        return self.record_action_audits((receipt,))[0]

    def record_action_audits(self, receipts: Sequence[ActionAuditChainReceipt]) -> tuple[bool, ...]:
        """Persist immutable audit receipts once each with its required predecessor, in order and
        in one transaction: a refused receipt keeps none of them.

        A repeated observation of the same evidence keeps the first observation time.

        Args:
            receipts: Immutable receipts to persist; a predecessor may come earlier among them.

        Returns:
            Per receipt, whether it was inserted rather than identical content reused.

        Raises:
            ValueError: A receipt identity has different bytes or its predecessor is absent.
        """

        def operation(connection: sqlite3.Connection) -> tuple[bool, ...]:
            named = {r.receipt_hash for r in receipts}
            named |= {r.previous_receipt_hash for r in receipts if r.previous_receipt_hash}
            stored: dict[str, str] = dict(
                connection.execute(
                    "SELECT a.receipt_hash, t.text FROM action_audit a"
                    " JOIN event_text t ON t.seq = a.received_seq WHERE a.workspace_id = ?"
                    " AND a.receipt_hash IN (SELECT value FROM json_each(?))",
                    (self.workspace_id, json.dumps(sorted(named))),
                ).fetchall()
            )
            inserted: list[bool] = []
            for receipt in receipts:
                document = asdict(receipt)
                prior = stored.get(receipt.receipt_hash)
                if prior is not None:
                    observed_at = datetime.fromisoformat(json.loads(prior).get("observed_at", ""))
                    document["observed_at"] = observed_at
                    if observed_at.tzinfo is None or prior != _json(document):
                        raise ValueError("action audit receipt hash was reused with new content")
                    inserted.append(False)
                    continue
                previous = receipt.previous_receipt_hash
                if previous is not None and previous not in stored:
                    raise ValueError("action audit receipt chain has a missing predecessor")
                stored[receipt.receipt_hash] = _json(document)
                inserted.append(True)
                self._record(
                    connection,
                    "action_audit.received",
                    receipt.receipt_hash,
                    {
                        "listing_id": receipt.listing_id,
                        "provider": receipt.provider,
                        "audit_scope": receipt.audit_scope.value,
                        "previous_receipt_hash": previous,
                        "full_anchor_receipt_hash": receipt.full_anchor_receipt_hash,
                        "covered_session": receipt.covered_through_session.isoformat(),
                    },
                    at=receipt.observed_at,
                    text=stored[receipt.receipt_hash],
                )
            return tuple(inserted)

        if not receipts:
            return ()
        return self._write(operation)

    def latest_action_audit(
        self, listing_id: str, provider: str, *, full_only: bool = False
    ) -> ActionAuditChainReceipt | None:
        """Resolve the latest recorded audit for one listing/provider scope.

        Args:
            listing_id: Exact listing identifier whose evidence is recorded.
            provider: Bound market data provider for acquisition or receipt verification.
            full_only: Whether to restrict lookup to full-history audits.

        Returns:
            The latest matching audit receipt, or None when absent.
        """
        return self.latest_action_audits((listing_id,), provider, full_only=full_only).get(
            listing_id
        )

    def latest_action_audits(
        self,
        listing_ids: tuple[str, ...],
        provider: str,
        *,
        full_only: bool = False,
    ) -> dict[str, ActionAuditChainReceipt]:
        """Read the newest audit per listing in one authoritative scan that keeps one row each."""
        newest = self._action_audits(listing_ids, provider, full_only=full_only, newest=True)
        return {receipt.listing_id: receipt for receipt in newest}

    def action_audits(
        self,
        listing_ids: tuple[str, ...],
        provider: str,
        *,
        full_only: bool = False,
    ) -> tuple[ActionAuditChainReceipt, ...]:
        """Read audit chains newest-first without reopening DuckDB per listing."""
        return self._action_audits(listing_ids, provider, full_only=full_only, newest=False)

    def _action_audits(
        self, listing_ids: tuple[str, ...], provider: str, *, full_only: bool, newest: bool
    ) -> tuple[ActionAuditChainReceipt, ...]:
        """The audits newest-first per listing; with `newest`, only each listing's first."""
        ordered_ids = tuple(sorted(set(listing_ids)))
        if not ordered_ids:
            return ()

        newest_first = "observed_us DESC, receipt_hash DESC"

        def operation(connection: sqlite3.Connection) -> list[tuple[Any, ...]]:
            return connection.execute(
                "SELECT t.text FROM (SELECT received_seq, listing_id, observed_us, receipt_hash,"
                f" row_number() OVER (PARTITION BY listing_id ORDER BY {newest_first}) AS place"
                " FROM action_audit WHERE workspace_id = ? AND provider = ?"
                " AND listing_id IN (SELECT value FROM json_each(?))"
                " AND (NOT ? OR audit_scope = 'full')) a"
                " JOIN event_text t ON t.seq = a.received_seq WHERE a.place = 1 OR NOT ?"
                f" ORDER BY listing_id, {newest_first}",
                (self.workspace_id, provider, json.dumps(ordered_ids), full_only, newest),
            ).fetchall()

        resolved: list[ActionAuditChainReceipt] = []
        for (document,) in self._read(operation):
            payload = json.loads(document)
            resolved.append(
                ActionAuditChainReceipt(
                    receipt_hash=str(payload["receipt_hash"]),
                    listing_id=str(payload["listing_id"]),
                    provider=str(payload["provider"]),
                    audit_scope=ActionAuditScope(str(payload["audit_scope"])),
                    previous_receipt_hash=payload.get("previous_receipt_hash"),
                    full_anchor_receipt_hash=str(payload["full_anchor_receipt_hash"]),
                    history_start=datetime.fromisoformat(str(payload["history_start"])).date(),
                    history_end=datetime.fromisoformat(str(payload["history_end"])).date(),
                    covered_through_session=datetime.fromisoformat(
                        str(payload["covered_through_session"])
                    ).date(),
                    window_action_hash=str(payload["window_action_hash"]),
                    action_set_hash=str(payload["action_set_hash"]),
                    raw_evidence_hash=str(payload["raw_evidence_hash"]),
                    mapping_revision=str(payload["mapping_revision"]),
                    data_policy_hash=str(payload["data_policy_hash"]),
                    provider_receipt_hash=str(payload["provider_receipt_hash"]),
                    observed_at=datetime.fromisoformat(str(payload["observed_at"])),
                )
            )
        return tuple(resolved)

    def record_data_remediation_failure(self, receipt: DataRemediationFailureReceipt) -> bool:
        """Persist a terminal Agent failure without recording an effect."""

        def operation(connection: sqlite3.Connection) -> bool:
            document = _json(asdict(receipt))
            prior = self._received(connection, "remediation.failed", receipt.receipt_hash)
            if prior is not None:
                if prior != document:
                    raise ValueError("Data remediation failure receipt identity was reused")
                return False
            self._record(
                connection,
                "remediation.failed",
                receipt.receipt_hash,
                {"maintenance_id": receipt.maintenance_id, "failure_code": receipt.failure_code},
                at=receipt.observed_at,
                text=document,
            )
            return True

        return self._write(operation)

    def _received(self, connection: sqlite3.Connection, type_: str, subject: str) -> str | None:
        """The one receipt of that kind this workspace was given under a name, as it was given."""
        row = connection.execute(
            "SELECT t.text FROM event e JOIN event_text t USING (seq) WHERE e.subject_kind = ?"
            " AND e.subject_id = ? AND e.type = ? AND +e.workspace_id = ?",
            (EVENTS[type_][1]["subject"], subject, type_, self.workspace_id),
        ).fetchone()
        return None if row is None else str(row[0])

    def latest_data_remediation_failure(self) -> DataRemediationFailureReceipt | None:
        """The newest recorded remediation failure, for the readback that names it."""

        def operation(connection: sqlite3.Connection) -> Any:
            return connection.execute(
                "SELECT t.text FROM event e JOIN event_text t USING (seq)"
                " WHERE e.type = 'remediation.failed' AND +e.workspace_id = ?"
                " ORDER BY e.occurred_us DESC, e.subject_id DESC LIMIT 1",
                (self.workspace_id,),
            ).fetchone()

        row = self._read(operation)
        return (
            None if row is None else DataRemediationFailureReceipt.read_document(json.loads(row[0]))
        )

    @staticmethod
    def read_data_update_receipt(
        database_path: Path,
        plan_hash: str | None = None,
    ) -> WorkspaceDataUpdateReceipt | None:
        """The receipt of a plan's update, else the newest published; None where there is none.

        A read alone: a folder the log knows as no workspace is given no row for the asking.
        """
        workspace = _workspace_of(database_path)
        if workspace is None:
            return None
        rows = held().read(
            "SELECT e.subject_id, json_extract(e.attrs, '$.receipt_hash') AS receipt_hash, t.text"
            " FROM event e JOIN event_text t USING (seq) WHERE e.type = 'data_update.received'"
            " AND +e.workspace_id = ? AND e.subject_id = coalesce(?, e.subject_id)"
            " ORDER BY json_extract(e.attrs, '$.published_us') DESC, receipt_hash LIMIT 1",
            (workspace, plan_hash),
        )
        if not rows:
            return None
        receipt = WorkspaceDataUpdateReceipt.model_validate_json(rows[0]["text"])
        if (receipt.plan_hash, receipt.content_hash) != tuple(rows[0])[:2]:
            raise ValueError("workspace_data_update.receipt_binding_invalid")
        return cast(WorkspaceDataUpdateReceipt, receipt)

    def publish_data_update_receipt(self, receipt: WorkspaceDataUpdateReceipt) -> None:
        """Publish one immutable completed update receipt per plan identity.

        Args:
            receipt: Immutable receipt to persist.

        Raises:
            ValueError: The plan identity already binds different receipt content.
        """
        document = receipt.model_dump_json()

        def operation(connection: sqlite3.Connection) -> None:
            prior = self._received(connection, "data_update.received", receipt.plan_hash)
            if prior is not None:
                if prior != document:
                    raise ValueError("workspace_data_update.receipt_identity_reused")
                return
            self._record(
                connection,
                "data_update.received",
                receipt.plan_hash,
                {
                    "receipt_hash": receipt.content_hash,
                    "published_us": _us(receipt.completed_at),
                },
                at=receipt.completed_at,
                text=document,
            )

        self._write(operation)

    @staticmethod
    def read_update_retry_after(database_path: Path, request_hash: str) -> datetime | None:
        """A cycle's retry clock, read alone.

        Args:
            database_path: Workspace DuckDB path for maintenance records.
            request_hash: Maintenance request identity used to locate the durable cycle.

        Returns:
            The UTC retry clock, or None when no retry is recorded.

        Raises:
            ValueError: No cycle has the requested request identity.
        """
        rows = held().read(
            "SELECT retry_us FROM maintenance_cycle WHERE workspace_id = ? AND request_hash = ?",
            (_workspace_of(database_path), request_hash),
        )
        if not rows:
            raise ValueError("workspace_data_update.cycle_absent")
        return None if rows[0][0] is None else _at(rows[0][0])

    def cycle(self, cycle_id: str) -> WorkspaceMaintenanceCycle:
        """Reconstruct the durable request, change set and effect state for a cycle.

        Args:
            cycle_id: Durable maintenance cycle identifier.

        Returns:
            The stored cycle with reconstructed typed scope and aware database clocks.

        Raises:
            ValueError: The named cycle does not exist.
        """

        def operation(connection: sqlite3.Connection) -> Any:
            return connection.execute(
                "SELECT request_json, phase, status, change_set_json, effects_json, retry_us,"
                " failure_code, transport_workers, updated_us FROM maintenance_cycle"
                " WHERE workspace_id = ? AND cycle_id = ?",
                (self.workspace_id, cycle_id),
            ).fetchone()

        row = self._read(operation)
        if row is None:
            raise ValueError("workspace maintenance cycle does not exist")
        request_payload = json.loads(str(row[0]))
        recheck = request_payload.get("candidate_recheck")
        data_recheck = request_payload.get("candidate_data_recheck")
        request = WorkspaceMaintenanceRequest(
            market_profile_id=str(request_payload["market_profile_id"]),
            target_market_session=datetime.fromisoformat(
                str(request_payload["target_market_session"])
            ).date(),
            knowledge_cutoff_at=datetime.fromisoformat(str(request_payload["knowledge_cutoff_at"]))
            if request_payload["knowledge_cutoff_at"] is not None
            else None,
            trigger=MaintenanceTrigger(str(request_payload["trigger"])),
            membership_revision=str(request_payload["membership_revision"]),
            data_policy_hash=str(request_payload["data_policy_hash"]),
            feature_policy_hash=str(request_payload["feature_policy_hash"]),
            request_hash=str(request_payload["request_hash"]),
            full_history_listing_ids=tuple(request_payload.get("full_history_listing_ids", ())),
            requested_at=datetime.fromisoformat(str(request_payload["requested_at"]))
            if request_payload.get("requested_at") is not None
            else None,
            candidate_recheck=FeatureCandidateRecheck(
                parent_manifest_revision=str(recheck["parent_manifest_revision"]),
                listing_ids=tuple(recheck["listing_ids"]),
            )
            if recheck is not None
            else None,
            candidate_data_recheck=CandidateDataRecheck(
                prior_onboarding_id=str(data_recheck["prior_onboarding_id"]),
                candidate_manifest_hash=str(data_recheck["candidate_manifest_hash"]),
                qualified_parent_revision=str(data_recheck["qualified_parent_revision"]),
                listing_ids=tuple(data_recheck["listing_ids"]),
                history_start=datetime.fromisoformat(str(data_recheck["history_start"])).date(),
            )
            if data_recheck is not None
            else None,
        )
        change_set = None
        if row[3] is not None:
            payload = json.loads(str(row[3]))

            change_set = MarketDataChangeSet(
                listing_changes=tuple(
                    ListingMarketDataChange.read(item) for item in payload["listing_changes"]
                ),
                spy_correction_start=(
                    datetime.fromisoformat(str(payload["spy_correction_start"])).date()
                    if payload.get("spy_correction_start")
                    else None
                ),
                spy_return_change_sessions=tuple(
                    datetime.fromisoformat(str(value)).date()
                    for value in payload.get("spy_return_change_sessions", ())
                ),
                sector_revision_changed=bool(payload["sector_revision_changed"]),
                membership_additions=tuple(payload["membership_additions"]),
                membership_removals=tuple(payload["membership_removals"]),
                receipt_hashes=tuple(payload["receipt_hashes"]),
                change_set_hash=str(payload["change_set_hash"]),
            )
        return WorkspaceMaintenanceCycle(
            cycle_id=cycle_id,
            request=request,
            phase=MaintenancePhase(str(row[1])),
            status=MaintenanceStatus(str(row[2])),
            market_data_change_set=change_set,
            effect_receipts=tuple(json.loads(str(row[4]))),
            retry_after_at=None if row[5] is None else _at(row[5]),
            failure_code=str(row[6]) if row[6] is not None else None,
            transport_workers=int(row[7]),
            updated_at=_at(row[8]),
        )

    def rebase_moved_since(
        self, market_profile_id: str, *, after: datetime, through: date
    ) -> dict[str, Cells]:
        """Cells owed by cycles admitted after the active Panel's consumption prefix.

        A cancelled or blocked cycle keeps its recorded cells. A later Panel activation
        consumes earlier cycles; a different request must not erase an outstanding obligation.

        Scope is the market profile, so an admitted derived manifest keeps the debt. Admission
        time, rather than the last status update, keeps cancellation of a consumed cycle from
        reviving it. Only requests through the current target can contribute sessions.

        Returns:
            Each listing's union of durable cells, read together without reopening each cycle.
        """
        cursor = after if after.tzinfo is not None else after.replace(tzinfo=UTC)

        def operation(connection: sqlite3.Connection) -> list[tuple[Any, ...]]:
            return connection.execute(
                "SELECT change_set_json FROM maintenance_cycle WHERE workspace_id = ?"
                " AND created_us > ? AND change_set_json IS NOT NULL AND market_profile = ?"
                " AND target_session <= ? ORDER BY created_us, cycle_id",
                (self.workspace_id, _us(cursor), market_profile_id, through.isoformat()),
            ).fetchall()

        owed: dict[str, Cells] = {}
        for (payload,) in self._read(operation):
            for item in json.loads(payload)["listing_changes"]:
                change = ListingMarketDataChange.read(item)
                if change.rebase_moved:
                    owed[change.listing_id] = gathered_cells(
                        owed.get(change.listing_id, ()), change.rebase_moved
                    )
        return owed

    def latest_cycle(
        self, market_profile_id: str, *, completed: bool = False
    ) -> WorkspaceMaintenanceCycle | None:
        """Resolve the most recently updated cycle for one market profile.

        Args:
            market_profile_id: Workspace market profile identifier.
            completed: Consider only completed cycles.

        Returns:
            The latest matching cycle, or None where that profile has none.
        """

        def operation(connection: sqlite3.Connection) -> str | None:
            status = " AND status = 'completed'" if completed else ""
            latest = connection.execute(
                "SELECT cycle_id FROM maintenance_cycle WHERE workspace_id = ?"
                f" AND market_profile = ?{status} ORDER BY updated_us DESC, cycle_id DESC LIMIT 1",
                (self.workspace_id, market_profile_id),
            ).fetchone()
            return None if latest is None else str(latest[0])

        cycle_id = self._read(operation)
        return self.cycle(cycle_id) if cycle_id is not None else None

    def reconcile_stale_running_cycles(
        self,
        market_profile_id: str,
        *,
        observed_at: datetime,
        stale_after: timedelta = timedelta(seconds=30),
    ) -> tuple[str, ...]:
        """Terminalize orphaned cycles before a new process starts work.

        The caller must already hold the workspace writer lease. That excludes
        a still-live prior process; age is therefore used only to avoid
        rewriting a cycle that was admitted moments before the same process
        finished composition.
        """
        if observed_at.tzinfo is None or observed_at.utcoffset() is None:
            raise ValueError("stale-cycle observation must be timezone-aware")
        if stale_after.total_seconds() <= 0:
            raise ValueError("stale-cycle threshold must be positive")

        def operation(connection: sqlite3.Connection) -> tuple[str, ...]:
            stale = connection.execute(
                "SELECT cycle_id, phase FROM maintenance_cycle WHERE workspace_id = ?"
                " AND status = 'running' AND updated_us < ? AND market_profile = ?"
                " ORDER BY cycle_id",
                (self.workspace_id, _us(observed_at - stale_after), market_profile_id),
            ).fetchall()
            for cycle_id, phase in stale:  # its last step keeps the hour it was taken at
                self._record(
                    connection,
                    "maintenance.moved",
                    str(cycle_id),
                    {
                        "phase": phase,
                        "status": MaintenanceStatus.BLOCKED.value,
                        "failure_code": WORKER_LOST,
                    },
                    at=observed_at,
                )
            return tuple(str(cycle_id) for cycle_id, _ in stale)

        return self._write(operation)


def changes_of_a_day(
    noted: Sequence[tuple[Mapping[str, Any], datetime]], session: date, sold: Collection[str]
) -> list[Mapping[str, Any]]:
    """The changes of a list that concern a trading day, the newest first and each once, as it was
    first noted: those taken in the week up to it, and earlier ones that moved a company it sold.
    """
    first: dict[str, tuple[date, datetime, Mapping[str, Any]]] = {}
    for details, at in noted:
        taken_on = date.fromisoformat(details["session"])
        first.setdefault(details["transition_id"], (taken_on, at, details))
    week = session - timedelta(days=7)
    return [
        details
        for taken_on, _, details in sorted(first.values(), key=lambda one: one[:2], reverse=True)
        if taken_on <= session
        and (taken_on > week or not {*details["joined"], *details["left"]}.isdisjoint(sold))
    ]


def _workspace_of(database_path: Path) -> str | None:
    """The id the log knows a workspace's store by; None where it knows none."""
    known: str | None = None
    with held().reading() as connection:
        known = workspace_of(connection, database_path.resolve().parent)
    return known
