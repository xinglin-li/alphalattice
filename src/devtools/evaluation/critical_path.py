"""A real use's critical path: what the lead waited on through each interval of its span.

`codex_lead` and `claude_lead` read the lead's thread from the records the report already read
(a Codex rollout with its kept subagents, `kept_children`, or a Claude Code transcript), and
`path` lays the span from the first person message to its end on that thread, so its intervals
sum to the wall and no second is counted twice. In each interval the lead is in one state, by
precedence:
- a call it made is in flight (the latest started, when several are): a product command the
  Host serves (`host:command <verb>`), or a product tool (`host:<tool>`); a wait that names a
  Task, while that Task runs (`host:task <kind>`); a wait on its subagents (`subagents:<role>`,
  each role then running); its own shell command or tool (`lead:command`, `lead:tool <name>`);
- else its own model call (`lead:model`, from the input the call answers to its usage record);
- between turns, the person (`person`);
- else `unattributed`: no record proves an owner, and none is guessed.
A Task runs from its last start to its release: a start a restart threw away has no observed end,
so it is counted as a restart and given no seconds. A Task beside a command is shown, never
credited.
"""

from __future__ import annotations

import json
import os
import re
import shlex
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path
from typing import Any

from alphalattice.control.observation_runtime.question_digest import exclusive_intervals

# verb(): the product command a shell command runs, by its first two words
VALUED = {
    "--data-root",
    "--workspace",
    "--goal",
    "--lang",
    "--view",
    "--output",
    "--dir",
    "--cro-dir",
    "--package",
    "--update",
    "--key",
    "--date",
    "--mode",
    "--bundles",
    "--port",
    "--book",
    "--strategy",
}
WAITERS = {"activity wait", "committee wait"}
"""Product waiters: the Host does no work while they block."""
CLI_ASSIGNMENT = re.compile(
    r"""(?i)\b(\w+)\s*=\s*(?:"[^"\n]*alphalattice(?:\.exe)?"|"""
    r"""'[^'\n]*alphalattice(?:\.exe)?'|[^"'\s;]*alphalattice(?:\.exe)?)(?=[\s;]|$)"""
)


SEPARATORS = ";&|\n"  # what separates a shell command's commands
BLOCKS = frozenset({"{", "}"})  # a script block's braces, as in try { ... }, separate them too
ASSIGNED = re.compile(r"\$?[A-Za-z_][\w:]*=")  # X=v, $f=v, $env:X=v
EXECUTABLE = re.compile(r"(?:^|[/\\])alphalattice(?:\.exe)?$", re.IGNORECASE)
PYTHON = re.compile(r"(?:^|[/\\])python[\d.]*(?:\.exe)?$", re.IGNORECASE)
QUOTED = re.compile(r""""[^"]*"|'(?:''|[^'])*'""")


def shell_commands(
    command: str, *, powershell: bool
) -> Iterator[tuple[list[str], Mapping[str, str], bool]]:
    """Each command a shell text runs, as its words, with the variables set before it and whether
    a pipe feeds it: an assignment (export included) is no command, and a variable that holds the
    program is read."""
    values: dict[str, str] = {}
    for words, piped in _commands(command, powershell=powershell):
        if len(words) > 2 and words[1] == "=" and words[0].startswith("$"):
            values[words[0].removeprefix("$")] = words[2]  # $name = value
            continue
        words = words[1:] if words[0] == "export" else words
        while words and ASSIGNED.match(words[0]):
            name, _, value = words.pop(0).partition("=")
            values[name.removeprefix("$")] = value
        if words and (name := words[0].removeprefix("$").strip("{}")) in values:
            value = values[name]  # one program path, or a command line of its own
            alone = EXECUTABLE.search(value) or PYTHON.search(value)
            words = [*([value] if alone else shlex.split(value, posix=not powershell)), *words[1:]]
        if words:
            yield words, values, piped


