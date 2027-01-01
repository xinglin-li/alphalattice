"""Offline proof of a resumable full-current-universe onboarding task."""

from __future__ import annotations

import json
import threading
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import duckdb
import pytest
from scripts.run_current_universe_onboarding import _latest_common_us_session

from alphalattice.capabilities.data.calendar import materialize_calendar_schedule
from alphalattice.capabilities.domain_contracts.host_stop import host_stop_scope
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.operation_files import OperationFiles
from alphalattice.foundation.data_layer.store_move import switch
from alphalattice.foundation.market_data_ops.runtime import universe_onboarding as onboarding_module
from alphalattice.foundation.market_data_ops.runtime.universe_maintenance import (
    CurrentUniverseMaintenance,
    CurrentUniverseMaintenanceStatus,
)
from alphalattice.foundation.market_data_ops.runtime.universe_onboarding import (
    CurrentUniverseOnboarding,
    CurrentUniverseOnboardingStatus,
    ListingUnitObservation,
    listing_outcome_category,
)
from alphalattice.foundation.market_data_ops.sources.contracts import ProviderAdjustedClosePoint
from alphalattice.foundation.market_data_ops.sources.providers import (
    NO_SUCH,
    HydrationEvidence,
    ProviderFetchError,
)
from alphalattice.foundation.market_data_ops.sources.universe import (
    NASDAQ_100_STANDARD,
    ORIGINAL_RESEARCH_WHITELIST_STANDARD,
    CandidateMembershipEvidence,
    CurrentUniverseBootstrap,
    CurrentUniverseCandidate,
    CurrentUniverseCandidateManifest,
    ResearchWhitelistStandard,
    bootstrap_from_candidate_manifest_document,
    candidate_manifest_document,
)
from alphalattice.foundation.market_data_ops.storage import list_work_move, world_reads
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.kernel.identity import blake3_digest
from tests._support.old_stores import FETCHED, LIST_WORK, TOLD_SO_FAR, into, keep_rows
from tests.workspace_maintenance.audit_workspace import audit_one, receipts_for
from tests.workspace_maintenance.local_data_provider import flat_adjusted_close_history
from tests.workspace_maintenance.registries import market_on_log

AS_OF = date(2026, 7, 31)
OBSERVED_AT = datetime(2026, 8, 2, tzinfo=UTC)
PROFILE = (
    Path(__file__).resolve().parents[3]
    / "config"
    / "market-profiles"
    / "us-current-index-research.yaml"
)


def _admit(store, name: str, candidate, research, *, at: datetime) -> None:
    """The gateway found `research` fit, checked from `candidate`."""
    with world_reads.decisions(store.path).deciding() as decided:
        decided.admit(
            "blake3:" + name * 64,
            {
                "candidate_revision": candidate.revision_sha256,
                "manifest_id": research.manifest_id,
                "manifest_revision": research.revision_sha256,
                "market_session": AS_OF.isoformat(),
                "admitted": 1,
                "set_aside": 0,
            },
            round(at.timestamp() * 1_000_000),
            "{}",
        )


@pytest.fixture(scope="module")
def session_dates() -> tuple[date, ...]:
    schedule = materialize_calendar_schedule(
        ("XNAS",), start=date(2016, 7, 31), end=AS_OF, as_of_timestamp=OBSERVED_AT
    )
    return tuple(row["session_date"] for row in schedule.to_pylist())


def test_bulk_calendar_preserves_scalar_clocks_hashes_and_cutoff(monkeypatch):
    import pyarrow as pa

    from alphalattice.capabilities.data.calendar import (
        calendar_read_scope,
        calendar_schedule_schema,
        canonicalize_calendar_schedule,
        exchange_calendar,
        load_calendar_schedule,
    )
    from alphalattice.capabilities.data.errors import DataQualityError

    periods = (
        (date(2016, 8, 1), date(2026, 8, 3), datetime(2026, 8, 3, 23, tzinfo=UTC)),
        (date(2025, 11, 26), date(2025, 11, 28), datetime(2025, 11, 28, 17, 59, tzinfo=UTC)),
        (date(2025, 11, 26), date(2025, 11, 28), datetime(2025, 11, 28, 18, tzinfo=UTC)),
        (date(2026, 3, 6), date(2026, 3, 9), datetime(2026, 3, 9, 20, tzinfo=UTC)),
    )
    calendars = {name: exchange_calendar(name) for name in ("XNAS", "XNYS")}
    references = []
    for start, end, observed in periods:
        rows = []
        for name, calendar in calendars.items():
            for session in calendar.sessions_in_range(start, end):
                opened = calendar.session_open(session).to_pydatetime().astimezone(UTC)
                closed = calendar.session_close(session).to_pydatetime().astimezone(UTC)
                if closed <= observed:
                    rows.append(
                        dict(
                            calendar_id=name,
                            session_date=session.date(),
                            session_open_timestamp=opened,
                            session_close_timestamp=closed,
                        )
                    )
        references.append(
            canonicalize_calendar_schedule(
                pa.Table.from_pylist(rows, schema=calendar_schedule_schema())
            )
        )

    def no_scalar_lookup(*_args, **_kwargs):
        raise AssertionError("calendar clocks were fetched one cell at a time")

    for calendar in calendars.values():
        monkeypatch.setattr(calendar, "session_open", no_scalar_lookup)
        monkeypatch.setattr(calendar, "session_close", no_scalar_lookup)
    for (start, end, observed), expected in zip(periods, references, strict=True):
        actual = materialize_calendar_schedule(
            (" xnys ", "XNAS", "XNYS"), start=start, end=end, as_of_timestamp=observed
        )
        assert actual.equals(expected)
    clock_owners = {id(calendar): calendar for calendar in calendars.values()}
    reads: dict[int, list[tuple[date, date]]] = {owner: [] for owner in clock_owners}

    def counted_range(owner, original):
        def read(start, end):
            reads[owner].append((start, end))
            return original(start, end)

        return read

    with monkeypatch.context() as scoped:
        for owner, calendar in clock_owners.items():
            scoped.setattr(
                calendar, "sessions_in_range", counted_range(owner, calendar.sessions_in_range)
            )
        with calendar_read_scope():
            for i in (1, 2, 0, 3):
                start, end, observed = periods[i]
                actual = materialize_calendar_schedule(
                    ("XNYS", "XNAS"), start=start, end=end, as_of_timestamp=observed
                )
                assert actual.equals(references[i])
        expected_reads = [
            (periods[1][0], periods[1][1]),
            (periods[0][0], periods[1][0] - timedelta(days=1)),
            (periods[1][1] + timedelta(days=1), periods[0][1]),
        ]
        assert all(ranges == expected_reads for ranges in reads.values())
        start, end, observed = periods[1]
        assert materialize_calendar_schedule(
            ("XNYS", "XNAS"), start=start, end=end, as_of_timestamp=observed
        ).equals(references[1])
        assert all(ranges == [*expected_reads, (start, end)] for ranges in reads.values())
        for ranges in reads.values():
            ranges.clear()
        disjoint = (3, 1, 3)
        with calendar_read_scope():
            for i in disjoint:
                start, end, observed = periods[i]
                actual = materialize_calendar_schedule(
                    ("XNYS", "XNAS"), start=start, end=end, as_of_timestamp=observed
                )
                assert actual.equals(references[i])
        assert all(ranges == [periods[i][:2] for i in disjoint] for ranges in reads.values())
    shared = load_calendar_schedule(("XNYS", "XNAS"), start=periods[0][0], end=periods[0][1])

    def no_new_read(*_args, **_kwargs):
        raise AssertionError("a retained slice reloaded the exchange schedule")

    with monkeypatch.context() as retained:
        for calendar in calendars.values():
            retained.setattr(calendar, "sessions_in_range", no_new_read)
        for (start, end, observed), expected in zip(periods, references, strict=True):
            assert shared.closed(start=start, end=end, as_of_timestamp=observed).equals(expected)
    assert references[1].num_rows + 2 == references[2].num_rows
    for calendars_arg, start, end, observed, code in (
        (("UNKNOWN",), *periods[0], "data.provider_schema_drift"),
        (("XNYS",), periods[0][1], periods[0][0], periods[0][2], "data.provider_schema_drift"),
        (
            ("XNYS",),
            periods[0][0],
            periods[0][1],
            datetime(2026, 8, 3),
            "data.provider_schema_drift",
        ),
        (
            ("XNYS",),
            date(2026, 3, 9),
            date(2026, 3, 9),
            datetime(2026, 3, 9, 19, 59, tzinfo=UTC),
            "data.snapshot_incomplete",
        ),
    ):
        with pytest.raises(DataQualityError) as failure:
            materialize_calendar_schedule(
                calendars_arg, start=start, end=end, as_of_timestamp=observed
            )
        assert failure.value.failure.code == code


class FixtureProvider:
    name = "yfinance"

    def __init__(self, sessions: Sequence[date]) -> None:
        self.sessions = tuple(sessions)
        self.daily_calls: dict[str, int] = {}

    def fetch_daily(self, symbols: Sequence[str], *, start: date, end: date):
        symbol = symbols[0]
        self.daily_calls[symbol] = self.daily_calls.get(symbol, 0) + 1
        if symbol == "FAIL":
            raise ProviderFetchError(
                "data.provider_fetch_failed", "no such symbol", retryable=False, answer=NO_SUCH
            )
        selected = tuple(session for session in self.sessions if start <= session <= end)
        if symbol == "BAD":
            selected = tuple(
                session for index, session in enumerate(selected) if index < 100 or index >= 160
            )
        return {
            symbol: tuple(
                {
                    "session_date": session.isoformat(),
                    "open": 100.0,
                    "high": 101.0,
                    "low": 99.0,
                    "close": 100.0,
                    "volume": 1_000,
                    "split_ratio": 0.0,
                    "cash_dividend": 0.0,
                    "capital_gain": 0.0,
                }
                for session in selected
            )
        }

    def fetch_action_history(
        self, *, listing_id: str, provider_symbol: str, start: date, end: date
    ):
        del listing_id, provider_symbol, start, end
        return ()

    fetch_adjusted_close_history = flat_adjusted_close_history


