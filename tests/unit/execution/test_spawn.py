import json
import os
import pickle
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from alphalattice.kernel.execution import spawn
from alphalattice.kernel.execution.linux_scope import LinuxScope
from alphalattice.kernel.execution.spawn import TreeMemory, TreeMemoryLimit, tree_members

TEST_SOURCE = "src/alphalattice/kernel/execution/spawn.py"


@pytest.mark.proves("execution.an_ended_host_says_why_before_it_goes")
@pytest.mark.parametrize(
    ("mode", "measured", "recorded", "receipt_exhausted"),
    [
        ("enforce", 150, True, False),
        ("observe", 150, False, False),
        ("enforce", 100, False, False),
        ("enforce", 150, False, True),
    ],
    ids=("enforced-breach", "observed-breach", "at-the-budget", "receipt-out-of-memory"),
)
def test_an_enforced_breach_records_why_the_tree_ends(
    mode, measured, recorded, receipt_exhausted, tmp_path, monkeypatch
):
    """Only a breach that ends the tree writes the record its owner named, with the budget, the
    peak and the owner's fields, before the tree's end: a tree that holds its own process (the
    Host's) can answer nothing afterwards."""
    ended = tmp_path / "host.ended"
    memory = TreeMemory("host", 100, mode)
    memory.ended = (ended, {"pid": "4242"})
    if receipt_exhausted:

        def write_without_memory(*_args, **_kwargs):
            raise MemoryError

        with monkeypatch.context() as patches:
            patches.setattr(Path, "write_text", write_without_memory)
            assert memory.observe(measured)
        with pytest.raises(TreeMemoryLimit, match=r"spawn\.tree_memory_limit"):
            memory.check()
    else:
        assert memory.observe(measured) is recorded
    if not recorded:
        assert not ended.exists()
        return
    assert json.loads(ended.read_bytes()) == {
        "failure_code": "spawn.tree_memory_limit",
        "kind": "host",
        "budget_bytes": 100,
        "peak_bytes": 150,
        "members_absent": "no member reader bound",  # this tree's owner bound none
        "pid": "4242",
    }
    assert [path.name for path in tmp_path.iterdir()] == ["host.ended"]  # whole, nothing partial


@pytest.mark.proves("execution.an_ended_host_says_why_before_it_goes")
def test_a_breach_names_each_members_commit_and_resident_bytes(tmp_path, caplog, monkeypatch):
    """A breach records each member's commit and resident bytes, or why there are none."""
    ended = tmp_path / "host.ended"
    memory = TreeMemory("host", 100, "enforce")
    memory.ended = (ended, {"pid": "4242"})
    held = [
        {"pid": 1, "name": "python.exe", "commit_bytes": 120, "resident_bytes": 40},
        {"pid": 2, "name": "python.exe", "commit_bytes": 30, "resident_bytes": 28},
    ]
    memory.members = lambda: held
    with caplog.at_level("WARNING"):
        assert memory.observe(150)
    assert json.loads(ended.read_bytes())["members"] == held
    assert any("spawn.tree_memory_members" in line for line in caplog.messages)

    unreadable = TreeMemory("host", 100, "enforce")
    unreadable.ended = (tmp_path / "other.ended", {})

    def refused():
        raise OSError("access denied")

    unreadable.members = refused
    assert unreadable.observe(150)
    record = json.loads((tmp_path / "other.ended").read_bytes())
    assert "members" not in record and record["members_absent"] == "unreadable: OSError"
    for reader, why in (
        (None, "no member reader bound"),
        (list, "the tree had ended before it was read"),
    ):
        absent = TreeMemory("host", 100, "enforce")
        absent.ended, absent.members = (tmp_path / "absent.ended", {}), reader
        assert absent.observe(150)
        assert json.loads((tmp_path / "absent.ended").read_bytes())["members_absent"] == why
    received = pickle.loads(pickle.dumps(memory))  # what the Linux observer process receives
    assert received.members is None  # it binds its serving cgroup's own members
    cgroup = tmp_path / "serving"
    (cgroup / "worker").mkdir(parents=True)
    (cgroup / "cgroup.procs").write_text("4194301\n4194302\n", encoding="ascii")
    (cgroup / "worker" / "cgroup.procs").write_text("4194303\n", encoding="ascii")
    (tmp_path / "proc" / "4194303").mkdir(parents=True)
    (tmp_path / "proc" / "4194303" / "comm").write_text("python3\n", encoding="ascii")
    assert LinuxScope(cgroup, subgroup=True).processes(tmp_path / "proc") == [
        (4194301, None),  # ended since its cgroup listed it
        (4194302, None),
        (4194303, "python3"),  # a subgroup's member
    ]

    # The next writer reads the cause and the holders in one read of that record, for its Host
    # instance only; sixteen long-named members stay within that read.
    from alphalattice.interface.local_application import thin_cli

    full = TreeMemory("host", 100, "enforce")
    full.ended = (tmp_path / "full.ended", {"instance": "a" * 16})
    rows = [
        {
            "pid": pid,
            "name": "n" * spawn.TREE_MEMBER_NAME_CHARS,
            "commit_bytes": 2**40,
            "resident_bytes": 2**40,
        }
        for pid in range(spawn.TREE_MEMBERS_RECORDED)
    ]
    full.members = lambda: [*rows, {"unread_members": 3}]
    assert full.observe(150)
    monkeypatch.setattr(thin_cli, "ended_path", lambda _workspace: tmp_path / "full.ended")
    assert thin_cli.host_end(tmp_path, instance="a" * 16) == (
        "spawn.tree_memory_limit",
        {
            "ended_kind": "host",
            "ended_budget_bytes": 100,
            "ended_peak_bytes": 150,
            "ended_members": [*rows, {"unread_members": 3}],
        },
    )
    assert thin_cli.host_end(tmp_path, instance="c" * 16) == (None, {})
    monkeypatch.setattr(thin_cli, "ended_path", lambda _workspace: tmp_path / "absent.ended")
    assert thin_cli.host_end(tmp_path)[1]["ended_members_absent"] == (
        "the tree had ended before it was read"
    )

    # The walk itself, through the telemetry owner's one sample a member: each member's
    # private bytes are its commit, largest first; a member gone meanwhile is counted, unread.

    class Gone(Exception):
        pass

    samples = {10: (50, 60), 11: (900, 200), 12: None, 13: (300, 280)}
    monkeypatch.setattr(spawn, "memory_sample", lambda pid: samples[pid])  # one sample a member

    def member(pid, private, rss, gone=False):
        return SimpleNamespace(pid=pid, name=lambda: "python.exe", children=None)

    root = member(10, 50, 60)
    children = [member(11, 900, 200), member(12, 10, 10, gone=True), member(13, 300, 280)]
    root.children = lambda recursive: children
    processes = SimpleNamespace(NoSuchProcess=Gone, Process=lambda pid: root)
    assert [
        (row["pid"], row["commit_bytes"], row["resident_bytes"])
        for row in tree_members(processes, 10)[:-1]
    ] == [
        (11, 900, 200),
        (13, 300, 280),
        (10, 50, 60),
    ]
    assert tree_members(processes, 10)[-1] == {"unread_members": 1}


