"""The files a strategy starts from, and the check that asks each day twice.

integration: the check's own child is a real process; here each file runs in this one, and the
commands' whole road is one test of its own.
"""

from __future__ import annotations

import json
import pickle
from collections.abc import Iterator, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any, Self

import numpy as np
import pytest

from alphalattice.control.task_control.authored_file import kept
from alphalattice.control.task_control.file_exam import sample_days, sample_past
from alphalattice.control.task_control.strategy_authoring import (
    STARTS,
    check_strategy,
    new_strategy,
)
from alphalattice.control.task_control.strategy_day import Day, DayTable, FitDay
from alphalattice.control.task_control.strategy_file import STRATEGY, checked_shares, read_strategy
from alphalattice.control.task_control.strategy_learning import PastBlock, WrittenPast
from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
from alphalattice.foundation.feature_engine.runtime.strategy_days import LIST
from alphalattice.investment.portfolio_strategy_lab.policies.buffered_equal_weight import (
    whole_book_hysteresis_selection,
)

TEST_SOURCE = "src/alphalattice/control/task_control/strategy_authoring.py"
GUIDE = "docs/public-source/verification/extending-workspace.md"
FACTORS = {each.factor_id: each.formula for each in FeatureCatalog.load().factors}


class Here:
    """A file's child that runs it in this process, for a file this test wrote."""

    asks = "positions"
    start_seconds, days_seconds, peak_bytes, memory_held = 1.0, 0.012, 70_000_000, True
    fit_seconds = 0.5
    model: bytes | None = None

    def __init__(self, source: bytes, scratch: Path) -> None:
        del scratch
        self._file: dict[str, Any] = {}
        exec(compile(source, "strategy", "exec"), self._file)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self._file.clear()

    def shares(
        self, day: DayTable, held: Mapping[str, float] | None
    ) -> list[tuple[object, object]]:
        line, _, block = day.message(1, held).partition(b"\n")
        model = None if self.model is None else (lambda: pickle.loads(self.model or b""))
        answer = self._file[self.asks](Day(json.loads(line), bytearray(block), model))
        return [(str(name), float(share)) for name, share in answer.items()]

    def fit(self, day: DayTable, past: WrittenPast) -> bytes:
        told = dict(past.header) | {"path": str(past.path)}
        line, _, block = day.message(1, None, past=told).partition(b"\n")
        return pickle.dumps(self._file["fit"](FitDay(json.loads(line), bytearray(block))), 5)


def _check(workspace: Path, name: str) -> dict[str, Any]:
    return check_strategy(workspace, name, FACTORS, child=Here)


@pytest.mark.proves("task_control.a_new_strategy_passes_its_check_as_it_stands")
@pytest.mark.parametrize(
    ("start", "held", "cash"),
    [("hold-the-list", 100, 0.0), ("momentum", 35, 0.5), ("slow-ridge", 30, 0.0)],
)
def test_each_file_to_start_from_passes_its_check(
    tmp_path: Path, start: str, held: int, cash: float
) -> None:
    """The written file is checked as it stands, and its exact bytes are what is kept. The last
    made-up month is rougher than its year, so momentum leaves half in cash."""
    written = new_strategy(tmp_path, "mine", FACTORS, start=start)
    answer = _check(tmp_path, "mine")

    assert answer["status"] == "PASSED", answer
    assert answer["sample"] == {
        "days": max(12, answer["parts"] + 1),
        "names_held": held,
        "cash": cash,
        "days_cut": 0,
    }
    assert ("fit" in answer) == (start == "slow-ridge")
    # Neither orders the next command: each says what is so, and its caller offers what may follow.
    assert not {"next_action", "next"} & {*written, *answer}
    assert written["detail"] and answer["detail"]
    source = (tmp_path / written["file"]).read_bytes()
    assert kept(tmp_path / STRATEGY.checked, answer["hash"], STRATEGY).source == source
    with pytest.raises(ValueError, match=r"strategy_new\.exists:mine"):
        new_strategy(tmp_path, "mine", FACTORS, start=start)


