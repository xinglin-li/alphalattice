"""Start the local Portfolio Research service and open it in the system browser.

A development launcher and nothing more. It is not an installer, a native shell,
an updater, a bundle, a signing path or a distribution claim; Gate 9D owns all of
those and none of them are started here.

    python scripts/run_local_portfolio_web.py --workspace <path>

The workspace's identity-bound manifest owns its id, installed artifacts,
catalog and default strategy selection. The launcher accepts none of those as a
second configuration surface.

The service binds loopback on an operating-system-chosen port and prints the URL
it actually got. `--no-browser` prints the URL and waits, which is what a headless
check wants; `--port` pins a port for someone who needs a stable bookmark and
accepts the collision risk that comes with it.

The workspace's Evidence and CRO section admits the official SEC source while it runs,
from the workspace's consent and network control (`alphalattice evidence-consent set`,
`alphalattice network set`); nothing about it is a launch option.
"""

from __future__ import annotations

import argparse
import gc
import importlib.util
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from collections.abc import Callable, Iterator, Mapping
from contextlib import ExitStack, contextmanager, suppress
from functools import partial
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING, Any, BinaryIO, Final, TextIO

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.capabilities.domain_contracts.host_stop import HOST_STOP_SECONDS
from alphalattice.capabilities.domain_contracts.project_layout import (
    ARRIVING,
    RESEARCH_WORKSPACE_MANIFEST_NAME,
    WorkspaceDataRootRefusal,
    command_prefix,
    held_serve_data_root,
    project_asked_in,
    project_of,
    questions_of,
    recorded_data_root,
    resolve_playpen_root,
    restore_awaits_its_open,
    runtime_json,
    taken_over_by,
    workspace_in_project,
)
from alphalattice.capabilities.domain_contracts.waits import pause
from alphalattice.interface.local_application.cli_contract import (
    ANSWER_LANGUAGE as ANSWER_LANGUAGE,
)
from alphalattice.interface.local_application.cli_contract import (
    LocalResearchClientError,
    add_residency_options,
    agent_provenance_headers,
    agent_session,
    client_refusal,
    for_one_shell,
    join,
    refusal_words,
    shell,
    terminal_restore_command,
    terminal_serve_command,
    worded,
    worded_refusal,
)
from alphalattice.interface.local_application.failure_codes import (
    OccupiedHost,
    host_contact_detail,
    host_contact_error,
)
from alphalattice.interface.local_application.host_lookup import (
    link_command,
    one_start,
    serving_answer,
)
from alphalattice.interface.local_application.message_catalog import filled
from alphalattice.interface.local_application.request_offers import one_shell
from alphalattice.interface.local_application.thin_cli import (
    DETACHED_BREAKAWAY_DENIED,
    FIRST_USE_NOTICE,
    HOST_HELD,
    HOST_HELD_IF_DENIED,
    HOST_HELD_VARIABLE,
    HOST_IN_AGENT_SANDBOX,
    HOST_LEFT_VARIABLE,
    HOST_RESIDENT_INVALID,
    HOST_START_REPLY_PREFIX,
    HOST_START_REPLY_VARIABLE,
    HostContact,
    HostStartOutcome,
    configured_residency,
    confirm_host_activity,
    connect_current_host,
    connection_path,
    ended_path,
    leaves_hosts,
)
from alphalattice.interface.local_application.thin_cli import HOST_READY_SECONDS as READY_SECONDS
from alphalattice.interface.local_application.web import (
    DEFAULT_IDLE_TIMEOUT_SECONDS,
    LAUNCH_KEY_VARIABLE,
)
from alphalattice.kernel.config import (
    AGENT_HOSTS,
    DATA_ROOT_ENV,
    TERMINAL_SETUP_APP,
    Change,
    agent_app,
    consume_secret,
    data_root,
    declare,
)
from alphalattice.kernel.config import current as process_config
from alphalattice.kernel.execution import Loop
from alphalattice.kernel.resources import (
    bound_native_threads,
    openmp_search_is_late,
    raise_open_file_limit,
    safe_intra_op_threads,
    workspace_cpu_ceiling,
)
from alphalattice.kernel.storage import host_lease_held

from .composition.process_job import ChildJob
from .composition.workspace_folder import holds_foreign_files

if TYPE_CHECKING:
    from .composition.local_web_session import LocalPortfolioWebSession

# The Host's session (and the numerical libraries it brings) is imported in `main`, never here:
# a Host run as `-m` this module has each spawned worker re-import it first, before the worker
# sets its numerical libraries to one thread (child._worker_started), and a library loaded then
# keeps a thread and its buffers for every processor (about 1.8 GB of commit a worker).

STOPPING: dict[str, object] = {
    "status": "HOST_STOPPING",
    "detail": filled("host.stop.detail", {}, locale="en"),
    "finishing_task_ids": [],
    "next_action": None,
}
"""The answer to `host stop`, given before the Host begins to stop."""


def _windows_stdin(descriptor: int) -> tuple[Any, Any, int]:
    if sys.platform != "win32":
        raise OSError("Windows stdin inspection is unavailable")
    import ctypes
    import msvcrt
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = wintypes.HANDLE(msvcrt.get_osfhandle(descriptor))
    return kernel32, handle, kernel32.GetFileType(handle)


def _stdin_ties() -> bool:
    """Whether something holds standard input open, so `--stop-on-stdin` can tie the Host's life
    to it: a console, or a pipe whose writer is still there.

    An agent's background shell gives a launch none (the NUL device, a pipe closed at once), and
    a Host that took that end for a stop would stop as it started. With nothing held there is no
    tie: the Host serves until its process ends, as without the option.
    """
    try:
        descriptor = sys.stdin.fileno()
    except (AttributeError, OSError, ValueError):  # a stream handed in, read as it comes
        return True
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        kernel32, handle, kind = _windows_stdin(descriptor)
        if kind == 3:  # FILE_TYPE_PIPE: PeekNamedPipe fails once the writer is gone
            return bool(kernel32.PeekNamedPipe(handle, None, 0, None, None, None))
        # FILE_TYPE_CHAR: a console takes a console mode; the NUL device does not.
        return kind == 2 and bool(kernel32.GetConsoleMode(handle, ctypes.byref(wintypes.DWORD())))
    if os.isatty(descriptor):
        return True
    import fcntl
    import select
    import stat
    import struct
    import termios

    if not stat.S_ISFIFO(os.fstat(descriptor).st_mode):
        return False
    if not select.select([descriptor], [], [], 0)[0]:
        return True  # open and quiet
    waiting = fcntl.ioctl(descriptor, termios.FIONREAD, bytes(4))
    return bool(struct.unpack("i", waiting)[0])  # readable with nothing waiting is the end


def _wait_for_stop_on_stdin() -> None:
    """Return at a 'stop' line or at the end of standard input.

    On Windows a synchronous read left pending on a pipe holds every other operation on it,
    and a process the Host starts queries the standard input it inherits as it starts: the
    Task worker (W10) waited for the read, and the read for the stop. So a pipe is peeked and
    read only when bytes wait; anything else is read as it always was.
    """
    try:
        descriptor: int | None = sys.stdin.fileno()
    except (AttributeError, OSError, ValueError):  # a stream with no descriptor
        descriptor = None
    if sys.platform == "win32" and descriptor is not None:
        import ctypes
        from ctypes import wintypes

        kernel32, handle, kind = _windows_stdin(descriptor)
        if kind == 3:  # FILE_TYPE_PIPE
            waiting, pending = wintypes.DWORD(), b""
            while kernel32.PeekNamedPipe(handle, None, 0, None, ctypes.byref(waiting), None):
                if not waiting.value:
                    pause(0.2)
                    continue
                chunk = os.read(descriptor, waiting.value)
                if not chunk:
                    return
                *lines, pending = (pending + chunk).split(b"\n")
                if any(line.strip() == b"stop" for line in lines):
                    return
            return  # the writer closed the pipe: the end of standard input
    for line in sys.stdin:
        if line.strip() == "stop":
            return


