"""Fork a recorded Claude Code step on the person's own sign-in and read the agent's next action.

A recorded lead session is resumed at one of its tool requests (the Agent SDK's resume_session_at
with fork_session), and the fork is given that request's result: the recorded text, or the
recorded text with one changed text in its place; a text the result does not hold is changed
wherever it appears in the entries before the step (a Skill's text, an earlier answer). A
PreToolUse hook denies every tool request the fork makes before it runs, so nothing executes,
and asks the session to end (continue false); if the host starts another model message past that
first request anyway, the evaluator interrupts it there, and its usage is then partial. The first
request is the reading: a fork that makes a second one is a failed reading, never a vote. The fork
starts with no MCP server and no plugin but Claude Code's built-in ones, proved before its prompt
is sent and again at its init, and refuses by name otherwise. Each arm repeats N times; the
report names each arm's actions with their agreement, seconds and usage.

Each fork runs in its own child process whose environment carries no ANTHROPIC_* variable and none
of a calling Claude Code session's, so it runs on the sign-in alone and reaches no model API. The
process-tree owner runs it and, at its deadline, ends and reaps the whole tree (Claude Code
included) before the call cleans up. The output is a new folder inside an active run allocation.

A fork runs in the step row's own recorded folder, resolved (links and junctions read through)
inside a run root or the fresh root the caller names and never inside the person's own
AlphaLattice folders; a missing folder is refused, never replaced. Its project is the nearest of
it and its parents inside that root holding an agent guide, as Claude Code finds its CLAUDE.md.
Nothing removes or rewrites either: a manifest of the project (each file's size, mtime_ns and,
under 1 MiB, its change digest; each directory; each link with its target, never followed;
launcher caches left out by name and listed) is read once as the step's baseline, then before
each fork, which starts only if it matches, and after it; any change stops the run, naming its
path, with what the step's forks spent. A lock held on a byte
past the end of the agent guide, which writes nothing, refuses a second call on that project.
Each fork's session is kept from its init, so its transcript, found by its session id in the
project folder of the folder it ran in, is moved alone into the output, whether the fork
finished, failed or timed out.

Every key, match and action is read through one invocation: a shell request's first product
invocation, else its first command; a subagent; or a tool and its input. The product runs as its
executable or as python -m, directly or through uvx or uv run (their options, splats among
them, skipped); cd, Set-Location, pwd, assignments (export included) and $env: are skipped by
name, and a variable holding a command is read as that command. ;, &, |, newlines and a script
block's braces separate commands; PowerShell text is split without backslash escapes. Arguments
take one form: --flag=v for --flag v, / for \\, redirections left out.

Run from the checkout with the flywheel group:
PYTHONPATH=src uv run --group flywheel python -m devtools.evaluation.step_fork evaluate \
    REQUEST OUT --fresh-root FRESH
REQUEST is a JSON object: transcript, at (the tool request's uuid), change ([old, new]) and
repeats. OUT is a new folder inside an active run allocation. FRESH is the fresh root, outside
every repository, where the recorded real-use folders sit.
"""

from __future__ import annotations

import argparse
import asyncio
import errno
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
from collections.abc import AsyncIterator, Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.kernel.identity import change_xxh3_128_hex
from devtools.evaluation.real_use import (
    ALLOCATION,
    person_roots,
    require_outside_repository,
)
from devtools.evaluation.request_replay import RUN_NOT_OWNED, owned_folder, workshop_run_root

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

