"""A strategy's file: what it says at its top, and what its answer may be.

It answers `positions(day)`, and says how many `parts` its money is in and how much of the whole
book one name may be (`largest_name`). It may say how many sessions of a name it `reads`, and is
then shown a day without the names that have traded for fewer. The mould it shares with every
other file is `authored_file`.

An answer is a share of the part for each name (`checked_shares`): a finite number, not below
zero, for names on the list that day, together at most the whole part. What it does not hand out
stays cash. No name may be more of the whole book than the file's own limit, all its parts
together: what is above it is cut and spread over the part's other names, and what fits nowhere
stays cash too (`within_limit`). Judging a strategy and running it both ask here.
"""

from __future__ import annotations

import ast
import math
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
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
from alphalattice.control.task_control.strategy_guard import ANSWER, StrategyRefused

NO_SCORES = "strategy_judge.no_past_scores"
MOST_READ: Final = 253
"""The most sessions a day shows of a name: the closes its 252 returns are made of."""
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

    @property
    def kind(self) -> Kind[StrategyFile]:
        """A strategy."""
        return STRATEGY


@dataclass(frozen=True, slots=True)
class PartShares:
    """A part's shares once the limit on one name holds."""

    shares: Mapping[str, float]
    """What the part holds, each name above zero."""
    cut: Mapping[str, float]
    """Each name the limit held down, with the share that was asked for it: one asked for less may
    have been brought up to it by what others gave up."""

    @property
    def cash(self) -> float:
        """What the part leaves in cash."""
        return max(0.0, 1.0 - math.fsum(self.shares.values()))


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
    return StrategyFile(
        *(top.name, top.universe, source, identity(source), learns),
        *(parts, float(largest), reads),
    )


STRATEGY: Final = Kind(
    noun="strategy",
    folder="strategies",
    asks="positions",
    says={"parts": "1", "largest_name": "0.05"},
    may_say=frozenset({"reads"}),
    change={
        NO_SCORES: "work from `day.factors`, `day.ranks` and `day.returns`, which every past day "
        "has",
        ANSWER: "answer with a share for each name you hold, none below zero and at most 1 "
        "together: a dict or a pandas Series",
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
        StrategyRefused: `task_control.strategy_answer_invalid`, naming the first name or sum
            that is not.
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
            raise StrategyRefused(ANSWER, f"{name}'s share is {share:.4g}, below zero")
        if name not in names and share > held[name] + _WHOLE:
            raise StrategyRefused(ANSWER, f"{name} has left the list: keep it or sell it")
        shares[name] = share
    total = math.fsum(shares.values())
    if total > 1 + _WHOLE:
        raise StrategyRefused(ANSWER, f"its shares add up to {total:.4g}, more than 1")
    return {name: share / max(total, 1.0) for name, share in shares.items() if share > 0}


def within_limit(
    shares: Mapping[str, float],
    *,
    largest_name: float,
    part: float,
    elsewhere: Mapping[str, float],
    departed: Collection[str] = (),
    total: float | None = None,
) -> PartShares:
    """Hold a part's checked shares to the limit on one name across the whole book.

    Args:
        shares: The part's shares (`checked_shares`).
        largest_name: The most one name may be of the whole book.
        part: How much of the whole book this part is.
        elsewhere: What the other parts hold of each name, as shares of the whole book.
        departed: The names that have left the list: none may have more than its own share.
        total: How much of the part all of them are to have together; their own sum when omitted.

    Returns:
        The part's shares. A name past its room keeps the room it has, and what it gave up goes
        to the part's other names in proportion to what each was given, until each is full; the
        rest stays cash.
    """
    limit = {n: max(0.0, largest_name - elsewhere.get(n, 0.0)) / part for n in shares}
    room = limit | {n: min(limit[n], shares[n]) for n in departed if n in shares}
    full, held = set[str](), dict(shares)
    if total is None:
        total = math.fsum(shares.values())
    else:
        spread = total / (math.fsum(shares.values()) or 1.0)
        held = {name: share * spread for name, share in shares.items()}
    while past := {name for name, share in held.items() if name not in full and share > room[name]}:
        full |= past  # each pass fills one more name, so it ends
        free = math.fsum(share for name, share in shares.items() if name not in full)
        left = total - math.fsum(room[name] for name in full)
        held = {
            name: room[name] if name in full else share * left / free
            for name, share in shares.items()
        }
    kept_shares = {name: share for name, share in held.items() if share > 0}
    return PartShares(
        kept_shares, {n: shares[n] for n in shares if n in full and room[n] == limit[n]}
    )


__all__ = [
    "STRATEGY",
    "PartShares",
    "StrategyFile",
    "checked_shares",
    "read_strategy",
    "require_past_days",
    "within_limit",
]
