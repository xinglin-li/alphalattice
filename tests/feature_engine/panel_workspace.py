"""The offline Feature workspace the Panel suites build and publish against.

A fixture provider over a deterministic 1,600-session walk, the fifteen-name
fixture manifest, the seeded Market Data workspace with its genesis closure,
and the Feature service plus snapshot publisher composed the way the product
composes them. Test support beside its owner (the Feature Foundation proof);
nothing here is product authority.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.quant.factor_contracts import FactorSpec
from alphalattice.control.workspace_runtime.artifacts import ArtifactResolver
from alphalattice.control.workspace_runtime.mutation_gate import WorkspaceMutationGate
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
from alphalattice.foundation.feature_engine.catalog.layer import FeatureCatalogLayer
from alphalattice.foundation.feature_engine.contracts import (
    FeatureBuildOutcome,
    FeatureBuildRequest,
    FeatureBuildStatus,
    FeatureInvalidation,
    PanelCrossSectionRange,
)
from alphalattice.foundation.feature_engine.inputs.closure_source import (
    FeatureClosureSourceRepository,
)
from alphalattice.foundation.feature_engine.panels.artifacts import (
    PanelArtifactCompositionOwner,
)
from alphalattice.foundation.feature_engine.panels.closure import (
    PanelClosurePublication,
    PanelClosurePublisher,
)
from alphalattice.foundation.feature_engine.panels.closure_artifacts import (
    PanelClosureArtifactStore,
)
from alphalattice.foundation.feature_engine.panels.closure_source import (
    PanelClosureSourceRepository,
)
from alphalattice.foundation.feature_engine.panels.feature_closure_coordinator import (
    FeatureBaseClosureCoordinator,
)
from alphalattice.foundation.feature_engine.panels.feature_closure_ledger import (
    FeatureClosureLedger,
)
from alphalattice.foundation.feature_engine.panels.identity import hash_panel_rows
from alphalattice.foundation.feature_engine.panels.logical_identity import (
    PanelLogicalArtifactStore,
    PanelLogicalIdentityPublisher,
)
from alphalattice.foundation.feature_engine.panels.recovery_binding import (
    PanelRecoveryBindingPublisher,
)
from alphalattice.foundation.feature_engine.producers.preprocessing.contracts import (
    PanelClippingEvidence,
)
from alphalattice.foundation.feature_engine.producers.reference_data import (
    MarketReference,
)
from alphalattice.foundation.feature_engine.publication.sector_map_activation import (
    SectorRevisionMapActivationCoordinator,
)
from alphalattice.foundation.feature_engine.publication.snapshots import (
    FeaturePanelSnapshotPublisher,
    resolve_panel_preprocessing_lineage,
)
from alphalattice.foundation.feature_engine.runtime.closure_genesis import (
    FeatureClosureGenesisService,
)
from alphalattice.foundation.feature_engine.runtime.service import (
    FeatureFoundationService,
)
from alphalattice.foundation.feature_engine.storage.repositories import (
    FeatureStateRepository,
    PanelStateRepository,
)
from alphalattice.foundation.market_data_ops.sources.manifest import (
    ManifestListing,
    MarketProfile,
    UniverseManifest,
)
from alphalattice.foundation.market_data_ops.sources.price_integrity import (
    build_trading_session_authority,
)
from alphalattice.foundation.market_data_ops.sources.sanitization import (
    sanitize_payload,
)
from alphalattice.foundation.market_data_ops.storage.duckdb import (
    MarketDataRepository,
)
from alphalattice.kernel import storage
from tests._support import development_universe
from tests._support.development_universe import DevelopmentProvider
from tests._support.identity_fixtures import fixture_digest
from tests.researcher_methodology_surface.real_workspace import SeededWalkProvider, ordered_window

NOW = datetime(2026, 8, 3, 22, tzinfo=UTC)


# Four calendar years in about two of sessions: a closed year's reuse reads the year before the
# open one (2019 beside 2020, which ends in its first quarter), and 2017's last days make the
# fourth year a rematerialization's three-year base cache evicts.
SESSIONS = tuple(pd.bdate_range("2017-12-27", "2020-02-03").date)
"""About two years of business days, through 2020-02-03: 2018 and 2019 closed and 2020 open in its
first quarter, past the widest formula's 274 observations; fifteen listings and SPY over them stay
within the development set's 10,000 bars a family."""


