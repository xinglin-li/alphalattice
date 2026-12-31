"""The team's page over a real log: each member with whose it is and its works, one opened at a
version or beside another, and the works done under one of its versions."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from alphalattice.control.product_host.composition import record_operations as record
from alphalattice.control.product_host.composition import workbench_team
from alphalattice.control.product_host.composition.workbench_team import read_workbench_team
from alphalattice.foundation.data_layer.root import data_root
from alphalattice.interface.local_application.project_instructions import Work, keep
from alphalattice.interface.local_application.project_team import Version
from alphalattice.interface.local_application.web import LocalWebError
from tests._support.agent_project import (
    ADDED,
    CODEX_CRO,
    CRO,
    FILES,
    HEAD,
    SKILL,
    agent_project,
    write,
)
from tests._support.history_fixtures import recording_history as recording_history
from tests.integration.composition.test_record_operations import DAY, Bench
from tests.integration.composition.test_record_operations import bench as bench

TEST_SOURCE = "src/alphalattice/control/product_host/composition/workbench_team.py"
MACRO = ".claude/agents/macro.md"
REVIEWER, GUIDE, RESEARCH = "alphalattice_cro", "AGENTS.md", "alphalattice-research"


class Studio:
    """A workspace beside a project whose instructions change between its works."""

    def __init__(self, bench: Bench, project: Path) -> None:
        self.bench, self.project = bench, agent_project(project)
        self.works: dict[str, str] = {}
        self.bundles = 0

    def begins(self, name: str) -> None:
        """A goal of this name opens under what the project says now."""
        self.works[name] = self.bench.goal(name)
        self._look(Work("goal", self.works[name]))

    def is_reviewed(self, name: str) -> None:
        """A day of this name is reviewed by the reviewer."""
        self.works[name] = self.bench.keys[name] = self.bench.task(DAY, "SUCCEEDED")
        self.is_read(name)

    def is_read(self, name: str) -> None:
        """The reviewer reads one more bundle of that day."""
        self.bundles += 1
        self._look(Work("bundle", f"bundle-{self.bundles}", REVIEWER, task=self.works[name]))

    def _look(self, work: Work) -> None:
        log, workspace = self.bench.log, self.bench.workspace
        keep(log, workspace, data_root() / "blobs", self.project, [work], 1 << 62)

    def everyone(self) -> dict[str, dict[str, Any]]:
        answer: Any = read_workbench_team({})
        return {row["key"]: row for row in answer["members"]}

    def one(self, key: str, **asked: object) -> dict[str, Any]:
        query = {"member": self.everyone()[key]["id"]} | asked
        answer: Any = read_workbench_team({name: [str(value)] for name, value in query.items()})
        return answer

    def text(self, key: str, name: str = "", *, addition: bool = False, **asked: object) -> str:
        """The key of a text of a member: what the person added, or the one of this name."""
        texts = self.one(key, **asked)["texts"]
        return next(
            one["key"] for one in texts if (one["name"], one["addition"]) == (name, addition)
        )

    def under(self, key: str, **asked: object) -> dict[str, list[int]]:
        """The works the record lists of a member, each by its name with the versions it had."""
        query = {"member": self.everyone()[key]["id"]} | asked
        answer: Any = record.read_workbench_record(
            self.bench.host, {name: [str(value)] for name, value in query.items()}
        )
        called = {work: name for name, work in self.works.items()}
        return {called[row["id"]]: row["versions"] for row in answer["entries"]}


@pytest.fixture
def studio(bench: Bench, tmp_path: Path) -> Studio:
    """Two goals and two reviewed days, with the reviewer's card changed between the days, the
    person's own member made and taken away, and an addition to the reviewer."""
    one = Studio(bench, tmp_path / "project")
    write(one.project, MACRO, HEAD.format(name="macro") + "Follow the rates.\n")
    one.begins("first")
    one.is_reviewed("monday")
    (one.project / MACRO).unlink()
    write(one.project, CRO, FILES[CRO].replace("the book", "the whole book"))
    write(one.project, ADDED, "Weigh the debt first.\n")
    one.is_reviewed("tuesday")
    one.begins("second")
    return one


