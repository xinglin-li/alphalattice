"""Registered test requirements, the tests that hold them, and ``tests find`` over both.

A requirement is registered before its test: config/registries/requirements.json holds each one's
id, sentence, owner package, layer and seconds. A test names the ids it proves with
``@pytest.mark.proves("<id>")``. Holders and lifecycle are read from the tree, never stored. A
row passing its checks is admitted at once; a journey, a Large test, an overrun or a near-duplicate
carries the test manager's recorded decision. Tests older than the registry are counted per file
in the private legacy count list, which only shrinks.

    python scripts/tests_registry.py find "detached host survives session"
"""

from __future__ import annotations

import ast
import builtins
import copy
import functools
import hashlib
import json
import math
import os
import re
import stat
import tempfile
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from datetime import date
from fnmatch import fnmatchcase
from itertools import product
from pathlib import Path
from typing import Any, NamedTuple

from alphalattice.kernel.files import replace_with_retry
from devtools.testing.sizes import (
    hang_guard,
    load_policy,
    pyramid_step,
    speed_budget,
    validate_policy,
)

REGISTRY = Path("config/registries/requirements.json")
LEGACY_SCHEMA = "alphalattice.tests-unregistered.v1"
LAYOUT_SCHEMA = "alphalattice.test-layout.v1"  # development data; a published tree has none
FACTS_SCHEMA = "alphalattice.agent-eval.host-facts"  # private, never exported: marks a private tree
LAYERS = ("unit", "integration", "contract", "e2e", "native")
SIZES = dict(unit="small", integration="medium", contract="medium", e2e="large", native="large")
REGISTER = (
    "register it first: add its row to config/registries/requirements.json (id "
    "<owner's last segment>.<words>, description, owner, layer, seconds), then mark its test "
    '@pytest.mark.proves("<id>")'
)
_SHOWN = 8
_ID = re.compile(r"[a-z][a-z0-9_]*\.[a-z0-9_]+")
PROVES_LINE = re.compile(r"^[ \t]*@pytest\.mark\.proves\([^()\n]*\)[ \t]*\r?\n", re.M)
"""A line that only traces a test to its requirement: it changes neither what runs nor its size."""
_ENDINGS = ("ing", "ed", "es", "s")
_STOP = frozenset(  # common words a query does not distinguish by
    re.findall(
        r"\w+",
        "a an and are as at be by each every for from in into is it "
        "its no not of on one only or same than that the then this to when while with",
    )
)


class Holder(NamedTuple):
    """One test function: its node, the ids it proves (none when unregistered), its words and the
    digest of its whole definition, which a move to another path keeps."""

    node: str
    ids: tuple[str, ...]
    words: str
    digest: str = ""


class Index(NamedTuple):
    """The requirements, every test, each requirement's holders and the search entries."""

    rows: dict[str, dict[str, Any]]
    tests: list[Holder]
    held: dict[str, list[Holder]]
    entries: dict[str, frozenset[str]]
    layered: dict[tuple[str, str], set[str]]

    def duplicates(
        self, prior: Mapping[tuple[str, str], set[str]] | None = None
    ) -> set[tuple[str, str]]:
        """Duplicate holder groups, optionally excluding unchanged inherited file debt."""
        prior = {} if prior is None else prior
        return {
            key
            for key, paths in self.layered.items()
            if len(paths) > max(1, len(prior.get(key, set())))
        }


PYRAMID = "pyramid:"
"""A budget admission naming one decided step of an area's integration share."""


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("requirements.duplicate_key:" + key)
        result[key] = value
    return result


def parse(text: str, *, ordered: bool = True) -> dict[str, dict[str, Any]]:
    """The requirements by id; a malformed document or row refuses the registry, by name."""
    document = json.loads(text, object_pairs_hook=_unique)
    if (
        not isinstance(document, dict)
        or not isinstance(document.get("entries"), dict)
        or (document.get("schema") != "alphalattice.requirements.v1")
    ):
        raise ValueError("requirements.schema")
    if ordered and list(document["entries"]) != sorted(document["entries"]):
        raise ValueError(
            "requirements.entries_out_of_order: run python scripts/tests_registry.py sort"
        )
    for key, row in document["entries"].items():
        seconds = row.get("seconds") if isinstance(row, dict) else None
        if not (
            isinstance(row, dict)
            and isinstance(row.get("description"), str)
            and isinstance(row.get("owner"), str)
            and row.get("layer") in LAYERS
            and isinstance(seconds, int | float)
            and not isinstance(seconds, bool)
            and seconds > 0
        ):
            raise ValueError("requirements.row_invalid:" + key)
    return dict(document["entries"])


def load(root: Path) -> dict[str, dict[str, Any]]:
    """The registered requirements by id."""
    return parse((root / REGISTRY).read_text("utf-8"))


