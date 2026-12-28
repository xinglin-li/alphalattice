"""How far the market store reaches for each listing beside its prices, and which are not used."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import TYPE_CHECKING

from alphalattice.control.workspace_runtime.database import store_fingerprint
from alphalattice.foundation.data_layer import history
from alphalattice.kernel import storage

if TYPE_CHECKING:
    from alphalattice.foundation.market_data_ops.sources.manifest import (
        MarketProfile,
        UniverseManifest,
    )

    from .duckdb import MarketDataRepository


def every_listing(market: MarketDataRepository, profile: MarketProfile) -> dict[str, str]:
    """Each listing this workspace has held of a market, by its provider's newest symbol for it,
    one that has left the list included; of two that bore one symbol, the later."""
    with market.database.read_transaction() as connection:
        rows = connection.execute(
            """
            SELECT provider_symbol, listing_id
            FROM listing l JOIN provider_symbol_mapping p USING (listing_id)
            WHERE l.market_profile_id = ? AND p.provider = ?
            QUALIFY row_number() OVER (PARTITION BY listing_id ORDER BY effective_from DESC) = 1
            ORDER BY effective_from, listing_id
            """,
            [profile.market_profile_id, profile.provider],
        ).fetchnumpy()
    return dict(zip(rows["provider_symbol"].tolist(), rows["listing_id"].tolist(), strict=True))


def tickers(market: MarketDataRepository, manifest: UniverseManifest) -> dict[str, str]:
    """The listing each ticker is of today: the list's own, else the last company's to bear it."""
    ever = every_listing(market, manifest.profile)
    return ever | {item.provider_symbol: item.listing_id for item in manifest.listings}


def written_names(
    names: Sequence[str], market: MarketDataRepository, manifest: UniverseManifest
) -> dict[str, str]:
    """The `names` a hand wrote, by the listing each is held under: the workspace's own list may
    not have them. Nothing is read for none."""
    held = tickers(market, manifest) if names else {}
    return {held[name]: name for name in names if name in held}


def written(market: MarketDataRepository) -> tuple[object, ...]:
    """What the market store and the Host's catalogue under it stand at, reading no row of either:
    the same until one of them is written."""
    if (port := history.store()) is None:
        return str(store_fingerprint(market.path)), None
    with storage.cursor(port.lake) as lake:  # pages ask at once, and one connection serves one call
        newest = storage.first(lake.execute("SELECT max(snapshot_id) FROM lake.snapshots()"))[0]
    return str(store_fingerprint(market.path)), newest


def unqualified(
    market: MarketDataRepository, market_profile_id: str
) -> dict[str, tuple[str, int | None, date | None]]:
    """Each listing whose prices did not qualify, by its symbol: the code of why, how many
    sessions its newest qualification saw a price on and the last session it read, None where
    none was counted."""
    with market.database.read_transaction(bind_relations=False) as connection:
        rows = connection.execute(
            """
            SELECT l.display_symbol, q.summary, (
                SELECT arg_max(a.observed_sessions, a.evaluated_at)
                FROM current_universe_quality_admission a WHERE a.listing_id = q.listing_id
            ) AS observed, (
                SELECT arg_max(o.as_of_session, a.evaluated_at)
                FROM current_universe_quality_admission a
                JOIN current_universe_onboarding o USING (onboarding_id)
                WHERE a.listing_id = q.listing_id
            ) AS through
            FROM data_quality q JOIN listing l USING (listing_id)
            WHERE l.market_profile_id = ? AND q.quality_state <> 'READY'
            """,
            [market_profile_id],
        ).fetchnumpy()
    through = rows.pop("through").astype("datetime64[D]").tolist()
    symbols, codes, observed = (column.tolist() for column in rows.values())
    return dict(zip(symbols, zip(codes, observed, through, strict=True), strict=True))


def actions_read_through(
    market: MarketDataRepository, listing_ids: Sequence[str]
) -> dict[str, date]:
    """The day each listing's dividends and splits were last read and checked to; one never checked
    is absent."""
    with market.database.read_transaction(bind_relations=False) as connection:
        rows = connection.execute(
            """
            SELECT listing_id, max(requested_as_of) AS through FROM action_audit_receipt
            WHERE listing_id IN (SELECT unnest(?::VARCHAR[])) GROUP BY listing_id
            """,
            [list(listing_ids)],
        ).fetchnumpy()
    days = rows["through"].astype("datetime64[D]").tolist()
    return dict(zip(rows["listing_id"].tolist(), days, strict=True))
