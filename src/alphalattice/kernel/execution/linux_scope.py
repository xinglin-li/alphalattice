"""Admit a Linux child to a user cgroup before releasing its first instruction."""

from __future__ import annotations

import ctypes
import errno
import os
import select
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from contextlib import suppress
from functools import partial
from pathlib import Path
from typing import Any
from uuid import uuid4

_CGROUP = Path("/sys/fs/cgroup")
_READ_AGAIN = 0.1
"""Seconds a stop sleeps at most before it reads its cgroup again. The kernel tells of a change at
most once in 10 ms, and a word still held back goes with a cgroup removed meanwhile; the removal
itself wakes nobody."""
_RUNTIME = "XDG_RUNTIME_DIR"
"""Where the scope launcher finds the user manager. A child whose environment lacks it (a
plugin child keeps only a few names) has it lent to its launcher alone."""
_BOOT = """import os, sys
ready, start = map(int, sys.argv[1:3])
with open("/proc/self/cgroup", "rb") as record:
    os.write(ready, record.read())
os.close(ready)
if os.read(start, 1) != b"1":
    raise SystemExit(1)
os.close(start)
if sys.argv[3]:
    del os.environ[sys.argv[3]]
os.execvpe(sys.argv[4], sys.argv[4:], os.environ)
"""


def own_group(record: Path = Path("/proc/self/cgroup")) -> str:
    """This process's cgroup record; empty where the system keeps none."""
    try:
        return record.read_text().strip()
    except FileNotFoundError:
        return ""


def release_limit(
    before: str, root: Path = _CGROUP, record: Path = Path("/proc/self/cgroup")
) -> None:
    """Clear the cap an unready observer left on the serving cgroup its attach moved this process
    into from ``before``, so a Host that observes its budget has no native limit. A process the
    attach never moved keeps the cgroup it inherited, cap and all. A cap that cannot be cleared
    refuses by name."""
    group = own_group(record)
    if group == before:
        return
    path = (root / group.removeprefix("0::/")).resolve()
    if not (
        group.startswith("0::/")
        and path.is_relative_to(root)
        and path.name == "serving"
        and path.parent.name.startswith("alphalattice-")
    ):
        return
    for name, value in (("memory.max", "max"), ("memory.oom.group", "0")):
        with suppress(FileNotFoundError):  # a cgroup without the memory controller has no cap
            (path / name).write_text(value, encoding="ascii")


def _text(path: Path) -> str | None:
    """A cgroup file's text; None once the kernel has removed its cgroup."""
    try:
        return path.read_text(encoding="ascii")
    except FileNotFoundError:
        return None


def _populated(events: Any) -> bool:
    """Whether a cgroup's open ``cgroup.events`` says a process is still in its tree."""
    events.seek(0)
    return b"populated 0" not in events.read().splitlines()


def _groups(directory: Path) -> list[Path]:
    """`directory` and every subgroup below it, by ``os.scandir``: a subgroup the kernel removed
    meanwhile is absent, and any other unreadable directory raises by name."""
    try:
        entries = sorted(entry.name for entry in os.scandir(directory) if entry.is_dir())
    except FileNotFoundError:
        return []
    return [directory, *(group for name in entries for group in _groups(directory / name))]


def _name(comm: Path) -> str | None:
    """A process's name from its ``comm`` file; None once it has ended."""
    text = _text(comm)
    return None if text is None else text.strip()


def available() -> bool:
    """Find a user manager on a unified cgroup v2 hierarchy."""
    return (
        sys.platform == "linux"
        and shutil.which("systemd-run") is not None
        and (_CGROUP / "cgroup.controllers").is_file()
        and (_runtime_directory() / "systemd/private").is_socket()
    )


def _runtime_directory() -> Path:
    return Path(f"/run/user/{vars(os)['getuid']()}")  # absent from Windows's os


def enable_child_subreaper() -> None:
    """Let a dedicated Linux launcher adopt its own descendants after reparenting."""
    prctl = ctypes.CDLL(None, use_errno=True).prctl
    prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
    set_child_subreaper = 36
    if prctl(set_child_subreaper, 1, 0, 0, 0) != 0:
        raise OSError("spawn.child_subreaper_unavailable")


