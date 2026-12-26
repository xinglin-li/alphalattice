"""First-use setup and confined workspace discovery for pytest and the QA Host."""

from __future__ import annotations

import os
import shutil
import sys
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import TYPE_CHECKING, cast
from unittest.mock import patch

if TYPE_CHECKING:
    from alphalattice.control.product_host.composition.research_workspace import (
        ResearchWorkspaceManifest,
    )

PROJECT_ROOT: ContextVar[Path | None] = ContextVar("pytest_project_root", default=None)


def require_search_models(reviews: bool = True) -> None:
    """Refuse by name, before anything is built, a case that `reviews` recorded Evidence where
    the model store lacks a search model: a served Host reads its filings with the real ones."""
    from alphalattice.capabilities.knowledge import model_store

    store = model_store.default_store_root()
    for pack in model_store.RETRIEVAL_STORE_PACKS if reviews else ():
        if not model_store.pack_directory(store, pack).is_dir():
            raise RuntimeError(
                f"tests.search_models_missing: {store} holds no {pack.directory_name}; set "
                "ALPHALATTICE_MODEL_STORE and ALPHALATTICE_TEST_MODEL_KIT to one store that "
                'does (a node leg\'s "profile": "nightly" sets both)'
            )


@contextmanager
def setup_done(root: Path) -> Iterator[dict[str, str]]:
    """Provide the CLI, in-process retrieval loaders and a subprocess stub environment."""
    stub = root / "setup-done"
    (stub / "fastembed").mkdir(parents=True, exist_ok=True)
    (stub / "fastembed" / "__init__.py").write_text("", encoding="utf-8")
    launcher = shutil.which("alphalattice", path=str(Path(sys.executable).parent))
    if launcher is None:
        raise RuntimeError("setup_done: the active environment has no alphalattice launcher")
    shutil.copy2(launcher, stub / Path(launcher).name)
    env = {
        "PATH": os.pathsep.join(
            (str(stub), str(Path(sys.executable).parent), os.environ.get("PATH", ""))
        ),
        "PYTHONPATH": str(stub) + os.pathsep + os.environ.get("PYTHONPATH", ""),
    }
    with ExitStack() as stack:
        for target in (
            "alphalattice.control.product_host.composition.evidence_authority_setup.load",
            "alphalattice.interface.local_application.retrieval_environment.available",
            "alphalattice.interface.local_application.retrieval_environment.load",
        ):
            stack.enter_context(patch(target, lambda: True))
        yield env


@contextmanager
def project_scope(
    root: Path, temporary_root: Path | None = None, *, host_reads: bool = True
) -> Iterator[None]:
    """Confine discovery; a guarded unit needs the context, never a Host read adapter."""
    allowed = (temporary_root or PROJECT_ROOT.get() or root).resolve()
    assert root.resolve().is_relative_to(allowed), "project_outside_test_root"
    token = PROJECT_ROOT.set(allowed)
    try:
        if not host_reads:
            yield
            return
        from alphalattice.control.product_host.composition import first_use_road

        project, read = (
            first_use_road.session_project,
            first_use_road.read_research_workspace_manifest,
        )

        def scoped_project(start: Path, host: str | None) -> Path:
            if start == Path.cwd() and not start.resolve().is_relative_to(
                PROJECT_ROOT.get() or allowed
            ):
                start = root
            found = Path(project(start, host))
            assert found.resolve().is_relative_to(PROJECT_ROOT.get() or allowed), (
                f"project_outside_test_root: {found}"
            )
            return found

        def scoped_read(workspace: Path) -> ResearchWorkspaceManifest:
            assert workspace.resolve().is_relative_to(PROJECT_ROOT.get() or allowed), (
                f"project_outside_test_root: {workspace}"
            )
            return cast("ResearchWorkspaceManifest", read(workspace))

        with (
            patch.object(first_use_road, "session_project", scoped_project),
            patch.object(first_use_road, "read_research_workspace_manifest", scoped_read),
        ):
            yield
    finally:
        PROJECT_ROOT.reset(token)
