"""Read and bind one Workbench asset snapshot, validating source-checkout builds before serving."""

from __future__ import annotations

import importlib.util
import json
from collections.abc import Mapping
from http import HTTPStatus
from pathlib import Path
from typing import Any, cast

from alphalattice.capabilities.domain_contracts.page_frame import page_frame

from .web import LocalWebApplication, LocalWebResponse

TYPES = {
    "workbench.html": "text/html; charset=utf-8",
    "workbench-prelude.js": "text/javascript; charset=utf-8",
    "workbench.css": "text/css; charset=utf-8",
    "workbench.js": "text/javascript; charset=utf-8",
    "workbench.zh.js": "text/javascript; charset=utf-8",
    "fonts/inter-latin.woff2": "font/woff2",
    "fonts/geist-mono-latin.woff2": "font/woff2",
    "fonts/noto-sans-sc.woff2": "font/woff2",
}


ROOT = Path(__file__).resolve().parent / "assets"
"""Where the Workbench's built files are served from."""


def workbench_current(root: Path = ROOT) -> bool:
    """Whether serve would take these built files (`built_files`), read before serve starts."""
    try:
        built_files(root)
    except ValueError:  # local_web.assets_stale
        return False
    return True


def serve_assets(web: LocalWebApplication, root: Path, *, workspace: Path) -> None:
    """Bind bytes once; source checkouts refuse stale outputs, wheels use their packaged build."""
    built = built_files(root)
    try:
        manifest = json.loads(built.get("workbench-manifest.json", b"{}"))
    except ValueError:
        manifest = {}
    shell = built["workbench.html"].decode("utf-8")

    @web.route("GET", "/", traced=False, workspace_admission=False, control=True)
    @web.route("GET", "/workbench.html", traced=False, workspace_admission=False, control=True)
    def workspace_page(_query: Mapping[str, list[str]], _payload: dict[str, Any]) -> object:
        return LocalWebResponse(
            HTTPStatus.OK, page_frame(workspace, shell).encode("utf-8"), TYPES["workbench.html"]
        )

    # What anyone else gets at the same addresses: the page that says how to open the Workbench.
    built["workbench.html"] = page_frame(None, shell).encode("utf-8")
    web.add_asset("/", built["workbench.html"], TYPES["workbench.html"])
    for name, content_type in TYPES.items():
        if name not in built:
            continue
        web.add_asset(f"/{name}", built[name], content_type)
        hashed = manifest.get(name) if isinstance(manifest, dict) else None
        if isinstance(hashed, str) and hashed != f"/{name}":
            web.add_asset(hashed, built[name], content_type, immutable=True)
    web.add_asset("/favicon.ico", b"", "image/x-icon")


def built_files(root: Path) -> dict[str, bytes]:
    """Read the complete build and check source freshness when a builder is available."""
    names = (*TYPES, "workbench-manifest.json")
    built = {name: (root / name).read_bytes() for name in names if (root / name).is_file()}
    if not all(built.get(name) for name in names):
        raise ValueError("local_web.assets_stale")
    script = Path(__file__).resolve().parents[4] / "scripts/build_local_web_ui.py"
    if script.is_file():
        spec = importlib.util.spec_from_file_location("workbench_source_build", script)
        assert spec is not None and spec.loader is not None
        renderer = cast(Any, importlib.util.module_from_spec(spec))
        spec.loader.exec_module(renderer)
        renderer.ASSETS = root
        expected = renderer.render_outputs(
            fonts={name: built[name] for name in TYPES if name.startswith("fonts/")}
        )
        if any(built.get(name) != data for name, data in expected.items()):
            raise ValueError("local_web.assets_stale")
    return built
