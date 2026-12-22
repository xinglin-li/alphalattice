"""An answer whose next move is its Task's wait offers that wait."""

from __future__ import annotations

import argparse
from typing import Any
from uuid import NAMESPACE_URL, uuid5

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


@pytest.mark.proves("local_application.a_compact_answers_short_references_can_be_sent_back")
def test_a_compact_answer_shows_references_short_and_they_can_be_sent_so() -> None:
    """A compact answer shows references short and they can be sent so."""
    task = str(uuid5(NAMESPACE_URL, "a shown task"))
    note = f"run --task-id {task}; runtime/{task}/a.json, {task}.json"
    bundle = f"D:/ws/bundles/cro-{task}-r1"
    whole = {
        "note": note,
        "answer_file": f"{bundle}/answer.json",
        "submit_arguments": ["bundle", "submit", "--dir", bundle],
        "submit_command": f"alphalattice bundle submit --dir {bundle}",
    }
    shown = client.short_references(
        {"data": {"task_id": task, "task_ids": [task], **whole}, "url": f"/?t={task}"}
    )
    assert shown == {
        "data": {"task_id": task[:12], "task_ids": [task[:12]], **whole},
        "url": f"/?t={task}",
    }


@pytest.mark.proves("local_application.a_tight_first_use_answer_keeps_its_next_command")
def test_a_tight_answer_keeps_its_questions_and_its_next_command() -> None:
    """What the envelope holds beside them is left out first, however early it stands."""
    asks = [{"relay": [["set"]], "prompt": "p" * 3_000}]
    head = {"status": None, "next_action": "RUN_THE_BOOK", "detail": "d" * 500}
    answer = {**head, "context": "c" * 200, "next_command": "first-use prepare " + "n" * 300}
    room = client._first_use_room(answer, asks, 4_400)
    assert answer["next_command"].startswith("first-use prepare ") and "context" not in answer
    shown = client.compact_display({"first_use": {"ask_now": asks}}, budget=room)
    assert shown["data"]["first_use"]["ask_now"] == asks
