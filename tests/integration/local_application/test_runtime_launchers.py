"""The installed entry composes product owners without checkout script imports."""

from __future__ import annotations

import builtins
import contextlib
import contextvars
import ctypes
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import sysconfig
import threading
import time
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from functools import cache
from io import BytesIO, StringIO, TextIOWrapper
from pathlib import Path
from types import SimpleNamespace

import pytest

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.capabilities.domain_contracts.project_layout import (
    resolve_playpen_root,
    runtime_json,
)
from alphalattice.control.product_host.composition import saved_object_readback
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceManifest,
    publish_research_workspace_manifest,
)
from alphalattice.interface.local_application import client as local_client
from alphalattice.interface.local_application.web import OPEN_THE_WORKBENCH
from alphalattice.kernel.clock import ReplayClock
from alphalattice.kernel.config import AGENT_HOSTS
from tests._support.hang_guard import suite_bound
from tests._support.process_starts import observe_starts

WINDOWS = pytest.mark.skipif(sys.platform != "win32", reason="Windows process control")
_FLAGS = 0x08004000 if sys.platform == "win32" else 0  # no window, below normal
_PYTHON = str(Path(sys.base_prefix) / "python.exe") if sys.platform == "win32" else sys.executable


@pytest.fixture(autouse=True)
def _host_priority_recorded(monkeypatch):
    """An in-process Host lowers its own process as it enters serving; here that process is the
    test runner's, so the lowering is recorded instead of kept for the rest of the session."""
    from alphalattice.capabilities.domain_contracts import spawn

    lowered: list[str] = []
    monkeypatch.setattr(spawn, "lower_worker_priority", lambda: lowered.append("lowered"))
    return lowered


def _private_bytes(process):
    """The process's private commit on Windows, else its resident set size.

    psutil gives private commit only on Windows. Resident set size is a different measure (it
    counts shared pages and leaves out paged-out ones), so off Windows the bound is a proxy.
    """
    info = process.memory_info()
    return info.private if hasattr(info, "private") else info.rss


def _job(flags):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = ctypes.c_void_p
    job = ctypes.c_void_p(kernel.CreateJobObjectW(None, None))
    limits = (ctypes.c_byte * 144)()
    ctypes.c_uint32.from_buffer(limits, 16).value = flags
    assert job and kernel.SetInformationJobObject(job, 9, limits, 144)
    assert kernel.QueryInformationJobObject(job, 9, limits, 144, None)
    assert ctypes.c_uint32.from_buffer(limits, 16).value == flags
    current, inside = ctypes.c_void_p(-1), ctypes.c_int()
    assert kernel.AssignProcessToJobObject(job, current)
    assert kernel.IsProcessInJob(current, job, ctypes.byref(inside)) and inside.value
    return kernel, job


@pytest.fixture(scope="module", autouse=True)
def runner_job():
    """The same nodes also run inside a Job that denies every breakaway attempt."""
    held = _job(0) if os.name == "nt" and os.environ.get("ALPHALATTICE_TEST_NO_BREAKAWAY") else None
    yield
    if held:
        assert held[0].CloseHandle(held[1])


def _can_escape():
    if sys.platform != "win32":
        return True
    try:
        probe = (
            "import ctypes; inside=ctypes.c_int(); k=ctypes.windll.kernel32; "
            "k.GetCurrentProcess.restype=ctypes.c_void_p; "
            "k.IsProcessInJob.argtypes=[ctypes.c_void_p,ctypes.c_void_p,"
            "ctypes.POINTER(ctypes.c_int)]; "
            "ok=k.IsProcessInJob(k.GetCurrentProcess(),None,ctypes.byref(inside)); "
            "print(int(bool(ok) and not inside.value))"
        )
        result = spawn.ambient_job_probe(
            [_PYTHON, "-c", probe], creationflags=_FLAGS | subprocess.CREATE_BREAKAWAY_FROM_JOB
        )
        return result.returncode == 0 and result.stdout.strip() == "1"
    except PermissionError:
        return False


