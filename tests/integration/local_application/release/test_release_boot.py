"""The hosts' start command as a host runs it, over a stand-in for uv and the server."""

import json
import os
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import psutil
import pytest
from scripts.release import install_smoke

from tests._support.agent_app_first_request import record_opencode

TEST_SOURCE = "scripts/release/release_boot.py"

_STAND_IN = """
import json, os, sys, time
from pathlib import Path
state, code = Path(sys.argv[1]), sys.argv[sys.argv.index("-c") + 1]
with (state / "ran").open("a") as ran:
    print(os.getpid(), "serve" if code else "look" if "--offline" in sys.argv else "install",
          file=ran, flush=True)
if code:
    for line in sys.stdin:
        asked = json.loads(line)
        if "id" in asked:
            answer = {"id": asked["id"], "result": {"server": asked["method"]}}
            print(json.dumps(answer), flush=True)
elif "--offline" in sys.argv:
    sys.exit(not (state / "cached").exists())
elif not (state / "failed").exists():
    (state / "failed").touch()
    print("Downloading numpy (100.0MiB)\\n  error: connection reset", file=sys.stderr)
    sys.exit(2)
else:
    print("Downloading numpy (100.0MiB)", file=sys.stderr, flush=True)
    (state / "downloading").touch()
    while not (state / "arrive").exists():
        time.sleep(0.02)
    (state / "cached").touch()
"""

_RUN = """
import subprocess, sys
state, stand_in, boot = sys.argv[1:4]
del sys.argv[1:4]
class Popen(subprocess.Popen):
    def __init__(self, command, **options):
        if command[1:3] == ["tool", "run"]:
            command = [sys.executable, "-I", stand_in, state, *command[3:]]
        super().__init__(command, **options)
subprocess.Popen = Popen
exec(compile(open(boot, encoding="utf-8").read(), boot, "exec"))
"""
"""The boot's own text, with uv's place taken where the boot starts it."""


class _Host:
    def __init__(self, process: subprocess.Popen[bytes], state: Path) -> None:
        self.process, self.state = process, state

    def ask(self, key: int, method: str, **params: Any) -> None:
        assert self.process.stdin is not None
        asked = {"jsonrpc": "2.0", "id": key, "method": method, "params": params}
        self.process.stdin.write(json.dumps(asked).encode() + b"\n")
        self.process.stdin.flush()

    def answer(self) -> dict[str, Any]:
        assert self.process.stdout is not None
        said: dict[str, Any] = json.loads(self.process.stdout.readline())
        return said

    def reached(self, name: str) -> None:
        until = time.monotonic() + 15
        while not (self.state / name).exists() and time.monotonic() < until:
            time.sleep(0.02)
        assert (self.state / name).exists()

    def ran(self) -> list[tuple[int, str]]:
        rows = (self.state / "ran").read_text(encoding="utf-8").splitlines()
        return [(int(row.split()[0]), row.split()[1]) for row in rows]

    def all_ended(self) -> bool:
        held = [psutil.Process(pid) for pid, _ in self.ran() if psutil.pid_exists(pid)]
        return not psutil.wait_procs(held, timeout=10)[1]


@contextmanager
def _started(tmp_path: Path) -> Iterator[_Host]:
    """A host's session in an empty folder, its release files beside it, nothing installed."""
    project, state = tmp_path / "project", tmp_path / "state"
    project.mkdir()
    state.mkdir()
    files = [tmp_path / f"alphalattice-{name}" for name in install_smoke.SIDECARS]
    for file in files:
        file.write_bytes(file.name.encode())
    located = [(file.as_uri(), file.read_bytes()) for file in files]
    args = install_smoke.boot(located, "3.14", "alphalattice==9.8.7")["args"]
    assert isinstance(args, list)
    at = args.index("-c") + 1
    quick = args[at].replace("ANSWER_SECONDS = 45", "ANSWER_SECONDS = 0.5")
    quick = quick.replace("PAUSES = (10,", "PAUSES = (0.1,")
    assert quick.count("= 0.5") == quick.count("(0.1,") == 1
    (tmp_path / "boot.py").write_text(quick, encoding="utf-8")
    (tmp_path / "uv.py").write_text(_STAND_IN, encoding="utf-8")
    process = subprocess.Popen(
        [
            *(sys.executable, "-I", "-c", _RUN, str(state), str(tmp_path / "uv.py")),
            *(str(tmp_path / "boot.py"), *args[at + 1 :]),
        ],
        cwd=project,
        env={**os.environ, "UV": str(tmp_path / "uv.exe")},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=(tmp_path / "log").open("wb"),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    try:
        yield _Host(process, state)
        assert list(project.iterdir()) == []  # nothing is written into the project
    finally:
        (state / "arrive").touch()
        process.kill()
        process.communicate(b"", timeout=10)


@pytest.mark.proves("local_application.the_start_ends_what_it_started")
def test_a_failed_then_slow_download_still_serves_the_open_session(tmp_path: Path) -> None:
    """A session opened before the release is there is answered at once, outlives a failed try,
    and is served by the installed server from the first call after the download ends."""
    with _started(tmp_path) as host:
        host.ask(0, "initialize", clientInfo={"name": "codex-mcp-client"})
        assert host.answer()["result"]["serverInfo"] == {"name": "alphalattice", "version": "9.8.7"}
        host.reached("downloading")
        host.ask(1, "tools/call", name="wait_task")
        early = host.answer()
        assert early["id"] == 1 and "0 of 105 MB" in early["result"]["content"][0]["text"]
        # uv's own words stay in the log: the host's conversation is told which step failed.
        assert "connection reset" not in str(early) and "install_failed" in str(early)
        (host.state / "arrive").touch()
        host.reached("cached")
        host.ask(2, "tools/call", name="wait_task")
        assert host.answer() == {"id": 2, "result": {"server": "tools/call"}}
        assert [kind for _, kind in host.ran()] == [
            *("look", "install", "look", "install", "serve"),
        ]
        rest, _ = host.process.communicate(timeout=20)
        assert (rest, host.process.returncode) == (b"", 0)
        assert host.all_ended()


@pytest.mark.parametrize(
    "ending",
    [
        "closed",
        pytest.param(
            "killed",
            marks=pytest.mark.skipif(
                sys.platform != "win32",
                reason="only Windows ends an install whose start is killed outright",
            ),
        ),
    ],
)
@pytest.mark.proves("local_application.the_start_ends_what_it_started")
def test_a_session_that_ends_in_mid_install_leaves_no_download(tmp_path: Path, ending: str) -> None:
    """The install ends with its session, whether the host closes the session or kills it."""
    with _started(tmp_path) as host:
        host.ask(0, "initialize")
        host.answer()
        host.reached("downloading")
        if ending == "closed":
            host.process.communicate(timeout=20)
            assert host.process.returncode == 0
        else:
            host.process.kill()
        assert host.all_ended()
        assert not (host.state / "cached").exists()


@pytest.mark.proves("local_application.first_request_carries_mcp_tools_and_guidance")
@pytest.mark.skipif(sys.platform != "win32", reason="Pinned Windows OpenCode")
def test_opencode_gets_mcp_before_the_first_agent_request(tmp_path: Path, record_property) -> None:
    """OpenCode has the five product tools and full guide when it first answers the person."""
    record_opencode(tmp_path, record_property)
