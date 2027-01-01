"""The span a strategy's file is judged on.

integration: the exchange's calendar and its closing times are the product's own.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path

import numpy as np
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.task_control.strategy_authoring import STARTS
from alphalattice.control.task_control.strategy_file import read_strategy
from alphalattice.control.task_control.strategy_guard import StrategyRefused
from alphalattice.control.task_control.strategy_learning import Learns
from alphalattice.control.task_control.strategy_rule import Rule, text
from alphalattice.foundation.data_layer.history_file_results import BOOK_MEASURES
from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
from alphalattice.foundation.feature_engine.runtime.strategy_days import closed_sessions
from alphalattice.foundation.feature_engine.runtime.strategy_tables import KeptRows, TableDays
from alphalattice.investment.portfolio_strategy_lab.application import strategy_trial
from alphalattice.investment.portfolio_strategy_lab.application.dated_trial import (
    YEARS_NOT_IN,
    DatedInputs,
)
from tests.integration.portfolio_strategy_lab.application.test_strategy_judge import (
    days_of,
    entry_and_start,
    market,
)

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/application/strategy_trial.py"

EQUAL_SHARES = STARTS["hold-the-list"]
NOW = int(datetime(2026, 12, 23, 12, tzinfo=UTC).timestamp() * 1_000_000)


def holds(monkeypatch: pytest.MonkeyPatch, first: date, last: date) -> None:
    """A workspace that holds prices from one session to another, of a list judged as it held it."""
    monkeypatch.setattr(strategy_trial, "sessions_held", lambda _workspace, **_named: (first, last))
    monkeypatch.setattr(strategy_trial, "is_dated", lambda _: False)


@pytest.mark.proves("portfolio_strategy_lab.a_file_is_judged_where_it_can_be_shown_a_year")
def test_a_file_is_judged_from_a_year_in_to_a_year_before_the_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """2023 has 250 sessions, so the 253rd, the first with a year of returns behind it, is the
    third of 2024. The span ends on the last session a year before the last one held, and it is
    known what the file came to at that session's own close, a short day's too."""
    holds(monkeypatch, date(2023, 1, 3), date(2026, 11, 29))

    span = strategy_trial.judged_span(tmp_path, now_us=NOW)

    assert (span.first, span.last) == (date(2024, 1, 4), date(2025, 11, 28))
    # The day after Thanksgiving closes at one in New York.
    assert datetime.fromtimestamp(span.closes_us / 1e6, UTC) == datetime(
        2025, 11, 28, 18, tzinfo=UTC
    )


@pytest.mark.proves("portfolio_strategy_lab.a_file_is_judged_where_it_can_be_shown_a_year")
def test_a_file_that_learns_is_judged_after_what_it_learns_from(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its first fit needs its sessions behind it, and the return that followed the last of them:
    65 sessions more than another file. Asked to learn from more than there is, it is told so."""
    holds(monkeypatch, date(2023, 1, 3), date(2026, 11, 29))

    span = strategy_trial.judged_span(tmp_path, Learns("quarter", 60, 5), now_us=NOW)
    with pytest.raises(DataError, match="and 1281 sessions more to learn from"):
        strategy_trial.judged_span(tmp_path, Learns("quarter", 1260, 21), now_us=NOW)

    between = closed_sessions(date(2024, 1, 4), span.first, known_us=NOW)
    assert (len(between), span.last) == (66, date(2025, 11, 28))


