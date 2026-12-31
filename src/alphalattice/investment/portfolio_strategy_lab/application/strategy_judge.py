"""A strategy's file judged over the past beside holding its own list.

Both are walked over one market side on the engine every strategy runs on, on the same days and
at the same costs (`list_book`). The list is held first: what it lacks is said before the file is
asked for any day. `judge_file` gives the two paths, what the file asked for and got on each day,
and what each book would have been had the names that left it paid nothing. `facts` says of them
what a scorecard shows; what those numbers mean is `strategy_lead`'s to say.

The run ends with its `LastBook`. `go_on` walks the same run on from it, over days that were kept
shut while the file was judged, and what it ends with is what the file holds today.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from typing import Any

import numpy as np
import numpy.typing as npt
import pyarrow as pa

from alphalattice.capabilities.portfolio_backtesting.clocks import EveryFormationClock
from alphalattice.capabilities.portfolio_backtesting.contracts import FloatArray
from alphalattice.capabilities.portfolio_backtesting.execution import TOLERANCE
from alphalattice.capabilities.portfolio_backtesting.metrics import (
    evaluate_net_simple_return_path,
)
from alphalattice.capabilities.validation.chance import TOGETHER
from alphalattice.control.task_control.strategy_file import StrategyFile
from alphalattice.foundation.data_layer.history_file_tries import RunningTry
from alphalattice.investment.portfolio_strategy_lab.application.list_book import (
    BookPath,
    HeldList,
    ListExit,
    ListMarket,
    hold_shares,
    hold_the_list,
    walk_with_exits,
)
from alphalattice.investment.portfolio_strategy_lab.application.lot_execution import PaperBook
from alphalattice.investment.portfolio_strategy_lab.application.priced_again import Held
from alphalattice.investment.portfolio_strategy_lab.application.strategy_book import (
    LastBook,
    PartAnswer,
    StrategyBook,
)
from alphalattice.investment.portfolio_strategy_lab.application.strategy_fits import Learned
from alphalattice.investment.portfolio_strategy_lab.application.strategy_run import FileRun
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_lead import lead


@dataclass(frozen=True, slots=True, eq=False)
class JudgedFile:
    """One file over one span, and its list held beside it."""

    market: ListMarket
    path: BookPath
    if_worthless: BookPath
    """The same answers, had each name that left the book paid nothing."""
    exits: tuple[ListExit, ...]
    beside: HeldList
    answers: pa.Table
    """A row for each name the due part held, was asked to hold or got on a day: the file's
    share, what it was given, and what the part held before."""
    days_cut: int
    """On how many days the limit on one name cut the answer."""
    changes: int
    """How many times it asked for other shares than it last had."""
    asked_again: int
    """How many days were asked again and answered the same."""
    last: LastBook


@dataclass(frozen=True, slots=True, eq=False)
class GoneOn:
    """A judged file's run taken on over later days, and its list held over the same ones."""

    sessions: tuple[date, ...]
    path: BookPath
    """The later days alone, as in `beside`."""
    beside: BookPath
    exits: tuple[ListExit, ...]
    last: LastBook
    learned: Learned | None = None
    """What a file that learns had learned by the last of them."""


