"""How a member's part is done where the session has no agent of that role to start.

An app that starts no helpers has one agent, which does each part itself, one after another
(`own_part`). A Codex session that lists none of our roles starts each specialist as a plain agent.

Codex reads a project's roles only as a session starts in a folder it trusts, so the session
that installs the plugin lists none. The answer that hands out a bundle then carries the call
that starts a plain agent: the role's own card, read from the release that serves the session,
then the bundle. A session that lists the role, and one whose tools are not known, is answered
as before.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Final

from alphalattice.capabilities.domain_contracts.project_layout import resolve_playpen_root
from alphalattice.interface.local_application.cli_contract import agent_session
from alphalattice.interface.local_application.native_bridge import role_pin
from alphalattice.interface.local_application.native_usage import (
    HOST_CODEX,
    SpawnTool,
    codex_reads_only,
    codex_spawn_tool,
    native_profile,
)
from alphalattice.interface.local_application.review_evidence import CONTINUE_THE_REVIEW


def session_tool(session: tuple[str, str] | None) -> SpawnTool | None:
    """The subagent tool the calling Codex session was given; None for any other session."""
    return codex_spawn_tool(session[1]) if session and session[0] == HOST_CODEX else None


def session_reads_only(environ: Mapping[str, str]) -> bool:
    """Whether the calling Codex session opened in a sandbox that may only read."""
    session = agent_session(environ)
    if session is None or session[0] != HOST_CODEX:
        return False
    return codex_reads_only(session[1], home=environ.get(native_profile(HOST_CODEX).home_variable))


_OWN_PART: Final = (
    "Your app starts no helpers, so do this part yourself: read the bundle's README.md whole, "
    "judge from it alone, write its answer file and submit it by its route before you open "
    "another member's bundle."
)
_OWN_PARTS: Final = {
    "DISPATCH_ANALYSTS": "Your app starts no helpers, so do the Analysts' parts yourself, one "
    "after another: take the folders of `analyst_packs` in order, read each one's README.md "
    "whole, judge from it alone, write its answer and submit it by its route before you open the "
    f"next. {CONTINUE_THE_REVIEW}",
    "DISPATCH_CRO": f"{_OWN_PART} With its receipt back, `review continue --dir` on that folder "
    "publishes the review.",
}
"""What an answer that hands a part out says to the one agent of an app without helpers."""


def own_part(body: dict[str, Any]) -> dict[str, Any]:
    """The answer that hands a member's part out, said to the one agent that does it."""
    action = str(body.get("next_action"))
    if action not in _OWN_PARTS and body.get("status") != "AGENT_BUNDLE_READY":
        return body  # the committee's own words already say who holds each seat
    said: dict[str, Any] = {"detail": _OWN_PARTS.get(action, _OWN_PART)}
    checkpoint = body.get("checkpoint")
    if isinstance(checkpoint, Mapping) and "detail" in checkpoint:
        said["checkpoint"] = {**checkpoint, **said}
    return {**body, **said}


def plain_dispatch(
    body: dict[str, Any], step: tuple[str, str], tool: SpawnTool | None
) -> dict[str, Any]:
    """The answer with the call that starts its specialist (``step``: the role and what the lead
    assigns it) as a plain agent, where this session lists no such role; the same answer
    everywhere else."""
    role, assignment = step
    if tool is None or tool.lists(role):
        return body
    detail = body.get("detail") or ""
    if not assignment:
        words = "This session lists none of our roles, and none is unavailable for that: each "
        words += "bundle answer's `next_command` starts its member as a plain agent."
        return {**body, "detail": f"{words} {detail}".rstrip()}
    root = resolve_playpen_root(Path(__file__))
    profile = native_profile(HOST_CODEX)
    card = (root / profile.roles / f"{role}{profile.role_suffix}").as_posix()
    pins = role_pin(root, HOST_CODEX, role)
    model = pins.get("role_model")
    call = {
        "task_name": role.removeprefix("alphalattice_") + "_<n>",
        "fork_turns": "none",
        "model": model,
        "reasoning_effort": pins.get("role_effort"),
        "message": f"You are {role}. First read {card} whole and follow its "
        "developer_instructions as your own; if you cannot read it, say so and stop. "
        f"Then: {assignment}",
    }
    given = [
        f"{name}={json.dumps(value)}" for name, value in call.items() if name in tool.arguments
    ]
    words = (
        f"This session lists no `{role}`: start it as a plain agent with `next_command`, "
        "leaving `agent_type` out and changing only what stands in angle brackets."
    )
    if "model" not in tool.arguments:
        words += (
            f" Its tool takes no model, so this session's own model reads in place of {model}: "
            "tell the person so in one line, before the first."
        )
    return {
        **body,
        "detail": f"{words} {detail}".rstrip(),
        "next_command": f"spawn_agent({', '.join(given)})",
    }
