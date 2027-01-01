"""What a version of a project's member or skill holds, read from the project's own files."""

from __future__ import annotations

import errno
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from alphalattice.interface.local_application import project_instructions
from alphalattice.interface.local_application.project_instructions import read_project, whose
from alphalattice.kernel.clock import wall_time_ns
from alphalattice.kernel.identity import file_facts
from alphalattice.protocols.plugin_contract.agent_host import HostProfile
from tests._support.agent_project import (
    ADDED,
    CODEX_CRO,
    CRO,
    FILES,
    agent_project,
    write,
)

TEST_SOURCE = "src/alphalattice/interface/local_application/project_instructions.py"
MEMBER = ("agent", "alphalattice_cro")
VS_CODE_CRO = ".github/agents/alphalattice_cro.md"
KEY = "sk-ant-api03-" + "a" * 40


class Read:
    """One reading of a project: what each member's version holds, and the texts it stored."""

    def __init__(self, project: Path, held: Mapping[Any, Any] | None = None) -> None:
        self.stored: dict[str, bytes] = {}
        seen, self.unread, self.changed_ns = read_project(
            project, held or {}, self.stored.__setitem__
        )
        self.specs = {one.key: one.spec for one in seen}
        self.lines = {one.key: one.text for one in seen}

    def files(self, family: str, name: str) -> dict[str, dict[str, Any]]:
        return {one["path"]: one for one in self.specs[family, name]["files"]}


def _app(name: str, **more: Any) -> HostProfile:
    return HostProfile.model_validate(
        {
            "host_id": name,
            "title": name,
            "session_variable": "S",
            "follow": "Wait.",
            "first_request": {"guidance": "unmeasured", "tools": "unmeasured"},
            **more,
        }
    )


