"""A set of versions on the log: named whole before the first of them runs, and counted whole."""

from __future__ import annotations

import secrets
from dataclasses import replace

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import create_data_root
from alphalattice.foundation.data_layer import history_file_sets as sets
from alphalattice.foundation.data_layer import history_file_tries as tries
from alphalattice.foundation.data_layer.history_entries import done, entries, tried_for
from alphalattice.foundation.data_layer.history_file_research import research
from alphalattice.foundation.data_layer.history_file_tries import FileFault
from alphalattice.foundation.data_layer.log import HostLog, uuid7
from alphalattice.foundation.data_layer.scripts import Said
from tests._support.history_fixtures import FILE_ENTRY as ENTRY
from tests.integration.data_layer.test_history_entries import goal

TEST_SOURCE = "src/alphalattice/foundation/data_layer/history_file_sets.py"

AGENT = ("agent", "claude")
REFUSED = {"code": "strategy_file.invalid", "what": "it has no positions", "change": "write it"}


@pytest.fixture
def log(tmp_path):
    """A log with one workspace, open as its Host holds it."""
    create_data_root(tmp_path / "data")
    with HostLog.open(tmp_path / "data") as opened:
        opened.record("workspace.created", ("workspace", "w1"), {"name": "w1"})
        yield opened


def _version(name, *, source=None, refused=None, **changed):
    entry = replace(ENTRY, file=f"blake3:{name}", label=name, **changed)
    entered = entry if refused is None else None
    return sets.Version(name, entry.file, {"names": name}, entered, source, refused)


def _enter(log, *versions, set_id=None, **more):
    """A set of these versions, entered: its id."""
    set_id = set_id or uuid7()
    said = {"goal": None, "label": "how many names", "idea": "Fewer is better.", "chance": 0.3}
    sets.enter_set(log, "w1", set_id, versions, **said | more, valid_to="2025-12-19", actor=AGENT)
    return set_id


def _start(log, entry, trial, of_set=None):
    bound = {"judge": entry.judge, "costs": entry.costs, "of_set": of_set, "actor": AGENT}
    tries.start(log, "w1", trial, entry.file, **bound)


def _alone(log, name):
    """A file entered and started by itself: its try."""
    entry = replace(ENTRY, file=f"blake3:{name}", label=name)
    trial = tries.enter(log, "w1", entry, actor=AGENT).trial_id
    _start(log, entry, trial)
    return trial


def _run(log, set_id, version):
    """The next version of a set, begun under it: its try."""
    held = sets.read_set(log, "w1", set_id)
    trial = next(one.trial for one in held.versions if one.name == version.name)
    _start(log, version.entry, trial, set_id)
    return trial


@pytest.mark.proves("data_layer.a_set_is_entered_whole_before_it_runs")
def test_a_set_is_entered_whole_as_it_was_named(log):
    """In its order, with what each varies, and changed from another of the set wherever that one
    stands; the one its check refused has the code and no try. Where the log refuses one of them,
    nothing of the set is left."""
    named = [_version("20", source="blake3:30"), _version("10", refused=REFUSED), _version("30")]
    set_id = _enter(log, *named)
    _enter(log, *named, set_id=set_id)  # a Task that goes on enters it again

    (held,) = sets.sets_of(log, "w1", None)
    assert [(one.name, one.trial is None, one.refused) for one in held.versions] == [
        ("20", False, None),
        ("10", True, REFUSED),
        ("30", False, None),
    ]
    assert (held.idea, held.label, held.ended) == ("Fewer is better.", "how many names", None)
    parents = {one.label: one.parent for one in research(log, "w1", None).tries}
    assert parents == {"20": held.versions[2].trial, "30": None}
    assert sets.newest_set(log, "w1", held.key) == held
    assert sets.newest_set(log, "w1", sets.key_of(None, ["blake3:20"])) is None

    before = len(log.read("SELECT 1 FROM event"))
    with pytest.raises(DataError, match="parent"):
        _enter(log, _version("50"), _version("60", parent=str(uuid7())))
    assert len(log.read("SELECT 1 FROM event")) == before


