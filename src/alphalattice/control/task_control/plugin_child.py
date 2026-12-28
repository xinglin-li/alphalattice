"""A user's or an agent's plugin run in its own guarded child, as a staging run's executor.

`GuardedPlugin` is the `Plugin` a SANDBOX_SUBPROCESS capability's staging run calls. It starts one
child (`plugin_guard`) under the capability's lease: the lease's timeout ends the tree, its memory
is the tree's budget (the Job's limit on Windows, the cgroup scope on Linux, polled resident memory
on macOS), its threads bound the native libraries, and on Windows the Job holds one process. The
child's working directory and HOME, USERPROFILE, TMP, TEMP, TMPDIR and XDG_CACHE_HOME point into
the run's staging folder, and it inherits no other environment than the system's own names. The
request is JSON-RPC on the child's standard input. Its one answer goes to an unnamed file the
Host opened, or for a held run to a pipe the Host reads as it comes, and the Host reads at most
`ANSWER_BYTES` + 1 bytes of it, a longer answer being none; its error stream, the plugin's
prints, goes nowhere, so no plugin output fills the Host's memory or reaches a refusal. A result
counts only from a child that exited 0. The data stays in the staging folder. Every refusal is by
name with its next step, and whatever the child left in its home folder is removed before the
staging run checks what was staged.

Given `slice`, a Parquet file in the run's staging folder, the child reads the plugin's
parameters from it rather than from the request (`plugin_guard.read_slice`).

Given `started`, the run is held: the child sends its started notification on its answer stream
once its hook has heard its probe, runs the plugin and stays alive, reading its request stream,
and `started` is called the moment that notification is read, so a stop sent from it ends a
running guarded child, never a launch bootstrap. Once `started` returns, the request stream is
closed, the hold's release, unless the run's owner stopped it: its stop ends the tree, and the
stopped run settles as `ExecutionStopped`, raised only once its tree has ended.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from queue import SimpleQueue
from typing import Any
from uuid import uuid4

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.control.task_control import plugin_guard
from alphalattice.control.task_control.plugin_staging import StagingRefused
from alphalattice.control.task_control.source_run import NEXT as SOURCE_NEXT
from alphalattice.control.task_control.source_run import SourceRun
from alphalattice.kernel.config import current as process_config
from alphalattice.kernel.egress import EgressEnded
from alphalattice.kernel.execution import (
    ExecutionStopped,
    cancel_execution,
    carry_cancellation,
    child_process,
    execution_cancellation,
    interrupt_on_execution_stop,
    stop_reason,
)
from alphalattice.kernel.resources import OPENMP_SEARCH, native_worker_thread_settings
from alphalattice.protocols.plugin_contract import (
    ActionInvocation,
    ActionReceipt,
    ExecutionContext,
    Lease,
)
from alphalattice.protocols.plugin_contract.data_source import GET_BYTES

ANSWER_BYTES = 1 << 16
"""The most of the child's answer the Host reads; a longer one is no answer."""
_STREAM_SECONDS = 5.0
"""How long a run's stream threads may take once its tree has ended: its pipes end with it."""
_DETAIL_CHARACTERS = 300
_SYSTEM = ("SYSTEMROOT", "WINDIR", "PATH", "LANG", "LC_ALL", OPENMP_SEARCH)
NEXT = {
    "task_control.plugin_network_refused": (
        "remove the network call, or declare network in the plugin's lease"
    ),
    "task_control.plugin_subprocess_refused": "do the work in the plugin's own process",
    "task_control.plugin_write_outside_staging": (
        "write only inside the run's staging folder, ExecutionContext.staging_dir, never "
        "through a link"
    ),
    "task_control.plugin_import_outside_environment": (
        "import only what the locked environment or the plugin's own files hold"
    ),
    "task_control.plugin_guard_unavailable": "run the plugin on a standard CPython",
    "task_control.plugin_confinement_failed": "rerun; report the system if it recurs",
    "task_control.plugin_staging_label_uncleared": (
        "run as the account that owns the workspace folder, with the right to read and change "
        "its permissions"
    ),
    "task_control.plugin_staging_unentered": (
        "move the workspace to a shorter folder, or enable Windows long paths"
    ),
    "task_control.plugin_staging_unlabelable": (
        "run as the account that owns the workspace folder, with the right to change its "
        "permissions"
    ),
    "task_control.plugin_failed": "repair the plugin's error and rerun",
    "task_control.plugin_child_unanswered": "rerun; report the system if it recurs",
    "task_control.source_library_failed": SOURCE_NEXT["task_control.source_library_failed"],
    "task_control.source_rows_invalid": (
        "return a list of rows, each with exactly the columns its part has, as the source gave them"
    ),
}
"""What to do about each refusal of a guarded child."""


