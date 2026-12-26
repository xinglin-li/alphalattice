"""The steps a first use's lead sends through the server in a Codex session that may only read.

Such a session asks the person to approve every command, though their yes to the first use covers
these. `wait_task` takes one as its `step` and runs the command itself, under the calling
session's name, so its record and its answer are the command's own. Each request it sends says
nobody was asked (`LEAD_STEP_HEADER`), and the Host judges each as it arrives.
"""

from __future__ import annotations

import io
import json
import re
from collections.abc import Callable, Mapping
from contextlib import suppress
from itertools import pairwise, zip_longest
from pathlib import Path
from typing import Any, Final

from alphalattice.interface.local_application import cli_invocation
from alphalattice.interface.local_application.cli_contract import (
    LEAD_STEP,
    entry,
    join,
    refusal_words,
    shell,
)
from alphalattice.interface.local_application.goals import NEW_RESEARCH_SCOPE
from alphalattice.interface.local_application.native_usage import HOST_CODEX, native_profile
from alphalattice.interface.local_application.plain_agents import session_reads_only
from alphalattice.interface.local_application.request_offers import split
from alphalattice.interface.local_application.thin_cli import (
    WORKSPACE_OPTION,
    agent_session_values,
)

FIRST_USE: Final = "first-use prepare"
CONTROLS: Final = "strategy-book controls"
STEPS: Final = (FIRST_USE, CONTROLS, "strategy-book review", "review continue")
NOT_COVERED: Final = "goal.lead_step_not_covered"
STEP_SCHEMA: Final[dict[str, Any]] = {
    "type": "object",
    "properties": {
        "command": {"enum": list(STEPS)},
        # A value that starts with a dash would be read as an option of the command.
        "package": {"type": "string", "pattern": "^[^-]", "maxLength": 128},
        "dir": {"type": "string", "pattern": "^[^-]", "maxLength": 4096},
    },
    "required": ["command"],
    "additionalProperties": False,
    "description": "In place of `task_id`: a first use's next step, as an answer's `mcp_tool` "
    "gives it, run and waited on. The Host takes it only under the open first use.",
}
_CONTINUES: Final = "`review continue --dir`"
_WAITS: Final = re.compile(r" (?:activity wait|road run|task show) ")
_CARRIED_ELSEWHERE: Final = frozenset({"--sentence", "--date", "--max-wait", "--output"})
"""What a step's command says and its call need not: the first use's own words, which its goal
holds, how long the caller waits, and the file of the whole answer, which every call gives."""


def _line(step: Mapping[str, str], goal: Mapping[str, Any], seconds: float) -> list[str]:
    """The step's own command, as the lead would type it; the first use's words are its goal's."""
    said = goal.get("declaration") or {}
    line = step["command"].split()
    if step["command"] == FIRST_USE:
        line += ["--sentence", str(said["objective"]), "--date", str(said["target_date"])]
        line += ["--new-research"] if said.get("scope") == NEW_RESEARCH_SCOPE else []
    for flag in ("package", "dir"):
        if value := step.get(flag):
            line += [f"--{flag}", value]
    return line if step["command"] == CONTROLS else [*line, "--max-wait", f"{seconds:g}"]


def take(
    step: Mapping[str, str],
    workspace: Path,
    thread: str,
    seconds: float,
    environment: Mapping[str, str],
    *,
    read: Callable[[dict[str, Any]], dict[str, Any]],
    run: Callable[[list[str]], int],
    whole: list[bytes],
) -> dict[str, Any]:
    """Run one step as the calling session's own command and answer with what it printed; the
    refusal, with today's command for the person to approve, where the first use's yes does not
    cover it. ``whole`` takes the whole answer, as the command's `--output` would have saved it."""
    # The calling session alone, whichever one this server was started in.
    named = {native_profile(v).session_variable: "" for v in agent_session_values(environment)}
    named[native_profile(HOST_CODEX).session_variable] = thread
    out, err = io.StringIO(), io.StringIO()
    call = cli_invocation.Call(Path.cwd(), {**environment, **named}, out, err, whole=whole)
    scope, unasked = cli_invocation.CLI_CALL.set(call), LEAD_STEP.set(step)
    try:
        shown = read({"operation": "GOAL_SHOW"})
        goal = shown.get("goal") or shown
        if not (goal.get("declaration") or {}).get("target_date"):
            return {**_refused(), **_command(step, workspace, None, seconds)}
        named_goal = [] if step["command"] == FIRST_USE else ["--goal", str(goal["goal_id"])]
        line = _line(step, goal, seconds)
        with suppress(SystemExit):  # a line refused as unreadable has printed its answer
            run([WORKSPACE_OPTION, str(workspace), *named_goal, *line])
        answer: dict[str, Any] = json.loads(out.getvalue())
        if NOT_COVERED in (answer.get("failure_code"), answer.get("refused")):
            answer = {**answer, **_command(step, workspace, goal, seconds)}
        return answer
    finally:
        LEAD_STEP.reset(unasked)
        cli_invocation.CLI_CALL.reset(scope)


