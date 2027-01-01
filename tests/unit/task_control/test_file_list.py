"""The list a file's `universe` line names, in each of its forms, and every other line refused."""

from __future__ import annotations

import pytest

from alphalattice.control.task_control.file_list import OWN_LIST, FileList, Form, read_list
from alphalattice.control.task_control.model_file import read_model
from alphalattice.control.task_control.strategy_file import read_strategy
from alphalattice.control.task_control.strategy_guard import StrategyRefused

TEST_SOURCE = "src/alphalattice/control/task_control/file_list.py"

THIRTY = [f"A{chr(65 + at % 26)}{chr(65 + at // 26)}" for at in range(30)]
HONG_KONG = [f"{number:04d}.HK" for number in range(1, 31)]


def of(line: str, holds: str = "{}") -> str:
    """What a strategy's file that writes `line` and answers with `holds` says its list is."""
    top = f"name = 'one'\nuniverse = {line!r}\nparts = 1\nlargest_name = 0.2\n\n"
    source = f"{top}def positions(day):\n    return {holds}\n"
    named: str = read_strategy(source.encode()).universe
    return named


@pytest.mark.proves("task_control.a_file_names_its_list_in_one_form")
@pytest.mark.parametrize(
    ("line", "read", "chosen_today"),
    [
        pytest.param("index: SP500", "index: SP500", False, id="index"),
        pytest.param("industry:  Real Estate ", "industry: Real Estate", True, id="industry"),
        pytest.param("largest: 0200", "largest: 200", False, id="largest"),
        pytest.param(
            "names: brk.b " + ",".join(reversed(THIRTY)) + ", BRK-B",
            "names: " + ", ".join(sorted([*THIRTY, "BRK-B"])),
            True,
            id="names",
        ),
        pytest.param(
            "names: 00005.hk " + ", ".join(reversed(HONG_KONG)),
            "names: " + ", ".join(HONG_KONG),
            True,
            id="hong-kong-names",
        ),
    ],
)
def test_a_line_names_one_list_in_its_one_spelling(
    line: str, read: str, chosen_today: bool
) -> None:
    """However it is typed, one list has one name, which every try of it is counted under."""
    named = read_list(line)

    assert named is not None
    assert (named.line, named.chosen_today) == (read, chosen_today)
    assert of(line) == read and read_list(read) == named


@pytest.mark.proves("task_control.a_file_names_its_list_in_one_form")
def test_the_workspaces_own_list_is_no_form() -> None:
    """Its line stays as it was read before there were others."""
    assert read_list(OWN_LIST) is None and of(OWN_LIST) == OWN_LIST
    assert FileList(Form.LARGEST, "200").count == 200


@pytest.mark.proves("task_control.a_file_names_its_list_in_one_form")
@pytest.mark.parametrize(
    ("line", "said"),
    [
        pytest.param("country: US", "no form called 'country'", id="no-such-form"),
        pytest.param("index:", "nothing after its colon", id="nothing"),
        pytest.param("index: SP500, DJIA", "one index", id="two-indexes"),
        pytest.param("industry: Energy, Utilities", "one industry", id="two-industries"),
        pytest.param("largest: many", "a whole number", id="no-number"),
        pytest.param("largest: 29", "30 at least", id="too-few-largest"),
        pytest.param("names: " + ", ".join([*THIRTY, "A$"]), "'A$', which is no", id="no-ticker"),
        pytest.param("names: " + " ".join(f"A{n}" for n in range(401)), "400 at most", id="many"),
    ],
)
def test_any_other_line_is_refused_with_what_to_write(line: str, said: str) -> None:
    """The file is refused where it is checked, before anybody judges it."""
    with pytest.raises(StrategyRefused, match="`universe`") as refused:
        of(line)

    assert said in str(refused.value)


@pytest.mark.proves("task_control.a_file_names_its_list_in_one_form")
@pytest.mark.parametrize(
    "asks",
    ["day.ranks['vol_63'].idxmax()", "day.factors['vol_63'].nlargest(1)", "{'SPY': 1.0}"],
)
def test_a_strategys_list_by_hand_may_name_one_fund_and_a_models_may_not(asks: str) -> None:
    """However a strategy chooses it is judged by what it earns, and a model by how it ranks."""
    assert of("names: spy", asks) == "names: SPY"
    assert of("names: spy, tlt", asks) == "names: SPY, TLT"

    top = "name = 'm'\nuniverse = 'names: SPY, TLT'\nahead = 5\n"
    model = f"{top}\n\ndef scores(day):\n    return {{}}\n"
    with pytest.raises(StrategyRefused, match="names 2: a list has 30"):
        read_model(model.encode())
