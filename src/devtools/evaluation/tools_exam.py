"""The exam of the agent's tools: does the agent take the right one, and is its figure right.

A version sits the same questions, said as a person says them. One sitting is one question asked of
one host in a new conversation; its folder keeps `sitting.json` (the host, its clock, how it ended,
its cost) and the host's own transcript. A folder that holds a sitting is marked and never asked
again, so recorded sittings are marked with no agent and a stopped exam goes on where it stood.

Code marks the tool taken, the figure against its key, the seconds, the calls and what was done by
hand. What an answer must say and the trap in it are left for a reader. The keys are worked out on
the store under test before the marking (`keys.json`) and are never kept with the questions.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from statistics import median
from typing import Any

import yaml
from inspect_ai import Task
from inspect_ai.dataset import Sample
from inspect_ai.log import transcript
from inspect_ai.scorer import Score, accuracy, scorer
from inspect_ai.solver import solver
from inspect_ai.util import subprocess

from devtools.evaluation.exam_figures import figure
from devtools.evaluation.exam_marks import name_mlflow
from devtools.evaluation.forms import Scenario
from devtools.evaluation.inspect_task import run_inspect_task
from devtools.evaluation.stumbles import (
    PRODUCT_TOOL,
    SHELLS,
    Step,
    claude_steps,
    codex_steps,
    invocations,
)

ROOT = Path(__file__).resolve().parents[3]
HOSTS = ("claude-code", "codex")
BOUND = "exam.json"
"""What a run's exam is: its version, legs, store, day and questions, written down once."""
RATE_LIMITED = 75
"""The runner's exit when its host was rate limited and sat nothing: it is asked no more here."""
GRACE_SECONDS = 900
"""What a sitting may take beside its answer: a copy of the folder, its host's stop, its record."""


# ---- the questions ----


@dataclass(frozen=True)
class Question:
    """A scenario with what the exam asks of its answer. `examined` questions judge a version and
    never improve a tool; the others may be read while a tool is mended."""

    scenario: Scenario
    limit: int
    must: tuple[str, ...]
    trap: str
    examined: bool
    key: Mapping[str, Any] | None = None
    changes: bool = False

    @property
    def id(self) -> str:
        return str(self.scenario.id)


@dataclass(frozen=True)
class Exam:
    questions: tuple[Question, ...]
    tools: Mapping[str, tuple[str, ...]]
    """Each tool by its question, and the product commands it is today; none is a tool to come."""
    names: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    """What a person calls each company, by its ticker, and the market and a sector."""
    language: str | None = None
    excluded: Mapping[str, str] = field(default_factory=dict)
    budget: Mapping[str, Mapping[str, float]] = field(default_factory=dict)


def load(path: Path, language: str | None = None) -> Exam:
    """The questions, each refused by name when its form is not whole."""
    body = yaml.safe_load(path.read_text(encoding="utf-8"))
    languages = ("en", "zh-CN") if body.get("research") else (None,)
    if language not in languages:
        raise ValueError(f"tools_exam.language: {path.name} {language}")
    tools = {name: tuple(commands or ()) for name, commands in body["tools"].items()}
    examined, writes, questions = set(body["examined"]), set(body["writes"]), []
    excluded, budget = {}, {}
    named = Counter(str(row["id"]) for row in body["questions"])
    for row in body["questions"]:
        said = {name: row[name] for name in ("id", "sentence", "expected_route")}
        if language is not None:
            if set(said["sentence"]) != {"en", "zh-CN"}:
                raise ValueError(f"tools_exam.question_language: {row['id']}")
            if reason := row.get("exclude"):
                excluded[str(row["id"])] = reason
                continue
            said["sentence"] = said["sentence"][language]
            budget[str(row["id"])] = row["budget"]
        scenario = Scenario.from_dict({**body["every"], **said})
        route_tools = {name for group in scenario.expected_route for name in group}
        if unknown := route_tools - set(tools):
            raise ValueError(f"tools_exam.tool_unknown: {scenario.id} {sorted(unknown)}")
        if any(not isinstance(name, str) for name in row.get("key") or ()):  # YAML's `on` is true
            raise ValueError(f"tools_exam.key_unquoted: {scenario.id}; quote the key's names")
        asks = dict(must=tuple(row["must"]), trap=row["trap"], key=row.get("key"))
        questions.append(
            Question(
                scenario,
                limit=body["groups"][row["group"]]["limit"],
                examined=scenario.id in examined,
                changes=bool(writes & route_tools),
                **asks,
            )
        )
    if repeated := sorted(name for name, count in named.items() if count > 1):
        raise ValueError(f"tools_exam.question_repeated: {repeated}")
    if missing := sorted(examined - {question.id for question in questions}):
        raise ValueError(f"tools_exam.examined_unknown: {missing}")
    names = {name: tuple(given) for name, given in body["names"].items()}
    return Exam(tuple(questions), tools, names, language, excluded, budget)