@dataclass(frozen=True, slots=True)
class GuardedRun:
    """One guarded run's receipt, and how its memory stands against its lease."""

    receipt: ActionReceipt
    lifetime_peak_bytes: int | None
    """The child's own high-water mark, read once at its end where its system keeps one."""
    capped: bool
    """Whether a native limit held its tree to the lease (`spawn.TreeRun.capped`)."""
    staged: Mapping[str, Any] | None = None
    """The file a data source staged its rows in, and how many it holds."""

    @property
    def lease_proved(self) -> bool:
        """Whether its peak is proved against the lease, not only sampled: a native limit held
        it, or its system's high-water mark read it."""
        return self.capped or self.lifetime_peak_bytes is not None


@dataclass(frozen=True)
class GuardedPlugin:
    """One invocation of a plugin's verified entry and source bytes, run in a guarded child."""

    entry: str
    sources: Mapping[str, bytes]
    invocation: ActionInvocation
    slice: Path | None = field(default=None, kw_only=True)
    source: SourceRun | None = field(default=None, kw_only=True)
    """What answers a data source's requests; its child asks it for as long as it runs."""

    def __call__(
        self, context: ExecutionContext, started: Callable[[], None] | None = None
    ) -> ActionReceipt:
        """Run the plugin in `context`'s staging folder under its lease and receipt its run;
        given `started`, hold the run and call `started` once its guarded child is running."""
        return self.guarded(context, started).receipt

    def guarded(
        self, context: ExecutionContext, started: Callable[[], None] | None = None
    ) -> GuardedRun:
        """Run it as `__call__` does, keeping how its memory stands against its lease."""
        home = context.staging_dir / plugin_guard.HOME
        home.mkdir()
        lease = context.lease
        request = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "plugin.run",
            "params": {
                "entry": self.entry,
                "sources": {
                    path: base64.b64encode(body).decode() for path, body in self.sources.items()
                },
                "params": self.invocation.model_dump(mode="json")["params"],
                "staging_dir": str(context.staging_dir),
                "context": context.model_dump(mode="json"),
                "hold": started is not None,
                "slice": None if self.slice is None else str(self.slice),
                "source": None
                if self.source is None
                else self.source.source.model_dump(mode="json"),
            },
        }
        body = (json.dumps(request) + "\n").encode()
        exited, frame = None, b""
        try:
            if self.source is not None:
                completed, frame = _answering(home, lease, body, self.source, started)
            elif started is None:
                with tempfile.TemporaryFile(buffering=0) as answer:  # the child cannot name it
                    completed = start_child(home, lease, answer, input=body)
                    frame = file_answer(answer.fileno())
            else:
                completed, frame = _held(home, lease, body, started)
            exited = completed.returncode
        except subprocess.TimeoutExpired as error:
            raise StagingRefused(
                "task_control.plugin_lease_timeout",
                "make the plugin faster or declare a longer timeout in its lease",
            ) from error
        except spawn.TreeMemoryLimit as error:
            raise lease_memory_refused(error.held_bytes, lease) from error
        finally:
            try:  # a child that refused before labelling left nothing to clear
                if sys.platform == "win32" and not refused_unlabelled(exited, frame):
                    _clear_labels(context.staging_dir, exited, frame)
            finally:
                shutil.rmtree(home)
        result = child_answer(completed.returncode, frame)
        receipt = self.invocation.staged_receipt(
            context.invocation_id,
            wall_ms=result["wall_ms"],
            peak_bytes=measured_peak(completed.peak_bytes, result),
        )
        return GuardedRun(
            receipt, result["lifetime_peak_bytes"], completed.capped, result.get("staged")
        )


def measured_peak(tree: int | None, result: Mapping[str, Any]) -> int:
    """A run's peak as something read it: its tree's owner (`peak_source`), else the child, its
    system's high-water mark before what it held at its end. One nothing read is refused: a
    receipt never says 0 for a memory nobody saw."""
    if read := tree or result["lifetime_peak_bytes"] or result["private_bytes"]:
        return int(read)
    code = "task_control.plugin_child_unanswered"
    raise StagingRefused(code, f"nothing read the memory its run held; {NEXT[code]}")


