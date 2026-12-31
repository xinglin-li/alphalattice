"""An earlier release's goals, asked for by every reader once they are events of the log.

integration: the folder's files, the log and the private store are read back, which no unit test
may open.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from datetime import timedelta
from functools import partial
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest

from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceManifest,
    publish_research_workspace_manifest,
)
from alphalattice.control.product_host.publication.goals import REVISIONS_READ, GoalStore
from alphalattice.control.product_host.upgrades import goals_move, store_move
from alphalattice.foundation.data_layer import history, private_store
from alphalattice.foundation.data_layer.chain import id_of_row
from alphalattice.foundation.data_layer.goal_record import ENTERED
from alphalattice.foundation.data_layer.history_runtime import held, workspace_on_log
from alphalattice.foundation.data_layer.log import HostLog, replay
from alphalattice.foundation.data_layer.project import differences
from alphalattice.foundation.data_layer.root import data_root
from alphalattice.foundation.data_layer.upgrade import UpgradeEnded
from alphalattice.interface.local_application.goals import (
    Goal,
    GoalCompletion,
    GoalDeclaration,
    GoalSession,
    GoalSubmission,
    declaration_hash,
)
from alphalattice.kernel.door import DECISIONS_DATABASE, Decisions
from tests._support.identity_fixtures import fixture_digest
from tests._support.old_goal_folder import OldGoals, moving, on_the_log
from tests.integration.product_host.upgrades.test_store_move import Cut
from tests.integration.product_host.upgrades.test_store_move import backed_up as backed_up
from tests.portfolio_strategy_lab.goal_support import DECLARATION, NOW, _submission

TEST_SOURCE = "src/alphalattice/control/product_host/upgrades/goals_move.py"
pytestmark = pytest.mark.proves("product_host.an_earlier_releases_goals_are_read_as_before")
KEY = "sk-" + "a" * 24
OPEN, ENDED, UPDATE, DIRECTION = (str(UUID(int=n)) for n in (1, 2, 3, 5))
OPENER = {"session_id": "s1", "vendor": "codex"}


def sealed(goal_id: object, prior: Goal | None = None, **said: Any) -> Goal:
    """A goal's first revision, or its next one."""
    if prior is not None:
        held = {name: getattr(prior, name) for name in Goal.model_fields if name != "goal_hash"}
        held |= {"revision": prior.revision + 1, "parent_hash": prior.goal_hash}
        return Goal.seal(**held | {"recorded_at": prior.recorded_at + timedelta(hours=1)} | said)
    first = {"goal_id": UUID(str(goal_id)), "workspace_id": "w", "revision": 1}
    first |= {"recorded_at": NOW, "intent_registered_at": NOW, "submitted_by": "HUMAN"}
    first |= {"change_reason": "Opened.", "declaration": GoalDeclaration(**DECLARATION)}
    return Goal.seal(**first | said)


def ended(goal: Goal) -> Goal:
    """The goal's last revision, with what it came to."""
    came = GoalSubmission.model_validate(_submission(follow_ups=["Vary the list."]))
    checked = GoalCompletion(checked_at=NOW + timedelta(hours=2), sessions=(), request_count=1)
    return sealed(None, goal, state="COMPLETE", submission=came, completion=checked)


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    """The workspace `w`, which stands on the log."""
    folder = tmp_path / "w"
    folder.mkdir()
    workspace_on_log(folder, "w", "w")
    return folder


@pytest.fixture
def old(workspace: Path) -> OldGoals:
    """An open goal that was reworded, one that ended, an update no goal owns, a committee and a
    review's thread, receipts filed under a goal and under none, and a used yes."""
    goals = OldGoals(workspace / "artifacts")
    first = goals.revise(sealed(OPEN))
    goals.revise(sealed(None, first, change_reason="Said again."))
    goals.declare(declaration_hash(first.declaration, OPENER), OPEN)
    goals.revise(ended(goals.revise(sealed(ENDED))))
    by = {"agent_vendor": "codex", "agent_session": "s1", "recorded_at": NOW.isoformat()}
    opened = {"committee_open": {"update_task_id": UPDATE, "at": NOW.isoformat()}}
    said = {"committee_message": {"update_task_id": UPDATE, "id": 1, "text": "复核"}}
    goals.enter(OPEN, {"operation": "RUN", "task_id": UPDATE, **by}, opened, said)
    goals.enter(UPDATE, {"operation": "DATA_ISSUE_CONFIRM", "decided_by": "RULE"})
    goals.bind("codex", "s1", OPEN)
    goals.bind("claude-code", "s2", ENDED)
    goals.file(fixture_digest("one"), {"goal_id": OPEN})
    goals.file(fixture_digest("none"), {"goal_id": None})
    goals.place(UPDATE, {"goal_id": OPEN, "seed": "5" * 64})
    goals.place(str(UUID(int=4)), {"goal_id": ENDED, "seed": "6" * 64, "route": "its key"})
    goals.relay(fixture_digest("yes"), {"words": "yes", "nonce": "n", "key": fixture_digest("yes")})
    return goals


