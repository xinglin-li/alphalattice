"""Resumable normal maintenance for one completed full-US research universe.

Initial ten-year qualification and routine refresh deliberately have different
owners. This module never rebuilds a candidate universe or replays historical
quality gates: it advances a frozen quality-filtered manifest with a bounded
45-day raw overlap and action-admission check per listing.
"""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Callable, Generator, Iterable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, ExitStack, contextmanager, nullcontext
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from functools import partial
from sys import getsizeof
from typing import TYPE_CHECKING, Any, Final, NamedTuple, Protocol, cast

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc

from alphalattice.capabilities.domain_contracts.spans import span
from alphalattice.control.observation_runtime.telemetry.process_metrics import (
    RuntimeCapacityRequest,
    resident_memory_pressure,
    runtime_machine_capacity,
)
from alphalattice.foundation.market_data_ops.publication.projection import action_set_hash
from alphalattice.foundation.market_data_ops.runtime.diagnostics import (
    RestatementObservationReceipt,
    audit_bounded_restatements,
)
from alphalattice.foundation.market_data_ops.runtime.refresh import (
    MAXIMUM_PROVIDER_WINDOW_DAYS,
    RefreshWindow,
    normal_refresh_plan,
)
from alphalattice.foundation.market_data_ops.sources.contracts import (
    FailureEvidence,
)
from alphalattice.foundation.market_data_ops.sources.manifest import (
    ManifestListing,
    UniverseManifest,
)
from alphalattice.foundation.market_data_ops.sources.price_integrity import (
    PriceActionIntegritySentinelReport,
    TradingSessionAuthority,
    evaluate_price_action_integrity_sentinels,
    refused_rows_signature,
)
from alphalattice.foundation.market_data_ops.sources.providers import (
    DEFERRED_PROVIDER_CODES,
    ConflictingSessionRowsError,
    HistoricalHydrationProvider,
    HydrationEvidence,
    MarketDataProvider,
    ProviderFetchError,
    fetches_locally,
)
from alphalattice.foundation.market_data_ops.sources.sanitization import (
    CorruptedPayload,
    SanitizedBatch,
    sanitize_payload,
)
from alphalattice.foundation.market_data_ops.storage import market_snapshots
from alphalattice.foundation.market_data_ops.storage.action_audit import (
    ADJUSTMENT_SEGMENTS,
    PRECISION_KEPT,
    ActionAuditObservation,
    AdjustedAppendScale,
)
from alphalattice.foundation.market_data_ops.storage.company_audits import ActionAuditReceipt
from alphalattice.foundation.market_data_ops.storage.duckdb import (
    ActionAuditScopeInsufficient,
    CurrentUniverseMaintenanceListing,
    MarketDataRepository,
    ProviderAdjustedSeriesRevision,
    market_update,
)
from alphalattice.foundation.market_data_ops.storage.rebase import (
    PRICES,
    RAW_REBASES,
    RawBarRebase,
    last_bar_per_session,
    rebase_changes,
    rebase_disclosure,
    recognize,
    recorded,
    standing,
)
from alphalattice.kernel.clock import observation_time
from alphalattice.kernel.execution import ExecutionStopped, execution_port, stop_reason
from alphalattice.kernel.identity import identity_blake3, tagged_blake3
from alphalattice.kernel.resources import ProcessCapacityError

if TYPE_CHECKING:
    from duckdb import DuckDBPyConnection


class CurrentUniverseMaintenanceStatus(StrEnum):
    """Durable outcome of a bounded maintenance run."""

    RUNNING = "running"
    DEFERRED = "deferred"
    COMPLETED = "completed"


class MutationGate(Protocol):
    """Serialize store mutations while allowing bounded retained work."""

    def run(self, operation, /, *args, **kwargs) -> Any:
        """Apply one store mutation under the gate."""
        ...

    def hold(self) -> AbstractContextManager[None]:
        """Retain the mutation gate across a bounded unit."""
        ...


@dataclass(frozen=True)
class CurrentUniverseMaintenanceOutcome:
    """Durable progress and listing changes for one maintenance operation."""

    maintenance_id: str
    status: CurrentUniverseMaintenanceStatus
    listings: int
    updated: int
    failed: int
    failure_code: str | None = None
    listing_changes: tuple[dict[str, object], ...] = ()


CURRENT_UNIVERSE_MAINTENANCE_POLICY_ID = (
    "current-universe-maintenance:raw-action-provider-adjusted:typed-audit-scope"
)
NON_RETRYABLE_MAINTENANCE_FAILURE_CODES = (
    "data.incremental_gap_approval_required",
    "data.listing_attempt_budget_exhausted_after_interruption",
)


def current_universe_maintenance_id(
    manifest: UniverseManifest,
    *,
    as_of_session: date,
    authorized_full_history_listing_ids: tuple[str, ...] = (),
) -> str:
    """Derive a stable ID from manifest, as-of session, policy, and authorization."""
    payload = "|".join(
        (
            manifest.revision_sha256,
            as_of_session.isoformat(),
            CURRENT_UNIVERSE_MAINTENANCE_POLICY_ID,
            ",".join(sorted(set(authorized_full_history_listing_ids))),
        )
    )
    return tagged_blake3(identity_blake3(payload.encode("utf-8")))


_Chunk = list[CurrentUniverseMaintenanceListing]
_Job = tuple[CurrentUniverseMaintenanceListing, ManifestListing, pa.Table, date]


def chunk_apply_at(provider: object, chunk_size: int) -> int:
    """The arrivals a fetch chunk applies at. A network fetch writes its first half while the
    rest arrive; a provider that fetches locally delivers the whole chunk sooner than a batch's
    fixed write cost, so its chunk applies as one transaction."""
    return chunk_size if fetches_locally(provider) else (chunk_size + 1) // 2


_Ready = tuple[
    CurrentUniverseMaintenanceListing, ManifestListing, pa.Table, date, HydrationEvidence
]


def _evidence_bytes(items: Sequence[object]) -> int:
    """A fetched surface's bytes: its first item measured with its values, times its count."""
    if not items:
        return 0
    first = items[0]
    values = first.values() if isinstance(first, Mapping) else vars(first).values()
    item = getsizeof(first) + sum(getsizeof(value) for value in values)
    return getsizeof(items) + item * len(items)


def held_bytes(ready: Sequence[_Ready]) -> int:
    """What arrivals hold until their apply, each counted once: a listing's stored history and
    its fetched evidence, its bars, actions and adjusted closes."""
    return sum(
        existing.nbytes
        + _evidence_bytes(evidence.daily_rows)
        + _evidence_bytes(evidence.actions)
        + _evidence_bytes(evidence.adjusted_closes)
        for _item, _listing, existing, _start, evidence in ready
    )


def carried_admitted(held: int) -> bool:
    """Whether the Host's memory meter admits holding `held` bytes of arrivals until one apply:
    within the share of available memory a runtime plan admits by default, and the meter not
    reading short. An unreadable capacity admits nothing."""
    try:
        available = runtime_machine_capacity().available_memory_bytes
    except ProcessCapacityError:
        return False
    admitted = available * RuntimeCapacityRequest().maximum_memory_fraction
    return held <= admitted and not resident_memory_pressure()


class _Before(NamedTuple):
    """A listing's reads before its writes: its actions and its last adjusted session from
    `audit_start` on."""

    listing_id: str
    audit_start: date


class _Write(NamedTuple):
    """A listing's bars to write, under its ingestion id, with the rebases they carry."""

    batch: SanitizedBatch
    ingestion_id: str
    rebases: tuple[RawBarRebase, ...]
    observed_at: datetime
    settled: date | None = None
    provisional: date | None = None


class _Written(NamedTuple):
    """A listing's read after its write: its bars from `start`, its write's first session, as
    the write left them (or as they stand, when it wrote none)."""

    listing_id: str
    start: date


class _Refused(Exception):
    """The listings, by id, that cannot finish in their transaction: it rolls back whole, and
    the rest of its batch is applied again without them."""


class _AuditOwed(_Refused):
    """A listing whose short refresh disagrees with its stored history: its transaction rolls
    back whole, so nothing it wrote stands before its whole history is read (`_audited`)."""


def _acted(actions: Iterable[Any]) -> set[tuple[object, ...]]:
    """What each corporate action says, whoever observed it."""
    return {
        (a.effective_date, a.action_kind, a.cash_amount, a.new_shares_per_old_share)
        for a in actions
    }


class _Audit(NamedTuple):
    """A listing's audit, and the session its adjusted closes are read from after it."""

    observation: ActionAuditObservation
    start: date


class _Finished(NamedTuple):
    """A listing's reads after its audit."""

    revision: ProviderAdjustedSeriesRevision | None
    adjusted_sessions: pa.Array
    actions: tuple[object, ...]
    rebases: tuple[RawBarRebase, ...]


class _Updated(NamedTuple):
    """A listing's finished refresh: the session its bars reach and its change document."""

    listing_id: str
    raw_through: date
    change_document: dict[str, object]


_MOVED_SESSIONS: Final = {
    "new_sessions": "new_session_start",
    "raw_correction_sessions": "raw_correction_start",
    "adjusted_return_change_sessions": None,
}
"""The sessions a change moved, by the entry that names them, and the entry of the first."""
_DISCLOSED_ONCE: Final = (
    "newest_bar_settled",
    PRECISION_KEPT,
    ADJUSTMENT_SEGMENTS,
    RAW_REBASES,
)
"""What only the run that wrote a price can say of it."""