@pytest.mark.proves("portfolio_strategy_lab.a_file_is_judged_where_it_can_be_shown_a_year")
def test_a_workspace_with_too_little_history_judges_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two years and a half are a year to be shown and half a year to be judged on."""
    holds(monkeypatch, date(2024, 6, 3), date(2026, 12, 22))

    with pytest.raises(DataError, match="2024-06-03 to 2026-12-22") as refused:
        strategy_trial.judged_span(tmp_path, now_us=NOW)

    assert refused.value.failure.code == "strategy_judge.history_too_short"


@pytest.mark.proves("portfolio_strategy_lab.a_file_is_judged_where_it_can_be_shown_a_year")
@pytest.mark.parametrize(("sessions", "tells"), [(503, False), (504, True)], ids=["short", "two"])
def test_a_chance_is_scored_from_the_shortest_span_a_word_is_spoken_over(
    sessions: int, tells: bool
) -> None:
    """One session under two years the lead means nothing, so it settles no chance either."""
    book = {name.removeprefix("book_"): 0.1 for name in BOOK_MEASURES}
    scorecard = {
        "span": {"sessions": sessions},
        "lead": {"yearly": 0.03, "error": 0.01},
        "strategy": book,
        "held_list": book,
        "years": [],
        "daily": {"sessions": ["2025-01-02"], "strategy": [0.01], "list": [0.0]},
    }

    assert strategy_trial.file_result(scorecard, "blake3:a").tells is tells


def table(name: str, first: date) -> TableDays:
    """A kept table with one row, known a session after its own."""
    held = closed_sessions(date(2023, 1, 3), date(2026, 11, 29), known_us=NOW)
    sessions = np.asarray(held, dtype="datetime64[D]")
    days, symbols = np.array([first], dtype="datetime64[D]"), np.array(["KO"], dtype=object)
    rows = KeptRows(name, "blake3:t", ("score",), days, symbols, np.ones((1, 1)), 1)
    return TableDays([rows], {}, sessions=sessions, within=None)


@pytest.mark.proves("portfolio_strategy_lab.a_table_is_judged_on_the_days_and_names_it_has")
@pytest.mark.parametrize(
    ("row", "learns", "first"),
    [
        pytest.param(date(2023, 6, 1), None, date(2024, 1, 4), id="before-the-usual-first-day"),
        pytest.param(date(2024, 5, 31), None, date(2024, 6, 3), id="the-day-its-row-was-known"),
        pytest.param(
            date(2024, 5, 31), Learns("quarter", 3, 1), date(2024, 6, 7), id="after-what-it-learns"
        ),
    ],
)
def test_a_file_is_judged_from_the_first_row_of_its_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, row: date, learns: Learns | None, first: date
) -> None:
    holds(monkeypatch, date(2023, 1, 3), date(2026, 11, 29))
    if learns:
        assert learns.needed == 4

    span = strategy_trial.judged_span(tmp_path, learns, now_us=NOW, tables=table("T", row))

    usual = strategy_trial.judged_span(tmp_path, learns, now_us=NOW)
    assert (span.first, span.last) == (max(first, usual.first), date(2025, 11, 28))


@pytest.mark.proves("portfolio_strategy_lab.a_table_is_judged_on_the_days_and_names_it_has")
def test_a_table_with_less_than_a_year_to_judge_is_refused_with_both_days(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The latest day named is one a table may begin on, and the session after it is not."""
    holds(monkeypatch, date(2023, 1, 3), date(2026, 11, 29))
    judged = closed_sessions(date(2024, 1, 4), date(2025, 11, 28), known_us=NOW)
    latest, late = judged[-strategy_trial.LEAST], judged[-strategy_trial.LEAST + 1]

    with pytest.raises(StrategyRefused) as refused:
        strategy_trial.judged_span(tmp_path, now_us=NOW, tables=table("T", latest))

    assert refused.value.code == "strategy.table_starts_late"
    assert "the table T" in refused.value.detail
    assert late.isoformat() in refused.value.detail and latest.isoformat() in refused.value.detail
    before = judged[-strategy_trial.LEAST - 1]
    span = strategy_trial.judged_span(tmp_path, now_us=NOW, tables=table("T", before))
    assert span.first == latest

    days = closed_sessions(date(2023, 1, 3), date(2026, 11, 29), known_us=NOW)
    sessions = np.asarray(days, dtype="datetime64[D]")

    def scores(cutoff: date) -> TableDays:
        rows = KeptRows(
            "scores",
            "blake3:scores",
            ("score",),
            sessions,
            np.full(len(days), "KO"),
            np.ones((len(days), 1)),
            0,
            knowledge_ends=cutoff,
        )
        return TableDays([rows], {}, sessions=sessions, within=None)

    enough = date(2024, 5, 31)
    later = strategy_trial.judged_span(tmp_path, now_us=NOW, tables=scores(enough))
    assert later.first == date(2024, 6, 3) and later.last == date(2025, 11, 28)
    short = date(2025, 10, 31)
    with pytest.raises(strategy_trial.ModelReadAhead) as refused:
        strategy_trial.judged_span(tmp_path, now_us=NOW, tables=scores(short))
    error = refused.value
    assert (error.code, error.cutoff, error.through) == (
        "strategy.model_may_have_read_ahead",
        short,
        later.last,
    )
    assert error.missing == strategy_trial.LEAST - sum(short < day <= later.last for day in days)
    assert error.retry_on > date(2026, 11, 29)


