"""The storage and compute shapes no other guard refuses, each a site per file, scope and form,
read with ast.

- ``per-item``, per-item SQL or Host log calls: an ``execute``, ``sql`` or ``query`` call, a
  Host log event ``record`` (an event type as its first argument), an ``append`` on a log, or a
  call of this module's own function or method that runs SQL itself or through another such
  call, made once per turn of a loop or comprehension. Credited: ``executemany`` and the log's
  ``record_set``, the set forms, and a loop over a fixed statement list: a tuple literal of
  strings, or a name this module binds once, alone, to one (never a list, which may grow).
  DuckDB runs ``executemany`` one statement a row, so under ``market_data_ops``, whose
  connections are all DuckDB's, each mention of it is a site, in a loop or not: an
  attribute, an import under any name, the bare name or its text.
- ``unowned-io``, a codec or a connection opened outside its owner, in ``scripts/``: the
  converged-owner bypass kinds ``connect``, ``lake-file``, ``npz`` and ``attach-file``
  (``structural._owner_sites``), which refuse them in ``src/`` where their owners live.
- ``row-objects``, frame rows turned into Python objects, in ``scripts/``: ``row_crossings``'
  crossings and conversions, which ``scripts/check_counts.py`` holds for ``src/``; its
  single-record reads are credited (``row_crossings.SINGLE_RECORD``).
- ``row-recurrence``, a Python row recurrence: a loop over a ``range`` in which a write of an
  array's element, indexed by the loop variable, takes its value from another element of the
  same array, directly or through a name the loop assigned from it on any path that reaches
  the write, a loop's next turn and one ``except*`` handler into the next included; an
  unpacked tuple pairs each target with its own value (a slice is a list's edit, and a write
  from its own element a fill, neither a recurrence).

Each fails closed: a call or loop it cannot tell apart is a site, never a pass. Every occurrence
is a site, two on one line included; a site is counted by its file, enclosing scope and form, so
it keeps its row while the lines above it move. A file is parsed once, and its script visitors
read the same tree.
"""

from __future__ import annotations

import ast
import re
import sys
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from functools import partial
from pathlib import Path
from typing import Any, Final

from devtools.architecture import row_crossings
from devtools.architecture.structural import (
    _children,
    _of,
    _owner_sites,
    _Walked,
    _walked,
    file_text,
    kept_fact,
    kept_facts,
)

CLASSES: Final = {
    "per-item": "per-item SQL or log call",
    "unowned-io": "codec or connection outside its owner",
    "row-objects": "rows as Python objects",
    "row-recurrence": "Python row recurrence",
}
"""Each class this module reads, by its key."""
CREDITED: Final = {
    "per-item": "executemany off DuckDB, the Host log's record_set, a loop over a literal"
    " statement list",
    "unowned-io": "the owner modules of structural's connect, lake-file, npz and attach-file kinds",
    "row-objects": "row_crossings.SINGLE_RECORD's single-record reads",
    "row-recurrence": "a loop whose element writes take no other element of the array they write",
}
"""What each class credits, as its refusal names it."""

_SQL_CALLS: Final = frozenset({"execute", "sql", "query"})
_DUCKDB_ONLY: Final = "src/alphalattice/foundation/market_data_ops/"
_EVENT_TYPE: Final = re.compile(r"[a-z_]+(?:\.[a-z_]+)+")
_BYPASS_KINDS: Final = frozenset({"connect", "lake-file", "npz", "attach-file"})
_DEFINITIONS: Final = (ast.FunctionDef, ast.AsyncFunctionDef)
_HOLDERS: Final = (*_DEFINITIONS, ast.Lambda, ast.ClassDef, ast.Module)


def _literal(node: ast.expr) -> bool:
    """A literal statement tuple: strings, plain or formatted, which nothing can grow."""
    return isinstance(node, ast.Tuple) and all(
        isinstance(item, ast.JoinedStr)
        or (isinstance(item, ast.Constant) and isinstance(item.value, str))
        for item in node.elts
    )


