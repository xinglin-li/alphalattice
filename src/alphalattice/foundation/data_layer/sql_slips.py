"""What to change in a statement the SQL parser cannot read (sql_read.py): the place it stopped at,
from the parser's own position, and the usual cause there. The engine's sentence is never given."""

from __future__ import annotations

import re
from collections.abc import Collection
from difflib import get_close_matches
from typing import Final

_OF_A_QUERY: Final = (
    "select from where group order by having limit offset join on using as with union except"
    " intersect distinct and or not in is like ilike between case when then else end over"
)
_CLAUSES: Final = frozenset(_OF_A_QUERY.split())
_LEADS: Final = ("select", "from", "where", "having", "join", "on", "and", "or", "by", "limit")
"""The words of a sentence of SQL, and those of them that must have something after."""
_ENDS_A_NAME: Final = ("order", "group", "end", "case", "when", "then", "else", "over", "offset")
"""Those a person also takes for a name, so one left before the stop was most likely meant so."""
_PARTS: Final = frozenset({"select", "from", "where", "on", "having", "by"})
_TESTS: Final = frozenset({"where", "on", "having"})
"""The parts of a statement, and those that hold conditions rather than a list."""
_TOKEN: Final = re.compile(r"'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"|\w+|\S")
_BARE_DATE: Final = re.compile(r"\d{4}-\d{1,2}-\d{1,2}")


def unread(statement: str, position: int, columns: Collection[str], words: Collection[str]) -> str:
    """Where in `statement` the parser stopped, `position` bytes in, and why it usually does there;
    `columns` are the names that stand in the register and `words` the language's own."""
    start = len(statement.encode()[:position].decode(errors="ignore"))
    before, rest = statement[:start], statement[start:]
    line = before.count("\n") + 1
    found = _TOKEN.match(rest)
    at = found[0] if found else ""
    if at in {"'", '"'}:
        opened = rest.split("\n")[0][:20]
        return f"line {line}: the quote opened at {opened} is never closed"
    where = f"line {line}, at {at}" if at else f"line {line}, at its end"
    cause = _cause(_TOKEN.findall(before), at, rest[len(at) :].strip(), columns, words)
    return f"{where}: {cause}" if cause else f"{where}: it does not read from there"


def bare_date(statement: str) -> str:
    """The first date `statement` writes without its quotes, or nothing."""
    bare = " ".join(one if one[0] not in "'\"" else "?" for one in _TOKEN.findall(statement))
    found = _BARE_DATE.search(bare.replace(" - ", "-"))
    return found[0] if found else ""


def _cause(
    before: list[str], at: str, after: str, columns: Collection[str], words: Collection[str]
) -> str:
    """The usual cause of a stop at `at`, by the words that stand around it."""
    word, last = at.lower(), before[-1].lower() if before else ""
    for one, said in ((last, before[-1] if before else ""), (word, at)):
        near = get_close_matches(one, _CLAUSES, n=1, cutoff=0.75)
        if one.isidentifier() and near and one not in words and one not in columns:
            return f"{said} reads like {near[0].upper()}"
    if last in {"group", "order"} and word != "by" and word not in _CLAUSES:
        return f"{last.upper()} wants BY after it"
    if (not at or not after) and (word in _LEADS or (not at and last in _LEADS)):
        return "the statement ends before it is finished"
    still_open = before.count("(") - before.count(")")
    if at == ")" and not still_open:
        return "it closes a bracket that was never opened"
    if word in _CLAUSES and still_open > 0:
        return "a bracket opened before it is not closed"
    if word in _CLAUSES and last in _ENDS_A_NAME:
        return _named(before[-1])
    if last in {",", "select"} and word in words and word not in _CLAUSES:
        return f"{at} is a word of the language; a column of that name stands in double quotes"
    ends = last not in _CLAUSES and (last[-1:].isalnum() or last[-1:] in {"_", ")", "'", '"'})
    if not ends or not (word.isidentifier() or at[:1] in {"'", '"'}) or word in _CLAUSES:
        return ""
    if next((one for one in map(str.lower, reversed(before)) if one in _PARTS), "") in _TESTS:
        return "AND or OR is missing before it"
    if word in columns:
        return f"a comma is missing before it; if it is a name for what stands before it, {_as(at)}"
    if word in words:
        return _named(at)
    return "a comma or an operator is missing before it"


def _named(word: str) -> str:
    return f"{word} is a word of the language; to use it as a name, {_as(word)}"


def _as(word: str) -> str:
    return f'write AS {word}, or "{word}" in double quotes'


__all__ = ["bare_date", "unread"]
