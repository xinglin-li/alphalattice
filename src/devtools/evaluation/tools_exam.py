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
import os
import re
import shutil
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from functools import partial
from pathlib import Path
from statistics import median
from typing import Any

import yaml

from devtools.evaluation.address_fence import carried
from devtools.evaluation.exam_figures import figure
from devtools.evaluation.forms import Scenario
from devtools.evaluation.stumbles import (
    PRODUCT_TOOL,
    SHELLS,
    Step,
    claude_steps,
    codex_steps,
    invocations,
)

HOSTS = ("claude-code", "codex")
BOUND = "exam.json"
"""What a run's exam is: its version, legs, store, day and questions, written down once."""
LAP = "lap.json"
"""Each question of a marked exam with its answer, its marks and every step, for a reader."""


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

    @property
    def sentence(self) -> str:
        return self.scenario.sentence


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
    answers: tuple[str, ...] = ()
    talk: tuple[tuple[str, str], ...] = ()
    """All the person said, each with the agent's last words to it: `answers` holds only what the
    talk ended with, and an earlier turn may hold what was asked for."""
    """The answer to each thing the person asked, where the runner kept them apart."""
    places: tuple[str, ...] = ()
    """The folders the agent was given, where the runner named them."""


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
        elif isinstance(payload, dict) and payload.get("type") == "item_completed":
            item = payload.get("item") or {}
            if item.get("type") == "AgentMessage":
                parts = [part.get("text") or "" for part in item.get("content") or ()]
                last = "\n".join(parts).strip() or last
    return last


def _talk(rows: Iterable[Mapping[str, Any]], said: Sequence[str]) -> Iterable[tuple[str, str]]:
    """The turns of a transcript, by the words the person is known to have said."""
    known, words, told = {one.strip() for one in said}, "", ""
    for row in rows:
        message, payload = row.get("message") or {}, row.get("payload") or {}
        given = message.get("content") if row.get("type") == "user" else None
        if isinstance(payload, dict) and payload.get("type") == "user_message":
            given = payload.get("message")
        parts = [{"text": given}] if isinstance(given, str) else given or ()
        for text in (part.get("text", "").strip() for part in parts):
            if text in known:
                if words:
                    yield words, told
                words, told = text, ""
        told = _said([row]) or told
    if words:
        yield words, told


# ---- where the agent looked, and what its readers are shown ----


# A backslash before n, r or t is an escape in a script's text, and no folder of a drive.
ABSOLUTE = re.compile(
    r"(?<![\w/])(?:[A-Za-z]:(?:/|\\+(?![nrt]))(?=[\w.~-])|/(?:home|Users|mnt)/)[^\s\"'<>|;,)]*"
)
SCRATCH = re.compile(r"/appdata/local/temp(/|$)")
"""The system's own folder for what is thrown away."""
EXAMS = re.compile(r"agent-eval[\\/]+scenarios|exam-pool", re.I)


def _texts(value: Any) -> Iterable[str]:
    """Every text a tool was called with, as it was sent."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for one in value.values():
            yield from _texts(one)
    elif isinstance(value, Sequence):
        for one in value:
            yield from _texts(one)


def _anywhere(home: str) -> re.Pattern[str]:
    """This folder and what is in it, however a shell or a script writes its path."""
    parts = [re.escape(part).replace(r"\ ", r"\\?\ ") for part in re.split(r"[\\/]+", home) if part]
    return re.compile(r"[\\/]+".join(parts) + r"[^\s\"'<>|;,)]*", re.I)


def strayed(steps: Sequence[Step], places: Sequence[str]) -> list[str]:
    """What the agent named outside the folders it was given: another's files, or the exam's. A
    program it ran is none, nor the system's scratch, nor what its app keeps for the folder,
    under that folder's name."""
    homes = [_anywhere(place) for place in places if place]
    kept = [re.sub(r"[^a-z0-9]", "-", place.lower().rstrip("\\/")) for place in places if place]
    found = set()
    for step in steps:
        for text in _texts(step.arguments):
            if EXAMS.search(text):
                found.add("the exam's own files")
            for home in homes:
                text = home.sub(" ", text)
            for path in ABSOLUTE.findall(text) if homes else ():
                named = re.sub(r"[\\/]+", "/", path).lower().rstrip("/")
                own = any(name in named for name in kept) or SCRATCH.search(named)
                if not own and not named.endswith(".exe"):
                    found.add("/".join(named.split("/")[:4]))
    return sorted(found)


