"""The scripts an agent ran, on a real log and data root: kept, settled and let go."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest

from alphalattice.capabilities.domain_contracts import telemetry_names as telemetry
from alphalattice.foundation.data_layer import governance, history_file_tries, scripts
from alphalattice.foundation.data_layer.log import HostLog, define_in
from alphalattice.foundation.data_layer.root import create_data_root
from tests._support.history_fixtures import FILE_ENTRY, open_store_fixture

TEST_SOURCE = "src/alphalattice/foundation/data_layer/scripts.py"
SESSION = "claude-code:s1"
KEY = "sk-ant-" + "api03-" + "Ab3dE5fG7h" * 4


@pytest.fixture
def opened(tmp_path):
    """A log over a new data root, with two workspaces in it."""
    root = tmp_path / "data"
    create_data_root(root)
    with HostLog.open(root) as log:
        for one in ("w1", "w2"):
            log.record("workspace.created", ("workspace", one), {"name": one}, workspace=one)
        spec = {"work": False, "subject": "cli", "required": [], "text": "none", "durable": False}
        with log.unit() as con:
            define_in(
                log, con, "event_type", telemetry.SPAN_CLI_CALL, "A call.", spec, workspace=None
            )
        yield log, root


def _run(opened: Any, run: str, *calls: str, by: str = "g1", goal: str | None = None) -> None:
    """A run begun by a goal or a session, and its calls, each naming the goal it was made for."""
    trace = f"{run:0<32}"
    text = {"name": f"{run}.py", "text": f"print({run!r})"}
    scripts.begin(*opened, "w1", run, trace=trace, by=by, held=by == "g1", **text)
    named = {} if goal is None else {telemetry.GOAL_ID: goal}
    for command in calls:
        attrs = {telemetry.COMMAND: command} | named
        more = {"phase": "started", "trace": trace, "parent_span": run, "workspace": "w1"}
        opened[0].record(telemetry.SPAN_CLI_CALL, ("cli", None), attrs, **more)


def _said(log: HostLog, goal: str, session: str = SESSION) -> None:
    """The agent said how many versions its scripts compared, with a file it entered."""
    entry = replace(FILE_ENTRY, file=f"blake3:{goal}", scripts=(goal, session, 0))
    history_file_tries.enter(log, "w1", entry, actor=("agent", "claude"))


@pytest.mark.proves("data_layer.a_script_is_kept_with_its_print_and_settled_once")
def test_a_run_is_kept_as_long_as_its_goal_and_no_key_with_it(opened, monkeypatch):
    """One run for no goal is let go in its time with its record left; one that was stopped has no
    end; and a run that never began here has none either."""
    log, root = opened
    _run(opened, "a", "data ask", "analyze look")
    assert scripts.end(log, root, "w1", "a", held=True, code=0, printed=f"key {KEY}")
    _run(opened, "b", by=SESSION)
    assert scripts.end(log, root, "w1", "b", held=False, code=1, printed="b printed")
    _run(opened, "opens", by=SESSION)
    assert scripts.end(log, root, "w1", "opens", held=True, code=0, printed="its look opened one")
    _run(opened, "c")
    assert not scripts.end(log, root, "w1", "never", held=True, code=0, printed="")

    monkeypatch.setattr(governance, "UNHELD", timedelta(0))
    assert len(open_store_fixture(root, log).collect_unheld()) == 2
    first, second, third = scripts.runs(log, root, "w1", ["c", "b", "a"], code=True)
    (opens,) = scripts.runs(log, root, "w1", ["opens"], code=True)

    assert (opens["code"], opens["printed"]) == ("print('opens')", "its look opened one")
    assert (first["code"], first["printed"]) == ("print('a')", "key [redacted]")
    assert (first["exit_code"], first["calls"], first["name"]) == (0, 2, "a.py")
    assert (second["code"], second["printed"], second["exit_code"]) == (None, None, 1)
    assert (third["code"], third["exit_code"], third["ended_us"]) == ("print('c')", None, None)
    (page,) = scripts.runs(log, root, "w1", ["a"], code=False)
    assert "code" not in page and page["printed"] == "key [redacted]"
    assert scripts.runs(log, root, "w2", ["a", "b", "c"], code=True) == []


@pytest.mark.proves("data_layer.a_script_is_kept_with_its_print_and_settled_once")
@pytest.mark.parametrize(
    ("command", "reads"),
    [("data ask", True), ("data take", True), ("analyze table", True), ("record show", False)],
)
def test_prices_a_script_read_are_owed_a_number_until_one_is_said(opened, command, reads):
    """In the goal its calls were made for, else in its session, whatever another workspace, goal
    or session did or said; and again after the next script. Each number said is counted once."""
    log, _ = opened
    owed = lambda goal=None, session=SESSION: scripts.unsaid(log.read, "w1", goal, session)
    _run(opened, "early", command, by=SESSION)
    assert (owed(), owed("g1"), owed("g1", "codex:s2")) == (reads, reads, False)

    _run(opened, "opens", command, by=SESSION, goal="g1")
    assert owed("g1", "codex:s2") is reads
    _said(log, "g1")
    assert not owed() and not owed("g1") and not owed("g1", "codex:s2")

    _run(opened, "late", command)
    _said(log, "g2")
    assert (owed("g1"), owed("g2")) == (reads, False)
    assert not scripts.unsaid(log.read, "w2", "g1", SESSION)

    # said with a file judged before, by its idea or its name alone: the file is counted already,
    # the versions are not, and the same command given again adds none
    agent = {"actor": ("agent", "claude")}
    trial = history_file_tries.enter(log, "w1", FILE_ENTRY, **agent).trial_id
    judged = {"file": FILE_ENTRY.file, "judge": FILE_ENTRY.judge, "costs": FILE_ENTRY.costs}
    history_file_tries.start(log, "w1", trial, **judged, **agent)
    before = history_file_tries.counted(log).files
    for _ in range(2):
        entry = replace(FILE_ENTRY, scripts=("g1", SESSION, 40))
        assert history_file_tries.enter(log, "w1", entry, **agent).trial_id == trial
    assert not owed("g1") and history_file_tries.counted(log).files - before == 40 * reads
    _run(opened, "last", command)
    history_file_tries.join(log, "w1", trial, None, compared=("g1", SESSION, 2), **agent)
    assert not owed("g1") and history_file_tries.counted(log).files - before == 42 * reads
    assert history_file_tries.said_in_scripts(log, trial) == (42 if reads else None)
