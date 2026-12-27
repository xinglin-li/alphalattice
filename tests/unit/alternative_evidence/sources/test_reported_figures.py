"""A company's figures, read from cuts of the SEC's real files of four companies."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from alphalattice.evidence.alternative_evidence.sources.figure_points import points
from alphalattice.evidence.alternative_evidence.sources.reported_figures import (
    RULE,
    Figure,
    Figures,
    Notice,
    figures,
    lacking,
    notices,
)
from tests.alternative_evidence_desk.sec_company_files import SEC_COMPANY_FILES

TEST_SOURCE = "src/alphalattice/evidence/alternative_evidence/sources/reported_figures.py"
SECOND = timedelta(seconds=1)


def _read(*numbers: str) -> Figures:
    """A company's figures from the files of each SEC number it has had."""
    said = [p for one in numbers for p in points(SEC_COMPANY_FILES[one]["companyfacts"], RULE)]
    listed = (SEC_COMPANY_FILES[one]["submissions"]["filings"]["recent"] for one in numbers)
    return figures(said, [notice for page in listed for notice in notices(page)])


def _known(read: Figures, figure: str, start: str, end: str, at: datetime) -> Figure | None:
    """What a day reads: the newest value of the period that was public by then."""
    period = (figure, date.fromisoformat(start), date.fromisoformat(end))
    seen = [row for row in read.rows if row.point[:3] == period and row.public_at <= at]
    return seen[-1] if seen else None


@pytest.mark.proves("alternative_evidence.a_reported_figure_is_public_with_its_report")
def test_a_restated_quarter_keeps_its_first_value_until_the_later_report():
    """AppLovin's second quarter of 2024, before and after it was given without a sold business."""
    read, quarter = _read("APP"), ("revenue", "2024-04-01", "2024-06-30")
    first = datetime.fromisoformat("2024-08-07T21:04:18Z")
    later = datetime.fromisoformat("2025-08-06T21:12:49Z")
    values = [
        found and found.point.value
        for at in (first - SECOND, first, later - SECOND, later)
        for found in [_known(read, *quarter, at)]
    ]
    assert values == [None, 1_080_119_000, 1_080_119_000, 711_015_000]


@pytest.mark.proves("alternative_evidence.a_figure_is_read_under_the_first_tag_of_its_rule")
def test_a_company_that_changes_its_tag_keeps_one_line_of_quarters():
    """Apple's revenue through 2018, given under three tags in turn."""
    rows = [r for r in _read("AAPL").rows if r.point.figure == "revenue"]
    quarters = {
        r.point.end: (r.point.value / 1e6, r.point.tag)
        for r in rows
        if r.point.start and (r.point.end - r.point.start).days < 100
    }
    ends = [date(2018, 6, 30), date(2018, 9, 29), date(2018, 12, 29)]
    assert [quarters[end] for end in ends] == [
        (53_265, "SalesRevenueNet"),
        (62_900, "Revenues"),
        (84_310, "RevenueFromContractWithCustomerExcludingAssessedTax"),
    ]


@pytest.mark.proves("alternative_evidence.a_fourth_quarter_is_the_year_less_nine_months")
def test_an_unprinted_fourth_quarter_is_public_with_the_annual_report():
    """AppLovin's last quarter of 2024 is the year less nine months, though its year leads with
    another tag, and a later restatement of the year derives no other."""
    derived = [
        r
        for r in _read("APP").rows
        if r.derived and r.point.figure == "revenue" and r.point.end == date(2024, 12, 31)
    ]
    assert [(r.point.start, r.point.value, r.public_at) for r in derived] == [
        (
            date(2024, 10, 1),
            4_709_248_000 - 3_336_469_000,
            datetime.fromisoformat("2025-02-27T21:12:50Z"),
        )
    ]


@pytest.mark.proves("alternative_evidence.a_fourth_quarter_is_the_year_less_nine_months")
def test_earnings_a_share_are_never_subtracted():
    """Apple's earnings a share are kept as printed, and its last quarter's only if printed."""
    rows = [r for r in _read("AAPL").rows if r.point.figure == "earnings_per_share"]
    assert rows
    assert not any(r.derived for r in rows)


