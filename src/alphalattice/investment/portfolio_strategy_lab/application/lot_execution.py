"""Board-lot execution for a paper strategy book in its listing currency."""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal
from functools import reduce
from operator import mul
from typing import Any, Literal, NamedTuple

import numpy as np
import pyarrow as pa
from numpy.typing import NDArray

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.data.market_days import session_after
from alphalattice.capabilities.portfolio_backtesting.contracts import (
    FloatArray,
    PortfolioTargetDecision,
)
from alphalattice.capabilities.portfolio_backtesting.execution import TOLERANCE
from alphalattice.capabilities.portfolio_backtesting.segments import MarketEntry
from alphalattice.foundation.causal_outcomes.execution.contracts import (
    CausalExecutionSchedulePoint,
    LocalQAMarketSnapshot,
)
from alphalattice.foundation.data_layer.list_updates import LATEST, undated
from alphalattice.foundation.market_data_ops.sources.contracts import CorporateActionEvent
from alphalattice.foundation.market_data_ops.storage.listing_terms import HeldListingTerms, terms_on
from alphalattice.foundation.market_data_ops.storage.world_reads import SettlementCalendar
from alphalattice.markets import Market, market

_ZERO = Decimal(0)


class ListingLot(NamedTuple):
    """One tradable listing's held terms."""

    shares: int
    stamp_duty: bool


type LotSchedule = ListingLot | tuple[HeldListingTerms, ...]


type OrderSizing = Literal["whole_board_lots", "single_shares", "mixed"]


def one_lot(terms: LotSchedule | None, day: date) -> ListingLot:
    """Use the recorded lot and duty, or trade single taxable shares where terms are absent."""
    return _lot_and_source(terms, day)[0]


def _lot_and_source(terms: LotSchedule | None, day: date) -> tuple[ListingLot, bool]:
    """Return the terms used to size an order and whether they were recorded."""
    if isinstance(terms, ListingLot):
        return terms, True
    entry = terms_on(terms, day)
    if entry is None or entry.board_lot is None:
        return ListingLot(1, True), False
    return ListingLot(entry.board_lot, entry.stamp_duty is not False), True


@dataclass(frozen=True, slots=True)
class PaperBook:
    """The quantities and two kinds of cash at an entry."""

    shares: Mapping[str, int]
    cash: Decimal
    sales_due: Mapping[date, Decimal]
    marks: Mapping[str, Decimal] = field(default_factory=dict)

    @property
    def cash_with_sales(self) -> Decimal:
        """Cash at valuation, including proceeds that cannot yet fund an order."""
        return self.cash + sum(self.sales_due.values(), _ZERO)

    def value(self, marks: Mapping[str, Decimal]) -> Decimal:
        """Value the book at observed native prices."""
        return self.cash_with_sales + sum(
            (marks[name] * quantity for name, quantity in self.shares.items()), _ZERO
        )

    def document(self) -> dict[str, Any]:
        """Keep the entry's native book without rounding any monetary amount."""
        return {
            "shares": dict(self.shares),
            "cash": str(self.cash),
            "sales_due": {day.isoformat(): str(amount) for day, amount in self.sales_due.items()},
            "marks": {name: str(price) for name, price in self.marks.items()},
        }

    @classmethod
    def read(cls, document: Mapping[str, Any]) -> PaperBook:
        """Read the native book from a kept entry."""
        return cls(
            document["shares"],
            Decimal(document["cash"]),
            {
                date.fromisoformat(day): Decimal(amount)
                for day, amount in document["sales_due"].items()
            },
            {name: Decimal(price) for name, price in document.get("marks", {}).items()},
        )

    @classmethod
    def with_capital(cls, market: Market, *, capital: Decimal | None = None) -> PaperBook:
        """Start the book with an explicitly supplied or declared native amount."""
        initial = capital if capital is not None else Decimal(str(market.paper_capital or 0))
        if not initial.is_finite() or initial <= 0:
            raise ValueError(f"market.rule_unknown: {market.id} paper_capital")
        return cls({}, initial, {})


class PaperFill(NamedTuple):
    """The native amounts and resulting position for one entry."""

    book: PaperBook
    charges: Decimal
    cash_left_by_lots: Decimal
    traded: Decimal
    sizing: OrderSizing | None


