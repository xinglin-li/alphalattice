"""Current observed questions retain their scope and recorded provenance."""

from collections.abc import Callable
from contextlib import suppress
from uuid import UUID

import pytest

from alphalattice.interface.local_application import questions
from alphalattice.interface.local_application.goals import relayed_decision
from alphalattice.interface.local_application.portfolio_research import (
    PersonConfirmation,
    decision_hash,
)
from tests.portfolio_strategy_lab.person_questions_support import question_row


@pytest.mark.parametrize("corruption", ["null_goal", "empty_correlation"])
def test_a_later_question_reopens_only_its_goal_or_session(corruption):
    """A prior answer cannot clear a later ask or another Goal's pending question."""

    project = questions.current_person_questions
    history = [
        question_row("old-ask", "ASKED"),
        question_row("old-answer", "ANSWERED"),
        question_row("new-ask", "ASKED"),
    ]
    assert project(history)["pending"]
    assert not project(history[:2])["pending"]
    assert project([*history, question_row("other-answer", "ANSWERED", goal="goal-b")])["pending"]
    assert not project([*history, question_row("new-answer", "ANSWERED")])["pending"]
    unscoped = [question_row("ask", "ASKED", goal=None)]
    assert project([*unscoped, question_row("answer", "ANSWERED", goal=None, session="session-b")])[
        "pending"
    ]
    assert not project([*unscoped, question_row("answer", "ANSWERED", goal=None)])["pending"]
    prior_catalog = question_row("prior-catalog", "ASKED", catalog="blake3:" + "1" * 64)
    assert project([prior_catalog])["pending"]
    for bad in (
        question_row("bad", "ASKED") | {"correlation_ids": []},
        question_row("bad-hash", "ASKED", catalog="not-a-hash"),
        question_row("old-digest", "ASKED", catalog="1" * 64),
        question_row("bad-scope", "ASKED", goal=42),
        question_row("bad-correlation", "ASKED") | {"correlation_ids": "bad-correlation"},
    ):
        assert project([bad])["invalid"]
    if corruption == "null_goal":
        pair = [question_row("ask", "ASKED"), question_row("answer", "ANSWERED", goal="goal-b")]
        for observed in pair:
            subject = observed["payload"]["subject"]
            refs = subject["person_questions"][0]["references"]
            subject["goal_id"], refs["goal_id"] = refs["goal_id"], None
        assert project(pair)["invalid"]
    else:
        current = project([history[-1], question_row("", "ANSWERED")])
        assert current["pending"] and current["invalid"]


@pytest.mark.proves("local_application.network_question_only_where_a_yes_opens_it")
def test_a_network_stop_asks_the_person_only_when_their_yes_can_open_it(tmp_path, monkeypatch):
    """The coded network question is put only where the person's yes opens the network."""
    from datetime import UTC, datetime

    from alphalattice.capabilities.domain_contracts.environment import OFFLINE_SWITCH
    from alphalattice.control.workspace_runtime.network_access import set_network_access

    now = datetime(2026, 11, 6, 21, tzinfo=UTC)
    monkeypatch.delenv(OFFLINE_SWITCH, raising=False)
    coded = [questions.person_question(questions.NETWORK_QUESTION)]
    assert questions.network_question(tmp_path, now) == coded  # the closed default
    set_network_access(tmp_path, enabled=True, now=now)
    assert questions.network_question(tmp_path, now) == []
    set_network_access(tmp_path, enabled=False, now=now)
    assert questions.network_question(tmp_path, now) == coded
    monkeypatch.setenv(OFFLINE_SWITCH, "1")
    assert questions.network_question(tmp_path, now) == []  # no answer opens the switch


def _refusal(act: Callable[..., object], *given: object) -> str | None:
    """The code an act is refused by; None where it is taken."""
    with suppress(ValueError):
        act(*given)
        return None
    with pytest.raises(ValueError, match=r"^person_confirmation\.contradicts$") as refused:
        act(*given)
    return str(refused.value)


_ON = {"operation": "NETWORK_ACCESS_SET", "network_enabled": True}
_OFF = {"operation": "NETWORK_ACCESS_SET", "network_enabled": False}
_YES = {
    "operation": "DECISION_ANSWER",
    "decision_id": str(UUID(int=7, version=7)),
    "decision_answer": "approve",
}
_NO = {**_YES, "decision_answer": "decline"}
_READS = {"operation": "ANALYST_READS_SET", "analyst_reads_mode": "IN_SESSION"} | {
    "analyst_reads_bundles": 3
}
_PLAIN_NO = [
    "No. ",
    "no thanks",
    "No, thanks!",
    "Don\u2019t",
    "not now",
    "No, not now.",
    '"no"',
    "不",
    "不行。",
    "不要",
    "不同意",
    "先不要",
    "拒绝",
    "不\uff0c先不要。",
]
_PLAIN_YES = ["Yes.", "yes please", "OK", "Go ahead", "Yes, go ahead!", "好", "可以。", "同意"]
_THE_AGENTS_TO_READ = [
    "No problem, turn it on.",
    "Yes, but not today",
    "No, wait. Yes.",
    "why not",
    "Only prices, no filings",
    "不错\uff0c开吧",
    "没问题\uff0c不过先等等",
]


@pytest.mark.proves("local_application.a_plain_reply_never_relays_the_other_answer")
@pytest.mark.parametrize("coded", [True, False], ids=["registered", "the-agents-own"])
def test_a_plain_no_opens_nothing_and_a_plain_yes_is_no_refusal(coded: bool) -> None:
    """Their whole reply is a short yes or no and the request does the other: it is refused. Any
    other reply is the agent's to read, and so is a yes to its own question of turning one off."""

    def taken(request: dict[str, object], words: str) -> bool:
        answers = "decision_id" in request  # it names its question by that id
        code = "network.workspace_access" if coded and not answers else None
        said = PersonConfirmation(
            question=questions.person_question(code)["words"] if code else "May it?",
            words=words,
            decision_hash=decision_hash(request),
            question_code="review.analyst_reads" if request is _READS else code,
            question_id=request["decision_id"] if coded and answers else None,
        )
        return _refusal(relayed_decision, request, said) is None

    assert not [one for one in _PLAIN_NO if taken(_ON, one) or taken(_YES, one)]
    assert all(taken(each, one) for each in (_OFF, _NO, _READS) for one in _PLAIN_NO)
    assert all(taken(each, one) for each in (_ON, _YES, _READS) for one in _PLAIN_YES)
    assert {taken(each, one) for each in (_OFF, _NO) for one in _PLAIN_YES} == {not coded}
    assert all(taken(each, one) for each in (_ON, _OFF) for one in _THE_AGENTS_TO_READ)