def _commands(command: str, *, powershell: bool) -> list[tuple[list[str], bool]]:
    """A shell text's commands, split at ; & |, newlines and a script block's braces (a
    redirection's & aside); an escaped line end joins two lines. PowerShell keeps its
    backslashes, and its doubled apostrophe is one."""
    command = re.sub(r"`\r?\n" if powershell else r"\\\r?\n", " ", command)
    if powershell:  # the lexer would join 'it''s' as its: hold the apostrophe past it
        command = QUOTED.sub(
            lambda m: m[0] if m[0][0] == '"' else f"'{m[0][1:-1].replace("''", '\0')}'", command
        )
    lexer = shlex.shlex(command, posix=True, punctuation_chars=SEPARATORS)
    lexer.whitespace, lexer.whitespace_split = " \t\r", True
    if powershell:
        lexer.escape = ""
    try:
        tokens = [*lexer, SEPARATORS[0]]
    except ValueError:  # an unclosed quote: read the words as written, their quotes aside
        tokens = [*(word.strip("'\"") for word in command.split()), SEPARATORS[0]]
    commands: list[tuple[list[str], bool]] = []
    words: list[str] = []
    joined = piped = False
    for token in (token.replace("\0", "'") for token in tokens):
        if token == "&" and words and re.fullmatch(r"[\d*]*[<>]{1,2}", words[-1]):
            words[-1], joined = words[-1] + token, True  # 2>&1 is one redirection
        elif token.strip(SEPARATORS) and joined:
            words[-1], joined = words[-1] + token, False  # the redirection's target
        elif token.strip(SEPARATORS) and token not in BLOCKS:
            words.append(token)
        elif words:  # a separator, or a script block's brace
            commands.append((words, piped))
            words, piped = [], token.strip("\n") in ("|", "|&")
    return commands


def product_words(command: str) -> tuple[str, ...]:
    """The recorded product CLI arguments up to the next shell separator."""
    for name in CLI_ASSIGNMENT.findall(command):
        command = re.sub(r"[\"']?\$\{?" + name + r"\}?(?![\w])[\"']?", "alphalattice", command)
    m = re.search(r"alphalattice(?:\.exe)?\"?'?\s+(-.*|[a-z].*)", command, re.I)
    if not m:
        return ()
    words = []
    # A quoted value is one word, and the command ends at the shell's next separator.
    for w in re.findall(r"'[^']*'|\"[^\"]*\"|[|;&)}]|[^\s|;&)}'\"]+", m.group(1)):
        if w in "|;&)}":
            break
        words.append(w)
    return tuple(words)


def verb(command: str) -> str | None:
    """The product command's first two words, or None when the command runs no AlphaLattice CLI."""
    return command_words(product_words(command))


def command_words(arguments: Iterable[str]) -> str | None:
    """The first two command words of the product CLI's arguments."""
    words, skip = [], False
    for w in arguments:
        if skip:
            skip = False
            continue
        if w in VALUED:
            skip = True
            continue
        if re.fullmatch(r"[a-z][a-z0-9_-]*", w):  # a command word, never a value or a path
            words.append(w)
    return " ".join(words[:2]) or None


def _t(value: str) -> float:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def _hms(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, UTC).strftime("%H:%M:%S")


def _rollouts(folder: Path, thread: str) -> list[Path]:
    """The rollouts kept in `folder` for one thread, by name; an unreadable folder raises."""
    with os.scandir(folder) as entries:
        named = [e.name for e in entries if e.name.startswith("rollout-") and thread in e.name]
    return [folder / name for name in sorted(named) if name.endswith(".jsonl")]


def kept_records(transcript: Path) -> list[dict[str, Any]]:
    """Read and name a bad or missing kept transcript at the same input boundary."""
    try:
        with transcript.open(encoding="utf-8") as stream:
            records = [json.loads(line) for line in stream if line.strip()]
        if not records or not all(isinstance(record, dict) for record in records):
            raise ValueError("expected kept JSON object records")
    except (OSError, ValueError) as error:
        raise ValueError(f"real_use_report.transcript_unreadable: {transcript}: {error}") from error
    return records


