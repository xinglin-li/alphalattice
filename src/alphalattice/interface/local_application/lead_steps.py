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
    as_given,
    entry,
    join,
    refusal_words,
    shell,
)
from alphalattice.interface.local_application.goals import NEW_RESEARCH_SCOPE, is_first_use
from alphalattice.interface.local_application.plain_agents import session_reads_only
from alphalattice.interface.local_application.request_offers import split
from alphalattice.interface.local_application.thin_cli import WORKSPACE_OPTION
from alphalattice.kernel.files import resolved_path

FIRST_USE: Final = "first-use prepare"
CONTROLS: Final = "strategy-book controls"
STEPS: Final = (FIRST_USE, CONTROLS, "strategy-book review", "review continue")
COMMITTEE_WAIT: Final = "committee wait"
NOT_COVERED: Final = "goal.lead_step_not_covered"
STEP_SCHEMA: Final[dict[str, Any]] = {
    "type": "object",
    "properties": {
        "command": {"enum": [*STEPS, COMMITTEE_WAIT]},
        # A value that starts with a dash would be read as an option of the command.
        "package": {"type": "string", "pattern": "^[^-]", "maxLength": 128},
        "dir": {"type": "string", "pattern": "^[^-]", "maxLength": 4096},
        **{
            name: {"type": "string", "pattern": "^[^-]", "maxLength": 128}
            for name in ("goal", "update", "role", "key", "seen")
        },
    },
    "required": ["command"],
    "additionalProperties": False,
    "description": "In place of `task_id`: a next step, as an answer's `mcp_tool` gives it. "
    "It is run and waited on. A first use's is taken only while it is open.",
}
_CONTINUES: Final = "`review continue --dir`"
_WAITS: Final = re.compile(r" (?:activity wait|road run|task show) ")
_CARRIED_ELSEWHERE: Final = frozenset({"--sentence", "--date", "--list", "--output"})
"""What a step's command says and its call need not: the first use's own words, which its goal
holds, and the file of the whole answer, which every call gives."""
_SECONDS: Final = re.compile(r"\d+(?:\.\d+)?")


def _line(
    step: Mapping[str, str], goal: Mapping[str, Any], *, for_shell: bool = False
) -> list[str]:
    """Build the step from the goal's words, escaping them only for a terminal command."""
    said = goal.get("declaration") or {}
    line = step["command"].split()
    if step["command"] == FIRST_USE:
        objective = str(said["objective"])
        line += [
            "--sentence",
            as_given(objective) if for_shell else objective,
            "--date",
            str(said["target_date"]),
        ]
        line += ["--new-research"] if said.get("scope") == NEW_RESEARCH_SCOPE else []
    for flag in ("package", "dir"):
        if value := step.get(flag):
            line += [f"--{flag}", value]
    return line


def take(
    step: Mapping[str, str],
    workspace: Path,
    deadline: float,
    environment: Mapping[str, str],
    *,
    arrived: float,
    read: Callable[[dict[str, Any]], dict[str, Any]],
    run: Callable[[list[str]], int],
    whole: list[bytes],
) -> dict[str, Any]:
    """Run one step as the calling session's own command and answer with what it printed; the
    refusal, with today's command for the person to approve, where the first use's yes does not
    cover it. ``whole`` takes the whole answer, as the command's `--output` would have saved it.
    It ends within its call's ``deadline``, counted from when that ``arrived``."""
    out, err = io.StringIO(), io.StringIO()
    call = cli_invocation.Call(Path.cwd(), {**environment}, out, err, whole=whole, typed=True)
    scope = cli_invocation.CLI_CALL.set(call.within(deadline, arrived))
    try:
        # Which goal the step is for: its own, else the session's. A read like any other's.
        asked = {"goal_id": step["goal"]} if "goal" in step else {}
        shown = read({"operation": "GOAL_SHOW", **asked})
        goal = shown.get("goal") or shown
        said = goal.get("declaration") or {}
        if not (is_first_use(said.get("kind")) and said.get("target_date")):
            return {**_refused(), **_command(step, workspace, None, deadline)}
        taken = {**step, "goal": str(goal["goal_id"])}  # so its next steps are the same goal's
        opens = step["command"] == FIRST_USE and "goal" not in step
        named_goal = [] if opens else ["--goal", taken["goal"]]
        line = _line(step, goal)
        unasked = LEAD_STEP.set(taken)
        try:
            with suppress(SystemExit):  # a line refused as unreadable has printed its answer
                run([WORKSPACE_OPTION, str(workspace), *named_goal, *line])
        finally:
            LEAD_STEP.reset(unasked)
        answer: dict[str, Any] = json.loads(out.getvalue())
        if NOT_COVERED in (answer.get("failure_code"), answer.get("refused")):
            answer = {**answer, **_command(step, workspace, goal, deadline)}
        return answer
    finally:
        cli_invocation.CLI_CALL.reset(scope)


