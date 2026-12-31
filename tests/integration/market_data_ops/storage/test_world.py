"""A workspace's market tables in world: admitted at its open, equal to its tables, checked by
marks alone while unchanged, and a later correction known only from its admission."""

from __future__ import annotations

import json
import shutil
import sqlite3
import uuid
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from importlib.metadata import version
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from typing import Any

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.product_host.research_authoring.factor_inputs import (
    FactorInputBundle,
    file_digest,
    select_research_inputs,
)
from alphalattice.control.product_host.storage.backup import WorkspaceBackups
from alphalattice.control.workspace_runtime.database import (
    MarketProjection,
    WorkspaceConnection,
    release_workspace_database,
)
from alphalattice.control.workspace_runtime.storage.readiness import WorkspaceReadinessRepository
from alphalattice.control.workspace_runtime.verified_facts import full_content_proof
from alphalattice.foundation.data_layer import history, history_runtime
from alphalattice.foundation.data_layer.backup import relocate_catalog
from alphalattice.foundation.data_layer.chain import digest as text_digest
from alphalattice.foundation.data_layer.log import define_in
from alphalattice.foundation.data_layer.store import KNOWN, stage
from alphalattice.foundation.feature_engine.producers.reference_data import MarketReference
from alphalattice.foundation.market_data_ops.sources.contracts import (
    CorporateActionEvent,
    ProviderAdjustedClosePoint,
)
from alphalattice.foundation.market_data_ops.sources.manifest import (
    UniverseManifest,
    build_quality_filtered_research_manifest,
)
from alphalattice.foundation.market_data_ops.sources.sanitization import sanitize_payload
from alphalattice.foundation.market_data_ops.storage import (
    company_sectors,
    corrections,
    coverage,
    market_snapshots,
    world,
    world_companies,
    world_reads,
)
from alphalattice.foundation.market_data_ops.storage import duckdb as market_storage
from alphalattice.foundation.market_data_ops.storage.duckdb import (
    MarketDataRepository,
    record_scope,
)
from alphalattice.foundation.market_data_ops.storage.world_upgrade import (
    BEFORE_THE_LAKE,
    earlier_form,
)
from alphalattice.kernel import storage
from alphalattice.kernel.clock import task_observation
from alphalattice.kernel.identity import blake3_filename, canonical_hash
from alphalattice.kernel.resources import (
    ResourceAmounts,
    ResourceLease,
    finish_task_resources,
    task_resource_lifetime,
    use_resource_lease,
)
from alphalattice.markets import market as market_by_id
from tests._support.frozen_inputs import frozen_copy
from tests._support.identity_fixtures import fixture_digest
from tests.workspace_maintenance.acquisition_manifest import NOW, acquisition_manifest
from tests.workspace_maintenance.audit_workspace import audit_one

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/storage/world.py"
DAYS = (date(2026, 7, 27), date(2026, 7, 28), date(2026, 7, 29), date(2026, 7, 30))
NEW = date(2026, 7, 31)
SYMBOLS = ("AAPL", "MSFT")
CURRENT = """(SELECT * FROM lake.world.{0} x WHERE NOT x.retracted AND NOT EXISTS (SELECT 1
    FROM lake.world.superseded s WHERE s.version_id = x.version_id))"""
SAME = {  # each world read beside the 0.2.7 rows it must equal, by 0.2.7 listing id
    "raw_bar": (
        "SELECT i.old, r.session_date, r.open, r.close, r.volume, r.adjusted_close,"
        " r.source_payload_digest"
        f" FROM {CURRENT.format('raw_bar')} r JOIN ids i ON i.new = r.listing_id",
        "SELECT r.listing_id, r.session_date, r.open, r.close, CAST(r.volume AS DOUBLE),"
        " a.adjusted_close, r.payload_hash FROM old.raw_daily_bar_current r LEFT JOIN"
        " old.provider_adjusted_close_current a USING (listing_id, provider, session_date)",
    ),
    "corporate_action": (
        "SELECT i.old, c.effective_date, c.action_id, c.amount, c.provisional, c.provenance,"
        " c.source_payload_digest"
        f" FROM {CURRENT.format('corporate_action')} c JOIN ids i ON i.new = c.listing_id",
        "SELECT listing_id, effective_date, action_kind, cash_amount, provisional, provenance,"
        " payload_hash"
        " FROM old.corporate_action_current WHERE status = 'ACTIVE'",
    ),
    "listing": (
        f"SELECT i.old, m.mic, l.universe_class, d.symbol, a.symbol"
        f" FROM {CURRENT.format('listing')} l"
        f" JOIN {CURRENT.format('market')} m USING (market_id)"
        " JOIN ids i ON i.new = l.listing_id"
        f" JOIN {CURRENT.format('provider_symbol')} d ON d.listing_id = l.listing_id"
        " AND d.provider_id = '{display}'"
        f" JOIN {CURRENT.format('provider_symbol')} a ON a.listing_id = l.listing_id"
        " AND a.provider_id = '{old_id}'",
        "SELECT listing_id, 'XNAS', mic, display_symbol, listing_id FROM old.listing",
    ),
    "provider_symbol": (
        f"SELECT i.old, p.symbol, p.valid_from, p.valid_to"
        f" FROM {CURRENT.format('provider_symbol')} p JOIN ids i ON i.new = p.listing_id"
        " WHERE p.provider_id = '{fixture}'",
        "SELECT listing_id, provider_symbol, effective_from, effective_to"
        " FROM old.provider_symbol_mapping",
    ),
}


def bars(
    store: MarketDataRepository,
    manifest: UniverseManifest,
    days: tuple[date, ...],
    close: float,
    offset: float,
    symbols: Sequence[str] = SYMBOLS,
) -> None:
    """The listings' bars on `days`, both by default, written `offset` days after the suites'
    clock."""
    rows = tuple(
        {"session_date": d.isoformat(), "open": 100.0, "high": 110.0, "low": 99.0}
        | {"close": close, "volume": 1_000_000}
        for d in days
    )
    store.apply_validated_batch(
        manifest,
        sanitize_payload(manifest, "fixture", dict.fromkeys(symbols, rows), tuple(symbols)),
        ingestion_id=f"day-{offset}",
        observed_at=NOW + timedelta(days=offset),
    )


@contextmanager
def _opened(folder: Path) -> Iterator[None]:
    """A Host history open on the folder's workspace, on a data root of its own beside it."""
    history.open_history("w1", "workspace", folder / "workspace", root=folder / "data")
    try:
        yield
    finally:
        history.release_history()


@contextmanager
def _known(folder: Path) -> Iterator[None]:
    """The log that will be its Host's knows the folder's workspace, and publishes nothing of it:
    no Host is open."""
    with history.own_root(folder / "data"):
        (folder / "workspace").mkdir(exist_ok=True)
        history_runtime.workspace_on_log(folder / "workspace", "workspace", "w1")
        yield


def _written(folder: Path) -> tuple[MarketDataRepository, UniverseManifest]:
    """A workspace its own owner wrote: two listings' bars, AAPL's adjusted closes and a
    dividend."""
    with _known(folder):
        return _write(folder)


def _write(folder: Path) -> tuple[MarketDataRepository, UniverseManifest]:
    manifest = acquisition_manifest()
    store = MarketDataRepository(folder / "workspace")
    store.bootstrap(manifest)
    bars(store, manifest, DAYS, 101.0, 0)
    dividend = CorporateActionEvent("listing-aapl", "fixture", DAYS[2], "CASH_DIVIDEND", None, 0.5)
    audit_one(
        store,
        manifest,
        listing_id="listing-aapl",
        provider="fixture",
        actions=(dividend,),
        adjusted_closes=tuple(
            ProviderAdjustedClosePoint("listing-aapl", "fixture", d, 100.5) for d in DAYS
        ),
        history_start=DAYS[0],
        history_end=DAYS[-1],
        observed_at=NOW,
    )
    return store, manifest


