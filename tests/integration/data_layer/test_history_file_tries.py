"""A strategy file's try on the log: entered whole before its first day, once, and counted."""

from __future__ import annotations

import json
import os
import secrets
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import asdict, replace
from datetime import date
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.foundation.data_layer import create_data_root, history, inputs, tables
from alphalattice.foundation.data_layer import history_file_tries as tries
from alphalattice.foundation.data_layer.history_file_tries import BriefAnswer, FileFault
from alphalattice.foundation.data_layer.log import HostLog, replay, verify_whole
from alphalattice.interface.local_application import trial_history
from alphalattice.kernel.identity import blake3_digest
from alphalattice.protocols.actor_execution.contracts import ActorKind
from tests._support.history_fixtures import FILE_ENTRY as ENTRY

TEST_SOURCE = "src/alphalattice/foundation/data_layer/history_file_tries.py"

AGENT = ("agent", "claude")
JUDGED = {"judge": ENTRY.judge, "costs": ENTRY.costs}
OTHER = replace(ENTRY, file="blake3:reversal", idea="Losers of a week recover.", label="reversal")


STUDY = SimpleNamespace(
    task_id=None,
    hypothesis_id=None,
    binding=SimpleNamespace(actor_kind=ActorKind.HUMAN, actor_id="researcher"),
    program=SimpleNamespace(
        kind="RISK",
        method_binding_hash="method",
        parameter_domain_hash="domain",
        desk_program_hash="desk",
        program_hash="program",
        resolved_sessions=(),
    ),
    envelope=SimpleNamespace(
        universe_handle="nasdaq-100",
        data_snapshot_handle="snapshot",
        determinism=SimpleNamespace(seed=0),
        sessions=SimpleNamespace(
            start=date(2016, 1, 4),
            end=date(2025, 12, 19),
            as_of=SimpleNamespace(
                selection_cutoff_us=ENTRY.window["cutoff_us"], model_dump=lambda mode: {}
            ),
        ),
    ),
)
"""What a study's writer reads of a sealed run."""


def _open(root):
    return HostLog.open(root)


@pytest.fixture
def root(tmp_path):
    """A data root whose log holds two workspaces."""
    create_data_root(tmp_path / "data")
    with _open(tmp_path / "data") as log:
        for workspace in ("w1", "w2"):
            log.record("workspace.created", ("workspace", workspace), {"name": workspace})
    return tmp_path / "data"


@pytest.fixture
def log(root):
    """That log, open as its Host holds it."""
    with _open(root) as opened:
        yield opened


def _begun(log, entry, workspace="w1"):
    """`entry` entered in `workspace` and started: its trial."""
    trial = tries.enter(log, workspace, entry, actor=AGENT).trial_id
    tries.start(
        log, workspace, trial, entry.file, judge=entry.judge, costs=entry.costs, actor=AGENT
    )
    return trial


def _over(first: str, last: str = "2025-12-19") -> tries.FileEntry:
    return replace(ENTRY, window={**ENTRY.window, "valid_from": first, "valid_to": last})


