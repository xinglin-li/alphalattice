"""The tests that read original data, and the Large rules that keep them out of the merge stage.

Original data is a QA copy, the QA evidence roots, the original research inputs, or a workspace
built from them: every root the tracked evidence-roots declaration declares (its owner is
devtools.architecture.evidence_roots), or one a local override names. A
test reaches one through the `evidence_roots` fixture, `resolve_evidence_root`, `EvidenceRoots`,
the `real_evidence` mark, the override's variable or file (by name or path), or a declared root's
name or environment key, in its own body, decorators, parameters or module's `pytestmark`, or
through a module-level name, a fixture it requests (as a parameter or by `usefixtures` on it, its
class or its module) or a helper function that reaches one, followed to a fixpoint.

Every id such a test can be collected under, the bare node and each parameter id, is kept out of
the merge stage by the Large rule collection resolves for it (`sizes._rule`, the longest matching
pattern). A test that keeps original data runs only in the
nightly (nightly_only) and names in `original_data` the one reason that keeps it: an upgrade or
restore replay of a 0.2.7 workspace on its QA copy. A test its area still decides (`deciding`) may
be release_only and name no reason until it is decided.
"""

import ast
import json
import re
from collections.abc import Callable, Iterable
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

from devtools.testing.sizes import _rule, defaults_owner

REASONS = frozenset({"upgrade replay", "restore replay"})
"""The reasons a test keeps original data: a 0.2.7 workspace's upgrade or restore, replayed on its
QA copy."""
CONTRACTS = frozenset({"nightly_only", "release_only"})
READERS = frozenset(
    {
        "evidence_roots",
        "resolve_evidence_root",
        "EvidenceRoots",
        "real_evidence",
        "ALPHALATTICE_EVIDENCE_ROOTS",
        "evidence-roots.local.json",
    }
)
"""The names a test reaches a declared root through, the local override's included."""
type Function = ast.FunctionDef | ast.AsyncFunctionDef


