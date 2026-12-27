"""Each version of an agent's prompt and of a skill is kept, and each work names those it ran under.

The files of a real folder pass through a real log and its blob store: only they show that a
version stands beside the one before it, and that two looks at once make one.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from threading import Barrier
from typing import Any, NamedTuple

import pytest

from alphalattice.foundation.data_layer import create_data_root
from alphalattice.foundation.data_layer.log import HostLog
from alphalattice.interface.local_application import project_instructions
from alphalattice.interface.local_application.project_instructions import (
    INSTRUCTED,
    Look,
    Seen,
    Work,
    keep,
)
from tests._support.agent_project import (
    ADDED,
    CODEX_CRO,
    CRO,
    FILES,
    HEAD,
    agent_project,
    write,
)

TEST_SOURCE = "src/alphalattice/interface/local_application/project_instructions.py"
FIRST = {"AGENTS.md": 1, "alphalattice_cro": 1, "alphalattice-research": 1}
AFTER = 1 << 62
"""A beginning that every file here was written before."""


class Kept(NamedTuple):
    """A project and the log its instructions are kept on."""

    project: Path
    log: HostLog
    blobs: Path

    def look(self, work: str, began_ns: int = AFTER) -> dict[str, int]:
        """What stood as the goal `work` began, each member with its version."""
        keep(self.log, "w1", self.blobs, self.project, [Work("goal", work)], began_ns)
        (found,) = self.sets(work)
        names = dict(self.log.read("SELECT definition_id, name FROM definition_lineage"))
        return {names[one].removeprefix("w1/"): at for one, at in found["members"]}

    def is_later(self, work: str) -> bool:
        """Whether the look of a work says that something was written to since it began."""
        ((marked,),) = self.log.read(
            "SELECT json_extract(attrs, '$.later') FROM event WHERE type = ? AND subject_id = ?",
            (INSTRUCTED, work),
        )
        return bool(marked)

    def sets(self, work: str) -> list[dict[str, Any]]:
        """What each event of a work names, whole."""
        rows = self.log.read(
            "SELECT v.spec FROM event e JOIN definition_version v"
            " ON v.definition_id = json_extract(e.attrs, '$.set[0]')"
            " AND v.version = json_extract(e.attrs, '$.set[1]')"
            " WHERE e.type = ? AND e.subject_id = ? ORDER BY e.seq",
            (INSTRUCTED, work),
        )
        return [json.loads(spec) for (spec,) in rows]


@pytest.fixture
def kept(tmp_path: Path) -> Iterator[Kept]:
    """A project of both apps with one member and one skill, looked at once for goal g1."""
    create_data_root(tmp_path / "data")
    with HostLog.open(tmp_path / "data") as log:
        log.record("workspace.created", ("workspace", "w1"), {"name": "w1"})
        one = Kept(agent_project(tmp_path / "project"), log, tmp_path / "data" / "blobs")
        assert one.look("g1") == FIRST
        yield one


def _touch(kept: Kept) -> None:
    os.utime(kept.project / CRO, (1, 1))


def _change(kept: Kept) -> None:
    write(kept.project, CRO, FILES[CRO] + "Say why.\n")


def _add(kept: Kept) -> None:
    write(kept.project, ADDED, "Weigh the debt first.\n")


def _add_to_the_guide(kept: Kept) -> None:
    write(kept.project, ".alphalattice/user/guide.md", "Answer in Chinese.\n")


def _own(kept: Kept) -> None:
    write(kept.project, ".claude/agents/desk/macro.md", HEAD.format(name="macro"))


def _gone(kept: Kept) -> None:
    (kept.project / CRO).unlink()
    (kept.project / CODEX_CRO).unlink()


@pytest.mark.proves("local_application.each_version_of_an_instruction_is_kept")
@pytest.mark.parametrize(
    ("moved", "now"),
    [
        (_touch, FIRST),
        (_change, FIRST | {"alphalattice_cro": 2}),
        (_add, FIRST | {"alphalattice_cro": 2}),
        (_add_to_the_guide, FIRST | {"AGENTS.md": 2}),
        (_own, FIRST | {"desk/macro": 1}),
        (_gone, {"AGENTS.md": 1, "alphalattice-research": 1}),
    ],
    ids=["the-same-text", "a-change", "an-addition", "the-guide's", "the-person's-own", "gone"],
)
def test_a_work_names_the_version_of_each_as_it_began(
    kept: Kept, moved: Callable[[Kept], None], now: dict[str, int]
) -> None:
    """Only a text that differs from the last is a new version, and a work names what is there."""
    moved(kept)
    assert kept.look("g2") == now
    assert kept.look("g1") == FIRST


@pytest.mark.proves("local_application.each_version_of_an_instruction_is_kept")
def test_a_member_that_comes_back_stands_at_its_last_version_and_an_earlier_text_is_a_new_one(
    kept: Kept,
) -> None:
    _gone(kept)
    kept.look("g2")
    agent_project(kept.project)
    assert kept.look("g3") == FIRST
    _change(kept)
    kept.look("g4")
    agent_project(kept.project)
    assert kept.look("g5")["alphalattice_cro"] == 3


@pytest.mark.proves("local_application.each_version_of_an_instruction_is_kept")
def test_two_works_that_begin_at_once_make_one_version(kept: Kept) -> None:
    _change(kept)
    together = Barrier(2)

    def begin(work: str) -> dict[str, int]:
        together.wait(10)
        return kept.look(work)

    with ThreadPoolExecutor(2) as pool:
        named = list(pool.map(begin, ("g2", "g3")))
    assert named == [FIRST | {"alphalattice_cro": 2}] * 2


@pytest.mark.proves("local_application.each_version_of_an_instruction_is_kept")
@pytest.mark.parametrize("moved", [_change, _own, _gone], ids=["a change", "one more", "gone"])
def test_a_set_is_marked_where_the_project_was_written_to_after_the_work_began(
    kept: Kept, moved: Callable[[Kept], None]
) -> None:
    """The look comes after the beginning, and cannot know what the work began under; what is gone
    by then has left its folder written to."""
    stamps = (one.stat() for one in [kept.project, *kept.project.rglob("*")])
    tick = project_instructions._CLOCK_TICK_NS
    began_ns = max(max(one.st_mtime_ns, one.st_ctime_ns) for one in stamps) + tick + 1
    kept.look("g2", began_ns)
    while time.time_ns() < began_ns:  # a file's own clock may stand a tick behind this one
        pass
    moved(kept)
    kept.look("g3", began_ns)
    assert (kept.is_later("g2"), kept.is_later("g3")) == (False, True)


@pytest.mark.proves("local_application.each_version_of_an_instruction_is_kept")
def test_a_days_task_and_each_bundle_read_for_it_name_their_own(kept: Kept) -> None:
    """The person edits a prompt between the day and its review: neither takes the other's."""
    day, bundle = Work("task", "t1"), Work("bundle", "b1", "alphalattice_cro", "g1", "t1")
    look = partial(keep, kept.log, "w1", kept.blobs, kept.project)
    look([day], AFTER)
    _change(kept)
    look([bundle, day], AFTER)
    rows = kept.log.read(
        "SELECT subject_kind, json_extract(attrs, '$.set[1]'), json_extract(attrs, '$.member'),"
        " json_extract(attrs, '$.goal'), json_extract(attrs, '$.task') FROM event"
        " WHERE type = ? AND subject_id IN ('t1', 'b1') ORDER BY seq",
        (INSTRUCTED,),
    )
    assert [tuple(row) for row in rows] == [
        ("task", 1, None, None, None),
        ("bundle", 2, "alphalattice_cro", "g1", "t1"),
    ]


