"""The versions of a strategy's file that differ in a few lines of its top.

`written` makes each one as a file of its own, which a person can read: the lines it was asked to
vary have their new values, its name says them, and its top names the bytes it was copied from.
One written from a rule over a kept table is written from the rule again, so its first words say
what it holds. `apart` says of files named one by one which lines of their tops set them apart,
and `changed` what a file changed from the one it was copied from.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import asdict, replace
from io import StringIO
from itertools import product
from typing import Any, Final, NamedTuple

from alphalattice.control.task_control import strategy_rule
from alphalattice.control.task_control.authored_file import identity
from alphalattice.control.task_control.file_list import Form, read_list
from alphalattice.control.task_control.strategy_authoring import copied, said
from alphalattice.control.task_control.strategy_file import StrategyFile
from alphalattice.control.task_control.strategy_guard import StrategyRefused

LINE_UNKNOWN: Final = "strategy_set.line_unknown"
VALUE_INVALID: Final = "strategy_set.value_invalid"
_LONGEST_NAME: Final = 80
_LONGEST_FILE: Final = 64
_LONGEST_CHANGE: Final = 150
LIST_LINE: Final = "universe"
"""The line that names the list a file runs on."""
_OWN: Final = frozenset({"name", "came_from"})
"""What a file's top says of the file itself, which no two share."""
type Plain = str | int | float | bool


class Written(NamedTuple):
    """One version, as its file would stand."""

    name: str
    """Its file's name, without `.py`."""
    source: bytes
    """Its bytes; where it is `refused`, only what was asked, which tells it apart."""
    varies: Mapping[str, str]
    """Each line that varies, with its value here."""
    change: str | None
    """What it changed from the file it was copied from; None for that file itself."""
    refused: str | None = None
    """Why no file can hold these values: a rule that may not say them. The others are written."""


def asked(vary: Sequence[str]) -> dict[str, tuple[str, ...]]:
    """What varies, by its line, as a request says it: `names=10,20,30`.

    Raises:
        StrategyRefused: `strategy_set.value_invalid`, for what is not in that form or said twice.
    """
    lines: dict[str, tuple[str, ...]] = {}
    for one in vary:
        line, equals, given = one.partition("=")
        values = tuple(value.strip() for value in given.split(","))
        if not equals or not all(values):
            raise StrategyRefused(VALUE_INVALID, f"`{one}` is not a line and its values")
        if line.strip() in lines:
            raise StrategyRefused(VALUE_INVALID, f"`{line.strip()}` is given twice")
        lines[line.strip()] = values
    return lines


def choices(base: StrategyFile, vary: Mapping[str, Sequence[str]]) -> dict[str, tuple[Plain, ...]]:
    """The values each line is to have, each once: how many versions they make is known before one
    of them is written.

    Raises:
        StrategyRefused: `strategy_set.line_unknown` or `strategy_set.value_invalid`, naming the
            line, with those the file has.
    """
    lines = lines_of(base)
    if unknown := [line for line in vary if line not in lines]:
        has = ", ".join(f"`{line}`" for line in lines)
        words = f"its top has no line `{unknown[0]}` with one plain value; it has {has}"
        raise StrategyRefused(LINE_UNKNOWN, words)

    def held(line: str, given: str) -> Plain:
        value = _list_named(given) if line == LIST_LINE else _value(line, given)
        return lines[line] if value == lines[line] else value

    return {
        line: tuple({repr(one): one for one in (held(line, x) for x in given)}.values())
        for line, given in vary.items()
    }


