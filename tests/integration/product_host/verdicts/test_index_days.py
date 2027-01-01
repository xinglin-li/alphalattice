"""What is told of a strategy somebody saw elsewhere, by what could make it say more than it knows.

Each row is one cause: what the product says, beside what may be said.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.product_host.composition import record_operations, tool_calls
from alphalattice.control.product_host.composition.strategy_scorecards import file_called
from alphalattice.control.product_host.verdicts import index_days
from alphalattice.control.task_control.file_list import read_list
from alphalattice.control.task_control.strategy_file import STRATEGY
from alphalattice.foundation.data_layer.history_entries import EntryTry
from alphalattice.foundation.data_layer.history_file_tries import Claim
from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
from alphalattice.foundation.feature_engine.runtime.file_lists import Lacks, NamedList
from alphalattice.foundation.feature_engine.runtime.strategy_tables import spelled
from alphalattice.investment.portfolio_strategy_lab.application import list_trial
from alphalattice.investment.portfolio_strategy_lab.application.priced_again import as_told
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_direction import direction
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_lead import Lead, Word
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_scorecard import (
    index_figures,
)
from alphalattice.kernel.identity import blake3_digest
from alphalattice.protocols.plugin_contract.readers import NotHeld
from tests.unit.portfolio_strategy_lab.application.test_priced_again import ran
from tests.unit.portfolio_strategy_lab.reporting.test_strategy_direction import card, held_by
from tests.unit.tools.compare.test_work import SWING, _compare, _course
from tests.unit.tools.table.test_curve import MARKET, SESSIONS, measured

TEST_SOURCE = "src/alphalattice/control/product_host/verdicts/index_days.py"
type Told = tuple[Any, Any]


def _curve(last_year: float) -> dict[str, Any]:
    """A curve just under the market until its last year, which gains `last_year` a day over it."""
    ours = MARKET - 0.0001 + np.where(np.arange(len(MARKET)) >= len(MARKET) - 252, last_year, 0.0)
    return measured(SESSIONS, np.cumprod(1.0 + ours), open_to=SESSIONS[-253].item())


def the_closed_year_of_a_curve(_: Path, _m: Any) -> Told:
    """Its last year alone would turn what is told of it beside the index, and turns nothing."""
    winner, loser = (_curve(by) for by in (0.01, -0.01))
    beside = winner["beside"]
    assert (beside["last"], beside["points_closed"]) == (str(SESSIONS[-253]), 252)
    assert any("curve_closed" in said.split("+") for said in winner["in_words"])
    of_the_index = ("lead", "beside")
    return tuple([one[part] for part in of_the_index] for one in (winner, loser))


def _index(monkeypatch: Any, opens: dict[date, float]) -> list[date]:
    """The index's opens by day; what comes back is the last day each read asked for."""
    asked: list[date] = []

    def read(_market: Any, _names: Any, _first: date, through: date) -> dict[str, Any]:
        asked.append(through)
        prices = SimpleNamespace(
            sessions=np.array([*opens], dtype="datetime64[D]"),
            open_split_adjusted=np.array([*opens.values()]),
            dividends=np.zeros(len(opens)),
        )
        return {"spy": prices}

    monkeypatch.setattr(index_days, "index_prices", lambda _: (None, "spy"))
    monkeypatch.setattr(index_days, "raw_prices", read)
    return asked


def _held(days: list[date]) -> list[dict[str, str]]:
    """Each day's holding: from the next open to the one after."""
    named = ("formation_session", "entry_session", "holding_end_session")
    return [
        dict(zip(named, map(str, three), strict=True))
        for three in zip(days, days[1:], days[2:], strict=False)
    ]


def the_index_beside_a_judged_file(tmp_path: Path, monkeypatch: Any) -> Told:
    """Nothing past the last holding it was judged on is asked for."""
    days = SESSIONS[:6].tolist()
    asked = _index(monkeypatch, dict.fromkeys(days, 100.0))
    index_days.index_returns(tmp_path, _held(days))
    return asked, [days[-1]]


def the_day_a_new_figure_may_read_to(tmp_path: Path, monkeypatch: Any) -> Told:
    """A year before the last session the index is held for."""
    asked = SimpleNamespace(raw_bar_sessions=lambda _: (date(2020, 1, 2), date(2026, 8, 3)))
    monkeypatch.setattr(index_days, "asked_index", lambda _: (asked, "spy"))
    monkeypatch.setattr(index_days, "prepared_index", lambda _: None)
    until = index_days.open_to(tmp_path)
    return until is not None and until <= date(2025, 8, 4), True


