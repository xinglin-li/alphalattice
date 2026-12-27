"""What a workspace's prices were at an earlier moment, and whether they have moved on since."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import NamedTuple

from alphalattice.foundation.feature_engine.runtime.past_rows import Builds, builds
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository


class PricesThen(NamedTuple):
    """The prices a workspace had published by a moment, beside those it has now."""

    through: date | None
    """The last session of theirs; None where it had published none."""
    now_through: date | None
    moved: bool
    """Whether any were published since, a correction of earlier sessions included."""


def then_and_now(made: Builds, at_us: int) -> PricesThen:
    """The prices published by a moment, in microseconds, beside every one `made`."""
    held = made.published <= at_us
    last = (made.last[held], made.last)
    then, now = (days.max().astype(date) if days.size else None for days in last)
    return PricesThen(then, now, not held.all())


def prices_then(workspace: Path, at_us: int) -> PricesThen:
    """What the workspace's prices were at a moment, in microseconds, and whether they moved on. A
    build no record shows done, begun by then, counts as published then."""
    with MarketDataRepository(workspace).database.read_transaction(bind_relations=False) as read:
        return then_and_now(builds(read, at_us), at_us)


__all__ = ["PricesThen", "prices_then", "then_and_now"]
