"""How far the market store reaches for each listing beside its prices, and which are not used."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import TYPE_CHECKING

from alphalattice.control.workspace_runtime.database import store_fingerprint
from alphalattice.foundation.data_layer import history
from alphalattice.kernel import storage

if TYPE_CHECKING:
    from .duckdb import MarketDataRepository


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
) -> dict[str, tuple[str, int | None]]:
    """Each listing whose prices did not qualify, by its symbol: the code of why, and how many
    sessions its newest qualification saw a price on, None where none was counted."""
    with market.database.read_transaction(bind_relations=False) as connection:
        rows = connection.execute(
            """
            SELECT l.display_symbol, q.summary, (
                SELECT arg_max(a.observed_sessions, a.evaluated_at)
                FROM current_universe_quality_admission a WHERE a.listing_id = q.listing_id
            ) AS observed
            FROM data_quality q JOIN listing l USING (listing_id)
            WHERE l.market_profile_id = ? AND q.quality_state <> 'READY'
            """,
            [market_profile_id],
        ).fetchnumpy()
    symbols, codes, observed = (column.tolist() for column in rows.values())
    return dict(zip(symbols, zip(codes, observed, strict=True), strict=True))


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