def told(store: GoalStore) -> dict[str, Any]:
    """What the reads that find a goal in the folder and on the log alike answer."""
    heads = [store.head(goal_id) for goal_id in store.goal_ids()]
    return {
        "goals": heads,
        "revisions": [store.load(one.parent_hash) for one in heads if one and one.parent_hash],
        "listing": store.listing(limit=25, cursor=None),
        "entries": [store.attributed(UUID(one)) for one in (OPEN, ENDED, UPDATE)],
    }


def events(log: HostLog) -> list[tuple[Any, ...]]:
    return [tuple(row) for row in log.read("SELECT type, subject_id FROM event ORDER BY seq")]


def test_every_read_answers_as_the_folder_did_and_a_second_taking_adds_nothing(
    workspace: Path, old: OldGoals, tmp_path: Path
) -> None:
    """The goals and their bytes, the record in its order, who holds what and what was filed; the
    end of an ended goal is told at the hour it ended, and the log makes the same again."""
    before = told(GoalStore(workspace / "artifacts", "w"))
    said = {one.name: one.text for one in old.folder.files("revisions")}
    move = moving(workspace)
    goals_move.moved_family().take(move)
    so_far = events(held())
    goals_move.moved_family().take(move)
    assert events(held()) == so_far

    store = on_the_log(workspace)

    assert told(store) == before
    assert len(before["entries"][0]) == 3 and len(before["listing"]["goals"]) == 2
    for name, text in said.items():
        revision = store.record.revision(name)
        assert revision is not None and revision.text == text
    assert store.declared(declaration_hash(GoalDeclaration(**DECLARATION), OPENER)) == UUID(OPEN)
    named = [store.named(GoalSession(**one)) for one in (OPENER, {**OPENER, "session_id": "s0"})]
    assert [one and str(one.goal_id) for one in named] == [OPEN, None]
    asked = (fixture_digest("one"), fixture_digest("none"))
    assert [store.event_goal(key, uuid4) for key in asked] == [UUID(OPEN), None]
    assert store.committee(UPDATE) == {"goal_id": OPEN, "seed": "5" * 64}
    assert store.updates_ruled() == (UUID(UPDATE),)
    used = store.relay_nonce("n")
    assert used is not None and used["words"] == "yes"
    log = held()
    ((state, at),) = log.read(
        "SELECT json_extract(attrs, '$.state'), occurred_us FROM event WHERE type = 'goal.closed'"
    )
    assert (state, at) == ("done", round((NOW + timedelta(hours=2)).timestamp() * 1e6))
    with log.reading() as con, closing(replay(con, tmp_path / "again.sqlite")) as again:
        assert differences(con, again) == []


def dumped(path: Path) -> str:
    """All one database holds, as statements."""
    with closing(sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)) as con:
        return "\n".join(con.iterdump())


def test_what_holds_a_key_is_read_as_before_and_stands_in_no_log(
    workspace: Path, old: OldGoals
) -> None:
    """A goal's words, an entry and a committee's seed: the private store alone has them, and a
    store restored without it names what is gone."""
    declared = GoalDeclaration(**{**DECLARATION, "title": f"Use {KEY}"})
    keyed = old.revise(sealed(UUID(int=9), declaration=declared))
    old.enter(keyed.goal_id, {"operation": "RUN"}, {"operation": "RUN", "said": KEY})

    store = on_the_log(workspace)

    assert store.load(keyed.goal_hash) == keyed
    assert store.attributed(keyed.goal_id)[1] == {"operation": "RUN", "said": KEY}
    machine = data_root() / "machine"
    log = dumped(machine / "log.sqlite")
    assert KEY not in log and "5" * 64 not in log and "Goal details withheld" in log
    assert KEY in dumped(machine / "private.sqlite")
    private_store.forget(data_root(), "w")
    REVISIONS_READ.clear()
    with pytest.raises(ValueError, match=r"^goal\.private_text_absent$"):
        store.load(keyed.goal_hash)
    assert store.attributed(keyed.goal_id) == ({"operation": "RUN"}, {"withheld": True})
    assert store.committee(UPDATE) == {"goal_id": OPEN}, "a committee stands without its seed"


