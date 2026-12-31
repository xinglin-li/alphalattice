"""What a company's index of filings gives a review to read, and what it filed besides."""

from datetime import UTC, datetime, timedelta

import pytest

from alphalattice.evidence.alternative_evidence.contracts import form_family, seal_contract
from alphalattice.evidence.alternative_evidence.sources.contracts import (
    SecFilingInventoryEntry,
    SecFilingInventoryRead,
    SecFilingSelectionPlan,
    index_before_count,
    inventory_read_key,
    sec_submission_fields,
    unread_filings,
)
from tests.alternative_evidence_desk.sec_fixture_transport import fixture_sec_plan

TEST_SOURCE = "src/alphalattice/evidence/alternative_evidence/sources/sec_selection.py"
AT = datetime(2026, 12, 28, 22, tzinfo=UTC)
CIK = "0001001085"


def planned(*filings: tuple[int, str, str]):
    """The plan of an index of filings, each some days before `AT`, a form and its items."""
    rows = [
        (f"0001001085-26-{number:06d}", AT - timedelta(days=days), form, items)
        for number, (days, form, items) in enumerate(filings, start=1)
    ]
    recent = {
        "accessionNumber": [row[0] for row in rows],
        "filingDate": [row[1].date().isoformat() for row in rows],
        "acceptanceDateTime": [row[1].isoformat() for row in rows],
        "form": [row[2] for row in rows],
        "primaryDocument": ["d.htm"] * len(rows),
        "items": [row[3] for row in rows],
    }
    index = {"filings": {"recent": recent}}
    held = {"cik": CIK, "evidence_as_of": AT}
    unread = unread_filings(index, **held, since=AT - timedelta(days=30))
    entries = tuple(
        SecFilingInventoryEntry(entity_id="BN", cik=CIK, **row)
        for row in sec_submission_fields(index, evidence_as_of=AT)
    )
    return fixture_sec_plan(
        entries,
        entity_id="BN",
        event_window_days=30,
        policy_budget=3,
        unit_capacity=24,
        unread=unread,
        **held,
    )


@pytest.mark.proves("alternative_evidence.a_form_with_no_reading_here_is_named")
def test_a_company_that_files_only_what_is_not_read_here_is_told_as_that() -> None:
    """Its reports in the window are counted and the newest named with its day and address; an
    insider's trade is no report of the company, and an index of neither says nothing was filed."""
    plan = planned((3, "6-K", ""), (9, "40-F", ""), (31, "6-K", ""), (2, "4", ""))
    assert plan.nothing_to_read and not plan.nothing_filed
    assert plan.unread_reports.told == (
        "reports filed and not read here in the last 30 days: 2, the newest a 6-K of 2026-12-25, "
        "shown at "
        "https://www.sec.gov/Archives/edgar/data/1001085/000100108526000001/d.htm by the SEC"
    )
    both = planned((3, "6-K", ""), (4, "8-K", "8.01"))
    assert not both.nothing_to_read and both.unread_reports.count == 1
    quiet = planned((31, "6-K", ""), (2, "4", ""))
    assert quiet.nothing_filed and quiet.unread == ()


@pytest.mark.proves("alternative_evidence.a_form_with_no_reading_here_is_named")
def test_an_index_read_before_every_form_was_counted_never_says_that_nothing_was_filed() -> None:
    """Its plan and its read keep the identities they were sealed under and read back; the words
    say its day, and the read that counts every form has another place."""
    now = planned((31, "6-K", ""), (2, "4", ""))
    sealed = {k: v for k, v in dict(now).items() if k not in {"plan_hash", "unread"}}
    before = seal_contract(SecFilingSelectionPlan, "plan_hash", **sealed)
    assert before.nothing_to_read and not before.nothing_filed and before.unread_reports is None
    assert "unread" not in before.model_dump(mode="json") and before.plan_hash != now.plan_hash
    asked = {"entity_id": "BN", "evidence_as_of": AT, "event_window_days": 30}
    asked |= {"policy_budget": 3, "unit_capacity": 24}
    older, newer = inventory_read_key(**asked, unread_counted=False), inventory_read_key(**asked)
    read = SecFilingInventoryRead(plan=before, read_hash=older)
    assert older != newer and read == SecFilingInventoryRead.model_validate(read.model_dump())
    assert index_before_count(read.index_read_at) == (
        "its list of filings was read on 2026-12-28 by an earlier version, which did not count "
        "the reports that are not read here"
    )
    assert read.told_before_count == index_before_count(AT)
    with pytest.raises(ValueError, match="inventory_read_invalid"):
        SecFilingInventoryRead(plan=before, read_hash=newer)
    # One that names a report under the older key reads back and tells it; a quiet one has no
    # such key, since that version left out what it had not found.
    named = planned((3, "6-K", ""))
    kept = SecFilingInventoryRead(plan=named, read_hash=older)
    assert kept.told_before_count == named.unread_reports.told and not kept.nothing_filed
    assert SecFilingInventoryRead(plan=named, read_hash=newer).plan == kept.plan
    with pytest.raises(ValueError, match="inventory_read_invalid"):
        SecFilingInventoryRead(plan=now, read_hash=older)


@pytest.mark.proves("alternative_evidence.a_form_with_no_reading_here_is_named")
@pytest.mark.parametrize("form", ["8-K12B", "8-K12G3", "8-K12B/A"])
def test_a_report_of_a_move_to_a_new_number_is_read_as_the_current_report_it_is(form) -> None:
    """With its items, by which a major negative comes before a quarterly report."""
    (first, second) = planned((1, "10-Q", ""), (5, form, "1.01,3.01")).events
    assert (first.form, first.items, second.form) == (form, ("1.01", "3.01"), "10-Q")
    assert form_family(form) == "8-K" and form_family("nt 10-k/a") == "NT 10-K"
