"""A judged strategy file's result on the log: whole with its try's end, and read back with the
number of files tried."""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import create_data_root, return_series
from alphalattice.foundation.data_layer import history_file_tries as tries
from alphalattice.foundation.data_layer.history_entries import entries
from alphalattice.foundation.data_layer.history_file_results import (
    BOOK_MEASURES,
    NOT_RUN,
    Chance,
    FileResult,
    ScoresResult,
    file_result,
    judged,
    open_year,
    record_failure,
    record_result,
    strategy_entries,
    strategy_sources,
    year_opened,
    year_seen,
)
from alphalattice.foundation.data_layer.log import HostLog, define_in
from tests._support.history_fixtures import FILE_ENTRY as ENTRY

TEST_SOURCE = "src/alphalattice/foundation/data_layer/history_file_results.py"

AGENT = ("agent", "claude")
RESULT = FileResult(
    scorecard="blake3:" + "a" * 64,
    lead=0.031,
    error=0.012,
    books={
        "strategy": {name: 0.1 + n / 100 for n, name in enumerate(BOOK_MEASURES)},
        "list": {name: 0.2 + n / 100 for n, name in enumerate(BOOK_MEASURES)},
    },
    years=[(2024, {"strategy": 0.11, "list": 0.09}), (2025, {"strategy": -0.02, "list": 0.01})],
    months=["2024-12", "2025-01"],
    monthly_returns=[0.02, -0.01],
    sessions=504,
    tells=True,
)


@pytest.fixture
def log(tmp_path: Path) -> Iterator[HostLog]:
    """A log as a Host holds it, with one workspace and the types a Host defines at its open."""
    create_data_root(tmp_path / "data")
    with HostLog.open(tmp_path / "data") as opened:
        opened.record("workspace.created", ("workspace", "w1"), {"name": "w1"})
        kept = {"storage": "inline", "table": None, "measures": [], "keep": "forever"}
        with opened.unit() as con:
            text = "A trial's monthly returns."
            define_in(opened, con, "artifact_type", return_series.TYPE, text, kept, workspace="w1")
        yield opened


def begun(log: HostLog, name: str, **said: Any) -> str:
    """A file of this name entered and started: its trial."""
    entry = replace(ENTRY, file=f"blake3:{name}", label=name, **said)
    trial = tries.enter(log, "w1", entry, actor=AGENT).trial_id
    under = {"judge": entry.judge, "costs": entry.costs}
    tries.start(log, "w1", trial, entry.file, **under, actor=AGENT)
    return trial


@pytest.mark.proves(
    "data_layer.a_judged_file_has_its_measures_when_its_try_ends",
    "data_layer.an_entrys_chance_is_settled_when_its_try_ends",
)
def test_a_result_is_read_back_with_the_files_tried_then_and_now(log: HostLog) -> None:
    """The second of three files, two of them tried when it began, keeps its measures by book and
    year, and its first chance and score when its bytes are entered again with another chance."""
    begun(log, "first")
    trial = begun(log, "second")
    assert file_result(log, trial) is None

    record_result(log, "w1", trial, RESULT, actor=AGENT)
    begun(log, "third")
    again = replace(ENTRY, file="blake3:second", label="second", chance=0.99)
    assert tries.enter(log, "w1", again, actor=AGENT).trial_id == trial
    with pytest.raises(DataError, match="no open entry"):
        record_result(log, "w1", trial, replace(RESULT, lead=-0.05), actor=AGENT)

    held = file_result(log, trial)
    assert held is not None
    assert held[:5] == (RESULT.scorecard, 0.031, 0.012, 2, 3)
    assert held.chance == Chance(0.3, True, pytest.approx(0.49), None)
    log.record("workspace.created", ("workspace", "w2"), {"name": "w2"})
    foreign = tries.enter(log, "w2", ENTRY, actor=AGENT).trial_id
    with log.reading() as con, strategy_entries(con, "w1", ENTRY.window["universe"]) as rows:
        earlier = list(rows)
    assert [one.label for one in earlier] == ["third", "second", "first"]
    assert foreign not in {one.trial for one in strategy_sources(log, "w1")}
    second = earlier[1]
    assert (second.lead, second.error, second.sessions, second.chance) == (0.031, 0.012, 504, 0.3)
    assert second.change == ENTRY.idea
    assert log.read("SELECT count(*) FROM event WHERE type = 'prediction.scored'")[0][0] == 1

    # What its maker is said to have tried is of the bytes: read with each try of them, whichever
    # workspace has it, never fewer than was told once, and counted among no other files.
    for tried, told in ((None, 1), (1, 1), (40, 40), (12, 40)):
        with log.unit() as con:
            told_with = {"source": "claim", "actor": AGENT}
            tries.tell_tries_in(log, con, "w2", "blake3:second", tried, **told_with)
        held = file_result(log, trial)
        assert held is not None and (held.told, held.files_now) == (told, 3)
    page = [one for entry in entries(log, workspace="w1").entries for one in entry.tries]
    assert sorted(one.told for one in page) == [1, 1, 40]
    assert log.read("SELECT state FROM trial WHERE trial_id = ?", (trial,))[0][0] == "completed"
    years = log.read(
        "SELECT m.dims, m.value FROM measure m JOIN definition_name n"
        " ON n.definition_id = m.metric_id WHERE n.name = 'book_yearly_return' ORDER BY m.dims"
    )
    assert [tuple(row) for row in years] == [
        ('{"book":"list","year":2024}', 0.09),
        ('{"book":"list","year":2025}', 0.01),
        ('{"book":"list"}', 0.2),
        ('{"book":"strategy","year":2024}', 0.11),
        ('{"book":"strategy","year":2025}', -0.02),
        ('{"book":"strategy"}', 0.1),
    ]


