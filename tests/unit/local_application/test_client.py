"""An answer whose next move is its Task's wait offers that wait."""

from __future__ import annotations

import argparse
from typing import Any

import pytest

from alphalattice.interface.local_application import client
from alphalattice.interface.local_application.client import offers_task_wait

TEST_SOURCE = "src/alphalattice/interface/local_application/client.py"

FOLLOWS, ANSWERS, AGENT_VERB = {"wait": True}, {"wait": False}, {}  # an agent verb has no --wait

# (operation, outcome, the answer's Task state, the command's own arguments, a member's own
# wait, offered)
CASES = {
    "a-pending-write": ("EXPERIMENT_RUN", "PENDING", {"lifecycle": "QUEUED"}, ANSWERS, 0, 1),
    "a-running-readback": (
        "RESEARCH_UPDATE_READBACK",
        "PENDING",
        {"status": "RUNNING"},
        ANSWERS,
        0,
        1,
    ),
    "an-agent-verbs-running-read": (
        "STATUS",
        "PENDING",
        {"lifecycle": "RUNNING"},
        AGENT_VERB,
        0,
        1,
    ),
    "a-task-show-while-it-runs": ("STATUS", "PENDING", {"lifecycle": "RUNNING"}, ANSWERS, 0, 1),
    "an-ended-readback": ("RESEARCH_UPDATE_READBACK", "OK", {"status": "PUBLISHED"}, ANSWERS, 0, 0),
    "a-read-naming-no-task-state": (
        "STATUS",
        "PENDING",
        {"answer_status": "WAITING"},
        ANSWERS,
        0,
        0,
    ),
    "a-read-already-waiting": ("STATUS", "PENDING", {"lifecycle": "RUNNING"}, FOLLOWS, 0, 0),
    "a-decision-owed": ("STATUS", "PENDING", {"lifecycle": "REVIEW_PENDING"}, ANSWERS, 0, 0),
    "a-members-own-wait": ("COMMITTEE_READ", "PENDING", {"status": "RUNNING"}, ANSWERS, 1, 0),
}


@pytest.mark.proves("local_application.a_read_of_a_running_task_offers_its_wait")
@pytest.mark.parametrize("case", list(CASES), ids=list(CASES))
def test_an_answer_offers_its_tasks_wait_when_that_is_its_next_move(case: str) -> None:
    """requirement: a write still pending, or a read that finds its Task still running, offers
    the Task's wait, an agent verb's included; a Task that ended or waits on a decision, a
    `--wait` already following it and a committee member's own wait do not."""
    operation, outcome, state, own, member, offered = CASES[case]
    answer: dict[str, Any] = {"task_id": "a-task", **state}

    found = offers_task_wait(
        operation, outcome, answer, argparse.Namespace(**own), member=bool(member)
    )

    assert found is bool(offered)


@pytest.mark.proves("local_application.a_published_reviews_next_action_keeps_its_words")
def test_a_published_review_carries_its_next_actions_words() -> None:
    """A dated read's next action reaches the published review with its own words."""
    evidence = {
        "state": "REVIEW_PUBLISHED",
        "next_action": "COMPLETE_THE_GOAL",
        "detail": "Complete the Session's open goal now.",
        "next_requests": {"complete": {"operation": "GOAL_SUBMIT"}},
    }
    chain = argparse.Namespace(steps=[])

    published = client._review_published(chain, None, evidence, [])

    assert (published["next_action"], published["detail"]) == (
        "COMPLETE_THE_GOAL",
        "Complete the Session's open goal now.",
    )
