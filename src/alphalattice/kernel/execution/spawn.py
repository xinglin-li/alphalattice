"""Start external processes with bounded, quiet, isolated execution.

``scripts/create_gpu_environment.py`` remains outside this owner under the no-GPU fence.
The ambient Job probe adds no Job, so its measurement sees the caller's Job.
UI QA scene services use ready-service breakaway and are stopped by ``scenes.py down``.
"""

from __future__ import annotations

import codecs
import ctypes
import errno
import json
import logging
import math
import multiprocessing
import multiprocessing.connection
import os
import select
import signal
import subprocess
import sys
import threading
import time
import warnings
from collections.abc import Callable, Iterable, Iterator, Mapping
from concurrent.futures import ProcessPoolExecutor
from contextlib import ExitStack, closing, contextmanager, suppress
from ctypes import wintypes
from functools import partial
from multiprocessing.context import BaseContext
from pathlib import Path
from sys import _getframe
from typing import TYPE_CHECKING, Any, Literal, Protocol, Self

from alphalattice.kernel.files import pause, replace_with_retry
from alphalattice.kernel.resources import (
    TaskResource,
    active_task_resources,
    register_task_resource,
    worker_width,
)
from alphalattice.kernel.telemetry import label, memory_sample, private_bytes

from .cancel import ExecutionStopped, interruptible, stop_reason
from .darwin_tree import DarwinTree
from .darwin_tree import start as start_darwin
from .linux_pool import GuardedWorker, start_guarded_worker
from .linux_scope import LinuxScope, enable_child_subreaper, is_host_observer
from .linux_scope import attach as attach_linux_scope
from .linux_scope import available as linux_scope_available
from .linux_scope import own_group as linux_scope_group
from .linux_scope import release_limit as release_linux_limit
from .linux_scope import start as start_linux_scope
from .linux_scope import worker_scope as linux_worker_scope

if sys.platform == "win32":
    import _winapi
    import msvcrt

DEFAULT_TIMEOUT = 300.0
REAP_TIMEOUT = 5.0
_OBSERVER_READY_SECONDS = 2 * REAP_TIMEOUT + 1
_LOG = logging.getLogger(__name__)


class TreeMemoryLimit(RuntimeError):
    """The tree reached its memory budget and was stopped."""

    failure_class = "spawn.tree_memory_limit"

    def __init__(self, message: str, held_bytes: int = 0) -> None:
        """Name the tree and what it held: its whole budget, or the peak read past it."""
        super().__init__(message)
        self.held_bytes = held_bytes


TREE_MEMORY_EXIT_CODE = 137
"""The exit code of a Windows tree its memory budget ended, as a POSIX shell reports a tree ended
by SIGKILL: an ended Host never exits 0."""


class TreeRun[T](subprocess.CompletedProcess[T]):
    """A finished child with its owned tree's peak as its TreeMemory read it, which reading
    that is (`TreeMemory.source`), both None for a child run with no tree memory, and whether a
    native limit held the tree to its budget (`TreeMemory.capped`). A child that ended before a
    reading saw it is unmeasured: its peak is None, never 0, and its source is ``unmeasured``."""

    def __init__(
        self, args: Any, returncode: int, stdout: T, stderr: T, memory: TreeMemory | None
    ) -> None:
        """Keep the child's result and, where its tree had memory, that memory's peak."""
        super().__init__(args, returncode, stdout, stderr)
        self.peak_bytes = None if memory is None else memory.peak_bytes or None
        self.peak_source = None
        if memory is not None:
            self.peak_source = memory.source if memory.peak_bytes else "unmeasured"
        self.capped = memory is not None and memory.capped


type TreeReading = tuple[int, int] | str | None
"""What a tree holds and its budget, in bytes; None with no budget; else why it was not read."""


def held_within(budget: int | None, read: Callable[[], int | str | None] | None) -> TreeReading:
    """One reading of a tree against its budget: `read` answers the bytes it holds, why they
    are incomplete, or None when it could not be read."""
    if budget is None:
        return None
    try:
        held = None if read is None else read()
    except (OSError, RuntimeError, ValueError):
        held = None
    if held is None:
        return f"the Host's tree could not be read against its {budget} bytes"
    return held if isinstance(held, str) else (held, budget)


ReservationOutcome = Literal["admitted", "refused", "unprovable"]
"""How the serving tree's one ledger answered a reservation (`TreeMemory.reserve`)."""


class TreeReservation:
    """One charge against the serving tree's budget: admitted, holding its bytes in the tree's one
    ledger until it is released; refused or unprovable, holding nothing, with why (`why`; None
    when the tree has no budget)."""

    def __init__(
        self,
        memory: TreeMemory | None,
        outcome: ReservationOutcome,
        why: str | None = None,
    ) -> None:
        """Bind the ledger that holds an admitted charge, and how it was answered."""
        self._memory = memory
        self.outcome: ReservationOutcome = outcome
        self.why = why

    def release(self) -> None:
        """Return an admitted charge once, then tell the ledger's watchers, outside its lock."""
        memory, self._memory = self._memory, None
        if memory is None:
            return
        with memory._reserve_lock:
            memory._reservations.pop(self, None)
        for notify in tuple(memory._watchers):
            notify()


class TreeMemory:
    """Track one owned tree's aggregate peak and apply its declared policy."""

    def __init__(self, kind: str, budget_bytes: int | None, mode: str) -> None:
        """Bind a kind's declared budget and the mode for this tree."""
        self.kind = kind
        self.budget_bytes = budget_bytes
        self.mode = mode
        self.peak_bytes = 0
        self.breached = False
        self.unproved: str | None = None
        self._reserve_lock = threading.Lock()
        self._reservations: dict[TreeReservation, int] = {}
        """The one ledger: each unreleased reservation, a buffer or a study, and its bytes."""
        self._base = 0
        """What the tree held when the ledger last took its first reservation."""
        self._watchers: set[Callable[[], None]] = set()
        self.read_bytes: Callable[[], int | str | None] | None = None
        """The Host's one reading of what its tree holds, its private bytes, as its owner binds
        it (`memory_reading`), or why it is incomplete; None while it cannot be read."""
        self.source: str | None = None
        """Which reading its peak is, set by the owner that observes it: the Windows Job's
        lifetime peak (``windows_job_peak``); else a sample, so a short rise between two reads
        can be missed: the highest anonymous bytes a Linux cgroup's memory.stat showed at its
        events and at least once a second (``cgroup_anon_sample``), or the highest sum of its
        members' private bytes the tree watcher read each second (``tree_watcher_sample``)."""
        self.capped = False
        """Whether a native limit held the tree to its budget (the Windows Job's memory limit,
        a Linux cgroup's memory.max): a tree that ends unbroken under one stayed within it,
        whatever its peak reading."""
        self.ended: tuple[Path, dict[str, str]] | None = None
        """Where an enforced breach is recorded, with the owner's fields, before the tree ends:
        a tree that holds its own process (the Host's) can answer nothing once ended."""
        self.parents: Callable[[], dict[int, int]] | None = None
        """The tree's processes and their parents, where its owner can list them (the Windows
        Job's), so its reading takes no snapshot of the whole system (`tree_reading`)."""
        self.members: Callable[[], list[dict[str, object]]] | None = None
        """The tree's members as its owner reads them: each one's commit and resident bytes,
        largest commit first. A breach records them, so an ended tree names its holders: the
        budget counts commit, which can run far past what the members hold resident."""
        self.end_members: Callable[[float], list[int]] | None = None
        """End the tree's members but its root by a deadline, as its owner counts them, and name
        them (`end_current_tree`)."""
        self.close_by: float | None = None
        """A stop past its bound's deadline (`end_current_tree`): the serving scope's close then
        waits only for what it leaves, so the process's end lands within the same bound."""

    def __getstate__(self) -> dict[str, object]:
        """The copy a spawned observer receives (the Linux Host's): its budget and policy, never
        the serving process's admission lock, reservations or their watchers, which stay here."""
        state = dict(self.__dict__)
        del state["_reserve_lock"]
        return state | {
            "read_bytes": None,
            "parents": None,
            "members": None,
            "end_members": None,
            "_reservations": {},
            "_watchers": set(),
        }

    def __setstate__(self, state: dict[str, object]) -> None:
        """Rebuild a received copy with its own admission lock."""
        self.__dict__.update(state)
        self._reserve_lock = threading.Lock()

    @property
    def enforce(self) -> bool:
        """A tree with no declared budget only observes, regardless of mode."""
        return self.mode == "enforce" and self.budget_bytes is not None

    def reserve(
        self, amount: int | Callable[[TreeReading], int], *, force: bool = False
    ) -> TreeReservation:
        """Charge bytes to the one ledger while the tree stays within its budget, or, by `force`,
        past it. What is reserved may not be used yet, so the tree may still reach what it held
        at the first unreleased reservation plus every one, or what it holds now if that is more,
        and these bytes beside: a reservation already used is in the reading, and counts once.
        Growth nobody reserved shows only once it passes what the reservations still promise.
        One reading decides, and a callable `amount` is taken from it under the ledger's lock.
        Unprovable, charging nothing, with no budget or no whole reading."""
        with self._reserve_lock:
            reading = held_within(self.budget_bytes, self.read_bytes)
            additional = amount(reading) if callable(amount) else amount
            if not isinstance(reading, tuple):
                return TreeReservation(None, "unprovable", reading)
            held, budget = reading
            base = self._base if self._reservations else held
            reach = max(held, base + sum(self._reservations.values())) + additional
            if reach > budget and not force:
                why = f"the Host's tree may reach {reach} of its {budget} bytes"
                return TreeReservation(None, "refused", why)
            reservation, self._base = TreeReservation(self, "admitted"), base
            self._reservations[reservation] = additional
        return reservation

    def watch(self, notify: Callable[[], None]) -> None:
        """Call `notify` after each release, outside the ledger's lock."""
        self._watchers.add(notify)

    def unprove(self, reason: str) -> None:
        """Observe a budget whose native enforcement could not be proved, naming why."""
        self.mode, self.unproved = "observe", reason
        _LOG.warning("spawn.memory_observed: kind=%s reason=%s", self.kind, reason)

    def _details(self) -> str:
        budget = "undeclared" if self.budget_bytes is None else self.budget_bytes
        return (
            f"kind={self.kind} budget_bytes={budget} peak_bytes={self.peak_bytes} mode={self.mode}"
        )

    def observe(self, measured_bytes: int, *, limit_event: bool = False) -> bool:
        """Record an aggregate charge and tell the owner whether to end the tree."""
        self.peak_bytes = max(self.peak_bytes, measured_bytes)
        if self.budget_bytes is None or (not limit_event and self.peak_bytes <= self.budget_bytes):
            return False
        if not self.breached:
            self.breached = True
            members, absent = self._held_members()
            _LOG.warning("spawn.tree_memory_limit: %s", self._details())
            _LOG.warning("spawn.tree_memory_members: %s", json.dumps(members or absent))
            if self.enforce:
                self._record_end(members, absent)
        return self.enforce

    def _held_members(self) -> tuple[list[dict[str, object]] | None, str | None]:
        """The members the owner reads at a breach, or why there are none: no reader bound, an
        unreadable tree, or one the system had already ended. Never a delay past one walk."""
        if self.members is None:
            return None, "no member reader bound"
        try:
            rows = self.members()
        except (OSError, RuntimeError, ValueError, MemoryError) as error:
            return None, f"unreadable: {type(error).__name__}"
        return (rows, None) if rows else (None, "the tree had ended before it was read")

    def _record_end(
        self, members: list[dict[str, object]] | None = None, absent: str | None = None
    ) -> None:
        """Write the breach where `ended` names, whole or not at all; a failed write never
        delays the end."""
        if self.ended is None:
            return
        with suppress(OSError, MemoryError):
            path, fields = self.ended
            body = {
                "failure_code": TreeMemoryLimit.failure_class,
                "kind": self.kind,
                "budget_bytes": self.budget_bytes,
                "peak_bytes": self.peak_bytes,
                **({"members": members} if members is not None else {"members_absent": absent}),
                **fields,
            }
            temporary = path.with_name(f"{path.name}.{os.getpid()}.partial")
            temporary.write_text(json.dumps(body), encoding="utf-8")
            replace_with_retry(temporary, path)

    def finish(self) -> None:
        """Record the measured peak and policy at the tree's end."""
        _LOG.info("spawn.tree_memory: %s", self._details())

    def check(self) -> None:
        """Raise the named refusal for a tree ended by its budget."""
        if self.enforce and self.breached:
            held = max(self.peak_bytes, self.budget_bytes or 0)  # a sample can miss its end
            raise TreeMemoryLimit(f"spawn.tree_memory_limit: {self._details()}", held)


if TYPE_CHECKING:
    _PipedProcess = subprocess.Popen[bytes]
