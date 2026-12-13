"""A workspace's committed selection, shared across readers that prove the same generation."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any
from uuid import UUID

import pyarrow as pa
import pytest

from alphalattice.control.workspace_runtime import database
from alphalattice.foundation.market_data_ops.storage import market_snapshots

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/storage/market_snapshots.py"


class _Connection:
    """A connection whose reads answer the generation, recording each statement it is given."""

    def __init__(self, anchor: tuple[int, int], index: tuple[int, int]) -> None:
        self.anchor, self.index = anchor, index
        self.statements: list[str] = []

    def execute(self, sql: str) -> _Connection:
        self.statements.append(sql)
        self.row = self.anchor if market_snapshots.ANCHOR in sql else self.index
        return self

    def fetchall(self) -> list[tuple[object, ...]]:
        return [self.row]

    def fetchone(self) -> tuple[object, ...]:
        return self.row

    def complete(self) -> None:
        pass


class _Catalog:
    """An attached catalog: each body read is counted; every selected version is held."""

    def __init__(self) -> None:
        self.reads = 0

    def sql(self, sql: str) -> _Catalog:
        return self

    def to_arrow_table(self) -> pa.Table:
        self.reads += 1
        return pa.table({"listing_id": ["L"]})

    def execute(self, sql: str) -> _Catalog:
        return self

    def fetchone(self) -> tuple[object, ...]:
        return (0,)

    def complete(self) -> None:
        pass


class _Opened:
    """A connection in no Task or call: what it binds is released at its close."""

    def __init__(self) -> None:
        self.closing: list[Any] = []

    def at_close(self, release: Any) -> None:
        self.closing.append(release)

    @property
    def reader(self) -> object:
        (release,) = self.closing
        return release.args[0]

    def close(self) -> None:
        for release in self.closing:
            release()


A = ((7, 1_000), ("index", "committed-a"))
B = ((7, 1_000), ("index", "committed-b"))
CALL = "call"  # the reader `held_for_the_call` mints, whatever its id
# Each reader form over one or two selections, as steps: a read (its reader: a Task, or None for a
# read in no Task; its selection; whether it reads the catalog), a release (its reader, and the
# Task the release runs in), a call (its reads, inside `held_for_the_call`), a connection opened
# in no Task or call that binds a selection (`held_for_the_connection`) and its close, a read
# admitted while the last release holds the lock, and a check of every held selection's holders.
FORMS = {
    "a Task": [
        ("read", "task-a", A, True),
        ("read", "task-a", A, False),
        ("held", {A: {"task-a"}}),
        ("release", "task-a", "task-a"),
        ("held", {}),
        ("read", "task-a", A, True),  # after its last release, a selection is read again
        ("release", "task-a", "task-a"),
    ],
    "a call inside held_for_the_call": [
        ("call", [("read", None, A, True), ("read", None, A, False), ("held", {A: {CALL}})]),
        ("held", {}),
        ("read", "task-a", A, True),
        ("call", [("read", None, A, False)]),  # a call while a Task holds it shares its copy
        ("held", {A: {"task-a"}}),
        ("release", "task-a", "task-a"),
    ],
    "a read outside both": [
        ("unheld", A),  # a read no one would release is refused
        ("read", "task-a", A, True),
        ("open", "first", A, False),  # it takes the Task's copy and holds it while it reads
        ("release", "task-a", "task-a"),
        ("held", {A: {"first"}}),
        ("read", "task-b", A, False),  # a reader after the Task's release shares it, never refills
        ("release", "task-b", "task-b"),
        ("open", "second", B, True),  # a miss holds for its connection too
        ("held", {A: {"first"}, B: {"second"}}),
        ("close", "first"),
        ("close", "second"),
    ],
    "a Task whose lease ends before its release": [
        ("read", "task-a", A, True),
        ("release", "task-a", None),
    ],
    "two Tasks on one selection": [
        ("read", "task-a", A, True),
        ("read", "task-b", A, False),
        ("read", "task-b", B, True),
        ("release", "task-a", "task-a"),
        ("held", {A: {"task-b"}, B: {"task-b"}}),
        ("release", "task-b", "task-b"),
    ],
    "a release racing an admission": [
        ("read", "task-a", A, True),
        ("read", "task-b", A, False),  # admitted before the release: it keeps the projection
        ("release", "task-a", "task-a"),
        ("held", {A: {"task-b"}}),
        ("racing", "task-c", A, "task-b"),  # admitted after the last release: it reads again
        ("held", {A: {"task-c"}}),
        ("release", "task-c", "task-c"),
    ],
}


@pytest.mark.proves("market_data_ops.a_host_reads_its_committed_selection_once")
@pytest.mark.parametrize("form", FORMS, ids=[form.replace(" ", "-") for form in FORMS])
def test_each_reader_form_holds_a_selection_while_it_reads_and_drops_it_at_its_last_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str
) -> None:
    """A selection is read once while any reader holds it and dropped at its last reader's
    release, whoever reads it, ending with nothing held."""
    import threading

    root = tmp_path / "data"
    catalog = _Catalog()
    task = threading.local()  # the Task each thread runs in, as `market_projection_owner` reads it
    monkeypatch.setattr(
        market_snapshots,
        "market_projection_owner",
        lambda: getattr(task, "name", None) or database.SELECTION_READER.get(),
    )

    def read(reader: str | None, selected: object, answers: list[object]) -> None:
        task.name = reader
        answers.append(market_snapshots._read_selection(catalog, True, selected, root=root))

    opened: dict[str, _Opened] = {}

    def held() -> dict[object, set[object]]:
        named = {connection.reader: name for name, connection in opened.items()}
        return {
            selected: {
                named.get(holder, CALL) if isinstance(holder, UUID) else holder
                for holder in holders
            }
            for (_, selected), (_, holders) in list(market_snapshots._READ.items())
        }

    def replay(steps: list[tuple[Any, ...]]) -> None:
        for step in steps:
            kind, *rest = step
            reads = catalog.reads
            if kind == "read":
                reader, selected, fresh = rest
                read(reader, selected, [])
                assert (catalog.reads > reads) is fresh, step
            elif kind == "unheld":
                (selected,) = rest
                with pytest.raises(ValueError, match="selection_read_without_a_holder"):
                    read(None, selected, [])
            elif kind == "open":
                name, selected, fresh = rest
                task.name = None
                opened[name] = connection = _Opened()
                with market_snapshots.held_for_the_connection(connection):
                    read(None, selected, [])
                assert (catalog.reads > reads) is fresh, step
            elif kind == "close":
                (name,) = rest
                opened[name].close()
            elif kind == "release":
                reader, task.name = rest
                market_snapshots.release_selection_reads(reader)
            elif kind == "call":
                (inner,) = rest
                task.name = None
                with market_snapshots.held_for_the_call():
                    replay(inner)
            elif kind == "racing":
                reader, selected, last = rest
                answers: list[object] = []
                late = threading.Thread(target=read, args=(reader, selected, answers))
                with market_snapshots._READ_LOCK:
                    kept = market_snapshots._READ[str(root), selected][0]
                    late.start()
                    late.join(0.2)
                    assert late.is_alive(), step  # held at the lock, never given the dying copy
                    task.name = last
                    market_snapshots.release_selection_reads(last)
                late.join(10)
                assert answers[0] is not kept and catalog.reads > reads, step
            else:
                (expected,) = rest
                assert held() == expected, step

    try:
        replay(FORMS[form])
        assert held() == {}, form
    finally:
        market_snapshots._READ.clear()


@pytest.fixture
def task_a(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Reads in one Task, task-a; whatever it holds is dropped after."""
    monkeypatch.setattr(market_snapshots, "market_projection_owner", lambda: "task-a")
    yield
    market_snapshots._READ.clear()


