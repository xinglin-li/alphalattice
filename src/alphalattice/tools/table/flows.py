"""Money a person put into an account or took out of it, left aside from what the account returned.

A broker's statement says what the account was worth and, on lines of their own or in a column,
what was paid in and taken out. Read as a plain curve a deposit is a gain and a withdrawal a loss.
So what each row returned is worked out on the money that was there before it: the worth without
the row's own flow, over the worth of the row before. Put on each other these are the account's
time-weighted return, which no deposit moves. When a payment came between two rows is not in the
file, so each is worked both ways, and what the two come to is told with it.

A dividend, interest, a fee or a tax is the account's own and stays in. What a payment is taken
from must be known: one without an amount, one told twice in ways that do not agree, one on a day
the file gives no worth for, and one that the worth beside it does not bear out are each refused.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from typing import Any, Final, NamedTuple

import numpy as np

from alphalattice.foundation.data_layer.account_columns import currency_of, words_of
from alphalattice.foundation.data_layer.account_columns import flows as flows_among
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
_CURRENCY: Final = frozenset({"currency", "ccy", "币种", "货币"})
"""What a column goes by that has the currency of each row's money."""
_CENT: Final = 0.005
_UNFIT: Final = 1.5
"""A payment that makes a leap so many times larger than it was is not of that day."""


class Foreign(NamedTuple):
    """A payment in another currency than what the account was worth."""

    row: int
    currency: str
    amount: float


@dataclass(frozen=True, slots=True)
class Flows:
    """What came in and what went out, each a sum a row of the file, neither below zero."""

    came: Array
    went: Array
    lines: Array
    """The rows that are of the flow alone, as a statement has a line for each."""
    told_by: tuple[str, ...] = ()
    """The file's columns that tell of it."""
    from_elsewhere: bool = False
    """Whether some of it was moved in from another account."""
    beside: Flows | None = None
    """The same payments as the file's lines tell them, where its columns tell of some too."""
    foreign: tuple[Foreign, ...] = ()
    currency: str | None = None
    """What the account's worth is in, where a payment is in another and the file says."""
    net: bool = False
    """Whether only what came less what went is told."""


def names_payments(columns: Mapping[str, TableColumn], account: str) -> bool:
    """Whether a file has a column or a line of money put in or taken out. None is read yet, so
    nothing of what they say can be refused."""
    others = {name: one for name, one in columns.items() if name not in {DAY, NAME, account}}
    if flows_among([name for name, one in others.items() if one.number]):
        return True
    words = (one for one in others.values() if not one.number and one.values.dtype.kind != "M")
    return any(np.isfinite(_sign(str(cell))) for one in words for cell in one.values)


def flows_of(columns: Mapping[str, TableColumn], account: str) -> Flows | None:
    """The money that came and went by a file's own columns or lines; None where it names none.
    `account` is its column of worth.

    Raises:
        NotHeld: `table.flows_twice`, two columns tell it and do not agree; `table.flows_unread`,
            a line names such money and no amount stands on it.
    """
    others = {name: one for name, one in columns.items() if name not in {DAY, NAME, account}}
    by_columns = _by_columns(others)
    by_lines = _by_lines(others, by_columns)
    if (first := by_columns or by_lines) is None:
        return None
    currency = _of_the_account(others, account, by_columns, by_lines)
    told = [one for one in (by_columns, by_lines) if one is not None]
    foreign = {
        (one.row, one.currency): one
        for each in told
        for one in each.foreign
        if one.currency != currency
    }
    beside = by_lines if by_columns is not None else None
    return replace(first, beside=beside, foreign=tuple(foreign.values()), currency=currency)