@pytest.mark.proves("data_layer.a_year_opened_is_seen_by_the_whole_family")
def test_a_year_opened_for_one_version_is_seen_by_every_other(log: HostLog) -> None:
    """The file it was changed from, one changed from the same, and the same bytes judged over a
    later span were all shown it, each once; the one it was opened for has its own mark, and a file
    of another line has seen nothing."""
    first = begun(log, "first")
    second = begun(log, "second", parent=first, change="a longer line")
    beside = begun(log, "beside", parent=first, change="a shorter line")
    other = begun(log, "other")
    assert year_seen(log, first) is None

    record_result(log, "w1", second, RESULT, actor=AGENT)
    span = {"after": date(2025, 12, 19), "through": date(2026, 12, 21)}
    open_year(log, "w1", second, **span, actor=AGENT)
    later = replace(ENTRY, file="blake3:second", label="second", parent=None)
    later = replace(later, window=ENTRY.window | {"valid_to": "2026-01-20"})
    again = tries.enter(log, "w1", later, actor=AGENT).trial_id
    assert again != second

    for kin in (first, beside, again):
        assert year_opened(log, kin) is None
        assert year_seen(log, kin) == (year_opened(log, second), span["through"])
    assert year_seen(log, second) is None and year_seen(log, other) is None


@pytest.mark.proves("data_layer.a_judged_file_has_its_measures_when_its_try_ends")
def test_a_models_result_is_read_back_and_counted_with_the_strategies(log: HostLog) -> None:
    """After one strategy it is the second file tried. Its ranking, never a year's, is what its
    chance is settled by, and one its own file stopped has a scorecard of its kind."""
    begun(log, "strategy")
    trial = begun(log, "model", kind="model", costs={})
    result = ScoresResult(RESULT.scorecard, 0.03, 0.012, 2247, 84, [(2024, 0.9)], tells=True)

    record_result(log, "w1", trial, result, actor=AGENT)
    stopped = begun(log, "stopped", kind="model", costs={})
    record_failure(
        *(log, "w1", stopped, tries.FileFault.OVER_TIME, "blake3:" + "b" * 64),
        kind="model",
        actor=AGENT,
    )

    held, failed = file_result(log, trial), file_result(log, stopped)
    assert held is not None and held[:5] == (RESULT.scorecard, 0.03, 0.012, 2, 3)
    assert held.chance == Chance(0.3, True, pytest.approx(0.49), None)
    assert failed is not None and failed[1:5] == (None, None, 3, 3)
    asked = log.read("SELECT target FROM prediction WHERE trial_id = ?", (trial,))[0][0]
    assert json.loads(asked) == {"kind": "strategy_file", "true_when": "ranking_above_zero"}
    kinds = log.read(
        "SELECT DISTINCT n.name FROM artifact a JOIN definition_name n"
        " ON n.definition_id = a.type_id ORDER BY 1"
    )
    assert [row[0] for row in kinds] == ["model_scorecard"]
    (one,) = judged(log, "w1", "model")
    assert (one.trial, one.goal, judged(log, "w1", "strategy")) == (trial, None, [])
    assert one.scorecard == file_result(log, trial).scorecard
    (listed,) = [row for row in entries(log, workspace="w1").entries if row.subject == trial]
    tried = listed.tries[0]
    assert (tried.lead, tried.error, tried.sessions, tried.together) == (0.03, 0.012, 2247, 84)


@pytest.mark.proves("data_layer.a_judged_file_has_its_measures_when_its_try_ends")
def test_a_try_its_file_stopped_has_a_scorecard_and_no_lead(log: HostLog) -> None:
    """It ends as failed by its cause, still counts among the files tried, and has no number."""
    trial, digest = begun(log, "file"), "blake3:" + "b" * 64

    record_failure(log, "w1", trial, tries.FileFault.OVER_TIME, digest, actor=AGENT)

    held = file_result(log, trial)
    assert held is not None and held[:5] == (digest, None, None, 1, 1)
    assert held.chance == Chance(0.3, None, None, NOT_RUN)
    due = "SELECT count(*) FROM prediction WHERE outcome_seq IS NULL"
    assert log.read(due)[0][0] == 0
    assert log.read("SELECT state FROM trial WHERE trial_id = ?", (trial,))[0][0] == "failed"


@pytest.mark.proves("data_layer.a_judged_file_has_its_measures_when_its_try_ends")
@pytest.mark.parametrize("broken", ["artifact.produced", "result.recorded", "prediction.scored"])
def test_a_result_that_cannot_be_kept_whole_leaves_the_try_open(
    log: HostLog, monkeypatch: pytest.MonkeyPatch, broken: str
) -> None:
    """A full disk at any of its events: the try still runs, with no measure, and the same
    result is kept whole once there is room."""
    trial, record = begun(log, "file"), HostLog.record

    def full(self: HostLog, type_: str, *args: object, **named: object) -> object:
        if type_ == broken:
            raise OSError("the disk is full")
        return record(self, type_, *args, **named)

    with monkeypatch.context() as disk:
        disk.setattr(HostLog, "record", full)
        with pytest.raises(OSError, match="the disk is full"):
            record_result(log, "w1", trial, RESULT, actor=AGENT)

    assert log.read("SELECT state FROM trial WHERE trial_id = ?", (trial,))[0][0] == "running"
    assert log.read("SELECT count(*) FROM measure")[0][0] == 0
    record_result(log, "w1", trial, RESULT, actor=AGENT)
    assert file_result(log, trial) is not None
    with pytest.raises(DataError, match="no open entry"):
        record_result(log, "w1", trial, RESULT, actor=AGENT)
