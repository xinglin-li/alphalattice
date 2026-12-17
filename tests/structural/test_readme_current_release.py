import re
import tomllib
from pathlib import Path

import pytest

TEST_SCOPE = "whole-tree"
ROOT = Path(__file__).resolve().parents[2]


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


@pytest.mark.proves("pipeline.agent_guide_stamps_cover_project_release")
def test_agent_guides_are_checked_against_the_current_release() -> None:
    """Every stamped guide in the two shipped agent layouts covers the project release."""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    current = tuple(map(int, project["project"]["version"].split(".")))
    stamped = re.compile(r"(?m)^Last checked: [^\n]+ against (\d+\.\d+\.\d+)(?=[ \t]|$)")
    outdated = {}
    paths = (
        ROOT / "AGENTS.md",
        ROOT / "CLAUDE.md",
        *(ROOT / ".agents/skills").rglob("*.md"),
        *(ROOT / ".claude/skills").rglob("*.md"),
        *(ROOT / "skills").rglob("*.md"),
    )
    for path in paths:
        for version in stamped.findall(path.read_text(encoding="utf-8")):
            if tuple(map(int, version.split("."))) < current:
                outdated[path.relative_to(ROOT).as_posix()] = version
    assert not outdated, (
        f"Update Last checked stamps to {project['project']['version']}: {outdated}"
    )
