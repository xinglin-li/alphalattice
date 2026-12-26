"""Identity antipatterns the identity and verification audit names, each read from one file's
bytes with ast where a syntactic shape exists, and counted per ``path::rule`` by the commit's
count ratchet (scripts/check_counts.py), whose baseline only falls.

``equal-mint`` (E7): a second call of one digest (``MINTS``) with equal arguments in one
function's own body, no name they read rebound or mutated in between, and not on another arm of
one ``if`` or ``match``, on two different ``except`` handlers, on a ``try``'s ``else`` and one of
its handlers, nor after an ``if`` arm that holds the first and always returns or raises. A
``try`` body and its handler are never apart: a later statement in the body can raise after the
first mint. A stage digest (``stage_axis_digest``, ``stage_canonical_digest``) holds one per stage
and is no mint. Its limit: equal values reached through different names, or a mapping whose
removals leave it equal, are not seen here.

``unsealed-copy`` (E1, E3): a whole-file copy (``shutil``'s copies, the Data layer's
``copy_body`` or ``stage_body_copy``, or ``write_bytes`` of a ``read_bytes``) whose own
destination no later seal record in the function names (``structural._SEAL_RECORDS`` by its path,
or ``record_file_fact`` with a literal ``written=True``), and which passes no ``sealed`` or
``equal_to_digest`` itself.

``unsealed-publication`` (E9): a placement the owner bypass's seal reading finds unrecorded
(``structural._owner_sites``' ``unrecorded-seal``: each destination paired with its own record),
read also in a function that holds a digest it did not take there (``publications``); the seal's
own owners (``structural.bypass_owner``) are credited as the owner bypass credits them.

``path-keyed-proof`` (E4): a module-level mapping (``MAPPING_TYPES``, by annotation or a
subscripted constructor) whose key type names a path and whose value type names a proof
(``PROOF_VALUES``). Its limit: a proof keyed by a path's text (``str``) is not seen.

A file that does not parse is one ``unreadable`` finding, never judged clean. A file outside
``src/alphalattice`` counts only ``TOOL_KINDS``: an in-memory repeat costs the same anywhere,
while a tool's own copies and files have no product seal owner to carry.
"""

from __future__ import annotations

import ast
import itertools
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

from devtools.architecture.structural import (
    _BYTE_DIGESTS,
    _SEAL_RECORDS,
    _argument,
    _children,
    _of,
    _owner_sites,
    _walked,
    bypass_owner,
    kept_fact,
)

KINDS: Final[Mapping[str, tuple[str, str]]] = {
    "equal-mint": (
        "E7",
        "digest the value once and reuse it, or mint it through a stage digest "
        "(stage_axis_digest, stage_canonical_digest), which holds one per stage",
    ),
    "unsealed-copy": (
        "E1",
        "copy through link_body with the source's digest, or record the copy's own seal "
        "(record_sealed on its destination)",
    ),
    "unsealed-publication": (
        "E9",
        "place the bytes with write_sealed_file, or record the placed file's seal with "
        "record_sealed",
    ),
    "path-keyed-proof": (
        "E4",
        "key the proof by its bytes' digest or native identity (verified_bytes), never by a path",
    ),
    "unreadable": ("E0", "make the file parse: an unreadable file is never judged clean"),
}
"""Each kind: its class in the audit and the credited form that repairs it."""

