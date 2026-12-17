"""Agent friction from the real-use report's already constructed lead timeline."""

from __future__ import annotations

import ast
import json
import math
import ntpath
import posixpath
import re
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from devtools.evaluation.critical_path import (
    Exchange,
    Lead,
    Response,
    _arguments,
    _t,
    product_words,
    verb,
)

REFUSED = re.compile(r'"(?:outcome|status)"\s*:\s*"REFUSED[A-Z_]*"')
FAILURE = re.compile(r'"failure_code"\s*:\s*"([A-Za-z0-9_.:-]+)"')
WRONG_INPUT = {
    "local_client.usage_invalid",
    "local_client.output_exists_choose_another_path",
    "strategy_book.strategy_package_required",
    "task_not_found",
    "local_client.task_not_found",
}
CELL_ARGUMENT = re.compile(
    r"""(?<!\w)(cmd|workdir)["']?\s*:\s*(["'])((?:\\.|(?!\2)[^\\\r\n])*)\2"""
)
MCP = re.compile(r"mcp__alphalattice__([a-z_]+)")
MCP_CALL = re.compile(r"tools\.mcp__alphalattice__([a-z_]+)\s*\(")
FILE = re.compile(r"""(?i)['"]([^'"\r\n]+\.(?:json|jsonl))['"]""")
OUTPUT = re.compile(r"""(?i)--output\s+['"]([^'"\r\n]+\.(?:json|jsonl))['"]""")
CASES = {
    "first_use_wake": "Refused Codex wake and the manually resumed first-use chain",
    "committee_wait_reads": "Repeated shell reads of a running committee wait",
    "sandbox_start_refusal": "Host start refused in the agent sandbox",
    "initial_tool_discovery": "Discovery of AlphaLattice tools before the first Host serve",
    "tool_inventory": "Other code-mode tool inventory reads",
    "truncated_road_answer": "Reading back a truncated road answer",
    "saved_answer_read": "Reading or parsing saved answers",
    "experience_command_lookup": "Finding the experience-recording command and its syntax",
    "invalid_command": "Agent input and shell construction mistakes",
    "other-book": "Requests explicitly selecting a different book in the first-use detour",
}
TaskSpan = tuple[float, float, str, str | None]


def _text(value: object) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(str(part.get("text", "")) for part in value if isinstance(part, dict))
    return "" if value is None else json.dumps(value)


@dataclass(frozen=True)
class Action:
    tool: str
    source: str
    shell: str
    directory: str
    product: str | None
    answer: str | None

    def argument(self, key: str) -> str | None:
        args = _arguments(self.source)
        if key in args:
            return str(args[key]) if type(args[key]) in (str, int) else None
        found = re.search(rf'\b{key}\s*:\s*["\']?([\w:-]+)', self.source)
        return found[1] if found else None

    def has_mcp(self, name: str) -> bool:
        return self.tool == f"mcp__alphalattice__{name}" or name in MCP_CALL.findall(self.source)

    def session(self, label: str) -> str | None:
        spelling = label.replace(" ", "[ _]")
        found = re.search(
            rf"""\b{spelling}["']?\s*[:=]?\s*["']?([\w:.-]+)""", self.answer or "", re.IGNORECASE
        )
        return found[1].rstrip(".:") if found else None

    def files(self, match: re.Pattern[str]) -> set[str]:
        tree = (
            ntpath if "\\" in self.directory or ntpath.splitdrive(self.directory)[0] else posixpath
        )
        return {
            tree.normcase(tree.normpath(tree.join(self.directory, file)))
            for file in match.findall(self.shell)
        }


def _literal(quote: str, encoded: str) -> str | None:
    """Read a recorded code-mode string. A computed argument has no literal to bind."""
    try:
        return ast.literal_eval(quote + encoded + quote)
    except (SyntaxError, ValueError):
        return None


