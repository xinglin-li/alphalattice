"""A file asked for a span: each answer kept before its day is filled, and a stop goes on."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any, Self

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.host_stop import HostStopping, host_stop_scope
from alphalattice.control.task_control.file_exam import sample_days, sample_past
from alphalattice.control.task_control.model_authoring import START
from alphalattice.control.task_control.model_file import read_model
from alphalattice.control.task_control.strategy_authoring import STARTS
from alphalattice.control.task_control.strategy_day import DayTable
from alphalattice.control.task_control.strategy_file import read_strategy
from alphalattice.control.task_control.strategy_guard import StrategyRefused
from alphalattice.control.task_control.strategy_learning import Learns, PastDays, WrittenPast
from alphalattice.foundation.feature_engine.runtime.strategy_days import DayRevisions, StrategyDay
from alphalattice.investment.portfolio_strategy_lab.application.model_trial import ModelRun
from alphalattice.investment.portfolio_strategy_lab.application.strategy_fits import Learning
from alphalattice.investment.portfolio_strategy_lab.application.strategy_run import (
    FileRun,
    KeptAnswers,
    ListDays,
)

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/application/strategy_run.py"

FILE = read_strategy(STARTS["hold-the-list"].encode())
MODEL = replace(read_model(START.encode()), learns=None)
TABLES = {table.day: table for table in sample_days(("vol_63",))}
SESSIONS = tuple(TABLES)
RUN = {"file": FILE.hash, "market": "one"}
READ = DayRevisions(known_us=1, lived=False, members="m", definitions="d", code="c")

type Answer = Callable[[DayTable, Mapping[str, float], int], dict[str, float]]


def first_name(day: DayTable, held: Mapping[str, float], asked: int) -> dict[str, float]:
    """The day's first name, and half of what is held of any other."""
    kept = {name: share / 2 for name, share in held.items() if name in day.names[1:]}
    return kept | {day.names[0]: 0.5}


class Child:
    """A file's child answering by a rule, which counts what it was asked."""

    def __init__(self, rule: Answer) -> None:
        self.rule, self.asked = rule, list[date]()
        self.start_seconds = self.days_seconds = 0.0
        self.peak_bytes, self.memory_held, self.fit_seconds = 0, True, 0.0
        self.model: bytes | None = None
        self.fitted = list[date]()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        pass

    def shares(self, day: DayTable, held: Mapping[str, float]) -> list[tuple[object, object]]:
        self.asked.append(day.day)
        return list(self.rule(day, held, len(self.asked)).items())

    def fit(self, day: DayTable, past: WrittenPast) -> bytes:
        self.fitted.append(day.day)
        return day.day.isoformat().encode()


def days_of(sessions: Sequence[date]) -> Iterator[StrategyDay]:
    for session in sessions:
        table = TABLES[session]
        yield StrategyDay(table, tuple(f"listing-{name}" for name in table.names), READ)


def list_days(read: Callable[[Sequence[date]], Iterator[StrategyDay]] = days_of) -> ListDays:
    """The days a reader gives, as the days of one list."""
    return ListDays("made-up", {day.table.day: day.listings for day in read(SESSIONS)}, read)


def walk(
    path: Path,
    *,
    until: int = len(SESSIONS),
    rule: Answer = first_name,
    run: Any = RUN,
    now_us: int = 1,
    days: Callable[[Sequence[date]], Iterator[StrategyDay]] = days_of,
) -> tuple[list[Child], Callable[[], int], list[Mapping[str, float]]]:
    """One start of a run up to a day; its children, its second asking and what was answered."""
    children: list[Child] = []

    def child(*_: object) -> Child:
        children.append(Child(rule))
        return children[-1]

    kept = KeptAnswers(path, run, now_us)
    file_run = FileRun(FILE, SESSIONS, list_days(days), kept, path.parent, child=child)
    answers: list[Mapping[str, float]] = [{}]
    with file_run:
        for index in range(until):
            answers.append(file_run.ask(index, answers[-1]))
    kept.close()
    return children, file_run.ask_again, answers[1:]


