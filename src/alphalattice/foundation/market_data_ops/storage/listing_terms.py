"""Read and retain the exchange's execution terms beside each listed security."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import date, datetime, timedelta
from io import BytesIO
from typing import BinaryIO, Final, NamedTuple
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

import pyarrow as pa

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.log import define_in
from alphalattice.foundation.data_layer.store import stage
from alphalattice.foundation.market_data_ops.sources.hkex import (
    fetch_listing_workbook,
    read_listing_terms,
)
from alphalattice.kernel import storage
from alphalattice.kernel.egress import EgressTransportError
from alphalattice.kernel.identity import blake3_digest
from alphalattice.markets import Market, market_of_names

from . import world_reads
from .listing_ids import world_listing

TABLE: Final = "listing_terms"
SOURCE: Final = "HKEX"
MAX_AGE: Final = timedelta(days=30)
_SCHEMA: Final = pa.schema(
    [
        ("listing_id", pa.string()),
        ("workbook_on", pa.date32()),
        ("workbook_digest", pa.string()),
        ("refreshed_session", pa.date32()),
        ("board_lot", pa.int32()),
        ("stamp_duty", pa.bool_()),
        ("read_on", pa.date32()),
        ("observed_at", pa.timestamp("us", tz="UTC")),
    ]
)


class HeldListingTerms(NamedTuple):
    """The lot, duty eligibility and local date of the exchange's recorded reading."""

    board_lot: int
    stamp_duty: bool
    read_on: date
    workbook_on: date
    workbook_digest: str
    refreshed_session: date


def keep_hkex_terms(
    workspace: str,
    workbook: BinaryIO,
    listings: Mapping[str, str],
    observed_at: datetime,
    *,
    session: date | None = None,
) -> date:
    """Record one snapshot for the selected symbol-to-listing bindings."""
    body = workbook.read()
    digest = blake3_digest(body)
    published, terms = read_listing_terms(BytesIO(body), listings.keys())
    port = history.store()
    if port is None:
        raise DataError("The market catalog is unavailable.", code="data_layer.history_unavailable")
    read_on = observed_at.astimezone(market_of_names(listings.keys()).zone).date()
    rows = pa.Table.from_pylist(
        [
            {
                "listing_id": world_listing(listings[symbol]),
                "workbook_on": published,
                "workbook_digest": digest,
                "refreshed_session": session or read_on,
                "board_lot": term.board_lot,
                "stamp_duty": term.stamp_duty,
                "read_on": read_on,
                "observed_at": observed_at,
            }
            for symbol, term in terms.items()
        ],
        schema=_SCHEMA,
    )
    with port.log.unit() as con:
        provider = define_in(
            port.log, con, "provider", SOURCE, "HKEX List of Securities", workspace=workspace
        )
    with stage(port.root, TABLE, provider, rows) as staged:
        port.commit(staged)
    return published


def listing_terms_history(
    listings: Mapping[str, str], cutoff_us: int
) -> dict[str, tuple[HeldListingTerms, ...]]:
    """The held workbook sequence, in effective order, for each named listing."""
    market_ids = {world_listing(listing): symbol for symbol, listing in listings.items()}
    port = history.store()
    if port is None:
        raise DataError("The market catalog is unavailable.", code="data_layer.history_unavailable")
    with storage.cursor(port.lake) as cursor:
        rows = cursor.sql(
            "SELECT CAST(listing_id AS VARCHAR) AS listing,"
            " list(board_lot ORDER BY workbook_on), list(stamp_duty ORDER BY workbook_on),"
            " list(read_on ORDER BY workbook_on), list(workbook_on ORDER BY workbook_on),"
            " list(workbook_digest ORDER BY workbook_on),"
            " list(refreshed_session ORDER BY workbook_on)"
            " FROM listing_terms_asof(?) WHERE listing_id IN (SELECT unnest(?::UUID[]))"
            " GROUP BY listing_id",
            params=[cutoff_us, list(market_ids)],
        ).to_arrow_table()
    keys, *histories = (column.to_numpy(zero_copy_only=False) for column in rows.columns)
    return {
        market_ids[listing]: tuple(map(HeldListingTerms, *(column.tolist() for column in terms)))
        for listing, *terms in zip(keys, *histories, strict=True)
    }


def _require_complete(listings: Mapping[str, str], held: Mapping[str, object]) -> None:
    if missing := sorted(listings.keys() - held.keys()):
        raise DataError(
            f"No board lot is held for {', '.join(missing)}.",
            code="strategy_judge.listing_terms_missing",
        )


def held_listing_terms(
    listings: Mapping[str, str], cutoff_us: int, *, on: date | None = None
) -> dict[str, HeldListingTerms]:
    """The recorded terms effective on a day, or the latest terms without a day."""
    history = listing_terms_history(listings, cutoff_us)
    _require_complete(listings, history)
    return {
        name: next((row for row in reversed(rows) if on is None or row.workbook_on <= on), rows[0])
        for name, rows in history.items()
    }


def fresh_listing_terms(
    listings: Mapping[str, str], cutoff_us: int, *, today: date
) -> dict[str, tuple[HeldListingTerms, ...]]:
    """The held book may size orders only from a workbook read within the allowed age."""
    held = listing_terms_history(listings, cutoff_us)
    _require_complete(listings, held)
    oldest = min(rows[-1].read_on for rows in held.values())
    if today - oldest > MAX_AGE:
        raise DataError(
            f"The exchange's last workbook was read on {oldest}.",
            code="strategy_judge.listing_terms_stale",
        )
    return held


def refresh_listing_terms(
    workspace: str,
    venue: Market,
    listings: Mapping[str, str],
    *,
    session: date,
    observed_at: datetime,
    read: Callable[[str], bytes] = fetch_listing_workbook,
) -> date | None:
    """One workbook for a list refresh; return the retained read's day only on fallback."""
    if venue.listing_terms is None:
        return None
    port = history.store()
    if port is None:
        raise DataError("The market catalog is unavailable.", code="data_layer.history_unavailable")
    history_rows = listing_terms_history(listings, world_reads.cutoff(observed_at))
    latest = {name: rows[-1] for name, rows in history_rows.items()}
    if listings.keys() == latest.keys() and all(
        row.refreshed_session == session for row in latest.values()
    ):
        return None
    try:
        workbook = read(venue.listing_terms)
        keep_hkex_terms(workspace, BytesIO(workbook), listings, observed_at, session=session)
    except (BadZipFile, EgressTransportError, KeyError, OSError, ParseError, ValueError) as error:
        _require_complete(listings, latest)
        reused = min(row.read_on for row in latest.values())
        if observed_at.astimezone(venue.zone).date() - reused > MAX_AGE:
            raise DataError(
                f"The exchange's last workbook was read on {reused}.",
                code="strategy_judge.listing_terms_stale",
            ) from error
        return reused
    return None
