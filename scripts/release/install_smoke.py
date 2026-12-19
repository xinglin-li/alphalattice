r"""Prepare release-wheel sidecars and prove the public install commands without an agent turn.

For the 0.2.15 release, extract the sidecars from the cut wheel with this command.

    uv run --locked python -m scripts.release.install_smoke \
        --wheel <release-wheel> --assets-only --out <asset-directory>

The wheel and its three release assets are taken from the same build. The
asset directory's `.codex/config.toml` binds the Codex declaration to the
wheel and its two runtime files.
"""

from __future__ import annotations

import argparse
import functools
import hashlib
import http.server
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from packaging.markers import Marker, default_environment
from packaging.metadata import Metadata
from packaging.requirements import Requirement
from packaging.tags import Tag
from packaging.utils import canonicalize_name, parse_wheel_filename
from packaging.version import Version
from scripts.release import wheel_build, wheel_smoke

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.capabilities.domain_contracts.project_layout import launch_prefix
from alphalattice.interface.local_application.thin_cli import AGENT_SESSION_VARIABLES
from alphalattice.kernel.config import maintainer_entry

ROOT = Path(__file__).resolve().parents[2]
RUNTIME = "alphalattice/_runtime/config/release/"
SIDECARS = ("runtime-requirements.txt", "runtime-overrides.txt")
RELEASE_MANIFEST = "alphalattice-release-manifest.json"
PYPI = "https://pypi.org/simple"
UV_INSTALL = "https://docs.astral.sh/uv/getting-started/installation/"
PLUGIN = "alphalattice@alphalattice-tools"
FIRST_USE_WALL_SECONDS = 600
FIRST_USE_NODE = (
    "tests/integration/product_host/test_first_use_goal.py::"
    "test_a_first_use_decides_its_own_preparations_data_issue_and_its_preparation_goes_on"
)


def wheel_metadata(package: ZipFile, wheel: Path) -> Metadata:
    """Check the distribution identity and parse its Core Metadata."""
    try:
        project, version, build, tags = parse_wheel_filename(wheel.name)
        (name,) = (item for item in package.namelist() if item.endswith(".dist-info/METADATA"))
        metadata = Metadata.from_email(package.read(name), validate=True)
    except (ValueError, ExceptionGroup) as error:
        raise ValueError(f"install_smoke.wheel_metadata_invalid: {wheel.name}: {error}") from error
    if project != "alphalattice" or build or tags != {Tag("py3", "none", "any")}:
        raise ValueError(
            f"install_smoke.wheel_tag: expected one AlphaLattice py3-none-any wheel, "
            f"found {wheel.name}"
        )
    if canonicalize_name(metadata.name) != project or metadata.version != version:
        raise ValueError(
            f"install_smoke.wheel_identity_mismatch: {wheel.name} versus "
            f"{metadata.name} {metadata.version}"
        )
    return metadata


def release_bundle(
    wheel: Path, *, lock_root: Path | None = None
) -> tuple[dict[str, bytes], bytes, Metadata]:
    """Read the wheel once and bind its extracted bytes to its release manifest."""
    try:
        raw = wheel.read_bytes()
        with ZipFile(io.BytesIO(raw)) as package:
            metadata = wheel_metadata(package, wheel)
            headers = [name for name in package.namelist() if name.endswith(".dist-info/WHEEL")]
            if len(headers) != 1:
                raise ValueError(
                    f"install_smoke.wheel_tag: expected one WHEEL header in {wheel.name}"
                )
            tags = package.read(headers[0]).decode("utf-8").splitlines()
            if [line for line in tags if line.startswith("Tag: ")] != ["Tag: py3-none-any"]:
                raise ValueError(f"install_smoke.wheel_tag: WHEEL tag differs for {wheel.name}")
            files = {f"alphalattice-{name}": package.read(RUNTIME + name) for name in SIDECARS}
            if lock_root is not None:
                wheel_build.checked_runtime_lock(
                    lock_root, lambda name: package.read("alphalattice/_runtime/" + name)
                )
                lock = package.read("alphalattice/_runtime/uv.lock")
            else:
                lock = b""
    except (BadZipFile, KeyError, OSError) as error:
        raise ValueError(f"install_smoke.wheel_unreadable: {wheel.name}: {error}") from error
    manifest = {
        "version": str(metadata.version),
        "wheel": wheel.name,
        "sha256": {
            name: hashlib.sha256(data).hexdigest()
            for name, data in {wheel.name: raw, **files}.items()
        },
    }
    files[RELEASE_MANIFEST] = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
    return files, lock, metadata


def write_sidecars(wheel: Path, output: Path, *, lock_root: Path | None = None) -> None:
    """Extract release files and record their hashes with the wheel's hash."""
    files, _, _ = release_bundle(wheel, lock_root=lock_root)
    for name, data in files.items():
        (output / name).write_bytes(data)