class HydrationFixtureProvider(FixtureProvider):
    """Thread-safe one-response fixture with a durable 4→2→1 rate-limit scenario."""

    def __init__(self, sessions: Sequence[date], *, provider_wide_failures: int) -> None:
        super().__init__(sessions)
        self.provider_wide_failures = provider_wide_failures
        self.hydration_calls: dict[str, int] = {}
        self.fallback_adjusted_calls: dict[str, int] = {}
        self.worker_thread_ids: set[int] = set()
        self._lock = threading.Lock()

    def fetch_hydration(
        self,
        *,
        listing_id: str,
        provider_symbol: str,
        start: date,
        end: date,
    ) -> HydrationEvidence:
        with self._lock:
            self.worker_thread_ids.add(threading.get_ident())
            call = self.hydration_calls.get(provider_symbol, 0) + 1
            self.hydration_calls[provider_symbol] = call
        if provider_symbol in {"AAPL", "MSFT"} and call <= self.provider_wide_failures:
            raise ProviderFetchError("data.rate_limited", "fixture 429", retryable=True)
        selected = tuple(session for session in self.sessions if start <= session <= end)
        rows = tuple(
            {
                "session_date": session.isoformat(),
                "open": 100.0,
                "high": 101.0,
                "low": 99.0,
                "close": 100.0,
                "volume": 1_000,
                "split_ratio": 0.0,
                "cash_dividend": 0.0,
                "capital_gain": 0.0,
            }
            for session in selected
        )
        adjusted_sessions = selected[1:] if provider_symbol == "FAIL" else selected
        return HydrationEvidence(
            daily_rows=rows,
            actions=(),
            adjusted_closes=tuple(
                ProviderAdjustedClosePoint(
                    listing_id=listing_id,
                    provider=self.name,
                    session_date=session,
                    adjusted_close=100.0,
                )
                for session in adjusted_sessions
            ),
        )

    def fetch_adjusted_close_history(
        self, *, listing_id: str, provider_symbol: str, start: date, end: date
    ):
        self.fallback_adjusted_calls[provider_symbol] = (
            self.fallback_adjusted_calls.get(provider_symbol, 0) + 1
        )
        return super().fetch_adjusted_close_history(
            listing_id=listing_id,
            provider_symbol=provider_symbol,
            start=start,
            end=end,
        )


class ShortHistoryHydrationProvider(HydrationFixtureProvider):
    def fetch_hydration(self, **kwargs) -> HydrationEvidence:
        evidence = super().fetch_hydration(**kwargs)
        if kwargs["provider_symbol"] != "SHORT":
            return evidence
        cutoff = date(2021, 1, 4)
        return HydrationEvidence(
            daily_rows=tuple(
                row
                for row in evidence.daily_rows
                if date.fromisoformat(str(row["session_date"])) >= cutoff
            ),
            actions=evidence.actions,
            adjusted_closes=tuple(
                point for point in evidence.adjusted_closes if point.session_date >= cutoff
            ),
        )


class NotGivenProvider(HydrationFixtureProvider):
    """Gives no prices for the names in `withheld`."""

    withheld: frozenset[str] = frozenset()

    def fetch_hydration(self, **kwargs) -> HydrationEvidence:
        evidence = super().fetch_hydration(**kwargs)
        if kwargs["provider_symbol"] in self.withheld:
            raise ProviderFetchError("data.provider_fetch_failed", "no answer", retryable=False)
        return evidence


def _bootstrap(
    symbols: Sequence[str] = ("AAPL", "BAD", "FAIL", "MSFT"),
    standard: ResearchWhitelistStandard = ORIGINAL_RESEARCH_WHITELIST_STANDARD,
    read_at: datetime = OBSERVED_AT,
) -> CurrentUniverseBootstrap:
    candidates = tuple(
        CurrentUniverseCandidate(
            symbol=symbol,
            provider_symbol=symbol,
            source_memberships=(
                CandidateMembershipEvidence(index="NASDAQ100", company_name=symbol),
            ),
        )
        for symbol in symbols
    )
    provisional = CurrentUniverseCandidateManifest(
        created_at=read_at,
        as_of_timestamp=read_at,
        construction_rule=standard.construction_rule,
        data_validity_class=standard.data_validity_class,
        sources=(),
        candidates=candidates,
        content_hash="",
        minimum_history_calendar_years=standard.minimum_history_calendar_years,
        minimum_factor_listings=standard.minimum_factor_listings,
    )
    document = candidate_manifest_document(provisional)
    document.pop("content_hash")
    manifest = replace(
        provisional,
        content_hash=blake3_digest(
            json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        ),
    )
    return CurrentUniverseBootstrap(
        source_manifest=manifest,
        standard=standard,
    )