@pytest.mark.proves("data_layer.a_set_counts_whole_from_its_first_run")
@pytest.mark.parametrize("compared", [0, 40])
def test_every_version_is_held_to_the_bar_of_its_whole_set(log, compared):
    """A set counts from its own first run, not from its entry nor from another set's. A file judged
    by itself meanwhile counts what has started, as it always did, and moves the bar of no version
    of the set. What scripts had compared counts once, from the entry."""
    before = _alone(log, "before")
    versions = [_version(name) for name in ("before", "10", "20", "30")]
    named = [*versions, _version("40", refused=REFUSED)]
    said = {"scripts": Said(None, "claude-code:s1", compared, "the set")}
    set_id = _enter(log, *named, **said)
    _enter(log, *named, set_id=set_id, **said)
    assert tries.counted(log).files == 1 + compared

    first = _run(log, set_id, versions[1])
    beside = _alone(log, "beside")
    last = _run(log, set_id, versions[3])
    other = [_version("beside"), _version("50")]
    later = _run(log, _enter(log, *other), other[1])

    held = {first: 4, beside: 3, last: 4, later: 5}
    held = {before: 1} | {trial: files + compared for trial, files in held.items()}
    then = {one.trial_id: one.files_then for one in research(log, "w1", None).tries}
    assert {trial: then[trial] for trial in held} == held
    assert {trial: tries.counted(log, trial).files for trial in held} == held
    ran = sets.ran(log, sets.sets_of(log, "w1", None))[set_id]
    assert {
        trial: (one.files_then, one.files_now) for trial, one in ran.items() if one.began_us
    } == {
        before: (1, 5 + compared),
        first: (4 + compared, 5 + compared),
        last: (4 + compared, 5 + compared),
    }
    assert tries.counted(log).files == 5 + compared


@pytest.mark.proves("data_layer.a_set_counts_whole_from_its_first_run")
def test_what_never_began_leaves_the_count_when_a_set_is_ended(log):
    """Nor does the bar of those that began, which say what it counted first; one that runs later is
    a file like any other. Read as of a moment before the end, or of a goal that had closed before,
    the first bar stands, in the record too."""
    versions = [_version(name) for name in ("10", "20", "30")]
    set_id = _enter(log, *versions)
    first = _run(log, set_id, versions[0])
    tries.fail(log, "w1", first, FileFault.REFUSED_ANSWER, actor=AGENT)
    second = _run(log, set_id, versions[1])
    shares = [_version("20"), _version("40")]
    other = _run(log, _enter(log, *shares), shares[1])
    assert tries.counted(log).files == 3
    sets.end_set(log, "w1", set_id, actor=AGENT)
    sets.end_set(log, "w1", set_id, actor=AGENT)

    assert sets.read_set(log, "w1", set_id).ended == {"ran": 2, "of": 3}
    assert [tries.counted(log, one).files for one in (first, second, other)] == [2, 2, 3]
    stood = sets.ran(log, sets.sets_of(log, "w1", None)[-1:])[set_id]
    assert [(one.files_then, one.files_first) for one in stood.values()] == [
        *[(2, 3)] * 2,
        (None, None),
    ]
    then = {one.trial_id: one.files_then for one in research(log, "w1", None).tries}
    assert (then[first], then[second], then[other]) == (2, 2, 3)
    assert tries.counted(log).files == 3
    sets.end_set(log, "w1", _enter(log, _version("50"), _version("60")), actor=AGENT)
    assert tries.counted(log, _alone(log, "30")).files == 4

    # a set that began before a bar told first days apart: "10" had started, from another day
    moved = _version("10")
    window = dict(moved.entry.window) | {"valid_from": "2016-01-04"}
    moved = replace(moved, entry=replace(moved.entry, window=window))
    ran = _version("70")
    older = _enter(log, moved, ran, _version("80"))
    trial = sets.read_set(log, "w1", older).versions[1].trial
    began = {"phase": "started", "span": secrets.token_hex(8), "workspace": "w1", "actor": AGENT}
    log.record("trial", ("trial", trial), {"set": older, "files": 6}, **began)
    tries.fail(log, "w1", trial, FileFault.REFUSED_ANSWER, actor=AGENT)
    sets.end_set(log, "w1", older, actor=AGENT)
    assert tries.counted(log, trial).files == 5, "one never began: a day more was no file then"

    for began in ((0, 2), (0,), (0, 1, 2)):  # the second never does, stopped after one, all do
        asked, before = goal(log, str(uuid7()), f"{began}"), tries.counted(log).files
        versions = [_version(f"{began}-{at}", goal=asked) for at in range(3)]
        set_id = _enter(log, *versions, goal=asked)
        for at in began:
            assert tries.counted(log, _run(log, set_id, versions[at])).files == before + 3
        ((moment,),) = log.read("SELECT max(recorded_us) FROM event")
        log.record("goal.closed", ("goal", asked), {"state": "done"}, workspace="w1")
        sets.end_set(log, "w1", set_id, actor=AGENT)
        ran = sets.ran(log, sets.sets_of(log, "w1", asked))[set_id].values()
        bars = {(one.files_then, one.files_first) for one in ran if one.began_us}
        assert bars == {(before + len(began), before + 3 if len(began) < 3 else None)}
        for how in ({"known_us": moment}, {"through_close": True}):
            then = [one.files_then for one in research(log, "w1", asked, **how).tries]
            assert [files for files in then if files] == [before + 3] * len(began)
        (work,) = entries(log, workspace="w1", work=asked).entries
        assert {one.held_to for one in work.tries if one.held_to} == {before + 3}


