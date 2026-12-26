"""One strategy's file asked for every day of a span, and what it answered kept as it goes.

`KeptAnswers` is a run's answers on the disk: one line a day, written before the day is filled, so
no answer can follow from what the day then earned. A stopped run goes on after its last whole
line. `FileRun` asks the file (`strategy_authoring.answer`) one day at a time in its own guarded
child and speaks for it to the book (`StrategyBook`): the engine knows a name by its listing, the
file by its symbol.

A file must answer a day from that day alone, or what a past run shows is not what a live day
does. So a sample of its days, drawn across the whole span, is asked again in another order in a
fresh child, holding what the part held then. One different answer refuses the file.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Final, Self

import numpy as np

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.host_stop import checkpoint
from alphalattice.control.task_control.strategy_authoring import Asked, answer
from alphalattice.control.task_control.strategy_child import StrategyChild
from alphalattice.control.task_control.strategy_day import DayTable
from alphalattice.control.task_control.strategy_file import REMEMBERS, StrategyFile
from alphalattice.control.task_control.strategy_guard import StrategyRefused
from alphalattice.foundation.feature_engine.runtime.strategy_days import ListOver, StrategyDay

ASKED_AGAIN: Final = 64
"""How many days of a run are asked again: a file that answers one day in twenty differently is
found 96 times in a hundred."""


class KeptAnswers:
    """The answers of one run, a line a day, on the disk before the day is filled."""

    def __init__(self, path: Path, run: Mapping[str, Any], now_us: int) -> None:
        """Open the answers kept for `run`, dropping a line a stop cut short; another run's file,
        by any of its inputs, is begun again.

        Args:
            path: The run's own file.
            run: Everything the answers follow from: the file, the market side it is filled on,
                and the versions its days are made from.
            now_us: The moment a run begun now reads its days at.
        """
        self.days: list[dict[str, Any]] = []
        self.known_us = now_us
        """The moment the run's days are read at: its first start's."""
        whole = 0
        lines = path.read_bytes().splitlines(keepends=True) if path.is_file() else []
        for number, line in enumerate(lines):
            if not line.endswith(b"\n"):
                break
            held = json.loads(line)
            if number:
                self.days.append(held)
            elif held["run"] == dict(run):
                self.known_us = held["known_us"]
            else:
                break
            whole += len(line)
        self._file = path.open("r+b" if whole else "wb")
        self._file.seek(whole)
        self._file.truncate()
        if not whole:
            self._write({"run": dict(run), "known_us": now_us})

    def keep(self, day: date, asked: Mapping[str, float], symbols: Mapping[str, str]) -> None:
        """Keep a day's answer, by listing, with each symbol that day was the first to use."""
        self.days.append({"day": day.isoformat(), "asked": dict(asked), "symbols": dict(symbols)})
        self._write(self.days[-1])

    def _write(self, line: Mapping[str, Any]) -> None:
        self._file.write(json.dumps(line).encode() + b"\n")
        self._file.flush()

    def close(self) -> None:
        """Release the file."""
        self._file.close()


@dataclass(frozen=True, slots=True, eq=False)
class _Asked:
    """One day as the file was asked it, and what it answered."""

    table: DayTable
    held: Mapping[str, float]
    shares: Mapping[str, float]


@dataclass(frozen=True, slots=True, eq=False)
class ListDays:
    """The days of one list, each handed out only when it names who was on that list."""

    universe: str
    """The list, by name."""
    members: Mapping[date, Collection[str]]
    """Who was on it on each day, by listing: what its market side is made from too."""
    read: Callable[[Sequence[date]], Iterator[StrategyDay]]
    """Reads the days of the sessions it is given, in order."""

    def __call__(self, sessions: Sequence[date]) -> Iterator[StrategyDay]:
        """The days of `sessions`, in order.

        Raises:
            ValueError: `strategy_judge.another_list`: a day read is of other names.
        """
        for day in self.read(sessions):
            if set(day.listings) != set(self.members[day.table.day]):
                raise ValueError("strategy_judge.another_list")
            yield day


def called_on(day: StrategyDay, held: Mapping[str, str]) -> dict[str, str]:
    """What a file calls each listing on a day: as that day does, and one it holds that has left
    the list as it was last called.

    Args:
        day: The day.
        held: The names the due part holds, each by its listing with the symbol it last had.

    Raises:
        DataError: `strategy_run.symbol_of_two_names`: a listing the part holds and another on
            the day's list go by one symbol, so no answer could say which it means.
    """
    called = dict(held) | dict(zip(day.listings, day.table.names, strict=True))
    first: dict[str, str] = {}
    for listing, symbol in called.items():
        if (other := first.setdefault(symbol, listing)) != listing:
            raise DataError(
                f"on {day.table.day.isoformat()} {symbol} is both {other} and {listing}, one held"
                " since it left the list: a file cannot tell them apart",
                code="strategy_run.symbol_of_two_names",
            )
    return called