def sort(root: Path) -> None:
    """Sort registered ids without changing rows or accepting malformed input."""
    path = root / REGISTRY
    text = path.read_text("utf-8")
    parse(text, ordered=False)
    document = json.loads(text, object_pairs_hook=_unique)
    document["entries"] = dict(sorted(document["entries"].items()))
    descriptor, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temporary = Path(name)
    try:
        os.close(descriptor)
        temporary.write_text(
            json.dumps(document, indent=2, ensure_ascii=False) + "\n", "utf-8", newline="\n"
        )
        if os.name != "nt":
            os.chmod(temporary, path.stat().st_mode)
        replace_with_retry(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _proved(nodes: Iterable[ast.expr]) -> tuple[str, ...]:
    """The ids of each ``pytest.mark.proves(...)`` among decorators or a ``pytestmark`` value."""
    found: list[str] = []
    for node in nodes:
        for mark in node.elts if isinstance(node, (ast.List, ast.Tuple)) else (node,):
            if isinstance(mark, ast.Call) and getattr(mark.func, "attr", "") == "proves":
                found += [str(a.value) for a in mark.args if isinstance(a, ast.Constant)]
    return tuple(found)


def selection(value: object) -> tuple[str, ...]:
    """Required cost checks name complete, relative test nodes, never options or outside paths."""
    if not isinstance(value, (list, tuple)) or any(
        not isinstance(n, str)
        or "::" not in n
        or not n.partition("::")[2]
        or not n.partition("::")[0].startswith("tests/")
        or not n.partition("::")[0].endswith(".py")
        or ".." in Path(n.partition("::")[0]).parts
        or any(c in n for c in "\n\r\x00\\")
        for n in value
    ):
        raise ValueError("test_size.required_selection_invalid")
    return tuple(dict.fromkeys(value))


def node_matches(node: str, selector: str) -> bool:
    """A full node or its parameter family; a selected parameter never admits siblings."""
    return node == selector or (
        "[" not in selector.split("::", 1)[-1] and node.startswith(selector + "[")
    )


def _size_contents(
    lines: list[str], node: ast.FunctionDef | ast.AsyncFunctionDef, start: int
) -> str:
    """Keep executable syntax and marks while excluding comments and requirement decorators."""
    image = copy.copy(node)
    image.decorator_list = [
        d for d in node.decorator_list if not PROVES_LINE.fullmatch(lines[d.lineno - 1])
    ]
    return ast.dump(image, include_attributes=False, show_empty=True)


def file_holders(relative: str, text: str, *, size_scope: bool = False) -> list[Holder]:
    """Read test functions; size scope follows nested classes and inherited marks."""
    tree, found = ast.parse(text), []
    lines = text.splitlines(keepends=True)
    module_marks = [
        node
        for node in tree.body
        if isinstance(node, ast.Assign)
        and any(getattr(target, "id", "") == "pytestmark" for target in node.targets)
    ]
    module = _proved(node.value for node in module_marks)
    module_shape = (
        ast.dump(ast.Module(body=module_marks, type_ignores=[]), include_attributes=False)  # type: ignore[arg-type]
        if size_scope
        else ""
    )
    scopes: list[tuple[str, tuple[str, ...], str, ast.stmt]] = []

    def collect(
        body: list[ast.stmt], prefix: str, inherited: tuple[str, ...], shape: str, depth: int
    ) -> None:
        for node in body:
            if isinstance(node, ast.ClassDef) and (size_scope or depth == 0):
                marks = [
                    part
                    for part in node.body
                    if isinstance(part, ast.Assign)
                    and any(getattr(target, "id", "") == "pytestmark" for target in part.targets)
                ]
                ids = (
                    inherited + _proved([*node.decorator_list, *(part.value for part in marks)])
                    if size_scope
                    else _proved(node.decorator_list)
                )
                shape_part = ast.dump(
                    ast.Module(
                        body=[*(ast.Expr(value=d) for d in node.decorator_list), *marks],
                        type_ignores=[],
                    ),
                    include_attributes=False,
                )
                collect(node.body, prefix + node.name + "::", ids, shape + shape_part, depth + 1)
            else:
                scopes.append((prefix, inherited, shape, node))

    if size_scope:
        collect(tree.body, f"{relative}::", (), "", 0)
    else:
        scopes = [(f"{relative}::", (), "", node) for node in tree.body]
        scopes += [
            (f"{relative}::{c.name}::", _proved(c.decorator_list), "", node)
            for c in tree.body
            if isinstance(c, ast.ClassDef)
            for node in c.body
        ]
    for prefix, scope, class_shape, node in scopes:
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        if node.name.startswith("test" if size_scope else "test_"):
            description = " ".join((ast.get_docstring(node) or "").split("\n\n")[0].split())
            ids = module + scope + _proved(node.decorator_list)
            start = min([node.lineno, *(d.lineno for d in node.decorator_list)]) - 1
            contents = "".join(lines[start : node.end_lineno])
            image = json.dumps(
                [module_shape, class_shape, _size_contents(lines, node, start)]
                if size_scope
                else [ids, contents],
                ensure_ascii=False,
            )
            digest = hashlib.sha256(image.encode("utf-8")).hexdigest()
            found.append(Holder(prefix + node.name, ids, f"{node.name} {description}", digest))
    return found


PAID_AGENT, PERFORMANCE = "paid_agent", "performance"
ON_REQUEST = {
    PAID_AGENT: "ALPHALATTICE_PAID_AGENT_RUN",
    PERFORMANCE: "ALPHALATTICE_PERFORMANCE_RUN",
}
"""The marks of the tests only an explicit command runs, each by the variable that asks for it."""


def unasked(relative: str, text: str) -> frozenset[str]:
    """The file's tests that wait for a command of their own which this process was not given: its
    collection drops them, so nothing may require them."""
    marks = {mark for mark, variable in ON_REQUEST.items() if os.environ.get(variable) != "1"}
    if not any(f"mark.{mark}" in text for mark in marks):
        return frozenset()
    found: set[str] = set()

    def marked(nodes: Iterable[ast.AST]) -> bool:
        parts = (part for node in nodes for part in ast.walk(node))
        return any(isinstance(part, ast.Attribute) and part.attr in marks for part in parts)

    def read(body: list[ast.stmt], prefix: str, held: bool) -> None:
        held = held or marked(
            node.value
            for node in body
            if isinstance(node, ast.Assign)
            and any(getattr(target, "id", "") == "pytestmark" for target in node.targets)
        )
        for node in body:
            if isinstance(node, ast.ClassDef):
                read(node.body, f"{prefix}{node.name}::", held or marked(node.decorator_list))
            elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and (
                held or marked(node.decorator_list)
            ):
                found.add(prefix + node.name)

    read(ast.parse(text).body, f"{relative}::", False)
    return frozenset(found)


def edited_families(
    before: Iterable[Holder], after: Iterable[Holder], moves: Mapping[str, str] | None = None
) -> list[str]:
    """New or edited function families, carrying uniquely proven byte-identical moves."""
    old, now = list(before), list(after)
    source = {row.node: row.digest for row in old}
    if len(source) != len(old) or len({row.node for row in now}) != len(now):
        raise ValueError(
            "test_size.changed_identity: duplicate test families; restore unique definitions"
        )
    moves = moves or {}
    result = []
    for row in now:
        path, marker, name = row.node.partition("::")
        prior = moves.get(path, path) + marker + name
        if source.get(prior) != row.digest:
            result.append(row.node)
    return sorted(result)


def fresh(
    before: Iterable[Holder], after: Iterable[Holder], moves: Mapping[str, str] | None = None
) -> list[Holder]:
    """New functions or newly proved ids on an existing function.

    A qualified unchanged definition relocating carries its standing; each removal matches one copy.
    A file in ``moves`` (new path to old) is the same file, so its functions are existing ones.
    """
    old, now = {test.node: test for test in before}, {test.node: test for test in after}
    moved = {}
    for node in now:
        path, _, name = node.partition("::")
        if path in (moves or {}):
            moved[node] = f"{(moves or {})[path]}::{name}"
    gone = Counter((n.split("::", 1)[1], t.digest) for n, t in old.items() if n not in now)
    found = []
    for node, test in sorted(now.items()):
        identity = (node.split("::", 1)[1], test.digest)
        origin = moved.get(node, node)
        if origin in old:
            added_ids = tuple(key for key in test.ids if key not in old[origin].ids)
            if added_ids:
                found.append(test._replace(ids=added_ids))
            continue
        if gone[identity]:
            gone[identity] -= 1  # this copy is the move; a second copy is new
        else:
            found.append(test)
    return found


def holders(root: Path) -> list[Holder]:
    """Every test function under tests/."""
    return [
        holder
        for path in sorted((root / "tests").rglob("test_*.py"))
        for holder in file_holders(path.relative_to(root).as_posix(), path.read_text("utf-8"))
    ]


def unregistered(tests: Iterable[Holder]) -> Counter[str]:
    """Each file's count of test functions that prove nothing."""
    return Counter(test.node.split("::", 1)[0] for test in tests if not test.ids)


def schema_file(
    names: Iterable[str], read: Callable[[str], bytes | str], schema: str
) -> str | None:
    """The one config JSON file carrying ``schema``, or None: private data is found by what it is,
    never by where it is, so public code names no private path. Only config/ is searched, each
    candidate parsed, so an escaped spelling is the same schema. A candidate that cannot be read or
    parsed is refused by name: it could be the private file, so None (a public tree) is never
    concluded from it. Two files carrying the schema are refused."""
    found = []
    for name in sorted(n for n in names if n.startswith("config/") and n.endswith(".json")):
        try:
            raw = read(name)
            document = json.loads(raw.decode("utf-8-sig") if isinstance(raw, bytes) else raw)
        except (OSError, UnicodeError, ValueError, RecursionError) as error:
            raise ValueError(
                f"requirements.schema_candidate_unreadable:{name}: {error}; repair or remove it"
            ) from None
        if isinstance(document, dict) and document.get("schema") == schema:
            found.append(name)
    if len(found) > 1:
        raise ValueError(f"requirements.schema_ambiguous:{schema} is carried by {', '.join(found)}")
    return found[0] if found else None


# This process's answers are bound to every candidate's exact bytes and name, including absence.
_SCHEMA_PATHS: dict[tuple[Path, str], tuple[object, Path | None]] = {}


def schema_path(root: Path, schema: str) -> Path | None:
    """The checkout's one config file carrying ``schema`` (`schema_file`), kept per process."""
    config = root / "config"

    try:
        available = config.is_dir()
        if not available and os.path.lexists(config):
            raise OSError(f"{config} is not a readable directory")
        names: list[str] = []
        pending = [config] if available else []
        while pending:
            with os.scandir(pending.pop()) as entries:
                for entry in entries:
                    path = Path(entry.path)
                    is_directory = entry.is_dir(follow_symlinks=False)
                    attributes = getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0)
                    if (
                        entry.is_symlink()
                        or path.is_junction()
                        or attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
                    ):
                        continue
                    if entry.name.endswith(".json"):
                        names.append(path.relative_to(root).as_posix())
                    if is_directory:
                        pending.append(path)
        names.sort()
        contents = {name: (root / name).read_bytes() for name in names}
    except OSError as error:
        raise ValueError(f"requirements.schema_candidate_unreadable:{error}") from None
    identity = tuple((name, hashlib.sha256(contents[name]).digest()) for name in names)
    known = _SCHEMA_PATHS.get((root, schema))
    if known is not None and known[0] == identity:
        return known[1]
    found = schema_file(names, contents.__getitem__, schema)
    _SCHEMA_PATHS[(root, schema)] = (identity, root / found if found else None)
    return root / found if found else None