def _choices(iterable: ast.expr) -> Iterator[ast.expr]:
    """An iterable and, through a conditional choice, each iterable it may be."""
    if isinstance(iterable, ast.IfExp):
        yield from _choices(iterable.body)
        yield from _choices(iterable.orelse)
    else:
        yield iterable


def _fixed_names(nodes: list[ast.AST]) -> frozenset[str]:
    """The names this module binds once, alone, to a literal statement tuple, annotated or not:
    any other or second binding of the name, a chained or unpacked assignment included,
    withholds it."""
    bound: Counter[str] = Counter()
    literal: set[str] = set()
    for node in _of(nodes, ast.Assign, ast.AnnAssign, ast.Name, ast.arg):
        match node:
            case (
                ast.Assign(targets=[ast.Name(id=name)], value=value)
                | ast.AnnAssign(target=ast.Name(id=name), value=value)
            ) if value is not None and _literal(value):
                literal.add(name)  # plain or annotated (`NAME: Final = (...)`)
                bound[name] += 1
            case ast.Name(id=name, ctx=ast.Store() | ast.Del()):
                bound[name] += 1  # every other binding, its own counted above as well
            case ast.arg(arg=name):
                bound[name] += 1
    return frozenset(name for name in literal if bound[name] == 2)


def _fixed(iterable: ast.expr, names: frozenset[str]) -> bool:
    """A fixed statement list: a literal tuple, a name bound once to one, or a choice of them."""
    return all(
        (isinstance(choice, ast.Name) and choice.id in names) or _literal(choice)
        for choice in _choices(iterable)
    )


def _receiver(node: ast.expr) -> str:
    """The last name of a call's receiver (`port.log` is `log`), or empty."""
    match node:
        case ast.Name(id=name) | ast.Attribute(attr=name):
            return name
    return ""


def _helper(call: ast.Call) -> str | None:
    """The name a call reaches in this module: `name(...)`, or `self.name(...)` and
    `cls.name(...)` for a method."""
    match call.func:
        case ast.Name(id=name):
            return name
        case ast.Attribute(value=ast.Name(id="self" | "cls"), attr=name):
            return name
    return None


def _sql_helpers(module: _Walked) -> frozenset[str]:
    """This module's functions and methods that run SQL, in their own body or through another
    of them: by name, so a method of any class here is one."""
    calls = _of(module.nodes, ast.Call)
    if not any(isinstance(c.func, ast.Attribute) and c.func.attr in _SQL_CALLS for c in calls):
        return frozenset()
    reached: dict[str, list[ast.Call]] = {}  # each name's calls in the bodies defined under it
    for call in calls:
        part, holder = call, module.parents[call]
        while holder.__class__ not in _HOLDERS:
            part, holder = holder, module.parents[holder]
        # a nested definition runs elsewhere; a decorator or default is outside the body
        if isinstance(holder, _DEFINITIONS) and isinstance(part, ast.stmt):
            reached.setdefault(holder.name, []).append(call)
    helpers = {
        name
        for name, found in reached.items()
        if any(isinstance(c.func, ast.Attribute) and c.func.attr in _SQL_CALLS for c in found)
    }
    grown = True
    while grown:
        grown = False
        for name, found in reached.items():
            if name not in helpers and any(_helper(call) in helpers for call in found):
                helpers.add(name)
                grown = True
    return frozenset(helpers)


def _per_item(call: ast.Call, helpers: frozenset[str]) -> str | None:
    """The per-item form of one call, if it is one."""
    if (name := _helper(call)) is not None and name in helpers:
        return "sql helper in a loop"
    if not isinstance(call.func, ast.Attribute):
        return None
    method, receiver = call.func.attr, _receiver(call.func.value).lower()
    if method in _SQL_CALLS:
        return f"{method} in a loop"
    first = call.args[0] if call.args else None
    if (
        method == "record"
        and isinstance(first, ast.Constant)
        and isinstance(first.value, str)
        and _EVENT_TYPE.fullmatch(first.value)
    ):
        return "log record in a loop"
    if method == "append" and receiver.endswith("log"):
        return "log append in a loop"
    return None


Supply = dict[str, set[tuple[str, str]]]
"""Each name a loop assigned, with the array elements its value was read from."""