SHELL_FLAGS = {"-command", "-c", "/c"}
"""The flag a shell takes its command text after: PowerShell's, a POSIX shell's and cmd's."""


def _shell_text(command: Any) -> str:
    """A `CommandExecution`'s shell text: recorded as text, a shell invocation's own text
    (`[shell, "-Command", text]`, `-c` or `/c`), or any other argv whole, joined."""
    if not isinstance(command, list):
        return command if isinstance(command, str) else ""
    parts = [str(part) for part in command]
    if len(parts) == 3 and parts[1].lower() in SHELL_FLAGS:
        return parts[2]
    return " ".join(parts)


MODEL = "lead:model"
PERSON = "person"
UNATTRIBUTED = "unattributed"


@dataclass(frozen=True)
class Call:
    """One call the lead made, from its issue to the output it waited for: `kind` is `cell` (a
    Codex code cell: `tools` names what it calls, `task` the Task a wait in it names), `command`
    (a shell command, `text`), `subagents` (a wait on them) or `tool` (`text` its name)."""

    start: float
    end: float
    kind: str
    text: str = ""
    task: str | None = None
    tools: tuple[str, ...] = ()


@dataclass
class Exchange:
    """A recorded tool request and its kept answer, if any."""

    name: str
    arguments: Any
    started: float
    output: Any = None
    ended: float | None = None
    lead: bool = True


@dataclass
class Response:
    """A model response, keyed by its native turn and timestamp in the report."""

    turn: str | None
    timestamp: str
    tools: list[Exchange]
    lead: bool = True


@dataclass(frozen=True)
class Lead:
    """The lead's thread, read from its transcript: its turns (start, end, whether a person
    opened it), its model calls, its calls, the commands its cells ran and its subagents."""

    turns: list[tuple[float, float, bool]]
    model: list[tuple[float, float]]
    calls: list[Call]
    commands: list[tuple[float, float, str]]
    children: list[tuple[float, float, str]]
    host: str = ""
    responses: list[Response] = field(default_factory=list)
    exchanges: list[Exchange] = field(default_factory=list)
    api_seconds: float | None = None
    kept_child_model_calls: int = 0


def _ms(value: Any) -> float:
    return float(value) / 1000


def _cell_tools(code: str) -> tuple[tuple[str, ...], str | None]:
    """The tools a Codex code cell calls, in order, and the Task id a wait in it names."""
    names = tuple(dict.fromkeys(re.findall(r"tools\.(\w+)\s*\(", code)))
    task = re.search(r"task_id\s*:\s*[\"']([\w-]+)[\"']", code)
    return names, task[1] if task else None


@dataclass(frozen=True)
class KeptChild:
    first: str
    last: str
    role: str
    model_calls: int
    records: Sequence[dict[str, Any]]


def _codex_response_id(record: Mapping[str, Any]) -> str:
    return str((record.get("payload") or {}).get("response_id") or record["timestamp"])


def kept_children(folder: Path, threads: Iterable[str]) -> dict[str, KeptChild]:
    """Each subagent's span, role and distinct responses from its kept rollout."""
    found = {}
    for thread in threads:
        for kept in _rollouts(folder, thread)[:1]:
            records = kept_records(kept)
            stamps = []
            responses = set()
            for record in records:
                if stamp := record.get("timestamp"):
                    stamps.append(stamp)
                    if record.get("type") == "token_usage_record":
                        responses.add(_codex_response_id(record))
            meta = (records[0].get("payload") or {}) if records else {}
            role = meta.get("agent_role") or _spawn_role(meta.get("source")) or "subagent"
            if stamps:
                found[thread] = KeptChild(
                    min(stamps), max(stamps), str(role), len(responses), records
                )
    return found