else:  # Popen[bytes] is no base class at run time
    _PipedProcess = subprocess.Popen


class PipedService(_PipedProcess):
    """A piped service `start_piped` started: a process that ends and reaps itself (`end`)."""

    def end(self, *, kill: bool, seconds: float) -> None:
        """End this service and reap it on its own exit: killed at once, or with its input closed
        and killed if it has not returned within `seconds`; each wait blocks on the process
        (`Popen.wait`), never sampling it."""
        assert self.stdin is not None
        if kill:
            self.kill()
        else:
            self.stdin.close()
        try:
            self.wait(timeout=seconds)
        except subprocess.TimeoutExpired:
            self.kill()
            self.wait(timeout=seconds)


def start_piped(args: list[str]) -> PipedService:
    """Start the Host log reader's single service, returned by its Host owner and labelled
    with its kind, log_reader."""
    process = PipedService(
        args,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    label(process.pid, "log_reader")
    return process


@contextmanager
def below_normal_thread() -> Iterator[bool]:
    """Run the block on this thread at below-normal priority (Windows); elsewhere as it is.

    Yields whether the priority was lowered.
    """
    if sys.platform != "win32":
        yield False
        return
    # Its own prototypes: an untyped call truncates the thread's pseudo-handle and fails.
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentThread.restype = wintypes.HANDLE
    kernel.GetThreadPriority.argtypes = (wintypes.HANDLE,)
    kernel.SetThreadPriority.argtypes = (wintypes.HANDLE, ctypes.c_int)
    thread = kernel.GetCurrentThread()
    before = kernel.GetThreadPriority(thread)
    lowered = bool(kernel.SetThreadPriority(thread, -1))  # THREAD_PRIORITY_BELOW_NORMAL
    try:
        yield lowered
    finally:
        if lowered:
            kernel.SetThreadPriority(thread, before)


WORKER_NICENESS = 10
"""A POSIX worker's niceness: below the person's foreground programs, as Windows' below-normal
class is; the processes a worker starts inherit it."""


def lower_worker_priority() -> None:
    """Keep a worker, or the Host, below the person's foreground processes, from its start. An app's
    sandbox may refuse it: it is a courtesy, so the work starts all the same, at the priority it
    was given."""
    with suppress(PermissionError):
        _lower_priority()


def _lower_priority() -> None:
    """On Windows the below-normal class, elsewhere `WORKER_NICENESS`; what the process starts
    inherits either. Linux keeps a niceness per thread, so every thread already running is lowered
    too."""
    if sys.platform == "win32":
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        kernel.GetPriorityClass.argtypes = (wintypes.HANDLE,)
        kernel.GetPriorityClass.restype = wintypes.DWORD
        kernel.SetPriorityClass.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        kernel.SetPriorityClass.restype = wintypes.BOOL
        process = kernel.GetCurrentProcess()
        if kernel.GetPriorityClass(process) not in (
            subprocess.IDLE_PRIORITY_CLASS,
            subprocess.BELOW_NORMAL_PRIORITY_CLASS,
        ) and not kernel.SetPriorityClass(process, subprocess.BELOW_NORMAL_PRIORITY_CLASS):
            raise ctypes.WinError(ctypes.get_last_error())
    else:
        current = os.nice(0)
        if current < WORKER_NICENESS:
            os.nice(WORKER_NICENESS - current)
        if sys.platform.startswith("linux"):
            for task in os.listdir("/proc/self/task"):
                with suppress(ProcessLookupError):  # a thread that ended meanwhile
                    if os.getpriority(os.PRIO_PROCESS, int(task)) < WORKER_NICENESS:
                        os.setpriority(os.PRIO_PROCESS, int(task), WORKER_NICENESS)


@contextmanager
def parent_channel(args: list[str], options: dict[str, Any]) -> Iterator[list[str]]:
    """Keep a parent's pipe open for a child that watches it. The Windows Job already owns it."""
    if sys.platform == "win32":
        yield args
        return
    read, write = os.pipe()
    with os.fdopen(read, "rb") as child_end, os.fdopen(write, "wb"):
        options["pass_fds"] = (*options.get("pass_fds", ()), child_end.fileno())
        yield [*args, str(child_end.fileno())]


def watch_spawn_parent(pipe: int) -> None:
    """End a one-shot child when its spawn owner disappears, including during native work."""
    os.set_inheritable(pipe, False)
    threading.Thread(target=watch_parent, args=(pipe,), name="parent-watch", daemon=True).start()


def watch_parent(pipe: int | None = None) -> None:
    """End a kept worker after its parent's sentinel becomes ready."""
    if pipe is None:
        parent = multiprocessing.parent_process()
        if parent is not None:
            multiprocessing.connection.wait([parent.sentinel])
    else:
        with os.fdopen(pipe, "rb", buffering=0) as owner:
            owner.read(1)
    os._exit(3)


class ProcessObservations(Protocol):
    """Use the caller's process inventory and wait implementation."""

    @property
    def NoSuchProcess(self) -> type[Exception]:
        """Identify a process that exited before inspection."""
        ...

    @property
    def STATUS_ZOMBIE(self) -> str:
        """Identify an exited process whose parent has yet to reap it."""
        ...

    def Process(self, pid: int, /) -> Any:
        """Return the process identified by its PID."""
        ...

    def process_iter(self) -> Iterable[Any]:
        """Enumerate observed processes."""
        ...

    def wait_procs(self, members: list[Any], /, *, timeout: float) -> tuple[list[Any], list[Any]]:
        """Return the exited and live members within a bounded wait."""
        ...


TREE_MEMBERS_RECORDED = 16
"""The most members a breach records: the largest commits name the holders."""
TREE_MEMBER_NAME_CHARS = 64
"""A recorded member's image name, cut so the whole end record stays one bounded read."""


def tree_members(processes: ProcessObservations, root: int) -> list[dict[str, object]]:
    """The tree at `root`, largest commit first: each member's pid, image, commit (private)
    bytes and resident bytes (`ranked_members`)."""
    refused: type[Exception] = getattr(processes, "Error", processes.NoSuchProcess)
    try:
        top = processes.Process(root)
        found = [top, *top.children(recursive=True)]
    except (refused, OSError):
        return []
    named: list[tuple[int, str | None]] = []
    for member in found:
        try:
            named.append((member.pid, member.name()))
        except (refused, OSError):
            named.append((member.pid, None))  # exited or refused inspection since the walk
    return ranked_members(named)


def ranked_members(named: Iterable[tuple[int, str | None]]) -> list[dict[str, object]]:
    """Each named member's commit and resident bytes from one counter sample, largest commit
    first, at most `TREE_MEMBERS_RECORDED`. A member that has ended or cannot be read, or whose
    platform keeps no such counts, is counted in a last ``unread_members`` row."""
    measured: list[tuple[int, dict[str, object]]] = []
    unread = 0
    for pid, name in named:
        sample = memory_sample(pid)  # commit and resident from one counter sample
        if sample is None or name is None:
            unread += 1  # counted, never read
        else:
            commit, resident = sample
            row = {
                "pid": pid,
                "name": name[:TREE_MEMBER_NAME_CHARS],
                "commit_bytes": commit,
                "resident_bytes": resident,
            }
            measured.append((commit, row))
    measured.sort(key=lambda item: -item[0])
    rows = [row for _, row in measured[:TREE_MEMBERS_RECORDED]]
    return [*rows, {"unread_members": unread}] if unread else rows


class TreeNotStopped(RuntimeError):
    """The child owner could not stop its complete process tree."""


def _command(args: Any) -> Any:
    if (
        isinstance(args, list | tuple)
        and args
        and isinstance(args[0], str)
        and args[0].lower() in {"python", "python.exe", "python3", "python3.exe"}
    ):
        return type(args)((sys.executable, *args[1:]))
    if isinstance(args, str) and args.lower() in {"python", "python.exe", "python3", "python3.exe"}:
        return sys.executable
    return args


def attached(
    args: list[str],
    *,
    env: dict[str, str],
    job_factory: Any,
    processes: ProcessObservations,
    default_environment: Callable[[], dict[str, str]],
    memory: TreeMemory | None = None,
) -> int:
    """Serve an attached Host until its process exits, with bounded exit checks."""
    args = _command(args)
    if sys.platform != "win32":
        return run(
            processes,
            default_environment,
            args,
            env=env,
            stdin=sys.stdin,
            _attached_lifetime=True,
            memory=memory,
        ).returncode
    with (
        closing(job_factory() if memory is None else job_factory(memory=memory)) as job,
        ExitStack() as streams,
    ):
        startup = subprocess.STARTUPINFO()
        startup.dwFlags = subprocess.STARTF_USESTDHANDLES
        current, handles = _winapi.GetCurrentProcess(), []
        for field, kind in (
            ("hStdInput", _winapi.STD_INPUT_HANDLE),
            ("hStdOutput", _winapi.STD_OUTPUT_HANDLE),
            ("hStdError", _winapi.STD_ERROR_HANDLE),
        ):
            handle = _winapi.GetStdHandle(kind)
            if handle not in (None, -1):
                handle = _winapi.DuplicateHandle(
                    current, handle, current, 0, True, _winapi.DUPLICATE_SAME_ACCESS
                )
                streams.callback(_winapi.CloseHandle, handle)
                if handle & 3 != 3 or _winapi.GetFileType(handle) != _winapi.FILE_TYPE_CHAR:
                    handles.append(handle)
            setattr(startup, field, handle)
        startup.lpAttributeList = {"handle_list": handles}
        process, pid = job.start(
            None,
            subprocess.list2cmdline(args),
            inherit=bool(handles),
            flags=0,
            env={**env, "GIT_TERMINAL_PROMPT": "0"},
            directory=None,
            startup=startup,
        )
        try:
            if memory is not None:
                label(pid, memory.kind)
            wait_ms = int(DEFAULT_TIMEOUT * 1000)
            while _winapi.WaitForSingleObject(process, wait_ms) == _winapi.WAIT_TIMEOUT:
                if (reason := stop_reason()) is not None:
                    raise ExecutionStopped(reason)
            result = int(_winapi.GetExitCodeProcess(process))
        except BaseException:
            stop_tree(pid, processes=processes)
            raise
        finally:
            _winapi.CloseHandle(process)
    if memory is not None:
        memory.check()
    return result


def ambient_job_probe(
    args: list[str], *, creationflags: int, env: dict[str, str]
) -> subprocess.CompletedProcess[str]:
    """Run the leaf Job probe hidden and bounded without changing its Job membership."""
    env["GIT_TERMINAL_PROMPT"] = "0"
    return subprocess.run(
        _command(args),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        creationflags=creationflags | subprocess.CREATE_NO_WINDOW,
        env=env,
    )


_TOKEN_QUERY = 0x0008
_TOKEN_INTEGRITY_LEVEL = 25
_TOKEN_IS_APP_CONTAINER = 29
_MEDIUM_INTEGRITY = 0x2000


def sandboxed_token() -> bool:
    """Whether this Windows process holds an agent sandbox's token: a restricted token, an
    AppContainer, or an integrity level below medium; False on any other platform.

    It reads the process's own token, so it judges what the process can write, not what its
    caller says it is. A token it cannot read counts as sandboxed: the start it gates fails
    closed.
    """
    if sys.platform != "win32":
        return False
    reading = token_reading()
    return reading is None or any(
        (reading["restricted"], reading["app_container"], reading["integrity"] < _MEDIUM_INTEGRITY)
    )


def token_reading() -> dict[str, Any] | None:
    """This Windows process's own token: restricted, AppContainer and its integrity level's RID;
    None where the token cannot be read, or on any other platform."""
    if sys.platform != "win32":
        return None
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    advapi32.OpenProcessToken.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    advapi32.IsTokenRestricted.argtypes = [wintypes.HANDLE]
    advapi32.GetTokenInformation.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    advapi32.GetSidSubAuthorityCount.restype = ctypes.POINTER(ctypes.c_ubyte)
    advapi32.GetSidSubAuthorityCount.argtypes = [ctypes.c_void_p]
    advapi32.GetSidSubAuthority.restype = ctypes.POINTER(wintypes.DWORD)
    advapi32.GetSidSubAuthority.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    token = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(
        kernel32.GetCurrentProcess(), _TOKEN_QUERY, ctypes.byref(token)
    ):
        return None
    try:
        container = wintypes.DWORD()
        size = wintypes.DWORD()
        if not advapi32.GetTokenInformation(
            token,
            _TOKEN_IS_APP_CONTAINER,
            ctypes.byref(container),
            ctypes.sizeof(container),
            ctypes.byref(size),
        ):
            return None
        label = ctypes.create_string_buffer(64)
        if not advapi32.GetTokenInformation(
            token, _TOKEN_INTEGRITY_LEVEL, label, len(label), ctypes.byref(size)
        ):
            return None
        sid = ctypes.cast(label, ctypes.POINTER(ctypes.c_void_p))[0]
        integrity = advapi32.GetSidSubAuthority(sid, advapi32.GetSidSubAuthorityCount(sid)[0] - 1)
        return {
            "restricted": bool(advapi32.IsTokenRestricted(token)),
            "app_container": bool(container.value),
            "integrity": int(integrity[0]),
        }
    finally:
        kernel32.CloseHandle(token)


def descriptor_name(descriptor: int) -> str:
    """How a child started with ``inherit=descriptor`` names it: its handle on Windows, where a
    child inherits handles, and its number elsewhere."""
    if sys.platform == "win32":
        return str(msvcrt.get_osfhandle(descriptor))
    return str(descriptor)


def inherited(name: str, flags: int) -> int:
    """The descriptor a parent handed this process by `descriptor_name`, opened with ``flags``
    and kept from this process's own children."""
    if sys.platform == "win32":
        descriptor = msvcrt.open_osfhandle(int(name), flags)
    else:
        descriptor = int(name)
    os.set_inheritable(descriptor, False)
    return descriptor


def detached(
    args: list[str],
    *,
    log: Any,
    env: dict[str, str],
    processes: ProcessObservations,
    inherit: int | None = None,
    held: bool = False,
) -> subprocess.Popen[bytes]:
    """Start a workspace-owned Host outside the launching turn's process group; it inherits the
    one descriptor ``inherit`` names besides its standard streams.

    On Windows a ``held`` start asks no Job breakaway: the Host stays in its caller's Job and
    ends with it, as a Host started by a process its agent runs outside the turn's sandbox,
    whose own Job admits no breakaway, does. Any other start must prove it left every Job.

    The Host runs below the person's foreground programs for its life, as its workers do: on
    Windows it is created below normal; everywhere it lowers itself where it enters serving,
    before its own threads and children start (`lower_worker_priority`)."""
    args = _command(args)
    common: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": log,
        "stderr": log,
        "env": {**env, "GIT_TERMINAL_PROMPT": "0"},
    }
    if sys.platform != "win32":
        return subprocess.Popen(
            args,
            start_new_session=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            pass_fds=() if inherit is None else (inherit,),
            **common,
        )
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.IsProcessInJob.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_int),
    ]
    in_job = ctypes.c_int()
    flags = (
        subprocess.CREATE_NO_WINDOW
        | subprocess.CREATE_NEW_PROCESS_GROUP
        | subprocess.BELOW_NORMAL_PRIORITY_CLASS
    )
    if not held:
        flags |= subprocess.CREATE_BREAKAWAY_FROM_JOB
    common["stdin"] = subprocess.PIPE
    handle = None if inherit is None else int(descriptor_name(inherit))
    inheritable = False if handle is None else os.get_handle_inheritable(handle)
    if handle is not None:
        common["startupinfo"] = subprocess.STARTUPINFO(lpAttributeList={"handle_list": [handle]})
        if not inheritable:
            os.set_handle_inheritable(handle, True)
    child = None
    try:
        try:
            child = subprocess.Popen(args, creationflags=flags, **common)
        except BaseException as error:
            if handle is not None and not inheritable:
                try:
                    os.set_handle_inheritable(handle, False)
                except OSError as cleanup:
                    error.add_note(f"Restoring the inherited descriptor: {cleanup}")
            raise
        if handle is not None and not inheritable:
            os.set_handle_inheritable(handle, False)
        native: Any = child
        proved = held or kernel32.IsProcessInJob(
            ctypes.c_void_p(int(native._handle)), None, ctypes.byref(in_job)
        )
        if not proved or (in_job.value and not held):
            denied = PermissionError("local_web.detached_breakaway_denied")
            denied.winerror = ctypes.get_last_error() if not proved else 0
            raise denied
        if child.stdin is not None:
            if handle is not None:
                # A Host with a ready descriptor needs an affirmative release. EOF alone can
                # also come from a refused launch whose process stop could not be confirmed.
                os.write(child.stdin.fileno(), b"1")
            child.stdin.close()
    except BaseException as error:
        if child is not None:
            _close_refused_detached(child, processes, error)
        raise
    return child


