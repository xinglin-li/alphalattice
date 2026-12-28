"""The versions of a file that differ in a few lines of its top, each a file a person can read."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from itertools import product
from random import Random

import pytest

from alphalattice.control.task_control import strategy_versions as versions
from alphalattice.control.task_control.strategy_authoring import came_from
from alphalattice.control.task_control.strategy_file import read_strategy
from alphalattice.control.task_control.strategy_guard import StrategyRefused
from alphalattice.control.task_control.strategy_rule import Rule, rule_of, text

pytestmark = pytest.mark.proves("task_control.each_version_is_a_file_that_says_what_it_varies")
TEST_SOURCE = "src/alphalattice/control/task_control/strategy_versions.py"

BASE = read_strategy(b'''"""Hold the calmest. `alphalattice strategy check calm` runs it."""

name = "Calm"
universe = "us-current-index-research"
parts = 1
largest_name = 0.05  # of the whole book
names, word = 20, "low"
count = 20
side = "low"
picked = sorted([2, 1])


def positions(day):
    return {}
''')
RULE = read_strategy(text(Rule("Calm", "score"), file="mine", within=5).encode())


def _written(base, stem, vary):
    """The versions of a file, from what a request says of its lines."""
    return versions.written(base, stem, versions.choices(base, vary))


def test_each_combination_is_a_file_with_its_own_values() -> None:
    """Nothing else of the file moves, and the one that has the file's own values is the file."""
    made = _written(BASE, "calm", versions.asked(["count=10,20", "side=low,high"]))
    assert [(one.name, dict(one.varies), one.change) for one in made] == [
        ("calm-count-10-side-low", {"count": "10", "side": "low"}, "count: 20 → 10"),
        (
            "calm-count-10-side-high",
            {"count": "10", "side": "high"},
            "count: 20 → 10; side: low → high",
        ),
        ("calm", {"count": "20", "side": "low"}, None),
        ("calm-count-20-side-high", {"count": "20", "side": "high"}, "side: low → high"),
    ]
    assert made[2].source == BASE.source
    turned = _written(BASE, "calm", versions.asked(["side=low,high", "count=10,20"]))
    assert {one.source for one in turned} == {one.source for one in made}
    lines = made[1].source.decode().splitlines()
    was = BASE.source.decode().splitlines()
    assert [line for line in lines if line not in was] == [
        '"""Hold the calmest. `alphalattice strategy check calm-count-10-side-high` runs it."""',
        f'came_from = "{BASE.hash}"  # strategies/calm.py as it stood',
        'name = "Calm, count 10, side high"',
        "count = 10",
        'side = "high"',
    ]
    assert came_from(read_strategy(made[1].source)) == BASE.hash


def test_a_comment_beside_a_value_stays() -> None:
    """Only the value is written anew."""
    (one,) = _written(BASE, "calm", {"largest_name": ["0.1"]})
    line = next(row for row in one.source.decode().splitlines() if row.startswith("largest_name"))
    assert line.endswith("  # of the whole book")
    assert versions.lines_of(read_strategy(one.source))["largest_name"] == 0.1


def test_a_rules_file_is_written_from_its_rule_again() -> None:
    """Its first words, its name and the rule it holds say one thing."""
    made = _written(RULE, "mine", versions.asked(["names=10", "days=monthly"]))
    file = read_strategy(made[0].source)
    assert rule_of(file) == Rule("Calm", "score", names=10, days="monthly")
    assert file.source.decode().startswith('"""Hold the 10 names with the highest score')
    assert file.name == "The 10 highest by score, names 10, days monthly"
    assert (file.rows_within, came_from(file)) == (5, RULE.hash)
    assert made[0].change == "names: 20 → 10; days: weekly → monthly"


@pytest.mark.parametrize(
    ("file", "vary", "said"),
    [
        pytest.param(BASE, ["window=5"], "`parts`, `largest_name`, `count`, `side`", id="no-line"),
        pytest.param(BASE, ["picked=5"], "no line `picked`", id="worked-out"),
        pytest.param(BASE, ["name=5"], "no line `name`", id="its-own-name"),
        pytest.param(BASE, ["count"], "not a line and its values", id="no-values"),
        pytest.param(BASE, ["count=1,,2"], "not a line and its values", id="an-empty-value"),
        pytest.param(BASE, ["count=1", "count=2"], "given twice", id="twice"),
        pytest.param(BASE, ["count=[1]"], "no number or word", id="a-list"),
        pytest.param(RULE, ["names=40"], "no rule holds names 40", id="outside-its-band"),
        pytest.param(RULE, ["names=few"], "no rule holds names few", id="not-a-count"),
        pytest.param(RULE, ["table=Other"], "no line `table`", id="another-table"),
    ],
)
def test_what_cannot_be_varied_is_refused_by_its_line(file, vary, said) -> None:
    """Nothing is written of the others, and the words name what the file has."""
    with pytest.raises(StrategyRefused, match=said.replace("[", "\\[")):
        _written(file, "calm", versions.asked(vary))


def test_a_version_its_rule_may_not_say_leaves_the_others() -> None:
    """It is refused with why, and has no file; asked for again, it is the same one."""
    asked = {"names": ["10", "80"]}
    ten, many = _written(RULE, "mine", asked)
    assert (ten.refused, rule_of(read_strategy(ten.source)).names) == (None, 10)
    assert many.refused.startswith("no rule holds names 80")
    assert many == _written(RULE, "mine", asked)[1]