def run(
    command: list[str],
    folder: Path,
    *,
    env: dict[str, str] | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    """Run one bounded command in a run-owned folder."""
    return spawn.run(
        command,
        cwd=folder,
        env=env,
        check=check,
        text=True,
        capture_output=True,
        stdin=subprocess.DEVNULL,
        timeout=300,
    )


def locked_versions(text: str, environment: dict[str, str]) -> dict[str, str]:
    """Select the exact pins admitted by the lock export on this interpreter."""
    versions: dict[str, str] = {}
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        try:
            requirement = Requirement(line)
            pins = list(requirement.specifier)
            if len(pins) != 1 or pins[0].operator != "==" or requirement.url:
                raise ValueError("expected one exact version")
            version = str(Version(pins[0].version))
        except ValueError as error:
            raise ValueError(f"install_smoke.lock_pin_invalid: {line}") from error
        if requirement.marker is not None and not requirement.marker.evaluate(environment):
            continue
        name = canonicalize_name(requirement.name)
        if versions.setdefault(name, version) != version:
            raise ValueError(f"install_smoke.lock_pin_conflict: {name}")
    return versions


def checked_root_extras(packages: list[dict], metadata: Metadata) -> set[str]:
    """Bind the wheel's dependency declarations to its root package in uv.lock."""
    try:
        (root,) = [row for row in packages if row["name"] == "alphalattice"]
        if Version(root["version"]) != metadata.version:
            raise ValueError(
                f"wheel version {metadata.version} differs from lock {root['version']}"
            )
        declared = root["metadata"]
        locked_requirements = Counter(
            Requirement(
                row["name"]
                + (f"[{','.join(sorted(row['extras']))}]" if row.get("extras") else "")
                + (f" @ {row['url']}" if "url" in row else row.get("specifier", ""))
                + (f" ; {row['marker']}" if "marker" in row else "")
            )
            for row in declared["requires-dist"]
        )
        locked_extras = {canonicalize_name(name) for name in declared.get("provides-extras", ())}
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError(f"install_smoke.lock_root_invalid: alphalattice: {error}") from error
    wheel_extras = {canonicalize_name(name) for name in metadata.provides_extra or ()}
    if wheel_extras != locked_extras:
        raise ValueError(
            "install_smoke.wheel_extras_mismatch: "
            f"missing={sorted(locked_extras - wheel_extras)}, "
            f"extra={sorted(wheel_extras - locked_extras)}"
        )
    wheel_requirements = Counter(metadata.requires_dist or ())
    if wheel_requirements != locked_requirements:
        raise ValueError(
            "install_smoke.wheel_requirements_mismatch: "
            f"missing={sorted(map(str, (locked_requirements - wheel_requirements).elements()))}, "
            f"extra={sorted(map(str, (wheel_requirements - locked_requirements).elements()))}"
        )
    return locked_extras


def admitted_extras(
    packages: list[dict],
    expected: dict[str, str],
    root_extras: set[str],
    environment: dict[str, str],
) -> dict[str, set[str]]:
    """Select the extras on active runtime edges of the locked package versions."""
    active = [row for row in packages if expected.get(row["name"]) == row["version"]]
    extras = {"alphalattice": root_extras.copy()}
    # Each export pin is installed directly. Start with each package's base edges,
    # then follow new extra selections through their optional edges.
    pending = [(row, "") for row in active]
    pending.extend(
        (row, extra) for row in active if row["name"] == "alphalattice" for extra in root_extras
    )
    by_name = {row["name"]: row for row in active}
    for package, extra in pending:
        group = package.get("optional-dependencies", {})
        edges = group.get(extra, ()) if extra else package.get("dependencies", ())
        for edge in edges:
            if not edge.get("extra") or edge["name"] not in by_name:
                continue
            if "marker" in edge and not Marker(edge["marker"]).evaluate(
                environment | {"extra": extra}
            ):
                continue
            selected = extras.setdefault(edge["name"], set())
            added = {canonicalize_name(name) for name in edge["extra"]} - selected
            selected.update(added)
            pending.extend((by_name[edge["name"]], name) for name in added)
    return extras


def checked_graph(
    expected: dict[str, str],
    dropped: set[str],
    inventory: list[dict],
    environment: dict[str, str],
    extras: dict[str, set[str]],
) -> dict[str, str]:
    """Check all locked versions and refuse an exclusion whose edge disappeared."""
    found: dict[str, str] = {}
    edges: set[str] = set()
    for item in inventory:
        name = canonicalize_name(item["name"])
        if name in found:
            raise ValueError(f"install_smoke.installed_duplicate: {name}")
        found[name] = str(Version(item["version"]))
        for requirement in map(Requirement, item["requires"]):
            if requirement.marker is None or any(
                requirement.marker.evaluate(environment | {"extra": extra})
                for extra in ("", *extras.get(name, ()))
            ):
                edges.add(canonicalize_name(requirement.name))
    if stale := dropped - (expected.keys() & edges):
        raise ValueError(f"install_smoke.override_unneeded: {', '.join(sorted(stale))}")
    wanted = {name: version for name, version in expected.items() if name not in dropped}
    if found != wanted:
        missing = sorted(wanted.keys() - found.keys())
        extra = sorted(found.keys() - wanted.keys())
        changed = {
            name: [wanted[name], found[name]]
            for name in sorted(found.keys() & wanted.keys())
            if found[name] != wanted[name]
        }
        raise ValueError(
            "install_smoke.installed_graph_mismatch: "
            f"missing={missing}, extra={extra}, versions={changed}"
        )
    return dict(sorted(found.items()))


INSTALLED_METADATA = """\
import importlib.metadata as metadata
import json
import sysconfig

print(json.dumps([
    dict(name=dist.metadata['Name'], version=dist.version, requires=dist.requires or [])
    for dist in metadata.distributions(path=[sysconfig.get_path('purelib')])
]))
"""


def check_packaging(wheel: Path, folder: Path) -> dict[str, object]:
    """Install the recorded wheel and compare it to the embedded accepted lock on Windows."""
    if sys.platform != "win32":
        raise ValueError(f"install_smoke.platform_unverified: {sys.platform}")
    files, lock, metadata = release_bundle(wheel, lock_root=ROOT)
    for name, data in files.items():
        try:
            matches = (wheel.parent / name).read_bytes() == data
        except OSError as error:
            raise ValueError(f"install_smoke.asset_unreadable: {name}: {error}") from error
        if not matches:
            raise ValueError(f"install_smoke.asset_mismatch: {name}")

    requirements, overrides = (wheel.parent / f"alphalattice-{name}" for name in SIDECARS)
    reference = wheel_build.runtime_requirements(ROOT)
    if files[requirements.name] != reference.encode("utf-8") or files[
        overrides.name
    ] != wheel_build.runtime_overrides(ROOT).encode("utf-8"):
        raise ValueError(
            "install_smoke.lock_export_mismatch: runtime files differ from the accepted lock export"
        )

    # uv normalizes the intentionally empty marker to python_full_version in its lock.
    empty = Marker("python_full_version < '0'")
    resolution = tomllib.loads(lock.decode("utf-8"))
    packages = resolution.get("package", [])
    root_extras = checked_root_extras(packages, metadata)
    dropped = {
        canonicalize_name(row["name"])
        for row in resolution.get("manifest", {}).get("overrides", ())
        if "marker" in row and Marker(row["marker"]) == empty
    }
    if retained := dropped & {canonicalize_name(row["name"]) for row in packages}:
        raise ValueError(f"install_smoke.override_not_dropped: {', '.join(sorted(retained))}")
    environment = default_environment()
    expected = locked_versions(reference, environment)
    expected["alphalattice"] = str(metadata.version)
    extras = admitted_extras(packages, expected, root_extras, environment)

    try:
        folder.mkdir(parents=True)
    except FileExistsError as error:
        raise ValueError(f"install_smoke.install_not_fresh: {folder}") from error
    tools = folder / "tools"
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.upper().startswith(("UV_", "PIP_"))
    }
    env.update(UV_TOOL_DIR=str(tools), UV_TOOL_BIN_DIR=str(folder / "bin"))
    run(
        [
            "uv",
            "tool",
            "install",
            "--no-config",
            "--default-index",
            PYPI,
            "--python",
            sys.executable,
            wheel.as_uri(),
            "--with-requirements",
            requirements.as_uri(),
            "--constraints",
            requirements.as_uri(),
            "--overrides",
            overrides.as_uri(),
        ],
        folder,
        env=env,
    )
    inventory = run(
        [str(tools / "alphalattice/Scripts/python.exe"), "-I", "-S", "-c", INSTALLED_METADATA],
        folder,
    )
    result = {
        "wheel": wheel.name,
        "verified_platform": "Windows",
        "unverified_platforms": ["macOS", "Linux"],
        "index": PYPI,
        "dropped": sorted(dropped),
        "installed": checked_graph(
            expected, dropped, json.loads(inventory.stdout), environment, extras
        ),
    }
    (folder / "packaging-report.json").write_text(
        json.dumps(result, indent=2) + "\n", encoding="utf-8"
    )
    return result