class _Answers:
    """Every day's answer as the book took it."""

    def __init__(self, market: ListMarket) -> None:
        self._at = {name: at for at, name in enumerate(market.ordered_listing_ids)}
        self._market = market
        self._days: list[tuple[bool, FloatArray]] = []
        self._asked: Mapping[str, float] | None = None
        self.cut = self.changes = 0

    def keep(self, answer: PartAnswer) -> None:
        """Keep a day: a row for each name, its place on the axis and its three shares."""
        names = sorted({*answer.held, *answer.asked, *answer.got})
        shares = (answer.held, answer.asked, answer.got)
        rows = [(self._at[name], *(lane.get(name, 0.0) for lane in shares)) for name in names]
        self._days.append((answer.stays, np.array(rows, dtype=np.float64).reshape(-1, 4)))
        self.cut += bool(answer.cut)
        if not answer.stays:
            self.changes += self._asked not in (None, asked := dict(answer.asked))
            self._asked = asked

    def again(self, index: int, held: Mapping[str, float]) -> Mapping[str, float]:
        """The answer a day was given, for a book that holds something else by now."""
        stays, rows = self._days[index]
        if stays:
            return held
        names = self._market.ordered_listing_ids
        return {names[int(at)]: float(asked) for at, _, asked, _ in rows if asked > 0.0}

    def table(self) -> pa.Table:
        """All of them, by day and name."""
        sessions = np.asarray(self._market.formation_sessions, dtype="datetime64[D]")
        rows = np.concatenate([rows for _, rows in self._days])
        days: npt.NDArray[np.datetime64] = np.repeat(
            sessions[: len(self._days)], [len(rows) for _, rows in self._days]
        )
        listings = pa.DictionaryArray.from_arrays(
            pa.array(rows[:, 0].astype(np.int32)), pa.array(self._market.ordered_listing_ids)
        )
        lanes = {name: rows[:, column] for column, name in enumerate(("held", "asked", "got"), 1)}
        return pa.table({"session": days, "listing_id": listings, **lanes})


def judge_file(
    trial: RunningTry, market: ListMarket, run: FileRun, beside: HeldList | None = None
) -> JudgedFile:
    """Walk a file over its list's market side, and ask it a sample of its days again.

    Args:
        trial: The file's try, entered and started before any day of it (`history_file_tries`).
        market: The market side of its list over the span.
        run: The file's run over the same sessions, entered.
        beside: The list held, where that was tried before the try started (`hold_the_list`).

    Raises:
        ValueError: `strategy_judge.another_try`: the try is of another file or span than the run
            and the market, or of another list than the file names; or
            `strategy_judge.another_list`: the market or the run's days are of another list than
            the try's, or not of the same members.
        ListBookRefused: What the list lacks to be held, before the file is asked for any day.
        StrategyRefused: What the file did wrong, with the day it did it on.
    """
    strategy, ends = run.file, market.points[-1].holding_end_session
    judged = (strategy.hash, strategy.universe, market.formation_sessions, ends)
    if (trial.file, trial.universe, run.sessions, trial.last) != judged or (
        trial.first != run.sessions[0]
    ):
        raise ValueError("strategy_judge.another_try")
    if market.over != run.over or run.over.universe != trial.universe:
        raise ValueError("strategy_judge.another_list")
    beside = hold_the_list(market) if beside is None else beside
    answers = _Answers(market)
    book = _book_of(strategy, market, run.ask, answers.keep)
    path, exits = _walk(market, book)
    asked_again = run.ask_again()
    worthless = path
    if exits:
        unpaid = _book_of(strategy, market, answers.again, lambda _: None, exits_pay=0.0)
        worthless, _ = _walk(market, unpaid, exits_pay=0.0)
    return JudgedFile(
        market,
        path,
        worthless,
        exits,
        beside,
        answers.table(),
        answers.cut,
        answers.changes,
        asked_again,
        replace(book.last(run.symbols), paper=path.paper),
    )


def played(market: ListMarket, run: FileRun) -> Held:
    """A file's book over a list it is not judged on, and that list held beside it: a playing apart,
    which no verdict comes from, so no day of it is asked again.

    Raises:
        ListBookRefused: What the list lacks to be held, before the file is asked for any day.
        StrategyRefused: What the file did wrong, with the day it did it on.
    """
    beside = hold_the_list(market).held
    path, _ = _walk(market, _book_of(run.file, market, run.ask, lambda _: None))
    return Held(market, path, beside)


