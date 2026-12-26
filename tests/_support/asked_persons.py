"""An agent and the person of a running Host: what one asks, and the other's click."""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

from alphalattice.control.product_host.composition.task_kinds import STRATEGY_ACTIVATION_TASK_KIND
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    RequestProvenance,
)
from alphalattice.interface.local_application.goals import decision_hash
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest as Request,
)
from alphalattice.interface.local_application.questions import PersonConfirmation
from tests.portfolio_strategy_lab.host_requests import _json

EARLIER_TERMS = frozenset(
    {"strategy", "version", "book_task_id", "universe", "decides_on", "enters_on", "closes_after"}
    | {"record", "since", "behind", "replaces", "schedule", "past"}
)
"""What the question about an installed strategy kept before a file could be asked about. A yes
given then is compared with these, and a start it began goes on by them."""


class Agent:
    """One agent session with its own open goal, as its CLI reaches the Host."""

    def __init__(self, live: Any, vendor: str = "claude-code", session: str = "") -> None:
        self.live = live
        self.provenance = RequestProvenance(vendor=vendor, session=session or str(uuid4()))
        self.goal = live.operations._open_session_goal("EXPERIENCE_RECALL", self.provenance)

    def send(self, said: dict[str, Any] | None = None, **request: Any) -> dict[str, Any]:
        """Send one request, with the person's words when `said` relays them."""
        if said is not None:
            request["person_confirmation"] = PersonConfirmation(
                decision_hash=decision_hash(request), **said
            )
        token = REQUEST_PROVENANCE.set(self.provenance)
        try:
            answer = self.live.operations.execute(Request(**request), caller="EXTERNAL_AUTOMATION")
        finally:
            REQUEST_PROVENANCE.reset(token)
        return dict(answer)

    def ask_network(self) -> dict[str, Any]:
        """The network question this session's refused request put to the person."""
        refused = self.send(operation="NETWORK_ACCESS_SET", network_enabled=True)
        [question] = refused["person_questions"]
        assert question["code"] == "network.workspace_access"
        return dict(question)

    def wait(self, question: dict[str, Any], seconds: float = 20) -> dict[str, Any]:
        """One held read of its question's answer, as `decision wait` repeats it."""
        asked = UUID(question["question_id"])
        return self.send(operation="PENDING_DECISIONS", decision_id=asked, wait_seconds=seconds)

    def relay_network(self, question: dict[str, Any], words: str, on: bool) -> dict[str, Any]:
        """Relay the person's words as that question's answer."""
        return self.send(
            {"question": None, "words": words, "question_id": question["question_id"]},
            operation="NETWORK_ACCESS_SET",
            network_enabled=on,
        )


def click(live: Any, question: dict[str, Any], choice: str) -> dict[str, Any]:
    """The person's click on one choice of an asked question, as the page sends it."""
    payload = {"decision_id": question["question_id"], "decision_answer": choice}
    return dict(_json(live, "/api/decisions/answer", method="POST", payload=payload))


def starts(live: Any) -> list[Any]:
    tasks = live.session.task_control_registry.tasks()
    return [task for task in tasks if task.task_kind == STRATEGY_ACTIVATION_TASK_KIND]
