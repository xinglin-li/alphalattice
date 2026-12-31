"""Money a person put into an account or took out of it, left aside from what the account returned.

A broker's statement says what the account was worth and, on lines of their own or in a column,
what was paid in and taken out. Read as a plain curve a deposit is a gain and a withdrawal a loss.
So what each row returned is worked out on the money that was there before it: the worth without
the row's own flow, over the worth of the row before. Put on each other these are the account's
time-weighted return, which no deposit moves.

A dividend, interest, a fee or a tax is the account's own and stays in. What a payment is taken
from must be known: one without an amount, one told twice in ways that do not agree, one on a day
the file gives no worth for, and one that the worth beside it does not bear out are each refused.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any, Final

import numpy as np

from alphalattice.foundation.data_layer.account_columns import flows as flows_among
from alphalattice.foundation.data_layer.account_columns import words_of
from alphalattice.protocols.plugin_contract.readers import NotHeld, TableColumn

from .curve import LEAPS, swing
from .frame import DAY, NAME, Array

_IN: Final = re.compile(
    r"deposit|contribut|\bin(flow|coming)|(transfer\w*|cash|wire|money|paid) in\b"
    r"|存入|转入|入金|汇入|充值",
    re.IGNORECASE,
)
_OUT: Final = re.compile(
    r"withdr[ae]w|\bout(flow|going)|(transfer\w*|cash|wire|money|paid) out\b"
    r"|取出|转出|出金|汇出|提现|支取",
    re.IGNORECASE,
)
_EITHER: Final = re.compile(r"\btransfer|转账", re.IGNORECASE)
_ITS_OWN: Final = re.compile(
    r"dividend|interest|fee|tax|commission|month|balance|股息|分红|利息|费|税", re.IGNORECASE
)
"""What a line is of, where it is no money from outside or to it, whatever else it says."""
_NET: Final = frozenset({"flow", "flows", "cashflow", "cashflows"})
"""The words of a column that holds both, what was taken out below zero."""
_AMOUNT: Final = ("amount", "sum", "金额", "value", "cash")
"""What a column of amounts goes by, the likeliest first."""
_UNFIT: Final = 1.5
"""A payment that makes a leap so many times larger than it was is not of that day."""


@dataclass(frozen=True, slots=True)
class Flows:
    """What came in and what went out, each a sum a row of the file, neither below zero."""

    came: Array
    went: Array
    lines: Array
    """The rows that are of the flow alone, as a statement has a line for each."""
    from_elsewhere: bool = False
    """Whether some of it was moved in from another account."""


def flows_of(columns: Mapping[str, TableColumn], account: str) -> Flows | None:
    """The money that came and went by a file's own columns or lines; None where it names none.
    `account` is its column of worth.

    Raises:
        NotHeld: `table.flows_twice`, two columns tell it and do not agree; `table.flows_unread`,
            a line names such money and no amount stands on it.
    """
    others = {name: one for name, one in columns.items() if name not in {DAY, NAME, account}}
    if (both := _by_columns(others)) is not None:
        return Flows(*both, np.zeros(len(both[0]), dtype=np.bool_))
    for name, one in others.items():
        if one.number or one.values.dtype.kind == "M":
            continue
        signs = np.array([_sign(str(cell)) for cell in one.values])
        if not (lines := np.isfinite(signs)).any():
            continue
        amounts = _amounts(others)
        unread = lines if amounts is None else lines & ~np.isfinite(amounts)
        if amounts is None or unread.any():
            raise NotHeld("table.flows_unread", asked=name, line=str(one.values[unread][0])[:60])
        by_word = np.where(signs == 0, amounts, signs * np.abs(amounts))
        moved = any(_EITHER.search(str(cell)) for cell in one.values[lines])
        return Flows(*_apart(np.where(lines, by_word, 0.0)), lines, moved)
    return None


def _by_columns(others: Mapping[str, TableColumn]) -> tuple[Array, Array] | None:
    """What the columns of such money say came in and went out, once: a net column beside the gross
    ones that make it is the same money, told by the gross ones. None where no column has any."""
    signs = flows_among([name for name, one in others.items() if one.number])
    told = {name: np.nan_to_num(others[name].values.astype(np.float64)) for name in signs}
    net = [one for name, one in told.items() if words_of(name) & _NET]
    gross = {name: one for name, one in told.items() if not words_of(name) & _NET}
    ways = [_apart(one) for one in net]
    if gross:
        rows = np.zeros(len(next(iter(gross.values()))))
        came = sum((one for name, one in gross.items() if signs[name] > 0), rows)
        went = sum((np.abs(one) for name, one in gross.items() if signs[name] < 0), rows)
        ways.insert(0, (came, went))
    nets = [came - went for came, went in ways]
    if any(not np.allclose(one, nets[0], atol=0.01) for one in nets[1:]):
        raise NotHeld("table.flows_twice", columns=[*told])
    return next((both for both in ways[:1] if both[0].any() or both[1].any()), None)


def _apart(paid: Array) -> tuple[Array, Array]:
    """What came in and what went out of one number a row, below zero where it went out."""
    return np.maximum(paid, 0.0), np.maximum(-paid, 0.0)


def left_aside(
    columns: Mapping[str, TableColumn], account: str, flows: Flows
) -> tuple[dict[str, TableColumn], dict[str, Any]]:
    """The file a row a day, its account's worth as it would have grown with no money put in or
    taken out, and without the days that have lines of such money alone; and how much came and
    went, on how many days, and what the account gained in money beside that.

    Raises:
        NotHeld: `table.flow_without_worth`, money moved on a day the file gives no worth for;
            `table.flows_unfit`, the worth beside a payment does not bear it out.
    """
    days = columns[DAY].values.astype("datetime64[D]")
    order = np.arange(len(days))
    if len(days) > 1 and days[0] > days[-1]:
        order = order[::-1]  # the newest line first, as many brokers write it
    order = order[~np.isnat(days[order])]
    order = order[np.argsort(days[order], kind="stable")]
    worth = columns[account].values.astype(np.float64)[order]
    every, first = np.unique(days[order], return_index=True)
    put_in, taken = (np.add.reduceat(one[order], first) for one in (flows.came, flows.went))
    paid, moved = put_in - taken, (put_in != 0.0) | (taken != 0.0)
    alone = np.add.reduceat((~flows.lines[order]).astype(int), first) == 0
    seen = np.where(np.isfinite(worth), np.arange(len(worth)), -1)
    ends = np.maximum.reduceat(seen, first)  # what the day ended at
    known = ends >= 0
    started = np.cumsum(known) > 0
    if (bare := np.flatnonzero(moved & ~known & started)).size:
        day = int(bare[0])
        sums = {"paid_in": float(put_in[day]), "taken_out": float(taken[day])}
        raise NotHeld("table.flow_without_worth", day=str(every[day]), **sums)
    held, came = worth[ends[known]], paid[known][1:]
    grown = held[0] * np.cumprod(np.r_[1.0, _moves(every[known], held, came)])
    said = {
        "put_in": round(float(put_in[known][1:].sum()), 2),
        "taken_out": round(float(taken[known][1:].sum()), 2),
        "days": int(np.count_nonzero(moved[known][1:])),
        "gained": round(float(held[-1] - held[0] - came.sum()), 2),
        "from_elsewhere": flows.from_elsewhere,
    }
    last, told = order[ends][known], flows_among([*columns])
    out = {
        name: replace(one, values=one.values[last])
        for name, one in columns.items()
        if name not in told
    }
    out[account] = replace(out[account], values=grown)
    kept = ~alone[known] if (~alone[known]).sum() > 1 else np.ones(len(held), dtype=np.bool_)
    return {name: replace(one, values=one.values[kept]) for name, one in out.items()}, said


def _moves(days: Array, held: Array, came: Array) -> Array:
    """What a dollar held came to from row to row, a row's worth told after its own payment."""
    moves, plain = (held[1:] - came) / held[:-1], held[1:] / held[:-1]
    far = _far(days, plain - 1.0, plain[came == 0.0] - 1.0)
    odd = ~(moves > 0) | (
        (np.abs(moves - 1.0) > far) & (np.abs(moves - 1.0) > _UNFIT * np.abs(plain - 1.0))
    )
    if (unfit := np.flatnonzero(odd & (came != 0.0))).size:
        row = int(unfit[0])
        beside = {"before": float(held[row]), "after": float(held[row + 1])}
        raise NotHeld("table.flows_unfit", day=str(days[row + 1]), paid=float(came[row]), **beside)
    return np.asarray(moves)


