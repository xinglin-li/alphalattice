from __future__ import annotations

import json
from dataclasses import replace
from dataclasses import replace as with_fields
from datetime import UTC, date, datetime, timedelta
from functools import partialmethod
from threading import Lock

import pyarrow as pa
import pytest

from alphalattice.capabilities.domain_contracts.bounded_memo import stage_digests
from alphalattice.capabilities.domain_contracts.domain.errors import WorkspaceConflictError
from alphalattice.control.workspace_runtime.artifacts import (
    ArtifactResolver,
    feature_panel_manifest_identity,
)
from alphalattice.control.workspace_runtime.mutation_gate import WorkspaceMutationGate
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.panel_storage import (
    PanelArtifactResolver,
    open_panel_manifest_part,
    panel_reachability,
)
from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
from alphalattice.foundation.feature_engine.contracts import (
    FeatureBuildRequest,
    FeatureBuildStatus,
    canonical_hash,
)
from alphalattice.foundation.feature_engine.panels.closure_artifacts import (
    PanelClosureArtifactStore,
)
from alphalattice.foundation.feature_engine.panels.feature_closure_ledger import (
    FeatureClosureLedger,
)
from alphalattice.foundation.feature_engine.producers.cross_section import (
    SectorNeutralPanelMaterializer,
)
from alphalattice.foundation.feature_engine.producers.reference_data import (
    SectorRefreshStager,
    SectorTransportPolicy,
)
from alphalattice.foundation.feature_engine.publication.sector_map_activation import (
    SectorRevisionMapActivationCoordinator,
)
from alphalattice.foundation.feature_engine.storage.repositories import FeatureStateRepository
from alphalattice.foundation.market_data_ops.sources.manifest import (
    ManifestListing,
    MarketProfile,
    UniverseManifest,
)
from alphalattice.foundation.market_data_ops.sources.providers import (
    RATE_LIMIT_BACKOFF_SECONDS,
    ProviderFetchError,
    SectorObservation,
)
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from tests._support.identity_fixtures import fixture_digest
from tests.feature_engine.panel_workspace import (
    SESSIONS,
    fixture_manifest,
    panel_workspace,
)
from tests.feature_engine.panel_workspace import panel_machine as panel_machine

NOW = datetime(2026, 8, 3, 12, tzinfo=UTC)


def _recorded_backoff(monkeypatch) -> list[float]:
    """Record each wait a rate limit's retry owes in place of waiting it."""
    waits: list[float] = []
    owed = partialmethod(ProviderFetchError.backed_off, sleep=waits.append)
    monkeypatch.setattr(ProviderFetchError, "backed_off", owed)
    return waits


def _activation(feature_state, gate, artifact_root):
    return SectorRevisionMapActivationCoordinator(
        store=feature_state,
        mutation_gate=gate,
        ledger=FeatureClosureLedger(PanelClosureArtifactStore(ArtifactResolver(artifact_root))),
    )


def test_small_sector_is_warning_without_changing_equal_mean_policy() -> None:
    catalog = FeatureCatalog.load()
    rows = [
        {
            "listing_id": f"listing-{index:02d}",
            "session_date": "2026-08-03",
            **{
                factor_id: float(index + factor_position / 100)
                for factor_position, factor_id in enumerate(catalog.factor_ids)
            },
        }
        for index in range(18)
    ]
    sectors = {
        f"listing-{index:02d}": "sector-a" if index < 9 else "sector-b" for index in range(18)
    }
    panel = SectorNeutralPanelMaterializer(catalog).materialize(
        feature_rows=rows,
        active_listing_ids=tuple(sectors),
        manifest_revision="a" * 64,
        sector_revision="b" * 64,
        sector_by_listing_id=sectors,
        spy_revision="c" * 64,
    )
    assert panel.complete
    assert panel.admission.research_admissible
    assert len(panel.admission.small_sector_warning_factors) == len(catalog.factor_ids)
    assert all(item["small_sector_warning"] for item in panel.availability)


