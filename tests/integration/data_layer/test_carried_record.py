"""A workspace's record carried from one machine's log to another's."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import replace
from datetime import date
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pyarrow as pa
import pytest
from pyarrow import parquet

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import (
    array_uses,
    carried_record,
    directions,
    experiences,
    goal_record,
    history,
    history_entries,
    history_forward_record,
    history_work_facts,
    lessons,
    owner_limits,
    work_words,
)
from alphalattice.foundation.data_layer import history_file_sets as sets
from alphalattice.foundation.data_layer import history_file_tries as tries
from alphalattice.foundation.data_layer import log as host_log
from alphalattice.foundation.data_layer.goal_record import Entry, GoalRecord, session_key
from alphalattice.foundation.data_layer.history_file_research import research
from alphalattice.foundation.data_layer.history_file_results import file_result, record_result
from alphalattice.foundation.data_layer.log import HostLog, read_committed_log, uuid7, verify_whole
from alphalattice.foundation.data_layer.reading import condition_events
from alphalattice.kernel.clock import wall_time_ns
from tests._support.history_fixtures import FILE_ENTRY as ENTRY
from tests.integration.data_layer.test_history_file_results import AGENT, RESULT

pytestmark = pytest.mark.proves("data_layer.a_carried_record_says_what_it_said")
TEST_SOURCE = "src/alphalattice/foundation/data_layer/carried_record.py"
LISTS = f"{carried_record.FOLDER.as_posix()}/{carried_record.TABLE}"


TOLD_EVENTS = f"SELECT attrs FROM event WHERE type = '{tries.TRIES_TOLD}'"
DRAWN = "They go on for a month."
"""The words of the conclusion a goal came to."""
ONCE = carried_record.CARRIED.keys() - {"definition.registered", "recipe.defined"}
"""The kinds that stand on every log by their own id: a name and a recipe stand there once."""


@contextmanager
def host(root: Path, workspace: str = "w1") -> Iterator[HostLog]:
    """A Host's log on a data root, as a workspace opens it."""
    folder = root.parent / workspace
    folder.mkdir(exist_ok=True)
    with history.own_root(root):
        history.open_history(workspace, workspace, folder, root=root)
        try:
            opened = history.opened_log()
            assert opened is not None
            yield opened[0]
        finally:
            history.release_history()


def begun(log: HostLog, name: str, workspace: str = "w1", **said: Any) -> str:
    """A file of this name entered and started: its trial."""
    entry = replace(ENTRY, file=f"blake3:{name}", label=name, **said)
    trial = tries.enter(log, workspace, entry, actor=AGENT).trial_id
    under = {"judge": entry.judge, "costs": entry.costs}
    tries.start(log, workspace, trial, entry.file, **under, actor=AGENT)
    return trial


def left(folder: Path, months: list[tuple[str, pa.Table]]) -> Path:
    """The folder of a restored workspace with these months of its record."""
    (folder / LISTS).mkdir(parents=True)
    for month, rows in months:
        parquet.write_table(rows, folder / LISTS / f"{month}.parquet")
    return folder


def said(table: pa.Table) -> list[dict[str, Any]]:
    """The events of a month."""
    return [json.loads(one) for one in table["event"].to_pylist()]


def told(rows: list[dict[str, Any]]) -> pa.Table:
    """A month of these events."""
    return pa.Table.from_pylist([{"seq": row["seq"], "event": json.dumps(row)} for row in rows])


def events(root: Path) -> dict[str, dict[str, Any]]:
    """What a backup of `w1` would keep now, by event, but for its place in that log."""
    found = carried_record.read(root, "w1")
    assert found is not None
    rows = [row for _, table in found[1] for row in said(table)]
    assert (found[0]["format"], found[0]["events"]) == (carried_record.FORMAT, len(rows))
    for row in rows:
        row["attrs"] = {k: v for k, v in json.loads(row["attrs"]).items() if k != "definition_ids"}
        del row["seq"]
    return {row["event_id"]: row for row in rows}


