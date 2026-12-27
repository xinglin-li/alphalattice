"""Which id a company's names get, from the names bound already."""

from __future__ import annotations

from datetime import date

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.evidence.alternative_evidence.storage.filing_notices import Name, bindings

TEST_SOURCE = "src/alphalattice/evidence/alternative_evidence/storage/filing_notices.py"
SHARE: Name = ("listing", "a")
OLD: Name = ("cik", "34088")
NEW: Name = ("cik", "2115436")
SINCE = date(2020, 1, 2)


def names(*given: Name) -> dict[Name, date]:
    return dict.fromkeys(given, SINCE)


@pytest.mark.proves("alternative_evidence.a_company_name_is_never_of_two")
def test_names_that_meet_in_one_call_are_one_company() -> None:
    """A new number beside a known listing takes its id, and the number alone then has it too."""
    issuers, rows = bindings(
        [names(SHARE, NEW), names(NEW), names(OLD)], {"listing a": ("one", SINCE)}
    )
    assert issuers[:2] == ["one", "one"] and issuers[2] != "one"
    assert [(row["scheme"], row["value"], row["issuer_id"]) for row in rows] == [
        (*NEW, "one"),
        (*OLD, issuers[2]),
    ]


@pytest.mark.proves("alternative_evidence.a_company_name_is_never_of_two")
def test_a_number_and_a_listing_of_one_value_are_two_names() -> None:
    """The scheme is part of the name: an SEC number never answers for a listing's id."""
    issuers, _ = bindings([names(OLD)], {"listing 34088": ("one", SINCE)})
    assert issuers != ["one"]


@pytest.mark.proves("alternative_evidence.a_company_name_is_never_of_two")
def test_names_of_two_companies_are_refused_and_nothing_is_bound() -> None:
    """Neither company gives up its id to a call that names both."""
    held = {"listing a": ("one", SINCE), "cik 34088": ("two", SINCE)}
    with pytest.raises(DataError, match="are of 2 companies here already") as told:
        bindings([names(SHARE, OLD)], held)
    assert told.value.failure.code == "alternative_evidence.issuer_names_disagree"
    assert held == {"listing a": ("one", SINCE), "cik 34088": ("two", SINCE)}


@pytest.mark.proves("alternative_evidence.a_company_name_is_never_of_two")
def test_a_name_known_from_an_earlier_day_is_bound_from_it_under_its_own_id() -> None:
    """A read on that earlier day finds the company; a later day says nothing new."""
    held = {"cik 34088": ("one", SINCE)}
    earlier, later = date(2004, 8, 19), date(2024, 1, 2)
    issuers, rows = bindings([{OLD: later}, {OLD: earlier}, {OLD: SINCE}], held)
    assert issuers == ["one"] * 3
    assert [(row["issuer_id"], row["bound_from"]) for row in rows] == [("one", earlier)]
