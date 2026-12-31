"""What the Strategies page says of a strategy file at work that no judge has scored."""

from __future__ import annotations

from typing import Any, Literal

import pytest

from alphalattice.interface.local_application.strategy_page import Strategy, strategy_page

TEST_SOURCE = "src/alphalattice/interface/local_application/strategy_page.py"


def _file(picks: int | None = None, leaves: int | None = None, **changed: Any) -> Strategy:
    return Strategy(
        key="strongest-twenty-1",
        package="file.strongest_twenty",
        named="The strongest twenty",
        saved="2026-12-20",
        state="in_use",
        line=(),
        first="",
        last="",
        held=None,
        picks=picks,
        leaves=leaves,
        weights=None,
        parts=None,
        scores=(),
        todays_members=False,
        beside={},
        against="list",
        **{"figures": {}, "sessions": 0, "cost": None} | changed,
    )


@pytest.mark.proves("local_application.a_files_card_shows_no_figure_of_its_own")
@pytest.mark.parametrize("why", ["none", "too_few"])
@pytest.mark.parametrize("language", ["en", "zh"])
def test_a_files_card_stands_by_its_own_name_and_shows_no_figure(
    language: Literal["en", "zh"], why: str
) -> None:
    [card] = strategy_page([_file(word=why)], language)["strategies"]
    assert (card["name"], card["state"]) == ("The strongest twenty", "in_use")
    assert card["runs_as"] == "file.strongest_twenty", "the id its watch is asked for by"
    assert card["judged"] == {"kind": why, "from": "", "to": ""}
    assert [card[part] for part in ("opened", "built", "basis", "spans")] == [[], [], [], []]
    assert card["periods"] == {"year": [], "month": []}
    assert card["read"] == []


@pytest.mark.proves("local_application.a_rule_over_a_table_is_said_on_its_card")
@pytest.mark.parametrize(
    ("language", "weekly"), [("en", "weekly"), ("zh", "\u6bcf\u5468\u8c03\u4ed3")]
)
def test_a_rule_over_a_table_says_its_sentence_and_names_the_table(
    language: Literal["en", "zh"], weekly: str
) -> None:
    """The judge's own sentence, without the marks an agent reads a name by."""
    said = {"en": "The best by `rise` in `Ranks`.", "zh-CN": "`Ranks` / `rise`"}
    rule = {"days": "weekly", "in_words": said}
    file = _file(picks=20, leaves=30, rule=rule, tables=("Ranks",))
    [card] = strategy_page([file], language)["strategies"]
    assert card["said"] == said["zh-CN" if language == "zh" else "en"].replace("`", "")
    values = [part["value"] for part in card["built"]]
    assert (values[0], values[-1], len(values)) == ("Ranks", weekly, 4)
    assert "20" in values[1] and "30" in values[2]


@pytest.mark.proves("local_application.a_small_figure_is_told_from_nought")
def test_a_small_figure_is_told_from_nought() -> None:
    """What little trades a day and what that costs a year keep the digits that say it is some; a
    larger figure and none at all are written as before."""
    traded = {0.0012: "0.1%", 0.00003: "0.003%", 0.57: "57%", 0.0: "0%", 0.0000001: "0.0000%"}
    for turnover, said in traded.items():
        card = _file(figures={"turnover": turnover}, sessions=252, cost=0.0003, word="none")
        [shown] = strategy_page([card], "en")["strategies"]
        rows = {row["name"]: row["value"] for row in shown["built"]}
        assert rows["Daily turnover"] == said
        assert rows["Annual cost"] == "0.03%"