def _recurrence(node: ast.For) -> bool:
    """Whether a `for` over a `range` writes an element `a[...]`, indexed by the loop variable,
    from another element of `a` at a different index: read in the written value itself, or in
    a name the loop assigned earlier from such a read on any path that reaches the write. An
    unpacked tuple pairs each target with its own value."""
    if not (
        isinstance(node.target, ast.Name)
        and isinstance(node.iter, ast.Call)
        and isinstance(node.iter.func, ast.Name)
        and node.iter.func.id == "range"
    ):
        return False
    variable = node.target.id

    def element(child: ast.AST) -> tuple[str, str] | None:
        if (
            isinstance(child, ast.Subscript)
            and isinstance(child.value, ast.Name)
            and not isinstance(child.slice, ast.Slice)  # an edit of a list's run
            and any(isinstance(n, ast.Name) and n.id == variable for n in ast.walk(child.slice))
        ):
            return child.value.id, ast.unparse(child.slice)
        return None

    def sources(value: ast.AST, supply: Supply) -> set[tuple[str, str]]:
        found: set[tuple[str, str]] = set()
        for child in ast.walk(value):
            if isinstance(getattr(child, "ctx", None), ast.Load):
                if (read := element(child)) is not None:
                    found.add(read)
                elif isinstance(child, ast.Name):
                    found |= supply.get(child.id, set())
        return found

    def paired(
        target: ast.AST, value: ast.AST, supply: Supply
    ) -> Iterator[tuple[ast.AST, set[tuple[str, str]]]]:
        """Each written target with the reads that supply it: an unpacked tuple's element by
        element where the value is a tuple of the same shape, else every read of the value."""
        if isinstance(target, ast.Starred):
            target = target.value
        if isinstance(target, ast.Tuple | ast.List):
            parts = value.elts if isinstance(value, ast.Tuple | ast.List) else None
            if (
                parts is not None
                and len(parts) == len(target.elts)
                and not any(isinstance(part, ast.Starred) for part in (*parts, *target.elts))
            ):
                for one, part in zip(target.elts, parts, strict=True):
                    yield from paired(one, part, supply)
            else:
                for one in target.elts:
                    yield from paired(one, value, supply)
        else:
            yield target, sources(value, supply)

    def joined(*supplies: Supply) -> Supply:
        """The supply where paths meet: each name's reads on any of them."""
        out: Supply = {}
        for supply in supplies:
            for name, found in supply.items():
                out[name] = out.get(name, set()) | found
        return out

    def flow(statements: list[ast.stmt], supply: Supply, trail: list[Supply]) -> Supply:
        """The supply after `statements`, from `supply` before them, each supply on the way
        added to `trail` (where an exception may leave); raises _Recurrence at a write of an
        element from another of its array. Paths join where they meet: exclusive arms, an arm
        that may not run, and `except*` handlers, which may run in turn; a value carried into a
        later turn, of this loop or one inside it, is the earlier turn's element (`earlier`)."""
        supply = dict(supply)
        for statement in statements:
            match statement:
                case ast.Assign(targets=written, value=value):
                    pairs = [p for each in written for p in paired(each, value, supply)]
                case ast.AugAssign(target=one, value=value):
                    kept = supply.get(one.id, set()) if isinstance(one, ast.Name) else set()
                    pairs = [(one, sources(value, supply) | kept)]
                case ast.AnnAssign(target=one, value=value) if value is not None:
                    pairs = list(paired(one, value, supply))
                case ast.If(body=body, orelse=orelse):
                    supply = joined(flow(body, supply, trail), flow(orelse, supply, trail))
                    continue
                case (
                    ast.For(body=body, orelse=orelse)
                    | ast.AsyncFor(body=body, orelse=orelse)
                    | ast.While(body=body, orelse=orelse)
                ):
                    turned = joined(supply, flow(body, supply, trail))  # the turn rule carries on
                    supply = joined(turned, flow(orelse, turned, trail))
                    continue
                case ast.With(body=body) | ast.AsyncWith(body=body):
                    supply = flow(body, supply, trail)
                    continue
                case ast.Try(body=body, handlers=handlers, orelse=orelse, finalbody=final) | (
                    ast.TryStar(body=body, handlers=handlers, orelse=orelse, finalbody=final)
                ):
                    raised: list[Supply] = [supply]  # any point of the body may raise
                    tried = flow(body, supply, raised)
                    entry = joined(*raised)
                    caught = []
                    for handler in handlers:
                        done = flow(handler.body, entry, trail)
                        caught.append(done)
                        if isinstance(statement, ast.TryStar):  # the next may run after it
                            entry = joined(entry, done)
                    trail.extend(raised)
                    left = joined(flow(orelse, tried, trail), *caught, *raised)
                    supply = flow(final, left, trail)
                    continue
                case ast.Match(cases=cases):
                    supply = joined(supply, *(flow(case.body, supply, trail) for case in cases))
                    continue
                case _:
                    continue
            for written_to, found in pairs:
                if (write := element(written_to)) is not None:
                    if any(read[0] == write[0] and read != write for read in found):
                        raise _Recurrence
                elif isinstance(written_to, ast.Name):
                    supply[written_to.id] = found
            trail.append(dict(supply))
        return supply

    def earlier(supply: Supply) -> Supply:
        """A supply carried into the loop's next turn: each element read is the previous
        turn's, so another element than the one that turn writes."""
        mark = " of an earlier turn"
        return {
            name: {
                (array, index if index.endswith(mark) else index + mark) for array, index in found
            }
            for name, found in supply.items()
        }

    try:
        carried: Supply = {}
        while (turned := earlier(joined(carried, flow(node.body, carried, [])))) != carried:
            carried = turned
    except _Recurrence:
        return True
    return False


