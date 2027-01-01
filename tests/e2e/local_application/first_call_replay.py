"""Replay the command cards as first calls in isolated projects."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shlex
import subprocess
import sys
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from time import monotonic
from typing import Any

PYTHON = sys.executable
CLI = (
    PYTHON,
    "-c",
    "import webbrowser; webbrowser.open=lambda *a, **k: True;"
    "from alphalattice.control.product_host.composition.entry import main;"
    "raise SystemExit(main())",
)
MCP = (
    PYTHON,
    "-c",
    "import webbrowser; webbrowser.open=lambda *a, **k: True;"
    "from alphalattice.control.product_host.composition.mcp_entry import main;"
    "raise SystemExit(main())",
)
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
PER_CALL = 35
PERSON = re.compile(r"<(?:their|your|person(?:'s)?)\b[^>]*>", re.IGNORECASE)


def daily_returns() -> str:
    """One person's table, with one measure and enough observations to check its curve."""
    start = date(2024, 4, 1)
    rows = ["date,return"]
    for days in range(84):
        day = start + timedelta(days=days)
        if day.weekday() < 5:
            rows.append(f"{day},{(days % 9 - 4) / 1000:.3f}")
    return "\n".join(rows) + "\n"


@dataclass(frozen=True)
class Case:
    name: str
    surface: str
    call: Any
    files: dict[str, Any]
    origin: str
    reason: str = ""


def catalogue() -> list[Case]:
    from alphalattice.interface.local_application import (
        command_cards,
        mcp_stdio,
        search_docs,
        tool_lines,
    )
    from alphalattice.interface.local_application.operations import cli_name

    rows = search_docs.requests()["commands"]
    cases = []
    forms = {}
    for name in sorted(tool_lines.names()):
        card = command_cards.with_a_call(name, whole=True) or {}
        declared = "example" in rows.get(name, {})
        example = card.get("example", {})
        origin = "declared example" if declared else "generated command card"
        typed = command_cards.example_as_typed(name)
        mcp = next(((key, example[key]) for key in ("read", "run") if key in example), None)
        if typed is None and mcp is None and example.get("line"):
            typed = (shlex.split(example["line"]), example.get("files", {}))
        if typed is None and mcp is not None:
            words, files = command_cards.by_file(
                tool_lines.line_of(name, mcp[1].get("fields", {}), None)
            )
            typed = (["alphalattice", *words], files)
        forms[name] = (mcp[1].get("fields", {}) if mcp else {}, origin)
        if typed is None:
            cases.append(
                Case(name, "CLI", None, {}, origin, "no executable CLI example on the card")
            )
        else:
            words, files = typed
            if not words or words[0] != "alphalattice":
                cases.append(
                    Case(name, "CLI", None, {}, origin, "example is not an AlphaLattice argv")
                )
            else:
                if (
                    name in {"demo", "demo show", "tryout run"}
                    and "no_browser" in tool_lines.fields_of(name)
                    and "--no-browser" not in words
                ):
                    words = [*words, "--no-browser"]
                cases.append(Case(name, "CLI", words[1:], files, origin))
        if not card.get("only_in_a_terminal"):
            if mcp is None and typed is not None:
                converted = tool_lines.as_call(shlex.join(typed[0]), tool_lines.Door())
                if converted is not None:
                    tool = converted["mcp_tool"]
                    mcp = (tool["name"], tool["arguments"])
            cases.append(
                Case(
                    name,
                    "MCP command",
                    mcp,
                    {},
                    origin,
                    "" if mcp is not None else "no executable MCP example on the card",
                )
            )

    # The five built-in entry points describe their example arguments in their tool schema/guide.
    builtin = {
        "search_docs": {"sentence": "What can AlphaLattice do?"},
        "read": {"command": "schema show", "fields": {"operation_name": ["data ask"]}},
        "run": {"command": "workspace show"},
        "wait_task": {"deadline_seconds": 1},
        "serve_workspace": {},
    }
    for tool in mcp_stdio.tool_list():
        op = mcp_stdio.TOOLS[tool.name][0]
        try:
            command = " ".join(cli_name(op))
        except KeyError:
            command = ""
        fields, origin = forms.get(command, ({}, "tool's documented form"))
        props = tool.input_schema.get("properties", {})
        args = builtin.get(tool.name, {k: v for k, v in fields.items() if k in props})
        cases.append(Case(tool.name, "MCP tool", (tool.name, args), {}, origin))
    return cases


