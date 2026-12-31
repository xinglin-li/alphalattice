"""What a person reads of what their agents learned, and of what they asked of every research."""

from __future__ import annotations

import re
from json import dumps
from typing import Any

import pytest

from alphalattice.control.product_host.composition import record_operations as record
from alphalattice.control.product_host.evaluation import learned
from alphalattice.foundation.data_layer import directions, experiences, history, lessons
from alphalattice.foundation.data_layer.log import uuid7
from alphalattice.interface.local_application import goal_history
from alphalattice.interface.local_application.web import LocalWebError
from tests._support.history_fixtures import recording_history as recording_history
from tests.integration.composition.test_record_operations import ENDED, Bench
from tests.integration.composition.test_record_operations import bench as bench
from tests.integration.composition.test_record_operations import worked as worked

TEST_SOURCE = "src/alphalattice/control/product_host/evaluation/learned.py"
FEW = "Two years are few."


def _read(bench: Bench, **asked: str) -> Any:
    return learned.read_workbench_lessons(bench.host, {key: [one] for key, one in asked.items()})


def _reviewed(bench: Bench, name: str, *said: Any) -> None:
    note = experiences.note_text("Read", "One work", "So it is", list(said))
    about = experiences.about(list(said))
    history.record_review("goal", bench.keys[name], "success", note, "claude", None, named=about)


@pytest.mark.proves("product_host.a_person_reads_what_their_agents_learned")
def test_a_lesson_names_its_work_and_an_agents_own_is_nowhere(worked: Bench) -> None:
    """What a first use, or a session the Host opened that did nothing, taught of the commands is
    in no row and no number of the page, nor is what it found of another lesson; a research's own
    about a command is neither. The Research log holds them by the same rule."""
    calm = worked.keys["Calm names"]
    (first,) = _read(worked)["rows"]
    worked.goal("Session work: evidence preview", **ENDED)
    _reviewed(worked, "Session work: evidence preview", "Preview it first.")
    idle = worked.keys["Session work: evidence preview"]
    history.record_finding(first["id"], "holds", ("goal", idle), "Read again.", "claude")
    _reviewed(worked, "First use", "Write the field as a list.")
    worked.goal("Later", beside=goal_history.Opening(handed=(calm,)), **ENDED)
    asks = {"lesson": "Ask for the field first.", "about": [{"kind": "command", "name": "judge"}]}
    _reviewed(worked, "Later", asks)

    page = _read(worked)

    ((row,), counts) = page["rows"], page["counts"]
    assert (row["said"], row["state"], row["work"]["title"]) == (FEW, "unverified", "Calm names")
    assert (counts["works"], counts["lessons"], counts["handed"]) == (1, 1, 1)
    assert page["opened"]["by"]["host"] == "codex"
    assert page["opened"] == _read(worked, lesson=row["id"])["opened"]
    assert [one["work"]["title"] for one in page["opened"]["handed"]] == ["Later"]
    behind = {of: _read(worked, works=of)["works"] for of in ("taught", "handed")}
    names = {of: [one["title"] for one in all_] for of, all_ in behind.items()}
    assert names == {"taught": ["Calm names"], "handed": ["Later"]}
    taught = {
        name: record.show(worked.host, worked.keys[name], faced=True)["taught"]
        for name in ("First use", "Session work: evidence preview", "Later", "Calm names")
    }
    assert [len(one) for one in taught.values()] == [0, 0, 0, 1]