def written(base: StrategyFile, stem: str, choices: Mapping[str, Sequence[Plain]]) -> list[Written]:
    """Every combination of the `choices` of values, the last line varying fastest. One whose
    values are the file's own is that file, and one a rule may not say is `refused` by itself.

    Raises:
        StrategyRefused: `strategy_set.value_invalid`: the rule may say none of them.
    """
    lines = lines_of(base)
    found = []
    for values in product(*choices.values()):
        asked = dict(zip(choices, values, strict=True))
        now = {line: value for line, value in asked.items() if value != lines[line]}
        # In the order the file has its lines, so a version is one file however it is asked for.
        varies = {line: str(asked[line]) for line in lines if line in asked}
        if not now:
            found.append(Written(stem, base.source, varies, None))
            continue
        name = _file_name(stem, {line: asked[line] for line in varies}, lines)
        change, refused = _in_words({**lines, **asked}, lines), None
        try:
            source = _with(base, stem, name, now, varies).encode()
        except StrategyRefused as error:
            source, refused = repr((base.hash, sorted(asked.items()))).encode(), error.detail
        found.append(Written(name, source, varies, change, refused))
    none = [one.refused for one in found if one.refused is not None]
    if len(none) == len(found):
        raise StrategyRefused(VALUE_INVALID, none[0])
    return found


def lines_of(file: StrategyFile) -> dict[str, Plain]:
    """The lines of a file's top that hold one plain value, a number, a word or a yes, by name; of
    one written from a rule, what the rule says."""
    if (rule := strategy_rule.rule_of(file)) is not None:
        told = {name: value for name, value in asdict(rule).items() if name != "table"}
        return told | {LIST_LINE: file.universe}
    held = {name: _plain(line.value) for name, line in said(file.source).items()}
    return {name: one for name, one in held.items() if one is not None and name not in _OWN}


def _plain(value: ast.expr | None) -> Plain | None:
    """The number, word or yes a line holds as it stands; None for any other and for one that is
    worked out."""
    try:
        held = None if value is None else ast.literal_eval(value)
    except (ValueError, TypeError):
        return None
    return held if isinstance(held, str | int | float) else None


def apart(files: Collection[StrategyFile]) -> list[dict[str, str]]:
    """The lines whose values set these files apart, for each in order; nothing for files that
    differ in their code alone."""
    held = [lines_of(file) for file in files]
    names = dict.fromkeys(name for lines in held for name in lines)
    differ = [name for name in names if len({repr(lines.get(name)) for lines in held}) > 1]
    return [{name: str(lines[name]) for name in differ if name in lines} for lines in held]


def changed(before: StrategyFile, after: StrategyFile) -> str | None:
    """What the lines of `after` changed from those of `before`; None where only its code did."""
    return _in_words(lines_of(after), lines_of(before))


def _in_words(now: Mapping[str, Plain], was: Mapping[str, Plain]) -> str | None:
    words = "; ".join(
        f"{name}: {was[name]} \N{RIGHTWARDS ARROW} {value}"
        for name, value in now.items()
        if name in was and value != was[name]
    )
    return _cut(words, _LONGEST_CHANGE) or None


def _value(line: str, given: str) -> Plain:
    """A value as it was given on a command line: a number or a yes where it reads as one, else
    the word it is."""
    try:
        value = ast.literal_eval(given)
    except (ValueError, SyntaxError, MemoryError, RecursionError):
        value = given
    if not isinstance(value, str | int | float) or value == "" or not str(value).isprintable():
        raise StrategyRefused(VALUE_INVALID, f"`{line}` is given {given!r}, no number or word")
    return value


def _list_named(given: str) -> str:
    """A list in its one spelling; one of no form is its version's own refusal."""
    if given.partition(":")[0].strip() == Form.NAMES:
        words = "names written by hand have commas: write each such list in a file of its own"
        raise StrategyRefused(VALUE_INVALID, f"`{LIST_LINE}` is one plain value, and {words}")
    try:
        of = read_list(given)
    except ValueError:
        return given
    return given if of is None else of.line