@pytest.mark.proves("market_data_ops.an_audited_batch_commits_its_outcomes_together")
def test_full_onboarding_resumes_without_refetching_and_freezes_quality_manifest(
    tmp_path, monkeypatch, request
) -> None:
    from alphalattice.foundation.data_layer.store import StorePort

    schedule = materialize_calendar_schedule(
        ("XNAS",),
        start=date(2016, 7, 31),
        end=AS_OF,
        as_of_timestamp=OBSERVED_AT,
    )
    sessions = tuple(row["session_date"] for row in schedule.to_pylist())
    provider = FixtureProvider(sessions)
    folder = tmp_path / "workspace"
    history.open_history("onboarding-fixture", "onboarding", folder, root=tmp_path / "data")
    request.addfinalizer(history.release_history)
    store = MarketDataRepository(folder)
    onboarding = CurrentUniverseOnboarding(
        store=store,
        bootstrap=_bootstrap(),
        profile_path=PROFILE,
        provider=provider,
        as_of_session=AS_OF,
    )
    world_calls = []
    quality_reads = []
    original_relations = world_reads.relations

    def counted(*args, **kwargs):
        world_calls.append(True)
        return original_relations(*args, **kwargs)

    monkeypatch.setattr(world_reads, "relations", counted)
    store.bootstrap(onboarding.acquisition_manifest)
    commit = StorePort.commit

    def completed(port, staged):
        result = commit(port, staged)
        if staged.table == "raw_bar":
            assert port.lake.execute(
                "SELECT count(*) FROM lake.world.raw_bar WHERE adjusted_close IS NULL"
            ).fetchall() == [(0,)], "world published an unaudited onboarding bar"
        return result

    monkeypatch.setattr(StorePort, "commit", completed)
    # A ready unit is written staged, then once ready.
    update = store.update_current_universe_onboarding_listing
    written: dict[str, list[str]] = {}

    def spied(**kwargs):
        for listing_id, state, *_ in kwargs["units"]:
            written.setdefault(listing_id, []).append(state)
        return update(**kwargs)

    monkeypatch.setattr(store, "update_current_universe_onboarding_listing", spied)
    # The optional observer is told each unit transition after the store recorded it:
    # one announcement per transition, in order, never for a unit that was not advanced.
    announced: list[ListingUnitObservation] = []

    def observe(item):
        announced.append(item)
        if item.state in {"RAW_READY", "QUALITY_ELIGIBLE", "QUALITY_INELIGIBLE"}:
            quality_reads.append((item.state, len(world_calls)))

    onboarding.listing_observer = observe

    first = onboarding.run(observed_at=OBSERVED_AT, work_budget=1)

    assert first.status is CurrentUniverseOnboardingStatus.RUNNING
    assert quality_reads[1][1] > quality_reads[0][1]
    assert provider.daily_calls == {"AAPL": 1}
    assert [(v.symbol, v.state, v.origin) for v in announced] == [
        ("AAPL", "RAW_READY", "ACQUIRED"),
        ("AAPL", "QUALITY_ELIGIBLE", "LOCAL"),
        ("AAPL", "FEATURE_READY", "LOCAL"),
    ]
    assert announced[0].raw_through == AS_OF
    assert announced[0].observed_at == OBSERVED_AT
    assert all(v.failure_code is None and not v.tail_acquired for v in announced)
    # One run loads the listing once: every transition it announces departs from that
    # loaded state (PENDING here); the observer follows the later ones itself.
    assert [v.run_start_state for v in announced] == ["PENDING"] * 3
    persisted = store.resumable_current_universe_onboarding_input(
        market_profile_id="us-current-index-research"
    )
    assert persisted is not None
    _onboarding_id, document, history_start, persisted_as_of = persisted

    resumed_runner = CurrentUniverseOnboarding(
        store=store,
        bootstrap=bootstrap_from_candidate_manifest_document(document),
        profile_path=PROFILE,
        provider=provider,
        as_of_session=persisted_as_of,
        history_start=history_start,
    )
    # Before its first chunk a resumed runner reports the retained counts without
    # advancing anything: the denominator and what the earlier run left behind.
    retained = resumed_runner.retained_progress()
    assert sum(retained.exclusion_counts.values()) == retained.failed == 0
    assert (retained.candidates, retained.raw_ready, retained.feature_ready, retained.failed) == (
        4,
        1,
        1,
        0,
    )
    assert provider.daily_calls == {"AAPL": 1}
    announced.clear()
    resumed_runner.listing_observer = announced.append
    resumed = resumed_runner.run(observed_at=OBSERVED_AT)

    assert resumed.status is CurrentUniverseOnboardingStatus.COMPLETED
    # A chunk fetches its units (a refusal is recorded at once), stages them, qualifies them,
    # then audits them: each unit's transitions in its order, the chunk's steps in theirs.
    assert [(v.symbol, v.state, v.origin) for v in announced] == [
        ("FAIL", "RAW_FAILED", None),
        ("BAD", "RAW_READY", "ACQUIRED"),
        ("MSFT", "RAW_READY", "ACQUIRED"),
        ("BAD", "QUALITY_INELIGIBLE", "LOCAL"),
        ("MSFT", "QUALITY_ELIGIBLE", "LOCAL"),
        ("MSFT", "FEATURE_READY", "LOCAL"),
    ], "AAPL, already admitted, is not announced again"
    assert set(announced[3].reasons) == {
        "maximum_consecutive_gap_exceeds_20:60",
        "missing_ratio_exceeds_0.02:60/2513",
    }
    assert announced[0].failure_code == "data.empty_payload", "the source has no such symbol"
    assert {v.run_start_state for v in announced} == {"PENDING"}
    assert resumed.research_manifest is not None
    assert tuple(item.symbol for item in resumed.research_manifest.listings) == ("AAPL", "MSFT")
    assert (
        store.current_quality_filtered_research_manifest(
            market_profile_id="us-current-index-research"
        )
        == resumed.research_manifest
    )
    assert provider.daily_calls["AAPL"] == 1
    assert provider.daily_calls["MSFT"] == 1
    assert resumed.feature_ready == 2
    ready = {item: states for item, states in written.items() if states[-1] == "FEATURE_READY"}
    assert len(ready) == 2, ready
    assert all(states == ["RAW_READY", "FEATURE_READY"] for states in ready.values()), ready
    assert resumed.failed == 2
    assert resumed.exclusion_counts == {
        "acquisition_failure": 1,
        "history_ineligible": 0,
        "quality_rejection": 1,
    }
    for code in ("data.provider_fetch_failed", "data.adjusted_close_unavailable"):
        assert listing_outcome_category("AUDIT_FAILED", failure_code=code) == "ACQUISITION_FAILURE"
    disclosure = store.latest_current_universe_onboarding_disclosure(
        market_profile_id="us-current-index-research"
    )
    assert disclosure is not None
    assert disclosure["candidate_listing_count"] == 4
    assert disclosure["state_counts"] == {
        "FEATURE_READY": 2,
        "QUALITY_INELIGIBLE": 1,
        "RAW_FAILED": 1,
    }
    failure_reasons = disclosure["failure_reason_counts"]
    assert failure_reasons["data.empty_payload"] == 1
    assert failure_reasons["maximum_consecutive_gap_exceeds_20:60"] == 1
    assert failure_reasons["missing_ratio_exceeds_0.02:60/2513"] == 1
    # Staging ends in one step: a published unit's stage goes with its publish, and a refused
    # unit's (BAD's staged bars) with its refusal, so the finished onboarding leaves none.
    assert store._fetched(resumed.onboarding_id).waiting() == []
    admissions = store.current_universe_quality_admissions(resumed.onboarding_id)
    symbols_by_listing = {
        item.listing_id: item.symbol for item in onboarding.acquisition_manifest.listings
    }
    assert {
        symbols_by_listing[admission.listing_id]: admission.eligible for admission in admissions
    } == {
        "AAPL": True,
        "BAD": False,
        "MSFT": True,
    }
    aapl = resumed.research_manifest.listing_for_symbol("AAPL")
    assert aapl is not None
    assert (
        store.reusable_action_audit_receipt(
            resumed.research_manifest,
            listing_id=aapl.listing_id,
            provider="yfinance",
            requested_as_of=AS_OF,
            now=OBSERVED_AT,
            cutoff_us=history.store().log.clock(),
        )
        is not None
    )

    progress = []
    maintenance = CurrentUniverseMaintenance(
        store=store,
        manifest=resumed.research_manifest,
        provider=provider,
        as_of_session=AS_OF,
        progress_sink=progress.append,
    )
    read_listings = store.current_universe_maintenance_listings
    listing_reads = 0

    def counted_listings(identity):
        nonlocal listing_reads
        listing_reads += 1
        return read_listings(identity)

    with monkeypatch.context() as reads:
        reads.setattr(store, "current_universe_maintenance_listings", counted_listings)
        partial_maintenance = maintenance.run(observed_at=OBSERVED_AT, work_budget=1)
    # Progress counts its units in the engine: whole reads only where an outcome
    # is built, the run's opening report and its close.
    assert listing_reads == 2, (
        f"COUNT STOP op=partial_outcome observed={listing_reads} budget=2 "
        "fixture=work-budget-one wayon=reduce-work"
    )
    assert [item.completed_units for item in progress] == [0, 1, 1, 1]
    assert partial_maintenance.status is CurrentUniverseMaintenanceStatus.RUNNING
    assert provider.daily_calls["AAPL"] == 2

    completed_maintenance = CurrentUniverseMaintenance(
        store=store,
        manifest=resumed.research_manifest,
        provider=provider,
        as_of_session=AS_OF,
    ).run(observed_at=OBSERVED_AT)
    assert completed_maintenance.status is CurrentUniverseMaintenanceStatus.COMPLETED
    assert completed_maintenance.updated == 2
    assert completed_maintenance.failed == 0
    assert provider.daily_calls == {"AAPL": 2, "MSFT": 2, "BAD": 1, "FAIL": 1}
    assert (
        CurrentUniverseMaintenance(
            store=store,
            manifest=resumed.research_manifest,
            provider=provider,
            as_of_session=AS_OF,
        ).run(observed_at=OBSERVED_AT)
        == completed_maintenance
    )

    def no_candidate_verification(*_args, **_kwargs):
        raise AssertionError("receipt validation ran without a rebind candidate")

    with monkeypatch.context() as absent:
        absent.setattr(store, "reusable_action_audit_receipt", no_candidate_verification)
        assert (
            store.bind_available_action_audit_receipts_to_manifest(
                resumed.research_manifest,
                requested_as_of=AS_OF + timedelta(days=1),
                now=OBSERVED_AT,
            )
            == ()
        )

    gateway_manifest = replace(
        resumed.research_manifest,
        manifest_id=f"{resumed.research_manifest.manifest_id}:feature-input-admitted",
        listings=(aapl,),
        revision_sha256="blake3:" + "f" * 64,
    )
    store.bootstrap(gateway_manifest)
    _admit(store, "a", resumed.research_manifest, gateway_manifest, at=OBSERVED_AT)

    rebound = store.bind_available_action_audit_receipts_to_manifest(
        gateway_manifest,
        requested_as_of=AS_OF,
        now=OBSERVED_AT,
        cutoff_us=history.store().log.clock(),
    )
    assert rebound == (aapl.listing_id,)
    assert (
        store.reusable_action_audit_receipt(
            gateway_manifest,
            listing_id=aapl.listing_id,
            provider="yfinance",
            requested_as_of=AS_OF,
            now=OBSERVED_AT,
            cutoff_us=history.store().log.clock(),
        )
        is not None
    )
    # The coordinator calls this once per cycle. One call took every receipt
    # of another manifest that proves its own range -- the full audit's and
    # the maintenance run's rolling one alike, each judged over its range --
    # so the child answers the full-history question from the copy, and the
    # calls after it find nothing unheld: no evidence digest, nothing bound.
    ranges = {
        (one.history_start, one.history_end)
        for one in receipts_for(store, gateway_manifest.revision_sha256)
        if one.listing_id == aapl.listing_id and one.requested_as_of == AS_OF
    }
    assert len(ranges) == 2 and all(end == AS_OF for _start, end in ranges)
    validated: list[str] = []
    original_evidence = store._action_audit_evidence

    def counting_evidence(connection, **kwargs):
        validated.append(kwargs["listing_id"])
        return original_evidence(connection, **kwargs)

    monkeypatch.setattr(store, "_action_audit_evidence", counting_evidence)
    for _ in range(2):
        assert (
            store.bind_available_action_audit_receipts_to_manifest(
                gateway_manifest, requested_as_of=AS_OF, now=OBSERVED_AT
            )
            == ()
        )
    assert validated == []
    monkeypatch.setattr(store, "_action_audit_evidence", original_evidence)
    assert (
        store.current_quality_filtered_research_manifest(
            market_profile_id="us-current-index-research"
        )
        == gateway_manifest
    )

    terminal_manifest = replace(
        gateway_manifest,
        manifest_id=f"{gateway_manifest.manifest_id}:next-admission",
        revision_sha256="blake3:" + "e" * 64,
    )
    store.bootstrap(terminal_manifest)
    later = OBSERVED_AT + timedelta(minutes=1)
    _admit(store, "d", gateway_manifest, terminal_manifest, at=later)
    store.readiness.save(
        market_profile_id="us-current-index-research",
        status="FEATURE_BUILDING",
        active_manifest_id=terminal_manifest.manifest_id,
        active_manifest_revision=terminal_manifest.revision_sha256,
        active_membership_fingerprint=terminal_manifest.membership_fingerprint,
        active_candidate_manifest_document=None,
        pending_membership_fingerprint=None,
        pending_candidate_manifest_document=None,
        last_checked_at=OBSERVED_AT,
        last_changed_at=OBSERVED_AT,
        failure_code=None,
        observed_at=OBSERVED_AT + timedelta(minutes=1),
    )
    assert (
        store.current_quality_filtered_research_manifest(
            market_profile_id="us-current-index-research"
        )
        == terminal_manifest
    )


