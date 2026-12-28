"""Map the OpenBB standard rows a source asks for, whatever the vendor is."""

import json
from collections.abc import Mapping
from typing import Any, Final

from alphalattice.protocols.plugin_contract.data_source import ASKS_LIBRARY, Ask, DataSource

PRICES: Final = ("open", "high", "low", "close", "volume")
_RATIO: Final = ("split_ratio", "numerator", "denominator")
_PAID: Final = ("ex_dividend_date", "amount")


def fetch(ask: Ask, get: Any) -> list[dict[str, Any]]:
    """The rows of what is asked, each value under the standard model's own name for it."""
    source: DataSource = get.source
    if source.library is None or source.library.openbb is None:
        raise ValueError("library.openbb names the vendor's module and the model")
    asked = source.library.openbb
    if ask.part != "actions":
        rows = _rows(ask, get, asked.provider, asked.model, asked.asks)
        return [_row(source, name, one) for name, one in rows]
    splits = [
        _beside(one, "date", *_RATIO) | {"name": name, "day": one["date"], "split": _split(one)}
        for name, one in _rows(ask, get, asked.provider, "HistoricalSplits", {}, days=False)
        if str(ask.first_day) <= str(one["date"])[:10] <= str(ask.last_day)
    ]
    dividends = [
        _beside(one, *_PAID) | {"name": name, "day": one[_PAID[0]], "dividend": one[_PAID[1]]}
        for name, one in _rows(ask, get, asked.provider, "HistoricalDividends", {})
    ]
    held: dict[Any, dict[str, Any]] = {}
    payments: dict[Any, list[dict[str, Any]]] = {}
    currency = source.market.currency if source.market is not None else ""
    for one in [*splits, *dividends]:
        key = (one["name"], one["day"])
        row = held.setdefault(key, {"split": None, "dividend": None})
        row |= {k if row.get(k) in (None, v) else f"next_{k}": v for k, v in one.items()}
        if "dividend" in one:
            payments.setdefault(key, []).append(
                {"amount": one["dividend"], "currency": (one.get("currency") or currency).upper()}
            )
    for key, paid in payments.items():
        if len(paid) > 1:
            one_currency = len({one["currency"] for one in paid}) == 1
            held[key].pop("next_dividend", None)
            total = sum(float(one["amount"]) for one in paid)
            held[key].update(dividend=total if one_currency else None, dividend_payments=paid)
    return list(held.values())


def _row(source: DataSource, name: str, one: Mapping[str, Any]) -> dict[str, Any]:
    own = {"name": name, "day": one["date"]}
    if source.serves == "series":
        value = one["value"] if "value" in one else one[name]
        return _beside(one, "date", name) | own | {"value": value}
    own.update({key: one[key] for key in PRICES})
    if source.actions == "with":
        split = None if one.get("split_ratio") is None else _split(one)
        own |= {"split": split, "dividend": one.get("dividend")}
    return _beside(one, "date", name, *(_RATIO if "split" in own else ())) | own


def _beside(one: Mapping[str, Any], *said: str) -> dict[str, Any]:
    return {k: v for k, v in one.items() if k not in ("symbol", *said) and v is not None}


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
        "absent": ("EmptyDataError",),
    }
    return [
        (name, one)
        for name, answer in get(ASKS_LIBRARY, call=json.dumps(call)).items()
        if answer is not None
        for one in (answer["result"] if isinstance(answer, dict) else answer)
    ]