class PaperPrices(NamedTuple):
    """One listing's printed opens and last closes, and actions in their native share basis."""

    opens: Mapping[date, Decimal]
    closes: Mapping[date, Decimal]
    splits: Mapping[date, Decimal]
    dividends: Mapping[date, Decimal]
    close_days: tuple[date, ...]
    anchor: tuple[date, Decimal] | None = None

    @classmethod
    def of(
        cls,
        bars: pa.Table,
        events: Sequence[CorporateActionEvent],
        *,
        split_adjusted: bool,
        later_basis: Decimal = Decimal(1),
    ) -> PaperPrices:
        """Undo the provider's share-basis adjustments before positioning and charging a lot."""
        splits = {
            event.effective_date: Decimal(str(event.new_shares_per_old_share))
            for event in events
            if event.new_shares_per_old_share is not None and event.action_kind == "SPLIT"
        }
        future = iter(sorted(splits.items()))
        next_split = next(future, None)
        scale = reduce(mul, splits.values(), later_basis)

        def native(day: date, price: float) -> Decimal:
            basis = reduce(mul, (ratio for at, ratio in splits.items() if at > day), later_basis)
            return Decimal(str(price)) * (basis if split_adjusted else 1)

        dividends: dict[date, Decimal] = {}
        for event in events:
            if event.action_kind == "CASH_DIVIDEND" and event.cash_amount is not None:
                day = event.effective_date
                dividends[day] = dividends.get(day, _ZERO) + native(day, event.cash_amount)
        opens, closes = {}, {}
        columns = bars.select(["session_date", "open", "close", "volume"]).to_pydict()
        for day, opened, closed, volume in zip(*columns.values(), strict=True):
            while next_split is not None and next_split[0] <= day:
                scale /= next_split[1]
                next_split = next(future, None)
            if not volume:
                continue
            multiplier = scale if split_adjusted else Decimal(1)
            if opened is not None and opened > 0:
                opens[day] = Decimal(str(opened)) * multiplier
            if closed is not None and closed > 0:
                closes[day] = Decimal(str(closed)) * multiplier
        return cls(opens, closes, splits, dividends, tuple(sorted(closes)))

    def mark(self, day: date) -> Decimal:
        """The open that traded, or the last printed close in the current share basis."""
        if day in self.opens:
            return self.opens[day]
        before = bisect_left(self.close_days, day)
        if before:
            last = self.close_days[before - 1]
            price = self.closes[last]
        elif self.anchor is not None and self.anchor[0] <= day:
            last, price = self.anchor
        else:
            raise LookupError(day)
        ratio = reduce(mul, (n for at, n in self.splits.items() if last < at <= day), Decimal(1))
        return price / ratio

    def cash_on(self, shares: Decimal, *, after: date, through: date) -> tuple[Decimal, Decimal]:
        """Value of the actions between two opens per starting position."""
        cash = _ZERO
        for day in sorted(self.splits.keys() | self.dividends.keys()):
            if after < day <= through:
                shares *= self.splits.get(day, Decimal(1))
                cash += shares * self.dividends.get(day, _ZERO)
        return shares, cash


def advance_paper_book(
    book: PaperBook,
    prices: Mapping[str, PaperPrices],
    *,
    after: date,
    through: date,
) -> PaperBook:
    """Carry quantities and dividends through the next open without placing an order."""
    shares, cash = dict(book.shares), book.cash
    for name in book.shares:
        quantity, dividend = prices[name].cash_on(
            Decimal(shares[name]), after=after, through=through
        )
        if quantity != int(quantity):
            raise ValueError(f"{name} has a fractional split entitlement through {through}")
        shares[name] = int(quantity)
        cash += dividend
        if not shares[name]:
            del shares[name]
    return PaperBook(shares, cash, book.sales_due)


def paper_opens(
    prices: Mapping[str, PaperPrices], day: date, names: Collection[str]
) -> dict[str, Decimal]:
    """Only listings with a real opening trade on this session."""
    return {
        name: prices[name].opens[day]
        for name in names
        if name in prices and day in prices[name].opens
    }


def paper_turnover(traded: Decimal, value: Decimal) -> float:
    """One-way turnover uses half the total change in share positions."""
    return float(traded / (2 * value))


