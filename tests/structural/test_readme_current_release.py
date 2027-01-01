import io
import json
import re
import subprocess
import tempfile
import tomllib
import urllib.request
import zipfile
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace

import pytest

TEST_SCOPE = "whole-tree"
ROOT = Path(__file__).resolve().parents[2]
FIRST_PUBLISHED = (0, 2, 16)  # the first release the native hosts start from PyPI


@pytest.mark.proves("pipeline.readmes_name_project_release")
def test_both_readmes_name_the_current_release() -> None:
    """The current release heading, sentence, notes link and date follow pyproject."""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    version = project["project"]["version"]
    anchor = f"docs/public-source/release-notes.md#{version.replace('.', '')}"
    date = re.compile(
        r"(?m)^Last checked: \d{4}-\d{2}-\d{2} against "
        + re.escape(version)
        + r"(?: at develop `[0-9a-f]{7,40}`)?$"
    )
    checks = {}
    for name, heading, current in (
        ("README.md", f"## {version}, now", f"**{version} is the current release.**"),
        ("README.zh-CN.md", f"## {version}\uff1a现已提供", f"**当前版本为 {version}。**"),
    ):
        text = (ROOT / name).read_text(encoding="utf-8")
        checks[name] = (heading in text, current in text, anchor in text, bool(date.search(text)))
    assert all(all(result) for result in checks.values()), checks


STAMP = re.compile(r"(?m)^Last checked: [^\n]+? against (\S+)")
RELEASE = re.compile(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2,3}")


def _stale_stamps(text: str, current: tuple[int, ...]) -> list[str]:
    """Each stamp in `text` older than `current`, and each naming no release form, by name."""
    stale = []
    for version in STAMP.findall(text):
        if RELEASE.fullmatch(version) is None:
            stale.append(f"malformed {version}")
        elif tuple(map(int, version.split("."))) < current:
            stale.append(version)
    return stale


@pytest.mark.proves("pipeline.agent_guide_stamps_cover_project_release")
@pytest.mark.parametrize(
    ("stamp", "stale"),
    [
        ("2026-12-21 against 0.2.15.1 at develop `a87c1227d`", []),
        ("2026-12-21 against 0.2.16", []),
        ("2026-12-18 against 0.2.15 at develop `007a37d76`", ["0.2.15"]),
        ("2026-12-21 against 0.2.15.01 at develop `a87c1227d`", ["malformed 0.2.15.01"]),
        ("2026-12-21 against 0.2.15.1.2", ["malformed 0.2.15.1.2"]),
        ("2026-12-21 against 0.2", ["malformed 0.2"]),
    ],
    ids=["four-part", "later", "older", "padded", "fifth", "short"],
)
def test_a_stamp_reads_three_or_four_part_releases(stamp: str, stale: list[str]) -> None:
    assert _stale_stamps(f"# Guide\nLast checked: {stamp}\n", (0, 2, 15, 1)) == stale


@pytest.mark.proves("pipeline.agent_guide_stamps_cover_project_release")
def test_agent_guides_are_checked_against_the_current_release() -> None:
    """Every stamped guide in the two shipped agent layouts covers the project release."""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    current = tuple(map(int, project["project"]["version"].split(".")))
    outdated = {}
    paths = (
        ROOT / "AGENTS.md",
        ROOT / "CLAUDE.md",
        *(ROOT / ".agents/skills").rglob("*.md"),
        *(ROOT / ".claude/skills").rglob("*.md"),
        *(ROOT / "skills").rglob("*.md"),
    )
    for path in paths:
        if stale := _stale_stamps(path.read_text(encoding="utf-8"), current):
            outdated[path.relative_to(ROOT).as_posix()] = stale
    assert not outdated, (
        f"Update Last checked stamps to {project['project']['version']}: {outdated}"
    )