@pytest.mark.proves("data_layer.a_file_is_entered_whole_before_it_runs")
def test_an_entry_is_whole_and_on_disk_when_it_is_answered(root, log, monkeypatch):
    """Another reader of the file sees all of the entry at once, and it was synced to the disk
    once, so neither a kill nor a power cut after the answer loses it."""
    parent = _begun(log, OTHER)
    synced: list[int] = []
    monkeypatch.setattr(os, "fsync", synced.append)  # SQLite's own syncs are not Python's
    answers = (BriefAnswer(parent, True, "它在下跌时稳得住"),) * 3
    made = tries.enter(
        log, "w1", replace(ENTRY, parent=parent, answers=answers, model="opus"), actor=AGENT
    )
    with closing(sqlite3.connect(root / "machine" / "log.sqlite")) as reader:
        row = reader.execute(
            "SELECT t.state, t.model, t.context, x.text, r.params, s.valid_to, l.name,"
            " p.confidence, p.horizon_us, p.target FROM trial t"
            " JOIN hypothesis h ON h.hypothesis_id = t.hypothesis_id"
            " JOIN event_text x ON x.seq = h.stated_seq"
            " JOIN recipe r ON r.recipe_key = t.recipe_key"
            " JOIN selection s ON s.selection_id = t.selection_id"
            " JOIN definition_lineage l ON l.definition_id = s.universe_id"
            " JOIN prediction p ON p.trial_id = t.trial_id WHERE t.trial_id = ?",
            (made.trial_id,),
        ).fetchone()
    assert (made.state, len(synced)) == ("registered", 1)
    assert row[:2] == ("registered", "opus")
    assert json.loads(row[2]) == {
        "label": "momentum",
        "parent": parent,
        "answers": [{"trial": parent, "used": True, "why": "它在下跌时稳得住"}] * 3,
    }
    assert row[3] == ENTRY.idea
    assert json.loads(row[4]) == {
        "file": ENTRY.file,
        "judge": 1,
        "costs": {"bps_per_side": 5},
        "universe": log.lineage("universe", "nasdaq-100"),
    }
    assert row[5:9] == ("2025-12-19", "nasdaq-100", 0.3, ENTRY.closes_us)
    assert json.loads(row[9]) == {"kind": "strategy_file", "true_when": "lead_above_zero"}

    def lost(_handle):
        raise OSError("the disk is gone")

    # A sync that fails is refused; the try stands in the log, and no retry is answered before it
    # is synced: neither the same entry again nor its start.
    again = replace(ENTRY, file="blake3:retried", chance=0.9)
    with monkeypatch.context() as failing:
        failing.setattr(os, "fsync", lost)
        for _asked in range(2):
            with pytest.raises(OSError, match="the disk is gone"):
                tries.enter(log, "w1", again, actor=AGENT)
    stood = tries.enter(log, "w1", replace(again, chance=0.1), actor=AGENT)
    with monkeypatch.context() as failing:
        failing.setattr(os, "fsync", lost)
        with pytest.raises(OSError, match="the disk is gone"):
            tries.start(log, "w1", stood.trial_id, again.file, **JUDGED, actor=AGENT)
    kept = "SELECT confidence FROM prediction WHERE trial_id = ?"
    assert (len(synced), log.read(kept, (stood.trial_id,))[0][0]) == (2, 0.9)

    # The end of an open unit commits what was written inside it and may still roll it back, so
    # neither an entry, new or standing, nor a start is answered there.
    asked = (
        lambda: tries.enter(log, "w1", ENTRY, actor=AGENT),
        lambda: tries.enter(log, "w1", again, actor=AGENT),
        lambda: tries.start(log, "w1", stood.trial_id, again.file, **JUDGED, actor=AGENT),
    )
    events = log.read("SELECT count(*) FROM event")[0][0]
    with log.unit():
        for ask in asked:
            with pytest.raises(DataError) as refused:
                ask()
            assert refused.value.failure.code == "data_layer.log_unit_open"
    assert log.read("SELECT count(*) FROM event")[0][0] == events


@pytest.mark.proves("data_layer.a_file_is_entered_whole_before_it_runs")
@pytest.mark.parametrize(
    ("unwritten", "changed", "fault"),
    [
        pytest.param("prediction.registered", {}, "the disk is full", id="last-part-unwritten"),
        pytest.param(None, {"parent": "t"}, "parent: a try of this store", id="unknown-parent"),
        pytest.param(
            None,
            {"answers": (BriefAnswer("t", False, "far"),)},
            "answers: a try of this store",
            id="unknown-answer",
        ),
        pytest.param(
            None,
            {"answers": (BriefAnswer("t", False, "a" + "\x01" * 119),) * 3},
            "answers: .* 2048 bytes written",
            id="past-the-bytes-the-log-holds",
        ),
        pytest.param(
            None,
            {"goal": "g1", "change": "holds 20 names, was 35"},
            r"'holds 20 names, was 35' is already the change of 'reversal' \(\S{36}\)",
            id="another-versions-change",
        ),
    ],
)
def test_an_entry_refused_at_any_part_leaves_nothing(log, monkeypatch, unwritten, changed, fault):
    """The entry is one transaction: a part refused, the last one included, leaves no other. A
    research's versions each say their own change; the same file goes on under the words it has."""
    log.record("goal.set", ("goal", "g1"), {"title": "One question"}, workspace="w1")
    version = replace(OTHER, goal="g1", change="holds 20 names, was 35")
    stood = [tries.enter(log, "w1", version, actor=AGENT).trial_id for _asked in range(2)]
    assert stood[0] == stood[1]
    before, append = log.read("SELECT count(*) FROM event")[0][0], log.append

    def refusing(row, *args, **more):  # every part of an entry is appended here
        if row["type"] == unwritten:
            raise OSError("the disk is full")
        return append(row, *args, **more)

    monkeypatch.setattr(log, "append", refusing)
    with pytest.raises((OSError, DataError), match=fault):
        tries.enter(log, "w1", replace(ENTRY, **changed), actor=AGENT)
    assert log.read("SELECT count(*) FROM event")[0][0] == before


