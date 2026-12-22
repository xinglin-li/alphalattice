"""One flywheel loop on either host: a run's friction steps, each forked with one changed text.

A friction step is a recorded tool result that failed (a product refusal, or any other error
that is not the product's own admission) and that the run later recovered from by a call of the
same invocation whose recorded result proves it succeeded, either a result with no error or the
product's admission (exit 3, outcome PENDING); a call with no recorded result proves nothing. Its
key, read through the step evaluator's one invocation, is that recovery's verb and the first
argument it gave that the failed call did not; with none, the next call whose invocation differs
from the failed call's. A plan may name a later recorded request as the key instead, one key for
both arms; the report names the request it replaced. Up to three are taken, one per distinct
refusal code first, or the steps a plan names by request id; a step with an agent in flight is
skipped, since its fork would be told that agent failed.

Each step is forked three times per arm by the step evaluator, the changed arm given the
recorded result with one proposed text in its place. Each fork's first request is held before it
runs, so the report shows what each fork proposed, never what it would have done. Where a build
changed the whole answer, a plan may give the changed arm that answer, from the file the changed
build wrote; the report carries the file's digest and its build. A fork's first
request matches when it holds the key, its verb and the key's argument, which does not establish
that the request would succeed; a fork that ends in text matches nothing; a refused fork leaves the
denominator and is reported. An arm with fewer than two readings, or cut short, is incomplete
and its step is dropped. The changed text gains when its arm matches the key at least twice more
than the recorded arm. Each fork's own cost is read, unrounded, before the next starts: the loop
starts no fork once its forks have spent the cap, nor after a fork that started a session and
has no cost; one fork's overshoot past the cap is reported. A fork runs in the step's own recorded
folder, and a change to that folder during a fork stops the run, naming the path.

A Codex rollout, known by its form, gives the same steps and is judged by the same rules
(codex_step). Its forks are run by the command --codex-fork names, in one batch after the Claude
Code steps; a run starts at most 18, each reported with its tokens, and a batch the command stops
ends the loop with its reason.

The loop proposes and measures; it changes no product text. Each proposal names where its
original text sits in the product's own text: its package and the message catalog it reads,
read once for every proposal.

Run from the checkout with the flywheel group:
PYTHONPATH=src uv run --group flywheel python -m devtools.evaluation.text_loop frictions \\
    TRANSCRIPT...
PYTHONPATH=src uv run --group flywheel python -m devtools.evaluation.text_loop run PLAN OUT \\
    --fresh-root FRESH [--codex-fork COMMAND ARGUMENT...]
PLAN is a JSON object. A step is named by its `at`: its row uuid, or on Codex its call id.
- transcripts: the recordings, Claude Code transcripts or Codex rollouts.
- changes: each step's [old, new].
- requests (optional): the tool request ids of the steps to run, in place of the first three.
- key_requests (optional): a step's later tool request id whose call is its key.
- answers (optional): a step's {file, build}, the changed build's own whole answer to the step's
  request; old must stand in the recorded result and new in the answer.
OUT is a new folder inside an active run allocation; FRESH is the fresh root, outside every
repository.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from functools import partial
from pathlib import Path

import devtools.evaluation.codex_step as codex_step
import devtools.evaluation.step_fork as step_fork
from alphalattice.kernel.identity import change_xxh3_128_hex
from devtools.evaluation.fork_points import in_flight, tool_result, tool_uses
from devtools.evaluation.step_fork import (
    ARMS,
    UNRESOLVED,
    Call,
    FolderChanged,
    Key,
    Record,
    Runner,
    StepRefused,
    action,
    invocation,
    matches,
    step_key,
)

FRICTIONS = 3
REPEATS = 3
GAIN = 2
READINGS = 2  # the fewest readings an arm needs to be read
LOOP_DOLLARS = 1.00
PRODUCT_ROOT = Path(__file__).resolve().parents[3]
# The text an agent meets is the product's own: its package and the message catalog it reads.
PRODUCT_PACKAGE = "src/alphalattice"
MESSAGE_CATALOG = "config/registries/messages.json"
SOURCE_SUFFIXES = frozenset({".py", ".json", ".yaml", ".yml", ".md", ".toml", ".js"})
# A product answer is one JSON object per line, its status first; these read a refusal and its code.
REFUSED = re.compile(r'^\s*\{"status": ?"REFUSED"')
CODE = re.compile(r'"failure_code": ?"([^"]+)"')
NEXT_ACTION = re.compile(r'"next_action": ?"([^"]+)"')
# The host prefixes a failed command's result with its exit code. The product exits 3 for a
# PENDING outcome (cli_contract.EXIT_CODES): admitted and still running, not a failure.
EXIT = re.compile(r"\AExit code (\d+)$", re.MULTILINE)
PENDING_EXIT = 3
FAILED = frozenset({"refused", "failed"})
RECOVERED = frozenset({"succeeded", "pending"})
HELP = frozenset({"--help", "-h"})  # a usage read's arguments: it recovers no operation


@dataclass(frozen=True)
class Friction:
    """A failed tool request the run recovered from, and the run's own successful call."""

    transcript: str
    host: str
    at: str
    request: str
    action: str
    code: str | None
    is_error: bool
    key: str
    key_arg: str | None
    key_exact: list[str] | None  # a removal-only recovery's whole remaining arguments
    key_request: str
    key_replaced: str | None = None  # the run's own key request, where the plan named another