def test_product_probe_reopens_a_workspace_and_reads_saved_object_indexes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The direct Host readback still works when outbound requests are disabled."""
    monkeypatch.setenv("ALPHALATTICE_NETWORK_DISABLED", "1")
    harvest = tmp_path / "harvest"
    workspace = harvest / "workspace"
    publish_research_workspace_manifest(workspace, ResearchWorkspaceManifest.research_only("probe"))
    out = tmp_path / "readback.json"
    work = tmp_path / "copies"
    saved_object_readback.probe(harvest, work, out)
    receipt = json.loads(out.read_text(encoding="utf-8"))
    assert receipt["workspaces"] == 1
    by_op = {row["op"]: row for row in receipt["rows"]}
    assert set(by_op) == {"OPEN", "TASKS", "RESULTS", "FEATURE_TRIALS"}
    assert {op: row["verdict"] for op, row in by_op.items()} == {
        "OPEN": "OPENS",
        "TASKS": "OPENS",
        "FEATURE_TRIALS": "OPENS",
        "RESULTS": "REFUSES research_workspace.strategy_not_installed",
    }
    assert not work.exists()
    assert (workspace / "research-workspace.json").is_file()


def _launched_lines(tmp_path, monkeypatch, capsys, environ, language):
    """What an attached `--no-browser` serve line prints under `--lang`, until the step after its
    ready lines is out: the CLI forwards the language, and the launcher's main, begun in English
    as a new interpreter is, selects it with its own parser."""
    from alphalattice.control.product_host import serving as web_launcher
    from alphalattice.control.product_host.composition.local_web_session import (
        LocalPortfolioWebSession,
    )
    from alphalattice.interface.local_application.cli import main

    stepped = threading.Event()

    class Input(StringIO):  # the stop arrives once the step is out
        def __next__(self):
            stepped.wait(30)
            return super().__next__()

    def shown(*text, **options):
        builtins.print(*text, **options)
        if text and "`workbench link`" in str(text[0]):
            stepped.set()

    session = SimpleNamespace(
        launch_url="http://127.0.0.1:12345/launch?key=k",
        operations=None,
        dispatcher=None,
        stop_requested=bool,
        seconds_to_trim=lambda: None,
        start=lambda: "http://127.0.0.1:12345/",
        stop=lambda **_: None,
    )
    monkeypatch.setattr(web_launcher, "print", shown, raising=False)
    monkeypatch.setattr(LocalPortfolioWebSession, "from_workspace", lambda *_a, **_k: session)
    monkeypatch.delenv(web_launcher.LAUNCH_KEY_VARIABLE, raising=False)
    for name, value in environ.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(sys, "stdin", Input("stop\n"))
    forwarded = []

    def launcher(argv):
        forwarded.append(argv)

        def in_a_new_interpreter():
            web_launcher.ANSWER_LANGUAGE.set("en")
            return web_launcher.main(argv, native_threads_prepared=True)

        return contextvars.copy_context().run(in_a_new_interpreter)

    line = ["--lang", language, "--workspace", str(tmp_path), "serve", "--no-browser"]
    assert contextvars.copy_context().run(main, [*line, "--stop-on-stdin"], serve=launcher) == 0
    assert forwarded[0][-2:] == ["--lang", language]
    return capsys.readouterr().out.splitlines()


@pytest.mark.proves("composition.serve_offers_the_workbench_step_only_to_an_agent")
@pytest.mark.parametrize(
    ("environ", "step"),
    [
        pytest.param({}, None, id="a person's terminal"),
        pytest.param({"CLAUDE_CODE_SESSION_ID": "s-1"}, OPEN_THE_WORKBENCH, id="claude-code"),
        pytest.param({"CODEX_THREAD_ID": "t-1"}, OPEN_THE_WORKBENCH, id="codex"),
        pytest.param({"CLAUDE_CODE_SESSION_ID": " "}, None, id="a blank session"),
    ],
)
def test_a_no_browser_launch_offers_the_workbench_step_only_to_an_agent(
    environ, step, tmp_path, monkeypatch, capsys, native_host_services
):
    """A person who runs `serve` reads the link and the stop line; an agent session reads its
    offer, OPEN_THE_WORKBENCH, after them, in the language its launcher was given."""
    from alphalattice.control.product_host.serving import workbench_step

    assert workbench_step(environ) == step
    if step is not None:  # a `--lang zh` serve line's launch prints the step in Chinese
        entries = runtime_json("config/registries/messages.json")["entries"]
        words = entries["host.open_the_workbench"]["words"]
        # On Windows a Codex session's serve runs only as the MCP server's held start.
        held = os.name == "nt" and "CODEX_THREAD_ID" in environ
        launch = {**environ, "ALPHALATTICE_HOST_HELD": "1"} if held else environ
        lines = _launched_lines(tmp_path, monkeypatch, capsys, launch, "zh")
        assert words["zh-CN"] in lines and words["en"] not in lines
        # A Host that lives in its command says that a background shell can end it.
        assert held or entries["host.lives_in_this_command"]["words"]["zh-CN"] in lines
    # the step names the launch link it follows, never a bare address or a page's link of its own
    assert "://" not in (step or "") and (step is None or "`workbench link`" in step)


_WATCHED_STDIN = """
import subprocess, sys, threading
sys.path[:0] = [sys.argv[1], sys.argv[1] + "/src"]
from scripts.run_local_portfolio_web import _wait_for_stop_on_stdin
watcher = threading.Thread(target=_wait_for_stop_on_stdin)
watcher.start()
# A process started while the Host waits for its stop inherits the stdin pipe (W10's worker).
subprocess.run([sys.executable, "-c", "pass"], check=True, timeout=60)
print("started", flush=True)
watcher.join()
"""


@pytest.mark.parametrize(
    ("lines", "during"),
    [
        pytest.param("stop\n", False, id="stop"),
        pytest.param("ignored\nstop\n", False, id="after-noise"),
        pytest.param("", False, id="eof"),
        pytest.param("stop\n", True, id="stop-during-start"),
        pytest.param("ignored\nstop\n", True, id="after-noise-during-start"),
        pytest.param("", True, id="eof-during-start"),
        pytest.param("ctrl-c", False, id="ctrl-c-spends-one-allowance"),
        pytest.param("moved-root", False, id="moved-root-refusal"),
        pytest.param("extension", False, id="extension-refusal-through-launch"),
    ],
)
def test_attached_launcher_stops_on_explicit_stdin_or_eof(
    tmp_path, monkeypatch, capsys, lines, during, request
):
    if lines == "ctrl-c":
        _check_attached_stop_deadline(tmp_path, monkeypatch)
        return
    if lines in {"moved-root", "extension"}:
        _check_start_refusal(tmp_path, monkeypatch, capsys, lines)
        return

    from scripts import run_local_portfolio_web

    from alphalattice.control.product_host import serving as web_launcher
    from alphalattice.interface.local_application.cli import main

    calls, launched, bound = [], threading.Event(), suite_bound(request)

    class Input(StringIO):  # the stop arrives once the launch lines are out, or during the start
        def __next__(self):
            launched.wait(0 if during else bound)
            return super().__next__()

    def shown_then_stoppable(*text, **options):
        builtins.print(*text, **options)
        if text and str(text[0]).startswith("Loopback only."):
            launched.set()

    monkeypatch.setattr(web_launcher, "print", shown_then_stoppable, raising=False)

    class Session:
        launch_url = "http://127.0.0.1:12345/launch?key=k"  # printed and opened (HB)
        operations = None
        dispatcher = None
        stop_requested = staticmethod(bool)

        def seconds_to_trim(self):
            return None

        def start(self):
            if during:  # a slow start: the stop, read from the start, is seen inside it
                deadline = time.monotonic() + 30
                while not self.stop_requested() and time.monotonic() < deadline:
                    time.sleep(0.01)
                calls.append("stopped" if self.stop_requested() else "missed")
            if not during and lines != "ignored\nstop\n":  # one real child per ending
                root = resolve_playpen_root(Path(__file__))
                with spawn.InteractiveSession(timeout=bound, stop_scope="tree") as owner:
                    host = owner.start(
                        [sys.executable, "-c", _WATCHED_STDIN, str(root)],
                        stdout=subprocess.PIPE,
                        text=True,
                    )
                    assert host.stdout is not None
                    assert host.stdout.readline().strip() == "started"
                    owner.send("noise\n" + lines)
                    owner.close_input()
                    assert host.wait(timeout=bound) == 0
                    owner.check()
            calls.append("start")
            return "http://127.0.0.1:12345/"

        def stop(self, **_allowance):
            calls.append("stop")

    launcher = run_local_portfolio_web.LocalPortfolioWebSession
    monkeypatch.setattr(launcher, "from_workspace", lambda *a, **k: Session())
    monkeypatch.setattr(sys, "stdin", Input(lines))
    folder = tmp_path / "$a folder"  # what cmd and Bash would each read as something else
    folder.mkdir()
    args = ["--workspace", str(folder), "serve", "--no-browser", "--stop-on-stdin"]
    assert main(args, serve=run_local_portfolio_web.main) == 0
    assert calls == (["stopped", "start", "stop"] if during else ["start", "stop"])
    shown = capsys.readouterr().out.splitlines()
    if during:  # stopped while starting: no launch line, no browser, and still stopped
        assert shown == []
    else:
        assert shown[0].endswith(Session.launch_url) and shown[1].startswith("Loopback only.")
        assert (re.search("host stop` in (PowerShell|Git Bash)", shown[1]) is None) is (
            os.name != "nt"
        )
        assert [w for line in shown for w in line.split() if "://" in w] == [Session.launch_url]
        assert OPEN_THE_WORKBENCH not in shown  # a person's terminal: the link and the stop line


def _check_start_refusal(tmp_path, monkeypatch, capsys, kind):
    from alphalattice.capabilities.data.errors import DataError
    from alphalattice.control.product_host import serving as web_launcher
    from alphalattice.control.product_host.composition import local_web_session

    if kind == "extension":
        code = "data_layer.extension_unavailable"
        detail = "The extension path is too long for Windows. Set UV_TOOL_DIR and reinstall."
        action = "RESTORE_LOCKED_DATA_DEPENDENCIES"
    else:
        code = "data_layer.root_moved"
        detail = (
            "The catalog is bound to /saved/data/. "
            "Use the original root or restore a machine backup."
        )
        action = "USE_THE_ORIGINAL_DATA_ROOT_OR_RESTORE_A_MACHINE_BACKUP"
    stopped = []

    def start():
        raise DataError(detail, code=code)

    session = SimpleNamespace(start=start, stop=lambda **_: stopped.append(True))
    monkeypatch.delenv(web_launcher.LAUNCH_KEY_VARIABLE, raising=False)
    monkeypatch.setattr(
        local_web_session.LocalPortfolioWebSession, "from_workspace", lambda *_a, **_k: session
    )
    try:
        exit_code = web_launcher.main(
            ["--workspace", str(tmp_path), "--no-browser"], native_threads_prepared=True
        )
    except DataError as error:
        exit_code = error.failure.code
    assert exit_code == 2, exit_code
    output = capsys.readouterr().out
    answer = {"status": "REFUSED", "failure_code": code, "detail": detail, "next_action": action}
    assert json.loads(output) == answer
    assert stopped == [True]
    if kind == "extension":
        log = tmp_path / "host.log"
        child = _Heard(log, output, exit_code=2)
        child.wait()
        assert web_launcher._failed_start(tmp_path, child, output, log) == 2
        assert json.loads(capsys.readouterr().out) == answer


def _check_attached_stop_deadline(tmp_path, monkeypatch):
    from alphalattice.control.product_host import serving as web_launcher
    from alphalattice.control.product_host.composition import local_web_session

    tick = 10.0
    spent = []

    def drain(*, timeout=30.0):
        nonlocal tick
        spent.append(timeout)
        tick += timeout
        return None

    def interrupt():
        raise KeyboardInterrupt

    def teardown(*, deadline=None):
        spent.append(30.0 if deadline is None else max(0.0, deadline - tick))

    session = SimpleNamespace(
        dispatcher=SimpleNamespace(_begin_drain=drain),
        start=interrupt,
        stop=teardown,
    )
    events: list[str] = []

    def opened(*_a, **_k):
        events.append("session")
        return session

    monkeypatch.delenv(web_launcher.LAUNCH_KEY_VARIABLE, raising=False)
    monkeypatch.setattr(web_launcher.time, "monotonic", lambda: tick)
    monkeypatch.setattr(local_web_session.LocalPortfolioWebSession, "from_workspace", opened)
    monkeypatch.setattr(web_launcher.spawn, "lower_worker_priority", lambda: events.append("low"))
    assert (
        web_launcher.main(
            ["--workspace", str(tmp_path), "--no-browser"], native_threads_prepared=True
        )
        == 0
    )
    assert spent == [30.0, 0.0]
    assert events == ["low", "session"]  # the attached Host is lowered before it serves


@WINDOWS
def test_attached_retrieval_host_ends_when_its_cli_parent_is_terminated(tmp_path, request):
    """A forced retrieval-forwarded Host and its children die with their CLI parent, at any speed:
    a loaded machine's cold start alone took over 45 s."""
    import threading

    import psutil

    from alphalattice.interface.local_application.client import LocalResearchClient
    from alphalattice.interface.local_application.native_bridge import (
        PROJECT_DECLARATION_NAME,
        PROJECT_DECLARATION_SCHEMA,
    )

    workspace = tmp_path / "workspace"
    project = tmp_path / ".codex"
    project.mkdir()
    (project / PROJECT_DECLARATION_NAME).write_text(
        json.dumps({"schema": PROJECT_DECLARATION_SCHEMA, "host": "codex"}), encoding="utf-8"
    )
    root = resolve_playpen_root(Path(__file__))
    script = """
import importlib.util, sys
from __SELF_TEST_MODULE__ import _job
kernel, job = _job(0)
original = importlib.util.find_spec
importlib.util.find_spec = lambda name, *a, **k: (
    None if name == 'fastembed' else original(name, *a, **k)
)
from pathlib import Path
from alphalattice.control.product_host.composition import entry
from alphalattice.interface.local_application import retrieval_environment
retrieval_environment.interpreter_path = lambda: Path(sys.executable)
raise SystemExit(entry.main(sys.argv[1:]))
""".replace("__SELF_TEST_MODULE__", __spec__.name if __spec__ else __name__)
    sources = (str(root), str(root / "src"), str(Path(sys.prefix) / "Lib/site-packages"))
    # The bare interpreter stands in for a dependency-only retrieval environment: it reaches
    # the dependencies through its user site, since the Host's import path is the
    # installation's source alone and no inherited path reaches it.
    userbase = tmp_path / "userbase"
    user_site = Path(sysconfig.get_path("purelib", "nt_user", vars={"userbase": str(userbase)}))
    user_site.mkdir(parents=True)
    (user_site / "dependencies.pth").write_text(sources[2] + "\n", encoding="utf-8")
    environment = dict(
        os.environ,
        PYTHONPATH=os.pathsep.join(sources),
        PYTHONUSERBASE=str(userbase),
        PYTHONPYCACHEPREFIX=str(tmp_path.parent / "launcher-bytecode"),
    )
    environment.pop("PYTHONDONTWRITEBYTECODE", None)
    arguments = ["--workspace", str(workspace), "serve", "--no-browser", "--stop-on-stdin"]
    output = (tmp_path / "host-output.log").open("w", encoding="utf-8")
    bound = suite_bound(request)
    ends = time.monotonic() + bound

    def left():
        return max(1.0, ends - time.monotonic())

    with spawn.InteractiveSession(timeout=bound, stop_scope="tree") as process_owner:
        parent = process_owner.start(
            [_PYTHON, "-c", script, *arguments],
            stdin=subprocess.PIPE,
            stdout=output,
            stderr=subprocess.STDOUT,
            env=environment,
            cwd=tmp_path,
            creationflags=_FLAGS,
        )
        assert parent.stdin is not None
        ready, lines = threading.Event(), []
        finished = threading.Event()

        def read_ready():
            with (tmp_path / "host-output.log").open(encoding="utf-8") as stream:
                while not finished.is_set():
                    line = stream.readline()
                    if line:
                        lines.append(line)
                        if line.startswith("Loopback only."):
                            break
                    elif parent.poll() is not None:  # it ended: its lines say why
                        break
                    else:
                        finished.wait(0.05)
            ready.set()

        reader = threading.Thread(target=read_ready, daemon=True)
        reader.start()
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = ctypes.c_void_p
        owned = []

        def capture():
            for child in psutil.Process(parent.pid).children(recursive=True):
                handle = ctypes.c_void_p(kernel.OpenProcess(0x100001, False, child.pid))
                assert handle
                owned.append((child.pid, handle))

        try:
            assert ready.wait(left()), "".join(lines)
            assert lines and lines[-1].startswith("Loopback only."), "".join(lines)
            host = LocalResearchClient(workspace).activity(limit=1)["observer"]["host"]
            capture()
            assert host["pid"] in {pid for pid, _ in owned}
            parent.terminate()
            assert not parent.stdin.closed
            parent.communicate(input=b"", timeout=left())
            for _, handle in owned:
                assert kernel.WaitForSingleObject(handle, int(left() * 1000)) == 0
        finally:
            if not owned:
                with contextlib.suppress(psutil.NoSuchProcess):
                    capture()
            with contextlib.suppress(OSError):
                parent.terminate()
            if parent.poll() is None:
                parent.communicate(input=b"", timeout=left())
            for _, handle in owned:
                kernel.TerminateProcess(handle, 1)
                kernel.WaitForSingleObject(handle, 5000)
                kernel.CloseHandle(handle)
            parent.stdin.close()
            finished.set()
            reader.join(timeout=5)
            output.close()


