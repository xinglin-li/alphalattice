"""A workspace's own measures and receipts, from its update's transaction to the lake.

integration: a row is journaled in the store's own transaction, published through the lake's one
writer, and read back beside it.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import UTC, date, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from alphalattice.control.workspace_runtime.database import (
    ASKED_NAMES_DATABASE_FILENAME,
    WorkspaceDatabase,
    table_columns,
)
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.store_move import Moving
from alphalattice.foundation.market_data_ops.storage import (
    own_records,
    own_records_move,
    world,
    world_reads,
)
from alphalattice.foundation.market_data_ops.storage.duckdb import (
    MarketDataRepository,
    declare_market_store,
)
from alphalattice.foundation.market_data_ops.storage.rebase import RawBarRebase, record, recorded
from alphalattice.kernel import storage
from tests._support.frozen_inputs import frozen_copy
from tests.workspace_maintenance.acquisition_manifest import NOW, acquisition_manifest

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/storage/own_records.py"
APPLE = "listing-aapl"
SPLIT = RawBarRebase(
    APPLE, "fixture", date(2026, 7, 30), date(2026, 7, 1), date(2026, 7, 29), 0.1, 10.0, 1e-7,
    datetime(2026, 7, 30, 21, 15, 3, 123_457),
)  # fmt: skip


@pytest.fixture
def market(tmp_path: Path) -> Iterator[MarketDataRepository]:
    """A workspace a Host has open."""
    store = MarketDataRepository(tmp_path / "workspace")
    store.bootstrap(acquisition_manifest())
    history.open_history("w1", "workspace", store.path.parent, root=tmp_path / "data")
    world.publish_pending(store.path, "w1")
    try:
        yield store
    finally:
        history.release_history()


def _check(run: str, seen: int, at: datetime) -> dict[str, Any]:
    """A company's check in one bringing in of a list, that saw `seen` of its four sessions."""
    counted = {"expected_sessions": 4, "observed_sessions": seen, "missing_sessions": 4 - seen}
    share = {"missing_ratio": 1 - seen / 4, "maximum_consecutive_gap": 4 - seen}
    named = {"onboarding_id": run, "listing_id": APPLE, "eligible": seen == 4}
    return {**named, **counted, **share, "reasons_json": "[]", "evaluated_at": at}


def _splits(market: MarketDataRepository) -> tuple[RawBarRebase, ...]:
    with market.database.read_transaction() as connection:
        found: tuple[RawBarRebase, ...] = recorded(connection, market.path, [APPLE])
    return found


def _journaled(market: MarketDataRepository) -> int:
    with market.database.read_transaction() as connection:
        rows = connection.execute(f"SELECT count(*) FROM {world.JOURNAL}")
        return int(storage.first(rows)[0])


@pytest.mark.proves("market_data_ops.an_updates_own_records_stand_with_its_prices")
def test_a_receipt_stands_with_the_prices_it_speaks_of(market: MarketDataRepository) -> None:
    """Rolled back with its transaction it is gone; committed it reads at once, and the same after
    the publish has taken it. A stop between the lake's commit and the journal's leaves it twice,
    which reads as one and publishes as one. The receipt still hashes to its own name."""

    class Stopped(Exception):
        pass

    def stopped() -> None:
        with market.database.transaction() as connection:
            record(connection, market.path, [SPLIT], "cycle-1")
            assert recorded(connection, market.path, [APPLE]) == (SPLIT,)
            raise Stopped

    with pytest.raises(Stopped):
        stopped()
    assert _splits(market) == ()

    with market.database.transaction() as connection:
        record(connection, market.path, [SPLIT, SPLIT], "cycle-1")
    assert _splits(market) == (SPLIT,) and _journaled(market) == 1
    assert world.admit(market.path, "w1") is not None  # published, the journal left as it was
    assert _splits(market) == (SPLIT,) and _journaled(market) == 1
    world.publish_pending(market.path, "w1")
    assert _journaled(market) == 0
    (read,) = _splits(market)
    assert read == SPLIT and read.receipt_hash == SPLIT.receipt_hash
    with market.database.transaction() as connection:
        record(connection, market.path, [SPLIT], "cycle-2")  # told again: it adds nothing
    assert _journaled(market) == 0


