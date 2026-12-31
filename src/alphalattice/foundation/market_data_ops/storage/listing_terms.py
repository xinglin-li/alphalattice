"""Read and retain the exchange's execution terms beside each listed security."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from io import BytesIO
from pathlib import Path
from typing import Final, NamedTuple
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

import pyarrow as pa

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.workspace_runtime.paths import resolve_confined
from alphalattice.control.workspace_runtime.verified_facts import verified_bytes
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.log import define_in
from alphalattice.foundation.data_layer.store import stage
from alphalattice.foundation.market_data_ops.sources.hkex import read_listing_terms
from alphalattice.kernel import storage
from alphalattice.markets import market_of_names

from . import world_reads
from .listing_ids import world_listing

TABLE: Final = "listing_terms"
SOURCE: Final = "HKEX"
WORKBOOK_FILE: Final = "data/ListOfSecurities.xlsx"
MAX_WORKBOOK_BYTES: Final = 16_000_000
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

    board_lot: int | None
    stamp_duty: bool | None
    read_on: date
    workbook_on: date
    workbook_digest: str
    refreshed_session: date


@dataclass(frozen=True, slots=True)
class WorkbookCoverage:
    """The workbook day and the names whose board lots are unavailable."""

    published: date | None
    missing: tuple[str, ...]


def workbook_coverage(
    terms: Mapping[str, tuple[HeldListingTerms, ...]], names: Mapping[str, str]
) -> WorkbookCoverage | None:
    """Name the gaps in the terms the Hong Kong list already holds."""
    latest = {listing: rows[-1] for listing, rows in terms.items() if rows}
    missing = tuple(
        sorted(
            name
            for listing, name in names.items()
            if listing not in latest or latest[listing].board_lot is None
        )
    )
    if not missing:
        return None
    return WorkbookCoverage(
        max((row.workbook_on for row in latest.values()), default=None), missing
    )


def keep_hkex_terms(
    workspace: str,
    body: bytes,
    digest: str,
    listings: Mapping[str, str],
    observed_at: datetime,
    *,
    session: date | None = None,
) -> date:
    """Record one snapshot for the selected symbol-to-listing bindings."""
    published, terms = read_listing_terms(BytesIO(body), listings.keys())
    held = listing_terms_history(listings, world_reads.cutoff(observed_at))
    if all(rows and rows[-1].workbook_digest == digest for rows in held.values()) and (
        held.keys() == listings.keys()
    ):
        return published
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
                "board_lot": None if term is None else term.board_lot,
                "stamp_duty": None if term is None else term.stamp_duty,
                "read_on": read_on,
                "observed_at": observed_at,
            }
            for symbol in listings
            for term in (terms.get(symbol),)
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
            " list(coalesce(board_lot, 0) ORDER BY workbook_on),"
            " list(stamp_duty ORDER BY workbook_on),"
            " list(read_on ORDER BY workbook_on), list(workbook_on ORDER BY workbook_on),"
            " list(workbook_digest ORDER BY workbook_on),"
            " list(refreshed_session ORDER BY workbook_on)"
            " FROM listing_terms_asof(?) WHERE listing_id IN (SELECT unnest(?::UUID[]))"
            " GROUP BY listing_id",
            params=[cutoff_us, list(market_ids)],
        ).to_arrow_table()
    keys, *histories = (column.to_numpy(zero_copy_only=False) for column in rows.columns)
    # A regular lot is positive. A zero sentinel keeps the Arrow integer column whole.
    return {
        market_ids[listing]: tuple(
            HeldListingTerms(lot or None, *rest)
            for lot, *rest in zip(*(column.tolist() for column in terms), strict=True)
        )
        for listing, *terms in zip(keys, *histories, strict=True)
    }


def keep_workspace_hkex_terms(
    folder: Path,
    workspace: str,
    listings: Mapping[str, str],
    *,
    session: date,
    observed_at: datetime,
) -> date | None:
    """Read the person's optional workbook from the workspace's data folder."""
    if not listings:
        return None
    path = resolve_confined(folder, WORKBOOK_FILE)
    try:
        if path.stat().st_size > MAX_WORKBOOK_BYTES:
            raise ValueError("The HKEX workbook is too large to read.")
        body, digest = verified_bytes(path)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        raise ValueError(f"{WORKBOOK_FILE}: {error}") from error
    if len(body) > MAX_WORKBOOK_BYTES:
        raise ValueError(f"{WORKBOOK_FILE}: The HKEX workbook is too large to read.")
    try:
        return keep_hkex_terms(workspace, body, digest, listings, observed_at, session=session)
    except (BadZipFile, KeyError, OSError, ParseError, ValueError) as error:
        raise ValueError(f"{WORKBOOK_FILE}: {error}") from error
