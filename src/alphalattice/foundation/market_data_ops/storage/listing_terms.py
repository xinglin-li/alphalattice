"""Read and retain the exchange's execution terms beside each listed security."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from io import BytesIO
from pathlib import Path
from typing import Final, NamedTuple
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.domain.errors import WorkspaceSecurityError
from alphalattice.control.workspace_runtime.paths import resolve_confined
from alphalattice.control.workspace_runtime.verified_facts import verified_bytes
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.list_updates import Forms, log_rows, tell, workspace_unit
from alphalattice.foundation.market_data_ops.sources.hkex import read_listing_terms
from alphalattice.kernel import storage
from alphalattice.markets import market_of_names

from . import world_reads
from .listing_ids import world_listing

WORKBOOK_FILE: Final = "data/ListOfSecurities.xlsx"
MAX_WORKBOOK_BYTES: Final = 16_000_000
_READ: Final = "listing_workbook.read"
_FORMS: Final[Forms] = {
    _READ: (
        "A workspace read the workbook it was given; its text is the lot and duty of each counter.",
        {
            "subject": "listing_workbook",
            "required": ["digest", "read_on", "refreshed_session"],
            "text": "required",
            "durable": True,
        },
    ),
}
_READINGS: Final = (
    "SELECT subject_id, attrs, text FROM event JOIN event_text USING (seq)"
    " WHERE workspace_id = ? AND type = 'listing_workbook.read' AND occurred_us <= ?"
    " AND (? IS NULL OR subject_id = ?) ORDER BY occurred_us, seq"
)


class WorkbookRefused(DataError):
    """The supplied file needs the person's attention before it can be used."""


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


def terms_on(rows: tuple[HeldListingTerms, ...] | None, day: date) -> HeldListingTerms | None:
    """The workbook read by the fill, with the first workbook for days before its history."""
    if not rows:
        return None
    return next((row for row in reversed(rows) if row.workbook_on <= day), rows[0])


def workbook_coverage(
    terms: Mapping[str, tuple[HeldListingTerms, ...]], names: Mapping[str, str], day: date
) -> WorkbookCoverage | None:
    """Name the gaps in the terms the Hong Kong list already holds."""
    selected = {name: row for name in names if (row := terms_on(terms.get(name), day)) is not None}
    missing = tuple(
        sorted(
            name
            for listing, name in names.items()
            if listing not in selected or selected[listing].board_lot is None
        )
    )
    if not missing:
        return None
    return WorkbookCoverage(
        max((row.workbook_on for row in selected.values()), default=None), missing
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
    try:
        published, terms = read_listing_terms(BytesIO(body), listings.keys())
    except (BadZipFile, IndexError, KeyError, OSError, ParseError, ValueError) as error:
        raise _invalid_workbook() from error
    cutoff = world_reads.cutoff(observed_at)
    day = published.isoformat()
    read_on = observed_at.astimezone(market_of_names(listings.keys()).zone).date()
    with workspace_unit(workspace) as (log, con, owner):
        held = _workspace_terms(log.read(_READINGS, (owner, cutoff, day, day)), listings)
        if not _matches(held, listings, digest):
            counters = {
                listing: (None, None) if term is None else (term.board_lot, term.stamp_duty)
                for symbol, listing in listings.items()
                for term in (terms.get(symbol),)
            }
            attrs = {
                "digest": digest,
                "read_on": read_on.isoformat(),
                "refreshed_session": (session or read_on).isoformat(),
            }
            tell(
                log,
                con,
                _FORMS,
                owner,
                _READ,
                day,
                attrs,
                occurred_us=cutoff,
                text=json.dumps(counters, separators=(",", ":")),
            )
    return published


def _matches(
    held: Mapping[str, Mapping[date, HeldListingTerms]], listings: Mapping[str, str], digest: str
) -> bool:
    return all(
        any(row.workbook_digest == digest for row in held.get(name, {}).values())
        for name in listings
    )


def _workspace_terms(
    readings: Sequence[Sequence[str]], listings: Mapping[str, str]
) -> dict[str, dict[date, HeldListingTerms]]:
    """Own each reading by the workspace that supplied it, using the last of each printed day."""
    names = {listing: name for name, listing in listings.items()}
    found: dict[str, dict[date, HeldListingTerms]] = {}
    for day, attrs, text in readings:
        published = date.fromisoformat(day)
        record, counters = json.loads(attrs), json.loads(text)
        last = (
            date.fromisoformat(record["read_on"]),
            published,
            record["digest"],
            date.fromisoformat(record["refreshed_session"]),
        )
        for listing in names.keys() & counters.keys():
            lot, duty = counters[listing]
            found.setdefault(names[listing], {})[published] = HeldListingTerms(lot, duty, *last)
    return found


def listing_terms_history(
    listings: Mapping[str, str], cutoff_us: int, *, workspace: str | None
) -> dict[str, tuple[HeldListingTerms, ...]]:
    """The workspace's own terms and the shared official history, in effective order."""
    official = _official_terms(listings, cutoff_us)
    if workspace is None:
        return official
    own = _workspace_terms(log_rows(_READINGS, (workspace, cutoff_us, None, None)), listings)
    combined = {name: {row.workbook_on: row for row in rows} for name, rows in official.items()}
    for name, days in own.items():
        combined.setdefault(name, {}).update(days)
    return {name: tuple(days[day] for day in sorted(days)) for name, days in combined.items()}


def _official_terms(
    listings: Mapping[str, str], cutoff_us: int
) -> dict[str, tuple[HeldListingTerms, ...]]:
    """The terms admitted to the shared catalog before workspaces supplied their own files."""
    # The build that wrote supplied workbooks into the shared catalog was never released.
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
    read = _workspace_workbook(folder) if listings else None
    if read is None:
        return None
    body, digest = read
    return keep_hkex_terms(workspace, body, digest, listings, observed_at, session=session)


def workspace_hkex_terms_pending(
    folder: Path, workspace: str, listings: Mapping[str, str], *, observed_at: datetime
) -> bool:
    """Whether the held inputs still owe the workspace's supplied workbook."""
    read = _workspace_workbook(folder) if listings else None
    if read is None:
        return False
    _, digest = read
    held = _workspace_terms(
        log_rows(_READINGS, (workspace, world_reads.cutoff(observed_at), None, None)), listings
    )
    return not _matches(held, listings, digest)


def _invalid_workbook() -> WorkbookRefused:
    return WorkbookRefused(
        f"{WORKBOOK_FILE}: Replace it with a valid HKEX List of Securities workbook with one row"
        " per HKD counter.",
        code="data.listing_workbook_invalid",
    )


def _workspace_workbook(folder: Path) -> tuple[bytes, str] | None:
    try:
        path = resolve_confined(folder, WORKBOOK_FILE)
        if path.stat().st_size > MAX_WORKBOOK_BYTES:
            raise _invalid_workbook()
        body, digest = verified_bytes(path)
    except FileNotFoundError:
        return None
    except OSError as error:
        raise WorkbookRefused(
            f"{WORKBOOK_FILE}: Close the workbook in Excel or any other program and retry.",
            code="data.listing_workbook_unreadable",
        ) from error
    except (ValueError, WorkspaceSecurityError) as error:
        raise _invalid_workbook() from error
    if len(body) > MAX_WORKBOOK_BYTES:
        raise _invalid_workbook()
    return body, digest
