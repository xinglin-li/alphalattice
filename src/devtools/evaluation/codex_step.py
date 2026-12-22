"""A recorded Codex step for the text loop: read from its rollout, handed to a fork command the
caller names, and each fork's record read back as the step evaluator's arm reads.

A rollout is read into the calls the text loop reads on Claude Code. Codex runs a command from a
shell call or from a code-mode cell, whose input is a script; both are read by the one command
Codex recorded them running, in its own shell. A cell that ran none or several is unresolved and
matches nothing, and so are the cells of a response with several, whose commands Codex does not
tie to them. Codex marks no tool result as an error, so a command's exit code shows a
failure, and a command still running when its cell answered proves nothing.

A fork continues the thread from its last whole turn, given the partial turn's items up to the
call and that call's output, as recorded or changed. A step in the thread's first turn has no
whole turn before it: it forks a copy of the rollout in the caller's run, closed as a turn after
the session's opening context, and the person's first message leads its items. The recorded
rollout is only read.

The fork command is run as COMMAND RUN STEPS PLAN. STEPS is a JSON object of named steps, each
with thread, last_turn, rollout, cwd, model, effort, items, recorded_next ({name, input}) and one
output per arm; PLAN is a JSON list of [step, arm]. It writes each fork's record.json in
forks/<NN>-<step>-<arm> of one new folder of RUN, leaves each fork's rollout in that folder's
codex-home/sessions, where the fork's tokens are read, and ends with an error, its reason on stderr,
when it stops the batch; the reason names the folder of a fork it rejects.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from bisect import bisect_right
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from pathlib import Path

from alphalattice.capabilities.domain_contracts import spawn
from devtools.evaluation.step_fork import (
    ARMS,
    UNRESOLVED,
    Call,
    Record,
    StepRefused,
    action,
)

FORKS = 18  # a run's cap: three steps, each arm three times
FORK_SECONDS = 1_000  # one fork's share of the command's deadline; the first starts cold
POWERSHELL = re.compile(r"(?:^|[/\\])(?:powershell|pwsh)(?:\.exe)?$", re.IGNORECASE)
RUNS_COMMANDS = frozenset({"exec", "exec_command", "shell", "shell_command", "local_shell"})
CALLS = frozenset({"function_call", "custom_tool_call"})
VISIBLE = CALLS | {f"{kind}_output" for kind in CALLS} | {"message", "reasoning"}

type ForkCommand = Callable[[Path, Path, Path], tuple[int, str]]
type Swap = Callable[[str], str]


@dataclass(frozen=True)
class Forks:
    """The fork command's records in the plan's order (None for one it lost, and none for those
    a stopped batch never started) and why it stopped the batch, if it did."""

    records: list[Record | None]
    stopped: str | None


@dataclass(frozen=True)
class Rollout:
    """A Codex lead's rollout, read once: its rows, the tool-call rows of each model response, the
    one command each call ran, and its tool calls as the text loop reads them."""

    rows: list[Record]
    responses: list[list[int]]
    ran: dict[int, tuple[int, Record]]
    calls: list[Call]


def rollout(transcript: Path) -> Rollout | None:
    """A Codex lead's rollout; None for a recording of another form."""
    try:
        with transcript.open(encoding="utf-8") as lines:
            first = json.loads(next((line for line in lines if line.strip()), "null"))
            if not isinstance(first, dict) or first.get("type") != "session_meta":
                return None
            rows = [first, *(json.loads(line) for line in lines if line.strip())]
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise StepRefused(
            f"step_fork.transcript_unreadable: {transcript}: {type(error).__name__}; "
            "name a lead session's transcript or rollout"
        ) from error
    if isinstance(source := first["payload"].get("source"), dict) and "subagent" in source:
        raise StepRefused(
            f"step_fork.subagent_transcript: {transcript.name} is a subagent's own rollout; "
            "fork a step of its lead thread"
        )
    responses = _responses(rows)
    ran = _commands(rows, responses)
    return Rollout(rows, responses, ran, _calls(rows, responses, ran))


def _kind(row: Record) -> str:
    return str((row.get("payload") or {}).get("type"))


def _item(row: Record, kind: str) -> Record | None:
    """The completed item of that kind a row records."""
    item = (row["payload"].get("item") or {}) if _kind(row) == "item_completed" else {}
    return item if item.get("type") == kind else None


def _responses(rows: list[Record]) -> list[list[int]]:
    """The rows of each model response's tool calls; a response ends at its usage record."""
    found: list[list[int]] = [[]]
    for index, row in enumerate(rows):
        if row["type"] == "token_usage_record":
            found.append([])
        elif row["type"] == "response_item" and _kind(row) in CALLS:
            found[-1].append(index)
    return [response for response in found if response]