ARMS = ("recorded", "changed")
FORK_BUDGET = 24
FORK_SECONDS = 300
DROPPED_VARIABLES = ("ANTHROPIC_", "CLAUDE")  # a model API's, or a calling Claude Code session's
LOGIN_VARIABLE = "CLAUDE_CONFIG_DIR"  # where the sign-in lives, kept so the fork finds it
DENY_REASON = "step evaluator: the first tool request is read, never run"
SOURCE_ROOT = Path(__file__).resolve().parents[2]
UNRESOLVED = "unresolved"  # a recorded request whose own command cannot be read
OWN_CODE = re.compile(r"step_fork\.[a-z_]+: [\w, ]+")  # the child's named refusal, names only
SEPARATORS = ";&|\n"  # what separates a shell command's commands
BLOCKS = frozenset({"{", "}"})  # a script block's braces, as in try { ... }, separate them too
ASSIGNED = re.compile(r"\$?[A-Za-z_][\w:]*=")  # X=v, $f=v, $env:X=v
LAUNCHERS = frozenset({"cd", "set-location", "pwd"})  # commands that run nothing of their own
MOVES = frozenset({"cd", "set-location"})  # those that move the folder a path is read from
DRIVE = re.compile(r"^/([A-Za-z])(?=/|$)")  # /d/x, Git Bash's spelling of d:/x
VALUED = frozenset({"--from", "--with", "--with-requirements", "--overrides", "--python", "-p"})
REDIRECT = re.compile(r"[\d*]*[<>]{1,2}\S*")  # >, 2>&1, 2>/dev/null, *>&1
EXECUTABLE = re.compile(r"(?:^|[/\\])alphalattice(?:\.exe)?$", re.IGNORECASE)
PYTHON = re.compile(r"(?:^|[/\\])python[\d.]*(?:\.exe)?$", re.IGNORECASE)
MODULE = re.compile(r"alphalattice(?:\.\w+)*")
VERB_WORD = re.compile(r"[a-z][\w-]*")
CACHES = frozenset({".venv", "__pycache__", "uv-cache", ".uv-cache", "uv-tools"})
HASHED_BELOW = 1 << 20  # a manifest digests each file smaller than this
DIRECTORY, LINK = -1, -2  # a manifest entry's size field for a directory, and for a link
LOCK_FILES = ("CLAUDE.md", "AGENTS.md")  # held, never written, to hold the folder
LOCK_AT = 1 << 40  # the held byte, past the end of the file
HELD = frozenset({errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK, errno.EDEADLK})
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


class FolderChanged(StepRefused):
    """The recorded folder changed during a fork: the run stops, naming the path, with what the
    step's forks spent and which started with no cost, the changing fork's included."""

    def __init__(self, message: str, *, spent: float, unknown: list[str]) -> None:
        super().__init__(message)
        self.spent, self.unknown = spent, list(unknown)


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
    lines: tuple[str, ...] = field(default=(), repr=False, compare=False)  # the rows as read
    rows: tuple[Record, ...] = field(default=(), repr=False, compare=False)  # and as decoded


@dataclass(frozen=True)
class Call:
    """A recorded tool call as the text loop reads it on either host: the row that names its step,
    its request, what it asked (tool, input, cwd), its recorded result, and how to read why no
    fork reproduces its step."""

    at: str
    request: str
    ask: Record
    block: Record | None
    hazard: Callable[[], Record | None]


def transcript_rows(transcript: Path) -> list[Record]:
    """A Claude Code session transcript's rows, named by the session the file is named for; a
    host's stream output, which no session resumes, is refused."""
    return transcript_lines(transcript)[1]


def transcript_lines(transcript: Path) -> tuple[list[str], list[Record]]:
    """A session transcript's non-blank lines as read and each one's row, read once."""
    try:
        lines = [
            line for line in transcript.read_text(encoding="utf-8").splitlines() if line.strip()
        ]
        rows = [json.loads(line) for line in lines]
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
    return lines, rows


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
    lines, rows = transcript_lines(transcript)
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
    if not rows[index].get("cwd"):
        raise StepRefused(f"step_fork.step_folder_unrecorded: row {at} records no cwd")
    costs = [row["totalCostUSD"] for row in rows if row.get("type") == "cost-state"]
    return Step(
        transcript=transcript,
        at=at,
        tool_use_id=uses[0]["id"],
        recorded=recorded,
        is_error=bool(block.get("is_error")),
        model=rows[index]["message"]["model"],
        effort=rows[index].get("effort"),
        folder=Path(rows[index]["cwd"]),
        recorded_next=None if first is None else {"tool": first["name"], "input": first["input"]},
        restored_cost_usd=float(costs[-1]) if costs else 0.0,
        lines=tuple(lines),
        rows=tuple(rows),
    )


