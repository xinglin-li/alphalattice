import errno
from pathlib import Path

import pytest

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
