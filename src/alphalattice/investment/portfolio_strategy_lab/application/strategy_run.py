"""A file asked for every day of a span, and what it answered kept as it goes.

`KeptAnswers` is a run's answers on the disk: one line a day, written before the day is filled, so
no answer can follow from what the day then earned. A stopped run goes on after its last whole
line. `DaysRun` asks a file one day at a time in its own guarded child, whatever its kind: the
engine knows a name by its listing, the file by its symbol. `FileRun` is a strategy's
(`strategy_authoring.answer`) and speaks for it to the book (`StrategyBook`); a model's is
`model_trial.ModelRun`.

A file must answer a day from that day alone, or what a past run shows is not what a live day
does. So a sample of its days, drawn across the whole span, is asked again in another order in a
fresh child, a strategy holding what its part held then. One different answer refuses the file.

A file that learns makes every fit of the run first (`strategy_fits`), each on its own day and in a
child of its own, and is then asked its days with what its last fit by each had returned. The fits
are kept as the answers are.
"""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import ExitStack
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Final, Self

import numpy as np

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.host_stop import checkpoint
from alphalattice.control.task_control.authored_file import REMEMBERS, AuthoredFile
from alphalattice.control.task_control.file_exam import Asked
from alphalattice.control.task_control.strategy_authoring import answer
from alphalattice.control.task_control.strategy_child import StrategyChild
from alphalattice.control.task_control.strategy_day import DayTable
from alphalattice.control.task_control.strategy_file import StrategyFile
from alphalattice.control.task_control.strategy_guard import StrategyRefused
from alphalattice.control.workspace_runtime.verified_facts import verified_bytes
from alphalattice.foundation.feature_engine.runtime.strategy_days import ListOver, StrategyDay
from alphalattice.investment.portfolio_strategy_lab.application.strategy_fits import (
    Fit,
    Learning,
    RunFits,
)
from alphalattice.kernel.identity import blake3_filename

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
        self.fits: list[Fit] = []
        """The run's fits, all of them before its first day."""
        self._folder = path.parent
        self.known_us = now_us
        """The moment the run's days are read at: its first start's."""
        whole = 0
        lines = path.read_bytes().splitlines(keepends=True) if path.is_file() else []
        for number, line in enumerate(lines):
            if not line.endswith(b"\n"):
                break
            held = json.loads(line)
            if number and "fit" in held:
                self.fits.append(Fit.read(held["fit"]))
            elif number:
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

    def keep_fit(self, fit: Fit, model: bytes | None) -> None:
        """Keep a fit, and before it what it returned."""
        if fit.model is not None and model is not None:
            self._model(fit.model).write_bytes(model)
        self._write({"fit": fit.document()})

    def model(self, digest: str) -> bytes:
        """What a kept fit returned.

        Raises:
            ValueError: The bytes on the disk are no longer the ones it returned.
        """
        held: tuple[bytes, str] = verified_bytes(self._model(digest))
        if held[1] != digest:
            raise ValueError("strategy_judge.kept_fit_changed")
        return held[0]

    def _model(self, digest: str) -> Path:
        return self._folder / f"{blake3_filename(digest)}.fit"

    def _write(self, line: Mapping[str, Any]) -> None:
        self._file.write(json.dumps(line).encode() + b"\n")
        self._file.flush()

    def close(self) -> None:
        """Release the file."""
        self._file.close()


@dataclass(frozen=True, slots=True, eq=False)
class AskedDay:
    """One day as a file was asked it, and what it answered."""

    table: DayTable
    held: Mapping[str, float] | None
    """What the due part held, for a strategy."""
    answered: Mapping[str, float]


@dataclass(frozen=True, slots=True, eq=False)
class ListDays:
    """The days of one list, each handed out only when it names who was on that list."""

    universe: str
    """The list, by name."""
    members: Mapping[date, Collection[str]]
    """Who was on it on each day, by listing: what its market side is made from too."""
    read: Callable[[Sequence[date]], Iterator[StrategyDay]]
    """Reads the days of the sessions it is given, in order."""
    called: Mapping[str, str] = field(default_factory=dict)
    """What its days call each listing, where one name holds on all of them."""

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


