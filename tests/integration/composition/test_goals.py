"""What a goal's opening and its end decide, and what of them is kept as they happen."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest

from alphalattice.control.product_host.composition.goals import USAGE_EVENT, GoalApplication
from alphalattice.control.product_host.publication.goals import (
    GoalStore,
    opened_by_host,
    session_work_declaration,
)
from alphalattice.foundation.data_layer import history
from alphalattice.interface.local_application.cli_contract import RequestProvenance
from alphalattice.interface.local_application.goals import Goal, GoalCompletion, GoalSubmission
from alphalattice.interface.local_application.operations import GRAMMAR
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest as Request,
)
from tests._support.history_fixtures import recording_history as recording_history
from tests._support.workspace_reporting import report_workspace
from tests.portfolio_strategy_lab.goal_support import DECLARATION, NOW, _submission

TEST_SOURCE = "src/alphalattice/control/product_host/composition/goals.py"


@pytest.mark.proves("composition.only_a_finished_first_use_owns_its_last_delegated_network_state")
@pytest.mark.parametrize(
    ("kind", "state", "changes", "expected"),
    [
        ("FIRST_USE", "CLOSED", [True], True),
        ("FIRST_USE", "OPEN", [True], False),
        ("FIRST_USE", "CLOSED", [True, False], False),
        ("FIRST_USE", "CLOSED", [False, True], True),
        ("RESEARCH", "CLOSED", [True], False),
    ],
)
def test_network_cleanup_uses_only_a_finished_first_uses_last_delegated_choice(
    tmp_path, kind, state, changes, expected
):
    from datetime import UTC, datetime
    from types import SimpleNamespace

    from alphalattice.control.product_host.composition.goals import GoalApplication

    entries = [
        {
            "operation": "NETWORK_ACCESS_SET",
            "delegation": "first-use-goal:one",
            "network_enabled": enabled,
        }
        for enabled in changes
    ]
    store = SimpleNamespace(attributed=lambda _: entries)
    app = GoalApplication(
        store,
        lambda: datetime(2026, 1, 1, tzinfo=UTC),
        lambda *_: {},
        lambda *_: None,
        lambda *_: None,
        workspace=tmp_path,
    )
    goal = SimpleNamespace(
        declaration=SimpleNamespace(kind=kind),
        state=state,
        goal_id="one",
        intent_registered_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    assert app.network_left_open(goal) is expected


TRIAL_STEPS = {
    "NETWORK_ACCESS_SET",
    "WORKSPACE_PREPARE_CONFIRM",
    "EVIDENCE_CONSENT_SET",
    "EVIDENCE_INSTALL",
}
ASKED = "Show me a five-minute trial."


@pytest.mark.proves("composition.a_trials_sentence_delegates_its_own_steps_until_its_end")
@pytest.mark.parametrize(
    ("sentence", "own_workspace", "state", "hours", "delegates"),
    [
        (ASKED, True, "OPEN", 23.9, True),
        ("给我看一个五分钟试用。", True, "OPEN", 0, True),
        ("Show me what this does.", True, "OPEN", 0, False),
        ("No, I do not want a trial.", True, "OPEN", 0, False),
        ("五分钟试用会下载什么\uff1f", True, "OPEN", 0, False),
        (ASKED, False, "OPEN", 0, False),
        (ASKED, True, "ABANDONED", 0, False),
        (ASKED, True, "COMPLETE", 0, False),
        (ASKED, True, "OPEN", 24, False),
    ],
    ids=[
        "asked",
        "chinese",
        "no-trial-named",
        "declined",
        "chinese-question",
        "elsewhere",
        "stopped",
        "reported",
        "past-its-hours",
    ],
)
def test_a_trials_sentence_delegates_its_four_steps_until_its_end(
    tmp_path, sentence, own_workspace, state, hours, delegates
):
    """The person's sentence lets the agent take the trial's four steps, and no other, in the
    trial's own workspace until it ends or a day has passed."""
    from datetime import UTC, datetime, timedelta
    from types import SimpleNamespace

    from alphalattice.control.product_host.composition.goals import GoalApplication
    from alphalattice.interface.local_application.portfolio_research import PERSON_DECISIONS

    opened = datetime(2026, 12, 22, 9, tzinfo=UTC)
    ledger = [
        {
            "operation": "NETWORK_ACCESS_SET",
            "delegation": "tryout-goal:one",
            "network_enabled": True,
        }
    ]
    app = GoalApplication(
        SimpleNamespace(attributed=lambda _: ledger),
        lambda: opened + timedelta(hours=hours),
        lambda *_: {},
        lambda *_: None,
        lambda *_: None,
        workspace=tmp_path,
        tryout=own_workspace,
    )
    goal = SimpleNamespace(
        declaration=SimpleNamespace(kind="TRYOUT", objective=sentence),
        state=state,
        goal_id="one",
        intent_registered_at=opened,
    )
    agent = {step for step in PERSON_DECISIONS if app.delegation(goal, step, "EXTERNAL_AUTOMATION")}
    assert agent == (TRIAL_STEPS if delegates else set())
    assert app.network_left_open(goal) is not delegates
    assert not any(app.delegation(goal, step, "HUMAN") for step in TRIAL_STEPS)


