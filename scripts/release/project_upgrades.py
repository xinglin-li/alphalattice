"""What becomes of a project of an earlier release when this one sets it up again.

`record VERSION ...` runs the setup of each published release for every app it knew, in an empty
project, with our command found by its name and by its path, and adds the digests of what it wrote
to `released-texts.json`. A cut does this for the release before it; a test stops the cut that did
not.

`prove REPORT` sets a project up with each release there, nothing changed, upgrades that release in
place to this tree's wheel, as a person does, and sets the project up again. It holds the result
against a project the same installation sets up from nothing. It then changes one text of a project
and asks that the text stay as it is. It ends with 1 where a project is refused,
keeps an older text or server, or loses a change. It downloads the wheels from PyPI and writes
only under `--work`. A new checkout builds the Workbench first (`build_local_web_ui.py --product`),
which its wheel carries.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import sysconfig
import tomllib
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from subprocess import CalledProcessError
from typing import Any, Final

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]
from scripts.release.wheel_build import build_release  # noqa: E402

from alphalattice.capabilities.domain_contracts import spawn  # noqa: E402
from alphalattice.capabilities.domain_contracts.runtime_resources import (  # noqa: E402
    SCRIPT_LIBRARIES_RESOURCE,
    native_guidance_format,
)
from alphalattice.foundation.data_layer.chain import digest  # noqa: E402
from alphalattice.interface.local_application import released_texts  # noqa: E402
from alphalattice.kernel.config import AGENT_HOSTS, maintainer_entry  # noqa: E402

KEPT: Final = ROOT / released_texts.RELEASED_TEXTS
SETUP: Final = "alphalattice.interface.local_application.native_setup"
CODEX_SETTINGS: Final = ".codex/config.toml"
LIBRARIES: Final = f".agents/{Path(SCRIPT_LIBRARIES_RESOURCE).name}"
AT_ONCE: Final = 4
ONE_STEP_SECONDS: Final = 600
"""The most an install or a build may take; a setup ends in seconds."""
OWN_LINE: Final = b"\nOur desk asks for a second reader.\n"


def _python(work: Path, version: str) -> Path:
    where = "Scripts/python.exe" if os.name == "nt" else "bin/python"
    return work / "tools" / version / where


def upgraded(work: Path, wheel: str, version: str) -> None:
    """Put this tree's wheel in the place of a release, as an installer does."""
    line = ["uv", "pip", "install", "-q", "--no-deps", "--reinstall", "--python"]
    spawn.run([*line, str(_python(work, version)), wheel], check=True, timeout=ONE_STEP_SECONDS)


def installed(work: Path, wanted: str) -> Path:
    """An environment with one release and nothing else of its own: this interpreter's packages
    serve it."""
    python = _python(work, wanted)
    place = work / "tools" / wanted
    if not python.is_file():
        named = f"alphalattice=={wanted}"
        spawn.run(
            ["uv", "venv", "-q", "--python", sys.executable, str(place)],
            check=True,
            timeout=ONE_STEP_SECONDS,
        )
        install = ["uv", "pip", "install", "-q", "--no-deps", "--python", str(python), named]
        spawn.run(install, check=True, timeout=ONE_STEP_SECONDS)
        where = [str(python), "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"]
        packages = spawn.run(
            where, check=True, timeout=ONE_STEP_SECONDS, capture_output=True, text=True
        ).stdout.strip()
        lent = sysconfig.get_path("purelib")
        Path(packages, "lent_packages.pth").write_text(f"{lent}\n", encoding="utf-8")
    return python


def set_up(python: Path, project: Path, app: str, *, by_name: bool = True) -> dict[str, Any]:
    """Run one release's setup in a project, as a person whose computer holds nothing else of ours,
    with the command found by its name or only where uv keeps it. Its answer, with `exit`."""
    home = project.parent / "home"
    home.mkdir(parents=True, exist_ok=True)
    project.mkdir(parents=True, exist_ok=True)
    tools = project.parent / "uv"
    tools.mkdir(exist_ok=True)
    system = os.environ.get("SYSTEMROOT", "")
    paths = [str(Path(system, "System32"))] if system else ["/usr/bin", "/bin"]
    if by_name:
        paths.insert(0, str(python.parent))
    else:
        uv = Path(str(shutil.which("uv")))
        if not (tools / uv.name).exists():
            shutil.copy2(uv, tools / uv.name)
        paths.insert(0, str(tools))
    passed = ("SYSTEMROOT", "SYSTEMDRIVE", "TEMP", "TMP", "TMPDIR", "PATHEXT", "COMSPEC")
    environment = {name: os.environ[name] for name in passed if name in os.environ} | {
        "PATH": os.pathsep.join(paths),
        "PYTHONIOENCODING": "utf-8",
        "UV_TOOL_BIN_DIR": str(python.parent),
        **dict.fromkeys(("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA"), str(home)),
        **{
            f"ALPHALATTICE_{name}": str(home / name.lower())
            for name in ("DATA_ROOT", "CACHE_ROOT", "MODEL_STORE", "BACKUP_ROOT")
        },
    }
    line = [str(python), "-m", SETUP, "configure", "--host", app]
    ran = spawn.run(
        line, cwd=project, env=environment, capture_output=True, encoding="utf-8", timeout=170
    )
    try:
        answer = json.loads(ran.stdout)
    except ValueError:
        answer = {"error": ran.stderr[-400:]}
    return answer | {"exit": ran.returncode}


