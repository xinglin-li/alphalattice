"""A review's Analyst bundles shared among at most three Analysts."""

from __future__ import annotations

import pytest

from alphalattice.interface.local_application.review_evidence import analyst_shares

TEST_SOURCE = "src/alphalattice/interface/local_application/review_evidence.py"


@pytest.mark.proves("local_application.at_most_three_analysts")
@pytest.mark.parametrize(
    ("count", "sizes"),
    [
        pytest.param(9, [3, 3, 3], id="nine-in-three-threes"),
        pytest.param(7, [3, 2, 2], id="seven-the-first-share-larger"),
        pytest.param(2, [1, 1], id="two-one-each"),
        pytest.param(0, [], id="none-no-analyst"),
    ],
)
def test_bundles_go_to_at_most_three_analysts_in_even_contiguous_shares(
    count: int, sizes: list[int]
) -> None:
    """The shares keep the bundles' order, cover each once and differ by at most one."""
    folders = [f"u{n}" for n in range(count)]
    shares = analyst_shares(folders)
    assert [len(share) for share in shares] == sizes
    assert [folder for share in shares for folder in share] == folders