@pytest.mark.proves("portfolio_strategy_lab.a_stopped_run_goes_on_after_its_last_kept_day")
def test_a_stopped_run_goes_on_after_its_last_whole_line(tmp_path: Path) -> None:
    """Stopped after five days, and while it wrote the sixth: the next start asks from the sixth
    on, and its answers and its file are those of a run that never stopped."""
    whole, part = tmp_path / "whole.jsonl", tmp_path / "part.jsonl"
    _, _, answers = walk(whole)
    walk(part, until=5)
    with part.open("ab") as torn:
        torn.write(b'{"day": "2023-')

    (child,), again, resumed = walk(part, now_us=2)

    assert child.asked == list(SESSIONS[5:])
    assert resumed == answers
    assert part.read_bytes() == whole.read_bytes()
    assert again() == len(SESSIONS)
    assert walk(part)[0] == [], "every day is answered: no child is started"


@pytest.mark.proves("portfolio_strategy_lab.a_stopped_run_goes_on_after_its_last_kept_day")
def test_a_stopped_models_run_goes_on_and_asks_its_days_again(tmp_path: Path) -> None:
    """A model is told of nothing it holds. The days its first start scored are asked again by
    the second with the others, and one that then scores another way is refused with its day."""

    def by_place(day: DayTable, held: object, asked: int) -> dict[str, float]:
        assert held is None
        return {name: float(place) for place, name in enumerate(day.names[1:])}

    def once(rule: Answer, until: int) -> tuple[list[Mapping[str, float]], ModelRun]:
        kept = KeptAnswers(tmp_path / "answers.jsonl", RUN, 1)
        run = ModelRun(MODEL, SESSIONS, list_days(), kept, tmp_path, child=lambda *_: Child(rule))
        with run:
            scored = [run.ask(index) for index in range(until)]
        kept.close()
        return scored, run

    first, _ = once(by_place, 5)
    scored, run = once(by_place, len(SESSIONS))

    assert scored[:5] == first
    assert scored[0]["listing-NAME002"] == 1.0 and "listing-NAME000" not in scored[0]
    assert run.ask_again() == len(SESSIONS)
    _, changed = once(lambda day, held, asked: {day.names[0]: 1.0}, len(SESSIONS))
    with pytest.raises(StrategyRefused, match="differently when asked again") as refused:
        changed.ask_again()
    assert refused.value.day == SESSIONS[0]


@pytest.mark.proves("portfolio_strategy_lab.a_stopped_run_goes_on_after_its_last_kept_day")
def test_another_run_begins_again(tmp_path: Path) -> None:
    """The same file on a market side that has changed since is asked for every day, each read
    at the new start's moment."""
    path = tmp_path / "answers.jsonl"
    walk(path, until=5)

    another = RUN | {"market": "another"}
    (child,), _, _ = walk(path, run=another, now_us=2)

    assert child.asked == list(SESSIONS)
    begun = json.loads(path.read_bytes().splitlines()[0])
    assert begun == {"run": another, "known_us": 2}


@pytest.mark.proves("portfolio_strategy_lab.an_answer_is_kept_before_its_day_is_filled")
def test_an_answer_is_on_the_disk_when_it_is_given(tmp_path: Path) -> None:
    """The line of a day stands before the engine has the answer, by listing, and names each
    symbol once."""
    kept = KeptAnswers(tmp_path / "answers.jsonl", RUN, 1)
    run = FileRun(FILE, SESSIONS, list_days(), kept, tmp_path, child=lambda *_: Child(first_name))
    seen = []
    with run:
        for index in range(2):
            asked = run.ask(index, {})
            seen.append(json.loads((tmp_path / "answers.jsonl").read_bytes().splitlines()[-1]))
            assert seen[-1]["asked"] == asked == {"listing-NAME000": 0.5}
    kept.close()

    assert [line["day"] for line in seen] == [day.isoformat() for day in SESSIONS[:2]]
    assert [line["symbols"] for line in seen] == [{"listing-NAME000": "NAME000"}, {}]