def files(project: Path) -> dict[str, bytes]:
    """Every file of a project by its path there; a folder that cannot be listed stops the walk."""

    def refused(error: OSError) -> None:
        raise error

    held: dict[str, bytes] = {}
    for folder, _, names in os.walk(project, onerror=refused):
        for path in (Path(folder, name) for name in names):
            held[path.relative_to(project).as_posix()] = path.read_bytes()
    return dict(sorted(held.items()))


def texts(held: dict[str, bytes], python: Path) -> dict[str, str]:
    """The digests to keep of what a release wrote: each guide, skill and card in its plain form,
    and each table of ours in Codex's settings."""
    tool = str(python.with_name("alphalattice" + python.suffix))
    settings = {app.configuration for app in AGENT_HOSTS.values()}
    kept = {
        name: digest(released_texts.plain(name, body, (tool, tool, str(python.parent))))
        for name, body in held.items()
        if name not in settings and (native_guidance_format(name) or name == LIBRARIES)
    }
    if (body := held.get(CODEX_SETTINGS)) is not None:
        text = body.decode("utf-8")
        for family, tables in tomllib.loads(text).items():
            for name in tables if isinstance(tables, dict) else ():
                table = f"{family}.{name}"
                entry = released_texts.entry_of(text, table)
                if entry is not None and name.startswith("alphalattice"):
                    plain = entry.replace("\r\n", "\n").encode("utf-8")
                    kept[f"{CODEX_SETTINGS}#{table}"] = digest(plain)
    return kept


def _first(
    work: Path, version: str, app: str, by_name: bool, folder: str = "first"
) -> dict[str, bytes] | None:
    """The files one release writes for one app into an empty project; None for an app that the
    release does not know."""
    way = "name" if by_name else "path"
    project = work / folder / f"{version}-{app}-{way}" / "project"
    answer = set_up(_python(work, version), project, app, by_name=by_name)
    if answer["exit"] == 0:
        return files(project)
    if "invalid choice" in answer.get("error", ""):
        return None
    raise RuntimeError(f"{version} did not set {app} up: {answer}")


def record(work: Path, versions: list[str]) -> None:
    """Add the texts of these releases, the earliest first."""
    document = json.loads(KEPT.read_bytes()) if KEPT.is_file() else {"releases": [], "texts": {}}
    known: dict[str, dict[str, str]] = document["texts"]
    for version in sorted(versions, key=released_texts.number):
        installed(work, version)
        ways = [(app, by_name) for app in AGENT_HOSTS for by_name in (True, False)]
        with ThreadPoolExecutor(AT_ONCE) as pool:
            written = list(pool.map(partial(_first, work, version), *zip(*ways, strict=True)))
        for held in written:
            for name, kept in texts(held or {}, _python(work, version)).items():
                known.setdefault(name, {}).setdefault(kept, version)
        document["releases"] = sorted({*document["releases"], version}, key=released_texts.number)
        print(f"{version}: {sum(held is not None for held in written) // 2} apps")
    document["texts"] = {name: known[name] for name in sorted(known)}
    KEPT.write_text(json.dumps(document, indent=1) + "\n", encoding="utf-8", newline="\n")


def _differ(held: dict[str, bytes], fresh: dict[str, bytes]) -> list[str]:
    """Where a renewed project is not as a new one: a file, or our tables in Codex's settings."""
    found = [name for name in fresh if name != CODEX_SETTINGS and held.get(name) != fresh[name]]
    found += [f"{name} stays" for name in held if name not in fresh]
    if CODEX_SETTINGS in fresh:
        ours, theirs = (tomllib.loads(one[CODEX_SETTINGS].decode()) for one in (fresh, held))
        found += [f"{CODEX_SETTINGS} {part}" for part in ours if ours[part] != theirs.get(part)]
    return found