def beside_its_average(judged: JudgedFile, *, bps_per_side: int) -> dict[str, Any]:
    """What a file that gives every share itself did beside holding the average of its own shares
    all the time, after the same costs: whether it chose its days, or was only less invested. With
    how many times it changed what it asked for, since a dozen decisions carry little however many
    days they stood for."""
    market, path = judged.market, judged.path
    average = hold_shares(market, path.executed_weights.mean(axis=0))
    ours, theirs = (one.net_simple_returns(bps_per_side) for one in (path, average))
    ahead = lead(ours, theirs, annual_sessions=market.annual_sessions)
    return {
        "yearly_return": evaluate_net_simple_return_path(
            net_simple_returns=theirs, annual_sessions=market.annual_sessions
        ).annualized_return,
        "invested": float(path.executed_weights.sum(axis=1).mean()),
        "lead": {"yearly": ahead.yearly, "error": ahead.error},
        "changes": judged.changes,
    }


def go_on(market: ListMarket, run: FileRun, last: LastBook) -> GoneOn:
    """Walk a judged file's run on from the book it ended with, as if it had never stopped.

    Args:
        market: The market side of its list, from some sessions before the run's last day: a name
            held without a bar leaves by the sessions it has missed, those before it included.
        run: The run of the same bytes over the market's sessions after that day, entered.
        last: The book the run ended with.

    Raises:
        ListBookRefused: What the list lacks to be held, before the file is asked for any day.
        PortfolioWalkForwardError: The market does not hold the book, or has no day after it.
        StrategyRefused: What the file did wrong, with the day it did it on.
    """
    listed = hold_the_list(market).held
    book = _book_of(run.file, market, run.ask, lambda _: None, opened=last)
    path, exits = _walk(market, book, paper_book=last.paper)
    run.ask_again()
    first = len(market.points) - len(path.gross_simple_returns)
    beside = BookPath(
        listed.gross_simple_returns[first:],
        listed.one_way_turnovers[first:],
        listed.executed_weights[first:],
        net_native=None if listed.net_native is None else listed.net_native[first:],
    )
    learned = None if run.fits is None else run.fits.learned()
    ended = replace(book.last(run.symbols), paper=path.paper)
    return GoneOn(market.formation_sessions[first:], path, beside, exits, ended, learned)


def _book_of(
    strategy: StrategyFile,
    market: ListMarket,
    ask: Callable[[int, Mapping[str, float]], Mapping[str, float]],
    kept: Callable[[PartAnswer], None],
    *,
    exits_pay: float = 1.0,
    opened: LastBook | None = None,
) -> StrategyBook:
    return StrategyBook(
        market,
        parts=strategy.parts,
        largest_name=strategy.largest_name,
        ask=ask,
        kept=kept,
        exits_pay=exits_pay,
        opened=opened,
    )


def _walk(
    market: ListMarket,
    book: StrategyBook,
    *,
    exits_pay: float = 1.0,
    paper_book: PaperBook | None = None,
) -> tuple[BookPath, tuple[ListExit, ...]]:
    return walk_with_exits(
        market,
        book,
        EveryFormationClock(),
        exits_pay=exits_pay,
        entry_observer=book.filled,
        after=book.opening,
        paper_book=paper_book,
    )


