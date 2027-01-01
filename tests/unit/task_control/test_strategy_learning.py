"""When a strategy's fit is due, and its past days as its child reads them."""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pytest

from alphalattice.control.task_control.strategy_day import DayTable, FitDay
from alphalattice.control.task_control.strategy_guard import StrategyRefused
from alphalattice.control.task_control.strategy_learning import (
    Learns,
    PastBlock,
    PastDays,
    WrittenPast,
    due_days,
)
from alphalattice.foundation.feature_engine.runtime.strategy_training import returns_that_followed

TEST_SOURCE = "src/alphalattice/control/task_control/strategy_learning.py"

FIRST = date(2024, 2, 15)
SESSIONS = tuple(FIRST + timedelta(days=n) for n in range(200))
DAY = DayTable(
    day=date(2024, 3, 1),
    names=("A",),
    sectors=("Energy",),
    factor_ids=("vol_63", "rev_5"),
    factors=np.array([[0.2, 0.1]]),
    ranks=np.array([[1.0, 0.0]]),
    sessions=(),
    returns=np.empty((0, 1)),
    score_ids=(),
    scores=np.empty((1, 0)),
)


def blocks() -> Iterator[PastBlock]:
    """Two names on the first day, and the second of them on the next."""
    yield PastBlock(np.array([0, 1]), np.array([[0.1, 0.2], [np.nan, 0.4]]), np.array([0.5, -0.5]))
    yield PastBlock(np.array([1]), np.array([[0.7, 0.8]]), np.array([0.25]))


PAST = PastDays(
    learns=Learns("quarter", 60, 5),
    factor_ids=DAY.factor_ids,
    sessions=(date(2024, 1, 2), date(2024, 1, 3)),
    names=("A", "B"),
    rows=3,
    left_out=1,
    revisions="made up",
    blocks=blocks,
)


@pytest.mark.proves("task_control.a_fit_is_due_at_the_pace_its_file_names")
@pytest.mark.parametrize(
    ("every", "due"),
    [
        pytest.param("quarter", [FIRST, date(2024, 4, 1), date(2024, 7, 1)], id="quarter"),
        pytest.param(63, [SESSIONS[n] for n in (0, 63, 126, 189)], id="sixty-three-sessions"),
    ],
)
def test_the_first_day_and_then_each_turn_of_the_pace(every: str | int, due: list[date]) -> None:
    """The first day is due whatever its place in the quarter. Counted on from the last due day,
    a later run finds the same days."""
    assert list(due_days(every, SESSIONS)) == due
    after = [day for day in SESSIONS if day >= due[1]]
    assert list(due_days(every, after)) == due[1:]


def _read(written: WrittenPast) -> FitDay:
    told = dict(written.header) | {"path": str(written.path)}
    line, _, block = DAY.message(1, {}, past=told).partition(b"\n")
    return FitDay(json.loads(line), bytearray(block))


@pytest.mark.proves("task_control.a_fit_is_given_its_past_days_and_no_more")
def test_past_days_read_in_the_child_as_they_were_written(tmp_path: Path) -> None:
    """A row for each name whose return is known, by day and name; the file is gone afterwards,
    and equal days have equal digests whatever their folder."""
    with PAST.written(tmp_path) as written:
        x, y = _read(written).learn(sessions=60, ahead=5)
        digest = written.digest
        with pytest.raises(ValueError, match="what the file's text says"):
            _read(written).learn(sessions=61, ahead=5)
    (tmp_path / "again").mkdir()
    with PAST.written(tmp_path / "again") as again:
        assert again.digest == digest
    another = replace(PAST, names=("A", "C"))
    with another.written(tmp_path) as other:
        assert other.digest != digest

    rows = [(str(day.date()), name) for day, name in x.index]
    assert rows == [("2024-01-02", "A"), ("2024-01-02", "B"), ("2024-01-03", "B")]
    np.testing.assert_array_equal(x.to_numpy(), [[0.1, 0.2], [np.nan, 0.4], [0.7, 0.8]])
    assert list(x.columns) == ["vol_63", "rev_5"] and list(y) == [0.5, -0.5, 0.25]
    assert y.index.equals(x.index)
    assert [path.name for path in tmp_path.iterdir()] == ["again"]


@pytest.mark.proves("task_control.a_fit_is_given_its_past_days_and_no_more")
def test_past_days_that_no_child_could_hold_are_refused_with_their_size(tmp_path: Path) -> None:
    """A file that learns from more than its process may hold is told so before one starts."""
    large = replace(PAST, rows=70_000_000)

    with pytest.raises(StrategyRefused, match="strategy_table_too_large") as refused:
        large.written(tmp_path).__enter__()

    assert refused.value.detail == "its past days are 2.2 GB" and not list(tmp_path.iterdir())


@pytest.mark.proves("task_control.a_fit_is_given_its_past_days_and_no_more")
def test_a_fit_splits_whole_sessions_and_purges_its_label_horizon(tmp_path: Path) -> None:
    sizes = (2, 1, 0, 2, 1, 2, 1) * 4
    opens = 100.0 + np.arange(len(sizes) + 4) ** 2
    changes = np.r_[0.0, opens[1:] / opens[:-1] - 1.0][:, None]
    followed = returns_that_followed(changes, 0, len(sizes), 3).ravel()

    def growing() -> Iterator[PastBlock]:
        for size, change in zip(sizes, followed, strict=True):
            yield PastBlock(
                np.arange(2 - size, 2, dtype=np.int32),
                np.ones((size, len(PAST.factor_ids))),
                np.full(size, change),
            )

    past = replace(
        PAST,
        learns=Learns("quarter", 60, 3),
        sessions=SESSIONS[: len(sizes)],
        rows=sum(sizes),
        blocks=growing,
    )
    with past.written(tmp_path) as written:
        day = _read(written)
        folds = day.folds()
        x, y = day.learn(sessions=60)
        assert x.index.equals(y.index)
        codes = x.index.codes[0]
        end = codes + 4  # the return spans the next open through the fourth
        np.testing.assert_allclose(y, opens[end] / opens[codes + 1] - 1)
        for start, (train, validate) in zip((7, 14, 21), folds, strict=True):
            assert SESSIONS[end[train[-1]]] < SESSIONS[start]
            assert SESSIONS[end[validate[-1]]] < SESSIONS[start + 7]
            np.testing.assert_array_equal(train, np.flatnonzero(end < start))
            np.testing.assert_array_equal(
                validate, np.flatnonzero((codes >= start) & (end < start + 7))
            )

    long = replace(past, learns=Learns("quarter", 60, 11))
    with (
        long.written(tmp_path) as written,
        pytest.raises(
            ValueError, match=r"past_days\.folds_too_few: folds\(3\) needs 52 sessions, has 28"
        ),
    ):
        _read(written).folds()
