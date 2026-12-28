"""What a library answers becomes a source's rows: each map on answers its library gives."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime
from functools import partial
from typing import Any

import pytest

from alphalattice.protocols.plugin_contract import akshare, ccxt, openbb
from alphalattice.protocols.plugin_contract.data_source import ASKS_LIBRARY, Ask, DataSource

TEST_SOURCE = "src/alphalattice/protocols/plugin_contract/openbb.py"
BAR = {"open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5, "volume": 10}
DECLARED: dict[str, Any] = {
    "serves": "prices",
    "names": "as ours",
    "public_on": "close",
    "may_change": "versions",
    "reach": ["api.example.org"],
    "pace": 50,
    "terms": {"page": "https://example.org/terms", "may_keep": True},
    "key": {"name": "mine_token", "location": "library"},
    "market": {"calendar": "XNYS", "currency": "USD"},
    "prices_are": "raw",
    "volume_is": "shares",
    "actions": "apart",
    "library": {
        "packages": ["openbb-core==1.6.0"],
        "sends_by": "python",
        "openbb": {"provider": "one", "model": "EquityHistorical", "asks": {"adjusted": False}},
    },
}
SERIES = {
    name: value
    for name, value in DECLARED.items()
    if name not in ("market", "prices_are", "volume_is", "actions", "key")
} | {"serves": "series"}


class _Library:
    """A `get` whose library answers what a case says, and that keeps what it was asked."""

    def __init__(self, answers: Callable[[dict[str, Any]], Any], **declared: Any) -> None:
        self.source = DataSource.model_validate_json(json.dumps(DECLARED | declared))
        self.answers, self.calls = answers, list[dict[str, Any]]()

    def __call__(self, address: str, *, call: str) -> Any:
        assert address == ASKS_LIBRARY
        self.calls.append(json.loads(call))
        return self.answers(self.calls[-1])


def _ask(part: str, *names: str, last: str = "2026-08-04") -> Ask:
    asked = {"names": names, "first_day": "2026-08-03", "last_day": last, "part": part}
    return Ask.model_validate_json(json.dumps(asked))


def _model(answers: Mapping[str, Any]) -> Callable[[dict[str, Any]], Any]:
    """OpenBB's answer by the standard model it is asked for."""
    return lambda call: answers[call["steps"][1]["with"]["model_name"]]


@pytest.mark.proves("plugin_contract.a_librarys_answer_is_one_form_whoever_the_vendor_is")
def test_every_vendor_of_a_standard_model_becomes_the_same_rows() -> None:
    """One vendor answers a list, another the same under `result` with a time and a field of its
    own; a name that is not held has no row, and the call has the key's place and not the key."""
    own = {"date": "2026-08-03T00:00:00", "change": 1, "symbol": "KO", **BAR}
    listed = _Library(_model({"EquityHistorical": {"KO": [{"date": "2026-08-03", **BAR}]}}))
    under = _Library(
        _model({"EquityHistorical": {"KO": {"result": [own], "metadata": {}}, "GONE": None}})
    )
    asked = _ask("prices", "KO", "GONE")
    [first], [second] = openbb.fetch(asked, listed), openbb.fetch(asked, under)
    assert first == {"name": "KO", "day": "2026-08-03", **BAR}
    assert second | {"day": second["day"][:10]} == first | {"change": 1}
    [call] = under.calls
    given = call["steps"][1]["with"]
    assert given["credentials"] == {"mine_token": "$KEY"} and call["each"] == ["KO", "GONE"]
    assert given["params"] == {
        "symbol": "$NAME",
        "start_date": "2026-08-03",
        "end_date": "2026-08-04",
        "adjusted": False,
    }


@pytest.mark.proves("plugin_contract.a_librarys_answer_is_one_form_whoever_the_vendor_is")
@pytest.mark.parametrize(
    "told",
    [
        {"numerator": 3.0, "denominator": 2.0},
        {"numerator": None, "denominator": None, "split_ratio": "3:2"},
        {"split_ratio": "3/2"},
        {"split_ratio": 1.5},
    ],
    ids=["two-numbers", "a-ratio-in-words", "a-fraction", "one-number"],
)
def test_a_split_is_one_number_however_a_vendor_tells_it(told: dict[str, Any]) -> None:
    """It stands beside that day's dividend; one outside the days asked is left, and a price that
    tells its own actions reads them the same way."""
    day, long_ago = {"date": "2026-08-04", **told}, {"date": "2001-01-02", **told}
    paid = {"ex_dividend_date": "2026-08-04", "amount": 0.5, "record_date": "2026-08-05"}
    split = day | {"record_date": "2026-08-03"}
    held = {"HistoricalSplits": {"KO": [long_ago, split]}, "HistoricalDividends": {"KO": [paid]}}
    row = {"name": "KO", "day": "2026-08-04", "split": 1.5, "dividend": 0.5}
    beside = {"record_date": "2026-08-03", "next_record_date": "2026-08-05"}
    assert openbb.fetch(_ask("actions", "KO"), _Library(_model(held))) == [row | beside]
    cash = {"amount": 0.25, "ex_dividend_date": paid["ex_dividend_date"]}
    held["HistoricalDividends"]["KO"].append(cash)
    [together] = openbb.fetch(_ask("actions", "KO"), _Library(_model(held)))
    assert together["dividend"] == 0.75
    assert together["dividend_payments"] == [
        {"amount": 0.5, "currency": "USD"},
        {"amount": 0.25, "currency": "USD"},
    ]
    cash["currency"] = "CAD"
    [mixed] = openbb.fetch(_ask("actions", "KO"), _Library(_model(held)))
    assert mixed["split"] == 1.5
    assert mixed["dividend"] is None
    assert mixed["dividend_payments"] == [
        {"amount": 0.5, "currency": "USD"},
        {"amount": 0.25, "currency": "CAD"},
    ]
    if "split_ratio" in told:
        bars = [{**day, **BAR, "dividend": 0.5}, {"date": "2026-08-03", **BAR}]
        within = _Library(_model({"EquityHistorical": {"KO": bars}}), actions="with")
        first, second = openbb.fetch(_ask("prices", "KO"), within)
        assert first == row | BAR
        assert (second["split"], second["dividend"]) == (None, None)


