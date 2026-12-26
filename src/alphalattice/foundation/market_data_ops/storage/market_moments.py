"""What the machine's market history held at several moments, read in one statement each for
prices, corporate actions and symbols."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import numpy as np

from alphalattice.foundation.market_data_ops.sources.contracts import CorporateActionEvent

from . import market_snapshots, world_reads

if TYPE_CHECKING:
    from numpy.typing import NDArray


@dataclass(frozen=True, slots=True, eq=False)
class MarketAt:
    """The market of the listings asked for, as held at one moment."""

    symbols: Mapping[str, str]
    sessions: NDArray[np.datetime64]
    """Each price's session."""
    columns: NDArray[np.intp]
    """Each price's listing, by its place among those asked for."""
    prices: NDArray[np.float64]
    """The closes, or the opens where those were asked for."""
    actions: Mapping[str, Sequence[CorporateActionEvent]]
    """Each listing's active actions under its provider; a listing with no provider is absent."""


def markets_at(
    database: Path,
    moments: Sequence[int],
    listings: Sequence[str],
    start: date,
    end: date,
    *,
    price: Literal["close", "open"] = "close",
) -> tuple[MarketAt, ...] | None:
    """The market at each of `moments`, in microseconds and at most `world_reads.MOMENTS` of
    them, with the closes, or opens, and actions of these sessions; None where the history is
    not open."""
    with world_reads.reading(database) as world:
        if world is None:
            return None
        held = world_reads.at_moments(moments, listings)
        symbols: list[dict[str, str]] = [{} for _ in moments]
        for listing, symbol, seen in _rows(
            world, f"SELECT listing_id, symbol, seen FROM {held['symbols']}", []
        ):
            for place in _places(seen, moments):
                symbols[place][listing] = symbol
        bars = world.sql(
            f"SELECT listing_id, session_date, {price} AS price, seen FROM {held['bars']}"
            " WHERE session_date BETWEEN ? AND ?",
            params=[start, end],
        ).to_arrow_table()
        actions: list[dict[str, list[CorporateActionEvent]]] = [{} for _ in moments]
        for listing, provider, seen, *values in _rows(world, _actions(held), [start, end]):
            event = None if values[0] is None else CorporateActionEvent(listing, provider, *values)
            for place in _places(seen, moments):
                events = actions[place].setdefault(listing, [])
                if event is not None:
                    events.append(event)
    names = bars.column("listing_id").to_numpy(zero_copy_only=False)
    columns = np.searchsorted(np.asarray(listings, dtype=object), names)
    sessions = bars.column("session_date").to_numpy().astype("datetime64[D]")
    prices, marks = bars.column("price").to_numpy(), bars.column("seen").to_numpy()
    shown = [(marks >> place) & 1 == 1 for place in range(len(moments))]
    return tuple(
        MarketAt(symbols[place], sessions[own], columns[own], prices[own], actions[place])
        for place, own in enumerate(shown)
    )


def _actions(held: Mapping[str, str]) -> str:
    """Each listing's actions under the provider its latest mapping named at each moment, and a
    row without one where a moment has none, so a mapped listing is always told."""
    return (
        f"WITH mapped AS (SELECT m.*, places.place FROM {held['mappings']} m"
        f" JOIN (SELECT unnest(range({world_reads.MOMENTS})) AS place) places"
        " ON (m.seen >> places.place) & 1 = 1),"
        " selected AS (SELECT listing_id, place,"
        " arg_max(provider, coalesce(effective_from, DATE '0001-01-01')) AS provider"
        " FROM mapped GROUP BY listing_id, place)"
        " SELECT s.listing_id, s.provider, CAST(sum(1::BIGINT << s.place) AS BIGINT),"
        " a.effective_date, a.action_kind, a.new_shares_per_old_share, a.cash_amount,"
        " a.provisional, a.provenance"
        f" FROM selected s LEFT JOIN (SELECT * FROM {held['actions']}"
        " WHERE effective_date BETWEEN ? AND ?) a ON a.listing_id = s.listing_id"
        " AND a.provider = s.provider AND (a.seen >> s.place) & 1 = 1"
        " GROUP BY ALL ORDER BY s.listing_id, a.effective_date, a.action_kind"
    )


def _rows(world: Any, query: str, params: Sequence[object]) -> list[tuple[Any, ...]]:
    with market_snapshots.records(world, query, params, lambda row: row) as rows:
        return list(rows)


def _places(seen: int, moments: Sequence[int]) -> list[int]:
    """The moments, by their place, a row's mark says it was held at."""
    return [place for place in range(len(moments)) if seen >> place & 1]


__all__ = ["MarketAt", "markets_at"]
