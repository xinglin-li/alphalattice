"""Which columns of a person's table hold what an account was worth or returned, and why the
others hold neither.

A backtest writes the account among much else: the price it traded, its signal, a benchmark. A
person who tried several versions writes a column for each, under names of their own. Every column
that holds a worth or a return is one of them, and is read; each other one has its reason.

A column's words say what it is, where it has any that do, and its first rows say the rest: a
return moves to both sides of zero and has no run, and a worth is above zero and runs. One that
never lost is told as a return by the size of those beside it.

Money paid into an account and taken out of it is no gain. A column that holds it is found by its
name (`flows`), so a check of what the account returned can name the payment column.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from itertools import pairwise
from math import isfinite
from statistics import fmean, median
from typing import Any, Final, Literal, NamedTuple

type Why = Literal["BESIDE", "NOT_ITS_OWN", "NO_NUMBER", "OTHER_FORM", "NEITHER", "NOT_ASKED"]
"""Why a column is not read: its name says it is what an account is set beside, or something else
of a backtest's; it holds no number; another column says the same in another form, or whose it is;
its numbers are neither a worth nor a return; or the question named others."""

WORTHS: Final = frozenset({"equity", "worth", "nav", "balance", "value"})
"""The words of a column that says what an account was worth."""
RETURNS: Final = frozenset({"return", "returns", "ret", "rets", "pnl"})
"""The words of one that says what it returned."""
_WHOSE: Final = frozenset({"strategy", "strat", "portfolio", "net"})
"""The words that say a column is the account's own."""
_BESIDE: Final = frozenset({"benchmark", "bench", "spy", "bh", "buyhold"})
_BESIDE_ALONE: Final = frozenset({"market", "index", "hold", "buy", "and", "mkt"})
_ELSE: Final = frozenset({"gross", "cum", "cumulative", "drawdown", "position", "underlying"})
_ELSE_ALONE: Final = frozenset(
    {"asset", "signal", "price", "close", "open", "high", "low", "volume", "cash", "holdings"}
    | {"dividend", "dividends", "split", "splits", "ratio"}
    | {"exposure", "turnover", "trades", "shares", "weight", "leverage", "cost", "costs", "fees"}
)
"""What a column is of, where it is not the account: a word that says so wherever it stands, and
one that says so only where no other word names a version, as `market` in `market_return` and not in
`market_neutral`."""
_DEPOSITED: Final = frozenset({"deposit", "deposits", "deposited"})
_WITHDRAWN: Final = frozenset({"withdraw", "withdrawal", "withdrawals", "withdrawn"})
_PAID_IN: Final = _DEPOSITED | frozenset(
    {"contribution", "contributions", "flow", "flows", "inflow", "inflows", "cashflow", "cashflows"}
)
_TAKEN_OUT: Final = _WITHDRAWN | {"outflow", "outflows"}
_CURRENCIES: Final = frozenset(
    {"usd", "eur", "gbp", "jpy", "chf", "cad", "aud", "cny", "cnh", "rmb", "hkd", "twd", "sgd"}
    | {"krw", "inr", "mxn", "brl", "nzd", "sek", "nok", "dkk", "pln", "czk", "huf", "ils", "zar"}
    | {"rub", "thb", "idr", "myr", "php", "vnd", "aed", "sar", "clp", "cop", "ars", "egp", "pkr"}
)
"""The currencies a column's name can say; one that is a word of its own, as `try`, is left out."""
_CURRENCIES_CHINESE: Final = {"人民币": "CNY", "美元": "USD", "港元": "HKD", "欧元": "EUR"}
_OF_MONEY: Final = _CURRENCIES | {
    *("net", "cash", "external", "capital", "money", "amount", "total", "account", "value")
}
"""The words of a column of money paid into an account or taken out, and all that may stand beside
them: `cash_flow_usd` is one, `order_flow` names a strategy and `bank_deposits_growth` a signal."""
_BY_TIME: Final = frozenset({"daily", "weekly", "monthly", "yearly"})
"""What may stand beside a deposit or a withdrawal too, and not beside a flow."""
_PAID_IN_CHINESE: Final = ("出入金", "资金进出", "存入", "存款", "转入", "入金")
_TAKEN_OUT_CHINESE: Final = ("取出", "取款", "转出", "提现", "出金")
_OF_MONEY_CHINESE: Final = (
    *("金额", "资金", "账户", "现金", "人民币", "美元", "港元", "每日", "每周", "每月"),
)
"""The same in Chinese, whose names have no words apart: each is looked for in this order, since
`取出金额` is what was taken out and not `出金` between two others."""
_CHINESE: Final = re.compile(r"[\u4e00-\u9fff]")
_PLAIN: Final = frozenset(
    {"day", "daily", "week", "weekly", "month", "monthly", "year", "yearly", "annual", "period"}
    | {"account", "total", "excess", "log", "simple", "pct", "percent", "rate", "my", "trade"}
)
"""The words of an account's column that tell no version from another."""
_PARTS: Final = re.compile(r"[A-Z]?[a-z]+|[A-Z]+")
FIRST_ROWS: Final = 400
"""How many of a table's first rows say what its columns hold."""
_RETURN: Final = 50.0
"""The middle move, in per cent, above which a column holds money and no return, of a month too."""
_SAME_WHOLE: Final = 0.02
"""How far the sum of a day's shares may move, in what they come to, and still be the one whole."""
_ONE_BEGINNING: Final = 0.1
"""How far from the middle one an account may stand on the first day and have begun with it."""
_ALIKE: Final = 5.0
"""How many times larger or smaller the middle move of a version may be than another's."""
_FEW: Final = 2
"""The most columns with no word of an account that are read as accounts whatever they hold: a
table of names has more."""
_TOTAL: Final = 0.5
"""How much less than its rows the steps of a running total vary, at the least."""
_ROWS_TO_TELL: Final = 60
"""From how many rows on that is told."""
_EMPTY: Final = frozenset({"", "nan", "none", "null", "nat"})