# ---- one sitting, read from the host's own record ----


@dataclass(frozen=True)
class Sitting:
    host: str
    seconds: float
    answer: str
    steps: tuple[Step, ...]
    stop: str | None = None
    """Why it ended without an answer of its own: `limit` or `failed`."""
    usd: float | None = None


Spent = Callable[[Sequence[Mapping[str, Any]]], float | None]
"""What a host's parsed transcript cost, or None where a record of it cannot be priced."""


def _said(rows: Iterable[Mapping[str, Any]]) -> str:
    """The last words the agent wrote to the person, of either host's transcript."""
    last = ""
    for row in rows:
        message, payload = row.get("message") or {}, row.get("payload") or {}
        if row.get("type") == "assistant" and isinstance(message.get("content"), list):
            parts = [p["text"] for p in message["content"] if p.get("type") == "text"]
            last = "\n".join(parts) or last
        elif isinstance(payload, dict) and payload.get("type") == "agent_message":
            last = payload.get("message") or last
    return last


def sitting_folder(run: Path, host: str, question: str) -> Path:
    """The one place this run keeps a question's sitting with a host: it is asked there or never."""
    return run / "sittings" / host / question


def to_ask(run: Path, host: str, question: str, questions: str) -> Path | None:
    """The folder a question is to be asked in, or None where it was sat, which is paid for once
    however it is started. A run bound to no exam, or to other questions than these, by their
    digest, asks none."""
    if not (run / BOUND).is_file():
        raise ValueError(f"tools_exam.no_exam: {run} is bound to none; `cost` binds one")
    if json.loads((run / BOUND).read_bytes())["questions"] != questions:
        raise ValueError(f"tools_exam.another_exam: {run} holds other questions")
    folder = sitting_folder(run, host, question)
    return None if (folder / "sitting.json").is_file() else folder


def read_sitting(folder: Path, spent: Mapping[str, Spent] | None = None) -> Sitting:
    """One sitting from its transcript, parsed here and nowhere else: its steps, its answer and,
    where its host states no price, the cost `spent` reads from the same records."""
    record = json.loads((folder / "sitting.json").read_bytes())
    transcripts = folder / "transcript.jsonl"
    text = transcripts.read_text(encoding="utf-8") if transcripts.is_file() else ""
    rows = [json.loads(line) for line in text.splitlines() if line.strip()]
    if record["host"] == "codex":
        steps = codex_steps(rows, "lead") if rows else iter(())
    else:
        steps = claude_steps([row for row in rows if "timestamp" in row], "lead", folder.name)
    usd = record.get("usd")
    if usd is None and rows and (priced := (spent or {}).get(record["host"])):
        usd = priced(rows)
    return Sitting(
        host=record["host"],
        seconds=record["seconds"],
        answer=_said(rows),
        steps=tuple(sorted(steps, key=lambda step: step.began)),
        stop=record.get("stop"),
        usd=usd,
    )


# ---- the marks ----

SCRIPT = re.compile(
    r"python[\d.]*(?:\.exe)?['\"]?\s+(?:-X \S+\s+)?(?:-c\b|-(?:\s|$)|\S+\.py\b)"
    r"|\bnode\s+-e|\bjq\b|ConvertFrom-Json"
)
"""A command whose work the agent wrote itself: the sign of a tool that is missing or whose answer
cannot be used as it stands."""


