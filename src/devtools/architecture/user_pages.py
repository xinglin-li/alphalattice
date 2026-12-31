"""The pages a user reads, held to what a machine can see of them.

No page grows worse, and no command changes without its page.
`config/registries/user-pages.json` lists the developers' pages (every other page is a user's), the
words of our inside with what to write in their place, the ceiling (each fault that stands on a
page, a count that only falls), the release whose number its passages were marked with, and the
commands the function pages tell, as they were last told.
Whether a page is worth reading no count here says.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
import tomllib
import zlib
from collections import Counter
from collections.abc import Collection, Iterator, Mapping
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any, Final

from alphalattice.interface.local_application import cli as cli  # declares the parser
from alphalattice.interface.local_application import tool_lines
from alphalattice.interface.local_application.command_forms import COMMON_FIELDS
from alphalattice.kernel.config import maintainer_entry
from alphalattice.protocols.research_authoring.selection import load_safe_yaml_document

LEDGER: Final = "config/registries/user-pages.json"
FUNCTIONS: Final = "docs/site/functions.yml"
NAVIGATION: Final = "docs/site/navigation.toml"
PROSE: Final = "docs/site/prose"
ROOTS: Final = ("docs/public-source", PROSE)
READMES: Final = ("README.md", "README.zh-CN.md")
CODE_LINE: Final = 110
"""The most characters of a code line a phone shows without a scroll that hides its end. A command
keeps its one line at any length: no break between its words is read alike by every shell."""
WALL: Final = {"en": 95, "zh": 260}
"""The most words, or Chinese characters, of one paragraph."""
APART: Final = 14 * 24 * 3600
"""How much later than its twin a page may have changed."""
ASK_FIRST: Final = "Ask first whether the product is at fault and not the text"
FAULTS: Final = {
    "bom": "save as UTF-8 without a byte-order mark",
    "code": f"a line is past {CODE_LINE} characters and no command: break it",
    "name": "a name with an underscore: say what it is, as the reader would",
    "wall": "a paragraph is a wall: split it, or cut what the reader does not need",
    "inside": "a word of our inside",
    "sentence": "the page opens with no sentence a person says for it: show one as a text block",
    "alone": "the page has no twin in the other language: write it",
    "behind": "its twin changed two weeks before it, or earlier: bring the twin along",
}
_FENCE: Final = re.compile(r"^ *(```|~~~).*?^ *\1[^\n]*$", re.M | re.S)
_HIDDEN: Final = re.compile(
    r"\A---\n.*?\n---\n|<!--.*?-->|(?<=\])\([^)]*\)|<[^>\n]+>|https?://\S+|\{[^}\n]*\}"
    r"|`(?:alphalattice|uv|uvx|pip|git|claude|codex|python) [^`]*`",
    re.S,
)
_NAME: Final = re.compile(r"\b[a-z]+_[a-z_]+\b")
_PARAGRAPH: Final = re.compile(r"\S.*?(?=\n\s*\n|\Z)", re.S)
_NO_PARAGRAPH: Final = re.compile(r"\||[-*+] |\d+\. |#|>|!")

Found = tuple[str, str, str, int]
"""One fault: the page, its kind, what is at fault, and the line."""
Ceiling = dict[str, dict[str, dict[str, int]]]
"""Page, kind of fault, what is at fault, how often it stands."""


_NONE: Final = "no command"


def _blank(text: str, pattern: re.Pattern[str]) -> str:
    """The text with each match emptied and every line where it was."""
    return pattern.sub(lambda one: re.sub(r"[^\n]", " ", one[0]), text)


def _mark(text: str) -> str:
    """A passage by its first words and its whole text, so that a changed one is another."""
    words = " ".join(text.split())
    return f"{words[:48]} #{zlib.crc32(words.encode()):08x}"


def as_marked(text: str, now: str, marked: str) -> str:
    """A text as it read at the release its marks were taken at: a cut writes its own number into
    a passage, which stays the same passage."""
    return re.sub(rf"(?<![\d.]){re.escape(now)}(?!\.?\d)", marked, text)


def language(page: str) -> str:
    """The language a page is written in, by its place."""
    return "zh" if f"{PROSE}/zh/" in page or ".zh-CN." in page else "en"


def faults(text: str, tongue: str, words: Mapping[str, str]) -> Iterator[tuple[str, str, int]]:
    """Each fault of a page's own text: its kind, what is at fault and the line."""

    def line(at: int) -> int:
        return text.count("\n", 0, at) + 1

    if text.startswith("\ufeff"):
        yield "bom", "U+FEFF", 1
    for fence in _FENCE.finditer(text):
        for number, code in enumerate(fence[0].split("\n")):
            if len(code) > CODE_LINE and not code.lstrip().startswith("alphalattice "):
                yield "code", _mark(code), line(fence.start()) + number
    bare = _blank(_blank(text, _FENCE), _HIDDEN)
    for name in _NAME.finditer(bare):
        yield "name", name[0], line(name.start())
    for one in _PARAGRAPH.finditer(bare):
        long = len(re.sub(r"\s", "", one[0])) if tongue == "zh" else len(one[0].split())
        if long > WALL[tongue] and not _NO_PARAGRAPH.match(one[0]):
            yield "wall", _mark(one[0]), line(one.start())
    for word in words:
        edge = "" if tongue == "zh" else r"\b"
        stem = re.escape(word.rstrip("*")) + (r"\w*" if word.endswith("*") else "")
        plural = "" if tongue == "zh" or word.endswith("*") else "(?:e?s)?"
        for hit in re.finditer(edge + stem + plural + edge, bare, re.I):
            yield "inside", word, line(hit.start())