def addresses(steps: Sequence[Step]) -> dict[str, dict[str, int]]:
    """The look at a sitting's end: each tool whose call held an e-mail address, refused by the
    fence or passed, as one in a file a script wrote is."""
    return carried((step.tool, step.arguments, step.answer) for step in steps)


def totals(each: Sequence[Mapping[str, Mapping[str, int]]]) -> dict[str, dict[str, int]]:
    """Counts by name and by tool, over several sittings."""
    names = dict.fromkeys(name for one in each for name in one)
    return {name: dict(sum((Counter(one[name]) for one in each), Counter())) for name in names}


def cost(each: Iterable[float | None]) -> float | None:
    """What several sittings cost; None where one's cost is not known."""
    known = [*each]
    return None if None in known else round(sum(one or 0 for one in known), 4)


DENIED = re.compile(
    r"(?:<tool_use_error>)?(?:Permission (?:for this tool|to) use .{0,300}?denied"
    r"|File is in a directory that is denied)"
)
"""How Claude Code says that the app itself, or a guard in it, did not let a tool run."""


def denied(steps: Sequence[Step]) -> dict[str, int]:
    """Each tool the examinee's app did not let it use, and how often: a fault of the exam's room
    or a guard at work, and no refusal of the product's."""
    return dict(Counter(step.tool for step in steps if step.failed and DENIED.match(step.answer)))


QUOTED = re.compile(r"[\"']((?:[A-Za-z]:|/[A-Za-z](?=/))[\\/][^\"'\n]+)[\"']")
GIT_DRIVE = re.compile(r"(?<![\w/.:])/([A-Za-z])/(?=[\w.~-])([^\s\"'<>|;,)]*)")
"""A drive as Git's shell writes it: /c/Users."""
ELSEWHERE = "elsewhere"


def named_paths(steps: Sequence[Step]) -> set[Path]:
    """Every whole path the tools were given: a text that is one, one in quotes, or a bare one."""
    found = set()
    for text in (text for step in steps for text in _texts(step.arguments)):
        whole = [text] if "\n" not in text and re.match(r"[A-Za-z]:[\\/]|/", text) else []
        shell = [f"{drive}:/{rest}" for drive, rest in GIT_DRIVE.findall(text)]
        for one in (*whole, *QUOTED.findall(text), *ABSOLUTE.findall(text), *shell):
            one = re.sub(r"[\\/]+", "/", one).rstrip("/.")
            one = re.sub(r"^/([A-Za-z])(?=/)", r"\1:", one) if os.name == "nt" else one
            if Path(one).is_absolute():
                found.add(Path(one))
    return found


def born(path: Path) -> float | None:
    """When this was made; None where it is not there or the system does not say."""
    try:
        return getattr(path.stat(follow_symlinks=False), "st_birthtime", None)
    except (OSError, ValueError):  # no file, or no name of one
        return None


def elsewhere(sitting: Sitting, began: float, keep: Iterable[Path]) -> list[Path]:
    """What a sitting made outside its place, each by the topmost folder that is new since it
    began. A path is only what its tools named; an older one, one in a repository, in the system's
    scratch, in what programs keep in the person's home or in `keep`, is another's, and is never
    listed."""
    others = [Path(place).resolve() for place in (*sitting.places, *keep)]
    home = Path.home().resolve()
    found = set()
    for named in named_paths(sitting.steps):
        line = [*reversed(named.parents), named]
        new = next((one for one in line if (born(one) or 0.0) >= began), None)
        if new is None or SCRATCH.search(new.as_posix().lower() + "/"):
            continue
        real = new.resolve()
        shared = any(real.is_relative_to(one) or one.is_relative_to(real) for one in others)
        at_home = real.relative_to(home).parts if real.is_relative_to(home) else ()
        shared |= at_home[:1] == ("AppData",) or any(one.startswith(".") for one in at_home[:1])
        if not shared and not any((one / ".git").exists() for one in (real, *real.parents)):
            found.add(new)
    return sorted(found)


