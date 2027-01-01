"""What waits on a person, and what the agent carries, in one read.

A question an agent asked the person; a Task that stopped and needs a person's choice; a data
issue awaiting the authorized caller's confirmation; an earlier day still open that the daily
schedule waits for; an upgrade not yet acknowledged; a Factor study nobody has curated; an
explored study nobody has promoted; a review sealed under an earlier Evidence binding; the
CRO's latest review of a book when its recommendation asks a person to act; a workspace with no
verified research input; a PLAN previewed and not run. Each owner
answers its own part and names its next request. This read lists each decision with that request.
It neither verifies evidence nor starts work.

Each item's `waits_on` names the owner. A step only a person
may take waits on the PERSON; a step the agent may take, by its own operations or the
first-use goal's delegation, waits on the AGENT, which takes it and tells the person.
Advice stops nothing: the agent reports it.

What stands and asks nothing is listed apart: prices past the newest research input, which no
update needs and a new study may use once someone publishes them.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, Final
from uuid import UUID

from alphalattice.control.product_host.composition.plain_refusals import refused
from alphalattice.control.product_host.composition.task_recovery import (
    TaskAttentionFact,
    task_attention,
)
from alphalattice.control.task_control.contracts import TaskRecord
from alphalattice.interface.local_application.goals import is_first_use
from alphalattice.interface.local_application.message_catalog import catalog_words
from alphalattice.kernel.door import Decision

PERSON: Final = "PERSON"
AGENT: Final = "AGENT"

WAITS_ON: Final[dict[str, str]] = {
    "FIRST_USE": AGENT,
    "PERSON_QUESTION": PERSON,
    "PLUGIN_ACTIVATION": PERSON,
    "DAILY_WAITS_FOR_EARLIER_DAY": PERSON,
    "STOPPED_TASK": AGENT,
    "UPGRADE": AGENT,
    "PLAN_PREVIEW": AGENT,
    "CURATION": AGENT,
    "PROMOTION": AGENT,
    "REVIEW_CHANGED": AGENT,
    "CRO_RECOMMENDATION": AGENT,
}
"""Whom each kind waits on. A workspace's preparation waits on the agent while a first-use goal
delegates it, else on the person. A data issue the rule left waits on the agent of the goal whose
run it stopped, and on the person once its choice changes what they hold or that goal's delegation
has ended (`_data_issues`)."""
_HOLDING_FAULT: Final = catalog_words()["data.left_out.asked"]["en"]
"""What a person is asked about a data issue, its company named."""
_ANOTHER_AGENTS: Final = (
    "The agent of goal {goal}, whose run stopped on this data issue, settles it. This session may "
    "not: leave it to that agent, or ask the person for their choice."
)
"""What an agent reads of a data issue that is another goal's to settle."""


def _tasks(
    tasks: Iterable[TaskRecord], attention: Mapping[UUID, TaskAttentionFact]
) -> list[dict[str, Any]]:
    return [
        {
            "kind": "STOPPED_TASK",
            "task_id": str(task.task_id),
            "task_kind": task.task_kind,
            "lifecycle": task.lifecycle.value,
            "attention": fact.model_dump(mode="json"),
            "detail": "This Task stopped; its recovery view says what stopped it and what may "
            "resume it, and the agent resumes it where it may.",
            "next_requests": {
                "recovery": {"operation": "TASK_RECOVERY", "task_id": str(task.task_id)}
            },
        }
        for task in tasks
        if (fact := attention.get(task.task_id) or task_attention(task)).unresolved
    ]


def _held_days(held: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "kind": "DAILY_WAITS_FOR_EARLIER_DAY",
            "strategy_package_id": package,
            "task_id": refusal["next_requests"]["task"]["task_id"],
            "target_session": str(refusal["failure_code"]).partition(":")[2],
            "detail": "The automatic daily update waits for this strategy's earlier day, which is "
            "still open. Once it is finished or cancelled, the newest due day runs by itself.",
            "next_requests": dict(refusal["next_requests"]),
        }
        for package, refusal in sorted(held.items())
    ]