@pytest.mark.proves("data_layer.a_file_is_entered_whole_before_it_runs")
def test_an_entrys_event_has_its_own_version_beside_a_studys(tmp_path, monkeypatch):
    """An entry's fields come under a version of their own, written by its name: a study's own
    writer, which names none, keeps writing the first one, and a replay rebuilds both."""
    monkeypatch.setenv(history.DATA_ROOT_ENV, str(tmp_path / "host"))
    history.open_history("w1", "files", tmp_path)
    try:
        log, held = tries.ledger()
        parent = _begun(log, OTHER, held)
        study = trial_history.started(STUDY)
        trial = _begun(log, replace(ENTRY, parent=parent), held)
    finally:
        history.close_history()
    versions = "SELECT subject_id, type_version FROM event WHERE type = 'trial.registered'"
    rows = "SELECT * FROM trial ORDER BY trial_id"
    with (
        closing(sqlite3.connect(tmp_path / "host/machine/log.sqlite")) as source,
        closing(replay(source, tmp_path / "replayed.sqlite")) as again,
    ):
        written = {(parent, 2), (study.trial_id, 1), (trial, 2)}
        assert set(source.execute(versions)) == written
        assert verify_whole(again)
        assert [tuple(row) for row in again.execute(rows)] == source.execute(rows).fetchall()


@pytest.mark.proves("data_layer.the_same_file_is_one_try")
@pytest.mark.parametrize(
    "days", [("2016-01-04",) * 4, ("2016-01-04", "2018-01-02") * 2], ids=["one-day", "two-days"]
)
def test_two_agents_at_once_make_one_try(log, days):
    """The look-up and the entry are one step, so agents that ask together get one trial, though
    earlier years come in between them: an open try goes on from the day it was entered with."""
    together = Barrier(4)

    def ask(first):
        together.wait(timeout=10)
        return tries.enter(log, "w1", _over(first), actor=AGENT).trial_id

    with ThreadPoolExecutor(4) as agents:
        assert len(set(agents.map(ask, days))) == 1
    assert log.read("SELECT count(*) FROM trial")[0][0] == 1


KILLED = """
import json, os, sys
from pathlib import Path
from alphalattice.foundation.data_layer import history_file_tries as tries
from alphalattice.foundation.data_layer.log import HostLog
log, actor = HostLog.open(Path(sys.argv[1]), batch=1000, seconds=60), ("agent", "claude")
entry = tries.FileEntry(**json.loads(sys.argv[2]))
trial = tries.enter(log, "w1", entry, actor=actor).trial_id
if sys.argv[3] == "running":
    judged = {"judge": entry.judge, "costs": entry.costs}
    tries.start(log, "w1", trial, entry.file, **judged, actor=actor)
print(trial, flush=True)
os._exit(9)
"""


def _started_by_an_older_writer(log, trial):
    """Begun before a bar counted a file once from each first day."""
    begun = {"phase": "started", "span": secrets.token_hex(8), "workspace": "w1", "actor": AGENT}
    log.record("trial", ("trial", trial), None, **begun)
    return trial


def _as_an_older_writer(log, monkeypatch):
    """`ENTRY` judged by a writer that kept no first day: its trial."""
    select = tries.select_in

    def unsaid(held, con, window, **more):
        named = {name: said for name, said in window.items() if name != "valid_from"}
        return select(held, con, named, **more)

    with monkeypatch.context() as older:
        older.setattr(tries, "select_in", unsaid)
        trial = tries.enter(log, "w1", ENTRY, actor=AGENT).trial_id
    return _started_by_an_older_writer(log, trial)