@pytest.mark.proves("task_control.a_new_strategy_passes_its_check_as_it_stands")
def test_the_guides_own_example_passes_its_check(tmp_path: Path) -> None:
    """The strategy the public guide shows runs as printed."""
    root = Path(__file__).parents[3]
    chinese_guide = "docs/site/prose/zh/reference/extending-workspace.md"
    examples = [
        (root / path)
        .read_text(encoding="utf-8")
        .partition(section)[2]
        .partition("```python\n")[2]
        .partition("```")[0]
        for path, section in (
            (GUIDE, "## A strategy of your own"),
            (chinese_guide, "## 编写策略"),
        )
    ]
    assert examples[0] and examples[0] == examples[1]
    (tmp_path / "strategies").mkdir()
    (tmp_path / "strategies" / "quarterly.py").write_text(examples[0], "utf-8")

    answer = _check(tmp_path, "quarterly")

    assert (answer["status"], answer["sample"]["names_held"]) == ("PASSED", 8), answer


@pytest.mark.proves("task_control.a_part_may_be_left_alone_when_a_name_leaves_the_list")
def test_a_file_that_leaves_its_part_alone_passes_its_check(tmp_path: Path) -> None:
    """It buys the whole list once. Each third made-up day a name it holds leaves that list, and
    what it holds is still its answer."""
    top = STARTS["hold-the-list"].partition("def positions")[0]
    path = tmp_path / "strategies" / "still.py"
    path.parent.mkdir()
    body = "def positions(day):\n    return day.held if len(day.held) else "
    path.write_text(top + body + "dict.fromkeys(day.names, 0.01)\n", encoding="utf-8")

    answer = _check(tmp_path, "still")

    assert (answer["status"], answer["sample"]["names_held"]) == ("PASSED", 100), answer


@pytest.mark.proves("task_control.a_new_strategy_passes_its_check_as_it_stands")
@pytest.mark.parametrize(("parts", "days"), [(3, 12), (21, 22)], ids=["three", "one-a-month"])
def test_each_part_is_asked_with_what_that_part_holds(
    tmp_path: Path, parts: int, days: int
) -> None:
    """A day's answer is what its own part holds when that part is due again. However many the
    parts, each has its turn, and the first is asked again."""
    given: list[list[str]] = []

    class Watched(Here):
        def shares(self, day: DayTable, held: Mapping[str, float]) -> list[tuple[object, object]]:
            given.append(sorted(held))
            return super().shares(day, held)

    path = tmp_path / "strategies" / "mine.py"
    path.parent.mkdir()
    top = STARTS["momentum"].partition("HOLD")[0].replace("parts = 3", f"parts = {parts}")
    path.write_text(top + "def positions(day):\n    return {day.names[50 + day.date.day]: 0.01}\n")

    assert check_strategy(tmp_path, "mine", FACTORS, child=Watched)["status"] == "PASSED"

    reads = read_strategy(path.read_bytes()).reads  # it is shown the names that have traded so long
    shown = (day.traded_for(reads) for day in sample_days(FACTORS, days))
    said = [[day.names[50 + day.day.day]] for day in shown]
    assert given[:days] == [[]] * parts + said[: days - parts]


@pytest.mark.proves("task_control.a_new_strategy_passes_its_check_as_it_stands")
@pytest.mark.parametrize(("parts", "days", "cut"), [(2, 12, 6), (21, 22, 11)])
def test_a_name_the_other_parts_already_fill_is_cut_in_the_sample(
    tmp_path: Path, parts: int, days: int, cut: int
) -> None:
    """Each part puts all it has in one name that may be half the book: of 21, the first ten fill
    it and part of the eleventh, and every later first turn is cut."""
    path = tmp_path / "strategies" / "mine.py"
    path.parent.mkdir()
    top = STARTS["momentum"].partition("HOLD")[0].replace("parts = 3", f"parts = {parts}")
    top = top.replace("largest_name = 0.06", "largest_name = 0.5")
    path.write_text(top + "def positions(day):\n    return {'NAME050': 1.0}\n")

    sample = _check(tmp_path, "mine")["sample"]

    assert (sample["days"], sample["days_cut"]) == (days, cut)


