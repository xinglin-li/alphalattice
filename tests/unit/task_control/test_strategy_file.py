"""A strategy's file read without running it, its answers, and the limit on one name."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from alphalattice.capabilities.portfolio_backtesting.name_limit import within_limit
from alphalattice.control.task_control.authored_file import keep, kept, refusal_words
from alphalattice.control.task_control.strategy_file import (
    STRATEGY,
    StrategyFile,
    checked_shares,
    read_strategy,
    require_past_days,
)
from alphalattice.control.task_control.strategy_guard import BORROWED, SHORT, StrategyRefused
from alphalattice.control.task_control.strategy_learning import Learns
from alphalattice.investment.portfolio_strategy_lab.policies.tranche_book import (
    cap_and_renormalise,
)

TEST_SOURCE = "src/alphalattice/control/task_control/strategy_file.py"

FILE = """raise SystemExit("this file is read, never run")
name = "Hold the list"
universe: str = "sp-100"
parts = 3
largest_name = 0.06


def positions(day):
    return {}
"""


@pytest.mark.proves("task_control.a_strategy_file_says_what_it_is_without_running")
def test_a_file_is_read_as_it_says_without_running_it() -> None:
    """Its plain values are read from its text: this file would end the process if it ran."""
    read = read_strategy(FILE.encode())

    assert (read.name, read.universe, read.parts, read.largest_name) == (
        *("Hold the list", "sp-100", 3),
        0.06,
    )
    assert read.hash != read_strategy(FILE.encode() + b"\n").hash


@pytest.mark.proves("task_control.a_strategy_file_says_what_it_is_without_running")
@pytest.mark.parametrize(
    ("said", "instead", "line", "words"),
    [
        pytest.param("parts = 3", "parts = 6 // 2", 4, "write its value", id="worked-out"),
        pytest.param("parts = 3", "parts = True", None, "whole number", id="true-is-no-number"),
        pytest.param("parts = 3", "parts = 0", None, "from 1 to 252", id="no-part"),
        pytest.param("parts = 3\n", "", None, "`parts = 1`", id="left-out"),
        pytest.param("0.06", "0.06\nparts = 5", 6, "set twice", id="twice"),
        pytest.param("0.06", "0", None, "above 0 and at most 1", id="no-room-for-a-name"),
        pytest.param('"sp-100"', '"S&P 100"', None, "a list's name", id="no-list-name"),
        pytest.param('"Hold the list"', '"a\\nb"', None, "a line", id="two-lines-of-name"),
        pytest.param("positions(day)", "positions(day, book)", 8, "one argument", id="two-asked"),
        pytest.param("def positions", "def position", None, "def positions(day)", id="misnamed"),
        pytest.param("return {}", "return {", 9, "not Python", id="broken-line"),
        pytest.param("0.06", '0.06\nfit_every = "quarter"', None, "no `def fit", id="no-fit"),
        pytest.param("def pos", "def fit(day):\n    ...\ndef pos", 8, "how often", id="no-pace"),
        pytest.param("name =", "\x00name =", None, "not Python", id="no-text"),
    ],
)
def test_a_file_at_fault_is_refused_with_its_line(
    said: str, instead: str, line: int | None, words: str
) -> None:
    """Each fault is named with what to write, and with its line where one line is at fault."""
    with pytest.raises(StrategyRefused, match=r"strategy_file\.invalid") as refused:
        read_strategy(FILE.replace(said, instead).encode())

    assert refused.value.line == line
    assert words in refused.value.detail


@pytest.mark.proves("task_control.only_the_bytes_a_check_passed_are_a_strategy")
def test_only_the_bytes_that_were_kept_are_given_back(tmp_path: Path) -> None:
    """The kept copy is found by its hash; one that was never kept, or was changed since, is
    refused by name."""
    checked: StrategyFile = read_strategy(FILE.encode())
    path = keep(tmp_path / "checked", checked)

    assert kept(path.parent, checked.hash, STRATEGY) == checked
    assert [file.name for file in path.parent.iterdir()] == [path.name]
    with pytest.raises(StrategyRefused, match=r"strategy_file\.not_checked"):
        kept(path.parent, read_strategy(FILE.encode() + b"\n").hash, STRATEGY)
    path.write_bytes(FILE.encode() + b"\n")
    with pytest.raises(StrategyRefused, match=r"strategy_file\.not_checked"):
        kept(path.parent, checked.hash, STRATEGY)


@pytest.mark.proves("task_control.a_strategy_answers_a_share_for_each_listed_name")
@pytest.mark.parametrize(
    ("answer", "words"),
    [
        pytest.param([("A", 0.5), ("Z", 0.1)], "Z is not on the list", id="not-listed"),
        pytest.param([(3, 0.5)], "3 is not on the list", id="a-row-number"),
        pytest.param([("A", 0.5), ("A", 0.1)], "A has two shares", id="twice"),
        pytest.param([("A", float("nan"))], "nan, not a finite number", id="missing"),
        pytest.param([("A", float("inf"))], "inf, not a finite number", id="endless"),
        pytest.param([("A", "a str")], "a str, not a number", id="no-number"),
        pytest.param([("L", 0.31)], "L has left the list: keep it or sell it", id="bought-late"),
    ],
)
def test_an_answer_that_is_no_share_of_each_name_is_refused(
    answer: list[tuple[object, object]], words: str
) -> None:
    """The first name that is not what an answer may be is named."""
    with pytest.raises(StrategyRefused, match="strategy_answer_invalid") as refused:
        checked_shares(answer, ("A", "B"), {"B": 0.1, "L": 0.3})

    assert words in refused.value.detail


@pytest.mark.proves("task_control.a_strategy_answers_a_share_for_each_listed_name")
@pytest.mark.parametrize(
    ("answer", "code", "words", "next_try"),
    [
        pytest.param(
            [("A", -0.01)], SHORT, "A's share is -0.01", "the long half alone", id="short"
        ),
        pytest.param(
            [("A", 0.7), ("B", 0.4)], BORROWED, "add up to 1.1", "by their sum", id="borrowed"
        ),
    ],
)
def test_what_no_account_here_can_hold_names_what_can_be_tested(
    answer: list[tuple[object, object]], code: str, words: str, next_try: str
) -> None:
    """A short sale and borrowed money are refused by their own names, each with a next file."""
    with pytest.raises(StrategyRefused, match=code) as refused:
        checked_shares(answer, ("A", "B"), {})

    assert words in refused.value.detail and next_try in STRATEGY.change[code]


@pytest.mark.proves("task_control.a_strategy_answers_a_share_for_each_listed_name")
def test_a_whole_part_split_evenly_is_never_more_than_the_whole() -> None:
    """Rounding that carries a sum a hair past 1 is no fault, and what is held is at most 1."""
    names = [f"N{number}" for number in range(49)]
    shares = checked_shares([(name, 1 / 49 + 1e-12) for name in names], names, {})

    assert len(shares) == 49 and sum(shares.values()) <= 1 + 1e-15
    assert checked_shares([("N1", 0.0)], names, {}) == {}


@pytest.mark.proves("task_control.a_strategy_answers_a_share_for_each_listed_name")
@pytest.mark.parametrize("share", [0.3, 0.1, 0.0], ids=["kept", "sold-in-part", "sold"])
def test_a_name_that_left_the_list_may_be_kept_or_sold(share: float) -> None:
    """A file that leaves its part alone hands back every name it holds, listed or not."""
    said = checked_shares([("A", 0.5), ("L", share)], ("A", "B"), {"A": 0.5, "L": 0.3})

    assert said == ({"A": 0.5, "L": share} if share else {"A": 0.5})


@pytest.mark.proves("task_control.one_name_keeps_to_its_limit_across_the_whole_book")
@pytest.mark.parametrize(
    ("shares", "elsewhere", "held", "cut", "cash"),
    [
        pytest.param({"A": 0.2, "B": 0.3}, {}, {"A": 0.2, "B": 0.3}, [], 0.5, id="under-it"),
        pytest.param(
            *({"A": 0.7, "B": 0.2, "C": 0.1}, {}, {"A": 0.4, "B": 0.4, "C": 0.2}, "A", 0),
            id="to-the-others",
        ),
        pytest.param({"A": 0.8, "B": 0.2}, {}, {"A": 0.4, "B": 0.4}, "AB", 0.2, id="no-more-room"),
        pytest.param(
            *({"A": 0.5, "B": 0.1}, {"A": 0.15}, {"A": 0.1, "B": 0.4}, "AB", 0.5),
            id="held-in-another-part",
        ),
        pytest.param({"A": 0.3}, {"A": 0.3}, {}, "A", 1.0, id="full-in-the-other-parts"),
    ],
)
def test_a_name_past_its_limit_is_cut_and_the_rest_goes_to_the_others(
    shares: dict[str, float],
    elsewhere: dict[str, float],
    held: dict[str, float],
    cut: str,
    cash: float,
) -> None:
    """Half of the book, one name at most a fifth of it all: what a name gives up goes to the
    part's other names, what the other parts hold of it counts, and the rest stays cash."""
    part = within_limit(shares, largest_name=0.2, part=0.5, elsewhere=elsewhere)

    assert part.shares == pytest.approx(held)
    assert list(part.cut) == list(cut) and part.cash == pytest.approx(cash)