@pytest.fixture
def kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[Path, list[tuple[str, pa.Table]], list[str]]:
    """A log on which `w1` asked a question, judged a file for it and has another still running:
    its data root, its months and the two tries. Its clock is a day ahead of the other logs'."""
    root = tmp_path / "first" / "data"
    root.parent.mkdir()
    with host(root, "w2") as log:
        for name in ("one", "two", "three", "four"):
            begun(log, name, "w2")
    with monkeypatch.context() as ahead, host(root) as log:
        ahead.setattr(host_log, "wall_time_ns", lambda: wall_time_ns() + 86_400 * 10**9)
        goal, attrs = uuid7(), {"title": "Do they go on?", "sentence": "Do winners go on?"}
        log.record("goal.set", ("goal", goal), attrs, workspace="w1")
        judged = begun(log, "judged", goal=goal)
        record_result(log, "w1", judged, RESULT, actor=AGENT)
        running = begun(log, "running", parent=judged, change="It holds fewer names.")
        log.flush()
        found = carried_record.read(root, "w1")
    assert found is not None
    return root, found[1], [judged, running]


def test_a_log_with_tries_of_its_own_gives_the_names_its_own_ids(tmp_path: Path, kept: Any) -> None:
    """There the method and the list have other ids, so a recipe has another key: the same file
    entered again is still the try that stands. The one brought is known as begun elsewhere, though
    this log's own have no later time."""
    origin, months, (judged, _) = kept
    new = tmp_path / "second" / "data"
    folder = left(new.parent / "w1", months)
    key = "SELECT recipe_key FROM trial WHERE trial_id = ?"
    with host(new, "w2") as log:
        own = begun(log, "judged", "w2")
        log.flush()
    # Another workspace there was told of forty tries of the same bytes since. The backup of this
    # one alone says so, beside nothing of who was told, and the mark stands here as it did.
    with host(origin, "w2") as log:
        claim = tries.Claim("a post", tried=40)
        later = replace(ENTRY, file="blake3:judged", claim=claim)
        tries.enter(log, "w2", later, actor=AGENT)
        log.flush()
        found = carried_record.read(origin, "w1")
        assert found is not None
    then, now = (
        {row["event_id"]: row for _, t in one for row in said(t) if "definition" not in row["type"]}
        for one in (months, found[1])
    )
    assert [row.pop("tries_told") for row in now.values() if "tries_told" in row] == [40]
    assert now == then, "the number is all that another workspace adds"
    alone = tmp_path / "third" / "data"
    kept_alone = left(alone.parent / "w1", found[1])
    with host(alone) as log:
        for _ in range(2):  # a second open of the same backup adds nothing
            carried_record.admit(kept_alone)
            brought = file_result(log, judged)
            assert brought is not None and brought.told == 40
            left(kept_alone, found[1])
        assert [json.loads(one[0]) for one in log.read(TOLD_EVENTS)] == [
            {"tried": 40, "source": "backup"}
        ]

    with host(new) as log:
        carried_record.admit(folder)
        same = tries.enter(log, "w1", replace(ENTRY, file="blake3:judged"), actor=AGENT)
        recipes = [log.read(key, (one,))[0][0] for one in (judged, own)]
        elsewhere = [carried_record.begun_elsewhere(log, one) for one in (judged, own)]
        result = file_result(log, judged)
        assert result is not None and result.files_then == 5
        assert tries.counted(log, own).files == 1 and tries.counted(log).files == 2
        # The verdict brought stands for the days it was judged on, and for no other first day.
        begun_later = {**ENTRY.window, "valid_from": "2018-01-02"}
        other = begun(log, "judged", window=begun_later)
        assert other != judged and tries.counted(log).files == 3
        assert file_result(log, judged) is not None

    origin_start, restored_start = (
        next(
            row
            for row in events(root).values()
            if row["subject_id"] == judged and row["phase"] == "started"
        )
        for root in (origin, new)
    )
    assert origin_start == restored_start and restored_start["files_at_start"] == 5
    was = next(row for _, t in months for row in said(t) if row["type"] == "recipe.defined")
    assert same.trial_id == judged
    assert elsewhere == [True, False]
    assert recipes[0] == recipes[1] != json.loads(was["attrs"])["recipe_key"]