HANDED_KEY = "key=<from the launcher>"
"""What a detached Host prints in place of the launch key its launcher made and holds."""
READY_VARIABLE = "ALPHALATTICE_HOST_READY"
"""Where a detached launch names the pipe its Host writes one byte to once it serves."""
STOP_EXPIRED_EXIT = 3
"""A Host's exit status when its stop passed its bound: it ended its child tree and named the
Task threads still running, which end with the process; their Tasks resume at the next Host."""
_OBSERVED = tuple(
    words.partition("{reason}")[0]
    for words in runtime_json("config/registries/messages.json")["entries"]["host.memory_observed"][
        "words"
    ].values()
)
"""How a Host's start line that observes its memory budget begins, in each language."""


def _refusal(
    failure_code: str,
    detail: str,
    next_action: str,
    *,
    message_id: str | None = None,
    terminal_command: list[str] | None = None,
    terminal_environment: dict[str, str] | None = None,
    terminal_routes: list[dict[str, str]] | None = None,
    launch_context: dict[str, int | None] | None = None,
    cause: str | None = None,
    host_log: str | None = None,
    occupied_host: OccupiedHost | None = None,
    workspaces: list[str] | None = None,
    launch_binding: dict[str, str] | None = None,
    reply_to_parent: bool = False,
    mcp_tool: dict[str, object] | None = None,
) -> HostStartOutcome:
    """Print a launch's refusal as an answer: its code, its words and its way on."""
    answer: dict[str, object] = {
        "status": HostStartOutcome.REFUSED.name,
        "failure_code": failure_code,
        "detail": detail,
        "next_action": next_action,
    }
    if message_id is not None:
        answer["message_id"] = message_id
    if terminal_command is not None:
        answer["terminal_command"] = terminal_command
    if terminal_environment is not None:
        answer["terminal_environment"] = terminal_environment
    if terminal_routes is not None:
        answer["terminal_routes"] = terminal_routes
    if launch_context is not None:
        answer["launch_context"] = launch_context
    if cause is not None:
        answer["cause"] = cause
    if host_log is not None:
        answer["host_log"] = host_log
    if workspaces is not None:
        answer["workspaces"] = workspaces
    if mcp_tool is not None:
        answer["mcp_tool"] = mcp_tool
    answer |= {**(launch_binding or {}), **(occupied_host or {})}
    line = json.dumps(answer | for_one_shell(answer))
    if reply_to_parent:
        # The implicit launcher reserves this diagnostic line for the typed refusal.
        print(HOST_START_REPLY_PREFIX.decode("ascii") + line, file=sys.stderr, flush=True)  # noqa: TID251
    else:
        print(line, flush=True)
    return HostStartOutcome.REFUSED


def refuse_residency_setting() -> int:
    """Name the invalid launch setting without exposing its contents."""
    return _refusal(
        HOST_RESIDENT_INVALID,
        str(worded("host.resident_invalid")),
        "SET_HOST_RESIDENT_TO_0_OR_1",
        message_id="host.resident_invalid",
    )


def attached_child(command: list[str], *, env: dict[str, str]) -> int:
    """Run the retrieval child with its caller's streams and parent-owned lifetime."""
    try:
        return spawn.attached(
            command,
            env=env,
            job_factory=ChildJob,
            process_kind="attached_retrieval_host_child",
        )
    except OSError:
        return _refusal(
            "local_web.child_ownership_unavailable",
            str(worded("host.child_ownership.unavailable")),
            "RUN_TERMINAL_COMMAND_FROM_ANOTHER_TERMINAL",
            message_id="host.child_ownership.unavailable",
            terminal_command=command,
        )


def started_again(command: list[str], *, env: dict[str, str]) -> int:
    """Start this process again in place: its terminal, id and Ctrl-C stay the Host's own."""
    print(end="", flush=True)
    os.execve(command[0], command, env)


def _spawn_detached(
    command: list[str], log: Any, key: str, ready: int | None = None, *, held: bool = False
) -> subprocess.Popen[bytes]:
    """Start the Host apart from this process: its own process group (session), no console
    window and no standard input, and out of this process's Job where the Job allows it (a
    Codex turn ends its shell's children, by its tree or its Job).

    Denied Job breakaway raises; no still-held child is started. ``ready``, a pipe's write
    end, is the one descriptor the Host inherits: it writes there once it serves. A ``held``
    start asks no breakaway: its Host ends with its holder's Job.
    """
    # The new interpreter imports this same source, as `entry.serve` gives its child; a held
    # Host names it on its command line instead and takes no `PYTHON*` variable (`_held_launch`).
    source = str(Path(__file__).resolve().parents[3])
    environment = process_config().child_environment()
    if held:
        for name in [name for name in environment if name.upper().startswith("PYTHON")]:
            del environment[name]
    else:
        inherited = environment.get("PYTHONPATH")
        environment |= {
            "PYTHONPATH": source + os.pathsep + inherited if inherited else source,
            "PYTHONFAULTHANDLER": "1",
        }
    environment |= {
        LAUNCH_KEY_VARIABLE: key,
        **({} if ready is None else {READY_VARIABLE: spawn.descriptor_name(ready)}),
    }
    return spawn.detached(command, log=log, env=environment, inherit=ready, held=held)


def _names_a_host(workspace: Path) -> bool:
    """Whether a Host left its connection here: whether that Host serves is the launch's to read."""
    try:
        return connection_path(workspace).exists()
    except ValueError:
        return True  # a record that leaves the workspace is refused by name at that read


def _workspace_refusal(workspace: Path) -> int | None:
    """Refuse an unusable workspace before a detached Host is launched."""
    # Checked before any launch: a containment refusal would hand on a command that cannot serve.
    try:
        arrives = (workspace / ARRIVING).is_dir()  # the start goes on with its move
        if holds_foreign_files(workspace) and not arrives and not _names_a_host(workspace):
            message_id = "host.start.not_a_workspace"
            inside = workspace.resolve()
            found = inside.glob(f"workspaces/*/{RESEARCH_WORKSPACE_MANIFEST_NAME}")
            return _refusal(
                "research_workspace.nonempty_manifest_absent",
                str(worded(message_id)),
                "SERVE_A_RESEARCH_WORKSPACE",
                message_id=message_id,
                workspaces=sorted(str(manifest.parent) for manifest in found),
            )
    except OSError as error:
        return _refusal(
            "local_web.service_not_started",
            f"Cannot inspect workspace {workspace}: {error}. "
            "Restore access to the folder and retry; nothing was started.",
            "RESTORE_WORKSPACE_ACCESS",
        )
    return None


def detached_refusal(workspace: Path, *, stop_on_stdin: bool) -> int | None:
    """Answer a detached launch refusal before reading the workspace's CPU policy."""
    if stop_on_stdin:
        return _refusal(
            "local_web.detach_with_stop_on_stdin",
            "A detached Host has no standard input to stop on; `alphalattice host stop` stops "
            "it. Drop --stop-on-stdin, or --detach for an attached Host.",
            "DROP_ONE_OF_DETACH_AND_STOP_ON_STDIN",
        )
    return _workspace_refusal(workspace)


