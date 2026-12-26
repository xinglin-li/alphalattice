"""The questions a first use's opening put before it asked one: a workspace an earlier release
left may still hold them open, and the person's answer to either still counts."""

from __future__ import annotations

from typing import Any

from alphalattice.interface.local_application.goals import (
    FIRST_USE_ANALYST_BUNDLES,
    FIRST_USE_ANALYST_MINUTES,
)
from alphalattice.interface.local_application.questions import (
    ANALYST_READS_QUESTION,
    analyst_question_scope,
    person_question,
)
from alphalattice.kernel.door import question_key

EARLIER_NETWORK_ASK = (
    "May AlphaLattice keep this workspace's network on for your daily updates, to fetch new market "
    "data and SEC filings within the default budget (3 per issuer, 600 documents and 3 GB overall),"
    " until you tell me to stop? Each use is recorded in the activity log and shown in the "
    "Workbench."
)
EARLIER_READING: dict[str, Any] = person_question(ANALYST_READS_QUESTION) | {
    "analyst_reads_bundles": FIRST_USE_ANALYST_BUNDLES,
    "analyst_reads_estimated_minutes": FIRST_USE_ANALYST_MINUTES,
    "first_use_analyst_question": True,
    "analyst_reads_standing": True,
    "words": "May up to three Analyst subagents read the SEC filings side by side, for this review "
    "and later ones in this workspace?",
    "words_zh": "这次审核和以后的审核可以让最多三个分析师子代理同时阅读吗",
}


def asked_by_an_earlier_release(
    live: Any, session: str
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Issue the two questions that left the opening, under its own goal and `session`, and give
    each one and its relays, by code."""
    goals = live.operations.goals
    goal = str(goals.first_use().goal_id)
    asked: dict[str, dict[str, Any]] = {}
    for operation, question in (
        ("ANALYST_READS", EARLIER_READING),
        ("GOAL_OPEN", person_question("committee.daily")),
    ):
        key = question_key(question["code"], goal, session, road=analyst_question_scope(question))
        issued = goals.store.decisions.ask("question", operation, question, attended=True, key=key)
        asked[question["code"]] = {**question, "question_id": str(issued.id)}
    reading, committee = asked[ANALYST_READS_QUESTION], asked["committee.daily"]

    def line(question: dict[str, Any], *words: str) -> list[list[str]]:
        said = ("--person-said", "<their words>", "--question-code", question["code"])
        return [["alphalattice", *words, *said, "--question-id", question["question_id"]]]

    reads = ("--bundles", str(FIRST_USE_ANALYST_BUNDLES), "--asked", reading["words"])
    relays = {
        reading["code"]: [
            line(reading, "analyst-reads", "set", "--mode", mode, *reads)
            for mode in ("SUBAGENTS", "IN_SESSION")
        ],
        committee["code"]: [
            line(committee, "committee", "daily", "--enabled", enabled)
            for enabled in ("true", "false")
        ],
    }
    return asked, {code: {"kind": code, "relay": relay} for code, relay in relays.items()}
