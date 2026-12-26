import errno
from pathlib import Path
from types import SimpleNamespace

import pytest

from alphalattice.kernel.execution import linux_scope
from alphalattice.kernel.execution.linux_scope import LinuxScope
from alphalattice.kernel.execution.spawn import TreeMemory

TEST_SOURCE = "src/alphalattice/kernel/execution/linux_scope.py"


@pytest.mark.proves("execution.a_removed_cgroup_reads_as_stopped")
@pytest.mark.parametrize(
    ("anon", "file", "oom", "oom_kill", "removed", "expected"),
    [
        (40, 90, 0, 0, False, (40, False)),
        (110, 0, 1, 0, False, (110, True)),
        (40, 0, 0, 1, False, (40, True)),
        (70, 0, 0, 0, True, (70, False)),
    ],
    ids=("reclaimable-file-cache", "anonymous-limit", "oom-kill", "removed-peak"),
)
def test_cgroup_meter_reads_private_peak_and_real_limit_events(
    anon, file, oom, oom_kill, removed, expected, tmp_path, monkeypatch
):
    """The meter preserves observed private usage and only recognizes actual OOM events."""
    events = tmp_path / "memory.events"
    stat = tmp_path / "memory.stat"
    old_peak = tmp_path / "memory.peak"
    events.write_text(f"low 0\nmax {int(bool(file or oom))}\noom {oom}\noom_kill {oom_kill}\n")
    old_peak.write_text(str(anon + file))
    stat.write_text(f"file {file}\nanon {anon}\n")
    scope = LinuxScope(tmp_path)
    try:
        sample = scope.sample()
        if removed:
            assert sample == expected

            def gone(_offset):
                raise OSError(errno.ENODEV, "the cgroup was removed")

            monkeypatch.setattr(scope.events, "seek", gone)
            sample = scope.sample()
    finally:
        scope.close()
    assert sample == expected, f"sample {sample}, expected {expected}"
    memory = TreeMemory("test", 100, "enforce")
    assert memory.observe(sample[0], limit_event=sample[1]) is expected[1]


@pytest.mark.proves("execution.a_removed_cgroups_manager_says_how_it_ended")
@pytest.mark.parametrize("for_memory", [True, False], ids=("for-its-memory", "otherwise"))
def test_a_removed_cgroups_manager_is_asked_once_how_it_ended(for_memory, tmp_path, monkeypatch):
    """A cgroup removed before its count was read says nothing of its end: its manager does."""
    (tmp_path / "memory.events").write_text("oom 0\noom_kill 0\n")
    (tmp_path / "memory.stat").write_text("anon 70\n")
    asked = []

    def manager():
        asked.append(True)
        return for_memory

    def gone(_offset):
        raise OSError(errno.ENODEV, "the cgroup was removed")

    scope = LinuxScope(tmp_path, ended_for_memory=manager)
    try:
        assert scope.sample() == (70, False) and not asked  # its own count is there to read
        monkeypatch.setattr(scope.events, "seek", gone)
        assert [scope.sample(), scope.sample()] == [(70, for_memory)] * 2
    finally:
        scope.close()
    assert len(asked) == 1


@pytest.mark.proves("execution.a_removed_cgroup_reads_as_stopped")
@pytest.mark.parametrize(
    ("code", "ended"),
    [(errno.ENODEV, True), (errno.ENOENT, True), (errno.EACCES, False)],
    ids=("removed-after-kill", "gone-before-read", "unreadable"),
)
def test_a_cgroup_its_manager_removed_after_the_kill_reads_as_stopped(
    code, ended, tmp_path, monkeypatch
):
    """A killed cgroup whose emptied scope its manager removed (ENODEV, or the file gone) has ended;
    any other refusal to read it is raised, never read as stopped."""
    (tmp_path / "cgroup.kill").write_bytes(b"0")
    opened = Path.open

    def removed(path, *args, **kwargs):
        if path.name == "cgroup.events":
            raise OSError(code, "the cgroup's events file")
        return opened(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", removed)
    scope = LinuxScope(tmp_path, subgroup=True)
    if ended:
        scope.stop()
    else:
        with pytest.raises(PermissionError):
            scope.stop()
    assert (tmp_path / "cgroup.kill").read_bytes() == b"1"


class Unwoken:
    """A kernel's clock, poll and events file for one cgroup whose end wakes nobody."""

    def __init__(self, ends, removed):
        self.now, self.ends, self.removed = 0.0, ends, removed

    def poll(self, milliseconds=0):
        self.now += milliseconds / 1000
        return self

    register = seek = __exit__ = lambda *_: None
    __enter__ = lambda self: self

    def read(self):
        if self.removed and self.now >= self.ends:
            raise OSError(errno.ENODEV, "the cgroup was removed")
        return b"populated 0\n" if self.now >= self.ends else b"populated 1\n"


@pytest.mark.proves("execution.a_removed_cgroup_reads_as_stopped")
@pytest.mark.parametrize(
    ("ends", "removed", "seen"),
    [(0.002, True, 0.1), (5.0, False, 5.0), (9.0, False, None)],
    ids=("removed-with-nobody-told", "emptied-at-the-deadline", "still-held"),
)
def test_a_stop_reads_again_what_no_wake_told_it(ends, removed, seen, tmp_path, monkeypatch):
    """A removal wakes nobody, and drops a word the kernel still held back: a stop that hears
    nothing sees the tree's end all the same. One that never ends is refused, once the whole bound
    has passed, by who is left."""
    kernel = Unwoken(ends, removed)
    monkeypatch.setattr(linux_scope, "time", SimpleNamespace(monotonic=lambda: kernel.now))
    monkeypatch.setattr(linux_scope, "select", SimpleNamespace(poll=kernel.poll, POLLPRI=2))
    monkeypatch.setattr(Path, "open", lambda *_, **__: kernel)
    monkeypatch.setattr(Path, "write_bytes", lambda *_: 1)
    scope = LinuxScope(tmp_path, subgroup=True)
    scope.processes = lambda: [(4242, "python3")]
    if seen is None:
        with pytest.raises(RuntimeError, match=r"tree_not_stopped: .*populated: 4242 python3"):
            scope.stop()
    else:
        scope.stop()
    assert kernel.now == pytest.approx(seen or 5.0, abs=0.01)
