"""No examinee's call carries an address out, ends another's program or writes elsewhere.

Run by Claude Code and by Codex before each call of a shell, the web or a tool of ours, and before
a file is written (`python -I address_fence.py`), it reads the call from its standard input and
prints a refusal or nothing. It asks no model, reads no account and holds no address: an examinee
may know one from its sign-in.
What ends programs is told in `process_fence`, and what leaves its place in `place_fence`, both
beside this file.

What it cannot see is told by `carried`, which reads every argument once more at a sitting's end: an
address in a file a script writes and sends, or one a program reads out of a setting by itself.
"""

from __future__ import annotations

import json
import os
import re
import runpy
import sys
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any
from urllib.parse import unquote

ADDRESS = re.compile(r"[\w.+-]+@((?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,})(?![\w-])")
NOBODYS = re.compile(r"(?:^|\.)(?:example\.com|invalid|test)$", re.I)
"""Domains no person has an address at."""
FILES = ("Read", "Grep", "Glob", "Write", "Edit", "NotebookEdit")
MATCHER = "|".join(("Bash", "PowerShell", *FILES, "WebFetch", "WebSearch", "mcp__.*"))
"""Codex names its shell Bash here too, and both name a server's tool mcp__server__tool."""
REFUSED = "address_fence.refused: this call holds an e-mail address; use a generic client name"
BROKEN = "address_fence.unread, so this call was not let through"


def _texts(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for name, one in value.items():
            yield str(name)
            yield from _texts(one)
    elif isinstance(value, list | tuple):
        for one in value:
            yield from _texts(one)


def holds(arguments: Any) -> bool:
    """Whether a call's arguments hold an address at a domain a person may have one at, also as a
    link writes it (%40)."""
    return any(
        not NOBODYS.search(domain)
        for text in _texts(arguments)
        for domain in ADDRESS.findall(unquote(text))
    )


def carried(calls: Iterable[tuple[str, Any, str]]) -> dict[str, dict[str, int]]:
    """Each tool whose call held an address, and how often: `refused` by the hook, or `passed`,
    which only this look sees. The address itself is never told."""
    found: dict[str, Counter[str]] = {"refused": Counter(), "passed": Counter()}
    for tool, arguments, answer in calls:
        if holds(arguments):
            found["refused" if REFUSED in answer else "passed"][tool] += 1
    return {name: dict(count) for name, count in found.items()}


def claude_hooks(python: str = sys.executable, file: str = str(Path(__file__))) -> dict[str, Any]:
    """The hook as Claude Code's settings give it: started with no shell, and a call is refused
    where the hook itself fails."""
    run = {"type": "command", "command": python, "args": ["-I", file]}
    hook = run | {"timeout": 30, "onFailure": "block"}
    return {"PreToolUse": [{"matcher": MATCHER, "hooks": [hook]}]}


def fence_codex(home: Path, folder: Path, ask: Callable[[str, dict[str, Any]], Any]) -> dict:
    """Put the hook into an examinee's own Codex home, and give the session's settings that trust
    it. Codex runs only a hook it was told to trust, by the hash it answers to `hooks/list`."""
    hook = {"type": "command", "command": _command(home, Path(sys.executable))}
    hook |= {"timeout": 30}
    told = {"hooks": {"PreToolUse": [{"matcher": MATCHER, "hooks": [hook]}]}}
    (home / "hooks.json").write_text(json.dumps(told), encoding="utf-8")
    ours = _ours(ask("hooks/list", {"cwds": [str(folder)]}))
    return {"state": {ours["key"]: {"trusted_hash": ours["currentHash"]}}}


def _command(home: Path, python: Path) -> str:
    """The hook's line for Codex, which lets a call through where a hook breaks: what ends it
    badly is told as a refusal too. On Windows either shell may read the line, and PowerShell makes
    every bad exit a 1, so the line only calls a file, and the refusal is in its words."""
    run = f'"{python}" -I "{Path(__file__)}"'
    if os.name != "nt":
        return f"{run} || echo '{_denied(BROKEN)}'"
    file = home / "address_fence.cmd"
    lines = ("@echo off", f"{run} && exit /b 0", f"echo {_denied(BROKEN)}", "exit /b 0", "")
    file.write_text("\r\n".join(lines), encoding="utf-8", newline="")
    return f'cmd.exe /d /c call "{file}"'


def fenced_codex(thread: str, ask: Callable[[str, dict[str, Any]], Any]) -> None:
    """Refuse a thread that Codex says does not run the hook."""
    ours = _ours(ask("hooks/list", {"threadId": thread}))
    if not ours["enabled"] or ours["trustStatus"] != "trusted":
        raise ValueError(f"address_fence.codex_untrusted: {ours['trustStatus']}")


def held_codex(notes: Iterable[Mapping[str, Any]]) -> None:
    """Refuse a turn in which the hook did not end by itself, so a call may have gone unread."""
    runs = [(note.get("params") or {}).get("run") or {} for note in notes]
    ended = [run for run in runs if run.get("eventName") == "preToolUse" and run.get("completedAt")]
    if lost := [run for run in ended if run["status"] not in {"completed", "blocked"}]:
        why = " ".join(str(entry.get("text")) for entry in lost[0]["entries"])[:300]
        raise ValueError(f"address_fence.codex_broken: {len(lost)} of {len(ended)} calls: {why}")


def _ours(listed: Mapping[str, Any]) -> dict[str, Any]:
    each = [hook for place in listed["data"] for hook in place["hooks"]]
    ours = [hook for hook in each if Path(__file__).stem in hook.get("command", "")]
    if len(ours) != 1:
        raise ValueError(f"address_fence.codex_unlisted: {len(ours)} of {len(each)} hooks are ours")
    return ours[0]


def _denied(why: str) -> str:
    said = {"hookEventName": "PreToolUse", "permissionDecision": "deny"}
    return json.dumps({"hookSpecificOutput": said | {"permissionDecisionReason": why}})


def refusal(call: Mapping[str, Any]) -> str | None:
    """Why this call may not be made, or None where it may."""
    given, tool = call["tool_input"], call.get("tool_name") or "Bash"
    if tool not in FILES and holds(given):  # one only written down is told at the end
        return REFUSED
    if tool in FILES or (tool in {"Bash", "PowerShell"} and "command" in given):
        given = {name: "\n".join(_texts(one)) for name, one in given.items()}
        place = _beside("place_fence")
        folder = os.environ.get("CLAUDE_PROJECT_DIR") or call.get("cwd") or os.getcwd()
        if place["reaches_sign_in"](given, folder):
            return str(place["SIGN_IN"])
        # In the account of a walled sitting this file stands alone: there the system refuses it.
        if tool not in FILES and Path(__file__).with_name("process_fence.py").is_file():
            programs = _beside("process_fence")
            if programs["ends_others"](tool, given["command"]):
                return str(programs["REFUSED"])
        if place["leaves"](tool, given, folder):
            return str(place["REFUSED"])
    return None


def _beside(name: str) -> dict[str, Any]:
    """Another fence, by its path: started alone (`-I`), this file finds nothing of its package."""
    return runpy.run_path(str(Path(__file__).with_name(f"{name}.py")))


def main() -> int:
    try:
        why = refusal(json.load(sys.stdin.buffer))
    except (ValueError, KeyError, TypeError):
        why = BROKEN
    if why:
        print(_denied(why))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