@pytest.mark.parametrize("ended", [None, "before", "after"], ids=str)
def test_a_set_brought_back_keeps_the_bar_it_was_given(tmp_path: Path, ended: str | None) -> None:
    """Its table and its result are read by the whole set there as here, whatever the other log
    has tried, and the version that runs after it was brought back is held to the same. Ended with
    one that never began, before it was carried or after, its bar counts that one no more."""
    old, new, set_id = tmp_path / "old" / "data", tmp_path / "new" / "data", uuid7()
    old.parent.mkdir()
    named = [replace(ENTRY, file=f"blake3:{name}", label=name) for name in ("ten", "twenty")]

    def run(log: HostLog, at: int) -> str:
        held = sets.read_set(log, "w1", set_id)
        assert held is not None
        entry, trial = named[at], held.tries[at]
        bound = {"judge": entry.judge, "costs": entry.costs, "of_set": set_id, "actor": AGENT}
        tries.start(log, "w1", trial, entry.file, **bound)
        record_result(log, "w1", trial, RESULT, actor=AGENT)
        return trial

    with host(old) as log:
        begun(log, "before")
        versions = [sets.Version(one.label, one.file, {}, one) for one in named]
        asked = {"goal": None, "label": "how many", "idea": "Fewer lead.", "chance": 0.3}
        sets.enter_set(log, "w1", set_id, versions, **asked, valid_to="2025-12-19", actor=AGENT)
        first = run(log, 0)
        ((moment,),) = log.read("SELECT max(recorded_us) FROM event")
        if ended == "before":
            sets.end_set(log, "w1", set_id, actor=AGENT)
        log.flush()
        found = carried_record.read(old, "w1")
    assert found is not None
    folder = left(new.parent / "w1", found[1])
    with host(new, "w2") as log:
        for name in ("one", "two", "three", "four"):
            begun(log, name, "w2")

    with host(new) as log:
        carried_record.admit(folder)
        if ended is not None:
            sets.end_set(log, "w1", set_id, actor=AGENT)
            came = file_result(log, first)
            (stood, _) = sets.ran(log, sets.sets_of(log, "w1", None))[set_id].values()
            assert came is not None and (came.files_then, came.files_from_backup) == (2, 2)
            assert (stood.files_then, stood.files_now, stood.files_first) == (2, 2, 3)
            then = research(log, "w1", None, known_us=moment).tries
            assert [one.files_then for one in then if one.trial_id == first] == [3]
            return
        second, one = run(log, 1), sets.read_set(log, "w1", set_id)
        results = [file_result(log, trial) for trial in (first, second)]
        assert one is not None
        ran = sets.ran(log, [one])[set_id]
    assert [(r.files_then, r.files_from_backup) for r in results if r] == [(3, 3), (3, None)]
    assert [(ran[t].files_then, ran[t].files_now) for t in (first, second)] == [(3, 3), (3, 7)]


@pytest.mark.parametrize("at", ["restore", "open"])
@pytest.mark.parametrize("another", ["content", "kind"])
def test_what_does_not_fit_is_refused_before_anything_is_written(
    tmp_path: Path, kept: Any, at: str, another: str
) -> None:
    """The last of a backup's events: this log holds it otherwise, or a later release wrote a kind
    this product does not know."""
    old, months, _ = kept
    changed = []
    for month, table in months:
        rows = said(table)
        moved = {"occurred_us": rows[-1]["occurred_us"] + 1}
        rows[-1] |= moved if another == "content" else {"type": "lesson.of.later"}
        changed.append((month, told(rows)))
    folder = left(tmp_path / "again", changed)

    with host(old) as log:
        count = "SELECT count(*) FROM event"
        before = log.read(count)[0][0]
        ask = {
            "open": partial(carried_record.admit, folder),
            "restore": partial(carried_record.refuse_unfit, folder / carried_record.FOLDER, old),
        }[at]
        with pytest.raises(DataError) as refused:
            ask()
        assert log.read(count)[0][0] == before

    code = {"content": "conflict", "kind": "newer"}[another]
    assert refused.value.failure.code == f"data_layer.backup_record_{code}"
    assert (folder / LISTS).is_dir()


