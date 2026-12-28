"""What a rule over a table's column holds, day by day, by the file it is written as."""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any

import numpy as np
import pytest

from alphalattice.control.task_control.strategy_day import Day, DayRows, DayTable
from alphalattice.control.task_control.strategy_file import read_strategy
from alphalattice.control.task_control.strategy_guard import StrategyRefused
from alphalattice.control.task_control.strategy_rule import Rule, rule_of, text

pytestmark = pytest.mark.proves("task_control.a_rule_is_written_as_the_file_it_says")
TEST_SOURCE = "src/alphalattice/control/task_control/strategy_rule.py"
MONDAY = date(2026, 9, 14)
LABOR_DAY = date(2026, 9, 7)
AFTER_LABOR_DAY = date(2026, 9, 8)
"""A Tuesday: the first session of its week."""


def held(rule: Rule, day: date, scores: dict[str, float], has: dict[str, float]) -> dict[str, Any]:
    """What the rule's file answers on a day whose names have these scores, a name without one
    having no row."""
    names = tuple(scores)
    before = [day - timedelta(days=back) for back in range(12, -1, -1)]
    dates = tuple(one for one in before if one.weekday() < 5 and one != LABOR_DAY)
    values = np.array([[scores[name]] for name in names])
    table = DayTable(
        day=day,
        names=names,
        sectors=(None,) * len(names),
        factor_ids=(),
        factors=np.empty((len(names), 0)),
        ranks=np.empty((len(names), 0)),
        sessions=dates,
        returns=np.zeros((len(dates), len(names))),
        score_ids=(),
        scores=np.empty((len(names), 0)),
        tables=(DayRows("T", ("score",), names, values, np.isfinite(values[:, 0])),),
    )
    line, _, block = table.message(1, has).partition(b"\n")
    file: dict[str, Any] = {}
    exec(text(rule, file="mine", within=0), file)
    answer = file["positions"](Day(json.loads(line), bytearray(block)))
    return {name: round(float(share), 6) for name, share in answer.items()}


FIVE = {"A": 5.0, "B": 4.0, "C": 3.0, "D": 2.0, "E": 1.0}
NONE = float("nan")


@pytest.mark.parametrize(
    ("asked", "day", "scores", "has", "holds"),
    [
        pytest.param({}, MONDAY, FIVE, {}, {"A": 0.5, "B": 0.5}, id="the-highest"),
        pytest.param({}, MONDAY, FIVE, {"C": 1.0}, {"C": 0.5, "A": 0.5}, id="the-band-keeps"),
        pytest.param({}, MONDAY, FIVE, {"D": 1.0}, {"A": 0.5, "B": 0.5}, id="past-the-band"),
        pytest.param(
            *({}, MONDAY, dict.fromkeys("EDCBA", 1.0), {}, {"E": 0.5, "D": 0.5}),
            id="equal-ones-in-the-order-of-the-ids",
        ),
        pytest.param(
            {}, MONDAY, FIVE | {"A": NONE, "B": NONE}, {}, {"C": 0.5, "D": 0.5}, id="no-row"
        ),
        pytest.param(
            {},
            MONDAY,
            dict.fromkeys(FIVE, NONE) | {"E": 1.0},
            {},
            {"E": 0.5},
            id="fewer-than-asked",
        ),
        pytest.param({}, MONDAY, dict.fromkeys(FIVE, NONE), {"A": 0.5}, {}, id="no-row-at-all"),
        pytest.param(
            *({"largest": 0.2}, MONDAY, FIVE, {"C": 0.9}, {"C": 0.2, "A": 0.2}),
            id="the-band-with-the-largest-share",
        ),
        pytest.param({"cash": 0.5}, MONDAY, FIVE, {}, {"A": 0.25, "B": 0.25}, id="cash"),
        pytest.param(
            {},
            MONDAY + timedelta(1),
            FIVE,
            {"E": 0.9, "GONE": 0.1},
            {"E": 0.9, "GONE": 0.1},
            id="not-on-another-day-of-the-week-with-one-that-left-the-list",
        ),
        pytest.param(
            {}, MONDAY, FIVE, {"GONE": 0.5}, {"A": 0.5, "B": 0.5}, id="one-that-left-is-sold"
        ),
        pytest.param({}, MONDAY + timedelta(1), FIVE, {}, {}, id="not-on-another-day-from-cash"),
        pytest.param(
            {}, AFTER_LABOR_DAY, FIVE, {"E": 1.0}, {"A": 0.5, "B": 0.5}, id="after-a-holiday"
        ),
        pytest.param(
            {"days": "monthly"}, MONDAY, FIVE, {"E": 1.0}, {"E": 1.0}, id="within-a-month"
        ),
        pytest.param(
            {"days": "monthly"},
            date(2026, 9, 1),
            FIVE,
            {"E": 1.0},
            {"A": 0.5, "B": 0.5},
            id="the-first-of-a-month",
        ),
        pytest.param(
            {"days": "daily"},
            MONDAY + timedelta(1),
            FIVE,
            {"E": 1.0},
            {"A": 0.5, "B": 0.5},
            id="every-day",
        ),
    ],
)
def test_a_rule_holds_what_it_says(
    asked: dict[str, Any],
    day: date,
    scores: dict[str, float],
    has: dict[str, float],
    holds: dict[str, float],
) -> None:
    """The two highest, each while it ranks among the first three."""
    assert held(Rule("T", "score", names=2, keep=3, **asked), day, scores, has) == holds


