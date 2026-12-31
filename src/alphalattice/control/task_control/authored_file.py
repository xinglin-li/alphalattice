"""A file an agent writes, and the one mould every kind of it shares.

A strategy and a model are one Python file each (`Kind`). It says plain values at its top and
answers one question about one day. The values are read from the file's text, which this module
never runs; only the file's own guarded child does (`strategy_child`). A file that learns has
`fit(day)` too, says `fit_every` at its top, and asks once for its past days in `fit`, with its
numbers written out: what a fit needs is known before the file has run.

The bytes a check passed are kept under their hash (`keep`), and those bytes are what runs
(`kept`): a later edit is another file. What a refusal tells the author to change is said here for
every kind (`refusal_words`).

What a kind's top needs and what its answer may be stands in its own module: `strategy_file`,
`model_file`.
"""

from __future__ import annotations

import ast
import re
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, NamedTuple, TypeGuard
from uuid import uuid4

from alphalattice.control.task_control.file_list import LEAST_NAMES, read_list
from alphalattice.control.task_control.plugin_child import NEXT
from alphalattice.control.task_control.strategy_child import (
    ENDED,
    NO_ROOM,
    SLOW,
    UNANSWERED,
    UNHELD,
)
from alphalattice.control.task_control.strategy_guard import (
    FAILED,
    FIT,
    IMPORT,
    MEMORY,
    NETWORK,
    PROCESS,
    READ,
    RUNTIME,
    WRITE,
    StrategyRefused,
)
from alphalattice.control.task_control.strategy_learning import (
    LEAST_EVERY,
    LEAST_SESSIONS,
    MOST_AHEAD,
    MOST_EVERY,
    MOST_SESSIONS,
    QUARTER,
    TOO_LARGE,
    Learns,
)
from alphalattice.control.workspace_runtime.verified_facts import verified_bytes
from alphalattice.kernel.files import replace_with_retry
from alphalattice.kernel.identity import BLAKE3_TAG, blake3_digest, blake3_filename

INVALID = "strategy_file.invalid"
NOT_CHECKED = "strategy_file.not_checked"
REMEMBERS = "strategy_check.remembers"
LARGEST_FILE = 1 << 18
"""The most bytes a file may have."""
_LIST = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_COMMON = {"name": '"Hold the list"', "universe": '"us-current-index-research"'}
"""What every file says at its top, each with an example a refusal can show."""
_LEARNS = {"fit_every": f'"{QUARTER}"', "sessions": "1260", "ahead": "21"}
"""What a file that learns says besides, each with an example."""
_CHANGE = {
    INVALID: "correct the file; `{noun} new` writes one that is right as it stands",
    NOT_CHECKED: "run `{noun} check` on its file",
    REMEMBERS: "work each answer out from its own day: keep nothing in a global or a cache, seed "
    "every random draw, and take no order from a set",
    READ: "a {noun} may open nothing but its own scratch folder: take the value from `day`",
    IMPORT: f"import only Python's own modules, {', '.join(RUNTIME)}: a {{noun}} has no library "
    "that opens files or databases by itself",
    FAILED: "correct the line; `day` holds pandas tables, and a value in them can be missing",
    MEMORY: "use less: a {noun}'s process has 2 GB for everything it holds",
    SLOW: "do less work for each day: a Python loop over names or rows, and a fit made in "
    "{asks}(day), are what takes long; use whole columns of `day`, and learn in fit. One answer "
    "has 10 seconds, one fit five minutes, and all the days together 30 minutes",
    FIT: "return from fit what {asks}(day) needs as day.model, at most 16 MB: numbers, a "
    "table, or a fitted model of scikit-learn or statsmodels",
    TOO_LARGE: "learn from fewer sessions: a fit's past days must fit in its 2 GB of memory",
    UNANSWERED: "answer by returning from {asks}(day), and never end "
    "the process or write to its streams",
    ENDED: "judge the same file again: it goes on from the saved answers. Where it ends again, "
    "see whether the file ends its own process there, or a virus scanner or a lack of memory does",
    NO_ROOM: "wait for other work to finish, then ask again",
    UNHELD: "run it where systemd manages your user's processes, or on Windows or macOS: this "
    "Linux cannot stop a {noun} that takes too much memory",
    NETWORK: "take the network call out: a {noun} has only `day`",
    PROCESS: "do the work in {asks}(day) itself",
    WRITE: "write only to a plain relative path, which is the {noun}'s own scratch folder",
}
"""What to change for each refusal, beside what is wrong, which the refusal says."""
_MET = {
    READ: "it opened {}",
    IMPORT: "it imported {}, which its process does not have",
    NETWORK: "it reached for the network ({})",
    PROCESS: "it started a process ({})",
    WRITE: "it wrote outside its scratch folder ({})",
}
"""How a refusal reads whose detail is only the thing it met."""


