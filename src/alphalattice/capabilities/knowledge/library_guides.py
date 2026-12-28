"""The installed library or pinned guide behind a method, read when the method is opened."""

from __future__ import annotations

import json
import re
from ast import Constant, JoinedStr, parse
from collections.abc import Iterator, Sequence
from importlib import resources
from importlib.metadata import PackageNotFoundError, distribution
from inspect import cleandoc, getdoc
from pathlib import Path
from typing import Any, Final

from alphalattice.capabilities.domain_contracts.environment import package_versions
from alphalattice.kernel.identity import verified_install_file

from .methods import library_distribution, library_object, library_page, methods

_TERMS: Final = re.compile(r"[a-z][a-z0-9]{2,}")
_OBJECTS: Final = re.compile(r"\b[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+\b")
_PARAGRAPHS: Final = re.compile(r"\n[ \t]*\n(?=\S)")
_FENCE: Final = re.compile(r"(?m)^ {0,3}(`{3,}|~{3,})([^\n]*)")
_MIN_EXCERPT_LENGTH: Final = 60
_MAX_EXCERPT_LENGTH: Final = 1000
_MIN_EXCERPT_TERMS: Final = 5
_COMPACT_EXCERPT_LENGTH: Final = 260
_COMMON: Final = frozenset(
    {
        "the",
        "and",
        "for",
        "what",
        "which",
        "why",
        "when",
        "how",
        "with",
        "from",
        "about",
        "does",
        "use",
        "show",
        "should",
        "method",
        "guide",
        "library",
        "test",
        "statistics",
        "this",
        "that",
        "these",
        "notes",
        "explain",
        "official",
        "documentation",
    }
)


def _bundle() -> dict[str, Any]:
    file = resources.files("alphalattice.foundation.resources") / "knowledge/library-guides.json"
    held: dict[str, Any] = json.loads(file.read_bytes())
    return held


def installed_source_path(package: str, source: dict[str, Any]) -> Path | None:
    """The installed file to which this source location applies."""
    try:
        path = Path(distribution(package).locate_file(source["path"]))
        if verified_install_file(path, source["checksum"], source["size"]):
            return path
    except (OSError, PackageNotFoundError):
        return None
    return None


def _source_doc(package: str, source: dict[str, Any]) -> str | None:
    """Read the installed literal and its ranges verified against the callable at build time."""
    if (path := installed_source_path(package, source)) is None:
        return None
    try:
        with path.open("rb") as stream:
            stream.seek(source["offset"])
            literal = stream.read(source["length"])
    except OSError:
        return None
    body = installed_literal_text(literal)
    return "\n\n".join(body[start:end] for start, end in source["passages"])


def installed_literal_text(source: bytes) -> str:
    """Read the static words in an installed docstring, leaving template slots out."""
    node = parse(source.decode("utf-8"), mode="eval").body
    if isinstance(node, Constant) and isinstance(node.value, str):
        return cleandoc(node.value)
    if isinstance(node, JoinedStr):
        return cleandoc(
            "".join(part.value if isinstance(part, Constant) else "\n\n" for part in node.values)
        )
    return ""


def _installed_doc(name: str, source: dict[str, Any]) -> tuple[str, str] | None:
    package = library_distribution(name)
    ((_, release),) = package_versions((package,))
    if release == "absent":
        return None
    if source.get("version") == release and (body := _source_doc(package, source)):
        return release, body
    try:
        doc = getdoc(library_object(name))
    except (ImportError, AttributeError):
        return None
    return (release, doc) if doc else None


def _terms(text: str) -> set[str]:
    return set(_TERMS.findall(text.casefold())) - _COMMON


def _blocks(text: str) -> Iterator[tuple[str, bool]]:
    """Yield verbatim paragraphs and complete fenced blocks, marking code examples."""
    start = 0
    opening = None
    for fence in _FENCE.finditer(text):
        if opening is None:
            yield from ((part, False) for part in _PARAGRAPHS.split(text[start : fence.start()]))
            opening = fence
        elif fence[1].startswith(opening[1]) and not fence[2].strip():
            yield text[opening.start() : fence.end()], opening[2].strip() != "{math}"
            start = fence.end()
            opening = None
    if opening is None:
        yield from ((part, False) for part in _PARAGRAPHS.split(text[start:]))


