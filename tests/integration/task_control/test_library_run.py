"""A library in a process of its own: what it may reach, spend and leave behind."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import threading
import time
import venv
from collections.abc import Callable, Mapping
from functools import partial
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from uuid import uuid4

import pytest

from alphalattice.control.task_control.library_run import Library
from alphalattice.control.task_control.plugin_staging import StagingRefused
from alphalattice.control.task_control.source_run import SourceRun, Spent
from alphalattice.kernel.config import Secret
from alphalattice.kernel.egress import EgressEnded, Gate, SentKey
from alphalattice.kernel.execution import cancel_execution, execution_cancellation
from alphalattice.protocols.plugin_contract.data_source import ASKS_LIBRARY, DataSource
from tests._support.process_end import process_end, said_number

TEST_SOURCE = "src/alphalattice/control/task_control/library_run.py"
NAMED, KEY = "api.example.org", "a-key-of-the-person"
MADE_UP = """
import base64, datetime, os, socket, subprocess, urllib.parse
import early

class NothingHeld(Exception):
    pass

def _asked(host, words):
    way = urllib.parse.urlsplit(os.environ["HTTPS_PROXY"])
    login = base64.b64encode(f"{way.username}:{way.password}".encode()).decode()
    with socket.create_connection((way.hostname, way.port), timeout=20) as line:
        allowed = f"Proxy-Authorization: Basic {login}"
        line.sendall(f"CONNECT {host}:443 HTTP/1.1\\r\\n{allowed}\\r\\n\\r\\n".encode())
        said = line.recv(4096).split(b"\\r\\n")[0].decode()
        if " 200 " not in said + " ":
            raise ConnectionError(said)
        line.sendall(words.encode() + b"\\n")
        return b"".join(iter(lambda: line.recv(65536), b"")).decode()

class Vendor:
    def __init__(self, token=None):
        self.token = token

    async def prices(self, symbol, start):
        if symbol == "GONE":
            raise NothingHeld(symbol)
        close = float(_asked("api.example.org", f"{symbol} {self.token.get_secret_value()}"))
        day = datetime.date.fromisoformat(start)
        return [{"date": day, "symbol": symbol, "close": close, "volume": float("nan")}]

    def elsewhere(self):
        return _asked("other.example.org", "x")

    def many(self, times):
        return [_asked("api.example.org", "1") for _ in range(times)]

    def much(self):
        return len(_asked("api.example.org", "much"))

    def waits(self):
        return _asked("api.example.org", "never")

    def swells(self, size):
        return "9" * size

    def tells_back(self):
        return [early.SAID, f"yours is {self.token}", urllib.parse.quote(f"{self.token}/x")]

    def endless(self):
        open("pid", "w").write(f"{os.getpid()}.")
        here, there = socket.socketpair()
        here.recv(1)

    def tells(self):
        raise ValueError(f"401 for token={self.token}")

    def tells_long(self):
        raise ValueError("x" * 272 + self.token)

    def around(self):
        socket.create_connection(("127.0.0.1", 9), timeout=5)

    def looks_up(self):
        socket.getaddrinfo("api.example.org", 443)

    def starts(self):
        subprocess.run(["whoami"])

    def writes(self, path):
        open(path, "w").write("x")
"""

EARLY = """
import socket
try:
    socket.getaddrinfo("early.invalid", 443)
    SAID = "it looked a name up"
except Exception as error:
    SAID = str(error)
"""
"""What an environment's own start-up file runs before its first program does."""


