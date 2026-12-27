import json
import multiprocessing
import os
import sys
import threading
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

import psutil
import pytest

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.capabilities.domain_contracts.runtime_resources import runtime_json
from alphalattice.capabilities.domain_contracts.waits import wait_until
from alphalattice.kernel.execution import child_process, process_execution
from alphalattice.kernel.telemetry import (
    lifetime_peak_bytes,
    meter,
    private_bytes,
    tree_reading,
)

TEST_SOURCE = "src/alphalattice/kernel/telemetry/meter.py"

_NEVER_A_PID = 2**31 - 1
"""No live process holds it: a Windows id is a multiple of four, and POSIX ids stay far below."""


_BLOCK = """
import json
from alphalattice.control.observation_runtime.telemetry.process_metrics import (
    ProcessResourceMonitor,
)
from alphalattice.kernel.telemetry import private_bytes
sampled = ProcessResourceMonitor(sample_interval_seconds=0.01)  # the one sampling meter
before = private_bytes()
sampled.start()
ballast = b"\\x01" * (64 << 20)  # written, so every platform charges its pages
print(json.dumps([before, sampled.finish().peak_rss_bytes]))
"""


@pytest.mark.proves("telemetry.memory_is_read_as_one_private_quantity")
def test_the_meter_reads_private_bytes_on_every_platform() -> None:
    """This process reads a positive count, a process gone reads None, the lifetime peak covers
    the last reading where its platform keeps one, and a block's peak sees what it wrote."""
    held = private_bytes()
    assert held is not None and held > 0
    assert private_bytes(_NEVER_A_PID) is None
    assert meter.memory_sample(_NEVER_A_PID) is None
    sample = meter.memory_sample(os.getpid())
    assert sample is not None and sample[0] > 0 and sample[1] > 0
    lifetime = lifetime_peak_bytes()
    if sys.platform.startswith("linux"):
        assert lifetime is None  # Linux keeps no private peak
    else:
        assert lifetime is not None and lifetime >= held
    # In a process of its own: here, pages another test freed would hide what the block wrote.
    read = spawn.run(
        [sys.executable, "-c", _BLOCK], capture_output=True, text=True, check=True, timeout=60
    )
    before, peak = json.loads(read.stdout)
    assert peak >= before + (32 << 20)


@pytest.mark.proves("telemetry.memory_is_read_as_one_private_quantity")
def test_a_child_that_ended_before_a_reading_is_unmeasured_and_never_zero() -> None:
    memory = child_process.TreeMemory("test", 100, "observe")
    memory.source = "tree_watcher_sample"
    for seen, said in ((0, (None, "unmeasured")), (7, (7, "tree_watcher_sample"))):
        memory.observe(seen)
        ran = child_process.TreeRun(["child"], 0, b"", b"", memory)
        assert (ran.peak_bytes, ran.peak_source) == said
    alone = child_process.TreeRun(["child"], 0, b"", b"", None)
    assert (alone.peak_bytes, alone.peak_source) == (None, None)


_ROLLUP = b"Rss: 900 kB\nPrivate_Clean: 3 kB\nPrivate_Dirty: 4 kB\nPrivate_Hugetlb: 0 kB\n"


def _refused(error: OSError):
    def read(_path: Path) -> bytes:
        raise error

    return read


_LINUX_MEMBERS = {
    # state: (its smaps_rollup read, private bytes)
    "live": (lambda _path: _ROLLUP, 7 * 1024),
    "mid-exit, the read refused": (_refused(ProcessLookupError(3, "No such process")), 0),
    "mid-exit, no Private line": (lambda _path: b"", 0),
    "ended": (_refused(FileNotFoundError(2, "No such file")), None),
    "live, not readable by this process": (_refused(PermissionError(13, "Permission")), None),
}