def a_day_the_index_has_no_price_on(tmp_path: Path, monkeypatch: Any) -> Told:
    """It leaves out the two holdings that need it, of all three alike, and never the index."""
    days = SESSIONS[:302].tolist()
    _index(monkeypatch, {day: 100.0 * 1.001**at for at, day in enumerate(days) if at != 40})
    held = _held(days)
    index = index_days.index_returns(tmp_path, held)
    ours = [
        0.5 if str(days[40]) in one.values() and at != 40 else 0.001 for at, one in enumerate(held)
    ]
    daily = {"sessions": [one["formation_session"] for one in held], "strategy": ours, "list": ours}
    said = index_figures(daily, index)
    yearly = [round(one["yearly_return"], 6) for one in (said, said["strategy"], said["list"])]
    return (said["sessions"], said["left_out"], *yearly), (298, 2, *[round(1.001**252 - 1, 6)] * 3)


def one_verdict_of_a_judged_file(_: Path, _m: Any) -> Told:
    """Beside the index it has the market's figures; a share asked with it keeps its own word,
    held to one comparison."""
    judged = _course("strategy:mine", 0.001 + SWING, kind="STRATEGY", judged=True)
    told = _compare(_course("SPY", kind="INDEX"), judged, _course("A", 0.001 + SWING))
    alone = _compare(_course("SPY", kind="INDEX"), _course("A", 0.001 + SWING))
    needs = [one.subjects[-1].figures["lead_needed"].value for one in (told, alone)]
    assert needs[0] == needs[1] and "judged_apart" in told.sentence
    kept = {name for name in told.subjects[1].figures if name.startswith(("lead", "more"))}
    return (kept, "verdict" in told.subjects[1].facts), (set(), False)


def what_idle_money_cost(_: Path, _m: Any) -> Told:
    """The rest of the gap is its choice of companies and their weights, and neither ends it."""
    average = {"lead": {"yearly": -0.002}, "changes": 74}
    kept, _lead = card(beside_its_average=average, carried_by={"cash": -0.004, "names": []})
    kept["strategy"] |= {"cash": 0.24}
    told = direction(kept, Lead(-0.039, 0.036), Word.LUCK, 0.123, None)
    points = {one["cause"]: round(one["points"], 6) for one in told["causes"]}
    ends = [one for one in told["changes"] if one["change"] == "stop" and one["answers"] == "cash"]
    assert held_by(told)[0] == "weights"
    return (points.get("cash", -0.004), points["weights"], ends), (-0.004, -0.033, [])


def a_figure_over_other_days(_: Path, _m: Any) -> Told:
    """The days both have are told, the others named, and no part of the gap is laid to them."""
    _prices, held = ran()
    days = held.market.formation_sessions
    ends = held.market.points[-1].holding_end_session
    claim = Claim("a page", None, 0.8, 2.5, str(days[50]), str(ends + timedelta(days=200)))
    told = as_told(claim, held, bps_per_side=5, todays=None)
    assert [one["step"] for one in told["steps"]][:2] == ["judged", "shared_days"]
    apart = [(one["first"], one["last"]) for one in told["not_compared"]]
    return (
        ("not_explained" in told, apart),
        (False, [(str(ends + timedelta(days=1)), claim.last)]),
    )


def a_held_name_without_a_close(_: Path, _m: Any) -> Told:
    """The clock's step cannot be told, is laid nothing, and says how many holdings it lacks."""
    _prices, held = ran()
    tradable = held.market.tradable.copy()
    tradable[100, 0] = False
    held = held._replace(market=replace(held.market, tradable=tradable))
    told = as_told(Claim("a page", None, 0.8), held, bps_per_side=5, todays=None)
    missing = [one for one in told["left_out"] if one["step"] == "at_the_close"]
    steps = [one["step"] for one in told["steps"]]
    return (missing, steps), (
        [{"step": "at_the_close", "why": "unpriced", "rows": 2}],
        ["judged", "its_costs"],
    )