def _far(days: Array, moves: Array, usual: Array) -> Array:
    """How far a move from row to row is a leap: beyond any an account so held would make."""
    apart = np.diff(days).astype("timedelta64[D]").astype(int)
    middle = max(1.0, float(np.median(apart)))
    least, many = LEAPS["DAY" if middle <= 4 else "WEEK" if middle <= 10 else "MONTH"]
    wide = np.sqrt(np.maximum(1.0, apart / middle))
    return np.asarray(np.maximum(least, many * swing(usual)) * wide * np.ones(len(moves)))


def leaps(columns: Mapping[str, TableColumn], account: str) -> list[str]:
    """The days on which what an account was worth moved as on none of its others: money put in or
    taken out moves it so, and a file that tells of none may still have had it."""
    worth, days = columns[account].values.astype(np.float64), columns[DAY].values
    known = np.isfinite(worth) & (worth > 0)
    days = days[known].astype("datetime64[D]")
    order = np.argsort(days, kind="stable")
    held = worth[known][order]
    if len(held) < 3:
        return []
    moves = held[1:] / held[:-1] - 1.0
    return [str(day) for day in days[order][1:][np.abs(moves) > _far(days[order], moves, moves)]]


def _sign(line: str) -> float:
    """Whether a line is of money that came in, 1, or went out, -1; 0 where its amount says which,
    and NaN where it is of neither."""
    if _ITS_OWN.search(line):
        return np.nan
    if _OUT.search(line):
        return -1.0
    if _IN.search(line):
        return 1.0
    return 0.0 if _EITHER.search(line) else np.nan


def _amounts(others: Mapping[str, TableColumn]) -> Array | None:
    """How much each line is of: by the column's name, or the only one of numbers."""
    numbers = {name: one for name, one in others.items() if one.number}
    named = [name for word in _AMOUNT for name in numbers if word in name.casefold()]
    chosen = next(iter(named), next(iter(numbers)) if len(numbers) == 1 else None)
    return None if chosen is None else numbers[chosen].values.astype(np.float64)


__all__ = ["Flows", "flows_of", "leaps", "left_aside"]