class _Recurrence(Exception):
    """A write found that takes another element of the array it writes."""


def _visited(module: _Walked) -> tuple[list[tuple[int, str, str, str]], dict[int, str]]:
    """One visit of a file: each of its per-item and row-recurrence occurrences, [line, class,
    form, scope], and each line's first scope. A node runs once per loop turn in a loop's body,
    else and `while` test, and in a comprehension's element, filters and later iterables,
    unless every iterable is a fixed list; never in a loop's own first iterable, nor in a
    definition the loop makes."""
    rows: list[tuple[int, str, str, str]] = []
    at_line: dict[int, str] = {}
    names, helpers = _fixed_names(module.nodes), _sql_helpers(module)

    def visit(node: ast.AST, scope: str, looped: bool) -> None:
        if (line := getattr(node, "lineno", None)) is not None:
            at_line.setdefault(line, scope)
        if looped and isinstance(node, ast.Call) and (form := _per_item(node, helpers)):
            rows.append((node.lineno, "per-item", form, scope))
        match node:
            case ast.FunctionDef() | ast.AsyncFunctionDef() | ast.ClassDef():
                inner = node.name if scope == "<module>" else f"{scope}.{node.name}"
                for child in _children(node):
                    visit(child, inner, False)
            case ast.Lambda():
                for child in _children(node):
                    visit(child, scope, False)
            case ast.For() | ast.AsyncFor():
                if isinstance(node, ast.For) and _recurrence(node):
                    rows.append((node.lineno, "row-recurrence", "a row recurrence", scope))
                turn = looped or not _fixed(node.iter, names)
                visit(node.target, scope, looped)
                visit(node.iter, scope, looped)
                for statement in (*node.body, *node.orelse):
                    visit(statement, scope, turn)
            case ast.While():
                for part in (node.test, *node.body, *node.orelse):
                    visit(part, scope, True)
            case ast.ListComp() | ast.SetComp() | ast.DictComp() | ast.GeneratorExp():
                generators = node.generators
                turn = looped or not all(_fixed(g.iter, names) for g in generators)
                visit(generators[0].iter, scope, looped)
                for generator in generators:
                    visit(generator.target, scope, looped)
                    for condition in generator.ifs:
                        visit(condition, scope, turn)
                for generator in generators[1:]:
                    visit(generator.iter, scope, turn)
                parts = [node.key, node.value] if isinstance(node, ast.DictComp) else [node.elt]
                for part in parts:
                    visit(part, scope, turn)
            case _:
                for child in _children(node):
                    visit(child, scope, looped)

    visit(module.tree, "<module>", False)
    return rows, at_line


