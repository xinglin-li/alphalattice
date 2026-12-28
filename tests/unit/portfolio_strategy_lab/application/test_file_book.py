"""The records of a strategy file's running book: a day's answer, the parts and what opened them."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import Mock
from uuid import UUID

import numpy as np
import pytest

from alphalattice.capabilities.portfolio_backtesting.contracts import (
    FloatArray,
    PortfolioTargetDecision,
)
from alphalattice.foundation.causal_outcomes.execution.contracts import (
    CapturedMarketBar,
    CausalExecutionSchedulePoint,
    LocalQAMarketSnapshot,
)
from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
    PortfolioDecisionCheckpoint,
    PortfolioEntryBook,
    make_proposal,
    reindex_entry_book,
    settle_entry,
)
from alphalattice.investment.portfolio_strategy_lab.application.file_book import (
    PortfolioFileCheckpoint,
    old_answer,
)
from alphalattice.investment.portfolio_strategy_lab.application.file_day import (
    FileDayAnswer,
    Learnt,
    NoAnswer,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.static import standing_words
from tests._support.identity_fixtures import fixture_digest
from tests.unit.portfolio_strategy_lab.application.test_decision_updates import _at, _publication

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/application/file_book.py"

FORMED = date(2026, 9, 4)
AXIS = ("listing-a", "listing-b")
TODAYS_BOOK = _publication().book
STORED_AS = "blake3:a8f34511772cb665d60b0327eb18ca21d2a79fc33e0349ea1f17921e6bbafcc4"
"""What that book was stored under before a file's book had parts with cash."""


def _answer(**changes: object) -> FileDayAnswer:
    fields: dict[str, object] = {
        "file_hash": fixture_digest("file"),
        "entry": str(UUID(int=1)),
        "day_hash": fixture_digest("day"),
        "known_us": 1,
        "formation_session": FORMED,
        "part": 1,
        "told": (("listing-a", 0.25),),
        "asked": (("listing-a", 0.5), ("listing-b", 0.25)),
    }
    return FileDayAnswer.create(**(fields | changes))


@pytest.mark.proves("portfolio_strategy_lab.a_files_day_is_shares_or_a_named_cause")
@pytest.mark.parametrize(
    "changes",
    [
        pytest.param({}, id="some-kept-in-cash"),
        pytest.param({"asked": ()}, id="all-in-cash"),
        pytest.param(
            {"asked": None, "no_answer": NoAnswer(code="strategy.failed", words="it stopped")},
            id="no-answer",
        ),
    ],
)
def test_a_days_answer_reads_back_as_it_was_sealed(changes: dict[str, object]) -> None:
    """What the file asked for, or why it gave nothing, is what a later reader finds."""
    sealed = _answer(**changes)
    assert FileDayAnswer.model_validate_json(sealed.model_dump_json()) == sealed
    assert sealed.listings == {"listing-a", *(name for name, _ in sealed.asked or ())}


@pytest.mark.proves("portfolio_strategy_lab.a_files_day_is_shares_or_a_named_cause")
@pytest.mark.parametrize(
    "changes",
    [
        pytest.param({"asked": None}, id="neither-shares-nor-cause"),
        pytest.param({"no_answer": NoAnswer(code="x", words="y")}, id="both"),
        pytest.param({"asked": None, "no_answer": NoAnswer("x", "")}, id="a-cause-without-words"),
        pytest.param({"asked": (("listing-a", 0.75), ("listing-b", 0.5))}, id="more-than-all"),
        pytest.param({"asked": (("listing-a", 0.0),)}, id="a-share-of-nothing"),
        pytest.param({"asked": (("listing-a", float("nan")),)}, id="no-number"),
        pytest.param({"asked": (("listing-b", 0.1), ("listing-a", 0.1))}, id="out-of-order"),
        pytest.param({"told": (("listing-a", 0.1), ("listing-a", 0.1))}, id="a-name-twice"),
    ],
)
def test_a_day_that_is_neither_is_not_sealed(changes: dict[str, object]) -> None:
    """A record no engine could follow is refused when it is made."""
    with pytest.raises(ValueError, match=r"portfolio_update\.file_day_invalid"):
        _answer(**changes)


def _parts(**changes: object) -> PortfolioEntryBook:
    fields: dict[str, object] = {
        "schedule": TODAYS_BOOK.schedule,
        "next_position": 3,
        "weights": (0.5, 0.25),
        "cash": 0.25,
        "sleeves": ((0.5, 0.0), (0.0, 0.25)),
        "part_cash": (0.0, 0.25),
    }
    return PortfolioEntryBook.create(**(fields | changes))


