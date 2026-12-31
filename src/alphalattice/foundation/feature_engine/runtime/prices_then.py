"""Whether the prices somebody read at a moment have moved since: those of the companies on the list
over the days they read, and of no other."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import numpy as np

from alphalattice.control.task_control.file_list import read_list
from alphalattice.foundation.data_layer.list_updates import published_hours
from alphalattice.foundation.feature_engine.catalog.layer import FeatureCatalogLayer
from alphalattice.foundation.feature_engine.runtime.past_rows import Builds, builds
from alphalattice.foundation.feature_engine.runtime.strategy_days import (
    LIST,
    closed_sessions,
    named_list,
    workspace_manifest,
)
from alphalattice.foundation.market_data_ops.storage import world_reads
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
    workspace: Path,
    catalog: FeatureCatalog,
    at_us: int,
    first: date,
    last: date,
    *,
    universe: str = LIST,
) -> Moved:
    """`moved`, for a judge that read `catalog`'s factors of the list `universe` from `first` to
    `last` at the moment: by the builds of the companies on the list then, on any of those days. A
    build no record shows done, begun by the moment, counts as published then."""
    market = MarketDataRepository(workspace)
    named = read_list(universe)
    venue = None if named is None else named.venue
    sessions = closed_sessions(first, last, known_us=at_us, of=venue)
    if named is not None:
        listings = named_list(workspace, named, sessions, now_us=at_us, lived={}).union
    else:
        manifest = workspace_manifest(market)
        listings = (
            MarketDataRepository(market.database, cutoff_us=at_us)
            .membership_schedule(
                LIST,
                sessions=sessions,
                fallback_listing_ids=tuple(one.listing_id for one in manifest.listings),
            )
            .union
        )
    of = FeatureCatalogLayer.over(catalog).part_hashes, listings
    made = builds(
        market.database.path,
        at_us,
        published=published_hours(workspace),
        panels=world_reads.panels(market.path).begun_hours(),
        of=of,
    )
    return moved(made, at_us, first, last)


__all__ = ["Moved", "moved", "moved_since"]
