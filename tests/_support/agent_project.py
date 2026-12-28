"""A project of both agent apps as setup leaves it, with one member and one skill."""

from __future__ import annotations

from pathlib import Path

CRO = ".claude/agents/alphalattice_cro.md"
CODEX_CRO = ".codex/agents/alphalattice_cro.toml"
SKILL = ".claude/skills/alphalattice-research/SKILL.md"
ADDED = ".alphalattice/user/cards/alphalattice_cro.md"
HEAD = "---\nname: {name}\ndescription: {name} does its part.\nmodel: haiku\neffort: medium\n---\n"
FILES = {
    "AGENTS.md": "The guide.\n",
    "CLAUDE.md": "@AGENTS.md\n",
    CRO: HEAD.format(name="alphalattice_cro") + "Challenge the book.\n",
    CODEX_CRO: 'name = "alphalattice_cro"\nmodel = "gpt"\nmodel_reasoning_effort = "high"\n',
    SKILL: HEAD.format(name="alphalattice-research") + "Lead the research.\n",
    ".agents/skills/alphalattice-research/SKILL.md": "Lead the research.\n",
}


def write(project: Path, path: str, text: str) -> None:
    """Put a file into the project."""
    at = project / path
    at.parent.mkdir(parents=True, exist_ok=True)
    at.write_bytes(text.encode())


def agent_project(folder: Path) -> Path:
    """The project, made in `folder`."""
    for path, text in FILES.items():
        write(folder, path, text)
    return folder
