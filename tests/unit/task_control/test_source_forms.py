"""What a run's rows come to in their forms, and how a row left out is named."""

from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import nullcontext
from datetime import UTC, date, datetime
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from alphalattice.control.task_control import source_forms
from alphalattice.control.task_control.source_child import rows_table
from alphalattice.control.task_control.source_forms import Filled, filled
from alphalattice.foundation.data_layer.observation_forms import Refused
from alphalattice.protocols.plugin_contract.data_source import DataSource

TEST_SOURCE = "src/alphalattice/control/task_control/source_forms.py"
READ = datetime(2026, 8, 5, 12, tzinfo=UTC)
DAYS = pd.DatetimeIndex(["2026-08-03", "2026-08-04", "2026-08-05"])
XNYS = SimpleNamespace(
    name="XNYS",
    tz=ZoneInfo("America/New_York"),
    weekmask="1111100",
    closes=pd.Series(DAYS.tz_localize("UTC") + pd.Timedelta(hours=20), index=DAYS),
)
SOURCE = {
    "names": "as ours",
    "may_change": "versions",
    "reach": ["api.example.org"],
    "terms": {"page": "https://example.org/terms", "may_keep": True},
}
PRICES = SOURCE | {
    "serves": "prices",
    "public_on": "close",
    "market": {"calendar": "XNYS", "currency": "USD"},
    "prices_are": "raw",
    "volume_is": "shares",
    "actions": "with",
    "columns": {"close": "Last", "day": "When"},
}
RATES = SOURCE | {
    "serves": "series",
    "public_on": "field",
    "unit": "percent",
    "columns": {"public": "released"},
}
BAR = {"name": "KO", "open": 5.0, "high": 6.0, "low": 4.5, "Last": 5.5, "volume": 2000}
RATE = {"name": "RATE", "day": "2026-08-03", "value": 5.3}


type Fills = Callable[..., Filled]


@pytest.fixture
def fills(monkeypatch: pytest.MonkeyPatch) -> Fills:
    """`filled` over some rows, where the form's own check refuses only what it is told to."""

    def run(declared: dict[str, Any], *rows: dict[str, Any], refuse: Any = ()) -> Filled:
        def checked(_connection: Any, _form: str, table: Any, *, sessions: Any = None) -> Any:
            assert (sessions is None) == (declared["serves"] == "series")
            out = {one.row for one in refuse}
            return table.take([at for at in range(table.num_rows) if at not in out]), [*refuse]

        monkeypatch.setattr(source_forms, "checked_rows", checked)
        monkeypatch.setattr(source_forms.storage, "memory", nullcontext)
        source = DataSource.model_validate_json(json.dumps(declared))
        calendar = None if source.market is None else XNYS
        table = rows_table([*rows], source, source.serves)
        return filled(source, "mine", table, calendar, read_at=READ, run="run")

    return run


def _bar(day: str, **more: Any) -> dict[str, Any]:
    return BAR | {"When": day, "split": 0, "dividend": None} | more


RANGE = ("unit", "low", "open", "close", "high", "volume")


@pytest.mark.proves("task_control.a_row_left_out_is_named_in_its_sources_words")
@pytest.mark.parametrize(
    ("row", "why", "reads", "held"),
    [
        (
            _bar("2026-08-03", high=5.2),
            "price_range",
            RANGE,
            {"open": 5.0, "high": 5.2, "low": 4.5, "Last": 5.5, "volume": 2000.0},
        ),
        (_bar("2026-08-02"), "no_session", ("date",), {}),
        (_bar("2026-08-05"), "public_after_read", ("public_at",), {}),
        (
            _bar("2026-08-03", currency="usd"),
            "needs_currency",
            ("unit", "currency"),
            {"currency": "usd"},
        ),
        (_bar("2026-08-03", bar="1h"), "bar_not_a_day", ("bar",), {"bar": "1h"}),
    ],
    ids=["out-of-its-range", "a-day-off", "a-day-still-open", "a-currency", "an-hour"],
)
def test_a_price_left_out_is_named_by_its_day_and_its_own_columns(
    fills: Fills, row: dict[str, Any], why: str, reads: tuple[str, ...], held: dict[str, Any]
) -> None:
    """The rest of the run stands. Only a day still open is no fault of the source's."""
    found = fills(PRICES, _bar("2026-08-04"), row, refuse=[Refused(1, why, reads)])
    [out] = found.left_out()["refused"]
    assert (out["name"], out["day"], out["why"], out["held"]) == ("KO", row["When"], why, held)
    assert found.tables["external_price"]["date"].to_pylist() == [date(2026, 8, 4)]
    assert bool(found.faults()) == (why != "public_after_read")


@pytest.mark.proves("task_control.a_row_left_out_is_named_in_its_sources_words")
def test_one_price_with_an_hour_makes_no_price_of_its_run_a_days_bar(fills: Fills) -> None:
    """The first hour of a day is midnight and would pass for the day; midnights alone are days."""
    hours = fills(PRICES, _bar("2026-08-03T00:00:00"), _bar("2026-08-03 15:30:00-04:00"))
    days = fills(PRICES, _bar("2026-08-03T00:00:00Z"), _bar("2026-08-04"))
    assert hours.tables["external_price"]["bar"].to_pylist() == ["00:00:00", "15:30:00"]
    assert days.tables["external_price"]["bar"].to_pylist() == ["1d", "1d"]


@pytest.mark.proves("task_control.a_row_left_out_is_named_in_its_sources_words")
def test_an_hour_that_says_no_zone_is_refused_and_never_guessed(fills: Fills) -> None:
    """Two releases of one day are two versions; a row with no value is counted, not refused."""
    at = [RATE | {"released": f"2026-08-04T08:{end}"} for end in ("30", "30-04:00", "45Z")]
    none = RATE | {"value": None, "released": "2026-08-04"}
    found = fills(RATES, none, *at, refuse=[Refused(0, "no_public_at", ("public_at",))])
    [bare] = found.refused
    assert (bare["why"], bare["held"]) == ("time_zone_missing", {"released": "2026-08-04T08:30"})
    stands = found.tables["macro_release"]
    assert [one.hour for one in stands["public_at"].to_pylist()] == [12, 8]
    assert len(set(stands["revision"].to_pylist())) == 2 and found.without_value == 1


@pytest.mark.proves("task_control.a_row_left_out_is_named_in_its_sources_words")
def test_a_split_and_a_dividend_told_with_a_price_fill_forms_of_their_own(fills: Fills) -> None:
    """0 and 1 are how sources write that nothing happened, and a day may bring an action alone."""
    alone = dict.fromkeys(("open", "high", "low", "Last", "volume"))
    rows = (_bar("2026-08-03", split=1), _bar("2026-08-04", split=2, dividend=0.5, **alone))
    held = {form: one["date"].to_pylist() for form, one in fills(PRICES, *rows).tables.items()}
    second = [date(2026, 8, 4)]
    assert held == {
        "external_price": [date(2026, 8, 3)],
        "external_split": second,
        "external_dividend": second,
    }
