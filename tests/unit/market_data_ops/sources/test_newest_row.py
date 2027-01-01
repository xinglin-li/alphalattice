from __future__ import annotations

import copy
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import numpy as np
import pytest
from yfinance.data import lru_cache_freezeargs
from yfinance.scrapers.history import PriceHistory

from alphalattice.foundation.market_data_ops.sources.newest_row import (
    NewestRow,
    drop_after,
    regular_hours,
    settle,
)
from alphalattice.foundation.market_data_ops.sources.providers import YFinanceMarketDataProvider

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/sources/newest_row.py"
NEW_YORK = ZoneInfo("America/New_York")
MONDAY, TUESDAY, WEDNESDAY = date(2026, 12, 21), date(2026, 12, 22), date(2026, 12, 23)
REGULAR = 134.93
"""NVDA's regular close of Tuesday; its hourly bars with after-hours trades end at 135.8833."""


def _at(day: date, hour: int, minute: int = 0, second: int = 0) -> int:
    when = datetime(day.year, day.month, day.day, hour, minute, second, tzinfo=NEW_YORK)
    return int(when.timestamp())


def _single(price: float) -> float:
    return float(np.float32(price))


def _daily(row: tuple[float | None, ...], traded: int | None, price: float | None, **meta):
    """NVDA's daily answer through Tuesday, as Yahoo gave it on 2026-12-23."""
    rows = [(145.02, 145.93, 140.19, 141.44, 239648200), row]
    names = ("open", "high", "low", "close", "volume")
    quote = {name: [item[at] for item in rows] for at, name in enumerate(names)}
    facts = {"exchangeTimezoneName": "America/New_York", **meta}
    if traded is not None:
        facts["regularMarketTime"] = traded
    if price is not None:
        facts["regularMarketPrice"] = price
    result = {
        "timestamp": [_at(MONDAY, 9, 30), _at(TUESDAY, 9, 30)],
        "meta": facts,
        "indicators": {"quote": [quote], "adjclose": [{"adjclose": list(quote["close"])}]},
    }
    return {"chart": {"result": [result]}}


BEFORE_OPEN = (134.91, 136.45, 133.89, None, 203071043)
IN_SESSION = (133.91, 136.58, 133.607, None, 78216396)
"""Tuesday's row as Yahoo answered it on Wednesday at 12:16: Wednesday's own live values."""


def _hours(*sessions: date, end: int = 16, prior: float = 141.4, late: bool = False):
    """The regular hourly bars of the sessions, with one bar after the close when `late`; every
    session before Tuesday ends at `prior`."""
    bars = [(134.44, 136.0, 134.0, 135.0, 157522951), (135.0, 136.45, 133.89, 134.91, 17142792)]
    stamps, rows = [], []
    for day in sessions:
        stamps += [_at(day, 9, 30), _at(day, 10, 30)]
        rows += bars if day >= TUESDAY else [bars[0], (*bars[1][:3], prior, bars[1][4])]
        if late:
            stamps.append(_at(day, end))
            rows.append((135.9, 136.9, 135.8, 135.8833, 10))
    names = ("open", "high", "low", "close", "volume")
    quote = {name: [row[at] for row in rows] for at, name in enumerate(names)}
    meta = {
        "exchangeTimezoneName": "America/New_York",
        "tradingPeriods": [[{"start": _at(d, 9, 30), "end": _at(d, end)}] for d in sessions],
    }
    result = {"timestamp": stamps, "meta": meta, "indicators": {"quote": [quote]}}
    return {"chart": {"result": [result]}}


def _quote(previous: float = REGULAR, *actions: tuple[str, date, str], traded: date = WEDNESDAY):
    listed = {
        "regularMarketTime": _at(traded, 12, 16),
        "regularMarketPreviousClose": previous,
        "corporateActions": [
            {"meta": {"eventType": kind, "dateEpochMs": _at(day, 0) * 1000, "amount": amount}}
            for kind, day, amount in actions
        ],
    }
    return {"quoteResponse": {"result": [listed]}}


CLOSED = (134.91, 136.45, 133.89, _single(REGULAR), 203071043)
BUILT = (134.44, 136.45, 133.89, _single(REGULAR), round(174665743 * 1.4))
AFTERNOON = {"currentTradingPeriod": {"regular": {"start": _at(TUESDAY, 9, 30)}}}
AFTERNOON["currentTradingPeriod"]["regular"]["end"] = _at(TUESDAY, 16)
AT_CLOSE, NOON = _at(TUESDAY, 16), _at(WEDNESDAY, 12, 16)
BOTH = (MONDAY, TUESDAY, WEDNESDAY)