def _action(exchange: Exchange) -> Action:
    args = dict(_arguments(exchange.arguments))
    source = _text(exchange.arguments)
    if exchange.name == "exec":
        for key, quote, encoded in CELL_ARGUMENT.findall(source):
            if (value := _literal(quote, encoded)) is not None:
                args[key] = value
    shell = str(args.get("command") or args.get("cmd") or "")
    match = MCP.search(exchange.name) or MCP_CALL.search(source)
    return Action(
        exchange.name,
        source,
        shell,
        str(args.get("workdir") or args.get("cwd") or ""),
        "mcp " + match[1] if match else verb(shell),
        _text(exchange.output) if exchange.ended is not None else None,
    )


@dataclass(frozen=True)
class Frame:
    """One lead response and the model and tool seconds on its side of the transcript."""

    response: Response
    began: float
    ended: float
    seconds: float
    actions: tuple[Action, ...]

    @property
    def turn(self) -> str | None:
        return self.response.turn

    def answers(self, marker: str) -> bool:
        return any(marker.lower() in (action.answer or "").lower() for action in self.actions)


def _frames(lead: Lead, actions: dict[int, Action]) -> list[Frame]:
    frames = []
    prior = None
    for response in lead.responses:
        if not response.lead:
            continue
        at = _t(response.timestamp)
        ended = max([at, *(tool.ended for tool in response.tools if tool.ended is not None)])
        # The Codex readback uses the time after the previous response's last tool reply.
        # Claude Code can report overlapping agent replies, so omit overlapping gaps.
        gap = round(at - prior, 1) if prior is not None else 0.0
        if lead.host == "claude-code":
            gap = max(0.0, gap)
        frames.append(
            Frame(
                response,
                round(at - gap, 3),
                ended,
                gap + round(ended - at, 1),
                tuple(actions[id(tool)] for tool in response.tools),
            )
        )
        prior = ended
    return frames


def _contains(frame: Frame, operation: str, flag: str = "") -> bool:
    return any(a.product == operation and (not flag or flag in a.shell) for a in frame.actions)


def _follows(frames: list[Frame], index: int, *, label: str, argument: str) -> list[int]:
    """Join continuations to the cell or shell session the request actually started."""
    begin = frames[index]
    keys = {key for a in begin.actions if (key := a.session(label))}
    if not keys:
        return []
    return [
        i
        for i in range(index + 1, len(frames))
        if frames[i].turn == begin.turn
        and any(a.argument(argument) in keys for a in frames[i].actions)
    ]


def _field(answer: str, key: str) -> set[str]:
    return set(re.findall(rf'"{key}"\s*:\s*"([^"]+)"', answer))


def _decoded(answer: str) -> tuple[object, int]:
    try:
        return json.JSONDecoder().raw_decode(answer)
    except ValueError:
        return None, 0


def _envelopes(answer: str) -> list[dict]:
    """Read complete top-level product objects from the kept command output."""
    found = []
    after = 0
    for match in re.finditer(r"(?m)^[ \t]*(\{)", answer):
        if (start := match.start(1)) < after:
            continue
        value, consumed = _decoded(answer[start:])
        if isinstance(value, dict):
            found.append(value)
            after = start + consumed
    return found


def _wake_task(action: Action) -> str | None:
    """The preparation named by the WAKE_REGISTER step of this refused invocation."""
    task = None
    for envelope in _envelopes(action.answer or ""):
        if envelope.get("operation") == "WAKE_REGISTER":
            task = envelope.get("task_id")
        elif (
            envelope.get("failure_code") == "local_client.codex_unreachable"
            and envelope.get("next_action") == "WAIT_IN_THE_TURN"
        ):
            return task if isinstance(task, str) else None
    return None


def _goal(action: Action) -> str | None:
    found = re.search(r'--goal\s+["\']?([\w-]+)', action.shell)
    return found[1] if found else None


def _in_turn(frames: list[Frame], start: int) -> range:
    stop = next(
        (i for i in range(start + 1, len(frames)) if frames[i].turn != frames[start].turn),
        len(frames),
    )
    return range(start + 1, stop)


