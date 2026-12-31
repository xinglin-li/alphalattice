"""Which market a listing or a workspace's list is of: whoever needs a calendar, a zone, a currency
or the fund beside a share asks here with what it has in hand, and nobody assumes one."""

from __future__ import annotations

import json
from collections.abc import Collection
from contextlib import closing

from alphalattice.control.workspace_runtime.database import WorkspaceDatabase
from alphalattice.foundation.data_layer.history import catalog_session, opened_log
from alphalattice.kernel import storage
from alphalattice.markets import Market, market

from .listing_ids import asked_listing, world_listing
from .world import _log_rows as log_rows
from .world import market_of, universe_name


def listing_market(listings: Collection[str]) -> Market:
    """The one market these listings are of.

    Args:
        listings: Their ids, of a list or of names that were asked for.

    Returns:
        Its declaration; for listings world has no row of, that of a listing naming no market.

    Raises:
        ValueError: `market.undeclared`, or `market.several` where they are of more than one: what
            is laid on one calendar cannot hold them all.
    """
    ids = sorted({one(listing) for listing in listings for one in (world_listing, asked_listing)})
    mics: list[str] = []
    with catalog_session() as cursor:
        if cursor is not None and ids:
            held = cursor.execute(
                "SELECT list(DISTINCT m.mic) FROM lake.world.listing l"
                " JOIN lake.world.market m USING (market_id)"
                " WHERE l.listing_id IN (SELECT unnest(?::UUID[]))"
                " AND NOT l.retracted AND NOT m.retracted"
                " AND NOT EXISTS (SELECT 1 FROM lake.world.superseded s WHERE"
                " s.table_id = world_table_id('listing') AND s.version_id = l.version_id"
                " OR s.table_id = world_table_id('market') AND s.version_id = m.version_id)",
                [ids],
            )
            mics = storage.first(held)[0] or []
    found = {one.id: one for one in map(market, mics)}
    if len(found) > 1:
        raise ValueError(f"market.several: {', '.join(sorted(found))}")
    return next(iter(found.values()), market(None))


def quote_currencies(database: WorkspaceDatabase, listings: Collection[str]) -> dict[str, str]:
    """Read the native currencies held for the requested quotes in the asked-name store."""
    currencies: dict[str, str] | None
    with closing(database.connect(read_only=True)) as connection:
        (currencies,) = storage.first(
            connection.execute(
                "SELECT map(list(l.listing_id), list(p.currency))"
                " FROM listing l JOIN market_profile p USING (market_profile_id)"
                " WHERE l.listing_id IN (SELECT unnest(?))",
                [list(listings)],
            )
        )
    return currencies or {}


def list_market(workspace_id: str, profile: str) -> Market:
    """The market of a workspace's list, by the calendar its registered profile names; that of a
    listing naming no market where the workspace has registered none."""
    spec = log_rows(
        "SELECT v.spec FROM definition_version v JOIN definition_name n USING (definition_id)"
        " WHERE n.family = 'universe' AND n.name = ? ORDER BY v.version DESC LIMIT 1",
        (universe_name(workspace_id, profile),),
    )
    return market(market_of(json.loads(spec[0][0])["profile"]["calendar_id"]) if spec else None)


def own_market(profile: str) -> Market:
    """The market of the open workspace's list, for a page or a question with no listing in hand;
    that of a listing naming no market while no workspace is open."""
    opened = opened_log()
    return market(None) if opened is None else list_market(opened[1], profile)


__all__ = ["list_market", "listing_market", "own_market", "quote_currencies"]
