"""The process-death recovery harness shared by the Portfolio and workspace owners.

Two halves, deliberately in two places. The spawner and handshake live here,
once. The phase table -- what the child does before it reports its boundary --
is each owner's own ``_crash_child(workspace, phase)`` in its test module,
because the phases are the owner's recovery contract, not a shared fixture.
"""

from __future__ import annotations

import ctypes
import json
import os
import queue
import subprocess
import sys
from contextlib import contextmanager, suppress
from pathlib import Path
from threading import Thread
from typing import Any

import psutil

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.control.observation_runtime.telemetry.process_metrics import (
    _process_tree_ids,
)
from alphalattice.foundation.data_layer import history
from tests.pytest_environment import released, serve_apart, with_its_tasks


def _creation_filtered_tree(root: int, parents: dict[int, int], birth) -> tuple[int, ...]:
    """A reused parent PID does not adopt children older than that process."""
    selected = [root]
    pending = [root]
    while pending:
        parent = pending.pop()
        parent_birth = birth(parent)
        if parent_birth is None:
            continue
        for pid, parent_pid in parents.items():
            if parent_pid != parent or pid in selected:
                continue
            created = birth(pid)
            if created is not None and created >= parent_birth:
                selected.append(pid)
                pending.append(pid)
    return tuple(selected)