def _names_executemany(node: ast.AST) -> bool:
    """Whether a node mentions ``executemany``: an attribute, an import under any name, the bare
    name or, for a ``getattr``, its text."""
    match node:
        case (
            ast.Attribute(attr="executemany")
            | ast.alias(name="executemany")
            | ast.Name(id="executemany")
            | ast.Constant(value="executemany")
        ):
            return True
    return False


def _rows(data: bytes, filename: str, module: str) -> list[list[Any]]:
    """One file's occurrences: [line, class, form, scope]; unowned-io and row-objects in
    scripts/ only. The file is parsed once; every visitor reads that tree."""
    text, read = file_text(data), _walked(data)
    tree = read.tree
    rows, at_line = _visited(read)
    if filename.startswith(_DUCKDB_ONLY):
        rows.extend(
            (node.lineno, "per-item", "executemany on DuckDB", at_line[node.lineno])
            for node in read.nodes
            if isinstance(node, ast.expr | ast.alias) and _names_executemany(node)
        )
    if filename.startswith("scripts/"):
        for line, kind, where in _owner_sites(data, module):
            if kind in _BYPASS_KINDS:
                rows.append((line, "unowned-io", kind, where))
        for finding in (
            *row_crossings.findings(filename, text, tree),
            *row_crossings.conversions(filename, text, tree),
        ):
            rows.append(
                (finding.line, "row-objects", finding.rule, at_line.get(finding.line, "<module>"))
            )
    return [list(row) for row in sorted(rows)]


def _valid(rows: Any) -> bool:
    return isinstance(rows, list) and all(
        isinstance(row, list)
        and len(row) == 4
        and type(row[0]) is int
        and all(isinstance(value, str) for value in row[1:])
        for row in rows
    )


def _occurrences(files: Iterable[tuple[str, bytes]]) -> Iterator[tuple[str, int, str, str, str]]:
    """Each file's occurrences, by its path relative to the tree's root and its bytes, kept by
    those bytes and versioned by every module that reads them: (path, line, class, form,
    scope)."""
    this = sys.modules[__name__]
    with kept_facts("storage-compute-v4", this, row_crossings):
        for relative, data in sorted(files):
            module = relative.removesuffix(".py").replace("/", ".")
            rows = kept_fact(
                this,
                f"storage-compute-v4:{module}",
                data,
                partial(_rows, filename=relative, module=module),
                _valid,
            )
            for line, kind, form, scope in rows:
                yield relative, line, kind, form, scope


def _facts(paths: tuple[Path, ...], root: Path) -> Iterator[tuple[str, int, str, str, str]]:
    """The occurrences of files on disk under ``root``."""
    return _occurrences((path.relative_to(root).as_posix(), path.read_bytes()) for path in paths)


def sites_in(files: Mapping[str, bytes]) -> dict[tuple[str, str, str, str], int]:
    """``storage_compute_sites`` of files given by their bytes (a tree read from Git), keyed by
    their paths relative to its root."""
    return dict(
        Counter(
            (path, scope, kind, form)
            for path, _line, kind, form, scope in _occurrences(files.items())
        )
    )


def storage_compute_violations(paths: tuple[Path, ...], *, root: Path) -> tuple[str, ...]:
    """Each occurrence, as its refusal names it: `path:line: storage_compute.<class>: form`."""
    return tuple(
        f"{path}:{line}: storage_compute.{kind}: {form}"
        for path, line, kind, form, _scope in _facts(paths, root)
    )


def storage_compute_sites(
    paths: tuple[Path, ...], *, root: Path
) -> dict[tuple[str, str, str, str], int]:
    """The occurrences counted by (path, scope, class, form): a baseline keyed by them holds a
    site while the lines above it move."""
    return dict(
        Counter((path, scope, kind, form) for path, _line, kind, form, scope in _facts(paths, root))
    )