def lease_memory_refused(held_bytes: int, lease: Lease) -> StagingRefused:
    """A run that held more memory than its lease: what it held, what the lease declares, and the
    line that raises it."""
    return StagingRefused(
        "task_control.plugin_lease_memory",
        f"it held {held_bytes:,} bytes of memory and its lease declares {lease.memory_bytes:,}; "
        "use less memory, or raise lease.memory_bytes in plugin.json",
    )


def refused_unlabelled(returncode: int | None, frame: bytes) -> bool:
    """Whether the child's validated answer (`child_answer`) is its staging refusal, which
    `label_low` raises before it sets any label: the folder may then refuse the clear too (the
    WRITE_OWNER or READ_CONTROL it lacked), so its clear would replace the named refusal. A child
    with no exit, an unanswered frame, a result or any other refusal is cleared."""
    if returncode is None:
        return False
    try:
        child_answer(returncode, frame)
    except StagingRefused as refused:
        return refused.code == plugin_guard.UNLABELABLE
    return False


def file_answer(answer: int) -> bytes:
    """An unheld child's answer from the unnamed file it wrote, read from its start straight from
    the file (`os.read`): at most `ANSWER_BYTES` + 1 bytes, and not one byte past them is read."""
    os.lseek(answer, 0, os.SEEK_SET)
    return _read_at_most(answer, ANSWER_BYTES + 1)


def read_answer(answer: int, started: Callable[[], None], release: Callable[[], None]) -> bytes:
    """A held run's reading of its child's answer stream, straight from the stream (`os.read`):
    a first line that is the child's started notification calls `started` the moment it arrives;
    then `release` lets the hold end; then at most `ANSWER_BYTES` + 1 bytes are the answer, and
    not one byte past them is taken from the stream, so no answer fills the Host's memory: a
    longer one is none."""
    notice = plugin_guard.STARTED_NOTICE.encode()
    first = _read_at_most(answer, len(notice))
    if first == notice:
        if _read_at_most(answer, 1) == b"\r":  # a Windows text stream's line end
            _read_at_most(answer, 1)
        started()
        first = b""
    release()
    return first + _read_at_most(answer, ANSWER_BYTES + 1 - len(first))


def _read_at_most(stream: int, size: int) -> bytes:
    """Up to `size` bytes from `stream`, fewer only at its end, and never more."""
    parts, left = list[bytes](), size
    while left > 0 and (part := os.read(stream, left)):
        parts.append(part)
        left -= len(part)
    return b"".join(parts)


def _held(
    home: Path, lease: Lease, body: bytes, started: Callable[[], None]
) -> tuple[child_process.TreeRun[Any], bytes]:
    """Run a held child: one thread, under its owner's cancellation, sends its request, hears its
    started notification, calls `started` and then releases the hold by closing the request
    stream, unless the owner stopped the run, whose stop ends the tree; it reads the answer."""
    reply, answer = os.pipe()
    request_stream, kept = os.pipe()
    frames: list[bytes] = []
    converse = threading.Thread(
        target=carry_cancellation(partial(_converse, kept, reply, body, started, frames))
    )
    try:
        converse.start()
        completed = start_child(home, lease, answer, stdin=request_stream)
    finally:
        os.close(answer)  # the child's ends: its tree has ended, so the streams end with it
        os.close(request_stream)
        converse.join(_STREAM_SECONDS)
    return completed, frames[0] if frames else b""


def _converse(
    kept: int, reply: int, body: bytes, started: Callable[[], None], frames: list[bytes]
) -> None:
    """The held run's side of its child's two streams (`_held`)."""
    request = [kept]

    def release() -> None:  # the owner's end of the hold, unless its stop ends the tree
        if stop_reason() is None and request:
            os.close(request.pop())

    try:
        _write_whole(kept, body)
        frames.append(read_answer(reply, started, release))
    finally:
        for end in (reply, *request):
            os.close(end)


