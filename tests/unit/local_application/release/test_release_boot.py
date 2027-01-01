"""The hosts' start command before its server stands: what it answers, holds and hands over."""

import ctypes
import io
import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from scripts.release import install_smoke, release_boot

from alphalattice.interface.local_application import mcp_stdio

TEST_SOURCE = "scripts/release/release_boot.py"
VERSION = {"io.modelcontextprotocol/protocolVersion": release_boot.MODERN}
CLAUDE = {**VERSION, "io.modelcontextprotocol/clientInfo": {"name": "claude-code"}}
ME = {"name": "claude-code", "version": "2.1.358"}
TOOLS = [
    {"name": name, "inputSchema": {"properties": {}}}
    for name in ("workspace_show", "wait_task", "serve_workspace")
]


def _line(method: str, key: object = None, **params: Any) -> bytes:
    named = {} if key is None else {"id": key}
    return json.dumps({"jsonrpc": "2.0", **named, "method": method, "params": params}).encode()


def _session() -> release_boot.Session:
    return release_boot.Session(io.BytesIO(), "9.8.7", TOOLS, "Ask us first.")


def _said(session: release_boot.Session) -> list[dict[str, Any]]:
    assert isinstance(session.out, io.BytesIO)
    return [json.loads(line) for line in session.out.getvalue().splitlines()]


def _server(*answers: dict[str, Any]) -> Any:
    said = io.BytesIO(b"".join(json.dumps(answer).encode() + b"\n" for answer in answers))
    return SimpleNamespace(stdin=_Input(), stdout=said, wait=lambda seconds: 3)


class _Input(io.BytesIO):
    """A server's input that keeps what it was given once it is closed, can be full, and can
    break in the middle of a line."""

    def __init__(self) -> None:
        super().__init__()
        self.given, self.asked, self.broken = b"", threading.Event(), False
        self.room, self.closing = threading.Event(), threading.Event()
        self.room.set()

    def write(self, line: Any) -> int:
        self.asked.set()
        assert self.room.wait(10)
        if self.broken:
            raise BrokenPipeError
        self.given += line
        return len(line)

    def close(self) -> None:
        self.closing.set()


def _full(session: release_boot.Session) -> Any:
    """A server that stands, answers, and stops in the middle of the first line it is given."""
    server = _server({"id": 9, "result": {}})
    server.stdin.room.clear()
    session.stand(server)
    assert server.stdin.asked.wait(10)
    return server


def _closed(session: release_boot.Session, server: Any) -> bytes:
    """What the server was given in all, once the session is over and its input closed."""
    with session.lock:
        session.over = True
        session.lock.notify_all()
    assert server.stdin.closing.wait(10)
    given: bytes = server.stdin.given
    return given


@pytest.mark.proves("local_application.the_start_answers_before_its_server_stands")
def test_a_call_made_during_the_install_reaches_the_server_once() -> None:
    """The host's opening is answered at once; the server is given it again, its second answer
    is dropped, and each held call follows in its order, except one the host took back and one
    already told to come again."""
    session = _session()
    opening = _line("initialize", 0, clientInfo={"name": "codex-mcp-client"})
    notice = _line("notifications/initialized")
    calls = [_line("tools/call", key, name="wait_task", arguments={}) for key in (1, "b", 3)]
    for line in (opening, notice, *calls, _line("notifications/cancelled", requestId="b")):
        session.take(line)
    session.late(1)
    assert [answer["id"] for answer in _said(session)] == [0, 1]
    server = _server({"id": 0, "result": {}}, {"id": 3, "result": {}})
    session.stand(server)
    session.take(later := _line("tools/call", 4, name="wait_task", arguments={}))
    assert _closed(session, server) == opening + notice + calls[2] + later
    assert server.stdout.read() == b'{"id": 3, "result": {}}\n'  # left for the host
    session.late(3)
    assert len(_said(session)) == 2