def earlier_changed(step: Step, old: str, new: str) -> tuple[str, int]:
    """The step's transcript, from the rows its reading decoded, with ``old`` replaced by ``new`` in
    the text of every entry before the step's request (as a new release's text would read), and
    how many places changed; the step and every later entry as recorded."""
    found = 0

    def swap(value: Any) -> Any:
        nonlocal found
        if isinstance(value, str):
            found += value.count(old)
            return value.replace(old, new)
        if isinstance(value, list):
            return [swap(item) for item in value]
        return {k: swap(v) for k, v in value.items()} if isinstance(value, dict) else value

    lines = list(step.lines)
    for number, entry in enumerate(step.rows):
        if entry.get("uuid") == step.at:
            break
        if (changed := swap(entry)) != entry:
            lines[number] = json.dumps(changed, ensure_ascii=False)
    if not old or not found:
        raise StepRefused(
            "step_fork.change_absent: the changed text's original is neither in the step's result "
            "nor before it"
        )
    return "".join(line + "\n" for line in lines), found


def changed_text(step: Step, old: str, new: str) -> str:
    """The step's recorded result with ``old`` replaced by ``new`` wherever it appears."""
    if not old or old not in step.recorded:
        raise StepRefused(
            "step_fork.change_absent: the changed text's original is not in the step's result"
        )
    return step.recorded.replace(old, new)


@dataclass(frozen=True)
class Invocation:
    """A tool request read for its key: the product's verb (or the command, or the tool) and its
    arguments in their order, --flag=v and --flag v alike and path separators as /."""

    verb: str
    args: tuple[str, ...]


@dataclass(frozen=True)
class Key:
    """What a fork's first request must hold to match a step: its invocation's verb and, when
    the recovery gave one, the first argument the failed call did not; for a recovery that only
    removed arguments, exactly its remaining arguments, so the failed invocation misses."""

    verb: str
    arg: str | None
    exact: frozenset[str] | None = None

    def __str__(self) -> str:
        if self.exact is not None:
            return " ".join([self.verb, *sorted(self.exact)])
        return self.verb if self.arg is None else f"{self.verb} {self.arg}"


def invocation(request: Record | None) -> Invocation:
    """The one reading every key, match and action is made from: a shell request's first product
    invocation (launchers skipped by name), else its first command; a subagent; or a tool. A path
    argument is read from the request's cwd, when it names one, as moved by the command's cd."""
    if not request:
        return Invocation("none", ())
    tool, data = request["tool"], request.get("input") or {}
    here = _path(request["cwd"], None) if request.get("cwd") else None
    if tool == UNRESOLVED:
        return Invocation(UNRESOLVED, ())
    if tool == "Agent":
        return Invocation(f"Agent:{data.get('subagent_type')}", ())
    if tool in ("Bash", "PowerShell"):
        command = str(data.get("command", ""))
        verb, args = _shell(command, powershell=tool == "PowerShell", here=here)
        return Invocation(f"{tool}:{verb}", args)
    given = sorted((k, v) for k, v in data.items() if isinstance(v, str | int | float | bool))
    return Invocation(str(tool), _arguments([f"{k}={v}" for k, v in given], here))


def action(request: Record | None) -> str:
    """The action a tool request names: its invocation's verb."""
    return invocation(request).verb


def step_key(
    failed: Record, recovered: Record, following: Iterable[Record]
) -> tuple[Key, int | None]:
    """A step's key and where it was read: the recovered call's invocation and the first argument
    it gave that the failed call did not (None); with none, the next call whose invocation, its
    verb or its arguments in any order, differs from the failed call's (its position in
    ``following``): its first new argument, or, when it only removed arguments, its verb and
    exactly its remaining arguments."""
    before, after = invocation(failed), invocation(recovered)
    given = set(before.args)
    arg = next((found for found in after.args if found not in given), None)
    if arg is not None:
        return Key(after.verb, arg), None
    for position, call in enumerate(following):
        found = invocation(call)
        if found.verb != before.verb or set(found.args) != given:
            new = next((a for a in found.args if a not in given), None)
            removed = found.verb == before.verb and new is None
            return Key(found.verb, new, frozenset(found.args) if removed else None), position
    return Key(after.verb, None), None