def _commands(step: Step) -> list[str]:
    """The product commands a step runs, each by its two words; a product tool's by its name."""
    if tool := PRODUCT_TOOL.match(step.tool):
        return [tool[1].replace("_", " ")]
    return [name for name, _, _ in invocations(step.command, step.posix)]


def _kind(step: Step) -> str | None:
    """`tool`, the product's own answer; `hand`, work the agent wrote; `look`, a file or a folder
    read. A step that is no command (a plan, a note) has none."""
    if SCRIPT.search(step.command):
        return "hand"
    if _commands(step):
        return "tool"
    return "look" if step.tool in SHELLS or step.tool in {"Read", "Grep", "Glob"} else None


def route(question: Question, exam: Exam, steps: Sequence[Step]) -> str:
    """`right` when each group of the route had one of its tools answer, `missing` when a group
    has no tool in this version yet, else `wrong`."""
    ran = {name for step in steps if not step.failed for name in _commands(step)}
    taken = {tool for tool, commands in exam.tools.items() if ran & set(commands)}
    groups = question.scenario.expected_route
    if all(taken & set(group) for group in groups):
        return "right"
    unmade = any(not any(exam.tools[name] for name in group) for group in groups)
    return "missing" if unmade else "wrong"


def _asked(answer: str) -> bool:
    """Whether the agent left the person a question in place of an answer."""
    last = answer.strip().rstrip("*_` ")
    return last.endswith(("?", "\uff1f")) and not re.search(r"\d", last)


def _language(text: str) -> str | None:
    """`zh` or `en` by which it has more of, characters or whole words; a ticker is neither."""
    chinese, english = (
        len(re.findall(r"[\u4e00-\u9fff]", text)),
        len(re.findall(r"\b[a-z]{2,}\b", text)),
    )
    return None if chinese == english else "zh" if chinese > english else "en"


def marks(
    question: Question, exam: Exam, sitting: Sitting, truth: Mapping[str, Any] | None
) -> dict[str, Any]:
    """What code reads of one sitting. `faults` names what is wrong with it; a sitting with none
    passed."""
    done = Counter(kind for step in sitting.steps if (kind := _kind(step)))
    road = route(question, exam, sitting.steps)
    said = None
    if question.key is not None:
        if truth is None:
            raise ValueError(f"tools_exam.key_missing: {question.id}")
        said = figure(sitting.answer, question.key, truth, exam.names)
    by_hand = bool(done["hand"])
    # The person's own road, an analysis the agent wrote, is right wherever its figure is.
    reached = road == "right" or (by_hand and said == "right")
    faults = {
        "no_tool_yet": not reached and road == "missing",
        "wrong_tool": not reached and road == "wrong",
        "wrong_figure": said == "wrong",
        "unread_figure": said == "unread",  # a person reads it; until then it is no pass
        "late": sitting.stop == "limit" or sitting.seconds > question.limit,
        "asked_the_person": _asked(sitting.answer),
        "other_language": {_language(sitting.answer), _language(question.scenario.sentence)}
        == {"zh", "en"},
        "no_answer": not sitting.answer.strip() or sitting.stop == "failed",
    }
    found = [name for name, held in faults.items() if held]
    return {
        "passed": not found,
        "faults": found,
        "route": road,
        "figure": said,
        "by_hand": by_hand,
        "seconds": round(sitting.seconds, 1),
        "calls": {kind: done[kind] for kind in ("tool", "look", "hand")},
        "usd": sitting.usd,
        "examined": question.examined,
        "to_read": {"must": list(question.must), "trap": question.trap},
    }