def case_env(root: Path) -> dict[str, str]:
    home = root.parent / "home"
    for p in (home, home / "appdata", home / "localapp", root.parent / "tmp"):
        p.mkdir(parents=True, exist_ok=True)
    kept = {"PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "LANG", "LC_ALL"}
    env = {key: value for key, value in os.environ.items() if key.upper() in kept}
    env["PATH"] = os.pathsep.join([str(Path(PYTHON).parent), env.get("PATH", "")])
    env.update(
        {
            "HOME": str(home),
            "USERPROFILE": str(home),
            "APPDATA": str(home / "appdata"),
            "LOCALAPPDATA": str(home / "localapp"),
            "XDG_CONFIG_HOME": str(home / "config"),
            "XDG_CACHE_HOME": str(home / "cache"),
            "XDG_DATA_HOME": str(home / "data"),
            "XDG_STATE_HOME": str(home / "state"),
            "TEMP": str(root.parent / "tmp"),
            "TMP": str(root.parent / "tmp"),
            "TMPDIR": str(root.parent / "tmp"),
            "PYTHONUTF8": "1",
            "PYTHONPATH": str(Path.cwd() / "src"),
            "PYTHONDONTWRITEBYTECODE": "1",
            "UV_OFFLINE": "1",
            "ALPHALATTICE_NETWORK_DISABLED": "1",
            "ALPHALATTICE_MODEL_STORE": str(root.parent / "models"),
            "ALPHALATTICE_DATA_ROOT": str(root.parent / "data"),
            "ALPHALATTICE_CACHE_ROOT": str(root.parent / "cache"),
            "ALPHALATTICE_BACKUP_ROOT": str(root.parent / "backup"),
            "OMP_NUM_THREADS": "1",
            "MKL_NUM_THREADS": "1",
            "OPENBLAS_NUM_THREADS": "1",
            "BROWSER": "false",
        }
    )
    return env


def project_input(value: Any) -> Any:
    if isinstance(value, str):
        return re.sub(r"(?i)C:/work/daily-returns\.csv\b", "daily-returns.csv", value)
    if isinstance(value, dict):
        return {key: project_input(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [project_input(item) for item in value]
    return value


def objects(body: Any) -> Iterator[dict[str, Any]]:
    if isinstance(body, dict):
        yield body
        for key in (
            "data",
            "guidance",
            "refusal",
            "error_info",
            "next_steps",
            "next_requests",
            "next_calls",
            "follow_up",
            "steps",
            "help",
        ):
            value = body.get(key)
            if isinstance(value, dict) and key in {
                "next_steps",
                "next_requests",
                "next_calls",
                "steps",
            }:
                for item in value.values():
                    yield from objects(item)
            else:
                yield from objects(value)
    elif isinstance(body, list):
        for item in body:
            yield from objects(item)


def written_line(value: object) -> list[str] | None:
    if not isinstance(value, str):
        return None
    try:
        words = shlex.split(value)
    except ValueError:
        return None
    if not words or Path(words[0]).name not in {"alphalattice", "alphalattice.exe"}:
        return None
    program = Path(words[0])
    if program.is_absolute() and program.parent.resolve() != Path(PYTHON).parent.resolve():
        return None
    return words[1:]


def offers(body: dict[str, Any]) -> Iterator[tuple[str, Any]]:
    """Replay only a call the answer supplied, without completing its inputs."""
    from alphalattice.interface.local_application.request_offers import offered_requests

    for part in objects(body):
        if (
            isinstance(tool := part.get("mcp_tool"), dict)
            and "name" in tool
            and "arguments" in tool
        ):
            yield "MCP", (tool["name"], tool["arguments"])
        lines = part.get("next_commands") or ()
        if isinstance(lines, dict):
            lines = lines.values()
        if isinstance(lines, str):
            lines = (lines,)
        for line in (
            *lines,
            *(part.get(key) for key in ("command", "line", "next_command", "command_line")),
        ):
            if words := written_line(line):
                yield "CLI", words
    for request in offered_requests(body).values():
        if "operation" in request:
            yield "request", request


def result(
    body: dict[str, Any], exit_code: int | None, *, entry: str = ""
) -> tuple[bool, str, str, bool]:
    records = [body] + [
        body[key] for key in ("data", "refusal", "error_info") if isinstance(body.get(key), dict)
    ]
    cause = next((str(row["failure_code"]) for row in records if row.get("failure_code")), "")
    statuses = {str(row.get(key) or "") for row in records for key in ("outcome", "status")}
    refused_states = statuses & {
        "REFUSED",
        "DENIED",
        "ERROR",
        "FAILED",
        "NEEDS_ANSWER",
        "NO_HOST",
        "NO_WORKSPACE",
        "SEVERAL_WORKSPACES",
        "CALL_WITH_A_DEADLINE",
    }
    if entry in {"workspace show", "workspace_show"}:
        refused_states.discard("NO_WORKSPACE")  # describing the unopened state is its answer
    person = any(
        bool(row.get("person_questions")) or row.get("decides") == "the person" for row in records
    )
    said = next((str(row["detail"]) for row in records if row.get("detail")), "")
    refused = bool(cause or refused_states or exit_code not in (None, 0))
    return not refused, cause or next(iter(sorted(refused_states)), ""), said, person


class Server:
    def __init__(self, child: asyncio.subprocess.Process):
        self.child = child
        self.number = 0

    async def send(
        self, method: str, params: dict[str, Any] | None = None, *, notice: bool = False
    ):
        assert self.child.stdin is not None and self.child.stdout is not None
        message: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if not notice:
            self.number += 1
            message["id"] = self.number
        if params is not None:
            message["params"] = params
        self.child.stdin.write(json.dumps(message).encode("utf-8") + b"\n")
        await self.child.stdin.drain()
        if notice:
            return {}
        async with asyncio.timeout(PER_CALL):
            for _ in range(200):
                raw = await self.child.stdout.readline()
                if not raw:
                    raise RuntimeError("MCP server closed before answering")
                reply = json.loads(raw)
                if reply.get("id") == self.number:
                    return reply
        raise RuntimeError("MCP reply id was not received")

    async def ready(self):
        hello = await self.send(
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "first-call replay", "version": "1"},
            },
        )
        if "error" in hello:
            raise RuntimeError(str(hello["error"]))
        await self.send("notifications/initialized", notice=True)

    async def call(self, name: str, arguments: dict[str, Any]):
        reply = await self.send("tools/call", {"name": name, "arguments": arguments})
        if "error" in reply:
            error = reply["error"]
            return {
                "status": "REFUSED",
                "failure_code": f"mcp.{error.get('code')}",
                "detail": error.get("message"),
            }, 1
        answer = reply["result"]
        body = answer.get("structuredContent")
        if not isinstance(body, dict):
            raise RuntimeError("MCP tool returned no structured result")
        return body, 1 if answer.get("isError") else 0


async def cli(words: list[str], root: Path, env: dict[str, str]):
    if any(word in {"|", "&&", ";", "<", ">"} for word in words):
        return {"status": "REFUSED", "failure_code": "replay.shell_example"}, 1
    child = await asyncio.create_subprocess_exec(
        *CLI,
        *words,
        cwd=root,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=NO_WINDOW,
    )
    try:
        async with asyncio.timeout(PER_CALL):
            stdout, stderr = await child.communicate()
    except TimeoutError:
        if child.returncode is None:
            child.terminate()
        await child.communicate()
        return {"status": "REFUSED", "failure_code": "replay.timeout"}, 1
    rendered = stdout.decode("utf-8", "replace")
    try:
        body = json.loads(rendered)
    except ValueError:
        if rendered.strip() and child.returncode == 0:
            return {"status": "OK", "text": rendered[:320]}, 0
        body = {
            "status": "REFUSED",
            "failure_code": f"cli.exit_{child.returncode}",
            "detail": (stderr or stdout).decode("utf-8", "replace")[:500],
        }
    return body, child.returncode


async def run_case(case: Case, at: int, scratch: Path) -> dict[str, Any]:
    info = {"name": case.name, "surface": case.surface, "origin": case.origin}
    if case.call is None:
        return {**info, "result": "unmeasured", "cause": case.reason}
    holder = scratch / f"call-{at:04d}"
    root = holder / "project"
    root.mkdir(parents=True)
    (root / "daily-returns.csv").write_text(daily_returns(), encoding="utf-8")
    for file, item in case.files.items():
        dest = root / file
        if not dest.resolve().is_relative_to(root):
            raise ValueError(f"example writes outside its project: {file}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(item if isinstance(item, str) else json.dumps(item), encoding="utf-8")
    env = case_env(root)
    started = monotonic()
    server = None
    with (holder / "mcp-stderr.log").open("wb") as log:

        async def mcp(call):
            nonlocal server
            if server is None:
                child = await asyncio.create_subprocess_exec(
                    *MCP,
                    cwd=root,
                    env=env,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=log,
                    creationflags=NO_WINDOW,
                    limit=4 * 1024 * 1024,
                )
                server = Server(child)
                await server.ready()
            return await server.call(*call)

        async def send(surface: str, call: Any):
            if surface == "request":
                path = holder / "offered-request.json"
                path.write_text(json.dumps(call, ensure_ascii=False), encoding="utf-8")
                return await cli(["request", "--file", str(path)], root, env)
            return await cli(call, root, env) if surface == "CLI" else await mcp(call)

        try:
            called = project_input(case.call)
            body, exit_code = await send(case.surface, called)
            passed, cause, said, person = result(body, exit_code, entry=case.name)
            info.update(
                seconds=round(monotonic() - started, 3),
                cause=cause,
                detail=said.replace(str(holder), "<case>")[:360],
            )
            if passed:
                return {**info, "result": "passed"}
            # Follow at most the distinct complete first steps the answer actually gives.
            seen = set()
            tried = []
            person |= bool(PERSON.search(json.dumps((called, case.files), ensure_ascii=False)))
            for surface, offered in offers(body):
                key = json.dumps((surface, offered), sort_keys=True)
                if key in seen:
                    continue
                seen.add(key)
                if PERSON.search(key):
                    person = True
                    continue
                if re.search(r"<[^>]+>", key):
                    continue
                try:
                    again, code = await send(surface, offered)
                    worked, stopped, _, human = result(again, code)
                except (TimeoutError, RuntimeError, OSError, ValueError) as error:
                    worked, stopped, human = False, type(error).__name__, False
                tried.append(
                    {"surface": surface, "call": offered, "passed": worked, "cause": stopped}
                )
                person |= human
                if worked:
                    return {**info, "result": "refused with a passing call", "offered": tried}
            return {
                **info,
                "result": "needs the person" if person else "refused without a passing call",
                "offered": tried,
            }
        except (TimeoutError, RuntimeError, OSError, ValueError) as error:
            return {
                **info,
                "result": "unmeasured",
                "cause": type(error).__name__,
                "detail": str(error)[:360],
            }
        finally:
            if server is not None:
                if server.child.stdin is not None:
                    server.child.stdin.close()
                try:
                    async with asyncio.timeout(8):
                        await server.child.communicate()
                except (TimeoutError, BrokenPipeError, ConnectionResetError):
                    if server.child.returncode is None:
                        server.child.terminate()
                        await server.child.communicate()
            for marker in (
                root / "research-workspace.json",
                *root.glob("*/research-workspace.json"),
                *root.glob("workspaces/*/research-workspace.json"),
                *(holder / "data").glob("questions/*/research-workspace.json"),
                *(root / "alphalattice-data").glob("questions/*/research-workspace.json"),
            ):
                if marker.is_file():
                    await cli(["--workspace", str(marker.parent), "host", "stop"], root, env)


async def replay(args: argparse.Namespace) -> Counter[str]:
    cases = catalogue()
    if args.only:
        cases = [case for case in cases if case.name in args.only]
    selected = [(at, case) for at, case in enumerate(cases) if at % args.shards == args.shard]
    args.out.mkdir(parents=True, exist_ok=True)
    slots = asyncio.Semaphore(args.jobs)
    evidence = args.out / "first-call-results.jsonl"
    counts: Counter[str] = Counter()
    with evidence.open("w", encoding="utf-8") as saved:

        async def one(at, case):
            async with slots:
                row = await run_case(case, at, args.out)
                saved.write(json.dumps(row, ensure_ascii=False) + "\n")
                saved.flush()
                counts[row["result"]] += 1
                print(case.surface, case.name, row["result"], row.get("cause", ""), flush=True)

        await asyncio.gather(*(one(at, case) for at, case in selected))
    print(json.dumps(dict(counts)), flush=True)
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--only", action="append")
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--shard", type=int, default=0)
    parser.add_argument("--shards", type=int, default=1)
    asyncio.run(replay(parser.parse_args()))


if __name__ == "__main__":
    main()