@pytest.mark.proves("task_control.a_new_strategy_passes_its_check_as_it_stands")
@pytest.mark.parametrize("names", [("SPY",), ("BRK-B", "GLD", "SPY")], ids=["one", "three"])
def test_a_list_written_by_hand_is_on_every_made_up_day(
    tmp_path: Path, names: tuple[str, ...]
) -> None:
    """The file asks for each name it wrote, by that name, on every day it is asked."""
    path = tmp_path / "strategies" / "mine.py"
    path.parent.mkdir()
    path.write_text(
        f'name = "Mine"\nuniverse = "names: {", ".join(names)}"\n'
        "parts = 1\nlargest_name = 1.0\n\n\n"
        "def positions(day):\n"
        f"    return {{name: 1 / {len(names)} for name in {names!r} if day.returns[name].size}}\n",
        encoding="utf-8",
    )

    answer = _check(tmp_path, "mine")

    assert (answer["status"], answer["sample"]["names_held"]) == ("PASSED", len(names)), answer


@pytest.mark.proves("task_control.a_new_strategy_passes_its_check_as_it_stands")
def test_the_momentum_file_picks_as_half_of_the_shipped_strategy_does() -> None:
    """Ranked by the same numbers, with what it held, it names the 35 the shipped half names."""
    child = Here(STARTS["momentum"].encode(), Path())
    rise = list(FACTORS).index("mom_252_21")
    rng, held = np.random.default_rng(3), dict[str, float]()
    for day in sample_days(FACTORS):
        day.factors[:, rise] = np.round(rng.normal(size=100), 1)  # ties, settled by name
        before = np.array([held.get(name, 0.0) for name in day.names])
        shipped = whole_book_hysteresis_selection(
            scores=day.factors[:, rise],
            decision_eligible=np.ones(100, dtype=np.bool_),
            ordered_listing_ids=day.names,
            previous_target_weights=before if held else None,
            top_k=35,
            exit_rank=70,
        )
        held = checked_shares(child.shares(day, held), day.names, held)
        assert set(held) == {day.names[place] for place in shipped}
        assert set(held.values()) <= {1 / 35, 0.5 / 35} and len(set(held.values())) == 1


@pytest.mark.proves("task_control.a_strategy_that_remembers_is_found")
@pytest.mark.parametrize(
    ("kept_between", "day"),
    [
        pytest.param("seen.append(1); n = len(seen)", 0, id="a-count"),
        pytest.param("seen.append(day.date); n = 1 + (min(seen) < day.date)", 1, id="a-first-day"),
        pytest.param("n = int(np.random.default_rng().integers(1, 99))", 0, id="a-chance-draw"),
    ],
)
def test_a_file_that_keeps_something_between_days_is_refused(
    tmp_path: Path, kept_between: str, day: int
) -> None:
    """Asked the same days in the other order and afresh, it answers one differently: the first
    such day is named, and its bytes are not kept."""
    top = STARTS["hold-the-list"].partition("def positions")[0]
    body = f"import numpy as np\nseen = []\n\ndef positions(day):\n    {kept_between}\n"
    path = tmp_path / "strategies" / "mine.py"
    path.parent.mkdir()
    path.write_text(top + body + "    return {day.names[n]: 0.05}\n", encoding="utf-8")

    failed = _check(tmp_path, "mine")["failed"]

    assert failed["code"] == "strategy_check.remembers"
    # a chance draw may answer a day twice alike, so any later day may be the first that differs
    named = (
        sample_days(FACTORS)[day:] if "random" in kept_between else sample_days(FACTORS)[day:][:1]
    )
    assert any(f"asked for {one.day.isoformat()}" in failed["what"] for one in named)
    assert "keep nothing" in failed["change"]
    assert not (tmp_path / STRATEGY.checked).exists()


