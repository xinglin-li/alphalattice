"""Every stumble of a real use, named by its step, and every answer sent as the person's.

Both hosts' transcripts, the lead's and each specialist's, become one list of `Step`s (a tool
call and its kept result), and `stumbles` judges each step by the product call's own answer:
- `product`: the answer refuses, or a part the product attached to it does (`ATTACHED`); a record
  the answer lists, or a file read back beside it, is no refusal;
- `unreadable`: the kept text cuts the answer, or shows it where a file read beside it may be its
  source, so its outcome is not known;
- `command`: a product command failed in the product's words without refusing;
- `host`: a tool failed and no product text says why;
- `model`: the model's own refusal.
An admission still PENDING (exit 3) is no stumble and no recovery. `relayed` lists each answer sent
as the person's and whether its words stand in a message the person had sent by then.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from devtools.evaluation.critical_path import (
    EXECUTABLE,
    _hms,
    _shell_text,
    _t,
    command_words,
    shell_commands,
    verb,
)
from devtools.evaluation.journey_calls import _decoded, _text

PRODUCT_TOOL = re.compile(r"^mcp__(?:plugin_alphalattice_)?alphalattice__(\w+)$")
SHELLS = {"Bash", "PowerShell", "Shell"}
ATTACHED = ("attachment_preflight", "native_observation")
"""The parts the CLI attaches to an accepted answer that refuse on their own."""
PRODUCT_TEXT = re.compile(
    r'usage: alphalattice|"surface_version"|[\\/]alphalattice[\\/][\w\\/]+\.py"'
)
NOT_RUN = re.compile(r"FullyQualifiedErrorId|command not found")
"""A shell that never ran the command, whatever exit it reports."""
READER = re.compile(
    r"[(&$ ]*(?:(?:do|then|else|if|while|time|!|timeout\s+\S+)\s+)*"
    r"(?:(?:cat|type|gc|get-content|more|less|jq|bat|nl)\b(?!\s*>)"
    r"|(?:grep|rg|findstr|select-string|sls|sed|awk)\b"
    r"|(?:head|tail)\b(?:\s+-\w+|\s+\d+)*\s+[^\s|;&<>\d-])",
    re.IGNORECASE,
)
"""A command that prints a file, behind its shell keywords, and code that opens one."""
OPENS = re.compile(r"\bopen\(|read_text|ReadAllText", re.IGNORECASE)
PASSES = {"head", "tail", "tee", "cat", "more", "out-string", "out-host", "tee-object"}
PASSES |= {"select-object"}
"""What prints the lines a pipe feeds it."""
REDIRECTED = re.compile(r"[1*]?>{1,2}(?!&)(.*)")
DATA_FILE = re.compile(r"\.(?:jsonl?|ya?ml|txt|log|md|csv|out|tmp)$", re.IGNORECASE)
CODEX_FAILED = re.compile(r"Script failed|failed to ")
"""How Codex opens the output of a call it could not run."""
CONFIRMATION = re.compile(r'\\?"person_confirmation\\?"\s*:\s*')
QUESTION = ("question_code", "question", "question_id")
SCRIPT = re.compile(r"\.(?:sh|ps1|cmd|bat)$", re.IGNORECASE)


@dataclass(frozen=True)
class Step:
    """One tool call with its kept result: `call` is the host's id of the call, `row` the
    transcript's own record of it (Claude Code's row uuid, the item a Codex cell ran)."""

    began: float
    ended: float
    role: str
    session: str
    call: str | None
    row: str | None
    tool: str
    arguments: Any
    answer: str
    failed: bool = False
    pending: bool = False
    posix: bool = True
    unbound: bool = False

    @property
    def command(self) -> str:
        found = self.arguments.get("command") if isinstance(self.arguments, dict) else None
        return found if self.tool in SHELLS and isinstance(found, str) else ""


type Judged = tuple[Step, list[tuple[str, str, str]], list[str]]
"""A step, its stumbles as (kind, verb, code), and the product commands it saw succeed."""


def claude_steps(rows: Sequence[dict[str, Any]], role: str, session: str) -> Iterator[Step]:
    """A Claude Code session's steps; a row another call opened (`parent_tool_use_id`) is that
    specialist's."""
    uses: dict[str, tuple[float, str, str | None, str, Any]] = {}
    spawned: dict[str, str] = {}
    for r in rows:
        at, message = _t(r["timestamp"]), r.get("message") or {}
        parent = r.get("parent_tool_use_id")
        whose = spawned.get(str(parent), "subagent") if parent else role
        if r.get("type") == "assistant" and message.get("stop_reason") == "refusal":
            yield Step(at, at, whose, session, None, r.get("uuid"), "model", {}, "")
        parts = message.get("content") if isinstance(message.get("content"), list) else []
        for part in parts:
            if part.get("type") == "tool_use":
                key, args = str(part["id"]), part.get("input") or {}
                if isinstance(args, dict) and args.get("subagent_type"):
                    spawned[key] = str(args["subagent_type"])
                uses.setdefault(key, (at, whose, r.get("uuid"), str(part.get("name")), args))
            elif part.get("type") == "tool_result" and part.get("tool_use_id") in uses:
                key = str(part["tool_use_id"])
                began, whose, row, tool, args = uses.pop(key)
                answer = _text(part.get("content"))
                yield Step(
                    *(began, at, whose, session, key, row, tool, args, answer),
                    failed=bool(part.get("is_error")),
                    pending=bool(re.match(r"Exit code 3\b", answer)),
                    posix=tool != "PowerShell",
                )