def _text(block: Record) -> str:
    content = block.get("content")
    if isinstance(content, str):
        return content
    return "\n".join(part.get("text", "") for part in content or [] if isinstance(part, dict))


def _answer(line: str) -> Record | None:
    """A product answer line read whole as its top-level object; None for any other line, such
    as one the host cut short."""
    try:
        answer = json.loads(line)
    except json.JSONDecodeError:
        return None
    return answer if isinstance(answer, dict) else None


def outcome(block: Record | None) -> tuple[str, str | None]:
    """What a recorded result shows, and a refusal's code: "missing" when none was recorded,
    "refused" for a product refusal, "succeeded" for a result that is no error, "pending" for a
    product admission (exit 3 with an answer whose top-level outcome is PENDING), and "failed" for
    any other error, whatever its output holds."""
    if block is None:
        return "missing", None
    text = _text(block)
    answers = [line for line in text.splitlines() if line.lstrip().startswith('{"')]
    refusal = next((line for line in answers if REFUSED.search(line)), None)
    if refusal is not None:
        code = CODE.search(refusal) or NEXT_ACTION.search(refusal)
        return "refused", code.group(1) if code else "REFUSED"
    if not block.get("is_error"):
        return "succeeded", None
    exit_code = EXIT.match(text)
    if exit_code and int(exit_code.group(1)) == PENDING_EXIT:
        tops = (_answer(line) for line in answers)
        if any(top is not None and top.get("outcome") == "PENDING" for top in tops):
            return "pending", None
    return "failed", None


def recovers(request: Record, shown: str, name: str) -> bool:
    """Whether a later call recovers the failed operation: the same invocation, proven by its
    recorded result, and not a read of its usage (--help, -h), which runs nothing."""
    found = invocation(request)
    return shown in RECOVERED and found.verb == name and not HELP & set(found.args)


def _hazard(rows: list[Record], index: int) -> Record | None:
    """Why no fork reproduces the step at a transcript's row, or None."""
    if len(tool_uses(rows[index])) != 1:
        return {"skipped": "not_one_tool_request"}
    if waiting := in_flight(rows, index):
        return {"skipped": "agents_in_flight", "agents": waiting}
    return None


@dataclass(frozen=True)
class Recording:
    """A session's tool calls, each read from its own row's recorded folder, and its rollout when
    its form is Codex's."""

    calls: list[Call]
    rollout: codex_step.Rollout | None


def recording(transcript: Path) -> Recording:
    """A recorded session, its host read from its form."""
    if (rollout := codex_step.rollout(transcript)) is not None:
        return Recording(rollout.calls, rollout)
    rows = step_fork.transcript_rows(transcript)
    calls = [
        Call(
            at=row.get("uuid", ""),
            request=use["id"],
            ask={"tool": use["name"], "input": use.get("input"), "cwd": row.get("cwd")},
            block=tool_result(rows, use["id"]),
            hazard=partial(_hazard, rows, index),
        )
        for index, row in enumerate(rows)
        for use in tool_uses(row)
    ]
    return Recording(calls, None)