SENTENCE = "帮我找一个低波动的策略\uff0c少碰大盘股"
CLAUDE = RequestProvenance(vendor="claude-code", session="00000000-0000-0000-0000-000000000001")
CODEX = RequestProvenance(vendor="codex", session="00000000-0000-0000-0000-000000000002")


@pytest.fixture
def goals(recording_history: str, tmp_path: Path) -> GoalApplication:
    """The goals of an empty workspace whose history records."""
    workspace = report_workspace(tmp_path, workspace_id=recording_history)
    return GoalApplication(
        GoalStore(tmp_path / "artifacts", recording_history),
        lambda: NOW,
        lambda _request, _caller: {},
        lambda _task: NOW + timedelta(seconds=10),
        lambda _task: None,
        workspace=workspace,
    )


def _opened(
    goals: GoalApplication, who: RequestProvenance = CLAUDE, declared: Any = None, **given: str
) -> dict[str, Any]:
    declaration = {**DECLARATION, "title": f"Facts {uuid4()}"} if declared is None else declared
    request = Request(operation="GOAL_OPEN", goal_declaration=declaration, **given)
    answer: dict[str, Any] = goals.operate(request, "EXTERNAL_AUTOMATION", who)
    assert answer["status"] == "GOAL_SAVED"
    return answer


def _event(goal: str, kind: str) -> tuple[dict[str, Any], str]:
    """The goal's one event of this kind on the ledger."""
    opened = history.opened_log()
    assert opened is not None
    [(attrs, text)] = opened[0].read(
        "SELECT e.attrs, x.text FROM event e LEFT JOIN event_text x ON x.seq = e.seq"
        " WHERE e.type = ? AND e.subject_id = ?",
        (kind, goal),
    )
    return json.loads(attrs), text


@pytest.mark.proves("composition.a_works_facts_are_kept_as_they_happen")
@pytest.mark.parametrize("who", [CLAUDE, CODEX], ids=["claude-code", "codex"])
def test_an_opening_keeps_the_persons_sentence_and_who_opened_it(
    goals: GoalApplication, who: RequestProvenance
) -> None:
    """On this computer's ledger alone: the goal's record, which is handed on and printed, holds
    none of it. A step that no work left is refused, and nothing is opened."""
    earlier = goals.store.load(_opened(goals, who)["goal_hash"])
    left = GoalSubmission.model_validate(_submission(follow_ups=["Vary the list."]))
    ended = {"state": "COMPLETE", "submission": left, "revision": 2}
    checked = GoalCompletion(checked_at=NOW, sessions=(), request_count=1)
    ended |= {"completion": checked, "parent_hash": earlier.goal_hash}
    fields = {name: getattr(earlier, name) for name in Goal.model_fields if name != "goal_hash"}
    goals.store.publish(Goal.seal(**fields | ended), earlier.goal_hash)
    step = f"{str(earlier.goal_id)[-8:]}-a"
    for unknown in (step[:-1] + "b", "00000000-a"):
        with pytest.raises(ValueError, match=r"goal\.step_unknown"):
            _opened(goals, who, from_step=unknown)
    opened = _opened(goals, who, person_sentence=SENTENCE, from_step=step)

    said, objective = _event(opened["goal_id"], "goal.set")
    assert (said["sentence"], objective) == (SENTENCE, DECLARATION["objective"])
    assert (said["host"], said["step"], said["asks"]) == (who.vendor, step, ["considered"])
    assert "considered" in opened["end_asks"]
    goal = goals.store.load(opened["goal_hash"])
    assert SENTENCE not in goal.model_dump_json() and SENTENCE not in json.dumps(opened)