@pytest.mark.proves("portfolio_strategy_lab.a_files_parts_keep_their_own_cash")
def test_a_part_keeps_its_cash_and_todays_book_its_bytes() -> None:
    """A file's part may hold cash of its own. A book without such parts is stored as before."""
    book = _parts()
    assert PortfolioEntryBook.model_validate_json(book.model_dump_json()) == book
    moved = reindex_entry_book(book, AXIS, ("listing-a", "listing-aa", "listing-b"))
    assert (moved.sleeves, moved.part_cash) == (((0.5, 0.0, 0.0), (0.0, 0.0, 0.25)), (0.0, 0.25))
    assert (
        TODAYS_BOOK.content_hash
        == "blake3:a8f34511772cb665d60b0327eb18ca21d2a79fc33e0349ea1f17921e6bbafcc4"
    )


@pytest.mark.proves("portfolio_strategy_lab.a_files_parts_keep_their_own_cash")
@pytest.mark.parametrize(
    "changes",
    [
        pytest.param({"part_cash": (0.25,)}, id="a-part-without-cash-named"),
        pytest.param({"part_cash": (-0.25, 0.5)}, id="a-debt"),
        pytest.param({"part_cash": (0.0, 0.125)}, id="money-lost"),
        pytest.param({"sleeves": ((0.25, 0.25), (0.0, 0.25))}, id="another-book-than-the-parts"),
        pytest.param(
            {
                "weights": (0.5, 0.5),
                "cash": 0.0,
                "sleeves": ((0.5, 0.0), (0.0, 0.5)),
                "part_cash": (0.0, 0.0),
                "component_sleeve_counts": (2,),
            },
            id="two-kinds-at-once",
        ),
    ],
)
def test_parts_that_are_not_the_book_are_refused(changes: dict[str, object]) -> None:
    """The parts together are the whole book, or the next day would renew money nobody has."""
    with pytest.raises(ValueError, match=r"portfolio_update\.part_state_invalid"):
        _parts(**changes)


def _running(**changes: object) -> PortfolioFileCheckpoint:
    fields: dict[str, object] = {
        "activated_at": _at(FORMED, 21),
        "strategy_id": "trend-half",
        "name": "The stronger half",
        "file_hash": fixture_digest("file"),
        "entry": str(UUID(int=1)),
        "opening_hash": fixture_digest("run"),
        "universe": "us-current-index-research",
        "parts": 2,
        "largest_name": 0.5,
        "ordered_listing_ids": AXIS,
        "listing_labels": ("AAA", "BBB"),
        "initial_book": _parts(),
        "source_hashes": (fixture_digest("run"),),
    }
    return PortfolioFileCheckpoint.create(**(fields | changes))


@pytest.mark.proves("portfolio_strategy_lab.a_files_running_book_is_no_empty_model")
def test_a_new_name_on_the_list_continues_the_same_running_book() -> None:
    """The list may gain a name: the book keeps its history, its file and what it holds."""
    running = _running()
    assert PortfolioFileCheckpoint.model_validate_json(running.model_dump_json()) == running
    source = fixture_digest("list")
    moved = running.on_todays_names({"listing-aa": "NEW"}, source_hash=source)
    assert moved.ordered_listing_ids == ("listing-a", "listing-aa", "listing-b")
    assert moved.listing_labels == ("AAA", "NEW", "BBB")
    assert moved.initial_book.weights == (0.5, 0.0, 0.25)
    assert moved.history_hash == running.content_hash == moved.previous_checkpoint_hash
    assert moved.on_todays_names({"listing-a": "AAA"}, source_hash=source) is moved


@pytest.mark.proves("portfolio_strategy_lab.a_files_running_book_is_no_empty_model")
@pytest.mark.parametrize(
    "changes",
    [
        pytest.param({"parts": 3}, id="another-number-of-parts"),
        pytest.param({"initial_book": TODAYS_BOOK, "parts": 1}, id="a-models-book"),
        pytest.param({"ordered_listing_ids": AXIS[::-1]}, id="names-out-of-order"),
        pytest.param({"listing_labels": ("AAA",)}, id="a-name-without-a-symbol"),
        pytest.param({"activated_at": _at(FORMED, 21).replace(tzinfo=None)}, id="no-time-zone"),
    ],
)
def test_a_running_book_that_does_not_fit_its_file_is_refused(changes: dict[str, object]) -> None:
    """A model's book, or parts the file does not have, never opens a file's Daily."""
    with pytest.raises(ValueError, match=r"portfolio_update\.file_checkpoint_invalid"):
        _running(**changes)


DAYS = tuple(date(2026, 12, day) for day in (21, 22, 23, 24, 28))
POINTS = tuple(
    CausalExecutionSchedulePoint(
        sequence=at + 1,
        formation_session=formed,
        formation_close_at=_at(formed, 21),
        entry_session=entry,
        entry_open_at=_at(entry, 14),
        holding_end_session=end,
        holding_end_open_at=_at(end, 14),
        actual_session_span=2,
    )
    for at, (formed, entry, end) in enumerate(zip(DAYS, DAYS[1:], DAYS[2:], strict=False))
)
WHOLE = 1.05
"""What the book of the 22nd is worth both at that day's close and at the next open."""