def codex_steps(
    records: Sequence[dict[str, Any]],
    role: str,
    command_calls: Mapping[int, str] | None = None,
    direct: set[str] | None = None,
) -> Iterator[Step]:
    """A Codex thread's steps: each command, product tool and file change under the call that ran
    it (the cell's first call when a later `wait` resumed it), and each call Codex could not
    run."""
    session = str((records[0].get("payload") or {}).get("id"))
    calls: dict[str, dict[str, Any]] = {}
    cells: dict[str, str] = {}
    items = []
    for index, r in enumerate(records):
        payload = r.get("payload") or {}
        kind = payload.get("type") if isinstance(payload, dict) else None
        if kind in ("custom_tool_call", "function_call"):
            asked = payload.get("input" if kind == "custom_tool_call" else "arguments")
            call = {"began": _t(r["timestamp"]), "name": str(payload.get("name")), "asked": asked}
            calls.setdefault(str(payload["call_id"]), call)
        elif kind in ("custom_tool_call_output", "function_call_output"):
            key = str(payload["call_id"])
            if (call := calls.get(key)) is None:
                continue
            call["ended"], call["answer"] = _t(r["timestamp"]), _text(payload.get("output"))
            resumed = re.search(r'"cell_id"\s*:\s*"?(\w+)', str(call["asked"]))
            call["cell"] = cells.get(resumed[1], key) if resumed else key
            if running := re.match(r"Script running with cell ID (\w+)", call["answer"]):
                cells[running[1]] = call["cell"]
        elif kind == "item_completed":
            items.append((index, _t(r["timestamp"]), payload))

    def caller(at: float) -> str | None:
        """The latest call open at `at`: the one whose code ran the item."""
        within = [k for k, c in calls.items() if c["began"] <= at <= c.get("ended", at)]
        key = max(within, key=lambda k: calls[k]["began"], default=None)
        return calls[key].get("cell", key) if key else None

    broken = set()
    for index, stamp, payload in items:
        if command_calls is not None and index not in command_calls:
            continue
        item, answer = payload.get("item") or {}, ""
        began = float(payload.get("started_at_ms") or stamp * 1000) / 1000
        ended = float(payload.get("completed_at_ms") or stamp * 1000) / 1000
        failed, pending, posix = item.get("status") == "failed", False, True
        if item.get("type") == "CommandExecution":
            tool, arguments = "Shell", {"command": _shell_text(item.get("command"))}
            answer = str(item.get("aggregated_output") or "")
            failed = item.get("exit_code") not in (0, None)
            pending = item.get("exit_code") == 3
            argv = item.get("command")
            shell = str(argv[0]) if isinstance(argv, list) and argv else ""
            posix = not re.search(r"(?i)powershell|pwsh|cmd(?:\.exe)?$", shell)
        elif item.get("type") == "McpToolCall":
            tool, arguments = (
                f"mcp__{item.get('server')}__{item.get('tool')}",
                item.get("arguments"),
            )
            result = item.get("result") or {}
            answer = _text(result.get("content") if isinstance(result, dict) else result)
            answer = answer or _text(item.get("error"))
        elif item.get("type") == "FileChange":
            tool, arguments = "apply_patch", item.get("changes")
            answer = str(item.get("stderr") or "")
        else:
            continue
        call = caller(began) if command_calls is None else command_calls[index]
        broken |= {call} if failed else set()
        yield Step(
            *(began, ended, role, session, call, item.get("id"), tool, arguments, answer),
            failed=failed,
            pending=pending,
            posix=posix,
        )
    for key, call in calls.items():
        if command_calls is not None:
            if direct is not None and key in direct and "answer" in call:
                tool = call["name"]
                yield Step(
                    call["began"],
                    call["ended"],
                    role,
                    session,
                    key,
                    None,
                    tool,
                    call["asked"],
                    call["answer"],
                    failed=bool(CODEX_FAILED.match(call["answer"])),
                    unbound=not bool(PRODUCT_TOOL.match(tool)),
                )
            continue
        # A cell that failed because a step inside it did is that step's stumble, listed once.
        if CODEX_FAILED.match(call.get("answer", "")) and call["cell"] not in broken:
            at, tool = (call["began"], call["ended"]), call["name"]
            yield Step(*at, role, session, key, None, tool, call["asked"], call["answer"], True)