def _attached_handle_journey(tmp_path, method, noninheritable, bound):
    stray = tmp_path / "unrelated"
    stray.write_bytes(b"unrelated")
    child = """
import _winapi, ctypes, json, msvcrt, os, sys
from ctypes import wintypes

current = _winapi.GetCurrentProcess()
probes = {"numeric": int(sys.argv[1])}
if sys.argv[2] == "True":
    probes["stdin"] = msvcrt.get_osfhandle(sys.stdin.fileno())
# Pin the candidates before opening the parent: opening new handles can reuse numbers.
candidates = {}
for name, handle in probes.items():
    try:
        candidates[name] = _winapi.DuplicateHandle(
            current, handle, current, 0, False, _winapi.DUPLICATE_SAME_ACCESS
        )
    except OSError as error:
        if error.winerror not in (6, 50):  # absent or an object that cannot be duplicated
            raise
        candidates[name] = None
parent = _winapi.OpenProcess(_winapi.PROCESS_DUP_HANDLE, False, int(sys.argv[3]))
try:
    original = _winapi.DuplicateHandle(
        parent, int(sys.argv[1]), current, 0, False, _winapi.DUPLICATE_SAME_ACCESS
    )
finally:
    _winapi.CloseHandle(parent)
try:
    compare = ctypes.WinDLL('kernelbase', use_last_error=True).CompareObjectHandles
    compare.argtypes, compare.restype = (wintypes.HANDLE, wintypes.HANDLE), wintypes.BOOL
    control = _winapi.DuplicateHandle(
        current, original, current, 0, False, _winapi.DUPLICATE_SAME_ACCESS
    )
    try:
        assert compare(original, control)  # duplicated original is detected
    finally:
        _winapi.CloseHandle(control)
    values = {
        name: bool(candidate is not None and compare(candidate, original))
        for name, candidate in candidates.items()
    }
finally:
    _winapi.CloseHandle(original)
    for candidate in candidates.values():
        if candidate is not None:
            _winapi.CloseHandle(candidate)
print(json.dumps(dict(stdin=sys.stdin.read(), stray=values)))
print('stderr-ok', file=sys.stderr)
"""
    program = f"""
import _winapi, msvcrt, os, subprocess, sys
from alphalattice.control.product_host.serving import attached_child
if sys.argv[3] == 'True':
    for kind in (-10, -11, -12):
        os.set_handle_inheritable(_winapi.GetStdHandle(kind), False)
call = subprocess.call if sys.argv[2] == 'legacy' else attached_child
with open(sys.argv[1], 'rb') as stray:
    handle = msvcrt.get_osfhandle(stray.fileno())
    os.set_handle_inheritable(handle, True)
    command = [sys.executable, '-c', {child!r}, str(handle), sys.argv[3], str(os.getpid())]
    raise SystemExit(call(command, env=dict(os.environ)))
"""
    return spawn.run(
        [sys.executable, "-c", program, str(stray), method, str(noninheritable)],
        input="owned-input\n",
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=bound,
        creationflags=_FLAGS,
    )


@pytest.fixture(scope="module")
def attached_handle_journeys(tmp_path_factory):
    """Observe each launch method and stream inheritance mode once."""

    @cache
    def journey(method, noninheritable, bound):
        return _attached_handle_journey(
            tmp_path_factory.mktemp("attached-handles"), method, noninheritable, bound
        )

    return journey


@WINDOWS
@pytest.mark.parametrize("method", ["legacy", "attached"])
@pytest.mark.parametrize("noninheritable", [False, True, "collision"])
def test_attached_child_preserves_streams_and_refuses_unrelated_handles(
    method, noninheritable, attached_handle_journeys, request
):
    """A real Windows launch inherits only its owned input and output streams."""
    result = attached_handle_journeys(method, bool(noninheritable), suite_bound(request))
    assert result.returncode == 0, result.stderr
    seen = json.loads(result.stdout)
    assert seen["stdin"] == "owned-input\n"
    probe = "stdin" if noninheritable == "collision" else "numeric"
    assert seen["stray"][probe] is False
    assert result.stderr == "stderr-ok\n"


IDLE_TIME = SimpleNamespace(ticks=0.0, wall=datetime(2026, 10, 9, tzinfo=UTC))
IDLE_CLOCK = ReplayClock(IDLE_TIME.wall, ticks=lambda: IDLE_TIME.ticks, wall=lambda: IDLE_TIME.wall)


def _wait_for_rest(door) -> None:
    """An answer reaches its caller before its request's scope ends, and the Host's own idle work
    may outlast that end: what follows reads a Host at rest, however slow the machine."""
    served = threading.Event()
    door.watch_foreground_idle(served.set)
    assert served.wait(10)
    with door._lock:
        assert door._lock.wait_for(lambda: not door._idle_busy(), 10)


def _trimmed(live) -> None:
    """The Host lets go of its stores. Idle work of its own may begin between its rest and the trim,
    which then refuses, and is asked again at the next rest as the launcher asks."""
    for _ in range(20):
        if live.trim_idle():
            return
        _wait_for_rest(live.dispatcher)
    pytest.fail("the Host never let go at rest")


@pytest.mark.parametrize(
    ("held", "stop_form", "selection"),
    [
        pytest.param(False, None, "default", id="idle"),
        pytest.param(True, None, "default", id="held"),
        pytest.param(False, None, "off", id="environment-off"),
        pytest.param(False, None, "legacy", id="legacy-off"),
        pytest.param(None, "awake", "attached", id="attached-default"),
        pytest.param(None, "bare", "flag", id="resident-flag-bare"),
        pytest.param(None, "null", "flag", id="resident-flag-null"),
        pytest.param(None, "awake", "flag", id="resident-flag-awake"),
        pytest.param(None, "bare", "environment", id="resident-environment-bare"),
        pytest.param(None, "null", "environment", id="resident-environment-null"),
        pytest.param(None, "awake", "environment", id="resident-environment-awake"),
    ],
)
@pytest.mark.parametrize("language", ["en", "zh"])
@pytest.mark.parametrize("live", [IDLE_CLOCK], indirect=True, ids=["idle-clock"])
def test_a_served_detached_host_expires_only_after_its_held_work_finishes(
    live, monkeypatch, capsys, held, stop_form, selection, language
):
    from alphalattice.control.observation_runtime.policy import PRODUCT_OPERATION_SCHEMA
    from alphalattice.control.observation_runtime.telemetry import process_metrics
    from alphalattice.control.product_host import serving as web_launcher
    from alphalattice.control.workspace_runtime.writer_lease import WorkspaceWriterLease
    from alphalattice.foundation.data_layer import recall
    from alphalattice.interface.local_application import cli, dispatcher, thin_cli
    from alphalattice.interface.local_application.activity import ActivityReadQuery
    from alphalattice.interface.local_application.client import LocalResearchClient
    from tests.portfolio_strategy_lab.host_requests import _json

    _wait_for_rest(live.dispatcher)  # the launcher's first wait is a Host's at rest
    origin = live.dispatcher._last_needed
    start = IDLE_TIME.ticks  # the shared replay clock never runs back: a case counts from here
    monkeypatch.setattr(IDLE_TIME, "wall", datetime.now(UTC) + timedelta(days=30))
    monkeypatch.setattr(dispatcher, "monotonic", lambda: origin + (IDLE_TIME.ticks - start))
    owner, ran = live.operations.automation, []
    unloaded = []
    unload = recall.close
    lease = live.session.writer_lease

    def mark_unload():
        unloaded.append(IDLE_TIME.ticks - start)
        unload()

    monkeypatch.setattr(recall, "close", mark_unload)
    monkeypatch.setattr(process_metrics, "resident_memory_pressure", lambda: False)
    if held:
        owner.hold(live.clock() + timedelta(hours=7), lambda: ran.append(1))

    class Timer:
        stopped, turn = False, 0

        def set(self):
            self.stopped = True

        def clear(self):
            self.stopped = False

        def is_set(self):
            return self.stopped

        def wait(self, seconds):
            if held is None:
                self.turn += 1
                if self.turn == 1:
                    assert 0 < seconds <= 120
                    IDLE_TIME.ticks += 120
                    return False
                if self.turn == 2:
                    assert seconds is not None and 0 < seconds <= 1680
                    assert not lease.held and not unloaded, seconds
                    IDLE_TIME.ticks += 1680
                    return False
                expected_wait = 1.0 if selection == "attached" and os.name == "nt" else None
                assert self.turn == 3 and seconds == expected_wait
                assert unloaded == [1800]
                assert not lease.held
                assert _json(live, "/api/session")["workspace_id"] == live.workspace_id
                assert lease.held
                ownership = contextlib.nullcontext()
                if stop_form != "awake":
                    _wait_for_rest(live.dispatcher)
                    IDLE_TIME.ticks += 120
                    _trimmed(live)
                    assert not lease.held
                    ownership = contextlib.closing(WorkspaceWriterLease.acquire(live.workspace))
                with ownership as other:
                    # Use the same authenticated exchange used by an explicit or replacing stop.
                    live.operations.stop_host = live.stop_host
                    caller = LocalResearchClient(live.workspace)
                    connection = caller.connection
                    caller.connection = replace(connection, token="a" * 32)
                    denied = caller.request({"operation": "HOST_STOP"})
                    assert denied["refused"] == "local_web.external_token_invalid"
                    assert not self.stopped
                    caller.connection = connection
                    document = {"operation": "HOST_STOP"}
                    if stop_form == "null":
                        document["task_id"] = None
                    answer = caller.request(document)
                    assert answer["status"] == "HOST_STOPPING"
                    assert self.stopped
                    if other is not None:
                        assert other.held and not lease.held
                    rows = live.activity.read(ActivityReadQuery(limit=200))["items"]
                    requested, returned = [
                        row["payload"]
                        for row in rows
                        if row["schema_kind"] == PRODUCT_OPERATION_SCHEMA
                        and row["payload"].get("operation") == "HOST_STOP"
                    ]
                    assert requested["phase"] == "REQUESTED" and returned["phase"] == "RETURNED"
                    assert requested["operation_ref"] == returned["operation_ref"]
                    assert returned["status"] == "HOST_STOPPING"
                return True
            assert seconds == 1
            if self.stopped:
                return True
            self.turn += 1
            assert self.turn <= (3 if held else 1), "idle.expiry_not_observed"
            IDLE_TIME.ticks += 7 * 3600 if held and self.turn == 2 else 901
            session = _json(live, "/api/session")
            assert session["workspace_id"] == live.workspace_manifest.workspace_id
            if held and self.turn == 2:
                owner.held_host.run_once()
                assert ran == [1]
            _wait_for_rest(live.dispatcher)
            return False

    if selection == "attached":
        monkeypatch.delenv(web_launcher.LAUNCH_KEY_VARIABLE, raising=False)
    else:
        monkeypatch.setenv(web_launcher.LAUNCH_KEY_VARIABLE, "controlled-child-key")
    monkeypatch.setattr(web_launcher, "threading", SimpleNamespace(Event=Timer))
    monkeypatch.setattr(type(live), "from_workspace", lambda *a, **k: live)
    monkeypatch.setattr(type(live), "start", lambda self: live.url)
    # The fixture supplies the session to the launcher; it is not a prior launch to reuse.
    monkeypatch.setattr(
        web_launcher, "connect_current_host", lambda *_a, **_kw: thin_cli.HostContact("ABSENT")
    )
    monkeypatch.delenv("ALPHALATTICE_HOST_RESIDENT", raising=False)
    if selection in {"off", "flag", "environment", "legacy"}:
        monkeypatch.setenv(
            "ALPHALATTICE_HOST_RESIDENT", "0" if selection in {"off", "flag"} else "1"
        )
    arguments = ["--lang", language, "--workspace", str(live.workspace), "serve", "--no-browser"]
    if selection == "flag":
        arguments.append("--resident")
    if selection == "legacy":
        arguments.append("--no-resident")
    assert cli.main(arguments, serve=web_launcher.main) == 0
    words = runtime_json("config/registries/messages.json")["entries"]["host.idle"]["words"]
    sentence = words["zh-CN" if language == "zh" else "en"].format(seconds=900)
    assert (sentence in capsys.readouterr().out) == (held is not None)
    if language == "zh":
        assert any("\u4e00" <= ch <= "\u9fff" for ch in sentence)
    assert live.clock.phase_metadata()["clock_drift"]
    assert ran == ([1] if held else [])
    assert live.session is None and live.web is None