def _detach(
    arguments: argparse.Namespace,
    host_interpreter: Path | None = None,
    new_research: bool = False,
    *,
    held: bool = False,
    may_hold: bool = False,
) -> HostStartOutcome:
    """Start a detached Host and return once it serves, as a daemon's start does. Where the system
    lets nothing leave this launch's Job, one that ``may_hold`` it starts it held instead.

    This launch makes the Host's launch key and hands it over in the environment; the Host
    prints its launch line without it to its log, and this launch relays the line with it, so
    the key never reaches disk. It waits `READY_SECONDS` at most and ties nothing to this
    shell: `alphalattice host stop` stops the Host. The log sits in the temporary directory,
    since a new workspace must be empty until the Host initializes it.
    """
    if (reuse := _reuse_before_launch(arguments.workspace)) is not None:
        return reuse

    descriptor, name = tempfile.mkstemp(prefix="alphalattice-host-", suffix=".log")
    os.close(descriptor)
    log_path, key = Path(name), secrets.token_urlsafe(32)
    residency = ["--resident"] if getattr(arguments, "resident", False) else []
    if getattr(arguments, "no_resident", False):
        residency.append("--no-resident")
    module = "alphalattice.control.product_host.composition.web_launcher"
    interpreter = str(host_interpreter) if host_interpreter is not None else sys.executable
    settings = [
        "--workspace",
        str(arguments.workspace),
        "--port",
        str(arguments.port),
        *(["--no-browser"] if arguments.no_browser else []),
        *residency,
    ]
    alone, kept = ["-m", module], _held_launch(module)
    reader, writer = os.pipe()
    fell_back = False
    try:
        with _open_launch_log(log_path) as log:
            try:
                command = [interpreter, *(kept if held else alone), *settings]
                host = _spawn_detached(command, log, key, writer, held=held)
            except PermissionError:
                if not may_hold:
                    raise
                held = fell_back = True
                command = [interpreter, *kept, *settings]
                host = _spawn_detached(command, log, key, writer, held=True)
    except PermissionError as error:
        os.close(reader)
        raced = connect_current_host(arguments.workspace, READY_SECONDS)
        # A record nobody answers for is another start's Host only while its root is held; a Host
        # that ended with its app leaves the same record.
        if raced.status != "ABSENT" or (raced.record and host_lease_held(data_root().resolve())):
            return _report_reuse(raced, log_path)
        log_path.unlink(missing_ok=True)
        panel_host = process_config().get("ALPHALATTICE_TERMINAL_PANEL_HOST", "")
        capability = runtime_json("config/registries/host-capabilities.json")["entries"].get(
            f"{panel_host}.product-host.terminal-panel", {}
        )
        panel = os.name == "nt" and capability.get("availability") == "probed"
        session = agent_session(process_config().public)
        own = AGENT_HOSTS[session[0]].serve if session is not None else None
        by_app = own is not None and not panel
        message_id = "host.start.breakaway_denied" + (
            ".app" if by_app else ".panel" if panel else ""
        )
        win32_error = error.winerror if sys.platform == "win32" else None
        known = runtime_json("config/registries/refusals.json")["entries"]
        routes = known[DETACHED_BREAKAWAY_DENIED]["app_routes" if by_app else "terminal_routes"]
        return _refusal(
            DETACHED_BREAKAWAY_DENIED,
            str(worded(message_id)).format(way=own),
            routes[0 if by_app or panel else 1]["next_action"],
            message_id=message_id,
            launch_context={
                "win32_error": win32_error,
                "job_limit_flags": ChildJob.current_limit_flags()
                if sys.platform == "win32"
                else None,
            },
            terminal_routes=routes,
            terminal_command=terminal_serve_command(
                arguments.workspace,
                port=arguments.port,
                new_research=new_research,
                detach=not by_app,
            ),
            terminal_environment=_terminal_environment(arguments.workspace),
        )
    except BaseException:
        os.close(reader)
        raise
    finally:
        os.close(writer)  # the Host holds the one write end left, so its end closes the pipe
    outcome = _heard_from(arguments, host, reader, log_path, key, held=held)
    return HostStartOutcome.HELD if fell_back and outcome is HostStartOutcome.READY else outcome


def _terminal_environment(workspace: Path) -> dict[str, str] | None:
    """What a start in another terminal has to be told: the data root, where none is recorded."""
    with suppress(WorkspaceDataRootRefusal):  # an unreadable manifest must decide on retry
        if recorded_data_root(workspace) is None:
            return {DATA_ROOT_ENV: str(data_root().resolve())}
    return None


def _held_launch(module: str) -> list[str]:
    """How a held Host's interpreter runs `module`: isolated (`-I`: no working directory, user
    site or `PYTHON*` variable), its import path the installation's own source root alone, for a
    checkout's retrieval interpreter that does not install it; faulthandler by option, as no
    variable may carry it (`serve_held`)."""
    source = str(Path(__file__).resolve().parents[3])
    run = (
        f"import runpy, sys; sys.path.insert(0, {source!r}); "
        f"runpy.run_module({module!r}, run_name='__main__', alter_sys=True)"
    )
    return ["-I", "-X", "faulthandler", "-c", run]


def _sandboxed_start(
    arguments: argparse.Namespace,
    held: bool,
    serving: bool,
    *,
    new_research: bool,
    reply_to_parent: bool,
) -> HostStartOutcome | None:
    """Refuse a Windows Host start that would run under an agent sandbox's token, before any
    launch: every start whose own process token reads as a sandbox's (`spawn.sandboxed_token`),
    the held launch and the serving entry alike, whatever a launch key or the held marker says,
    and a Codex session's own start, attached or detached.

    A command a Codex turn runs holds that turn's sandbox token, which its children keep
    whatever Job they leave, and that token is denied the data root's writes. The Host starts
    from the alphalattice MCP server instead, which Codex runs with the person's own token
    (`serve_held`); the answer names that tool and its arguments, with the launch's own port and
    residency. The server chooses the data root itself, as the data-root owner does. Any other
    app has no such tool, so its answer gives the start itself, to run outside the sandbox.
    """
    if os.name != "nt":
        return None
    session = agent_session(process_config().public)
    server_message = agent_app(session[0] if session else None).behavior.windows_server_start
    # Every Windows start reads its own token, whatever a launch key or the held marker says;
    # a Codex session's own start is refused even with a token that reads clean.
    if not spawn.sandboxed_token() and (not server_message or held or serving):
        return None
    workspace, root = str(arguments.workspace.resolve()), str(data_root().resolve())
    if not server_message and not held:
        return _refusal(
            HOST_IN_AGENT_SANDBOX,
            str(worded("host.start.agent_sandbox")),
            "SERVE_FROM_A_PERSON_OWNED_TERMINAL",
            message_id="host.start.agent_sandbox",
            launch_binding={"workspace": workspace, "data_root": root},
            reply_to_parent=reply_to_parent,
            terminal_command=terminal_serve_command(
                arguments.workspace,
                port=arguments.port,
                new_research=new_research,
            ),
            terminal_environment=_terminal_environment(arguments.workspace),
        )
    tool_arguments: dict[str, object] = {"workspace": workspace}
    if arguments.port:
        tool_arguments["port"] = arguments.port
    if arguments.resident_named:
        tool_arguments["resident"] = True
    if arguments.no_resident:
        tool_arguments["no_resident"] = True
    message_id = server_message or agent_app(TERMINAL_SETUP_APP).behavior.windows_server_start
    return _refusal(
        HOST_IN_AGENT_SANDBOX,
        str(worded(message_id)),
        "SERVE_WITH_THE_MCP_TOOL",
        message_id=message_id,
        launch_binding={"workspace": workspace, "data_root": root},
        reply_to_parent=reply_to_parent,
        mcp_tool={"server": "alphalattice", "name": "serve_workspace", "arguments": tool_arguments},
    )


