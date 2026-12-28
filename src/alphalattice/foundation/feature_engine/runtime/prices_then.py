"""Whether the prices somebody read at a moment have moved since: those of the companies on the list
over the days they read, and of no other."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import numpy as np

from alphalattice.foundation.feature_engine.runtime.past_rows import Builds, builds
from alphalattice.foundation.feature_engine.runtime.strategy_days import (
    LIST,
    closed_sessions,
    workspace_manifest,
)
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository

if TYPE_CHECKING:
    from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog


class Moved(NamedTuple):
    """What was published after a moment, beside a span read at it."""

    own_days: bool
    """Whether any of the span's own days were written again."""
    later_to: date | None
    """The last session now, where it lies past every one held then; else None."""


def moved(made: Builds, at_us: int, first: date, last: date) -> Moved:
    """What the builds published after a moment, in microseconds, changed for the days from
    `first` to `last`."""
    since = made.published > at_us
    own = since & (made.first <= np.datetime64(last)) & (np.datetime64(first) <= made.last)
    now = made.last.max(initial=np.datetime64(last))
    held = made.last[~since].max(initial=np.datetime64(last))
    return Moved(bool(own.any()), now.astype(date) if now > held else None)


def moved_since(
    workspace: Path, catalog: FeatureCatalog, at_us: int, first: date, last: date
) -> Moved:
    """`moved`, for a judge that read `catalog`'s factors of the workspace's list from `first` to
    `last` at the moment: by the builds of the companies on the list then, on any of those days. A
    build no record shows done, begun by the moment, counts as published then."""
    market = MarketDataRepository(workspace)
    listed = MarketDataRepository(market.database, cutoff_us=at_us).membership_schedule(
        LIST,
        sessions=closed_sessions(first, last, known_us=at_us),
        fallback_listing_ids=tuple(one.listing_id for one in workspace_manifest(market).listings),
    )
    of = catalog.binding.catalog_hash, listed.union
    with market.database.read_transaction(bind_relations=False) as read:
        return moved(builds(read, at_us, of=of), at_us, first, last)


__all__ = ["Moved", "moved", "moved_since"]