@pytest.mark.parametrize("tail", (False, True))
def test_membership_revision_hydrates_only_additions_and_reuses_retained_history(
    tmp_path,
    session_dates,
    tail,
) -> None:
    """Control: Membership revision hydrates only additions and reuses retained history."""
    sessions = session_dates
    store = market_on_log(tmp_path / "workspace")
    initial_provider = HydrationFixtureProvider(sessions, provider_wide_failures=0)
    initial = CurrentUniverseOnboarding(
        store=store,
        bootstrap=_bootstrap(("AAPL", "REM")),
        profile_path=PROFILE,
        provider=initial_provider,
        as_of_session=AS_OF,
    ).run(observed_at=OBSERVED_AT)
    assert initial.status is CurrentUniverseOnboardingStatus.COMPLETED
    assert initial.research_manifest is not None
    retained = initial.research_manifest.listing_for_symbol("AAPL")
    removed = initial.research_manifest.listing_for_symbol("REM")
    assert retained is not None
    assert removed is not None

    target = AS_OF + timedelta(days=3) if tail else AS_OF

    class UnusableEvidenceProvider(HydrationFixtureProvider):
        def fetch_hydration(self, **kwargs) -> HydrationEvidence:
            evidence = super().fetch_hydration(**kwargs)
            if kwargs["provider_symbol"] != "MSFT":
                return evidence
            # The addition's adjusted closes miss its last session: its evidence is unusable,
            # so the audit's one Provider fetch also serves its publish alone.
            return HydrationEvidence(
                daily_rows=evidence.daily_rows,
                actions=evidence.actions,
                adjusted_closes=evidence.adjusted_closes[:-1],
            )

    revision_provider = UnusableEvidenceProvider(
        (*sessions, target) if tail else sessions, provider_wide_failures=0
    )
    announced: list[ListingUnitObservation] = []
    revision = CurrentUniverseOnboarding(
        store=store,
        bootstrap=_bootstrap(("AAPL", "MSFT")),
        profile_path=PROFILE,
        provider=revision_provider,
        as_of_session=target,
        history_start=date(2016, 7, 31),
        retained_listing_ids=(retained.listing_id,),
    )
    revision.listing_observer = announced.append
    revised = revision.run(
        observed_at=OBSERVED_AT + (timedelta(days=2) if tail else timedelta(minutes=1))
    )

    assert revised.status is CurrentUniverseOnboardingStatus.COMPLETED
    # The observer distinguishes what was evidenced: the retained listing reused its
    # durable history (fetching a bounded tail only when needed), the addition was acquired.
    assert [(v.symbol, v.state, v.origin, v.tail_acquired) for v in announced] == [
        ("MSFT", "RAW_READY", "ACQUIRED", False),
        ("MSFT", "QUALITY_ELIGIBLE", "LOCAL", False),
        ("MSFT", "FEATURE_READY", "LOCAL", False),
        ("AAPL", "RAW_READY", "RETAINED", tail),
        ("AAPL", "QUALITY_ELIGIBLE", "LOCAL", False),
        ("AAPL", "FEATURE_READY", "LOCAL", False),
    ]
    # retained rows are admitted PENDING, so the retained listing departs from PENDING too
    assert {v.run_start_state for v in announced} == {"PENDING"}
    assert revised.research_manifest is not None
    disclosure = store.latest_current_universe_onboarding_disclosure(
        market_profile_id="us-current-index-research"
    )
    assert disclosure is not None
    assert disclosure["failure_reason_counts"] == {}
    assert tuple(value.symbol for value in revised.research_manifest.listings) == (
        "AAPL",
        "MSFT",
    ), disclosure
    assert revision_provider.hydration_calls == ({"MSFT": 1, "AAPL": 1} if tail else {"MSFT": 1})
    if tail:
        assert store.raw_bar_sessions(retained.listing_id)[-1] == target
        assert (
            store.provider_adjusted_closes(retained.listing_id, through=target)[-1].session_date
            == target
        )
    assert revision_provider.daily_calls == {}
    assert revision_provider.fallback_adjusted_calls == {"MSFT": 1}
    assert "REM" not in revision_provider.hydration_calls


@pytest.mark.parametrize("anchor_state", ["verified", "missing", "historical_bytes_changed"])
def test_same_session_membership_uses_its_unchanged_full_anchor_and_real_rolling_audit(
    tmp_path, anchor_state
):
    """behaviour: retained history needs both recorded audit scopes, without a new full audit."""
    from alphalattice.foundation.market_data_ops.sources.sanitization import sanitize_payload

    old_symbols = tuple(f"OLD{i:02d}" for i in range(10))
    target = date(2026, 8, 3)
    daily_at = datetime(2026, 8, 3, 23, tzinfo=UTC)
    membership_at = daily_at + timedelta(minutes=6)
    history_start = date(2016, 7, 31)
    schedule = materialize_calendar_schedule(
        ("XNAS",), start=history_start, end=target, as_of_timestamp=daily_at
    )
    sessions = tuple(row["session_date"] for row in schedule.to_pylist())
    store = market_on_log(tmp_path / "workspace")
    initial_provider = HydrationFixtureProvider(sessions, provider_wide_failures=0)
    initial = CurrentUniverseOnboarding(
        store=store,
        bootstrap=_bootstrap(old_symbols),
        profile_path=PROFILE,
        provider=initial_provider,
        as_of_session=AS_OF,
        history_start=history_start,
    )
    if anchor_state == "missing":
        # Real ingestion alone supplies no authority to invent a full-history audit.
        manifest = initial.acquisition_manifest
        store.bootstrap(manifest)
        for symbol in old_symbols:
            payload = initial_provider.fetch_daily((symbol,), start=history_start, end=AS_OF)
            store.apply_validated_batch(
                manifest,
                sanitize_payload(manifest, initial_provider.name, payload, (symbol,)),
                ingestion_id=f"unaudited-history:{symbol}",
                observed_at=OBSERVED_AT,
            )
    else:
        prepared = initial.run(observed_at=OBSERVED_AT)
        assert prepared.status is CurrentUniverseOnboardingStatus.COMPLETED
        manifest = prepared.research_manifest
        assert manifest is not None
        assert {
            unit.state for unit in store.current_universe_onboarding_listings(initial.onboarding_id)
        } == {"FEATURE_READY"}
    retained_ids = tuple(listing.listing_id for listing in manifest.listings)
    anchors = store.latest_action_audit_receipts(retained_ids, provider=initial_provider.name)
    assert len(anchors) == (0 if anchor_state == "missing" else 10)
    if anchor_state == "missing":
        # This deliberately unaudited acquisition cannot enter normal maintenance.
        # Its real next-day ingestion and bounded audit still cannot replace the
        # missing historical anchor or admit the entire retained history.
        rolling_start = target - timedelta(days=45)
        for listing in manifest.listings:
            payload = initial_provider.fetch_daily(
                (listing.symbol,), start=AS_OF + timedelta(days=1), end=target
            )
            store.apply_validated_batch(
                manifest,
                sanitize_payload(manifest, initial_provider.name, payload, (listing.symbol,)),
                ingestion_id=f"unaudited-tail:{listing.symbol}",
                observed_at=daily_at,
            )
            evidence = initial_provider.fetch_hydration(
                listing_id=listing.listing_id,
                provider_symbol=listing.provider_symbol,
                start=rolling_start,
                end=target,
            )
            audit_one(
                store,
                manifest,
                listing_id=listing.listing_id,
                provider=initial_provider.name,
                actions=evidence.actions,
                adjusted_closes=evidence.adjusted_closes,
                history_start=rolling_start,
                history_end=target,
                requested_as_of=target,
                observed_at=daily_at,
            )
    else:
        daily = CurrentUniverseMaintenance(
            store=store,
            manifest=manifest,
            provider=initial_provider,
            as_of_session=target,
        ).run(observed_at=daily_at)
        assert daily.status is CurrentUniverseMaintenanceStatus.COMPLETED
        assert daily.updated == 10 and daily.failed == 0
    rolling = store.latest_action_audit_receipts(
        retained_ids, provider=initial_provider.name, requested_as_of=target
    )
    assert len(rolling) == 10
    assert all(
        receipt.history_start > sessions[0] and receipt.observed_at == daily_at.replace(tzinfo=None)
        for receipt in rolling.values()
    )
    if anchor_state == "historical_bytes_changed":
        listing = manifest.listings[0]
        bars = store.raw_bar_tables({listing.listing_id: None}, through=AS_OF)[listing.listing_id]
        row = {key: bars[key][0].as_py() for key in ("open", "high", "low", "close", "volume")}
        row.update(
            session_date=bars["session_date"][0].as_py().isoformat(), volume=row["volume"] + 1
        )
        counts = store.apply_validated_batch(
            manifest,
            sanitize_payload(
                manifest, initial_provider.name, {listing.symbol: (row,)}, (listing.symbol,)
            ),
            ingestion_id="historical-correction",
            observed_at=daily_at + timedelta(minutes=1),
        )
        assert counts["corrected"] == 1
    provider = HydrationFixtureProvider(sessions, provider_wide_failures=0)
    revised = CurrentUniverseOnboarding(
        store=store,
        bootstrap=_bootstrap((*old_symbols, "NEW"), read_at=membership_at),
        profile_path=PROFILE,
        provider=provider,
        as_of_session=target,
        history_start=history_start,
        retained_listing_ids=retained_ids,
    )
    result = revised.run(observed_at=membership_at)
    assert result.status is CurrentUniverseOnboardingStatus.COMPLETED
    units = {
        unit.symbol: unit
        for unit in store.current_universe_onboarding_listings(revised.onboarding_id)
    }
    rejected = (
        set(old_symbols)
        if anchor_state == "missing"
        else {manifest.listings[0].symbol}
        if anchor_state == "historical_bytes_changed"
        else set()
    )
    assert {symbol for symbol, unit in units.items() if unit.state == "AUDIT_FAILED"} == rejected
    assert result.exclusion_counts["quality_rejection"] == len(rejected)
    assert sum(result.exclusion_counts.values()) == result.failed
    assert all(
        unit.state == "FEATURE_READY" for symbol, unit in units.items() if symbol not in rejected
    )
    assert all(
        units[symbol].failure_code == "data.retained_action_evidence_not_reusable"
        for symbol in rejected
    )
    assert provider.hydration_calls == {"NEW": 1} and provider.daily_calls == {}
    # Successful same-session admission retains the real daily audit, never a
    # fabricated current full receipt: the acquisition-budget answer stays None.
    assert store.latest_action_audit_receipts(retained_ids, provider=provider.name) == anchors
    for listing_id in retained_ids:
        assert (
            store.reusable_action_audit_receipt(
                revised.acquisition_manifest,
                listing_id=listing_id,
                provider=provider.name,
                requested_as_of=target,
                now=membership_at,
            )
            is None
        )


