"""An answer whose next move is its Task's wait offers that wait."""

from __future__ import annotations

import argparse
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from uuid import NAMESPACE_URL, uuid5

import pytest

from alphalattice.interface.local_application import cli_contract, client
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


@pytest.mark.proves("local_application.a_first_use_waits_for_its_own_study")
@pytest.mark.parametrize(
    ("started", "submitted_by", "ended", "outcome", "asked"),
    [
        pytest.param(["t-own"], None, "SUCCEEDED", "OK", 2, id="this-call"),
        pytest.param([], "session-1", "SUCCEEDED", "OK", 2, id="this-session"),
        pytest.param([], "session-2", "SUCCEEDED", "REFUSED", 1, id="another-session"),
        pytest.param(["t-own"], None, "BLOCKED", "REFUSED", 1, id="its-study-stopped"),
    ],
)
def test_a_build_held_back_by_its_own_study_waits_for_it_then_asks_again(
    tmp_path: Path, monkeypatch, started, submitted_by, ended, outcome, asked
) -> None:
    """A study another session started is refused as before, and one that stops is the stop."""
    for name in ("CODEX_THREAD_ID", "CLAUDE_CODE_SESSION_ID"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "session-1")
    sent: list[str] = []
    task = {"task_id": "t-own", "task_kind": "research_experiment"}

    def request(document: dict[str, Any], timeout: float | None = None) -> dict[str, Any]:
        sent.append(document["operation"])
        match document["operation"]:
            case "MODEL_TRAINING_INPUT_PLAN":
                prepare = {"operation": "MODEL_TRAINING_INPUT_PREPARE", "experiment_plan_hash": "p"}
                return {"status": "PLANNED", "next_requests": {"prepare": prepare}}
            case "STATUS" if document.get("wait_seconds"):
                return {**task, "status": ended, "lifecycle": ended}
            case "STATUS":
                by = {"vendor": "claude-code", "session": submitted_by} if submitted_by else None
                return {**task, "status": "RUNNING", "lifecycle": "RUNNING", "submitted_by": by}
        if sent.count("MODEL_TRAINING_INPUT_PREPARE") == 2:
            return {"status": "SUCCEEDED", "lifecycle": "SUCCEEDED", "task_id": "t-train"}
        code = "model_training.finish_or_recover_existing_task:t-own"
        return {"status": "REFUSED", "failure_code": code, "blocking_task_id": "t-own"}

    host = SimpleNamespace(workspace=tmp_path, timeout=120.0, goal=None, request=request)
    chain = client._Chain(cast(Any, host), "first_use", float("inf"), receipt=lambda *_: None)
    route = {"operation": "MODEL_TRAINING_INPUT_PLAN"}
    answer = client._started(chain, route, [{"task_id": t} for t in started], [])
    assert cli_contract.outcome_of(answer) == outcome, answer
    assert sent.count("MODEL_TRAINING_INPUT_PREPARE") == asked, sent
    assert ("STATUS" in sent[3:]) is (asked == 2 or ended == "BLOCKED"), sent


_READ = {"status": "RUNNING", "lifecycle": "RUNNING", "task_id": "t-1"}
_DONE = {"status": "SUCCEEDED", "lifecycle": "SUCCEEDED"}


@pytest.mark.proves("local_application.a_first_use_asks_at_its_admission")
@pytest.mark.parametrize(
    ("questions", "granted", "read", "asked"),
    [
        pytest.param(1, True, _READ, "RUNNING", id="runs"),
        pytest.param(1, True, {**_DONE, "task_id": "t-1"}, "SUCCEEDED", id="done"),
        pytest.param(
            1, True, {**_READ, "status": "BLOCKED", "lifecycle": "BLOCKED"}, "BLOCKED", id="stopped"
        ),
        pytest.param(1, False, _READ, None, id="asked"),
        pytest.param(0, True, None, None, id="nothing-to-ask"),
    ],
)
def test_a_first_uses_questions_end_its_wait_at_the_admission(
    questions: int, granted: bool, read: dict[str, Any] | None, asked: str | None
) -> None:
    """Whatever its preparation came to by the first read, the answer carries the Task as it
    stands; a stopped one keeps its own way on, and only the Host's grant ends the wait."""
    sent: list[dict[str, Any]] = []

    def request(document: dict[str, Any], timeout: float | None = None) -> dict[str, Any]:
        if document["operation"] == "STATUS":
            assert read is not None
            return read
        sent.append(document)
        return {"status": "REUSED_EXACT", "opening_asks": granted}

    host = SimpleNamespace(workspace=Path("w"), timeout=120.0, goal="g", request=request)
    chain = client._Chain(cast(Any, host), "first_use", float("inf"), receipt=lambda *_: None)
    chain.person_questions = [{"code": "network.daily_updates"}] * questions

    answer = client._asked(chain, {"kind": "FIRST_USE"}, {**_READ, "lifecycle": "QUEUED"})

    opened = {"operation": "GOAL_OPEN", "goal_declaration": {"kind": "FIRST_USE"}}
    assert sent == [{**opened, "opening_asks": True}] * questions
    assert (answer or {}).get("lifecycle") == asked
    ends = asked in {"RUNNING", "SUCCEEDED"}
    assert chain.ended_to_ask is ends
    if ends:
        assert client.outcome_of(answer) == "PENDING" and client._at_wait_cap(answer)


@pytest.mark.proves("local_application.a_compact_answers_short_references_can_be_sent_back")
def test_ids_that_begin_alike_are_told_apart_by_the_field_they_stand_in(tmp_path: Path) -> None:
    """A Task and its try are made within one id's first twelve characters: a Task's field reads
    the Task, and a field that neither was answered in guesses neither."""
    task, trial = (f"12345678-abc{last}-4123-8123-000000000000" for last in "12")
    ledger = tmp_path / "runtime" / client.REFERENCE_LEDGER_NAME
    ledger.parent.mkdir()
    ledger.write_text(f"{task}\n{trial}\n{trial} trial_id\n{task} task_id\n", "utf-8")

    short = client.short_references({"task_id": task})["task_id"]
    sent = {"task_id": short, "origin_task_id": short, "references": [{"task_id": short}]}
    study = {"task_id": short}
    client.whole_references([sent, study], tmp_path)
    assert sent == {"task_id": task, "origin_task_id": task, "references": [{"task_id": short}]}
    assert study == {"task_id": task}
    with pytest.raises(client.LocalResearchClientError, match="ambiguous"):
        client.whole_references({"goal_id": short}, tmp_path)


@pytest.mark.proves("local_application.the_persons_words_stay_beside_the_owners_answer")
def test_a_command_of_several_requests_takes_one_answers_words() -> None:
    """Each request asks until an answer brings some, and none after it; a command that shows none
    asks for none and leaves its answer as it came."""
    review = {"words": "w", "works": [{"id": "a"}]}
    body: dict[str, Any] = {"status": "OK", "person_review": review}
    held = cli_contract.PERSON_WORDS.set({})
    try:
        assert not client._taken_beside({"status": "OK"}) and client._asks_for_words()
        assert client._taken_beside(body) and body == {"status": "OK"}
        assert cli_contract.PERSON_WORDS.get() == review and not client._asks_for_words()
    finally:
        cli_contract.PERSON_WORDS.reset(held)
    kept = {"person_review": {"works": []}}
    assert not client._asks_for_words() and not client._taken_beside(kept) and kept
