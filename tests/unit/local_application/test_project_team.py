"""What two versions of a member or a skill say: their texts, and what moved between them."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from alphalattice.foundation.data_layer.chain import digest
from alphalattice.interface.local_application import project_team
from alphalattice.interface.local_application.project_team import (
    ADDITION,
    OWN,
    Begun,
    Change,
    Member,
    Part,
    Team,
    Version,
    bodies,
    changed,
    described,
    difference,
    paired,
    parts,
)
from alphalattice.kernel.identity import blake3_hex
from tests._support.agent_project import ADDED, CODEX_CRO, CRO, FILES, SKILL

TEST_SOURCE = "src/alphalattice/interface/local_application/project_team.py"
AT_CLAUDE, AT_CODEX = {"claude-code": {"model": "haiku"}}, {"codex": {"model": "gpt"}}
TOLD = 'developer_instructions = """\nChallenge the book.\n"""\n'

type Make = Callable[..., Version]


@pytest.fixture
def made(tmp_path: Path) -> Make:
    """Make a version of files whose texts stand in the store; `None` for one no longer there."""

    def make(number: int, *files: tuple[str, dict[str, Any], str | bytes | None]) -> Version:
        spec = []
        for path, hosts, text in files:
            body = text.encode() if isinstance(text, str) else text or b"gone"
            address = digest(body)
            if text is not None:
                (tmp_path / blake3_hex(address)).write_bytes(body)
            spec.append({"path": path, "blake3": address, "hosts": hosts})
        return Version(number, "", {"files": spec}, 0)

    return make


def _parts(blobs: Path, member: Member, version: Version) -> list[Part]:
    return parts(bodies(blobs, [version]), member, version)


def _member(family: str = "agent", key: str = "alphalattice_cro") -> Member:
    return Member("lineage", family, key, [], True)


@pytest.mark.proves("local_application.two_versions_are_told_apart_word_by_word")
@pytest.mark.parametrize(
    ("old", "new", "told"),
    [
        ("a\nb\n", "a\nb\n", ["a\nb\n"]),
        ("", "a b\n", [[("new", "a b\n")]]),
        ("a b\n", "", [[("gone", "a b\n")]]),
        (
            "a\nkeep one holding you name\n",
            "a\nkeep one company it holds\n",
            [
                "a\n",
                [
                    ("same", "keep one "),
                    ("gone", "holding you name"),
                    ("new", "company it holds"),
                    ("same", "\n"),
                ],
            ],
        ),
        (
            "先读最近一季的公告。",
            "先读最近两季的公告。",
            [[("same", "先读最近"), ("gone", "一"), ("new", "两"), ("same", "季的公告。")]],
        ),
    ],
    ids=["the same", "all new", "all gone", "a line anew", "Chinese by character"],
)
def test_what_went_and_what_came_stand_apart_by_the_word(
    old: str, new: str, told: list[object]
) -> None:
    """A run of words written anew is one that went and one that came."""
    found = difference(old, new)
    assert [one.words if one.same is None else one.same for one in found] == told
    before = "".join(one.old if one.same is None else one.same for one in found)
    after = "".join(
        one.same if one.same is not None else "".join(s for kind, s in one.words if kind != "gone")
        for one in found
    )
    assert (before, after) == (old, new), "both texts stand whole"


@pytest.mark.proves("local_application.two_versions_are_told_apart_word_by_word")
def test_a_passage_too_long_to_compare_is_shown_as_gone_and_come(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """What is worked out is bounded over the whole text, not by each of its passages."""
    held = SequenceSizes()
    monkeypatch.setattr(project_team, "SequenceMatcher", held)
    line = " ".join(f"w{at}" for at in range(700))
    old = "\n".join(f"{line} {at}" for at in range(8))
    found = difference(old, old.replace("w", "v"))
    assert [kind for kind, _ in found[0].words] == ["gone", "new"]
    assert sum(held.pairs[1:]) <= 1


class SequenceSizes:
    """The matcher, with the size of each comparison asked of it."""

    def __init__(self) -> None:
        self.pairs: list[int] = []
        self.made = project_team.SequenceMatcher

    def __call__(self, junk: None, old: Any, new: Any, **more: Any) -> Any:
        self.pairs.append(len(old) * len(new))
        return self.made(junk, old, new, **more)


@pytest.mark.proves("local_application.a_members_texts_are_what_its_apps_are_told")
def test_a_member_of_two_apps_is_one_text_with_what_the_person_added_after_it(
    made: Make, tmp_path: Path
) -> None:
    """The lines at a file's head are facts beside the text, whichever way an app writes them."""
    version = made(
        1,
        (ADDED, {}, "Weigh the debt first.\n"),
        (CRO, AT_CLAUDE, FILES[CRO]),
        (CODEX_CRO, AT_CODEX, FILES[CODEX_CRO] + TOLD),
    )
    own, added = _parts(tmp_path, _member(), version)
    assert (own.place, own.name, own.text) == (OWN, "", "Challenge the book.")
    assert (added.place, added.name, added.text) == (ADDITION, "", "Weigh the debt first.")
    assert {app: said["model"] for app, said in own.hosts.items()} == {
        "claude-code": "haiku",
        "codex": "gpt",
    }
    assert described(own) == "alphalattice_cro does its part."


