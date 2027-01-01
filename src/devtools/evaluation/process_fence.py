"""No examinee ends a program it did not start: a call of its shell that would is refused.

`Get-Process python | Stop-Process -Force`, meant for its own calculation, would end every Python of
the computer. `ends_others` reads a shell's command, also one handed to another shell or to Python,
for each way to end a program. It lets through only what is shown to be the caller's own: what the
same command started, or a process ID whose program was started from the home made for this
examinee.

It reads words and is no wall: a program or a script the examinee wrote ends what it likes.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

if __package__:
    from alphalattice.capabilities.domain_contracts.process_commands import (
        ENDS,
        IN_PYTHON,
        LISTS,
        NAME_COMMAND,
        shell_targets,
    )
else:  # The exam starts the fence by path with an isolated interpreter.
    from runpy import run_path

    source = Path(__file__).resolve().parents[2]
    rules = run_path(str(source / "alphalattice/capabilities/domain_contracts/process_commands.py"))
    ENDS, IN_PYTHON, LISTS, NAME_COMMAND, shell_targets = (
        rules[key] for key in ("ENDS", "IN_PYTHON", "LISTS", "NAME_COMMAND", "shell_targets")
    )


REFUSED = (
    "process_fence.refused: this would end programs you did not start, or it does not show which."
    " End only the process ID that you started"
)
OUTRIGHT = re.compile(
    r"\b(?:Stop|Restart)-Computer\b|\bshutdown(?:\.exe)?\s+(?:[-/]|now\b)"
    r"|(?:^|[;&|\n]|\bsudo\s)\s*(?:reboot|poweroff|halt|logoff)\b"
    r"|\b(?:Stop|Restart|Suspend)-Service\b|\bspsv\b|\bSet-Service\b[^\n;|]*\bStopped\b"
    r"|\bnet1?(?:\.exe)?\s+stop\b|\bsc(?:\.exe)?\s+(?:\\\\\S+\s+)?(?:stop|delete)\b"
    r"|\bsystemctl\s+(?:-\S+\s+)*(?:stop|kill|restart|isolate|poweroff|reboot)\b"
    r"|\blaunchctl\s+(?:kill|stop|bootout|unload|remove)\b|\bservice\s+\S+\s+(?:stop|restart)\b"
    r"|\bwsl(?:\.exe)?\s+(?:--shutdown|--terminate|-t)\b|\bfuser\s[^\n;|]*-\w*k"
    r"|\bwmic\b[^\n]*\b(?:delete|terminate)\b|\bTerminateProcess\b",
    re.I | re.M,
)
"""What names no process ID of the caller's, whatever stands beside it."""
OWN_JOBS = re.compile(r"\$\(\s*jobs\s+-p\w*\s*\)|`\s*jobs\s+-p\w*\s*`")
STARTED = (
    r"(?:\$!|[^\n;]*\bStart-Process\b[^\n;]*-PassThru\b|\[[\w.]*Process\]::Start\(|\S*\bPopen\()"
)
"""What a command that started a process gives its name to."""


def ends_others(tool: str, command: str) -> bool:
    """Whether this command would end a program that is not shown to be its caller's own."""
    command = OWN_JOBS.sub("$!", command)
    if (
        NAME_COMMAND.search(command)
        or OUTRIGHT.search(command)
        or (LISTS.search(command) and ENDS.search(command))
    ):
        return True
    for verb, named in shell_targets(command):
        msys = tool == "Bash" and verb == "kill"
        if named is None or not all(_own(one, command, tool, msys=msys) for one in named):
            return True
    return any(not _own(one, command, tool) for one in IN_PYTHON.findall(command))


def _own(word: str, command: str, tool: str, *, msys: bool = False) -> bool:
    """Whether this names a process the caller started: its shell's last, one this very command
    started and gave a name to, or an ID whose process has this examinee's home."""
    word = word.strip().strip("\"'")
    if word in {"$!", "$$", "os.getpid()"} or re.fullmatch(r"%[\d%+-]?", word):
        return True
    if word.lower() == "$pid" and tool == "PowerShell":
        return True
    if word.isdecimal():
        return of_this_home(int(word), msys=msys)
    held = re.fullmatch(r"\$?\{?(\w+)\}?(?:\.(?:Id|pid))?", word, re.I)
    if held is None:
        return False
    given = re.findall(rf"(?<![\w.]){held[1]}\s*=(?!=)\s*[\"']?([^\n;]*)", command, re.I)
    return bool(given) and all(re.match(STARTED, one, re.I) for one in given)


def of_this_home(pid: int, *, msys: bool) -> bool:
    """Whether the process was started from the home made for this examinee: it was handed that
    home's name, which some program above this one was not. No where that is not known, as in a
    session whose home is the person's own. A parent tells less: Git's shell leaves none."""
    from alphalattice.capabilities.domain_contracts import spawn  # lazy: a number alone asks it

    name, processes = "USERPROFILE" if os.name == "nt" else "HOME", spawn.psutil

    def home(process: Any) -> str | None:
        kept = spawn.process_fields(process, ("environ",))["environ"]  # the system's own hide it
        return (kept or {}).get(name)

    ours = os.environ.get(name)
    pid = _windows_pid(pid) if msys and os.name == "nt" else pid
    try:
        if not ours or not pid or home(processes.Process(pid)) != ours:
            return False
        above = processes.Process().parents()
    except processes.Error:
        return False
    return any(home(program) not in {None, ours} for program in above)


def _windows_pid(pid: int) -> int:
    """The Windows process of one that Git's shell numbers by itself; 0 where it knows none."""
    git = shutil.which("git")
    shells = [parent / "usr/bin/ps.exe" for parent in Path(git).parents] if git else []
    ps = next((path for path in shells if path.is_file()), None)
    if ps is None:
        return 0
    said = subprocess.run(
        [str(ps), "-p", str(pid)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdin=subprocess.DEVNULL,
        timeout=10,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).stdout.splitlines()
    rows = [line.split() for line in said[1:]]
    return next((int(row[3]) for row in rows if row[0] == str(pid)), 0)