def test_a_long_name_is_cut_with_a_mark_of_its_own() -> None:
    """Two that would be cut alike stay two files, and a file's name and its own stay in bounds."""
    long = [f"side={'a' * 90},{'a' * 90}b", "count=10"]
    first, second = _written(BASE, "calm", versions.asked(long))
    assert first.name != second.name
    assert max(map(len, (first.name, second.name))) <= 64
    assert len(read_strategy(first.source).name) <= 80


def test_two_values_a_name_would_say_alike_are_two_files() -> None:
    """The sign of a number, a number that is a word, and a point that is a line under it; one the
    name says whole has no mark."""
    names = [one.name for one in _written(BASE, "calm", {"count": ["-1", "1", "'1'", "0.5"]})]
    assert len(set(names)) == 4 and names[1::2] == ["calm-count-1", "calm-count-0-5"]
    words = ["low_cap", "low-cap", "Low_cap", "True", "'True'", "true"]
    assert len({one.name for one in _written(BASE, "calm", {"side": words})}) == len(words)


def _named(lines: Sequence[str], versions_of: Iterable[Mapping[str, versions.Plain]]) -> list[str]:
    """The names of versions of one file with these lines, each asked for by itself."""
    top = "\n".join(f'{line} = "own"' for line in lines)
    file = read_strategy(BASE.source.replace(b"count = 20", top.encode()))
    each = ({line: [value] for line, value in one.items()} for one in versions_of)
    return [versions.written(file, "calm", one)[0].name for one in each]


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ({"X": "red", "Y": "blue_y_green"}, {"X": "red_y_blue", "Y": "green"}),
        ({"X": 2, "_1": 1.4}, {"X": 2.1, "_1": 4}),
        ({"look": "back", "x_y": 2}, {"look_back": "x", "y": 2}),
        ({"a_2": 1}, {"a": 2.1}),
        ({"X": 2}, {"x": 2}),
        ({"a": True, "b": 1}, {"a_true_b": 1}),
        ({"a": 2}, {"a": "2"}),
    ],
    ids=["word", "digit-first", "look-back", "digit-last", "small-letters", "yes", "typed"],
)
def test_two_versions_that_read_alike_have_two_names(
    one: dict[str, versions.Plain], other: dict[str, versions.Plain]
) -> None:
    """Whether they are asked for at once or a day apart."""
    first, second = _named(sorted({*one, *other}), [one, other])
    assert first != second


@pytest.mark.parametrize("seed", range(12), ids=str)
def test_no_two_versions_of_a_file_have_one_name(seed: int) -> None:
    """A small file of any two or three lines, with every choice of its lines and of four values."""
    drawn = Random(seed)
    lines = drawn.sample(["a", "A", "b", "ab", "a_b", "b_a", "_1", "a_1", "a1", "_"], 2 + seed % 2)
    values = drawn.sample(
        [1, 2, 21, 0.5, 1.2, 2.1, -1, 1e-07, True, "a", "b", "a_b", "1", "b-1"], 4
    )
    asked = [
        {line: value for line, value in zip(lines, chosen, strict=True) if value is not None}
        for chosen in product([None, *values], repeat=len(lines))
    ]
    names = _named(lines, filter(None, asked))
    assert len(set(names)) == len(names) == 5 ** len(lines) - 1


def test_the_list_a_file_runs_on_is_a_line_like_any_other() -> None:
    """In its one spelling, for a rule's file too, which keeps the list it has while another line
    varies. One written by hand has commas, and is refused with where to write it."""
    lists = {"universe": ["index:SP500", "index: SP500", "largest: 40"]}
    for file in (BASE, RULE):
        made = _written(file, "calm", lists)
        held = [read_strategy(one.source) for one in made]
        assert [one.universe for one in held] == ["index: SP500", "largest: 40"]
        assert made[0].change == "universe: us-current-index-research \u2192 index: SP500"
        assert (rule_of(held[0]) is None) == (file is BASE)
        if file is RULE:
            (ten,) = _written(held[0], "calm", {"names": ["10"]})
            assert read_strategy(ten.source).universe == "index: SP500"
    with pytest.raises(StrategyRefused, match="a file of its own"):
        _written(BASE, "calm", {"universe": ["names: AAPL", "MSFT"]})


def test_how_many_versions_are_asked_for_is_known_before_one_is_written() -> None:
    """A value given twice, in whatever form, is one."""
    asked = {"count": ["10", "10", "20", "20.0"], "largest_name": ["0.05", "0.050", "0.1"]}
    made = versions.choices(BASE, asked)
    assert made == {"count": (10, 20), "largest_name": (0.05, 0.1)}
    assert [one.name for one in versions.written(BASE, "calm", made)][2] == "calm"


def test_files_named_one_by_one_are_told_apart_by_their_lines() -> None:
    """A line all of them share is no part of what varies; code alone has no words."""
    ten = read_strategy(_written(BASE, "calm", {"count": ["10"]})[0].source)
    other = read_strategy(BASE.source.replace(b"return {}", b"return dict()"))
    assert versions.apart([BASE, ten]) == [{"count": "20"}, {"count": "10"}]
    assert versions.apart([BASE, other]) == [{}, {}]
    assert versions.changed(BASE, ten) == "count: 20 → 10"
    assert versions.changed(BASE, other) is None
