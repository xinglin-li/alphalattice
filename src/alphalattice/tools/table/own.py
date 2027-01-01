"""One course of days out of a person's own file, where a question takes it in place of a name.

What an account was worth or returned is read as `strategy check` reads it (`curve`). A file of
prices is read by its close: the one with dividends put back in where the file has it, and the
close as it traded beside it. Which column was read, and why each other one was not, is said.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import date
from pathlib import PurePath
from typing import Any, Final

import numpy as np

from alphalattice.foundation.data_layer.account_columns import (
    FIRST_ROWS,
    RETURNS,
    WORTHS,
    accounts,
    words_of,
)
from alphalattice.protocols.plugin_contract.readers import NotHeld, OwnDays, TableColumn

from .curve import SAID, handed_over, on_sessions
from .flows import account_currency, flows_of, leaps, left_aside, names_payments
from .frame import DAY, NAME, Array

_WHOLE: Final = (
    frozenset({"adj", "close"}),
    frozenset({"adjusted", "close"}),
    frozenset({"adjclose"}),
)
"""The words of a close that has its dividends put back in."""
_TRADED_AT: Final = (
    frozenset({"close"}),
    frozenset({"close", "price"}),
    frozenset({"price"}),
    frozenset({"last"}),
)
"""The words of the price it closed at, the likeliest first."""
_BAR: Final = frozenset({"open", "high", "low", "close"})
"""The columns only a file of prices has together."""
_BEARS: Final = (
    ("holdings", ("holding", "position", "持仓")),
    ("fees", ("fee", "commission", "expense", "费")),
    ("dividends", ("dividend", "distribution", "股息", "分红")),
)
"""What bears on what an account made, by the words a file has of it."""
_PAID: Final = frozenset(
    {"paid", "payment", "payments", "invoice", "invoices", "bill", "bills", "billed", "receipt"}
    | {"receipts", "charge", "charges", "charged", "expense", "expenses", "spent", "fee", "fees"}
    | {"cost", "costs", "tax", "taxes"}
)
"""The words of a list of what was paid, which is nothing an account was worth."""
_AFTER: Final = frozenset({"after", "net", "less", "before", "gross"})
_VOLUME: Final = frozenset({"volume"})
_TOLD_FROM: Final = 5e-5
"""From how far apart on, half a hundredth of a point, two readings of a return are told as two."""
_SHOWN: Final = 20
"""The most columns or symbols a refusal names."""


def own_days(
    columns: Mapping[str, TableColumn],
    parts: Sequence[str],
    sessions: Array,
    *,
    asked: str,
    since: date | None = None,
    until: date | None = None,
    before: bool = False,
) -> OwnDays:
    """The one course a file is asked about, on the exchange's sessions.

    Args:
        columns: The file's own, its days under `day` and its symbols under `symbol`.
        parts: What was written after the file's name: a column, a symbol, or what its numbers are.
        sessions: The exchange's, from before the file's first day.
        asked: The file as it was written, for a refusal.
        since: The day a question counts from. An account with payments is read from its last
            worth by then, so none before it is told or leaves anything open.
        until: The last day a question is about. A later row is not read, and has no worth.
        before: Whether an account is worked as if each payment came before its row's move, and not
            after it.

    Raises:
        NotHeld: The file has no days, several columns or symbols could be meant, or its numbers
            are neither prices, a worth nor returns; each with what the file holds.
    """
    if DAY not in columns:
        raise NotHeld("analysis.file_without_days", asked=asked, columns=[*columns][:_SHOWN])
    every = columns[DAY].values.astype("datetime64[D]")
    if until is not None:
        rows_in = every <= np.datetime64(until)
        columns = {name: replace(one, values=one.values[rows_in]) for name, one in columns.items()}
        if not rows_in.any():
            raise NotHeld("analysis.file_too_short", asked=asked, has=0, needs=2)
    columns, column, said = _meant(columns, parts, asked)
    cells = {name: one for name, one in columns.items() if name not in {DAY, NAME}}
    told = accounts({name: one.values[:FIRST_ROWS].tolist() for name, one in cells.items()})
    whole, close = (_first(cells, words) for words in (_WHOLE, _TRADED_AT))
    bars = {word for name in cells for word in words_of(name)} >= _BAR
    of_prices = column is None and (bars or not told.read) and (whole or close) is not None
    if of_prices:
        column, said = whole or close, "worth"
    elif column is None:
        if len(told.read) != 1:
            raise NotHeld(
                "analysis.file_of_several" if told.read else "analysis.file_without_a_course",
                asked=asked,
                columns=[*(told.read or cells)][:_SHOWN],
            )
        column = told.read[0]
    assert column is not None
    if not of_prices and said is None and _is_of_payments(cells[column], column, asked):
        raise NotHeld("analysis.file_of_payments", asked=asked, columns=[column])
    priced = column in {whole, close}
    volume = _first(cells, (_VOLUME,)) if priced and close is not None else None
    beside = {name for name in (close, volume) if priced and name is not None}
    kept = {name: _as_numbers(one) for name, one in columns.items()}
    rows = len(kept[DAY].values)
    money = dict[str, Any]()
    if not priced and _is_worth(kept[column], column, said):
        said = "worth"
        if since is not None and names_payments(kept, column):
            kept = _begun(kept, column, since)
            rows = len(kept[DAY].values)
        if (currency := account_currency(kept, column)) is not None:
            money["currency"] = currency
        if (flows := flows_of(kept, column)) is not None:
            kept, money["flows"] = left_aside(kept, column, flows, before=before)
        elif days := leaps(kept, column):
            money["leaps"] = days
    try:
        held, read = handed_over(kept, column, None, said="worth" if priced else said)
    except NotHeld as error:
        if str(error) != "table.curve_two_readings":
            raise
        raise NotHeld("analysis.file_two_readings", **error.said) from error
    if "as" not in read:
        raise NotHeld("analysis.file_not_numbers", asked=column)
    points = on_sessions(held, sessions)
    days = points[DAY].values.astype("datetime64[D]")
    worth = points[column].values.astype(np.float64)
    if len(days) and not (np.isfinite(worth) & (worth > 0)).all():
        raise NotHeld("table.curve_not_worth", asked=column)
    if len(days) < 2:
        raise NotHeld("analysis.file_too_short", asked=asked, has=len(days), needs=2)
    span = sessions[(sessions >= days[0]) & (sessions <= max(days[-1], np.nanmax(every)))]
    price = _on(span, kept, close, sessions) if priced and close is not None else None
    count = _on(span, kept, volume, sessions) if volume is not None else None
    why = dict(told.left)
    unread = {one["column"] for one in read.get("left_out", ())}
    left = [
        {"column": name, "why": why.get(name, "NOT_ASKED")}
        for name in cells
        if name in unread and name not in beside
    ]
    facts: dict[str, Any] = {
        "column": column,
        "read_as": ("PRICE_WHOLE" if column == whole else "PRICE") if priced else read["as"],
        "a_row_is": read["a_row_is"],
        "rows": rows,
        "rows_empty": read["rows_empty"],
        "first": str(days[0]),
        "last": str(days[-1]),
        **money,
        "silent_of": _silent_of(cells),
        **({"left_out": left} if left else {}),
    }
    at = np.searchsorted(span, days)
    grown = np.full(len(span), np.nan)
    grown[at] = worth / worth[0]
    traded = None if price is None or count is None else price * count
    if "flows" in money and "doubt" not in money["flows"] and _by_timing(money["flows"]):
        every_day = read["a_row_is"] == "DAY" and np.isfinite(grown[span <= days[-1]]).all()
        if not every_day:  # what stands between two rows is more than one day's move
            money["flows"]["doubt"] = {"why": "HOUR"}
    return OwnDays(span, grown, price, traded, facts)


def _by_timing(flows: Mapping[str, Any]) -> bool:
    """Whether an account's moves are others by when its payments came. Two readings may end at
    one return and have gone there by other days, by which a lead and its luck are judged."""
    return bool(flows["moves_apart"] >= _TOLD_FROM)


def _begun(columns: Mapping[str, TableColumn], account: str, since: date) -> dict[str, TableColumn]:
    """The rows from the day of an account's last worth by `since` on; all of them where that
    leaves no two days."""
    days = columns[DAY].values.astype("datetime64[D]")
    valued = days[np.isfinite(columns[account].values.astype(np.float64)) & ~np.isnat(days)]
    if not (by := valued[valued <= np.datetime64(since)]).size or valued.max() <= by.max():
        return dict(columns)
    rows = days >= by.max()
    return {name: replace(one, values=one.values[rows]) for name, one in columns.items()}


def _is_worth(one: TableColumn, name: str, said: str | None) -> bool:
    """Whether a column is what an account was worth: a number above zero on every row that has
    one, whose name says no return."""
    if said is not None or words_of(name) & RETURNS or not one.number:
        return said == "worth"
    values = one.values.astype(np.float64)
    known = values[np.isfinite(values)]
    return len(known) > 0 and bool((known > 0).all())


def _is_of_payments(one: TableColumn, name: str, asked: str) -> bool:
    """Whether a column is what was paid each time, as a list of invoices has it: by its name, or
    by the file's where its own says neither a worth nor a return. What moves to both sides of
    zero, or is said to be after what was paid, is none."""
    words, of_the_file = words_of(name), words_of(PurePath(asked).name) & _PAID
    if words & (RETURNS | _AFTER) or (words & WORTHS and not (words == {"value"} and of_the_file)):
        return False
    values = _as_numbers(one).values
    if values.dtype.kind not in "fiu" or (np.nanmin(values) < 0 < np.nanmax(values)):
        return False
    return bool(words & _PAID or of_the_file or words == {"amount"})


def _silent_of(cells: Mapping[str, TableColumn]) -> list[str]:
    """What bears on a result and the file has no word of, by its columns' names and its lines."""
    told = " ".join(
        [*cells]
        + [
            str(cell)
            for one in cells.values()
            if not one.number and one.values.dtype.kind != "M"
            for cell in set(one.values.tolist())
        ]
    ).casefold()
    return [what for what, words in _BEARS if not any(word in told for word in words)]