def extended_formula_layer(
    shipped: FeatureCatalog,
) -> tuple[FeatureCatalog, FeatureCatalogLayer, FeatureCatalog, FactorSpec]:
    from alphalattice.capabilities.quant.factor_contracts import FactorFamily, FactorTrack
    from alphalattice.foundation.feature_engine.producers.factors.formula import (
        formula_specification,
    )

    spec = formula_specification(
        FactorSpec(
            factor_id="formula_reversal_5",
            family=FactorFamily.PRICE_LEVEL_TREND,
            formula_ref="factor.formula",
            formula="close / lag(close, 5) - 1",
            window_sessions=1,
            lag_sessions=0,
            return_convention="as declared",
            required_fields=("close_split_adjusted",),
            literature_sources=("research-local note",),
            minimum_observations=1,
            absolute_tolerance=1e-10,
            relative_tolerance=1e-10,
            track=FactorTrack.MODEL,
        )
    )
    payload = shipped.to_payload()
    payload["factors"] = sorted(
        [*payload["factors"], spec.model_dump(mode="json")],
        key=lambda value: str(value["factor_id"]),
    )
    extended = FeatureCatalog.from_payload(payload)
    layer = FeatureCatalogLayer.over(extended)
    (column,) = layer.columns
    return extended, layer, column, spec


def fixture_session_authority(*, calendar_ids, start, end, as_of_timestamp):
    """Explicit synthetic weekday calendar, not a claim about exchange holidays."""
    assert as_of_timestamp.tzinfo is not None
    return build_trading_session_authority(
        calendar_ids=calendar_ids, sessions=tuple(day for day in SESSIONS if start <= day <= end)
    )


def open_closure(
    *,
    market_data: MarketDataRepository,
    panel_state: PanelStateRepository,
    feature_state: FeatureStateRepository,
    resolver: ArtifactResolver,
    manifest: UniverseManifest,
    reopened: bool = False,
) -> tuple[FeatureClosureLedger, FeatureBaseClosureCoordinator]:
    """Open a real genesis closure and return the product persistence owner.

    A workspace cannot persist Feature rows before a closure exists, which is
    what the genesis service establishes. Composing the real coordinator here
    rather than a bypass is what keeps this case honest about the ordering the
    product actually enforces.
    """

    catalog = FeatureCatalog.load()
    ledger = FeatureClosureLedger(PanelClosureArtifactStore(resolver))
    source = FeatureClosureSourceRepository(market_data.database.path)
    genesis = FeatureClosureGenesisService(
        panel_state=panel_state, source=source, ledger=ledger
    ).open_genesis(manifest=manifest, catalog=catalog)
    if genesis.disposition != ("REUSED_EXACT" if reopened else "GENESIS_READY"):
        raise AssertionError(f"unexpected genesis disposition: {genesis.disposition}")
    return ledger, FeatureBaseClosureCoordinator(
        store=feature_state,
        source=source,
        ledger=ledger,
        factor_ids=catalog.factor_ids,
    )


class FixtureProvider:
    name = "fixture"

    def __init__(self, symbols: tuple[str, ...]) -> None:
        self._symbols = symbols
        self.sectors = {symbol: f"Sector-{index // 5}" for index, symbol in enumerate(symbols)}
        self.sectors["SPY"] = "Reference"

    def fetch_daily(self, symbols, *, start, end):
        ordered_window(start, end, "daily")
        result = {}
        for symbol in symbols:
            seed = sum(ord(item) for item in symbol)
            rng = np.random.default_rng(seed)
            selected = tuple(session for session in SESSIONS if start <= session <= end)
            # Construct from its full history, so refresh windows do not change
            # a given bar's price when returned independently.
            history = tuple(session for session in SESSIONS if session <= end)
            prices = 100.0 * np.cumprod(1.0 + rng.normal(0.0002, 0.01, len(history)))
            by_date = dict(zip(history, prices, strict=True))
            position_by_date = {session: index for index, session in enumerate(history)}
            result[symbol] = tuple(
                {
                    "session_date": session.isoformat(),
                    "open": float(
                        by_date[session]
                        * (0.997 + 0.001 * np.sin((position_by_date[session] + seed) / 7))
                    ),
                    "high": float(
                        by_date[session]
                        * (1.01 + 0.001 * np.sin((position_by_date[session] + seed) / 11))
                    ),
                    "low": float(
                        by_date[session]
                        * (0.99 - 0.001 * np.cos((position_by_date[session] + seed) / 13))
                    ),
                    "close": float(by_date[session]),
                    "volume": 1_000_000
                    + seed
                    + ((position_by_date[session] * (seed % 97 + 3)) % 100_000),
                    "split_ratio": 0.0,
                    "cash_dividend": 0.0,
                    "capital_gain": 0.0,
                }
                for session in selected
            )
        return result

    def fetch_action_history(self, *, listing_id, provider_symbol, start, end):
        ordered_window(start, end, "action")
        del listing_id, provider_symbol, start, end
        return ()

    fetch_adjusted_close_history = SeededWalkProvider.fetch_adjusted_close_history

    fetch_current_sector = SeededWalkProvider.fetch_current_sector


