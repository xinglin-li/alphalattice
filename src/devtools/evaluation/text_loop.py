"""One flywheel loop on either host: a run's friction steps, each forked with one changed text.

The stumble judge reads each recorded answer and the product commands it shows succeeded.
A friction's default key comes from a later recorded success of the failed operation. A plan
may instead name a later successful request as the key. Up to three steps are taken, one per
distinct refusal code first, or the steps a plan names by request id. Unreadable answers and
steps with an agent in flight are named in skipped.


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
PYTHONPATH=src uv run --group flywheel python -m devtools.evaluation.text_loop plan \\
    INDEX SPLIT --id ID [--id ID...] [--out PLAN] [--held-out] [--receipt RECEIPT]
PYTHONPATH=src uv run --group flywheel python -m devtools.evaluation.text_loop receipt \\
    INDEX BASE HEAD CARD OUT [--report FORK_REPORT ...]
PYTHONPATH=src uv run --group flywheel python -m devtools.evaluation.text_loop run PLAN OUT \\
    --fresh-root FRESH [--codex-fork COMMAND ARGUMENT...]
PLAN is a JSON object. A step is named by its `at`: its row uuid, or on Codex its call id.
- transcripts: the recordings, Claude Code transcripts or Codex rollouts.
- transcript_seals: the BLAKE3 seal for each recording in an indexed plan.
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
import re
import sys
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from os import getenv, walk
from pathlib import Path

import devtools.evaluation.codex_step as codex_step
import devtools.evaluation.replay_receipt as replay_receipt
import devtools.evaluation.step_fork as step_fork
from alphalattice.kernel.identity import change_xxh3_128_hex
from devtools.evaluation.codex_step import Recording, judged_calls, recording, successful_later
from devtools.evaluation.codex_step import named_key as _named_key
from devtools.evaluation.forms import fork_steps
from devtools.evaluation.step_fork import (
    ARMS,
    UNRESOLVED,
    FolderChanged,
    Key,
    Record,
    Runner,
    StepRefused,
    action,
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
        failed, taken = judged_calls(session)
        for number, call in enumerate(calls):
            if requests is not None and call.request not in requests:
                continue
            name = action(call.ask)
            problems = failed.get(call.request, [])
            if not problems and (requests is None or name != UNRESOLVED):
                continue
            where = {"transcript": str(transcript), "at": call.at, "request": call.request}
            where["action"] = name
            if (
                name == UNRESOLVED
                and (
                    refusal := next((code for kind, _, code in problems if kind == "product"), None)
                )
                is not None
            ):
                where["code"] = refusal or "REFUSED"
            if any(kind == "unreadable" for kind, _, _ in problems):
                skipped.append(where | {"skipped": "unreadable"})
                continue
            if hazard := call.hazard():
                skipped.append(where | hazard)
                continue
            if name == UNRESOLVED:
                skipped.append(where | {"skipped": UNRESOLVED})
                continue
            kind, verb, code = next((p for p in problems if p[0] == "product"), problems[0])
            succeeded = successful_later(calls, number, taken)
            back = next((after for after in succeeded if verb in taken[after.request]), None)
            key, read_from = None, None
            if back is not None:
                key, position = step_key(call.ask, back.ask, [after.ask for after in succeeded])
                read_from = back.request if position is None else succeeded[position].request
            replaced = None
            if named := (keys or {}).get(call.at):
                key = _named_key(calls, number, named)
                if not any(after.request == named for after in succeeded):
                    skipped.append(where | {"skipped": "key_unproved", "key_request": named})
                    continue
                read_from, replaced = named, read_from
            if key is None or read_from is None:
                skipped.append(where | {"skipped": "no_recovery"})
                continue
            found.append(
                Friction(
                    transcript=str(transcript),
                    host=host,
                    at=call.at,
                    request=call.request,
                    action=name,
                    code=(code or "REFUSED") if kind == "product" else None,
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
        for current, folders, names in walk(root / PRODUCT_PACKAGE, onerror=_unreadable):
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


EXIT = re.compile(r"\AExit code (\d+)$", re.MULTILINE)
PENDING_EXIT = 3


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


def _answer(line: str) -> Record | None:
    """Read one whole answer from the changed build's file."""
    try:
        answer = json.loads(line)
    except json.JSONDecodeError:
        return None
    return answer if isinstance(answer, dict) else None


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

    def add(
        self, entry: Record, friction: Friction, answer: Answer | None, transcript: Path
    ) -> None:
        if (len(self.entries) + 1) * REPEATS * len(ARMS) > codex_step.FORKS:
            cap = f"the run's cap of {codex_step.FORKS} Codex forks was reached"
            entry["outcome"] = f"incomplete: {cap}"
            return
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
    binding, changed_places = replay_receipt.checked_plan(PRODUCT_ROOT, plan)
    if binding and binding["host"] == "claude-code" and not getenv("CLAUDE_CODE_SESSION_ID"):
        raise ValueError("Claude Code replay items need a Claude line")
    paths = list(dict.fromkeys(plan["transcripts"]))
    seals = plan.get("transcript_seals")
    if "transcript_seals" in plan and (
        not isinstance(seals, dict)
        or seals.keys() != set(paths)
        or not all(
            isinstance(seal, str) and re.fullmatch(r"blake3:[0-9a-f]{64}", seal)
            for seal in seals.values()
        )
    ):
        raise StepRefused(
            "evaluation.fork_transcript_seals_invalid: name a seal for each transcript"
        )
    sessions = {
        Path(path): recording(Path(path))
        if seals is None
        else recording(Path(path), digest=seals[path])
        for path in paths
    }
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
    product = ProductText(product_root) if changes and binding is None else None
    rollouts = {str(path): read.rollout for path, read in sessions.items() if read.rollout}
    codex = _Codex(out, rollouts, {}, [])
    sealed_rollouts: dict[Path, Path] = {}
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
        places = product.places(old) if product is not None else changed_places[friction.at]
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
            transcript = Path(friction.transcript)
            content = sessions[transcript].content
            if friction.host == "codex":
                source = transcript
                if content is not None:
                    if transcript not in sealed_rollouts:
                        copy = out / "sealed" / str(len(sealed_rollouts)) / transcript.name
                        copy.parent.mkdir(parents=True)
                        copy.write_bytes(content)
                        sealed_rollouts[transcript] = copy
                    source = sealed_rollouts[transcript]
                codex.add(entry, friction, answer, source)
                continue
            if answer is not None:
                recorded = step_fork.read_step(transcript, friction.at, content=content).recorded
                request["answer"] = answer.result(recorded)
            report = step_fork.evaluate(
                request,
                out / f"step-{number}",
                runner=runner,
                fresh_root=fresh_root,
                config_dir=config_dir,
                dollars=dollars - spent,
                content=content,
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
        **({"receipt": binding, "proposed": list(changes)} if binding is not None else {}),
        "dollars": dollars,
        "own_cost_usd": spent,
        "overshoot_usd": max(0.0, spent - dollars),
        "costs_unknown": unknown,
        "codex": forked,
        "stopped": stop,
        "steps": steps,
        "skipped": skipped,
    }


