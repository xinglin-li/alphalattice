"""A goal is found again by its declaration's typed, versioned binary hash and its opener."""

from __future__ import annotations

from datetime import date

import pytest

from alphalattice.interface.local_application import goals
from alphalattice.interface.local_application.goals import GoalDeclaration, declaration_hash

TEST_SOURCE = "src/alphalattice/interface/local_application/goals.py"
DECLARED = {"title": "Value", "objective": "Does value pay?", "kind": "RESEARCH"}
DECLARED |= {"criteria": [{"criterion_id": "c1", "text": "A result."}], "constraints": ["a", "b"]}


def _hash(opener: object = "HUMAN", **changed: object) -> str:
    return declaration_hash(GoalDeclaration.model_validate(DECLARED | changed), opener)


@pytest.mark.proves("local_application.a_goal_is_found_by_its_declaration_hash")
@pytest.mark.parametrize(
    ("opener", "changed", "equal"),
    [
        pytest.param("HUMAN", {}, True, id="same"),
        pytest.param({"session_id": "s1", "vendor": "codex"}, {}, False, id="opener"),
        pytest.param("HUMAN", {"title": "Momentum"}, False, id="title"),
        pytest.param("HUMAN", {"target_date": date(2026, 11, 16)}, False, id="date"),
        pytest.param("HUMAN", {"constraints": ["b", "a"]}, False, id="order"),
    ],
)
def test_equal_declarations_and_openers_hash_equal(opener, changed, equal) -> None:
    """The same declaration and opener give one hash; another opener, field or order another."""
    assert (_hash() == _hash(opener, **changed)) is equal


@pytest.mark.proves("local_application.a_goal_is_found_by_its_declaration_hash")
def test_the_encoding_version_is_part_of_the_hash(monkeypatch) -> None:
    """A new encoding version names every declaration anew; a type it does not know is refused."""
    before = _hash()
    monkeypatch.setattr(goals, "DECLARATION_ENCODING", 2)
    assert _hash() != before
    with pytest.raises(TypeError, match=r"goal\.declaration_untyped"):
        goals._typed(object())


FIRST_USES = "SET_NETWORK_UNDER_FIRST_USE_DELEGATION"
TRIALS = "SET_NETWORK_UNDER_THE_TRIALS_DELEGATION"


@pytest.mark.proves("local_application.only_a_goals_delegated_network_opening_is_sent")
@pytest.mark.parametrize(
    ("action", "delegation", "enabled", "sent"),
    [
        pytest.param(FIRST_USES, "first-use-goal:G", True, True, id="a-first-use-opens"),
        pytest.param(TRIALS, "tryout-goal:G", True, True, id="a-trial-opens"),
        pytest.param(TRIALS, "first-use-goal:G", True, False, id="a-trials-for-a-first-use"),
        pytest.param(FIRST_USES, "tryout-goal:G", True, False, id="a-first-uses-for-a-trial"),
        pytest.param(FIRST_USES, "first-use-goal:other", True, False, id="another-goal"),
        pytest.param(FIRST_USES, "first-use-goal:G", False, False, id="a-closing"),
    ],
)
def test_only_this_goals_delegated_opening_is_sent_by_its_flow(
    action: str, delegation: str, enabled: bool, sent: bool
) -> None:
    """The flow sends a network request only where the plan delegates the opening to it, by the
    action its kind of goal is offered."""
    access = {
        "next_action": action,
        "delegation": delegation,
        "next_requests": {"set": {"operation": "NETWORK_ACCESS_SET", "network_enabled": enabled}},
    }
    request = goals.delegated_network({"source_access": {"network_access": access}}, "G")
    assert (request is not None) is sent


@pytest.mark.proves("local_application.only_a_request_for_the_trial_delegates_it")
@pytest.mark.parametrize(
    ("sentence", "asks"),
    [
        ("Show me a five-minute trial.", True),
        ("\u201cShow me a 5-minute trial of AlphaLattice, please!\u201d", True),
        ("Yes, let\u2019s start the trial", True),
        ("I'd like to see a five-minute trial.", True),
        ("Continue the five-minute trial.", True),
        ("给我看一个五分钟试用。", True),
        ("好的\uff0c开始五分钟的试用吧\uff01", True),
        ("我想试用一下 AlphaLattice", True),
        ("Don't show me a five-minute trial.", False),
        ("No, I do not want a trial.", False),
        ("Show me a five-minute trial. No, wait.", False),
        ("What does the five-minute trial download?", False),
        ("Can you show me a five-minute trial?", False),
        ("Show me what a trial downloads.", False),
        ("Show me a five-minute trial and then my first use.", False),
        ("My free trial of another product ended.", False),
        ("A five-minute trial", False),
        ("不要试用。", False),
        ("我不想看五分钟试用。", False),
        ("五分钟试用会下载什么\uff1f", False),
        ("可以看看五分钟试用吗\uff1f", False),
        ("试用", False),
        ("Opened without the person's sentence.", False),
    ],
)
def test_only_a_sentence_that_asks_for_the_trial_delegates_it(sentence: str, asks: bool) -> None:
    """A no, a question and a sentence that says more leave the trial's steps to the person."""
    assert goals.asks_for_a_trial(sentence) is asks


@pytest.mark.proves("local_application.a_trials_retry_goes_on_to_its_prices")
@pytest.mark.parametrize(
    ("plan", "sent"),
    [
        pytest.param(
            {
                "source_access": {
                    "network_access": {
                        "next_action": TRIALS,
                        "delegation": "tryout-goal:G",
                        "next_requests": {
                            "set": {"operation": "NETWORK_ACCESS_SET", "network_enabled": True}
                        },
                    }
                }
            },
            ["NETWORK_ACCESS_SET", "EVIDENCE_CONSENT_SET"],
            id="new",
        ),
        pytest.param(
            {"source_access": {"status": "ADMITTED"}, "next_requests": {"confirm": {}}},
            ["EVIDENCE_CONSENT_SET"],
            id="network-already-open",
        ),
        pytest.param({"source_access": {"status": "ADMITTED"}}, [], id="prices-already-started"),
        pytest.param(
            {"source_access": {"network_access": {"next_requests": {"set": {}}}}},
            [],
            id="the-person-stopped-it",
        ),
    ],
)
def test_a_trials_downloads_skip_only_what_is_already_open(
    plan: dict[str, object], sent: list[str]
) -> None:
    """An open network needs no opening; the budget and the prices still follow the goal."""
    assert [step["operation"] for step in goals.delegated_downloads(plan, "G")] == sent
