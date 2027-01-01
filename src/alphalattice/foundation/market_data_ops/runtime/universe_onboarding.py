"""Resumable deterministic onboarding for the full current-US candidate universe.

This owner does not create a feature snapshot and does not call an agent. It
hydrates the durable data foundation first, derives a quality-qualified current
research manifest, and leaves user-selected research as a later task.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import Future
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from functools import partial
from pathlib import Path
from threading import Lock
from typing import Any, Final, Literal, cast

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc

from alphalattice.capabilities.data.calendar import materialize_calendar_schedule
from alphalattice.capabilities.data.contracts import SymbolQualityReport
from alphalattice.capabilities.data.errors import DataQualityError
from alphalattice.capabilities.data.market_days import market_schedule
from alphalattice.capabilities.data.quality import diagnose_daily_table
from alphalattice.capabilities.domain_contracts.host_stop import stop_predicate
from alphalattice.capabilities.domain_contracts.ranked_history import RANKED_SESSIONS
from alphalattice.capabilities.domain_contracts.spans import spanned
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.market_data_ops.runtime.hydration import (
    DEFAULT_HYDRATION_RETRIES,
    acquire_hydration,
)
from alphalattice.foundation.market_data_ops.sources.contracts import (
    CorporateActionEvent,
    FailureEvidence,
    ProviderAdjustedClosePoint,
)
from alphalattice.foundation.market_data_ops.sources.manifest import (
    ManifestListing,
    UniverseManifest,
    build_current_index_acquisition_manifest,
    build_quality_filtered_research_manifest,
)
from alphalattice.foundation.market_data_ops.sources.price_integrity import BAR_SESSION_NOT_TRADING
from alphalattice.foundation.market_data_ops.sources.providers import (
    DEFERRED_PROVIDER_CODES,
    HistoricalHydrationProvider,
    HydrationEvidence,
    MarketDataProvider,
    ProviderFetchError,
    names_no_symbol,
)
from alphalattice.foundation.market_data_ops.sources.sanitization import (
    SanitizedColumns,
    sanitize_columns,
)
from alphalattice.foundation.market_data_ops.sources.universe import (
    NAMED_MARKET_STANDARD,
    NASDAQ_100_PRICES,
    NASDAQ_100_STANDARD,
    ORIGINAL_RESEARCH_WHITELIST_STANDARD,
    CurrentUniverseBootstrap,
    ResearchWhitelistStandard,
    candidate_manifest_document,
)
from alphalattice.foundation.market_data_ops.storage import world_reads
from alphalattice.foundation.market_data_ops.storage.action_audit import (
    ActionAuditObservation,
    AdjustedHistory,
    acted,
    implied_factors,
    projection_refusal_listing,
    tail_rescale,
)
from alphalattice.foundation.market_data_ops.storage.company_audits import ActionAuditReceipt
from alphalattice.foundation.market_data_ops.storage.duckdb import (
    CurrentUniverseOnboardingListing,
    CurrentUniverseQualityAdmission,
    HydrationDeferred,
    MarketDataRepository,
)
from alphalattice.foundation.market_data_ops.storage.listing_terms import (
    keep_workspace_hkex_terms,
)
from alphalattice.kernel.clock import observation_time
from alphalattice.kernel.execution import execution_port, stop_reason
from alphalattice.kernel.identity import canonical_hash, identity_blake3, is_blake3, tagged_blake3
from alphalattice.kernel.resources import worker_width
from alphalattice.markets import market_of_names

DEFAULT_HYDRATION_WORKERS: Final = 6


PROVIDER_RETRY_DELAYS = (300, 900, 2700)
PROVIDER_RETRY_JITTER = 30


def provider_retry_at(settled_at: datetime, unit: str, defer_count: int) -> datetime:
    """When the next attempt is due after a provider transport deferral."""
    backoff = PROVIDER_RETRY_DELAYS[min(defer_count, len(PROVIDER_RETRY_DELAYS) - 1)]
    jitter = int(identity_blake3(f"{unit}:{defer_count}".encode()).hexdigest()[:8], 16) % (
        PROVIDER_RETRY_JITTER + 1
    )
    return settled_at + timedelta(seconds=backoff + jitter)


class CurrentUniverseOnboardingStatus(StrEnum):
    """Durable state of a current-universe onboarding operation."""

    RUNNING = "running"
    DEFERRED = "deferred"
    COMPLETED = "completed"
    BLOCKED = "blocked"


class DataTargetSessionLag(ValueError):
    """The admitted baseline's minimum population has not reached its target."""

    failure_code = "data.target_session_not_covered"

    def __init__(
        self, *, target: date, reaching: int, total: int, minimum: int, latest: date
    ) -> None:
        """Record observed session coverage against the admitted baseline minimum."""
        detail = (
            f"At {target}, {reaching} of {total} listings have a market bar; "
            f"the baseline needs at least {minimum}. Latest common bar: {latest}."
        )
        self.cause = {
            "exception_type": type(self).__name__,
            "detail": detail,
            "step": "prepare_data",
        }
        super().__init__(self.failure_code)


@dataclass(frozen=True)
class CurrentUniverseOnboardingOutcome:
    """Progress counts, deferred retry, and admitted research manifest."""

    onboarding_id: str
    status: CurrentUniverseOnboardingStatus
    candidates: int
    raw_ready: int
    quality_eligible: int
    feature_ready: int
    failed: int
    research_manifest: UniverseManifest | None = None
    failure_code: str | None = None
    deferred_retry_id: str | None = None
    retry_after_at: datetime | None = None
    next_workers: int | None = None
    exclusion_counts: dict[str, int] = field(default_factory=dict)
    listing_workbook_reused_on: date | None = None


def listing_outcome_category(
    state: str, reasons: Sequence[str] = (), failure_code: str | None = None
) -> str | None:
    """Classify the recorded acquisition, qualification or audit outcome, not its wording."""
    if state == "RAW_FAILED" or (
        state == "AUDIT_FAILED"
        and failure_code
        in {
            "data.provider_fetch_failed",
            "data.provider_timeout",
            "data.provider_unavailable",
            "data.provider_session_unstable",
            "data.rate_limited",
            "data.empty_payload",
            "data.adjusted_close_unavailable",
        }
    ):
        return "ACQUISITION_FAILURE"
    if state == "QUALITY_INELIGIBLE" and tuple(reasons) == ("insufficient_research_history",):
        return "HISTORY_INELIGIBLE"
    if state in {"QUALITY_INELIGIBLE", "AUDIT_FAILED"}:
        return "QUALITY_REJECTION"
    return None


@dataclass(frozen=True)
class ListingUnitObservation:
    """One recorded unit transition announced to an optional observer.

    The observer hears this after the durable listing row changes. The row is
    authoritative; this contains only what the runner knew at that instant.

    ``origin`` is stated only where the runner knows it: ACQUIRED -- the listing's bars
    were fetched from the Provider in this run and applied; RETAINED -- durable history
    was reused (``tail_acquired`` when a bounded tail was fetched to complete it);
    LOCAL -- an assessment or admission made from the store, which says nothing about a
    download. A failure carries its code and no origin.

    ``run_start_state`` is the listing's durable state when this run loaded it (PENDING,
    RAW_READY or QUALITY_ELIGIBLE): the state the announced transition departs from for
    the run's first announcement of that listing; a listing that moves more than once in
    one run departs its later transitions from what the observer already heard.
    """

    listing_id: str
    symbol: str
    state: str
    observed_at: datetime
    run_start_state: str
    origin: Literal["ACQUIRED", "RETAINED", "LOCAL"] | None = None
    raw_through: date | None = None
    failure_code: str | None = None
    reasons: tuple[str, ...] = ()
    tail_acquired: bool = False


ListingObserver = Callable[[ListingUnitObservation], None]


def history_floor(
    value: date, standard: ResearchWhitelistStandard = ORIGINAL_RESEARCH_WHITELIST_STANDARD
) -> date:
    """The first session `standard` admits history from: its minimum history calendar years
    before `value` (ten under the original standard), clipping leap days to February 28."""
    if standard.construction_rule == NASDAQ_100_STANDARD.construction_rule:
        return value - NASDAQ_100_PRICES
    years = standard.minimum_history_calendar_years
    try:
        return value.replace(year=value.year - years)
    except ValueError:
        return value.replace(year=value.year - years, day=28)


def _onboarding_id(
    bootstrap: CurrentUniverseBootstrap,
    acquisition_manifest: UniverseManifest,
    *,
    history_start: date,
    as_of_session: date,
    requested_listing_ids: tuple[str, ...] = (),
    retry_of: str | None = None,
) -> str:
    payload = "|".join(
        (
            bootstrap.source_manifest.content_hash,
            acquisition_manifest.revision_sha256,
            history_start.isoformat(),
            as_of_session.isoformat(),
            "current-universe-onboarding:raw-quality-action-audit",
        )
    )
    if requested_listing_ids:
        payload += "|selected-candidates:" + ",".join(requested_listing_ids)
    if retry_of is not None:
        payload += "|retry-of:" + retry_of
    return tagged_blake3(identity_blake3(payload.encode("utf-8")))


def _listing_calendar(bootstrap: CurrentUniverseBootstrap) -> dict[str, str]:
    """Use the venue for a named list and the original source convention otherwise."""
    if bootstrap.standard.construction_rule == NAMED_MARKET_STANDARD.construction_rule:
        venue = market_of_names(bootstrap.candidate_symbols)
        return dict.fromkeys(bootstrap.candidate_symbols, venue.calendar)
    return {
        candidate.symbol: (
            "XNAS"
            if any(item.index == "NASDAQ100" for item in candidate.source_memberships)
            else "XNYS"
        )
        for candidate in bootstrap.source_manifest.candidates
    }


@dataclass
class _RunnerHold:
    """One retained store instance between the runner's network edges.

    The maintenance runner's pattern: a unit's short transactions share one
    instance, released for committed market reads and before the
    Provider is awaited -- on the hydration path and on the audit's evidence
    fallback alike -- so nothing is held while the process waits on the
    outside world. Each transaction still begins and ends on its own.
    """

    store: MarketDataRepository
    _stack: ExitStack | None = field(default=None, init=False, repr=False)

    @property
    def held(self) -> bool:
        return self._stack is not None

    def take(self) -> None:
        if self._stack is not None:
            return
        stack = ExitStack()
        try:
            stack.enter_context(self.store.database.retain(read_only=False))
        except BaseException:
            stack.close()
            raise
        self._stack = stack

    def release(self) -> None:
        stack, self._stack = self._stack, None
        if stack is not None:
            stack.close()

    @contextmanager
    def released(self) -> Iterator[None]:
        """Release the retained store across a network edge, then retake it."""
        held = self.held
        self.release()
        try:
            yield
        finally:
            if held:
                self.take()


_Admitted = tuple[CurrentUniverseOnboardingListing, CurrentUniverseQualityAdmission]
"""A unit's quality verdict, as the store records it."""


class _NotFetched(Exception):
    """A ticker the Host's stop reached before its download started."""


