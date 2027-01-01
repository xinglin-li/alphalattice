"""A correction stands in the workspace until the log holds it, and is read whole on the way."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import ExitStack, nullcontext
from pathlib import Path
from typing import Any

import duckdb
import pytest

from alphalattice.control.workspace_runtime.database import (
    open_workspace_database,
    release_workspace_database,
)
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.market_data_ops.sources.manifest import UniverseManifest
from alphalattice.foundation.market_data_ops.storage import (
    corrections,
    market_snapshots,
    world,
    world_reads,
)
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.kernel import storage
from tests.integration.market_data_ops.storage.test_world import DAYS, _opened, bars
from tests.integration.market_data_ops.storage.test_world import published_once as published_once
from tests.integration.market_data_ops.storage.test_world import workspace as workspace

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/storage/corrections.py"
type Workspace = tuple[MarketDataRepository, UniverseManifest, Path]
type Rows = list[dict[str, Any]]


def corrected(workspace: Workspace) -> None:
    """In a workspace with nothing left to publish, a day corrected and taken back, which the log
    is told, then corrected again as before: it has a number now, which only the workspace holds,
    beside a day corrected for the first time."""
    store, manifest, database = workspace
    world.publish_pending(database, "w1")
    for offset, close in ((1, 107.0), (2, 101.0)):
        bars(store, manifest, DAYS[1:2], close, offset)
    with world_reads.writing(store.path, lambda _: None):
        bars(store, manifest, DAYS[1:3], 107.0, 3)


def by_id(rows: Any) -> Rows:
    return list(rows.sort_by("revision_id").to_pylist())


def by_a_reader(store: MarketDataRepository) -> Callable[[Callable[[], None]], Rows]:
    def read(once_bound: Callable[[], None]) -> Rows:
        with store._connect(read_only=True) as connection:
            connection.execute("SELECT 1 FROM bar_revision LIMIT 0").fetchall()
            once_bound()
            return by_id(connection.sql("FROM bar_revision").to_arrow_table())

    return read


def by_a_backup(store: MarketDataRepository) -> Callable[[Callable[[], None]], Rows]:
    def read(once_bound: Callable[[], None]) -> Rows:
        connection = open_workspace_database(store.path, read_only=True)
        try:
            rows = by_id(corrections.archived(connection, store.path, "w1", "bar_revision"))
        finally:
            connection.close()
        once_bound()
        return rows

    return read


def left(database: Path) -> int:
    """How many corrections the workspace's own table holds."""
    connection = open_workspace_database(database, read_only=True)
    try:
        own = market_snapshots.pending_table(database, "bar_revision")
        return int(connection.execute(f"SELECT count(*) FROM {own}").fetchone()[0])
    finally:
        connection.close()


@pytest.mark.proves("market_data_ops.a_correction_is_read_wherever_it_stands")
@pytest.mark.parametrize("reader", [by_a_reader, by_a_backup], ids=["a-reader", "a-backup"])
@pytest.mark.parametrize(
    "published", ["before", "as-the-log-is-asked", "once-it-answered", "after"]
)
def test_a_correction_published_while_it_is_read_is_missed_by_nobody(
    workspace: Workspace, monkeypatch: pytest.MonkeyPatch, reader: Any, published: str
) -> None:
    """Each one is read once, with its last number, at whichever of the reader's steps the log is
    told of it and the workspace lets it go."""
    store, _, database = workspace
    corrected(workspace)
    read = reader(store)
    expected = read(lambda: None)
    assert sorted(bool(row[corrections.NUMBER]) for row in expected) == [False] * 4 + [True] * 2
    steps = {published: lambda: store._publish("w1")}

    def step(name: str) -> None:
        steps.pop(name, lambda: None)()

    asked = corrections.on_log

    def asks(*given: Any, **named: Any) -> Any:
        step("as-the-log-is-asked")
        answer = asked(*given, **named)
        step("once-it-answered")
        return answer

    monkeypatch.setattr(corrections, "on_log", asks)
    with store.database.retain(read_only=False):  # one instance serves all, as in a Host at work
        step("before")
        assert read(lambda: step("after")) == expected
    assert not steps and not left(database)


