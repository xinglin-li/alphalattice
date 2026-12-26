"""The dated source records of a named fund filing proxy."""

from __future__ import annotations

import json
from collections.abc import Mapping
from csv import DictReader
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from importlib import resources
from pathlib import Path
from typing import Final
from zoneinfo import ZoneInfo

from alphalattice.foundation.market_data_ops.sources.membership import membership_effective_session

_FILING_ZONE = ZoneInfo("America/New_York")
FILING_LIST_FUNDS = {
    "NASDAQ-100": "Invesco QQQ",
    "S&P 100": "iShares S&P 100 ETF (OEF)",
    "S&P 500": "Vanguard 500 Index Fund",
}
NASDAQ_100_LIST: Final = "NASDAQ-100"
_SHIPPED: Final = {NASDAQ_100_LIST: "nasdaq-100-filings.json"}
_FILED = ("form", "filing_url", "observed_date", "public_date")
"""What each row of an export says of its whole filing."""


@dataclass(frozen=True)
class FilingMember:
    """A filed position as its source row says it. It names no listing: its ticker is often worked
    out from the issuer's name, so only its filed value beside a price can prove which it is."""

    source_key: str
    source: Mapping[str, str]


@dataclass(frozen=True)
class FundFiling:
    """One filing as supplied to the named-list admission, and every position it is to hold."""

    accession: str
    form: str
    filing_url: str
    report_day: date
    public_day: date
    accepted_at: datetime | None
    expected_positions: tuple[str, ...]
    members: tuple[FilingMember, ...]


def read_fund_filing_csv(
    list_name: str, source: Path, counts: Mapping[str, int]
) -> tuple[FundFiling, ...]:
    """Read one explicitly named proxy from a local fund holdings export. The number of positions
    each filing holds (`counts`, by accession) comes from its source report, never from the export,
    so a file cut short is refused."""
    if list_name not in FILING_LIST_FUNDS:
        raise ValueError(f"Unknown fund filing list {list_name!r}.")
    filed: dict[str, list[dict[str, str]]] = {}
    with source.open(encoding="utf-8-sig", newline="") as stream:
        rows = DictReader(stream, strict=True)
        required = {"list", "accession", *_FILED}
        if not required.issubset(rows.fieldnames or ()):
            raise ValueError(f"Fund filing export {source} is missing required columns.")
        for row in rows:
            if row["list"] != list_name:
                continue
            if None in row or any(value is None for value in row.values()):
                raise ValueError(
                    f"Fund filing export {source}, line {rows.line_num}, is incomplete."
                )
            if not row["accession"]:
                raise ValueError(
                    f"Fund filing export {source}, line {rows.line_num}, has no accession."
                )
            filed.setdefault(row["accession"], []).append(row)
    if not filed:
        raise ValueError(f"Fund filing export {source} has no positions for {list_name}.")
    filings = []
    for accession, positions in filed.items():
        form, url, observed, public = said = tuple(positions[0][key] for key in _FILED)
        if not all(said) or any(tuple(row[key] for key in _FILED) != said for row in positions):
            raise ValueError(
                f"Fund filing {accession} has incomplete or inconsistent filing details."
            )
        if not (held := counts.get(accession)):
            raise ValueError(f"Fund filing {accession} has no count of positions from its report.")
        filings.append(
            FundFiling(
                accession,
                form,
                url,
                date.fromisoformat(observed),
                date.fromisoformat(public),
                None,
                tuple(str(number) for number in range(1, held + 1)),
                tuple(FilingMember(str(number), row) for number, row in enumerate(positions, 1)),
            )
        )
    return tuple(sorted(filings, key=lambda filing: (filing.public_day, filing.accession)))


def shipped_fund_filings(list_name: str) -> tuple[FundFiling, ...]:
    """The filings of a list that come with the product, the earliest first."""
    text = resources.files(__package__).joinpath(_SHIPPED[list_name]).read_text(encoding="utf-8")
    shipped = json.loads(text)
    columns = shipped["columns"]
    return tuple(
        FundFiling(
            filing["accession"],
            filing["form"],
            filing["filing_url"],
            date.fromisoformat(filing["report_day"]),
            date.fromisoformat(filing["public_day"]),
            None,
            tuple(str(number) for number in range(1, filing["positions"] + 1)),
            tuple(
                FilingMember(str(number), dict(zip(columns, row, strict=True)))
                for number, row in enumerate(filing["members"], 1)
            ),
        )
        for filing in shipped["filings"]
    )


def filing_membership_clock(
    public_day: date, accepted_at: datetime | None
) -> tuple[datetime, date]:
    """A verified acceptance can reach that close; a date alone is known after it."""
    if accepted_at is None:
        accepted_at = datetime.combine(public_day, time.max, _FILING_ZONE)
    elif accepted_at.utcoffset() is None:
        raise ValueError("universe_membership.timestamp_timezone_required")
    elif accepted_at.astimezone(_FILING_ZONE).date() != public_day:
        raise ValueError(f"Filing acceptance {accepted_at.isoformat()} is outside {public_day}.")
    known = accepted_at.astimezone(UTC)
    return known, membership_effective_session(
        observed_at=known, decided_at=known, not_before=public_day
    )
