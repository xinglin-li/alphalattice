import pytest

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
