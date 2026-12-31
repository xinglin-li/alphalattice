"""The native release gates over the shared native leg, both hosts at once.

A host's one prepared native leg is run (the native runner's own start and wait, outside every
Windows Job), and native-<host>, resource-budget, fault-walk and, for Claude Code with a previous
release, upgrade-axis are read from that one leg by the release lane's own rules. What the runner
said and the scenario person's questions, each recorded when it was asked, stand beside the
verdicts in `gates.json`. No model is called here: the hosts under test run their scenario's own
models inside the leg.

    python -m devtools.evaluation.gates --source SHA --run RUN [--previous 0.2.9] [--full]
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from alphalattice.capabilities.domain_contracts import spawn
from devtools.evaluation.leg_report import gate_verdicts
from devtools.evaluation.scenario_person import EVENTS, asking

ROOT = Path(__file__).resolve().parents[3]
LEG = "scripts.agent_eval.runners.native_leg"
HOSTS = ("claude-code", "codex")
DEFAULT_PREVIOUS = "0.2.9"
WAIT_SECONDS = 14_400


def _step(argv: Sequence[str]) -> dict[str, Any]:
    done = spawn.run(
        argv,
        cwd=str(ROOT),
        timeout=WAIT_SECONDS,
        capture_output=True,
        text=True,
        encoding="utf-8",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return dict(exit=done.returncode, said=(done.stdout + done.stderr)[-800:])


def _read(run: Path, source: str) -> dict[str, Any]:
    """One host's gates, read from its leg; a leg whose start refused fails every one, by name."""
    asked = [
        json.loads(line)
        for path in sorted((run / "fresh").rglob(EVENTS))
        for line in path.read_text(encoding="utf-8").splitlines()
    ]
    if not (run / "leg.json").is_file():
        return dict(asked=asked, verdicts={}, refused="native_leg.not_started")
    evidence = dict(leg=str(run / "leg.json"), summary=str(run / "acceptance-summary.json"))
    evidence["fault-walk"] = str(run / "fresh" / "fault-walk.json")  # a red names the walk
    verdicts = gate_verdicts(run, source)
    return dict(asked=asked, verdicts=verdicts, evidence=evidence, asking=asking(run / "fresh"))


def run_gates(
    source: str,
    run: Path,
    previous: str | None = DEFAULT_PREVIOUS,
    smoke: bool = True,
    leg: Sequence[str] = (),
) -> dict[str, Any]:
    """Run both hosts' legs at once, each started and then each waited for, and return each
    gate's verdict and evidence. A host whose leg broke off is named with its error, beside what
    the other's gave."""
    command = [*(leg or (sys.executable, "-m", LEG))]  # the native runner, or a stand-in
    said: dict[str, list[dict[str, Any]]] = {host: [] for host in HOSTS}
    hosts, broken = {}, {}
    for step in ("start", "wait", "read"):
        for host in HOSTS:
            place = run / host
            argv = [*command, step, "--run", str(place)]
            if step == "start":
                argv += ["--host", host, "--source", source, *(["--smoke"] if smoke else [])]
                argv += ["--previous", previous] if previous and host == "claude-code" else []
            if host in broken:
                continue
            try:
                if step == "read":
                    hosts[host] = _read(place, source) | dict(native_leg=said[host])
                else:
                    said[host].append(dict(step=step) | _step(argv))
            except (OSError, ValueError, LookupError, subprocess.SubprocessError) as error:
                broken[host] = f"{step}: {type(error).__name__}: {error}"
    status = "error" if broken else "success"
    result = dict(status=status, source=source, hosts=hosts, broken=broken)
    run.mkdir(parents=True, exist_ok=True)
    (run / "gates.json").write_text(json.dumps(result, indent=1, default=str), encoding="utf-8")
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("--source", required=True, help="the exact develop SHA under test")
    parser.add_argument("--run", required=True, type=Path, help="an owned run")
    parser.add_argument(
        "--previous", default=DEFAULT_PREVIOUS, help="the release the upgrade axis starts from"
    )
    parser.add_argument("--full", action="store_true", help="the full scenario, not the smoke")
    args = parser.parse_args(argv)
    result = run_gates(args.source, args.run.resolve(), previous=args.previous, smoke=not args.full)
    print(json.dumps(result, indent=1, default=str))
    expected = {
        "claude-code": {"native-claude-code", "resource-budget", "fault-walk"},
        "codex": {"native-codex", "resource-budget", "fault-walk"},
    }
    if args.previous:
        expected["claude-code"].add("upgrade-axis")
    hosts = result["hosts"]
    for host, found in sorted(hosts.items()):  # each red gate by name, with its own evidence
        evidence = found.get("evidence") or {}
        for gate in sorted(g for g, held in found.get("verdicts", {}).items() if held is not True):
            print(f"gates.red: {host} {gate} {evidence.get(gate, evidence.get('leg', ''))}")
    complete = set(hosts) == set(expected) and all(
        set(hosts[host]["verdicts"]) == names
        and all(value is True for value in hosts[host]["verdicts"].values())
        for host, names in expected.items()
    )
    return 0 if result["status"] == "success" and complete else 1


if __name__ == "__main__":
    raise SystemExit(main())