def _by_lines(others: Mapping[str, TableColumn], by_columns: Flows | None) -> Flows | None:
    """What a file's lines say came and went. A line with no amount of its own is read by the
    column of payments on its row; `foreign` holds each whose currency is given."""
    apart = {name: one for name, one in others.items() if name not in flows_among([*others])}
    for name, one in others.items():
        if one.number or one.values.dtype.kind == "M":
            continue
        signs = np.array([_sign(str(cell)) for cell in one.values])
        if not (lines := np.isfinite(signs)).any():
            continue
        head, amounts = _amounts(apart)
        if amounts is None:
            amounts = np.full(len(lines), np.nan)
        unread = lines & ~np.isfinite(amounts)
        if by_columns is not None:
            paid = by_columns.came - by_columns.went
            told = unread & (paid != 0.0)
            signs, amounts = np.where(told, 0.0, signs), np.where(told, paid, amounts)
            unread &= ~told
        if unread.any():
            raise NotHeld("table.flows_unread", asked=name, line=str(one.values[unread][0])[:60])
        by_word = np.where(signs == 0, amounts, signs * np.abs(amounts))
        moved = any(_EITHER.search(str(cell)) for cell in one.values[lines])
        given = _currencies(others)
        foreign = tuple(
            Foreign(int(row), code, float(by_word[row]))
            for row in np.flatnonzero(lines)
            if by_word[row]
            and (
                code := currency_of(head or "")
                or currency_of(str(one.values[row]))
                or given(int(row))
            )
        )
        came, went = _apart(np.where(lines, by_word, 0.0))
        return Flows(came, went, lines, (name,), moved, foreign=foreign)
    return None


def _currencies(others: Mapping[str, TableColumn]) -> Callable[[int], str | None]:
    """What a file's own column of currencies has on a row; None of a file with none."""
    for name, one in others.items():
        if name.strip().casefold() in _CURRENCY and not one.number:
            cells = [str(cell).strip() for cell in one.values]
            return lambda row: currency_of(cells[row].lower()) or cells[row].upper() or None
    return lambda row: None


def account_currency(columns: Mapping[str, TableColumn], account: str) -> str | None:
    """The currency that a file names for its account's worth; None where it names none."""
    others = {name: one for name, one in columns.items() if name != account}
    return _of_the_account(others, account)


def _of_the_account(
    others: Mapping[str, TableColumn], account: str, *told: Flows | None
) -> str | None:
    """What an account's worth is in: by its column's name, else by the one currency of the rows
    that tell of no payment."""
    if (named := currency_of(account)) is not None:
        return named
    paid: Array = np.zeros(len(next(iter(others.values())).values), dtype=np.bool_)
    for one in told:
        if one is not None:
            paid |= (one.came != 0.0) | (one.went != 0.0) | one.lines
    given = _currencies(others)
    every = {given(row) for row in range(len(paid))}
    codes = every if len(every) == 1 else {given(int(row)) for row in np.flatnonzero(~paid)}
    return next(iter(codes)) if len(codes) == 1 else None


def _by_columns(others: Mapping[str, TableColumn]) -> Flows | None:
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
    given = _currencies(others)
    foreign = tuple(
        Foreign(int(row), code, float(one[row] if signs[name] > 0 else -abs(one[row])))
        for name, one in told.items()
        for row in np.flatnonzero(one)
        if (code := currency_of(name) or given(int(row)))
    )
    nets = [came - went for came, went in ways]
    apart = any(not np.allclose(one, nets[0], atol=0.01) for one in nets[1:])
    if apart and len({one.currency for one in foreign}) < 2:
        raise NotHeld("table.flows_twice", columns=[*told])
    if not ways or not (ways[0][0].any() or ways[0][1].any()):
        return None
    lines: Array = np.zeros(len(ways[0][0]), dtype=np.bool_)
    return Flows(*ways[0], lines, tuple(told), foreign=foreign, net=not gross)


def _apart(paid: Array) -> tuple[Array, Array]:
    """What came in and what went out of one number a row, below zero where it went out."""
    return np.maximum(paid, 0.0), np.maximum(-paid, 0.0)