class LinuxScope:
    """Hold accounting and termination for one new, verified cgroup."""

    def __init__(
        self,
        directory: Path,
        *,
        subgroup: bool = False,
        ended_for_memory: Callable[[], bool] | None = None,
    ) -> None:
        """Hold this scope's event and anonymous-memory readers. ``ended_for_memory`` asks the
        manager of a limited scope how it ended, once its cgroup and the count in it are gone."""
        self._ended_for_memory = ended_for_memory
        self.directory = directory
        self.subgroup = subgroup
        self.events = None if subgroup else (directory / "memory.events").open("rb", buffering=0)
        self._statistics = None
        if self.events is not None:
            try:
                self._statistics = (directory / "memory.stat").open("rb", buffering=0)
            except OSError:
                self.events.close()
                raise
        self._peak = 0
        self._limit_event = False

    def processes(self, proc: Path = Path("/proc")) -> list[tuple[int, str | None]]:
        """Each process in this scope's cgroup and its subgroups, with its name (None when it
        has ended since): the members its limit counts. Empty once the kernel has ended them."""
        listed = [_text(group / "cgroup.procs") for group in _groups(self.directory)]
        pids = [pid for text in listed if text is not None for pid in text.split()]
        return [(int(pid), _name(proc / pid / "comm")) for pid in pids]

    def sample(self) -> tuple[int, bool]:
        """Keep the observed anonymous peak and any OOM, including after removal."""
        assert self.events is not None and self._statistics is not None
        try:
            self.events.seek(0)
            events = self.events.read()
            if not self._limit_event:
                for line in events.splitlines():
                    name, count = line.split()
                    if name in {b"oom", b"oom_kill"} and int(count):
                        self._limit_event = True
                        break
            self._statistics.seek(0)
            for line in self._statistics.read().splitlines():
                if line.startswith(b"anon "):
                    self._peak = max(self._peak, int(line[5:]))
                    break
            else:
                raise OSError(errno.EIO, "memory.stat is missing the anon counter")
        except OSError as error:
            if error.errno not in {errno.ENOENT, errno.ENODEV}:
                raise
            ask, self._ended_for_memory = self._ended_for_memory, None
            if ask is not None and not self._limit_event:
                self._limit_event = ask()
        return self._peak, self._limit_event

    def wait(self, *stops: int) -> None:
        """Wait on native memory changes or the explicit watcher teardown."""
        assert self.events is not None
        native = vars(select)  # These Linux interfaces are absent from Windows's select.
        watcher = native["poll"]()
        watcher.register(self.events, native["POLLPRI"])
        for stop in stops:
            watcher.register(stop, native["POLLIN"])
        watcher.poll(1000)  # Anonymous memory can change without an event.

    def stop(self, *, deadline: float | None = None) -> None:
        """Kill the whole cgroup, including descendants in other sessions. A cgroup that has gone
        (its files absent, or ENODEV once its manager removed the emptied scope) has ended."""
        native = vars(select)
        try:
            (self.directory / "cgroup.kill").write_bytes(b"1")
            with (self.directory / "cgroup.events").open("rb", buffering=0) as events:
                watcher = native["poll"]()
                watcher.register(events, native["POLLPRI"])
                deadline = time.monotonic() + 5 if deadline is None else deadline
                while populated := _populated(events):  # read again after the last sleep too
                    if (left := deadline - time.monotonic()) <= 0:
                        break
                    watcher.poll(max(1, int(min(left, _READ_AGAIN) * 1000)))
            if not populated:
                return
            held = ", ".join(f"{pid} {name or 'ended'}" for pid, name in self.processes())
        except OSError as error:
            if error.errno not in {errno.ENOENT, errno.ENODEV}:
                raise
            return  # The emptied cgroup was removed by its manager: its tree has ended.
        raise RuntimeError(f"spawn.tree_not_stopped: Linux cgroup still populated: {held}")

    def close(self) -> None:
        """Release the held accounting descriptors."""
        if self._statistics is not None:
            self._statistics.close()
        if self.events is not None:
            self.events.close()
        if self.subgroup:
            with suppress(FileNotFoundError):
                self.directory.rmdir()


