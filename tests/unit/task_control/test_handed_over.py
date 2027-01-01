"""What somebody hands over as a strategy: which kind it is, and what the kind needs."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path

import pytest

from alphalattice.control.task_control.handed_over import KINDS, what_to_bring

TEST_SOURCE = "src/alphalattice/control/task_control/handed_over.py"
pytestmark = pytest.mark.proves("task_control.a_strategy_seen_elsewhere_is_told_what_to_bring")


@pytest.mark.parametrize(
    ("name", "text", "kind"),
    [
        ("held.csv", "Date,Ticker,Name,Weight\n", "POSITIONS"),
        ("shares.csv", "\ufeffday,symbol,target_pct,share of book\n", "POSITIONS"),
        ("signal.pine", "strategy('x')\n", "CODE"),
        ("bot.py", "raise SystemExit('it was run')\n", "CODE"),
    ],
)
def test_a_file_is_told_by_its_first_line(tmp_path: Path, name: str, text: str, kind: str) -> None:
    """The check describes the input it found."""
    (tmp_path / name).write_text(text, encoding="utf-8")
    told = what_to_bring(str(tmp_path / name), tmp_path / "ws")
    assert told is not None and told["kind"] == kind
    [need] = told["needs"]
    assert need == {"kind": kind, "bring": kind.lower()}
    assert "claim_form" in told


@pytest.mark.parametrize(
    ("text", "column"),
    [
        ("Date,Equity\n", "Equity"),
        ("date,Strategy,Benchmark\n", "Strategy"),
        ("day,ret\n", "ret"),
        (",0\n", "0"),
        ("Date,position,market_return,strategy_return,cum_return,drawdown\n", "strategy_return"),
        ("Date,close,signal,gross_ret,net_ret,equity\n", "equity"),
        ("Date,cash,value\n", "value"),
        ("day,symbol,return\n", "return"),
    ],
)
def test_what_a_backtest_wrote_is_a_question_put_at_once(
    tmp_path: Path, text: str, column: str
) -> None:
    """By the column of the account itself, among all that a program writes beside it."""
    (tmp_path / "mine.csv").write_text(text, encoding="utf-8")
    told = what_to_bring(str(tmp_path / "mine.csv"), tmp_path / "ws")
    asked = {"rows_from": str(tmp_path / "mine.csv"), "steps": [{"do": "curve", "of": column}]}
    assert told == {"question": {"operation": "ANALYZE_TABLE", **asked}}


def _rows(heads: str, cells: Callable[[int, int], float]) -> str:
    """A table of sixty days, each cell by its day and its column."""
    names = heads.split(",")
    days = [date(2024, 1, 1) + timedelta(days=at) for at in range(60)]
    lines = [
        [str(day), *(repr(cells(at, col)) for col in range(len(names)))]
        for at, day in enumerate(days)
    ]
    return "\n".join(["Date," + heads, *map(",".join, lines)]) + "\n"


def _returned(day: int, column: int) -> float:
    """A day's return, of either sign, unlike the day's before and the next column's."""
    return round(0.02 * (0.5 - ((day * 7919 + column * 104729 + day * day * 31) % 997) / 997), 6)