PREPARED = (
    "CREATE TABLE goal_end_pending (workspace_id, goal_id, revision, host, model)",
    "CREATE TABLE goal_direction_pending"
    " (workspace_id, goal_id, revision, position, direction_id, followed, why)",
)
"""What an earlier release's log keeps beside its events until an end is told."""


def test_an_end_prepared_and_never_told_says_who_ended_it_and_of_which_direction(
    workspace: Path, old: OldGoals
) -> None:
    """A Host that stopped between the two left them; one of another revision is of no end."""
    head = old.folder.head(ENDED)
    assert head is not None
    last = head.goal_hash
    with held().unit() as con:
        for table in PREPARED:
            con.execute(table)
        for goal, model in ((ENDED, "opus"), (OPEN, "none")):
            row = ("w", goal, last, "claude-code", model)
            con.execute("INSERT INTO goal_end_pending VALUES (?, ?, ?, ?, ?)", row)
        why = ("w", ENDED, last, 0, DIRECTION, 0, "No time.")
        con.execute("INSERT INTO goal_direction_pending VALUES (?, ?, ?, ?, ?, ?, ?)", why)

    on_the_log(workspace)

    said = held().read(
        "SELECT e.type, e.subject_id, json_extract(e.attrs, '$.host'),"
        " json_extract(e.attrs, '$.model'), json_extract(e.attrs, '$.goal'),"
        " iif(e.type = 'goal.closed', NULL, t.text) FROM event e LEFT JOIN event_text t USING (seq)"
        " WHERE e.type IN ('goal.closed', 'direction.answered') ORDER BY e.seq"
    )
    assert [tuple(row) for row in said] == [
        ("goal.closed", ENDED, "claude-code", "opus", None, None),
        ("direction.answered", DIRECTION, None, None, ENDED, "No time."),
    ]


def test_a_move_that_is_only_tried_leaves_no_private_text(workspace: Path, old: OldGoals) -> None:
    """The rehearsal writes in a block that is taken back, which the private store has none of."""
    goals_move.moved_family().take(moving(workspace, tried=True))
    assert private_store.kept(data_root(), "w", private_store.SEED, UPDATE) is None


@pytest.mark.parametrize("apart", ["revision", "entry", "receipt"])
def test_a_folder_that_parts_from_the_log_is_refused_whole(
    workspace: Path, old: OldGoals, apart: str
) -> None:
    """An older backup restored beside a newer data root: what the log has of a goal is where the
    folder began; another thing in its place is named, and nothing is told."""
    goals_move.moved_family().take(moving(workspace))
    if apart == "revision":
        old.revise(sealed(OPEN, change_reason="Another opening."))
    elif apart == "entry":
        old.enter(OPEN, {"operation": "STOP"})
    else:
        old.file(fixture_digest("one"), {"goal_id": ENDED})
    before = events(held())
    with pytest.raises(ValueError, match="parts from the workspace's folder"):
        goals_move.moved_family().take(moving(workspace))
    assert events(held()) == before


def test_a_log_that_knows_a_goal_takes_only_what_came_after(workspace: Path, old: OldGoals) -> None:
    """The folder went on where the log stopped: a later revision and entry are added alone, and
    the session's newer binding stands."""
    move = moving(workspace)
    goals_move.moved_family().take(move)
    head = GoalStore(workspace / "artifacts", "w").head(UUID(OPEN))
    assert head is not None
    later = old.revise(sealed(None, head, change_reason="Later."))
    old.enter(OPEN, *old.folder.entries(OPEN), {"operation": "RUN", "task_id": None})
    so_far = len(events(held()))

    store = on_the_log(workspace)

    assert len(events(held())) == so_far + 2
    assert store.head(UUID(OPEN)) == later and len(store.attributed(UUID(OPEN))) == 4