def researched(log: HostLog) -> dict[str, str]:
    """What a person and two apps leave in `w1` over a day beside a judged file: each thing's id."""
    codex = ("agent", "codex")
    say = partial(log.record, workspace="w1", actor=AGENT)
    goal, later = str(uuid7()), str(uuid7())
    say("goal.set", ("goal", goal), {"title": "Do they go on?", "host": "codex"}, actor=codex)
    trial = begun(log, "judged", goal=goal)
    record_result(log, "w1", trial, RESULT, actor=AGENT)
    ((idea,),) = log.read("SELECT hypothesis_id FROM trial WHERE trial_id = ?", (trial,))
    moved = {"standing": "supported", "trial_id": trial}
    say("hypothesis.standing_changed", ("hypothesis", idea), moved, text="It held.")
    say("trial.kept", ("trial", trial))
    ((window,),) = log.read("SELECT selection_id FROM trial WHERE trial_id = ?", (trial,))
    condition = "artifact", str(uuid7())
    figures = condition_events(window, "the list", 1, {"market_vol_63d": 0.2}, 1, 2)
    for kind, attrs in zip(("artifact.produced", "result.recorded"), figures, strict=True):
        say(kind, condition, attrs)
    say("conclusion.drawn", ("goal", goal), text=DRAWN)
    person = ("person", "HUMAN")
    say("feedback.given", ("goal", goal), {"adopted": True}, text="Good.", actor=person)
    chosen = {"kind": "span", "chosen": "a month", "alternatives": ["a week"]}
    say("decision.made", ("decision", str(uuid7())), chosen, text="It costs less.")
    history.fact("person.question", {"code": "span", "state": "ANSWERED"}, workspace="w1")
    note = {"lesson": "Winners go on.", "about": [{"kind": "factor", "name": "momentum"}]}
    history.record_review(
        "goal",
        goal,
        "success",
        experiences.note_text("They go on.", "Judged.", "They do.", [note]),
        "codex",
        named=experiences.about([note]),
    )
    say("goal.set", ("goal", later), {"title": "And small ones?"})
    revised(later)
    ended = {"state": "done", "outcome": "NOT_ACHIEVED", "tell": "en"}
    say("goal.closed", ("goal", later), ended)
    history_work_facts.sent_on(log, "w1", later, "ARRIVED")
    given: dict[str, Any] = {"revision": "r", "workspace": "w1", "actor": person}
    word = work_words.judge(log, later, "adopted", None, saw=None, **given)
    work_words.tell(log, [word], workspace="w1", host="codex", session="s-1")
    work_words.judge(log, later, "dropped", "Too dear.", saw=word.id, **given)
    taught = str(log.read("SELECT event_id FROM event WHERE type = 'lesson.recorded'")[0][0])
    history.record_finding(taught, "holds", ("goal", later), "The same.", "codex")
    kept = directions.keep(log, "Costs first.", workspace="w1", goal=goal, actor=person)
    directions.answer(log, kept.id, True, "Done.", workspace="w1", goal=goal, actor=AGENT)
    unset, yes = owner_limits.OwnerLimits(), ("person", "workbench")
    owner_limits.change(log, "w1", {"deepest_fall": 0.2}, agreed=unset, by=yes, shown="Set it?")
    fell = {"through": date(2026, 9, 8), "fall": 0.21, "since": date(2026, 8, 3)}
    owner_limits.open_again(log, "w1", "pair", **fell, who="workbench", shown="Buy again?")
    book = {"publication": "book", "proposal": "proposal", "chain": "chain"}
    history_forward_record.record_book(
        log,
        "w1",
        **book,
        formation_session=date(2026, 9, 1),
        entry_open_us=1,
        holding_end_open_us=2,
    )
    history_forward_record.record_review(log, "w1", publication="book", review="review")
    history_forward_record.record_outcome(
        log,
        "w1",
        proposal="proposal",
        entry_session=date(2026, 9, 2),
        holding_end_session=date(2026, 9, 3),
        gross_return=0.01,
        net_returns={0: 0.01, 5: 0.009},
    )
    verdict = {"word": "kept", "slots": {}, "tone": "good"}
    history_work_facts.conclude(log, "w1", "a-day", review="review", verdict=verdict)
    history_work_facts.open_work(log, "w1", goal)
    under_way = begun(log, "running", parent=trial, change="It holds fewer names.")
    log.flush()
    return {"goal": goal, "trial": trial, "lesson": taught, "running": under_way}


def revised(goal: str) -> None:
    """The goal's own record: two revisions, the session that took it, what was filed and done under
    it, its committee, and an update no goal owns."""
    revision = {"state": "OPEN", "kind": "RESEARCH", "title": "And small ones?"}
    asked = json.dumps({"declaration": {"objective": "Do small ones go on?"}})
    with GoalRecord("w1").writing() as kept:
        for number, parent in ((1, {}), (2, {"parent_hash": "hash 1"})):
            said = {"goal_hash": f"hash {number}", "revision": number, **revision, **parent}
            kept.revise(goal, asked, said, ("agent", "codex"))
        kept.tell(goal_record.BOUND, session_key("codex", "s-1"), {"goal": goal})
        kept.tell(goal_record.FILED, "a receipt", {"goal_id": goal})
        kept.tell(goal_record.PLACED, "an update", {"goal_id": goal})
        for ledger in (goal, "another update"):
            kept.enter(ledger, Entry('{"operation": "RUN"}'), durable=False)