def legacy(root: Path) -> dict[str, int] | None:
    """Each file's count of tests older than the registry, which only shrinks. The list is private:
    the public export (which never holds the private host facts) has none, and there the backstop
    stands aside; a private checkout without it is refused by name."""
    if (path := schema_path(root, LEGACY_SCHEMA)) is not None:
        return dict(json.loads(path.read_text("utf-8"))["files"])
    if schema_path(root, FACTS_SCHEMA) is None:
        return None
    raise ValueError(
        f"requirements.legacy_missing: no {LEGACY_SCHEMA} registry in a private checkout; "
        "restore it from git, or count the tree once: "
        "python scripts/tests_registry.py shrink --seed --to PATH"
    )


def legacy_owner(root: Path) -> tuple[str, dict[str, int]]:
    """Read the registered legacy ledger owner and its shrink-only per-file counts."""
    path = schema_path(root, LEGACY_SCHEMA)
    try:
        if path is None:
            raise ValueError(f"no {LEGACY_SCHEMA} registry")
        document = json.loads(path.read_text("utf-8"))
        if (
            not isinstance(document, dict)
            or document.get("schema") != LEGACY_SCHEMA
            or document.get("owner") != "devtools.testing"
            or not isinstance(document.get("files"), dict)
            or any(
                not isinstance(name, str) or type(count) is not int or count < 1
                for name, count in document["files"].items()
            )
        ):
            raise ValueError("invalid schema, registered owner, or counts")
        return document["owner"], document["files"]
    except (OSError, UnicodeError, ValueError, TypeError) as error:
        where = path.relative_to(root).as_posix() if path is not None else LEGACY_SCHEMA
        raise ValueError(f"requirements.legacy_unavailable:{where}: {error}") from None


def _seed_target(root: Path, to: Path) -> Path:
    """Where a first count may be written: a new config/*.json file of this checkout, named
    relatively and reached through no link, so the schema lookup finds it next time and nothing
    that exists is overwritten."""
    parts = to.parts
    target = root / to
    inside = [target.parent, *target.parent.parents][: max(len(parts) - 1, 0)]
    if (
        to.anchor
        or ".." in parts
        or len(parts) < 2
        or parts[0] != "config"
        or to.suffix != ".json"
        or os.path.lexists(target)
        or any(folder.is_symlink() or folder.is_junction() for folder in inside)
        or not (root / "config").resolve().is_relative_to(root.resolve())
        or not target.resolve().is_relative_to((root / "config").resolve())
    ):
        raise ValueError(
            f"requirements.legacy_seed_target_invalid:{to}: give a new config/*.json path "
            "inside this checkout"
        )
    return target


