"""What stands here and what does not: read from the owners, by kind and by each figure's names."""

from __future__ import annotations

from dataclasses import replace
from typing import get_args

import pytest

from alphalattice.capabilities.domain_contracts.runtime_resources import (
    REQUESTS_RESOURCE,
    runtime_json,
)
from alphalattice.capabilities.knowledge.graphs import graphs, library
from alphalattice.evidence.alternative_evidence.sources import filing_search
from alphalattice.interface.local_application import mcp_stdio, stands_here

TEST_SOURCE = "src/alphalattice/interface/local_application/stands_here.py"
KINDS = ("can_be_here", "not_built_in")
ROWS = runtime_json(REQUESTS_RESOURCE)["commands"]
ORDER = [*library().order]
assert [*graphs()] == ORDER  # read once as the module loads: no case reads a file


@pytest.mark.proves("local_application.what_stands_here_and_what_does_not_is_told_as_a_fact")
def test_a_market_that_goes_further_is_told_so_with_no_word_changed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tokyo = stands_here.MARKETS["XTKS"]
    before = stands_here.stands_here("en")["can_be_here"]
    monkeypatch.setattr(stands_here, "MARKETS", {"XTKS": replace(tokyo, reach="held")})
    after = stands_here.stands_here("en")["can_be_here"]
    assert "of shares (London" in before and "Tokyo)" in before and "funds (Tokyo)" in after


@pytest.mark.proves("local_application.what_stands_here_and_what_does_not_is_told_as_a_fact")
def test_both_languages_say_the_same_kinds_and_the_filings_owner_holds_their_year_and_forms():
    assert filing_search.FIRST_YEAR.isoformat() == f"{stands_here.FILINGS_SINCE}-01-01"
    forms = filing_search.FilingQuestion.model_fields["forms"].annotation
    assert get_args(get_args(forms)[0]) == stands_here.FILINGS_READ
    for language in ("en", "zh"):
        said, absent = stands_here.stands_here(language), stands_here.absent(language)
        assert str(stands_here.FILINGS_SINCE) in said["can_be_here"]
        line = said["not_built_in"].casefold()
        for name, one in absent.items():  # each with what comes nearest, or `can_be_here` says it
            assert one.kind.casefold() in line or name in {"day", "past"}, name
            assert one.nearest.casefold() in line or name in {"day", "past"}, name
        assert all("8-K" in said[one] and "10-K" in said[one] for one in KINDS)
        assert [*said["task_graphs"]] == ["about", *ORDER]
        assert "`data show`" in said["can_be_here"]  # what is here now, its owner says
        assert not [one for one in KINDS if "{" in said[one]]
    source, none = stands_here.absent_kinds()
    assert f"a source of your own can bring them: {source}." in mcp_stdio.INTRODUCTION
    assert f"Not here at all: {none}." in mcp_stdio.INTRODUCTION


@pytest.mark.proves("local_application.what_stands_here_and_what_does_not_is_told_as_a_fact")
@pytest.mark.parametrize("language", ["en", "zh"])
def test_each_kind_says_what_comes_nearest_or_that_nothing_does(language: str) -> None:
    """One sentence with the kind, and the command that reads what is near where anything is."""
    for one in stands_here.absent(language).values():
        assert one.kind in one.if_asked and len(one.said) > 1 and "{" not in one.if_asked
        assert bool(one.nearest) == bool(one.by)
        assert not one.by or (one.nearest in one.if_asked and f"`{one.by}`" in one.if_asked)
        assert not one.by or one.by in ROWS
    assert [name for name, one in stands_here.absent(language).items() if not one.by] == ["economy"]


@pytest.mark.proves("local_application.what_stands_here_and_what_does_not_is_told_as_a_fact")
def test_of_two_first_answers_at_once_one_tells_it_and_one_that_never_came_does_not_count():
    told: set[str] = set()
    with mcp_stdio.first_told(told, "a") as first, mcp_stdio.first_told(told, "a") as second:
        assert (first, second) == (True, False)
    with mcp_stdio.first_told(told, "a") as again, mcp_stdio.first_told(told, "b") as other:
        assert (again, other) == (False, True)
    with pytest.raises(KeyboardInterrupt), mcp_stdio.first_told(told, "late"):
        raise KeyboardInterrupt
    with mcp_stdio.first_told(told, "late") as late, mcp_stdio.first_told(told, None) as unnamed:
        assert late and unnamed
    with mcp_stdio.first_told(told, None) as unnamed:
        assert unnamed and told == {"a", "b", "late"}