@pytest.mark.proves("task_control.one_name_keeps_to_its_limit_across_the_whole_book")
@pytest.mark.parametrize(
    ("shares", "total", "held", "cut"),
    [
        pytest.param({"A": 0.2, "B": 0.6}, None, {"A": 0.2, "B": 0.4}, ["B"], id="cut-from-b"),
        pytest.param(
            {"A": 0.1, "B": 0.1}, 0.6, {"A": 0.1, "B": 0.4}, ["B"], id="more-to-share-out"
        ),
        pytest.param({"B": 0.1}, 1.0, {"B": 0.4}, ["B"], id="brought-up-to-the-limit"),
        pytest.param({"B": 0.1}, 0.4, {"B": 0.4}, [], id="brought-up-within-it"),
        pytest.param({"A": 0.2, "B": 0.2}, 0.2, {"A": 0.1, "B": 0.1}, [], id="less-to-share-out"),
        pytest.param({"A": 0.2}, 0.9, {"A": 0.2}, [], id="nobody-to-take-it"),
    ],
)
def test_a_name_that_left_the_list_gets_no_more_than_its_own_share(
    shares: dict[str, float], total: float | None, held: dict[str, float], cut: list[str]
) -> None:
    """A has left the list. What B gives up, or there is more to share out, never goes to A, and
    what B cannot take stays cash. B is counted as cut whenever the limit kept something from it,
    however little it was asked for."""
    part = within_limit(
        shares, largest_name=0.2, part=0.5, elsewhere={}, departed=["A"], total=total
    )

    assert part.shares == pytest.approx(held)
    assert list(part.cut) == cut