def test_sector_map_publication_failure_prevents_store_activation(tmp_path, monkeypatch) -> None:
    profile = MarketProfile(
        market_profile_id="sector-map-failure-fixture",
        display_name="Sector map failure fixture",
        market="US",
        currency="USD",
        calendar_id="XNYS",
        provider="fixture",
        daily_price_basis="unadjusted",
        manifest_as_of=NOW.date(),
        data_validity_class="CURRENT_UNIVERSE_RESEARCH_ONLY",
    )
    manifest = UniverseManifest(
        manifest_id="sector-map-failure-fixture",
        profile=profile,
        listings=(
            ManifestListing(
                listing_id="listing-a",
                symbol="AAA",
                mic="XNYS",
                provider_symbol="AAA",
            ),
        ),
        revision_sha256=fixture_digest("failure-manifest"),
        universe_membership_basis="CURRENT_ACTIVE_SURVIVORS",
        is_point_in_time_historical=False,
    )
    market_data = MarketDataRepository(tmp_path / "workspace")
    feature_state = FeatureStateRepository(market_data.database, market_data=market_data)
    market_data.bootstrap(manifest)
    ledger = FeatureClosureLedger(PanelClosureArtifactStore(ArtifactResolver(tmp_path / "closure")))
    coordinator = SectorRevisionMapActivationCoordinator(
        store=feature_state,
        mutation_gate=WorkspaceMutationGate(),
        ledger=ledger,
    )

    observations = (
        {
            "listing_id": "listing-a",
            "provider": "fixture",
            "provider_symbol": "AAA",
            "sector_name": "Technology",
            "sector_key": "technology",
            "payload_hash": fixture_digest("sector-payload"),
            "evidence_hash": fixture_digest("sector-evidence"),
        },
    )

    # The ledger could not place the map on disk: a publication I/O refusal,
    # named apart from bad evidence, with the typed cause chained.
    def blocked_map(_sector_map) -> None:
        raise WorkspaceConflictError("fixture: replacement blocked", code="catalog.replace_blocked")

    monkeypatch.setattr(ledger, "publish_sector_map", blocked_map)
    with pytest.raises(ValueError, match=r"feature_closure\.publication_blocked") as blocked:
        coordinator.activate(manifest=manifest, observations=observations, observed_at=NOW)
    assert isinstance(blocked.value.__cause__, WorkspaceConflictError)
    assert feature_state.current_sector_state(manifest) is None

    def failing_disk(_sector_map) -> None:
        raise OSError("fixture artifact failure")

    monkeypatch.setattr(ledger, "publish_sector_map", failing_disk)
    with pytest.raises(ValueError, match=r"feature_closure\.publication_blocked"):
        coordinator.activate(manifest=manifest, observations=observations, observed_at=NOW)
    assert feature_state.current_sector_state(manifest) is None

    # The ledger refusing the evidence itself keeps its own name.
    def refused_map(_sector_map) -> None:
        raise ValueError("fixture: map identity mismatch")

    monkeypatch.setattr(ledger, "publish_sector_map", refused_map)
    with pytest.raises(ValueError, match=r"feature_closure\.sector_map_capture_failed"):
        coordinator.activate(manifest=manifest, observations=observations, observed_at=NOW)
    assert feature_state.current_sector_state(manifest) is None


def _universe(everyone, name, listings):
    return replace(
        everyone,
        manifest_id=name,
        listings=tuple(listings),
        revision_sha256=fixture_digest(name),
    )