def _invocation(
    words: Sequence[str], values: Mapping[str, str]
) -> tuple[str, list[str], bool] | None:
    """The product command one shell command runs: its two-word name, its words with the variables
    set before it filled in, and whether a script stands where the program would."""
    for program, script in ((EXECUTABLE, False), (SCRIPT, True)):
        at = next((i for i, word in enumerate(words) if program.search(word)), None)
        if at is None:
            continue
        while words[at + 1 : at + 2] and program.search(words[at + 1]):
            at += 1  # `uvx --from alphalattice alphalattice ...`
        given = [
            re.sub(r"\$\{?(\w+)\}?", lambda m: values.get(m[1], m[0]), word)
            for word in words[at + 1 :]
        ]
        name = command_words(given)
        return (name, given, script) if name else None
    return None


def invocations(command: str, posix: bool) -> list[tuple[str, list[str], bool]]:
    """Each product command a shell command runs, in order."""
    ran = shell_commands(command, powershell=not posix)
    return [found for words, values, _ in ran if (found := _invocation(words, values))]


def _printed(step: Step) -> list[str | None]:
    """What a step's shell text printed, in order: a product command's name for its own answer,
    read back from the file it was redirected to or not, and None for another file. A command
    whose answer goes elsewhere, or through a program that may change it, printed none."""
    lines: list[list[tuple[list[str], Mapping[str, str]]]] = []
    for words, values, piped in shell_commands(step.command, powershell=not step.posix):
        if piped and lines:
            if words[0].lower() not in PASSES:
                lines[-1].append((words, values))
        else:
            lines.append([(words, values)])
    saved: dict[str, str] = {}
    found: list[str | None] = []
    for line in lines:
        words, values = line[-1]
        if product := _invocation(words, values):
            kept = next(
                (
                    m[1] or "".join(words[i + 1 : i + 2])
                    for i, word in enumerate(words)
                    if (m := REDIRECTED.fullmatch(word))
                ),
                None,
            )
            if kept is None:
                found.append(product[0])
            else:
                saved[kept] = product[0]
        elif not any(_invocation(*command) for command in line) and any(
            READER.match(" ".join(each)) or OPENS.search(" ".join(each)) for each, _ in line
        ):
            own = (name for file, name in saved.items() if file and file in " ".join(words))
            found.append(next(own, None))
    return found


