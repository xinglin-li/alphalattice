"""Prove the exact local outputs that PUBLIC producers create, by parsing their source."""

from __future__ import annotations

import ast
import posixpath
from collections.abc import Collection, Iterator, Mapping
from pathlib import PurePosixPath

_BUILDER = "scripts/build_local_web_ui.py"
_SETUP = "src/alphalattice/interface/local_application/native_setup.py"
_BRIDGE = "src/alphalattice/interface/local_application/native_bridge.py"
_PERSISTENCE = "src/alphalattice/capabilities/domain_contracts/persistence.py"
_FILES = "src/alphalattice/kernel/files/__init__.py"
_ASSETS = "src/alphalattice/interface/local_application/assets"


def _tree(path: str, blobs: Mapping[str, bytes], public: Collection[str]) -> ast.Module | None:
    if path not in public or path not in blobs:
        return None
    try:
        return ast.parse(blobs[path].decode("utf-8-sig"), filename=path)
    except (SyntaxError, UnicodeError):
        return None


def _bindings(tree: ast.Module) -> dict[str, ast.expr]:
    values: dict[str, ast.expr] = {}
    repeated: set[str] = set()
    for node in tree.body:
        if not isinstance(node, ast.Assign | ast.AnnAssign) or node.value is None:
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        for target in targets:
            if isinstance(target, ast.Name):
                if target.id in values:
                    repeated.add(target.id)
                values[target.id] = node.value
    return {name: value for name, value in values.items() if name not in repeated}


def _value(node: ast.AST, names: Mapping[str, ast.expr], path: str, seen=()) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        if node.id == "__file__":
            return "/__checkout__/" + path
        if node.id in names and node.id not in seen:
            return _value(names[node.id], names, path, (*seen, node.id))
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        left, right = _value(node.left, names, path, seen), _value(node.right, names, path, seen)
        if left is not None and right is not None:
            return posixpath.normpath(posixpath.join(left, right))
    if isinstance(node, ast.Attribute) and node.attr == "parent":
        value = _value(node.value, names, path, seen)
        return posixpath.dirname(value) if value is not None else None
    if (
        isinstance(node, ast.Subscript)
        and isinstance(node.value, ast.Attribute)
        and node.value.attr == "parents"
        and isinstance(node.slice, ast.Constant)
        and isinstance(node.slice.value, int)
    ):
        value = _value(node.value.value, names, path, seen)
        if value is not None and 0 <= node.slice.value < len(PurePosixPath(value).parents):
            return str(PurePosixPath(value).parents[node.slice.value])
    if isinstance(node, ast.Call):
        if ast.unparse(node.func) in {"Path", "pathlib.Path"} and len(node.args) == 1:
            return _value(node.args[0], names, path, seen)
        if isinstance(node.func, ast.Attribute) and node.func.attr in {"resolve", "absolute"}:
            return _value(node.func.value, names, path, seen)
    return None


def _function(tree: ast.Module, name: str) -> ast.FunctionDef | None:
    found = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name]
    return found[0] if len(found) == 1 else None


def _parts(node: ast.AST) -> tuple[str, ...]:
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        return _parts(node.left) + _parts(node.right)
    if isinstance(node, ast.Name):
        return ("$" + node.id,)
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return (node.value,)
    return ("<unresolved>",)


def _imported(statements: Collection[ast.stmt], module: str, member: str) -> bool:
    """Recognize an exact import directly in a supplied scope."""
    return any(
        isinstance(node, ast.ImportFrom)
        and node.module == module
        and node.level == 0
        and any(alias.name == member and alias.asname in {None, member} for alias in node.names)
        for node in statements
    )


def _asset_loops(build: ast.FunctionDef) -> Iterator[tuple[int, ast.For]]:
    """Read direct writer loops, including the build's write inside its error handler's try."""
    for index, statement in enumerate(build.body):
        body = statement.body if isinstance(statement, ast.Try) else (statement,)
        for node in body:
            if isinstance(node, ast.For):
                yield index, node


def _passes_on(function: ast.FunctionDef | None, callee: str) -> bool:
    """The function calls ``callee`` with its own source and target, in that order."""
    return function is not None and any(
        isinstance(node, ast.Call)
        and ast.unparse(node.func) == callee
        and [_parts(arg) for arg in node.args[:2]] == [("$source",), ("$target",)]
        for node in ast.walk(function)
    )