def documented_launcher(
    *, doctor: bool = False, wheel: Path | None = None
) -> tuple[list[str], dict[str, str]]:
    """Read the exact pinned launcher for each public shell. Given the wheel, each shell's
    `--python` is checked against it first, so one stale shell line is refused by name."""
    guide = (ROOT / "docs/public-source/install.md").read_text(encoding="utf-8")
    ending = "--host claude-code" if doctor else "--no-browser"
    commands = [
        (shell, block, match.group())
        for shell, block in re.findall(
            r"^\x60\x60\x60(powershell|bash)\n([^\n]+)\n", guide, re.MULTILINE
        )
        # The published launchers; a downloaded release folder's relative form is their twin.
        if " --from ./" not in block
        and (match := re.search(rf"uvx --isolated [^\n]+? {ending}", block))
    ]
    blocks = {shell: block for shell, block, _ in commands}
    assert len(commands) == 2 and blocks.keys() == {"powershell", "bash"}
    if wheel is not None:
        for _, _, command in commands:
            checked_python(shlex.split(command), wheel)
    assert commands[0][2] == commands[1][2]
    if not doctor:
        for name in ("README.md", "README.zh-CN.md"):
            assert blocks["powershell"] in (ROOT / name).read_text(encoding="utf-8"), name
    return shlex.split(commands[0][2]), blocks