@pytest.mark.parametrize(
    ("by", "named"),
    [
        pytest.param(OPENER, "bound", id="the-session-bound-to-it"),
        pytest.param(OPENER, "entry", id="the-session-its-record-names"),
        pytest.param("HUMAN", None, id="its-submitter"),
        pytest.param(OPENER, None, id="nobody-known"),
    ],
)
def test_a_goal_opened_before_the_index_is_found_by_the_opener_that_made_its_id(
    workspace: Path, by: Any, named: str | None
) -> None:
    """Such an id is the digest of the declaration and its opener, so a candidate whose digest it is
    opened it; one that no candidate made is found by its id alone."""
    old, declaration = OldGoals(workspace / "artifacts"), GoalDeclaration(**DECLARATION)
    goal = old.revise(sealed(goals_move._opened_id(declaration, by)))
    if named == "bound":
        old.bind("codex", "s1", goal.goal_id)
    if named == "entry":
        old.enter(goal.goal_id, {"agent_vendor": "codex", "agent_session": "s1"})

    store = on_the_log(workspace)

    known = named is not None or by == "HUMAN"
    assert store.declared(declaration_hash(declaration, by)) == (goal.goal_id if known else None)
    assert store.head(goal.goal_id) == goal


@pytest.fixture
def served(workspace: Path) -> Iterator[Path]:
    """The workspace with its manifest, its history open as a Host opens it first."""
    publish_research_workspace_manifest(workspace, ResearchWorkspaceManifest.research_only("w"))
    history.open_history("w", "old", workspace)
    yield workspace
    history.close_history()


def the_road(workspace: Path) -> store_move.StoreMove | None:
    """What a Host start of the workspace owes."""
    owed = store_move.owed(data_root(), held(), workspace)
    assert owed is None or isinstance(owed, store_move.StoreMove)
    return owed


@pytest.mark.usefixtures("backed_up")
def test_the_road_moves_the_goals_of_a_workspace_that_never_took_up_data(
    served: Path, old: OldGoals
) -> None:
    """It has no store of lists: its folder alone is owed, and stays as it was, read by nobody."""
    first = old.folder.head(OPEN)
    move = the_road(served)
    assert move is not None and move.plan is not None
    assert (move.plan.families, move.plan.refusal) == (("goals",), None)

    move.admit(move.plan.plan_hash)
    move.run()

    assert (served / goals_move.HOME).is_dir()
    store = GoalStore(served / "artifacts", "w")
    now = store.head(UUID(OPEN))
    assert first is not None and now is not None and now.goal_hash == first.goal_hash
    opened = store.publish(sealed(UUID(int=9)), None)  # a goal of this release's own
    assert store.head(opened.goal_id) == store.load(opened.goal_hash) == opened
    closed = store.publish(ended(opened), opened.goal_hash)
    again = store.publish(sealed(None, now, change_reason="Said after."), now.goal_hash)
    for one in (store, GoalStore(served / "artifacts", "w")):  # and as the next Host start reads
        assert (one.head(opened.goal_id), one.head(UUID(OPEN))) == (closed, again)
        assert {opened.goal_id, UUID(OPEN), UUID(ENDED)} == set(one.goal_ids())
    assert the_road(served) is None


def test_a_file_of_the_goals_that_does_not_read_is_named_before_anything_moves(
    served: Path, old: OldGoals
) -> None:
    """However deep it lies in the folder."""
    broken = served / goals_move.HOME / "attribution" / OPEN / "00000009.json"
    broken.write_text("{", encoding="utf-8")

    move = the_road(served)

    assert move is not None and move.plan is not None
    assert f"attribution/{OPEN}/00000009.json is no JSON document" in str(move.plan.refusal)
    assert broken.is_file() and old.folder.head(OPEN) is not None


