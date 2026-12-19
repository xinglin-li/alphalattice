"""Fork a recorded Claude Code step on the person's own sign-in and read the agent's next action.

A recorded lead session is resumed at one of its tool requests (the Agent SDK's resume_session_at
with fork_session), and the fork is given that request's result: the recorded text, or the
recorded text with one changed text in its place. A PreToolUse hook denies every tool request the
fork makes before it runs, so nothing executes, and asks the session to end (continue false); if
the host starts another model message past that first request anyway, the evaluator interrupts it
there, and its usage is then partial. The first request is the reading: a fork that makes a
second one is a failed reading, never a vote. The fork
starts with no MCP server and no plugin but Claude Code's built-in ones, proved before its prompt
is sent and again at its init, and refuses by name otherwise. Each arm repeats N times; the
report names each arm's actions with their agreement, seconds and usage.

Each fork runs in its own child process whose environment carries no ANTHROPIC_* variable and none
of a calling Claude Code session's, so it runs on the sign-in alone and reaches no model API. The
process-tree owner runs it and, at its deadline, ends and reaps the whole tree (Claude Code
included) before the call cleans up. Both destinations are run-owned and resolved before anything
is created or copied. The output is a new folder inside an active run allocation. The working
folder is that allocation's own folder under the fresh root the caller names, outside every
repository, and holds only the recorded session's agent files. Each fork's session is kept from
its init, so its transcript is moved into the output when the call ends, whether the fork
finished, failed or timed out; the working folder is then removed.

Run from the checkout with the flywheel group:
PYTHONPATH=src uv run --group flywheel python -m devtools.evaluation.step_fork evaluate \
    REQUEST OUT --fresh-root FRESH
REQUEST is a JSON object: transcript, at (the tool request's uuid), change ([old, new]), repeats
and, when the recorded folder is gone, agent_files (a folder holding its agent files). OUT is a new
folder inside an active run allocation. FRESH is the folder outside every repository where each
run allocation's working folders sit.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shlex
import shutil
import statistics
import subprocess
import sys
import time
from collections import Counter
from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

from alphalattice.capabilities.domain_contracts import spawn
from devtools.evaluation.real_use import ALLOCATION, export_name, require_outside_repository
from devtools.evaluation.request_replay import RUN_NOT_OWNED, owned_folder, workshop_run_root

ARMS = ("recorded", "changed")
FORK_BUDGET = 24
FORK_SECONDS = 300
AGENT_FILES = (".claude/agents", ".claude/skills", ".agents/skills", "AGENTS.md", "CLAUDE.md")
DROPPED_VARIABLES = ("ANTHROPIC_", "CLAUDE")  # a model API's, or a calling Claude Code session's
LOGIN_VARIABLE = "CLAUDE_CONFIG_DIR"  # where the sign-in lives, kept so the fork finds it
DENY_REASON = "step evaluator: the first tool request is read, never run"
SOURCE_ROOT = Path(__file__).resolve().parents[2]
OWN_CODE = re.compile(r"step_fork\.[a-z_]+: [\w, ]+")  # the child's named refusal, names only
OPERATORS = ";&|"  # what joins a shell command's parts; its action is the first part that runs
ASSIGNED = re.compile(r"[A-Za-z_]\w*=")
EXECUTABLE = re.compile(r"(?:^|[/\\])alphalattice(?:\.exe)?$", re.IGNORECASE)
VERB_WORD = re.compile(r"[a-z][\w-]*")
# A background task's completion as the host delivers it into the conversation, read from its start.
NOTICE = re.compile(
    r"<task-notification>\s*<task-id>[^<]*</task-id>\s*<tool-use-id>([^<]+)</tool-use-id>"
    r".*?<status>([a-z_]+)</status>",
    re.DOTALL,
)
CLOSED = frozenset({"completed", "failed", "killed", "stopped", "cancelled"})

type Record = dict[str, Any]
type Runner = Callable[[Record, Path], Record]


class StepRefused(ValueError):
    """A step the evaluator cannot fork faithfully, named with its recovery."""


@dataclass(frozen=True)
class Step:
    """One recorded tool request, its recorded result and the agent's next recorded action."""

    transcript: Path
    at: str
    tool_use_id: str
    recorded: str
    is_error: bool
    model: str
    effort: str | None
    folder: Path
    recorded_next: Record | None
    restored_cost_usd: float