def start(
    args: Any, *, limit: int | None, options: dict[str, Any]
) -> tuple[subprocess.Popen[Any], LinuxScope]:
    """Start a child behind a pipe until its scope and memory limit are verified. A limited child
    is given no swap: `memory.max` counts what is resident, so past its limit the kernel would
    page the rest out and the child would hold both."""
    name = f"alphalattice-{uuid4().hex}.scope"
    command = [
        "systemd-run",
        "--user",
        "--scope",
        "--quiet",
        f"--unit={name}",
        "--property=MemoryAccounting=yes",
    ]
    if limit is not None:
        command.extend((f"--property=MemoryMax={limit}", "--property=MemorySwapMax=0"))
        command.append("--property=OOMPolicy=kill")
    original = list(args) if isinstance(args, list | tuple) else [args]
    environment = dict(options["env"])  # each caller names the child's whole environment
    lent = "" if _RUNTIME in environment else _RUNTIME  # the boot removes it before the exec
    environment.setdefault(_RUNTIME, str(_runtime_directory()))
    options["env"] = environment
    ready_read, ready_write = os.pipe()
    start_read, start_write = os.pipe()
    with (
        os.fdopen(ready_read, "rb") as ready,
        os.fdopen(ready_write, "wb") as ready_child,
        os.fdopen(start_read, "rb") as start_child,
        os.fdopen(start_write, "wb") as release,
    ):
        pass_fds = set(options.pop("pass_fds", ())) | {ready_write, start_read}
        process = subprocess.Popen(
            [
                *command,
                "--",
                sys.executable,
                "-I",
                "-c",
                _BOOT,
                str(ready_write),
                str(start_read),
                lent,
                *original,
            ],
            pass_fds=tuple(sorted(pass_fds)),
            creationflags=options.pop("creationflags", getattr(subprocess, "CREATE_NO_WINDOW", 0)),
            **options,
        )
        ready_child.close()
        start_child.close()
        scope = None
        try:
            if not select.select([ready], [], [], 5)[0]:
                raise OSError("spawn.cgroup_admission_unproved: launch acknowledgment timed out")
            scope = _verify(ready.read(4096).decode().strip(), name, limit, environment)
            release.write(b"1")
            release.flush()
            process.args = args
            return process, scope
        except BaseException:
            if scope is not None:
                with suppress(OSError):
                    scope.stop()
                scope.close()
            with suppress(ProcessLookupError):
                process.kill()
            process.wait(timeout=5)
            raise


def _scope_directory(record: str, name: str) -> Path:
    path = (_CGROUP / record.removeprefix("0::/")).resolve()
    if not record.startswith("0::/") or not path.is_relative_to(_CGROUP) or path.name != name:
        raise OSError("spawn.cgroup_admission_unproved")
    return path


def _verify(record: str, name: str, limit: int | None, environment: dict[str, str]) -> LinuxScope:
    path = _scope_directory(record, name)
    if limit is None:
        return _accounting(path, limit)
    require_no_swap(path)
    return _accounting(path, limit, partial(_ended_for_memory, name, environment))


