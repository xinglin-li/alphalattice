"""The runner's recovery names what refused its verified prefix."""

import pytest

from alphalattice.capabilities.domain_contracts.domain.errors import AlphaLatticeError
from alphalattice.control.task_control.runner import recovery_prefix_refusal

TEST_SOURCE = "src/alphalattice/control/task_control/runner.py"


@pytest.mark.proves("task_control.recovery_names_its_verifiers_refusal")
@pytest.mark.parametrize(
    ("refusal", "named"),
    [
        pytest.param(
            ValueError("alternative_evidence.acquisition_deadline_exceeded"),
            "u01_admit_evidence_request:alternative_evidence.acquisition_deadline_exceeded",
            id="an-owner-code",
        ),
        pytest.param(
            ValueError("an_owner.evidence_moved: the file is gone"),
            "u01_admit_evidence_request:an_owner.evidence_moved",
            id="an-owner-code-with-words",
        ),
        pytest.param(
            AlphaLatticeError(
                "The request's window closed before it was read.",
                category="FAILED_PRECONDITION",
                code="alternative_evidence.acquisition_deadline_exceeded",
            ),
            "u01_admit_evidence_request:alternative_evidence.acquisition_deadline_exceeded",
            id="a-typed-code-with-a-prose-message",
        ),
        pytest.param(
            KeyError("a row the owner does not name"),
            "u01_admit_evidence_request:KeyError",
            id="an-untyped-raise",
        ),
    ],
)
def test_a_refused_verified_stage_names_the_verifiers_refusal(
    refusal: Exception, named: str
) -> None:
    """regression: a refused verified stage's recovery names the verifier's refusal."""
    assert recovery_prefix_refusal("u01_admit_evidence_request", refusal) == named
