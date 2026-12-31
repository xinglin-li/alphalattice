"""The documentation's pages, each section under the address a reader opens it at, and the agents'
own pages, each section under its name here.

A page is read as it stands in the repository. A wheel carries the pages its runtime resources
name, and those are the pages read here, so none is copied, chosen twice or older than itself.
"""

from __future__ import annotations

import re
import tomllib
from collections import Counter
from collections.abc import Iterator, Mapping
from functools import cache, lru_cache
from pathlib import Path
from types import MappingProxyType
from typing import Any, Final, Literal, NamedTuple

from alphalattice.capabilities.domain_contracts.environment import package_versions
from alphalattice.capabilities.domain_contracts.runtime_resources import (
    RUNTIME_MANIFEST,
    json_file,
    message_entries,
    resolve_playpen_root,
    resource_path,
)
from alphalattice.capabilities.knowledge.known import Language

NAVIGATION: Final = "docs/site/navigation.toml"
"""The documentation's map: every page's route, and the file it is read from."""
SITE: Final = "https://alphalattice.dev/docs/"
AGENTS: Final = "agents/"
"""The agents' own pages, how to do a step of the work: in `docs/agents`, on no map of the site, in
English for a question in either language. `agents/<page>#<section>` is how a section is named."""
SAID: Final = 600
"""How wide a passage is, and what an answer tells of a section; a Chinese character counts two."""
NOTES_KEPT: Final = 2
"""How many versions' notes are read, the newest first."""

_FROM: Final = " from "
_HEADING: Final = re.compile(r"(#{1,6}) +(.+?)(?: *\{#([^}\s]+)\})? *#*$")
_FENCE: Final = re.compile(r"\s*(`{3,}|~{3,})")
_VERSION: Final = re.compile(r"\d+(?:\.\d+)+$")
_FRONT: Final = re.compile(r"\A---\n(.*?)\n---\n", re.DOTALL)
_EXAMPLE_GROUPS: Final = frozenset({"ask", "extend", "positions", "record"})
_BARE_EXAMPLE: Final = re.compile(
    r"\A\s*#[ \t]+[^\n]+\n(?:[ \t]*\n|[ \t]*<!--[^\n]*-->[ \t]*\n)*"
    r"(?P<fence>`{3,}|~{3,})"
)
_DESCRIPTION: Final = re.compile(r"^description: *(.+)$", re.MULTILINE)
_FOR_THE_REPOSITORY: Final = re.compile(
    r"^(?:Last checked: .*|\[English]\(.*\)|<!--.*-->)$\n?", re.MULTILINE
)
"""Lines that a page keeps for its readers in the repository or for the site's own build."""
_MARKS: Final = (
    (re.compile(r"!\[[^\]]*]\([^)]*\)(?:\{[^}]*\})?"), ""),
    (re.compile(r"\[([^\]]+)]\([^)\s]*\)(?:\{[^}]*\})?"), r"\1"),
    (re.compile(r"</?(?:a|div|figure|details|figcaption|summary|br|span)\b[^>]*>"), ""),
    (re.compile(r"^\{:[^\n]*}$", re.MULTILINE), ""),
    (re.compile(r"\*\*"), ""),
    (re.compile(r"(?<!\|)\n[ \t]*(?![-*+|>\s]|\d+\. )"), " "),
)
"""What Markdown writes for a renderer: a picture, a link's target, a tag, an attribute, bold type
and the end of a line inside a paragraph."""
_SENTENCE: Final = re.compile(r"[.!?][\"')\u201d]?(?=\s)|[\u3002\uff01\uff1f][\u201d\u300d\uff09]?")
_RULE: Final = re.compile(r"\|[ :|-]+\|$")
"""The line under a table's head."""
_WIDE: Final = re.compile(r"[\u2e80-\u9fff\uff00-\uffef]")
_NAMED: Final = re.compile(rf"(?:{re.escape(SITE)}|\b{AGENTS}(?=[a-z]))[^\s\"'<>]*(?:{_FROM}\d+)?")


class Section(NamedTuple):
    """One section of a page: the page's title, the headings it stands under with its own, and its
    words."""

    page: str
    headings: tuple[str, ...]
    words: str


def with_example_intro(text: str, route: str, language: Language) -> str:
    """Introduce a first example that stands alone under the page title."""
    if route.partition("/")[0] not in _EXAMPLE_GROUPS:
        return text
    front = _FRONT.match(text)
    start = front.end() if front else 0
    example = _BARE_EXAMPLE.match(text[start:])
    if example is None:
        return text
    at = start + example.start("fence")
    locale = "zh-CN" if language == "zh" else "en"
    intro = message_entries()["docs.first_example_intro"]["words"][locale]
    return f"{text[:at]}{intro}\n\n{text[at:]}"


def anchor_of(heading: str) -> str:
    """The anchor a heading without a written one has, on the site and in the repository."""
    return re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-")


def _width(text: str) -> int:
    return len(text) + len(_WIDE.findall(text))


def plain(text: str) -> str:
    """The text as its reader sees it, without what Markdown writes for a renderer."""
    for mark, instead in _MARKS:
        text = mark.sub(instead, text)
    return text.strip()


