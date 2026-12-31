"""The environment a source's library stands in: apart from the product's, in the data root.

It is made in two steps, for a person decides what is fetched to their machine. `plan` asks uv
which exact packages the declared ones need for this machine, and keeps uv's own lock (PEP 751)
with each file's size and hash: nothing is fetched. `make` installs that very lock, once the
person's words came with its name. One environment is one set of declared packages and one Python,
so two sources that declare the same share it. It goes with the last of them that is forgotten
(`source forget`), and never by itself: to put it back takes the person's yes again.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Collection, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final
from uuid import NAMESPACE_URL, UUID, uuid5, uuid7

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.capabilities.domain_contracts.environment import package_versions, python_series
from alphalattice.control.task_control.source_run import refused
from alphalattice.kernel.clock import utc_now
from alphalattice.kernel.config import current, data_root
from alphalattice.kernel.files import replace_with_retry
from alphalattice.protocols.plugin_contract.data_source import DataSource, Packages

FOLDER: Final = "library-environments"
LOCK: Final = "pylock.toml"
"""Every package with its size and hash, as uv resolved them; the name uv and pip know it by."""
_TOLD: Final = "library.json"
_ENVIRONMENT: Final = "env"
_USERS: Final = "used-by"
"""A file for each source that uses it, so two that start at once each leave their own."""
_GOING: Final = ".going-"
_ALONE: Final = ("--no-config", "--no-progress")
"""A project's or a person's own uv settings are no part of what they said yes to."""


@dataclass(frozen=True, slots=True)
class Environment:
    """One planned or installed environment, as its own record tells it."""

    folder: Path
    told: Mapping[str, Any]

    @property
    def installed(self) -> bool:
        """Whether it was made whole: that is written last."""
        return "installed_at" in self.told

    @property
    def python(self) -> Path:
        """Its Python."""
        inside = "Scripts/python.exe" if sys.platform == "win32" else "bin/python"
        return self.folder / _ENVIRONMENT / inside

    def packages(self) -> list[dict[str, Any]]:
        """Each package of its lock: name, version and the bytes of its file, None where the index
        it is fetched from does not say."""
        locked = tomllib.loads((self.folder / LOCK).read_text(encoding="utf-8"))
        return [
            {
                "name": one["name"],
                "version": one["version"],
                "bytes": max((wheel.get("size", 0) for wheel in one["wheels"]), default=0) or None,
            }
            for one in locked["packages"]
        ]


def for_source(source: DataSource) -> Packages | None:
    """The packages a source needs on the existing package approval road."""
    database = source.database
    if database is None or database.engine == "sqlite":
        return source.library
    ((_, version),) = package_versions(("duckdb",))
    return Packages(
        packages=(f"duckdb-extension-{database.engine}-scanner=={version}",),
        python=python_series(),
    )


def environments() -> Iterator[Environment]:
    """Every environment this data root holds, planned or installed."""
    try:
        folders = sorted((data_root() / FOLDER).iterdir())
    except FileNotFoundError:
        return
    for folder in folders:
        if not folder.name.startswith(_GOING) and (told := _read(folder)) is not None:
            yield Environment(folder, told)


def _read(folder: Path) -> dict[str, Any] | None:
    """What an environment tells of itself; None where another process is planning it now."""
    try:
        told: dict[str, Any] = json.loads((folder / _TOLD).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    return told


def _of(library: Packages) -> dict[str, Any]:
    return {"python": library.python, "packages": sorted(library.packages)}


def held(library: Packages) -> Environment | None:
    """The environment of what a source declares, installed before planned; None where there is
    neither."""
    wanted = _of(library)
    found = [one for one in environments() if one.told["library"] == wanted]
    return min(found, key=lambda one: not one.installed, default=None)


def python_of(library: Packages) -> Path:
    """The Python of a library's environment.

    Raises:
        StagingRefused: `task_control.source_library_absent` where it has not been installed.
    """
    found = held(library)
    if found is None or not found.installed:
        raise refused(
            "task_control.source_library_absent",
            f"{', '.join(library.packages)} for Python {library.python} are not installed",
        )
    return found.python


def plan(library: Packages) -> Environment:
    """Which exact packages an environment of `library` takes; nothing of them is fetched.

    Raises:
        StagingRefused: `task_control.source_library_unmade` where uv finds no such set.
    """
    if (found := held(library)) is not None:
        return found
    folder = data_root() / FOLDER / str(uuid7())
    folder.mkdir(parents=True)
    try:
        asked = folder / "packages.txt"
        asked.write_text("\n".join(sorted(library.packages)) + "\n", encoding="utf-8")
        _uv(
            ("pip", "compile", str(asked), "--output-file", str(folder / LOCK)),
            ("--python-version", library.python, "--only-binary", ":all:"),
        )
        asked.unlink()
        return _tell(folder, {"library": _of(library), "planned_at": utc_now().isoformat()})
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise


def make(library: Packages, plan_id: UUID, *, said: str, asked: str) -> Environment:
    """Install the plan the person said yes to, and keep their words beside it.

    Args:
        library: What the source declares.
        plan_id: The plan that was shown to them.
        said: Their own words.
        asked: The question as it was put to them.

    Raises:
        StagingRefused: `task_control.source_library_replanned` where that is no longer the plan,
            `task_control.source_library_unmade` where uv could not install it.
    """
    found = held(library)
    if found is None or found.folder.name != str(plan_id):
        raise refused("task_control.source_library_replanned", str(plan_id))
    if found.installed:
        return found
    environment = found.folder / _ENVIRONMENT
    try:
        _uv(("venv", "--no-project", "--python", library.python, str(environment)))
        _uv(
            ("pip", "sync", str(found.folder / LOCK), "--python", str(found.python)),
            ("--only-binary", ":all:"),
        )
    except BaseException:
        shutil.rmtree(environment, ignore_errors=True)
        raise
    yes = {"said": said, "asked": asked, "at": utc_now().isoformat()}
    return _tell(found.folder, {**found.told, "yes": yes, "installed_at": utc_now().isoformat()})


def use(library: Packages, workspace: Path, name: str) -> None:
    """Note, beside the environment a source runs in, that this source of this workspace does."""
    found = held(library)
    if found is None or not found.installed:
        return
    user = _user(found, workspace, name)
    if not user.exists():
        user.parent.mkdir(exist_ok=True)
        told = {"workspace": str(workspace.resolve()), "source": name}
        user.write_text(json.dumps(told, ensure_ascii=False) + "\n", encoding="utf-8")


def _user(environment: Environment, workspace: Path, name: str) -> Path:
    return environment.folder / _USERS / f"{uuid5(NAMESPACE_URL, str(workspace.resolve()))}.{name}"


def used_alone(workspace: Path, name: str) -> list[Environment]:
    """The installed environments this source uses and no other source that still stands does."""

    def stands(user: Path) -> bool:
        told = json.loads(user.read_text(encoding="utf-8"))
        return (Path(told["workspace"]) / "plugins" / told["source"]).is_dir()

    alone = []
    for environment in environments():
        own = _user(environment, workspace, name)
        if own.exists() and not any(
            stands(user) for user in own.parent.iterdir() if user.name != own.name
        ):
            alone.append(environment)
    return alone


def leave(workspace: Path, name: str, planned: Collection[str]) -> bool:
    """Forget that a source used any environment, and delete each of `planned` that it used alone.
    False where a program of one still runs: that one stays whole, and as used as it was."""
    alone, whole = {one.folder for one in used_alone(workspace, name)}, True
    for environment in environments():
        if environment.folder not in alone:
            _user(environment, workspace, name).unlink(missing_ok=True)
        elif environment.folder.name in planned:
            whole = _remove(environment) and whole
    return whole


def _remove(environment: Environment) -> bool:
    going = environment.folder.with_name(f"{_GOING}{environment.folder.name}")
    try:
        environment.folder.rename(going)
    except PermissionError:
        return False
    shutil.rmtree(going, ignore_errors=True)
    return True


def _tell(folder: Path, told: dict[str, Any]) -> Environment:
    staged = folder / f".{_TOLD}.tmp"
    staged.write_text(json.dumps(told, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    replace_with_retry(staged, folder / _TOLD)
    return Environment(folder, told)


def _uv(*step: tuple[str, ...]) -> None:
    """Run one step of uv, whose own last words say why it failed."""
    arguments = [one for part in step for one in part]
    try:
        ran = spawn.run(
            [current().get("UV", "uv"), *arguments, *_ALONE],
            process_kind="library_environment",
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=current().child_environment(),
        )
    except FileNotFoundError as error:
        raise refused("task_control.source_library_unmade", "uv is not installed") from error
    if ran.returncode:
        lines = [one.strip() for one in str(ran.stdout or "").splitlines() if one.strip()]
        raise refused(
            "task_control.source_library_unmade", f"uv {arguments[0]}: {' '.join(lines[-6:])}"
        )