def _spawn_role(source: Any) -> str | None:
    spawn = ((source or {}).get("subagent") or {}) if isinstance(source, dict) else {}
    return (spawn.get("thread_spawn") or {}).get("agent_role")


def codex_lead(records: Sequence[dict[str, Any]], children: Mapping[str, KeptChild]) -> Lead:
    """A Codex lead's thread from its rollout's records: a turn from `task_started` to
    `task_complete`, opened by a person unless the Host's queue started it; a model call from the
    input it answers (the turn's start, a call's output, the previous response) to its first
    usage record; a call from its issue to its output, a cell's later `wait` continuing it."""
    turns: list[tuple[float, float, bool]] = []
    model: list[tuple[float, float]] = []
    calls: list[Call] = []
    commands: list[tuple[float, float, str]] = []
    issued: dict[str, tuple[float, str, str, tuple[str, ...], str | None]] = {}
    cells: dict[str, tuple[str, tuple[str, ...], str | None]] = {}
    responses: set[str] = set()
    observations: list[Response] = []
    exchanges: dict[str, Exchange] = {}
    requested: list[Exchange] = []
    opened: tuple[float, bool] | None = None
    ready: float | None = None
    for r in records:
        if not r.get("timestamp"):
            continue
        at, payload = _t(r["timestamp"]), r.get("payload") or {}
        kind = (r.get("type"), payload.get("type") if isinstance(payload, dict) else None)
        if kind == ("event_msg", "task_started"):
            trigger = (payload.get("turn_attribution") or {}).get("turn_trigger")
            opened, ready = (at, trigger != "queue"), at
            requested = []
        elif kind == ("event_msg", "task_complete") and opened:
            turns.append((opened[0], at, opened[1]))
            opened = None
        elif kind[0] == "token_usage_record":
            stamp = r["timestamp"]
            response_id = _codex_response_id(r)
            if response_id not in responses:
                responses.add(response_id)
                model.append((ready if ready is not None else at, at))
                observations.append(Response(payload.get("turn_id"), stamp, requested))
                requested = []
            ready = at
        elif kind[0] == "response_item" and kind[1] in ("custom_tool_call", "function_call"):
            name = str(payload.get("name"))
            call_id = str(payload.get("call_id"))
            arguments = (
                payload.get("input") if kind[1] == "custom_tool_call" else payload.get("arguments")
            )
            if call_id not in exchanges:
                exchange = exchanges[call_id] = Exchange(name, arguments, at)
                requested.append(exchange)
            args = _arguments(arguments)
            if kind[1] == "custom_tool_call":
                tools, task = _cell_tools(str(arguments or ""))
                issued[call_id] = (at, "cell", "", tools, task)
            elif name == "wait" and str(args.get("cell_id")) in cells:
                text, tools, task = cells[str(args.get("cell_id"))]
                issued[call_id] = (at, "cell", text, tools, task)
            elif name == "wait_agent":
                issued[call_id] = (at, "subagents", "", (), None)
            else:
                issued[call_id] = (at, "tool", name, (), None)
        elif kind[1] in ("custom_tool_call_output", "function_call_output"):
            ready = at
            call_id = str(payload.get("call_id"))
            if (exchange := exchanges.get(call_id)) is not None:
                exchange.output, exchange.ended = payload.get("output"), at
            if (call := issued.pop(call_id, None)) is not None:
                start, what, text, tools, task = call
                calls.append(Call(start, at, what, text, task, tools))
                cell = re.search(r"cell ID (\w+)", json.dumps(payload.get("output")))
                if what == "cell" and cell and "Script running" in json.dumps(payload["output"]):
                    cells[cell[1]] = (text, tools, task)
        elif kind == ("event_msg", "item_completed"):
            item = payload.get("item") or {}
            if item.get("type") == "CommandExecution":
                started, ended = payload.get("started_at_ms"), payload.get("completed_at_ms")
                if started is not None and ended is not None:
                    commands.append((_ms(started), _ms(ended), _shell_text(item.get("command"))))
            elif item.get("type") == "UserMessage":
                ready = at
    spawned = [(_t(child.first), _t(child.last), child.role) for child in children.values()]
    return Lead(
        turns,
        model,
        calls,
        commands,
        spawned,
        "codex",
        observations,
        list(exchanges.values()),
        kept_child_model_calls=sum(child.model_calls for child in children.values()),
    )


