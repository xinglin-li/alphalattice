"""One session's answer of a strategy's file: what it is told, and whose fault a failure is."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from alphalattice.control.task_control.strategy_child import NO_ROOM, SLOW, UNHELD
from alphalattice.control.task_control.strategy_day import DayTable
from alphalattice.control.task_control.strategy_file import read_strategy
from alphalattice.control.task_control.strategy_guard import FAILED, StrategyRefused
from alphalattice.foundation.feature_engine.runtime.strategy_days import StrategyDay
from alphalattice.investment.portfolio_strategy_lab.application.file_asked import ask_for_day
from alphalattice.investment.portfolio_strategy_lab.application.file_day import Learnt
from tests._support.identity_fixtures import fixture_digest
from tests.unit.portfolio_strategy_lab.application.test_file_book import (
    DAYS,
    POINTS,
    _parts,
    _running,
    _seen,
)

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/application/file_asked.py"

SOURCE = b"""name = "The stronger half"
universe = "us-current-index-research"
parts = 2
largest_name = 0.5

def positions(day):
    return {}
"""


def _day(day: date, names: tuple[str, str] = ("NEW", "BBB"), first: str = "a") -> StrategyDay:
    """Two names, the first renamed since the running book was opened."""
    none = np.empty((2, 0))
    table = DayTable(
        day=day,
        names=names,
        sectors=("Technology", None),
        factor_ids=(),
        factors=none,
        ranks=none,
        sessions=(day,),
        returns=np.zeros((1, 2)),
        score_ids=(),
        scores=none,
    )
    return StrategyDay(
        table,
        (f"listing-{first}", "listing-c" if first != "a" else "listing-b"),
        SimpleNamespace(known_us=7),
    )


class _Child:
    """The file's child, saying what a test tells it and keeping what it was asked."""

    def __init__(self, says: list[tuple[object, object]] | StrategyRefused) -> None:
        self.says, self.told, self.source = says, None, b""

    def __call__(self, source: bytes, _: Path) -> _Child:
        self.source = source
        return self

    def __enter__(self) -> _Child:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def shares(self, _: DayTable, held: dict[str, float]) -> list[tuple[object, object]]:
        self.told = held
        if isinstance(self.says, StrategyRefused):
            raise self.says
        return self.says


def _ask(
    child: _Child,
    *,
    source: bytes = SOURCE,
    day: date = DAYS[1],
    given: StrategyDay | None = None,
    quiet: str | None = None,
    **more: object,
):
    strategy = read_strategy(SOURCE)
    running = _running(initial_book=_parts(schedule=POINTS[0]), file_hash=strategy.hash)
    return ask_for_day(
        read_strategy(source),
        given or _day(day),
        running,
        running.initial_book,
        _seen(DAYS[1], quiet=quiet),
        scratch=Path(),
        child=child,
        **more,
    )


@pytest.mark.proves("portfolio_strategy_lab.a_files_day_is_asked_of_the_judged_bytes")
def test_a_file_that_learns_is_asked_with_what_it_learned() -> None:
    """Its child is given what the fit in use returned, and the sealed day names that fit; a file
    that does not learn is given nothing."""
    learnt = Learnt(fixture_digest("a fit"), DAYS[0], DAYS[1], "its fit divided by zero")
    child = _Child([("NEW", 0.25)])
    assert _ask(child, learned=(learnt, b"a model")).learned == learnt
    assert child.model == b"a model"
    assert _ask(child).learned is None and child.model is None


@pytest.mark.proves("portfolio_strategy_lab.a_files_day_is_asked_of_the_judged_bytes")
def test_a_file_is_told_what_its_part_holds_by_the_names_of_that_day() -> None:
    """The second part is due: it holds BBB at half, the rest cash. The answer is kept by the
    market's own listing, though the file knows the first name by its new symbol."""
    child = _Child([("NEW", 0.25), ("BBB", 0.5)])
    sealed = _ask(child)
    assert child.source == SOURCE
    assert child.told == {"BBB": 0.5}
    assert (sealed.part, sealed.formation_session, sealed.known_us) == (1, DAYS[1], 7)
    assert sealed.told == (("listing-b", 0.5),)
    assert sealed.asked == (("listing-a", 0.25), ("listing-b", 0.5))
    assert sealed.no_answer is None and sealed.stuck == ()
    quiet = _ask(child, quiet="listing-b")  # nobody traded it that day: no order is made in it
    assert (quiet.told, quiet.stuck) == (sealed.told, ("listing-b",))


@pytest.mark.proves("portfolio_strategy_lab.only_a_files_own_fault_is_sealed")
def test_a_held_name_and_a_new_one_of_the_same_symbol_hold_the_day() -> None:
    """The held BBB left the list and another company goes by BBB: the file is not asked which it
    means, and the day is sealed as one that trades nothing, so the book goes on."""
    child = _Child([("BBB", 0.5)])
    sealed = _ask(child, given=_day(DAYS[1], ("AAA", "BBB"), first="d"))
    assert child.told is None and sealed.asked is None
    assert sealed.no_answer.code == "strategy_run.symbol_of_two_names"
    assert "BBB" in sealed.no_answer.words and "was not asked" in sealed.no_answer.words
    left = _ask(_Child([("BBB", 0.5)]), given=_day(DAYS[1], ("AAA", "CCC"), first="d"))
    assert (left.asked, left.departed) == (left.told, ("listing-b",))  # held, off the list


@pytest.mark.proves("portfolio_strategy_lab.only_a_files_own_fault_is_sealed")
@pytest.mark.parametrize(
    ("says", "code", "line"),
    [
        pytest.param(StrategyRefused(FAILED, "ZeroDivisionError", 7), FAILED, 7, id="it-failed"),
        pytest.param(StrategyRefused(SLOW, "too long"), SLOW, None, id="too-slow"),
        pytest.param([("NEW", 2.0)], "task_control.strategy_answer_invalid", None, id="too-much"),
    ],
)
def test_what_the_file_did_wrong_is_its_sessions_answer(
    says: object, code: str, line: int | None
) -> None:
    """The cause is sealed in a person's words, with the line and the day."""
    sealed = _ask(_Child(says))
    assert sealed.asked is None and sealed.told == (("listing-b", 0.5),)
    assert (sealed.no_answer.code, sealed.no_answer.line) == (code, line)
    assert "The stronger half's file" in sealed.no_answer.words
    assert DAYS[1].isoformat() in sealed.no_answer.words


@pytest.mark.proves("portfolio_strategy_lab.only_a_files_own_fault_is_sealed")
def test_what_the_computer_lacks_and_another_file_or_day_seal_nothing() -> None:
    """No room for the child, or no way to hold it to its memory, stops the update, to be asked
    again. Other bytes than the judged ones, or another session, are never asked."""

    for want in (NO_ROOM, UNHELD):
        with pytest.raises(StrategyRefused, match=want):
            _ask(_Child(StrategyRefused(want, "2 GB")))
    for other in ({"source": SOURCE + b"\n"}, {"day": DAYS[2]}):
        child = _Child([])
        with pytest.raises(ValueError, match=r"portfolio_update\.file_day_mismatch"):
            _ask(child, **other)
        assert child.told is None