def declared_python(wheel: Path) -> str:
    """The interpreter a wheel declares: the lowest minor version its Requires-Python admits."""
    with ZipFile(wheel) as package:
        admitted = wheel_metadata(package, wheel).requires_python
    if admitted is None:
        raise ValueError(f"install_smoke.requires_python_missing: {wheel.name}")
    return next(f"3.{minor}" for minor in range(8, 40) if admitted.contains(f"3.{minor}.0"))


def checked_python(command: list[str], wheel: Path) -> None:
    """Refuse by name a launcher naming no `--python`, or one the wheel does not declare."""
    if "--python" not in command:
        raise SystemExit("install_smoke.launcher_python_missing: add --python to the launcher")
    python, *_ = command[command.index("--python") + 1 :] or [""]
    if not python or python.startswith("-"):
        raise SystemExit("install_smoke.launcher_python_missing: give --python a version")
    expected = declared_python(wheel)
    if python != expected:
        raise SystemExit(
            "install_smoke.launcher_python_mismatch: "
            f"documented {python}, wheel declares {expected}"
        )


def wheel_launcher(
    command: list[str], wheel: Path, location: str, requirements: str, overrides: str
) -> list[str]:
    """Check the documented interpreter and point only the three assets to this build."""
    checked_python(command, wheel)
    argv = command.copy()
    argv[argv.index("--from") + 1] = location
    argv[argv.index("--with-requirements") + 1] = requirements
    argv[argv.index("--overrides") + 1] = overrides
    return argv


def recorded_release_launch(wheel: Path) -> tuple[str, ...]:
    """The pinned CLI launch for the wheel and sidecars in a downloaded release folder."""
    command, _ = documented_launcher(wheel=wheel)
    local = wheel_launcher(
        command, wheel, f"./{wheel.name}", *(f"./alphalattice-{name}" for name in SIDECARS)
    )[:-4]
    resolver = shutil.which(local[0])
    if resolver is None:
        raise FileNotFoundError("install_smoke.release_resolver_missing: uvx")
    local[0] = str(Path(resolver).absolute())
    launch = launch_prefix((), [local], search="", cwd=wheel.parent)
    assert launch is not None
    return launch


def pin_plugin(folder: Path, wheel: Path) -> None:
    """Bind the run's plugin copy to the release resolver and select the MCP entry point."""
    path = folder / ".claude-plugin/plugin.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    launch = recorded_release_launch(wheel)
    server = manifest["mcpServers"]["alphalattice"]
    server.update(command=launch[0], args=[*launch[1:-1], "alphalattice-mcp"])
    path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


RELEASE_BOOT = """\
import hashlib, os, subprocess, sys, tempfile
from pathlib import Path
project, names = Path.cwd().resolve(), sys.argv[1::2]
uv = Path(os.environ.get("UV") or ".")
for tool in (uv, Path(sys.executable)):
    if not tool.is_absolute() or tool.resolve().is_relative_to(project):
        sys.exit(f"release_boot.untrusted_tool: {tool} is not uv's own, outside {project}; "
                 "start the session from a folder that holds no uv or Python of its own")
with tempfile.TemporaryDirectory(prefix="alphalattice-boot-", ignore_cleanup_errors=True) as copy:
    for name, expected in zip(names, sys.argv[2::2]):
        try:
            data = Path(project, name).read_bytes()
        except OSError:
            sys.exit(f"release_boot.file_missing: {name} is not in {project}; "
                     "put the release's three files back beside this folder's guide")
        if hashlib.sha256(data).hexdigest() != expected:
            sys.exit(f"release_boot.hash_mismatch: {name} is not the release this folder "
                     "declares; download the release's three files again")
        Path(copy, name).write_bytes(data)
    wheel, requirements, overrides = (f"./{name}" for name in names)
    serve = ("import os, sys; os.chdir(sys.argv.pop(1)); from alphalattice.control."
             "product_host.composition.mcp_entry import main; sys.exit(main())")
    os.chdir(copy)
    code = subprocess.call(
        [str(uv), "tool", "run", "--no-config", "--isolated", "--managed-python",
         "--python", PYTHON_SERIES, "--from", wheel, "--with-requirements", requirements,
         "--constraints", requirements, "--overrides", overrides,
         "python", "-I", "-c", serve, str(project)],
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        stdin=sys.stdin, stdout=sys.stdout, stderr=sys.stderr,
    )
    os.chdir(project)
sys.exit(code)
"""
"""The release folder's MCP boot. It starts only the three release files whose sha256 the
folder's declaration names, copied into a private directory before uv reads them. uv is named
by the absolute path the outer `uv run` gives it (`UV`), never searched for, and the boot
refuses a uv or interpreter inside the opened folder. uv reads no configuration there and
gets relative names in the private copy, since it splits a path at its spaces; the server
returns to the project folder before it starts. A windowless child has no console to inherit
its standard handles through, so the boot passes them, or the server never hears the client.
A missing or changed file refuses the boot."""