@dataclass(frozen=True, slots=True)
class AuthoredFile(ABC):
    """What any file says of itself, with the exact bytes that say it."""

    name: str
    """What a person reads."""
    universe: str
    """The list whose names it answers for."""
    source: bytes
    hash: str
    """The file's bytes as one identity: any change makes another file."""
    learns: Learns | None
    """How it learns; None for a file without `fit`."""

    @property
    @abstractmethod
    def kind(self) -> Kind[Any]:
        """What it is."""


@dataclass(frozen=True, slots=True)
class Kind[F: AuthoredFile]:
    """One kind of file: what it is called, where it stands, what it says and what it answers."""

    noun: str
    """Its command's noun: `strategy new`, `model new`."""
    folder: str
    """The workspace folder that holds its files."""
    asks: str
    """The function that answers for a day."""
    says: Mapping[str, str]
    """What its top says beside its name and its list, each with an example."""
    change: Mapping[str, str]
    """What to change for the refusals that are its own."""
    read: Callable[[bytes], F]
    """Reads what a file says of itself, without running it."""
    may_say: Mapping[str, str | None] = MappingProxyType({})
    """What its top may say besides. One that names what `day` then has is read only of a file
    that asks `day` for it, so a name of a file's own keeps its meaning."""
    fewest: int = LEAST_NAMES
    """The fewest names a list by hand has: a kind that is judged by how it ranks them needs
    `LEAST_NAMES`."""

    @property
    def absent(self) -> str:
        """The refusal of a file that is not there."""
        return f"{self.noun}_check.file_absent"

    @property
    def checked(self) -> str:
        """The folder where the bytes that passed a check are kept, each file under its hash."""
        return f"{self.folder}/.checked"

    def shown(self, name: str) -> str:
        """Where the file of a name stands in its workspace."""
        return f"{self.folder}/{file_name(name)}.py"

    @property
    def learn(self) -> str:
        """How its `fit` asks for past days; `ahead` is said there unless its top says it."""
        ahead = "" if "ahead" in self.says else ", ahead=21"
        return f"`x, y = day.learn(sessions=1260{ahead})`"


class Top(NamedTuple):
    """A file's text as it was read: the values at its top, and its `fit`."""

    name: str
    universe: str
    said: Mapping[str, object]
    fit: ast.FunctionDef | None
    uses_folds: bool


def file_name(value: str) -> str:
    """The name a Python file is looked up by. A tagged file identity is exact."""
    return value if value.startswith(BLAKE3_TAG) else value.removesuffix(".py")


def refusal_words(refused: StrategyRefused, file: str, kind: Kind[Any]) -> dict[str, str]:
    """A file's refusal for a person or an agent: its code, what is wrong and where, and what to
    change."""
    where = file if refused.line is None else f"{file} line {refused.line}"
    if refused.day is not None:
        where += f", asked for {refused.day.isoformat()}"
    absent = f"write it with `{kind.noun} new`, or give the name of a file in {kind.folder}/"
    change = {kind.absent: absent, **_CHANGE, **kind.change}.get(refused.code)
    return {
        "code": refused.code,
        "what": f"{where}: {_MET.get(refused.code, '{}').format(refused.detail)}",
        "change": change.format(noun=kind.noun, asks=kind.asks) if change else NEXT[refused.code],
    }