def test_admission_cache_is_set_only_after_complete_receipt_rebinding(tmp_path, monkeypatch):

    class AfterAdmission(RuntimeError):
        pass

    store = market_on_log(tmp_path / "workspace")
    provider = HydrationFixtureProvider((), provider_wide_failures=0)
    options = dict(
        store=store,
        bootstrap=_bootstrap(("AAPL",)),
        profile_path=PROFILE,
        provider=provider,
        as_of_session=AS_OF,
    )
    initial = CurrentUniverseOnboarding(**options)
    retained = (initial.acquisition_manifest.listings[0].listing_id,)
    runner = CurrentUniverseOnboarding(**options, retained_listing_ids=retained)
    calls = []
    replies = iter((OSError("receipt read interrupted"), (), retained))

    def rebind(*args, **kwargs):
        calls.append("rebind")
        reply = next(replies)
        if isinstance(reply, Exception):
            raise reply
        return reply

    def after_admission(*args, **kwargs):
        raise AfterAdmission

    monkeypatch.setattr(
        store, "admit_current_universe_onboarding", lambda *a, **k: calls.append("admit")
    )
    monkeypatch.setattr(store, "bind_available_action_audit_receipts_to_manifest", rebind)
    # Stop the actual run exactly after admission (the run record is the
    # first store read after it); no hydration or source work.
    monkeypatch.setattr(store, "current_universe_onboarding_run", after_admission)
    for failure, expected in (
        (OSError, False),
        (AfterAdmission, False),
        (AfterAdmission, True),
        (AfterAdmission, True),
    ):
        with pytest.raises(failure):
            runner.run(observed_at=OBSERVED_AT, work_budget=1)
        assert runner._admitted is expected
    assert calls == ["admit", "rebind"] * 3
    assert provider.hydration_calls == {}


def test_scoped_candidate_onboarding_preserves_scope_and_does_not_refetch_other_names(
    tmp_path,
) -> None:

    schedule = materialize_calendar_schedule(
        ("XNAS",), start=date(2016, 7, 31), end=AS_OF, as_of_timestamp=OBSERVED_AT
    )
    provider = FixtureProvider(tuple(row["session_date"] for row in schedule.to_pylist()))
    store = market_on_log(tmp_path / "workspace")
    options = dict(
        store=store,
        bootstrap=_bootstrap(),
        profile_path=PROFILE,
        provider=provider,
        as_of_session=AS_OF,
    )
    full = CurrentUniverseOnboarding(**options)
    requested = tuple(
        sorted(
            item.listing_id
            for item in full.acquisition_manifest.listings
            if item.symbol in {"AAPL", "BAD"}
        )
    )
    assert len(requested) == 2
    runner = CurrentUniverseOnboarding(**options, requested_listing_ids=requested)
    assert runner.onboarding_id != full.onboarding_id
    assert (
        runner.run(observed_at=OBSERVED_AT, work_budget=1).status
        is CurrentUniverseOnboardingStatus.RUNNING
    )
    assert provider.daily_calls == {"AAPL": 1}
    assert (
        store.resumable_current_universe_onboarding_input(
            market_profile_id="us-current-index-research"
        )
        is None
    )  # This is not the full-source initialization that reader resumes.
    resumed = CurrentUniverseOnboarding(**options, requested_listing_ids=requested)
    assert resumed.onboarding_id == runner.onboarding_id
    result = resumed.run(observed_at=OBSERVED_AT)
    assert result.status is CurrentUniverseOnboardingStatus.COMPLETED
    assert {item.symbol for item in result.research_manifest.listings} == {"AAPL"}
    assert provider.daily_calls == {"AAPL": 1, "BAD": 1}
    assert {
        item.listing_id for item in store.current_universe_onboarding_listings(runner.onboarding_id)
    } == set(requested)
    assert resumed.run(observed_at=OBSERVED_AT).status is CurrentUniverseOnboardingStatus.COMPLETED
    assert provider.daily_calls == {"AAPL": 1, "BAD": 1}
    with pytest.raises(ValueError, match="different work scope"):
        store.admit_current_universe_onboarding(
            full.acquisition_manifest,
            onboarding_id=runner.onboarding_id,
            candidate_manifest_hash=full.bootstrap.source_manifest.content_hash,
            candidate_manifest_document=candidate_manifest_document(full.bootstrap.source_manifest),
            history_start=runner.history_start,
            as_of_session=AS_OF,
            calendar_by_listing_id=full._calendar_by_listing_id,
            observed_at=OBSERVED_AT,
        )
    short = tuple(
        item.listing_id for item in full.acquisition_manifest.listings if item.symbol == "BAD"
    )
    failed_scope = CurrentUniverseOnboarding(**options, requested_listing_ids=short)
    empty = failed_scope.run(observed_at=OBSERVED_AT + timedelta(minutes=1))
    assert (
        empty.status is CurrentUniverseOnboardingStatus.COMPLETED
        and empty.research_manifest is None
    )
    assert empty.feature_ready == 0 and empty.failed == 1
    disclosure = store.latest_current_universe_onboarding_disclosure(
        market_profile_id="us-current-index-research"
    )
    assert disclosure["work_scope"] == "CANDIDATE_REQUALIFICATION"
    assert disclosure["candidate_listing_count"] == 1 and disclosure["source_candidate_count"] == 4
    retried = CurrentUniverseOnboarding(
        **options, requested_listing_ids=short, retry_of=failed_scope.onboarding_id
    )
    assert retried.onboarding_id != failed_scope.onboarding_id
    before = dict(provider.daily_calls)
    assert (
        retried.run(observed_at=OBSERVED_AT + timedelta(days=1)).status
        is CurrentUniverseOnboardingStatus.COMPLETED
    )
    assert provider.daily_calls["BAD"] == before["BAD"] + 1
    assert provider.daily_calls["AAPL"] == before["AAPL"]
    world_reads.list_work(store.path).take_in(
        runner.onboarding_id,
        quality_hash="q",
        manifest_id=str(
            store.current_universe_onboarding_run(runner.onboarding_id).research_manifest_id
        ),
        manifest_revision="blake3:" + "f" * 64,
        at_us=0,
    )
    with pytest.raises(ValueError, match="completed_onboarding_binding_invalid"):
        resumed.run(observed_at=OBSERVED_AT)


@pytest.mark.proves("market_data_ops.a_list_with_too_few_names_stops_and_goes_on")
def test_a_list_with_too_few_names_stops_by_name_and_asks_only_for_the_missing(
    tmp_path, session_dates
) -> None:
    """Below its least number of names a Nasdaq-100 is refused and nothing fetched is lost: the
    same run taken up again asks the provider for the missing one alone, and is complete."""
    provider = NotGivenProvider(session_dates, provider_wide_failures=0)
    provider.withheld = frozenset({"NVDA"})
    runner = CurrentUniverseOnboarding(
        store=market_on_log(tmp_path / "workspace"),
        bootstrap=_bootstrap(
            ("AAPL", "MSFT", "NVDA"), replace(NASDAQ_100_STANDARD, minimum_factor_listings=3)
        ),
        profile_path=PROFILE,
        provider=provider,
        as_of_session=AS_OF,
    )
    short = runner.run(observed_at=OBSERVED_AT)
    assert (short.status, short.failure_code) == (
        CurrentUniverseOnboardingStatus.BLOCKED,
        "data.too_few_companies",
    )
    assert short.research_manifest is None
    asked = dict(provider.hydration_calls)
    provider.withheld = frozenset()
    whole = runner.run(observed_at=OBSERVED_AT + timedelta(minutes=1))
    assert whole.status is CurrentUniverseOnboardingStatus.COMPLETED
    assert whole.research_manifest is not None
    assert [one.symbol for one in whole.research_manifest.listings] == ["AAPL", "MSFT", "NVDA"]
    assert {name for name, n in provider.hydration_calls.items() if n > asked[name]} == {"NVDA"}


@pytest.mark.parametrize("case", ["short-history", "holiday-bar", "holiday-after-request"])
def test_short_history_addition_is_hydrated_once_then_quarantined(
    tmp_path, session_dates, monkeypatch, case
) -> None:
    """A new listing's short history or non-session bar leaves its retained peer intact."""
    sessions = session_dates
    store = market_on_log(tmp_path / "workspace")
    initial = CurrentUniverseOnboarding(
        store=store,
        bootstrap=_bootstrap(("AAPL",)),
        profile_path=PROFILE,
        provider=HydrationFixtureProvider(sessions, provider_wide_failures=0),
        as_of_session=AS_OF,
    ).run(observed_at=OBSERVED_AT)
    assert initial.research_manifest is not None
    retained = initial.research_manifest.listing_for_symbol("AAPL")
    assert retained is not None

    holiday = date(2026, 7, 3)
    if case == "short-history":
        provider = ShortHistoryHydrationProvider(sessions, provider_wide_failures=0)
    else:
        assert holiday not in sessions
        returned = sorted((*sessions, holiday)) if case == "holiday-bar" else sessions
        provider = HydrationFixtureProvider(returned, provider_wide_failures=0)
        if case == "holiday-after-request":
            fetch = provider.fetch_hydration
            outside = date(2026, 8, 1)
            assert outside > AS_OF and outside not in sessions

            def bar_after_requested_end(**kwargs):
                response = fetch(**kwargs)
                extra = dict(response.daily_rows[-1], session_date=outside.isoformat())
                return replace(response, daily_rows=(*response.daily_rows, extra))

            monkeypatch.setattr(provider, "fetch_hydration", bar_after_requested_end)
    runner = CurrentUniverseOnboarding(
        store=store,
        bootstrap=_bootstrap(("AAPL", "SHORT")),
        profile_path=PROFILE,
        provider=provider,
        as_of_session=AS_OF,
        history_start=date(2016, 7, 31),
        retained_listing_ids=(retained.listing_id,),
    )
    revised = runner.run(observed_at=OBSERVED_AT + timedelta(minutes=1))

    assert revised.research_manifest is not None
    assert tuple(value.symbol for value in revised.research_manifest.listings) == ("AAPL",)
    assert provider.hydration_calls == {"SHORT": 1}
    if case != "short-history":
        (refused,) = [
            item
            for item in store.current_universe_onboarding_listings(runner.onboarding_id)
            if item.symbol == "SHORT"
        ]
        assert (refused.state, refused.failure_code) == (
            "RAW_FAILED",
            "data.sentinel.bar_session_not_trading",
        )
        assert store._fetched(runner.onboarding_id).waiting() == []
        return
    assert revised.exclusion_counts == {
        "acquisition_failure": 0,
        "history_ineligible": 1,
        "quality_rejection": 0,
    }
    disclosure = store.latest_current_universe_onboarding_disclosure(
        market_profile_id="us-current-index-research"
    )
    assert disclosure is not None
    assert disclosure["history_start"] == date(2016, 7, 31)
    assert disclosure["failure_reason_counts"]