def _seen(through: date, *, quiet: str | None = None) -> LocalQAMarketSnapshot:
    """The market through a day: one name goes from 100 to 110 and opens at 120, the other from
    50 to 50 and opens at 40. A `quiet` name has no bar on the 22nd or after."""
    prices = (
        ("listing-a", DAYS[0], 90.0, 100.0),
        ("listing-b", DAYS[0], 50.0, 50.0),
        ("listing-a", DAYS[1], 100.0, 110.0),
        ("listing-b", DAYS[1], 50.0, 50.0),
        ("listing-a", DAYS[2], 120.0, 120.0),
        ("listing-b", DAYS[2], 40.0, 40.0),
    )
    return LocalQAMarketSnapshot.create(
        source_hash=fixture_digest("source"),
        through=through,
        ordered_listing_ids=AXIS,
        schedule=POINTS,
        bars=tuple(
            CapturedMarketBar(name, "fixture", day, first, 200.0, 1.0, last, 9)
            for name, day, first, last in prices
            if day <= through and (name != quiet or day < DAYS[1])
        ),
        actions=(),
    )


class _Parts:
    """The book's opener and the book, saying what a test tells it and keeping what it heard."""

    def __init__(self, target: tuple[float, float]) -> None:
        self.target, self.heard = np.array(target), {}

    def __call__(self, *_: object, **asked: object) -> object:
        if not asked:
            return self
        self.heard["pretrade"] = asked["pretrade_weights"]
        return PortfolioTargetDecision(
            target_weights=self.target, predicted_variance=None, requires_risk_forecast=False
        )

    def entered(
        self, executed: FloatArray, cash: float, *, leaving: Mapping[str, date]
    ) -> tuple[FloatArray, FloatArray]:
        self.heard |= {"executed": executed, "leaving": set(leaving)}
        first = np.array([0.6 / WHOLE, 0.0])
        return np.array([first, executed - first]), np.array([0.0, cash])

    def within(self, most: FloatArray, *, pretrade_weights: FloatArray) -> FloatArray:
        del pretrade_weights
        return np.minimum(self.target, most)


LEARNT = Learnt(fixture_digest("a fit"), DAYS[0], DAYS[0])


@pytest.mark.proves("portfolio_strategy_lab.a_running_file_goes_on_from_what_it_last_learned")
def test_a_running_file_goes_on_from_what_its_last_day_was_asked_with() -> None:
    """Its first day goes on from what its judged run learned, the next from the day before, a day
    with no answer included; another file's day tells it nothing."""
    later = Learnt(fixture_digest("a later fit"), DAYS[1], DAYS[1])
    running = _running(learned=LEARNT)
    failed = {"asked": None, "no_answer": NoAnswer("a.code", "It stopped.")}
    assert running.learned_by(None) == LEARNT
    assert running.learned_by(_answer(learned=later)) == later
    assert running.learned_by(_answer(learned=later, **failed)) == later
    another = _answer(learned=later, file_hash=fixture_digest("another"))
    assert running.learned_by(another) == LEARNT


def _day_of(**changes: object) -> tuple[PortfolioFileCheckpoint, FileDayAnswer]:
    running = _running(initial_book=_parts(schedule=POINTS[0]))
    told, asked = (("listing-b", 0.5),), (("listing-a", 0.5),)
    return running, _answer(formation_session=DAYS[1], told=told, asked=asked, **changes)


@pytest.mark.proves("portfolio_strategy_lab.a_files_answer_is_estimated_and_settled_as_any_day")
def test_a_files_answer_is_estimated_at_the_close_and_settled_at_the_next_open() -> None:
    """The part due holds the other name whole, and is asked to hold half of the first: by hand,
    0.8 of 1.05 at the close's prices and 0.825 of 1.05 at the open's."""
    running, answer = _day_of()
    at_close = _Parts((0.8 / WHOLE, 0.0))
    proposal = make_proposal(
        checkpoint=running,
        book=running.initial_book,
        prepared=answer,
        observed=_seen(DAYS[1]),
        open_selected_book=at_close,
    )
    assert at_close.heard["pretrade"] == pytest.approx([0.55 / WHOLE, 0.25 / WHOLE])
    assert proposal.estimated_weights == pytest.approx((0.8 / WHOLE, 0.0))
    assert type(proposal).model_validate_json(proposal.model_dump_json()) == proposal

    at_open = _Parts((0.825 / WHOLE, 0.0))
    settled = settle_entry(
        checkpoint=running,
        proposal=proposal,
        observed=_seen(DAYS[2]),
        open_selected_book=at_open,
    )
    assert at_open.heard["pretrade"] == pytest.approx([0.6 / WHOLE, 0.2 / WHOLE])
    assert settled.entry.weights == pytest.approx((0.825 / WHOLE, 0.0))
    assert settled.entry.part_cash == pytest.approx((0.0, 0.225 / WHOLE))
    assert settled.entry.sleeves[1] == pytest.approx((0.225 / WHOLE, 0.0))
    assert settled.entry.next_position == 4