@pytest.mark.proves("portfolio_strategy_lab.a_stopped_run_goes_on_after_its_last_kept_day")
def test_a_run_ends_between_two_days_when_its_host_stops(tmp_path: Path) -> None:
    """The Host asks its work to stop after five days: the sixth is not asked, and the next start
    goes on with it. A stop while the days are asked again ends those too."""
    whole, part = tmp_path / "whole.jsonl", tmp_path / "part.jsonl"
    _, _, answers = walk(whole)
    asked = []

    def counted(day: DayTable, held: Mapping[str, float], number: int) -> dict[str, float]:
        asked.append(day.day)
        return first_name(day, held, number)

    with host_stop_scope(lambda: len(asked) == 5), pytest.raises(HostStopping):
        walk(part, rule=counted)
    assert asked == list(SESSIONS[:5])

    _, again, resumed = walk(part, now_us=2)
    assert (resumed, part.read_bytes()) == (answers, whole.read_bytes())
    with host_stop_scope(lambda: True), pytest.raises(HostStopping):
        again()


def left_alone(day: DayTable, held: Mapping[str, float], asked: int) -> dict[str, float]:
    """What is held, once something is."""
    return dict(held) or {day.names[0]: 0.5}


@pytest.mark.proves("portfolio_strategy_lab.a_name_that_left_the_list_is_still_told")
@pytest.mark.parametrize("stopped", [False, True], ids=["in-one-run", "after-a-stop"])
def test_a_part_left_alone_keeps_a_name_that_left_the_list(tmp_path: Path, stopped: bool) -> None:
    """The first name leaves the list on the fourth day, and the file hands it back every day."""
    path = tmp_path / "answers.jsonl"
    if stopped:
        walk(path, rule=left_alone, until=6)

    _, again, answers = walk(path, rule=left_alone)

    assert "NAME000" not in TABLES[SESSIONS[3]].names
    assert answers == [{"listing-NAME000": 0.5}] * len(SESSIONS)
    assert again() == len(SESSIONS)


@pytest.mark.proves("portfolio_strategy_lab.a_name_that_left_the_list_is_still_told")
def test_a_run_gone_on_calls_a_name_as_the_day_does(tmp_path: Path) -> None:
    """Its last book was written under an earlier symbol of one name, and another name of it has
    left the list since."""
    held = {"listing-NAME001": 0.2, "listing-GONE": 0.3}
    symbols = {"listing-NAME001": "BEFORE", "listing-GONE": "GONE"}
    kept = KeptAnswers(tmp_path / "answers.jsonl", RUN, 1)
    heard = []

    def hears(day: DayTable, told: Mapping[str, float], asked: int) -> dict[str, float]:
        heard.append(dict(told))
        return dict(told)

    run = FileRun(
        FILE, SESSIONS, list_days(), kept, tmp_path, symbols=symbols, child=lambda *_: Child(hears)
    )
    with run:
        answered = run.ask(0, held)
    kept.close()

    assert heard == [{"NAME001": 0.2, "GONE": 0.3}]
    assert answered == held
    assert kept.days[0]["symbols"] == {"listing-NAME001": "NAME001"}


@pytest.mark.proves("portfolio_strategy_lab.a_name_that_left_the_list_is_still_told")
def test_a_symbol_of_two_names_is_refused_before_the_file_sees_the_day(tmp_path: Path) -> None:
    """The part holds a name that left the list, and another on the list goes by its symbol."""
    child = Child(first_name)
    kept = KeptAnswers(tmp_path / "answers.jsonl", RUN, 1)
    symbols = {"listing-GONE": "NAME001"}
    run = FileRun(
        FILE, SESSIONS, list_days(), kept, tmp_path, symbols=symbols, child=lambda *_: child
    )

    with run, pytest.raises(DataError, match="NAME001 is both listing-GONE and") as refused:
        run.ask(0, {"listing-GONE": 0.3})
    kept.close()

    assert refused.value.failure.code == "strategy_run.symbol_of_two_names"
    assert (child.asked, kept.days) == ([], [])


@pytest.mark.proves("portfolio_strategy_lab.a_name_that_left_the_list_is_still_told")
def test_a_day_asked_again_after_a_stop_calls_a_name_as_it_was_then(tmp_path: Path) -> None:
    """The first name leaves the list and comes back in the last days under another symbol. The
    days between, asked again by a later start, say the one it had."""

    def days(sessions: Sequence[date]) -> Iterator[StrategyDay]:
        for day in days_of(sessions):
            if day.table.day in SESSIONS[-2:]:
                day = replace(day, listings=("listing-NAME000", *day.listings[1:]))
            yield day

    def until_renamed(day: DayTable, held: Mapping[str, float], asked: int) -> dict[str, float]:
        return {} if held and "NAME000" not in held else left_alone(day, held, asked)

    path = tmp_path / "answers.jsonl"
    _, _, answers = walk(path, rule=until_renamed, days=days)
    assert answers[-3:-1] == [{"listing-NAME000": 0.5}, {}], "it was sold under its new symbol"

    _, again, _ = walk(path, rule=until_renamed, days=days)

    assert again() == len(SESSIONS)


