"""A strategy's file and its answers: what a file says of itself, the copy that was checked, and
what an answer may be.

A strategy is one Python file: `positions(day)`, and at its top `name`, `universe`, `parts` and
`largest_name` as plain values. They are read from the file's text, which this module never runs;
only a strategy's own guarded child does (`strategy_child`).

The bytes a check passed are kept under their hash (`keep`), and those bytes are what runs
(`kept`): a later edit of the file is another strategy.

An answer is a share of the part for each name (`checked_shares`): a finite number, not below
zero, for names on the list that day, together at most the whole part. What it does not hand out
stays cash. No name may be more of the whole book than the file's own limit, all its parts
together: what is above it is cut and spread over the part's other names, and what fits nowhere
stays cash too (`within_limit`). Judging a strategy and running it both ask here.
"""

from __future__ import annotations

import ast
import math
import re
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from alphalattice.control.task_control.plugin_child import NEXT
from alphalattice.control.task_control.strategy_child import NO_ROOM, SLOW, UNANSWERED, UNHELD
from alphalattice.control.task_control.strategy_guard import (
    ANSWER,
    FAILED,
    IMPORT,
    MEMORY,
    NETWORK,
    PROCESS,
    READ,
    RUNTIME,
    WRITE,
    StrategyRefused,
)
from alphalattice.control.workspace_runtime.verified_facts import verified_bytes
from alphalattice.kernel.files import replace_with_retry
from alphalattice.kernel.identity import blake3_digest, blake3_filename

INVALID = "strategy_file.invalid"
NOT_CHECKED = "strategy_file.not_checked"
ABSENT = "strategy_check.file_absent"
REMEMBERS = "strategy_check.remembers"
NO_SCORES = "strategy_judge.no_past_scores"
LARGEST_FILE = 1 << 18
"""The most bytes a strategy's file may have."""
_LIST = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_NEEDED = {
    "name": '"Hold the list"',
    "universe": '"us-current-index-research"',
    "parts": "1",
    "largest_name": "0.05",
}
"""What a file says at its top, each with an example a refusal can show."""
_NO_FIT = "a strategy does not learn yet: remove fit and fit_every, and use the day alone"
_WHOLE = 1e-9
"""How far past the whole a sum of shares may be by rounding alone."""


# What to change for each refusal of a strategy, beside what is wrong, which the refusal says.
_CHANGE = {
    INVALID: "correct the file; `strategy new` writes one that is right as it stands",
    NOT_CHECKED: "run `strategy check` on its file",
    ABSENT: "write it with `strategy new`, or give the name of a file in strategies/",
    REMEMBERS: "work each answer out from its own day: keep nothing in a global or a cache, seed "
    "every random draw, and take no order from a set",
    NO_SCORES: "work from `day.factors`, `day.ranks` and `day.returns`, which every past day has",
    READ: "a strategy may open nothing but its own scratch folder: take the value from `day`",
    IMPORT: f"import only Python's own modules, {', '.join(RUNTIME)}: a strategy has no library "
    "that opens files or databases by itself",
    FAILED: "correct the line; `day` holds pandas tables, and a value in them can be missing",
    ANSWER: "answer with a share for each name you hold, none below zero and at most 1 together: "
    "a dict or a pandas Series",
    MEMORY: "use less: a strategy's process has 2 GB for everything it holds",
    SLOW: "do less work for each day; one answer has 10 seconds",
    UNANSWERED: "answer by returning from positions(day), and never end "
    "the process or write to its streams",
    NO_ROOM: "wait for other work to finish, then ask again",
    UNHELD: "run it where systemd manages your user's processes, or on Windows or macOS: this "
    "Linux cannot stop a strategy that takes too much memory",
    NETWORK: "take the network call out: a strategy has only `day`",
    PROCESS: "do the work in positions(day) itself",
    WRITE: "write only to a plain relative path, which is the strategy's own scratch folder",
}
_MET = {
    READ: "it opened {}",
    IMPORT: "it imported {}, which a strategy's process does not have",
    NETWORK: "it reached for the network ({})",
    PROCESS: "it started a process ({})",
    WRITE: "it wrote outside its scratch folder ({})",
}
"""How a refusal reads whose detail is only the thing it met."""


def refusal_words(refused: StrategyRefused, file: str) -> dict[str, str]:
    """A strategy's refusal for a person or an agent: its code, what is wrong and where, and what
    to change."""
    where = file if refused.line is None else f"{file} line {refused.line}"
    if refused.day is not None:
        where += f", asked for {refused.day.isoformat()}"
    return {
        "code": refused.code,
        "what": f"{where}: {_MET.get(refused.code, '{}').format(refused.detail)}",
        "change": _CHANGE.get(refused.code) or NEXT[refused.code],
    }