def _ended_for_memory(unit: str, environment: dict[str, str]) -> bool:
    """Whether the kernel ended this scope for its memory, by its manager's record. The manager
    removes the cgroup, its count with it, as soon as the tree is gone, and keeps the reason. It
    is reached through the ``environment`` its launch reached it with."""
    said = subprocess.run(
        ["systemctl", "--user", "show", unit, "--property=Result", "--value"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        env=environment,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        check=True,
        timeout=5,
    )
    return said.stdout.strip() == "oom-kill"


def require_no_swap(group: Path) -> None:
    """Refuse a limited cgroup that may move memory to swap, or that does not say it may not."""
    if (_text(group / "memory.swap.max") or "unread").strip() != "0":
        raise OSError("spawn.cgroup_admission_unproved: MemorySwapMax differs")


def _accounting(
    path: Path, limit: int | None, ended_for_memory: Callable[[], bool] | None = None
) -> LinuxScope:
    if limit is not None:
        maximum = (path / "memory.max").read_text().strip()
        page_size = int(vars(os)["sysconf"]("SC_PAGE_SIZE"))
        if maximum == "max" or not 0 <= limit - int(maximum) < page_size:
            raise OSError("spawn.cgroup_admission_unproved: MemoryMax differs")
    return LinuxScope(path, ended_for_memory=ended_for_memory)


def attach(pid: int, limit: int | None = None, *, supervisor: bool = False) -> LinuxScope:
    """Admit the serving process to a verified native scope."""
    name = f"alphalattice-{uuid4().hex}.scope"
    pids = ["2", str(pid), str(os.getpid())] if supervisor else ["1", str(pid)]
    properties = ["PIDs", "au", *pids, "MemoryAccounting", "b", "true"]
    if supervisor:
        properties += ["Delegate", "b", "true"]
    subprocess.run(
        [
            "busctl",
            "--user",
            "call",
            "org.freedesktop.systemd1",
            "/org/freedesktop/systemd1",
            "org.freedesktop.systemd1.Manager",
            "StartTransientUnit",
            "ssa(sv)a(sa(sv))",
            name,
            "fail",
            "3" if supervisor else "2",
            *properties,
            "0",
        ],
        stdout=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        check=True,
        timeout=5,
    )
    record = Path(f"/proc/{pid}/cgroup")
    # The synchronous start joins the manager's queued start job for this unit.
    subprocess.run(
        ["systemctl", "--user", "start", name],
        stdout=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        check=True,
        timeout=5,
    )
    path = _scope_directory(record.read_text().strip(), name)
    if not supervisor:
        return LinuxScope(path)

    # Keep the uncapped observer in a sibling cgroup. Its live scope retains the
    # serving cgroup's native memory peak and event counters after a kernel OOM.
    observer, serving = path / "observer", path / "serving"
    observer.mkdir()
    serving.mkdir()
    (observer / "cgroup.procs").write_text(str(os.getpid()), encoding="ascii")
    (serving / "cgroup.procs").write_text(str(pid), encoding="ascii")
    (path / "cgroup.subtree_control").write_text("+memory", encoding="ascii")
    if limit is not None:
        (serving / "memory.max").write_text(str(limit), encoding="ascii")
        (serving / "memory.oom.group").write_text("1", encoding="ascii")
    if _scope_directory(record.read_text().strip(), "serving") != serving:
        raise OSError("spawn.cgroup_admission_unproved: Host is outside the capped cgroup")
    return _accounting(serving, limit)


def worker_scope(pid: int) -> LinuxScope:
    """Keep worker ownership below the serving Host's budget when it has a scope."""
    record = Path(f"/proc/{pid}/cgroup")
    serving = (_CGROUP / record.read_text().strip().removeprefix("0::/")).resolve()
    if (
        serving.is_relative_to(_CGROUP)
        and serving.name == "serving"
        and serving.parent.name.startswith("alphalattice-")
        and (serving.parent / "observer").is_dir()
    ):
        worker = serving / f"worker-{uuid4().hex}"
        worker.mkdir()
        try:
            (worker / "cgroup.procs").write_text(str(pid), encoding="ascii")
            if _scope_directory(record.read_text().strip(), worker.name) != worker:
                raise OSError("spawn.cgroup_admission_unproved: misplaced worker")
        except BaseException:
            with suppress(OSError):
                worker.rmdir()
            raise
        return LinuxScope(worker, subgroup=True)
    return attach(pid)


def is_host_observer(pid: int) -> bool:
    """Recognize the external reporter in the managed serving scope's sibling."""
    try:
        group = Path(f"/proc/{pid}/cgroup").read_text().strip()
    except FileNotFoundError:
        return False
    path = (_CGROUP / group.removeprefix("0::/")).resolve()
    return (
        group.startswith("0::/")
        and path.is_relative_to(_CGROUP)
        and path.name == "observer"
        and path.parent.name.startswith("alphalattice-")
        and path.parent.name.endswith(".scope")
        and (path.parent / "serving").is_dir()
    )