@pytest.mark.usefixtures("backed_up")
@pytest.mark.parametrize("arrives", ["seed", "text", "yes"])
def test_a_private_value_that_meets_another_ends_the_road_by_its_name(
    served: Path, old: OldGoals, arrives: str
) -> None:
    """The computer has a committee's seed, a withheld text or a used yes of the same name already,
    from a newer data root: the person is told the name and no value, and each stands as it was."""
    name, other = UPDATE, "7" * 64
    kind = private_store.SEED if arrives == "seed" else private_store.WITHHELD
    door = Decisions(served / DECISIONS_DATABASE, uuid4)
    if arrives == "yes":
        name = fixture_digest("yes")
        door.hold_relay(name, "relay", {"words": other, "nonce": "m"}, activation=False)
    else:
        if arrives == "text":
            old.enter(ENDED, {"operation": "RUN", "said": KEY})
            name = str(id_of_row("w", ENTERED, ENDED, 1))
        private_store.keep(data_root(), "w", kind, {name: other})
    move = the_road(served)
    assert move is not None and move.plan is not None
    move.admit(move.plan.plan_hash)

    with pytest.raises(UpgradeEnded, match="Nothing was changed"):
        move.run()

    assert move.state == "ENDED" and f"{name} parts from the workspace's folder" in move.failure
    assert not any(value in move.failure for value in (other, KEY, "5" * 64))
    stands = door.relay(name) or {"words": private_store.kept(data_root(), "w", kind, name)}
    assert stands["words"] == other
    assert not {kind_of for kind_of, _ in events(held())} & {*goals_move.EVENTS}
    assert old.folder.files("committees") and old.folder.files("relays")


@pytest.mark.usefixtures("backed_up")
@pytest.mark.parametrize("store", ["private", "decision"])
def test_a_first_private_write_cut_before_its_table_is_gone_on_from(
    served: Path, old: OldGoals, monkeypatch: pytest.MonkeyPatch, store: str
) -> None:
    """The computer stops when the store's file stands and its table does not: the next start reads
    it as empty, ends the road whole, and each value is where it belongs."""

    class Stopping(sqlite3.Connection):
        def execute(self, sql: str, *given: Any) -> sqlite3.Cursor:
            if sql.startswith(f"CREATE TABLE IF NOT EXISTS {store} "):
                raise Cut
            return super().execute(sql, *given)

    file = served / DECISIONS_DATABASE if store == "decision" else data_root() / "machine"
    file = file if store == "decision" else file / private_store.FILE
    move = the_road(served)
    assert move is not None and move.plan is not None and not file.exists()
    move.admit(move.plan.plan_hash)
    with monkeypatch.context() as patch:
        patch.setattr(sqlite3, "connect", partial(sqlite3.connect, factory=Stopping))
        with pytest.raises(Cut):
            move.run()
    assert file.is_file()

    again = the_road(served)
    assert again is not None and again.state == "RUNNING"
    again.run()

    assert again.state == "COMPLETED" and the_road(served) is None
    assert private_store.kept(data_root(), "w", private_store.SEED, UPDATE) == "5" * 64
    door = Decisions(served / DECISIONS_DATABASE, uuid4)
    assert (door.relay(fixture_digest("yes")) or {})["nonce"] == "n"


def test_a_private_write_cut_inside_is_undone_by_the_next_read(workspace: Path) -> None:
    """The computer stops in the middle of a write: the journal it leaves is rolled back, and what
    stood before is read."""
    root = data_root()
    private_store.keep(root, "w", private_store.SEED, {UPDATE: "5" * 64})
    file = root / "machine" / private_store.FILE
    with closing(sqlite3.connect(file, isolation_level=None)) as writing:
        writing.execute("PRAGMA cache_size = 1")
        writing.execute("BEGIN IMMEDIATE")
        rows = [("w", private_store.SEED, str(n), "6" * 9000) for n in range(50)]
        writing.executemany("INSERT INTO private VALUES (?, ?, ?, ?)", rows)
        left = {one: one.read_bytes() for one in (file, Path(f"{file}-journal"))}
    for one, bytes_ in left.items():
        one.write_bytes(bytes_)

    assert private_store.kept(root, "w", private_store.SEED, UPDATE) == "5" * 64
    assert private_store.kept(root, "w", private_store.SEED, "0") is None


def test_a_private_store_that_is_no_database_stays_a_fault(workspace: Path) -> None:
    """Only a store whose table is yet to be made reads as empty."""
    file = data_root() / "machine" / private_store.FILE
    door = Decisions(workspace / DECISIONS_DATABASE, uuid4)
    for one in (file, door.path):
        one.parent.mkdir(parents=True, exist_ok=True)
        one.write_bytes(b"no database" * 100)

    with pytest.raises(sqlite3.DatabaseError, match="not a database"):
        private_store.kept(data_root(), "w", private_store.SEED, UPDATE)
    with pytest.raises(sqlite3.DatabaseError, match="not a database"):
        door.relay("one")