def test_interactive_calendar_date_resolves_to_common_us_session(monkeypatch) -> None:
    """An interactive date and a candidate recheck use exchange sessions across closures."""
    from alphalattice.control.data_platform import candidate_requalification

    assert (
        _latest_common_us_session(on_or_before=date(2026, 8, 2), observed_at=OBSERVED_AT) == AS_OF
    )
    digest = blake3_digest(b"calendar-recheck")
    stamp = datetime(2026, 7, 2, 18, tzinfo=UTC)
    facts = SimpleNamespace(
        candidate_symbols=("PENDING",),
        source_manifest=SimpleNamespace(content_hash=digest),
        standard=ORIGINAL_RESEARCH_WHITELIST_STANDARD,
    )
    monkeypatch.setattr(
        candidate_requalification, "bootstrap_from_candidate_manifest_document", lambda _: facts
    )
    row = SimpleNamespace(
        state="RAW_FAILED", listing_id="listing-pending", symbol="PENDING", updated_at=stamp
    )
    held = SimpleNamespace(active_candidate_manifest_document={}, status="RESEARCH_READY")
    market = SimpleNamespace(
        readiness=SimpleNamespace(load=lambda _: held),
        universe_bootstrap=lambda _: facts,
        latest_current_universe_onboarding_disclosure=lambda **_: {"onboarding_id": digest},
        source_admission_manifest=lambda **_: SimpleNamespace(listings=(), revision_sha256=digest),
        current_universe_onboarding_run=lambda _: SimpleNamespace(
            onboarding_id=digest, candidate_manifest_hash=digest
        ),
        current_universe_onboarding_listings=lambda _: (row,),
    )
    plan = candidate_requalification.CandidateDataRequalification.plan
    qualifier = SimpleNamespace(
        market_data=market,
        market_profile_id="us-current-index-research",
        research_history_start=lambda _: date(2016, 7, 1),
        _context=lambda *_, **__: None,
    )
    assert (
        plan(
            qualifier,
            observed_at=datetime(2026, 7, 3, 20, tzinfo=UTC),
            target_session=date(2026, 7, 2),
        )
        is None
    )
    due = plan(
        qualifier, observed_at=datetime(2026, 7, 6, 4, tzinfo=UTC), target_session=date(2026, 7, 2)
    )
    assert due is not None and due.listing_ids == (row.listing_id,)


def test_provider_wide_deferred_degrades_only_on_resume_and_keeps_successes(
    tmp_path, monkeypatch
) -> None:
    schedule = materialize_calendar_schedule(
        ("XNAS",),
        start=date(2016, 7, 31),
        end=AS_OF,
        as_of_timestamp=OBSERVED_AT,
    )
    sessions = tuple(row["session_date"] for row in schedule.to_pylist())
    provider = HydrationFixtureProvider(sessions, provider_wide_failures=2)
    store = market_on_log(tmp_path / "workspace")
    calendar_calls = 0
    original_calendar = onboarding_module.materialize_calendar_schedule

    def counted_calendar(*args, **kwargs):
        nonlocal calendar_calls
        calendar_calls += 1
        return original_calendar(*args, **kwargs)

    monkeypatch.setattr(onboarding_module, "materialize_calendar_schedule", counted_calendar)
    main_thread_id = threading.get_ident()
    original_connect = store._connect

    def main_thread_connect(*, read_only: bool = False):
        assert threading.get_ident() == main_thread_id
        return original_connect(read_only=read_only)

    store._connect = main_thread_connect  # type: ignore[method-assign]
    onboarding = CurrentUniverseOnboarding(
        store=store,
        bootstrap=_bootstrap(),
        profile_path=PROFILE,
        provider=provider,
        as_of_session=AS_OF,
        hydration_chunk_size=25,
        hydration_workers=4,
    )

    first = onboarding.run(observed_at=OBSERVED_AT)
    assert first.status is CurrentUniverseOnboardingStatus.DEFERRED
    assert first.failure_code == "data.rate_limited"
    assert first.next_workers == 2
    assert provider.hydration_calls == {"AAPL": 1, "BAD": 1, "FAIL": 1, "MSFT": 1}

    early = onboarding.run(observed_at=OBSERVED_AT + timedelta(minutes=4))
    assert early == first
    assert provider.hydration_calls == {"AAPL": 1, "BAD": 1, "FAIL": 1, "MSFT": 1}

    assert first.retry_after_at is not None
    second = onboarding.run(observed_at=first.retry_after_at)
    assert second.status is CurrentUniverseOnboardingStatus.DEFERRED
    assert second.next_workers == 1
    assert provider.hydration_calls == {"AAPL": 2, "BAD": 1, "FAIL": 1, "MSFT": 2}

    assert second.retry_after_at is not None
    assert second.retry_after_at - first.retry_after_at >= timedelta(minutes=15)
    completed = onboarding.run(observed_at=second.retry_after_at)
    assert completed.status is CurrentUniverseOnboardingStatus.COMPLETED
    assert completed.feature_ready == 4
    assert provider.hydration_calls == {"AAPL": 3, "BAD": 1, "FAIL": 1, "MSFT": 3}
    assert provider.fallback_adjusted_calls == {"FAIL": 1}
    assert main_thread_id not in provider.worker_thread_ids
    assert store.hydration_worker_limit(onboarding.onboarding_id) == 1
    assert calendar_calls == 1


def test_audit_fallback_and_resumed_units_hold_nothing_across_the_provider(
    tmp_path, monkeypatch, session_dates
) -> None:
    """Control: Audit fallback and resumed units hold nothing across the provider."""

    from alphalattice.control.workspace_runtime.database import (
        live_workspace_connections,
        open_workspace_database,
    )

    sessions = session_dates
    store = market_on_log(tmp_path / "workspace")
    blocked_in_fallback = threading.Event()
    checked = threading.Event()
    seen: list[object] = []

    class BlockingFallbackProvider(HydrationFixtureProvider):
        def fetch_adjusted_close_history(self, *, listing_id, provider_symbol, start, end):
            if provider_symbol == "FAIL":
                # The runner's main thread waits here; the checker looks meanwhile.
                blocked_in_fallback.set()
                assert checked.wait(timeout=30.0)
            return super().fetch_adjusted_close_history(
                listing_id=listing_id, provider_symbol=provider_symbol, start=start, end=end
            )

    provider = BlockingFallbackProvider(sessions, provider_wide_failures=0)

    def checker() -> None:
        if not blocked_in_fallback.wait(timeout=60.0):
            seen.append("fallback never reached")
            checked.set()
            return
        try:
            seen.append(("live", live_workspace_connections(store.path)))
            reader = open_workspace_database(store.path, read_only=True, wait_seconds=0.5)
            try:
                seen.append(("reader", live_workspace_connections(store.path)))
                seen.append(
                    (
                        "rows",
                        reader.execute("SELECT count(*) FROM listing").fetchone()[0],
                    )
                )
            finally:
                reader.close()
            with (
                store.database.retain(read_only=False, wait_seconds=0.5),
                store.database.transaction() as connection,
            ):
                connection.execute("CREATE TABLE IF NOT EXISTS page_write (id INTEGER)")
                connection.execute("INSERT INTO page_write VALUES (1)")
            seen.append(("writer", "wrote"))
        except Exception as error:
            seen.append(("error", f"{type(error).__name__}: {error}"))
        finally:
            checked.set()

    watcher = threading.Thread(target=checker, daemon=True)
    watcher.start()
    onboarding = CurrentUniverseOnboarding(
        store=store,
        bootstrap=_bootstrap(),
        profile_path=PROFILE,
        provider=provider,
        as_of_session=AS_OF,
        hydration_chunk_size=25,
        hydration_workers=2,
    )
    completed = onboarding.run(observed_at=OBSERVED_AT)
    watcher.join(timeout=60.0)
    assert not watcher.is_alive()
    assert completed.status is CurrentUniverseOnboardingStatus.COMPLETED, completed
    assert provider.fallback_adjusted_calls == {"FAIL": 1}
    by_step = dict(item for item in seen if isinstance(item, tuple))
    assert "fallback never reached" not in seen and "error" not in by_step, seen
    # Nothing writable was held while the runner waited on the Provider: the
    # reader took its own read-only instance (not the guard on a writer's),
    # read the live rows, and a writer proceeded within its short wait.
    assert by_step["live"] is None or by_step["live"].read_only, by_step
    assert by_step["reader"].read_only and by_step["rows"] == 4, by_step
    assert by_step["writer"] == "wrote"
    # And nothing is left behind once the run returns.
    assert live_workspace_connections(store.path) is None