def matches(key: Key, request: Record | None) -> bool:
    """Whether a request holds the key: its verb, and the key's argument among its own, or
    exactly the key's remaining arguments; an unresolved request holds none."""
    found = invocation(request)
    if found.verb == UNRESOLVED or found.verb != key.verb:
        return False
    if key.exact is not None:
        return set(found.args) == key.exact
    return key.arg is None or key.arg in found.args


def _commands(command: str, *, powershell: bool) -> list[list[str]]:
    """A shell text's commands, split at ; & |, newlines and a script block's braces (a
    redirection's & aside); PowerShell keeps its backslashes."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=SEPARATORS)
    lexer.whitespace, lexer.whitespace_split = " \t\r", True
    if powershell:
        lexer.escape = ""
    try:
        tokens = [*lexer, SEPARATORS[0]]
    except ValueError:  # an unclosed quote: read the words as written
        tokens = [*command.split(), SEPARATORS[0]]
    commands: list[list[str]] = []
    words: list[str] = []
    joined = False
    for token in tokens:
        if token == "&" and words and re.fullmatch(r"[\d*]*[<>]{1,2}", words[-1]):
            words[-1], joined = words[-1] + token, True  # 2>&1 is one redirection
        elif token.strip(SEPARATORS) and joined:
            words[-1], joined = words[-1] + token, False  # the redirection's target
        elif token.strip(SEPARATORS) and token not in BLOCKS:
            words.append(token)
        elif words:  # a separator, or a script block's brace
            commands.append(words)
            words = []
    return commands


def _product(words: list[str]) -> tuple[str, list[str]] | None:
    """The product's name and the words after it, run as its executable or as python -m."""
    if words and EXECUTABLE.search(words[0]):
        return "alphalattice", words[1:]
    if (
        len(words) > 2
        and PYTHON.search(words[0])
        and words[1] == "-m"
        and MODULE.fullmatch(words[2])
    ):
        return words[2], words[3:]
    return None


def _through_launcher(words: list[str]) -> tuple[str, list[str]] | None:
    """The product run by uvx or uv run, past the launcher's options (a PowerShell splat,
    @name, among them)."""
    rest = words[1:] if words[0] == "uvx" else words[2:]
    while rest and rest[0].startswith(("-", "@")):
        rest = rest[2:] if rest[0] in VALUED else rest[1:]
    return _product(rest)


def _shell(command: str, *, powershell: bool, here: str | None) -> tuple[str, tuple[str, ...]]:
    aliases: dict[str, str] = {}
    first: tuple[str, tuple[str, ...]] | None = None
    for words in _commands(command, powershell=powershell):
        if len(words) > 2 and words[1] == "=" and words[0].startswith("$"):
            aliases[words[0].removeprefix("$")] = words[2]  # $name = value
            continue
        words = words[1:] if words[0] == "export" else words
        while words and ASSIGNED.match(words[0]):
            name, _, value = words.pop(0).partition("=")
            aliases[name.removeprefix("$")] = value
        if words and (name := words[0].removeprefix("$").strip("{}")) in aliases:
            value = aliases[name]  # one program path, or a command line of its own
            alone = EXECUTABLE.search(value) or PYTHON.search(value)
            words = [*([value] if alone else shlex.split(value, posix=not powershell)), *words[1:]]
        places = [word for word in words[1:] if not word.startswith("-")]
        if words and words[0].lower() in MOVES and places:  # cd moves where paths are read from
            moved = _path(places[-1], None)
            absolute = re.match(r"[a-z]:(/|$)|/", moved)
            here = moved if absolute else (f"{here}/{moved}" if here else None)
        if not words or words[0].lower() in LAUNCHERS or words[0].lower().startswith("$env:"):
            continue
        launched = words[0] == "uvx" or words[:2] == ["uv", "run"]
        found = _through_launcher(words) if launched else _product(words)
        if found is None:
            first = first or (words[0], _arguments(words[1:], here))
            continue
        name, product = found
        options: list[str] = []
        while product and product[0].startswith("-"):  # a global option takes a value
            take = 1 if "=" in product[0] else 2
            options, product = options + product[:take], product[take:]
        verb: list[str] = []
        for word in product[:2]:
            if not VERB_WORD.fullmatch(word):
                break
            verb.append(word)
        return " ".join([name, *verb]), _arguments(options + product[len(verb) :], here)
    return first or ("", ())