@pytest.mark.proves(
    "data_layer.the_same_file_is_one_try", "data_layer.a_verdict_stands_for_its_own_first_day"
)
@pytest.mark.parametrize("ended", [True, False], ids=["judged", "still-open"])
@pytest.mark.parametrize(
    ("before", "made"),
    [
        pytest.param(replace(ENTRY, model="opus"), 1, id="another-model"),
        pytest.param(_over("2018-01-02"), 2, id="earlier-years-came-in"),
        pytest.param(None, 2, id="a-first-day-nobody-wrote"),
    ],
)
def test_only_another_first_day_makes_a_judged_file_another_try(
    log, monkeypatch, before, made, ended
):
    """Which model wrote it is kept as it was first entered. A verdict answers for its own days, and
    is never given back for a first day it does not name; a try still open goes on whatever day is
    asked for."""
    older = before is None
    first = _as_an_older_writer(log, monkeypatch) if older else _begun(log, before)
    if not ended:
        asked = tries.enter(log, "w1", replace(ENTRY, model="sonnet"), actor=AGENT)
        assert asked[:2] == (first, "running") and tries.counted(log).files == 1
        return
    tries.complete(log, "w1", first, actor=AGENT)

    asked = tries.enter(log, "w1", replace(ENTRY, model="sonnet"), actor=AGENT)
    if asked.state == "registered":
        tries.start(log, "w1", asked.trial_id, ENTRY.file, **JUDGED, actor=AGENT)
        tries.complete(log, "w1", asked.trial_id, actor=AGENT)

    assert len({first, asked.trial_id}) == tries.counted(log).files == made
    assert older or tries.enter(log, "w1", before, actor=AGENT)[:2] == (first, "completed")
    kept = [tuple(row) for row in log.read("SELECT model FROM trial ORDER BY registered_seq")]
    assert kept == [("opus",)] if made == 1 else kept == [(None,), ("sonnet",)]
    renews = "SELECT json_extract(context, '$.renews') FROM trial WHERE trial_id = ?"
    assert log.read(renews, (asked.trial_id,))[0][0] is None, "it takes the place of no other"


@pytest.mark.proves("data_layer.a_stopped_try_goes_on")
@pytest.mark.parametrize(
    "state", ["registered", "running"], ids=["killed-before-its-start", "killed-in-its-run"]
)
def test_a_try_goes_on_after_its_process_was_killed(root, state):
    """A process killed once it entered a file, or once it started it, leaves one try: the next
    Host goes on with it under one start and what was expected first, and once judged the same
    file is answered with it. Only a process that ends without closing its log shows this."""
    child = spawn.run(
        [sys.executable, "-c", KILLED, str(root), json.dumps(asdict(ENTRY)), state],
        env=os.environ | {"PYTHONPATH": str(Path(tries.__file__).parents[3])},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),  # no window on Windows
    )
    assert child.returncode == 9, child.stderr
    trial = child.stdout.strip()
    with _open(root) as log:
        again = replace(ENTRY, chance=0.9)
        assert tries.enter(log, "w1", again, actor=AGENT)[:2] == (trial, state)
        running = tries.start(log, "w1", trial, ENTRY.file, **JUDGED, actor=AGENT)
        assert (running.trial_id, running.file) == (trial, ENTRY.file)
        assert [day.isoformat() for day in (running.first, running.last)] == [
            ENTRY.window["valid_from"],
            ENTRY.window["valid_to"],
        ]
        assert running.universe == ENTRY.window["universe"]
        bound = "SELECT recipe_key, selection_id FROM trial WHERE trial_id = ?"
        assert tuple(log.read(bound, (trial,))[0]) == (running.recipe_key, running.selection_id)
        tries.complete(log, "w1", trial, actor=AGENT)
        assert tries.enter(log, "w1", again, actor=AGENT)[:2] == (trial, "completed")
        phases = "SELECT phase FROM event WHERE type = 'trial' AND subject_id = ? ORDER BY seq"
        assert [row[0] for row in log.read(phases, (trial,))] == ["started", "completed"]
        assert [row[0] for row in log.read("SELECT confidence FROM prediction")] == [0.3]