class Accounts(NamedTuple):
    """The columns that hold an account each, and why each other one is not read."""

    read: tuple[str, ...]
    left: Mapping[str, Why]


def words_of(head: str) -> frozenset[str]:
    """The words a column's name is made of."""
    return frozenset(word.lower() for word in _PARTS.findall(head))


def is_named_a_return(head: str) -> bool:
    """Whether a column's name says that it holds returns, and no running total of them."""
    said = words_of(head)
    return bool(said & RETURNS - {"pnl"}) and not said & {"cum", "cumulative", "total", "acc"}


def currency_of(said: str) -> str | None:
    """The one currency that a column's name or a statement's line gives, `USD`; None where it
    gives none, or several."""
    codes = {word.upper() for word in words_of(said) & _CURRENCIES}
    codes |= {code for word, code in _CURRENCIES_CHINESE.items() if word in said}
    codes = {"CNY" if code == "RMB" else code for code in codes}
    return next(iter(codes)) if len(codes) == 1 else None


def flows(heads: Sequence[str]) -> dict[str, int]:
    """The columns that hold money paid into an account or taken out of it, by their names, each
    with the sign its numbers have where all are above zero."""
    return {head: sign for head in heads if (sign := _paid(head))}


def _paid(head: str) -> int:
    """Whether a column's name says, and says nothing else, that it holds money paid in, 1, or
    taken out, -1; else 0."""
    paid_in, taken_out = (
        any(word in head for word in words) for words in (_PAID_IN_CHINESE, _TAKEN_OUT_CHINESE)
    )
    for word in (*_PAID_IN_CHINESE, *_TAKEN_OUT_CHINESE, *_OF_MONEY_CHINESE):
        head = head.replace(word, " ")
    said = words_of(head)
    beside = _OF_MONEY | (_BY_TIME if said & (_DEPOSITED | _WITHDRAWN) else frozenset())
    if _CHINESE.search(head) or not said <= _PAID_IN | _TAKEN_OUT | beside:
        return 0
    if paid_in or said & _PAID_IN:
        return 1
    return -1 if taken_out or said & _TAKEN_OUT else 0