def read_top(source: bytes, kind: Kind[Any]) -> Top:
    """Read the values a file of a kind says at its top, without running it.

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
    needed = {**_COMMON, **kind.says}
    asked_of = {None, *(node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute))}
    may_say = {name for name, asks in kind.may_say.items() if asks in asked_of}
    said: dict[str, object] = {}
    for node in tree.body:
        for target, value in _assigned(node):
            if target in needed or target == "fit_every" or target in may_say:
                if target in said:
                    raise StrategyRefused(INVALID, f"`{target}` is set twice", node.lineno)
                said[target] = _plain(target, value, node.lineno, needed)
    functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
    if missing := [f"`{name} = {shown}`" for name, shown in needed.items() if name not in said]:
        raise StrategyRefused(INVALID, f"its top does not say {' or '.join(missing)}")
    if kind.asks not in functions:
        raise StrategyRefused(INVALID, f"it has no `def {kind.asks}(day):`")
    for asked in (functions[name] for name in (kind.asks, "fit") if name in functions):
        if len(asked.args.posonlyargs) + len(asked.args.args) != 1 or asked.args.kwonlyargs:
            words = f"{asked.name} takes one argument, day"
            raise StrategyRefused(INVALID, words, asked.lineno)
    name, universe = said["name"], said["universe"]
    if not isinstance(name, str) or not name.strip() or len(name) > 80 or not name.isprintable():
        raise wrong("name", "a line of at most 80 characters", _COMMON["name"])
    if isinstance(universe, str) and ":" in universe:
        try:
            named = read_list(universe, least=kind.fewest)
        except ValueError as error:
            raise StrategyRefused(INVALID, f"`universe` {error}") from error
        assert named is not None  # it has a colon
        universe = named.line
    elif not isinstance(universe, str) or not _LIST.fullmatch(universe):
        raise wrong("universe", "a list's name", _COMMON["universe"])
    return Top(name, universe, said, functions.get("fit"), "folds" in asked_of)


def read_learns(top: Top, kind: Kind[Any]) -> Learns | None:
    """How a file learns: from its `fit_every`, and the one place its `fit` asks for past days.

    Raises:
        StrategyRefused: `strategy_file.invalid`, as `read_top`.
    """
    fit, said = top.fit, top.said
    if fit is None:
        if "fit_every" in said:
            raise StrategyRefused(INVALID, "`fit_every` is set, and it has no `def fit(day):`")
        return None
    if "fit_every" not in said:
        words = f"it has fit and does not say how often: `fit_every = {_LEARNS['fit_every']}`"
        raise StrategyRefused(INVALID, words, fit.lineno)
    every = said["fit_every"]
    if every != QUARTER and not whole(every, LEAST_EVERY, MOST_EVERY):
        what = f'"{QUARTER}" or a whole number of sessions from {LEAST_EVERY} to {MOST_EVERY}'
        raise wrong("fit_every", what, _LEARNS["fit_every"])
    asks = [
        node
        for node in ast.walk(fit)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "learn"
    ]
    if len(asks) != 1:
        raise StrategyRefused(
            INVALID, f"fit asks once for its past days, as in {kind.learn}", fit.lineno
        )
    line = asks[0].lineno
    given = {
        str(one.arg): _plain(str(one.arg), one.value, line, _LEARNS) for one in asks[0].keywords
    }
    top_says = "ahead" in kind.says
    sessions, ahead = given.get("sessions"), said["ahead"] if top_says else given.get("ahead")
    if (
        asks[0].args
        or len(given) != len(asks[0].keywords)
        or given.keys() != ({"sessions"} if top_says else {"sessions", "ahead"})
        or not whole(sessions, LEAST_SESSIONS, MOST_SESSIONS)
        or not whole(ahead, 1, MOST_AHEAD)
    ):
        what = f"learn takes `sessions` from {LEAST_SESSIONS} to {MOST_SESSIONS}"
        what += " alone" if top_says else f" and `ahead` from 1 to {MOST_AHEAD}"
        raise StrategyRefused(INVALID, f"{what}, as in {kind.learn}", line)
    assert isinstance(every, str | int) and isinstance(sessions, int) and isinstance(ahead, int)
    return Learns(every, sessions, ahead, uses_folds=top.uses_folds)


def whole(value: object, least: int, most: int) -> TypeGuard[int]:
    """Whether a value is a whole number from `least` to `most`; True and False are none."""
    return type(value) is int and least <= value <= most


def wrong(name: str, what: str, shown: str) -> StrategyRefused:
    """The refusal of a value at a file's top that is not what it must be."""
    return StrategyRefused(INVALID, f"`{name}` is {what}, as in `{name} = {shown}`")