def _meant(
    columns: Mapping[str, TableColumn], parts: Sequence[str], asked: str
) -> tuple[Mapping[str, TableColumn], str | None, str | None]:
    """The rows, the column and the word for its numbers that were written after a file's name."""
    symbols = sorted({str(one) for one in columns[NAME].values}) if NAME in columns else []
    by_name = {name.casefold(): name for name in columns if name not in {DAY, NAME}}
    by_symbol = {one.casefold(): one for one in symbols}
    column = said = symbol = None
    for part in parts:
        key = part.casefold()
        if column is None and key in by_name:
            column = by_name[key]
        elif symbol is None and key in by_symbol:
            symbol = by_symbol[key]
        elif said is None and key in SAID:
            said = key
        else:
            raise NotHeld(
                "analysis.file_part_unknown",
                asked=part,
                columns=[*by_name.values()][:_SHOWN],
                **({"symbols": symbols[:_SHOWN]} if symbols else {}),
            )
    if symbol is None and len(symbols) > 1:
        raise NotHeld("analysis.file_of_symbols", asked=asked, symbols=symbols[:_SHOWN])
    if symbol is not None:
        rows = np.array([str(one) == symbol for one in columns[NAME].values], dtype=np.bool_)
        columns = {name: replace(one, values=one.values[rows]) for name, one in columns.items()}
    return columns, column, said


