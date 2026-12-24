"""A step fork's child runs through the process-tree owner, which reaps its whole tree."""

import sys

import psutil
import pytest

from devtools.evaluation import codex_step, step_fork
from tests._support.process_end import has_ended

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
        return psutil.Process(pid).create_time() == started and not has_ended(pid, reaped=True)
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


@pytest.mark.proves("evaluation.text_loop_runs_the_callers_fork_command")
@pytest.mark.parametrize("late", [False, True], ids=["refused", "past-its-deadline"])
def test_the_fork_command_is_the_callers_and_its_refusal_stops_the_batch(
    tmp_path, monkeypatch, late
):
    """Integration: the caller's command is a real child, run as RUN STEPS PLAN under a bound
    sized by its forks; its error's words, or its passed deadline, come back as the reason."""
    plan = tmp_path / "plan.json"
    plan.write_text('[["step-1", "recorded"]]', encoding="utf-8")
    monkeypatch.setattr(codex_step, "FORK_SECONDS", 1 if late else 30)
    child = HELD if late else "import sys; sys.exit('refused: ' + ' '.join(sys.argv[1:]))"

    command = codex_step.fork_command([sys.executable, "-c", child])
    code, said = command(tmp_path, tmp_path / "steps", plan)

    timeout = "step_fork.fork_timeout: the fork command ran over 2 s"
    assert (code, said) == (
        1,
        timeout if late else f"refused: {tmp_path} {tmp_path / 'steps'} {plan}",
    )