@pytest.mark.proves("task_control.one_name_keeps_to_its_limit_across_the_whole_book")
def test_a_whole_book_is_cut_as_the_shipped_strategies_are() -> None:
    """Where the names have room for the whole book, the cut is the shipped strategies' own."""
    rng = np.random.default_rng(7)
    for _ in range(50):
        raw = rng.dirichlet(np.full(30, 0.3))
        part = within_limit(
            {str(n): float(share) for n, share in enumerate(raw)},
            largest_name=0.06,
            part=1.0,
            elsewhere={},
        )
        shipped = cap_and_renormalise(raw, ceiling=0.06).weights
        assert [part.shares.get(str(n), 0.0) for n in range(30)] == pytest.approx(shipped)


@pytest.mark.proves("task_control.a_file_asks_a_past_day_for_what_it_has")
def test_a_file_that_asks_for_scores_is_refused_with_its_line() -> None:
    """No past day holds a model's score, so the file is told which line asks for one; the word in
    its text is no asking."""
    said = "# no scores here\n"
    require_past_days(read_strategy((FILE + said).encode()))
    source = FILE + said + "\n\ndef best(day):\n    return day.scores['trend'].idxmax()\n"

    with pytest.raises(StrategyRefused, match="no past day has") as refused:
        require_past_days(read_strategy(source.encode()))

    assert refused.value.code == "strategy_judge.no_past_scores"
    assert "day.scores" in source.splitlines()[(refused.value.line or 0) - 1]


