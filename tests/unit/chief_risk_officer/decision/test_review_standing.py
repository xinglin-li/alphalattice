"""How long a published review counts, from its two sealed times alone."""

from datetime import UTC, datetime, timedelta

import pytest

from alphalattice.oversight.chief_risk_officer.decision.review_standing import review_lapsed

TEST_SOURCE = "src/alphalattice/oversight/chief_risk_officer/decision/review_standing.py"
FRIDAY = datetime(2026, 12, 18, 22, 0, tzinfo=UTC)


@pytest.mark.proves("chief_risk_officer.a_published_review_stands_for_its_positions")
@pytest.mark.parametrize(
    ("lifetime", "lapsed"),
    [
        pytest.param(timedelta(hours=24), False, id="a-day-left"),
        pytest.param(timedelta(minutes=25), False, id="minutes-left"),
        pytest.param(timedelta(0), False, id="its-last-moment"),
        pytest.param(timedelta(seconds=-1), True, id="already-past"),
    ],
)
def test_only_evidence_past_its_lifetime_at_publication_lapses_a_review(lifetime, lapsed):
    """A review stands unless its Evidence had run out before it was published."""
    said = review_lapsed(published_at=FRIDAY, evidence_expires_at=FRIDAY + lifetime)
    assert said is lapsed
