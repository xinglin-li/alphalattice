"""What the kept tables a strategy's file names say of each of its days.

A row counts on a day once its own session and the sessions until it was known have closed; the
newest that counts is the name's row that day, unless it is older than the file lets one be. A name
with no such row is missing, and so is one whose newest row holds none of the columns the file
names: no older value is put in its place. Each row is its company's, by the one that bore its
symbol then (`bearers`), so a company keeps its rows through a change of symbol, and a symbol that
passed to another company brings it none of the first one's. A row of a day on which nobody bore its
symbol is no company's, and no name finds it.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import replace
from datetime import date
from typing import Any, NamedTuple

import numpy as np
from numpy.typing import NDArray

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.task_control.strategy_day import DayRows
from alphalattice.foundation.data_layer.tables import Listed, Read, lists_at
from alphalattice.foundation.feature_engine.runtime.strategy_days import (
    LIST,
    StrategyDay,
)
from alphalattice.foundation.market_data_ops.storage.world import LATEST, universe_name

type Days = Callable[[Sequence[date]], Iterator[StrategyDay]]
type Bearers = Mapping[str, Sequence[tuple[date, str | None]]]
"""Each symbol of a table with who bore it from which day on: a listing, or None from the day one
gave it up until another is seen with it. The first turn reaches back before its day."""


class KeptRows(NamedTuple):
    """A kept table's rows, of the columns a file names."""

    name: str
    """The table, as the file calls it."""
    content: str
    """What its rows hash to."""
    columns: tuple[str, ...]
    days: NDArray[np.datetime64]
    symbols: NDArray[Any]
    values: NDArray[np.float64]
    known: int
    """How many sessions after its own a row was known."""
    by_day: bool = False
    """Whether a symbol is the one its company bore on the row's own day, as a person's file has
    it. The market's views name a company alike on all its days, by its symbol when they are
    read."""
    named_us: int = LATEST
    """The moment the market's names were read at when the rows were made."""
    lists: Sequence[Listed] | None = None
    """The workspace's lists as they were known then, where the table brought them."""

    knowledge_ends: date | None = None

    @property
    def scored(self) -> NDArray[np.bool_]:
        """Which rows hold a value of some column the file names."""
        found: NDArray[np.bool_] = ~np.isnan(self.values).all(axis=1)
        return found


class Missed(NamedTuple):
    """The days of a list's members a table has no row of."""

    names: dict[str, int]
    """Each name, by what it is called, with on how many days; the most first."""
    days: int
    """On how many days any name had none."""
    share: float
    """Their part of all the days of all the members."""


class _Of(NamedTuple):
    """A table's rows in the order of their companies and then their sessions."""

    rows: KeptRows
    keys: NDArray[np.int64]
    """Each row's company and session as one number, rising."""
    values: NDArray[np.float64]
    scored: NDArray[np.bool_]
    companies: Mapping[str, int]
    """Each listing with rows, or symbol the market does not know, as its place among them."""