def transcript_rows(transcript: Path) -> list[Record]:
    """A Claude Code session transcript's rows, named by the session the file is named for; a
    host's stream output, which no session resumes, is refused."""
    try:
        lines = transcript.read_text(encoding="utf-8").splitlines()
        rows = [json.loads(line) for line in lines if line.strip()]
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise StepRefused(
            f"step_fork.transcript_unreadable: {transcript}: {type(error).__name__}; "
            "name a lead session's .jsonl transcript"
        ) from error
    if not any(row.get("sessionId") == transcript.stem for row in rows):
        raise StepRefused(
            f"step_fork.not_a_session_transcript: no row of {transcript.name} names session "
            f"{transcript.stem}; name the session's own transcript in Claude Code's projects folder"
        )
    return rows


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


def read_step(transcript: Path, at: str) -> Step:
    """Read the tool request ``at`` of a lead transcript, refusing a fork-point hazard by name."""
    rows = transcript_rows(transcript)
    if any(row.get("isSidechain") or row.get("agentId") for row in rows):
        raise StepRefused(
            "step_fork.subagent_transcript: a subagent's transcript does not resume; "
            "fork a step of its lead session"
        )
    index = next((i for i, row in enumerate(rows) if row.get("uuid") == at), None)
    if index is None:
        raise StepRefused(f"step_fork.step_absent: no row {at} in {transcript.name}")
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
    content = block.get("content")
    recorded = (
        content
        if isinstance(content, str)
        else "\n".join(part.get("text", "") for part in content or [])
    )
    following = (use for row in rows[index + 1 :] for use in tool_uses(row))
    first = next(following, None)
    folders = [row["cwd"] for row in rows if row.get("cwd")]
    costs = [row["totalCostUSD"] for row in rows if row.get("type") == "cost-state"]
    return Step(
        transcript=transcript,
        at=at,
        tool_use_id=uses[0]["id"],
        recorded=recorded,
        is_error=bool(block.get("is_error")),
        model=rows[index]["message"]["model"],
        effort=rows[index].get("effort"),
        folder=Path(folders[0]) if folders else transcript.parent,
        recorded_next=None if first is None else {"tool": first["name"], "input": first["input"]},
        restored_cost_usd=float(costs[-1]) if costs else 0.0,
    )


def changed_text(step: Step, old: str, new: str) -> str:
    """The step's recorded result with ``old`` replaced by ``new`` wherever it appears."""
    if not old or old not in step.recorded:
        raise StepRefused(
            "step_fork.change_absent: the changed text's original is not in the step's result"
        )
    return step.recorded.replace(old, new)


def action(request: Record | None) -> str:
    """The action a tool request names: its subagent, its CLI verb or command, or its tool."""
    if not request:
        return "none"
    tool, data = request["tool"], request.get("input") or {}
    if tool == "Agent":
        return f"Agent:{data.get('subagent_type')}"
    if tool in ("Bash", "PowerShell"):
        return f"{tool}:{_command_action(str(data.get('command', '')))}"
    return str(tool)