def ledger(root: Path) -> dict[str, Any]:
    """The register as it stands."""
    held: dict[str, Any] = json.loads((root / LEDGER).read_text(encoding="utf-8"))
    return held


def pages(root: Path, developers: Collection[str]) -> list[str]:
    """Every page a user reads: a page no pattern of the developers' names is one."""
    found = [*READMES]
    for base in ROOTS:
        for folder, _, files in (root / base).walk(on_error=_unread):
            found += [(folder / name).relative_to(root).as_posix() for name in files]
    return sorted(
        page
        for page in found
        if page.endswith(".md") and not any(fnmatchcase(page, one) for one in developers)
    )


def _unread(error: OSError) -> None:
    raise error


def twins(root: Path) -> dict[str, str]:
    """Each page with the one that says the same in the other language."""
    pairs = [
        READMES,
        ("docs/public-source/README.md", "docs/public-source/README.zh-CN.md"),
    ]
    layout = tomllib.loads((root / NAVIGATION).read_text(encoding="utf-8"))
    for page in layout["pages"]:
        if page["kind"] == "prose":
            old = page.get("legacy", {})
            en, zh = (
                f"docs/public-source/{old[one]}" if one in old else f"{PROSE}/{one}/{page['path']}"
                for one in ("en", "zh")
            )
            pairs.append((en, zh))
    return {one: other for en, zh in pairs for one, other in ((en, zh), (zh, en))}


def behind(root: Path, other: Mapping[str, str]) -> set[str]:
    """The pages that changed at least `APART` after their twin did; none where there is no history.

    A page the working tree changes, changes now. Only a page whose twin stands still in this time
    has its two commits looked for: a walk of the whole history takes two seconds.
    """

    def git(*words: str) -> list[str]:
        done = subprocess.run(
            ["git", *words],
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
            stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            check=False,
        )
        return done.stdout.splitlines() if done.returncode == 0 else []

    since = git("rev-list", "-1", f"--before={APART}.seconds", "HEAD")
    if not since:
        return set()
    moved = {*git("diff", "--name-only", since[0], "--", *READMES, *ROOTS)}
    here = {*git("diff", "--name-only", "HEAD", "--", *READMES, *ROOTS)}

    def changed(page: str) -> float:
        return (
            time.time() if page in here else float(git("log", "-1", "--format=%ct", "--", page)[0])
        )

    return {
        page
        for page in moved & other.keys()
        if (twin := other[page]) not in moved
        and git("ls-files", "--", twin)
        and git("ls-files", "--", page)
        and changed(page) - changed(twin) >= APART
    }


def functions(root: Path) -> dict[str, dict[str, Any]]:
    """The functions the overview names, each with its page and the commands that do it."""
    told: dict[str, dict[str, Any]] = load_safe_yaml_document(
        (root / FUNCTIONS).read_text(encoding="utf-8")
    )
    return told


def found(root: Path, only: Collection[str] | None = None) -> list[Found]:
    """Every fault of the users' pages, or of `only` these."""
    held = ledger(root)
    of_functions = {
        f"{PROSE}/{one}/{row['page']}" for row in functions(root).values() for one in ("en", "zh")
    }
    other = twins(root)
    late = behind(root, other)
    now = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    out: list[Found] = []
    for page in pages(root, held["developers"]):
        if only is not None and page not in only:
            continue
        text, tongue = (root / page).read_text(encoding="utf-8"), language(page)
        text = as_marked(text, now, held["release"])
        out += [(page, *one) for one in faults(text, tongue, held["words"][tongue])]
        if page in of_functions and "```text\n" not in text.partition("\n## ")[0]:
            out.append((page, "sentence", "", 1))
        twin = other.get(page)
        if twin is None or not (root / twin).is_file():
            out.append((page, "alone", "", 1))
        elif page in late:
            out.append((page, "behind", "", 1))
    return out


def counted(rows: Collection[Found]) -> Ceiling:
    """The faults as the ceiling keeps them."""
    out: Ceiling = {}
    for (page, kind, said), count in sorted(Counter(row[:3] for row in rows).items()):
        out.setdefault(page, {}).setdefault(kind, {})[said] = count
    return out