def _asset_writer(
    build: ast.FunctionDef,
    tree: ast.Module,
    persistence: ast.Module | None,
    files: ast.Module | None,
):
    replace = _function(persistence, "replace_with_retry") if persistence is not None else None
    owner_replace = _function(files, "replace_with_retry") if files is not None else None
    # The replace stages by name itself, or passes its source and target to the files owner's.
    replaces = _passes_on(replace, "os.replace") or (
        _passes_on(replace, "files.replace_with_retry") and _passes_on(owner_replace, "os.replace")
    )
    owner = ("alphalattice.capabilities.domain_contracts.persistence", "replace_with_retry")
    local_import = _imported(build.body, *owner)
    for index, loop in _asset_loops(build):
        if ast.unparse(loop.iter) != "outputs.items()":
            continue
        if not isinstance(loop.target, ast.Tuple) or len(loop.target.elts) != 2:
            continue
        if not all(isinstance(n, ast.Name) for n in loop.target.elts):
            continue
        name, data = (n.id for n in loop.target.elts)
        calls = [
            node.value
            for node in loop.body
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call)
        ]
        for call in calls:
            if (
                isinstance(call.func, ast.Attribute)
                and call.func.attr in {"write_bytes", "write_text"}
                and _parts(call.func.value) == ("$ASSETS", "$" + name)
                and any(isinstance(n, ast.Name) and n.id == data for n in ast.walk(call))
            ):
                return call.lineno
        # A writer-local import shadows the module binding even when it comes too late.
        binding = build.body[:index] if local_import else tree.body
        if not (replaces and _imported(binding, *owner)):
            continue
        staged = {
            node.targets[0].id
            for node in loop.body
            if isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and isinstance(node.value, ast.BinOp)
            and isinstance(node.value.op, ast.Div)
            and isinstance(node.value.left, ast.Name)
            and node.value.left.id == "ASSETS"
            and isinstance(node.value.right, ast.JoinedStr)
            and any(isinstance(n, ast.Name) and n.id == name for n in ast.walk(node.value.right))
        }
        written = {
            call.func.value.id
            for call in calls
            if isinstance(call.func, ast.Attribute)
            and call.func.attr in {"write_bytes", "write_text"}
            and isinstance(call.func.value, ast.Name)
            and call.func.value.id in staged
            and any(isinstance(n, ast.Name) and n.id == data for n in ast.walk(call))
        }
        for call in calls:
            if (
                ast.unparse(call.func) == "replace_with_retry"
                and len(call.args) >= 2
                and isinstance(call.args[0], ast.Name)
                and call.args[0].id in written
                and _parts(call.args[1]) == ("$ASSETS", "$" + name)
            ):
                return call.lineno
    return None


def _binding_path(setup: ast.Module, writer: ast.FunctionDef, bind: ast.FunctionDef) -> bool:
    """Prove the one binding call uses the exact literal or unchanged default directory."""
    calls = [
        node
        for node in ast.walk(setup)
        if isinstance(node, ast.Call)
        and ast.unparse(node.func) == "_create_or_match"
        and any(
            isinstance(value, ast.Name) and value.id == "BINDING_NAME"
            for argument in (*node.args, *(keyword.value for keyword in node.keywords))
            for value in ast.walk(argument)
        )
    ]
    if (
        len(calls) != 1
        or calls[0] not in ast.walk(bind)
        or len(calls[0].args) != 3
        or _parts(calls[0].args[0]) != ("$BINDING_NAME",)
        or calls[0].keywords
        or any(isinstance(argument, ast.Starred) for argument in calls[0].args)
    ):
        return False
    paths = [
        _parts(node.value)
        for node in ast.walk(writer)
        if isinstance(node, ast.Assign)
        and any(_parts(target) == ("$path",) for target in node.targets)
    ]
    if (
        len(paths) != 1
        or sum(
            isinstance(node, ast.Name)
            and node.id == "path"
            and isinstance(node.ctx, ast.Store | ast.Del)
            for node in ast.walk(writer)
        )
        != 1
    ):
        return False
    if paths[0] == ("$root", ".codex", "$name"):
        return True
    return (
        paths[0] == ("$root", "$directory", "$name")
        and [argument.arg for argument in (*writer.args.posonlyargs, *writer.args.args)]
        == ["name", "document", "project"]
        and writer.args.vararg is None
        and writer.args.kwarg is None
        and [argument.arg for argument in writer.args.kwonlyargs] == ["directory"]
        and len(writer.args.kw_defaults) == 1
        and isinstance(writer.args.kw_defaults[0], ast.Constant)
        and writer.args.kw_defaults[0].value == ".codex"
        and not any(
            isinstance(node, ast.Name)
            and node.id == "directory"
            and isinstance(node.ctx, ast.Store | ast.Del)
            for node in ast.walk(writer)
        )
    )