def _names_a_file(words: Sequence[str]) -> bool:
    """Whether a command a pipe feeds names a file: it may print that file, not what it was fed."""
    given = re.sub(r"(?:^|\s)[\d*]*>{1,2}\s*\S+", "", " ".join(words[1:])).split()
    operands = [word for word in given if not re.match(r"-|\d+\w?$", word)]
    if words[0].lower() in PASSES - {"select-object", "out-string", "out-host"}:
        return bool(operands)
    return bool(OPENS.search(" ".join(words))) or any(map(DATA_FILE.search, operands))


def _covered(step: Step) -> bool:
    """Whether a pipe carries a product command's answer into a command that names a file."""
    fed = False
    for words, values, piped in shell_commands(step.command, powershell=not step.posix):
        if fed and piped and _names_a_file(words):
            return True
        fed = _invocation(words, values) is not None or (fed and piped)
    return False


def _tail(line: str) -> dict[str, Any] | None:
    """The top-level members that an answer cut at its start still shows, the longest run of
    whole members that ends exactly where the answer does; None when they tell no outcome."""
    for member in re.finditer(r'"\w+": ', line):
        rest = "{" + line[member.start() :]
        value, used = _decoded(rest)
        if isinstance(value, dict) and used == len(rest):
            told = {"outcome", "status"} & value.keys() or _refuses(value.get("data"))
            return value if "surface_version" in value and told else None
    return None


def _shown(text: str) -> list[dict[str, Any] | None]:
    """Each answer the text shows, in order; None for one that never closes, or whose cut start
    took what tells its outcome."""
    found: list[tuple[int, dict[str, Any] | None]] = []
    after = 0
    for match in re.finditer(r"(?m)^[ \t]*(\{)", text):
        if (start := match.start(1)) < after:
            continue
        value, used = _decoded(text[start:])
        if isinstance(value, dict):
            found.append((start, value))
            after = start + used
        elif text.startswith('{"', start):
            found.append((start, None))
    for match in re.finditer(r"(?m)^.*\S", text):
        line = match[0].strip()
        if (
            line.endswith("}")
            and '": ' in line
            and line.count("}") > line.count("{")
            and _decoded(line)[1] != len(line)  # a whole answer may hold a brace in its words
        ):
            found.append((match.start(), _tail(line)))
    return [answer for _, answer in sorted(found, key=lambda each: each[0])]


def _names(step: Step) -> list[str]:
    """The product commands a step ran, in order; none when it is the host's own work."""
    if product := PRODUCT_TOOL.match(step.tool):
        return ["mcp " + product[1]]
    ran = invocations(step.command, step.posix)
    if names := [name for name, _, script in ran if not script]:
        return names
    if name := verb(step.command):  # a command the shell could not parse still names its verb
        return [name]
    if '"surface_version"' in step.answer:
        scripts = [name for name, _, _ in ran]
        return scripts or ([] if None in _printed(step) else [step.tool])
    return []


def _own(step: Step, names: list[str]) -> list[tuple[str, dict[str, Any] | None]]:
    """The answers a step's product commands gave, each with its command; None for one the text
    does not show whole. The CLI marks what it prints with its `surface_version`; an unmarked
    answer counts only where no file is read. Beside a file read an answer is a command's own only
    where its place in the text proves it: another program's saved answer is never taken for it."""
    if _covered(step):
        return [] if NOT_RUN.search(step.answer) else [(names[0], None)]
    shown = _shown(step.answer)
    marked = [a for a in shown if a is None or "surface_version" in a]
    printed = [] if PRODUCT_TOOL.match(step.tool) else _printed(step)
    if None not in printed:
        whole = [a for a in marked if a] or [
            a for a in shown if a and ("outcome" in a or "status" in a)
        ]
        named = names if len(names) == len(whole) else names[:1] * len(whole)
        cut = None in shown and len(whole) < len(names)
        return [*zip(named, whole, strict=True), *([(names[0], None)] if cut else [])]
    if not marked or NOT_RUN.search(step.answer) or "usage: alphalattice" in step.answer:
        return []
    own = [name for name in printed if name]
    if len(own) == 1:
        name = own[0]
        if printed[0] == name:
            return [(name, marked[0])]
        if printed[-1] == name:
            return [(name, marked[-1])]
        if len(marked) == 1:
            return [(name, marked[0])]
    return [(names[0], None)]


