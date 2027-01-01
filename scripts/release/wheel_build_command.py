"""Setuptools commands for the release wheel's metadata and installed content.

The isolated build has no AlphaLattice installed, so this entry alone puts the checkout and
its src on sys.path and imports setuptools; every other reader imports wheel_build, which
changes no interpreter state."""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from setuptools.command.build_py import build_py
from setuptools.command.egg_info import egg_info

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
from scripts.release.method_guides import check_guides  # noqa: E402
from scripts.release.wheel_build import (  # noqa: E402
    MANIFEST,
    RELEASE_DESCRIPTION,
    check_dependency_uses,
    checked_runtime_lock,
    resource_files,
    runtime_overrides,
    runtime_requirements,
)

from alphalattice.kernel.identity import integrity_blake3_path  # noqa: E402

README_LINK = re.compile(
    r"(?P<code>(?P<ticks>`+).*?(?P=ticks))"
    r"|(?P<opening>!\[[^\]\n]*\]\(|\]\()(?P<destination><[^>\n]+>|[^\s)]+)"
    r"|(?P<html><(?:a|img|source)\s[^>]*>)",
    re.DOTALL | re.IGNORECASE,
)
HTML_URL = re.compile(
    r"""(?P<attribute>\s(?P<kind>href|src|srcset)\s*=\s*)(?P<quote>['"])(?P<value>.*?)(?P=quote)""",
    re.IGNORECASE,
)


def _readme_description(readme: str, ref: str) -> str:
    """Keep README markup and rebase its destinations for readers on a package index."""
    pages = f"https://github.com/xinglin-li/alphalattice/blob/{ref}/"
    images = f"https://raw.githubusercontent.com/xinglin-li/alphalattice/{ref}/"

    def absolute(destination: str, base: str) -> str:
        url = urlsplit(destination)
        if url.scheme or url.netloc:
            return destination
        return urljoin(base, "README.md" + destination if not url.path else destination.lstrip("/"))

    def html_destination(match: re.Match[str]) -> str:
        attribute, kind, quote, value = match.groups()
        if kind.lower() == "srcset":
            value = re.sub(
                r"(^|,\s*)([^,\s]+)", lambda item: item[1] + absolute(item[2], images), value
            )
        else:
            value = absolute(value, pages if kind.lower() == "href" else images)
        return f"{attribute}{quote}{value}{quote}"

    def destination(match: re.Match[str]) -> str:
        if match["code"]:
            return match[0]
        if match["html"]:
            return HTML_URL.sub(html_destination, match[0])
        opening, value = match["opening"], match["destination"]
        base = images if opening.startswith("!") else pages
        if value.startswith("<"):
            return f"{opening}<{absolute(value[1:-1], base)}>"
        return opening + absolute(value, base)

    return README_LINK.sub(destination, readme)


class EggInfo(egg_info):
    """Build both prepared and final wheel metadata from the same description."""

    def run(self) -> None:
        metadata = self.distribution.metadata
        ref = f"v{metadata.get_version()}" if os.environ.get(RELEASE_DESCRIPTION) == "1" else "main"
        metadata.long_description = _readme_description(metadata.long_description, ref)
        super().run()


class BuildPy(build_py):
    """Build product modules and their declared data for an installed wheel."""

    def run(self) -> None:
        if not self.editable_mode:
            from scripts.build_local_web_ui import render_outputs, stale_outputs

            shipped_modules = {
                Path(path).absolute().relative_to(ROOT).as_posix()
                for _, _, path in self.find_all_modules()
            }
            check_dependency_uses(ROOT, shipped_modules)
            check_guides(ROOT)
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
        from scripts.release.agent_app_files import build

        from alphalattice.capabilities.domain_contracts.runtime_resources import AGENT_APP_FILES

        build(target / AGENT_APP_FILES)
