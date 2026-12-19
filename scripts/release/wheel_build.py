"""Setuptools build command carrying explicit runtime data without private checkout files."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Callable
from pathlib import Path

from setuptools.command.build_py import build_py

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
from alphalattice.capabilities.domain_contracts import runtime_resources, spawn  # noqa: E402
from alphalattice.kernel.config import maintainer_entry  # noqa: E402
from alphalattice.kernel.identity import integrity_blake3_path  # noqa: E402

MANIFEST = ROOT / runtime_resources.RUNTIME_MANIFEST
LOCK_FILES = ("uv.lock", "config/requirements-retrieval.lock")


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


class BuildPy(build_py):
    """Build product modules and their declared data for an installed wheel."""

    def run(self) -> None:
        if not self.editable_mode:
            from scripts.build_local_web_ui import render_outputs, stale_outputs

            if stale := stale_outputs(render_outputs()):
                raise ValueError(
                    f"install_smoke.assets_stale: local_web.assets_stale: {', '.join(stale)}. "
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
        checked_runtime_lock(ROOT, lambda name: (target / name).read_bytes())


def build_release(output: Path) -> Path:
    """Build the release wheel once and write its recorded sidecars beside it."""
    from scripts.release import install_smoke

    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    if any(path.suffix == ".whl" for path in output.iterdir()):
        raise ValueError(f"install_smoke.wheel_already_built: {output}")
    install_smoke.run(["uv", "build", "--no-sources", "--wheel", "--out-dir", str(output)], ROOT)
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
