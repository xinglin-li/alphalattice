"""A stage run: each row resolved to one provider on its host, run in order, into one receipt.

The product provides what every host shares: a command row runs its ``run``, and a pytest row its
public selection with its plugin rows as ``-p``. A host adds its own adapters with ``--plugin``, a
module whose ``PROVIDES`` maps row ids to adapters, in the form of pytest's ``-p``. This host skips
a row registered for another, and a CI job runs as its own job. A row with no provider, or two, is
refused before anything runs. Every row runs, so a receipt names every red at once.
"""

from __future__ import annotations

import ast
import contextlib
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath
from time import perf_counter
from typing import Any, cast

from alphalattice.capabilities.domain_contracts import spawn
from devtools.architecture.git_inputs import (
    read_blobs,
    staged_changes,
    table_moves,
    unique_moves,
)
from devtools.pipeline.definition import PATH, Definition, DefinitionError, Row, Stage, load
from devtools.pipeline.facets import FACETS, PRESENCE_FACETS, WORD_FACETS, facet_changed
from devtools.pipeline.receipt import Writer, _now, verify
from devtools.testing.isolation import owned_roots
from devtools.testing.requirements import (
    edited_families,
    file_holders,
    layer,
    selection,
    unasked,
)
from devtools.testing.sizes import classify, reach, reach_paths


def _changed_test_files(pairs: list[tuple[list[str], str]]) -> list[tuple[list[str], str]]:
    """Select regular changed test files from the exact Git diff."""
    changed = [
        (meta, path)
        for meta, path in pairs
        if path.startswith("tests/")
        and path.endswith(".py")
        and (Path(path).name.startswith("test_") or Path(path).name.endswith("_test.py"))
    ]
    if any(
        meta[0][1:] not in {"000000", "100644", "100755"}
        or meta[1] not in {"000000", "100644", "100755"}
        for meta, _ in changed
    ):
        raise ValueError("changed tests must be regular files")
    return changed


# The materializer copies these declared owners into the Claude host. The selector
# names the holder rather than widening selection to unrelated documentation.
DERIVED_OWNERS = (
    (
        (
            ".agents/skills/*",
            ".codex/agents/alphalattice_*.toml",
            ".claude/settings.json",
            "scripts/materialize_claude_host.py",
            "src/alphalattice/interface/local_application/operations.json",
            "src/alphalattice/interface/local_application/cli.py",
            "src/alphalattice/interface/local_application/cli_contract.py",
            "src/alphalattice/interface/local_application/portfolio_research.py",
            "config/registries/messages.json",
            "src/alphalattice/control/product_host/composition/committee.py",
            "src/alphalattice/capabilities/domain_contracts/project_layout.py",
            "src/alphalattice/interface/local_application/failure_codes.py",
        ),
        "tests/integration/local_application/test_claude_host_materialization.py::"
        "test_committed_derivatives_match_their_owners",
    ),
    (
        ("src/alphalattice/interface/local_application/client.py",),
        "tests/structural/test_wait_caps.py::"
        "test_every_capped_client_waiter_has_its_cap_rule_reviewed",
    ),
)


def _evidence_named_paths(tree: ast.Module, sample: str | None) -> set[str]:
    owners = next(
        (
            node.value
            for node in tree.body
            if isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Name) and target.id == "OWNERS" for target in node.targets
            )
        ),
        None,
    )
    if not isinstance(owners, ast.Dict) or not all(
        isinstance(key, ast.Constant) and isinstance(key.value, str) for key in owners.keys
    ):
        raise ValueError("the Evidence sentence census must name its producer paths")
    named = {
        "src/alphalattice/" + cast(str, key.value)
        for key in owners.keys
        if isinstance(key, ast.Constant)
    }
    if sample:
        sample_tree = ast.parse(sample)
        function = next(
            (
                node
                for node in sample_tree.body
                if isinstance(node, ast.FunctionDef) and node.name == "generated_evidence_sentences"
            ),
            None,
        )
        if function is None:
            raise ValueError("the Evidence sentence sample reader is unavailable")
        named.update(
            "src/alphalattice/" + node.value
            for node in ast.walk(function)
            if isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.value.endswith(".py")
        )
    return named


def _reader_path(value: object) -> bool:
    return (
        isinstance(value, str)
        and bool(value)
        and not Path(value).is_absolute()
        and ":" not in value
        and ".." not in Path(value).parts
        and not any(char in value for char in "\\\n\r\x00")
    )


def _facet_row(row: dict[str, Any]) -> None:
    """A facet row names a known facet and the files its census reads; a word facet names its
    words, and any row may add whole inputs (a registry or the census's own tool)."""
    within, words, inputs = row["within"], row.get("words"), row.get("inputs", [])
    worded = row["facet"] in WORD_FACETS
    known = row["facet"] in FACETS or row["facet"] in PRESENCE_FACETS or worded
    if not known or not isinstance(within, list) or not within:
        raise ValueError("test_size.required_selection_invalid")
    if worded != (words is not None) or (
        worded
        and (
            not isinstance(words, list)
            or not words
            or not all(isinstance(w, str) and w.strip() for w in words)
        )
    ):
        raise ValueError("test_size.required_selection_invalid")
    if not isinstance(inputs, list) or not all(_reader_path(path) for path in (*within, *inputs)):
        raise ValueError("test_size.required_selection_invalid")


def selection_readers(policy: object) -> dict[str, dict[str, Any]]:
    """Read declared reader edges from the same projected registry as the lane policy."""
    if not isinstance(policy, dict) or not isinstance(policy.get("selection_readers", {}), dict):
        raise ValueError("test_size.required_selection_invalid")
    rows = policy.get("selection_readers", {})
    selection(tuple(rows))
    for row in rows.values():
        if not isinstance(row, dict) or set(row) not in (
            {"inputs"},
            {"inputs", "literal_root"},
            {"inputs", "census", "sample", "conditional_inputs"},
            {"facet", "within"},
            {"facet", "within", "inputs"},
            {"facet", "within", "words"},
            {"facet", "within", "words", "inputs"},
        ):
            raise ValueError("test_size.required_selection_invalid")
        if "facet" in row:
            _facet_row(row)
            continue
        lists = [row["inputs"], *([row["conditional_inputs"]] if "census" in row else [])]
        paths = [*lists, *([row["census"], row["sample"]] if "census" in row else [])]
        paths += [row["literal_root"]] if "literal_root" in row else []
        if (
            any(not isinstance(value, list) for value in lists)
            or not isinstance(row.get("literal_root", ""), str)
            or (
                "census" in row
                and any(not isinstance(row[key], str) for key in ("census", "sample"))
            )
            or any(
                not _reader_path(path)
                for value in paths
                for path in (value if isinstance(value, list) else [value])
            )
        ):
            raise ValueError("test_size.required_selection_invalid")
    return cast(dict[str, dict[str, Any]], rows)


