"""Which release of ours a text in a person's project is from, known by its digest.

Setup writes our guides, skills and role cards into the project. A copy that still reads as a
release shipped it is ours, and setup renews it; any other is the person's and stays. The digest
is taken over the text's plain form: one kind of line end, and one word for the place of our
command, since setup writes into some files where the computer it runs on keeps it.

The launches that setup ever wrote are a closed list, by where it wrote them. A text names our
command, or its place in uv's folder of tools. What a card may run names a bundle's program by
its place in the installation. For a uvx run that is an environment uv makes in its cache, anew
for each release and throws away: in this computer's own cache it is ours, and the same shape
anywhere else is not. A server's entry starts there too, or by uvx: with our package alone, or by
the line the README prints for a first install, word for word. Any other launch is the person's:
one option more, another package, another installation, or one command of a text started otherwise
than the rest.

`released-texts.json` holds the digests of the releases still in use, each made by running that
release's own setup.
"""

from __future__ import annotations

import json
import os
import re
import tomllib
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Final

from alphalattice.capabilities.domain_contracts.project_layout import (
    own_launcher,
    runtime_json,
    tool_bin,
    uv_cache,
)
from alphalattice.foundation.data_layer.chain import digest
from alphalattice.interface.local_application.request_offers import (
    bundle_command,
    join,
    shells_own,
)
from alphalattice.kernel.config import current as process_config

RELEASED_TEXTS: Final = "src/alphalattice/interface/local_application/released-texts.json"
"""Each path of a project with its plain digests, and the release that first shipped each."""
_NAME: Final = "alphalattice"
_SHELLS: Final = ("powershell", "posix")
_VERSION: Final = r"[0-9]+(?:\.[0-9]+)+"


def _brought(name: str) -> str:
    """One of the two files the first install brings, as an address, in any folder."""
    address = rf"""file:///[^\s'"`]+/{_NAME}-runtime-{name}\.txt"""
    return rf"""(?:{address}|'{address}'|"{address}")"""


_THROUGH_UVX: Final = (
    rf"(?:uvx|uv tool uvx) (?:--from {_NAME}(?:=={_VERSION})?"
    r"|--offline --isolated --managed-python --python 3\.14"
    rf" --from {_NAME}=={_VERSION}"
    rf" --with-requirements {_brought('requirements')} --overrides {_brought('overrides')}) "
)
"""uvx up to the program it runs, which a Mac's list of processes calls `uv tool uvx`."""


def own_places() -> tuple[str, str, str]:
    """Where setup finds the command of the installation that runs it: in uv's folder of tools, and
    beside its own Python; and uv's cache. A uvx run stands in that cache, wherever uv's settings
    put it, and every uv leaves two marks at its root. An upgrade in place keeps the two; any other
    place outside the cache is another installation, which the person may keep on purpose."""
    beside, values, here = own_launcher(), process_config().public, Path.cwd()
    archive = beside.parent.parent.parent
    marked = all((archive.parent / one).is_file() for one in ("CACHEDIR.TAG", ".gitignore"))
    run_there = marked and re.fullmatch(r"archive-v\d+", archive.name) is not None
    cache = archive.parent if run_there else uv_cache(values, here)
    return str(tool_bin(values, here) / beside.name), str(beside), str(cache)


_ARCHIVE, _ENVIRONMENT = "uvsarchivefolder", "uvsenvironmentfolder"
"""What stands for the two names uv gives anew, while a path is written in each quoting."""


def _programs(places: tuple[str, str, str], name: str = _NAME) -> list[str]:
    """Where a program of ours stands: its two places, and any environment in uv's cache."""
    tool, beside, cache = map(Path, places)
    scripts = "Scripts" if os.name == "nt" else "bin"
    kept = cache / _ARCHIVE / _ENVIRONMENT / scripts / beside.name
    return [str(one.with_stem(name)) for one in (tool, beside, kept)]


def _any_of(spellings: Iterable[str]) -> str:
    longest = sorted(map(re.escape, set(spellings)), key=lambda one: (-len(one), one))
    found = "|".join(longest).replace(_ARCHIVE, r"archive-v\d+").replace(_ENVIRONMENT, r"[\w-]+")
    return f"(?{'i' if os.name == 'nt' else ''}:{found})"


def _launches(places: tuple[str, str, str]) -> tuple[re.Pattern[str], re.Pattern[str]]:
    """The launches as they stand in a text, and at the start of what a card may run, in each
    quoting setup has used. A rule repeats its command behind PowerShell's call sign and in other
    quotes, without those it had."""

    def spelled(path: str) -> set[str]:
        written = {write([path], shell) for write in (join, shells_own) for shell in _SHELLS}
        return written | {bundle_command([path])}

    everywhere = set().union(*map(spelled, _programs(places)))
    ruled = _any_of(everywhere | {one.replace("'", "") for one in everywhere})
    return (
        re.compile(rf"""(?<![\w./\\:'"-]){_any_of(spelled(places[0]))}(?=[ `])"""),
        re.compile(rf"""^(?:& )*["']?(?:& )*{ruled}["']*(?= )"""),
    )