@pytest.mark.proves("local_application.each_version_of_an_instruction_is_kept")
def test_every_member_of_a_large_project_is_named(
    kept: Kept, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Their names, and the paths that cannot be read, are many times what an event holds."""
    members = [Seen(("agent", f"m{at}"), "One.", {"files": []}) for at in range(150)]
    unread = [f"{at}/{'deep/' * 30}" for at in range(60)]
    monkeypatch.setattr(project_instructions, "read_project", lambda *_: Look(members, unread, 0))
    assert kept.look("g2") == {f"m{at}": 1 for at in range(150)}
    (found,) = kept.sets("g2")
    assert (found["unread"], found["unread_more"]) == (unread[:50], 10)


def _folder_link(target: Path, link: Path) -> None:
    """A folder link to `target`: a junction on Windows, a symlink elsewhere."""
    if os.name == "nt":
        __import__("_winapi").CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


@pytest.mark.proves("local_application.each_version_of_an_instruction_is_kept")
def test_a_folder_that_becomes_a_link_before_its_file_is_opened_gives_no_text(
    kept: Kept, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The file there is as long and as old as the project's own, on every system."""
    folder, apart = (kept.project / CRO).parent, tmp_path / "apart"
    write(apart, Path(CRO).name, "x" * len(FILES[CRO]))
    stamp = (kept.project / CRO).stat().st_mtime_ns
    os.utime(apart / Path(CRO).name, ns=(stamp, stamp))
    opened = os.open

    def now(path: Any, flags: int, mode: int = 0o777, **keywords: Any) -> int:
        if Path(path) == kept.project / CRO and not (tmp_path / "before").exists():
            folder.rename(tmp_path / "before")
            _folder_link(apart, folder)
        return opened(path, flags, mode, **keywords)

    monkeypatch.setattr(os, "open", now)
    assert "alphalattice_cro" not in kept.look("g2")
    (found,) = kept.sets("g2")
    assert found["unread"] == [CRO]
    assert not any(body.read_bytes().startswith(b"xxx") for body in kept.blobs.iterdir())


@pytest.mark.proves("local_application.each_version_of_an_instruction_is_kept")
def test_a_linked_folder_is_named_and_not_followed(kept: Kept, tmp_path: Path) -> None:
    write(tmp_path / "apart", "SKILL.md", "Not of this project.")
    _folder_link(tmp_path / "apart", kept.project / ".claude/skills/linked")
    _folder_link(tmp_path / "apart", kept.project / ".claude/agents/team")
    assert kept.look("g2") == FIRST
    (found,) = kept.sets("g2")
    assert found["unread"] == [".claude/agents/team", ".claude/skills/linked"]
    assert not any(b"Not of this" in body.read_bytes() for body in kept.blobs.iterdir())