@pytest.mark.proves("market_data_ops.a_host_reads_its_committed_selection_once")
def test_a_held_selection_is_its_root_anchor_and_sealed_revision(
    tmp_path: Path, task_a: None
) -> None:
    """Another anchor, sealed revision or catalog root never takes a held projection."""
    root = tmp_path / "data"
    held = market_snapshots._read_selection(_Catalog(), True, A, root=root)
    assert market_snapshots._read_of(root, A, "task-a") is held
    moved = ((8, 1_000), A[1])
    for other in ((root, moved), (root, B), (tmp_path / "other-root", A)):
        assert market_snapshots._read_of(*other, "task-a") is None


@pytest.mark.proves("market_data_ops.a_host_reads_its_committed_selection_once")
def test_an_instance_with_no_catalog_takes_a_held_read_without_a_statement(
    tmp_path: Path, task_a: None
) -> None:
    root = tmp_path / "data"
    held = market_snapshots._read_selection(_Catalog(), True, A, root=root)
    copy = _Connection((7, 1_000), (2, 41))
    assert market_snapshots._read_selection(copy, False, A, root=root) is held
    assert copy.statements == []


@pytest.mark.proves("market_data_ops.an_instance_attaches_the_catalog_only_to_read_it")
def test_a_selection_no_read_holds_asks_for_the_catalog_and_writes_nothing(
    tmp_path: Path, task_a: None
) -> None:
    """A copy this process has not read, on an instance with no catalog attached, is refused
    with nothing written, so its owner attaches the catalog and fills it again."""
    moved = _Connection((9, 1_000), (3, 50))
    assert (
        market_snapshots._read_selection(moved, False, (moved.anchor, None), root=tmp_path) is None
    )
    assert all(sql.lstrip().upper().startswith("SELECT") for sql in moved.statements)
    assert not any("workspace_market" in sql for sql in moved.statements)
    assert [sql for sql in moved.statements if market_snapshots.VERSIONS in sql]
