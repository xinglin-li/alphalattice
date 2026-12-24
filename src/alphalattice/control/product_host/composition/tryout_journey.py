"""The five-minute trial's own rules, asked by the goal owner, which keeps every write."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, cast, override

from alphalattice.interface.local_application.goals import (
    Goal,
    GoalCriterion,
    GoalDeclaration,
    GoalSubmission,
    asks_for_a_trial,
)
from alphalattice.interface.local_application.portfolio_research import TRYOUT_STEPS

from .goal_check import GoalJourney

_TRYOUT_CRITERIA = (
    GoalCriterion(
        criterion_id="evidence-scope",
        text="One Evidence unit covers the eight highest-weight holdings.",
    ),
    GoalCriterion(
        criterion_id="analyst-bundle", text="One Analyst bundle covers the trial's Evidence unit."
    ),
    GoalCriterion(
        criterion_id="committee-pass",
        text="The committee completes a single pass with the PM's verdict.",
    ),
)


def _proved(goal: Goal, criterion_id: str, body: Mapping[str, Any]) -> bool:
    """Check the criterion only against the Goal's verified closed trial floor."""
    review = body.get("tryout_review")
    if (
        body.get("goal_id") != str(goal.goal_id)
        or body.get("stage") != "CLOSED"
        or not isinstance(review, Mapping)
    ):
        return False
    if criterion_id == "evidence-scope":
        return bool(review.get("holdings") == 8 and review.get("units") == 1)
    if criterion_id == "analyst-bundle":
        return bool(review.get("analyst_bundles") == 1)
    return bool(review.get("floor_passes") == 1)


class TryoutJourney(GoalJourney):
    """The one trial of a trial workspace: its downloads delegated, its proof the closed floor."""

    steps = TRYOUT_STEPS
    criteria = _TRYOUT_CRITERIA
    # Its sentence is the person's yes to its downloads, for a day from its opening.
    revision_refusal = "tryout.goal_is_not_revised"
    session_commands = "show, attach, note, submit"

    @override
    def belongs(self) -> None:
        if not self.facts.tryout:
            raise ValueError("tryout.first_use_workspace")

    @override
    def declared(self, declaration: GoalDeclaration) -> GoalDeclaration:
        """Keep the trial's bounds in the Goal's own declaration."""
        required = {criterion.criterion_id for criterion in self.criteria}
        extra = tuple(c for c in declaration.criteria if c.criterion_id not in required)
        return cast(
            GoalDeclaration,
            GoalDeclaration.model_validate(
                declaration.model_dump() | {"criteria": (*extra, *self.criteria)}
            ),
        )

    @override
    def existing(self) -> Goal | None:
        return self.facts.store.tryout()

    @override
    def reopens(self, held: Goal) -> bool:
        if held.declaration.kind != "TRYOUT":
            return False
        if held.state != "OPEN":
            raise ValueError("goal.closed_open_a_follow_up")
        return True

    @override
    def opened(self, goal: Goal, caller: str) -> dict[str, Any]:
        """Its agent reads the delegation; the person, whose steps they are, does not."""
        if caller == "HUMAN" or not self.active(goal):
            return {}
        return {"delegation": self.delegation(goal)}

    @override
    def grants(self, goal: Goal) -> bool:
        return self.facts.tryout and asks_for_a_trial(goal.declaration.objective)

    @override
    def unproved(
        self,
        goal: Goal,
        submission: GoalSubmission,
        reads: Mapping[str, tuple[Any, dict[str, Any]]],
    ) -> list[dict[str, Any]]:
        """Each trial criterion answered MET with no closed trial of this Goal in its evidence."""
        required = {criterion.criterion_id for criterion in self.criteria}
        return [
            {"code": "tryout.committee_report_required", "criterion_id": answer.criterion_id}
            for answer in submission.criteria
            if answer.criterion_id in required
            and answer.answer == "MET"
            and not any(
                _proved(goal, answer.criterion_id, reads[ref][1])
                for ref in answer.evidence
                if ref in reads
            )
        ]


JOURNEY = TryoutJourney
