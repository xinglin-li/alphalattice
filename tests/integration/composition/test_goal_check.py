"""What a submission without evidence is offered, from a plain goal and an owner that reads."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest

from alphalattice.control.product_host.composition.goal_check import (
    NO_DELIVERY,
    NO_EVIDENCE,
    corrected,
    evidence_words,
    offered_attach,
)
from alphalattice.control.product_host.publication.goals import session_work_declaration
from alphalattice.interface.local_application.goals import (
    Goal,
    GoalDeclaration,
    GoalReferenceRequest,
    GoalSubmission,
    GoalTaskFact,
)

TEST_SOURCE = "src/alphalattice/control/product_host/composition/goal_check.py"
NOW, STUDY = datetime(2026, 12, 24, tzinfo=UTC), UUID(int=7)
TASKS = (GoalTaskFact(task_id=STUDY, kind="research_experiment", state="SUCCEEDED"),)
LACKS = [
    {"code": NO_EVIDENCE, "criterion_id": "asked"},
    {"code": NO_DELIVERY, "deliverable_id": "result"},
]


def goal() -> Goal:
    declared = {"title": "Calm names", "objective": "Do calm names lead?", "kind": "RESEARCH"}
    declared |= {"criteria": [{"criterion_id": "asked", "text": "It is answered."}]}
    return Goal.seal(
        goal_id=UUID(int=1),
        workspace_id="w",
        revision=1,
        recorded_at=NOW,
        intent_registered_at=NOW,
        submitted_by="claude",
        change_reason="Opened.",
        declaration=GoalDeclaration.model_validate(declared),
    )


@pytest.mark.proves("composition.a_research_can_be_finished_with_its_own_work")
@pytest.mark.parametrize(
    ("read", "cited", "told"),
    [
        pytest.param({"EXPERIENCE_RESEARCH", "EXPERIMENT_READBACK"}, "tries", True, id="tries"),
        pytest.param({"EXPERIMENT_READBACK"}, "study-00000007", False, id="a-finished-study"),
        pytest.param(set(), None, True, id="nothing"),
    ],
)
def test_a_research_is_offered_its_own_work_as_evidence(
    read: set[str], cited: str | None, told: bool
) -> None:
    """What it tried first; a factor study it finished where nothing it tried was measured; and
    where neither can be read, no offer and the command that judges. A no is offered the same."""

    def owner(ref: GoalReferenceRequest) -> dict[str, Any]:
        if ref.request["operation"] not in read:
            raise ValueError("refused by its owner")
        return {}

    offered = offered_attach(goal(), LACKS, TASKS, owner)

    answer = {"criterion_id": "asked", "answer": "NOT_MET", "evidence": []}
    said = {"outcome": "NOT_ACHIEVED", "summary": "None passed.", "criteria": [answer]}
    sent = corrected(goal(), GoalSubmission.model_validate(said), LACKS, offered)
    words = evidence_words(goal(), LACKS, offered)
    assert [name.partition(":")[2] for name in offered] == ([cited] if cited else [])
    assert (sent is None) is (cited is None)
    if sent is not None:
        assert sent["criteria"][0]["evidence"] == [cited]
        assert sent["deliverables"] == [{"deliverable_id": "result", "references": [cited]}]
    assert bool(words) is told
    assert words.get("next_action") == (None if cited else "JUDGE_A_FILE_FOR_THIS_RESEARCH")
    assert offered_attach(goal(), [], TASKS, owner) == {}
    # A goal the Host opened for a session's work, a reviewed day among it, is no research of
    # files: with nothing to cite it is told what is missing, and nothing of the judge.
    session = GoalDeclaration.model_validate(
        session_work_declaration("RESEARCH_UPDATE_PLAN", "codex")
    )
    opened = Goal.seal(**goal().model_dump(exclude={"goal_hash"}) | {"declaration": session})
    assert evidence_words(opened, LACKS[:1], {}) == {}