def _blocks(lines: list[str]) -> Iterator[str]:
    """The paragraphs, lists, tables and blocks of code that the lines hold, each whole and all
    but the code without Markdown's marks."""
    held: list[str] = []
    fence = ""
    for line in [*lines, ""]:
        marked = _FENCE.match(line)
        if marked and not fence:
            if held:
                yield plain("\n".join(held))
            fence, held = marked[1], [line]
        elif fence:
            held.append(line)
            if marked and marked[1].startswith(fence):
                yield "\n".join(held)
                fence, held = "", []
        elif line.strip():
            held.append(line)
        elif held:
            yield plain("\n".join(held))
            held = []


def _headed(text: str) -> Iterator[tuple[int, str, str, str]]:
    """Each heading's level, words and anchor, with what stands under it before the next."""
    used: Counter[str] = Counter()
    level, title, anchor, fence = 0, "", "", ""
    held: list[str] = []
    for line in [*text.split("\n"), "# "]:
        if marked := _FENCE.match(line):
            fence = "" if fence and marked[1].startswith(fence) else fence or marked[1]
        heading = None if fence else _HEADING.match(line)
        if heading is None and line != "# ":
            held.append(line)
            continue
        if level:
            yield level, title, anchor, "\n\n".join(block for block in _blocks(held) if block)
        if heading is not None:
            level, title, held = len(heading[1]), plain(heading[2]).replace("`", ""), []
            own = heading[3] or anchor_of(title)
            anchor = f"{own}_{used[own]}" if used[own] else own
            used[own] += 1


def sections_of(text: str, address: str) -> Iterator[tuple[str, Section]]:
    """Every section of one page that has words, by its address. Of the versions a page of notes
    tells, the first `NOTES_KEPT` are read."""
    front = _FRONT.match(text)
    said = _DESCRIPTION.search(front[1]) if front else None
    body = _FOR_THE_REPOSITORY.sub("", text[front.end() :] if front else text)
    page, versions, left_out = "", 0, False
    above: list[str] = []
    for level, title, anchor, words in _headed(body):
        if level == 1:
            page = title
            words = f"{said[1]}\n\n{words}".strip() if said else words
        else:
            above = [*above[: level - 2], title]
        if level == 2:
            told = bool(_VERSION.match(title))
            versions += told
            left_out = told and versions > NOTES_KEPT
        if words and not left_out:
            place = address if level == 1 else f"{address}#{anchor}"
            yield place, Section(page, () if level == 1 else tuple(above), words)


def _address(route: str, language: Language) -> str:
    """Where the site serves a page of its map: a folder's own page stands at the folder."""
    folder, _, name = route.rpartition("/")
    whole = folder if name in {"index.md", "README.md"} else route.removesuffix(".md")
    return f"{SITE}{'zh/' * (language == 'zh')}{whole}{'/' * bool(whole)}"


@lru_cache(maxsize=3)  # one a language, and the agents' own
def page_sections(language: Language | Literal["agents"]) -> Mapping[str, Section]:
    """Every section of the pages this installation carries in one language, by its address, in the
    map's order; or every section of the agents' own pages, by its name."""
    root = resolve_playpen_root(Path(__file__))
    carried = json_file(root / RUNTIME_MANIFEST)["files"]
    found: dict[str, Section] = {}
    if language == "agents":
        for file in carried:
            if file.startswith(f"docs/{AGENTS}"):
                text = resource_path(root, file).read_text(encoding="utf-8")
                found |= sections_of(text, file.removeprefix("docs/").removesuffix(".md"))
        return MappingProxyType(found)
    layout = tomllib.loads(resource_path(root, NAVIGATION).read_text(encoding="utf-8"))
    for page in layout["pages"]:
        old = page.get("legacy", {}).get(language)
        place = f"public-source/{old}" if old else f"site/prose/{language}/{page['path']}"
        if (file := f"docs/{place}") in carried:
            text = resource_path(root, file).read_text(encoding="utf-8-sig")
            route = page["path"]
            found |= sections_of(
                with_example_intro(text, route, language), _address(route, language)
            )
    return MappingProxyType(found)


def _beside(address: str) -> Mapping[str, Section]:
    """The sections among which one of this address stands."""
    if address.startswith(AGENTS):
        return page_sections("agents")
    return page_sections("zh" if address.startswith(f"{SITE}zh/") else "en")


def section_at(place: str, language: Language) -> str:
    """The address of the section named `<page>#<anchor>`, or `<page>` for what a page opens with.
    One that ends in `#` is the page's first section under a heading, whatever a version calls
    it."""
    page, mark, anchor = place.partition("#")
    address = f"{_address(page, language)}{mark}{anchor}"
    held = page_sections(language)
    if mark and not anchor:
        return next(one for one in held if one.startswith(address))
    if address not in held:
        raise ValueError(f"pages.section_absent: {address}")
    return address