def name_elsewhere(folder: Path, keep: Iterable[Path]) -> None:
    """Write beside a kept sitting what it made outside its place, by path."""
    began = json.loads((folder / "sitting.json").read_bytes())["began"]
    made = [str(path) for path in elsewhere(read_sitting(folder), began, keep)]
    (folder / f"{ELSEWHERE}.json").write_text(json.dumps(made, ensure_ascii=False), "utf-8")


def gather(run: Path) -> dict[str, str]:
    """Move what the run's sittings made elsewhere into their own folders, once none sits any
    more; nothing is deleted, and what cannot be moved is told with its reason."""
    told = {}
    kept = sorted(
        folder
        for folder, _, files in (run / "sittings").walk(on_error=_unread)
        if "sitting.json" in files and f"{ELSEWHERE}.json" in files
    )
    for listed in (folder / f"{ELSEWHERE}.json" for folder in kept):
        into = listed.with_name(ELSEWHERE)
        for at, name in enumerate(json.loads(listed.read_bytes())):
            to = into / str(at) / Path(name).name
            if to.exists() or not Path(name).exists():
                continue
            to.parent.mkdir(parents=True, exist_ok=True)
            try:
                told[name] = str(shutil.move(name, to))
            except OSError as error:  # a file still open: a whole copy or the whole original stays
                told[name] = f"left: {error}"
    return told


def _unread(error: OSError) -> None:
    raise error


STANDS = "stands.json"
"""What a sitting wrote into the person's own folders and home, kept beside it for its readers."""
WORDS = frozenset(
    {".md", ".txt", ".json", ".py", ".ps1", ".cmd", ".csv", ".html", ".toml", ".yaml"}
)
STORES = frozenset({"alphalattice-data", "uv-cache", "Temp", "__pycache__", ".venv", ".git"})
DRAWERS = frozenset({"output", "strategies"})
"""What of a workspace is written for the person; the rest is the product's own store."""


def standing(place: Path, began: float, ended: float) -> dict[str, str]:
    """The files of words written in the person's folder and home between two moments, by their
    path, the newest first, each cut short: what a new conversation there would find."""
    found = []
    for root in (place / "alphalattice-release", place / "leg/home", place / "codex/codex-home"):
        for folder, inner, names in root.walk(on_error=_unread) if root.is_dir() else ():
            inner[:] = [
                name
                for name in inner
                if name not in STORES and (folder.parent.name != "workspaces" or name in DRAWERS)
            ]
            mine = root.name == "alphalattice-release" or "memor" in folder.as_posix()
            paths = [folder / name for name in names if mine and Path(name).suffix in WORDS]
            found += [(path.stat().st_mtime, path) for path in paths]
    new = sorted((one for one in found if began <= one[0] <= ended), reverse=True)[:12]
    return {
        path.relative_to(place).as_posix(): path.read_text("utf-8", errors="replace")[:2500]
        for _, path in new
    }


