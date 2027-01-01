"""One company's reports and figures, brought from the SEC's two public files of it.

The caller gives the official transport, whose pace and budget are its own; nothing here opens a
connection. What is brought stands whole or not at all by its parts: the company's names, then the
reports the SEC lists, then what they say, each one snapshot, so a stop between them is finished by
the next call and a second call adds nothing.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any, Final, Protocol

from alphalattice.evidence.alternative_evidence.sources.figure_points import Point
from alphalattice.evidence.alternative_evidence.sources.issuer_numbers import numbers, taken_over
from alphalattice.evidence.alternative_evidence.sources.reported_figures import (
    Notice,
    figures,
    lacking,
    notices,
)
from alphalattice.evidence.alternative_evidence.sources.sec_edgar import SecOfficialResponse
from alphalattice.evidence.alternative_evidence.storage.company_figures import (
    admit_figures,
    known_reports,
    numbers_read,
)
from alphalattice.evidence.alternative_evidence.storage.filing_notices import (
    Name,
    admit_notices,
    bind_issuers,
    own_reports,
)

_DATA: Final = "https://data.sec.gov"
_WITH_FIGURES: Final = ("10-K", "10-Q", "20-F", "40-F")
"""The reports the SEC's file of figures is made from, and each one's amendments."""
_LATE: Final = timedelta(days=7)
LIST_BYTES: Final = 5_000_000
"""The most read of one page of a company's list of filings."""
FIGURES_BYTES: Final = 32_000_000
"""The most read of a company's figures; a large bank's file is about 8 MB."""


class OfficialTransport(Protocol):
    """The SEC client's bounded read, at its own pace and within its own budget."""

    def get(self, url: str, *, maximum_bytes: int) -> SecOfficialResponse:
        """Read one official address, at most `maximum_bytes` of it."""
        ...


@dataclass(frozen=True)
class Brought:
    """What one company's two files brought."""

    issuer_id: str
    reports: int
    """The reports new to this store."""
    figures: int
    """The figures new to this store, a restated one counted as one."""
    lacking: tuple[str, ...]
    """The rule's figures this company has never reported."""
    without_an_hour: int
    """The figures left out, since no list names their report's hour."""


def bring(
    port: Any,
    transport: OfficialTransport,
    points: Callable[[bytes], list[Point]],
    listings: Mapping[str, date | None],
    cik: str,
) -> Brought:
    """Bring the company of `listings`, each from its first day, that files under `cik`, with what
    it filed under its earlier numbers. `points` reads the file of figures, which is large and
    never opened in this process."""
    listed: list[Notice] = []
    said: list[Point] = []
    bound: dict[Name, date] = {}
    read_at = datetime.min.replace(tzinfo=UTC)
    present, *earlier = numbers(cik)
    for number in (present, *earlier):
        address = f"{_DATA}/api/xbrl/companyfacts/CIK{number:0>10}.json"
        own = points(transport.get(address, maximum_bytes=FIGURES_BYTES).content)
        filed, at = _filed(transport, number, {point.accession for point in own})
        bound["cik", number.lstrip("0")] = min(notice.accepted_at for notice in filed).date()
        read_at = max(read_at, at)
        if number in earlier:
            ended = taken_over(number)
            later = {one.accession for one in filed if one.accepted_at.date() >= ended}
            filed = [one for one in filed if one.accession not in later]
            own = [point for point in own if point.accession not in later]
        listed, said = listed + filed, said + own
    names = _shares(listings, min(bound.values())) | bound
    (issuer,) = bind_issuers(port, [names], fetched_at=read_at)
    reports = admit_notices(port, {issuer: listed}, fetched_at=read_at)
    read = figures(said, listed)
    admitted = admit_figures(port, issuer, read, fetched_at=read_at)
    return Brought(
        issuer, reports.rows, admitted.rows, tuple(lacking(read.rows)), read.without_an_hour
    )


def keep_up(
    port: Any,
    transport: OfficialTransport,
    points: Callable[[bytes], list[Point]],
    listings: Mapping[str, date | None],
    cik: str,
) -> Brought:
    """Bring what the company that files under `cik` has filed since it was last read, from its
    list of filings alone; whole as `bring` does where no figure of it is held, as a stop before
    its figures leaves it, where one of its earlier numbers was never read, or where a report of
    the last days has none yet. The SEC's file of
    figures may come some time after the report, so one is looked for again until `_LATE` has
    passed. A share new to the list is bound whether anything was filed or not."""
    held = known_reports(port, cik)
    if not any(held.values()) or not numbers_read(port, numbers(cik)):
        return bring(port, transport, points, listings, cik)
    first, at = _read(transport, f"CIK{cik:0>10}.json")
    listed = notices(first["filings"]["recent"])
    if any(
        one.form.startswith(_WITH_FIGURES)
        and not held.get(one.accession)
        and at - one.public_at < _LATE
        for one in listed
    ):
        return bring(port, transport, points, listings, cik)
    since = min(one.accepted_at for one in listed).date()
    names = _shares(listings, since) | {("cik", cik.lstrip("0")): since}
    (issuer,) = bind_issuers(port, [names], fetched_at=at)
    new = own_reports(port, [one for one in listed if one.accession not in held])
    return Brought(issuer, admit_notices(port, {issuer: new}, fetched_at=at).rows, 0, (), 0)


def _shares(listings: Mapping[str, date | None], filed: date) -> dict[Name, date]:
    """A company's shares, each from its first day, or from the first day it `filed` where none of
    its prices are held."""
    return {("listing", one): since or filed for one, since in listings.items()}


def bind_shares(port: Any, shares: Mapping[str, date], cik: str, *, at: datetime) -> bool:
    """Bind shares new to a list, each from its first day, to the company that files under `cik`,
    from what is held of it and with nothing asked; whether anything is held."""
    if not known_reports(port, cik):
        return False
    names: dict[Name, date] = {("listing", one): since for one, since in shares.items()}
    names["cik", cik.lstrip("0")] = date.max  # bound already, from its own earlier day
    bind_issuers(port, [names], fetched_at=at)
    return True


def _filed(
    transport: OfficialTransport, cik: str, needed: set[str]
) -> tuple[list[Notice], datetime]:
    """The filings the SEC lists under a number: its first page, then older pages, newest first,
    while a report in `needed` is on none read yet."""
    first, at = _read(transport, f"CIK{cik:0>10}.json")
    filed = notices(first["filings"]["recent"])
    for page in first["filings"].get("files", ()):
        if needed <= {notice.accession for notice in filed}:
            break
        older, at = _read(transport, page["name"])
        filed += notices(older)
    return filed, at


def _read(transport: OfficialTransport, page: str) -> tuple[Any, datetime]:
    """One page of a company's list, and when it was read."""
    response = transport.get(f"{_DATA}/submissions/{page}", maximum_bytes=LIST_BYTES)
    return json.loads(response.content), response.retrieved_at
