"""What stands here and what does not: read from the owners, by kind and by each figure's names."""

from __future__ import annotations

import json
from dataclasses import replace
from typing import get_args

import pytest

from alphalattice.evidence.alternative_evidence.sources import filing_search
from alphalattice.interface.local_application import mcp_stdio, search_docs, stands_here

TEST_SOURCE = "src/alphalattice/interface/local_application/stands_here.py"


@pytest.mark.proves("local_application.what_stands_here_and_what_does_not_is_told_as_a_fact")
def test_a_market_that_goes_further_is_told_so_with_no_word_changed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tokyo = stands_here.MARKETS["XTKS"]
    before = stands_here.stands_here("en")["held_here"]
    monkeypatch.setattr(stands_here, "MARKETS", {"XTKS": replace(tokyo, reach="held")})
    after = stands_here.stands_here("en")["held_here"]
    assert "Tokyo)" in before.split(". ")[1] and "funds (Tokyo)" in after


@pytest.mark.proves("local_application.what_stands_here_and_what_does_not_is_told_as_a_fact")
def test_both_languages_say_the_same_kinds_and_the_filings_owner_holds_their_year_and_forms():
    assert filing_search.FIRST_YEAR.isoformat() == f"{stands_here.FILINGS_SINCE}-01-01"
    forms = filing_search.FilingQuestion.model_fields["forms"].annotation
    assert get_args(get_args(forms)[0]) == stands_here.FILINGS_READ
    for language, mark in (("en", ";"), ("zh", "\uff1b")):
        said = stands_here.stands_here(language)
        assert str(stands_here.FILINGS_SINCE) in said["held_here"]
        assert said["not_held_here"].count(mark) == 6
        assert all("8-K" in one and "10-K" in one for one in said.values())
        assert "{" not in json.dumps(list(said.values()), ensure_ascii=False)
    assert mcp_stdio.INTRODUCTION.endswith(stands_here.stands_here("en")["not_held_here"])


@pytest.mark.proves("local_application.what_stands_here_and_what_does_not_is_told_as_a_fact")
def test_every_figure_that_is_read_is_named_for_the_search_in_both_languages() -> None:
    """A figure added to the reports' reader is asked for by a name the search has to know."""
    named = search_docs.requests()["commands"]["data ask"]["figures"]
    assert named.keys() == stands_here.RULE["figures"].keys()
    assert all(said.keys() == {"en", "zh"} and all(said.values()) for said in named.values())