def _refuses(part: object) -> bool:
    return isinstance(part, dict) and (
        str(part.get("status", "")).startswith("REFUSED")
        or str(part.get("outcome", "")).startswith("REFUSED")
        or part.get("outcome") in ("INVALID_INPUT", "NO_HOST")
    )


def _refusal(answer: dict[str, Any]) -> str | None:
    """The code of an answer that refuses, "" when it names none; None when it does not refuse."""
    data = answer.get("data") if isinstance(answer.get("data"), dict) else {}
    # An answer cut at its start may keep no outcome of its own: its data repeats a refusal.
    kept = "outcome" in answer or "status" in answer
    if _refuses(answer) or (not kept and _refuses(data)):
        parts = [answer, data, answer.get("error_info")]
    else:
        attached = [holder.get(name) for holder in (answer, data) for name in ATTACHED]
        parts = [part for part in attached if _refuses(part)]
        if not parts:
            return None
    named = (p.get(key) for p in parts if isinstance(p, dict) for key in ("failure_code", "reason"))
    return next((code for code in named if isinstance(code, str) and code), "")


def _judge(step: Step) -> Judged:
    if step.unbound:
        # The output names the call; its shell command has no proved binding.
        answers = [answer for answer in _shown(step.answer) if answer is not None]
        refusals = []
        for answer in answers:
            output = answer.get("output")
            printed = (
                _shown(output)
                if isinstance(output, str) and type(answer.get("exit_code")) is int
                else [answer]
            )
            refusals.extend(
                ("product", step.tool, code)
                for item in printed
                if item is not None and (code := _refusal(item)) is not None
            )
        return step, refusals, []
    if step.tool == "model":
        return step, [("model", "refusal", "")], []
    names = _names(step)
    own = _own(step, names) if names else []
    whole = [(name, answer, _refusal(answer)) for name, answer in own if answer is not None]
    rows = [("product", name, code) for name, _, code in whole if code is not None]
    # Exit 3 is an answer still pending: only an answer that says so succeeded beside it.
    done = ("OK", "SUCCEEDED") if step.pending else ("OK", "SUCCEEDED", None)
    taken = [n for n, answer, code in whole if code is None and answer.get("outcome") in done]
    if rows:
        return step, rows, taken
    if names and (step.pending or any(a.get("outcome") == "PENDING" for _, a, _ in whole)):
        return step, [], taken
    if lost := next((name for name, answer in own if answer is None), None):
        return step, [("unreadable", lost, "")], taken
    never_ran = names and not own and NOT_RUN.search(step.answer)
    if step.failed or never_ran:
        said = step.answer.strip().splitlines()
        spoke = own or (not never_ran and PRODUCT_TEXT.search(step.answer))
        kind = "command" if names and spoke else "host"
        name = names[0] if names else step.tool
        return step, [(kind, name, said[-1][:160] if said else "")], []
    return step, [], taken


def judge(steps: Iterable[Step]) -> list[Judged]:
    """Each step judged once, in the order they were answered."""
    return [_judge(step) for step in sorted(steps, key=lambda s: s.ended)]


def _place(step: Step, people: Sequence[tuple[float, str]]) -> dict[str, Any]:
    """Where a step stands: whose, in which session and turn of the person's, and its ids."""
    turn = bisect_right([at for at, _ in people], step.began)
    ids = {"call": step.call, "row": step.row}
    return {"role": step.role, "session": step.session, "turn": turn, **ids}


def stumbles(judged: Sequence[Judged], people: Sequence[tuple[float, str]]) -> list[dict[str, Any]]:
    """Each stumble in the order it was answered: its time, kind, verb and code, where it stands,
    and the later call of the same product command in that session that succeeded, with the
    seconds from the stumble to that answer."""
    found = []
    for i, (step, rows, _) in enumerate(judged):
        for kind, name, code in rows:
            later = next(
                (
                    {"call": s.call, "seconds": round(s.ended - step.ended, 1)}
                    for s, _, taken in judged[i + 1 :]
                    if s.session == step.session and s.began >= step.ended and name in taken
                ),
                None,
            )
            row = {"at": _hms(step.ended), "kind": kind, "verb": name, "code": code}
            found.append({**row, **_place(step, people), "recovered": later})
    return found


