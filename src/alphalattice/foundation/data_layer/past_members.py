"""The companies that have left a named list, and the days before the first use, in `price`.

A named list's filings bring prices the workspace's own do not reach, each under a listing no other
read takes. Once some stand here, market_past.sql says which of them are pieces of which company,
as a strategy's judge takes them.
"""

from __future__ import annotations

import sys
from collections.abc import Collection, Iterator
from datetime import date
from typing import Any, Final

from alphalattice.foundation.data_layer.root import schema_text, statements
from alphalattice.kernel import storage

_NUMBERED: Final = r"\.([A-Z]{2}[A-Z0-9]{9}[0-9]|[0-9-]{20}/.+)$"
"""What `company` adds to a symbol another company has today: the earlier one's number, or the
filing that names it where it has none."""


def older_prices(con: Any) -> bool:
    """Whether a named list has brought prices from before the workspace's own."""
    asked = "SELECT count(*) FROM log.definition_lineage WHERE family = 'filing_price_receipt'"
    return bool(storage.first(con.execute(asked))[0])


def known_until(cutoff_us: int | None) -> str:
    """The moment what the log says of the market is read as known at, for the views to name."""
    moment = sys.maxsize if cutoff_us is None else cutoff_us
    return f"CREATE MACRO known_until() AS CAST({moment} AS BIGINT)"


def past_statements(con: Any) -> Iterator[str]:
    """What takes the place of the market's plain pieces where older prices stand."""
    if older_prices(con):
        yield from statements(schema_text("market_past.sql"))


def older_pieces(con: Any) -> dict[str, list[tuple[list[str], date | None]]]:
    """Each symbol of `price` that older prices stand under, with its older pieces, the newest
    first: the ids the market's readers take for the listing that holds it, and the day from which
    `price` shows a newer piece in its place (none where no newer one has a day)."""
    symbols, listings, ends = storage.first(
        con.execute(
            "SELECT list(symbol), list(held), list(before) FROM (SELECT m.symbol, m.before,"
            " list(DISTINCT a.symbol ORDER BY a.symbol) AS held FROM market_piece m"
            " JOIN market_alias a ON a.listing_id = m.listing_id AND NOT a.shown"
            " WHERE NOT m.own GROUP BY m.symbol, m.listing_id, m.before"
            " ORDER BY m.symbol, m.before DESC NULLS FIRST, held)"
        )
    )
    found: dict[str, list[tuple[list[str], date | None]]] = {}
    for symbol, held, before in zip(symbols or (), listings or (), ends or (), strict=True):
        found.setdefault(symbol, []).append((held, before))
    return found


def bore_before(
    con: Any, asked: Collection[str], *, prices: bool = False
) -> tuple[list[str], list[str]]:
    """The companies `price` calls by one of these symbols, or by one and a number beside it, and of
    each of those the days it bore the symbol alone: a question by it reads only today's bearer.
    A question over `prices` is told of one that has none here, as one whose prices did not pass."""
    told = con.execute(
        "SELECT list(symbol), list(first_day), list(last_day), list(plain) FROM (SELECT symbol,"
        " first_day, last_day, regexp_replace(symbol, $1, '') AS plain FROM company"
        " WHERE plain IN (SELECT unnest($2)) OR symbol IN (SELECT unnest($2)) ORDER BY symbol)",
        [_NUMBERED, [*asked]],
    )
    held, *days, plain = (one or [] for one in storage.first(told))
    said = [
        f"{was} was another company's symbol from {first} to {last}: its rows are {symbol}'s."
        for symbol, first, last, was in zip(held, *days, plain, strict=True)
        if symbol != was and was in asked
    ]
    return held, said + [
        f"No price of {symbol} stands here: `alphalattice data fetch {symbol}` says why."
        for symbol, first in zip(held, days[0], strict=True)
        if prices and first is None
    ]


__all__ = ["bore_before", "known_until", "older_pieces", "older_prices", "past_statements"]
