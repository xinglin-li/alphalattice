"""Tests for whether a company's prices may be used in a workspace, as the lake keeps it."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import asdict
from datetime import timedelta
from pathlib import Path

import pytest

from alphalattice.control.workspace_runtime.database import (
    ASKED_NAMES_DATABASE_FILENAME,
    WorkspaceDatabase,
)
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.market_data_ops.sources.contracts import FailureEvidence
from alphalattice.foundation.market_data_ops.sources.manifest import UniverseManifest
from alphalattice.foundation.market_data_ops.storage import coverage, listing_quality
from alphalattice.foundation.market_data_ops.storage.duckdb import (
    CurrentUniverseQualityAdmission,
    MarketDataRepository,
)
from alphalattice.kernel import storage
from tests.integration.market_data_ops.storage.test_world import DAYS, NEW, bars
from tests.integration.market_data_ops.storage.test_world import published_once as published_once
from tests.integration.market_data_ops.storage.test_world import workspace as workspace
from tests.workspace_maintenance.acquisition_manifest import NOW

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/storage/listing_quality.py"
pytestmark = pytest.mark.proves("market_data_ops.a_companys_quality_is_a_version_of_its_row")


def refuse(store: MarketDataRepository, manifest: UniverseManifest, *listings: str) -> None:
    """An onboarding's own checks find these companies' prices too few."""
    store.admit_current_universe_onboarding(
        manifest,
        onboarding_id="onboarding",
        candidate_manifest_hash=manifest.revision_sha256,
        candidate_manifest_document=asdict(manifest),
        history_start=DAYS[0],
        as_of_session=DAYS[-1],
        calendar_by_listing_id={one.listing_id: one.mic for one in manifest.listings},
        observed_at=NOW,
    )
    store.record_current_universe_quality_admission(
        [
            CurrentUniverseQualityAdmission(
                onboarding_id="onboarding",
                listing_id=listing,
                eligible=False,
                expected_sessions=len(DAYS),
                observed_sessions=2,
                missing_sessions=2,
                missing_ratio=0.5,
                maximum_consecutive_gap=2,
                reasons=("TOO_FEW", "A_GAP"),
                evaluated_at=NOW + timedelta(hours=1),
            )
            for listing in listings
        ]
    )


def versions() -> int:
    port = history.store()
    assert port is not None
    with storage.cursor(port.lake) as cursor:
        counted = cursor.execute("SELECT count(*) FROM listing_quality_versions")
        return int(storage.first(counted)[0])


@pytest.mark.parametrize("workspace", ["published"], indirect=True)
def test_a_company_is_refused_and_taken_in_again(
    workspace: Iterator[tuple[MarketDataRepository, UniverseManifest, Path]],
) -> None:
    """Prices that pass write nothing. A refusal is written once however often its step runs, and
    ends when the company's prices pass again."""
    store, manifest, _ = workspace
    profile = manifest.profile.market_profile_id
    before = coverage.unqualified(store, profile)
    bars(store, manifest, (NEW,), 101.0, 0.01)
    written = versions()

    refuse(store, manifest, "listing-msft")
    refuse(store, manifest, "listing-msft")
    review = FailureEvidence("listing-aapl", profile, "data.a", DAYS[0], DAYS[-1], NOW)
    store.record_failures([review])
    refused, kept = coverage.unqualified(store, profile), versions()
    bars(store, manifest, (NEW,), 102.0, 1)
    after = coverage.unqualified(store, profile)

    assert (before, written, after) == ({}, 0, {})
    assert refused == {
        "AAPL": ("data.a", None, None),
        "MSFT": ("TOO_FEW; A_GAP", 2, DAYS[-1]),
    }
    assert (kept, versions()) == (2, 4)
    assert listing_quality.refused("another", ["listing-msft"]) == {}


@pytest.mark.parametrize("workspace", ["published"], indirect=True)
def test_prices_a_list_does_not_have_say_nothing_of_it(
    workspace: Iterator[tuple[MarketDataRepository, UniverseManifest, Path]], tmp_path: Path
) -> None:
    """Prices that were only asked for do not end a refusal, and a company with none is not used."""
    store, manifest, _ = workspace
    profile = manifest.profile.market_profile_id
    refuse(store, manifest, "listing-msft")
    asked = WorkspaceDatabase(store.path.parent, filename=ASKED_NAMES_DATABASE_FILENAME)
    beside = MarketDataRepository(asked)
    beside.bootstrap(manifest)
    bars(beside, manifest, DAYS, 101.0, 0)
    fresh = MarketDataRepository(tmp_path / "fresh")
    fresh.bootstrap(manifest)

    assert coverage.unqualified(store, profile) == {"MSFT": ("TOO_FEW; A_GAP", 2, DAYS[-1])}
    assert versions() == 1
    unpriced = (listing_quality.NO_PRICE, None, None)
    assert coverage.unqualified(fresh, profile) == dict.fromkeys(("AAPL", "MSFT"), unpriced)


__all__ = ["published_once", "workspace"]