_STARTED: Final = f"<{_NAME}>"
"""What stands in a plain text for the place of our command that setup wrote into it."""
_RULE: Final = re.compile(r'(?m)^(  - \{action: "shell", resource: )("(?:\\.|[^"\\\n])*")')
_TOOLS: Final = re.compile(r"(?m)^(tools: )(.*)$")
_ALLOWED: Final = re.compile(r"(?<=\bBash\().*?(?=:\*\))")
_INSTRUCTIONS: Final = re.compile(
    r"(?ms)^(developer_instructions[ \t]*=[ \t]*)"
    r"(?:\"\"\".*?\"\"\"|'''.*?'''|\"(?:\\.|[^\"\\])*\"|'[^'\r\n]*')"
)


def _plain(text: str, places: tuple[str, str, str]) -> str:
    said, ruled = _launches(places)

    def rule(line: re.Match[str]) -> str:
        return line[1] + ruled.sub(_STARTED, str(json.loads(line[2])))

    def tools(line: re.Match[str]) -> str:
        given = str(json.loads(line[2])) if line[2].startswith('"') else line[2]
        return line[1] + _ALLOWED.sub(lambda one: ruled.sub(_STARTED, one[0]), given)

    return said.sub(_STARTED, _TOOLS.sub(tools, _RULE.sub(rule, text), count=1))


def plain(path: str, body: bytes, places: tuple[str, str, str] | None = None) -> bytes:
    """The text of a project's file as it reads on every computer where setup found our command
    in the same way: by its name, or by its place.

    Args:
        path: Its place in the project.
        body: Its bytes there.
        places: Where the setup that wrote it found our command, and uv's cache; the running
            installation's own when omitted.
    """
    places = own_places() if places is None else places
    try:
        text = body.decode("utf-8").replace("\r\n", "\n")
    except UnicodeDecodeError:
        return body
    if path.endswith(".toml"):
        try:
            held = tomllib.loads(text).get("developer_instructions")
        except tomllib.TOMLDecodeError:
            return text.encode("utf-8")
        if not isinstance(held, str):
            return text.encode("utf-8")
        said = json.dumps(_plain(held, places), ensure_ascii=False)
        return _INSTRUCTIONS.sub(lambda m: m[1] + said, text, count=1).encode("utf-8")
    return _plain(text, places).encode("utf-8")


def released() -> Mapping[str, Mapping[str, str]]:
    """By path, the plain digests the releases shipped there, each with the first that did."""
    texts: Mapping[str, Mapping[str, str]] = runtime_json(RELEASED_TEXTS)["texts"]
    return texts


def release_of(path: str, body: bytes) -> str | None:
    """The first release that shipped this text at this path, or None for the person's own."""
    known = released().get(path)
    return known.get(digest(plain(path, body))) if known else None


def entry_of(text: str, name: str) -> str | None:
    """The lines of a TOML table of this name as they stand, without the blanks and comments that
    lead to the next one, or None where the file has none."""
    found = re.search(rf"(?ms)^\[{re.escape(name)}\][ \t]*\r?\n.*?(?=^\[|\Z)", text)
    if found is None:
        return None
    lines = found[0].splitlines(keepends=True)
    while lines and (not lines[-1].strip() or lines[-1].lstrip().startswith("#")):
        lines.pop()
    return "".join(lines).rstrip("\r\n")


def entry_release(path: str, name: str, entry: str) -> str | None:
    """The first release that wrote this table of an app's settings, or None for a changed one."""
    known = released().get(f"{path}#{name}")
    return known.get(digest(entry.replace("\r\n", "\n").encode("utf-8"))) if known else None


def only_started_otherwise(entry: object, ours: Mapping[str, object]) -> bool:
    """Whether an entry for our server is one that setup wrote and only another start of ours
    tells it from `ours`: every word of its start is asked of the list."""
    if not isinstance(entry, Mapping):
        return False

    def rest(one: Mapping[str, object]) -> str:
        kept = {name: value for name, value in one.items() if name not in {"command", "args"}}
        return json.dumps(kept, sort_keys=True)

    command, args = entry.get("command"), entry.get("args", [])
    words = [*(command if isinstance(command, list) else [command]), args]
    if not isinstance(args, list) or rest(entry) != rest(ours):
        return False
    return _starts_our_server([*words[:-1], *args])


def _starts_our_server(words: list[object]) -> bool:
    server = f"{_NAME}-mcp"
    said = [word for word in words if isinstance(word, str) and not re.search("['\"`]", word)]
    if not said or len(said) != len(words):
        return False
    if len(said) > 1:
        line = " ".join(said)
        return line.count(" ") == len(said) - 1 and (
            re.fullmatch(_THROUGH_UVX + server, line) is not None
        )
    return re.fullmatch(_any_of(_programs(own_places(), server)), said[0]) is not None


def starts(entry: object) -> str | None:
    """The release an entry for our server names, where it names one."""
    named = re.search(rf"{_NAME}==([0-9][0-9.]*[0-9])", json.dumps(entry))
    return named[1] if named else None


def number(release: str) -> list[int]:
    """What orders the releases."""
    return [int(part) for part in re.findall(r"\d+", release)]


def newest(releases: Iterable[str]) -> str:
    """The latest of these releases."""
    return max(releases, key=number)
