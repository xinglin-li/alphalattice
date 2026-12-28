"""A strategy that holds the best by one column of a kept table, written from a rule alone.

`Rule` is the whole declaration: the table and its column, how many names, the band that keeps one,
the days it trades, the largest share and the cash. `text` writes it as a strategy's file like any
other, which a person can read and change; `rule_of` reads it back from a file whose own code is
still the one written here, so the sentence said of a rule is never said of a file that does
something else.
"""

from __future__ import annotations

import ast
from dataclasses import asdict, dataclass
from typing import Any, Final

from alphalattice.control.task_control.strategy_file import StrategyFile

DAYS: Final = ("daily", "weekly", "monthly")
"""When a rule trades: at every close, or at the first of a week or a month."""

_TEXT: Final = '''"""{title}

`alphalattice strategy check {file}` runs this file on a few made-up days and binds it to the rows
the table has now; other rows are another try, and are checked again.

positions(day) is asked once for each day, at its close, and answers a share for each name it holds
from the next open. day.tables["{table}"] has a row for each name on the list that day: its newest
row that was known by that close, and nothing for a name that has none.
"""

name = "{title_said}"
universe = "us-current-index-research"  # the list whose names it may hold: the workspace's own
tables = {tables}  # the kept table it reads, with its columns
rows_within = {within}  # how many sessions old a row may be before its name counts as having none
parts = 1
largest_name = 1.0  # the rule's own largest share is applied where it trades, and leaves cash
rule = {rule}


'''
_CODE: Final = """def trades(day):
    # On the first session of its week or its month, whatever day that is, and on no other.
    before, now = day.returns.index[-2:]
    if rule["days"] == "daily":
        return True
    if rule["days"] == "weekly":
        return before.isocalendar()[:2] != now.isocalendar()[:2]
    return (before.year, before.month) != (now.year, now.month)


def positions(day):
    if not trades(day):
        return day.held
    # The highest score first, and equal ones in the order of the companies' own ids.
    score = day.tables[rule["table"]][rule["score"]].dropna()
    order = list(score.sort_values(ascending=False, kind="stable").index)
    stay = [name for name in order[: rule["keep"]] if name in day.held]
    new = [name for name in order if name not in stay]
    share = min((1 - rule["cash"]) / rule["names"], rule["largest"])
    return dict.fromkeys((stay + new)[: rule["names"]], share)
"""


@dataclass(frozen=True, slots=True)
class Rule:
    """Hold the names a column puts first."""

    table: str
    score: str
    names: int = 20
    """How many it holds."""
    keep: int = 30
    """A name it holds stays while it ranks within these."""
    days: str = "weekly"
    largest: float = 1.0
    """The most one name gets when it trades; what is above it stays cash."""
    cash: float = 0.0
    """What is never handed out."""

    def __post_init__(self) -> None:
        """Refuse a rule that says nothing it could hold.

        Raises:
            ValueError: `strategy_new.rule_invalid`, with the option.
        """
        wrong = {
            "names": not 1 <= self.names <= 1000,
            "keep": not self.names <= self.keep <= 10_000,
            "days": self.days not in DAYS,
            "largest": not 0 < self.largest <= 1,
            "cash": not 0 <= self.cash < 1,
        }
        if faults := [option for option, fault in wrong.items() if fault]:
            raise ValueError(f"strategy_new.rule_invalid:{faults[0]}")

    @property
    def share(self) -> float:
        """What each name gets."""
        return min((1 - self.cash) / self.names, self.largest)


def text(rule: Rule, *, file: str, within: int) -> str:
    """The strategy's file a rule is.

    Args:
        rule: The rule.
        file: The file's name, without `.py`.
        within: How many sessions old a row of the table may be.
    """
    column = literal(rule.score)[1:-1]
    head = _TEXT.format(
        title=f"Hold the {rule.names} names with the highest {column} in the table {rule.table}.",
        title_said=f"The {rule.names} highest by {column}",
        file=file,
        table=rule.table,
        tables=literal({rule.table: [rule.score]}),
        within=within,
        rule=literal(asdict(rule)),
    )
    return head + _CODE


def rule_of(file: StrategyFile) -> Rule | None:
    """The rule a file holds, where its code is still the one a rule is written with; None for any
    other file."""
    if len(file.tables) != 1:
        return None
    body = ast.parse(file.source).body
    code = [node for node in body if not isinstance(node, ast.Assign | ast.Expr)]
    if [ast.dump(node) for node in code] != [ast.dump(node) for node in ast.parse(_CODE).body]:
        return None
    said: dict[str, Any] = {}
    for node in body:
        if isinstance(node, ast.Assign) and [ast.unparse(one) for one in node.targets] == ["rule"]:
            try:
                said = ast.literal_eval(node.value)
            except ValueError:
                return None
    try:
        rule = Rule(**said)
    except (TypeError, ValueError):
        return None
    ours = file.parts == 1 and file.largest_name == 1.0 and file.reads is None
    return rule if ours and dict(file.tables) == {rule.table: (rule.score,)} else None


def literal(value: Any) -> str:
    """A plain value as Python writes it, its words in double quotes."""
    if isinstance(value, dict):
        return "{" + ", ".join(f"{literal(k)}: {literal(v)}" for k, v in value.items()) + "}"
    if isinstance(value, list):
        return "[" + ", ".join(map(literal, value)) + "]"
    if isinstance(value, str):
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return repr(value)


__all__ = ["DAYS", "Rule", "literal", "rule_of", "text"]
