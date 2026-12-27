"""What makes the review of one day the same question as the next day's."""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from alphalattice.oversight.chief_risk_officer.decision.portfolio_review import (
    PortfolioReviewAssessmentSubmission,
    PortfolioReviewMaterialIssue,
    review_basis,
    translate_submission,
)

TEST_SOURCE = "src/alphalattice/oversight/chief_risk_officer/decision/portfolio_review.py"
READ = datetime(2026, 8, 12, 16, 0, tzinfo=UTC)


def _dossier(*parts: int, band: str = "CRITICAL") -> SimpleNamespace:
    """A day whose findings were read one a part, listed in the order of `parts`."""
    return SimpleNamespace(
        evidence_children=tuple(
            SimpleNamespace(
                analysis_publication_hash=f"blake3:{part:064x}",
                read_as_of=READ,
                evidence_as_of=READ,
            )
            for part in sorted(parts)
        ),
        findings=tuple(
            SimpleNamespace(
                finding_handle=f"FIND-P{part:064X}"[:14] + "-001", affected_entities=(f"E{part}",)
            )
            for part in parts
        ),
        issuers=tuple(
            SimpleNamespace(entity_id=f"E{part}", exposure_band=band, review_state="READ")
            for part in sorted(parts)
        ),
        open_issues=(),
    )


FIVE = tuple(part << 224 for part in (7, 10, 13, 1, 2))


@pytest.mark.proves("chief_risk_officer.a_carried_day_is_the_same_question_in_any_order")
def test_the_same_findings_in_another_order_are_one_question_and_carry_its_answer():
    """A day carried lists its five findings sorted and the day that read them does not: one
    basis, and each finding its review cites is found by what it is."""
    first, carried = _dossier(*FIVE), _dossier(*sorted(FIVE))
    handles = [value.finding_handle for value in first.findings]
    assert handles != [value.finding_handle for value in carried.findings]

    def basis(day):
        return review_basis(day, decision_policy_hash="blake3:policy")

    assert basis(first) == basis(carried)
    others = (_dossier(*FIVE[:4]), _dossier(*FIVE[:4], 3 << 224), _dossier(*FIVE, band="LOW"))
    assert basis(first) not in {basis(other) for other in others}
    said = PortfolioReviewAssessmentSubmission(
        material_issues=(
            PortfolioReviewMaterialIssue(
                issue_handle="ISSUE-1",
                cited_finding_handles=(handles[0], handles[3]),
                affected_entities=("E1",),
                relevance="DIRECT",
                position_impact_direction="ADVERSE",
                causal_channel="A contract ends.",
                severity_if_true="MODERATE",
                evidence_interpretation="SUPPORTED",
            ),
        ),
        overall_rationale="It stands.",
        unresolved_questions=(),
        requires_human_review=False,
        limitations_acknowledged=True,
    )
    moved = translate_submission(said, source=first, target=carried)
    assert moved is not None
    assert moved.material_issues[0].cited_finding_handles == (handles[0], handles[3])