def _matched(paths: Iterable[str], globs: Iterable[str]) -> bool:
    """Whether any of these paths is one of the globs (a plain path matches only itself)."""
    globs = tuple(globs)
    return any(fnmatchcase(path, glob) for path in paths for glob in globs)


def declared_reach_holders(
    paths: set[str], sources: Mapping[str, str], policy: Mapping[str, Any]
) -> tuple[str, ...]:
    """Resolve the declared path input patterns to the tests in the exact Git tree."""
    reached: dict[str, list[str]] = {}
    for row in policy.get("reach", ()):
        if row.get("per_file") is True or not _matched(paths, row.get("inputs", ())):
            continue
        pattern = row["pattern"]
        reached.setdefault(pattern.partition("::")[0], []).append(pattern)
    return tuple(
        sorted(
            {
                holder.node
                for path, patterns in reached.items()
                if path in sources
                for holder in file_holders(path, sources[path], size_scope=True)
                if any(fnmatchcase(holder.node, pattern) for pattern in patterns)
            }
        )
    )


def registered_holders(
    paths: set[str], sources: Mapping[str, str], rows: Mapping[str, dict[str, Any]]
) -> tuple[str, ...]:
    """Resolve direct inputs (a path, or a glob over paths), the paths a reader's own source
    names under its declared root, and each declared producer census without private path
    literals."""
    found = set()
    for node, row in rows.items():
        if _matched(paths, row.get("inputs", ())):
            found.add(node)
        if sources and "literal_root" in row:
            own = node.split("::", 1)[0]
            if own not in sources:
                raise ValueError(f"the reader's source is unavailable: {own}")
            if paths.intersection(
                row["literal_root"] + part.value
                for part in ast.walk(ast.parse(sources[own], filename=own))
                if isinstance(part, ast.Constant) and isinstance(part.value, str)
            ):
                found.add(node)
        if "census" not in row or not (
            any(p.startswith("src/alphalattice/") and p.endswith(".py") for p in paths)
            or paths.intersection(row["conditional_inputs"])
        ):
            continue
        source = sources.get(row["census"])
        if source is None:
            raise ValueError(f"the producer census is unavailable: {row['census']}")
        tree = ast.parse(source, filename=row["census"])
        named = _evidence_named_paths(tree, sources.get(row["sample"]))
        conditional = paths.intersection(row["conditional_inputs"])
        if paths.intersection(named) or any(
            isinstance(part, ast.Constant) and part.value in conditional for part in ast.walk(tree)
        ):
            found.add(node)
    return tuple(sorted(found))