@pytest.mark.proves("local_application.a_members_texts_are_what_its_apps_are_told")
def test_a_skills_files_go_by_their_headings_its_own_text_first(made: Make, tmp_path: Path) -> None:
    folder = SKILL.removesuffix("SKILL.md")
    version = made(
        1,
        (folder + "references/costs.md", {}, "# What trading costs\nHalf a spread.\n"),
        (folder + "references/plain.md", {}, "No heading.\n"),
        (SKILL, AT_CLAUDE, FILES[SKILL]),
    )
    found = _parts(tmp_path, _member("skill", "alphalattice-research"), version)
    assert [(one.place, one.name) for one in found] == [
        ("SKILL.md", "SKILL"),
        ("references/costs.md", "What trading costs"),
        ("references/plain.md", "plain"),
    ]


@pytest.mark.proves("local_application.a_members_texts_are_what_its_apps_are_told")
@pytest.mark.parametrize(
    ("text", "why"),
    [(None, "gone"), (b"\0\1", "binary")],
    ids=["no longer in the store", "not a text"],
)
def test_a_text_that_cannot_be_shown_says_why(
    made: Make, tmp_path: Path, text: bytes | None, why: str
) -> None:
    [found] = _parts(tmp_path, _member(), made(1, (CRO, AT_CLAUDE, text)))
    assert (found.text, found.lost) == (None, why)
    kept = Version(1, "", {"files": [{"path": CRO, "not_kept": "credential"}]}, 0)
    [held] = _parts(tmp_path, _member(), kept)
    assert (held.text, held.lost) == (None, "credential")


@pytest.mark.proves("local_application.a_members_texts_are_what_its_apps_are_told")
def test_a_text_changed_in_the_store_is_not_shown_as_the_versions(
    made: Make, tmp_path: Path
) -> None:
    version = made(1, (CRO, AT_CLAUDE, FILES[CRO]))
    (tmp_path / blake3_hex(version.spec["files"][0]["blake3"])).write_text("Another.")
    [found] = _parts(tmp_path, _member(), version)
    assert (found.text, found.lost) == (None, "gone")


def _part(text: str | None, place: str = OWN, **hosts: dict[str, str]) -> Part:
    return Part(place, hosts, "", text, None)


def _gone(part: Part) -> Part:
    return part._replace(text=None, lost="absent")


@pytest.mark.proves("local_application.two_versions_are_told_apart_word_by_word")
@pytest.mark.parametrize(
    ("old", "new", "told"),
    [
        ([_part("a\nb")], [_part("a\nc\nd")], Change(2, 1, (), False)),
        (
            [_part("a", claude={"model": "x", "tools": "Read"})],
            [_part("a", claude={"model": "y"})],
            Change(0, 0, ("model", "tools"), False),
        ),
        ([_part("a", claude={})], [_part("a", claude={}, codex={})], Change(0, 0, (), True)),
        ([_part("a")], [_part("a"), _part("b\nc", ADDITION)], Change(2, 0, (), False)),
        ([_part("a"), _part("b\nc", ADDITION)], [_part("a")], Change(0, 2, (), False)),
        (
            [_part("a", claude={}), _part("b", codex={})],
            [_part("a\nc", claude={}), _part("b\nc", codex={})],
            Change(1, 0, (), False),
        ),
        (
            [_part("a", claude={}), _part("b\nc", codex={})],
            [_part("a", claude={}, codex={})],
            Change(1, 2, (), False),
        ),
    ],
    ids=[
        "lines",
        "facts",
        "an app",
        "a text more",
        "a text less",
        "one line for two apps",
        "one app is told what the other was",
    ],
)
def test_a_version_says_what_it_did_to_the_one_before(
    old: list[Part], new: list[Part], told: Change
) -> None:
    assert changed(old, new) == told