_Acquired = tuple[CurrentUniverseOnboardingListing, SanitizedColumns, HydrationEvidence | None]
"""A chunk's acquired unit: its sanitized payload, and its hydration when it was hydrated."""

_StagedAudit = tuple[
    CurrentUniverseOnboardingListing, HydrationEvidence | None, np.ndarray, ActionAuditObservation
]
"""A staged unit in a chunk's audit: its hydration, its raw sessions and its observation."""

_QUALITY_COLUMNS = ["listing_id", "session_date", "open", "high", "low", "close", "volume"]


def _rows_by_listing(table: pa.Table, listing_ids: Sequence[str]) -> tuple[pa.Table, np.ndarray]:
    """``table``'s rows grouped in ``listing_ids``' order, each listing's in table order, and
    the bounds of each listing's rows."""
    index = pc.index_in(
        table.column("listing_id"), value_set=pa.array(listing_ids, pa.string())
    ).to_numpy(zero_copy_only=False)
    order = np.argsort(index, kind="stable")
    bounds = np.asarray(np.searchsorted(index[order], np.arange(len(listing_ids) + 1)))
    return table.take(order), bounds


def _same_sessions(points: Sequence[ProviderAdjustedClosePoint], sessions: np.ndarray) -> bool:
    """Whether the points' sessions are the raw sessions, as sets."""
    return np.array_equal(
        np.unique(np.array([point.session_date for point in points], dtype="datetime64[D]")),
        np.unique(sessions),
    )


@dataclass(frozen=True)
class QualityVerdict:
    """A unit's quality-gate verdict over its rows, as the store admits it."""

    eligible: bool
    expected_sessions: int
    observed_sessions: int
    missing_sessions: int
    missing_ratio: float
    maximum_consecutive_gap: int
    reasons: tuple[str, ...]
    diagnosed: bool
    """Whether its rows passed the history and session prechecks and were diagnosed."""


def quality_verdicts(
    units: Sequence[tuple[str, str, str]],
    table: pa.Table,
    schedules: Mapping[str, pa.Table],
    *,
    history_start: date,
    observed_at: datetime,
    provider: str,
    enough: int | None = None,
) -> list[QualityVerdict]:
    """Each unit's quality-gate verdict, ``(listing, symbol, calendar)`` in order, over one
    table of their rows (``_QUALITY_COLUMNS``) and their calendars' schedules from the history
    start: the verdict each gets alone, as one diagnosis of every unit that passes its
    prechecks. A value the daily table refuses refuses the whole call with its code. Prices that
    begin after the history start are too few, or where there are ``enough`` sessions of them, are
    judged from their own first one."""
    listing_ids = [listing_id for listing_id, _symbol, _calendar in units]
    table = table.filter(
        pc.greater_equal(table.column("session_date"), pa.scalar(history_start, pa.date32()))
    )
    table, bounds = _rows_by_listing(table, listing_ids)
    dates = table.column("session_date").to_numpy(zero_copy_only=False)
    sessions = {
        calendar_id: schedule.column("session_date").to_numpy(zero_copy_only=False)
        for calendar_id, schedule in schedules.items()
    }
    verdicts: dict[int, QualityVerdict] = {}
    diagnosed: list[int] = []
    for index, (_listing, _symbol, calendar_id) in enumerate(units):
        expected = sessions[calendar_id]
        observed = np.unique(dates[bounds[index] : bounds[index + 1]])
        seen = int(np.count_nonzero(np.isin(expected, observed)))
        missing = int(expected.size) - seen
        late = bool(expected.size and observed.size and observed[0] > expected[0])
        if late and enough is not None and observed.size >= enough:
            first = observed[0].item()
            schedule = schedules[calendar_id]
            [verdicts[index]] = quality_verdicts(
                [units[index]],
                table.slice(bounds[index], bounds[index + 1] - bounds[index]),
                {calendar_id: schedule.filter(pc.greater_equal(schedule["session_date"], first))},
                history_start=first,
                observed_at=observed_at,
                provider=provider,
            )
        elif not expected.size or not observed.size or late:
            ratio = missing / int(expected.size) if expected.size else 1.0
            verdicts[index] = QualityVerdict(
                eligible=False,
                expected_sessions=int(expected.size),
                observed_sessions=seen,
                missing_sessions=missing,
                missing_ratio=ratio,
                maximum_consecutive_gap=missing,
                reasons=("insufficient_research_history",),
                diagnosed=False,
            )
        elif not np.isin(observed, expected).all():
            verdicts[index] = QualityVerdict(
                eligible=False,
                expected_sessions=int(expected.size),
                observed_sessions=seen,
                missing_sessions=missing,
                missing_ratio=missing / int(expected.size),
                maximum_consecutive_gap=0,
                reasons=("provider_returned_non_session_dates",),
                diagnosed=False,
            )
        else:
            diagnosed.append(index)
    if diagnosed:
        reports = _diagnose(
            units, diagnosed, table, bounds, schedules, observed_at=observed_at, provider=provider
        )
        for index, report in reports.items():
            verdicts[index] = QualityVerdict(
                report.eligible,
                report.expected_sessions,
                report.observed_sessions,
                report.missing_sessions,
                report.missing_ratio,
                report.maximum_consecutive_gap,
                tuple(report.reasons),
                True,
            )
    return [verdicts[index] for index in range(len(units))]


def _diagnose(
    units: Sequence[tuple[str, str, str]],
    diagnosed: Sequence[int],
    table: pa.Table,
    bounds: np.ndarray,
    schedules: Mapping[str, pa.Table],
    *,
    observed_at: datetime,
    provider: str,
) -> dict[int, SymbolQualityReport]:
    """The daily-table diagnosis of the units at ``diagnosed``, one call over their rows: a
    unit's rows keyed by its position, observed and available at their session's close, and
    refused by the daily table's checks of their values."""
    if not provider.strip() or any(not units[i][1].strip() for i in diagnosed):
        raise DataQualityError(
            "invalid symbol/provider/calendar", code="data.provider_schema_drift"
        )
    part = table.take(np.concatenate([np.arange(bounds[i], bounds[i + 1]) for i in diagnosed]))
    for name in ("open", "high", "low", "close"):
        if not np.isfinite(part.column(name).to_numpy(zero_copy_only=False)).all():
            raise DataQualityError(f"{name}_raw must be finite", code="data.provider_schema_drift")
    keys = [f"U{index:05d}" for index in diagnosed]
    counts = [int(bounds[index + 1] - bounds[index]) for index in diagnosed]
    dates = part.column("session_date").to_numpy(zero_copy_only=False)
    closes = []
    start = 0
    for index, count in zip(diagnosed, counts, strict=True):
        schedule = schedules[units[index][2]]
        at = np.searchsorted(
            schedule.column("session_date").to_numpy(zero_copy_only=False),
            dates[start : start + count],
        )
        closes.append(schedule.column("session_close_timestamp").to_numpy(zero_copy_only=False)[at])
        start += count
    rows = part.num_rows
    frame = pa.table(
        {
            "symbol": pa.array(np.repeat(keys, counts), pa.string()),
            "session_date": part.column("session_date"),
            "open_raw": part.column("open"),
            "high_raw": part.column("high"),
            "low_raw": part.column("low"),
            "close_raw": part.column("close"),
            "volume_raw": part.column("volume"),
            "cash_dividend": pa.array(np.zeros(rows)),
            "split_ratio": pa.array(np.ones(rows)),
            "availability_timestamp": pa.array(
                np.concatenate(closes), pa.timestamp("us", tz="UTC")
            ),
        }
    )
    calendars = sorted({units[index][2] for index in diagnosed})
    report = diagnose_daily_table(
        frame,
        symbol_calendars={key: units[i][2] for key, i in zip(keys, diagnosed, strict=True)},
        schedule=pa.concat_tables([schedules[calendar_id] for calendar_id in calendars]),
        as_of_timestamp=observed_at,
        created_at=observed_at,
    )
    return {int(item.symbol[1:]): item for item in report.symbol_reports}


def publish_in_halves[Unit](
    group: Sequence[Unit],
    publish: Callable[[Sequence[Unit]], None],
    alone: Callable[[Unit], bool],
    *,
    refused_index: Callable[[Sequence[Unit], ValueError], int | None] | None = None,
) -> list[Unit]:
    """Publish ``group`` at once; a refusal (``ValueError``) rolls it back whole and its halves
    are published apart, down to single units, which ``alone`` publishes or refuses. Each unit
    is published once; only a refused group's last halves reach ``alone``, a refused unit among
    them. If a refusal names the unit whose evidence failed, there is no need to rerun a
    group still holding that unit. Returns the units published, in order."""

    def advance(units: Sequence[Unit], refused: int | None = None) -> list[Unit]:
        if not units:
            return []
        if len(units) == 1:
            return [units[0]] if alone(units[0]) else []
        if refused is None:
            try:
                publish(units)
            except ValueError as error:
                refused = refused_index(units, error) if refused_index is not None else None
            else:
                return list(units)
        half = len(units) // 2
        return [
            *advance(units[:half], refused if refused is not None and refused < half else None),
            *advance(
                units[half:], refused - half if refused is not None and refused >= half else None
            ),
        ]

    return advance(group)