def shrink(root: Path, *, seed: bool = False, to: Path | None = None) -> dict[str, int]:
    """Lower each file's legacy count to what the tree holds, or with ``seed`` count it first into
    ``to``, the place the private side gives it; a count never rises, so a new test registers
    instead; seeding is only the first count."""
    found = schema_path(root, LEGACY_SCHEMA)
    if seed and found is not None:
        raise ValueError(
            f"requirements.legacy_seeded:{found.relative_to(root).as_posix()} exists and only "
            "shrinks; run python scripts/tests_registry.py shrink without --seed"
        )
    if seed and to is None:
        raise ValueError(
            "requirements.legacy_seed_unplaced: seeding needs --to PATH, its private place"
        )
    target = _seed_target(root, to) if seed and to is not None else found
    if not seed and found is None:
        legacy(root)  # a private checkout without it is refused by name
        raise ValueError(f"requirements.legacy_absent: no {LEGACY_SCHEMA} registry to shrink here")
    now = unregistered(holders(root))
    counted = {} if seed else legacy(root) or {}
    files = dict(now) if seed else {p: min(n, now[p]) for p, n in counted.items() if now[p]}
    document = {
        "schema": LEGACY_SCHEMA,
        "owner": "devtools.testing",
        "note": "Each file's test functions that predate the requirements registry and prove no "
        "requirement; a count only falls (python scripts/tests_registry.py shrink) and a new test "
        "registers its requirement instead.",
        "files": dict(sorted(files.items())),
    }
    assert target is not None  # seed has its place; a shrink has the file it found
    data = (json.dumps(document, indent=2) + "\n").encode("utf-8")
    if seed:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as created:  # a file that appeared meanwhile is never overwritten
            created.write(data)
    else:
        target.write_bytes(data)
    return files


def words(text: str) -> frozenset[str]:
    """Lowercased words, snake_case split, common words dropped and plural or tense endings cut."""
    found = set()
    for word in re.findall(r"[a-z0-9]+", text.lower()):
        cut = next((e for e in _ENDINGS if word.endswith(e) and len(word) > len(e) + 3), "")
        if word not in _STOP and len(word) > 1 and (word[: -len(cut)] if cut else word) != "test":
            found.add(word[: -len(cut)] if cut else word)
    return frozenset(found)


def _idf(entries: Mapping[str, frozenset[str]]) -> Callable[[str], float]:
    """Each word's inverse document frequency over the entries."""
    counts = Counter(word for entry in entries.values() for word in entry)
    return lambda word: math.log(len(entries) / (1 + counts[word])) + 1


def share(asked: frozenset[str], entry: frozenset[str], idf: Callable[[str], float]) -> float:
    """The IDF-weighted share of the asked words that an entry holds."""
    total = sum(map(idf, asked))
    return sum(map(idf, asked & entry)) / total if total else 0.0


def matches(query: str, entries: dict[str, frozenset[str]]) -> list[tuple[float, str]]:
    """Entries holding a third or more of the query's IDF-weighted words, best first."""
    asked, idf = words(query), _idf(entries)
    if not entries:
        return []
    scored = [(share(asked, entry, idf), key) for key, entry in entries.items()]
    return sorted(((s, k) for s, k in scored if s >= 1 / 3), key=lambda pair: (-pair[0], pair[1]))


def _places(
    rows: Mapping[str, dict[str, Any]], tests: Iterable[Holder]
) -> dict[tuple[str, str], set[str]]:
    """One physical holder per id/layer, independent of its focused functions and cases."""
    found: dict[tuple[str, str], set[str]] = {}
    for test in tests:
        declared = {key: rows[key]["layer"] for key in test.ids if key in rows}
        level = primary_layer(test.node, declared)
        for key in declared:
            found.setdefault((key, level), set()).add(test.node.partition("::")[0])
    return found


def index(
    root: Path,
    rows: dict[str, dict[str, Any]] | None = None,
    *,
    tests: Iterable[Holder] | None = None,
) -> Index:
    """The requirements and every test, read once for any number of queries."""
    rows = load(root) if rows is None else rows
    tests = list(holders(root) if tests is None else tests)
    held: dict[str, list[Holder]] = {key: [] for key in rows}
    for test in tests:
        for key in test.ids:
            held.setdefault(key, []).append(test)
    entries = {
        f"R {key}": words(" ".join([key, row["description"], *(t.words for t in held[key])]))
        for key, row in rows.items()
    } | {f"T {test.node}": words(test.words) for test in tests if not test.ids}
    return Index(rows, tests, held, entries, _places(rows, tests))


def _requirement(
    key: str, row: dict[str, Any], holding: list[str], quarantine: list[str]
) -> list[str]:
    """A requirement's lines: its derived lifecycle, layer, budget, owner, sentence and holders."""
    quarantined = any(fnmatchcase(node, q) for node in holding for q in quarantine)
    state = "proposed" if not holding else "quarantined" if quarantined else "active"
    places: dict[str, list[str]] = {}
    for node in holding:
        places.setdefault(node.partition("::")[0], []).append(node)
    return [
        f"{key}  {'retired' if row.get('retired') else state}  {row['layer']}  "
        f"{row['seconds']:g} s  {row['owner']}",
        f"  {row['description']}",
        *(
            line
            for nodes in places.values()
            for line in [f"  held by {nodes[0]}", *(f"    case {node}" for node in nodes[1:])]
        ),
    ]


def find(root: Path, query: str, at: Index | None = None) -> list[str]:
    """``tests find``: the requirements and unregistered tests a query matches, with each
    requirement's lifecycle and holders, and the next lawful step."""
    at = index(root) if at is None else at
    ranked = sorted(matches(query, at.entries), key=lambda pair: pair[1][0] != "R")  # rows first
    found = [key.split(" ", 1) for _, key in ranked[:_SHOWN]]
    if not found:
        return [f'Nothing matches "{query}".', f"Next: {REGISTER}."]
    today = date.today().isoformat()  # a quarantine holds until its date, as the gate reads it
    live = [q for q in load_policy(root).get("quarantine", []) if q["until"] >= today]
    quarantine = [q["node"].partition("[")[0] for q in live]
    docstrings = {test.node: test.words.partition(" ")[2] for test in at.tests}
    kinds = Counter(kind for kind, _ in found)
    lines = [f'{kinds["R"]} requirements and {kinds["T"]} unregistered tests match "{query}":']
    for kind, name in found:
        lines += (
            [f"unregistered  {name}", f"  {docstrings[name] or '(no docstring)'}"]
            if kind == "T"
            else _requirement(name, at.rows[name], [t.node for t in at.held[name]], quarantine)
        )
    return [*lines, f"Next: add your case to a holder above; only if none holds it, {REGISTER}."]


def layer(node: str, fallback: str = "") -> str:
    """An explicit layer folder, otherwise the registered requirement's default."""
    parts = node.partition("::")[0].replace("\\", "/").split("/")
    return parts[1] if len(parts) > 1 and parts[0] == "tests" and parts[1] in LAYERS else fallback