_TURN = """
import ctypes, os, sys
if os.name == "nt":
    from __SELF_TEST_MODULE__ import _job
    k, job = _job(0x2800 if os.environ["ALPHALATTICE_TEST_JOB_MODE"] == "escaped" else 0x2000)
from alphalattice.control.product_host.composition.entry import main
result = main(sys.argv[1:])  # this CLI is inside the verified finite Job; only its Host escapes
if os.name == "nt" and result == 2:
    accounting = (ctypes.c_byte * 48)()
    assert k.QueryInformationJobObject(job, 1, accounting, 48, None)
    assert ctypes.c_uint32.from_buffer(accounting, 40).value == 1  # no held child before Job close
sys.exit(result)
""".replace("__SELF_TEST_MODULE__", __spec__.name if __spec__ else __name__)


def _end_turn_after(command: list[str], root: Path, temp: Path) -> str:
    """A finite real CLI parent owns a verified Job, or a POSIX group; it ends before Host work."""
    escaped = _can_escape()
    env = {
        **os.environ,
        **{n: str(temp) for n in ("TEMP", "TMP", "TMPDIR")},
        "PYTHONPATH": os.pathsep.join(
            (str(root), str(root / "src"), str(Path(sys.prefix) / "Lib/site-packages"))
        ),
        "ALPHALATTICE_TEST_JOB_MODE": "escaped" if escaped else "denied",
    }
    with spawn.InteractiveSession(timeout=180, stop_scope="root") as session:
        turn = session.start(
            [_PYTHON, "-c", _TURN, *command],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            env=env,
            start_new_session=sys.platform != "win32",
            creationflags=_FLAGS
            | (subprocess.CREATE_BREAKAWAY_FROM_JOB if escaped and os.name == "nt" else 0),
        )
        try:
            output, error = turn.communicate(timeout=180)
            session.check()
            assert turn.returncode == (0 if escaped else 2), error or output
            assert output, error
            return output
        finally:
            if sys.platform != "win32":
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(turn.pid, signal.SIGKILL)


@pytest.mark.parametrize("workspace_state", ["cp1252", "timeout", "attached", "invalid-residency"])
def test_a_detached_host_outlives_the_turn_that_started_it(
    tmp_path: Path, workspace_state: str, request, monkeypatch, capsys
) -> None:
    """A turn's end kills everything its launch started; the Host `serve --detach` started, on
    a new workspace or an initialized one, serves a later client until `host stop`, with its
    key in no log; a second launch is refused by name and leaves no log."""
    if workspace_state == "invalid-residency":
        from alphalattice.control.product_host import serving as web_launcher
        from alphalattice.control.product_host.composition import entry

        workspace = tmp_path / "new-workspace"
        monkeypatch.setenv("ALPHALATTICE_HOST_RESIDENT", "true")
        monkeypatch.setattr(
            web_launcher, "prepare_native_threads", lambda _: pytest.fail("Host startup reached")
        )
        arguments = ["--workspace", str(workspace), "--detach", "--no-browser"]
        for launch, selected in (
            (entry.main, [*arguments[:2], "serve", *arguments[2:]]),
            (web_launcher.main, arguments),
        ):
            assert launch(selected) == 2
            answer = json.loads(capsys.readouterr().out)
            assert answer["failure_code"] == "local_web.host_resident_invalid"
            assert "ALPHALATTICE_HOST_RESIDENT" in answer["detail"]
            assert not workspace.exists()
        publish_research_workspace_manifest(
            workspace, ResearchWorkspaceManifest.research_only("turn")
        )
        observe_starts(monkeypatch, lambda *a, **k: pytest.fail("on-demand Host spawned"))
        with pytest.raises(
            local_client.LocalResearchClientError, match=r"local_web\.host_resident_invalid"
        ):
            local_client.attached(workspace)
        return
    if workspace_state == "attached":
        from alphalattice.capabilities.domain_contracts import spawn
        from alphalattice.control.product_host import serving as web_launcher

        calls = []
        monkeypatch.setattr(spawn, "attached", lambda *a, **k: calls.append((a, k)) or 7)
        env = {"EXAMPLE": "value"}
        assert web_launcher.attached_child(["tool"], env=env) == 7
        assert calls == [
            (
                (["tool"],),
                {
                    "env": env,
                    "job_factory": web_launcher.ChildJob,
                    "process_kind": "attached_retrieval_host_child",
                },
            ),
        ]
        return
    if workspace_state == "timeout":
        from alphalattice.capabilities.domain_contracts import spawn
        from alphalattice.control.product_host import serving as web_launcher

        stopped, held = [], []

        def detached(*_args, inherit, **_kwargs):  # a Host that never serves holds its pipe end
            held.append(os.dup(inherit))
            return SimpleNamespace(pid=42)

        monkeypatch.setattr(spawn, "stop_tree", stopped.append)
        monkeypatch.setattr(spawn, "detached", detached)
        monkeypatch.setattr(web_launcher, "READY_SECONDS", 0)
        monkeypatch.setattr(web_launcher.tempfile, "tempdir", str(tmp_path))
        args = SimpleNamespace(workspace=tmp_path, no_browser=True, port=0, stop_on_stdin=False)
        assert web_launcher._detach(args) == 2
        answer = json.loads(capsys.readouterr().out)
        assert stopped == [42]
        os.close(held[0])  # as the stopped Host's end closes
        assert answer["detail"] == (
            "The Host did not become ready within 0 seconds and was stopped. "
            f"Its log is {next(tmp_path.glob('alphalattice-host-*.log'))}. "
            "Run alphalattice serve again."
        )
        return
    if workspace_state == "cp1252":
        from alphalattice.control.product_host import serving as web_launcher

        observe_starts(monkeypatch, lambda *a, **k: pytest.fail("output spawned"))
        data = BytesIO()
        args = SimpleNamespace(
            workspace=tmp_path, no_browser=True, no_resident=True, made=True, pid=1
        )
        launch = "Portfolio Research workspace: http://127.0.0.1:1/launch?key=k#follow=latest"
        token = web_launcher.ANSWER_LANGUAGE.set("zh")
        try:
            with TextIOWrapper(data, encoding="cp1252") as stream, redirect_stdout(stream):
                assert web_launcher._served(args, launch, args, tmp_path / "h") == 0
                expected = str(web_launcher.worded("host.idle")).format(seconds=900)
                printed = data.getvalue().decode("utf-8")
                assert expected in printed
            # the ready lines name one link, the launch link; STARTED names no bare address
            lines = printed.splitlines()
            assert lines[0].startswith("STARTED: a Host now serves ") and "://" not in lines[0]
            assert [w for line in lines for w in line.split() if "://" in w] == [launch.split()[-1]]

            from alphalattice.capabilities.domain_contracts import spawn
            from alphalattice.control.product_host.composition import local_web_session

            monkeypatch.delenv("PYTHONIOENCODING", raising=False)

            def start():
                print(expected, file=sys.stderr)

            def workbench_step(_environment):
                session.stop_host()
                return expected

            session = SimpleNamespace(
                start=start, stop=lambda **_: None, launch_url=launch.split()[-1], dispatcher=None
            )
            monkeypatch.setattr(
                local_web_session.LocalPortfolioWebSession,
                "from_workspace",
                lambda *_, **__: session,
            )
            monkeypatch.setattr(spawn, "route_warnings", lambda: None)
            monkeypatch.setattr(spawn, "held_memory", lambda: None)
            monkeypatch.setattr(web_launcher, "workbench_step", workbench_step)
            args.resident, args.port, args.stop_on_stdin = False, 0, False
            out_read, out_write = os.pipe()
            err_read, err_write = os.pipe()
            with os.fdopen(out_read, "rb") as out_pipe, os.fdopen(err_read, "rb") as err_pipe:
                with (
                    os.fdopen(out_write, "w", encoding="cp1252") as stdout,
                    os.fdopen(err_write, "w", encoding="cp1252") as stderr,
                    redirect_stdout(stdout),
                    redirect_stderr(stderr),
                ):
                    try:
                        assert web_launcher._serve(args, "a" * 16) == 0
                    except UnicodeEncodeError as error:
                        raise AssertionError("The redirected Host must write UTF-8") from error
                assert out_pipe.read().decode("utf-8").splitlines()[-1] == expected
                assert err_pipe.read().decode("utf-8").splitlines() == [expected]
        finally:
            web_launcher.ANSWER_LANGUAGE.reset(token)
        return
    import fnmatch

    import psutil

    monkeypatch.delenv("PYTHONIOENCODING", raising=False)
    from alphalattice.control.product_host.composition.entry import main
    from alphalattice.interface.local_application import client

    root = resolve_playpen_root(Path(__file__))
    budgets = runtime_json("config/registries/process-budgets.json")
    host_budget = budgets["kinds"]["host"]
    workspace = tmp_path / "workspace"
    if workspace_state == "initialized":
        manifest = ResearchWorkspaceManifest.research_only("turn")
        publish_research_workspace_manifest(workspace, manifest)

    connection = local_client.LocalResearchConnection.path(workspace)

    def stop_owned():
        if not connection.exists():
            return
        assert main(["--workspace", str(workspace), "host", "stop"]) == 0
        deadline = time.monotonic() + 60
        while connection.exists() and time.monotonic() < deadline:
            time.sleep(0.2)
        assert not connection.exists()

    request.addfinalizer(stop_owned)
    temp = tmp_path / "temp"
    temp.mkdir()
    lang = "zh" if workspace_state == "initialized" else "en"
    launch = [
        "--lang",
        lang,
        "--workspace",
        str(workspace),
        "serve",
        "--no-browser",
        "--detach",
        "--no-resident",
    ]
    launch[5:5] = ["--port", "0"]
    out = _end_turn_after(launch, root, temp)
    if out.startswith("{"):
        refusal = json.loads(out)
        assert refusal["failure_code"] == "local_web.detached_breakaway_denied"
        assert refusal["launch_context"] == {"win32_error": 5, "job_limit_flags": 0x2000}
        assert not connection.exists() and not list(temp.iterdir())
        return
    assert "Portfolio Research workspace:" in out and "outlives it" in out
    words = runtime_json("config/registries/messages.json")["entries"]["host.idle"]["words"]
    assert words["zh-CN" if lang == "zh" else "en"].format(seconds=900) in out
    started = out.splitlines()[0]  # plainly STARTED, with the workspace
    assert started.startswith("STARTED") and str(workspace.resolve()) in started
    # every link a launch prints is its launch link; the Host's bare address opens no session
    printed = [word for line in out.splitlines() for word in line.split() if "://" in word]
    assert printed and all("/launch?key=" in word for word in printed), out
    assert OPEN_THE_WORKBENCH not in out  # a person's serve: the agent's step stays in JSON
    key = out.split("key=", 1)[1].split("#", 1)[0]
    logs = list(temp.glob("alphalattice-host-*.log"))
    assert len(logs) == 1 and key not in logs[0].read_text(encoding="utf-8")
    reader = client.LocalResearchClient(workspace)
    address = reader.connection.url
    query = {"operation": "OPERATION_LIST", "schema_operation": "HOST_STOP"}
    assert "HOST_STOP" in reader.request(query).get("operation_fields", {})
    assert out.splitlines()[1].startswith("Portfolio Research workspace: " + address)
    second = json.loads(_end_turn_after(launch, root, temp))  # plainly ALREADY_SERVING
    assert second["status"] == "ALREADY_SERVING" and second["workspace"] in started
    assert "next_action" not in second and "address" not in second
    assert second["next_commands"][0].endswith("workbench link")
    assert list(temp.glob("alphalattice-host-*.log")) == logs
    tree = psutil.Process(int(out.split("(process ", 1)[1].split(")", 1)[0]))
    tree = [tree, *tree.children(recursive=True)]
    for process in tree:
        process.cpu_percent(None)
    time.sleep(0.9)  # an idle sample
    commit = sum(_private_bytes(process) for process in tree) / 2**30
    cpu = sum(process.cpu_percent(None) for process in tree)
    assert len(tree) <= host_budget["idle_processes"], [p.name() for p in tree]
    assert commit <= host_budget["idle_commit_gib"] and cpu <= host_budget["idle_cpu_percent"]
    assert _visible_windows({process.pid for process in tree}) == budgets["console_windows"]
    declared = [entry["pattern"] for entry in budgets["declared_temporary_files"]]
    written = [path.name for path in temp.iterdir()]
    assert all(any(fnmatch.fnmatch(name, d) for d in declared) for name in written), written
    assert sorted(path.name for path in tmp_path.iterdir()) == ["temp", "workspace"]
    stop_owned()
    _gone, alive = psutil.wait_procs(tree, timeout=host_budget["stopped_within_seconds"])
    assert not alive, [p.name() for p in alive]


