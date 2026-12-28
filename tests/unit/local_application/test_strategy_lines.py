"""A version's title and what it changed, as a person reads them."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import fields

import pytest

from alphalattice.control.task_control.strategy_authoring import STARTS
from alphalattice.control.task_control.strategy_file import STRATEGY
from alphalattice.control.task_control.strategy_rule import Rule
from alphalattice.control.task_control.strategy_versions import lines_of
from alphalattice.interface.local_application import strategy_lines
from alphalattice.interface.local_application.cli_contract import BROWSER_LANGUAGE

TEST_SOURCE = "src/alphalattice/interface/local_application/strategy_lines.py"


@pytest.fixture
def language(request: pytest.FixtureRequest) -> Iterator[None]:
    asked = BROWSER_LANGUAGE.set(request.param)
    yield
    BROWSER_LANGUAGE.reset(asked)


@pytest.mark.proves("local_application.a_versions_title_is_in_a_persons_words")
@pytest.mark.parametrize(
    ("language", "titles", "change"),
    [
        pytest.param(
            "en",
            ["Holds 15", "Calm, holds 15", "Leaves below rank 35, holds 10", "Cap per stock 6%"],
            "Names held: 10 → 15",
            id="english",
        ),
        pytest.param(
            "zh",
            [
                "持有 15 只",
                "Calm，持有 15 只",  # noqa: RUF001
                "跌出前 35 名退出，持有 10 只",  # noqa: RUF001
                "单只上限 6%",
            ],
            "持有只数：10 → 15",  # noqa: RUF001
            id="chinese",
        ),
    ],
    indirect=["language"],
)
@pytest.mark.usefixtures("language")
def test_a_line_of_ours_is_said_in_the_readers_words(titles: list[str], change: str) -> None:
    asked = ["HOLD 15", "Calm, HOLD 15", "LEAVE 35, HOLD 10", "largest_name 0.06"]
    assert [strategy_lines.titled(one) for one in asked] == titles
    assert strategy_lines.change_said("HOLD: 10 → 15") == change


@pytest.mark.proves("local_application.a_versions_title_is_in_a_persons_words")
@pytest.mark.parametrize("own", ["count 8", "HOLD", "reads less", "Winners, 10% a name"])
def test_an_agents_own_words_stay_as_it_wrote_them(own: str) -> None:
    assert strategy_lines.titled(own) == own
    assert strategy_lines.change_said(f"count: 1 → 2; {own}") == f"count: 1 → 2; {own}"
    assert strategy_lines.line_named("count") == "count"


@pytest.mark.proves("local_application.a_versions_title_is_in_a_persons_words")
def test_every_line_our_own_starts_write_has_a_name() -> None:
    """A start or a rule that comes to write another line gives it one with it."""
    starts = {line for text in STARTS.values() for line in lines_of(STRATEGY.read(text.encode()))}
    rule = {field.name for field in fields(Rule)} - {"table"}
    assert {line for line in starts | rule if strategy_lines.line_named(line) == line} == set()