@pytest.mark.proves("market_data_ops.a_newest_row_is_its_sessions_own")
@pytest.mark.parametrize(
    ("answer", "hours", "quote", "became", "row"),
    [
        pytest.param(
            _daily((134.91, 136.45, 133.89, 134.93, 203071000), NOON, 135.975),
            None, None, NewestRow.AS_ANSWERED, (134.91, 136.45, 133.89, 134.93, 203071000),
            id="a settled row stands with no request",
        ),
        pytest.param(
            _daily(BEFORE_OPEN, AT_CLOSE, REGULAR), None, None, NewestRow.REGULAR_CLOSE, CLOSED,
            id="before the next open the regular price is the close",
        ),
        pytest.param(
            _daily(BEFORE_OPEN, _at(TUESDAY, 16, 0, 2), REGULAR, **AFTERNOON), None, None,
            NewestRow.REGULAR_CLOSE, CLOSED, id="after the close the same evening",
        ),
        pytest.param(
            _daily(BEFORE_OPEN, _at(TUESDAY, 13), REGULAR), None, None,
            NewestRow.REGULAR_CLOSE, CLOSED, id="a half day closes at one",
        ),
        pytest.param(
            _daily((107.2, 107.72, 106.13, None, 4139049), AT_CLOSE, 107.82), None, None,
            NewestRow.REGULAR_CLOSE, (107.2, _single(107.82), 106.13, _single(107.82), 4139049),
            id="a close past the row's range widens it",
        ),
        pytest.param(
            _daily(BEFORE_OPEN, _at(TUESDAY, 14), 135.2, **AFTERNOON), None, None,
            NewestRow.REMOVED, None, id="a price of a session still trading is no close",
        ),
        pytest.param(
            _daily(BEFORE_OPEN, _at(MONDAY, 16), 141.44), None, None, NewestRow.REMOVED, None,
            id="a halted name's price is of an earlier session",
        ),
        pytest.param(
            _daily(BEFORE_OPEN, None, REGULAR), None, None, NewestRow.REMOVED, None,
            id="a price with no time",
        ),
        pytest.param(
            _daily(IN_SESSION, NOON, 135.975), _hours(*BOTH), _quote(), NewestRow.PROVISIONAL,
            BUILT, id="in the session no value of the live row is kept",
        ),
        pytest.param(
            _daily(IN_SESSION, NOON, 135.975), _hours(*BOTH, end=13), _quote(),
            NewestRow.PROVISIONAL, BUILT, id="in the session after a half day",
        ),
        pytest.param(
            _daily(IN_SESSION, NOON, 135.975), _hours(*BOTH, late=True), _quote(),
            NewestRow.PROVISIONAL, BUILT, id="after-hours bars nobody asked for are left out",
        ),
        pytest.param(
            _daily(IN_SESSION, NOON, 135.975), _hours(*BOTH),
            _quote(REGULAR - 0.72, ("DIVIDEND", WEDNESDAY, "0.72")), NewestRow.PROVISIONAL, BUILT,
            id="a dividend effective this morning is added back",
        ),
        pytest.param(
            _daily(IN_SESSION, NOON, 135.975), _hours(*BOTH),
            _quote(REGULAR, ("DIVIDEND", date(2027, 1, 5), "0.262")), NewestRow.PROVISIONAL, BUILT,
            id="a later dividend is not",
        ),
        pytest.param(
            _daily(IN_SESSION, NOON, 135.975), _hours(*BOTH),
            _quote(REGULAR, ("SPLIT", WEDNESDAY, "2:1")), NewestRow.REMOVED, None,
            id="a split effective this morning proves no close",
        ),
        pytest.param(
            _daily(IN_SESSION, NOON, 135.975), _hours(*BOTH), _quote(REGULAR / 2),
            NewestRow.REMOVED, None, id="a close in other units",
        ),
        pytest.param(
            _daily(IN_SESSION, NOON, 135.975), _hours(*BOTH, prior=14.144), _quote(),
            NewestRow.REMOVED, None, id="hours in other units",
        ),
        pytest.param(
            _daily(IN_SESSION, NOON, 135.975), _hours(MONDAY, WEDNESDAY), _quote(),
            NewestRow.REMOVED, None, id="the session is not the one before",
        ),
        pytest.param(
            _daily(IN_SESSION, NOON, 135.975), _hours(*BOTH), _quote(traded=TUESDAY),
            NewestRow.REMOVED, None, id="the quote is of another session",
        ),
        pytest.param(
            _daily(IN_SESSION, NOON, 135.975), _hours(*BOTH), None, NewestRow.REMOVED, None,
            id="an answer that is no document",
        ),
    ],
)  # fmt: skip
def test_a_newest_row_is_its_sessions_own_or_no_row(answer, hours, quote, became, row):
    """The newest daily row holds only its own session's values: as answered, closed at the
    session's regular price, built from its regular hours and proved close, or removed."""
    document = copy.deepcopy(answer)
    asked: list[object] = []

    def ask(value):
        asked.append(value)
        return copy.deepcopy(value)

    state, session = settle(document, lambda start, end: ask(hours), lambda: ask(quote))
    chart = document["chart"]["result"][0]
    bars = chart["indicators"]["quote"][0]
    kept = tuple(bars[name][-1] for name in ("open", "high", "low", "close", "volume"))
    assert (state, session) == (became, None if became is NewestRow.AS_ANSWERED else TUESDAY)
    # A row the answer itself decides asks nothing more; any other asks each source once.
    traded = answer["chart"]["result"][0]["meta"].get("regularMarketTime")
    assert len(asked) == (2 if traded == NOON and became is not NewestRow.AS_ANSWERED else 0)
    if row is None:
        assert len(chart["timestamp"]) == 1
        assert kept == (145.02, 145.93, 140.19, 141.44, 239648200)
        assert chart["indicators"]["adjclose"][0]["adjclose"] == [141.44]
        return
    assert kept == row
    assert chart["indicators"]["adjclose"][0]["adjclose"][-1] == row[3]


