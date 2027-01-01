"""Positions handed over by day: how they are laid out, what is told, and what is refused."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from alphalattice.protocols.plugin_contract.readers import (
    NotHeld,
    TableColumn,
    TableKept,
    TableRows,
)
from alphalattice.tools.table.work import answer

TEST_SOURCE = "src/alphalattice/tools/table/positions.py"

SESSIONS = np.array(
    ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05", "2024-01-08", "2024-01-09"],
    dtype="datetime64[D]",
)


def laid(*rows: tuple[str, str, float], steps: Any = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """What the step says of a file's rows, and the columns that were kept."""
    days, names, shares = zip(*rows, strict=True)
    kept: dict[str, Any] = {}

    def file(_: str, **_how: Any) -> TableRows:
        columns = {
            "day": TableColumn(np.array(days, dtype="datetime64[D]"), known=None),
            "symbol": TableColumn(np.array(names, dtype=object), known=None),
            "share": TableColumn(np.array(shares, dtype=float), None, hides=("told_by_file",)),
        }
        return TableRows(columns, SESSIONS, {"from": "C:/seen.csv", "do": []}, None)

    def keep(_name: str, columns: Any, steps: Any, _through: Any, **_how: Any) -> TableKept:
        kept.update(columns=columns, steps=steps)
        return TableKept("SEVEN_DAYS", False)

    def never(*_asked: Any, **_how: Any) -> Any:
        raise AssertionError("nothing but the rows is read")

    said = answer(
        rows_from="C:/seen.csv",
        table_rows=file,
        table_bars=never,
        table_look=never,
        table_factors=never,
        keep_table=keep,
        say=lambda word, **_: word,
        session_after=never,
        steps=steps or [{"do": "positions", "of": "share"}],
        save_as="seen",
    )
    return said, kept


def grid(kept: dict[str, Any]) -> dict[str, dict[str, float]]:
    """The shares above zero of each session that was given."""
    found: dict[str, dict[str, float]] = {}
    columns = [kept["columns"][name].values for name in ("day", "symbol", "weight", "given")]
    for day, name, share, given in zip(*columns, strict=True):
        if given:
            shares = found.setdefault(str(day), {})
            shares |= {str(name): float(share)} if share else {}
    return found


@pytest.mark.proves("tools.handed_positions_stand_on_their_own_days")
def test_each_name_has_a_row_on_each_session_and_only_the_days_given_are_marked() -> None:
    """Two days four sessions apart: the sessions between are laid out and unmarked, each column is
    known on its own day, and the step stands in what the table is made by."""
    said, kept = laid(
        *(("2024-01-03", "spy", 0.6), ("2024-01-03", "TLT", 0.4)),
        *(("2024-01-03", "GLD", 0.0), ("2024-01-08", "SPY", 1.0)),
    )

    assert grid(kept) == {"2024-01-03": {"SPY": 0.6, "TLT": 0.4}, "2024-01-08": {"SPY": 1.0}}
    assert said["table"]["rows"] == 4 * 2, "a name that is never held has no row"
    assert {name: one.known for name, one in kept["columns"].items()} == dict.fromkeys(
        ("day", "symbol", "weight", "given"), 0
    )
    assert kept["columns"]["weight"].hides == ("of_a_file",)
    assert kept["steps"] == {"from": "C:/seen.csv", "do": [{"do": "positions", "of": "share"}]}
    (told,) = said["found"]
    assert (told["days_given"], told["first"], told["last"]) == (2, "2024-01-03", "2024-01-08")
    # four tenths move from one fund to the other, in four sessions of a year of 252
    assert told["turnover_a_year"] == pytest.approx(0.4 * 252 / 4)
    assert told["cost_a_year"] == pytest.approx(told["turnover_a_year"] * 2 * 0.0005)


@pytest.mark.proves("tools.handed_positions_stand_on_their_own_days")
def test_a_day_without_a_session_counts_on_the_next_one_and_never_earlier() -> None:
    """Saturday's shares stand on Monday, unless Monday has its own; and a step before would have
    left them out, so it is asked first."""
    first, saturday = ("2024-01-03", "SPY", 1.0), ("2024-01-06", "TLT", 1.0)

    _, alone = laid(first, saturday)
    _, both = laid(first, saturday, ("2024-01-08", "SPY", 0.5))

    assert grid(alone) == {"2024-01-03": {"SPY": 1.0}, "2024-01-08": {"TLT": 1.0}}
    assert grid(both) == {"2024-01-03": {"SPY": 1.0}, "2024-01-08": {"SPY": 0.5}}
    described = [{"do": "transform", "known": {"share": 0}}, {"do": "positions", "of": "share"}]
    with pytest.raises(NotHeld, match="positions_first") as refused:
        laid(first, saturday, steps=described)
    assert refused.value.said == {"rows": 1, "step": 2}


@pytest.mark.proves("tools.handed_positions_stand_on_their_own_days")
def test_a_day_that_hands_out_more_than_all_of_the_money_is_told_and_kept_as_given() -> None:
    """What such a day trades is of the shares scaled down, as the file over them does."""
    said, kept = laid(("2024-01-03", "SPY", 1.5), ("2024-01-04", "SPY", 0.5))

    (told,) = said["found"]
    assert told["over_all_the_money"] == {"days": 1, "largest_sum": 1.5}
    assert (told["in_cash"], told["turnover_a_year"]) == (0.25, 0.25 * 252 / 2)
    assert grid(kept)["2024-01-03"] == {"SPY": 1.5}


@pytest.mark.proves("tools.handed_positions_that_cannot_be_held_are_refused")
@pytest.mark.parametrize(
    ("rows", "code", "told"),
    [
        pytest.param(
            [("2024-01-03", "SPY", 0.5), ("2024-01-04", "SPY", -0.2)],
            "positions_short",
            {"asked": "SPY", "day": "2024-01-04", "rows": 1, "step": 1},
            id="a-short-sale",
        ),
        pytest.param(
            [("2024-01-03", "SPY", 0.0)],
            "positions_empty",
            {"asked": "share", "step": 1},
            id="nothing-held",
        ),
        pytest.param(
            [("2024-01-03", "SPY", np.inf)],
            "positions_not_numbers",
            {"asked": "share", "step": 1},
            id="no-number",
        ),
        pytest.param(
            [("2024-01-03", "SPY", 0.2), ("2024-01-03", "spy ", 0.3)],
            "rows_twice",
            {"asked": "SPY", "day": "2024-01-03"},
            id="one-name-twice",
        ),
    ],
)
def test_what_cannot_be_held_is_refused_by_name(
    rows: list[tuple[str, str, float]], code: str, told: dict[str, Any]
) -> None:
    """Each before anything is kept, with the row that shows it where one does."""
    with pytest.raises(NotHeld) as refused:
        laid(*rows)

    assert (str(refused.value), refused.value.said) == (f"table.{code}", told)