def a_file_that_cannot_be_read(tmp_path: Path, _m: Any) -> Told:
    """What leads nowhere, or is no file, is no name of these bytes, and stops no answer."""
    folder = tmp_path / STRATEGY.folder
    (folder / "a.py").mkdir(parents=True)
    (folder / "mine.py").write_bytes(b"mine")
    return file_called(tmp_path, blake3_digest(b"mine")), "mine"


def asked_of_a_curve(name: str) -> Told:
    """Its kind is known by its name: nothing of it is opened to refuse it."""
    opened: list[str] = []

    def opens(*_asked: Any, **_how: Any) -> Any:
        opened.append("opened")
        raise NotHeld("analysis.name_unknown", asked=name)

    operations = SimpleNamespace(workspace_session=SimpleNamespace(workspace=None))
    with pytest.raises(NotHeld) as refused:
        tool_calls._taken(
            *(opens, ("SHARE", "INDEX"), opens, {}, operations, [name]),
            read_book=opens,
            allow_missing_book=False,
            every=True,
        )
    return (str(refused.value), opened), ("analysis.kind_not_taken", [])


def a_strategy_asked_of_a_curve(_: Path, _m: Any) -> Told:
    """A judged file is none of the kinds it takes."""
    return asked_of_a_curve("strategy:mine")


def the_book_asked_of_a_curve(_: Path, _m: Any) -> Told:
    """Nor is the running book, whose reading would open its days."""
    return asked_of_a_curve("book")


def the_tries_told_on_the_record(_: Path, _m: Any) -> Told:
    """The page of all that was done holds a file to as many tries as its scorecard does."""
    entry = EntryTry(
        *("trial", "completed", "Seen", None, 0, 0.04, 0.015, 2250, None, None),
        todays_members=False,
    )
    told = [record_operations._try_word(entry._replace(told=n), 1) for n in (1, 40)]
    return told, [Word.BETTER, Word.LUCK]


def a_table_of_another_exchange(_: Path, _m: Any) -> Told:
    """A Hong Kong name is one name in a table, in a file's list and in the market."""
    given = ["00700.HK", "0700.HK", "BRK-B", "brk.b"]
    listed = read_list("names: 00700.HK")
    assert listed is not None
    return [spelled(one) for one in given], [*listed.names * 2, "BRK.B", "BRK.B"]


def a_models_list_short_on_a_day(tmp_path: Path, monkeypatch: Any) -> Told:
    """A list by hand that a model ranks has thirty names on each day it is read, and one that a
    strategy holds has one."""
    day, refused = date(2026, 1, 5), []
    names = tuple(f"N{at:02}" for at in range(12))
    short = NamedList({day: names}, {}, across=True, ranked=False)
    monkeypatch.setattr(list_trial, "closed_sessions", lambda *_, **__: (day,))
    monkeypatch.setattr(list_trial, "is_dated", lambda _: False)
    monkeypatch.setattr(list_trial, "named_list", lambda *_, **__: short)
    monkeypatch.setattr(list_trial, "lacking", lambda *_: Lacks({}, {}))
    of = read_list(f"names: {', '.join(names)}")
    assert of is not None
    for model in (True, False):
        try:
            list_trial.entered_list(
                *(tmp_path, FeatureCatalog.load(), of, day, day), now_us=0, lived={}, model=model
            )
        except DataError as error:
            refused.append((model, error.failure.code))
    return refused, [(True, "strategy_judge.list_too_short")]


CAUSES: list[Callable[[Path, Any], Told]] = [
    the_closed_year_of_a_curve,
    the_index_beside_a_judged_file,
    the_day_a_new_figure_may_read_to,
    a_day_the_index_has_no_price_on,
    one_verdict_of_a_judged_file,
    what_idle_money_cost,
    a_figure_over_other_days,
    a_held_name_without_a_close,
    a_file_that_cannot_be_read,
    a_strategy_asked_of_a_curve,
    the_book_asked_of_a_curve,
    the_tries_told_on_the_record,
    a_table_of_another_exchange,
    a_models_list_short_on_a_day,
]


@pytest.mark.proves("product_host.a_strategy_seen_elsewhere_is_told_no_more_than_is_known")
@pytest.mark.parametrize("cause", CAUSES, ids=lambda one: one.__name__.replace("_", "-"))
def test_no_cause_makes_an_answer_say_more_than_is_known(
    cause: Callable[[Path, Any], Told], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    said, may_be_said = cause(tmp_path, monkeypatch)
    assert said == may_be_said