def _named_key(calls: list[Call], number: int, request: str) -> Key:
    """The key a plan names for the failed call at ``number``: a later request of its session."""
    later = calls[number + 1 :]
    named = next((call.ask for call in later if call.request == request), None)
    if named is None:
        raise StepRefused(
            f"step_fork.key_request_not_later: no call {request} follows "
            f"{calls[number].request} in its session; name a later recorded request"
        )
    if action(named) == UNRESOLVED:
        raise StepRefused(
            f"step_fork.key_request_unresolved: {request} ran no one command to read; "
            "name another later request"
        )
    key, _ = step_key(calls[number].ask, named, [named])
    if matches(key, calls[number].ask):
        raise StepRefused(
            f"step_fork.key_request_unchanged: {request} repeats the failed call; "
            "name a request that differs from it"
        )
    return key


def frictions(
    transcripts: list[Path],
    limit: int = FRICTIONS,
    requests: list[str] | None = None,
    keys: Mapping[str, str] | None = None,
    read: Callable[[Path], Recording] = recording,
) -> tuple[list[Friction], list[Record]]:
    """The run's friction steps, one per distinct refusal code first, or the steps named by
    request id in their given order; and those it skipped. ``keys`` names a step's key request."""
    found: list[Friction] = []
    skipped: list[Record] = []
    for transcript in transcripts:
        session = read(transcript)
        host, calls = "codex" if session.rollout else "claude-code", session.calls
        outcomes = [outcome(call.block) for call in calls]
        for number, call in enumerate(calls):
            shown, code = outcomes[number]
            if requests is not None and call.request not in requests:
                continue
            name = action(call.ask)
            # A requested call no one command can be read for is named, whatever it printed.
            if shown not in FAILED and (requests is None or name != UNRESOLVED):
                continue
            where = {"transcript": str(transcript), "at": call.at, "request": call.request}
            where["action"] = name
            if hazard := call.hazard():
                skipped.append(where | hazard)
                continue
            if name == UNRESOLVED:
                skipped.append(where | {"skipped": UNRESOLVED})
                continue
            later = range(number + 1, len(calls))
            back = next(
                (n for n in later if recovers(calls[n].ask, outcomes[n][0], name)),
                None,
            )
            if back is None:
                skipped.append(where | {"skipped": "no_recovery"})
                continue
            following = [after.ask for after in calls[number + 1 :]]
            key, position = step_key(call.ask, calls[back].ask, following)
            read_from = calls[back if position is None else number + 1 + position].request
            replaced = None
            if named := (keys or {}).get(call.at):
                key, read_from, replaced = _named_key(calls, number, named), named, read_from
            elif key.verb == UNRESOLVED:
                skipped.append(where | {"skipped": "key_unresolved", "key_request": read_from})
                continue
            found.append(
                Friction(
                    transcript=str(transcript),
                    host=host,
                    at=call.at,
                    request=call.request,
                    action=name,
                    code=code,
                    is_error=bool((call.block or {}).get("is_error")),
                    key=key.verb,
                    key_arg=key.arg,
                    key_exact=None if key.exact is None else sorted(key.exact),
                    key_request=read_from,
                    key_replaced=replaced,
                )
            )
    if requests is not None:
        return sorted(found, key=lambda friction: requests.index(friction.request)), skipped
    seen: set[str] = set()
    first, rest = [], []
    for friction in found:
        (first if friction.code and friction.code not in seen else rest).append(friction)
        if friction.code:
            seen.add(friction.code)
    return [*first, *rest][:limit], skipped


def _unreadable(error: OSError) -> None:
    raise error


class ProductText:
    """The product's own text, read once for every proposal: each line of its package and of
    its message catalog; an unreadable folder or a missing catalog raises."""

    def __init__(self, root: Path = PRODUCT_ROOT) -> None:
        files = [root / MESSAGE_CATALOG]
        for current, folders, names in os.walk(root / PRODUCT_PACKAGE, onerror=_unreadable):
            folders.sort()
            files += [Path(current) / name for name in sorted(names)]
        self.lines: list[tuple[str, int, str]] = []
        for path in files:
            if path.suffix not in SOURCE_SUFFIXES:
                continue
            # Undecodable bytes become replacement characters, which no proposed text holds.
            text = path.read_bytes().decode("utf-8", errors="replace")
            relative = path.relative_to(root).as_posix()
            self.lines += [(relative, n, line) for n, line in enumerate(text.splitlines(), 1)]

    def places(self, old: str) -> list[str]:
        """Each product line that holds the original text, as file:line."""
        return [f"{relative}:{n}" for relative, n, line in self.lines if old in line]


