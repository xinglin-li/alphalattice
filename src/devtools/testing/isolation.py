"""What a finished test left changed in its interpreter, the import path or the working
directory: named for that test, and put back so no later test inherits it; and the roots a run's
own product processes take, so none reaches the person's folders."""

from __future__ import annotations

import os
import shutil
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


def history_leak(nodeid: str, root: str, left_recording: bool) -> str:
    """A history the test left recording, by name, or "": left on, it would be every later test's
    data root on this worker, so the root fixture closes it and fails the test that left it."""
    if not left_recording:
        return ""
    return (
        f"tests.history_left_recording: {nodeid} left the Host's history recording on its root "
        f"{root}; release it (history.release_history, or the Host's stop) before the test ends"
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


def fresh_tools(
    out: Path, *, child_temp: Path | None = None
) -> tuple[dict[str, str], dict[str, object]]:
    """Give this run its own tool installation without changing the desktop's live tools."""
    env = dict(os.environ)
    directories = list(dict.fromkeys(env.get("PATH", "").split(os.pathsep)))
    excluded = [p for p in directories if shutil.which("alphalattice", path=p)]
    tool_dir, tool_bin = out / "uv-tools", out / "uv-bin"
    cache, temporary = out / "uv-cache", child_temp or out / "child-temp"
    for directory in (tool_dir, tool_bin, cache, temporary):
        directory.mkdir(parents=True, exist_ok=True)
    cli = shutil.which("claude")
    excluded_paths = {Path(p) for p in excluded}
    for executable in (cli, shutil.which("uv"), shutil.which("uvx")):
        if executable and Path(executable).is_file() and Path(executable).parent in excluded_paths:
            target = tool_bin / Path(executable).name
            if not target.exists():
                shutil.copy2(executable, target)
    env.update(
        UV_TOOL_DIR=str(tool_dir),
        UV_TOOL_BIN_DIR=str(tool_bin),
        UV_CACHE_DIR=str(cache),
        TEMP=str(temporary),
        TMP=str(temporary),
        TMPDIR=str(temporary),
        PATH=os.pathsep.join([str(tool_bin), *(p for p in directories if p not in excluded)]),
        **owned_roots(out, local=True),  # never the person's data, backups, cache or models
    )
    return env, {
        "excluded_path_entries": excluded,
        "UV_TOOL_DIR": str(tool_dir),
        "UV_TOOL_BIN_DIR": str(tool_bin),
        "UV_CACHE_DIR": str(cache),
        "TEMP": str(temporary),
        "claude_source": cli,
    }
