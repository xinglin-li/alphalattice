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

What a file states alone (its functions, imports and module-level names) is a fact of its bytes
that a caller's store may keep (`Keep`); what joins files is computed from those facts each time.
"""

import ast
import json
import re
from collections.abc import Callable, Iterable
from fnmatch import fnmatchcase
from functools import partial
from itertools import pairwise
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


type Scope = tuple[set[str], dict[str, tuple[str, str]], dict[str, str]]
type Read = dict[str, tuple[bytes, dict[str, Any]]]
"""Each test file's bytes and what it states alone (`_states`), by its path under the root."""
type Keep = Callable[[str, bytes, Callable[[bytes], Any], Callable[[Any], bool]], Any]
"""A store of facts by a file's bytes, versioned by this module's code: `structural.kept_fact`
bound to it, inside its `kept_facts`, which this layer cannot import."""


def _scope(tree: ast.Module) -> Scope:
    """What a call in this module can name: its own functions, the names it imports from a module
    (alias -> module file, name) and its aliases of modules (alias -> module file)."""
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
    return {name for name, *_ in _functions(tree) if "::" not in name}, imported, aliases


def _callees(scope: Scope, calls: Iterable[ast.Call]) -> list[tuple[str, str]]:
    """The functions `calls` name, by their module file and name: one defined in the calls' own
    module (whose file is written ""), imported from a module by name, or reached through an
    imported module's alias."""
    local, imported, aliases = scope
    called: set[tuple[str, str]] = set()
    for call in calls:
        callee = call.func
        if isinstance(callee, ast.Name) and callee.id in local:
            called.add(("", callee.id))
        elif isinstance(callee, ast.Name) and callee.id in imported:
            called.add(imported[callee.id])
        elif (
            isinstance(callee, ast.Attribute)
            and isinstance(callee.value, ast.Name)
            and callee.value.id in aliases
        ):
            called.add((aliases[callee.value.id], callee.attr))
    return sorted(called)


def _states(tree: ast.Module, marks: frozenset[str]) -> dict[str, Any]:
    """What one test file states alone: whether its `pytestmark` or a function reads a marker,
    its imports by name, the names its module-level values select with, whether it names a larger
    set, and each function's fixtures, calls and lookups."""
    scope = _scope(tree)
    assigned = [node for node in tree.body if isinstance(node, ast.Assign)]
    targets = [[t.id for t in node.targets if isinstance(t, ast.Name)] for node in assigned]
    bound = {  # module-level names whose value reaches a declared root
        name
        for node, names in zip(assigned, targets, strict=True)
        if names and _names(node.value) & marks
        for name in names
    }
    pytestmark = [
        node.value for node, names in zip(assigned, targets, strict=True) if "pytestmark" in names
    ]
    functions = []
    for name, function, owner in _functions(tree):
        own = [*function.decorator_list, *owner]
        calls = [node for node in ast.walk(function) if isinstance(node, ast.Call)]
        lookups = [
            call.args[0]
            for call in calls
            if call.args and ast.unparse(call.func).endswith("getfixturevalue")
        ]
        functions.append(
            {
                "name": name,
                "fixture": _fixture(function),
                "direct": bool(_names(function) & (marks | bound)),
                "arguments": sorted({arg.arg for arg in function.args.args}),
                "uses": sorted(_uses(own)),
                "calls": _callees(scope, calls),
                "shadow": sorted(_parametrized(own)),
                "lookups": sorted(
                    {
                        looked.value
                        for looked in lookups
                        if isinstance(looked, ast.Constant) and isinstance(looked.value, str)
                    }
                ),
                "nonliteral": any(not isinstance(n, ast.Constant) for n in lookups),
                "passed": [  # each true constant it passes by keyword, as its walk meets them
                    (ast.unparse(call.func).rpartition(".")[2], keyword.arg, call.lineno)
                    for call in calls
                    for keyword in call.keywords
                    if isinstance(keyword.value, ast.Constant) and keyword.value.value
                ],
            }
        )
    return {
        "marked": any(_names(mark) & (marks | bound) for mark in pytestmark),
        "uses": sorted(_uses(pytestmark)),
        "imported": scope[1],
        "assigned": [
            (sorted(_selecting(node.value)), names)
            for node, names in zip(assigned, targets, strict=True)
            if names
        ],
        "larger": any(
            getattr(node, "id", getattr(node, "attr", None)) in LARGER
            or _many(node)
            or (isinstance(node, ast.Constant) and node.value in LARGER_HOMES)
            for node in ast.walk(tree)
        ),
        "functions": functions,
    }