@pytest.mark.proves("telemetry.memory_is_read_as_one_private_quantity")
@pytest.mark.parametrize("state", list(_LINUX_MEMBERS), ids=list(_LINUX_MEMBERS))
def test_a_linux_member_reads_by_its_state(state: str, monkeypatch) -> None:
    """A Linux member mid-exit, its address space released before it is a zombie, holds no
    private bytes; only an ended or unreadable member reads None, which the tree watch refuses
    while that member still runs."""
    read, expected = _LINUX_MEMBERS[state]
    reads: list[Path] = []
    with monkeypatch.context() as patched:
        patched.setattr(Path, "read_bytes", read)
        held = meter._linux_private(4242)
        patched.setattr(Path, "read_bytes", lambda path: reads.append(path) or read(path))
        patched.setattr(meter.sys, "platform", "linux")
        sample = meter.memory_sample(4242)  # private and resident lines of the one read
    assert len(reads) == 1  # one sample, never two moments
    assert held == expected
    assert sample == (
        (7 * 1024, 900 * 1024)
        if state == "live"
        else (0, 0)
        if state.endswith("no Private line")
        else None
    )


_KINDS = runtime_json("config/registries/process-budgets.json")["kinds"]
_LAUNCH = {
    "host": "current_tree",
    "attached_retrieval_host_child": "attached",
    "kept_worker": "pool",
    "causal_derivation_worker": "pool",
    "log_reader": "piped",
}
"""How each registered kind's owner starts its process; every other kind runs as a child."""
_POOLS = {"kept_worker": "task-child", "causal_derivation_worker": "causal-derivation"}
_WAIT = (
    "import os, sys, time\n"
    "open(sys.argv[1] + '.up', 'w').close()\n"
    "while not os.path.exists(sys.argv[1]):\n"
    "    time.sleep(0.05)\n"
)
_HOST = """
import json, os, subprocess, sys
import psutil
from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.kernel.telemetry import meter, tree_reading
stay = "import os, sys; print(os.getpid(), flush=True); sys.stdin.read()"
leave = "import subprocess, sys; subprocess.Popen([sys.executable, '-c', sys.argv[1]], "
leave += "stdin=sys.stdin, stdout=sys.stdout, creationflags=subprocess.CREATE_NO_WINDOW)"
with spawn.current_tree('host'):
    own, member, older = spawn.host_tree_memory().parents, None, None
    if own is not None:  # a member of the Windows Job whose parent has ended
        parent = subprocess.Popen(
            [sys.executable, '-c', leave, stay],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        member = int(parent.stdout.readline())
        parent.wait(30)
    read = tree_reading(psutil, own and own())
    if own is not None:  # one whose parent's pid names a later process; each start read once
        listed = {os.getpid(): 0, member: 0, os.getppid(): member}
        starts, read_start = [], meter.process_start
        meter.process_start = lambda pid: starts.append(pid) or read_start(pid)
        counted = {x['pid'] for x in tree_reading(psutil, listed)['unlabelled']}
        older = counted == {member, os.getppid()} and sorted(starts) == sorted(listed)
        parent.stdin.close()  # the member's input ends, and it with it
others = [x['pid'] for x in read['unlabelled']]
print(json.dumps([read['kinds'], read['unread'], others, member, older]))
"""


def _read(kind: str) -> dict:
    return wait_until(
        lambda _left: (reading := tree_reading(psutil))["kinds"].get(kind) and reading,
        timeout=60,
        what=f"a {kind} process in the tree reading",
    )


