"""The review route packs whole bundles into the fewest packs, one fresh Analyst a pack."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from alphalattice.interface.local_application.questions import AnalystReadLimit
from alphalattice.interface.local_application.review_evidence import analyst_bundle_actions
from alphalattice.protocols.actor_execution.bundles import (
    ANALYST_ANSWER_ROOM,
    ANALYST_PACK_ROOM,
    ANALYST_PROMPT_LIMIT,
    ANALYST_PROMPT_RESERVE,
    pack_analyst_briefs,
)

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
        assert "one fresh Analyst" in detail and "per pack" in detail
        assert "at most 3" in detail and "as one finishes" in detail
        assert "analyst_packs" in detail and "one after another, each whole" in detail
        assert "each bundle's answer" in detail and "by its route" in detail
        # As Claude Code runs them, in the background, each end waking the lead: its progress
        # line rides the message that starts the next, so no turn exists only to talk.
        assert "in the background" in detail and "in the foreground" not in detail
        assert "progress line" in detail and "starts the next Analyst" in detail
        assert "all are in" in detail and "one line" in detail


R22_BRIEF_TOKENS = (
    25_733,
    24_439,
    41_779,
    44_686,
    44_980,
    38_713,
    30_343,
    41_905,
    39_402,
    48_890,
    20_475,
)
"""The 12-11 real use r22's 11 Analyst bundles (the date's 2, the book's 9), each whole with its
excerpts inline: a split bundle's parts summed, every file counted (run-artifacts/2026-12/
2026-12-11/t1-analyst-work-pack-e7242d, r22-briefs-measurement.txt). r22 ran them as 17 briefs."""


@pytest.mark.proves("local_application.at_most_three_analysts")
def test_r22s_bundles_pack_whole_into_five_analysts() -> None:
    """Each r22 bundle fits one brief whole, and the 11 pack into 5 Analyst packs (two waves
    at three at once), each pack's briefs and answers within the Analyst's context."""
    assert all(
        ANALYST_PROMPT_RESERVE + tokens < ANALYST_PROMPT_LIMIT for tokens in R22_BRIEF_TOKENS
    )
    packs = pack_analyst_briefs(R22_BRIEF_TOKENS)
    assert len(packs) == 5
    assert sorted(at for pack in packs for at in pack) == list(range(len(R22_BRIEF_TOKENS)))
    for pack in packs:
        assert list(pack) == sorted(pack)  # a pack reads its briefs in the given order
        held = sum(R22_BRIEF_TOKENS[at] + ANALYST_ANSWER_ROOM for at in pack)
        assert held <= ANALYST_PACK_ROOM
    # The largest briefs open the first packs, so they start in the first wave.
    assert {at for pack in packs[:3] for at in pack} >= {9, 4, 3}
    # A brief too large for any pack is its own, never dropped.
    assert pack_analyst_briefs((ANALYST_PACK_ROOM, 1)) == ((0,), (1,))
    assert pack_analyst_briefs(()) == ()


@pytest.mark.proves("local_application.analyst_consent_covers_the_issued_review_bounds")
@pytest.mark.parametrize(
    ("review", "bundles", "minutes", "changes"),
    [
        pytest.param("this-review", 12, 6, (), id="same"),
        pytest.param("this-review", 8, 4, (), id="smaller"),
        pytest.param("this-review", 13, 5, ("bundle count",), id="larger-count"),
        pytest.param("this-review", 11, 7, ("estimated reading time",), id="larger-cost"),
        pytest.param("other-review", 12, 6, (), id="other-review"),
        pytest.param("other-review", 12, None, ("estimated reading time",), id="unmeasured"),
        pytest.param("other-review", 13, 7, ("bundle count", "estimated reading time"), id="both"),
    ],
)
def test_analyst_consent_covers_refinements_inside_both_issued_limits(
    review: str, bundles: int, minutes: int | None, changes: tuple[str, ...]
) -> None:
    """Within both limits the saved Analyst consent covers its review's refinement or, standing,
    another review's offer whose reading time is measured; past a limit, it is named."""
    issued = AnalystReadLimit("this-review", 12, 6)
    assert issued.exceeded_by(AnalystReadLimit(review, bundles, minutes)) == changes