def score(arm: Record, key: Key, cwd: str, repeats: int = REPEATS) -> Record:
    """An arm's matches over its readings: a fork's first request holds the key or not; a refused
    fork leaves the denominator, a fork that ends in text has no request and misses, and an arm
    under two readings or cut short is incomplete."""
    pairs = zip(arm["actions"], arm["first_requests"], strict=True)
    readings = [request for found, request in pairs if found != "refused"]
    held = sum(matches(key, request and request | {"cwd": cwd}) for request in readings)
    return {
        "matches": held,
        "readings": len(readings),
        "match_rate": f"{held}/{len(readings)}",
        "agreement": arm["agreement"],
        "complete": len(readings) >= READINGS and arm["forks"] == repeats,
        "refused": arm["refused"],
        "actions": arm["actions"],
        "first_requests": arm["first_requests"],
        "own_cost_usd": arm["own_cost_usd"],
    }


def gain(arms: Record) -> bool:
    """The changed text gains when its arm matches at least twice more than the recorded arm."""
    return arms["changed"]["matches"] >= arms["recorded"]["matches"] + GAIN


@dataclass(frozen=True)
class Answer:
    """The changed build's whole answer to a step's request, and the exit code it ends with:
    the product's own for a pending answer, None (as recorded) for one that still refuses."""

    text: str
    exit_code: int | None

    def result(self, recorded: str) -> Record:
        """The answer as Claude Code records a command's result, ``recorded`` the step's own."""
        if self.exit_code is None:
            prefix = EXIT.match(recorded)
            return {"text": f"{prefix[0]}\n{self.text}" if prefix else self.text, "is_error": True}
        if self.exit_code:
            return {"text": f"Exit code {self.exit_code}\n{self.text}", "is_error": True}
        return {"text": self.text, "is_error": False}


def _answer_given(named: Record, new: str) -> tuple[Answer, Record]:
    """The answer a plan names, read from the changed build's file, and what the report keeps."""
    try:
        data = Path(named["file"]).read_bytes()
        text = data.decode("utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise StepRefused(
            f"step_fork.answer_unreadable: {named['file']}: {type(error).__name__}; "
            "name the file the changed build wrote"
        ) from error
    if not new or new not in text:
        raise StepRefused(
            f"step_fork.answer_lacks_the_change: the changed text is not in {named['file']}; "
            "name the changed build's own answer to the step's request"
        )
    tops = [_answer(line) or {} for line in text.splitlines()]
    pending = any(top.get("outcome") == "PENDING" for top in tops)
    refused = any(top.get("status") == "REFUSED" for top in tops)
    kept = {"file": named["file"], "build": named["build"], "xxh3_128": change_xxh3_128_hex(data)}
    return Answer(text, None if refused else PENDING_EXIT if pending else 0), kept


def _read(entry: Record, friction: Friction, arms: Record, cwd: str, following: Record) -> None:
    """A step's entry with each arm scored against its key and the recorded next request."""
    exact = None if friction.key_exact is None else frozenset(friction.key_exact)
    key = Key(friction.key, friction.key_arg, exact)
    entry["arms"] = {arm: score(arms[arm], key, cwd) for arm in ARMS}
    entry["recorded_next"] = {"action": action(following), "holds_the_key": matches(key, following)}


def _judged(entry: Record, stop: str | None = None) -> str:
    """The step's outcome: an incomplete arm, by what stopped the loop when that is why, or
    whether its changed text gains."""
    if not all(entry["arms"][arm]["complete"] for arm in ARMS):
        return f"incomplete: {stop}" if stop else "dropped: an arm is incomplete"
    entry["gain"] = gain(entry["arms"])
    return "gain" if entry["gain"] else "no gain"