def _data_issues(
    readback: Mapping[str, Any],
    *,
    delegated: bool,
    data_run: tuple[str, bool] | None,
    another_agents: bool,
) -> list[dict[str, Any]]:
    offered = readback.get("next_requests") or {}
    goal, agent_settles = data_run or (None, True)
    said = "A data issue offers options; preview one to see its consequences first."
    if another_agents and agent_settles:
        said = _ANOTHER_AGENTS.replace("{goal}", str(goal))
    held = {} if delegated else readback.get("on_holdings") or {}
    cases: dict[str, dict[str, Any]] = {}
    for name, request in offered.items():
        if name.startswith("preview:"):
            cases.setdefault(request["data_issue_case_token"], {})[name] = request
    return [
        {
            "kind": "DATA_ISSUE",
            "case_token": case,
            "waits_on": PERSON if case in held or not agent_settles else AGENT,
            "detail": _HOLDING_FAULT.replace("{subject}", held[case]) if case in held else said,
            "asked_for": [goal] if goal else [],
            "next_requests": requests,
        }
        for case, requests in sorted(cases.items())
    ]


def _upgrade(overview: Mapping[str, Any]) -> list[dict[str, Any]]:
    # The overview's own standing: an upgrade stands until this one is
    # acknowledged, whatever an earlier acknowledgement recorded.
    offered = overview.get("next_requests") or {}
    if not overview.get("show") or "acknowledge" not in offered:
        return []
    return [
        {
            "kind": "UPGRADE",
            "detail": "The installed code changed since this workspace last acknowledged it; "
            "the overview says what each saved object is now.",
            "next_requests": {
                "overview": {"operation": "UPGRADE_OVERVIEW"},
                "acknowledge": offered["acknowledge"],
            },
        }
    ]


def _reviews(overview: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "kind": "REVIEW_CHANGED",
            "review_publication_hash": row.get("review_publication_hash"),
            "review_key": row.get("review_key"),
            "detail": "This review was sealed under an earlier Evidence binding; it reads back as "
            "recorded, and its book can be reviewed again.",
            "next_requests": dict(row.get("next_requests") or {}),
        }
        for row in overview.get("reviews") or []
        if row.get("state") == "CHANGED"
    ]


def _recommendations(overview: Mapping[str, Any]) -> list[dict[str, Any]]:
    # The CRO's newest review of each book, as the CRO chooses it: by
    # publication time, then hash, among the reviews of one book.
    newest: dict[str, Mapping[str, Any]] = {}
    for row in overview.get("reviews") or []:
        key = row.get("book_key") or row.get("review_key")
        order = (str(row.get("published_at")), str(row.get("review_publication_hash")))
        held = newest.get(key) if key is not None else None
        if key is not None and (
            held is None
            or order >= (str(held.get("published_at")), str(held.get("review_publication_hash")))
        ):
            newest[key] = row
    return [
        {
            "kind": "CRO_RECOMMENDATION",
            "review_publication_hash": row.get("review_publication_hash"),
            "review_key": row.get("review_key"),
            "person_action": row["person_action"],
            "detail": "The CRO's latest review of this book recommends a person weigh its cited "
            "sources before relying on it; the agent reports it, and it stops nothing.",
            "next_requests": dict(row.get("next_requests") or {}),
        }
        for _key, row in sorted(newest.items())
        if row.get("state") == "CURRENT" and row.get("person_action")
    ]


def _studies(awaiting: Mapping[str, list[str]]) -> list[dict[str, Any]]:
    return [
        *(
            {
                "kind": "CURATION",
                "task_id": task_id,
                "detail": "This Factor study's factors are not curated yet; an Alpha study builds "
                "on a curation decision.",
                "next_requests": {
                    "curation": {"operation": "EXPERIMENT_CURATION", "task_id": task_id}
                },
            }
            for task_id in awaiting.get("curation", [])
        ),
        *(
            {
                "kind": "PROMOTION",
                "task_id": task_id,
                "detail": "This study ran on a sample of names; its promotion runs the same "
                "declaration on the whole universe.",
                "next_requests": {
                    "promote": {"operation": "EXPERIMENT_PROMOTE", "task_id": task_id}
                },
            }
            for task_id in awaiting.get("promotion", [])
        ),
    ]