def _arguments(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    try:
        parsed = json.loads(value) if isinstance(value, str) else {}
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def claude_lead(
    rows: Sequence[dict[str, Any]], *, api_seconds: float | None = None, stream: bool = False
) -> Lead:
    """A Claude Code lead's thread from its transcript's rows: a turn from a person message to
    its last `end_turn`; a model call from its request to its response; a foreground call from
    its `tool_use` to its `tool_result` (a background one blocks nothing); a foreground subagent
    over its own call."""
    people = [
        _t(r["timestamp"])
        for r in rows
        if r.get("type") == "queue-operation"
        and r.get("operation") == "enqueue"
        and "<task-" not in str(r.get("content", ""))
    ]
    model: list[tuple[float, float]] = []
    calls: list[Call] = []
    children: list[tuple[float, float, str]] = []
    uses: dict[str, tuple[float, str, Any]] = {}
    ends: list[float] = []
    request: float | None = None
    responses: dict[str, Response] = {}
    exchanges: dict[str, Exchange] = {}
    turn = "1" if stream else None
    for r in rows:
        at = _t(r["timestamp"])
        message = r.get("message") or {}
        parts = message.get("content") if isinstance(message.get("content"), list) else []
        if r.get("type") == "queue-operation" and r.get("operation") == "enqueue":
            if "<task-" not in str(r.get("content", "")):
                turn = r.get("uuid") or r["timestamp"]
        elif r.get("type") == "result" and isinstance(r.get("result_index"), int):
            turn = str(r["result_index"] + 2)
        elif r.get("type") == "api-request" and not r.get("parent_tool_use_id"):
            request = at
        elif r.get("type") == "assistant":
            is_lead = not r.get("parent_tool_use_id")
            if is_lead and request is not None:
                model.append((request, at))
                request = None
            if is_lead and message.get("stop_reason") == "end_turn":
                ends.append(at)
            stamp = r["timestamp"]
            response_id = str(message.get("id") or r.get("request_id") or stamp)
            response = responses.setdefault(response_id, Response(turn, stamp, [], is_lead))
            for part in parts:
                if part.get("type") == "tool_use":
                    key, name, args = str(part.get("id")), str(part.get("name")), part.get("input")
                    if key not in exchanges:
                        exchange = exchanges[key] = Exchange(name, args, at, lead=response.lead)
                        response.tools.append(exchange)
                    uses[key] = (at, name, args)
        elif r.get("type") == "user":
            for part in parts:
                if part.get("type") != "tool_result":
                    continue
                key = str(part.get("tool_use_id"))
                use = uses.pop(key, None)
                if use is None:
                    continue
                exchanges[key].output, exchanges[key].ended = part.get("content"), at
                start, name, args = use
                args = args if isinstance(args, dict) else {}
                if args.get("run_in_background"):
                    continue
                if name in ("Agent", "Task"):
                    calls.append(Call(start, at, "subagents"))
                    children.append((start, at, str(args.get("subagent_type") or "subagent")))
                elif name in ("Bash", "PowerShell"):
                    calls.append(Call(start, at, "command", str(args.get("command", ""))))
                else:
                    calls.append(Call(start, at, "tool", name))
    bounds = [*people, float("inf")]
    turns = []
    for i, began in enumerate(people):
        closed = [e for e in ends if began < e < bounds[i + 1]]
        turns.append((began, max(closed) if closed else bounds[i + 1], True))
    return Lead(
        turns,
        model,
        calls,
        [],
        children,
        "claude-code",
        list(responses.values()),
        list(exchanges.values()),
        api_seconds,
    )


def _covering(spans: Iterable[Sequence[Any]], x: float) -> list[Any]:
    return [s for s in spans if s[0] <= x < s[1]]


def _named(
    x: float, text: str | None, tasks: Sequence[tuple[float, float, str, str | None]]
) -> str | None:
    """The Task a wait names, while it runs at `x`; None when it names none or that one is not
    running then."""
    kinds = {t[2] for t in tasks if t[3] and text and t[3] in text and t[0] <= x < t[1]}
    return "host:task " + "+".join(sorted(kinds)) if kinds else None


def _command(x: float, text: str, tasks: Sequence[tuple[float, float, str, str | None]]) -> str:
    """A shell command's owner: the lead's own unless it runs the product; a product wait that
    names a running Task waits on that Task, any other product command on the Host serving it."""
    name = verb(text)
    if name is None:
        return "lead:command"
    if name.endswith(" wait") and (task := _named(x, text, tasks)):
        return task
    return f"host:command {name}"


def owner(x: float, lead: Lead, tasks: Sequence[tuple[float, float, str, str | None]]) -> str:
    """What the lead waited on at `x`."""
    in_flight = [c for c in lead.calls if c.start <= x < c.end]
    if in_flight:
        call = max(in_flight, key=lambda c: c.start)
        if call.kind == "subagents":
            roles = sorted({role for _, _, role in _covering(lead.children, x)})
            return "subagents:" + "+".join(roles) if roles else UNATTRIBUTED
        if call.kind == "command":
            return _command(x, call.text, tasks)
        if call.kind == "cell":
            ran = _covering(lead.commands, x)
            if ran:
                return _command(x, max(ran, key=lambda c: c[0])[2], tasks)
            if "mcp__alphalattice__wait_task" in call.tools:
                return _named(x, call.task, tasks) or "host:wait_task"
            product = [t for t in call.tools if t.startswith("mcp__alphalattice__")]
            if product:
                return "host:" + product[0].removeprefix("mcp__alphalattice__")
            return "lead:tool exec"  # the cell's own code, around the commands it ran
        return f"lead:tool {call.text}"
    if _covering(lead.model, x):
        return MODEL
    if not _covering(lead.turns, x):
        later = [t for t in lead.turns if t[0] > x]
        if later and min(later)[2]:
            return PERSON
    return UNATTRIBUTED


def path(
    lead: Lead,
    tasks: Sequence[tuple[float, float, str, str | None]],
    start: float,
    end: float,
) -> dict[str, Any]:
    """The span laid on the lead's thread: its intervals in order, each owner's seconds, and the
    levers outside the lead's own model calls, largest first, with the work each one did."""
    marks = {start, end}
    for a, b, *_ in [*lead.turns, *lead.model, *lead.commands, *lead.children, *tasks]:
        marks.update(m for m in (a, b) if start < m < end)
    for call in lead.calls:
        marks.update(m for m in (call.start, call.end) if start < m < end)
    intervals = exclusive_intervals(start, end, marks, lambda at: owner(at, lead, tasks))
    # Each interval at its offset from the start and its length in tenths of a second, so the
    # lengths sum to the wall exactly.
    tenths = [(round(10 * (a - start)), round(10 * (b - start)), who) for a, b, who in intervals]
    seconds: dict[str, int] = {}
    for a, b, who in tenths:
        seconds[who] = seconds.get(who, 0) + b - a
    ranked = sorted(seconds.items(), key=lambda kv: -kv[1])
    return {
        "wall_s": round(end - start, 1),
        "owners_s": {who: s / 10 for who, s in ranked},
        "intervals": [[a / 10, (b - a) / 10, who] for a, b, who in tenths],
        "commands_beside_s": {
            who: _beside(who, intervals, tasks)
            for who, _ in ranked
            if who.startswith("host:command ")
        },
        "levers": [
            _lever(who, s / 10, intervals, lead, tasks)
            for who, s in ranked
            if who not in (MODEL, PERSON, UNATTRIBUTED) and not who.startswith("lead:")
        ][:3],
    }


def _lever(
    who: str,
    waited: float,
    intervals: Sequence[Sequence[Any]],
    lead: Lead,
    tasks: Sequence[tuple[float, float, str, str | None]],
) -> dict[str, Any]:
    """One owner's waited seconds and the work behind them, each read from the records:
    - a Task kind: its starts, its Tasks, its restarts (starts a later start of the same Task threw
      away, whose seconds no record observes) and the seconds it ran;
    - a subagent role: its spawns and the longest one's seconds;
    - a product command: its runs and the Tasks the Host ran while the lead waited on it."""
    row: dict[str, Any] = {
        "owner": who,
        "waited_s": round(waited, 1),
        "waits": sum(1 for *_, w in intervals if w == who),
    }
    if who.startswith("host:task "):
        kinds = set(who.removeprefix("host:task ").split("+"))
        ran = [t for t in tasks if t[2] in kinds]
        row["starts"] = len(ran)
        row["tasks"] = len({t[3] or str(i) for i, t in enumerate(ran)})
        row["restarts"] = row["starts"] - row["tasks"]
        row["ran_s"] = round(sum(b - a for a, b in _union(ran)), 1)
    elif who.startswith("subagents:"):
        roles = set(who.removeprefix("subagents:").split("+"))
        spans = [b - a for a, b, role in lead.children if role in roles]
        row["spawned"] = len(spans)
        row["longest_s"] = round(max(spans, default=0.0), 1)
    elif who.startswith("host:command "):
        name = who.removeprefix("host:command ")
        texts = [c[2] for c in lead.commands] + [c.text for c in lead.calls if c.kind == "command"]
        row["runs"] = sum(1 for text in texts if verb(text) == name)
        row["tasks_beside_s"] = _beside(who, intervals, tasks)
    return row


def _beside(
    who: str,
    intervals: Sequence[Sequence[Any]],
    tasks: Sequence[tuple[float, float, str, str | None]],
) -> dict[str, float]:
    """The seconds of each Task kind the Host ran while the lead waited on `who`; `no Task` for
    the rest. The command is the proved owner: a Task beside it is shown, never credited."""
    beside: dict[str, float] = {}
    for a, b, w in intervals:
        if w != who:
            continue
        marks = sorted({a, b, *(m for t in tasks for m in t[:2] if a < m < b)})
        for lo, hi in pairwise(marks):
            kinds = sorted({t[2] for t in tasks if t[0] <= (lo + hi) / 2 < t[1]})
            key = "+".join(kinds) or "no Task"
            beside[key] = beside.get(key, 0.0) + hi - lo
    return {k: round(v, 1) for k, v in sorted(beside.items(), key=lambda kv: -kv[1])}


def _union(spans: Iterable[Sequence[Any]]) -> list[tuple[float, float]]:
    merged: list[list[float]] = []
    for a, b, *_ in sorted(spans):
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return [(a, b) for a, b in merged]


def lines(result: dict[str, Any]) -> list[str]:
    """The path in words, for the report's README."""
    out = [
        "",
        f"Critical path: what the lead waited on, {result['wall_s']} s.",
        "",
        "| Owner | Seconds | Share |",
        "|---|---:|---:|",
    ]
    wall = result["wall_s"] or 1
    out += [f"| {who} | {s} | {100 * s / wall:.1f}% |" for who, s in result["owners_s"].items()]
    for lever in result["levers"]:
        work = ", ".join(f"{k} {v}" for k, v in lever.items() if k not in ("owner", "waited_s"))
        out.append(f"- Lever: {lever['owner']}, {lever['waited_s']} s waited ({work}).")
    return out