@dataclass
class _Codex:
    """A run's Codex steps: planned one by one within the cap, then forked in one batch, both
    from the one read of each rollout."""

    out: Path
    rollouts: dict[str, codex_step.Rollout]
    steps: Record
    entries: list[tuple[Record, Friction]]

    def add(self, entry: Record, friction: Friction, answer: Answer | None) -> None:
        if (len(self.entries) + 1) * REPEATS * len(ARMS) > codex_step.FORKS:
            cap = f"the run's cap of {codex_step.FORKS} Codex forks was reached"
            entry["outcome"] = f"incomplete: {cap}"
            return
        transcript = Path(friction.transcript)
        read = self.rollouts[friction.transcript]
        change = (entry["change"]["old"], entry["change"]["new"])
        given = None if answer is None else (answer.text, answer.exit_code)
        copies = self.out / f"step-{entry['step']}"
        step, first = codex_step.step(transcript, read, friction.at, change, given, copies)
        self.steps[f"step-{entry['step']}"] = step
        entry["first_turn"] = first
        self.entries.append((entry, friction))

    def fork(self, command: codex_step.ForkCommand) -> tuple[Record, str | None]:
        """Fork every planned step and judge each; the forks' report, and why the batch stopped."""
        run = step_fork.owning_run(self.out)
        plan = codex_step.plan_of(list(self.steps), REPEATS)
        forks = codex_step.fork(command, run, self.out, self.steps, plan)
        for entry, friction in self.entries:
            name = f"step-{entry['step']}"
            calls = self.rollouts[friction.transcript].calls
            at = next(n for n, call in enumerate(calls) if call.at == friction.at)
            shell = calls[at].ask["tool"]
            records: dict[str, list[Record | None]] = {arm: [] for arm in ARMS}
            for (planned, arm), record in zip(plan, forks.records, strict=False):
                if planned == name:
                    records[arm].append(record)
            arms = {arm: codex_step.arm(records[arm], shell) for arm in ARMS}
            ran = next((r["cwd"] for arm in ARMS for r in records[arm] if r), "")
            _read(entry, friction, arms, ran, calls[at + 1].ask)
            entry["outcome"] = _judged(entry, forks.stopped)
        told = [
            {"step": name, "arm": arm}
            | {key: (record or {}).get(key) for key in ("stopped", "error", "seconds")}
            | {"tokens": (record or {}).get("tokens")}
            for (name, arm), record in zip(plan, forks.records, strict=False)
        ]
        return {"cap": codex_step.FORKS, "forks": told, "stopped": forks.stopped}, forks.stopped