@pytest.mark.proves("portfolio_strategy_lab.a_file_is_judged_where_it_can_be_shown_a_year")
def test_a_try_starts_once_the_prices_of_its_list_are_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """While they are still to come the file has asked nothing, so nothing starts and nothing is
    counted; the same entry starts later."""
    side, started = market(rows=73), []
    strategy = read_strategy(EQUAL_SHARES.encode())
    asked, begin = entry_and_start(tmp_path, side, strategy.hash)

    def owed(*_: object, **__: object) -> None:
        raise DataError("prices of 3 are still to come in", code=YEARS_NOT_IN)

    monkeypatch.setattr(strategy_trial, "is_dated", lambda _: True)
    monkeypatch.setattr(strategy_trial, "dated_inputs", owed)
    monkeypatch.setattr(strategy_trial, "ledger", lambda: (None, "w"))
    monkeypatch.setattr(strategy_trial, "judged_before", lambda *_: True)
    with pytest.raises(DataError, match="still to come in"):
        strategy_trial.judge_try(
            *(tmp_path, FeatureCatalog.load(), strategy, asked, lambda: started.append(1)),
            *(tmp_path,),
            now_us=NOW,
            lived={},
            keep=str,
        )

    assert (asked.state, started) == ("registered", [])
    assert begin().trial_id