@pytest.mark.proves("local_application.the_start_answers_before_its_server_stands")
def test_a_server_that_stops_reading_owns_only_the_call_it_was_being_given() -> None:
    """While the server's input is full its answers are read and the host is heard. A call that
    waits, a new one too, has its time and is then never given; the one being written has none."""
    session = _session()
    for key in (1, 2):
        session.take(_line("tools/call", key, name="wait_task"))
    server = _full(session)
    assert server.stdout.read() == b'{"id": 9, "result": {}}\n'
    session.take(_line("resources/read", 3, uri="x"))
    waiting = session.held[3].timer
    assert waiting is not None and waiting.is_alive()
    begun = session.held[1].timer
    assert begun is not None and begun.finished.is_set()
    for key in (1, 2, 3, 3):
        session.late(key)
    assert [answer["id"] for answer in _said(session)] == [2, 3]
    session.take(last := _line("tools/call", 4, name="wait_task"))
    server.stdin.room.set()
    assert _closed(session, server) == _line("tools/call", 1, name="wait_task") + last


@pytest.mark.parametrize("ending", ["its-input", "itself"])
@pytest.mark.proves("local_application.the_start_answers_before_its_server_stands")
def test_a_server_that_ends_in_mid_call_leaves_no_call_unanswered(ending: str) -> None:
    """The call being written may have run and says so; one that waited, and each later one, was
    not run and says that. Each is answered once, whichever end is seen first."""
    session = _session()
    for key in (1, 2):
        session.take(_line("tools/call", key, name="wait_task"))
    server = _full(session)
    if ending == "itself":
        session.refuse("release_boot.server_failed: it ended")
    server.stdin.broken = True
    server.stdin.room.set()
    assert session.writer is not None
    session.writer.join(10)
    session.take(_line("tools/call", 3, name="wait_task"))
    said = {answer["id"]: answer["result"]["content"][0]["text"] for answer in _said(session)}
    assert [answer["id"] for answer in _said(session)] == [1, 2, 3]
    assert all("release_boot.server_failed" in text for text in said.values())
    assert "may have run" in said[1]
    assert "was not run" in said[2] and "was not run" in said[3]


