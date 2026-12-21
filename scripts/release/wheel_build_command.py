"""The release wheel's setuptools build_py command (pyproject [tool.setuptools.cmdclass]).

The isolated build has no AlphaLattice installed, so this entry alone puts the checkout and
its src on sys.path and imports setuptools; every other reader imports wheel_build, which
changes no interpreter state."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

from setuptools.command.build_py import build_py

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
from scripts.release.wheel_build import (  # noqa: E402
    MANIFEST,
    checked_runtime_lock,
    resource_files,
    runtime_overrides,
    runtime_requirements,
)

from alphalattice.kernel.identity import integrity_blake3_path  # noqa: E402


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