class DaysRun[F: AuthoredFile](ABC):
    """One file over the sessions of a span, in order."""

    def __init__(
        self,
        file: F,
        sessions: Sequence[date],
        days: ListDays,
        kept: KeptAnswers,
        scratch: Path,
        *,
        child: Callable[[bytes, Path], Asked],
        learning: Learning | None = None,
    ) -> None:
        """Bind the file to its days.

        Args:
            file: The checked file.
            sessions: Every session it is asked for, in order.
            days: The days of the list the file names.
            kept: The run's answers, with those of an earlier start of the same run.
            scratch: The folder the file's children keep their own in.
            child: Runs the file, behind its guard.
            learning: When its fits are due and what they learn from, for a file that learns.
        """
        if (file.learns is None) != (learning is None):
            raise ValueError("a file that learns needs its past days, and no other does")
        self.file, self.sessions, self._kept = file, tuple(sessions), kept
        self.fits = (
            None
            if learning is None
            else RunFits(file, learning, kept.fits, kept.model, kept.keep_fit)
        )
        self._days, self._child, self._scratch = days, child, scratch
        self._begun = len(kept.days)
        """How many days an earlier start had answered."""
        count = len(self.sessions)
        self._again = np.random.default_rng(count).permutation(count)[:ASKED_AGAIN].tolist()
        """The days asked again, in the order they are."""
        self._drawn = frozenset(self._again)
        self._asked: dict[int, AskedDay] = {}
        """The drawn days as they were asked."""
        self.over = ListOver.of(days.universe, days.members, self.sessions)
        """The list it is asked about, over its sessions."""
        self._reading: Iterator[StrategyDay] = iter(())
        self._asking: Asked | None = None
        self._owned = ExitStack()

    @abstractmethod
    def _answer(
        self, child: Asked, day: DayTable, held: Mapping[str, float] | None
    ) -> Mapping[str, float]:
        """What a child answers a day, checked by its kind's own rules."""

    @abstractmethod
    def _as_answered(self, index: int, day: StrategyDay) -> AskedDay:
        """A day an earlier start had answered, as it was asked then."""

    def __enter__(self) -> Self:
        """Make the fits still due, then start the file's child, unless every day is answered
        already."""
        if self.fits is not None:
            self.fits.make(self._scratch, self._child)
        if self._begun < len(self.sessions):
            self._asking = self._owned.enter_context(self._child(self.file.source, self._scratch))
            self._reading = self._days(self.sessions[self._begun :])
        return self

    def __exit__(self, *_: object) -> None:
        """End the file's child."""
        self._owned.close()

    def _next(self, index: int) -> tuple[Asked, StrategyDay]:
        """The next day to ask, with the child to ask and what its last fit by then returned."""
        if self._asking is None or index != len(self._kept.days):
            raise RuntimeError("a file's days are asked one after another")
        checkpoint()
        day = next(self._reading)
        self._learned(self._asking, day.table.day)
        return self._asking, day

    def _learned(self, child: Asked, day: date) -> None:
        """Give a child what the last fit by a day returned."""
        if self.fits is not None:
            child.model = self.fits.on(day)

    def ask_again(self) -> int:
        """Ask the drawn days again, in another order, in a fresh child.

        Returns:
            How many days were asked again.

        Raises:
            StrategyRefused: `strategy_check.remembers`, with the first day answered differently.
        """
        before = sorted(index for index in self._drawn if index < self._begun)
        for index, day in zip(before, self._days([self.sessions[i] for i in before]), strict=True):
            self._asked[index] = self._as_answered(index, day)
        self._owned.close()  # one child at a time: the first has answered every day
        with self._child(self.file.source, self._scratch) as fresh:
            differs = []
            for asked in map(self._asked.__getitem__, self._again):
                checkpoint()
                self._learned(fresh, asked.table.day)
                if self._answer(fresh, asked.table, asked.held) != asked.answered:
                    differs.append(asked.table.day)
        if differs:
            refused = StrategyRefused(REMEMBERS, "it answers this day differently when asked again")
            refused.day = min(differs)
            raise refused
        return len(self._again)


class FileRun(DaysRun[StrategyFile]):
    """One strategy's file over the sessions of a span, each day told what its due part holds."""

    def __init__(
        self,
        strategy: StrategyFile,
        sessions: Sequence[date],
        days: ListDays,
        kept: KeptAnswers,
        scratch: Path,
        *,
        symbols: Mapping[str, str] | None = None,
        learning: Learning | None = None,
        child: Callable[[bytes, Path], Asked] = StrategyChild,
    ) -> None:
        """Bind the file to its days, as `DaysRun` says, with what it calls each name its book
        holds before the first of them (`symbols`)."""
        super().__init__(strategy, sessions, days, kept, scratch, child=child, learning=learning)
        self._held: dict[int, tuple[Mapping[str, float], Mapping[str, str]]] = {}
        """What the part held on a drawn day answered before, and what each name was last called."""
        self.symbols: dict[str, str] = dict(symbols or {})
        """What the file last called each name it held or asked for, by its listing."""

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
        child, day = self._next(index)
        called = called_on(day, {one: self.symbols[one] for one in held})
        told = {called[one]: share for one, share in held.items()}
        listing = {symbol: one for one, symbol in called.items()}
        shares = self._answer(child, day.table, told)
        if index in self._drawn:
            self._asked[index] = AskedDay(day.table, told, shares)
        asked = {listing[name]: share for name, share in shares.items()}
        used = {one: called[one] for one in (*held, *asked)}
        new = {one: name for one, name in used.items() if self.symbols.get(one) != name}
        self.symbols |= new
        self._kept.keep(day.table.day, asked, new)
        return asked

    def _answer(
        self, child: Asked, day: DayTable, held: Mapping[str, float] | None
    ) -> Mapping[str, float]:
        shares: dict[str, float] = answer(self.file, child, day, held or {})
        return shares

    def _as_answered(self, index: int, day: StrategyDay) -> AskedDay:
        held, symbols = self._held[index]
        called, asked = called_on(day, symbols), self._kept.days[index]["asked"]
        told, shares = (
            {called[listing]: share for listing, share in book.items()} for book in (held, asked)
        )
        return AskedDay(day.table, told, shares)


__all__ = ["ASKED_AGAIN", "AskedDay", "DaysRun", "FileRun", "KeptAnswers", "ListDays", "called_on"]