def _output_declarations(
    scope: ast.FunctionDef, tree: ast.Module, limit: int, seen: tuple[str, ...] = ()
) -> list[ast.Assign]:
    """Follow the writer's mapping through an explicit, key-preserving local render.

    An unknown call, recursive helper, conditional return, changed key or filtered mapping
    supplies no output permission. The write still belongs to the original PUBLIC builder.
    """
    resets = [
        node
        for node in ast.walk(scope)
        if isinstance(node, ast.Assign | ast.AnnAssign)
        and node.lineno < limit
        and any(
            _parts(target) == ("$outputs",)
            for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
        )
    ]
    reset = max(resets, key=lambda node: node.lineno, default=None)
    if reset is not None and isinstance(reset.value, ast.Call):
        call = reset.value
        if not isinstance(call.func, ast.Name) or call.func.id in seen:
            return []
        helper = _function(tree, call.func.id)
        if helper is None:
            return []
        returns = [node for node in ast.walk(helper) if isinstance(node, ast.Return)]
        if len(returns) != 1:
            return []
        returned = returns[0]
        value = returned.value
        preserves_keys = _parts(value) == ("$outputs",)
        if isinstance(value, ast.DictComp) and len(value.generators) == 1:
            generator = value.generators[0]
            preserves_keys = (
                isinstance(generator.target, ast.Tuple)
                and len(generator.target.elts) == 2
                and all(isinstance(item, ast.Name) for item in generator.target.elts)
                and isinstance(value.key, ast.Name)
                and value.key.id == generator.target.elts[0].id
                and ast.unparse(generator.iter) == "outputs.items()"
                and not generator.ifs
                and not generator.is_async
            )
        # An opaque function handed this mutable mapping could remove its declared keys.
        opaque_mutation = any(
            isinstance(node, ast.Call) and any(_parts(arg) == ("$outputs",) for arg in node.args)
            for node in ast.walk(helper)
        )
        if not preserves_keys or opaque_mutation:
            return []
        return _output_declarations(helper, tree, returned.lineno, (*seen, call.func.id))
    first = reset.lineno if reset is not None else 0
    return [
        node
        for node in ast.walk(scope)
        if isinstance(node, ast.Assign) and first < node.lineno < limit
    ]


def generated_outputs(blobs: Mapping[str, bytes], public: Collection[str]) -> dict[str, str]:
    """Missing Workbench assets and native binding, each proved by its PUBLIC writer.

    These are exact outputs, never directory prefixes. A missing/private producer or
    constant dependency, a declaration without a write, or an existing tracked path
    supplies no permission to omit another source dependency.
    """
    result: dict[str, str] = {}
    builder = _tree(_BUILDER, blobs, public)
    if builder is not None:
        names = _bindings(builder)
        build = _function(builder, "build")
        assets = _value(names.get("ASSETS", ast.Constant(None)), names, _BUILDER)
        manifest = _value(names.get("MANIFEST", ast.Constant(None)), names, _BUILDER)
        if build is not None and assets == "/__checkout__/" + _ASSETS:
            writer = _asset_writer(
                build,
                builder,
                _tree(_PERSISTENCE, blobs, public),
                _tree(_FILES, blobs, public),
            )
            if writer is not None:
                for node in _output_declarations(build, builder, writer):
                    for target in node.targets:
                        if not isinstance(target, ast.Subscript) or _parts(target.value) != (
                            "$outputs",
                        ):
                            continue
                        name = _value(target.slice, names, _BUILDER)
                        if (
                            name == "workbench.html"
                            or name == manifest == "workbench-manifest.json"
                        ):
                            output = _ASSETS + "/" + name
                            if output not in blobs:
                                result[output] = (
                                    f"{_BUILDER}:{node.lineno}; write {_BUILDER}:{writer}"
                                )
    setup, bridge = _tree(_SETUP, blobs, public), _tree(_BRIDGE, blobs, public)
    if setup is not None and bridge is not None:
        binding = _value(
            _bindings(bridge).get("BINDING_NAME", ast.Constant(None)), _bindings(bridge), _BRIDGE
        )
        writer, bind = _function(setup, "_create_or_match"), _function(setup, "bind_session")
        if (
            binding == "native-research.local.json"
            and writer is not None
            and bind is not None
            and _imported(
                setup.body, "alphalattice.interface.local_application.native_bridge", "BINDING_NAME"
            )
            and _binding_path(setup, writer, bind)
        ):
            for node in ast.walk(writer):
                if not isinstance(node, ast.With):
                    continue
                for item in node.items:
                    call = item.context_expr
                    if (
                        isinstance(call, ast.Call)
                        and ast.unparse(call.func) == "path.open"
                        and call.args
                        and isinstance(call.args[0], ast.Constant)
                        and call.args[0].value == "xb"
                        and isinstance(item.optional_vars, ast.Name)
                        and any(
                            isinstance(n, ast.Call)
                            and ast.unparse(n.func) == item.optional_vars.id + ".write"
                            for statement in node.body
                            for n in ast.walk(statement)
                        )
                    ):
                        output = ".codex/" + binding
                        if output not in blobs:
                            result[output] = (
                                f"{_SETUP}:{call.lineno}; constant {_BRIDGE}:BINDING_NAME"
                            )
    return dict(sorted(result.items()))