def _heard_from(
    arguments: argparse.Namespace,
    host: subprocess.Popen[bytes],
    reader: int,
    log_path: Path,
    key: str,
    *,
    held: bool = False,
) -> HostStartOutcome:
    """The detached start's answer from its Host: served once its ready byte came and it serves
    `HOST_STOP`, or the upgrade it owes first; its own refusal, read from the log it left, once it
    ended; else stopped as not ready. One deadline holds the byte, the Host's exit and the serving
    check together."""
    deadline = time.monotonic() + READY_SECONDS
    said = _ready(reader, READY_SECONDS)
    if said == b"":  # the Host ended without serving: its pipe closed with it
        with suppress(subprocess.TimeoutExpired):
            host.wait(timeout=max(deadline - time.monotonic(), 0.0))
        if host.returncode is not None:  # its last words are in the log once it has ended
            text = log_path.read_text(encoding="utf-8", errors="replace")
            return _failed_start(
                arguments.workspace, host, text, log_path, deadline - time.monotonic()
            )
    text = log_path.read_text(encoding="utf-8", errors="replace")
    launch = next(
        (line for line in text.splitlines() if line.startswith("Portfolio Research")), None
    )
    if said and launch is not None and (left := deadline - time.monotonic()) > 0:
        from alphalattice.interface.local_application import client  # lazy: the serving check only

        with suppress(client.LocalResearchClientError):  # its bound is the client's: no floor
            answered = client.LocalResearchClient(arguments.workspace, timeout=left).request(
                {"operation": "OPERATION_LIST", "schema_operation": "HOST_STOP"}
            )
            if (
                "HOST_STOP" in answered.get("operation_fields", {})
                or answered.get("failure_code") == "upgrade.in_progress"
            ):
                observed = [line for line in text.splitlines() if line.startswith(_OBSERVED)]
                launch = launch.replace(HANDED_KEY, f"key={key}")
                return _served(
                    arguments, "\n".join([launch, *observed[:1]]), host, log_path, held=held
                )
    spawn.stop_tree(host.pid)
    return _refusal(
        "local_web.detached_host_not_ready",
        f"The Host did not become ready within {READY_SECONDS} seconds and was stopped. "
        f"Its log is {log_path}. Run alphalattice serve again.",
        "SERVE_AGAIN",
    )


def _ready(reader: int, seconds: float) -> bytes | None:
    """The detached Host's ready byte; b"" once it ended without one, its pipe closed with it;
    None when it said neither within ``seconds``. The read blocks in its own thread, which ends
    on the byte, on the Host's end, or on its stop after the bound."""
    heard: list[bytes] = []

    def read() -> None:
        with os.fdopen(reader, "rb", buffering=0) as pipe:
            heard.append(pipe.read(1))

    reading = threading.Thread(target=read, name="host-ready", daemon=True)
    reading.start()
    reading.join(seconds)
    return heard[0] if heard else None


def stop_command(workspace: Path) -> str:
    """The stop line's command, as the person launched this one (`command_prefix`): their own
    launch and data root, then this workspace's `host stop`."""
    return join([*command_prefix(), "--workspace", str(workspace), "host", "stop"], shell())


def stop_line(workspace: Path) -> str:
    """The stop command as a sentence of the start holds it, with the one shell it is written for
    where not every one on this system reads it."""
    line = stop_command(workspace)
    only = one_shell(line)
    return f"`{line}`" if only is None else f"`{line}` in {only}"


_TO_TRY: Final = ("analyze", "look", "AAPL")
"""A question any new workspace answers."""


def person_step(workspace: Path, *, made: bool) -> str:
    """What a person's own start says: the folder it made or found, and a question to ask from a
    second terminal, whichever folder that one opens in."""
    here = str(worded("host.workspace_made" if made else "host.workspace_stood"))
    line = join([*command_prefix(), "--workspace", str(workspace), *_TO_TRY], shell())
    only = one_shell(line)
    ask = str(worded("host.try_a_question" if only is None else "host.try_a_question_in"))
    ask = ask.format_map({"line": line, "shell": only})
    return f"{here.format(workspace=workspace)}\n{ask}"


def workbench_step(environ: Mapping[str, str]) -> str | None:
    """The offer a `--no-browser` launch prints after its ready lines: OPEN_THE_WORKBENCH's words
    when an agent session runs it (`agent_session`), none for a person, whose terminal shows the
    link and the stop line; an agent on a Host already serving reads the same offer in its
    Session's first answer (`workbench`)."""
    return str(worded("host.open_the_workbench")) if agent_session(environ) is not None else None


def _utf8(stream: TextIO) -> None:
    """Keep lifecycle text legible on a terminal or redirected pipe."""
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8")


def _served(
    arguments: argparse.Namespace,
    launch: str,
    host: subprocess.Popen[bytes],
    log_path: Path,
    *,
    held: bool = False,
) -> HostStartOutcome:
    """Say plainly that it STARTED and where; relay the launch line, the one link that opens the
    Workbench (the Host's bare address opens no session); say how it lives, and name the next
    step."""
    workspace = arguments.workspace.resolve()
    _utf8(sys.stdout)  # noqa: TID251  # bootstrap/lifecycle stream ownership
    print(
        f"STARTED: a Host now serves {workspace}; the Workbench opens from the launch link below."
    )
    print(launch)
    idle = (
        "\n" + str(worded("host.idle", slots={"seconds": DEFAULT_IDLE_TIMEOUT_SECONDS}))
        if not getattr(arguments, "resident", False)
        else ""
    )
    lives = (
        "runs with the alphalattice MCP server that started it and ends with its agent session"
        if held and sys.platform == "win32"
        else "runs apart from the shell that started it and outlives it"
    )
    print(
        f"Loopback only. This Host (process {host.pid}) {lives}; "
        f"{stop_line(workspace)} stops it. Log: {log_path}{idle}",
        flush=True,
    )
    step = workbench_step(process_config().public)
    if step is None:
        print(person_step(workspace, made=arguments.made), flush=True)
    elif arguments.no_browser:
        print(step, flush=True)
    return HostStartOutcome.READY


def _failed_start(
    workspace: Path,
    host: subprocess.Popen[bytes] | None,
    text: str,
    log_path: Path,
    seconds: float = READY_SECONDS,
) -> HostStartOutcome:
    """Reuse only the exact authenticated serving Host; preserve unverified discovery and lease.
    Its verification spends only the ``seconds`` its start has left, and none left is unverified."""
    if host is not None and host.returncode == 2 and (refused := _data_start_refusal(text)):
        code, detail = refused
        if code == "data_layer.extension_unavailable":
            return _refusal(code, detail, "RESTORE_LOCKED_DATA_DEPENDENCIES")
        result = _root_held(workspace, seconds)
        if result is HostStartOutcome.REUSED:
            log_path.unlink(missing_ok=True)
        return result
    if host is None or "workspace_runtime.writer_already_owned" in text:
        if seconds <= 0:
            return _report_reuse(
                HostContact("REFUSED"), log_path, cause="local_web.detached_host_not_ready"
            )
        return _report_reuse(connect_current_host(workspace, seconds), log_path)
    failure = _detached_exit_reason(text)
    if failure is not None:
        cause, detail, action = failure
        return _refusal(
            "local_web.detached_host_exited",
            f"The detached Host exited (code {host.returncode}). {detail} Log: {log_path}",
            action,
            cause=cause,
            host_log=str(log_path),
        )
    return _refusal(
        "local_web.detached_host_exited",
        f"The detached Host exited (code {host.returncode}) before it served; its log, which "
        f"holds no launch key, says why: {log_path}",
        "READ_THE_HOST_LOG",
        host_log=str(log_path),
    )


def _detached_exit_reason(text: str) -> tuple[str, str, str] | None:
    """Name a code-owned startup recovery without relaying raw diagnostics."""
    for line in reversed(text.rstrip().rsplit("\n", 12)):
        lowered = line.casefold()
        paths = re.findall(r"""["']([a-z]:[\\/][^"'\r\n]+\.duckdb_extension)["']""", lowered)
        if ("extension" in lowered and ("too long" in lowered or "winerror 206" in lowered)) or (
            ("could not be loaded" in lowered or "cannot access file" in lowered)
            and any(len(path) >= 260 for path in paths)
        ):
            return (
                "EXTENSION_PATH_TOO_LONG",
                "The installed DuckDB extension path is too long. Set "
                '$env:UV_TOOL_DIR = "$env:LOCALAPPDATA\\uvt" in PowerShell, then reinstall '
                "the same wheel with its runtime requirements and overrides.",
                "SET_SHORT_UV_TOOL_DIR_THEN_REINSTALL",
            )
        terminal = re.match(r"^(?:[\w.]+: )?([a-z_]\w*(?:\.[a-z_]\w*)+)(?::|$)", line)
        if terminal is not None:
            code = terminal[1]
            words = refusal_words(code)
            if words:
                return code, words["detail"], words["next_action"]
    return None


