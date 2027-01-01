"""A strategy's file: what it says at its top, and what its answer may be.

It answers `positions(day)`, and says how many `parts` its money is in and how much of the whole
book one name may be (`largest_name`). It may say how many sessions of a name it `reads`, and is
then shown a day without the names that have traded for fewer. It may name the kept `tables` it
reads and their columns, and how old a row may be (`rows_within`). The mould it shares with every
other file is `authored_file`.

An answer is a share of the part for each name (`checked_shares`): a finite number, not below
zero, for names on the list that day, together at most the whole part. What it does not hand out
stays cash. No name may be more of the whole book than the file's own limit, all its parts
together: what is above it is cut and spread over the part's other names, and what fits nowhere
stays cash too (`name_limit`). Judging a strategy and running it both ask here.
"""

from __future__ import annotations

import ast
import math
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Final

from alphalattice.control.task_control.authored_file import (
    AuthoredFile,
    Kind,
    identity,
    read_learns,
    read_top,
    whole,
    wrong,
)
from alphalattice.control.task_control.strategy_guard import (
    ANSWER,
    BORROWED,
    SHORT,
    StrategyRefused,
)

NO_SCORES = "strategy_judge.no_past_scores"
MOST_READ: Final = 253
"""The most sessions a day shows of a name: the closes its 252 returns are made of."""
TOO_LARGE: Final = "strategy.table_too_large"
MOST_TABLES: Final = 5
MOST_COLUMNS: Final = 20
"""What a file may read of kept tables: so many, and so many columns of them all together."""
_WHOLE = 1e-9
"""How far past the whole a sum of shares may be by rounding alone."""


@dataclass(frozen=True, slots=True)
class StrategyFile(AuthoredFile):
    """What a strategy's file says of itself, with the exact bytes that say it."""

    parts: int
    """The money is in this many equal parts, and one is due each session."""
    largest_name: float
    """The most one name may be of the whole book."""
    reads: int | None = None
    """The sessions a name must have traded for before the file is shown it, where it says so."""
    tables: Mapping[str, tuple[str, ...]] = field(default=MappingProxyType({}), hash=False)
    """The kept tables it reads, each with the columns it reads there."""
    rows_within: int | None = None
    """How many sessions old a table's row may be; any age where the file does not say."""

    @property
    def kind(self) -> Kind[StrategyFile]:
        """A strategy."""
        return STRATEGY


def read_strategy(source: bytes) -> StrategyFile:
    """Read what a strategy's file says of itself, without running it.

    Raises:
        StrategyRefused: `strategy_file.invalid`, with what is wrong, what to write, and the line.
    """
    top = read_top(source, STRATEGY)
    learns = read_learns(top, STRATEGY)
    parts, largest = (top.said[name] for name in STRATEGY.says)
    if not whole(parts, 1, 252):
        raise wrong("parts", "a whole number from 1 to 252", STRATEGY.says["parts"])
    if not isinstance(largest, int | float) or not 0 < largest <= 1:
        shown = STRATEGY.says["largest_name"]
        raise wrong("largest_name", "a share above 0 and at most 1", shown)
    reads = top.said.get("reads")
    if reads is not None and not whole(reads, 1, MOST_READ):
        raise wrong("reads", f"a whole number of sessions from 1 to {MOST_READ}", str(MOST_READ))
    within = top.said.get("rows_within")
    if within is not None and not whole(within, 0, MOST_READ):
        raise wrong("rows_within", f"a whole number of sessions from 0 to {MOST_READ}", "5")
    return StrategyFile(
        *(top.name, top.universe, source, identity(source), learns),
        *(parts, float(largest), reads, _tables(top.said.get("tables")), within),
    )


def _tables(said: object) -> Mapping[str, tuple[str, ...]]:
    """The tables a file's top names, each with its columns; none for a file that names none.

    Raises:
        StrategyRefused: `strategy_file.invalid`, or `strategy.table_too_large` with the number
            that is past what a file may read.
    """
    if said is None:
        return MappingProxyType({})
    if (
        not isinstance(said, dict)
        or not said
        or not all(isinstance(name, str) and name for name in said)
        or not all(
            isinstance(columns, list | tuple)
            and columns
            and all(isinstance(one, str) and one for one in columns)
            and len(set(columns)) == len(columns)
            for columns in said.values()
        )
        or len({name.casefold() for name in said}) != len(said)
    ):
        raise wrong("tables", "each kept table with the columns read of it", '{"T": ["score"]}')
    count = sum(map(len, said.values()))
    if len(said) > MOST_TABLES or count > MOST_COLUMNS:
        words = f"it reads {len(said)} tables and {count} columns; a file reads at most"
        raise StrategyRefused(TOO_LARGE, f"{words} {MOST_TABLES} and {MOST_COLUMNS} together")
    return MappingProxyType({name: tuple(columns) for name, columns in said.items()})