class FileRun:
    """One strategy's file over the sessions of a span, in order."""

    def __init__(
        self,
        strategy: StrategyFile,
        sessions: Sequence[date],
        days: ListDays,
        kept: KeptAnswers,
        scratch: Path,
        *,
        symbols: Mapping[str, str] | None = None,
        child: Callable[[bytes, Path], Asked] = StrategyChild,
    ) -> None:
        """Bind the file to its days.

        Args:
            strategy: The checked file.
            sessions: Every session it is asked for, in order.
            days: The days of the list the file names.
            kept: The run's answers, with those of an earlier start of the same run.
            scratch: The folder the file's children keep their own in.
            symbols: What the file calls each name its book holds before the first of them.
            child: Runs the file; its own guarded child when omitted.
        """
        self.strategy, self.sessions, self._kept = strategy, tuple(sessions), kept
        self._days, self._child, self._scratch = days, child, scratch
        self._begun = len(kept.days)
        """How many days an earlier start had answered."""
        count = len(self.sessions)
        self._again = np.random.default_rng(count).permutation(count)[:ASKED_AGAIN].tolist()
        """The days asked again, in the order they are."""
        self._drawn = frozenset(self._again)
        self._held: dict[int, tuple[Mapping[str, float], Mapping[str, str]]] = {}
        """What the part held on a drawn day answered before, and what each name was last called."""
        self._asked: dict[int, _Asked] = {}
        self.over = ListOver.of(days.universe, days.members, self.sessions)
        """The list it is asked about, over its sessions."""
        self.symbols: dict[str, str] = dict(symbols or {})
        """What the file last called each name it held or asked for, by its listing."""
        self._reading: Iterator[StrategyDay] = iter(())
        self._asking: Asked | None = None
        self._owned = ExitStack()

    def __enter__(self) -> Self:
        """Start the file's child, unless every day is answered already."""
        if self._begun < len(self.sessions):
            self._asking = self._owned.enter_context(
                self._child(self.strategy.source, self._scratch)
            )
            self._reading = self._days(self.sessions[self._begun :])
        return self

    def __exit__(self, *_: object) -> None:
        """End the file's child."""
        self._owned.close()

    def ask(self, index: int, held: Mapping[str, float]) -> Mapping[str, float]:
        """What the part due on a day holds from the next open, each name by its listing.

        Raises:
            DataError: `strategy_run.symbol_of_two_names`, before the file sees the day.
            StrategyRefused: What the file did wrong, with the day it did it on.
            HostStopping: The Host stops; every day answered so far is kept.
        """
        if index < self._begun:
            line = self._kept.days[index]
            if index in self._drawn:
                self._held[index] = dict(held), {one: self.symbols[one] for one in held}
            self.symbols |= line["symbols"]
            answered: Mapping[str, float] = line["asked"]
            return answered
        if self._asking is None or index != len(self._kept.days):
            raise RuntimeError("a strategy's days are asked one after another")
        checkpoint()
        day = next(self._reading)
        called = called_on(day, {one: self.symbols[one] for one in held})
        told = {called[one]: share for one, share in held.items()}
        listing = {symbol: one for one, symbol in called.items()}
        shares = answer(self._asking, day.table, told)
        if index in self._drawn:
            self._asked[index] = _Asked(day.table, told, shares)
        asked = {listing[name]: share for name, share in shares.items()}
        used = {one: called[one] for one in (*held, *asked)}
        new = {one: name for one, name in used.items() if self.symbols.get(one) != name}
        self.symbols |= new
        self._kept.keep(day.table.day, asked, new)
        return asked

    def ask_again(self) -> int:
        """Ask the drawn days again, in another order, in a fresh child.

        Returns:
            How many days were asked again.

        Raises:
            StrategyRefused: `strategy_check.remembers`, with the first day answered differently.
        """
        self._read_what_was_answered_before()
        self._owned.close()  # one child at a time: the first has answered every day
        with self._child(self.strategy.source, self._scratch) as fresh:
            differs = []
            for asked in map(self._asked.__getitem__, self._again):
                checkpoint()
                if answer(fresh, asked.table, asked.held) != asked.shares:
                    differs.append(asked.table.day)
        if differs:
            refused = StrategyRefused(REMEMBERS, "it answers this day differently when asked again")
            refused.day = min(differs)
            raise refused
        return len(self._again)

    def _read_what_was_answered_before(self) -> None:
        """Read again the drawn days an earlier start had answered."""
        before = sorted(self._held)
        for index, day in zip(before, self._days([self.sessions[i] for i in before]), strict=True):
            held, symbols = self._held[index]
            called, asked = called_on(day, symbols), self._kept.days[index]["asked"]
            told, shares = (
                {called[listing]: share for listing, share in book.items()}
                for book in (held, asked)
            )
            self._asked[index] = _Asked(day.table, told, shares)


__all__ = ["ASKED_AGAIN", "FileRun", "KeptAnswers", "ListDays", "called_on"]