@pytest.mark.proves("market_data_ops.a_newest_row_is_its_sessions_own")
@pytest.mark.parametrize(
    ("shares", "share"),
    [
        pytest.param((1.3, 1.2, 2.4, 1.25, 1.35), 1.3, id="its own median, past an expiry"),
        pytest.param((9.0, 1.3, 1.2, 2.4, 1.25, 1.35), 1.3, id="only the last five sessions"),
        pytest.param((1.2, 1.3, 2.4), 1.3, id="three sessions are enough"),
        pytest.param((1.2, 1.3), 1.4, id="two are not: every name's"),
        pytest.param((1.2, None, 1.3), 1.4, id="a session with no volume says nothing"),
    ],
)
def test_a_built_rows_volume_is_its_hours_times_the_names_own_share(shares, share):
    """A name's regular hours carry its own share of a day, read from its settled sessions."""
    answer = _daily(IN_SESSION, NOON, 135.975)
    chart = answer["chart"]["result"][0]
    days = [date(2026, 12, day) for day in (14, 15, 16, 17, 18, 21)][-len(shares) :]
    quote = chart["indicators"]["quote"][0]
    total = 174665743
    chart["timestamp"] = [_at(day, 9, 30) for day in (*days, TUESDAY)]
    for name, values in quote.items():
        values[:-1] = [values[0]] * len(days)
        if name == "volume":
            values[:-1] = [None if each is None else total * each for each in shares]
    chart["indicators"]["adjclose"][0]["adjclose"] = list(quote["close"])
    asked = []

    def hours(start, end):
        asked.append((start, end))
        return _hours(*days[-5:], TUESDAY, WEDNESDAY)

    assert settle(answer, hours, _quote) == (NewestRow.PROVISIONAL, TUESDAY)
    assert quote["volume"][-1] == round(total * share)
    assert asked == [(_at(days[-5:][0], 0), _at(date(2026, 12, 24), 0))]


@pytest.mark.proves("market_data_ops.a_newest_row_is_its_sessions_own")
def test_an_intraday_answer_keeps_only_regular_hours():
    """A gap in an older row is rebuilt from bars of regular hours alone."""
    document = regular_hours(_hours(MONDAY, TUESDAY, end=13, late=True))
    chart = document["chart"]["result"][0]
    assert chart["timestamp"] == [
        _at(day, hour, 30) for day in (MONDAY, TUESDAY) for hour in (9, 10)
    ]
    assert chart["indicators"]["quote"][0]["close"] == [135.0, 141.4, 135.0, 134.91]