def pieces(words: str) -> Iterator[tuple[int, str]]:
    """A section's words in passages up to `SAID` wide, each with the place it starts at: cut
    between two blocks alone, so a longer table or block of code stands whole."""
    start, held, wide, at = 0, "", 0, 0
    inside = ""
    for block in words.split("\n\n"):
        place, at = at, at + len(block) + 2
        more = _width(block)
        if held and not inside and wide + more > SAID:
            yield start, held
            start, held, wide = place, block, more
        else:
            held, wide = f"{held}\n\n{block}" if held else block, wide + more
        for line in block.split("\n"):
            if marked := _FENCE.match(line):
                inside = "" if inside and marked[1].startswith(inside) else inside or marked[1]
    if held:
        yield start, held


def _ends(words: str) -> list[int]:
    """Where the words may be cut: after a sentence, a table's row or a whole block of code, and
    never after what only leads to the next line, as a colon or a table's head does."""
    ends: list[int] = []
    at, inside = 0, ""
    lines = words.split("\n")
    for line, after in zip(lines, [*lines[1:], ""], strict=True):
        marked = _FENCE.match(line)
        if marked:
            inside = "" if inside and marked[1].startswith(inside) else inside or marked[1]
        if not inside:
            if not marked and not line.startswith("|"):
                ends += [at + one.end() for one in _SENTENCE.finditer(line)]
            if not (line.endswith((":", "\uff1a")) or _RULE.match(line) or _RULE.match(after)):
                ends.append(at + len(line))
        at += len(line) + 1
    return sorted({end for end in ends if words[:end].strip()} | {len(words)})


@cache
def _pages_called() -> Mapping[str, str]:
    """What opens each page by a name written alone: its file's name, its path in the site and the
    last part of it, and its title, in either language and for the agents' own pages, with the
    address of its first section. A name that two pages go by opens neither."""
    root = resolve_playpen_root(Path(__file__))
    layout = tomllib.loads(resource_path(root, NAVIGATION).read_text(encoding="utf-8"))
    called: dict[str, set[str]] = {}
    for language in ("en", "zh"):
        files = {
            _address(page["path"], language): page.get("legacy", {}).get(language, "")
            for page in layout["pages"]
        }
        paths = {_address(page["path"], language): page["path"] for page in layout["pages"]}
        for address, section in page_sections(language).items():
            place = address.partition("#")[0]
            names = [place, files.get(place, ""), section.page]
            if language == "en":  # both languages have the one path
                path = paths.get(place, "")
                names += [path, path.rpartition("/")[2]]
            for name in names:
                called.setdefault(_alone(name), set()).add(place)
    for address, section in page_sections("agents").items():
        place = address.partition("#")[0]
        for name in (place, place.removeprefix(AGENTS), section.page):
            called.setdefault(_alone(name), set()).add(place)
    called.pop("", None)
    return MappingProxyType({name: next(iter(of)) for name, of in called.items() if len(of) == 1})


def _alone(name: str) -> str:
    """A page's name as it is compared: in small letters, without its scheme, ending or marks."""
    bare = name.strip(" .?!\u3002\uff1f\uff01/`'\"").casefold()
    bare = bare.removeprefix("https://").removeprefix("docs/public-source/").removesuffix(".md")
    return bare.replace("-", " ")


def named(sentence: str) -> str | None:
    """The section a sentence names by its address, with where to go on from, or the page whose
    file, path or title it is as a whole; None where it names none that is here."""
    if (page := _pages_called().get(_alone(sentence))) is not None:
        held = _beside(page)
        return page if page in held else next(one for one in held if one.startswith(f"{page}#"))
    for one in _NAMED.findall(sentence):
        address, mark, start = one.partition(_FROM)
        address = address.rstrip(".,;:!?)")
        held = _beside(address)
        if address not in held:
            address = next((there for there in held if there.startswith(f"{address}#")), "")
        if address and int(start or 0) < len(held[address].words):
            return f"{address}{mark}{start}"
    return None


def name_of(address: str, start: int) -> str:
    """How a section is named from `start` on, and opened again."""
    return f"{address}{_FROM}{start}" if start else address


def told(name: str, *, opened: bool) -> list[dict[str, Any]]:
    """What an answer may tell of a section from where its name says, the longest first: its page
    and heading, its own words cut at a sentence, where a reader opens it, the version whose
    figures it gives and the name that goes on from there. It is up to `SAID` wide unless the
    section was `opened` by its name."""
    address, _, start = name.partition(_FROM)
    section, first = _beside(address)[address], int(start or 0)
    words = section.words[first:]
    ((_, release),) = package_versions(("alphalattice",))
    ends = _ends(words)
    short = [end for end in ends if opened or _width(words[:end]) <= SAID] or ends[:1]
    return [
        {
            "page": section.page,
            **({"section": " > ".join(section.headings)} if section.headings else {}),
            "says": words[:end].strip(),
            "address": address,
            "version": release,
            **({"rest_by_search": name_of(address, first + end)} if words[end:].strip() else {}),
        }
        for end in reversed(short)
    ]


__all__ = [
    "AGENTS",
    "NAVIGATION",
    "NOTES_KEPT",
    "SAID",
    "SITE",
    "Section",
    "anchor_of",
    "name_of",
    "named",
    "page_sections",
    "pieces",
    "section_at",
    "sections_of",
    "told",
]
