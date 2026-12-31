"""A strategy's file as a book the engine can walk: the money in equal parts, one renewed a day.

The shared engine asks a book for its target at each session's close, fills it at the next open
and drifts it (`portfolio_backtesting`). `StrategyBook` answers with a file's own shares. All its
parts are opened on the first day, and one is due each session after that. The file is asked what
the due part holds, given what it truly holds now, and the answer is held to the limit on one name
across the whole book. The other parts trade nothing.

**A part's money stays its own.** Each part has its names and its cash, and what it earns moves
only itself. The engine says what it filled; since only the due part trades, whatever differs from
the target is that part's. A part that could not sell a name keeps it; the engine still fills what
it buys from the book's cash, and what that takes from another part's cash moves to it. A name that
left for want of a bar is the cash of the parts that held it, from that entry on.

**A name without a bar is stuck.** No order can be made in it on the day it is decided, so the due
part keeps what it holds of it, whatever the file asks. The names of the list that can be bought
share out what was asked of it past that, up to their limits, and all are cut alike where they do
not fit beside it: a list in equal shares is then the list's own book on such a day too
(`list_book.hold_the_list`). A held name that has left the list never gets more than was asked of
it, and what nobody can take stays cash.

**A part can be empty.** One that could not sell buys with the others' cash, so an all-cash part may
be left with nothing. It is still asked in its turn, and whatever it answers it stays empty.

**Two moments are kept apart.** The file is asked at the close, so what it is told it holds is
worth that close. Its shares are filled at the next open, so the part's money and the limit on one
name are those of that open. The night between the two is one no file may see. So an answer that
is what the part was told it holds means "leave it": the part trades nothing, where the same
shares of the next open's money would trade the night's moves away.

**A run can go on.** `LastBook` is what every part held once the last day was filled. Another book
opened on it is asked from the next day on, by the part that is due then, as if the two walks were
one.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import date
from typing import Any, Literal, Self

import numpy as np

from alphalattice.capabilities.portfolio_backtesting.contracts import (
    FloatArray,
    PortfolioTargetDecision,
    PortfolioWalkForwardError,
)
from alphalattice.capabilities.portfolio_backtesting.execution import TOLERANCE
from alphalattice.capabilities.portfolio_backtesting.name_limit import within_limit
from alphalattice.investment.portfolio_strategy_lab.application.list_book import Filled, ListMarket
from alphalattice.investment.portfolio_strategy_lab.application.lot_execution import PaperBook
from alphalattice.investment.portfolio_strategy_lab.policies.tranche_book import due_sleeves

NOTHING = 1e-12
"""A share this small is what rounding leaves of a name that was sold."""
_SAME = 1e-9
"""Two shares this close are one share, as far as a file's answer can tell."""


@dataclass(frozen=True, slots=True)
class PartAnswer:
    """What a file asked for on one day, and what its part got."""

    index: int
    """The day's place in the walk."""
    part: int
    """The part that was due; the first of them on the day that opens all."""
    held: Mapping[str, float]
    """What the file was told the part holds: each name's share of it at the day's close."""
    asked: Mapping[str, float]
    """The shares the file asked for."""
    stays: bool
    """Whether that is what the part holds, so that it is left as it is."""
    got: Mapping[str, float]
    """What the part held once the engine had filled the day: what could not be sold is in it, and
    what could not be bought is not."""
    cut: Mapping[str, float]
    """Each name the limit cut, with the share asked for it."""


@dataclass(frozen=True, slots=True)
class LastBook:
    """What every part of a strategy's book held once a run's last day was filled."""

    session: date
    """The last day the file was asked; its shares were filled at the next session's open."""
    days: int
    """How many days the file has been asked since the book was empty: whose part is due next."""
    names: tuple[Mapping[str, float], ...]
    """Each part's names by their listing, as shares of the whole book."""
    cash: tuple[float, ...]
    """Each part's cash, as a share of the whole book."""
    symbols: Mapping[str, str]
    """What the file calls each name held."""
    paper: PaperBook | None = None

    def document(self) -> dict[str, Any]:
        """The book as a sealed document keeps it."""
        parts = zip(self.names, self.cash, strict=True)
        return {
            "session": self.session.isoformat(),
            "days": self.days,
            "parts": [{"names": dict(names), "cash": cash} for names, cash in parts],
            "symbols": dict(self.symbols),
            **({"paper": self.paper.document()} if self.paper is not None else {}),
        }

    @classmethod
    def read(cls, document: Mapping[str, Any]) -> Self:
        """The book a document keeps."""
        return cls(
            date.fromisoformat(document["session"]),
            document["days"],
            tuple(part["names"] for part in document["parts"]),
            tuple(part["cash"] for part in document["parts"]),
            document["symbols"],
            paper=None if document.get("paper") is None else PaperBook.read(document["paper"]),
        )