def _now(_part: str, data: bytes, compute: Callable[[bytes], Any], _valid: object) -> Any:
    """A fact computed now, as JSON gives it back: the store of a caller that keeps nothing."""
    return json.loads(json.dumps(compute(data)))


def _fact(keep: Keep, path: str, part: str, data: bytes, state: Callable[[ast.Module], Any]) -> Any:
    """`state` of the file's syntax tree, kept by its bytes under `part`, which names every input
    of `state` that is not the file; an unparsed file is refused by its path every time."""
    return keep(
        part,
        data,
        lambda bytes_: state(ast.parse(bytes_, filename=path)),
        lambda value: isinstance(value, dict),
    )


def read(root: Path, paths: Iterable[Path], marks: frozenset[str], *, keep: Keep = _now) -> Read:
    """Each test file read once for every guard, with what it states alone given the markers that
    reach a declared root (`markers`; none for the set census, which reads no root)."""
    part, state = "states " + json.dumps(sorted(marks)), partial(_states, marks=marks)
    found: Read = {}
    for path in paths:
        data = path.read_bytes()
        found[path.relative_to(root).as_posix()] = data, _fact(keep, str(path), part, data, state)
    return found


def _called(relative: str, function: dict[str, Any]) -> set[tuple[str, str]]:
    return {(module or relative, name) for module, name in function["calls"]}


