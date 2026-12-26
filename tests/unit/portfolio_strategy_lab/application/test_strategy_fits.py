"""The fits of a run: which one a day has, what a failed one leaves, and what goes on."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any, Self

import pytest

from alphalattice.control.task_control.file_exam import sample_days, sample_past
from alphalattice.control.task_control.strategy_authoring import STARTS
from alphalattice.control.task_control.strategy_child import NO_ROOM, SLOW
from alphalattice.control.task_control.strategy_day import DayTable
from alphalattice.control.task_control.strategy_file import read_strategy
from alphalattice.control.task_control.strategy_guard import StrategyRefused
from alphalattice.control.task_control.strategy_learning import Learns, PastDays, WrittenPast
from alphalattice.foundation.feature_engine.runtime.strategy_days import DayRevisions, StrategyDay
from alphalattice.investment.portfolio_strategy_lab.application.strategy_fits import (
    Fit,
    Learned,
    Learning,
    RunFits,
    make_fit,
)

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/application/strategy_fits.py"

FILE = replace(
    read_strategy(STARTS["hold-the-list"].encode()), name="Mine", learns=Learns("quarter", 60, 5)
)
TABLES = {table.day: table for table in sample_days(("vol_63",))}
DAYS = tuple(TABLES)
READ = DayRevisions(known_us=1, lived=False, members="m", definitions="d", code="c")


class Child:
    """A child whose fit returns its day, or meets what is planned for it."""

    def __init__(self, faults: dict[date, str]) -> None:
        self.faults = faults
        self.start_seconds = self.days_seconds = self.fit_seconds = 0.0
        self.peak_bytes, self.memory_held = 0, True
        self.model: bytes | None = None

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        pass

    def shares(self, *_: object) -> list[tuple[object, object]]:
        raise NotImplementedError

    def fit(self, day: DayTable, past: WrittenPast) -> bytes:
        assert past.path.is_file()
        if day.day in self.faults:
            raise StrategyRefused(self.faults[day.day], "its fit took more than 300 s")
        return day.day.isoformat().encode()


def past(days: Sequence[date]) -> Iterator[tuple[StrategyDay, PastDays]]:
    assert FILE.learns is not None
    for day in days:
        table = TABLES[day]
        yield StrategyDay(table, table.names, READ), sample_past(FILE.learns, table)


def made(
    folder: Path,
    due: Sequence[date],
    faults: dict[date, str] | None = None,
    *,
    before: Learned | None = None,
    kept: dict[str, bytes] | None = None,
    fits: list[Fit] | None = None,
) -> RunFits:
    """A run's fits once every one still due was made, after those of `fits`: each is kept there,
    and what it returned in `kept`."""
    held = {} if kept is None else kept
    log = [] if fits is None else fits

    def keep(fit: Fit, model: bytes | None) -> None:
        log.append(fit)
        if fit.model is not None and model is not None:
            held[fit.model] = model

    child: Callable[..., Any] = lambda *_: Child(faults or {})
    run = RunFits(FILE, Learning(due, past, before), log, held.__getitem__, keep)
    run.make(folder, child)
    return run


def by(day: date) -> bytes:
    return day.isoformat().encode()


@pytest.mark.proves("portfolio_strategy_lab.a_failed_fit_keeps_the_last_one_in_use")
def test_a_failed_fit_leaves_the_one_before_it_in_use(tmp_path: Path) -> None:
    """The second of three is too slow: the days after it have the first one's result, and the
    third, on the next due day, is made. Its cause and its day are kept."""
    due = (DAYS[0], DAYS[4], DAYS[8])

    run = made(tmp_path, due, {due[1]: SLOW})

    in_use = [run.on(day) for day in (DAYS[3], DAYS[4], DAYS[7], DAYS[8], DAYS[11])]
    assert in_use == [by(due[0])] * 3 + [by(due[2])] * 2
    failed = run.made[1]
    assert (failed.due, failed.model) == (due[1], None) and failed.failed is not None
    assert failed.failed["code"] == SLOW and due[1].isoformat() in failed.failed["what"]
    assert Fit.read(failed.document()) == failed and not list(tmp_path.iterdir())


@pytest.mark.proves("portfolio_strategy_lab.a_failed_fit_keeps_the_last_one_in_use")
@pytest.mark.parametrize(
    ("at", "code"), [(0, SLOW), (1, NO_ROOM)], ids=["the-first-fit", "no-room-on-this-computer"]
)
def test_a_fit_that_leaves_nothing_to_use_or_was_never_tried_stops_the_run(
    tmp_path: Path, at: int, code: str
) -> None:
    """With no earlier result the file is refused, by the day. What this computer lacks is no
    failed fit: nothing is kept of it, and the same run makes it when it goes on."""
    due, kept, fits = (DAYS[0], DAYS[4]), dict[str, bytes](), list[Fit]()

    with pytest.raises(StrategyRefused, match=code) as refused:
        made(tmp_path, due, {due[at]: code}, kept=kept, fits=fits)

    assert refused.value.day == due[at] and [fit.due for fit in fits] == list(due[:at])
    run = made(tmp_path, due, kept=kept, fits=fits)
    assert [fit.due for fit in run.made] == list(due) and run.on(DAYS[4]) == by(due[1])


@pytest.mark.proves("portfolio_strategy_lab.a_later_run_goes_on_with_what_was_learned")
def test_a_later_run_goes_on_with_what_was_learned(tmp_path: Path) -> None:
    """The last fit of one run, read back from its document, is in use until the next is made,
    and stays so when that one fails. Bytes that are no longer its own are refused."""
    first = made(tmp_path, (DAYS[0], DAYS[2]), {DAYS[2]: SLOW}).learned()
    document = first.document()
    before = Learned.read(document)

    later = made(tmp_path, (DAYS[6],), {DAYS[6]: SLOW}, before=before)

    assert (before.due, before.fit.due) == (DAYS[2], DAYS[0])
    assert later.on(DAYS[5]) == later.on(DAYS[9]) == by(DAYS[0])
    assert later.learned().due == DAYS[6] and later.learned().fit == before.fit
    assert made(tmp_path, (), before=before).learned() == before
    with pytest.raises(ValueError, match="kept_fit_changed"):
        Learned.read(document | {"model": "YW5vdGhlcg=="})


@pytest.mark.proves("portfolio_strategy_lab.a_fits_key_holds_everything_it_follows_from")
def test_a_fits_key_moves_with_each_thing_it_follows_from(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same file, day, past days and runtime give one key, and any other of them another; so
    does another version of an input that reads the same values."""
    ((day, days),) = past(DAYS[:1])

    def key(**changed: Any) -> str | None:
        given = {"file": FILE, "day": day, "past": days} | changed
        return make_fit(**given, scratch=tmp_path, child=lambda *_: Child({}))[0].key

    values = replace(day.table, factors=day.table.factors + 1.0)
    keys = [
        key(),
        key(file=replace(FILE, hash="blake3:another")),
        key(day=replace(day, table=values)),
        key(past=replace(days, names=tuple(reversed(days.names)))),
        key(day=replace(day, revisions=replace(day.revisions, definitions="another"))),
        key(past=replace(days, revisions="another")),
    ]
    assert key() == keys[0]
    module = "alphalattice.investment.portfolio_strategy_lab.application.strategy_fits"
    monkeypatch.setattr(f"{module}.runtime", lambda: {"numpy": "another"})
    keys.append(key())

    assert len(set(keys)) == 7 and None not in keys