class _Fees(NamedTuple):
    """The market's charge schedule for one entry date."""

    rates: tuple[Decimal, ...]
    tariff: Decimal
    duty: Decimal
    cent: Decimal
    dollar: Decimal

    @classmethod
    def of(cls, market: Market, day: date) -> _Fees:
        rates = tuple(
            Decimal(str(market.rule(name, day)))
            for name in ("venue_fee", "securities_levy", "financial_reporting_levy")
        )
        tariff, duty, cent, dollar = (
            Decimal(str(market.rule(name, day)))
            for name in (
                "venue_tariff",
                "standard_stock_stamp_duty",
                "fee_rounding_cent",
                "stamp_duty_rounding_up",
            )
        )
        return cls(rates, tariff, duty, cent, dollar)

    def charge(self, amount: Decimal, *, taxable: bool) -> Decimal:
        if amount == 0:
            return _ZERO
        fees = sum(
            ((amount * rate).quantize(self.cent, rounding=ROUND_HALF_UP) for rate in self.rates),
            self.tariff,
        )
        return fees + (
            (amount * self.duty).quantize(self.dollar, rounding=ROUND_CEILING) if taxable else _ZERO
        )


def _affordable(count: int, price: Decimal, budget: Decimal, fees: _Fees, taxable: bool) -> int:
    """Find the affordable lot count, including fixed and rounded charges."""
    low, high = 0, count
    for _ in range(count.bit_length()):
        if low == high:
            break
        middle = (low + high + 1) // 2
        cost = middle * price
        if cost + fees.charge(cost, taxable=taxable) <= budget:
            low = middle
        else:
            high = middle - 1
    return low


def _settlement_of(
    market: Market, first: date, last: date, *, moment_us: int | None = None, frozen: bool = False
) -> Callable[[date], date]:
    """Read the clearing axis once per walk, when a sale first needs it."""

    recorded: NDArray[np.datetime64] | None = None

    def settle(day: date) -> date:
        nonlocal recorded
        lag = int(market.rule("settlement_days", day))
        if not lag:
            return day
        if "half_day_settlement" not in market.rules:
            ordinary: date = session_after(market, day, lag)
            return ordinary
        if recorded is None:
            if frozen and moment_us is None:
                raise undated()
            calendar = SettlementCalendar(None, LATEST if moment_us is None else moment_us)
            recorded = calendar.settlement_days(market, first, last, moment_us=moment_us)
        following = int(recorded.searchsorted(np.datetime64(day, "D"), side="right")) + lag - 1
        if following >= len(recorded):
            end = (
                f"ends on {recorded[-1].item()}"
                if len(recorded)
                else "has no clearing days in the recorded window"
            )
            raise DataError(
                f"The recorded {market.id} clearing calendar {end}, "
                f"before the sale on {day} settles.",
                code="data.snapshot_incomplete",
            )
        due: date = recorded[following].item()
        return due

    return settle