def readers(root: Path, paths: Iterable[Path], *, files: Read | None = None) -> set[str]:
    """The node ids (one per test function) of the tests in `paths` that reach original data:
    directly, through a module-level name, a fixture it requests (pytest resolves fixtures by
    name) or a helper it calls (resolved by its import), followed to a fixpoint."""
    nodes: dict[tuple[str, str], tuple[set[str], set[str], set[tuple[str, str]], bool]] = {}
    marked: set[str] = set()
    for relative, (_, stated) in (
        read(root, paths, markers(root)) if files is None else files
    ).items():
        if stated["marked"]:
            marked.add(relative)
        for function in stated["functions"]:
            nodes[(relative, function["name"])] = (
                {*function["arguments"], *function["uses"], *stated["uses"]},
                {function["name"]} if function["fixture"] else set(),
                _called(relative, function),
                function["direct"],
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


FEW = 20
"""The most names a test opens without a Large entry of its own (testing.md)."""
_MANY, _HOME = "more than FEW names", "a home on more than FEW names"
LARGER = frozenset({"sufficient_universe", "SUFFICIENT_SYMBOLS", "SUFFICIENT_SCALE", _MANY, _HOME})
"""The names of a test data set larger than the optimal development set (testing.md)."""
LARGER_HOMES = frozenset(
    {
        *("strategy120", "strategy_sufficient", "first_use_book", "first_use_sealed"),
        *("first_use_book_resumed", "first_use_resumed"),
    }
)
"""The prepared homes (explorer_host.RECIPES) built on more than FEW names."""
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
        elif _many(node):
            found.add(_MANY)
        elif isinstance(node, ast.Constant) and node.value in LARGER_HOMES:
            found.add(_HOME)
        todo.extend(ast.iter_child_nodes(node))
    return found


def _callee(call: ast.Call) -> str:
    """The last word of what a call calls. Only a home's builder opens one; another reader of its
    name (a recipe's own words, a scenario) opens nothing."""
    return ast.unparse(call.func).rpartition(".")[2]


def _many(node: ast.AST) -> bool:
    """Whether a literal gives a provider more than FEW names, by its own words
    (`["recording", "--names", "120"]`)."""
    if not isinstance(node, ast.List | ast.Tuple):
        return False
    said = [one.value if isinstance(one, ast.Constant) else None for one in node.elts]
    counts = [n for flag, n in pairwise(said) if flag == "--names" and isinstance(n, str)]
    return any(n.isdecimal() and int(n) > FEW for n in counts)


def _bound(files: Read) -> dict[str, set[str]]:
    """Each module's module-level names bound to a larger set, followed through imports by name,
    to a fixpoint (golden_variants.FACTOR_SCALE is the sufficient set's standard)."""
    bound: dict[str, set[str]] = {relative: set() for relative in files}
    grew = True
    while grew:  # adds at least one name a pass, so ends within the modules' names
        grew = False
        for relative, (_, stated) in files.items():
            before = len(bound[relative])
            bound[relative] |= {  # imported by name: its importers see it too
                alias
                for alias, (module, name) in stated["imported"].items()
                if name in bound.get(module, ())
            } - LARGER
            for selecting, targets in stated["assigned"]:
                if not (LARGER | bound[relative]).isdisjoint(selecting):
                    bound[relative].update(targets)
            grew = grew or len(bound[relative]) > before
    return bound


def _build_sites(tree: ast.Module, have: frozenset[str]) -> dict[str, tuple[int | None, list[str]]]:
    """Each function's `_build_site` that finds a build or a flag, by its node-id suffix."""
    sites = {name: _build_site(function, have) for name, function, _ in _functions(tree)}
    return {name: (line, sorted(flags)) for name, (line, flags) in sites.items() if line or flags}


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
    local, homes = set(have) - {_HOME}, {_HOME}  # a home's name opens nothing but its builder
    for node in kept:
        if isinstance(node, ast.Assign):
            selecting = _selecting(node.value, chosen)
            names = {target.id for target in node.targets if isinstance(target, ast.Name)}
            local |= names if selecting & local else set()
            homes |= names if selecting & homes else set()
    for node in kept:
        if isinstance(node, ast.Call) and any(
            _selecting(argument, chosen)
            & (local | homes if _callee(node) == "golden_variant" else local)
            for argument in (*node.args, *node.keywords)
        ):
            return node.lineno, flags
    return None, flags


def _flag_site(function: dict[str, Any], flagged: dict[str, set[str]]) -> int | None:
    """The line of `function`'s first call passing a true constant to a parameter whose true
    value selects a larger set in the called function, named as `function`'s module sees it."""
    return next(
        (line for callee, name, line in function["passed"] if name in flagged.get(callee, ())), None
    )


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
    root: Path, paths: Iterable[Path], *, files: Read | None = None, keep: Keep = _now
) -> tuple[dict[str, str], dict[str, str]]:
    """Each test in `paths` that builds a set larger than the optimal development set, with the
    site that selects it, and each one that reaches a fixture by a non-literal name, which reads
    unknown and is never credited, as does a literal lookup that resolves to no fixture. A test
    reaches a fixture the way pytest resolves it, a literal `getfixturevalue` included: its own
    module, then each conftest above it, by definition or import; a fixture's requests resolve
    in that test's scope, and a name the test parametrizes is never the fixture. A helper is
    followed by its import; its parameters are its caller's arguments, never a request."""
    files = read(root, paths, frozenset()) if files is None else files
    bound = _bound(files)
    nodes: dict[
        tuple[str, str],
        tuple[set[str], bool, set[tuple[str, str]], str | None, bool, set[str]],
    ] = {}
    exported: dict[str, dict[str, tuple[str, str]]] = {}
    lookups: dict[tuple[str, str], set[str]] = {}
    flags: dict[tuple[str, str], set[str]] = {}
    sites: dict[tuple[str, str], int | None] = {}
    for relative, (data, stated) in files.items():
        have = LARGER | bound[relative]
        if not (stated["larger"] or bound[relative]):
            continue  # it names no larger set, so none of its calls selects one
        part, state = "sites " + json.dumps(sorted(have)), partial(_build_sites, have=have)
        for name, (line, found) in _fact(keep, relative, part, data, state).items():
            sites[(relative, name)] = line
            if found:
                flags[(relative, name)] = set(found)
    for relative, (_, stated) in files.items():
        functions = stated["functions"]
        imported = {alias: tuple(key) for alias, key in stated["imported"].items()}
        seen_as = {f["name"]: (relative, f["name"]) for f in functions if "::" not in f["name"]}
        seen_as |= imported
        flagged = {alias: flags[key] for alias, key in seen_as.items() if key in flags}
        for function in functions:
            name, fixture = function["name"], function["fixture"]
            test = name.rpartition("::")[2].startswith("test")
            requested = function["arguments"] if fixture or test else ()
            line = sites.get((relative, name)) or _flag_site(function, flagged)
            shadow = set(function["shadow"])
            lookups[(relative, name)] = set(function["lookups"])
            nodes[(relative, name)] = (
                {*requested, *function["uses"], *function["lookups"]} - shadow,
                fixture,
                _called(relative, function),
                None if line is None else f"{relative}:{line}",
                function["nonliteral"],
                shadow,
            )
        exported[relative] = {f["name"]: (relative, f["name"]) for f in functions if f["fixture"]}
    for relative, (_, stated) in files.items():  # a fixture imported by name is visible there too
        for alias, (module, name) in stated["imported"].items():
            if (module, name) in nodes and nodes[(module, name)][1]:
                exported[relative].setdefault(alias, (module, name))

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
    "FEW",
    "LARGER",
    "LARGER_HOMES",
    "READERS",
    "REASONS",
    "large",
    "larger",
    "markers",
    "read",
    "readers",
    "uncontracted",
    "unentered",
]