def left_aside(
    columns: Mapping[str, TableColumn],
    account: str,
    flows: Flows,
    *,
    before: bool = False,
) -> tuple[dict[str, TableColumn], dict[str, Any]]:
    """The file a row a day, its account's worth as it would have grown with no money put in or
    taken out, and without the days that have lines of such money alone; and how much came and
    went, on how many days, and what the account gained in money beside that.

    When a payment came between two worths the file does not say, unless a line's worth is that of
    the line before it with the payment alone. So there are two readings, as if each came `before`
    its row's move and as if after it. They are no bounds: what the account did in between is not
    in the file. A payment of the first day the file gives a worth for is in that worth, and
    leaves nothing open. `doubt` stands where the file tells no one return: `CURRENCY`, a payment
    is in another currency than the worth and none is left aside; `SOURCES`, the file's columns
    and its lines tell payments that do not come to the same.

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
    seen = np.where(np.isfinite(worth), np.arange(len(worth)), -1)
    ends = np.maximum.reduceat(seen, first)  # what the day ended at
    known = ends >= 0
    held = worth[ends[known]]
    doubt: dict[str, Any] = {}
    gross: dict[str, Any] = {}
    begun = every[known][0]
    flows = replace(flows, foreign=tuple(o for o in flows.foreign if days[o.row] > begun))
    if flows.foreign:
        doubt = {
            "why": "CURRENCY",
            "account": flows.currency,
            "payments": [
                {"day": str(days[one.row]), "currency": one.currency, "amount": one.amount}
                for one in flows.foreign
            ],
        }
        none = np.zeros(len(days))
        flows = replace(flows, came=none, went=none, beside=None)
    elif flows.beside is not None:
        flows, doubt, gross = _held_against(flows, flows.beside, every, order, first, known, held)
    put_in, taken = (np.add.reduceat(one[order], first) for one in (flows.came, flows.went))
    paid, moved = put_in - taken, (put_in != 0.0) | (taken != 0.0)
    alone = np.add.reduceat((~flows.lines[order]).astype(int), first) == 0
    started = np.cumsum(known) > 0
    if (bare := np.flatnonzero(moved & ~known & started)).size:
        day = int(bare[0])
        sums = {"paid_in": float(put_in[day]), "taken_out": float(taken[day])}
        raise NotHeld("table.flow_without_worth", day=str(every[day]), **sums)
    came = paid[known][1:]
    points, *between = _points(worth, flows.came[order], flows.went[order], ends[known])
    at = days[order][points]
    readings = _moves(at, worth[points], between[0] - between[1])
    path = held[0] * np.cumprod(np.r_[1.0, readings[0 if before else 1]])
    grown = path[np.searchsorted(points, ends[known])]
    said = {
        "put_in": round(float(put_in[known][1:].sum()), 2),
        "taken_out": round(float(taken[known][1:].sum()), 2),
        "days": int(np.count_nonzero(moved[known][1:])),
        "gained": round(float(held[-1] - held[0] - came.sum()), 2),
        "from_elsewhere": flows.from_elsewhere,
        "first": str(at[0]),
        "last": str(at[-1]),
        "worth": [float(worth[points[0]]), float(worth[points[-1]])],
        "paid_before_its_move": round(float(np.prod(readings[0])) - 1.0, 6),
        "paid_after_its_move": round(float(np.prod(readings[1])) - 1.0, 6),
        "moves_apart": float(np.abs(readings[0] - readings[1]).sum()),
        **({"gross_apart": gross} if gross else {}),
        **({"doubt": doubt} if doubt else {}),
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


def _points(worth: Array, came: Array, went: Array, ends: Array) -> tuple[Array, Array, Array]:
    """The rows a worth is followed over, each day's last among them, and what came and what went
    between each and the one before. A line whose worth is the last one with its payment alone says
    when that came, so the worth on both sides of it is a point of its own."""
    rows = np.flatnonzero(np.isfinite(worth))
    into, out = np.cumsum(came), np.cumsum(went)
    step_in, step_out = (np.diff(one[rows]) for one in (into, out))
    one_way = (step_in != 0.0) != (step_out != 0.0)
    alone = one_way & (np.abs(np.diff(worth[rows]) - step_in + step_out) <= _CENT)
    points = np.unique(np.concatenate([ends, rows[1:][alone], rows[:-1][alone]]))
    points = points[points >= ends[0]]
    return points, np.diff(into[points]), np.diff(out[points])


def _held_against(
    by_columns: Flows,
    by_lines: Flows,
    every: Array,
    order: Array,
    first: Array,
    known: Array,
    held: Array,
) -> tuple[Flows, dict[str, Any], dict[str, Any]]:
    """The one of a file's two tellings of its payments that explains more of the leaps in its
    worth, and on which days the other does not come to the same, to the cent. Where they do on
    every day the lines are counted, which have each payment, and the days are told on which the
    columns have other sums of what came and what went."""
    both = (by_columns, by_lines)
    came, went = (
        [np.add.reduceat(getattr(one, way)[order], first) for one in both]
        for way in ("came", "went")
    )
    nets = [into - out for into, out in zip(came, went, strict=True)]
    after = np.cumsum(known) - known > 0  # what was paid by the first worth is in it
    apart = np.abs(nets[0] - nets[1]) * after
    if not (days := np.flatnonzero(apart > _CENT)).size:
        other = np.flatnonzero(after & (np.abs(came[0] - came[1]) > _CENT))
        if by_columns.net or not other.size:
            return by_lines, {}, {}
        sums = [
            [round(float(one[other].sum()), 2) for one in both_ways]
            for both_ways in zip(came, went, strict=True)
        ]
        return (
            by_lines,
            {},
            {"days": [str(day) for day in every[other]], "columns": sums[0], "lines": sums[1]},
        )
    unexplained = [float(np.abs(np.diff(held) - one[known][1:]).sum()) for one in nets]
    at = int(unexplained[1] < unexplained[0])
    return (
        both[at],
        {
            "why": "SOURCES",
            "counted": [*both[at].told_by],
            "other": [*both[1 - at].told_by],
            "days": [str(day) for day in every[days]],
            "apart": round(float(apart[days].sum()), 2),
        },
        {},
    )


def _moves(days: Array, held: Array, paid: Array) -> tuple[Array, Array]:
    """What a dollar held came to from row to row, as if a row's payment came before its move and
    as if after it."""
    after, plain = (held[1:] - paid) / held[:-1], held[1:] / held[:-1]
    far = _far(days, plain - 1.0, plain[paid == 0.0] - 1.0)
    odd = ~(after > 0) | (
        (np.abs(after - 1.0) > far) & (np.abs(after - 1.0) > _UNFIT * np.abs(plain - 1.0))
    )
    if (unfit := np.flatnonzero(odd & (paid != 0.0))).size:
        row = int(unfit[0])
        beside = {"before": float(held[row]), "after": float(held[row + 1])}
        raise NotHeld("table.flows_unfit", day=str(days[row + 1]), paid=float(paid[row]), **beside)
    there = held[:-1] + paid  # more than all of it was taken out only after it had grown
    return np.divide(held[1:], there, out=after.copy(), where=there > 0), after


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


def _amounts(others: Mapping[str, TableColumn]) -> tuple[str | None, Array | None]:
    """How much each line is of, and by which column: by its name, or the only one of numbers."""
    numbers = {name: one for name, one in others.items() if one.number}
    named = [name for word in _AMOUNT for name in numbers if word in name.casefold()]
    chosen = next(iter(named), next(iter(numbers)) if len(numbers) == 1 else None)
    return chosen, None if chosen is None else numbers[chosen].values.astype(np.float64)


__all__ = ["Flows", "account_currency", "flows_of", "leaps", "left_aside", "names_payments"]