APPS = {
    "deepseek": _app(  # it reads Claude Code's cards, for helpers on the session's own model
        "deepseek", configuration=".deepseek/settings.json", role_model=None, role_effort=None
    ),
    "claude-code": _app(
        "claude-code",
        configuration=".claude/settings.json",
        skill=".claude/skills/alphalattice-research/SKILL.md",
        guide="CLAUDE.md",
    ),
    "codex": _app(
        "codex",
        configuration=".codex/config.toml",
        roles=".codex/agents",
        role_suffix=".toml",
        role_effort="model_reasoning_effort",
    ),
    "vs-code": _app(
        "vs-code",
        configuration=".vscode/settings.json",
        roles=".github/agents",
        role_model=None,
        role_effort=None,
    ),
}


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A project of the apps with one member and one skill."""
    monkeypatch.setattr(project_instructions, "AGENT_HOSTS", APPS)
    monkeypatch.setattr(project_instructions, "native_profile", APPS.__getitem__)
    return agent_project(tmp_path / "project")


@pytest.mark.proves("local_application.a_version_is_its_members_files")
def test_one_member_is_the_files_of_every_app_with_the_model_and_effort_each_takes(
    project: Path,
) -> None:
    """Two apps read one card, and the one whose helpers run on the session's own model takes none
    from it."""
    write(project, VS_CODE_CRO, FILES[CRO])
    read = Read(project)
    files = read.files(*MEMBER)
    assert {path: one["hosts"] for path, one in files.items()} == {
        CRO: {"claude-code": {"model": "haiku", "effort": "medium"}, "deepseek": {}},
        CODEX_CRO: {"codex": {"model": "gpt", "effort": "high"}},
        VS_CODE_CRO: {"vs-code": {}},
    }
    assert read.stored[files[CRO]["blake3"]] == FILES[CRO].encode()


@pytest.mark.proves("local_application.a_version_is_its_members_files")
@pytest.mark.parametrize(
    "line",
    ["Reads the rates.", '"Reads the rates."', ">-\n  Reads the rates.\n  Then says so."],
    ids=["plain", "quoted", "folded"],
)
def test_a_member_is_described_by_the_first_line_its_head_says(project: Path, line: str) -> None:
    text = f"---\nname: Macro\ndescription: {line}\n---\nText.\n"
    write(project, ".claude/agents/macro.md", text)
    read = Read(project)
    said = (read.specs["agent", "macro"]["name"], read.lines["agent", "macro"])
    assert said == ("Macro", "Reads the rates.")


@pytest.mark.proves("local_application.a_version_is_its_members_files")
def test_only_what_changed_is_stored_and_the_member_keeps_its_name(project: Path) -> None:
    first = Read(project)
    write(project, ADDED, "Weigh the debt first.\n")
    second = Read(project, first.specs)
    assert list(second.stored.values()) == [b"Weigh the debt first.\n"]
    assert second.specs[MEMBER]["name"] == "alphalattice_cro"
    assert second.lines[MEMBER] == "alphalattice_cro does its part."


@pytest.mark.proves("local_application.an_instruction_that_is_not_kept_says_so")
def test_a_text_with_a_credential_is_kept_as_its_digest_alone(project: Path) -> None:
    write(project, CRO, FILES[CRO] + KEY)
    read = Read(project)
    entry = read.files(*MEMBER)[CRO]
    assert entry.keys() == {"path", "blake3", "size", "not_kept", "hosts"}
    assert entry["not_kept"] == "credential"
    assert not any(KEY.encode() in body for body in read.stored.values())


@pytest.mark.proves("local_application.an_instruction_that_is_not_kept_says_so")
@pytest.mark.parametrize("fault", ["held", "grown"])
def test_a_file_that_cannot_be_read_now_is_named_and_its_member_left_out(
    project: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    """Another program holds the file for a while, or writes to it between its look and its
    read."""
    opened = os.open

    def now(path: Any, flags: int, mode: int = 0o777, **keywords: Any) -> int:
        if Path(path) == project / CRO:
            if fault == "held":
                raise PermissionError(13, "held")
            with Path(path).open("ab") as more:
                more.write(b"One more line.\n")
        return opened(path, flags, mode, **keywords)

    monkeypatch.setattr(os, "open", now)
    read = Read(project)
    assert read.unread == [CRO]
    assert read.specs.keys() == {("agent", "AGENTS.md"), ("skill", "alphalattice-research")}


@pytest.mark.proves("local_application.an_instruction_that_is_not_kept_says_so")
def test_a_read_ends_past_what_one_file_may_have(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file that has grown to any size takes no more of the Host than that."""
    monkeypatch.setattr(project_instructions, "MOST_OF_A_FILE", len(FILES[CRO]) - 1)
    with pytest.raises(OSError, match=os.strerror(errno.EFBIG)):
        project_instructions._read(project.resolve(), project / CRO, (project / CRO).stat(), None)