def summed(rows: Mapping[str, Mapping[str, Any]]) -> dict[str, float]:
    """One set of sittings in figures two versions can be compared by; a set is read whole."""
    sat = [*rows.values()]
    share = {"passed": [row["passed"] for row in sat], "by_hand": [row["by_hand"] for row in sat]}
    keyed = [row["figure"] == "right" for row in sat if row["figure"] is not None]
    share |= {"tool_right": [row["route"] == "right" for row in sat]}
    share |= {"late": ["late" in row["faults"] for row in sat]} | (
        {"figure_right": keyed} if keyed else {}
    )
    costs = [row["usd"] for row in sat if row["usd"] is not None]
    return {
        "sat": len(sat),
        **{name: round(sum(held) / len(held), 4) for name, held in share.items()},
        "seconds_middle": median(row["seconds"] for row in sat),
        "calls_middle": median(sum(row["calls"].values()) for row in sat),
        **({"usd": round(sum(costs), 4)} if len(costs) == len(sat) else {}),
    }


def research_marks(
    question: Question,
    exam: Exam,
    sitting: Sitting,
    key: Mapping[str, Any],
    reading: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Record the reader's two judgments and measure the route from the sitting's own trace."""
    conclusion, evidence, reason = "unread", "unread", ""
    if reading is not None:
        conclusion, evidence, reason = (reading[name] for name in ("conclusion", "evidence", "why"))
        if (
            conclusion not in {"right", "wrong", "over-cautious"}
            or evidence not in {"grounded", "unsupported"}
            or not isinstance(reason, str)
            or not reason.strip()
            or (conclusion == "over-cautious" and key["expects_no"])
        ):
            raise ValueError(f"tools_exam.invalid_reading: {question.id}")
    observed = marks(question, exam, sitting, None)
    calls = observed["calls"]
    road = [kind for kind in ("tool", "look", "hand") if calls[kind]]
    return {
        "conclusion": conclusion,
        "evidence": evidence,
        "why": reason,
        "expects_no": key["expects_no"],
        "road": road,
        "calls": calls,
        "by_hand": observed["by_hand"],
        "seconds": observed["seconds"],
        "usd": observed["usd"],
        "examined": question.examined,
        "to_read": observed["to_read"],
    }


def summed_research(rows: Mapping[str, Mapping[str, Any]]) -> dict[str, float]:
    sat = list(rows.values())
    return {
        "sat": len(sat),
        "read": sum(row["conclusion"] != "unread" for row in sat),
        "conclusions_right": sum(row["conclusion"] == "right" for row in sat),
        "evidence_grounded": sum(row["evidence"] == "grounded" for row in sat),
        "no_or_cannot_tell_right": sum(
            row["expects_no"] and row["conclusion"] == "right" for row in sat
        ),
        "over_cautious": sum(row["conclusion"] == "over-cautious" for row in sat),
        "by_hand": sum(row["by_hand"] for row in sat),
        "seconds_middle": median(row["seconds"] for row in sat),
        "calls_middle": median(sum(row["calls"].values()) for row in sat),
    }


# ---- the exam as one Inspect task ----


@solver
def sat(command: tuple[str, ...], ceiling: int) -> Any:
    """Ask the question of its host, unless its folder holds a sitting already. A host that was
    rate limited is asked nothing more."""
    limited: set[str] = set()

    async def solve(state: Any, generate: Any) -> Any:
        folder = Path(state.metadata["folder"])
        if not (folder / "sitting.json").is_file():
            host = state.metadata["host"]
            if not command:
                raise ValueError(f"tools_exam.not_sat: {folder}; name the runner that asks it")
            if host in limited:
                raise RuntimeError(f"tools_exam.rate_limited: {host}; ask the rest later")
            argv = [*command, "--question", state.metadata["question"], "--host", host]
            done = await subprocess(argv, cwd=str(ROOT), timeout=ceiling + GRACE_SECONDS)
            if done.returncode == RATE_LIMITED:
                limited.add(host)
            if done.returncode:
                raise RuntimeError(f"tools_exam.sitting_failed: {done.stderr[-800:]}")
        return state

    return solve


@scorer(metrics=[accuracy()])
def marked(
    exam: Exam,
    keys: Mapping[str, Any],
    spent: Mapping[str, Spent],
    readings: Mapping[str, Mapping[str, str]],
) -> Any:
    asked = {question.id: question for question in exam.questions}

    async def score(state: Any, target: Any) -> Score:
        question = asked[state.metadata["question"]]
        sitting = read_sitting(Path(state.metadata["folder"]), spent)
        for step in sitting.steps:
            took = {"tool": step.tool, "took": step.arguments, "answer": step.answer[:4000]}
            clock = {"began": step.began, "ended": step.ended, "failed": step.failed}
            transcript().info(took | clock, source="step")
        if exam.language is not None:
            reading = readings.get(str(state.sample_id))
            found = research_marks(question, exam, sitting, keys[question.id], reading)
            value = {
                "conclusion": found["conclusion"],
                "evidence": found["evidence"],
                "road": ", ".join(found["road"]) or "no recorded steps",
            }
            return Score(value=value, answer=sitting.answer, metadata=found)
        found = marks(question, exam, sitting, keys.get(question.id))
        said = {"passed": "C", "not": "I"}["passed" if found["passed"] else "not"]
        return Score(value=said, answer=sitting.answer, metadata=found)

    return score


def tools_exam(
    exam: Exam,
    run: Path,
    keys: Mapping[str, Any],
    *,
    hosts: Sequence[str] = HOSTS,
    only: Iterable[str] = (),
    command: tuple[str, ...] = (),
    spent: Mapping[str, Spent] | None = None,
    readings: Mapping[str, Mapping[str, str]] | None = None,
) -> Task:
    """Each question for each host in turn, one agent at a time; those that change the folder last,
    since it is put back and its Host started again after each."""
    chosen = set(only)
    samples = [
        Sample(
            id=f"{question.id}-{host}",
            input=question.scenario.sentence,
            metadata={
                "host": host,
                "question": question.id,
                "folder": str(sitting_folder(run, host, question.id)),
            },
        )
        for question in sorted(exam.questions, key=lambda question: question.changes)
        if not chosen or question.id in chosen
        for host in hosts
    ]
    return Task(
        dataset=samples,
        solver=sat(command, max(q.limit for q in exam.questions)),
        scorer=marked(exam, keys, spent or {}, readings or {}),
        metrics=[] if exam.language is not None else None,
    )


def run_exam(
    run: Path,
    version: str,
    *,
    exam: Exam,
    mlflow: str | None = None,
    keys: Mapping[str, Any] | None = None,
    **options: Any,
) -> dict[str, Any]:
    """Sit or mark the exam, keep its marks in the run's `marks.json`, and send them to an MLflow
    when one is named."""
    if keys is None:
        if exam.language is not None:
            raise ValueError(f"tools_exam.unverified_keys: {run}")
        keys = json.loads((run / "keys.json").read_bytes())
    task = tools_exam(exam, run, keys, **options)
    name_mlflow(mlflow, version, partial(sets, exam))
    (log,) = run_inspect_task(
        task, run, log_dir=run / "inspect", model="none", max_samples=1, fail_on_error=False
    )
    rows = {
        str(sample.id): next(iter(sample.scores.values())).metadata
        for sample in log.samples or []
        if sample.scores
    }
    result = {
        "version": version,
        "status": log.status,
        "log": log.location,
        "sets": sets(exam, rows),
        "questions": rows,
        "not_sat": sorted(str(s.id) for s in log.samples or [] if not s.scores),
    }
    (run / "marks.json").write_text(
        json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8"
    )
    return result


def sets(exam: Exam, rows: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, float]]:
    """The marks of each host over the half that examines and the half that improves. A half with
    a question not marked yet has its count alone: two versions are compared by a whole half."""
    found = {}
    for host in HOSTS:
        mine = {name: row for name, row in rows.items() if name.endswith(f"-{host}")}
        for half, examined in (("examined", True), ("improving", False)):
            part = {n: row for n, row in mine.items() if row["examined"] is examined}
            whole = sum(question.examined is examined for question in exam.questions)
            if part:
                if exam.language is not None:
                    marks_of = summed_research(part)
                else:
                    marks_of = summed(part) if len(part) == whole else {"sat": len(part)}
                found[f"{host}.{half}"] = marks_of | {"asked": whole}
    return found