def joined_change(told: Mapping[str, Any] | None, found: dict[str, object]) -> dict[str, object]:
    """A listing's change over a stop: what an earlier run told and what this one found.

    Nothing says whether the earlier run's prices were written. Where they were not, this run finds
    all of what was told; where they were, it finds only what moved since. The sessions of both
    are the change in either case, and a session new to one is new.
    """
    if told is None:
        return found
    joined = {name: told[name] for name in _DISCLOSED_ONCE if name in told} | found
    sessions = {
        name: {str(day) for one in (told, found) for day in cast("list[str]", one.get(name) or ())}
        for name in _MOVED_SESSIONS
    }
    sessions["raw_correction_sessions"] -= sessions["new_sessions"]
    for name, first in _MOVED_SESSIONS.items():
        days = sorted(sessions[name])
        joined[name] = days
        if first is not None:
            joined[first] = days[0] if days else None
    actions = [
        str(one["action_correction_start"])
        for one in (told, found)
        if one.get("action_correction_start")
    ]
    joined["action_correction_start"] = min(actions, default=None)
    return joined


_Steps = Generator[_Before | _Write | _Written | _Audit | _Updated, Any, str]
"""A listing's hydration: it asks for its reads (`_Before`), receiving its actions and last
adjusted session, for its bar write when it has bars to write (`_Write`), receiving its counts,
for its bars after the write (`_Written`), receiving them, then for its audit (`_Audit`),
receiving receipt, counts and its reads after it, then to be marked updated (`_Updated`)."""