def _terminate_windows_owned_tree(child) -> None:
    """Only lifetime-verified descendants; terminate the same handles verified.

    Telemetry's PID-only graph is deliberately NOT destructive authority. A
    real PID reuse made it include an unrelated, older OneDrive service here.
    Keep this stricter cleanup in the test owner, not in scientific source pins.
    """
    from ctypes import wintypes as w

    class Entry(ctypes.Structure):
        _fields_ = [
            ("size", w.DWORD),
            ("usage", w.DWORD),
            ("pid", w.DWORD),
            ("heap", ctypes.c_size_t),
            ("module", w.DWORD),
            ("threads", w.DWORD),
            ("parent", w.DWORD),
            ("priority", w.LONG),
            ("flags", w.DWORD),
            ("name", w.WCHAR * 260),
        ]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateToolhelp32Snapshot.argtypes = [w.DWORD, w.DWORD]
    kernel.CreateToolhelp32Snapshot.restype = w.HANDLE
    kernel.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    kernel.OpenProcess.restype = w.HANDLE
    kernel.CloseHandle.argtypes = [w.HANDLE]
    kernel.CloseHandle.restype = w.BOOL
    kernel.GetProcessTimes.argtypes = [w.HANDLE, *([ctypes.POINTER(w.FILETIME)] * 4)]
    kernel.GetProcessTimes.restype = w.BOOL
    kernel.GetExitCodeProcess.argtypes = [w.HANDLE, ctypes.POINTER(w.DWORD)]
    kernel.GetExitCodeProcess.restype = w.BOOL
    kernel.TerminateProcess.argtypes = [w.HANDLE, w.UINT]
    kernel.TerminateProcess.restype = w.BOOL
    for name in ("Process32FirstW", "Process32NextW"):
        method = getattr(kernel, name)
        method.argtypes = [w.HANDLE, ctypes.POINTER(Entry)]
        method.restype = w.BOOL

    def parents() -> dict[int, int]:
        snapshot = kernel.CreateToolhelp32Snapshot(2, 0)
        if snapshot == ctypes.c_void_p(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            entry = Entry(size=ctypes.sizeof(Entry))
            result = {}
            more = kernel.Process32FirstW(snapshot, ctypes.byref(entry))
            while more:
                result[int(entry.pid)] = int(entry.parent)
                more = kernel.Process32NextW(snapshot, ctypes.byref(entry))
            return result
        finally:
            kernel.CloseHandle(snapshot)

    def created(handle):
        times = [w.FILETIME() for _ in range(4)]
        if not kernel.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
            raise ctypes.WinError(ctypes.get_last_error())
        return (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime

    handles = {}
    births = {child.pid: created(int(child._handle))}

    def birth(pid):
        if pid not in births:
            handle = kernel.OpenProcess(0x1000, False, pid)
            if not handle:
                return None
            handles[pid] = handle
            births[pid] = created(handle)
        return births[pid]

    try:
        admitted = _creation_filtered_tree(child.pid, parents(), birth)
        # Recheck parent links after opening handles: a PID may have been reused
        # between the first snapshot and OpenProcess.
        current = {pid: parent for pid, parent in parents().items() if pid in admitted}
        admitted = _creation_filtered_tree(child.pid, current, births.get)
        if child.poll() is not None:
            return  # the anchor exited; its numeric PID is no longer an ownership root
        for pid in reversed(admitted):
            if pid == child.pid:
                if child.poll() is None:
                    child.terminate()  # Popen owns this handle, not a PID lookup.
                continue
            handle = kernel.OpenProcess(0x1001, False, pid)
            if not handle:
                if ctypes.get_last_error() == 87:  # exited before handle acquisition
                    continue
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                if created(handle) != births[pid]:
                    continue  # another process now owns the numeric PID
                code = w.DWORD()
                if not kernel.GetExitCodeProcess(handle, ctypes.byref(code)):
                    raise ctypes.WinError(ctypes.get_last_error())
                if code.value == 259 and not kernel.TerminateProcess(handle, 1):
                    raise ctypes.WinError(ctypes.get_last_error())
            finally:
                kernel.CloseHandle(handle)
    finally:
        for handle in handles.values():
            kernel.CloseHandle(handle)


def child_import_paths(module_dir: Path | None = None) -> list[str]:
    """The ``sys.path`` prefix a spawned child needs to import a test module by name.

    The worktree root (for ``tests``), ``src`` and ``scripts`` -- nothing else.
    The flat layout gave a self-spawned test file its own directory for free
    and each module patched the rest in; the package tree gives neither, so a
    child is started through ``-c`` with this prefix and the module's package
    name.
    """
    root = Path(__file__).resolve().parents[2]
    paths = [str(root / "src"), str(root / "scripts"), str(root)]
    if module_dir is not None:
        paths.append(str(module_dir))
    return paths


def _is_tracker(process: psutil.Process) -> bool:
    with suppress(psutil.Error):
        return "multiprocessing.resource_tracker" in " ".join(process.cmdline())
    return False


def _kill_but_trackers(processes: list[psutil.Process]) -> list[psutil.Process]:
    """SIGKILL each process except multiprocessing's resource trackers, and return those.

    A spawn-context lock is a named POSIX semaphore whose name only its tracker unlinks, once
    every process holding the tracker's pipe has died. A forced death kills the product's
    processes, not Python's: a tracker killed with them leaks every name until the machine
    restarts, and a long-lived node runs out (1207-T1-8: mac1 at 56 of 10,000 after 24 days,
    Errno 28 on any new lock)."""
    trackers = []
    for process in processes:
        if _is_tracker(process):
            trackers.append(process)
            continue
        with suppress(psutil.NoSuchProcess, psutil.AccessDenied):  # a zombie: already dead
            process.kill()
    return trackers


def _trackers_done(trackers: list[psutil.Process]) -> None:
    """Wait for the spared trackers to unlink their names and exit; kill one that cannot."""
    _, alive = psutil.wait_procs(trackers, timeout=30)
    for tracker in alive:  # a holder outside the killed set keeps its pipe open
        with suppress(psutil.NoSuchProcess):
            tracker.kill()


def _record_semaphores(path: str) -> None:
    """In the child: note each named semaphore its spawn-context locks register with the
    tracker, so the parent can prove the death left none behind (Windows names none)."""
    from multiprocessing import resource_tracker

    register = resource_tracker.register

    def recorded(name: str, rtype: str) -> None:
        if rtype == "semaphore":
            with open(path, "a", encoding="utf-8") as names:
                names.write(name + "\n")
        register(name, rtype)

    resource_tracker.register = recorded


def _leaked(path: Path) -> list[str]:
    """The recorded names still present after the death, each unlinked as it is found."""
    if not path.is_file():
        return []
    import _multiprocessing

    leaked = []
    for name in dict.fromkeys(path.read_text(encoding="utf-8").split()):
        with suppress(FileNotFoundError):
            _multiprocessing.sem_unlink(name)
            leaked.append(name)
    path.unlink()
    return leaked


def _group(leader: int) -> list[psutil.Process]:
    """Every process in the POSIX group `leader` leads, reparented orphans included."""
    members = []
    for process in psutil.process_iter():
        with suppress(psutil.Error, OSError):
            if os.getpgid(process.pid) == leader:
                members.append(process)
    return members


def crash(process: subprocess.Popen[Any]) -> None:
    """End a Host as a crash ends it, with every worker it started, and return once the data root
    it held can be opened again."""
    workers = psutil.Process(process.pid).children(recursive=True)
    process.kill()
    process.communicate(timeout=15)
    for worker in workers:
        with suppress(psutil.NoSuchProcess):
            worker.kill()
    psutil.wait_procs(workers, timeout=30)
    released(history.data_root())


@contextmanager
def forced_process(
    workspace: Path,
    module: str,
    phase: str,
    *,
    module_dir: Path | None = None,
    boundary_timeout_seconds: float = 300,
):  # type: ignore[no-untyped-def]
    """Run ``module._crash_child(workspace, phase)`` in a child and stop at its boundary.

    The child prints one ``CRASH_BOUNDARY:<json>`` line when it reaches the phase
    under test; the parent verifies the reporting PID is a descendant of the
    process it started, yields that message, and afterwards terminates only that
    owned process tree. POSIX children start in their own session so teardown can
    stop their process group even when tree enumeration is unavailable. The kill
    spares multiprocessing's resource trackers, which unlink the named semaphores
    the dead processes held; every name the child registered must be gone after
    the death, or the run leaves the machine fewer semaphores than it found.

    ``boundary_timeout_seconds`` is a hang budget, not a performance bound: the
    wait returns the moment the boundary line arrives, and a child that exits
    early fails at once through the EOF sentinel, so a liberal default costs
    nothing on the healthy path. It was sixty seconds, which the routed lane at
    eight workers proved is a budget for a lightly loaded machine -- a child
    that builds a real workspace before its boundary can legitimately take
    longer under contention -- so it is three hundred, and a caller with a
    heavier phase still raises it explicitly.
    """
    paths = child_import_paths(module_dir)
    named = workspace.parent / f".{workspace.name}-semaphores-{os.getpid()}-{id(workspace):x}"
    command = (
        f"import sys; sys.path[:0] = {paths!r}; "
        "from tests.portfolio_strategy_lab.process_death import _record_semaphores; "
        f"_record_semaphores(sys.argv[3]); from {module} import _crash_child; "
        "_crash_child(sys.argv[1], sys.argv[2])"
    )
    env = dict(os.environ, ALPHALATTICE_NETWORK_DISABLED="1")
    env.pop("PYTHONPATH", None)
    # A Host a wider fixture serves may hold this process's data root: the child then holds one
    # of its own, and the Tasks it recorded come back with the workspace once it is dead.
    apart = history.holding() is not None
    if apart:
        env[history.DATA_ROOT_ENV] = str(serve_apart(workspace))
    with spawn.InteractiveSession(
        timeout=boundary_timeout_seconds + 120, stop_scope="tree"
    ) as session:
        child = session.start(
            [sys.executable, "-u", "-c", command, str(workspace), phase, str(named)],
            cwd=workspace.parent,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=os.name != "nt",
        )
        messages = queue.Queue()
        child_output = []

        def read():  # type: ignore[no-untyped-def]
            assert child.stdout is not None
            for line in child.stdout:
                child_output.append(line)
                if len(child_output) > 40:
                    child_output.pop(0)
                if line.startswith("CRASH_BOUNDARY:"):
                    messages.put(json.loads(line.removeprefix("CRASH_BOUNDARY:")))
            messages.put(None)

        reader = Thread(target=read, daemon=True)
        reader.start()
        trackers: list[psutil.Process] = []
        try:
            observed = messages.get(timeout=boundary_timeout_seconds)
            if observed is None:
                # Keep the POSIX leader unreaped until its group has been stopped:
                # its reserved PID prevents an unrelated group reusing that identity.
                if os.name != "nt":
                    trackers = _kill_but_trackers(_group(child.pid))
                # stdout EOF can precede the Windows venv launcher's exit by a few
                # milliseconds. Reap the owned handle before trying to kill its PID.
                with suppress(subprocess.TimeoutExpired):
                    child.wait(timeout=5)
            assert observed is not None, (
                f"child exited before boundary: {child.poll()} {''.join(child_output)}"
            )
            descendants, limitation = _process_tree_ids(child.pid)
            assert observed["pid"] in descendants and (
                limitation is None or (os.name != "nt" and observed["pid"] == child.pid)
            )
            yield observed
        finally:
            # Its workers, to wait for once the tree is ended: one still exiting holds the log.
            family: list[psutil.Process] = []
            with suppress(psutil.NoSuchProcess):
                family = psutil.Process(child.pid).children(recursive=True)
            if os.name == "nt":
                if child.poll() is None:
                    _terminate_windows_owned_tree(child)
            elif child.returncode is None:  # the unreaped leader still reserves its group ID
                trackers += _kill_but_trackers(_group(child.pid))
            child.wait(timeout=30)
            _trackers_done(trackers)
            reader.join(timeout=5)
            assert not reader.is_alive()
            assert child.stdout is not None
            child.stdout.close()
            psutil.wait_procs(family, timeout=30)
            released(Path(env[history.DATA_ROOT_ENV]))
            if apart:
                with_its_tasks(workspace)
            leaked = _leaked(named)  # unlinked here either way: the machine is left as found
    assert not leaked, f"process_death.semaphores_leaked: {leaked} outlived the killed child"


__all__ = ["child_import_paths", "crash", "forced_process"]