@pytest.mark.proves("composition.a_member_opens_with_its_versions_and_their_works")
def test_everyone_of_the_project_stands_with_their_works(studio: Studio) -> None:
    """How often one took part is said only where it is known, and one that is gone stays."""
    rows = studio.everyone()
    told = ("family", "name", "source", "stands", "version", "works", "known")
    assert {key: tuple(row[name] for name in told) for key, row in rows.items()} == {
        GUIDE: ("agent", GUIDE, "changed", True, 1, 2, True),
        REVIEWER: ("agent", REVIEWER, "changed", True, 2, 2, True),
        RESEARCH: ("skill", RESEARCH, "changed", True, 1, 2, True),
        "macro": ("agent", "macro", "own", False, 1, 1, False),
    }
    assert rows["macro"]["says"] == "macro does its part."
    assert rows[REVIEWER]["apps"] == ["Claude Code", "Codex", "DeepSeek Harness"]


@pytest.mark.proves("composition.a_member_opens_with_its_versions_and_their_works")
def test_a_member_opens_on_its_newest_text_and_at_any_version(studio: Studio) -> None:
    opened = studio.one(REVIEWER)
    assert [(one["number"], one["works"]) for one in opened["versions"]] == [(2, 1), (1, 1)]
    assert opened["shown"]["text"] == "Challenge the whole book."
    assert opened["change"]["added"] == 2, "the line anew and the person's own"
    assert [one["addition"] for one in opened["texts"]] == [False, False, True]
    first = studio.one(REVIEWER, version=1)
    assert (first["shown"]["text"], first["change"]) == ("Challenge the book.", None)
    key = studio.text(REVIEWER, addition=True)
    added = studio.one(REVIEWER, text=key)
    assert (added["text"], added["shown"]["text"]) == (key, "Weigh the debt first.")
    models = {one["app"]: one.get("model") for one in added["heads"]}
    assert models == {"Claude Code": "haiku", "DeepSeek Harness": None, "Codex": "gpt"}


@pytest.mark.proves("composition.a_member_opens_with_its_versions_and_their_works")
def test_two_versions_open_on_the_text_that_moved(studio: Studio) -> None:
    """A part one of the two does not have is there to choose, and says so."""
    beside = studio.one(REVIEWER, version=2, against=1)
    assert beside["passages"] == [
        {
            "old": "Challenge the book.",
            "words": [("same", "Challenge the "), ("new", "whole "), ("same", "book.")],
        }
    ]
    assert beside["described"] == [{"same": "alphalattice_cro does its part."}]
    write(studio.project, CRO, FILES[CRO])
    studio.begins("third")
    back = studio.one(REVIEWER, version=3, against=2, text=studio.text(REVIEWER, addition=True))
    assert back["passages"] == [{"same": "Weigh the debt first."}]
    (studio.project / ADDED).unlink()
    studio.begins("fourth")
    gone = studio.one(REVIEWER, version=4, against=3)
    assert (gone["texts"][-1]["addition"], gone["shown"]["lost"]) == (True, "absent")
    assert gone["text"] == gone["texts"][-1]["key"]
    assert gone["passages"] == [
        {"old": "Weigh the debt first.", "words": [("gone", "Weigh the debt first.")]}
    ]


@pytest.mark.proves("composition.a_member_opens_with_its_versions_and_their_works")
def test_the_record_lists_the_works_of_a_member_by_its_version(studio: Studio) -> None:
    assert studio.under(REVIEWER) == {"monday": [1], "tuesday": [2]}
    assert studio.under(REVIEWER, version=1) == {"monday": [1]}
    assert studio.under(GUIDE) == {"first": [1], "second": [1]}
    assert studio.under("macro") == {"first": [1]}


@pytest.mark.proves("composition.a_member_opens_with_its_versions_and_their_works")
def test_a_work_read_under_two_versions_stands_under_both(studio: Studio) -> None:
    studio.is_read("monday")
    assert studio.under(REVIEWER) == {"monday": [1, 2], "tuesday": [2]}
    assert studio.under(REVIEWER, version=1) == {"monday": [1, 2]}
    opened = studio.one(REVIEWER)
    assert [(one["number"], one["works"]) for one in opened["versions"]] == [(2, 2), (1, 1)]
    assert opened["works"] == 2, "a work is one, however often it was read for"


