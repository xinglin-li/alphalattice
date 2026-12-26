"""A span of strategy days as the folder a person's own tools open.

integration: the export writes real Parquet files and marks the machine's log.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from alphalattice.capabilities.domain_contracts.host_stop import HostStopping
from alphalattice.control.task_control.strategy_authoring import sample_days
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.feature_engine.runtime import strategy_day_export
from alphalattice.foundation.feature_engine.runtime.strategy_day_export import (
    EXPORTED,
    publish_days,
)
from alphalattice.foundation.feature_engine.runtime.strategy_days import DayRevisions, StrategyDay
from alphalattice.kernel.files import rename_folder

TEST_SOURCE = "src/alphalattice/foundation/feature_engine/runtime/strategy_day_export.py"

NOW_US = 1_780_000_000_000_000
AS_FETCHED = DayRevisions(known_us=NOW_US, lived=False, members="m", definitions="d", code="c")


def days_of(*, corrected: bool = False) -> list[StrategyDay]:
    """A dozen made-up days whose list changes; when `corrected`, the last two were lived, and
    knew one earlier return as another number."""
    tables = sample_days(("vol_63", "mom_21"))
    days = [StrategyDay(table, table.names, AS_FETCHED) for table in tables]
    if corrected:
        for number in (-2, -1):
            table = days[number].table
            returns = table.returns.copy()
            returns[100, 50] += 0.01
            days[number] = StrategyDay(
                replace(table, returns=returns),
                table.names,
                replace(AS_FETCHED, known_us=7, lived=True),
            )
    return days


def publish(
    folder: Path,
    days: Sequence[StrategyDay],
    read: Iterator[StrategyDay] | None = None,
    now_us: int = NOW_US,
) -> dict[str, Any]:
    sessions = tuple(day.table.day for day in days)
    return publish_days(folder, sessions, read or iter(days), now_us=now_us)


@pytest.mark.usefixtures("recording_history")
@pytest.mark.proves("feature_engine.an_export_gives_back_each_day_whole")
@pytest.mark.parametrize("corrected", [False, True], ids=["as-fetched", "corrected-later"])
def test_a_folder_gives_back_every_table_of_every_day(tmp_path: Path, corrected: bool) -> None:
    """Each day's factors, ranks and sectors stand in its rows, and its returns are the sessions
    up to its own as the newest row it knew has them, though each is written once."""
    days = days_of(corrected=corrected)

    folder = Path(publish(tmp_path, days)["folder"])

    factors, ranks, returns = (
        pd.read_parquet(folder / name) for name in ("factors", "ranks", "returns")
    )
    assert len(returns) < 1.2 * days[0].table.returns.size
    for table in (day.table for day in days):
        for written, own in ((factors, table.factors), (ranks, table.ranks)):
            rows = written[written["day"] == table.day].set_index("name")
            np.testing.assert_array_equal(rows.loc[list(table.names), list(table.factor_ids)], own)
        sectors = factors[factors["day"] == table.day]["sector"]
        assert [None if pd.isna(sector) else sector for sector in sectors] == list(table.sectors)
        known = returns[returns["from_day"] <= table.day].drop_duplicates(
            ["session", "name"], keep="last"
        )
        whole = known.pivot(index="session", columns="name", values="return")
        np.testing.assert_array_equal(
            whole.reindex(index=list(table.sessions), columns=list(table.names)), table.returns
        )


@pytest.mark.usefixtures("recording_history")
@pytest.mark.proves("feature_engine.a_day_names_the_version_of_each_input")
def test_the_folder_says_how_each_of_its_days_was_read(tmp_path: Path) -> None:
    """Days read alike are one entry; the days the workspace lived through are another."""
    days = days_of(corrected=True)

    about = json.loads(
        (Path(publish(tmp_path, days)["folder"]) / "about.json").read_text(encoding="utf-8")
    )

    spans = [(e["first"], e["last"], e["read"]["lived"], e["read"]["how"]) for e in about["days"]]
    sessions = [day.table.day.isoformat() for day in days]
    assert spans == [
        (sessions[0], sessions[-3], False, "from the history as fetched"),
        (sessions[-2], sessions[-1], True, "as the workspace knew it then"),
    ]
    assert set(about["tables"]) == {"factors", "ranks", "returns"}


@pytest.mark.usefixtures("recording_history")
@pytest.mark.proves("feature_engine.a_stopped_export_leaves_nothing_that_looks_finished")
def test_a_stopped_export_leaves_no_folder_and_no_mark(tmp_path: Path) -> None:
    """A stop in the middle leaves no name and no mark; what a killed Host left goes with the
    next export, which marks its span on the log."""
    days = days_of()
    killed = tmp_path / ".20200102-20201231-20210101T000000.partial"
    killed.mkdir()

    def stopped() -> Iterator[StrategyDay]:
        yield from days[:5]
        raise HostStopping

    with pytest.raises(HostStopping):
        publish(tmp_path, days, stopped())
    left, marked = list(tmp_path.iterdir()), marks()
    made = publish(tmp_path, days)

    assert (left, marked) == ([], [])
    assert [str(path) for path in tmp_path.iterdir()] == [made["folder"]]
    span = {"first": made["first"], "last": made["last"], "known_us": NOW_US}
    assert marks() == [span]


@pytest.mark.usefixtures("recording_history")
@pytest.mark.proves("feature_engine.a_stopped_export_leaves_nothing_that_looks_finished")
def test_an_export_that_cannot_have_its_name_leaves_no_mark(tmp_path: Path) -> None:
    """A second export of one span in one second finds its name taken: the first keeps its folder
    and its one mark, and nothing is left of the second."""
    days = days_of()
    made = publish(tmp_path, days)

    with pytest.raises(OSError, match=Path(made["folder"]).name):
        publish(tmp_path, days)

    assert [str(path) for path in tmp_path.iterdir()] == [made["folder"]]
    assert len(pd.read_parquet(Path(made["folder"]) / "factors")) and len(marks()) == 1


@pytest.mark.usefixtures("recording_history")
@pytest.mark.proves("feature_engine.a_stopped_export_leaves_nothing_that_looks_finished")
@pytest.mark.parametrize("marked", [True, False], ids=["its-mark-committed", "its-mark-undone"])
def test_a_folder_stands_as_long_as_its_mark(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, marked: bool
) -> None:
    """The export fails once its folder has its name: in the sync after the log's commit, or
    before the commit. The folder and the mark stay, or go, together, and the next export has
    both."""
    days = days_of()

    def lost(*_: object) -> None:
        raise OSError("disk lost")

    with monkeypatch.context() as failing:

        def renamed(staged: Path, target: Path) -> None:
            rename_folder(staged, target)
            if marked:
                failing.setattr(os, "fsync", lost)  # from here on, so the commit's own sync
            else:
                lost()

        failing.setattr(strategy_day_export, "rename_folder", renamed)
        with pytest.raises(OSError, match="disk lost"):
            publish(tmp_path, days)
    kept = [path.name for path in tmp_path.iterdir()]
    again = publish(tmp_path, days, now_us=NOW_US + 1_000_000 * marked)

    assert (len(kept), len(marks())) == ((1, 2) if marked else (0, 1))
    assert sorted(path.name for path in tmp_path.iterdir()) == sorted(
        [*kept, Path(again["folder"]).name]
    )


def marks() -> list[dict[str, object]]:
    opened = history.opened_log()
    assert opened is not None
    held, workspace = opened
    held.flush()
    rows = held.read(
        "SELECT attrs FROM event WHERE type = ? AND subject_id = ? ORDER BY seq",
        (EXPORTED, workspace),
    )
    return [json.loads(row[0]) for row in rows]