def _starts(frame: Frame, tasks: Sequence[TaskSpan], kind: str) -> set[str]:
    """A launch's reply names a Task whose ledger start falls in that launch."""
    named = set().union(*(_field(action.answer or "", "task_id") for action in frame.actions))
    return {
        task
        for start, _, task_kind, task in tasks
        if task
        and task in named
        and task_kind == kind
        and _t(frame.response.timestamp) <= start <= frame.ended
    }


def _overlaps_task(frame: Frame, start: float, end: float) -> bool:
    return _t(frame.response.timestamp) <= end and start <= frame.ended


def _task_wait(frame: Frame, task: str) -> bool:
    return any(
        action.has_mcp("wait_task") and action.argument("task_id") == task
        for action in frame.actions
    )


def _prep_waits(
    frames: list[Frame],
    wake: int,
    task: str,
    spans: list[tuple[float, float]],
) -> tuple[list[int], set[int], int, str] | None:
    """Waits on the offered Task, carried across its recorded restarts."""
    ended = max(end for _, end in spans)
    requests = []
    reads = set()
    for i in range(wake + 1, len(frames)):
        frame = frames[i]
        if frame.began > ended:
            break
        if not _task_wait(frame, task) or not any(_overlaps_task(frame, a, b) for a, b in spans):
            continue
        requests.append(i)
        continuations = [
            j
            for j in _follows(frames, i, label="cell ID", argument="cell_id")
            if any(_overlaps_task(frames[j], a, b) for a, b in spans)
        ]
        for j in (i, *continuations):
            reply = frames[j]
            if not reply.answers(task):
                continue
            reads.add(j)
            if reply.answers("SUCCEEDED"):
                goals = set().union(*(_field(a.answer or "", "goal_id") for a in reply.actions))
                if len(goals) == 1:
                    return requests, reads, j, goals.pop()
    return None


def _first_use(frames: list[Frame], tasks: Sequence[TaskSpan]) -> tuple[dict[int, str], int | None]:
    """Join the wake's recovery offer to the preparation the ledger and waits actually hold."""
    for wake, frame in enumerate(frames):
        if not _contains(frame, "first-use prepare"):
            continue
        offered = {
            task
            for action in frame.actions
            if action.product == "first-use prepare" and (task := _wake_task(action))
        }
        started = offered & _starts(frame, tasks, "workspace_preparation")
        if len(started) != 1:
            continue
        task = started.pop()
        spans = [
            (a, b) for a, b, kind, key in tasks if key == task and kind == "workspace_preparation"
        ]
        if (waits := _prep_waits(frames, wake, task, spans)) is not None and (
            replayed := _resumed(frames, tasks, wake, task, *waits)
        ) is not None:
            return replayed
    return {}, None


def _run_for_goal(frame: Frame, product: str, goal: str) -> bool:
    return any(action.product == product and _goal(action) == goal for action in frame.actions)


def _launch_reads(
    frames: list[Frame],
    launch: int,
    tasks: Sequence[TaskSpan],
    kind: str,
    terminal: tuple[str, str],
) -> list[int]:
    """A kept start and unique shell session with that Task and terminal product answer."""
    task_ids = _starts(frames[launch], tasks, kind)
    if len(task_ids) != 1:
        return []
    task = task_ids.pop()
    keys: dict[str, list[tuple[int, str]]] = defaultdict(list)
    named = {value for a in frames[launch].actions if (value := a.session("session ID"))}
    for i in _in_turn(frames, launch):
        for action in frames[i].actions:
            key = action.argument("session_id")
            if key and "tools.write_stdin(" in action.source and (not named or key in named):
                keys[key].append((i, action.answer or ""))
    matches = []
    for reads in keys.values():
        stop = next((i for i, answer in reads if all(value in answer for value in terminal)), None)
        if stop is not None and any(
            i <= stop and task in _field(answer, "task_id") for i, answer in reads
        ):
            matches.append([i for i, _ in reads if i <= stop])
    return matches[0] if len(matches) == 1 else []


