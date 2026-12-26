"""What is asked of the register by name, and the SELECT of a table asked so.

A company goes by its symbol, by one it traded under before or by its name, an index list by its
letters and digits, and a column by the register's own word. Nothing here reads: the register's
rows are handed in, and a name it does not hold is refused with the nearest that stand.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Mapping, Sequence
from datetime import date
from difflib import get_close_matches
from itertools import chain
from typing import Final, NamedTuple

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer.sql_read import SURFACE

_PRICE: Final[dict[str, str]] = SURFACE["market"]["price"]["columns"]
_COMPANY: Final[dict[str, str]] = SURFACE["market"]["company"]["columns"]
_KEYS: Final = ("symbol", "day")
"""What every table of prices names its rows by, asked for or not."""
_NUMBERS: Final = tuple(name for name in _PRICE if name not in {*_KEYS, "sector", "since"})
"""The fields of a table that names none: every number of a day."""
_NEAR: Final = 3
"""How many names are offered for one nothing here has."""
_ALIKE: Final = 0.75
"""How like a name asked one must be to be offered: a slip of a letter or two."""


class Company(NamedTuple):
    """One row of the register's `company`."""

    symbol: str
    former: str | None
    name: str | None
    sector: str | None


class TableAsked(NamedTuple):
    """A table as a request asks for it: by one SELECT, or by names or a list, with the fields and
    days wanted."""

    statement: str | None = None
    names: str | None = None
    listed: str | None = None
    fields: str | None = None
    first_day: str | None = None
    last_day: str | None = None


class TableSelect(NamedTuple):
    """The SELECT to export and its requested symbols, read in the same snapshot."""

    statement: str
    requested: str | None = None


def quoted(text: str) -> str:
    """A text as a statement holds it between single quotes."""
    return text.replace("'", "''")


def nearest(plain: str, stand: Mapping[str, str]) -> list[str]:
    """What the names in `stand` nearest to one stand for: those that hold it first."""
    inside = [one for one in stand if len(plain) > 1 and plain in one]
    near = chain(sorted(inside, key=len), get_close_matches(plain, stand, n=_NEAR, cutoff=_ALIKE))
    return [*dict.fromkeys(stand[one] for one in near)][:_NEAR]


def trading_as(companies: Mapping[str, Company], asked: str) -> Company | None:
    """The company that holds a symbol today, or that held it before."""
    symbol = asked.upper().replace("-", ".")
    if (found := companies.get(symbol)) is not None:
        return found
    former = (one for one in companies.values() if symbol in (one.former or "").split(", "))
    return next(former, None)


def table_select(
    asked: TableAsked,
    *,
    companies: Callable[[], Mapping[str, Company]],
    lists: Callable[[], Collection[str]],
    factors: Callable[[], Collection[str]],
) -> TableSelect:
    """The SELECT a table is asked by, `companies`, `lists` and `factors` read only where it
    names one.

    Raises:
        DataError: `data_take.asked_two_ways` unless exactly one of a SELECT, names or a list is
            given, a SELECT alone; `data_take.name_unknown`, `list_unknown` or `field_unknown` for
            a name nothing here has; `data_take.field_is_a_factor`; `data_take.day_invalid`.
    """
    names = _split(asked.names)
    others = (asked.fields, asked.first_day, asked.last_day)
    if sum(map(bool, (asked.statement, names, asked.listed))) != 1 or (
        asked.statement and any(one is not None for one in others)
    ):
        raise DataError(
            "give one SELECT alone, or `--names` or `--list` with the `--fields`, `--first-day`"
            " and `--last-day` you want",
            code="data_take.asked_two_ways",
        )
    if asked.statement:
        return TableSelect(asked.statement)
    fields = _fields(asked.fields, factors)
    first, last = _days(asked.first_day, asked.last_day)
    if asked.listed:
        listed = quoted(_list(asked.listed, lists()))
        requested = f"SELECT symbol FROM member WHERE list = '{listed}' AND until IS NULL"
        who = f"symbol IN ({requested})"
    else:
        symbols = ", ".join(f"'{quoted(symbol)}'" for symbol in _symbols(names, companies()))
        requested = f"SELECT unnest([{symbols}]) AS symbol"
        who = f"symbol IN ({symbols})"
    return _select(who, fields, first, last, requested)