def _with(
    base: StrategyFile, stem: str, name: str, now: Mapping[str, Plain], varies: Mapping[str, str]
) -> str:
    """The base's text under a new name, with the lines in `now` changed."""
    rule, calls = strategy_rule.rule_of(base), base.name
    lines: dict[str, Plain] = dict(now)
    if rule is not None:
        try:
            # The rule's own check judges each; its list is a line of the file beside it.
            asked: dict[str, Any] = {line: one for line, one in now.items() if line != LIST_LINE}
            rule = replace(rule, **asked)
        except (TypeError, ValueError) as error:
            given = ", ".join(f"{line} {value}" for line, value in varies.items())
            words = f"no rule holds {given}: `keep` is at least `names`, and a share at most 1"
            raise StrategyRefused(VALUE_INVALID, words) from error
        text = strategy_rule.text(rule, file=stem, within=base.rows_within or 0)
        lines = {LIST_LINE: now.get(LIST_LINE, base.universe)}
        base = replace(base, source=text.encode())
        calls = str(ast.literal_eval(said(base.source)["name"].value or ast.Constant("")))
    tail = _cut(", ".join(f"{line} {value}" for line, value in varies.items()), 60)
    lines["name"] = f"{_cut(calls, _LONGEST_NAME - len(tail) - 2)}, {tail}"
    text = copied(base, stem, name)
    for value, line in sorted(
        ((node.value, lines[line]) for line, node in said(text.encode()).items() if line in lines),
        key=lambda one: -one[0].lineno if one[0] else 0,
    ):
        assert value is not None  # only a line that holds a value is changed
        text = _put(text, value, strategy_rule.literal(line))
    return text


def _put(text: str, value: ast.expr, new: str) -> str:
    """`text` with the value at `value`'s place written as `new`."""
    assert value.end_lineno is not None and value.end_col_offset is not None
    lines = StringIO(text).readlines()
    first, last = value.lineno - 1, value.end_lineno - 1
    before = lines[first].encode()[: value.col_offset].decode()
    after = lines[last].encode()[value.end_col_offset :].decode()
    lines[first : last + 1] = [f"{before}{new}{after}"]
    return "".join(lines)


def _file_name(stem: str, values: Mapping[str, Plain], lines: Collection[str]) -> str:
    """The base's name with what this version varies, where that reads back one way only: a line is
    one word of letters and no other of the file's `lines` in small letters, and each value is said
    whole. Else, and where it is too long for a file's name, it has a mark of its own values."""
    told = "-".join(
        re.sub(r"[^a-z0-9]+", "-", f"{k}-{v}".lower()).strip("-") for k, v in values.items()
    )
    name = f"{stem}-{told}"
    small = [line.lower() for line in lines]
    one_way = all(
        re.fullmatch(r"[A-Za-z]+", line) and small.count(line.lower()) == 1 and _said_whole(value)
        for line, value in values.items()
    )
    if len(name) <= _LONGEST_FILE and one_way:
        return name
    mark = identity(repr(sorted(values.items())).encode()).rpartition(":")[2][:8]
    return f"{name[: _LONGEST_FILE - 9].rstrip('-_')}-{mark}"


def _said_whole(value: Plain) -> bool:
    """Whether a file's name says this value and no other, and where it ends: a yes, a number with
    no sign, or one word in small letters that reads as neither."""
    if isinstance(value, bool):
        return True
    if isinstance(value, str):
        word = re.fullmatch(r"[a-z][a-z0-9]*", value)
        return word is not None and value not in {"true", "false"}
    return re.fullmatch(r"[0-9]+(\.[0-9]+)?", repr(value)) is not None


def _cut(words: str, longest: int) -> str:
    return (
        words
        if len(words) <= longest
        else f"{words[: longest - 1].rstrip()}\N{HORIZONTAL ELLIPSIS}"
    )


__all__ = [
    "LINE_UNKNOWN",
    "LIST_LINE",
    "VALUE_INVALID",
    "Written",
    "apart",
    "asked",
    "changed",
    "choices",
    "lines_of",
    "written",
]