def named_account(heads: Sequence[str]) -> str | None:
    """The column that says by its name how an account did, the likeliest word first."""
    own = [head for head in heads if _said_otherwise(head) is None and _worded(head)]
    return next(iter(_by_their_names(own)), None)


def accounts(cells: Mapping[str, Sequence[Any]]) -> Accounts:
    """Tell the accounts among a table's columns, its days and names left out, by their names and
    their first rows. A table with no rows yet is told by its names alone. None is read of a table
    that holds a column for each name: shares held by day, or prices."""
    left: dict[str, Why] = {head: why for head in cells if (why := _said_otherwise(head))}
    own = [head for head in cells if head not in left]
    if not any(len(column) for column in cells.values()):
        read = _by_their_names(own) if len(cells) <= _FEW or named_account(own) else []
        return Accounts(tuple(read), left | {one: "OTHER_FORM" for one in own if one not in read})
    held = {head: numbers for head, column in cells.items() if (numbers := _numbers(column))}
    told = {head: held[head] for head in own if head in held}
    shares = _shares([one for head, one in held.items() if not _worded(head)])
    if not (read := _by_their_rows(told, shares=shares)):
        # a column that says it is the account's is refused by its name, never passed over
        read = [one for one in own if _worded(one)] or (
            [*told] if len(cells) <= _FEW and not shares else []
        )
    for head in own:
        if head not in read:
            form = _form(head, told[head]) if head in told else None
            left[head] = "OTHER_FORM" if form else "NEITHER" if head in told else "NO_NUMBER"
    return Accounts(tuple(read), {head: left[head] for head in cells if head in left})


def _said_otherwise(head: str) -> Why | None:
    """What a column's name says it is of, where that is not the account."""
    said = words_of(head)
    plain = said - RETURNS - WORTHS
    if said & _BESIDE or (plain and plain <= _BESIDE_ALONE):
        return "BESIDE"
    if said & _ELSE or flows([head]) or (plain and plain <= _ELSE_ALONE | _BESIDE_ALONE):
        return "NOT_ITS_OWN"
    return None


def _by_their_names(heads: Sequence[str]) -> list[str]:
    """The accounts of a table without a row, by the likeliest word any of its names holds."""
    for words in (WORTHS, RETURNS, _WHOSE):
        if worded := [head for head in heads if words_of(head) & words]:
            return _whose_own(worded)
    return [*heads] if len(heads) <= _FEW else []


def _by_their_rows(told: Mapping[str, list[float]], *, shares: bool) -> list[str]:
    """The accounts by what each holds. Where a column says what the account was worth, those that
    begin with it are versions, and so is a return whose name tells a version that no worth's does;
    else every return is one; else every worth, of a few, or of many that begin together. Where the
    columns are `shares`, only one whose name says so is one."""
    forms = {
        head: form
        for head, one in told.items()
        if (_worded(head) or not shares) and (form := _form(head, one))
    }
    worths = [head for head, form in forms.items() if form == "WORTH"]
    returns = [head for head, form in forms.items() if form == "RETURN"]
    if named := [head for head in worths if words_of(head) & WORTHS]:
        level = told[named[0]][0]
        read = [one for one in worths if one in named or _begins_with(told[one][0], level)]
        known = {_version(one) for one in read}
        others = [one for one in returns if _worded(one) and _version(one)]
        others = [one for one in others if _version(one) not in known]
        return [one for one in told if one in read or one in others]
    if returns:
        size = median(_middle(told[head]) for head in returns)
        never_lost = {
            head
            for head, one in told.items()
            if head not in forms and min(one) >= 0 and not _runs(one)
            if size / _ALIKE <= _middle(one) <= size * _ALIKE
        }
        return _whose_own([head for head in told if head in never_lost or head in returns])
    if not worths:
        return []
    level = median(told[head][0] for head in worths)
    alike = [one for one in worths if _worded(one) or _begins_with(told[one][0], level)]
    return (
        worths if len(told) <= _FEW else alike if len(alike) > 1 or any(map(_worded, alike)) else []
    )


