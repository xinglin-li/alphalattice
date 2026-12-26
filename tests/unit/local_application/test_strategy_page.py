"""What the Strategies page says of a strategy file at work that no judge has scored."""

from __future__ import annotations

from typing import Literal

import pytest

from alphalattice.interface.local_application.strategy_page import Strategy, strategy_page

TEST_SOURCE = "src/alphalattice/interface/local_application/strategy_page.py"


@pytest.mark.proves("local_application.a_files_card_shows_no_figure_of_its_own")
@pytest.mark.parametrize("why", ["none", "too_few"])
@pytest.mark.parametrize("language", ["en", "zh"])
def test_a_files_card_stands_by_its_own_name_and_shows_no_figure(
    language: Literal["en", "zh"], why: str
) -> None:
    file = Strategy(
        key="strongest-twenty-1",
        package="file.strongest_twenty",
        named="The strongest twenty",
        saved="2026-12-20",
        state="in_use",
        figures={},
        line=(),
        first="",
        last="",
        sessions=0,
        held=None,
        picks=None,
        leaves=None,
        weights=None,
        parts=None,
        scores=(),
        todays_members=False,
        beside={},
        cost=None,
        against="list",
        word=why,
    )
    [card] = strategy_page([file], language)["strategies"]
    assert (card["name"], card["state"]) == ("The strongest twenty", "in_use")
    assert card["runs_as"] == "file.strongest_twenty", "the id its watch is asked for by"
    assert card["judged"] == {"kind": why, "from": "", "to": ""}
    assert [card[part] for part in ("opened", "built", "basis", "spans")] == [[], [], [], []]
    assert card["periods"] == {"year": [], "month": []}
    assert card["read"] == []
