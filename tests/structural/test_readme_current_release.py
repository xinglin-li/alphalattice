import json
import re
import tomllib
import zipfile
from pathlib import Path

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


def _launch_mismatches(
    root: Path, version: str, series: str, runtime: list[bytes]
) -> dict[str, object]:
    """Each field of the native launchers and both READMEs under `root` that does not name the
    published release `version`: its PyPI selector, its tag's runtime files and their pins from
    `runtime`, the rendered boot with the wheel's Python `series` and PyPI's index."""
    from scripts.release import install_smoke

    plugin = json.loads((root / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
    market = json.loads((root / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))
    (entry,) = (item for item in market["plugins"] if item["name"] == "alphalattice")
    server = tomllib.loads((root / ".codex/config.toml").read_text(encoding="utf-8"))
    server = server["mcp_servers"]["alphalattice"]
    args = server["args"]
    boot = args.index("-c") + 1
    rendered = args[boot]
    assets = [
        install_smoke.RELEASE_ASSET.format(version=version, name=name)
        for name in install_smoke.SIDECARS
    ]
    launch = [*install_smoke.BOOT_LAUNCH, "--python", series, "python", "-I", "-c"]
    expected: dict[str, object] = {
        "plugin.json version": version,
        "marketplace.json version": version,
        "plugin.json server": {"command": "uv", "args": args},
        "config.toml command": "uv",
        "config.toml launch": launch,
        "config.toml boot": install_smoke.boot_script(series),
        "config.toml boot rendered": (False, False, True, True),
        "config.toml wheel": f"alphalattice=={version}",
        "config.toml runtime files": assets,
        "config.toml runtime pins": [install_smoke.sha256(data) for data in runtime],
        "config.toml shape": (boot + 6, True),
    }
    named: dict[str, object] = {
        "plugin.json version": plugin["version"],
        "marketplace.json version": entry["version"],
        "plugin.json server": plugin["mcpServers"]["alphalattice"],
        "config.toml command": server["command"],
        "config.toml launch": args[:boot],
        "config.toml boot": rendered,
        "config.toml boot rendered": (
            "PYTHON_SERIES" in rendered,
            "PYPI_INDEX" in rendered,
            repr(series) in rendered,
            repr(install_smoke.PYPI) in rendered,
        ),
        "config.toml wheel": args[boot + 1],
        "config.toml runtime files": args[boot + 2 :: 2],
        "config.toml runtime pins": args[boot + 3 :: 2],
        "config.toml shape": (len(args), server["startup_timeout_sec"] <= 600),
    }
    for name in ("README.md", "README.zh-CN.md"):
        text = (root / name).read_text(encoding="utf-8")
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
    # The pins are those of the runtime files the wheel build writes from this tree's lock.
    from scripts.release import wheel_build

    built = [wheel_build.runtime_requirements(ROOT), wheel_build.runtime_overrides(ROOT)]
    mismatched = _launch_mismatches(
        ROOT, version, found.group(1), [text.encode() for text in built]
    )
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
        (tmp_path / name).write_text(f"uvx --with-requirements {assets}\n", encoding="utf-8")

    install_smoke.pin_checkout(tmp_path, wheel)

    assert _launch_mismatches(tmp_path, version, "3.14", runtime) == {}