@pytest.mark.proves("market_data_ops.a_taking_in_left_half_done_by_an_older_release_begins_anew")
@pytest.mark.parametrize(
    ("kept", "damage"),
    (
        pytest.param(True, None, id="with its rows"),
        pytest.param(False, None, id="without them"),
        pytest.param(True, "missing", id="with a missing payload"),
        pytest.param(True, "corrupt", id="with a corrupt payload"),
    ),
)
def test_a_taking_in_an_older_release_left_half_done_goes_on_under_its_own_name(
    tmp_path, session_dates, kept: bool, damage: str | None
) -> None:
    """That release had one company fetched and not audited, and one still to fetch. Asked for
    again, the same list is taken in with the prices the source gave then, and only what has none
    is fetched."""
    provider = HydrationFixtureProvider(session_dates, provider_wide_failures=0)
    folder = tmp_path / "one"
    runner = CurrentUniverseOnboarding(
        store=MarketDataRepository(folder / "w"),
        bootstrap=_bootstrap(("AAPL", "MSFT")),
        profile_path=PROFILE,
        provider=provider,
        as_of_session=AS_OF,
        hydration_chunk_size=25,
        hydration_workers=2,
    )
    listed, source = runner.acquisition_manifest, runner.bootstrap.source_manifest
    at = round(OBSERVED_AT.timestamp() * 1_000_000)
    began = (
        *(runner.onboarding_id, source.content_hash),
        json.dumps(candidate_manifest_document(source)),
        *(listed.manifest_id, listed.revision_sha256, runner.history_start, AS_OF, "RUNNING"),
        *(None, None, None, at, at + 1),
    )
    states = {"AAPL": ("RAW_READY", None, AS_OF), "MSFT": ("PENDING", None, None)}
    old = duckdb.connect()
    units = [
        (runner.onboarding_id, one.listing_id, one.symbol, "XNAS", *states[one.symbol], at + 1)
        for one in listed.listings
    ]
    rows = {"current_universe_onboarding": [began], "current_universe_onboarding_listing": units}
    keep_rows(old, LIST_WORK, rows)
    fetched = next(one.listing_id for one in listed.listings if one.symbol == "AAPL")
    days = [day for day in session_dates if runner.history_start <= day <= AS_OF]
    bar = (101.0, 102.0, 100.0, 101.0, 2_000)
    if kept:
        keep_rows(
            old,
            FETCHED,
            {
                "onboarding_raw_stage": [
                    (*(runner.onboarding_id, "before", at, fetched, provider.name, day), *bar)
                    for day in days
                ]
            },
        )
    with into(folder, old) as moving:
        family = list_work_move.moved_family()
        moving.folder.mkdir()
        log = moving.port().log
        before = log.read(TOLD_SO_FAR)
        settled = []
        upgrade = switch((family,), moving, settled.append)
        upgrade_runner = SimpleNamespace(subject="take over from 0.3.3.1")
        files = OperationFiles(moving.workspace_id, runner.onboarding_id)
        upgrade.ready(upgrade_runner)
        assert log.read(TOLD_SO_FAR) == before
        assert not files._folder().exists()
        assert all(was == now for was, now in family.proof(moving))

        def stopped(at):
            family.take(at)
            raise InterruptedError("before the log commits")

        cut = switch((family._replace(take=stopped),), moving, settled.append)
        with pytest.raises(InterruptedError, match="before the log commits"):
            cut.take(upgrade_runner)
        assert log.read(TOLD_SO_FAR) == before
        assert not files.waiting()
        assert not settled
        written = sorted(files._folder().glob("*.parquet"))
        assert len(written) == (2 if kept else 0)

        upgrade.take(upgrade_runner)
        told, waiting = log.read(TOLD_SO_FAR), files.waiting()
        assert bool(waiting) is kept
        if kept:
            assert len(waiting) == 2
        assert sorted(files._folder().glob("*.parquet")) == written
        upgrade.take(upgrade_runner)
        assert log.read(TOLD_SO_FAR) == told
        assert files.waiting() == waiting
        upgrade.settle(upgrade_runner)
        assert settled == [family.tables]
        taken_over = runner.store.current_universe_onboarding_run(runner.onboarding_id)
        assert taken_over.lifecycle == "BLOCKED"
        if damage == "missing":
            written[0].unlink()
        elif damage == "corrupt":
            written[0].write_bytes(b"incomplete file")
        done = runner.run(observed_at=OBSERVED_AT + timedelta(minutes=5))
        assert (done.status, done.feature_ready) == (CurrentUniverseOnboardingStatus.COMPLETED, 2)
        fetched_again = not kept or damage is not None
        assert provider.hydration_calls == {"MSFT": 1} | ({"AAPL": 1} if fetched_again else {})
        bars = runner.store.raw_bar_tables({fetched: None}, through=AS_OF)[fetched]
        assert set(bars["close"].to_pylist()) == {100.0 if fetched_again else 101.0}
        assert runner.store._fetched(runner.onboarding_id).waiting() == []


def test_resumed_quality_audit_holds_no_writable_connection(
    tmp_path,
    session_dates,
    monkeypatch,
    request,
) -> None:
    """Control: Resumed quality audit releases writers across provider calls."""

    from alphalattice.control.workspace_runtime.database import (
        live_workspace_connections,
        open_workspace_database,
    )

    sessions = session_dates
    folder = tmp_path / "workspace"
    history.open_history("audit-resume-fixture", "onboarding", folder, root=tmp_path / "data")
    request.addfinalizer(history.release_history)
    store = MarketDataRepository(folder)
    blocked_in_fallback = threading.Event()
    checked = threading.Event()
    seen: dict[str, object] = {}

    class RateLimitedThenBlockingProvider(HydrationFixtureProvider):
        fallback_attempts = 0

        def fetch_adjusted_close_history(self, *, listing_id, provider_symbol, start, end):
            if provider_symbol == "FAIL":
                self.fallback_attempts += 1
                if self.fallback_attempts == 1:
                    raise ProviderFetchError("data.rate_limited", "fixture 429", retryable=True)
                blocked_in_fallback.set()
                assert checked.wait(timeout=30.0)
            return super().fetch_adjusted_close_history(
                listing_id=listing_id, provider_symbol=provider_symbol, start=start, end=end
            )

    provider = RateLimitedThenBlockingProvider(sessions, provider_wide_failures=0)

    def runner() -> CurrentUniverseOnboarding:
        return CurrentUniverseOnboarding(
            store=store,
            bootstrap=_bootstrap(),
            profile_path=PROFILE,
            provider=provider,
            as_of_session=AS_OF,
            hydration_chunk_size=25,
            hydration_workers=2,
        )

    first = runner()
    store.bootstrap(first.acquisition_manifest)
    interrupted = first.run(observed_at=OBSERVED_AT)
    # A hydrated unit's provider-wide audit refusal defers the run, the unit left staged.
    assert interrupted.status is CurrentUniverseOnboardingStatus.DEFERRED, interrupted
    assert interrupted.failure_code == "data.rate_limited"
    assert interrupted.retry_after_at is not None
    assert interrupted.retry_after_at <= OBSERVED_AT + timedelta(minutes=20)
    states = {
        item.symbol: item.state
        for item in store.current_universe_onboarding_listings(first.onboarding_id)
    }
    assert states == {
        "AAPL": "FEATURE_READY",
        "BAD": "FEATURE_READY",
        "MSFT": "FEATURE_READY",
        "FAIL": "RAW_READY",
    }
    assert provider.hydration_calls == {"AAPL": 1, "BAD": 1, "FAIL": 1, "MSFT": 1}
    assert provider.fallback_attempts == 1 and provider.fallback_adjusted_calls == {}
    assert live_workspace_connections(store.path) is None  # the Provider-failure exit
    failed = first.acquisition_manifest.listing_for_symbol("FAIL").listing_id
    staged = store._onboarding_bar_table(first.onboarding_id, (failed,), through=AS_OF)
    assert staged.num_rows == len(sessions) and store.raw_bar_sessions(failed) == ()
    audit = store.complete_action_audit

    def interrupted_commit(*args, **kwargs):
        audit(*args, **kwargs)
        raise RuntimeError("interrupted audit commit")

    monkeypatch.setattr(store, "complete_action_audit", interrupted_commit)

    def checker() -> None:
        if not blocked_in_fallback.wait(timeout=60.0):
            seen["error"] = "fallback never reached"
            checked.set()
            return
        try:
            seen["live"] = live_workspace_connections(store.path)
            reader = open_workspace_database(store.path, read_only=True, wait_seconds=0.5)
            try:
                seen["reader"] = live_workspace_connections(store.path)
                seen["listed"] = reader.execute("SELECT count(*) FROM listing").fetchone()[0]
                units = store.current_universe_onboarding_listings(first.onboarding_id)
                seen["state"] = {unit.symbol: unit.state for unit in units}["FAIL"]
            finally:
                reader.close()
            with (
                store.database.retain(read_only=False, wait_seconds=0.5),
                store.database.transaction() as connection,
            ):
                connection.execute("CREATE TABLE IF NOT EXISTS page_write (id INTEGER)")
            seen["writer"] = "wrote"
        except Exception as error:
            seen["error"] = f"{type(error).__name__}: {error}"
        finally:
            checked.set()

    watcher = threading.Thread(target=checker, daemon=True)
    watcher.start()
    resumed = runner()  # a fresh instance: nothing of the first run's memory
    assert resumed.onboarding_id == first.onboarding_id
    with pytest.raises(RuntimeError, match="interrupted audit commit"):
        resumed.run(observed_at=OBSERVED_AT + timedelta(minutes=20))
    watcher.join(timeout=60.0)
    assert not watcher.is_alive() and "error" not in seen, seen
    # The audit did its writes, then lost the transaction: neither canonical nor world
    # publishes the raw half, and another instance repeats the audit from the same payload.
    assert store.raw_bar_sessions(failed) == ()
    assert store._onboarding_bar_table(first.onboarding_id, (failed,), through=AS_OF).equals(staged)
    assert history.store().lake.execute(
        "SELECT count(*) FROM lake.world.raw_bar WHERE listing_id = ?", [failed]
    ).fetchall() == [(0,)]
    monkeypatch.setattr(store, "complete_action_audit", audit)
    completed = runner().run(observed_at=OBSERVED_AT + timedelta(minutes=21))
    assert completed.status is CurrentUniverseOnboardingStatus.COMPLETED, completed
    assert completed.feature_ready == 4
    assert provider.hydration_calls == {"AAPL": 1, "BAD": 1, "FAIL": 1, "MSFT": 1}
    assert provider.fallback_attempts == 3 and provider.fallback_adjusted_calls == {"FAIL": 2}
    assert store._onboarding_bar_table(first.onboarding_id, (failed,), through=AS_OF).num_rows == 0
    assert len(store.raw_bar_sessions(failed)) == len(sessions)
    assert seen["live"] is None or seen["live"].read_only, seen
    assert seen["reader"].read_only and seen["listed"] == 4, seen
    assert seen["state"] == "RAW_READY", seen
    assert seen["writer"] == "wrote"
    assert live_workspace_connections(store.path) is None