def _walk(
    work: Path, first: dict[str, bytes] | None, version: str, app: str, by_name: bool
) -> dict[str, Any] | None:
    """One project of one release through this wheel's setup, twice, and once with a change."""
    if first is None:
        return None
    way = "name" if by_name else "path"
    fresh = _first(work, version, app, by_name, "fresh") or {}
    project = work / "first" / f"{version}-{app}-{way}" / "project"
    tool = _python(work, version)
    row: dict[str, Any] = {"release": version, "app": app, "found_by": way}
    answer = set_up(tool, project, app, by_name=by_name)
    renewed = files(project)
    row |= {key: answer.get(key) for key in ("exit", "status", "renewed_from", "removed", "kept")}
    faults = [] if answer["exit"] == 0 else [f"refused: {answer.get('detail', answer)}"]
    faults += [f"not as a new project: {name}" for name in _differ(renewed, fresh)]
    if set_up(tool, project, app, by_name=by_name)["exit"] or files(project) != renewed:
        faults.append("a second setup changed something")
    # The same project with a line of the person's in its guide, and every line end turned.
    own = work / "changed" / f"{version}-{app}-{way}" / "project"
    for name, body in first.items():
        path = own / name
        path.parent.mkdir(parents=True, exist_ok=True)
        turned = body.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        guide = body + OWN_LINE if name == "AGENTS.md" else turned
        path.write_bytes(guide if native_guidance_format(name) else body)
    answer = set_up(tool, own, app, by_name=by_name)
    held = files(own)
    if held["AGENTS.md"] != first["AGENTS.md"] + OWN_LINE:
        faults.append("the changed guide was written over")
    if held.pop(".alphalattice/shipped/AGENTS.md", b"") != fresh["AGENTS.md"]:
        faults.append("the current guide does not stand beside the changed one")
    if [one.get("file") for one in answer.get("kept", ())] != ["AGENTS.md"]:
        faults.append(f"kept: {answer.get('kept')} {answer.get('detail')}")
    held["AGENTS.md"] = fresh["AGENTS.md"]
    faults += [f"beside a change, not as new: {name}" for name in _differ(held, fresh)]
    return row | {"faults": faults}


def prove(work: Path, wheel: str | None, report: Path) -> int:
    """Walk every release on record and every app; the report, and 1 where one went wrong."""
    if wheel is None:
        wheel = str(build_release(work / "wheel"))
    releases: list[str] = json.loads(KEPT.read_bytes())["releases"]
    apps = tuple(AGENT_HOSTS)
    for wanted in releases:
        installed(work, wanted)
    # Every release with the command found by its name, the last also by its whole path.
    walks = [(one, app, True) for one in releases for app in apps]
    walks += [(releases[-1], app, False) for app in apps]
    with ThreadPoolExecutor(AT_ONCE) as pool:
        first = list(pool.map(partial(_first, work), *zip(*walks, strict=True)))
        list(pool.map(partial(upgraded, work, wheel), releases))
        walked = pool.map(partial(_walk, work), first, *zip(*walks, strict=True))
        rows = [row for row in walked if row is not None]
    faults = [f"{r['release']} {r['app']} {r['found_by']}: {f}" for r in rows for f in r["faults"]]
    document = {"wheel": Path(wheel).name, "projects": len(rows), "faults": faults, "rows": rows}
    report.write_text(json.dumps(document, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(rows)} projects of {len(releases)} releases, {len(faults)} faults")
    print("\n".join(faults[:40]))
    return int(bool(faults) or not rows)


@maintainer_entry
def main() -> int:
    """Record releases or prove their upgrade."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True, help="an empty folder of the run's own")
    verbs = parser.add_subparsers(dest="verb", required=True)
    recorded = verbs.add_parser("record")
    recorded.add_argument("versions", nargs="+")
    proved = verbs.add_parser("prove")
    proved.add_argument("report", type=Path)
    proved.add_argument("--wheel", help="this tree's wheel; built where none is given")
    args = parser.parse_args()
    work = args.work.resolve()
    try:
        if args.verb == "record":
            record(work, args.versions)
            return 0
        return prove(work, args.wheel, args.report)
    except CalledProcessError as error:
        raise SystemExit(f"{error}\n{error.stderr or error.stdout or ''}") from error


if __name__ == "__main__":
    raise SystemExit(main())