def run(
    plan: Record,
    out: Path,
    *,
    runner: Runner,
    fresh_root: Path,
    config_dir: Path | None = None,
    product_root: Path = PRODUCT_ROOT,
    dollars: float = LOOP_DOLLARS,
    codex_fork: codex_step.ForkCommand | None = None,
) -> Record:
    """Fork each friction step with its proposed text and report each arm against the key."""
    sessions = {path: recording(path) for path in map(Path, plan["transcripts"])}
    found, skipped = frictions(
        list(sessions),
        requests=plan.get("requests"),
        keys=plan.get("key_requests"),
        read=sessions.__getitem__,
    )
    changes, answers = plan.get("changes") or {}, plan.get("answers") or {}
    if codex_fork is None and any(f.host == "codex" and f.at in changes for f in found):
        raise StepRefused(
            "step_fork.codex_fork_unnamed: a Codex step's forks need a command that runs them; "
            "name it with --codex-fork"
        )
    out = step_fork.owned_destination(out)
    out.mkdir(parents=True)
    product = ProductText(product_root) if changes else None
    rollouts = {str(path): read.rollout for path, read in sessions.items() if read.rollout}
    codex = _Codex(out, rollouts, {}, [])
    spent, stop = 0.0, None
    unknown: list[str] = []
    steps = []
    for number, friction in enumerate(found, 1):
        entry: Record = {"step": number, "friction": asdict(friction)}
        steps.append(entry)
        if friction.at not in changes:
            entry["outcome"] = "no proposal"
            continue
        old, new = changes[friction.at]
        places = product.places(old) if product is not None else []
        entry["change"] = {"old": old, "new": new, "product_source": places}
        if not entry["change"]["product_source"]:
            entry["outcome"] = "no product source: the original text is not in the product's text"
            continue
        if stop is None and spent >= dollars:
            stop = "the loop's cost cap was reached"
        if stop is not None and friction.host != "codex":
            entry["outcome"] = f"incomplete: {stop}"
            continue
        request: Record = {
            "transcript": friction.transcript,
            "at": friction.at,
            "change": [old, new],
        }
        request["repeats"] = REPEATS
        try:
            answer = None
            if friction.at in answers:
                answer, entry["change"]["answer"] = _answer_given(answers[friction.at], new)
            if friction.host == "codex":
                codex.add(entry, friction, answer)
                continue
            if answer is not None:
                recorded = step_fork.read_step(Path(friction.transcript), friction.at).recorded
                request["answer"] = answer.result(recorded)
            report = step_fork.evaluate(
                request,
                out / f"step-{number}",
                runner=runner,
                fresh_root=fresh_root,
                config_dir=config_dir,
                dollars=dollars - spent,
            )
        except FolderChanged as changed:  # its forks ran: their spend and unknown costs stand
            spent += changed.spent
            unknown += [f"step-{number}/{fork}" for fork in changed.unknown]
            stop = f"the recorded folder changed: {changed}"
            entry |= {"outcome": f"stopped: {changed}", "own_cost_usd": changed.spent}
            continue
        except StepRefused as refusal:
            entry["outcome"] = f"refused: {refusal}"
            continue
        spent += report["own_cost_usd"]
        unknown += [f"step-{number}/{fork}" for fork in report["costs_unknown"]]
        if report["costs_unknown"]:
            stop = "a started fork's cost is unknown"
        elif report["stopped_at_dollars"]:
            stop = "the loop's cost cap was reached"
        cwd = report["folder"]["path"]  # where every fork ran, as the step's own row did
        following = report["recorded_next_request"]
        _read(entry, friction, report["arms"], cwd, following and following | {"cwd": cwd})
        entry |= {"own_cost_usd": report["own_cost_usd"], "folder": report["folder"]}
        entry["outcome"] = f"incomplete: {stop}" if report["costs_unknown"] else _judged(entry)
    forked = None
    if codex.entries and codex_fork is not None:
        forked, ended = codex.fork(codex_fork)
        stop = stop or ended
    return {
        "transcripts": plan["transcripts"],
        "dollars": dollars,
        "own_cost_usd": spent,
        "overshoot_usd": max(0.0, spent - dollars),
        "costs_unknown": unknown,
        "codex": forked,
        "stopped": stop,
        "steps": steps,
        "skipped": skipped,
    }


def main(argv: list[str] | None = None) -> int:
    """List a run's friction steps, or run one loop over them from a plan file."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("frictions", help="a run's friction steps and their keys")
    listing.add_argument("transcripts", type=Path, nargs="+")
    running = commands.add_parser("run", help="fork each friction step with its proposed text")
    running.add_argument("plan", type=Path)
    running.add_argument("out", type=Path)
    running.add_argument(
        "--fresh-root", type=Path, required=True, help="where the recorded real-use folders sit"
    )
    running.add_argument(
        "--codex-fork",
        nargs="+",
        metavar="COMMAND",
        help="the command that forks Codex steps, called with RUN STEPS PLAN; named last",
    )
    arguments = parser.parse_args(argv)
    try:
        if arguments.command == "frictions":
            found, skipped = frictions(arguments.transcripts)
            found_rows = [asdict(friction) for friction in found]
            print(json.dumps({"frictions": found_rows, "skipped": skipped}, indent=1))
            return 0
        plan = json.loads(arguments.plan.read_text(encoding="utf-8"))
        command = arguments.codex_fork
        report = run(
            plan,
            arguments.out,
            runner=step_fork.run_child,
            fresh_root=arguments.fresh_root,
            codex_fork=None if command is None else codex_step.fork_command(command),
        )
    except StepRefused as refusal:
        print(refusal, file=sys.stderr)
        return 2
    (arguments.out / "text-loop-report.json").write_text(
        json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8"
    )
    print(json.dumps([step["outcome"] for step in report["steps"]], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