@pytest.mark.proves("portfolio_strategy_lab.a_file_is_judged_where_it_can_be_shown_a_year")
def test_a_list_that_cannot_be_held_starts_no_try(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It is tried before the try starts, so the file is asked nothing and nothing is counted."""
    side, started, asked = market(rows=73), list[int](), list[object]()
    strategy = read_strategy(EQUAL_SHARES.encode())
    days, entered = days_of(side), entry_and_start(tmp_path, side, strategy.hash)[0]
    side = replace(side, tradable=np.zeros_like(side.tradable))
    monkeypatch.setattr(strategy_trial, "is_dated", lambda _: True)
    monkeypatch.setattr(
        strategy_trial, "dated_inputs", lambda *_, **__: DatedInputs(side, days, {})
    )
    monkeypatch.setattr(strategy_trial, "ledger", lambda: (None, "w"))
    monkeypatch.setattr(strategy_trial, "judged_before", lambda *_: True)
    monkeypatch.setattr(strategy_trial, "FileRun", lambda *of, **_: asked.append(of))

    with pytest.raises(DataError) as refused:
        strategy_trial.judge_try(
            *(tmp_path, FeatureCatalog.load(), strategy, entered, lambda: started.append(1)),
            *(tmp_path,),
            now_us=NOW,
            lived={},
            keep=str,
        )

    assert refused.value.failure.code == "strategy_judge.list_cannot_be_held"
    assert (started, asked) == ([], [])


@pytest.mark.proves("portfolio_strategy_lab.a_file_is_judged_where_it_can_be_shown_a_year")
@pytest.mark.parametrize(
    ("state", "refused_by"),
    [
        ("registered", "strategy_judge.too_few_prices"),
        ("running", "strategy_judge.list_cannot_be_held"),
        ("completed", "strategy_judge.list_cannot_be_held"),
    ],
)
def test_a_thin_year_of_the_workspaces_own_list_starts_no_try(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, state: str, refused_by: str
) -> None:
    """A list read as it is today is held to the share of priced days one read as it was then is:
    the year is named before the file is asked anything, and nothing is counted. A try that had
    begun before is not asked that, and goes on to what else its list lacks."""
    side, started, asked = market(rows=73), list[int](), list[object]()
    strategy = read_strategy(EQUAL_SHARES.encode())
    days, entered = days_of(side), entry_and_start(tmp_path, side, strategy.hash)[0]
    entered, thin = replace(entered, state=state), np.zeros_like(side.tradable)
    monkeypatch.setattr(strategy_trial, "is_dated", lambda _: False)
    monkeypatch.setattr(strategy_trial, "days_asked", lambda *_, **__: (days, None))
    monkeypatch.setattr(strategy_trial, "market_then", lambda *_: None)
    monkeypatch.setattr(
        strategy_trial, "read_list_market", lambda *_, **__: replace(side, tradable=thin)
    )
    monkeypatch.setattr(strategy_trial, "ledger", lambda: (None, "w"))
    monkeypatch.setattr(strategy_trial, "judged_before", lambda *_: True)
    monkeypatch.setattr(strategy_trial, "FileRun", lambda *of, **_: asked.append(of))

    with pytest.raises(DataError) as refused:
        strategy_trial.judge_try(
            *(tmp_path, FeatureCatalog.load(), strategy, entered, lambda: started.append(1)),
            *(tmp_path,),
            now_us=NOW,
            lived={},
            keep=str,
        )

    assert refused.value.failure.code == refused_by
    assert (started, asked) == ([], [])


@pytest.mark.proves("portfolio_strategy_lab.a_table_is_judged_on_the_days_and_names_it_has")
def test_a_table_that_lacks_a_member_is_refused_before_any_child_is_asked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its table has a row of two names on every day and of no other: the judge names the rest,
    and the file is asked nothing."""
    side = market(rows=73)
    strategy = read_strategy(text(Rule("T", "s", names=1, keep=2), file="f", within=0).encode())
    called = {name: f"{name}.US" for name in side.ordered_listing_ids}
    sessions = np.asarray(side.formation_sessions, dtype="datetime64[D]")
    held = KeptRows(
        *("T", "blake3:t", ("s",), np.repeat(sessions, 2)),
        np.array(["N00.US", "N01.US"] * len(sessions), dtype=object),
        np.ones((2 * len(sessions), 1)),
        0,
    )
    children: list[object] = []
    days = replace(days_of(side), called=called)
    monkeypatch.setattr(strategy_trial, "is_dated", lambda _: True)
    monkeypatch.setattr(
        strategy_trial, "dated_inputs", lambda *_, **__: DatedInputs(side, days, {})
    )
    monkeypatch.setattr(strategy_trial, "ledger", lambda: (None, "w"))
    monkeypatch.setattr(strategy_trial, "judged_before", lambda *_: True)
    monkeypatch.setattr(strategy_trial, "FileRun", lambda *of, **_: children.append(of))

    with pytest.raises(StrategyRefused, match=r"N02\.US on 73 days") as refused:
        strategy_trial.judge_try(
            *(tmp_path, FeatureCatalog.load(), strategy),
            *(*entry_and_start(tmp_path, side, strategy.hash), tmp_path),
            now_us=NOW,
            lived={},
            keep=str,
            tables=TableDays([held], {}, sessions=sessions, within=0),
        )

    assert refused.value.code == "strategy.table_misses_members"
    assert "N00" not in refused.value.detail and children == []


@pytest.mark.proves("portfolio_strategy_lab.a_file_is_judged_where_it_can_be_shown_a_year")
@pytest.mark.parametrize(
    ("since", "asked"),
    [
        pytest.param(None, [date(2024, 1, 2)], id="a-list-as-it-stands"),
        pytest.param(date(2025, 2, 1), [date(2025, 2, 3)], id="a-dated-list-seen-in-it"),
        pytest.param(date(2026, 12, 23), [], id="a-dated-list-first-seen-today"),
    ],
)
def test_the_first_day_read_from_the_factors_held_is_asked_before_the_entry(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, since: date | None, asked: list[date]
) -> None:
    """The days of a dated list from before the workspace saw it are made from its prices, so
    factors not worked out yet refuse none of them."""
    read: list[date] = []
    monkeypatch.setattr(strategy_trial, "is_dated", lambda _: since is not None)
    monkeypatch.setattr(strategy_trial, "own_list_since", lambda _: since)
    monkeypatch.setattr(strategy_trial, "require_day", lambda _w, _c, day, **_: read.append(day))
    span = strategy_trial.span_of(date(2024, 1, 1), date(2025, 12, 22))

    strategy_trial.require_first_day(tmp_path, FeatureCatalog.load(), span, now_us=NOW, lived={})

    assert read == asked