def _path(value: str, here: str | None) -> str:
    """A path in one form: / for \\, a drive as d:/, and relative to ``here`` when under it."""
    found = DRIVE.sub(lambda drive: f"{drive[1]}:", value.replace("\\", "/"))
    found = found[0].lower() + found[1:] if re.match(r"[A-Za-z]:(/|$)", found) else found
    base = here.rstrip("/") + "/" if here else None
    found = found[len(base) :] if base and found.casefold().startswith(base.casefold()) else found
    while found.startswith("./"):
        found = found[2:]
    return found


def _arguments(tokens: list[str], here: str | None = None) -> tuple[str, ...]:
    """Arguments as one form: --flag=v for --flag v, each value a path in one form (see _path),
    redirections left out."""
    found: list[str] = []
    rest = list(tokens)
    while rest:
        token, rest = rest[0], rest[1:]
        if REDIRECT.fullmatch(token):
            rest = rest[1:] if token[-1] in "<>" else rest  # its target goes with it
            continue
        valued = rest and not rest[0].startswith("-") and not REDIRECT.fullmatch(rest[0])
        if token.startswith("--") and "=" not in token and valued:
            token, rest = f"{token}={rest[0]}", rest[1:]
        flag, equals, value = token.partition("=") if token.startswith("-") else ("", "", token)
        found.append(flag + equals + _path(value, here) if value else token)
    return tuple(found)


def _dropped(name: str) -> bool:
    return name.upper().startswith(DROPPED_VARIABLES) and name.upper() != LOGIN_VARIABLE


def fork_environment(environ: Mapping[str, str]) -> dict[str, str]:
    """The child's environment: no model API variable and none of a calling session's."""
    kept = {name: value for name, value in environ.items() if not _dropped(name)}
    return kept | {"PYTHONPATH": str(SOURCE_ROOT)}


def owning_run(out: Path) -> Path:
    """The run allocation a folder stands in."""
    run = next((folder for folder in out.parents if ALLOCATION.fullmatch(folder.name)), None)
    if run is None:
        raise SystemExit(RUN_NOT_OWNED)
    return run


def owned_destination(out: Path) -> Path:
    """The output, a new folder inside an active run allocation, resolved and refused by name
    before anything is created or copied."""
    out = out.absolute()
    run = owning_run(out)
    owned = owned_folder(run, out.relative_to(run).as_posix(), workshop_run_root(run))
    if owned.exists():
        raise StepRefused(f"step_fork.output_exists: {owned}; name a new output folder")
    return owned


def agent_guide(folder: Path, roots: Iterable[Path]) -> Path:
    """The agent guide a fork in ``folder`` reads: the nearest of the folder and its parents
    inside a run or fresh root that holds one, as Claude Code finds its CLAUDE.md."""
    allowed = [root.resolve() for root in roots]
    for candidate in (folder, *folder.parents):
        if not any(candidate.is_relative_to(root) for root in allowed):
            break
        if guide := next((candidate / n for n in LOCK_FILES if (candidate / n).is_file()), None):
            return guide
    raise StepRefused(
        f"step_fork.agent_files_absent: no {' or '.join(LOCK_FILES)} in {folder} or a parent "
        "inside its root; the step's recorded folder must hold the session's agent files"
    )


def fork_folder(step: Step, roots: Iterable[Path], persons: Iterable[Path]) -> Path:
    """The folder a fork runs in: the step row's own recorded cwd, resolved (links and junctions
    read through; on Windows, case does not matter), inside a run or fresh root and never inside
    the person's own folders; a missing folder is refused, never replaced."""
    try:
        folder = step.folder.resolve(strict=True)
    except OSError:
        folder = None
    if folder is None or not folder.is_dir():
        raise StepRefused(
            f"step_fork.step_folder_missing: {step.folder}; the step's folder is gone"
        )
    if any(folder.is_relative_to(person.resolve()) for person in persons):
        raise StepRefused(f"step_fork.step_folder_personal: {folder} is in the person's own data")
    if not any(folder.is_relative_to(root.resolve()) for root in roots):
        raise StepRefused(f"step_fork.step_folder_not_owned: {folder} is in no run or fresh root")
    return folder