@pytest.mark.proves("product_host.a_person_reads_what_their_agents_learned")
def test_what_is_asked_beside_a_list_is_read_at_the_lists_place(
    worked: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A lesson refuted after the list came is opened as the list has it and stands so on the next
    page, the works behind a number go on after the page that ended, and every lesson can be asked
    for at once."""
    monkeypatch.setattr(learned, "SHOWN", 1)
    worked.goal("Later", **ENDED)
    _reviewed(worked, "Later", "Costs decide it.")
    listed = _read(worked)
    lesson, place = listed["rows"][1]["id"], str(listed["at"])
    later = ("goal", worked.goal("Last", **ENDED))
    history.record_finding(lesson, "fails", later, "Not after costs.", "claude")
    before = str(_read(worked)["at"])
    history.record("goal.closed", later, {"state": "done", "outcome": "ACHIEVED"})

    beside, early, now = (
        _read(worked, lesson=lesson, **at) for at in ({"at": place}, {"at": before}, {})
    )
    onward = _read(worked, **{"from": f"{place}:{listed['rows'][0]['id']}"})
    first = _read(worked, works="taught", at=place)
    second = _read(worked, works="taught", **{"from": first["after"]})

    states = [page["opened"]["state"] for page in (beside, early, now)]
    assert states == ["unverified", "unverified", "broken"], "it counts from its work's end"
    assert (beside["counts"], beside["directions"]) == (listed["counts"], None)
    assert (onward["rows"], onward["after"]) == (listed["rows"][1:], None)
    named = [work["title"] for page in (first, second) for work in page["works"]]
    assert (named, second["after"]) == (["Later", "Calm names"], None)
    assert len(_read(worked, state="all")["rows"]) == now["counts"]["lessons"] == 2


@pytest.mark.proves("product_host.a_person_reads_what_their_agents_learned")
def test_what_another_workspace_found_is_nowhere_on_this_page(worked: Bench) -> None:
    """A work the Research log here does not hold lends no lesson its standing, and neither its
    words nor its own lesson's are shown; what a work of this workspace found counts."""
    log, asked = worked.log, dict.fromkeys(("workspace",), "elsewhere")
    calm = _read(worked)["rows"][0]["id"]
    log.record("workspace.created", ("workspace", "elsewhere"), {"name": "Elsewhere"})
    theirs = uuid7()
    log.record("goal.set", ("goal", theirs), {"title": "Theirs"}, **asked)
    log.record("goal.closed", ("goal", theirs), {"state": "done", "outcome": "ACHIEVED"}, **asked)
    agent = ("agent", "claude")
    note = experiences.note_text("Read", "One work", "So it is", ["Ten years are few."])
    seq = experiences.record_note(log, "goal", theirs, "success", note, actor=agent, **asked)
    (told,) = lessons.of_note(log, seq)
    for found, by in (("same", ("lesson", told)), ("fails", ("goal", theirs))):
        lessons.record_finding(log, calm, found, by, "Read there.", actor=agent, **asked)

    page = _read(worked, lesson=calm)

    row = page["opened"]
    assert (row["state"], row["borne_out"], row["found"]) == ("unverified", 0, [])
    assert (page["counts"]["lessons"], page["counts"]["broken"]) == (1, 0)
    assert not {"Ten years are few.", "Read there."} & set(re.findall(r'"([^"]*)"', dumps(page)))
    here = ("goal", worked.goal("Later", **ENDED))
    history.record("goal.closed", here, {"state": "done", "outcome": "ACHIEVED"})
    history.record_finding(calm, "holds", here, "Read here.", "claude")
    (one,) = _read(worked, lesson=calm)["opened"]["found"]
    assert (one["why"], one["work"]["title"]) == ("Read here.", "Later")


@pytest.mark.proves("product_host.a_person_reads_what_their_agents_learned")
def test_a_standing_direction_says_how_many_researches_were_handed_it(worked: Bench) -> None:
    """In the person's own words, the newest first; one taken back stands on the page no more."""
    log, workspace, person = worked.log, worked.workspace, ("person", "HUMAN")
    old, new = (
        directions.keep(log, said, workspace=workspace, goal=None, actor=person)
        for said in ("Never short.", "Hold ten names.")
    )
    for goal in ("Calm names", "Dropped"):
        directions.hand(log, [old], workspace=workspace, goal=worked.keys[goal], actor=person)
    assert [(one["said"], one["handed"]) for one in _read(worked)["directions"]] == [
        ("Hold ten names.", 0),
        ("Never short.", 2),
    ]
    directions.take_back(log, new.id, "Enough.", workspace=workspace, goal=None, actor=person)
    assert [one["id"] for one in _read(worked)["directions"]] == [old.id]


@pytest.mark.proves("product_host.a_person_reads_what_their_agents_learned")
def test_a_page_that_cannot_be_read_is_refused_by_name(bench: Bench) -> None:
    """An empty workspace answers with nothing learned; a field, a state, a page or a lesson that
    is none is refused."""
    empty = _read(bench)
    assert (empty["rows"], empty["counts"]["lessons"], empty["directions"]) == ([], 0, [])
    wrong = ({"kind": "all"}, {"state": "sure"}, {"from": ""}, {"works": "all"}, {"at": "now"})
    for asked in (*wrong, {"at": "1", "from": "1:none"}):
        with pytest.raises(LocalWebError):
            _read(bench, **asked)
    for asked in ({"from": "1:none"}, {"at": "999999"}, {"works": "taught", "from": "1:none"}):
        assert _read(bench, **asked)["failure_code"] == "experience.lesson_cursor_invalid"
    assert _read(bench, lesson="none")["failure_code"] == "experience.lesson_unknown"