class TableDays:
    """The kept tables of one file, asked for one day after another."""

    def __init__(
        self,
        tables: Sequence[KeptRows],
        bearers: Mapping[str, Bearers],
        *,
        sessions: NDArray[np.datetime64],
        within: int | None,
    ) -> None:
        """Order the rows for asking, refused where a company has two of one session: of one
        symbol, or of two it goes by.

        Args:
            tables: The tables, in the order the file names them.
            bearers: By the table's name, whose each of its symbols is; the rows of a symbol the
                market does not know are found by the symbol itself.
            sessions: The exchange's sessions, from the first row's day or before it, through the
                last day they are asked for.
            within: How many sessions old a row may be; None for any age.

        Raises:
            DataError: `strategy.table_rows_twice`, with the table, the symbol and the session.
        """
        self.contents = {one.name: one.content for one in tables}
        """What the rows of each table hash to."""
        self.known = {one.name: one.known for one in tables}
        """How many sessions after its own a row of each was known."""
        self.of_files = frozenset(one.name for one in tables if one.by_day)
        """Those of a person's file, whose rows were known when that person said."""
        self.knowledge_ends = max(
            (one.knowledge_ends for one in tables if one.knowledge_ends is not None), default=None
        )
        self._within = within
        self._sessions = sessions
        self._tables = [self._of(one, bearers.get(one.name, {})) for one in tables]

    def _of(self, rows: KeptRows, bearers: Bearers) -> _Of:
        at = np.searchsorted(self._sessions, rows.days)
        in_span = np.isin(rows.days, self._sessions)
        if rows.knowledge_ends is not None:
            in_span &= rows.days > np.datetime64(rows.knowledge_ends)
        stands = np.flatnonzero(in_span)
        symbols, own = np.unique(rows.symbols[stands].astype(str), return_inverse=True)
        grouped = np.split(stands[np.argsort(own, kind="stable")], np.cumsum(np.bincount(own))[:-1])
        companies: dict[str, int] = {}
        places: list[NDArray[np.int64]] = [np.empty(0, np.int64)]
        taken: list[NDArray[np.intp]] = [np.empty(0, np.intp)]
        for symbol, mine in zip(symbols.tolist(), grouped, strict=False):
            borne = bearers.get(symbol) or ((date.min, f"symbol:{spelled(symbol)}"),)
            since = np.array(sorted({first for first, _ in borne}), dtype="datetime64[D]")
            turn = np.maximum(np.searchsorted(since, rows.days[mine], side="right") - 1, 0)
            for first, listing in borne:
                if listing is None:
                    continue
                theirs = mine[since[turn] == np.datetime64(first)]
                if len(theirs):
                    place = companies.setdefault(listing, len(companies))
                    places.append(np.full(len(theirs), place, dtype=np.int64))
                    taken.append(theirs)
        which = np.concatenate(taken)
        keys = np.concatenate(places) * len(self._sessions) + at[which]
        order = np.argsort(keys, kind="stable")
        keys, which = keys[order], which[order]
        if len(again := np.flatnonzero(np.diff(keys) == 0)):
            row = which[again[0] + 1]
            raise DataError(
                f"{rows.name} has two rows of {rows.symbols[row]} on {rows.days[row]}",
                code="strategy.table_rows_twice",
            )
        return _Of(rows, keys, rows.values[which], rows.scored[which], companies)

    @property
    def begins(self) -> dict[str, date | None]:
        """The first session a row of each table with a value counts on; None where none does by
        the last."""
        size = len(self._sessions)
        first = {
            one.rows.name: int((one.keys[one.scored] % size).min(initial=size)) + one.rows.known
            for one in self._tables
        }
        return {
            name: self._sessions[at].item() if at < size else None for name, at in first.items()
        }

    def missed(
        self, members: Mapping[date, Collection[str]], called: Mapping[str, str]
    ) -> dict[str, Missed]:
        """The names each table has no row of among a list's `members`, each a listing, with what
        a day has `called` it."""
        asked = sum(map(len, members.values()))
        found = {}
        for table in self._tables:
            names, days = Counter[str](), 0
            for day, listings in members.items():
                order = tuple(listings)
                own = tuple(called[one] for one in order)
                lacks = np.flatnonzero(~self._on(table, day, own, order).stands)
                names.update(own[place] for place in lacks)
                days += bool(len(lacks))
            most = dict(sorted(names.items(), key=lambda one: (-one[1], one[0])))
            found[table.rows.name] = Missed(most, days, names.total() / asked if asked else 0.0)
        return found

    def on(self, day: StrategyDay) -> StrategyDay:
        """The day with what the tables say of its names."""
        order = sorted(range(len(day.listings)), key=day.listings.__getitem__)
        names = tuple(day.table.names[place] for place in order)
        listings = [day.listings[place] for place in order]
        rows = tuple(self._on(one, day.table.day, names, listings) for one in self._tables)
        return replace(day, table=replace(day.table, tables=rows))

    def counts_on(self, day: date) -> bool:
        """Whether each table has a row of some company that counts on a day."""
        return all(self._on(one, day, *_all(one.companies)).stands.any() for one in self._tables)

    def parts_from(
        self, judged: TableDays, first: date, last: date, lacked: Collection[str]
    ) -> date | None:
        """The first session from `first` through `last` on which these tables say another thing
        than the `judged` ones did, by the rows that count on it; None where they never do. Asked
        of are the companies those had and the ones of the list they `lacked`: a value for the same
        ones, alike to nine digits, in the same order among themselves and beside zero.

        Nine digits, and not the very bits: the judged days are never decided again, so what is
        proved here is that their past did not change, and a sum's last digits, which differ from
        one making to the next, are no change. Rounding both sides to compare them exactly would
        hold a healthy strategy whenever one of its many values lies at a rounding's edge."""
        begin = np.searchsorted(judged._sessions, np.datetime64(first))
        end = np.searchsorted(judged._sessions, np.datetime64(last), side="right")
        sides = [
            (was, now, _all({*was.companies, *lacked}))
            for was, now in zip(judged._tables, self._tables, strict=True)
        ]
        return next(
            (
                day
                for day in judged._sessions[begin:end].tolist()
                if not all(
                    _alike(judged._on(was, day, *asked), self._on(now, day, *asked))
                    for was, now, asked in sides
                )
            ),
            None,
        )

    def _on(
        self, table: _Of, day: date, names: tuple[str, ...], listings: Sequence[str]
    ) -> DayRows:
        size = len(self._sessions)
        found = np.flatnonzero(self._sessions == np.datetime64(day))
        today = int(found[0]) if len(found) else -1  # before the first row: nothing counts yet
        values = np.full((len(names), len(table.rows.columns)), np.nan)
        stands: NDArray[np.bool_] = np.zeros(len(names), dtype=np.bool_)
        if today < table.rows.known or not len(table.keys):
            return DayRows(table.rows.name, table.rows.columns, names, values, stands)
        of = np.array(
            [
                table.companies.get(listing, table.companies.get(f"symbol:{spelled(name)}", -1))
                for listing, name in zip(listings, names, strict=True)
            ],
            dtype=np.int64,
        )
        at = np.searchsorted(table.keys, of * size + today - table.rows.known, side="right") - 1
        stands = (of >= 0) & (at >= 0) & (table.keys[at] // size == of) & table.scored[at]
        if self._within is not None:
            stands &= today - table.keys[at] % size <= self._within
        values[stands] = table.values[at[stands]]
        return DayRows(table.rows.name, table.rows.columns, names, values, stands)

    def over(self, read: Days) -> Days:
        """The days `read` gives, each with what the tables say of it."""

        def days(sessions: Sequence[date]) -> Iterator[StrategyDay]:
            return map(self.on, read(sessions))

        return days


def companies(bearers: Bearers, symbols: Iterable[str]) -> set[str]:
    """Every company a table may have the rows of some `symbols` under."""
    own = set(symbols)
    listed = {one for symbol in own for _, one in bearers.get(symbol, ()) if one is not None}
    return listed | {f"symbol:{spelled(symbol)}" for symbol in own}


def _all(companies: Iterable[str]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Companies as what to ask of a day."""
    every = tuple(sorted(companies))
    return every, every


def _alike(was: DayRows, now: DayRows) -> bool:
    if not np.array_equal(was.stands, now.stands):
        return False
    if not np.isclose(was.values, now.values, rtol=1e-9, atol=1e-12, equal_nan=True).all():
        return False
    return all(
        np.array_equal(_order(was.values[:, at]), _order(now.values[:, at]))
        for at in range(len(was.columns))
    )


def _order(values: NDArray[np.float64]) -> NDArray[np.intp]:
    """Where each value stands among them all and zero, equal ones alike."""
    return np.unique(np.append(values, 0.0), return_inverse=True)[1]


def bearers(
    read: Read,
    workspace: str,
    rows: KeptRows,
    also: Collection[str],
    older: Mapping[str, Sequence[str]],
) -> Bearers:
    """Whose each symbol of a table is, and each of `also`, by the workspace's lists as they were
    known when its rows were made. The market's views name a company by one symbol on all its days,
    the one it had then; a file's symbol, and one that no company had then, is the one's that bore
    it on the row's day. One that left the list keeps its symbol until the next is seen with it.
    `older` are the listings a named list has the same company's earlier prices under, by the
    views' symbol."""
    then: dict[str, str] = {}
    borne: dict[str, dict[str, list[tuple[date, date]]]] = {}
    own: dict[str, set[str]] = {}
    lists = rows.lists
    if lists is None:
        lists = lists_at(read, universe_name(workspace, LIST), rows.named_us)
    for told in lists:
        since = date.fromisoformat(told["since"])
        for listing, symbol, provider_symbol in told["listings"]:
            now, before = {spelled(symbol), spelled(provider_symbol)}, own.get(listing, set())
            for new in now - before:
                borne.setdefault(new, {}).setdefault(listing, []).append((since, date.max))
            for given_up in before - now:
                spans = borne[given_up][listing]
                spans[-1] = (spans[-1][0], since)
            own[listing] = now
            then.pop(listing, None)  # so the last to be named by a list stands last
            then[listing] = spelled(symbol)
    alike = {symbol: [(date.min, listing)] for listing, symbol in then.items()}

    def turns(symbol: str) -> Sequence[tuple[date, str | None]]:
        held = _turns(borne.get(spelled(symbol), {}))
        if rows.by_day:
            return held
        named = [(first, one) for first, one in held if one is not None]
        earlier = [(date.min, one) for one in older.get(symbol, ())]
        return [*alike.get(spelled(symbol), named), *earlier]

    return {
        symbol: turns(symbol) for symbol in {*np.unique(rows.symbols.astype(str)).tolist(), *also}
    }


def _turns(borne: Mapping[str, Sequence[tuple[date, date]]]) -> list[tuple[date, str | None]]:
    """Who bore a symbol from each day that changed: the last to be seen with it of those that had
    it then, or nobody."""
    spans = [(first, end, one) for one, held in borne.items() for first, end in held]
    days = sorted({day for first, end, _ in spans for day in (first, end)} - {date.max})
    found: list[tuple[date, str | None]] = []
    for day in days:
        had = [(first, one) for first, end, one in spans if first <= day < end]
        found.append((day, max(had)[1] if had else None))
    return found


def spelled(symbol: str) -> str:
    """A symbol as every source's spelling of it reads: a share class after a dot, and a Hong Kong
    code in its four digits."""
    code, dot, exchange = symbol.strip().upper().replace("-", ".").partition(".")
    return f"{int(code):04d}.HK" if exchange == "HK" and code.isdecimal() else code + dot + exchange


__all__ = [
    "Bearers",
    "KeptRows",
    "Missed",
    "TableDays",
    "bearers",
    "companies",
    "spelled",
]