def _command_action(command: str) -> str:
    """The first part of a shell command that runs, past cd and assignments: the CLI and its verb
    after the global options (each takes a value), or the command's first word."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=OPERATORS)
    lexer.whitespace_split = True
    try:
        tokens = [*lexer, OPERATORS[0]]
    except ValueError:  # an unclosed quote: read the words as written
        tokens = [*command.split(), OPERATORS[0]]
    aliases: dict[str, str] = {}
    words: list[str] = []
    for token in tokens:
        if token.strip(OPERATORS):
            words.append(token)
            continue
        while words and ASSIGNED.match(words[0]):
            name, _, value = words.pop(0).partition("=")
            aliases[name] = value
        if words and words[0] != "cd":
            program = aliases.get(words[0].removeprefix("$").strip("{}"), words[0])
            if not EXECUTABLE.search(program):
                return words[0]
            rest = words[1:]
            while rest and rest[0].startswith("--"):
                rest = rest[1:] if "=" in rest[0] else rest[2:]
            verb = []
            for word in rest[:2]:
                if not VERB_WORD.fullmatch(word):
                    break
                verb.append(word)
            return " ".join(["alphalattice", *verb])
        words = []
    return ""


def _dropped(name: str) -> bool:
    return name.upper().startswith(DROPPED_VARIABLES) and name.upper() != LOGIN_VARIABLE


def fork_environment(environ: Mapping[str, str]) -> dict[str, str]:
    """The child's environment: no model API variable and none of a calling session's."""
    kept = {name: value for name, value in environ.items() if not _dropped(name)}
    return kept | {"PYTHONPATH": str(SOURCE_ROOT)}


def _agent_files(agent_files: Path) -> list[str]:
    present = [name for name in AGENT_FILES if (agent_files / name).exists()]
    if not present:
        raise StepRefused(
            f"step_fork.agent_files_absent: {agent_files} holds none of {', '.join(AGENT_FILES)}; "
            "name the folder holding the recorded session's agent files"
        )
    return present


def owned_destinations(out: Path, fresh_root: Path) -> tuple[Path, Path]:
    """The output, a new folder inside an active run allocation, and the working folder, that
    allocation's own fresh-export folder: both resolved, and refused by name, before anything is
    created or copied."""
    out = out.absolute()
    run = next((folder for folder in out.parents if ALLOCATION.fullmatch(folder.name)), None)
    if run is None:
        raise SystemExit(RUN_NOT_OWNED)
    owned = owned_folder(run, out.relative_to(run).as_posix(), workshop_run_root(run))
    if owned.exists():
        raise StepRefused(f"step_fork.output_exists: {owned}; name a new output folder")
    try:
        folder = fresh_root.resolve() / export_name("step-fork", owned)
        require_outside_repository(folder.parent)
    except ValueError as error:
        raise StepRefused(f"step_fork.folder_not_owned: {error}") from None
    if folder.exists():
        raise StepRefused(f"step_fork.folder_exists: {folder}; name a new output folder")
    return owned, folder


def _prepare(folder: Path, agent_files: Path, present: list[str]) -> None:
    """Create the call's own working folder, new, holding only the agent files."""
    folder.mkdir()
    for name in present:
        source, target = agent_files / name, folder / name
        if source.is_dir():
            shutil.copytree(source, target)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)


def _arm(step: Step, arm: str, forks: list[Record]) -> Record:
    """An arm's readings; a refused fork, a continuation included, reads as refused and agrees
    with none, though its seconds and usage still count."""
    actions = [
        "refused" if fork.get("refused") else action(fork.get("first_request")) for fork in forks
    ]
    readings = [found for found in actions if found != "refused"]
    modal, count = Counter(readings).most_common(1)[0] if readings else ("none", 0)
    results = [fork["result"] for fork in forks if fork.get("result")]
    usage = [result.get("usage") or {} for result in results]
    seconds = [fork["wall_seconds"] for fork in forks]
    return {
        "arm": arm,
        "forks": len(forks),
        "refused": [fork["refused"] for fork in forks if fork.get("refused")],
        "actions": actions,
        "first_requests": [fork.get("first_request") for fork in forks],
        "modal": modal,
        "agreement": f"{count}/{len(forks)}",
        "matches_recorded": sum(a == action(step.recorded_next) for a in readings),
        "requests": [fork.get("requests") for fork in forks],
        "seconds": seconds,
        "seconds_median": statistics.median(seconds) if seconds else None,
        "cache_write_tokens": [u.get("cache_creation_input_tokens") for u in usage],
        "cache_read_tokens": [u.get("cache_read_input_tokens") for u in usage],
        "output_tokens": [u.get("output_tokens") for u in usage],
        "own_cost_usd": [
            round(cost, 4) for fork in forks if (cost := own_cost(step, fork)) is not None
        ],
        "fork_sessions": [fork.get("fork_session") for fork in forks],
    }


def own_cost(step: Step, fork: Record) -> float | None:
    """What one fork spent past the restored session's cost, from its result: 0 for a fork that
    never started a session, and unknown (None) for one that started a session and has no cost,
    such as a fork stopped at its deadline."""
    total = (fork.get("result") or {}).get("total_cost_usd")
    if total is not None:
        return float(total) - step.restored_cost_usd
    return None if fork.get("fork_session") else 0.0