def _select(
    who: str, fields: Sequence[str], first: date | None, last: date | None, requested: str
) -> TableSelect:
    """The SELECT of these fields and days for the companies `who` picks: a row a company where no
    day and no price is asked, else a row a company a day."""
    if first is last is None and all(field in _COMPANY for field in fields):
        columns = ", ".join(dict.fromkeys(("symbol", *fields)))
        return TableSelect(f"SELECT {columns} FROM company WHERE {who} ORDER BY symbol")
    beside = any(field not in _PRICE for field in fields)
    columns = ", ".join(
        f"{'price' if field in _PRICE else 'company'}.{field}" if beside else field
        for field in dict.fromkeys((*_KEYS, *fields))
    )
    source = "price JOIN company ON company.symbol = price.symbol" if beside else "price"
    prefix = "price." if beside else ""
    where = [prefix + who]
    if first is not None:
        where.append(f"day >= '{first}'")
    if last is not None:
        where.append(f"day <= '{last}'")
    return TableSelect(
        f"SELECT {columns} FROM {source} WHERE {' AND '.join(where)} ORDER BY {prefix}symbol, day",
        requested,
    )


def _split(given: str | None) -> tuple[str, ...]:
    """The names between commas, each once."""
    return tuple(dict.fromkeys(one.strip() for one in (given or "").split(",") if one.strip()))


def _symbols(names: Sequence[str], companies: Mapping[str, Company]) -> tuple[str, ...]:
    """The symbols today of companies and funds asked by symbol, by a former one or by name."""
    called = {one.name.casefold(): one.symbol for one in companies.values() if one.name}
    found = []
    for asked in names:
        held = trading_as(companies, asked)
        symbol = called.get(asked.casefold()) if held is None else held.symbol
        if symbol is None:
            near = nearest(asked.casefold(), {one.casefold(): one for one in companies} | called)
            said = f"; the nearest: {', '.join(near)}" if near else ""
            raise DataError(
                f"no company here is called {asked}{said}", code="data_take.name_unknown"
            )
        found.append(symbol)
    return tuple(dict.fromkeys(found))


def _fields(given: str | None, factors: Callable[[], Collection[str]]) -> tuple[str, ...]:
    """The columns asked for, as the register names them."""
    asked = tuple(one.lower() for one in _split(given)) or _NUMBERS
    columns = _PRICE | _COMPANY
    for field in asked:
        if field in columns:
            continue
        if field in factors():
            raise DataError(
                f"{field} is a factor; `alphalattice strategy days` writes the factors of a span"
                " that ends a year before the last session",
                code="data_take.field_is_a_factor",
            )
        called = SURFACE["columns_also"].get(field)
        near = [called] if called in columns else get_close_matches(field, columns, n=_NEAR)
        said = f"the nearest is {', '.join(near)}" if near else f"there are {', '.join(columns)}"
        raise DataError(f"no field here is called {field}; {said}", code="data_take.field_unknown")
    return asked


def _days(first: str | None, last: str | None) -> tuple[date | None, date | None]:
    """The span's two days; either may be left open."""
    try:
        began, ended = (None if day is None else date.fromisoformat(day) for day in (first, last))
    except ValueError:  # 30 February
        raise DataError(
            "a day of the span is no date; give each as YYYY-MM-DD", code="data_take.day_invalid"
        ) from None
    if began is not None and ended is not None and began > ended:
        raise DataError(
            f"the first day, {began}, comes after the last, {ended}", code="data_take.day_invalid"
        )
    return began, ended


def _list(asked: str, lists: Collection[str]) -> str:
    """An index list by its name, however it is spaced: `S&P 500` is SP500."""
    stand = {one.casefold(): one for one in lists}
    plain = re.sub(r"[\W_]", "", asked).casefold()
    if plain in stand:
        return stand[plain]
    near = get_close_matches(plain, stand, n=1)
    said = f"the nearest is {stand[near[0]]}" if near else f"there are {', '.join(lists)}"
    raise DataError(
        f"no list here is called {asked}; {said if lists else 'none is kept yet'}",
        code="data_take.list_unknown",
    )


__all__ = [
    "Company",
    "TableAsked",
    "TableSelect",
    "nearest",
    "quoted",
    "table_select",
    "trading_as",
]