@pytest.mark.proves("task_control.a_new_strategy_passes_its_check_as_it_stands")
def test_the_made_up_days_hold_what_trips_a_file() -> None:
    """Names come and go, values and a sector are missing, and one name is young."""
    days = sample_days(FACTORS)
    everyone = {name for day in days for name in day.names}

    assert len(days) == 12 and {len(day.names) for day in days} == {100}
    assert len(everyone) == 103
    assert all(np.isnan(day.factors).any() and None in day.sectors for day in days)
    assert all(np.isnan(day.returns).any() for day in days)
    volatility = days[0].factor_ids.index("vol_63")
    assert np.nanmin(np.stack([day.factors[:, volatility] for day in days])) > 0
    assert {read_strategy(text.encode()).universe for text in STARTS.values()} == {LIST}


RIDGE = read_strategy(STARTS["slow-ridge"].encode())


@pytest.mark.proves("task_control.a_strategy_that_remembers_is_found")
def test_a_file_whose_fit_draws_by_chance_is_refused(tmp_path: Path) -> None:
    """Made again on the same past days, its fit returns something else: a live day would not
    have learned what its past run did."""
    returned = "return pd.Series(slope"
    source = STARTS["slow-ridge"].replace(
        returned, f"{returned} + np.random.default_rng().random()"
    )
    path = tmp_path / "strategies" / "mine.py"
    path.parent.mkdir()
    path.write_text(source, encoding="utf-8")

    failed = _check(tmp_path, "mine")["failed"]

    assert (
        failed["code"] == "strategy_check.remembers" and "its fit is made again" in failed["what"]
    )


def _learned(past_ranks: np.ndarray, followed: np.ndarray, folder: Path) -> Any:
    """What the ridge returns for these past days, each of a hundred names."""
    day = sample_days(FACTORS)[0]
    assert RIDGE.learns is not None
    names = np.arange(len(day.names), dtype=np.int32)

    def blocks() -> Iterator[PastBlock]:
        for ranks, returns in zip(past_ranks, followed, strict=True):
            yield PastBlock(names, ranks, returns)

    past = replace(
        sample_past(RIDGE.learns, day),
        sessions=sample_past(RIDGE.learns, day).sessions[: len(followed)],
        rows=followed.size,
        blocks=blocks,
    )
    with past.written(folder) as written, Here(RIDGE.source, folder) as child:
        return pickle.loads(child.fit(day, written)).to_numpy()


def _found(scores: np.ndarray, returns: np.ndarray) -> tuple[float, float]:
    """The mean of each day's rank correlation of the two, and its t."""
    places = [np.argsort(np.argsort(lane, axis=1), axis=1) for lane in (scores, returns)]
    each = np.array([np.corrcoef(*day)[0, 1] for day in zip(*places, strict=True)])
    return float(each.mean()), float(each.mean() / (each.std() / np.sqrt(len(each))))


@pytest.mark.proves("task_control.a_file_that_learns_finds_what_is_there_and_nothing_else")
def test_the_ridge_finds_a_planted_factor_and_no_shuffled_return(tmp_path: Path) -> None:
    """Learned from 300 days in which one factor foretells a little of the return, as a real one
    might, its score finds the return of the 300 days after them; learned from returns shuffled
    within each day, it finds none of the shuffled ones."""
    rng = np.random.default_rng(1223)
    ranks = rng.random((600, 100, len(FACTORS)))
    planted = list(FACTORS).index("rev_5")
    returns = 0.01 * (ranks[:, :, planted] - 0.5) + rng.normal(0, 0.06, ranks.shape[:2])
    shuffled = rng.permuted(returns, axis=1)
    before, after = slice(300), slice(300, None)

    learned = _learned(ranks[before], returns[before], tmp_path)
    of_nothing = _learned(ranks[before], shuffled[before], tmp_path)

    found, t = _found(ranks[after] @ learned, returns[after])
    assert found > 0.02 and t > 4, (found, t)
    assert int(np.argmax(np.abs(learned))) == planted
    found, t = _found(ranks[after] @ of_nothing, shuffled[after])
    assert abs(t) < 3, (found, t)