def fill_paper_book(
    market: Market,
    day: date,
    book: PaperBook,
    *,
    equity: Decimal,
    target: Mapping[str, float],
    opens: Mapping[str, Decimal],
    lots: Mapping[str, LotSchedule],
    settle: Callable[[date], date] | None = None,
) -> PaperFill:
    """Fill at observed exchange opens and hold sale proceeds until the clearing date."""
    fees = _Fees.of(market, day)
    shares = dict(book.shares)
    cash = book.cash + sum((amount for due, amount in book.sales_due.items() if due <= day), _ZERO)
    pending = {due: amount for due, amount in book.sales_due.items() if due > day}
    sale = charges = traded = _ZERO
    used_workbook: set[bool] = set()
    bids: dict[str, tuple[int, Decimal, Decimal, ListingLot, bool]] = {}
    for name in sorted(shares.keys() | target.keys()):
        if name not in opens:
            continue
        price = opens[name]
        wanted = equity * Decimal(str(target.get(name, 0))) / price
        delta = wanted - shares.get(name, 0)
        if not delta:
            continue
        lot, recorded = _lot_and_source(lots.get(name), day)
        count = int(abs(delta) // lot.shares)
        amount = count * price * lot.shares
        if delta < 0 and count:
            cost = fees.charge(amount, taxable=lot.stamp_duty)
            if amount <= cost:
                continue
            sale += amount - cost
            charges += cost
            traded += amount
            shares[name] -= count * lot.shares
            used_workbook.add(recorded)
        elif delta > 0:
            quoted = amount + fees.charge(amount, taxable=lot.stamp_duty)
            bids[name] = (count, price * lot.shares, max(quoted, delta * price), lot, recorded)

    if sale:
        due = (settle or _settlement_of(market, day, day))(day)
        if due == day:
            cash += sale
        else:
            pending[due] = pending.get(due, _ZERO) + sale

    wished = sum((budget for _, _, budget, _, _ in bids.values()), _ZERO)
    scale = min(Decimal(1), cash / wished) if wished > 0 else _ZERO
    left = _ZERO
    for name, (count, price, budget, lot, recorded) in bids.items():
        budget = min(cash, budget * scale)
        filled = _affordable(count, price, budget, fees, lot.stamp_duty)
        amount = filled * price
        cost = fees.charge(amount, taxable=lot.stamp_duty)
        shares[name] = shares.get(name, 0) + filled * lot.shares
        cash -= amount + cost
        charges += cost
        traded += amount
        left += budget - amount - cost
        if filled:
            used_workbook.add(recorded)
    sizing: OrderSizing | None = None
    if traded:
        if used_workbook == {True, False}:
            sizing = "mixed"
        else:
            sizing = "whole_board_lots" if True in used_workbook else "single_shares"
    return PaperFill(
        PaperBook({name: qty for name, qty in shares.items() if qty}, cash, pending),
        charges,
        left,
        traded,
        sizing,
    )


@dataclass(frozen=True, slots=True)
class PaperMarket:
    """An exchange's native book inputs on the strategy's existing formation axis."""

    venue: Market
    listings: tuple[str, ...]
    points: tuple[CausalExecutionSchedulePoint, ...]
    prices: Mapping[str, PaperPrices]
    lots: Mapping[str, LotSchedule]
    capital: Decimal | None = None
    settlement_us: int | None = None
    frozen: bool = False

    def marks(self, day: date, names: Collection[str]) -> dict[str, Decimal]:
        """Value positions and refuse an unreadable mark by listing and date."""
        marks = {}
        for name in names:
            try:
                marks[name] = self.prices[name].mark(day)
            except LookupError as error:
                raise ValueError(f"{name} has no price for the book on {day}") from error
        return marks

    def weights(self, book: PaperBook, day: date) -> tuple[FloatArray, float]:
        """The listing and cash weights of the actual book at this open."""
        marks = self.marks(day, book.shares.keys())
        equity = book.value(marks)
        if equity <= _ZERO:
            return np.zeros(len(self.listings)), 1.0
        return (
            np.array(
                [
                    float(book.shares[name] * marks[name] / equity) if name in book.shares else 0.0
                    for name in self.listings
                ]
            ),
            float(book.cash_with_sales / equity),
        )

    def holding(self, row: int, held: FloatArray) -> tuple[FloatArray, FloatArray]:
        """Price and dividend factors per held weight from one open to the next."""
        point = self.points[row]
        day, end = point.entry_session, point.holding_end_session
        move = np.ones(len(self.listings))
        cash = np.zeros(len(self.listings))
        for at in np.flatnonzero(held > 0.0):
            prices = self.prices[self.listings[at]]
            shares, payout = prices.cash_on(Decimal(1), after=day, through=end)
            price = prices.mark(day)
            move[at] = float(prices.mark(end) * shares / price)
            cash[at] = float(payout / price)
        return move, cash

    def fill(
        self,
        book: PaperBook,
        day: date,
        target: FloatArray,
        *,
        eligible: Collection[str],
        settle: Callable[[date], date] | None = None,
    ) -> tuple[PaperFill, Decimal]:
        """Trade the same native book in judgment and daily settlement."""
        value = book.value(self.marks(day, book.shares.keys()))
        orders = dict(zip(self.listings, target, strict=True))
        opens = paper_opens(self.prices, day, eligible)
        filled = fill_paper_book(
            self.venue,
            day,
            book,
            equity=value,
            target=orders,
            opens=opens,
            lots=self.lots,
            settle=settle
            or _settlement_of(
                self.venue, day, day, moment_us=self.settlement_us, frozen=self.frozen
            ),
        )
        recorded = replace(filled.book, marks=self.marks(day, filled.book.shares.keys()))
        return filled._replace(book=recorded), value

    def payout(
        self, book: PaperBook, day: date, leaving: Collection[str], *, pays: Decimal = Decimal(1)
    ) -> PaperBook:
        """Transfer an exit at its last known mark to cash, without making an order."""
        shares = dict(book.shares)
        marks = self.marks(day, shares.keys() & set(leaving))
        paid = sum((shares.pop(name) * mark * pays for name, mark in marks.items()), _ZERO)
        return replace(
            book,
            shares=shares,
            cash=book.cash + paid,
            marks={name: book.marks[name] for name in shares},
        )


@dataclass(frozen=True, slots=True)
class HeldPaper:
    """The venue's terms and native account balances that a daily book carries."""

    venue: str
    lots: Mapping[str, LotSchedule]
    book: PaperBook

    def on(self, observed: LocalQAMarketSnapshot, *, at: date) -> PaperMarket:
        """Price a native settlement on the same observations its proposal can reach."""
        rows: dict[str, list[dict[str, Any]]] = {}
        actions: dict[str, list[CorporateActionEvent]] = {}
        for bar in observed.bars:
            rows.setdefault(bar.listing_id, []).append(
                {
                    "session_date": bar.session_date,
                    "open": bar.open,
                    "close": bar.close,
                    "volume": bar.volume,
                }
            )
        for action in observed.actions:
            actions.setdefault(action.listing_id, []).append(action)
        prices = {
            name: PaperPrices.of(
                pa.Table.from_pylist(
                    rows.get(name, ()),
                    schema=pa.schema(
                        [
                            ("session_date", pa.date32()),
                            ("open", pa.float64()),
                            ("close", pa.float64()),
                            ("volume", pa.int64()),
                        ]
                    ),
                ),
                actions.get(name, ()),
                split_adjusted=True,
                later_basis=Decimal(str(observed.later_split_basis.get(name, 1))),
            )
            for name in rows.keys() | self.book.marks.keys()
        }
        for name, mark in self.book.marks.items():
            prices[name] = prices[name]._replace(anchor=(at, mark))
        lots = dict(self.lots)
        lots.update(observed.listing_terms)
        return PaperMarket(
            market(self.venue),
            observed.ordered_listing_ids,
            observed.schedule,
            prices,
            lots,
            settlement_us=observed.settlement_us,
            frozen=True,
        )


class PaperWalk:
    """Fill and mark a book in its currency as the common engine asks for each entry."""

    def __init__(
        self,
        market: PaperMarket,
        *,
        book: PaperBook | None = None,
        after: int | None = None,
        leaves: Mapping[int, Collection[str]],
        exits_pay: float,
    ) -> None:
        """Carry the native book and a log of its entries across the execution axis."""
        self.market = market
        self.settle = (
            _settlement_of(
                market.venue,
                market.points[0].entry_session,
                market.points[-1].entry_session,
                moment_us=market.settlement_us,
                frozen=market.frozen,
            )
            if market.points
            else None
        )
        self.leaves = leaves
        self.pays = Decimal(str(exits_pay))
        self.book = book or PaperBook.with_capital(market.venue, capital=market.capital)
        self.at = None if after is None else market.points[after].entry_session
        self.net: list[float] = []
        self.charges = _ZERO
        self.cash_left_by_lots = _ZERO
        self.sizing: OrderSizing | None = None

    def before(self, day: date) -> PaperBook:
        """The retained entry with the actions between it and this open applied."""
        if self.at is None:
            return self.book
        return advance_paper_book(self.book, self.market.prices, after=self.at, through=day)

    def entry(self, row: int, decision: PortfolioTargetDecision) -> MarketEntry:
        """Fill at observed opens, then value this holding at the next open."""
        market = self.market
        point = market.points[row]
        day, end = point.entry_session, point.holding_end_session
        before = self.before(day)
        target = decision.target_weights
        eligible = market.listings if decision.decision_mode == "REBALANCE" else ()
        fill, value = market.fill(before, day, target, eligible=eligible, settle=self.settle)
        self.at, self.book = day, fill.book
        self.charges += fill.charges
        if fill.traded:
            self.cash_left_by_lots = fill.cash_left_by_lots
            self.sizing = fill.sizing
        executed, cash = market.weights(fill.book, day)
        if leaving := self.leaves.get(row):
            self.book = market.payout(fill.book, day, leaving, pays=self.pays)
        after = self.before(end)
        then = after.value(market.marks(end, after.shares.keys()))
        next_weights, next_cash = market.weights(after, end)
        self.net.append(float(then / value - 1))
        old_weights, _ = market.weights(before, day)
        missed = (
            sum(
                abs(old_weights[at] - target[at]) > TOLERANCE
                for at, name in enumerate(market.listings)
                if name not in market.prices or day not in market.prices[name].opens
            )
            if decision.decision_mode == "REBALANCE"
            else 0
        )
        return MarketEntry(
            executed,
            cash,
            paper_turnover(fill.traded, value),
            missed,
            next_weights,
            next_cash,
            float((then + fill.charges) / value - 1),
        )