class _ExitedHost:
    """The child a stubbed detached spawn returns: it has exited, as a Host that cannot serve."""

    pid = 4242
    returncode = 1
    stdin = None
    _handle = 0x4242  # the handle a Windows job proof reads

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        return self.returncode

    def terminate(self):
        pass


class _Heard:
    """A detached Host the launcher waits on: it writes ``words`` to its log as it ends,
    ``delay`` seconds into the wait."""

    pid = 4242

    def __init__(self, log: Path, words: str, delay: float = 0.0, *, exit_code: int = 1) -> None:
        self.log, self.words, self.delay, self.returncode = log, words, delay, None
        self.exit_code = exit_code

    def wait(self, timeout=None):
        time.sleep(self.delay)
        self.log.write_text(self.words, encoding="utf-8")
        self.returncode = self.exit_code
        return self.exit_code


@pytest.mark.proves("product_host.a_detached_launch_hears_its_host_on_its_ready_pipe")
@pytest.mark.parametrize(
    "end",
    [
        "byte",
        "exit",
        "silence",
        "lost",
        "late",
        "deadline",
        "observed",
        "held-same",
        "held-other",
        "held-unknown",
        "occupied-other",
        "extension-path",
    ],
)
def test_a_detached_launch_hears_its_host_on_the_ready_pipe(
    end, tmp_path, monkeypatch, capsys
) -> None:
    """requirement: a detached launch's wait ends on its Host's ready byte or end, at its bound
    only when the Host does neither; an ended Host is judged by the log it left at its end, and
    the serving check, or a losing start's check of the serving Host, has only what is left."""
    # A served start also relays its Host's line saying it observes its memory budget, and why.
    from alphalattice.control.product_host import serving as web_launcher

    if end in {"held-same", "held-other", "held-unknown", "occupied-other"}:
        _assert_held_root_reply(tmp_path, monkeypatch, capsys, end)
        return

    if end == "extension-path":
        path = "C:\\" + "fixture-private-directory\\" * 12 + "ducklake.duckdb_extension"
        text = f'_duckdb.IOException: IO Error: Extension "{path}" could not be loaded'
        log = tmp_path / "host.log"
        log.write_text(text, encoding="utf-8")
        child = _Heard(log, text)
        child.returncode = 1
        assert web_launcher._failed_start(tmp_path, child, text, log) is (
            web_launcher.HostStartOutcome.REFUSED
        )
        answer = json.loads(capsys.readouterr().out)
        assert (answer["failure_code"], answer["cause"], answer["next_action"]) == (
            "local_web.detached_host_exited",
            "EXTENSION_PATH_TOO_LONG",
            "SET_SHORT_UV_TOOL_DIR_THEN_REINSTALL",
        )
        assert answer["host_log"] == str(log) and log.read_text(encoding="utf-8") == text
        assert (
            "UV_TOOL_DIR" in answer["detail"]
            and "fixture-private-directory" not in answer["detail"]
        )
        return

    reader, writer = os.pipe()
    log = tmp_path / "host.log"
    log.write_text("", encoding="utf-8")

    def host() -> None:
        if end in {"byte", "deadline", "observed"}:
            os.write(writer, b"1")
        if end != "silence":
            os.close(writer)

    timer = threading.Timer({"lost": 0.0, "late": 0.0, "deadline": 0.6}.get(end, 0.2), host)
    timer.start()
    began = time.monotonic()
    if end in {"byte", "exit", "silence"}:
        said = web_launcher._ready(reader, 0.6 if end == "silence" else 30.0)
        assert said == {"byte": b"1", "exit": b""}.get(end)
    else:
        monkeypatch.setattr(web_launcher, "READY_SECONDS", 1.0)
        monkeypatch.setattr(web_launcher.spawn, "stop_tree", lambda *_a, **_k: None)
        asked: list[float] = []

        class _Client:
            def __init__(self, _workspace, timeout):
                asked.append(timeout)

            def request(self, _body, timeout=None):
                asked.extend([] if timeout is None else [timeout])
                return {"operation_fields": {"HOST_STOP": {}}} if end == "observed" else {}

            def activity(self, limit):
                raise local_client.LocalResearchClientError("local_client.service_not_running")

        launch = "Portfolio Research workspace: http://127.0.0.1:1/"
        words = runtime_json("config/registries/messages.json")["entries"]
        observed = words["host.memory_observed"]["words"]["zh-CN"].format(
            reason="spawn.cgroup_admission_unproved: no user cgroup manager"
        )
        if end in {"deadline", "observed"}:
            log.write_text(f"{launch}\nLoopback only.\n{observed}\n", "utf-8")
        if end != "lost":
            monkeypatch.setattr(local_client, "LocalResearchClient", _Client)
        if end == "late":

            def not_serving(_workspace, seconds):
                asked.append(seconds)
                return web_launcher.HostContact("ABSENT")

            monkeypatch.setattr(web_launcher, "connect_current_host", not_serving)
        # A late loser waits out most of the window before it ends with its lease line.
        lost = _Heard(log, "workspace_runtime.writer_already_owned\n", 0.6 * (end == "late"))
        arguments = SimpleNamespace(workspace=tmp_path, port=0, no_browser=True, made=False)
        served = web_launcher._heard_from(arguments, lost, reader, log, "k")
        out = capsys.readouterr().out
        assert served == (0 if end == "observed" else 2), out
        answer = {} if end == "observed" else json.loads(out)
        if end == "observed":  # it serves: its launch line and its memory line are relayed
            assert out.splitlines()[1:3] == [launch, observed], out
        elif end == "lost":  # read after its end: the serving Host is verified, not called exited
            assert answer["failure_code"] == "local_web.serving_host_unverified", answer
        elif end == "late":  # it ended 0.6 s into a 1 s deadline: its check had what was left
            assert answer["failure_code"] == "local_web.serving_host_unverified", answer
            assert asked and max(asked) <= 0.5, asked
            capsys.readouterr()
            assert web_launcher._failed_start(tmp_path, lost, lost.words, log, 0.0) == 2
            spent = json.loads(capsys.readouterr().out)  # nothing left: unverified, nothing checked
            assert spent["cause"] == "local_web.detached_host_not_ready" and len(asked) == 1, spent
        else:  # deadline: the byte came 0.6 s into a 1 s deadline; the check had what was left
            assert answer["failure_code"] == "local_web.detached_host_not_ready", answer
            assert asked and max(asked) <= 0.5, asked
    elapsed = time.monotonic() - began
    timer.join(5)
    if end == "silence":
        os.close(writer)  # the stopped Host's end
    tick = time.get_clock_info("monotonic").resolution  # Windows' is about 16 ms
    assert elapsed < 10 and (end != "silence" or elapsed >= 0.6 - tick), elapsed


def _assert_held_root_reply(tmp_path, monkeypatch, capsys, end):
    """A held root names the authenticated Host even when it serves another workspace, whichever
    refusal the timing gives the losing start: the data-root lock's or the writer lease's."""
    from alphalattice.control.product_host import serving as web_launcher

    same_workspace = end == "held-same"
    serving = tmp_path / "serving"
    requested = serving if same_workspace else tmp_path / "requested"
    address = "http://127.0.0.1:41871/"
    closed = []

    def contact(workspace, _seconds, *, mode=None):
        assert mode == ("held" if end.startswith("held") else None)
        if end == "held-unknown":
            return web_launcher.HostContact("ABSENT")
        return web_launcher.HostContact(
            "SERVING" if workspace == serving else "OCCUPIED",
            {"workspace": str(serving), "url": address},
            SimpleNamespace(close=lambda: closed.append(True)) if workspace == serving else None,
            None if workspace == serving else "data_layer.host_running",
        )

    monkeypatch.setattr(web_launcher, "connect_current_host", contact)
    log = tmp_path / "host.log"
    refused = {"failure_code": "data_layer.host_running", "detail": "another Host holds this root"}
    host = (
        _Heard(log, json.dumps(refused), exit_code=2)
        if end.startswith("held")
        else _Heard(log, "workspace_runtime.writer_already_owned\n")
    )
    host.wait()
    assert web_launcher._failed_start(requested, host, host.words, log) is (
        web_launcher.HostStartOutcome.REUSED
        if same_workspace
        else web_launcher.HostStartOutcome.REFUSED
    )
    answer = json.loads(capsys.readouterr().out)
    if end == "held-unknown":  # it may be this project's own, still starting: never one to close
        assert answer["next_action"].startswith("SEND_THE_SAME_REQUEST_AGAIN")
        assert answer["detail"].startswith("Send the same request once more")
        assert "stop" not in json.dumps(answer) and "close" not in json.dumps(answer)
        return
    # the printed answer names no bare address; this workspace's reuse names its fresh-link command
    assert "://" not in json.dumps(answer)
    assert Path(answer["workspace"]).resolve() == serving.resolve()
    assert [c.endswith("workbench link") for c in answer.get("next_commands", [])] == (
        [True] if same_workspace else []
    )
    way_out = None if same_workspace else "USE_THE_SERVING_HOST_OR_NAME_A_FRESH_DATA_ROOT"
    assert answer.get("next_action") == way_out
    assert closed == ([True] if same_workspace else [])
    if not same_workspace:
        assert answer["failure_code"] == refused["failure_code"]
        # the holder may be an older build of this very workspace, and nobody asked to stop it
        assert "stop" not in json.dumps(answer) or end == "occupied-other"