def _question_at_work(workspace: Path) -> HostStartOutcome | None:
    """The refusal of a project's first workspace while a Task of what it was asked still runs: the
    workspace takes that over, and a Task is not moved from under its work."""
    home = questions_of(project_of(workspace))
    if home in (None, workspace) or not (home / RESEARCH_WORKSPACE_MANIFEST_NAME).is_file():
        return None
    from alphalattice.interface.local_application import client  # lazy: where questions stand

    from .composition.goal_check import MOVING  # lazy: as above

    try:
        asked = client.LocalResearchClient(home)
        tasks = asked.request({"operation": "TASKS"}).get("tasks") or ()
    except client.LocalResearchClientError:
        return None  # no Host serves it, so nothing runs
    going = [one["task_id"] for one in tasks if one["lifecycle"] in MOVING]
    if not going:
        return None
    code = "local_client.question_task_runs"
    words = refusal_words(code)
    detail = str(words["detail"]).format(task=", ".join(going), workspace=home)
    return _refusal(code, detail, words["next_action"])


def _reuse_before_launch(workspace: Path) -> HostStartOutcome | None:
    if (at_work := _question_at_work(workspace)) is not None:
        return at_work
    contact = connect_current_host(workspace, READY_SECONDS, mode="retire")
    if contact.status in {"ABSENT", "RETIRED"}:
        return None
    return _report_reuse(contact)


def _report_reuse(
    contact: HostContact, log_path: Path | None = None, *, cause: str | None = None
) -> HostStartOutcome:
    """Render the confirmed contact using the existing launch response."""
    if contact.status == "OCCUPIED" or contact.failure_code == "local_client.host_handover_pending":
        error = host_contact_error(contact)
        code = str(error)
        refusal = client_refusal(code)
        return _refusal(
            code,
            host_contact_detail(error.occupied_host or {}, refusal.detail),
            refusal.next_action,
            host_log=str(log_path) if log_path is not None else None,
            occupied_host=error.occupied_host,
        )
    verified = confirm_host_activity(contact, agent_provenance_headers(process_config().public))
    answer = serving_answer(verified)
    if answer is None:
        message_id = "host.reuse.unverified"
        return _refusal(
            "local_web.serving_host_unverified",
            str(worded(message_id)),
            "READ_THE_HOST_LOG",
            message_id=message_id,
            cause=cause or verified.failure_code or "local_client.connection_unreadable",
            host_log=str(log_path) if log_path is not None else None,
        )
    if log_path is not None:
        log_path.unlink(missing_ok=True)
    print(json.dumps(answer), flush=True)
    return HostStartOutcome.REUSED


def _data_start_refusal(text: str) -> tuple[str, str] | None:
    """Read the detached child's final relayable data-start refusal."""
    codes = ("data_layer.host_running", "data_layer.extension_unavailable")
    line = next(
        (
            line
            for line in reversed(text.splitlines())
            if line.startswith("{") and any(code in line for code in codes)
        ),
        None,
    )
    if line is None:
        return None
    try:
        answer = json.loads(line)
    except ValueError:
        return None
    if not isinstance(answer, dict):
        return None
    code, detail = answer.get("failure_code"), answer.get("detail")
    if isinstance(code, str) and code in codes and isinstance(detail, str) and detail:
        return code, detail
    return None


_ONCE_MORE: Final = "SEND_THE_SAME_REQUEST_AGAIN_THEN_NAME_A_FRESH_DATA_ROOT"
"""A holder that is not known yet is most often this project's own Host, still starting."""


def _root_held(workspace: Path, seconds: float) -> HostStartOutcome:
    """Name the authenticated serving Host when the data-root lock has another holder."""
    answer: dict[str, object] = {
        "status": "REFUSED",
        "failure_code": "data_layer.host_running",
        "next_action": _ONCE_MORE,
        "detail": str(worded("host.start.data_root_held", slots={"root": data_root()})),
    }
    if seconds > 0:
        contact = connect_current_host(workspace, seconds, mode="held")
        if contact.exchange is not None:
            contact.exchange.close()
        if contact.record is not None:
            record = contact.record
            serving = Path(record["workspace"]).resolve()
            answer.update(
                workspace=str(serving),
                next_action="USE_THE_SERVING_HOST_OR_NAME_A_FRESH_DATA_ROOT",
                detail=str(
                    worded(
                        "host.start.data_root_served",
                        slots={"root": data_root(), "workspace": serving},
                    )
                ),
            )
            if contact.status == "SERVING":
                del answer["failure_code"], answer["next_action"]
                answer.update(
                    status="ALREADY_SERVING",
                    detail="A Host already serves this workspace.",
                    next_commands=[link_command(serving)],
                )
    print(json.dumps(answer | for_one_shell(answer)), flush=True)
    return (
        HostStartOutcome.REUSED
        if answer["status"] == "ALREADY_SERVING"
        else HostStartOutcome.REFUSED
    )


def _public_start_exit(outcome: HostStartOutcome) -> int:
    """Both successful outcomes keep the public launcher's zero exit code."""
    return 0 if outcome is HostStartOutcome.REUSED else outcome


def prepare_native_threads(workspace: Path) -> None:
    """Resolve the workspace's startup CPU budget before loading runtime owners."""
    from alphalattice.evidence.alternative_evidence.runtime.execution import (  # lazy: startup
        CpuBudgetStore,
    )

    budget = CpuBudgetStore(workspace / "runtime").read().cpu_budget
    bound_native_threads(safe_intra_op_threads(workspace_cpu_ceiling(budget)))


@contextmanager
def served_process(
    *, ended: Path | None = None, host_instance: str | None = None
) -> Iterator[None]:
    """Serve in the Host's own process tree, then hand its stopped heap to the process's end.

    Once the serving returns, every close has, so the interpreter's finalizing collections
    would only walk objects the exit frees anyway: about 0.5 to 0.8 s of a Host's stop after
    first use, measured on Windows and macOS. Frozen, those passes skip them; reference counting
    still frees each one, and the atexit callbacks still close the storage sessions. Only the
    process that ends next serves in it: a frozen heap is never collected again.
    """
    from alphalattice.control.product_host.composition.local_web_session import (  # lazy: serve
        HostStopExpired,
    )

    raise_open_file_limit()
    expired: HostStopExpired | None = None
    closing = ""
    try:
        with spawn.current_tree("host", ended=ended, host_instance=host_instance):
            try:
                yield
            except HostStopExpired as error:
                expired = error
    except Exception as error:
        if expired is None:
            raise
        # The scope's close spent only what the stop's deadline left (`end_current_tree`); what
        # it could not confirm by then is named, and the process still ends within the bound.
        closing = f"; the serving tree's close refused: {error}"
    if expired is not None:
        # The stop ended the child tree and named what still runs: Task threads, which no
        # join ends. The process ends now, with its lease, rather than wait on them forever
        # at the interpreter's shutdown; the next Host resumes their Tasks.
        print(f"{expired}{closing}", flush=True)  # the Host's log
        os._exit(STOP_EXPIRED_EXIT)
    gc.freeze()


