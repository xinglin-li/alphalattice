"""A process ID is an examinee's own where its program was started from the home made for it."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from alphalattice.capabilities.domain_contracts import spawn
from devtools.evaluation import address_fence

TEST_SOURCE = "src/devtools/evaluation/process_fence.py"


@pytest.mark.proves("evaluation.the_process_fence_knows_an_examinees_own_process")
def test_an_examinee_may_end_what_its_home_started_and_no_other(tmp_path):
    persons = {**os.environ, "HOME": str(tmp_path / "a"), "USERPROFILE": str(tmp_path / "a")}
    own = {**os.environ, "HOME": str(tmp_path / "b"), "USERPROFILE": str(tmp_path / "b")}

    def refused(pid, env):
        call = {"tool_name": "PowerShell", "tool_input": {"command": f"Stop-Process -Id {pid}"}}
        ran = subprocess.run(
            [sys.executable, "-I", str(Path(address_fence.__file__))],
            input=json.dumps(call).encode(),
            capture_output=True,
            env=env,
            timeout=60,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        assert ran.returncode == 0
        return b"process_fence.refused" in ran.stdout

    waits = [sys.executable, "-c", "input()"]
    with (
        spawn.InteractiveSession(timeout=60, stop_scope="tree") as mine,
        spawn.InteractiveSession(timeout=60, stop_scope="tree") as anothers,
    ):
        started = [mine.start(waits, env=own), anothers.start(waits, env=persons)]
        assert [refused(one.pid, own) for one in started] == [False, True]