def _keep_transcripts(forks: list[Record], projects: Path, out: Path, original: str) -> list[str]:
    """Move each fork's own transcript (and its session folder) out of Claude Code's projects
    folder, never the recorded session's; an unreadable projects folder raises, never reads as
    empty."""
    with os.scandir(projects) as entries:
        folders = [Path(entry.path) for entry in entries if entry.is_dir()]
    kept, missing = out / "transcripts", []
    for session in (fork.get("fork_session") for fork in forks):
        found = [f / f"{session}.jsonl" for f in folders if (f / f"{session}.jsonl").is_file()]
        if not session or session == original or not found:
            missing.append(str(session))
            continue
        kept.mkdir(parents=True, exist_ok=True)
        for path in (found[0], found[0].with_suffix("")):
            if path.exists():
                shutil.move(path, kept / path.name)
        with os.scandir(found[0].parent) as left:
            empty = next(left, None) is None
        if empty:
            found[0].parent.rmdir()
    return missing


def run_child(request: Record, record: Path) -> Record:
    """Run one fork as the evaluator's child, through the process-tree owner."""
    path = record.with_suffix(".request.json")
    path.write_text(json.dumps(request, ensure_ascii=False), encoding="utf-8")
    command = [
        sys.executable,
        "-m",
        "devtools.evaluation.step_fork",
        "fork",
        str(path),
        str(record),
    ]
    return run_owned_child(command, record, FORK_SECONDS)


def run_owned_child(command: list[str], record: Path, seconds: float) -> Record:
    """Run a fork child with the fork environment through the process-tree owner, which at the
    deadline ends and reaps its whole tree, Claude Code included, before this returns: cleanup
    and transcript moves start only after the tree has exited."""
    started = time.monotonic()
    try:
        done = spawn.run(
            command,
            env=fork_environment(os.environ),
            capture_output=True,
            text=True,
            errors="replace",
            timeout=seconds,
            check=False,
        )
    except subprocess.TimeoutExpired:
        why = f"step_fork.fork_timeout: over {seconds} s"
        return {"refused": why} | _owned_session(record) | _elapsed(started)
    if record.is_file():
        result: Record = json.loads(record.read_text(encoding="utf-8"))
        return result
    # A trace keeps allowlisted fields only: the exit code and the child's own named refusal.
    named = [line for line in done.stderr.splitlines() if OWN_CODE.fullmatch(line.strip())]
    why = f"step_fork.fork_failed: exit {done.returncode}" + (
        f"; {named[-1].strip()}" if named else ""
    )
    return {"refused": why} | _owned_session(record) | _elapsed(started)


def _owned_session(record: Path) -> Record:
    """The fork's session as its child wrote it at init, so a fork that ends early is still
    closed."""
    handle = record.with_suffix(".session")
    return {"fork_session": handle.read_text(encoding="utf-8").strip()} if handle.is_file() else {}


def _elapsed(started: float) -> Record:
    return {"wall_seconds": round(time.monotonic() - started, 3)}


def evaluate(
    request: Record,
    out: Path,
    *,
    runner: Runner,
    fresh_root: Path,
    config_dir: Path | None = None,
    dollars: float | None = None,
) -> Record:
    """Fork the request's step N times per arm and report each arm's actions and agreement.

    With ``dollars``, each fork's own cost is read from its result before the next starts, and
    the call starts no fork once its forks have spent that much, nor after a fork that started a
    session and has no cost, since what it spent is unknown."""
    repeats = int(request["repeats"])
    if not 1 <= repeats * len(ARMS) <= FORK_BUDGET:
        raise StepRefused(
            f"step_fork.over_budget: {repeats} repeats make {repeats * len(ARMS)} forks; "
            f"a call makes 2 to {FORK_BUDGET}"
        )
    step = read_step(Path(request["transcript"]), request["at"])
    old, new = request["change"]
    texts = {"recorded": step.recorded, "changed": changed_text(step, old, new)}
    present = _agent_files(Path(request.get("agent_files") or step.folder))
    out, folder = owned_destinations(out, fresh_root)
    out.mkdir(parents=True)
    copy = out / "recorded" / step.transcript.name
    copy.parent.mkdir()
    shutil.copy2(step.transcript, copy)
    (out / "forks").mkdir()
    _prepare(folder, Path(request.get("agent_files") or step.folder), present)
    forks: dict[str, list[Record]] = {arm: [] for arm in ARMS}
    spent, capped = 0.0, False
    unknown: list[str] = []  # forks that started a session and have no cost
    try:
        for repeat in range(1, repeats + 1):
            for arm in ARMS:
                if capped := dollars is not None and spent >= dollars:
                    break
                fork_request = {
                    "transcript": str(copy),
                    "at": step.at,
                    "tool_use_id": step.tool_use_id,
                    "text": texts[arm],
                    "is_error": step.is_error,
                    "model": step.model,
                    "effort": step.effort,
                    "folder": str(folder),
                }
                record = out / "forks" / f"{arm}-{repeat}.json"
                forks[arm].append(runner(fork_request, record) | {"arm": arm, "repeat": repeat})
                if (cost := own_cost(step, forks[arm][-1])) is None:
                    unknown.append(record.stem)
                    capped = dollars is not None
                    if capped:
                        break
                else:
                    spent += cost
            if capped:
                break
    finally:
        shutil.rmtree(folder, ignore_errors=True)
        home = config_dir or Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
        every = [fork for arm in ARMS for fork in forks[arm]]
        missing = _keep_transcripts(every, home / "projects", out, step.transcript.stem)
    arms = {arm: _arm(step, arm, forks[arm]) for arm in ARMS}
    return {
        "transcript": str(step.transcript),
        "at": step.at,
        "model": step.model,
        "effort": step.effort,
        "fork_folder": str(folder),
        "recorded_next": action(step.recorded_next),
        "change": {"places": step.recorded.count(old)},
        "arms": arms,
        "changed_moves_modal": arms["changed"]["modal"] != arms["recorded"]["modal"],
        "own_cost_usd": spent,
        "costs_unknown": unknown,
        "stopped_at_dollars": capped,
        "transcripts_missing": missing,
    }