def serve_profile(
    arguments: list[str],
    *,
    require_log_schema: Callable[[Path], None],
    refuse_copied_workspace: Callable[[Path, Path], object],
    install_storage_driver: Callable[[], None],
) -> int:
    """Start the Local Web Host with its declared retrieval environment."""
    entry = argparse.ArgumentParser(add_help=False)
    entry.add_argument("--workspace", type=Path, required=True)
    entry.add_argument("--new-research", action="store_true")
    entry.add_argument("--use-this-copy", action="store_true")
    entry.add_argument("--detach", action="store_true")
    entry.add_argument("--stop-on-stdin", action="store_true")
    selected, _rest = entry.parse_known_args(arguments)

    from alphalattice.interface.local_application.cli_profile import (  # lazy: CLI serve
        note_loaded,
    )

    note_loaded(main.__module__)
    if configured_residency() is None:
        return refuse_residency_setting()
    # A held start runs in the folder its MCP server, and so its agent, opened.
    marker = process_config().secret(HOST_HELD_VARIABLE)
    opened = Path.cwd().resolve() if marker is not None else None
    held = marker is not None and marker.reveal() == HOST_HELD
    named = process_config().secret(HOST_LEFT_VARIABLE) is not None  # by a read, that very one

    again = partial(
        serve_profile,
        require_log_schema=require_log_schema,
        refuse_copied_workspace=refuse_copied_workspace,
        install_storage_driver=install_storage_driver,
    )

    def refused_root(workspace: Path, notice: dict[str, Any] | None) -> int | None:
        """Bind the recorded data root of the workspace served instead, and say so (`notice`):
        a missing root is refused by name, never moved."""
        try:
            project = opened if opened is not None and held else workspace
            root = held_serve_data_root(workspace, project)
            if root is not None:
                declare(Change("workspace-data-root", {DATA_ROOT_ENV: str(root)}), native=True)
        except WorkspaceDataRootRefusal as error:
            named = {"workspace": str(workspace)}
            return _refusal(
                error.failure_code, error.detail, error.next_action, launch_binding=named
            )
        refuse_copied_workspace(workspace, data_root())  # the entry bound the folder named
        if notice is not None:
            print(json.dumps({FIRST_USE_NOTICE: notice}), flush=True)
        return None

    if opened is not None and not named and selected.workspace.resolve() == opened:
        # It named no workspace and the project has no record: the project's own first use.
        prepare_native_threads(opened)
        install_storage_driver()
        from alphalattice.interface.local_application.goals import (  # lazy: a start naming none
            first_use_begins,
        )

        from .composition.first_use_road import project_first_use  # lazy: a start naming none

        first = project_first_use(opened, opened)
        if first is None or not workspace_in_project(first.workspace, opened):
            code = "local_client.research_workspace_unrecorded"
            words = refusal_words(code)
            session = agent_session(process_config().public)
            begins = first_use_begins(opened, host=None if session is None else session[0])
            return _refusal(
                code,
                f"{begins.pop('detail')} {words['detail'].format(project=opened)}",
                words["next_action"],
                mcp_tool={
                    "server": "alphalattice",
                    "name": "serve_workspace",
                    "arguments": {"workspace": "workspaces/my-research"},
                },
                launch_binding=begins,
            )
        complete = {"status": "COMPLETE", "workspace": str(first.workspace)}
        said = None if first.package is None else complete
        if (refusal := refused_root(first.workspace, said)) is not None:
            return refusal
        return again([*arguments, "--workspace", str(first.workspace)])
    if (
        selected.detach
        and (refusal := detached_refusal(selected.workspace, stop_on_stdin=selected.stop_on_stdin))
        is not None
    ):
        return refusal
    # Before anything loads numpy (the manifest read below does): OpenBLAS reads its ceiling
    # once, as it loads.
    prepare_native_threads(selected.workspace)
    from .composition.research_workspace import (  # lazy: Host manifest
        ResearchWorkspaceError,
        read_research_workspace_manifest,
    )

    note_loaded(
        "alphalattice.interface.local_application.cli_contract",
        read_research_workspace_manifest.__module__,
    )
    try:
        manifest = (
            read_research_workspace_manifest(selected.workspace)
            if (selected.workspace / RESEARCH_WORKSPACE_MANIFEST_NAME).is_file()
            else None
        )
    except ResearchWorkspaceError as error:
        code = str(error)
        if code != "research_workspace.manifest_before_blake3":
            raise
        words = refusal_words(code)
        return _refusal(code, words["detail"], words["next_action"])
    try:
        require_log_schema(data_root())
    except WorkspaceDataRootRefusal as error:
        return _refusal(error.failure_code, error.detail, error.next_action)

    install_storage_driver()
    if manifest is not None and restore_awaits_its_open(selected.workspace):
        from .storage.backup import lost_generation  # lazy: a restored workspace's first start

        lost = lost_generation(selected.workspace, manifest.workspace_id)
        if lost is not None:
            code = "data_layer.restored_tasks_missing"
            words = refusal_words(code)
            return _refusal(
                code,
                words["detail"],
                words["next_action"],
                terminal_command=terminal_restore_command(selected.workspace, lost),
            )

    from alphalattice.interface.local_application.retrieval_environment import (  # lazy: serve
        LOCKED_SETUP_DISCLOSURE,
        LOCKED_SETUP_WORDS,
        fill_command,
        interpreter_path,
        load,
    )

    from .composition.first_use_road import serve_road  # lazy: after data-root admission

    note_loaded(interpreter_path.__module__, serve_road.__module__)

    # Before anything starts: the project's completed first use in another workspace is its
    # daily road, and one still open is where a new workspace's serve goes on instead, unless
    # the person said yes to separate new research or selected a trial workspace.
    if (
        not selected.new_research
        and (manifest is None or manifest.purpose != "TRYOUT")
        and (road := serve_road(selected.workspace, opened=opened)) is not None
    ):
        if "failure_code" in road:
            print(json.dumps(road))
            return 2
        resumed = Path(road["workspace"])
        if resumed != selected.workspace.resolve():  # a held start of it says so itself
            if (refusal := refused_root(resumed, road if opened is None else None)) is not None:
                return refusal
            return again([*arguments, "--workspace", str(resumed)])
        print(json.dumps({FIRST_USE_NOTICE: road}), flush=True)
    arguments = [a for a in arguments if a not in {"--new-research", "--use-this-copy"}]
    interpreter = interpreter_path()
    root = resolve_playpen_root(Path(__file__))
    checkout = (root / "pyproject.toml").is_file()
    packaged = manifest is not None and manifest.evidence_review is not None
    # The Host runs in the declared retrieval environment whenever it exists, so an Evidence
    # package installed while it runs is served by it; a package with none to run in refuses.
    # An installed distribution reads the environment its setup built beside it (`load`).
    held = importlib.util.find_spec("fastembed") is not None if checkout else load()
    child, start = None, attached_child
    if not held and (packaged or (checkout and interpreter.is_file())):
        if not checkout or not interpreter.is_file():
            print(
                json.dumps(
                    {
                        "status": "REFUSED",
                        "failure_code": "local_client.retrieval_environment_required",
                        "next_action": "CREATE_DECLARED_RETRIEVAL_ENVIRONMENT",
                        "setup_command": fill_command(),
                        "network_setup_command": fill_command(offline=False),
                        "offline_setup_command": fill_command(offline=True),
                        "explanation": LOCKED_SETUP_WORDS,
                        "disclosure": LOCKED_SETUP_DISCLOSURE,
                    }
                )
            )
            return 2
        # Detach before a venv trampoline adds its own Job; that Job can mask the caller's.
        if selected.detach:
            return main(
                arguments,
                host_interpreter=interpreter,
                new_research=selected.new_research,
                native_threads_prepared=True,
            )
        child = interpreter
    elif not selected.detach and openmp_search_is_late():
        # A Host loads LightGBM itself, and a Mac with no OpenMP runtime finds scikit-learn's
        # only in a process started with its folder named.
        child, start = Path(sys.executable), started_again
    if child is not None:
        # Inherit cwd/stdin/env. The workspace and input file arguments retain
        # their caller-relative meaning; no source is loaded from a sibling tree.
        # The checkout shim's sys.path bootstrap does not reach a new interpreter.
        # Give that child the same checkout source, even when its environment has
        # dependencies installed without an editable package installation.
        # Its import path is the installation's own source alone, never an inherited one.
        environment = process_config().child_environment()
        environment["PYTHONPATH"] = str(Path(__file__).resolve().parents[3])
        return start(
            [
                str(child),
                "-m",
                "alphalattice.control.product_host.composition.web_launcher",
                *arguments,
            ],
            env=environment,
        )
    return (
        main(arguments, new_research=selected.new_research, native_threads_prepared=True)
        if selected.detach
        else main(arguments, own_process_tree=True, native_threads_prepared=True)
    )