def _refused() -> dict[str, Any]:
    return {"status": "REFUSED", "failure_code": NOT_COVERED, **refusal_words(NOT_COVERED)}


def _command(
    step: Mapping[str, str], workspace: Path, goal: Mapping[str, Any] | None, seconds: float
) -> dict[str, str]:
    """The step's command for the person to approve; none for a first use nobody has opened,
    whose words only its lead has."""
    if goal is None and step["command"] == FIRST_USE:
        return {}
    line = _line(step, goal or {}, seconds)
    return {"next_command": join([*entry(workspace, full=True), *line], shell())}


def _as_tool(command: str) -> dict[str, Any] | None:
    """A printed command as the server's call, where it is one of the steps and the call says all
    it says; None leaves the command, for the person to approve."""
    words = split(command, shell()) or []
    pairs = [" ".join(pair) for pair in pairwise(words)]
    step = next((name for name in STEPS if name in pairs), None)
    if step is None:
        return None
    given: dict[str, str] = {}
    left = [word for word in words[pairs.index(step) + 2 :] if word != "--new-research"]
    for flag, value in zip_longest(left[::2], left[1::2], fillvalue=""):
        if flag in {"--package", "--dir"} and value[:1] not in {"", "-"}:
            given[flag[2:]] = value
        elif flag not in _CARRIED_ELSEWHERE:
            return None
    return _offer(step, **given)


def _offer(command: str, **arguments: str) -> dict[str, Any]:
    call = {"step": {"command": command, **arguments}, "deadline_seconds": 540}
    return {"mcp_tool": {"server": "alphalattice", "name": "wait_task", "arguments": call}}


def _continued(told: dict[str, Any]) -> dict[str, Any]:
    """A review's checkpoint, whose words name `review continue`, with that step's call."""
    data = told.get("data")
    held: dict[str, Any] = data if isinstance(data, dict) else {}
    checkpoint = told.get("checkpoint") or held.get("checkpoint") or {}
    cro = (checkpoint.get("cro_bundle") or {}).get("bundle_directory")
    packs = checkpoint.get("analyst_packs") or [[]]
    folder = cro or checkpoint.get("analyst_collection")
    if folder is None and packs[0]:
        folder = str(Path(packs[0][0]).parent)
    if folder is None:
        return {}
    for part in (told, held):
        if isinstance(words := part.get("detail"), str):
            part["detail"] = words.replace(_CONTINUES, "the `continue` call in `next_requests`")
    if isinstance(told.get("next_templates"), dict):  # the same step as a raw request
        told["next_templates"] = {
            k: v for k, v in told["next_templates"].items() if k != "run"
        } or None
    return {"continue": _offer("review continue", dir=str(folder))}


def _running(told: dict[str, Any], step: Mapping[str, str]) -> dict[str, Any]:
    """A step whose bound passed first: sent again, it joins its own work, so it is its own wait
    and no other is named."""
    data = told.get("data")
    for part in (told, data if isinstance(data, dict) else {}):
        if part.get("status") == "STILL_RUNNING" or part.get("wait_status") == "MAX_WAIT_REACHED":
            break
    else:
        return {}
    if _WAITS.search(str(told.get("next_command"))):
        told["next_command"] = None
    for held, waits in (("next_commands", ("wait", "run")), ("next_requests", ("run",))):
        if isinstance(ways := told.get(held), dict):  # `retry`: the one request it stopped at
            told[held] = {k: v for k, v in ways.items() if k not in (*waits, "retry")} or None
    if isinstance(ways := told.get("next_templates"), dict):
        told["next_templates"] = {k: v for k, v in ways.items() if k != "run"} or None
    return {"again": _offer(**{"command": step["command"], **step})}


def by_server(answer: dict[str, Any], *, first_use: bool) -> dict[str, Any]:
    """The answer with each of these steps offered as the server's call in place of its command,
    for a Codex lead that may only read, in its open first use; the same answer for any other."""
    step = LEAD_STEP.get() or ({"command": FIRST_USE} if first_use else None)
    if step is None or not session_reads_only(cli_invocation.environment()):
        return answer
    if NOT_COVERED in (answer.get("failure_code"), answer.get("refused")):
        return answer
    told = {**answer}
    if isinstance(told.get("data"), dict):
        told["data"] = {**told["data"]}
    tools = _running(told, step) or _continued(told)
    if step["command"] == CONTROLS:  # read on the way: the first use itself goes on from here
        tools["first_use"] = _offer(FIRST_USE)
    if isinstance(command := told.get("next_command"), str) and (tool := _as_tool(command)):
        if tool not in tools.values():
            tools["next"] = tool
        for part in (told, told.get("data")):
            if isinstance(part, dict) and part.get("next_command") == command:
                part["next_command"] = None
    kept = {}
    for name, command in (told.get("next_commands") or {}).items():
        if isinstance(command, str) and (tool := _as_tool(command)):
            tools[name] = tool
        else:
            kept[name] = command
    if tools:
        told["next_commands"] = kept or None
        told["next_requests"] = {**(told.get("next_requests") or {}), **tools}
    return told