def read_again(log: HostLog, ids: dict[str, str]) -> list[Any]:
    """What the owners answer of it: the experience, the lesson as it stands, the direction, the
    owner's limits, the person's word that stands, what the goal was told and its tries; and the
    finished works still to be sent on, which are none."""
    verdict = file_result(log, ids["trial"])
    assert verdict is not None
    goals = GoalRecord("w1")
    return [
        [goals.head(goal) for goal in goals.goals()],
        [goals.entries(ledger) for ledger in (*goals.goals(), *goals.updates())],
        (goals.bound("codex", "s-1"), goals.receipt("a receipt"), goals.committee("an update")),
        experiences.recorded(log, workspace="w1"),
        lessons.earlier(log, [ids["lesson"]]),
        directions.standing(log, "w1"),
        directions.answers(log, ids["goal"]),
        owner_limits.standing(log, "w1"),
        owner_limits.opened_again(log, "w1", "pair"),
        work_words.standing(log, "w1"),
        history_work_facts.work_facts(log, "w1", ids["goal"], steps="none", tries=[ids["trial"]]),
        verdict._replace(files_from_backup=None),
        (history.read_forward_record() or {}) | {"known_seq": "a place in one log alone"},
        history_work_facts.unsent(log, "w1") or "none to send",
        log.read("SELECT standing, standing_seq > stated_seq FROM hypothesis"),
        log.read(
            "SELECT value FROM measure JOIN artifact USING (artifact_id) WHERE trial_id IS NULL"
        ),
        [
            (one.subject, one.title, one.state, one.opened_us, one.moved_us, one.ended_us)
            for one in history_entries.entries(log, workspace="w1").entries
        ],
    ]


def steps_of_a_backups_questions(root: Path) -> list[int]:
    """What the log's reader does for them, before and after 2,000 events of other work of `w1`."""
    steps, told = [0], {"workspace": "w1", "kinds": json.dumps(sorted(carried_record.CARRIED))}
    same = "type, type_version, occurred_us, recorded_us, actor_kind, actor_id, node, workspace_id,"
    same += " subject_kind, trace_id, legacy"
    with closing(sqlite3.connect(":memory:")) as con, read_committed_log(root) as reader:
        reader.backup(con)
        con.set_progress_handler(lambda: steps.append(steps.pop() + 1), 10)
        for events_added in (0, 2000):
            con.execute(
                f"WITH n AS (SELECT 'other-' || value AS id FROM json_each(?)) INSERT INTO event"
                f" (event_id, subject_id, {same}) SELECT id, id, {same} FROM n, event WHERE seq ="
                " (SELECT max(seq) FROM event WHERE type = 'artifact.produced')",
                (json.dumps([*range(events_added)]),),
            )
            assert con.execute("SELECT changes()").fetchone() == (events_added,)
            steps.append(0)
            array_uses.bodies_let_go(lambda *asked: con.execute(*asked).fetchall(), "w1")
            con.execute(carried_record._CHOSEN, told).fetchall()
            steps.append(0)
    return [steps[1], steps[3]]