def _check_a_build_asks_only_for_missing_sectors(tmp_path, monkeypatch) -> None:
    """The Feature build's own Sector refresh asks for no listing whose Sector is recorded, though
    no complete set is in force, and for none a candidate recheck just asked for."""
    everyone = fixture_manifest(listing_count=5)
    as_of = SESSIONS[276]
    held = panel_workspace(tmp_path, everyone, end=as_of, spy=fixture_digest("a"))
    asked: list[str] = []
    fetch = held.provider.fetch_current_sector

    def counted_fetch(*, provider_symbol):
        asked.append(provider_symbol)
        if provider_symbol == "T04":
            raise ProviderFetchError("sector.missing_current_sector", "none", retryable=False)
        return fetch(provider_symbol=provider_symbol)

    monkeypatch.setattr(held.provider, "fetch_current_sector", counted_fetch)

    def record(count, at):
        """The set in force over the first listings alone, as an update over them leaves it."""
        some = _universe(everyone, f"first {count}", everyone.listings[:count])
        answers = [(item, fetch(provider_symbol=item.provider_symbol)) for item in some.listings]
        held.market_data.bootstrap(some)
        held.service.sector_activation.activate(
            manifest=some,
            observations=[
                {
                    "listing_id": listing.listing_id,
                    "provider": answer.provider,
                    "provider_symbol": answer.provider_symbol,
                    "sector_name": answer.sector_name,
                    "sector_key": answer.sector_key,
                    "payload_hash": answer.payload_hash,
                }
                for listing, answer in answers
            ],
            observed_at=at,
        )
        held.market_data.bootstrap(everyone)

    def build(at):
        request = FeatureBuildRequest.create(
            manifest_revision=everyone.revision_sha256,
            catalog=held.service.catalog.binding,
            spy_revision=fixture_digest("a"),
            history_start=SESSIONS[260],
            as_of_session=as_of,
        )
        outcome = held.service.build(
            request, observed_at=at, refresh_sector=True, compose_panel=False
        )
        in_force = held.feature_state.current_sector_state(everyone) is not None
        assert in_force == (outcome.status is FeatureBuildStatus.COMPLETED)
        symbols = list(asked)
        asked.clear()
        return symbols, outcome.failure_code

    with stage_digests():
        # The fifth listing leaves, the other four are activated alone, and it returns.
        record(5, NOW)
        record(4, NOW + timedelta(days=1))
        assert held.feature_state.current_sector_state(everyone) is None
        assert build(NOW + timedelta(days=2)) == ([], None)
        before = held.feature_state.current_sector_state(everyone)
        staged_at = NOW + timedelta(days=3)
        rows = held.feature_state.reusable_current_sector_observations(
            everyone, observed_at=staged_at
        )
        held.feature_state.stage_sector_observations(
            manifest_revision=fixture_digest("answered apart from the active membership"),
            observations=(dict(rows[0], retrieved_at=staged_at),),
            observed_at=staged_at,
        )
        assert held.feature_state.sector_revision_refresh_due(everyone, observed_at=staged_at)
        assert build(staged_at) == ([], None)
        activated = held.feature_state.current_sector_state(everyone)
        assert activated.sector_revision == before.sector_revision
        assert activated.sector_observed_at == staged_at
        assert not held.feature_state.sector_revision_refresh_due(everyone, observed_at=staged_at)
        # Later a recheck asks for the fourth and fifth: one has a Sector, the other none.
        later = NOW + timedelta(days=100)
        record(3, later)
        found, refused, _wide = held.service.observe_candidate_sectors(
            everyone.listings[3:], observed_at=later
        )
        held.service.rechecked_sectors = (tuple(found.values()), tuple(refused.values()))
        symbols, failure = build(later)
        assert (sorted(symbols), failure) == (["T03", "T04"], "sector.partial_current_sector")
        assert held.service.rechecked_sectors == ((), ())
        assert build(later) == ([], "sector.partial_current_sector")

        # Another reader verified the missing Sector before the next build of the same request.
        answered_at = later + timedelta(days=1)
        monkeypatch.setattr(held.provider, "fetch_current_sector", fetch)
        found, _, _ = held.service.observe_candidate_sectors(
            everyone.listings[-1:], observed_at=answered_at
        )
        monkeypatch.setattr(held.provider, "fetch_current_sector", counted_fetch)
        held.feature_state.stage_sector_observations(
            manifest_revision=everyone.revision_sha256,
            observations=tuple(found.values()),
            observed_at=answered_at,
        )
        assert build(answered_at) == ([], None)