def _close_refused_detached(
    child: subprocess.Popen[bytes], processes: ProcessObservations, failure: BaseException
) -> None:
    """Keep the original admission failure while settling the gated child and its pipe."""
    try:
        if child.poll() is None:
            stop_tree(child.pid, processes=processes, stop_root=child.kill)
    except BaseException as error:
        failure.add_note(f"Stopping the refused child tree: {error}")
    reaped = False
    try:
        if child.poll() is None:
            child.kill()
        child.wait(timeout=REAP_TIMEOUT)
        reaped = True
    except BaseException as error:
        failure.add_note(f"Reaping the refused child: {error}")
    try:
        if child.stdin is not None:
            child.stdin.close()
    except BaseException as error:
        failure.add_note(f"Closing the refused child's input: {error}")
    if reaped:
        native: Any = child
        try:
            native._handle.Close()
        except BaseException as error:
            failure.add_note(f"Closing the refused process handle: {error}")


def stop_tree(
    pid: int,
    *,
    processes: ProcessObservations,
    stop_root: Callable[[], object] | None = None,
    deadline: float | None = None,
    root: Any = None,
) -> None:
    """Stop a process and its descendants, children first. A caller that proved the root passes
    its handle as ``root``: descendants are selected from it and it is killed through it, never
    through a reopened pid, and a root no longer running as that process is refused as gone."""
    if root is not None and not root.is_running():  # gone, or its pid now names another process
        raise processes.NoSuchProcess(pid)
    try:
        parent = root if root is not None else processes.Process(pid)
        members = parent.children(recursive=True)
    except processes.NoSuchProcess:
        return
    if stop_root is None:
        members.append(parent)
    for member in reversed(members) if stop_root is not None else members:
        with suppress(processes.NoSuchProcess):
            member.kill()
    if stop_root is not None:
        # multiprocessing has the root's wait handle and reaps it itself.
        with suppress(ProcessLookupError):
            stop_root()
    _, alive = processes.wait_procs(members, timeout=_reap_time(deadline))
    if alive:
        raise TreeNotStopped(f"spawn.tree_not_stopped: {[p.pid for p in alive]}")


def _reap_time(deadline: float | None) -> float:
    return REAP_TIMEOUT if deadline is None else max(0.0, deadline - time.monotonic())


def _closing_time(seconds: float, close_by: float | None) -> float:
    """A serving scope's wait at its close: its own bound, or what a stop's deadline leaves."""
    return seconds if close_by is None else max(0.0, min(seconds, close_by - time.monotonic()))


def _end_members(processes: ProcessObservations, members: list[Any], deadline: float) -> list[int]:
    """Kill counted members, deepest first, and confirm each ended by the deadline."""
    for member in reversed(members):
        with suppress(processes.NoSuchProcess):
            member.kill()
    _, alive = processes.wait_procs(members, timeout=_reap_time(deadline))
    if alive:
        raise TreeNotStopped(f"spawn.tree_not_stopped: {[member.pid for member in alive]}")
    return sorted(member.pid for member in members)


def _end_children(
    processes: ProcessObservations, root: int, deadline: float, *, own: int | None = None
) -> list[int]:
    """A tree's work descendants by one census, ended (`_end_members`); a census refused is
    named. `own`, the serving process's own observer, and what it started are no work: they
    retire by their own path once the serving process ends."""
    refused: type[Exception] = getattr(processes, "Error", processes.NoSuchProcess)
    try:
        members = processes.Process(root).children(recursive=True)
    except (refused, OSError) as error:
        raise TreeNotStopped(
            f"spawn.tree_not_stopped: census of {root} refused: {type(error).__name__}"
        ) from error
    kept = {own}
    if own is not None:
        with suppress(refused, OSError):  # an observer already gone started nothing still kept
            kept.update(member.pid for member in processes.Process(own).children(recursive=True))
    return _end_members(processes, [m for m in members if m.pid not in kept], deadline)


def open_kept_process(
    context: BaseContext,
    *,
    initialize: Callable[..., None],
    arguments: tuple[Any, ...],
) -> ProcessPoolExecutor:
    """Construct the kept-worker owner's native executor with its spawn binding."""
    return ProcessPoolExecutor(
        max_workers=worker_width(1),
        mp_context=context,
        initializer=initialize,
        initargs=arguments,
    )


def _join_pool_worker(child: Any, deadline: float) -> None:
    child.join(timeout=_reap_time(deadline))
    # Its sentinel, not its exit code, proves the exit: a broken pool's manager thread joins the
    # same worker, and when its reap wins, this join's own reads no exit code.
    exited = child.exitcode is not None or multiprocessing.connection.wait([child.sentinel], 0)
    if not exited or time.monotonic() > deadline:
        raise TreeNotStopped(f"spawn.tree_not_stopped: worker {child.pid} exceeded its stop bound")


def pool_workers_alive(pool: Any) -> bool:
    """Observe the pool's actual worker handles independently of its owning registry."""
    return not getattr(pool, "_broken", False) and any(
        child.pid is not None and child.exitcode is None
        for child in list((getattr(pool, "_processes", None) or {}).values())
    )


def pool_trees_stopped(pool: Any) -> bool:
    """Whether all retained POSIX tree owners have confirmed a stop."""
    owners = getattr(pool, "_owned_process_trees", ())
    return bool(owners) and all(owner._stopped for owner in owners)


def stop_pool(pool: Any, *, processes: ProcessObservations, deadline: float | None = None) -> None:
    """Stop each exact pool root and its descendants without taking the manager's wait."""
    if (owners := getattr(pool, "_owned_process_trees", None)) is not None:
        for owner in owners.copy():
            owner._stop(deadline)
        return
    for child in list((getattr(pool, "_processes", None) or {}).values()):
        if child.pid is not None and child.exitcode is None:
            stop_tree(child.pid, processes=processes, stop_root=child.kill, deadline=deadline)
        if deadline is not None and child.pid is not None:
            _join_pool_worker(child, deadline)


@contextmanager
def reap_detached_sessions(*, processes: ProcessObservations) -> Iterator[Callable[[int], None]]:
    """A dedicated Linux launcher adopts and reaps descendants across session boundaries.

    It yields `keep`: given the launcher's own child once started, an adopted orphan is reaped the
    moment it exits, as init reaps one, so a process that ended is gone to every reader rather than
    a zombie of the launcher until its close (a timed-out descendant, a stopped Host, 11-23)."""
    if sys.platform != "linux":
        yield lambda _pid: None
        return
    owner = processes.Process(os.getpid())
    if owner.children():
        raise TreeNotStopped("spawn.subreaper_requires_dedicated_launcher")
    try:
        enable_child_subreaper()
    except OSError as error:
        raise TreeNotStopped(str(error)) from error
    try:
        yield lambda kept: threading.Thread(
            target=_reap_adopted, args=(kept,), name="spawn-reap-adopted", daemon=True
        ).start()
    finally:
        # The caller closes its ordinary process group first. A detached Host
        # whose launcher has exited is still a child of this subreaper.
        deadline = time.monotonic() + REAP_TIMEOUT
        while members := owner.children(recursive=True):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TreeNotStopped(
                    f"spawn.tree_not_stopped: detached session members {[p.pid for p in members]}"
                )
            for member in reversed(members):
                with suppress(processes.NoSuchProcess):
                    member.kill()
            processes.wait_procs(members, timeout=min(remaining, 0.1))


def _reap_adopted(kept: int) -> None:
    """Reap each child of this subreaper as it exits, except `kept`, the launcher's own child,
    whose status its owner reads; the watch ends when `kept` exits or no child is left, and the
    launcher's close then stops and reaps what remains. waitid blocks, so it never spins."""
    for pid in iter(lambda: _next_exited(kept), kept):
        with suppress(ChildProcessError):
            os.waitpid(pid, 0)


def _next_exited(kept: int) -> int:
    """The pid of a child that has exited, left unreaped (WNOWAIT); `kept` when none is left."""
    linux = vars(os)  # Linux names, read where the platform has them, as getpgid is
    try:
        ended = linux["waitid"](linux["P_ALL"], 0, linux["WEXITED"] | linux["WNOWAIT"])
    except ChildProcessError:
        return kept
    return kept if ended is None else int(ended.si_pid)


def _in_group(member: Any, pid: int) -> bool:
    try:
        return bool(vars(os)["getpgid"](member.pid) == pid)
    except ProcessLookupError:
        return False


def _running(member: Any, processes: ProcessObservations) -> bool:
    try:
        return bool(member.status() != processes.STATUS_ZOMBIE)
    except processes.NoSuchProcess:
        return False