@pytest.mark.proves("market_data_ops.history_download_refills_under_the_provider_limit")
@pytest.mark.parametrize(
    "form",
    [
        "slow",
        "during-apply",
        "checkpoint",
        "audit-limit",
        "limit",
        "late-limit",
        "listing-failed",
        "host-stop",
    ],
)
def test_history_download_streams_with_a_bounded_provider_width(
    tmp_path, session_dates, form, monkeypatch
):
    """Use a fake provider through the real onboarding and durable deferral boundary. Each wait
    ends by an event of the case; its bound only ends a hung one."""
    symbols = tuple(f"S{index:02d}" for index in range({"slow": 26, "checkpoint": 4}.get(form, 8)))
    hung = 60.0
    first_may_end = threading.Event()
    first_ended = threading.Event()
    beside_the_first = []
    held_at_once = []
    refills = []
    applying = threading.Event()
    refilled = threading.Event()
    refill_observed = []
    audit_symbols = []
    called: list[str] = []
    stopping = threading.Event()  # the Host's stop, heard while its first download runs
    first_download = threading.Lock()
    arrivals = threading.Condition()
    arrived = 0  # downloads that reached their boundary or the provider

    def arrive() -> None:
        nonlocal arrived
        with arrivals:
            arrived += 1
            arrivals.notify_all()

    def host_stopping() -> bool:
        # The stop comes only once the fill has handed a ticker to each of the six workers, so
        # every ticker but the first meets it at its download boundary.
        if (
            form != "host-stop"
            or threading.current_thread() is threading.main_thread()
            or first_download.acquire(blocking=False)
        ):
            return stopping.is_set()
        arrive()
        return stopping.wait(timeout=hung)

    elapsed = 0.0
    late_seconds = 420.0
    limited = form in {"limit", "late-limit"}
    if form == "late-limit":
        monkeypatch.setattr(
            onboarding_module, "time", SimpleNamespace(perf_counter=lambda: elapsed)
        )

    def observe_apply(stage, _seconds, _metrics):
        if stage == "raw_persistence" and not applying.is_set():
            applying.set()
            refill_observed.append(refilled.wait(timeout=hung))

    class Fixture(HydrationFixtureProvider):
        def fetch_hydration(self, **kwargs):
            nonlocal elapsed
            symbol = kwargs["provider_symbol"]
            called.append(symbol)
            if form == "host-stop":
                arrive()
                if len(called) == 1:
                    with arrivals:
                        arrivals.wait_for(lambda: arrived >= 6, timeout=hung)
                    stopping.set()
            if form in {"during-apply", "checkpoint", "audit-limit"} and symbol not in symbols[:2]:
                assert applying.wait(timeout=hung)
                if symbol == symbols[3 if form == "checkpoint" else 4]:
                    refilled.set()
            if form == "slow":
                if symbol == symbols[0]:
                    assert first_may_end.wait(timeout=hung)
                    first_ended.set()
                elif symbol == symbols[-1]:
                    beside_the_first.append(not first_ended.is_set())
                    first_may_end.set()
            if limited:
                with self._lock:
                    elapsed = late_seconds
                    self.hydration_calls[symbol] = self.hydration_calls.get(symbol, 0) + 1
                raise ProviderFetchError("data.rate_limited", "fixture 429", retryable=True)
            if form == "listing-failed" and symbol == symbols[0]:
                raise ProviderFetchError(
                    "data.provider_fetch_failed", "no such", retryable=False, answer=NO_SUCH
                )
            evidence = super().fetch_hydration(**kwargs)
            if form == "audit-limit" and symbol in symbols[:2]:
                return replace(evidence, adjusted_closes=())
            return evidence

        def fetch_adjusted_close_history(self, **kwargs):
            if form == "audit-limit":
                audit_symbols.append(kwargs["provider_symbol"])
                if len(audit_symbols) == 1:
                    raise ProviderFetchError(
                        "data.rate_limited", "audit fixture 429", retryable=True
                    )
                if len(audit_symbols) == 2:
                    applying.set()
                    refills[-1].result(
                        timeout=hung
                    )  # ended, the refill starts no download any more
                    refill_observed.append(refilled.is_set())
            return super().fetch_adjusted_close_history(**kwargs)

    port = onboarding_module.execution_port

    def watched(name, *, workers):
        """The loop's own pool: it keeps each refill, and a wait for the first download alone ends
        that download, since none starts beside it any more."""
        pool = port().held_threads(name, workers=workers)
        submit, wait_next = pool.submit, pool.wait_next

        def submitted(call, *args):
            future = submit(call, *args)
            if call.__name__ == "refill_until_applied":
                refills.append(future)
            return future

        def waited(futures):
            if isinstance(futures, dict):
                held_at_once.append([item.symbol for item in futures.values()])
                if held_at_once[-1] == [symbols[0]]:
                    first_may_end.set()
            return wait_next(futures)

        monkeypatch.setattr(pool, "submit", submitted)
        monkeypatch.setattr(pool, "wait_next", waited)
        return pool

    monkeypatch.setattr(
        onboarding_module, "execution_port", lambda: SimpleNamespace(held_threads=watched)
    )
    provider = Fixture(session_dates, provider_wide_failures=0)
    store = market_on_log(tmp_path / "workspace")
    onboarding = CurrentUniverseOnboarding(
        store=store,
        bootstrap=_bootstrap(symbols),
        profile_path=PROFILE,
        provider=provider,
        as_of_session=AS_OF,
        hydration_chunk_size=2 if form in {"during-apply", "checkpoint", "audit-limit"} else 25,
        hydration_workers=3 if form in {"during-apply", "checkpoint", "audit-limit"} else 6,
        timing_sink=observe_apply if form in {"during-apply", "checkpoint"} else None,
    )
    with host_stop_scope(host_stopping):
        outcome = onboarding.run(
            observed_at=OBSERVED_AT, checkpoint=(lambda: False) if form == "checkpoint" else None
        )
    if form == "host-stop":
        # Six workers took tickers in one fill; only the download running when the stop came
        # settles and is applied, the rest stay pending, and the next run fetches only those.
        (fetched,) = called
        assert outcome.status is CurrentUniverseOnboardingStatus.RUNNING
        states = store.current_universe_onboarding_listings(onboarding.onboarding_id)
        assert {item.symbol for item in states if item.state == "PENDING"} == set(symbols) - {
            fetched
        }
        resumed = onboarding.run(observed_at=OBSERVED_AT)
        assert resumed.status is CurrentUniverseOnboardingStatus.COMPLETED, resumed
        assert sorted(called) == list(symbols)
    elif form == "checkpoint":
        assert refill_observed == [True]
        assert outcome.status is CurrentUniverseOnboardingStatus.RUNNING
        assert outcome.feature_ready == 2
        states = store.current_universe_onboarding_listings(onboarding.onboarding_id)
        assert {item.symbol for item in states if item.state == "PENDING"} == set(symbols[2:])
    elif form == "audit-limit":
        assert set(audit_symbols[:2]) == set(symbols[:2])
        assert outcome.status is CurrentUniverseOnboardingStatus.DEFERRED
        assert outcome.failure_code == "data.rate_limited"
        assert refill_observed == [False]
    elif limited:
        assert outcome.status is CurrentUniverseOnboardingStatus.DEFERRED
        assert outcome.failure_code == "data.rate_limited"
        assert outcome.next_workers == 3
        assert set(provider.hydration_calls) == set(symbols[:6])
        assert store.hydration_worker_limit(onboarding.onboarding_id) == 3
        assert outcome.retry_after_at is not None
        calls_before_resume = sum(provider.hydration_calls.values())
        if form == "late-limit":
            settled_at = OBSERVED_AT + timedelta(seconds=late_seconds)
            durable = store.current_hydration_deferred(onboarding.onboarding_id)
            assert durable is not None and durable.created_at == settled_at
            assert outcome.retry_after_at >= settled_at + timedelta(minutes=5)
            early = settled_at + timedelta(minutes=4)
            assert onboarding.run(observed_at=early) == outcome
            assert sum(provider.hydration_calls.values()) == calls_before_resume
        resumed = onboarding.run(observed_at=outcome.retry_after_at)
        assert resumed.next_workers == 1
        assert sum(provider.hydration_calls.values()) - calls_before_resume == 3
        assert store.hydration_worker_limit(onboarding.onboarding_id) == 1
    else:
        assert outcome.status is CurrentUniverseOnboardingStatus.COMPLETED
        expected = len(symbols) - (form == "listing-failed")
        assert outcome.feature_ready == expected
        if form == "slow":
            assert held_at_once[0] == list(symbols[:6])  # the width, no more and no less
            assert beside_the_first == [True]  # the last one started while the first still ran
        elif form == "during-apply":
            assert refill_observed == [True]
        else:
            (failure,) = [
                item
                for item in store.current_universe_onboarding_listings(onboarding.onboarding_id)
                if item.state == "RAW_FAILED"
            ]
            assert (failure.symbol, failure.failure_code) == (symbols[0], "data.empty_payload")


def test_a_market_profile_is_read_by_its_typed_contract(tmp_path: Path) -> None:
    """regression: the profile reader took any mapping, so an unknown key or a
    provider written as a callable path built a manifest with its identity; the profile is a
    typed contract read by the one declaration loader, which refuses both and a key twice."""

    from alphalattice.foundation.market_data_ops.sources.manifest import read_market_profile

    root = Path(__file__).resolve().parents[3]
    text = (root / "config/market-profiles/us-current-index-research.yaml").read_text(
        encoding="utf-8"
    )
    good = tmp_path / "good.yaml"
    good.write_text(text, encoding="utf-8")
    assert read_market_profile(good).market_profile_id == "us-current-index-research"
    for bad in (
        text + "resolved_hash: not-a-hash\n",
        text.replace("provider: yfinance", "provider: pkg.module:Factory"),
        text + "market: US\n",
    ):
        path = tmp_path / "bad.yaml"
        path.write_text(bad, encoding="utf-8")
        with pytest.raises(ValueError, match=r"market_data.market_profile_invalid"):
            read_market_profile(path)