def keep(folder: Path, file: AuthoredFile) -> Path:
    """Keep the bytes a check passed in `folder`, under their hash: written whole or not at
    all."""
    return _written(_kept_path(folder, file.hash), file.source)


def keep_named(folder: Path, source: bytes) -> None:
    """Keep in `folder` the bytes a request named, whatever a check will say of them (`kept`)."""
    _written(_kept_path(folder, identity(source)), source)


def _written(path: Path, body: bytes) -> Path:
    if not path.is_file() or path.read_bytes() != body:
        path.parent.mkdir(parents=True, exist_ok=True)
        staged = path.with_name(f"{uuid4()}.partial")
        try:
            staged.write_bytes(body)
            replace_with_retry(staged, path)
        finally:
            staged.unlink(missing_ok=True)
    return path


def keep_beside(folder: Path, file: AuthoredFile, body: bytes) -> None:
    """Keep what the last check of a file bound beside the bytes it passed."""
    _written(_kept_path(folder, file.hash).with_suffix(".bound.json"), body)


def kept_beside(folder: Path, file: AuthoredFile) -> bytes | None:
    """What the last check of these bytes bound; None where it bound nothing."""
    path = _kept_path(folder, file.hash).with_suffix(".bound.json")
    return path.read_bytes() if path.is_file() else None


def kept[F: AuthoredFile](folder: Path, file_hash: str, kind: Kind[F]) -> F:
    """The file whose checked bytes `folder` keeps under this hash.

    Raises:
        StrategyRefused: `strategy_file.not_checked` when no check kept these bytes, or the kept
            copy is no longer theirs.
    """
    try:
        source, found = verified_bytes(_kept_path(folder, file_hash))
    except (OSError, ValueError):
        found = ""
    if found != file_hash:
        raise StrategyRefused(NOT_CHECKED, f"no check kept a {kind.noun} of this hash")
    return kind.read(source)


def identity(source: bytes) -> str:
    """A file's bytes as one identity."""
    digest: str = blake3_digest(source)
    return digest


def _kept_path(folder: Path, file_hash: str) -> Path:
    return folder / f"{blake3_filename(file_hash)}.py"


def _assigned(node: ast.stmt) -> list[tuple[str, ast.expr | None]]:
    """The names a top-level statement sets, with the one value it sets them to."""
    if isinstance(node, ast.Assign):
        return [(t.id, node.value) for t in node.targets if isinstance(t, ast.Name)]
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
        return [(node.target.id, node.value)]
    return []


def _plain(name: str, value: ast.expr | None, line: int, examples: Mapping[str, str]) -> object:
    """A value written out in the file, as a file that is only read can give it."""
    try:
        return ast.literal_eval(value) if value is not None else None
    except (ValueError, TypeError, MemoryError, RecursionError) as error:
        shown = {**_LEARNS, **examples}.get(name, "1")
        what = f"`{name}` is worked out: write its value, as in `{name} = {shown}`"
        raise StrategyRefused(INVALID, what, line) from error


__all__ = [
    "INVALID",
    "NOT_CHECKED",
    "REMEMBERS",
    "AuthoredFile",
    "Kind",
    "Top",
    "identity",
    "keep",
    "keep_beside",
    "kept",
    "kept_beside",
    "read_learns",
    "read_top",
    "refusal_words",
    "whole",
    "wrong",
]