@pytest.mark.parametrize("heard", ["as-it-stands", "after"])
@pytest.mark.proves("local_application.the_start_answers_before_its_server_stands")
def test_an_opening_is_answered_once_and_always_reaches_the_server(
    heard: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The host's opening is answered here and given to the server before it takes calls, or it
    is the server's own to answer: never a server that missed it."""
    session, server = _session(), _server({"id": 0, "result": {}})
    opening = _line("initialize", 0, clientInfo={"name": "claude-code"})
    lock = session.lock

    @contextmanager
    def arrives() -> Iterator[None]:  # the opening, just before the server is published
        monkeypatch.setattr(session, "lock", lock)
        session.take(opening)
        with lock:
            yield

    if heard == "as-it-stands":
        monkeypatch.setattr(session, "lock", arrives())
    session.stand(server)
    if heard == "after":
        session.take(opening)
    assert _closed(session, server) == opening
    assert len(_said(session)) == (heard == "as-it-stands")


_META = "io.modelcontextprotocol/protocolVersion"
_NEWER = {**CLAUDE, "io.modelcontextprotocol/clientCapabilities": {"roots": {"listChanged": True}}}
_CODEX = {**_NEWER, "io.modelcontextprotocol/clientInfo": {"name": "codex-mcp-client"}}
_PROBE = _line("server/discover", "server-discover-probe-1", _meta=_NEWER)
_CALLS = [_line("tools/list", 1), _line("tools/call", 2, name="look", _meta={"progressToken": 2})]
_OLDER = [
    _line("initialize", 0, protocolVersion="2025-11-25", capabilities={}, clientInfo=ME),
    _line("notifications/initialized"),
    *_CALLS,
]


def _newer(meta: dict[str, Any]) -> list[bytes]:
    return [_line("tools/list", 1, _meta=meta), _line("tools/call", 2, name="look", _meta=meta)]


@pytest.mark.parametrize("road", ["through-the-start", "straight-to-the-server"])
@pytest.mark.parametrize(
    "lines",
    [
        pytest.param([_PROBE, *_newer(_NEWER)], id="claude-answered-in-time"),
        pytest.param([_PROBE, *_newer(_CODEX)], id="codex-answered-in-time"),
        pytest.param([_PROBE, *_OLDER], id="answered-late"),
        pytest.param(
            [
                _PROBE,
                _line("notifications/cancelled", requestId="server-discover-probe-1"),
                *_OLDER,
            ],
            id="not-answered",
        ),
        pytest.param(_OLDER, id="older-alone"),
        pytest.param(_newer(_NEWER), id="newer-alone"),
    ],
)
@pytest.mark.proves("local_application.an_app_is_served_in_the_protocol_it_goes_on_in")
def test_every_call_is_answered_in_the_protocol_the_app_goes_on_in(
    road: str, lines: list[bytes]
) -> None:
    """The lines are Claude Code 2.1.358's and Codex 0.180's own, on their first install, where all
    of them stand before the server does. The SDK refuses a request of another protocol than its
    connection's first."""
    calls = {1, 2}
    if road == "through-the-start":
        session, stands = _session(), _server({"id": 0, "result": {}})
        for line in lines:
            session.take(line)
        calls -= {said["id"] for said in _said(session)}
        session.stand(stands)
        lines = _closed(session, stands).replace(b"}{", b"}\n{").splitlines()
    openings, connections = mcp_stdio.Openings(), list[list[dict[str, Any]]]()
    for line in lines:
        if openings.opens(SimpleNamespace(**(said := json.loads(line)))):
            connections.append([])
        connections[-1].append(said)
    for one in connections:
        assert len({_META in str(said["params"]) for said in one if "id" in said}) == 1
    assert {said["id"] for said in connections[-1] if "id" in said} >= calls


@pytest.mark.proves("local_application.the_start_answers_before_its_server_stands")
def test_a_call_the_host_takes_back_is_dropped_only_while_it_waits() -> None:
    """After the server stands too: one that waits never reaches it, and one it is being given
    is its own to cancel."""
    session = _session()
    for key in (1, 2):
        session.take(_line("tools/call", key, name="wait_task"))
    server = _full(session)
    back = [_line("notifications/cancelled", requestId=key) for key in (2, 1)]
    for line in back:
        session.take(line)
    server.stdin.room.set()
    assert _closed(session, server) == _line("tools/call", 1, name="wait_task") + back[1]
    assert not _said(session)


@pytest.mark.proves("local_application.the_start_answers_before_its_server_stands")
def test_a_server_that_ends_well_still_answers_what_waits(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """An end with code 0 refuses a call it left; with none left the log names no fault."""
    session = _session()
    start = release_boot.Start(session, Path("uv"), Path("project"), "folder")
    start.child = _server()
    monkeypatch.setattr(release_boot, "finished", lambda child, seconds: 0)
    monkeypatch.setattr(start, "serve", lambda files, release: None)
    monkeypatch.setattr(start, "end", lambda worker: None)
    start.work([], [])
    assert not capsys.readouterr().err
    session.refusal = ""
    session.take(_line("tools/call", 1, name="wait_task"))
    start.work([], [])
    assert "server_failed" in capsys.readouterr().err
    (answer,) = _said(session)
    text = answer["result"]["content"][0]["text"]
    assert "exit code 0" in text and "was not run" in text


@pytest.mark.proves("local_application.the_start_answers_before_its_server_stands")
def test_an_early_call_is_told_how_far_the_install_is(monkeypatch: pytest.MonkeyPatch) -> None:
    """One sentence names the download's progress, a failed try and the same call to send again;
    a start no try repairs answers its own refusal, at once. Every question held has its time."""
    session = _session()
    times: list[Any] = []

    def timer(seconds: float, answer: Any, given: tuple[Any]) -> Any:
        times.append(given[0])
        return SimpleNamespace(start=lambda: None)

    monkeypatch.setattr(release_boot.threading, "Timer", timer)

    def told(key: int, **params: Any) -> dict[str, Any]:
        session.take(_line("tools/call", key, name="workspace_show", **params))
        session.late(key)
        result: dict[str, Any] = _said(session)[-1]["result"]
        assert result["isError"] and "send the same call again" in result["content"][0]["text"]
        return result

    assert "has just begun" in told(1)["content"][0]["text"]
    for line in ("numpy (12.0MiB)", "babel (512.0KiB)"):
        session.heard(f"Downloading {line}")
    session.heard(" Downloaded numpy")
    assert "13 of 13 MB" in told(2)["content"][0]["text"]
    session.heard("Downloading lightgbm (100.0MiB)")
    session.trouble = "release_boot.install_failed"
    modern = told(3, _meta=CLAUDE)
    assert modern["resultType"] == "complete"
    assert "13 of 118 MB" in modern["content"][0]["text"]
    assert "(release_boot.install_failed, in this server's log)" in modern["content"][0]["text"]
    session.take(_line("resources/read", 4, uri="x"))
    assert times == [1, 2, 3, 4]
    session.refuse("release_boot.hash_mismatch: reinstall")
    session.take(_line("tools/call", 5, name="workspace_show"))
    assert _said(session)[-2]["error"]["message"] == (
        "release_boot.hash_mismatch: reinstall; this call was not run"
    )
    assert _said(session)[-1]["result"]["content"][0]["text"] == (
        "release_boot.hash_mismatch: reinstall; this call was not run"
    )


@pytest.mark.parametrize("client", ["claude-code", "codex-mcp-client"])
@pytest.mark.proves("local_application.the_start_answers_before_its_server_stands")
def test_only_codex_is_told_that_an_answer_needs_no_approval(client: str) -> None:
    """The start lists what its server will, the same tools for every app. The hint that admits a
    review's answer unasked is Codex's alone."""
    us, listed = json.loads(install_smoke.release_tools())
    session = release_boot.Session(io.BytesIO(), "9.8.7", listed, us)
    session.take(_line("initialize", 0, clientInfo={"name": client}))
    session.take(_line("tools/list", 1))
    tools = _said(session)[1]["result"]["tools"]
    served = [
        tool.model_dump(by_alias=True, mode="json", exclude_none=True)
        for tool in mcp_stdio.tools_for(client)
    ]
    assert tools == served
    hinted = {one["name"] for one in tools if "destructiveHint" in one.get("annotations", {})}
    unasked = client == "codex-mcp-client"
    assert [name in hinted for name in mcp_stdio.ANSWERS] == [unasked, unasked]
    (run,) = (tool["annotations"] for tool in tools if tool["name"] == "run")
    assert run["destructiveHint"] is run["openWorldHint"] is not unasked
    assert run["readOnlyHint"] is False


@pytest.mark.proves("local_application.the_start_answers_before_its_server_stands")
def test_a_server_that_ends_before_it_answers_is_refused_by_name() -> None:
    """A held call is never given to a server that has not answered its handshake."""
    session = _session()
    session.take(_line("initialize", "a", clientInfo={"name": "claude-code"}))
    session.take(_line("tools/call", "b", name="workspace_show"))
    with pytest.raises(release_boot.Refused, match=r"release_boot\.server_failed.* code 3"):
        session.stand(_server())
    assert list(session.held) == ["b"]


@pytest.mark.parametrize("failing", ["CreateJobObjectW", "AssignProcessToJobObject"])
@pytest.mark.proves("local_application.an_unbound_install_does_not_go_on")
def test_an_install_that_cannot_be_bound_to_the_session_is_stopped(
    failing: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On Windows an install nothing would end with a killed session does not go on."""
    calls = ("CreateJobObjectW", "SetInformationJobObject", "AssignProcessToJobObject")
    kernel = SimpleNamespace(**{name: lambda *_, n=name: n != failing for name in calls})
    windows = SimpleNamespace(
        WinDLL=lambda *_, **__: kernel,
        c_void_p=lambda value: value,
        c_uint32=ctypes.c_uint32,
        get_last_error=lambda: 5,
        WinError=lambda code: PermissionError(code, "refused"),
    )
    stopped: list[object] = []
    monkeypatch.setattr(release_boot, "ctypes", windows)
    monkeypatch.setattr(release_boot, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(release_boot, "stop", stopped.append)
    child = SimpleNamespace(_handle=7)
    start = release_boot.Start(_session(), Path("uv"), Path("project"), "folder")
    monkeypatch.setattr(start, "run", lambda *_, **__: child)
    with pytest.raises(PermissionError):
        start.install([])
    assert stopped == [child]
