"""One flywheel loop on Claude Code: a run's friction steps, each forked with one changed text.

A friction step is a recorded tool result that failed (a product refusal, or any other error
that is not the product's own admission) and that the run later recovered from by a call of the
same invocation whose recorded result proves it succeeded, either a result with no error or the
product's admission (exit 3, outcome PENDING); a call with no recorded result proves nothing. Its
key, read through the step evaluator's one invocation, is that recovery's verb and the first
argument it gave that the failed call did not; with none, the next call whose invocation differs
from the failed call's. Up to three are taken, one per distinct refusal code first, or the steps a
plan names by request id; a step with an agent in flight is skipped, since its fork would be told
that agent failed.

Each step is forked three times per arm by the step evaluator, the changed arm given the
recorded result with one proposed text in its place. Each fork's first request is held before it
runs, so the report shows what each fork proposed, never what it would have done. A fork's first
request matches when it holds the key, its verb and the key's argument, which does not establish
that the request would succeed; a fork that ends in text matches nothing; a refused fork leaves the
denominator and is reported. An arm with fewer than two readings, or cut short, is incomplete
and its step is dropped. The changed text gains when its arm matches the key at least twice more
than the recorded arm. Each fork's own cost is read, unrounded, before the next starts: the loop
starts no fork once its forks have spent the cap, nor after a fork that started a session and
has no cost; one fork's overshoot past the cap is reported. A fork runs in the step's own recorded
folder, and a change to that folder during a fork stops the run, naming the path.

The loop proposes and measures; it changes no product text. Each proposal names where its
original text sits in the product's own text: its package and the message catalog it reads,
read once for every proposal.

Run from the checkout with the flywheel group:
PYTHONPATH=src uv run --group flywheel python -m devtools.evaluation.text_loop frictions \\
    TRANSCRIPT...
PYTHONPATH=src uv run --group flywheel python -m devtools.evaluation.text_loop run PLAN OUT \\
    --fresh-root FRESH
PLAN is a JSON object: transcripts, changes (each friction step's row uuid to its [old, new]) and,
to rerun chosen steps, requests (their tool request ids). OUT is a new folder inside an active run
allocation; FRESH is the fresh root, outside every repository.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

import devtools.evaluation.step_fork as step_fork
from devtools.evaluation.step_fork import (
    ARMS,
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
    at: str
    request: str
    action: str
    code: str | None
    is_error: bool
    key: str
    key_arg: str | None
    key_exact: list[str] | None  # a removal-only recovery's whole remaining arguments
    key_request: str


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


def frictions(
    transcripts: list[Path], limit: int = FRICTIONS, requests: list[str] | None = None
) -> tuple[list[Friction], list[Record]]:
    """The run's friction steps, one per distinct refusal code first, or the steps named by
    request id in their given order; and those it skipped."""
    found: list[Friction] = []
    skipped: list[Record] = []
    for transcript in transcripts:
        rows = step_fork.transcript_rows(transcript)
        calls = [(index, use) for index, row in enumerate(rows) for use in step_fork.tool_uses(row)]
        asks = [  # each call read from its own row's recorded folder
            {"tool": use["name"], "input": use.get("input"), "cwd": rows[index].get("cwd")}
            for index, use in calls
        ]
        outcomes = [outcome(step_fork.tool_result(rows, use["id"])) for _, use in calls]
        for number, (index, use) in enumerate(calls):
            shown, code = outcomes[number]
            if shown not in FAILED or (requests is not None and use["id"] not in requests):
                continue
            name = action(asks[number])
            row = rows[index]
            where = {"transcript": str(transcript), "at": row["uuid"], "request": use["id"]}
            where["action"] = name
            if len(step_fork.tool_uses(row)) != 1:
                skipped.append(where | {"skipped": "not_one_tool_request"})
                continue
            if waiting := step_fork.in_flight(rows, index):
                skipped.append(where | {"skipped": "agents_in_flight", "agents": waiting})
                continue
            later = range(number + 1, len(calls))
            back = next((n for n in later if recovers(asks[n], outcomes[n][0], name)), None)
            if back is None:
                skipped.append(where | {"skipped": "no_recovery"})
                continue
            key, position = step_key(asks[number], asks[back], asks[number + 1 :])
            read_from = back if position is None else number + 1 + position
            block = step_fork.tool_result(rows, use["id"]) or {}
            found.append(
                Friction(
                    transcript=str(transcript),
                    at=row["uuid"],
                    request=use["id"],
                    action=name,
                    code=code,
                    is_error=bool(block.get("is_error")),
                    key=key.verb,
                    key_arg=key.arg,
                    key_exact=None if key.exact is None else sorted(key.exact),
                    key_request=calls[read_from][1]["id"],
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


def run(
    plan: Record,
    out: Path,
    *,
    runner: Runner,
    fresh_root: Path,
    config_dir: Path | None = None,
    product_root: Path = PRODUCT_ROOT,
    dollars: float = LOOP_DOLLARS,
) -> Record:
    """Fork each friction step with its proposed text and report each arm against the key."""
    chosen = plan.get("requests")
    found, skipped = frictions([Path(path) for path in plan["transcripts"]], requests=chosen)
    out = step_fork.owned_destination(out)
    out.mkdir(parents=True)
    changes = plan.get("changes") or {}
    product = ProductText(product_root) if changes else None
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
        if stop is not None:
            entry["outcome"] = f"incomplete: {stop}"
            continue
        request = {"transcript": friction.transcript, "at": friction.at, "change": [old, new]}
        request["repeats"] = REPEATS
        try:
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
        exact = None if friction.key_exact is None else frozenset(friction.key_exact)
        key = Key(friction.key, friction.key_arg, exact)
        cwd = report["folder"]["path"]  # where every fork ran, as the step's own row did
        arms = {arm: score(report["arms"][arm], key, cwd) for arm in ARMS}
        following = report["recorded_next_request"]
        entry |= {"arms": arms, "own_cost_usd": report["own_cost_usd"], "folder": report["folder"]}
        entry["recorded_next"] = {
            "action": report["recorded_next"],
            "holds_the_key": matches(key, following and following | {"cwd": cwd}),
        }
        if report["costs_unknown"]:
            entry["outcome"] = f"incomplete: {stop}"
        elif not all(arms[arm]["complete"] for arm in ARMS):
            entry["outcome"] = "dropped: an arm is incomplete"
        else:
            entry["gain"] = gain(arms)
            entry["outcome"] = "gain" if entry["gain"] else "no gain"
    return {
        "transcripts": plan["transcripts"],
        "dollars": dollars,
        "own_cost_usd": spent,
        "overshoot_usd": max(0.0, spent - dollars),
        "costs_unknown": unknown,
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
    arguments = parser.parse_args(argv)
    try:
        if arguments.command == "frictions":
            found, skipped = frictions(arguments.transcripts)
            found_rows = [asdict(friction) for friction in found]
            print(json.dumps({"frictions": found_rows, "skipped": skipped}, indent=1))
            return 0
        plan = json.loads(arguments.plan.read_text(encoding="utf-8"))
        report = run(
            plan, arguments.out, runner=step_fork.run_child, fresh_root=arguments.fresh_root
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
