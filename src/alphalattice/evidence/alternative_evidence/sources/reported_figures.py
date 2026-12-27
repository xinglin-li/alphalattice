"""A company's reported figures and its filings, read from the SEC's two public files of it.

One file lists every filing with the moment the SEC accepted it and the day it is dated; the other
holds what the company's quarterly and annual reports said under each tag. A figure is public when
its report was, so each is joined to that moment by the report's accession number. Pure reading:
nothing here asks the network, keeps a row or knows a share's symbol. What a report says is read
out of the second file in a guarded child (`figure_points`).
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Final, NamedTuple
from zoneinfo import ZoneInfo

from .figure_points import Point, day

RULE: Final[dict[str, Any]] = json.loads(
    Path(__file__).with_name("reported-figures.json").read_text(encoding="utf-8")
)
"""The registered rule: the twenty figures, each with its tags in the order they are read."""
_NEW_YORK: Final = ZoneInfo("America/New_York")
_SHOWN_FROM: Final = time(6)
_YEAR: Final = range(340, 381)
_THREE_QUARTERS: Final = range(245, 291)
"""The days of a year's first three quarters: 36 weeks for a company whose last one has 16 or 17."""


class Notice(NamedTuple):
    """One filing as the SEC lists it."""

    accession: str
    form: str
    items: str
    period_end: date | None
    accepted_at: datetime
    filed_on: date
    """The day it is dated, which is the SEC's next working day for most of what it accepts from
    17:30 on."""

    @property
    def public_at(self) -> datetime:
        """The moment it was public: its acceptance, or 06:00 in New York, when the SEC shows a
        day's first filings, on the day it is dated where that is a later one."""
        if self.filed_on <= self.accepted_at.astimezone(_NEW_YORK).date():
            return self.accepted_at
        return datetime.combine(self.filed_on, _SHOWN_FROM, _NEW_YORK)


type Period = tuple[str, date | None, date]
"""A figure and the period it is of."""


@dataclass(frozen=True)
class Figure:
    """A point that is new to its period, and when it became public."""

    point: Point
    public_at: datetime
    derived: bool = False
    """A fourth quarter nobody printed: the year less its first nine months."""


@dataclass(frozen=True)
class Figures:
    """A company's figures in the order they became public, and what was left out."""

    rows: tuple[Figure, ...]
    without_an_hour: int
    """Points whose report no list of filings names, so nobody can say when they were public."""


def notices(listed: Mapping[str, Any]) -> list[Notice]:
    """The filings of one page of the SEC's list: its first page's `recent`, or an older page.

    Raises:
        ValueError: The page lacks a column, which is named.
    """
    columns = ("accessionNumber", "form", "items", "reportDate", "acceptanceDateTime", "filingDate")
    if lacks := [column for column in columns if column not in listed]:
        raise ValueError(f"alternative_evidence.filing_list_column_absent:{','.join(lacks)}")
    return [
        Notice(
            *(accession, form, items, day(period)),
            datetime.fromisoformat(accepted),
            date.fromisoformat(filed),
        )
        for accession, form, items, period, accepted, filed in zip(
            *(listed[column] for column in columns), strict=True
        )
    ]


def figures(said: Iterable[Point], filed: Iterable[Notice]) -> Figures:
    """Each figure a report gave for the first time or gave another value, oldest report first.

    A report that gives a period under two tags of one figure is read by the first in the rule.
    A company under two SEC numbers is read from both files' points and lists together: a report
    both lists name is one report.
    """
    public = {notice.accession: notice.public_at for notice in filed}
    reports: dict[str, list[Point]] = defaultdict(list)
    for point in said:
        reports[point.accession].append(point)
    lost = sum(len({_period(p) for p in reports.pop(one)}) for one in reports.keys() - public)
    held: dict[Period, dict[str, Point]] = {}
    rows: list[Figure] = []
    for accession in sorted(reports, key=lambda one: (public[one], one)):
        report: dict[Period, dict[str, Point]] = defaultdict(dict)
        for point in reports[accession]:
            report[_period(point)].setdefault(point.tag, point)
        years = [tags for period, tags in report.items() if period not in held]
        fresh = []
        for period, tags in report.items():
            point = _read(tags)
            before = _read(held[period]) if period in held else None
            if before is None or (before.value, before.unit) != (point.value, point.unit):
                fresh.append(Figure(point, public[accession]))
            held[period] = tags
        for quarter in _fourth_quarters(years, held):
            held[_period(quarter)] = {quarter.tag: quarter}
            fresh.append(Figure(quarter, public[accession], derived=True))
        rows += sorted(
            fresh, key=lambda f: (f.point.figure, f.point.end, f.point.start or date.min)
        )
    return Figures(tuple(rows), lost)


def lacking(rows: Sequence[Figure]) -> list[str]:
    """The rule's figures this company has never reported, such as a bank's inventory."""
    given = {row.point.figure for row in rows}
    return [figure for figure in RULE["figures"] if figure not in given]


def _period(point: Point) -> Period:
    return point.figure, point.start, point.end


def _read(tags: Mapping[str, Point]) -> Point:
    """The one read of what a report gives a period: under the first of its tags in the rule."""
    return next(iter(tags.values()))


def _fourth_quarters(
    first_said: Iterable[Mapping[str, Point]], held: Mapping[Period, Mapping[str, Point]]
) -> list[Point]:
    """The last quarter of each year reported for the first time, where nobody printed it.

    Only from the year's first report: a year restated later no longer stands beside the nine
    months it was made of. Only under a tag and unit both were given in, and only for a figure whose
    quarters add up to its year, so never earnings a share or an average count of shares.
    """
    found = []
    for tags in first_said:
        year = _read(tags)
        if (
            year.start is None
            or not RULE["figures"][year.figure]["adds_up"]
            or (year.end - year.start).days not in _YEAR
        ):
            continue
        for days in _THREE_QUARTERS:
            nine = held.get((year.figure, year.start, year.start + timedelta(days)))
            if nine is None:
                continue
            start = year.start + timedelta(days + 1)
            both = [tag for tag in nine if tag in tags and tags[tag].unit == nine[tag].unit]
            if both and (year.figure, start, year.end) not in held:
                whole, part = tags[both[0]], nine[both[0]]
                found.append(whole._replace(start=start, value=whole.value - part.value))
            break
    return found
