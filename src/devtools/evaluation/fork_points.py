"""Which recorded steps the step fork can start at: the rules it reads a Claude Code lead's rows by,
apart from the fork itself, so a report can ask them without it."""

from __future__ import annotations

import re
from typing import Any

# A background task's completion as the host delivers it into the conversation, read from its start.
NOTICE = re.compile(
    r"<task-notification>\s*<task-id>[^<]*</task-id>\s*<tool-use-id>([^<]+)</tool-use-id>"
    r".*?<status>([a-z_]+)</status>",
    re.DOTALL,
)
CLOSED = frozenset({"completed", "failed", "killed", "stopped", "cancelled"})

type Record = dict[str, Any]


class StepRefused(ValueError):
    """A step the evaluator cannot fork faithfully, named with its recovery."""


def require_session(rows: list[Record], session: str) -> None:
    if not any(row.get("sessionId") == session for row in rows):
        raise StepRefused(
            f"step_fork.not_a_session_transcript: no row of {session}.jsonl names session "
            f"{session}; name the session's own transcript in Claude Code's projects folder"
        )


def tool_uses(row: Record) -> list[Record]:
    content = (row.get("message") or {}).get("content")
    if row.get("type") != "assistant" or not isinstance(content, list):
        return []
    return [block for block in content if block.get("type") == "tool_use"]


def tool_result(rows: list[Record], tool_use_id: str) -> Record | None:
    for row in rows:
        content = (row.get("message") or {}).get("content")
        if row.get("type") == "user" and isinstance(content, list):
            for block in content:
                if block.get("tool_use_id") == tool_use_id:
                    return block
    return None


def _launched(rows: list[Record]) -> set[str]:
    """Tool requests the host ran in the background, by the launch its recorded result reports."""
    found = set()
    for row in rows:
        content = (row.get("message") or {}).get("content")
        launch = row.get("toolUseResult")
        if (
            row.get("type") != "user"
            or not isinstance(content, list)
            or not isinstance(launch, dict)
        ):
            continue
        if (
            launch.get("isAsync")
            or launch.get("status") == "async_launched"
            or launch.get("backgroundTaskId")
        ):
            found |= {block.get("tool_use_id") for block in content if block.get("tool_use_id")}
    return found


def _delivered_notice(row: Record) -> tuple[str, str] | None:
    """A completion the host delivered into the conversation: a user turn or a queued command."""
    if row.get("type") == "user":
        text = (row.get("message") or {}).get("content")
    elif row.get("type") == "attachment" and (row.get("attachment") or {}).get("type") == (
        "queued_command"
    ):
        text = row["attachment"].get("prompt")
    else:
        return None
    found = NOTICE.match(text) if isinstance(text, str) else None
    return None if found is None else (found.group(1), found.group(2))


def in_flight(rows: list[Record], index: int) -> list[str]:
    """Background tasks launched up to the step whose delivered completion precedes it in none."""
    requested = [use["id"] for row in rows[: index + 1] for use in tool_uses(row)]
    background = _launched(rows) | {
        use["id"]
        for row in rows[: index + 1]
        for use in tool_uses(row)
        if (use.get("input") or {}).get("run_in_background")
    }
    notices = [_delivered_notice(row) for row in rows[:index]]
    closed = {notice[0] for notice in notices if notice and notice[1] in CLOSED}
    return [use for use in requested if use in background and use not in closed]


def fork_point(rows: list[Record], session: str, at: str | None) -> tuple[int, Record, Record]:
    """The place, tool request and recorded result of the step ``at`` in a lead session's rows,
    refusing each fork-point hazard by name."""
    require_session(rows, session)
    if any(row.get("isSidechain") or row.get("agentId") for row in rows):
        raise StepRefused(
            "step_fork.subagent_transcript: a subagent's transcript does not resume; "
            "fork a step of its lead session"
        )
    index = next((i for i, row in enumerate(rows) if row.get("uuid") == at), None)
    if index is None:
        raise StepRefused(f"step_fork.step_absent: no row {at} in {session}.jsonl")
    uses = tool_uses(rows[index])
    if len(uses) != 1:
        raise StepRefused(
            f"step_fork.not_one_tool_request: row {at} makes {len(uses)} tool requests; "
            "name an assistant row with exactly one"
        )
    if waiting := in_flight(rows, index):
        raise StepRefused(
            f"step_fork.agents_in_flight: {', '.join(waiting)} still run at {at}, and a fork is "
            "told they failed; name a step after their notifications"
        )
    block = tool_result(rows, uses[0]["id"])
    if block is None:
        raise StepRefused(f"step_fork.no_recorded_result: {uses[0]['id']} has no recorded result")
    if not rows[index].get("cwd"):
        raise StepRefused(f"step_fork.step_folder_unrecorded: row {at} records no cwd")
    return index, uses[0], block
