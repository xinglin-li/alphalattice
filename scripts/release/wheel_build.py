"""Setuptools build command carrying explicit runtime data without private checkout files."""

from __future__ import annotations

import json
import re
import shutil
import sys
import tomllib
from pathlib import Path

from setuptools.command.build_py import build_py

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
from alphalattice.capabilities.domain_contracts import runtime_resources, spawn  # noqa: E402
from alphalattice.kernel.identity import integrity_blake3_path  # noqa: E402

MANIFEST = ROOT / runtime_resources.RUNTIME_MANIFEST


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
        raise ValueError(f"wheel.requirement_unreadable:{requirement}")
    return re.sub(r"[-_.]+", "-", found.group(1)).lower()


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


class BuildPy(build_py):
    """Build product modules and their declared data for an installed wheel."""

    def run(self) -> None:
        if not self.editable_mode:
            from scripts.build_local_web_ui import render_outputs, stale_outputs

            if stale := stale_outputs(render_outputs()):
                raise ValueError(
                    f"local_web.assets_stale: {', '.join(stale)}. "
                    "Run python scripts/build_local_web_ui.py --product before building the wheel."
                )
            staging = Path(self.build_lib).resolve() / "alphalattice"
            if not staging.is_relative_to((ROOT / "build").resolve()):
                raise ValueError("wheel.staging_path_outside_build")
            if staging.exists():
                shutil.rmtree(staging)
        super().run()
        if self.editable_mode:
            return
        target = Path(self.build_lib) / "alphalattice" / "_runtime"
        for relative in resource_files():
            destination = target / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / relative, destination)
        document = json.loads(MANIFEST.read_text(encoding="utf-8"))
        hashes = {
            path: integrity_blake3_path(ROOT / path)
            for path in sorted(document["development_source_hashes"])
        }
        (target / "config/release/source-hashes.json").write_text(
            json.dumps(hashes, sort_keys=True, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        (target / "config/release/runtime-requirements.txt").write_text(
            runtime_requirements(), encoding="utf-8", newline="\n"
        )
        (target / "config/release/runtime-overrides.txt").write_text(
            runtime_overrides(), encoding="utf-8", newline="\n"
        )
