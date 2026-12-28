"""The release wheel's runtime data and its build: the runtime lock export, the resolver
overrides, the resource files and the release build. Importing it changes no interpreter
state; setuptools' command, which needs the checkout on sys.path in the isolated build, is
scripts/release/wheel_build_command.py."""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import subprocess
import tomllib
from collections.abc import Callable, Iterator, Set
from pathlib import Path

from alphalattice.capabilities.domain_contracts import runtime_resources, spawn
from alphalattice.kernel.config import maintainer_entry

ROOT = Path(__file__).resolve().parents[2]

MANIFEST = ROOT / runtime_resources.RUNTIME_MANIFEST
LOCK_FILES = ("uv.lock", "config/requirements-retrieval.lock")
RELEASE_DESCRIPTION = "ALPHALATTICE_WHEEL_RELEASE_DESCRIPTION"
SCRIPT_LIBRARIES = runtime_resources.SCRIPT_LIBRARIES_RESOURCE.removeprefix("src/")


def runtime_requirements(root: Path = ROOT) -> str:
    """Export the accepted runtime lock, then the retrieval additions it lacks.

    Every documented launcher passes this file, so its environment holds the retrieval runtime
    from the start and first use offers no setup. A package both files pin keeps the lock's
    version: the lock is what CI and the development replay run.
    """
    result = spawn.run(
        [
            "uv",
            "export",
            "--locked",
            "--offline",
            "--all-extras",
            "--no-dev",
            "--no-emit-project",
            "--no-hashes",
            "--no-annotate",
            "--no-header",
        ],
        cwd=root,
        text=True,
        capture_output=True,
        check=True,
    )
    locked = {_name(line) for line in result.stdout.splitlines() if line[:1].isalnum()}
    additions = (root / "config" / "requirements-retrieval.lock").read_text(encoding="utf-8")
    added = [line for line in additions.splitlines() if line.strip() and _name(line) not in locked]
    return result.stdout + "".join(line + "\n" for line in added)


def _name(requirement: str) -> str:
    """A requirement line's project name, normalized as PEP 503 compares names."""
    found = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", requirement)
    if found is None:
        raise ValueError(f"install_smoke.lock_pin_invalid: {requirement}")
    return re.sub(r"[-_.]+", "-", found.group(1)).lower()


def _runtime_nodes(node: ast.AST, type_checks: set[str]) -> Iterator[ast.AST]:
    """Traverse the source without counting calls in type-only branches."""
    yield node
    children = ast.iter_child_nodes(node)
    if isinstance(node, (ast.If, ast.IfExp)):
        test = ast.unparse(node.test)
        branch = None
        if test in type_checks or test == "False":
            branch = node.orelse
        elif test == "True" or (test.startswith("not ") and test[4:] in type_checks):
            branch = node.body
        elif any(
            ast.unparse(part) in type_checks
            for part in ast.walk(node.test)
            if isinstance(part, (ast.Name, ast.Attribute))
        ):
            # A compound typing guard does not prove a loader in either arm.
            return
        if branch is not None:
            children = iter(branch if isinstance(branch, list) else (branch,))
    for child in children:
        yield from _runtime_nodes(child, type_checks)


def _named_load(tree: ast.Module, module: str) -> bool:
    """Read a literal module name passed to the import owner."""
    type_checks = {"TYPE_CHECKING", "typing.TYPE_CHECKING"}
    for statement in tree.body:
        if isinstance(statement, ast.ImportFrom) and statement.module == "typing":
            type_checks.update(
                alias.asname
                for alias in statement.names
                if alias.name == "TYPE_CHECKING" and alias.asname
            )
        if isinstance(statement, ast.Import):
            type_checks.update(
                f"{alias.asname}.TYPE_CHECKING"
                for alias in statement.names
                if alias.name == "typing" and alias.asname
            )
    return any(
        isinstance(call, ast.Call)
        and (
            (isinstance(call.func, ast.Name) and call.func.id in ("import_module", "__import__"))
            or (
                isinstance(call.func, ast.Attribute)
                and isinstance(call.func.value, ast.Name)
                and call.func.value.id == "importlib"
                and call.func.attr == "import_module"
            )
        )
        and call.args
        and isinstance(call.args[0], ast.Constant)
        and call.args[0].value == module
        for call in _runtime_nodes(tree, type_checks)
    )