def _unreadable(error: OSError) -> None:
    raise error


def _cache(name: str) -> bool:
    return name in CACHES or name.startswith(".venv-")


def folder_manifest(folder: Path) -> tuple[dict[str, tuple[int, int, str | None]], list[str]]:
    """Every entry under the folder: a file with its size, mtime_ns and, under 1 MiB, its change
    digest; a directory; a link or junction with its target, never followed. Launcher caches are
    left out by name and listed. An unreadable folder raises."""
    entries: dict[str, tuple[int, int, str | None]] = {}
    left: list[str] = []
    for current, folders, names in os.walk(folder, onerror=_unreadable):
        here, walked = Path(current), []
        for name in sorted(folders):
            path, place = here / name, (here / name).relative_to(folder).as_posix()
            if _cache(name):
                left.append(place)
            elif path.is_symlink() or path.is_junction():
                entries[place] = (LINK, 0, os.readlink(path))
            else:
                entries[place], walked = (DIRECTORY, 0, None), [*walked, name]
        folders[:] = walked
        for name in sorted(names):
            path, place = here / name, (here / name).relative_to(folder).as_posix()
            if path.is_symlink():
                entries[place] = (LINK, 0, os.readlink(path))
                continue
            stat = path.lstat()
            digest = change_xxh3_128_hex(path.read_bytes()) if stat.st_size < HASHED_BELOW else None
            entries[place] = (stat.st_size, stat.st_mtime_ns, digest)
    return entries, sorted(left)


def changed_path(
    before: Mapping[str, tuple[int, int, str | None]],
    after: Mapping[str, tuple[int, int, str | None]],
) -> str | None:
    """The first path added, removed or changed between two manifests."""
    return next(
        (
            path
            for path in sorted(before.keys() | after.keys())
            if before.get(path) != after.get(path)
        ),
        None,
    )


def _hold(handle: Any, *, release: bool = False) -> None:
    if sys.platform == "win32":
        handle.seek(LOCK_AT)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK if release else msvcrt.LK_NBLCK, 1)
    else:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN if release else fcntl.LOCK_EX | fcntl.LOCK_NB)


@contextmanager
def held_folder(guide: Path) -> Iterator[None]:
    """Hold the guide's folder alone for a call: an exclusive lock on a byte past the end of
    the guide, which writes nothing there. A folder another call holds is refused."""
    with guide.open("rb") as handle:
        try:
            _hold(handle)
        except OSError as error:
            if error.errno not in HELD:
                raise
            raise StepRefused(
                f"step_fork.folder_in_use: another call holds {guide.parent}"
            ) from error
        try:
            yield
        finally:
            _hold(handle, release=True)


def project_folder(projects: Path, folder: Path) -> Path:
    """Claude Code's project folder for a working folder: its path, each other character -."""
    return projects / re.sub(r"[^A-Za-z0-9]", "-", str(folder))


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


