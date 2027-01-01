r"""Prepare release-wheel sidecars and prove the public install commands without an agent turn.

At the cut, bind the checkout's plugin, marketplace and Codex server to the cut wheel's
release, then extract the sidecars from the same wheel.

    uv run --locked python -m scripts.release.install_smoke \
        --wheel <release-wheel> --pin-checkout --out <asset-directory>
    uv run --locked python -m scripts.release.install_smoke \
        --wheel <release-wheel> --assets-only --out <asset-directory>

Attach the wheel and its three release assets, all from the same build, to the GitHub
release of the version's tag: `alphalattice-runtime-requirements.txt`,
`alphalattice-runtime-overrides.txt` and the manifest of their hashes. The native hosts
start `alphalattice==<version>` from PyPI with the two runtime files, by their sha256; the
asset directory's `.codex/config.toml` is the same published declaration.
"""

from __future__ import annotations

import argparse
import base64
import bz2
import functools
import hashlib
import http.server
import json
import lzma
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
from typing import Any
from zipfile import ZipFile

from packaging.markers import Marker, default_environment
from packaging.metadata import Metadata
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from packaging.version import Version
from scripts.release import wheel_build, wheel_smoke
from scripts.release.wheel_bundle import RELEASE_MANIFEST as RELEASE_MANIFEST
from scripts.release.wheel_bundle import RUNTIME as RUNTIME
from scripts.release.wheel_bundle import SIDECARS, release_bundle, wheel_metadata

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.interface.local_application.thin_cli import AGENT_SESSION_VARIABLES
from alphalattice.kernel.config import maintainer_entry

ROOT = Path(__file__).resolve().parents[2]
PYPI = "https://pypi.org/simple"
UV_INSTALL = "https://docs.astral.sh/uv/getting-started/installation/"
PLUGIN = "alphalattice@alphalattice-tools"
FIRST_USE_WALL_SECONDS = 600
SERVER_WALL_SECONDS = 300
FIRST_USE_NODE = (
    "tests/integration/product_host/test_first_use_goal.py::"
    "test_a_first_use_decides_its_own_preparations_data_issue_and_its_preparation_goes_on"
)

MODEL_NODE = (
    "tests/integration/product_host/test_local_web_factor_experiments.py::"
    "test_a_foreground_launch_trains_and_publishes_a_lightgbm_study"
)
WITHOUT_OPENMP = """(version 1)(allow default)(deny file-read* (subpath "/opt/homebrew/opt/libomp")
(subpath "/opt/homebrew/Cellar/libomp") (subpath "/usr/local/opt/libomp")
(subpath "/usr/local/Cellar/libomp") (subpath "/opt/local"))"""
"""A Mac with no OpenMP runtime installed, for one process and what it starts: the folders one is
installed in cannot be read. The machine's own installation is left as it is."""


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
from contextlib import redirect_stdout
from importlib import import_module, metadata
import json
from pathlib import Path
import sys
import sysconfig

site = sysconfig.get_path("purelib")
sys.path.insert(0, site)
libraries = json.loads((Path(site) / sys.argv[1]).read_bytes())
with redirect_stdout(sys.stderr):
    for name, entry in libraries.items():
        module = entry["module"]
        try:
            imported = import_module(module)
            distribution = metadata.distribution(name)
        except ImportError as error:
            raise SystemExit(
                f"install_smoke.script_library_unavailable: {name}: {error}"
            ) from error
        origin = Path(imported.__spec__.origin or "").resolve()
        location = Path(distribution.locate_file("")).resolve()
        if (
            not origin.is_relative_to(location)
            or metadata.PackagePath(origin.relative_to(location).as_posix())
            not in (distribution.files or ())
        ):
            raise SystemExit(f"install_smoke.script_library_wrong_owner: {name}: {module}")