def _signal_group(pid: int, members: Iterable[Any], processes: ProcessObservations) -> bool:
    """Send a group its end; False when nobody in it is left to signal. macOS refuses to signal
    a group whose members have all ended and wait to be reaped, as it refuses a stranger's; one
    that is just ending still reads as running, for some two milliseconds more, so a refusal is
    tried again until its members have ended, and stands for a group that goes on running."""
    deadline = time.monotonic() + REAP_TIMEOUT
    live, signalled = True, False
    while live and not signalled:
        try:
            vars(os)["killpg"](pid, vars(signal)["SIGKILL"])
            signalled = True
        except ProcessLookupError:
            live = False
        except PermissionError:
            group = list(members)
            with suppress(processes.NoSuchProcess):
                group.append(processes.Process(pid))
            if live := any(_running(member, processes) for member in group):
                if time.monotonic() >= deadline:
                    raise
                pause(0.001)
    return signalled


def _stop_group(
    pid: int,
    *,
    processes: ProcessObservations,
    observed: Iterable[Any] = (),
    lineage: DarwinTree | None = None,
) -> None:
    """Stop an owned POSIX group and its descendants in other sessions."""
    descendants = list(observed)
    if lineage is None:
        group_owned = True
        with suppress(processes.NoSuchProcess):
            descendants.extend(processes.Process(pid).children(recursive=True))
        candidates = processes.process_iter()
    else:
        root_live, descendants_by_origin = lineage.members(processes.process_iter())
        descendants.extend(descendants_by_origin)
        group_owned = root_live or any(_in_group(member, pid) for member in descendants)
        candidates = descendants
    # Capture before signalling: a dying member can leave the group before it exits.
    members = [member for member in candidates if member.pid != pid and _in_group(member, pid)]
    if group_owned and _signal_group(pid, members, processes):
        members.extend(
            member
            for member in processes.process_iter()
            if member.pid != pid and member not in members and _in_group(member, pid)
        )
    if lineage is not None:
        _, late = lineage.members(processes.process_iter())
        members.extend(
            member for member in late if member not in members and _in_group(member, pid)
        )
        descendants.extend(late)
    for descendant in dict.fromkeys(descendants):
        # Once the group signal is sent, parent links can disappear. Use the
        # captured process identities and their PID-reuse-safe kill operation.
        with suppress(processes.NoSuchProcess):
            descendant.kill()
        if descendant not in members:
            members.append(descendant)
    deadline = time.monotonic() + REAP_TIMEOUT
    while members:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TreeNotStopped(
                f"spawn.tree_not_stopped: group members {[p.pid for p in members]}"
            )
        _, alive = processes.wait_procs(members, timeout=min(remaining, 0.1))
        members = []
        members.extend(member for member in alive if _running(member, processes))


class _PosixMemoryWatch:
    """Observe owned process identities and aggregate memory while the tree lives."""

    def __init__(
        self,
        pid: int,
        processes: ProcessObservations,
        memory: TreeMemory | None,
        scope: LinuxScope | None,
        *,
        current: bool = False,
        lineage: DarwinTree | None = None,
        pool_child: Any = None,
    ) -> None:
        self.pid, self.processes, self.memory = pid, processes, memory
        self.scope = scope
        self.current = current
        self.lineage = lineage
        self._pool_child = pool_child
        self._ending = threading.Event()
        self._stopped = False
        self._lock = threading.RLock()
        self._closing = threading.RLock()
        self._members: list[Any] = []
        self._failure: BaseException | None = None
        self._wake = os.pipe() if scope is not None and scope.events is not None else None
        if memory is not None:
            memory.source = "tree_watcher_sample" if self._wake is None else "cgroup_anon_sample"
            memory.capped = scope is not None and memory.enforce  # memory.max at its budget
        if self._wake is None:
            with suppress(processes.NoSuchProcess):
                self._members.append(processes.Process(pid))
        try:
            self._thread = threading.Thread(
                target=self._watch, name="spawn-tree-memory", daemon=True
            )
            self._thread.start()
        except BaseException as error:
            if self._wake is not None:
                for descriptor in self._wake:
                    try:
                        os.close(descriptor)
                    except OSError as cleanup:
                        error.add_note(f"Closing the memory watch pipe: {cleanup}")
                self._wake = None
            raise

    def _sample(self) -> int:
        with self._lock:
            return self._sample_owned()

    def _sample_owned(self) -> int:
        live = [
            member
            for member in self._members
            if member.is_running() and _running(member, self.processes)
        ]
        scanned = []
        for ancestor in live.copy():
            if ancestor in scanned:
                continue  # An earlier recursive scan already covered this subtree.
            with suppress(self.processes.NoSuchProcess):
                for member in ancestor.children(recursive=True):
                    scanned.append(member)
                    if member not in live:
                        live.append(member)
        self._members = live
        if self.lineage is not None:
            self.lineage.remember(live)
            _, descendants = self.lineage.members(self.processes.process_iter())
            live.extend(member for member in descendants if member not in live)
            self.lineage.remember(descendants)
        if self.memory is None:
            return 0
        used = 0
        for member in live:
            held = private_bytes(member.pid)
            # an exited or zombie member drops out; a live one must read
            if held is None and member.is_running() and _running(member, self.processes):
                raise OSError(f"spawn.tree_memory_unreadable: pid {member.pid}")
            used += held or 0
        return used

    def _watch(self) -> None:
        try:
            while not self._ending.is_set():
                amount, reached = (
                    self.scope.sample()
                    if self.scope is not None and self._wake is not None
                    else (self._sample(), False)
                )
                if self.memory is not None and self.memory.observe(amount, limit_event=reached):
                    break
                if self.scope is not None and self._wake is not None:
                    self.scope.wait(self._wake[0])
                else:
                    self._ending.wait(1.0)
            else:  # _ending is set: leave without the enforcement below
                if self.scope is not None and self._wake is not None and self.memory is not None:
                    # The kernel tells of a change at most once in 10 ms, so a tree it ended for
                    # its memory can be gone before that is said: how it ended is read once more.
                    amount, reached = self.scope.sample()
                    self.memory.observe(amount, limit_event=reached)
                return
        except Exception as error:
            self._failure = error
        if (
            self.memory is not None
            and self.memory.enforce
            and (self.memory.breached or self._failure is not None)
        ):
            try:
                self._stop()
            except Exception as error:
                self._failure = error

    def _stop(self, deadline: float | None = None) -> None:
        if not self._lock.acquire(timeout=-1 if deadline is None else _reap_time(deadline)):
            raise TreeNotStopped(f"spawn.tree_not_stopped: owner for {self.pid} is still busy")
        try:
            if self._stopped:
                return
            if self.scope is not None:
                self.scope.stop(deadline=deadline)
            elif self._pool_child is not None:
                self._stop_pool_child(deadline)
            elif self.current:
                members = self._members
                if self.lineage is not None:
                    _, descendants = self.lineage.members(self.processes.process_iter())
                    members = [*members, *descendants]
                for member in reversed(members):
                    if member.pid != self.pid:
                        with suppress(self.processes.NoSuchProcess):
                            member.kill()
                os._exit(
                    TREE_MEMORY_EXIT_CODE if self.memory is not None and self.memory.breached else 1
                )
            else:
                _stop_group(
                    self.pid,
                    processes=self.processes,
                    observed=(member for member in self._members if member.pid != self.pid),
                    lineage=self.lineage,
                )
            if deadline is not None:
                _join_pool_worker(self._pool_child, deadline)
            self._stopped = True
        finally:
            self._lock.release()

    def end_members(self, deadline: float) -> list[int]:
        """End the observed Host's members but itself, lineage included, by one census."""
        if not self._lock.acquire(timeout=_reap_time(deadline)):
            raise TreeNotStopped(f"spawn.tree_not_stopped: owner for {self.pid} is still busy")
        try:
            try:
                self._sample_owned()
            except (self.processes.NoSuchProcess, OSError) as error:
                raise TreeNotStopped(
                    f"spawn.tree_not_stopped: census of {self.pid} refused: {type(error).__name__}"
                ) from error
            members = [member for member in self._members if member.pid != self.pid]
        finally:
            self._lock.release()
        return _end_members(self.processes, members, deadline)

    def _stop_pool_child(self, deadline: float | None) -> None:
        if isinstance(self._pool_child, GuardedWorker):
            self._pool_child.stop(deadline=deadline)
            return
        self._sample()
        if self._pool_child.exitcode is None:
            with suppress(ProcessLookupError):
                self._pool_child.kill()
        for member in self._members:
            if member.pid != self.pid:
                with suppress(self.processes.NoSuchProcess):
                    member.kill()
        _, alive = self.processes.wait_procs(
            [member for member in self._members if member.pid != self.pid],
            timeout=_reap_time(deadline),
        )
        if live := [member.pid for member in alive if _running(member, self.processes)]:
            raise TreeNotStopped(f"spawn.tree_not_stopped: {live}")

    def close(self, *, finish_host_report: bool = False) -> None:
        """End the scope and keep the observed peak before handing back its result."""
        with self._closing:
            self._close(finish_host_report=finish_host_report)

    def _close(self, *, finish_host_report: bool) -> None:
        failure: BaseException | None = None

        def attempt(release: Callable[[], object], resource: str) -> bool:
            nonlocal failure
            try:
                release()
            except BaseException as error:
                if failure is None:
                    failure = error
                else:
                    failure.add_note(f"Closing {resource}: {error}")
                return False
            return True

        self._ending.set()
        if (wake := self._wake) is not None:
            attempt(lambda: os.write(wake[1], b"1"), "memory watch signal")
        close_by = None if self.memory is None else self.memory.close_by
        attempt(
            lambda: self._thread.join(timeout=_closing_time(REAP_TIMEOUT + 1.0, close_by)),
            "memory watch thread",
        )
        if self._thread.is_alive():
            raise failure or TreeNotStopped("spawn.tree_not_stopped: memory watch unconfirmed")

        if not self.current and not self._stopped:
            if finish_host_report:

                def finish_report() -> None:
                    reporters = [
                        member
                        for member in self.processes.process_iter()
                        if _in_group(member, self.pid) and is_host_observer(member.pid)
                    ]
                    self.processes.wait_procs(reporters, timeout=REAP_TIMEOUT + 1.0)

                attempt(finish_report, "Host memory report")
            attempt(self._stop, "process tree")
        if wake is not None:
            self._wake = None  # a closed descriptor number may immediately belong to another owner
            for descriptor in wake:
                attempt(partial(os.close, descriptor), "memory watch pipe")

        if self.current or self._stopped:
            if self.scope is not None and attempt(self.scope.close, "memory scope"):
                self.scope = None
            if isinstance(self._pool_child, GuardedWorker) and attempt(
                self._pool_child.close_control, "worker guardian channel"
            ):
                self._pool_child = None
            if self.memory is not None and attempt(self.memory.finish, "memory report"):
                self.memory = None
            watch_failure, self._failure = self._failure, None
            if watch_failure is not None:
                if failure is None:
                    raise TreeNotStopped(
                        "spawn.tree_not_stopped: memory watch unconfirmed"
                    ) from watch_failure
                failure.add_note(f"Reading tree memory: {watch_failure}")
        if failure is not None:
            raise failure


def own_pool_trees(pool: Any, processes: ProcessObservations, memory: TreeMemory) -> None:
    """Anchor the worker before its initializer, keeping ownership after manager retirement."""
    launch = pool._spawn_process
    arguments = pool._initargs
    owners: list[_PosixMemoryWatch] = []
    pool._owned_process_trees = owners

    def observe(worker: Any, scope: LinuxScope | None = None) -> None:
        label(worker.pid, memory.kind)
        lineage = DarwinTree(worker.pid) if sys.platform == "darwin" else None
        owners.append(
            _PosixMemoryWatch(
                worker.pid,
                processes,
                TreeMemory(memory.kind, memory.budget_bytes, memory.mode),
                scope,
                lineage=lineage,
                pool_child=worker,
            )
        )

    def start() -> None:
        has_linux_scope = memory.mode == "enforce" and _cgroup_admits()
        if sys.platform == "linux" and not has_linux_scope:
            observe(start_guarded_worker(pool, launch, arguments))
            return
        previous = set(pool._processes)
        reader, release = pool._mp_context.Pipe(duplex=False)
        with reader, release:
            pool._initargs = (*arguments, reader)
            try:
                launch()
            finally:
                pool._initargs = arguments
            worker = next(child for pid, child in pool._processes.items() if pid not in previous)
            observe(worker, linux_worker_scope(worker.pid) if has_linux_scope else None)
            release.send_bytes(b"1")

    pool._spawn_process = start


def label_windows_pool_workers(pool: Any, kind: str) -> None:
    """Label each worker a Windows pool starts with its registered kind: there no tree owner
    wraps the start (`own_pool_trees` labels POSIX workers as it observes them)."""
    launch = pool._spawn_process

    def start() -> None:
        started = set(pool._processes)
        launch()
        for pid in set(pool._processes) - started:
            label(pid, kind)

    pool._spawn_process = start