def _confirmations(value: Any) -> Iterator[dict[str, Any]]:
    """Each `person_confirmation` in a call's arguments, a request written as text included."""
    if isinstance(value, dict):
        if isinstance(given := value.get("person_confirmation"), dict):
            yield given
        for part in value.values():
            yield from _confirmations(part)
    elif isinstance(value, list):
        for part in value:
            yield from _confirmations(part)
    elif isinstance(value, str):
        for name in CONFIRMATION.finditer(value):
            text = value[name.end() :]
            text = text.replace('\\"', '"') if name[0].startswith("\\") else text
            given, _ = _decoded(text)
            if isinstance(given, dict):
                yield given


def _flag(words: Sequence[str], name: str) -> str | None:
    for i, word in enumerate(words):
        if word == name and i + 1 < len(words):
            return words[i + 1]
        if word.startswith(name + "="):
            return word[len(name) + 1 :]
    return None


def _same_file(one: str, other: str) -> bool:
    a, b = (path.replace("\\", "/").removeprefix("./") for path in (one, other))
    return a == b or a.endswith("/" + b) or b.endswith("/" + a)


def _submitted(step: Step, earlier: Sequence[Step]) -> list[dict[str, Any]]:
    """The confirmations a product call submits: in its own arguments, or in the request file it
    names, as the host's file tool last wrote it. A file only a shell wrote, a here-document and
    piped text are not read: the transcript does not prove what they held at the call."""
    if PRODUCT_TOOL.match(step.tool):
        return [*_confirmations(step.arguments)]
    found = []
    for _, words, _ in invocations(step.command, step.posix):
        found += _confirmations(words)
        file = _flag(words, "--file")
        wrote = (_held(each, file) for each in reversed(earlier) if file)
        found += next((given for given in wrote if given is not None), [])
    return found


def _held(step: Step, file: str) -> list[dict[str, Any]] | None:
    """The confirmations in the file as a file tool's step left it, none when it only edited the
    file; None for a step that wrote another."""
    given = step.arguments if isinstance(step.arguments, dict) else {}
    if step.tool in ("Write", "Edit"):
        given = {str(given.get("file_path")): given}
    elif step.tool != "apply_patch":
        return None
    change = next((each for path, each in given.items() if _same_file(path, file)), None)
    if change is None:
        return None
    return [*_confirmations(change.get("content"))] if isinstance(change, dict) else []


def relayed(judged: Sequence[Judged], people: Sequence[tuple[float, str]]) -> list[dict[str, Any]]:
    """Each answer a product call sent as the person's (`--person-said`, `person_confirmation`):
    its question (the registered code, else the words asked, else its id), where it was sent, and
    whether its words `stands` in a message the person had sent by then, spaces aside. Nothing
    else is judged."""
    found = []
    for i, (step, rows, _) in enumerate(judged):
        names = _names(step)
        if not names or any(kind == "host" for kind, _, _ in rows):
            continue  # no product call, or one that never ran, sent nothing
        past = [
            each
            for each, _, _ in judged[:i]
            if each.session == step.session and each.ended <= step.began and not each.failed
        ]
        sent = [
            (name, said, [_flag(words, f) for f in ("--question-code", "--asked", "--question-id")])
            for name, words, _ in invocations(step.command, step.posix)
            if (said := _flag(words, "--person-said")) is not None
        ]
        sent += [
            (names[0], said, [given.get(k) for k in QUESTION])
            for given in _submitted(step, past)
            if isinstance(said := given.get("words"), str)
        ]
        # Spaces are not words: a wrapped or re-spaced message still holds them.
        before = [" ".join(text.split()) for at, text in people if at <= step.began]
        for name, said, asked in sent:
            words = " ".join(said.split())
            row = {"at": _hms(step.ended), "verb": name, "said": said}
            row["question"] = next((q for q in asked if q), None)
            row["stands"] = bool(words) and any(words in text for text in before)
            found.append({**row, **_place(step, people)})
    return found