@pytest.mark.proves("local_application.two_versions_are_told_apart_word_by_word")
@pytest.mark.parametrize(
    ("old", "new", "pairs"),
    [
        (
            [_part("a", claude={}), _part("b", codex={})],
            [_part("a", claude={}, codex={})],
            [
                (_part("a", claude={}), _part("a", claude={})),
                (_part("b", codex={}), _part("a", codex={})),
            ],
        ),
        (
            [_part("a", claude={}, codex={})],
            [_part("a", claude={}), _part("b", codex={})],
            [
                (_part("a", claude={}), _part("a", claude={})),
                (_part("a", codex={}), _part("b", codex={})),
            ],
        ),
        (
            [_part("a", claude={})],
            [_part("a", claude={}, codex={})],
            [(_part("a", claude={}), _part("a", claude={}, codex={}))],
        ),
        (
            [_part("a", claude={}), _part("b", codex={})],
            [_part("a", claude={}), _part("c", ADDITION)],
            [
                (_part("a", claude={}), _part("a", claude={})),
                (_gone(_part("c", ADDITION)), _part("c", ADDITION)),
                (_part("b", codex={}), _gone(_part("b", codex={}))),
            ],
        ),
        (
            [_part("a", claude={}, codex={})],
            [_part("b", claude={})],
            [
                (_part("a", claude={}), _part("b", claude={})),
                (_part("a", codex={}), _gone(_part("a", codex={}))),
            ],
        ),
        (
            [_part("a", claude={}, codex={}), _part("c", ADDITION)],
            [_part("c", ADDITION)],
            [
                (_part("c", ADDITION), _part("c", ADDITION)),
                (_part("a", claude={}, codex={}), _gone(_part("a", claude={}, codex={}))),
            ],
        ),
    ],
    ids=[
        "told the same now",
        "told apart now",
        "an app more",
        "a text more and an app less",
        "one of two apps lost it",
        "both apps lost it",
    ],
)
def test_a_text_is_held_against_the_one_each_of_its_apps_was_told_before(
    old: list[Part], new: list[Part], pairs: list[tuple[Part, Part]]
) -> None:
    """What changed for one app is never hidden by another that was told the same all along."""
    assert paired(old, new) == pairs


@pytest.mark.proves("local_application.a_members_texts_are_what_its_apps_are_told")
def test_a_text_that_several_versions_hold_is_read_once(
    made: Make, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder, looks = SKILL.removesuffix("SKILL.md"), list[Path]()
    whole = Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes", lambda path: looks.append(path) or whole(path))
    costs = (folder + "references/costs.md", {}, "# What trading costs\n")
    texts = (FILES[SKILL], FILES[SKILL] + "More.\n")
    versions = [made(at, (SKILL, AT_CLAUDE, text), costs) for at, text in enumerate(texts, 1)]
    assert sorted(bodies(tmp_path, versions).values()) == sorted(
        text.encode() for text in (*texts, costs[2])
    )
    assert len(looks) == len(set(looks)) == 3


@pytest.mark.proves("local_application.a_work_stands_under_the_version_it_ran_with")
@pytest.mark.parametrize(
    ("reader", "works"),
    [(True, {"day": {1, 2}}), (False, {"g1": {1}, "g2": {1, 2}, "g3": set()})],
    ids=["a reader", "any other"],
)
def test_a_members_works_are_those_it_took_part_in(
    reader: bool, works: dict[str, set[int]]
) -> None:
    """A reader's are the bundles it read. A work of several starts keeps each version it had, and
    one that began as the project was written to has no sure version."""
    cro = _member()
    team = Team(
        [cro],
        [
            Begun("g1", None, {"lineage": 1}, True),
            Begun("g2", None, {"lineage": 1}, True),
            Begun("g2", None, {"lineage": 2}, True),
            Begun("g3", None, {"lineage": 2}, False),
            Begun("g4", None, {}, True),
            Begun("day", "alphalattice_cro", {"lineage": 1}, True),
            Begun("day", "alphalattice_cro", {"lineage": 2}, True),
            Begun("day", "alphalattice_evidence_analyst", {"lineage": 1}, True),
        ],
    )
    assert team.works(cro, reader) == works
    assert (team.member("lineage"), team.member("another")) == (cro, None)