@pytest.mark.proves("plugin_contract.a_librarys_answer_is_one_form_whoever_the_vendor_is")
def test_a_series_is_read_by_its_value_or_by_its_own_name() -> None:
    """Most offices answer `value`; FRED's own model names the column by the series."""
    answers = {"VALUED": [{"date": "2026-08-03", "value": 4.1}], "DGS10": [{"DGS10": None}]}
    answers["DGS10"][0]["date"] = "2026-08-03"
    library = _Library(lambda _call: answers)
    library.source = DataSource.model_validate_json(json.dumps(SERIES))
    assert openbb.fetch(_ask("series", "VALUED", "DGS10"), library) == [
        {"name": "VALUED", "day": "2026-08-03", "value": 4.1},
        {"name": "DGS10", "day": "2026-08-03", "value": None},
    ]
    assert library.calls[0]["steps"][1]["with"]["credentials"] is None


@pytest.mark.proves("plugin_contract.a_librarys_answer_is_one_form_whoever_the_vendor_is")
def test_a_shanghai_stocks_ten_for_ten_and_its_cash_are_told_for_one_share() -> None:
    """akshare tells a gift for ten shares held; two gifts of one day are one row, and one with no
    day yet, or outside the days asked, is left."""
    bar = {"date": "2026-08-03", **BAR, "turnover": 0.1, "amount": 9.0}
    gift = {"送股": 2.0, "转增": 3.0, "派息": 10.0, "除权除息日": "2026-08-04", "进度": "实施"}
    cash = {"送股": None, "转增": 0.0, "派息": 5.0, "除权除息日": "2026-08-04"}
    gifts = [gift, cash, gift | {"除权除息日": None}, gift | {"除权除息日": "2001-01-02"}]
    held = {"stock_zh_a_hist_tx": {"600519": [bar]}, "stock_history_dividend_detail": {}}
    held["stock_history_dividend_detail"]["600519"] = gifts
    library = _Library(lambda call: held[call["steps"][0]["name"]])
    assert akshare.fetch(_ask("prices", "600519"), library) == [
        {"name": "600519", "day": "2026-08-03", **BAR, "turnover": 0.1, "amount": 9.0}
    ]
    assert akshare.fetch(_ask("actions", "600519"), library) == [
        {"name": "600519", "day": "2026-08-04", "split": 1.5, "dividend": 1.5, "进度": "实施"}
    ]
    asked = library.calls[0]["steps"][0]["with"]
    assert asked == {
        "symbol": "$NAME",
        "start_date": "20260803",
        "end_date": "20260804",
        "adjust": "",
    }


@pytest.mark.proves("plugin_contract.a_librarys_answer_is_one_form_whoever_the_vendor_is")
def test_a_coins_days_are_utcs_and_each_is_read_once() -> None:
    """ccxt answers candles by the instant they open. A long stretch is asked in parts; a candle an
    exchange adds before or after the part is left, and a pair it does not have is no row."""

    def day(at: date) -> int:
        return int(datetime(at.year, at.month, at.day, tzinfo=UTC).timestamp() * 1000)

    def answers(call: dict[str, Any]) -> dict[str, Any]:
        since = call["steps"][1]["with"]["since"]
        opened = [
            since + step * 86_400_000 for step in range(-1, call["steps"][1]["with"]["limit"] + 1)
        ]
        return {"BTC/USD": [[at, *BAR.values()] for at in opened], "GONE/USD": None}

    library = _Library(answers)
    fetch = partial(ccxt.candles, exchange="kraken", at_once=300)
    rows = fetch(_ask("prices", "BTC/USD", "GONE/USD", last="2027-08-03"), library)
    assert [row["day"] for row in rows] == sorted({row["day"] for row in rows})
    assert (rows[0], len(rows)) == ({"name": "BTC/USD", "day": date(2026, 8, 3), **BAR}, 366)
    assert rows[-1]["day"] == date(2027, 8, 3) and len(library.calls) == 2
    maker, asked = library.calls[0]["steps"]
    assert maker == {"name": "kraken", "with": {"config": {"requests_trust_env": True}}}
    assert asked["with"]["since"] == day(date(2026, 8, 3))