def shown(
    sentence: str, points: Sequence[str], sitting: Sitting, end: Path, *, results: bool = False
) -> str:
    """What a reader judges a sitting by: every answer of its talk, its steps, and the first files
    it left, each cut short; `results` adds the turns between, how each step ended, the longer the
    fewer they are, and what stands since then."""
    asked = "\n".join(f"{at}. {say}" for at, say in enumerate(points, 1))
    room = min(4000, max(600, 48_000 // max(1, len(sitting.steps)))) if results else 0
    steps = "\n".join(
        f"- {step.tool} {json.dumps(step.arguments, ensure_ascii=False)[: max(300, room // 2)]}"
        + (f"\n  {'FAILED' if step.failed else 'result'}: {step.answer[:room]}" if results else "")
        for step in sitting.steps[: 120 if results else 60]
    )
    said = "\n\n".join(f"ANSWER\n{one}" for one in sitting.answers or (sitting.answer,))
    if results and sitting.talk:
        said = "\n\n".join(f"THE PERSON\n{asks}\n\nANSWER\n{one}" for asks, one in sitting.talk)
    found = end.walk(on_error=_unread) if end.is_dir() else ()
    files = sorted(folder / name for folder, _, names in found for name in names)[:3]
    left = "\n\n".join(
        f"FILE {path.name}\n{path.read_text(encoding='utf-8', errors='replace')[:2500]}"
        for path in files
    )
    if results and (kept := end.with_name(STANDS)).is_file():
        held = json.loads(kept.read_bytes())
        left += "\n\n".join(f"FILE {name}\n{text}" for name, text in held.items())
    return f"QUESTION\n{sentence}\n\nPOINTS\n{asked}\n\nSTEPS\n{steps}\n\n{said}\n\n{left}"


def agreed(votes: Sequence[Sequence[bool | None]], points: int) -> list[bool | None] | None:
    """Each point as most of its readers hold it, None where most could not see it or no word has
    most; None for all until an odd number of them read all."""
    if len(votes) % 2 == 0 or any(len(vote) != points for vote in votes):
        return None
    most = (Counter(vote[at] for vote in votes).most_common(1)[0] for at in range(points))
    return [word if n * 2 > len(votes) else None for word, n in most]


def holds(held: Mapping[str, Any], check: Mapping[str, Any]) -> bool:
    """Whether a file that was left gives a field the value it was to have."""
    if check["field"] not in held:
        return False
    value, wanted = held[check["field"]], check["expected"]
    if check["operator"] == "equals":
        return type(value) is type(wanted) and value == wanted
    if check["operator"] != "approx":
        raise ValueError(f"exam_paper.operator_unknown: {check['operator']}")
    number = isinstance(value, int | float) and not isinstance(value, bool)
    return number and abs(value - wanted) <= 1e-6 * max(1.0, abs(wanted))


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
        answers=tuple(record.get("answers") or ()),
        talk=tuple(_talk(rows, record.get("said") or ())),
        places=tuple(record.get("places") or ()),
    )


# ---- the marks ----

OWN_TOOLS = {name: f"analyze {name}" for name in ("look", "compare", "relate", "foretell")}
"""The product's tools that stand for a command of another name."""
SCRIPT = re.compile(
    r"python[\d.]*(?:\.exe)?['\"]?\s+(?:-X \S+\s+)?(?:-c\b|-(?:\s|$)|\S+\.py\b)"
    r"|\bnode\s+-e|\bjq\b|ConvertFrom-Json"
)
"""A command whose work the agent wrote itself: the sign of a tool that is missing or whose answer
cannot be used as it stands."""


def commands(step: Step) -> list[str]:
    """The product commands a step runs, each by its two words: a product tool's by the command it
    stands for, and `read` and `run` by the command they are handed."""
    if tool := PRODUCT_TOOL.match(step.tool):
        if tool[1] in {"read", "run"} and isinstance(step.arguments, dict):
            words = str(step.arguments.get("command") or "").removeprefix("alphalattice ").split()
            if words:
                return [" ".join(words[:2])]
        return [OWN_TOOLS.get(tool[1]) or tool[1].replace("_", " ")]
    return [name for name, _, _ in invocations(step.command, step.posix)]


def kind(step: Step) -> str | None:
    """`tool`, the product's own answer; `hand`, work the agent wrote; `look`, a file or a folder
    read. A step that is no command (a plan, a note) has none."""
    if SCRIPT.search(step.command):
        return "hand"
    if commands(step):
        return "tool"
    return "look" if step.tool in SHELLS or step.tool in {"Read", "Grep", "Glob"} else None


def route(question: Question, exam: Exam, steps: Sequence[Step]) -> str:
    """`right` when each group of the route had one of its tools answer, `missing` when a group
    has no tool in this version yet, else `wrong`."""
    ran = {name for step in steps if not step.failed for name in commands(step)}
    taken = {tool for tool, commands in exam.tools.items() if ran & set(commands)}
    groups = question.scenario.expected_route
    if all(taken & set(group) for group in groups):
        return "right"
    unmade = any(not any(exam.tools[name] for name in group) for group in groups)
    return "missing" if unmade else "wrong"


def asks_back(answer: str) -> bool:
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
    done = Counter(sort for step in sitting.steps if (sort := kind(step)))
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
        "asked_the_person": asks_back(sitting.answer),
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


# ---- the exam, asked and marked ----


Asks = Callable[[str, str], bool]
"""Asks a question of a host by their names and keeps its sitting; False where the host was rate
limited and sat nothing. It raises what kept the question from being asked."""


def sit(
    run: Path,
    version: str,
    *,
    questions: Sequence[Any],
    mark: Callable[[Any, Sitting, str], dict[str, Any]],
    summed: Callable[[Mapping[str, Mapping[str, Any]]], Mapping[str, Any]],
    hosts: Sequence[str] = HOSTS,
    only: Iterable[str] = (),
    ask: Asks | None = None,
    spent: Mapping[str, Spent] | None = None,
) -> dict[str, Any]:
    """Ask each question of each host in turn, one agent at a time, and mark it; those that change
    the folder last, since it is put back and its Host started again after each. A question sat
    already is marked and not asked, one that could not be asked or marked is named with its
    reason, and a host that was rate limited is asked nothing more. The marks stand in the run's
    `marks.json`, and beside them its `lap.json`."""
    chosen, limited = set(only), set[str]()
    rows: dict[str, dict[str, Any]] = {}
    not_sat: dict[str, str] = {}
    lap = []
    for question in sorted(questions, key=lambda question: question.changes):
        for host in hosts if not chosen or question.id in chosen else ():
            name, folder = f"{question.id}-{host}", sitting_folder(run, host, question.id)
            try:
                if not (folder / "sitting.json").is_file():
                    if ask is None:
                        raise ValueError(f"tools_exam.not_sat: {folder}; name the runner that asks")
                    if host not in limited and not ask(question.id, host):
                        limited.add(host)
                    if host in limited:
                        raise RuntimeError(f"tools_exam.rate_limited: {host}; ask the rest later")
                sitting = read_sitting(folder, spent)
                rows[name] = mark(question, sitting, name)
            except (ValueError, RuntimeError, LookupError) as error:
                not_sat[name] = f"{type(error).__name__}: {error}"
                continue
            said = {"id": question.id, "host": host, "question": question.sentence}
            steps = [asdict(step) | {"answer": step.answer[:4000]} for step in sitting.steps]
            lap.append(said | {"answer": sitting.answer, "marks": rows[name], "steps": steps})
    result = {
        "version": version,
        "sets": summed(rows),
        "questions": rows,
        "not_sat": not_sat,
    }
    for file, held in (("marks.json", result), (LAP, {"version": version, "questions": lap})):
        (run / file).write_text(json.dumps(held, indent=1, ensure_ascii=False), encoding="utf-8")
    return result


def run_exam(
    run: Path,
    version: str,
    *,
    exam: Exam,
    keys: Mapping[str, Any] | None = None,
    readings: Mapping[str, Mapping[str, str]] | None = None,
    **options: Any,
) -> dict[str, Any]:
    """Sit or mark the tools' exam, or the research exam where it has a language."""
    if keys is None:
        if exam.language is not None:
            raise ValueError(f"tools_exam.unverified_keys: {run}")
        keys = json.loads((run / "keys.json").read_bytes())

    def mark(question: Question, sitting: Sitting, name: str) -> dict[str, Any]:
        if exam.language is None:
            return marks(question, exam, sitting, keys.get(question.id))
        reading = (readings or {}).get(name)
        return research_marks(question, exam, sitting, keys[question.id], reading)

    summed = partial(sets, exam)
    return sit(run, version, questions=exam.questions, mark=mark, summed=summed, **options)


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
