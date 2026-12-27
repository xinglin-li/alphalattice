"""Advisory health counts for the world catalog's requested Daily session."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Literal, TypedDict

from alphalattice.foundation.data_layer.history_runtime import catalog_projection

CHECK_IDS = (
    "source_freshness",
    "not_null",
    "unique",
    "accepted_values",
    "relationships",
)
"""Stable identifiers in recorded Daily results."""


class MarketHealthCheck(TypedDict):
    """The stable identity, verdict and failure count of one Daily check."""

    id: str
    status: Literal["PASS", "FAIL", "UNAVAILABLE"]
    count: int | None


# Freshness counts the names of the list that have no price for the completed market session, so
# weekends and holidays do not age a fresh source, and no company outside it hides one. The
# integrity checks use physical rows in that session. A new version of the same bar is a distinct
# legitimate row.
_COUNTS = """
WITH bars AS MATERIALIZED (
    SELECT provider_id, listing_id, session_date, version_id
    FROM lake.world.raw_bar WHERE session_date = ?
)
SELECT
    (SELECT count(*) FROM (SELECT unnest(CAST(? AS VARCHAR[])) AS listing_id) named
        WHERE listing_id NOT IN (SELECT CAST(listing_id AS VARCHAR) FROM raw_bar_latest
            WHERE session_date = ? AND listing_id IS NOT NULL)),
    (SELECT count(*) FROM bars
        WHERE provider_id IS NULL OR listing_id IS NULL OR version_id IS NULL),
    (SELECT count(*) FROM (
        SELECT 1 FROM bars
        WHERE provider_id IS NOT NULL AND listing_id IS NOT NULL AND version_id IS NOT NULL
        GROUP BY provider_id, listing_id, session_date, version_id HAVING count(*) > 1
    )),
    (SELECT count(*) FROM lake.world.corporate_action
        WHERE effective_date = ?
        AND kind NOT IN ('split', 'dividend', 'spinoff', 'delisting')),
    (SELECT count(*) FROM bars b WHERE b.listing_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM lake.world.listing l WHERE l.listing_id = b.listing_id
    ))
"""


def unavailable_market_health() -> list[MarketHealthCheck]:
    """Represent unavailable readings without reporting false zero counts."""
    return [{"id": name, "status": "UNAVAILABLE", "count": None} for name in CHECK_IDS]


def market_health(session: date, listings: Sequence[str]) -> list[MarketHealthCheck]:
    """Read the five failure counts using the Host's held StorePort projection.

    Args:
        session: The completed session a Daily is of.
        listings: World's ids of the list's own names, whose prices that Daily rests on.
    """
    from duckdb import Error  # lazy: only the data extra has a catalog to check

    try:
        given = (session, list(listings), session, session)
        with catalog_projection("daily_market_health", _COUNTS, given) as result:
            rows = result.fetchall() if result is not None else ()
    except (Error, OSError):
        rows = ()
    if not rows:
        return unavailable_market_health()
    return [
        {"id": name, "status": "PASS" if count == 0 else "FAIL", "count": int(count)}
        for name, count in zip(CHECK_IDS, rows[0], strict=True)
    ]