def _read(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(f"original_data.unreadable: {path}: {error}") from error


def _registry(path: Path, key: str, read: Any = None) -> Any:
    try:
        return (_read(path) if read is None else read)[key]
    except KeyError as error:
        raise ValueError(f"original_data.unreadable: {path}: {error}") from error


def markers(root: Path) -> frozenset[str]:
    """Every declared root's name and environment key, and the reader names; an unreadable
    declaration is refused by name."""
    declared = _registry(root / "config" / "evidence-roots.json", "roots")  # as its owner spells it
    keys = {row["environment_key"] for row in declared.values() if row.get("environment_key")}
    return frozenset({*declared, *keys, *READERS})


def large(root: Path) -> tuple[list[dict[str, Any]], Callable[[str], str]]:
    """The Large rules and a node's defaults owner (sizes.defaults_owner), which each refusal names
    so the row a writer adds takes it, from one read of the size registry; an unreadable registry
    is refused by name."""
    path = root / "config/registries/test-sizes.json"
    read = _read(path)
    rules = _registry(path, "large", read)
    if not isinstance(rules, list) or not all(
        isinstance(rule, dict) and isinstance(rule.get("pattern"), str) for rule in rules
    ):
        raise ValueError(f"original_data.unreadable: {path}: not a list of rules")
    return rules, lambda node: defaults_owner(node, {"defaults": _registry(path, "defaults", read)})


def _names(node: ast.AST) -> set[str]:
    """The identifiers, parameters (the fixtures a function requests), attributes (the helpers it
    calls through a module) and strings a node holds."""
    found: set[str] = set()
    for child in ast.walk(node):
        if isinstance(child, ast.Name):
            found.add(child.id)
        elif isinstance(child, ast.arg):
            found.add(child.arg)
        elif isinstance(child, ast.Attribute):
            found.add(child.attr)
        elif isinstance(child, ast.Constant) and isinstance(child.value, str):
            found |= {child.value, re.split(r"[\\/]", child.value)[-1]}  # a path, by its file too
    return found


def _uses(marks: Iterable[ast.expr]) -> set[str]:
    """The fixtures `pytest.mark.usefixtures` requests by name among `marks`."""
    return {
        argument.value
        for mark in marks
        for call in ast.walk(mark)
        if isinstance(call, ast.Call) and ast.unparse(call.func).endswith("usefixtures")
        for argument in call.args
        if isinstance(argument, ast.Constant) and isinstance(argument.value, str)
    }


def _functions(tree: ast.Module) -> Iterable[tuple[str, Function, list[ast.expr]]]:
    """Each module-level function and each class's method, by its node-id suffix, with its
    class's decorators."""
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            yield node.name, node, []
        elif isinstance(node, ast.ClassDef):
            for method in node.body:
                if isinstance(method, ast.FunctionDef | ast.AsyncFunctionDef):
                    yield f"{node.name}::{method.name}", method, node.decorator_list


def _fixture(function: Function) -> bool:
    """Whether a decorator declares it a fixture (`fixture`, `pytest.fixture(...)`); a
    `usefixtures` mark requests one."""
    return any(
        ast.unparse(getattr(decorator, "func", decorator)).rpartition(".")[2] == "fixture"
        for decorator in function.decorator_list
    )


def _module(name: str) -> str:
    """A dotted module name as its file under the root: `tests.x.y` -> tests/x/y.py."""
    return name.replace(".", "/") + ".py"


def _calls(relative: str, tree: ast.Module, function: Function) -> set[tuple[str, str]]:
    """The functions `function` calls, by their module file and name: one defined in its own
    module, imported from a module by name, or reached through an imported module's alias."""
    local = {name for name, *_ in _functions(tree) if "::" not in name}
    imported: dict[str, tuple[str, str]] = {}
    aliases: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for alias in node.names:
                imported[alias.asname or alias.name] = (_module(node.module), alias.name)
                aliases[alias.asname or alias.name] = _module(f"{node.module}.{alias.name}")
        elif isinstance(node, ast.Import):
            for alias in node.names:
                aliases[alias.asname or alias.name] = _module(alias.name)
    called: set[tuple[str, str]] = set()
    for child in ast.walk(function):
        if not isinstance(child, ast.Call):
            continue
        callee = child.func
        if isinstance(callee, ast.Name) and callee.id in local:
            called.add((relative, callee.id))
        elif isinstance(callee, ast.Name) and callee.id in imported:
            called.add(imported[callee.id])
        elif (
            isinstance(callee, ast.Attribute)
            and isinstance(callee.value, ast.Name)
            and callee.value.id in aliases
        ):
            called.add((aliases[callee.value.id], callee.attr))
    return called


def parsed(root: Path, paths: Iterable[Path]) -> dict[str, ast.Module]:
    """Each test file's syntax tree, by its path under `root`: read and parsed once for every
    guard that walks the tree."""
    return {
        path.relative_to(root).as_posix(): ast.parse(
            path.read_text(encoding="utf-8"), filename=str(path)
        )
        for path in paths
    }


def readers(
    root: Path, paths: Iterable[Path], *, trees: dict[str, ast.Module] | None = None
) -> set[str]:
    """The node ids (one per test function) of the tests in `paths` that reach original data:
    directly, through a module-level name, a fixture it requests (pytest resolves fixtures by
    name) or a helper it calls (resolved by its import), followed to a fixpoint."""
    marks = markers(root)
    nodes: dict[tuple[str, str], tuple[set[str], set[str], set[tuple[str, str]], bool]] = {}
    marked: set[str] = set()
    for relative, tree in (parsed(root, paths) if trees is None else trees).items():
        bound = {  # module-level names whose value reaches a declared root
            target.id
            for node in tree.body
            if isinstance(node, ast.Assign) and _names(node.value) & marks
            for target in node.targets
            if isinstance(target, ast.Name)
        }
        pytestmark = [
            node.value
            for node in tree.body
            if isinstance(node, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in node.targets)
        ]
        if any(_names(mark) & (marks | bound) for mark in pytestmark):
            marked.add(relative)
        for name, function, owner in _functions(tree):
            direct = bool(_names(function) & (marks | bound))
            requested = {arg.arg for arg in function.args.args}
            requested |= _uses([*function.decorator_list, *owner, *pytestmark])
            nodes[(relative, name)] = (
                requested,
                {name} if _fixture(function) else set(),
                _calls(relative, tree, function),
                direct,
            )
    reaching = {key for key, (*_, direct) in nodes.items() if direct}
    size = -1
    while size != len(reaching):  # grows by at least one node a pass, so ends within len(nodes)
        size = len(reaching)  # a fixture or helper reaches when it reads a marker or uses one
        fixtures = {"evidence_roots", *(name for key in reaching for name in nodes[key][1])}
        reaching |= {
            key
            for key, (requested, _, called, _) in nodes.items()
            if requested & fixtures or called & reaching
        }
    return {
        f"{relative}::{name}"
        for relative, name in nodes
        if name.rpartition("::")[2].startswith("test")
        and not nodes[(relative, name)][1]
        and ((relative, name) in reaching or relative in marked)
    }


def _glob(pattern: str) -> list[str]:
    """A pattern's fnmatch tokens: `*`, `?`, a closed bracket class or one literal character."""
    tokens, at = [], 0
    while at < len(pattern):
        end = at + 1
        if pattern[at] == "[":
            end += pattern[end : end + 1] == "!"
            end += pattern[end : end + 1] == "]"
            end = pattern.find("]", end) + 1 or at + 1
        tokens.append(pattern[at:end])
        at = end
    return tokens


def _star(tokens: list[str], states: set[int]) -> set[int]:
    """`states`, with each state a run of `*` there may match nothing to."""
    grown = set(states)
    for at in states:
        while at < len(tokens) and tokens[at] == "*":
            at += 1
            grown.add(at)
    return grown


def _ids(pattern: str, node: str) -> tuple[bool, bool]:
    """Whether `pattern` matches some parameter id `node[...]`, and whether it matches every one:
    the pattern is run over `node[` and its remaining tokens must end the id with `]`."""
    tokens = _glob(pattern)
    states = _star(tokens, {0})
    for char in node + "[":
        live = [at for at in states if at < len(tokens) and fnmatchcase(char, tokens[at])]
        states = _star(tokens, {at + (tokens[at] != "*") for at in live})
    tails = [tokens[at:] for at in states if at < len(tokens)]
    some = any(fnmatchcase("]", tail[-1]) for tail in tails)
    every = any(
        set(tail) == {"*"} or (set(tail[:-1]) == {"*"} and fnmatchcase("]", tail[-1]))
        for tail in tails
    )
    return some, every


def _effective(node: str, rules: list[dict[str, Any]]) -> list[dict[str, Any] | None]:
    """Every Large rule collection can resolve for one of `node`'s ids; None for an id with none.
    The bare node's is `_rule`'s. A parameter id's is the longest pattern matching it: a rule
    matching every id, or one at least as long matching some id."""
    found: list[dict[str, Any] | None] = [_rule(node, rules)]
    ids = [(rule, *_ids(str(rule["pattern"]), node)) for rule in rules]
    width = max((len(rule["pattern"]) for rule, _, every in ids if every), default=0)
    found += [rule for rule, some, _ in ids if some and len(rule["pattern"]) >= width]
    return found if width else [*found, None]


def unentered(root: Path, nodes: Iterable[str], deciding: frozenset[str]) -> list[str]:
    """Each node with an id no nightly_only or release_only Large rule keeps out of the merge
    stage, and each one not in `deciding` with an id whose rule is not nightly_only with a reason
    that keeps original data."""
    rules, owner = large(root)
    refused = []
    for node in sorted(nodes):
        cases = _effective(node, rules)
        if any(rule is None or rule.get("size_contract") not in CONTRACTS for rule in cases):
            refused.append(
                f"{node}: a case has no nightly_only or release_only Large rule; "
                f"add a nightly_only Large rule with owner {owner(node)}"
            )
        elif node not in deciding and not all(
            rule is not None
            and rule.get("size_contract") == "nightly_only"
            and rule.get("original_data") in REASONS
            for rule in cases
        ):
            refused.append(
                f"{node}: kept, it needs a nightly_only rule naming an original_data reason, "
                f"with owner {owner(node)}"
            )
    return refused


LARGER = frozenset({"sufficient_universe", "SUFFICIENT_SYMBOLS", "SUFFICIENT_SCALE"})
"""The names of a test data set larger than the optimal development set (testing.md)."""
_ALONE = frozenset({"calendar_sessions", "ROW_CAP"})
"""A larger set's members that select no build on their own: its calendar and its row cap."""


def _selecting(expr: ast.AST, chosen: frozenset[int] = frozenset()) -> set[str]:
    """The whole names `expr` selects a build with: none under a comparison, none read only
    through a calendar or row cap, none in a part its caller chooses (`chosen`, by node id)."""
    found: set[str] = set()
    todo = [expr]
    while todo:
        node = todo.pop()
        if (
            id(node) in chosen
            or isinstance(node, ast.Compare)
            or (isinstance(node, ast.Attribute) and node.attr in _ALONE)
        ):
            continue
        if isinstance(node, ast.Name):
            found.add(node.id)
        elif isinstance(node, ast.Attribute):
            found.add(node.attr)
        todo.extend(ast.iter_child_nodes(node))
    return found


def _imported(tree: ast.Module) -> dict[str, tuple[str, str]]:
    """Each name a module imports from another by name: its alias -> (module file, name)."""
    return {
        alias.asname or alias.name: (_module(node.module), alias.name)
        for node in tree.body
        if isinstance(node, ast.ImportFrom) and node.module and not node.level
        for alias in node.names
    }


def _bound(trees: dict[str, ast.Module]) -> dict[str, set[str]]:
    """Each module's module-level names bound to a larger set, followed through imports by name,
    to a fixpoint (golden_variants.FACTOR_SCALE is the sufficient set's standard)."""
    bound: dict[str, set[str]] = {relative: set() for relative in trees}
    grew = True
    while grew:  # adds at least one name a pass, so ends within the modules' names
        grew = False
        for relative, tree in trees.items():
            have = (
                LARGER
                | bound[relative]
                | {
                    alias
                    for alias, key in _imported(tree).items()
                    if key[1] in bound.get(key[0], ())
                }
            )
            reexported = have - LARGER - bound[relative]  # imported by name: its importers see it
            if reexported:
                bound[relative] |= reexported
                grew = True
            for node in tree.body:
                if isinstance(node, ast.Assign) and _selecting(node.value) & have:
                    for target in node.targets:
                        if isinstance(target, ast.Name) and target.id not in bound[relative]:
                            bound[relative].add(target.id)
                            grew = True
    return bound


def _build_site(function: Function, have: frozenset[str] | set[str]) -> tuple[int | None, set[str]]:
    """The line of `function`'s first call whose argument selects a larger set, through its local
    names, and the parameters whose true value selects one. A branch whose test names the set (a
    comparison, a membership) or reads one of the function's parameters runs only as its caller
    chose, so it selects nothing here: a caller passing that parameter a true value selects it."""
    parameters = {arg.arg for arg in (*function.args.args, *function.args.kwonlyargs)}
    selected, flags = set(), set()
    for node in ast.walk(function):
        if not isinstance(node, ast.If | ast.IfExp):
            continue
        tested = {name.id for name in ast.walk(node.test) if isinstance(name, ast.Name)}
        if tested & (have | parameters):
            body = node.body if isinstance(node, ast.If) else [node.body]
            if not tested & have and any(_selecting(part) & have for part in body):
                flags |= tested & parameters
            selected |= {id(child) for part in (node.test, *body) for child in ast.walk(part)}
    chosen = frozenset(selected)
    kept = [node for node in ast.walk(function) if id(node) not in chosen]
    local = set(have)
    for node in kept:
        if isinstance(node, ast.Assign) and _selecting(node.value, chosen) & local:
            local |= {target.id for target in node.targets if isinstance(target, ast.Name)}
    for node in kept:
        if isinstance(node, ast.Call) and any(
            _selecting(argument, chosen) & local
            for argument in (*node.args, *(keyword.value for keyword in node.keywords))
        ):
            return node.lineno, flags
    return None, flags


def _flag_site(function: Function, flagged: dict[str, set[str]]) -> int | None:
    """The line of `function`'s first call passing a true constant to a parameter whose true
    value selects a larger set in the called function, named as `function`'s module sees it."""
    for node in ast.walk(function):
        if isinstance(node, ast.Call):
            callee = ast.unparse(node.func).rpartition(".")[2]
            for keyword in node.keywords:
                value = keyword.value
                if keyword.arg in flagged.get(callee, ()) and (
                    isinstance(value, ast.Constant) and value.value
                ):
                    return node.lineno
    return None


def _parametrized(marks: Iterable[ast.expr]) -> set[str]:
    """The names `marks` parametrize: a direct one shadows its fixture through the test's
    closure, and an indirect one given only "development" is the optimal set."""
    names: set[str] = set()
    for mark in marks:
        if not (isinstance(mark, ast.Call) and ast.unparse(mark.func).endswith("parametrize")):
            continue
        if not mark.args:
            continue
        first = mark.args[0]
        named = (
            {part.strip() for part in first.value.split(",")}
            if isinstance(first, ast.Constant) and isinstance(first.value, str)
            else {e.value for e in getattr(first, "elts", []) if isinstance(e, ast.Constant)}
        )
        indirect = next((k.value for k in mark.keywords if k.arg == "indirect"), None)
        values = mark.args[1] if len(mark.args) > 1 else None
        development = (
            isinstance(values, ast.List | ast.Tuple)
            and bool(values.elts)
            and all(
                isinstance(value, ast.Constant) and value.value == "development"
                for value in values.elts
            )
        )
        direct = indirect is None or (isinstance(indirect, ast.Constant) and not indirect.value)
        if direct or development:
            names |= {str(name) for name in named}
    return names


def larger(
    root: Path, paths: Iterable[Path], *, trees: dict[str, ast.Module] | None = None
) -> tuple[dict[str, str], dict[str, str]]:
    """Each test in `paths` that builds a set larger than the optimal development set, with the
    site that selects it, and each one that reaches a fixture by a non-literal name, which reads
    unknown and is never credited, as does a literal lookup that resolves to no fixture. A test
    reaches a fixture the way pytest resolves it, a literal `getfixturevalue` included: its own
    module, then each conftest above it, by definition or import; a fixture's requests resolve
    in that test's scope, and a name the test parametrizes is never the fixture. A helper is
    followed by its import; its parameters are its caller's arguments, never a request."""
    trees = parsed(root, paths) if trees is None else trees
    bound = _bound(trees)
    nodes: dict[
        tuple[str, str],
        tuple[set[str], bool, set[tuple[str, str]], str | None, bool, set[str]],
    ] = {}
    exported: dict[str, dict[str, tuple[str, str]]] = {}
    lookups: dict[tuple[str, str], set[str]] = {}
    flags: dict[tuple[str, str], set[str]] = {}
    sites: dict[tuple[str, str], int | None] = {}
    for relative, tree in trees.items():
        have = (
            LARGER
            | bound[relative]
            | {alias for alias, key in _imported(tree).items() if key[1] in bound.get(key[0], ())}
        )
        for name, function, _ in _functions(tree):
            sites[(relative, name)], found = _build_site(function, have)
            if found:
                flags[(relative, name)] = found
    for relative, tree in trees.items():
        seen_as = {name: (relative, name) for name, *_ in _functions(tree) if "::" not in name}
        seen_as |= _imported(tree)
        flagged = {alias: flags[key] for alias, key in seen_as.items() if key in flags}
        for name, function, owner in _functions(tree):
            marks = [*function.decorator_list, *owner]
            fixture, test = _fixture(function), name.rpartition("::")[2].startswith("test")
            shadow = _parametrized(marks)
            requested = {arg.arg for arg in function.args.args} if fixture or test else set()
            line = sites[(relative, name)] or _flag_site(function, flagged)
            looked_up = {
                call.args[0].value
                for call in ast.walk(function)
                if isinstance(call, ast.Call)
                and ast.unparse(call.func).endswith("getfixturevalue")
                and call.args
                and isinstance(call.args[0], ast.Constant)
                and isinstance(call.args[0].value, str)
            }
            lookups[(relative, name)] = looked_up
            nodes[(relative, name)] = (
                (requested | _uses(marks) | looked_up) - shadow,
                fixture,
                _calls(relative, tree, function),
                None if line is None else f"{relative}:{line}",
                any(
                    isinstance(call, ast.Call)
                    and ast.unparse(call.func).endswith("getfixturevalue")
                    and bool(call.args)
                    and not isinstance(call.args[0], ast.Constant)
                    for call in ast.walk(function)
                ),
                shadow,
            )
        exported[relative] = {
            name: (relative, name) for name, function, _ in _functions(tree) if _fixture(function)
        }
    for relative, tree in trees.items():  # a fixture imported by name is visible there too
        for alias, key in _imported(tree).items():
            if key in nodes and nodes[key][1]:
                exported[relative].setdefault(alias, key)

    def resolve(relative: str, name: str) -> tuple[str, str] | None:
        parts = relative.split("/")[:-1]
        scopes = [
            relative,
            *("/".join(parts[:end]) + "/conftest.py" for end in range(len(parts), 0, -1)),
        ]
        return next((exported[s][name] for s in scopes if name in exported.get(s, {})), None)

    credited, unknown = {}, {}
    for (relative, name), (_, fixture, *_, shadow) in sorted(nodes.items()):
        if fixture or not name.rpartition("::")[2].startswith("test"):
            continue
        seen, todo, unread = {(relative, name)}, [(relative, name)], None
        while todo:
            key = todo.pop()
            requested, _, called, site, nonliteral, _ = nodes[key]
            if site:
                credited[f"{relative}::{name}"] = site
                break
            unresolved = {
                r for r in lookups.get(key, set()) - shadow if resolve(relative, r) is None
            }
            unread = unread or (key if nonliteral or unresolved else None)
            for following in [
                *(resolve(relative, r) for r in sorted(requested - shadow)),
                *sorted(c for c in called if c in nodes),
            ]:
                if following is not None and following not in seen:
                    seen.add(following)
                    todo.append(following)
        else:
            if unread is not None:
                unknown[f"{relative}::{name}"] = "::".join(unread)
    return credited, unknown


def uncontracted(root: Path, nodes: Iterable[str]) -> list[str]:
    """Each node with an id no nightly_only Large rule keeps in the nightly and out of the merge
    stage."""
    rules, owner = large(root)
    refused = [
        node
        for node in sorted(nodes)
        if any(
            rule is None or rule.get("size_contract") != "nightly_only"
            for rule in _effective(node, rules)
        )
    ]
    return [
        f"{node}: a case has no nightly_only Large rule; "
        f"add a nightly_only Large rule with owner {owner(node)}"
        for node in refused
    ]


__all__ = [
    "CONTRACTS",
    "LARGER",
    "READERS",
    "REASONS",
    "large",
    "larger",
    "markers",
    "parsed",
    "readers",
    "uncontracted",
    "unentered",
]
