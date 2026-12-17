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
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from itertools import pairwise
from pathlib import Path
from typing import Any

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


def verb(command: str) -> str | None:
    """The product command's first two words, or None when the command runs no AlphaLattice CLI."""
    for name in re.findall(r"(\w+)=[\"']?[^\"'\s]*alphalattice(?:\.exe)?[\"']?", command, re.I):
        command = re.sub(r"[\"']?\$\{?" + name + r"\}?[\"']?", "alphalattice", command)
    m = re.search(r"alphalattice(?:\.exe)?\"?'?\s+(-.*|[a-z].*)", command, re.I)
    if not m:
        return None
    words, skip = [], False
    # A quoted value is one word, and the command ends at the shell's next separator.
    for w in re.findall(r"'[^']*'|\"[^\"]*\"|[|;&)}]|[^\s|;&)}'\"]+", m.group(1)):
        if w in "|;&)}":
            break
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


def _rollouts(folder: Path, thread: str) -> list[Path]:
    """The rollouts kept in `folder` for one thread, by name; an unreadable folder raises."""
    with os.scandir(folder) as entries:
        named = [e.name for e in entries if e.name.startswith("rollout-") and thread in e.name]
    return [folder / name for name in sorted(named) if name.endswith(".jsonl")]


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


@dataclass(frozen=True)
class Lead:
    """The lead's thread, read from its transcript: its turns (start, end, whether a person
    opened it), its model calls, its calls, the commands its cells ran and its subagents."""

    turns: list[tuple[float, float, bool]]
    model: list[tuple[float, float]]
    calls: list[Call]
    commands: list[tuple[float, float, str]]
    children: list[tuple[float, float, str]]


def _ms(value: Any) -> float:
    return float(value) / 1000


def _cell_tools(code: str) -> tuple[tuple[str, ...], str | None]:
    """The tools a Codex code cell calls, in order, and the Task id a wait in it names."""
    names = tuple(dict.fromkeys(re.findall(r"tools\.(\w+)\s*\(", code)))
    task = re.search(r"task_id\s*:\s*[\"']([\w-]+)[\"']", code)
    return names, task[1] if task else None


def kept_children(folder: Path, threads: Iterable[str]) -> dict[str, tuple[str, str, str]]:
    """Each subagent's first and last record and its role, read once from its own rollout kept
    beside the lead's; a thread with no kept rollout is left out."""
    found = {}
    for thread in threads:
        for kept in _rollouts(folder, thread)[:1]:
            records = [json.loads(line) for line in kept.open(encoding="utf-8") if line.strip()]
            stamps = [r["timestamp"] for r in records if r.get("timestamp")]
            meta = (records[0].get("payload") or {}) if records else {}
            role = meta.get("agent_role") or _spawn_role(meta.get("source")) or "subagent"
            if stamps:
                found[thread] = (min(stamps), max(stamps), str(role))
    return found


def _spawn_role(source: Any) -> str | None:
    spawn = ((source or {}).get("subagent") or {}) if isinstance(source, dict) else {}
    return (spawn.get("thread_spawn") or {}).get("agent_role")


def codex_lead(
    records: Sequence[dict[str, Any]], children: Mapping[str, tuple[str, str, str]]
) -> Lead:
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
        elif kind == ("event_msg", "task_complete") and opened:
            turns.append((opened[0], at, opened[1]))
            opened = None
        elif kind[0] == "token_usage_record":
            if str(payload.get("response_id")) not in responses:
                responses.add(str(payload.get("response_id")))
                model.append((ready if ready is not None else at, at))
            ready = at
        elif kind == ("response_item", "custom_tool_call"):
            tools, task = _cell_tools(str(payload.get("input") or ""))
            issued[str(payload.get("call_id"))] = (at, "cell", "", tools, task)
        elif kind == ("response_item", "function_call"):
            name = str(payload.get("name"))
            args = _arguments(payload.get("arguments"))
            if name == "wait" and str(args.get("cell_id")) in cells:
                text, tools, task = cells[str(args.get("cell_id"))]
                issued[str(payload.get("call_id"))] = (at, "cell", text, tools, task)
            elif name == "wait_agent":
                issued[str(payload.get("call_id"))] = (at, "subagents", "", (), None)
            else:
                issued[str(payload.get("call_id"))] = (at, "tool", name, (), None)
        elif kind[1] in ("custom_tool_call_output", "function_call_output"):
            ready = at
            if (call := issued.pop(str(payload.get("call_id")), None)) is not None:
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
    spawned = [(_t(a), _t(b), role) for a, b, role in children.values()]
    return Lead(turns, model, calls, commands, spawned)


def _arguments(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    try:
        parsed = json.loads(value) if isinstance(value, str) else {}
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def claude_lead(rows: Sequence[dict[str, Any]]) -> Lead:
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
    for r in rows:
        at = _t(r["timestamp"])
        message = r.get("message") or {}
        parts = message.get("content") if isinstance(message.get("content"), list) else []
        if r.get("type") == "api-request":
            request = at
        elif r.get("type") == "assistant":
            if request is not None:
                model.append((request, at))
                request = None
            if message.get("stop_reason") == "end_turn":
                ends.append(at)
            for part in parts:
                if part.get("type") == "tool_use":
                    uses[str(part.get("id"))] = (at, str(part.get("name")), part.get("input"))
        elif r.get("type") == "user":
            for part in parts:
                use = uses.pop(str(part.get("tool_use_id")), None)
                if part.get("type") != "tool_result" or use is None:
                    continue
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
    return Lead(turns, model, calls, [], children)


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
    edges = sorted(marks)
    intervals: list[list[Any]] = []
    for a, b in pairwise(edges):
        who = owner((a + b) / 2, lead, tasks)
        if intervals and intervals[-1][2] == who:
            intervals[-1][1] = b
        else:
            intervals.append([a, b, who])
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