@pytest.mark.proves("execution.a_stop_past_its_bound_ends_work_and_closes_by_its_deadline")
def test_a_stop_past_its_bound_ends_work_but_its_observer_and_closes_by_its_deadline():
    """The sweep of a stop past its bound ends the Host's work and leaves its own observer, and
    what the observer started, to retire by their own path; the tree it ended then holds the
    stop's deadline, which bounds every wait of the serving scope's close."""
    killed: list[int] = []

    def member(pid: int) -> SimpleNamespace:
        return SimpleNamespace(pid=pid, kill=lambda: killed.append(pid))

    work, observer, reporter = member(11), member(12), member(13)
    tree = {1: [work, observer, reporter], observer.pid: [reporter]}
    processes = SimpleNamespace(
        Process=lambda pid: SimpleNamespace(children=lambda *, recursive: tree[pid]),
        NoSuchProcess=LookupError,
        wait_procs=lambda members, *, timeout: (members, []),
    )
    memory = TreeMemory("host", None, "observe")
    memory.end_members = lambda deadline: spawn._end_children(
        processes, 1, deadline, own=observer.pid
    )
    deadline = spawn.time.monotonic() + 0.5
    spawn._HELD.append(memory)
    try:
        assert spawn.end_current_tree(deadline=deadline) == [work.pid]
    finally:
        spawn._HELD.remove(memory)
    assert killed == [work.pid]
    assert memory.close_by == deadline
    assert spawn._closing_time(6.0, memory.close_by) <= 0.5
    assert spawn._closing_time(6.0, spawn.time.monotonic() - 1.0) == 0.0
    assert spawn._closing_time(6.0, None) == 6.0


@pytest.mark.proves("execution.a_closing_watch_reads_its_tree_once_more")
def test_a_tree_gone_before_its_limit_was_told_is_read_once_more():
    """The tree ends while its watch waits, before any event: closing reads how it ended."""
    waiting = threading.Event()

    def wait(stop):
        waiting.set()
        os.read(stop, 1)

    scope = SimpleNamespace(
        events=1,
        sample=lambda: (70, waiting.is_set()),
        wait=wait,
        stop=lambda *, deadline: None,
        close=lambda: None,
    )
    memory = TreeMemory("test", 100, "enforce")
    watch = spawn._PosixMemoryWatch(17, SimpleNamespace(), memory, scope)
    assert waiting.wait(10) and not memory.breached
    watch.close()
    with pytest.raises(spawn.TreeMemoryLimit):
        memory.check()