def _check_only_stale_sectors_are_asked(tmp_path, monkeypatch) -> None:
    """A refresh asks for a Sector only where the recorded one is missing, 30 days old or under
    another symbol; every other listing keeps its recorded observation and its time."""
    waits = _recorded_backoff(monkeypatch)
    everyone = fixture_manifest(listing_count=5)
    ids = [item.listing_id for item in everyone.listings]
    market_data = MarketDataRepository(tmp_path / "workspace")
    feature_state = FeatureStateRepository(market_data.database, market_data=market_data)
    gate = WorkspaceMutationGate()
    activation = _activation(feature_state, gate, tmp_path / "closure")
    asked: list[str] = []
    limited: list[str] = []
    missing: set[str] = set()

    class Provider:
        name = "fixture"

        def fetch_current_sector(self, *, provider_symbol: str) -> SectorObservation:
            asked.append(provider_symbol)
            if provider_symbol in limited:
                raise ProviderFetchError("data.rate_limited", "fixture 429", retryable=True)
            if provider_symbol in missing:
                raise ProviderFetchError("sector.missing_current_sector", "none", retryable=False)
            payload = canonical_hash([provider_symbol, "sector"])
            return SectorObservation(self.name, provider_symbol, "Technology", None, payload)

    def refresh(manifest, at):
        """The symbols one refresh asks for, and each listing's recorded time after it."""
        asked.clear()
        market_data.bootstrap(manifest)
        due = feature_state.sector_revision_refresh_due(manifest, observed_at=at)
        prior = feature_state.current_sector_state(manifest)
        stager = SectorRefreshStager(
            manifest=manifest,
            provider=Provider(),
            artifact_root=tmp_path / "sector-staging",
            staging_id=canonical_hash([manifest.revision_sha256, prior and prior.sector_revision]),
            activation_coordinator=activation,
            transport_policy=SectorTransportPolicy(max_workers=1),
            recorded=feature_state.reusable_current_sector_observations(manifest, observed_at=at),
        )
        stager.acquire(observed_at=at)
        stager.commit(store=feature_state, mutation_gate=gate, observed_at=at)
        assert not asked or due
        rows = feature_state.reusable_current_sector_observations(
            manifest, observed_at=at, every_days=365
        )
        return list(asked), {str(row["listing_id"]): row["retrieved_at"] for row in rows}

    four = _universe(everyone, "four", everyone.listings[:4])
    five = _universe(everyone, "five", everyone.listings)
    first = replace(everyone.listings[0], provider_symbol="T00X")
    renamed = _universe(everyone, "renamed", [first, *everyone.listings[1:]])
    days = [NOW + timedelta(days=offset) for offset in range(31)]
    times = dict.fromkeys(ids[:4], days[0])
    assert refresh(four, days[0]) == (["T00", "T01", "T02", "T03"], times)
    revision = feature_state.current_sector_state(four).sector_revision
    assert refresh(four, days[1]) == ([], times)
    assert feature_state.current_sector_state(four).sector_revision == revision

    times |= {ids[4]: days[2]}
    assert refresh(five, days[2]) == (["T04"], times)
    assert feature_state.current_sector_state(five).sector_observed_at == days[2]

    times |= {ids[0]: days[3]}
    assert refresh(renamed, days[3]) == (["T00X"], times)
    assert refresh(renamed, days[30] - timedelta(microseconds=1)) == ([], times)

    # Day 30: three observations are 30 days old. The provider limits the second of them twice,
    # so the third is not asked, and the recorded set stands whole.
    before = feature_state.current_sector_state(renamed)
    limited.append("T02")
    assert refresh(renamed, days[30])[0] == ["T01", "T02", "T02"]
    assert feature_state.current_sector_state(renamed) == before
    assert waits == [RATE_LIMIT_BACKOFF_SECONDS]
    limited.clear()
    # The resume asks the other two; the one answered before keeps the time it was asked at.
    resumed = days[30] + timedelta(minutes=6)
    times |= {ids[1]: days[30], ids[2]: resumed, ids[3]: resumed}
    assert refresh(renamed, resumed) == (["T02", "T03"], times)

    # A provider deferral leaves today's answers for a new staging, even across revisions.
    day = resumed + timedelta(days=31)
    before = feature_state.current_sector_state(renamed)
    missing.add("T04")
    assert refresh(renamed, day)[0] == ["T00X", "T01", "T02", "T03", "T04"]
    assert feature_state.current_sector_state(renamed) == before
    alternate = fixture_digest("another staging revision")
    first = feature_state.staged_sector_observations(renamed.revision_sha256)[0]
    second_day = day + timedelta(days=1)
    outside = dict(first, listing_id="outside-active-manifest", provider_symbol="OUTSIDE")
    feature_state.stage_sector_observations(
        manifest_revision=alternate,
        observations=(dict(first, retrieved_at=second_day), outside),
        observed_at=second_day,
    )
    # A repeat delivery of the older response cannot replace the fresher staged observation.
    feature_state.stage_sector_observations(
        manifest_revision=alternate, observations=(first,), observed_at=second_day
    )
    asked_again, carried = refresh(renamed, second_day)
    assert asked_again == ["T04"]
    assert carried[first["listing_id"]] == second_day
    assert feature_state.current_sector_state(renamed) == before

    missing.clear()
    third_day = day + timedelta(days=2)
    assert refresh(renamed, third_day)[0] == ["T04"]
    current = feature_state.current_sector_state(renamed)
    assert current.sector_revision == before.sector_revision
    assert current.sector_observed_at == third_day
    assert feature_state.staged_sector_observations(alternate) == [outside]
    assert feature_state.staged_sector_observations(renamed.revision_sha256) == []