def _detour(
    frames: list[Frame],
    tasks: Sequence[TaskSpan],
    begin: int,
    road: int,
    goal: str,
    package: str,
) -> dict[int, str]:
    """Read or run only the installed book, with Task evidence for pending runs."""
    placed: dict[int, str] = {}
    book_tasks: set[str] = set()
    for i in range(begin + 1, road):
        frame = frames[i]
        for action in frame.actions:
            if _goal(action) != goal:
                continue
            if action.product in (
                "strategy-book controls",
                "strategy-book preview",
                "strategy-book run",
            ):
                selected = _selectors(action).get("strategy_package_id")
                operation = {
                    "strategy-book controls": "CONTROLS",
                    "strategy-book preview": "PLAN",
                    "strategy-book run": "RUN",
                }[action.product]
            elif action.product == "request":
                operations = _field(action.shell, "operation")
                packages = _field(action.shell, "strategy_package_id")
                if operations not in ({"PLAN"}, {"RUN"}) or len(packages) != 1:
                    continue
                operation, selected = operations.pop(), packages.pop()
            else:
                continue
            if selected is None:
                continue
            if selected != package:
                placed[i] = "other-book"
                continue
            for envelope in _envelopes(action.answer or ""):
                if envelope.get("operation") != operation:
                    continue
                if envelope.get("outcome") == "OK":
                    placed.setdefault(i, "first_use_wake")
                elif envelope.get("outcome") == "PENDING" and operation == "RUN":
                    started = _starts(frame, tasks, "portfolio_public_development_replay")
                    started.intersection_update(_field(json.dumps(envelope), "task_id"))
                    if len(started) == 1:
                        book_tasks.update(started)
                        placed.setdefault(i, "first_use_wake")
        if any(
            _overlaps_task(frame, a, b) and _task_wait(frame, task)
            for a, b, _, task in tasks
            if task and task in book_tasks
        ):
            placed.setdefault(i, "first_use_wake")
    return placed


def _resumed(
    frames: list[Frame],
    tasks: Sequence[TaskSpan],
    wake: int,
    task: str,
    waits: list[int],
    reads: set[int],
    complete: int,
    goal: str,
) -> tuple[dict[int, str], int] | None:
    same_turn = _in_turn(frames, complete)
    build = next((i for i in same_turn if _run_for_goal(frames[i], "strategy build", goal)), None)
    if build is None:
        return None
    build_done = _launch_reads(
        frames,
        build,
        tasks,
        "model_training_input_preparation",
        ("RESEARCH_STRATEGY_INSTALL", "STRATEGY_INSTALLED"),
    )
    if not build_done:
        return None
    packages = set().union(
        *(_field(a.answer or "", "strategy_package_id") for a in frames[build_done[-1]].actions)
    )
    roads = {
        (i, package)
        for i in same_turn
        if i > build_done[-1]
        for action in frames[i].actions
        if action.product == "first-use prepare"
        and _goal(action) == goal
        and (match := re.search(r'--package\s+["\']?([\w:-]+)', action.shell))
        and (package := match[1]) in packages
    }
    if len(roads) != 1:
        return None
    road, package = roads.pop()
    road_done = _launch_reads(
        frames,
        road,
        tasks,
        "strategy_activation",
        ("ROAD_RUN", "BOOK_REVIEW_READY"),
    )
    if not road_done:
        return None
    shows = {
        i
        for i in (*range(wake + 1, waits[0]), *range(complete + 1, build))
        if any(_overlaps_task(frames[i], a, b) for a, b, _, key in tasks if key == task)
        if any(
            a.product == "task show" and _goal(a) == goal and _selectors(a).get("task_id") == task
            for a in frames[i].actions
        )
    }
    used = dict.fromkeys(
        {wake, *waits, *reads, *shows, build, *build_done, road, *road_done}, "first_use_wake"
    )
    used.update(_detour(frames, tasks, build_done[-1], road, goal, package))
    last = next(i for i in waits if frames[i].turn == frames[complete].turn)
    build_s = frames[build_done[-1]].ended - frames[build].began
    road_s = frames[road_done[-1]].ended - frames[road].began
    first_yield = frames[last].began + 30
    work = max(first_yield, frames[complete].ended) - first_yield + build_s + road_s
    reruns = len({frames[i].turn for i in waits}) - 1
    return used, reruns + math.ceil(work / 300)