@pytest.mark.proves("local_application.a_version_is_its_members_files")
def test_a_file_written_to_as_it_is_read_is_read_once_more_and_marked(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The new text is as long as the old one, and its file says it is an old one."""
    proved = project_instructions.verified_file_digest
    after = FILES[CRO].replace("Challenge", "Challange")
    written: list[int] = []

    def now(path: Path, **more: Any) -> str:
        found = proved(path, **more)
        if path == project / CRO and not written:
            write(project, CRO, after)
            os.utime(path, (1, 1))
            written.append(wall_time_ns())
        return found

    monkeypatch.setattr(project_instructions, "verified_file_digest", now)
    read = Read(project)
    assert read.stored[read.files(*MEMBER)[CRO]["blake3"]] == after.encode()
    assert (read.unread, read.changed_ns >= written[0]) == ([], True)


@pytest.mark.proves("local_application.an_instruction_that_is_not_kept_says_so")
def test_a_file_that_is_not_the_one_at_its_path_is_not_kept(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What was opened is as long and as old as the project's own, and is another: a link stood in
    its place for that moment."""
    write(tmp_path, "apart.md", "x" * len(FILES[CRO]))
    stamp = (project / CRO).stat().st_mtime_ns
    os.utime(tmp_path / "apart.md", ns=(stamp, stamp))
    opened = os.open

    def now(path: Any, flags: int, mode: int = 0o777, **keywords: Any) -> int:
        there = tmp_path / "apart.md" if Path(path) == project / CRO else path
        return opened(there, flags, mode, **keywords)

    monkeypatch.setattr(os, "open", now)
    read = Read(project)
    assert (read.unread, MEMBER in read.specs) == ([CRO], False)
    assert (tmp_path / "apart.md").read_bytes() not in read.stored.values()


@pytest.mark.proves("local_application.a_version_is_its_members_files")
def test_a_file_whose_stamp_stands_is_not_read_again(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The clock is moved past the time in which a stamp is not yet trusted."""
    monkeypatch.setattr(file_facts, "RACY_SECONDS", -1.0)
    first = Read(project)
    taken: list[int | None] = []
    read = project_instructions._Bounded.read

    def counted(stream: Any, size: int | None = -1, /) -> bytes:
        taken.append(size)
        return read(stream, size)

    monkeypatch.setattr(project_instructions._Bounded, "read", counted)
    assert Read(project, first.specs).specs == first.specs
    assert taken == []


@pytest.mark.skipif(os.name == "nt", reason="Windows has no pipe among the files of a folder")
@pytest.mark.proves("local_application.an_instruction_that_is_not_kept_says_so")
def test_a_pipe_among_the_files_of_a_skill_is_named_and_not_waited_for(project: Path) -> None:
    os.mkfifo(project / ".claude/skills/alphalattice-research/pipe")
    files = Read(project).files("skill", "alphalattice-research")
    assert files[".claude/skills/alphalattice-research/pipe"]["not_kept"] == "irregular"


@pytest.mark.skipif(os.name == "nt", reason="Windows lets few accounts link a file")
@pytest.mark.proves("local_application.an_instruction_that_is_not_kept_says_so")
def test_a_member_that_is_a_link_is_named_without_its_text(project: Path, tmp_path: Path) -> None:
    write(tmp_path, "elsewhere.md", "Not of this project.")
    (project / ".claude/agents/linked.md").symlink_to(tmp_path / "elsewhere.md")
    read = Read(project)
    assert read.files("agent", "linked")[".claude/agents/linked.md"]["not_kept"] == "link"
    assert b"Not of this project." not in read.stored.values()


@pytest.mark.proves("local_application.an_instruction_that_is_not_kept_says_so")
@pytest.mark.parametrize(
    ("bound", "most"), [("MOST_FILES", 7), ("MOST_BYTES", 700), ("MOST_OF_A_FILE", 200)]
)
def test_what_a_project_has_beyond_a_bound_is_named_then_counted(
    project: Path, monkeypatch: pytest.MonkeyPatch, bound: str, most: int
) -> None:
    monkeypatch.setattr(project_instructions, bound, most)
    monkeypatch.setattr(project_instructions, "MOST_NAMED", 2)
    for place in range(4):
        write(project, f".claude/skills/alphalattice-research/zz/{place}.txt", "x" * 300)
    read = Read(project)
    files = read.files("skill", "alphalattice-research").values()
    assert [one["size"] for one in files if one.get("not_kept") == "bounds"] == [300, 300]
    assert read.specs["skill", "alphalattice-research"]["more"] in (1, 2)


@pytest.mark.proves("local_application.an_instruction_is_ours_changed_or_the_persons_own")
@pytest.mark.parametrize(
    ("files", "found"),
    [
        ({CRO: "a", CODEX_CRO: "b"}, "ours"),
        ({CRO: "a-as-another-launch-wrote-it"}, "ours"),
        ({CRO: "a", CODEX_CRO: "edited"}, "changed"),
        ({CRO: "a", ADDED: "an-addition"}, "changed"),
        ({CRO: None}, "changed"),
        ({".claude/agents/macro.md": "a"}, "own"),
    ],
    ids=["as-shipped", "another-launch", "edited", "added-to", "not-kept", "the-person's"],
)
def test_whose_a_version_is_is_told_by_its_files(files: dict[str, str | None], found: str) -> None:
    shipped = {CRO: frozenset({"a", "a-as-another-launch-wrote-it"}), CODEX_CRO: frozenset({"b"})}
    version = [{"path": path, "blake3": digest} for path, digest in files.items()]
    assert whose(version, shipped) == found
