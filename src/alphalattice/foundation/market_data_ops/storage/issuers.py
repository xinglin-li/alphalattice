"""Admit and read issuer links from identified listings and published instrument evidence."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, Final

from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.store import newest
from alphalattice.kernel import storage
from alphalattice.markets import asked_market, market

from .listing_ids import asked_listing, world_listing

_TABLE: Final = "listing_issuer"
_TENCENT: Final = "f0fed9da-c0ee-41cb-9097-a9fe59e65b6a"
_CITI_TENCENT: Final = (
    "https://depositaryreceipts.citi.com/adr/guides/pgm_d.aspx"
    "?cusip=88032Q109&pageId=23&subpageID=104&typeDisplay=A"
)
_CHECKED_ON: Final = "2026-12-28"
# Match the verified Yahoo alias on the clock and currency of the accepted listing.
_LINKS: Final = {
    ("0700.HK", "HKD"): (_TENCENT, "BBG000BJ35N5", _CITI_TENCENT),
    ("TCEHY", "USD"): (_TENCENT, "BBG000SGZ3Z0", _CITI_TENCENT),
}


def issuer_rows(
    aliases: Sequence[Mapping[str, Any]], markets: Mapping[str, tuple[str, str]], at: datetime
) -> list[dict[str, str]]:
    """Resolve the verified aliases within the dates and quote units of their records."""
    found = {}
    for alias in aliases:
        listing = str(alias["listing_id"])
        if (venue := markets.get(listing)) is None:
            continue
        mic, currency = venue
        symbol = str(alias["symbol"])
        link = _LINKS.get((symbol, currency))
        if link is not None and (asked_market(symbol) or market(None)).id != mic:
            continue
        if link is None or alias["valid_from"] > _CHECKED_ON:
            continue
        if alias["valid_to"] is not None and alias["valid_to"] <= _CHECKED_ON:
            continue
        issuer, figi, evidence = link
        found[listing] = {
            "listing_id": listing,
            "issuer_id": issuer,
            "instrument_figi": figi,
            "evidence": evidence,
            "observed_at": at.astimezone(UTC).isoformat(),
        }
    return list(found.values())


def listing_issuers(listings: Sequence[str]) -> dict[str, str]:
    """The current issuer links of these local listing ids, from either store's world rows."""
    candidates = {one: (world_listing(one), asked_listing(one)) for one in listings}
    with history.catalog_session() as cursor:
        if cursor is None or not candidates:
            return {}
        (exists,) = storage.first(
            cursor.execute(
                "SELECT EXISTS (SELECT 1 FROM information_schema.tables"
                " WHERE table_catalog = 'lake' AND table_schema = 'world' AND table_name = ?)",
                [_TABLE],
            )
        )
        if not exists:
            return {}
        (found,) = storage.first(
            cursor.execute(
                "SELECT map(list(listing_id::VARCHAR), list(issuer_id::VARCHAR))"
                f" FROM {newest(_TABLE)} WHERE NOT retracted"
                " AND listing_id IN (SELECT unnest(?::UUID[]))",
                [[identifier for pair in candidates.values() for identifier in pair]],
            )
        )
    held = found or {}
    result = {}
    for name, pair in candidates.items():
        issuers = {held[item] for item in pair if item in held}
        if len(issuers) > 1:
            raise ValueError(f"market.issuer_conflict: {name}")
        if issuers:
            result[name] = next(iter(issuers))
    return result


__all__ = ["issuer_rows", "listing_issuers"]