def close_pool_trees(pool: Any) -> None:
    """Collect the retained POSIX trees after their executor joined the workers."""
    if not (owners := getattr(pool, "_owned_process_trees", None)):
        return
    failure: BaseException | None = None
    for owner in owners.copy():
        try:
            owner.close()
        except BaseException as error:
            if failure is None:
                failure = error
            else:
                failure.add_note(f"Closing a pool worker tree: {error}")
        else:
            owners.remove(owner)
    if failure is not None:
        raise failure


def _start_posix(
    args: Any, processes: ProcessObservations, memory: TreeMemory | None, **options: Any
) -> tuple[subprocess.Popen[Any], _PosixMemoryWatch | None]:
    scope = None
    lineage = None
    if sys.platform == "darwin":
        process, lineage = start_darwin(args, options=options)
    elif memory is not None and memory.enforce and not options.get("shell") and _cgroup_admits():
        try:  # its own copy: a refused launch leaves the options whole for the start below
            process, scope = start_linux_scope(args, limit=memory.budget_bytes, options={**options})
        except OSError as error:
            if not str(error).startswith("spawn.cgroup_admission_unproved"):
                raise
            memory.unprove(str(error))  # as a Host does; the refused launch never released it
    if sys.platform != "darwin" and scope is None:
        process = subprocess.Popen(
            args,
            creationflags=options.pop("creationflags", getattr(subprocess, "CREATE_NO_WINDOW", 0)),
            **options,
        )
    try:
        watch = (
            _PosixMemoryWatch(process.pid, processes, memory, scope, lineage=lineage)
            if memory is not None or lineage is not None
            else None
        )
    except BaseException:
        try:
            if scope is not None:
                scope.stop()
            else:
                _stop_group(process.pid, processes=processes, lineage=lineage)
        finally:
            if scope is not None:
                scope.close()
            process.wait(timeout=REAP_TIMEOUT)
        raise
    return process, watch


_HELD: list[TreeMemory] = []
"""The tree this process serves in, while current_tree holds it."""


def held_memory() -> dict[str, object] | None:
    """The serving tree's memory policy: its mode, and why it observes a budget set to enforce."""
    return {"mode": _HELD[-1].mode, "unproved": _HELD[-1].unproved} if _HELD else None


def host_tree_memory() -> TreeMemory | None:
    """The serving Host's tree, whose one ledger its Tasks and their buffers reserve against."""
    return _HELD[-1] if _HELD and _HELD[-1].kind == "host" else None


def reserve_host_tree_memory(
    additional_bytes: int, *, on_close: Callable[[], None]
) -> tuple[ReservationOutcome, TaskResource | None]:
    """Admit an optional Task buffer through the serving Host's one ledger: admitted with the
    Task resource that returns it, else refused, or unprovable outside a Task or a Host tree."""
    memory = host_tree_memory()
    if memory is None or not active_task_resources():
        return "unprovable", None
    reservation = memory.reserve(additional_bytes)
    if reservation.outcome != "admitted":
        return reservation.outcome, None

    def returned() -> None:
        on_close()
        reservation.release()

    resource = register_task_resource("host-tree-memory", returned, settle_on_success=returned)
    return "admitted", resource


def _cgroup_admits() -> bool:
    """A new tree takes the cgroup path only while its Host did not fail to prove one."""
    return not (_HELD and _HELD[-1].unproved) and linux_scope_available()


@contextmanager
def current_tree(processes: ProcessObservations, memory: TreeMemory) -> Iterator[None]:
    """Own a real serving process throughout its operating-system lifetime."""
    label(os.getpid(), memory.kind)
    _HELD.append(memory)
    memory.members = partial(tree_members, processes, os.getpid())
    memory.end_members = partial(_end_children, processes, os.getpid())
    try:
        if sys.platform == "win32":
            job = ChildJob(memory=memory)
            try:
                job.assign(_winapi.GetCurrentProcess())
            except BaseException:
                job.close()
                raise
            memory.parents = job.parents
            try:
                yield
            finally:
                job.finish_memory()
                # The serving process is in its own Job. Windows releases its last
                # handle, and kills any remaining member, when this process ends.
        elif sys.platform == "linux" and memory.enforce:
            with _supervised_linux_host(processes, memory):
                yield
        else:
            with _observed_host(processes, memory):
                yield
    finally:
        memory.read_bytes = None
        memory.parents = None
        memory.members = None
        memory.end_members = None
        _HELD.remove(memory)


def end_current_tree(*, deadline: float) -> list[int]:
    """End the serving process's child tree through its owner by a deadline, and name what it
    held; the serving process stays, for its owner to end next. Empty when this process serves
    no tree, and refused by name when the census fails or a member outlives the deadline."""
    if not _HELD or (end := _HELD[-1].end_members) is None:
        return []
    _HELD[-1].close_by = deadline  # the scope's close then spends only what this deadline leaves
    return end(deadline)


@contextmanager
def _observed_host(processes: ProcessObservations, memory: TreeMemory) -> Iterator[None]:
    """Observe a POSIX Host in place. Only enforce can move it into a cgroup since an attach
    must finish before the serving code starts children."""
    optional = sys.platform == "linux" and memory.mode == "observe"
    lineage = DarwinTree(os.getpid()) if sys.platform == "darwin" else None
    try:
        watch = _PosixMemoryWatch(
            os.getpid(), processes, memory, None, current=True, lineage=lineage
        )
    except (OSError, RuntimeError):
        if not optional:
            raise
        _LOG.warning("spawn.host_observer_unavailable: kind=%s phase=start", memory.kind)
        yield
        return
    memory.end_members = watch.end_members
    try:
        yield
    finally:
        try:
            watch.close()
        except TreeNotStopped:
            if not optional:
                raise
            _LOG.warning("spawn.host_observer_unavailable: kind=%s phase=finish", memory.kind)


def _observe_linux_host(
    pid: int, memory: TreeMemory, host: multiprocessing.connection.Connection
) -> None:
    """Report a hard-limit event from outside the serving process's cgroup."""
    with host, ExitStack() as resources:
        limit = memory.budget_bytes if memory.enforce else None
        try:
            departure = vars(os)["pidfd_open"](pid)
            resources.callback(os.close, departure)
            scope = attach_linux_scope(pid, limit, supervisor=True)
            # its received copy carries no reader: the members are the serving cgroup's own
            memory.members = lambda: ranked_members(scope.processes())
        except (OSError, subprocess.SubprocessError) as error:
            host.send_bytes(f"refused {type(error).__name__}: {error}"[:500].encode())
            return
        stopped = False
        try:
            host.send_bytes(b"ready")
            while not host.poll() and not select.select([departure], [], [], 0)[0]:
                peak, reached = scope.sample()
                if memory.observe(peak, limit_event=reached):
                    return
                scope.wait(host.fileno(), departure)
            if host.poll():
                with suppress(EOFError):
                    stopped = host.recv_bytes() == b"done"
            peak, reached = scope.sample()
            memory.observe(peak, limit_event=reached)
        finally:
            try:
                if not stopped or (memory.enforce and memory.breached):
                    scope.stop()
            finally:
                scope.close()
                memory.finish()


@contextmanager
def _supervised_linux_host(processes: ProcessObservations, memory: TreeMemory) -> Iterator[None]:
    """Keep the native hard limit's reporter alive if its Host is killed by the kernel. A Host
    whose admission is unproved observes its budget in place instead, and names why."""
    reason = "spawn.cgroup_admission_unproved: no user cgroup manager"
    if linux_scope_available():
        context = multiprocessing.get_context("spawn")
        owner, channel = context.Pipe()
        observer = context.Process(target=_observe_linux_host, args=(os.getpid(), memory, channel))
        before = linux_scope_group()  # the cgroup this admission may move the Host out of
        with owner, channel:
            observer.start()
            channel.close()
            answer = b""
            with suppress(EOFError):
                if owner.poll(_OBSERVER_READY_SECONDS):
                    answer = owner.recv_bytes()
            if answer == b"ready":
                memory.end_members = partial(
                    _end_children, processes, os.getpid(), own=observer.pid
                )
                try:
                    yield
                finally:
                    with suppress(BrokenPipeError, ConnectionResetError):
                        owner.send_bytes(b"done")
                    owner.close()
                    observer.join(timeout=_closing_time(2 * REAP_TIMEOUT, memory.close_by))
                    if observer.is_alive():
                        if memory.close_by is not None:  # told done; this process's end departs it
                            raise TreeNotStopped(
                                "spawn.tree_not_stopped: Host observer still retiring by its path"
                            )
                        observer.kill()
                        observer.join(timeout=REAP_TIMEOUT)
                        raise TreeNotStopped("spawn.tree_not_stopped: Host observer did not retire")
                    exit_code = observer.exitcode
                    observer.close()
                    if exit_code != 0:
                        raise TreeNotStopped("spawn.tree_not_stopped: Host observer failed")
                return
            reason = _retire_unready(observer, answer)
        release_linux_limit(before)  # its attach may have moved and capped the Host
    memory.unprove(reason)
    with _observed_host(processes, memory):
        yield


def _retire_unready(observer: Any, answer: bytes) -> str:
    """End an observer that did not prove admission: why it failed."""
    late = observer.is_alive()
    if late:
        observer.kill()
    observer.join(timeout=REAP_TIMEOUT)
    if observer.is_alive():
        raise TreeNotStopped("spawn.tree_not_stopped: Host observer did not retire")
    code = observer.exitcode
    observer.close()
    if answer.startswith(b"refused "):
        return "spawn.cgroup_admission_unproved: " + answer.removeprefix(b"refused ").decode(
            errors="replace"
        )
    if late:
        return (
            "spawn.cgroup_admission_unproved: "
            f"Host observer not ready in {_OBSERVER_READY_SECONDS:g} s"
        )
    return f"spawn.cgroup_admission_unproved: Host observer exited with code {code}"


class JobProcess(subprocess.Popen[Any]):
    """Keep Popen's pipe and wait ownership of a child that is made inside a Job."""

    def __init__(
        self,
        job: ChildJob,
        default_environment: Callable[[], dict[str, str]],
        args: Any,
        *,
        creationflags: int,
        **kwargs: Any,
    ) -> None:
        """Start ``args`` inside ``job``, which it is in before its first instruction."""
        self._job = job
        self._default_environment = default_environment
        super().__init__(args, creationflags=creationflags, **kwargs)

    if sys.platform == "win32":

        def _execute_child(
            self,
            args: Any,
            executable: str | bytes | os.PathLike[str] | None,
            _preexec_fn: Any,
            close_fds: bool,
            pass_fds: tuple[int, ...],
            cwd: str | bytes | os.PathLike[str] | None,
            env: Any,
            startupinfo: subprocess.STARTUPINFO | None,
            creationflags: int,
            shell: bool,
            p2cread: Any,
            p2cwrite: Any,
            c2pread: Any,
            c2pwrite: Any,
            errread: Any,
            errwrite: Any,
            *_posix_options: Any,
        ) -> None:
            # CPython 3.12 Popen supplies the prepared pipe handles here. Its Windows
            # implementation closes the primary thread handle before returning.
            if pass_fds:
                raise AssertionError("pass_fds not supported on Windows.")
            if not isinstance(args, str):
                if shell and isinstance(args, (bytes, os.PathLike)):
                    raise TypeError("bytes and path-like args cannot be used with shell on Windows")
                args = subprocess.list2cmdline(
                    [args] if isinstance(args, (bytes, os.PathLike)) else args
                )
            program = None if executable is None else os.fsdecode(executable)
            directory = None if cwd is None else os.fsdecode(cwd)
            startup = subprocess.STARTUPINFO() if startupinfo is None else startupinfo.copy()
            stream_handles = (p2cread, c2pwrite, errwrite)
            redirected = -1 not in stream_handles
            if redirected:
                startup.dwFlags |= _winapi.STARTF_USESTDHANDLES
                startup.hStdInput, startup.hStdOutput, startup.hStdError = stream_handles
            native: Any = self
            attributes = startup.lpAttributeList or {}
            handles = list(attributes.get("handle_list", []))
            if handles or (redirected and close_fds):
                if redirected:
                    handles.extend(map(int, stream_handles))
                handles = native._filter_handle_list(handles)
                startup.lpAttributeList = {**attributes, "handle_list": handles}
                if handles and not close_fds:
                    warnings.warn(
                        "startupinfo.lpAttributeList['handle_list'] overriding close_fds",
                        RuntimeWarning,
                        stacklevel=2,
                    )
            if shell:
                startup.dwFlags |= _winapi.STARTF_USESHOWWINDOW
                startup.wShowWindow = _winapi.SW_HIDE
                parent_env = self._default_environment() if not program else {}
                command_shell = program or parent_env.get("COMSPEC")
                if not command_shell:
                    command_shell = os.path.join(
                        parent_env.get("SYSTEMROOT", ""), "System32", "cmd.exe"
                    )
                    if not os.path.isabs(command_shell):
                        raise FileNotFoundError(
                            "shell not found: neither %ComSpec% nor %SystemRoot% is set"
                        )
                if not program and os.path.isabs(command_shell):
                    program = command_shell
                args = f'{command_shell} /c "{args}"'
            sys.audit("subprocess.Popen", program, args, directory, env)

            try:
                process, pid = self._job.start(
                    program,
                    args,
                    inherit=bool(handles) or not close_fds,
                    flags=creationflags,
                    env=env,
                    directory=directory,
                    startup=startup,
                )
            finally:
                native._close_pipe_fds(p2cread, p2cwrite, c2pread, c2pwrite, errread, errwrite)
            native._handle = vars(subprocess)["Handle"](process)
            self.pid = pid
            native._child_created = True


