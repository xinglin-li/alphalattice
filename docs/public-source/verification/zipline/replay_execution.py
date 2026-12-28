"""Execute a target-weight tape at the open using Zipline's blotter and ledger."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from math import isfinite
from typing import NamedTuple

import pandas as pd
from zipline.assets import Equity
from zipline.assets.exchange_info import ExchangeInfo
from zipline.finance.blotter.simulation_blotter import SimulationBlotter
from zipline.finance.commission import PerDollar
from zipline.finance.execution import MarketOrder
from zipline.finance.ledger import Ledger
from zipline.finance.slippage import EquitySlippageModel
from zipline.utils.calendar_utils import get_calendar


class NextOpen(EquitySlippageModel):
    def process_order(self, data, order):
        return data.current(order.asset, "open"), order.open_amount


@dataclass(frozen=True)
class Bar:
    open: float
    close: float
    volume: float


@dataclass(frozen=True)
class CashDividend:
    listing: str
    amount: float
    pay_date: date


@dataclass(frozen=True)
class Session:
    date: date
    bars: Mapping[str, Bar]
    target: Mapping[str, float] | None = None
    splits: tuple[tuple[str, float], ...] = ()
    dividends: tuple[CashDividend, ...] = ()
    departures: tuple[str, ...] = ()


class DividendPayment(NamedTuple):
    asset: Equity
    amount: float
    pay_date: pd.Timestamp


class OpeningPrices:
    def __init__(self, assets: dict[str, Equity]):
        self.assets = assets
        self.listings = {asset: listing for listing, asset in assets.items()}
        self.previous_close: dict[str, float] = {}

    def begin(self, session: Session) -> None:
        self.session = session
        self.current_dt = pd.Timestamp(session.date)

    def end(self) -> None:
        for listing, bar in self.session.bars.items():
            if isfinite(bar.close):
                self.previous_close[listing] = bar.close

    def current(self, asset: Equity, field: str) -> float:
        bar = self.session.bars.get(self.listings[asset])
        if bar is None or (field == "volume" and not isfinite(bar.open)):
            return 0.0 if field == "volume" else float("nan")
        return getattr(bar, field)

    def get_scalar_asset_spot_value(self, asset, field, dt, data_frequency):
        listing = self.listings[asset]
        open_price = self.current(asset, "open")
        if isfinite(open_price):
            return open_price
        return self.previous_close.get(listing, float("nan"))

    def get_dividends_with_ex_date(self, assets, date, asset_finder):
        return [
            DividendPayment(self.assets[item.listing], item.amount, pd.Timestamp(item.pay_date))
            for item in self.session.dividends
            if self.assets[item.listing] in assets
        ]

    def get_stock_dividends_with_ex_date(self, assets, date, asset_finder):
        return ()


def opening_values(sessions: tuple[Session, ...], capital: float) -> tuple[float, ...]:
    """Value each opening book before filling that session's market orders."""
    requested = pd.DatetimeIndex([session.date for session in sessions])
    if not len(requested) or not requested.is_monotonic_increasing or not requested.is_unique:
        raise ValueError("Supply distinct sessions in opening order.")
    calendar = get_calendar("XNYS")
    dates = calendar.sessions_in_range(requested[0], requested[-1])
    if not dates.equals(requested):
        raise ValueError("The recorded openings do not match Zipline's trading calendar.")
    if not isfinite(capital) or capital <= 0:
        raise ValueError("Capital must be finite and positive.")
    listings = sorted({listing for session in sessions for listing in session.bars})
    exchange = ExchangeInfo("NASDAQ", "NASDAQ", "US")
    assets = {
        listing: Equity(index, exchange, symbol=listing) for index, listing in enumerate(listings)
    }
    prices = OpeningPrices(assets)
    ledger = Ledger(dates, capital, "daily")
    blotter = SimulationBlotter(
        equity_slippage=NextOpen(), equity_commission=PerDollar(cost=0.0005)
    )
    order_style = MarketOrder()
    values = []
    for index, session in enumerate(sessions):
        prices.begin(session)
        day = prices.current_dt
        ledger.start_of_session(day)
        ledger.process_splits([(assets[listing], ratio) for listing, ratio in session.splits])
        ledger.process_dividends(day, None, prices)
        ledger.sync_last_sale_prices(day, prices)
        opening_value = ledger.portfolio.portfolio_value
        values.append(opening_value)
        for listing in session.departures:
            ledger.close_position(assets[listing], day, prices)
        if session.target is not None:
            held = {prices.listings[asset] for asset in ledger.portfolio.positions}
            blotter.set_date(day)
            for listing in sorted(held | session.target.keys()):
                asset = assets[listing]
                price = prices.current(asset, "open")
                if isfinite(price) and price > 0:
                    weight = session.target.get(listing, 0.0)
                    desired = round(weight * opening_value / price)
                    amount = desired - ledger.portfolio.positions[asset].amount
                    blotter.order(asset, amount, order_style)
            transactions, commissions, closed = blotter.get_transactions(prices)
            for transaction in transactions:
                ledger.process_transaction(transaction)
            for commission in commissions:
                ledger.process_commission(commission)
            blotter.prune_orders(closed)
            for asset in tuple(blotter.open_orders):
                blotter.cancel_all_orders_for_asset(asset)
        ledger.end_of_session(index)
        prices.end()
    return tuple(values)