def _answering(
    home: Path,
    lease: Lease,
    body: bytes,
    source: SourceRun,
    started: Callable[[], None] | None,
) -> tuple[child_process.TreeRun[Any], bytes]:
    """Run a data source's child and answer it while it runs: one thread hears it, another sends
    its request and each answer, so neither side waits for the other to read. What ends the run,
    `source`'s own refusal or the owner's stop, ends the child and the request that is out."""
    reply, answer = os.pipe()
    request_stream, kept = os.pipe()
    asked: SimpleQueue[Mapping[str, Any] | None] = SimpleQueue()
    frames, run = [b""], uuid4()

    def end(error: Exception) -> None:
        source.refused = error
        cancel_execution(run)

    unwatch = interrupt_on_execution_stop(lambda: cancel_execution(run))
    try:
        if (reason := stop_reason()) is not None:
            raise ExecutionStopped(reason)
        with execution_cancellation(run):
            threads = [
                threading.Thread(target=carry_cancellation(partial(_guarding, end, work)))
                for work in (
                    partial(_hear, reply, asked, started or (lambda: None), frames),
                    partial(_send, kept, body, asked, source),
                )
            ]
            for thread in threads:
                thread.start()
            try:
                completed = start_child(home, lease, answer, stdin=request_stream)
            finally:
                source.end()
                os.close(answer)  # the child's ends: its tree has ended, so the streams end too
                os.close(request_stream)
                for thread in threads:
                    thread.join(_STREAM_SECONDS)
                source.clear()
    except ExecutionStopped as stopped:
        if source.refused is not None:
            raise source.refused from None
        raise ExecutionStopped(stop_reason() or str(stopped)) from stopped
    finally:
        unwatch()
    if source.refused is not None:
        raise source.refused
    return completed, frames[0]


def _guarding(end: Callable[[Exception], None], work: Callable[[], None]) -> None:
    """A stream thread's work, whose fault ends the run rather than leaving it to its timeout."""
    try:
        work()
    except EgressEnded:
        pass  # the run ended first
    except Exception as error:
        if stop_reason() is None:
            end(error)


def _hear(
    reply: int,
    asked: SimpleQueue[Mapping[str, Any] | None],
    started: Callable[[], None],
    frames: list[bytes],
) -> None:
    """Read the child's lines: its started notification, each request, and its one answer with
    whatever follows it, which makes it none (`child_answer`)."""
    held = b""
    try:
        for part in iter(partial(os.read, reply, 1 << 16), b""):
            held += part
            while frames[0] == b"" and b"\n" in held:
                line, _, held = held.partition(b"\n")
                method = _method(line)
                if method == "source.get":
                    asked.put(json.loads(line))
                elif method == "plugin.started":
                    started()
                else:  # its answer, or no line of ours, which `child_answer` refuses
                    frames[0] = line + b"\n"
            if frames[0] or len(held) > ANSWER_BYTES:
                frames[0], held = (frames[0] + held)[: ANSWER_BYTES + 1], b""
    finally:
        os.close(reply)
        asked.put(None)


def _send(
    kept: int, body: bytes, asked: SimpleQueue[Mapping[str, Any] | None], source: SourceRun
) -> None:
    """Send the child its request, then the answer to each of its own as it is fetched."""
    try:
        _write_whole(kept, body)
        for frame in iter(asked.get, None):
            if stop_reason() is not None:
                return
            result = source.answer(frame.get("params") or {})
            line = {"jsonrpc": "2.0", "id": frame.get("id"), "result": result}
            _write_whole(kept, (json.dumps(line) + "\n").encode())
    finally:
        os.close(kept)


def _method(line: bytes) -> object:
    """What a child's line asks for; None for its answer and for a line that is no request."""
    try:
        frame = json.loads(line) if len(line) <= GET_BYTES else None
    except ValueError:
        return None
    return frame.get("method") if isinstance(frame, dict) else None


def _write_whole(stream: int, body: bytes) -> None:
    unsent = memoryview(body)
    with suppress(OSError):  # a child that ended before reading it all
        while unsent:
            unsent = unsent[os.write(stream, unsent) :]


def start_child(
    home: Path, lease: Lease, answer: Any, *, python: Path | None = None, **request: Any
) -> child_process.TreeRun[Any]:
    """Start the guarded child under its lease, its answer stream given, and wait for its end.
    On Windows it starts in its interpreter's own folder and enters its home itself
    (`plugin_guard.confine`): CreateProcess takes no working directory past MAX_PATH, which a
    home in a deep workspace passes, even where long paths are enabled. A `python` of another
    environment runs the guard from its file, for it has none of our packages, and is given the
    proxy settings of `request`'s `way_out`."""
    way_out = request.pop("way_out", None)
    command = child_command(plugin_guard.__name__, python)
    environment = child_environment(home, lease.threads, python)
    if way_out is not None:
        environment |= dict.fromkeys(("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"), way_out)
    return spawn.run(
        command,
        **request,
        stdout=answer,
        stderr=subprocess.DEVNULL,
        timeout=lease.timeout_ms / 1000,
        cwd=Path(command[0]).parent if sys.platform == "win32" else home,
        env=environment,
        process_kind="plugin_child",
        leased_memory=lease.memory_bytes,
        active_processes=1,
    )