BOOT_LAUNCH = ("run", "--no-project", "--no-config", "--isolated", "--managed-python")
"""The outer stage's uv flags, each from `uv run --help` (uv 0.11.28): `--no-project` avoids
discovering the project or workspace, `--no-config` avoids discovering configuration files
(`pyproject.toml`, `uv.toml`), `--isolated` runs the command in an isolated virtual environment,
and `--managed-python` requires a uv-managed Python, so no interpreter of the folder runs."""


def pin_codex(folder: Path, wheel: Path) -> None:
    """Bind the release folder's Codex server to the verified boot of the files beside it.

    Codex starts a project's servers once, at session start, so the server must start before
    any install; it runs with the person's token from a folder a turn can write, so it runs
    only the bytes the declaration names.
    """
    path = folder / ".codex/config.toml"
    names = (wheel.name, *(f"alphalattice-{name}" for name in SIDECARS))
    pinned = [
        part
        for name in names
        for part in (name, hashlib.sha256((folder / name).read_bytes()).hexdigest())
    ]
    python = declared_python(wheel)
    boot = RELEASE_BOOT.replace("PYTHON_SERIES", repr(python))
    launch = [*BOOT_LAUNCH, "--python", python, "python", "-I", "-c"]
    server = (
        'command = "uv"\n'
        f"args = {json.dumps([*launch, boot, *pinned])}\n"
        "startup_timeout_sec = 600\n"
    )
    text = path.read_text(encoding="utf-8")
    if text.count('\ncommand = "alphalattice-mcp"\n') != 1:
        raise ValueError("install_smoke.codex_server_missing: name the release's .codex folder")
    path.write_text(
        text.replace('\ncommand = "alphalattice-mcp"\n', "\n" + server), encoding="utf-8"
    )


def release_assets(folder: Path, wheel: Path) -> None:
    """Write the release folder a person downloads: the wheel, its two sidecars from the wheel
    itself, and the Codex declaration bound to those three files. A folder that holds no
    declaration of its own gets this checkout's, which names the installed server."""
    folder.mkdir(parents=True, exist_ok=True)
    if (folder / wheel.name).resolve() != wheel.resolve():
        shutil.copyfile(wheel, folder / wheel.name)
    write_sidecars(wheel, folder)
    declaration = folder / ".codex/config.toml"
    if not declaration.is_file():
        declaration.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / ".codex/config.toml", declaration)
    pin_codex(folder, folder / wheel.name)


def pins() -> tuple[Callable[[Path, Path], None], Callable[[Path, Path], None]]:
    """The steps that bind a release folder's plugin candidate and the folder itself to its
    release files, read when called."""
    return pin_plugin, release_assets


