"""Every registered first call gets its own new project."""

import argparse
import asyncio
from pathlib import Path

import pytest

from tests.e2e.local_application.first_call_replay import catalogue, replay

TEST_SOURCE = "src/alphalattice/interface/local_application/tool_lines.py"
PASSED_OR_RECOVERED_FLOOR = 251
CALLS_AT_FLOOR = 499


@pytest.mark.proves("local_application.first_calls_keep_their_answer_rate")
def test_first_calls_keep_their_answer_rate(tmp_path: Path) -> None:
    args = argparse.Namespace(only=None, out=tmp_path, jobs=4, shard=0, shards=1)
    counts = asyncio.run(replay(args))
    total = len(catalogue())
    assert sum(counts.values()) == total
    assert counts["unmeasured"] == 0, tmp_path / "first-call-results.jsonl"
    answered = counts["passed"] + counts["refused with a passing call"]
    assert answered * CALLS_AT_FLOOR >= PASSED_OR_RECOVERED_FLOOR * total, (
        counts,
        tmp_path / "first-call-results.jsonl",
    )