def by_count(day: DayTable, held: Mapping[str, float], asked: int) -> dict[str, float]:
    """One name more for each day it was asked before."""
    return {day.names[asked]: 0.5}


@pytest.mark.proves("portfolio_strategy_lab.a_file_that_remembers_is_refused_by_its_run")
@pytest.mark.parametrize("stopped", [False, True], ids=["in-one-run", "after-a-stop"])
def test_a_file_that_keeps_something_between_days_is_refused(tmp_path: Path, stopped: bool) -> None:
    """Asked again in another order, it answers by how often it was asked and not by the day,
    whether the first answer was given in this start or in one before it."""
    path = tmp_path / "answers.jsonl"
    if stopped:
        walk(path, rule=by_count)

    _, again, _ = walk(path, rule=by_count)

    with pytest.raises(StrategyRefused) as refused:
        again()
    assert refused.value.code == "strategy_check.remembers"
    assert refused.value.day in SESSIONS


LEARNER = replace(FILE, learns=Learns("quarter", 60, 5))


@pytest.mark.proves("portfolio_strategy_lab.a_day_is_asked_with_what_was_learned_by_then")
@pytest.mark.parametrize("stopped", [False, True], ids=["in-one-run", "stopped-in-its-fits"])
def test_each_day_is_asked_with_the_last_fit_made_by_it(tmp_path: Path, stopped: bool) -> None:
    """Fits due on the first day and the sixth are made before any day is asked, each in a child
    of its own, and kept: a run stopped after the first makes the second alone. Each day, asked
    first and asked again in another order, has what the last fit by it returned."""
    due, told = (SESSIONS[0], SESSIONS[5]), dict[date, set[bytes | None]]()
    children: list[Child] = []

    def rule(day: DayTable, held: Mapping[str, float], asked: int) -> dict[str, float]:
        told.setdefault(day.day, set()).add(children[-1].model)
        return {day.names[0]: 0.5}

    def child(*_: object) -> Child:
        children.append(Child(rule))
        return children[-1]

    def past(days: Sequence[date]) -> Iterator[tuple[StrategyDay, PastDays]]:
        assert LEARNER.learns is not None
        for day in days_of(days):
            yield day, sample_past(LEARNER.learns, day.table)

    def run() -> None:
        kept = KeptAnswers(tmp_path / "answers.jsonl", RUN, 1)
        learning = Learning(due, past)
        try:
            with FileRun(
                LEARNER, SESSIONS, list_days(), kept, tmp_path, learning=learning, child=child
            ) as going:
                for index in range(len(SESSIONS)):
                    going.ask(index, {})
                going.ask_again()
        finally:
            kept.close()

    if stopped:
        with (
            host_stop_scope(lambda: any(one.fitted for one in children)),
            pytest.raises(HostStopping),
        ):
            run()
        assert [one.fitted for one in children] == [[due[0]]] and not told
    run()

    assert [one.fitted for one in children] == [[due[0]], [due[1]], [], []]
    learned = [{day.isoformat().encode()} for day in due]
    assert [told[day] for day in SESSIONS] == [learned[0]] * 5 + [learned[1]] * 7


@pytest.mark.proves("portfolio_strategy_lab.a_day_is_asked_with_what_was_learned_by_then")
def test_a_file_that_learns_is_not_run_without_its_past(tmp_path: Path) -> None:
    """Nor is another given one: a file without fit reads no past days."""
    kept = KeptAnswers(tmp_path / "answers.jsonl", RUN, 1)
    try:
        for strategy, learning in ((LEARNER, None), (FILE, Learning((), lambda _: iter(())))):
            with pytest.raises(ValueError, match="no other does"):
                FileRun(strategy, SESSIONS, list_days(), kept, tmp_path, learning=learning)
    finally:
        kept.close()