def _milliseconds(row: Record) -> int:
    return round(datetime.fromisoformat(row["timestamp"]).timestamp() * 1000)


def _commands(rows: list[Record], responses: list[list[int]]) -> dict[int, tuple[int, Record]]:
    """Each call's one command, as its completed row and item: the one command started from a
    response's first call to the next response's, when one call of it runs commands. Commands that
    run together may end in any order, and no row names the call each came from."""
    starts = [_milliseconds(rows[response[0]]) for response in responses]
    started: list[list[tuple[int, Record]]] = [[] for _ in responses]
    for index, row in enumerate(rows):
        if (item := _item(row, "CommandExecution")) is not None:
            place = bisect_right(starts, row["payload"]["started_at_ms"]) - 1
            if place >= 0:
                started[place].append((index, item))
    found: dict[int, tuple[int, Record]] = {}
    for response, commands in zip(responses, started, strict=True):
        cells = [index for index in response if rows[index]["payload"]["name"] in RUNS_COMMANDS]
        if len(cells) == len(commands) == 1:
            found[cells[0]] = commands[0]
    return found


def _shell_request(command: str | list[str]) -> Record:
    """A recorded command as the shell request that runs it."""
    argv = [command] if isinstance(command, str) else command
    tool = "PowerShell" if POWERSHELL.search(argv[0]) else "Bash"
    return {"tool": tool, "input": {"command": argv[-1]}}


def _output_at(rows: list[Record], call: int) -> int | None:
    wanted = rows[call]["payload"]["call_id"]
    kind = f"{_kind(rows[call])}_output"
    later = range(call + 1, len(rows))
    return next(
        (i for i in later if _kind(rows[i]) == kind and rows[i]["payload"]["call_id"] == wanted),
        None,
    )


def _turn_start(rows: list[Record], call: int) -> int:
    """The first row after the thread's last whole turn before the call; 0 in its first turn."""
    ends = (index for index in reversed(range(call)) if _kind(rows[index]) == "task_complete")
    return next(ends, -1) + 1


def _hazard(rows: list[Record], call: int, response: list[int]) -> Record | None:
    """Why no fork reproduces the step at a call, or None."""
    if len(response) != 1:
        return {"skipped": "not_one_tool_request"}
    agents: dict[str, str] = {}
    for row in rows[:call]:
        if (item := _item(row, "SubAgentActivity")) is not None:
            agents[str(item["agent_thread_id"])] = str(item["kind"])
    if running := [agent for agent, kind in agents.items() if kind != "completed"]:
        return {"skipped": "agents_in_flight", "agents": running}
    if any(row["type"] == "compacted" for row in rows[_turn_start(rows, call) : call]):
        return {"skipped": "compaction_in_turn"}
    return None


def _calls(
    rows: list[Record], responses: list[list[int]], ran: dict[int, tuple[int, Record]]
) -> list[Call]:
    """A rollout's tool calls as the text loop reads them, each named by its call id. A call of a
    response with several keeps what it printed, so a refusal there is named, never forked."""
    cwd = rows[0]["payload"]["cwd"]
    found = []
    for response in responses:
        for index in response:
            payload, output = rows[index]["payload"], _output_at(rows, index)
            block: Record | None = None
            if index in ran:
                done, item = ran[index]
                ask = _shell_request(item["command"])
                if output is not None and done < output:
                    code, text = item.get("exit_code"), str(item.get("aggregated_output") or "")
                    failed = code not in (0, None)
                    block = {"content": f"Exit code {code}\n{text}" if failed else text}
                    block["is_error"] = failed
            else:
                runs = payload["name"] in RUNS_COMMANDS
                ask = {"tool": payload["name"], "input": _arguments(payload)}
                ask = {"tool": UNRESOLVED, "input": {}} if runs else ask
                if output is not None and (len(response) > 1 or not runs):
                    block = {"content": "\n".join(_texts(rows[output]["payload"]["output"]))}
            at = payload["call_id"]
            hazard = partial(_hazard, rows, index, response)
            found.append(Call(at, at, ask | {"cwd": cwd}, block, hazard))
    return found


def _arguments(payload: Record) -> Record:
    try:
        given = json.loads(payload.get("arguments") or "{}")
    except json.JSONDecodeError:
        return {}
    return given if isinstance(given, dict) else {}


def _texts(output: str | list[Record]) -> list[str]:
    if isinstance(output, str):
        return [output]
    return [str(part["text"]) for part in output if isinstance(part.get("text"), str)]


