"""The strategy's file over positions handed over by day."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pandas as pd
import pytest

from alphalattice.control.task_control.handed_positions import text
from alphalattice.control.task_control.strategy_file import STRATEGY

TEST_SOURCE = "src/alphalattice/control/task_control/handed_positions.py"

NAMES = ["GLD", "SPY", "TLT"]


def answered(weights: dict[str, float], given: float, returns: dict[str, float]) -> Any:
    """What the written file holds on a day whose table and last returns are these."""
    written = text(NAMES, file="seen", table="seen-positions", weight="weight")
    top: dict[str, Any] = {}
    exec(compile(written, "seen.py", "exec"), top)
    rows = pd.DataFrame({"weight": pd.Series(weights, dtype=float)})
    rows["given"] = given
    day = SimpleNamespace(
        tables={"seen-positions": rows}, returns=pd.DataFrame([returns]), held={"held": 1.0}
    )
    return top["positions"](day)


@pytest.mark.proves("task_control.a_file_over_handed_positions_holds_just_those")
def test_the_file_is_a_strategy_like_any_other_that_names_every_name_it_ever_holds() -> None:
    """Fewer than thirty names are no fault of it, since it ranks none."""
    file = STRATEGY.read(text(NAMES, file="seen", table="seen", weight="share").encode())

    assert file.universe == "names: GLD, SPY, TLT"
    assert dict(file.tables) == {"seen": ("share", "given")}
    assert (file.parts, file.largest_name, file.rows_within) == (1, 1.0, 0)


@pytest.mark.proves("task_control.a_file_over_handed_positions_holds_just_those")
def test_the_file_holds_a_given_days_shares_and_leaves_the_book_between() -> None:
    """More than all of the money is scaled down to it; a name without a price that day is left
    out, and its share is no other name's."""
    priced = dict.fromkeys(NAMES, 0.01)

    assert answered({"SPY": 0.6, "TLT": 0.3}, 1.0, priced) == {"SPY": 0.6, "TLT": 0.3}
    assert answered({"SPY": 1.5, "TLT": 0.5}, 1.0, priced) == {"SPY": 0.75, "TLT": 0.25}
    assert answered({"SPY": 0.6, "TLT": 0.4}, 1.0, priced | {"TLT": float("nan")}) == {"SPY": 0.6}
    assert answered({"SPY": 0.0}, 1.0, priced) == {}, "a day given with nothing sells everything"
    assert answered({"SPY": 0.0}, 0.0, priced) == {"held": 1.0}
