"""What somebody hands over as a strategy: which kind it is, and what the kind needs."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from alphalattice.control.task_control.handed_over import KINDS, what_to_bring

TEST_SOURCE = "src/alphalattice/control/task_control/handed_over.py"
pytestmark = pytest.mark.proves("task_control.a_strategy_seen_elsewhere_is_told_what_to_bring")


@pytest.mark.parametrize(
    ("name", "text", "kind", "column"),
    [
        ("held.csv", "Date,Ticker,Name,Weight\n", "POSITIONS", "Weight"),
        ("shares.csv", "\ufeffday,symbol,target_pct,share of book\n", "POSITIONS", "share of book"),
        ("equity.csv", "Date,Equity\n", "CURVE", "Equity"),
        ("beside.csv", "date,Strategy,Benchmark\n", "CURVE", "Strategy"),
        ("signal.pine", "strategy('x')\n", "CODE", None),
        ("bot.py", "raise SystemExit('it was run')\n", "CODE", None),
    ],
)
def test_a_file_is_told_by_its_first_line_and_its_commands_name_it(
    tmp_path: Path, name: str, text: str, kind: str, column: str | None
) -> None:
    """The first command reads the very file, by the column that holds what is asked for."""
    (tmp_path / name).write_text(text, encoding="utf-8")
    told = what_to_bring(str(tmp_path / name), tmp_path / "ws")
    assert told is not None and told["kind"] == kind
    [need] = told["needs"]
    if column is None:
        assert list(need["commands"]) == ["write", "check", "judge"]
        return
    first = next(iter(need["commands"].values()))
    assert str(tmp_path / name) in first and json.loads(first[4])[0]["of"] == column
    assert ("claim_form" in told) is (kind != "CURVE"), "a curve is given no verdict to stand by"


def test_a_column_for_each_name_is_asked_for_a_row_a_day_first(tmp_path: Path) -> None:
    """The table as it stands is not what the next step reads."""
    (tmp_path / "wide.csv").write_text("Date,AAPL,MSFT,SPY\n", encoding="utf-8")
    told = what_to_bring(str(tmp_path / "wide.csv"), tmp_path / "ws")
    assert told is not None and told["kind"] == "POSITIONS"
    assert not [word for word in told["needs"][0]["commands"]["lay_out"] if "wide.csv" in word]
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
