"""Read shell text for process termination selectors without running the command."""

from __future__ import annotations

import re

if __package__:
    from collections.abc import Iterator

LISTS = re.compile(
    r"\bGet-Process\b|\bgps\b|\bGetProcess(?:es)?(?:By\w+)?\b|\bprocess_iter\b|\bWin32_Process\b"
    r"|\bpsutil\.(?:pids\b|Process\(\s*[^)\s])",
    re.I,
)
"""Where a program finds processes it holds no handle of."""
ENDS = re.compile(
    r"\.(?:kill|terminate)\s*\(|\bTerminate\b|\bRemove-(?:CimInstance|WmiObject)\b", re.I
)
VERB = re.compile(
    r"(?<![\w.$-])(?P<verb>Stop-Process|spps|taskkill(?:\.exe)?|tskill(?:\.exe)?)(?![\w=(-])"
    r"|(?:^|[\n;&|({`\"']|\b(?:do|then|else|sudo|exec|xargs(?:\s+-\S+(?:\s+\d+)?)*)\s)\s*"
    r"(?:/\S*/)?(?P<kill>kill)(?:\.exe)?(?=\s+[-$%`(\d\"'{]|\s*(?:$|[;|&)}\"'`]))",
    re.I | re.M,
)
"""`kill` counts where a command stands, before something that may be a process."""
IN_PYTHON = re.compile(r"\b(?:os\.killpg|os\.kill|process\.kill)\(\s*([^,)]+)")
_NAME_VERBS = r"(?:pkill|killall5?)"
NAME_COMMAND = re.compile(rf"\b{_NAME_VERBS}\b(?!\s*[=:])", re.I)
_SHELL_NAME = re.compile(
    rf"(?:^|[\n;&|(\x7b\x60]|\b(?:sudo|exec|xargs)\s+|\b(?:ba|z)?sh\s+-c\s+[\"'])"
    rf"\s*(?:/\S*/)?{_NAME_VERBS}(?=\s|$)(?!\s+-(?:0|s\s+0)\b)",
    re.I | re.M,
)
SELECTOR = re.compile(
    r"\b(?:pgrep|pidof|process_iter|GetProcessesByName|Win32_Process)\b"
    r"|\b(?:Get-Process|gps)\b(?![^;|\n]*\s-Id\s)"
    r"|(?:^|[;&|\n])\s*ps(?:\.exe)?\s",
    re.I,
)
NAME_STOP = re.compile(r"\b(?:Stop-Process|spps)\b(?![^;|\n]*\s-Id\s)", re.I)


def shell_targets(command: str) -> Iterator[tuple[str, list[str] | None]]:
    """Each shell termination verb and its PID arguments, if it supplies them."""
    for found in VERB.finditer(command):
        verb = (found["verb"] or found["kill"]).lower().removesuffix(".exe")
        rest = re.split(r"[\n;|&)}]", command[found.end() :], maxsplit=1)[0]
        if (before := command[found.start("kill") - 1 : found.start("kill")]) in {"'", '"'}:
            rest = rest.partition(before)[0]  # a command in quotes ends where they do
        # In a program's list of words each stands in quotes, with commas between.
        words = re.sub(r"[\"'\[\],`]", " ", rest).split()
        yield verb, _named(verb, words)


def ends_by_selection(command: str) -> bool:
    """Whether a termination selects programs by name, pattern, enumeration or group."""
    if _SHELL_NAME.search(command):
        return True
    selected = SELECTOR.search(command) is not None
    if selected and ENDS.search(command):
        return True
    for verb, named in shell_targets(command):
        if named is None and (
            verb in {"taskkill", "tskill"} or selected or NAME_STOP.search(command)
        ):
            return True
        if (
            named
            and verb in {"stop-process", "spps"}
            and any(re.fullmatch(r"[a-zA-Z_*?][\w.*?-]*", value) for value in named)
        ):
            return True
        if (
            selected
            and verb == "kill"
            and (named is None or any(not value.isdecimal() for value in named))
        ):
            return True
    return False


def _named(verb: str, words: list[str]) -> list[str] | None:
    """The process IDs a command ends; none where it only asks, None where it names no ID."""
    if verb == "taskkill":
        words = [re.sub(r"^/{1,2}|^-{1,2}", "/", word).lower() for word in words]
        if {"/im", "/fi", "/s"} & {*words} or "/pid" not in words:
            return None
        return [words[at + 1] for at, word in enumerate(words[:-1]) if word == "/pid"] or None
    if verb == "kill" and (words[:1] in (["-0"], ["-l"], ["-L"])):
        return []  # it asks whether one lives, or which signals there are
    named, given = [], iter(words)
    for at, word in enumerate(given):
        low = word.lower()
        if (low in {"-s", "-n"} and verb == "kill" and not at) or low in {"-erroraction", "-ea"}:
            next(given, None)
        elif low.startswith(("-n", "-processn")) and not (verb == "kill" and not at):
            return None  # by its name
        elif re.fullmatch(r"-\d+", word) and at:
            return None  # a whole group, or every process there is
        elif not re.match(r"-|\d*>|\$null$|/dev/null$", low):
            named.append(word)
    return named or None