def worse(
    ceiling: Ceiling, rows: Collection[Found], words: Mapping[str, Mapping[str, str]]
) -> list[str]:
    """Each fault above its page's ceiling, with its page, line and what to do."""
    out = []
    now = Counter(row[:3] for row in rows)
    for (page, kind, said), count in sorted(now.items()):
        if count > ceiling.get(page, {}).get(kind, {}).get(said, 0):
            lines = ", ".join(str(row[3]) for row in rows if row[:3] == (page, kind, said))
            write = words[language(page)].get(said, "") if kind == "inside" else ""
            shown = f" ({said.partition(' #')[0]})" if said else ""
            instead = f': write "{write}"' if write else ""
            out.append(f"{page}:{lines}: {FAULTS[kind]}{shown}{instead}. {ASK_FIRST}.")
    return out


def lowered(ceiling: Ceiling, rows: Collection[Found]) -> Ceiling:
    """The ceiling with every count that fell brought down, and none raised."""
    now = counted(rows)
    out: Ceiling = {}
    for page, kinds in ceiling.items():
        for kind, held in kinds.items():
            stands = now.get(page, {}).get(kind, {})
            left = {
                said: min(count, stands[said]) for said, count in held.items() if said in stands
            }
            if left:
                out.setdefault(page, {})[kind] = left
    return out


def commands(root: Path) -> dict[str, str]:
    """Each command a function's page tells, as its caller sees it: its fields, `!` for one it
    needs, and the values a field may have."""
    usual = COMMON_FIELDS | {
        "wait",
        "max_wait",
        "section",
        "list_next",
        "next_from",
        "view",
        "goal",
    }
    out = {}
    for name in sorted({one for row in functions(root).values() for one in row["commands"]}):
        if name not in tool_lines.names():
            raise ValueError(f"{FUNCTIONS} names `{name}`, a command that does not stand")
        out[name] = " ".join(
            f"{key}{'!' * field.required}{f'={"|".join(field.choices)}' if field.choices else ''}"
            for key, field in sorted(tool_lines.fields_of(name).items())
            if key not in usual
        )
    return out


def told_by(root: Path) -> dict[str, list[str]]:
    """Each command with the pages, in both languages, that tell it."""
    out: dict[str, list[str]] = {}
    for row in functions(root).values():
        for name in row["commands"]:
            out.setdefault(name, []).extend(f"{PROSE}/{one}/{row['page']}" for one in ("en", "zh"))
    return out


def untold(root: Path, before: Mapping[str, str], now: Mapping[str, str]) -> list[str]:
    """Each command that is no longer what its page was last read against."""
    pages_of = told_by(root)
    return [
        f"`{name}` changed from `{before.get(name, _NONE)}` to `{now.get(name, _NONE)}`: say it in"
        f" {' and '.join(pages_of.get(name, [FUNCTIONS]))}, then run python -m"
        " devtools.architecture.user_pages --write, with --why and one line where no page moves."
        for name in sorted(before.keys() | now.keys())
        if before.get(name) != now.get(name)
    ]


def grew(
    before: Mapping[str, Any],
    after: Mapping[str, Any],
    pages_of: Mapping[str, Collection[str]],
    changed: Collection[str],
) -> list[str]:
    """What a change to the register may not do: raise a count, or take a command as told with none
    of its pages changed beside it and no line that says why."""
    old: Ceiling = before["ceiling"]
    out = [
        f"{LEDGER}:1: {page}: {FAULTS[kind]}. Its count rose from {held} to {count}, and the"
        f" ceiling only falls: repair the page. {ASK_FIRST}."
        for page, kinds in after["ceiling"].items()
        for kind, rows in kinds.items()
        for said, count in rows.items()
        if count > (held := old.get(page, {}).get(kind, {}).get(said, 0))
    ]
    for name, now in after["commands"].items():
        why = after["why"].get(name, "").strip()
        if now == before["commands"].get(name) or (why and why != before["why"].get(name)):
            continue
        behind = [page for page in pages_of.get(name, ()) if page not in changed]
        if behind:
            out.append(
                f"{LEDGER}:1: `{name}` changed and {' and '.join(behind)} did not: say it there, or"
                " give the line that says why no page moves (--why). " + ASK_FIRST + "."
            )
    return out


@maintainer_entry
def main(argv: list[str] | None = None) -> int:
    """Say what stands above the ceiling; `--write` lowers it and takes the commands as told."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--write", action="store_true", help="lower the ceiling, take commands as told"
    )
    parser.add_argument("--why", help="with --write: why the changed command's page does not move")
    args = parser.parse_args(argv)
    root = Path(__file__).resolve().parents[3]
    held, rows, now = ledger(root), found(root), commands(root)
    for line in worse(held["ceiling"], rows, held["words"]):
        print(line)
    if not args.write:
        print("\n".join(untold(root, held["commands"], now)))
        return 0
    if args.why:
        held["why"] |= {
            name: args.why for name, one in now.items() if held["commands"].get(name) != one
        }
    held |= {"ceiling": lowered(held["ceiling"], rows), "commands": now}
    held["why"] = {name: why for name, why in held["why"].items() if name in now}
    text = json.dumps(held, ensure_ascii=False, indent=1) + "\n"
    (root / LEDGER).write_text(text, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