TOOL_KINDS: Final = frozenset({"equal-mint", "unreadable"})
MINTS: Final = frozenset(
    {*_BYTE_DIGESTS, "canonical_hash", "canonical_digest", "sha256", "sha1", "md5", "blake3"}
    | {"xxh3_128_hexdigest", "change_xxh3_128_hex"}
)
MAPPING_TYPES: Final = frozenset(
    {"dict", "Dict", "BoundedMemo", "OrderedDict", "WeakValueDictionary", "MutableMapping"}
    | {"Mapping", "defaultdict", "ContextVar"}
)
PROOF_VALUES: Final = re.compile(r"Stamp|Seal|Trust|Digest|Proof|Verified|Canonical|Observation")
_PATH_TYPES = frozenset({"Path", "PurePath", "PathLike"})
_REBINDS = frozenset(
    {"append", "extend", "insert", "pop", "popitem", "remove", "clear", "update", "setdefault"}
    | {"add", "discard", "sort", "reverse", "write", "seek"}
)
_COPIES = frozenset({"copy", "copy2", "copyfile", "copyfileobj"})
_BODY_COPIES: Final[Mapping[str, str]] = {"copy_body": "target", "stage_body_copy": "staged"}
"""The Data layer's body copies, each by the name of its destination parameter."""
_SEAL_ARGUMENTS = frozenset({"sealed", "equal_to_digest"})
_OWNER_PLACERS = frozenset({"replace_with_retry", "replace_durably", "atomic_write"})
"""The files owners' placing calls the seal reading takes by name (``structural._placed``)."""
_DIGEST_WORDS = (b"blake3", b"digest", b"hash")
"""A word every digest the seal reading takes holds (``structural._SEALS``, ``_DIGEST_HOLDER``,
``_LOGICAL_DIGESTS``)."""


def _may_place_by_digest(nodes: list[ast.AST], data: bytes) -> bool:
    """Whether a module can hold an E9 site: a digest word in its bytes and a call the seal
    reading (``structural._placed``) may take for a placement. That is an owner placer called or
    imported under any name, any import from ``os``, a ``replace`` or ``rename`` on a name bound to
    ``os`` (``import os as system``, or ``os`` itself bound by ``import os.path``), or a
    one-argument ``replace`` or ``rename`` as the AST reads
    it (``replace(target,)`` included). It only skips a module whose calls the owner cannot read
    as a placement, so it changes no count; a two-argument ``str.replace`` places nothing."""
    if not any(word in data for word in _DIGEST_WORDS):
        return False
    os_names: set[str] = set()
    for node in _of(nodes, ast.Import, ast.ImportFrom):
        if isinstance(node, ast.Import):
            os_names |= {  # import os, os.path or os.path as p all bind a name to look at
                alias.asname or "os" for alias in node.names if alias.name.partition(".")[0] == "os"
            }
        elif isinstance(node, ast.ImportFrom) and (
            node.module == "os" or any(alias.name in _OWNER_PLACERS for alias in node.names)
        ):
            return True
    for node in _of(nodes, ast.Call):
        name, func = _called(node), node.func
        if name in _OWNER_PLACERS:
            return True
        if (
            name in {"replace", "rename"}
            and isinstance(func, ast.Attribute)
            and (
                (len(node.args) == 1 and not node.keywords)
                or getattr(func.value, "id", None) in os_names
            )
        ):
            return True
    return False


@dataclass(frozen=True)
class Finding:
    """One identity antipattern: where, and its rule ``Class.kind[scope]@owner``."""

    path: str
    line: int
    rule: str

    @property
    def message(self) -> str:
        kind = self.rule.partition(".")[2].partition("[")[0]
        return f"identity antipattern {kind}; {KINDS[kind][1]}"


def _called(node: ast.AST) -> str:
    func = getattr(node, "func", None)
    return getattr(func, "attr", None) or getattr(func, "id", None) or ""


def _position(node: ast.AST) -> tuple[int, int]:
    return getattr(node, "lineno", 0), getattr(node, "col_offset", 0)


_HOLDERS: Final = (
    *(ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda),
    *(ast.ClassDef, ast.Module),
)
"""What holds code of its own: a call belongs to the nearest of these around it."""


def _own(function: ast.AST) -> list[ast.AST]:
    out, stack = [], _children(function)
    while stack:
        node = stack.pop()
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda | ast.ClassDef):
            continue
        out.append(node)
        stack += _children(node)
    return out


def _field(parent: ast.AST, child: ast.AST) -> str | None:
    for name in parent._fields:
        value = getattr(parent, name, None)
        if value is child or (isinstance(value, list) and any(v is child for v in value)):
            return name
    return None


def _ends(statements: list[ast.stmt]) -> bool:
    return bool(statements) and isinstance(statements[-1], ast.Return | ast.Raise)


