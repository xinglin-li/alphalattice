"""The two-name acquisition manifest the workspace-maintenance suites bind.

One fixture universe (AAPL, MSFT on XNAS) under the research-only current
universe profile, as of the suites' shared clock. Test support beside its
owner (the maintenance coordinator proof); nothing here is product authority.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import UTC, date, datetime

import duckdb

from alphalattice.foundation.market_data_ops.sources.manifest import (
    ManifestListing,
    MarketProfile,
    UniverseManifest,
)

NOW = datetime(2026, 8, 3, 22, tzinfo=UTC)


def stored_actions(
    listing_id: str, provider: str, *, held: Iterable[date], learned: Mapping[date, datetime]
) -> duckdb.DuckDBPyConnection:
    """One listing's stored sessions and the corporate actions learned since, by when each was."""
    rows = duckdb.connect()
    for table, day in (
        ("raw_daily_bar_current", "session_date"),
        ("bar_revision", "session_date"),
        ("corporate_action_revision", "effective_date"),
    ):
        rows.execute(
            f"CREATE TABLE {table} (listing_id VARCHAR, provider VARCHAR,"
            f" {day} DATE, observed_at TIMESTAMP)"
        )
    for table, days in (
        ("raw_daily_bar_current", dict.fromkeys(held)),
        ("corporate_action_revision", learned),
    ):
        for session, seen in days.items():
            stamp = None if seen is None else seen.replace(tzinfo=None)
            rows.execute(
                f"INSERT INTO {table} VALUES (?, ?, ?, ?)", [listing_id, provider, session, stamp]
            )
    return rows


def acquisition_manifest() -> UniverseManifest:
    profile = MarketProfile(
        market_profile_id="us-current-index-research",
        display_name="US current index research",
        market="US",
        currency="USD",
        calendar_id="XNAS+XNYS",
        provider="fixture",
        daily_price_basis="split_adjusted",
        manifest_as_of=NOW.date(),
        data_validity_class="CURRENT_UNIVERSE_RESEARCH_ONLY",
    )
    listings = tuple(
        ManifestListing(
            listing_id=f"listing-{symbol.casefold()}",
            symbol=symbol,
            mic="XNAS",
            provider_symbol=symbol,
        )
        for symbol in ("AAPL", "MSFT")
    )
    return UniverseManifest(
        manifest_id="us-current-index-research:acquisition:fixture",
        profile=profile,
        listings=listings,
        revision_sha256="a" * 64,
        membership_fingerprint="b" * 64,
        qualification_policy_hash="c" * 64,
    )
