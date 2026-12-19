"""A step fork's child runs through the process-tree owner, which reaps its whole tree."""

import sys

import psutil
import pytest

from devtools.evaluation import step_fork

TEST_SOURCE = "src/devtools/evaluation/step_fork.py"

# The fork child's shape: it names its session at init, starts a grandchild as the SDK starts
# Claude Code, and outlives its deadline. Each blocks reading a pipe nothing writes, so only the
# end of its tree stops it.
HELD = "import os; held, _ = os.pipe(); os.read(held, 1)"
CHILD = f"""
import os, pathlib, subprocess, sys
import psutil
record = pathlib.Path(sys.argv[1])
quiet = subprocess.DEVNULL  # the SDK starts Claude Code on its own pipes, not the child's
grandchild = subprocess.Popen(
    [sys.executable, "-c", "{HELD}"], stdin=quiet, stdout=quiet, stderr=quiet
)
started = psutil.Process(grandchild.pid).create_time()
record.with_suffix(".grandchild").write_text(f"{{grandchild.pid}} {{started}}")
record.with_suffix(".session").write_text("fork-session")
{HELD}
"""


def _alive(pid, started):
    try:
        return psutil.Process(pid).create_time() == started
    except psutil.NoSuchProcess:
        return False


@pytest.mark.proves("evaluation.step_fork_reaps_its_child_tree_before_cleanup")
def test_a_timed_out_fork_returns_only_after_its_whole_tree_has_exited(tmp_path):
    """Integration: a real child and its grandchild run past the deadline, which a unit cannot
    hold. The runner returns the named timeout and the fork's session only once both are gone,
    so cleanup and transcript moves start after the tree has exited."""
    record = tmp_path / "recorded-1.json"

    kept = step_fork.run_owned_child([sys.executable, "-c", CHILD, str(record)], record, 8)

    pid, started = record.with_suffix(".grandchild").read_text().split()
    assert (kept["refused"], kept["fork_session"]) == (
        "step_fork.fork_timeout: over 8 s",
        "fork-session",
    )
    assert not _alive(int(pid), float(started))