@pytest.mark.proves("pipeline.a_cut_keeps_the_texts_of_the_release_before_it")
def test_every_release_before_this_one_has_its_texts_on_record() -> None:
    """Setup renews an untouched text of a release only where its digest is kept, so a release
    that is missing here leaves every project it set up on its old texts. Each on record shipped
    a text of its own, by which a project of it is told."""
    kept = "src/alphalattice/interface/local_application/released-texts.json"
    record = json.loads((ROOT / kept).read_text(encoding="utf-8"))
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    current = tuple(map(int, project["project"]["version"].split(".")))
    notes = (ROOT / "docs/public-source/release-notes.md").read_text(encoding="utf-8")
    named = re.findall(r"(?m)^## (\d+(?:\.\d+){2,3})$", notes)
    older = {one for one in named if (0, 3) <= tuple(map(int, one.split("."))) < current}
    missing = sorted(older - set(record["releases"]))
    assert not missing, (
        f"python scripts/release/project_upgrades.py --work <folder> record {' '.join(missing)}"
    )
    told = {release for texts in record["texts"].values() for release in texts.values()}
    assert told == set(record["releases"]) and older


def _launch_mismatches(
    root: Path, version: str, series: str, runtime: Sequence[bytes] = (), script: str | None = None
) -> dict[str, object]:
    """Each field of the native launchers and both READMEs under `root` that does not name the
    published release `version`: its PyPI selector, its tag's runtime files and their pins, the
    rendered boot with the wheel's Python `series` and PyPI's index. Where a cut has just written
    them, the pins are those of `runtime` and the boot is `script`. Between two cuts both stay the
    published release's: this tree's lock and tools may have moved on from its files."""
    from scripts.release import install_smoke

    plugin = json.loads((root / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
    market = json.loads((root / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))
    (entry,) = (item for item in market["plugins"] if item["name"] == "alphalattice")
    server = tomllib.loads((root / ".codex/config.toml").read_text(encoding="utf-8"))
    server = server["mcp_servers"]["alphalattice"]
    args = server["args"]
    boot = args.index("-c") + 1
    rendered = args[boot]
    pinned = args[boot + 3 :: 2]
    assets = [
        install_smoke.RELEASE_ASSET.format(version=version, name=name)
        for name in install_smoke.SIDECARS
    ]
    launch = [*install_smoke.BOOT_LAUNCH, "--python", series, "python", "-I", "-c"]
    expected: dict[str, object] = {
        "plugin.json version": version,
        "marketplace.json version": version,
        "plugin.json server": server,
        "config.toml command": "uv",
        "config.toml launch": launch,
        "config.toml boot": script or rendered,
        "config.toml boot rendered": True,
        "config.toml wheel": f"alphalattice=={version}",
        "config.toml runtime files": assets,
        "config.toml runtime pins": [install_smoke.sha256(data) for data in runtime] or pinned,
        "config.toml runtime digests": (len(install_smoke.SIDECARS), True),
        "config.toml shape": (boot + 6, True),
    }
    named: dict[str, object] = {
        "plugin.json version": plugin["version"],
        "marketplace.json version": entry["version"],
        "plugin.json server": plugin["mcpServers"]["alphalattice"],
        "config.toml command": server["command"],
        "config.toml launch": args[:boot],
        "config.toml boot": rendered,
        "config.toml boot rendered": f"main({series!r}, {install_smoke.PYPI!r}, " in rendered,
        "config.toml wheel": args[boot + 1],
        "config.toml runtime files": args[boot + 2 :: 2],
        "config.toml runtime pins": pinned,
        "config.toml runtime digests": (
            len(set(pinned)),
            all(re.fullmatch(r"[0-9a-f]{64}", pin) for pin in pinned),
        ),
        "config.toml shape": (len(args), server["startup_timeout_sec"] <= 600),
    }
    # The people's pages name the short installers, and the scripts hold this release's version
    # and the release's two files.
    names = [f"alphalattice-runtime-{kind}.txt" for kind in ("requirements", "overrides")]
    for script, line in (
        ("scripts/install/install.ps1", f"$Version = '{version}'"),
        ("scripts/install/install.sh", f"VERSION={version}\n"),
    ):
        text = (root / script).read_text(encoding="utf-8")
        expected[f"{script} version"] = True
        named[f"{script} version"] = line in text and all(name in text for name in names)
    # macOS's sh reads a Chinese character's bytes into the name before it: ${name}, never $name.
    shell = (root / "scripts/install/install.sh").read_text(encoding="utf-8")
    expected["install.sh names in braces"] = []
    named["install.sh names in braces"] = re.findall(
        r"\$[A-Za-z_][A-Za-z0-9_]*(?=[^\x00-\x7f])", shell
    )
    for name in ("README.md", "README.zh-CN.md"):
        text = (root / name).read_text(encoding="utf-8")
        expected[f"{name} installers"] = True
        named[f"{name} installers"] = (
            "irm https://alphalattice.dev/install.ps1 | iex" in text
            and "curl -LsSf https://alphalattice.dev/install.sh | sh" in text
        )
        # An agent that sets the folder up runs the release's locked files (For AI agents).
        tags = sorted(set(re.findall(r"releases/download/v([^/\s]+)/alphalattice-runtime-", text)))
        expected[f"{name} runtime files"] = ([version], True)
        named[f"{name} runtime files"] = (tags, all(asset in text for asset in assets))
    return {key: named[key] for key in expected if named[key] != expected[key]}


@pytest.mark.proves("pipeline.native_launchers_name_one_release")
def test_native_launchers_and_readmes_name_one_release() -> None:
    """The plugin, its marketplace entry and Codex's project server start the project version
    from PyPI through the reviewed boot, with its tag's two runtime files by sha256; both READMEs
    name the same files. The cut writes them all with install_smoke --pin-checkout."""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    version = project["version"]
    found = re.match(r">=(\d+\.\d+),", project["requires-python"])
    assert found is not None
    if tuple(map(int, version.split("."))) < FIRST_PUBLISHED:
        # Until the first release published to PyPI, the checked-in hosts keep the installed
        # command; that cut's install_smoke --pin-checkout writes the release boot into them.
        plugin = json.loads((ROOT / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
        market = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text("utf-8"))
        codex = tomllib.loads((ROOT / ".codex/config.toml").read_text(encoding="utf-8"))
        (entry,) = (item for item in market["plugins"] if item["name"] == "alphalattice")
        hosts = (
            plugin["mcpServers"]["alphalattice"]["command"],
            codex["mcp_servers"]["alphalattice"]["command"],
        )
        assert (plugin["version"], entry["version"], hosts) == (
            version,
            version,
            ("alphalattice-mcp", "alphalattice-mcp"),
        )
        return
    mismatched = _launch_mismatches(ROOT, version, found.group(1))
    assert not mismatched, f"rerun install_smoke --pin-checkout at the cut: {sorted(mismatched)}"


@pytest.mark.proves("pipeline.native_launchers_name_one_release")
def test_a_correct_first_published_cut_passes_parity(tmp_path: Path) -> None:
    """What a correct 0.2.16 cut writes, from this checkout's launchers and a 0.2.16 wheel,
    passes the same parity the checked-in tree meets from that version on."""
    from scripts.release import install_smoke

    for name in (
        ".claude-plugin/plugin.json",
        ".claude-plugin/marketplace.json",
        ".codex/config.toml",
    ):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_bytes((ROOT / name).read_bytes())
    version = ".".join(map(str, FIRST_PUBLISHED))
    runtime = [f"{name} of {version}\n".encode() for name in install_smoke.SIDECARS]
    wheel = tmp_path / f"alphalattice-{version}-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w") as package:
        package.writestr(
            f"alphalattice-{version}.dist-info/METADATA",
            f"Metadata-Version: 2.4\nName: alphalattice\nVersion: {version}\n"
            "Requires-Python: >=3.14,<4\n",
        )
        package.writestr(
            f"alphalattice-{version}.dist-info/WHEEL", "Wheel-Version: 1.0\nTag: py3-none-any\n"
        )
        for name, data in zip(install_smoke.SIDECARS, runtime, strict=True):
            package.writestr(install_smoke.RUNTIME + name, data)
    assets = " ".join(
        install_smoke.RELEASE_ASSET.format(version=version, name=name)
        for name in install_smoke.SIDECARS
    )
    for name in ("README.md", "README.zh-CN.md"):
        (tmp_path / name).write_text(
            "irm https://alphalattice.dev/install.ps1 | iex\n"
            "curl -LsSf https://alphalattice.dev/install.sh | sh\n"
            f"uvx --with-requirements {assets}\n",
            encoding="utf-8",
        )
    (tmp_path / "scripts/install").mkdir(parents=True)
    (tmp_path / "scripts/install/install.ps1").write_text(
        f"    $Version = '{version}'\n"
        "alphalattice-runtime-requirements.txt\nalphalattice-runtime-overrides.txt\n",
        encoding="utf-8",
    )
    (tmp_path / "scripts/install/install.sh").write_text(
        f"VERSION={version}\nalphalattice-runtime-requirements.txt\n"
        "alphalattice-runtime-overrides.txt\n",
        encoding="utf-8",
    )

    install_smoke.pin_checkout(tmp_path, wheel)

    script = install_smoke.boot_script("3.14")
    assert _launch_mismatches(tmp_path, version, "3.14", runtime, script) == {}


@pytest.mark.proves("pipeline.a_later_session_starts_with_the_network_away")
def test_a_later_session_starts_the_server_with_the_network_away(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A project's next session starts the server from the release files the product kept there."""
    from scripts.release import install_smoke, release_boot

    from alphalattice.capabilities.domain_contracts import project_layout

    project, release = tmp_path / "project", tmp_path / "_runtime"
    first = f"alphalattice-{install_smoke.SIDECARS[0]}"
    args = install_smoke.published_boot("9.8.7", [b"one", b"two"], "3.14")["args"]
    assert isinstance(args, list)
    located = args[args.index("-c") + 3 :]
    names = [at.rsplit("/", 1)[-1] for at in located[::2]]
    files = list(zip(names, located[::2], located[1::2], strict=True))
    kept = project / ".alphalattice" / first
    project.mkdir()
    (release / "config/release").mkdir(parents=True)
    for name, data in zip(install_smoke.SIDECARS, (b"one", b"two"), strict=True):
        (release / "config/release" / name).write_bytes(data)
    monkeypatch.setattr(project_layout, "resolve_playpen_root", lambda _: release)
    network: list[bytes | None] = []
    seen: list[object] = []
    cached: list[bool] = []

    def urlopen(location: str, timeout: float) -> io.BytesIO:
        seen.append(location.rsplit("/", 1)[-1])
        if network and (answer := network.pop(0)):
            return io.BytesIO(answer)
        raise OSError("away")

    def popen(command: list[str], *, cwd: str, **options: object) -> SimpleNamespace:
        code = 0
        if command[-1]:  # a start of the server: the look and the install run no code
            held = sorted(path.read_bytes() for path in Path(cwd).iterdir())
            seen.append(("--offline" in command, held))
        elif "--offline" in command:
            code = int(not cached)
        else:
            cached.append(True)
            seen.append("install")
        pipes = {name: io.BytesIO() for name in ("stdin", "stdout", "stderr")}
        return SimpleNamespace(wait=lambda seconds: code, **pipes)

    def start() -> release_boot.Start:
        seen.clear()
        session = release_boot.Session(io.BytesIO(), "9.8.7", [], "")
        folder = tempfile.mkdtemp(dir=tmp_path)
        started = release_boot.Start(session, tmp_path / "uv.exe", project, folder)
        monkeypatch.setattr(started.ended, "wait", lambda seconds: seen.append("wait"))
        return started

    def refused(code: str) -> list[object]:
        named = rf"release_boot\.{code}: .*open a new session in this folder"
        with pytest.raises(release_boot.Refused, match=named):
            start().serve(files, [])
        return seen

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(subprocess, "Popen", popen)
    monkeypatch.setattr(release_boot, "with_this_process", lambda child: None)

    tries = len(release_boot.PAUSES)
    assert refused("download_failed") == [first, "wait"] * tries + [first]
    network[:] = [None, b"one", b"two"]
    served = (True, [b"one", b"two"])
    start().serve(files, [])
    assert seen == [first, "wait", first, names[1], "install", served]
    project_layout.keep_release_files(project)
    assert list(project.iterdir()) == []  # no project of ours yet: nothing is written
    project_layout.record_research_workspace(project, project / "workspaces" / "first-use")
    start().serve(files, [])
    assert seen == [served]
    kept.write_bytes(b"changed")
    network[:] = [b"changed"]
    assert refused("hash_mismatch") == [first]
    project_layout.keep_release_files(project)
    assert kept.read_bytes() == b"one"
    kept.unlink()
    kept.symlink_to(foreign := tmp_path / "theirs")
    foreign.write_bytes(b"theirs")
    project_layout.keep_release_files(project)
    assert foreign.read_bytes() == b"theirs"
