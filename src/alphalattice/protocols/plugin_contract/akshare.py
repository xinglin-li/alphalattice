"""The map from akshare's daily prices of Shanghai, Shenzhen and Beijing to a source's rows.

A source that uses it imports `fetch` from here and declares akshare as its library; akshare is a
program apart, called by name in a process of its own (`library_run`), and nothing here imports it.
The prices come as they traded, and what a company gave its holders beside them.
"""

from __future__ import annotations

import json
from typing import Any

from alphalattice.protocols.plugin_contract.data_source import ASKS_LIBRARY, Ask

PRICES = ("open", "high", "low", "close", "volume")
_GIVEN = ("送股", "转增", "派息", "除权除息日")


def fetch(ask: Ask, get: Any) -> list[dict[str, Any]]:
    """The rows of what is asked, a stock named by its six digits."""
    if ask.part != "actions":
        days = {"start_date": f"{ask.first_day:%Y%m%d}", "end_date": f"{ask.last_day:%Y%m%d}"}
        told = _asked(ask, get, "stock_zh_a_hist_tx", **days, adjust="")
        return [
            {"name": name, "day": one["date"], **{price: one[price] for price in PRICES}}
            | {more: value for more, value in one.items() if more not in ("date", *PRICES)}
            for name, one in told
        ]
    given: dict[tuple[str, str], dict[str, Any]] = {}
    for name, one in _asked(ask, get, "stock_history_dividend_detail", indicator="分红"):
        day = str(one["除权除息日"])[:10]  # "None" until the company has set it
        if not str(ask.first_day) <= day <= str(ask.last_day):
            continue
        row = given.setdefault((name, day), {"shares": 0.0, "cash": 0.0, "beside": {}})
        row["shares"] += (one["送股"] or 0) + (one["转增"] or 0)
        row["cash"] += one["派息"] or 0
        row["beside"] |= {more: value for more, value in one.items() if more not in _GIVEN}
    return [  # each is told for ten shares held
        {
            **row["beside"],
            "name": name,
            "day": day,
            "split": 1 + row["shares"] / 10 if row["shares"] else None,
            "dividend": row["cash"] / 10 if row["cash"] else None,
        }
        for (name, day), row in given.items()
        if row["shares"] or row["cash"]
    ]


def _asked(ask: Ask, get: Any, function: str, **given: Any) -> list[tuple[str, dict[str, Any]]]:
    call = {
        "module": "akshare",
        "steps": [{"name": function, "with": {"symbol": "$NAME", **given}}],
        "each": list(ask.names),
        "absent": [],
    }
    found = get(ASKS_LIBRARY, call=json.dumps(call))
    return [(name, one) for name, answer in found.items() for one in answer or ()]