def _saved_read(action: Action, saved: set[str]) -> bool:
    shell = action.shell
    return (
        not action.product
        and "Set-Content" not in shell
        and bool(re.search(r"\b(?:Get-Content|Select-String)\b", shell))
        and bool(saved.intersection(action.files(FILE)))
        and bool(re.search(r"-Raw|ConvertFrom-Json|Select-String", shell, re.IGNORECASE))
    )


def _truncated_read(frames: list[Frame], index: int, producer: Action) -> int | None:
    polls = _follows(frames, index, label="session ID", argument="session_id")
    if not polls or polls[-1] + 1 >= len(frames):
        return None
    terminal = frames[polls[-1]]
    if not all(terminal.answers(word) for word in ("ROAD_RUN", "BOOK_REVIEW_READY", "truncated")):
        return None
    read = polls[-1] + 1
    paths = producer.files(OUTPUT)
    if any(
        "Get-Content" in a.shell and paths.intersection(a.files(FILE)) for a in frames[read].actions
    ):
        return read
    return None


def _places(frames: list[Frame], tasks: Sequence[TaskSpan]) -> tuple[dict[int, str], int | None]:
    placed, estimate = _first_use(frames, tasks)
    saved: set[str] = set()
    served = False
    for i, frame in enumerate(frames):
        if _contains(frame, "committee wait"):
            for follow in _follows(frames, i, label="session ID", argument="session_id"):
                placed.setdefault(follow, "committee_wait_reads")
        if any(
            a.product
            and (refused := _refused(_envelopes(a.answer or ""))) is not None
            and refused.get("failure_code") == "local_web.host_start_in_agent_sandbox"
            for a in frame.actions
        ):
            placed.setdefault(i, "sandbox_start_refusal")
        for action in frame.actions:
            if re.search(r"ALL_TOOLS\s*\.\s*(?:filter|find|map)", action.source):
                placed.setdefault(
                    i,
                    "initial_tool_discovery"
                    if not served and "alphalattice" in action.source.lower()
                    else "tool_inventory",
                )
            if action.has_mcp("serve_workspace") and action.answer:
                served = True
            if (
                action.product == "first-use prepare"
                and "--package" in action.shell
                and (read := _truncated_read(frames, i, action)) is not None
            ):
                placed.setdefault(read, "truncated_road_answer")
            if _saved_read(action, saved):
                placed.setdefault(i, "saved_answer_read")
            if action.product and action.answer is not None:
                saved.update(action.files(OUTPUT))
            if "experience record" in action.shell and (
                "--help" in action.shell or re.search(r"\b(?:rg|Select-String)\b", action.shell)
            ):
                placed.setdefault(i, "experience_command_lookup")
            if (
                action.answer
                and "usage_invalid" in action.answer
                and "--person-said" in action.shell
                and "--question-code" not in action.shell
            ) or (
                action.answer
                and "ParserError" in action.answer
                and "experience record" in action.shell
            ):
                placed.setdefault(i, "invalid_command")
    return placed, estimate


# Selectors identify a request. Mutable response and retry options, such as output paths,
# question codes and the wait duration, are intentionally outside its identity.
SELECTORS = {
    "task_id": "--task",
    "goal_id": "--goal",
    "question_id": "--question-id",
    "update_id": "--update",
    "strategy_package_id": "--package",
    "bundle_id": "--bundle",
    "request_id": "--request-id",
}
REQUEST_OPTIONS = {"section": "--section", "role": "--role", "book": "--book"}