def first_use(wheel: Path, output: Path, *, prepare_only: bool = False) -> None:
    """Warm the pinned wheel's test requirements or time its offline labelled trial."""
    bound = FIRST_USE_WALL_SECONDS
    command, _ = documented_launcher(wheel=wheel)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix="alphalattice-first-use-") as tmp:
        folder = Path(tmp)
        write_sidecars(wheel, folder)
        requirements, overrides = (folder / f"alphalattice-{name}" for name in SIDECARS)
        test_requirements = folder / "test-requirements.txt"
        # Test tooling adds packages to the environment. The wheel supplies its own runtime pins.
        runtime_packages = set()
        for line in requirements.read_text(encoding="utf-8").splitlines():
            if line.strip():
                requirement = Requirement(line)
                if requirement.marker is None or requirement.marker.evaluate():
                    runtime_packages.add(requirement.name)
        omit_runtime = [
            word for package in sorted(runtime_packages) for word in ("--no-emit-package", package)
        ]
        run(
            [
                "uv",
                "export",
                "--locked",
                "--offline",
                "--only-group",
                "dev",
                "--no-hashes",
                "--no-emit-project",
                *omit_runtime,
                "--output-file",
                str(test_requirements),
            ],
            ROOT,
        )
        argv = wheel_launcher(
            command, wheel, wheel.as_uri(), requirements.as_uri(), overrides.as_uri()
        )[:-4]
        argv[1:1] = [
            "--constraints",
            test_requirements.as_uri(),
            "--with",
            "pytest",
            "--with",
            "pytest-socket",
            "--with",
            "pytest-timeout",
            "--with",
            "pytest-xdist",
            "--with",
            "portalocker[win32]",
        ]
        env = os.environ | {"PYTHONPATH": ""}
        for key in ("VIRTUAL_ENV", "CONDA_PREFIX", "UV_RUN_RECURSION_DEPTH"):
            env.pop(key, None)
        if prepare_only:
            # Resolve the same isolated tool environment while the index is reachable.
            run([*argv[:-1], "python", "-I", "-c", "pass"], folder, env=env)
            return
        argv.insert(1, "--offline")
        env.update(
            ALPHALATTICE_NETWORK_DISABLED="1",
            ALPHALATTICE_TEST_FIRST_USE_WHEEL="1",
            ALPHALATTICE_TEST_LANE="nightly",
        )
        junit = folder / "first-use.xml"
        # Load the installed package before exposing the checkout's test and devtools modules.
        pytest_entry = """
import sys
import sysconfig
from pathlib import Path

import alphalattice

assert Path(alphalattice.__file__).resolve().is_relative_to(
    Path(sysconfig.get_path("purelib")).resolve()
), "fresh_first_use.wheel_import_required"
root = Path(sys.argv[1])
sys.path.extend(map(str, (root, root / "src", root / "scripts")))

import pytest

raise SystemExit(pytest.main(sys.argv[2:]))
"""
        argv[-1:] = [
            "python",
            "-I",
            "-c",
            pytest_entry,
            str(ROOT),
            "-c",
            str(ROOT / "pyproject.toml"),
            "-o",
            "pythonpath=",
            "-m",
            "not real_evidence",
            "--disable-socket",
            "--allow-hosts=127.0.0.1,::1",
            "--basetemp",
            str(folder / "test"),
            "--junitxml",
            str(junit),
            str(ROOT / FIRST_USE_NODE),
        ]
        trial = label = None
        start = time.monotonic()
        try:
            result = spawn.run(argv, cwd=folder, env=env, timeout=bound, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            failure = "fresh_first_use.wall_limit_exceeded"
        else:
            cases = ET.parse(junit).findall(".//testcase") if junit.is_file() else []
            passed = (
                result.returncode == 0
                and len(cases) == 1
                and all(cases[0].find(tag) is None for tag in ("failure", "error", "skipped"))
            )
            properties = (
                {
                    item.get("name"): item.get("value")
                    for item in cases[0].findall("properties/property")
                }
                if passed
                else {}
            )
            trial = properties.get("first_use_trial")
            label = properties.get("first_use_result")
            failure = (
                "fresh_first_use.scenario_failed"
                if not passed
                else "fresh_first_use.trial_result_missing"
                if label != "DEVELOPMENT" or not trial
                else None
            )
        elapsed = time.monotonic() - start
        if elapsed > bound:
            failure = "fresh_first_use.wall_limit_exceeded"
        result_code = failure or label
        reading = failure or f"{label} trial {trial}"
        summary = f"Offline wheel first use: {reading} in {elapsed:.3f} s (limit {bound} s)."
        output.write_text(
            json.dumps(
                {
                    "result": result_code,
                    "trial_id": trial,
                    "wall_seconds": elapsed,
                    "limit_seconds": bound,
                }
            )
            + "\n",
            encoding="utf-8",
        )
        print(summary, flush=True)
        if summary_path := os.environ.get("GITHUB_STEP_SUMMARY"):
            with Path(summary_path).open("a", encoding="utf-8") as report:
                report.write(summary + "\n")
        if failure:
            raise SystemExit(1)


def plugin(folder: Path, claude: str, wheel: Path) -> dict[str, object]:
    """Install the marketplace in an isolated Claude home and open its release server."""
    archive = folder / "marketplace.zip"
    run(["git", "archive", "--format=zip", "-o", str(archive), "HEAD"], ROOT)
    source = folder / "marketplace"
    with ZipFile(archive) as repository:
        repository.extractall(source)
    pin_plugin(source, wheel)

    home = folder / "claude home"
    home.mkdir()
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("ANTHROPIC_", "CLAUDE_CODE_OAUTH"))
    } | {
        "HOME": str(home),
        "USERPROFILE": str(home),
        "CLAUDE_CONFIG_DIR": str(home / "config"),
        "DISABLE_TELEMETRY": "1",
        "DISABLE_AUTOUPDATER": "1",
    }
    valid = run([claude, "plugin", "validate", str(source), "--json"], folder, env=env)
    report = json.loads(valid.stdout)
    components = report["provides"]
    assert set(components["skills"]) == {"alphalattice:alphalattice-research", "alphalattice:start"}
    agents = {
        f"alphalattice:{path.stem}"
        for path in (source / ".claude/agents").iterdir()
        if path.is_file() and path.name.startswith("alphalattice_") and path.suffix == ".md"
    }
    assert set(components["agents"]) == agents
    manifest = json.loads((source / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
    declared = {(name, spec["command"]) for name, spec in manifest.get("mcpServers", {}).items()}
    assert {(server["name"], server["target"]) for server in components["mcpServers"]} == declared
    run(
        [claude, "plugin", "install", "alphalattice", "--marketplace", str(source)],
        folder,
        env=env,
    )
    installed = run([claude, "plugin", "list", "--json"], folder, env=env)
    assert any(item["id"] == PLUGIN and item["enabled"] for item in json.loads(installed.stdout))
    server = plugin_server(manifest, wheel.parent, env)
    return {
        "plugin": PLUGIN,
        "skills": components["skills"],
        "agents": sorted(agents),
        "server": server,
    }


def plugin_server(
    manifest: dict,
    release: Path,
    environment: dict[str, str],
) -> dict[str, str]:
    """Start the release manifest's resolver without installed tools on PATH."""
    spec = manifest["mcpServers"]["alphalattice"]
    paths = environment.get("PATH", "").split(os.pathsep)
    tools = ("uv", "uvx", "alphalattice-mcp")
    isolated = os.pathsep.join(p for p in paths if not any(shutil.which(n, path=p) for n in tools))
    program = shutil.which(spec["command"], path=isolated)
    assert program is not None, "The plugin manifest needs its release launcher."
    packet = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "release-smoke", "version": "1"},
        },
    }
    result = spawn.run(
        [program, *spec["args"]],
        cwd=release,
        text=True,
        input=json.dumps(packet) + "\n",
        capture_output=True,
        timeout=300,
        env={
            **environment,
            "PATH": isolated,
            "ALPHALATTICE_NETWORK_DISABLED": "1",
        },
    )
    assert result.returncode == 0, result.stderr
    reply = json.loads(result.stdout)
    assert reply["id"] == 1 and reply["result"]["serverInfo"]["name"] == "alphalattice"
    return reply["result"]["serverInfo"]


