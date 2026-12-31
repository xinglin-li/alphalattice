"""The SEC's numbers of one company: the one it files under, and those it filed under before.

A company that moves to another state or under a new parent files under a new number from that day,
and its earlier years stay under the old one. The SEC links the two nowhere but in the filings
themselves, so the links are read from those before a release and shipped, each with its day and its
notice (scripts/release/check_issuer_successions.py). What a company is called, its figures and its
filings are all looked for under these numbers.
"""

from __future__ import annotations

import json
from datetime import date
from itertools import takewhile
from pathlib import Path
from typing import Final, TypedDict


class Succession(TypedDict):
    """One company's taking over of another's reports."""

    cik: str
    before: str
    since: str
    """The day of the notice."""
    notice: str
    """The notice's accession number."""


_TABLE: Final = Path(__file__).with_name("issuer-successions.json")
SUCCESSIONS: Final[tuple[Succession, ...]] = tuple(
    json.loads(_TABLE.read_text(encoding="utf-8"))["successions"]
)
_BEFORE: Final = {one["cik"]: one["before"] for one in SUCCESSIONS}
_AFTER: Final = {one["before"]: one["cik"] for one in SUCCESSIONS}


def numbers(cik: str) -> list[str]:
    """The company's numbers, `cik` first and the oldest last, each in ten digits."""
    return _along(_BEFORE, f"{cik:0>10}")


def since(cik: str) -> list[str]:
    """`cik` and each number the company has filed under after it, the present one last."""
    return _along(_AFTER, cik)


def numbers_since(cik: str, first: date) -> tuple[str, ...]:
    """The numbers the company of `cik` has filed under on or after `first`, its present one
    first."""
    present, *earlier = numbers(since(f"{cik:0>10}")[-1])
    return (present, *takewhile(lambda one: taken_over(one) >= first, earlier))


def taken_over(cik: str) -> date:
    """The day another number took over from `cik`, an earlier one of a company. What it files from
    then on is a part of the company's, as Southwest Gas under its holding, and not the whole's."""
    return date.fromisoformat(next(one["since"] for one in SUCCESSIONS if one["before"] == cik))


def _along(links: dict[str, str], cik: str) -> list[str]:
    found = [cik]
    while (linked := links.get(found[-1])) is not None:
        found.append(linked)
    return found


__all__ = ["SUCCESSIONS", "Succession", "numbers", "numbers_since", "since", "taken_over"]