def fixture_manifest(
    *, listing_count: int = 15, symbols: tuple[str, ...] = (), provider: str = "fixture"
) -> UniverseManifest:
    profile = MarketProfile(
        "fixture-feature-market",
        "Fixture feature market",
        "US",
        "USD",
        "XNYS",
        provider,
        "unadjusted",
        SESSIONS[-1],
        "CURRENT_UNIVERSE_RESEARCH_ONLY",
    )
    listings = tuple(
        ManifestListing(f"listing-{index:02d}", symbol, "XNYS", symbol)
        for index, symbol in enumerate(symbols or tuple(f"T{i:02d}" for i in range(listing_count)))
    )
    return UniverseManifest(
        "fixture-feature-manifest", profile, listings, fixture_digest("feature fixture manifest")
    )


def development_panel_inputs(
    members: tuple[development_universe.Listing, ...] = development_universe.DENSE_LISTINGS,
    *,
    row_cap: int = development_universe.ROW_CAP,
) -> tuple[UniverseManifest, DevelopmentProvider]:
    provider = DevelopmentProvider(sessions=SESSIONS, listings=members, row_cap=row_cap)
    symbols = tuple(item.provider_symbol or item.symbol for item in members)
    return fixture_manifest(symbols=symbols, provider=provider.name), provider


def capture_panel_closure(
    database_path: Path, resolver: ArtifactResolver
) -> tuple[PanelClosurePublication, PanelClosureArtifactStore]:
    store = PanelClosureArtifactStore(resolver)
    capture = PanelClosurePublisher(
        resolver=resolver,
        source=PanelClosureSourceRepository(database_path=database_path, resolver=resolver),
        store=store,
    )
    return capture.publish(), store


def clipping_evidence(
    resolver: ArtifactResolver, manifest: dict[str, object]
) -> PanelClippingEvidence:
    lineage = resolve_panel_preprocessing_lineage(
        resolver, panel_content_hash=str(manifest["panel_content_hash"])
    )
    assert lineage is not None
    return PanelClippingEvidence.model_validate(
        resolver.load_panel_clipping_evidence(
            resolver.panel_clipping_evidence_uri(str(lineage["clipping_evidence_hash"]))
        )
    )


def seed_feature_input_fixture(
    market_data: MarketDataRepository,
    feature_state: FeatureStateRepository,
    manifest: UniverseManifest,
    provider: FixtureProvider | DevelopmentProvider,
    *,
    end: date = SESSIONS[-1],
    spy_revision: str = fixture_digest("feature fixture SPY revision"),
) -> str:
    """Bulk-load verified fixture bars; raw-pipeline behavior has its own case.

    This keeps the feature case focused on vectorized materialization rather
    than spending its entire budget in the already-tested per-listing raw
    ingestion exercise.
    """

    market_data.bootstrap(manifest)
    reference = MarketReference.spy(manifest)
    market_data.bootstrap(reference.manifest)
    insert_fixture_bars(market_data, manifest, provider, start=SESSIONS[0], end=end)
    feature_state.upsert_market_reference(
        reference_id="SPY",
        listing_id=reference.listing_id,
        provider=provider.name,
        symbol="SPY",
        revision_hash=spy_revision,
        action_audit_receipt_hash=None,
        latest_session=end,
        observed_at=NOW,
    )
    return spy_revision