@dataclass
class CurrentUniverseOnboarding:
    """A bounded-transport, crash-resumable full-universe maintenance task.

    One listing is one bounded unit of work. A provider failure excludes that
    listing from this manifest build but never aborts unrelated listings. A
    rate limit defers the task instead of sleeping or retrying indefinitely.
    """

    store: MarketDataRepository
    bootstrap: CurrentUniverseBootstrap
    profile_path: Path
    provider: MarketDataProvider
    as_of_session: date
    history_start: date | None = None
    retry_budget: int = DEFAULT_HYDRATION_RETRIES
    retained_listing_ids: tuple[str, ...] = ()
    hydration_chunk_size: int = 25
    hydration_workers: int = DEFAULT_HYDRATION_WORKERS
    timing_sink: Callable[[str, float, Mapping[str, object]], None] | None = None
    # Optional: told each unit transition after the store recorded it. Observation only;
    # it must not raise, and the runner neither waits for nor depends on what it does.
    listing_observer: ListingObserver | None = None
    requested_listing_ids: tuple[str, ...] = ()
    retry_of: str | None = None
    adjusted_tolerance: float = 0.0
    """The relative precision within which a dividend explains the scale of a kept history
    against the prices read after it; none is explained at zero."""
    rebase_agreement: tuple[float, float] = (0.0, 0.0)
    """The relative and absolute agreement within which a split explains a kept history's bars;
    none is explained at zero."""

    def __post_init__(self) -> None:
        """Validate bounded work settings and derive the durable onboarding ID."""
        self.profile_path = Path(self.profile_path)
        if self.retry_budget < 1 or self.retry_budget > 3:
            raise ValueError("onboarding retry_budget must be between 1 and 3")
        if self.hydration_chunk_size < 1 or self.hydration_chunk_size > 50:
            raise ValueError("hydration_chunk_size must be between 1 and 50")
        if self.hydration_workers < 1 or self.hydration_workers > 8:
            raise ValueError("hydration_workers must be between 1 and 8")
        if self.history_start is None:
            self.history_start = history_floor(self.as_of_session, self.bootstrap.standard)
        if self.history_start > self.as_of_session:
            raise ValueError("onboarding history start is after as_of session")
        self.acquisition_manifest = build_current_index_acquisition_manifest(
            self.profile_path, self.bootstrap
        )
        if self.provider.name != self.acquisition_manifest.profile.provider:
            raise ValueError("onboarding provider is not bound to acquisition profile")
        self._hold = _RunnerHold(self.store)
        rule = self.bootstrap.standard.construction_rule
        named = rule == NAMED_MARKET_STANDARD.construction_rule
        self.venue = market_of_names(self.bootstrap.candidate_symbols) if named else None
        self._takes_the_young = named or rule == NASDAQ_100_STANDARD.construction_rule
        self._calendar_by_symbol = _listing_calendar(self.bootstrap)
        known_listing_ids = {listing.listing_id for listing in self.acquisition_manifest.listings}
        if self.requested_listing_ids != tuple(sorted(set(self.requested_listing_ids))) or (
            set(self.requested_listing_ids) - known_listing_ids
        ):
            raise ValueError("data.candidate_recheck_scope_invalid")
        if set(self.requested_listing_ids) == known_listing_ids:
            self.requested_listing_ids = ()
        if self.retry_of is not None and (
            not self.requested_listing_ids or not is_blake3(self.retry_of)
        ):
            raise ValueError("data.candidate_recheck_reference_invalid")
        selected = set(self.requested_listing_ids) or known_listing_ids
        self._calendar_by_listing_id = {
            listing.listing_id: self._calendar_by_symbol[listing.symbol]
            for listing in self.acquisition_manifest.listings
            if listing.listing_id in selected
        }
        if not set(self.retained_listing_ids).issubset(selected):
            raise ValueError("retained listing is absent from the acquisition work scope")
        self.onboarding_id = _onboarding_id(
            self.bootstrap,
            self.acquisition_manifest,
            history_start=self.history_start,
            as_of_session=self.as_of_session,
            requested_listing_ids=self.requested_listing_ids,
            retry_of=self.retry_of,
        )
        self._calendar_cache: dict[str, pa.Table] = {}
        self._selection_cutoff_us: int | None = None
        self._admitted = False

    def admit(self, *, observed_at: datetime) -> None:
        """Admit the candidate units and bind available retained receipts."""
        # Admission is idempotent durable state: the onboarding row, its listing
        # units and any retained receipts do not change between the bounded
        # ``run`` calls of one runner. A caller may advance bounded subsets,
        # so re-running the schema bootstrap and the staged
        # listing upsert every call cost about 0.13s each on a 518-name build
        # (measured 2026-09-11) for no new information. A fresh runner, which
        # is what a restart constructs, still re-admits from the store.
        self.store.admit_current_universe_onboarding(
            self.acquisition_manifest,
            onboarding_id=self.onboarding_id,
            candidate_manifest_hash=self.bootstrap.source_manifest.content_hash,
            candidate_manifest_document=candidate_manifest_document(self.bootstrap.source_manifest),
            history_start=self.history_start,
            as_of_session=self.as_of_session,
            calendar_by_listing_id=self._calendar_by_listing_id,
            requested_listing_ids=self.requested_listing_ids,
            observed_at=observed_at,
        )
        if self.retained_listing_ids:
            self._admit_audited(observed_at)
            rebound = self.store.bind_available_action_audit_receipts_to_manifest(
                self.acquisition_manifest,
                requested_as_of=self.as_of_session,
                now=observed_at,
                cutoff_us=self._selection_cutoff_us,
            )
            if not set(self.retained_listing_ids).issubset(rebound):
                # The listing worker records the specific typed failure.  This
                # admission step must never fill the gap with a full-history
                # retained Provider request. The admission is not marked
                # complete, so the next run rebinds again as it always did.
                return
        # The success marker is the last statement: an exception or an
        # incomplete rebind above leaves the flag unset and the next run
        # repeats the whole admission path.
        self._admitted = True

    def retained_progress(self) -> CurrentUniverseOnboardingOutcome:
        """Return durable unit counts without advancing the onboarding task.

        Before the first chunk, a fresh admission counts zero of its candidates;
        a resumed one reports its retained units.
        """
        return self._outcome(CurrentUniverseOnboardingStatus.RUNNING)

    def _mark_listing(
        self,
        item: CurrentUniverseOnboardingListing,
        *,
        state: str,
        observed_at: datetime,
        origin: Literal["ACQUIRED", "RETAINED", "LOCAL"] | None,
        raw_through: date | None = None,
        failure_code: str | None = None,
        tail_acquired: bool = False,
    ) -> None:
        """Record one unit transition durably, then announce it to the observer."""
        self.store.update_current_universe_onboarding_listing(
            onboarding_id=self.onboarding_id,
            units=((item.listing_id, state, failure_code, raw_through),),
            observed_at=observed_at,
        )
        self._announce(
            item,
            state=state,
            observed_at=observed_at,
            origin=origin,
            raw_through=raw_through,
            failure_code=failure_code,
            tail_acquired=tail_acquired,
        )

    def _announce(self, item: CurrentUniverseOnboardingListing, **transition: Any) -> None:
        """Announce a unit transition the store has recorded to the observer: the
        ``ListingUnitObservation`` fields after the unit's own."""
        if self.listing_observer is not None:
            self.listing_observer(
                ListingUnitObservation(
                    listing_id=item.listing_id,
                    symbol=item.symbol,
                    run_start_state=item.state,
                    **transition,
                )
            )

    def _admit_qualities(
        self,
        verdicts: Sequence[_Admitted],
        *,
        outcomes: Sequence[tuple[str, str, str | None, date | None]] = (),
    ) -> None:
        """Record the quality gate's verdicts (which move the units' states) and `outcomes`,
        units' later states, in one transaction, then announce each verdict."""
        self.store.record_current_universe_quality_admission(
            [admission for _item, admission in verdicts], outcomes=outcomes
        )
        for item, admission in verdicts:
            self._announce(
                item,
                state="QUALITY_ELIGIBLE" if admission.eligible else "QUALITY_INELIGIBLE",
                observed_at=admission.evaluated_at,
                origin="LOCAL",
                reasons=tuple(admission.reasons),
            )

    @spanned("write", "onboarding")
    def run(
        self,
        *,
        observed_at: datetime | None = None,
        work_budget: int | None = None,
        minimum_target_listings: int | None = None,
        checkpoint: Callable[[], bool] | None = None,
    ) -> CurrentUniverseOnboardingOutcome:
        """Advance bounded listing work, checking for permission to continue between batches.

        A false checkpoint cancels queued downloads and settles the running ones before return.
        """
        now = observed_at or observation_time()
        if now.tzinfo is None:
            raise ValueError("onboarding observed_at must be timezone-aware")
        if self.as_of_session > now.date():
            raise ValueError("onboarding as_of session cannot be in the future")
        if work_budget is not None and work_budget < 1:
            raise ValueError("onboarding work_budget must be positive")
        if minimum_target_listings is not None and minimum_target_listings < 1:
            raise ValueError("onboarding minimum_target_listings must be positive")
        began = time.perf_counter()
        with self._retained():
            opened = self._open_run(now, work_budget=work_budget)
        if not isinstance(opened, tuple):
            return opened
        candidates, effective_workers = opened
        failures, workers = self._advance_listings(
            candidates, observed_at=now, workers=effective_workers, checkpoint=checkpoint
        )
        if failures:
            # Move the observation clock to settlement without changing its time domain.
            settled_at = now + timedelta(seconds=time.perf_counter() - began)
            with self._retained():
                deferred = self._defer_hydration(failures, settled_at=settled_at, workers=workers)
                return self._outcome(
                    CurrentUniverseOnboardingStatus.DEFERRED,
                    failure_code=deferred.failure_code,
                    deferred=deferred,
                )
        with self._retained():
            return self._close_run(now, minimum_target_listings=minimum_target_listings)

    @contextmanager
    def _retained(self) -> Iterator[None]:
        """One database instance for a bounded unit of this runner's work.

        The unit's mutations share one instance; each transaction still begins
        and ends on its own. Committed market reads release it so the Host can
        admit the completed write before checking world. A unit ends before
        the Provider is awaited and starts again on
        the first hydration that is back, so nothing is held across a fetch;
        the audit's evidence fallback to the Provider releases the hold for
        its own fetch (``_RunnerHold.released``).
        """
        if self._hold.held:
            yield
            return
        self._hold.take()
        try:
            yield
        finally:
            self._hold.release()

    def _open_run(
        self, now: datetime, *, work_budget: int | None
    ) -> (
        CurrentUniverseOnboardingOutcome | tuple[tuple[CurrentUniverseOnboardingListing, ...], int]
    ):
        """Admit, resolve a deferral, and select this run's candidates."""
        if not self._admitted:
            self.admit(observed_at=now)
        completed = self.store.current_universe_onboarding_run(self.onboarding_id)
        if completed.lifecycle == "COMPLETED":
            manifest = (
                self.store.load_universe_manifest(completed.research_manifest_id)
                if completed.research_manifest_id is not None
                else None
            )
            units = self.store.current_universe_onboarding_listings(self.onboarding_id)
            qualified = {item.listing_id for item in units if item.state == "FEATURE_READY"}
            members = {item.listing_id for item in manifest.listings} if manifest else set()
            revision = manifest.revision_sha256 if manifest else None
            if (
                revision != completed.research_manifest_revision
                or members != qualified
                or (manifest is None and not self.requested_listing_ids)
            ):
                raise ValueError("data.completed_onboarding_binding_invalid")
            return self._outcome(
                CurrentUniverseOnboardingStatus.COMPLETED, research_manifest=manifest
            )
        durable_worker_limit = self.store.hydration_worker_limit(self.onboarding_id)
        effective_workers = min(
            self.hydration_workers,
            durable_worker_limit if durable_worker_limit is not None else self.hydration_workers,
        )
        existing_deferred = self.store.current_hydration_deferred(self.onboarding_id)
        if existing_deferred is not None:
            if now.astimezone(UTC) < existing_deferred.retry_after_at:
                return self._outcome(
                    CurrentUniverseOnboardingStatus.DEFERRED,
                    failure_code=existing_deferred.failure_code,
                    deferred=existing_deferred,
                )
            resolved = self.store.resolve_hydration_deferred(
                self.onboarding_id, existing_deferred.deferred_retry_id, observed_at=now
            )
            effective_workers = min(self.hydration_workers, resolved.next_workers)
        self.store.set_current_universe_onboarding_lifecycle(
            self.onboarding_id, lifecycle="RUNNING", observed_at=now
        )
        candidates = tuple(
            item
            for item in self.store.current_universe_onboarding_listings(self.onboarding_id)
            if item.state in {"PENDING", "RAW_READY", "QUALITY_ELIGIBLE"}
        )
        if work_budget is not None:
            candidates = candidates[:work_budget]
        return candidates, effective_workers

    @spanned("write", "onboarding_close")
    def _close_run(
        self, now: datetime, *, minimum_target_listings: int | None = None
    ) -> CurrentUniverseOnboardingOutcome:
        """Report progress, or complete the onboarding once no unit is left."""
        listings = self.store.current_universe_onboarding_listings(self.onboarding_id)
        if any(item.state in {"PENDING", "RAW_READY", "QUALITY_ELIGIBLE"} for item in listings):
            return self._outcome(CurrentUniverseOnboardingStatus.RUNNING)
        listings = self.store.current_universe_onboarding_listings(self.onboarding_id)
        if any(item.state == "QUALITY_ELIGIBLE" for item in listings):
            return self._outcome(CurrentUniverseOnboardingStatus.RUNNING)

        eligible_listing_ids = tuple(
            item.listing_id for item in listings if item.state == "FEATURE_READY"
        )
        if eligible_listing_ids and minimum_target_listings is not None:
            ranges = self.store.listing_raw_ranges(eligible_listing_ids, through=self.as_of_session)
            reaching = {
                listing_id
                for listing_id, (_, latest) in ranges.items()
                if latest == self.as_of_session
            }
            if len(reaching) < minimum_target_listings and len(reaching) < len(
                eligible_listing_ids
            ):
                # Keep verified target units. Lagging units re-enter this same
                # onboarding's provider path on resume, before any manifest is published.
                for item in listings:
                    if item.state == "FEATURE_READY" and item.listing_id not in reaching:
                        self._mark_listing(
                            item,
                            state="PENDING",
                            observed_at=now,
                            origin=None,
                            raw_through=ranges[item.listing_id][1],
                        )
                self.store.set_current_universe_onboarding_lifecycle(
                    self.onboarding_id, lifecycle="DEFERRED", observed_at=now
                )
                raise DataTargetSessionLag(
                    target=self.as_of_session,
                    reaching=len(reaching),
                    total=len(eligible_listing_ids),
                    minimum=minimum_target_listings,
                    latest=min(latest for _, latest in ranges.values()),
                )
        if not eligible_listing_ids:
            if self.requested_listing_ids:
                self.store.set_current_universe_onboarding_lifecycle(
                    self.onboarding_id, lifecycle="COMPLETED", observed_at=now
                )
                return self._outcome(CurrentUniverseOnboardingStatus.COMPLETED)
            self.store.set_current_universe_onboarding_lifecycle(
                self.onboarding_id, lifecycle="BLOCKED", observed_at=now
            )
            return self._outcome(
                CurrentUniverseOnboardingStatus.BLOCKED,
                failure_code="data.current_universe_no_feature_ready_listings",
            )
        floor = self.bootstrap.standard.minimum_factor_listings
        whole = not self.requested_listing_ids  # a few asked for again join a list that stands
        if self._takes_the_young and whole and len(eligible_listing_ids) < floor:
            # Whoever takes this up again asks the provider once more for the ones it did not give.
            for item in listings:
                category = listing_outcome_category(item.state, failure_code=item.failure_code)
                if category == "ACQUISITION_FAILURE":
                    self._mark_listing(item, state="PENDING", observed_at=now, origin=None)
            self.store.set_current_universe_onboarding_lifecycle(
                self.onboarding_id, lifecycle="BLOCKED", observed_at=now
            )
            return self._outcome(
                CurrentUniverseOnboardingStatus.BLOCKED, failure_code="data.too_few_companies"
            )
        quality_admission_hash = self._quality_admission_hash(listings)
        research_manifest = build_quality_filtered_research_manifest(
            self.acquisition_manifest,
            eligible_listing_ids=eligible_listing_ids,
            quality_admission_hash=quality_admission_hash,
            # Another standard's floor carries over by name; the original's has none to carry.
            qualification_obligations=self.acquisition_manifest.qualification_obligations or None,
        )
        if self.venue is not None and self.venue.listing_terms:
            workspace = world_reads.workspace(self.store.path)
            if workspace is None:
                raise ValueError("market_data_ops.universe_workspace_unmeasured")
            with self._hold.released():
                keep_workspace_hkex_terms(
                    self.store.workspace,
                    workspace,
                    {one.provider_symbol: one.listing_id for one in research_manifest.listings},
                    session=self.as_of_session,
                    observed_at=now,
                )
        self.store.bind_action_audit_receipts_to_manifest(
            self.acquisition_manifest,
            research_manifest,
            requested_as_of=self.as_of_session,
            now=now,
            cutoff_us=self._selection_cutoff_us,
        )
        self.store.complete_current_universe_onboarding(
            onboarding_id=self.onboarding_id,
            research_manifest=research_manifest,
            quality_admission_hash=quality_admission_hash,
            observed_at=now,
        )
        return self._outcome(
            CurrentUniverseOnboardingStatus.COMPLETED,
            research_manifest=research_manifest,
        )

    def _advance_listings(
        self,
        items: Sequence[CurrentUniverseOnboardingListing],
        *,
        observed_at: datetime,
        workers: int,
        checkpoint: Callable[[], bool] | None,
    ) -> tuple[list[tuple[CurrentUniverseOnboardingListing, ProviderFetchError]], int]:
        """Stream new histories, then process retained and resumed work in bounded batches."""
        retained = set(self.retained_listing_ids)
        remaining, additions = [], []
        can_hydrate = isinstance(self.provider, HistoricalHydrationProvider)
        for item in items:
            if can_hydrate and item.state == "PENDING" and item.listing_id not in retained:
                additions.append(item)
            else:
                remaining.append(item)
        failures = []
        if additions:
            workers = worker_width(workers)
            failures, stopped = self._stream_hydrations(
                additions, observed_at=observed_at, width=workers, checkpoint=checkpoint
            )
            if failures or stopped:
                return failures, workers
        host_stopping = stop_predicate()
        for start in range(0, len(remaining), self.hydration_chunk_size):
            if host_stopping() or (
                (additions or start) and checkpoint is not None and not checkpoint()
            ):
                break
            failures.extend(
                self._advance_remaining(
                    remaining[start : start + self.hydration_chunk_size],
                    retained=retained,
                    observed_at=observed_at,
                )
            )
            if failures:
                break
        return failures, workers

    def _stream_hydrations(
        self,
        items: Sequence[CurrentUniverseOnboardingListing],
        *,
        observed_at: datetime,
        width: int,
        checkpoint: Callable[[], bool] | None,
    ) -> tuple[list[tuple[CurrentUniverseOnboardingListing, ProviderFetchError]], bool]:
        """Refill from the whole run and publish bounded batches as they arrive."""
        queued = deque(items)
        failures: list[tuple[CurrentUniverseOnboardingListing, ProviderFetchError]] = []
        pending: dict[
            Future[tuple[HydrationEvidence, float]], CurrentUniverseOnboardingListing
        ] = {}
        ready: list[_Acquired] = []
        stopped = False
        pool = execution_port().held_threads("universe-onboarding", workers=width)
        refill: Future[None] | None = None
        refill_gate = Lock()
        # The Host's stop, read before each ticker's download: the fetch threads do not carry it.
        host_stopping = stop_predicate()

        def fetch(item: CurrentUniverseOnboardingListing) -> tuple[HydrationEvidence, float]:
            # The download boundary: a ticker the stop reaches before its fetch starts is not
            # fetched, and stays pending for the Task's resumption.
            if host_stopping():
                raise _NotFetched
            return self._fetch_hydration_timed(item)

        def stop_refill(applied: Future[None]) -> None:
            with refill_gate:
                if not applied.done():
                    applied.set_result(None)

        def refill_until_applied(applied: Future[None]) -> None:
            # Leave the caller's slot for an audit fallback. Buffer at most one
            # chunk of completed evidence beside those fetch slots.
            fetch_slots = width - 1
            active = set(pending)
            while queued and len(pending) < fetch_slots + self.hydration_chunk_size:
                if applied.done() or stop_reason() or host_stopping():
                    return
                finished = {future for future in active if future.done()}
                for future in finished:
                    if future.cancelled():
                        return
                    error = future.exception(timeout=0)
                    if error is not None and (
                        not isinstance(error, ProviderFetchError)
                        or error.code in DEFERRED_PROVIDER_CODES
                    ):
                        return
                active.difference_update(finished)
                if len(active) < fetch_slots:
                    with refill_gate:
                        if applied.done():
                            return
                        item = queued.popleft()
                        future = pool.submit(fetch, item)
                        pending[future] = item
                        active.add(future)
                else:
                    waiters: tuple[Future[Any], ...] = (*active, applied)
                    pool.wait_next(waiters)

        try:
            # Once the Host stops, no next ticker starts: the downloads in flight settle and every
            # finished one is applied below, so the Task resumes after them.
            while not stopped and (pending or (queued and not host_stopping())):
                if not failures:
                    while queued and len(pending) < width and not host_stopping():
                        item = queued.popleft()
                        pending[pool.submit(fetch, item)] = item
                if pending and failures:
                    self._hold.release()
                    settling, pending = pending, {}
                    pool.cancel_batch(settling)
                    pending = {
                        future: item for future, item in settling.items() if not future.cancelled()
                    }
                if not pending:
                    break
                if not any(future.done() for future in pending):
                    self._hold.release()
                done = pool.wait_next(pending)
                for future in sorted(done, key=lambda value: pending[value].listing_id):
                    item = pending.pop(future)
                    if not future.cancelled() and isinstance(future.exception(), _NotFetched):
                        queued.append(item)  # never fetched: the stop came first
                        continue
                    self._hold.take()
                    self._accept_download(item, future, ready, failures, observed_at=observed_at)
                    if len(ready) == self.hydration_chunk_size:
                        applied: Future[None] = Future()
                        refill = (
                            pool.submit(refill_until_applied, applied)
                            if queued and width > 1 and not (failures or stopped)
                            else None
                        )
                        try:
                            failures.extend(
                                self._advance_acquired(
                                    ready,
                                    observed_at=observed_at,
                                    timed=True,
                                    on_provider_refusal=partial(stop_refill, applied)
                                    if refill is not None
                                    else None,
                                )
                            )
                        finally:
                            stop_refill(applied)
                            if refill is not None:
                                if not refill.done():
                                    pool.wait_next((refill,))
                                refill.result(timeout=0)
                                refill = None
                        ready.clear()
                        if (queued or pending) and not failures and checkpoint is not None:
                            self._hold.release()
                            if not checkpoint():
                                stopped = True
                                break
            if ready:
                with self._retained():
                    failures.extend(
                        self._advance_acquired(ready, observed_at=observed_at, timed=True)
                    )
        finally:
            self._hold.release()
            if refill is not None:
                pool.cancel_batch((refill,))
            pool.cancel_batch(pending)
        return failures, stopped or bool(queued)

    def _accept_download(
        self,
        item: CurrentUniverseOnboardingListing,
        future: Future[tuple[HydrationEvidence, float]],
        ready: list[_Acquired],
        failures: list[tuple[CurrentUniverseOnboardingListing, ProviderFetchError]],
        *,
        observed_at: datetime,
    ) -> None:
        """Settle a download using the existing per-listing admission and refusal rules."""
        try:
            evidence, network_elapsed = future.result(timeout=0)
        except ProviderFetchError as error:
            if error.code in DEFERRED_PROVIDER_CODES:
                failures.append((item, error))
            else:
                self._record_listing_failure(
                    item, code=error, observed_at=observed_at, state="RAW_FAILED"
                )
        else:
            self._record_elapsed(
                "raw_network", network_elapsed, {"listing_count": 1, "provider_calls": 1}
            )
            batch = self._sanitize_hydrated(item, evidence, observed_at=observed_at)
            if batch is not None:
                ready.append((item, batch, evidence))

    def _advance_remaining(
        self,
        items: Sequence[CurrentUniverseOnboardingListing],
        *,
        retained: set[str],
        observed_at: datetime,
    ) -> list[tuple[CurrentUniverseOnboardingListing, ProviderFetchError]]:
        """Advance a batch that uses retained history or the ordinary serial provider path."""
        failures = []
        acquired: list[_Acquired] = []
        ordered = (
            *(item for item in items if item.state != "PENDING"),
            *(
                item
                for item in items
                if item.state == "PENDING" and item.listing_id not in retained
            ),
            *(item for item in items if item.state == "PENDING" and item.listing_id in retained),
        )
        host_stopping = stop_predicate()
        for item in ordered:
            if host_stopping():
                break  # no next ticker once the Host stops; what was acquired is applied below
            if item.state == "PENDING" and item.listing_id not in retained:
                refreshed = self._refresh_raw(item, observed_at=observed_at)
                if isinstance(refreshed, ProviderFetchError):
                    failures.append((item, refreshed))
                elif refreshed is not None:
                    acquired.append((item, refreshed, None))
                continue
            if item.state == "PENDING":
                result = self._advance_listing_without_evidence(item, observed_at=observed_at)
            else:
                with self._retained():
                    result = self._advance_listing_without_evidence(item, observed_at=observed_at)
            if isinstance(result, ProviderFetchError):
                failures.append((item, result))
        if acquired:
            with self._retained():
                failures.extend(self._advance_acquired(acquired, observed_at=observed_at))
        return failures

    def _fetch_hydration_with_retry(
        self, item: CurrentUniverseOnboardingListing
    ) -> HydrationEvidence:
        if not isinstance(self.provider, HistoricalHydrationProvider):
            raise TypeError("provider does not implement historical hydration")
        listing = self._listing(item.listing_id)
        return acquire_hydration(
            self.provider,
            listing_id=listing.listing_id,
            provider_symbol=listing.provider_symbol,
            start=self.history_start,
            end=self.as_of_session,
            retry_budget=self.retry_budget,
        )

    def _fetch_hydration_timed(
        self, item: CurrentUniverseOnboardingListing
    ) -> tuple[HydrationEvidence, float]:
        started = time.perf_counter()
        return self._fetch_hydration_with_retry(item), time.perf_counter() - started

    def _sanitize_hydrated(
        self,
        item: CurrentUniverseOnboardingListing,
        evidence: HydrationEvidence,
        *,
        observed_at: datetime,
    ) -> SanitizedColumns | None:
        """Sanitize one hydrated unit's raw payload; None when it is refused."""
        started = time.perf_counter()
        batch = self._sanitize_bars(item, evidence.daily_rows, observed_at=observed_at)
        if batch is not None:
            self._record_timing(
                "sanitizer", started, {"listing_count": 1, "row_count": batch.bars.num_rows}
            )
        return batch

    def _sanitize_bars(
        self,
        item: CurrentUniverseOnboardingListing,
        daily_rows: Sequence[Mapping[str, Any]],
        *,
        observed_at: datetime,
    ) -> SanitizedColumns | None:
        """Check the listing's qualified calendar before any of its bars can be staged."""
        symbol = self._listing(item.listing_id).symbol
        try:
            batch = sanitize_columns(
                self.acquisition_manifest, self.provider.name, {symbol: daily_rows}, (symbol,)
            )
            if not batch.bars.num_rows:
                raise ValueError("sanitized payload has no bars")
        except ValueError as error:
            code = f"data.sanitizer.{getattr(error, 'code', 'corrupted_payload').lower()}"
        else:
            schedule = self._calendar_schedule(item.calendar_id, observed_at=observed_at)
            dates = batch.bars["session_date"]
            on_calendar = pc.is_in(dates, value_set=schedule["session_date"])
            if pc.all(on_calendar).as_py():
                return batch
            outside = pc.filter(dates, pc.invert(on_calendar))
            bounds = pc.min_max(outside).as_py()
            start, end = (
                min(self.history_start, bounds["min"]),
                max(self.as_of_session, bounds["max"]),
            )
            in_range = pc.and_(
                pc.greater_equal(outside, self.history_start),
                pc.less_equal(outside, self.as_of_session),
            )
            if not pc.any(in_range).as_py():
                # A provider may return dates outside its requested range. Read the same
                # venue for those dates before any bar from this batch reaches staging.
                extended = materialize_calendar_schedule(
                    (item.calendar_id,),
                    start=start,
                    end=end,
                    as_of_timestamp=max(
                        observed_at,
                        datetime.combine(end, datetime.max.time(), tzinfo=UTC),
                    ),
                )
                if pc.all(pc.is_in(outside, value_set=extended["session_date"])).as_py():
                    return batch
            code = BAR_SESSION_NOT_TRADING
        self._record_listing_failure(item, code=code, observed_at=observed_at, state="RAW_FAILED")
        return None

    @spanned("write", "onboarding_listings")
    def _advance_acquired(
        self,
        acquired: Sequence[_Acquired],
        *,
        observed_at: datetime,
        timed: bool = False,
        on_provider_refusal: Callable[[], None] | None = None,
    ) -> list[tuple[CurrentUniverseOnboardingListing, ProviderFetchError]]:
        """Stage a chunk's acquired payloads in one transaction, qualify them in one read, then
        audit those that pass in one transaction; each unit ends where it ends alone. Returns
        the provider-wide refusals."""
        persistence_started = time.perf_counter()
        through_by_listing = self.store.stage_onboarding_batch(
            self.acquisition_manifest,
            [
                (batch, f"{self.onboarding_id}:raw:{item.listing_id}")
                for item, batch, _evidence in acquired
            ],
            onboarding_id=self.onboarding_id,
            observed_at=observed_at,
            provisional={
                item.listing_id: evidence.provisional_sessions[-1]
                for item, _batch, evidence in acquired
                if evidence is not None and evidence.provisional_sessions
            },
        )
        if timed:
            self._record_timing(
                "raw_persistence",
                persistence_started,
                {
                    "listing_count": len(acquired),
                    "row_count": sum(batch.bars.num_rows for _item, batch, _evidence in acquired),
                },
            )
        for item, _batch, _evidence in acquired:
            self._announce(
                item,
                state="RAW_READY",
                raw_through=through_by_listing[item.listing_id],
                observed_at=observed_at,
                origin="ACQUIRED",
            )
        quality_started = time.perf_counter()
        passing = self._qualify_listings([item for item, *_ in acquired], observed_at=observed_at)
        if timed:
            self._record_timing(
                "calendar_quality",
                quality_started,
                {"listing_count": len(acquired), "qualified_count": len(passing)},
            )
        qualified = [
            (item, evidence) for item, _batch, evidence in acquired if item.listing_id in passing
        ]
        if not qualified:
            return []
        audit_started = time.perf_counter()
        refused = self._audit_staged(
            qualified, observed_at=observed_at, on_provider_refusal=on_provider_refusal
        )
        if timed:
            self._record_timing("action_audit", audit_started, {"listing_count": len(qualified)})
        return refused

    def _record_timing(
        self,
        stage: str,
        started: float,
        metrics: Mapping[str, object],
    ) -> None:
        if self.timing_sink is not None:
            self.timing_sink(stage, time.perf_counter() - started, metrics)

    def _record_elapsed(self, stage: str, elapsed: float, metrics: Mapping[str, object]) -> None:
        if self.timing_sink is not None:
            self.timing_sink(stage, elapsed, metrics)

    def _advance_listing_without_evidence(
        self, item: CurrentUniverseOnboardingListing, *, observed_at: datetime
    ) -> ProviderFetchError | None:
        state = item.state
        if state == "PENDING":
            result = self._refresh_retained_raw(item, observed_at=observed_at)
            if isinstance(result, ProviderFetchError):
                return result
            if result != "READY":
                return None
            state = "RAW_READY"
        if state == "RAW_READY":
            if item.listing_id not in self._qualify_listings((item,), observed_at=observed_at):
                return None
            state = "QUALITY_ELIGIBLE"
        if state == "QUALITY_ELIGIBLE":
            result = self._audit_feature_admission(item, observed_at=observed_at)
            return result if isinstance(result, ProviderFetchError) else None
        return None

    def _refresh_retained_raw(
        self, item: CurrentUniverseOnboardingListing, *, observed_at: datetime
    ) -> str | ProviderFetchError:
        """Reuse durable history and fetch only a retained listing's missing tail."""
        listing = self._listing(item.listing_id)
        existing = self.store.raw_bar_sessions(item.listing_id, through=self.as_of_session)
        if not existing:
            self._record_listing_failure(
                item,
                code="data.retained_history_not_reusable",
                observed_at=observed_at,
                state="RAW_FAILED",
            )
            return "FAILED"
        raw_through = existing[-1]
        tail_acquired = raw_through < self.as_of_session
        if raw_through < self.as_of_session:
            overlap_start = max(self.history_start, raw_through - timedelta(days=45))
            for attempt in range(1, self.retry_budget + 1):
                try:
                    evidence = self._read_since(listing, overlap_start)
                    if self._moves_the_kept(listing, evidence.actions, overlap_start, raw_through):
                        evidence = self._read_since(listing, existing[0])
                except KeyError:
                    self._record_listing_failure(
                        item,
                        code="data.symbol_mismatch",
                        observed_at=observed_at,
                        state="RAW_FAILED",
                    )
                    return "FAILED"
                except ProviderFetchError as exc:
                    if exc.retryable and attempt < self.retry_budget:
                        exc.backed_off(attempt, self.retry_budget)
                        continue
                    if exc.code in DEFERRED_PROVIDER_CODES:
                        return exc
                    self._record_listing_failure(
                        item, code=exc, observed_at=observed_at, state="RAW_FAILED"
                    )
                    return "FAILED"
                if (through := self._lay_down(item, evidence, observed_at=observed_at)) is None:
                    return "FAILED"
                self._mark_listing(
                    item,
                    state="RAW_READY",
                    observed_at=observed_at,
                    origin="RETAINED",
                    raw_through=through,
                    tail_acquired=True,
                )
                try:
                    audited = self._complete_retained_action_audit(
                        item, evidence=evidence, observed_at=observed_at
                    )
                except ProviderFetchError as exc:
                    if exc.code in DEFERRED_PROVIDER_CODES:
                        return exc
                    self._record_listing_failure(
                        item, code=exc, observed_at=observed_at, state="AUDIT_FAILED"
                    )
                    return "FAILED"
                if not audited:
                    return "FAILED"
                self._admit_audited(observed_at)
                return "READY"
        self._mark_listing(
            item,
            state="RAW_READY",
            raw_through=raw_through,
            observed_at=observed_at,
            origin="RETAINED",
            tail_acquired=tail_acquired,
        )
        return "READY"

    def _lay_down(
        self,
        item: CurrentUniverseOnboardingListing,
        evidence: HydrationEvidence,
        *,
        observed_at: datetime,
    ) -> date | None:
        """Keep a retained listing's read for its audit, and answer the session it reaches; None
        where its bars are refused, which is recorded."""
        batch = self._sanitize_bars(item, evidence.daily_rows, observed_at=observed_at)
        if batch is None:
            return None
        return self.store.stage_onboarding_batch(
            self.acquisition_manifest,
            ((batch, f"{self.onboarding_id}:retained-tail:{item.listing_id}"),),
            onboarding_id=self.onboarding_id,
            observed_at=observed_at,
            provisional={item.listing_id: evidence.provisional_sessions[-1]}
            if evidence.provisional_sessions
            else {},
        )[item.listing_id]

    def _laid_down(self, item: CurrentUniverseOnboardingListing) -> pa.Table:
        """The kept bars under those read for the audit."""
        return self.store._onboarding_bar_table(
            self.onboarding_id, (item.listing_id,), through=self.as_of_session
        )

    def _read_since(self, listing: ManifestListing, start: date) -> HydrationEvidence:
        """A listing's bars, actions and adjusted closes from `start`."""
        if isinstance(self.provider, HistoricalHydrationProvider):
            return self.provider.fetch_hydration(
                listing_id=listing.listing_id,
                provider_symbol=listing.provider_symbol,
                start=start,
                end=self.as_of_session,
            )
        payload = self.provider.fetch_daily(
            (listing.provider_symbol,), start=start, end=self.as_of_session
        )
        return replace(
            self._actions_since(listing, start), daily_rows=tuple(payload[listing.provider_symbol])
        )

    def _actions_since(self, listing: ManifestListing, start: date) -> HydrationEvidence:
        """A listing's actions and adjusted closes from `start`, with no bar."""
        asked = {
            "listing_id": listing.listing_id,
            "provider_symbol": listing.provider_symbol,
            "start": start,
            "end": self.as_of_session,
        }
        return HydrationEvidence(
            daily_rows=(),
            actions=tuple(self.provider.fetch_action_history(**asked)),
            adjusted_closes=tuple(self.provider.fetch_adjusted_close_history(**asked)),
        )

    def _moves_the_kept(
        self,
        listing: ManifestListing,
        actions: Iterable[CorporateActionEvent],
        start: date,
        through: date,
    ) -> bool:
        """Whether a read from `start` moves the history kept `through` a session by more than one
        scale, so that all of it is read, as the daily update does: an action there that the read
        corrects, withdraws or tells late, or a split since, which divides every earlier price."""
        kept = self.store.actions(listing.listing_id)
        held, told = acted(one for one in kept if one.effective_date >= start), acted(actions)
        return bool(held - told) or any(
            one.effective_date <= through or one.action_kind == "SPLIT"
            for one in actions
            if acted((one,)) - held
        )

    def _complete_retained_action_audit(
        self,
        item: CurrentUniverseOnboardingListing,
        *,
        evidence: HydrationEvidence | None,
        observed_at: datetime,
    ) -> ActionAuditReceipt | None:
        """Splice bounded fresh evidence onto durable history before publication."""
        with self._hold.released():
            listing = self._listing(item.listing_id)
            existing = self.store.raw_bar_sessions(item.listing_id, through=self.as_of_session)
            kept = self.store.provider_adjusted_closes(item.listing_id, through=self.as_of_session)
            moved = False
            if evidence is None:
                start = max(self.history_start, existing[-1] - timedelta(days=45))
                evidence = self._actions_since(listing, start)
                moved = self._moves_the_kept(listing, evidence.actions, start, existing[-1])
            bars = self._laid_down(item)
            scale = None if moved else self._scale(kept, evidence, bars)
            if whole := scale is None:
                evidence, scale = self._read_since(listing, existing[0]), 1.0
        # A whole read may tell a split that the days laid down before it do not carry.
        if whole and self._lay_down(item, evidence, observed_at=observed_at) is None:
            return None
        with self._hold.released():
            bars = self._laid_down(item) if whole else bars
            since = min((one.session_date for one in evidence.adjusted_closes), default=date.max)
            actions = [a for a in self.store.actions(item.listing_id) if a.effective_date < since]
            actions += evidence.actions
            adjusted = {
                one.session_date: replace(one, adjusted_close=one.adjusted_close * scale)
                for one in kept
            } | {one.session_date: one for one in evidence.adjusted_closes}
        try:
            with self.store.writing():
                return self.store.complete_onboarding_audit(
                    self.acquisition_manifest,
                    (
                        ActionAuditObservation(
                            listing_id=item.listing_id,
                            provider=self.provider.name,
                            actions=tuple(
                                sorted(actions, key=lambda a: (a.effective_date, a.action_kind))
                            ),
                            adjusted_closes=tuple(adjusted[day] for day in sorted(adjusted)),
                            history_start=bars.column("session_date")[0].as_py(),
                            history_end=self.as_of_session,
                            observed_at=observed_at,
                        ),
                    ),
                    onboarding_id=self.onboarding_id,
                    rebase_agreement=self.rebase_agreement,
                )[0]
        except ValueError:
            self._record_listing_failure(
                item,
                code="data.retained_action_evidence_not_reusable",
                observed_at=observed_at,
                state="AUDIT_FAILED",
            )
            return None

    def _scale(
        self,
        kept: Sequence[ProviderAdjustedClosePoint],
        evidence: HydrationEvidence,
        bars: pa.Table,
    ) -> float | None:
        """What brings the kept adjusted closes to the scale of a later read: one where no action
        came since or the read holds them all, else the store's own rule for the dividends since
        (`tail_rescale`), or None where they do not explain it. The newest kept close is no
        evidence, since its source may have settled it after it was read."""
        read = evidence.adjusted_closes
        since = [a for a in evidence.actions if kept and a.effective_date > kept[-1].session_date]
        if not since or not read or read[0].session_date <= kept[0].session_date:
            return 1.0
        prior, observed = (
            AdjustedHistory.from_mapping({one.session_date: one.adjusted_close for one in points})
            for points in (kept[:-1], read)
        )
        raw = AdjustedHistory(
            bars.column("session_date").to_numpy(), bars.column("close").to_numpy()
        )
        return tail_rescale(prior, observed, self.adjusted_tolerance, implied_factors(since, raw))

    def _defer_hydration(
        self,
        failures: Sequence[tuple[CurrentUniverseOnboardingListing, ProviderFetchError]],
        *,
        settled_at: datetime,
        workers: int,
    ) -> HydrationDeferred:
        codes = {exc.code for _item, exc in failures}
        failure_code = next(code for code in DEFERRED_PROVIDER_CODES if code in codes)
        affected = tuple(
            sorted(
                item.listing_id
                for item in self.store.current_universe_onboarding_listings(self.onboarding_id)
                if item.state in {"PENDING", "RAW_READY", "QUALITY_ELIGIBLE"}
            )
        )
        if not affected:
            affected = tuple(sorted(item.listing_id for item, _exc in failures))
        affected_hash = tagged_blake3(identity_blake3("|".join(affected).encode("utf-8")))
        defer_count = self.store.hydration_defer_count(self.onboarding_id)
        policy = {
            "chunk_size": self.hydration_chunk_size,
            "retry_delay_seconds": PROVIDER_RETRY_DELAYS,
            "maximum_jitter_seconds": PROVIDER_RETRY_JITTER,
            "degradation": "halve_to_one",
        }
        policy_hash = canonical_hash(policy)
        retry_after = provider_retry_at(settled_at, self.onboarding_id, defer_count)
        retry_parts = (
            self.onboarding_id,
            failure_code,
            settled_at.isoformat(),
            str(workers),
            affected_hash,
            policy_hash,
        )
        deferred_id = tagged_blake3(identity_blake3("|".join(retry_parts).encode("utf-8")))
        deferred = HydrationDeferred(
            onboarding_id=self.onboarding_id,
            deferred_retry_id=deferred_id,
            failure_code=failure_code,
            retry_after_at=retry_after,
            observed_workers=workers,
            next_workers=max(1, workers // 2),
            affected_listing_set_hash=affected_hash,
            transport_policy_hash=policy_hash,
            created_at=settled_at,
        )
        self.store.record_hydration_deferred(deferred)
        return deferred

    @spanned("materialize", "raw_refresh")
    def _refresh_raw(
        self, item: CurrentUniverseOnboardingListing, *, observed_at: datetime
    ) -> SanitizedColumns | ProviderFetchError | None:
        """Fetch and sanitize one addition's history; None when the unit is refused."""
        listing = self._listing(item.listing_id)
        for attempt in range(1, self.retry_budget + 1):
            try:
                payload = self.provider.fetch_daily(
                    (listing.provider_symbol,),
                    start=self.history_start,
                    end=self.as_of_session,
                )
                rows = payload[listing.provider_symbol]
            except KeyError:
                self._record_listing_failure(
                    item, code="data.symbol_mismatch", observed_at=observed_at, state="RAW_FAILED"
                )
                return None
            except ProviderFetchError as exc:
                if exc.retryable and attempt < self.retry_budget:
                    exc.backed_off(attempt, self.retry_budget)
                    continue
                if exc.code in DEFERRED_PROVIDER_CODES:
                    return exc
                self._record_listing_failure(
                    item, code=exc, observed_at=observed_at, state="RAW_FAILED"
                )
                return None
            return self._sanitize_bars(item, rows, observed_at=observed_at)
        raise AssertionError("bounded raw refresh did not return")

    def _admit_audited(self, observed_at: datetime) -> None:
        """Admit the committed composite, then select what its checks may know."""
        with self._hold.released():
            with self.store.market_reads():
                pass
            port = history.store()
            self._selection_cutoff_us = (
                port.log.clock() if port is not None else world_reads.cutoff(observed_at)
            )

    def _calendar_schedule(self, calendar_id: str, *, observed_at: datetime) -> pa.Table:
        """The calendar's sessions from the history start, materialized once per runner."""
        schedule = self._calendar_cache.get(calendar_id)
        if schedule is None:
            schedule = (
                materialize_calendar_schedule(
                    (calendar_id,),
                    start=self.history_start,
                    end=self.as_of_session,
                    as_of_timestamp=observed_at,
                )
                if self.venue is None
                else market_schedule(
                    self.venue,
                    start=self.history_start,
                    end=self.as_of_session,
                    observed_at=observed_at,
                )
            )
            self._calendar_cache[calendar_id] = schedule
        return schedule

    def _qualify_listings(
        self, items: Sequence[CurrentUniverseOnboardingListing], *, observed_at: datetime
    ) -> set[str]:
        """The quality gate of several units (``_quality_verdicts``), its admissions recorded
        in one transaction. Returns the units that pass."""
        passing, admitted = self._quality_verdicts(items, observed_at=observed_at)
        if admitted:
            self._admit_qualities(admitted)
        return passing

    def _quality_verdicts(
        self, items: Sequence[CurrentUniverseOnboardingListing], *, observed_at: datetime
    ) -> tuple[set[str], list[_Admitted]]:
        """The quality gate of several units over one read of their rows, as columns.

        A unit's rows are its staged overlay, or its durable history when it has no stage. Each
        verdict is the one the unit gets alone: a staged unit that passes is only prechecked
        (its admission is published from world after its payload and audit have committed
        together); every other verdict is admitted. Returns the units that pass and the
        admissions to record.
        """
        listing_ids = [item.listing_id for item in items]
        table = self.store._onboarding_bar_table(
            self.onboarding_id, listing_ids, through=self.as_of_session
        ).select(_QUALITY_COLUMNS)
        staged = set(pc.unique(table.column("listing_id")).to_pylist())
        durable = [listing_id for listing_id in listing_ids if listing_id not in staged]
        if durable:
            if self._selection_cutoff_us is None:
                self._admit_audited(observed_at)
            with (
                self._hold.released(),
                self.store.market_reads(
                    cutoff_us=self._selection_cutoff_us or world_reads.cutoff(observed_at),
                    listings=durable,
                ) as (connection, relations),
            ):
                history = self.store._raw_bar_tables(
                    connection,
                    dict.fromkeys(durable, self.history_start),
                    through=self.as_of_session,
                    tables=relations,
                )
            table = pa.concat_tables(
                [
                    table,
                    *(
                        history[each].select(_QUALITY_COLUMNS).cast(table.schema)
                        for each in durable
                    ),
                ]
            )
        schedules = {
            item.calendar_id: self._calendar_schedule(item.calendar_id, observed_at=observed_at)
            for item in items
        }
        verdicts = quality_verdicts(
            [(item.listing_id, item.symbol, item.calendar_id) for item in items],
            table,
            schedules,
            history_start=cast(date, self.history_start),  # set at __post_init__
            observed_at=observed_at,
            provider=self.provider.name,
            enough=RANKED_SESSIONS if self._takes_the_young else None,
        )
        passing: set[str] = set()
        admitted: list[_Admitted] = []
        for item, verdict in zip(items, verdicts, strict=True):
            if verdict.eligible:
                passing.add(item.listing_id)
                if item.listing_id in staged and verdict.diagnosed:
                    continue
            admitted.append(
                (
                    item,
                    CurrentUniverseQualityAdmission(
                        onboarding_id=self.onboarding_id,
                        listing_id=item.listing_id,
                        eligible=verdict.eligible,
                        expected_sessions=verdict.expected_sessions,
                        observed_sessions=verdict.observed_sessions,
                        missing_sessions=verdict.missing_sessions,
                        missing_ratio=verdict.missing_ratio,
                        maximum_consecutive_gap=verdict.maximum_consecutive_gap,
                        reasons=verdict.reasons,
                        evaluated_at=observed_at,
                    ),
                )
            )
        return passing, admitted

    def _audit_feature_admission(
        self,
        item: CurrentUniverseOnboardingListing,
        *,
        observed_at: datetime,
        evidence: HydrationEvidence | None = None,
    ) -> str | ProviderFetchError:
        listing = self._listing(item.listing_id)
        bars = self.store._onboarding_bar_table(
            self.onboarding_id, (item.listing_id,), through=self.as_of_session
        )
        pending = bool(bars.num_rows)
        if not pending:
            with self._hold.released():
                bars = self.store.raw_bar_tables(
                    {item.listing_id: None},
                    through=self.as_of_session,
                    cutoff_us=self._selection_cutoff_us or world_reads.cutoff(observed_at),
                )[item.listing_id]
        if not bars.num_rows:
            self._record_listing_failure(
                item, code="data.no_raw_history", observed_at=observed_at, state="AUDIT_FAILED"
            )
            return "FAILED"
        bar_sessions = bars.column("session_date")
        sessions = bar_sessions.to_numpy()
        with self._hold.released():
            receipt = (
                None
                if pending
                else self.store.reusable_action_audit_receipt(
                    self.acquisition_manifest,
                    listing_id=item.listing_id,
                    provider=self.provider.name,
                    requested_as_of=self.as_of_session,
                    now=observed_at,
                    cutoff_us=self._selection_cutoff_us,
                )
            )
        if receipt is None and not pending and item.listing_id in set(self.retained_listing_ids):
            receipt = self._retained_audit_chain(item, observed_at=observed_at)
        if receipt is None and not pending and item.listing_id in set(self.retained_listing_ids):
            self._record_listing_failure(
                item,
                code="data.retained_action_evidence_not_reusable",
                observed_at=observed_at,
                state="AUDIT_FAILED",
            )
            return "FAILED"
        try:
            if receipt is None:
                if pending and item.listing_id in set(self.retained_listing_ids):
                    receipt = self._complete_retained_action_audit(
                        item, evidence=evidence, observed_at=observed_at
                    )
                    if receipt is None:
                        return "FAILED"
                else:
                    receipt = self._complete_action_audit(
                        item,
                        listing.provider_symbol,
                        sessions,
                        observed_at=observed_at,
                        evidence=evidence,
                    )
        except ProviderFetchError as exc:
            if exc.code in DEFERRED_PROVIDER_CODES:
                return exc
            self._record_listing_failure(
                item, code=exc, observed_at=observed_at, state="AUDIT_FAILED"
            )
            return "FAILED"
        except ValueError:
            self._record_listing_failure(
                item,
                code="data.action_audit_invalid",
                observed_at=observed_at,
                state="AUDIT_FAILED",
            )
            return "FAILED"
        assert receipt is not None
        self._admit_audited(observed_at)
        if pending and item.listing_id not in self._qualify_listings(
            (item,), observed_at=observed_at
        ):
            return "FAILED"
        with self._hold.released():
            adjusted = self.store.provider_adjusted_closes(
                item.listing_id,
                through=self.as_of_session,
                start=bar_sessions[0].as_py(),
                cutoff_us=self._selection_cutoff_us or world_reads.cutoff(observed_at),
            )
        if not _same_sessions(adjusted, sessions):
            self._record_listing_failure(
                item,
                code="data.provider_adjusted_series_incomplete",
                observed_at=observed_at,
                state="AUDIT_FAILED",
            )
            return "FAILED"
        self._mark_listing(item, state="FEATURE_READY", observed_at=observed_at, origin="LOCAL")
        return "READY"

    def _retained_audit_chain(
        self, item: CurrentUniverseOnboardingListing, *, observed_at: datetime
    ) -> ActionAuditReceipt | None:
        """Complete retained coverage from its unchanged anchor and current rolling proof.

        A same-session roster change needs no new tail. Its daily audit still
        covers only the rolling range: retain both witnesses as recorded,
        never manufacture a fresh full-history Provider receipt.
        """
        anchors = self.store.latest_action_audit_receipts(
            (item.listing_id,), provider=self.provider.name
        )
        links = self.store.latest_action_audit_receipts(
            (item.listing_id,),
            requested_as_of=self.as_of_session,
            provider=self.provider.name,
        )
        anchor, link = anchors.get(item.listing_id), links.get(item.listing_id)
        if anchor is None or link is None or anchor.mapping_revision != link.mapping_revision:
            return None
        anchor = self.store.verified_action_audit_receipt(
            self.acquisition_manifest,
            receipt_hash=anchor.receipt_hash,
            listing_id=item.listing_id,
            requested_as_of=anchor.requested_as_of,
            now=observed_at,
            allow_historical=True,
            provider=self.provider.name,
            cutoff_us=self._selection_cutoff_us,
        )
        link = self.store.verified_action_audit_receipt(
            self.acquisition_manifest,
            receipt_hash=link.receipt_hash,
            listing_id=item.listing_id,
            requested_as_of=self.as_of_session,
            now=observed_at,
            allow_equivalent_manifest=True,
            provider=self.provider.name,
            cutoff_us=self._selection_cutoff_us,
        )
        if anchor is None or link is None:
            return None
        sessions = self.store.raw_bar_sessions(item.listing_id, through=self.as_of_session)
        if not sessions or any(
            not (
                anchor.history_start <= session <= anchor.history_end
                or link.history_start <= session <= link.history_end
            )
            for session in sessions
        ):
            return None
        return link

    def _audit_staged(
        self,
        staged: Sequence[tuple[CurrentUniverseOnboardingListing, HydrationEvidence | None]],
        *,
        observed_at: datetime,
        on_provider_refusal: Callable[[], None] | None = None,
    ) -> list[tuple[CurrentUniverseOnboardingListing, ProviderFetchError]]:
        """``_audit_feature_admission`` of a chunk's staged units that passed their precheck:
        each unit's evidence first, then every payload and audit published in one transaction,
        then the admission each unit gets from world. A refusal rolls the chunk back whole and
        its halves are published apart (``_publish_audits``). Returns provider-wide refusals."""
        listing_ids = [item.listing_id for item, _ in staged]
        table, bounds = _rows_by_listing(
            self.store._onboarding_bar_table(
                self.onboarding_id, listing_ids, through=self.as_of_session
            ).select(["listing_id", "session_date"]),
            listing_ids,
        )
        dates = table.column("session_date").to_numpy(zero_copy_only=False)
        refused: list[tuple[CurrentUniverseOnboardingListing, ProviderFetchError]] = []
        audited: list[_StagedAudit] = []
        for index, (item, evidence) in enumerate(staged):
            sessions = dates[bounds[index] : bounds[index + 1]]
            if not sessions.size:
                self._record_listing_failure(
                    item, code="data.no_raw_history", observed_at=observed_at, state="AUDIT_FAILED"
                )
                continue
            hydrated = (
                self._hydration_evidence(sessions, evidence) if evidence is not None else None
            )
            try:
                observed = hydrated or self._provider_evidence(item, sessions)
            except (ProviderFetchError, ValueError) as exc:
                self._audit_refused(
                    item,
                    exc,
                    refused,
                    observed_at=observed_at,
                    on_provider_refusal=on_provider_refusal,
                )
                continue
            audited.append(
                (
                    item,
                    evidence if hydrated is not None else None,
                    sessions,
                    self._audit_observation(item, sessions, *observed, observed_at),
                )
            )
        audited = self._publish_audits(
            audited, refused, observed_at=observed_at, on_provider_refusal=on_provider_refusal
        )
        if not audited:
            return refused
        self._admit_audited(observed_at)
        passing, verdicts = self._quality_verdicts(
            [item for item, *_ in audited], observed_at=observed_at
        )
        admitted = [unit for unit in audited if unit[0].listing_id in passing]
        adjusted: dict[str, np.ndarray] = {}
        if admitted:
            with self._hold.released():
                adjusted = self.store._adjusted_sessions_by_listing(
                    {item.listing_id: sessions[0].item() for item, _e, sessions, _o in admitted},
                    through=self.as_of_session,
                    cutoff_us=self._selection_cutoff_us or world_reads.cutoff(observed_at),
                )
        ready, incomplete = [], []
        for item, _evidence, sessions, _observation in admitted:
            whole = np.array_equal(adjusted[item.listing_id], np.unique(sessions))
            (ready if whole else incomplete).append(item)
        # Both reads above are world's; the batch's admissions and its ready units then
        # commit together, and a unit whose adjusted series is incomplete ends alone after.
        if verdicts:
            self._admit_qualities(
                verdicts,
                outcomes=[(item.listing_id, "FEATURE_READY", None, None) for item in ready],
            )
        for item in incomplete:
            self._record_listing_failure(
                item,
                code="data.provider_adjusted_series_incomplete",
                observed_at=observed_at,
                state="AUDIT_FAILED",
            )
        for item in ready:
            self._announce(item, state="FEATURE_READY", observed_at=observed_at, origin="LOCAL")
        return refused

    @spanned("write", "onboarding_audits")
    def _publish_audits(
        self,
        audited: Sequence[_StagedAudit],
        refused: list[tuple[CurrentUniverseOnboardingListing, ProviderFetchError]],
        *,
        observed_at: datetime,
        on_provider_refusal: Callable[[], None] | None,
    ) -> list[_StagedAudit]:
        """Publish units' staged payloads and audits in one transaction, a refused group by its
        halves: a single unit publishes its prepared observation alone,
        one from hydrated evidence falling back to the Provider's as ``_complete_action_audit``
        does, so a refused unit ends with the code it gets alone. Returns the units published."""

        def publish(group: Sequence[_StagedAudit]) -> None:
            with self.store.writing():
                self.store.complete_onboarding_audit(
                    self.acquisition_manifest,
                    [observation for *_, observation in group],
                    onboarding_id=self.onboarding_id,
                )

        def alone(unit: _StagedAudit) -> bool:
            item, evidence, sessions, _observation = unit
            try:
                try:
                    publish((unit,))
                except ValueError:
                    if evidence is None:
                        raise
                    # Ephemeral evidence is an optimization, never an authority: a refused
                    # hydrated audit falls back to the established provider path.
                    observed = self._provider_evidence(item, sessions)
                    publish(
                        (
                            (
                                item,
                                None,
                                sessions,
                                self._audit_observation(item, sessions, *observed, observed_at),
                            ),
                        )
                    )
            except (ProviderFetchError, ValueError) as exc:
                self._audit_refused(
                    item,
                    exc,
                    refused,
                    observed_at=observed_at,
                    on_provider_refusal=on_provider_refusal,
                )
                return False
            return True

        def refused_index(group: Sequence[_StagedAudit], error: ValueError) -> int | None:
            listing_id = projection_refusal_listing(error)
            if listing_id is not None:
                return next(
                    (i for i, (unit, *_) in enumerate(group) if unit.listing_id == listing_id),
                    None,
                )
            return None

        return publish_in_halves(audited, publish, alone, refused_index=refused_index)

    def _audit_refused(
        self,
        item: CurrentUniverseOnboardingListing,
        exc: ProviderFetchError | ValueError,
        refused: list[tuple[CurrentUniverseOnboardingListing, ProviderFetchError]],
        *,
        observed_at: datetime,
        on_provider_refusal: Callable[[], None] | None,
    ) -> None:
        """Record a unit's audit refusal as ``_audit_feature_admission`` does."""
        if isinstance(exc, ProviderFetchError) and exc.code in DEFERRED_PROVIDER_CODES:
            if on_provider_refusal is not None:
                on_provider_refusal()
            refused.append((item, exc))
            return
        self._record_listing_failure(
            item,
            code=exc if isinstance(exc, ProviderFetchError) else "data.action_audit_invalid",
            observed_at=observed_at,
            state="AUDIT_FAILED",
        )

    def _audit_observation(
        self,
        item: CurrentUniverseOnboardingListing,
        sessions: np.ndarray,
        actions: Sequence[CorporateActionEvent],
        adjusted_closes: Sequence[ProviderAdjustedClosePoint],
        observed_at: datetime,
    ) -> ActionAuditObservation:
        return ActionAuditObservation(
            listing_id=item.listing_id,
            provider=self.provider.name,
            actions=actions,
            adjusted_closes=adjusted_closes,
            history_start=sessions[0].item(),
            history_end=self.as_of_session,
            observed_at=observed_at,
        )

    def _hydration_evidence(
        self, sessions: np.ndarray, evidence: HydrationEvidence
    ) -> tuple[tuple[CorporateActionEvent, ...], tuple[ProviderAdjustedClosePoint, ...]] | None:
        """The hydration's actions and adjusted closes over the unit's raw sessions; None when
        its adjusted sessions are not the raw bars'."""
        history_start: date = sessions[0].item()
        actions = tuple(
            action
            for action in evidence.actions
            if history_start <= action.effective_date <= self.as_of_session
        )
        adjusted_closes = tuple(
            point
            for point in evidence.adjusted_closes
            if history_start <= point.session_date <= self.as_of_session
        )
        if not _same_sessions(adjusted_closes, sessions):
            return None
        return actions, adjusted_closes

    def _provider_evidence(
        self, item: CurrentUniverseOnboardingListing, sessions: np.ndarray
    ) -> tuple[Sequence[CorporateActionEvent], Sequence[ProviderAdjustedClosePoint]]:
        """The Provider's actions and adjusted closes over the unit's raw sessions, fetched with
        the hold released."""
        provider_symbol = self._listing(item.listing_id).provider_symbol
        with self._hold.released():
            actions = self.provider.fetch_action_history(
                listing_id=item.listing_id,
                provider_symbol=provider_symbol,
                start=sessions[0].item(),
                end=self.as_of_session,
            )
            adjusted_closes = self.provider.fetch_adjusted_close_history(
                listing_id=item.listing_id,
                provider_symbol=provider_symbol,
                start=sessions[0].item(),
                end=self.as_of_session,
            )
        return actions, adjusted_closes

    def _complete_action_audit(
        self,
        item: CurrentUniverseOnboardingListing,
        provider_symbol: str,
        sessions: np.ndarray,
        *,
        observed_at: datetime,
        evidence: HydrationEvidence | None,
    ) -> ActionAuditReceipt:
        def complete(
            actions: Sequence[CorporateActionEvent],
            adjusted_closes: Sequence[ProviderAdjustedClosePoint],
        ) -> ActionAuditReceipt:
            with self.store.writing():
                return self.store.complete_onboarding_audit(
                    self.acquisition_manifest,
                    (
                        self._audit_observation(
                            item, sessions, actions, adjusted_closes, observed_at
                        ),
                    ),
                    onboarding_id=self.onboarding_id,
                )[0]

        if evidence is not None:
            observed = self._hydration_evidence(sessions, evidence)
            if observed is not None:
                try:
                    return complete(*observed)
                except ValueError:
                    # Ephemeral evidence is an optimization, never an authority.
                    # Any scope mismatch falls back to the established provider path.
                    pass
        return complete(*self._provider_evidence(item, sessions))

    def _listing(self, listing_id: str):
        listing = next(
            (item for item in self.acquisition_manifest.listings if item.listing_id == listing_id),
            None,
        )
        if listing is None:
            raise ValueError("onboarding listing is absent from acquisition manifest")
        return listing

    def _record_listing_failure(
        self,
        item: CurrentUniverseOnboardingListing,
        *,
        code: str | ProviderFetchError,
        observed_at: datetime,
        state: str,
    ) -> None:
        """Record what ended a listing: the source's own word that it has no such symbol by that,
        whatever code its reader gave it, and any other failure by its code."""
        if isinstance(code, ProviderFetchError):
            code = "data.empty_payload" if names_no_symbol(code) else code.code
        self.store.record_failures(
            (
                FailureEvidence(
                    item.listing_id,
                    self.acquisition_manifest.profile.market_profile_id,
                    code,
                    self.history_start,
                    self.as_of_session,
                    observed_at,
                ),
            )
        )
        self._mark_listing(
            item, state=state, failure_code=code, observed_at=observed_at, origin=None
        )

    def _quality_admission_hash(self, listings: Sequence[CurrentUniverseOnboardingListing]) -> str:
        listing_outcomes = [
            {
                "listing_id": item.listing_id,
                "state": item.state,
                "failure_code": item.failure_code,
                "raw_through": item.raw_through.isoformat() if item.raw_through else None,
            }
            for item in listings
        ]
        quality_admissions = [
            {
                "listing_id": admission.listing_id,
                "eligible": admission.eligible,
                "expected_sessions": admission.expected_sessions,
                "observed_sessions": admission.observed_sessions,
                "missing_sessions": admission.missing_sessions,
                "missing_ratio": admission.missing_ratio,
                "maximum_consecutive_gap": admission.maximum_consecutive_gap,
                "reasons": admission.reasons,
            }
            for admission in self.store.current_universe_quality_admissions(self.onboarding_id)
        ]
        return canonical_hash(
            {
                "listing_outcomes": listing_outcomes,
                "quality_admissions": quality_admissions,
                "retained_listing_ids_revalidated": sorted(self.retained_listing_ids),
            },
            ensure_ascii=False,
        )

    def _outcome(
        self,
        status: CurrentUniverseOnboardingStatus,
        *,
        research_manifest: UniverseManifest | None = None,
        failure_code: str | None = None,
        deferred: HydrationDeferred | None = None,
        listing_workbook_reused_on: date | None = None,
    ) -> CurrentUniverseOnboardingOutcome:
        listings = self.store.current_universe_onboarding_listings(self.onboarding_id)
        quality_reasons = (
            {
                item.listing_id: item.reasons
                for item in self.store.current_universe_quality_admissions(self.onboarding_id)
            }
            if any(item.state == "QUALITY_INELIGIBLE" for item in listings)
            else {}
        )
        exclusion_counts = dict.fromkeys(
            ("acquisition_failure", "history_ineligible", "quality_rejection"), 0
        )
        for item in listings:
            category = listing_outcome_category(
                item.state, quality_reasons.get(item.listing_id, ()), item.failure_code
            )
            if category is not None:
                exclusion_counts[category.lower()] += 1
        return CurrentUniverseOnboardingOutcome(
            onboarding_id=self.onboarding_id,
            status=status,
            candidates=len(listings),
            raw_ready=sum(
                item.state != "PENDING" and item.raw_through is not None for item in listings
            ),
            quality_eligible=sum(
                item.state in {"QUALITY_ELIGIBLE", "FEATURE_READY"} for item in listings
            ),
            feature_ready=sum(item.state == "FEATURE_READY" for item in listings),
            failed=sum(
                item.state in {"RAW_FAILED", "AUDIT_FAILED", "QUALITY_INELIGIBLE"}
                for item in listings
            ),
            research_manifest=research_manifest,
            failure_code=failure_code,
            deferred_retry_id=deferred.deferred_retry_id if deferred else None,
            retry_after_at=deferred.retry_after_at if deferred else None,
            next_workers=deferred.next_workers if deferred else None,
            exclusion_counts=exclusion_counts,
            listing_workbook_reused_on=listing_workbook_reused_on,
        )