@pytest.fixture(scope="module")
def published_once(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The written workspace and its data root after one publish, closed: the cases copy it."""
    folder = tmp_path_factory.mktemp("published")
    store, _ = _written(folder)
    with _opened(folder):
        with store.database.transaction() as connection:
            market_snapshots.install(connection)
        world.publish_pending(store.path, "w1")
    release_workspace_database(store.path)
    return folder


@pytest.fixture
def workspace(
    request: pytest.FixtureRequest, tmp_path: Path
) -> Iterator[tuple[MarketDataRepository, UniverseManifest, Path]]:
    """The written workspace, with a Host history open and nothing published yet; a case that
    asks for it `published` has its own copy of the one published once."""
    if getattr(request, "param", "written") == "published":
        shutil.copytree(request.getfixturevalue("published_once"), tmp_path, dirs_exist_ok=True)
        data = tmp_path / "data"
        relocate_catalog(data / "machine" / "catalog.sqlite", data / "data")
        store, manifest = MarketDataRepository(tmp_path / "workspace"), acquisition_manifest()
    else:
        store, manifest = _written(tmp_path)
    with _opened(tmp_path):
        yield store, manifest, tmp_path / "workspace" / "market-data.duckdb"


@pytest.mark.proves("market_data_ops.named_filing_lists_are_read_as_public")
def test_named_fund_filings_keep_the_members_known_on_each_session(
    workspace: tuple[MarketDataRepository, UniverseManifest, Path],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A later or interrupted filing never changes the roster known on an earlier session, and a
    member keeps its filed row whether or not the workspace knows its ticker."""
    from alphalattice.capabilities.data.errors import DataError
    from alphalattice.foundation.market_data_ops.sources.filings import (
        FilingMember,
        FundFiling,
        read_fund_filing_csv,
    )
    from alphalattice.foundation.market_data_ops.storage.filing_lists import (
        FilingLists,
        fund_filing_membership,
    )

    _, _, database = workspace
    world.admit(database, "w1")
    named = "S&P 100"
    first_day = date(2026, 8, 5)
    after_close = datetime(2026, 8, 7, 21, tzinfo=UTC)
    next_session = date(2026, 8, 10)
    amendment_day = date(2026, 8, 25)
    apple = FilingMember("1", {"ticker": "AAPL"})
    microsoft = FilingMember("1", {"ticker": "MSFT"})
    unregistered = FilingMember("2", {"ticker": "OLD"})
    first = FundFiling(
        "001",
        "NPORT-P",
        "https://example.invalid/001",
        date(2026, 7, 31),
        first_day,
        datetime(2026, 8, 5, 19, tzinfo=UTC),
        ("1",),
        (apple,),
    )
    second = replace(
        first,
        accession="002",
        filing_url="https://example.invalid/002",
        public_day=after_close.date(),
        accepted_at=after_close,
        members=(microsoft,),
    )
    third = replace(
        first,
        accession="003",
        form="NPORT-P/A",
        filing_url="https://example.invalid/003",
        public_day=amendment_day,
        accepted_at=None,
        expected_positions=("1", "2"),
        members=(apple, unregistered),
    )
    catalog = FilingLists(database)
    admit = catalog.admit
    read = catalog.members
    list_id = admit(named, first)
    cut = read(named, first_day)
    assert cut["members"] == [{"source_key": "1", "source": {"ticker": "AAPL"}}]
    with pytest.raises(DataError, match="first session is 2026-08-05"):
        read(named, date(2026, 8, 4))
    with pytest.raises(DataError, match="has no admitted fund filing"):
        fund_filing_membership("another workspace", named, first_day)
    assert admit(named, second) == list_id
    assert read(named, after_close.date())["accession"] == "001"
    assert read(named, next_session)["accession"] == "002"
    gap = read(named, amendment_day)
    assert gap["age_days"] == 18
    assert gap["members"][0]["source"]["ticker"] == "MSFT"
    with pytest.raises(ValueError, match="Filing 003 has missing positions '2'"):
        admit(named, replace(third, members=(apple,)))
    assert read(named, amendment_day) == gap

    port = history.store()
    assert port is not None
    record = type(port.log).record

    def stop_at_revision(log, kind, *args, **kwargs):
        if kind == "definition.registered":
            raise OSError("interrupted before the filing is kept")
        return record(log, kind, *args, **kwargs)

    with monkeypatch.context() as stopped:
        stopped.setattr(type(port.log), "record", stop_at_revision)
        with pytest.raises(OSError, match="interrupted"):
            admit(named, third)
    available = date(2026, 8, 26)
    assert read(named, available)["accession"] == "002"
    assert admit(named, third) == list_id
    assert admit(named, third) == list_id
    amended = read(named, available)
    assert amended["accession"] == "003"
    assert amended["basis"] == "Filing-based proxy"
    assert amended["fund"] == "iShares S&P 100 ETF (OEF)"
    assert [row["source"]["ticker"] for row in amended["members"]] == ["AAPL", "OLD"]
    assert read(named, first_day) == cut

    export = tmp_path / "filings.csv"
    said = "NPORT-P,https://example.invalid/005,2026-06-30,2026-08-26"
    lines = [
        "list,accession,form,filing_url,observed_date,public_date,ticker",
        "S&P 100,004,NPORT-P,https://example.invalid/004,2026-06-30,2026-08-26,AAPL",
        f"S&P 500,005,{said},MSFT",
        f"S&P 500,005,{said},AAPL",
    ]
    export.write_text("\n".join(lines[:-1]), encoding="utf-8")  # cut after a whole row
    with pytest.raises(ValueError, match="005 has no count of positions from its report"):
        read_fund_filing_csv("S&P 500", export, {"004": 1})
    counts = {"005": 2}  # as the filing's own report says
    with pytest.raises(ValueError, match="Filing 005 has missing positions '2'"):
        admit("S&P 500", *read_fund_filing_csv("S&P 500", export, counts))
    export.write_text("\n".join(lines), encoding="utf-8")
    proxy = admit("S&P 500", *read_fund_filing_csv("S&P 500", export, counts))
    imported = read("S&P 500", date(2026, 8, 27))
    assert imported["list_id"] == proxy != list_id
    assert [row["source"]["ticker"] for row in imported["members"]] == ["MSFT", "AAPL"]
    assert read(named, date(2026, 8, 27))["accession"] == "003"


@pytest.mark.proves("market_data_ops.manifest_retirement_batches_exact_receipts")
def test_manifest_retirement_keeps_legacy_headers_and_caps_its_statements(
    workspace: tuple[MarketDataRepository, UniverseManifest, Path],
) -> None:
    store, initial, database = workspace
    world.admit(database, "w1")
    ready = [
        replace(initial, manifest_id=f"registered-{index}", revision_sha256=canonical_hash(index))
        for index in range(3)
    ]
    for manifest in ready:
        world.admit_universe_manifest(manifest, "w1")
    calls: list[str] = []
    catalog_reads: list[str] = []
    opened = history.opened_log()
    assert opened is not None
    with opened[0].reading() as definitions, store.database.transaction() as connection:
        for manifest in ready:
            row = world.manifest_values(manifest)
            connection.execute(
                "INSERT INTO universe_manifest VALUES (" + ", ".join(["?"] * len(row)) + ")", row
            )
        connection.execute(
            "UPDATE universe_manifest SET membership_sha256 = NULL WHERE manifest_id = ?",
            [initial.manifest_id],
        )

        class Statements:
            def execute(self, sql, params=()):
                calls.append(sql)
                return connection.execute(sql, params)

        definitions.set_trace_callback(catalog_reads.append)
        try:
            world._retire_manifest_stage(Statements(), "w1", [initial, *ready])
        finally:
            definitions.set_trace_callback(None)
        assert len(calls) == 5, calls
        assert sum("JOIN definition_version" in sql for sql in catalog_reads) == 1, catalog_reads
        assert connection.execute("SELECT manifest_id FROM universe_manifest").fetchall() == [
            (initial.manifest_id,)
        ]
        receipts = connection.execute(
            "SELECT * FROM universe_manifest_selection ORDER BY manifest_id"
        ).fetchall()
        assert [key for key, _ in receipts] == [item.manifest_id for item in ready]
        sequences = [sequence for _, sequence in receipts]
        assert sequences == sorted(set(sequences))


@pytest.mark.proves("market_data_ops.selection_reuse_reads_the_committed_epoch")
def test_selection_read_uses_the_writer_revision_without_visiting_version_rows(
    tmp_path: Path,
) -> None:
    """Equivalent readers share one Arrow projection without visiting version or journal rows.
    The key stays across a journaled write, which leaves the placed bodies equal, and moves with
    each placement's index revision."""
    root = tmp_path / "data"
    statements = []

    def generation(connection, path):
        connection.execute(
            f"CREATE TABLE {market_snapshots.ANCHOR} (snapshot_id BIGINT, cutoff_us BIGINT)"
        )
        connection.execute(f"INSERT INTO {market_snapshots.ANCHOR} VALUES (7, 1000)")
        connection.execute("CREATE TABLE market_profile (input_revision VARCHAR)")
        connection.execute("INSERT INTO market_profile VALUES ('committed-a')")

        class Reader:
            def execute(self, statement, *args):
                statements.append(statement)
                return connection.execute(statement, *args)

        reader = Reader()
        return reader, market_snapshots._selection_generation(reader, path)

    writer_path = tmp_path / "writer.db"
    copy_path = tmp_path / "copy.db"
    with (
        closing(storage.connect(str(writer_path))) as writer,
        closing(storage.connect(str(copy_path))) as copy,
    ):
        _, selected = generation(writer, writer_path)
        bodies = {"committed_raw_bars": pa.table({"listing_id": ["L"], "close": [101.0]})}
        market_snapshots._READ[(str(root), selected)] = bodies, {"writer"}
        try:
            reader, copied = generation(copy, copy_path)
            assert copied == selected
            with market_snapshots.held_for_the_call():
                assert market_snapshots._read_selection(reader, False, copied, root=root) is bodies
        finally:
            market_snapshots.release_selection_reads("writer")
            assert (str(root), selected) not in market_snapshots._READ

    assert not any(
        market_snapshots.VERSIONS in sql or "market_delta" in sql for sql in statements
    ), statements

    placed_path = tmp_path / "placed.db"
    with closing(storage.connect(str(placed_path))) as placed:
        market_snapshots.install(placed)
        placed.execute("CREATE TABLE listing (listing_id VARCHAR)")
        placed.execute("CREATE TABLE market_profile (input_revision VARCHAR)")
        placed.execute("INSERT INTO market_profile VALUES ('written-a')")

        anchor_reads: list[str] = []

        class Counted:
            def execute(self, statement: str, *args: object) -> Any:
                if f"FROM {market_snapshots.ANCHOR}" in statement:
                    anchor_reads.append(statement)
                return placed.execute(statement, *args)

        def key() -> tuple[object, object]:
            anchor_reads.clear()
            return market_snapshots._selection_generation(Counted(), placed_path)

        def place() -> None:
            market_snapshots.place_versions(placed, placed_path, {}, {}, str, 7, 1000)

        place()
        held = key()
        assert held[0] == (7, 1000) and held[1][0] == "index"
        assert len(anchor_reads) == 1  # the anchor and its index revision in one read
        placed.execute(
            "UPDATE market_profile SET input_revision = 'written-b'"
        )  # a journaled write
        assert key() == held
        place()
        assert key()[0] == held[0] and key() != held
        index = market_snapshots.INDEX_REVISION
        placed.execute(f"ALTER TABLE {market_snapshots.ANCHOR} DROP COLUMN {index}")
        assert key() == ((7, 1000), ("writer", ("written-b",)))  # an index placed before it


@pytest.mark.proves("market_data_ops.maintenance_reuse_stops_at_a_writer_change")
def test_maintenance_read_reuses_only_its_unchanged_writer_generation(
    workspace: tuple[MarketDataRepository, UniverseManifest, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    store, manifest, _ = workspace
    checked = []
    watermark = MarketDataRepository.execution_source_watermark

    def journal(repository, *args, **kwargs):
        checked.append(repository.path)
        return watermark(repository, *args, **kwargs)

    monkeypatch.setattr(MarketDataRepository, "execution_source_watermark", journal)
    first = store.maintenance_revision_fingerprint(manifest)
    assert MarketDataRepository(store.workspace).maintenance_revision_fingerprint(manifest) == first
    assert checked == [store.path]
    bars(store, manifest, DAYS[-1:], 104.0, 1)
    assert store.maintenance_revision_fingerprint(manifest) != first
    assert checked == [store.path, store.path]
    recorded = market_snapshots.recorded_source_counts
    reads = []

    def counted(connection, database, listing_ids, through, **kwargs):
        reads.append(through)
        return recorded(connection, database, listing_ids, through, **kwargs)

    monkeypatch.setattr(market_snapshots, "recorded_source_counts", counted)
    source = store.execution_source_watermark(manifest, through=DAYS[-1])
    again = MarketDataRepository(store.workspace)
    assert again.execution_source_watermark(manifest, through=DAYS[-1]) == source
    assert reads == [DAYS[-1]]  # one read of the revision journals at one writer generation
    bars(store, manifest, DAYS[-1:], 105.0, 1)  # corrections append bar revisions
    corrected = store.execution_source_watermark(manifest, through=DAYS[-1])
    assert reads == [DAYS[-1], DAYS[-1]]
    assert corrected["bar_revision_count"] > source["bar_revision_count"]


def _market_reference_reuses_one_manifest(
    store: MarketDataRepository, parent: UniverseManifest, *, membership_changes: bool
) -> None:
    """The world admits the same SPY manifest before and after a parent membership change."""
    first = MarketReference.spy(parent).manifest
    store.bootstrap(first)
    world.admit(store.path, "w1")
    later = parent
    if membership_changes:
        later = replace(
            parent,
            profile=replace(parent.profile, manifest_as_of=NOW.date() + timedelta(days=4)),
            listings=parent.listings[:-1],
        )
    second = MarketReference.spy(later).manifest
    try:
        store.bootstrap(second)
        world.admit(store.path, "w1")
    except ValueError as exc:
        pytest.fail(f"The SPY manifest was refused on readmission: {exc}")
    assert second == first
    cutoff = int((NOW + timedelta(days=5)).timestamp() * 1_000_000)
    assert world.load_universe_manifest(first.manifest_id, cutoff, workspace_id="w1") == first


@pytest.mark.proves("market_data_ops.a_list_that_maps_nothing_leaves_the_shared_copy")
def test_a_list_that_maps_nothing_leaves_the_shared_mapping_and_its_time(
    workspace: tuple[MarketDataRepository, UniverseManifest, Path],
) -> None:
    """A later list of the same tickers writes no mapping though the journal names its companies,
    and neither does a day the journal names with no row behind it: the shared rows stay as they
    were, each known since the list that wrote it."""
    store, manifest, database = workspace

    def shared() -> list[tuple[Any, ...]]:
        world.admit(database, "w1")
        rows = "SELECT * FROM lake.world.provider_symbol ORDER BY ALL"
        return history.store().lake.execute(rows).fetchall()

    before, profile = shared(), manifest.profile
    later = NOW.date() + timedelta(days=3)
    again = replace(profile, manifest_as_of=later)
    store.bootstrap(replace(manifest, profile=again, revision_sha256=fixture_digest("later")))
    assert before and shared() == before
    with store.database.transaction() as connection:
        named = [("listing-aapl", profile.provider, later)]
        record_scope(connection, "reference", profile.market_profile_id, NOW, named)
    assert shared() == before


def _provider_summary(dataset: str, providers: list[str]) -> dict[str, Any]:
    """Read the one bounded summary and check it keeps the complete provider list."""
    [(attrs, body, named_digest)] = history.store().log.read(
        "SELECT attrs, text, text_digest FROM event LEFT JOIN event_text USING (seq)"
        " WHERE type = 'admission' AND subject_id = 'w1'"
        " AND json_extract(attrs, '$.dataset') = ?",
        (dataset,),
    )
    assert body is not None and json.loads(body) == providers
    assert text_digest(body.encode()) == named_digest
    summary = json.loads(attrs)
    assert summary.pop("provider") == {"count": len(providers), "digest": named_digest}
    return summary


def _universe_records_follow_their_rows(
    store: MarketDataRepository,
    manifest: UniverseManifest,
    database: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A universe's records never run ahead of the rows they name: an admission interrupted
    inside its snapshot leaves no manifest version, bootstrap or journal event; a universe's first
    admission takes two snapshots, its intervals after the version that mints its lineage, and a
    later one holds its market batches and intervals in one."""
    from contextlib import contextmanager

    from alphalattice.foundation.market_data_ops.sources.membership import (
        MembershipEvent,
        UniverseBootstrapRecord,
        withdrawal_events,
    )

    profile = manifest.profile.market_profile_id
    port = history.store()
    publish = port.publish
    journal = (
        "SELECT count(*) FROM event WHERE type IN"
        " ('universe.bootstrapped', 'universe.member_added', 'universe.member_removed')"
    )

    def interrupted_at(member_sets: int) -> None:
        """Admit, interrupted at the `member_sets`-th universe member batch."""
        seen = []

        def counted(table: str, *args: Any) -> Any:
            if table == "universe_member":
                seen.append(table)
                if len(seen) == member_sets:
                    raise KeyboardInterrupt
            return publish(table, *args)

        monkeypatch.setattr(port, "publish", counted)
        with pytest.raises(KeyboardInterrupt):
            world.admit(database, "w1")
        monkeypatch.setattr(port, "publish", publish)

    def interrupted_at_its_end(update: Callable[[], None]) -> None:
        """Run `update`, the admission it ends with interrupted once its snapshot's writes are
        all made, before the snapshot commits."""
        admitting, depth = port.admitting, [0]

        @contextmanager
        def ending() -> Iterator[None]:
            depth[0] += 1
            try:
                with admitting():
                    yield
                    if depth[0] == 1:
                        raise KeyboardInterrupt
            finally:
                depth[0] -= 1

        monkeypatch.setattr(port, "admitting", ending)
        with pytest.raises(KeyboardInterrupt):
            update()
        monkeypatch.setattr(port, "admitting", admitting)

    def snapshots(admit: bool) -> int:
        """The catalog snapshots one whole publish takes."""
        (before,) = port.lake.execute("SELECT max(snapshot_id) FROM lake.snapshots()").fetchone()
        assert world.admit(database, "w1") is not None if admit else True
        (count,) = port.lake.execute(
            "SELECT count(*) FROM lake.snapshots() WHERE snapshot_id > ?", [before]
        ).fetchone()
        return count

    record = UniverseBootstrapRecord(
        market_profile_id=profile,
        t0_session=DAYS[1],
        history_start=DAYS[0],
        cohort_listing_ids=("listing-aapl", "listing-msft"),
        cohort_hash="",
        manifest_revision=manifest.revision_sha256,
        candidate_manifest_hash=fixture_digest("1"),
        qualification_policy_hash=fixture_digest("2"),
        feature_input_policy_hash=fixture_digest("3"),
        source_observed_at=NOW - timedelta(days=1),
        admitted_at=NOW,
        panel_snapshot_hash=fixture_digest("4"),
        derivation="FIRST_QUALIFIED_PUBLICATION",
    )
    # its writer's publish, interrupted inside its snapshot, records nothing it names
    interrupted_at_its_end(lambda: store.record_universe_bootstrap(record))
    interrupted_at(2)  # the manifest's member set is staged, the cohort's is not yet committed
    held = (world.universe_lineage("w1", profile), port.log.read(journal)[0][0])
    first = snapshots(admit=True)
    cutoff = int(datetime(2026, 8, 4, tzinfo=UTC).timestamp() * 1_000_000)
    manifest_read = world.load_universe_manifest(manifest.manifest_id, cutoff, workspace_id="w1")
    bootstrap_read = world.universe_bootstrap(profile, cutoff, workspace_id="w1")
    recorded = port.log.read(journal)[0][0]
    event = (
        MembershipEvent(
            market_profile_id=profile,
            sequence=1,
            listing_id="listing-msft",
            kind="EXIT",
            effective_session=DAYS[2],
            observed_at=datetime(2026, 7, 28, 15, tzinfo=UTC),
            decided_at=datetime(2026, 7, 28, 16, tzinfo=UTC),
            authority="fixture",
            reference_hash=fixture_digest("5"),
            manifest_revision=manifest.revision_sha256,
        ),
    )
    writer = MarketDataRepository(store.workspace)

    def update() -> None:  # new bars and a member's exit, admitted together at the update's end
        with writer.writing():
            bars(writer, manifest, (NEW,), 102.0, 1)
            writer.append_membership_events(event)

    # the universe is known: its intervals are written inside the update's one snapshot
    interrupted_at_its_end(update)
    after_interruption = port.log.read(journal)[0][0]
    later = snapshots(admit=True)
    assert held == (None, 0)
    assert (first, later) == (2, 1)
    assert manifest_read == store.load_universe_manifest(manifest.manifest_id)
    assert bootstrap_read == store.universe_bootstrap(profile)
    assert after_interruption == recorded
    assert port.log.read(journal)[0][0] == recorded + 1
    world.publish_pending(database, "w1")
    with store._connect(read_only=True) as connection:
        manifests = market_snapshots.pending_table(database, "universe_manifest")
        members = market_snapshots.pending_table(database, "universe_manifest_listing")
        remaining = connection.execute(
            "SELECT (SELECT count(*) FROM universe_bootstrap),"
            f" (SELECT count(*) FROM universe_membership_event),"
            f" (SELECT count(*) FROM {manifests}), (SELECT count(*) FROM {members})"
        ).fetchone()
        members_first = connection.execute(
            "SELECT listing_id FROM universe_manifest_listing WHERE manifest_id = ?"
            " ORDER BY listing_id",
            [manifest.manifest_id],
        ).fetchall()
        assert members_first == sorted((item.listing_id,) for item in manifest.listings), (
            "the initial membership read must bind the published manifest"
        )
        assert connection.execute(
            "SELECT listing_count FROM universe_manifest WHERE manifest_id = ?",
            [manifest.manifest_id],
        ).fetchone() == (len(manifest.listings),)
    assert remaining == (0, 0, 0, 0)
    shapes: list[str] = []

    def shape_read(handle: WorkspaceConnection, statement: str, **kwargs: Any) -> Any:
        if "LIMIT 0" in statement:
            shapes.append(statement)
        return handle.query(statement, **kwargs)

    count = "SELECT count(*) FROM universe_manifest"
    with store._connect() as earlier:
        assert earlier.execute(count).fetchone() == (1,)
        with monkeypatch.context() as again, store._connect() as later:
            # neither writer's own views ask for the file's shape again
            later.execute("CREATE TEMP VIEW its_own AS SELECT 1 AS x")
            again.setattr(WorkspaceConnection, "sql", shape_read, raising=False)
            assert later.execute(count).fetchone() == (1,)
    assert shapes == []
    with store._connect() as connection:
        connection.begin()
        assert (
            connection.execute(
                "SELECT view_name FROM duckdb_views() WHERE temporary AND view_name = ?",
                ["universe_manifest"],
            ).fetchone()
            is None
        )
        query = "SELECT listing_count FROM universe_manifest WHERE manifest_id = ?"
        assert connection.execute(query, [manifest.manifest_id]).fetchone() == (
            len(manifest.listings),
        )
        connection.rollback()
        assert connection.execute(query, [manifest.manifest_id]).fetchone() == (
            len(manifest.listings),
        )
    assert store.universe_bootstrap(profile) == record
    assert store.membership_events(profile) == event
    root = database.parent.parent
    moved = MarketDataRepository(root / "moved")
    release_workspace_database(database)
    shutil.copyfile(database, moved.path)
    reentry = replace(
        event[0],
        sequence=2,
        kind="ENTRY",
        effective_session=NEW,
        observed_at=datetime(2026, 7, 30, 15, tzinfo=UTC),
        decided_at=datetime(2026, 7, 30, 16, tzinfo=UTC),
        event_hash="",
    )
    statements: list[str] = []
    identity = world.universe_lineage("w1", profile)
    with port.log.reading() as log:
        log.set_trace_callback(statements.append)
    try:
        with writer.writing():
            writer.append_membership_events((reentry,))
    finally:
        with port.log.reading() as log:
            log.set_trace_callback(None)
    # the append and the publication's admission each read the journal once; retiring the
    # stage reads none of it
    journal_reads = [
        sql
        for sql in statements
        if sql.startswith(
            "SELECT type, occurred_us, attrs FROM event WHERE subject_kind = 'universe'"
        )
    ]
    assert len(journal_reads) == 2 and all(str(identity) in sql for sql in journal_reads)
    with writer.writing():
        assert writer.membership_events(profile) == (*event, reentry)
        assert store.universe_bootstrap(profile) == record
    assert world.membership_events(profile, workspace_id="w1") == (*event, reentry)
    # one profile's pending sequence 2 and another's pending sequence 1 read only their own
    # events: this profile's settled sequence 1 is not read for the other's pending 1
    lineages = {profile: world.universe_lineage("w1", profile), "other": "no-such-lineage"}
    elsewhere = replace(event[0], market_profile_id="other", event_hash="")
    pending = {profile: (reentry,), "other": (elsewhere,)}
    assert set(world._settled_membership(lineages, pending)) == {(profile, 2)}
    with store._connect(read_only=True) as connection:
        assert connection.execute("SELECT count(*) FROM universe_membership_event").fetchone() == (
            0,
        )
    backups = WorkspaceBackups(store.workspace, workspace_id="w1", root=root / "backups")
    generation = backups.create(reason="REQUEST")
    restored = root / "restored"
    backups.restore(restored, generation_hash=generation.generation_hash)
    held = restored / "held-state" / "market"
    assert pq.read_table(held / "universe_bootstrap.parquet")["record_hash"].to_pylist() == [
        record.record_hash
    ]
    assert sorted(
        pq.read_table(held / "universe_membership_event.parquet")["event_hash"].to_pylist()
    ) == sorted((event[0].event_hash, reentry.event_hash))
    # An update cancelled before its Panel takes both changes back: the interval the exit had
    # closed is open again, the one the re-entry opened never stood, and a read as of before
    # the cancel still sees what was known then.
    cancelled = datetime(2026, 8, 3, 23, tzinfo=UTC)
    withdrawn = withdrawal_events(
        (*event, reentry),
        recorded={event[0].event_hash, reentry.event_hash},
        observed_at=cancelled,
    )
    writer.append_membership_events(withdrawn)
    assert store.membership_events(profile) == (*event, reentry, *withdrawn)
    intervals = (
        "SELECT valid_from, valid_to FROM universe_member_asof(?) WHERE universe_id = ?"
        " AND listing_id = ? ORDER BY valid_from"
    )
    known = int(cancelled.timestamp() * 1_000_000)
    seen = [
        port.lake.execute(intervals, (at, identity, world.world_listing("listing-msft"))).fetchall()
        for at in (known - 1, known)
    ]
    assert seen == [[(DAYS[0], DAYS[2]), (NEW, None)], [(DAYS[0], None)]]
    held = store.membership_schedule(profile, sessions=(*DAYS, NEW), fallback_listing_ids=())
    assert held.union == held.members(NEW) == ("listing-aapl", "listing-msft")
    assert (len(held.epochs), held.journal_sequence) == (1, 0)
    history.release_history()
    history.open_history("w2", "moved", moved.workspace, root=root / "other")
    assert world.carry_workspace(root / "data", moved.path) > 0
    assert world.carry_workspace(root / "data", moved.path) == 0
    assert moved.universe_bootstrap(profile) == record
    assert moved.membership_events(profile) == event
    assert moved.load_universe_manifest(manifest.manifest_id) == manifest_read
    world.publish_pending(moved.path, "w2")
    assert moved.universe_bootstrap(profile) == record
    assert moved.membership_events(profile) == event


@pytest.mark.proves("market_data_ops.a_reverted_mapping_is_admitted_again")
def test_a_mapping_reverted_after_an_admission_that_took_none_of_it_is_admitted_again(
    workspace: tuple[MarketDataRepository, UniverseManifest, Path],
) -> None:
    """An admission whose rebuilt mappings are unchanged takes none of them; a mapping's change and
    its reversal after it are each admitted, so world's newest version is the reverted one."""
    store, manifest, database = workspace
    world.admit(database, "w1")
    bars(store, manifest, (NEW,), 102.0, 1)  # the bars move, the mappings do not
    world.admit(database, "w1")
    port = history.store()
    fixture = port.log.require_lineage("provider", "fixture")
    states = []
    for state in ("DELISTED", "ACTIVE"):
        with store._connect() as connection:
            connection.execute(
                "UPDATE provider_symbol_mapping SET lifecycle_state = ?"
                " WHERE provider = 'fixture' AND listing_id = 'listing-aapl'",
                [state],
            )
        world.admit(database, "w1")
        states.append(
            port.lake.execute(
                f"SELECT p.lifecycle_state FROM {CURRENT.format('provider_symbol')} p"
                " WHERE p.provider_id = ? AND p.listing_id = ?",
                [fixture, world.world_listing("listing-aapl")],
            ).fetchall()
        )
    assert states == [[("DELISTED",)], [("ACTIVE",)]]


def _workspaces_admitted_at_once_take_turns(store: MarketDataRepository, database: Path) -> None:
    """A writer's attached rows have one name on the store's one connection: two workspaces'
    writers, each at its market tables and its sectors, wait for one another. Each runs inside a
    Task, which fails on a cursor or a statement it leaves open."""
    said = company_sectors.Answer("listing-aapl", "Technology", None, "AAPL", "payload", "evidence")
    release_workspace_database(database)
    second = database.parent.parent / "second"
    second.mkdir()
    shutil.copy2(database, second / database.name)
    history.workspace_on_log(second, "second", workspace_id="w2", root=history.store().root)
    files = {"w1": database, "w2": second / database.name}
    together = Barrier(len(files))

    def admit(workspace_id: str) -> tuple[Any, Any]:
        lease = ResourceLease(uuid.uuid4(), ResourceAmounts(cpu=1))
        with use_resource_lease(lease), task_resource_lifetime(strict=True):
            together.wait()
            market = world.admit(files[workspace_id], workspace_id)
            named = company_sectors.tell(
                files[workspace_id], "fixture", [said], said_at=NOW, from_session={}
            )
            read = company_sectors.at(files[workspace_id], [said.listing_id], [world_reads.LATEST])
            finish_task_resources(succeeded=True)
        assert read[world_reads.LATEST].current == {"listing-aapl": "Technology"}
        return market, named

    with ThreadPoolExecutor(len(files)) as writers:
        done = dict(zip(files, writers.map(admit, files), strict=True))
    taken = [market["rows"].get("raw_bar", 0) for market, _ in done.values()]
    assert sorted(taken) == [0, len(DAYS) * len(SYMBOLS)]  # the same rows, held once
    assert len({str(named) for _, named in done.values()}) == 1  # one answer, held once


@pytest.mark.proves("market_data_ops.world_holds_the_workspace_market_tables")
@pytest.mark.parametrize(
    ("focus", "workspace"),
    [
        pytest.param("identity", "written", id="identity"),
        pytest.param("workspace", "written", id="workspace"),
        pytest.param("lineage", "written", id="lineage"),
        pytest.param("providers", "written", id="providers"),
        pytest.param("publication", "written", id="publication"),
        pytest.param("absent-file", "written", id="absent-file"),
        pytest.param("resent", "written", id="resent"),
        pytest.param("delta-between-reads", "written", id="delta-between-reads"),
        pytest.param("reference-same-parent", "written", id="reference-same-parent"),
        pytest.param("reference-later-membership", "written", id="reference-later-membership"),
        pytest.param("qualified-membership-returns", "written", id="qualified-membership-returns"),
        pytest.param("delta-revisions", "published", id="delta-revisions"),
        pytest.param("delta-own-times", "published", id="delta-own-times"),
        pytest.param("two-writers", "written", id="two-writers"),
        pytest.param("index-freshness", "written", id="index-freshness"),
        pytest.param("legacy-index-freshness", "written", id="legacy-index-freshness"),
        pytest.param("legacy-confirmed-roster", "written", id="legacy-confirmed-roster"),
        pytest.param("legacy-newer-read", "written", id="legacy-newer-read"),
        pytest.param("delta-bar", "published", id="delta-bar"),
        pytest.param("delta-action", "published", id="delta-action"),
        pytest.param("clearing-correction", "written", id="clearing-correction"),
    ],
    indirect=["workspace"],
)
def test_a_workspace_open_admits_its_market_tables_once_and_a_correction_from_its_admission(
    workspace: tuple[MarketDataRepository, UniverseManifest, Path],
    monkeypatch: pytest.MonkeyPatch,
    focus: str,
    tmp_path: Path,
) -> None:
    """A workspace open admits its market tables into world once, equal row for row, and a
    later correction is seen only from its admission."""
    store, manifest, database = workspace
    if focus == "clearing-correction":
        _frozen_clearing_calendar_keeps_its_sessions()
        return
    if focus in {
        "index-freshness",
        "legacy-index-freshness",
        "legacy-confirmed-roster",
        "legacy-newer-read",
    }:
        _world_publishes_each_index_against_its_own_observation(
            database, monkeypatch, tmp_path, focus
        )
        return
    if focus in {"reference-same-parent", "reference-later-membership"}:
        _market_reference_reuses_one_manifest(
            store, manifest, membership_changes=focus == "reference-later-membership"
        )
        return
    if focus == "two-writers":
        _workspaces_admitted_at_once_take_turns(store, database)
        return
    if focus == "qualified-membership-returns":
        ids = tuple(listing.listing_id for listing in manifest.listings)
        observations = ((0, ids), (2, ids[:-1]), (4, ids))
        versions = []
        for days_later, eligible in observations:
            observed = NOW.date() + timedelta(days=days_later)
            acquisition = replace(
                manifest, profile=replace(manifest.profile, manifest_as_of=observed)
            )
            qualified = build_quality_filtered_research_manifest(
                acquisition, eligible_listing_ids=eligible
            )
            try:
                store.bootstrap(qualified)
                world.admit_universe_manifest(qualified, "w1")
            except ValueError as error:
                raise AssertionError(
                    f"World refused the membership on {observed}: {error}"
                ) from error
            versions.append(qualified)
        assert len({qualified.revision_sha256 for qualified in versions}) == len(observations)
        cutoff = int((NOW + timedelta(days=5)).timestamp() * 1_000_000)
        for qualified in versions:
            assert store.load_universe_manifest(qualified.manifest_id) == qualified
            assert (
                world.load_universe_manifest_revision(
                    qualified.revision_sha256, cutoff, workspace_id="w1"
                )
                == qualified
            )
        return
    if focus == "providers":
        providers = [f"development-alias-{index:02d}-" + "a" * 225 for index in range(17)]
        with store.database.transaction() as connection:
            listing, symbol, start, end, state = connection.execute(
                "SELECT listing_id, provider_symbol, effective_from, effective_to, lifecycle_state"
                " FROM provider_symbol_mapping WHERE provider = 'fixture'"
                " ORDER BY listing_id LIMIT 1"
            ).fetchone()
            connection.executemany(
                "INSERT INTO provider_symbol_mapping VALUES (?, ?, ?, ?, ?, ?)",
                [(listing, provider, symbol, start, end, state) for provider in providers],
            )
        try:
            admitted = world.admit(database, "w1")
        except sqlite3.IntegrityError as error:
            if "length(attrs) <= 4096" not in str(error):
                raise
            pytest.fail(f"the market summary exceeded the attrs limit: {error}")
        assert admitted is not None
        summary = _provider_summary("market", sorted([*providers, "fixture"]))
        assert summary["journal"] is not None  # the journal it took through, which it left
        results = {key: summary[key] for key in ("rows", "dropped", "rewritten") if key in summary}
        assert results == admitted
        assert world.admit(database, "w1") == {"rows": {}}
        return
    if focus == "resent":
        _a_series_sent_again_unchanged_is_no_delta(store, manifest)
        return
    if focus == "delta-between-reads":
        _a_publish_between_a_watermarks_reads_changes_no_read(store, manifest, monkeypatch)
        return
    if focus in {"delta-bar", "delta-action"}:
        _a_publish_copies_only_what_each_write_appended(
            store, manifest, monkeypatch, focus.removeprefix("delta-")
        )
        return
    if focus == "delta-own-times":
        _writes_before_one_publish_are_each_known_at_their_own_time(store, manifest, monkeypatch)
        return
    if focus == "delta-revisions":
        _each_write_of_one_update_moves_the_writers_revision(store, manifest, monkeypatch)
        return
    if focus == "publication":
        _universe_records_follow_their_rows(store, manifest, database, monkeypatch)
        return
    if focus == "absent-file":  # an update that ends before its file exists published nothing
        absent = tmp_path / "unmade" / "market-data.duckdb"
        with world_reads.writing(
            absent, lambda _: pytest.fail("a file that does not exist was published")
        ):
            pass
        assert not absent.exists()
        return
    if focus == "identity":
        from alphalattice.control.product_host.composition import first_start
        from alphalattice.control.workspace_runtime.database import (
            WorkspaceConnection,
            open_workspace_database,
        )

        # The market family refuses an earlier release's market tables and holds nothing else.
        assert "market-data" in [make().name for make in first_start.FAMILIES]
        # A current workspace's format check opens no snapshot, which binds every market read.
        with monkeypatch.context() as unbound:
            unbound.setattr(
                WorkspaceConnection,
                "snapshot",
                lambda *_: pytest.fail("the format check opened a snapshot"),
            )
            assert earlier_form(store) is None
        # A Host killed before its first table left the file alone, which no release wrote.
        stopped = MarketDataRepository(tmp_path / "stopped")
        open_workspace_database(stopped.path, read_only=False).close()
        assert earlier_form(stopped) is None
        with store.database.transaction() as connection:
            connection.execute("COMMENT ON TABLE market_profile IS NULL")
        assert earlier_form(store) == BEFORE_THE_LAKE
    first = world.admit(database, "w1")
    again = world.admit(database, "w1")
    lake = history.store().lake
    assert lake.execute(
        "SELECT count(*) FROM lake.world.session WHERE known_asof <= make_timestamptz(0)"
    ).fetchall() == [(first["rows"]["session"],)]
    assert lake.execute(
        "SELECT calendar_origin, calendar_version, count(*) FROM lake.world.session"
        " WHERE known_at IS NULL AND source_observed_at IS NULL AND isinf(known_asof)"
        " GROUP BY ALL"
    ).fetchall() == [
        ("exchange_calendars", version("exchange-calendars"), first["rows"]["session"])
    ]
    parts = history.store().log.read(
        "SELECT parts FROM admission WHERE dataset = 'session' ORDER BY admission_seq DESC LIMIT 1"
    )[0][0]
    assert json.loads(parts) == [
        {"part": "all", "min_known_asof_us": -(1 << 63), "max_known_asof_us": -(1 << 63)}
    ]
    if focus == "lineage":
        # The same correction has the same original key in two workspaces, even when
        # each workspace observed it on a different day. Its log lineage must survive.
        second = database.parent.parent / "second"
        second.mkdir()
        shutil.copy2(database, second / database.name)
        other = MarketDataRepository(second)
        history.workspace_on_log(second, "second", workspace_id="w2", root=history.store().root)
        originals = {}
        for workspace_id, repository, offset in (("w1", store, 1), ("w2", other, 2)):
            audit_one(
                repository,
                manifest,
                listing_id="listing-aapl",
                provider="fixture",
                actions=(
                    CorporateActionEvent(
                        "listing-aapl", "fixture", DAYS[2], "CASH_DIVIDEND", None, 0.75
                    ),
                ),
                adjusted_closes=tuple(
                    ProviderAdjustedClosePoint("listing-aapl", "fixture", day, 100.5)
                    for day in DAYS
                ),
                history_start=DAYS[0],
                history_end=DAYS[-1],
                observed_at=NOW + timedelta(days=offset),
            )
            world.admit(repository.path, workspace_id)
            with repository._connect(read_only=True) as connection:
                originals[workspace_id] = connection.execute(
                    "SELECT revision_id, epoch_us(observed_at) FROM corporate_action_revision"
                    " ORDER BY revision_id"
                ).fetchall()
        assert [row[0] for row in originals["w1"]] == [row[0] for row in originals["w2"]]
        logged = history.store().log.read(
            "SELECT workspace_id, subject_id, occurred_us FROM event"
            " WHERE type = 'market.action_revision' ORDER BY workspace_id, subject_id"
        )
        assert [tuple(row) for row in logged] == [
            (workspace_id, key, observed)
            for workspace_id, rows in originals.items()
            for key, observed in rows
        ]
        for repository in (store, other):
            for instant in (NOW + timedelta(days=1, hours=12), NOW + timedelta(days=2)):
                cutoff = world_reads.cutoff(instant)
                with repository._connect(read_only=True) as connection:
                    expected = connection.execute(
                        "SELECT revision_id, epoch_us(observed_at) FROM corporate_action_revision"
                        " WHERE epoch_us(observed_at) <= ? ORDER BY revision_id",
                        [cutoff],
                    ).fetchall()
                with repository.market_reads(cutoff_us=cutoff) as (cursor, tables):
                    assert tables != world_reads.WORKSPACE
                    assert (
                        cursor.execute(
                            "SELECT revision_id, epoch_us(observed_at)"
                            f" FROM {tables['action_revisions']} ORDER BY revision_id"
                        ).fetchall()
                        == expected
                    )
            # Once both observations are known, each current audit uses its own journal.
            # A past world read must not be compared with a future corrected current row.
            with repository._connect(read_only=True) as connection:
                expected_hash = repository._action_evidence_hash(
                    connection, listing_id="listing-aapl", provider="fixture"
                )
            with repository.market_reads() as (cursor, tables):
                assert (
                    repository._action_evidence_hash(
                        cursor, listing_id="listing-aapl", provider="fixture", tables=tables
                    )
                    == expected_hash
                )
        assert world.admit(other.path, "w2") == {"rows": {}}
        return
    set_id = world.admit_member_set(("listing-aapl", "listing-msft"), DAYS[1], "fixture")
    assert world.admit_member_set(("listing-msft", "listing-aapl"), DAYS[1], "fixture") == set_id
    start = int(datetime(2026, 7, 28, tzinfo=UTC).timestamp() * 1_000_000)  # its valid date
    members = (
        "SELECT listing_id::VARCHAR, known_at FROM universe_member_asof(?)"
        " WHERE universe_id = ? ORDER BY 1"
    )
    assert lake.execute(members, (start - 1, set_id)).fetchall() == []
    assert lake.execute(members, (start, set_id)).fetchall() == [
        (item, None)
        for item in sorted(world.world_listing(old) for old in ("listing-aapl", "listing-msft"))
    ]
    world.admit_universe_manifest(manifest, "w1")
    manifest_cutoff = int(datetime(2026, 8, 4, tzinfo=UTC).timestamp() * 1_000_000)
    assert world.load_universe_manifest(
        manifest.manifest_id, manifest_cutoff, workspace_id="w1"
    ) == store.load_universe_manifest(manifest.manifest_id)
    from alphalattice.foundation.market_data_ops.sources.membership import UniverseBootstrapRecord

    bootstrap = UniverseBootstrapRecord(
        market_profile_id=manifest.profile.market_profile_id,
        t0_session=DAYS[1],
        history_start=DAYS[0],
        cohort_listing_ids=("listing-aapl", "listing-msft"),
        cohort_hash="",
        manifest_revision=manifest.revision_sha256,
        candidate_manifest_hash=fixture_digest("1"),
        qualification_policy_hash=fixture_digest("2"),
        feature_input_policy_hash=fixture_digest("3"),
        source_observed_at=NOW - timedelta(days=1),
        admitted_at=NOW,
        panel_snapshot_hash=fixture_digest("4"),
        derivation="FIRST_QUALIFIED_PUBLICATION",
    )
    store.record_universe_bootstrap(bootstrap)
    world.admit_universe_bootstrap(bootstrap, "fixture", "w1")
    assert world.universe_bootstrap(
        manifest.profile.market_profile_id, manifest_cutoff, workspace_id="w1"
    ) == store.universe_bootstrap(manifest.profile.market_profile_id)
    from alphalattice.foundation.market_data_ops.sources.membership import MembershipEvent

    event = MembershipEvent(
        market_profile_id=manifest.profile.market_profile_id,
        sequence=1,
        listing_id="listing-msft",
        kind="EXIT",
        effective_session=DAYS[2],
        observed_at=datetime(2026, 7, 28, 15, tzinfo=UTC),
        decided_at=datetime(2026, 7, 28, 16, tzinfo=UTC),
        authority="fixture",
        reference_hash=fixture_digest("5"),
        manifest_revision=manifest.revision_sha256,
    )
    MarketDataRepository(store.workspace).append_membership_events((event,))
    assert world.membership_events(
        manifest.profile.market_profile_id, workspace_id="w1"
    ) == store.membership_events(manifest.profile.market_profile_id)
    live = world.universe_lineage("w1", manifest.profile.market_profile_id)
    exit_start = int(datetime(2026, 7, 29, tzinfo=UTC).timestamp() * 1_000_000)
    interval = (
        "SELECT valid_to FROM universe_member_asof(?) WHERE universe_id = ? AND listing_id = ?"
    )
    assert lake.execute(
        interval, (exit_start - 1, live, world.world_listing("listing-msft"))
    ).fetchone() == (None,)
    assert lake.execute(
        interval, (exit_start, live, world.world_listing("listing-msft"))
    ).fetchone() == (DAYS[2],)
    old_schedule = store.membership_schedule(
        manifest.profile.market_profile_id, sessions=DAYS, fallback_listing_ids=()
    )
    new_schedule = world.membership_schedule(
        manifest.profile.market_profile_id, DAYS, (), manifest_cutoff, workspace_id="w1"
    )
    assert new_schedule == old_schedule
    selected = MarketDataRepository(store.workspace, cutoff_us=manifest_cutoff)
    with selected._universe_reads() as connection:
        assert connection is not None
    assert selected.load_universe_manifest(manifest.manifest_id) == store.load_universe_manifest(
        manifest.manifest_id
    )
    assert selected.load_universe_manifest_revision(
        manifest.revision_sha256
    ) == store.load_universe_manifest_revision(manifest.revision_sha256)
    assert selected.universe_bootstrap(manifest.profile.market_profile_id) == bootstrap
    assert selected.membership_events(manifest.profile.market_profile_id) == (event,)
    assert (
        selected.membership_schedule(
            manifest.profile.market_profile_id, sessions=DAYS, fallback_listing_ids=()
        )
        == old_schedule
    )
    lake.execute(f"ATTACH '{database.as_posix()}' AS old (READ_ONLY)")
    lake.execute("CREATE TEMP TABLE ids (old VARCHAR, new UUID)")
    for old in ("listing-aapl", "listing-msft"):
        lake.execute("INSERT INTO ids VALUES (?, ?)", (old, world.world_listing(old)))
    log = history.store().log
    names = {"fixture": "fixture", "old_id": world.LISTING_ALIAS, "display": world.DISPLAY_ALIAS}
    providers = {key: log.require_lineage("provider", name) for key, name in names.items()}
    differ = {
        name: lake.execute(
            f"SELECT (SELECT count(*) FROM (({new}) EXCEPT ALL ({old}))),"
            f" (SELECT count(*) FROM (({old}) EXCEPT ALL ({new}))), (SELECT count(*) FROM ({new}))"
        ).fetchone()
        for name, (sql, old) in SAME.items()
        for new in (sql.format_map(providers),)
    }
    lake.execute("DETACH old")
    # the last day corrected, and a new one: its writer's update publishes them at its end
    bars(store, manifest, (DAYS[-1], NEW), 103.0, 1)
    corrected = json.loads(
        history.store().log.read(
            "SELECT json_extract(attrs, '$.rows') FROM event WHERE type = 'admission'"
            " AND json_extract(attrs, '$.dataset') = 'market' ORDER BY seq DESC LIMIT 1"
        )[0][0]
    )
    known = world_reads.cutoff(NOW + timedelta(days=1))  # when its writer observed the correction
    read = "SELECT list(close ORDER BY session_date) FROM raw_bar_asof(?) WHERE listing_id = ?"
    aapl = world.world_listing("listing-aapl")
    seen = [lake.execute(read, (cutoff, aapl)).fetchone()[0] for cutoff in (known - 1, known)]
    assert first == {
        "rows": {"session": 14, "listing": 2, "provider_symbol": 6, "raw_bar": 8}
        | {"corporate_action": 1, "series_revision": 1}
    }
    assert again == {"rows": {}}
    assert differ == {"raw_bar": (0, 0, 8), "corporate_action": (0, 0, 1)} | {
        "listing": (0, 0, 2),
        "provider_symbol": (0, 0, 2),
    }
    assert corrected == {"raw_bar": 4}
    assert seen == [[101.0] * 4 + [103.0], [101.0] * 3 + [103.0] * 2]
    entry_day = date(2026, 8, 4)
    entry = replace(
        event,
        sequence=2,
        kind="ENTRY",
        effective_session=entry_day,
        observed_at=NOW + timedelta(minutes=30),
        decided_at=NOW + timedelta(hours=1),
        reference_hash=fixture_digest("6"),
        event_hash="",
    )
    MarketDataRepository(store.workspace).append_membership_events((entry,))
    entry_close = int(datetime(2026, 8, 4, 20, tzinfo=UTC).timestamp() * 1_000_000)
    early = MarketDataRepository(store.workspace, cutoff_us=entry_close - 1)
    late = MarketDataRepository(store.workspace, cutoff_us=entry_close)
    for reader, expected in ((early, ("listing-aapl",)), (late, ("listing-aapl", "listing-msft"))):
        assert (
            reader.membership_schedule(
                manifest.profile.market_profile_id, sessions=(entry_day,), fallback_listing_ids=()
            ).members(entry_day)
            == expected
        )
    old_schedule = store.membership_schedule(
        manifest.profile.market_profile_id, sessions=DAYS, fallback_listing_ids=()
    )
    # A different workspace owns a different bootstrap even when both use the same profile.
    other = MarketDataRepository(tmp_path / "other-universe")
    root = history.store().root
    history.workspace_on_log(other.workspace, "other", workspace_id="w-universe2", root=root)
    other.bootstrap(manifest)
    next_selection = NOW + timedelta(days=1)
    other_days = (
        (*DAYS, NEW, NOW.date(), next_selection.date()) if focus == "workspace" else (*DAYS, NEW)
    )
    bars(other, manifest, other_days, 101.0, 0)
    audit_one(
        other,
        manifest,
        listing_id="listing-aapl",
        provider="fixture",
        actions=(
            CorporateActionEvent("listing-aapl", "fixture", DAYS[2], "CASH_DIVIDEND", None, 0.5),
        ),
        adjusted_closes=tuple(
            ProviderAdjustedClosePoint("listing-aapl", "fixture", d, 100.5) for d in DAYS
        ),
        history_start=DAYS[0],
        history_end=DAYS[-1],
        observed_at=NOW,
    )
    other_bootstrap = replace(
        bootstrap,
        cohort_listing_ids=("listing-aapl",),
        cohort_hash="",
        admitted_at=NOW + timedelta(seconds=1),
        record_hash="",
    )
    other.record_universe_bootstrap(other_bootstrap)
    if focus == "workspace":
        late_exit = replace(
            event,
            listing_id="listing-aapl",
            observed_at=datetime(2026, 7, 29, 19, tzinfo=UTC),
            decided_at=datetime(2026, 7, 29, 21, tzinfo=UTC),
            event_hash="",
        )
        late_entry = replace(
            late_exit,
            sequence=2,
            kind="ENTRY",
            effective_session=DAYS[3],
            observed_at=datetime(2026, 7, 30, 19, tzinfo=UTC),
            decided_at=datetime(2026, 7, 30, 21, tzinfo=UTC),
            event_hash="",
        )
        new_listing = replace(
            late_entry,
            sequence=3,
            listing_id="listing-msft",
            effective_session=NOW.date(),
            decided_at=NOW + timedelta(hours=1),
            event_hash="",
        )
        other.append_membership_events((late_exit, late_entry, new_listing))
    history.open_history("w-universe2", "other", other.workspace, root=tmp_path / "data")
    try:
        world.admit(other.path, "w-universe2")
        other_world = MarketDataRepository(other.workspace, cutoff_us=manifest_cutoff)
        with other_world._universe_reads() as source:
            assert source is not None and source[1] == "w-universe2"
        with selected._universe_reads() as source:
            assert source is not None and source[1] == "w1"
        assert other_world.universe_bootstrap(manifest.profile.market_profile_id) == other_bootstrap
        if focus == "identity":
            assert other_world.membership_schedule(
                manifest.profile.market_profile_id, sessions=DAYS, fallback_listing_ids=()
            ) == other.membership_schedule(
                manifest.profile.market_profile_id, sessions=DAYS, fallback_listing_ids=()
            )
        assert selected.universe_bootstrap(manifest.profile.market_profile_id) == bootstrap
        assert (
            selected.membership_schedule(
                manifest.profile.market_profile_id, sessions=DAYS, fallback_listing_ids=()
            )
            == old_schedule
        )
        assert world.universe_lineage(
            "w1", manifest.profile.market_profile_id
        ) != world.universe_lineage("w-universe2", manifest.profile.market_profile_id)
        if focus == "workspace":
            # A decision after the effective close cannot change that session's historical read.
            profile = manifest.profile.market_profile_id
            admission = world_reads.cutoff(other_bootstrap.admitted_at)
            assert (
                world.universe_bootstrap(profile, admission - 1, workspace_id="w-universe2") is None
            )
            assert world.universe_bootstrap(profile, admission, workspace_id="w-universe2") == (
                other_bootstrap
            )
            decision = world_reads.cutoff(new_listing.decided_at)
            for cutoff, sequence, admitted in (
                (decision - 1, 2, ("listing-aapl",)),
                (decision, 3, ("listing-aapl", "listing-msft")),
            ):
                schedule = world.membership_schedule(
                    profile, (DAYS[2], DAYS[3], NEW), (), cutoff, workspace_id="w-universe2"
                )
                assert schedule.members(DAYS[2]) == ("listing-aapl",)
                assert schedule.members(DAYS[3]) == ()
                assert schedule.members(NEW) == ("listing-aapl",)
                assert schedule.journal_sequence == sequence
                assert schedule.admitted_listing_ids == admitted
            later = world.membership_schedule(
                profile,
                (NOW.date(), next_selection.date()),
                (),
                world_reads.cutoff(next_selection),
                workspace_id="w-universe2",
            )
            assert later.members(NOW.date()) == ("listing-aapl",)
            assert later.members(next_selection.date()) == ("listing-aapl", "listing-msft")
    finally:
        history.release_history()
    with store._connect(read_only=True) as connection:
        own = market_snapshots.pending_table(database, "bar_revision")
        assert connection.execute(f"SELECT count(*) FROM {own}").fetchone()[0] == 0
        revisions = connection.sql("FROM bar_revision ORDER BY revision_id").to_arrow_table()
        (cutoff,) = connection.execute(
            "SELECT min(epoch_us(observed_at)) FROM bar_revision"
        ).fetchone()
    original = {
        row["revision_id"]: {
            name: value.isoformat() if isinstance(value, date) else value
            for name, value in row.items()
            if name != "reapplied_seq"  # The workspace writer's private occurrence marker.
        }
        for row in revisions.to_pylist()
    }
    logged = history.store().log.read(
        "SELECT subject_id, attrs, occurred_us FROM event WHERE type = 'market.bar_revision'"
    )
    assert {key: json.loads(attrs) for key, attrs, _at in logged} == original
    assert [at for _key, _attrs, at in logged] == [cutoff, cutoff]
    history.flush()
    before = world_reads.revisions("bar_revision", cutoff - 1, workspace_id="w1")
    at = world_reads.revisions("bar_revision", cutoff, workspace_id="w1")
    with store.market_reads(cutoff_us=cutoff) as (cursor, _tables):
        assert cursor.execute(f"SELECT count(*) FROM {before}").fetchone()[0] == 0
        assert cursor.execute(f"SELECT count(*) FROM {at}").fetchone()[0] == 2
    assert world.admit(database, "w1") == {"rows": {}}
    assert (
        history.store().log.read("SELECT count(*) FROM event WHERE type = 'market.bar_revision'")[
            0
        ][0]
        == 2
    )

    port = history.store()
    if focus == "identity":
        # Later world aliases cannot alter the old manifest's frozen listing facts.
        for provider, symbol in ((world.DISPLAY_ALIAS, "AAPL-NEW"), ("fixture", "AAPL.NEW")):
            with stage(
                port.root,
                "provider_symbol",
                port.log.require_lineage("provider", provider),
                world._arrow([{"listing_id": aapl, "symbol": symbol, "valid_from": DAYS[3]}]),
            ) as staged:
                port.commit(staged)
        assert (
            world.load_universe_manifest(
                manifest.manifest_id, world_reads.LATEST, workspace_id="w1"
            )
            == manifest
        )
    if focus == "workspace":
        import pyarrow as pa

        from alphalattice.foundation.data_layer.log import uuid7

        calendar = port.log.require_lineage("provider", world.CALENDARS)
        market = lake.execute(
            "SELECT market_id FROM lake.world.market WHERE mic = 'XNAS'"
        ).fetchall()[0][0]
        recorded = datetime(2026, 8, 30, 12, tzinfo=UTC)
        batch = pa.table(
            {
                "market_id": [str(market)],
                "session_date": [date(2026, 8, 31)],
                "close_utc": [datetime(2026, 8, 31, 20, tzinfo=UTC)],
                "half_day": [False],
                "calendar_origin": ["exchange_calendars"],
                "calendar_version": [version("exchange-calendars")],
                "source_observed_at": [recorded],
            }
        )
        with stage(port.root, "session", calendar, batch) as staged:
            port.commit(staged)
        assert lake.execute(
            "SELECT known_at, known_asof FROM lake.world.session"
            " WHERE market_id = ? AND session_date = ?",
            [market, date(2026, 8, 31)],
        ).fetchall() == [(recorded, recorded)]
        for hour, expected in ((23, ()), (19, ("listing-aapl",))):
            batch = lake.sql(
                "SELECT market_id, session_date, open_utc, ?::TIMESTAMPTZ AS close_utc, half_day"
                " FROM lake.world.session WHERE market_id = ? AND session_date = ?"
                " ORDER BY known_asof DESC LIMIT 1",
                params=[datetime(2026, 7, 29, hour, tzinfo=UTC), market, DAYS[2]],
            ).to_arrow_table()
            with stage(port.root, "session", calendar, batch) as staged:
                port.commit(staged)
            assert other_world.membership_schedule(
                manifest.profile.market_profile_id, sessions=(DAYS[2],), fallback_listing_ids=()
            ).members(DAYS[2]) == ("listing-aapl",)
            current = MarketDataRepository(other_world.workspace, cutoff_us=port.log.clock())
            assert (
                current.membership_schedule(
                    manifest.profile.market_profile_id, sessions=(DAYS[2],), fallback_listing_ids=()
                ).members(DAYS[2])
                == expected
            )
        future_market = uuid7()
        for table, batch in (
            ("market", pa.table({"market_id": [future_market], "mic": ["XNAS"]})),
            (
                "session",
                pa.table(
                    {
                        "market_id": [future_market] * 3,
                        "session_date": [DAYS[2], DAYS[3], NEW],
                        "close_utc": [
                            datetime.combine(day, datetime.min.time(), UTC).replace(hour=23)
                            for day in (DAYS[2], DAYS[3], NEW)
                        ],
                        "half_day": [False] * 3,
                    }
                ),
            ),
            (
                "listing",
                lake.sql(
                    "SELECT listing_id, ?::UUID AS market_id, universe_class, currency,"
                    " issuer_name, first_session, last_session FROM lake.world.listing"
                    " WHERE listing_id = ? ORDER BY known_asof DESC LIMIT 1",
                    params=[future_market, world.world_listing("listing-aapl")],
                ).to_arrow_table(),
            ),
        ):
            with stage(port.root, table, calendar, batch) as staged:
                port.commit(staged)
        schedule = other_world.membership_schedule(
            manifest.profile.market_profile_id,
            sessions=(DAYS[2], DAYS[3], NEW),
            fallback_listing_ids=(),
        )
        assert [schedule.members(day) for day in (DAYS[2], DAYS[3], NEW)] == [
            ("listing-aapl",),
            (),
            ("listing-aapl",),
        ]


def _pages_opened_at_once_each_read_the_store(store: MarketDataRepository) -> None:
    """One connection serves one call at a time: each asker reads on a cursor of its own."""
    asks = 8
    together = Barrier(asks)

    def ask(_: int) -> list[object]:
        together.wait()
        said = []
        for _ in range(25):
            with world._universe_surface() as surface:
                said.append((coverage.written(store), surface.execute("SELECT 1").fetchone()))
        return said

    with ThreadPoolExecutor(asks) as pages:
        said = {one for page in pages.map(ask, range(asks)) for one in page}
    assert said == {(coverage.written(store), (1,))}


def _a_task_that_reads_the_store_leaves_no_cursor_open(manifest: UniverseManifest) -> None:
    """Its first preparation reads the universe and its sectors: a cursor left open there would
    fail the Task at its end, with its work done."""
    revision, latest = manifest.revision_sha256, world_reads.LATEST
    lease = ResourceLease(uuid.uuid4(), ResourceAmounts(cpu=1))
    with use_resource_lease(lease), task_resource_lifetime(strict=True):
        read = world.load_universe_manifest_revision(revision, latest, workspace_id="w1")
        database = MarketDataRepository(history.store().root.parent / "workspace").path
        company_sectors.at(database, ("listing-aapl",), [latest])
        finish_task_resources(succeeded=True)
    assert read.revision_sha256 == revision


def _an_index_holds_who_was_known_on_the_day(until: int) -> None:
    """Apple left it on 08-03, which nobody knew `until` a moment: a day known by then has both,
    and so has one before the first members were seen."""
    now = history.store().log.clock()
    early, joined, left = date(2026, 7, 1), date(2026, 7, 30), date(2026, 8, 3)

    known = world_companies.index_days("SP500", dict.fromkeys((early, joined, left), now))
    before = world_companies.index_days("SP500", {joined: 1, left: until})

    apple, microsoft = (world.world_listing(f"listing-{name}") for name in ("aapl", "msft"))
    both = {apple, microsoft}
    assert known.members == {
        early: both,
        joined: both,
        left: {microsoft},
    }
    assert before.members == {joined: both, left: both}
    assert (known.known_from, known.stood_in) == (joined, 1)
    assert (before.known_from, before.stood_in) == (left, 1), "lived before the store learned it"
    assert known.read_from[early] == (joined, now)
    whole = world_companies.index_days("SP500", {joined: now, left: now})
    none = world_companies.index_days("SP500", {early: now, joined: 1})
    assert (whole.known_from, whole.stood_in) == (None, 0)
    assert (none.known_from, none.stood_in) == (None, 2)
    assert sorted(known.symbols.values()) == ["AAPL", "MSFT"]
    assert world_companies.indexes() == ("SP500",)


def _world_is_told_what_the_workspace_alone_knows(
    store: MarketDataRepository,
    manifest: UniverseManifest,
    database: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Its prices' basis, its companies' names and its index lists, each once until one differs: a
    publish after keeps the names, a company its list dropped has left it that day, a list older
    than the one world took moves none, and a Task that writes them leaves no cursor open."""
    listed: dict[str, Any] = {}
    monkeypatch.setattr(
        WorkspaceReadinessRepository,
        "load",
        lambda _self, _profile: SimpleNamespace(active_candidate_manifest_document=listed),
    )

    def lists(day: str, *symbols: str) -> None:
        instant = f"{day}T12:00:00+00:00"
        source = [{"index": "SP500", "retrieved_at": instant}]
        listed["sources"] = source
        listed["as_of_timestamp"] = instant
        listed["candidates"] = [{"symbol": s, "source_memberships": source} for s in symbols]

    def told() -> tuple[object, ...]:
        with world._universe_surface() as surface:
            names = surface.execute(
                f"SELECT issuer_name FROM {CURRENT.format('listing')} ORDER BY issuer_name"
            ).fetchall()
            members = surface.execute(
                "SELECT issuer_name, valid_from::VARCHAR, valid_to::VARCHAR FROM"
                f" {CURRENT.format('universe_member')} JOIN (SELECT listing_id, issuer_name FROM"
                f" {CURRENT.format('listing')}) USING (listing_id) WHERE universe_id = ?"
                " ORDER BY ALL",
                [history.store().log.require_lineage("universe", "index-list/SP500")],
            ).fetchall()
        return [name for (name,) in names], members

    names = {"AAPL": "Apple", "MSFT": "Microsoft", "ELSEWHERE": "No company of this workspace"}
    lists("2026-07-30", *SYMBOLS)
    lease = ResourceLease(uuid.uuid4(), ResourceAmounts(cpu=1))
    with use_resource_lease(lease), task_resource_lifetime(strict=True):
        world_companies.admit_companies(database, "w1", names)
        finish_task_resources(succeeded=True)
    both = [("Apple", "2026-07-30", None), ("Microsoft", "2026-07-30", None)]
    assert told() == (["Apple", "Microsoft"], both)
    [(spec,)] = history.store().log.read(
        "SELECT spec FROM definition_current WHERE family = 'provider' AND name = 'fixture'"
    )
    assert json.loads(spec)["daily_price_basis"]
    assert world_companies.admit_companies(database, "w1", names) is None

    bars(store, manifest, (NEW,), 107.0, 9)
    assert told()[0] == ["Apple", "Microsoft"], "a publish keeps the names"
    until = history.store().log.clock()
    lists("2026-08-03", "MSFT")
    world_companies.admit_companies(database, "w1", names)
    _an_index_holds_who_was_known_on_the_day(until)
    lists("2026-08-03", "MSFT", "ELSEWHERE")
    newest = world_companies.unlisted(database, "SP500")
    assert newest is not None and world_companies.unlisted(database, "DJIA") is None
    assert (newest.symbols, newest.day) == (("ELSEWHERE",), date(2026, 8, 3))
    left = [("Apple", "2026-07-30", "2026-08-03"), ("Microsoft", "2026-07-30", None)]
    assert told()[1] == left
    lists("2026-07-31", *SYMBOLS)
    world_companies.admit_companies(database, "w1", names | {"AAPL": "Apple Inc"})
    apple = ("Apple Inc", "2026-07-30", "2026-08-03")
    renamed = (["Apple Inc", "Microsoft"], [apple, both[1]])
    assert told() == renamed
    with history.store().writing(), ThreadPoolExecutor(1) as question:  # a publish is under way
        asked = question.submit(
            world_companies.admit_companies, database, "w1", names | {"AAPL": "Later"}
        )
        since = asked.result(timeout=30)["waits_since"]
    assert 0 < since <= history.store().log.clock()
    assert told() == renamed, "a question asked beside another writer writes nothing"

    lists("2026-08-03")  # none of the list's companies has a price here
    world_companies.admit_companies(database, "w1", names | {"AAPL": "Apple Inc"})
    assert told()[1] == [apple, ("Microsoft", "2026-07-30", "2026-08-03")]
    lists("2026-08-03", "MSFT")
    world_companies.admit_companies(database, "w1", names | {"AAPL": "Apple Inc"})
    assert told()[1] == [apple, both[1]]

    names |= {"AAPL": "Apple Inc", "LATE": "Late"}
    with store.database.connect(read_only=False) as held:
        held.execute(
            "INSERT INTO listing SELECT 'listing-late', market_profile_id, 'LATE', mic, NULL"
            " FROM listing WHERE display_symbol = 'AAPL'"
        )
    lists("2026-08-03", "LATE", "MSFT")
    assert world_companies.admit_companies(database, "w1", names) is None, "it has no price yet"
    port = history.store()
    rows = port.lake.sql(
        "SELECT ?::UUID AS listing_id, market_id, currency FROM lake.world.listing"
        " WHERE listing_id = ? LIMIT 1",
        params=[world.world_listing("listing-late"), world.world_listing("listing-aapl")],
    ).to_arrow_table()
    port.publish("listing", port.log.require_lineage("provider", "fixture"), rows)
    world_companies.admit_companies(database, "w1", names)
    late = ("Late", "2026-08-03", None)
    assert told()[1] == [apple, late, both[1]], "its prices came, and it is named and in its list"

    lists("2026-08-03", *SYMBOLS)  # the day's list read again, corrected
    world_companies.admit_companies(database, "w1", names)
    assert told()[1] == [("Apple Inc", "2026-07-30", None), both[1]]
    lists("2026-08-03", "LATE", "MSFT")
    world_companies.admit_companies(database, "w1", names)
    assert told()[1] == [apple, late, both[1]]


def _world_publishes_each_index_against_its_own_observation(
    newer: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, focus: str
) -> None:
    """A first publication is independent of the freshness of an index World already holds."""
    legacy = focus != "index-freshness"
    confirmed = focus == "legacy-confirmed-roster"
    advances = focus == "legacy-newer-read"
    world.admit(newer, "w1")
    other = tmp_path / "other"
    other.mkdir()
    older = other / newer.name
    release_workspace_database(newer)
    shutil.copy2(newer, older)
    port = history.store()
    history.workspace_on_log(other, "other", workspace_id="w2", root=port.root)
    documents = {
        newer.parent: {
            "as_of_timestamp": (
                "2026-07-30T12:00:00+00:00"
                if legacy and not confirmed
                else "2026-07-30T00:00:00+00:00"
            ),
            "sources": [{"index": "NASDAQ100", "retrieved_at": "2026-07-31T00:30:00+00:00"}],
            "candidates": [{"symbol": "AAPL", "source_memberships": [{"index": "NASDAQ100"}]}],
        },
        older.parent: {
            "as_of_timestamp": "2026-07-30T00:30:00+00:00",
            "sources": [
                {
                    "index": "NASDAQ100",
                    "retrieved_at": (
                        "2026-07-31T13:00:00+00:00" if advances else "2026-07-30T01:00:00+00:00"
                    ),
                },
                {"index": "SP500", "retrieved_at": "2026-07-30T01:30:00+00:00"},
            ],
            "candidates": [
                {
                    "symbol": "MSFT",
                    "source_memberships": [{"index": "NASDAQ100"}, {"index": "SP500"}],
                }
            ],
        },
    }
    monkeypatch.setattr(
        WorkspaceReadinessRepository,
        "load",
        lambda self, _profile: SimpleNamespace(
            active_candidate_manifest_document=documents[self.workspace]
        ),
    )
    names = {"AAPL": "Apple", "MSFT": "Microsoft"}
    if legacy:
        # The former writer recorded the batch and a single clock for the admission.
        started = port.log.clock()
        index = history.define("universe", "index-list/NASDAQ100", "The Nasdaq 100.")
        provider = port.log.require_lineage("provider", "fixture")
        rows = pa.table(
            {
                "universe_id": [index],
                "listing_id": [world.world_listing("listing-aapl")],
                "valid_from": ["2026-07-30"],
                KNOWN: [started],
            }
        )
        assert port.publish("universe_member", provider, rows, world.MARKET_OBSERVED).rows == 1
        _legacy_roster_summary("w1", documents[newer.parent]["as_of_timestamp"], 1, started)
        if confirmed:
            witnessed = tmp_path / "confirmation"
            witnessed.mkdir()
            history.workspace_on_log(witnessed, "confirmation", workspace_id="w3", root=port.root)
            history.define("universe", "index-list/SP500", "The S&P 500.")
            _legacy_roster_summary("w3", "2026-07-30T12:00:00+00:00", 0, port.log.clock())
    else:
        assert world_companies.admit_companies(newer, "w1", names)["rows"]["universe_member"] == 1
    # Every case admits the S&P 500 for the first time, even when its definition exists.
    admitted = world_companies.admit_companies(older, "w2", names)
    assert admitted["rows"].get("universe_member", 0) == (3 if advances else 1)
    nasdaq, sp500 = (
        port.log.require_lineage("universe", f"index-list/{index}")
        for index in ("NASDAQ100", "SP500")
    )
    apple = world.world_listing("listing-aapl")
    microsoft = world.world_listing("listing-msft")
    expected = {
        (sp500, microsoft, DAYS[2], None),
        (nasdaq, apple, DAYS[3], NEW if advances else None),
    }
    if advances:
        expected.add((nasdaq, microsoft, NEW, None))
    with world._universe_surface() as surface:
        rows = surface.execute(
            "SELECT universe_id::VARCHAR, listing_id::VARCHAR, valid_from, valid_to"
            f" FROM {CURRENT.format('universe_member')} WHERE universe_id IN (?, ?)",
            [nasdaq, sp500],
        ).fetchall()
    assert len(rows) == len(expected) and set(rows) == expected
    summaries = (
        "SELECT attrs FROM event WHERE subject_id = 'w2' AND type = 'admission'"
        " AND json_extract(attrs, '$.dataset') = 'companies' ORDER BY seq"
    )
    before = port.log.read(summaries)
    assert len(before) == 1
    published = {"SP500", "NASDAQ100"} if advances else {"SP500"}
    assert set(json.loads(before[0][0])["published_lists"]) == published
    assert world_companies.admit_companies(older, "w2", names) is None
    assert port.log.read(summaries) == before


def _legacy_roster_summary(workspace: str, observed: str, rows: int, started: int) -> None:
    text = '["fixture"]'
    history.record(
        "admission",
        ("workspace", workspace),
        {
            "dataset": "companies",
            "lists_as_of": observed,
            "rows": {"universe_member": rows},
            "provider": {"count": 1, "digest": text_digest(text.encode())},
        },
        text=text,
        version=world.ADMISSION_SUMMARY_TEXT_VERSION,
        phase="completed",
        started_us=started,
        node="market_data_ops",
    )


@pytest.mark.proves("market_data_ops.manifest_reads_wait_for_publication")
@pytest.mark.proves("market_data_ops.world_serves_the_workspace_market_reads")
def test_world_serves_every_read_outside_a_writing_stage_which_reads_its_buffer(
    workspace: tuple[MarketDataRepository, UniverseManifest, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """World serves every read once the Host's open has published; a write publishes at its end,
    a stage's own reads take its buffer while other threads read world, it publishes once, and a
    write no Host has published is read by no one outside its stage."""
    store, manifest, database = workspace
    ids = ["listing-aapl", "listing-msft"]
    uses = {"world": 0}
    relations = world_reads.relations

    def counted(
        cutoff_us: int = world_reads.LATEST,
        held_us: int | None = None,
        listings: Sequence[str] | None = None,
        *,
        workspace_id: str | None = None,
        catalog: world_reads.WorldCatalog = world_reads.WORLD_CATALOG,
    ) -> dict[str, str]:
        uses["world"] += 1
        return relations(cutoff_us, held_us, listings, workspace_id=workspace_id, catalog=catalog)

    def read() -> tuple[object, ...]:
        before = uses["world"]
        values = (
            store.raw_bar_tables(dict.fromkeys(ids)),
            store.actions_by_listing(ids),
            store.provider_adjusted_closes("listing-aapl", through=NEW),
            store.listing_raw_ranges(ids),
        )
        return values, uses["world"] - before

    def admissions() -> int:
        return history.store().log.read(
            "SELECT count(*) FROM event WHERE type = 'admission'"
            " AND json_extract(attrs, '$.dataset') = 'market'"
        )[0][0]

    monkeypatch.setattr(world_reads, "relations", counted)
    with store.database.connect(read_only=False) as connection:
        market_snapshots.install(connection)
    world.publish_pending(store.path, "w1")  # the Host's open publishes what was written before it

    staged = replace(manifest, manifest_id="next-list", revision_sha256=canonical_hash("next-list"))

    def read_between_commit_and_publish() -> None:
        assert store.load_universe_manifest(manifest.manifest_id) == manifest
        with pytest.raises(
            ValueError, match=r"^market_data_ops\.universe_manifest_publish_pending$"
        ):
            store.load_universe_manifest(staged.manifest_id)
        with pytest.raises(
            ValueError, match=r"^market_data_ops\.universe_manifest_publish_pending$"
        ):
            store.load_universe_manifest_revision(staged.revision_sha256)
        with pytest.raises(world.ManifestNotRegistered, match="workspace manifest does not exist"):
            store.load_universe_manifest("an-unknown-list")

    with ThreadPoolExecutor(max_workers=1) as readers, store.writing():
        store.bootstrap(staged)
        readers.submit(read_between_commit_and_publish).result()

    assert store.load_universe_manifest(staged.manifest_id) == staged
    assert store.load_universe_manifest_revision(staged.revision_sha256) == staged
    _manifest_publishes_between_reads(store, staged, monkeypatch)
    with store._connect(read_only=True) as connection:
        pending = market_snapshots.pending_table(database, "provider_symbol_mapping")
        assert connection.execute(f"SELECT 1 FROM {pending} LIMIT 1").fetchone() is None
        assert connection.execute(
            "SELECT provider_symbol FROM provider_symbol_mapping ORDER BY provider_symbol"
        ).fetchall() == [("AAPL",), ("MSFT",)]
    host = [read()]
    assert store.raw_bar_tables({"listing-aapl": None}, cutoff_us=0)["listing-aapl"].num_rows == 0
    receipt = store.latest_action_audit_receipt(listing_id="listing-aapl", provider="fixture")
    checked = []
    for _ in range(3):
        before = uses["world"]
        checked.append(
            (
                store.verified_action_audit_receipt(
                    manifest,
                    receipt_hash=receipt.receipt_hash,
                    listing_id="listing-aapl",
                    provider="fixture",
                    requested_as_of=DAYS[-1],
                    now=datetime(1970, 1, 1) + timedelta(microseconds=history.store().log.clock()),
                    allow_historical=True,
                ),
                uses["world"] - before,
            )
        )
    assert [value for value, _calls in checked] == [receipt] * 3
    assert all(calls > 0 for _value, calls in checked)
    bars(store, manifest, (DAYS[-1], NEW), 103.0, 1)  # a write publishes at its update's end
    written = [read()]
    before = admissions()
    _pages_opened_at_once_each_read_the_store(store)
    _a_task_that_reads_the_store_leaves_no_cursor_open(manifest)
    # a stage writing and reading listing by listing, its commits in a retained instance's WAL:
    # it reads its buffer, and publishes once at its end, through the retained instance
    with store.database.retain(read_only=False):
        with store.writing():
            bars(store, manifest, (NEW,), 104.0, 2)
            inside = read()
            with ThreadPoolExecutor(1) as request:  # a Host request meanwhile reads world
                elsewhere = request.submit(read).result()
            bars(store, manifest, (NEW,), 105.0, 3)
        held = (admissions() - before, read())
    with store._connect(read_only=True) as connection:
        versions = connection.execute(
            f"SELECT CAST(version_id AS VARCHAR) FROM {market_snapshots.VERSIONS}"
            " WHERE world_table = 'raw_bar' AND day = ? ORDER BY listing_id",
            [NEW],
        ).fetchall()
        anchor = connection.execute(f"SELECT snapshot_id FROM {market_snapshots.ANCHOR}").fetchone()
        scoped = "WHERE session_date = ? ORDER BY listing_id"
        bodies = market_snapshots.version_relations(market_snapshots.VERSIONS, "workspace_market")
        committed = bodies["committed_raw_bars"]
        pending = market_snapshots.pending_table(database, "raw_daily_bar_current")
        assert connection.execute(f"SELECT * FROM {pending} {scoped}", [NEW]).fetchall() == []
        connection.attach_market_catalog(history.store().root)
        assert (
            connection.execute(f"SELECT * FROM ({committed}) {scoped}", [NEW]).fetchall()
            == connection.execute(f"SELECT * FROM raw_daily_bar_current {scoped}", [NEW]).fetchall()
        )
    assert len(versions) == 2 and anchor is not None
    assert history.store().lake.execute(
        "SELECT close FROM lake.world.raw_bar WHERE version_id IN (?, ?) ORDER BY close",
        [row[0] for row in versions],
    ).fetchall() == [(105.0,), (105.0,)]
    # Import one source's live, delisted and re-listed intervals together. The real
    # StorePort/catalog boundary must retain their values and historical opening state.
    mappings = market_snapshots.pending_table(database, "provider_symbol_mapping")
    with store._connect() as connection:
        connection.executemany(
            f"INSERT INTO {mappings} VALUES (?, 'lifecycle-fixture', ?, ?, ?, ?)",
            [
                ("listing-msft", "LIVE", DAYS[0], None, "ACTIVE"),
                ("listing-aapl", "OLD", DAYS[0], DAYS[2], "DELISTED"),
                ("listing-aapl", "NEW", DAYS[3], None, "ACTIVE"),
            ],
        )
        # A recorded future end is known from its admission, never at that future date.
        connection.execute(
            f"INSERT INTO {mappings} VALUES"
            " ('listing-msft', 'scheduled-fixture', 'LATER', ?, '2099-12-31', 'DELISTED')",
            [DAYS[0]],
        )
    world.admit(database, "w1")
    scheduled = (
        history.store()
        .lake.execute(
            "SELECT valid_to, epoch_us(known_asof) FROM lake.world.provider_symbol"
            " WHERE symbol = 'LATER' ORDER BY ALL"
        )
        .fetchall()
    )
    assert [end for end, _known in scheduled] == [date(2099, 12, 31), None]
    assert max(known for _end, known in scheduled) <= history.store().log.clock()
    delisting = datetime.combine(DAYS[2], datetime.min.time(), UTC)  # its valid date's start
    for instant, expected in (
        (
            delisting - timedelta(microseconds=1),
            [("LIVE", None, "ACTIVE"), ("OLD", None, "ACTIVE")],
        ),
        (delisting, [("LIVE", None, "ACTIVE"), ("OLD", DAYS[2], "DELISTED")]),
        (
            datetime.combine(DAYS[3], datetime.max.time(), UTC),
            [("LIVE", None, "ACTIVE"), ("NEW", None, "ACTIVE"), ("OLD", DAYS[2], "DELISTED")],
        ),
    ):
        cutoff = world_reads.cutoff(instant)
        with store.market_reads(cutoff_us=cutoff) as (cursor, tables):
            assert tables != world_reads.WORKSPACE
            assert (
                cursor.execute(
                    "SELECT provider_symbol, effective_to, lifecycle_state"
                    f" FROM {tables['mappings']} WHERE provider = 'lifecycle-fixture'"
                    " ORDER BY provider_symbol"
                ).fetchall()
                == expected
            )
    for state, equal in (("ACTIVE", False), ("DELISTED", True)):
        with store._connect() as connection:
            connection.execute(
                f"UPDATE {mappings} SET lifecycle_state = ?"
                " WHERE provider = 'lifecycle-fixture' AND provider_symbol = 'OLD'",
                [state],
            )
        assert world_reads.holds(database, world_reads.LATEST) == equal
    history.release_history()
    monkeypatch.setenv(history.DATA_ROOT_ENV, str(database.parent.parent / "data"))
    child = [read()]
    bars(store, manifest, (NEW,), 106.0, 4)  # a write no Host has published
    unseen = [read()]
    assert [read_[1] for read_ in (host[0], written[0], child[0])] == [4, 4, 4]
    assert written[0][0][0]["listing-aapl"]["close"][-1].as_py() == 103.0
    assert (inside[0][0]["listing-aapl"]["close"][-1].as_py(), inside[1]) == (104.0, 0)
    assert (elsewhere[0][0]["listing-aapl"]["close"][-1].as_py(), elsewhere[1]) == (103.0, 4)
    assert (held[0], held[1][0][0]["listing-aapl"]["close"][-1].as_py(), held[1][1]) == (
        1,
        105.0,
        4,
    )
    # world serves it, without the write no Host published
    assert (unseen[0][0][0]["listing-aapl"]["close"][-1].as_py(), unseen[0][1]) == (105.0, 4)
    with _opened(database.parent.parent):
        _world_is_told_what_the_workspace_alone_knows(store, manifest, database, monkeypatch)


@pytest.mark.proves("market_data_ops.a_frozen_input_keeps_its_hash_as_its_corrections_move")
@pytest.mark.parametrize("again", [False, True], ids=["corrected", "made-again"])
def test_a_frozen_input_has_one_hash_before_and_after_its_corrections_move_to_the_log(
    workspace: tuple[MarketDataRepository, UniverseManifest, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    again: bool,
) -> None:
    """The store an earlier release left keeps every correction and its number in its own tables,
    and is frozen from them; once they stand on the log alone it is frozen from there."""
    store, manifest, database = workspace
    retire, tables = corrections.retire, [*corrections.FACTS]
    monkeypatch.setattr(corrections, "retire", lambda *_: None)
    world.publish_pending(database, "w1")
    for step, close in enumerate((102.0, 101.0, 102.0) if again else (102.0,), start=1):
        with store.writing():
            bars(store, manifest, DAYS[1:2], close, 1 + step / 10)

    def frozen(name: str, held: Sequence[str]) -> tuple[str, list[int]]:
        with store.database.connect(read_only=False) as connection:
            own = [market_snapshots.pending_table(database, table) for table in tables]
            left = [
                storage.first(connection.execute(f"SELECT count(*) FROM {table}"))[0]
                for table in own
            ]
            archive = world.universe_archive_tables(database, connection)
            assert {*tables} <= archive.keys()
            numbered = archive["bar_revision"][corrections.NUMBER]
            assert again is (numbered.null_count < len(numbered))
            *_, digest = market_snapshots.write_selection_index(
                connection,
                database,
                tmp_path / name,
                scratch=tmp_path,
                archive={one: rows for one, rows in archive.items() if one not in held},
            )
        return digest, left

    before, stood = frozen("before.duckdb", tables)
    with store.database.connect(read_only=False) as connection:
        retire(connection, database, "w1")
    after, left = frozen("after.duckdb", ())
    assert sum(stood) and not any(left)
    assert after == before


@pytest.mark.proves("market_data_ops.a_moved_selection_is_carried_to_its_new_root")
def test_a_selection_copied_to_another_root_reads_there_once_carried(
    workspace: tuple[MarketDataRepository, UniverseManifest, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A sealed selection and a published workspace copied to another data root refuse their
    market reads until carried, then read there as they read on their own root; a transaction
    that reads no market row waits for no carry."""
    store, _manifest, database = workspace
    with store.database.connect(read_only=False) as connection:
        market_snapshots.install(connection)
    with storage.memory() as raw:  # one-row version-index reads leave no result open on a raw
        market_snapshots.install(raw)  # connection, which DuckDB would refuse its next relation
        assert market_snapshots.enabled(raw) and market_snapshots.enabled(raw)
        assert raw.sql("SELECT 1").fetchall() == [(1,)]
    world.publish_pending(store.path, "w1")
    sealed = MarketDataRepository(tmp_path / "sealed")
    with store.database.connect(read_only=False) as connection:
        with pytest.raises(ValueError, match="content_hash_scratch_unowned"):
            market_snapshots.write_selection_index(
                connection, store.path, sealed.path, scratch=None
            )
        assert not sealed.path.exists()  # refused before anything is attached or written

        def source_rows(handle: WorkspaceConnection, statement: str, **kwargs: Any) -> Any:
            if handle is connection:
                normalized = statement.replace('"', "").lower()
                assert not ("frozen_selection.main." in normalized and "order by all" in normalized)
            return handle.query(statement, **kwargs)

        with monkeypatch.context() as writing:
            writing.setattr(WorkspaceConnection, "sql", source_rows, raising=False)
            *_, digest = market_snapshots.write_selection_index(
                connection,
                store.path,
                sealed.path,
                scratch=tmp_path,
                archive=world.universe_archive_tables(store.path, connection),
            )

    def reads(market: MarketDataRepository) -> dict[str, list[tuple[object, ...]]]:
        with market._connect(read_only=True) as connection:
            return {
                table: connection.execute(f"SELECT * FROM {table} ORDER BY ALL").fetchall()
                for table in market_snapshots.OVERLAYS
            }

    there, published = reads(sealed), reads(store)
    with sealed._connect(read_only=True) as connection:
        (catalog,) = storage.first(connection.execute("SELECT current_database()"))
        assert market_snapshots.content_hash(connection, catalog, scratch=tmp_path) == digest
        named = connection.execute(
            f"SELECT world_table, version_id FROM {market_snapshots.VERSIONS} ORDER BY ALL"
        ).fetchall()
    history.release_history()
    for held in (database, sealed.path):
        release_workspace_database(held)
    moved = tmp_path / "moved"
    shutil.copytree(database.parent, moved)
    other = tmp_path / "other"
    history.open_history("w2", "moved", moved, root=other)
    unavailable = r"^market_data_ops\.catalog_selection_unavailable$"
    lake = history.store().lake
    copied = MarketDataRepository(moved)
    for market in (sealed, copied):
        with pytest.raises(ValueError, match=unavailable):
            reads(market)
    with copied.database.read_transaction() as connection:
        assert connection.execute("SELECT count(*) FROM market_profile").fetchone() is not None
    assert world.carry_selection(tmp_path / "data", sealed.path) == len(named)
    statements: list[str] = []
    hold = WorkspaceConnection.hold_market_selection

    class ObservedCatalog:
        def __init__(self, connection):
            self.connection = connection

        def execute(self, query, *args, **kwargs):
            statements.append(query)
            return self.connection.execute(query, *args, **kwargs)

        def sql(self, query, **kwargs):
            statements.append(query)
            return self.connection.sql(query, **kwargs)

    def observed_hold(connection, selection, build, root):
        def observed_build(raw, attached, selected):
            return build(ObservedCatalog(raw), attached, selected)

        return hold(connection, selection, observed_build, root)

    with monkeypatch.context() as cold:
        cold.setattr(WorkspaceConnection, "hold_market_selection", observed_hold)
        assert reads(sealed) == there
    # its connection held the selection while it read, and its close released it
    assert not [key for key in market_snapshots._READ if key[0] == str(tmp_path / "data")]
    # Raw bars and adjusted closes have one projection each from the same catalog table.
    for table, projections in (("raw_bar", 2), ("corporate_action", 1), ("provider_symbol", 1)):
        join = f"JOIN workspace_market.world.{table} "
        assert sum(query.count(join) for query in statements) == projections, table
    held_ids = sorted(
        (table, version)
        for table in ("raw_bar", "corporate_action", "provider_symbol")
        for (version,) in lake.execute(f"SELECT version_id FROM lake.world.{table}").fetchall()
    )
    assert held_ids == sorted(named)
    assert lake.execute(
        "SELECT count(*) FROM lake.world.superseded WHERE superseded_asof = '-infinity'"
    ).fetchone() == (len(named),)
    snapshot = lake.execute("SELECT max(snapshot_id) FROM lake.snapshots()").fetchone()
    assert world.carry_selection(tmp_path / "data", sealed.path) == 0
    assert lake.execute("SELECT max(snapshot_id) FROM lake.snapshots()").fetchone() == snapshot
    (first,) = lake.execute("SELECT min(version_id) FROM lake.world.raw_bar").fetchone()
    lake.execute("UPDATE lake.world.raw_bar SET close = -1.0 WHERE version_id = ?", [first])
    with pytest.raises(DataError) as conflict:
        world.carry_selection(tmp_path / "data", sealed.path)
    assert conflict.value.failure.code == "data_layer.carried_version_conflict"
    assert lake.execute(
        "SELECT close FROM lake.world.raw_bar WHERE version_id = ?", [first]
    ).fetchone() == (-1.0,)
    assert world.carry_workspace(tmp_path / "data", copied.path) > 0
    assert world.carry_workspace(tmp_path / "data", copied.path) == 0
    assert reads(copied) == published
    world.publish_pending(copied.path, "w2")  # the new root's open selects them under its own ids
    with copied._connect(read_only=True) as connection:
        assert market_snapshots.anchored(connection)
        held = market_snapshots.pending_table(copied.path, "raw_daily_bar_current")
        assert connection.execute(f"SELECT count(*) FROM {held}").fetchone() == (0,)
    assert reads(copied) == published


@pytest.mark.proves("market_data_ops.world_serves_the_workspace_market_reads")
def test_a_first_use_reads_at_its_own_moment_the_mappings_and_members_it_wrote(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A Sunday first use reads as of its own moment every mapping and member it wrote that day,
    and its receipt verifies at once."""
    now = datetime(2026, 8, 2, tzinfo=UTC)
    fixture = acquisition_manifest()
    manifest = replace(fixture, profile=replace(fixture.profile, manifest_as_of=now.date()))
    store = MarketDataRepository(tmp_path / "workspace")
    monkeypatch.setattr(market_storage, "utc_now", lambda: now)
    with task_observation(now - timedelta(minutes=1)):
        store.bootstrap(manifest)
    with store._connect(read_only=True) as connection:
        journal_times = connection.execute(
            "SELECT DISTINCT observed_at FROM market_delta WHERE kind = 'reference'"
        ).fetchall()
    assert journal_times == [(now.replace(tzinfo=None),)]
    bars(store, manifest, DAYS, 101.0, 0)
    with _known(tmp_path):
        audit_one(
            store,
            manifest,
            listing_id="listing-aapl",
            provider="fixture",
            actions=(),
            adjusted_closes=tuple(
                ProviderAdjustedClosePoint("listing-aapl", "fixture", d, 100.5) for d in DAYS
            ),
            history_start=DAYS[0],
            history_end=DAYS[-1],
            observed_at=now,
        )
        receipt = store.latest_action_audit_receipt(listing_id="listing-aapl", provider="fixture")
    history.open_history("w1", "workspace", tmp_path / "workspace", root=tmp_path / "data")
    try:
        world.admit(store.workspace / "market-data.duckdb", "w1")
        with store.market_reads(cutoff_us=world_reads.cutoff(now)) as (cursor, tables):
            assert tables != world_reads.WORKSPACE
            known = cursor.execute(f"SELECT count(*) FROM {tables['mappings']}").fetchone()[0]
        with store.market_reads(cutoff_us=world_reads.LATEST) as (cursor, tables):
            held = cursor.execute(f"SELECT count(*) FROM {tables['mappings']}").fetchone()[0]
        verified = store.verified_action_audit_receipt(
            manifest,
            receipt_hash=receipt.receipt_hash,
            listing_id="listing-aapl",
            provider="fixture",
            requested_as_of=DAYS[-1],
            now=now,
        )
        selected = MarketDataRepository(store.workspace, cutoff_us=world_reads.cutoff(now))
        members = selected.load_universe_manifest_revision(manifest.revision_sha256).listings
    finally:
        history.release_history()
    assert (known, verified, members) == (held, receipt, manifest.listings)
    assert known > 0


@pytest.mark.proves("market_data_ops.a_research_copy_reads_world_at_its_selection")
def test_a_research_copy_reads_world_as_of_its_selection_and_its_own_tables_without_one(
    workspace: tuple[MarketDataRepository, UniverseManifest, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A copy bound in the Host reads world as of its selection, equal to its own tables and
    unmoved by a later correction; a copy bound once world holds another value of one of its keys
    gets no selection, and it and every copy under the workspace setting read their own tables."""
    store, manifest, database = workspace
    world.publish_pending(store.path, "w1")  # the Host's open publishes what was written before it
    root = database.parent
    digest = file_digest(database)
    bundles = [
        FactorInputBundle.create(
            panel_snapshot_hash=fixture_digest(panel),
            outcome_snapshot_hash=fixture_digest("d"),
            sessions=DAYS,
            files=(("market-data.duckdb", digest),),
            database_snapshot_hash=digest,
        )
        for panel in ("c", "e")
    ]
    copies = []
    for bundle in bundles:  # both copied before the correction
        copy = (
            root
            / "research-inputs"
            / blake3_filename(bundle.binding_hash)
            / "source"
            / "market-data.duckdb"
        )
        copy.parent.mkdir(parents=True)
        shutil.copy2(database, copy)
        copies.append(MarketDataRepository(copy.parent))
        kept = f"{blake3_filename(bundle.binding_hash)}/source/market-data.duckdb"
        history.keep_research_input(bundle.binding_hash, [(kept, copy)])
    select_research_inputs(copies[0].path.parents[1], root, bundles[0], "manifest")
    select_research_inputs(copies[0].path.parents[1], root, bundles[0], "manifest")  # once
    bars(store, manifest, (DAYS[-1], NEW), 103.0, 1)  # a correction its writer publishes
    # bound after it: its marks are an admission's, but world now holds 103 for its 07-30 bar
    select_research_inputs(copies[1].path.parents[1], root, bundles[1], "manifest")
    uses = {"world": 0}
    relations = world_reads.relations

    def counted(
        cutoff_us: int = world_reads.LATEST,
        held_us: int | None = None,
        listings: Sequence[str] | None = None,
        *,
        workspace_id: str | None = None,
        catalog: world_reads.WorldCatalog = world_reads.WORLD_CATALOG,
    ) -> dict[str, str]:
        uses["world"] += 1
        return relations(cutoff_us, held_us, listings, workspace_id=workspace_id, catalog=catalog)

    def read(copy: MarketDataRepository) -> tuple[object, ...]:
        before = uses["world"]
        values = (
            copy.raw_bar_tables({"listing-aapl": None, "listing-msft": None}),
            copy.actions_by_listing(["listing-aapl"]),
            copy.provider_adjusted_closes("listing-aapl", through=NEW),
        )
        return values, uses["world"] - before

    monkeypatch.setattr(world_reads, "relations", counted)
    selected, unselected = (read(copy) for copy in copies)
    made = history.store().log.read("SELECT count(*) FROM selection")[0][0]
    assert (made, selected[1], unselected[1]) == (1, 3, 0)
    assert selected[0] == unselected[0]
    assert selected[0][0]["listing-aapl"]["close"].to_pylist() == [101.0] * 4


@pytest.mark.proves("market_data_ops.a_research_copy_reads_world_at_its_selection")
def test_a_research_copy_knows_nothing_its_panel_did_not(
    workspace: tuple[MarketDataRepository, UniverseManifest, Path], tmp_path: Path
) -> None:
    """It reads prices known by its Panel's hour and held at its selection, its own archive's or
    the log's members decided by then, and no price through a caller's live connection."""
    from alphalattice.foundation.market_data_ops.sources.membership import (
        MembershipEvent,
        UniverseBootstrapRecord,
    )

    store, manifest, database = workspace
    profile, asked = manifest.profile.market_profile_id, {"listing-aapl": None}
    world.publish_pending(store.path, "w1")
    named = ("candidate_manifest_hash", "qualification_policy_hash", "feature_input_policy_hash")
    bootstrap = UniverseBootstrapRecord(
        market_profile_id=profile,
        t0_session=DAYS[1],
        history_start=DAYS[0],
        cohort_listing_ids=("listing-aapl",),
        cohort_hash="",
        manifest_revision=manifest.revision_sha256,
        source_observed_at=NOW - timedelta(days=1),
        admitted_at=NOW,
        panel_snapshot_hash=fixture_digest("4"),
        derivation="FIRST_QUALIFIED_PUBLICATION",
        **dict.fromkeys(named, fixture_digest("1")),
    )
    store.record_universe_bootstrap(bootstrap)
    world.admit_universe_bootstrap(bootstrap, "fixture", "w1")
    archived, bare = tmp_path / "archived.duckdb", tmp_path / "bare.duckdb"
    late = tmp_path / "late.duckdb"
    for body in (archived, bare):
        shutil.copy2(database, body)
    with closing(duckdb.connect(bare)) as connection:
        connection.execute("DROP TABLE universe_bootstrap")
    bars(store, manifest, (DAYS[-1],), 103.0, 1)
    entry = MembershipEvent(
        market_profile_id=profile,
        sequence=1,
        listing_id="listing-msft",
        kind="ENTRY",
        effective_session=date(2026, 8, 4),
        observed_at=NOW + timedelta(minutes=30),
        decided_at=NOW + timedelta(hours=1),
        authority="fixture",
        reference_hash=fixture_digest("5"),
        manifest_revision=manifest.revision_sha256,
    )
    MarketDataRepository(store.workspace).append_membership_events((entry,))
    shutil.copy2(archived, late)
    with closing(duckdb.connect(late)) as connection:  # as a copy made after the entry holds it
        row = connection.execute(
            "INSERT INTO universe_membership_event BY NAME SELECT ? AS market_profile_id,"
            " ? AS sequence, ? AS listing_id, ? AS event_kind, ? AS effective_session,"
            " ? AS observed_at, ? AS decided_at, ? AS authority, ? AS reference_hash,"
            " ? AS manifest_revision, ? AS event_hash RETURNING listing_id",
            [
                *(profile, 1, entry.listing_id, entry.kind, entry.effective_session),
                *(hour.replace(tzinfo=None) for hour in (entry.observed_at, entry.decided_at)),
                *(entry.authority, entry.reference_hash, entry.manifest_revision, entry.event_hash),
            ],
        )
        assert row.fetchall() == [(entry.listing_id,)]
    hour = world_reads.cutoff(NOW + timedelta(minutes=45))
    window = {"cutoff_us": history.opened_log()[0].clock(), "universe": "manifest"}
    window |= {"valid_from": str(DAYS[0]), "valid_to": str(DAYS[-1])}
    for digit, body in (("1", archived), ("2", bare), ("3", late)):
        spec = {"binding_hash": f"blake3:{digit * 64}", "recipes": {}}
        history.selection(window | {"spec": spec}, actor=("host", "host"))
        copy = MarketDataRepository(frozen_copy(store.workspace, digit, hour, store=body).parent)
        assert world_reads.selected(copy.path) == window["cutoff_us"]
        assert world_reads.stands(copy.path) == window["cutoff_us"]  # training asks an input this
        closes = copy.raw_bar_tables(asked)["listing-aapl"]["close"].to_pylist()
        assert closes == [101.0] * len(DAYS)
        assert copy.universe_bootstrap(profile) == bootstrap
        assert copy.membership_events(profile) == ()
    assert store.raw_bar_tables(asked)["listing-aapl"]["close"].to_pylist()[-1] == 103.0
    alone = MarketDataRepository(frozen_copy(store.workspace, "4", hour, store=archived).parent)
    with (
        closing(store.database.connect(read_only=True)) as live,
        alone.market_reads(live) as (connection, tables),
    ):
        highest = f"SELECT max(close) FROM {tables['bars']} WHERE listing_id = 'listing-aapl'"
        assert connection.execute(highest).fetchall() == [(101.0,)]
    assert store.membership_events(profile) == (entry,)


@pytest.mark.proves("market_data_ops.world_serves_the_workspace_market_reads")
def test_a_selection_before_a_first_use_reads_its_members_though_world_saw_them_before_bars(
    tmp_path: Path,
) -> None:
    """A selection of the session before a first use reads its manifest's members, though the
    first use's listings reached world before their bars."""
    from alphalattice.foundation.market_data_ops.sources.membership import UniverseBootstrapRecord

    now = datetime(2026, 8, 2, tzinfo=UTC)
    fixture = acquisition_manifest()
    manifest = replace(fixture, profile=replace(fixture.profile, manifest_as_of=now.date()))
    store = MarketDataRepository(tmp_path / "workspace")
    store.bootstrap(manifest)
    history.open_history("w1", "workspace", tmp_path / "workspace", root=tmp_path / "data")
    try:
        world.admit(store.workspace / "market-data.duckdb", "w1")
        bars(store, manifest, (*DAYS, NEW), 101.0, 0)
        listings = tuple(item.listing_id for item in manifest.listings)
        store.record_universe_bootstrap(
            UniverseBootstrapRecord(
                market_profile_id=manifest.profile.market_profile_id,
                t0_session=NEW,
                history_start=DAYS[0],
                cohort_listing_ids=listings,
                cohort_hash="",
                manifest_revision=manifest.revision_sha256,
                candidate_manifest_hash=fixture_digest("1"),
                qualification_policy_hash=fixture_digest("2"),
                feature_input_policy_hash=fixture_digest("3"),
                source_observed_at=now,
                admitted_at=now,
                panel_snapshot_hash=fixture_digest("4"),
                derivation="FIRST_QUALIFIED_PUBLICATION",
            )
        )
        world.admit(store.workspace / "market-data.duckdb", "w1")
        selection = datetime.combine(NEW + timedelta(days=1), datetime.min.time(), UTC)
        selected = MarketDataRepository(store.workspace, cutoff_us=world_reads.cutoff(selection))
        members = selected.load_universe_manifest_revision(manifest.revision_sha256).listings
    finally:
        history.release_history()
    assert members == manifest.listings


def _manifest_publishes_between_reads(store, staged, monkeypatch):
    """Publish just after the first World miss, before the fallback reads the staging table."""
    next_list = replace(staged, manifest_id="racing", revision_sha256=canonical_hash("racing"))
    with world_reads.writing(store.path, lambda _: None):
        store.bootstrap(next_list)

    database = type(store.database)
    read_staged = database.read_transaction
    published = False
    load = world.load_universe_manifest
    missed = False

    def load_manifest(name, *args, **kwargs):
        nonlocal missed
        try:
            return load(name, *args, **kwargs)
        except world.ManifestNotRegistered:
            if name == next_list.manifest_id:
                missed = True
            raise

    def interleaved(owner, *args, **kwargs):
        nonlocal published
        if missed and not published and kwargs.get("bind_relations") is False:
            published = True
            world.publish_pending(store.path, "w1")
        return read_staged(owner, *args, **kwargs)

    with monkeypatch.context() as schedule:
        schedule.setattr(world, "load_universe_manifest", load_manifest)
        schedule.setattr(database, "read_transaction", interleaved)
        assert store.load_universe_manifest(next_list.manifest_id) == next_list
    assert missed and published


def _a_series_sent_again_unchanged_is_no_delta(
    store: MarketDataRepository, manifest: UniverseManifest
) -> None:
    """A provider sends its adjusted series again each day. The closes it sends unchanged are not
    the stage's delta: its publish records no rewrite of them in world. One changed close is the
    delta's one bar, a new version."""
    world.publish_pending(store.path, "w1")
    port = history.store()
    dividend = CorporateActionEvent("listing-aapl", "fixture", DAYS[2], "CASH_DIVIDEND", None, 0.5)
    count = "SELECT count(*) FROM lake.world.{} WHERE table_id = world_table_id('raw_bar')"

    def resend(observed_at: datetime, last: float) -> tuple[int, int, int]:
        audit_one(
            store,
            manifest,
            listing_id="listing-aapl",
            provider="fixture",
            actions=(dividend,),
            adjusted_closes=(
                *(
                    ProviderAdjustedClosePoint("listing-aapl", "fixture", d, 100.5)
                    for d in DAYS[:-1]
                ),
                ProviderAdjustedClosePoint("listing-aapl", "fixture", DAYS[-1], last),
            ),
            history_start=DAYS[0],
            history_end=DAYS[-1],
            observed_at=observed_at,
        )
        with store._connect(read_only=True) as connection:
            journal = connection.execute("SELECT count(*) FROM market_delta").fetchone()[0]
        return (
            port.lake.execute(count.format("rewritten")).fetchone()[0],
            port.lake.execute(count.format("superseded")).fetchone()[0],
            journal,
        )

    before = datetime(2026, 11, 1, 5, 59, tzinfo=UTC)
    after = datetime(2026, 11, 1, 6, 1, tzinfo=UTC)
    port.lake.execute("SET TimeZone = 'America/New_York'").complete()
    try:
        assert resend(before, 100.5) == (0, 0, 0)
        assert resend(after, 100.75) == (0, 1, 0)
        value = port.lake.execute(
            "SELECT max(epoch_us(source_observed_at)) FROM lake.world.raw_bar"
        ).fetchall()
        assert value == [(int(after.timestamp() * 1_000_000),)]
    finally:
        port.lake.execute("SET TimeZone = 'UTC'").complete()


def _a_batch_reads_its_own_listings(store: MarketDataRepository) -> None:
    """A transaction that names its listings reads their published rows and no other's, with
    what it stages over them; one that names none reads the whole market."""

    def rows(connection: Any, listings: list[str] | None = None) -> dict[str, list[Any]]:
        only = "" if listings is None else " WHERE list_contains(?::VARCHAR[], listing_id)"
        return {
            table: connection.execute(
                f"SELECT * FROM {table}{only} ORDER BY ALL", [] if listings is None else [listings]
            ).fetchall()
            for table in market_snapshots.OVERLAYS
        }

    with market_snapshots.transaction(store.database) as connection:
        whole = rows(connection)
        named: tuple[list[str], ...] = (
            ["listing-aapl"],
            ["listing-msft", "listing-aapl", "listing-msft"],
            ["listing-new"],
            [],
        )
        wanted = [rows(connection, each) for each in named]
    assert whole == wanted[1] != wanted[0] and not any(wanted[2].values())
    for listings, expected in zip(named, wanted, strict=True):
        with market_snapshots.transaction(store.database, listings) as connection:
            assert rows(connection) == expected

    def stopped() -> None:
        pending = market_snapshots.pending_table(store.path, "raw_daily_bar_current")
        with market_snapshots.transaction(store.database, ["listing-aapl"]) as connection:
            connection.execute(
                f"INSERT INTO {pending} SELECT * REPLACE (1.0 AS close) FROM raw_daily_bar_current"
            )
            bars = "SELECT count(*), min(close), max(close) FROM raw_daily_bar_current"
            staged = connection.execute(bars).fetchall()
            assert staged == [(len(wanted[0]["raw_daily_bar_current"]), 1.0, 1.0)]
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        stopped()
    with store._connect(read_only=True) as connection:
        assert rows(connection) == whole
    ids = pa.chunked_array([["a", "b"], [], ["b", "b", "d"]])  # one listing's rows span chunks
    bodies = MarketProjection({"held": pa.table({"listing_id": ids, "row": range(5)})})
    found = [bodies.of_listings("held", each)["row"].to_pylist() for each in ("db", "c", "aa")]
    assert found == [[1, 2, 3, 4], [], [0]]


def _a_publish_between_a_watermarks_reads_changes_no_read(
    store: MarketDataRepository, manifest: UniverseManifest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A workspace holding its bodies with no selection, as an upgraded one does, selects them all
    at its open and keeps none itself, its reads unchanged on any owner's connection. A Host's
    open with nothing pending opens the file read-only."""
    bars_read = "SELECT * FROM raw_daily_bar_current ORDER BY ALL"
    with store._connect(read_only=True) as connection:
        before = connection.execute(bars_read).fetchall()
    with store.database.transaction() as connection:
        market_snapshots.install(connection)
    unsealed = store.execution_source_watermark(manifest, through=DAYS[-1])
    counts = market_snapshots.recorded_source_counts
    execute = WorkspaceConnection.execute
    published = False

    def publish_between_reads(*args: Any, **kwargs: Any) -> Any:
        def interleaved(connection: Any, query: Any, *values: Any, **options: Any) -> Any:
            nonlocal published
            result = execute(connection, query, *values, **options)
            if (
                not published
                and connection is args[0]
                and f"FROM {market_snapshots.ANCHOR}" in str(query)
            ):
                published = True
                world.publish_pending(store.path, "w1")
            return result

        with monkeypatch.context() as schedule:
            schedule.setattr(WorkspaceConnection, "execute", interleaved)
            return counts(*args, **kwargs)

    with (
        store.database.retain(read_only=False),
        monkeypatch.context() as schedule,
        full_content_proof(),  # read the journals again, not the watermark held at its writer
    ):
        schedule.setattr(market_snapshots, "recorded_source_counts", publish_between_reads)
        crossed = store.execution_source_watermark(manifest, through=DAYS[-1])
    assert published and crossed == unsealed, "publication must not return an empty watermark"

    def unexpected_selection_read(*args: object, **kwargs: object) -> None:
        pytest.fail("the writer's watermark opened the Market body selection")

    with monkeypatch.context() as guard:
        guard.setattr(WorkspaceConnection, "hold_market_selection", unexpected_selection_read)
        assert store.execution_source_watermark(manifest, through=DAYS[-1]) == unsealed
    held = market_snapshots.pending_table(store.path, "raw_daily_bar_current")
    with store._connect(read_only=True) as connection:
        assert market_snapshots.anchored(connection)
        assert connection.execute(f"SELECT count(*) FROM {held}").fetchone() == (0,)
        assert connection.execute(bars_read).fetchall() == before != []
    with store.database.read_transaction() as connection:  # another owner's door reads them too
        assert connection.execute(bars_read).fetchall() == before
    _a_batch_reads_its_own_listings(store)
    opened: list[bool] = []
    open_database = world.open_workspace_database

    def opening(path: Path, *, read_only: bool) -> Any:
        opened.append(read_only)
        return open_database(path, read_only=read_only)

    monkeypatch.setattr(world, "open_workspace_database", opening)
    assert world.publish_pending(store.path, "w1") is None  # the next open: nothing pending,
    assert opened == [True]  # found read-only, the file never opened writable


def _staging(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[dict[str, int], dict[str, list[dict[str, Any]]]]:
    """What the next publish reads of each table's delta, and the rows it stages."""
    read: dict[str, int] = {}
    staged: dict[str, list[dict[str, Any]]] = {}
    port = history.store()
    publish = port.publish

    def staging(table: str, provider: str, batch: Any, lag: Any, **named: Any) -> Any:
        if not read:  # the delta the publish read, which its first batch is built from
            counts = " UNION ALL ".join(
                f"SELECT '{name}', count(*) FROM {world.WORKSPACE}.{name}"
                for name in (*world.DELTA, *world.REVISED)
            )
            read.update(port.lake.execute(counts).fetchall())
        staged.setdefault(table, []).extend(batch.to_pylist())
        return publish(table, provider, batch, lag, **named)

    monkeypatch.setattr(port, "publish", staging)
    return read, staged


def _a_publish_copies_only_what_each_write_appended(
    store: MarketDataRepository,
    manifest: UniverseManifest,
    monkeypatch: pytest.MonkeyPatch,
    written: str,
) -> None:
    """For each write sequence the journal meets, a correction, the same correction sent again, its
    revert, and the correction repeated after its revert, of a bar and of an action, a publish
    copies the changed rows and only the revisions their inserts added."""
    read, _ = _staging(monkeypatch)

    def appended(table: str) -> int:
        with store._connect(read_only=True) as connection:
            return connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]

    dividend = CorporateActionEvent("listing-aapl", "fixture", DAYS[2], "CASH_DIVIDEND", None, 0.5)
    closes = tuple(ProviderAdjustedClosePoint("listing-aapl", "fixture", d, 100.5) for d in DAYS)

    def action(amount: float, offset: float) -> None:
        audit_one(
            store,
            manifest,
            listing_id="listing-aapl",
            provider="fixture",
            actions=(replace(dividend, cash_amount=amount),),
            adjusted_closes=closes,
            history_start=DAYS[0],
            history_end=DAYS[-1],
            observed_at=NOW + timedelta(days=offset),
        )

    current, revisions, sequences = {  # each write, the rows it changed, the revisions it added
        "bar": (
            "raw_daily_bar_current",
            "bar_revision",
            (
                ("a correction", lambda: bars(store, manifest, DAYS[1:2], 102.0, 1.1), 2, 2),
                ("sent again", lambda: bars(store, manifest, DAYS[1:2], 102.0, 1.2), 0, 0),
                ("its revert", lambda: bars(store, manifest, DAYS[1:2], 101.0, 1.3), 2, 2),
                ("repeated", lambda: bars(store, manifest, DAYS[1:2], 102.0, 1.4), 2, 0),
            ),
        ),
        "action": (
            "corporate_action_current",
            "corporate_action_revision",
            (
                ("a correction", lambda: action(0.6, 1.5), 1, 1),
                ("sent again", lambda: action(0.6, 1.6), 0, 0),
                ("its revert", lambda: action(0.5, 1.7), 1, 1),
                ("repeated", lambda: action(0.6, 1.8), 1, 0),
            ),
        ),
    }[written]
    source = store.execution_source_watermark(manifest, through=DAYS[-1])["watermark_hash"]
    profile = manifest.profile.market_profile_id
    revision = market_snapshots.writer_revision(store.database, profile)
    assert revision is not None
    for name, write, changed, added in sequences:
        before = appended(revisions)
        read.clear()
        write()
        took = (read.get(current, 0), read.get(revisions, 0), appended(revisions) - before)
        assert (name, *took) == (name, changed, added, added)  # copied: appended
        after = store.execution_source_watermark(manifest, through=DAYS[-1])["watermark_hash"]
        assert (after != source) is bool(changed), name
        wrote = market_snapshots.writer_revision(store.database, profile)
        if written == "bar":
            assert (wrote != revision) is bool(changed), name
        source, revision = after, wrote
    if written == "action":
        return
    with store.database.read_transaction() as connection:
        corrections = connection.execute(
            "SELECT revision_id, listing_id, provider, session_date, prior_payload_hash,"
            " next_payload_hash FROM bar_revision ORDER BY listing_id, session_date, observed_at"
        ).fetchall()
    assert corrections
    assert all(
        revision_id == canonical_hash(payload, ensure_ascii=False)
        for revision_id, *payload in corrections
    )


def _writes_before_one_publish_are_each_known_at_their_own_time(
    store: MarketDataRepository, manifest: UniverseManifest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Corrections days apart leave the day between unread, and two reference writes before one
    publish keep each row at its own write's time, never a later write's or bar's, a new session
    at its own day's bars'."""
    from alphalattice.foundation.market_data_ops.sources.manifest import ManifestListing

    read, staged = _staging(monkeypatch)
    nvda = ManifestListing(
        listing_id="listing-nvda", symbol="NVDA", mic="XNAS", provider_symbol="NVDA"
    )
    added = replace(
        manifest, listings=(*manifest.listings, nvda), revision_sha256=fixture_digest("b")
    )
    later = NOW.date() + timedelta(days=1)  # a second write's mapping, effective a day later
    again = replace(
        added,
        profile=replace(added.profile, manifest_as_of=later),
        listings=(*manifest.listings, replace(nvda, provider_symbol="NVDA.O")),
        revision_sha256=fixture_digest("c"),
    )
    with store.writing():
        first = datetime.now(UTC)
        store.bootstrap(added)
        second = datetime.now(UTC)
        store.bootstrap(again)
        third = datetime.now(UTC)
        bars(store, manifest, (NEW,), 104.0, 2)
        bars(store, manifest, (DAYS[0], DAYS[-1]), 103.0, 3)
        bars(store, added, DAYS[:1], 105.0, 10_000, ("NVDA",))
    assert read == {  # two days apart, NEW's session and NVDA's first bar; day 2 unread
        "raw_daily_bar_current": 7,
        "provider_adjusted_close_current": 2,  # AAPL's closes of its two corrected bars
        "corporate_action_current": 0,
        "bar_revision": 4,
        "corporate_action_revision": 0,
    }
    nvda_id, us = world.world_listing("listing-nvda"), world._us
    known = {
        (table, row.get("valid_from")): row[KNOWN]
        for table in ("listing", "provider_symbol")
        for row in staged[table]
        if row["listing_id"] == nvda_id
    }
    written = {key: us(first) <= at <= us(second) for key, at in known.items()}
    assert written == {  # the first write's rows at its time; the second's mapping at the second's
        **dict.fromkeys(known, True),
        ("provider_symbol", later.isoformat()): False,
    }
    assert us(second) <= known["provider_symbol", later.isoformat()] <= us(third)
    sessions = {row["session_date"]: row[KNOWN] for row in staged["session"]}
    assert {day: sessions.get(day.isoformat()) for day in (DAYS[0], DAYS[-1], NEW)} == {
        DAYS[0]: us(NOW + timedelta(days=3)),  # its earliest observation, AAPL's and MSFT's
        DAYS[-1]: us(NOW + timedelta(days=3)),
        NEW: us(NOW + timedelta(days=2)),  # its own bars', never the later corrections'
    }


def _each_write_of_one_update_moves_the_writers_revision(
    store: MarketDataRepository, manifest: UniverseManifest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two bar writes held for one publish each move the writer's revision and publish nothing
    until the update ends; the watermark read before that publish is the one after it."""
    read, _ = _staging(monkeypatch)
    profile = manifest.profile.market_profile_id
    revision = market_snapshots.writer_revision(store.database, profile)
    with store.writing():
        bars(store, manifest, DAYS[:1], 107.0, 11.0)
        first = market_snapshots.writer_revision(store.database, profile)
        bars(store, manifest, DAYS[1:2], 108.0, 12.0)
        second = market_snapshots.writer_revision(store.database, profile)
        assert first != revision and second != first and not read
        pending = store.execution_source_watermark(manifest, through=DAYS[-1])
    assert read["raw_daily_bar_current"] == 4
    assert store.execution_source_watermark(manifest, through=DAYS[-1]) == pending


_FORMS = {  # each form's columns over range(rows), and the digest today's encoder gave them
    "text": (
        "SELECT CASE WHEN i % 7 = 0 THEN NULL ELSE repeat('é', i % 5) || i::VARCHAR END AS v",
        300,
        "128d0511c75595b9263e74ffc7de63c369c36f9a7367325bb5fa37c893ffbcf5",
    ),
    "boolean": (
        "SELECT CASE WHEN i % 5 = 0 THEN NULL ELSE i % 2 = 0 END AS v",
        300,
        "45f7ffaadfcad01a503d4169427ad6493e70fb7aedbcc8006a2f4d058b104537",
    ),
    "float": (
        "SELECT CASE WHEN i % 4 = 0 THEN NULL WHEN i % 11 = 0 THEN 'nan'::DOUBLE ELSE i / 7 END"
        " AS v, (i / 3)::FLOAT AS w",
        300,
        "6fbdb3a397334dc4373e9d9000e0e5815df6ea17c343c1592819e99d9941ed29",
    ),
    "integer": (
        "SELECT CASE WHEN i % 6 = 0 THEN NULL ELSE i - 150 END::INTEGER AS v,"
        " i::BIGINT * 1000003 AS w, (i % 100)::TINYINT AS x",
        300,
        "2a6540658c8cbd209ceb30fb5bf258a9a1aeb622c86ef741f1f1c34dbb0cab9f",
    ),
    "temporal": (
        "SELECT CASE WHEN i % 8 = 0 THEN NULL ELSE DATE '2026-01-01' + i::INTEGER END AS v,"
        " TIMESTAMP '2026-01-01' + to_seconds(i * 3601) AS w",
        300,
        "11ce34db034e604166d52bfeea96479a645e036702ba02e8314602732a642fe1",
    ),
    "empty": (
        "SELECT 1::BIGINT AS v, 'a' AS w",
        0,
        "65aa89c67360d82c998bd5d366c6ef0688e1e9e81a03c3afbb1010c1ff010bb6",
    ),
    "smaller-than-a-batch": (
        "SELECT i::BIGINT AS v, i::VARCHAR AS w",
        3,
        "547af62aaa0ae88eced7ea2c454e68c4c7b62857d602dac5b749abfc9b56ba7b",
    ),
    "many-batches": (
        "SELECT (i * 7919) % 70001 AS v, CASE WHEN i % 13 = 0 THEN NULL ELSE 'r' || i::VARCHAR END"
        " AS w, i / 9 AS x",
        140003,  # past two batches
        "387595f8d72ccd3690cc9443550abc54de4488257c0fe4198c40eaac8a09d015",
    ),
    "refused": ("SELECT 1.5::DECIMAL(4, 2) AS v", 1, None),
}


@pytest.mark.proves("market_data_ops.a_sealed_index_streams_to_its_digest")
@pytest.mark.parametrize("form", list(_FORMS), ids=list(_FORMS))
def test_a_sealed_index_streams_to_todays_digest(tmp_path: Path, form: str) -> None:
    """Each column kind streams in batches to the digest the whole-table encoder gave, and the
    scratch holds nothing afterwards; a type the index does not hold is refused by name."""
    sql, rows, expected = _FORMS[form]
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    with duckdb.connect() as connection:
        connection.execute("ATTACH ':memory:' AS sealed")
        connection.execute(f"CREATE TABLE sealed.main.t AS {sql} FROM range({rows}) t(i)")
        if expected is None:
            with pytest.raises(ValueError, match="content_hash_type_unsupported: v decimal"):
                market_snapshots.content_hash(connection, "sealed", scratch=scratch)
        else:
            hashed = market_snapshots.content_hash(connection, "sealed", scratch=scratch)
            assert hashed == f"blake3:{expected}"
    assert not any(scratch.iterdir())


@pytest.mark.proves("market_data_ops.a_sealed_index_hashes_its_values_never_its_file")
def test_a_sealed_index_hashes_the_values_it_holds_never_its_file(tmp_path: Path) -> None:
    """A sealed index's content hash reads one table, nulls and NaN among its values, to one hash
    each time, and the same values written under two writer settings to that hash; a null where
    a zero was moves it."""
    rows = [
        (
            i if i % 3 else None,
            i % 2 == 0 if i % 5 else None,
            date(2026, 1, 1 + i % 28) if i % 7 else None,
            (float("nan") if i % 11 == 0 else i / 7) if i % 4 else None,
            i if i % 6 else None,
            datetime(2026, 1, 1, i % 24) if i % 8 else None,
            f"0000000{i % 10}-0000-0000-0000-000000000000" if i % 9 else None,
            "x" * (i % 13) if i % 10 else None,
        )
        for i in range(3000)
    ]

    def written(name: str, options: str, setting: str | None, parts: list[list[tuple]]) -> Path:
        path = tmp_path / f"{name}.duckdb"
        with duckdb.connect() as writer:
            writer.execute(f"ATTACH '{path.as_posix()}' AS w {options}")
            if setting is not None:
                writer.execute(setting)
            writer.execute(
                "CREATE TABLE w.t (a BIGINT, b BOOLEAN, c DATE, d DOUBLE, e INTEGER,"
                " f TIMESTAMP, g UUID, h VARCHAR)"
            )
            for part in parts:
                writer.register(
                    "part", pa.table(list(zip(*part, strict=True)), names=list("abcdefgh"))
                )
                writer.execute("INSERT INTO w.t BY NAME SELECT * REPLACE (g::UUID AS g) FROM part")
                writer.unregister("part")
        return path

    def hashed(path: Path) -> str:
        with duckdb.connect() as reader:
            reader.execute(f"ATTACH '{path.as_posix()}' AS sealed (READ_ONLY)")
            return market_snapshots.content_hash(reader, "sealed", scratch=tmp_path)

    rows += rows[:40]  # rows equal in every column, so ties stand in the sort
    one = written("one", "", None, [rows])
    two = written(
        "two",
        "(STORAGE_VERSION 'v1.0.0')",
        "SET force_compression = 'uncompressed'",
        [rows[1500:][::-1], rows[:1500]],
    )
    zero = written("zero", "", None, [[(0, *rows[0][1:]), *rows[1:]]])
    gapped = written("gapped", "", None, [[(-1, *row[1:]) for row in rows[:700]], rows])
    with duckdb.connect(str(gapped)) as writer:  # deleted rows leave gaps in the row ids
        writer.execute("DELETE FROM t WHERE a = -1")

    assert one.read_bytes() != two.read_bytes()
    # Pinned from the pre-streaming encoder over the same fixtures.
    expected = "blake3:76c014457b3de012c9c6ae2900c529b89a05c1e5c85bb47da2c799436d20a370"
    assert hashed(one) == hashed(one) == hashed(two) == hashed(gapped) == expected
    assert rows[0][0] is None and hashed(zero) != hashed(one)
    large = written("large", "", None, [rows * 11])
    expected_large = "blake3:6200b2ab395c16fb30d74706f8c5ec10c79f47b293e5ca38d85013ad3b2625d0"
    assert hashed(large) == expected_large


def _frozen_clearing_calendar_keeps_its_sessions() -> None:
    """A market correction changes the live calendar without changing a frozen settlement read."""
    corrected = date(2024, 12, 24)
    venue = market_by_id("XHKG")
    market_id = str(uuid.uuid4())
    port = history.store()
    assert port is not None
    with port.log.unit() as connection:
        provider = define_in(
            port.log, connection, "provider", world.CALENDARS, "Market calendar", workspace="w1"
        )
    port.publish("market", provider, pa.table({"market_id": [market_id], "mic": [venue.id]}))

    row = {
        "market_id": [market_id],
        "session_date": [corrected],
        "source_observed_at": [datetime(2024, 12, 1, tzinfo=UTC)],
    }
    port.publish("session", provider, pa.table(row | {"half_day": [False]}))
    moment_us = port.log.clock()
    frozen = world_reads.SettlementCalendar("w1", moment_us)
    port.publish("session", provider, pa.table(row | {"half_day": [True]}))
    assert (
        not world_reads.SettlementCalendar("w1").settlement_days(venue, corrected, corrected).size
    )
    assert frozen.settlement_days(venue, corrected, corrected, moment_us=moment_us).tolist() == [
        corrected
    ]
    with pytest.raises(DataError) as undated:
        frozen.settlement_days(venue, corrected, corrected)
    assert undated.value.failure.code == "data_layer.frozen_input_read_undated"