def absent_uv(block: str, shell: str, folder: Path) -> None:
    """Check the user-facing command with an empty search path."""
    if shell == "powershell":
        program = shutil.which("powershell.exe")
        args = ["-NoProfile", "-NonInteractive", "-Command", block]
    else:
        program = wheel_smoke.git_bash()
        args = ["--noprofile", "--norc", "-c", block]
    assert program
    result = run([program, *args], folder, env=os.environ | {"PATH": ""}, check=False)
    assert result.returncode and UV_INSTALL in result.stderr, result


def verify(wheel: Path, output: Path, claude: str) -> dict[str, object]:
    """Exercise both install paths against fresh workspaces, with no paid agent run."""
    command, blocks = documented_launcher(wheel=wheel)
    shell = "powershell" if os.name == "nt" else "bash"
    doctor, doctor_blocks = documented_launcher(doctor=True, wheel=wheel)
    launcher = blocks[shell].replace(shlex.join(command), "{launcher}")
    doctor_launcher = doctor_blocks[shell].replace(shlex.join(doctor), "{launcher}")
    assert "{launcher}" in launcher and "{launcher}" in doctor_launcher
    with tempfile.TemporaryDirectory(dir=output.parent, prefix="AlphaLattice install ") as tmp:
        folder = Path(tmp)
        assets = folder / "release"
        assets.mkdir()
        shutil.copyfile(wheel, assets / wheel.name)
        write_sidecars(wheel, assets)
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=assets)
        with http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{server.server_port}"
                locations = (
                    f"{base}/{wheel.name}",
                    *(f"{base}/alphalattice-{n}" for n in SIDECARS),
                )
                prefix = wheel_launcher(command, wheel, *locations)[:-4]
                doctor_command = wheel_launcher(doctor, wheel, *locations)

                def read_doctor(project: Path, install: dict[str, str]) -> dict[str, object]:
                    doctor_env = (
                        os.environ
                        | install
                        | {
                            "ALPHALATTICE_NETWORK_DISABLED": "1",
                            "ALPHALATTICE_MODEL_STORE": str(folder / "models"),
                            "PYTHONPATH": "",
                        }
                    )
                    project_variables = ("VIRTUAL_ENV", "CONDA_PREFIX", "UV_RUN_RECURSION_DEPTH")
                    for variable in (
                        *project_variables,
                        *(name for _, name in AGENT_SESSION_VARIABLES),
                    ):
                        doctor_env.pop(variable, None)
                    doctor = run(
                        wheel_smoke.shell_command(doctor_command, shell, launcher=doctor_launcher),
                        project,
                        env=doctor_env,
                        check=False,
                    )
                    report = json.loads(doctor.stdout)
                    assert doctor.returncode == 2 and report["research_nonblocking"]
                    assert report["failure_code"] == "native_bridge.project_declaration_missing"
                    readiness = {item["key"]: item for item in report["host_readiness"]}
                    installed_leg = readiness["installed_leg"]["facts"]
                    assert installed_leg["path_owner"] == "ACTIVE_ENVIRONMENT"
                    interpreter = Path(readiness["python"]["facts"]["interpreter"])
                    assert not interpreter.is_relative_to(Path(install["UV_TOOL_DIR"]))
                    return {
                        "exit": doctor.returncode,
                        "attachment": report["failure_code"],
                        "installed_leg": installed_leg["path_owner"],
                        "version": installed_leg["version"],
                    }

                fresh = folder / "New workspace with spaces"
                fresh.mkdir()
                absent_uv(blocks[shell], shell, fresh)
                fresh_env = {
                    "UV_TOOL_DIR": str(folder / "empty tools"),
                    "UV_TOOL_BIN_DIR": str(folder / "empty bin"),
                }
                launched = wheel_smoke.smoke(
                    prefix,
                    cwd=fresh,
                    fresh_shell=shell,
                    install_environment={
                        **fresh_env,
                        "ALPHALATTICE_DATA_ROOT": str(fresh / "alphalattice-data"),
                    },
                    launch_workspace=command[-3],
                    launcher=launcher,
                )
                empty_project = folder / "Empty agent project"
                empty_project.mkdir()
                launched["pinned_doctor"] = read_doctor(empty_project, fresh_env)
                previous = folder / "Workspace with older install"
                previous.mkdir()
                bins = previous / "bin"
                prior_env = {
                    "UV_TOOL_DIR": str(previous / "tools"),
                    "UV_TOOL_BIN_DIR": str(bins),
                    "ALPHALATTICE_DATA_ROOT": str(folder / "older-machine-data"),
                    "PATH": os.pathsep.join((str(bins), os.environ["PATH"])),
                }
                run(
                    [
                        "uv",
                        "tool",
                        "install",
                        "--python",
                        "3.14",
                        wheel.as_uri(),
                        "--with-requirements",
                        (assets / "alphalattice-runtime-requirements.txt").as_uri(),
                        "--overrides",
                        (assets / "alphalattice-runtime-overrides.txt").as_uri(),
                    ],
                    previous,
                    env=os.environ | prior_env,
                )
                old_cli = bins / ("alphalattice.exe" if os.name == "nt" else "alphalattice")
                assert old_cli.is_file()
                with_older: dict[str, object] = {}

                def launch_beside_old_host() -> None:
                    with_older.update(
                        wheel_smoke.smoke(
                            prefix,
                            cwd=previous,
                            fresh_shell=shell,
                            install_environment={
                                **prior_env,
                                "ALPHALATTICE_DATA_ROOT": str(previous / "alphalattice-data"),
                            },
                            launch_workspace=command[-3],
                            launcher=launcher,
                        )
                    )
                    assert (previous / "alphalattice-data").is_dir()
                    with_older["pinned_doctor"] = read_doctor(previous, prior_env)
                    older = run(
                        [str(old_cli), "--workspace", "./older-workspace", "workspace", "show"],
                        previous,
                        env=os.environ | prior_env,
                    )
                    assert json.loads(older.stdout)["outcome"] == "OK"

                legacy = wheel_smoke.smoke(
                    [str(old_cli)],
                    cwd=previous,
                    fresh_shell=shell,
                    install_environment=prior_env,
                    launch_workspace="./older-workspace",
                    while_serving=launch_beside_old_host,
                )
            finally:
                server.shutdown()
                thread.join(timeout=5)
        repo_link = folder / "Repo link workspace"
        repo_link.mkdir()
        plugin_folder = folder / "Plugin workspace"
        plugin_folder.mkdir()
        installed = plugin(plugin_folder, claude, assets / wheel.name)
        checkout = wheel_smoke.smoke(
            ["uv", "run", "--project", str(ROOT), "--locked", "alphalattice"],
            cwd=repo_link,
            fresh_shell=shell,
            launch_workspace=command[-3],
        )
    return {
        "wheel": wheel.name,
        "wheel_sha256": hashlib.sha256(wheel.read_bytes()).hexdigest(),
        "uv_missing": UV_INSTALL,
        "older_install": legacy,
        "plugin": installed,
        "pinned_wheel": launched,
        "pinned_wheel_with_older": with_older,
        "repo_link": checkout,
    }