def installed_passage_ranges(literal: str, docstring: str) -> list[tuple[int, int]]:
    """Keep the complete source paragraphs also present in the installed object's docstring."""
    ranges = []
    cursor = 0
    for block, _ in _blocks(literal):
        start = literal.index(block, cursor)
        cursor = start + len(block)
        if block.strip() and block.strip("\n") in docstring:
            ranges.append((start, cursor))
    return ranges


def _passages(text: str, question: str, aliases: tuple[str, ...]) -> list[str]:
    """Rank whole upstream paragraphs and keep the indentation of any math blocks."""
    asked = question.casefold()
    wanted = _terms(asked + " " + " ".join(aliases))
    math = bool(_terms(asked) & {"formula", "equation", "mathematics"} or "公式" in question)
    examples = bool(wanted & {"example", "examples"} or "示例" in question)
    passages = [
        part.strip("\n")
        for part, code in _blocks(text.strip("\n"))
        if _MIN_EXCERPT_LENGTH <= len(part) <= _MAX_EXCERPT_LENGTH
        and len(_terms(part)) >= _MIN_EXCERPT_TERMS
        and (examples or not code)
        and (
            not part.startswith((".. ", "+++"))
            or part.startswith((".. math::", ".. note::", ".. warning::"))
        )
        and (examples or not part.startswith((">>>", "Examples", "Example", "* See :ref:")))
    ]

    def relevance(part: str) -> tuple[bool, int, int]:
        formula = math and any(
            mark in part for mark in (":math:", ".. math::", "$$", r"\frac", "{math}")
        )
        return formula, len(_terms(part) & wanted), -len(part)

    return sorted(passages, key=relevance, reverse=True)


def library_matches(sentence: str, ranked: Sequence[str]) -> tuple[str, ...]:
    """A qualified object opens a declaring record. The subject settles shared APIs."""
    asked = sentence.casefold()
    names = set(_OBJECTS.findall(asked))
    if not names:
        return ()
    records = methods()
    candidates = tuple(
        key
        for key, method in records.items()
        if any(name.casefold() in names for name in method.library)
    )
    if len(candidates) <= 1:
        return candidates

    subject = _OBJECTS.sub(" ", asked)
    terms = _terms(subject)
    positions = dict.fromkeys(ranked)
    places = {name: at for at, name in enumerate(positions)}

    def fit(key: str) -> tuple[int, int]:
        labels = records[key].asks
        named = sum(label.casefold() in subject for label in (*labels.en, *labels.zh))
        words = sum(any(term.startswith(word) for term in terms) for word in _terms(key))
        return -(named + words), places.get(key, len(places))

    return tuple(sorted(candidates, key=fit))


def named_library(key: str, question: str) -> str | None:
    """The library API explicitly named in the question, if the record declares it."""
    names = set(_OBJECTS.findall(question.casefold()))
    return next((name for name in methods()[key].library if name.casefold() in names), None)


def references(key: str, question: str) -> tuple[dict[str, str], ...]:
    """Form a source citation with verbatim passages in order of relevance."""
    method = methods()[key]
    explicit = named_library(key, question)
    if method.guide and explicit is None:
        source, page = method.guide, _bundle()["guides"][key]
        body: str = page["text"]
        citation = {
            "kind": "guide",
            "name": source.section,
            "address": source.address,
            "revision": source.revision,
            "version": page["version"],
        }
    elif name := explicit or next(iter(method.library), None):
        citation = {"kind": "installed_api", "name": name, "address": library_page(name)}
        if not (installed := _installed_doc(name, _bundle()["api_sources"].get(name, {}))):
            return (citation,)
        release, body = installed
        citation["version"] = release
    else:
        return ({"kind": "none"},)
    pieces = _passages(body, question, method.asks.en)
    shorter = [part for part in pieces if len(part) <= _COMPACT_EXCERPT_LENGTH]
    choices = dict.fromkeys((*pieces[:3], *shorter[:2]))
    return (*({**citation, "excerpt": part} for part in choices), citation)
