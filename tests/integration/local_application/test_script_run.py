"""A script of an agent's own over a real Host: a child of its command, one step of the work.

integration: the command, the script and what it starts are processes of their own, and the Host
that answers them, with its log, is the product's. A test reads back its own session's runs."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from alphalattice.capabilities.domain_contracts import spawn, waits
from alphalattice.control.product_host.composition.local_web_session import LocalPortfolioWebSession
from alphalattice.foundation.data_layer import history, scripts
from tests.portfolio_strategy_lab.cli_support import SCRIPT, cli_environment

TEST_SOURCE = "src/alphalattice/interface/local_application/script_run.py"
KEY = "sk-ant-" + "api03-" + "Ab3dE5fG7h" * 4


def typed(live: LocalPortfolioWebSession, *arguments: object) -> list[str]:
    """A command as an agent types it."""
    command = [sys.executable, SCRIPT, "--workspace", live.workspace, *arguments]
    return [str(one) for one in command]


def of(session: str) -> dict[str, str]:
    """The environment of an agent's session."""
    return cli_environment() | {"CLAUDE_CODE_SESSION_ID": session}


def told(live: LocalPortfolioWebSession, session: str, *arguments: object) -> Any:
    """What a typed command of a session came to."""
    return spawn.run(
        typed(live, *arguments),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=90,
        env=of(session),
    )


def ran(session: str) -> list[dict[str, Any]]:
    """What the Host kept of the scripts a session ran."""
    opened = history.opened_log()
    assert opened is not None
    log, workspace = opened
    begun = log.read(
        "SELECT b.subject_id FROM event b JOIN event c ON c.span_id = b.subject_id AND"
        " c.phase = 'started' WHERE b.type = 'script.begun'"
        " AND json_extract(c.attrs, '$.\"gen_ai.conversation.id\"') = ?",
        (session,),
    )
    return scripts.runs(log, history.data_root(), workspace, [run for (run,) in begun], code=True)


WHOLE = """
import sys

import numpy as np

from alphalattice import script

try:
    script.analyze_look("NOWHERE")
except script.Refused as refused:
    print(refused.code, "|", refused.next_step)
days = "DATE '2024-01-01' + range::INTEGER AS day"
long = f"SELECT {days}, range AS x, 2 * range + 1 AS y FROM range(1500)"
table = script.data_take(long)
slope = round(np.polyfit(table["x"], table["y"], 1)[0], 6)
kept = script.data_ask(
    "SELECT DATE '2025-01-02' AS day, '2025-02-30' AS label, count(*) AS n FROM experience"
)
same = script.data_ask(long).equals(table)
print(table["day"].dtype.kind, len(table), same, slope, kept["day"].dtype.kind, kept["label"][0])
print(sys.argv[1:], "KEY", file=sys.stderr)
"""
SPREAD = """
import multiprocessing
from concurrent.futures import ThreadPoolExecutor

from alphalattice import script


def rows(name):
    return len(script.data_ask(f"SELECT '{name}' AS symbol, range AS n FROM range({len(name)})"))


if __name__ == "__main__":
    with ThreadPoolExecutor(2) as pool, multiprocessing.get_context("spawn").Pool(1) as child:
        print([*pool.map(rows, ["A", "BB"]), *child.map(rows, ["CCC"])])
    prnt(1)
"""


@pytest.mark.proves("local_application.a_script_runs_as_one_step_of_the_work")
def test_a_scripts_calls_are_steps_under_its_own(
    live: LocalPortfolioWebSession, tmp_path: Path
) -> None:
    """Its answers come as dicts and tables, a refused name is one it can go on from, what it
    prints comes through as it was printed, and a key in it is kept nowhere."""
    session, file = str(uuid4()), tmp_path / "我的 脚本" / "whole.py"
    file.parent.mkdir()
    file.write_text(WHOLE.replace("KEY", KEY), "utf-8")
    output = live.session.workspace / "output"
    taken = {one for one in output.rglob("*") if one.is_file()}

    done = told(live, session, "script", "run", file, "--first", "two words")

    assert done.returncode == 0, done.stderr
    refused, last = done.stdout.splitlines()
    assert refused == "analysis.name_unknown | ASK_AGAIN_WITH_A_NEAREST_NAME"
    assert last == "M 1500 True 2.0 M 2025-02-30"
    printed, answer = done.stderr.splitlines()
    assert printed == f"['--first', 'two words'] {KEY}"
    assert json.loads(answer)["data"] == {"file": str(file), "exit_code": 0}
    (run,) = ran(session)
    assert (run["name"], run["exit_code"], run["calls"]) == ("whole.py", 0, 4)
    assert last in run["printed"] and "[redacted]" in run["printed"]
    assert "analyze_look" in run["code"] and KEY not in run["code"] + run["printed"]
    assert {one for one in output.rglob("*") if one.is_file()} == taken


@pytest.mark.proves("local_application.a_script_runs_as_one_step_of_the_work")
def test_a_file_that_fails_says_where_and_is_kept_with_what_its_threads_and_children_called(
    live: LocalPortfolioWebSession, tmp_path: Path
) -> None:
    """The command ends as a refused one does; a file that is not there runs nothing."""
    session, file = str(uuid4()), tmp_path / "typo.py"
    file.write_text(SPREAD, "utf-8")

    failed = told(live, session, "script", "run", file)
    absent = told(live, session, "script", "run", tmp_path / "none.py")

    assert (failed.returncode, failed.stdout) == (2, "[1, 2, 3]\n"), failed.stderr
    assert "NameError" in failed.stderr and '"script.failed"' in failed.stderr
    assert absent.returncode == 2 and "script.file_unreadable" in absent.stdout
    (run,) = ran(session)
    assert (run["exit_code"], run["calls"]) == (1, 3) and "NameError" in run["printed"]


@pytest.mark.proves("local_application.a_script_runs_as_one_step_of_the_work")
def test_a_stopped_command_takes_its_script_with_it(
    live: LocalPortfolioWebSession, tmp_path: Path
) -> None:
    """What it had started ends too, and its run stands as one that has no end."""
    session, file, alive = str(uuid4()), tmp_path / "long.py", tmp_path / "alive"
    beats = (
        f"import time\nwhile True:\n    open({str(alive)!r}, 'ab').write(b'.')\n"
        "    time.sleep(0.05)\n"
    )
    file.write_text(
        f"import subprocess, sys\nsubprocess.run([sys.executable, '-c', {beats!r}])\n", "utf-8"
    )

    def still(_: object) -> bool:
        size = alive.stat().st_size
        waits.pause(0.5)
        return alive.stat().st_size == size

    with spawn.InteractiveSession(timeout=90, stop_scope="tree") as command:
        shell = command.start(typed(live, "script", "run", file), env=of(session))
        waits.wait_until(lambda _: alive.exists(), timeout=60, what="the script's own child")
        shell.terminate()
        shell.wait()
        waits.wait_until(still, timeout=30, what="the end of all the script had started")

    (run,) = ran(session)
    assert (run["name"], run["exit_code"], run["printed"]) == ("long.py", None, None)