def check_dependency_uses(root: Path, shipped_modules: Set[str]) -> None:
    """Resolve the release's DEP002 reasons and refuse a lost loader by name."""
    settings_path = root / "pyproject.toml"
    catalog_path = root / "src" / SCRIPT_LIBRARIES
    settings = tomllib.loads(settings_path.read_text(encoding="utf-8"))
    libraries = json.loads(catalog_path.read_bytes())
    project, tools = settings["project"], settings["tool"]
    extra_groups = project["optional-dependencies"].values()
    declared = {_name(one) for group in (project["dependencies"], *extra_groups) for one in group}
    exceptions = set(tools["deptry"]["per_rule_ignores"]["DEP002"])
    uses = tools["alphalattice"]["dependency-uses"]

    if unknown := (exceptions | libraries.keys()) - declared:
        raise ValueError(f"wheel.dependency_not_declared: {', '.join(sorted(unknown))}")
    if missing := exceptions - uses.keys() - libraries.keys():
        raise ValueError(f"wheel.dependency_use_missing: {', '.join(sorted(missing))}")
    if unused := uses.keys() - exceptions:
        raise ValueError(f"wheel.dependency_excuse_stale: {', '.join(sorted(unused))}")
    if blank := sorted(
        name for name, entry in (uses | libraries).items() if not entry["use"].strip()
    ):
        raise ValueError(f"wheel.dependency_use_missing: {', '.join(blank)}")
    for name, use in uses.items():
        if relative := use.get("loader"):
            if relative not in shipped_modules:
                raise ValueError(f"wheel.dependency_loader_unshipped: {name}: {relative}")
            loader = root / relative
            try:
                tree = ast.parse(loader.read_text(encoding="utf-8"), filename=relative)
            except (OSError, SyntaxError) as error:
                raise ValueError(
                    f"wheel.dependency_loader_unreadable: {name}: {relative}"
                ) from error
            if not _named_load(tree, use["module"]):
                raise ValueError(f"wheel.dependency_loader_stale: {name}: {relative}")


def runtime_overrides(root: Path = ROOT) -> str:
    """Carry the project's resolver overrides into the tool install."""
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    return "".join(override + "\n" for override in project["tool"]["uv"]["override-dependencies"])


def resource_files(root: Path = ROOT) -> tuple[str, ...]:
    """Enumerate the distribution's exact external resource inputs deterministically."""
    paths = runtime_resources.external_resource_files(root)
    for path in paths:
        if not runtime_resources.resource_path(root, path).is_file():
            raise FileNotFoundError(f"wheel.runtime_resource_missing:{path}")
    return paths


def checked_runtime_lock(root: Path, embedded: Callable[[str], bytes]) -> None:
    """Bind the exported runtime to the lock inputs carried by this wheel."""
    for name in LOCK_FILES:
        try:
            matches = embedded(name) == (root / name).read_bytes()
        except (KeyError, OSError) as error:
            raise ValueError(f"install_smoke.lock_unreadable: {name}: {error}") from error
        if not matches:
            raise ValueError(f"install_smoke.lock_mismatch: {name} differs from the wheel's copy")


def build_release(output: Path) -> Path:
    """Build the release wheel once and write its recorded sidecars beside it."""
    from scripts.release import install_smoke
    from scripts.release.method_guides import check_api_sources

    from alphalattice.capabilities.knowledge.methods import methods, missing_library_objects

    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    if any(path.suffix == ".whl" for path in output.iterdir()):
        raise ValueError(f"install_smoke.wheel_already_built: {output}")
    missing = {
        key: absent
        for key, record in methods().items()
        if (absent := missing_library_objects(record))
    }
    if missing:
        raise ValueError(f"guide.installed_api_missing: {missing}")
    check_api_sources(ROOT)
    install_smoke.run(
        ["uv", "build", "--offline", "--no-sources", "--wheel", "--out-dir", str(output)],
        ROOT,
        env=os.environ | {RELEASE_DESCRIPTION: "1"},
    )
    wheels = [path for path in output.iterdir() if path.suffix == ".whl"]
    if len(wheels) != 1:
        raise ValueError(
            f"install_smoke.wheel_count: expected one wheel in {output}, found {len(wheels)}"
        )
    install_smoke.write_sidecars(wheels[0], output, lock_root=ROOT)
    return wheels[0]


@maintainer_entry
def main() -> None:
    parser = argparse.ArgumentParser(description="Build the wheel and its release assets.")
    parser.add_argument("--out", required=True, type=Path)
    try:
        print(build_release(parser.parse_args().out))
    except (OSError, ValueError) as error:
        raise SystemExit(str(error)) from error
    except subprocess.CalledProcessError as error:
        raise SystemExit(f"install_smoke.build_failed: {error.stderr or error.stdout}") from error


if __name__ == "__main__":
    main()