def _swapped(text: str, swap: Swap, exit_code: int | None) -> str:
    """A cell's text with its command's output swapped, inside the JSON a cell can print it in
    ({..., "exit_code", "output"}) when that JSON is read back exactly."""
    try:
        shown = json.loads(text)
    except json.JSONDecodeError:
        return swap(text)
    if not isinstance(shown, dict) or not isinstance(shown.get("output"), str):
        return swap(text)
    if json.dumps(shown, separators=(",", ":"), ensure_ascii=False) != text:
        raise StepRefused(
            "step_fork.output_not_rebuilt: the cell prints its command's result in a JSON form "
            "that is not read back exactly; name another step"
        )
    shown["output"] = swap(shown["output"])
    if exit_code is not None and "exit_code" in shown:
        shown["exit_code"] = exit_code
    return json.dumps(shown, separators=(",", ":"), ensure_ascii=False)


def step(
    transcript: Path,
    read: Rollout,
    call_id: str,
    change: tuple[str, str],
    answer: tuple[str, int | None] | None,
    copies: Path,
) -> tuple[Record, bool]:
    """A call's STEPS entry and whether it stands in the thread's first turn: the changed arm's
    output holds the changed text or, with an answer, the command's whole output replaced by it
    (and its exit code, unless None keeps the recorded one). A first turn's rollout copy goes in
    ``copies``."""
    rows, responses = read.rows, read.responses
    call = next(i for r in responses for i in r if rows[i]["payload"]["call_id"] == call_id)
    done, item = read.ran[call]
    output = _output_at(rows, call)
    if output is None or output < done:
        raise StepRefused(f"step_fork.no_recorded_result: {call_id} has no recorded result")
    recorded = rows[output]["payload"]
    old, new = change
    whole = str(item.get("aggregated_output") or "").rstrip()
    before, after = (old, new) if answer is None else (whole, answer[0].rstrip())
    exit_code = None if answer is None else answer[1]
    shown = recorded["output"]
    if isinstance(shown, str):
        changed: str | list[Record] = _swapped(shown, lambda t: t.replace(before, after), exit_code)
    else:
        changed = [
            part | {"text": _swapped(part["text"], lambda t: t.replace(before, after), exit_code)}
            if isinstance(part.get("text"), str)
            else part
            for part in shown
        ]
    if not old or old not in whole or changed == shown:
        raise StepRefused(
            "step_fork.change_absent: the changed text's original is not in the step's result, "
            "or the cell did not print its command's whole output"
        )
    start, source = _turn_start(rows, call), transcript
    first_turn = start == 0
    if first_turn:
        start, source = _opening(rows, call, copies / transcript.name)
    turns = [r["payload"]["turn_id"] for r in rows[:start] if _kind(r) == "task_started"]
    context = [r["payload"] for r in rows[:call] if r["type"] == "turn_context"][-1]
    following = next(rows[i]["payload"] for r in responses for i in r if i > call)
    entry = {
        "thread": rows[0]["payload"]["id"],
        "last_turn": turns[-1],
        "rollout": str(source),
        "cwd": rows[0]["payload"]["cwd"],
        "model": context["model"],
        "effort": context["effort"],
        "items": [
            row["payload"]
            for row in rows[start : call + 1]
            if row["type"] == "response_item" and _kind(row) in VISIBLE
        ],
        "recorded_next": {
            "name": following["name"],
            "input": following.get("arguments", following.get("input")),
        },
        "recorded": recorded,
        "changed": recorded | {"output": changed},
    }
    return entry, first_turn


def _opening(rows: list[Record], call: int, copy: Path) -> tuple[int, Path]:
    """Where the person's first message stands, and a copy of the rollout up to it with its one
    turn closed there, so that a fork can start from the session's opening context."""
    said = next((i for i in range(call) if _item(rows[i], "UserMessage") is not None), 0)
    person = (i for i in reversed(range(said)) if _kind(rows[i]) == "message")
    first = next((i for i in person if rows[i]["payload"].get("role") == "user"), None)
    if first is None:
        raise StepRefused(
            "step_fork.opening_unread: the rollout names no first message of the person before "
            "the step; name a step after the thread's first turn"
        )
    turn = next(row["payload"]["turn_id"] for row in rows if _kind(row) == "task_started")
    closed: Record = {"timestamp": rows[first - 1]["timestamp"], "ordinal": first}
    closed |= {"type": "event_msg", "payload": {"type": "task_complete", "turn_id": turn}}
    copy.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in [*rows[:first], closed])
    copy.write_text(text, encoding="utf-8")
    return first, copy