def _apart(first: ast.AST, second: ast.AST, parents: Mapping[ast.AST, ast.AST]) -> bool:
    """Whether two calls never both run, as the syntax proves it (the module's E7 credits)."""
    chain: dict[int, ast.AST] = {}
    node = first
    while (parent := parents.get(node)) is not None:
        chain[id(parent)] = node
        node = parent
    node = second
    while (parent := parents.get(node)) is not None:
        if id(parent) in chain:
            held = chain[id(parent)]
            arms = {_field(parent, held), _field(parent, node)}
            if isinstance(parent, ast.If | ast.IfExp):
                return len(arms) == 2 and "test" not in arms
            if isinstance(parent, ast.Match):
                return arms == {"cases"}
            if isinstance(parent, ast.Try):  # one except handler runs, or the else
                return arms in ({"handlers"}, {"handlers", "orelse"})
            if isinstance(parent, ast.TryStar):  # one exception group can run every except*
                return arms == {"handlers", "orelse"}
            return (
                isinstance(held, ast.If)
                and len(arms) == 1
                and any(
                    _ends(arm) and any(first is n for statement in arm for n in ast.walk(statement))
                    for arm in (held.body, held.orelse)
                )
            )
        node = parent
    return False


def _changed(names: set[str], between: list[ast.AST]) -> bool:
    for node in between:
        target = getattr(node, "value", None)
        if (
            (
                isinstance(node, ast.Name)
                and node.id in names
                and isinstance(node.ctx, ast.Store | ast.Del)
            )
            or (
                isinstance(node, ast.Subscript | ast.Attribute)
                and isinstance(node.ctx, ast.Store | ast.Del)
                and isinstance(target, ast.Name)
                and target.id in names
            )
            or (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in _REBINDS
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id in names
            )
        ):
            return True
    return False


def _copy_destination(call: ast.Call) -> ast.AST | None:
    """The file a whole-file copy writes, or None for a call that copies none."""
    name, func = _called(call), call.func
    if (
        name in _COPIES
        and isinstance(func, ast.Attribute)
        and getattr(func.value, "id", "") == "shutil"
    ):
        return _argument(call, 1, "fdst" if name == "copyfileobj" else "dst")
    if name in _BODY_COPIES:
        return _argument(call, 1, _BODY_COPIES[name])
    if name == "write_bytes" and call.args and _called(call.args[0]) == "read_bytes":
        return getattr(func, "value", None)
    return None


def _sealed_by(call: ast.Call) -> ast.AST | None:
    """The path a seal record names, or None for a call that records none."""
    if _called(call) in _SEAL_RECORDS or (
        _called(call) == "record_file_fact"
        and any(
            k.arg == "written" and isinstance(k.value, ast.Constant) and k.value.value is True
            for k in call.keywords
        )
    ):
        return _argument(call, 0, "path")
    return None