@pytest.mark.proves("telemetry.tree_is_read_by_registered_kind")
@pytest.mark.parametrize("kind", [*sorted(_KINDS), None], ids=[*sorted(_KINDS), "no-kind"])
def test_each_registered_kind_is_read_under_its_kind(
    kind: str | None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each kind in process-budgets.json, started the way its owner starts it, is read under its
    kind, never as an unlabelled process, and a run hands back its tree's peak and that peak's
    source; a child started with no kind is named by pid and has no tree peak."""
    environment = {**os.environ, "ALPHALATTICE_PROCESS_MEMORY_MODE": "observe"}
    launch = _LAUNCH.get(kind or "", "run")
    if launch == "current_tree":  # the Host labels itself as it takes its tree
        out = spawn.run(
            [sys.executable, "-c", _HOST], env=environment, capture_output=True, timeout=60
        )
        kinds, unread, others, member, older = json.loads(out.stdout.decode().splitlines()[-1])
        assert kinds["host"] > 0 and unread == [], out.stderr
        if sys.platform == "win32":  # only the Job lists its members
            assert member in others and older, out.stderr
        return
    if launch == "piped":
        reader = child_process.start_piped([sys.executable, "-c", "import sys; sys.stdin.read()"])
        try:
            reading = _read(kind)
        finally:
            reader.communicate(timeout=60)
        assert reader.pid not in {row["pid"] for row in reading["unlabelled"]}
        return
    if launch == "pool":  # the pool its owner registers, under the name the product gives it
        workers = process_execution()._register_pool(
            ProcessPoolExecutor(1, mp_context=multiprocessing.get_context("spawn")),
            name=_POOLS[kind],
            host_lifetime=True,
            opener=sys._getframe(),
        )
        try:
            workers.submit(time.sleep, 0).result(timeout=60)
            _read(kind)
        finally:
            workers.shutdown()
        return
    gate, sampled = tmp_path / "gate", threading.Event()
    waiter = [sys.executable, "-c", _WAIT, str(gate)]
    if launch == "attached":
        monkeypatch.setattr(sys, "stdin", open(os.devnull))  # noqa: SIM115 -- the child's stdin
        call = lambda: spawn.attached(
            waiter, env=environment, job_factory=child_process.ChildJob, process_kind=kind
        )
    else:
        observe = child_process.TreeMemory.observe

        def read(memory: child_process.TreeMemory, amount: int, **event: bool) -> bool:
            if amount:
                sampled.set()
            return observe(memory, amount, **event)

        monkeypatch.setattr(child_process.TreeMemory, "observe", read)
        lease = 1 << 30 if _KINDS.get(kind or "", {}).get("tree_memory_bytes") == "lease" else None
        call = lambda: spawn.run(waiter, env=environment, process_kind=kind, leased_memory=lease)
    with ThreadPoolExecutor(1) as runner:
        done = runner.submit(call)
        try:
            if kind is not None:  # its own processes (a venv launcher and its interpreter) only

                def own(_left: float) -> tuple[set[int], dict] | None:
                    if not Path(f"{gate}.up").exists():
                        return None
                    ours = {
                        c.pid
                        for c in psutil.Process().children(recursive=True)
                        if str(gate) in " ".join(c.cmdline())
                    }
                    reading = tree_reading(psutil)
                    return (ours, reading) if reading["kinds"].get(kind) else None

                ours, reading = wait_until(own, timeout=60, what=f"the {kind} process, read")
                assert ours and not ours & {row["pid"] for row in reading["unlabelled"]}
                if launch != "attached" and sys.platform != "win32":
                    assert sampled.wait(60)  # a sample a second; Windows' Job keeps the peak
            else:
                child = wait_until(
                    lambda _left: next(
                        (
                            c
                            for c in psutil.Process().children(recursive=True)
                            if str(gate) in " ".join(c.cmdline())
                        ),
                        None,
                    ),
                    timeout=60,
                    what="the child with no kind",
                )
                rows = {row["pid"]: row for row in tree_reading(psutil)["unlabelled"]}
                assert rows[child.pid]["name"] == child.name()
                assert rows[child.pid]["private_bytes"] > 0
        finally:
            gate.touch()
            done.result(timeout=60)
    if launch != "attached":  # a run hands back its tree's peak and which reading that peak is
        ran, sources = done.result(), {"win32": {"windows_job_peak"}}
        if kind is None:
            assert (ran.peak_bytes, ran.peak_source) == (None, None)
        else:
            assert ran.peak_bytes > 0
            assert ran.peak_source in sources.get(
                sys.platform, {"cgroup_anon_sample", "tree_watcher_sample"}
            )