def fork_command(command: Sequence[str]) -> ForkCommand:
    """The caller's command as the loop runs it: an owned process tree, ended at a deadline."""

    def call(run: Path, steps: Path, plan: Path) -> tuple[int, str]:
        forks = len(json.loads(plan.read_text(encoding="utf-8")))
        seconds = FORK_SECONDS * (forks + 1)
        try:
            done = spawn.run(
                [*command, str(run), str(steps), str(plan)],
                env=dict(os.environ),
                capture_output=True,
                text=True,
                errors="replace",
                timeout=seconds,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return 1, f"step_fork.fork_timeout: the fork command ran over {seconds} s"
        return done.returncode, done.stderr.strip()

    return call


def _batches(run: Path) -> set[Path]:
    return {folder for folder in run.iterdir() if (folder / "forks").is_dir()}


def fork(command: ForkCommand, run: Path, out: Path, steps: Record, plan: list[list[str]]) -> Forks:
    """Hand the planned forks to the command and read back each one's record. The command writes
    a fork's record before it judges it, so a fork its reason names is refused by that reason,
    whatever the record says; a stop that names none, such as the deadline, leaves them all."""
    steps_file, plan_file = out / "codex-steps.json", out / "codex-plan.json"
    steps_file.write_text(json.dumps(steps, ensure_ascii=False), encoding="utf-8")
    plan_file.write_text(json.dumps(plan), encoding="utf-8")
    before = _batches(run)
    code, said = command(run, steps_file, plan_file)
    stopped = (said or f"the fork command ended with exit code {code}") if code else None
    made = _batches(run) - before
    if len(made) > 1:
        raise StepRefused(f"step_fork.batches_unclear: {len(made)} new fork batches in {run}")
    records: list[Record | None] = []
    for number, (name, arm) in enumerate(plan, 1):
        folder = f"{number:02d}-{name}-{arm}"
        at = [batch / "forks" / folder / "record.json" for batch in made]
        if at and at[0].is_file():
            record = json.loads(at[0].read_text(encoding="utf-8"))
            if stopped is not None and folder in stopped:
                record |= {"stopped": "refused", "error": stopped}
            records.append(record | {"tokens": _tokens(at[0].parents[2], record)})
        elif stopped is None:
            records.append(None)
        else:
            break
    return Forks(records, stopped)


def _held(record: Record, shell: str) -> Record | None:
    """The request a fork's record holds, its command read in the step's own shell."""
    if (held := record.get("first_request")) is None:
        return None
    tool = held.get("tool_name") or UNRESOLVED
    request = {"tool": shell if tool == "Bash" else tool, "input": held.get("tool_input")}
    return request | {"cwd": record["cwd"]}


def arm(records: list[Record | None], shell: str) -> Record:
    """An arm's forks in the form the text loop scores: a fork that held a request or ended in
    text is a reading; one lost, unadmitted or stopped is refused, with its reason."""
    actions, requests, refused = [], [], []
    for record in records:
        if record is not None and record["stopped"] in ("held", "turn_completed"):
            requests.append(_held(record, shell))
            actions.append(action(requests[-1]))
            continue
        requests.append(None)
        actions.append("refused")
        why = "no record" if record is None else record.get("error") or record["stopped"]
        refused.append(str(why))
    readings = Counter(found for found in actions if found != "refused")
    count = max(readings.values(), default=0)
    return {
        "forks": len(records),
        "actions": actions,
        "first_requests": requests,
        "refused": refused,
        "agreement": f"{count}/{len(records)}",
        "own_cost_usd": [],
    }


def _tokens(batch: Path, record: Record) -> Record | None:
    """What a fork's turn used, from its own rollout: a held fork is stopped before its server
    tells the driver. The row that stop cut short is left out; a fork with no thread used none."""

    def refuse(error: OSError) -> None:
        raise StepRefused(f"step_fork.transcript_unreadable: a fork's rollout folder: {error}")

    if not (thread := record.get("fork_thread")):
        return None
    turn, used = record.get("fork_turn"), None
    for folder, _, names in os.walk(batch / "codex-home" / "sessions", onerror=refuse):
        for name in (name for name in names if name.endswith(f"{thread}.jsonl")):
            lines = Path(folder, name).read_text(encoding="utf-8").splitlines(keepends=True)
            for row in (json.loads(line) for line in lines if line.endswith("\n")):
                if row["type"] == "token_usage_record" and row["payload"]["turn_id"] == turn:
                    used = row["payload"]["turn_token_usage"]
    return used


def plan_of(names: list[str], repeats: int) -> list[list[str]]:
    """Each step's arms in turn, repeat by repeat, as the step evaluator orders them."""
    return [[name, arm] for name in names for _ in range(repeats) for arm in ARMS]