@pytest.mark.proves("composition.a_member_opens_with_its_versions_and_their_works")
def test_what_changed_for_one_app_is_there_to_choose(studio: Studio) -> None:
    """Another app that was told the same all along does not hide it."""
    told = 'developer_instructions = """\n{}\n"""\n'
    write(studio.project, CODEX_CRO, FILES[CODEX_CRO] + told.format("Go easy on the book."))
    studio.begins("third")
    write(studio.project, CODEX_CRO, FILES[CODEX_CRO] + told.format("Challenge the whole book."))
    studio.begins("fourth")
    beside = studio.one(REVIEWER, version=4, against=3)
    own = [one["apps"] for one in beside["texts"] if not one["addition"]]
    assert ["Codex"] in own
    assert (beside["against"]["text"], beside["shown"]["text"]) == (
        "Go easy on the book.",
        "Challenge the whole book.",
    )
    assert (beside["change"]["added"], beside["change"]["removed"]) == (1, 1)
    alone = studio.one(REVIEWER, version=4)
    assert ["Codex"] not in [one["apps"] for one in alone["texts"]], "told the same now"


@pytest.mark.proves("composition.a_member_opens_with_its_versions_and_their_works")
def test_a_page_reads_two_versions_at_most_and_each_once(
    studio: Studio, monkeypatch: pytest.MonkeyPatch
) -> None:
    for number, name in enumerate(("third", "fourth", "fifth")):
        write(studio.project, CRO, FILES[CRO] + f"Line {number}.\n")
        studio.begins(name)
    real, asked = workbench_team.bodies, list[set[int]]()

    def counted(blobs: Path, versions: Sequence[Version]) -> dict[str, bytes]:
        asked.append({one.number for one in versions})
        return real(blobs, versions)

    monkeypatch.setattr(workbench_team, "bodies", counted)
    member = {"member": [studio.everyone()[REVIEWER]["id"]]}
    asked.clear()  # the list reads each member's newest version, once
    beside: Any = read_workbench_team(member | {"version": ["5"], "against": ["2"]})
    assert (beside["against"]["number"], beside["shown"]["number"]) == (2, 5)
    read_workbench_team(member | {"version": ["5"]})
    read_workbench_team(member | {"version": ["1"]})
    assert asked == [{5, 2}, {5, 4}, {1}], "no other version is read, and none twice"


@pytest.mark.proves("composition.a_member_opens_with_its_versions_and_their_works")
@pytest.mark.parametrize(
    ("asked", "sides"),
    [
        ({}, (1, 2)),
        ({"version": 1}, (2, 1)),
        ({"version": 2, "against": 2}, (1, 2)),
    ],
    ids=["the one before it", "after the first", "never itself"],
)
def test_a_version_is_held_against_another(
    studio: Studio, asked: dict[str, object], sides: tuple[int, int]
) -> None:
    beside = studio.one(REVIEWER, **{"against": "before"} | asked)
    assert (beside["against"]["number"], beside["shown"]["number"]) == sides
    assert "against" not in studio.one(GUIDE, against="before"), "it has one version"


@pytest.mark.proves("composition.a_member_opens_with_its_versions_and_their_works")
def test_no_answer_of_the_page_names_a_file(studio: Studio) -> None:
    """A text goes by a key; the path it stands at stays with the reader."""
    write(studio.project, SKILL.replace("SKILL.md", "references/costs.md"), "# Costs\nHalf.\n")
    studio.begins("third")
    opened = studio.one(RESEARCH, text=studio.text(RESEARCH, "Costs"))
    assert opened["shown"]["text"] == "# Costs\nHalf."
    assert "references" not in json.dumps(opened)


@pytest.mark.proves("composition.a_member_opens_with_its_versions_and_their_works")
@pytest.mark.parametrize(
    ("asked", "code"),
    [
        ({"who": "me"}, "workbench.query_field_unknown"),
        ({"member": "nobody"}, "local_web.query_parameter_invalid:member"),
        ({"version": 9}, "local_web.query_parameter_invalid:version"),
        ({"against": "x"}, "local_web.query_parameter_invalid:against"),
    ],
    ids=["a word it does not know", "nobody", "no such version", "no number"],
)
def test_what_is_not_there_is_refused_by_its_name(
    studio: Studio, asked: dict[str, object], code: str
) -> None:
    with pytest.raises(LocalWebError, match=code):
        studio.one(CODEX_CRO.split("/")[-1].removesuffix(".toml"), **asked)
