"""A strategy file's book for one session of the daily update.

The replay walks a file over years (`strategy_book`); the daily update opens it for one session at
a time, once at the close for the estimate and once at the next open to settle. Both are that one
book, opened on what every part held at the last fill, so a day comes to the same shares either
way. The file itself is not asked here: its answer was sealed before the book is opened.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import replace
from datetime import date
from typing import Literal

import numpy as np

from alphalattice.capabilities.portfolio_backtesting.contracts import (
    BoolArray,
    FloatArray,
    PortfolioTargetDecision,
)
from alphalattice.capabilities.portfolio_backtesting.execution import TOLERANCE
from alphalattice.foundation.causal_outcomes.execution.contracts import (
    CausalExecutionSchedulePoint,
    LocalQAMarketSnapshot,
)
from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
    DayInput,
    PortfolioEntryBook,
    RunningBook,
)
from alphalattice.investment.portfolio_strategy_lab.application.file_book import (
    PortfolioFileCheckpoint,
)
from alphalattice.investment.portfolio_strategy_lab.application.file_day import (
    FileDayAnswer,
    Shares,
)
from alphalattice.investment.portfolio_strategy_lab.application.list_book import NO_BAR, ListMarket
from alphalattice.investment.portfolio_strategy_lab.application.lot_execution import (
    HeldPaper,
    PaperMarket,
)
from alphalattice.investment.portfolio_strategy_lab.application.strategy_book import (
    NOTHING,
    LastBook,
    StrategyBook,
)

_ROWS = ("the last fill", "this session")
"""What a book of one session is walked over."""


def opening_book(
    last: LastBook,
    axis: tuple[str, ...],
    schedule: CausalExecutionSchedulePoint,
    *,
    paper: HeldPaper | None = None,
) -> PortfolioEntryBook:
    """The book a judged run ended with, as the daily update carries one.

    Args:
        last: What every part held once the run's last day was filled.
        axis: The running book's names, every held one among them.
        schedule: That last day, with the entry it was filled at.

    Raises:
        ValueError: The schedule is another day's, or a held name is not on the axis.
    """
    held = {name for names in last.names for name in names}
    if schedule.formation_session != last.session or not held <= set(axis):
        raise ValueError("portfolio_update.file_opening_invalid")
    sleeves = tuple(tuple(names.get(name, 0.0) for name in axis) for names in last.names)
    return PortfolioEntryBook.create(
        schedule=schedule,
        next_position=last.days,
        weights=tuple(float(share) for share in np.sum(sleeves, axis=0)),
        cash=float(sum(last.cash)),
        sleeves=sleeves,
        part_cash=tuple(last.cash),
        paper=paper,
    )


def told_at_close(book: PortfolioEntryBook, observed: LocalQAMarketSnapshot) -> Shares:
    """What the part due next holds at the close `observed` ends with, as shares of that part: what
    a file is told before it answers. A name without a bar that day stands where it was."""
    moves = {
        bar.listing_id: bar.close / bar.open - 1.0
        for bar in observed.bars
        if bar.session_date == observed.through
    }
    part = book.next_position % len(book.sleeves)
    worth = {
        name: share * (1.0 + moves.get(name, 0.0))
        for name, share in zip(observed.ordered_listing_ids, book.sleeves[part], strict=True)
        if share > NOTHING
    }
    money = sum(worth.values()) + book.part_cash[part]
    return tuple((name, value / money) for name, value in worth.items())


def stuck_at_close(names: Collection[str], observed: LocalQAMarketSnapshot) -> tuple[str, ...]:
    """Which of `names` nobody traded in the session `observed` ends with, so that no order is made
    in them, as the replay reads it (`list_book`)."""
    traded = {
        bar.listing_id
        for bar in observed.bars
        if bar.session_date == observed.through and bar.volume > 0
    }
    return tuple(sorted(set(names) - traded))


class FileParts:
    """The book of one session, its due part renewed by that session's sealed answer."""

    def __init__(
        self, running: PortfolioFileCheckpoint, book: PortfolioEntryBook, day: FileDayAnswer
    ) -> None:
        """Bind the running book, what it holds, and the answer."""
        self._running, self._before, self._day = running, book, day
        self._leaves: BoolArray = np.zeros(
            (len(_ROWS), len(running.ordered_listing_ids)), dtype=np.bool_
        )
        self._book: StrategyBook | None = None
        self._most: Mapping[str, float] | None = None
        self._paper: PaperMarket | None = None

    def with_market(self, paper: PaperMarket) -> None:
        """Use the native holding returns and dividend cash for this settlement."""
        self._paper = paper

    def __call__(
        self,
        *,
        formation_index: int,
        reference_weights: object,
        pretrade_weights: FloatArray,
        decision_mode: Literal["REBALANCE", "HOLD"],
    ) -> PortfolioTargetDecision:
        """The whole book's target, from the book as it stands before it trades."""
        del formation_index  # the engine's own place in a walk of one session
        told = dict(self._day.told)
        answer = told if self._day.asked is None else dict(self._day.asked)
        self._book = StrategyBook(
            self._market(pretrade_weights),
            parts=self._running.parts,
            # a day without an answer trades nothing, not even to bring a grown name back
            largest_name=self._running.largest_name if self._day.asked is not None else 1.0,
            ask=lambda *_: answer,
            kept=lambda _: None,
            opened=self._last(),
            told=told,
            most=self._most,
        )
        return self._book(
            formation_index=1,
            reference_weights=reference_weights,
            pretrade_weights=pretrade_weights,
            decision_mode=decision_mode,
        )

    def within(self, most: FloatArray, *, pretrade_weights: FloatArray) -> FloatArray:
        """The whole book's target with a `most` for each name, by the file's own rule for one
        name: what the due part gives up goes to its other names."""
        axis = self._running.ordered_listing_ids
        self._most = dict(zip(axis, most.tolist(), strict=True))
        return self(
            formation_index=0,
            reference_weights=pretrade_weights,
            pretrade_weights=pretrade_weights,
            decision_mode="REBALANCE",
        ).target_weights

    def entered(
        self, executed: FloatArray, cash: float, *, leaving: Mapping[str, date]
    ) -> tuple[FloatArray, FloatArray]:
        """Each part's names and cash once the engine filled the target; what a part held of a name
        in `leaving` is its cash."""
        assert self._book is not None
        self._leaves[1] = [name in leaving for name in self._running.ordered_listing_ids]
        self._book.filled(1, executed, cash)
        names, kept = self._book.holdings
        return names, kept

    def _last(self) -> LastBook:
        axis, book = self._running.ordered_listing_ids, self._before
        names = tuple(
            {name: share for name, share in zip(axis, row, strict=True) if share > 0.0}
            for row in book.sleeves
        )
        session = book.schedule.formation_session
        return LastBook(session, book.next_position, names, book.part_cash, {})

    def _market(self, pretrade: FloatArray) -> ListMarket:
        """Two rows: the last fill with what each name did since, and the session asked for. What a
        name did is read back from the book before it trades, which the update already valued."""
        before: FloatArray = np.asarray(self._before.weights)
        left = 1.0 - float(pretrade.sum())
        grew = self._before.cash / left if min(self._before.cash, left) > TOLERANCE else 1.0
        shape = self._leaves.shape
        returns: FloatArray = np.zeros(shape)
        held = before > 0.0
        returns[0, held] = pretrade[held] / before[held] * grew - 1.0
        everywhere: BoolArray = np.ones(shape, dtype=np.bool_)
        names = self._running.ordered_listing_ids
        member, tradable = everywhere.copy(), everywhere.copy()
        member[1] = [name not in self._day.departed for name in names]
        tradable[1] = [name not in self._day.stuck for name in names]
        never = np.full(shape, NO_BAR)
        points = (self._before.schedule, self._before.schedule)
        return ListMarket(
            points=points,
            ordered_listing_ids=names,
            member=member,
            tradable=tradable,
            execution_available=everywhere,
            realized_simple_returns=returns,
            leaves=self._leaves,
            close_moves=np.zeros(shape),
            last_bar=never,
            unread=never,
            content_hash=self._day.content_hash,
            paper=None if self._paper is None else replace(self._paper, points=points),
        )


def open_file_parts(
    running: RunningBook, book: PortfolioEntryBook, prepared: DayInput
) -> FileParts:
    """Open a strategy file's book for the session its sealed answer is for.

    Raises:
        ValueError: The running book or the answer is a model's.
    """
    if not isinstance(running, PortfolioFileCheckpoint) or not isinstance(prepared, FileDayAnswer):
        raise ValueError("portfolio_update.selected_input_invalid")
    return FileParts(running, book, prepared)


__all__ = ["FileParts", "open_file_parts", "opening_book", "stuck_at_close", "told_at_close"]
