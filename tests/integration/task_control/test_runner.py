"""A Task phase the runner spans, in the span scope it really runs in.

Its span ledger reads the process's own CPU and I/O counters (/proc on Linux), which a unit test
may not read.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest

TEST_SOURCE = "src/alphalattice/control/task_control/runner.py"


@pytest.mark.proves("task_control.a_task_phase_proves_inside_its_runs_proofs")
def test_a_task_phase_proves_inside_its_runs_proofs(tmp_path: Path, monkeypatch) -> None:
    """Each Task phase the runner spans opens the center's scope on the run it was given, so its
    published bodies' proofs and observations are the run's; with none it keeps its own."""
    from alphalattice.control.task_control import runner
    from alphalattice.control.workspace_runtime import verified_facts as facts

    # The phase runs in its real span scope, whose ledger reads the process's own counters (/proc
    # on Linux); the stage-spans record is another holder's.
    monkeypatch.setattr(runner, "record_stage_spans", lambda *a, **k: None)
    run = facts.VerifiedRun()
    phase = (tmp_path / "runtime.json", lambda: datetime(2026, 12, 9, tzinfo=UTC))

    def held() -> tuple[object, object]:
        return facts._FILE_OBSERVATIONS.get(), facts._PUBLISHED_BODIES.get()

    try:
        first = runner._spanned(phase, uuid4(), uuid4(), "stage", "execute", held, run=run)
        second = runner._spanned(phase, uuid4(), uuid4(), "stage", "verify", held, run=run)
        alone = runner._spanned(phase, uuid4(), uuid4(), "stage", "verify", held)
    finally:
        run.close()
    assert all(
        a is b for a, b in zip(first + second, (run.observations, run.published) * 2, strict=True)
    )
    assert alone[0] is not run.observations and alone[1] is not run.published