@pytest.mark.proves("portfolio_strategy_lab.a_files_answer_is_estimated_and_settled_as_any_day")
def test_the_estimate_buys_no_name_without_a_price_that_day() -> None:
    """Asked for a name with no bar that day, the evening's estimate leaves its money in cash."""
    running, answer = _day_of()
    book = _parts(
        schedule=POINTS[0],
        weights=(0.0, 0.25),
        cash=0.75,
        sleeves=((0.0, 0.0), (0.0, 0.25)),
        part_cash=(0.5, 0.25),
    )
    proposal = make_proposal(
        checkpoint=running,
        book=book,
        prepared=answer,
        observed=_seen(DAYS[1], quiet="listing-a"),
        open_selected_book=_Parts((0.25, 0.0)),
    )
    assert proposal.estimated_weights == pytest.approx((0.0, 0.0))


@pytest.mark.proves("portfolio_strategy_lab.a_files_answer_is_estimated_and_settled_as_any_day")
@pytest.mark.parametrize(
    "changes",
    [
        pytest.param({"file_hash": fixture_digest("another")}, id="another-file"),
        pytest.param({"entry": str(UUID(int=2))}, id="another-try"),
        pytest.param({"part": 0}, id="not-the-part-due"),
        pytest.param({"asked": (("listing-c", 0.5),)}, id="a-name-off-the-list"),
        pytest.param({"formation_session": DAYS[2]}, id="another-day"),
        pytest.param({"learned": LEARNT}, id="one-that-learned"),
    ],
)
def test_an_answer_of_another_file_or_day_is_refused(changes: dict[str, object]) -> None:
    """Only the running file's own answer, for the day and the part that are due, is estimated."""
    running, answer = _day_of()
    fields = {n: getattr(answer, n) for n in type(answer).model_fields if n != "content_hash"}
    given = FileDayAnswer.create(**(fields | changes))
    with pytest.raises(ValueError, match="proposal_input_or_position_mismatch"):
        make_proposal(
            checkpoint=running,
            book=running.initial_book,
            prepared=given,
            observed=_seen(given.formation_session),
            open_selected_book=_Parts((0.8 / WHOLE, 0.0)),
        )


_SILENT = NoAnswer(code="strategy.failed", words="It stopped on line 3.")


def _history(*answered: bool) -> Any:
    """A publication for each day from the 21st, whose file answered it or not."""
    days = (date(2026, 9, 21 + n) for n in range(len(answered)))
    return tuple(
        SimpleNamespace(
            pending_proposal=SimpleNamespace(
                schedule=SimpleNamespace(formation_session=day),
                input=_answer(formation_session=day)
                if said
                else _answer(formation_session=day, asked=None, no_answer=_SILENT),
            )
        )
        for day, said in zip(days, answered, strict=True)
    )


@pytest.mark.proves("portfolio_strategy_lab.a_book_on_an_old_answer_says_since_when")
@pytest.mark.parametrize(
    ("answered", "said"),
    [
        pytest.param((True, True), None, id="answered-today"),
        pytest.param((False, False, True), None, id="answers-again"),
        pytest.param(
            (True, False),
            "gave no answer on 2026-09-22. The book stands on the answer of 2026-09-21 ",
            id="one-day",
        ),
        pytest.param(
            (False, True, False, False),
            "gave no answer for 2 sessions in a row, since 2026-09-23. The book stands on the "
            "answer of 2026-09-22 ",
            id="two-days-since-its-last-answer",
        ),
        pytest.param(
            (False,),
            "gave no answer on 2026-09-21. The book stands on the judged run's last book ",
            id="never-answered",
        ),
    ],
)
def test_a_book_on_an_old_answer_says_since_when(
    answered: tuple[bool, ...], said: str | None
) -> None:
    """How many days in a row the file has not answered, since when, and whose answer the book
    still holds; nothing once it answers again. Nothing before its last answer is read, and a day
    published again counts once."""
    history = _history(*answered)
    back = iter((history[-1], *reversed(history), *((None,) if any(answered) else ())))
    stands = old_answer(Mock(spec=PortfolioFileCheckpoint), cast(Any, back))
    assert old_answer(Mock(spec=PortfolioDecisionCheckpoint), cast(Any, (None,))) is None

    if said is None:
        assert stands is None
        return
    assert stands is not None
    words = standing_words(stands)
    assert said in words and "trades nothing meanwhile. It stopped on line 3. It is" in words