def _detached_spawns(monkeypatch, escape: str, *, real: bool) -> SimpleNamespace:
    """Record the launcher's detached spawns, and fake Windows' job reads for the escape.

    A real spawn is kept only where a real Host must run; elsewhere an exited stand-in returns.
    """
    from alphalattice.control.product_host import serving as web_launcher

    record = SimpleNamespace(spawned=[], flags=[], fault_handlers=[], outputs=None)

    def spawn(native, *args, **kwargs):
        if web_launcher.LAUNCH_KEY_VARIABLE not in kwargs.get("env", {}):
            return native(*args, **kwargs)  # any other child runs as it would
        if "alphalattice.control.product_host.composition.web_launcher" in args[0]:
            record.fault_handlers.append(kwargs["env"].get("PYTHONFAULTHANDLER"))
        if record.outputs is not None:
            record.outputs.callback(os.close, os.dup(kwargs["stdout"].fileno()))
        record.flags.append(kwargs.get("creationflags", 0))
        if real:
            # Started without breakaway: a runner whose Job forbids it still owns the child.
            kwargs["creationflags"] = record.flags[-1] & ~getattr(
                subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0
            )
            record.spawned.append(native(*args, **kwargs))
        else:
            record.spawned.append(_ExitedHost())
        return record.spawned[-1]

    observe_starts(monkeypatch, spawn)
    if os.name == "nt":

        def proof(_child, _job, inside):
            inside._obj.value = (
                escape == "denied" or not record.flags[-1] & subprocess.CREATE_BREAKAWAY_FROM_JOB
            )
            return escape != "unproven"

        real_kernel = ctypes.WinDLL("kernel32", use_last_error=True)

        def limits(job, kind, output, size, length):
            if job is not None:  # an owner's own Job (spawn's accounting): the real kernel answers
                query = real_kernel.QueryInformationJobObject
                query.argtypes = getattr(limits, "argtypes", None)
                query.restype = getattr(limits, "restype", ctypes.c_int)
                return query(job, kind, output, size, length)
            output._obj.BasicLimitInformation.LimitFlags = 0x2000
            return escape != "unproven"

        class Kernel:
            """The caller's own Job reads faked for the escape; every other call is the real
            kernel's, so an owner that makes its own Job (the shared spawn) still can."""

            IsProcessInJob = staticmethod(proof)
            QueryInformationJobObject = staticmethod(limits)

            def __getattr__(self, name: str) -> object:
                return getattr(real_kernel, name)

        kernel = Kernel()
        monkeypatch.setattr(ctypes, "WinDLL", lambda *_a, **_k: kernel)
        monkeypatch.setattr(ctypes, "get_last_error", lambda: 87 if escape == "unproven" else 0)
    return record