@pytest.mark.proves("task_control.every_refusal_of_a_strategy_says_what_to_change")
def test_every_refusal_of_a_strategy_says_where_and_what_to_change() -> None:
    """A refusal names the file's line, the day it was asked for, what it met and the change."""
    refused = StrategyRefused("task_control.strategy_read_refused", "D:/prices/day.csv", 12)

    words = refusal_words(refused, "strategies/mine.py", STRATEGY)

    assert words["what"] == "strategies/mine.py line 12: it opened D:/prices/day.csv"
    assert "take the value from `day`" in words["change"]


LEARNS = FILE.replace("0.06", '0.06\nfit_every = "quarter"') + (
    "\n\ndef fit(day):\n    x, y = day.learn(sessions=1260, ahead=21)\n    return y.mean()\n"
)


@pytest.mark.proves("task_control.a_strategy_file_says_how_it_learns_without_running")
@pytest.mark.parametrize(
    ("pace", "read"), [('"quarter"', "quarter"), ("63", 63)], ids=["quarter", "sessions"]
)
def test_a_file_says_how_it_learns_without_running(pace: str, read: str | int) -> None:
    """Its pace, and how much its fit asks for, stand in its text; a file without fit has none."""
    learns = read_strategy(LEARNS.replace('"quarter"', pace).encode()).learns

    assert learns == Learns(read, 1260, 21) and learns.needed == 1281
    assert read_strategy(FILE.encode()).learns is None


@pytest.mark.proves("task_control.a_strategy_file_says_how_it_learns_without_running")
@pytest.mark.parametrize(
    ("said", "instead", "line", "words"),
    [
        pytest.param('"quarter"', '"month"', None, "from 21 to 252", id="another-word"),
        pytest.param('"quarter"', "20", None, "from 21 to 252", id="more-often-than-monthly"),
        pytest.param("sessions=1260", "sessions=5 * 252", 14, "write its value", id="worked-out"),
        pytest.param("sessions=1260", "sessions=2521", 14, "from 60 to 2520", id="too-many"),
        pytest.param(", ahead=21", "", 14, "learn takes", id="no-horizon"),
        pytest.param("ahead=21", "ahead=0", 14, "from 1 to 252", id="the-same-open"),
        pytest.param("sessions=1260, ahead=21", "1260, 21", 14, "learn takes", id="unnamed"),
        pytest.param("day.learn(sessions=1260, ahead=21)", "1, 2", 13, "asks once", id="never"),
        pytest.param(
            "return y.mean()", "day.learn(sessions=60, ahead=5)", 13, "asks once", id="twice"
        ),
        pytest.param("fit(day)", "fit(day, x)", 13, "fit takes one argument", id="two-asked"),
    ],
)
def test_a_file_that_does_not_say_how_it_learns_is_refused(
    said: str, instead: str, line: int | None, words: str
) -> None:
    """What a fit needs must be known before it runs, so each number is written out."""
    with pytest.raises(StrategyRefused, match=r"strategy_file\.invalid") as refused:
        read_strategy(LEARNS.replace(said, instead).encode())

    assert words in refused.value.detail and refused.value.line == line