def test_a_file_is_a_rule_only_while_its_code_is_the_one_a_rule_is_written_with() -> None:
    """Another figure is another rule; another line of code is no rule, and no sentence is said."""
    rule = Rule("Ranks", 'a "quoted" column', names=5, keep=9, days="monthly", largest=0.1)
    source = text(rule, file="mine", within=21)

    def read(old: str = "", new: str = "") -> Rule | None:
        assert old in source
        return rule_of(read_strategy(source.replace(old, new).encode()))

    assert read_strategy(source.encode()).tables == {"Ranks": ('a "quoted" column',)}
    assert read() == rule
    assert read('"names": 5', '"names": 6') == Rule(rule.table, rule.score, 6, 9, "monthly", 0.1)
    assert read("ascending=False", "ascending=True") is None
    assert read("largest_name = 1.0", "largest_name = 0.5") is None
    assert read('rule = {"table"', 'rule = {"tables"') is None


@pytest.mark.parametrize(
    ("part", "value"),
    [("names", 0), ("keep", 1), ("days", "hourly"), ("largest", 0.0), ("cash", 1.0)],
)
def test_a_rule_that_could_hold_nothing_is_refused_by_its_part(part: str, value: Any) -> None:
    with pytest.raises(ValueError, match=f"strategy_new.rule_invalid:{part}"):
        Rule("T", "score", **{"names": 2, "keep": 3} | {part: value})


@pytest.mark.parametrize(
    ("tables", "code"),
    [
        ('["T"]', "strategy_file.invalid"),
        ('{"T": []}', "strategy_file.invalid"),
        ('{"T": ["a"], "t": ["b"]}', "strategy_file.invalid"),
        (repr({f"T{n}": ["a"] for n in range(6)}), "strategy.table_too_large"),
        (repr({"T": [f"c{n}" for n in range(21)]}), "strategy.table_too_large"),
    ],
    ids=["no-columns", "none-named", "one-name-twice", "six-tables", "too-many-columns"],
)
def test_what_a_file_may_read_of_tables_is_checked_where_it_is_said(tables: str, code: str) -> None:
    source = text(Rule("T", "score"), file="mine", within=0)
    with pytest.raises(StrategyRefused) as refused:
        read_strategy(source.replace('tables = {"T": ["score"]}', f"tables = {tables}").encode())
    assert refused.value.code == code


def test_a_file_that_asks_no_day_for_tables_keeps_a_name_of_its_own() -> None:
    """A strategy written before tables could be read may have used the word for itself."""
    own = b'name = "Mine"\nuniverse = "a-list"\nparts = 1\nlargest_name = 0.1\ntables = 3 * 2\n'
    assert not read_strategy(own + b"\n\ndef positions(day):\n    return {}\n").tables
