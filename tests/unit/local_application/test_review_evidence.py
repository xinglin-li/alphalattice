"""The review route packs whole bundles into the fewest packs, one fresh Analyst a pack."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from alphalattice.interface.local_application import cli_invocation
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
@pytest.mark.parametrize(
    ("count", "session_var", "prefix"),
    [
        pytest.param(0, "CODEX_THREAD_ID", "spawn_agent(", id="no-bundles"),
        pytest.param(2, "CODEX_THREAD_ID", "spawn_agent(", id="codex"),
        pytest.param(7, "CLAUDE_CODE_SESSION_ID", "Agent(", id="claude-code"),
    ],
)
def test_analyst_dispatch_reads_one_whole_bundle_per_fresh_context(
    count: int, session_var: str, prefix: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only nonempty dispatches start fresh Analysts, with each completion freeing a place."""
    chain = SimpleNamespace(send=lambda *_: {"status": "OK", "analyst_reads": "SUBAGENTS"})
    bundles = [{"files": [{"bytes": 100}]} for _ in range(count)]
    monkeypatch.setattr(cli_invocation, "environment", lambda: {session_var: "review-session"})

    action = analyst_bundle_actions(chain, bundles, Path("review"))

    assert action["next_action"] == ("DISPATCH_ANALYSTS" if count else "READ_EVIDENCE")
    if count:
        detail = action["detail"]
        assert "one fresh Analyst" in detail and "per pack" in detail
        assert "at most 3" in detail and "as one finishes" in detail
        assert "analyst_packs" in detail and "one after another, each whole" in detail
        assert "each bundle's answer" in detail and "by its route" in detail
        assert action["next_command"].startswith(prefix)
        assert "Claude Code" not in detail and "spawn_agent" not in detail
        assert "progress line" in detail and "starts the next Analyst" in detail
        assert "all are in" in detail and "one line" in detail
    else:
        assert "next_command" not in action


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


RUN_165221_BRIEF_TOKENS = (
    26_703,
    38_534,
    37_719,
    46_660,
    35_563,
    17_917,
    37_059,
    35_335,
    38_311,
    26_407,
    27_863,
)
"""The 12-16 Luna first use's 11 Analyst briefs (run 165221, its road's checkpoint order), each
folder's files counted: its packing read 11 briefs as 5 packs in two rounds under three readers."""


FITS_PAST_FIRST_FIT = (124_000, 68_000, 44_000, 36_000, 28_000, 28_000, 28_000, 24_000)
"""Eight briefs' reading with their answers' room: first fit packs them in four, though three
packs within the room hold them."""


def _waited(tokens: tuple[int, ...], packs: tuple[tuple[int, ...], ...]) -> int:
    """The last pack's end in tokens read, three Analysts at once, each next pack starting as the
    first one ends, in the listed order: the guide's dispatch."""
    free = [0, 0, 0]
    ends = [0]
    for pack in packs:
        start = min(free)
        free[free.index(start)] = start + sum(tokens[at] + ANALYST_ANSWER_ROOM for at in pack)
        ends.append(max(free))
    return max(ends)


@pytest.mark.proves("local_application.at_most_three_analysts")
@pytest.mark.parametrize(
    ("tokens", "packs", "rounds", "waited"),
    [
        pytest.param(RUN_165221_BRIEF_TOKENS, 5, 2, 212_652, id="forced-past-three"),
        pytest.param(R22_BRIEF_TOKENS, 5, 2, 229_824, id="r22-forced-past-three"),
        pytest.param((30_000, 20_000, 10_000, 5_000), 2, 1, 67_000, id="fits-in-one-round"),
        pytest.param(  # first fit opens a fourth pack; 124k, 44+28+28+28k and 68+36+24k fit
            tuple(k - ANALYST_ANSWER_ROOM for k in FITS_PAST_FIRST_FIT),
            3,
            1,
            128_000,
            id="fits-past-first-fit",
        ),
        pytest.param(  # three of unknown size alone, beside the same eight in their three
            (
                *(k - ANALYST_ANSWER_ROOM for k in FITS_PAST_FIRST_FIT),
                *(ANALYST_PACK_ROOM,) * 3,
            ),
            6,
            2,
            272_000,
            id="standalone-beside-shared",
        ),
        pytest.param((40_000,), 1, 1, 56_000, id="one-pack"),
        pytest.param((ANALYST_PACK_ROOM, 1), 2, 1, None, id="too-large-alone"),
        pytest.param((), 0, 0, 0, id="none"),
    ],
)
def test_analyst_packs_are_the_fewest_then_the_smallest_longest_pack(
    tokens: tuple[int, ...], packs: int, rounds: int, waited: int | None
) -> None:
    """requirement: a too-large brief takes a pack alone and the others share the fewest packs,
    then the smallest longest, the rounds being the packs over the three that read at once."""
    if ANALYST_PACK_ROOM not in tokens:  # each brief whole, within the prompt limit
        assert all(ANALYST_PROMPT_RESERVE + count < ANALYST_PROMPT_LIMIT for count in tokens)
    cut = pack_analyst_briefs(tokens)
    assert (len(cut), -(-len(cut) // 3)) == (packs, rounds)
    assert sorted(at for pack in cut for at in pack) == list(range(len(tokens)))  # each once
    for pack in cut:
        assert list(pack) == sorted(pack)  # a pack reads its briefs in the given order
        held = sum(tokens[at] + ANALYST_ANSWER_ROOM for at in pack)
        assert held <= ANALYST_PACK_ROOM or len(pack) == 1  # a too-large brief alone
    if waited is not None:  # run 165221's packs, in the order it dispatched, waited 227,057
        assert _waited(tokens, cut) == waited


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