@pytest.mark.proves("market_data_ops.a_correction_is_read_wherever_it_stands")
def test_a_correction_and_its_number_come_from_one_read_of_the_log(workspace: Workspace) -> None:
    """A number told between two reads would stand on a fact the first had not seen."""
    corrected(workspace)
    workspace[0]._publish("w1")
    reads = []

    def read(*given: Any) -> Any:
        reads.append(given)
        return corrections.log_rows(*given)

    told = by_id(corrections.on_log("w1", "bar_revision", read=read))
    assert len(reads) == 1 and len(told) == 6
    assert sum(row[corrections.NUMBER] is not None for row in told) == 2


@pytest.mark.proves("market_data_ops.a_correction_is_read_wherever_it_stands")
@pytest.mark.parametrize("then", ["the-host-starts", "an-update-ends"])
@pytest.mark.parametrize("left_by", ["a-stop", "an-older-release"])
def test_corrections_the_log_holds_are_let_go_with_nothing_new_to_publish(
    workspace: Workspace, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, left_by: str, then: str
) -> None:
    """A stop once the journal was emptied leaves them, as does a release that told the log no
    number; what is read of them stays the same."""
    store, _, database = workspace
    corrected(workspace)
    expected = by_a_reader(store)(lambda: None)
    with monkeypatch.context() as stopped:
        stopped.setattr(corrections, "retire", _nothing if left_by != "a-stop" else _stop)
        if left_by == "an-older-release":
            stopped.setattr(corrections, "tell_numbers", _nothing)
        with pytest.raises(KeyboardInterrupt) if left_by == "a-stop" else nullcontext():
            store._publish("w1")
    assert left(database)
    if then == "the-host-starts":
        history.release_history()
        with _opened(tmp_path):
            assert world.publish_pending(database, "w1") is None
            assert not left(database) and by_a_reader(store)(lambda: None) == expected
        history.open_history("w1", "workspace", tmp_path / "workspace", root=tmp_path / "data")
    else:
        with store.writing():
            pass
        assert not left(database) and by_a_reader(store)(lambda: None) == expected


def read_by(handle: Any) -> Rows:
    return by_id(handle.sql("FROM bar_revision").to_arrow_table())