def insert_fixture_bars(
    market_data: MarketDataRepository,
    manifest: UniverseManifest,
    provider: FixtureProvider | DevelopmentProvider,
    *,
    start: date,
    end: date,
) -> None:
    reference = MarketReference.spy(manifest)
    payload = provider.fetch_daily(
        tuple(item.symbol for item in manifest.listings), start=start, end=end
    )
    asset_bars = sanitize_payload(manifest, provider.name, payload, tuple(payload)).bars
    spy_payload = provider.fetch_daily(("SPY",), start=start, end=end)
    spy_bars = sanitize_payload(reference.manifest, provider.name, spy_payload, ("SPY",)).bars
    records = [
        {
            "listing_id": bar.listing_id,
            "provider": bar.provider,
            "session_date": bar.session_date,
            "open": bar.open,
            "high": bar.high,
            "low": bar.low,
            "close": bar.close,
            "volume": bar.volume,
            # Fixture lineage is deliberately deterministic; action behavior is
            # covered by the market-data-operations case.
            "payload_hash": f"fixture-{bar.listing_id}-{bar.session_date.isoformat()}",
            "observed_at": NOW.replace(tzinfo=None),
        }
        for bar in (*asset_bars, *spy_bars)
    ]
    adjusted_records = [
        {
            "listing_id": bar.listing_id,
            "provider": bar.provider,
            "session_date": bar.session_date,
            "adjusted_close": bar.close,
            "payload_hash": f"fixture-adjusted-{bar.listing_id}-{bar.session_date.isoformat()}",
            "updated_at": NOW.replace(tzinfo=None),
        }
        for bar in (*asset_bars, *spy_bars)
    ]
    connection = market_data._connect()
    try:
        connection.register("fixture_raw", pa.Table.from_pylist(records))
        connection.execute("INSERT INTO raw_daily_bar_current SELECT * FROM fixture_raw")
        connection.unregister("fixture_raw")
        connection.register("fixture_adjusted", pa.Table.from_pylist(adjusted_records))
        connection.execute(
            "INSERT INTO provider_adjusted_close_current SELECT * FROM fixture_adjusted"
        )
        connection.unregister("fixture_adjusted")
    finally:
        connection.close()


@dataclass
class PanelWorkspace:
    market_data: MarketDataRepository
    feature_state: FeatureStateRepository
    panel_state: PanelStateRepository
    resolver: ArtifactResolver
    gate: WorkspaceMutationGate
    ledger: FeatureClosureLedger
    service: FeatureFoundationService
    publisher: FeaturePanelSnapshotPublisher
    provider: FixtureProvider | DevelopmentProvider


@pytest.fixture
def panel_machine(tmp_path: Path) -> Iterator[None]:
    """Scope the Data writer to a test that builds Panel artifacts, in `workspace` beside it."""
    from alphalattice.foundation.data_layer import history
    from tests._support.surfaces_0210 import surface_history

    workspace = tmp_path / "panel-machine"
    workspace.mkdir()
    with surface_history(workspace):
        history.workspace_on_log(tmp_path / "workspace", "workspace")
        yield


def panel_workspace(
    root: Path,
    manifest: UniverseManifest,
    *,
    end: date,
    spy: str,
    seed: bool = True,
    provider: FixtureProvider | DevelopmentProvider | None = None,
) -> PanelWorkspace:
    """The fixture workspace at ``root``: seeded through ``end``, or reopened as it stands."""
    if provider is None:
        provider = FixtureProvider(tuple(item.symbol for item in manifest.listings))
    folder = root / "workspace"
    folder.mkdir(parents=True, exist_ok=True)
    history.workspace_on_log(folder, folder.name)
    market_data = MarketDataRepository(folder)
    feature_state = FeatureStateRepository(market_data.database, market_data=market_data)
    panel_state = PanelStateRepository(market_data.database, market_data=market_data)
    if seed:
        seed_feature_input_fixture(
            market_data, feature_state, manifest, provider, end=end, spy_revision=spy
        )
    gate = WorkspaceMutationGate()
    # The product layout: artifacts beside the database, which the residue
    # owner resolves from the workspace root.
    resolver = ArtifactResolver(market_data.workspace / "artifacts")
    ledger, feature_persistence = open_closure(
        market_data=market_data,
        panel_state=panel_state,
        feature_state=feature_state,
        resolver=resolver,
        manifest=manifest,
        reopened=not seed,
    )
    service = FeatureFoundationService(
        market_data=market_data,
        feature_state=feature_state,
        panel_state=panel_state,
        manifest=manifest,
        provider=provider,
        mutation_gate=gate,
        panel_artifacts=PanelArtifactCompositionOwner(resolver),
        feature_persistence=feature_persistence,
        sector_activation=SectorRevisionMapActivationCoordinator(
            store=feature_state, mutation_gate=gate, ledger=ledger
        ),
        session_authority_resolver=fixture_session_authority,
    )
    publisher = FeaturePanelSnapshotPublisher(
        feature_state=feature_state,
        panel_state=panel_state,
        resolver=resolver,
        mutation_gate=gate,
        recovery_binding=PanelRecoveryBindingPublisher(ledger=ledger, resolver=resolver),
        logical_identity=PanelLogicalIdentityPublisher(
            resolver=resolver,
            store=PanelLogicalArtifactStore(PanelClosureArtifactStore(resolver)),
        ),
    )
    return PanelWorkspace(
        market_data,
        feature_state,
        panel_state,
        service.panel_artifacts.resolver,
        gate,
        ledger,
        service,
        publisher,
        provider,
    )