@pytest.mark.proves("data_layer.tried_files_are_counted_once")
def test_only_a_new_file_or_list_adds_to_the_count(root, log):
    """A failed file counts; a renewal, a new judge, another workspace, a run begun again after
    the person stopped one and an entry never started add nothing."""
    assert tries.counted(log) == (0, None, None)
    first = _begun(log, ENTRY)
    tries.complete(log, "w1", first, actor=AGENT)
    for again, workspace in (
        (replace(ENTRY, judge=2), "w1"),
        (replace(ENTRY, window={**ENTRY.window, "valid_to": "2026-01-20"}), "w1"),
        (ENTRY, "w2"),
        (ENTRY, "w2"),
    ):
        trial = _begun(log, again, workspace)
        tries.cancel(log, workspace, trial, person="me")
    failed = _begun(log, OTHER)
    tries.fail(log, "w1", failed, FileFault.REFUSED_ANSWER, actor=AGENT)
    _begun(log, replace(ENTRY, window={**ENTRY.window, "universe": "dow-30"}))
    tries.enter(log, "w1", replace(ENTRY, file="blake3:waiting"), actor=AGENT)
    recipes = "SELECT count(DISTINCT recipe_key) FROM trial WHERE state <> 'registered'"
    assert log.read(recipes)[0][0] == 4  # the file, its second judge, its second list, the other
    ends = "SELECT state, count(*) FROM trial GROUP BY state ORDER BY state"
    assert [tuple(row) for row in log.read(ends)] == [
        ("cancelled", 4),
        ("completed", 1),
        ("failed", 1),
        ("registered", 1),
        ("running", 1),
    ]
    starts = "SELECT recorded_us FROM event WHERE type = 'trial' AND phase = 'started' ORDER BY seq"
    started = [row[0] for row in log.read(starts)]
    assert tries.counted(log) == (3, started[0], started[-1])
    assert [tries.counted(log, trial).files for trial in (first, failed)] == [1, 2]

    def rows(version: bytes) -> dict[str, tries.TableRead]:
        body = root.parent / version.decode()
        body.write_bytes(version)
        digest = blake3_digest(version)
        inputs.keep_file(root, log, tables.TABLE, body, digest)
        return {"Ranks": tries.TableRead(digest, inputs.kept_file(log.read, tables.TABLE, digest))}

    log.record("goal.set", ("goal", "g1"), {"title": "Try different ranks."}, workspace="w1")
    one = replace(ENTRY, goal="g1", search=tries.SearchEntry(1, None), tables=rows(b"A"))
    same = _begun(log, one)
    tries.complete(log, "w1", same, actor=AGENT)
    assert tries.enter(log, "w1", one, actor=AGENT).trial_id == same
    assert tries.counted(log).files == 4

    changed = replace(one, tables=rows(b"B"))
    with pytest.raises(DataError, match="exceeds the declared limit"):
        tries.enter(log, "w1", changed, actor=AGENT)
    changed = replace(changed, search=tries.SearchEntry(1, "Try the new ranks."))
    extra = _begun(log, changed)
    assert extra != same
    assert tries.counted(log).files == 5

    assert tries.versions_shown(log, "g1") == {same}, "the second is running, and shows nothing"
    again = _begun(log, replace(one, judge=2))  # the same version once more, by a later judge
    tries.complete(log, "w1", again, actor=AGENT)
    tries.fail(log, "w1", extra, FileFault.REFUSED_ANSWER, actor=AGENT)
    tries.enter(log, "w1", replace(changed, file="blake3:refused"), actor=AGENT)  # never started
    assert tries.versions_shown(log, "g1") == {same}, "and a later judge makes no other version"
    assert tries.versions_shown(log, "g1", known_us=0) == frozenset()
    assert all(tries.is_version_of(log, "g1", one) for one in (same, extra))
    assert not tries.is_version_of(log, "another", same)

    tried = tries.counted(log).files
    looked = _begun(log, _over("2018-01-02"))
    tries.complete(log, "w1", looked, actor=AGENT)
    assert tries.counted(log).files == tried + 1, "another first day is another look"
    _begun(log, _over("2018-01-02", "2026-01-20"))
    assert tries.counted(log).files == tried + 1, "a month later it is the same one"

    older, other = [], replace(ENTRY, file="blake3:older")
    for days in (_over("2018-01-02"), _over("2016-01-04", "2026-01-20")):
        entry = replace(other, window=days.window)
        trial = tries.enter(log, "w1", entry, actor=AGENT).trial_id
        older.append(_started_by_an_older_writer(log, trial))
        tries.complete(log, "w1", trial, actor=AGENT)
    kept = [tries.counted(log, trial).files for trial in older]
    assert kept == [tried + 2] * 2, "two first days were one file when those verdicts were given"
    for first, more in (("2018-01-02", 0), ("2016-01-04", 1), ("2014-01-02", 2)):
        entry = replace(other, window=_over(first, "2026-04-20").window)
        tries.complete(log, "w1", _begun(log, entry), actor=AGENT)
        assert tries.counted(log).files == tried + 2 + more, "from here on each day is one"
    assert [tries.counted(log, trial).files for trial in older] == kept