@dataclass(frozen=True, slots=True)
class StrategyFile:
    """What a strategy's file says of itself, with the exact bytes that say it."""

    name: str
    """What a person reads."""
    universe: str
    """The list whose names it may hold."""
    parts: int
    """The money is in this many equal parts, and one is due each session."""
    largest_name: float
    """The most one name may be of the whole book."""
    source: bytes
    hash: str
    """The file's bytes as one identity: any change makes another strategy."""


@dataclass(frozen=True, slots=True)
class PartShares:
    """A part's shares once the limit on one name holds."""

    shares: Mapping[str, float]
    """What the part holds, each name above zero."""
    cut: Mapping[str, float]
    """Each name the limit held down, with the share that was asked for it: one asked for less may
    have been brought up to it by what others gave up."""

    @property
    def cash(self) -> float:
        """What the part leaves in cash."""
        return max(0.0, 1.0 - math.fsum(self.shares.values()))


def read_strategy(source: bytes) -> StrategyFile:
    """Read what a strategy's file says of itself, without running it.

    Raises:
        StrategyRefused: `strategy_file.invalid`, with what is wrong, what to write, and the line.
    """
    if len(source) > LARGEST_FILE:
        raise StrategyRefused(INVALID, f"the file is larger than {LARGEST_FILE >> 10} KB")
    try:
        tree = ast.parse(source)
    except SyntaxError as error:
        raise StrategyRefused(INVALID, f"it is not Python: {error.msg}", error.lineno) from error
    except (ValueError, RecursionError, MemoryError) as error:
        raise StrategyRefused(INVALID, f"it is not Python: {error}") from error
    said: dict[str, object] = {}
    for node in tree.body:
        for target, value in _assigned(node):
            if target == "fit_every":
                raise StrategyRefused(INVALID, _NO_FIT, node.lineno)
            if target in _NEEDED:
                if target in said:
                    raise StrategyRefused(INVALID, f"`{target}` is set twice", node.lineno)
                said[target] = _plain(target, value, node.lineno)
    functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
    if missing := [f"`{name} = {shown}`" for name, shown in _NEEDED.items() if name not in said]:
        raise StrategyRefused(INVALID, f"its top does not say {' or '.join(missing)}")
    if "fit" in functions:
        raise StrategyRefused(INVALID, _NO_FIT, functions["fit"].lineno)
    asked = functions.get("positions")
    if asked is None:
        raise StrategyRefused(INVALID, "it has no `def positions(day):`")
    if len(asked.args.posonlyargs) + len(asked.args.args) != 1 or asked.args.kwonlyargs:
        raise StrategyRefused(INVALID, "positions takes one argument, day", asked.lineno)
    name, universe, parts, largest = (said[key] for key in _NEEDED)
    if not isinstance(name, str) or not name.strip() or len(name) > 80 or not name.isprintable():
        raise _wrong("name", "a line of at most 80 characters")
    if not isinstance(universe, str) or not _LIST.fullmatch(universe):
        raise _wrong("universe", "a list's name")
    if type(parts) is not int or not 1 <= parts <= 252:
        raise _wrong("parts", "a whole number from 1 to 252")
    if not isinstance(largest, int | float) or not 0 < largest <= 1:
        raise _wrong("largest_name", "a share above 0 and at most 1")
    return StrategyFile(
        name,
        universe,
        parts,
        float(largest),
        source,
        blake3_digest(source),
    )


def require_past_days(strategy: StrategyFile) -> None:
    """Refuse a file that asks a day for a model's scores, which no past day holds.

    Raises:
        StrategyRefused: `strategy_judge.no_past_scores`, with the first line that asks.
    """
    lines = [
        node.lineno
        for node in ast.walk(ast.parse(strategy.source))
        if isinstance(node, ast.Attribute) and node.attr == "scores"
    ]
    if lines:
        raise StrategyRefused(NO_SCORES, "it asks for `scores`, which no past day has", min(lines))


def keep(folder: Path, strategy: StrategyFile) -> Path:
    """Keep the bytes a check passed in `folder`, under their hash: written whole or not at
    all."""
    path = _kept_path(folder, strategy.hash)
    if not path.is_file() or path.read_bytes() != strategy.source:
        path.parent.mkdir(parents=True, exist_ok=True)
        staged = path.with_name(f"{uuid4()}.partial")
        try:
            staged.write_bytes(strategy.source)
            replace_with_retry(staged, path)
        finally:
            staged.unlink(missing_ok=True)
    return path


def kept(folder: Path, strategy_hash: str) -> StrategyFile:
    """The strategy whose checked bytes `folder` keeps under this hash.

    Raises:
        StrategyRefused: `strategy_file.not_checked` when no check kept these bytes, or the kept
            copy is no longer theirs.
    """
    try:
        source, found = verified_bytes(_kept_path(folder, strategy_hash))
    except (OSError, ValueError):
        found = ""
    if found != strategy_hash:
        raise StrategyRefused(NOT_CHECKED, "no check kept a strategy of this hash")
    return read_strategy(source)