def child_command(module: str, other: Path | None = None) -> list[str]:
    """A guarded child's command: `module` in the interpreter itself, so the Job's one process
    is the plugin's. A Windows venv's launcher would start the interpreter as a second one. An
    `other` environment's Python is given the module's file."""
    if other is not None:
        file = str(sys.modules[module].__file__)
        return [str(_base_python(other)), "-I", "-B", "-S", file]  # `plugin_guard` lets its site in
    python = sys.executable
    if sys.platform == "win32" and sys.prefix != sys.base_prefix:
        python = getattr(sys, "_base_executable", python)
    return [python, "-I", "-B", "-m", module]


def _base_python(python: Path) -> Path:
    """The interpreter behind an environment's launcher on Windows, as its own file names it."""
    if sys.platform != "win32":
        return python
    lines = (python.parents[1] / "pyvenv.cfg").read_text(encoding="utf-8").splitlines()
    told = {name.strip(): value.strip() for name, _, value in (x.partition("=") for x in lines)}
    return Path(told["home"]) / python.name


def child_environment(home: Path, threads: int, other: Path | None = None) -> dict[str, str]:
    """A guarded child's whole environment: the system's own names, its home and its threads."""
    inherited = process_config().child_environment()
    environment = {name: inherited[name] for name in _SYSTEM if name in inherited}
    environment.update(dict.fromkeys(plugin_guard.REDIRECTED, str(home)))
    environment.update(native_worker_thread_settings(threads))
    if sys.platform == "win32" and (other is not None or sys.prefix != sys.base_prefix):
        # the venv the interpreter reads
        environment["__PYVENV_LAUNCHER__"] = sys.executable if other is None else str(other)
    return environment


def _clear_labels(staging: Path, returncode: int | None, frame: bytes) -> None:
    """The guard's cleanup of the run's labels, its named refusal returned by that name, caused
    by the guard's refusal and carrying the child's own outcome as its context: the child's
    refusal by name, or its unanswered stop. A child stopped by its lease is already the
    exception in flight, and is the context as it is."""
    try:
        plugin_guard.clear_labels(str(staging))
    except plugin_guard.Refused as refused:
        named = StagingRefused(refused.code, f"{refused.detail}; {NEXT[refused.code]}")
        if returncode is not None:
            try:
                child_answer(returncode, frame)
            except StagingRefused:
                raise named from refused  # raised while the child's outcome is handled
        raise named from refused


def child_answer(
    returncode: int, frame: bytes, shown: Callable[[str], str] = str
) -> Mapping[str, Any]:
    """The result of a child that exited 0 with its one JSON-RPC answer, or the refusal by name
    its answer carries, with the hook's record; anything else is no answer, refused with the
    exit status alone. `shown` gives a refusal's words as they may be read, before they are cut."""
    unanswered = StagingRefused(
        "task_control.plugin_child_unanswered",
        f"exit {returncode}; {NEXT['task_control.plugin_child_unanswered']}",
    )
    named: StagingRefused | None = None
    try:
        if len(frame) > ANSWER_BYTES:
            raise ValueError("the answer is longer than its bound")
        (line,) = frame.decode("utf-8").splitlines()
        answer = json.loads(line)
        if answer.get("jsonrpc") != "2.0" or answer.get("id") != 1:
            raise ValueError("not this request's answer")
        if "error" in answer:
            data = answer["error"]["data"]
            code, detail = data["code"], shown(str(data["detail"]))[:_DETAIL_CHARACTERS]
            refusals = tuple(
                {key: shown(str(value))[:_DETAIL_CHARACTERS] for key, value in item.items()}
                for item in data["refusals"]
            )
            if code not in NEXT:
                raise ValueError("an unregistered refusal")
            named = StagingRefused(code, f"{detail}; {NEXT[code]}", refusals)
        else:
            result: Mapping[str, Any] = answer["result"]
            held = [result.get(name, -1) for name in ("lifetime_peak_bytes", "private_bytes")]
            if (
                returncode != 0
                or not (type(wall := result.get("wall_ms")) is int and wall >= 0)
                or not all(one is None or (type(one) is int and one >= 0) for one in held)
            ):
                raise ValueError("a result without a clean exit")
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise unanswered from error
    if named is not None:
        raise named
    return result