def build_and_publish(
    workspace: PanelWorkspace,
    manifest: UniverseManifest,
    *,
    spy: str,
    as_of: date,
    history_start: date = SESSIONS[0],
    observed_at: datetime,
    invalidations: tuple[FeatureInvalidation, ...] = (),
    refresh_sector: bool,
) -> tuple[FeatureBuildOutcome, dict[str, object]]:
    request = FeatureBuildRequest.create(
        manifest_revision=manifest.revision_sha256,
        catalog=workspace.service.catalog.binding,
        spy_revision=spy,
        history_start=history_start,
        as_of_session=as_of,
        invalidations=invalidations,
    )
    outcome = workspace.service.build(
        request, observed_at=observed_at, refresh_sector=refresh_sector
    )
    assert outcome.status is FeatureBuildStatus.COMPLETED, outcome
    published = workspace.publisher.publish(
        manifest=manifest, history_start=history_start, as_of_session=as_of, observed_at=observed_at
    )
    return outcome, workspace.resolver.load_feature_panel_manifest(published.artifact.uri)


def new_session_invalidations(manifest: UniverseManifest, session: date):
    return tuple(
        FeatureInvalidation(
            "normal_new_session",
            listing_id=item.listing_id,
            earliest_session=session,
            affected_sessions=(session,),
            source_receipt_hash=canonical_hash([item.listing_id, session.isoformat()]),
        )
        for item in manifest.listings
    )


def identity_panel_table(raw: pa.Table) -> pa.Table:
    """Hash a fresh fixture table under the declared golden panel identity."""
    return hash_panel_rows(
        raw,
        manifest_revision="blake3:" + "1" * 64,
        sector_revision="blake3:" + "2" * 64,
        catalog_hash="blake3:" + "3" * 64,
        policy_hash="blake3:" + "4" * 64,
        factor_ids=("factor_a", "factor_b"),
    )


def availability_rows(
    workspace: PanelWorkspace, manifest: Mapping[str, Any], *lending: str
) -> pa.Table:
    """What was measured of a published Panel's factors, as its own reader reads it."""
    ranges = tuple(
        PanelCrossSectionRange.from_payload(item)
        for chunk in manifest["chunks"]
        for item in chunk["cross_sections"]
    )
    lineage = manifest["safe_summary"]["lineage"]
    return workspace.panel_state.panel_availability_rows(
        cross_sections=ranges,
        catalogs=(str(lineage["catalog_hash"]), *lending),
        policy_hash=str(lineage["policy_hash"]),
        start=min(one.first_session for one in ranges),
        end=max(one.last_session for one in ranges),
    )


def written_by(workspace: PanelWorkspace, catalog_hash: str) -> set[tuple[str, str]]:
    """Each factor the lake has rows of under a catalog, with the binding that measured them."""
    port = history.store()
    assert port is not None
    with storage.cursor(port.lake) as cursor:
        rows = cursor.execute(
            "SELECT DISTINCT factor_id, panel_binding_hash FROM panel_availability_latest"
            " WHERE workspace_id = ? AND catalog_hash = ?",
            [workspace.panel_state._panels.workspace_id, catalog_hash],
        ).fetchall()
    return {(str(factor), str(binding)) for factor, binding in rows}