def input_versions(inputs: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """Every version the research inputs' answer lists, whatever its input."""
    return [v for item in inputs.get("inputs") or () for v in item.get("versions") or ()]


def _workspace(preparation: Mapping[str, Any], inputs: Mapping[str, Any]) -> list[dict[str, Any]]:
    """A workspace with no verified research input and no preparation under way."""
    if (
        input_versions(inputs)
        or preparation.get("task_id")
        or preparation.get("status") in {None, "REFUSED"}
    ):
        return []
    return [
        {
            "kind": "WORKSPACE_PREPARATION",
            "detail": "No verified research input exists in this workspace; one explicit "
            "preparation makes it research-ready.",
            "next_requests": {"plan": {"operation": "WORKSPACE_PREPARE_PLAN"}},
        }
    ]


def _standing(inputs: Mapping[str, Any], data_update: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Market data newer than the newest input version's end."""
    current = data_update.get("after") or data_update.get("inputs") or {}
    through = str(current.get("market_through") or current.get("data_through") or "")
    newest = max(
        (
            (str(v["end"]), str(item.get("input_id")))
            for item in inputs.get("inputs") or ()
            for v in item.get("versions") or ()
            if v.get("end")
        ),
        default=None,
    )
    if not through or newest is None or through <= newest[0]:
        return []
    receipt = data_update.get("receipt") or {}
    published = receipt.get("after") or {}
    source_task = (
        data_update.get("task_id")
        if data_update.get("task_lifecycle") == "SUCCEEDED"
        and isinstance(data_update.get("plan_hash"), str)
        and bool(data_update["plan_hash"])
        and data_update.get("plan_hash") == receipt.get("plan_hash")
        and published.get("data_through") == through
        and all(
            current.get(key) is not None and current[key] == published.get(key)
            for key in ("data_revision_hash", "panel_hash")
        )
        else None
    )
    return [
        {
            "kind": "INPUT_VERSION",
            **({"task_id": source_task} if source_task else {}),
            "data_through": through,
            "input_through": newest[0],
            "research_input_id": newest[1],
            "detail": "The workspace holds data past its newest research input. No update waits "
            "for it; a new input version brings it to research.",
            "next_requests": {
                "plan": {"operation": "RESEARCH_INPUT_PLAN", "research_input_id": newest[1]}
            },
        }
    ]


def _previews(previews: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "kind": "PLAN_PREVIEW",
            **preview,
            "detail": "This PLAN was previewed and not run; reading it grants nothing, and "
            "confirming it admits a Task.",
            "next_requests": {
                "preview": {
                    "operation": "EXPERIMENT_PREVIEW_READBACK",
                    "experiment_plan_hash": preview["plan_hash"],
                },
                "run": {
                    "operation": "EXPERIMENT_RUN",
                    "experiment_plan_hash": preview["plan_hash"],
                },
            },
        }
        for preview in previews
    ]


def plugin_activation_question(decision: Decision, *, relay: bool = False) -> dict[str, Any]:
    """Present the exact activation question and the two bound ways to answer it."""
    identifier = str(decision.id)
    choices = ("approve", "decline")
    words = catalog_words()
    requests: dict[str, dict[str, Any]] = {
        choice: {
            "operation": "DECISION_ANSWER",
            "decision_id": identifier,
            "decision_answer": choice,
        }
        for choice in choices
    }
    if relay:
        requests = {
            choice: request
            | {
                "person_confirmation": {
                    "question": decision.words,
                    "words": None,
                }
            }
            for choice, request in requests.items()
        }
    return {
        "kind": "PLUGIN_ACTIVATION",
        "decision_id": identifier,
        "detail": decision.words,
        "choices": {choice: words[f"plugin_activation.{choice}"] for choice in choices},
        "next_requests": requests,
    }


def plugin_activation_refusal(
    code: str, decision: Decision | None, *, attended: bool
) -> dict[str, Any]:
    """Carry the pending plugin question, or say why there is no decision to answer."""
    if decision is not None:
        return refused(code) | plugin_activation_question(decision, relay=True)
    key = "plugin_activation.declined" if attended else "plugin_activation.unattended"
    words = catalog_words()[key]
    return refused(code) | {
        "message_id": key,
        "detail": words["en"],
        "detail_zh": words["zh-CN"],
        "next_requests": {},
    }


def pending_decisions(
    *,
    tasks: Iterable[TaskRecord],
    awaiting: Mapping[str, list[str]],
    data_issues: Mapping[str, Any],
    overview: Mapping[str, Any],
    previews: Iterable[Mapping[str, Any]] = (),
    preparation: Mapping[str, Any] | None = None,
    inputs: Mapping[str, Any] | None = None,
    data_update: Mapping[str, Any] | None = None,
    first_use: Mapping[str, Any] | None = None,
    attention: Mapping[UUID, TaskAttentionFact] | None = None,
    goal_attribution: Mapping[tuple[str, str], set[str]] | None = None,
    plugin_activations: Iterable[Decision] = (),
    asked: Iterable[Mapping[str, Any]] = (),
    held_days: Mapping[str, Mapping[str, Any]] | None = None,
    data_run: tuple[str, bool] | None = None,
    another_agents: bool = False,
) -> dict[str, object]:
    """Compose owner-supplied workspace/task/data/review decisions into one bounded read view.

    Args:
        tasks: Retained task declarations.
        awaiting: Study decisions grouped by owner.
        data_issues: The data owner's offered choices, and the cases on a company a book holds.
        overview: Explicit upgrade/review/recommendation overview.
        previews: Optional prepared decision previews.
        preparation: Optional workspace preparation state.
        inputs: Optional verified input state.
        data_update: Optional data update state.
        first_use: The workspace's first-use goal while its delegation is active.
        attention: Current owner resolution facts, separate from retained Task history.
        goal_attribution: Exact selectors and the Goals their retained requests counted toward.
        plugin_activations: The decision store's pending activation questions.
        asked: The registered questions agents asked that still wait for the person.
        held_days: The daily schedule's refused attempts that wait for an earlier open day.
        data_run: The goal whose run stopped last on the workspace's data, and whether an agent may
            still settle its cases (`GoalApplication.data_run`).
        another_agents: Whether the reader is an agent whose goal is not that one.

    Returns:
        Ordered pending decisions, counts by kind and a plain summary, with what stands apart;
        no decision is executed.
    """
    delegated = first_use is not None
    items = [
        *_first_use(first_use),
        *map(dict, asked),
        *_workspace(preparation or {}, inputs or {}),
        *_tasks(tasks, attention or {}),
        *_held_days(held_days or {}),
        *_data_issues(
            data_issues, delegated=delegated, data_run=data_run, another_agents=another_agents
        ),
        *(plugin_activation_question(decision) for decision in plugin_activations),
        *_upgrade(overview),
        *_previews(previews),
        *_studies(awaiting),
        *_reviews(overview),
        *_recommendations(overview),
    ]
    counts: dict[str, int] = {}
    for item in items:
        goal_ids = {str(item["goal_id"])} if is_first_use(item["kind"]) else set()
        goal_ids.update(item.pop("asked_for", ()))
        for key in ("task_id", "plan_hash", "review_publication_hash", "review_key", "case_token"):
            if (value := item.get(key)) is not None:
                goal_ids.update((goal_attribution or {}).get((key, str(value)), ()))
        if item["kind"] == "DATA_ISSUE":
            for request in (data_issues.get("next_requests") or {}).values():
                if (
                    request.get("operation") == "DATA_ISSUE_DELEGATE"
                    and request.get("data_issue_case_token") == item["case_token"]
                ):
                    goal_ids.update(
                        (goal_attribution or {}).get(("task_id", str(request["task_id"])), ())
                    )
        item["goal_ids"] = sorted(goal_ids)
        counts[item["kind"]] = counts.get(item["kind"], 0) + 1
        item.setdefault("waits_on", WAITS_ON.get(item["kind"], AGENT if delegated else PERSON))
    standing = _standing(inputs or {}, data_update or {})
    for item in standing:
        source = ("task_id", str(item.get("task_id")))
        item["goal_ids"] = sorted((goal_attribution or {}).get(source, ()))
    person = sum(item["waits_on"] == PERSON for item in items)
    return {
        "status": "PENDING_DECISIONS",
        "decisions": items,
        "standing": standing,
        "counts": counts,
        "detail": (
            f"{person} decision{' waits' if person == 1 else 's wait'} on a person."
            if person
            else "Nothing waits on a person."
        ),
    }


def _first_use(first_use: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """The person's first use, run by their agent: its steps taken and the Stop."""
    if first_use is None:
        return []
    return [
        {
            "kind": "FIRST_USE",
            **first_use,
            "detail": "Your agent runs your first use from your sentence: each step it takes "
            "for you is listed here, until its hours end; Stop ends it now.",
            "next_requests": {
                "stop": {
                    "operation": "GOAL_ABANDON",
                    "goal_id": first_use["goal_id"],
                    "change_reason": "Stopped by the person in the Workbench",
                }
            },
        }
    ]


__all__ = ["input_versions", "pending_decisions"]