@pytest.mark.proves("alternative_evidence.a_company_is_one_under_every_number_it_has_had")
def test_a_company_with_a_new_number_reads_as_one():
    """Exxon's quarters of 2026 stand in two files: its June report, which both lists name, counts
    once."""
    rows = [r for r in _read("XOM", "XOM2").rows if r.point.figure == "revenue"]
    ended = [(r.point.end.month, r.point.accession) for r in rows if r.point.start.month != 1]
    assert ended == [(6, "0000034088-26-000093"), (9, "0002115436-26-000020")]


@pytest.mark.proves("alternative_evidence.a_reported_figure_is_public_with_its_report")
def test_a_figure_whose_report_no_list_names_is_left_out_and_counted():
    """Without its filing's hour nobody can say when Alphabet's figure was public."""
    said = points(SEC_COMPANY_FILES["GOOGL"]["companyfacts"], RULE)
    listed = notices(SEC_COMPANY_FILES["GOOGL"]["submissions"]["filings"]["recent"])
    dropped = {point.accession for point in said if point.end == date(2026, 9, 30)}
    read = figures(said, [notice for notice in listed if notice.accession not in dropped])
    assert read.without_an_hour == len({p[:3] for p in said if p.accession in dropped}) > 0
    assert not any(row.point.accession in dropped for row in read.rows)


@pytest.mark.proves("alternative_evidence.a_reported_figure_is_public_with_its_report")
@pytest.mark.parametrize("column", ["items", "reportDate"])
def test_a_page_of_the_list_that_lacks_a_column_is_refused_by_its_name(column):
    """A `ValueError`, which the reading takes for this company alone."""
    listed = SEC_COMPANY_FILES["GOOGL"]["submissions"]["filings"]["recent"]
    page = {name: said for name, said in listed.items() if name != column}
    with pytest.raises(ValueError, match=f"filing_list_column_absent:{column}$"):
        notices(page)


@pytest.mark.proves("alternative_evidence.a_figure_is_read_under_the_first_tag_of_its_rule")
def test_a_figure_a_company_does_not_report_is_named():
    """The cut of Alphabet holds its revenue and shares, and the other eighteen are said."""
    named = lacking(_read("GOOGL").rows)
    assert len(named) == 18
    assert not {"revenue", "shares_outstanding"} & set(named)


@pytest.mark.proves("alternative_evidence.a_reported_figure_is_public_with_its_report")
def test_only_quarterly_and_annual_reports_give_figures():
    """AppLovin's proxy statements repeat its net income, and bring no figure of their own."""
    facts = SEC_COMPANY_FILES["APP"]["companyfacts"]["facts"]["us-gaap"]["NetIncomeLoss"]
    assert "DEF 14A" in {row["form"] for row in facts["units"]["USD"]}
    assert {row.point.form for row in _read("APP").rows} == {"10-K", "10-Q"}


@pytest.mark.proves("alternative_evidence.a_reported_figure_is_public_with_its_report")
@pytest.mark.parametrize(
    ("accepted", "filed_on", "public_at"),
    [
        ("2026-11-25T21:05Z", "2026-11-25", "2026-11-25T21:05Z"),
        ("2026-11-27T23:00Z", "2026-11-30", "2026-11-30T11:00Z"),
        ("2026-08-04T00:30Z", "2026-08-03", "2026-08-04T00:30Z"),
        ("2026-06-05T22:00Z", "2026-06-08", "2026-06-08T10:00Z"),
    ],
    ids=["the day it came", "a Friday's, on Monday", "shown that evening", "in summer time"],
)
def test_a_report_is_public_once_the_sec_shows_it(
    accepted: str, filed_on: str, public_at: str
) -> None:
    """At 06:00 in New York on the day it is dated, where that is later than its acceptance."""
    at = datetime.fromisoformat(accepted)
    notice = Notice("1", "8-K", "", None, at, date.fromisoformat(filed_on))
    assert notice.public_at == datetime.fromisoformat(public_at)