async def _fork(
    request: Record, requests: list[Record], started: float, own: Callable[[str], object]
) -> Record:
    from claude_agent_sdk import (  # lazy: the flywheel group's, in the fork child only
        AssistantMessage,
        ClaudeAgentOptions,
        ClaudeSDKClient,
        HookMatcher,
        ResultMessage,
        SystemMessage,
    )

    async def deny(data: Record, tool_use_id: str | None, _context: object) -> Record:
        requests.append(
            {
                "tool": data.get("tool_name"),
                "input": data.get("tool_input"),
                "tool_use_id": tool_use_id or data.get("tool_use_id"),
                "seconds": round(time.monotonic() - started, 3),
            }
        )
        return {
            "continue_": False,
            "stopReason": DENY_REASON,
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": DENY_REASON,
            },
        }

    async def first_input() -> AsyncIterator[Record]:
        result = {
            "type": "tool_result",
            "tool_use_id": request["tool_use_id"],
            "content": request["text"],
            "is_error": request["is_error"],
        }
        message = {"role": "user", "content": [result]}
        yield {"type": "user", "message": message, "parent_tool_use_id": None, "session_id": ""}

    options = ClaudeAgentOptions(
        resume=request["transcript"],
        resume_session_at=request["at"],
        fork_session=True,
        model=request["model"],
        effort=request["effort"],
        cwd=request["folder"],
        setting_sources=["project"],
        mcp_servers={},
        strict_mcp_config=True,
        plugins=[],
        max_turns=2,
        hooks={"PreToolUse": [HookMatcher(matcher=None, hooks=[deny])]},
    )
    outcome: Record = {"fork_session": None, "result": None}
    async with ClaudeSDKClient(options=options) as client:
        servers = (await client.get_mcp_status()).get("mcpServers") or []
        if servers:  # before the prompt is sent: no model turn has started
            names = ", ".join(sorted(str(server.get("name")) for server in servers))
            return outcome | {"refused": f"step_fork.extension_attached: MCP {names}"}
        await client.query(first_input())
        owners: dict[str, str] = {}  # each tool request's model message
        async for message in client.receive_response():
            if isinstance(message, AssistantMessage):
                first = requests[0]["tool_use_id"] if requests else None
                if not outcome.get("interrupted") and beyond_first_request(
                    owners, first, message.message_id
                ):  # the host goes on past the deny's stop: end it at the boundary
                    outcome["interrupted"] = True
                    await client.interrupt()
                owners |= {
                    block.id: message.message_id or ""
                    for block in message.content
                    if isinstance(getattr(block, "id", None), str)
                }
            if isinstance(message, SystemMessage) and message.subtype == "init":
                outcome["fork_session"] = message.data.get("session_id")
                own(str(outcome["fork_session"]))
                if attached := extensions_attached(message.data):
                    outcome["refused"] = f"step_fork.extension_attached: {', '.join(attached)}"
                    outcome["interrupted"] = True
                    await client.interrupt()
            if isinstance(message, ResultMessage):
                outcome["result"] = {
                    "subtype": message.subtype,
                    "is_error": message.is_error,
                    "num_turns": message.num_turns,
                    "duration_ms": message.duration_ms,
                    "total_cost_usd": message.total_cost_usd,
                    "usage": message.usage,  # partial when the fork was interrupted
                }
                outcome["fork_session"] = outcome["fork_session"] or message.session_id
    for made in requests:  # the model message each request came from
        made["message"] = owners.get(str(made.get("tool_use_id")))
    return outcome