@dataclass
class CurrentUniverseMaintenance:
    """Advance one frozen full-universe manifest without publishing snapshots.

    Every listing is an independently durable unit. A crash after a raw upsert
    can repeat a fetch, but the upsert and action revisions remain idempotent;
    a terminal ``UPDATED`` or ``FAILED`` unit is never fetched again for the
    same manifest and as-of session.
    """

    store: MarketDataRepository
    manifest: UniverseManifest
    provider: MarketDataProvider
    as_of_session: date
    retry_budget: int = 2
    full_audit_listing_ids: frozenset[str] = frozenset()
    max_workers: int = 4
    adjusted_tolerance: float = 0.0
    """The data rule's relative precision for stored adjusted closes observed again."""
    adjusted_append_scale: AdjustedAppendScale | None = None
    """The maintenance coordinator's proof for a rolling append with unchanged history."""
    rebase_agreement: tuple[float, float] = (0.0, 0.0)
    """The data rule's agreement (relative, absolute) for stored bars a split rescales."""
    provider_series: bool = False
    """Whether the workspace's features read the provider's adjusted series, so the returns that
    series moved are what a refresh reports; else the returns the stored rows moved."""
    chunk_size: int = 25
    maximum_listing_attempts: int = 2
    full_history_required_listing_ids: frozenset[str] = frozenset()
    authorization_identity_listing_ids: frozenset[str] = frozenset()
    retry_grants: Mapping[str, tuple[str, datetime]] = field(default_factory=dict)
    """Elapsed waits granting failed listings one attempt past the attempt budget.

    Listing -> (execution receipt of the confirmed ``wait_for_provider_recovery``
    decision, the wait instant that elapsed). The store records a grant on
    the listing's row when it reopens the unit, holds it across batches and
    restarts, and the attempt consumes it; the same wait never grants
    twice. Not part of the operation's identity.
    """

    trading_session_authority: TradingSessionAuthority | None = None
    """The qualified exchange-session axis, resolved and injected by the Host.

    Deliberately injected rather than materialized here. Resolving a calendar is
    a qualification act, and a refresh runner that built its own axis would be
    quarantining listings against a calendar nobody qualified. Absent, session
    membership is simply not judged; the dividend invariants still run.
    """

    mutation_gate: MutationGate | None = None
    progress_sink: Callable[[object], object] | None = None

    def __post_init__(self) -> None:
        """Validate the frozen manifest, provider, and bounded work policy."""
        if ":research-whitelist:" not in self.manifest.manifest_id:
            raise ValueError("routine maintenance requires a quality-filtered research manifest")
        if self.provider.name != self.manifest.profile.provider:
            raise ValueError("maintenance provider is not bound to research manifest")
        if self.retry_budget < 1 or self.retry_budget > 3:
            raise ValueError("maintenance retry_budget must be between 1 and 3")
        if self.max_workers not in {1, 2, 4}:
            raise ValueError("maintenance workers must follow the qualified 4 -> 2 -> 1 policy")
        if self.chunk_size != 25:
            raise ValueError("maintenance network chunk size is fixed at 25")
        if self.maximum_listing_attempts != 2:
            raise ValueError("maintenance listing attempts are fixed at two")
        manifest_listing_ids = {item.listing_id for item in self.manifest.listings}
        if not self.full_audit_listing_ids <= manifest_listing_ids:
            raise ValueError("full-audit authorization is outside the research manifest")
        if not self.full_history_required_listing_ids <= manifest_listing_ids:
            raise ValueError("full-history requirement is outside the research manifest")
        if not self.authorization_identity_listing_ids <= manifest_listing_ids:
            raise ValueError("full-history authorization identity is outside the manifest")
        if self.full_history_required_listing_ids & self.full_audit_listing_ids:
            raise ValueError("full-history requirement cannot also be authorized")
        if not set(self.retry_grants) <= manifest_listing_ids:
            raise ValueError("retry grant is outside the research manifest")
        authorization_identity = (
            self.authorization_identity_listing_ids or self.full_audit_listing_ids
        )
        self.maintenance_id = current_universe_maintenance_id(
            self.manifest,
            as_of_session=self.as_of_session,
            authorized_full_history_listing_ids=tuple(sorted(authorization_identity)),
        )
        self._admitted = False
        self._newest_read: dict[str, datetime] = {}
        """When each prepared listing's newest stored bar was first read as it stands."""
        self._provisional: dict[str, date] = {}
        """Each prepared listing's stored bar its source had not settled when it was read."""

    @contextmanager
    def _retained(self) -> Iterator[None]:
        """One database instance for a bounded unit of this runner's work.

        Holds the single-writer gate for the whole unit and keeps the store's
        database open across the unit's reads and short transactions, so each
        of them costs a cursor rather than an instance open, a metadata read
        and a checkpoint. Every transaction inside still begins and ends on its
        own; the unit is never one transaction. A unit ends before a Provider
        fetch begins and starts again after it, so no connection or gate is
        held across a network wait.
        """
        gate = self.mutation_gate.hold() if self.mutation_gate is not None else nullcontext()
        with gate, self.store.database.retain(read_only=False):
            yield

    def admit(self, *, observed_at: datetime) -> None:
        """Admit the operation and any authorized prefix into durable store state."""
        # Admission is idempotent durable state that a bounded ``run`` cannot
        # change; a runner kept across runs need not repeat the schema bootstrap
        # and the staged listing upsert (about 0.24 s and a checkpoint per run
        # on a 472-name manifest). The marker is the last statement, so an
        # exception or an incomplete prefix seed leaves the next run repeating
        # the whole path; a fresh runner always re-admits from the store.
        if self._admitted:
            return
        self._mutate(
            self.store.admit_current_universe_maintenance,
            self.manifest,
            maintenance_id=self.maintenance_id,
            as_of_session=self.as_of_session,
            observed_at=observed_at,
        )
        authorization_ids = tuple(sorted(self.full_audit_listing_ids))
        if authorization_ids:
            base_maintenance_id = current_universe_maintenance_id(
                self.manifest,
                as_of_session=self.as_of_session,
            )
            self._mutate(
                self.store.seed_current_universe_maintenance_verified_prefix,
                source_maintenance_id=base_maintenance_id,
                target_maintenance_id=self.maintenance_id,
                excluded_listing_ids=authorization_ids,
                observed_at=observed_at,
            )
        self._admitted = True

    @market_update(lambda runner: runner.store)
    def run(
        self,
        *,
        observed_at: datetime | None = None,
        work_budget: int | None = None,
        before_fetch: Callable[[], object] | None = None,
        after_fetch: Callable[[], object] | None = None,
    ) -> CurrentUniverseMaintenanceOutcome:
        """Advance at most ``work_budget`` complete listing units, then return safely.

        The Provider fetch is this run's network edge. ``before_fetch`` is
        called right before the runner reaches it, so a caller can release
        whatever it retained for its own preflight; ``after_fetch`` is called
        once the run's last fetch is back, so the caller can retain again for
        the rest of the run and its own epilogue. Neither is called by a run
        that fetches nothing.
        """
        now = observed_at or observation_time()
        if now.tzinfo is None:
            raise ValueError("maintenance observed_at must be timezone-aware")
        if self.as_of_session > now.date():
            raise ValueError("maintenance as_of session cannot be in the future")
        if work_budget is not None and work_budget < 1:
            raise ValueError("maintenance work_budget must be positive")
        with self._retained():
            prepared = self._open_run(now, work_budget=work_budget)
        if not isinstance(prepared, tuple):
            return prepared
        chunks, first_jobs = prepared
        # A provider that fetches locally carries its arrivals across chunks to one apply. Each
        # chunk is still prepared, its attempts counted, just before its own fetch. Before a
        # chunk's arrivals join the carry, the meter reads both measured; a carry they would
        # not fit beside applies first, by name, and the chunk starts a new one.
        local = fetches_locally(self.provider)
        carry: list[_Ready] = []
        carry_bytes = 0  # the carry's measured bytes, each chunk's added once as it joins
        ready: list[_Ready] = []
        for index, chunk in enumerate(chunks):
            if index == 0:
                jobs = first_jobs
            else:
                with self._retained():
                    try:
                        jobs = self._prepare_chunk(chunk, observed_at=now)
                    except BaseException:
                        if carry:  # carried arrivals keep what their fetch delivered
                            self._apply_batch(carry, now=now)
                        raise
            if before_fetch is not None:
                before_fetch()
            systemic_failure: str | None = None
            last_chunk = index == len(chunks) - 1
            pool = execution_port().held_threads("universe-refresh", workers=self.max_workers)
            futures = {}
            try:
                for item, listing, existing, audit_start in jobs:
                    future = pool.submit(
                        self._fetch_with_retry,
                        listing,
                        audit_start,
                        listing.listing_id not in self.full_audit_listing_ids,
                    )
                    futures[future] = item, listing, existing, audit_start
                pending = set(futures)
                # A network chunk starts writing halfway so the write overlaps its remaining
                # fetches; a local one, and an already finished chunk, apply together.
                apply_at = chunk_apply_at(self.provider, self.chunk_size)
                with ExitStack() as retained:
                    held = False

                    def hold_writer() -> None:
                        nonlocal held
                        if not held:
                            retained.enter_context(self._retained())
                            held = True

                    def apply(batch: list[_Ready]) -> None:
                        nonlocal systemic_failure
                        if batch:
                            hold_writer()
                            deferred = self._apply_batch(batch, now=now)
                            systemic_failure = systemic_failure or deferred

                    def apply_ready() -> None:  # every successful arrival, carried or new
                        nonlocal carry, carry_bytes, ready
                        batch, carry, carry_bytes, ready = carry + ready, [], 0, []
                        apply(batch)

                    while pending:
                        arrivals: list[_Ready] = []
                        try:
                            done = pool.wait_next(pending)
                            pending.difference_update(done)
                            for future in sorted(
                                done, key=lambda each: futures[each][0].listing_id
                            ):
                                item, listing, existing, audit_start = futures[future]
                                try:
                                    arrivals.append(
                                        (item, listing, existing, audit_start, future.result())
                                    )
                                except ProviderFetchError as exc:
                                    if not local:  # a local set keeps its arrivals for one apply
                                        apply_ready()
                                    hold_writer()
                                    systemic_failure = self._fetch_failed(
                                        item, exc, observed_at=now, systemic=systemic_failure
                                    )
                                    self._publish_running(current_item=listing.symbol)
                        except BaseException:
                            # Earlier waits already delivered these listings. The interrupted
                            # wait's arrivals still belong to the normal pending/resume path.
                            apply_ready()
                            raise
                        ready.extend(arrivals)
                        if not local and (len(ready) >= apply_at or not pending):
                            apply_ready()
                        if held and pending and not any(f.done() for f in pending):
                            retained.close()
                            held = False
                    if local:
                        joining = held_bytes(ready)
                        if carry and not carried_admitted(carry_bytes + joining):
                            with span("verify", "maintenance_set_over_memory"):
                                batch, carry, carry_bytes = carry, [], 0
                                apply(batch)
                        carry, carry_bytes, ready = carry + ready, carry_bytes + joining, []
                        if last_chunk or systemic_failure is not None:
                            apply_ready()
                    if after_fetch is not None and (last_chunk or systemic_failure is not None):
                        after_fetch()
                    if not held:
                        retained.enter_context(self._retained())
                    if systemic_failure is not None:
                        self._mutate(
                            self.store.set_current_universe_maintenance_lifecycle,
                            self.maintenance_id,
                            lifecycle="DEFERRED",
                            observed_at=now,
                        )
                        outcome = self._outcome(
                            CurrentUniverseMaintenanceStatus.DEFERRED,
                            failure_code=systemic_failure,
                        )
                        self._publish_progress(
                            outcome,
                            status="FAILED",
                            failure_code=systemic_failure,
                        )
                        return outcome
                    self._publish_running()
                    if last_chunk:
                        return self._close_run(now)
            except BaseException:
                pool.cancel_batch(futures)
                raise
        with self._retained():
            return self._close_run(now)

    def _apply_batch(self, batch: list[_Ready], *, now: datetime) -> str | None:
        """Apply fetched arrivals as one transaction and publish them; the first systemic
        failure code a listing deferred on, if any."""
        with span("write", "listing_maintenance"):
            results = self._apply_listings(batch, observed_at=now)
        self._publish_applied(batch, results)
        deferred = (r.partition(":")[2] for r in results if r.startswith("DEFERRED:"))
        return next(deferred, None)

    def _open_run(
        self, now: datetime, *, work_budget: int | None
    ) -> CurrentUniverseMaintenanceOutcome | tuple[list[_Chunk], list[_Job]]:
        """Admit, reconcile and stage the run; prepare the first chunk before any fetch."""
        self.admit(observed_at=now)
        prior = self.store.current_universe_maintenance_run(self.maintenance_id)
        if prior.lifecycle == "COMPLETED":
            # An audit that fell due after the listing's own refresh reads it once more.
            for listing_id in sorted(self.full_history_required_listing_ids):
                self._mutate(
                    self.store.update_current_universe_maintenance_listing,
                    maintenance_id=self.maintenance_id,
                    listing_id=listing_id,
                    state="PENDING",
                    observed_at=now,
                )
            reopened = self._mutate(
                self.store.requeue_failed_current_universe_maintenance_listings,
                maintenance_id=self.maintenance_id,
                maximum_attempts=self.maximum_listing_attempts,
                excluded_failure_codes=NON_RETRYABLE_MAINTENANCE_FAILURE_CODES,
                retry_grants=self.retry_grants,
                observed_at=now,
            )
            if not (reopened or self.full_history_required_listing_ids):
                outcome = self._outcome(CurrentUniverseMaintenanceStatus.COMPLETED)
                self._publish_progress(outcome, status="REUSED_EXACT")
                return outcome
        listings = self.store.current_universe_maintenance_listings(self.maintenance_id)
        # A pending unit past the budget is exhausted unless its row holds a
        # governed retry grant not yet spent: enqueuing did not spend it, and
        # neither did a batch boundary or a restart in between.
        exhausted = tuple(
            item
            for item in listings
            if item.state == "PENDING"
            and item.attempt_count >= self.maximum_listing_attempts
            and not (item.retry_grant is not None and item.retry_grant.held)
        )
        for item in exhausted:
            self._mutate(
                self.store.update_current_universe_maintenance_listing,
                maintenance_id=self.maintenance_id,
                listing_id=item.listing_id,
                state="FAILED",
                failure_code=("data.listing_attempt_budget_exhausted_after_interruption"),
                observed_at=now,
            )
        self._mutate(
            self.store.set_current_universe_maintenance_lifecycle,
            self.maintenance_id,
            lifecycle="RUNNING",
            observed_at=now,
        )
        if exhausted:
            listings = self.store.current_universe_maintenance_listings(self.maintenance_id)
        pending = [item for item in listings if item.state == "PENDING"]
        self._publish_progress(
            self._outcome(CurrentUniverseMaintenanceStatus.RUNNING, listings=listings)
        )
        if work_budget is not None:
            pending = pending[:work_budget]
        chunks = [
            pending[offset : offset + self.chunk_size]
            for offset in range(0, len(pending), self.chunk_size)
        ]
        first_jobs = self._prepare_chunk(chunks[0], observed_at=now) if chunks else []
        return chunks, first_jobs

    def _prepare_chunk(self, chunk: _Chunk, *, observed_at: datetime) -> list[_Job]:
        """Count the chunk's attempts in one commit before its fetch, reading every history
        there in one statement: an attempt's record moves no bar."""
        jobs: list[_Job] = []
        listing_ids = tuple(dict.fromkeys(item.listing_id for item in chunk))
        with market_snapshots.transaction(self.store.database, listing_ids) as connection:
            with span("read", "listing_raw_history"):
                histories = self.store.raw_bar_tables(
                    dict.fromkeys(listing_ids), through=self.as_of_session, _connection=connection
                )
            self._mutate(
                self.store.begin_current_universe_maintenance_listing_attempt,
                maintenance_id=self.maintenance_id,
                listing_ids=listing_ids,
                observed_at=observed_at,
            )
            self._newest_read |= self.store.bar_read_times(
                {
                    listing: bars["session_date"][-1].as_py()
                    for listing, bars in histories.items()
                    if bars.num_rows
                },
                _connection=connection,
            )
            self._provisional |= self.store.provisional_bars(listing_ids, _connection=connection)
            for item in chunk:
                prepared = self._prepare_listing(
                    item,
                    existing=histories[item.listing_id],
                    observed_at=observed_at,
                    connection=connection,
                )
                if prepared is not None:
                    listing, existing, audit_start = prepared
                    jobs.append((item, listing, existing, audit_start))
        return jobs

    def _close_run(self, now: datetime) -> CurrentUniverseMaintenanceOutcome:
        current = self.store.current_universe_maintenance_listings(self.maintenance_id)
        if any(item.state == "PENDING" for item in current):
            outcome = self._outcome(CurrentUniverseMaintenanceStatus.RUNNING, listings=current)
            self._publish_progress(outcome)
            return outcome
        self._mutate(
            self.store.set_current_universe_maintenance_lifecycle,
            self.maintenance_id,
            lifecycle="COMPLETED",
            observed_at=now,
        )
        outcome = self._outcome(CurrentUniverseMaintenanceStatus.COMPLETED)
        if outcome.failed:
            self._publish_progress(
                outcome,
                status="FAILED",
                failure_code="data.listing_updates_incomplete",
            )
        else:
            self._publish_progress(outcome, status="SUCCEEDED")
        return outcome

    def _prepare_listing(
        self,
        item: CurrentUniverseMaintenanceListing,
        *,
        existing: pa.Table,
        observed_at: datetime,
        connection: DuckDBPyConnection | None = None,
    ) -> tuple[ManifestListing, pa.Table, date] | None:
        """Plan the listing's refresh from `existing`, its stored history through the run's
        session, which its chunk read as it counted the attempt."""
        listing = self._listing(item.listing_id)
        if not existing.num_rows:
            self._record_failure(
                item,
                code="data.maintenance_missing_raw_history",
                observed_at=observed_at,
            )
            return None
        sessions = existing["session_date"]
        refresh_plan = normal_refresh_plan(sessions[-1].as_py(), self.as_of_session)
        if refresh_plan.requires_explicit_approval and (
            listing.listing_id not in self.full_audit_listing_ids
        ):
            self._record_failure(
                item,
                code="data.incremental_gap_approval_required",
                observed_at=observed_at,
            )
            return None
        refresh_start = refresh_plan.fetch_start
        if refresh_start is None:
            raise AssertionError("a listing with raw history must have a refresh start")
        audit_start = (
            sessions[0].as_py()
            if listing.listing_id
            in self.full_audit_listing_ids | self.full_history_required_listing_ids
            else refresh_start
        )
        return listing, existing, audit_start

    def _fetch_with_retry(
        self,
        listing: ManifestListing,
        audit_start: date,
        allow_chunking: bool = True,
        **reading: bool,
    ) -> HydrationEvidence:
        windows = (RefreshWindow(audit_start, self.as_of_session),)
        if allow_chunking:
            planned: list[RefreshWindow] = []
            cursor = audit_start
            while cursor <= self.as_of_session:
                window_end = min(
                    self.as_of_session,
                    cursor + timedelta(days=MAXIMUM_PROVIDER_WINDOW_DAYS - 1),
                )
                planned.append(RefreshWindow(cursor, window_end))
                cursor = window_end + timedelta(days=1)
            windows = tuple(planned)
        parts = tuple(
            self._fetch_window_with_retry(listing, window, **reading) for window in windows
        )
        if len(parts) == 1:
            return parts[0]
        return HydrationEvidence(
            daily_rows=tuple(row for part in parts for row in part.daily_rows),
            actions=tuple(action for part in parts for action in part.actions),
            adjusted_closes=tuple(point for part in parts for point in part.adjusted_closes),
            repaired_sessions=tuple(
                sorted({session for part in parts for session in part.repaired_sessions})
            ),
            provider_policy_hash=self._combined_provider_policy_hash(parts),
            provisional_sessions=parts[-1].provisional_sessions,
        )

    @staticmethod
    def _combined_provider_policy_hash(parts: tuple[HydrationEvidence, ...]) -> str | None:
        identities = {part.provider_policy_hash for part in parts if part.provider_policy_hash}
        if len(identities) > 1:
            raise ProviderFetchError(
                "data.provider_policy_mismatch",
                "chunked hydration used inconsistent provider price policies",
                retryable=False,
            )
        return next(iter(identities), None)

    def _fetch_window_with_retry(
        self,
        listing: ManifestListing,
        window: RefreshWindow,
        **reading: bool,
    ) -> HydrationEvidence:
        for attempt in range(1, self.retry_budget + 1):
            if reason := stop_reason():
                raise ExecutionStopped(reason)
            try:
                return self._fetch_hydration(
                    listing,
                    start=window.start,
                    end=window.end,
                    **reading,
                )
            except ProviderFetchError as exc:
                if reason := stop_reason():
                    raise ExecutionStopped(reason) from exc
                if exc.retryable and attempt < self.retry_budget:
                    exc.backed_off(attempt, self.retry_budget)
                    continue
                raise
        raise AssertionError("bounded maintenance fetch did not return")

    def _apply_listing(self, job: _Ready, *, observed_at: datetime) -> str:
        """Apply one fetched listing in one transaction, then report what it became.

        The batch, its audit and the reads after them commit together, the change they make told
        before the commit and said to be written after it. An exception inside rolls the listing
        back whole, and it is applied again on separate
        commits, where every failure is handled as before. Its attempt was counted before the
        fetch and is not counted again. A listing that disagrees with its stored history is
        read again outside the transaction (`_audited`).
        """
        item, _listing, existing, audit_start, _hydration = job
        apply = partial(self._apply_hydration, job, observed_at=observed_at)
        try:
            with market_snapshots.transaction(self.store.database, [item.listing_id]) as connection:
                results, audits = self._driven(
                    [apply(connection=connection)], connection, observed_at=observed_at
                )
        except _AuditOwed:
            return self._audited(job, observed_at=observed_at)
        except Exception as error:
            rolling = audit_start != existing["session_date"][0].as_py()
            if rolling and isinstance(error.__cause__ or error, ActionAuditScopeInsufficient):
                return self._audited(job, observed_at=observed_at)
            try:
                results, audits = self._driven([apply()], None, observed_at=observed_at)
            except _AuditOwed:
                return self._audited(job, observed_at=observed_at)
        return self._committed([job], results, audits, observed_at=observed_at)[0]

    def _audited(self, job: _Ready, *, observed_at: datetime) -> str:
        """Apply a listing whose short window disagrees with its stored history, from an answer
        that can say whether anything changed.

        A library's repair guesses from the window it is given: alone in a short one, a small
        dividend becomes a hundredfold one. Where it touched the window, the source's own answer
        decides once it brings no action the store lacks, but on a session still to settle. What
        still disagrees did change: the whole history is read, and the change is written and
        recorded from it.
        """
        item, listing, existing, audit_start, hydration = job
        try:
            if hydration.repaired_sessions:
                own = self._read_again(listing, audit_start, repair=False)
                held = self.store.actions_by_listing((item.listing_id,))[item.listing_id]
                unsettled = self._unsettled_session(item.listing_id, existing)
                if all(new[0] == unsettled for new in _acted(own.actions) - _acted(held)):
                    return self._apply_listing(
                        (item, listing, existing, audit_start, own), observed_at=observed_at
                    )
            first_session = existing["session_date"][0].as_py()
            whole = self._read_again(listing, first_session)
        except ProviderFetchError as exc:
            deferred = self._fetch_failed(item, exc, observed_at=observed_at, systemic=None)
            return f"DEFERRED:{deferred}" if deferred else "FAILED"
        return self._apply_listing(
            (item, listing, existing, first_session, whole), observed_at=observed_at
        )

    def _read_again(
        self, listing: ManifestListing, start: date, **reading: bool
    ) -> HydrationEvidence:
        """One listing's window read whole beside the writer, which waits for it."""
        pool = execution_port().held_threads("universe-write", workers=1)
        return pool.submit(self._fetch_with_retry, listing, start, False, **reading).result()

    def _fetch_failed(
        self,
        item: CurrentUniverseMaintenanceListing,
        exc: ProviderFetchError,
        *,
        observed_at: datetime,
        systemic: str | None,
    ) -> str | None:
        """Record a listing's failed fetch; answer the run's systemic failure, now or before."""
        if exc.code in DEFERRED_PROVIDER_CODES:
            self._record_deferred_failure(item, code=exc.code, observed_at=observed_at)
            return systemic or exc.code
        self._record_failure(item, code=exc.code, observed_at=observed_at, exception=exc)
        return systemic

    def _apply_listings(self, ready: list[_Ready], *, observed_at: datetime) -> list[str]:
        """Apply fetched listings in one transaction, their audits as one call.

        Each listing gets what it gets alone (`_apply_listing`): an exception anywhere rolls
        the whole batch back. One that names its listings (`_Refused`) takes them out, and the
        rest is applied again as one; after any other, every listing is applied on its own.
        """
        refused: tuple[str, ...] = ()
        if len(ready) > 1:
            apply = partial(self._apply_hydration, observed_at=observed_at)
            try:
                with market_snapshots.transaction(
                    self.store.database, [job[0].listing_id for job in ready]
                ) as connection:
                    steps = [apply(job, connection=connection) for job in ready]
                    results, audits = self._driven(steps, connection, observed_at=observed_at)
            except _Refused as error:
                refused = error.args
            except Exception:
                pass  # rolled back whole: each listing applies alone below
            else:
                return self._committed(ready, results, audits, observed_at=observed_at)
        rest = [job for job in ready if refused and job[0].listing_id not in refused]
        together = self._apply_listings(rest, observed_at=observed_at) if rest else []
        done = {job[0].listing_id: state for job, state in zip(rest, together, strict=True)}
        return [
            done.get(job[0].listing_id) or self._apply_listing(job, observed_at=observed_at)
            for job in ready
        ]

    def _driven(
        self, steps: list[_Steps], connection: DuckDBPyConnection | None, *, observed_at: datetime
    ) -> tuple[list[str], list[ActionAuditReceipt]]:
        """Run the listings' hydrations, each read and the audit one statement set for all.

        Each listing asks for its reads before its writes, then for its bar write, then for its
        bars after the write, then for its audit; it receives its receipt with the reads after
        the audit, then asks to be marked updated. Every listing's bars are one batch write,
        their bars after it one read, the audits one call and what they changed one event,
        each listing's counts, bars and receipt its own. On
        the caller's transaction an error refuses the whole set; on separate commits
        (`connection` None, one listing) an audit's error goes back into the listing, which
        handles it. Answers what each listing became and the audits, which are told once the
        caller's transaction is committed.
        """
        results: dict[int, str] = {}

        def advance(index: int, answer: object = None, error: Exception | None = None) -> Any:
            try:
                if error is not None:
                    return steps[index].throw(error)
                return next(steps[index]) if answer is None else steps[index].send(answer)
            except StopIteration as stop:
                results[index] = str(stop.value)
                return None

        before = {index: asked for index in range(len(steps)) if (asked := advance(index))}
        read = self._before_reads(before.values(), connection)
        asked = {
            index: request
            for index, before_request in before.items()
            if (request := advance(index, read[before_request.listing_id]))
        }
        writes = {index: request for index, request in asked.items() if isinstance(request, _Write)}
        if writes:
            written = self._mutate(
                self.store._apply_validated_batches,
                self.manifest,
                [(write.batch, write.ingestion_id, write.rebases) for write in writes.values()],
                observed_at=next(iter(writes.values())).observed_at,
                settled={
                    write.batch.bars[0].listing_id: write.settled
                    for write in writes.values()
                    if write.settled is not None
                },
                provisional={
                    write.batch.bars[0].listing_id: write.provisional
                    for write in writes.values()
                    if write.provisional is not None
                },
                _connection=connection,
            )
            for index, counts in zip(writes, written, strict=True):
                if request := advance(index, counts):
                    asked[index] = request
                else:
                    del asked[index]
        afters = {
            index: asked_for
            for index, asked_for in asked.items()
            if isinstance(asked_for, _Written)
        }
        if afters:
            bars = self.store.raw_bar_tables(
                {request.listing_id: request.start for request in afters.values()},
                through=self.as_of_session,
                _connection=connection,
            )
            for index, after in afters.items():
                if request := advance(index, bars[after.listing_id]):
                    asked[index] = request
                else:
                    del asked[index]
        audits: dict[int, _Audit] = asked
        updates: dict[int, _Updated] = {}

        def audited_once(index: int, request: object) -> None:
            if isinstance(request, _Updated):
                updates[index] = request
            elif request is not None:
                raise RuntimeError("a listing audits once")

        receipts: dict[int, tuple[ActionAuditReceipt, dict[str, int]]] = {}
        if connection is not None and audits:
            try:
                with span("verify", "listing_action_audit"):
                    audited = self._mutate(
                        self.store.complete_action_audit,
                        self.manifest,
                        *(audit.observation for audit in audits.values()),
                        _connection=connection,
                    )
            except ActionAuditScopeInsufficient as error:  # each applies alone, on its commits
                raise _Refused(*error.listings) from error
            receipts = dict(zip(audits, audited, strict=True))
        for index, audit in audits.items() if connection is None else ():
            try:
                with span("verify", "listing_action_audit"):
                    receipts[index] = self._mutate(
                        self.store.complete_action_audit, self.manifest, audit.observation
                    )[0]
            except Exception as exc:  # the listing handles it, alone, on separate commits
                audited_once(index, advance(index, error=exc))
        finished = self._finished_reads(
            {
                audits[index].observation.listing_id: (audits[index].start, receipt.receipt_hash)
                for index, (receipt, _counts) in receipts.items()
            },
            connection,
        )
        refused: list[str] = []
        for index, (receipt, counts) in receipts.items():
            answer = (receipt, counts, finished[receipt.listing_id])
            try:
                audited_once(index, advance(index, answer))
            except _Refused:
                if len(steps) == 1:
                    raise
                refused.append(receipt.listing_id)
        if refused:
            raise _Refused(*refused)
        if updates:
            self._mutate(
                self.store.tell_maintenance_changes,
                tuple(updates.values()),
                maintenance_id=self.maintenance_id,
                observed_at=observed_at,
            )
            for index in updates:
                advance(index)
        ended = [results[index] for index in range(len(steps))]
        return ended, [receipt for receipt, _counts in receipts.values()]

    def _committed(
        self,
        jobs: Sequence[_Ready],
        results: list[str],
        audits: Sequence[ActionAuditReceipt],
        *,
        observed_at: datetime,
    ) -> list[str]:
        """Tell the audits of the listings whose prices are committed, and mark these updated."""
        self._mutate(self.store.audits.seal, audits)
        done = [
            job[0].listing_id for job, one in zip(jobs, results, strict=True) if one == "UPDATED"
        ]
        self._mutate(
            self.store.complete_maintenance_listings,
            done,
            maintenance_id=self.maintenance_id,
            observed_at=observed_at,
        )
        return results

    def _before_reads(
        self, requests: Iterable[_Before], connection: DuckDBPyConnection | None
    ) -> dict[str, tuple[tuple[object, ...], date | None]]:
        """Each listing's actions and its last adjusted session before its writes, one read each:
        the sessions from its audit start, since its audit changes none before it."""
        starts = {request.listing_id: request.audit_start for request in requests}
        if not starts:
            return {}
        actions = self.store.actions_by_listing(list(starts), _connection=connection)
        sessions = self.store._adjusted_sessions_by_listing(
            starts, through=self.as_of_session, _connection=connection
        )
        return {
            listing: (actions[listing], days[-1].item() if len(days := sessions[listing]) else None)
            for listing in starts
        }

    def _finished_reads(
        self, requests: Mapping[str, tuple[date, str]], connection: DuckDBPyConnection | None
    ) -> dict[str, _Finished]:
        """Each audited listing's reads after its audit, one read each: its receipt's series
        revision, the sessions of its adjusted closes from `start`, its actions and this cycle's
        rebases."""
        if not requests:
            return {}
        listings = list(requests)
        revisions = self.store._adjusted_revisions(
            [receipt_hash for _start, receipt_hash in requests.values()], _connection=connection
        )
        sessions = self.store._adjusted_sessions_by_listing(
            {listing: start for listing, (start, _hash) in requests.items()},
            through=self.as_of_session,
            _connection=connection,
        )
        actions = self.store.actions_by_listing(listings, _connection=connection)
        rebases = self._rebases(listings, connection)
        return {
            listing: _Finished(
                revision=revisions[receipt_hash],
                adjusted_sessions=pa.array(sessions[listing], pa.date32()),
                actions=actions[listing],
                rebases=tuple(each for each in rebases if each.listing_id == listing),
            )
            for listing, (_start, receipt_hash) in requests.items()
        }

    def _apply_hydration(
        self,
        job: _Ready,
        *,
        observed_at: datetime,
        connection: DuckDBPyConnection | None = None,
    ) -> _Steps:
        item, listing, existing, audit_start, hydration = job
        try:
            batch = sanitize_payload(
                self.manifest,
                self.provider.name,
                {listing.symbol: hydration.daily_rows},
                (listing.symbol,),
            )
            raw_through = max(bar.session_date for bar in batch.bars)
        except (CorruptedPayload, KeyError, ValueError) as exc:
            self._record_failure(
                item,
                code="data.sanitizer.corrupted_payload",
                observed_at=observed_at,
                exception=exc,
                row_count=len(hydration.daily_rows),
                rejected_history=hydration,
            )
            return "FAILED"
        # The Host's qualified calendar can refuse a bar before any market data is written.
        sentinel_report = self._price_action_sentinel(batch)
        if (code := sentinel_report.refusal_code) is not None:
            self._record_failure(
                item,
                code=code,
                observed_at=observed_at,
                refused_rows=refused_rows_signature(sentinel_report, batch.bars, batch.actions),
            )
            return "FAILED"
        if raw_through < self.as_of_session:
            # A source that stops short of the session admits nothing it has not verified: a
            # departing member keeps its verified prefix and discloses the rest as its missing
            # tail; a listing that stays keeps the stop, named with its last bar.
            self._record_failure(
                item,
                code="data.maintenance_stale_payload",
                observed_at=observed_at,
                last_bar=raw_through,
            )
            return "FAILED"
        before_bars = last_bar_per_session(existing)
        before_actions, before_adjusted_through = yield _Before(item.listing_id, audit_start)
        rolling = audit_start != existing["session_date"][0].as_py()
        if (
            rolling
            and not _acted(hydration.actions) <= _acted(before_actions)
            and min(hydration.repaired_sessions, default=date.max)
            <= existing["session_date"][-1].as_py()
        ):  # a new action the library's repair may have made up: the whole history says
            raise _AuditOwed(item.listing_id)
        batch = self._standing(batch, before_bars, before_actions)  # a re-rounded rescale stands
        # Pure pre-admission observation: how the candidate batch disagrees with
        # already-qualified history, by content identity, before qualification
        # decides anything. It never writes; ``apply_validated_batch`` below
        # remains the only explicit qualification act.
        candidate_sessions = tuple(bar.session_date for bar in batch.bars)
        restatement_observation = audit_bounded_restatements(
            candidate_bars=batch.bars,
            qualified_bars=existing,
            provider=self.provider.name,
            listing_scope=(item.listing_id,),
            session_scope_start=min(candidate_sessions),
            session_scope_end=max(candidate_sessions),
        )
        settled = self._settled_session(
            item.listing_id,
            before_bars,
            restatement_observation,
            {action[0] for action in _acted(hydration.actions) ^ _acted(before_actions)},
        )
        # A restated price is known before any write, so its whole history is read first: a
        # current row never changes without the change document and the dependency impact its
        # audit publishes. Action, adjusted-series and audit-scope corrections are not knowable
        # here and keep their post-audit check. The newest row its source settled since it was
        # read is no restatement: it was never the source's final word.
        if restatement_observation.price_corrections and settled is None and rolling:
            raise _AuditOwed(item.listing_id)
        write, waits = self._bars_to_write(
            batch, existing, hydration, before_actions, observed_at,
            ingestion_id=f"{self.maintenance_id}:refresh:{listing.listing_id}",
        )  # fmt: skip
        if write is not None:
            write = write._replace(
                settled=settled, provisional=next(iter(hydration.provisional_sessions), None)
            )
        write_counts = (yield write) if write is not None else {}
        return (
            yield from self._audit_and_finish(
                item,
                listing=listing,
                raw_through=raw_through,
                observed_at=observed_at,
                hydration=hydration,
                audit_start=audit_start,
                written_from=min(candidate_sessions),
                before_bars=before_bars,
                before_actions=before_actions,
                before_adjusted_through=before_adjusted_through,
                write_counts=write_counts,
                sentinel_report=sentinel_report,
                restatement_observation=restatement_observation,
                connection=connection,
                waits=waits,
                settled=settled,
            )
        )

    def _unsettled_session(self, listing_id: str, before: pa.Table) -> date | None:
        """The listing's newest stored session while its source may still settle it: its row is
        provisional, or was first read before the next session closed.

        Newest means newest in the workspace, however long it was closed.
        """
        newest: date = before["session_date"][-1].as_py()
        read_at = self._newest_read.get(listing_id)
        if (
            self.trading_session_authority is None
            or read_at is None
            or not (
                self._provisional.get(listing_id) == newest
                or self.trading_session_authority.unsettled(newest, read_at)
            )
        ):
            return None
        return newest

    def _settled_session(
        self,
        listing_id: str,
        before: pa.Table,
        observed: RestatementObservationReceipt,
        acted: set[date],
    ) -> date | None:
        """The listing's unsettled session when this refresh settles it: its row or its corporate
        action moved, and no other stored row's price did. ``acted`` holds each date whose action
        this refresh and the store say differently.

        The settled row has passed the checks a new one passes; any other price correction keeps
        the audit it owes.
        """
        newest = self._unsettled_session(listing_id, before)
        if newest not in acted | {item.session_date for item in observed.corrections} or any(
            item.session_date != newest for item in observed.price_corrections
        ):
            return None
        return newest

    def _bars_to_write(
        self,
        batch: SanitizedBatch,
        stored: pa.Table,
        hydration: HydrationEvidence,
        before: tuple[object, ...],
        observed_at: datetime,
        *,
        ingestion_id: str,
    ) -> tuple[_Write | None, bool]:
        """A refresh's bars to write, none when its new sessions are already stored, and whether
        a rebase waits for the full audit.

        A newly reported split's rebase of the stored bars, within the rule's precision, is
        written whole, from the full history: a rolling refresh that sees one writes only its
        new sessions and waits for the full audit.
        """
        known = {(a.effective_date, a.new_shares_per_old_share) for a in before}  # type: ignore[attr-defined]
        splits = [
            a
            for a in hydration.actions
            if a.action_kind == "SPLIT"
            and a.new_shares_per_old_share not in (None, 1.0)
            and (a.effective_date, a.new_shares_per_old_share) not in known
        ]
        found = recognize(stored, batch.bars, splits, self.rebase_agreement, observed_at)
        rebases, waits = (found[1], False) if found and found[2] else ((), found is not None)
        written = batch.bars
        if rebases and found:
            written = found[0]
        if waits:
            sessions = stored["session_date"]
            seen = pc.is_in(
                pa.array([bar.session_date for bar in written], type=sessions.type),
                value_set=sessions,
            )
            new = pc.indices_nonzero(pc.invert(seen)).to_numpy()
            written = tuple(written[position] for position in new)
        if not written:  # a retry of a waiting rebase: its new sessions are already stored
            return None, waits
        return _Write(
            replace(batch, bars=written), ingestion_id, tuple(rebases), observed_at
        ), waits

    def _standing(
        self, batch: SanitizedBatch, stored: pa.Table, actions: Sequence[object]
    ) -> SanitizedBatch:
        """The batch, each resent bar before a known split that agrees with its stored one as it."""
        known = {a.effective_date for a in actions if a.action_kind == "SPLIT"}  # type: ignore[attr-defined]
        return replace(batch, bars=standing(stored, batch.bars, known, self.rebase_agreement))

    def _rebases(
        self, listing_ids: Sequence[str], connection: DuckDBPyConnection | None
    ) -> tuple[RawBarRebase, ...]:
        """The rebases this cycle wrote for the listings, read back from the store.

        A restart after the bars' commit so still discloses them.
        """
        if connection is not None:
            return recorded(connection, self.store.path, listing_ids, f"{self.maintenance_id}:")
        with self.store.database.read_transaction() as read:
            return recorded(read, self.store.path, listing_ids, f"{self.maintenance_id}:")

    def _price_action_sentinel(self, batch: SanitizedBatch) -> PriceActionIntegritySentinelReport:
        """Run the sentinels against the authority the Host qualified.

        Session membership is judged only when the Host injected a resolved
        axis, and only inside the range that axis covers. ``known_actions``
        stays empty: golden event truth is external evidence a person supplies
        with its own provenance, not a constant a refresh may assert, so
        external anchoring remains pending rather than silently claimed.
        """
        return evaluate_price_action_integrity_sentinels(
            bars=batch.bars,
            actions=batch.actions,
            provider=self.provider.name,
            as_of=self.as_of_session,
            trading_sessions=self.trading_session_authority,
        )

    def _audit_and_finish(
        self,
        item: CurrentUniverseMaintenanceListing,
        *,
        listing: ManifestListing,
        raw_through: date,
        observed_at: datetime,
        hydration: HydrationEvidence,
        audit_start: date,
        written_from: date,
        before_bars: pa.Table,
        before_actions: tuple[object, ...],
        before_adjusted_through: date | None,
        write_counts: dict[str, int],
        sentinel_report: PriceActionIntegritySentinelReport,
        restatement_observation: RestatementObservationReceipt,
        connection: DuckDBPyConnection | None = None,
        waits: bool = False,
        settled: date | None = None,
    ) -> _Steps:
        # The batch wrote only its own sessions: the bars before them are as they were read.
        written = yield _Written(item.listing_id, written_from)
        shared_prefix_length = bisect_left(
            before_bars["session_date"], written_from, key=lambda session: session.as_py()
        )
        bars = pa.concat_tables(
            [before_bars.slice(0, shared_prefix_length), last_bar_per_session(written)]
        )
        first_session = bars["session_date"][0].as_py()
        force_full_audit = waits
        # A correction that moves no price (a late volume print) is written as an ordinary
        # revision: it is no evidence of back-adjusted history, so it asks for no audit and
        # keeps the data rule's precision for the stored adjusted closes.
        prices = {**write_counts, "corrected": 0}
        # So is the newest row its source settled since it was read, its price included.
        if restatement_observation.price_corrections and settled is None:
            prices = write_counts
        adjusted_return_change_sessions: set[date] = set()
        try:
            receipt, audit_counts, finished = yield _Audit(
                self._observation(
                    item,
                    hydration,
                    audit_start,
                    observed_at,
                    prices,
                    append_scale=None
                    if restatement_observation.corrections
                    or write_counts.get("action_inserted")
                    or write_counts.get("action_corrected")
                    else self.adjusted_append_scale,
                    settled=settled,
                    held=before_actions,
                ),
                first_session,
            )
        except ProviderFetchError as exc:
            if connection is not None:
                raise
            if exc.code in DEFERRED_PROVIDER_CODES:
                self._mutate(
                    self.store.record_failures,
                    (
                        FailureEvidence(
                            item.listing_id,
                            self.manifest.profile.market_profile_id,
                            exc.code,
                            first_session,
                            self.as_of_session,
                            observed_at,
                        ),
                    ),
                )
                return f"DEFERRED:{exc.code}"
            self._record_failure(
                item,
                code=exc.code,
                observed_at=observed_at,
                exception=exc if isinstance(exc, ConflictingSessionRowsError) else None,
            )
            return "FAILED"
        except ActionAuditScopeInsufficient as exc:
            if connection is not None:
                raise
            # A rolling payload can be internally valid yet insufficient to
            # reconcile a session-set or same-day action ambiguity.  Escalate
            # exactly once to the already-required full-history hydration;
            # a full payload that remains ambiguous fails closed below.
            if audit_start == first_session:
                self._record_failure(
                    item, code="data.action_audit_invalid", observed_at=observed_at, exception=exc
                )
                return "FAILED"
            force_full_audit = True
        except ValueError as exc:
            if connection is not None:
                raise
            # Programmer errors, unsupported actions, and invalid diagnostics
            # are not authority to spend a full-history Provider budget.
            self._record_failure(
                item, code="data.action_audit_invalid", observed_at=observed_at, exception=exc
            )
            return "FAILED"
        else:
            if finished.revision is not None:
                adjusted_return_change_sessions.update(finished.revision.changed_return_sessions)
        historical_adjusted_change = before_adjusted_through is not None and any(
            session <= before_adjusted_through and session != settled
            for session in adjusted_return_change_sessions
        )
        # A held action the source corrected or withdrew asks for the whole history, but on the
        # session this refresh settles.
        restated_actions = write_counts["action_corrected"] + sum(
            audit_counts[name] for name in ("corrected", "retracted")
        )
        restated_on = {
            action[0]
            for action in _acted(before_actions) - _acted(hydration.actions)
            if action[0] >= audit_start
        }
        needs_full = force_full_audit or (
            audit_start != first_session
            and (
                prices["corrected"] > 0
                or (restated_actions > 0 and restated_on != {settled})
                or historical_adjusted_change
            )
        )
        if needs_full and connection is not None:
            # Its accepted history stays as it was until the whole history is read. One already
            # read whole applies again on separate commits.
            raise (_AuditOwed if audit_start != first_session else _Refused)(item.listing_id)
        if needs_full:
            try:
                hydration = self._read_again(listing, first_session)
                full_batch = sanitize_payload(
                    self.manifest,
                    self.provider.name,
                    {listing.symbol: hydration.daily_rows},
                    (listing.symbol,),
                )
                sentinel_report = self._price_action_sentinel(full_batch)
                if (code := sentinel_report.refusal_code) is not None:
                    self._record_failure(
                        item,
                        code=code,
                        observed_at=observed_at,
                        refused_rows=refused_rows_signature(
                            sentinel_report, full_batch.bars, full_batch.actions
                        ),
                    )
                    return "FAILED"
                full, _ = self._bars_to_write(
                    self._standing(full_batch, bars, before_actions), bars, hydration,
                    before_actions, observed_at,
                    ingestion_id=f"{self.maintenance_id}:full:{listing.listing_id}",
                )  # fmt: skip
                full_counts = (
                    {}
                    if full is None
                    else self._mutate(
                        self.store.apply_validated_batch,
                        self.manifest,
                        full.batch,
                        ingestion_id=full.ingestion_id,
                        observed_at=full.observed_at,
                        rebases=full.rebases,
                    )
                )
                keys = set(write_counts) | set(full_counts)
                write_counts = {k: write_counts.get(k, 0) + full_counts.get(k, 0) for k in keys}
                receipt, audit_counts = self._mutate(
                    self.store.complete_action_audit,
                    self.manifest,
                    self._observation(item, hydration, first_session, observed_at, write_counts),
                )[0]
                audit_start = first_session
                shared_prefix_length = 0  # the full refresh may have changed old bars
                bars = last_bar_per_session(
                    self.store.raw_bar_tables({item.listing_id: None}, through=self.as_of_session)[
                        item.listing_id
                    ]
                )
                finished = self._finished_reads(
                    {item.listing_id: (bars["session_date"][0].as_py(), receipt.receipt_hash)}, None
                )[item.listing_id]
                if finished.revision is not None:
                    adjusted_return_change_sessions.update(
                        finished.revision.changed_return_sessions
                    )
            except ProviderFetchError as exc:
                if exc.code in DEFERRED_PROVIDER_CODES:
                    self._record_deferred_failure(item, code=exc.code, observed_at=observed_at)
                    return f"DEFERRED:{exc.code}"
                self._record_failure(
                    item,
                    code=exc.code
                    if isinstance(exc, ConflictingSessionRowsError)
                    else "data.full_history_audit_failed",
                    observed_at=observed_at,
                    exception=exc,
                )
                return "FAILED"
            except (CorruptedPayload, ValueError) as exc:
                self._record_failure(
                    item,
                    code="data.full_history_audit_failed",
                    observed_at=observed_at,
                    exception=exc,
                    row_count=len(hydration.daily_rows),
                    rejected_history=hydration,
                )
                return "FAILED"
        raw_sessions = bars["session_date"]
        adjusted_sessions = finished.adjusted_sessions
        if (
            len(adjusted_sessions) != len(raw_sessions)
            or not pc.all(pc.is_in(adjusted_sessions, value_set=raw_sessions), min_count=0).as_py()
        ):
            self._record_failure(
                item,
                code="data.provider_adjusted_series_incomplete",
                observed_at=observed_at,
            )
            return "FAILED"
        found = self._change_document(
            listing_id=item.listing_id,
            before_bars=before_bars,
            after_bars=bars,
            shared_prefix_length=shared_prefix_length,
            before_actions=before_actions,
            after_actions=finished.actions,
            audit_start=audit_start,
            provider_receipt_hash=receipt.receipt_hash,
            action_set_hash_value=receipt.action_set_hash,
            raw_evidence_hash=receipt.raw_evidence_hash,
            mapping_revision=receipt.mapping_revision,
            adjusted_diagnostic_max_bps=receipt.max_adjusted_close_difference_bps,
            provider_moved=adjusted_return_change_sessions if self.provider_series else None,
            disclosed=audit_counts,
            provider_policy_hash=hydration.provider_policy_hash,
            provider_repaired_sessions=hydration.repaired_sessions,
            sentinel_report=sentinel_report,
            restatement_observation=restatement_observation,
            observed_at=observed_at,
            rebases=finished.rebases,
            settled=settled,
            settled_read_at=self._newest_read.get(item.listing_id),
            provisional=hydration.provisional_sessions,
        )
        yield _Updated(item.listing_id, raw_through, joined_change(item.told_change, found))
        return "UPDATED"

    def _fetch_hydration(
        self,
        listing: ManifestListing,
        *,
        start: date,
        end: date,
        **reading: bool,
    ) -> HydrationEvidence:
        if isinstance(self.provider, HistoricalHydrationProvider):
            return self.provider.fetch_hydration(
                listing_id=listing.listing_id,
                provider_symbol=listing.provider_symbol,
                start=start,
                end=end,
                **reading,
            )
        payload = self.provider.fetch_daily((listing.provider_symbol,), start=start, end=end)
        try:
            rows = tuple(payload[listing.provider_symbol])
        except KeyError as exc:
            raise ProviderFetchError(
                "data.symbol_mismatch", "provider omitted the requested symbol", retryable=False
            ) from exc
        return HydrationEvidence(
            daily_rows=rows,
            actions=tuple(
                self.provider.fetch_action_history(
                    listing_id=listing.listing_id,
                    provider_symbol=listing.provider_symbol,
                    start=start,
                    end=end,
                )
            ),
            adjusted_closes=tuple(
                self.provider.fetch_adjusted_close_history(
                    listing_id=listing.listing_id,
                    provider_symbol=listing.provider_symbol,
                    start=start,
                    end=end,
                )
            ),
        )

    def _observation(
        self,
        item: CurrentUniverseMaintenanceListing,
        hydration: HydrationEvidence,
        start: date,
        observed_at: datetime,
        write_counts: Mapping[str, int],
        *,
        append_scale: AdjustedAppendScale | None = None,
        settled: date | None = None,
        held: Sequence[Any] = (),
    ) -> ActionAuditObservation:
        """The listing's audit observation from `start`; the data rule's precision may keep
        stored adjusted closes only while this run corrected no raw bar."""
        return ActionAuditObservation(
            listing_id=item.listing_id,
            provider=self.provider.name,
            actions=hydration.actions,
            adjusted_closes=hydration.adjusted_closes,
            history_start=start,
            history_end=self.as_of_session,
            observed_at=observed_at,
            adjusted_tolerance=0.0 if write_counts.get("corrected") else self.adjusted_tolerance,
            append_scale=append_scale,
            settled_session=settled,
            settled_actions=tuple(a for a in held if a.effective_date == settled),
        )

    @staticmethod
    def _change_document(
        *,
        listing_id: str,
        before_bars: pa.Table,
        after_bars: pa.Table,
        shared_prefix_length: int,
        before_actions: tuple[object, ...],
        after_actions: tuple[object, ...],
        audit_start: date,
        provider_receipt_hash: str,
        action_set_hash_value: str,
        raw_evidence_hash: str,
        mapping_revision: str,
        adjusted_diagnostic_max_bps: float | None,
        provider_moved: set[date] | None,
        disclosed: Mapping[str, Any],
        provider_policy_hash: str | None,
        provider_repaired_sessions: tuple[date, ...],
        sentinel_report: PriceActionIntegritySentinelReport,
        restatement_observation: RestatementObservationReceipt,
        observed_at: datetime,
        rebases: tuple[RawBarRebase, ...] = (),
        settled: date | None = None,
        settled_read_at: datetime | None = None,
        provisional: tuple[date, ...] = (),
    ) -> dict[str, object]:
        before_sessions = before_bars["session_date"]
        after_sessions = after_bars["session_date"]
        history_start = after_sessions[0].as_py()
        history_end = after_sessions[-1].as_py()
        # The rolling write already carried this exact prefix into the after table.
        before_tail = before_bars.slice(shared_prefix_length)
        after_tail = after_bars.slice(shared_prefix_length)
        tail_sessions = after_tail["session_date"]
        prior = pc.index_in(tail_sessions, value_set=before_tail["session_date"])
        missing = pc.is_null(prior)
        new_sessions = pc.filter(tail_sessions, missing).to_numpy().tolist()
        columns = ("session_date", "volume", *PRICES)
        previous = before_tail.select(columns).take(pc.drop_null(prior))
        shared = after_tail.select(columns).filter(pc.invert(missing))
        different = pc.not_equal(previous["volume"], shared["volume"])
        for price in PRICES:
            different = pc.or_(different, pc.not_equal(previous[price], shared[price]))
        corrected = rebase_changes(
            pc.filter(shared["session_date"], different).to_numpy().tolist(),
            rebases,
            before_sessions,
        )
        before_action_map = {
            (item.effective_date, item.action_kind): asdict(item) for item in before_actions
        }
        after_action_map = {
            (item.effective_date, item.action_kind): asdict(item) for item in after_actions
        }
        action_dates = sorted(
            key[0]
            for key in set(before_action_map) | set(after_action_map)
            if before_action_map.get(key) != after_action_map.get(key)
        )
        # The returns the stored rows moved: a new session's, a corrected close's own and the one
        # after it, and a changed action's. The provider's adjusted series is the audit's alone,
        # unless the workspace's features read it (`provider_series`): its own dates then stand.
        moved = provider_moved
        if moved is None:
            closes_moved = pc.not_equal(previous["close"], shared["close"])
            held = after_sessions.to_numpy()
            restated = set(corrected) & set(
                pc.filter(shared["session_date"], closes_moved).to_numpy().tolist()
            )
            starts = [np.datetime64(day, "D") for day in sorted(restated)]
            after_close = np.searchsorted(held, np.array(starts, "datetime64[D]"), side="right")
            at_action = np.searchsorted(held, np.array(action_dates, "datetime64[D]"))
            reached = np.union1d(after_close, at_action)
            moved = set(held[reached[reached < len(held)]].tolist()) | restated | set(new_sessions)
        return {
            "listing_id": listing_id,
            "new_session_start": new_sessions[0].isoformat() if new_sessions else None,
            "new_sessions": [item.isoformat() for item in new_sessions],
            "raw_correction_start": corrected[0].isoformat() if corrected else None,
            "raw_correction_sessions": [item.isoformat() for item in corrected],
            "action_correction_start": action_dates[0].isoformat() if action_dates else None,
            "adjusted_return_change_sessions": [item.isoformat() for item in sorted(moved)],
            # Stored adjusted closes the provider sent again within the data rule's precision, and a
            # back-adjustment's segments kept in the adjustment-factor form.
            **{
                key: disclosed[key]
                for key in (PRECISION_KEPT, ADJUSTMENT_SEGMENTS)
                if key in disclosed
            },
            **rebase_disclosure(rebases),
            # Why a stored price moved with no audit, and which session is still to settle.
            **(
                {
                    "newest_bar_settled": {
                        "session": settled.isoformat(),
                        "first_read_at": settled_read_at.astimezone(UTC).isoformat(),
                        **{
                            name: [
                                table.filter(pc.equal(table["session_date"], settled))[name][
                                    0
                                ].as_py()
                                for table in (before_tail, after_tail)
                            ]
                            for name in (*PRICES, "volume")
                        },
                    }
                }
                if settled is not None and settled_read_at is not None
                else {}
            ),
            **(
                {"provisional_sessions": [day.isoformat() for day in provisional]}
                if provisional
                else {}
            ),
            "audit_scope": "FULL" if audit_start == history_start else "ROLLING",
            "history_start": history_start.isoformat(),
            "history_end": history_end.isoformat(),
            "window_start": audit_start.isoformat(),
            "provider_receipt_hash": provider_receipt_hash,
            "window_action_hash": action_set_hash(
                item for item in after_actions if item.effective_date >= audit_start
            ),
            "action_set_hash": action_set_hash_value,
            "raw_evidence_hash": raw_evidence_hash,
            "mapping_revision": mapping_revision,
            "adjusted_diagnostic_max_bps": adjusted_diagnostic_max_bps,
            "provider_policy_hash": provider_policy_hash,
            "provider_repaired_sessions": [item.isoformat() for item in provider_repaired_sessions],
            "price_action_sentinel": {
                "report_hash": sentinel_report.report_hash,
                "disposition": sentinel_report.disposition,
                "policy_hash": sentinel_report.policy_hash,
                "input_identity": sentinel_report.input_identity,
                "finding_codes": sorted({item.code for item in sentinel_report.findings}),
            },
            "restatement_observation": {
                "receipt_hash": restatement_observation.receipt_hash,
                "qualified_scope_identity": restatement_observation.qualified_scope_identity,
                "candidate_scope_identity": restatement_observation.candidate_scope_identity,
                "exact_reuse_count": restatement_observation.exact_reuse_count,
                "new_session_count": restatement_observation.new_session_count,
                "qualified_only_count": restatement_observation.qualified_only_count,
                "corrections": [
                    {
                        "listing_id": item.listing_id,
                        "session_date": item.session_date.isoformat(),
                        "prior_identity": item.prior_identity,
                        "candidate_identity": item.candidate_identity,
                        "classification": item.classification,
                    }
                    for item in restatement_observation.corrections
                ],
            },
            "observed_at": observed_at.astimezone(UTC).isoformat(),
        }

    def _listing(self, listing_id: str) -> ManifestListing:
        listing = next(
            (item for item in self.manifest.listings if item.listing_id == listing_id), None
        )
        if listing is None:
            raise ValueError("maintenance listing is absent from research manifest")
        return listing

    def _record_failure(
        self,
        item: CurrentUniverseMaintenanceListing,
        *,
        code: str,
        observed_at: datetime,
        exception: Exception | None = None,
        row_count: int | None = None,
        rejected_history: HydrationEvidence | None = None,
        last_bar: date | None = None,
        refused_rows: str | None = None,
    ) -> None:
        # Rejection is source evidence, never admitted bars. Keep the exact
        # normalized rows and provider repair facts with this failed attempt.
        # A later removed-member disposition can disclose its unavailable tail
        # without making the provider's contradictory rows look qualified.
        rejected = (
            {
                "provider": self.provider.name,
                "requested_through": self.as_of_session.isoformat(),
                "rows": [dict(row) for row in rejected_history.daily_rows],
                "provider_policy_hash": rejected_history.provider_policy_hash,
                "repaired_sessions": [
                    value.isoformat() for value in rejected_history.repaired_sessions
                ],
            }
            if rejected_history is not None
            else None
        )
        audit_error = (
            isinstance(exception, ValueError)
            and not isinstance(exception, CorruptedPayload)
            and code in {"data.action_audit_invalid", "data.full_history_audit_failed"}
        )
        self._mutate(
            self.store.record_failures,
            (
                FailureEvidence(
                    item.listing_id,
                    self.manifest.profile.market_profile_id,
                    code,
                    self.as_of_session,
                    self.as_of_session,
                    observed_at,
                ),
            ),
        )
        self._mutate(
            self.store.update_current_universe_maintenance_listing,
            maintenance_id=self.maintenance_id,
            listing_id=item.listing_id,
            state="FAILED",
            failure_code=code,
            change_document={
                "failure_cause": {
                    "exception_type": "StalePayload",
                    "detail": f"The source's last bar is {last_bar}, before the update's "
                    f"session {self.as_of_session}.",
                    "step": "Provider price history",
                    "unit": self._listing(item.listing_id).symbol,
                    "row_count": "UNKNOWN",
                    "sanitizer_code": "STALE_PAYLOAD",
                }
                if last_bar is not None
                else {
                    "exception_type": type(exception).__name__ if exception else "UNKNOWN",
                    "detail": " ".join(str(exception).split())[:400]
                    if audit_error or isinstance(exception, ConflictingSessionRowsError)
                    else "The provider price history could not be read."
                    if isinstance(exception, ProviderFetchError)
                    else "The provider price history failed validation."
                    if exception
                    else "The source failure cause was not recorded.",
                    "step": "Corporate action audit" if audit_error else "Provider price history",
                    "unit": self._listing(item.listing_id).symbol,
                    "row_count": row_count if row_count is not None else "UNKNOWN",
                    "sanitizer_code": exception.code
                    if isinstance(exception, CorruptedPayload)
                    else "UNKNOWN",
                },
                **({"rejected_history": rejected} if rejected is not None else {}),
                **({"refused_rows": refused_rows} if refused_rows is not None else {}),
            },
            observed_at=observed_at,
        )

    def _record_deferred_failure(
        self,
        item: CurrentUniverseMaintenanceListing,
        *,
        code: str,
        observed_at: datetime,
    ) -> None:
        """Record transport evidence without making the listing terminal."""
        self._mutate(
            self.store.record_failures,
            (
                FailureEvidence(
                    item.listing_id,
                    self.manifest.profile.market_profile_id,
                    code,
                    self.as_of_session,
                    self.as_of_session,
                    observed_at,
                ),
            ),
        )

    def _mutate(self, operation, /, *args, **kwargs):
        if self.mutation_gate is None:
            return operation(*args, **kwargs)
        return self.mutation_gate.run(operation, *args, **kwargs)

    def _outcome(
        self,
        status: CurrentUniverseMaintenanceStatus,
        *,
        failure_code: str | None = None,
        listings: tuple[CurrentUniverseMaintenanceListing, ...] | None = None,
    ) -> CurrentUniverseMaintenanceOutcome:
        if listings is None:
            listings = self.store.current_universe_maintenance_listings(self.maintenance_id)
        return CurrentUniverseMaintenanceOutcome(
            maintenance_id=self.maintenance_id,
            status=status,
            listings=len(listings),
            updated=sum(item.state == "UPDATED" for item in listings),
            failed=sum(item.state == "FAILED" for item in listings),
            failure_code=failure_code,
            listing_changes=tuple(
                item.change_document
                for item in listings
                if item.state == "UPDATED" and item.change_document is not None
            ),
        )

    def _publish_running(self, *, current_item: str | None = None) -> None:
        """Progress while the run works: its counts alone, read only when a sink listens.

        Each listing's progress once built the whole outcome, every unit's change document
        parsed, 473 times a day; progress reads three counts.
        """
        if self.progress_sink is None:
            return
        listings, updated, failed = self.store.current_universe_maintenance_counts(
            self.maintenance_id
        )
        self._publish_progress(
            CurrentUniverseMaintenanceOutcome(
                maintenance_id=self.maintenance_id,
                status=CurrentUniverseMaintenanceStatus.RUNNING,
                listings=listings,
                updated=updated,
                failed=failed,
            ),
            current_item=current_item,
        )

    def _publish_applied(self, ready: list[_Ready], results: list[str]) -> None:
        """Each applied listing's progress in turn, from one count read after its batch."""
        if self.progress_sink is None:
            return
        listings, updated, failed = self.store.current_universe_maintenance_counts(
            self.maintenance_id
        )
        # The batch committed at once: each listing's tick leaves out the results after it.
        later_updated, later_failed = results.count("UPDATED"), results.count("FAILED")
        for (_item, listing, *_rest), result in zip(ready, results, strict=True):
            later_updated -= result == "UPDATED"
            later_failed -= result == "FAILED"
            self._publish_progress(
                CurrentUniverseMaintenanceOutcome(
                    maintenance_id=self.maintenance_id,
                    status=CurrentUniverseMaintenanceStatus.RUNNING,
                    listings=listings,
                    updated=updated - later_updated,
                    failed=failed - later_failed,
                ),
                current_item=listing.symbol,
            )

    def _publish_progress(
        self,
        outcome: CurrentUniverseMaintenanceOutcome,
        *,
        status: str = "RUNNING",
        failure_code: str | None = None,
        current_item: str | None = None,
    ) -> None:
        if self.progress_sink is None:
            return
        from alphalattice.control.observation_runtime.telemetry.progress import WorkProgressUpdate

        completed = outcome.updated + outcome.failed
        self.progress_sink(
            WorkProgressUpdate(
                operation_id=self.maintenance_id,
                stage_id="market_data_increment",
                status=status,
                completed_units=completed,
                total_units=outcome.listings,
                unit_name="listings",
                current_item=current_item,
                counters={
                    "updated": outcome.updated,
                    "failed": outcome.failed,
                    "pending": max(0, outcome.listings - completed),
                },
                failure_code=failure_code,
            )
        )