def test_the_whole_record_of_a_workspace_comes_back_and_no_others(tmp_path: Path) -> None:
    """Each event is the one it was and every owner answers the same; the experience's body is made
    again to the same bytes; a neighbour's record is not in it. A second open adds nothing, and the
    try that was under way goes on by the entry it had."""
    old, new = tmp_path / "first" / "data", tmp_path / "second" / "data"
    old.parent.mkdir()
    with host(old) as log:
        ids = researched(log)
        history.keep_array({"value": np.array([1.0])}, use="score")
        log.flush()
        was = read_again(log, ids)
    with host(old, "w2") as log:  # the store counts files across workspaces, from its first on
        begun(log, "a neighbour's", "w2")
        log.flush()
        found = carried_record.read(old, "w1")
    assert found is not None
    record, months = found
    folder = left(new.parent / "w1", months)

    with host(new) as log:
        carried_record.admit(folder)
        history.render_experiences()
        now = read_again(log, ids)
        left(folder, months)
        assert carried_record.admit(folder) == 0
        ((body,),) = log.read("SELECT body FROM experience_version")
        started = "SELECT seq FROM event WHERE subject_id = ? AND phase = 'started'"
        ended = log.read("SELECT cause_seq FROM event WHERE phase = 'completed' AND type = 'trial'")
        assert [tuple(row) for row in ended] == [tuple(log.read(started, (ids["trial"],))[0])]
        with log.reading() as con:
            assert verify_whole(con)
        assert begun(log, "running") == ids["running"]
        assert carried_record.begun_elsewhere(log, ids["trial"])
        assert not carried_record.begun_elsewhere(log, begun(log, "its own"))
        log.flush()

    assert now == was
    a_day, days_later = steps_of_a_backups_questions(old)
    assert days_later <= a_day * 1.05, f"{a_day} steps, {days_later} after other work"
    assert carried_record.read(tmp_path / "a computer with no log", "w1") is None
    assert not (folder / carried_record.FOLDER).exists()
    assert (new / "blobs" / body.partition(":")[2]).is_file()
    held, again = events(old), events(new)
    kinds = {row["type"] for row in held.values()}
    assert kinds >= {name for name in carried_record.COUNTED if name != "tag.added"}
    assert {row["workspace_id"] for row in held.values()} <= {"w1", None}
    placed = [key for key, row in held.items() if row["type"] in carried_record._PLACED]
    assert {k for k in held if k in again and again[k] != held[k]} <= set(placed)
    lacking = {held[key]["type"] for key in held.keys() - again.keys()}
    assert lacking <= {"definition.registered"}  # one this log's own open had registered
    assert record["holds"] == {
        "questions": 2,
        "ideas": 2,
        "tries": 2,
        "forecasts": 2,
        "marks": 2,
        "conclusions": 1,
        "reviews": 1,
        "lessons": 1,
        "experiences": 1,
        "concluded_days": 1,
        "directions": 1,
        "answers": 1,
        "comments": 1,
        "decisions": 1,
        "forward_days": 1,
    }


def test_a_log_with_the_first_day_takes_what_came_after_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A backup read while an update writes has what stood when its read began, and the next adds
    only the rest: a text let go goes where it stood, and one let go of an event no backup carries
    is told to no other log, where its place is another's."""
    old, new = tmp_path / "first" / "data", tmp_path / "second" / "data"
    old.parent.mkdir()
    new.parent.mkdir()
    with host(old) as log:
        ids = researched(log)

        @contextmanager
        def meanwhile(root: Path) -> Iterator[Any]:
            """The log as one read finds it, with a try entered once its first row is given."""
            with read_committed_log(root) as con:
                yield SimpleNamespace(execute=lambda *asked: Rows(con.execute(*asked)))

        def wrote() -> None:
            begun(log, "meanwhile", goal=ids["goal"])
            log.flush()

        class Rows:
            """One statement's rows."""

            def __init__(self, found: Any) -> None:
                self.found, self.description = found, found.description

            def __iter__(self) -> Iterator[Any]:
                yield next(self.found)
                with ThreadPoolExecutor(1) as update:
                    update.submit(wrote).result(timeout=20)
                yield from self.found

        with monkeypatch.context() as updating:
            updating.setattr(carried_record, "read_committed_log", meanwhile)
            first = carried_record.read(old, "w1")
        told_of = {"event_kind": "note", "goal_id": ids["goal"]}
        log.record(
            "agent.activity",
            ("goal", ids["goal"]),
            told_of,
            text="Read it.",
            workspace="w1",
            actor=AGENT,
        )
        let_go = "SELECT seq FROM event WHERE type IN ('conclusion.drawn', 'agent.activity')"
        for (note,) in log.read(let_go):
            log.record("record.forgotten", ("goal", ids["goal"]), {"seq": note}, workspace="w1")
        log.flush()
        second = carried_record.read(old, "w1")
    assert first is not None and second is not None
    assert (first[0]["holds"]["tries"], second[0]["holds"]["tries"]) == (2, 3)
    texts = "SELECT x.text FROM event e LEFT JOIN event_text x USING (seq) WHERE e.type = ?"

    with host(new) as log:
        came = carried_record.admit(left(new.parent / "w1", first[1]))
        had = log.read(texts, ("conclusion.drawn",))[0][0]
        rest = carried_record.admit(left(new.parent / "w1", second[1]))
        has = log.read(texts, ("conclusion.drawn",))[0][0]

    assert (had, has) == (DRAWN, None)
    assert DRAWN not in str([table.to_pylist() for _, table in second[1]])
    assert came and rest and came + rest <= second[0]["events"]
    ((place,),) = [
        (row["place"],)
        for _, table in second[1]
        for row in said(table)
        if row["type"] == "record.forgotten"
    ]
    assert events(new)[place]["type"] == "conclusion.drawn"
    assert {key for key, row in events(old).items() if row["type"] in ONCE} == {
        key for key, row in events(new).items() if row["type"] in ONCE
    }
