"""The map from ccxt's daily candles to a source's rows, whichever exchange is asked.

A source names its exchange in one line, `return candles(ask, get, "kraken")`, and declares ccxt as
its library; ccxt is a program apart, called by name in a process of its own (`library_run`), and
nothing here imports it. A coin trades every day, and its day is UTC's.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Final

from alphalattice.protocols.plugin_contract.data_source import ASKS_LIBRARY, Ask

_FIELDS: Final = ("open", "high", "low", "close", "volume")


def candles(ask: Ask, get: Any, exchange: str, *, at_once: int = 100) -> list[dict[str, Any]]:
    """Each pair's days on one exchange, a pair named as ccxt has it (`BTC/USD`).

    `at_once` is how many days a call asks for. Every exchange whose limit ccxt names answers a
    hundred; one that answers more is asked in fewer calls where its own limit is given.
    """
    rows, start = [], ask.first_day
    while start <= ask.last_day:
        end = min(ask.last_day, start + timedelta(days=at_once - 1))
        call = {
            "module": "ccxt",
            "steps": [
                # its one way out is the proxy its process is given
                {"name": exchange, "with": {"config": {"requests_trust_env": True}}},
                {
                    "name": "fetch_ohlcv",
                    "with": {
                        "symbol": "$NAME",
                        "timeframe": "1d",
                        "since": _instant(start),
                        "limit": at_once,
                    },
                },
            ],
            "each": list(ask.names),
            "absent": ["BadSymbol"],
        }
        for name, answer in get(ASKS_LIBRARY, call=json.dumps(call)).items():
            for opened, *held in answer or ():
                day = datetime.fromtimestamp(opened / 1000, UTC).date()
                if start <= day <= end:  # an exchange may begin a day early and end at today
                    rows.append({"name": name, "day": day, **dict(zip(_FIELDS, held, strict=True))})
        start = end + timedelta(days=1)
    return rows


def _instant(day: date) -> int:
    return int(datetime.combine(day, time(), UTC).timestamp() * 1000)