@pytest.mark.parametrize("escape", ["escaped", "denied", "unproven"])
@pytest.mark.parametrize("lang", ["en", "zh"])
@pytest.mark.parametrize("panel_host", [None, "claude-code", "codex", "opencode"])
def test_a_detached_launch_refuses_what_it_cannot_serve(
    tmp_path, monkeypatch, capsys, escape, lang, panel_host, native_host_services, request
):
    """Detached refusals keep ownership checks and offer the agent panel before a person act."""
    from alphalattice.control.product_host import serving as web_launcher
    from alphalattice.interface.local_application import retrieval_environment
    from alphalattice.interface.local_application.cli import main

    monkeypatch.setattr(
        retrieval_environment, "declared_environment", lambda: tmp_path / "retrieval-runtime"
    )
    # Every Windows start reads its own token; this holder's Windows calls are fakes, so the
    # token reads clean here unless a case says otherwise (the real reading is the spawn
    # contract's).
    monkeypatch.setattr(web_launcher.spawn, "sandboxed_token", lambda: False)
    monkeypatch.setenv("ALPHALATTICE_TERMINAL_PANEL_HOST", panel_host or "")
    if panel_host == "opencode":  # an app with no panel, which keeps a command of its own running
        monkeypatch.setenv(AGENT_HOSTS[panel_host].session_variable, "one-session")
    for name in ("TEMP", "TMP", "TMPDIR"):
        monkeypatch.setenv(name, str(tmp_path))
    monkeypatch.setattr(web_launcher.tempfile, "tempdir", None)
    monkeypatch.delenv("PYTHONFAULTHANDLER", raising=False)
    # one row starts the real Host a detached launch exits from; the others stand in for it
    real = (escape, lang, panel_host) == ("escaped", "en", None)
    spawns = _detached_spawns(monkeypatch, escape, real=real)
    taken = tmp_path / "taken"
    taken.mkdir()
    (taken / "stray.txt").write_text("not a workspace", encoding="utf-8")
    beside = taken / "workspaces" / "my-research"
    beside.mkdir(parents=True)
    (beside / "research-workspace.json").write_text("{}", encoding="utf-8")
    launch = ["--lang", lang, "--workspace", str(taken), "serve"]
    launch.extend(["--port", "0", "--no-browser", "--detach"])
    # An unreadable preflight refuses before launch and names how to recover.
    with monkeypatch.context() as unreadable:
        unreadable.setattr(
            web_launcher,
            "holds_foreign_files",
            lambda _: (_ for _ in ()).throw(PermissionError("denied")),
        )
        assert main(launch, serve=web_launcher.main) == 2
        refused = json.loads(capsys.readouterr().out)
        assert refused["failure_code"] == "local_web.service_not_started"
        assert refused["next_action"] == "RESTORE_WORKSPACE_ACCESS"
        assert str(taken) in refused["detail"] and not spawns.flags
    # A folder can become unreadable after the foreign-file check, before discovery.
    with monkeypatch.context() as unreadable:
        unreadable.setattr(web_launcher, "holds_foreign_files", lambda _: True)
        unreadable.setattr(
            Path, "resolve", lambda *_a, **_k: (_ for _ in ()).throw(PermissionError("denied"))
        )
        assert web_launcher._workspace_refusal(taken) == 2
        refused = json.loads(capsys.readouterr().out)
        assert refused["failure_code"] == "local_web.service_not_started"
        assert refused["next_action"] == "RESTORE_WORKSPACE_ACCESS" and not spawns.flags
    # A folder whose Host left its connection record is the launch's to read: it may serve it.
    record = local_client.LocalResearchConnection.path(taken)
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text("{}", encoding="utf-8")
    assert web_launcher._workspace_refusal(taken) is None
    record.unlink()
    # A folder no Host can serve is named before any launch, with no command that could not work.
    foreign_budget = taken / "runtime/execution/cpu-budget.json"
    foreign_budget.parent.mkdir(parents=True, exist_ok=True)
    foreign_budget.write_text("not a CPU budget", encoding="utf-8")
    assert main(launch, serve=web_launcher.main) == 2
    refused = json.loads(capsys.readouterr().out)
    assert refused["failure_code"] == "research_workspace.nonempty_manifest_absent"
    assert refused["workspaces"] == [str(beside.resolve())]
    assert "terminal_command" not in refused and not spawns.flags
    if real:
        from alphalattice.control.product_host.composition import entry

        assert main(launch, serve=entry.serve) == 2
        assert json.loads(capsys.readouterr().out) == refused

        import sqlite3

        from alphalattice.foundation.data_layer import history
        from tests.portfolio_strategy_lab.cli_support import SCRIPT, cli_environment

        legacy = tmp_path / "earlier"
        legacy.mkdir()
        manifest = legacy / "research-workspace.json"
        manifest.write_text('{"manifest_schema":"research-workspace-manifest"}', encoding="utf-8")
        data = tmp_path / "earlier-data"
        log = data / "machine" / "log.sqlite"
        log.parent.mkdir(parents=True)
        with contextlib.closing(sqlite3.connect(log)) as database:
            database.execute("PRAGMA user_version = 16")  # the 0.2.9 archive
            database.execute("PRAGMA journal_mode = WAL")
        before = manifest.read_bytes(), log.read_bytes()
        command = ["--workspace", str(legacy), "serve", "--no-browser"]
        result = spawn.run(
            [sys.executable, str(SCRIPT), *command, "--detach"],
            env={**cli_environment(), "ALPHALATTICE_DATA_ROOT": str(data)},
            capture_output=True,
            text=True,
            timeout=suite_bound(request),
        )
        assert result.returncode == 2, result.stderr
        refused = json.loads(result.stdout)
        assert refused["failure_code"] == "research_workspace.manifest_before_blake3"
        assert refused["next_action"] == "START_A_NEW_WORKSPACE"
        assert "fresh data root" in refused["detail"]
        assert (manifest.read_bytes(), log.read_bytes()) == before
        with history.own_root(data):
            # The machine root refuses before an empty workspace can be initialized.
            assert main(["--workspace", str(tmp_path / "fresh"), "serve"], serve=entry.serve) == 2
        refused = json.loads(capsys.readouterr().out)
        assert refused["failure_code"] == "data_layer.schema_mismatch"
        assert refused["next_action"] == "USE_THE_ORIGINAL_RELEASE_OR_START_A_FRESH_DATA_ROOT"
        assert "fresh data root" in refused["detail"]
        assert list(legacy.iterdir()) == [manifest]
        assert list(data.iterdir()) == [log.parent] and list(log.parent.iterdir()) == [log]
        assert log.read_bytes() == before[1] and not (tmp_path / "fresh").exists()

        relocating = tmp_path / "relocating"
        gone = tmp_path / "gone"
        workspace_manifest = ResearchWorkspaceManifest.research_only("relocating").model_copy(
            update={"data_root": str(gone)}
        )
        saved = publish_research_workspace_manifest(relocating, workspace_manifest)
        original = saved.read_bytes()
        location = ["--workspace", str(relocating)]

        # A root moved in among the workspaces, as the guide lays them out, is refused by name.
        among = tmp_path / "workspaces" / "my-research"
        listed = publish_research_workspace_manifest(among, workspace_manifest)
        kept = listed.read_bytes()
        with history.own_root(among.parent / ".alphalattice-data"):
            assert entry.main(["--workspace", str(among), "schema", "show", "WORKSPACE_SHOW"]) == 2
        refused = json.loads(capsys.readouterr().out)
        assert refused["failure_code"] == "research_workspace.data_root_among_workspaces"
        assert refused["recorded_data_root"] == str(gone)
        assert listed.read_bytes() == kept

        with history.own_root(data):
            assert entry.main([*location, "serve", "--no-browser"]) == 2
        refused = json.loads(capsys.readouterr().out)
        assert refused["failure_code"] == "data_layer.schema_mismatch"
        assert saved.read_bytes() == original

        replacement = tmp_path / "replacement"
        with history.own_root(replacement):
            assert entry.main([*location, "schema", "show", "WORKSPACE_SHOW"]) == 0
        capsys.readouterr()
        moved = json.loads(saved.read_bytes())
        assert moved["data_root"] == str(replacement.resolve())
        assert moved["manifest_hash"] == workspace_manifest.manifest_hash

        replacement.mkdir(exist_ok=True)
        chinese = ["--lang", "zh", *location, "workspace", "show"]
        conflict = "research_workspace.data_root_conflict"
        missing = "research_workspace.data_root_missing"
        messages = runtime_json("config/registries/messages.json")["entries"]
        with monkeypatch.context() as command:

            def invoke(line, *, forwarded):
                command.setattr(sys, "argv", ["alphalattice", *line])
                return entry.main() if forwarded else entry.main(line)

            for forwarded in (False, True):
                with history.own_root(tmp_path / "conflicting"):
                    plain = [*chinese[:-2], "schema", "show", "WORKSPACE_SHOW"]
                    assert invoke(plain, forwarded=forwarded) == 2  # inherited, as named
                    inherited = json.loads(capsys.readouterr().out)
                    wrong = ["--data-root", str(tmp_path / "conflicting"), *chinese]
                    assert invoke(wrong, forwarded=forwarded) == 2
                refused = json.loads(capsys.readouterr().out)
                assert inherited["failure_code"] == refused["failure_code"]
                assert refused["failure_code"] == conflict
                assert refused["recorded_data_root"] == str(replacement)
                assert "required_options" not in refused
                expected = messages[conflict + ".detail"]["words"]["zh-CN"]
                assert refused["detail"] == expected.format(
                    root=replacement, option="`--workspace`"
                )
                replacement.rmdir()
                command.delenv("ALPHALATTICE_DATA_ROOT", raising=False)
                assert invoke(chinese, forwarded=forwarded) == 2
                refused = json.loads(capsys.readouterr().out)
                assert refused["failure_code"] == missing
                assert refused["detail"] == messages[missing + ".detail"]["words"]["zh-CN"].format(
                    root=replacement, option="--data-root <absolute-folder>"
                )
                replacement.mkdir()
    foreign_budget.unlink()
    with monkeypatch.context() as escaping:
        escaping.setattr(
            web_launcher,
            "connection_path",
            lambda _: (_ for _ in ()).throw(ValueError("escapes")),
        )
        assert web_launcher._workspace_refusal(taken) is None
    (taken / "research-workspace.json").write_text("not a manifest", encoding="utf-8")
    with contextlib.ExitStack() as outputs:
        if sys.platform == "win32" and (escape, lang, panel_host) == ("denied", "en", None):
            spawns.outputs = outputs
            outputs.callback(setattr, spawns, "outputs", None)
        try:
            assert main(launch, serve=web_launcher.main) == 2
        except PermissionError as failure:
            pytest.fail(f"The refused launch obscured its answer: {failure}", pytrace=False)
    exited = json.loads(capsys.readouterr().out)
    if escape == "escaped" or os.name != "nt":
        assert exited["failure_code"] == "local_web.detached_host_exited"
        log = Path(exited["detail"].rsplit(": ", 1)[1])  # the log the refusal names
        assert "research_workspace." in log.read_text() if real else log.is_file()
        if real and os.name == "nt":
            probe = "import ctypes; print(bool(ctypes.windll.kernel32.GetConsoleWindow()))"
            host = f"import subprocess, sys; subprocess.run([sys.executable, '-c', {probe!r}])"
            log = tmp_path / "probe.log"
            with log.open("wb") as written:
                child = web_launcher._spawn_detached([_PYTHON, "-c", host], written, "k")
            assert child.wait(timeout=60) == 0
            assert log.read_text(encoding="utf-8").split() == ["False"]
            from alphalattice.kernel.config import Change, override

            def premature():
                raise AssertionError("The gated child entered serving after EOF")

            handoff = dict.fromkeys(
                (web_launcher.LAUNCH_KEY_VARIABLE, web_launcher.READY_VARIABLE), "73"
            )
            with override(Change("detached-child", handoff)), monkeypatch.context() as patch:
                patch.setattr(web_launcher, "served_process", premature)
                patch.setattr(sys, "stdin", StringIO(""))
                args = ["--workspace", str(taken)]
                status = web_launcher.main(
                    args, own_process_tree=True, native_threads_prepared=True
                )
                assert status == 2
    else:
        assert exited["failure_code"] == "local_web.detached_breakaway_denied"
        assert exited["launch_context"] == {
            "win32_error": 87 if escape == "unproven" else 0,
            "job_limit_flags": None if escape == "unproven" else 0x2000,
        }
        context_schema = runtime_json("config/registries/refusals.json")["entries"][
            exited["failure_code"]
        ]["launch_context_schema"]
        assert sorted(exited["launch_context"]) == sorted(context_schema["required"])
        panel, by_app = panel_host == "claude-code", panel_host == "opencode"
        message_id = "host.start.breakaway_denied" + (
            ".app" if by_app else ".panel" if panel else ""
        )
        assert exited["message_id"] == message_id
        words = runtime_json("config/registries/messages.json")["entries"][message_id]["words"]
        way = AGENT_HOSTS["opencode"].serve
        assert exited["detail"] == words["zh-CN" if lang == "zh" else "en"].format(way=way)
        routes = exited.get("terminal_routes", [])
        told = {r["next_action"]: r["who_decides"] for r in routes}
        person = "SERVE_FROM_A_PERSON_OWNED_TERMINAL"
        if by_app:  # its one way is the app's own, by the command that stays attached
            assert told == {"SERVE_AS_A_BACKGROUND_COMMAND_OF_THE_APP": "AGENT"}
        else:
            assert told == {"SERVE_FROM_THE_HOST_TERMINAL_PANEL": "AGENT", person: "PERSON"}
        assert exited["next_action"] == (routes[0]["next_action"] if by_app or panel else person)
        assert all(r["command_field"] == "terminal_command" for r in routes)
        command = exited["terminal_command"]
        assert command[1:] == (launch[:-1] if by_app else launch)
        assert Path(command[0]).stem.casefold() == "alphalattice"
        resolved = shutil.which(command[0])
        assert resolved and Path(resolved).is_file()
        assert "terminal_environment" not in exited
        if escape == "denied" and lang == "en" and panel_host == "codex":
            from alphalattice.control.product_host.composition import entry
            from alphalattice.control.product_host.composition.research_workspace import (
                initialize_research_workspace,
            )
            from alphalattice.foundation.data_layer import history
            from alphalattice.interface.local_application import native_setup
            from alphalattice.kernel.config import DATA_ROOT_ENV

            marker = native_setup.ROOT / ".codex" / native_setup.PROJECT_DECLARATION_NAME

            def deny_declaration(*_args):
                raise PermissionError(13, "sandbox fixture", str(marker))

            monkeypatch.setattr(native_setup, "declare_project", deny_declaration)
            configured = native_setup._configure("codex", taken)
            assert configured["next_commands"]["serve"] == exited["terminal_command"]

            fresh = tmp_path / "unbound"
            selected = tmp_path / "selected data"
            terminal_default = tmp_path / "terminal default"
            manifest = fresh / "research-workspace.json"
            with monkeypatch.context() as terminal:
                terminal.setattr(entry, "serve", web_launcher.main)
                with history.own_root(terminal_default):
                    assert (
                        entry.main(
                            [
                                "--data-root",
                                str(selected),
                                "--workspace",
                                str(fresh),
                                "serve",
                                "--no-browser",
                                "--detach",
                            ]
                        )
                        == 2
                    )
                handoff = json.loads(capsys.readouterr().out)
                assert handoff["failure_code"] == exited["failure_code"]
                assert not manifest.exists()
                retry = handoff["terminal_command"]
                assert "--data-root" not in retry
                environment = handoff.get("terminal_environment", {})

                def initialize(arguments: list[str]) -> int:
                    workspace = Path(arguments[arguments.index("--workspace") + 1])
                    initialize_research_workspace(workspace)
                    return 0

                terminal.setattr(entry, "serve", initialize)
                with history.own_root(Path(environment.get(DATA_ROOT_ENV, terminal_default))):
                    assert entry.main(retry[1:]) == 0
            assert json.loads(manifest.read_text("utf-8"))["data_root"] == str(selected.resolve())
            assert environment == {DATA_ROOT_ENV: str(selected.resolve())}
            assert "terminal_environment" in handoff["detail"]

            from alphalattice.kernel.config import Change, override

            implicit = []

            def implicit_launch(command, **settings):
                implicit.append((command, settings.get("env") or {}))
                printed, diagnostics = StringIO(), StringIO()
                with (
                    override(Change("implicit-launch", settings.get("env") or {})),
                    redirect_stdout(printed),
                    contextlib.redirect_stderr(diagnostics),
                ):
                    status = entry.main(command[command.index("-m") + 2 :])
                return subprocess.CompletedProcess(
                    command, status, printed.getvalue().encode(), diagnostics.getvalue().encode()
                )

            with monkeypatch.context() as codex_start:
                codex_start.setenv("CODEX_THREAD_ID", "test-codex-session")
                codex_start.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
                codex_start.delenv(DATA_ROOT_ENV)  # the shell names no root beside the recorded one
                codex_start.setattr(entry, "serve", web_launcher.main)
                codex_start.setattr(subprocess, "run", implicit_launch)
                selected.mkdir(exist_ok=True)
                address = ["--workspace", str(fresh)]
                assert entry.main([*address, "serve", "--detach", "--no-browser"]) == 2
                explicit = json.loads(capsys.readouterr().out)
                assert explicit["failure_code"] == "local_web.host_start_in_agent_sandbox"
                assert explicit["next_action"] == "SERVE_WITH_THE_MCP_TOOL"
                # A workspace that records its root names no other.
                assert explicit["mcp_tool"] == {
                    "server": "alphalattice",
                    "name": "serve_workspace",
                    "arguments": {"workspace": str(fresh.resolve())},
                }
                assert explicit["data_root"] == str(selected.resolve())
                assert "terminal_command" not in explicit
                messages = runtime_json("config/registries/messages.json")["entries"]
                assert explicit["detail"] == messages["host.start.codex_mcp"]["words"]["en"]
                # An attached serve, and a request's implicit start, are refused alike.
                assert entry.main([*address, "serve", "--no-browser"]) == 2
                assert json.loads(capsys.readouterr().out) == explicit
                request_line = [*address, "activity", "list"]
                assert entry.main(request_line) == 2
                assert json.loads(capsys.readouterr().out) == explicit
                codex_start.setattr(sys, "argv", ["alphalattice", *request_line])
                assert entry.main() == 2
                assert json.loads(capsys.readouterr().out) == explicit
                # An app without that server is given the start to run outside its sandbox.
                with monkeypatch.context() as other_app:
                    other_app.delenv("CODEX_THREAD_ID")
                    other_app.setenv("DSH_SESSION_ID", "test-other-app")
                    other_app.setattr(web_launcher.spawn, "sandboxed_token", lambda: True)
                    assert entry.main([*address, "serve", "--detach", "--no-browser"]) == 2
                own = json.loads(capsys.readouterr().out)
                assert own["failure_code"] == explicit["failure_code"]
                assert own["next_action"] == "SERVE_FROM_A_PERSON_OWNED_TERMINAL"
                assert own["detail"] == messages["host.start.agent_sandbox"]["words"]["en"]
                given = own["terminal_command"]
                assert given[given.index("--workspace") + 1] == str(fresh.resolve())
                assert "--detach" in given and "mcp_tool" not in own
                # The MCP server's start passes the gate and launches its Host held.
                launches = []

                def launch(command, *_args, held, env, **_settings):
                    launches.append((held, command, env))
                    raise PermissionError("local_web.detached_breakaway_denied")

                from alphalattice.interface.local_application.thin_cli import serve_held

                with monkeypatch.context() as held_start:
                    held_start.setattr(web_launcher.spawn, "detached", launch)
                    implicit.clear()
                    serve_held(fresh, port=8123, resident=True)
                    # One that may leave is launched to leave, and held only once Windows denies
                    # it: the system decides, whichever the app.
                    with monkeypatch.context() as other_app:
                        other_app.delenv("CODEX_THREAD_ID")
                        serve_held(fresh, may_leave=True)
                    assert [held for held, *_ in launches] == [True, False, True]
                    del launches[1:]
                    assert DATA_ROOT_ENV in implicit.pop()[1]  # its own process's, as a terminal's
                    # A held start whose own process token reads as a sandbox's is refused
                    # before any launch, whatever its caller set.
                    held_start.setattr(web_launcher.spawn, "sandboxed_token", lambda: True)
                    status, printed = serve_held(fresh)
                ((held, command, environment),) = launches
                # Both interpreters run isolated, on no inherited PYTHON* or data-root variable;
                # the Host's import path is the installation's own source root alone.
                source = resolve_playpen_root(Path(__file__)) / "src"
                assert held and command[1:5] == ["-I", "-X", "faulthandler", "-c"]
                assert f"sys.path.insert(0, {str(source)!r})" in command[5]
                for started, given in (*implicit, (command, environment)):
                    assert "-I" in started and "-P" not in started
                    assert not [name for name in given if name.upper().startswith("PYTHON")]
                assert all(DATA_ROOT_ENV not in given for _, given in implicit)
                assert command[command.index("--port") + 1] == "8123" and "--resident" in command
                assert json.loads(printed)["failure_code"] == explicit["failure_code"]
                # A serving entry reads its own token too, whatever its launch key says.
                with monkeypatch.context() as serving_entry:
                    serving_entry.setattr(web_launcher.spawn, "sandboxed_token", lambda: True)
                    # The Host's instance is drawn just before it serves.
                    serving_entry.setattr(
                        web_launcher.secrets,
                        "token_hex",
                        lambda *_a: pytest.fail("a sandbox's Host served"),
                    )
                    with override(Change("serving", {web_launcher.LAUNCH_KEY_VARIABLE: "key"})):
                        assert web_launcher.main([*address, "--no-browser"]) == 2
                assert (
                    json.loads(capsys.readouterr().out)["failure_code"]
                    == (explicit["failure_code"])
                )
                # The refusal keeps the launch's own settings for the retry, residency both ways.
                for settings, named in (
                    (["--no-resident", "--port", "8123"], {"port": 8123, "no_resident": True}),
                    (["--resident"], {"resident": True}),
                ):
                    assert (
                        entry.main([*address, "serve", "--detach", "--no-browser", *settings]) == 2
                    )
                    assert json.loads(capsys.readouterr().out)["mcp_tool"]["arguments"] == {
                        "workspace": str(fresh.resolve()),
                        **named,
                    }
                codex_start.chdir(tmp_path)
                codex_start.delenv(DATA_ROOT_ENV, raising=False)
                new_workspace = tmp_path / "workspaces" / "new"
                with override(Change("codex-fixture", {DATA_ROOT_ENV: None})):
                    assert (
                        entry.main(
                            ["--workspace", str(new_workspace), "serve", "--detach", "--no-browser"]
                        )
                        == 2
                    )
                fresh_start = json.loads(capsys.readouterr().out)
                # The MCP server chooses a new workspace's root as the CLI does.
                assert fresh_start["mcp_tool"]["arguments"] == {
                    "workspace": str(new_workspace.resolve())
                }
                assert fresh_start["data_root"] == str(tmp_path.resolve() / "alphalattice-data")

                from alphalattice.interface.local_application import cli, thin_cli

                codex_start.setattr(
                    thin_cli,
                    "read_host_endpoint",
                    lambda *_: {"url": "http://127.0.0.1:43210", "workspace": str(fresh.resolve())},
                )
                for winerror, status in ((10013, "REFUSED"), (10061, "ABSENT")):

                    def connect(error=winerror):
                        raise OSError(13, "private detail", None, error)

                    closed = []
                    exchange = SimpleNamespace(
                        connect=connect, close=lambda calls=closed: calls.append(True)
                    )
                    codex_start.setattr(
                        thin_cli, "loopback_connection", lambda *_, active=exchange: active
                    )
                    contact = thin_cli.connect_current_host(fresh, 1)
                    assert contact.status == status and closed == [True]
                    if status == "REFUSED":
                        assert cli.refuse_host_contact(request_line, contact) == 2
                        refused = json.loads(capsys.readouterr().out)
                        assert refused["failure_code"] == "local_client.codex_loopback_denied"
                        assert refused["next_action"] == "ASK_FOR_CODEX_NETWORK_ACCESS"
                        messages = runtime_json("config/registries/messages.json")["entries"]
                        assert (
                            refused["detail"]
                            == messages["host.contact.codex_loopback_denied"]["words"]["en"]
                        )
                        assert not refused.get("next_commands")
                        assert "private detail" not in json.dumps(refused)
        assert not list(tmp_path.glob("alphalattice-host-*.log"))
    assert spawns.fault_handlers and all(value == "1" for value in spawns.fault_handlers)
    assert spawns.spawned and all(child.poll() is not None for child in spawns.spawned)
    assert web_launcher.main(["--workspace", str(tmp_path), "--detach", "--stop-on-stdin"]) == 2
    tied = json.loads(capsys.readouterr().out)
    assert tied["failure_code"] == "local_web.detach_with_stop_on_stdin"
    if os.name == "nt":

        def denied(*, memory):
            raise OSError(f"private operating-system detail: {memory.kind}")

        monkeypatch.setattr(web_launcher, "ChildJob", denied, raising=False)
        token = web_launcher.ANSWER_LANGUAGE.set(lang)
        command = [_PYTHON, "-c", "pass"]
        try:
            assert web_launcher.attached_child(command, env=dict(os.environ)) == 2
        finally:
            web_launcher.ANSWER_LANGUAGE.reset(token)
        answer = json.loads(capsys.readouterr().out)
        assert answer["failure_code"] == "local_web.child_ownership_unavailable"
        assert answer["terminal_command"] == command
        assert answer["message_id"] == "host.child_ownership.unavailable"
        words = runtime_json("config/registries/messages.json")["entries"][answer["message_id"]]
        assert answer["detail"] == words["words"]["zh-CN" if lang == "zh" else "en"]
        assert "private" not in json.dumps(answer)