class Course:
    """What befalls a correction while a handle reads: it is written and the log is `told`, then
    the workspace has `let_go` of it; the handle's `snapshot` begins, and it is first `used` for
    corrections. Each course writes another correction."""

    ORDERS = (
        "snapshot used told let_go",
        "snapshot told used let_go",
        "snapshot told let_go used",
        "told snapshot used let_go",
        "told snapshot let_go used",
        "told let_go snapshot used",
    )

    def __init__(self, workspace: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
        self.store, self.manifest, self.database = workspace
        self.patch, self.written = monkeypatch, 0

    def told(self) -> None:
        self.written += 1
        with world_reads.writing(self.store.path, lambda _: None):
            close = 100.0 + self.written / 2
            bars(self.store, self.manifest, DAYS[2:3], close, 10 + self.written)
        with self.patch.context() as stopped:
            stopped.setattr(corrections, "retire", _nothing)
            self.store._publish("w1")
        assert left(self.database)

    def let_go(self) -> None:
        world.publish_pending(self.database, "w1")
        assert not left(self.database)

    def shown(self) -> Rows:
        """What a handle opened now is shown, on what the case before this one proves."""
        return by_a_reader(self.store)(lambda: None)

    def run(self, handle: Any, order: str, *, holds: bool) -> None:
        """At its first use and to its end a snapshot shows what it showed as it began; a handle
        with none shows what stands."""
        expected: Rows = []
        with ExitStack() as snapshot:
            for step in order.split():
                if step == "snapshot":
                    if holds:
                        snapshot.enter_context(handle.snapshot())
                    handle.execute("SELECT count(*) FROM market_profile").fetchall()
                    expected = self.shown()
                elif step == "used":
                    assert read_by(handle) == (expected if holds else self.shown()), order
                else:
                    getattr(self, step)()
            assert read_by(handle) == (expected if holds else self.shown()), order
        assert read_by(handle) == self.shown(), order


@pytest.mark.proves("market_data_ops.a_correction_is_read_wherever_it_stands")
@pytest.mark.parametrize("bound", [False, True], ids=["first-use", "used-before"])
@pytest.mark.parametrize("kind", ["free", "pinned", "in-its-own-transaction"])
def test_a_read_shows_the_corrections_of_its_own_snapshot(
    workspace: Workspace, monkeypatch: pytest.MonkeyPatch, kind: str, bound: bool
) -> None:
    course = Course(workspace, monkeypatch)
    corrected(workspace)
    course.store._publish("w1")
    read_only = kind != "in-its-own-transaction"
    with course.store.database.retain(read_only=False):
        for order in Course.ORDERS:
            with course.store._connect(read_only=read_only) as handle:
                before = read_by(handle) if bound else []
                course.run(handle, order, holds=kind != "free")
                assert read_by(handle) != before


@pytest.mark.proves("market_data_ops.a_correction_is_read_wherever_it_stands")
def test_a_retirement_that_is_undone_took_nothing(workspace: Workspace) -> None:
    """The rows and how far the log was read for them go together."""
    store, _, database = workspace
    corrected(workspace)
    with pytest.MonkeyPatch.context() as patch:
        Course(workspace, patch).told()
    with store.database.retain(read_only=False), store._connect(read_only=True) as reader:
        shown, held = read_by(reader), left(database)
        with store._connect(read_only=False) as writer:
            _let_go_and_undo(writer, database)
        with pytest.MonkeyPatch.context() as patch:  # nothing left, so the log is not read again
            patch.setattr(corrections, "on_log", None)
            assert left(database) == held and read_by(reader) == shown
        world.publish_pending(database, "w1")
        assert not left(database) and read_by(reader) == shown


def _let_go_and_undo(writer: Any, database: Path) -> None:
    with storage.transaction(writer) as undone:
        corrections.retire(writer, database, "w1")
        undone.discard()


@pytest.mark.proves("market_data_ops.a_correction_is_read_wherever_it_stands")
def test_a_handle_from_before_the_first_publish_reads_on_after_it(workspace: Workspace) -> None:
    store, manifest, database = workspace
    with store.database.retain(read_only=False), store._connect(read_only=True) as reader:
        assert read_by(reader) == []
        with world_reads.writing(store.path, lambda _: None):
            bars(store, manifest, DAYS[1:3], 107.0, 1)
        written = read_by(reader)
        world.publish_pending(database, "w1")
        assert not left(database) and len(written) == 4 and read_by(reader) == written


@pytest.mark.proves("market_data_ops.a_correction_is_read_wherever_it_stands")
def test_a_published_file_with_no_mark_has_one_before_a_host_reads_it(
    workspace: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """So no snapshot is from before the mark: one with none would show a later correction."""
    store, _, database = workspace
    corrected(workspace)
    store._publish("w1")
    with store.database.transaction() as connection:
        connection.execute("ALTER TABLE market_profile DROP COLUMN told_through")
    release_workspace_database(database)
    world.publish_pending(database, "w1")  # as its Host starts
    course = Course(workspace, monkeypatch)
    with store.database.retain(read_only=False), store._connect(read_only=True) as reader:
        course.run(reader, "snapshot told let_go used", holds=True)


@pytest.mark.proves("market_data_ops.a_correction_is_read_wherever_it_stands")
@pytest.mark.parametrize("bound", [False, True], ids=["first-use", "used-before"])
@pytest.mark.parametrize("read_only", [True, False], ids=["pinned", "in-its-own-transaction"])
def test_a_snapshot_from_before_the_mark_shows_nothing_later(
    workspace: Workspace, monkeypatch: pytest.MonkeyPatch, read_only: bool, bound: bool
) -> None:
    """A file of an earlier release is open to a reader before anything marks it."""
    course = Course(workspace, monkeypatch)
    corrected(workspace)
    course.store._publish("w1")
    for order in Course.ORDERS:
        with course.store.database.transaction() as connection:
            connection.execute("ALTER TABLE market_profile DROP COLUMN told_through")
        release_workspace_database(course.database)
        with (
            course.store.database.retain(read_only=False),
            course.store._connect(read_only=read_only) as handle,
        ):
            before = read_by(handle) if bound else []
            course.run(handle, order, holds=True)
            assert read_by(handle) != before


@pytest.mark.proves("market_data_ops.a_correction_is_read_wherever_it_stands")
def test_a_writing_handles_read_is_of_one_snapshot(
    workspace: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What leaves the file once the mark was read, and before the rows are, is not missed; and
    the handle writes on after it."""
    store = workspace[0]
    corrected(workspace)
    store._publish("w1")
    course = Course(workspace, monkeypatch)
    with store.database.retain(read_only=False), store._connect(read_only=False) as writer:
        read_by(writer)
        course.told()
        whole, first, steps = course.shown(), storage.first, [course.let_go]

        def then_let_go(result: Any) -> Any:
            row = first(result)
            if steps:
                steps.pop()()
            return row

        monkeypatch.setattr(storage, "first", then_let_go)
        assert read_by(writer) == whole and not steps
        with storage.transaction(writer):
            writer.execute("CREATE TABLE written_after (a INTEGER)")
        assert read_by(writer) == whole


@pytest.mark.proves("market_data_ops.a_correction_is_read_wherever_it_stands")
def test_a_failed_read_takes_no_correction_from_the_next(workspace: Workspace) -> None:
    """The engine undoes what the failed statement's transaction had laid out, and says nothing."""
    store = workspace[0]
    corrected(workspace)
    store._publish("w1")
    with store.database.retain(read_only=False), store._connect(read_only=True) as reader:
        with pytest.raises(duckdb.ConversionException):
            reader.execute("SELECT revision_id::BIGINT FROM bar_revision").fetchall()
        assert len(read_by(reader)) == 6


@pytest.mark.proves("market_data_ops.a_correction_is_read_wherever_it_stands")
def test_an_ordinary_read_asks_the_store_one_thing_more(
    workspace: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ten reads run ten statements more than ten of another table, one more within a snapshot,
    and read the log once."""
    store = workspace[0]
    corrected(workspace)
    store._publish("w1")
    asked, on_log = list[str](), corrections.on_log

    def asks(workspace_id: str, table: str, *how: Any, **named: Any) -> Any:
        asked.append(table)
        return on_log(workspace_id, table, *how, **named)

    monkeypatch.setattr(corrections, "on_log", asks)
    with (
        store.database.retain(read_only=False),
        store._connect(read_only=False) as counter,
        store._connect(read_only=True) as reader,
    ):
        read_by(reader)
        reader.execute("SELECT count(*) FROM market_profile").fetchall()
        counter.execute("CALL enable_logging('QueryLog')").complete()
        more = _ten_reads(reader, counter, "bar_revision") - _ten_reads(
            reader, counter, "market_profile"
        )
        with reader.snapshot():
            pinned = _ten_reads(reader, counter, "bar_revision") - _ten_reads(
                reader, counter, "market_profile"
            )
    assert asked == ["bar_revision"] and (more, pinned) == (10, 1)


def _ten_reads(reader: Any, counter: Any, table: str) -> int:
    """How many statements the engine logged for them."""
    before = _queries(counter)
    for _ in range(10):
        reader.execute(f"SELECT count(*) FROM {table}").fetchall()
    return _queries(counter) - before


def _queries(counter: Any) -> int:
    logged = "SELECT count(*) FROM duckdb_logs WHERE type = 'QueryLog'"
    return int(counter.execute(logged).fetchall()[0][0])


def _nothing(*_: Any) -> None:
    return None


def _stop(*_: Any) -> None:
    raise KeyboardInterrupt