def facts(judged: JudgedFile, *, bps_per_side: int) -> dict[str, Any]:
    """What a scorecard says of a judged file and of its list, on the same days and at the same
    costs: every return a year and after costs, every share of the whole book."""
    sessions, beside = judged.market.formation_sessions, judged.beside
    earned = judged.path.net_simple_returns(bps_per_side)
    listed = beside.held.net_simple_returns(bps_per_side)
    venue = None if judged.market.paper is None else judged.market.paper.venue
    annual = judged.market.annual_sessions
    ahead = lead(earned, listed, annual_sessions=annual)
    return {
        "span": {
            "first": sessions[0].isoformat(),
            "last": sessions[-1].isoformat(),
            "prices_through": judged.market.points[-1].holding_end_session.isoformat(),
            "sessions": len(sessions),
        },
        "strategy": _book(
            judged.path, earned, judged.if_worthless, judged.exits, bps_per_side, annual
        ),
        "held_list": _book(
            beside.held, listed, beside.if_worthless, beside.exits, bps_per_side, annual
        ),
        "lead": {"yearly": ahead.yearly, "error": ahead.error, "sessions_together": TOGETHER},
        "years": _years(sessions, earned, listed),
        "days_cut": judged.days_cut,
        "days_asked_again": judged.asked_again,
        "costs": {"basis_points_a_side": bps_per_side}
        if judged.market.paper is None
        else {
            "currency": judged.market.paper.venue.currency,
            "charges": float(judged.path.native_charges or 0),
            "list_charges": float(beside.held.native_charges or 0),
            "cash_left_by_lots": float(judged.path.cash_left_by_lots or 0),
            **(
                {"sizing": judged.path.order_sizing} if judged.path.order_sizing is not None else {}
            ),
            "paper_capital": float(
                judged.market.paper.capital or judged.market.paper.venue.paper_capital or 0
            ),
        },
        **(
            {"venue": venue.id, "index": venue.reference, "annual_sessions": annual}
            if venue is not None
            else {}
        ),
        "members_without_a_price": dict(beside.sessions_without_a_price),
        "market": judged.market.content_hash,
        "last_book": judged.last.document(),
        "not_measured": ["risk by the engine's model"],
    }


def _book(
    path: BookPath,
    net: FloatArray,
    if_worthless: BookPath,
    exits: Sequence[ListExit],
    bps_per_side: int,
    annual_sessions: float,
) -> dict[str, Any]:
    """One book's return, roughness, trading and holdings, from its returns after costs."""
    measured = evaluate_net_simple_return_path(
        net_simple_returns=net, annual_sessions=annual_sessions
    )
    unpaid = measured.annualized_return  # no name left it, so it is the same book
    if if_worthless.lost_all is not None:
        unpaid = -1.0  # it lost everything, which no path of returns goes on from
    elif if_worthless is not path:
        unpaid = evaluate_net_simple_return_path(
            net_simple_returns=if_worthless.net_simple_returns(bps_per_side),
            annual_sessions=annual_sessions,
        ).annualized_return
    held = path.executed_weights
    return {
        "yearly_return": measured.annualized_return,
        "yearly_volatility": measured.annualized_volatility,
        "deepest_fall": -measured.maximum_drawdown,
        "traded_a_year": float(path.one_way_turnovers.mean() * annual_sessions),
        "costs_a_year": float((path.gross_simple_returns - net).mean() * annual_sessions),
        "names_held": float(np.count_nonzero(held > TOLERANCE, axis=1).mean()),
        "largest_name": float(held.max()),
        "cash": float(1.0 - held.sum(axis=1).mean()),
        "left": [
            {
                "listing_id": left.listing_id,
                "session": left.session.isoformat(),
                "last_close": left.last_close.isoformat(),
                "share": left.share,
            }
            for left in exits
        ],
        "yearly_return_if_those_paid_nothing": unpaid,
    }


def _years(
    sessions: Sequence[date], earned: FloatArray, listed: FloatArray
) -> list[dict[str, Any]]:
    """Each calendar year's two returns, the first and the last as far as the span reaches."""
    years = np.array([session.year for session in sessions])
    return [
        {
            "year": int(year),
            "sessions": int(np.count_nonzero(years == year)),
            "strategy": float(np.prod(1.0 + earned[years == year]) - 1.0),
            "list": float(np.prod(1.0 + listed[years == year]) - 1.0),
        }
        for year in np.unique(years)
    ]


__all__ = [
    "GoneOn",
    "JudgedFile",
    "beside_its_average",
    "facts",
    "go_on",
    "judge_file",
    "played",
]