def _begins_with(first: float, level: float) -> bool:
    return abs(first - level) <= _ONE_BEGINNING * level


def _version(head: str) -> tuple[str, ...]:
    """What a name says beyond that its column is an account's, in its own order: the version it is
    of. A rule that enters after 5 days and leaves after 20 is not one of 20 and 5."""
    said = (word.lower() for word in re.findall(rf"{_PARTS.pattern}|\d+", head))
    return tuple(word for word in said if word not in RETURNS | WORTHS | _WHOSE | _PLAIN)


def _worded(head: str) -> bool:
    return bool(words_of(head) & (WORTHS | RETURNS | _WHOSE))


def _whose_own(heads: Sequence[str]) -> list[str]:
    """Where a name says whose return it holds, one that says `return` and no more is another's:
    of the share that was traded, most often."""
    if not any(words_of(head) & _WHOSE for head in heads):
        return [*heads]
    return [head for head in heads if words_of(head) - RETURNS or not words_of(head)]


def _form(head: str, told: Sequence[float]) -> Literal["WORTH", "RETURN"] | None:
    """What a column's numbers can be: a worth, a return, or neither. A few rows may run on by
    chance, or not: there the name says it, where it has a word that does."""
    said, few = words_of(head), len(told) < _ROWS_TO_TELL
    by_name = said & WORTHS and median(told) > _RETURN
    if min(told) > 0 and (_runs(told) or by_name) and not said & RETURNS:
        return "WORTH"
    # Returns marked at a smoothed price go on a little too, and a total far more.
    if _runs(told, 1.0 if few else _TOTAL) and not (few and is_named_a_return(head)):
        return None
    if _middle(told) > _RETURN:
        return None
    if min(told) < 0 < max(told) or not any(told) or said & (RETURNS | _WHOSE):
        return "RETURN"
    return None


def _shares(columns: Sequence[Sequence[float]]) -> bool:
    """Whether several columns are the shares a book holds by day: they come to the same whole each
    day, or to no more than all of its money."""
    rows = [*zip(*columns, strict=True)]
    if len(columns) < _FEW or len(rows) < _FEW:
        return False
    sums, size = [sum(row) for row in rows], max(sum(map(abs, row)) for row in rows)
    whole = max(sums) - min(sums) <= _SAME_WHOLE * size
    return size > 0 and (whole or (min(map(min, columns)) >= 0 and size <= 1 + _SAME_WHOLE))


def _runs(told: Sequence[float], slack: float = 1.0) -> bool:
    """Whether a column goes on from where it stood, as a worth does and a return does not: its
    steps vary less than its rows, by `slack`."""
    if len(told) < _FEW + 1:
        return False
    moves, spread = _spread([after - one for one, after in pairwise(told)]), _spread(told)
    return moves < slack * spread and spread > (1e-9 * max(map(abs, told))) ** 2


def _spread(told: Sequence[float]) -> float:
    middle = fmean(told)
    return fmean((one - middle) ** 2 for one in told)


def _middle(told: Sequence[float]) -> float:
    return median([abs(one) for one in told if one] or [0.0])


def _numbers(cells: Sequence[Any]) -> list[float]:
    """A column's numbers in its first rows, an empty cell as nothing gained; none where a cell is
    no number, or every one is empty."""
    said = ["" if one is None else str(one).strip() for one in cells[:FIRST_ROWS]]
    if all(cell.lower() in _EMPTY for cell in said):
        return []
    try:
        told = [
            0.0 if cell.lower() in _EMPTY else float(cell.rstrip("%").replace(",", ""))
            for cell in said
        ]
    except ValueError:
        return []
    return told if all(map(isfinite, told)) else []


__all__ = [
    "FIRST_ROWS",
    "RETURNS",
    "WORTHS",
    "Accounts",
    "Why",
    "accounts",
    "currency_of",
    "flows",
    "is_named_a_return",
    "named_account",
    "words_of",
]