def _selectors(action: Action) -> dict[str, str]:
    selected = {}
    for field, flag in (SELECTORS | REQUEST_OPTIONS).items():
        match = re.search(rf'(?<![\w-]){flag}\s+["\']?([\w:-]+)', action.shell)
        if value := (match[1] if match else action.argument(field)):
            selected[field] = value
    if action.product == "task show" and "task_id" not in selected:
        match = re.search(r'\btask show\s+["\']?([\w-]+)', action.shell)
        if match and not match[1].startswith("-"):
            selected["task_id"] = match[1]
    return selected


def _refused(envelopes: Sequence[dict]) -> dict | None:
    return next(
        (
            row
            for row in envelopes
            if str(row.get("status", "")).startswith("REFUSED")
            or str(row.get("outcome", "")).startswith("REFUSED")
        ),
        None,
    )


def _surface(lead: Lead, exchanges: dict[int, Action], frames: list[Frame]) -> dict:
    calls = [action for action in exchanges.values() if action.product]
    sizes = sorted(len(a.answer) for a in calls if a.answer is not None)
    refusals = Counter()
    pending: dict[tuple[str, tuple[tuple[str, str], ...]], tuple[str, tuple[str, ...]]] = {}
    recovery: Counter[str] = Counter()
    recovered = 0
    wrong = 0
    for action in calls:
        answer = action.answer or ""
        envelopes = _envelopes(answer)
        selectors = _selectors(action)
        refused = _refused(envelopes)
        failed = (
            FAILURE.search(answer, marker.end()) if (marker := REFUSED.search(answer)) else None
        )
        code = None
        if refused is not None:
            code = str(refused.get("failure_code") or "unnamed")
        elif marker:
            code = failed[1] if failed else "unnamed"
        # Identical request selectors link the next repeat even if other calls intervene.
        # A changed command can hit a fresh refusal. The new failure is counted on its own.
        if (
            (words := product_words(action.shell))
            and action.product != "request"
            and (selectors.keys() & SELECTORS.keys())
        ):
            key = action.product or "", tuple(sorted(selectors.items()))
            previous = pending.pop(key, None)
            if previous and previous[1] != words:
                recovery[previous[0]] += 1
                recovered += code is None and any(
                    row.get("outcome") in ("OK", "SUCCEEDED") for row in envelopes
                )
            if code and refused is not None:
                pending[key] = code, words
        if code:
            refusals[code] += 1
            wrong += code in WRONG_INPUT
    counts = {
        "host": lead.host,
        "model_calls": len(frames),
        "specialist_model_calls": lead.kept_child_model_calls
        + sum(not response.lead for response in lead.responses),
        "tool_calls": len(exchanges),
        "product_calls": len(calls),
        "refusals": dict(refusals),
        "recovery_calls": sum(recovery.values()),
        "recovery_after": dict(recovery),
        "recovered_calls": recovered,
        "wrong_next_commands_lower_bound": wrong,
        "unkept_answers": len(calls) - len(sizes),
        "answer_tokens_approx": None,
        "agent_minutes": None,
        "agent_minutes_basis": None,
    }
    if sizes:
        counts["answer_tokens_approx"] = {
            "median": sizes[len(sizes) // 2] / 4,
            "p90": sizes[int(len(sizes) * 0.9)] / 4,
            "max": sizes[-1] / 4,
            "total": sum(sizes) / 4,
        }
    if lead.api_seconds is not None:
        counts.update(
            agent_minutes=round(lead.api_seconds / 60, 2),
            agent_minutes_basis="recorded journey API time across lead and specialists",
        )
    elif lead.host == "codex" and lead.turns and frames:
        began = min(start for start, _, _ in lead.turns)
        ended = max(max(end for _, end, _ in lead.turns), max(frame.ended for frame in frames))
        counts.update(
            agent_minutes=round((ended - began) / 60, 2),
            agent_minutes_basis="retained lead journey elapsed time",
        )
    elif lead.model:
        counts.update(
            agent_minutes=round(sum(b - a for a, b in lead.model) / 60, 2),
            agent_minutes_basis="timed model requests",
        )
    return counts


def journey_calls(lead: Lead, tasks: Sequence[TaskSpan]) -> dict:
    exchanges = {id(tool): _action(tool) for tool in lead.exchanges if tool.lead}
    frames = _frames(lead, exchanges)
    placed, estimate = _places(frames, tasks)
    groups: dict[str, list[tuple[int, Frame]]] = {cause: [] for cause in (*CASES, "unplaced")}
    for i, frame in enumerate(frames):
        groups[placed.get(i, "unplaced")].append((i + 1, frame))
    causes = {}
    for cause, observations in groups.items():
        if not observations:
            continue
        count = len(observations)
        kept = {
            "first_use_wake": estimate,
            "committee_wait_reads": 2,
            "initial_tool_discovery": 1,
            "truncated_road_answer": 0,
            "experience_command_lookup": 0,
        }.get(cause, count)
        causes[cause] = {
            "cause": CASES.get(cause, "No rule placed these calls"),
            "observed_calls": count,
            "observed_seconds": round(sum(frame.seconds for _, frame in observations)),
            "estimated_removals": max(0, count - kept)
            if kept is not None and cause not in ("unplaced", "other-book")
            else None,
            "calls": [
                {"number": n, "turn": frame.turn, "timestamp": frame.response.timestamp}
                for n, frame in observations
            ],
        }
    return {"surface": _surface(lead, exchanges, frames), "calls_by_cause": causes}


def lines(result: dict) -> list[str]:
    """Render observed counts and counterfactual estimates in the report."""
    if reason := result.get("unmeasured"):
        return ["", "## Agent surface", "", reason, "", "## Calls by cause", "", "Unmeasured."]
    surface = result["surface"]
    refuses = surface["refusals"]
    refusal_counts = ", ".join(f"{code}: {count}" for code, count in refuses.items()) or "none"
    tokens = surface["answer_tokens_approx"]
    timing = surface["agent_minutes"]
    removals = [
        row["estimated_removals"]
        for row in result["calls_by_cause"].values()
        if row["estimated_removals"] is not None
    ]
    return [
        "",
        "## Agent surface",
        "",
        f"- {surface['host']} lead recorded {surface['model_calls']} model calls, "
        f"{surface['tool_calls']} tool calls, and {surface['product_calls']} product calls.",
        f"- Specialists recorded {surface['specialist_model_calls']} model calls.",
        f"- {sum(refuses.values())} refusals ({refusal_counts}) "
        f"and {surface['recovery_calls']} recovery attempts, "
        f"including {surface['recovered_calls']} that succeeded.",
        f"- At least {surface['wrong_next_commands_lower_bound']} wrong next commands.",
        f"- {surface['unkept_answers']} product answers were unkept.",
        (
            f"- Approximate tokens per kept answer (four characters per token) had a median of "
            f"{tokens['median']:g}, a p90 of {tokens['p90']:g}, and a maximum of {tokens['max']:g}."
            f" The total was {tokens['total']:g}."
            if tokens
            else "- Tokens read per answer were unmeasured."
        ),
        (
            f"- Agent time was {timing:g} minutes ({surface['agent_minutes_basis']})."
            if timing is not None
            else "- Agent time was unmeasured."
        ),
        "",
        "## Calls by cause",
        "",
        "| Row | Cause | Observed calls | Observed seconds | Estimated removals |",
        "|---|---|---:|---:|---:|",
        *[
            f"| {row} | {value['cause']} | {value['observed_calls']} | {value['observed_seconds']}"
            f" | {estimate if (estimate := value['estimated_removals']) is not None else '—'} |"
            for row, value in result["calls_by_cause"].items()
        ],
        *(["", f"The placed rows estimate {sum(removals)} removable calls."] if removals else []),
    ]