@pytest.mark.parametrize(
    "refresh_failure",
    (
        "sector.missing_current_sector",
        "sector.identity_mismatch",
        "data.rate_limited",
        "only-stale-asked",
        "only-missing-asked-by-a-build",
    ),
)
def test_sector_staging_is_resumable_and_commits_only_at_fan_in(
    tmp_path, monkeypatch, request, refresh_failure
) -> None:
    """Requirement: the staging resumes by cursor and commits only at fan-in; regression
    it is JSON and binds no transport, so a staging deferred under two workers
    resumes under a one-worker policy, each chunk recording the workers that fetched it."""
    if refresh_failure == "only-stale-asked":
        _check_only_stale_sectors_are_asked(tmp_path, monkeypatch)
        return
    if refresh_failure == "only-missing-asked-by-a-build":
        request.getfixturevalue("panel_machine")
        _check_a_build_asks_only_for_missing_sectors(tmp_path, monkeypatch)
        return
    waits = _recorded_backoff(monkeypatch)
    profile = MarketProfile(
        market_profile_id="yaml-sector-staging-fixture",
        display_name="YAML sector staging fixture",
        market="US",
        currency="USD",
        calendar_id="XNYS",
        provider="fixture",
        daily_price_basis="unadjusted",
        manifest_as_of=NOW.date(),
        data_validity_class="CURRENT_UNIVERSE_RESEARCH_ONLY",
    )
    listings = tuple(
        ManifestListing(
            listing_id=f"yaml-listing-{index:02d}",
            symbol=f"Y{index:02d}",
            mic="XNYS",
            provider_symbol=f"Y{index:02d}",
        )
        for index in range(6)
    )
    manifest = UniverseManifest(
        manifest_id="yaml-sector-staging-fixture",
        profile=profile,
        listings=listings,
        revision_sha256=fixture_digest("staging-manifest"),
        universe_membership_basis="CURRENT_ACTIVE_SURVIVORS",
        is_point_in_time_historical=False,
    )

    class Provider:
        name = "fixture"

        def __init__(self) -> None:
            self.calls: dict[str, int] = {}
            self.lock = Lock()

        def fetch_current_sector(self, *, provider_symbol: str) -> SectorObservation:
            with self.lock:
                self.calls[provider_symbol] = self.calls.get(provider_symbol, 0) + 1
                attempt = self.calls[provider_symbol]
            if provider_symbol == "Y02" and attempt <= 2:  # its retry too
                raise ProviderFetchError("data.rate_limited", "fixture 429", retryable=True)
            return SectorObservation(
                provider=self.name,
                provider_symbol=provider_symbol,
                sector_name=f"sector-{int(provider_symbol[1:]) % 2}",
                sector_key=None,
                payload_hash=canonical_hash([provider_symbol, "sector"]),
            )

    provider = Provider()
    market_data = MarketDataRepository(tmp_path / "workspace")
    feature_state = FeatureStateRepository(market_data.database, market_data=market_data)
    market_data.bootstrap(manifest)
    gate = WorkspaceMutationGate()
    stager = SectorRefreshStager(
        manifest=manifest,
        provider=provider,
        artifact_root=tmp_path / "sector-staging",
        staging_id=canonical_hash([manifest.revision_sha256, "initial-sector-refresh"]),
        activation_coordinator=_activation(feature_state, gate, tmp_path / "closure"),
        transport_policy=SectorTransportPolicy(max_workers=2),
    )
    first = stager.acquire(observed_at=NOW)
    assert first.status == "deferred"
    assert waits == [RATE_LIMIT_BACKOFF_SECONDS]
    assert stager.path.suffix == ".json" and stager.path.exists()
    assert feature_state.staged_sector_observations(manifest.revision_sha256) == []
    assert feature_state.current_sector_state(manifest) is None
    stager.commit(store=feature_state, mutation_gate=gate, observed_at=NOW)
    calls_before_early_resume = dict(provider.calls)
    held = {
        row["listing_id"]
        for row in json.loads(stager.path.read_text(encoding="utf-8"))["observations"]
    }
    assert calls_before_early_resume["Y02"] == 2
    assert 0 < len(held) < len(listings)
    early = stager.acquire(observed_at=NOW)
    assert early.status == "deferred"
    assert provider.calls == calls_before_early_resume

    due = NOW.replace(minute=NOW.minute + 6)

    serial = with_fields(stager, transport_policy=SectorTransportPolicy(max_workers=1))
    acquired = serial.acquire(observed_at=due)
    assert acquired.status == "completed"
    staged = json.loads(stager.path.read_text(encoding="utf-8"))
    assert "transport_policy_hash" not in staged
    assert [(chunk["listings"], chunk["workers"]) for chunk in staged["chunks"]] == [
        (6, 2),
        (6 - len(held), 1),
    ]
    assert {
        row["listing_id"]
        for row in feature_state.staged_sector_observations(manifest.revision_sha256)
    } == held
    assert provider.calls == calls_before_early_resume | {
        item.provider_symbol: calls_before_early_resume.get(item.provider_symbol, 0) + 1
        for item in listings
        if item.listing_id not in held
    }
    assert feature_state.current_sector_state(manifest) is None
    committed = stager.commit(
        store=feature_state,
        mutation_gate=gate,
        observed_at=due,
    )
    assert committed.status == "completed"
    assert not stager.path.exists()
    assert feature_state.current_sector_state(manifest) is not None

    prior = feature_state.current_sector_state(manifest)
    fetch = provider.fetch_current_sector

    def unavailable(*, provider_symbol):
        if provider_symbol == "Y05":
            raise ProviderFetchError(refresh_failure, "controlled Sector failure", retryable=False)
        return fetch(provider_symbol=provider_symbol)

    provider.fetch_current_sector = unavailable
    later = NOW + timedelta(days=31)
    refresh = replace(
        stager,
        staging_id=canonical_hash([stager.staging_id, "review"]),
        transport_policy=SectorTransportPolicy(max_workers=1),
    )
    assert refresh.acquire(observed_at=later).status == (
        "deferred" if refresh_failure == "data.rate_limited" else "blocked"
    )
    result = refresh.commit(store=feature_state, mutation_gate=gate, observed_at=later)
    assert result.status == (
        "blocked" if refresh_failure == "sector.identity_mismatch" else "deferred"
    )
    assert feature_state.current_sector_state(manifest) == prior
    assert provider.calls["Y00"] == 2
    staged = feature_state.staged_sector_observations(manifest.revision_sha256)
    assert {row["listing_id"]: row["retrieved_at"] for row in staged} == (
        {item.listing_id: later for item in listings[:5]}
    )
    if refresh_failure == "sector.missing_current_sector":
        assert result.failure_code == "sector.refresh_unavailable_prior_reference_retained"
        assert feature_state.sector_progress(manifest.revision_sha256)["status"] == "DEFERRED"
    elif refresh_failure == "data.rate_limited":
        assert result.failure_code == "data.rate_limited" and result.retry_after_at is not None
        provider.fetch_current_sector = fetch
        calls = dict(provider.calls)
        retry_at = result.retry_after_at
        retried = replace(
            refresh,
            staging_id=canonical_hash([refresh.staging_id, "fresh retry"]),
            recorded=feature_state.reusable_current_sector_observations(
                manifest, observed_at=retry_at
            ),
        )
        assert retried.acquire(observed_at=retry_at).status == "completed"
        assert provider.calls == (calls | {"Y05": calls["Y05"] + 1})
        # Same values, a complete set and newer individual observation clocks.
        committed = retried.commit(store=feature_state, mutation_gate=gate, observed_at=retry_at)
        assert committed.sector_revision == prior.sector_revision
        assert feature_state.staged_sector_observations(manifest.revision_sha256) == []