def run(
    processes: ProcessObservations,
    default_environment: Callable[[], dict[str, str]],
    /,
    args: Any,
    *,
    _attached_lifetime: bool = False,
    **kwargs: Any,
) -> TreeRun[Any]:
    """Run one child until it exits or its finite deadline ends its tree."""
    if (reason := stop_reason()) is not None:
        raise ExecutionStopped(reason)
    args = _command(args)
    timeout = kwargs.pop("timeout", DEFAULT_TIMEOUT)
    input = kwargs.pop("input", None)
    capture_output = kwargs.pop("capture_output", False)
    check = kwargs.pop("check", False)
    memory = kwargs.pop("memory", None)
    active_processes = kwargs.pop("active_processes", None)
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, int | float)
        or not math.isfinite(timeout)
        or timeout <= 0
    ):
        raise ValueError("spawn.timeout_invalid: provide a finite positive timeout")
    supplied = kwargs.pop("env", None)
    environment = default_environment() if supplied is None else dict(supplied)
    environment["GIT_TERMINAL_PROMPT"] = "0"
    kwargs["env"] = environment
    creationflags = kwargs.pop("creationflags", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    encoding = kwargs.get("encoding")
    if encoding is not None:
        try:
            valid_encoding = codecs.lookup(encoding).name == "utf-8"
        except LookupError:
            valid_encoding = False
        if not valid_encoding:
            raise ValueError("spawn.encoding_invalid: text children must use UTF-8")
    if (
        kwargs.get("text")
        or kwargs.get("universal_newlines")
        or encoding is not None
        or kwargs.get("errors") is not None
    ):
        kwargs["encoding"] = "utf-8"
    if input is not None:
        if "stdin" in kwargs:
            raise ValueError("stdin and input arguments may not both be used")
        kwargs["stdin"] = subprocess.PIPE
    else:
        if kwargs.get("stdin") is None:
            kwargs["stdin"] = subprocess.DEVNULL
        elif kwargs["stdin"] == subprocess.PIPE:
            raise ValueError("spawn.stdin_unfed: supply input or close stdin")
    if capture_output:
        if "stdout" in kwargs or "stderr" in kwargs:
            raise ValueError("stdout and stderr arguments may not be used with capture_output")
        kwargs.update(stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    job = (
        ChildJob(memory=memory, active_processes=active_processes)
        if sys.platform == "win32"
        else None
    )
    if job is None:
        kwargs["start_new_session"] = True
    watch = None
    try:
        if job is None:
            process, watch = _start_posix(
                args, processes, memory, creationflags=creationflags, **kwargs
            )
        else:
            process = JobProcess(
                job, default_environment, args, creationflags=creationflags, **kwargs
            )
    except BaseException as error:
        if job is not None:
            try:
                job.close()
            except BaseException as cleanup:
                error.add_note(f"Closing the failed child start: {cleanup}")
        raise
    if memory is not None:
        label(process.pid, memory.kind)

    group_stopped = False
    group_lock = threading.Lock()

    def stop_group() -> None:
        nonlocal group_stopped
        with group_lock:
            if not group_stopped:
                _stop_group(process.pid, processes=processes)
                group_stopped = True

    def end_owned_tree(*, finish_host_report: bool) -> None:
        if job is not None:
            job.close()  # the Job still owns descendants after the direct parent exits
        elif watch is not None:
            watch.close(finish_host_report=finish_host_report)
        else:
            stop_group()

    def request_stop() -> None:
        if job is not None:
            job.terminate()
        elif watch is not None:
            watch._stop()
        else:
            stop_group()

    def close_streams() -> None:
        failure: BaseException | None = None
        for stream in (process.stdin, process.stdout, process.stderr):
            if stream is not None:
                try:
                    stream.close()
                except BaseException as error:
                    if failure is None:
                        failure = error
                    else:
                        failure.add_note(f"Closing a child stream: {error}")
        if failure is not None:
            raise failure

    def close_abandoned_child() -> None:
        try:
            request_stop()
            if process.poll() is None:
                process.kill()
            process.wait(timeout=REAP_TIMEOUT)
        finally:
            try:
                end_owned_tree(finish_host_report=False)
            finally:
                close_streams()

    caller = _getframe(1)
    resource = register_task_resource(
        "child", close_abandoned_child, opener=(caller.f_code.co_filename, caller.f_lineno)
    )
    ended_normally = False
    failure: BaseException | None = None
    try:
        with interruptible(request_stop):
            if (reason := stop_reason()) is not None:
                raise ExecutionStopped(reason)
            if _attached_lifetime:
                while process.poll() is None:
                    try:
                        process.wait(timeout=timeout)
                    except subprocess.TimeoutExpired:
                        if (reason := stop_reason()) is not None:
                            raise ExecutionStopped(reason) from None
                stdout = stderr = None
            else:
                stdout, stderr = process.communicate(input=input, timeout=timeout)
        if (reason := stop_reason()) is not None:
            raise ExecutionStopped(reason)
        ended_normally = True
    except BaseException as error:
        failure = error
        try:
            request_stop()
        except BaseException as cleanup:
            error.add_note(f"Stopping the child tree: {cleanup}")
        try:
            if process.poll() is None:
                process.kill()
            stdout, stderr = process.communicate(timeout=REAP_TIMEOUT)
        except BaseException as cleanup:
            error.add_note(f"Reaping the child and draining its streams: {cleanup}")
        else:
            if isinstance(error, subprocess.TimeoutExpired):
                error.output, error.stderr = stdout, stderr
        raise
    finally:
        cleanup_failure: BaseException | None = None
        try:
            end_owned_tree(
                finish_host_report=(
                    ended_normally
                    and sys.platform == "linux"
                    and memory is not None
                    and memory.kind == "attached_retrieval_host_child"
                )
            )
        except BaseException as error:
            cleanup_failure = error
        try:
            close_streams()
        except BaseException as error:
            if cleanup_failure is None:
                cleanup_failure = error
            else:
                cleanup_failure.add_note(f"Closing child streams: {error}")
        if cleanup_failure is not None:
            if failure is None:
                raise cleanup_failure
            failure.add_note(f"Closing the owned child: {cleanup_failure}")
            for note in getattr(cleanup_failure, "__notes__", ()):
                failure.add_note(note)
        elif resource is not None and process.poll() is not None:
            resource.release()
    result = TreeRun(args, process.returncode, stdout, stderr, memory)
    if memory is not None:
        memory.check()
    if check:
        result.check_returncode()
    return result


class InteractiveSession:
    """Own a bounded multi-turn child; its streams and stop scope are explicit."""

    def __init__(
        self,
        *,
        processes: ProcessObservations,
        default_environment: Callable[[], dict[str, str]],
        timeout: float,
        stop_scope: str,
        affinity: int | None = None,
        priority: int | None = None,
        exit_code: int = 1,
        memory: TreeMemory | None = None,
        active_processes: int | None = None,
    ) -> None:
        """Set the finite per-turn bound, whether teardown owns a tree or its root, the tree's
        memory and, on Windows, the most processes it may hold at once."""
        if (
            isinstance(timeout, bool)
            or not isinstance(timeout, int | float)
            or not math.isfinite(timeout)
            or timeout <= 0
        ):
            raise ValueError("spawn.timeout_invalid: provide a finite positive timeout")
        if stop_scope not in {"tree", "root"}:
            raise ValueError("spawn.stop_scope_invalid")
        self._processes = processes
        self._default_environment = default_environment
        self.timeout, self.stop_scope = timeout, stop_scope
        self.affinity, self.priority, self.exit_code = affinity, priority, exit_code
        self.memory, self.active_processes = memory, active_processes
        self.child: subprocess.Popen[Any] | None = None
        self.job: ChildJob | None = None
        self._memory_watch: _PosixMemoryWatch | None = None
        self.stopped = False
        self.timed_out = False
        self.failure: BaseException | None = None
        self.timer: threading.Timer | None = None
        self._lock = threading.Lock()
        self._finished = threading.Event()
        self._interrupts = ExitStack()
        self._resource: TaskResource | None = None
        self._generation = 0

    def start(self, args: Any, **kwargs: Any) -> subprocess.Popen[Any]:
        """Start once, admitting the suspended child to its Job before execution."""
        if self.stopped or self.child is not None:
            raise RuntimeError("spawn.session_terminal")
        stdin = kwargs.pop("stdin", subprocess.PIPE)
        if stdin not in (subprocess.PIPE, subprocess.DEVNULL):
            raise ValueError("spawn.session_owns_stdin")
        supplied = kwargs.pop("env", None)
        env = self._default_environment() if supplied is None else dict(supplied)
        env["GIT_TERMINAL_PROMPT"] = "0"
        kwargs.update(stdin=stdin, env=env)
        kwargs.setdefault("stdout", subprocess.DEVNULL)
        kwargs.setdefault("stderr", subprocess.DEVNULL)
        creationflags = kwargs.pop("creationflags", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        if (
            kwargs.get("text")
            or kwargs.get("encoding") is not None
            or kwargs.get("errors") is not None
        ):
            if (
                kwargs.get("encoding") is not None
                and codecs.lookup(kwargs["encoding"]).name != "utf-8"
            ):
                raise ValueError("spawn.encoding_invalid: text children must use UTF-8")
            kwargs["encoding"] = "utf-8"
        if self.stop_scope == "tree":
            if sys.platform == "win32":
                if self.job is None:
                    self.job = ChildJob(
                        affinity=self.affinity,
                        priority=self.priority,
                        memory=self.memory,
                        active_processes=self.active_processes,
                    )
            else:
                kwargs["start_new_session"] = True
        try:
            command = _command(args)
            if self.job is not None:
                self.child = JobProcess(
                    self.job,
                    self._default_environment,
                    command,
                    creationflags=creationflags,
                    **kwargs,
                )
            elif self.stop_scope == "tree":
                self.child, self._memory_watch = _start_posix(
                    command,
                    self._processes,
                    self.memory,
                    creationflags=creationflags,
                    **kwargs,
                )
            else:
                self.child = subprocess.Popen(command, creationflags=creationflags, **kwargs)
        except BaseException:
            if self.job is not None:
                ChildJob.close(self.job)
            if self.child is not None and self.child.poll() is None:
                self.child.kill()
                self.child.wait(timeout=REAP_TIMEOUT)
            raise
        if self.memory is not None:
            label(self.child.pid, self.memory.kind)
        caller = _getframe(1)
        self._resource = register_task_resource(
            "child", self._close, opener=(caller.f_code.co_filename, caller.f_lineno)
        )
        self._arm()
        self._interrupts.enter_context(interruptible(self.stop))
        if (reason := stop_reason()) is not None:
            self.stop()
            raise ExecutionStopped(reason)
        return self.child

    def _arm(self) -> None:
        with self._lock:
            if self.stopped:
                raise RuntimeError("spawn.session_terminal")
            if self.timer is not None:
                self.timer.cancel()
            self._generation += 1
            self.timer = threading.Timer(self.timeout, self._expire, args=(self._generation,))
            self.timer.daemon = True
            self.timer.start()

    def _expire(self, generation: int) -> None:
        with self._lock:
            if self.stopped or generation != self._generation:
                return
            self.timed_out = True
        try:
            self.stop()
        except BaseException as error:
            self.failure = error

    def check(self) -> None:
        """Report an expired deadline or an unproved stop to the caller. One that has stopped
        only tells how it ended: nothing of its Task's is used by that."""
        if self._resource is not None and not self.stopped:
            self._resource.check_owner()
        if self.failure is not None:
            raise TreeNotStopped("spawn.session_stop_unconfirmed") from self.failure
        if self.memory is not None:
            self.memory.check()
        if (reason := stop_reason()) is not None:
            raise ExecutionStopped(reason)
        if self.timed_out:
            raise subprocess.TimeoutExpired(self.child.args if self.child else [], self.timeout)

    def send(self, data: Any) -> None:
        """Feed one turn within its one finite deadline, which the answer shares: a child slow to
        read the turn has that much less to answer it in."""
        self.check()
        if self.child is None or self.child.stdin is None or self.child.stdin.closed:
            raise RuntimeError("spawn.session_input_closed")
        self._arm()
        self.child.stdin.write(data)
        self.child.stdin.flush()
        self.check()

    def rest(self) -> None:
        """End the turn its caller has read: no deadline runs until the next one is sent."""
        with self._lock:
            if self.timer is not None:
                self.timer.cancel()
            self._generation += 1
        self.check()

    def close_input(self) -> None:
        """Send EOF, accepting a pipe already broken by an exited child."""
        child = self.child
        if child is None or (pipe := child.stdin) is None or pipe.closed:
            return
        try:
            pipe.close()
        except OSError as error:
            broken_pipe = isinstance(error, BrokenPipeError) or (
                sys.platform == "win32" and error.errno in {errno.EINVAL, errno.EPIPE}
            )
            if not broken_pipe or child.poll() is None:
                raise

    def stop(self) -> None:
        """Stop the owned scope and wait for its bounded termination barrier."""
        with self._lock:
            first = not self.stopped
            if first:
                self.stopped = True
                if self.timer is not None:
                    self.timer.cancel()
            child = self.child
        if not first:
            if not self._finished.wait(timeout=REAP_TIMEOUT * 3):
                raise TreeNotStopped("spawn.session_stop_unconfirmed")
            if self.failure is not None:
                raise TreeNotStopped("spawn.session_stop_unconfirmed") from self.failure
            return
        try:
            if child is not None:
                if self.job is not None:
                    self.job.terminate(exit_code=self.exit_code)
                elif self._memory_watch is not None:
                    self._memory_watch.close()
                elif self.stop_scope == "tree":
                    _stop_group(child.pid, processes=self._processes)
                elif child.poll() is None:
                    child.kill()
                if child.poll() is None:
                    child.wait(timeout=REAP_TIMEOUT)
        except BaseException as error:
            self.failure = error
            raise
        finally:
            try:
                self.close_input()
                if child is not None:
                    for stream in (child.stdout, child.stderr):
                        if stream is not None:
                            stream.close()
            except BaseException as error:
                self.failure = error
                raise
            finally:
                self._finished.set()

    def __enter__(self) -> Self:
        """Keep the session within its caller's cleanup scope."""
        return self

    def __exit__(self, *_: Any) -> None:
        """Stop the child and release its Job even when the caller fails."""
        self._close()

    def _close(self) -> None:
        try:
            self._interrupts.close()
            self.stop()
        finally:
            if self.job is not None:
                ChildJob.close(self.job)
        if self._resource is not None:
            self._resource.release()


def run_root(
    processes: ProcessObservations,
    default_environment: Callable[[], dict[str, str]],
    /,
    args: Any,
    *,
    timeout: float,
    check: bool = False,
    **kwargs: Any,
) -> subprocess.CompletedProcess[Any]:
    """Bound a normal-Host launcher while leaving its ready Host outside its root scope."""
    with InteractiveSession(
        processes=processes,
        default_environment=default_environment,
        timeout=timeout,
        stop_scope="root",
    ) as session:
        child = session.start(args, **kwargs)
        child.wait(timeout=timeout)
        session.check()
        result: subprocess.CompletedProcess[Any] = subprocess.CompletedProcess(
            args, child.returncode
        )
        if check:
            result.check_returncode()
        return result


class _Limits(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_longlong),
        ("PerJobUserTimeLimit", ctypes.c_longlong),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _Limits),
        ("IoInfo", ctypes.c_ulonglong * 6),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class _Accounting(ctypes.Structure):
    _fields_ = [
        ("TotalUserTime", ctypes.c_longlong),
        ("TotalKernelTime", ctypes.c_longlong),
        ("ThisPeriodTotalUserTime", ctypes.c_longlong),
        ("ThisPeriodTotalKernelTime", ctypes.c_longlong),
        ("TotalPageFaultCount", wintypes.DWORD),
        ("TotalProcesses", wintypes.DWORD),
        ("ActiveProcesses", wintypes.DWORD),
        ("TotalTerminatedProcesses", wintypes.DWORD),
    ]


class _CompletionPort(ctypes.Structure):
    _fields_ = [("CompletionKey", ctypes.c_void_p), ("CompletionPort", wintypes.HANDLE)]


class _NotificationLimits(ctypes.Structure):
    _fields_ = [
        ("IoReadBytesLimit", ctypes.c_ulonglong),
        ("IoWriteBytesLimit", ctypes.c_ulonglong),
        ("PerJobUserTimeLimit", ctypes.c_longlong),
        ("JobMemoryLimit", ctypes.c_ulonglong),
        ("RateControlTolerance", ctypes.c_int),
        ("RateControlToleranceInterval", ctypes.c_int),
        ("LimitFlags", wintypes.DWORD),
    ]


class _Startup(ctypes.Structure):
    """STARTUPINFOEXW."""

    _fields_ = [
        ("cb", wintypes.DWORD),
        ("lpReserved", wintypes.LPWSTR),
        ("lpDesktop", wintypes.LPWSTR),
        ("lpTitle", wintypes.LPWSTR),
        ("dwPlace", wintypes.DWORD * 7),
        ("dwFlags", wintypes.DWORD),
        ("wShowWindow", wintypes.WORD),
        ("cbReserved2", wintypes.WORD),
        ("lpReserved2", ctypes.c_void_p),
        ("hStdInput", wintypes.HANDLE),
        ("hStdOutput", wintypes.HANDLE),
        ("hStdError", wintypes.HANDLE),
        ("lpAttributeList", ctypes.c_void_p),
    ]


class _Made(ctypes.Structure):
    """PROCESS_INFORMATION."""

    _fields_ = [
        ("hProcess", wintypes.HANDLE),
        ("hThread", wintypes.HANDLE),
        ("dwProcessId", wintypes.DWORD),
        ("dwThreadId", wintypes.DWORD),
    ]


_EXTENDED_STARTUP, _UNICODE_ENVIRONMENT = 0x80000, 0x400
_INHERITED, _IN_JOBS = 0x20002, 0x2000D  # PROC_THREAD_ATTRIBUTE_HANDLE_LIST and _JOB_LIST


def _environment_block(env: Mapping[str, str]) -> str:
    """The environment as CreateProcessW reads it: sorted by name whatever its case, each once."""
    named = {name.upper(): (name, value) for name, value in env.items()}
    for name, value in named.values():
        if not name or "=" in name[1:] or "\0" in name + value:
            raise ValueError("illegal environment variable name")
    return "".join(f"{name}={value}\0" for _, (name, value) in sorted(named.items())) + "\0"


_JOB_MEMORY_LIMIT = 0x200
_JOB_MEMORY_MESSAGE = 10
_JOB_NOTIFICATION_MESSAGE = 11
_JOB_COMPLETION_KEY = 1
_HOST_BREACH_RESERVE_BYTES = 1_048_576


class ChildJob:
    """Keep the sole non-inheritable kill-on-close Job handle in its parent owner."""

    @staticmethod
    def current_limit_flags() -> int | None:
        """Read this process's current Job limits; unknown facts remain unknown."""
        if sys.platform != "win32":
            return None
        try:
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.QueryInformationJobObject.argtypes = [
                wintypes.HANDLE,
                ctypes.c_int,
                ctypes.c_void_p,
                wintypes.DWORD,
                ctypes.c_void_p,
            ]
            kernel.QueryInformationJobObject.restype = wintypes.BOOL
            limits = _ExtendedLimits()
            if kernel.QueryInformationJobObject(
                None, 9, ctypes.byref(limits), ctypes.sizeof(limits), None
            ):
                return int(limits.BasicLimitInformation.LimitFlags)
        except OSError:
            pass
        return None

    def __init__(
        self,
        *,
        affinity: int | None = None,
        priority: int | None = None,
        memory: TreeMemory | None = None,
        active_processes: int | None = None,
    ) -> None:
        """Create this parent's Job with its caller's optional affinity, priority and the most
        processes it may hold at once."""
        if sys.platform != "win32":
            raise OSError("Windows Jobs are unavailable")
        self._lock = threading.Lock()
        self.memory = memory
        if memory is not None:
            memory.source, memory.capped = "windows_job_peak", memory.enforce
        self._memory_port: int | None = None
        self._memory_thread: threading.Thread | None = None
        self._memory_failure: OSError | None = None
        self._memory_reserve: int | None = None
        self._memory_done = False
        self._close_after_watch: BaseException | None = None
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        self.kernel.CreateJobObjectW.restype = wintypes.HANDLE
        self.kernel.SetInformationJobObject.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
        ]
        self.kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        self.kernel.QueryInformationJobObject.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.c_void_p,
        ]
        self.kernel.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        self.kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        self.kernel.OpenProcess.restype = wintypes.HANDLE
        self.kernel.WaitForMultipleObjects.argtypes = [
            wintypes.DWORD,
            ctypes.POINTER(wintypes.HANDLE),
            wintypes.BOOL,
            wintypes.DWORD,
        ]
        self.kernel.WaitForMultipleObjects.restype = wintypes.DWORD
        self.kernel.InitializeProcThreadAttributeList.argtypes = [
            ctypes.c_void_p,
            wintypes.DWORD,
            wintypes.DWORD,
            ctypes.POINTER(ctypes.c_size_t),
        ]
        self.kernel.UpdateProcThreadAttribute.argtypes = [
            *(ctypes.c_void_p, wintypes.DWORD, ctypes.c_size_t, ctypes.c_void_p),
            *(ctypes.c_size_t, ctypes.c_void_p, ctypes.c_void_p),
        ]
        self.kernel.DeleteProcThreadAttributeList.argtypes = [ctypes.c_void_p]
        self.kernel.DeleteProcThreadAttributeList.restype = None
        self.kernel.CreateProcessW.argtypes = [
            *(wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, wintypes.BOOL),
            *(wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p),
        ]
        self.handle = self.kernel.CreateJobObjectW(None, None)
        if not self.handle:
            raise OSError("owned Job unavailable")
        limits = _ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if affinity is not None:
            limits.BasicLimitInformation.LimitFlags |= 0x10
            limits.BasicLimitInformation.Affinity = affinity
        if priority is not None:
            limits.BasicLimitInformation.LimitFlags |= 0x20
            limits.BasicLimitInformation.PriorityClass = priority
        if active_processes is not None:
            limits.BasicLimitInformation.LimitFlags |= 0x8  # JOB_OBJECT_LIMIT_ACTIVE_PROCESS
            limits.BasicLimitInformation.ActiveProcessLimit = active_processes
        if memory is not None and memory.enforce:
            assert memory.budget_bytes is not None
            limits.BasicLimitInformation.LimitFlags |= _JOB_MEMORY_LIMIT
            limits.JobMemoryLimit = memory.budget_bytes
        try:
            if not self.kernel.SetInformationJobObject(
                self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)
            ):
                raise OSError("owned Job limit unavailable")
            if memory is not None and memory.budget_bytes is not None:
                self._watch_job_memory(memory.budget_bytes, enforce=memory.enforce)
        except BaseException as error:
            try:
                self._close_handles()
            except BaseException as cleanup:
                error.add_note(f"Closing the failed Job start: {cleanup}")
            raise

    def _watch_job_memory(self, budget: int, *, enforce: bool) -> None:
        self.kernel.CreateIoCompletionPort.argtypes = [
            wintypes.HANDLE,
            wintypes.HANDLE,
            ctypes.c_size_t,
            wintypes.DWORD,
        ]
        self.kernel.CreateIoCompletionPort.restype = wintypes.HANDLE
        self.kernel.GetQueuedCompletionStatus.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(wintypes.DWORD),
            ctypes.POINTER(ctypes.c_size_t),
            ctypes.POINTER(ctypes.c_void_p),
            wintypes.DWORD,
        ]
        self.kernel.PostQueuedCompletionStatus.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            ctypes.c_size_t,
            ctypes.c_void_p,
        ]
        port = self.kernel.CreateIoCompletionPort(ctypes.c_void_p(-1), None, 0, 1)
        if not port:
            raise OSError("spawn.job_memory_unavailable: open completion port")
        self._memory_port = port
        association = _CompletionPort(_JOB_COMPLETION_KEY, port)
        if not self.kernel.SetInformationJobObject(
            self.handle, 7, ctypes.byref(association), ctypes.sizeof(association)
        ):
            raise OSError("spawn.job_memory_unavailable: associate completion port")
        if not enforce:
            notice = _NotificationLimits(JobMemoryLimit=budget, LimitFlags=_JOB_MEMORY_LIMIT)
            if not self.kernel.SetInformationJobObject(
                self.handle, 12, ctypes.byref(notice), ctypes.sizeof(notice)
            ):
                raise OSError("spawn.job_memory_unavailable: set notification limit")
        if enforce and self.memory is not None and self.memory.ended is not None:
            # The serving process is in its own hard-limit Job. Commit space
            # now so it can open the breach receipt after the Job refuses growth.
            self.kernel.VirtualAlloc.argtypes = [
                ctypes.c_void_p,
                ctypes.c_size_t,
                wintypes.DWORD,
                wintypes.DWORD,
            ]
            self.kernel.VirtualAlloc.restype = ctypes.c_void_p
            self.kernel.VirtualFree.argtypes = [ctypes.c_void_p, ctypes.c_size_t, wintypes.DWORD]
            self.kernel.VirtualFree.restype = wintypes.BOOL
            self._memory_reserve = self.kernel.VirtualAlloc(
                None, _HOST_BREACH_RESERVE_BYTES, 0x3000, 0x04
            )
            if self._memory_reserve is None:
                raise OSError("spawn.job_memory_unavailable: reserve breach receipt memory")
        watch = threading.Thread(target=self._read_job_memory, args=(port,), daemon=True)
        watch.start()
        self._memory_thread = watch

    def _release_memory_reserve(self) -> None:
        reserve, self._memory_reserve = self._memory_reserve, None
        if reserve is not None:
            self.kernel.VirtualFree(reserve, 0, 0x8000)  # MEM_RELEASE

    def parents(self) -> dict[int, int]:
        """Each process the Job holds, and its parent; one that cannot be opened has this process
        as its parent, so a reading names it unread or finds it gone."""
        for room in (64, 1024, 16384):  # refused with more processes than it has room for
            # Two 32-bit counts, assigned and listed, then the listed pids.
            held = (ctypes.c_size_t * (1 + room))()
            if self.kernel.QueryInformationJobObject(
                self.handle, 3, ctypes.byref(held), ctypes.sizeof(held), None
            ):  # JobObjectBasicProcessIdList
                break
        else:
            raise OSError("spawn.job_memory_unavailable: list its processes")
        query = ctypes.WinDLL("ntdll").NtQueryInformationProcess
        found: dict[int, int] = {}
        for pid in held[1 : 1 + (held[0] >> 32)]:
            basic = (ctypes.c_size_t * 6)()  # PROCESS_BASIC_INFORMATION; its last is the parent
            process = self.kernel.OpenProcess(0x1000, False, pid)
            if process:
                read = query(wintypes.HANDLE(process), 0, basic, ctypes.sizeof(basic), None) == 0
                self.kernel.CloseHandle(wintypes.HANDLE(process))
            found[pid] = basic[5] if process and read else os.getpid()
        return found

    def _job_peak(self) -> int:
        value = _ExtendedLimits()
        if not self.kernel.QueryInformationJobObject(
            self.handle, 9, ctypes.byref(value), ctypes.sizeof(value), None
        ):
            raise OSError("spawn.job_memory_unavailable: read peak")
        return int(value.PeakJobMemoryUsed)

    def _read_job_memory(self, port: int) -> None:
        memory = self.memory
        assert memory is not None
        code, key, process = wintypes.DWORD(), ctypes.c_size_t(), ctypes.c_void_p()
        try:
            while self.kernel.GetQueuedCompletionStatus(
                port, ctypes.byref(code), ctypes.byref(key), ctypes.byref(process), 0xFFFFFFFF
            ):
                if key.value == 0:
                    return  # Close posts specifically to this port.
                if key.value == _JOB_COMPLETION_KEY and code.value in {
                    _JOB_MEMORY_MESSAGE,
                    _JOB_NOTIFICATION_MESSAGE,
                }:
                    self._release_memory_reserve()
                    if memory.observe(self._job_peak(), limit_event=True):
                        self.terminate(exit_code=TREE_MEMORY_EXIT_CODE)
                    return  # One breach verdict per tree.
            raise OSError("spawn.job_memory_unavailable: receive notification")
        except OSError as error:
            self._memory_failure = error
            if memory.enforce:
                with suppress(OSError, TreeNotStopped):
                    self.terminate()
        finally:
            with self._lock:
                self._memory_done = True
                if (failure := self._close_after_watch) is not None:
                    self._close_after_watch = None
                    try:
                        self._close_handles()
                    except BaseException as error:
                        failure.add_note(f"Closing the Job after its memory watch: {error}")

    def assign(self, process: int) -> None:
        """Assign the caller-owned process handle to this Job."""
        if sys.platform != "win32":
            raise OSError("Windows Jobs are unavailable")
        if not self.kernel.AssignProcessToJobObject(self.handle, process):
            raise ctypes.WinError(ctypes.get_last_error())

    def start(
        self,
        program: str | None,
        command: str,
        *,
        inherit: bool,
        flags: int,
        env: Mapping[str, str] | None,
        directory: str | None,
        startup: subprocess.STARTUPINFO,
    ) -> tuple[int, int]:
        """Make a child that is in this Job from its first moment; its handle and its pid. One made
        first and admitted after would stand suspended for good where its parent ended between."""
        if sys.platform != "win32":
            raise OSError("Windows Jobs are unavailable")
        sys.audit("_winapi.CreateProcess", program, command, directory)
        given = [int(one) for one in (startup.lpAttributeList or {}).get("handle_list", ())]
        lists = [(_IN_JOBS, (wintypes.HANDLE * 1)(self.handle))]
        if given:
            lists.append((_INHERITED, (wintypes.HANDLE * len(given))(*given)))
        size = ctypes.c_size_t()
        self.kernel.InitializeProcThreadAttributeList(None, len(lists), 0, ctypes.byref(size))
        attributes = ctypes.create_string_buffer(size.value)
        if not self.kernel.InitializeProcThreadAttributeList(
            attributes, len(lists), 0, ctypes.byref(size)
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        made, asked = _Made(), _Startup()
        asked.cb, asked.lpAttributeList = ctypes.sizeof(asked), ctypes.addressof(attributes)
        asked.dwFlags, asked.wShowWindow = startup.dwFlags, startup.wShowWindow
        asked.hStdInput, asked.hStdOutput, asked.hStdError = (
            None if one is None else int(one)
            for one in (startup.hStdInput, startup.hStdOutput, startup.hStdError)
        )
        try:
            for kind, values in lists:
                if not self.kernel.UpdateProcThreadAttribute(
                    attributes, 0, kind, values, ctypes.sizeof(values), None, None
                ):
                    raise ctypes.WinError(ctypes.get_last_error())
            if not self.kernel.CreateProcessW(
                program,
                ctypes.create_unicode_buffer(command),
                None,
                None,
                inherit,
                flags | _EXTENDED_STARTUP | _UNICODE_ENVIRONMENT,
                None if env is None else ctypes.create_unicode_buffer(_environment_block(env)),
                directory,
                ctypes.byref(asked),
                ctypes.byref(made),
            ):
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            self.kernel.DeleteProcThreadAttributeList(attributes)
        _winapi.CloseHandle(made.hThread)
        return int(made.hProcess), int(made.dwProcessId)

    def terminate(self, *, exit_code: int = 1) -> None:
        """Stop this Job and prove each captured member exited, keeping the Job readable."""
        with self._lock:
            self._terminate(exit_code)

    def _terminate(self, exit_code: int) -> None:
        if sys.platform != "win32":
            raise OSError("Windows Jobs are unavailable")
        if not self.handle:
            return
        deadline = time.monotonic() + REAP_TIMEOUT
        held: dict[int, int] = {}
        refused: dict[int, int] = {}  # each listed member Windows would not open, with its error

        def unproved(reason: str) -> TreeNotStopped:
            members = ", ".join(f"{pid} (error {code})" for pid, code in refused.items())
            named = f"; cannot open member {members}" if members else ""
            return TreeNotStopped(f"spawn.tree_not_stopped: {reason}{named}")

        def accounting() -> _Accounting:
            value = _Accounting()
            if not self.kernel.QueryInformationJobObject(
                self.handle, 1, ctypes.byref(value), ctypes.sizeof(value), None
            ):
                raise ctypes.WinError(ctypes.get_last_error())
            return value

        def capture(count: int) -> set[int]:
            # A bounded buffer also admits members racing the accounting read.
            size = 8 + ctypes.sizeof(ctypes.c_size_t) * max(count + 64, 64)
            members = ctypes.create_string_buffer(size)
            if not self.kernel.QueryInformationJobObject(self.handle, 3, members, size, None):
                raise TreeNotStopped("spawn.tree_not_stopped: Job members unmeasured")
            length = wintypes.DWORD.from_buffer(members, 4).value
            pids = (ctypes.c_size_t * length).from_buffer(members, 8)
            acquired = set()
            refused.clear()
            for pid in pids:
                if pid in held:
                    continue
                handle = self.kernel.OpenProcess(0x00100000, False, pid)
                if handle:
                    held[pid] = handle
                    acquired.add(pid)
                elif (code := ctypes.get_last_error()) != 87:
                    refused[pid] = code  # it may be ending: the active count proves the stop
            return acquired

        try:
            before = accounting()
            if not before.ActiveProcesses:
                return
            capture(before.ActiveProcesses)
            limits = _ExtendedLimits()
            if not self.kernel.QueryInformationJobObject(
                self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits), None
            ):
                raise ctypes.WinError(ctypes.get_last_error())
            limits.BasicLimitInformation.LimitFlags |= 0x8
            limits.BasicLimitInformation.ActiveProcessLimit = before.ActiveProcesses
            if not self.kernel.SetInformationJobObject(
                self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)
            ):
                raise ctypes.WinError(ctypes.get_last_error())
            if not self.kernel.TerminateJobObject(self.handle, exit_code):
                raise ctypes.WinError(ctypes.get_last_error())

            def wait_held() -> None:
                handles = list(held.values())
                for start in range(0, len(handles), 64):
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise unproved("Job deadline")
                    batch = handles[start : start + 64]
                    result = self.kernel.WaitForMultipleObjects(
                        len(batch),
                        (wintypes.HANDLE * len(batch))(*batch),
                        True,
                        max(1, int(remaining * 1000)),
                    )
                    if result != 0:
                        raise unproved(f"Job wait {result}")

            wait_held()
            # The Job's active count proves the stop. A member that joined after the first
            # capture and already exited (or one the active-process limit refused) is counted in
            # TotalProcesses but never captured, so only an active member is waited for.
            while (after := accounting()).ActiveProcesses:
                if not capture(after.ActiveProcesses) and time.monotonic() >= deadline:
                    raise unproved("uncaptured Job members")
                wait_held()
        finally:
            for handle in held.values():
                _winapi.CloseHandle(handle)

    def finish_memory(self) -> None:
        """Drain the memory verdict before releasing the completion port."""
        if self._memory_thread is not None:
            self.kernel.PostQueuedCompletionStatus(self._memory_port, 0, 0, None)
            self._memory_thread.join(timeout=REAP_TIMEOUT + 1.0)
            if self._memory_thread.is_alive():
                raise TreeNotStopped("spawn.tree_not_stopped: Job memory watch unconfirmed")
            self._memory_thread = None
        self._release_memory_reserve()
        if self._memory_port is not None:
            port, self._memory_port = self._memory_port, None
            _winapi.CloseHandle(port)
        if self.memory is not None:
            self.memory.observe(self._job_peak())
            self.memory.finish()
        if self._memory_failure is not None:
            raise self._memory_failure

    def _close_handles(self) -> None:
        """Release the Job resources after the memory watch has finished using them."""
        self._release_memory_reserve()
        port, self._memory_port = self._memory_port, None
        handle, self.handle = self.handle, None
        try:
            if port is not None:
                _winapi.CloseHandle(port)
        except BaseException as error:
            if handle is not None:
                try:
                    _winapi.CloseHandle(handle)
                except BaseException as cleanup:
                    error.add_note(f"Closing the Job handle: {cleanup}")
            raise
        else:
            if handle is not None:
                _winapi.CloseHandle(handle)

    def close(self) -> None:
        """Stop the Job and release its handles once the memory watch no longer uses them."""
        with self._lock:
            if not self.handle:
                return
            if self._close_after_watch is not None:
                raise self._close_after_watch
        failure: BaseException | None = None
        for stop in (self.finish_memory, self.terminate):
            try:
                stop()
            except BaseException as error:
                if failure is None:
                    failure = error
                else:
                    failure.add_note(f"Stopping the Job: {error}")
        try:
            with self._lock:
                if self._memory_thread is not None and not self._memory_done:
                    # An unjoined watcher owns both handles until its final native access.
                    assert failure is not None
                    self._close_after_watch = failure
                else:
                    self._close_handles()
        except BaseException as error:
            if failure is None:
                raise
            failure.add_note(f"Closing Job handles: {error}")
        if failure is not None:
            raise failure
