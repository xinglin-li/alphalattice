"""What a finished test left changed in its interpreter, the import path or the working
directory: named for that test, and put back so no later test inherits it; and the roots a run's
own product processes take, so none reaches the person's folders."""

from __future__ import annotations

import os
import sys
from pathlib import Path

State = tuple[list[str], str]


def interpreter_state() -> State:
    """The import path and the working directory, as a test starts."""
    return list(sys.path), os.getcwd()


def _paths(entries: list[str]) -> set[str]:
    return {os.path.normcase(os.path.abspath(entry)) for entry in entries if entry}


def interpreter_leak(nodeid: str, before: State) -> str:
    """The test's leak by name, or "" when it left nothing; the state is put back either way."""
    path, cwd = before
    added = sorted(_paths(sys.path) - _paths(path))
    removed = sorted(_paths(path) - _paths(sys.path))
    moved = os.getcwd() != cwd
    sys.path[:] = path
    os.chdir(cwd)
    changes = [f"sys.path gained {added}"] if added else []
    changes += [f"sys.path lost {removed}"] if removed else []
    changes += [f"the working directory moved from {cwd}"] if moved else []
    if not changes:
        return ""
    return (
        f"tests.interpreter_state_leaked: {nodeid} left {'; '.join(changes)}; change them "
        "through monkeypatch (syspath_prepend, chdir), which puts them back"
    )


ROOTS = (
    "ALPHALATTICE_DATA_ROOT",
    "ALPHALATTICE_BACKUP_ROOT",
    "ALPHALATTICE_CACHE_ROOT",
    "ALPHALATTICE_MODEL_STORE",
)
LOCAL_DATA = "LOCALAPPDATA" if os.name == "nt" else "XDG_DATA_HOME"


def owned_roots(base: Path, *, local: bool = False) -> dict[str, str]:
    """AlphaLattice's own roots for a product process started for a run, a stage row or a
    real-use leg, under ``base``, each of which it would otherwise take from the person's own
    folders: the data, backup, cache and model-store roots; with ``local``, the local application
    data (the XDG data folder on POSIX), made here. Never an agent's home or config directory."""
    base = Path(os.path.realpath(base))
    places = dict(zip(ROOTS, (base / name for name in _NAMES), strict=True))
    if local:
        folder = "AppData/Local" if os.name == "nt" else ".local/share"
        places[LOCAL_DATA] = base / "home" / folder
        places[LOCAL_DATA].mkdir(parents=True, exist_ok=True)
    return {name: str(path) for name, path in places.items()}


_NAMES = ("data-root", "backup-root", "cache-root", "model-store")