@pytest.mark.proves("market_data_ops.an_updates_own_records_stand_with_its_prices")
def test_a_stores_first_publish_takes_what_it_wrote_before(tmp_path: Path) -> None:
    """A store written with no Host is published whole, and its journal emptied: a receipt that
    waited there is in the lake."""
    store = MarketDataRepository(tmp_path / "workspace")
    store.bootstrap(acquisition_manifest())
    with store.database.transaction() as connection:
        record(connection, store.path, [SPLIT], "cycle-1")
    history.open_history("w1", "workspace", store.path.parent, root=tmp_path / "data")
    try:
        assert _splits(store) == (SPLIT,) and _journaled(store) > 0
        world.publish_pending(store.path, "w1")
        assert _splits(store) == (SPLIT,) and _journaled(store) == 0
    finally:
        history.release_history()


@pytest.mark.proves("market_data_ops.an_updates_own_records_stand_with_its_prices")
def test_the_newest_reading_stands_also_where_its_hour_does_not_move(
    market: MarketDataRepository,
) -> None:
    """Of two readings of one moment the later written stands, before and after each is published,
    per workspace; a company's check too, and an update reads none made after its own moment."""

    def read(revision: str, at: datetime) -> None:
        with market.writing(), closing(market._connect()) as connection:
            own_records.record(connection, own_records.REFERENCE, [_reading(revision, at)])

    def stands(database: Path = market.path) -> Any:
        with market.database.read_transaction() as connection:
            named = (connection, database, own_records.REFERENCE)
            with own_records.placed(*named) as rows:
                return connection.execute(f"SELECT revision_hash FROM {rows}").fetchall()

    read("first", NOW)
    assert _journaled(market) == 0 and stands() == [("first",)]
    read("second", NOW)
    assert stands() == [("second",)]
    read("third", NOW + timedelta(hours=1))
    assert stands() == [("third",)]
    # an input frozen between them reads by when a thing was seen, not by when the lake took it
    assert stands(frozen_copy(market.path.parent, "1", world_reads.cutoff(NOW) + 1)) == [
        ("second",)
    ]
    port = history.store()
    assert port is not None
    other = [_reading("other", NOW + timedelta(days=1))]
    kept = own_records.old_schema(own_records.REFERENCE)
    rows = own_records.worded("w2", own_records.REFERENCE, _table(other, kept))
    own_records.admit(port, "w2", own_records.REFERENCE, rows)
    assert stands() == [("third",)]
    hour, day = timedelta(hours=1), timedelta(days=1)
    checks = [
        ("first", 2, NOW),
        ("first", 3, NOW),  # its late prices came, and the clock had not moved on
        ("first", 4, NOW - hour),  # the clock was set back
        ("first", 4, NOW - 2 * hour),  # and again, with the same numbers
        ("second", 1, NOW + day),
        ("third", 2, NOW + hour),  # another list's, by a clock set back
    ]

    def checked(at: datetime) -> dict[str, int]:
        inputs = market.quality_governance_inputs(
            [APPLE], through=at.date(), cutoff_us=world_reads.cutoff(at)
        )
        return {listing: one.observed_sessions for listing, one in inputs.admissions.items()}

    for run, seen, at in checks:
        with market.writing(), closing(market._connect()) as connection:
            own_records.record(connection, own_records.QUALITY, [_check(run, seen, at)])
        assert checked(at) == {APPLE: seen}
    assert (checked(NOW), checked(NOW - day)) == ({APPLE: 4}, {})