def primary_layer(node: str, declared: Mapping[str, str]) -> str:
    """Registered layers are authoritative; an explicit folder must agree before grouping."""
    explicit, levels = layer(node), set(declared.values())
    named = ", ".join(declared)
    if len(levels) > 1:
        raise ValueError(
            f"testing.layer_contract: {node} proves mixed layers for {named}: {sorted(levels)}; "
            "split them into focused tests at each registered layer"
        )
    primary = next(iter(levels), explicit)
    if explicit and primary != explicit:
        raise ValueError(
            f"testing.layer_contract: {node} folder {explicit} disagrees with "
            f"registered layer {primary} for {named}; move the file there "
            "or register its true layer"
        )
    return primary


def registration(
    root: Path,
    new: Iterable[Holder],
    rows: dict[str, dict[str, Any]],
    *,
    at: Index | None = None,
    prior: Mapping[tuple[str, str], set[str]] | None = None,
) -> list[str]:
    """Each new test proves registered, unretired ids, or is refused with what ``tests find``
    returns for its name and docstring, and the next lawful step."""
    lines: list[str] = []
    new = list(new)
    if not new:
        return lines
    at = at or index(root, rows)
    added = {test.node for test in new}
    prior = (
        _places(rows, (test for test in at.tests if test.node not in added))
        if prior is None
        else prior
    )
    anchors = {
        key: sorted(paths, key=lambda path: (path not in prior.get(key, set()), path))[:2]
        for key, paths in at.layered.items()
    }
    for test in new:
        bad = [key for key in test.ids if key not in rows or rows[key].get("retired")]
        if test.ids and not bad:
            for key in dict.fromkeys(test.ids):
                level = rows[key]["layer"]
                place = test.node.partition("::")[0]
                peer = min(set(anchors.get((key, level), ())) - {place}, default=None)
                if peer and place not in prior.get((key, level), set()):
                    lines.append(
                        f"TEST-REGISTRY {test.node}: {key} already has its {level} holder {peer}; "
                        "extend that file, move the remaining holders too, or merge into one file."
                    )
            continue
        query = " ".join(test.words[5:].replace("_", " ").split())
        others = at._replace(entries={k: v for k, v in at.entries.items() if k != f"T {test.node}"})
        what = f"proves {', '.join(bad)}, unregistered or retired" if bad else "proves nothing"
        lines += [
            f"TEST-REGISTRY {test.node} {what}, and an unregistered test does not run in a gate.",
            f'  tests find "{query}" found:',
            *(f"    {line}" for line in find(root, query, others)[:-1]),
            "  Next: if one of these holds the requirement, add your case to that holder (a "
            "parameter or one assertion) and delete this function; an unregistered holder takes "
            f'@pytest.mark.proves("<id>") once its row is registered. Otherwise {REGISTER}, '
            "and run the guard again.",
        ]
    return lines


def _checks(key: str, row: dict[str, Any], owners: set[str]) -> list[str]:
    """The automatic checks a row fails: its id's form, its owner and its one sentence."""
    segment, text = row["owner"].rsplit(".", 1)[-1], row["description"]
    sentence = text.endswith(".") and not re.search(r"[.!?]\s+\S", text) and "\n" not in text
    return [
        why
        for passed, why in (
            (
                _ID.fullmatch(key) and key.partition(".")[0] == segment,
                f"its id is {segment}.<words>",
            ),
            (row["owner"] in owners, "its owner owns a noun in config/registries/owners-map.json"),
            (
                sentence and 5 <= len(text.split()) <= 40,
                "its description is one 5-40 word sentence",
            ),
        )
        if not passed
    ]


def _decided(exception: Any, kinds: list[str]) -> bool:
    """A recorded decision names every kind it covers, a reason, and a dated decision."""
    named = exception.get("kinds") if isinstance(exception, dict) else None
    if not isinstance(named, list) or not all(isinstance(k, str) for k in named):
        return False
    if not set(kinds) <= set(named):
        return False
    why, decided = exception.get("why"), exception.get("decided")
    dated = isinstance(decided, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}: \S.*", decided)
    return isinstance(why, str) and bool(why.strip()) and bool(dated)


ABOVE_UNIT = {"integration": 1, "e2e": 2, "native": 3}
"""The layers a new test reaches only with a stated reason; unit is the default, and a contract
suite is its port's own form. The pyramid ratchet (the person, 11-06): integration held 77.6% of
tests and 90.6% of their time, unit 4.4% and 0.1%."""


def lower_layer(key: str, row: Mapping[str, Any], prior: Mapping[str, Any] | None) -> list[str]:
    """A row added above unit, or raised to a higher layer, says in one sentence why a lower layer
    cannot prove it; the reviewer reads that sentence beside the test."""
    rank = ABOVE_UNIT.get(row["layer"], 0)
    if not rank or (prior is not None and rank <= ABOVE_UNIT.get(str(prior.get("layer")), 0)):
        return []
    why = row.get("lower_layer")
    if isinstance(why, str) and 5 <= len(why.split()) <= 40 and why != row.get("description"):
        return []
    return [
        f"TEST-REGISTRY {key} sits at {row['layer']}, above unit, where a new test starts: record "
        '"lower_layer": "<one 5-40 word sentence on why a lower layer cannot prove it>", '
        "or register it as unit."
    ]


def _area_layers(tests: Iterable[Holder]) -> dict[str, Counter[str]]:
    """Each area's test functions by layer, read from tests/<layer>/<area>/... placement."""
    areas: dict[str, Counter[str]] = {}
    for test in tests:
        parts = test.node.partition("::")[0].split("/")
        if len(parts) > 3 and parts[0] == "tests" and parts[1] in LAYERS:
            areas.setdefault(parts[2], Counter())[parts[1]] += 1
    return areas


_DYNAMIC = {"__import__", "import_module", "run_module", "run_path", "exec", "eval"}
_DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
_BUILTINS = frozenset(dir(builtins))