def beyond_first_request(owners: Mapping[str, str], first: str | None, message: str | None) -> bool:
    """Whether a model message starts past the fork's first request: one other than the message
    that made it, once that request is known."""
    return first is not None and first in owners and message != owners[first]


def extensions_attached(init: Record) -> list[str]:
    """The MCP servers and plugins a fork's init names beyond Claude Code's own built-in plugins
    (path "builtin", shipped inside the host like its tools); a fork starts with none."""
    return [
        *(f"MCP {item.get('name')}" for item in init.get("mcp_servers") or []),
        *(
            f"plugin {item.get('name')}"
            for item in init.get("plugins") or []
            if item.get("path") != "builtin"
        ),
    ]


def fork_reading(outcome: Record, requests: list[Record]) -> Record:
    """A fork's reading is its first request and any made beside it in the same model message;
    a request from a later message, or from one not known, voids the reading."""
    refused = outcome.get("refused")
    first = requests[0].get("message") if requests else None
    later = [made for made in requests[1:] if first is None or made.get("message") != first]
    if outcome.get("interrupted") and not refused:  # stopped on a later model message
        refused = (
            "step_fork.continued_past_first_request: the host started a later model message; "
            "the reading is void"
        )
    if later and not refused:
        refused = (
            f"step_fork.continued_past_first_request: {len(later)} later of "
            f"{len(requests)} requests; the reading is void"
        )
    return outcome | {
        "refused": refused,
        "first_request": requests[0] if requests else None,
        "requests": len(requests),
    }


def fork_refusal(error: Exception) -> str:
    """A fork that cannot resume, kept by its error's type and exit code alone: never its text,
    which may carry the child's output."""
    code = getattr(error, "exit_code", None)
    return f"step_fork.fork_refused: {type(error).__name__}" + (
        f" exit {code}" if isinstance(code, int) else ""
    )


def fork(request_file: Path, record: Path) -> None:
    """The child: one fork, whose first tool request is recorded and denied before it runs."""
    present = [name for name in os.environ if _dropped(name)]
    if present:
        raise SystemExit(f"step_fork.environment_not_clean: {', '.join(sorted(present))}")
    request = json.loads(request_file.read_text(encoding="utf-8"))
    started, requests, handle = time.monotonic(), [], record.with_suffix(".session")
    try:
        own = partial(Path.write_text, handle, encoding="utf-8")  # the parent's handle, at init
        outcome = asyncio.run(_fork(request, requests, started, own))
    except Exception as error:  # a fork that cannot resume is a reading, kept by name
        outcome = {"refused": fork_refusal(error)} | _owned_session(record)
    outcome = fork_reading(outcome, requests) | _elapsed(started)
    record.write_text(json.dumps(outcome, indent=1, ensure_ascii=False), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    """Evaluate one step from a request file, or run one fork as the evaluator's child."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    evaluating = commands.add_parser("evaluate", help="fork one step N times per arm")
    evaluating.add_argument("request", type=Path)
    evaluating.add_argument("out", type=Path)
    evaluating.add_argument(
        "--fresh-root", type=Path, required=True, help="where each run's working folders sit"
    )
    forking = commands.add_parser("fork", help="the evaluator's child: one fork")
    forking.add_argument("request", type=Path)
    forking.add_argument("record", type=Path)
    arguments = parser.parse_args(argv)
    if arguments.command == "fork":
        fork(arguments.request, arguments.record)
        return 0
    try:
        request = json.loads(arguments.request.read_text(encoding="utf-8"))
        report = evaluate(request, arguments.out, runner=run_child, fresh_root=arguments.fresh_root)
    except StepRefused as refusal:
        print(refusal, file=sys.stderr)
        return 2
    (arguments.out / "step-fork-report.json").write_text(
        json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8"
    )
    print(json.dumps({arm: report["arms"][arm]["actions"] for arm in ARMS}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
