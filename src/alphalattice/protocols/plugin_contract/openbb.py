"""The one map from OpenBB's standard models to a source's rows, whoever the vendor is.

A source that OpenBB reads needs no code of its own: its file imports `fetch` from here, and its
`library.openbb` names the vendor's module and the model. OpenBB is a program apart, called by name
in a process of its own (`library_run`); nothing here imports it.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any, Final

from alphalattice.protocols.plugin_contract.data_source import ASKS_LIBRARY, Ask, DataSource

PRICES: Final = ("open", "high", "low", "close", "volume")
_NOTHING_HELD: Final = ("EmptyDataError",)


def fetch(ask: Ask, get: Any) -> list[dict[str, Any]]:
    """The rows of what is asked, each value under the standard model's own name for it."""
    source: DataSource = get.source
    if source.library is None or source.library.openbb is None:
        raise ValueError("library.openbb names the vendor's module and the model")
    asked = source.library.openbb
    if ask.part != "actions":
        return [
            {"name": name, "day": one["date"], **_values(source, name, one)}
            for name, one in _rows(ask, get, asked.provider, asked.model, asked.asks)
        ]
    splits = [
        (name, one["date"], _split(one), None)
        for name, one in _rows(ask, get, asked.provider, "HistoricalSplits", {}, days=False)
        if str(ask.first_day) <= str(one["date"])[:10] <= str(ask.last_day)
    ]
    dividends = [
        (name, one["ex_dividend_date"], None, one["amount"])
        for name, one in _rows(ask, get, asked.provider, "HistoricalDividends", {})
    ]
    return _together([*splits, *dividends])


def _values(source: DataSource, name: str, one: Mapping[str, Any]) -> dict[str, Any]:
    if source.serves == "series":  # FRED's own model names its column by the series
        return {"value": one["value"] if "value" in one else one[name]}
    split = None if one.get("split_ratio") is None else _split(one)
    acted = {"split": split, "dividend": one.get("dividend")}
    return {name: one[name] for name in PRICES} | (acted if source.actions == "with" else {})


def _split(one: Mapping[str, Any]) -> float:
    """How many shares one became: told as two numbers, or as `3:1`, `3/1` or 3."""
    if one.get("numerator") is not None and one.get("denominator") is not None:
        return float(one["numerator"]) / float(one["denominator"])
    into, _, of = str(one["split_ratio"]).replace("/", ":").partition(":")
    return float(into) / float(of or 1)


def _rows(
    ask: Ask, get: Any, provider: str, model: str, asks: Mapping[str, Any], *, days: bool = True
) -> list[tuple[str, dict[str, Any]]]:
    """Each name's rows of one model, asked of the vendor's module; none where it holds none."""
    source: DataSource = get.source
    within = {"start_date": str(ask.first_day), "end_date": str(ask.last_day)} if days else {}
    given = {
        "provider_name": provider,
        "model_name": model,
        "params": {"symbol": "$NAME", **within, **asks},
        "credentials": None if source.key is None else {source.key.name: "$KEY"},
    }
    call = {
        "module": "openbb_core.provider.query_executor",
        "steps": [{"name": "QueryExecutor", "with": {}}, {"name": "execute", "with": given}],
        "each": list(ask.names),
        "absent": _NOTHING_HELD,
    }
    found = get(ASKS_LIBRARY, call=json.dumps(call))
    return [
        (name, one)
        for name, answer in found.items()
        if answer is not None
        for one in (answer["result"] if isinstance(answer, dict) else answer)
    ]


def _together(acted: list[tuple[str, str, float | None, float | None]]) -> list[dict[str, Any]]:
    """One row for a name's day, whose split and dividend a vendor tells apart."""
    held: dict[tuple[str, str], dict[str, Any]] = {}
    for name, day, split, dividend in acted:
        row = held.setdefault(
            (name, day), {"name": name, "day": day, "split": None, "dividend": None}
        )
        row["split"] = split if row["split"] is None else row["split"]
        row["dividend"] = dividend if row["dividend"] is None else row["dividend"]
    return list(held.values())