STRATEGY: Final = Kind(
    noun="strategy",
    folder="strategies",
    asks="positions",
    says={"parts": "1", "largest_name": "0.05"},
    may_say=MappingProxyType({"reads": None, "tables": "tables", "rows_within": "tables"}),
    fewest=1,  # it is judged by what it earns, whose error says how little a few names tell
    change={
        NO_SCORES: "work from `day.factors`, `day.ranks` and `day.returns`, which every past day "
        "has",
        ANSWER: "answer with a share for each name you hold, none below zero and at most 1 "
        "together: a dict or a pandas Series",
        SHORT: "no file here can hold a short sale: write the rule in your own code and test what "
        'it returned each day with `alphalattice strategy check "<file>.csv"`; or test the long '
        "half alone, in a file of its own that answers the shares above zero, and say in its label "
        "that it is the half",
        BORROWED: "divide a day's shares by their sum where it is above 1, in a file of its own, "
        "and say in its label that nothing is borrowed; or write the rule in your own code and "
        'test what it returned each day with `alphalattice strategy check "<file>.csv"`',
        TOO_LARGE: "name the columns it ranks or weighs by alone, or join them into one table",
        "strategy.table_unknown": "name a table this workspace keeps, or keep one with `analyze "
        "table` and `save_as`",
        "strategy.table_column_unknown": "name a column of numbers the table has",
        "strategy.table_looks_ahead": "name a column whose value was known on its own day; one "
        "that runs ahead is what a score is measured by",
        "strategy.table_known_unsaid": "make it from plain columns of the market's views with the "
        "table's `transform` and `new`; for a column of a file, say it with `known`",
        "strategy.table_rows_twice": "keep one row a company a day in the table",
        "strategy.table_too_many_names": "keep the largest positions of each day, and say so",
        "strategy.table_moved": "run `{noun} check` again: the {noun} is then checked and judged "
        "on the newer rows, as another try",
        "strategy.table_let_go": "ask the table a question by its name, which makes its rows again "
        "by its own steps, then run `{noun} check`",
        "strategy.table_starts_late": "make the table from an earlier day, then run `{noun} check`",
        "strategy.table_misses_members": "give the table its rows of those names on the days they "
        "were on the list, then run `{noun} check`",
        "strategy_set.line_unknown": "vary a line it has, or write each version as a file",
        "strategy_set.value_invalid": "give each line once, its values with commas between: "
        "`names=10,20,30`",
        "strategy_set.file_exists": "rename that file or remove it, then ask again",
        "strategy_judge.list_not_held": "name the list this workspace holds",
        "strategy.table_has_no_recipe": "make the table from a SELECT over the market's views, or "
        "bring what is in the file as a source of data (`plugin new --kind data`)",
    },
    read=read_strategy,
)


def require_past_days(strategy: StrategyFile) -> None:
    """Refuse a file that asks a day for a model's scores, which no past day holds.

    Raises:
        StrategyRefused: `strategy_judge.no_past_scores`, with the first line that asks.
    """
    lines = [
        node.lineno
        for node in ast.walk(ast.parse(strategy.source))
        if isinstance(node, ast.Attribute) and node.attr == "scores"
    ]
    if lines:
        raise StrategyRefused(NO_SCORES, "it asks for `scores`, which no past day has", min(lines))


def checked_shares(
    answer: Iterable[tuple[object, object]], names: Collection[str], held: Mapping[str, float]
) -> dict[str, float]:
    """An answer's shares, each name above zero, once every one is what an answer may be: a share
    of a name on the day's list, or of one the part holds that has left it, which it may keep or
    sell and not buy.

    Raises:
        StrategyRefused: `task_control.strategy_answer_invalid`, naming the first name that is
            not; `task_control.strategy_sells_short` for a share below zero, and
            `task_control.strategy_borrows` for shares above all the money.
    """
    shares: dict[str, float] = {}
    for name, share in answer:
        if not isinstance(name, str) or (name not in names and name not in held):
            raise StrategyRefused(ANSWER, f"{name} is not on the list that day")
        if name in shares:
            raise StrategyRefused(ANSWER, f"{name} has two shares")
        if not isinstance(share, float):
            raise StrategyRefused(ANSWER, f"{name}'s share is {share}, not a number")
        if not math.isfinite(share):
            raise StrategyRefused(ANSWER, f"{name}'s share is {share}, not a finite number")
        if share < 0:
            raise StrategyRefused(SHORT, f"{name}'s share is {share:.4g}, a short sale")
        if name not in names and share > held[name] + _WHOLE:
            raise StrategyRefused(ANSWER, f"{name} has left the list: keep it or sell it")
        shares[name] = share
    total = math.fsum(shares.values())
    if total > 1 + _WHOLE:
        why = f"its shares add up to {total:.4g}, more than all the money"
        raise StrategyRefused(BORROWED, why)
    return {name: share / max(total, 1.0) for name, share in shares.items() if share > 0}


__all__ = [
    "STRATEGY",
    "StrategyFile",
    "checked_shares",
    "read_strategy",
    "require_past_days",
]
