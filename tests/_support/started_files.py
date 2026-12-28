"""A judged strategy file asked about and put to work on a running Host, as the person's click
does it."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from alphalattice.control.product_host.composition import decision_advancement, strategy_file_daily
from alphalattice.control.product_host.composition.local_web_session import LocalPortfolioWebSession
from alphalattice.foundation.feature_engine.runtime.strategy_days import LIST
from alphalattice.interface.local_application.questions import REPLACES
from tests._support.asked_persons import Agent, click, starts
from tests._support.identity_fixtures import fixture_digest
from tests._support.judged_strategies import ENTRY, finished, judge, written

FRIDAY_EVENING = datetime(2026, 7, 31, 23, tzinfo=UTC)
"""The evening of the last session the workspace holds prices of."""
HALF = "    some = list(day.names)[::2]\n    return dict.fromkeys(some, 1 / len(some))\n"


def identities_read_no_source(patch: pytest.MonkeyPatch) -> None:
    """A daily update's identities stand for themselves, for a claim that is not of them: each is
    a digest of the source that decides, and reading that takes seconds."""
    for role in ("scoring_identity", "calibration_identity", "decision_identity"):
        patch.setattr(decision_advancement, role, lambda role=role: fixture_digest(role))
    own = fixture_digest("its own identity")
    for owner in (decision_advancement, strategy_file_daily):
        patch.setattr(owner, "source_rule_closure_hash", lambda **_: own)


def judged(
    live: LocalPortfolioWebSession, name: str, body: str, above: str = "", universe: str = LIST
) -> dict[str, Any]:
    """A file's scorecard, judged now; where there is none, how its judgement ended."""
    written(live, name, body, above, universe)
    status = finished(live, judge(live, name, **ENTRY))
    assert "scorecard" in status, status
    return dict(status["scorecard"])


def deploy(live: LocalPortfolioWebSession, name: str) -> dict[str, Any]:
    return Agent(live).send(operation="STRATEGY_DEPLOY", strategy_name=name)


def asked(live: LocalPortfolioWebSession, name: str) -> dict[str, Any]:
    """The one question about a file."""
    answer = deploy(live, name)
    assert answer["status"] == "PERSON_DECISION_REQUIRED", answer
    [question] = answer["person_questions"]
    return dict(question)


def yes_to(question: dict[str, Any]) -> str:
    """The choice that starts a strategy: in the place of what runs, where something does."""
    return next((one for one in question["choices"] if one.startswith(REPLACES)), "approve")


def say_yes(
    live: LocalPortfolioWebSession, question: dict[str, Any], choice: str | None = None
) -> dict[str, Any]:
    """The person's click, and the start's Task once it has ended."""
    before = {task.task_id for task in starts(live)}
    assert click(live, question, choice or yes_to(question))["status"] == "DECISION_ANSWERED"
    [task] = [task for task in starts(live) if task.task_id not in before]
    live.dispatcher.drain_for_tests(timeout=300)
    return dict(live.operations.status(task.task_id, wait_seconds=0.0))
