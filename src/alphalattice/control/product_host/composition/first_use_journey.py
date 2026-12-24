"""A first use's own rules, asked by the goal owner, which keeps every write."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from datetime import date, timedelta
from typing import Any, override
from uuid import UUID

from alphalattice.control.product_host.publication.goals import first_use_review_road, sessions_of
from alphalattice.control.workspace_runtime.network_access import network_access
from alphalattice.interface.local_application.cli_contract import refusal_words, worded
from alphalattice.interface.local_application.goals import (
    DAILY_NETWORK_ASK,
    FIRST_USE_ANALYST_BUNDLES,
    FIRST_USE_ANALYST_MINUTES,
    Goal,
    GoalDeclaration,
    GoalSession,
    opened_goal,
    target_sessions,
)
from alphalattice.interface.local_application.operations import FIRST_USE_STEPS
from alphalattice.interface.local_application.questions import AnalystReadLimit

from .first_use_road import (
    daily_road,
    first_use_again,
    first_use_command,
    first_use_update_road,
    undated,
    unfinished_road,
)
from .goal_check import GoalJourney

_FIRST_USE_REVIEW_PENDING = "goal.first_use_review_pending"


class FirstUseJourney(GoalJourney):
    """One sentence to reviewed positions, under one delegation of the person's."""

    steps = FIRST_USE_STEPS
    revision_refusal = "goal.first_use_is_not_revised"  # its sentence, kind and opening time stay
    names_project_workspace = True
    keeps_earlier_work = True
    offers_its_submit = True

    @override
    def belongs(self) -> None:
        if self.facts.tryout:
            raise ValueError("tryout.not_first_use")

    @override
    def route(self, declaration: GoalDeclaration) -> dict[str, Any] | None:
        road = daily_road(self.facts.workspace, declaration)
        return dict(road) if road is not None else None

    @override
    def existing(self) -> Goal | None:
        return self.facts.store.first_use()

    @override
    def resume_reason(
        self, first: Goal, declaration: GoalDeclaration, session: GoalSession | None
    ) -> str | None:
        """A session that worked under the ended delegation cannot renew it for itself."""
        if (
            session is None
            or first.state != "OPEN"
            or self.active(first)
            or first.declaration.target_date != declaration.target_date
        ):
            return None
        bound = self.facts.store.bound(session)
        worked = sessions_of(self.facts.store.attributed(first.goal_id))
        named = {"vendor": session.vendor, "session_id": session.session_id}
        if named not in worked and (bound is None or bound.goal_id != first.goal_id):
            return "Its delegation ended; a new session resumed it under a new goal."
        return None

    @override
    def conflict(self, prior: Goal, declaration: GoalDeclaration) -> dict[str, Any]:
        code = "goal.first_use_already_opened"
        if prior.state != "OPEN":
            raise ValueError(code)
        road = unfinished_road(self.facts.workspace, prior, declaration, code=code)
        show = {"operation": "GOAL_SHOW", "goal_id": str(prior.goal_id)}
        return {**road, "next_requests": {"goal": show}}

    @override
    def admit(self, declaration: GoalDeclaration, first: Goal | None) -> dict[str, Any] | None:
        dated = undated(self.facts.workspace, declaration, self.facts.clock())
        if dated is not None:
            return dict(dated)
        if first is None and self.facts.preparation_completed():
            raise ValueError("goal.first_use_after_preparation")
        return None

    @override
    def questions(
        self, answer: dict[str, Any], declaration: Mapping[str, Any] | None
    ) -> dict[str, Any]:
        """Read each opening choice from its standing owner."""
        from .committee import committee_daily  # lazy: a first use's open
        from .evidence_review_bundles import (  # lazy: first-use settings only
            analyst_answer_scoped,
            analyst_consent_changes,
            analyst_consent_for,
            analyst_reading_record,
        )
        from .person_answers import held_answers  # lazy: a first use's open

        workspace = self.facts.workspace
        network = network_access(workspace, now=self.facts.clock()).set_by or {}
        asked_for = f"first-use:{answer['goal_id']}"
        kept = analyst_consent_for(analyst_reading_record(workspace), asked_for)
        opening = AnalystReadLimit(asked_for, FIRST_USE_ANALYST_BUNDLES, FIRST_USE_ANALYST_MINUTES)
        return opened_goal(
            answer,
            declaration,
            daily_answered=network.get("asked") == DAILY_NETWORK_ASK
            or bool(held_answers(self.facts.store.decisions, ["network.daily_updates"])),
            analysts_answered=bool(
                kept
                and (
                    kept["answered_for"] == FIRST_USE_ANALYST_BUNDLES
                    and analyst_answer_scoped(kept, asked_for)
                    if kept["mode"] == "IN_SESSION"
                    else not analyst_consent_changes(kept, opening)
                )
            ),
            committee_answered=committee_daily(workspace) is not None,
        )

    def _stopped_preparation(self, task: str) -> bool:
        """Whether the Task is a preparation that waits on its data decisions."""
        facts = self.facts.task_facts(UUID(task))
        return facts is not None and facts[:2] == ("workspace_preparation", "BLOCKED")

    @override
    def keeps_daily_question(self, goal: Goal) -> bool:
        return goal.state == "COMPLETE"

    @override
    def intent(self, goal: Goal, task_id: UUID | None = None) -> dict[str, object]:
        if not self.active(goal):
            return {}
        if task_id is not None and not any(
            entry.get("task_id") == str(task_id)
            for entry in self.facts.store.first_use_attributed(goal.goal_id)
        ):
            return {}
        command = first_use_again(self.facts.workspace, goal)
        return {"flow": "FIRST_USE", "status": "OPEN", "next_command": command}

    def _owns_a_stopped_preparation(self, goal: Goal) -> bool:
        return any(
            (task := entry.get("task_id")) and self._stopped_preparation(str(task))
            for entry in self.facts.store.attributed(goal.goal_id)
        )

    @override
    def delegated(self, goal: Goal, operation: str, caller: str) -> str | None:
        """A data decision is its agent's only for its own stopped preparation."""
        name = super().delegated(goal, operation, caller)
        if (
            operation == "DATA_ISSUE_CONFIRM"
            and name
            and not self._owns_a_stopped_preparation(goal)
        ):
            return None
        return name

    @override
    def continuation_key(self, goal: Goal, requests: object) -> str | None:
        if not self.active(goal) or not isinstance(requests, dict):
            return None
        own = {entry.get("task_id") for entry in self.facts.store.attributed(goal.goal_id)}
        for key in requests:
            task = key.removeprefix("continue:")
            if key != task and task in own and self._stopped_preparation(task):
                return key
        return None

    @override
    def analyst_reading(
        self, goal: Goal, road_id: str, question: dict[str, Any]
    ) -> tuple[str, int] | None:
        """Use the opening answer when it covers the prepared road's offer."""
        from .evidence_review_bundles import (  # lazy: a first-use road awaiting consent
            analyst_answer_scoped,
            analyst_consent_changes,
            analyst_consent_for,
            analyst_reading_record,
        )

        goal_id = goal.goal_id
        if first_use_review_road(self.facts.store.attributed(goal_id)) != road_id:
            return None
        scope = f"first-use:{goal_id}"
        kept = analyst_consent_for(analyst_reading_record(self.facts.workspace), scope)
        if not kept:
            return None
        mode, count = kept["mode"], kept["answered_for"]
        if mode == "IN_SESSION":
            scoped = analyst_answer_scoped(kept, scope)
            return (mode, count) if scoped and count == FIRST_USE_ANALYST_BUNDLES else None
        if question.get("analyst_review") != f"road:{road_id}":
            return None
        # The first use's own road is the review its opening answer was given for.
        offered = replace(AnalystReadLimit.from_question(question), review=scope)
        changes = analyst_consent_changes(kept, offered)
        if not changes:
            return mode, count
        return None

    @override
    def preparation_recovery(self, answer: dict[str, Any], goal: Goal, code: str) -> dict[str, Any]:
        if goal.state != "OPEN" or goal.declaration.target_date is None:
            return answer
        nearest = None
        source = answer.get("source_inputs") or {}
        if source.get("readiness_status") == "RESEARCH_READY" and source.get(
            "panel_through"
        ) == answer.get("source_through"):
            through = date.fromisoformat(source["panel_through"])
            nearest = target_sessions(through + timedelta(days=1))["entry_session"]
        gid = str(goal.goal_id)
        objective, named = goal.declaration.objective, str(nearest or "<supported-date>")
        requests = dict(answer.get("next_requests") or {})
        if code == "data.current_universe_no_feature_ready_listings":
            requests.clear()
        requests.setdefault("readback", {"operation": "WORKSPACE_PREPARE_READBACK"})
        requests["goal"] = {"operation": "GOAL_SHOW", "goal_id": gid}
        requests["abandon"] = {"operation": "GOAL_ABANDON", "goal_id": gid, "change_reason": code}
        return {
            **answer,
            **refusal_words(code),
            **(
                {
                    "detail": "The acquired source admits no listing with sufficient research "
                    "history and quality for the requested date. Features and fits did not begin. "
                    "Source qualification is terminal; read the offered preparation state. "
                    "This acquired source supports no lawful date nearby. Any existing Goal keeps "
                    "its original date, and each workspace has one first use; after any offered "
                    "abandonment, ask the person to choose a new workspace and a supported date "
                    "for its first-use command.",
                    "next_action": "READ_THE_SOURCE_SUPPORT_AND_KEEP_THE_GOAL_DATE",
                }
                if code == "data.current_universe_no_feature_ready_listings"
                else {}
            ),
            "nearest_date": nearest,
            "nearest_date_support": "QUALIFIED_LOCAL_INPUTS" if nearest else "UNAVAILABLE",
            "new_workspace": {
                "choose": ["workspace", *([] if nearest else ["supported_date"])],
                "command_template": first_use_command("<new-workspace>", objective, named),
            },
            "next_requests": requests,
        }

    @override
    def hold(self, goal: Goal, task: str | None) -> dict[str, Any] | None:
        store, roads = self.facts.store, self.facts.roads
        road = None if roads is None else first_use_update_road(store, goal, roads, task)
        if road is not None and road.review_published:
            offered = road.committee_request
            if offered is None:
                return None
            from .committee import published_floor  # lazy: the first-use committee owner

            publication = road.update_publication_hash
            floor = (
                published_floor(store, offered["update_task_id"], publication)
                if publication is not None
                else None
            )
            if floor is not None and floor.stage(self.facts.clock()) == "CLOSED":
                return None
            code = "goal.first_use_committee_pending"
            return {
                "failure_code": code,
                "detail": worded(code),
                "next_action": "CONVENE_THE_COMMITTEE",
                "next_requests": {"committee": offered},
            }
        hold: dict[str, Any] = {
            "failure_code": _FIRST_USE_REVIEW_PENDING,
            "detail": worded(_FIRST_USE_REVIEW_PENDING),
            "next_action": "CONTINUE_FIRST_USE",
        }
        if road is not None and road.ended is None:
            hold.update(next_action="RUN_THE_ROAD", next_requests={"review": road.run_request()})
        return hold


JOURNEY = FirstUseJourney
