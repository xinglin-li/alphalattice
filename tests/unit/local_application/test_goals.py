"""A goal is found again by its declaration's typed, versioned binary hash and its opener."""

from __future__ import annotations

from datetime import date

import pytest

from alphalattice.control.task_control.authored_file import file_name
from alphalattice.foundation.data_layer.history_file_research import ResearchTry
from alphalattice.foundation.data_layer.history_file_results import TryResult
from alphalattice.interface.local_application import goals
from alphalattice.interface.local_application.goals import (
    GoalDeclaration,
    GoalStrategySearch,
    declaration_hash,
    planned_search,
)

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
        pytest.param("HUMAN", {"search": None}, True, id="search-absent"),
        pytest.param(
            "HUMAN",
            {"search": {"versions": 2, "lead_that_matters": 3, "ends_when": "Both versions ran."}},
            False,
            id="search-declared",
        ),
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


SEARCH_PLAN = GoalStrategySearch(
    versions=2,
    lead_that_matters=2,
    ends_when="Both versions were judged.",
    names=("base.py", "owed"),
)
RAISED = SEARCH_PLAN.model_copy(update={"versions": 4, "lead_that_matters": 6, "names": ("new",)})


def version(name: str, entry: int, result: int) -> ResearchTry:
    """The log records distinct sequences even if two events have the same timestamp."""
    return ResearchTry(
        name,
        f"blake3:{name}",
        name,
        "Try this.",
        None,
        False,
        20,
        "completed",
        1,
        TryResult("scorecard", 0.03, 0.01),
        ended_us=20,
        asked_seq=entry,
        ended_seq=result,
        search_name=name,
    )


@pytest.mark.proves("local_application.a_search_reads_the_plan_before_the_first_result")
@pytest.mark.parametrize(
    ("earlier", "current_at", "name", "entry", "kind", "owed", "first_limit"),
    [
        pytest.param(
            SEARCH_PLAN, 30, "base", 3, "named_beforehand", ["owed"], 2, id="declared-name"
        ),
        pytest.param(
            SEARCH_PLAN, 30, "other", 4, "before_any_result", ["owed"], 2, id="same-clock-earlier"
        ),
        pytest.param(
            SEARCH_PLAN, 30, "new", 6, "after_a_result", ["owed"], 2, id="added-after-result"
        ),
        pytest.param(
            None, 30, "new", 4, "before_any_result", [], None, id="block-added-late-earlier"
        ),
        pytest.param(None, 30, "new", 6, "after_a_result", [], None, id="block-added-late-later"),
        pytest.param(
            SEARCH_PLAN, 15, "new", 6, "named_beforehand", [], None, id="revised-before-result"
        ),
    ],
)
def test_a_search_reads_the_plan_before_the_first_result(
    earlier, current_at, name, entry, kind, owed, first_limit
) -> None:
    """An edit applies before the first result and cannot reclassify versions afterward."""
    base, examined = version("base", 3, 5), version(name, entry, 9)

    def declared_at(at: int) -> GoalStrategySearch | None:
        return RAISED if current_at <= at else earlier

    reading = planned_search(
        RAISED,
        (base, examined),
        declared_at,
        file_name,
        {base.trial_id: base.file, examined.trial_id: examined.file},
    )

    assert reading.kind(examined) == kind
    assert reading.account()["owed"] == owed
    assert reading.account().get("first_limit") == first_limit
    assert reading.conclusion(examined.trial_id, "en")["meets_lead"] is (first_limit == 2)