def _keep_transcripts(forks: list[Record], project: Path, out: Path, original: str) -> list[str]:
    """Move each fork's own transcript, found by its session id in the project folder of the
    folder it ran in, into the output; nothing else there is touched."""
    kept, missing = out / "transcripts", []
    for session in (fork.get("fork_session") for fork in forks):
        found = project / f"{session}.jsonl"
        if not session or session == original or not found.is_file():
            missing.append(str(session))
            continue
        kept.mkdir(parents=True, exist_ok=True)
        shutil.move(found, kept / found.name)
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
    # a text the result lacks is changed before the step, the result as recorded
    answer = request.get("answer")  # the changed arm's whole result, in place of the one text
    earlier = answer is None and bool(old) and old not in step.recorded
    early, places = earlier_changed(step, old, new) if earlier else (None, 0)
    texts = {
        "recorded": step.recorded,
        "changed": step.recorded if earlier else changed_text(step, old, new),
    }
    errors = dict.fromkeys(ARMS, step.is_error)
    if answer is not None:
        texts["changed"], errors["changed"] = answer["text"], answer["is_error"]
    out = owned_destination(out)
    try:  # a repository's own agent files would reach a fork under it
        require_outside_repository(fresh_root.resolve())
    except ValueError as error:
        raise StepRefused(f"step_fork.folder_not_owned: {error}") from None
    persons = person_roots(os.environ, Path.home(), nt=os.name == "nt")
    roots = (workshop_run_root(out), fresh_root)
    folder = fork_folder(step, roots, persons)
    guide = agent_guide(folder, roots)
    project = guide.parent  # the folder the fork's agent files come from; it holds the cwd
    with held_folder(guide):
        first_manifest, left = folder_manifest(project)  # the step's one baseline
        manifest = first_manifest  # the latest reading, after the last fork
        out.mkdir(parents=True)
        copy = out / "recorded" / step.transcript.name
        copy.parent.mkdir()
        shutil.copy2(step.transcript, copy)
        copies = dict.fromkeys(ARMS, copy)
        if early is not None:  # the changed arm reads its own copy, with the earlier text changed
            copies["changed"] = out / "changed" / step.transcript.name
            copies["changed"].parent.mkdir()
            copies["changed"].write_text(early, encoding="utf-8")
        (out / "forks").mkdir()
        forks: dict[str, list[Record]] = {arm: [] for arm in ARMS}
        spent, capped = 0.0, False
        unknown: list[str] = []  # forks that started a session and have no cost
        home = config_dir or Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
        try:
            for repeat in range(1, repeats + 1):
                for arm in ARMS:
                    if capped := dollars is not None and spent >= dollars:
                        break
                    fork_request = {
                        "transcript": str(copies[arm]),
                        "at": step.at,
                        "tool_use_id": step.tool_use_id,
                        "text": texts[arm],
                        "is_error": errors[arm],
                        "model": step.model,
                        "effort": step.effort,
                        "folder": str(folder),
                    }
                    record = out / "forks" / f"{arm}-{repeat}.json"
                    before, seen = folder_manifest(project)  # checked against the baseline first
                    if (path := changed_path(first_manifest, before)) is not None:
                        message = f"step_fork.folder_changed: {project / path}"
                        raise FolderChanged(message, spent=spent, unknown=unknown)
                    forks[arm].append(runner(fork_request, record) | {"arm": arm, "repeat": repeat})
                    if (cost := own_cost(step, forks[arm][-1])) is None:
                        unknown.append(record.stem)
                        capped = dollars is not None
                    else:
                        spent += cost
                    manifest, seen_after = folder_manifest(project)
                    left = sorted({*left, *seen, *seen_after})
                    if (path := changed_path(first_manifest, manifest)) is not None:
                        message = f"step_fork.folder_changed: {project / path}"
                        raise FolderChanged(message, spent=spent, unknown=unknown)
                    if capped:
                        break
                if capped:
                    break
        finally:
            every = [fork for arm in ARMS for fork in forks[arm]]
            sessions = project_folder(home / "projects", folder)
            missing = _keep_transcripts(every, sessions, out, step.transcript.stem)
    arms = {arm: _arm(step, arm, forks[arm]) for arm in ARMS}
    return {
        "transcript": str(step.transcript),
        "at": step.at,
        "model": step.model,
        "effort": step.effort,
        "folder": {
            "path": str(folder),
            "project": str(project),
            "files": len(first_manifest),
            "caches_left_out": left,
            "unchanged": changed_path(first_manifest, manifest) is None,
        },
        "recorded_next": action(step.recorded_next),
        "recorded_next_request": step.recorded_next,
        "change": {"places": places if earlier else step.recorded.count(old), "earlier": earlier},
        "arms": arms,
        "changed_moves_modal": arms["changed"]["modal"] != arms["recorded"]["modal"],
        "own_cost_usd": spent,
        "overshoot_usd": max(0.0, spent - dollars) if dollars is not None else 0.0,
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
        "--fresh-root", type=Path, required=True, help="where the recorded real-use folders sit"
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