def main(
    argv: list[str] | None = None,
    *,
    host_interpreter: Path | None = None,
    new_research: bool = False,
    own_process_tree: bool = False,
    native_threads_prepared: bool = False,
) -> int:
    """Run the declared command and return its exit status."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument(
        "--port",
        type=int,
        default=0,
        help="0 lets the operating system choose, which is the safe default",
    )
    parser.add_argument("--no-browser", action="store_true")
    add_residency_options(parser)
    parser.add_argument(
        "--stop-on-stdin",
        action="store_true",
        help="For an attached host: stop on a 'stop' line or EOF; join Tasks before exit. With "
        "no standard input held open, nothing ties it and it serves until its process ends.",
    )
    parser.add_argument(
        "--detach",
        action="store_true",
        help="Start the Host as its own process, apart from this shell and its Job, and return "
        "once it serves; `alphalattice host stop` stops it.",
    )
    parser.add_argument(
        "--lang",
        choices=("en", "zh"),
        help="The language of the lines it prints; a launch in its own interpreter receives its "
        "command line's.",
    )
    arguments = parser.parse_args(argv)
    _meant(arguments)
    if arguments.lang is not None:
        ANSWER_LANGUAGE.set(arguments.lang)
    configured = configured_residency()
    if configured is None:
        return refuse_residency_setting()
    arguments.resident_named = arguments.resident  # the launch's own choice, before the default
    arguments.resident = not arguments.no_resident and (arguments.resident or configured)
    marker = consume_secret(HOST_HELD_VARIABLE)
    hold = None if marker is None else marker.reveal()
    held = hold == HOST_HELD
    reply_to_parent = consume_secret(HOST_START_REPLY_VARIABLE) is not None
    typed = marker is None or reply_to_parent  # by itself, or by a line that needs a Host
    serving = process_config().secret(LAUNCH_KEY_VARIABLE) is not None
    if (
        sandboxed := _sandboxed_start(
            arguments, held, serving, new_research=new_research, reply_to_parent=reply_to_parent
        )
    ) is not None:
        return sandboxed if reply_to_parent else _public_start_exit(sandboxed)
    if not native_threads_prepared:
        if (
            arguments.detach
            and (
                refusal := detached_refusal(
                    arguments.workspace, stop_on_stdin=arguments.stop_on_stdin
                )
            )
            is not None
        ):
            return refusal
        prepare_native_threads(arguments.workspace)
    try:
        with _first_of_its_project(arguments, typed=typed and not serving) as stands:
            left = consume_secret(HOST_LEFT_VARIABLE) is not None
            if arguments.detach:
                may_hold = hold == HOST_HELD_IF_DENIED
                with leaves_hosts(left):
                    outcome = _detach(
                        arguments, host_interpreter, new_research, held=held, may_hold=may_hold
                    )
                return outcome if reply_to_parent else _public_start_exit(outcome)
            if (
                process_config().secret(LAUNCH_KEY_VARIABLE) is None
                and (reuse := _reuse_before_launch(arguments.workspace)) is not None
            ):
                return _public_start_exit(reuse)
            # This process serves from here: it runs below the person's foreground programs for its
            # life, before it starts a thread or child of its own, however it was started.
            spawn.lower_worker_priority()
            host_instance = secrets.token_hex(16)
            if own_process_tree:
                if (
                    sys.platform == "win32"
                    and process_config().secret(LAUNCH_KEY_VARIABLE) is not None
                ):
                    # The detached launcher verifies it escaped its caller's Job before
                    # we enter the serving process's own Job.
                    released = sys.stdin.read()
                    if process_config().secret(READY_VARIABLE) is not None and released != "1":
                        return 2
                with served_process(
                    ended=ended_path(arguments.workspace.resolve()), host_instance=host_instance
                ):
                    return _serve(arguments, host_instance, stands)
            return _serve(arguments, host_instance, stands)
    except LocalResearchClientError as pending:
        if (code := str(pending)) != "local_client.host_handover_pending":
            raise  # the launch's own, which the command words
        words = refusal_words(code)
        return _refusal(code, words["detail"], words["next_action"])


def _meant(arguments: argparse.Namespace) -> None:
    """The workspace a start serves: the old place of a project's questions names the one that took
    them over. `made` is whether this start makes it, which it says."""
    arguments.workspace = taken_over_by(arguments.workspace.resolve()) or arguments.workspace
    arguments.made = not (arguments.workspace / RESEARCH_WORKSPACE_MANIFEST_NAME).is_file()


def _root_of_what_stands(arguments: argparse.Namespace, project: Path) -> None:
    """The data root of the workspace that the other start made, or of the project's questions,
    in place of one that this start only inferred."""
    if arguments.made:
        home = questions_of(project)
        root = None if home is None else str(home.parents[1])
    else:
        root = recorded_data_root(arguments.workspace)
    if root is not None and Path(root) != data_root().resolve():
        change = Change("workspace-data-root", {DATA_ROOT_ENV: root}, by_default=True)
        declare(change, native=True)


@contextmanager
def _first_of_its_project(
    arguments: argparse.Namespace, *, typed: bool
) -> Iterator[Callable[[], None]]:
    """A start typed in a terminal that makes a workspace, or names a question's, waits for any
    other first start of its project (`one_start`) and is alone until what it gives is called, once
    its Host serves; a server's own start already is. What the other one made is seen only then, so
    what this one serves, and the data root where nobody named one, are chosen again."""
    with ExitStack() as alone:
        workspace = arguments.workspace.resolve()
        asked = project_asked_in(workspace)
        if typed and (arguments.made or asked is not None):
            project = project_of(workspace) if asked is None else asked
            alone.enter_context(one_start(project))
            _meant(arguments)
            if not process_config().named(DATA_ROOT_ENV):
                _root_of_what_stands(arguments, project)
        yield alone.close


def _serve(
    arguments: argparse.Namespace, host_instance: str, stands: Callable[[], None] = lambda: None
) -> int:
    """Run one Host and drain its work before releasing the service."""
    _utf8(sys.stdout)  # noqa: TID251  # Host lifecycle stream ownership
    _utf8(sys.stderr)  # noqa: TID251  # Host lifecycle stream ownership
    handed = process_config().secret(LAUNCH_KEY_VARIABLE) is not None
    trims_idle = arguments.resident or (not handed and not arguments.no_resident)
    # A detached launch's ready pipe, taken before this Host starts any child of its own.
    named = consume_secret(READY_VARIABLE)
    ready = None if named is None else spawn.inherited(named.reveal(), os.O_WRONLY)

    from alphalattice.capabilities.data.errors import DataError  # lazy: startup refusal
    from alphalattice.control.product_host.composition.local_web_session import (  # lazy: serve
        LocalPortfolioWebSession,
    )

    session = LocalPortfolioWebSession.from_workspace(
        arguments.workspace,
        port=arguments.port,
        host_instance=host_instance,
    )
    session.launched_detached = handed
    if not handed:
        session.idle_timeout_seconds = 0
    # `start` is inside the cleanup boundary, not before it. It acquires a
    # workspace lease and starts a worker before it binds a socket, so a failure
    # part-way through is released by `finally`.
    tied = arguments.stop_on_stdin and _stdin_ties()
    stop, wake = threading.Event(), threading.Event()
    if trims_idle:
        session.residency_wake = wake.set
    shutdown_lock = Lock()
    shutdown_deadline: float | None = None

    def begin_stop() -> float:
        nonlocal shutdown_deadline
        with shutdown_lock:
            if shutdown_deadline is None:
                shutdown_deadline = time.monotonic() + HOST_STOP_SECONDS
            deadline = shutdown_deadline
        stop.set()
        wake.set()
        return deadline

    def stopping() -> dict[str, object]:
        deadline = begin_stop()
        dispatcher = session.dispatcher
        finishing = (
            []
            if dispatcher is None
            else dispatcher._begin_drain(timeout=max(0.0, deadline - time.monotonic()))
        )
        if finishing is None:
            return worded_refusal(
                {"status": "REFUSED", "failure_code": "local_web_session.writer_still_live"}
            )
        return {
            **STOPPING,
            "finishing_task_ids": finishing,
        }

    def watched() -> None:
        _wait_for_stop_on_stdin()
        stopping()

    # The stop is read from the start, so a stop during a slow start (its resume) ends it at the
    # next step instead of after it, past a caller's wait, with its connection left behind.
    session.stop_requested = stop.is_set
    session.stop_host = stopping
    session.shutdown_deadline = begin_stop
    # A detached Host's standard error is its log already; an attached one's is the terminal.
    warnings_log = None if handed else spawn.route_warnings()
    try:
        if tied:
            # Either way of stopping ends the wait: the input's own, or `host stop`.
            threading.Thread(target=watched, daemon=True).start()
        try:
            session.start()
            stands()
        except DataError as error:
            if error.failure.code == "data_layer.root_moved":
                return _refusal(
                    error.failure.code,
                    str(error),
                    "USE_THE_ORIGINAL_DATA_ROOT_OR_RESTORE_A_MACHINE_BACKUP",
                )
            if error.failure.code == "data_layer.extension_unavailable":
                return _refusal(error.failure.code, str(error), "RESTORE_LOCKED_DATA_DEPENDENCIES")
            if error.failure.code != "data_layer.host_running":
                raise
            if handed:
                # The parent reports the holder using its remaining start budget.
                return _refusal(error.failure.code, str(error), _ONCE_MORE)
            return _public_start_exit(_root_held(arguments.workspace, READY_SECONDS))
        if stop.is_set():  # stopped while starting: no launch line, no browser; `finally` stops it
            return 0
        # The launch URL gives the browser that opens it the session, and only it (HB):
        # a script or the QA kit takes it from this line.
        url = session.launch_url

        def needed() -> bool:  # read each time: a Host owing its upgrade composes later
            operations = session.operations
            if operations is None:
                return False
            if operations._years_behind is not None and operations._years_behind.keeps_host():
                return True
            automation = operations.automation
            return automation is not None and automation.keeps_host(operations.goals)

        # A detached launch holds the key it handed over and prints it itself (never on disk).
        shown = re.sub(r"key=[^&#]+", HANDED_KEY, url) if handed else url
        print(f"Portfolio Research workspace: {shown}")
        stops = stop_line(arguments.workspace.resolve())
        print(
            (
                f"Loopback only. Send 'stop' or close stdin, or run {stops}, to stop."
                if tied
                else "Loopback only. No standard input holds this Host, so it serves until "
                f"{stops} or its process ends."
                if arguments.stop_on_stdin
                else f"Loopback only. Ctrl-C or {stops} to stop."
            )
            + ("" if warnings_log is None else f" Log: {warnings_log}")
            + (
                "\n" + str(worded("host.idle", slots={"seconds": session.idle_timeout_seconds}))
                if handed and not trims_idle
                else ""
            ),
            flush=True,
        )
        if not handed and not tied and workbench_step(process_config().public) is None:
            print(person_step(arguments.workspace.resolve(), made=arguments.made), flush=True)
        held = spawn.held_memory()
        if held is not None and held["unproved"]:  # the start says what its budget does
            print(str(worded("host.memory_observed")).format(reason=held["unproved"]), flush=True)
        if ready is not None:  # the launch line is in the log: the launcher may relay it now,
            # before any browser work, which can take longer than the launcher waits
            with suppress(OSError), os.fdopen(ready, "wb", buffering=0) as pipe:
                ready = None
                pipe.write(b"1")
        if not arguments.no_browser:
            webbrowser.open(url)
        elif step := workbench_step(process_config().public):
            if not handed:
                print(str(worded("host.lives_in_this_command")))
            print(step, flush=True)
        if not trims_idle:
            _stop_when_idle(session, stop, needed, stopping)
        else:
            _trim_until_stopped(session, stop, wake, at_terminal=not handed and not tied)
    except KeyboardInterrupt:
        stopping()
        print("\nStopping.")
    finally:
        # The session keeps the writer lease if its shutdown deadline expires.
        try:
            session.stop(deadline=begin_stop())
        finally:
            if ready is not None:  # never served: the launcher reads the pipe's end as the exit
                os.close(ready)
            if warnings_log is not None:
                spawn.route_warnings(False)
    return 0


def _stop_when_idle(
    session: LocalPortfolioWebSession,
    stop: threading.Event,
    needed: Callable[[], bool],
    stopping: Callable[[], object],
) -> None:
    """Look each second whether an idle Host has served long enough, until its stop."""
    looks = Loop("host-idle-stop", stopped=stop.is_set)
    while not stop.wait(looks.left() or 1):  # a timed wait keeps Ctrl-C heard
        with looks:
            if session.dispatcher is not None and session.dispatcher._idle_expired(
                session.idle_timeout_seconds, needed
            ):
                stopping()


def _trim_until_stopped(
    session: LocalPortfolioWebSession,
    stop: threading.Event,
    wake: threading.Event,
    *,
    at_terminal: bool,
) -> None:
    """Trim an idle Host at each due time or on memory pressure, until its stop. A trim that
    fails leaves the Host serving and is tried again after its pause."""
    from alphalattice.control.observation_runtime.telemetry.process_metrics import (  # lazy: RAM
        resident_memory_pressure,
    )

    trims, pressure_at = Loop("host-trim", stopped=stop.is_set), time.monotonic()
    while not stop.is_set():
        wake.clear()
        if stop.is_set():
            break
        delay: float | None = None
        if not trims.left():
            with trims:
                delay = session.seconds_to_trim()
                if delay is not None:
                    now = time.monotonic()
                    pressure = now >= pressure_at and resident_memory_pressure()
                    if now >= pressure_at:
                        pressure_at = now + 60
                    session.trim_idle(memory_pressure=pressure)
                    delay = session.seconds_to_trim()
                    if delay is not None:
                        delay = min(delay, max(0.0, pressure_at - time.monotonic()))
        delay = trims.left() or delay
        if os.name == "nt" and at_terminal:
            delay = 1.0 if delay is None else min(delay, 1.0)  # Ctrl-C at the terminal
        wake.wait(delay)


def _open_launch_log(path: Path) -> BinaryIO:
    """Allow the launcher to retire a refused log while its inherited handle closes."""
    if sys.platform != "win32":
        return path.open("wb")
    import _winapi  # lazy: constants and handle cleanup for the Windows log
    import ctypes  # lazy: native sharing mode for the Windows log
    import msvcrt  # lazy: hand the Windows log handle to Python's file owner
    from ctypes import wintypes  # lazy: native argument and handle types for the Windows log

    create = ctypes.WinDLL("kernel32", use_last_error=True).CreateFileW
    create.argtypes = (
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    )
    create.restype = wintypes.HANDLE
    share = 0x7  # FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE
    handle = create(str(path), _winapi.GENERIC_WRITE, share, None, _winapi.OPEN_EXISTING, 0, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    descriptor = None
    try:
        descriptor = msvcrt.open_osfhandle(handle, os.O_WRONLY | os.O_BINARY)
        return os.fdopen(descriptor, "wb")
    except BaseException as error:
        try:
            if descriptor is None:
                _winapi.CloseHandle(handle)
            else:
                os.close(descriptor)
        except OSError as cleanup:
            error.add_note(f"Closing the detached launch log: {cleanup}")
        raise


__all__ = ["main", "serve_profile"]


if __name__ == "__main__":
    raise SystemExit(main(own_process_tree=True))