def _import_names(node: ast.AST, removed: set[str]) -> tuple[set[str], set[str]]:
    """The names an import binds to deleted project modules, and those it binds to what may still
    run project code: a live project module, a relative import or a dynamic import route."""

    def deleted(module: str) -> bool:
        path = module.replace(".", "/") + ".py"
        return path in removed or "src/" + path in removed

    if isinstance(node, ast.Import):
        modules = [(item.name, item.asname or item.name.split(".")[0]) for item in node.names]
    elif isinstance(node, ast.ImportFrom):
        if node.level:
            return set(), {item.asname or item.name for item in node.names}
        module = node.module or ""
        modules = [
            (module if deleted(module) else f"{module}.{item.name}", item.asname or item.name)
            for item in node.names
        ]
    else:
        return set(), set()
    dead: set[str] = set()
    live: set[str] = set()
    for module, name in modules:
        root = module.split(".", 1)[0]
        project = root in {"scripts", "devtools", "alphalattice", "tests"}
        if root in {"importlib", "runpy", "subprocess", "os"} or (
            project and (name == "*" or not deleted(module))
        ):
            live.add(name)
        elif project:
            dead.add(name)
    return dead, live


_PYTEST_FIXTURES = frozenset(
    {"tmp_path", "tmp_path_factory", "monkeypatch", "capsys", "capfd", "caplog"}
)
"""Fixtures pytest itself provides, none of which runs project code (not `request`, whose
getfixturevalue reaches any fixture by a string)."""


def _dynamic(node: ast.AST) -> bool:
    """A lookup the ast cannot resolve: a dynamic import route, a fixture fetched by name, or a
    getattr whose name is not a literal."""
    if not isinstance(node, ast.Call):
        return False
    name = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", "")
    if name in _DYNAMIC or name == "getfixturevalue":
        return True
    return name == "getattr" and not (len(node.args) > 1 and isinstance(node.args[1], ast.Constant))