print(json.dumps([
    dict(name=dist.metadata['Name'], version=dist.version, requires=dist.requires or [])
    for dist in metadata.distributions(path=[site])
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
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.upper().startswith(("UV_", "PIP_"))
    }
    # The installed tool is this check's output: the release workflow runs folder/bin next.
    tools = folder / "u"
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
        [
            str(tools / "alphalattice/Scripts/python.exe"),
            "-I",
            "-S",
            "-c",
            INSTALLED_METADATA,
            wheel_build.SCRIPT_LIBRARIES,
        ],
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
    guide = (ROOT / "scripts/release/launchers.md").read_text(encoding="utf-8")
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
        # The people's pages name the short installers; scripts/install holds the release's
        # version and files, checked by the structural tests.
        for name in ("README.md", "README.zh-CN.md"):
            text = (ROOT / name).read_text(encoding="utf-8")
            assert "https://alphalattice.dev/install.ps1" in text, name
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
    if "--constraints" in argv:
        argv[argv.index("--constraints") + 1] = requirements
    argv[argv.index("--overrides") + 1] = overrides
    return argv


RELEASE_ASSET = (
    "https://github.com/xinglin-li/alphalattice/releases/download/v{version}/alphalattice-{name}"
)
"""Where a release's two runtime files are published: its tag's GitHub release, never a
standing URL, since a published version's files are final."""

NATIVE_STARTUP_SECONDS = 600
"""Codex's wait for the server's start: a first start builds the tool environment and may fetch
Python. Measured cold start with margin, at most 600."""

CODEX_VARIABLES = ("CODEX_HOME",)
"""What Codex hands its server besides the variables it always does: its own folder, where a
session's record says what that session may do and which specialists it lists."""
NATIVE_TOOL_SECONDS = 540
"""Codex's wait for one call, the project configuration's own: a wait on a Task, or a first use's
step, says how much of it to use. Codex ends a call after 60 s where none is named."""

RELEASE_BOOT = re.sub(
    r'(?<!\(Exception\):\n)^ *""".*?"""\n',
    "",
    Path(__file__).with_name("release_boot.py").read_text(encoding="utf-8"),
    flags=re.MULTILINE | re.DOTALL,
)
"""The native hosts' MCP boot, less its docstrings, since a Windows command line holds 32,767
characters; an exception's is its body and stays. A published release names its exact PyPI
version and its two runtime files; a local release names its wheel too. The boot takes each
named file from the
folder, or from the copy the product keeps beside the project's record (`keep_release_files`),
when it has the named sha256, and only else fetches it. It writes nothing
into the project: the checked bytes go to a private directory, and uv reads only those
copies: the local wheel by its verified copy, the published one from PyPI alone, with every
inherited index setting removed. uv is named by the absolute path the outer `uv run` gives it
(`UV`), never searched for, and the boot refuses a uv or interpreter inside the opened
folder. uv reads no
configuration there and gets relative names in the private copy, since it splits a path at its
spaces; the server returns to the project folder before it starts. A changed file is never
used. The server always starts from uv's cache with no network, once the cache holds the whole
release: uv would otherwise ask PyPI about each package again, and a network away for a minute
would cost the session its server. A first start needs the network, and tries again while the
session is open. Each failure names its cause and what to do, in the answer to the call that
met it."""

COMMAND_CHARACTERS = 32_000
"""The longest start command a cut writes: Windows starts none past 32,767 characters, and uv
starts this one again with the longer path of its Python. It is read as JSON, whose quoting is a
little longer than Windows' own."""

BOOT_LAUNCH = ("run", "--no-project", "--no-config", "--isolated", "--managed-python")
"""The outer stage's uv flags, each from `uv run --help` (uv 0.11.28): `--no-project` avoids
discovering the project or workspace, `--no-config` avoids discovering configuration files
(`pyproject.toml`, `uv.toml`), `--isolated` runs the command in an isolated virtual environment,
and `--managed-python` requires a uv-managed Python (fetched when absent), so no interpreter of
the folder runs."""


def boot_script(python: str) -> str:
    """The release boot the hosts run, as the cut writes it and parity reads it: RELEASE_BOOT
    started with the wheel's Python series, PyPI's index and the release's words. bzip2 packs
    them, since its output is one on every platform; zlib's is not. The URL-safe letters hold no
    `+` or `/`, between which a few packed bytes would read as an internal label by chance."""
    packed = base64.urlsafe_b64encode(bz2.compress(release_tools(), 9)).decode()
    given = ", ".join(map(repr, (python, PYPI, packed)))
    return f"{RELEASE_BOOT}\n\nmain({given})\n"


def release_tools() -> bytes:
    """The introduction and the list of every tool, as the release's server answers them."""
    from alphalattice.interface.local_application.mcp_stdio import (  # lazy: loads the MCP SDK
        INTRODUCTION,
        tool_list,
    )

    tools = [tool.model_dump(by_alias=True, mode="json", exclude_none=True) for tool in tool_list()]
    return json.dumps([INTRODUCTION, tools], separators=(",", ":")).encode()


def boot(files: list[tuple[str, bytes]], python: str, selector: str = "") -> dict[str, object]:
    """uv's server entry for the release boot: each named file's location with the sha256 of its
    bytes, after the PyPI `selector` of a published release, and the Python series the wheel
    declares."""
    pinned = [part for location, data in files for part in (location, sha256(data))]
    script = boot_script(python)
    named = [selector] if selector else []
    launch = [*BOOT_LAUNCH, "--python", python, "python", "-I", "-c", script, *named, *pinned]
    if (length := len(json.dumps(["uv", *launch]))) > COMMAND_CHARACTERS:
        raise ValueError(
            f"install_smoke.start_command_too_long: {length} characters, and Windows starts no "
            f"more than {COMMAND_CHARACTERS} here; shorten release_boot.py or a tool's description"
        )
    return {"command": "uv", "args": launch}


def sha256(data: bytes) -> str:
    """A file's sha256, as the boot checks it."""
    return hashlib.sha256(data).hexdigest()


def local_boot(wheel: Path) -> dict[str, object]:
    """The boot of a wheel built on this machine: the wheel and the two runtime files beside it,
    each by file URI and sha256; a runtime file the folder lacks is refused by name."""
    files = [wheel, *(wheel.parent / f"alphalattice-{name}" for name in SIDECARS)]
    if missing := [file.name for file in files if not file.is_file()]:
        raise FileNotFoundError(f"install_smoke.runtime_file_missing: {', '.join(missing)}")
    return boot([(file.as_uri(), file.read_bytes()) for file in files], declared_python(wheel))


def published_boot(version: str, runtime: list[bytes], python: str) -> dict[str, object]:
    """The boot of a published release: its exact PyPI version and its tag's two runtime files."""
    located = [
        (RELEASE_ASSET.format(version=version, name=name), data)
        for name, data in zip(SIDECARS, runtime, strict=True)
    ]
    return boot(located, python, f"alphalattice=={version}")


def wheel_release(wheel: Path) -> tuple[str, dict[str, object]]:
    """A cut wheel's version and published boot, read from the wheel's own release bundle."""
    files, _, metadata = release_bundle(wheel)
    version = str(metadata.version)
    runtime = [files[f"alphalattice-{name}"] for name in SIDECARS]
    return version, published_boot(version, runtime, declared_python(wheel))


def write_plugin(folder: Path, server: dict[str, object], version: str | None = None) -> None:
    """Set the plugin manifest's server, and its version and the marketplace's when given."""
    path = folder / ".claude-plugin/plugin.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    # Claude Code reads neither field, and Codex both: one manifest serves the two hosts.
    codex = {
        "startup_timeout_sec": NATIVE_STARTUP_SECONDS,
        "tool_timeout_sec": NATIVE_TOOL_SECONDS,
        "env_vars": [*CODEX_VARIABLES],
    }
    manifest["mcpServers"]["alphalattice"] = {**server, **codex}
    if version is not None:
        manifest["version"] = version
        market = folder / ".claude-plugin/marketplace.json"
        listing = json.loads(market.read_text(encoding="utf-8"))
        (entry,) = (item for item in listing["plugins"] if item["name"] == "alphalattice")
        entry["version"] = version
        market.write_text(json.dumps(listing, indent=2) + "\n", encoding="utf-8", newline="\n")
    path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")


def write_codex(folder: Path, server: dict[str, object]) -> None:
    """Set the project's Codex server to the boot, keeping its timeouts and variables. It names no
    tools to enable: every app is offered the server's one list.

    Codex starts a project's servers once, at session start, so the server must start before
    any install; it runs with the person's token from a folder a turn can write, so it runs
    only the bytes the declaration names.
    """
    path = folder / ".codex/config.toml"
    text = path.read_text(encoding="utf-8")
    header = "\n[mcp_servers.alphalattice]\n"
    if text.count(header) != 1:
        raise ValueError("install_smoke.codex_server_missing: name the release's .codex folder")
    head, rest = text.split(header)
    body, after, tail = rest.partition("\n[")
    started = ("command = ", "args = ", "startup_timeout_sec = ", "enabled_tools = ")
    kept = [line for line in body.split("\n") if not line.startswith(started)]
    lines = [
        f"command = {json.dumps(server['command'])}",
        f"args = {json.dumps(server['args'])}",
        f"startup_timeout_sec = {NATIVE_STARTUP_SECONDS}",
    ]
    path.write_text(
        head + header + "\n".join([*lines, *kept]) + after + tail, encoding="utf-8", newline="\n"
    )


def pin_plugin(folder: Path, wheel: Path) -> None:
    """Bind a plugin copy to a local wheel and the runtime files beside it."""
    write_plugin(folder, local_boot(wheel))


def write_agent_packages(
    folder: Path,
    wheel: Path,
    server: dict[str, object],
    version: str,
) -> None:
    """Write the portable and Orca plugin folders from the wheel, bound to this release."""
    from alphalattice.capabilities.domain_contracts.runtime_resources import AGENT_APP_FILES

    with ZipFile(wheel) as archive:
        try:
            data = archive.read(f"alphalattice/_runtime/{AGENT_APP_FILES}")
        except KeyError:
            return  # Old releases have only their original marketplace package.
    packages = json.loads(lzma.decompress(data))["plugins"]
    portable = packages["portable"]
    manifest = json.loads(portable["plugin.json"])
    manifest["version"] = version
    mcp = json.loads(portable["mcp.json"])
    mcp["mcpServers"]["alphalattice"] = server
    legacy = {key: manifest[key] for key in ("name", "version", "description")} | {
        "skills": "./skills",
        "mcpServers": "./.mcp.json",
    }
    for name, document in {
        "plugin.json": manifest,
        "mcp.json": mcp,
        ".codex-plugin/plugin.json": legacy,
        ".mcp.json": mcp,
    }.items():
        portable[name] = json.dumps(document, ensure_ascii=False, indent=2) + "\n"
    orca = packages["orca"]["orca-plugin.json"]
    orca["version"] = version
    orca["contributes"]["mcpServers"] = [
        {
            "name": "alphalattice",
            **{key: server[key] for key in ("command", "args", "env") if key in server},
        }
    ]
    packages["orca"]["orca-plugin.json"] = json.dumps(orca, ensure_ascii=False, indent=2) + "\n"
    for name, files in packages.items():
        root = folder / ("agent-plugin" if name == "portable" else "orca-plugin")
        for relative, text in files.items():
            path = root / relative
            if not path.resolve().is_relative_to(root.resolve()):
                raise ValueError(f"install_smoke.app_asset_outside_package:{relative}")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")


def release_assets(folder: Path, wheel: Path, *, published: bool = False) -> None:
    """Write a release folder: the wheel, its two runtime files from the wheel itself, and the
    Codex declaration, bound to the published release or, by default, to these local files. A
    folder that holds no declaration of its own gets this checkout's."""
    folder.mkdir(parents=True, exist_ok=True)
    if (folder / wheel.name).resolve() != wheel.resolve():
        shutil.copyfile(wheel, folder / wheel.name)
    write_sidecars(wheel, folder)
    declaration = folder / ".codex/config.toml"
    if not declaration.is_file():
        declaration.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / ".codex/config.toml", declaration)
    local = folder / wheel.name
    if published:
        version, server = wheel_release(local)
    else:
        with ZipFile(local) as archive:
            version = str(wheel_metadata(archive, local).version)
        server = local_boot(local)
    write_codex(folder, server)
    write_agent_packages(folder, local, server, str(version))


def pin_checkout(root: Path, wheel: Path) -> None:
    """At the cut, bind the checkout's plugin, marketplace and Codex configuration to the cut
    wheel's published release: its PyPI version and its tag's runtime files by sha256."""
    version, server = wheel_release(wheel)
    write_plugin(root, server, version)
    write_codex(root, server)


def pins() -> tuple[Callable[[Path, Path], None], Callable[[Path, Path], None]]:
    """The steps that bind a release folder's plugin candidate and the folder itself to its
    local wheel, read when called."""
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


def train_model(wheel: Path) -> dict[str, object]:
    """Train LightGBM in the Host the documented command starts in the foreground: on a Mac, with
    every installed OpenMP runtime hidden from that command alone."""
    command, _ = documented_launcher(wheel=wheel)
    with owned_root() as tmp:
        folder = Path(tmp)
        write_sidecars(wheel, folder)
        files = [wheel.as_uri(), *((folder / f"alphalattice-{n}").as_uri() for n in SIDECARS)]
        launch = wheel_launcher(command, wheel, *files)[:-4]
        hidden = sys.platform == "darwin"
        if hidden:
            launch = ["/usr/bin/sandbox-exec", "-p", WITHOUT_OPENMP, *launch]
            bare = run([*launch[:-1], "python", "-c", "import lightgbm"], folder, check=False)
            if not bare.returncode or "libomp.dylib" not in bare.stderr:
                raise ValueError("install_smoke.openmp_not_hidden: LightGBM loaded a runtime")
        given = {
            "ALPHALATTICE_TEST_LAUNCH": json.dumps(launch),
            "ALPHALATTICE_TEST_LANE": "nightly",
        }
        trained = spawn.run(
            [sys.executable, "-m", "pytest", "-q", MODEL_NODE, "--basetemp", str(folder / "t")],
            cwd=ROOT,
            env=os.environ | given,
            check=True,
            text=True,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=1500,
        )
        if not re.search(r"^1 passed\b", trained.stdout, re.MULTILINE):
            raise ValueError(f"install_smoke.model_not_trained: {trained.stdout[-300:]}")
    return {"wheel": wheel.name, "trained": "dynamic_panel_lightgbm", "openmp_hidden": hidden}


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
    """Start the release manifest's boot with no AlphaLattice installed on PATH."""
    spec = manifest["mcpServers"]["alphalattice"]
    paths = environment.get("PATH", "").split(os.pathsep)
    tools = ("alphalattice", "alphalattice-mcp")
    isolated = os.pathsep.join(p for p in paths if not any(shutil.which(n, path=p) for n in tools))
    # uv is resolved before the strip: it may share a folder with an installed AlphaLattice.
    program = shutil.which(spec["command"], path=environment.get("PATH", ""))
    assert program is not None, "The plugin manifest needs its release launcher."
    return initialize_mcp([program, *spec["args"]], release, environment | {"PATH": isolated})


def initialize_mcp(command: list[str], folder: Path, environment: dict[str, str]) -> dict[str, str]:
    """Open a session as a host does and hold it open until the installed server itself answers,
    then read its clean exit. A start that is still installing answers the opening, and each
    early call, by itself; only the server refuses an unknown tool."""
    opening = {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "release-smoke", "version": "1"},
    }
    with tempfile.TemporaryFile() as log:
        process = subprocess.Popen(
            command,
            cwd=folder,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=log,
            env={**environment, "ALPHALATTICE_NETWORK_DISABLED": "1"},
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        assert process.stdin is not None and process.stdout is not None
        bound = threading.Timer(SERVER_WALL_SECONDS, process.kill)
        bound.start()
        try:

            def ask(key: int, method: str, params: dict[str, object]) -> dict[str, Any]:
                packet = {"jsonrpc": "2.0", "id": key, "method": method, "params": params}
                process.stdin.write(json.dumps(packet).encode() + b"\n")
                process.stdin.flush()
                reply = json.loads(process.stdout.readline() or b"{}")
                if reply.get("id") != key:
                    log.seek(0)
                    raise AssertionError(log.read().decode("utf-8", "replace"))
                return reply

            server: dict[str, str] = ask(0, "initialize", opening)["result"]["serverInfo"]
            process.stdin.write(b'{"jsonrpc": "2.0", "method": "notifications/initialized"}\n')
            for key in range(1, SERVER_WALL_SECONDS):
                reply = ask(key, "tools/call", {"name": "release_smoke", "arguments": {}})
                if "error" in reply:
                    break
            assert reply["error"]["code"] == -32602, reply
            process.stdin.close()
            assert process.wait(SERVER_WALL_SECONDS) == 0
        finally:
            bound.cancel()
            process.kill()
            process.wait(SERVER_WALL_SECONDS)
    assert server["name"] == "alphalattice"
    return server


def index_rehearsal(wheel: Path, output: Path) -> dict[str, object]:
    """Run the documented launcher on the verified TestPyPI file, using PyPI dependencies."""
    command, _ = documented_launcher(wheel=wheel)
    launcher = wheel_launcher(
        command,
        wheel,
        wheel.as_uri(),
        *((wheel.parent / f"alphalattice-{name}").as_uri() for name in SIDECARS),
    )
    options = launcher[: launcher.index("alphalattice")]
    options[1:1] = ["--no-config", "--default-index", PYPI]
    env = {
        name: value
        for name, value in os.environ.items()
        if name
        not in {
            "PYTHONHOME",
            "PYTHONPATH",
            "UV_INDEX",
            "UV_INDEX_URL",
            "UV_EXTRA_INDEX_URL",
            "UV_DEFAULT_INDEX",
            "UV_FIND_LINKS",
            "UV_NO_INDEX",
        }
    }
    with tempfile.TemporaryDirectory(dir=output.parent, prefix="pypi-rehearsal-") as temporary:
        folder = Path(temporary)
        env.update(
            ALPHALATTICE_DATA_ROOT=str(folder / "data"),
            ALPHALATTICE_CACHE_ROOT=str(folder / "cache"),
            ALPHALATTICE_MODEL_STORE=str(folder / "models"),
            ALPHALATTICE_BACKUP_ROOT=str(folder / "backup"),
            ALPHALATTICE_NETWORK_DISABLED="1",
        )
        help_result = run([*options, "alphalattice", "--help"], folder, env=env)
        assert "serve" in help_result.stdout, "install_smoke.launcher_help_missing"
        server = initialize_mcp([*options, "alphalattice-mcp"], folder, env)
        assert server["version"] == wheel.name.split("-")[1], "install_smoke.index_mcp_version"
        return {"launcher_help": "PASS", "mcp": server}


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


def read_doctor(stdout: str, returncode: int, tools: Path) -> dict[str, object]:
    """Read the pinned launcher doctor result and establish its interpreter owner."""
    diagnostic = f"install_smoke.doctor_report_invalid: exit {returncode}\n{stdout}"
    try:
        report = json.loads(stdout)
    except json.JSONDecodeError as error:
        raise ValueError(diagnostic) from error
    if not isinstance(report, dict):
        raise ValueError(diagnostic)
    failure = report.get("failure_code")
    if (
        failure != "native_bridge.project_declaration_missing"
        or returncode != 2
        or not report.get("research_nonblocking")
    ):
        raise ValueError(diagnostic)
    try:
        readiness = {item["key"]: item for item in report["host_readiness"]}
        installed_leg = readiness["installed_leg"]["facts"]
        owner = installed_leg["path_owner"]
        version = installed_leg["version"]
        interpreter = Path(readiness["python"]["facts"]["interpreter"])
    except (KeyError, TypeError) as error:
        raise ValueError(diagnostic) from error
    if owner != "ACTIVE_ENVIRONMENT" or interpreter.is_relative_to(tools):
        raise ValueError(diagnostic)
    return {
        "exit": returncode,
        "attachment": failure,
        "installed_leg": owner,
        "version": version,
    }


def owned_root() -> tempfile.TemporaryDirectory[str]:
    """The legacy and plugin smoke's one short root, removed on return: under the system temp
    folder as its real path. macOS's temp folder is under /var, a link to /private/var, and a
    workspace records its data root resolved while a catalog binds the root as spelled, so a Host
    beside the older one would open the other spelling and refuse it (data_layer.root_moved)."""
    return tempfile.TemporaryDirectory(prefix="al-", dir=os.path.realpath(tempfile.gettempdir()))


def verify(wheel: Path, claude: str) -> dict[str, object]:
    """Exercise both install paths against fresh workspaces, with no paid agent run."""
    command, blocks = documented_launcher(wheel=wheel)
    shell = "powershell" if os.name == "nt" else "bash"
    doctor, doctor_blocks = documented_launcher(doctor=True, wheel=wheel)
    launcher = blocks[shell].replace(shlex.join(command), "{launcher}")
    doctor_launcher = doctor_blocks[shell].replace(shlex.join(doctor), "{launcher}")
    assert "{launcher}" in launcher and "{launcher}" in doctor_launcher
    with owned_root() as tmp:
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

                def pinned_doctor(project: Path, install: dict[str, str]) -> dict[str, object]:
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
                    return read_doctor(
                        doctor.stdout, doctor.returncode, Path(install["UV_TOOL_DIR"])
                    )

                fresh = folder / "New workspace with spaces"
                fresh.mkdir()
                absent_uv(blocks[shell], shell, fresh)
                fresh_env = {
                    "UV_TOOL_DIR": str(folder / "eu"),
                    "UV_TOOL_BIN_DIR": str(folder / "eb"),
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
                launched["pinned_doctor"] = pinned_doctor(empty_project, fresh_env)
                previous = folder / "Old workspace"
                previous.mkdir()
                bins = folder / "b"
                prior_env = {
                    "UV_TOOL_DIR": str(folder / "u"),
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
                    with_older["pinned_doctor"] = pinned_doctor(previous, prior_env)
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
        plugin_folder = folder / "p"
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
    modes.add_argument("--index-rehearsal", action="store_true")
    modes.add_argument("--assets-only", action="store_true")
    modes.add_argument(
        "--pin-checkout",
        action="store_true",
        help="Bind this checkout's plugin, marketplace and Codex server to the cut release.",
    )
    modes.add_argument(
        "--packaging", action="store_true", help="Install and compare the release lock on Windows."
    )
    modes.add_argument("--first-use", action="store_true")
    modes.add_argument(
        "--prepare-first-use", action="store_true", help="Cache the trial's locked dependencies."
    )
    modes.add_argument(
        "--train-model", action="store_true", help="Train LightGBM from the documented launch."
    )
    parser.add_argument("--claude")
    args = parser.parse_args()
    try:
        if args.assets_only:
            release_assets(args.out, args.wheel, published=True)
            return
        if args.pin_checkout:
            pin_checkout(ROOT, args.wheel)
            return
        if args.packaging:
            print(json.dumps(check_packaging(args.wheel.resolve(), args.out.resolve())))
            return
        if args.first_use or args.prepare_first_use:
            first_use(args.wheel.resolve(), args.out.resolve(), prepare_only=args.prepare_first_use)
            return
        if args.index_rehearsal:
            result = index_rehearsal(args.wheel.resolve(), args.out.resolve())
        elif args.train_model:
            result = train_model(args.wheel.resolve())
        elif not args.claude:
            parser.error("--claude is required for the install check")
        else:
            result = verify(args.wheel.resolve(), args.claude)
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