def _helper_imports(nodes: list[ast.AST], package: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for node in nodes:
        if isinstance(node, ast.Import):
            for alias in node.names:
                name = alias.asname or alias.name.split(".")[0]
                found[name] = alias.name if alias.asname else name
        elif isinstance(node, ast.ImportFrom):
            base = ("." * node.level) + (node.module or "")
            if node.level:
                base = importlib.util.resolve_name(base, package)
            for alias in node.names:
                if alias.name != "*":
                    found[alias.asname or alias.name] = f"{base}.{alias.name}".strip(".")
    return found


def _module_name(path: str) -> str:
    return path.removeprefix("src/").removesuffix(".py").replace("/", ".").removesuffix(".__init__")


def _helper_functions(
    sources: Mapping[str, str | ast.Module],
) -> dict[str, tuple[str, ast.AST, dict[str, str]]]:
    modules = {
        _module_name(relative): (
            relative,
            source if isinstance(source, ast.Module) else ast.parse(source, filename=relative),
        )
        for relative, source in sources.items()
    }

    functions: dict[str, tuple[str, ast.AST, dict[str, str]]] = {}

    def collect(
        body: list[ast.stmt], module: str, path: str, aliases: dict[str, str], prefix: str = ""
    ) -> None:
        for node in body:
            if isinstance(node, ast.ClassDef):
                functions[f"{module}.{prefix}{node.name}"] = (path, node, aliases)
                collect(node.body, module, path, aliases, prefix + node.name + ".")
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                functions[f"{module}.{prefix}{node.name}"] = (path, node, aliases)
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    if isinstance(target, ast.Name):
                        functions[f"{module}.{prefix}{target.id}"] = (path, node, aliases)

    for module, (path, tree) in modules.items():
        package = module if path.endswith("/__init__.py") else module.rpartition(".")[0]
        global_imports = _helper_imports(list(tree.body), package)
        collect(tree.body, module, path, global_imports)
    return functions


def _helper_references(path: str, function: ast.AST, global_imports: dict[str, str]) -> set[str]:
    module = _module_name(path)
    package = module if path.endswith("/__init__.py") else module.rpartition(".")[0]
    descendants = list(ast.walk(function))
    local_imports = _helper_imports(descendants, package)
    aliases = {**global_imports, **local_imports}
    used = {n.id for n in descendants if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
    if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
        used.update(
            a.arg
            for a in (*function.args.posonlyargs, *function.args.args, *function.args.kwonlyargs)
        )
    references = {aliases[n] for n in used if n in aliases}
    references.update(local_imports.values())
    references.update(f"{module}.{n}" for n in used)
    for node in descendants:
        if not isinstance(node, ast.Attribute):
            continue
        parts = []
        current: ast.AST = node
        while isinstance(current, ast.Attribute):
            parts.append(current.attr)
            current = current.value
        if isinstance(current, ast.Name) and current.id in aliases:
            references.add(".".join((aliases[current.id], *reversed(parts))))
    return references


def _helper_selected(
    functions: dict[str, tuple[str, ast.AST, dict[str, str]]],
    edges: dict[str, set[str]],
    seeds: set[str],
) -> tuple[str, ...]:
    reached = set(seeds)
    changed = True
    while changed:
        expanded = reached | {name for name, refs in edges.items() if refs & reached}
        changed = expanded != reached
        reached = expanded

    def selector(path: str, name: str) -> str:
        module = path.removesuffix(".py").replace("/", ".")
        return f"{path}::{name.removeprefix(module + '.').replace('.', '::')}"

    return tuple(
        sorted(
            selector(path, name)
            for name, (path, node, _aliases) in functions.items()
            if name in reached
            and isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name.startswith("test_")
            and any(ref in reached for ref in edges[name])
            and Path(path).name.startswith("test_")
        )
    )


def helper_holders(
    root: Path, changed: set[str], *, sources: Mapping[str, str] | None = None
) -> tuple[str, ...]:
    """Find test families reaching a changed module through imported test helpers.

    Imports inside functions count. Track symbols through helpers rather than forcing
    every test that happens to share a file with one, and leave direct imports to
    the ordinary budgeted selector.
    """
    targets = {
        path.removeprefix("src/").removesuffix(".py").replace("/", ".").removesuffix(".__init__")
        for path in changed
        if path.endswith(".py") and path.startswith(("src/", "scripts/", "tests/"))
    }
    if not targets:
        return ()
    if sources is None:
        sources = {
            path.relative_to(root).as_posix(): path.read_text(encoding="utf-8")
            for folder in ("tests", "scripts")
            for path in (root / folder).rglob("*.py")
        }
    functions = _helper_functions(sources)
    edges: dict[str, set[str]] = {}
    seeds: set[str] = set()
    for name, (path, function, global_imports) in functions.items():
        references = _helper_references(path, function, global_imports)
        edges[name] = {ref for ref in references if ref in functions}
        if any(
            ref == target or ref.startswith(target + ".")
            for ref in references
            for target in targets
        ):
            seeds.add(name)

    return _helper_selected(functions, edges, seeds)


def _path_values(
    value: ast.AST | None, names: Mapping[str, tuple[PurePosixPath, ...]]
) -> tuple[PurePosixPath, ...]:
    """Read repository-relative Path expressions without importing a test module."""
    if isinstance(value, ast.Constant) and isinstance(value.value, str):
        path = PurePosixPath(value.value)
        return (path,) if not path.is_absolute() and ".." not in path.parts else ()
    if isinstance(value, ast.Name):
        return names.get(value.id, ())
    if isinstance(value, (ast.Tuple, ast.List, ast.Set)):
        return tuple(part for item in value.elts for part in _path_values(item, names))
    if isinstance(value, ast.BinOp) and isinstance(value.op, ast.Div):
        return tuple(
            first / last
            for first in _path_values(value.left, names)
            for last in _path_values(value.right, names)
        )
    if isinstance(value, ast.Call):
        if isinstance(value.func, ast.Name) and value.func.id == "Path":
            return _path_values(value.args[0], names) if value.args else (PurePosixPath("."),)
        if isinstance(value.func, ast.Attribute) and value.func.attr in {"resolve", "absolute"}:
            return _path_values(value.func.value, names)
        if isinstance(value.func, ast.Attribute) and value.func.attr == "joinpath":
            roots = _path_values(value.func.value, names)
            for part in value.args:
                roots = tuple(
                    root / suffix for root in roots for suffix in _path_values(part, names)
                )
            return roots
    if isinstance(value, ast.Attribute):
        if value.attr == "parent":
            return tuple(path.parent for path in _path_values(value.value, names))
        if value.attr == "__file__":
            return names.get(ast.unparse(value), ())
    if (
        isinstance(value, ast.Subscript)
        and isinstance(value.value, ast.Attribute)
        and value.value.attr == "parents"
        and isinstance(value.slice, ast.Constant)
        and type(value.slice.value) is int
    ):
        index = value.slice.value
        return tuple(
            path.parents[index]
            for path in _path_values(value.value.value, names)
            if 0 <= index < len(path.parents)
        )
    return ()


def _function_paths(
    function: ast.FunctionDef | ast.AsyncFunctionDef,
    names: Mapping[str, tuple[PurePosixPath, ...]],
) -> dict[str, tuple[PurePosixPath, ...]]:
    """The paths each name may hold in a function: what it assigns or loops over, all of them for
    a name bound twice, and the module's for the rest. A parameter holds what its caller gave."""
    given = {part.arg for part in ast.walk(function.args) if isinstance(part, ast.arg)}
    held = {name: paths for name, paths in names.items() if name not in given}
    own: dict[str, tuple[PurePosixPath, ...]] = {}
    for part in ast.walk(function):
        if isinstance(part, (ast.For, ast.comprehension)):
            targets, value = [part.target], part.iter
        elif isinstance(part, ast.Assign):
            targets, value = part.targets, part.value
        else:
            continue
        for target in targets:
            if isinstance(target, ast.Name):
                own[target.id] = own.get(target.id, ()) + _path_values(value, held | own)
    return held | own


def _scan_patterns(call: ast.Call, qualified: str) -> tuple[ast.AST, str, bool] | None:
    if isinstance(call.func, ast.Attribute) and call.func.attr in {"glob", "rglob"}:
        if (
            call.args
            and isinstance(call.args[0], ast.Constant)
            and isinstance(call.args[0].value, str)
        ):
            return call.func.value, call.args[0].value, call.func.attr == "rglob"
    elif qualified == "os.walk" and call.args:
        return call.args[0], "*", True
    elif qualified == "tests.structural.source_shape_samples.scanned" and call.args:
        pattern = call.args[1] if len(call.args) > 1 else ast.Constant("*.py")
        if isinstance(pattern, ast.Constant) and isinstance(pattern.value, str):
            recursion = next((kw.value for kw in call.keywords if kw.arg == "recursive"), None)
            return (
                call.args[0],
                pattern.value,
                not (isinstance(recursion, ast.Constant) and recursion.value is False),
            )
    elif qualified == "tests.structural.source_shape_samples.tracked_python_files" and call.args:
        return call.args[0], "*.py", True
    return None


GOLDEN_KEY = "tests.researcher_methodology_surface.real_workspace._scanned_source_files"
"""The walk that keys the golden workspace by its source, which the rule leaves out: the key's
change rebuilds that workspace and is no input of the test. Renamed, it is refused again."""


def structural_holders(
    changed: set[str],
    sources: Mapping[str, str | ast.Module],
    module_paths: Mapping[str, PurePosixPath],
    *,
    tree_policy: dict[str, Any] | None = None,
    placed: dict[str, Any] | None = None,
) -> tuple[str, ...]:
    """Match structural scans to edits, or find staged whole-tree scans missing their inputs. A
    structural file that declares itself whole-tree holds every edit below src, whatever module
    its scan lives in and whatever reach `placed`, the size policy, gives it; any other scan with
    a reach there is left to it."""

    def test_path(path: str) -> bool:
        if tree_policy is not None:
            return path.startswith("tests/") and not path.startswith("tests/structural/")
        return path.startswith("tests/structural/")

    functions = _helper_functions(
        {
            path: source
            for path, source in sources.items()
            if test_path(path) or path == "src/devtools/architecture/structural.py"
        }
    )

    def imported_files(
        nodes: Iterable[ast.AST], aliases: Mapping[str, str]
    ) -> dict[str, tuple[PurePosixPath, ...]]:
        files: dict[str, tuple[PurePosixPath, ...]] = {}
        for node in nodes:
            if isinstance(node, ast.Attribute) and node.attr == "__file__":
                receiver = ast.unparse(node.value)
                name, dot, rest = receiver.partition(".")
                if name in aliases and (path := module_paths.get(aliases[name] + dot + rest)):
                    files[receiver + ".__file__"] = (path,)
        return files

    modules: dict[str, dict[str, tuple[PurePosixPath, ...]]] = {}
    for name, (path, node, aliases) in functions.items():
        scope = modules.setdefault(path, {"__file__": (PurePosixPath(path),)})
        member = name.removeprefix(_module_name(path) + ".")
        if "." not in member and isinstance(node, (ast.Assign, ast.AnnAssign)):
            files = imported_files(ast.walk(node), aliases)
            scope[member] = _path_values(node.value, scope | files)

    paths = tuple(PurePosixPath(path) for path in changed)

    def reaches(
        name: str,
        arguments: Mapping[str, tuple[PurePosixPath, ...]],
        stack: frozenset[str],
        inputs: Sequence[str],
    ) -> bool:
        path, node, globals_ = functions[name]
        if name in stack:
            return False
        body = tuple(ast.walk(node))
        module = _module_name(path)
        aliases = globals_ | _helper_imports(list(body), module.rpartition(".")[0])
        local = {**modules[path], **arguments, **imported_files(body, aliases)}
        stack = stack | {name}
        for part in body:
            if isinstance(part, (ast.For, ast.comprehension)) and isinstance(part.target, ast.Name):
                local[part.target.id] = _path_values(part.iter, local)
            elif (
                isinstance(part, ast.Assign)
                and len(part.targets) == 1
                and isinstance(part.targets[0], ast.Name)
            ):
                local[part.targets[0].id] = _path_values(part.value, local)
        for used in {
            part.id
            for part in body
            if isinstance(part, ast.Name) and isinstance(part.ctx, ast.Load)
        }:
            binding = aliases.get(used, f"{module}.{used}")
            if (
                binding in functions
                and isinstance(functions[binding][1], (ast.Assign, ast.AnnAssign))
                and reaches(binding, {}, stack, inputs)
            ):
                return True
        for call in (part for part in body if isinstance(part, ast.Call)):
            qualified = ""
            if isinstance(call.func, ast.Name):
                qualified = aliases.get(call.func.id, f"{module}.{call.func.id}")
            elif isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Name):
                owner = call.func.value.id
                qualified = f"{aliases.get(owner, owner)}.{call.func.attr}"
            if scan := _scan_patterns(call, qualified):
                receiver, pattern, recursive = scan
                for root in _path_values(receiver, local):
                    if tree_policy is not None:
                        if (
                            recursive
                            and root.as_posix() in {"src", "tools"}
                            and "*" not in inputs
                            and f"{root}/*" not in inputs
                            and f"{root}/{pattern}" not in inputs
                        ):
                            return True
                        continue
                    pattern_path = root / ("**" if recursive else ".") / pattern
                    if any(path.full_match(pattern_path) for path in paths):
                        return True
            elif qualified in functions and (tree_policy is None or qualified != GOLDEN_KEY):
                helper = functions[qualified][1]
                if isinstance(helper, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    params = [*helper.args.posonlyargs, *helper.args.args]
                    bound = {
                        param.arg: _path_values(arg, local)
                        for param, arg in zip(params, call.args, strict=False)
                    }
                    bound.update(
                        {kw.arg: _path_values(kw.value, local) for kw in call.keywords if kw.arg}
                    )
                    if reaches(qualified, bound, stack, inputs):
                        return True
        return False

    touched = tree_policy is None and any(path.startswith("src/") for path in changed)
    whole = {
        path
        for name, (path, node, _) in functions.items()
        if touched
        and test_path(path)
        and name == f"{_module_name(path)}.TEST_SCOPE"
        and isinstance(node, (ast.Assign, ast.AnnAssign))
        and isinstance(node.value, ast.Constant)
        and node.value.value == "whole-tree"
    }
    found = []
    for name, (path, node, _) in functions.items():
        if (
            test_path(path)
            and (
                Path(path).name.startswith("test_")
                or (tree_policy is not None and path.endswith("_test.py"))
            )
            and isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name.startswith("test_")
        ):
            nodeid = f"{path}::{name.removeprefix(_module_name(path) + '.').replace('.', '::')}"
            row = reach(nodeid, tree_policy) if tree_policy is not None else None
            own = placed is not None and reach(nodeid, placed) is not None
            inputs = (row or {}).get("inputs", ())
            if path in whole or (not own and reaches(name, {}, frozenset(), inputs)):
                found.append(nodeid)
    return tuple(sorted(found))


def with_helpers(
    tests: Mapping[str, str], tracked: Iterable[str], read: Callable[[list[str]], Mapping[str, str]]
) -> dict[str, ast.Module]:
    """The tests, each parsed once, with every helper under tests/ they import, however far: a
    test's reach is then the same whichever files a commit holds beside it. Two functions that
    import one name from two helpers ask for both."""
    files = frozenset(path for path in tracked if path.startswith("tests/"))
    held: dict[str, ast.Module] = {}
    added: Mapping[str, str] = tests
    while added:
        named: set[str] = set()
        for path, source in added.items():
            package = _module_name(path)
            if not path.endswith("/__init__.py"):
                package = package.rpartition(".")[0]
            held[path] = ast.parse(source, filename=path)
            imports = (_helper_imports([node], package) for node in ast.walk(held[path]))
            for name in (target for found in imports for target in found.values()):
                parts = name.split(".")
                stems = ("/".join(parts[:length]) for length in range(len(parts), 0, -1))
                places = (stem + end for stem in stems for end in (".py", "/__init__.py"))
                named.add(next((place for place in places if place in files), path))
        added = read(sorted(named - held.keys()))
    return held


def undeclared_tree_readers(
    sources: Mapping[str, str | ast.Module], policy: dict[str, Any]
) -> tuple[str, ...]:
    """Name tests whose declared reach omits a repository-wide walk."""
    return structural_holders(set(), sources, {}, tree_policy=policy)


def undeclared_inputs(
    sources: Mapping[str, str], tracked: Iterable[str], policy: Mapping[str, Any]
) -> tuple[str, ...]:
    """Name each repository file a test file imports or joins to its root that its whole-file
    reach row leaves out. Such a file runs at commit where a declared input changes and nowhere
    else, so an input the row does not name would first be met by the nightly."""
    files = frozenset(tracked)
    missing: set[str] = set()
    for row in policy.get("reach", ()):
        path = row["pattern"].removesuffix("::*")
        if row.get("per_file") is True or "::" in path or path not in sources:
            continue
        tree = ast.parse(sources[path], filename=path)
        nodes = list(ast.walk(tree))
        scope: dict[str, tuple[PurePosixPath, ...]] = {"__file__": (PurePosixPath(path),)}
        for node in tree.body:
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
                scope[node.targets[0].id] = _path_values(node.value, scope)
        functions = [
            node for node in nodes if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        ]
        inside = {id(part) for function in functions for part in ast.walk(function)}
        used = {
            value.as_posix()
            for names, parts in (
                (scope, [node for node in nodes if id(node) not in inside]),
                *((_function_paths(each, scope), ast.walk(each)) for each in functions),
            )
            for node in parts
            if isinstance(node, (ast.BinOp, ast.Call))
            for value in _path_values(node, names)
        }
        for name in _helper_imports(nodes, _module_name(path).rpartition(".")[0]).values():
            parts = name.split(".")
            places = (
                f"{root}{'/'.join(parts[:length])}{suffix}"
                for length in range(len(parts), 0, -1)
                for root in ("src/", "scripts/", "")
                for suffix in (".py", "/__init__.py")
            )
            used.add(next((place for place in places if place in files), path))
        missing.update(
            f"{row['pattern']}: {name}"
            for name in (used & files) - {path}
            if not _matched((name,), row.get("inputs", ()))
        )
    return tuple(sorted(missing))


def derived_holders(pairs: list[tuple[list[str], str]]) -> tuple[str, ...]:
    """Select the declared file owners of the changed paths."""
    return tuple(
        sorted(
            {
                holder
                for _meta, path in pairs
                for patterns, holder in DERIVED_OWNERS
                if any(fnmatchcase(path, pattern) for pattern in patterns)
            }
        )
    )


def facet_holders(
    pairs: list[tuple[list[str], str]],
    blobs: Mapping[str, str],
    rows: Mapping[str, dict[str, Any]],
) -> tuple[str, ...]:
    """Each census whose facet a changed file under its ``within`` holds differently at base
    and head (``facets``); ``blobs`` holds both sides of each such file by object id."""
    found = set()
    for node, row in rows.items():
        for meta, path in pairs if "facet" in row else ():
            if not _matched({path}, row["within"]):
                continue
            if (
                len(meta) != 5
                or meta[0][1:] not in {"000000", "100644", "100755"}
                or meta[1] not in {"000000", "100644", "100755"}
            ):
                raise ValueError(f"a changed census source is not a regular file: {path}")
            if any(set(oid) != {"0"} and oid not in blobs for oid in meta[2:4]):
                raise ValueError(f"a changed census source is unavailable: {path}")
            before, after = (None if set(oid) == {"0"} else blobs[oid] for oid in meta[2:4])
            if facet_changed(row["facet"], before, after, words=row.get("words", ())):
                found.add(node)
                break
    return tuple(sorted(found))


def _carried_moves(root: Path, pairs: list[tuple[list[str], str]]) -> dict[str, str]:
    """The moves the path map carries, read from the config files this diff changes."""
    config = {
        path: meta[3] for meta, path in pairs if path.startswith("config/") and meta[4] != "D"
    }
    read = read_blobs(list(config.values()), root, timeout=60)
    return table_moves(pairs, {path: read[oid] for path, oid in config.items()})


def changed_families(
    root: Path, base: str, head: str, *, pairs: list[tuple[list[str], str]] | None = None
) -> list[str]:
    """Compare the stage's exact Git endpoints in two batched reads, only for changed test files."""

    try:
        if not all(isinstance(x, str) and re.fullmatch(r"[0-9a-f]{40}", x) for x in (base, head)):
            raise ValueError("base and head must be full Git commit IDs")
        pairs = staged_changes(root, tree=head, base=base, timeout=60) if pairs is None else pairs
        if any(len(meta) != 5 or not path for meta, path in pairs):
            raise ValueError("malformed Git diff")
        moves = unique_moves(pairs) | _carried_moves(root, pairs)
        changed = _changed_test_files(pairs)
        ids = sorted({oid for meta, _ in changed for oid in meta[2:4] if set(oid) != {"0"}})
        blobs = read_blobs(ids, root, timeout=60)
        if set(ids) != set(blobs):
            raise ValueError("a changed test blob is missing")
        before, after = [], []
        for meta, path in changed:
            if meta[2] in blobs:
                before.extend(file_holders(path, blobs[meta[2]], size_scope=True))
            if meta[3] in blobs:
                after.extend(file_holders(path, blobs[meta[3]], size_scope=True))
        return edited_families(before, after, moves)
    except (OSError, ValueError, SyntaxError, UnicodeError, subprocess.SubprocessError) as error:
        raise ValueError(
            f"test_size.changed_unmeasured: restore the exact test source and Git history: {error}"
        ) from error


@dataclass(frozen=True)
class Options:
    """The result cache's store and mode, handed to the stage's gate; the gate owns reuse."""

    root: Path | None = None
    mode: str = "off"
    cap: int | None = None

    def __post_init__(self) -> None:
        if self.mode not in {"off", "record", "shadow", "on"} or (
            self.cap is not None and (type(self.cap) is not int or self.cap <= 0)
        ):
            raise ValueError("result_cache.request_invalid: supply a mode and a positive byte cap")

    @classmethod
    def read(
        cls, root: str | None = None, mode: str | None = None, cap: str | None = None
    ) -> Options:
        location = root if root is not None else os.environ.get("ALPHALATTICE_RESULT_CACHE")
        selected = mode or os.environ.get("ALPHALATTICE_RESULT_CACHE_MODE", "off")
        raw = cap if cap is not None else os.environ.get("ALPHALATTICE_RESULT_CACHE_BYTES")
        try:
            return cls(
                Path(location).resolve() if location else None,
                selected,
                int(raw) if raw else None,
            )
        except (ValueError, TypeError):
            raise ValueError(
                "result_cache.request_invalid: supply a mode and a positive byte cap"
            ) from None

    def environment(self) -> dict[str, str]:
        return {
            "ALPHALATTICE_RESULT_CACHE": str(self.root or ""),
            "ALPHALATTICE_RESULT_CACHE_MODE": self.mode,
            "ALPHALATTICE_RESULT_CACHE_BYTES": str(self.cap) if self.cap is not None else "",
        }


SKIPPED = "skipped"
"""The provider of a row this host does not run: registered for another host."""


@dataclass(frozen=True)
class Context:
    """What an adapter may use: the checkout and its merge base, the run's folder, its workers and
    its deadline."""

    root: Path
    base: str
    out: Path
    host: str
    workers: int
    deadline: float
    definition: Definition
    stage: str = ""
    required_tests: tuple[str, ...] = ()
    cache_options: Options = field(default_factory=Options)
    cache_writer: dict[str, str] = field(default_factory=dict)


Outcome = tuple[dict[str, Any], Path | None]
"""A step's status, exit and seconds, and the node results it wrote, if it ran tests."""
Adapter = Callable[[Row, Context], Outcome]


def plugins(paths: Sequence[Path]) -> dict[str, Mapping[str, Adapter]]:
    """Each ``--plugin`` module's name and the rows its PROVIDES claims, refused unless loadable."""
    found: dict[str, Mapping[str, Adapter]] = {}
    for path in paths:
        try:
            spec = importlib.util.spec_from_file_location(f"pipeline_plugin_{path.stem}", path)
            if spec is None or spec.loader is None:
                raise ImportError("not a Python module")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            provides, name = module.PROVIDES, str(getattr(module, "NAME", path.stem))
            if not isinstance(provides, dict) or not all(map(callable, provides.values())):
                raise TypeError("its PROVIDES is no mapping of rows to adapters")
            if name in found:
                raise ImportError(f"a second plugin is named {name}")
        except Exception as error:  # a plugin's own code may raise anything: it refuses by name
            raise DefinitionError(
                "pipeline.plugin_unloadable",
                f"{path}: {error}; a plugin is a Python file whose PROVIDES maps rows to adapters",
            ) from None
        found[name] = provides
    return found


def resolve(
    definition: Definition, stage: Stage, host: str, provides: Mapping[str, Mapping[str, Any]]
) -> dict[str, str]:
    """Each of the stage's rows and the one provider that runs it on this host."""
    if unknown := [
        (n, r) for n, rows in provides.items() for r in rows if r not in definition.rows
    ]:
        raise DefinitionError(
            "pipeline.row_unregistered",
            f"plugin {unknown[0][0]} provides row {unknown[0][1]}, which {PATH} does not register",
        )
    providers = {}
    for row in (definition.rows[name] for name in stage.rows):
        claims = [name for name, rows in provides.items() if row.id in rows]
        if len(claims) > 1:
            raise DefinitionError(
                "pipeline.row_provided_twice",
                f"row {row.id} is provided by {' and '.join(claims)}; one plugin may provide it",
            )
        product = row.kind == "command" or (row.kind == "pytest" and bool(row.public))
        job = f"ci.yml:{row.job}" if row.kind == "ci-job" else ""
        providers[row.id] = (
            SKIPPED
            if host not in row.hosts
            else (claims[0] if claims else "product" if product else job)
        )
        if not providers[row.id]:
            raise DefinitionError(
                "pipeline.row_unprovided",
                f"row {row.id} ({row.kind}) has no provider on the {host} host; pass the "
                "plugin that provides it with --plugin",
            )
    return providers


def _cost_configuration(root: Path, name: str, host: str) -> dict[str, str]:
    """Bind the locked environment for a workshop commit receipt."""
    cost_configuration: dict[str, str] = {}
    if name == "commit" and host == "workshop":
        lock = root / "uv.lock"
        try:
            if lock.is_symlink() or not lock.is_file():
                raise OSError("the lock is missing or not a regular file")
            cost_configuration = {
                "lane": "merge",
                "lock_sha256": hashlib.sha256(lock.read_bytes()).hexdigest(),
            }
        except OSError as error:
            raise DefinitionError(
                "pipeline.receipt_cost_unmeasured",
                f"{lock}: restore the readable locked environment: {error}",
            ) from None
    return cost_configuration


def _helper_sources(root: Path, head: str) -> tuple[dict[str, str], dict[str, PurePosixPath]]:
    """Read the helper graph and import paths from the exact Git head."""
    tree = spawn.run(
        [
            "git",
            "ls-tree",
            "-r",
            "-z",
            "--full-tree",
            head,
            "--",
            "tests/",
            "scripts/",
            "src/",
        ],
        cwd=root,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=True,
        timeout=60,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).stdout
    specs: dict[str, str] = {}
    modules: dict[str, PurePosixPath] = {}
    for entry in tree.split(b"\0"):
        if not entry:
            continue
        meta, raw_path = entry.split(b"\t", 1)
        mode, kind, _oid = meta.decode("ascii").split()
        path = raw_path.decode("utf-8", errors="surrogateescape")
        if kind == "blob" and mode in {"100644", "100755"} and path.endswith(".py"):
            modules[_module_name(path)] = PurePosixPath(path)
            if not path.startswith("src/") or path == "src/devtools/architecture/structural.py":
                specs[f"{head}:{path}"] = path
    sources = read_blobs(list(specs), root, timeout=60)
    if set(sources) != set(specs):
        raise ValueError("a test-helper blob is missing")
    return {specs[key]: value for key, value in sources.items()}, modules


def _commit_selection(
    required: tuple[str, ...], groups: tuple[tuple[str, ...], ...], policy: dict[str, Any]
) -> tuple[tuple[str, ...], ...]:
    """Keep registered slow nodes out of the commit's forced families."""
    try:

        def admitted(node: str) -> bool:
            return layer(node) not in {"e2e", "native"} and classify(node, (), policy)[0] != "large"

        refused = [node for node in required if not admitted(node)]
        selected = tuple(tuple(filter(admitted, group)) for group in groups)
    except (KeyError, TypeError, ValueError) as error:
        raise DefinitionError("pipeline.size_selection_unmeasured", str(error)) from error
    if refused:
        raise DefinitionError(
            "pipeline.stage_invalid",
            f"slow required tests cannot run in commit: {refused}; "
            "run them separately at this head",
        )
    return selected


def _size_selection(
    name: str, workspace: dict[str, Any], required: tuple[str, ...], root: Path
) -> tuple[tuple[str, ...], dict[str, Any] | None]:
    """Resolve changed families once from this stage's pinned workspace."""
    if name != "commit":
        return required, None
    started = perf_counter()
    try:
        base, head = workspace["base"], workspace["head"]
        pairs = staged_changes(root, tree=head, base=base, timeout=60)
        if any(len(meta) != 5 or not path for meta, path in pairs):
            raise ValueError("malformed Git diff")
        edited = selection(changed_families(root, base, head, pairs=pairs))
        policy_spec = f"{head}:config/registries/test-sizes.json"
        if not (held := read_blobs([policy_spec], root, timeout=60)):
            raise ValueError(f"the size policy is missing: {policy_spec}")
        policy = json.loads(held[policy_spec])
        owed = tuple(family for family in edited if classify(family, (), policy)[0] == "large")
        edited = tuple(family for family in edited if family not in owed)
        rows = selection_readers(policy)
        scopes = [pattern for row in rows.values() if "facet" in row for pattern in row["within"]]
        ids = {oid for meta, path in pairs if _matched({path}, scopes) for oid in meta[2:4]}
        blobs = read_blobs(sorted(oid for oid in ids if set(oid) != {"0"}), root, timeout=60)
        paths = {path for _meta, path in pairs}
        declared_paths = reach_paths((meta[4], path) for meta, path in pairs)
        helpers: tuple[str, ...] = ()
        sources: dict[str, str] = {}
        module_paths: dict[str, PurePosixPath] = {}
        if paths:
            sources, module_paths = _helper_sources(root, head)
            helpers = selection(helper_holders(root, paths, sources=sources))
        walkers = selection(
            [
                node
                for node in structural_holders(paths, sources, module_paths, placed=policy)
                if node.partition("::")[0] not in policy.get("post_merge_only", ())
            ]
        )
        derived = selection(
            (
                *derived_holders(pairs),
                *declared_reach_holders(declared_paths, sources, policy),
                *registered_holders(paths, sources, rows),
                *facet_holders(pairs, blobs, rows),
            )
        )

    except (OSError, ValueError, SyntaxError, UnicodeError, subprocess.SubprocessError) as error:
        raise DefinitionError("pipeline.size_selection_unmeasured", str(error)) from error
    derived, helpers, walkers = _commit_selection(required, (derived, helpers, walkers), policy)
    files = {node.partition("::")[0] for node in (*edited, *derived, *helpers, *walkers)}
    waiting = {node for path in files & sources.keys() for node in unasked(path, sources[path])}

    def asked(group: tuple[str, ...]) -> tuple[str, ...]:
        """What this run may require: never a row that waits for a command of its own."""
        return tuple(node for node in group if node.partition("[")[0] not in waiting)

    edited, derived = asked(edited), asked(derived)
    helpers, walkers = asked(helpers), asked(walkers)
    record = {
        "base": workspace["base"],
        "head": workspace["head"],
        "families": list(edited),
        "owed_to_nightly": list(owed),  # edited Large families: the nightly runs them, never commit
        "walkers": list(walkers),
        "derived": list(derived),
        "helpers": list(helpers),
        "seconds": perf_counter() - started,
    }
    return tuple(dict.fromkeys((*required, *edited, *walkers, *derived, *helpers))), record


def _write_size_selection(out: Path, record: dict[str, Any] | None) -> None:
    """Retain the exact selection with its measured discovery cost."""
    if record is None:
        return
    try:
        (out / "size-stage-selection.json").write_text(json.dumps(record) + "\n", encoding="utf-8")
    except OSError as error:
        raise DefinitionError(
            "pipeline.size_overhead_unmeasured", f"restore the stage timing output: {error}"
        ) from error


@contextlib.contextmanager
def _workshop_named(out: Path, nodes: Sequence[str]) -> Iterator[None]:
    """Give the Workshop adapter exact commit obligations through its named-test input."""
    if not nodes:
        yield
        return
    name = "ALPHALATTICE_PIPELINE_NAMED_TESTS"
    previous = os.environ.get(name)
    raw = previous or "[]"
    try:
        if raw.startswith("@"):
            path = Path(raw[1:])
            if not path.is_absolute():
                raise ValueError("the named test input must be an absolute path")
            raw = path.read_text(encoding="utf-8")
        named = selection(json.loads(raw))
        handoff = (out / "commit-obligations.json").absolute()
        handoff.write_text(json.dumps(list(dict.fromkeys((*named, *nodes)))), encoding="utf-8")
    except (OSError, ValueError, TypeError, UnicodeError) as error:
        raise DefinitionError("pipeline.size_selection_unmeasured", str(error)) from error
    os.environ[name] = f"@{handoff}"
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = previous


def run(
    root: Path,
    name: str,
    *,
    host: str,
    out: Path,
    base: str,
    workers: int,
    command: Sequence[str],
    paths: Sequence[Path] = (),
    required_tests: Sequence[str] = (),
    cache_options: Options | None = None,
    line: str = "pipeline",
) -> dict[str, Any]:
    """Run one stage into ``out`` and return its receipt's summary; ``out`` holds one run."""
    observed_start = perf_counter()
    started, definition = time.monotonic(), load(root)
    stage, provides = definition.stage(name), plugins(paths)
    providers = resolve(definition, stage, host, provides)
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise DefinitionError(
            "pipeline.out_used", f"{out} already holds a run; give each stage run its own --out"
        )
    try:
        required = selection(required_tests)
    except ValueError as error:
        raise DefinitionError("pipeline.stage_invalid", str(error)) from None
    workspace = _workspace(root, base, required)
    selected, size_record = _size_selection(name, workspace, required, root)
    cost_configuration = _cost_configuration(root, name, host)
    if required and name != "commit":
        raise DefinitionError("pipeline.stage_invalid", "required cost checks belong to commit")
    (out / "logs").mkdir(parents=True, exist_ok=True)
    _write_size_selection(out, size_record)
    steps = [{"step": {"row": row}} for row in stage.rows]
    children: list[dict[str, Any]] = [
        {"workspace": {}},
        {"configuration": {}},
        *steps,
        {"metrics": {}},
    ]
    writer = Writer(
        out / "receipt.jsonl", {"stage": name, "host": host, "command": [*command]}, children
    )
    writer.write({"workspace": {}}, workspace)
    configuration: dict[str, Any] = {"definition": PATH, "definition_sha256": definition.sha256}
    configuration |= {"rows": list(stage.rows), "providers": providers, "workers": workers}
    configuration |= cost_configuration
    stop = stage.bound_minutes * 60
    writer.write({"configuration": {}}, configuration | {"bound_seconds": stop})
    deadline = started + stop
    context = Context(
        root,
        workspace["base"],
        out,
        host,
        workers,
        deadline,
        definition,
        name,
        selected,
        cache_options or Options(),
        {"line": line, "head": workspace["head"], "invocation": writer.invocation, "at": _now()},
    )
    row_seconds: dict[str, float] = {}
    complete = False
    try:
        try:  # an interrupted run leaves its receipt without finished, which counts as none
            obligations = (
                (*size_record["families"], *size_record["walkers"])
                if host == "workshop" and size_record
                else ()
            )
            with _workshop_named(out, obligations):
                statuses, red = _rows(writer, stage, providers, provides, context, row_seconds)
            elapsed = time.monotonic() - started
            writer.write({"metrics": {}}, {"wall_seconds": round(elapsed, 3)})
            if elapsed > stop:
                statuses.append("ERROR")
            failed = "FAIL" in statuses or red
            result = "ERROR" if "ERROR" in statuses else "FAIL" if failed else "PASS"
            over = round(elapsed, 3) > stop
            classed = (
                {"red_classes": {}, "red_class": None}
                if result == "PASS"
                else writer.red_summary(over_bound=over)
            )
            writer.finish(
                {"result": result, "exit": {"PASS": 0, "FAIL": 1}.get(result, 2), "red_nodes": red}
                | classed
            )
        finally:
            writer.stream.close()
        summary = verify(
            out / "receipt.jsonl", required_tests=required, within_limits=bool(required)
        )
        complete = True
        return summary
    finally:
        try:
            wall = round(perf_counter() - observed_start, 3)
            reported = sum(row_seconds.values())
            timing = {
                "scope": "stage invocation through receipt verification; sidecar write excluded",
                "complete": complete,
                "wall_seconds": wall,
                "rows": row_seconds,
                "unattributed_seconds": round(max(0.0, wall - reported), 3),
                "overlap_seconds": round(max(0.0, reported - wall), 3),
            }
            (out / "wall-timing.json").write_text(json.dumps(timing) + "\n", encoding="utf-8")
        except Exception as error:
            with contextlib.suppress(Exception):
                print(f"stage timing unavailable: {error}", file=sys.stderr)


def _rows(
    writer: Writer,
    stage: Stage,
    providers: dict[str, str],
    provides: Mapping[str, Mapping[str, Adapter]],
    context: Context,
    row_seconds: dict[str, float],
) -> tuple[list[str], list[str]]:
    """Run every row by its provider and write its step; the statuses and red nodes."""
    statuses: list[str] = []
    red: list[str] = []
    for row in (context.definition.rows[r] for r in stage.rows):
        provider = providers[row.id]
        if provider == SKIPPED or provider.startswith("ci.yml:"):
            step: dict[str, Any] = {"status": "SKIPPED_BY_HOST", "exit": None, "seconds": 0.0}
            events: Path | None = None
        else:
            adapter = _product if provider == "product" else provides[provider][row.id]
            step, events = adapter(row, context)
        step |= {"provider": provider}
        row_seconds[row.id] = step["seconds"]
        statuses.append(step["status"])
        line = f"{row.id:<16} {step['status']:<16} {step['seconds']:>7.1f} s  {provider}"
        print(line, file=sys.stderr, flush=True)
        if events is None:
            writer.write({"step": {"row": row.id}}, step)
        else:
            red += writer.tests(row.id, step, events)
    return statuses, red


def _product(row: Row, context: Context) -> Outcome:
    """The product's adapter: a command row's ``run``, or a pytest row's public selection."""
    log = context.out / "logs" / f"{row.id}.log"
    if row.kind == "command":
        substitutions = {"{python}": sys.executable, "{base}": context.base}
        argv = [substitutions.get(word, word) for word in row.run]
        return _call(argv, log, context, {}), None
    events = context.out / f"{row.id}-events.jsonl"
    events.touch()
    argv = [sys.executable, "-m", "pytest", *row.public, "-n", str(context.workers)]
    required = context.required_tests if row.id == "tests" else ()
    argv += [
        n
        for n in required
        if not any(
            "::" not in p and Path(n.split("::", 1)[0]).is_relative_to(p) for p in row.public
        )
    ]
    argv += ["-m", "not real_evidence", "--basetemp", str(context.out / "basetemp")]
    for plugin in row.plugins:
        argv += ["-p", context.definition.rows[plugin].module]
    source = os.pathsep.join([str(context.root / "src"), os.environ.get("PYTHONPATH", "")])
    env = {
        "ALPHALATTICE_PIPELINE_EVENTS": str(events),
        "PYTHONPATH": source,
        "ALPHALATTICE_PIPELINE_REQUIRED_TESTS": json.dumps(required),
    }
    return _call(argv, log, context, env), events


def _call(argv: list[str], log: Path, context: Context, env: dict[str, str]) -> dict[str, Any]:
    """Run one row's process within the stage's deadline; its output goes to the row's log."""
    began = time.monotonic()
    stopped = None
    # A row's product roots are the stage's own unless it names its own: never an inherited
    # person's root, nor the person's folders a root left unset falls back to (1207-L-12). The
    # test host's verified shared model kit stays the store it was given with (model_store_root).
    roots = owned_roots(context.out / "roots")
    store = os.environ.get("ALPHALATTICE_MODEL_STORE", "")
    kit = os.environ.get("ALPHALATTICE_TEST_MODEL_KIT", "")
    if store and kit and os.path.realpath(store) == os.path.realpath(kit):
        roots["ALPHALATTICE_MODEL_STORE"] = store
    environment = {**os.environ, **roots, **env, "ALPHALATTICE_PIPELINE_STAGE": context.stage}
    with log.open("w", encoding="utf-8") as stream:
        try:
            process = spawn.run(
                argv,
                cwd=context.root,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=stream,
                stderr=subprocess.STDOUT,
                timeout=max(1.0, context.deadline - began),
            )
            code: int | None = process.returncode
            status = "PASS" if code == 0 else "FAIL"
        except subprocess.TimeoutExpired:
            stopped = "bound"
            stream.write(f"stopped at the stage's bound, {context.deadline - began:.0f} s on\n")
            status, code = "ERROR", None
        except spawn.TreeNotStopped as error:
            stream.write(f"pipeline.child_reap_timeout: {error}\n")
            status, code, stopped = "ERROR", None, "reap"
        except OSError as error:
            stream.write(f"{argv[0]}: {error}\n")
            status, code, stopped = "ERROR", None, "launch"
    if status != "PASS":
        tail = log.read_text("utf-8", errors="replace").splitlines()[-40:]
        print("\n".join([f"--- {log.name} ({status}), last lines:", *tail]), file=sys.stderr)
    step = {"status": status, "exit": code, "seconds": round(time.monotonic() - began, 3)}
    return step | ({"stopped": stopped} if stopped else {})


def _workspace(root: Path, base: str, required_tests: Sequence[str] = ()) -> dict[str, Any]:
    """The checkout's head, the merge base with ``base``, and whether its tree is clean."""

    def git(*words: str) -> str:
        try:
            done = spawn.run(
                ["git", *words],
                cwd=root,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=60,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            why = done.stderr.strip() if done.returncode else ""
        except (OSError, subprocess.TimeoutExpired) as error:
            raise DefinitionError(
                "pipeline.workspace_unreadable", f"git {words[0]}: {error}; restore Git and retry"
            ) from None
        if why or done.returncode:
            raise DefinitionError(
                "pipeline.workspace_unreadable",
                f"git {' '.join(words)}: {why}; run it in a Git checkout, with --base a commit "
                "or branch it has (HEAD in a shallow clone)",
            )
        return done.stdout.strip()

    head = git("rev-parse", "HEAD")
    if required_tests and git(
        "log", "-1", "--format=%(trailers:key=Change-Kind,valueonly)", head
    ).split() != ["cost"]:
        raise DefinitionError(
            "pipeline.stage_invalid", "required named tests need Change-Kind: cost"
        )
    merged = git("merge-base", git("rev-parse", "--verify", f"{base}^{{commit}}"), head)
    return {
        "repo": "product",
        "base": merged,
        "head": head,
        "clean": not git("status", "--porcelain"),
    }