def _retired_functions(text: str, removed: set[str]) -> set[str]:
    """The test functions of a file's base text whose every project name is proved deleted
    (1215-T1-2), failing closed: each name the body reaches resolves to a deleted module's import,
    directly or through the file's own helpers and fixtures, which are followed by the ast; a
    non-project import, a builtin no import shadows, a name the code binds itself, and pytest's own
    fixtures are no project code. A live import (a builtin it shadows included), any other fixture
    or name, and a dynamic lookup anywhere it reaches (or in the file's code outside its tests and
    helpers) keep the function live. At least one deleted name is reached."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return set()
    dead: set[str] = set()
    live: set[str] = set()
    imported: set[str] = set()
    for node in ast.walk(tree):
        bound = _import_names(node, removed)
        dead |= bound[0]
        live |= bound[1]
        if isinstance(node, ast.Import | ast.ImportFrom):
            imported |= {item.asname or item.name.split(".")[0] for item in node.names}
    dead -= live  # a name also bound to live code is live
    external = imported - dead - live
    defined = {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
    }
    others = [
        node
        for node in tree.body
        if not isinstance(node, (*_DEFINITIONS, ast.Import, ast.ImportFrom))
    ]
    if any(_dynamic(part) for node in others for part in ast.walk(node)):
        return set()  # the file's own code could reach anything
    assigned = {  # names the file's own top-level code binds: unresolved, so live
        part.id
        for node in others
        for part in ast.walk(node)
        if isinstance(part, ast.Name) and isinstance(part.ctx, ast.Store)
    }
    verdicts: dict[str, bool | None] = {}  # name -> reaches a deleted name; None while resolving

    def reach(node: ast.AST) -> bool | None:
        """True when every name `node` reaches is resolved and one is deleted, False when none is
        deleted, None when one is live or unresolved."""
        parts = list(ast.walk(node))
        if any(_dynamic(part) for part in parts):
            return None
        args = node.args if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) else None
        own = {a.arg for a in (*args.posonlyargs, *args.args, *args.kwonlyargs)} if args else set()
        local = {p.id for p in parts if isinstance(p, ast.Name) and isinstance(p.ctx, ast.Store)}
        local |= {p.arg for p in parts if isinstance(p, ast.arg)} - own
        used = {p.id for p in parts if isinstance(p, ast.Name) and isinstance(p.ctx, ast.Load)}
        found = False
        for name in sorted((used - local) | own):
            if name in live or name in assigned:
                return None
            if name in dead:
                found = True
            elif name in defined:
                if name not in verdicts:
                    verdicts[name] = None
                    verdicts[name] = reach(defined[name])
                if verdicts[name] is None:
                    return None
                found = found or bool(verdicts[name])
            elif name in own and name in _PYTEST_FIXTURES:
                continue
            elif name in own or not (name in external or name in _BUILTINS):
                return None  # a fixture or name this file does not define
        return found

    tests = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        and node.name.startswith("test_")
    ]
    retired: dict[str, bool] = {}
    for test in tests:
        retired[test.name] = retired.get(test.name, True) and reach(test) is True
    return {name for name, ok in retired.items() if ok}


def _retired_area(
    area: str,
    current: list[Holder],
    previous: list[Holder],
    retired_tests: Mapping[str, str],
    removed_sources: set[str],
) -> bool:
    """An area whose share rises only by moves and retirements keeps it (1215-T1-2): a node whose
    definition is unchanged under a new id in the same layer is the same test, and each other
    removed node is a function whose own body used only deleted modules (`_retired_functions` of
    its file's base text). A genuinely new node meets the ratchet."""
    old = {test.node: test for test in previous}
    new = {test.node: test for test in current}

    def place(node: str) -> tuple[str, str]:  # (layer, area)
        parts = node.partition("::")[0].split("/")
        return (parts[1], parts[2]) if len(parts) > 3 else ("", "")

    gone: dict[tuple[str, str], list[str]] = {}
    for node in sorted(old.keys() - new.keys()):
        if digest := getattr(old[node], "digest", ""):
            gone.setdefault((digest, place(node)[0]), []).append(node)
    moved = []
    for node in sorted(new.keys() - old.keys()):
        origins = gone.get((getattr(new[node], "digest", ""), place(node)[0]))
        if not origins or not getattr(new[node], "digest", ""):
            return False
        moved.append((origins.pop(0), node))
    carried = {origin for origin, _ in moved}
    removed = [n for n in old.keys() - new.keys() if n not in carried and place(n)[1] == area]
    touched = removed or any(area in (place(a)[1], place(b)[1]) for a, b in moved)
    unchanged = all(
        getattr(test, "digest", "") == getattr(old[node], "digest", "")
        for node, test in new.items()
        if node in old and place(node)[1] == area
    )
    retired = {  # only the files a removed node came from
        path: _retired_functions(retired_tests[path], removed_sources)
        for path in {node.partition("::")[0] for node in removed} & retired_tests.keys()
    }
    return bool(touched and unchanged) and all(
        node.rpartition("::")[2] in retired.get(node.partition("::")[0], ()) for node in removed
    )


def _correct_prior_layers(
    current: list[Holder],
    previous: list[Holder],
    then: dict[str, Counter[str]],
    rows: Mapping[str, dict[str, Any]],
    prior_rows: Mapping[str, dict[str, Any]],
) -> None:
    old = {test.node: test for test in previous}
    for test in current:
        if not test.node.startswith("tests/integration/") or not test.ids or not test.digest:
            continue
        original = old.get(test.node.replace("tests/integration/", "tests/unit/", 1))
        if not original or original.digest != test.digest or original.ids != test.ids:
            continue
        if all(
            key in rows
            and key in prior_rows
            and prior_rows[key]["layer"] == "unit"
            and rows[key]["layer"] == "integration"
            and not lower_layer(key, rows[key], prior_rows[key])
            for key in test.ids
        ):
            area = test.node.split("/")[2]
            then[area]["unit"] -= 1
            then[area]["integration"] += 1


def pyramid_admissions(
    policy: Mapping[str, Any],
) -> dict[str, tuple[tuple[int, int], tuple[int, int]]]:
    """Each area's decided step, from its dated `pyramid:<area>` row (`sizes.pyramid_step`)."""
    rows = policy.get("budget_admissions", [])
    return {
        row["budget"].removeprefix(PYRAMID): step
        for row in rows
        if row["budget"].startswith(PYRAMID) and (step := pyramid_step(row["value"]))
    }


def pyramid(
    after: Iterable[Holder],
    before: Iterable[Holder] | None,
    rows: Mapping[str, dict[str, Any]] | None = None,
    prior_rows: Mapping[str, dict[str, Any]] | None = None,
    *,
    retired_tests: Mapping[str, str] | None = None,
    removed_sources: set[str] | None = None,
    unit_backends: Iterable[Mapping[str, Any]] = (),
    admitted: Mapping[str, tuple[tuple[int, int], tuple[int, int]]] | None = None,
) -> list[str]:
    """An area's integration share of its test functions may only fall: a change that raises it
    is refused by name, unless `admitted` (a dated `pyramid:<area>` budget admission) names this
    very step: the area's integration/total before is the one it was decided from, and its share
    after stays within the decided one; every later change meets the ratchet again. Correct an
    unchanged holder's prior label only when its raised registered requirement says why it
    cannot run in unit; a new area has no prior share to keep. An unchanged area's deleted tests
    may leave with the exact source they alone import. An area whose whole package
    `unit_backends` bars from unit cannot lower its share, so it is not held to it; its new rows
    still say why no lower layer proves them (`lower_layer`)."""
    barred = {  # an area's own package (alphalattice.<group>.<area>) or its alias, never a part
        row["name"].rpartition(".")[2]
        for row in unit_backends
        if row.get("kind") == "module"
        and (
            (row["name"].count(".") == 2 and row["name"].startswith("alphalattice."))
            or "." not in row["name"]
        )
    }
    current, previous = list(after), list(before or ())
    now, then = _area_layers(current), _area_layers(previous)  # no base tree: nothing to keep
    retired_tests = retired_tests or {}
    removed_sources = removed_sources or set()
    if rows is not None and prior_rows is not None:
        _correct_prior_layers(current, previous, then, rows, prior_rows)
    found = []
    for area, counts in sorted(now.items()):
        was = then.get(area, Counter())
        total, prior = sum(counts.values()), sum(was.values())
        if prior and counts["integration"] * prior > was["integration"] * total:
            step = (admitted or {}).get(area)
            if (
                area in barred
                or (
                    step is not None
                    and (was["integration"], prior) == step[0]
                    and counts["integration"] * step[1][1] <= step[1][0] * total
                )
                or _retired_area(area, current, previous, retired_tests, removed_sources)
            ):
                continue
            found.append(
                f"Test pyramid risk for {area}: its integration share would rise from "
                f"{was['integration']}/{prior} to {counts['integration']}/{total} test functions; "
                "prove the new behaviour with unit tests, or move an integration test down a layer."
            )
    return found


def growth(
    policy: str | None,
    source: int,
    tests: int,
    new: Iterable[Holder] = (),
    rows: Mapping[str, Mapping[str, Any]] | None = None,
    changed: Iterable[Holder] = (),
) -> list[str]:
    """A review signal when a change's net test lines exceed its net source plus the size policy's
    floor, never a refusal: a share cap is met by folding tests, which leaves them no better. A
    change whose tests do not grow says nothing; judged against `policy`, the test-sizes.json text
    of the same snapshot as the measured diff: past it the change is named, unless each new test
    function's requirement carries the test
    manager's decided "growth" exception. A change that adds no test function (a rewrite of
    existing tests) has its decision on each changed function's requirement instead, and needs
    one such function. An absent, unreadable or malformed policy is never a pass."""
    try:
        loaded = validate_policy(json.loads(policy)) if policy is not None else {}
        floor = (loaded.get("growth") or {}).get("floor_lines")
    except ValueError:  # bad JSON or a bad policy; absent from the snapshot reads as no floor
        floor = None
    if type(floor) is not int:
        return [
            "TEST-GROWTH unmeasured: the change's config/registries/test-sizes.json is "
            "absent, unreadable or names no growth floor_lines; an unread rule is never a pass."
        ]
    if tests <= max(
        source + floor, 0
    ):  # a change whose tests do not grow never outgrows its source
        return []
    rows = rows or {}
    holders = list(new) or [test for test in changed if test.ids]
    if holders and all(
        any(_decided(rows.get(key, {}).get("exception"), ["growth"]) for key in test.ids)
        for test in holders
    ):
        return []
    return [
        f"TEST-GROWTH signal: net tests {tests:+d} outgrow net source {source:+d} by more than "
        f"{floor} lines. Turn cases into unit tests of the deciding function, keep one journey per "
        "distinct path and delete what the change made redundant (tools/instructions/testing.md); "
        "or record the test manager's decision on each new test's requirement row, or on each "
        "changed test's when the change adds none: "
        '"exception": {"kinds": ["growth"], "why": "<why>", "decided": "<date>: <the decision>"}.'
    ]


def admission(
    root: Path,
    rows: dict[str, dict[str, Any]],
    before: dict[str, dict[str, Any]],
    *,
    at: Index | None = None,
) -> list[str]:
    """What the change's added or edited rows fail: a check, or an exception the test manager has
    not decided (a journey, a Large test, an overrun, a near-duplicate); a row is only retired."""
    policy = load_policy(root)  # a layer's budget is its size's speed budget, never its hang guard;
    limits = {  # Large, which has no speed budget, keeps its hang guard
        size: speed_budget(policy, size) or hang_guard(policy, size) for size in policy["limits"]
    }
    found = [
        f'TEST-REGISTRY {key} was removed; retire it instead ("retired": "<date>: <why>")'
        for key in sorted(before.keys() - rows.keys())
    ]
    changed = sorted(key for key, row in rows.items() if row != before.get(key))
    if not changed:
        return found
    nouns = json.loads((root / "config/registries/owners-map.json").read_text("utf-8"))["nouns"]
    owners, at = {noun["owner"] for noun in nouns.values()}, at or index(root, rows)
    idf = functools.cache(_idf(at.entries))
    weights = {key: sum(map(idf, entry)) for key, entry in at.entries.items()}
    for key in changed:
        row, mine = rows[key], at.entries[f"R {key}"]
        weight = weights[f"R {key}"]
        # A row retiring with the owner it already had keeps that owner as history: keys never
        # change, and the package may have moved since. Every other check stands.
        history = row.get("retired") and before.get(key, {}).get("owner") == row["owner"]
        found += [
            f"TEST-REGISTRY {key} is refused: {why}."
            for why in _checks(key, row, owners | ({row["owner"]} if history else set()))
        ]
        found += lower_layer(key, row, before.get(key))
        twins = [
            other.partition(" ")[2]
            for other, entry in at.entries.items()
            if other != f"R {key}"
            # two entries share at most the lighter one, so most pairs need no words compared
            and min(weight, weights[other]) >= 0.59 * max(weight, weights[other])
            and (other[0] == "T" or rows[other[2:]]["owner"] == row["owner"])
            and min(share(mine, entry, idf), share(entry, mine, idf)) >= 0.6
        ]
        needed = {
            "journey": row["layer"] in ("e2e", "native"),
            "large": row["seconds"] > 60,
            "over_budget": row["seconds"] > limits[SIZES[row["layer"]]],
            "near_duplicate": bool(twins),
        }
        kinds = [kind for kind, need in needed.items() if need]
        if kinds and not _decided(row.get("exception"), kinds):
            near = f"; extend {', '.join(twins[:3])} instead, or" if twins else "; or"
            found.append(
                f"TEST-REGISTRY {key} needs the test manager's decision ({', '.join(kinds)}){near} "
                'ask the test manager on the board and record "exception": {"kinds": '
                f'{json.dumps(kinds)}, "why": "<why>", "decided": "<date>: <the decision>"}}.'
            )
    return found


def _fresh_lower_layers(
    new: Iterable[Holder], rows: Mapping[str, dict[str, Any]], before: Mapping[str, dict[str, Any]]
) -> list[str]:
    # A new function on an old above-unit requirement is new work too. Rows newly
    # added or raised are already checked by admission, so do not report them twice.
    old_rows_for_new = {
        key
        for test in new
        for key in test.ids
        if key in rows
        and key in before
        and ABOVE_UNIT.get(rows[key]["layer"], 0) <= ABOVE_UNIT.get(before[key]["layer"], 0)
    }
    return [
        issue for key in sorted(old_rows_for_new) for issue in lower_layer(key, rows[key], None)
    ]


def _decision_line_problems(rows: Mapping[str, dict[str, Any]], roster: Path) -> list[str]:
    """Reject registered line names in decision text using the export roster."""
    try:
        if roster.is_symlink() or roster.is_junction():
            raise ValueError("the roster is a link")
        document = json.loads(roster.read_text(encoding="utf-8"))
        names = document.get("entries") if isinstance(document, dict) else None
        if (
            not isinstance(names, dict)
            or not names
            or any(not re.fullmatch(r"[A-Za-z][A-Za-z0-9]*", name) for name in names)
        ):
            raise ValueError("the roster has invalid or missing line names")
    except (OSError, ValueError) as error:
        raise ValueError(f"requirements.line_roster_unreadable: {roster}: {error}") from error

    words = "|".join(re.escape(name) for name in sorted(names))
    label = re.compile(r"(?<![A-Za-z0-9_-])(?:" + words + r")(?![A-Za-z0-9_-])")
    found = []
    for key, row in rows.items():
        exception = row.get("exception")
        decided = exception.get("decided") if isinstance(exception, dict) else None
        if isinstance(decided, str) and label.search(decided):
            found.append(
                f"TEST-REGISTRY {key} requirements.decision_names_line: "
                'keep the date and reason in "decided" and remove the development line.'
            )
    return found


def guard(
    root: Path,
    new: Iterable[Holder],
    text: str | None,
    base: str | None,
    *,
    tests: Iterable[Holder] | None = None,
    before_tests: Iterable[Holder] | None = None,
    retired_tests: Mapping[str, str] | None = None,
    removed_sources: set[str] | None = None,
    roster: Path | None = None,
) -> list[str]:
    """Check new tests, edited rows and workshop decision text in one registry snapshot."""
    if text is None and base is None:
        return []
    try:
        rows, before = parse(text) if text else {}, parse(base, ordered=False) if base else {}
        decisions = _decision_line_problems(rows, roster) if roster is not None else []
        new = list(new)
        if not new and rows == before and before_tests is None:
            return decisions
        at = index(root, rows, tests=tests)
        added_nodes = {test.node for test in new}
        prior = _places(
            before,
            (test for test in at.tests if test.node not in added_nodes)
            if before_tests is None
            else before_tests,
        )
    except ValueError as error:
        return [f"TEST-REGISTRY {REGISTRY.as_posix()} is refused: {error}."]
    changed_rows = {key for key, row in rows.items() if row != before.get(key)}
    affected = at.duplicates(prior) | set(product(changed_rows, LAYERS))
    candidates = {test.node: test for test in new}
    for test in at.tests:
        ids = tuple(
            key for key in test.ids if (key, rows.get(key, {}).get("layer", "")) in affected
        )
        if ids:
            previous = candidates.get(test.node)
            candidates[test.node] = test._replace(
                ids=tuple(dict.fromkeys((*(previous.ids if previous else ()), *ids)))
            )
    return (
        decisions
        + registration(root, candidates.values(), rows, at=at, prior=prior)
        + admission(root, rows, before, at=at)
        + _fresh_lower_layers(new, rows, before)
        + pyramid(
            at.tests,
            before_tests,
            rows,
            before,
            retired_tests=retired_tests,
            removed_sources=removed_sources,
            unit_backends=load_policy(root).get("unit_backends", []),
            admitted=pyramid_admissions(load_policy(root)),
        )
    )