@pytest.mark.parametrize(
    ("heads", "cells", "of"),
    [
        pytest.param("v1,v2,v3,v4", _returned, ["v1", "v2", "v3", "v4"], id="returns"),
        pytest.param(
            "ret_10,ret_20,ret_40,market_ret",
            lambda day, column: 100 * _returned(day, column),
            ["ret_10", "ret_20", "ret_40"],
            id="in-per-cent-beside-the-market",
        ),
        pytest.param(
            "a,b,c",
            lambda day, column: 100 + day * (1 + column),
            ["a", "b", "c"],
            id="worths-from-one-beginning",
        ),
        pytest.param(
            "AAPL,MSFT,SPY",
            lambda day, column: (0.5, 0.3, 0.2)[(day // 20 + column) % 3],
            None,
            id="shares",
        ),
        pytest.param(
            "AAPL,MSFT,KO,V",
            lambda day, column: (1 if column % 2 else -1) * _returned(day, column // 2),
            None,
            id="long-and-short-of-one-whole",
        ),
        pytest.param(
            "AAPL,MSFT,KO", lambda day, column: (day + 100) * (1 + 3.0 * column), None, id="prices"
        ),
        pytest.param(
            "mine,never_lost,names_held",
            lambda day, column: (
                (0.0, 0.002, 0.4)[column]
                + (abs(_returned(day, column)) if column else _returned(day, column))
            ),
            ["mine", "never_lost"],
            id="one-that-never-lost",
        ),
        pytest.param(
            "deposit,account_equity,cash_dividend,split_ratio,shares,close",
            lambda day, column: (0.0, 15_000 + 9 * _returned(day, 1), 0.0, 1.0, 150, 100)[column],
            ["account_equity"],
            id="an-account-with-its-flows",
        ),
        pytest.param(
            "return_1,return_2,return_3",
            lambda day, column: 0.001 + day * 1e-5 * (1 + column),
            ["return_1", "return_2", "return_3"],
            id="named-returns-that-rise",
        ),
        pytest.param(
            "slow_nav,fast_return,slow_return,daily_return",
            lambda day, column: 100 + day + 0.0 if not column else _returned(day, column),
            ["slow_nav", "fast_return"],
            id="another-version-in-another-form",
        ),
        pytest.param("baseline,improved", _returned, ["baseline", "improved"], id="two-own-names"),
        pytest.param(
            "momentum,value,low_vol", _returned, ["momentum", "value", "low_vol"], id="value-is-one"
        ),
        pytest.param(
            "strategy_a,strategy_b,note",
            lambda day, column: _returned(day, column) if column < 2 else 3.0,
            ["strategy_a", "strategy_b"],
            id="beside-a-count",
        ),
        pytest.param(
            "return,market_neutral,strategy_return,benchmark_total_return",
            _returned,
            ["market_neutral", "strategy_return"],
            id="the-traded-shares-own-return-is-none",
        ),
        pytest.param(
            "equity,cash,net_ret,fast",
            lambda day, column: _returned(day, 2) if column == 2 else (100 + day * (1 + column)),
            ["equity", "fast"],
            id="what-it-was-worth-goes-before-what-it-returned",
        ),
        pytest.param(
            "AAPL,MSFT",
            lambda day, column: (0.6, 0.3)[(day // 20 + column) % 2],
            None,
            id="two-shares",
        ),
    ],
)
def test_versions_are_told_from_shares_by_their_numbers(
    tmp_path: Path, heads: str, cells: Callable[[int, int], float], of: list[str] | None
) -> None:
    """A column for each version that was tried is one question; one for each name is positions."""
    (tmp_path / "tried.csv").write_text(_rows(heads, cells), encoding="utf-8")
    told = what_to_bring(str(tmp_path / "tried.csv"), tmp_path / "ws")
    assert told is not None
    if of is None:
        assert told["needs"][0]["bring"] == "positions_wide"
        return
    assert told["question"]["steps"] == [{"do": "curve", "of": of if len(of) > 1 else of[0]}]


def test_a_column_for_each_name_is_asked_for_a_row_a_day_first(tmp_path: Path) -> None:
    """The table as it stands is not what the next step reads."""
    (tmp_path / "wide.csv").write_text("Date,AAPL,MSFT,SPY\n", encoding="utf-8")
    told = what_to_bring(str(tmp_path / "wide.csv"), tmp_path / "ws")
    assert told is not None and told["kind"] == "POSITIONS"
    assert told["needs"][0]["bring"] == "positions_wide"


def test_a_parquet_file_may_be_either_table(tmp_path: Path) -> None:
    """Its columns are not read here, so both ways to read it are told."""
    (tmp_path / "seen.parquet").write_bytes(b"PAR1")
    told = what_to_bring(str(tmp_path / "seen.parquet"), tmp_path / "ws")
    assert told is not None and [one["kind"] for one in told["needs"]] == ["POSITIONS", "CURVE"]


def test_nothing_named_says_what_every_kind_needs_and_an_own_file_is_checked(
    tmp_path: Path,
) -> None:
    """The one door, before anything is written; a strategy of the workspace goes past it."""
    told = what_to_bring(None, tmp_path)
    assert told is not None and [one["kind"] for one in told["needs"]] == list(KINDS)
    own = tmp_path / "strategies" / "mine.py"
    own.parent.mkdir()
    own.write_text("name = 'Mine'\n", encoding="utf-8")
    assert what_to_bring("mine", tmp_path) is None
    assert what_to_bring(str(own), tmp_path) is None
    with pytest.raises(ValueError, match=r"table\.file_missing"):
        what_to_bring(str(tmp_path / "gone.csv"), tmp_path)