@maintainer_entry
def main() -> None:
    """Run the selected release preparation or install check."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--assets-only", action="store_true")
    modes.add_argument(
        "--packaging", action="store_true", help="Install and compare the release lock on Windows."
    )
    modes.add_argument("--first-use", action="store_true")
    modes.add_argument(
        "--prepare-first-use", action="store_true", help="Cache the trial's locked dependencies."
    )
    parser.add_argument("--claude")
    args = parser.parse_args()
    try:
        if args.assets_only:
            release_assets(args.out, args.wheel)
            return
        if args.packaging:
            print(json.dumps(check_packaging(args.wheel.resolve(), args.out.resolve())))
            return
        if args.first_use or args.prepare_first_use:
            first_use(args.wheel.resolve(), args.out.resolve(), prepare_only=args.prepare_first_use)
            return
        if not args.claude:
            parser.error("--claude is required for the install check")
        result = verify(args.wheel.resolve(), args.out.resolve(), args.claude)
    except subprocess.CalledProcessError as error:
        raise SystemExit(
            f"install_smoke.command_failed: {error.cmd} exited {error.returncode}\n"
            f"{error.stdout or ''}{error.stderr or ''}"
        ) from error
    except ValueError as error:
        if not str(error).startswith("install_smoke."):
            raise
        raise SystemExit(str(error)) from error
    args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