@pytest.mark.proves("market_data_ops.an_own_record_reads_in_the_earlier_words")
def test_an_earlier_releases_records_come_to_the_lake_as_they_stand(
    market: MarketDataRepository, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Of the lists' store and of the asked names', whose companies stand apart though both name
    them alike: every value reads back in any zone, a second move adds nothing, and the tables the
    move leaves answer nothing more."""
    beside = MarketDataRepository(
        WorkspaceDatabase(market.path.parent, filename=ASKED_NAMES_DATABASE_FILENAME)
    )
    stores = {market: 1, beside: 2}
    before = {}
    for store, day in stores.items():
        with closing(store._connect()) as connection:
            for table, kind in own_records.KINDS.items():
                schema = own_records.old_schema(table)
                row = {field.name: _value(field, day) for field in schema}
                connection.register(
                    "old_rows", type(schema.empty_table()).from_pylist([row], schema)
                )
                connection.execute(f"CREATE TABLE {kind.old} AS FROM old_rows")
                before[store, table] = row

    @contextmanager
    def reading(store: MarketDataRepository) -> Iterator[Any]:
        with store.database.read_transaction() as connection:
            yield connection

    port = history.store()
    assert port is not None
    (tmp_path / "moving").mkdir()
    sources = partial(reading, market), partial(reading, beside)
    moving = Moving("w1", tmp_path / "moving", lambda: port, *sources)
    own_records_move.carry(moving)
    assert [old == new for old, new in own_records_move.proof(moving)] == [True] * 8
    own_records_move.take(moving)
    counted = [own_records.admit(port, "w1", one, moving.kept(one)) for one in own_records.KINDS]
    assert counted == [0, 0, 0, 0], "the lake holds them already"
    names = frozenset(kind.old for kind in own_records.KINDS.values())
    monkeypatch.setattr(own_records, "left", lambda _: names)
    for (store, table), row in before.items():
        with closing(store._connect()) as connection:
            connection.execute(f"DELETE FROM {own_records.KINDS[table].old}")
            connection.execute("SET TimeZone = 'Asia/Shanghai'")
            with own_records.placed(connection, store.path, table) as rows:
                assert connection.sql(f"FROM {rows}").to_arrow_table().to_pylist() == [row]


def _value(field: Any, day: int) -> Any:
    """A value of a column's own type that tells one store's row from the other's."""
    if field.name == "listing_id":
        return APPLE
    values = {
        "date32[day]": date(2026, 6, day),
        "double": day / 3,
        "int64": day,
        "bool": True,
        "timestamp[us]": datetime(2026, 7, day, 12, 30, 15, 123_456),
    }
    return values.get(str(field.type), f"{field.name}-{day}")


def _reading(revision: str, at: datetime) -> dict[str, Any]:
    return {
        "reference_id": "SPY", "listing_id": APPLE, "provider": "fixture", "symbol": "SPY",
        "revision_hash": revision, "action_audit_receipt_hash": None,
        "latest_session": date(2026, 7, 31), "updated_at": at,
    }  # fmt: skip


def _table(rows: list[dict[str, Any]], schema: Any) -> Any:
    naive = [
        row | {"updated_at": row["updated_at"].astimezone(UTC).replace(tzinfo=None)} for row in rows
    ]
    return type(schema.empty_table()).from_pylist(naive, schema=schema)


@pytest.mark.proves("market_data_ops.an_ended_table_is_made_no_more")
def test_a_new_store_holds_none_of_the_tables_that_ended(tmp_path: Path) -> None:
    """Opened, bootstrapped or restored, a store makes no table of a family that moved."""
    from alphalattice.control.product_host.storage.backup import MOVED_TABLES
    from alphalattice.foundation.market_data_ops.storage import company_sectors_move

    store = MarketDataRepository(tmp_path / "workspace")
    store.bootstrap(acquisition_manifest())
    with closing(store._connect()) as connection:
        declare_market_store(connection)
        assert [table for table in MOVED_TABLES if table_columns(connection, table)] == []
    # A backup made before the upgrade holds what of a list's sectors still waited, too.
    assert {*company_sectors_move.TABLES} <= {*MOVED_TABLES}