class StrategyBook:
    """The parts of one strategy's file, walked over a list's market side (`walk_with_exits`) as
    the engine's decision provider.

    `filled` is the walk's `entry_observer`: the book must hear every fill before it is asked
    again.
    """

    def __init__(
        self,
        market: ListMarket,
        *,
        parts: int,
        largest_name: float,
        ask: Callable[[int, Mapping[str, float]], Mapping[str, float]],
        kept: Callable[[PartAnswer], None],
        exits_pay: float = 1.0,
        opened: LastBook | None = None,
        told: Mapping[str, float] | None = None,
        most: Mapping[str, float] | None = None,
    ) -> None:
        """Bind the file's own rules and the two roads out of the book.

        Args:
            market: The market side the engine walks.
            parts: How many equal parts the money is in.
            largest_name: The most one name may be of the whole book.
            ask: Asks the file for a day, by its place in this walk, with what the due part holds;
                its answer's shares are already checked (`strategy_authoring.answer`).
            kept: Takes each day's answer once the engine has filled it.
            exits_pay: What a name that leaves pays of its last close, as the walk is told.
            opened: The book to go on from, whose session is one of the market's; the file is
                asked from the next one on. Empty when omitted.
            told: What the due part holds, where the file was told it before this walk of one
                day; valued at the day's close when omitted.
            most: The most each name may be of the whole book on the one day this walk is of, where
                the owner of the money limits it below the file's own.

        Raises:
            PortfolioWalkForwardError: The market does not hold that session or a name in it, the
                parts are not as many, or a name that leaves pays less than its last close, which
                the last book does not say of the names that left with it.
        """
        self._market, self._names = market, market.ordered_listing_ids
        self._at = {name: at for at, name in enumerate(self._names)}
        self._largest, self._ask, self._kept, self._told = largest_name, ask, kept, told
        self._most = most
        self._unpaid = 1.0 - exits_pay
        self._held: FloatArray = np.zeros((parts, len(self._names)))
        """What each part holds of each name, as shares of the whole book."""
        self._cash: FloatArray = np.full(parts, 1.0 / parts)
        self._lost: FloatArray = np.zeros(parts)
        """What the last day's exits did not pay each part."""
        self._due: tuple[int, ...] = ()
        self._waiting: PartAnswer | None = None
        """The last day's answer, until the engine says what it filled."""
        self._before = 0
        """How many days the file had been asked before this walk."""
        self.opening: Filled | None = None
        """The entry this walk goes on from, as the engine takes it (`walk_with_exits`)."""
        if opened is not None:
            self._open(opened)

    def _open(self, last: LastBook) -> None:
        sessions = self._market.formation_sessions
        held = {name for names in last.names for name in names}
        if (
            last.session not in sessions
            or not held <= self._at.keys()
            or len(last.names) != len(self._held)
            or self._unpaid
        ):
            raise PortfolioWalkForwardError("portfolio_strategy_lab.strategy_book_walk_invalid")
        for part, names in enumerate(last.names):
            for name, share in names.items():
                self._held[part, self._at[name]] = share
        self._cash[:] = last.cash
        self._before = last.days
        self.opening = Filled(
            sessions.index(last.session), self._held.sum(axis=0), float(self._cash.sum())
        )

    @property
    def holdings(self) -> tuple[FloatArray, FloatArray]:
        """Each part's names and each part's cash, as shares of the whole book at the last fill."""
        return self._held.copy(), self._cash.copy()

    def last(self, symbols: Mapping[str, str]) -> LastBook:
        """The book as the last day's fill left it, with what the file calls each name."""
        parts = tuple(
            {self._names[at]: float(held[at]) for at in np.flatnonzero(held > NOTHING)}
            for held in self._held
        )
        return LastBook(
            self._market.formation_sessions[-1],
            self._before + len(self._market.formation_sessions) - self._first,
            parts,
            tuple(self._cash.tolist()),
            {name: symbols[name] for names in parts for name in names},
        )

    @property
    def _first(self) -> int:
        """The first row this walk asks."""
        return 0 if self.opening is None else self.opening.row + 1

    def filled(self, index: int, executed: FloatArray, cash: float) -> None:
        """Take what the engine filled at a day's open: the due part holds what is left once the
        others', which traded nothing, are taken from it. What any part held of a name that left
        there is its cash."""
        if self._waiting is None:
            raise PortfolioWalkForwardError("portfolio_strategy_lab.strategy_book_walk_invalid")
        due, gone = list(self._due), self._market.leaves[index]
        self._cash += self._held[:, gone].sum(axis=1)
        self._held[:, gone] = 0.0
        if len(due) == len(self._held):  # the first day opens every part alike
            self._held[:] = executed / len(due)
            self._cash[:] = cash / len(due)
        else:
            self._held[due] = self._cash[due] = 0.0
            if self._market.paper is not None:
                elsewhere = self._held.sum(axis=0)
                scale = np.divide(
                    executed, elsewhere, out=np.ones_like(executed), where=elsewhere > 0
                )
                self._held *= np.minimum(scale, 1.0)
            self._held[due] = np.maximum(executed - self._held.sum(axis=0), 0.0)
            others = float(self._cash.sum())
            if others > cash:  # the due part could not sell, and bought with the others' cash
                self._cash *= cash / others
            self._cash[due] = max(cash - others, 0.0)
        got = self._held[due].sum(axis=0)
        filled = self._shares(got, float(got.sum() + self._cash[due].sum()))
        self._kept(replace(self._waiting, got=filled))
        self._waiting = None

    def __call__(
        self,
        *,
        formation_index: int,
        reference_weights: object,
        pretrade_weights: FloatArray,
        decision_mode: Literal["REBALANCE", "HOLD"],
    ) -> PortfolioTargetDecision:
        """Answer the engine with the whole book, its due part renewed by the file.

        Args:
            formation_index: The day's row of the market.
            reference_weights: Not read: the book values each part at the close itself.
            pretrade_weights: The book at the next open, before it trades.
            decision_mode: Always REBALANCE, since a part is due each session.

        Returns:
            The whole book as target weights; what they leave is cash.

        Raises:
            PortfolioWalkForwardError: The engine asked for a hold, did not say what it filled, or
                holds another book than the parts together.
        """
        del reference_weights
        if decision_mode != "REBALANCE" or self._waiting is not None:
            raise PortfolioWalkForwardError("portfolio_strategy_lab.strategy_book_walk_invalid")
        day = formation_index - self._first
        due = list(due_sleeves(formation_index=self._before + day, tranches=len(self._held)))
        held = self._shown(due[0], formation_index) if self._told is None else self._told
        asked = self._ask(day, held)
        if self._before + day:
            self._drift(formation_index - 1)
        if np.abs(self._held.sum(axis=0) - pretrade_weights).max() > TOLERANCE:
            raise PortfolioWalkForwardError("portfolio_strategy_lab.strategy_book_parts_differ")
        self._lost = self._held[:, self._market.leaves[formation_index]].sum(axis=1) * self._unpaid
        money = float(self._held[due].sum() + self._cash[due].sum())
        stays = is_told(asked, held)
        cut: Mapping[str, float] = {}
        if money > NOTHING:
            wanted = self._shares(self._held[due].sum(axis=0), money) if stays else asked
            cut = self._renew(due, money, wanted, formation_index)
        self._due = tuple(due)
        self._waiting = PartAnswer(day, due[0], held, asked, stays, {}, cut)
        return PortfolioTargetDecision(
            target_weights=self._held.sum(axis=0),
            predicted_variance=None,
            requires_risk_forecast=False,
        )

    def _shown(self, part: int, index: int) -> dict[str, float]:
        """What a part holds at the day's close, each name's share of the part."""
        worth = self._held[part] * (1.0 + self._market.close_moves[index])
        return self._shares(worth, float(worth.sum() + self._cash[part]))

    def _shares(self, worth: FloatArray, money: float) -> dict[str, float]:
        """Each name something is held in, as its share of `money`."""
        found = np.flatnonzero(worth > NOTHING)
        return {self._names[at]: float(worth[at]) / money for at in found}

    def _renew(
        self, due: list[int], money: float, wanted: Mapping[str, float], index: int
    ) -> Mapping[str, float]:
        """Hold the wanted shares of the due part's `money`, as far as orders can be made and the
        limit on one name lets it; what the limit cut."""
        tradable, member = self._market.tradable[index], self._market.member[index]
        self._held[due] *= ~tradable
        stuck = float(self._held[due].sum()) / money
        others = self._held.sum(axis=0)
        free = {name: share for name, share in wanted.items() if tradable[self._at[name]]}
        total = None
        if stuck or len(free) < len(wanted):  # what cannot be bought is the others' to share
            past = math.fsum(wanted.values()) - stuck
            total = min(max(past, math.fsum(free.values())), 1.0 - stuck)
        within = within_limit(
            free,
            largest_name=self._largest,
            part=money,
            elsewhere={name: float(others[self._at[name]]) for name in free},
            departed=[name for name in free if not member[self._at[name]]],
            total=total,
            most=self._most,
        )
        for name, share in within.shares.items():
            self._held[due, self._at[name]] = money * share / len(due)
        self._cash[due] = money * max(0.0, within.cash - stuck) / len(due)
        return within.cut

    def _drift(self, index: int) -> None:
        """Take each part through a holding, as the engine took the whole book. The engine refuses
        a held name without a return, so one here is only what rounding left."""
        if self._market.paper is None:
            self._held *= 1.0 + np.nan_to_num(self._market.realized_simple_returns[index])
        else:
            move, dividends = self._market.paper.holding(index, self._held.sum(axis=0))
            self._cash += self._held @ dividends
            self._held *= move
        if self._market.paper is None:
            self._cash -= self._lost
        whole = float(self._held.sum() + self._cash.sum())
        self._held /= whole
        self._cash /= whole


def is_told(asked: Mapping[str, float], held: Mapping[str, float]) -> bool:
    """Whether a file answered with what it was told its part holds."""
    return asked.keys() == held.keys() and all(
        abs(share - held[name]) <= _SAME for name, share in asked.items()
    )


__all__ = ["NOTHING", "LastBook", "PartAnswer", "StrategyBook", "is_told"]