def write_plan(
    index: Path,
    split: str,
    ids: list[str],
    out: Path,
    *,
    held_out: bool,
    receipt: Path | None = None,
) -> None:
    """Select the named index rows and write a plan with no proposed changes."""
    steps = {step.id: step for step in fork_steps(index, split, held_out=held_out)}
    if missing := next((sample_id for sample_id in ids if sample_id not in steps), None):
        raise StepRefused(f"evaluation.fork_step_absent: {index}:{missing} in {split}")
    chosen = [steps[sample_id] for sample_id in dict.fromkeys(ids)]
    plan = {
        "transcripts": list(dict.fromkeys(str(step.transcript) for step in chosen)),
        "transcript_seals": {str(step.transcript): step.digest for step in chosen},
        "requests": [step.request for step in chosen],
        "key_requests": {step.at: step.key_request for step in chosen},
        "changes": {},
    }
    if receipt is not None:
        plan["receipt"] = replay_receipt.plan_binding(PRODUCT_ROOT, receipt, ids, plan)
    target = step_fork.owned_destination(out)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("x", encoding="utf-8") as stream:
        json.dump(plan, stream, indent=2)
        stream.write("\n")


def main(argv: list[str] | None = None) -> int:
    """List a run's friction steps, or run one loop over them from a plan file."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("frictions", help="a run's friction steps and their keys")
    listing.add_argument("transcripts", type=Path, nargs="+")
    planning = commands.add_parser("plan", help="write a plan for indexed requests")
    planning.add_argument("index", type=Path)
    planning.add_argument("split", choices=("development", "held-out"))
    planning.add_argument("--id", action="append", required=True)
    planning.add_argument("--out", type=Path, default=Path("PLAN"))
    planning.add_argument("--held-out", action="store_true")
    planning.add_argument("--receipt", type=Path, help="bind this host's plan to a replay receipt")
    receiving = commands.add_parser(
        "receipt", help="write or add evidence to a text replay receipt"
    )
    receiving.add_argument("index", type=Path)
    receiving.add_argument("base")
    receiving.add_argument("head")
    receiving.add_argument("card")
    receiving.add_argument("out", type=Path)
    receiving.add_argument("--report", type=Path, action="append", default=[])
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
        if arguments.command == "plan":
            write_plan(
                arguments.index,
                arguments.split,
                arguments.id,
                arguments.out,
                held_out=arguments.held_out,
                receipt=arguments.receipt,
            )
            return 0
        if arguments.command == "receipt":
            verdict = replay_receipt.receipt(
                PRODUCT_ROOT,
                arguments.index,
                arguments.base,
                arguments.head,
                arguments.card,
                arguments.out,
                arguments.report,
                gain,
            )
            print(verdict)
            return 0 if verdict == "PASS" else 1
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
    except ValueError as refusal:
        print(refusal, file=sys.stderr)
        return 2
    (arguments.out / "text-loop-report.json").write_text(
        json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8"
    )
    print(json.dumps([step["outcome"] for step in report["steps"]], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