def _refused() -> dict[str, Any]:
    return {"status": "REFUSED", "failure_code": NOT_COVERED, **refusal_words(NOT_COVERED)}


def _command(
    step: Mapping[str, str], workspace: Path, goal: Mapping[str, Any] | None, deadline: float
) -> dict[str, str]:
    """The step's command for the person to approve; none for a first use nobody has opened,
    whose words only its lead has."""
    if goal is None and step["command"] == FIRST_USE:
        return {}
    line = _line(step, goal or {}, for_shell=True)
    line += [] if step["command"] == CONTROLS else ["--max-wait", f"{deadline * 0.8:g}"]
    named = ["--goal", step["goal"]] if "goal" in step else []
    return {"next_command": join([*entry(workspace, full=True), *named, *line], shell())}


def _as_tool(command: str, workspace: Path | None) -> dict[str, Any] | None:
    """A printed command as the server's call, where it is one of the steps and the call says all
    it says; None leaves the command, for the person to approve. A first use's own is a step where
    it names its goal, whose words the call then leaves out."""
    words = split(command, shell()) or []
    pairs = [" ".join(pair) for pair in pairwise(words)]
    step = next((name for name in STEPS if name in pairs), None)
    if step is None:
        return None
    before = dict(pairwise(words[: pairs.index(step)]))
    given = {"goal": before["--goal"]} if "--goal" in before else {}
    if step == FIRST_USE and not given:
        return None
    left = [word for word in words[pairs.index(step) + 2 :] if word != "--new-research"]
    seconds = float(cli_invocation.WAIT_SECONDS)
    for flag, value in zip_longest(left[::2], left[1::2], fillvalue=""):
        if flag in {"--package", "--dir"} and value[:1] not in {"", "-"}:
            given[flag[2:]] = value
        elif flag == "--max-wait" and _SECONDS.fullmatch(value) and 0 < float(value) <= seconds:
            seconds = float(value)
        elif flag not in _CARRIED_ELSEWHERE:
            return None
    offer = _offer(step, given, seconds)
    named = before.get(WORKSPACE_OPTION)
    if named and (workspace is None or resolved_path(Path(named)) != resolved_path(workspace)):
        offer["mcp_tool"]["arguments"]["workspace"] = named
    return offer


def _offer(
    command: str, said: Mapping[str, str], seconds: float = cli_invocation.WAIT_SECONDS
) -> dict[str, Any]:
    call = {"step": {"command": command, **said}, "deadline_seconds": seconds}
    return {"mcp_tool": {"server": "alphalattice", "name": "wait_task", "arguments": call}}


def _continued(told: dict[str, Any], goal: Mapping[str, str]) -> dict[str, Any]:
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
    for ways in ("next_templates", "next_requests", "next_commands"):  # the same step said raw
        if isinstance(offered := told.get(ways), dict):
            told[ways] = {k: v for k, v in offered.items() if k != "run"} or None
    return {"continue": _offer("review continue", {**goal, "dir": str(folder)})}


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
    return {"again": _offer(step["command"], step)}


def by_server(
    answer: dict[str, Any],
    *,
    first_use: bool,
    workspace: Path | None = None,
    goal: str | None = None,
) -> dict[str, Any]:
    """The answer with each of these steps offered as the server's call in place of its command,
    for a lead in its open first use that works by the server's calls, or on Codex may only read;
    the same answer for any other. ``workspace`` and ``goal`` are those it came from."""
    held = {"goal": goal} if goal else {}
    step = LEAD_STEP.get() or ({"command": FIRST_USE, **held} if first_use else None)
    called = cli_invocation.whole_answer() is not None  # a line the server runs for a call
    if step is None or not (called or session_reads_only(cli_invocation.environment())):
        return answer
    if NOT_COVERED in (answer.get("failure_code"), answer.get("refused")):
        return answer
    told = {**answer}
    if isinstance(told.get("data"), dict):
        told["data"] = {**told["data"]}
    named = {"goal": step["goal"]} if "goal" in step else {}
    tools = _running(told, step) or _continued(told, named)
    if step["command"] == CONTROLS:  # read on the way: the first use itself goes on from here
        tools["first_use"] = _offer(FIRST_USE, named)
    if isinstance(command := told.get("next_command"), str) and (
        tool := _as_tool(command, workspace)
    ):
        if tool not in tools.values():
            tools["next"] = tool
        for part in (told, told.get("data")):
            if isinstance(part, dict) and part.get("next_command") == command:
                part["next_command"] = None
    kept = {}
    for name, command in (told.get("next_commands") or {}).items():
        if isinstance(command, str) and (tool := _as_tool(command, workspace)):
            tools[name] = tool
        else:
            kept[name] = command
    if tools:
        told["next_commands"] = kept or None
        told["next_requests"] = {**(told.get("next_requests") or {}), **tools}
    return told