def checked_shares(
    answer: Iterable[tuple[object, object]], names: Collection[str], held: Mapping[str, float]
) -> dict[str, float]:
    """An answer's shares, each name above zero, once every one is what an answer may be: a share
    of a name on the day's list, or of one the part holds that has left it, which it may keep or
    sell and not buy.

    Raises:
        StrategyRefused: `task_control.strategy_answer_invalid`, naming the first name or sum
            that is not.
    """
    shares: dict[str, float] = {}
    for name, share in answer:
        if not isinstance(name, str) or (name not in names and name not in held):
            raise StrategyRefused(ANSWER, f"{name} is not on the list that day")
        if name in shares:
            raise StrategyRefused(ANSWER, f"{name} has two shares")
        if not isinstance(share, float):
            raise StrategyRefused(ANSWER, f"{name}'s share is {share}, not a number")
        if not math.isfinite(share):
            raise StrategyRefused(ANSWER, f"{name}'s share is {share}, not a finite number")
        if share < 0:
            raise StrategyRefused(ANSWER, f"{name}'s share is {share:.4g}, below zero")
        if name not in names and share > held[name] + _WHOLE:
            raise StrategyRefused(ANSWER, f"{name} has left the list: keep it or sell it")
        shares[name] = share
    total = math.fsum(shares.values())
    if total > 1 + _WHOLE:
        raise StrategyRefused(ANSWER, f"its shares add up to {total:.4g}, more than 1")
    return {name: share / max(total, 1.0) for name, share in shares.items() if share > 0}


def within_limit(
    shares: Mapping[str, float],
    *,
    largest_name: float,
    part: float,
    elsewhere: Mapping[str, float],
    departed: Collection[str] = (),
    total: float | None = None,
) -> PartShares:
    """Hold a part's checked shares to the limit on one name across the whole book.

    Args:
        shares: The part's shares (`checked_shares`).
        largest_name: The most one name may be of the whole book.
        part: How much of the whole book this part is.
        elsewhere: What the other parts hold of each name, as shares of the whole book.
        departed: The names that have left the list: none may have more than its own share.
        total: How much of the part all of them are to have together; their own sum when omitted.

    Returns:
        The part's shares. A name past its room keeps the room it has, and what it gave up goes
        to the part's other names in proportion to what each was given, until each is full; the
        rest stays cash.
    """
    limit = {n: max(0.0, largest_name - elsewhere.get(n, 0.0)) / part for n in shares}
    room = limit | {n: min(limit[n], shares[n]) for n in departed if n in shares}
    full, held = set[str](), dict(shares)
    if total is None:
        total = math.fsum(shares.values())
    else:
        spread = total / (math.fsum(shares.values()) or 1.0)
        held = {name: share * spread for name, share in shares.items()}
    while past := {name for name, share in held.items() if name not in full and share > room[name]}:
        full |= past  # each pass fills one more name, so it ends
        free = math.fsum(share for name, share in shares.items() if name not in full)
        left = total - math.fsum(room[name] for name in full)
        held = {
            name: room[name] if name in full else share * left / free
            for name, share in shares.items()
        }
    kept_shares = {name: share for name, share in held.items() if share > 0}
    return PartShares(
        kept_shares, {n: shares[n] for n in shares if n in full and room[n] == limit[n]}
    )


def _kept_path(folder: Path, strategy_hash: str) -> Path:
    return folder / f"{blake3_filename(strategy_hash)}.py"


def _assigned(node: ast.stmt) -> list[tuple[str, ast.expr | None]]:
    """The names a top-level statement sets, with the one value it sets them to."""
    if isinstance(node, ast.Assign):
        return [(t.id, node.value) for t in node.targets if isinstance(t, ast.Name)]
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
        return [(node.target.id, node.value)]
    return []


def _plain(name: str, value: ast.expr | None, line: int) -> object:
    """A value written out in the file, as a file that is only read can give it."""
    try:
        return ast.literal_eval(value) if value is not None else None
    except (ValueError, TypeError, MemoryError, RecursionError) as error:
        what = f"`{name}` is worked out: write its value, as in `{name} = {_NEEDED[name]}`"
        raise StrategyRefused(INVALID, what, line) from error


def _wrong(name: str, what: str) -> StrategyRefused:
    return StrategyRefused(INVALID, f"`{name}` is {what}, as in `{name} = {_NEEDED[name]}`")


__all__ = [
    "ABSENT",
    "REMEMBERS",
    "PartShares",
    "StrategyFile",
    "checked_shares",
    "keep",
    "kept",
    "read_strategy",
    "refusal_words",
    "require_past_days",
    "within_limit",
]