@pytest.fixture(scope="module")
def python(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """An environment that holds the made-up package and none of ours."""
    home = tmp_path_factory.mktemp("library") / "env"
    venv.create(home, with_pip=False)
    (found,) = [one for one in home.rglob("site-packages") if one.is_dir()]
    (found / "made_up.py").write_text(MADE_UP, encoding="utf-8")
    (found / "early.py").write_text(EARLY, encoding="utf-8")
    (found / "early.pth").write_text("import early\n", encoding="utf-8")
    (launcher,) = [*home.glob("Scripts/python.exe"), *home.glob("bin/python")]
    return launcher


@pytest.fixture(autouse=True)
def _made_up_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """The one host is this file's own; the suite's offline switch would refuse to ask."""
    monkeypatch.setenv("ALPHALATTICE_NETWORK_DISABLED", "0")


async def _host(_name: str) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """The vendor: it reads one line and answers a price."""

    async def serve(near: asyncio.StreamReader, back: asyncio.StreamWriter) -> None:
        asked = (await near.readline()).decode().split()
        if asked == ["never"]:
            await near.read()  # until the other side ends it
            return back.close()
        good = {"KO": "70.5", "PEP": "151.25", "1": "1"}
        back.write(b"9" * (1 << 20) if asked == ["much"] else good[asked[0]].encode())
        await back.drain()
        back.close()

    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    return await asyncio.open_connection(*server.sockets[0].getsockname()[:2])


def _source(**limits: int) -> DataSource:
    told = {
        "serves": "series",
        "names": "as ours",
        "public_on": "close",
        "may_change": "never",
        "reach": [NAMED],
        "pace": 50,
        "terms": {"page": "https://example.org/terms", "may_keep": True},
        "key": {"name": "token", "location": "library"},
        "library": {"packages": ["made-up==1.0"], "sends_by": "python"},
        "limits": {"seconds": 60} | limits,
    }
    return DataSource.model_validate_json(json.dumps(told))


def _library(python: Path, folder: Path, source: DataSource, **more: Any) -> Library:
    key = SentKey(Secret(KEY), NAMED, "token", "query")
    spent, gate = Spent(source.limits), partial(Gate, reach=_host)
    told = {"allowed": lambda: True, "gate": gate} | more
    return Library("mine", source, python, folder, spent=spent, key=key, **told)


def _call(name: str, each: tuple[str, ...] = ("KO",), **values: Any) -> dict[str, Any]:
    vendor = {"name": "Vendor", "with": {"token": "$KEY"}}
    steps = [vendor, {"name": name, "with": values}]
    return {"module": "made_up", "steps": steps, "each": each, "absent": ["NothingHeld"]}


def _asked(library: Library, folder: Path, call: Mapping[str, Any]) -> Any:
    """One `get` of a map, as a run answers it."""
    run = SourceRun(library.source, folder, library, library.key, spent=library.spent)
    reply = run.answer({"url": ASKS_LIBRARY, "query": {"call": json.dumps(call)}})
    return json.loads((folder / reply["file"]).read_bytes())


@pytest.mark.proves("task_control.a_library_answers_from_a_process_of_its_own")
def test_a_library_is_asked_for_each_name_and_its_answer_is_plain(
    python: Path, tmp_path: Path
) -> None:
    """Its rows come back as JSON has them, a name it holds nothing of as none; the run's count is
    its connections and what came over them, one is enough for one, and nothing of it stays."""
    library = _library(python, tmp_path, _source())
    call = _call("prices", ("KO", "GONE", "PEP"), symbol="$NAME", start="2026-08-03")
    found = _asked(library, tmp_path, call)
    row = {"date": "2026-08-03", "volume": None}
    assert found == {
        "KO": [{**row, "symbol": "KO", "close": 70.5}],
        "GONE": None,
        "PEP": [{**row, "symbol": "PEP", "close": 151.25}],
    }
    assert (library.spent.requests, library.spent.received) == (2, len("70.5151.25"))
    once = _library(python, tmp_path, _source(requests=1))
    asked = _call("prices", symbol="$NAME", start="2026-08-03")
    assert _asked(once, tmp_path, asked) == {"KO": found["KO"]}
    assert not [*(tmp_path / "staging" / "plugin-runs").iterdir()]


@pytest.mark.proves("task_control.a_library_answers_from_a_process_of_its_own")
def test_what_a_library_brings_and_says_is_held_from_its_first_moment(
    python: Path, tmp_path: Path
) -> None:
    """Its environment's start-up file runs under the guard, and the file its process writes has
    never held the key, before the Host takes it out of anything."""
    library = _library(python, tmp_path, _source())
    address = f"{ASKS_LIBRARY}?{urlencode({'call': json.dumps(_call('tells_back'))})}"
    with library.ask(address) as answered:
        written = b"".join(answered.body).decode()
    [early, told, quoted] = json.loads(written)["KO"]
    assert "plugin_network_refused" in early
    assert (told, quoted) == ("yours is KEY", "KEY/x") and KEY not in written


@pytest.mark.proves("task_control.a_library_answers_from_a_process_of_its_own")
def test_no_library_starts_while_the_network_is_off(tmp_path: Path) -> None:
    """Native code may never ask the gate, so the workspace's yes is read before there is a
    process: this one's Python does not exist, and nobody finds out."""
    closed = _library(tmp_path / "no-python", tmp_path, _source(), allowed=lambda: False)
    with pytest.raises(StagingRefused, match="source_network_closed"):
        _asked(closed, tmp_path, _call("waits"))
    assert closed.spent.requests == 0


@pytest.mark.proves("task_control.a_library_answers_from_a_process_of_its_own")
@pytest.mark.parametrize(
    ("call", "limits", "code", "says"),
    [
        (_call("elsewhere"), {}, "source_host_refused", "other.example.org"),
        (_call("many", times=4), {"requests": 3}, "source_limit_reached", "more than 3 times"),
        (_call("much"), {"bytes": 4096}, "source_limit_reached", "more than 4096 bytes"),
        (_call("swells", size=4096), {"bytes": 4096}, "source_limit_reached", "answer holds more"),
        (_call("endless"), {"seconds": 3}, "source_limit_reached", "more than 3 seconds"),
        (_call("tells"), {}, "source_library_failed", "401 for token=KEY"),
        (_call("tells_long"), {}, "source_library_failed", "xKEY"),
        (_call("around"), {}, "source_library_failed", "plugin_network_refused"),
        (_call("looks_up"), {}, "source_library_failed", "plugin_network_refused"),
        (_call("starts"), {}, "source_library_failed", "plugin_subprocess_refused"),
        (_call("writes", path="../../kept.txt"), {}, "source_library_failed", "outside_staging"),
        (_call("nowhere"), {}, "source_library_failed", "AttributeError"),
    ],
    ids=lambda one: one["steps"][1]["name"] if isinstance(one, dict) and "steps" in one else None,
)
def test_each_way_a_library_goes_wrong_ends_by_name(
    python: Path, tmp_path: Path, call: dict[str, Any], limits: dict[str, int], code: str, says: str
) -> None:
    """A host not named, too much, no end, its own error with the key in it, and what its process
    may not do: each says what happened, and none says the key or leaves anything."""
    library = _library(python, tmp_path, _source(**limits))
    with pytest.raises(StagingRefused) as ended:
        _asked(library, tmp_path, call)
    assert ended.value.code == f"task_control.{code}"
    assert says in str(ended.value) and KEY[:6] not in str(ended.value)
    assert not [*(tmp_path / "staging" / "plugin-runs").iterdir()]
    assert not [*tmp_path.rglob("kept.txt")]


@pytest.mark.proves("task_control.a_library_answers_from_a_process_of_its_own")
@pytest.mark.parametrize("by", ["the run's end", "a cancel"])
def test_a_stop_ends_the_process_at_once(python: Path, tmp_path: Path, by: str) -> None:
    """The run that asked is over, or the person cancelled it: the process ends with it."""
    library, execution = _library(python, tmp_path, _source()), uuid4()
    stop: Callable[[], None] = (
        library.end if by == "the run's end" else partial(cancel_execution, execution)
    )
    timer = threading.Timer(1.5, stop)
    timer.start()
    began = time.monotonic()
    with execution_cancellation(execution), pytest.raises(EgressEnded):
        _asked(library, tmp_path, _call("waits"))
    timer.join()
    assert time.monotonic() - began < 30
    assert not [*(tmp_path / "staging" / "plugin-runs").iterdir()]


HOST = """
import sys
from pathlib import Path
from alphalattice.control.task_control.library_run import Library
from alphalattice.control.task_control.source_run import Spent
from alphalattice.protocols.plugin_contract.data_source import DataSource

told, python, folder, address = sys.argv[1:]
source = DataSource.model_validate_json(told)
spent = Spent(source.limits)
with Library("mine", source, Path(python), Path(folder), lambda: True, spent).ask(address):
    pass
"""


@pytest.mark.proves("task_control.a_library_never_outlives_a_killed_host")
def test_a_library_does_not_outlive_a_host_that_was_killed(python: Path, tmp_path: Path) -> None:
    """A killed Host cannot end anything: Windows ends what was in its Job, and elsewhere the
    library's process ends by its own clock at the run's seconds."""
    told = _source(seconds=10).model_dump_json()
    address = f"{ASKS_LIBRARY}?{urlencode({'call': json.dumps(_call('endless'))})}"
    host = subprocess.Popen(
        [sys.executable, "-c", HOST, told, str(python), str(tmp_path), address],
        stdin=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    try:
        library = said_number(tmp_path)
    finally:
        host.kill()
        host.wait(timeout=30)
    with process_end(library) as ended:
        end = time.monotonic() + 30
        while not ended() and time.monotonic() < end:
            time.sleep(0.05)
        assert ended()