@pytest.mark.proves("local_application.a_foreground_host_finds_the_bundled_openmp")
@pytest.mark.parametrize(
    ("late", "options", "served"),
    [(True, [], "again"), (True, ["--detach"], "here"), (False, [], "here")],
    ids=["a-mac-with-none", "detached", "found"],
)
def test_a_foreground_host_starts_again_only_where_it_missed_the_openmp_folder(
    late, options, served, tmp_path, monkeypatch
):
    """A Mac reads the folder as a process starts: the Host a person's terminal holds then starts
    again in place, so its Ctrl-C reaches no parent; a detached Host started with it already."""
    from alphalattice.control.product_host import serving as web_launcher
    from alphalattice.control.product_host.composition import entry
    from alphalattice.interface.local_application import retrieval_environment

    ran = []
    monkeypatch.setattr(retrieval_environment, "interpreter_path", lambda: tmp_path / "none")
    monkeypatch.setattr(web_launcher, "openmp_search_is_late", lambda: late)
    monkeypatch.setattr(
        web_launcher, "started_again", lambda command, env: ran.append(("again", command)) or 7
    )
    monkeypatch.setattr(
        web_launcher, "main", lambda arguments, **_: ran.append(("here", arguments)) or 7
    )
    given = ["--workspace", str(tmp_path / "new"), "--no-browser", *options]
    assert entry.serve(given) == 7
    ((where, command),) = ran
    assert where == served and command[-len(given) :] == given
    assert served == "here" or command[0] == sys.executable


def test_the_launchers_module_loads_no_numerical_library() -> None:
    """A Host run as `-m web_launcher` has each spawned worker re-import it before the worker's
    one-thread setting: imported, it loads no numerical library, so BLAS starts on one thread."""
    root = resolve_playpen_root(Path(__file__))
    probe = (
        "import sys; import alphalattice.control.product_host.serving; "
        "print(sorted({'numpy', 'scipy', 'lightgbm', 'sklearn'} & set(sys.modules)))"
    )
    env = {**os.environ, "PYTHONPATH": str(root / "src")}
    loaded = spawn.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        check=True,
    )
    assert loaded.stdout.strip() == "[]"


def _visible_windows(pids: set[int]) -> int:
    """How many visible top-level windows these processes own (Windows; elsewhere none)."""
    if sys.platform != "win32":
        return 0
    user32, owner, found = ctypes.windll.user32, ctypes.c_ulong(), []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def each(window, _extra):
        user32.GetWindowThreadProcessId(ctypes.c_void_p(window), ctypes.byref(owner))
        if owner.value in pids and user32.IsWindowVisible(ctypes.c_void_p(window)):
            found.append(window)
        return True

    user32.EnumWindows(each, None)
    return len(found)


def test_a_token_count_needs_no_network_and_writes_no_temporary_file(tmp_path: Path) -> None:
    """The proxy token count reads the encoding the package ships: with the network unreachable
    and an empty temporary directory it counts, and writes nothing there."""
    root = resolve_playpen_root(Path(__file__))
    temp = tmp_path / "temp"
    temp.mkdir()
    dead = "http://127.0.0.1:9"  # no proxy answers there: any download fails at once
    env = {
        **{
            k: v
            for k, v in os.environ.items()
            if k not in {"TIKTOKEN_CACHE_DIR", "DATA_GYM_CACHE_DIR"}
        },
        **{name: str(temp) for name in ("TEMP", "TMP", "TMPDIR")},
        **{name: dead for name in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy")},
        "PYTHONPATH": str(root / "src"),
    }
    probe = (
        "from alphalattice.protocols.actor_execution.projections import _cl100k; "
        "print(_cl100k().encode('hello world'))"
    )
    counted = spawn.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=120,
    )
    assert counted.returncode == 0, counted.stderr[-600:]
    # cl100k's own ids for the phrase: the shipped ranks are tiktoken's, bit for bit
    assert counted.stdout.strip() == "[15339, 1917]" and not list(temp.iterdir())


def _access(path: Path) -> list[str]:
    """A file's access entries as Windows lists them, or its POSIX mode."""
    if sys.platform != "win32":
        return [oct(path.stat().st_mode & 0o777)]
    listed = spawn.run(
        ["icacls", str(path)], capture_output=True, text=True, encoding="utf-8", check=True
    )
    lines = listed.stdout.splitlines()
    entries = [lines[0][len(str(path)) :].strip()]
    entries += [line.strip() for line in lines[1:] if line.startswith(" ") and line.strip()]
    return entries


def test_a_staged_publication_keeps_the_workspace_access(tmp_path: Path) -> None:
    """What the product stages and renames into a workspace has the access of a file written
    there directly: never a folder private to the writing account (another account's Host)."""
    from alphalattice.control.workspace_runtime.content_store import staging_directory

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    if sys.platform == "win32":  # the workspace grants another principal, as the person's own
        grant = ["icacls", str(workspace), "/grant", "*S-1-5-32-545:(OI)(CI)(RX)"]
        spawn.run(grant, capture_output=True, check=True)
    (workspace / "direct.json").write_text("{}", encoding="utf-8")
    with staging_directory(workspace, ".binding-") as staged:
        (staged / "manifest.json").write_text("{}", encoding="utf-8")
        (staged / "manifest.json").rename(workspace / "manifest.json")
    assert sorted(path.name for path in workspace.iterdir()) == ["direct.json", "manifest.json"]
    assert _access(workspace / "manifest.json") == _access(workspace / "direct.json")


def test_cli_missing_dependency_names_locked_setup_but_does_not_hide_missing_product(
    monkeypatch, capsys
):

    from scripts import run_alphalattice

    original_import = builtins.__import__
    missing = "pydantic"

    def unavailable(name, *args, **kwargs):
        if name == "alphalattice.interface.local_application.cli":
            raise ModuleNotFoundError(name=missing)
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", unavailable)
    assert run_alphalattice.main(["--help"]) == 2
    refusal = json.loads(capsys.readouterr().out)
    assert refusal["missing_module"] == "pydantic"
    assert refusal["setup_command"][-2:] == ["--locked", "--all-extras"]
    assert refusal["claim_limit"] == "NO_INSTALLATION_OR_WORKSPACE_WORK_PERFORMED"
    missing = "alphalattice.missing_implementation"
    with pytest.raises(ModuleNotFoundError):
        run_alphalattice.main(["--help"])
