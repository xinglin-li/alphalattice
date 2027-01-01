"""What the view of a workspace's factor values says of itself, before any engine reads it."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import factor_view
from alphalattice.foundation.data_layer.factor_view import Factors, Part
from alphalattice.foundation.data_layer.world_tables import FACTOR, MARKS, SURFACE

TEST_SOURCE = "src/alphalattice/foundation/data_layer/factor_view.py"
SHIPPED = Part(("mom_252_21", "beta_63"), "SELECT shipped", "SELECT shipped values")
OWN = Part(("my_rule",), "SELECT own", "SELECT own values")
LINES = {one: f"What {one} is." for one in ("mom_252_21", "beta_63", "my_rule", "my_next")}
FACTORS = Factors((SHIPPED, OWN), LINES, frozenset({"my_rule", "my_next"}))
NAMED = (FACTOR,)


class _Engine:
    """An engine that answers of either part with one row, and keeps what it was asked."""

    def __init__(self, *row: Any) -> None:
        self.row, self.asked = row, list[str]()

    def execute(self, query: str) -> Any:
        self.asked.append(query)
        said = dict(zip(("first", "last", "held", "told", "missing"), self.row, strict=False))
        return SimpleNamespace(complete=lambda: None, fetchone=lambda: ([said, said],))


@pytest.fixture(autouse=True)
def register():
    """The register holds no workspace's view before a case, nor after it."""
    yield
    factor_view.lay(_Engine(), None)


@pytest.mark.proves("data_layer.the_factor_view_is_of_the_workspace_that_asks")
@pytest.mark.parametrize(
    ("statement", "may"),
    [
        ("SELECT * FROM factor", True),
        ("select 1 from FEATURES", True),
        ("SELECT * FROM signals", True),
        ("SELECT close FROM price", False),
    ],
)
def test_a_workspaces_factors_are_looked_up_only_for_a_statement_that_may_mean_them(statement, may):
    assert factor_view.may_name(statement) is may


@pytest.mark.proves("data_layer.the_factor_view_is_of_the_workspace_that_asks")
def test_the_register_holds_the_factors_of_the_workspace_that_asks_alone() -> None:
    """One workspace's columns never stay for the next, nor for a question of none; the questions
    it is told by stand only where the factor they name has values."""
    engine = _Engine()
    factor_view.lay(engine, FACTORS)
    entry = SURFACE["market"][FACTOR]
    assert [*entry["columns"]] == [
        *("symbol", "day", "known_since", "beta_63", "mom_252_21", "my_rule")
    ]
    assert entry["asks"] and "CREATE OR REPLACE TEMP VIEW factor" in engine.asked[0]
    factor_view.lay(engine, Factors((OWN,), LINES, FACTORS.own))
    entry = SURFACE["market"][FACTOR]
    assert "beta_63" not in entry["columns"] and not entry["asks"]
    factor_view.lay(engine, None)
    assert FACTOR not in SURFACE["market"] and FACTOR not in MARKS


@pytest.mark.proves("data_layer.the_factor_view_is_of_the_workspace_that_asks")
def test_a_factor_with_no_value_yet_is_told_from_one_the_workspace_lacks() -> None:
    factor_view.lay(_Engine(), FACTORS)
    factor_view.needed(NAMED)
    waits = factor_view.waits("MY_NEXT", NAMED)
    assert waits is not None and "MY_NEXT" in waits
    assert factor_view.waits("my_rule", NAMED) is factor_view.waits("nobodys", NAMED) is None
    factor_view.lay(_Engine(), Factors((), LINES, FACTORS.own))
    with pytest.raises(DataError) as refused:
        factor_view.needed(NAMED)
    assert refused.value.failure.code == "experience.no_factor_values"


@pytest.mark.proves("data_layer.the_factor_view_is_of_the_workspace_that_asks")
def test_a_note_says_whose_the_values_are_and_which_days_have_none() -> None:
    """The machine's and the workspace's own are said apart, of the columns a statement reads."""
    days = [f"2026-12-0{day}" for day in range(1, 7)]
    engine = _Engine("2026-11-30", "2026-12-08", 1, "2026-12-09", None)
    factor_view.lay(engine, FACTORS)
    assert factor_view.notes(engine, {"my_rule", "day"}, NAMED) == [
        "my_rule: this workspace's own, on 2026-11-30 alone; the newest were told on 2026-12-09."
    ]
    engine.row = ("2026-11-30", "2026-12-08", 2, None, days)
    shared, own = factor_view.notes(engine, None, NAMED)
    assert shared == (
        "beta_63, mom_252_21: the machine's values, which its workspaces share, as this one chose"
        " them, on 2 days from 2026-11-30 to 2026-12-08; none on 6 trading days between:"
        " 2026-12-01, 2026-12-02, 2026-12-03, 2026-12-04 and 2 more."
    )
    assert own.startswith("my_rule: this workspace's own, on 2 days")
    assert factor_view.notes(engine, None, ("price",)) == []