@pytest.mark.proves("composition.a_works_facts_are_kept_as_they_happen")
def test_a_goals_end_owes_what_its_own_opening_asked(goals: GoalApplication) -> None:
    """A research says what it considered and did not run, none included; it is incomplete until
    then. The end is one sentence on the ledger."""
    opened = _opened(goals)
    goal_id = UUID(opened["goal_id"])

    def submit(**more: Any) -> dict[str, Any]:
        document = _submission(**more)
        request = Request(operation="GOAL_SUBMIT", goal_id=goal_id, goal_submission=document)
        answer: dict[str, Any] = goals.operate(request, "EXTERNAL_AUTOMATION", CLAUDE)
        return answer

    silent = submit()
    assert silent["status"] == "INCOMPLETE"
    assert "goal.considered_unanswered" in {one["code"] for one in silent["missing"]}
    dropped = {"idea": "Trade it every day.", "why": "The costs would take the lead."}
    for answered in ([], [dropped]):
        given = GoalSubmission.model_validate(_submission(considered=answered))
        assert given.model_dump(mode="json")["considered"] == answered
    unsaid = GoalSubmission.model_validate(_submission())
    assert "considered" not in unsaid.model_dump(mode="json"), "a kept goal's hash would move"
    told = submit(considered=[dropped])
    assert "goal.considered_unanswered" not in {one["code"] for one in told.get("missing", ())}


@pytest.mark.proves("composition.a_works_facts_are_kept_as_they_happen")
def test_a_goal_the_host_opened_owes_nothing_more(goals: GoalApplication) -> None:
    """A Session's first request opened it, and no person asked for it in words."""
    opened = _opened(goals, declared=session_work_declaration("EXPERIMENT_RUN", "claude-code"))

    said, _objective = _event(opened["goal_id"], "goal.set")
    assert "asks" not in said and "sentence" not in said and "end_asks" not in opened


@pytest.mark.proves("composition.a_works_facts_are_kept_as_they_happen")
def test_a_goal_the_host_opened_is_known_by_its_title() -> None:
    """Whatever request began it, one an earlier release named otherwise too; never a question."""
    own = {session_work_declaration(operation, "codex")["title"] for operation in GRAMMAR}

    assert all(map(opened_by_host, [*map(str, own), "Session work: experiment plan"]))
    assert not any(map(opened_by_host, [None, "", "Session work: is it worth it?", "study plan"]))


@pytest.mark.proves("composition.a_works_facts_are_kept_as_they_happen")
@pytest.mark.parametrize("reviewed", [False, True], ids=["open", "already_reviewed"])
def test_a_dropped_goal_keeps_why(goals: GoalApplication, reviewed: bool) -> None:
    """Its end is read from its own event, also where a review had closed it on the ledger."""
    goal = _opened(goals)["goal_id"]
    if reviewed:
        note = json.dumps({"hypothesis": "", "method": "", "conclusion": "", "lessons": []})
        history.record("review.completed", ("goal", goal), {"verdict": "PASS"}, text=note)
    request = Request(
        operation="GOAL_ABANDON", goal_id=UUID(goal), change_reason="The list is wrong."
    )
    goals.operate(request, "EXTERNAL_AUTOMATION", CLAUDE)

    ended = {"state": "dropped", "host": "claude-code"}
    assert _event(goal, "goal.closed") == (ended, "The list is wrong.")


@pytest.mark.proves("composition.a_works_facts_are_kept_as_they_happen")
def test_an_end_names_the_model_the_session_itself_reported(goals: GoalApplication) -> None:
    """The latest reading of the Session that ended it, never a subagent's nor another's."""
    goal = UUID(_opened(goals)["goal_id"])
    lead = {"agent_vendor": "claude-code", "agent_session": CLAUDE.session}
    for agent, model in (("child", "small"), (CLAUDE.session, "older"), (CLAUDE.session, "newer")):
        reading = {"event_kind": USAGE_EVENT, "agent_id": agent, "model": model}
        goals.store.attribute(goal, lead | reading)
    assert (goals.session_model(CLAUDE), goals.session_model(CODEX)) == ("newer", None)

    request = Request(operation="GOAL_ABANDON", goal_id=goal, change_reason="Asked twice.")
    goals.operate(request, "EXTERNAL_AUTOMATION", CLAUDE)

    assert _event(str(goal), "goal.closed")[0]["model"] == "newer"
