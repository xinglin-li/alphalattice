"""A workspace's committed selection, shared across readers that prove the same generation."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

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


@pytest.fixture
def owner(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str | None]]:
    """The Task reading, as `market_projection_owner` answers it; every hold is released after."""
    current: list[str | None] = ["task-a"]

    def owner_of() -> object:
        return current[0] if current[0] is not None else database.SELECTION_READER.get()

    monkeypatch.setattr(market_snapshots, "market_projection_owner", owner_of)
    yield current
    market_snapshots._READ.clear()


@pytest.mark.proves("market_data_ops.a_host_reads_its_committed_selection_once")
def test_tasks_share_one_read_of_a_selection_until_its_last_holder_releases_it(
    tmp_path: Path, owner: list[str | None]
) -> None:
    root = tmp_path / "data"
    selected = ((7, 1_000), ("index", "committed-a"))
    key = (str(root), selected)
    catalog = _Catalog()
    bodies = len(market_snapshots.version_relations(market_snapshots.VERSIONS, "workspace_market"))

    def read() -> object:
        return market_snapshots._read_selection(catalog, True, selected, root=root)

    first = read()
    owner[0] = "task-b"
    assert read() is first
    assert catalog.reads == bodies  # one read, whichever Tasks hold it
    for other in (  # another anchor, sealed revision or root never takes it
        (root, ((8, 1_000), ("index", "committed-a"))),
        (root, ((7, 1_000), ("index", "committed-b"))),
        (tmp_path / "other-root", selected),
    ):
        assert market_snapshots._read_of(*other) is None
    copy = _Connection((7, 1_000), (2, 41))  # an instance with no catalog takes the held read
    assert market_snapshots._read_selection(copy, False, selected, root=root) is first
    assert copy.statements == []
    assert market_snapshots._READ[key][1] == {"task-a", "task-b"}

    owner[0] = "task-a"
    market_snapshots.release_selection_reads()
    market_snapshots.release_selection_reads()  # a second release drops nothing more
    assert market_snapshots._READ[key][0] is first
    assert market_snapshots._READ[key][1] == {"task-b"}
    owner[0] = "task-b"
    market_snapshots.release_selection_reads()
    assert key not in market_snapshots._READ

    again = read()  # after the last release, the next reader reads the selection again
    assert again is not first
    assert catalog.reads == 2 * bodies


@pytest.mark.proves("market_data_ops.a_host_reads_its_committed_selection_once")
def test_a_reader_admitted_against_the_last_release_takes_the_live_copy_or_reads_again(
    tmp_path: Path, owner: list[str | None]
) -> None:
    """The lock orders them: a reader admitted before the last release keeps the copy alive; one
    admitted after it reads the selection again, never a dropped copy."""
    import threading

    root = tmp_path / "data"
    selected = ((7, 1_000), ("index", "committed-a"))
    catalog = _Catalog()
    held = market_snapshots._read_selection(catalog, True, selected, root=root)
    reads = catalog.reads
    answers: list[object] = []

    def reader(task: str) -> threading.Thread:
        def run() -> None:
            answers.append(market_snapshots._read_selection(catalog, True, selected, root=root))

        return threading.Thread(target=run, name=task)

    # Admitted first: the release that follows leaves the copy to it.
    owner[0] = "task-b"
    market_snapshots._read_selection(catalog, True, selected, root=root)
    owner[0] = "task-a"
    market_snapshots.release_selection_reads()
    assert market_snapshots._READ[(str(root), selected)][0] is held
    assert catalog.reads == reads

    # Admitted while the last release holds the lock: it waits, then reads again.
    with market_snapshots._READ_LOCK:
        waiting = reader("task-c")
        waiting.start()
        waiting.join(0.2)
        assert waiting.is_alive()  # held at the lock, not given the copy being dropped
        owner[0] = "task-b"
        market_snapshots.release_selection_reads()
        assert (str(root), selected) not in market_snapshots._READ
    waiting.join(10)
    (fresh,) = answers
    assert fresh is not held
    assert catalog.reads == 2 * reads


@pytest.mark.proves("market_data_ops.a_host_reads_its_committed_selection_once")
def test_a_read_outside_any_task_holds_its_selection_for_its_call_alone(
    tmp_path: Path, owner: list[str | None]
) -> None:
    """The Host's preview of a preparation reads outside a Task: its call holds the selection and
    releases it at its end, and a call while a Task holds it shares the Task's copy."""
    root = tmp_path / "data"
    selected = ((7, 1_000), ("index", "committed-a"))
    key = (str(root), selected)
    catalog = _Catalog()

    def read() -> object:
        return market_snapshots._read_selection(catalog, True, selected, root=root)

    owner[0] = None
    with market_snapshots.held_for_the_call():
        first = read()
        assert read() is first
        reads = catalog.reads
    assert key not in market_snapshots._READ

    owner[0] = "task-a"
    held = read()
    assert held is not first
    owner[0] = None
    with market_snapshots.held_for_the_call():
        assert read() is held
    assert market_snapshots._READ[key][0] is held
    assert market_snapshots._READ[key][1] == {"task-a"}
    assert catalog.reads == 2 * reads

    owner[0] = "task-a"  # inside a Task, the Task holds what the call reads
    with market_snapshots.held_for_the_call():
        assert read() is held
    assert market_snapshots._READ[key][1] == {"task-a"}


@pytest.mark.proves("market_data_ops.an_instance_attaches_the_catalog_only_to_read_it")
def test_a_selection_no_read_holds_asks_for_the_catalog_and_writes_nothing(tmp_path: Path) -> None:
    """A copy this process has not read, on an instance with no catalog attached, is refused
    with nothing written, so its owner attaches the catalog and fills it again."""
    moved = _Connection((9, 1_000), (3, 50))
    assert (
        market_snapshots._read_selection(moved, False, (moved.anchor, None), root=tmp_path) is None
    )
    assert all(sql.lstrip().upper().startswith("SELECT") for sql in moved.statements)
    assert not any("workspace_market" in sql for sql in moved.statements)
    assert [sql for sql in moved.statements if market_snapshots.VERSIONS in sql]