def test_reachability_reports_orphans_without_deleting(tmp_path, panel_machine) -> None:
    history.workspace_on_log(tmp_path, tmp_path.name)
    resolver = PanelArtifactResolver(tmp_path / "artifacts")

    def publish(seed: str):
        row_hash = canonical_hash(seed)
        table = pa.Table.from_pylist(
            [
                {
                    "session_date": date(2026, 8, 3),
                    "listing_id": f"listing-{seed}",
                    "row_hash": row_hash,
                }
            ]
        )
        chunk_hash = canonical_hash({"seed": seed, "row_hash": row_hash})
        chunk = resolver.publish_feature_panel_chunk(
            table=table,
            content_hash=chunk_hash,
            metadata={
                "panel_binding_hash": fixture_digest("panel-binding"),
                "calendar_year": "2026",
            },
        )
        assert chunk.storage is not None
        payload = {
            "kind": "FeaturePanelSnapshotManifest",
            "chunks": [
                {
                    "chunk_hash": chunk_hash,
                    "uri": chunk.uri,
                    "metadata_hash": chunk.metadata_hash,
                    "row_count": table.num_rows,
                    "storage": chunk.storage.to_payload(),
                }
            ],
            "safe_summary": {"seed": seed},
        }
        snapshot_hash = feature_panel_manifest_identity(payload, ensure_ascii=False)
        artifact = resolver.publish_feature_panel_manifest(
            payload={**payload, "snapshot_hash": snapshot_hash},
            snapshot_hash=snapshot_hash,
        )
        return artifact, chunk

    rooted, rooted_chunk = publish("rooted")
    orphan, orphan_chunk = publish("orphan")
    report = panel_reachability(resolver, root_manifest_uris=(rooted.uri,))
    assert rooted.uri in report.reachable
    assert rooted_chunk.uri in report.reachable
    assert orphan.uri in report.unreferenced
    assert orphan_chunk.uri in report.unreferenced
    assert resolver.inspect_feature_panel_snapshot(rooted.uri) == {"seed": "rooted"}
    # Classification is observational. No method in this case can remove the orphan.
    orphan_manifest = resolver.load_feature_panel_manifest(orphan.uri)
    assert open_panel_manifest_part(resolver, orphan_manifest["chunks"][0]).row_count == 1