def sites(data: bytes, module: str = "", *, product: bool = True) -> list[list[Any]]:
    """One module's identity antipatterns from its bytes: [line, kind, scope] (the module's
    docstring names each kind's shape and credits); outside the ``product``, only
    ``TOOL_KINDS``."""
    try:
        tree, nodes, parents, scopes = _walked(data)
    except (SyntaxError, UnicodeDecodeError, ValueError):
        return [[0, "unreadable", "<module>"]]
    found: list[list[Any]] = []
    owned: dict[ast.AST, list[ast.Call]] = {}  # each definition's own calls
    for call in _of(nodes, ast.Call):
        holder = parents[call]
        while holder.__class__ not in _HOLDERS:
            holder = parents[holder]
        owned.setdefault(holder, []).append(call)
    for function, calls in owned.items():
        if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef) or not any(
            _called(call) in MINTS or _copy_destination(call) is not None for call in calls
        ):
            continue  # neither a mint nor a copy: nothing here to repeat or leave unsealed
        body = _own(function)
        where = f"{scopes[function]}.{function.name}".removeprefix("<module>.")
        calls.sort(key=_position)
        minted: dict[str, list[ast.Call]] = {}
        for call in calls:
            if _called(call) in MINTS and (call.args or call.keywords):
                arguments = [*call.args, *(k.value for k in call.keywords)]
                key = ast.dump(ast.Tuple(elts=arguments, ctx=ast.Load()))
                minted.setdefault(
                    f"{_called(call)}{key}{[k.arg for k in call.keywords]}", []
                ).append(call)
        for repeats in minted.values():
            for first, second in itertools.pairwise(repeats):
                if any(second is n for n in ast.walk(first)):
                    continue
                read = {
                    n.id
                    for argument in [*first.args, *(k.value for k in first.keywords)]
                    for n in ast.walk(argument)
                    if isinstance(n, ast.Name)
                }
                between = [n for n in body if _position(first) < _position(n) < _position(second)]
                if not _changed(read, between) and not _apart(first, second, parents):
                    found.append([second.lineno, "equal-mint", where])
        for index, call in enumerate(calls if product else ()):
            destination = _copy_destination(call)
            if destination is None or any(
                k.arg in _SEAL_ARGUMENTS
                and not (isinstance(k.value, ast.Constant) and k.value.value is None)
                for k in call.keywords
            ):
                continue
            named = ast.unparse(destination)
            if not any(
                (sealed := _sealed_by(later)) is not None and ast.unparse(sealed) == named
                for later in calls[index + 1 :]
            ):
                found.append([call.lineno, "unsealed-copy", where])
    if product and _may_place_by_digest(nodes, data):
        found.extend(
            [line, "unsealed-publication", scope]
            for line, kind, scope in _owner_sites(data, module, publications=True)
            if kind == "unrecorded-seal" and not bypass_owner(kind, module, scope)
        )

    def mapping(annotation: ast.AST | None) -> tuple[ast.AST, ast.AST | None] | None:
        if isinstance(annotation, ast.BinOp):
            return mapping(annotation.left) or mapping(annotation.right)
        if not isinstance(annotation, ast.Subscript):
            return None
        head = getattr(annotation.value, "attr", None) or getattr(annotation.value, "id", "")
        if head not in MAPPING_TYPES:
            return None
        part = annotation.slice
        parts = part.elts if isinstance(part, ast.Tuple) else [part]
        if head == "ContextVar":
            return mapping(parts[0])
        return parts[0], parts[1] if len(parts) > 1 else None

    for statement in tree.body if product else ():
        typed = mapping(statement.annotation) if isinstance(statement, ast.AnnAssign) else None
        value = getattr(statement, "value", None)
        if typed is None and isinstance(value, ast.Call) and isinstance(value.func, ast.Subscript):
            typed = mapping(value.func)
        if typed is None or typed[1] is None:
            continue
        held_key, proof = typed[0], typed[1]
        pathed = any(
            getattr(n, "id", None) in _PATH_TYPES or getattr(n, "attr", None) in _PATH_TYPES
            for n in ast.walk(held_key)
        )
        if pathed and PROOF_VALUES.search(ast.unparse(proof)):
            found.append([statement.lineno, "path-keyed-proof", "<module>"])
    return sorted(found)


def findings(path: str, text: str) -> list[Finding]:
    """Each identity antipattern in one Python source at its tracked ``path``, its rule
    ``Class.kind[scope]@owner`` (its package, ``alphalattice.<area>.<package>``; a script's
    folder); a
    file outside ``src/alphalattice`` counts only ``TOOL_KINDS``."""
    dotted = path.removeprefix("src/").removesuffix(".py").replace("/", ".")
    product = path.startswith("src/alphalattice/")
    parts = dotted.split(".")  # alphalattice.<area>.<package>: the package that owns it
    owner = parts[2] if product and len(parts) > 3 else path.rpartition("/")[0]
    return [
        Finding(path, line, f"{KINDS[kind][0]}.{kind}[{scope}]@{owner}")
        for line, kind, scope in kept_fact(
            sys.modules[__name__],
            f"sites:{dotted}",  # a module's imports resolve its placements: keyed by its name
            text.encode("utf-8"),
            lambda data: sites(data, dotted, product=product),
            lambda value: isinstance(value, list),
        )
        if product or kind in TOOL_KINDS
    ]