@pytest.mark.proves("data_layer.a_set_counts_whole_from_its_first_run")
def test_a_result_that_came_after_a_set_was_ended_is_the_later_sets(log):
    """The ended one stands as it stood, in its table and in the record; the set that judged them
    again has them, each by the bar of its own start."""
    named = [_version("10"), _version("20")]
    ended = _enter(log, *named)
    first = _run(log, ended, named[0])
    sets.end_set(log, "w1", ended, actor=AGENT)
    again = _enter(log, *named)
    second = _run(log, again, named[1])
    for trial in (first, second):
        tries.fail(log, "w1", trial, FileFault.REFUSED_ANSWER, actor=AGENT)

    ran = sets.ran(log, sets.sets_of(log, "w1", None))
    stands = {id_: [(one.state, one.files_then) for one in ran[id_].values()] for id_ in ran}
    assert stands == {
        ended: [("running", 1), ("registered", None)],
        again: [("failed", 1), ("failed", 2)],
    }
    assert sets.read_set(log, "w1", ended).ended == {"ran": 1, "of": 2}
    rows = {one.subject: one for one in entries(log, workspace="w1").entries}
    assert {name: [one.state for one in row.tries] for name, row in rows.items()} == {
        ended: ["cancelled"] * 2,
        again: ["failed"] * 2,
    }
    assert tried_for(log, "w1", first) == (again, "10")

    # Each set says of its own ending alone what its bar counted, and counts.
    before = tries.counted(log).files
    shared, *others = [_version(name) for name in ("a", "b", "c", "d", "e")]
    one = _enter(log, shared, others[0])
    _run(log, one, shared)
    earlier = _enter(log, shared, others[3])
    _run(log, earlier, others[3])
    sets.end_set(log, "w1", _enter(log, shared, others[3], others[2]), actor=AGENT)
    sets.end_set(log, "w1", one, actor=AGENT)
    two = _enter(log, shared, others[1], others[2])
    _run(log, two, others[1])
    sets.end_set(log, "w1", two, actor=AGENT)

    assert sets.read_set(log, "w1", one).sealed == {"first": before + 2, "files": before + 1}
    assert sets.read_set(log, "w1", two).sealed == {"first": before + 4, "files": before + 3}
    held = sets.sets_of(log, "w1", None)
    ran = sets.ran(log, held)
    assert [(it.files_then, it.files_first) for it in ran[two].values()] == [
        (before + 1, before + 2),
        (before + 3, before + 4),
        (None, None),
    ]
    assert next(iter(ran[held[1].set_id].values())).files_then == before + 2, (
        "it ended before the first"
    )
    assert held[1].sealed is None


@pytest.mark.proves("data_layer.a_set_is_one_entry_of_the_record")
def test_a_set_is_one_entry_with_its_tries_under_it(log):
    """In the order they were named, each result standing in it; one judged by itself before is a
    work of its own as well, and an ended set says so."""
    by_itself = _alone(log, "20")
    named = [_version("30"), _version("20"), _version("10")]
    set_id = _enter(log, *named)

    def held():
        return {one.source: one for one in entries(log, workspace="w1").entries}

    assert {name: one.subject for name, one in held().items()} == {
        "set": set_id,
        "file": by_itself,
    }
    one = held()["set"]
    assert (one.kind, one.title, one.asked) == ("backtest", "how many names", "Fewer is better.")
    assert [tried.label for tried in one.tries] == ["30", "20", "10"]
    assert (one.state, one.ended_us) == ("running", None)

    trial = _run(log, set_id, named[0])
    tries.fail(log, "w1", trial, FileFault.REFUSED_ANSWER, actor=AGENT)
    assert tried_for(log, "w1", trial) == (set_id, "30")
    assert tried_for(log, "w1", by_itself) == (by_itself, "20")
    assert held()["set"].state == "running"
    sets.end_set(log, "w1", set_id, actor=AGENT)
    assert held()["set"].state == "cancelled"
    assert held()["set"].ended_us is not None
    assert done(log, "w1") == ()