@pytest.mark.proves("market_data_ops.a_newest_row_is_its_sessions_own")
def test_the_day_that_runs_is_cut_from_a_quote_that_gives_it_twice():
    """Gold on 2026-12-30 at 20:04 in New York, as Yahoo gave it: the day's own row has no close,
    and the quote of that minute stands beside it under the same date."""
    closes = [3564.199951171875, None, 3521.60009765625]
    quote = {name: [3609.2, 0.0, 0.0] for name in ("open", "high", "low")}
    chart = {
        "meta": {"exchangeTimezoneName": "America/New_York"},
        "timestamp": [1798520400, 1798606800, 1798679097],
        "indicators": {
            "quote": [quote | {"close": [*closes], "volume": [81766, 0, 0]}],
            "adjclose": [{"adjclose": [*closes]}],
        },
    }
    drop_after({"chart": {"result": [chart]}}, date(2026, 12, 29))
    (bars,), (adjusted,) = chart["indicators"]["quote"], chart["indicators"]["adjclose"]
    assert chart["timestamp"] == [1798520400]
    assert (bars["close"], bars["volume"], adjusted["adjclose"]) == (
        [closes[0]],
        [81766],
        closes[:1],
    )
    drop_after({"chart": {"result": None}}, date(2026, 12, 29))  # the library names it itself


@pytest.mark.proves("market_data_ops.a_newest_row_is_its_sessions_own")
def test_a_rate_chart_keeps_its_london_date_at_the_quote_minute(monkeypatch):
    """The latest quote is on Monday in London and still Sunday in UTC."""
    monkeypatch.setenv("ALPHALATTICE_NETWORK_DISABLED", "0")
    symbol = "HKD=X"
    zone = ZoneInfo("Europe/London")
    friday, monday = date(2026, 8, 7), date(2026, 8, 10)
    stamps = [
        int(datetime(2026, 8, 7, tzinfo=zone).timestamp()),
        int(datetime(2026, 8, 10, 0, 37, tzinfo=zone).timestamp()),
    ]
    result = {
        "meta": {
            "symbol": symbol,
            "instrumentType": "CURRENCY",
            "currency": "HKD",
            "exchangeName": "CCY",
            "exchangeTimezoneName": zone.key,
            "timezone": "BST",
            "gmtoffset": 3600,
            "priceHint": 3,
            "dataGranularity": "1d",
            "regularMarketTime": stamps[-1],
            "regularMarketPrice": 3.5,
            "validRanges": ["1d", "max"],
        },
        "timestamp": stamps,
        "indicators": {
            "quote": [
                dict(
                    open=[3.0, 3.0],
                    high=[4.0, 4.0],
                    low=[2.0, 2.0],
                    close=[3.5, 3.5],
                    volume=[0, 0],
                )
            ],
            "adjclose": [{"adjclose": [3.5, 3.5]}],
        },
    }

    def get(url, *, params, **options):
        assert url.endswith(f"/v8/finance/chart/{symbol}")
        assert params["interval"] == "1d"
        return SimpleNamespace(
            status_code=200, text="", json=lambda: {"chart": {"result": [result], "error": None}}
        )

    class Ticker:
        def __init__(self, requested, session):
            self._data = SimpleNamespace(get=get)
            self.symbol = requested

        def history(self, **options):
            assert options["repair"] is False
            return PriceHistory(self._data, self.symbol, zone.key, session=object()).history(
                **options
            )

    provider = YFinanceMarketDataProvider(Path("unused"))
    provider._runtime_module = SimpleNamespace(
        Ticker=Ticker, data=SimpleNamespace(lru_cache_freezeargs=lru_cache_freezeargs)
    )
    evidence = provider.fetch_hydration(
        listing_id="rate-hkd", provider_symbol=symbol, start=friday, end=monday
    )
    assert (evidence.quote_unit, evidence.instrument_type, evidence.quote_zone) == (
        "HKD",
        "CURRENCY",
        "Europe/London",
    )
    assert [row["session_date"] for row in evidence.daily_rows] == [
        friday.isoformat(),
        monday.isoformat(),
    ]
    assert not evidence.provisional_sessions