def _first(names: Mapping[str, Any], wanted: Sequence[frozenset[str]]) -> str | None:
    """The first column whose name is made of just these words."""
    return next((name for words in wanted for name in names if words_of(name) == words), None)


def _as_numbers(one: TableColumn) -> TableColumn:
    """A column of money written as text, `$1,234.50`, as its numbers; any other as it came."""
    if one.number or one.values.dtype.kind == "M":
        return one
    cells = ["" if cell is None else str(cell).strip() for cell in one.values]
    try:
        told = [float(cell.replace("$", "").replace(",", "")) if cell else np.nan for cell in cells]
    except ValueError:
        return one
    return replace(one, values=np.array(told, dtype=np.float64))


def _on(
    span: Array, columns: Mapping[str, TableColumn], name: str, sessions: Array
) -> Array | None:
    """Another column of the same rows on the course's sessions; None where it is no numbers."""
    if not columns[name].number:
        return None
    points = on_sessions({DAY: columns[DAY], name: columns[name]}, sessions)
    found = np.full(len(span), np.nan)
    _, here, there = np.intersect1d(
        span, points[DAY].values.astype("datetime64[D]"), return_indices=True
    )
    found[here] = points[name].values.astype(np.float64)[there]
    return found


__all__ = ["own_days"]
