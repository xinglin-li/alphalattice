"""The review route assigns one whole bundle to each fresh Analyst."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from alphalattice.interface.local_application.review_evidence import analyst_bundle_actions

TEST_SOURCE = "src/alphalattice/interface/local_application/review_evidence.py"


@pytest.mark.proves("local_application.at_most_three_analysts")
@pytest.mark.parametrize("count", [0, 2, 7])
def test_analyst_dispatch_reads_one_whole_bundle_per_fresh_context(count: int) -> None:
    """Only nonempty dispatches start fresh Analysts, with each completion freeing a place."""
    chain = SimpleNamespace(send=lambda *_: {"status": "OK", "analyst_reads": "SUBAGENTS"})
    bundles = [{"files": [{"bytes": 100}]} for _ in range(count)]

    action = analyst_bundle_actions(chain, bundles, Path("review"))

    assert action["next_action"] == ("DISPATCH_ANALYSTS" if count else "READ_EVIDENCE")
    if count:
        detail = action["detail"]
        assert "one fresh Analyst" in detail and "per bundle" in detail
        assert "at most 3" in detail and "as one finishes" in detail
        assert "analyst_bundles" in detail and "read its whole bundle" in detail
        assert "submit its answer" in detail and "by its route" in detail
        # As Claude Code runs them, in the background, each end waking the lead: its progress
        # line rides the message that starts the next, so no turn exists only to talk.
        assert "in the background" in detail and "in the foreground" not in detail
        assert "progress line" in detail and "starts the next Analyst" in detail
        assert "all are in" in detail and "one line" in detail
