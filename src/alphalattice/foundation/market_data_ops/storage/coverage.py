"""How far the market store reaches for each listing beside its prices, and which are not used."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from datetime import date
from typing import TYPE_CHECKING

from alphalattice.foundation.market_data_ops.sources.manifest import id_of_ticker

from . import listing_quality, market_snapshots, own_records, world_reads
from .duckdb import asked_store
from .listing_ids import ASKED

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


def by_ticker(
    names: Sequence[str],
    market: MarketDataRepository,
    manifest: UniverseManifest,
    standing: Collection[str] = (),
) -> dict[str, str]:
    """The listing each of `names`, as a hand writes them, is held under: `tickers`', else the one
    its prices stand under once they are asked for. A book that began on that one (`standing`, the
    listings it is kept by) goes on with it, a list that takes the company in later or not."""
    held = tickers(market, manifest)
    apart = {name: ASKED + id_of_ticker(manifest.profile, name) for name in names}
    return {
        name: one if one in standing or name not in held else held[name]
        for name, one in apart.items()
    }


def written_names(
    names: Sequence[str],
    market: MarketDataRepository,
    manifest: UniverseManifest,
    standing: Collection[str] = (),
) -> dict[str, str]:
    """The `names` a hand wrote, by the listing each is held under: the workspace's own list may
    not have them. One it holds under none, as a company that was renamed or that nobody asked for
    yet, is left out, for its list to say that it is missing. Nothing is read for none."""
    if not names:
        return {}
    held = by_ticker(names, market, manifest, standing)
    asked: set[str] = set()
    if any(one.startswith(ASKED) for one in held.values()) and (store := asked_store(market)):
        asked = {ASKED + one for one in every_listing(store, manifest.profile).values()}
    return {
        listing: name
        for name, listing in held.items()
        if listing in asked or not listing.startswith(ASKED)
    }


def symbols_of(
    listings: Collection[str], market: MarketDataRepository, profile: MarketProfile
) -> dict[str, str]:
    """The newest symbol of each of `listings` this workspace has held, an asked name's as it is
    held apart."""
    ever = {listing: name for name, listing in every_listing(market, profile).items()}
    if any(one.startswith(ASKED) for one in listings) and (store := asked_store(market)):
        ever |= {ASKED + one: name for name, one in every_listing(store, profile).items()}
    return {one: ever[one] for one in listings if one in ever}


def written(market: MarketDataRepository) -> tuple[object, ...]:
    """What the market store and the Host's catalogue under it stand at (`world_reads.written`)."""
    return world_reads.written(market.path)


def unqualified(
    market: MarketDataRepository, market_profile_id: str
) -> dict[str, tuple[str, int | None, date | None]]:
    """Each listing whose prices did not qualify, by its symbol: the code of why, how many
    sessions its newest qualification saw a price on and the last session it read, None where
    none was counted."""
    pending = market_snapshots.pending_table(market.path, "raw_daily_bar_current")
    sessions = world_reads.list_work(market.path).sessions()
    with market.database.read_transaction(bind_relations=False) as connection:
        priced = (
            f"SELECT listing_id FROM {market_snapshots.VERSIONS} WHERE world_table = 'raw_bar'"
            if market_snapshots.enabled(connection)
            else "SELECT NULL AS listing_id WHERE false"
        )
        with own_records.placed(connection, market.path, own_records.QUALITY) as measures:
            rows = connection.execute(
                f"""
                SELECT l.listing_id, l.display_symbol, l.listing_id IN (
                    {priced} UNION SELECT listing_id FROM {pending}
                ) AS priced, (
                    SELECT arg_max(a.observed_sessions, a.evaluated_at)
                    FROM {measures} a WHERE a.listing_id = l.listing_id
                ) AS observed, (
                    SELECT arg_max(o.as_of_session, a.evaluated_at)
                    FROM {measures} a
                    JOIN (SELECT unnest($works::VARCHAR[]) AS onboarding_id,
                        unnest($sessions::DATE[]) AS as_of_session) o USING (onboarding_id)
                    WHERE a.listing_id = l.listing_id
                ) AS through
                FROM listing l WHERE l.market_profile_id = $profile
                """,
                {
                    "works": list(sessions),
                    "sessions": list(sessions.values()),
                    "profile": market_profile_id,
                },
            ).fetchnumpy()
    through = rows.pop("through").astype("datetime64[D]").tolist()
    listings, symbols, priced_ones, observed = (column.tolist() for column in rows.values())
    workspace_id = world_reads.workspace(market.path)
    refused = {} if workspace_id is None else listing_quality.refused(workspace_id, listings)
    without_price = (listing_quality.UNREADY, listing_quality.NO_PRICE)
    why = {
        listing: refused.get(listing, None if priced else without_price)
        for listing, priced in zip(listings, priced_ones, strict=True)
    }
    return {
        symbol: (said[1], seen, last)
        for listing, symbol, seen, last in zip(listings, symbols, observed, through, strict=True)
        if (said := why[listing]) is not None
    }


def actions_read_through(
    market: MarketDataRepository, listing_ids: Sequence[str]
) -> dict[str, date]:
    """The day each listing's dividends and splits were last read and checked to; one never checked
    is absent."""
    return market.audits.checked_through(listing_ids)
